"""Command line entry point: `enodia`."""

from __future__ import annotations

import argparse
import os
import secrets
import select
import sys
import time
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from collections.abc import Set as AbstractSet
from contextlib import contextmanager, nullcontext, redirect_stdout, suppress
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from statistics import mean
from typing import TYPE_CHECKING, Any

from enodia import __version__, dataset_cli
from enodia.anonymize import ExportError, export_outing, format_export, key_path, read_key
from enodia.awake import kept_awake
from enodia.blame import (
    MapOuting,
    answer_in_run,
    blame_answer,
    blame_map,
    blame_stretches,
    filled,
    format_answer,
    format_map_blame,
    format_run_answer,
    format_stretches,
)
from enodia.button import ButtonMarker, find_button_devices, list_input_devices
from enodia.channels import INTERVAL, ChannelPlanner, Scanning
from enodia.compare import CompareError, Side, compare_logs, format_comparison, two_cards
from enodia.corners import (
    WalkChecked,
    check_map_corners,
    check_walk,
    format_again,
    format_checked,
    format_corner_check,
    format_walk_check,
    write_put_right,
)
from enodia.crossings import format_notebook, notebook_from_gps, notebook_path, write_notebook
from enodia.dataset import Datasets
from enodia.diff import check_theirs, diff_maps, format_diff
from enodia.draw import LATE_S, live_map, mapped_places, svg_map, svg_shape
from enodia.fingerprint import (
    AUTO,
    CALIBRATION_PAIRS,
    ON_FOOT,
    TRAVELS,
    Band,
    Calibration,
    Fingerprint,
    InView,
    LiveRun,
    Location,
    Lookups,
    OnTheMap,
    OtherNamesError,
    Pace,
    RadioBlocked,
    Travel,
    add_outing,
    band_of,
    check_map,
    format_location,
    format_map_check,
    how_near,
    how_sure,
    located,
    map_as_read,
    map_state,
    otherwise,
    read_map,
    read_sources,
    scan_now,
    scans_from_log,
    stretch_lines,
    without_walk,
)
from enodia.fits import weigh_merge
from enodia.geocode import (
    MAX_WALKING_SPEED_MS,
    OVERPASS_URL,
    GeocodeError,
    format_geocoding,
    geocode_notebook,
    geocoded_path,
    left_alone,
    notebook_marks,
    parse_proxy,
    read_crossings,
    write_geocoded,
)
from enodia.geotag import (
    GeotagError,
    LiveGps,
    format_geotagging,
    geotag_notebook,
    geotagged_path,
    write_geotagged,
)
from enodia.merge import format_added, format_merge, merge_maps
from enodia.monitor import WifiMonitor
from enodia.netlog import (
    SCAN_EVENT,
    SCAN_FAILED_EVENT,
    UNWRITABLE,
    LogRecord,
    NetworkLog,
    SeenNetwork,
    boot_id,
    counted,
    find_open_networks,
    how_long,
    number,
    outing_called,
    outing_shown,
    outings,
    read_log,
    record_now,
    records_for_outing,
    scan_fields,
    shown,
    writable,
)
from enodia.placings import MapError
from enodia.preflight import (
    OK,
    Check,
    counted_on,
    format_preflight,
    pressing_the_button,
    run_preflight,
    shutting_the_lid,
)
from enodia.provenance import capture_settings, cards_key, described_cards, interface_number
from enodia.reconcile import (
    PATH_LOSS_EXPONENT,
    LastHeard,
    NotebookError,
    Reconciliation,
    button_marks,
    check_pace,
    check_passes,
    checked_path_loss,
    folded,
    format_gps,
    format_pace_check,
    format_pass_check,
    format_report,
    plain_name,
    read_notebook,
    reconcile,
)
from enodia.repair import put_right
from enodia.replay import (
    ON_THE_MAP_M,
    QUIET_S,
    Blocks,
    Compared,
    Followed,
    LiveCheck,
    Rerun,
    RunCheckError,
    Ways,
    format_run_check,
    moment_of,
    said_of,
    scan_at,
    ways_to_json,
)
from enodia.shape import ShapeError, format_shape, placed, shape_of
from enodia.split import format_split, split_map
from enodia.streets import StreetMap, read_streets, write_streets
from enodia.system import data_dir, kind_of, map_path, session_log_path, written_whole
from enodia.track import GpsTrack
from enodia.upgrade import Files, UpgradeError, format_upgrade, from_here, says_how, upgrade_map
from enodia.voice import BackgroundVoice, ESpeak, VoiceController, default_voice

if TYPE_CHECKING:
    from enodia.tui import Watching

# How many answers the live map keeps behind the current one: under a minute
# of walk at the default interval, enough to show which way you were going.
TRAIL = 10
# How far what the run learned about the card has to move before it is said
# again: less is the median of a few more pairs settling, not news.
CALIBRATION_NEWS_DB = 2.0
# How often `--say-time-every` says the time when it is given no number: a sign
# of life and a check on the notebook's clock, and not one more voice over the
# networks' names every half a minute.
TIME_BEAT_S = 5 * 60.0


@dataclass(frozen=True)
class Relegated:
    """A way of doing something that is kept, and is not the one to use.

    `legacy` is how Enodia did it before something better took its place, kept so that
    an old map or report can be made again. `experimental` is something tried since
    that has not done better than the default, kept so that it can go on being measured.
    """

    flag: str
    value: str
    kind: str
    why: str

    def given(self, args: argparse.Namespace) -> bool:
        return getattr(args, self.flag.removeprefix("--")) == self.value


# What each says of itself is measured: `--pace` by `--check-pace` on each of the three
# Dolores outings, and the rest by `--check-map`, the figures between two days on the maps
# of the first two together and the others on those of all three.
RELEGATED = (
    Relegated(
        "--pace",
        "movement",
        "legacy",
        "on three real outings the clock, the default, came nearer. --check-pace says which "
        "does on yours",
    ),
    Relegated(
        "--along",
        "matches",
        "legacy",
        "between two days it was 24 m off, where levels, the default, was 13 m off",
    ),
    Relegated(
        "--weigh",
        "alike",
        "legacy",
        "on three real outings it did about the same as rarity, the default",
    ),
    Relegated(
        "--match",
        "signal",
        "experimental",
        "between two days it gave no answer to 77% of the scans, where networks, the "
        "default, gave none to 9%",
    ),
    Relegated(
        "--sequence",
        "path",
        "experimental",
        "on three real outings it did about the same as tie, the default",
    ),
)


def replays(args: argparse.Namespace) -> bool:
    """Whether the scans of a log are to be located as a run does it, one after another, and
    not the last of them alone."""
    return bool(args.locate) and (args.gps is not None or args.tui or args.at is not None)


def travel_of(args: argparse.Namespace) -> Travel | None:
    """How somebody goes, by `--travel`, and how fast at the most where `--max-speed` says it.
    None is for the run to work out."""
    if args.travel == AUTO:
        return None
    travel = TRAVELS[args.travel]
    return travel if args.max_speed is None else replace(travel, max_speed_ms=args.max_speed)


def ways_of(args: argparse.Namespace) -> Ways:
    """How a run goes about its answers, by the options of the command for that."""
    return Ways(
        travel_of(args),
        args.walking_pace,
        args.sequence,
        args.match == "signal",
        args.weigh == "rarity",
        args.along,
    )


def ways_asked(args: argparse.Namespace) -> list[str]:
    """The options that say how a run goes about its answers, of the ones that were given."""
    return [
        flag
        for flag, given in (
            ("--travel", args.travel != "foot"),
            ("--max-speed", args.max_speed is not None),
            ("--no-walking-pace", not args.walking_pace),
            ("--along", args.along != "levels"),
            ("--match", args.match != "networks"),
            ("--weigh", args.weigh != "rarity"),
            ("--sequence", args.sequence != "tie"),
        )
        if given
    ]


