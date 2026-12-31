# Publishing a walk without publishing a neighbourhood

The README has asked for a long time for one real outing in the repository, and doing it by
hand means publishing the Wi-Fi landscape of somebody's street. `--export-public` is the layer
that makes it possible, and most of its design is about not overstating what it does.

[The CLI reference](cli.md) says how to run it. This says what it promises, what it cannot, and
the mistake behind each rule, in the shape [the design notes](design.md) use everywhere: what it
does now, why, and the failure that asked for it.

**It is pseudonymisation.** The command prints that word every time it runs, along with the
three things it cannot promise. A pseudonym is stable, so one appearing eighty times is
one router appearing eighty times. A radio fingerprint locates itself, because the set of
access points at a corner is that corner's identity, which is the mechanism `--locate` runs on,
so somebody with their own scan of that street can join their real addresses onto the
structure. And the shape of the walk survives the move to an artificial origin, which is what
reproducing the numbers needs and what makes the route searchable against a map.

**What the Dolores recordings reveal.** The [September](../samples/dolores/README.md) and
[December](../samples/dolores_busy/README.md) exports omit network names and replace radio
addresses with pseudonyms. Both exports used the same key, so readers can recognise the 549
access points heard on both walks. The walker chose `--keep-places` and `--keep-time` to
publish the actual route and timestamps. The recorded signal levels also give readers a way
to estimate where each access point sits along the route.

**The written pseudonym is the HMAC, shortened.** A counter reads better, `ap-0042` against
`ap-1c8a74f992ae`, and a counter is a lie: it numbers things in the order they turn up, so the
same router exported twice gets two different names and the key decides nothing whatever. Two
exports months apart agreeing is the reason the key is kept at all, and a name that does not
depend on the key cannot deliver that. The first version of this got it wrong in exactly that
way, and the proof was short: the same walk exported under two different keys came out byte for
byte identical.

Publishing the digest is safe precisely because it is keyed. The objection to a bare
`sha256(ssid)` is that anybody can run a list of common network names through it and see which
ones match. Without the key nobody can compute the HMAC of a guess. The kind is hashed along
with the value, so a name that happens to read like an address cannot be tested against the
address space, and an address is folded to one spelling first, the way `netlog.address` folds it
on the way in.

**The log says which key it was, and not what the key is.** Two walks exported under two keys
have no access point in common, down one street and on one afternoon, and nothing in either file
said why. A map took both and had half of itself that nobody would ever find anything by. So the
first scan of an exported log has `pseudonyms`, the name of the key: an HMAC of a word that is
always the same, shortened as the others are. Whoever has the key gets the same one again, and
whoever has not learns nothing of it. It does tell that two walks were exported with one key. So
did the access points that both heard, wherever they went down one street, and the name of the
card, which on most laptops is made from one and the same `wlan0`.

**The notebook is rewritten and not patched.** `--geocode` keeps every byte of the notebook it
edits, comments included, because there the operator's own notes are worth keeping. Here they
are arbitrary prose about somebody's afternoon, and the only way to be certain none of it goes
out is to carry none of it: the exported notebook is built from the parsed crossings and nothing
else.

**What is not named does not leave.** Records and networks are written out by naming fields off
the typed record, never copied and patched, so a field added to the log next year does not go
out until somebody writes it in. The other way round, a whitelist over whatever the file held,
let anything new leave unread, which for a command whose whole job is deciding what may be
published is the wrong way round. [The design notes](design.md) tell how the export came to read
the log the way everything else does. For the same reason a record whose timestamp cannot be
parsed is left out and counted rather than passed through: an unshifted timestamp is the one
field that would publish the day and the hour somebody was on a particular street.

**An export is exactly one walk, and a file of several is refused.** Everywhere else in Enodia
the last walk in a file is a sensible default, and `--log walk.jsonl` reused every week means a
file can hold a year of them. Defaulting here would mean packaging up the walks nobody asked to
publish, in the one command written for publishing, so it stops and names the walks it found.
The scope reaches everything: the records, the button marks, the moment the clock is shifted
from, and the token itself.

**The association records are dropped whole.** `connected` and `disconnected` name the network
the walker was on, which is their home rather than a neighbour's, and it is the line that ties a
walk to the walker. Nothing in a reconciliation reads them, so leaving them out costs the
dataset nothing.

**Nor does what a run said.** The log of a run that was followed has, after each scan, where
the run had the walker: a street by its name and how far along it, with its coordinates. And its
first scan names the map file the run had. Neither is a reading of the walk, and whoever gets
the scans can work out answers of their own on a map of their own. An `answer` is dropped whole
and `ways` is not written, with or without `--keep-places`, and neither is counted among what
the export did not recognise.

