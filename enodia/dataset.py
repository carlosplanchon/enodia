"""One outing per versioned directory. Inputs stay readable by the old commands."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property
from itertools import pairwise
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from enodia.anonymize import (
    ANTENNAS,
    RADIO_WORDS,
    RELEASE,
    Names,
    Shift,
    earliest,
    export_log,
    export_outing,
    public_capture,
    survivors,
    what_went_in,
)
from enodia.fingerprint import add_outing
from enodia.geotag import read_gps
from enodia.netlog import (
    MARK_EVENT,
    LogRecord,
    lines_of,
    number,
    outing_called,
    outing_shown,
    outings,
    read_log,
    records_for_outing,
    said_in,
)
from enodia.provenance import software
from enodia.reconcile import (
    button_marks,
    format_report,
    read_notebook,
    reconcile,
    route_stretches,
)
from enodia.streets import distance_metres, read_streets

SCHEMA = 2
MANIFEST = "manifest.json"
README = "README.md"
INPUTS = {
    "log": "outing.jsonl",
    "notebook": "notebook.txt",
    "gps": "track.jsonl",
    "streets": "streets.jsonl",
}
ROLES = {*INPUTS, "map", "report", "result", "script", "readme"}
IDENTIFIER = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}")
FILENAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,199}")
VERSION = RELEASE
DIGEST = re.compile(r"[0-9a-f]{64}")
SOFTWARE = ("enodia_version", "git_commit", "git_dirty", "ifpeek_version")
# What a manifest has of each recording, as the first scan of it says (`capture`): what
# recorded it, each card as the instrument it is (`RADIO`), what its owner said of the
# equipment, and how it was asked to scan. The first layout had the cards by their driver
# and their numbers alone, and none of what was said of them.
CAPTURE = (
    *SOFTWARE,
    "os",
    "kernel",
    "wifi_cards",
    "radios",
    "equipment",
    "sweep",
    "requested_interval_s",
    "fresh",
)
FIRST_LAYOUT = tuple(key for key in CAPTURE if key not in ("radios", "equipment"))
# By the layout of a manifest: what it has of a recording, and what it says of privacy.
CAPTURES = {1: FIRST_LAYOUT, SCHEMA: CAPTURE}
PRIVACY = ("pseudonymized", "places_kept", "time_kept")
PRIVACIES = {1: PRIVACY, SCHEMA: (*PRIVACY, "equipment_kept")}
# A card as a manifest has it, which is as `provenance.radios` describes it.
RADIO = ("interface", *RADIO_WORDS, "antennas", "takes_frequencies")
# Where the datasets of a folder are kept, besides in the folder itself.
SHELVES = ("datasets", "samples")
# Bytes: far past any manifest of a walk, which has some lines for each of its files and of its
# recordings. Other programs have a file of this name too, and in a folder of sounds to learn
# from it can be of hundreds of megabytes.
LONGEST_MANIFEST = 1 << 20
Manifest = dict[str, Any]


def _identity(name: str, revision: str) -> None:
    if not isinstance(name, str) or not IDENTIFIER.fullmatch(name):
        raise ValueError(
            "dataset ID must start with a letter or digit and use A-Z, a-z, 0-9, - or _"
        )
    if not isinstance(revision, str) or not VERSION.fullmatch(revision):
        raise ValueError("expected a dataset version like 1.0.0")


def _stamp(path: Path, role: str) -> dict[str, Any]:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"{path}: expected a regular file")
    with path.open("rb") as stream:
        value = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"role": role, "bytes": path.stat().st_size, "sha256": value}


def _seal(data: Manifest) -> str:
    """Detect accidental metadata edits too. This is not a signature."""
    body = {k: v for k, v in data.items() if k != "manifest_sha256"}
    raw = json.dumps(body, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _inputs(root: Path, roles: dict[str, str]) -> dict[str, Path]:
    found = {}
    for name, role in roles.items():
        if role in INPUTS:
            if role in found:
                raise ValueError(f"more than one {role} in the dataset")
            found[role] = root / name
    if "log" not in found:
        raise ValueError("missing scan log")
    return found


def _records(path: Path) -> list[LogRecord]:
    # Ordinary replay can skip a truncated last line. A published dataset
    # should not silently lose it or count only the readable part.
    count = sum(bool(line.strip()) for line in lines_of(path.read_text("utf-8")))
    records = read_log(path)
    if len(records) != count or any(not r.event or r.time is None for r in records):
        raise ValueError(f"{path}: invalid record or missing timestamp")
    if not any(r.is_scan for r in records):
        raise ValueError(f"{path}: no scans")
    return records


def _select(path: Path, outing: str | None) -> None:
    """Keep each record of the walk as it was written, including fields the current
    reader does not use.

    By the lines the records were read by (`lines_of`), which `_records` has counted
    one to a record. They were the lines of the bytes once, which are not the same: a
    line that holds a no-break space and nothing else is blank to whoever reads text
    and a line like any other among bytes, and two records with a form feed between
    them are two lines to the one and one to the other. With either in a log of
    several walks there was a line too many or too few to set against the records,
    and what was said of it was that, in the words of Python.
    """
    records = _records(path)
    names = outings(records)
    wanted = None if outing is None else outing_called(names, outing)
    if wanted is not None and wanted not in names:
        raise ValueError(f"no outing {outing!r} in the log")
    if len(names) == 1:
        return
    if wanted is None:
        listed = ", ".join(outing_shown(name) or "(unnamed)" for name in names)
        raise ValueError(f"several outings, select one with --outing from {listed}")
    lines = [line for line in lines_of(path.read_text("utf-8")) if line.strip()]
    active = ""
    keep = []
    for record, line in zip(records, lines, strict=True):
        active = record.outing or active
        if active == wanted:
            keep.append(line)
    path.write_bytes("".join(f"{line}\n" for line in keep).encode("utf-8"))


def _gps_distance(path: Path, start: datetime, end: datetime) -> tuple[int, int | None]:
    fixes = [p for p in read_gps(path) if start <= p.time <= end]
    if not fixes:
        raise ValueError("no GPS fixes within the scans' time range")
    distance = sum(distance_metres(a.lat, a.lon, b.lat, b.lon) for a, b in pairwise(fixes))
    return len(fixes), round(distance) if len(fixes) > 1 else None


def _radios(said: Any) -> Any:
    """The cards a recording describes, each by the fields a manifest has of one.

    By naming them, so that what a later Enodia says of a card stays in the log until a
    layout has a place for it. What is no list of cards is left as it is, for
    `_checked_capture` to refuse.
    """
    if not isinstance(said, list) or not all(isinstance(one, dict) for one in said):
        return said
    return [{key: one.get(key) for key in RADIO} for one in said]


def _said(recorded: list[dict[str, Any]], keys: tuple[str, ...] = CAPTURE) -> bool:
    """Whether the log of a dataset says anything of what recorded it."""
    return any(run[key] is not None for run in recorded for key in keys)


def _describe(
    inputs: dict[str, Path], keys: tuple[str, ...] = CAPTURE
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """What a manifest says of its inputs: the summary of them, and each recording as the
    log has it, by the `keys` of the manifest's layout."""
    records = _records(inputs["log"])
    if len(outings(records)) != 1:
        raise ValueError("a dataset must hold exactly one outing")
    records = records_for_outing(records)
    scans = [r for r in records if r.is_scan]
    times = [s.time for s in scans if s.time is not None]
    start, end = min(times), max(times)
    sessions = []
    for index, scan in enumerate(scans, 1):
        if index == 1 or scan.capture is not None:
            raw = scan.capture or {}
            session = {"first_scan": index, **{key: raw.get(key) for key in keys}}
            if "radios" in session:
                session["radios"] = _radios(session["radios"])
            sessions.append(session)
    stats: dict[str, Any] = {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "duration_s": round((end - start).total_seconds(), 3),
        "scans": len(scans),
        "access_points": len({n.key for scan in scans for n in scan.networks if n.identified}),
        "button_marks": sum(r.event == MARK_EVENT for r in records),
        "crossings": None,
        "blocks": None,
        "gps_fixes": 0,
        "distance_m": None,
        "distance_source": None,
    }
    if "notebook" in inputs:
        points = read_notebook(
            inputs["notebook"], start.date(), start.tzinfo, button_marks(records)
        )
        blocks = route_stretches(points)
        stats.update(crossings=len(points), blocks=len(blocks))
        if all(block.length_m is not None for block in blocks):
            length = sum((block.length_m or 0) * len(block.segments) for block in blocks)
            stats.update(distance_m=round(length), distance_source="notebook_chords")
    if "gps" in inputs:
        fixes, distance = _gps_distance(inputs["gps"], start, end)
        stats["gps_fixes"] = fixes
        if distance is not None:
            stats.update(distance_m=distance, distance_source="gps_during_scans")
    return stats, sessions


