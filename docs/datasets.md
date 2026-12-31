# Versioned datasets

One dataset holds one outing. Each revision has a directory of its own, a generated README
and a `manifest.json`. The scan log, notebook, street geometry and GPS track keep their normal
formats, so the commands that already use them still work. Everything here runs offline.

## Try the three Dolores datasets

From the repository root, use `uv run enodia` for the checkout.

```sh
uv run enodia --dataset-list samples
uv run enodia --dataset-info samples/dolores_busy
uv run enodia --dataset-verify samples/dolores
uv run enodia --dataset-verify samples/dolores_busy
uv run enodia --dataset-verify samples/dolores_gps
```

`--dataset-list [DIRECTORY]` shows the directory itself if it is a dataset, or the datasets
directly inside it. With no directory it also checks `datasets/` and `samples/` under the
current directory. It reads only manifests. A bad manifest is reported and the listing
continues with a nonzero exit status. `--dataset-info` prints the manifest as JSON for scripts.
Use `--dataset-verify` to read the files, check their sizes and SHA-256 values and recount
the observations.

## Capture and package

```sh
enodia --log walk.jsonl --sweep busy
enodia --dataset-create walk.jsonl --dataset-id walk-01 --out datasets/walk-01-v1
```

The first successful scan of each recording run holds its capture settings. That includes
`--locate --watch --log FILE` and each `--resume`. A card plugged in on the way is described at its
own first scan. Packaging can happen later on a different computer. A log without a capture record
leaves unknown fields null.