def notes_on(args: argparse.Namespace, walking: bool) -> list[str]:
    """What to know about the options asked for, before anything is run with them.

    With one of the checks nothing is said of a relegated one, since comparing it with
    the default is what they are for. `walking` is whether a walk is about to be logged,
    or the machine checked for one.
    """
    notes = []
    compared = bool(args.locate) and args.gps is not None
    checks = args.check_pace or args.check_passes or args.check_map or compared
    if not checks:
        notes += [
            f"{one.flag} {one.value} is {one.kind}: {one.why}"
            for one in RELEGATED
            if one.given(args)
        ]
    if walking and args.no_log_every_scan:
        # Said before the walk and not after it, when `--reconcile` finds nothing in
        # the log to place and there is no going back for it.
        notes.append(
            "--no-log-every-scan leaves the scans out of the log: this walk cannot be "
            "reconciled or added to a map"
        )
    return notes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="enodia",
        description="Wardriving on foot, without GPS: log every Wi-Fi network you walk past, "
        "say what changes through the headphones, and afterwards place each access point "
        "along the route from a notebook of street crossings.",
    )
    parser.add_argument("--version", action="version", version=f"enodia {__version__}")
    parser.add_argument(
        "-i",
        "--interface",
        action="append",
        metavar="IFACE",
        help="Wi-Fi interface to watch (repeatable; default: every Wi-Fi interface)",
    )
    parser.add_argument(
        "-t",
        "--interval",
        type=float,
        default=None,
        metavar="SECONDS",
        help="seconds between scans (default: as often as the rounds --sweep busy chooses can "
        "come, a second or two apart, or 5 where each scan sweeps every channel)",
    )
    where = parser.add_mutually_exclusive_group()
    where.add_argument(
        "-l",
        "--log",
        default=None,
        metavar="FILE",
        help="write this one log file, as JSON Lines, instead of one file per outing; with "
        "--locate --watch, record what the run scanned and what it said of each scan "
        "(default there: nothing is written)",
    )
    where.add_argument(
        "--dir",
        default=None,
        metavar="DIRECTORY",
        help="directory for the logs, one file per outing named by its start time "
        "(default: $XDG_DATA_HOME/enodia, that is ~/.local/share/enodia)",
    )
    parser.add_argument(
        "--voice",
        choices=["auto", "espeak", "none"],
        default="auto",
        help="speech engine; auto uses espeak-ng when it is installed and prints instead "
        "when it is not (default: auto)",
    )
    parser.add_argument(
        "--lang", default="en-US", help="language of the announcements (default: en-US)"
    )
    parser.add_argument(
        "--ssid-lang",
        default="es-ES",
        help="language used to pronounce network names (default: es-ES)",
    )
    parser.add_argument(
        "--no-log-every-scan",
        action="store_true",
        help="log only connection changes and new networks, not every scan. A walk logged like "
        "this cannot be reconciled or added to a map",
    )
    parser.add_argument(
        "--say-status",
        action="store_true",
        help="also say the per-cycle status ('Scanning' and the time); events are always spoken",
    )
    parser.add_argument(
        "--say-signal",
        action="store_true",
        help="also say the signal quality every cycle "
        "(1.7 seconds of a number that seldom changes)",
    )
    parser.add_argument(
        "--say-time-every",
        type=float,
        nargs="?",
        const=TIME_BEAT_S,
        default=0,
        metavar="SECONDS",
        help="say the time every SECONDS seconds, or every five minutes when no number is given, "
        "never skipped, even while network names are being read (it may then come a few seconds "
        "late). Off by default: the time is then said only with --say-status or --quiet, once "
        "per cycle and only while the voice is free",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="say only the time (every cycle, or every --say-time-every seconds), the button's "
        "marks and the failures. Nothing about networks or connections: those are in the log",
    )
    parser.add_argument(
        "--no-hour",
        dest="speak_time",
        action="store_false",
        help="never say the time, not even with --quiet or --say-status. With a headset button "
        "the marks carry the time, and what is left is silence except marks and failures",
    )
    parser.add_argument(
        "--say-names",
        type=int,
        default=3,
        metavar="N",
        help="name new networks one by one up to N per cycle. Past that, say the count and "
        "name only the open ones (default: 3. With 0, only open networks are ever named)",
    )
    parser.add_argument(
        "--no-fresh",
        dest="fresh",
        action="store_false",
        help="read the Wi-Fi daemon's current view instead of asking it to scan every cycle: "
        "faster, but that view can be days old and list networks that are long gone",
    )
    parser.add_argument(
        "--sweep",
        choices=["all", "busy"],
        # None for left out: busy, or all with --no-fresh (`sweep_of`). The refusals
        # below are for --sweep busy given in so many words.
        default=None,
        help="which channels each cycle sweeps, on the walk and with --locate --watch: 'busy', "
        "a third of them, shared out between the cards, the ones with networks close by most "
        "often and every one within 15 seconds, with a cycle as often as such rounds can come, "
        "a second or two apart, or 'all', every one of them. With --interval, as many "
        "channels as fit in it instead, which is worth it only with a short one. Only "
        "wpa_supplicant and iwd in developer mode (iwd -E) can be told which channels to "
        "sweep, and under any other daemon every cycle sweeps them all, as 'all' does "
        "(default: busy, or all with --no-fresh, which asks for no sweep)",
    )
    parser.add_argument(
        "--equipment",
        metavar="TEXT",
        help="what the walk is made with that the laptop cannot tell by itself, in a few "
        "words: the antenna, a card at the end of a cable, where the laptop is carried. It is "
        "written in the log beside what the laptop can tell of its cards, for a walk made "
        "with other equipment to be set against this one. For the walk, and for --locate "
        "--watch with --log",
    )
    parser.add_argument(
        "--walker",
        metavar="NAME",
        help="who goes out with the laptop, where several people map the same streets. It is "
        "written in the log, and from there in the map that the walk goes into, for --map-blame "
        "and --check-corners to say whose each walk is. It is in nothing that is made to share. "
        "For the walk, and for --locate --watch with --log",
    )
    parser.add_argument(
        "--button",
        default="auto",
        metavar="auto|off|list|PATH",
        help="headset button that marks a crossing on each press: 'auto' listens to every "
        "input device with media keys, PATH to one /dev/input/eventN (any key counts), "
        "'list' shows the input devices and exits, 'off' disables it (default: auto)",
    )
    parser.add_argument(
        "--resume",
        action="store_true",
        help="carry on with the outing under way: continue the newest log if it was written to "
        "less than 30 minutes ago, with its networks counted as seen and its marks counting "
        "on (default: every run is a new outing, with a new log and marks from one)",
    )
    parser.add_argument(
        "--cycles",
        type=int,
        default=0,
        metavar="N",
        help="stop after N scans (default: run until Ctrl+C)",
    )
    parser.add_argument(
        "--preflight",
        action="store_true",
        help="check everything an outing needs -- interfaces, a scan, the voice, the lid, "
        "the button, the GPS, the battery, the log -- print one line each, and how to put right "
        "what is wrong, and exit 1 if any fails",
    )
    parser.add_argument(
        "--aloud",
        action="store_true",
        help="with --preflight: say which voice is being tried, in each language of the walk, to "
        "hear that the sound comes out of the headphones. Without it the voice is tried in silence",
    )
    parser.add_argument(
        "--fix",
        action="store_true",
        help="with --preflight: put right what can be from here, showing each thing and its "
        "commands and asking before it runs them, and then check everything again. It installs "
        "nothing, and never lets anybody read the keyboard",
    )
    parser.add_argument(
        "--open-networks",
        metavar="LOG",
        help="list the unencrypted networks recorded in a log file, strongest first, and exit",
    )
    parser.add_argument(
        "--reconcile",
        nargs=2,
        metavar=("LOG", "NOTEBOOK"),
        help="join a log with a notebook of timed street crossings ('17:52:10 Rivera y Obligado' "
        "per line) and print where every network was strongest and, with coordinates "
        "on the crossings, where each access point probably stands; offline",
    )
    parser.add_argument(
        "--pace",
        choices=["clock", "movement"],
        help="with --reconcile or --map-add: how to share out each stretch between two "
        "crossings. 'clock' interpolates on time, assuming a steady pace, so a stop goes in the "
        "notebook twice, when it begins and when it ends; 'movement' (legacy) reads the pace "
        "from how much the networks in view turn over, and came out further off on three real "
        "outings (default: clock)",
    )
    parser.add_argument(
        "--gps",
        metavar="GPS",
        help="with --reconcile or --map-add: the log of a GPS that was running beside the walk, "
        "read as --geotag reads it. Each scan goes where the GPS was, on the block the notebook "
        "has it on, and only those it cannot place are shared out as --pace says. With --locate "
        "LOG: every scan of the log is located as --locate --watch does it, and set against where "
        "the GPS was, to see how far off each one was. With --locate --watch: the same while it "
        "goes, from the log a GPS is writing, on the live map or with --tui, and in a report at "
        "the end",
    )
    parser.add_argument(
        "--path-loss",
        type=float,
        default=PATH_LOSS_EXPONENT,
        metavar="N",
        help="with --reconcile: the path loss exponent the sightings are weighed with when "
        "an access point is placed, 10 ** (RSSI / 10n). Lower makes the strongest sighting "
        "count for more: 2 is free space, 3 a street with buildings on both sides, 1 is "
        "weighing by received power (default: %(default)s)",
    )
    parser.add_argument(
        "--check-pace",
        action="store_true",
        help="with --reconcile: hold out each crossing in turn and report which method "
        "finds it again more closely; needs coordinates on the crossings",
    )
    parser.add_argument(
        "--check-passes",
        action="store_true",
        help="with --reconcile: for any stretch the notebook shows walked more than once, "
        "report how far apart the passes put the same networks, and the shift between the "
        "two directions, which is what a scan's lag looks like; needs no coordinates",
    )
    parser.add_argument(
        "--check-corners",
        action="store_true",
        help="say which corners of a notebook were noted late, or early, and when each would have "
        "been passed: by the pace of the walk, and by what the other outings of the map heard "
        "down the same blocks. With --reconcile, those of that notebook, and with --out a copy of "
        "it is written with them put right. By itself, those of every walk in the map whose log "
        "and notebook are found; needs coordinates on the crossings",
    )
    parser.add_argument(
        "--csv", metavar="FILE", help="with --reconcile: also write the located networks as CSV"
    )
    parser.add_argument(
        "--geojson",
        metavar="FILE",
        help="with --reconcile: also write the networks, crossings and route as GeoJSON, for a map",
    )
    parser.add_argument(
        "--scans",
        action="store_true",
        help="with --reconcile: also list the position of every scan; with --map-blame: every "
        "scan of each pass, with the line of its log",
    )
    parser.add_argument(
        "--geocode",
        metavar="NOTEBOOK",
        help="look every crossing in a notebook up on OpenStreetMap and write a second "
        "notebook beside it carrying the coordinates it found; the original is never "
        "touched. This is the one command in Enodia that goes online, and only when asked "
        "for by name. Needs --area",
    )
    parser.add_argument(
        "--area",
        metavar="NAME",
        help="with --geocode: the city or district the notebook walks, as OpenStreetMap names "
        "it ('Montevideo'), or four numbers 's,w,n,e' for a bounding box. Without it "
        "'Freire' would match a street in Chile",
    )
    parser.add_argument(
        "--out",
        metavar="FILE",
        help="with --geocode, --geotag or --notebook-from-gps: where to write the notebook "
        "(default: the original's name with .geo, or with .gps for --geotag, before its "
        "suffix, and the log's name with .notebook.txt for --notebook-from-gps). With "
        "--reconcile --check-corners: the notebook to write with its corners put right. With "
        "--dataset-create or --dataset-export: a new directory",
    )
    parser.add_argument(
        "--marks",
        metavar="LOG",
        help="with --geocode: take the times of crossings that have none from this log's "
        "button marks, so the walking pace can check what OpenStreetMap answered",
    )
    parser.add_argument(
        "--proxy",
        metavar="URL",
        help="with --geocode: send the one request through a SOCKS5 proxy "
        "('socks5://127.0.0.1:9050' for Tor). The proxy resolves the hostname, never this "
        "machine, and if it cannot be reached nothing is sent. ALL_PROXY and the rest of "
        "the environment are deliberately never read. Needs the socks extra: "
        'uv tool install "enodia[socks]", or uv sync --extra socks in a clone',
    )
    parser.add_argument(
        "--geotag",
        nargs=3,
        metavar=("LOG", "NOTEBOOK", "GPS"),
        help="give every crossing in a notebook the coordinates a GPS carried on the walk "
        "had as the crossing was passed, timed as --reconcile times it, and write a second "
        "notebook beside it; the original is never touched. GPS is gpsd's JSON, one report "
        "per line, as gpspipe -w or asterpipe up --log writes it. Nothing goes online",
    )
    parser.add_argument(
        "--notebook-from-gps",
        nargs=2,
        metavar=("LOG", "GPS"),
        help="write the notebook of a walk nobody noted the corners of, from a GPS that was "
        "logging beside it: a crossing for each corner of --streets it went past, at the moment "
        "it was nearest, and a mark wherever the walk left the way between two of them. The "
        "button's marks in the log add the corners the GPS missed. The GPS is read as --geotag "
        "reads it. Nothing goes online",
    )
    parser.add_argument(
        "--names-from",
        metavar="NOTEBOOK",
        help="with --notebook-from-gps: a notebook with coordinates whose corners keep the names "
        "they have in it, so that a map joins the blocks of both outings",
    )
    parser.add_argument(
        "--shape",
        metavar="LOG",
        help="say where a walk was back somewhere it had been, and draw the way it went with "
        "--svg, from nothing but which networks were heard and when: no notebook, GPS, map or "
        "levels. The shape has no north and no metres until --corners puts it on the ground. "
        "Says so instead of drawing when the walk was too short or hardly ever back",
    )
    parser.add_argument(
        "--corners",
        metavar="NOTEBOOK",
        help="with --shape: a notebook with the coordinates of four crossings or more, not all "
        "of them along one line, to put the shape on the ground by, and to see how far off each "
        "of them it is",
    )
    parser.add_argument(
        "--trust-clock",
        action="store_true",
        help="with --geotag, --notebook-from-gps or --gps: place what the clocks leave the moment "
        "of in doubt too, instead of leaving it out",
    )
    parser.add_argument(
        "--export-public",
        nargs=2,
        metavar=("LOG", "NOTEBOOK"),
        help="write a publishable copy of one outing: the addresses and names of other "
        "people's networks substituted, the crossings renamed, the clock and the map moved "
        "to an artificial origin (the streets stay where they are with --keep-places). Both "
        "files together, because a notebook of real street corners says where you walked "
        "whatever the log says",
    )
    parser.add_argument(
        "--ssid",
        choices=("remove", "pseudonym", "keep"),
        default="remove",
        help="with --export-public: what to do with the names of the networks. Removed by "
        "default, since a name is chosen by a person and often says which person",
    )
    parser.add_argument(
        "--keep-places",
        action="store_true",
        help="with --export-public: leave the crossings named and placed as they are, and "
        "substitute only the networks. The route is then on the map for anyone to see, and so "
        "is roughly where each access point along it stands; the clock is moved all the same",
    )
    parser.add_argument(
        "--keep-time",
        action="store_true",
        help="with --export-public: leave every time as it was recorded instead of moving the "
        "walk to 1970-01-01, so the date and the hour of each step of it are published "
        "(default: the intervals kept and the day moved)",
    )
    parser.add_argument(
        "--keep-equipment",
        action="store_true",
        help="with --export-public or --dataset-export: publish what the walk was made with, "
        "as its log says it: each card with its firmware and its antennas, the Wi-Fi daemon, "
        "the system and its kernel, what --equipment said, and of each scan what it asked for, "
        "every channel it swept and how long it took. That is what a walk made with other "
        "equipment is set against (--compare), and it tells the make of the laptop and, by the "
        "channels its card may tune to, which part of the world it was in (default: left out)",
    )
    parser.add_argument(
        "--mac-shaped",
        action="store_true",
        help="with --export-public: write substituted addresses as locally administered MACs "
        "rather than as ap-1c8a74f992ae, for tools downstream that insist on the shape",
    )
    parser.add_argument(
        "--key-file",
        metavar="FILE",
        help="with --export-public: the key the pseudonyms are made with. Made once in "
        "$XDG_CONFIG_HOME/enodia by default, and kept, so that two exports months apart give "
        "the same network the same pseudonym",
    )
    parser.add_argument(
        "--assistant",
        action="store_true",
        help="a guided menu over these same commands: it walks you through capturing, "
        "writing the notebook from a GPS, reconciling, adding to the map and locating, one "
        "decision per screen, and runs exactly what the flags run. --gps, --streets and "
        "--live-map name the files it is to use. Needs a terminal to ask on",
    )
    parser.add_argument(
        "--outing",
        nargs="+",
        action="extend",
        dest="outings",
        metavar="TOKEN",
        help="with --reconcile or --map-add: which walk of the log to read, when the file "
        "holds more than one. `--log walk.jsonl` reused every week appends to the same "
        "pages, and a notebook is one walk's. The last walk in the file by default, and "
        "which one that was is printed whenever there is a choice. With --map-split: the walks "
        "of the map to take, as many as there are, each by how its name begins or by how the "
        "time it began at does, such as 2026-09 or 2026-09-05T17",
    )
    # The one walk of a log, where that is what is asked for (`carry_out`).
    parser.set_defaults(outing=None)
    parser.add_argument(
        "--streets",
        metavar="FILE",
        help="the blocks as OpenStreetMap draws them. With --geocode it is written, from the "
        "same one request the crossings came out of. With --reconcile or --map-add it is "
        "read, and every scan is placed along the street instead of on the straight line "
        "between two crossings, which is what happens without it. With --shape --corners it is "
        "what the shape is drawn on",
    )
    parser.add_argument(
        "--surroundings",
        action="store_true",
        help="with --geocode --streets: a second request for the neighbourhood around what was "
        "found, the buildings, the water, the parks and squares and every named street, so that "
        "--svg, --live-map and --tui can draw it. Asked for separately because the box to ask "
        "about is not known until the crossings are",
    )
    parser.add_argument(
        "--svg",
        metavar="FILE",
        help="with --reconcile: draw the walk as a plan, from the OpenStreetMap geometry in "
        "--streets. No tiles: it is written once and opens with nothing fetched. Needs "
        "coordinates on the crossings. With --shape: draw the way the walk went, on that same "
        "geometry when it has --corners",
    )
    parser.add_argument(
        "--svg-names",
        action="store_true",
        help="with --svg: write each pinned network's name beside its dot, in small type",
    )
    parser.add_argument(
        "--overpass-url",
        default=OVERPASS_URL,
        metavar="URL",
        help="with --geocode: the Overpass endpoint to ask (default: %(default)s)",
    )
    parser.add_argument(
        "--max-speed",
        type=float,
        default=None,
        metavar="M_PER_S",
        help="how fast you move, at most, in metres per second: with --geocode the pace above "
        "which a stretch is taken for a wrong lookup rather than a fast walk, to raise for an "
        "outing on a bicycle; with --locate --watch, or --locate LOG --gps, the most your speed "
        "is taken for, when --travel has it wrong (default: "
        f"{MAX_WALKING_SPEED_MS:g}, and with --travel {TRAVELS['bicycle'].max_speed_ms:g} "
        f"{TRAVELS['bicycle'].said} and {TRAVELS['car'].max_speed_ms:g} {TRAVELS['car'].said})",
    )
    parser.add_argument(
        "--map",
        metavar="FILE",
        default=None,
        help="the fingerprint map to build or look yourself up in "
        "(default: $XDG_DATA_HOME/enodia/map/map.jsonl)",
    )
    parser.add_argument(
        "--map-add",
        nargs=2,
        metavar=("LOG", "NOTEBOOK"),
        help="reconcile an outing and add its scans to the map, as fingerprints of the "
        "places they were taken from; an outing already in the map is not added twice",
    )
    parser.add_argument(
        "--map-merge",
        nargs="+",
        metavar="FILE",
        help="put the walks of other maps into the map, which is made if it is not there, and "
        "leave those as they are. A walk that is in several of them goes in once: each scan of "
        "it as the map that was put right last has it (--replace), and where none was, as it is "
        "known to be nearer to where it was. In whatever order they go in, it is the same map",
    )
    parser.add_argument(
        "--replace",
        action="store_true",
        help="with --map-add: where the outing is in the map already, take out what the map has "
        "of it and put this in its place, as after a corner of its notebook was put right. With "
        "--map-merge: have each walk that both have where the other map has it",
    )
    parser.add_argument(
        "--from",
        dest="given_by",
        metavar="NAME",
        help="with --map-add or --map-merge: who the walks that go in are from, for the map to "
        "say it, as --map-blame then does. One that was there already, or that says who it is "
        "from, stays as it is. With --map-split: take the walks that the map says are from them",
    )
    parser.add_argument(
        "--map-diff",
        metavar="FILE",
        help="say what the map and FILE, another one, do not have alike: the walks that only one "
        "of the two has, and of each that both have, how many of its scans are in two places, "
        "which corners were noted at another time and which of the two times fits. Neither map is "
        "touched, and neither has to have its logs or its notebooks at hand",
    )
    parser.add_argument(
        "--map-split",
        metavar="FILE",
        help="take some of what is in the map out of it and put it in FILE, a map that is made "
        "for it, which --map-merge puts back: the walks that --outing names, the ones --from "
        "somebody, what was heard --on a street, or what is all of those at once",
    )
    parser.add_argument(
        "--on",
        nargs="+",
        action="extend",
        metavar="WORD",
        help="with --map-split: take what was heard down the street with these words in its name, "
        "or between two corners with them, which is what --map-blame says of the same words",
    )
    parser.add_argument(
        "--copy",
        action="store_true",
        help="with --map-split: leave the map as it is, and have FILE as a copy of that part",
    )
    parser.add_argument(
        "--map-upgrade",
        nargs="*",
        metavar="PATH",
        help="find out where each walk in the map came from, for a map that an Enodia up to "
        "0.16.0 made and that does not say: from which log and notebook, along which streets, "
        "by which pace. Each PATH is one of those files or a folder that has some; without any, "
        "they are looked for where the walks are logged, beside the map and here. No "
        "fingerprint is moved by it",
    )
    parser.add_argument(
        "--map-blame",
        nargs="*",
        metavar="WORD",
        help="say which walks a map has what it has from, down to the lines of their logs and "
        "notebooks. By itself, the outings in it, and which of its stretches rest on one of "
        "them alone, or on an old one. With the words of a street, or of two that cross, every "
        "pass down it. With --locate, the passes that the answer rests on, and what it would be "
        "without each outing. The logs are looked for in --dir, beside the map and here, and so "
        "are the datasets, by whose manifests it says which of them has each file",
    )
    parser.add_argument(
        "--locate",
        nargs="?",
        const="",
        default=None,
        metavar="LOG",
        help="scan now and say where on the map you are, or, given a log, locate its last "
        "scan, or with --gps or --tui every one of them; says so instead of guessing when nothing "
        "in view matches the map",
    )
    parser.add_argument(
        "--at",
        metavar="SCAN",
        help="with --locate LOG: the answer that a run had after this scan of it, and not the one "
        "of its last, by its number or by the time it was, HH:MM[:SS]. It is worked out as "
        "--locate --watch does it, with the walk left out of the map if it is there. With --tui, "
        "go through the log from there on",
    )
    parser.add_argument(
        "--as-recorded",
        action="store_true",
        help="with --locate LOG and --gps, --tui or --at: the answers that the run gave as it "
        "went, which --locate --watch --log FILE keeps in the log, and the options it had at each "
        "scan. Without it they are worked out again, all of them with the options given here",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="with --locate and no LOG: keep scanning every --interval seconds and say where "
        "you are as it changes; --cycles bounds it, Ctrl+C stops it, --log FILE records it, "
        "and --live-map FILE draws it on a page, or --tui on the terminal",
    )
    parser.add_argument(
        "--tui",
        action="store_true",
        help="with --locate LOG: go through the log on the terminal, scan by scan, back and forth, "
        "on a map and with what each answer was given on. Every scan is located as --locate "
        "--watch does it, while you look at the first ones. With --locate --watch: the same of "
        "the run as it goes, instead of a line for each scan. With --gps, against where the GPS "
        "was, and with --streets, on the streets around the map. With neither: choose there "
        "which of the two, and the map, the walk, the GPS and the streets, from the ones that "
        "are found",
    )
    parser.add_argument(
        "--tui-title",
        metavar="TEXT",
        help="with --tui, show this heading in place of the file name, for example a town",
    )
    parser.add_argument(
        "--travel",
        choices=[*TRAVELS, AUTO],
        default="foot",
        help="with --locate --watch, --locate LOG --gps or --assistant: how you are going. The "
        "pace of a walk leaves the answers some thirty metres behind a car, so in one, and on a "
        "bicycle, they give way to the scans sooner, and are said to be further off. With auto "
        "the run works out which of them it is by how fast the answers move, and takes some "
        "forty seconds to notice that you got in (default: foot)",
    )
    parser.add_argument(
        "--no-walking-pace",
        dest="walking_pace",
        action="store_false",
        help="with --locate --watch, or --locate LOG --gps: take each scan's place along the "
        "stretch as it comes, instead of keeping the answers to the pace of --travel "
        "(default: kept)",
    )
    parser.add_argument(
        "--live-map",
        metavar="FILE",
        help="with --locate --watch: write a page every cycle showing where you are on the "
        "map and what the run is doing, to open once in a browser and leave open, since it "
        "reloads itself; with "
        "--streets it draws the streets and whatever --surroundings brought too",
    )
    parser.add_argument(
        "--check-map",
        action="store_true",
        help="hold out each walk in the map in turn, locate its scans from the rest, and "
        "report how far off it was, with and without the signal",
    )
    parser.add_argument(
        "--card-offset",
        type=float,
        default=0.0,
        metavar="DB",
        help="with --check-map: hear every held-out scan as a card reading DB decibels above "
        "the map's would (below, when negative), to see what another card costs each way of "
        "matching and what calibrating on the run wins back (default: the same card)",
    )
    parser.add_argument(
        "--compare",
        nargs="+",
        metavar="LOG",
        help="set two logs of one walk against each other, made at once with two sets of "
        "equipment, or the two cards of one log of a walk made with both: what each says it "
        "was made with, how each scanned and what it heard, and how many decibels apart the "
        "two heard the same networks at the same moments. With --map FILE, also where a run "
        "on that map would have had you with each, second by second, and with --gps how far "
        "each was from it. How the clocks of two logs stood is worked out from what both "
        "heard, and the second is read by the clock of the first",
    )
    matching = parser.add_argument_group(
        "matching a scan against the map",
        "The defaults are the ones to use. One marked (legacy) is how Enodia did it before, and "
        "one marked (experimental) has not done better than the default: they are kept to be "
        "compared with it, by --check-map.",
    )
    matching.add_argument(
        "--along",
        choices=["levels", "matches"],
        default="levels",
        help="how the place along the stretch is found: 'levels' is the point of the block where "
        "how near each network sounds is most like what the scan hears; 'matches' (legacy) is "
        "the middle of the fingerprints that matched, which between two days was 24 m off on "
        "average where 'levels' was 13 m off (default: levels)",
    )
    matching.add_argument(
        "--match",
        choices=["networks", "signal"],
        default="networks",
        help="what a fingerprint is matched on: 'networks' is which ones are in view; 'signal' "
        "(experimental) is also how strong they came in, which between two days gave no answer "
        "to 77%% of the scans, where 'networks' gave none to 9%% (default: networks)",
    )
    matching.add_argument(
        "--weigh",
        choices=["rarity", "alike"],
        default="rarity",
        help="what a network in view counts for when matched: 'rarity' weighs each by how "
        "rare it is in the map, so a router heard everywhere says less than one heard on "
        "one block; 'alike' (legacy) counts them all the same, which did about as well on three "
        "real outings (default: rarity)",
    )
    matching.add_argument(
        "--sequence",
        choices=["tie", "path"],
        default="tie",
        help="with --locate LOG, --locate --watch or --check-map: what the scans before the last "
        "one do. 'tie' settles a tie between two stretches; 'path' (experimental) chooses the "
        "likeliest path through all of them and can overrule the last scan, which did about as "
        "well on three real outings (default: tie)",
    )
    dataset_cli.add_arguments(parser)
    return parser


