"""Application use cases for saved and combined Enodia maps."""

from __future__ import annotations

import json
from collections import defaultdict
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from enodia.fingerprint import Fingerprint, outing_token, read_map
from enodia.netlog import SeenNetwork, network_to_json, new_outing, read_log
from enodia.streets import Line, StreetMap, read_streets


@dataclass(frozen=True)
class SavedMap:
    key: str
    name: str
    walks: tuple[str, ...]
    date: float


class MapLibrary:
    """Read the map catalog and compose views from its source walks."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.fingerprints: dict[str, list[Fingerprint]] = defaultdict(list)
        for one in read_map(root / "fingerprints.jsonl"):
            token = outing_token(one.outing)
            if token:
                self.fingerprints[token].append(one)

        self.maps: dict[str, SavedMap] = {}
        for token, fingerprints in self.fingerprints.items():
            picture = root / "walks" / token / "map.svg"
            if picture.is_file():
                first = fingerprints[0]
                when = first.time or datetime.fromtimestamp(picture.stat().st_mtime).astimezone()
                label = f"{when:%d/%m/%Y %H:%M} · {first.place.name_from}"
                self.maps[token] = SavedMap(token, label, (token,), when.timestamp())

        walks = set(self.maps)
        for record in (root / "maps").glob("union-*.json"):
            with suppress(OSError, ValueError, TypeError, KeyError):
                fields = json.loads(record.read_text(encoding="utf-8"))
                sources = tuple(dict.fromkeys(fields["walks"]))
                if len(sources) > 1 and set(sources) <= walks:
                    self.maps[record.stem] = SavedMap(
                        record.stem, str(fields["name"]), sources, record.stat().st_mtime
                    )

    def get(self, key: str) -> SavedMap:
        if key not in self.maps:
            raise ValueError("El mapa guardado no está disponible.")
        return self.maps[key]

    def merge(self, keys: list[str], name: str) -> str:
        sources = tuple(dict.fromkeys(walk for key in keys for walk in self.get(key).walks))
        if len(sources) < 2:
            raise ValueError("Elegí mapas que incluyan al menos dos recorridos distintos.")
        for existing in self.maps.values():
            if set(existing.walks) == set(sources):
                return existing.key

        key = "union-" + new_outing()
        target = self.root / "maps" / (key + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        label = name.strip() or f"Mapa combinado · {len(sources)} recorridos"
        pending = target.with_suffix(".tmp")
        pending.write_text(json.dumps({"name": label, "walks": sources}), encoding="utf-8")
        pending.replace(target)
        return key

    def content(self, sources: tuple[str, ...]) -> tuple[list[Fingerprint], StreetMap, list[Line]]:
        fingerprints = [one for walk in sources for one in self.fingerprints[walk]]
        drawings = [read_streets(self.root / "walks" / walk / "streets.jsonl") for walk in sources]
        streets = StreetMap(
            roads=tuple(dict.fromkeys(road for drawn in drawings for road in drawn.roads)),
            buildings=tuple(
                dict.fromkeys(shape for drawn in drawings for shape in drawn.buildings)
            ),
            water=tuple(dict.fromkeys(shape for drawn in drawings for shape in drawn.water)),
            rivers=tuple(dict.fromkeys(shape for drawn in drawings for shape in drawn.rivers)),
            parks=tuple(dict.fromkeys(shape for drawn in drawings for shape in drawn.parks)),
        )
        routes = [
            tuple(
                place
                for one in self.fingerprints[walk]
                if (place := one.place.coordinates) is not None
            )
            for walk in sources
        ]
        return fingerprints, streets, routes

    def list(self) -> str:
        return json.dumps(
            [
                {"id": one.key, "name": one.name, "walks": len(one.walks)}
                for one in sorted(self.maps.values(), key=lambda one: one.date, reverse=True)
            ],
            ensure_ascii=False,
        )

    def networks(self, key: str) -> str:
        latest: dict[str, SeenNetwork] = {}
        scans = [
            scan
            for walk in self.get(key).walks
            for scan in read_log(self.root / "walks" / walk / "wifi.jsonl")
            if scan.is_scan and scan.time is not None
        ]
        for scan in sorted(scans, key=lambda one: one.time.timestamp() if one.time else 0):
            latest.update((network.key, network) for network in scan.networks if network.identified)
        return json.dumps(
            [network_to_json(network) for network in latest.values()], ensure_ascii=False
        )


def list_maps(data: str) -> str:
    return MapLibrary(Path(data)).list()


def merge_maps(data: str, keys: str, name: str) -> str:
    return MapLibrary(Path(data)).merge(json.loads(keys), name)


def map_networks(data: str, key: str) -> str:
    return MapLibrary(Path(data)).networks(key)