**When each network was heard does not leave either.** A log written since Enodia 0.7.0 says,
for every network, how many milliseconds before its scan was written the radio last heard it,
and the network the walker was on gives itself away there. The card goes back to that network's
channel every few hundred milliseconds right through a sweep, so it is the one heard a moment ago
in scan after scan: the association again, by another route. `seen_ms_ago` goes out as `null`
for every network alike, so that none stands out by having it, and the published walk reconciles
the way a log from before 0.7.0 does, every network where its scan ended. That costs each
sighting a few metres of its place, which is the price of not publishing whose network was
whose.

**Nor does how long the laptop had been on.** Each record's `boottime` and `boot_id` stay
behind: which start of the laptop it was ties one walk to another, and the time since then is a
pattern of life. The times go out to the second, as they always did.

**What the walk was made with stays behind.** The first scan of a recording says what recorded
it: each card down to whose variant of it and which firmware, its antennas, the Wi-Fi daemon, the
system and its kernel, and whatever `--equipment` said, in the walker's own words. Each scan says
what it asked the daemon to sweep and how long that took. None of it is a reading of the street,
and some of it is of the walker: the number a laptop's maker gives its own variant of a card
tells the make of the laptop, and what a scan asked for is the list of channels that `swept` is
cut down from. So `capture`, `asked` and `took_ms` are not written.

**What each scan swept goes out cut to the channels somebody was heard on.** A log written since
Enodia 0.7.0 says which frequencies each scan swept, so that a network missing from a scan counts
as gone only where that scan listened. The whole list is every channel the card can tune to and
its country's rules allow, which is a fact about the walker's radio and about which country the
walk was in, and nothing about the street, on a walk moved to an artificial origin so as not to
say where it was. Each list goes out cut to the frequencies some network of the published walk
was heard on, which every network's own `frequency` publishes anyway. No network of the walk was
heard on the rest, so none can be missing there, and every network is compared exactly where it
was before. What can change is a pair of scans whose only channels in common are ones nobody was
heard on: the walker's own log compares them there and finds next to nothing, and the published
walk reads them as no evidence either way, the way it reads two scans with no channel in common.

**Coordinates move in metres, not in degrees.** Subtracting degrees would change the cosine of
the latitude and move every east-west distance by about a percent, which on a hundred-metre
block is a metre, in a project that reports errors of eight. So the offsets are worked out in
metres and laid down again at the origin's own latitude, and the distances come out the same to
within a few centimetres.

**`--keep-places` publishes the streets and keeps the clock moved.** The crossings are public:
anybody can walk to the corner of Rivera and Soca. What an export protects is the networks, and
for somebody content to publish the streets they walked, renaming the corners and moving the map
throws away what makes the walk worth publishing: it can no longer be drawn over the streets
OpenStreetMap has, or reconciled along them. So `--keep-places` writes the crossings as they
were named and where they were, and substitutes the networks exactly as without it. What it
gives up is said every time it runs: the route is on the map for anyone to see, and so is
roughly where each access point along it stands, the walker's own among them. The clock is moved
all the same, because the time of day is a pattern of life and reproducing a walk needs only its
intervals. The export's own search for what went in and came out stops looking for the
crossings, which are in the output on purpose, and goes on looking for everything else, the
comments on those same lines included.

**`--keep-time` leaves the clock as it was.** A walk moved to 1970 reproduces every number in
it, since what matters is how long each step took, and the day and the hour are a pattern of
life: the same walk every Tuesday at seven says when somebody is out. For somebody content to
say when they walked, `--keep-time` writes every time as it was recorded, in the log and in the
notebook, and names the log by its own day. The export says so every time it runs.

