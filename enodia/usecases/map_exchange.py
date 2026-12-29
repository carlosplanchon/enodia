"""Portable packages for maps as Enodia stores them today.

The package carries the current fingerprint map and source walk files verbatim. It
does not require a telemetry schema: optional files and fields already present in a
walk travel with it, and later versions can add a conversion layer around this API.
"""

from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import zipfile
from pathlib import Path, PurePosixPath
from uuid import uuid4

from enodia.fingerprint import outing_token, read_map, read_sources, write_map
from enodia.system import data_dir
from enodia.usecases.map_library import MapLibrary

FORMAT = "enodia-map"
VERSION = 1


def export_map(data: str | Path, key: str, target: str | Path) -> Path:
    """Write one saved map and its current source data to a portable ZIP package."""
    root, output = Path(data), Path(target)
    library = MapLibrary(root)
    saved = library.get(key)
    map_file = root / "fingerprints.jsonl"
    raw_lines = map_file.read_text(encoding="utf-8").splitlines()
    selected_lines = []
    for line in raw_lines:
        try:
            fields = json.loads(line)
        except json.JSONDecodeError:
            continue
        source_walk = str(fields.get("outing") or "")
        if source_walk in saved.walks or outing_token(source_walk) in saved.walks:
            selected_lines.append(line)
    if not selected_lines:
        raise ValueError("El mapa no contiene firmas Wi-Fi exportables.")

    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "manifest.json",
            json.dumps(
                {"format": FORMAT, "version": VERSION, "name": saved.name, "walks": saved.walks},
                ensure_ascii=False,
            ),
        )
        archive.writestr("fingerprints.jsonl", "\n".join(selected_lines) + "\n")
        for walk in saved.walks:
            source = root / "walks" / walk
            if not source.is_dir():
                raise ValueError(f"Faltan los datos del recorrido {walk}.")
            for path in source.rglob("*"):
                if path.is_file():
                    member = Path("walks") / walk / path.relative_to(source)
                    archive.write(path, member.as_posix())
    return output


def import_map(data: str | Path, source: str | Path) -> str:
    """Import one package into the local map library and return its new map key."""
    root, package = Path(data), Path(source)
    with zipfile.ZipFile(package) as archive:
        names = archive.namelist()
        unsafe = any(
            PurePosixPath(name).is_absolute() or ".." in PurePosixPath(name).parts for name in names
        )
        if unsafe:
            raise ValueError("El paquete contiene una ruta inválida.")
        try:
            manifest = json.loads(archive.read("manifest.json"))
            if manifest["format"] != FORMAT or manifest["version"] != VERSION:
                raise ValueError("La versión de este paquete de mapa no es compatible.")
            raw_walks = manifest["walks"]
            if not isinstance(raw_walks, list) or any(
                not isinstance(walk, str)
                or not walk
                or PurePosixPath(walk).is_absolute()
                or len(PurePosixPath(walk).parts) != 1
                or walk in {".", ".."}
                for walk in raw_walks
            ):
                raise ValueError("El paquete no contiene recorridos válidos.")
            walks = tuple(dict.fromkeys(raw_walks))
            if not walks:
                raise ValueError("El paquete no contiene recorridos válidos.")
            incoming = archive.read("fingerprints.jsonl")
            if not incoming.strip():
                raise ValueError("El paquete no contiene firmas Wi-Fi.")
        except (KeyError, json.JSONDecodeError, UnicodeDecodeError) as malformed:
            raise ValueError("El paquete de mapa está incompleto o dañado.") from malformed

        with tempfile.TemporaryDirectory(prefix="enodia-map-") as temporary:
            staging = Path(temporary)
            for name in names:
                if name != "manifest.json" and name != "fingerprints.jsonl":
                    archive.extract(name, staging)
            staged_map = staging / "fingerprints.jsonl"
            staged_map.write_bytes(incoming)
            imported_fingerprints = read_map(staged_map)
            imported_sources = read_sources(staged_map).values()
            if not imported_fingerprints:
                raise ValueError("El paquete no contiene firmas Wi-Fi válidas.")
            for walk in walks:
                relative = Path("walks") / walk
                staged = staging / relative
                if not staged.is_dir():
                    raise ValueError(f"Faltan datos del recorrido {walk} en el paquete.")
                destination = root / relative
                if destination.exists():
                    # Importing the same package twice is harmless; conflicting source
                    # data under one walk id must be resolved by its owner.
                    for item in staged.rglob("*"):
                        if item.is_file():
                            other = destination / item.relative_to(staged)
                            if not other.is_file() or item.read_bytes() != other.read_bytes():
                                raise ValueError(f"El recorrido {walk} ya existe con otros datos.")
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copytree(staged, destination)

        fingerprints_file = root / "fingerprints.jsonl"
        fingerprints_file.parent.mkdir(parents=True, exist_ok=True)
        write_map(fingerprints_file, imported_fingerprints, sources=imported_sources)

    key = "shared-" + uuid4().hex[:16]
    maps = root / "maps"
    maps.mkdir(parents=True, exist_ok=True)
    record = maps / f"{key}.json"
    record.write_text(
        json.dumps(
            {"name": str(manifest.get("name") or "Mapa compartido"), "walks": walks},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return key


def main() -> int:
    """List, export and import saved maps on Linux installations."""
    parser = argparse.ArgumentParser(prog="enodia-map", description="Share Enodia maps.")
    subcommands = parser.add_subparsers(dest="action", required=True)
    subcommands.add_parser("list", help="list maps available to export")
    export = subcommands.add_parser("export", help="write a portable map package")
    export.add_argument("map_id")
    export.add_argument("destination", type=Path)
    imported = subcommands.add_parser("import", help="add a shared package to this device")
    imported.add_argument("source", type=Path)
    args = parser.parse_args()
    root = data_dir()
    if args.action == "list":
        print(MapLibrary(root).list())
    elif args.action == "export":
        print(export_map(root, args.map_id, args.destination))
    else:
        print(import_map(root, args.source))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