def _readme(data: Manifest) -> str:
    stats = data["summary"]
    runs = data["captures"]
    privacy = data["privacy"]
    versions = ", ".join(run["enodia_version"] or "unknown" for run in runs)
    processing = data["processing"]["enodia_version"] or "unknown"
    distance = stats["distance_m"]
    length = "unknown" if distance is None else f"{distance:,} m ({stats['distance_source']})"
    sweep = ", ".join(run["sweep"] or "unknown" for run in runs)
    lines = [
        f"## Dataset `{data['dataset_id']}` · {data['dataset_version']}",
        "",
        (
            f"[Manifest](manifest.json) · Schema {data['schema_version']} · "
            f"Capture Enodia {versions} · Processing Enodia {processing}"
        ),
        "",
        "| Measurement | Value |",
        "| --- | --- |",
        f"| First scan | {stats['start']} |",
        f"| Last scan | {stats['end']} |",
        f"| Sweep | {sweep} |",
        f"| Scans | {stats['scans']:,} |",
        f"| Access points | {stats['access_points']:,} |",
        f"| Distinct blocks | {stats['blocks'] if stats['blocks'] is not None else '—'} |",
        f"| Button marks | {stats['button_marks']} |",
        f"| Notebook crossings | {stats['crossings'] if stats['crossings'] is not None else '—'} |",
        f"| GPS fixes during scans | {stats['gps_fixes']:,} |",
        f"| Estimated distance | {length} |",
        "",
    ]
    if privacy["pseudonymized"]:
        lines.append(
            "Network identities are pseudonyms. Review the route and timing before sharing."
        )
        if privacy.get("equipment_kept"):
            # Nothing of what a log says of it is written here: those are its words, and
            # this is a page somebody opens.
            lines.append("The log and the manifest describe the equipment the walk was made with.")
    else:
        lines.append(
            "**Private.** Treat all files as identifying. Use `--dataset-export` to share."
        )
    lines += ["", "Run `enodia --dataset-verify .` in this directory to check its files.", ""]
    return "\n".join(lines)


