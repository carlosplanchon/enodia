"""Guide a live session with the shared Enodia fingerprint matcher."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Literal

from enodia.fingerprint import InView, LiveRun, Location, Pace
from enodia.netlog import LogRecord
from enodia.usecases.map_library import MapLibrary


@dataclass(frozen=True)
class GuidanceUpdate:
    """One result of applying a new radio observation to a saved map."""

    estimate: Location | None
    state: Literal["here", "unsure", "lost"]
    message: str
    matching_networks: int
    observed_networks: int
    trail: tuple[tuple[float, float], ...]


class GuidanceSession:
    """Run the existing Enodia locator without owning a scanner or a user interface."""

    def __init__(self, library: MapLibrary, started_us: int, map_id: str | None = None) -> None:
        sources = library.get(map_id).walks if map_id else tuple(library.fingerprints)
        self.known, self.streets, self.routes = library.content(sources)
        if not self.known:
            raise ValueError("Primero generá un mapa con Mapear.")
        self.run = LiveRun(self.known, Pace.of(self.known))
        self._pending: deque[InView] = deque()
        self._now = started_us / 1_000_000
        self._recent: deque[tuple[float, float]] = deque(maxlen=12)
        self.steps = self.run.follow(iter(self._pending.popleft, None), lambda: self._now)
        self.status = "Esperando una lectura Wi-Fi"

    def observe(self, scan: LogRecord) -> GuidanceUpdate | None:
        """Process one new scan at its real monotonic time; no scan cadence is imposed."""
        if not scan.is_scan:
            raise ValueError("Guiarme necesita una observación Wi-Fi.")
        if scan.boottime is None:
            raise ValueError("La observación Wi-Fi no tiene tiempo monotónico.")
        self._now = scan.boottime
        self._pending.append(
            InView(
                scan.networks,
                scan.swept,
                scan.asked,
                None if scan.took_ms is None else scan.took_ms / 1_000,
                () if scan.interface is None else (scan.interface,),
            )
        )
        step = next(self.steps)
        estimate = step.shown or step.found
        common = len(self.run.mapped.intersection(one.key for one in scan.networks))
        state: Literal["here", "unsure", "lost"] = "lost"
        if estimate is None:
            said = (
                "Redes reconocidas, todavía sin posición"
                if common
                else "Sin coincidencia en el mapa"
            )
        else:
            place = estimate.place.coordinates
            if place is None:
                said = "Coincidencia con el mapa, sin coordenadas para el marcador"
            else:
                if step.found is not None and (not self._recent or self._recent[-1] != place):
                    self._recent.append(place)
                if step.found is None:
                    label = "Última posición estimada"
                elif step.shown is None or estimate.uncertain:
                    state, label = "unsure", "Posición aproximada"
                else:
                    state, label = "here", "Posición estimada por Wi-Fi"
                said = f"{label} · {estimate.place.describe()}"
        self.status = f"{said} · {common} de {len(scan.networks)} redes en el mapa"
        return GuidanceUpdate(
            estimate,
            state,
            said,
            common,
            len(scan.networks),
            tuple(self._recent),
        )
