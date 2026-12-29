"""Render shared Enodia map data as pages and in-place updates for Android WebView."""

from __future__ import annotations

from enodia.draw import Frame, live_map, mapped_places
from enodia.usecases.guidance import GuidanceSession, GuidanceUpdate


class AndroidMapView:
    """Translate guidance state to the shared SVG renderer's WebView contract."""

    def __init__(self, session: GuidanceSession) -> None:
        self.session = session
        self.frame = Frame.around(mapped_places(session.known) or [(0.0, 0.0)])

    def page(self) -> str:
        return live_map(
            self.session.known,
            None,
            (),
            self.session.status,
            self.session.streets,
            None,
            routes=self.session.routes,
            fixed_frame=self.frame,
        )

    def update(self, result: GuidanceUpdate, *, position_only: bool = True) -> str:
        return live_map(
            self.session.known,
            result.estimate,
            result.trail,
            result.message,
            self.session.streets,
            None,
            routes=self.session.routes,
            position_state=result.state,
            fixed_frame=self.frame,
            position_only=position_only,
        )


def map_page(picture: str) -> str:
    return (
        '<!doctype html><meta name="viewport" content="width=device-width, initial-scale=1">'
        "<style>body{margin:0}svg{display:block;width:100%;height:auto}</style>" + picture
    )