def describe(
    root: Path,
    roles: dict[str, str],
    *,
    dataset_id: str,
    version: str,
    processing: dict[str, Any],
    privacy: dict[str, Any],
    notebook_source: str | None,
    captures: list[dict[str, Any]] | None = None,
    parent: str | None = None,
    source_commit: str | None = None,
    original: str | None = None,
) -> tuple[str, str]:
    """Produce both metadata files from the bytes to be distributed.

    `captures` is what recorded a log that does not say so itself: one that does is what
    the manifest goes by, as `verify` holds it to.
    """
    _identity(dataset_id, version)
    summary, recorded = _describe(_inputs(root, roles))
    files = {name: _stamp(root / name, role) for name, role in sorted(roles.items())}
    data: Manifest = {
        "schema_version": SCHEMA,
        "dataset_id": dataset_id,
        "dataset_version": version,
        "parent_sha256": parent,
        "source_commit": source_commit,
        "captures": recorded if captures is None or _said(recorded) else captures,
        "processing": processing,
        "notebook_source": notebook_source,
        "privacy": privacy,
        "summary": summary,
        "files": files,
    }
    for run in data["captures"]:
        _checked_capture(run, summary["scans"])
    intro = _readme(data)
    if original is not None:
        title, _, body = original.partition("\n")
        readme = f"{title}\n\n{intro}{body}"
    else:
        readme = (
            "# Enodia\n\n"
            + intro
            + "\n"
            + "\n".join(f"- [{name}]({name}) — {item['role']}" for name, item in files.items())
            + "\n"
        )
    content = readme.encode("utf-8")
    files[README] = {
        "role": "readme",
        "bytes": len(content),
        "sha256": hashlib.sha256(content).hexdigest(),
    }
    data["manifest_sha256"] = _seal(data)
    return json.dumps(data, indent=2, allow_nan=False) + "\n", readme


