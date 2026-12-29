"""Translate Android WifiManager scan results into Enodia log observations."""

from __future__ import annotations

import json
from datetime import datetime

from enodia.netlog import SCAN_EVENT, LogRecord, address, network_from_json


def _moment(wall_ms: int, now_us: int, heard_us: int) -> datetime:
    return datetime.fromtimestamp(wall_ms / 1_000 - (now_us - heard_us) / 1_000_000).astimezone()


def _security(capabilities: str) -> str | None:
    tags = capabilities.upper()
    if "EAP" in tags:
        return "8021x"
    if "PSK" in tags or "SAE" in tags:
        return "psk"
    if "WEP" in tags:
        return "wep"
    if any(tag in tags for tag in ("OWE", "WPA", "RSN", "WAPI", "DPP")):
        return "secured"
    return "open" if "[ESS]" in tags else None


class AndroidWifi:
    """Normalize Android's cached scan rows and reject unchanged AP timestamps."""

    def __init__(self, started_us: int) -> None:
        self.latest = started_us
        self.last_scan: LogRecord | None = None

    def snapshot(self) -> str:
        from enodia.netlog import network_to_json

        scan = self.last_scan
        return json.dumps(
            {
                "timestamp": self.latest,
                "networks": [network_to_json(one) for one in scan.networks] if scan else [],
            },
            ensure_ascii=False,
        )

    def observe(self, payload: str, now_us: int, wall_ms: int, cycle: int) -> LogRecord | None:
        changed: dict[str, dict[str, object]] = {}
        for row in json.loads(payload):
            bssid = address(row.get("bssid"))
            heard = row.get("timestamp")
            if not bssid or type(heard) is not int or not self.latest < heard <= now_us:
                continue
            if bssid not in changed or heard > changed[bssid]["timestamp"]:
                changed[bssid] = row
        if not changed:
            return None
        self.latest = max(int(row["timestamp"]) for row in changed.values())
        self.last_scan = LogRecord(
            SCAN_EVENT,
            time=_moment(wall_ms, now_us, self.latest),
            boottime=self.latest / 1_000_000,
            cycle=cycle,
            interface="android",
            # Android reports APs heard but does not certify sweep coverage.
            swept=None,
            networks=[
                network_from_json(
                    {
                        "ssid": row.get("ssid"),
                        "bssid": bssid,
                        "frequency": row.get("frequency"),
                        "signal_dbm": row.get("rssi"),
                        "security": _security(str(row.get("capabilities") or "")),
                        "connected": row.get("connected") is True,
                        "seen_ms_ago": (self.latest - int(row["timestamp"])) // 1_000,
                    }
                )
                for bssid, row in changed.items()
            ],
        )
        return self.last_scan
