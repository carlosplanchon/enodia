import json
from datetime import UTC, datetime

import pytest

from enodia import android, android_maps
from enodia.fingerprint import Fingerprint, Place, read_map, write_map
from enodia.geotag import read_gps
from enodia.netlog import NetworkLog, SeenNetwork, read_log
from enodia.usecases import map_capture
from enodia.usecases.map_exchange import export_map, import_map

WALL_MS = 1_800_000_000_000
START_US = 10_000_000


def access_point(index, heard):
    return {
        "bssid": f"02:00:00:00:00:{index:02x}",
        "ssid": f"Wi-Fi {index}",
        "timestamp": heard,
        "frequency": 2412,
        "rssi": -56,
        "capabilities": "[WPA2-PSK-CCMP][ESS]",
    }


def test_android_scan_retains_new_sightings_without_claiming_sweep_coverage():
    wifi = android.AndroidWifi(START_US)
    rows = [
        access_point(1, START_US - 2),
        access_point(2, START_US + 500_000),
        access_point(2, START_US + 250_000),
        access_point(3, START_US + 250_000),
    ]
    now = START_US + 600_000
    record = wifi.observe(json.dumps(rows), now, WALL_MS, 1)

    assert record is not None
    assert record.boottime == 10.5
    assert record.time.timestamp() == pytest.approx(WALL_MS / 1_000 - 0.1)
    assert record.swept is None
    assert [(ap.ssid, ap.seen_ms_ago, ap.security) for ap in record.networks] == [
        ("Wi-Fi 2", 0, "psk"),
        ("Wi-Fi 3", 250, "psk"),
    ]
    assert json.loads(wifi.snapshot())["timestamp"] == START_US + 500_000
    assert wifi.observe(json.dumps(rows), now, WALL_MS, 2) is None


def road(name, points):
    return {
        "type": "way",
        "tags": {"highway": "residential", "name": name},
        "geometry": [{"lat": lat, "lon": lon} for lat, lon in points],
    }


def test_android_captures_builds_and_guides_with_saved_map(tmp_path, monkeypatch):
    lat, lon = -34.9, -56.2
    crossings = [lon, lon + 0.0009, lon + 0.0018]
    roads = [road("Avenida Enodia", [(lat, x) for x in crossings])]
    roads += [
        road(name, [(lat - 0.0005, x), (lat, x), (lat + 0.0005, x)])
        for name, x in zip(("Calle Uno", "Calle Dos", "Calle Tres"), crossings, strict=True)
    ]
    requests = []

    def overpass(query, **_):
        requests.append(query)
        if len(requests) == 1:
            raise OSError("sin conexión")
        return {"elements": roads}

    monkeypatch.setattr(map_capture, "post_overpass", overpass)
    capture = android.Capture(str(tmp_path), START_US)
    for second in range(1, 121):
        now = START_US + second * 1_000_000
        wall = WALL_MS + second * 1_000
        assert capture.gps(lat, lon + second * 0.000015, 4, now - 20_000, now, wall)
        if second % 5 == 0:
            group = range(1, 7) if second < 60 else range(7, 13)
            rows = json.dumps([access_point(i, now - 10_000) for i in group])
            assert capture.observe(rows, now, wall) == 6

    scans = read_log(capture.walk / "wifi.jsonl")
    fixes = read_gps(capture.walk / "gps.jsonl")
    assert scans[0].boot_id == fixes[0].boot_id
    assert len(scans) == 24
    with pytest.raises(OSError, match="sin conexión"):
        capture.finish()
    assert android.pending_walk(str(tmp_path)) == capture.walk
    picture = android.retry_map(str(tmp_path))
    assert "Avenida Enodia" in picture
    assert "<svg" in picture
    assert "02:00:" not in "".join(requests)
    assert android.pending_walk(str(tmp_path)) is None

    fingerprint_path = tmp_path / "fingerprints.jsonl"
    known = read_map(fingerprint_path)
    assert len(known) >= 12
    assert all(point.place.coordinates is not None for point in known)
    assert capture.finish() == picture
    assert read_map(fingerprint_path) == known

    started = START_US + 130_000_000
    guide = android.Guide(str(tmp_path), started)
    rows = json.dumps([access_point(i, started + 500_000) for i in range(1, 7)])
    page = guide.observe(rows, started + 600_000, WALL_MS + 130_600)
    assert page is not None
    assert "Avenida Enodia" in page
    assert "Sin coincidencia en el mapa" not in page
    assert 'http-equiv="refresh"' not in page
    assert guide.observe(rows, started + 700_000, WALL_MS + 130_700) is None
    assert len(requests) == 2  # The locator and a retried build use the saved geometry.