def _checked_capture(run: dict[str, Any], scans: int, keys: tuple[str, ...] = CAPTURE) -> None:
    if not isinstance(run, dict) or set(run) != {*keys, "first_scan"}:
        raise ValueError("invalid capture settings")
    index = run["first_scan"]
    if type(index) is not int or not 1 <= index <= scans:
        raise ValueError("invalid capture boundary")
    if run["sweep"] not in ("busy", "all", None):
        raise ValueError("unknown channel sweep")
    _check_software(run)
    for name in ("os", "kernel"):
        if run[name] is not None and not isinstance(run[name], str):
            raise ValueError(f"invalid {name} in capture metadata")
    cards = run["wifi_cards"]
    if cards is not None and (
        not isinstance(cards, list) or not all(isinstance(card, str) for card in cards)
    ):
        raise ValueError("invalid Wi-Fi card list")
    interval = run["requested_interval_s"]
    if interval is not None and number(interval) is None:
        raise ValueError("invalid scan interval")
    if run["fresh"] is not None and not isinstance(run["fresh"], bool):
        raise ValueError("invalid fresh-scan setting")
    if "radios" in keys:
        _check_radios(run["radios"])
        if run["equipment"] is not None and not isinstance(run["equipment"], str):
            raise ValueError("invalid equipment note")


def _check_radios(radios: Any) -> None:
    """Each card is described by every field there is, in words, or not at all."""
    if radios is None:
        return
    if not isinstance(radios, list) or not all(isinstance(one, dict) for one in radios):
        raise ValueError("invalid Wi-Fi card description")
    for radio in radios:
        antennas, takes = radio.get("antennas"), radio.get("takes_frequencies")
        words = ("interface", *RADIO_WORDS)
        if (
            set(radio) != set(RADIO)
            or any(radio[key] is not None and not isinstance(radio[key], str) for key in words)
            or (takes is not None and not isinstance(takes, bool))
        ):
            raise ValueError("invalid Wi-Fi card description")
        if antennas is not None and (
            not isinstance(antennas, dict)
            or set(antennas) != set(ANTENNAS)
            or any(
                one is not None and (type(one) is not int or one < 0) for one in antennas.values()
            )
        ):
            raise ValueError("invalid antenna description")


def _check_software(fields: dict[str, Any]) -> None:
    for key in ("enodia_version", "ifpeek_version"):
        value = fields[key]
        if value is not None and (
            not isinstance(value, str) or not re.fullmatch(r"[0-9][0-9a-zA-Z.+-]{0,63}", value)
        ):
            raise ValueError(f"invalid {key}")
    _check_commit(fields["git_commit"])
    if fields["git_dirty"] is not None and not isinstance(fields["git_dirty"], bool):
        raise ValueError("invalid Git working tree status")


def _check_commit(value: Any) -> None:
    if value is not None and (
        not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", value)
    ):
        raise ValueError("invalid Git revision")


def _load_object(items: list[tuple[str, Any]]) -> Manifest:
    data = dict(items)
    if len(data) != len(items):
        raise ValueError("duplicate key in manifest")
    return data


