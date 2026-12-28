# The file you write, and the one Enodia writes

A walk produces a log, written by Enodia. You produce a notebook, written by hand. Everything afterwards is the two of them joined. This is what each one is, exactly.

The fingerprint map is a third format, and it is described in [the methodology notes](methodology.md#what-the-map-file-is), beside what it is for. Each walk in it names these two.

## The notebook

Positioning is a paper notebook, no GPS. Each time you pass a street crossing you note the time Enodia just said and the crossing. Afterwards, offline, you transcribe it one crossing per line:

```
17:45:00 Rivera y Avenida Doctor Francisco Soca
17:47 Rivera y Brito del Pino                     # seconds are optional
17:49:00 Rivera y Simón Bolívar @ -34.903101, -56.159047  # coordinates, if you look them up later
Kiosco                                            # no time: takes the next button mark
#7 Rivera y Obligado                              # button mark 7, when one was skipped
date 2026-09-06                                   # the lines below belong to another day
03:25:00 McDonald's Paso Molino
2026-09-07 03:40:00 Rivera y Brito del Pino       # or the date on the line itself
```

Seconds are optional, and worth writing: a time without them is the start of its minute, and half a minute on foot is some forty metres. Coordinates go after an `@`, latitude then longitude, and they are what turns a fraction of a block into a point on a map: `--geocode` looks them up on OpenStreetMap, and `--geotag` takes them from a GPS log of the walk. Times without a date belong to the day of the first scan in the log, a `date` line switches the day for the lines below it, a date written on a line switches it from there on too, and a time earlier than the previous one rolls over to the next day. A walk goes forwards, so a crossing dated earlier than the one above it is refused rather than placed, and so is a `date` line that would take the walk back past the crossing before it. A `#` starts a comment, except a leading `#7`, which names a button mark. A notebook that `--check-corners --out` [put right](cli.md#a-corner-noted-late-or-early) has one beside each corner that it moved, with the time that you had noted: `# noted 21:04:20`.

Name each crossing the same way every time. "Rivera y Obligado" one week and "Obligado y Rivera" the next are two different corners as far as Enodia is concerned. It is caught rather than corrected: `--reconcile` and `--check-map` name the pairs written both ways round and ask you to settle on one spelling, and they do not merge them, because "Treinta y Tres" is one street and not the corner of Treinta and Tres, and no rule can tell those two shapes apart from a name on its own. So when a street has a "y" in its own name, write its corners with a comma, "Treinta y Tres, Rivera": a comma splits a name and nothing else then does, so the " y " inside a half is left alone, and that is what lets `--geocode` look the corner up and `--export-public` rename it street by street. Without a comma, " y ", " e ", " esq. ", " esquina ", " & " and " / " all join two streets. Case, accents and extra spaces are forgiven.

### A stop

The scans between two crossings are placed at a steady pace, so a wait the notebook leaves out is spread down the next block with them. Write the corner on two lines, when you got there and when you went on:

```
17:49:00 Rivera y Simón Bolívar
17:52:30 Rivera y Simón Bolívar
```

With the button, press it both times and give the two marks the same name. Every scan between the two is then at that corner, and the block after it starts when you did. A few seconds at a kerb are not worth it, and with a GPS log of the walk `--gps` places a stop without being told.

It is meant for corners. A wait halfway down a block can be written the same way, under a name of its own, and its scans come out right, but on the map that name cuts the block in two, and no other walk down it will have the name.

### What is refused

A line that cannot be right stops the reconciliation with its number and its reason rather than being read as best it can. [The design notes](design.md) say which lines are refused and why each refusal earns its keep.

### The headset button

A headset has a button, and Linux shows it as an input device that reports every press with the time the kernel stamped it with. Press it at each crossing and the time is the machine's. Enodia answers *"Mark 7"*, and the notebook only needs the crossing's name next to that number. When the kernel says its own queue overran, Enodia says so too and writes a `button_lost` record, and the numbers carry on afterwards as if nothing had gone missing, so the paper and the log agree with each other and both are short a corner. [The design notes](design.md) say why a press is timed by the kernel and not by Enodia, and why a lost press is written down.

With marks in the log the notebook can drop the times. A line is just the crossing's name and takes the next mark in order, or `#7 Rivera y Obligado` names mark 7 outright when one was pressed by mistake and skipped. Timed and untimed lines can be mixed.

By default (`--button auto`) Enodia listens to every input device that has media keys: a headset's play button, and the laptop's own keyboard, which does no harm from inside a closed backpack. The preflight and the walk tell you when there is no headset among them. `--button /dev/input/eventN` names one device and takes any key on it. `--button list` shows what the kernel sees. `--button off` disables it. Presses closer together than a second count as one, and with `--resume` the marks carry on across a restart of the same outing. [Setting up the machine](setup.md) covers the permissions and how to find out whether your headset's button reaches the kernel at all.

## Log format

The log is [JSON Lines](https://jsonlines.org/): one JSON object per line, appended as the walk goes. Ten kinds of record are written: `connected` and `disconnected` when an interface's association changes, `scan` with every access point seen on each cycle, `new` with the ones seen for the first time, `scan_failed` when the daemon could not scan (with the reason, and with no `interface` where there was no card to name), `suspended` on waking from a suspend (with the seconds asleep), `mark` on each press of the headset button (with its number), `button_lost` when the kernel says its input queue overran and a press may have gone missing, `flag` when somebody following a run with `--tui` pressed `m`, and `answer` with what a run that is followed said after one of its scans. Only `scan` records count as observations.

```
{"time": "2026-09-05T00:14:03.250-03:00", "event": "scan", "boottime": 5021.774, "boot_id": "0f6c2d0e-5b7a-4a52-9c39-6f2f5b1d8e47", "outing": "3f9a2b10c7de41f58a6b0d93e2475c1f", "interface": "wlan0", "swept": [2412, 2437, 2462, 5180, 5200, 5220, 5240], "took_ms": 5056, "networks": [{"ssid": "Home", "bssid": "aa:bb:cc:dd:ee:ff", "security": "psk", "frequency": 5180, "signal_dbm": -47, "signal_percent": 100, "connected": true, "seen_ms_ago": 85}, {"ssid": "Cafe libre", "bssid": null, "security": "open", "frequency": null, "signal_dbm": null, "signal_percent": 38, "connected": false, "seen_ms_ago": null}]}
```

One line per record is what the format is for. The log is written from a laptop that may lose power mid-line, and a line that was never finished costs only itself. And the most hostile thing in the file is the SSIDs, which whoever owns the network chooses and which may hold commas, quotes or newlines. JSON escapes all of it, and accented and non-Latin names stay readable because a letter is never written as a `\u` sequence. Three characters are, though JSON would leave them as they are: U+0085, U+2028 and U+2029 end a line to much of what reads a file, so they are written `\u0085`, `\u2028` and `\u2029`, and a record is one line to whatever reads it. Read back, a line ends at a newline, and one that is JSON as it stands is cut nowhere else, in the map and the streets file as in the log. So a file written by Enodia 0.15.0 or earlier, which has those three as they were heard, is read whole all the same. A file from elsewhere may spell out one of a pair of `\u` sequences and not the other, which is no character. It is read as U+FFFD, the mark of one that could not be read, so the scan is kept and its names are ones a file takes. The name of a place in a map and of a street in the streets file are read the same way. And a line with more than a hundred brackets open at once is not read, by any version of Python: nothing Enodia writes goes deeper than five, and how deep Python itself reads is another number in each version. Such a line costs only itself.

Frequencies are in MHz, as the backend reports them, not channel numbers: a channel is derived and ambiguous across bands, and which band an access point is on is what says how far a given signal strength puts it. Anything a backend cannot report is `null`, not a placeholder to parse back, with one exception: a network that hides its name is written `"ssid": ""`, because that is how the reader will hand it back and the file says what it is going to mean rather than something that has to be turned into it. Every record carries the `outing` it belongs to, the name the walk was given as it began, and a scan record also carries the `cycle`, the pass of the loop it came from. The name is 32 digits drawn at random, 8 in logs written by Enodia 0.16.0 or earlier, and `--resume` goes on with the one there is. Both exist because the clock had one second of resolution when they were added, and two of anything can share a second. [The design notes](design.md) tell that story, along with what is checked when a log is read back and why.

`time` is the time of day, to the millisecond, or to the second in logs written before Enodia 0.11.0. `boottime` is the same moment in seconds since the machine started, asleep or awake, and `boot_id` is the kernel's name for that start. Nothing sets that clock, so it is what `--geotag` lines the walk up with a GPS log by, whatever NTP did to the time of day. If the clock was set during a walk, every command that reads the walk puts its times back on one clock by it, as if the clock had been from the start what it was at the end, and `--reconcile` says so in its report. Both are missing from those older logs, and `--export-public` leaves them out.

Each network also says when it was heard. `seen_ms_ago` is how many milliseconds before the record's `time` the radio last heard it, as ifpeek reads it off the kernel. A sweep of every channel takes seconds, about five on a card that covers 2.4 and 5 GHz, and the record is written when the sweep ends, so this is what lets `--reconcile` place each network where it was heard rather than where the sweep finished. It is `null` when the kernel held no reading of the network, which after a fresh scan means the daemon listed it from an earlier one. Logs written before Enodia 0.7.0 do not have the field. Both are read as heard when their scan was written, which is how every log was read before. [The design notes](design.md) say how a network heard partway through a sweep is placed.

A scan record also says where it listened. `swept` is every frequency, in MHz and in order, that the kernel announced a sweep of the scan had covered while Enodia waited for it, as ifpeek reads it: a few dozen on a card that covers 2.4 and 5 GHz, of which the example keeps seven to keep the line short. It can fall short of what the radio swept, when a sweep was cut short or its announcement went missing, but it never names a frequency nobody listened to, so a network missing from a scan is counted as gone only where that scan listened for it. An empty list is a scan that listened and swept nothing, which is what a daemon that refused the request looks like, answering with its view from before. The field is missing where nothing could say: in every log written before Enodia 0.7.0, with `--no-fresh`, which reads the daemon's view rather than asking for a sweep, and from a radio whose kernel announcements ifpeek cannot hear. A scan without it is read as one that swept everything, which is how every scan was read before. [The design notes](design.md) say what it changes.

A walk with `--sweep busy`, the default, sweeps a few channels a cycle, the ones it chose, and `swept` names them. Such a scan holds only the networks the kernel heard on those channels while the scan lasted, which is every network whose `frequency` is in `swept` and whose `seen_ms_ago` is no longer than the scan took: the daemon answers with its whole view, and the rest of it is what earlier scans heard. One that could not say what it swept is written with an empty `swept` and no networks, since it cannot tell what it heard from what earlier scans did. A scan of every channel, which the first of the walk is, and the first after a pause, and every one where the interval leaves no room for the busy channels, is written as any scan is. `--map-add`, `--locate LOG` and `--locate --watch` fill each scan of some channels in from the scans before it, and [the design notes](design.md) say how.

A scan record says what it asked for too, and how long it took. `asked` is every frequency the scan asked the Wi-Fi daemon to sweep, in MHz and in order, and it is left out of a scan that asked for every channel. `took_ms` is how many milliseconds went by from the asking to the answer, which is the time the networks of a scan of some channels were heard within. Beside `swept` they say what a card and its daemon do with what they are asked, and that is not the same from one laptop to the next: a daemon that cannot be told which channels to sweep answers a request for 13 of them with all 38, in the five seconds those take, and then the log says so and not only the screen. Both are missing from logs written by Enodia 0.15.0 or earlier. Every scan since has `took_ms`, so one with it and without `asked` asked for every channel, or with `--no-fresh` for no sweep at all, and then the time is how long the daemon took to hand over its view. A log made to share has neither, and its `swept` is cut to the channels somebody was heard on, unless `--keep-equipment` left all three as they were.

The first scan of a recording says what recorded it. `capture` holds the versions of Enodia and ifpeek, the commit when Enodia runs from a checkout and whether that had changes of its own, the operating system and its kernel, the driver and the vendor and product numbers of each Wi-Fi card it listens with, and the sweep and the interval that were asked for. It is written once each time a recording starts, so a walk carried on with `--resume` has one for each part. It is written again, whole, at the first scan after somebody changed the sweep or the interval with `--tui`, and at the first scan of a card that was not there when the recording started or that came back as another card under the same name. The scans of `--locate --watch` are what all its cards heard between them and name none, and there it is the first scan that such a card had a part in. Logs written by Enodia 0.16.0 or earlier do not have it for such a card. It is missing from logs written by Enodia 0.14.0 or earlier, which are read as they always were. `--export-public` leaves it out, and [a dataset](datasets.md) keeps it, or only its version numbers and its sweep in the copy made to share. With `--keep-equipment` either of them leaves it in, as far as it describes the equipment: the versions as the numbers of a release, no commit, and each card with its `interface` under the pseudonym its scans have and without its `unit`.

It also describes each of those cards as the instrument it is, so that a walk made with other equipment can be set against this one, which is what [`--compare`](cli.md#two-sets-of-equipment-on-one-walk) does. `radios` has an entry for each card: the `interface` its scans are written under, the `unit` that says which card it is of all those of its model, the `bus` it is on, its `id` and, where the bus has them, the `subsystem_id` that says whose variant of the card it is and its `revision`, the `driver` with the `driver_version` its module declares, which a driver that comes with the kernel need not, the `firmware` the driver reports, which is what `ethtool -i` shows, its `antennas`, and the `daemon` that scans with it, with whether that one sweeps the channels it is asked for (`takes_frequencies`). `antennas` is four numbers of the kernel's own, the ones `iw phy` shows: the antennas the card has to send and to receive with (`available_tx`, `available_rx`) and the ones it is set to use (`tx`, `rx`), each with one bit to an antenna, so that 3 is two of them. What a card, its driver or the daemon does not say is `null`: the version of a driver that is the kernel's own, the antennas in use of a driver that cannot be asked which they are, the daemon of a card that no daemon scans with. `equipment` is what `--equipment` said, for what no card can tell: the antenna on it, a card at the end of a cable, where the laptop is carried. Both are missing from logs written by Enodia 0.15.0 or earlier.

`unit` is a name for the card itself, as `card-1c8a74f992ae`, where all the rest is of its model. Two cards of one model can say the same of themselves in everything else, and by their names one that is changed for the other on the way is told at its first scan. The name is worked out from the address the card was made with, which the kernel shows to anybody, and from a key that the first recording makes and that stays on the machine, `$XDG_CONFIG_HOME/enodia/cards.key`. So a card goes by one name in every log of that machine, and by another where the key is another, and without the key nobody can tell the address from it. It is `null` where the card has no address of its own, as one whose driver makes one up each time it is plugged in, and where there was no key to be had. It is missing from logs written by Enodia 0.16.0 or earlier and from every log made to share.

Nothing in `capture` is an address, a serial number or the name of the machine, with one exception: where the system names an interface after the address of its card (`wlx…`), that name is in `radios`, as it is in every scan of the walk. And `subsystem_id` is the number a laptop's maker gives its own variant of a card, so it tells the make.

`--locate --watch --log FILE` writes the same format: one `scan` record per cycle with what every card heard together, what they were asked for and swept between them and how long their scans took one after another, and so no `interface`, or a `scan_failed` when the radio was blocked. Its `asked` is left out once one of the cards was asked for every channel. With `--sweep busy` that is what the cycle's rounds heard on the channels they swept, as on the walk, and not what the run filled them in with. A `scan_failed` of a run has its `cycle` too. A `flag` has the `cycle` of the scan it is of, which may be an earlier one, and as its `time` when the key was pressed. It is of a scan and not of a crossing, and only `--tui` reads it. The log has no marks, so `--locate FILE` can read it and `--reconcile` has nothing to join it to.

The first scan of such a log says how the run went about its answers, as the first of a recording says what recorded it. `ways` holds the map the run had and every option that decides what is made of a scan, each by the word the command line takes for it. A run that was had to go about them otherwise as it went, with `,` on the terminal, says them again on the first scan they hold for. So the `ways` of a scan are those of its own answer and of every one after it, until a scan has others:

```
"ways": {"map": {"file": "barrio.jsonl", "sha256": "5d0e…41c7"}, "travel": "foot", "max_speed": null, "walking_pace": true, "along": "levels", "match": "networks", "weigh": "rarity", "sequence": "tie"}
```

`map` is the name of the map file, without the folder it was in, and the SHA-256 of the bytes it was read from, all 64 digits of it, as `sha256sum` gives it: a file of the same name is another map once an outing is added to it. `travel` is `foot`, `bicycle`, `car` or `auto`. `max_speed` is in metres per second, and `null` unless `--max-speed` changed the most that travel is taken to go at. `walking_pace` is false with `--no-walking-pace`. `along`, `match`, `weigh` and `sequence` are what the options of those names were. How the channels are swept is not among them, since it decides what is heard and not what is made of it: that is the `sweep` of `capture`, and each scan says what it swept.

After each scan of such a log is an `answer`, a record of its own with the `cycle` of the scan it is of, and in `said` what the run said of it:

```
{"time": "2026-09-14T17:00:16.204-03:00", "event": "answer", "boottime": 5034.728, "boot_id": "0f6c2d0e-5b7a-4a52-9c39-6f2f5b1d8e47", "outing": "3f9a2b10c7de41f58a6b0d93e2475c1f", "cycle": 12, "said": {"found": {"from": "Rivera y Avenida Doctor Francisco Soca", "to": "Rivera y Brito del Pino", "fraction": 0.1354, "lat": -34.903126, "lon": -56.156233, "length_m": 142.1, "score": 0.84, "within_m": 12.4, "uncertain": false}, "shown": null}}
```

`found` is what the scan matched, with its place along the stretch kept to the pace of the run where it keeps to one, and `shown` is where the run had you after it. Both are always there, and they say between them which of four things happened. While the run goes by its scans they are the same answer. After a scan that matched nothing, `found` is `null` and `shown` is the answer from before, for as long as the run holds it, with a `within_m` that grows at each. Where a scan matched and the run did not go by it, as when it has been off the map and one match is not enough to say that it is back, `found` is the match and `shown` is `null`, which is the example. And where the run has nothing to say, both are `null`.

Each of the two is a place as the map file has it, `from`, `to` and `fraction`, with `lat`, `lon` and `length_m` where the map has them and `null` where it does not, and then what the run knew of it: the `score` of the match, from 0 for nothing in common to 1, how far off it may be in metres, two times in three (`within_m`, or `null` where that was never measured, which is under `--match signal` and `--weigh alike`, and for a place the map has no coordinates of), and whether another stretch matched nearly as well and nothing settled which of the two it is (`uncertain`). With `--travel auto`, `said` has `going` as well, which is how the run took you to be going as of that scan: `foot`, `bicycle` or `car`. With `--match signal` it has `card_offset_db`, how many decibels the run has measured this card to read above the one the map was made with, which is what it corrects the levels of each scan by, or `null` while it corrects nothing: before it has enough readings to set against the map's, and where they are too far apart for that to be the card.

An answer is written when it is worked out, so its `time` is later than its scan's by as long as that took, and the scan is in the file before anything is made of it. Nothing follows a `scan_failed`. A name that cannot be written, the map file's or a place's, has U+FFFD where the letter was. Both `ways` and the answers are missing from logs written by Enodia 0.15.0 or earlier, and from a walk, which says nothing of where it is. `--as-recorded` [reads them back](cli.md#a-run-as-its-log-has-it): it shows the answers as the log has them, and works out what they rested on by the `ways` of each scan. Without it `--locate FILE` works the answers out again by the options it is given, and says so when it is given none and the run went by others than the default. `--export-public` leaves both out, and [the design notes](design.md) say why they are written and how near going through a log again comes to them.

Because every record is a line of JSON, the log works with ordinary tools:

```bash
jq -r 'select(.event=="scan") | .networks[] | select(.security=="open") | .ssid' 2026-09-14T17-45-03.jsonl | sort -u
wc -l 2026-09-14T17-45-03.jsonl          # how many records the outing produced
```

## The streets file

`--geocode --streets FILE` writes what OpenStreetMap drew, one shape per line, coordinates inline as `[lat, lon]` so the file is read back without asking anything:

```
{"street": "Rivera", "line": [[-34.903126, -56.156023], [-34.903131, -56.157581]]}
{"road": "Rambla Costanera", "line": [[-33.5154, -58.2231], [-33.5157, -58.2203]]}
{"building": [[-34.9, -56.2], [-34.9, -56.199], [-34.8995, -56.199], [-34.9, -56.2]]}
{"water": [[[-33.51, -58.23], [-33.51, -58.21], [-33.50, -58.21]], [[-33.505, -58.22], [-33.505, -58.219], [-33.504, -58.219]]]}
{"river": [[-33.512, -58.23], [-33.511, -58.21]]}
{"park": [[[-33.518, -58.221], [-33.518, -58.220], [-33.517, -58.220]]]}
```

`street` lines are the streets the notebook names, and the only ones a scan is placed along. The rest come with `--surroundings` and are only drawn, but for the `road` lines, whose corners `--notebook-from-gps` looks for too: `road` is every named street in the box, walked or not, `water` and `park` are areas given as a list of rings drawn together even-odd, so an island in a river is a hole in it, a `park` being a square, a recreation ground or a lawn as well, and `river` is a waterway drawn as a line. A line that is not one of these, or a point that is not two finite numbers on the earth, is skipped, and a file written before these kinds existed reads as it always did.

## A GPS log

Enodia never writes one, and `--geotag`, `--notebook-from-gps` and `--gps` read one: gpsd's JSON, one report per line, as `gpspipe -w` writes it, or as `asterpipe up --log` does with its arrival added to each report, by the time of day and by the seconds since the laptop started.

```
{"class":"TPV","mode":3,"time":"2026-09-05T20:00:10.000Z","lat":-34.900105,"lon":-56.199838,"eph":4.2,"received":"2026-09-05T17:00:10.312-03:00","received_boottime":5021.774,"boot_id":"0f6c2d0e-5b7a-4a52-9c39-6f2f5b1d8e47"}
```

Only `TPV` reports with a fix are read, `mode` 2 or 3, and of those only `time`, the GNSS time with its offset, `lat` and `lon`, and `eph`, the horizontal error gpsd estimates, in metres. `received`, where there is one, is when the report reached the laptop, by the laptop's clock, and it is what the clock that timed the crossings is checked against. Everything else is passed over: gpsd's other reports, a report without a fix or without an offset on its time, a line that was never finished. gpsd reports one epoch several times over as its sentences come in, and they are one position, which arrived when the first of them did.

See [the CLI reference](cli.md) for the flags that read and write these.
