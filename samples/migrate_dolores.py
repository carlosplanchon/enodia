"""Write the manifests of the three published outings from their files, entirely offline.

A manifest covers every file of its folder, the scripts, the results and the README
with them, so a change to any of those is a new version of that outing. Raise its
number in `OUTINGS` and run this: it writes the new manifest, with the digest of the
one before it, and puts the new version at the top of the README. Run it with nothing
changed and it only checks. It will not bless a changed file under the version that
file was not in.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from enodia import dataset

HERE = Path(__file__).resolve().parent
SNAPSHOT = "78b71626ea25426b0167b7cb44add86a8da40f80"
# The folder, the day, the version of its files, and what its notes say of the walk
# and of the map: they document the sweep and the pace but not a build ID.
OUTINGS = (
    ("dolores", "20260922", "1.0.3", "all", None, "button", "movement"),
    ("dolores_busy", "20261203", "1.0.3", "busy", 1, "button", "movement"),
    ("dolores_gps", "20261223", "1.0.6", "busy", None, "gps", "clock"),
)


def role(name: str) -> str:
    if name.endswith(".py"):
        return "script"
    for suffix, kind in (
        ("-outing.jsonl", "log"),
        ("-notebook.txt", "notebook"),
        ("-map.jsonl", "map"),
        ("-report.txt", "report"),
        ("-track.jsonl", "gps"),
        ("-streets.jsonl", "streets"),
    ):
        if name.endswith(suffix):
            return kind
    return "result"


def written_by_hand(readme: Path) -> str:
    """The README without the header an earlier run put under its title."""
    page = readme.read_text("utf-8")
    if "\n## Dataset " not in page:
        return page
    _, end, description = page.partition(
        "Run `enodia --dataset-verify .` in this directory to check its files.\n"
    )
    if not end:
        raise ValueError(f"{readme}: incomplete dataset header")
    return page.splitlines()[0] + "\n" + description


def migrate() -> None:
    streets = HERE / "dolores" / "dolores-streets.jsonl"
    geometry = hashlib.sha256(streets.read_bytes()).hexdigest()
    for folder, date, version, sweep, interval, notes, pace in OUTINGS:
        root = HERE / folder
        manifest = root / dataset.MANIFEST
        readme = root / dataset.README
        before = dataset.info(root) if manifest.exists() else None
        fresh = before is None or dataset.newer(version, before["dataset_version"])
        parent = before and before["manifest_sha256" if fresh else "parent_sha256"]
        roles = {
            file.name: role(file.name)
            for file in root.iterdir()
            if file.is_file() and file not in (manifest, readme)
        }
        text, page = dataset.describe(
            root,
            roles,
            dataset_id=f"dolores-{date}-01",
            version=version,
            captures=[
                {
                    **dict.fromkeys(dataset.CAPTURE),
                    "first_scan": 1,
                    "sweep": sweep,
                    "requested_interval_s": interval,
                }
            ],
            processing={
                **dict.fromkeys(dataset.SOFTWARE),
                "operation": "historical",
                "pace": pace,
                "gps_for_placement": False,
                "streets_dataset": "dolores-20260922-01",
                "streets_sha256": geometry,
            },
            privacy={
                "pseudonymized": True,
                "pseudonym_group": "dolores",
                "places_kept": True,
                "time_kept": True,
                "equipment_kept": False,
            },
            notebook_source=notes,
            parent=parent,
            source_commit=SNAPSHOT,
            original=written_by_hand(readme),
        )
        if fresh:
            readme.write_text(page, "utf-8")
            manifest.write_text(text, "utf-8")
        elif text != manifest.read_text("utf-8") or page != readme.read_text("utf-8"):
            raise ValueError(f"{root}: changed since {version}, raise its version in OUTINGS")
        print(dataset.verify(root)["dataset_id"], version)


if __name__ == "__main__":
    migrate()