def info(root: Path) -> Manifest:
    """Read metadata without opening any of the files it names."""
    path = root / MANIFEST
    if root.is_symlink() or path.is_symlink() or not path.is_file():
        raise ValueError(f"{root}: expected a dataset directory and a regular {MANIFEST}")
    data = said_in(path.read_text("utf-8"), object_pairs_hook=_load_object)
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or (data["schema_version"] not in CAPTURES)
    ):
        raise ValueError("unsupported dataset schema")
    layout = data["schema_version"]
    _identity(data.get("dataset_id", ""), data.get("dataset_version", ""))
    if _seal(data) != data.get("manifest_sha256"):
        raise ValueError("manifest SHA-256 mismatch")
    files = data.get("files")
    if not isinstance(files, dict) or README not in files:
        raise ValueError("missing dataset inventory")
    for name, item in files.items():
        if name == MANIFEST or not FILENAME.fullmatch(name):
            raise ValueError(f"invalid dataset member {name!r}")
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("role"), str)
            or (item["role"] not in ROLES or (name == README) != (item["role"] == "readme"))
        ):
            raise ValueError(f"invalid role for {name}")
        if (
            type(item.get("bytes")) is not int
            or item["bytes"] < 0
            or not isinstance(item.get("sha256"), str)
            or not DIGEST.fullmatch(item["sha256"])
        ):
            raise ValueError(f"invalid file metadata for {name}")
    inputs = _inputs(root, {k: v["role"] for k, v in files.items()})
    notes = data.get("notebook_source")
    if (notes is not None) != ("notebook" in inputs) or notes not in (
        None,
        "button",
        "gps",
        "provided",
    ):
        raise ValueError("invalid notebook provenance")
    _check_commit(data.get("source_commit"))
    parent = data.get("parent_sha256")
    if parent is not None and (not isinstance(parent, str) or not DIGEST.fullmatch(parent)):
        raise ValueError("invalid parent digest")
    stats = data.get("summary")
    if not isinstance(stats, dict) or any(
        type(stats.get(k)) is not int for k in ("scans", "access_points", "gps_fixes")
    ):
        raise ValueError("invalid dataset summary")
    runs = data.get("captures")
    if not isinstance(runs, list) or not runs:
        raise ValueError("missing capture provenance")
    last = 0
    for run in runs:
        _checked_capture(run, stats["scans"], CAPTURES[layout])
        if run["first_scan"] <= last or (not last and run["first_scan"] != 1):
            raise ValueError("unordered capture boundaries")
        last = run["first_scan"]
    privacy = data.get("privacy")
    if not isinstance(privacy, dict) or any(
        type(privacy.get(k)) is not bool for k in PRIVACIES[layout]
    ):
        raise ValueError("invalid privacy settings")
    if (
        not isinstance(data.get("processing"), dict)
        or not set(SOFTWARE) <= data["processing"].keys()
    ):
        raise ValueError("missing processing provenance")
    process = data["processing"]
    _check_software(process)
    if process.get("operation") not in ("reconcile", "package", "export", "historical"):
        raise ValueError("invalid processing operation")
    return data


def verify(root: Path) -> Manifest:
    """Verify the inventory and recount the observations using Enodia's readers."""
    data = info(root)
    roles = {}
    for name, item in data["files"].items():
        if _stamp(root / name, item["role"]) != item:
            raise ValueError(f"{name}: size or SHA-256 mismatch")
        roles[name] = item["role"]
    for child in root.iterdir():
        if child.name == "__pycache__" and child.is_dir() and not child.is_symlink():
            continue
        if child.name != MANIFEST and child.name not in roles:
            raise ValueError(f"unlisted dataset member {child.name!r}")
    keys = CAPTURES[data["schema_version"]]
    summary, recorded = _describe(_inputs(root, roles), keys)
    if data["summary"] != summary:
        raise ValueError("summary does not match the inputs")
    if _said(recorded, keys) and data["captures"] != recorded:
        raise ValueError("capture provenance does not match the log")
    return data


@contextmanager
def _staged(out: Path) -> Iterator[Path]:
    """Build privately beside the target. Even an existing empty directory wins."""
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() or out.is_symlink():
        raise ValueError(f"{out} already exists, choose a new --out directory")
    with TemporaryDirectory(dir=out.parent, prefix=".enodia-") as scratch:
        work = Path(scratch) / "dataset"
        work.mkdir(mode=0o700)
        yield work
        verify(work)
        out.mkdir(mode=0o700)
        try:
            work.replace(out)
        except OSError:
            out.rmdir()
            raise


