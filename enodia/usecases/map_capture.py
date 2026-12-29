"""Record a walk and turn its Wi-Fi and GPS observations into an Enodia map."""

from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

from enodia.crossings import notebook_from_gps, notebook_text
from enodia.fingerprint import add_outing
from enodia.geocode import around, drawn_surroundings, post_overpass, surroundings_query
from enodia.geotag import read_gps
from enodia.netlog import LogRecord, NetworkLog, new_outing, number
from enodia.reconcile import reconcile
from enodia.streets import read_streets, write_streets
from enodia.track import GpsTrack


class MapCaptureSession:
    """Persist platform-neutral radio observations and GPS fixes for one walk."""

    def __init__(self, data: str | Path, started_us: int) -> None:
        self.root = Path(data)
        self.last_fix = started_us
        self.outing = new_outing()
        self.walk = self.root / "walks" / self.outing
        self.walk.mkdir(parents=True)
        self.log = NetworkLog(self.walk / "wifi.jsonl")
        self.log.outing = self.outing

    def observe(self, scan: LogRecord) -> int:
        """Save one new scan, preserving the source's observed timing and coverage."""
        if not scan.is_scan or not scan.networks:
            return 0
        self.log.write(replace(scan, outing=self.outing, boot_id=self.outing))
        return len(scan.networks)

    def gps(
        self,
        lat: float,
        lon: float,
        accuracy: float,
        fixed_us: int,
        now_us: int,
        wall_ms: int,
    ) -> bool:
        """Save a location fix from any host using the shared monotonic session clock."""
        latitude, longitude = number(lat, -90, 90), number(lon, -180, 180)
        if latitude is None or longitude is None or not self.last_fix < fixed_us <= now_us:
            return False
        fix = {
            "class": "TPV",
            "mode": 2,
            "lat": latitude,
            "lon": longitude,
            "eph": number(accuracy, 0),
            "time": _moment(wall_ms, now_us, fixed_us),
            "received": _moment(wall_ms, now_us, now_us),
            "received_boottime": now_us / 1_000_000,
            "boot_id": self.outing,
        }
        with (self.walk / "gps.jsonl").open("a", encoding="utf-8") as target:
            target.write(json.dumps(fix) + "\n")
        self.last_fix = fixed_us
        return True

    def finish(self, software_info: dict[str, Any] | None = None) -> Path:
        """Build and save the map for the recorded walk."""
        return build_map(self.root, self.walk, software_info=software_info)


def _moment(wall_ms: int, now_us: int, event_us: int) -> str:
    from datetime import datetime

    return (
        datetime.fromtimestamp(wall_ms / 1_000 - (now_us - event_us) / 1_000_000)
        .astimezone()
        .isoformat()
    )


def pending_walk(data: str | Path) -> Path | None:
    """The newest recorded walk whose map could not be finalized yet."""
    walks = (
        (wifi.stat().st_mtime, wifi.parent)
        for wifi in (Path(data) / "walks").glob("*/wifi.jsonl")
        if (wifi.parent / "gps.jsonl").is_file() and not (wifi.parent / "map.svg").is_file()
    )
    latest = max(walks, default=None)
    return None if latest is None else latest[1]


def retry_map(data: str | Path, software_info: dict[str, Any] | None = None) -> Path:
    walk = pending_walk(data)
    if walk is None:
        raise ValueError("No hay un recorrido pendiente con datos de Wi-Fi y GPS.")
    return build_map(Path(data), walk, software_info=software_info)


def build_map(root: Path, walk: Path, *, software_info: dict[str, Any] | None = None) -> Path:
    """Use Enodia's street, crossing and reconciliation components for a saved walk."""
    wifi, gps = walk / "wifi.jsonl", walk / "gps.jsonl"
    if not wifi.exists():
        raise ValueError("No se registraron observaciones Wi-Fi nuevas durante el recorrido.")
    fixes = read_gps(gps) if gps.exists() else []
    if len(fixes) < 2:
        raise ValueError("Se necesitan al menos dos posiciones GPS para construir el mapa.")

    geometry = walk / "streets.jsonl"
    if geometry.is_file():
        drawn = read_streets(geometry)
    else:
        bounds = around([(fix.lat, fix.lon) for fix in fixes])
        osm = post_overpass(surroundings_query(bounds), timeout=50, waits=(5,))
        drawn = drawn_surroundings(osm["elements"])
        if not drawn.roads:
            raise ValueError(
                "OpenStreetMap no devolvió calles con nombre en la zona del recorrido."
            )
        partial = geometry.with_suffix(".tmp")
        write_streets(partial, drawn)
        partial.replace(geometry)

    streets = replace(drawn, streets=drawn.roads)
    notebook = walk / "walk.notebook.txt"
    if not notebook.exists():
        found = notebook_from_gps(wifi, gps, streets)
        if len(found.crossed) < 2:
            raise ValueError(
                "El GPS y OpenStreetMap deben identificar al menos dos cruces con nombre."
            )
        partial = notebook.with_suffix(".tmp")
        partial.write_text(notebook_text(found.crossed), encoding="utf-8")
        partial.replace(notebook)
    result = reconcile(wifi, notebook, streets=streets, gps=GpsTrack(gps))
    if not result.placed:
        raise ValueError("No hubo observaciones Wi-Fi entre los cruces identificados.")

    add_outing(root / "fingerprints.jsonl", result, software_info=software_info)
    output = walk / "map.svg"
    partial = output.with_suffix(".tmp")
    from enodia.draw import svg_map

    picture = svg_map(result, drawn)
    if picture is None:
        raise ValueError("La reconciliación no dejó una ruta con coordenadas para dibujar.")
    partial.write_text(picture, encoding="utf-8")
    partial.replace(output)
    return output
