"""A laptop whose clock is set in the middle of a walk: every command reads the walk it was."""

import json
from datetime import UTC, datetime, timedelta, timezone
from itertools import pairwise

import pytest

from enodia.anonymize import export_outing
from enodia.geocode import crossing_times, notebook_marks
from enodia.geotag import geotag_notebook
from enodia.netlog import WalkClock, read_log, records_for_outing, steadied
from enodia.reconcile import NotebookError, button_marks, format_report, reconcile

TZ = timezone(timedelta(hours=-3))
START = datetime(2026, 12, 22, 20, 0, 0, tzinfo=TZ)
CORNERS = [60 * n + 3.5 for n in range(7)]
SCANS = range(0, 365, 3)
MARKED = "".join(f"#{n} Calle {n} y Real\n" for n in range(1, 8))
# Set back just before a corner, back by more than a block, and forward, mid-block.
SET = [(-2.0, 183.2), (-75.0, 150.0), (40.0, 150.0), (-20.0, 150.0)]


def clock(by=0.0, when=0.0):
    """What the laptop's clock says at a second of the walk, set `by` seconds at `when`."""
    return lambda second: START + timedelta(seconds=second + (by if second >= when else 0.0))


def iso(moment):
    return moment.isoformat(timespec="milliseconds")


def walk(tmp_path, said, boot=lambda second: "b1"):
    events = [
        (
            float(second),
            {
                "event": "scan",
                "cycle": cycle,
                "networks": [
                    {"ssid": f"n{n}", "bssid": f"aa:bb:cc:00:00:{n:02x}", "signal_dbm": -50}
                    for n in (second // 12, second // 12 + 1)
                ],
            },
        )
        for cycle, second in enumerate(SCANS, 1)
    ]
    events += [(at, {"event": "mark", "number": n}) for n, at in enumerate(CORNERS, 1)]
    events.sort(key=lambda one: one[0])
    path = tmp_path / "walk.jsonl"
    path.write_text(
        "".join(
            json.dumps(
                {
                    "time": iso(said(at)),
                    "boottime": 5000 + at,
                    "boot_id": boot(at),
                    "outing": "o1",
                    **event,
                }
            )
            + "\n"
            for at, event in events
        )
    )
    return path


def notebook(tmp_path, text=MARKED):
    path = tmp_path / "libreta.txt"
    path.write_text(text)
    return path


def written(said, corners=CORNERS):
    """The same notebook by hand, each corner's time as the laptop said it."""
    return "".join(f"{said(at):%H:%M:%S} Calle {n} y Real\n" for n, at in enumerate(corners, 1))


def where(result):
    return [
        (one.scan.cycle, one.position.start.name, pytest.approx(one.position.fraction, abs=1e-6))
        for one in result.placed
    ]


@pytest.mark.parametrize("by_movement", [True, False])
@pytest.mark.parametrize(("by", "when"), SET)
def test_every_scan_is_where_it_would_be_had_nobody_set_the_clock(tmp_path, by, when, by_movement):
    nb = notebook(tmp_path)
    steady = reconcile(walk(tmp_path, clock()), nb, by_movement=by_movement)
    found = reconcile(walk(tmp_path, clock(by, when)), nb, by_movement=by_movement)
    assert where(found) == where(steady)
    assert (found.before, found.after) == (steady.before, steady.after)
    assert found.moved_s == pytest.approx(abs(by)) and steady.moved_s == 0.0
    said = f"The laptop's clock was set during the walk, by {abs(by):.1f} s"
    assert said in format_report(found) and "was set" not in format_report(steady)


@pytest.mark.parametrize(("by", "when"), SET)
def test_times_written_by_hand_are_moved_as_the_scans_around_them_are(tmp_path, by, when):
    said = clock(by, when)
    nb = notebook(tmp_path, written(clock()))
    steady = reconcile(walk(tmp_path, clock()), nb)
    nb = notebook(tmp_path, written(said))
    found = reconcile(walk(tmp_path, said), nb)
    first = found.waypoints[0].time - steady.waypoints[0].time
    assert first == timedelta(seconds=by)  # as the clock was at the end
    for one, right in zip(found.waypoints, steady.waypoints, strict=True):
        # The fourth corner's time came twice when the clock was set back two
        # seconds just before it, and nothing says which: it is off by those two
        # and says so. Back by 75 the third's came twice too, but the second
        # time was after the fourth, so it was the first.
        off = abs((one.time - first - right.time).total_seconds())
        assert off <= one.doubt_s <= 2.0
        assert one.doubt_s == (2.0 if by == -2.0 and one.name == "Calle 4 y Real" else 0.0)


def test_a_time_the_clock_said_twice_is_taken_first_and_told(tmp_path):
    # 20:02:10 came at 130 s, and again at 205 s once the clock was set back 75.
    said = clock(-75.0, 150.0)
    text = written(said, CORNERS[:2]) + "20:02:10 Kiosco\n" + "#7 Calle 7 y Real\n"
    found = reconcile(walk(tmp_path, said), notebook(tmp_path, text))
    kiosk = found.waypoints[2]
    assert kiosk.time == said(200.0) - timedelta(seconds=70)
    assert kiosk.doubt_s == pytest.approx(75.0)
    assert "Kiosco: its time in the notebook is 75 s in doubt" in format_report(found)


def test_a_time_the_clock_never_said_is_when_it_was_set(tmp_path):
    said = clock(40.0, 150.0)
    text = written(said, CORNERS[:2]) + "20:02:50 Kiosco\n" + "#7 Calle 7 y Real\n"
    kiosk = reconcile(walk(tmp_path, said), notebook(tmp_path, text)).waypoints[2]
    assert abs((kiosk.time - said(150.0)).total_seconds()) <= 3.0  # a scan either side
    assert kiosk.doubt_s == pytest.approx(40.0)


def test_a_line_with_its_own_date_is_read_on_that_date(tmp_path):
    said = clock(-75.0, 150.0)
    text = "2026-12-22 20:00:03 A\n#7 B\n2026-12-23 00:10:00 C\n00:05:00 D\n"
    points = reconcile(walk(tmp_path, said), notebook(tmp_path, text)).waypoints
    assert [one.time.day for one in points] == [22, 22, 23, 24]
    back = notebook(tmp_path, "#7 B\n2026-12-22 20:00:03 A\n")
    with pytest.raises(NotebookError, match="is earlier than the crossing before it"):
        reconcile(walk(tmp_path, said), back)


@pytest.mark.parametrize(("by", "when"), SET)
def test_the_gps_places_the_same_corners(tmp_path, by, when):
    def gps(said):
        path = tmp_path / "gps.jsonl"
        path.write_text(
            "".join(
                json.dumps(
                    {
                        "class": "TPV",
                        "mode": 3,
                        "time": (START + timedelta(seconds=second)).astimezone(UTC).isoformat(),
                        "lat": -33.5 + second * 1e-5,
                        "lon": -58.2,
                        "received": iso(said(second + 0.2)),
                        "received_boottime": 5000.2 + second,
                        "boot_id": "b1",
                    }
                )
                + "\n"
                for second in range(370)
            )
        )
        return path

    said = clock(by, when)
    for text in (MARKED, written(said)):
        result = geotag_notebook(walk(tmp_path, said), notebook(tmp_path, text), gps(said))
        assert result.moved_s == pytest.approx(abs(by), abs=0.01)
        assert len(result.found) == 7
        for line, at in enumerate(CORNERS, 1):
            # The phone's 0.2 s, and half a second for a time cut to the second.
            off = 2.75 if by == -2.0 and line == 4 and text != MARKED else 0.75
            assert (result.found[line][0] + 33.5) / 1e-5 == pytest.approx(at, abs=off)


def test_the_published_copy_is_the_walk_it_was(tmp_path):
    copies = []
    for by, when in ((0.0, 0.0), (-75.0, 150.0)):
        log = walk(tmp_path, clock(by, when))
        out = tmp_path / f"public{by}"
        done = export_outing(log, notebook(tmp_path), out, b"a" * 32)
        copies.append((done.log.read_text(), done.notebook.read_text()))
    assert copies[0] == copies[1]


def test_the_marks_given_to_a_lookup_are_in_order(tmp_path):
    marks = notebook_marks(walk(tmp_path, clock(-75.0, 150.0)))
    times = crossing_times(notebook(tmp_path), marks)
    assert [(b - a).total_seconds() for a, b in pairwise(times)] == [60.0] * 6


def test_a_clock_that_ntp_only_nudges_leaves_every_record_as_it_was(tmp_path):
    slewed = walk(tmp_path, lambda second: START + timedelta(seconds=second * 1.0005))
    records = read_log(slewed)
    assert steadied(records) == records
    assert all(one.wall is None for one in steadied(records))
    assert button_marks(records_for_outing(records)).clock is None


def test_a_restart_is_not_a_clock_that_was_set(tmp_path):
    # The seconds since the start begin again, and say nothing across it.
    path = walk(tmp_path, clock(), boot=lambda second: "b1" if second < 150 else "b2")
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        row["boottime"] -= 5100 if row["boot_id"] == "b2" else 0
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert all(one.wall is None for one in records_for_outing(read_log(path)))


def test_a_walk_with_nothing_in_it_has_a_clock_nobody_set():
    assert WalkClock([]).moved_s == 0.0
