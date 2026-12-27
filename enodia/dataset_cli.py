"""The dataset commands use the same log, notebook and export options as a walk."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from enodia import dataset
from enodia.anonymize import equipment_kept, format_survivors, key_path, read_key
from enodia.netlog import shown


def add_arguments(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("versioned datasets")
    commands = group.add_mutually_exclusive_group()
    commands.add_argument(
        "--dataset-create",
        nargs="+",
        metavar="INPUT",
        help="package LOG [NOTEBOOK] or revise DATASET [NOTEBOOK] into a new --out directory. "
        "--gps stores a reference track. --streets stores street geometry",
    )
    commands.add_argument("--dataset-info", metavar="DATASET", help="print its manifest as JSON")
    commands.add_argument(
        "--dataset-verify", metavar="DATASET", help="check SHA-256 hashes and recount the inputs"
    )
    commands.add_argument(
        "--dataset-export",
        metavar="DATASET",
        help="make a pseudonymized copy in --out without GPS, source identity or derived files",
    )
    commands.add_argument(
        "--dataset-list",
        metavar="DIRECTORY",
        nargs="?",
        const="",
        help="list a directory of datasets (default: here and in datasets/ and samples/)",
    )
    group.add_argument("--dataset-id", metavar="ID", help="stable ID for a new dataset")
    group.add_argument(
        "--dataset-version",
        metavar="X.Y.Z",
        help="revision, starting at 1.0.0, strictly increasing when revising a dataset",
    )
    group.add_argument(
        "--dataset-build",
        action="store_true",
        help="also generate a fingerprint map and a report from the notebook using --pace",
    )


def _allowed(parser: argparse.ArgumentParser, args: argparse.Namespace, command: str) -> None:
    # This parser also drives the menu, the live receiver and the map commands.
    # A second command must never be silently swallowed by a dataset command.
    allowed = {command}
    if command == "dataset_create":
        allowed.update(
            ("out", "dataset_id", "dataset_version", "dataset_build", "gps", "streets", "outing")
        )
        if args.dataset_build:
            allowed.add("pace")
        if len(args.dataset_create) > 2:
            parser.error("--dataset-create expects LOG or DATASET and optionally a NOTEBOOK")
    if command == "dataset_export":
        allowed.update(("out", "key_file", "keep_time", "keep_places", "keep_equipment"))
    if "out" in allowed and not args.out:
        parser.error("choose a new directory with --out")
    # By the name it was typed with: `--no-fresh` is kept as `fresh`.
    flags = {one.dest: one.option_strings[-1] for one in parser._actions if one.option_strings}
    for name, value in vars(args).items():
        if name not in allowed and value != parser.get_default(name):
            parser.error(f"{flags[name]} does not apply to this dataset command")


def _listing(directory: str) -> int:
    roots = [Path(directory)]
    if not directory:
        roots.extend(
            path
            for path in (Path("datasets"), Path("samples"))
            if path.is_dir() and not path.is_symlink() and not (path / dataset.MANIFEST).exists()
        )
    print("DATASET\tVERSION\tSCANS\tAPs\tGPS\tCAPTURE\tPROCESSING\tDIRECTORY")
    status = 0
    for path in (p for root in roots for p in dataset.directories(root)):
        try:
            data = dataset.info(path)
        except (OSError, ValueError) as exc:
            print(f"error: {shown(str(path))}: {shown(str(exc))}", file=sys.stderr)
            status = 1
            continue
        stats = data["summary"]
        versions = ",".join(run["enodia_version"] or "?" for run in data["captures"])
        processed = data["processing"]["enodia_version"] or "?"
        print(
            f"{data['dataset_id']}\t{data['dataset_version']}\t{stats['scans']}\t"
            f"{stats['access_points']}\t{'yes' if stats['gps_fixes'] else 'no'}\t"
            f"{versions}\t{processed}\t{shown(str(path))}"
        )
    return status


def run(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int | None:
    commands = (
        "dataset_create",
        "dataset_export",
        "dataset_list",
        "dataset_info",
        "dataset_verify",
    )
    command = next((name for name in commands if getattr(args, name) is not None), None)
    if command is None:
        if args.dataset_id is not None or args.dataset_version is not None or args.dataset_build:
            parser.error(
                "--dataset-id, --dataset-version and --dataset-build need --dataset-create"
            )
        return None
    _allowed(parser, args, command)
    try:
        if command == "dataset_list":
            return _listing(args.dataset_list)
        if command == "dataset_info":
            print(json.dumps(dataset.info(Path(args.dataset_info)), indent=2))
            return 0
        if command == "dataset_verify":
            target = Path(args.dataset_verify)
            data = dataset.verify(target)
            print(f"OK {data['dataset_id']} {data['dataset_version']} · {len(data['files'])} files")
            return 0
        target = Path(args.out)
        if command == "dataset_export":
            source = Path(args.dataset_export)
            secret = Path(args.key_file) if args.key_file is not None else key_path()
            if (
                source.resolve() in secret.resolve().parents
                or target.resolve() in secret.resolve().parents
            ):
                raise ValueError("keep the pseudonym key outside the datasets")
            key, note = read_key(secret)
            if note:
                print(note, file=sys.stderr)
            left = dataset.export(
                source,
                target,
                key,
                keep_time=args.keep_time,
                keep_places=args.keep_places,
                keep_equipment=args.keep_equipment,
            )
            print("GPS, streets and derived files omitted. Review before sharing.")
            if args.keep_equipment:
                described = sum(
                    run["radios"] is not None or run["wifi_cards"] is not None
                    for run in dataset.info(target)["captures"]
                )
                print(equipment_kept(described))
            if left:
                print("\n".join(format_survivors(left)) + "\n")
        else:
            source, *notes = map(Path, args.dataset_create)
            dataset.create(
                source,
                target,
                notebook=notes[0] if notes else None,
                gps=Path(args.gps) if args.gps else None,
                streets=Path(args.streets) if args.streets else None,
                dataset_id=args.dataset_id,
                version=args.dataset_version,
                outing=args.outing,
                build=args.dataset_build,
                pace=args.pace or "clock",
            )
        print(f"Wrote {shown(str(target))}")
        return 0
    except BrokenPipeError:  # of whoever reads this: `cli.main` sees to it
        raise
    except (OSError, ValueError, OverflowError, RecursionError) as exc:
        print(f"error: {shown(str(exc))}", file=sys.stderr)
        return 1
