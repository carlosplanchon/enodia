# Using Enodia from Python

Everything the command line does is a function call, and the pieces are importable on their own. Nothing here goes online or touches the radio except where it says so.

## The pieces

```python
from enodia import BackgroundVoice, ESpeak, NetworkLog, VoiceController, WifiMonitor

with WifiMonitor(
    voice=BackgroundVoice(VoiceController(ESpeak())), log=NetworkLog("walk.jsonl")
) as monitor:
    monitor.scan_networks()  # one cycle. Returns the networks seen for the first time
    monitor.scan_networks_loop()  # until interrupted, or until stop() from another thread
```

| Module | Entry points |
|---|---|
| `enodia.monitor` | `WifiMonitor`, with `scan_networks()`, `scan_networks_loop()`, `auto_scan()`, `use_button()`, `mark()`, `resume_from_log()`, and `close()` (also a context manager). `sweep="busy"` plans each scan's channels, sharing them out between the cards, and how often the scans come when `time_between_scans` is left out. Left out, `sweep` is `"all"` here. The command line's default is `sweep="busy", sweep_asked_for=False`, which does not name on the screen a daemon that sweeps every channel whatever it is asked |
| `enodia.channels` | `ChannelPlanner(interval=None, asked_for=True)`, one for every card of a walk, whose `interval` is the one it chooses when it is given none and which names a daemon that sweeps more than it is asked for only with `asked_for`, with `plan(card, now)`, `learn(card, asked, swept, access_points, took, now)` and `sweep(card, scan, clock)`, which does both around one round, `heard_in(access_points, swept, took)`, `closeness(dbm)` |
| `enodia.netlog` | `NetworkLog(path)` writes. `read_log(path)` parses, skipping any line that is not a whole JSON object. `outings(records)` and `records_for_outing(records, outing)` pick one walk out of a file. `find_open_networks(path)` |
| `enodia.voice` | `VoiceController` speaks now. `BackgroundVoice(controller)` queues, dropping utterances marked `optional` when it falls behind. `ESpeak` |
| `enodia.button` | `ButtonMarker(devices, on_press)`, `find_button_devices()`, `list_input_devices()`, `event_age(at)` |
| `enodia.reconcile` | `reconcile(log, notebook, by_movement=False, outing=None, path_loss=3.0, gps=None)`, where `by_movement=True` is the legacy `--pace movement`, `check_pace(...)`, `check_passes(...)`, `read_notebook(path, day, tz, marks)`, `network_turnover(a, b)`, `place_by_movement(scans, waypoints)`, `signal_weight(dbm, exponent)`, `filled_in(scans)`, and `LastHeard()`, whose `fill(scan)` fills in one scan at a time as `filled_in` fills in a walk |
| `enodia.fingerprint` | `add_to_map(map, log, notebook, gps=None)`, `add_outing(map, reconciliation)`, `read_map(path)`, `locate_scan(fingerprints, networks)`, which answers at the middle of what matched, the legacy `--along matches`, and `Levels.of(fingerprints).place(found, networks)`, which moves that answer to where the levels put it, as the command line does by default, `locate_sequence(fingerprints, scans, sequence="tie")`, `follow(fingerprints, scans, sequence="tie")`, `stretch_lines(fingerprints)`, `LiveRun(fingerprints, pace=None, travel=ON_FOOT)`, whose `follow(scans, clock)` says what a live run shows after each scan, each answer with how far off it may be in `within_m`, and with a `travel` of `None` works out how somebody goes by how fast its answers move, which `run.travel` then says, `band_of(found, lines)`, the streets within that of one of those answers, `TRAVELS`, the ways of going that `--travel` has, each with the `max_speed_ms` and the `acceleration_ms2` that `Pace.of(fingerprints, max_speed_ms, acceleration_ms2)` takes, and `alike(look)` how alike one of those scans and what the map heard around each fingerprint are, `check_map(fingerprints, along="levels")`, where `along="matches"` is the legacy `--along matches`, `scan_now(interfaces=None, planner=None)`, which answers with an `InView` of the networks heard and the frequencies swept, each card sweeping what a `ChannelPlanner` plans when one is handed in, `canonical(a, b, fraction)` |
| `enodia.geocode` | `geocode_notebook(notebook, area)`, `read_crossings(path)`, `junction_of(a, b, places)`, `overpass_query(streets, area)`, `surroundings_query(bbox)`, `drawn_surroundings(elements)`, `parse_proxy(url)` |
| `enodia.geotag` | `geotag_notebook(log, notebook, gps, outing=None, trust_clock=False)`, `read_gps(path)`, `LiveGps(path)`, whose `read()` adds to its `fixes` what a GPS has written since, `position_at(fixes, when)`, `write_geotagged(notebook, target, result)` |
| `enodia.crossings` | `notebook_from_gps(log, gps, streets, outing=None, names_from=None, trust_clock=False)`, `corners_of(streets)`, `passes(fixes, corners)`, `write_notebook(target, result)` |
| `enodia.track` | `GpsTrack(path, trust_clock=False)`, the `gps` that `reconcile` and `add_to_map` take |
| `enodia.replay` | `check_run(fingerprints, records, track)`, which locates every scan of a walk as `--locate --watch` does and sets it against a `GpsTrack`, `format_run_check(check)`, `LiveCheck(Blocks(fingerprints), LiveGps(path), now)`, which does it as a run goes when it is told each scan and its answer with `add(scan, shown, now)`, or a cycle that no card could scan in with `None`, and `replay(run, records)`, the answers of a `LiveRun` alone. `Rerun(fingerprints, records, track=None, travel=ON_FOOT)` is the walk that `check_run` goes through, whose `moments()` gives it one scan at a time as it is asked for, each a `Moment` with what the run said, what it knew then, and how that compares with the GPS. `moment_of(run, cycle, step)` is that of a `LiveRun` that has just made a `step` of a cycle |
| `enodia.tui` | `Recorded(rerun, title)`, a `Rerun` as far as it has been worked out with `work(until, clock)`, or `Live(run, title, beside, now=now)`, a `LiveRun` that is going on, told each cycle with `add(moment, now)` and the time with `catch_up(now)`. `draw(tape, Plan(blocks, streets), View(index), width, height)` is the screen of `--tui` at one scan of either, a `Canvas` that `text()` gives the lines of. `go_through_it(tape, plan, screen)` is all of it for the first, until somebody leaves. `Watching(tape, plan, screen)` is for the second, and sees to the screen `during(work)`, which is the scan, and while there is time to `rest(seconds)` |
| `enodia.terminal` | `Canvas(width, height, ink, paper)`, a grid of cells to write on, and `full_screen(keys, screen, colours)`, which has the terminal to draw one on and gives it back as it was. `Told()` is what `sys.stdout` can be meanwhile, to keep what is printed, and `aside(stream)` keeps what other programs write there |
| `enodia.draw` | `svg_map(result, streets)`, `live_map(fingerprints, found, trail, said, streets, notes=lines, written=when, band=band, gps=(place, error_m), held=held)`, `Frame.around(places)` |
| `enodia.streets` | `read_streets(path)`, `write_streets(path, drawn)`, `StreetMap.between(here, there)`, `point_along(line, fraction)` |
| `enodia.preflight` | `run_preflight(...)`, `format_preflight(checks, color)` |
| `enodia.system` | `session_log_path(directory)`, `data_dir()`, `map_path()`, `battery()`, `lid_switch_setting()` and `scan_mac_setting()`, each answering with what it read and with the files it could not |

See [the CLI reference](cli.md) for the same operations as commands, and [the formats](formats.md) for what the files these read and write look like.