def make_voice(name: str) -> BackgroundVoice:
    """Voice for the `--voice` choice, speaking from its own thread.

    Speech never blocks the scan loop: the loop is what sets how finely the
    route is sampled, and saying a handful of network names costs more than a
    whole scan cycle.
    """
    if name == "none":
        return BackgroundVoice(VoiceController())
    if name == "espeak":
        return BackgroundVoice(VoiceController(ESpeak()))
    voice = default_voice()
    if voice is None:
        print("No speech engine found (espeak-ng or espeak): printing instead of speaking.")
    return BackgroundVoice(VoiceController(voice))


def use_color() -> bool:
    """Colour for a terminal only, and never when NO_COLOR is set (no-color.org)."""
    return sys.stdout.isatty() and not os.environ.get("NO_COLOR")


def make_button(choice: str) -> ButtonMarker | None:
    """The marker for the `--button` choice, or None when there is nothing to listen to."""
    if choice == "off":
        return None
    if choice == "auto":
        devices = find_button_devices()
        return ButtonMarker(devices) if devices else None
    # With what the kernel says it is, where it says so: the preflight goes by that.
    known = {str(device.path): device for device in list_input_devices()}
    return ButtonMarker([known.get(os.path.realpath(choice), choice)], keys=None)


def start_button(choice: str, monitor: WifiMonitor, voice: BackgroundVoice, lang: str) -> None:
    """Take the presses of the button as marks, and say whether there is one to press.

    What the preflight says of it, printed. And aloud, since the next chance to find out is the
    first corner, with the laptop in a bag.
    """
    if choice == "off":
        return
    button = make_button(choice)
    opened: list[Path] = []
    if button is not None:
        with suppress(PermissionError):  # which is in the line printed here
            opened = button.open()
        if opened:
            monitor.use_button(button)
    pressing = pressing_the_button(button, opened, choice)
    print(f"Button: {pressing.detail}", flush=True)
    if pressing.step is not None and pressing.step.fixes:
        print("enodia --preflight --fix can let you read it.", flush=True)
    if pressing.status == OK:
        voice.say("Button ready", lang=lang)
    elif counted_on(button, choice):
        voice.say("Button unavailable", lang=lang)
    else:
        voice.say("No headset button", lang=lang)


def sweep_of(args: argparse.Namespace) -> str:
    """Which channels the scans of the walk, of `--locate --watch` and of the walk the
    preflight checks for sweep: what `--sweep` asked for, or else the busy ones, unless
    `--no-fresh` reads the daemon's view, which asks for no sweep to plan."""
    if args.sweep is not None:
        return args.sweep
    return "busy" if args.fresh else "all"


def equipment_of(args: argparse.Namespace) -> str | None:
    """What `--equipment` said, on one line, or None where it said nothing."""
    return " ".join((args.equipment or "").split()) or None


def walker_of(args: argparse.Namespace) -> str | None:
    """Who `--walker` said is walking, on one line, or None where it said nobody."""
    return " ".join((args.walker or "").split()) or None


def given_by(args: argparse.Namespace) -> str | None:
    """Who `--from` said that the walks are from, on one line."""
    return writable(" ".join((args.given_by or "").split())) or None


def recording_log(path: Path, args: argparse.Namespace) -> NetworkLog:
    # Before the cards are described: it is what each of them is named by.
    _, told = cards_key()
    if told:
        print(told, flush=True)
    settings = capture_settings(
        args.interface,
        sweep_of(args),
        args.interval,
        args.fresh,
        equipment_of(args),
        walker_of(args),
    )
    return NetworkLog(
        path,
        capture=settings,
        cards=partial(described_cards, args.interface),
        number=interface_number,
    )


@contextmanager
def staying_awake(voice: BackgroundVoice, lang: str) -> Iterator[None]:
    """Keep the laptop awake while a run goes on, and print what shutting its lid does.

    Said aloud as well where that may put the laptop to sleep, which is to be known before
    the lid is shut and not after.
    """
    with kept_awake() as refused:
        lid = shutting_the_lid(refused)
        print(f"Lid: {lid.detail}", flush=True)
        if lid.status != OK:
            voice.say("Closing the lid may suspend the laptop", lang=lang)
        yield


def say_location(voice: BackgroundVoice, found: Location | None, lang: str, names: str) -> None:
    """Say where you are, the crossing names in the language network names are read in.

    The same split the monitor makes: a crossing in Montevideo is no more English
    than a network called "Casa Rivas" is. Whoever is there to hear it knows which of two
    towns they are in, and that is not read out to them.
    """
    if found is None:
        voice.say("Not on the map", lang=lang)
        return
    place = found.place
    mark = found.corner
    if mark is None:
        start, end = map(plain_name, place.stretch)
        voice.say(f"{start} to {end}", lang=names)
        voice.say(f"{round(place.fraction * 100)} percent", lang=lang)
    else:
        voice.say(plain_name(mark), lang=names)
    if found.uncertain:
        voice.say("Uncertain", lang=lang)


def spoken(found: Location | None) -> tuple[str, object] | None:
    """What the voice says a place is: the corner when at one, the stretch otherwise.

    What `--watch` compares to decide whether there is something new to say.
    The stretch alone got it wrong at a corner: walking through one is leaving
    one stretch for the next at the same place, and the corner was said a
    second time for a walk that had not moved.
    """
    if found is None:
        return None
    mark = found.corner
    return ("corner", folded(mark)) if mark is not None else ("stretch", found.place.key)