def _finish(work: Path, roles: dict[str, str], **fields: Any) -> None:
    manifest, readme = describe(work, roles, **fields)
    (work / README).write_text(readme, encoding="utf-8")
    (work / MANIFEST).write_text(manifest, encoding="utf-8")


def _build(work: Path, roles: dict[str, str], pace: str) -> None:
    inputs = _inputs(work, roles)
    if "notebook" not in inputs:
        raise ValueError("--dataset-build needs a notebook")
    result = reconcile(
        inputs["log"],
        inputs["notebook"],
        by_movement=pace == "movement",
        streets=read_streets(inputs["streets"]) if "streets" in inputs else None,
    )
    count, _ = add_outing(work / "map.jsonl", result)
    if not count:
        raise ValueError("no scans between crossings, cannot build a map")
    (work / "map.jsonl.lock").unlink(missing_ok=True)
    (work / "report.txt").write_text(format_report(result, with_scans=True) + "\n", "utf-8")
    roles.update({"map.jsonl": "map", "report.txt": "report"})


def numbers(version: str) -> tuple[int, ...]:
    """A version as what it is told from an earlier one by: 1.10.0 is later than 1.9.0."""
    return tuple(map(int, version.split(".")))


def newer(version: str, previous: str) -> bool:
    return numbers(version) > numbers(previous)


def create(
    source: Path,
    out: Path,
    *,
    notebook: Path | None = None,
    gps: Path | None = None,
    streets: Path | None = None,
    outing: str | None = None,
    dataset_id: str | None = None,
    version: str | None = None,
    build: bool = False,
    pace: str = "clock",
) -> None:
    """Package one log or make a new revision from a verified dataset's inputs."""
    inputs = {"log": source}
    parent = None
    captures = None
    notebook_source = None
    privacy = {
        "pseudonymized": False,
        "places_kept": True,
        "time_kept": True,
        "equipment_kept": True,
    }
    if source.is_dir():
        old = verify(source)
        if source.resolve() in out.resolve().parents:
            raise ValueError("put the revision outside its parent dataset")
        if outing is not None or dataset_id is not None:
            raise ValueError("a revision keeps its parent's ID and outing")
        dataset_id = old["dataset_id"]
        if version is None:
            raise ValueError("specify a newer --dataset-version for this revision")
        _identity(dataset_id, version)
        if not newer(version, old["dataset_version"]):
            raise ValueError("a revision needs a strictly newer --dataset-version")
        inputs = _inputs(source, {k: v["role"] for k, v in old["files"].items()})
        parent = old["manifest_sha256"]
        # In the layout of now, whichever the parent is in: what that did not have of a
        # recording is not known, unless the log says it, and then `describe` goes by the log.
        captures = [
            {"first_scan": run["first_scan"], **{key: run.get(key) for key in CAPTURE}}
            for run in old["captures"]
        ]
        privacy = old["privacy"].copy()
        # A copy made to share in the first layout had none of the equipment.
        privacy.setdefault("equipment_kept", not privacy["pseudonymized"])
        notebook_source = old.get("notebook_source")
    if notebook is not None:
        inputs["notebook"] = notebook
        notebook_source = "provided"
        privacy["places_kept"] = True
    if gps is not None:
        inputs["gps"] = gps
        privacy["places_kept"] = True
        privacy["time_kept"] = True
    if streets is not None:
        inputs["streets"] = streets
        privacy["places_kept"] = True
    with _staged(out) as work:
        roles = {}
        for role, path in inputs.items():
            if not path.is_file() or path.is_symlink():
                raise ValueError(f"{path}: expected a regular {role} file")
            target = work / INPUTS[role]
            shutil.copyfile(path, target)
            roles[target.name] = role
        log = work / INPUTS["log"]
        _select(log, outing)
        if dataset_id is None:
            dataset_id = "outing-" + _stamp(log, "log")["sha256"][:16]
        if build:
            _build(work, roles, pace)
        _finish(
            work,
            roles,
            dataset_id=dataset_id,
            version=version if version is not None else "1.0.0",
            parent=parent,
            captures=captures,
            notebook_source=notebook_source,
            privacy=privacy,
            processing={
                **software(),
                "operation": "reconcile" if build else "package",
                "pace": pace if build else None,
                "gps_for_placement": False,
            },
        )