def test_library_reopens_old_maps_and_keeps_alternative_signatures_when_merging(tmp_path):
    date = datetime.fromtimestamp(WALL_MS / 1_000, tz=UTC)
    here = Place("Enodia y Uno", "Enodia y Dos", 0.5, -34.9, -56.2, 90)
    there = Place("Enodia y Dos", "Enodia y Tres", 0.5, -34.9, -56.199, 90)
    fingerprints = []
    for token, index, place in (
        ("aaaa1111", 1, here),
        ("bbbb2222", 2, here),
        ("bbbb2222", 3, there),
    ):
        walk = tmp_path / "walks" / token
        walk.mkdir(parents=True, exist_ok=True)
        (walk / "map.svg").write_text("<svg></svg>", encoding="utf-8")
        network = SeenNetwork(
            ssid=f"Wi-Fi {index}",
            bssid=access_point(index, START_US)["bssid"],
            security="psk",
            signal_dbm=-58,
            signal_percent=None,
            frequency=2412,
            connected=index == 2,
        )
        NetworkLog(walk / "wifi.jsonl").record_scan([network])
        outing = f"{date:%Y-%m-%d}/{token}"
        fingerprints.append(Fingerprint(place, (network,), outing, f"{outing}#{index}", date))
    write_map(tmp_path / "fingerprints.jsonl", fingerprints)

    data = str(tmp_path)
    assert {one["id"] for one in json.loads(android_maps.list_maps(data))} == {
        "aaaa1111",
        "bbbb2222",
    }
    assert "<svg>" in android_maps.open_map(data, "aaaa1111")
    merged = android_maps.merge_maps(data, '["aaaa1111", "bbbb2222"]', "Mis cuadras")
    assert android_maps.merge_maps(data, json.dumps([merged, "aaaa1111"]), "") == merged
    assert android_maps.open_map(data, merged).count('class="fingerprint"') == 3
    networks = json.loads(android_maps.map_networks(data, merged))
    assert {network["ssid"] for network in networks} == {"Wi-Fi 1", "Wi-Fi 2", "Wi-Fi 3"}
    assert next(network for network in networks if network["ssid"] == "Wi-Fi 2")["connected"]

    for index, target in ((1, "Enodia y Uno"), (2, "Enodia y Uno"), (3, "Enodia y Tres")):
        guide = android.Guide(data, START_US, merged)
        page = guide.observe(
            json.dumps([access_point(index, START_US + 200_000)]), START_US + 300_000, WALL_MS
        )
        assert page is not None
        assert target in page
        assert "Sin coincidencia en el mapa" not in page
        assert 'class="you here"' in page
        assert 'data-screen-radius="11"' in page

    original = android.Guide(data, START_US, "aaaa1111")
    other = json.dumps([access_point(2, START_US + 200_000)])
    missing = original.observe(other, START_US + 300_000, WALL_MS)
    assert missing is not None
    assert "Sin coincidencia en el mapa" in missing
    assert 'class="you ' not in missing
    assert "0 de 1 redes en el mapa" in original.status

    # One of six networks matches this fingerprint: a candidate clears the
    # matching floor, but the live run does not yet consider itself on the map.
    provisional = android.Guide(data, START_US, "aaaa1111")
    noisy = json.dumps([access_point(i, START_US + 200_000) for i in range(1, 7)])
    page = provisional.observe(noisy, START_US + 300_000, WALL_MS)
    assert page is not None
    assert 'class="you unsure"' in page
    assert "Posición aproximada" in provisional.status
    assert "1 de 6 redes en el mapa" in provisional.status
    compact = provisional.observe(
        json.dumps([access_point(1, START_US + 400_000)]), START_US + 500_000, WALL_MS, True
    )
    assert compact is not None
    update = json.loads(compact)
    assert update["here"] is not None
    assert '<circle class="you here"' in update["layer"]
    assert "<svg" not in update["layer"]


def test_map_package_round_trips_current_walk_files_and_fingerprints(tmp_path):
    date = datetime.fromtimestamp(WALL_MS / 1_000, tz=UTC)
    walk = tmp_path / "walks" / "aaaa1111"
    walk.mkdir(parents=True)
    (walk / "map.svg").write_text("<svg></svg>", encoding="utf-8")
    (walk / "streets.jsonl").write_text('{"roads": []}\n', encoding="utf-8")
    (walk / "telemetry.jsonl").write_text('{"device": "tablet"}\n', encoding="utf-8")
    (walk / "wifi.jsonl").write_text("wifi source\n", encoding="utf-8")
    point = Place("Calle Uno", "Calle Dos", 0.5, -34.9, -56.2, 90)
    network = SeenNetwork(
        ssid="Casa",
        bssid="02:00:00:00:00:01",
        security="psk",
        signal_dbm=-55,
        signal_percent=None,
        frequency=2412,
        connected=False,
    )
    outing = f"{date:%Y-%m-%d}/aaaa1111"
    write_map(
        tmp_path / "fingerprints.jsonl",
        [Fingerprint(point, (network,), outing, outing + "#1", date)],
    )

    package = tmp_path / "shared.enodia.zip"
    export_map(tmp_path, "aaaa1111", package)
    other = tmp_path / "other-device"
    imported = import_map(other, package)

    assert imported.startswith("shared-")
    assert (other / "walks/aaaa1111/telemetry.jsonl").read_text(encoding="utf-8") == (
        '{"device": "tablet"}\n'
    )
    assert read_map(other / "fingerprints.jsonl") == read_map(tmp_path / "fingerprints.jsonl")
    assert json.loads(android_maps.list_maps(str(other)))[0]["walks"] == 1