The manifest takes from that record the fields its table lists, and since schema 2 the
description of each card is among them, down to its firmware and its antennas, with what
`--equipment` said. Two datasets can then be told apart by what they were made with from their
manifests alone, and [`--compare`](cli.md#two-sets-of-equipment-on-one-walk) sets their logs
against each other. A card is taken by the fields the table names, so what a later Enodia says of
one stays in the packaged log until a layout has a place for it, as the name that each card goes
by does (`unit`). A public export has none of it unless `--keep-equipment` asks for it, and that
name not even then.

The log of a run that was followed also says which map the run had and how it went about its
answers, and what it said after each scan. All of that stays in the packaged log as well, and
none of it is in the manifest or in a public export.

A notebook is optional. Put it after the log to include it. A log with multiple outings needs
`--outing TOKEN`. Without a choice the command lists the tokens and stops. Selecting an outing
keeps the original bytes of the records in that outing, a line to each, ended by a newline. A
truncated record stops packaging. The recording log itself stays untouched.

```sh
enodia --dataset-create walk.jsonl corners.txt --gps phone.jsonl --streets streets.jsonl \
  --dataset-build --out datasets/survey-v1
enodia --dataset-verify datasets/survey-v1
```

- `--out` names a **new** directory. Even an empty one is refused. Files are assembled
  privately and checked before the directory appears in its final location.
- `--dataset-id` accepts letters, digits, underscores and hyphens, starting with a letter
  or digit. The default uses the first 16 hex digits of the scan log's SHA-256.
- `--gps` stores the whole supplied gpsd file as a reference. Trim unrelated fixes first.
  Only fixes within the scan interval count for the summary. The command refuses a track
  with no such fixes.
- `--dataset-build` uses the notebook to write a new `map.jsonl` and `report.txt`.
  It uses street geometry if supplied. The default pace is `clock`. Use `--pace movement`
  to reproduce older maps. The GPS track stays out of placement. A notebook made from
  GPS still uses GPS-derived crossings. The map [says where it came
  from](methodology.md#what-the-map-file-is), by the names and the SHA-256s that the files have here.
- Keep private datasets outside source control. The raw files can identify people and
  places. Only the export below removes identifiers.

## Make a revision

```sh
enodia --dataset-create datasets/survey-v1 corrected.txt --dataset-version 1.1.0 \
  --dataset-build --out datasets/survey-v1.1
```

Pass a dataset directory instead of a log. Enodia verifies the parent first, keeps its ID,
capture history and input bytes, and records the parent manifest digest. Supplying a notebook,
`--gps` or `--streets` replaces just those inputs in the **new** revision. Derived files stay
with the version that produced them. Request `--dataset-build` to recompute the map and report.

For example, rebuild the second Dolores outing with its documented pacing and the street
geometry shared with the first outing. The old files stay exactly where they are.

```sh
uv run enodia --dataset-create samples/dolores_busy --dataset-version 1.1.0 \
  --streets samples/dolores/dolores-streets.jsonl --pace movement --dataset-build \
  --out datasets/dolores-20261203-v1.1
```

## From a map to its datasets

A map says which files each of its walks came from, by their names and their SHA-256s, and not
which dataset they are in. `--map-blame` finds that out from the manifests:

```sh
enodia --map-blame
```

This is a walk that was packaged twice, the second time with a corner of its notebook put right,
and a map that has it from before that:

```text
map.jsonl: 33 fingerprints, 2 passes over 2 stretches, 1 outing.
  3f9a2c1d, 2026-09-05 17:00:10 to 17:02:50
    log       walk.jsonl
    notebook  corners.txt
    dataset   survey 1.0.0: log and notebook, in datasets/survey-v1
    dataset   survey 1.1.0: log and another notebook, in datasets/survey-v1.1
    placed by the clock
```

The datasets of a walk are the ones that have its log. Of each it names the versions that have the
most of its other files, all of them where several have the same. The last version there is gets a
row as well where it has not the same as those, and so does one from before that is alone in having
some file. Here the last one has another notebook, so the map goes by the corner as it was noted.
This brings it up to date, with the `--pace` and the `--streets` that the walk had:

```sh
enodia --map-add datasets/survey-v1.1/outing.jsonl datasets/survey-v1.1/notebook.txt --replace
```

A file that none of those has, as the streets of a town that every walk in it is placed along, is
told of one dataset that has it. A map that is the `map.jsonl` of a dataset is said to be.

The datasets are looked for in the folder of the walks, which `--dir` changes, in the folder of the
map and in the current one: each of those itself if it is a dataset, with the ones beside it, or the
ones directly in it, and the ones in its `datasets/` and its `samples/`. Only the manifests are read
for this. The log and the notebook of a walk are read out of a dataset where no other copy is what
the map says, and then they are checked against its manifest first. A manifest that is not right, or
a file that is not what its manifest says, is named in a `note:` and not gone by.

A walk with no `dataset` under it is in none of the datasets that were found. It may be in one that
is somewhere else.

## Export a copy for sharing

```sh
enodia --dataset-export datasets/survey-v1 --out public/survey-1
enodia --dataset-verify public/survey-1
```

Enodia verifies the input, then uses [the existing pseudonymization rules](export.md).
It rebuilds the log and any notebook with network names removed, assigns a fresh ID based on the
exported log and generates a new manifest and README. By default, times and crossings move
to artificial origins. `--keep-time` reveals the recorded date and time. `--keep-places` reveals
the original crossings. Reuse the same private `--key-file` across outings for comparable
pseudonyms. Keep it outside both directories.

The export omits the original ID and parent digest, capture machine details, raw coordinates
from GPS, street file, maps, reports, scripts and other attachments. It keeps numeric release
versions and requested sweeps, and records which software made the export. Review it before
publishing. Even shifted routes can be recognizable. This command writes locally.

`--keep-equipment` keeps the capture machine details, for somebody with other equipment to set a
walk of theirs against this one. The exported log then says in its first scan what the walk was
made with, and each scan what it asked for, every channel it swept and how long it took. The
manifest takes its `captures[]` from that log, as it does from any. Release versions stay
numeric and the Git revision stays out. Each card's `interface` is the pseudonym its scans have.
It reveals the make of the laptop and, by the channels its card may tune to, the part of the
world it was in, and what `--equipment` said goes out as it was written.
[Publishing a walk](export.md) says why each of those is so.

It also names whatever went in and is still in what came out, as `--export-public` does, for you
to look at. A neighbour's network called `an` is in every `scan` of the log and gives nothing
away, and a real name there would.

## Manifest schema 2

| Field | Meaning |
| --- | --- |
| `schema_version` | Integer layout version. Unknown layouts are refused. |
| `dataset_id`, `dataset_version` | Stable outing ID and independent three-part numeric revision. Starts at `1.0.0` and must increase for a revision. |
| `captures[]` | One entry per recording run, and one more from each scan at which its cards or what was asked of them changed, with a one-based `first_scan` index, Enodia and ifpeek versions, Git revision and dirty flag where available, OS, kernel, Wi-Fi drivers and product IDs (`wifi_cards`), each card as an instrument (`radios`), what `--equipment` said (`equipment`), requested sweep, interval and fresh-scan setting. Who walked (`--walker`) is in the log of a private dataset, as it was, and not in its manifest. |
| `captures[].radios[]` | One entry per Wi-Fi card, as [the log](formats.md#log-format) has it but for its `unit`: `interface`, `bus`, `id`, `subsystem_id`, `revision`, `driver`, `driver_version`, `firmware`, `antennas` (`available_tx`, `available_rx`, `tx`, `rx`), `daemon` and `takes_frequencies`. Null for a log that describes no card. |
| `processing` | Software that packaged, built or exported this revision. Includes the operation, pace when building, and whether GPS placed scans. |
| `notebook_source` | `button` or `gps` when documented, `provided` for a supplied notebook, null if absent. |
| `privacy` | Pseudonymization status and whether the export retained places, times and the equipment (`equipment_kept`). A private dataset has all three. |
| `summary` | First and last scan, elapsed seconds, scan records, distinct identifiable network keys across scans, button marks, notebook crossings, distinct blocks, GPS fixes and estimated distance. |
| `files` | File names, roles, byte counts and SHA-256 digests, including the README. Paths must be flat, regular files. |
| `source_commit` | Repository snapshot of imported historical files, if known. |
| `parent_sha256` | Manifest digest of the previous private revision, if any. |
| `manifest_sha256` | SHA-256 of the other manifest fields serialized with Python JSON, sorted keys, ASCII escaping and compact separators. |

Schema 1 had no `radios` or `equipment` in `captures[]` and no `equipment_kept` in `privacy`.
Its manifests are still read and verified as they are. A revision or an export of one is written
in schema 2, with what its log says of the equipment, and null where the log says nothing.

A null field means unknown or unavailable. An unspecified requested interval can leave the
choice to the planner. Each scan's `swept` field gives the actual frequencies when available.
The distance estimate sums consecutive GPS fixes during the scans (`gps_during_scans`), or
straight segments between notebook coordinates counting repeat passes (`notebook_chords`).
It is null where neither can supply a length.

A verified directory contains only the listed files and the manifest. Python's
`__pycache__` directory is ignored. Checksums detect accidental changes. Anyone able to
replace both the files and the manifest can recompute them.

## Historical provenance

The [three published outings](../samples/README.md) use the same pseudonym group. The
migration preserves their file names and the hand-written reproduction instructions. It
records the source snapshot separately because the exact capture builds and the versions
that generated individual historical results were never recorded. All three share the first
outing's street geometry. Its digest is recorded in each historical processing entry.
The third notebook was derived from GPS. No button marks were recorded on that outing.

Run `uv run python samples/migrate_dolores.py` to check the three manifests. Each covers every
file of its folder, the scripts, the results and the README with them, so a change to any of
those is a new version of that outing: raise its number in the script and run it again. It writes
the new manifest in place, with the digest of the one before, which stays in the Git history.
With the number not raised it refuses. A new layout of the manifest is a new version of each as
well, which is how the three came to be in schema 2 with nothing known of their equipment.