def _public_sessions(
    runs: list[dict[str, Any]], names: Names | None = None
) -> list[dict[str, Any]]:
    """Carry only numeric release numbers, scan boundaries and sweep choices.

    And with `names`, which are those of an export asked to keep the equipment, what each
    recording was made with, as the log of that export has it (`public_capture`).
    """
    public = []
    for original in runs:
        row: dict[str, Any] = dict.fromkeys(CAPTURE)
        row["first_scan"] = original["first_scan"]
        if names is not None:
            row |= public_capture(names, original)
        row["sweep"] = original["sweep"]
        for field in ("enodia_version", "ifpeek_version"):
            value = original[field]
            row[field] = value if value is not None and VERSION.fullmatch(value) else None
        public.append(row)
    return public


def export(
    source: Path,
    out: Path,
    key: bytes,
    *,
    keep_places: bool = False,
    keep_time: bool = False,
    keep_equipment: bool = False,
) -> tuple[tuple[str, int], ...]:
    """A fresh identity and a fresh inventory, built only from pseudonymized data.

    Returns the names that went in and are still in what came out, for a person
    to look at. They are no reason to refuse, as `survivors` explains: the two
    letters of a neighbour's network are in every line of the log, and a walk
    past it could never be exported.
    """
    old = verify(source)
    if source.resolve() in out.resolve().parents:
        raise ValueError("put the export outside the source dataset")
    inputs = _inputs(source, {k: v["role"] for k, v in old["files"].items()})
    with _staged(out) as work:
        log = work / INPUTS["log"]
        roles = {log.name: "log"}
        if "notebook" in inputs:
            done = export_outing(
                inputs["log"],
                inputs["notebook"],
                work.parent / "public",
                key,
                keep_places=keep_places,
                keep_time=keep_time,
                keep_equipment=keep_equipment,
            )
            left = done.survived
            done.log.replace(log)
            done.notebook.replace(work / INPUTS["notebook"])
            roles[INPUTS["notebook"]] = "notebook"
        else:
            records = records_for_outing(read_log(inputs["log"]))
            began = earliest(records, []).replace(microsecond=0)
            rows, _, _, _ = export_log(
                records,
                Names(key=key),
                Shift(began, keep_time=keep_time),
                "remove",
                keep_equipment,
            )
            text = "\n".join(rows) + "\n"
            left = survivors(what_went_in(inputs["log"], None, "remove"), text)
            log.write_text(text, "utf-8")
        public_id = "outing-" + _stamp(log, "log")["sha256"][:16]
        _finish(
            work,
            roles,
            dataset_id=public_id,
            version=old["dataset_version"],
            captures=_public_sessions(old["captures"], Names(key=key) if keep_equipment else None),
            processing={
                **software(),
                "operation": "export",
                "pace": None,
                "gps_for_placement": False,
            },
            notebook_source=old.get("notebook_source") if "notebook" in inputs else None,
            privacy={
                "pseudonymized": True,
                "places_kept": keep_places and "notebook" in inputs,
                "time_kept": keep_time,
                "equipment_kept": keep_equipment,
            },
        )
    return left


def directories(root: Path) -> Iterator[Path]:
    """A collection is a directory of datasets. Never follow a directory symlink."""
    if root.is_symlink() or not root.is_dir():
        raise ValueError(f"{root}: expected a directory")
    if _has_manifest(root):
        yield root
        return
    for path in sorted(root.iterdir()):
        if os.path.isdir(path) and not path.is_symlink() and _has_manifest(path):
            yield path


