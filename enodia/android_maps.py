"""Chaquopy map-library bridge; use cases live in `enodia.usecases.map_library`."""

from __future__ import annotations

from pathlib import Path

from enodia.draw import live_map
from enodia.presentation.android_map import map_page
from enodia.usecases.map_exchange import export_map, import_map
from enodia.usecases.map_library import MapLibrary
from enodia.usecases.map_library import list_maps as _list_maps
from enodia.usecases.map_library import map_networks as _map_networks
from enodia.usecases.map_library import merge_maps as _merge_maps


def list_maps(data: str) -> str:
    return _list_maps(data)


def merge_maps(data: str, keys: str, name: str) -> str:
    return _merge_maps(data, keys, name)


def map_networks(data: str, key: str) -> str:
    return _map_networks(data, key)


def open_map(data: str, key: str) -> str:
    root = Path(data)
    library = MapLibrary(root)
    saved = library.get(key)
    if len(saved.walks) == 1:
        path = root / "walks" / saved.walks[0] / "map.svg"
        return map_page(path.read_text(encoding="utf-8"))
    known, streets, routes = library.content(saved.walks)
    return live_map(known, None, (), saved.name, streets, None, routes=routes)


def export_saved_map(data: str, key: str, destination: str) -> str:
    return str(export_map(data, key, destination))


def import_saved_map(data: str, source: str) -> str:
    return import_map(data, source)