def run_watch(
    args: argparse.Namespace,
    map_file: Path,
    known: Sequence[Fingerprint],
    voice: BackgroundVoice,
    shown: Callable[[Path], object] | None = None,
    sealed: str | None = None,
) -> int:
    """`--locate --watch`: a fresh scan every interval, and where each one puts you.

    Each scan is placed with the ones before it, the way a log's last scan is,
    so a tie is settled by the walk as it happens. One line is printed per
    scan. Speech is for what changes: a new stretch or a corner reached, or the
    map losing you or finding you again, is said in full through
    `say_location`, and another tenth of the way along the same stretch is a
    status line, said only when the voice is free, since a percentage said late
    is another place. What counts as new is what would be said (`spoken`), so a
    corner walked through from one stretch to the next is said once. The loop
    keeps the walk's own cadence, sleeping only what is left of `--interval`
    after the scan and the lookup, and a fresh scan of every channel takes
    about five seconds per card, so a shorter interval is kept only where the
    cards sweep what fits in it, as `--sweep busy` has them do. A blocked radio
    costs the cycle and nothing else, as on the walk: the run keeps what it
    knew, "Radio blocked" is said once and "Scanning again" when it comes back.

    Whether you are on the map at all goes by the last scans together and not by
    one (`OnTheMap`). A round of a few channels hears a handful of networks and
    can match nothing between two rounds that do, and the run said "Not on the
    map" and named the street again a second later. So over the first scans that
    match nothing the last answer is held: nothing is said, and the page goes on
    showing it and says why. And a block or two past the map a scan now and then
    still matches a little, and was drawn a hundred metres from where it was
    taken. So once the map has lost you, a scan that matches something is not
    shown until the last fifteen seconds match well enough. The line printed for
    each scan still says what that scan found, and whether the run goes by it. A
    blocked radio, which has greyed the answer on the page already, starts this
    again.

    With `--sweep busy`, the default, the cards' rounds are planned as a walk's
    are, by one `ChannelPlanner` for the whole run: a third of the channels a
    round, or as many as fit in the interval when one is asked for, the ones
    with networks close by most often, and every one within `channels.REVISIT`
    seconds where there is room. With none asked for, the interval the run
    keeps is the one the planner chooses for those rounds, and the page reloads
    as often. A daemon that sweeps every channel whatever it is asked is said
    only to one who asked for `--sweep busy`, as on the walk. A fingerprint is
    everything in view at one place, and a round of six channels is not that,
    so every scan is located filled in from the scans before it on the
    channels it did not sweep (`LastHeard`), the way the map's own scans were
    filled in and `--locate LOG` fills in a log. A scan of every channel has
    nothing to fill in.

    Nothing is written unless `--log FILE` names a log, and then every cycle
    goes into it in the walk's own format: one scan record of what all the
    cards heard together on the channels they swept, numbered by its cycle,
    or a `scan_failed` when the radio was blocked, so the hole is not read as
    a street with no Wi-Fi. What is written is what the scan heard, and not
    what it was filled in with, as on the walk, and the run fills in the very
    record it wrote, so the file is filled in again as the run filled it. The
    run can then be located again from the file, against another map or with
    other flags. So the file says which map and which flags this run had, on
    its first scan (`ways`): the map by its name and by `sealed`, the SHA-256 of
    the file `known` was read out of. It says them again on the first scan after
    somebody has the run go about its answers otherwise. And after each scan it says what the run
    said (`answer`), which is what another map or other flags are then set
    against. The scan is written before anything is made of it, and the answer
    once there is one. Lines are flushed as they are printed, since a run piped
    into `tee` is a run somebody is watching.

    Each answer's place along its stretch is kept to a walking pace by `Pace`,
    so the dot moves the way somebody walks and not the way one scan after
    another lands; `--no-walking-pace` takes each scan as it comes. `--travel`
    has it a bicycle's pace or a car's, and the answers further off. With
    `--travel auto` the run works out which (`Speedometer`), and says so each
    time that it changes.

    With `--match signal` the card is calibrated against the map on the run
    (`Calibration`): each scan teaches it where the level-free matching is sure,
    and once it knows, the levels are corrected before they are compared, and
    it says so. What `--log` records is what the card heard, uncorrected.

    `--live-map FILE` is the same run drawn: every cycle the page is written
    again, beside the target and renamed onto it, with the last `TRAIL`
    answers behind the current one, the streets it may be on around it
    (`band_of`), and a panel of what the run is doing (`telemetry`).
    A cycle whose radio was blocked is drawn too, the last place
    greyed and the panel saying since when, rather than left showing the last
    answer as the current one. A map without coordinates has nothing to draw
    on, and says so before the radio is asked anything. `shown` is handed the
    page once, when the first one has been written and there is something to open.

    `--gps FILE` sets the run against the GPS that is writing that log beside it
    (`LiveCheck`): the page has the GPS on it and how far off it was, and the
    report `--locate LOG --gps` gives of a log comes when the run ends. It is told
    each answer once there is one, so nothing the GPS says can reach the next.

    `--tui` is the run on the whole terminal instead of a line for each scan
    (`on_the_terminal`): the map, the panel and the GPS, with every scan before to
    go back to. The screen is seen to while the run waits, for the radio or for the
    next cycle, and the rest of it is as it is without one: what is said, what is
    logged and what the page shows. From it somebody can have the run scan
    otherwise (`change`), or go about its answers otherwise (`go_by`): then another
    run takes over, from where one that had gone about them so all along would be
    (`Followed`), and answers the next scan. What was answered before is left as it was.
    """
    blocked_since: str | None = None
    cycle = 0
    planner = ChannelPlanner(args.interval, asked_for=args.sweep is not None)
    # How it scans, and how it is to scan from the next one on, once somebody changes it.
    scanning = to_come = Scanning(sweep_of(args), args.interval, voice.available)

    def interval() -> float:
        """Seconds from the start of one cycle to the start of the next, as they stand: the
        ones asked for, the walk's own when none were, or with `--sweep busy` and none asked
        for, the ones the planner has chosen so far for the rounds it plans."""
        if scanning.sweep == "busy":
            return planner.interval
        return INTERVAL if scanning.interval is None else scanning.interval

    def change(to: Scanning) -> str:
        """Have the run scan in another way, and say what comes of asking for it.

        The scan that is going on ends as it was asked for, and the planner is its own
        until then."""
        nonlocal to_come
        before, to_come = to_come, to
        voice.mute(not to.voice)
        if (to.sweep, to.interval) == (before.sweep, before.interval):
            return f"The voice is {'on' if to.voice else 'off'}."
        if to.sweep == "busy" and planner.cannot:
            return "The Wi-Fi daemon cannot be told what to sweep: each scan is of every channel."
        return "It scans like that from the next scan on."

    def take_the_change() -> None:
        """Scan from here on as somebody asked, and have the log say so."""
        nonlocal scanning
        before, scanning = scanning, to_come
        if (scanning.sweep, scanning.interval) == (before.sweep, before.interval):
            return
        planner.ask_for(scanning.interval)
        if log is not None:
            log.captures(
                capture_settings(
                    args.interface,
                    scanning.sweep,
                    scanning.interval,
                    args.fresh,
                    equipment_of(args),
                    walker_of(args),
                )
            )

    def as_logged(ways: Ways) -> dict[str, Any]:
        """How the run goes about its answers, and on which map, as its log says it."""
        return {"map": {"file": map_file.name, "sha256": sealed}, **ways_to_json(ways)}

    def go_by(to: Ways) -> LiveRun:
        """Have the run go about its answers otherwise from the next scan on, and its log
        say so on that scan.

        The run that takes over is where one that had gone about them so would be by now
        (`Followed`), and what was said before stands. It is handed back, for whoever looks
        at the run to ask it what they asked the one before."""
        nonlocal going
        if to.travel is None and not mapped_places(known):
            raise RunCheckError("the map has no coordinates to tell how fast you go by")
        followed.go_by(to)
        # Of a run that works out how somebody goes, nobody has been told anything yet.
        going = to.travel or ON_FOOT
        if log is not None:
            log.goes_by(as_logged(to))
        return followed.run

    last_heard = LastHeard()
    # How many channels the last scan swept, and how many its look covers once
    # filled in, for the panel; None when there was nothing to fill in.
    filled: tuple[int, int] | None = None
    ways = ways_of(args)
    # The run, which is another once somebody has it go about its answers otherwise.
    followed = Followed(ways, known, time.monotonic)
    run = followed.run
    live = None if args.live_map is None else Path(args.live_map)
    drawn = None
    trail: deque[tuple[float, float]] = deque(maxlen=TRAIL)
    trail_at = 0.0  # when the last of it was put there, by the run's clock
    if live is not None and not mapped_places(known):
        print(f"error: {map_file}: no coordinates to draw", file=sys.stderr)
        return 1
    if ways.travel is None and not mapped_places(known):
        print(f"error: {map_file}: no coordinates to tell how fast you go by", file=sys.stderr)
        return 1
    if live is not None or args.tui:
        try:
            drawn = streets_behind(args.streets)
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
    beside = None
    if args.gps is not None:
        try:
            beside = LiveCheck(Blocks(known), LiveGps(args.gps), time.monotonic(), args.trust_clock)
        except (GeotagError, OSError, RunCheckError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"Setting each answer against the GPS in {args.gps}", flush=True)
    log = None if args.log is None else recording_log(Path(args.log), args)
    if log is not None:
        log.goes_by(as_logged(ways))
        print(f"Recording scans to {log.path}", flush=True)
    if live is not None:
        print(f"Live map at {live}: open it in a browser", flush=True)
    # The panel's line for the log, which is the same every cycle.
    recording = [] if log is None else [f"Recording scans to {log.path}"]
    # What is said is on the screen where there is one.
    voice.prints = not args.tui
    # The stretches' lines, for the band to be drawn on: the pace's own when it
    # keeps the answers to them.
    lines = run.pace.lines if run.pace is not None else stretch_lines(known)

    def draw(
        target: Path,
        found: Location | None,
        said: str,
        notes: Sequence[str],
        band: Band | None = None,
        *,
        held: bool = False,
    ) -> None:
        """This cycle's page, written beside the target and renamed onto it.

        `notes` are of the scan and its answer, and the lines of the GPS and of
        the log, which every page has, come after them. Between them, without an
        answer, is how old the grey dot is. Nothing else on the page says so, and
        somebody walking is some way from it in half a minute.

        `held` is for an answer held over a scan that matched nothing, which is not
        a step of the walk, is not added to the trail again and is drawn in doubt.
        """
        nonlocal trail_at
        where = None if found is None or held else found.place
        if where is not None and where.lat is not None and where.lon is not None:
            trail.append((where.lat, where.lon))
            trail_at = time.monotonic()
        if found is None and trail:
            age = how_long(time.monotonic() - trail_at)
            notes = [*notes, f"The grey dot is the last place known, {age} ago"]
        fix = None if beside is None else beside.here
        page = live_map(
            known,
            found,
            trail,
            said,
            drawn,
            interval(),
            notes=[*notes, *([] if beside is None else gps_state(beside)), *recording],
            written=time.time(),
            band=band,
            gps=None if fix is None else ((fix.lat, fix.lon), fix.eph),
            held=held,
        )
        # A name nobody can guess, made with O_EXCL, for the reason the map's
        # own temporary is. A fixed name beside the page, opened for writing
        # every five seconds, is a path anybody else who can write in that
        # directory can leave a link waiting under, and the page was then
        # poured through the link into whatever it pointed at. O_EXCL refuses a
        # path that is already there, a link included. The mode is still what
        # the umask says: this one is a page for a browser to open.
        part = target.with_name(f".{target.name}.{secrets.token_hex(8)}.part")
        handle = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as f:
                f.write(page)
            # Renamed into place, so a browser reloading mid-write reads the
            # page before or the page after and never half of one.
            os.replace(part, target)
        finally:
            # Gone already after a move that worked, and not left lying beside
            # the page after one that did not.
            part.unlink(missing_ok=True)
        nonlocal shown
        if shown is not None:
            shown(target)
            shown = None

    # The last scan's record, which says when it was for the GPS to be asked where, and
    # which start of the machine that counts from where there is no log to say so.
    scan = LogRecord(event=SCAN_EVENT)
    boot = boot_id()

    def fresh(watching: Watching | None) -> Iterator[InView]:
        nonlocal blocked_since, cycle, filled, scan
        wait: Callable[[float], object] = time.sleep if watching is None else watching.rest
        while args.cycles <= 0 or cycle < args.cycles:
            started = time.monotonic()
            cycle += 1
            if to_come != scanning:
                take_the_change()
            ask = partial(scan_now, args.interface, planner if scanning.sweep == "busy" else None)
            try:
                heard = ask() if watching is None else watching.during(ask)
            except RadioBlocked as exc:
                stamp = time.strftime("%H:%M:%S")
                if watching is None:
                    print(f"Cannot scan: {exc}", flush=True)
                if log is not None:
                    failed = log.record_scan_failed(None, str(exc), cycle)
                else:
                    failed = record_now(
                        SCAN_FAILED_EVENT, reason=str(exc), cycle=cycle, boot_id=boot
                    )
                if blocked_since is None:
                    voice.say("Radio blocked", lang=args.lang)
                    blocked_since = stamp
                followed.blocked()
                if beside is not None:
                    beside.add(failed, None, time.monotonic())
                if watching is not None:
                    watching.tape.add(moment_of(followed.run, failed, None), time.monotonic())
                if live is not None:
                    # Drawn all the same: left alone, the page would go on
                    # showing the last answer as the current one.
                    notes = [f"Radio blocked since {blocked_since}"]
                    draw(live, None, f"{stamp}  Cannot scan: {exc}", notes)
            else:
                # The record the log keeps, or the one it would keep, with the
                # time it would have: what `--locate LOG` reads back and fills
                # in is then what this run filled in.
                if log is not None:
                    scan = log.record_scan(
                        heard.networks,
                        cycle=cycle,
                        swept=heard.swept,
                        asked=heard.asked,
                        took=heard.took,
                        heard_by=heard.cards,
                    )
                else:
                    scan = record_now(
                        SCAN_EVENT,
                        cycle=cycle,
                        networks=list(heard.networks),
                        swept=heard.swept,
                        boot_id=boot,
                        **scan_fields(heard.asked, heard.took),
                    )
                look = last_heard.fill(scan)
                filled = None
                if look is not scan and scan.swept is not None and look.swept is not None:
                    filled = (len(scan.swept), len(look.swept))
                if blocked_since is not None:
                    voice.say("Scanning again", lang=args.lang)
                blocked_since = None
                yield InView(look.networks, look.swept)
            if args.cycles <= 0 or cycle < args.cycles:
                remaining = interval() - (time.monotonic() - started)
                if remaining > 0:
                    wait(remaining)

    announced: float | None = None
    refused = False

    def tell_of_the_card(calibration: Calibration) -> None:
        """What the run has learned of the card, the first time and when it changes."""
        nonlocal announced, refused
        offset, measured = calibration.offset, calibration.measured
        if offset is not None and (
            announced is None or abs(offset - announced) >= CALIBRATION_NEWS_DB
        ):
            print(card_reads(offset), flush=True)
            announced = offset
        elif offset is None and measured is not None and not refused:
            print(card_refused(measured), flush=True)
            refused = True

    going = run.travel  # as whoever is following the run knows it
    previous: Location | None = None
    first = True
    # The page's line for the last answer, which it keeps while the answer is held.
    headline = ""
    status = 0
    looked_at = nullcontext()
    if args.tui:
        title = f"live on {map_file.name}"
        looked_at = on_the_terminal(
            run,
            args.tui_title or (title if log is None else f"{title}, into {log.path.name}"),
            drawn,
            beside,
            lambda: max(3 * interval(), LATE_S),
            None if log is None else log.record_flag,
            scanning,
            change,
            ways,
            go_by,
        )
    try:
        with staying_awake(voice, args.lang), looked_at as watching:
            # One answer for each scan as it is handed in, which is what keeps `cycle`, `scan`
            # and `run.look` those of the scan each answer is for. The run is the one there is
            # by then: another may have taken over while the scan was waited for.
            for look in fresh(watching):
                step = followed.answer(look)
                run = followed.run
                if log is not None:
                    log.record_answer(cycle, said_of(run, step))
                if run.calibration is not None:
                    tell_of_the_card(run.calibration)
                if run.travel is not going:
                    going = run.travel
                    print(f"You seem to be going {going.said}", flush=True)
                found, here = step.found, step.shown
                if beside is not None:
                    beside.add(scan, here, time.monotonic())
                    if beside.scans == 1 and not beside.gps.fixes:
                        # The one time there is still something to be done about it, and
                        # without a page there is nowhere else that says it.
                        print(
                            f"No position from the GPS yet: is it writing to {args.gps}?",
                            flush=True,
                        )
                if watching is not None:
                    watching.tape.add(moment_of(run, scan, step), time.monotonic())
                stamp = time.strftime("%H:%M:%S")
                if found is None:
                    said = "not on the map"
                else:
                    said = found.describe() + (", uncertain" if found.uncertain else "")
                if watching is None:
                    weak = ", not enough to go by" if found is not None and here is None else ""
                    print(f"{stamp}  {said}{weak}", flush=True)
                if found is None and here is not None:
                    # Held: nothing is said, and the page goes on showing the last
                    # answer and says why, until a scan matches again or the run
                    # is no longer on the map.
                    if live is not None:
                        told = telemetry(
                            cycle,
                            run.look.networks,
                            run.mapped,
                            here,
                            run.pace,
                            run.calibration,
                            travel=going,
                            filled=filled,
                            standing=run.standing,
                        )
                        draw(live, here, headline, told, band_of(here, lines), held=True)
                    continue
                if here is None:
                    found, said = None, "not on the map"
                headline = f"{stamp}  {said}"
                if live is not None:
                    band = None if found is None else band_of(found, lines)
                    told = telemetry(
                        cycle,
                        run.look.networks,
                        run.mapped,
                        found,
                        run.pace,
                        run.calibration,
                        travel=going,
                        filled=filled,
                        standing=run.standing,
                    )
                    draw(live, found, headline, told, band)
                if first or spoken(found) != spoken(previous):
                    say_location(voice, found, args.lang, args.ssid_lang)
                elif found is not None and found.corner is None and previous is not None:
                    if int(found.place.fraction * 10) != int(previous.place.fraction * 10):
                        voice.say(
                            f"{round(found.place.fraction * 100)} percent",
                            lang=args.lang,
                            status=True,
                        )
                previous, first = found, False
    except KeyboardInterrupt:
        print("\nStopped.")
    except OSError as exc:
        # The log and the live map are what touch the disk here, and a run that
        # cannot write them has stopped keeping what it was asked to keep.
        print(f"error: {exc}", file=sys.stderr)
        status = 1
    except EOFError:
        # The terminal is gone, and so is whoever would read what is left to say.
        return 1
    if beside is not None and beside.scans:
        try:
            beside.look(time.monotonic())
            print(f"\n{beside.report(followed.run.went)}")
        except KeyboardInterrupt:
            # A second or two for each half hour of the run, and somebody who has
            # pressed Ctrl+C once and sees nothing come presses it again.
            print("\nStopped before the report was done.")
    return status


@contextmanager
def on_the_terminal(
    run: LiveRun,
    title: str,
    streets: StreetMap | None,
    beside: LiveCheck | None,
    late_s: Callable[[], float],
    flags: Callable[[int], object] | None = None,
    scanning: Scanning | None = None,
    change: Callable[[Scanning], str] | None = None,
    ways: Ways | None = None,
    go_by: Callable[[Ways], LiveRun] | None = None,
) -> Iterator[Watching]:
    """A run on the whole terminal while it goes on, which is given back at the end of it.

    Nothing else can be written there meanwhile. What the run prints is said on the screen for
    a while, and printed once there is no screen, each line of it once. And what other programs
    complain of, as the one that speaks does of the sound card, is only left for then: it would
    be written over the map at every street that is said.

    `flags` writes in the log that somebody wants to come back to the scan of a cycle, and is
    None without a log. `scanning` is how the run scans, and `change` has it scan otherwise and
    says what comes of that. `ways` are how it goes about its answers, and `go_by` has it go
    about them otherwise, and gives the run that does.
    """
    # Imported here, as nothing else draws on a terminal.
    from enodia.terminal import Told, aside, colours_of, full_screen
    from enodia.tui import Live, Plan, Watching

    # A map that places nothing still names the blocks, and has only nothing to draw.
    placed = bool(mapped_places(run.fingerprints))
    blocks = Blocks(run.fingerprints) if beside is None and placed else None
    if beside is not None:
        blocks = beside.blocks
    told = Told()
    keys, screen, colours = sys.stdin.fileno(), sys.stdout.fileno(), colours_of(os.environ)
    plan = None if blocks is None else Plan(blocks, streets, colours)
    try:
        # Two is what a program started from here writes its errors to, whatever `sys.stderr` is.
        with aside(2), full_screen(keys, screen, colours) as drawn_on, redirect_stdout(told):
            now = time.monotonic()
            tape = Live(
                run,
                title,
                beside,
                now=now,
                told=told.lines,
                late_s=late_s,
                keep=flags,
                scanning=scanning,
                change=change,
                ways=ways,
                go_by=go_by,
            )
            yield Watching(tape, plan, drawn_on, time.monotonic)
    finally:
        with suppress(OSError):  # of a terminal that is gone
            for line in told.lines:
                print(line, flush=True)


def telemetry(
    cycle: int,
    heard: Sequence[SeenNetwork],
    mapped: AbstractSet[str],
    found: Location | None,
    pace: Pace | None = None,
    calibration: Calibration | None = None,
    *,
    travel: Travel = ON_FOOT,
    filled: tuple[int, int] | None = None,
    standing: OnTheMap | None = None,
) -> list[str]:
    """What the live map's panel says of one cycle: the scan, the answer and the walk.

    The networks counted are the ones with an address, the only ones a map can
    know. How sure the answer is, and what else it could have been, are in the
    words `--locate` prints them in, and how far off it may be is there when the
    run says it (`Location.within_m`). The pace is given only once two answers
    have measured one: a walk started again stands still, which is an assumption
    and not a speed. It is given with how somebody is taken to be going, since
    nothing else on the page says that `--travel` was left out.

    `filled` is how many channels the scan swept and how many its look covers,
    for a scan that was filled in from the ones before it: its networks are
    then the look's, some of them heard by the scans before, and it says so.

    `standing` is whether the run is on the map and what says so (`OnTheMap`).
    While `found` is the answer before scans that have matched nothing, held over
    them, the panel says so, and until when, before it says anything of that
    answer. Without an answer it says how far the last scans are from giving one,
    when they match the map at all.
    """
    keys = {network.key for network in heard if network.identified}
    known = len(keys & mapped)
    if not keys:
        scan = "no networks heard"
    elif len(keys) == 1:
        scan = f"1 network heard, which the map {'knows' if known else 'does not know'}"
    else:
        scan = f"{len(keys)} networks heard, {known or 'none'} of them in the map"
    lines = [f"Scan {cycle}: {scan}"]
    if filled is not None:
        swept, covered = filled
        lines.append(
            f"It swept {swept or 'none'} of the {covered} channels, "
            "and the rest are as the scans before heard them"
        )
    state = None if standing is None else map_state(standing)
    if state is not None:
        lines.append(state)
    if found is not None:
        lines.append(how_sure(found))
        if (near := how_near(found)) is not None:
            lines.append(near)
        if (sentence := otherwise(found)) is not None:
            lines.append(sentence)
        walking = pace.walking if pace is not None and pace.carried else None
        if walking is not None:
            lines.append(f"Going {travel.said} at {abs(walking.speed):.1f} m/s")
    if calibration is not None:
        lines.append(card_state(calibration))
    return lines