**`--keep-equipment` publishes the instrument with the readings.** What a walk hears is what its
card makes of the street, and a walk says more to somebody with another card when it says what
it was made with: two walks of one street that came out differently can be told apart by their
equipment, and [`--compare`](cli.md#two-sets-of-equipment-on-one-walk) sets one against another.
So `--keep-equipment` writes `capture` in the first scan of each recording, a field at a time and
only the ones it knows, so that what a later Enodia adds there stays behind until somebody has
decided about it. The versions of Enodia and ifpeek go out as the numbers of a release, with
nothing of a checkout. The system and its kernel go out, each card with its bus, its numbers, its
driver, its firmware, its antennas and its daemon, what `--equipment` said, and how the walk was
asked to scan. The `interface` of a card is the pseudonym its scans have, since Linux takes any
name for one and that is what ties a card to what it heard. The name that the card itself goes by,
its `unit`, is left out even so. It is one and the same in every log of a laptop, whichever key an
export is made with, and two walks published under two keys, so that nobody could tell they were
one person's, would both have it. And every scan keeps what it asked for, all that it swept and
how long it took: how many channels a card sweeps of the ones it is asked for, and in how long, is
what it is as an instrument. What that gives up is said every time it runs. It is the make of the
laptop, and by the channels its card may tune to, which part of the world the walk was in, on a
walk moved to an artificial origin so as not to say where. What `--equipment` said goes out as it
was written, so the search for what went in and came out goes on looking there, and names an
interface or a street it finds in those words. When each network was heard, and how long the
laptop had been on, stay behind all the same.

**Who walked is never written.** A log can say who went out with the laptop (`--walker`), for the
map that several people make together to say whose each walk is. No flag keeps that in an export:
none of the numbers that a walk reproduces needs it, and it would undo by itself what everything
above is for. The name is looked for in what comes out, as the networks and the streets are, since
it may be in the words of `--equipment` as well, which `--keep-equipment` lets through as they were
written.

**A type closes the fields, and only a domain closes the strings.** Serialising a typed record
means a field nobody named cannot leave. It says nothing about a field that was named and whose
type is `str`, because the value in it came out of a file that may have been edited: an `event`
of `Carlos-secret-event` and a `security` of `Carlos-private-security` both went straight out
into a published file, and the leak check did not see them either, since it was only looking
for addresses and names. So the two free strings that cross have domains. `event` is Enodia's
own vocabulary, so a value outside it is not a record of a walk and the whole record is left
out and counted. `security` is a label from a daemon, so an unrecognised one is withheld and
counted rather than the record being dropped.

The two are treated differently on purpose, and the reason is how well each domain is known.
Enodia writes every event itself, so that list is complete by construction. The security labels
are ifpeek's, and reading its source gives `open`, `wep`, `psk`, `8021x` and `secured` for the
NetworkManager and wpa_supplicant backends, while the iwd backend passes iwd's own word for the
network type through untouched and there was no way to verify that vocabulary from here. An
allowlist over a domain somebody else owns is a guess, so the failure is made loud instead: the
label does not go out, and the report says how many there were, which turns a real walk into
the thing that settles the list. If a genuine outing reports withheld labels, the values in its
log belong in `PLAIN_SECURITY`.

**The directory is the export, and that took three designs to arrive at.** An export is two
files and half of one is worse than none. Written straight out, a failure on the second left
the first behind. Written to temporaries and moved, the same thing happened one step later,
because two renames are two calls and POSIX will not make them one. Undoing the first rename
covered every error it could see and not a crash in the gap between them, and the attempt to
handle that gap was the worst version of all: it tried to tell half an export from a file
somebody had kept, by counting how many of the two names existed. It cannot be told. A walk
that was exported, read, edited and half deleted looks exactly like a crash, and the program
overwrote it. Worse, the undo then applied to a file that was there before the command ran, so
a failure during that repair deleted the operator's own file.

So the unit is the directory. Both files are written into a freshly made one beside the
destination, with an unguessable name because a predictable one in a shared directory is a name
somebody else can get to first, then fsynced, and then the whole directory is renamed into
place. One rename either happened or it did not. There is nothing half done, nothing to undo,
and nothing this could take away by mistake, because it never touches anything it did not
create.

**`--out` must not exist, and `rename` is not the refusal it looks like.** Renaming a directory
onto an empty one is allowed, so a destination somebody had just made was replaced along with
its mode: `mkdir -m 700 public` followed by an export handed back 0755 without a word, on a
directory the operator had deliberately made private in order to read the export before
deciding whether to publish it. Reading that mode first and copying it onto the staging
directory looked like the fix and was two mistakes. It races, because anything can appear at
that name between the reading and the rename, and it respects only the mode: replacing the
inode drops its ACLs, its owner and its extended attributes silently. Honouring part of what
somebody set up and quietly discarding the rest is worse than not offering it at all, and
`chmod 700` on the export afterwards is one command that keeps every one of them.

So the name is claimed with `mkdir` before anything is built. That fails if anything is there,
a dangling symlink included, it is atomic so there is nothing to look at first and nothing to
race with, and it answers a second question for free: what permissions this directory should
end up with is exactly what a directory made right here with the operator's own umask gets.

The claim also settles concurrency for free. Two exports aimed at one directory both used to
find nothing there, both built, and both reported success while only the second survived. Now
the name is claimed before anything is built and the claim decides: the first to arrive wins
and the second is told the place is taken. There is no lock, because the claim is the lock.
What a crash can still leave is the claimed name, empty, and a staging directory beside it,
which is litter and not half an export, since neither is the directory this produces.

**A commit that happened is reported as one that happened.** The last step of an export is
making the directory's new name durable, and that step failing used to raise. The export was
written and complete by then, so the operator was told nothing had happened while a finished
export sat on the disk, and the refusal to overwrite then stopped them running the command
again to find out. It is said instead of raised: the report names what could not be confirmed,
which is worth knowing before that export is the only copy, and does not pretend the walk was
not exported. The claim on the name is given back the same way, when the failure is early
enough that there is nothing to give back but the claim: making the directory to build in used
to happen before anything could be undone, so a full disk there left an empty claim standing
and the next run was told the destination already existed.

**The export is private while it is being written.** The staging directory used to be made with
whatever the umask gave, which is usually 0755, and only had the destination's mode applied at
the end. Everything in it was readable by anybody on the machine for as long as the writing
took, which is precisely the window that arranging to read an export privately was meant to
close. It is made 0700 and opened up at the last moment before the rename instead. Private
first and public at the end is the only order with no window in it.

**The export key is created once, which a rename cannot do.** It was written the careful way
the map is written, to a temporary and then moved into place, and that is exactly wrong for a
file whose whole value is being the only one. Two exports starting together both found no key,
both made one, and the second replaced the first. Both succeeded. But the first walk went out
pseudonymised under a key that no longer exists anywhere, so it can never be added to, and the
point of keeping a key at all is that a walk exported this month and one exported next year
agree.

Creation is `link`, and the reason is that the two properties wanted here come from
different places. A temporary moved into place is never seen half written, and always replaces
what is there. `O_CREAT | O_EXCL` on the real name never replaces anything, and creates the name
before the bytes, so whoever loses the race can read a key of nought bytes and be told the file
is broken while it is merely unfinished. Linking gives both: the content is written and fsynced
under a temporary name, so it is complete before anything can see it, and linking that inode to
the real name either works or fails because somebody got there first. Whoever loses goes round
again and reads the key that won.

What the name leads to has to be a file, too. A key is 32 bytes on a disk, and opening a name
without saying so reads whatever the name happens to be: a FIFO with nobody writing to it waits
for a writer that never comes, and a character device hands over as many bytes as anyone cares
to ask for. Either one hangs a command whose job at that moment was to read half a line of
hexadecimal, which is a strange way for an export to end. The name is opened without waiting,
asked what it is through the descriptor already held rather than by its name again, and read
only once it has answered that it is a regular file. Asking through the descriptor is not
fussiness: it leaves no moment between finding out what something is and reading it in which it
could become something else.

A name is taken, or it is free, and that is not the same question as whether a file is there.
The loop asked `exists`, which follows the link and answers about the file at the end of it, so
a symlink to nothing said the name was free while `link` said it was in use, and the command
went round between the two until somebody killed it. The question is asked with `lstat` now,
and a name that is taken and does not lead to a file that can be read stops with a line saying
so rather than being waited on.

**One thing gets one pseudonym, and the rest of Enodia decides what one thing is.** A crossing
is written by hand, one outing at a time, weeks apart, so `Yaguaron` one week and `Yaguaron`
with its accent the next are one street: `folded` takes case, accents and runs of spaces out,
and the canonical frame and the confusable-name check both compare by it. The export hashed the
spelling instead. Three corners of one avenue, written `Rivera`, `rivera` and
`RIVERA`, came out as three avenues, which is not a cosmetic difference in a file whose
whole point is being reconciled again: it changes the shape of the walk that gets published.
Street and place names are folded before they are hashed. A BSSID is folded for case only, the
way `address` and `SeenNetwork.key` fold it, and an SSID is left exactly as written.

**The export greps itself, and reports rather than refuses.** The plan for this feature ended
with two manual steps: grep the exported files for every address, network name and street name
in the originals, and then read the export line by line. The second cannot be automated and is
not attempted. The first is the one that does not scale to a walk with three hundred networks,
so it runs on every export.

What it searches for comes from the source files and not from the pseudonyms that were handed
out, and that difference is the whole value of it. Checking the values that went through `Names`
only proves that what was substituted was substituted. The leak worth catching is the field
nobody passed through `Names` at all, which is exactly what `interface` and `reason` both were
until somebody went looking. For the same reason it reads every walk in the file and not only
the exported one, since publishing a neighbour from a walk the operator had forgotten the file
held is the worse of the two mistakes. The notebook's comments are searched for too, precisely
because the export drops them whole and nothing downstream would ever notice one coming out.

Each is looked for as the file would have it. The notebook has a name as it is, and a line of
the log spells out a quote, a backslash, a tab and whatever would end the line, so that is how
a name is looked for there. Looked for only as it is, a name with any of those in it went out
unseen, in exactly the field nobody had substituted. And a name that a line of the walk spells
with half of a pair is looked for with U+FFFD where the half was, which is how it is read and
the only way it could go out.

It reports and does not refuse. A substring search cannot tell a leak from a coincidence: a
network called `date` matches every directive in the exported notebook and one called `2402`
matches every frequency, and refusing on those would be an export nobody could make with no way
around it. So the block gives a name and a count, and says in as many words that it is there to
be looked at rather than believed.

