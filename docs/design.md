# Why Enodia is deliberately conservative

Enodia answers a question nobody can check afterwards. You cannot go back and find out where
you really were at 17:52:10, so every answer it gives is one you have to take on trust, and the
only defence against that is a program that says what it does not know. Most of the design here
is that one rule applied in different places, and most of it was learned by getting it wrong
first. This file is the record of that: what the program refuses to do, and the mistake that
taught it to refuse.

The [README](../README.md) says what Enodia does. This says why it is like this. Each section
is one decision: what the program does now, why, and the failure that asked for it, in that
order. Reading it start to finish is not the point. Finding the one that explains a refusal you
just met is. The export has a page of its own, [Publishing a walk](export.md), since it is the
one feature with somebody else's privacy on the line and its decisions fill a page.

| If you are wondering | Read |
|---|---|
| why an answer is missing rather than approximate | *Not knowing is an answer* |
| why five scans of one pass are one witness, and a router heard everywhere counts for little | *One walk, one look* |
| why a scan after a hole in the log is not placed too early | *A hole in the scans is not a step* |
| why a network on a channel that the scan did not sweep, or the map, is not counted as gone or as new | *A channel nobody swept is not an absence* |
| how a network heard partway through a sweep is placed | *When each network was heard* |
| how a scan that could be at either of two corners is placed | *A tie is settled by the walk, not by the scan* |
| why the live answer moves at a walk and not scan by scan | *A walk has a pace* |
| how the live run decides that you are on the map or off it | *One scan does not say whether you are on the map* |
| how far off an answer may be, and why the pace cannot say | *How far off an answer may be* |
| why an answer says it is at a corner | *A corner is somewhere too* |
| how another card is calibrated against the map on the run | *Two cards hear one street differently* |
| what `--along levels` does | *Where along the block, from the levels* |
| why `--along levels` is the default | *The third outing, against a GPS* |
| how a run is measured against a GPS, and why nothing of it goes into an answer | *A run set against a GPS* |
| what going through a run again shows of each scan, and where `n` stops | *A run gone through again* |
| why a stalled terminal does not stop a run, and why `q` asks | *A run looked at while it goes on* |
| what becomes of a run when how it works out its answers is changed as it goes | *A run looked at while it goes on* |
| why a log has what a run said beside what it heard, and what `--as-recorded` shows of it | *What a run said, and how it went about it* |
| whether a walk with no map can tell that it was here before | *A walk can tell where it has been* |
| how `--shape` draws a walk with no map, notebook or GPS, and why it often will not | *The way a walk went, from its scans alone* |
| why the clock says how far along a block each scan was, and not the networks | *The clock shares out a block* |
| what `--sequence path` does, and what it costs | *The path or the point, and why it is a flag* |
| what `--check-map` holds out, and what a scan placed across a mark is | *A scan at a mark is on two stretches* |
| why a block came out on the chord with the street drawn | *A street is more than one way* |
| what the live map shows, and why an unsure answer looks unsure | *A live map, and what it may claim* |
| why an unreadable file is not an absent one | *A failure to read is not evidence of absence* |
| why a value in a log was thrown away | *Refused at the door* |
| where a line of a file ends, and why three characters of a name are spelled out | *Where a line ends* |
| what a record actually is, and why the export is a serialiser | *One record, and two ways of writing it down* |
| why a failed peripheral read does not stop the walk | *Nothing else is allowed to end the walk* |
| why an outing is named the way it is | *Identity, and how the clock stopped being enough* |
| why a button press is timed by the kernel and not by Enodia | *The button, and which clock a press happened on* |
| why the assistant suggests what it suggests | *Suggesting a next step without pretending to know one* |
| why a write to the map can fail without losing anything | the three sections from *The map is added to whole or not at all* |
| what a map says of where its walks came from, and why it is lines among the others | *A map says where each walk in it came from* |
| how an answer is followed back to a log and a notebook | *An answer can be followed back to its lines* |
| how a corner noted late is told from a wait | *A corner noted late is told by its two blocks* |
| why two maps put together are the same file whoever does it | *Two maps are one, whoever puts them together* |
| why what is taken out of a map goes into another, and what stays in it all the same | *A map comes apart by its lines* |
| why a corner is the same one whatever each notebook calls it | *A corner is where it is, whatever it is called* |
| why a map with a walk held out is worked out again, and not the rest of it as it was | *A corner is where it is, whatever it is called* |
| why two laptops on one walk do not count for two days | *A walk is one, however many recorded it* |
| how two maps say which corner was noted at two times with no notebook at hand | *A map has the notebook that it was made by* |
| what an export promises and what it cannot | [Publishing a walk](export.md) |
| why a missing button press is written down | *The kernel saying it lost your input* |
| how the laptop stays awake with its lid shut, and why that goes with the walk | *Awake for as long as the walk* |
| what a real walk changed | *What a real outing falsified* |

The real outing the newer sections quote, a walk in Dolores on 2026-09-22, is in
[`samples/dolores/`](../samples/dolores/README.md) with its networks pseudonymised, so its
numbers can be run again: `dolores-map-check.txt` and `dolores-map-check-levels.txt` are its two
map checks.

## Not knowing is an answer

Four rules do most of the work. **Not knowing is an answer**: off the map every fingerprint is a
poor match and the best of them is still wrong, so below a floor it says "not on the map" rather
than guessing confidently in a city it has never been to. The floor is applied to each walk's
look before any of them votes, which matters more than it sounds: when a stretch won on its
fingerprints added up, four readings too weak to be evidence outvoted the one reading that
cleared the floor, and the answer came back naming the losers' street. Nothing that is not
evidence on its own becomes evidence by turning up four times.

**Two streets are never averaged**: when two stretches match about as well, both are reported,
because the midpoint of two streets is inside the block between them, where you certainly were
not. When the scan is one of a run, the scans before it can settle which of the two: see *A tie
is settled by the walk, not by the scan*.

**A stretch is one stretch whichever way you walked it**: the two crossing names are sorted
before anything is stored, and compared with case, accents and spacing folded away, so
`Yaguarón` one week and `Yaguaron` the next do not quietly become two streets that never match.