def gps_state(beside: LiveCheck) -> list[str]:
    """How far off the GPS says the run is, or why it cannot tell.

    Of the last scan that a position has arrived from after, which is one or two before
    this one, so its time is given. The average is of the answers given on the map, as
    the report's is. And how far the GPS was from the map, where the run gives no place
    or should not have given one: a place named off the map is a wrong one however near
    the GPS it is, and none named where the map has a block is one missed.
    """
    if not beside.gps.fixes:
        return ["No position from the GPS yet"]
    if beside.quiet_s > QUIET_S:
        return [f"No position from the GPS for {beside.quiet_s:.0f} s"]
    if beside.last is None:
        return []
    scan, one = beside.last
    at = "" if scan.time is None else scan.time.strftime("%H:%M:%S")
    if not isinstance(one, Compared):
        return [f"The scan of {at} is not set against the GPS: {one}"]
    lines = []
    if one.off_m is not None:
        off = f"The answer at {at} was {one.off_m:.0f} m from the GPS, the diamond"
        if len(beside.off_m) > 1:
            off += f", and {mean(beside.off_m):.0f} m on average so far"
        lines.append(off)
    if one.shown is None or one.beyond_m > ON_THE_MAP_M:
        lines.append(f"The GPS had you {one.beyond_m:.0f} m from the nearest block of the map")
    return lines


def card_reads(offset: float) -> str:
    """What the run learned about this card, said once when it starts correcting for it."""
    rounded = round(offset)
    if not rounded:
        return "Calibrated against the map: this card reads as the map's card did"
    way = "below" if rounded < 0 else "above"
    return (
        f"Calibrated against the map: this card reads {abs(rounded)} dB {way} the map's card, "
        "and is corrected for that"
    )


def card_refused(measured: float) -> str:
    """What the run says of a card it measured too far from the map's to be a card."""
    return (
        f"This card reads {abs(measured):.0f} dB off the map's card, too far to be a card: "
        "not corrected"
    )


def card_state(calibration: Calibration) -> str:
    """Where learning this card stands: corrected for, refused, or still being learned."""
    offset, measured = calibration.offset, calibration.measured
    if offset is not None:
        return card_reads(offset)
    if measured is not None:
        return card_refused(measured)
    return (
        f"Calibrating the card: {len(calibration.pairs)} of {CALIBRATION_PAIRS} readings compared"
    )


def say_which_walk(log_path: str | None, wanted: str | None) -> str | None:
    """Which walk of a log is about to be read, said out loud when there is a choice.

    One file can hold several walks, and picking one of them is a decision, so
    it is never made in silence. Reading the whole file instead was not an
    option either: that is the bug this replaced, where a notebook of the second
    walk was read against the first walk's date.
    """
    if log_path is None:
        return wanted
    try:
        walks = outings(read_log(log_path))
    except OSError:
        return wanted  # the command itself will report this, with its own message
    if len(walks) < 2:
        return wanted
    chosen = walks[-1] if wanted is None else outing_called(walks, wanted)
    reading, *others = (
        outing_shown(walk) or "(unnamed)"
        for walk in (chosen, *(walk for walk in walks if walk != chosen))
    )
    print(f"{log_path} holds {len(walks)} walks. Reading {reading}, not {', '.join(others)}.")
    return chosen


def walked_streets(path: str | None) -> StreetMap | None:
    """The drawn blocks to place scans along, or None to use the straight line."""
    return None if path is None else read_streets(path)


def streets_behind(path: str | None) -> StreetMap | None:
    """The streets to draw a map on, or None to draw it on none.

    A file that is not there is an error here, and not an empty drawing. `read_streets`
    calls a missing file no geometry, because `--geocode --streets` names it before writing
    it, but a map asked to have the streets on it and having none said nothing: a path with
    a typo in it, or a file never copied to this machine, gave a page of dots on nothing and
    no reason why.
    """
    if path is not None and not Path(path).exists():
        raise FileNotFoundError(
            f"{path}: no such streets file. --geocode --streets writes one, and without "
            "--streets the map is drawn with no streets at all."
        )
    return walked_streets(path)


def run_export(args: argparse.Namespace) -> int:
    """Write a publishable copy of one outing, and say what it did and did not promise."""
    log, notebook = args.export_public
    out = Path(args.out) if args.out else Path("public")
    try:
        key, told = read_key(Path(args.key_file) if args.key_file else key_path())
        if told:
            print(told)
        done = export_outing(
            Path(log),
            Path(notebook),
            out,
            key,
            ssid=args.ssid,
            mac_shaped=args.mac_shaped,
            outing=args.outing,
            keep_places=args.keep_places,
            keep_time=args.keep_time,
            keep_equipment=args.keep_equipment,
        )
    except (ExportError, NotebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_export(done))
    return 0


def run_geocode(args: argparse.Namespace) -> int:
    """Look a notebook's crossings up on OpenStreetMap and write a second notebook."""
    target = Path(args.out) if args.out else geocoded_path(args.geocode)
    try:
        result = geocode_notebook(
            args.geocode,
            args.area,
            proxy=parse_proxy(args.proxy) if args.proxy else None,
            url=args.overpass_url,
            marks=notebook_marks(args.marks, say_which_walk(args.marks, args.outing)),
            surroundings=args.surroundings,
            max_speed_ms=MAX_WALKING_SPEED_MS if args.max_speed is None else args.max_speed,
            drawing=args.streets is not None,
            target=target,
        )
        # Nothing resolved means nothing to write: a copy of the notebook with no
        # coordinates in it would only be a second file to keep in step.
        written = write_geocoded(args.geocode, target, result) if result.found else 0
    except (GeocodeError, NotebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_geocoding(result, target, written))
    if args.streets and not result.streets:
        # Nothing was asked, so nothing came back, and writing that down would
        # replace whatever the file held with an empty one.
        print(f"No street was asked for, so {args.streets} was left as it was.")
    elif args.streets:
        try:
            drawn = replace(result.surroundings, streets=tuple(result.drawn))
            shapes = write_streets(args.streets, drawn)
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        around = result.surroundings
        kinds = [
            f"{len(found)} {one if len(found) == 1 else many}"
            for found, one, many in (
                (around.buildings, "building", "buildings"),
                (around.water, "stretch of water", "stretches of water"),
                (around.rivers, "river", "rivers"),
                (around.parks, "park or square", "parks and squares"),
                (around.roads, "named street", "named streets"),
            )
            if found
        ]
        extra = "".join(f", {one}" for one in kinds)
        print(f"{counted(shapes, 'shape')} into {args.streets}: the streets it asked about{extra}")
    # Nothing to do is not a failure: a notebook placed whole has nothing left
    # to look up, and asking it only for its streets is what that run was for.
    done = bool(written) or all(one.placed for one in result.crossings)
    return 0 if done else 1


def run_geotag(args: argparse.Namespace) -> int:
    """Give a notebook's crossings the coordinates a GPS had as they were passed."""
    log, notebook, gps = args.geotag
    target = Path(args.out) if args.out else geotagged_path(notebook)
    try:
        result = geotag_notebook(
            log,
            notebook,
            gps,
            outing=say_which_walk(log, args.outing),
            trust_clock=args.trust_clock,
        )
        # As with --geocode: nothing placed is nothing to write, not a copy of
        # the notebook to keep in step with the original.
        written = write_geotagged(notebook, target, result) if result.found else 0
    except (GeotagError, NotebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_geotagging(result, target, written))
    done = bool(written) or all(one.placed for one in result.crossings)
    return 0 if done else 1


def run_notebook(args: argparse.Namespace) -> int:
    """Write the notebook of a walk from the GPS that was logging beside it."""
    log, gps = args.notebook_from_gps
    target = Path(args.out) if args.out else notebook_path(log)
    try:
        if not Path(args.streets).exists():
            # `read_streets` takes a missing file for no geometry, which is
            # right where the streets only refine an answer. Here they are it.
            raise GeotagError(
                f"{args.streets}: no such streets file. --geocode --streets --surroundings "
                "writes one, from a notebook with two corners of the neighbourhood in it"
            )
        result = notebook_from_gps(
            log,
            gps,
            read_streets(args.streets),
            outing=say_which_walk(log, args.outing),
            names_from=args.names_from,
            trust_clock=args.trust_clock,
        )
        written = len(result.crossed) >= 2
        if written:
            write_notebook(target, result)
    except (GeotagError, NotebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_notebook(result, target))
    return 0 if written else 1


def run_shape(args: argparse.Namespace) -> int:
    """Draw the way a walk went from its scans alone, or say that they do not tell."""
    asked = args.shape
    try:
        drawn = streets_behind(args.streets)
        records = records_for_outing(read_log(args.shape), say_which_walk(args.shape, args.outing))
        shape = shape_of(records)
        ground = None
        if args.corners is not None and shape.holds:
            asked, first = args.corners, shape.began
            crossings = read_notebook(asked, first.date(), first.tzinfo, button_marks(records))
            ground = placed(shape, crossings)
    except ShapeError as exc:
        print(f"error: {asked}: {exc}", file=sys.stderr)
        return 1
    except (NotebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_shape(shape, ground))
    if not shape.holds:
        return 1
    if args.svg:
        try:
            with written_whole(args.svg) as plan:
                plan.write(svg_shape(shape, ground, drawn))
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        print(f"\nShape drawn into {args.svg}")
    return 0


def gps_track(args: argparse.Namespace) -> GpsTrack | None:
    """The GPS log `--gps` names, read, or None without one."""
    return GpsTrack(args.gps, trust_clock=args.trust_clock) if args.gps is not None else None


