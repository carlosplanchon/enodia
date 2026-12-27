"""The scan loop: announce connection changes, signal and new networks, and log every scan."""

from __future__ import annotations

import time
from collections.abc import Callable, Sequence
from datetime import datetime
from threading import Event, Thread
from typing import Any, Self

import ifpeek

from enodia.button import ButtonMarker
from enodia.channels import INTERVAL, ChannelPlanner, scan_with
from enodia.netlog import (
    MARK_EVENT,
    NetworkLog,
    counted,
    last_cycle,
    last_outing,
    number,
    read_log,
    records_for_outing,
    seen_network,
)
from enodia.system import battery
from enodia.voice import Speaker, VoiceController

SCAN_FAILURE_REMINDER = (
    12  # cycles between "still no scan" reminders: a minute at the default interval
)
SUSPEND_THRESHOLD = 1.0  # seconds the two clocks may disagree by before it counts as a suspend
BATTERY_WARNINGS = (20, 10)  # percent: said once each, on the way down


def _boottime() -> float:
    """Seconds since boot, time asleep included. Falls back to the monotonic
    clock where the kernel offers nothing better, and then never sees a suspend."""
    if hasattr(time, "CLOCK_BOOTTIME"):
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.monotonic()


def describe_duration(seconds: float) -> str:
    """'45 seconds', '12 minutes', '2 hours, 5 minutes': a duration for the ear."""
    whole = round(seconds)
    if whole < 60:
        return counted(whole, "second")
    minutes, _ = divmod(whole, 60)
    if minutes < 60:
        return counted(minutes, "minute")
    hours, minutes = divmod(minutes, 60)
    return f"{counted(hours, 'hour')}, {counted(minutes, 'minute')}"


def network_key(ap: Any) -> str:
    """Identity of a scanned network: its BSSID, or the SSID when the backend (iwd) gives none.

    Through `seen_network`, the door a scan goes into the log by, so that this
    is the key the log hands the same network back under. Read straight off the
    access point it was the address as the backend happened to spell it, and a
    backend may spell one in capitals, as NetworkManager does, where the log
    keeps it folded. `--resume` then recovered every network of the street and
    recognised none of them: each was announced a second time and written into
    a second `new` record, which is the one thing resuming is there to prevent.
    """
    return seen_network(ap).key