def _has_manifest(folder: Path) -> bool:
    """Whether there is a manifest in a folder, or none in one that is not ours to look into.

    To `Path.exists` that is an error up to Python 3.13, and one such folder, as there always
    is in /tmp, had `--dataset-list` stop at it with the rest still to be listed.
    """
    return os.path.exists(folder / MANIFEST)


def shelved(folder: Path) -> Iterator[Path]:
    """The datasets that somebody has in a folder: the folder itself or the ones directly in it,
    and the ones in its `datasets/` and its `samples/`."""
    yield from directories(folder)
    for shelf in (folder / name for name in SHELVES):
        # One that is a dataset itself is directly in the folder, and has been told already.
        if shelf.is_dir() and not shelf.is_symlink() and not _has_manifest(shelf):
            yield from directories(shelf)


# --- Whose a file is -----------------------------------------------------------


@dataclass(frozen=True)
class Revision:
    """A version of a dataset that is at hand, by its manifest, which is all that is read of it."""

    folder: Path
    manifest: Manifest

    @property
    def dataset(self) -> str:
        return self.manifest["dataset_id"]

    @property
    def version(self) -> str:
        return self.manifest["dataset_version"]

    @cached_property
    def _named(self) -> dict[str, str]:
        return {item["sha256"]: name for name, item in self.manifest["files"].items()}

    def file_of(self, sha256: str | None) -> Path | None:
        """Where it has the file of that SHA-256, or None where it has no such file."""
        name = None if sha256 is None else self._named.get(sha256)
        return None if name is None else self.folder / name

    def has_a(self, role: str) -> bool:
        """Whether it has a file of that role: a log, a notebook, streets or the track of a GPS."""
        return any(item["role"] == role for item in self.manifest["files"].values())


class Datasets:
    """The datasets at hand, for a file to be known as one of theirs by its SHA-256.

    A map says what each file was that its walks came from, to the last bit, and of which
    dataset it says nothing: a walk that is packaged again is the same walk, and with the
    version in it its map would be another one. So it is looked up from the other end. Every
    manifest has the SHA-256 of all of its files, and no more than the manifests is read.

    They are looked for in some folders, as `--dataset-list` does in the one that somebody is
    in (`shelved`), and beside one of those that is itself a dataset, since the versions of one
    are kept side by side.
    """

    def __init__(self, folders: Iterable[str | Path] = ()) -> None:
        self.found: list[Revision] = []
        # What is not right of them, and what it is that is wrong with it: a manifest, and then
        # its dataset is none of those found, or a file that is not what its manifest says.
        self.wrong: dict[Path, str] = {}
        seen = set()
        for folder in folders:
            for path in _around(Path(folder).resolve()):
                if path not in seen:
                    seen.add(path)
                    self._read(path)

    def _read(self, path: Path) -> None:
        manifest = path / MANIFEST
        try:
            if manifest.stat().st_size <= LONGEST_MANIFEST:
                self.found.append(Revision(path, info(path)))
        except (OSError, ValueError) as exc:
            if _meant_as_one(manifest):
                self.wrong[manifest] = f"{exc}. So nothing is said to be of that dataset"

    def holding(self, sha256: str | None) -> Path | None:
        """The file of that SHA-256 out of one of them, read to see that it still is, or None."""
        for path in (one.file_of(sha256) for one in self.found):
            if path is None:
                continue
            with suppress(OSError, ValueError):  # one that is gone, or is no regular file now
                if _stamp(path, "")["sha256"] == sha256:
                    return path
            self.wrong[path] = "not the file that the manifest beside it says"
        return None


def _around(folder: Path) -> Iterator[Path]:
    """The datasets of a folder and, of one that is a dataset, the ones beside it. None of a
    folder that cannot be listed."""
    with suppress(OSError):
        yield from shelved(folder)
        if _has_manifest(folder):
            yield from directories(folder.parent)


def _meant_as_one(manifest: Path) -> bool:
    """Whether a file with the name of a manifest was ever that of a dataset. Many programs have
    one of that name, and that it is not one of these is no news to anybody."""
    try:
        return os.path.isfile(manifest) and b'"dataset_id"' in manifest.read_bytes()
    except OSError:
        return False