def run_again(args: argparse.Namespace, map_file: Path) -> int:
    """`--locate LOG` with `--gps GPS`, `--tui` or `--at SCAN`: every scan of a log located as a
    live run does it, to be gone through on the terminal, or how far they all were from the GPS,
    or what the run said after one of them."""
    if args.tui:
        # The log of a GPS takes some seconds, and nothing is drawn before them.
        read = [args.locate, *([] if args.gps is None else [args.gps])]
        print(f"Reading {' and '.join(read)}", flush=True)
    try:
        records = records_for_outing(
            read_log(args.locate), say_which_walk(args.locate, args.outing)
        )
        known, sealed = map_as_read(map_file)
        rerun = Rerun(
            known,
            records,
            gps_track(args),
            travel=travel_of(args),
            paced=args.walking_pace,
            sequence=args.sequence,
            by_signal=args.match == "signal",
            by_rarity=args.weigh == "rarity",
            along=args.along,
            as_recorded=args.as_recorded,
            sealed=sealed,
        )
        if not (args.tui or ways_asked(args)) and rerun.otherwise is not None:
            # Whoever gives none of those options may well take what comes out for what the run
            # said. One made on a bicycle came out at a walker's pace, and nothing said so.
            print(
                f"note: the run itself went about its answers {rerun.otherwise}, by its log. This "
                "is worked out as by default. --as-recorded has what the run said",
                file=sys.stderr,
            )
        at = None if args.at is None else scan_at(rerun.cycles, args.at)
        if at is not None and not args.tui:
            answer = answer_in_run(rerun, at)
            print(format_run_answer(answer, records, args.locate, map_file))
            if args.map_blame is None or not answer.scans or answer.moment.unsaid:
                return 0
            if answer.moment.again is not None:
                print(
                    "\nWithout --as-recorded, --map-blame says what the answer that comes out now "
                    "rests on."
                )
                return 0
            if answer.gave != at:
                print(f"\nIt is still the answer of scan {answer.gave + 1}, and so is this:")
            here = answer.moment.shown or answer.moment.found
            ways = ways_of(args) if answer.went is None else answer.went[1]
            explain(args, map_file, rerun.run.fingerprints, answer.scans, ways, here)
            return 0
        if not args.tui:
            print(format_run_check(rerun.check()))
            return 0
        streets = streets_behind(args.streets)
    except BrokenPipeError:  # as in `run_reconcile`
        raise
    except (GeotagError, NotebookError, OSError, RunCheckError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    show_run(rerun, streets, args.tui_title or Path(args.locate).name, at or 0)
    return 0


def run_compare(args: argparse.Namespace) -> int:
    """`--compare LOG [LOG]`: two logs of one walk, made at once with two sets of equipment,
    or the two cards of one log, set against each other, and with `--map` where a run on it
    would have had you with each."""
    try:
        walks = [
            records_for_outing(read_log(path), say_which_walk(path, None)) for path in args.compare
        ]
        one_log = len(walks) == 1
        if one_log:
            first, second = two_cards(args.compare[0], walks[0])
        else:
            first, second = (
                Side(path, walk) for path, walk in zip(args.compare, walks, strict=True)
            )
        known = None
        if args.map is not None:
            if not Path(args.map).exists():
                # As `--locate` has it: a path with a typo in it is no empty map.
                raise FileNotFoundError(f"{args.map}: no such map")
            known = read_map(args.map)
        found = compare_logs(first, second, known, gps_track(args), ways_of(args), one_log)
    except (CompareError, GeotagError, NotebookError, OSError, RunCheckError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    print(format_comparison(found))
    return 0


NO_TERMINAL = "error: --tui draws on the whole terminal, and there is none here"
NO_SUCH_MAP = (
    "no such map. --map-add builds one from an outing and its notebook, and --map names one "
    "somewhere else."
)
# To ask about the corners of a walk takes some seconds, and whoever has seen that it is in the map
# may have seen enough. They were left with a traceback, as if the map had come to nothing.
STOPPED_ASKING = (
    "\nStopped. The map was written before this, and --check-corners asks it all of that again."
)


def on_a_terminal() -> bool:
    """Whether there is a terminal to draw on, and somebody at it to press its keys."""
    drawn_on = sys.stdin.isatty() and sys.stdout.isatty()
    return drawn_on and os.environ.get("TERM", "dumb") != "dumb"


def show_run(rerun: Rerun, streets: StreetMap | None, title: str, at: int = 0) -> None:
    """A run on the whole terminal, from one of its scans, until whoever is looking at it leaves."""
    # Imported here, as nothing else draws on a terminal.
    from enodia.terminal import colours_of, full_screen
    from enodia.tui import Plan, Recorded, go_through_it

    colours = colours_of(os.environ)
    plan = None if rerun.blocks is None else Plan(rerun.blocks, streets, colours)
    # Ctrl+C leaves, and so does a terminal that is gone.
    with suppress(KeyboardInterrupt, EOFError):
        with full_screen(sys.stdin.fileno(), sys.stdout.fileno(), colours) as screen:
            go_through_it(Recorded(rerun, title), plan, screen, at=at)


def run_map(
    args: argparse.Namespace, map_file: Path, shown: Callable[[Path], object] | None = None
) -> int:
    """The map commands: add an outing to it, look yourself up in it, or measure it.

    `shown` is what `run_watch` does with the live map's page once there is one.
    """
    by_signal = args.match == "signal"
    by_rarity = args.weigh == "rarity"
    if args.map_add:
        log, notebook = args.map_add
        try:
            result = reconcile(
                log,
                notebook,
                by_movement=args.pace == "movement",
                streets=walked_streets(args.streets),
                outing=say_which_walk(log, args.outing),
                gps=gps_track(args),
            )
            before = len(read_map(map_file)) if args.replace else 0
            added, outing = add_outing(map_file, result, args.replace, given_by(args))
            known = read_map(map_file) if added else []
        except (GeotagError, NotebookError, OtherNamesError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if added and result.gps is not None:
            print("\n".join(format_gps(result.gps, len(result.placed))))
        name = outing_shown(outing)
        if added:
            what = f"{counted(added, 'fingerprint')} from the outing of {name}"
            gone = before + added - len(known) if args.replace else 0
            if gone:
                print(f"{what} put in {map_file}, in place of the {gone} it had of it")
            else:
                print(f"{what} added to {map_file}{', which had none' if args.replace else ''}")
            told = format_added(known, read_sources(map_file), outing, notebook)
            if told:
                print(f"\n{told}")
            if result.gps is None:  # which knew where it was without the times of the corners
                try:
                    tell_of_the_corners(result, known, notebook, map_file)
                except KeyboardInterrupt:
                    print(STOPPED_ASKING)
                    return 130
        elif not outing:
            print("Nothing added: no scan of that log fell between two crossings.")
        else:
            print(f"The outing of {name} is already in {map_file}: nothing added.")
            if given_by(args) and not args.replace:
                print("With --replace as well, the map says of that one who it is from.")
            if not says_how(map_file, outing):
                print("The map does not say how it was placed, which --map-upgrade finds out.")
            elif result.source is not None and result.source.name not in read_sources(map_file):
                print(
                    "What the map has was placed by another notebook, or in another way. --replace "
                    "takes that\nout and puts this in its place."
                )
        return 0

    if args.check_map:
        try:
            fingerprints = read_map(map_file)
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        offset, along = args.card_offset, args.along
        # One map asked six ways, each question asked once (`Lookups`).
        check = partial(
            check_map,
            fingerprints,
            by_rarity=by_rarity,
            card_offset=offset,
            along=along,
            lookups=Lookups(fingerprints),
        )
        # In the order the report's columns are read in, the calibrated one last.
        checked = [
            check(),
            check(by_signal=True),
            check(sequence="tie"),
            check(sequence="path"),
            check(keep_pace=True),
            check(by_signal=True, calibrate=True),
        ]
        print(
            format_map_check(
                fingerprints, *checked, card_offset=offset, along=along, by_rarity=by_rarity
            )
        )
        return 0

    # A map that is not there is an error here, and not an empty map. `read_map`
    # calls a missing file empty because `--map-add` has to be able to create
    # one, but "not on the map" is a sentence about the street, and a path with
    # a typo in it answered that way every five seconds of a `--watch`, for as
    # long as you cared to walk.
    if not map_file.exists():
        print(f"error: {map_file}: {NO_SUCH_MAP}", file=sys.stderr)
        return 1
    if args.tui and not on_a_terminal():
        print(NO_TERMINAL, file=sys.stderr)
        return 1
    if replays(args):
        return run_again(args, map_file)
    voice = make_voice(args.voice)
    try:
        try:
            known, sealed = map_as_read(map_file)
        except OSError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if args.watch:
            return run_watch(args, map_file, known, voice, shown, sealed)
        try:
            # A fresh scan stands alone, unless `--watch` keeps the run. A log
            # has the scans before its last one, and they are what settles a
            # tie between two stretches.
            scans = (
                scans_from_log(args.locate, say_which_walk(args.locate, args.outing))
                if args.locate
                else [scan_now(args.interface)]
            )
        except RadioBlocked as exc:
            print(f"Cannot scan: {exc}")
            voice.say("Radio blocked", lang=args.lang)
            return 1
        except (NotebookError, OSError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 1
        found = located(known, scans, args.sequence, by_signal, by_rarity, args.along)
        print(format_location(found, map_file))
        say_location(voice, found, args.lang, args.ssid_lang)
        if args.map_blame is not None:
            walk = records_for_outing(read_log(args.locate), args.outing) if args.locate else ()
            if without_walk(known, walk)[1]:
                print(
                    "  Its walk is in the map, so it found itself. With --at it is left out of it."
                )
            explain(args, map_file, known, scans, ways_of(args))
        return 0
    finally:
        voice.close()


def tell_of_the_corners(
    result: Reconciliation, known: list[Fingerprint], notebook: str, map_file: Path
) -> None:
    """Print what there is to say of the corners of a walk that a map just got, and of those of the
    walks that it had which this one shows to be in the wrong place."""
    called = shown(str(map_file))
    checked, wrong = check_walk(result, known, read_sources(map_file))
    lines = [one.line for one in read_crossings(notebook)]
    print(f"\n{format_checked(checked, shown(notebook), lines, called)}")
    if wrong:
        print(f"\n{format_again(wrong, called)}")
    if checked.another:
        hint = (
            "--map-add LOG NOTEBOOK --replace, with the notebook of the walk, puts it in the map "
            "by that one."
        )
    elif checked.off and checked.elsewhere:
        hint = (
            "--reconcile LOG NOTEBOOK --check-corners --out FILE writes the notebook with the "
            "times put right. The places are to be put right in that by hand, and then --map-add "
            "LOG FILE --replace puts the walk in the map by it."
        )
    elif checked.off:
        hint = (
            "--reconcile LOG NOTEBOOK --check-corners --out FILE writes the notebook with that put "
            "right, and --map-add LOG FILE --replace puts the walk in the map by it."
        )
    elif checked.elsewhere or checked.all_off or wrong:
        hint = (
            "With that put right in the notebook, --map-add LOG NOTEBOOK --replace puts the walk "
            "in the map by it."
        )
    else:
        return
    print(f"\n{filled(hint)}")


def tell_of_the_walks(walks: Iterable[WalkChecked], called: str) -> None:
    """Print what there is to say of the corners of some walks that a map got, each as it is worked
    out, since that is some seconds a walk and there may be a year of them. And then of the ones
    that it had which those are against."""
    new, again = 0, []
    for walk in walks:
        if walk.again:
            again.append(walk)
            continue
        new += 1
        print(f"\n{format_walk_check(walk, called)}", flush=True)
    if again:
        print(f"\n{format_again(again, called, new)}")


def corners_of_the_notebook(
    args: argparse.Namespace, streets: StreetMap | None, walk: str | None
) -> str:
    """Which corners of the notebook being reconciled look off, and what was written of it.

    On the map that is named, or on one's own where there is one. With neither the walk has
    its own pace to go by, which tells the most of it.
    """
    log, notebook = args.reconcile
    out = None if args.out is None else Path(args.out)
    if out is not None and out.exists():  # said before the walk is gone through, and not after
        raise NotebookError(left_alone(out))
    map_file = Path(args.map) if args.map else map_path()
    if args.map and not map_file.exists():
        raise NotebookError(f"{map_file}: {NO_SUCH_MAP}")
    known = read_map(map_file)
    result = reconcile(log, notebook, streets=streets, outing=walk)
    checked, wrong = check_walk(result, known, read_sources(map_file) if known else {})
    called = shown(str(map_file)) if known else None
    lines = [one.line for one in read_crossings(notebook)]
    said = format_corner_check(checked, shown(notebook), lines, called)
    if wrong:
        said += f"\n\n{format_again(wrong, called or 'the map')}"
    late = checked.off and not checked.another
    if out is None:
        what = "the times" if checked.elsewhere else "that"
        hint = f"\n\n--out FILE writes a copy of the notebook with {what} put right."
        return said + hint if late else said
    if not late:
        why = "there is no corner to put right."
        if checked.elsewhere:
            why = (
                "none of its times is to be put right, and where the walk was is for whoever "
                "walked to say."
            )
        elif checked.all_off:
            why = (
                "all of it is off alike, and whether that was the watch or a name out of its place "
                "is for whoever walked to say."
            )
        return f"{said}\n\n{filled(f'Nothing was written to {shown(str(out))}: {why}')}"
    records = records_for_outing(read_log(log), walk)
    write_put_right(notebook, out, checked, button_marks(records))
    many = counted(len(checked.off), "corner")
    said += (
        f"\n\n{shown(str(out))} is {shown(notebook)} with {many} put right, and when each was "
        "noted in a comment beside it."
    )
    if without_walk(known, records)[1]:
        said += "\n--map-add LOG NOTEBOOK --replace, with that one, puts the walk in the map by it."
    return said


def run_corners(args: argparse.Namespace, map_file: Path) -> int:
    """Say which corners of the notebooks that a map was made by look off, walk by walk."""
    if not map_file.exists():
        print(f"error: {map_file}: {NO_SUCH_MAP}", file=sys.stderr)
        return 1
    try:
        known, sources = read_map(map_file), read_sources(map_file)
        folders = folders_of_walks(args, map_file)
        called, lost, each_asked = shown(str(map_file)), False, True
        if not known:
            print(f"There is nothing in {called}.")
        files = Files(folders)
        # Each as it is worked out: some seconds a walk, and a map has a year of them.
        for walk in check_map_corners(known, sources, files):
            print(f"{format_walk_check(walk, called)}\n", flush=True)
            lost = lost or bool(walk.lost)
            each_asked = each_asked and not walk.why_not
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    if lost:
        print(
            f"Looked in {looked_in(folders, files.datasets)}. --dir takes the folder of the logs."
        )
    if not each_asked:
        tell_what_is_wrong(files.datasets)
    return 0


def folders_of_walks(args: argparse.Namespace, map_file: Path) -> list[Path]:
    """Where the logs and the notebooks that a map was made of are looked for, when nobody
    says: where walks are logged, beside the map and here."""
    from enodia.assistant import logs_dir  # not at the top, as `carry_out` says of its own

    folders = [logs_dir(args), map_file.parent, Path.cwd()]
    if args.locate:
        folders.insert(1, Path(args.locate).parent)
    return [one for one in folders if one.is_dir()]


def looked_in(folders: Sequence[Path], datasets: Datasets | None = None) -> str:
    """The folders something was looked for in, and how many datasets of those, for whoever has
    it somewhere else."""
    said = ", ".join(dict.fromkeys(shown(str(one.resolve())) for one in folders))
    many = 0 if datasets is None else len(datasets.found)
    if many:
        said += f" and the {'dataset' if many == 1 else f'{many} datasets'} there"
    return said


def tell_what_is_missing(
    outings: Sequence[MapOuting], folders: Sequence[Path], datasets: Datasets
) -> None:
    """Say where the files of some outings were looked for, where one of them was not found."""
    if any(
        one.log is None or (one.notebook is None and source.placed is not None)
        for outing in outings
        for source in outing.sources
        if (one := outing.written.get(source.name)) is not None
    ):
        print(f"\nLooked in {looked_in(folders, datasets)}. --dir takes the folder of the logs.")


def tell_what_is_wrong(datasets: Datasets) -> None:
    """Say what is not right of the datasets at hand. What is in one of those is said to be in
    none, or is not found, and whoever asks would take it that they do not have it."""
    for path, why in datasets.wrong.items():
        print(f"note: {from_here(path)}: {shown(why)}", file=sys.stderr)


def explain(
    args: argparse.Namespace,
    map_file: Path,
    known: Sequence[Fingerprint],
    scans: Sequence[InView],
    ways: Ways,
    kept: Location | None = None,
) -> None:
    """Print what an answer rests on: the one that the last of some scans has on a map, gone
    about in some `ways`, which a run then `kept` to a pace."""
    folders = folders_of_walks(args, map_file)
    files = Files(folders)
    blame = blame_answer(
        known,
        read_sources(map_file),
        scans,
        files,
        sequence=ways.sequence,
        by_signal=ways.by_signal,
        by_rarity=ways.by_rarity,
        along=ways.along,
    )
    print(f"\n{format_answer(blame, args.scans, kept)}")
    tell_what_is_missing(blame.outings, folders, files.datasets)
    tell_what_is_wrong(files.datasets)


def run_blame(args: argparse.Namespace, map_file: Path) -> int:
    """Say what a map was made of, or the stretches of it that somebody names."""
    files = [Path(one) for one in args.map_blame if os.path.isfile(one)]
    if files and len(files) == len(args.map_blame) and all(kind_of(one) == "map" for one in files):
        print(
            f"error: {args.map_blame[0]}: that is a map, and the one to ask about is given with "
            "--map. Here go the words of a street of it",
            file=sys.stderr,
        )
        return 1
    if not map_file.exists():
        print(f"error: {map_file}: {NO_SUCH_MAP}", file=sys.stderr)
        return 1
    try:
        (known, sealed), sources = map_as_read(map_file), read_sources(map_file)
        words, folders = " ".join(args.map_blame), folders_of_walks(args, map_file)
        if not words.strip():
            datasets = Datasets(folders)
            blamed = blame_map(known, sources, datasets, sealed)
            print(format_map_blame(str(map_file), blamed))
            tell_what_is_wrong(datasets)
            return 0
        files = Files(folders)
        blame = blame_stretches(known, sources, words, files)
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not blame.stretches:
        print(
            f'error: {map_file} has no street called "{shown(words)}", and no corner. '
            "--map-blame by itself says which it has",
            file=sys.stderr,
        )
        return 1
    print(format_stretches(blame, args.scans))
    tell_what_is_missing(blame.outings, folders, files.datasets)
    tell_what_is_wrong(files.datasets)
    return 0


def run_merge(args: argparse.Namespace, map_file: Path) -> int:
    """Put the walks of some maps into another, and print what came of each of them."""
    try:
        merged = merge_maps(map_file, args.map_merge, args.replace, given_by(args))
    except (MapError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_merge(map_file, merged), flush=True)
    try:
        known, sources = read_map(map_file), read_sources(map_file)
        for said in weigh_merge(merged, known):
            print(f"\n{said}", flush=True)
        new = {walk.outing for one in merged for walk in one.walks if not walk.known}
        if new:
            tell_of_the_walks(check_map_corners(known, sources, only=new), shown(str(map_file)))
    except KeyboardInterrupt:
        print(STOPPED_ASKING)
        return 130
    return 0


def run_diff(args: argparse.Namespace, map_file: Path) -> int:
    """Print what the map and another one do not have alike."""
    if not map_file.exists():
        print(f"error: {map_file}: {NO_SUCH_MAP}", file=sys.stderr)
        return 1
    try:
        diff = diff_maps(map_file, args.map_diff)
    except (MapError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_diff(diff), flush=True)
    try:
        tell_of_the_walks(check_theirs(map_file, args.map_diff), "the two maps")
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    return 0


def run_split(args: argparse.Namespace, map_file: Path) -> int:
    """Take some of a map out of it and into another, and print what went."""
    if not map_file.exists():
        print(f"error: {map_file}: {NO_SUCH_MAP}", file=sys.stderr)
        return 1
    try:
        split = split_map(
            map_file,
            args.map_split,
            args.outings or (),
            given_by(args),
            " ".join(args.on or ()),
            args.copy,
        )
    except (MapError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_split(split))
    return 0


def run_upgrade(args: argparse.Namespace, map_file: Path) -> int:
    """Have a map say where each of its walks came from, and print what was found out."""
    places = [Path(one) for one in args.map_upgrade]
    if places and all(kind_of(one) == "map" for one in places):
        print(
            f"error: {places[0]}: that is a map. The one to upgrade is given with --map, and here "
            "the files its walks came from, or the folders they are in",
            file=sys.stderr,
        )
        return 1
    if not map_file.exists():
        print(f"error: {map_file}: {NO_SUCH_MAP}", file=sys.stderr)
        return 1
    here = folders_of_walks(args, map_file)
    try:
        walks = upgrade_map(map_file, places or here)
    except (UpgradeError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_upgrade(str(map_file), walks))
    if not places and any(walk.source is None or walk.source.placed is None for walk in walks):
        # Where that was, for whoever has them somewhere else and never said so.
        print(
            f"Looked in {looked_in(here)}. --map-upgrade takes other folders, and files, after it."
        )
    return 0


def run_preflight_command(args: argparse.Namespace, ask: Callable[[str], str] | None = None) -> int:
    """Every check an outing needs, and whether to go. With `--fix`, putting right what can be.

    The voice is built here only to be tried by `check_voice`, and it is
    closed again on the way out: it queues its speech on a thread of its own, and
    leaving that thread behind is invisible in a command that exits straight
    afterwards and is not in one that comes back to a menu.
    """
    if args.fix and ask is None and not sys.stdin.isatty():
        print(
            "error: --fix asks before it runs anything, and there is no terminal here to ask on",
            file=sys.stderr,
        )
        return 2
    speaking = None if args.voice == "none" else make_voice(args.voice)
    try:

        def look(aloud: bool = False) -> list[Check]:
            return run_preflight(
                None if speaking is None else speaking.controller,
                make_button(args.button),  # looked for each time: it may be there by now
                args.button,
                None if args.log is None else Path(args.log),
                log_dir=None if args.dir is None else Path(args.dir),
                resume=args.resume,
                interfaces=args.interface,
                langs=(args.lang, args.ssid_lang),
                sweep=sweep_of(args),
                aloud=aloud,
            )

        checks = look(args.aloud)
        if args.fix:
            voice = next((one for one in checks if one.name == "voice"), None)

            def look_again() -> list[Check]:
                # Nothing that is run touches the voice, which may have been heard already.
                return [voice if voice and one.name == "voice" else one for one in look()]

            checks = put_right(checks, look_again, input if ask is None else ask, use_color())
        else:
            # The menu has the same offer to make, as one of its own options.
            print(format_preflight(checks, color=use_color(), hint=not args.assistant))
    except KeyboardInterrupt:
        print("\nStopped.")
        return 130
    finally:
        if speaking is not None:
            speaking.close()
    return 1 if any(check.failed for check in checks) else 0


def run_reconcile(args: argparse.Namespace) -> int:
    """Join a log with its notebook, and write out whatever was asked for."""
    log, notebook = args.reconcile
    try:
        by_movement = args.pace == "movement"
        drawn = walked_streets(args.streets)
        walk = say_which_walk(log, args.outing)
        gps = gps_track(args)
        if args.check_pace or args.check_passes or args.check_corners:
            reports = []
            if args.check_pace:
                reports.append(format_pace_check(check_pace(log, notebook, drawn, walk)))
            if args.check_passes:
                reports.append(
                    format_pass_check(
                        check_passes(
                            log,
                            notebook,
                            by_movement=by_movement,
                            streets=drawn,
                            outing=walk,
                            path_loss=args.path_loss,
                            gps=gps,
                        )
                    )
                )
            if args.check_corners:
                reports.append(corners_of_the_notebook(args, drawn, walk))
            print("\n\n".join(reports))
            return 0
        result = reconcile(
            log,
            notebook,
            by_movement=by_movement,
            streets=drawn,
            outing=walk,
            path_loss=args.path_loss,
            gps=gps,
        )
    # `main` sees to a reader that has had enough, which is no failure of any file.
    except BrokenPipeError:
        raise
    except (GeotagError, NotebookError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(format_report(result, with_scans=args.scans))
    # The writing is inside a handler too. A destination that cannot be
    # written to is the same kind of news as a log that cannot be read, and
    # a traceback after a report has already printed is the worst of both.
    try:
        if args.csv:
            result.write_csv(args.csv)
            print(f"\nCSV written to {args.csv}")
        if args.geojson:
            result.write_geojson(args.geojson)
            print(f"\nGeoJSON written to {args.geojson}")
        if args.svg:
            picture = svg_map(result, drawn, names=args.svg_names)
            if picture is None:
                print(
                    "\nNothing to draw: a plan needs coordinates on the crossings. See --geocode."
                )
            else:
                with written_whole(args.svg) as plan:
                    plan.write(picture)
                print(f"\nPlan drawn into {args.svg}")
    except OSError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


def walk_log_path(args: argparse.Namespace) -> Path:
    """Where this outing's log goes, announced, because choosing it is a decision.

    Apart from the walk so that a caller can settle it first and still know
    afterwards which file the outing went into. It must be called once and once
    only: `session_log_path` makes the directory on its way, and names the file
    after the second it was called in, so a second call to preview the name
    hands back a different one.
    """
    if args.log is not None:
        return Path(args.log)
    log_path, continuing = session_log_path(
        Path(args.dir) if args.dir else data_dir(), resume=args.resume
    )
    print(f"{'Continuing' if continuing else 'New outing:'} {log_path}")
    return log_path


def run_walk(args: argparse.Namespace, log_path: Path | None = None) -> int:
    """The outing itself: scan, speak and log until Ctrl+C or `--cycles`."""
    if log_path is None:
        log_path = walk_log_path(args)
    if (walker := walker_of(args)) is not None:  # for whoever has the laptop after somebody else
        print(f"Walked by {shown(writable(walker))}.")
    voice: BackgroundVoice | None = None
    monitor: WifiMonitor | None = None
    # Everything is inside the handler and not only the loop. Ctrl+C while the
    # speech engine is starting, while the log is being read back, or while a
    # headset is being opened is the same "I am done" as Ctrl+C mid-scan, and it
    # used to come out as a traceback instead: harmless for a process that was
    # ending anyway, and the end of an assistant that expected to be handed
    # control back.
    try:
        # A voice of this outing's own, every time. `BackgroundVoice.close()`
        # sets a flag it never clears, so a closed one accepts every `say` and
        # speaks none of them: holding one across two walks would leave the
        # second one silent, with nothing in the log and nothing on the screen
        # to say why.
        voice = make_voice(args.voice)
        monitor = WifiMonitor(
            voice=voice,
            log=recording_log(log_path, args),
            interfaces=args.interface,
            time_between_scans=args.interval,
            lang=args.lang,
            ssid_lang=args.ssid_lang,
            log_every_scan=not args.no_log_every_scan,
            speak_status=args.say_status,
            speak_signal=args.say_signal,
            say_time_every=args.say_time_every,
            quiet=args.quiet,
            speak_time=args.speak_time,
            fresh_scan=args.fresh,
            sweep=sweep_of(args),
            sweep_asked_for=args.sweep is not None,
            speak_names_up_to=args.say_names,
        )
        if args.resume:
            recovered = monitor.resume_from_log()
            if recovered or monitor.marks:
                print(
                    f"Carrying on from {log_path}: {counted(recovered, 'network')} already "
                    f"seen, {counted(monitor.marks, 'mark')} made."
                )
        start_button(args.button, monitor, voice, args.lang)
        with staying_awake(voice, args.lang):
            monitor.scan_networks_loop(cycles=args.cycles)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        # The monitor closes the voice it holds and the button it was given, and
        # waits for its own thread. A process that is about to exit does not care
        # about any of that; a second outing started from the same run does.
        if monitor is not None:
            monitor.close()
        elif voice is not None:
            voice.close()
    # The path again at the end: the one from the start has long scrolled off by then.
    print(f"Log: {log_path}")
    return 0


# The ways a stream has with what it cannot write, and with what it cannot read, that refuse
# none of it. Left to itself Python gives its standard output none of them, and its input
# only the one it is given here. So a stream found with another was given it on purpose, by
# PYTHONIOENCODING or by a program that calls `main`, and is left as it was chosen.
WRITES_ANYTHING = frozenset(
    {"backslashreplace", "ignore", "namereplace", "replace", "xmlcharrefreplace"}
)
READS_ANYTHING = frozenset({"backslashreplace", "ignore", "replace", "surrogateescape"})
NOBODY_READS = (
    "error: whatever was reading what this prints has closed, so it stopped there. "
    "Anything it had left to do was not done"
)


@contextmanager
def _handling(stream: Any, errors: str, as_good: frozenset[str]) -> Iterator[None]:
    """A stream that does as `errors` says with what it cannot write, or read, for a while.

    Unless what it was found doing is `as_good`. Then it is as it was found: it may be
    that of a program that called `main`, and goes on after. What such a program or a
    test has put in the place of one, and is no stream of bytes, takes any text as it is.
    One that is closed is left alone, and so is one that has been read from and is not at
    its end, which cannot be changed, before or after: a stream set to read whatever comes
    stays that way for as long as more may come.
    """
    found = getattr(stream, "errors", None)
    change = getattr(stream, "reconfigure", None)
    if change is None or found in as_good:
        yield
        return
    try:
        change(errors=errors)
    except (OSError, ValueError):
        yield
        return
    try:
        yield
    finally:
        with suppress(OSError, ValueError):
            change(errors=found)


@contextmanager
def refusing_nothing() -> Iterator[None]:
    """Have a command print whatever it has to, and read whatever is typed, while it runs.

    A word of the command line is bytes, the name of a file among them, and where it is
    no UTF-8 it reaches Python as text that no UTF-8 writes. A walk logged into a file so
    named went well and ended in a traceback at its last line, the one that says where
    the log is, and a log so named with two walks in it was never reconciled, for the
    line that says which of them is read. That was a Python before 3.15, whose standard
    output refuses such text in every locale but C. The one after writes it as the bytes
    it was, and refused the rest as the others did: half of a pair, which a map made by
    another program spelled in the name of a place, at the line that says where you are,
    and whatever the terminal has no letter for, a network named in Japanese on one that
    is not UTF-8.

    So standard output writes what it cannot the way Python spells it, `\\udcf1` or
    `\\u30c6`, and refuses nothing. It is what the error stream of every Python does, so
    a name is the same in what a command prints and in what it complains of, and what
    `shown` does with a name that is printed for what it holds. One that was set to write
    it all some other way, a `?` for each with `PYTHONIOENCODING=utf-8:replace`, does so.

    What is typed is the same the other way round. A Python before 3.15 refuses to read
    a byte that is no UTF-8, and one typed at a question of `--assistant` ended it in a
    traceback. It is read as 3.15 reads it and as a word of the command line is, as half
    of a pair, by which the name of a file typed there is still the name of that file.
    """
    written = _handling(sys.stdout, "backslashreplace", WRITES_ANYTHING)
    with written, _handling(sys.stdin, "surrogateescape", READS_ANYTHING):
        yield


def nobody_reads(stream: Any) -> bool:
    """Whether what is written to a stream goes into a pipe that is closed at the other end."""
    asked = select.poll()
    try:
        asked.register(stream.fileno(), 0)
        return any(said & (select.POLLERR | select.POLLHUP) for _, said in asked.poll(0))
    # What a program or a test has put in the place of one need be no file at all.
    except (AttributeError, OSError, ValueError):
        return False


def let_go_of(stream: Any) -> None:
    """Send what is left of what was printed, or drop it where nobody is there to read it.

    Python sends it as it ends otherwise, and where the pipe is closed it says so then, in
    a traceback that nothing here can catch.
    """
    with suppress(AttributeError, OSError, ValueError):
        stream.flush()
    if nobody_reads(stream):
        nowhere = os.open(os.devnull, os.O_WRONLY)
        os.dup2(nowhere, stream.fileno())
        os.close(nowhere)


def only_prints(args: argparse.Namespace) -> bool:
    """Whether what a command prints is all there is to it, and nothing is left undone when
    whoever was reading has read enough."""
    return bool(
        args.button == "list"
        or args.open_networks
        or args.compare is not None
        or args.check_map
        or args.map_blame is not None
        or args.map_diff is not None
        or (args.check_corners and args.out is None)
        or (args.locate is not None and not args.watch)
        or (args.reconcile and not (args.csv or args.geojson or args.svg or args.out))
        or (args.shape and not args.svg)
        or (args.preflight and not args.fix)
        or args.dataset_list is not None
        or args.dataset_info
        or args.dataset_verify
    )


@refusing_nothing()
def main(argv: Sequence[str] | None = None) -> int:
    """Do what a command line says, and give the status to end with.

    What is printed may be read by a program that has had enough before it is over, as
    `head` has. `enodia --open-networks LOG | head -1` printed its line and then a
    traceback. It ends there and says nothing now, with 1, which is what Python ends
    with for it. A command that had more to do than print does say so: the report of
    `--reconcile` comes before the file of its `--csv`, which is then not written.
    """
    parser = build_parser()
    args = None
    try:
        args = parser.parse_args(argv)
        return carry_out(parser, args)
    except BrokenPipeError:
        # There are other pipes, and sockets. One of those is no matter of who reads this.
        if not nobody_reads(sys.stdout):
            raise
        if args is not None and not only_prints(args):
            with suppress(OSError):  # which may be the same pipe, by `2>&1`
                print(NOBODY_READS, file=sys.stderr)
        return 1
    finally:
        let_go_of(sys.stdout)


def carry_out(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Do what a command line that has been read says, or refuse it for what it says."""
    splitting, comparing_maps = args.map_split is not None, args.map_diff is not None
    if args.outings and not splitting:
        args.outing, *others = args.outings
        if others:
            parser.error(
                f"--outing: one walk at a time, and it was given {len(args.outings)}. Only "
                "--map-split takes several"
            )
    status = dataset_cli.run(parser, args)
    if status is not None:
        return status

    reconcile_only = [
        flag
        for flag, given in (
            ("--check-pace", args.check_pace),
            ("--check-passes", args.check_passes),
            ("--path-loss", args.path_loss != PATH_LOSS_EXPONENT),
            ("--csv", args.csv is not None),
            ("--geojson", args.geojson is not None),
        )
        if given
    ]
    if reconcile_only and not args.reconcile:
        parser.error(f"{', '.join(reconcile_only)}: only meaningful together with --reconcile")
    blaming = args.map_blame is not None
    checks = [
        flag
        for flag, given in (
            ("--check-pace", args.check_pace),
            ("--check-passes", args.check_passes),
            ("--check-corners", args.check_corners),
        )
        if given
    ]
    if checks and args.reconcile:
        # A check is printed and that is all there is of it. The first two used to take these
        # and drop them: `--check-passes --csv FILE` ended with 0, and there was no file.
        of_the_report = [
            flag
            for flag, given in (
                ("--csv", args.csv is not None),
                ("--geojson", args.geojson is not None),
                ("--svg", args.svg is not None),
                ("--scans", args.scans),
            )
            if given
        ]
        if of_the_report:
            parser.error(
                f"{', '.join(of_the_report)}: not meaningful with {' or '.join(checks)}. A check "
                "is printed in place of the report of the walk and of the files that go with it"
            )
        if args.path_loss != PATH_LOSS_EXPONENT and not args.check_passes:
            parser.error(
                f"--path-loss: not meaningful with {' or '.join(checks)}. Of the checks, "
                "--check-passes is the one that places the access points"
            )
        if args.pace is not None and args.check_corners:
            parser.error(
                "--pace: not meaningful with --check-corners, which is about the notebook, and "
                "says nothing of where each scan was"
            )
    if args.scans and not (args.reconcile or blaming):
        parser.error("--scans: only meaningful together with --reconcile or --map-blame")
    if args.scans and blaming and not args.map_blame and args.locate is None:
        parser.error(
            "--scans: with --map-blame it takes the words of a street, or --locate, to say "
            "which scans"
        )
    try:
        # Asked here, with every other thing the command line can get wrong,
        # and not found out by the weighing: `--path-loss 0` used to read the
        # log, read the notebook, place every scan and then end in a traceback.
        checked_path_loss(args.path_loss)
    except ValueError as exc:
        parser.error(f"--path-loss: {exc}")
    for card in args.interface or ():
        if UNWRITABLE.search(card):
            # The same door. A card is asked for by its name, of the Wi-Fi daemon and over
            # D-Bus, which takes text and nothing else: one with a byte that is no UTF-8 in
            # its name is a card nobody can scan with from here, whatever the kernel calls
            # it. The walk used to begin all the same, and ended at its first scan in a
            # traceback, with a log of nothing, at the line that printed the name on a
            # Python before 3.15 and at the one that wrote it down on that one.
            parser.error(
                f"-i: {shown(card)} holds a byte that is no UTF-8, and a card can only be asked "
                "for by a name that is text"
            )
    if args.interval is not None and number(args.interval) is None:
        # The same door, for the same reason. `--interval inf` scanned once and
        # then ended in an OverflowError from inside the wait, and a NaN did not
        # wait at all and called every cycle "nan seconds longer than the interval".
        parser.error(
            f"--interval: the seconds between scans are a finite number, not {args.interval:g}"
        )
    if number(args.card_offset) is None:
        # `--card-offset nan` read the whole map and ended in a ValueError at the
        # first level it had to round to a decibel, and inf in an OverflowError.
        parser.error(
            "--card-offset: a card's offset is a finite number of decibels, "
            f"not {args.card_offset:g}"
        )
    if args.max_speed is not None and not (number(args.max_speed) or 0.0) > 0.0:
        # And again. With `--max-speed inf`, or nan, a run that keeps to a pace had every
        # answer after its first at the far end of its stretch, and with nought or less it
        # kept to no speed anybody has. Its log says the speed on the first scan (`ways`),
        # and `Infinity` is a line no reader of a log takes, so that scan was lost with
        # what the run was made with.
        parser.error(
            "--max-speed: the most you move at is a finite number of metres a second, "
            f"above nought, not {args.max_speed:g}"
        )
    geocode_only = [
        flag
        for flag, given in (
            ("--area", args.area is not None),
            ("--marks", args.marks is not None),
            ("--proxy", args.proxy is not None),
            ("--overpass-url", args.overpass_url != OVERPASS_URL),
        )
        if given
    ]
    if geocode_only and not args.geocode:
        parser.error(f"{', '.join(geocode_only)}: only meaningful together with --geocode")
    # `--out` belongs to the commands that write a file of their own.
    from_gps = args.notebook_from_gps
    mending = args.reconcile and args.check_corners
    if args.out is not None and not (
        args.geocode or args.geotag or from_gps or args.export_public or mending
    ):
        parser.error(
            "--out: only meaningful together with --geocode, --geotag, --notebook-from-gps, "
            "--reconcile --check-corners or --export-public"
        )
    merging = args.map_merge is not None
    if args.replace and not (args.map_add or merging):
        parser.error("--replace: only meaningful together with --map-add or --map-merge")
    if args.given_by is not None and not (args.map_add or merging or splitting):
        parser.error("--from: only meaningful together with --map-add, --map-merge or --map-split")
    if args.given_by is not None and given_by(args) is None:
        parser.error("--from: it takes the name of whoever the walks are from")
    split_only = [
        flag for flag, given in (("--on", args.on is not None), ("--copy", args.copy)) if given
    ]
    if split_only and not splitting:
        parser.error(f"{', '.join(split_only)}: only meaningful together with --map-split")
    if splitting and not (args.outings or args.given_by or args.on):
        parser.error(
            "--map-split: what to take out of the map is needed, as the walks of --outing, those "
            "--from somebody, or what is --on a street"
        )
    if args.trust_clock and not (args.geotag or from_gps or args.gps is not None or args.assistant):
        parser.error(
            "--trust-clock: only meaningful together with --geotag, --notebook-from-gps, --gps "
            "or --assistant"
        )
    if args.names_from is not None and not from_gps:
        parser.error("--names-from: only meaningful together with --notebook-from-gps")
    if args.corners is not None and args.shape is None:
        parser.error("--corners: only meaningful together with --shape")
    if from_gps and args.streets is None:
        parser.error("--notebook-from-gps: --streets is needed, to say where the corners are")
    export_only = [
        flag
        for flag, given in (
            ("--ssid", args.ssid != "remove"),
            ("--mac-shaped", args.mac_shaped),
            ("--keep-places", args.keep_places),
            ("--keep-time", args.keep_time),
            ("--keep-equipment", args.keep_equipment),
            ("--key-file", args.key_file is not None),
        )
        if given
    ]
    if export_only and not args.export_public:
        parser.error(f"{', '.join(export_only)}: only meaningful together with --export-public")
    if args.streets is not None and not (
        args.geocode
        or args.reconcile
        or args.map_add
        or args.live_map
        or args.tui
        or from_gps
        or args.corners
        or args.assistant
    ):
        parser.error(
            "--streets: only meaningful together with --geocode, --reconcile, --map-add, "
            "--notebook-from-gps, --shape --corners, --live-map, --tui or --assistant"
        )
    if args.tui_title is not None and not args.tui:
        parser.error("--tui-title: only meaningful together with --tui")
    if args.at is not None and not args.locate:
        parser.error("--at: only meaningful together with --locate LOG, to say which scan of it")
    if args.as_recorded:
        if not replays(args):
            parser.error(
                "--as-recorded: only meaningful together with --locate LOG and --gps, --tui or --at"
            )
        others = ways_asked(args)
        if others:
            parser.error(
                f"{', '.join(others)}: not meaningful with --as-recorded, which goes by the "
                "options that the run had, as its log says them"
            )
    if blaming and args.locate is not None:
        # The answer is what is asked about, and there is one: not that of every scan of a
        # log, nor what a run that is followed says next, which nobody could read as it goes.
        if args.map_blame:
            parser.error(
                "--map-blame: with --locate it takes no words, and says what the answer rests on"
            )
        if args.watch or args.tui:
            parser.error(
                "--map-blame: not meaningful with --watch or --tui. --locate LOG --at SCAN has "
                "the answer of one scan of a run to say it of"
            )
        if args.gps is not None and args.at is None:
            parser.error("--map-blame: with --locate LOG --gps it takes --at, to say which scan")
    # `--tui` with nothing to show is where what to show is chosen (`enodia.start`).
    starting = args.tui and args.locate is None and not args.watch
    alone = (
        "--tui: only meaningful together with --locate LOG, to go through it, with "
        "--locate --watch, to follow the run, or with neither, to choose which"
    )
    if args.tui and not (args.locate or args.watch or starting):
        parser.error(alone)
    # The runs that keep their answers to a pace, one as it happens and one from its log,
    # and whichever of them is chosen.
    comparing = args.compare is not None
    if comparing and len(args.compare) > 2:
        parser.error(
            "--compare: it takes two logs of one walk, or one log of a walk made with two "
            f"cards, and was given {len(args.compare)}"
        )
    paced = args.watch or replays(args) or starting or comparing
    if args.travel != "foot" and not (paced or args.assistant):
        parser.error(
            "--travel: only meaningful together with --locate --watch, --locate LOG with --gps, "
            "--tui or --at, --compare with --map, or --assistant"
        )
    if args.max_speed is not None and not (args.geocode or paced):
        parser.error(
            "--max-speed: only meaningful together with --geocode, --locate --watch, "
            "--locate LOG with --gps, --tui or --at, or --compare with --map"
        )
    if args.max_speed is not None and paced and not args.walking_pace:
        parser.error("--max-speed and --no-walking-pace contradict each other")
    if args.max_speed is not None and args.travel == AUTO:
        parser.error("--max-speed and --travel auto contradict each other")
    if not args.walking_pace and not paced:
        parser.error(
            "--no-walking-pace: only meaningful together with --locate --watch, "
            "--locate LOG with --gps, --tui or --at, or --compare with --map"
        )
    if args.live_map is not None and not (args.watch or args.assistant):
        parser.error("--live-map: only meaningful together with --locate --watch or --assistant")
    if args.surroundings and not (args.geocode and args.streets):
        parser.error("--surroundings: only meaningful together with --geocode and --streets")
    reads_a_log = bool(
        args.reconcile
        or args.map_add
        or args.export_public
        or args.geotag
        or from_gps
        or args.shape
        or (args.geocode and args.marks)
    ) or bool(args.locate)
    if args.outing is not None and not reads_a_log:
        parser.error(
            "--outing: only meaningful together with --reconcile, --map-add, --map-split, "
            "--export-public, --geotag, --notebook-from-gps, --shape, --locate LOG or "
            "--geocode --marks"
        )
    if args.svg is not None and not (args.reconcile or args.shape):
        parser.error("--svg: only meaningful together with --reconcile or --shape")
    if args.svg_names and args.svg is None:
        parser.error("--svg-names: only meaningful together with --svg")
    if args.svg_names and args.shape:
        parser.error("--svg-names: not meaningful with --shape, which draws no networks")
    if args.watch and args.locate != "":
        parser.error(
            "--watch: only meaningful together with --locate and a live scan, not --locate LOG"
        )
    if args.aloud and not (args.preflight or args.assistant):
        parser.error("--aloud: only meaningful together with --preflight or --assistant")
    if args.fix and not args.preflight:
        parser.error("--fix: only meaningful together with --preflight")
    if args.card_offset and not args.check_map:
        parser.error("--card-offset: only meaningful together with --check-map")
    if args.watch and args.dir is not None:
        parser.error(
            "--dir: not meaningful with --locate --watch, which records only to a --log FILE"
        )
    if args.geocode and args.area is None:
        parser.error("--geocode: --area is needed, to say which city the notebook walks")
    mapping = bool(args.map_add) or args.locate is not None or args.check_map
    checking = args.check_corners and not args.reconcile  # the walks of a map, and not one of a log
    # The assistant reaches the map too, so naming one is meaningful with it.
    upgrading = args.map_upgrade is not None
    chooses_a_map = (
        mapping
        or merging
        or splitting
        or comparing_maps
        or upgrading
        or blaming
        or args.check_corners
        or args.assistant
        or starting
        or comparing
    )
    if args.pace is not None and not (args.reconcile or args.map_add):
        parser.error("--pace: only meaningful together with --reconcile or --map-add")
    if args.gps is not None and args.locate == "" and not args.watch:
        parser.error(
            "--gps: with --locate it takes --watch, to set the run against the GPS as it goes, "
            "or the LOG of one, to do it afterwards"
        )
    if args.gps is not None and not (
        args.reconcile
        or args.map_add
        or args.locate
        or args.watch
        or args.assistant
        or starting
        or comparing
    ):
        parser.error(
            "--gps: only meaningful together with --reconcile, --map-add, --locate LOG, "
            "--locate --watch, --compare with --map or --assistant"
        )
    if args.gps is not None and args.check_pace:
        parser.error(
            "--gps: not meaningful with --check-pace, which compares the two ways of doing "
            "without one"
        )
    if args.gps is not None and args.check_corners:
        parser.error(
            "--gps: not meaningful with --check-corners, which is for a walk without one. "
            "--notebook-from-gps writes the notebook of a walk by when a GPS passed each corner"
        )
    map_only = [
        flag
        for flag, given in (
            ("--map", args.map is not None),
            ("--match", args.match != "networks"),
            ("--weigh", args.weigh != "rarity"),
            ("--along", args.along != "levels"),
            ("--sequence", args.sequence != "tie"),
        )
        if given
    ]
    if map_only and not chooses_a_map:
        parser.error(
            f"{', '.join(map_only)}: only meaningful together with "
            "--map-add, --map-merge, --map-split, --map-diff, --map-upgrade, --map-blame, "
            "--locate, --check-map, --check-corners or --compare"
        )
    ways_of_finding = [flag for flag in map_only if flag != "--map"]
    if ways_of_finding and args.check_corners:
        parser.error(
            f"{', '.join(ways_of_finding)}: not meaningful with --check-corners, which knows what "
            "block each scan is on and finds nobody on the map"
        )
    if comparing and args.map is None:
        # A map of one's own is where --locate looks when it is given none. Two logs are
        # set against each other without any, and are gone through on one only when it is
        # named: that is some seconds of work for each, on a map somebody chose for it.
        on_a_map = [
            flag
            for flag, given in (
                *((flag, True) for flag in map_only),
                ("--gps", args.gps is not None),
                ("--travel", args.travel != "foot"),
                ("--max-speed", args.max_speed is not None),
                ("--no-walking-pace", not args.walking_pace),
            )
            if given
        ]
        if on_a_map:
            parser.error(
                f"{', '.join(on_a_map)}: with --compare it takes --map FILE, the map that "
                "each log is gone through on"
            )
    if not args.speak_time and args.say_time_every:
        parser.error("--no-hour and --say-time-every contradict each other")
    if args.sweep == "busy" and not args.fresh:
        # Refused here, with everything else a command line can get wrong. The
        # monitor refuses it as well, but as a traceback, once a new outing has
        # been named and the speech engine started. Only when asked for in so
        # many words: left out, --sweep is all under --no-fresh (`sweep_of`).
        parser.error("--sweep busy and --no-fresh contradict each other")
    commands = [
        flag
        for flag, given in (
            ("--preflight", args.preflight),
            ("--button list", args.button == "list"),
            ("--open-networks", args.open_networks is not None),
            ("--geocode", args.geocode is not None),
            ("--geotag", args.geotag is not None),
            ("--notebook-from-gps", from_gps is not None),
            ("--shape", args.shape is not None),
            ("--reconcile", args.reconcile is not None),
            ("--map-add", args.map_add is not None),
            ("--map-merge", merging),
            ("--map-split", splitting),
            ("--map-diff", comparing_maps),
            ("--map-upgrade", upgrading),
            ("--map-blame", blaming and args.locate is None),
            ("--locate", args.locate is not None),
            ("--check-map", args.check_map),
            ("--check-corners", checking),
            ("--compare", comparing),
            ("--export-public", args.export_public is not None),
        )
        if given
    ]
    if starting and (commands or args.assistant):
        parser.error(alone)
    if args.assistant and commands:
        # Two instructions at once, and the assistant is the menu those commands
        # are on. Running one of them instead of the menu would be answering a
        # question nobody asked.
        parser.error(
            f"--assistant: {', '.join(commands)} is a command of its own, and the assistant "
            "is the menu that runs them"
        )
    if len(commands) > 1:
        # Each of these is a whole run with an exit status of its own, and the
        # dispatch below reaches one of them and returns. The other used to be
        # dropped without a word: `--reconcile LOG NOTEBOOK --map-add LOG
        # NOTEBOOK` printed its report, exited 0, and left the map as it was.
        parser.error(
            f"{', '.join(commands)}: each of these is a command of its own, so give them "
            "one at a time"
        )
    plans = not commands or commands == ["--preflight"] or (commands == ["--locate"] and args.watch)
    if args.sweep == "busy" and not plans:
        # The walk and --locate --watch are the runs that plan what their scans
        # sweep, the assistant's included, and the preflight checks what they
        # need. A --locate of one scan is one round of each card, and a card's
        # first round sweeps every channel, since that is how the planner learns
        # which it has. The other commands scan nothing. Left out, --sweep says
        # nothing to them: it is busy only for the runs that plan.
        parser.error(
            "--sweep busy: only meaningful for the walk, --locate --watch or --preflight, "
            f"not with {commands[0]}"
        )
    walking = (not commands and not starting) or commands == ["--preflight"]
    for flag, said in (("--equipment", args.equipment), ("--walker", args.walker)):
        if said is None:
            continue
        # It is said by the first scan of a log, so by a run that writes its scans in one:
        # the walk, the assistant's and the one the preflight checks for included, or a
        # run that is followed and kept. The screen `--tui` opens on and the assistant
        # take it for the runs they start, and it goes with the ones that keep a log.
        if not plans:
            parser.error(
                f"{flag}: only meaningful for the walk, --locate --watch or --preflight, "
                f"not with {commands[0]}"
            )
        if args.watch and args.log is None:
            parser.error(
                f"{flag}: with --locate --watch it takes --log, since the log is where "
                "it is written"
            )
        if walking and args.no_log_every_scan:
            # A walk's, which is the run that flag is of: one that is followed writes
            # every scan it keeps.
            parser.error(
                f"{flag}: not meaningful with --no-log-every-scan, which leaves out of "
                "the log the scan that would say it"
            )
    # On standard error, so that a report sent to a file is the same report.
    for note in notes_on(args, walking=walking):
        print(f"note: {note}", file=sys.stderr)

    if args.assistant:
        # Imported here and not at the top: the assistant is a leaf this entry
        # point reaches, and cli is what it reaches back into. At the top the
        # two would be a cycle.
        from enodia.assistant import run_assistant

        return run_assistant(args)

    if starting:
        if not on_a_terminal():
            print(NO_TERMINAL, file=sys.stderr)
            return 1
        from enodia.start import run_start

        return run_start(args)

    if args.preflight:
        return run_preflight_command(args)

    if args.button == "list":
        for device in list_input_devices():
            print(f"{device.path}\t{device.name}\t{'media keys' if device.has_media_keys else ''}")
        return 0

    if args.open_networks:
        for found in find_open_networks(args.open_networks):
            network = found.network
            when = found.time.isoformat() if found.time else "?"
            signal = (
                f"{network.signal_dbm} dBm"
                if network.signal_dbm is not None
                else f"{network.signal_percent}%"
            )
            # Through `shown`: a name is a stranger's to choose, and a tab or a
            # newline in one is a column or a row of this listing.
            address, name = shown(network.bssid or "?"), shown(network.ssid) or "<hidden>"
            print(f"{when}\t{signal}\t{address}\t{name}")
        return 0

    if args.export_public:
        return run_export(args)

    if args.geocode:
        return run_geocode(args)

    if args.geotag:
        return run_geotag(args)
    if args.notebook_from_gps:
        return run_notebook(args)
    if args.shape:
        return run_shape(args)

    if args.reconcile:
        return run_reconcile(args)

    if comparing:
        return run_compare(args)

    map_file = Path(args.map) if args.map else map_path()
    if merging:
        return run_merge(args, map_file)
    if splitting:
        return run_split(args, map_file)
    if comparing_maps:
        return run_diff(args, map_file)
    if upgrading:
        return run_upgrade(args, map_file)
    if blaming and not mapping:
        return run_blame(args, map_file)
    if checking:
        return run_corners(args, map_file)
    if mapping:
        return run_map(args, map_file)

    return run_walk(args)


if __name__ == "__main__":
    sys.exit(main())