class WifiMonitor:
    """Polls the Wi-Fi interfaces and reports what changed, by voice and in the log."""

    def __init__(
        self,
        voice: Speaker | None = None,
        log: NetworkLog | None = None,
        interfaces: Sequence[str] | None = None,
        time_between_scans: float | None = None,
        lang: str = "en-US",
        ssid_lang: str = "es-ES",
        log_every_scan: bool = True,
        speak_status: bool = False,
        speak_signal: bool = False,
        say_time_every: float = 0,
        quiet: bool = False,
        speak_time: bool = True,
        fresh_scan: bool = True,
        sweep: str = "all",
        sweep_asked_for: bool = True,
        speak_names_up_to: int = 3,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        boot_clock: Callable[[], float] | None = None,
        battery_reader: Callable[[], tuple[int, str] | None] = battery,
        rfkill_reader: Callable[[str], str | None] | None = None,
        timer: Callable[[], float] = time.perf_counter,
    ) -> None:
        """
        :param interfaces: Wi-Fi interfaces to watch; None is the ones the machine has at
            each cycle, and the ones scanned with until then that it has no longer.
        :param time_between_scans: seconds from the start of one cycle to the
            start of the next. A finite number, or this raises ValueError. None,
            the default, is `channels.INTERVAL` of them, or with `sweep="busy"`
            the interval its planner chooses for the rounds it plans.
        :param lang: language of the announcements.
        :param ssid_lang: language used to pronounce network names.
        :param log_every_scan: record the full access point list on every cycle,
            not only connection changes and new networks.
        :param speak_status: also say the per-cycle status ("Scanning" and the
            time). Events (connection changes, new networks) are always spoken;
            status messages are only printed unless this is set.
        :param speak_signal: also say the signal quality every cycle. Off on its
            own: it is 1.7 seconds of a number that seldom changes.
        :param say_time_every: say the time every this many seconds, as an event
            that is never skipped, even while network names are being read. It
            may then be heard a few seconds after the moment it names. 0 leaves
            the time to `speak_status`, once per cycle and only while the voice
            is free. With both set, this one replaces the per-cycle time.
        :param quiet: say only the time, the button's marks and the failures.
            Nothing about networks or connections: those are in the log. The
            time is said every cycle, or every `say_time_every` seconds.
        :param speak_time: False silences the time everywhere, `quiet` included.
            With a headset button the marks carry the time, and the only thing
            the spoken time was still for is a sign of life.
        :param fresh_scan: ask the Wi-Fi daemon to scan on every cycle, about five
            seconds each. Off, it reads the daemon's current view, which is whatever
            the last full scan saw: cheaper, but stale by days when the laptop
            travelled asleep, and iwd rarely scans by itself while connected.
        :param sweep: which channels each cycle's scan sweeps. "all", every one.
            "busy", as many as fit in `time_between_scans`, chosen by one
            `ChannelPlanner` for every interface, which shares the channels out
            between them: the ones with the most heard on them close by most
            often, and every one within `channels.REVISIT` seconds, or each card's
            whole share each cycle where the interval leaves no room for that.
            With no `time_between_scans` the planner chooses the round, one
            channel in `channels.ROUND` of each card's share, and the cycles come
            as often as such rounds leave them.
            Each scan record then holds what its own round heard. Takes
            `fresh_scan`, and a daemon that can be told which channels to sweep.
        :param sweep_asked_for: whether `sweep` is what the operator asked for, or the
            command line's default. Only when it was asked for is a daemon that sweeps
            every channel whatever it is asked said on the screen (`ChannelPlanner`).
        :param speak_names_up_to: name new networks one by one up to this many
            per cycle; beyond it, say the count and name only the open ones.
        :param clock: source of monotonic time, used to sleep only what is left
            of `time_between_scans` after the cycle's own work.
        :param sleep: how to wait between cycles. The default waits on the stop
            flag, so `stop()` cuts the wait short instead of leaving the loop
            asleep for up to a whole interval.
        :param boot_clock: a clock that keeps counting while the machine is
            suspended, unlike `clock`; the two drifting apart is how a suspend
            is noticed. Defaults to CLOCK_BOOTTIME.
        :param battery_reader: where the charge comes from, for the warnings at
            BATTERY_WARNINGS percent.
        :param rfkill_reader: whether the radio behind an interface is switched
            off: "hard", "soft" or None. The kernel's rfkill switches by default.
        :param timer: what the daemon's answer to a scan is timed by, for the log
            to say how long a scan of every channel took. Not `clock`, which the
            cadence of the walk goes by. A round the planner plans is written with
            the time the planner had it take, by `clock`.
        """
        if time_between_scans is not None and number(time_between_scans) is None:
            # Asked for here, and not found out by the wait. A loop told to wait
            # for infinity scanned once and then ended in an OverflowError from
            # inside the sleep, a cycle into a walk, and one told NaN did not
            # wait at all.
            raise ValueError(
                f"time_between_scans is a finite number of seconds, not {time_between_scans!r}"
            )
        if sweep not in ("all", "busy"):
            raise ValueError(f"sweep is 'all' or 'busy', not {sweep!r}")
        if sweep == "busy" and not fresh_scan:
            raise ValueError(
                "sweep='busy' chooses what each fresh scan sweeps: it takes fresh_scan"
            )
        self.voice: Speaker = voice if voice is not None else VoiceController()
        self.log = log if log is not None else NetworkLog()
        self.interfaces = list(interfaces) if interfaces else None
        self.time_between_scans = INTERVAL if time_between_scans is None else time_between_scans
        self.lang = lang
        self.ssid_lang = ssid_lang
        self.log_every_scan = log_every_scan
        self.speak_status = speak_status
        self.speak_signal = speak_signal
        self.say_time_every = say_time_every
        self._time_last_said: float | None = None
        self.quiet = quiet
        self.speak_time = speak_time
        self.fresh_scan = fresh_scan
        self.sweep = sweep
        self._planner = (
            ChannelPlanner(time_between_scans, asked_for=sweep_asked_for)
            if sweep == "busy"
            else None
        )
        self.speak_names_up_to = speak_names_up_to
        self._stopping = Event()
        self._sleep = sleep if sleep is not None else self._wait
        self._clock = clock
        self._timer = timer
        self._answered_in: float | None = None  # seconds the daemon took over its last scan
        # On the real monotonic clock the boot clock is the real one too. With a
        # stand-in `clock` and no stand-in to pair it with, suspend detection is
        # simply off: measuring a fake monotonic clock against the real boot
        # clock would read as a suspend of hours.
        if boot_clock is None and clock is time.monotonic:
            boot_clock = _boottime
        self._boot_clock: Callable[[], float] | None = boot_clock
        self._last_tick: tuple[float, float] | None = None
        self._battery = battery_reader
        self._rfkill = rfkill_reader
        self._battery_warned: set[int] = set()
        self._scan_failures: dict[str, int] = {}
        # The cards this walk has scanned with, in the order it first did: where none is
        # named, one the machine has no longer is still a card of the walk (`wifi_interfaces`).
        self._scanned_with: dict[str, None] = {}
        # Taken from the log rather than started at zero: `--resume`, and a
        # `--log FILE` written to a second time, both carry on into a file that
        # already has cycles in it, and a number used twice folds two places
        # into one scan at the earlier of them. Unique per file, not per process.
        self._cycle = last_cycle(self.log.path)
        self._thread: Thread | None = None
        self.button: ButtonMarker | None = None
        self.marks = 0
        self.old_ap: dict[str, tuple[str | None, str | None]] = {}
        self.scanned_networks: set[str] = set()

    def _wait(self, seconds: float) -> None:
        """Wait between cycles, waking at once if the loop was asked to stop."""
        self._stopping.wait(seconds)

    def stop(self) -> None:
        """Ask the scan loop to finish after the current cycle."""
        self._stopping.set()

    def wifi_interfaces(self) -> list[str]:
        """The interfaces to watch this cycle.

        With none named, the ones the machine has now, and after them the ones this
        walk has scanned with and the machine has no longer. A card pulled out half
        way, or let go of by its driver, used to be left out and no more: where
        another went on scanning nothing was said of it and nothing written, and in
        the log its scans stopped as if they had been asked to. So it is asked for
        all the same, as a card named with `-i` is, and fails as that one does: said
        once and then by the minute, written at every cycle, and said again when it
        is back. A card that never gave the walk a scan is not kept, since the walk
        has nothing of it to miss.

        They are the cards of this run, and no further: a walk carried on with
        `--resume` is made with the ones there are then, which its first scan says.
        """
        if self.interfaces:
            return list(self.interfaces)
        there = ifpeek.get_wifi_interfaces()
        return [*there, *(card for card in self._scanned_with if card not in there)]

    @staticmethod
    def actual_time(now: datetime | None = None) -> str:
        """The time as Enodia says it: '17 hours, 25 minutes, 10 seconds'.

        On the 24-hour clock, because what is heard gets written in the notebook
        and the notebook is read on the 24-hour clock (see `enodia.reconcile`).
        """
        if now is None:
            # Local wall-clock time, naive on purpose: it is what gets said and written down.
            now = datetime.now()  # noqa: DTZ005
        return f"{now.hour} hours, {now.minute} minutes, {now.second} seconds"

    @staticmethod
    def association_signal(interface: str) -> dict[str, int | None]:
        """How the access point `interface` is associated to comes through.

        The same fields a scanned network carries, so an association can be
        compared with the scans around it.
        """
        return {
            "frequency": ifpeek.access_point_frequency(interface),
            "signal_dbm": ifpeek.access_point_signal_dbm(interface),
            "signal_percent": ifpeek.access_point_signal_percent(interface),
        }

    def say_actual_network(
        self,
        actual_network: str,
        bssid: str | None,
        interface: str,
    ) -> None:
        """Announce and log the network an interface is now associated to."""
        self.voice.say("Now connected to", lang=self.lang, silent=self.quiet)
        self.voice.say(actual_network, lang=self.ssid_lang, silent=self.quiet)
        self.log.record_connected(
            actual_network, bssid, interface, **self.association_signal(interface)
        )

    def check_connection(self, interface: str) -> None:
        """Announce association changes on `interface`, or its signal quality if unchanged.

        An association is identified by ESSID *and* BSSID, so moving between two
        access points of the same extended network -- two `Ceibal` on the same
        street -- is seen and recorded. A roam is only logged and printed, never
        spoken unless `speak_status` is set: the network's name has not changed,
        and the audio channel is the scarce one.
        """
        essid = ifpeek.access_point_essid(interface)
        bssid = ifpeek.access_point_mac_address(interface)
        # An interface never seen before counts as disconnected, so starting up
        # with no association announces nothing.
        previous = self.old_ap.get(interface, (None, None))
        if (essid, bssid) != previous:
            if essid is None:
                self.voice.say("Now disconnected", lang=self.lang, silent=self.quiet)
                self.log.record_disconnected(interface)
            elif previous[0] == essid:
                self.voice.say(
                    f"Roaming on {essid}",
                    lang=self.lang,
                    silent=self.quiet or not self.speak_status,
                )
                self.log.record_connected(
                    essid, bssid, interface, **self.association_signal(interface)
                )
            else:
                self.say_actual_network(essid, bssid, interface)
            self.old_ap[interface] = (essid, bssid)
        elif essid:
            signal_percent = ifpeek.access_point_signal_percent(interface)
            self.voice.say(
                f"Signal quality is {signal_percent}",
                lang=self.lang,
                silent=self.quiet or not self.speak_signal,
                status=True,
            )

    def resume_from_log(self) -> int:
        """Seed the networks already seen from the log, and return how many were recovered.

        An outing that is interrupted and restarted should not announce every
        network again: the log is the memory of what has been seen. Networks
        recorded by earlier outings into the same log count as seen too. The
        mark count carries on as well, so the numbers said after a restart do
        not collide with the ones already in the notebook. And the outing is the
        one already in the file: this is the same walk, interrupted, and the map
        has to see it as one.
        """
        try:
            records = read_log(self.log.path)
        except OSError:
            return 0
        carried = last_outing(self.log.path)
        if carried:
            self.log.outing = carried
        # Every network in the file, deliberately: an outing that walked past
        # this one's street last week already said those names out loud, and the
        # point of the whole file is not to say them again. An anonymous network
        # answers to the empty key here, so the first one heard stands for all of
        # them and the rest are not announced. Nothing can tell them apart, and
        # announcing one every cycle for four hours would be worse than quiet.
        recovered = {network.key for record in records for network in record.networks}
        recovered -= self.scanned_networks
        self.scanned_networks |= recovered
        # The marks, though, are this walk's alone. Every run numbers them from
        # one, so an older outing in the same file that reached mark 100 used to
        # make this one carry on at 101, and the paper says 3.
        mine = records_for_outing(records, carried)
        self.marks = max(
            [self.marks, *(r.number for r in mine if r.event == MARK_EVENT and r.number)]
        )
        return len(recovered)

    def warn(self, text: str) -> None:
        """Say something of the walk itself, which waits for no network's name to be said.

        All of it goes this way, the good news with the bad: a scan that is back, said
        after the names, would be heard after the next one that failed.
        """
        self.voice.say(text, lang=self.lang, urgent=True)

    def button_overran(self) -> None:
        """The kernel dropped input. Say so, and write it down.

        A press that never arrived is a crossing that never arrived, and the
        numbers said afterwards carry on as if nothing had gone missing, so the
        paper and the log agree with each other and both are short a corner.
        Nothing here can recover it. What it can do is refuse to let it pass
        quietly, and leave a record where the reconciliation will run into it.
        """
        print("The button's queue overran: a mark may be missing.")
        self.log.record_button_lost("SYN_DROPPED")
        self.warn("Button overflow, a mark may be missing")

    def mark(self, key: int | None = None, ago: float = 0.0) -> int:
        """A press of the headset button: a crossing, passed now.

        Says the number so that the operator writes it next to the crossing's
        name: "Mark 7" on the headphones, "7 Rivera y Obligado" on the paper,
        and the reconciliation joins the two by the number.
        """
        self.marks += 1
        print(f"Mark {self.marks}.")
        self.log.record_mark(self.marks, key, ago)
        self.warn(f"Mark {self.marks}")
        return self.marks

    def use_button(self, button: ButtonMarker) -> None:
        """Take presses from `button` as marks, and stop it on `close()`."""
        button.on_press = self.mark
        if button.on_lost is None:
            button.on_lost = lambda path: self.warn("Button lost")
        if button.on_lost_events is None:
            button.on_lost_events = self.button_overran
        self.button = button
        button.start()

    def radio_blocked(self, interface: str) -> str | None:
        """ "hard", "soft" or None: whether rfkill has the radio behind `interface` off.

        What distinguishes a street with no Wi-Fi from a radio that was switched
        off by an airplane-mode key knocked inside the backpack: both scan to
        nothing. The interface's operstate is not it: that is the association,
        and a whole outing is walked joined to no network, DOWN to the kernel,
        with forty networks in view.
        """
        reader = self._rfkill if self._rfkill is not None else ifpeek.interface_rfkill
        try:
            return reader(interface)
        # Anything at all: sysfs misbehaving is not where the walk ends.
        except Exception as exc:  # noqa: BLE001
            print(f"Could not read the radio switch of {interface}: {exc}")
            return None

    def check_battery(self) -> None:
        """Say when the battery crosses each of BATTERY_WARNINGS on the way down.

        Four hours in a backpack is a battery's worth, and the screen that would
        show the gauge is shut. Said once per threshold, and not at all while
        charging: a laptop on mains is not in a backpack.
        """
        reading = self._battery()
        if reading is None:
            return
        percent, status = reading
        if status in ("Charging", "Full", "Not charging"):  # on mains, one way or another
            return
        crossed = [
            threshold
            for threshold in BATTERY_WARNINGS
            if percent <= threshold and threshold not in self._battery_warned
        ]
        if crossed:
            # Every threshold this reading is under, taken together. Taken one at
            # a time, a walk begun at 8% was told so on its first cycle, for the
            # 20, and told the same thing again five seconds later, for the 10.
            self._battery_warned.update(crossed)
            print(f"Battery at {percent} percent.")
            self.warn(f"Battery at {percent} percent")

    def scan_access_points(
        self, interface: str, frequencies: frozenset[int] | None = None
    ) -> ifpeek.WifiScan | None:
        """Nearby access points as the Wi-Fi daemon sees them, and the frequencies
        the scan swept to hear them; None if it could not scan. With
        `frequencies`, the daemon is asked to sweep those only.

        How long the daemon was in answering is kept for the log, by the timer: the
        scan alone, and not the saying that the scans are back, which a voice that
        speaks before it returns can take seconds over."""
        started = self._timer()
        try:
            found = scan_with(interface, self.fresh_scan, frequencies)
        # Anything at all: no daemon, no [scan] extra, D-Bus refusing, a card the daemon
        # does not have -- the loop must go on.
        except Exception as exc:  # noqa: BLE001
            self.scan_failed(interface, str(exc))
            return None
        self._answered_in = self._timer() - started
        self.scan_recovered(interface)
        return found

    def scan_planned(self, interface: str, planner: ChannelPlanner) -> ifpeek.WifiScan | None:
        """A scan of the channels `planner` chooses for `interface`, and what it heard on
        them (`ChannelPlanner.sweep`, which `--locate --watch` plans its rounds with too).

        The planner is told how the round went, and anything it has to say about
        it is printed. A round of some channels comes back with what the round
        itself heard, and one that cannot say what it swept with nothing.
        """
        found, note = planner.sweep(
            interface,
            lambda frequencies: self.scan_access_points(interface, frequencies),
            self._clock,
        )
        if note is not None:
            print(f"{interface}: {note}")
        return found

    def scan_failed(self, interface: str, reason: str, spoken: str = "Scan failed") -> None:
        """A cycle without a scan is a hole in the record: say so, and keep saying so.

        The reason is printed every time, but the screen is shut inside a
        backpack. So it is also spoken -- `spoken` the first time, and then once
        every SCAN_FAILURE_REMINDER cycles while it lasts -- because a heartbeat
        that sounds healthy over a log filling with nothing is the one failure
        the operator cannot hear.
        """
        failures = self._scan_failures.get(interface, 0)
        self._scan_failures[interface] = failures + 1
        print(f"Scan failed on {interface}: {reason}")
        self.log.record_scan_failed(interface, reason)
        if failures == 0:
            self.warn(f"{spoken} on {interface}")
        elif failures % SCAN_FAILURE_REMINDER == 0:
            self.warn(f"Still no scan on {interface}")

    def no_card(self, reason: str) -> None:
        """A cycle with no card to scan with is a hole in the record as well: written as one.

        With no `-i` the cards are whichever the machine has at each cycle, and a
        cycle in which it had none said "Interface not found" and wrote nothing: in
        the log the scans stopped and started again, with nothing between them to
        say that nobody was listening. So it is a `scan_failed` as any other is,
        for every cycle it costs, and it names no card, there being none to name.
        That is what `--locate --watch` writes of the same thing, in the same
        words, and how what goes through a log knows a cycle in which no card
        could scan.

        It is of a walk that has not scanned with any card yet, and of a machine
        that would not say which cards it has. A walk that has scanned goes on
        asking for the cards it scanned with (`wifi_interfaces`), and what is
        written then is of each of them. And it is said at every such cycle, as it
        was before, and not once and then by the minute as a card that fails is.
        """
        print(f"Scan failed: {reason}")
        self.log.record_scan_failed(None, reason)
        self.warn("Interface not found.")

    def scan_recovered(self, interface: str) -> None:
        """Say that scanning works again, if it had stopped working."""
        if self._scan_failures.pop(interface, 0):
            self.warn(f"Scanning again on {interface}")

    def notice_sleep(self, now: float) -> None:
        """Notice that the machine was suspended since the last cycle, and say so.

        A closed lid suspends most laptops, and this one runs with the lid
        closed inside a backpack. CLOCK_BOOTTIME keeps counting through a
        suspend and CLOCK_MONOTONIC does not, so the two drifting apart between
        one cycle and the next is exactly the time asleep. The log gets a
        `suspended` record so the hole in it is explained.

        `now` is the monotonic reading the loop already took for this cycle.
        """
        if self._boot_clock is None:
            return
        tick = (now, self._boot_clock())
        if self._last_tick is not None:
            slept = (tick[1] - self._last_tick[1]) - (tick[0] - self._last_tick[0])
            if slept >= SUSPEND_THRESHOLD:
                print(f"The laptop slept for {describe_duration(slept)}.")
                self.log.record_suspended(slept)
                self.warn(f"The laptop slept for {describe_duration(slept)}")
        self._last_tick = tick

    def scan_networks(self) -> list[Any]:
        """One monitoring cycle over every Wi-Fi interface.

        Returns the networks seen for the first time.
        """
        self.voice.say(
            "Scanning", lang=self.lang, silent=self.quiet or not self.speak_status, status=True
        )
        self._cycle += 1
        try:
            interfaces = self.wifi_interfaces()
        # Anything at all, as with a scan: a kernel that does not say which cards there
        # are is not where the walk ends. It is a cycle with nothing to scan with.
        except Exception as exc:  # noqa: BLE001
            self.no_card(f"could not ask which Wi-Fi interfaces there are: {exc}")
            return []
        if not interfaces:
            self.no_card("no Wi-Fi interface found")
            return []

        new_networks: list[Any] = []
        for interface in interfaces:
            try:
                self.check_connection(interface)
            # Reading who you are joined to is a side question, and the walk is
            # the scanning. A D-Bus call for the association falling over used
            # to end the outing with a traceback while the scan itself was fine.
            # Not recorded as `scan_failed`: nothing has failed to scan yet.
            except Exception as exc:  # noqa: BLE001
                print(f"Could not read the association of {interface}: {exc}")
            blocked = self.radio_blocked(interface)
            if blocked:
                # Nothing the daemon answers now is worth recording: a hole in the
                # record, said and written as one, not as an empty street.
                self.scan_failed(interface, f"radio {blocked} blocked (rfkill)", "Radio blocked")
                continue
            # How the scan goes, for the log to say beside what it swept: what it asks
            # the daemon to sweep, None for every channel, and how long that takes. Of
            # a round the planner plans, as the planner had it, which is how it told
            # what the round itself heard from what the ones before it did.
            asked: frozenset[int] | None = None
            took: float | None = None
            if self._planner is not None:
                found = self.scan_planned(interface, self._planner)
                card = self._planner.cards.get(interface)
                if card is not None:
                    asked, took = card.asked, card.took
            else:
                found = self.scan_access_points(interface)
                took = self._answered_in
            if found is None:
                continue
            self._scanned_with[interface] = None
            ap_list = found.access_points
            heard = counted(len(ap_list), "network")
            if self.sweep == "busy" and found.swept is not None:
                heard += f" on {counted(len(found.swept), 'channel')}"
            print(f"{interface}: {heard}")
            if self.log_every_scan:
                self.log.record_scan(ap_list, interface, self._cycle, found.swept, asked, took)
            for ap in ap_list:
                key = network_key(ap)
                if key not in self.scanned_networks:
                    self.scanned_networks.add(key)
                    new_networks.append(ap)

        if new_networks:
            self.log.record_new_networks(new_networks)
            self.announce_new_networks(new_networks)
        return new_networks

    def announce_new_networks(self, new_networks: Sequence[Any]) -> None:
        """Say what is new without hogging the headphones.

        Up to `speak_names_up_to` new networks are named one by one. Past that
        only the count is said -- twenty-five names in a row can be neither
        written down nor remembered, and while they are being spoken nothing
        else can be -- plus the names of the open ones, which are the ones
        worth hearing. The log has every name regardless.
        """
        count = len(new_networks)
        if count == 1:
            self.voice.say("New network found", lang=self.lang, silent=self.quiet)
        else:
            self.voice.say(f"{count} new networks", lang=self.lang, silent=self.quiet)
        if count <= self.speak_names_up_to:
            named = list(new_networks)
        else:
            named = [ap for ap in new_networks if (ap.security or "").lower() == "open"]
            if named:
                self.voice.say(f"{len(named)} open", lang=self.lang, silent=self.quiet)
        # One name once: a terminal's nine open access points share a single SSID,
        # and nine repetitions of it through the headphones say nothing the first did not.
        names: list[str] = []
        for ap in named:
            if ap.ssid not in names:
                names.append(ap.ssid)
        for name in names:
            self.voice.say(name, lang=self.ssid_lang, silent=self.quiet, optional=True)

    def say_time(self, now: float) -> None:
        """Say the time after a cycle that began at `now` on the monotonic clock.

        Two rhythms. With `say_time_every`, every that many seconds, queued as an
        event so that it is never skipped, and ahead of any network's name, which
        would have it said late: a fixed beat for the notebook. Without
        it, every cycle as a status, only while the voice is free, so that it is
        never late.
        """
        if self.say_time_every > 0:
            due = self._time_last_said is None or now - self._time_last_said >= self.say_time_every
            if due:
                self._time_last_said = now
                self.voice.say(
                    self.actual_time(), lang=self.lang, silent=not self.speak_time, urgent=True
                )
            return
        self.voice.say(
            self.actual_time(),
            lang=self.lang,
            silent=not self.speak_time or not (self.speak_status or self.quiet),
            status=True,
        )

    def scan_networks_loop(self, cycles: int = 0) -> None:
        """Scan forever, or `cycles` times, saying the time between scans.

        Sleeps only what is left of `time_between_scans` after the cycle's own
        work, so scans keep the cadence that was asked for instead of drifting
        by however long the cycle took. Evenly spaced scans are what let
        `enodia.reconcile` place them along the route. Where the interval is the
        planner's to choose, what is left is of the one it chose for the rounds
        of this cycle.
        """
        done = 0
        while (cycles <= 0 or done < cycles) and not self._stopping.is_set():
            started = self._clock()
            self.notice_sleep(started)
            self.check_battery()
            self.scan_networks()
            self.say_time(started)
            done += 1
            if cycles <= 0 or done < cycles:
                interval = self.time_between_scans
                if self._planner is not None and self._planner.chooses:
                    interval = self._planner.interval
                remaining = interval - (self._clock() - started)
                if remaining > 0:
                    print(f"Waiting {remaining:.1f} seconds.")
                    self._sleep(remaining)
                else:
                    print(f"Cycle took {-remaining:.1f} seconds longer than the interval.")

    def auto_scan(self, cycles: int = 0) -> Thread:
        """Run the scan loop in its own thread and return it.

        The thread is a daemon, so it never keeps the interpreter alive on its
        own, and `stop()` or `close()` ends it. Prefer the context manager:

            with WifiMonitor(voice=voice, log=log) as monitor:
                monitor.auto_scan()
                ...
        """
        self._stopping.clear()
        self._thread = Thread(
            target=self.scan_networks_loop,
            kwargs={"cycles": cycles},
            name="enodia-scan",
            daemon=True,
        )
        self._thread.start()
        return self._thread

    def close(self, timeout: float = 5.0) -> None:
        """Stop the scan loop, wait for its thread, and close the voice.

        The voice is closed only if it queues speech (`BackgroundVoice`), so
        that whatever is still queued gets said before the program ends.
        """
        self.stop()
        if self._thread is not None:
            self._thread.join(timeout=timeout)
            self._thread = None
        if self.button is not None:
            self.button.close()
        close_voice = getattr(self.voice, "close", None)
        if close_voice is not None:
            close_voice()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()
