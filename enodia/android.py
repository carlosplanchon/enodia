"""Chaquopy bridge that composes Android adapters, use cases and presentation."""

from __future__ import annotations

from pathlib import Path

from enodia.adapters.android_wifi import AndroidWifi
from enodia.presentation.android_map import AndroidMapView, map_page
from enodia.usecases.guidance import GuidanceSession
from enodia.usecases.map_capture import MapCaptureSession
from enodia.usecases.map_capture import pending_walk as find_pending
from enodia.usecases.map_capture import retry_map as retry_capture
from enodia.usecases.map_library import MapLibrary


def _software_info() -> dict[str, object]:
    from enodia import __version__

    return {"enodia_version": __version__, "git_commit": None, "git_dirty": None}


class Capture:
    """Compose Android scan translation with the platform-neutral map-capture use case."""

    def __init__(self, data: str, started_us: int) -> None:
        self.wifi = AndroidWifi(started_us)
        self.session = MapCaptureSession(data, started_us)
        self.cycle = 0

    @property
    def walk(self) -> Path:
        return self.session.walk

    def observe(self, payload: str, now_us: int, wall_ms: int) -> int:
        scan = self.wifi.observe(payload, now_us, wall_ms, self.cycle + 1)
        if scan is None:
            return 0
        recorded = self.session.observe(scan)
        if recorded:
            self.cycle += 1
        return recorded

    def gps(
        self, lat: float, lon: float, accuracy: float, fixed_us: int, now_us: int, wall_ms: int
    ) -> bool:
        return self.session.gps(lat, lon, accuracy, fixed_us, now_us, wall_ms)

    def finish(self) -> str:
        output = self.session.finish(software_info=_software_info())
        return map_page(output.read_text(encoding="utf-8"))


class Guide:
    """Compose Android scan translation with the platform-neutral guidance use case."""

    def __init__(self, data: str, started_us: int, map_id: str | None = None) -> None:
        self.wifi = AndroidWifi(started_us)
        self.session = GuidanceSession(MapLibrary(Path(data)), started_us, map_id)
        self.view = AndroidMapView(self.session)
        self.status = self.session.status

    def preview(self) -> str:
        return self.view.page()

    def observe(
        self, payload: str, now_us: int, wall_ms: int, position_only: bool = False
    ) -> str | None:
        scan = self.wifi.observe(payload, now_us, wall_ms, 1)
        if scan is None:
            return None
        result = self.session.observe(scan)
        if result is None:
            return None
        self.status = self.session.status
        return self.view.update(result, position_only=position_only)


def pending_walk(data: str) -> Path | None:
    return find_pending(data)


def retry_map(data: str) -> str:
    output = retry_capture(data, software_info=_software_info())
    return map_page(output.read_text(encoding="utf-8"))