And **a crossing name means one place**: matching is done on the networks in view, which know
nothing about geography, so a map holding two towns that both have an "Artigas y Rivera" could win
with fingerprints 200 km apart, and the weighted middle of them is a field between two cities. Where
the notebooks have coordinates the two are told apart by them, and each has a name of its own in the
map: [a corner is where it is](#a-corner-is-where-it-is-whatever-it-is-called). Where they do not,
crossing names have to be unique across a map, and no map fed one outing at a time can enforce that
for you. For whatever gets past both, as two walks do that were exported without where they were,
when the fingerprints behind the winner are further apart than three of that stretch's own lengths
(five kilometres, for a stretch whose length nobody knows), the stretch is still named and the
coordinates are withheld, with a line saying so.

## One walk, one look

Two things about the matching changed together, and the sample measured both.

**A network is worth what it is rare.** A router heard along thirty metres of one street says
where you are, and one heard down ten blocks hardly does, but a Jaccard over the BSSIDs in view
counted the two alike, so the long-range routers, which are also the ones every scan in the
neighbourhood shares, drowned the short. Each network now weighs `log(1 + N/df)`, `N` the
fingerprints in the map and `df` how many of them hear it: heard in every one it still weighs
`log 2` and never nothing, since it says you are on the map even if not where, and heard in one
it weighs `log(1 + N)`, seven times as much on the sample. A network the map never heard weighs
as one heard once, which is the treatment it always had: it enters the union and lowers every
match alike, and enough of them is what "too much of it has changed" is for. `--weigh alike`
turns the weights off, so that a real map can measure them the way the sample did.

**A walk speaks once.** Consecutive scans of one pass see almost the same networks and are one
look at one place, not several. Counted one by one they were: the answer was the five
fingerprints most like the scan, wherever they came from, so a pass that scanned every five
seconds filled every seat and outvoted a single better match from another outing, and the map
favoured whoever had walked slowest. Each walk of the map now gives one look, the part of it
that matched best: the scans taken within fifteen seconds of one of them, whichever such
neighbourhood has the highest mean similarity. The mean and not the best single scan, because
on a run of nearly alike scans the best one is a lucky reading until the scans beside it agree.
A walk that scanned rarely gets a look of one scan and no penalty for it.

The first version added the looks of a stretch up, as the fingerprints had been, and the sample
refused it: 29 scans across a mark where there had been 8. At a mark the two stretches match
about alike, and the one walked twice won on both sides of it, every time. A stretch is judged
by its best look, then, and two walks that agree are reported as agreeing, not counted twice.
Once a stretch is a similarity rather than a sum of seats, a tie has to be read differently
too: 86% against 69% is not a 56/44 split. A tenth of similarity is three to one, and the
shares that gives, which are what the tie and the path read, call three scans of the sample
ties, two of them at a mark. At two to one the path lagged a scan more at each mark and four
scans mid-block were called ties, and at four to one only a tie at a mark went, where a tie is
the honest answer.

Measured on the sample, the two together change nothing on the scan alone, place two more
scans right by signal, and cost the path one, a scan at a mark: a look a few metres past a
mark is barely surer than the one before it, and the path needs a margin to move. That is the
bet the path always made, made visible.

## A hole in the scans is not a step

`--pace movement` reads the pace off how much the networks in view turn over from one scan to the
next, and turnover saturates: once nothing is shared, a step reads as 1 whether it took five
seconds or a minute. So a hole in the scans, a daemon that refused for a minute, counted as one
step of walking, and everything after it on the stretch was placed too early. On a synthetic 300 m
stretch walked at a steady pace, a 60 s hole moved the scans after it 13 m on average and 23 m
at worst, while the clock, which cannot saturate, was not moved at all. A step longer than
three of the usual ones is a hole now, and a hole is filled at the average rate of the rest of
the stretch, the way the two ends of every stretch already were.

The same filling covers a step that is not evidence. Two cards write a record each and
`merged_scans` folds them into one look, but a cycle that only one card answered stays a
one-card look, and against the two-card look beside it half the view is missing. Standing
still for four cycles with one card failing once, the scans landed at 0.2, 0.2, 0.5 and 0.8 of
the stretch, since that missing half was the only movement the stretch appeared to hold. A
step between a look one card made and a look two cards made, or between looks from different
cards, is no evidence either way, and is filled like a hole.

## A channel nobody swept is not an absence

The turnover counts a network missing from a scan as ground covered, which is only true if the
scan listened where that network is. A scan of the 2.4 GHz band beside a scan of both bands is
missing every 5 GHz router at once, for no reason but where it listened. On a synthetic stretch
where the walker stood still for five scans, the middle one sweeping only the 2.4 GHz band, the
scans landed at a sixth, a sixth, a half, five sixths and five sixths of the stretch: two thirds
of a block in ten seconds, walked by nobody. A daemon that refuses a scan is a worse case of the
same thing: it hands back its view from before, which says where the walk was then and not where
it is.

ifpeek 1.6.0 says which frequencies a scan swept, read off the kernel's own announcement that
each sweep is over, and the log keeps them on the scan record as `swept`. Two scans are compared
only on the frequencies both of them swept: a network counts if it was heard on one of those, or
if nobody knows its frequency, which is how every network was counted before. Read that way, the
synthetic stretch shows no movement at all, and the clock places its scans a sixth apart. Two
scans that swept no frequency in common are no evidence either way and are filled like a hole,
the way two cards are, and so is a scan that swept nothing at all, which is what a refused one
is. The list errs on one side only. A sweep that was cut short claims none of its channels,
since the kernel names the channels it was asked for and not the ones it reached, and an
announcement that went missing takes its channels with it, so the list can be short and is never
long, and a short list costs some comparisons and invents no absence. A cycle of two cards swept
whatever either of them swept, and cannot say what it swept if one of them cannot, since that
card may have swept anything.

A scan that does not say is read as one that swept everything, which is how every scan was read
until scans said, so a log written before Enodia 0.7.0 reconciles byte for byte as it did, the
Dolores outing and the bundled sample included, and so does one taken with `--no-fresh`, which
asks for no sweep and has none to report. The map compares on it too. A fingerprint keeps the
frequency of every network that was heard with one, and a scan located against it is compared only
on what it listened on: a network the fingerprint heard on a frequency the scan did not sweep is
left out of the match, where it used to count as gone. A card of one band, set against a map made
with two, lost every network of the other band from every match, and most from the places with
most of them. On the streets of the [busy simulation](../samples/sweep_simulation/README.md),
located with a card of 2.4 GHz alone, leaving them out raised the best match from 0.60 to 0.71 on
the crowded street and from 0.72 to 0.81 on the thin one, and showed the new block after a corner
at 2.9 and 3.3 seconds instead of 3.8, without moving how far off the run was: 9.4 m against 9.3
and 14.2 against 14.1. Every 5 GHz router there stands beside a 2.4 GHz one, so the loss fell on
every place nearly alike; it should weigh more where the share of 5 GHz changes from place to
place, or where the matches sit near the floor. What it listened on is what it swept and every
frequency it heard something on, since the list of what was swept can be short and a network
heard on a channel missing from it was listened for. A scan that does not say compares with
everything, and so does a network an older map kept no frequency for. A walk that swept some
channels a cycle by choice is another matter, which [the busy
channels](#the-busy-channels-more-often) takes up. And the export cuts each list down, for a
reason of its own that [Publishing a walk](export.md) gives.

The other half was left undone for long, and on purpose. A map did not keep what its own scans
swept, so a network that a scan heard on a channel the map's card never swept counted against the
place, as if it were new there. Leaving those out was tried on the same simulated streets, with a
card of two bands located against maps made partly with a card of 2.4 GHz alone, and it did not pay.
Left out of one fingerprint and not of the next, they let a fingerprint of one band compare on less
and score as high as the fingerprint of two bands beside it, which knows more and places better: the
scores no longer stand on the same ground. With a walk of each card down the same streets the run
was half a metre further off, and on the crowded one the new block after a corner was shown two
seconds later.

Then a map came to say where each of its scans listened ([a
source](#a-map-says-where-each-walk-in-it-came-from)), and it was asked of real walks
(`dolores-gps-cards.txt`). Nobody has been down these streets with a card of one band, so December's
was made into one, by taking out of its map what it had heard on 5 GHz. The third outing had found
itself on that map in 97 scans of a hundred. With 2.4 GHz alone in the map it was 78. Under a
quarter of what those scans heard was on the other band, and counted as new it left one in five of
them under the floor, on streets that the map had whole. Left out, it is 99, on the right block in
90 of a hundred of those instead of 87, and 15 m off on average instead of 17. With one of every two
blocks made by each card it is 97 instead of 93, and with a pass by each down most of them there is
nothing to choose between the two ways.

The levels had the same to be put right. Where along the block a scan is comes from a line for each
network through what the fingerprints heard of it ([where along the
block](#where-along-the-block-from-the-levels)), and one that had not listened for it was taken for
one that had heard nothing: wherever the card of one band had been, every network of 5 GHz went
quiet. So each network has its line through the fingerprints that listened for it, and what a scan
hears that nobody around some point listened for says nothing of how like it that point is. On the
simulated streets as they are now, with a walk by each card, that leaves the run as far off as it
was, 5.1 m on the crowded one and 10.2 m on the thin one, and shows the new block after a corner at
2.0 seconds instead of 3.1 on the first, and at 2.8 instead of 2.6 on the second.

There is no option for it. A map says it by itself, for whatever each of its walks was made with,
and one from before its walks had sources says nothing of the kind: it is compared with everything,
as it always was, until `--map-upgrade` finds its logs.

## When each network was heard

A scan is written down when its sweep ends, and a sweep of every channel takes about five
seconds on a card that covers 2.4 and 5 GHz, a little over a tenth of a second per channel. Every
network in it was heard somewhere in those seconds, and until Enodia 0.7.0 every one was placed
where the walk was when the sweep ended: on foot, up to seven metres past where it was heard,
always in the direction of travel. `--check-passes` measured exactly that, as the shift between
two passes walked opposite ways, and could do nothing about it but report it.

ifpeek 1.5.0 reads off the kernel, for every network, how long before the scan returned it was
last heard, and the log keeps that on each network as `seen_ms_ago`. It stays relative to the
record's `time` rather than becoming a time of its own: it is the number the kernel measured, it
says nothing of the day or the hour, and whatever moves a record's time moves its networks with
it. When the kernel held no reading it is written `null`, like every other field a backend could
not fill, because after a fresh scan that is a finding: a network the daemon listed from an
earlier scan.

A sighting is placed at its own moment, between the two places the walk has on either side of
it, in proportion to the time. Those are scans or crossings, so a network heard two seconds
before a corner, by a sweep that ended past it, lands on the block before the corner, where it
was heard. Between two scans the pace is whatever placed them, the clock or the turnover of the
networks, and the sighting gets the steady pace from one to the next that both already assume
inside a step. A sighting whose moment falls before the first crossing or after the last is left
out, the way a scan there is, since nothing says where the walk was. When `merged_scans` folds
the records of a cycle's cards into one look with the first one's time, the networks of a later
card are counted again from that time, so one heard after the first card finished comes out
below nought milliseconds ago rather than losing the seconds between the two.

Three things stay as they were. A log without the field reconciles byte for byte as it did, the
Dolores outing and the bundled sample included, because a network with no moment of its own is
where its scan is. The map is still made of scans, each placed where its sweep ended, because a
scan located against it is a sweep that has just ended too. And the record's time was still kept
to the second then, so a sighting's moment in such a log carries the same second of doubt as
every scan and every mark in it. The report says when a log carried these times, the pass check says that the shift
it finds is what is left with the lag taken out, and the export withholds them for a reason of
its own, which [Publishing a walk](export.md) gives.

## The busy channels, more often

A sweep of every channel goes over some forty of them, and they do not carry the street equally:
how many networks are on each, and how close, differs from channel to channel and from street to
street. The Dolores outing cannot say by how much. It was walked before ifpeek read the kernel's
cache while a scan went on, and only one of its sightings in seven has a frequency at all. With
`--sweep busy`, the default, each cycle sweeps some of them, so that the busy ones can be swept
every second or two rather than every five: as many as fit in four fifths of `--interval`, at
what a channel has been taking, or a third of them when no interval is asked for, as often as
that takes. Five seconds leave room for most of the channels a cycle, and the gain is in a short
interval, a second or two.

What a round sweeps is planned card by card, round by round (`enodia.channels`). Part of every
round goes to the channels swept longest ago, as many as it takes for every channel the card
sweeps to come round within fifteen seconds, some twenty metres on foot: routers come into range
on the quiet channels too, and the next pass over the channel finds them. The rest goes to the
channels where the most was heard close by, for longest. A network's level moves fastest close
to it, and in the log-distance model the reconciliation weighs sightings by, one heard at
-80 dBm moves a tenth as fast as one at -50, so each network counts for that much, and a second
more between two looks at a channel loses the most where its networks are close. The first round
sweeps everything, which is how the planner learns the card's channels and what one takes, and
so does a round after a pause longer than fifteen seconds, a suspend or a radio switched off,
when all of them are out of date at once.

Two cards scan one after the other, and one planner plans for both: they share the interval out
between them, and the channels as well. A channel one card swept is swept, so the second card's
round goes first to what the first one left, the channels swept longest ago and the busy ones it
did not sweep, and each card keeps only its share of the channels within fifteen seconds, a
channel that both sweep counting half for each. With room to spare after that, the second card
goes back to busy channels the first one has just swept: by the measure above, a channel with
something close by that was looked at a second ago counts for more than one with nothing heard
on it, however long ago, and that one comes round in its turn. A card that missed its turn,
unplugged, blocked or failing, has no share until it has a round again, and the other takes it
over from its next round. Planned apart, the two would sweep the same busy channels one after
the other, each would keep every channel within fifteen seconds by itself, and at an interval of
two seconds neither would have room for anything else.

And a round with no room for the busy channels, at an interval too short for the card or shared
out between cards, sweeps the whole of the card's share instead, the oldest channels of it:
every channel for one card, half of them for each of two. Rounds of the oldest few would go
round them in turn, each paying the same few tenths of a second of asking and waiting, and take
longer about it. Once every fifteen seconds a round of the oldest measures again what a channel
takes, since rounds that were slow for a reason of their own can make it look dearer than it is,
and rounds of the whole share would never find that out.

On a synthetic card of 38 channels, at a tenth of a second a channel, a fifth of a second of
asking and waiting a round and a hundredth of the walk's own work after it, with something close
on four of the channels and a round a second, those four were swept every 1.3 seconds on average
and never more than two apart, and the other 34 every 11, never more than twelve apart. Sweeping
all of them takes four seconds on that card, so that none comes round more often than every
four. Two such cards at a round of each every two seconds did exactly as well as one at a round
a second, the second card going back to two of the busy channels each cycle: two cards want
twice the interval one does. At a round of each a second they have no room for the busy
channels, and sweep half of the channels each: every channel every 4.4 seconds on average and
never more than 5.2 apart, in cycles of 4.2 seconds, where each sweeping all of them takes them
round every four, in cycles of eight, and rounds of the oldest few alone would leave a channel
for up to 9.6. And when one of two cards at a round of each every two seconds stopped, the other
took its share over with no channel going longer than 13.8 seconds. Nothing of it has been
measured on a walk yet.

What it is worth to `--locate --watch` has been simulated, on streets invented for it and with
everything but the radio and the clock Enodia's own, in
[`samples/sweep_simulation/`](../samples/sweep_simulation/README.md). There `busy` at an interval of
two seconds showed you 2.3 m closer than sweeping everything every five, on each of ten streets, and
the new block two to three seconds sooner after a corner, on nine of them. About half of it is
answering more often and half is each answer heard over less walking. At one second it did no
better, since a round of five channels pays a quarter of itself in asking and waiting, and sweeping
everything back to back gained nothing at all. A model, not a walk, and a kinder street than any
real one.

With no `--interval` the planner chooses it, and from the other end: a round is a third of the
card's share of the channels, and the interval is what such rounds take the cards, with the same
fifth of it to spare. An interval asked for in seconds is a different round on every card. The
card of the simulation takes an eighth of a second a channel, the asking counted in, and the
card of the [second Dolores outing](../samples/dolores_busy/README.md) took half that. At `-t 1`
it swept thirteen of its 38 channels a round on average, where the simulated card sweeps five
and does worse for it, and at the two seconds that did best in the simulation, twelve channels a
round there, it would have swept two thirds of them, most of the way back to sweeping
everything. What the two have in common is the round. About a third of the channels did best in
the simulation, and a third is what the planner asks of any card: thirteen of 38, which the
simulated card takes every two seconds and the card of that outing would take every second, as
it was walked. Left to choose, `busy` did in the simulation what it does at two seconds, 8.3 m
off either way on the crowded street and 13.5 m against 13.1 on the thin one, and closer than
sweeping everything on every street of both. Two cards take a third of their share each, of half
the channels, so that a cycle of the two sweeps about what a cycle of one does. That a third is
the round to ask of every card rests on one simulated card, and on an outing that was walked at
it by the accident of its interval: no walk has set it against another round. And where no card
sweeps a round that was chosen for it there is nothing to choose by, so the interval is the five
seconds of a walk that sweeps everything: for the first round, and all along under a daemon that
cannot be told which channels to sweep, where `--sweep busy` is `--sweep all`.

It is the default, on the walk and with `--locate --watch`, because what has been measured of it
says it does as well as sweeping every channel or better, short of the one cost that comes of
hearing a third of the channels a round. In the simulation, left to choose its round, it came out
closer on every street. The [second Dolores outing](../samples/dolores_busy/README.md), walked
with it at a round a second, found its corners again by the clock 3 m off where the first
outing, which swept every channel, found them 4 m off; its seven blocks walked twice placed their
routers 12% of a block apart from one pass to the other, against 16%; and with one pass held out
at a time it was found 29 m off on average, against 38. The cost is in that last check too: a
round hears a third of the networks, ten a scan there against thirty, and 404 of the 2,507 scans
held out matched nothing, where none of the first outing's did, which is why `--locate --watch`
goes by its last scans together and not by one. None of it sets the two against each other on one
street on one day: they are two outings, on two days, and the first walked 24 of its 31 blocks once.

Only wpa_supplicant and iwd in developer mode can be told which channels to sweep, and
[the setup notes](setup.md) say how to start iwd that way. Any other daemon sweeps everything
whatever it is asked. The walk notices from what the kernel says was swept, and carries on: a
round that swept everything is recorded as one. It says so once on the screen when `--sweep
busy` was asked for, and not when it is only the default: the walk is then the one of `--sweep
all`, which nobody asked it to better, and the preflight's `channels` line is where the reason
is given, before the walk.

A round of some channels records what it heard on them, and nothing else. The daemon answers
with its whole view, and on the channels the round left out, that view is what earlier rounds
heard: iwd lists those networks with no age, since it has the kernel let go of whatever a scan
did not hear, and wpa_supplicant with an age older than the round, and goes on listing a network
on a swept channel for at least a scan after it was last heard. Recorded as the round's, each of
them would be heard again where the round ended, round after round. A network heard from the
channel beside its own is left out as well: it is heard there far below its level on its own
channel, which the round that sweeps that hears. So a round keeps the networks whose kernel
reading is on a channel it swept and no older than the round, and its `swept` says which
channels those were. The pace compares two rounds on the channels both swept, which for two
rounds a second apart are mostly the busy ones. A round that cannot say what it swept is
recorded as one that swept nothing and heard nothing: read as one that swept everything, it
would have every network on the channels it left out gone. That takes a radio whose kernel
stopped saying, and from then on every round sweeps every channel.

The map needs the opposite. A fingerprint is everything in view at one place, and a round of six
channels is not that, so the scans the map is made from, and the scans of a log that
`--locate LOG` reads, are filled in. On each channel a scan did not sweep, what the last scan to
sweep it heard there stands in, if that was no more than twenty seconds earlier. The busy
channels of a fingerprint are then the last second or two, and the rest up to twenty seconds
old, some twenty-five metres of street, where a sweep of everything spreads a fingerprint over
five seconds and six metres. The pace and the sightings are not filled in, since both take each
network where it was heard. A log whose scans do not say what they swept has nothing to fill in,
so every log from before Enodia 0.7.0 makes the map it made, the Dolores outing and the bundled
sample included.

`--locate --watch` sweeps the busy channels by default too, and plans its rounds with the same
planner: its cards scan one after another, as the walk's do, and a single `--locate` would be
only a first round, which sweeps every channel. Each scan is filled in as it comes, the same
filling the map's scans and a log's get (`LastHeard`, which `filled_in` is made of), and from
the very record `--log` writes, which holds what the rounds heard and not what they were filled
in with: the log read back with `--locate LOG` is filled in as the run filled it. The filling is
not for `--sweep busy` alone, either. A scan of every channel has nothing to fill in, so a watch
sweeping everything locates as it did before Enodia 0.8.0, except a scan that swept less than
the one before it, a sweep cut short or a card that refused, which is filled in on what it
missed, as `--locate LOG` fills it in.

What the watch does with its answers was all chosen on scans of every channel five seconds apart,
and two outings have been walked at a scan a second since. The pace was measured again on them, and
[changed](#a-walk-has-a-pace). The three scans before the last that settle a tie are a quarter of a
minute of walk five seconds apart and three seconds of it one second apart, and scans filled in a
second apart share most of what they hold, so they settle less: with a pass held out at a time,
656 of 2507 scans of one outing and 474 of 1783 of the other were on the right stretch with them,
and as many without. The band of the time said two answers in three and held 93% and 97% of the ones
those two gave, so it was [measured again](#how-far-off-an-answer-may-be) as well. Any walk taken
with `--sweep busy` and added to the map measures it, since `--check-map` holds its scans out filled
in, and its last column runs them as the watch does.

## A tie is settled by the walk, not by the scan

`--locate` placed one scan and nothing else: the fingerprints most like it, grouped by
stretch, and the stretch that matched best. When a second stretch matched nearly as well the
answer named both and said it was uncertain, which is honest and not much use standing at a
corner. Two corners of one neighbourhood can sound alike to a scan, the same
routers heard through the same walls from a block away, and a scan that reached the map through
`--locate LOG` had the scans before it two lines up in the same file, each of them unambiguous,
and never looked.

So a run of scans is placed by its last one, and the scans before it settle a tie. Each of them
names where it was, and of the two stretches the last scan cannot choose between, the one those
scans were on, or one sharing a mark with it, is the one the walk supports: a walk does not
jump a block in five seconds. Nothing else changes. A scan the map does not know stays unknown,
since the scans before it choose between two answers that each cleared the floor and never make
one up, and a tie they cannot break, because they were unknown too or torn the same way, stays
a tie and is reported as one. A fresh scan stands alone, having nothing before it, unless
`--locate --watch` is keeping the run, in which case each scan is placed with the ones taken
before it as they happen. And `--check-map` reports each way of using the run beside the scan
alone, in columns of their own, so that what the walk adds is measured rather than assumed.

## A walk has a pace

A scan says which stretch you are on well, and where along it less well. On the sample, 22 of 129
steps between two answers in a row moved faster than anybody walks, and in a live run that is a dot
that jumps thirty metres and back in ten seconds. So `--locate --watch` follows the place along the
stretch with a filter of constant speed, a Kalman filter in one dimension: each scan moves the
answer by how much it disagrees, weighed against how sure the walk so far is, and the speed is never
more than a walk's. The filter never chooses the stretch: that stays with the scans (`tie`, `path`),
and the filter only follows the place along it, taking the walk over through the mark two stretches
share and starting again from the scan after any other change, a gap of half a minute, or a stretch
of no known length.

How soon the answer gives way to scans that disagree is set by how hard the walk is taken to speed
up or slow down. Up to Enodia 0.12.0 that was 0.1 m/s², chosen out of 0.1, 0.3 and 1 on the sample
and on the first Dolores outing, with a pass held out at a time. It took out the most jumps, 22 down
to 6 on the sample and 5 down to 2 of 55 on the outing, and left the mean error where it was. Both
had a scan every five seconds, where each had 44% of the say in where the answer went. With a scan a
second, as `--sweep busy` takes them, each had 11%, and the dot trailed behind whoever carried it.
At 1 m/s² it is 83% and 31%.

So it was measured again, with each of the three Dolores outings located from the maps of the other
two as the watch runs them, and with two rides made out of the third. Its scans are some three
metres apart, and a ride takes, each second, the one nearest to where it would be by then. How far
off the answers were, on average:

| | September, each 5 s | December, each 1 s | the third, 10 km/h | a bicycle, 18 km/h | a car, 11 to 43 km/h |
|---|---|---|---|---|---|
| each scan as it comes | 19.2 m | 13.9 m | 15.1 m | 15.4 m | 15.7 m |
| 0.1 m/s², up to 0.12.0 | 20.6 m | 15.2 m | 17.1 m | 23.9 m | 29.0 m |
| 0.3 m/s² | 19.7 m | 13.7 m | 14.6 m | 18.4 m | 23.3 m |
| 1 m/s², the default | 19.4 m | 13.4 m | 13.9 m | 15.1 m | 18.4 m |
| 3 m/s² | 19.3 m | 13.4 m | 13.9 m | 14.4 m | 16.3 m |

At 0.1 every one of them was further off than with no filter at all. At 1 the three outings came
nearer by 1.2, 1.8 and 3.2 m, each of them by more than nothing in 95 of 100 resamplings by the
minute, and wherever a scan came every second, short of the car, the answers were nearer than each
scan as it came. At 3 the outings were within 0.1 m of that, and less steady.

Steadiness is what it costs, and it is most of what a filter is for. From one scan to the next of
the December walk the answer moved 3.6 m more or less than the walker did, where it had been 2.8 m
at 0.1 and is 8.4 m with no filter. With a pass held out at a time, 24 of 601 steps of that outing
are faster than a walk, where 2 were and 122 are with no filter, and 17 of 129 on the sample, where
6 were. The speed the live map gives is the filter's too: on that walk it was 0.7 m/s from the
walker's, where it had been 0.4.

One measurement went the other way. In
[the simulation of `--sweep busy`](../samples/sweep_simulation/README.md) the answers are 0.4 to
0.9 m further off than they were at 0.1 on the street with few routers, and within 0.1 m of it on
the crowded one. What a scan gets wrong there is chance, which a slower filter averages better. On
a real street most of it is a bias that the scans beside it share, which no filter averages away,
and what is left of a slower one is that it is late.

The most the speed is taken for, 2.5 m/s, hardly matters to where the answer is. The bicycle's were
15.1 m off with it and 15.2 m with `--max-speed 7`, and the car's 18.4 m and 18.2 m. It does cap the
speed the live map gives. Nearest in the car was no filter at all, and a stronger step after it,
which it [has now](#a-bicycle-and-a-car-have-a-pace-of-their-own). These rides leave out the ground
a scan covers while it sweeps, some ten metres at the car's fastest. The script and its numbers are
in [`samples/dolores_gps/`](../samples/dolores_gps/README.md).

## A bicycle and a car have a pace of their own

What ails the pace of a walk in a car is not the speed it is capped at. It is how soon the answer
gives way to the scans, which goes by how hard whoever carries it speeds up and slows down. 1 m/s²
is somebody walking, and a car that pulls away from a corner leaves that behind. So a run is told
how somebody goes, with `--travel`, and three things go by it:

| `--travel` | speeds up or slows down by | at the most | an answer may be off by | and by each second it is held |
|---|---|---|---|---|
| `foot`, the default | 1 m/s² | 2.5 m/s | 10 m | 2.5 m more |
| `bicycle` | 3 m/s² | 8 m/s | 15 m | 5 m more |
| `car` | 5 m/s² | 17 m/s | 20 m | 10 m more |

The last two are [how far off an answer may be](#how-far-off-an-answer-may-be), and up to 15 m more
the worse it matches, for all three.

Nobody has ridden with Enodia and a GPS yet, so the rides are made. They are made out of the two
outings with a scan a second: December's, which was walked, and the third, which went at some
10 km/h. A ride takes the streets of its outing at a speed for each block, slows down for the
corners where it turns, and waits at some. Its scans are put together channel by channel, each as
the outing heard it nearest to where the ride is by then, since a scan takes half a second to sweep
its channels and a car is five metres further on at the end of it. What a scan did not sweep is
filled in from the ones before it, as on any run, which is how a car goes on hearing a street it has
left. Then each ride is located from the map of the other outing. An outing made again in this way
at the pace it really had came out nearly as it was: 16.7 m off against 16.8 m in December, and
14.9 m against 14.5 m on the third.

How far off the answers were, on average, on one walk and seven rides out of each outing:

| | December, foot | the third, foot | December, bicycle | the third, bicycle | December, car | the third, car |
|---|---|---|---|---|---|---|
| each scan as it comes | 16.5 m | 14.3 m | 21.3 m | 16.4 m | 24.4 m | 18.3 m |
| `--travel foot` | 16.3 m | 13.4 m | 24.6 m | 16.4 m | 31.3 m | 22.2 m |
| `--travel bicycle` | 16.2 m | 13.9 m | 21.5 m | 15.6 m | 26.2 m | 19.1 m |
| `--travel car` | 16.3 m | 14.1 m | 21.2 m | 15.8 m | 24.7 m | 18.6 m |
| `--travel auto` | 16.3 m | 13.5 m | 21.7 m | 15.6 m | 25.2 m | 18.7 m |

In a car, its own pace takes 6.6 and 3.6 m off what a walk's was wrong by, and on a bicycle 3.1 and
0.9 m, the last of which may be nothing: 0.0 to 1.6 m in 95 of 100 resamplings by the block. What it
takes off is lateness. At over 27 km/h a walk's pace had half of the answers over 37 and 26 m behind
the car, and a car's 25 and 15 m. No filter at all is as near as that, and less steady: from one
scan to the next the answer moved 9.7 and 8.8 m more or less than the car did, and 6.7 and 6.1 m
with it.

**It is on foot unless it is told.** To be wrong about it is no great matter in the way that is
easiest to forget: somebody who gets off and goes on with `--travel car` is 0.0 and 0.6 m further
off than with a walk's pace. That is why the menu keeps it for the session, and the panel says how
you are taken to be going, which nothing else on the page does.

**Or the run works it out**, with `--travel auto`, by how fast its answers move (`Speedometer`). Not
from one to the next: each is some fifteen metres off, and over a second or two that is the speed of
a car. It is an average over 45 seconds, from the middle of the older half of them to the middle of
the newer, of the answers as the scans give them. Kept to the pace of a walk, they would say that
whoever it is walks. On foot 99 in 100 of those averages were under some 10 km/h. On a bicycle half
of them were over 14, and in a car one in ten was over 30. So from 13 km/h on it is a bicycle, and
from 22 a car. The last row of the table is what comes of that. It took a bicycle for a car 7% and
24% of the time, and the answers were hardly any further off for it.

A car at a light goes no faster than somebody standing there. So the fastest average of the last
three minutes is what counts, which has the run take somebody for faster as soon as they are and for
slower only after a while. On a walk, a ride and another walk, it said that they had got in from 21
to 53 seconds after they had, and that they had got out from 144 to 178. This is how far off the
answers were while they went at over 14 km/h, by car between two walks, and in a car that stood in
queues, for one to three minutes at a third of its corners:

| | December, by car | the third, by car | December, in queues | the third, in queues |
|---|---|---|---|---|
| `--travel foot` | 36.6 m | 29.5 m | 36.8 m | 27.1 m |
| said at each change | 27.3 m | 23.8 m | 28.1 m | 21.2 m |
| `--travel auto` | 28.4 m | 24.4 m | 28.8 m | 22.4 m |

Little hangs on the numbers themselves. With averages of 30 or of 60 seconds, a bicycle and a car
from 11 and 18 km/h or from 15 and 26, or the fastest kept for five minutes, those four were from
0.6 m nearer to 2.2 m further off. What costs is to forget soon: kept for one minute, the car in
queues was 32.0 and 25.1 m off. The speed is that of the answers, and the GPS that `--gps` sets a
run against has no part in it.

**The rides leave out the car.** Its body is in the way of every signal, and the speeds were made
up, for streets with a corner every hundred metres. A ride with `--log` and a GPS beside it is what
would say, and `--locate LOG --gps` sets it against each `--travel` in turn, `auto` among them. The
scripts and their numbers are in [`samples/dolores_gps/`](../samples/dolores_gps/README.md).

## One scan does not say whether you are on the map

`--locate --watch` decides that by its last scans together (`OnTheMap`). It says where you are once
the scans of the last fifteen seconds match the map by 18% on average, each by the similarity of its
answer, and one that matched nothing as nought. It says that the map has lost you once three scans
in a row, over five seconds at least, have matched nothing. Until then the last answer is held: the
voice says nothing, the live page goes on showing it, in amber and with the time it was given, and
its panel says that the scans since matched nothing. While the map has lost you, a scan that matches
something is not shown, and the panel says how far short the average is. The line printed for each
scan says what that scan found either way, and adds "not enough to go by" when the run does not take
it. A blocked radio starts all of it again. The page greyed the answer while the radio was blocked,
as the last place known and not the current one, and a scan after that which matches nothing says so
at once.

One scan is misleading both ways. On the map, a round of a few channels hears a handful of networks
and can match nothing between two that do. In twenty minutes of `--sweep busy` along streets the map
knew, 82 of 1044 scans matched nothing, and the run, which went by each of them, said "Not on the
map" 32 times, 23 of them after one scan or two, with the street named again a second or two later.
Off the map, the routers of the last mapped block are heard a block or two further on, and now and
then well enough to clear the floor. Up to Enodia 0.12.0 it took three misses in a row to lose you,
which at a scan a second is three seconds, and a single match to find you again.

What to take instead was measured on the three Dolores outings, each located from the maps of the
other two as the watch runs, on the ride in a car made out of the third, and on December and the
third from September's map alone, which was ten and thirteen weeks old by then. Off the map there is
less to go by. The third outing left the streets of the other two three times, for 241 scans more
than 50 m from any of them. And every scan was looked up again without anything the map had from
within 100 m of it, which is being off the map with the very same scan. How often the run showed a
place:

| | up to 0.12.0 | the default | lost under 18% | lost after 3 misses alone |
|---|---|---|---|---|
| on the map | 99.3 to 99.6% | 98.8 to 99.2% | 97.7 to 98.6% | 98.5 to 99.0% |
| on the old map | 98.2 and 98.5% | 95.4 and 97.7% | 86.3 and 84.3% | 92.1 and 91.6% |
| times it stopped on them, in all | 46 | 11 | 49 | 35 |
| with nothing in the map within 100 m | 24 to 34% | 5 to 13% | 3 to 11% | 5 to 13% |
| more than 50 m from the map | 28% | 15% | 12% | 12% |
| the same in a car | 26% | 20% | 19% | 14% |
| seconds to stop, on leaving it | 4, 0 and 5 | 14, 1 and 7 | 6, 3 and 7 | 4, 0 and 5 |

The average was tried first for both, to find you and to lose you, and that is no good on an old
map. A map matches worse the older it is, on every one of its streets: half of the third outing's
scans matched the two maps by less than 43%, and September's alone by less than 27%. So it lost one
scan in seven there, and the answers it left out were as good as the rest, 22 and 33 m off against
24 and 33. Matching poorly is no sign of having left, so only matching nothing loses you. And now
that coming back takes more than one match, three misses are too few of it at a scan a second. With
five seconds of them the run says "Not on the map" while on it a quarter as often as it did.

What it costs is a place shown less often on the map, by up to 1%, by 1 to 3% on the old one and by
2% in the car, and a few seconds more to say that you have left it, fourteen at the most where it
was six. And between 15 and 50 m from the nearest mapped block, where the answers were 31 and 49 m
off and most of them no further than the band of the time said, it gives one two times in three,
where it was nine in ten. What is still shown off the map is near it: past 100 m, where a place was
given 19% of the time, there is none. The values were chosen on these same outings, and all that is
really off the map in them is three stretches of one. The script and its numbers, with other values
of each, are in [`samples/dolores_gps/`](../samples/dolores_gps/README.md).

A held answer is not as good as one the scan gave, and the longer it is held the worse it is. So it
is drawn in amber, like an uncertain one, on the page and on the line of the run on the terminal,
where up to 0.14.0 it was blue. On the map of the terminal every answer is amber, and the panel has
HELD and how old it is. And with no GPS to say what is wrong, `n` on the terminal stops at it too. This is the
third outing on the maps of the other two, by its GPS:

| what the answer was given on | answers | wrong | how far off |
|---|---|---|---|
| the scan | 927 | 7% | 16 m |
| the scan, uncertain | 543 | 11% | 15 m |
| held over one scan that matched nothing | 31 | 19% | 30 m |
| held over two | 14 | 36% | 47 m |
| held over three or more | 11 | 73% | 104 m |

They are few. On the map of either outing alone there are more of them, and the order is the same.
Without an answer, what is left is a grey dot where the last one was, and nothing said how old it
was: 34 seconds in the middle case and 72 at the most, with the GPS 106 m away by then, which is a
block. Now the panel says it. The script is `check_held.py`, in the same place.

With `--match signal` it is as it was: three misses in a row lose you and any match finds you. Its
similarities are on a scale of their own, far lower, and it says "not on the map" far more often as
it is.

None of this bends *Not knowing is an answer*. Nothing is placed that the map did not place: what is
held is the last answer the map gave, said once already, and dated on the page as it was given. The
scan that matched nothing is still one that matched nothing, in the terminal and in the log that
`--locate LOG` reads back.

## How far off an answer may be

A dot says where, and nothing about how far off. So the streets around it are shaded as far as the
answer may be off by, two times in three. On foot that is 10 m, and 15 m more for all the similarity
short of a perfect match.

Up to Enodia 0.14.0 it was 20 m and 60 m more, chosen on the first real outing alone. It promised
two in three and held nearly all, and a band that takes in most of the block and its corners says
little that the dot did not. So it was measured again, on the two outings with a scan a second, each
located from the map of the other as the watch runs it, and on [the rides made out of
them](#a-bicycle-and-a-car-have-a-pace-of-their-own). How many of the answers it held, and how wide
it was on average:

| | December, foot | the third, foot | December, bicycle | the third, bicycle | December, car | the third, car |
|---|---|---|---|---|---|---|
| up to 0.14.0 | 98%, 54 m | 99%, 53 m | 97%, 54 m | 99%, 54 m | 94%, 55 m | 98%, 55 m |
| as it is | 69%, 19 m | 76%, 18 m | 67%, 24 m | 79%, 24 m | 68%, 30 m | 81%, 29 m |

Each is the narrowest, in steps of 5 m, that held two in three on both outings. With 5 m less it
held 51 and 58% on foot, 53 and 67% on a bicycle, and 56 and 70% in a car. It is wider on wheels
because the answers are later, whatever the pace, and it holds about as many with
`--no-walking-pace`.

**What there is to go by is little.** A match that is more alike is nearer, but not by much. This is
how far off two in three of the answers that a scan gave were on foot:

| similarity | under 30% | 30% to 40% | 40% to 50% | 50% to 60% | 60% and up |
|---|---|---|---|---|---|
| December | 26 m | 20 m | 16 m | 14 m | 11 m |
| the third | 19 m | 16 m | 15 m | 14 m | 13 m |

That is where the 15 m come from, and why they are not 60. The first answer at hand was another one,
the walking pace's own: the filter that keeps an answer to a pace carries a variance of where along
the stretch you are, and a band that wide was one line of code. It says less still. Of December's
answers, two in three were within 14 m where it was surest, within 15 m in the middle, and within
21 m where it doubted most, a third of them each. Of the other outing's they were within 15 m in all
three. A pass placed on the block next door is placed there consistently, scan after scan, and
consistency is what the filter measures. It knows that it agrees with itself, not that it is right.

**An answer gets worse while it is held**, since whoever it is of goes on meanwhile. So the band
grows by each second of it: 2.5 m on foot, 5 m on a bicycle and 10 m in a car. On foot it held 64 of
127 such answers in December and 48 of 67 on the third, and would have held 50 and 41 if it did not
grow. The first is short of two in three, and so are the rides made out of December's, with 76 of
134 and 69 of 121. They are few, and they are drawn in amber.

**It is for a block the map has.** Off the map it is wrong. Of the third outing's scans taken 15 to
50 m from the nearest block that December's map had, 61 were given a place on it, 53 m off on
average, and the band held one of them, where the one up to 0.14.0 held 48. Nothing in the scan says
that it is one of those. A band wide enough for them is one that is too wide for the rest, and the
rest are twenty times as many.

`--check-map` counts it on every map, in a row of its own, and on a map of one outing it comes out
low for that same reason. A block that was walked once is not in the rest of the map while that walk
is held out, and its scans land on the block next door, 29 m off in December and 25 m on the third.
The band holds 33 and 40% of those. Of the ones on the blocks that the rest of the map still has it
holds 55 and 91%, 69% between the two. The synthetic sample holds a quarter, because its noise is
its generator's and follows nothing. Both outings were made in one town, and the values were chosen
on them, so the next one is the first to test it: the report of a run set against a GPS counts how
many it held.

The band is drawn on every mapped street as far from the dot as the answer may be off by, in a
straight line, because a straight line is how the check measures when there are coordinates: a band
along the street alone, round a corner, would claim more than the check counts. It is not drawn for
the signal, whose similarities are on another scale, nor for networks weighed alike, since it was
measured for neither. And the spread the report gives, of the walks behind an answer, is given only
when there are two of them. With one walk it was always nought, and a nought reads as certainty.

## A corner is somewhere too

An answer used to say `between "A" and "B", 97% of the way` three metres from B, with an error
of twenty. That is a precision nobody has, and the true answer, the one somebody standing there
would give, is the corner. So an answer within 15 m of a mark is said as that mark, `at the
corner of "B"`, or `at "B"` when the mark is a place rather than a corner of two streets. The
distance was measured, not chosen: holding out each group as `--check-map` does, placed by the
middle of the matches and at the walking pace of the time, and asking how far the scan really was
from the corner the answer named.

| said at a corner within | the scan within 25 m of it, sample | the Dolores outing |
|---|---|---|
| 10 m | 12 of 15 | 58 of 99 |
| 15 m | 21 of 26 | 126 of 200 |
| 20 m | 24 of 36 | 187 of 287 |
| 30 m | 37 of 57 | 217 of 373 |

On the sample, anything past 15 m adds corners that are wrong more often. The real outing is
flat either side, 63% at 15 m and 65% at 20 m, and it is one outing whose held-out passes begin
and end at corners, so it is the sample's curve that sets the number, and the real one that says
the number is not harmful. As the watch runs now, by the levels and at the pace it has since, both
fall steadily, from 78% and 73% within 10 m to 58% and 56% within 30, and 15 m is right two times
in three on each. A stretch with no length written down takes a block to be a hundred metres.

It is how an answer is said and nothing more. The dot on the live map stays where the estimate
is, and the reconciliation keeps the exact fraction, since there the fraction is what was worked
out and the report is about the working. One consequence is taken on purpose: two stretches that
meet at the corner an answer is at, tied, are not a doubt about where you are, and `at the
corner of "B", uncertain` said a thing and took it back. They are no longer reported as a tie.
It is rare, none on the sample and 9 of 75 uncertain answers on the real outing when it was
measured, 13 of them as the watch runs now, and it is the case where the old report contradicted
itself.

## Two cards hear one street differently

Two cards hear the same network several dB apart, and `--match signal` compares levels: six
decibels multiply every similarity by 0.55, `exp(-6/10)`, and a street the map knows comes back
"not on the map". Matching on which networks are in view looks at no levels at all, so a card's
offset changes nothing there, not one answer on either map; nor does it move an access point,
since the reconciliation's weights are normalised and a constant offset cancels out.

The offset can be learned on the run without being told anything, because the level-free
matching already knows where you are. Wherever it is sure, the levels this card heard are set
against the ones the map kept at that spot, and the median of the difference is the offset.
Which pairs to count is where it went wrong twice. Chosen on this card's reading, a card that
misses its faintest networks keeps only the readings that came out high, and the offset came out
short, 3 and 5 dB for a card 6 dB low. Chosen on the map's reading, the map's strong readings
were partly the luck of that day, which regresses on this one, and it came out long, 8 and 9 dB,
and 1.5 and 4 for the very card that built the map. Chosen on the mean of the two, neither
side's luck decides which pairs count, and it came out right. On the Dolores outing, held out
as `--check-map --card-offset` holds it, by signal:

| the card | by signal, as it reads | calibrated on the run | learned |
|---|---|---|---|
| the one that built the map | 63 / 35 / 37 m | 63 / 34 / 37 m | +0.0 dB |
| reading 6 dB higher | 64 / 66 / 35 m | 63 / 34 / 37 m | +6.0 dB |
| reading 6 dB lower | 64 / 76 / 36 m | 63 / 34 / 37 m | -6.0 dB |

On the right stretch, not on the map, and the mean error. Calibrated, the three cards come out
the same, and the map's own card is left where it was. It takes thirty pairs, the first half
minute of a walk.

Two things were tried and left out. A card that is deafer than the map's misses networks the map
has, and ignoring the map's networks below what this card can hear helped one map and hurt the
other, the sample's error going from 27 to 30 m: not a correction yet. And the offset is not
kept between runs, since it is against the card that built this map and is wrong for any other,
and learning it again costs half a minute.

A real walk was less kind to `--match signal` itself than the simulation. It lost 38 of 111
scans on streets the map knows, where matching on the networks lost none. The levels differed
from the mapping day's by anything from +4 to +19 dB from one network to the next, which no
single correction fixes, and the way the laptop was carried may be why; that is not yet known.
The run had also begun indoors, beside a router the map had only heard from the pavement, and
that taught the calibration a difference that was not the card.

The Dolores outings have since said the same. With each of the first two located from the other,
matching by signal found no place for 2,337 of the 3,025 scans, where the networks found none for
261, and where both answered it was no nearer. With each of the three located from the other two it
was 3,276 of 4,808, against 351. So it is experimental: it stays to be compared, and it is not what
a walk should use.

## Where along the block, from the levels

The place along a stretch is the middle of the fingerprints that matched a scan, which is only
as fine as they are. `--along levels`, which is the default, turns instead what the map heard
along the stretch into a direction at every point of it, of how near each network sounds there,
and puts the answer at the point whose direction is nearest the scan's. The stretch is still
the matching's, unless the matching could not choose between two and nothing else did: then
the levels choose ([which of two stretches](#which-of-two-stretches-from-the-levels)).

It began from a measurement that was wrong. Counting only the answers that landed on the right
stretch, the ones near a corner looked pulled thirty metres towards the middle of the block on
the Dolores outing. But near a corner the answers that went past it, into the block next
door, are exactly the ones that would have said otherwise, and leaving them out left only the
ones inside. Counted whole, and measured through the corner:

| near a corner, a fifth of the block from it | on the stretch | past the corner | together |
|---|---|---|---|
| the sample | 55, +18.8 m inwards | 8, -31.3 m | +12.4 m |
| the Dolores outing | 13, +33.6 m inwards | 193, -23.6 m | -20.0 m |

The sample's pull inwards is real. The real outing's answers mostly go past the corner, since 24
of its 31 blocks were walked once and holding that pass out leaves nothing on the block.
`--check-map` reports this as "pulled in, near a corner" in every column now, flag or not.

Two choices in the fit made it worth trying, and both have stayed. It is a local linear fit and
not a local average, because an average near the end of a block has data on one side only and
bends every point towards the middle, which is the pull being taken away. And it compares
proportions and not what the levels read, so a card reading six decibels low lands in the same
place and it needs no `--match signal`. A stretch that says nothing about one point over another
leaves the answer where the matching put it.

What it compares is what changed, once a second outing could say. The first version fitted a
curve of each network's level along the block, in decibels, with a network not heard taken to
be there at -95 dBm, and put the answer where the scan's levels fitted the curves best once
their mean difference was taken out: every network counted the same, and so did every decibel.
Now each level is turned into how near it says its network is, by the `signal_weight` that
places access points, so thirty decibels quieter is ten times further off; each network is
weighed by the root of its rarity, which makes it its rarity in the product, as in the matching;
and the answer is the point of the largest cosine between what the scan hears and what the map
heard there. A network heard at the floor counts for next to nothing beside one heard across
the street, and one not heard for nothing. Held out as `--check-map` holds them, by networks,
the mean error, the median and the pull near a corner:

| | the middle of the matches | the curves | the directions |
|---|---|---|---|
| the sample | 23 m, 21 m, +12 m | 23 m, 21 m, +11 m | 23 m, 22 m, +11 m |
| the two Dolores outings, each held out from the other | 24 m, 20 m, -4 m | 18 m, 13 m, -5 m | 15 m, 11 m, -6 m |
| the September outing, a pass at a time | 38 m, 35 m, -21 m | 33 m, 29 m, -13 m | 32 m, 28 m, -13 m |
| the December outing, a pass at a time | 29 m, 24 m, -14 m | 28 m, 22 m, -13 m | 26 m, 21 m, -11 m |

Across the two days, which is the question anybody asks of a map, the directions placed the
December walk 15 m off on average where the curves placed it 18 m off, and the September walk
18.6 m off against 19.3. A pass at a time they gain a metre or two on each outing, where most
answers are on the next block and the best any can do is that block's corner. On the sample
they change nothing that matters, and the sample's radios were made by a model much like the one
the fit draws, which is a reason to trust it less, not more, where it does well. They move the
answer more from one scan to the next: 10 of 52 steps faster than a walk in September where the
curves had 8, and 124 of 599 in December against 114; kept to a walking pace, as `--watch` kept
it at the time, that was 3 of 55 and 5 of 601, where it had been 3 and 1.

Only what the scan could have heard is set against it, as in the matching ([a channel nobody
swept is not an absence](#a-channel-nobody-swept-is-not-an-absence)): a network the map heard on
a frequency the scan did not listen on is left out of what the map heard along the stretch, which
is fitted again without it. Counted, it was a silence nobody listened for, and it took a card of
one band towards wherever the other band sounded faintest. A map did not say yet what its own scans
had swept, and those are the ones that `--check-map` holds out, so it was measured with
the held-out scans cut down to their 2.4 GHz networks, as a card of that band alone would have
heard them. On the December outing, where over a third of what the map heard was on 5 GHz, a
pass at a time, the mean error went from 30.0 m to 29.5 m: of the 1268 answers that moved, 710
came nearer and 558 went further. With every band the same scans are 25.8 m off. Across the days
it is too little to tell: the September outing, held out from the December one, went from 19.8 m
to 19.5 m over 461 scans, and the December outing, held out from the September one, five
centimetres the other way, since that map kept no frequency for six in seven of the networks its
fingerprints heard.

The rest was measured before it was kept. A local average in place of the line did as well over
every answer across the days, 15.3 m against 15.4, but by putting answers near the end of a
block at its corner, which suits the ones that landed on the next block: on the right stretch
the line was the nearer, 10.8 m against 11.3, and it puts a scan five metres from a corner
within a metre of it where the average put it at the corner. The width, the path loss exponent
and the rarity were each the best of what was tried across the days, though not by much: widths
of 6 to 24 m, exponents of 2 to 4, and no rarity at all, all came to between 15.4 and 15.7 m.
Both outings are the same streets, and what they are measured against between the marks is the
reconciliation's own placing, which is why the flag stayed experimental until a third outing,
with all of this left as it was and a GPS of its own, decided it
([the third outing](#the-third-outing-against-a-gps)).

## Which of two stretches, from the levels

When the matching cannot choose between two stretches, the answer names both and says it is
uncertain, and [the walk settles it](#a-tie-is-settled-by-the-walk-not-by-the-scan) when it can.
With `--along levels`, a tie the walk did not settle, because there was no walk or it was torn
the same way, is put to the levels: what the scan hears is set against what the map heard along
each of the two stretches, as it is along one, and the answer goes to the stretch where it fits
better, at the point where it fits best. It is still a tie, and still said to be one, with the
other stretch named beside it: the levels choose which of the two is said first and where the
answer is drawn, not that there is no doubt. When the two fit alike, or either has nothing to
fit, the matching's first stays first. A tie the walk settled stays as the walk settled it, since
the walk is evidence that the levels of one scan are not.

Measured as everything else here, by `--check-map` with the flag, by networks:

| | on the right stretch | far off | mean error | median |
|---|---|---|---|---|
| the two Dolores outings, each held out from the other | 2019 → 2216 of 2764 | 8 → 0 | 15.4 → 13.5 m | 11.3 → 10.1 m |
| the September outing, a pass at a time | 66 → 78 of 518 | 0 → 0 | 32.1 → 31.6 m | 28.4 → 28.2 m |
| the December outing, a pass at a time | 654 → 656 of 2103 | 10 → 5 | 25.8 → 25.5 m | 21.0 → 20.8 m |

Across the days it moved 474 answers to the other stretch of their tie: 306 from the block next
door to the right one and 113 the other way, 47 from one block next door to another, and 8 that
had landed far off to the right block or next to it. The September walk, located from the
December map, came to 16.2 m from 18.6, and the December walk, located from the September one,
to 12.9 m from 14.7. Every other column of the report, by signal, settling ties, choosing the
path, at a walking pace and calibrated, has a lower mean error with it on all three maps, by 0.1
to 2.2 m, though by signal, choosing the path and calibrated it put 7, 10 and 3 fewer answers on
the right stretch of the December outing. The answer jumped about as often as before: kept to the
walking pace of the time, 4 of 65 steps were faster than a walk in September and 2 of 601 in
December, where 3 and 5 were. On the sample it puts one or two answers more on the right stretch in all but one
column and leaves the errors as the report rounds them.

Choosing among every stretch that matched, tie or not, which is how the idea came, did no better
across the days, 13.6 m, and changed 655 stretches to do it, 205 of them from the right block to
the one next door. A pass at a time its mean errors were a few decimetres lower than these, 31.2
m and 25.3 m, but it took 16 answers off the right stretch of the December outing, where settling
the ties alone put 2 on it. A stretch the matching was sure of stays the matching's. Like the
rest of the flag, it waited on the third outing.

## The third outing, against a GPS

The measurement the two sections above waited for was made on 2026-12-23: 28 minutes and 4.9 km of
the same neighbourhood, 1783 scans with `--sweep busy`, and a phone's GPS logged beside them the
whole way. The matching, the levels and the channel planning were left as they were when the second
outing chose them.

**On its own.** The map was made from this outing and nothing older. Its crossings are the 51 times
the GPS went past a corner OpenStreetMap draws, each within 6 m of it, at the moment it was nearest,
and the scans between them were placed by the clock, which put them 4.1 m from the GPS on average.
The phone's own hotspot, which went along, was taken out of the log first. Nine of the 41 blocks
were passed more than once, and each pass down them was held out and located from the rest, by
networks, each scan alone, the error being to where the map itself had put the scan:

| 597 scans, on the nine blocks | the middle of the matches | the levels |
|---|---|---|
| mean error | 14.8 m | 9.2 m |
| median error | 11.5 m | 5.5 m |
| nine in ten within | 30 m | 23 m |
| on the right block | 435 | 474 |
| on another street, and not in the errors | 5 | 4 |
| not on the map | 19 | 19 |

`--check-map` counts the other 32 blocks as well, where holding the only pass out leaves nothing on
the block and the best answer is the block next door. Over all 1783 scans it gives 25 m by the
middle and 19 m by the levels, with 404 not on the map either way. So the levels are now the
default, and `--along matches` is the other way.

**From the older maps.** This is the check the sections above had planned, and it is the weaker one,
because the maps were not made the way this outing was: the September and December walks had no GPS,
their crossings were marked with the headset button and their scans placed between them by how the
networks changed, and September swept every channel every five seconds. What it measures is those
maps as much as the levels. Against where the GPS was as each scan was taken, over the 1448 scans
within 15 m of a block those maps know:

| | the middle of the matches | the levels |
|---|---|---|
| mean error | 23.6 m | 15.0 m |
| median error | 21.7 m | 12.7 m |
| on the block nearest the GPS | 960 | 1016 |
| not on the map | 45 | 45 |

The levels came nearer by 8.7 m on average, and by 7.6 to 9.7 m in 95 of 100 resamplings of the
outing by whole minutes. Of the 335 scans further than 15 m from a mapped block, 124 were given a
place on one, by either way.

What neither says. The passes of the first check are minutes apart on one night, so it is the map
recognising the same evening, and another day should be expected to do worse. How much worse, on
maps made this way, needs another outing made this way. It is one neighbourhood. The GPS claimed 7.6
m for most of the walk, so part of every error is its own. It was faster than a walk, about 10 km/h
at the median. No corner was marked on the way, so nothing here went through `--geotag`, which was
the plan. The outing,
its GPS and the script that measured all this are in
[`samples/dolores_gps/`](../samples/dolores_gps/README.md).

## A run set against a GPS

`--check-map` measures a map against itself. Where a scan was taken is where the map has it, which
is as good as its notebook, and a scan from a block that nothing else in the map went down is held
out like any other, so it cannot say how often a run names a place where it should name none. That,
and how far off a live run is, had been measured by the scripts of one sample, on that sample.
`--locate LOG --gps GPS` measures them on anybody's walk, and how far behind you the run was too.

**The GPS measures, and nothing else.** No answer has anything of it. A run that took a hint from
the GPS would be nearer to it, and would say nothing of what the radios can do alone. With `--watch`
the log of the GPS is read while the run goes, but only once each answer is worked out, and nothing
of it goes back. The third outing was gone through again in four parts, by a made-up card and with
the log of the GPS growing as it had then, once with `--gps` and once without: each of the 1,759
answers was the same.

**What is measured is what was on the page.** The command and the check go through one piece of code
(`LiveRun`): the tie settled by the scans before, the levels, the pace, whether the run is on the
map, and the last answer held over a scan that matched nothing. Two copies of that would have come
apart the first time one was changed. The third outing's scans were given to the command by a
made-up card, with its radio off for six cycles, and the log it wrote was read back: each of 2,367
answers was the same, by default, with the signal, and with the path, the middle of the matches and
no pace together.

**An answer waits for the position after its scan.** The last position to have arrived as a scan is
taken is about a second old, which on the third outing was 3 m back and in a car would be 13 m, and
would be counted against the run. So a scan is set against a point between the position before it
and the one after. In a log both are there. While the run goes the second is yet to come, so what
the page says is of an earlier answer, and it gives the time of it. On the third outing, at a scan a
second, that was nine times in ten the one before or the one before that, and never over four back.
The diamond is the last position there is, so what the eye sees between it and the dot has that
second in it, and the figure in the panel does not.

**The two reports are one.** What a run prints as it ends is worked out over again from the
beginning, by what goes through its log afterwards. In those four parts the two had the same figures
but one: how well the clocks agree, which the run judges by the positions that came while it ran and
the other by the whole log. The scans still waiting at the end are left out, since the report would
have them as taken with no GPS.

**A walk that is in the map is left out of it.** Each of its scans would find itself, and the
report would be of how well a map remembers. The walk is known by the token it wrote, as anywhere
else, so it is found whatever its notebook had it called.

**The block is judged by where it is.** By the names, the block the run gave was the one nearest the
GPS for three answers in four, and nearly all the rest were the next one, past a corner: where two
blocks meet, which is nearer is a matter of a metre or two, and the GPS is off by more. So the right
block is any that the GPS was within 15 m of.

**How far behind it runs is measured along the way.** The distance between an answer and the GPS is
mostly the matching landing here or there. What is left of it on average, along the way
somebody was going, is the run being late, and a delay put on purpose into a made-up run comes back
as it was put, to within a metre. But the answers of one block are off together, so a scan a
second is not a measurement a second. The report takes each minute as one, says how much they leave
in doubt, and says nothing with under ten of them.

Of the third outing, on December's map, it says that a scan taken on a mapped block was given a
place 97 times in a hundred, on the right block 93 times in a hundred, 13 m off on average and 3 m
behind, give or take 3. More than 50 m from any mapped block it still gave a place to 3 in a
hundred. The band held 1,092 of 1,411 answers, 77 in a hundred, and [promises two in
three](#how-far-off-an-answer-may-be). The GPS put its own error at 8 m, and no figure here is
better than that.

## A run gone through again

The live page has an answer on it for as long as the next one takes, and the report is of a whole
run at once. Neither lets anybody go back to where a run went wrong and see what it had to go by. On
the map of the other two, 164 answers of the third outing are wrong by the GPS, in 74 places, and it
took a script to look at any one of them. `--locate LOG --tui` stands still at any scan, and goes to
the next of those places at the press of a key.

**The screen works out nothing.** The report and the screen are given the same answers, by the same
code (`Rerun`), and each scan comes with what the run knew as of that scan and forgets by the next
one. The 1,783 scans of the third outing were set against its GPS both ways, on two maps, and each
came out the same.

**There is one view of a scan.** There were two, one for seeing where a walk went and one for finding
out why an answer was wrong, and `d` went from one to the other. Nearly all that they had was the
same, under other names and in other colours, and what only the second had was half a dozen figures
and the graph of the run. So those are in the first, and where there is no room for them all, the
ones that say the least go first. The map can still have all of the screen,
with `f`.

The dot has the colour of its trail whatever the run made of its answer, so that it is seen at once
which of the two is whose, and what the run knew of the answer is a word in the panel. PLACED there
says that it had one, and not that it was right. That is for the GPS to say, and it is said under
it, after an `x`.

**A walk is gone through again whole.** `,` changes the options that the answers come from, and
it is the whole walk that is worked out again, from its first scan, since each answer goes by the
ones before it. So it is what the command would have said with those options, and not the old run
with another end. It is set against how it was first, over the scans that both have been through.
A run that goes on has the same key, and there it is the other way about: what was said stands,
and the options hold from the next scan (*A run looked at while it goes on*). What was heard
cannot be chosen afterwards, so how the channels are swept is not among those of a log.

That is chosen while the run goes on, which is the other half of `,`. Each scan says what it swept,
so an answer goes by what was listened to whatever was asked for, and a log with two ways of
scanning in it is worked out again as it was. A change waits for the scan that is going on, since
the planner is in use until it ends, and is written as the `capture` of the first scan it is of.

**What to show is chosen where it is shown.** `--tui` with nothing named opens on the files there
are: the map, the walks, the GPS that was on during each, the streets. It finds them as the
assistant does and runs what the flags run, with the arguments of the command line and the choices
on top, so there is one way of doing each thing and the screen is a way of filling it in. It says
the command it comes to, for whoever wants it in a script. Nothing is typed there: a file that was
not found is named with its flag. And which GPS was on during a walk is read off the log of each
GPS, which takes seconds, so it is looked for when somebody has stopped at a walk and not at each
one they go past.

**Nobody waits for the end to see the beginning.** Half an hour of scans is some twenty seconds of
work. It is done four hundredths of a second at a time, between one look at the keyboard and the
next, with no threads, and whoever asks for the last scan is taken there as it comes.

**What goes wrong is a place and not a scan.** Scans a second apart are wrong together, so `n` goes
to where an answer starts to be wrong, or starts to be wrong in another way, and not through each of
the ones that follow. With no GPS nothing says that an answer is wrong. Then it goes to where the
run itself had doubts, and the key is not said to do the same.

**No answer is told from another by a colour alone.** Whoever cannot tell the red from the green, or
has asked for no colours, has it in a word or in the shape of a mark: the `x` before what is wrong,
the broken line where the run was uncertain or held its answer, the diamond that is no dot. What
goes with the colours is which of two trails is whose and the shade on the streets an answer may be
on, and how far those go is in the panel as a figure.

**What else a scan is like is painted, and flat.** An answer is one place, and the line under the
map names one more at the most. On the maps of the other two outings, together and each alone, 395
answers of the third were on the wrong block, and that line named the right one of 111. So `c`
paints each block by how alike it and the scan are, from the least that is a match on, and the
right one is painted for 333 of them.

What is painted is what the matching ranks the blocks on, which is the mean of what a walk heard
around each place, and not the best single scan there, which is the match that the panel has.
So the brightest block is the one it put first. When the answer is on another, the levels or the
scans before have put it there. For every one of the 4,226 scans that were given a place on those
maps, the line under the map says so, or the answer is at the corner where the two blocks meet. It
is a similarity all the same, and not how likely it is that somebody was there.

**The access points are where they are heard best.** `a` draws the ones a scan heard, which is what
the answer comes from, and it is not where they are: a walk hears both sides of a street from the
middle of it. It is the estimate the report has, the middle of where each was heard weighed by how
strong. Of the 781 networks of the map of the third outing it is around one place for 315, and the
rest were heard about as well all along, or once or twice. So those have an empty triangle, or the
map would say more than it knows. All the ones it has would be hundreds of marks over the streets
and the trails, and they are a light behind them instead, which hides nothing.

**What tells two blocks apart is asked of the matching.** `o` sets the block given beside the other
it could be, and says of each network how much of the difference goes without it. It is worked out by
leaving the network out of the scan and of the map and comparing again, so it is what the matching
did and not a second opinion with rules of its own. That counts what was not heard as well: a network
that the map has at one block, on a channel that was listened on, and that is not there now. It is of
the match alone. The levels and the scans before, which can choose the less alike of the two, are
named as what settled it.

**A channel nobody listened to is not a quiet one.** `r` draws the channels, and what it has to keep
apart is what the matching keeps apart: heard by this scan, filled in from one of the last 20
seconds, listened to with nothing there, and not listened to. On the third outing, of some 12,100
times that a channel had a network on it, 102 were from before, since the planner goes back to the
channels where there is something. It goes by the same times as the filling in, and at every scan of
that outing the channels it says were listened to are the ones the scan was compared on.

It could have been hills, in perspective, and that was drawn and left out. A hill hides what is
behind it, whichever side it is looked at from. And there is hardly a landscape: a block with no
corner in common with the brightest is nearly as alike in 1 to 3 scans of a hundred. What a scan
cannot tell apart are blocks that meet at a corner, and the right one was next to the one given 394
times of the 395. On the streets that is seen at once, and nothing has to be said of the inside of a
block, of which the map knows nothing. The script is `check_matches.py`, in
[`samples/dolores_gps/`](../samples/dolores_gps/README.md).

**There is more to see than the map.** What is off it is an arrow at the edge, which says which
way and not how far. With the whole map in view that was all there was of the GPS for some twenty
seconds of the third outing, and from twice as far out it is never lost sight of. So `Z` goes
farther out than the map, which stays in the middle: twice as far, and four times.

**The river is there to know the place by.** One corner of a grid of streets looks like the next,
and what tells the two apart is on which side of them the river is, or the square. The water and the
parks were in the file the streets come from, and only the plan and the page drew them. They are
under all the rest, and darker than anything that is said of the run. A cell has one colour behind
it and one in front, so under the dots of a street it is what most of it is, and where there is no
street a shore is drawn in quarters of a cell. On a terminal of 256 colours the one
nearest to either is the same grey, so they have a blue and a green picked by hand. With no colours
at all there would be nothing to tell a river from a park, or either from the land, and they are
left out. The view still opens on the map alone, and a river beyond its edge takes a `Z`.

**A name starts at its own street, and lights it.** A terminal writes along its lines and no other
way. One letter under the other down a street that goes askew cannot be read, and a name beside a
street could be of any of those around. The names were first written with their middle over their
street, and in a grid that is askew, as the one of Dolores is, that was not enough: past the last
block there was nothing under the name to see, and of the two streets that meet at a corner it could
be either. A `╱` or a `╲` at one end of it said which, but those have the slope of the font and no
street has that one. So the name has one end at its street, and the dots of the street around there
have the colour of the name, and a line of them goes from there to it, where there is room. They are
the dots the map has, so they go the way it goes, and turn where it turns. Past its end they are the
ones it would have. On the street the answer is on the name is amber, and so is the line to it, and
the dots of the street are not, since amber dots on a street are a trail, and nobody may have gone
that way. They are under the trails, and stop at a corner, or the other street would lose some of
its own. No other street may go through that end of the name, and it is better the farther it is
from the corners, up to three lines, and from the other names: with two of them in one corner, one
over the other, it takes a while to tell which is of which street. The names are lavender, which
nothing else on the map is. When they were white, the piece of the street that was
lit looked like one that somebody had chosen. The two ways a grid goes are not told apart by colour
as well, since the colour of a name already says whether the street was walked, and which one the
answer is on, and not every town is a grid.

Of all the places like that it takes the one where it hides the least, and the blocks cost the most,
since the trails are on them. That is mostly just past the last block that was walked, where the
street goes on, or would. Where another street goes on from there with a name of its own, that place
is left to it. With no room there, the name is beside a block, and if the street goes along the lines
it may be on the one above, or it would hide all of it. The names are placed once for each view and
not at each scan, or they would move about while somebody walks, and one that would hide too much of
the map is left out.

The name of the street the answer is on is the exception, since it is the one that is looked for,
and past the last block it can be half a map away from the dot. It goes by the block of the answer
and not by the dot, so it stays where it is until the answer is on another block, and the rest make
room for nothing: it takes a place that they leave. When the answer is lost it stays there, as the
dot does. Where there is no such place it is where it would be otherwise.

**The screen is text before it is a screen.** It is worked out whole, as lines, and only the ones
that changed are sent to the terminal, which is what lets it be played over ssh. A test reads those
lines, so what is on the screen at each scan is checked without a terminal. `curses`, which comes
with Python, wants one there before anything is drawn, and has its colours be the ones that the
terminal numbers.

**The terminal is given back.** A program that draws on all of it turns off the echo of the keys,
and one that ends without turning it on again leaves a prompt that shows nothing of what is typed.
So it is put back on the way out whatever the way: `q`, Ctrl+C, an error, `kill`, or a window that
was closed. Ctrl+Z, which would stop it halfway, is a key like any other while it is there.

## A run looked at while it goes on

`--locate --watch --tui` is that screen of a run that is not over. It is drawn by the same code from
the same `Moment` of each scan, so what somebody saw in the street is what `--locate LOG --tui` has
at home. What is new is that the run and whoever looks at it go on at once, and neither can be kept
waiting by the other.

**A flag says where to look, and nothing else has to be kept.** The log has every scan already, and
the run is worked out again from it, so what `m` writes is one line with the cycle that was on the
screen. It is not a `mark`: that is a crossing, and `--reconcile` would take it for one. It is said
to be flagged once it is in the log, and without a log it is said that there is none.

**Only the radio is given a thread.** A sweep of every channel takes a card some five seconds, and a
key pressed in the middle of it has to do something. So the radio is asked from a thread of its own,
as the voice has always spoken from one, and the screen is seen to until it has answered. There is
nothing else in that thread. What is made of a scan, what there is to say of it, the log, the page
and the GPS are seen to in the main one, in the order they are without a screen, so there is nothing
that both could be changing.

**The screen does not hold the run.** A terminal that nobody reads, as when the connection under an
ssh has stopped, takes some 19,000 bytes, and whoever writes to it then waits. A run that did would
stop scanning in the middle of a walk. So it sends what there is room for, keeps the rest until
there is more, and draws nothing new before that has gone. In front of a terminal that was not read
for twelve seconds, the log went on at its own pace.

**The diamond is now, and the figures are of a scan.** How far off an answer was is known a second
or two after it, when the GPS has given the next position. On the page that is a sentence with a
time in it. In a panel the figures would go at each scan and be back just before the next one, and
nobody could read them. So they stay until there are others, with the time of the scan they are of,
and what moves with every position is the diamond.

**`q` asks.** Leaving a log costs nothing, and leaving a run ends a walk that cannot be taken again,
with a key that is beside Tab. So it is pressed twice. Nobody presses Ctrl+C by mistake, and it ends
the run at once.

**Nothing else writes on the map.** The program that speaks hands on to the terminal what the sound
system complains of, and that can be several lines at every street. While the screen is there it
goes to a file, and it comes out afterwards, each line of it once.

**How it is worked out can be changed, from the next scan on.** For a time it could not. Half of the
walk would have gone by one thing and half by another, and its log would have given neither again.
What was missing was in the log, which now says the ways at each scan they change at and has each
answer beside its scan (*What a run said, and how it went about it*). So what was said stands, on
the screen and in the log, and nothing from before the change is worked out again. Whoever wants the
whole walk another way goes through its log, which is what that is for.

**Another run takes over, and is handed the last four minutes.** A run cannot be told other ways,
since what it keeps of the scans before is what its own made of them. And one that began at the
change would know nothing: it would have no scans to settle a tie by, no pace, and nothing yet to
say by whether it is on the map. So the run that takes over is first handed the scans of the last
four minutes, as they came and at the times they were answered, and says nothing of them. A run has
a short memory: three scans to settle a tie by, the pace of its last answers, fifteen seconds of how
well they matched and, where it works out how somebody goes, three minutes of how fast the answers
moved. The third outing was followed on the map of the first and had to go another way and as by
default again by turns, every 90 scans, for each of seven ways. With four minutes handed over, each
of the 720 answers after the changes to a way, and each of the 5,040 after the changes back, was the
very one that a run gave which had gone that way from the first scan. `--travel auto` is the one way
that it was not so for: 151 of its 720 were not the very same, and none was a metre off. With two
minutes, up to 21 of the 720 were not the same, none of them to the eye, and 127 of `--travel auto`
were. With one minute it was up to 305 of them, and half of the 5,040 after the changes back
(`dolores-gps-handed.txt`). Four minutes of that outing are 239 to 265 scans, and going through them
costs between one and two seconds on the laptop of the outings, with the 3,025 fingerprints of the
maps of the other two. It is spent at the key, with the screen still and the radio going on, so that
the scan it was waiting for is the first of the other ways. With thirty thousand fingerprints it
costs nine and a half, and what comes of a change is said for ten. Those were counted from the key,
so on a map of that size it was gone about as soon as it was drawn. They are counted from when the
change is done.

**What a run has learned of the card is kept, and whether it learns it is not changed.** Two things
are of the whole run, and four minutes do not give them back. One is how many scans somebody was
taken to be going each way, which is for the report and is carried over. The other is what a run
that matches by the signal has learned of the card, and that is the same card whatever else is
changed. So the run that takes over has it, and does not learn it again from the scans it is handed.
Each of those is handed over with what was known of the card at it, and is read by that. Read by
what is known by now, as they first were, 79 of the 1,440 answers after such changes were not the
very same, and 8 were a metre off or on another block. Read as they were then, every one is the
same. A run that began to match by the signal at a change would have four minutes of the card to go
by. Of its 720 answers 157 were not what a run said that had matched by it all along, and 103 were a
metre off or on another block. So `--match` is as the run began, and is not among what `,` changes.

## A walk can tell where it has been

Every answer above is a place on a map, and a map takes an earlier walk down the same streets. One
thing does not: that you are somewhere you already passed on this same walk, because the networks
are the ones you heard then. Enodia does not say so on the way. Whether it could was measured on the
third outing, whose GPS knows when it was so.

**The networks are enough to find it.** The outing was cut into windows of ten seconds, and what was
heard in each was set against what was heard in every ten seconds of the walk from its start to two
minutes before. The walk was taken to have been there if, of all the networks of the two, half were
in both. In 54 of the windows it was within 25 m of somewhere it had passed, and that found 50 of
them. In the other 104 it was somewhere new, and it said otherwise of 6. None of the 9 it got wrong
in all was more than 48 m off. An earlier time taken at random would have been right once in two
hundred.

**They say which way, too.** Along a street again, the time that the scans are most like moves on
from one ten seconds to the next, and going the other way it moves back. The walk went along a
street again five times, two of them the other way, and all five were found. In each of the 19
windows where both could tell, the scans gave the way that the GPS does.

**Most of what it finds are crossings.** Going across a street that you have been down is being
somewhere you have been, and it is no news to anybody. Said every time, it would have been 14 times
in 28 minutes, 10 of them at a crossing and 3 somewhere new. Said once two windows are in order, as
they are along a street, it would have been 12: 7 along a street again, 5 at a crossing, and none
somewhere new.

**On the way it is not said yet.** What it would be good for is going back the way you came with no
map, and this outing has 70 seconds of that. The half has been tried on no other, and there is
little room around it: at four in ten it says so of 16 of the 104, and at six in ten it misses a
third of the windows along a street again. The phone's hotspot had been taken out of this log, and
with six networks that went along all the way those 6 would have been 14. So it waits for a walk out
and back by the same streets with a GPS beside it. The script is `check_revisits.py`, in
[`samples/dolores_gps/`](../samples/dolores_gps/README.md). After the walk is another matter, since
by then all of its returns can be set against each other, which is the next section.

## The way a walk went, from its scans alone

`--shape` draws the way a walk went from which networks were heard and when, with no map, no
notebook and no GPS. Each time the walk is back somewhere it had been, two far parts of it are tied
together, and with enough of those ties there is only one way to lay it out. It is graph SLAM with
the radio for its only sensor: the steps are its odometry, with no heading to them, and the returns
its loop closures.

**The walk says how far is far.** Two moments a few metres apart hear nearly the same networks, and
the farther apart the fewer, by the same share for every so many metres. How many metres depends on
the town and on the card, and nobody has to say it: how alike the moments are that are ten seconds
apart, and twenty, and so on, shows how fast it falls off as the walk goes. That gives the one
length there is here, a reach, at which two moments are alike by a bit over a third, some 64 m on
the third outing. The walk is cut into steps of half a reach, however long each took, so a wait at a
traffic light adds nothing to it and a stretch by bicycle is as long as it was. No level, channel or
name has any part in it.

**It says when it cannot tell.** A walk that never comes back says how long it was and nothing of
where it turned, and one that was back twice can be laid out in several ways, each of which would
look like an answer. So the returns are hidden one at a time, up to ten of them, and the walk is
laid out without each, to see how far from there it comes out. If half of them come out within a
reach the rest of the walk knew, and the shape is drawn. If not it is not, and the report says that.
Cut into 20 pieces, the outing could be told in the two of 24 minutes, which the GPS has 17 and 22 m
off, and in none of the shorter ones, which would have been up to 146 m off.

**What it needs is networks.** Laid over its GPS as near as it goes, half of the outing is within 20
metres of it, and nine in ten within 45. With one scan in five it is 21 to 27 m, by which of the
five are taken, and with half of the networks 26 to 38. With fewer than that it goes wrong, and at
first it did not notice: with a fifth of them it was up to 102 m off, and said each time that it
could tell, since the few returns that were left to hide came out right and the rest of it did not.
What gives those away is that fewer than five networks are heard at a time for a third of the walk
or so. So with that few for more than a quarter of it, it says that it cannot tell. That takes in
all of those, and one in four of the ones with a quarter of the networks, the rest of which are 36
to 45 m off.

**Standing, silence and speed cost it little.** Having stood three times for three minutes it is 25
metres off, after an hour in one place before leaving 20, shut for forty minutes on the way 25, and
twice as fast from the middle on 22. With six networks that go along all the way it is 20 again,
since a network heard over nearly all of it is left out.

**Four corners put it on the ground.** A shape has no north and no metres, and it may be in a
mirror, since a walk seen in one hears the same. The corners of `--corners` say all three, and do
not bend it. By five of them at random the outing is 24 m off, where straight lines between the same
five, at the pace of the clock, are 148 m off. Corners along one street cannot tell its two sides
apart, and are refused, as 16 in a hundred of the times with four were. A notebook with every corner
is far better, some 4 m off, so this is for the walk whose corners nobody noted and not a reason to
stop noting them.

**It was made on the walk that it is measured on.** The 15 constants that it is drawn by were chosen
on the only outing with a GPS, and so were the ones that say when to believe it. Moved all at once
and at random by up to two fifths, those 15 leave it 21 to 31 m off, so not much of this is theirs,
but another town, another card or a walk with fewer crossings has not been tried. Nor does any of it
go into a map: a map cannot tell a guess from a corner somebody stood at. The script is
`check_shape.py`, in [`samples/dolores_gps/`](../samples/dolores_gps/README.md).

## The clock shares out a block

Between two crossings something has to say how far along the block each scan was. Up to Enodia
0.12.0 it was the networks: two scans in a row that hear the same ones were taken in one place, two
with none in common were taken a way apart, and a block was shared out by how much the view turned
over from each scan to the next. What it promised was that a stop would stay a stop with nobody
writing it down.

It lost to the clock each time it was measured. The first three rows are each middle crossing held
out and found again (`--check-pace`), and the last two are against the GPS of the third outing:

| mean error | by the networks | by the clock |
|---|---|---|
| September, every channel each five seconds | 9 m | 4 m |
| December, a third of the channels each second | 9 m | 3 m |
| the third outing, the same, and faster than a walk | 8 m | 5 m |
| the scans of the third outing, from its GPS | 5.6 m | 4.1 m |
| the third outing, located by the levels from maps of the other two made each way | 15.0 m | 14.3 m |

The last is small and not chance: the clock's maps came nearer by 0.1 to 1.3 m in 95 of 100
resamplings of the outing by whole minutes.

The reason is what turns over. A router at the edge of hearing is in one scan and not in the next
with nobody moving, and it counts for as much as one left behind. Where a scan sweeps a third of the
channels and the next one comes a second later, that is nearly all there is: on the third outing
0.41 of the view turned over from one scan to the next at under 2 m/s, 0.40 at 2 to 3 m/s and 0.41
at over 3 m/s. Adding that up along a block is counting scans, which is a clock with noise in it.
Compared further and further apart and followed back to no distance at all, two scans of one block
still differ by 93% of what one step's do, in December and on the third outing. In September, with
every channel in each scan and seven metres between them, it was 32%. There the turnover did measure
the walk, and the clock was still better.

What this gives up is the stop nobody wrote down, and on those rates it was never had: with `--sweep
busy`, somebody standing still would have looked much like somebody walking. No outing here has a
long stop in it to say so outright. A stop is now the notebook's to say, on two lines, when the
walker got there and when they went on, or a GPS's, with `--gps`. The scans between the two lines
are all at that corner, in the map as well. It is not a block, so nothing counts it as one, and
`--check-pace` does not hold either line out.

`--pace movement` stays, as a legacy option. The published maps of the first two outings were made
by it, and so was every figure these notes quote from them, and `--check-pace` goes on comparing the
two on any walk with coordinates. The numbers here are in
[`samples/dolores_gps/`](../samples/dolores_gps/README.md), with the script that measured them.

## The path or the point, and why it is a flag

`--sequence tie` is the rule above: the scans before the last one speak only when it cannot
choose between two stretches. A scan that is sure and wrong never asks them. Two corners of a
neighbourhood that sound alike can leave a scan 6 to 1 for the wrong one, and then three scans
unmistakably on the other street, two lines up in the same log, count for nothing.

`--sequence path` asks them every time. It is a small Viterbi over stretches: each scan's
candidates are its states, the share of the scan's evidence a candidate carries is its
emission, and a step between scans costs nothing to stay on a stretch, a little to move onto
one that shares a mark, and a lot to jump anywhere else. The answer is the last stretch of the
likeliest path, which can only be a candidate of the last scan, so nothing is invented. On the
synthetic pair of lookalike corners, the scan that was sure and wrong is put back on its
street with a share of 0.76 after one scan sure of the right one, and no surer after three,
since what they settle is where the path was, where settling ties left it wrong.

Two things had to be settled before that was honest. A scan that is torn between two corners
contributes its candidates and no lean: without that, standing at the lookalike corner for
twenty seconds turned four ties into a verdict, since four small leans the same way added up
to one where three did not. Nothing that is not evidence on its own becomes evidence by
turning up four times, here as at the floor. And the path cuts both ways. Three scans leaning
6 to 1 towards the wrong corner and then one leaning 8 to 1 towards the right street come out
on the wrong corner with a share of 0.72, overruling a scan that was right, where settling
ties would have kept it. The report says so in as many words: the scan alone would have said
the other place. A last scan that was beyond doubt is kept: overruling it would cost a jump,
and its lean is worth more than one.

That cost, and the price of a jump, which is a number nobody has measured, are why this is a
flag and not the new rule: choosing for the operator before a real walk had measured the two would
have been inventing the result, and `--check-map` reports both, in columns of their own, so that
the walk can.

Where it stands: measured, and no better. With each of three outings over the same streets located
from the other two, the path put 3,237 of the 4,808 scans on the right stretch and settling ties
3,232, both 16 m off on average. Walked with, it was late onto a new block and never right where
the default was wrong. So it is experimental, kept to be compared, and the default stays where it
was.

## A scan at a mark is on two stretches

`--check-map` held out one walk, one outing down one stretch, and located its scans from the
rest. Two things were wrong with that at the ends of every stretch. The next stretch of the
same outing stayed in, and its first scan was taken five seconds after the held-out walk's
last one, a few metres further on: the copy of the question the hold-out exists to keep out.
And an answer on that next stretch, a few metres past the mark, was counted as landing on
the wrong stretch, which the report calls a different street. On two synthetic outings over
two consecutive blocks, 7% of the scans were counted as a different street, every one of them
within a step of a mark, with real errors of 5 to 13 m.

So a map with more than one outing holds out an outing at a time, and its scans are located
from the other outings only, which is the question anybody asks of a map: does it know this
street from another day. The others are as they would be had that outing never been in the map, so
nothing that it says of them is in there either ([a corner is where it
is](#a-corner-is-where-it-is-whatever-it-is-called)). A map with a single outing still holds out a
walk, since that is all there is to hold out, and the report goes on saying that such a result is
the map recognising a walk rather than a place. And an answer on a stretch that shares a mark with
the true one is placed across a mark rather than on a different street: its error is measured
through the mark they share, in metres when both places have coordinates, and it is counted in a row
of its own.

## A street is more than one way

OpenStreetMap draws a street as many ways, and starts a new one wherever a tag changes: the
surface, the number of lanes, a bridge. `--streets` kept every way, and the block between two
marks was looked for on one way at a time, so a block whose two marks sat on different ways
of one street fell back to the chord with nothing said. The ways of one street that meet
end to end are chained into one line before a block is looked for, and the report says how
many blocks followed the drawing and how many sat on the straight line between their marks,
so that a streets file doing nothing is no longer indistinguishable from one doing everything.

Where a mark falls on the drawing had the same blind spot. The block was the run between the
vertex nearest one mark and the vertex nearest the other, within 25 m, and OpenStreetMap puts
vertices where a way bends or meets another, not along a straight run: a mark halfway down a
straight 200 m block sat 100 m from the nearest vertex and that block fell back to the chord
too. Each mark is projected onto the nearest point of the way instead, vertex or not, and the
run is cut there.

## A live map, and what it may claim

`--locate --watch --live-map` draws each answer on a page that reloads itself, over the streets,
water and parks `--geocode --surroundings` fetched once from OpenStreetMap. Not tiles: the OSM
Foundation's tile policy forbids fetching them ahead of time for offline use, and a live map is
looked at in the middle of a walk, with no connection to lean on. The data is another matter. It
is under the Open Database License, which asks to be credited, and every picture drawn from it
says so at the foot.

The green was what OpenStreetMap has as a park or a lawn, and two squares of Dolores were not in
it. Both are recreation grounds there, one of them is a square as well, and neither is a park. One
is a whole block, with walked streets on its four sides, and looked like any other. So squares and
recreation grounds are asked for too, and drawn as a park is.

The harder part is the one the plan of a walk already had: a dot on real streets reads as a
fact. So an answer in doubt is drawn in another colour, whether the scans could not settle it
between two stretches, with a hollow dot on the other one it could be on, or it is held over
scans that match nothing. And when the map loses you the last place it knew stays on the page
greyed, with the words saying so and how old it is, rather than vanishing or, worse, staying the
colour of an answer. The streets nobody walked are drawn and named and never used to place
anything. They are kept apart from the notebook's own because a street that runs near both marks
of a block would otherwise compete for a block it does not belong to.

Zooming it is the page's own business, a few lines of script and nothing fetched. The page is
written again and reloaded every cycle, so a zoom held in the page would be lost every five
seconds. It is kept in the address instead, which a reload keeps, and without script the page
falls back to reloading itself whole, as it did before it could zoom.

The address alone lost a press now and then. A reload asks for the address as it was when it
set out, and a zoom pressed in the moment before the new page arrived changed the address too
late: Chrome and Firefox both came back without it. And the buttons are drawn before the map
but were answered by a script after it, so a press while the page was still reading the map
did nothing. From a reload setting out to the buttons answering again took about a tenth of a
second in Firefox and a sixth in Chrome, now and then four tenths, both run headless on a page
of 250 KB: at `-t 1` one press in ten or in seven fell in that moment, and at the default
interval one in fifty or in thirty. The page now keeps a copy of the view in the tab's session
storage as the button is pressed, which a reload reads before the address, while a page opened
afresh still takes the address, and an address changed by hand goes to the copy too, so that
the next reload shows it as it always did. A press made before the map is read is kept and
answered once it is, and the keys are heard from the start for the same reason. Both browsers
keep the zoom now in the four cases tried: a press as a reload sets out, a press before the
map is read, a press left alone for two reloads, and an address changed by hand.

The page also says what an answer rests on, and how old it is. A panel beside the map gives the
rest of what `--locate` prints, how many of the networks in view the map knows and how many
walks agree, because a dot does not say whether two networks or twenty put it there. And a page
that has stopped changing looks exactly like one that is live: it reloads itself whatever
becomes of the run, so a run that had stopped, or a radio that was blocked, left the last answer
on the screen as the current one. Now the page counts in the browser how long ago it was
written, and says so in amber when no new page has come for three intervals, never less than
half a minute, since a fresh scan of two cards can take ten seconds or more. A blocked radio
writes a page of its own, greyed like a lost answer but saying why, since a scan that never
happened is not a street the map does not know.

A GPS that goes along (`--gps`) is on the page as well, and it is not an answer. So it has a shape
and a colour no answer has, a red diamond where they are all round, and whoever cannot tell the red
from the amber of an unsettled one has the shape. It is over the dot, small enough to leave some of
it in sight when the two agree, in a ring of the metres the GPS puts its own error at: a dot inside
the ring is as near as this GPS can tell. And it is there only while positions keep coming. The
phone of the third outing sent one a second, and in the 86 minutes it was on none was three seconds
behind the last. So after five without one the diamond goes and the panel says how long it has been,
instead of leaving the last place on the page as the current one.

## A failure to read is not evidence of absence

The rule that comes up most often, because it has the most ways to go wrong. A file that cannot
be opened, a sysfs read that fails, a daemon that will not answer: none of those is the same as
a file with nothing in it, and reporting them as an empty answer produces a confident, wrong
result that looks exactly like a good one.

A configuration file that is there and cannot be read is the same kind of answer. The daemons
read those files with their own privileges and Enodia does not, so a drop-in in `/etc` that it
cannot open is not a file that says nothing: it is a file that may say the opposite of
everything else. Both the lid and the scan MAC lines say plainly that they could not establish
the configuration in force, rather than reporting what the readable half of it said.

The same argument is why `--streets` raises on a file it cannot read rather than falling back to
a map with no streets in it. An empty map puts every block back on the straight line between its
crossings, which is a quietly worse answer wearing the same face as a good one. A file that is
not there yet is the exception, because that is the ordinary case before `--geocode` has written
it.

And the map file has the strictest version. `read_map` treats only a missing file as an empty
map, because everything else it could fail on is a map whose contents are unknown, and locating
yourself against an unknown map is worse than saying so. Even the missing file is empty only
for the command that creates one: to `--locate` it is an error, since "not on the map" is a
sentence about the street, and on the Dolores outing a path with a typo in it got that
answer every cycle of a `--watch`.

A scan is the same kind of answer, and there it was ifpeek, which asks the daemon, that gave the
wrong one. A daemon asked to scan with a card it does not have has nothing to answer, and up to
ifpeek 1.7.2 that was what came back from each of the three: no networks, and no error, as on a
street with no Wi-Fi. A name typed wrong after `-i` was a walk that wrote down a scan of nothing
every cycle, and a card named there that came out of its socket was a street gone quiet from then
on, with nothing in the log to tell either from a street where nothing is heard, which there are.
`--preflight -i wlan9` listed the card as a radio that was on, warned of a quiet street and said it
was ready to go.

ifpeek 1.8.0 raises for such a card, and that is the one Enodia asks for. So the scan failed: it is
said out loud and written as a `scan_failed`, a hole in the scans and not a look at an empty street,
and to `--locate` it is a card that refused. The preflight fails such a card, and says which Wi-Fi
interfaces the machine does have. And a scan with nothing in it is a quiet street, and is taken at
its word: before, Enodia asked the daemon of each one whether it had the card at all.

## Refused at the door

Nothing in the file is taken on trust when it is read back. It is a text file that gets copied
about, cut in half and opened in an editor, and a value of the wrong type used to travel a long
way before anything noticed. A `cycle` of `"oops"` stopped the next outing from starting at all,
because the monitor reads the highest cycle in the file before its first scan and then compared
a string to a number. So every value is checked at the door, and a field that fails is dropped
rather than carried.

A measurement keeps its fraction, since a radio reporting -47.5 dBm has measured something. A
`cycle` or a mark `number` is an identity and not a measurement, so a fraction there is refused
instead of rounded: cycle 1.7 quietly becoming cycle 1 would fold a look at one place into a
look at another. And a name that is not a string is not a name, which is how an SSID stopped
arriving in the report printed as `['x']`.

A timestamp has to carry its offset from UTC, which every timestamp Enodia writes does: Python
refuses to compare a naive datetime with an aware one, so one edited line without an offset did
not cost itself, it took down every scan in the file out of the sort that puts them in order.
Being a number is not enough on its own either, so a reading also has to be one a receiver could
have taken. A signal of 100000 dBm reached the weighting, which raises ten to it, and came back
as an arithmetic error from inside an estimate. A plausible-looking 500 never raises anything
and simply wins every weighting it is in, which is the worse of the two. Both the file and the
live scan go through the same door.

A name can hold what is no character. JSON spells any character out as `\uXXXX`, and one beyond
the first 65,536 as a pair of them, and a line with one of a pair and not the other is still a
line of JSON to Python, which reads the half as it stands. That is text that no file takes, and
it went a long way before anything noticed: the scan was read and counted, and then `--map-add`
wrote no map, `--reconcile --geojson` a file that stops at the name and `--export-public` no
copy of the walk, each ending in Python's own words for it. None of the logs kept so far has
one. It was found by reading the export. Such a name is not refused, since a stranger's network
would then cost the scan that heard it. The half is read as U+FFFD, the mark of a character that
could not be read, which is what a byte that is no UTF-8 is read as in the same name, and what a
recording writes for one (*What a walk was made with*). A line is gone through for it only where
it spells one out, and looking for that is a hundredth of what reading the log takes. The search
for what went into an export and came out reads the names the same way, since with the half as
the line has it there would be nothing to find.

The map and the streets are read the same way. Enodia writes neither with half of a pair in it,
since it writes the mark for one, and either may be made by another program that spells one out, in
the name of a place or of a street. Read as it stood, such a name went on until something could not
write it. `--locate` ended in a traceback at the line that says where you are. A run with
`--live-map` ended at the first page it drew the place on, or the street. And a run that speaks lost
its voice at the first such place it said: the pipe to espeak-ng refused the name in the thread that
speaks, that was the end of the thread, and the run went on with nothing of it said from there. The
pipe is given the mark as well, whatever hands it a name, and espeak-ng says nothing for one.

An answer of Overpass is read that way too. The program never met one: the file of streets is
written with the mark whatever it is handed. But a program that uses Enodia as a library can draw a
plan of the answer itself, and could not write it for one such name.

A line can also go deeper than any record does. Python reads JSON by calling itself, once for each
bracket that is open, and past some depth it stops with a `RecursionError`, which is not the error
of a line that is no JSON and which nothing that reads a file here was waiting for: one line of
brackets ended the reading of a log, and the command, in a traceback. The depth is Python's own and
no one number, about a thousand on 3.11 and past fifty thousand on 3.15, so a line that one of them
took for a record was a traceback to another, and a dataset made with one could not be read with the
other. A scan goes five deep, with what the walk was made with in it. So a line is read to a depth
of a hundred on every Python, and one with more than that open at once is not read. It costs only
itself, and it is counted with the lines that are JSON and cannot be used, as one carrying a `NaN`
is, so that a copy to share says it left one out. The brackets are counted without reading the line,
those inside a name left out, which adds a fortieth to what reading a log takes. The map, the
streets, the log of a GPS, the manifest of a dataset and what a server answers are read through the
same door.

The name of a card is asked about there too. What a shell hands over that is no UTF-8 reaches Python
as half of a pair, and a card is asked for by its name over D-Bus, which takes text and nothing
else, so there is no scanning with such a name whatever the kernel calls the card. The walk began
all the same and ended at its first scan in a traceback, at the line that printed the name on a
Python before 3.15 and at the one that wrote it to the log on that one, and it left a log with
nothing in it. `-i` with such a name is refused with the rest of what a command line can get wrong.

The map is a file that gets copied about and edited by hand, so every number in it is checked on
the way back in rather than trusted: a latitude has to be a number and to be finite and to fall
between -90 and 90, a fraction between 0 and 1, and half a coordinate is no coordinate. JSON
will carry `NaN`, and Python reads it without complaint, and one of them poisons every average
it reaches, so it is refused at the door where it costs one line instead of turning up later as
an answer nobody can explain. The same goes for the log.

A line that cannot be right stops the reconciliation with its number and its reason rather than
being read as best it can. The 31st of February is not a date, a latitude of 999 is not a place
on the earth, `17:0 A` is a time typed wrong rather than a crossing named `17:0 A`, and
`date 2026-9-18` is a directive typed wrong rather than a crossing named after it. The latitude
matters more than it looks: the notebook is the ground truth every other check is measured
against, so an impossible coordinate fails nowhere, it produces distances and geometry that are
absurd and that look exactly as legitimate as the rest of the report. The directive is worth
spelling out too: a line with no time is a crossing that takes the next button mark, and almost
any line can be a crossing's name, so without a rule for it a typo stopped being an error and
quietly became a notebook of a different kind. And somebody who typed `@` meant to give a
coordinate, so reading the line as a crossing without one would quietly take the whole notebook
down to the answers it can give with no coordinates anywhere.

## Where a line ends

One record to a line is the whole of the format, and what a line is had been left to Python.
A file was cut with `str.splitlines`, which ends a line at ten characters, the newline among
them. JSON spells seven of those out wherever they are inside a name, and leaves three as they
are: U+0085, the next line of the old control codes, and U+2028 and U+2029, the separators of
lines and of paragraphs that Unicode has.

An SSID is thirty-two bytes chosen by a stranger. One with any of the three in it made several
lines of each scan that heard it, and none of them was the scan. The pieces of a record are not
JSON, as a rule, so the count of the lines that could not be used had nothing to say of them.
The scan was gone, and so was every other scan within reach of that network, which on a walk is
a stretch of street with nothing heard on it. The export published a copy shorter than the walk
without a word, which is the one thing it counts lines not to do, and a dataset refused the
walk altogether. And a name with `{}` between two of the three was a record of its own, with
nothing in it, out of the middle of a name. None of the logs kept so far has one of the three
in it: it was found by reading the reader. With such a name given to the network heard most
often on the [second Dolores outing](../samples/dolores_busy/README.md), 241 of its 2,575 scans
did not come back.

Two things put it right. The three are spelled out when a record is written, as JSON spells
out a newline, so a line of the file is a line to whatever reads it, an Enodia from before
this or the three lines of Python somebody writes to count networks. And when a file is read, a
line that is JSON as it stands is cut at its newline and nowhere else, which is what the files
written until now need: their scans were never lost, only never read, and they are read now.
Nothing else is spelled out, so a name in another alphabet is still read by eye.

A line that is not JSON as it stands is cut where it always was. A file with a form feed after
each record was read, and one with the separator of records before each, which is how
`jq --seq` writes them, and putting one thing right is no reason to read either of those any
less: cut at its newlines alone, each came back with no record in it and no count of what was
lost.

A line that goes deeper than is read (*Refused at the door*) is taken to be JSON as it stands,
without being read. Cut where a line that is no JSON is cut, it would be as many lines as a name in
it has of the three, and to a Python that reads that deep it was one. It is one line to all of them,
and one that was lost.

What a version that could not read those scans went on to do is in the file as well, and
reading them does not undo it. A walk taken up again with `--resume` went on from the last
cycle it could read, so the scans it could not are followed by others under their numbers, and
are folded with them as one look. And an outing whose every fingerprint heard such a network
was not found in the map, and went into it again each time it was added.

The same two functions write and read the map, the streets file and the public copy, since
each keeps a name that is somebody else's: a network's in a fingerprint, a street's as
OpenStreetMap has it. The log of a GPS is read by the same lines, so a report with one of the
three in it, which was a position to the reading that follows a log while it grows and none to
the reading of the whole file, is one to both. A notebook is not one of these. It is a text
somebody writes by hand, and a line of it ends wherever a line of text does.

One reader went on cutting a file for itself. A dataset of one walk, out of a log that holds
several, keeps the records of that walk as they were written, and it found them by the lines of
the bytes, set one to one against the records as they were read. Among bytes a line with a
no-break space and nothing else is a line like any other, where to whoever reads text it is
blank, and two records with a form feed between them are one line. So there was a line too many
or too few, and what `--dataset-create` said of it was `zip() argument 2 is longer than
argument 1`. It goes by the lines the records were read by now, and keeps each as it was
written, a line to each.

## One record, and two ways of writing it down

A log is written by `record_to_json` and read by `_record_from_json`, and those two are a pair
on purpose. Between them sits `LogRecord`, which is what a record actually is in this program:
the JSON is one way of writing it down and not the thing itself. `SeenNetwork` is the same
arrangement one level below, with `seen_network` as the radio's door into it and
`network_from_json` as the file's, so a network heard a second ago and a network read back off
the disk are one kind of thing rather than two that resemble each other.

That sounds like tidiness and it is not. `--export-public` was written as a transformation of
files: open the JSONL, interpret it again, decide what was valid, substitute, serialise again.
That is a second reader of the same format, and every bug found in the export over three rounds
came out of the two readers disagreeing. The first round it was networks: `"bssid": ["bad"]`
took the export down with an AttributeError, and a `NaN` went out into a file Enodia's own
reader then discarded. Routing networks through `network_from_json` fixed those. The records
themselves were still being copied field by field out of the raw dictionary, so the same two
failures were still there one level up: a `networks` that was not a list took the export down,
and a `cycle` of `"abc"` was published as `"abc"` and read back as nothing, out of the one
command whose whole job is knowing exactly what it published.

So the export serialises records rather than rewriting files. It reads the log the way
everything else reads it, picks its walk with `records_for_outing`, which is the one place that
knows a record naming no token belongs to the walk in force where it sits, and writes each one
out by naming fields off the typed record. That last part is what turns the rule round. The old
whitelist said which keys of an arbitrary dictionary were allowed to leave, so the default for
anything new was to be copied and the safety came from remembering to think about it. Naming
fields off a type inverts it: a field added to `LogRecord` next year does not appear in an
export until somebody writes it in. The raw JSON is no longer something the anonymiser has to
trust, because the anonymiser no longer reads it.

Two things follow that are worth saying out loud. A field the writer writes and the reader
drops is a field that breaks the pair, and `key`, the code of the button a mark was pressed
with, was exactly that: it is in `LogRecord` now, because the export having to reach behind the
type to find it is how the second reader got justified in the first place. And a network that
hides its name is written `""` rather than `null`, since that is what the reader hands back,
and the file may as well say what it is going to mean.

The public log is not written during the walk, which was the other way to close the same gap.
It cannot be: the exported clock and the exported geometry are both laid out from the first
moment and the first coordinate of the log **and the notebook together**, and the notebook does
not exist until afterwards. A file written live would have a different epoch and a different
origin from the one the export produces, which is two public versions of one walk that disagree.
It would also mean the export key sitting in a process that runs for four hours in a bag. The
public copy is a function of the private log, the notebook and the key, and a thing that can be
derived is not a thing to store.

## Nothing else is allowed to end the walk

Reading which network a card is associated to is a
question for the daemon, and reading its rfkill switch is a file in `/sys`, and either can fail
on its own for reasons that say nothing about whether the radio works. A walk is four hours in a
bag where the only recovery is getting home. So those reads are wrapped: the failure is said out
loud and the cycle carries on scanning, and it is not written down as a failed scan, because the
scan did not fail. `--preflight` is careful in the same direction, and says `switch unreadable`
for a card it could not ask, which is not the same answer as a card that said it was blocked.

The voice is one of those peripherals, and what fails in it costs what was being said and no more.
Each thing said starts espeak-ng, and a machine that is out of processes or of open files for a
moment does not start it. An espeak-ng that ran and failed was waited for, and one that could not be
started was not. It ended the thread that speaks, and nothing started another, so a walk whose
machine was short of something for a second went on for hours with nothing said, the failed scans
and the marks of the button included. Now it is printed as any other phrase that could not be said
is, and the next one is tried. Where it was the thread itself that the machine had no room for, the
first thing said ended the walk. It is lost now, and the next one asks for a thread again. Only an
engine that is not installed is given up on, since that is not a matter of waiting. Nothing is heard
of any of this while it lasts, there being nothing to say it with, but silence where the time is due
is heard, and the voice is back as soon as it can be.

An espeak-ng that neither fails nor ends was waited for without a limit, and that was the same
silence. It waits for the sound system to take what it says, and one that takes nothing has it wait
for good, with everything said after it waiting behind, and nothing printed of why. It has ten
seconds now and one more for each byte of the text, and is ended then. That is a great deal: a
phrase of a walk is about a tenth of a second a byte. But a name is up to 32 bytes of anything, and
a letter of a script that the voice does not read is said by what it is called. The slowest of
26,400 names made of one character over and over was 35 seconds long, a Ukrainian letter in the
Spanish voice, and it has 43. What was waiting behind a phrase that got stuck is dropped, since it
is as late as that took and the time may be in it, which the notebook is written from. A failed scan
that was dropped is said again by the minute, and what the next cycle has to say is current.

Nor does what matters wait for what does not. A name may take half a minute to be said, and a mark
of the button that was pressed at a corner was heard at the end of it, and of the others that waited
ahead, by then well down the block. What is of the walk itself now cuts a name short and goes before
the names that wait. It cuts nothing else: half of "Mark 7" is a number nobody can write down. All
that is said of one matter goes the same way, the good news with the bad, or a scan that was back
would be heard after the next one that failed. "New network found" is not among it, though it is no
name. The names of the cycle before may be waiting still, and said after it they would be taken for
its own.

To cut a phrase is to end its espeak-ng, as an engine that is stuck is ended. The library that
espeak-ng comes with could be called instead of starting a program for each phrase, and has a call
to stop. Loaded once, it had the first of the audio in 0.8 ms where the program takes 4.3, over 40
phrases, which nobody hears before a phrase of a second or more. But a call that is stuck inside
this process is one that nothing can end, and a fault in the library would end the walk with it.

Nor is anything waited for on the way to the first scan. The folder of the logs is gone through to
see whether there is a walk to go on with, each file by what is in it, and to open a pipe is to wait
until somebody writes to it. With one called `x.jsonl` in there a walk, `--assistant` and `--tui`
hung, with nothing on the screen to say why. What is no file is left out now, whatever it is called.
A folder was taken for a log, and `--resume` went on with it where it was the newest.

That is the other half of the same argument. Refusing bad input at the door is worth doing
because the alternative is a wrong answer. Refusing to carry on when a peripheral read fails
is not, because the alternative is four hours in a bag with nothing recorded. Which of the two
applies depends on whether the failure has anything to do with the answer.

## Identity, and how the clock stopped being enough

Four times over, the same lesson. Something that was identified by when it happened turned out to
need an identity of its own, because the clock has one second of resolution and things that are
genuinely different can share a second.

A scan record carries the `cycle`, the pass of the loop it came from. Watching two interfaces
writes a record each, and they are one look at one place from one pair of feet, so a
reconciliation puts them back together before it reads the pace off them. The timestamp cannot
say this: it has one second of resolution, and a cycle whose scans land either side of a second
would come apart. The number is unique inside the file rather than inside the run, so a restart
carries on from the highest one already written instead of beginning again at one and folding
two places into one. A network is counted once per cycle and never once per instant, for the
same reason: two cycles fit inside one second of the clock, and each is a real sighting from a
real place.

The outing token answers the same question one size up: one file can hold several walks, the
clock cannot tell apart two that began in the same second, and `--resume` adopts the token
already in the file because that is the same walk continuing rather than a second one sharing
the pages. It goes on every record and not only on the scans, because the button marks need it
just as much.

It is drawn at random when the walk begins and is never worked out from anything, so nothing that is
put right later can change it. Up to Enodia 0.16.0 it was four bytes, which is plenty for the walks
of one person. A map can have the walks of many, though, and two that share a name are one walk to
whatever goes by it: the menu has the second on the map already when it never went in, and a run set
against a GPS has them both left out of the map. Among ten thousand walks there are two like that in
one map of eighty-six, by the arithmetic of birthdays. So it is sixteen bytes, and then it does not
happen. That is thirty-two digits, which nobody types and no menu has room for, so a walk is told by
its first eight wherever a person reads it, and `--outing` takes the beginning of a name for the
whole of it, as git does with its commits: where two walks of a file begin alike it is taken for
neither. The walks there were keep the names they have.

A scan record is always what the radio heard: a cycle without a trustworthy scan is a
`scan_failed` record with its `reason` (`radio soft blocked (rfkill)` among them), never an
empty scan. Records that belong to one interface carry `interface`, which is what keeps scans
apart when more than one is watched. An association is recorded with its BSSID, so two
`connected` records with the same name and different BSSIDs are a roam between two access points
of one network, not a reconnection. It carries the signal in the same fields a scanned network
uses, which is what makes a roam readable afterwards: you moved because the first one was
fading.

An outing is named by when it began and by the token the walk wrote on its own scans, never by
the log's filename, since `--log walk.jsonl` reused every week appends to the same pages. Nor by
the clock alone, which is what this was: the timestamp has one second of resolution and two
walks can begin inside one, and then the map refused the second as already added and
`--check-map` held the two out together as one. It is the lesson `cycle` taught one layer down.
A log written before the token existed still falls back to the clock, the same way a log written
before `cycle` falls back to it for grouping.

The name is not what decides that an outing is already in the map. It was, and the date in it is
when the first scan the notebook placed was taken, which is the notebook's doing: move the first
crossing ten seconds and the same walk begins at another second, under another name. The map then
took it a second time, every fingerprint of it doubled, and `--check-map` held each copy out against
the other and reported a map that knew the street from another day. So it is asked of the scans: one
of the same walk, by its token, that the map has is the outing being there already, whatever it was
called when it went in. Two notebooks for two parts of one walk share no scan, and both still go in.
A map that already holds a walk twice has it named by `--check-map`, instead of one measured against
the other in silence. Which of the two placings is the right one is not something it knows. Whoever
has the notebook that is right puts that one in the place of both with `--replace`, and [putting the
map into itself](#two-maps-are-one-whoever-puts-them-together) leaves one of them.

That asked which scan of its walk each of them is, and went by its second, which is what the first
of these lessons says is not enough. Since Enodia 0.11.0 a log says when to the thousandth, but one
from before does not, and neither does one that was made to share. The second outing of Dolores has
two scans in 199 of its seconds, and the third in 161. With one of the two in each of two maps, one
was lost when those were put together. With the lines of each second the other way round in one map,
199 were. And with a part of that walk in a map, cut there, the rest of it put in with `--replace`
was taken for the same walk put right, and 334 of its 2,507 scans were left. Each line had the
number of its cycle, and nothing asked for it. Now that is what says it, and [what each of them
heard](#two-maps-are-one-whoever-puts-them-together) in a map from before there was one there.

A network with nothing to identify it is kept in the log and left out of all of this. A network
is known by its BSSID, or by its name when the backend gives no BSSID, which iwd sometimes does
not, and a network that also hides its name leaves neither. Two of those are not the same
network, they are two networks nothing can tell apart, and treated as one they agreed with each
other completely: a fresh scan of one anonymous router scored a perfect match against a
remembered, different one, and the map answered with a place. So they are never folded together,
never matched, never counted as turnover and never placed. A coincidence of absence is not
evidence.

A BSSID is compared in one spelling of itself for the same reason. Hexadecimal written out has
two of every letter, and that string is what one network being another is decided by, so
`AA:BB:CC:DD:EE:FF` in a hand-edited map and `aa:bb:cc:dd:ee:ff` in a fresh scan used to score
nothing in common. The SSID keeps its case, because `Casa` and `casa` are two names somebody
chose rather than two spellings of one.

A notebook is one walk's, so a reconciliation is one walk's too. The usual file holds exactly
one and there is nothing to choose. `--log walk.jsonl` reused every week is the other case, and
there Enodia reads the last walk in the file and says which one that was, with `--outing TOKEN`
to name an older one. Everything that reads a log works this way: `--map-add`, `--locate LOG`,
and `--geocode --marks LOG` too.

Reading the whole file instead was wrong in two ways that both looked like answers. The day of a
notebook without a `date` line came from the first scan in the file, so a notebook of the second
walk was read against the first walk's date and every scan of it fell outside the notebook. And
every run numbers its button marks from one, so the second walk's mark 1 took the place of the
first walk's, and a notebook of `#1` and `#2` was given the times of a walk on another day.
`--resume` counts on from this walk's marks for the same reason: an older walk in the same file
that reached mark 100 would otherwise have the next press announced as 101, while the paper in
your hand says 3.

## The button, and which clock a press happened on

The notebook's weak point is the time: heard through headphones, written by hand, one misheard
digit moves a whole stretch of the route. A headset has a button, and Linux shows it as an input
device that reports every press with the time the kernel stamped it with, which is when the
press happened rather than when anything got round to reading it. Press it at each crossing and
the time is the machine's. That stamp is what separates two presses: a thumb that bounces is one
crossing, and two real presses that arrive together after a busy moment are two. Timing them by
the reading instead made the second of those disappear. It is also what the `mark` record is
dated by, back from the moment it was handled, so two crossings two seconds apart are two
seconds apart on the paper as well.

Which clock evdev stamped it with is determined rather than assumed, by asking each clock the
machine has what time it is and seeing which one puts the press in the recent past: they cannot
both, since one counts from 1970 and the other from boot. That is what lets a press which sat in
the buffer while the laptop was busy still be written when it happened. When no clock recognises
the stamp, the last press of a batch is read as happening now, which is what every press was
read as before any of this.

Enodia answers *"Mark 7"*, and the notebook only needs the crossing's name next to that number.
The `mark` records in the log carry the times, and the reconciliation joins the two by number.
One press is one crossing, so a notebook that writes `#1` twice is refused, and so is a notebook
whose numbers the log cannot answer: that usually means the wrong walk of the log was picked,
which is what `--outing` is for. A notebook with no numbers and no log is the ordinary other
case, and it says the times are simply not known.

## A GPS beside the walk, never in it

Enodia has no GPS on purpose, and that stays true: nothing in the walk reads one, and nothing that
finds you on a map goes by one. What a GPS logging on its own beside the walk can give is a better
map, afterwards, and [a measure of the answers](#a-run-set-against-a-gps). The first thing it gives
is the ground truth the notebook already has room for, coordinates on the crossings, and `--geotag`
writes them there. Three choices in it are worth saying.

The crossings are timed by the walk's own log, not by the GPS. A bare `17:45:03` is on no day
and in no time zone, and a button mark has no time without the log, so reading both the way
the reconciliation reads them is what puts each crossing at the moment the reconciliation
will. A time in the notebook, and in a log from before Enodia 0.11.0, is to the second, cut and not rounded, so 17:45:03.9 is `17:45:03`: the GPS is asked about the middle of that second, which takes away half a second
that would otherwise always point the same way, the way the walk was going. A time written to
the minute is not looked up at all. Anywhere in that minute is most of a block away, and a
corner placed there is the confidently wrong answer the lookup refuses too.

A place is all its passes, not the first of them. A GPS in a city strays by metres, and
differently each time, so the median of the passes is written on every line that names the
place. A place whose passes are more than 40 m apart is refused whole: that is farther than the
GPS strays and nearer than the next corner, which is what a misnamed crossing or a wrong time
looks like. Naming the lines that disagree, and writing none of them, sends the question back
to the notebook, which is where the answer is.

The match is the laptop's clock against GNSS time, and the time of day is a clock somebody sets.
Enodia and asterpipe run on one laptop, so both also write `CLOCK_BOOTTIME`, which nobody does,
and the crossings go by that. No position arrives before the GPS took it, so every arrival says
that clock is ahead of GNSS time by at most so much, and says it of other moments too, plus what
the clock may have drifted in between, taken as 100 parts in a million. The least of those is
the answer, and a phone that sends in bursts only adds arrivals that say less.

A bound is not a measurement, so the arrivals in the two and a half minutes before a crossing
and in those after it each have to bear the answer out to within two seconds. A phone that held
everything back, or a GNSS time that jumped while the phone learnt the leap seconds, fails one
side or the other, and the crossing is left for the notebook's owner. The same clock keeps the walk itself in order. A time of day set back in the middle of it puts
scans after the corner they came before, and corners before the one they followed; set forward,
it stretches a block. So a walk is read with its times written again from `CLOCK_BOOTTIME`, in
one place that every command goes through, and only where a step is found: a walk whose clock
nobody set is read as it always was. A time in the notebook was read off the clock as it stood,
so it is moved as the records around it were. One the clock said twice is taken as the first
that fits the route, one it never said as the moment it was set, and both are reported in doubt.

What no arrival can show
is a delay they all had: it reads as clock. The time of day is the only witness to that, so
when it puts even the promptest arrival more than two seconds late, nothing is written unless
`--trust-clock` says to.

For an outing nobody noted a corner of, `--notebook-from-gps` writes the notebook itself, and what it
writes is still a notebook. The first map made from a GPS, by a script, had a crossing for every
second. Its scans were a metre from where they were taken and it could answer very little: 1,700
stretches of three metres, one scan in each, so nothing changed along any of them for the levels to
place a scan by, and a second pass of a block was somewhere else under another name. The GPS is
asked only which corners were passed and when, and gives up some of its accuracy between them for a
map that knows what a block is.

The button's marks are the other witness, and each is asked what it is good for. The GPS knows
where, and the button knows that there was a corner and when. So a mark never moves a crossing the
GPS saw well, and does say that one it missed was there. It is given a name only when a single
corner can be meant. No outing yet has both, so this was tried on the third Dolores one with made
up marks and silences: with the GPS silent for 14 seconds around 12 of its 51 crossings, it found 40
of them alone and all 51 with the marks. In silences of 30 seconds the marks were left to be named by hand,
and none was named wrong.

Between the crossings, `--gps` puts each scan where the GPS was. It was measured before it was
written, on the third Dolores outing: each pass of a repeated block located from the rest of the
map, one scan at a time by the levels, and compared with the GPS itself. The map's own scans came
to 1.9 m from the GPS, against 3.3 m shared out by the clock and 5.1 m by movement. What was
located from it was 10.8 m off with either the GPS or the clock, and 11.6 m by movement. On an
even walk, where the scans sit on the block is not what limits the answer.

A stop is another matter. With stops of a minute added to a third of the passes, by repeating the
real scans around a moment and the GPS's own wander while the phone lay still, the answer was
11.1 m off by the GPS, 13.9 m by the clock with nobody to write the stop down, and 14.3 m by
movement. The stops were simulated on one outing, so the size of that is a guess and only its
direction is not. The scans repeated were those up to two either side of the moment, so the networks
went on changing a little more than for somebody standing still, which tells against movement.

So the GPS decides the fraction along a block and nothing else. The blocks stay the notebook's,
and the map does not say which of its scans a GPS placed or trust those more: on these numbers
that would be a complication with nothing to show for it. Only where
[two maps](#two-maps-are-one-whoever-puts-them-together) have one walk in two ways does the one by a
GPS go before the other, since one of them has to. Where the GPS cannot say, a scan keeps
its share of the way between the scans either side that it did place, because its share of the
whole block could put it tens of metres behind the scan a second before.

## What the machine says about itself

Both Wi-Fi daemons can randomise the address used for scanning, which is a different setting
from the one used once you are associated, and both do it by default. `--preflight` asks which of
them answers for the cards of the walk, reads what that one was told and says so on the `scan mac`
line, and warns when somebody has turned it off.

That iwd does it is not in its manual, so for a while the line said it could not tell. Its source
does say it. While joined to no network it scans under a random address, or, with a card that has no
such thing, listens and sends nothing, unless it has a hidden network to look for. Joined to one, it
scans under the address the interface has. `DisableMacAddressRandomization`, under `[Scan]`, turns it
off. wpa_supplicant's settings are not read, and there the line says so.

Of what NetworkManager was told it says `OK` for one thing only: NetworkManager, set once, in a section NetworkManager reads
device properties from, to a value NetworkManager documents, with no mask. A value that is
neither a yes nor a no is a warning about a value the daemon was not asked for, since reading
anything that is not an off as an on turned a typo into a green line.

A file held back by `[.config] enable=false` is skipped the way NetworkManager skips it, and one
held behind a version or environment predicate is reported as a file whose effect is not
established. The same key under `[main]` parses perfectly and does nothing, so it is reported as
doing nothing rather than as the machine's setting. A `wifi.scan-generate-mac-address-mask`
fixes some bits of the scanning address and randomises only the rest, so with one set the word
is withheld: how much of the address actually varies is not worked out here. And iwd's own
setting is never an `OK`, because it is documented as the address the interface uses, which is a
related question and not this one.

Enodia does not change it, on purpose: that needs root, which nothing else here does, and it
fights the daemon that owns the interface and will be reverted. The daemons already have a
supported way that survives reconnects and suspends, which matters when the laptop spends four
hours in a bag. So this catches rather than corrects, the way the corner names do. The lid is the
one thing about the machine that Enodia sees to, since that takes no root and is over with the walk.

## What a walk was made with

Two cards hear one street differently, and so do one card with two antennas, one laptop in a
backpack and in a hand, and one card under two daemons. When the levels of a real walk came out
anything from 4 to 19 dB from the mapping day's, the way the laptop was carried may have been
why, and nothing in either log said how it had been. A difference between two walks is the
equipment's or it is the method's, and which can only be told if the equipment was written down
when the walk was made, by the machine that made it: a log changes hands before anybody sets it
against another.

So the first scan of a recording describes each card it listens with. Which card it is the
kernel shows to anybody: its numbers, whose variant of it the laptop's maker fitted and which
revision, and the driver. The firmware is the driver's to say, and it is asked as `ethtool -i`
asks. The antennas are the kernel's, asked as `iw phy` asks, and they are the ones the card has
and the ones it is set to use, which is as much as a card knows: what is screwed onto them it
cannot tell. The daemon is asked through ifpeek which it is, and whether it sweeps the channels
it is asked for. None of it takes root and none of it may stop a walk: what does not answer is
written as not known, and the walk starts.

What no card can tell is for whoever carries it to say, with `--equipment`: the antenna, a card
at the end of a cable, the backpack. A line of free words and not a list to choose from, since
which of them will turn out to matter is not known yet. They are the first words to go from
the command line into the log, and a command line is bytes: typed in another encoding than
the terminal's, they are text that no file takes, and the scan that said them would not have
been written, nor any scan after it. So nothing goes into that first scan that cannot be
written, and a letter that could not be read is a mark where it was.

That was done for what the first scan says of the equipment, and one thing in every scan was left:
the name of its card, which `-i` takes off the same command line. The reason a scan failed for is
another, in the words of whatever failed. So it is every line now, and not the first scan: half of a
pair is written as the mark wherever in a record it is, and there is no record that the log cannot
take.

And each scan says what it asked for and how long it took, beside what it swept. That is the
instrument too, and the part of it that changes from one scan to the next. iwd started without
`-E` sweeps every channel whatever it is asked, which the preflight says beforehand and the walk
once on the screen, when `--sweep busy` was asked for, and neither is there when the log is read
a month later. In the log it is a scan that asked for 13 channels, swept 38 and took five
seconds.

One thing went in and came out again. The driver gives a version of itself along with the
firmware's, and on the card this was written with it is the release of the kernel, which the
log has already. What is kept as the driver's version is the one its module declares, and a
driver that comes with the kernel declares none.

**Which card it was, and not only which model.** All of that is of the model, and two cards of one
model can say it of themselves to the last word. When one was changed for the other half way
through a walk, Enodia looked at the card again, as it does at any that comes in, found it to be
what it had said and wrote nothing. So each card goes by a name of its own. What tells a card from
all the rest is the address it was made with, and an address is what this project takes out of
whatever it shares. So the name is worked out from the address with a key, as a pseudonym of an
export is: the same card has the same name in every log, and the address is in none.

It is the address of the card and not the one of its interface. That one is what others see, and a
system may change it so as not to be recognised. The kernel has both and shows them to anybody. A
card can also come with none, and two drivers that were looked into (mt76 and rtw88) then make one
up each time it is plugged in. An address made up says so of itself, by one bit of its first byte,
and a card named by it would be another on every walk, so it has no name. Two cards that their
maker gave one address to would have one name between them.

The key is not the one of the exports. That one may be lent, so that two people's walks can be told
to have heard the same routers, and to whoever has the key a name is as good as the address: the
first half of an address is its maker's, and the sixteen million there can be of one maker were
gone through in 24 seconds. And a walk, which asks for its key again whenever a card comes in, has
no other use for the one that everything published rests on. So there is a second one beside the
first, made as carefully ([Publishing a walk](export.md) says how), and a walk that can neither
make it nor read it says why and starts all the same, with its cards unnamed.

The name is in the log and in the map, which are their owner's, and goes no further. The manifest
of a dataset does not have it, and nothing made to share does, `--keep-equipment` or not: every
other name that is published is another one under another key, and this would be one in all of
them.

One thing is left out. The daemon's version is not written, since it is ifpeek that asks the
daemons and it does not ask them that. And for a time the description stayed in the log: the
manifest of a dataset kept of a card what it had kept before, and what was shared kept none of
it, until two walks could be set against each other. They can now, and it is in both
(*Two sets of equipment on one walk*).

## What a run said, and how it went about it

The log of a run that was followed had what the run heard, and nothing of what it made of it.
Going through it again gives answers, and they are the run's own only when they are worked out
as the run worked them out: on the same map, on foot or on a bicycle, by the networks or by the
signal. None of that was in the log. It was in a command somebody typed that evening, and the
map is a file that is another map, under the same name, once an outing is added to it. So a log
read a month later could be set against a GPS, and not against what was on the screen while it
was written.

Now the first scan of such a log says how the run went about its answers, beside what it was
made with: the map, by the name of its file and the SHA-256 of the bytes it was read from, and
every option that decides what is made of a scan, by the word the command line takes for it. A
log is read by somebody before it is read by a program, and whoever reads `"travel": "bicycle"`
knows what to type. The digest is of the bytes and not of the fingerprints read out of them, so
that `sha256sum` says whether a file at hand is that map, and it takes a few milliseconds of a
start that takes a tenth of a second to read the map. The name is the file's and not the path
to it, which says whose home it is in. How the channels are swept is not among them: that
decides what is heard and not what is made of it, each scan says what it swept, and the first
says what was asked for.

And after each scan is what the run said of it. It could have been a field of the scan. It is a
record of its own because the scan is written before anything is made of it, and has to go on
being: a log is what is left of a run that stopped at a scan, and then that scan is the one that
is wanted. An answer names its scan by the cycle, as a flag does.

It keeps the two things a run says of a scan, what the scan matched and where the run had you
after it, since between them they tell apart the four things a run does with one: go by it, hold
the answer from before over a scan that matched nothing, not go by a match that is not enough
to say it is back on the map, and say nothing. The third outing on the map of the first does
them at 1,353, 137, 66 and 227 of its 1,783 scans. In the first of the four the two are one
answer and it is written twice, which is nearly a third of the 29% that the answers add to such
a log, and what lets each line be read without the ones before it. With them is what a run works out
for itself and then goes by, where that is left to it: how it took you to be going (`--travel
auto`), and what it corrected the card by (`--match signal`). What a panel shows beside an
answer, how many walks agreed and how many of the networks the map knew, is not kept. It comes
of going through the scans again in the same ways, and the log now says which those are.

Why write down what can be worked out again? Because it cannot, quite. A run keeps to its pace
by the moment each answer was worked out, and what the log has is the moment each scan was
written, which is some thousandths of a second before, now and then some hundredths, and not
the same each time. The third outing was played back to `--locate --watch --log` as a radio, at
the times its scans were taken, which the laptop's own log has to the millisecond and the sample
of it to the second, on the map of each of the other two and in eight sets of ways, and each of
the sixteen logs was then gone through again from itself alone, on the map it names and in the
ways it says. With the two moments the same, every answer came out as the log had
it, all 1,783 of each. With the answer 2 to 10 ms after the scan, up to 661 of them differed in
some digit, none by more than 0.14 m and none in which of the four it was. With 5 to 60 ms it
was up to 1,222, by half a metre at most, and on one of the maps one answer was on the map by
one clock and not enough to go by on the other: a scan that matched nothing, 15.004 s before by
the log, was still among the fifteen seconds of them that a run takes together, and by the
log's times it had gone out. So the log says what the run said, and going through it again says
what the same rules make of the same scans, which is next to it and is not it.

The ways are said on the first scan, and again on the first one after somebody has the run go about
its answers otherwise (*A run looked at while it goes on*), so the ways of an answer are the last
that were said before it. Neither they nor the answers leave with a walk that is shared: an answer
is a street by its name and how far along it, and the ways name a map.

**`--as-recorded` reads both of them back.** For a time nothing did. `--locate LOG` goes by the
options it is given, which are one set of them for the whole log, and what came out could be taken
for what the run had said. The third outing was followed on the map of the first, as by default to
begin with, with `--travel bicycle` from its scan 901 on, and with `--along matches` in the place of
that from 1,301 on. Gone through again with no options, 676 of its 1,783 answers were not where its
log has them: 587 a metre or more from there on the same block, 54 m at the most, and 89 on another
block, or a place where the run had given none, or none where it had given one. Nothing said so.

**The answers are read, and only what they rested on is worked out.** They could have been worked
out again too. In the ways that the log says, changed where it says that they changed, all but 4 of
the 1,783 came out on the same block and within a metre, and all of them did with each answer at the
time that its own record has and not at that of its scan. But that is on the same map and by the
same rules, and somebody goes through a log months later, with another version, on a map that has
been walked on. On the map of the second outing 1,572 of them come out otherwise. So what is shown
is what the log has, and nothing that is done to the map or to the rules changes it.

What the log does not have is what an answer rested on, which is most of what there is beside it on
the screen: how many walks agreed, the other block, how well the last seconds matched, how fast
somebody was going. That is worked out as the run did it, and is shown only where it comes to the
very answer that the log has: on the same stretch, within a metre, matched as well to the hundredth,
and as much in doubt. Where it comes to another there is a dash, and that other one is told apart,
in words. The walks that agree with an answer that the run did not give would have stood there as
the reasons for the one that it did.

**The map is as it was, as far as it says.** A walk is left out of the map that it is gone through
on, or each of its scans finds itself. A run that is gone through as it went had none of the walks
that came after it either, so they are left out as well, by the times of their scans, with all that
they say of the rest. With a walk since then that had a corner half way down each block every one of
them was two, and that went on being so once it was out: none of the 72 answers of a run could be
set against its GPS, since there was no such block as it had said. A map does not say when a walk
was put in it, and one that was walked before the run and put in after it is taken for one that the
run had. That the map is another is then for the SHA-256 to say.

**It has to be asked for.** A log is gone through again to see what other ways, or another map,
would have made of the walk, and what the run said does not tell that. But whoever gives none of the
options may well be after what it said. So when the run had other ways than the default, and it is
worked out as by default because nobody asked for anything, that is said, with the ways that the run
had and what to add to have its answers. The options are refused together with `--as-recorded`, as
anything is that would be dropped without a word.

## Two sets of equipment on one walk

A difference between two walks is the equipment's or it is the method's, and a log that says what
it was made with says only where to look. What tells the two apart is two logs of one walk, made
at once with two sets of equipment: both were at the same place at every moment of it, so nothing
they differ in is the street's. `--compare` sets them against each other. Nobody has made such a
walk yet, so every number here is of the third Dolores outing taken apart into its even scans and
its odd ones, which are two logs of one walk made with one card, a scan every two seconds each
(`dolores-gps-equipment.txt`).

**One card twice is the measure.** Those two read the same at the median, and half of their pairs
are within 4 dB of each other. Gone through on the maps of the two older outings, the two runs had
the walker on the same block in 78% of the seconds both had a place in, 5.9 m apart at the median
and within 21.8 m nine times in ten, each of them 13 m from the GPS at the median. Two readings of
one network a second apart are not the same, and two runs fed alternate scans are not on the same
block every second. That is what any two logs of one walk differ by, and only what is beyond it
is the equipment's: two cards that came out on the same block four seconds in five would have
been told apart by nothing.

**How far apart two cards read is measured here, where a run has to learn it.** A run that matches
by the signal learns how far its card reads from the map's as it goes, at the places it is sure
of (*Two cards hear one street differently*). Two logs of one walk have it with no map: the
levels each heard one network at, at one moment. Which pairs count is chosen as it is there, by
the mean of the two readings, and for the reason found there: chosen on one card's reading, a
card that misses its faintest networks keeps of them only the readings that came out high. The
odd scans made 6 dB lower, with nothing under -90 dBm, came out 6 dB lower, on 2.4 GHz and on
5 GHz alike, from 1,655 pairs.

**A reading is paired with the nearest of the other's, where it is the nearest to that one too.**
The first rule was each reading with the nearest that was in no pair yet. Two sets that scan in
turn are as near to the scan before as to the one after, and once the first pair of a network had
gone to the later of them, every reading after it found its own taken and went to the next: a
scan apart all the way down the street, and always the same way. Two logs with nothing between
their clocks came out a quarter of a second apart on the outing, and three quarters on a street
made up for the tests. Paired so, no reading waits on another and none is in two pairs.

**A moment is as long as the set that scans less often needs, up to six seconds.** Two readings
2.5 s apart are of one moment: half of what a sweep of every channel takes, so that two cards
sweeping so always have a pair. But the two cards of one laptop are asked in turn, and under a
daemon that sweeps every channel for each of them their readings of one network are five seconds
apart every time. With the clock of the odd scans taken to be out, which sets each reading
against one from that much earlier or later, the strong pairs were 5.2 dB from their median on
average as they were, 8.3 dB at four seconds, 10.0 at six and 12.9 at ten, and the median itself
did not move before twenty. So readings some seconds apart say the same of the two cards, less
sharply, and a moment is 0.6 of the time from one scan to the next of the set that scans less
often, no less than 2.5 s and no more than 6.

**The clocks are told apart by what both heard.** Two laptops have two clocks, and ten seconds
between them are fourteen metres at a walking pace: the two runs would be set against each other
at two places. The same figures say how the clocks stood. The pairs are least far from their
median with the times of the second log moved by as much as its clock was ahead, and 22 dB from
it with a minute between the two, which is what two walks of two streets are. So it is looked for up
to ten minutes either way, every two seconds on the readings that can be in a strong pair, and
then by the half second around the best of those, between the half seconds: logs made to share
have their times to the second, and at every half second such a pair is as near to the scan
before as to the one after. The odd scans with their clock put 12 s behind were found 12 s
behind, and read by the clock of the even ones they were the log they had been. Where the pairs
are nowhere clearly more alike than they mostly are, the logs are refused as not of one walk,
and not read at whichever lag came out lowest. Under 2 s nothing is moved, which is what the
search can tell and under 3 m. Two logs of one start of one machine say so (`boot_id`) and are
not looked at.

**By the second, and each run by its last answer.** The two sets scan when each of them does, and
one may scan twice as often as the other, so their scans are not to be paired. A second is the
same to both. At each one a run is taken by its last answer, as whoever follows it sees it, and
for no longer than ten seconds, or two scans of the set that scans less often: a run that has
stopped scanning says nothing of where you are.

**The walk is left out of the map by either log.** A walk that is in the map is left out of it
before it is located (*A run gone through again*), since each scan would find itself there. With
two logs of it a scan of one would find the other's of the same moment, taken a metre away. So
the map is the one without the walk, by the token of either.

**A walk made with two cards is one log.** A second card in the laptop is the nearest second set to
hand, and Enodia asks every card in turn and writes a scan for each under its interface. Taken apart
by the card that is two logs on one clock. What recorded the walk is said once, in a scan of
whichever card was asked first, and describes them both, so each side is told it and has of the
cards described there the one its scans name.

Said once, it was of the cards there were as the walk began. A second card plugged in half way had
its scans in the log and was in no description, so the manifest had one card, and the report, which
took whatever cards were described where a side's own was not, gave it the hardware of the first and
said that the two were the same. That is the one thing the report is read for. So a card is looked
at when it gives the walk its first scan, and again when it is back after it could not scan, since
what is back under a name may be another card. With a scan a minute there is time to change one for
another and have none fail, so the number the kernel has the interface by is read at every scan: it
gives a new one to each that appears, whatever its name. Where it is not what was said, that scan
says it all again, and one of the same model is not what was said, since each goes by a name of its
own (*What a walk was made with*). A card that only went and came back is said once. The scans of a
run that is followed are what all its cards heard between them, and name none. So the look says
which cards answered, and a card that is in one and was not in the one before is looked at. And a
side whose card is described nowhere, as in the logs written before this, is told to be one nobody
can tell.

**The cards are in the manifest now, a field at a time.** What says what a dataset is without
opening it is its manifest, and which card made it is part of that. Schema 2 has each card as
the log describes it, and what `--equipment` said. A card is taken by the fields one is known to
have, and a manifest with any other is refused: what a later Enodia says of a card, as the name
it goes by, waits in the log for a layout with a place for it. Schema 1 is read as it always
was, and a revision of one is written in schema 2 from what its log says.

**To share it is to be asked.** What is shared kept none of it, and still keeps none unless told.
The number a maker gives its variant of a card tells the make of the laptop, and the channels a
card may tune to tell which part of the world it is in, on a walk moved to an artificial origin
so as not to say where. But the walk that somebody else can set against theirs is one that says
what it was made with. So `--keep-equipment` leaves it, a field at a time and only the ones it
knows, with each interface under the pseudonym its scans have and nothing of a checkout, and of
every scan what it asked for, all that it swept and how long it took. It says what that gives up
each time it runs, as `--keep-places` and `--keep-time` do.

Three things it does not do. It does not say what the equipment is worth to a map: how far off a
map made with one card is when walked with another is for `--check-map --card-offset` to say,
with the offset found here. It does not read what a run that was followed said at the time,
though two of them followed at once have their answers in their logs (*What a run said, and how
it went about it*): it works the answers out again from the scans, on the map it is given, so
that both are on the same one and in the same ways. And one walk is one sample. What a card
hears depends on where it is carried and which way it faces, and a difference is the
equipment's once it is there with the two changed over.

## Suggesting a next step without pretending to know one

`--assistant` opens a menu that suggests what to do next, and the whole of that suggestion is a
short list of rules over files that exist. Not because a model would be worse at it, but
because the rules can be read, argued with and tested, and because the honest answer to most of
them is one this program can actually support.

| The state | What it suggests |
|---|---|
| No usable log anywhere | Walk a couple of blocks |
| An outing is not on the map, and a GPS went along for most of it | Write its notebook from the GPS |
| The newest outing is not on the map, and has button marks and no notebook beside it | Transcribe the notebook |
| An outing is not on the map, and something beside it reads as a notebook | Add it to the map |
| The map holds exactly one outing | Walk the same blocks again on another day |
| The map holds two or more | Measure it |
| None of the above | Nothing. The menu is drawn with no suggestion on it |

The rows about an outing are asked of the newest one that is not on the map, and then of the ones
before it. Most of it is half of its minutes or more, and a block or more of ground: a trial at
home with the phone on the table has every minute of a walk that went past no corner. And the
GPS row steps aside for a walk somebody wrote down, one whose notebook is already there or that
has the button's marks and a notebook beside it. That one goes to the map, and which GPS to place
it by is asked on the way.

The last row is the one that matters. A menu that always has something to suggest will
eventually suggest something it made up, and this one is allowed to say nothing.

Three questions it is asked all the time and refuses to answer, because Enodia does not record
what they would need:

- **"Has this outing been reconciled?"** Nothing writes that down. A report goes to the terminal
  and leaves no trace, and even `--csv` leaves a file with no outing named in it. The knowable
  neighbour is **whether the outing is on the map**, which is cheap: a map's outing name is
  `<when it began>/<token>`, so the token after the slash answers it without reconciling
  anything. That is the question the rules actually ask, and the outings screen says in so many
  words that the other one is not shown because it is not written down.
- **"Is this notebook the one for this log?"** Nothing links a log to a notebook somebody wrote.
  There is no naming convention, and the assistant does not invent one: it offers the files that
  read as notebooks, says they are only what look like one, and a path can always be typed
  instead. One written from a GPS is the exception, since Enodia names it after its walk's log:
  it comes first for that walk, and is not offered for another.
- **"Is the map any good?"** Only `--check-map` says anything, and only with two walks in it.
  With one, the screen says there is nothing to hold out and nothing to measure, and suggests
  the walk that would change that. And a map that is there and will not open is not a map
  with nothing in it: every rule below the notebook one turns on what the map holds, so when
  it cannot be read they are all suspended and the menu is drawn with no suggestion on it.
  A count worked out from a file nobody opened would be a number invented to fill a line.

One it does answer is **"was this GPS on during this walk?"**, because the times of both say so,
by the laptop's clock where the GPS log has when each line arrived. It has to be cheap, since the
menu asks it of every outing not on the map each time it is drawn, and asterpipe adds to one file
for as long as it is given the same name: the half hour of the third outing is somewhere in 22 MB,
which take three seconds and a half to read. The lines are in the order they were written, so the
walk is found by halving, and five hundred places inside it say for how much of it the GPS had a
position. That is three hundredths of a second, whatever the size of the log.

A GPS log used to be worse than unanswered for. It was one more outing on the list, of no scans,
and being written every second it was the newest log in the directory, so `--resume` carried the
walk on inside it. Now a file is what its first line says it is, an outing's log, a GPS's, a map
or the streets, and not what it is called or where it was left.

## The map is added to whole or not at all

Adding the same outing twice is refused rather than done, since a doubled outing pulls every
answer towards itself. An outing goes on whole or not at all, written beside the map with the
permissions the map already had, and moved into place, because that refusal is what makes a
half-written walk unrepairable: the map would hold a third of it, call the outing present, and
add nothing on a second run. The log is the opposite case and is appended line by line, since
there everything already written is worth keeping.

Where the map is a link, the place is that of the file it leads to. Up to Enodia 0.16.0 it was the
link's: a map kept in a synchronised folder and called from where maps go got a file of its own
there with the new walk in it, and the one in the folder never had it.

## A map says where each walk in it came from

A map was its fingerprints, and what each says is where a scan was and what was in view there.
Which log that scan is in, what the notebook said of the corners, whether the walk was shared out by
the clock or by the networks: whoever added it knew, for as long as they remembered. Of the three
maps of Dolores that come with Enodia two were made one way and the other another, and nothing in
them said so. A place that looked wrong could not be followed back to a line of anything.

So a map is a set of walks, and each has a line of its own, a source, before the first of its
fingerprints. It says two kinds of thing, which are not alike. What was recorded happened once: a
walk has the name it was given as it began, and its log is what it is. Where its scans were is
worked out, and is worked out again when a corner of the notebook is put right or when Enodia gets
better at it. The first kind is named at random and never changes. The second is named by what it
was worked out from, so that the same files gone about the same way have the same name wherever that
is done, and any other have another.

Two things are left out of that name on purpose. One is what the files are called, since a log that
was moved is the same log. The other is which Enodia did it, which is written beside it. With the
version in the name, a map made again after each update would have a new one on every line, and the
few fingerprints that had moved would be lost among thousands that had not. Without it they are the
only lines that differ, and a new version can be set against the old one by comparing two files.

The log is known by the digest of the lines of that walk and not of the file. `--log walk.jsonl`
reused every week is another file each time, with the same walk in it. For a file of one walk it is
the digest `sha256sum` gives, so nothing of Enodia's is needed to check it, and a dataset, which
keeps those very lines, has the same one in its manifest. And every digest is of the bytes the
scans were placed by and not of the file read again afterwards: somebody who saves the notebook in
between gets a map of the one or of the other, and never the places of one under the digest of the
other.

A fingerprint says which cycle of the log it is, which with the log at hand is the line, or one for
each card where several scanned at once. It says where it listened too, because a network that is
missing from it means one thing on a channel that was swept and nothing at all on one that was not.
A walk that sweeps some channels a cycle is filled in with what the scans before heard on the
others, and those networks say which scan it was that heard them. Of the 2,507 fingerprints of the
second walk of Dolores every one had listened on the same 26 frequencies in the end, and with those
on each line the file was an eighth longer, so the source says them once and only one that listened
on others says so itself. All of it makes the three maps of Dolores 1.5, 3.5 and 3.2% longer than
they were.

What a walk was made with goes in as well, as its log has it. The levels of a map are the levels of
the card that made it, and a map of several walks had no way to say that they were several cards.

The sources are lines among the others, and not the head of the file or a file beside it. A map gets
copied, cut and put together with `cat`, and `--map-add` of an older version goes on adding to one,
and what that does to a line among others is nothing. A source is of the fingerprints after it until
it is said again, so two maps that both have a walk can be one file and each half goes by its own.
In a file that was sorted, one that comes after its fingerprints is of them all the same. And a
fingerprint whose source is missing is one of which nothing more is known, and finds you as well as
any other. Every version up to 0.16.0 skips a line it cannot use, so each of them reads this as the
map it is. A source has no field by which a log is told from a map, and least of all an `event`:
with one, a map kept beside the logs was the newest log there to 0.16.0, and its `--resume` would
have carried the walk on inside it.

## Finding out where an older map came from

The maps there were say none of that, and the files they were made from are mostly still there. The
one thing nobody can be asked is which way each was made, months later, and there is no need to. A
walk placed by the wrong notebook or by the wrong pace does not come out as it is in the map. So
`--map-upgrade` places it every way there is until one does, and that is the way it was made, or
one that makes no difference.

Every way there is sounds like a lot, and most of it goes at a glance. Which stretch each scan is on
and how long that stretch is are the same whichever way the scans are shared out along it, and they
take milliseconds to look up. The notebook of another day falls there, and so do streets that are
not the ones. What is left is one or two notebooks, two paces, and the GPS logs that were on during
that walk, tried last because reading one takes seconds and most walks had none. A map of the three
walks takes some five seconds with every file of theirs at hand.

It has to know what Enodia did otherwise at the time, where that shows. Before 0.7.0 a scan of some
channels went in with those alone, before 0.9.0 no network had its frequency, and before 0.13.0 a
scan at a stop had how much of the wait had gone by as a share of the block. None of those is
another way of placing a walk, and each would have looked like one. How a street was followed before
0.1.5 is not carried along to be able to tell, nor how the pace by movement took a log of a later
Enodia before 0.7.0: those walks come out as placed nobody knows how, with their log and their
cycles found. Every version published made a map of each of the three walks of Dolores, each way it
had, and from 0.7.0 on every one was found out exactly.

What cannot be found out is written as not known, and never as the likeliest. One reason for it is a
good one: a corner of the notebook was put right after its walk had gone in, and the map refuses the
walk a second time and keeps the places it had. The notebook there is now is not the one those
places came from, and the map says so, which until now nobody could have told.

Which log it was can be one more thing that cannot be found out. Two notebooks that give the same
places are one as far as the map goes: either of them, as the map names it, is a way to come by
those places again. That was taken to go for the logs as well, and the first that gave the places
was the one. But a log also says what happened: what recorded the walk, and which channels each scan
listened on. With two logs of the same scans, each by a card of its own, the one taken was the first
by its name, and a walk made with the second came out as recorded by the card of the first. Nothing
was said of it, and it was for good, since a walk that says where it came from is not looked at
again.

So every log that has the walk is gone through now, and one is taken where it says all that the
others do. That is how a copy that lost something is told from the log it is a copy of, and two that
say the same of every scan in the map are as good as each other. Where neither has all that the
other says the walk stays as it was, and somebody has to say which it is, by naming it. What the map
says is asked before anybody is: which channel each network was on, which it has had since 0.9.0,
and what recorded the walk, where its log had been found and its notebook had not. A log that says
otherwise than that is not the one, whatever places it gives.

And it never moves a fingerprint. Placing them again with the notebook that is right is worth doing,
and it is another thing to ask for. Somebody who runs this on the only copy of a map, with half of
the logs gone, has to be able to know beforehand that the worst it can do is nothing. So what it is
going to write is read back and set against what there was, every scan, place and level of it, and
if one of them differs the map is left as it was. The lines it has nothing to say of go through as
bytes, the ones that are not even text included, and so does whatever somebody else had put in a
line. What a later Enodia wrote is not touched: this one cannot tell what it would be losing.

## An answer can be followed back to its lines

Once a map said which log and which notebook each of its walks came from, there was still nobody to
ask it. An answer that looked wrong was a place and a percentage, and all there was to do about it
was to walk everything again. `--map-blame` goes the other way, from an answer or from a street to
the lines that it came out of.

**What it takes apart is the answer that was given.** Looking for what is like the scan and listing
it is easy, and it explains some answer, which now and then is another one. So the answer is worked
out again by the code that gave it, with the scans before it having the say that they had, and what
is told are the terms of those sums. Of 297 scans of the third outing, on the maps of the other two,
what was taken apart was what the run had said of the scan in every one. An answer of a run is that
and one thing more, the pace that it is kept to, which is no doing of the map: it moved the 1,527
answers of that run by 3.9 m at the median and none of them onto another block. So the answer is
taken apart as it was before that, and how far the pace took it is said after it.

**How much of an answer is of an outing is not how much would change without it.** An answer is a
block and a point of it, and the two come from different things. The block is the one that the
passes most like the scan went down. The point is where what the scan hears is nearest to what the
map heard along the block, which is a sum with a term for each fingerprint, so what part of it each
outing has is known and nothing has to be estimated. It would be cheap to stop there. But where two
outings heard the same either of them can go, and one with little of the answer may be what keeps it
on its block. So the map is asked again without each of them, which costs as much as the answer did.
With those two maps the outing that an answer was more of had 83% of it at the median, and without
that one 71 of the 258 answers were on another block or were none. Without the other 34 were. And of
the 221 that had an answer either way, in 27 it was the other that changed it more
(`dolores-gps-blame.txt`). It is asked without the five that have the most of the answer and without
the ones that chose the block, and no others. Down a street that somebody walks every day each of a
hundred outings has a hundredth of the answer, and any of them can go.

**A line is of a file that says what it said.** A fingerprint knows the cycle of its scan, and a log
has a cycle of that number on some line whether or not it is the log that the scan came from. A
wrong line looks exactly like a right one. So the file is looked for by the digest that the map has
of it, whatever it is called by now, and where none has that one, the log with that walk in it, or
the notebook of that name, is said to have changed. In a log that has changed a scan is found by its
cycle and its time together, and in a notebook that has, the two crossings have to be the ones that
the pass was between. Where they are not there is no line to give, and none is given. A walk that
was packaged has its log and its notebook in a dataset as they were, and those go before one's own
that have changed. In there nothing is gone by for what it is called, since every log is
`outing.jsonl` and every notebook `notebook.txt`, and each is read first to see that it is what its
manifest says.

**Which dataset has a file is looked up, and not written down.** A dataset has a name, a version and
the SHA-256 of everything in it, and nothing led there from a map. The name and the version could
have been put in the map with the walk. But a walk can be packaged after it has gone in, and is
packaged again with nothing of it changed: the three walks of Dolores have been through sixteen
versions, with one log and one notebook each. A map that named one of them would be another map for
each, and [the same walk by two of them](#two-maps-are-one-whoever-puts-them-together) would not
come to the same file, whoever puts them together. And the `map.jsonl` of a dataset could not have
it at all, since the manifest has the SHA-256 of that map, and neither can be finished before the
other. So the map says what its files were, which goes on being true, and it is the manifests that
are asked where those are now. That does for the maps there were already, and for a walk that is
packaged a year after.

**Of a dataset it is told what somebody can act on.** Every version of a walk has its log, and the
third walk of Dolores has been through eight, which would be the same row eight times. What matters
is which has everything that the map was made of, and whether the last one has something else.
Another notebook in that is a corner that was put right and that the map still has as it was, and
`--map-add --replace` is what there is to do about it. The streets are another matter. Every walk of
a town is placed along the same ones and is packaged with a copy, so a year of walks would each be
in hundreds of datasets by its streets and in one by its log. They are told of the one that has the
log, and of any other only where that has not got them.

**What somebody wants to know about is seldom the last scan.** It is what they were told an hour
before the end, at a corner that they remember by the time it was. `--locate LOG` was only ever of
the last one. So `--at` goes through the run again up to the scan that somebody says, and gives the
answer that the run had then. That it is the run is the point of it. A scan looked up on the whole
map would now and then have another answer, and where the walk was added to the map since, it would
find itself. A run also goes on showing its last answer over scans that match nothing, and nothing
on the map is like such a scan. What explains that answer is the scan that gave it, however long
before, and it is the one that is taken apart.

**It does not say that a pass is in the wrong place.** A column with how far from where the map has
a pass the other outings put it was tried, for finding a corner that was noted late. It does not
find one. One corner at a time was noted half a minute late in the notebooks of the three walks of
Dolores, and at 74% of them one of the two passes that meet there was the furthest off of its block.
With the corners as they had been noted, one already was at 43%. What does tell is which way they
are off, next to which way the rest of their outing is, since each has a lag of its own. The others
put the three of them 8 m behind where the map has them, 6 m behind and 3 m ahead, and two passes
that went opposite ways are as far apart as both lags together. By that it was 92% against 41%, and
both passes were 8 m ahead or more at 75% of the late corners and at 2% of the others. That is
finding out which corner to put right, and it is another thing to ask for. It is what
`--check-corners` does, by what comes next and not by this.

## A corner noted late is told by its two blocks

Every scan of a walk is placed between the times of two corners, and each of those is one press of a
button or one line of a notebook. One that came half a minute late has some forty metres of a block
on the block before it, and in a map that is where whoever walks there next is told that they are.
Nothing in the notebook shows it, and `--map-blame` could follow an answer back to that very line
and have nothing to say of it.

**The pace of the walk says most of it.** From block to block the three walks of Dolores kept within
6, 7 and 10% of the pace that they had around there. A corner noted late has the block before it
taking longer than at that pace and the one after it less, and both by as many seconds as it was
late. The pace is that of the six blocks nearest to the corner, without the two that it is between,
and not that of the whole walk: on foot in Dolores it went from 1.3 to 1.7 m/s and back within
forty minutes.

**A wait looks like half of that, and a hurry like the other half.** Somebody stops to tie a shoe or
to talk, nobody writes it down, and the block takes a minute longer. Somebody runs to catch a light,
and it takes half of its time. Those happen on every walk, and a check that took them for a corner
noted late would be one more thing to be ignored. So what was measured at a corner is not set
against a limit. It is set against each thing that would explain it:

- the corner was noted so many seconds late, or early;
- somebody waited beside it, on either block or at the corner;
- somebody hurried down one of the two;
- the walk went on at another pace from somewhere on those two blocks, as of somebody who got on a
  bus, and each block takes what the ones on its side of there do;
- the corner was right, and it is that of another walk that was not.

How badly each of them fits is how far it leaves what was measured, in times the doubt that there is
about it, squared and added up. A corner is said to be off when the first fits better than any of
the others by 5, or by 7 with the pace alone to go by, and by no less than what it leaves over
itself, and when in that many seconds the walk went 15 m or more. A long block with nothing short
after it is a wait, however long it is.

The hurry and the bus were not there at first. Nobody gets down a block in half the time, it seemed,
so the short one gave a corner away, and no wait that was tried had one named. Then each block of
the three walks was gone down in half of its time, one after another, and by the pace alone 91 of
the 126 had a corner named beside them. With the hurry among the explanations 3 have. Then the walks
went on at twice their pace from one corner after another, and 35 of 117 were named, and at three
times it from three quarters of the way down a block, where 60 of 114 had one named. With that one
among them too none has by the pace alone, and with the map no more than 2 of the 126.

**Two things are just like it by the pace alone.** Whoever waits at a corner, and makes up for it on
the block after the next one, leaves the one in between with the two blocks of a corner noted late.
With 20 s of wait, 102 of 117 of those were named by the pace alone. And a corner whose coordinates
are off along the street has one block that looks longer than it is and one that looks shorter: with
30 m of it, 51 of 123 were. There is nothing in the pace to tell either by, and the report says so
wherever it names a corner by that. With the map they were 8, 7 of them where the others had not
been down both of the blocks, and 6.

**What other walks heard says the rest.** Where the map has others down both of the blocks, the
corner is put at each second that it may have been passed at, the scans before and after it are
shared out down the two blocks, and at one of those seconds they hear what the others heard where
that puts them. When the walk got to the corner and when it went on from it are asked apart. At a
corner that was noted late they are one moment, and at one where somebody waited they are two. How
far from where the map has a pass the others put it had been tried before, for `--map-blame`, and
did not tell which corner it was. This does, because it asks when the corner was passed and not how
far off a pass is. Three things had to be seen to first:

- **Each walk has a lag.** A scan is dated when its sweep ends and has heard the street of some
  seconds before, by a sweep of its own length on every walk. Two that went down a block the same
  way are off by the difference of their two lags, and two that went opposite ways by the sum, so
  the others have a walk late on some of its blocks and early on the rest. Both numbers are worked
  out from all of its corners together and taken out. What the others then said of the corners that
  a GPS had timed was 2.4 s off, and it had been 4.7 s off with one number for all of them.
- **It may be the other one that was noted late.** The corner of the walk that is right then looks
  early by as much. But both of its blocks take what they take, and that is the last of the
  explanations. The notebook of another walk was given a corner 25 seconds off in 56 different
  places, that walk was the map, and none of the corners of the one that was right was named for it.
- **A walk that is in the map agrees with itself.** So what the map has of it has no say, and nor
  does a second laptop that went along, which was placed by the very same notes. For a while nothing
  did that anybody had heard while the walk was going on, and that is [everybody who was out at that
  hour](#a-corner-in-the-wrong-place-is-told-by-what-is-heard-there).

**A corner with a block on one side alone needs the others.** That is the first one and the last,
and each of the two lines of a stop. Its one block is long or short, and a wait or a hurry explains
that as well as a late note does, so by the pace alone nothing is said of it. What others heard does
tell of one that was noted before the walk got there, or after it had gone on. With a stop of a
minute made at every other corner, and one of its two lines 25 s off that way, 102 of 118 were named
and no other was. The other way round somebody stood there for longer than the notebook says. Where
they stood was asked too, by what they were hearing meanwhile, and a wait 30 m down the block still
came out as one at the corner in up to 36 of 123. So nothing is said of those.

**One corner that is off makes three look off.** The block after it is too short for the next one as
well, and what others heard is at odds with both of its neighbours. So what explains the most is put
right first, and the walk is looked at again as if it had been noted so, until there is no more.

**And some of them hide each other.** Two in a row that are late alike have the block between them
as long as it should be, so neither has a long block on one side and a short one on the other. One
at a time, 7 of 222 such corners were found. When one of the two is later than the other, each has
two blocks that say something else of it. And a corner that is right, between two that are late, has
the very blocks of an early one, and it was the one that got named.

So the pace is asked about the whole walk and not about a corner: which of them would have to be
struck out of the notebook for what is left of it to go at its pace? Without a corner the two blocks
beside it are one, and that takes what the two take whenever the corner was passed. Each corner that
is struck out costs the 7 that it takes to say of one that it is off. Each block that is left costs
how far it is from the pace, and never more than twice those 7, since it may have been waited on or
hurried down. The cheapest account of the walk is come by from one end of it to the other.

The last of those was missing at first, as the hurry had been, and what somebody had waited was
shared out among the corners after it. In thirty notebooks with every corner as it was noted, and
three waits in each that nobody had written down, 51 corners were named by the pace alone. Now none
is.

That is only how they are come by. With enough of them put somewhere else there is nothing that some
corners in a row do not explain, so each has then to be off by itself, with the others right and by
what other walks heard too. This is how many were named with several off at once, by 20 to 35 s and
at random, and with two of them in a row:

| | with the other two walks in the map | right ones named | by the pace alone | right ones named |
|---|---:|---:|---:|---:|
| one corner in every 20 | 59 of 60 | 0 | 59 of 60 | 0 |
| one in every 7 | 166 of 170 | 0 | 167 of 170 | 0 |
| one in every 4 | 285 of 300 | 1 | 267 of 300 | 2 |
| one in every 7, and three waits | 139 of 170 | 0 | 127 of 170 | 13 |
| two in a row, both by 25 s | 215 of 222 | 1 | 215 of 222 | 1 |
| two in a row, by 20 and 40 s | 380 of 388 | 0 | 368 of 388 | 0 |
| two in a row, 25 s late and 25 s early | 172 of 176 | 0 | 174 of 176 | 0 |

Whoever stands at the lights has a walk like the one with three waits, and there the pace alone is
not to be trusted with several off. Two things it does not tell at all. One is a corner beside a
block that was waited on, which may have been waited on for that much longer. The other is five in a
row or more that are off alike, where a wait at one end and a hurry at the other are the simpler
account.

**A notebook that is all of it late has no corner that is.** Every block is as long as it should be,
and the check used to say that none of the corners looked off, which was true and no help. Where
there are others, all of the corners are moved together, and at some number of seconds the whole walk
hears what they heard. As they were noted, those of the three walks were within 6 s of it, and with
every corner 20 or 40 s late or early it gave those seconds and that. From 15 s on it is said. The
same notebooks without their seconds come out 26 to 44 s early, and they are: each time is read as
the start of its minute.

This is what it finds, with one corner at a time noted late or early, every corner of each of the
three walks (`dolores-gps-corners.txt`):

| noted off by | 10 s | 15 s | 20 s | 30 s |
|---|---:|---:|---:|---:|
| with the other two walks in the map | 101 of 258 | 206 of 258 | 228 of 256 | 189 of 198 |
| by the pace alone | 13 of 258 | 115 of 258 | 214 of 256 | 183 of 198 |

What it gave for the right time was some 2 s off at the median. In 3 of those 1,940 notebooks it
named a corner that was right, the one beside it. With the corners as they had been noted it named
none, and none after any of 774 waits of 20 seconds to three minutes that nobody had written down.
Of the ones that are missing at 30 s the two ends are 6 of the 9 with the map, and 10 of the 15
without it. The numbers of the rule were chosen on these same three, two of them at a walk and one
at some 10 km/h, in one town of hundred-metre blocks, and another that comes out otherwise would be
worth more than any of this. So the report says of each walk how many seconds off a corner of it has
to be, by the pace that it had.

**Nothing is put right without being asked.** What it gives is a time that would fit, and whoever
walked was there. They may remember that they stood at that corner, and then the notebook says so on
two lines and the time in it was right. So it is written into another file, with when each was noted
beside it, and the notebook is left alone. And the map goes on refusing a walk it has, since that is
what keeps one from being counted twice. `--replace` is for whoever means it: that walk's lines are
taken out, and its source with them where nothing else in the map is of it, and every other line
stays as it is, to the last byte.

## A corner in the wrong place is told by what is heard there

Somebody goes down Colón and notes Rivera, which goes the same way a block over and crosses the same
streets. All that the last section goes by is as it should be: each block takes what a block takes,
and each corner was noted as it was passed. So `--check-corners` had nothing to say of it,
`--map-merge` put it in with the rest, and from then on the map had a street where what is heard is
what is heard on another. It is easily done by somebody who is out mapping a part of town that they
do not know.

**A corner is put where the others heard what was heard at it.** The scans from around each one are
located on the rest of the map, as those of anybody who asks where they are, and at a corner that is
right they come out there. It takes two things for the walk to be said to have been somewhere else.
The middle of them comes out 50 m from the corner or more, and they are less than 0.6 times as much
like what others heard at the corner as like what they heard where they come out. By the first alone
a corner that nobody else was near would be named, since a scan is put on the nearest street that
anybody was down. By the second alone so would one where the street has other routers now, and what
is heard there is like nowhere else. Where nobody else was at the corner, as on a street that is new
to the map, they have to be 0.55 like what was heard where they come out: at 30 corners like that
which were right they were 0.50 at the most.

It is asked at more than one moment. A corner that was noted half a minute late was noted 40 m
further on. It is where the walk was when it was passed, so if it is right at the time that fits it
is right, and only its time is said to be off.

On the three walks of Dolores, each asked by the other two and by either of them, none of the 387
corners was named as they were noted (`dolores-gps-places.txt`). Then some were noted as what they
are not:

| noted wrong | named, by the other two | right ones named |
|---|---:|---:|
| a stretch of a street, as the street beside it | 187 of 194 | 0 |
| one corner in six, as the nearest one with a street in common | 115 of 119 | 0 |
| one in six, as the furthest one of the walk | 115 of 129 | 0 |

Of the 25 that are missing, 18 are at corners that nobody else had been near. The other 7 are of the
third walk and were noted as corners that nobody else had been at. What was heard around them was
at the most 0.53 like what the others heard where they were, and one of those takes 0.55.

**The length that a wrong corner gives its blocks is wrong too.** The scans from around a corner
were at first the ones that the notebook has within 25 m of it, by how long it has the two blocks to
be. One that was noted as a corner on the other side of town has two blocks of half a kilometre that
took a minute each, so no scan was near to it and nothing was said. How many seconds are 25 m is now
told by the pace of the blocks around those two. And the coordinates count for as much as the name.
A corner with its name right and the coordinates of another was taken by its name for a while, and
it is by the coordinates that the map places the scans.

**All of a notebook can be off, and then no corner of it is to blame.** With a watch that is five
minutes fast each corner is at a place that the walk got to later, and all of them came out as
wrong. With the notebook of another walk they are. So where most of the corners are not where the
walk was, all of them are moved together, two seconds at a time and up to a quarter of an hour. If
that puts most of them where the walk was it was the watch, and it says by how much. Watches off by
90 seconds to 13 minutes were told to within 8 s, all 12, and no corner was named. For the notebook
of another walk there is no such number: 2 of its corners at the most came out right, and 21 or more
did not. The first two walks of Dolores are another matter. They went past the same 39 corners in
the same order, and begun at once they were never more than 70 s apart. So the notebook of one is
the notebook of the other by a watch that is half a minute off, and that is what it says.

**A hand that is bad at every corner has none that stands out.** With half of the corners noted 12 s
off or more, 10 of 12 notebooks had no corner that was said to be late. What each one is off by is
known all the same, give or take, and the median of that is a number for the whole of it. It was 2 s
on the two walks whose corners were marked with a button, and 1 s on the third, whose notebook came
from its GPS. It is said of every walk, and from 6.5 s on as something that is wrong with it.

**What a walk says of another is worth what the walk is.** This took the longest. The stretch that
somebody noted as the one beside it is in the map, and it has a say of whoever comes next:

- Whoever comes down the street that it was on heard what the map has on the other one, by that walk
  alone. So they were told that they had been on the wrong street. Even those who had been on that
  other street, and heard something else there, were counted as agreeing. Now an outing backs a
  place only where what it heard there itself is about as much like it as anybody's.
- Whoever comes down the street that it was noted as finds what the map has there to be nothing like
  what they heard. With nobody else there, that was put on the nearest street that anybody had been
  down, and they were told that they had been on that one.
- And one that has all of its notebook off has every street like that. With a watch that was five
  minutes late in the map, a walk that had it all right was told that it was five minutes early, by
  what two others had heard: that one, and a third that had it right and was near enough to agree.

So a walk has no say of a place that it was not at itself, whether it was at another corner or at
that one at another moment. Two walks can say that of each other. Then it is the one with more
corners in a row that somebody else settles, since whoever notes one street for another does it at
more than one corner. And one with all of its notebook off has no say of anything.

**Whose notebook is off is told of the walks two by two.** What several heard down a block is put
together, and that is what a walk is set against. So when it says that a notebook is 40 s early, it
does not say who that rests on, and it may be one with a watch that was 40 s late. At first it was
asked again without the one that had been down those streets the most, which is not always that one.
Now the five walks with the most blocks in common are asked one at a time, and so are those of each
of them that does not go with it. Where that leaves it in doubt the rest are too, up to nine walks
in all. Of two that do not go with each other one is off. And the ones that are off are the fewest
that it takes for all of that to be so:

- Two that go with each other are both right or both off. To have only one of them off counts as one
  more.
- A watch is off by one number. One walk that is 86 s late to somebody and 236 s to somebody else
  is not what is wrong with both.
- A walk with fewer than six blocks in common cannot say how late a notebook is. But it can say
  whether what it heard is more like that notebook as it is or with each corner so many seconds
  earlier, and that is enough to tell which of two it is.
- Where it takes as many of them one way as the other it is said to be one, *or else* the other.
  With two walks alone it always is.

These are the walks of 900 maps made at random, each of three to seven walks in a town of three
streets, where fewer than half of the notebooks were off. Some of those were off by 25 s to ten
minutes, and some were the notebook of another walk:

| | walks | said to be off, by all together | two by two | one or another, by all together | two by two |
|---|---:|---:|---:|---:|---:|
| not off | 2,146 | 18 | 2 | 77 | 73 |
| off | 606 | 298 | 330 | 94 | 72 |

The fewest is all that there is to go by. Where half of them or more were off, 32 of the 529 that
were not were told that they were. And with one watch that is off three times down some streets, the
next two who go down there are the fewest.

**The one that is wrong may be the one that was there.** On the day that a wrong stretch goes into a
map nobody else has been there, or it would be told then. So as a walk goes in, each of the others
is asked by what this one heard. That is a tenth of a second or two for each of them, and only those
that have something against them are asked by all the map, for some seconds each. A walk with a
stretch wrong is against everybody who was down the next street, so what it says of where it was not
does not count there either. In a map of 27 walks it takes 14 seconds with one of those, and it had
taken from 50 to 76. With one that is right it takes 7, and from 20 to 23 with one that has all of
its notebook off. This is with each of those stretches in the map and another of the walks arriving
that had it right:

| the third walk was | stretches | said to be the older one | said to be one of the two |
|---|---:|---:|---:|
| down both of the streets | 43 | 43 | 0 |
| down the one that it was on, and not the other | 11 | 11 | 0 |
| down the one that it was noted as, and not the other | 11 | 10 | 1 |
| not in the map | 22 | 0 | 22 |

And this is with all of a notebook off, by its watch or for being that of another walk, as that walk
arrives or as one of those that are right does:

| all of a notebook off | in the map | times | said to be that one | said to be one of the two |
|---|---|---:|---:|---:|
| by 90 s to 13 minutes, or of another walk | the other two | 16 | 16 | 0 |
| by 20 to 45 s | the other two | 9 | 7 | 1 |
| by 90 s to 13 minutes, or of another walk | one other | 16 | 0 | 16 |

There was something to say each time but one, of a watch that was 20 s late, and of another that was
that late it said that it was one of the two. It never said for sure that it was the walk that had
it right.

**Who went along has no say, and who was out at the same hour has.** What was recorded beside a walk
was placed by the same notes, so it agrees with them, right or wrong. That was told by the clock:
nothing was asked that anybody had heard while the walk was going on. On the afternoon that some
people go out to map a town, that is all there is. With the three walks of Dolores set to one hour,
the first had 2 of its 39 corners where somebody else has them, and it has 36 now. It is told as it
is told [which logs are of one walk](#a-walk-is-one-however-many-recorded-it), by two laptops
hearing the same at the same moment, and somebody who was with it for some blocks is left out of
those.

**There is no mark for a person.** It was thought of: how good the notes of each have been so far,
and their walks weighed by it. The number of each walk is what there is to make that of. But a hand
does less to a map than it seems. This is the third outing on the map of the first two, against its
GPS, with the corners of the second noted by worse and worse hands:

| the second outing | median error | mean error | nine in ten within | on the right block |
|---|---:|---:|---:|---:|
| as it was noted | 12 m | 13 m | 24 m | 92% |
| half of its corners 6 s off or more | 12 m | 15 m | 31 m | 88% |
| half of them 12 s off or more | 14 m | 18 m | 39 m | 86% |
| left out | 16 m | 18 m | 32 m | 84% |

At 6 s that walk is still better in the map than out of it by every one of those, and at 12 s by two
of them. A street in the wrong place is a hundred metres off for whoever walks down it, and anybody
notes one once, however good their hand is. And what is known of a walk is known by its own corners:
to count against it what the same person did on another day would be to know less of it. So each
walk is told of by itself, and who walked is kept (`--walker`) so that there is somebody to ask.

## Two maps are one, whoever puts them together

`cat` was how two maps were put together, and where no walk is in both it is as good a way as any.
One that is in both was in the result twice. With a corner of the second outing of Dolores forty
seconds late in one of the two, 68 of 122 answers on those streets were in doubt, against 31 with
either of them alone. And that is the ordinary case and not an odd one: two people have a walk in
common because one of them gave it to the other, and the corner was put right after that.

What is put together is walks, then, and not lines. A scan happened once, so it goes in once,
however many maps have it and wherever each of them has it. It is known by its walk, by when it was
and by the number of its cycle, and a walk by the name it drew at random as it began, which is the
one thing about it that nobody works out and nobody can change by working it out again.

A map from Enodia 0.16.0 or earlier has no such number, and [two scans can be of one
second](#identity-and-how-the-clock-stopped-being-enough). There it is what the two heard that says
whether they are one. In a map by each of the 35 versions there have been, the 4,808 scans of the
three outings of Dolores heard the same networks as loud as in one by this version, but for 163 that
had only some of them up to 0.6.1, before a scan was filled in with the channels that it did not
sweep. So one that heard a part of what the other did is taken to be the other where it may be from
then, and since 0.9.0 it is not, for a map says the channel of each network from there on. Nor is
one that heard nothing, which is a part of whatever another did, and took the place of one that had
heard something. That leaves 3 of the 360 pairs in those outings, where the two heard the same. With
such a map cut between the two of one of them, and the parts put together, one of the two is lost,
and nothing that was heard. Nothing in either part says that there were two.

**No map goes first.** It would have been easy to have what the map holds stay and what comes fill
in the rest, which is what `--map-add` does. Then the map of one person with another's in it is not
the map of the other with the first one's in it, and where a street is depends from then on on which
of two files somebody named first. So for each scan of a walk that two maps have in two ways, which
of them goes in is told by what the two placings say of themselves and by nothing else: not by the
map each is in, how much else that has or when it was put in. The one that was put right goes before
the one that was not, one by a GPS before one by a notebook, one with coordinates for more of its
scans before one with less, one that says how it was placed before one that does not, and then
whatever is known to put a scan nearer to where it was. The last of the reasons is none, the name of
the placing, which is a hash, and is there so that everybody ends with the same one. When it comes
to that the report says that nothing says which is right.

With that the order stops mattering, and how many go at a time, and doing it again. The file is the
same to the last byte, since its lines are in an order of their own too, and two people can see that
they have the same map by comparing two digests. Nor is there anything to keep of what was put into
what. A map that remembered it would be another one for each way of getting to it, and nothing that
it is used for would come out any different.

**Where a walk was is not left to a hash.** Somebody notes the corners by their names, makes a map
to see how it went, and has them looked up with `--geocode` that night. Those are two notebooks of
one walk that have each of its scans in the same place, so nothing said which of the two went first,
and it was left to the hash. In 89 of 200 pairs of such maps the one of the two put together had not
one coordinate left, and the report said that each scan was where it had been. So how much of its
walk has coordinates is another reason, and the first after who was put right and a GPS: a place
that is some metres better is worth less than knowing which one it is. What becomes of them is told
as well, for whoever asks with `--replace` for the ones that have none.

It is in the source, as the walk was placed, and is not counted in the map at hand. What is left of
a walk in a map changes with what was taken out of it, and by that two people with other parts of
one walk would have each had their own for the better.

It was tempting to have the map choose. `--check-corners` can often tell which of two notebooks has
a corner late, and it tells by the other walks that are in the map. So the answer changes with which
of them are in it yet, and of three maps it would come out one way or another by which two were put
together first. It is said and not done. Once the map is written, `--map-merge` asks which of the
two fits what the others heard, and where that is the one that it did not take it says so, and how
to have it. [`--map-diff`](#a-map-has-the-notebook-that-it-was-made-by) says it beforehand, and
`--replace` is for whoever is to settle it.

**What is said is said of the map that there is.** Several maps can go in at once, and each was told
by what there was with that one in and not the rest. It was so at the time, and the next of them
could make it not so. Somebody had a corner of the second outing of Dolores 31 seconds late in one
map and put right in the next, and the two went into a map that had it right all along. Of the first
it was said that the scans were where that has them, that the corner had fitted better before, and
how to put it back. Of the second it was said that the corner fits as it is. With the two given the
other way round it said only that, and the map was the same one to the last byte. In 300 sets of
three or four maps made at random 127 of the 1,483 things that were said of a walk were not so of
the map that was written. So all of them go in first, and then each is told by where its scans are
in the end: with what there was before it where they are as it has them, and else with what has
them, by its name where that went in after. Every two ways of a walk that there were to choose from
come out of that whatever the order, and which of them fits is asked once of each. Every number that
was told of 7,070 walks, in all the orders of 300 such sets, was then worked out from the maps
alone, and each was so.

It was the same with what a corner goes by, and for that one map was enough. What a new walk calls
its corners was set against the notebooks that the map had before, and where one of those had made
way for another in the same merge, the corner was told to go by a name that it had lost. With maps
made at random out of notebooks that do not call them alike, of 382 corners that were told to go by
another name, or to be far from one of theirs, 80 were called what no corner of the map is, and of
494 with two maps at once, 214. The name is now the one that it has on the map that was written.

And with what a walk has in common with the map. Whoever notes a corner in the middle of a block
makes two of it for everybody who went down it, so a walk that went in before that one had been down
one more than was told of it. And the scans that the map had were counted on the streets where it
had had them, when the same merge had moved some of them to another. With maps made at random out of
notebooks that do not all have the same corners, what was told of that was not so of the map that
was written for 24 of 152 maps that went in by themselves, and for 63 of 210 that went in two at a
time. Two laptops were told to have recorded one walk by the half of it that one map had of the
second. In the half that the next map brought they had parted, and a few lines below it was said
that the map has two walks. That is told by all that there is of them now.

Of the odder maps that the merge itself was tried on, below, two of the first 1,180 reports stopped
half way, and that was of what locates a scan, which the report asks. A pass down a block went by
its number in the notebook. Two notebooks of one walk that begin at one corner, one of which ends
sooner and has a corner more by then, had two blocks of one number there, and with coordinates in
only one of the two a look at that corner had scans with them and without. Where the ones with them
had nothing in common with the scan, they weighed nought, and the place was divided by that. What
has nothing in common with a scan has no say in where it is any more. Those two blocks are two
passes by now, as is told below, and one pass can still have scans of both kinds.

**What was put right has to say so.** `--replace` took the lines of a walk out and put others in,
and left no trace of it. Between that map and a copy of it from a month before there was then
nothing to tell which was the later one by, and half of the time the correction would have been
undone. So a placing says what it was put in the place of, and how many times over that was done. It
is a count and not a date, because what has to be known is which of two was made by somebody who had
seen the other, and that one counts one more than whatever it saw, whatever the clocks of the two
laptops say. Two people who put one walk right on their own have the same count, and nothing says
which of them is right, which is how it is.

A scan can also be left with no place at all. The last corner turns out never to have been reached,
and the notebook put right ends before it. Taking those scans out is not enough, since the copy from
before has them and nothing in the map says that they are missing on purpose. So the placing says
that as well, from which scan to which. It goes on saying it once none of its own scans is in the
map any more, or a third map that has them would bring them back or not by which of the three went
in first. And it is a thing said of a scan like any other. For a while `--replace` did not take it
for one: where another map had just those scans, the two had none in common, so there was nothing to
put in the place of anything, and what somebody had asked for stayed out without a word.

It is said by when they were, so of two scans of one second it cannot be said of one alone. In a map
that somebody cut between the two, each can be by another notebook. When one of those is put right
and has a place for neither, the scan by the other stays, and so the one beside it stays as well,
where it was. Saying it of the second took the place away from both, and taking that one out without
saying it had the copy from before bring it back.

**A walk by two notebooks is one walk.** Each scan is by the better of the placings that have it, so
where the better notebook begins at a later corner the scans before that are by the other. What a
map calls an outing says when its first scan with a place was, and so the two parts go by two names.
That was so of a walk with a notebook for each half as well, and they were taken for two outings.
With the third outing of Dolores by two notebooks, one of them without its first four corners and
its last three, and the second outing in the map, `--check-map` located each part by the other,
which had been down the next block a few seconds away: 1,085 of the 1,783 scans on their block and
11.1 m off at the median. With the walk held out whole they are 986 and 12.5 m. It is the name that
a walk gave itself that says which one it is, there as here. And what is asked of a notebook, which
corner of it is late or whether it gives the places that the map has, is asked of each for the part
that is by it. So is why a scan is where it is. That was told of the longer part for a while, and
coordinates that went out with a half that somebody had put right were said to have made way for
others that had more of them. Two logs of one walk have a name each, and [that is told by what they
heard](#a-walk-is-one-however-many-recorded-it).

A map that holds a walk twice, made with `cat`, is taken for what it would be with each scan once.
With `--replace` the copy that the notebook is of went out and the other stayed, with the scans that
both had. The map from before that has them in both, and put together with it the copy that had gone
out was the better of the two and came back for those. And with the notebook of one of the two
copies it did nothing. The map had each scan where that notebook has it, which was taken to be all
that was asked, and the other copy stayed.

**And one time down a block is one, by however many notebooks.** It went by the number that the
block has in its notebook, and two notebooks of one walk do not count alike: one begins two corners
later, or has a corner that the other went straight on at. So a block with some of its scans by each
was gone down twice to `--map-blame`, and with a single outing in the map `--check-map` held out
half of that time down it and located that half by the other. And two blocks could have one number.
A scan is set against what was heard around one point of a pass ([one walk, one
look](#one-walk-one-look)). Where the two notebooks met that was of both blocks, and five seconds
past the corner the answer was still on the block before it. In maps made at random of one walk by
two notebooks or three, where it is known which time down which block each scan was of, 849 of the
969 times down a block with scans by more than one notebook went by two numbers, and 110 numbers
were of two blocks.

A number says nothing outside of its notebook, so the passes of such a walk are numbered when the
map is read, in the order they were made. What two notebooks have is one pass where it is on one
block, going the same way, with somebody there by the one when there is by the other. Each scan is
by one of the two, so when somebody was there is worked out from the first and the last that each of
them has, at the pace between those. The way is what tells the most. People turn round at a corner,
and the end of the way there and the beginning of the way back are on one block, five seconds apart:
without it 177 names were of two times down a block.

A single scan does not say which way it was, and a card that scans every half a minute or less often
can leave a notebook with one on a block. Nor do two that are less than five metres apart, since a
GPS has whoever waits at a corner going to and fro. For a while such a scan went with what was next
to it on that block with no other scan of the walk in between, however long that had been. And a map
of one street, as `--map-split --on` leaves it, has nothing in between. So where a walk went round a
block and down that street again, and of the second time there was one scan, that scan was of the
first, five minutes before, and there was nothing to check the map with.

Which way a scan was is now what the rest of its notebook says. A notebook is its corners one after
another, so the one that two blocks in a row have in common is where the walk went from the one to
the other, and where it is known which way a block was gone down so it is of the ones beside it.
Where nothing says it, the scan is of a time down the block that was going on by then. If none was,
there are two things that it can be, and each says how long there would be between the two scans.
One time down the block is as long as it takes to get from the one to the other, give or take half a
minute, since two people do not note a corner at the same second, and half of what it takes, since
nobody goes down every block at one pace. There and back is as long as it takes to go on to the
corner and come back. The scan is of that time down the block where the first of these fits, and the
second does not fit better by more than a quarter of what the block takes. Otherwise it is of
another. In those maps, and in what is left of each with one street, with one block or with a
quarter of the scans, these are the names that were of two times down a block and the times that had
two names:

| What the map has | Names of two times, before | now | Times with two names, before | now |
|---|---|---|---|---|
| the whole walk | 39 | 2 | 3 | 8 |
| one street of it | 27 | 1 | 1 | 5 |
| one block of it | 13 | 0 | 0 | 3 |
| a quarter of its scans | 98 | 5 | 5 | 4 |

How long it takes to go down a block is by the metre. For a while it was by the block, whatever that
measured: the median of those of the walk, or eighty seconds where nothing of it said. Every block
of the three outings of Dolores is from 91 m to 118 m long, and the ones of the maps made at random
were of 100 m and 90 m, so nothing showed it. But somebody who walks down one of 200 m at 1.25 m/s
is there for 160 seconds. With a scan every five metres, and one of them by each of two notebooks,
303 of the 780 pairs that those can be were two times down it, and of one of 400 m it was 2,417 of
3,160. None is now.

How long a block is, some notebook of the map says, of that walk or of any other, and each of them
[says it once](#a-corner-is-where-it-is-whatever-it-is-called). By the median of the scans on it,
which it was, how many times a walk went down a block was up to somebody else's card: two scans
alone were of two times where one walk had it of 100 m with 25 scans and another of 120 m with 24,
and of one time where those were 26. Where none has coordinates it is taken for 100 m, and with
nothing else in the map 258 of those 780 are still two times. And how long the walk takes to go a
metre is in every two scans of it on one block, and in the last of a block and the first of the
next, which by bicycle and with a slow card is all that there is.

In 18,000 more maps made at random, of towns whose blocks are from 40 m to 400 m long, on foot and
by bicycle, with a scan from every second to every minute and a half, and with half of the corners
noted to the second and the others up to 25 seconds late, 1,941 names and times were wrong before,
whole and cut in those three ways. By how long a block takes it was 614, and now it is 480.

The names of two times that are left are nearly all of a single scan, and of the way there or the
way back that it is not of. The times with two names are mostly where one of the notebooks does not
have the corner at an end of the block, or has it twenty seconds or more from where the other does.
And the names are the same ones in whatever order the map has its lines.

The ones with the least time between their scans go together first. For a while it was the ones that
had the most time on the block in common. But whoever waits some steps into a block hardly moves,
and at that pace is at the end of it an hour later, so what the wait had the most in common with was
the next time that they went down it.

What was heard around a point is what the card heard there, whichever notebook has each scan. A look
by one notebook at a time was tried, and no version of Enodia has had it: what is around the place
where the two meet is two looks of fewer scans each then. With two notebooks of the third outing of
Dolores that say the same and have three scans each in turns, only 17 of 279 scans of the second
outing had the answer that they have with one notebook. With the scans of both in one look, as it
was before the passes were numbered like this and as it is now, all 279 do.

**What nobody knows is said to be so.** What Enodia 0.16.0 or earlier put in a map says nothing of
how it was placed. It goes in as it was, with a source that says that nothing is known of it, and
`--map-upgrade` is what finds out the rest, with the logs at hand. For a while it went in without
one, since there was nothing to say there. Then which placing of the walk a scan was by could only
be told by where all the scans beside it are, and with some lines taken out of one map by hand and
some others out of another, what the two made was a third placing, and a different file once either
of them was put in it again. Nor can such a source say that a scan has no place, where the walk gave
itself no name: with none of its own scans left it could not say of which walk that was.

**Two maps can have nothing to say to each other.** A walk that was exported has the names of its
key for the access points, and one exported under another key has others for the very same ones.
With the first two outings of Dolores in a map, the scans of the third were 14.1 m off at the
median. With the second of them under another key they were 21.7 m off, and by the first one alone
17.5: half of such a map finds nobody, and the answers of the other half were further off for it. So
an export says which key it was, by a name made with that key, and walks that can have no name in
common are not put in one map, by `--map-merge` or by `--map-add`. That is asked of what the names
look like as well, since a walk as it was recorded says nothing of any key.

**Who a walk is from** is what somebody says with `--from`, and never what a file or an account on
the machine is called. A map is handed on, and with it whatever is written in it, so a person's name
is there because somebody put it there.

It was tried on maps made at random out of a few walks, with several scans in one second, some of
which heard a part of what another did, a notebook for each half, corners put right, copies kept
from any moment, two put together with `cat`, one cut between any two of its lines or with them in
another order, lines taken out by hand and lines of other programs. Three at a time they were put
together in every order, in one go and one by one, and each result with itself and with the three
again. In the end 12,596 cases gave one file each whatever the order, with each scan in it once and
none lost. Of 17,599 walks put right along the way none was undone by the map from before it, and
after each of 9,438 times that `--replace` was asked for the walks were where the map that was put
in had them. In 8,890 of those cases many of the maps were as Enodia 0.16.0 or earlier made them.
With few of those, as at first, 40,000 cases had not shown that what comes from one needs a source
too.

Before that it had found what nobody had thought of: the copy that came back in a map that has a
walk twice, which took some thousands of cases to turn up, that a walk which gave itself no name was
another one once its first corner was put right, that a map made with `cat` could say of one source
that it had been put right and that it had not, and was taken at the last of its words, and that the
notebook of one of the two copies of a walk left both of them there.

And in 26,356 cases it did not find that one of two scans of a second could be lost, though many of
its walks had two in one. It told a scan from another by when it was, as the code did, and so it
could see no more than the code. Cutting the map of the second outing by hand between its cycles 379
and 380 was enough. Now each scan of those walks heard an access point of its own and the check goes
by that, and with the code from before it finds one lost within a few hundred cases. What is right
has to be known by some other way than by the one that is being checked.

Nor could it have said that coordinates were being lost, since no map made at random had any. Of
what a line of a map can say and none of those does, such a check says nothing. Now some of the
notebooks have them, some have none and one lacks those of a corner. Of 2,000 more sets of three
maps each gave one file, with no scan left without them for a notebook that had fewer, and with that
reason taken out of the list 9 of the first 152 do not.

## A map comes apart by its lines

A walk could be put in a map and not be taken out of it. Whoever wanted one out made the map again
without it, with the log and the notebook of every other walk at hand, and a map is kept for longer
than those are.

**Nothing is thrown away.** It would have been shorter to take a walk out and leave it at that. But
most of what somebody wants out of a map they want somewhere else, and whoever is wrong about the
rest would have no way back. So what goes out goes into another map, which is made for it and is
never a file that was there, and `--map-merge` is the way back.

**Each line says by itself which walk it is of.** So to take a map apart is to say of each of its
lines which of the two parts it goes to, and none is worked out again. A map without the walk that
was added to it last is the very file from before, and two that were put together come apart as they
were. It can be so because a map keeps nothing of its walks taken together: how rare a network is,
which corners are one and which two logs are of one walk are worked out each time that it is read.

**What is said of a walk is said in both parts of it.** With a street asked for, each walk goes in
part. Where it came from is then said beside the scans that go and beside the ones that stay. So is
which of its scans have no place, where it was put right. With that in one part alone, a map from
before the walk was put right, put into the other, had it go down again a block that nobody had gone
down.

**A walk that says nothing of where it came from gets a line that says so.** All that Enodia 0.16.0
or earlier put in a map is like that, and what tells one placing of such a walk from another is
where all of its scans are. Some of them alone are one more placing. With the walk cut in two, each
part was another one to whoever put them together, and a copy of the whole was a third. So before it
is cut those scans get the source that they have as soon as their map is put together with any
other, which says that nothing is known. They are the only lines of a map that are written again.

For a while the whole map was, in the order that `--map-merge` writes one and with each scan in it
once. Where somebody had put two maps together with `cat` and a walk was in there twice, once by
each of two notebooks, one of the two places of each of its scans was then in neither part, and
nothing was said of it.

**Stopped halfway, nothing is lost.** The new map is on the disk before the other is touched. In
between the walk is in both, and `--map-merge` makes one of the two. The other way round it would
have been in neither.

**It hides nothing.** The first thing that comes to mind is to take out the block one lives on,
before the map goes to somebody. That takes out what was heard down it, and not what was heard of it
from around the corner. Of the access points that three walks heard on a block of Dolores, 94 in a
hundred were heard on another one too, at the median of its 41 blocks, and 72 in a hundred on the
one with the fewest. What hides a walk, and how much of it, is what [an export](export.md) is about.

It was tried on maps made at random, as putting them together was. In 2,725 cases the two parts, put
together in either order, were the file that `--map-merge` makes of the map that there was, and each
of its scans was in one of them, in the words and in the order that it had been. In 3,664 more, most
of the maps were as Enodia 0.16.0 or earlier made them, and many had another one after them as `cat`
leaves it. At first it was only asked where each scan was when no line seemed to have been written
again, and what was in neither part turned up in 2 of 2,777 cases, by chance. Now it is asked every
time, and with the code from before 46 of 120 sets of maps go wrong.

The last that it found was in 2 of 2,153 cases, of a map with a walk in it twice where the second
time began in the very second at which the first ended. No line of it goes back in time, so it was
read as a walk that is there once, with one scan in two places. Now one that heard the very same as
another of its second and is somewhere else begins the walk again. In the outings of Dolores two
scans of a second heard the same three times, and each time a map has the two in one place.

## A corner is where it is, whatever it is called

A stretch was known by the names of its two ends, and a name is what somebody called a place. "Rubio
y Argentina" one week and "Argentina y Rubio" the next were two corners, with two blocks on each
side of them where there is one, and what had been heard down either was no help down the other. It
was told and never put right, since by the name alone nothing says that "Treinta y Tres" is a
street. The other way round, the corner of 18 de Julio and Artigas was the same one in every town
that has those two streets, and most of them do. Somebody can be careful and call each corner as
they did the last time. Two people who put their maps together had never agreed on one.

What tells one corner from another is where it is, and a notebook with coordinates says so. Two that
are within 25 m of each other are one corner, whatever each is called, and two of one name that are
further apart than 200 m are two.

**A notebook that has two corners knew them for two.** Where a street goes on some metres further
along the one that it crosses there are two corners, twenty metres apart, and whoever wrote down
both meant both. So two of one notebook are never taken for one, unless they are within 5 m, which
is one spot, called one way going and another coming back. Those of two notebooks go together from
the nearest pair on, so that each of the two goes with its own.

**A block of three is three to whoever noted every corner.** Somebody who writes down one corner in
three has one long block where another has three, and set against each other as they are neither
says anything of the other. So the long one is cut where the map has a corner on the way, and each
of its scans stays where it was on the ground. On the way means less than 15 m from the straight
line, and that somebody went from that corner, or to it, along that line. Near it alone is not
enough: the corner can be of another street, and a train that was noted at its two stations goes
past some in every town between them.

**A map has where each scan was, and not where each corner is.** A scan is at some share of the way
from one corner to the other, so any two of them say where the two are, and the ones nearest to an
end say it best where the street bends. The 206 ends of blocks that there are in the three maps of
Dolores come out within half a metre of where the notebooks have them.

A block with one scan says it of neither end. What it does say is that neither is further from there
than the block is long, and that is enough to tell which of two corners of one name it means. It
went by its names alone at first, which put it in whichever town more notebooks had been to: of
1,440 maps made up at random, of walks in three towns that call their streets the same, some of them
with one scan a block, 542 had a corner of one town for that of another. There is none now in 2,880.
Two corners that are called otherwise are not found to be one by such a block, since that takes
knowing where they are.

**A notebook has its say once, however many scans it placed.** How long a block is and where it goes
follow from where its two corners are, and every scan that a notebook placed there has both from it.
Where two notebooks do not have the corners in the same places, to work either out over the scans is
to take the word of the one whose card scans the most, and that is how it was done. The second
outing of Dolores has five scans for each one of the first. So a block is now as long as the median
of what its notebooks say. And the line that answers are put on goes through the middle of where
they have it: each has one of its own, by its scans, and says where that begins and where it ends.
One with a single scan there says where that was, and nothing of the other end. The street that is
drawn on a terminal, and that a run is set against beside a GPS, is in the middle of them as well,
for the answers to be on it.

The three notebooks of Dolores have each corner at the same place, so nothing showed it. With those
of the second outing moved, as below, and the answers to the third set against its GPS, they were
off by 16 m on average where each corner was up to 15 m from its place, and they are off by 14 m.
With up to 20 m it was 16 m and it is 15 m. In both, nine in ten are within 26 m, where it was 28 m.

**It has one name, which is for people to read.** The report of a check, the log of a run and the
street that somebody asks `--map-blame` about all go by it. It is what the oldest notebook that has
the corner calls it, so a map goes on calling its corners what it did when a walk is added to it. By
how many call it so, which was the first rule, one more walk could have a whole map told in other
words than the day before. But a corner is two streets, and a block is down the one that its two
ends share: with one end from a notebook that has "Rubio y 1" and the other from one that has
"Avenida Rubio y 2" it is down none, though it is down one to either of the two. So a corner goes by
another of the names it has where that leaves more of its blocks on a street. What somebody whose
walk was given (`--from`) calls it counts where nobody else has been. And where two corners have one
name the oldest keeps it, and any other has where it is after it, `Rubio y Alfa @ -33.50, -58.20`,
as it would be written in a notebook, and by the first to have been there, so that it is called the
same after the next walk. The voice leaves that out.

**None of it is in the map.** The file has each walk in the words of its own notebook, and which
corners are one is worked out from all of them each time that it is read, in a tenth of a second for
the three outings of Dolores. To write it down would have been to choose for good. Which corner is
which depends on what else is in the map, so with it in the lines of the file two people who put the
same walks together in another order would have ended with two maps ([two maps are
one](#two-maps-are-one-whoever-puts-them-together)), and what a notebook had said would be gone the
day an Enodia knew better. `--map-blame` says it wherever the two differ, for whoever goes from
there to the lines of that notebook.

It was tried with the second outing of Dolores by a notebook that somebody else could have written,
with the names the other way round and every corner moved by some metres at random
(`dolores-gps-names.txt`). Each of its 20 corners was found to be the one that the map had, by up to
20 m off, which was as far as they were moved, and none was taken for another. By their names the 31
blocks of the two outings are 62. Located on those the third outing was on the right block in 90 of
a hundred of its answers, where it is 92 with one notebook for both, and with the corners put
together it is 92 again. With them 10 m off it is 92 against 88, and 20 m off 88 against 84. With
one corner in two left out as well, the answers are 13 m off on average instead of 18. That notebook
was made out of the real one. There has been no map of anybody else to try it on, and what two
people write down may differ in ways that nobody has thought of here.

**Where there are no coordinates there is the name**, as there always was, and that the corners of a
notebook are near one another. Where the map has two towns with a corner of that name, it is taken
to be the one with the most of the others of its notebook within five kilometres: of the ones that
have coordinates, as for one that `--geocode` did not find among others that it did, or in a
notebook that has none, of the ones that only one of the two towns has. Where both have all of them
it is the one that more of the walks of the map went to. By each name on its own, one walk of
somebody who sent no coordinates could be in two towns. Where nobody has a corner called so but in
another town it goes by that one, and the name is all that it has from it. The corners that there
are on the straight line to there are not on the way. A block that goes north was cut at a corner to
the north-west of it, since the town with its other end was 240 km off in that direction, and what
had been heard on it was on another street. `--geotag` and `--geocode` are what gives a notebook its
own.

**A walk with no coordinates is where the others have its corners.** Each of its scans is at some
share of the way from one corner to another, and where other notebooks say where those two are, that
is a point on the ground. Nobody was told it. An answer that rested on such a walk was on a block
that the map knew both ends of, and there was nowhere to draw it. Now each of its scans is on the
straight line from the one corner to the other. In a map of the first two outings of Dolores with no
coordinates for the second, 212 of the 1,430 answers to the third had no place. They all have one
now, and are as far from its GPS as with the coordinates of both, 13.9 m on average.

But it is by its name that a corner of that notebook is the one that the others have, and there is
an 18 de Julio y Artigas in most towns. A walk of another town would be drawn in this one, and a
place that is wrong on a map is worse than none. So the walk has to have been at both corners of the
block, by what it heard: of what was heard there on the blocks that end at each, by it and by those
who say where they were, the two must have three networks in common at least, and a tenth of what
the one that heard less did. Two outings of Dolores have half of that in common at a corner that
they came to down two different blocks, and two corners 400 m apart hardly ever a twentieth. It is
three because of the phone that somebody carries, which is there in any town with a network for each
of its bands. With any one of the three outings without its coordinates and one of the other two
with them, all of the 186 blocks that both ends were known of were found, and with a single scan on
each as well. With its corners called as others that are more than 400 m away, and a phone along,
one block in 2,278 was. Where a card gives no address a network goes by its name, and there are
names that are everywhere, so less is known: one corner in ten that far away passes by those, and it
takes two.

A notebook that has coordinates for some of its corners, as where `--geocode` did not find the rest,
was at those because it says so. And what it does not catch is a corner that was written down for
the next one, since what is heard at one and at the other is much the same.

What is worked out so is not a thing that the notebook said. It is not in the file, and it counts
for nothing wherever the map asks its notebooks something: where a corner is, how long a block is,
or how a street goes, which is not straight because nobody said that it bends. And since it is
worked out each time that a map is read, a walk from last year has its place the day that somebody
with coordinates goes past.

**What is left of a map without a walk is worked out again.** `--check-map` asks a map about each of
its outings with that one held out. A run is gone through again without its own walk, and with
`--as-recorded` without the ones that came after it, and `--map-blame` asks what an answer would be
without each outing. All of them took the rest as the whole map had it, and all that is told here
was in that: what a corner is called, where a long block is cut, which town a name is of, and where
the walks with no coordinates were. So whatever was out was still there. Of two walks down one
street, the one with no coordinates, every answer to the other was where that very one says that the
street is. With all of its corners 100 m further north in its notebook the answers were 100 m
further north, and the check gave them the half a metre of error that it had given them before. In a
map of the first and the third outings of Dolores, with no coordinates for the third, 472 answers to
the first were on its block or on the next one, and 444 of those had their place by what the first
itself says.

Now the rest is the map that there would be had that walk never been in it, which is what the file
says without its lines, and none of those 444 has a place. Of an answer with none there is how far
along its block it is, which comes to metres where the block has a length: 271 of the 472 are
measured so, and all of them are where both notebooks have their coordinates. To work it out again
takes some hundredths of a second in the biggest of the maps of Dolores.

**Its answers are told in the words of the whole map.** With no more than that the check was wrong
the other way. A corner may go by what the walk that is out calls it, and a long block be cut where
that one has a corner. Without it the rest has them otherwise, and an answer on the very block was
on another street. So each is put in the words of the notebook of a walk that it rests on, and from
those in the ones of the map. It is where it was on the ground, which is for the rest to say. In 288
maps made up at random, with each of their walks out in turn, what was left had 22,311 of its
178,148 scans otherwise than the whole does. Put so, all of them are on the block that the whole has
them on, but for 2 that are at a corner and went to the next one.

## A walk is one, however many recorded it

Two laptops that went along are two logs, each with the name that it drew for itself, and by those
they are two walks. They agree as no two days do, and all that counts walks took them for that. A
street that somebody had been down once was one that two outings knew, and an answer was backed by
both. The worst of it was `--check-map`, which takes a walk out of the map to ask the rest about it,
and left its double in. With the third outing of Dolores shared out scan by scan between two
laptops, and the second outing in the map, it gave a place to 99 scans in a hundred, 87 of a hundred
of those on their block and 9 m off on average. Of the same scans in one log it gives a place to 81,
68 of a hundred of those on their block and 16 m off (`dolores-gps-together.txt`). That is what the
map knows from another day, and the rest was the walk recognising itself.

Nothing in the two logs says that they are of one walk, and their notebooks may be two as well. What
says it is what they heard. Taken at one moment and a metre apart, two scans have most of it in
common, and with a block between them next to nothing. So two recordings that were going on at once
are gone through by the clock, each scan of the one with the fewest against the nearest in time of
the other, if there is one within ten seconds. They are of one walk where they were side by side for
most of the time that both were recording, and that was at least half of one of the two, since a
laptop is turned on late or runs out of battery.

**Side by side is by the one that heard less.** No two cards hear the same, and one can have a third
of what the other does, or one band. How alike two scans are, as a place is found by, counts that
against them. So what is asked is how much of what the poorer of the two heard the other has too,
leaving out what it could not have heard ([a channel nobody
swept](#a-channel-nobody-swept-is-not-an-absence)), and half of it is enough. One laptop is found
beside the other in 97 scans of a hundred with the same card or with one that hears 10 dB less, and
in 94 with one of 2.4 GHz alone. With the second going down the same streets ten seconds after the
first it is about half of them, some thirty metres at the pace of that outing, at twenty seconds 13
to 24 of a hundred, and at a minute two or none.

**It is one outing, and one time down each of its blocks.** The two recordings stay in the map,
since each card heard something the other did not. But a walk speaks once ([one walk, one
look](#one-walk-one-look)), with the better of what the two of them have to say, and with either of
them whole: the scans of one card between those of the other are not what anybody heard there. The
check holds out both, each as the run that it was. And `--at`, and a log gone through with `--gps`,
leave out of the map what was recorded beside that log, as they do the log itself, and also where
the log is not in the map and the other is.

**Two people who meet are two walks.** Somebody comes to a corner, goes down a block with whoever is
mapping it and leaves by the next street. That block was gone down once, whoever says so, and counts
once. When either of the two walks is held out, that block of the other goes with it, and the rest
of the other stays.

**The clocks have to agree.** Two that are more than some seconds apart set each scan against one
from somewhere else, and the two logs are two walks, as they were before. A laptop that sets its
clock by the network is well within that. `--compare` finds how far apart two clocks are from what
both heard ([two sets of equipment](#two-sets-of-equipment-on-one-walk)), for two logs that somebody
says are of one walk. A map has nobody to say so, and to look for it between any two of its walks
would be to find it now and then where it is not. And whoever goes a few steps behind somebody else,
all the way, is on the same walk as far as this can tell.

Like the corners, this is worked out when the map is read, and the file has each log as the walk
that it says it is. Which of its walks are one is another thing that a later Enodia may know better.

## A map has the notebook that it was made by

Somebody has a map from a friend with a walk in it that theirs has too, and `--map-merge` says that
140 of its 2,507 scans are in two places, 29 m apart. What it does not say is which corner that is
about, and who has it right.

`diff` is no help with it. Each line of a map names what it was placed by, so with one time of a
notebook put right all of the 2,507 are other lines. The two notebooks would say it, and a map does
not have them: it has what each is called, and its SHA-256. It would have been easy to put the
notebook in from now on, and no map that there is would have been any better for it. Then it turned
out to be there already.

**What the clock shared out can be worked back.** [By the clock](#the-clock-shares-out-a-block) a
scan is as far down its block as the share that had gone by of the time from one corner to the
other. So one that says when it was, and how far down, ties the time of one of those corners to that
of the other, and a second one settles both. The two that are asked are the first and the last on
the block. They are the furthest apart, which matters since a map has four decimals of that share,
and by the networks (`--pace movement`) they are the only two that are where the clock has them.
Where a corner is comes from where they are. Out of maps of the three outings of Dolores, placed by
the one or by the other, along the streets or straight from corner to corner, come the 129 corners
of their notebooks, each at the very second that it was noted and within 0.4 m of where it was.

How far off each of those may be comes from what a map leaves out, and it is worked out with them.
Two scans a step apart have the far end of their block at as many times that as there are such steps
to it. A corner that was noted ten seconds before the one it comes after is taken for one of the day
after, and then all the rest of a walk is in the first half a metre of a block. The next corner came
out of there 7 m from where it is, and with one notebook in two maps that was a corner in two
places. As the maps of Dolores are, none of the 129 may be off by more than 0.71 m, and half of them
by no more than 0.09 m.

**Two blocks have each corner, and they have to agree.** It is where one of them ends and where the
next begins. Where those are two moments, or two names, the walk was not placed between corners by
any clock, and then nothing is read out of it. A walk placed by a GPS is one of those, and so is
what another program put in a map with its blocks numbered in a way of its own, which for a while
was read as a notebook that nobody had written.

**The order says which corner is which.** Whoever goes up a street and back down it passes each of
its corners twice, and by its name and its place the first time is as good as the second. So the
corners of two notebooks are set side by side in the order that both have them, as many as can be,
those with one name before those that are only in one place, and of the ways there are to do that,
the one with the times the nearest. One that is left over is a corner that only that notebook has,
if the other has the walk on a block at that moment. Before its first corner and past its last a
notebook says nothing of what was passed, and what it lacks there is told by the scans that the
other has and it does not.

**Which of two times is right is asked of both.** With the notebook comes all that [a corner noted
late](#a-corner-noted-late-is-told-by-its-two-blocks) is told by. So each of the two is asked what
`--check-corners` asks of one that is at hand, with all that the two maps have of other walks to say
it by. One that looks off by some seconds says with that when it was, and the other is right if it
has it there or near it. If it has not it is wrong as well, whether it looks it or not: it may be
off by less than what shows, or its map may have too little of the walk to tell. Where both look off
neither is right, as with one who pressed the button before the corner and another who did it once
past. Then each of the two says by itself when it was, and they say the same, to within 2 s in the
246 corners of that kind in 400 pairs of notebooks made at random. For a while it was thought that
each would have the other for right, and it was said of those that there was no telling. How often
it can be told, of a corner so many seconds off, was
[measured](methodology.md#was-a-corner-noted-late) on the same three outings.

**At which of two places the walk was is asked of both as well**, where the two have a corner at one
moment and in two places, or each has it as another. It goes by [what is heard
there](#a-corner-in-the-wrong-place-is-told-by-what-is-heard-there), of each of the two notebooks by
itself. If the walk was not where the one has it, and there is nothing against the other, the other
is right.

**It is told, and nothing is done about it.** What it goes by is the other walks of the two maps, so
it can be another answer once there are more of them, and [that is no way to put maps
together](#two-maps-are-one-whoever-puts-them-together). It is for whoever is about to do that. So
the last thing said of each walk is which of the two places `--map-merge` would have its scans in,
and why, and how to have it the other way. That is found by putting the two together, with nothing
written, and not by a second set of rules that has to be kept like the first. And whoever puts them
together with nothing asked beforehand is told the same afterwards.

It was tried on notebooks of walks made at random about a town of six streets by six, each changed
in up to four ways that were known, no two of them side by side: a time that was moved, a corner by
another name or some metres away, one taken for another, one left out or one more, or all of them
late alike from one on. In 893 pairs of maps what was told was what had been changed, all of it and
nothing else, and the same whichever map was set beside the other.

## A temporary file is a name somebody else can get to first

The map is added to whole or not at all, which means writing it beside itself and moving it
into place. The obvious name for that file is the map's own with something on the end, and the
obvious name is the problem: anybody who can write in that directory can leave a symlink
waiting under it, and the next outing opens the link, pours the map through it into whatever it
points at, and then leaves the map itself as that link. It takes a few lines to reproduce and
no privilege at all beyond a shared directory.

So the temporary is made by `mkstemp` in the map's own directory: an unguessable name, created
with `O_EXCL`, which refuses a path that already exists whether it is a file or a link. It
carries the mode the map already had, and it is removed again if the move never happens. After
the move, the directory itself is flushed: the contents were on disk before the rename, and
until the directory is too, a power cut can leave the name pointing at the file it used to. The
same change stops two copies of Enodia running at once from writing over each other's
half-finished map, which the fixed name also allowed.

The log is not written this way and does not need to be. It is opened for append and never
replaced, so there is no second name and no window.

## What a command writes is there whole, or the file from before is

The table of `--csv`, the map of `--geojson`, the plan of `--svg` and the streets went into the name
they were given, and opening a file to write it empties it before the first line goes in. A disk
that filled half way, a quota, a memory stick pulled out: the name was left with a file that stops
in the middle, and nothing of the one that was there. Half a table reads like the table of a shorter
walk, and streets cut short are a smaller map that looks like any other.

So each is written beside its name and moved under it, as the map is, under a temporary name made
the same way for the same reason, and it is on the disk before it is moved. Until then the name
holds what it held, the file from before or none.

A move changes more than what a file says, and where it would, the file is written in place as it
always was. Through a link, which would be left pointing at the file from before. Into a pipe or
`/dev/stdout`, which is no file to move another under. Into a file with a second name, which would
go on holding the old contents under that one, and into somebody else's file, which would become the
file of whoever wrote it. Into one with a list of who else may read it, or anything else set on it
that a new file is made without. A file written again keeps its mode and its group, and a new one
has what the umask gives it, since these are written for other programs to open, where a new map is
shut to all but its owner. And a file that may not be written is refused as it was: moving another
under its name asks nothing of the file, only of the folder, and would have written over what
somebody had shut.

A notebook that a command writes, with the coordinates of `--geocode` or of `--geotag` or out of a
GPS alone, is never written over one that is there, since that one may have been put right by hand.
So half of one was worse than half a table: it was the notebook of a shorter walk, and the run after
room was made on the disk found it there and left it alone. A move is no way to write one, since a
move takes a name whether or not it is taken. It is made under the name itself, by the call that
refuses a name already in use, and taken away again if the writing stops.

The page of `--live-map` was moved into place already, every few seconds. The log is not written
this way, for the reason it is not when the map is.

## Nothing printed is refused, and nothing typed

What a command prints can hold what its standard output cannot write. A word of the command line is
bytes, the name of a file among them, and where it is no UTF-8 it reaches Python as half of a pair,
which no UTF-8 writes. A Python before 3.15 refuses to print it, in every locale but C. A walk
logged into a file so named went well and ended in a traceback at its last line, the one that says
where the log is, and a log so named with two walks in it could not be reconciled, for the line that
says which of them is read. Python 3.15 writes such a byte as it came, and refused the rest as the
others did: half of a pair of any other kind, which a map made by another program spelled in the
name of a place (*Refused at the door*), and whatever the terminal has no letter for, so that on one
that is not UTF-8 the list of open networks ended at the first one named in Japanese.

So for as long as a command runs, its standard output spells out what it cannot write, the way
Python writes it in a string: `\udcf1` for a byte F1 that was no UTF-8, `\u30c6` for a letter the
terminal lacks. Nothing is refused, and every Python prints the same. It is what the error stream of
each does already, so the name of a file is the same in what a command prints and in what it
complains of, and it is how the name of a network is printed where it holds what is not to be
obeyed. When the command ends the stream is as it was found, since `main` may have been called by a
program that prints of its own after. And one that was set to write everything some other way is
left to: Python sets its own to no such way, so that one was chosen, a `?` for each with
`PYTHONIOENCODING=utf-8:replace`.

On 3.15 this takes something away: the byte no longer goes to the terminal as it came. It was of
little use there, where there is no letter for it either, and what is printed is for somebody to
read, who can now see which byte it was.

What is typed is the same the other way round. A Python before 3.15 refuses to read a byte that is
no UTF-8, which a terminal that is not UTF-8 sends for every letter with an accent, and one typed at
a question of `--assistant` ended it in a traceback. It is read as 3.15 reads it and as a word of
the command line is, as half of a pair, by which the name of a file typed there is still the name of
that file.

Whoever reads what is printed may have enough of it before it is over, as `head` has. The next line
is then a pipe with nobody at the other end, which Python makes an error of: `enodia --open-networks
LOG | head -1` was the line that was asked for and a traceback, and less than a pipe holds was a
complaint of Python's own as it ended. A command that only prints ends there now, without a word and
with status 1. One that had more to do says on its error stream that it was not done. The report of
`--reconcile` comes before the file of its `--csv`, and ending quietly would leave somebody looking
for a file that was never written. A command that had done everything by the time the pipe was found
closed ends as it would have. Only the pipe of the standard output is taken so, by asking the system
whether anybody has it open: a GPS or a daemon that hangs up is another matter.

## Adding to the map is a read, a change and a write

Which means two of them at once is a window. Both runs read the map as it was, both wrote their
own outing onto that, and whichever finished second left the first one's walk nowhere: no
error, no warning, a map quietly missing an outing somebody actually walked. It takes two
writers arriving at the same instant to see it, which is to say it takes a bad afternoon rather
than a malicious one.

So the three steps happen with the map held, here and in `--map-upgrade`. The lock is a file
beside it rather than the map itself, because the map is replaced and not written in place, and a
lock on the old file protects nothing once the name points at a new one. Holding it across all
three closes the other half of the same window too, where both runs find the outing absent and
both add it, and a doubled outing pulls every answer towards itself.

The log has no equivalent problem. It is appended to and never replaced, and two walks writing
into one file is a thing the `outing` token already sorts out afterwards.

## The kernel saying it lost your input

`SYN_DROPPED` is the input layer telling a client that its queue overran and events were thrown
away. The kernel's own rule for what to do about it is to ignore everything up to the next
`SYN_REPORT` and re-read the device's state, because the stream in between is the tail of a
packet whose head is gone.

For a music player that is a formality. Here the events are street corners, so it matters twice
over. A press after the drop must not be counted, because it would put a crossing where there
was none, and an invented crossing is worse than a lost one: the person who pressed the button
notices the second and never the first. And the drop itself has to be said out loud and written
into the log as a `button_lost` record, because the mark numbers carry on afterwards as though
nothing had gone missing, so the paper and the log agree with each other and both are short a
corner. Nothing here re-reads the device state: it would say which keys are down now, and
nothing whatever about the press that went missing while the queue was full.

The boundary the kernel names is the next `SYN_REPORT`, and it does not care where a read
happens to end. A drop can arrive in one read and its `SYN_REPORT` in the next, so which devices
are still inside a broken packet is remembered between reads rather than worked out fresh each
time, and forgotten when the device goes away and its file descriptor number is free for the
kernel to hand to something else.

## Awake for as long as the walk

Closing the lid suspends most laptops, and this one works with its lid closed. That used to be the
machine's to settle and not Enodia's. The preflight read what logind had been told to do about the
lid, and gave the commands to tell it otherwise. They take root, they hold for every bag or only
until the next restart, and they were one more thing to put right at the door.

systemd has a way for a program to ask for it, an inhibitor lock, and Enodia holds one during a walk
and during `--locate --watch`. It holds it through `systemd-inhibit`, which has the lock for as long
as a program that it runs is running. That program is `cat`, reading from a pipe whose other end is
Enodia's. The kernel closes the pipe of a process that ends, however it ends, so `cat` has nothing
left to read, and the lock goes with it. A lock that outlived a crash would be a laptop awake in its
bag until the battery was empty, which is worse than the suspend it was there to stop. And
`systemd-inhibit` runs nothing until it has the lock, so a line sent through `cat` that comes back
is a lock that is held, and not one that was only asked for.

There are two parts to it. `handle-lid-switch` is what logind itself does about the lid. `sleep` is
for everybody else: a desktop environment that sees to the lid by itself, or that suspends a laptop
nobody has touched for a while, asks logind for the suspend, and is refused. Before systemd 257 a
lock did not count against the user who held it, who is the desktop's own, so the preflight asks
logind what it would answer that user, and says to look at the desktop's settings when it is a yes.

The preflight takes the lock and lets go of it, by the rule that it tries what the walk will try.
When it only read the configuration it said `FAIL` about a lid that was fine, to somebody who had
started Enodia under `systemd-inhibit` by hand. The configuration is still read, and is what counts,
where systemd says no. It does over SSH: the lock is for whoever is at the laptop. The walk prints
that same line as it starts, and says it aloud where closing the lid may put the laptop to sleep.

What the lock does not stop is UPower putting the laptop to sleep when the battery is about to run
out, which it asks for over any lock (read in its 1.91.5). That is as it should be: by then there is
no more walk to save, and what there was of it is in the log.

## What the preflight puts right, if you say so

The preflight gave the commands for what it found wrong, and they were there to be copied. Before
one outing there were twenty-three minutes between the first preflight and the one that said to go,
over two things, the lid and the headset. `--fix` shows each thing with its commands, asks, and runs
them. There is one list of commands, the one on the screen, so what runs cannot be anything else.

It asks about each one, and no flag says yes to them all, since they are for root on a machine that
is not Enodia's. What it offers is what a restart undoes: the headset's rule, the lid and iwd's
developer mode are files in `/run`. A package, a group or a file in `/etc` would still be there next
year, so those are shown and left to be typed. Two things do last, a clock that is kept right and a
radio that is switched on, and both are switches a desktop has in its settings as well.

The headset was first a `setfacl` on its device. But a headset that is connected again is a new
device, and that is what happened on the way out to that walk. So it is a rule for udev, which runs
`setfacl` each time. There were three other ways. The `input` group is every device there is, the
keyboard included. `OWNER=` is shorter, but for a user who is not one of the system's systemd 258
takes no notice of it, and 260 does and says it will stop. `uaccess` is for whoever is at the
laptop's screen, and does nothing for somebody who starts the walk over SSH.

The keyboard is never offered, nor are the laptop's other keys, and the rule leaves out whatever
udev takes for a keyboard, whatever it is called. A walk has no use for it, and being let read it
lets any program of yours read all that is typed.

Nor does it count as a button. A walk listens to it as well, since its play key does no harm in a
closed bag, and that was taken for enough. So to somebody in the `input` group with the headset at
home, the preflight said `OK` and the walk said "Button ready". Each had decided it by itself, and
now the walk prints the preflight's line as it starts, as it does with the lid. No device says that
it is a headset, and what can be told is what is not one: a device with letters, one wired inside
the laptop, and one on the same USB plug as a device with letters, since a USB keyboard tends to
have its media keys apart. The rest passes for one, with its name on the line. And a device named
with `--button` is the one that was asked for.

The rule goes by the headset's name, and a headset calls itself what it likes. The name goes through
a shell and into a file that root follows, so of it go only the letters, the digits and a few signs.
Anything else becomes a `*`, which for udev is any text. In a virtual machine, a device called
`x", RUN+="/bin/touch /run/entro` had its button read, and `/run/entro` was not there. The file has
the name too, because one in `/etc/udev/rules.d` hides the one in `/run` that is called the same.
With one name for all, a headset with its rule in `/etc` would have left the next one with none.

iwd comes last, since starting it again drops the connection, and the clock is set from it. Over SSH
it is not offered: that connection may be the way in, and in developer mode iwd does not join it
again.

Then every check is made again, since a command that ended well is not yet a laptop that is ready. A
card is some seconds coming back, and a clock some seconds being set. So it goes on looking, for up
to twenty seconds, until nothing asks for what was just done and nothing is worse than it was.

## What a closed screen cannot tell you

Some things go wrong in a backpack that nothing on a closed screen can tell you about, so
Enodia says them out loud. Each of these was a silent failure first.

If the laptop suspends anyway, it notices on waking: `CLOCK_BOOTTIME` keeps counting through a
suspend and `CLOCK_MONOTONIC` does not, so the two drifting apart between one cycle and the next
is exactly the time asleep. It says how long ("The laptop slept for 12 minutes") and writes a
`suspended` record, so the hole in the log is explained rather than read later as a stretch with
nothing on it.

A scan the Wi-Fi daemon refuses (not being in the `network` group is enough) is announced once,
reminded once a minute while it lasts, and closed with "Scanning again" when it recovers, with a
`scan_failed` record for every cycle it cost. Before this, that failure sounded exactly like a
healthy walk: "Scanning", the time, "Scanning", the time, over a log filling with nothing.

A cycle with no card to scan with is the same hole, and it was said and never written. Without `-i`
a walk scans with whichever Wi-Fi interfaces the machine has at each cycle, and one in which it had
none said "Interface not found" while the log had nothing for it. Each such cycle is a `scan_failed`
now. It names no card, there being none to name, which is what `--locate --watch` writes of the same
thing and in the same words, and how whatever goes through a log knows a cycle in which no card
could scan. Asking the kernel which cards there are can fail as well, and whatever that raised went
up through the loop and ended the walk: it is such a cycle too, with what was raised for its reason.

A card that goes away half way is another matter, since the walk knows which one it was. Without
`-i` it was only left out of the cycles after. Pulled out of a walk made with two, nothing was said
of it and nothing written while the other went on scanning, and in the log its scans stopped as if
they had been asked to. Where it was the only one, the walk said "Interface not found" at every
cycle, and nothing when it was back. So a walk goes on asking for every card it has scanned with, as
it does for one named with `-i`, and the card fails as that one does: "Scan failed on wlan1" once
and the reminders, a `scan_failed` under its name for every cycle, what it was joined to written as
over, and "Scanning again on wlan1" when it is back. The card that is left sweeps its channels
meanwhile, as it did when the other was only left out. A card that never gave the walk a scan is not
kept, since the walk has nothing of it to miss. And one taken out on purpose is asked for all the
same, to the end of that run: what a run has scanned with is not carried over, and a walk started
again with `--resume` is made with the cards there are then, which its first scan says.

## What a real outing falsified

A radio switched off by rfkill (an airplane-mode key knocked inside the backpack,
`rfkill block wifi` left on from the desk) hears nothing, which looks exactly like a street with
no Wi-Fi on it. Enodia reads the kernel's switches before every scan and treats a blocked radio
as a failed scan: "Radio blocked on wlan0", the reminders, a `scan_failed` record with the
reason, and no scan record at all, so afterwards a hole is a hole and an empty scan is an empty
street. What it does not read is the interface's operational state, and an outing before the one
in Dolores is why: a walk is spent associated to no network, which the kernel reports as `DOWN`
while forty networks are in view, and an earlier Enodia that took `DOWN` for a dead radio
announced it all the way and threw every scan out as evidence of pace.

That was the first claim in Enodia a real walk settled either way, and it settled it against the
code. It is no longer the only one: every measured result in the README now comes from later
ones, the three Dolores outings in [`samples/`](../samples/README.md). The corners held out and
placed again, the routers of the blocks walked twice and the passes located from the rest of the
map can be run again from what they publish; the scans matched in the street come from walking the
streets of the first with Enodia the next day. How any of it holds on another day is what the
second and the third were for, each located from the others. Where the sections above set
"the sample" beside the Dolores outing, they mean the bundled Rivera example, whose
OpenStreetMap corners and geometry are real and whose radios and outings are synthetic, built to
have a known answer, and the script beside them says exactly how. That is why `--check-pace`,
`--check-passes` and `--check-map` exist: they let each real outing settle a little more the
same way.
