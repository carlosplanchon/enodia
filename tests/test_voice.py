"""Tests for the speech engines. No audio is produced: subprocess calls are captured."""

import errno
import io
import os
import subprocess
import sys
import threading
import time

import pytest

from enodia import voice
from enodia.voice import (
    BackgroundVoice,
    Cut,
    ESpeak,
    VoiceController,
    VoiceCut,
    VoiceError,
    VoiceUnavailable,
    default_voice,
    split_into_sentences,
)


class Recorder:
    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((list(argv), kwargs))
        return subprocess.CompletedProcess(argv, 0)


@pytest.fixture
def run(monkeypatch):
    recorder = Recorder()
    monkeypatch.setattr(voice, "_carried_out", recorder)
    return recorder


@pytest.fixture
def engines(monkeypatch):
    """Pretend every engine is installed."""
    monkeypatch.setattr(voice.shutil, "which", lambda name: f"/usr/bin/{name}")


def test_split_into_sentences():
    assert split_into_sentences("Now connected to home. Signal is fine! Really?") == [
        "Now connected to home.",
        "Signal is fine!",
        "Really?",
    ]
    assert split_into_sentences("  ") == []
    assert split_into_sentences("no punctuation") == ["no punctuation"]


def test_espeak_say_uses_stdin_and_arg_list(run, engines):
    ESpeak().say('hello"; rm -rf ~; "', lang="es-ES")
    argv, kwargs = run.calls[0]
    assert argv[0] == "/usr/bin/espeak-ng"
    assert argv[1:] == ["-v", "es", "-p", "30", "-a", "200", "--stdin"]
    assert kwargs["input"] == 'hello"; rm -rf ~; "\n'


def test_espeak_is_tried_without_a_sound(run, engines):
    ESpeak().try_silently("es-ES")
    argv, _ = run.calls[0]
    assert "-q" in argv and argv[argv.index("-v") + 1] == "es"


def test_espeak_generate_file(run, engines, tmp_path):
    ESpeak(pitch=50, amplitude=100, extra_args=["-s", "150"]).generate_file(
        tmp_path / "x.wav", "hi"
    )
    argv, kwargs = run.calls[0]
    assert argv[1:] == [
        "-v",
        "en",
        "-p",
        "50",
        "-a",
        "100",
        "-s",
        "150",
        "-w",
        str(tmp_path / "x.wav"),
        "--stdin",
    ]
    assert kwargs["input"] == "hi\n"


def test_espeak_falls_back_to_classic_binary(run, monkeypatch):
    monkeypatch.setattr(
        voice.shutil, "which", lambda name: "/usr/bin/espeak" if name == "espeak" else None
    )
    ESpeak().say("hi")
    assert run.calls[0][0][0] == "/usr/bin/espeak"


def test_missing_engine_raises(monkeypatch, run):
    monkeypatch.setattr(voice.shutil, "which", lambda name: None)
    with pytest.raises(VoiceUnavailable):
        ESpeak().say("hi")
    with pytest.raises(VoiceUnavailable):
        ESpeak().generate_file("x.wav", "hi")
    assert run.calls == []


def test_run_translates_missing_binary(monkeypatch):
    def missing(argv, **kwargs):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(voice, "_carried_out", missing)
    with pytest.raises(VoiceUnavailable):
        voice._run(["nope"], "hi")


def test_run_includes_stderr_in_the_error(monkeypatch):
    def failing(argv, **kwargs):
        raise subprocess.CalledProcessError(2, argv, stderr=b"something went wrong")

    monkeypatch.setattr(voice, "_carried_out", failing)
    with pytest.raises(VoiceError, match="status 2: something went wrong"):
        voice._run(["/usr/bin/espeak-ng"], "hi")


def test_engine_failure_raises_voice_error(monkeypatch, engines):
    def failing(argv, **kwargs):
        raise subprocess.CalledProcessError(1, argv)

    monkeypatch.setattr(voice, "_carried_out", failing)
    with pytest.raises(VoiceError) as info:
        ESpeak().say("hi")
    assert not isinstance(info.value, VoiceUnavailable)


class FakeVoice:
    def __init__(self):
        self.spoken = []

    def say(self, text, lang="en-US"):
        self.spoken.append((text, lang))

    def generate_file(self, destiny_path, text, lang="en-US"):
        return ("file", str(destiny_path), text, lang)


def test_controller_silent_only_prints(capsys):
    fake = FakeVoice()
    VoiceController(fake).say("Now connected to", silent=True)
    assert fake.spoken == []
    assert "Say (Silent: True) > Now connected to" in capsys.readouterr().out


def test_what_is_printed_of_a_name_cannot_drive_the_terminal(capsys):
    # The line is printed for every name said, and a name is whatever the
    # stranger who chose it put in it. The voice still gets it as it came.
    fake = FakeVoice()
    VoiceController(fake).say("\x1b[2Jgone\nMark 7", lang="es-ES", print_statement=True)
    assert fake.spoken == [("\x1b[2Jgone\nMark 7", "es-ES")]
    out = capsys.readouterr().out
    assert "Say (Silent: False) > \\x1b[2Jgone\\nMark 7\n" in out
    assert "Enodia > \\x1b[2Jgone\\nMark 7\n" in out  # and the line for each sentence as well
    assert "\x1b" not in out


def test_controller_speaks_each_sentence_as_written(capsys):
    fake = FakeVoice()
    VoiceController(fake).say("Hello World. New network found!", lang="es-ES", print_statement=True)
    assert fake.spoken == [("Hello World.", "es-ES"), ("New network found!", "es-ES")]
    out = capsys.readouterr().out
    assert "Say (Silent: False) > Hello World. New network found!" in out
    assert "Enodia > Hello World." in out


def test_controller_options(capsys):
    fake = FakeVoice()
    VoiceController(fake).say("Keep. Case.", split_sentences=False, say_silent=True)
    assert fake.spoken == [("Keep. Case.", "en-US")]
    assert capsys.readouterr().out == ""


def test_controller_empty_text_is_not_spoken():
    fake = FakeVoice()
    VoiceController(fake).say("", say_silent=True)
    assert fake.spoken == []


def test_controller_without_voice_is_print_only(capsys):
    controller = VoiceController()
    controller.say("hello")
    assert not controller.available
    assert "hello" in capsys.readouterr().out


def test_controller_load_voice_class_or_instance():
    controller = VoiceController()
    controller.load_voice(FakeVoice)
    assert isinstance(controller.selected_voice, FakeVoice)
    fake = FakeVoice()
    controller.load_voice(fake)
    assert controller.selected_voice is fake
    assert controller.available
    assert controller.generate_file("out.wav", "hi", lang="es-ES") == (
        "file",
        "out.wav",
        "hi",
        "es-ES",
    )


def test_controller_generate_file_without_voice():
    with pytest.raises(VoiceUnavailable):
        VoiceController().generate_file("out.wav", "hi")


def test_controller_disables_voice_when_engine_is_missing(capsys):
    class Missing:
        def say(self, text, lang="en-US"):
            raise VoiceUnavailable("espeak-ng is not installed")

    controller = VoiceController(Missing())
    controller.say("hello")
    controller.say("again")
    assert not controller.available
    assert controller.disabled_reason == "espeak-ng is not installed"
    assert capsys.readouterr().out.count("voice disabled") == 1
    controller.load_voice(FakeVoice())
    assert controller.available


def test_controller_keeps_going_after_engine_error(capsys):
    class Flaky:
        def __init__(self):
            self.calls = 0

        def say(self, text, lang="en-US"):
            self.calls += 1
            raise VoiceError("espeak-ng exited with status 1")

    flaky = Flaky()
    controller = VoiceController(flaky)
    controller.say("one. two.")
    assert flaky.calls == 2
    assert controller.available
    assert capsys.readouterr().out.count("could not say") == 2


def test_default_voice_is_espeak_when_installed(monkeypatch):
    monkeypatch.setattr(voice.shutil, "which", lambda name: f"/usr/bin/{name}")
    assert isinstance(default_voice(), ESpeak)


def test_default_voice_none(monkeypatch):
    monkeypatch.setattr(voice.shutil, "which", lambda name: None)
    assert default_voice() is None


# --- BackgroundVoice: the voice must not hold up the scan cycle -----------------


class BlockingController(VoiceController):
    """Controller that records what it speaks and holds each utterance until released."""

    def __init__(self):
        super().__init__()
        self.said = []
        self.gate = threading.Event()
        self.speaking = threading.Event()

    @property
    def available(self):
        return True

    def say(self, text, lang="en-US", **kwargs):
        self.speaking.set()
        self.gate.wait(timeout=5)
        self.said.append(text)


def queued(voice, controller, text, **kwargs):
    """Queue an utterance and wait until the speaking thread has picked the first one up."""
    voice.say(text, **kwargs)
    controller.speaking.wait(timeout=5)


def test_background_voice_speaks_in_order_and_returns_at_once():
    controller = BlockingController()
    voice = BackgroundVoice(controller)
    queued(voice, controller, "first")
    voice.say("second")
    assert voice.pending == 1  # "first" has left the queue: say() does not wait for the audio
    controller.gate.set()
    voice.close()
    assert controller.said == ["first", "second"]


def test_background_voice_says_without_a_word_where_something_else_is_drawn(capsys):
    controller = BlockingController()
    voice = BackgroundVoice(controller)
    voice.prints = False
    queued(voice, controller, "Freire")
    controller.gate.set()
    voice.close()
    assert controller.said == ["Freire"] and capsys.readouterr().out == ""


def test_background_voice_drops_optional_utterances_when_it_falls_behind():
    controller = BlockingController()
    voice = BackgroundVoice(controller, maxsize=3)
    queued(voice, controller, "first")
    for index in range(5):
        voice.say(f"network {index}", optional=True)
    assert (voice.pending, voice.dropped) == (3, 2)
    controller.gate.set()
    voice.close()
    assert controller.said == ["first", "network 0", "network 1", "network 2"]


def test_background_voice_makes_room_for_what_must_be_said():
    controller = BlockingController()
    voice = BackgroundVoice(controller, maxsize=2)
    queued(voice, controller, "first")
    voice.say("network a", optional=True)
    voice.say("network b", optional=True)
    voice.say("17 hours, 45 minutes, 0 seconds")  # the time goes in; the oldest name drops out
    assert (voice.pending, voice.dropped) == (2, 1)
    controller.gate.set()
    voice.close()
    assert controller.said == ["first", "network b", "17 hours, 45 minutes, 0 seconds"]


def test_background_voice_keeps_the_newest_when_nothing_is_optional():
    controller = BlockingController()
    voice = BackgroundVoice(controller, maxsize=2)
    queued(voice, controller, "first")
    voice.say("a")
    voice.say("b")
    voice.say("c")
    controller.gate.set()
    voice.close()
    assert controller.said == ["first", "b", "c"]  # "a", the oldest, was dropped


def test_background_voice_silent_and_empty_are_never_queued(capsys):
    voice = BackgroundVoice(BlockingController())
    voice.say("hidden", silent=True)
    voice.say("")
    assert voice.pending == 0
    assert "Say (Silent: True) > hidden" in capsys.readouterr().out


def test_background_voice_without_an_engine_starts_no_thread():
    voice = BackgroundVoice(VoiceController())  # no voice loaded
    voice.say("nobody hears this")
    assert voice.pending == 0 and not voice.available
    voice.close()  # no thread to close


def test_background_voice_ignores_speech_after_close():
    controller = BlockingController()
    voice = BackgroundVoice(controller)
    controller.gate.set()
    queued(voice, controller, "first")
    voice.close()
    voice.say("too late")
    assert voice.pending == 0
    assert controller.said == ["first"]


def test_background_voice_generate_file_is_synchronous(monkeypatch, tmp_path):
    controller = VoiceController(ESpeak())
    monkeypatch.setattr(voice, "_which", lambda *names: "/usr/bin/espeak-ng")
    calls = []
    monkeypatch.setattr(voice, "_run", lambda argv, text, cut=None: calls.append(argv))
    BackgroundVoice(controller).generate_file(tmp_path / "out.wav", "hello")
    assert calls and "-w" in calls[0]


def test_status_is_skipped_while_the_voice_is_busy():
    # "Scanning", the signal and the time report a state: said late they are
    # wrong, and the next cycle brings a current one. Events still queue.
    controller = BlockingController()
    voice = BackgroundVoice(controller)
    queued(voice, controller, "first")  # being spoken, and held
    assert not voice.idle
    voice.say("17 hours, 45 minutes, 17 seconds", status=True)
    voice.say("New network found")
    voice.say("Scanning", status=True)
    assert (voice.pending, voice.skipped) == (1, 2)
    controller.gate.set()
    voice.close()
    assert controller.said == ["first", "New network found"]


def test_status_is_said_when_the_voice_is_idle():
    controller = BlockingController()
    controller.gate.set()
    voice = BackgroundVoice(controller)
    assert voice.idle
    voice.say("17 hours, 45 minutes, 17 seconds", status=True)
    voice.close()
    assert controller.said == ["17 hours, 45 minutes, 17 seconds"] and voice.skipped == 0
    assert voice.idle


def test_idle_is_false_while_speaking_even_with_an_empty_queue():
    controller = BlockingController()
    voice = BackgroundVoice(controller)
    queued(voice, controller, "first")
    assert voice.pending == 0 and not voice.idle  # the queue is empty, but it is speaking
    controller.gate.set()
    voice.close()


def test_espeak_gets_a_final_newline_so_a_trailing_number_is_said(run, engines):
    # Read from stdin without a final newline, espeak-ng drops a trailing number:
    # "mark 3" came out as "mark". Measured, not guessed.
    from enodia.voice import _terminated

    assert _terminated("mark 3") == "mark 3\n"
    assert _terminated("mark 3\n") == "mark 3\n"
    ESpeak().say("mark 3")
    assert run.calls[-1][1]["input"] == "mark 3\n"


def test_a_name_that_no_pipe_takes_is_said_and_ends_no_thread_that_speaks(monkeypatch, tmp_path):
    # Half of a pair is text that no pipe writes, and a place had one, in a map made by
    # another program. The engine was handed it on its standard input, the pipe refused
    # it in the thread that speaks, and that was the end of the thread: the run went on
    # and nothing of it was said from there to the end. An engine that is a pipe, then,
    # and no recorder standing in for one.
    said = tmp_path / "said.txt"
    engine = tmp_path / "espeak-ng"
    engine.write_text(f'#!/bin/sh\ncat >> "{said}"\n')
    engine.chmod(0o755)
    monkeypatch.setattr(voice.shutil, "which", lambda name: str(engine))
    speaking = BackgroundVoice(VoiceController(ESpeak()))
    speaking.prints = False
    speaking.say("Middle to Sta\ud83drt")
    speaking.say("60 percent")
    speaking.close()
    # The mark of a character that could not be read, for which espeak-ng says nothing.
    assert said.read_text(encoding="utf-8") == "Middle to Sta\ufffdrt\n60 percent\n"


def test_an_engine_the_system_does_not_start_is_not_one_that_is_not_installed(monkeypatch):
    # No process or no open file left to give, for a moment as a rule: the next time it
    # may start, so the voice is not turned off for it.
    def refused(argv, **kwargs):
        raise BlockingIOError(errno.EAGAIN, "Resource temporarily unavailable")

    monkeypatch.setattr(voice, "_carried_out", refused)
    with pytest.raises(VoiceError, match="espeak-ng could not be run: Resource temp") as info:
        voice._run(["/usr/bin/espeak-ng"], "hi")
    assert not isinstance(info.value, VoiceUnavailable)


def test_a_voice_that_could_not_start_its_engine_once_says_the_next_thing(
    monkeypatch, tmp_path, capsys
):
    # It ended the thread that speaks, and nothing started another: the walk went on and
    # nothing of it was heard from there to the end. A file the kernel does not run, then,
    # and no recorder standing in for one.
    said, engine = tmp_path / "said.txt", tmp_path / "espeak-ng"
    engine.write_bytes(b"\x00\x01 no program")
    engine.chmod(0o755)
    monkeypatch.setattr(voice.shutil, "which", lambda name: str(engine))
    speaking = BackgroundVoice(VoiceController(ESpeak()))
    speaking.say("Scan failed on wlan0")
    with speaking._cv:
        assert speaking._cv.wait_for(lambda: not speaking._queue and not speaking._speaking, 5)
    engine.write_text(f'#!/bin/sh\ncat >> "{said}"\n')
    speaking.say("mark 3")
    speaking.close()
    assert said.read_text(encoding="utf-8") == "mark 3\n"
    out = capsys.readouterr().out
    assert f"could not say 'Scan failed on wlan0': {engine} could not be run: " in out
    assert speaking.available


def test_an_engine_that_never_ends_is_ended_and_what_waited_behind_it_is_not_said(
    monkeypatch, tmp_path, capsys
):
    # The sound system takes nothing, say, and the engine waits for it for good. So did the
    # walk's voice, with everything after it waiting behind and nothing printed of why.
    said, began, engine = tmp_path / "said.txt", tmp_path / "began", tmp_path / "espeak-ng"
    engine.write_text(f'#!/bin/sh\necho $$ > "{began}"\nexec sleep 60\n')
    engine.chmod(0o755)
    monkeypatch.setattr(voice.shutil, "which", lambda name: str(engine))
    monkeypatch.setattr(voice, "STUCK_AFTER_S", 0.5)
    monkeypatch.setattr(voice, "STUCK_PER_BYTE_S", 0.0)
    speaking = BackgroundVoice(VoiceController(ESpeak()))
    speaking.say("Scan failed on wlan0. And the rest of it.")
    speaking.say("12 hours, 30 minutes")  # as `--say-time-every` has it: an event, that waits
    with speaking._cv:
        assert speaking._cv.wait_for(lambda: not speaking._queue and not speaking._speaking, 10)
    assert speaking.dropped == 1
    with pytest.raises(ProcessLookupError):
        os.kill(int(began.read_text()), 0)  # and nothing of it is left running
    engine.write_text(f'#!/bin/sh\ncat >> "{said}"\n')
    speaking.say("12 hours, 31 minutes")
    speaking.close()
    assert said.read_text(encoding="utf-8") == "12 hours, 31 minutes\n"
    out = capsys.readouterr().out
    assert out.count("could not say") == 1  # the rest of it would be as late, and is not tried
    assert f"could not say 'Scan failed on wlan0.': {engine} had not finished after" in out
    assert speaking.available


def test_an_engine_has_the_time_that_the_slowest_name_takes(run, engines):
    # A network's name is 32 bytes of anything. Sixteen of a letter that the voice says by
    # what it is called were 34.7 seconds of audio, measured, and are not to be cut short.
    ESpeak().say("\u0454" * 16, lang="es-ES")
    assert run.calls[-1][1]["timeout"] == pytest.approx(43)
    ESpeak().say("mark 3")
    assert run.calls[-1][1]["timeout"] == pytest.approx(17)


class Raising:
    """An engine of somebody else's, that fails its own way at the first thing it is given."""

    def __init__(self):
        self.said = []

    def say(self, text, lang="en-US"):
        self.said.append(text)
        if len(self.said) == 1:
            raise KeyError("no such voice")


def test_whatever_an_engine_raises_the_next_thing_is_said(capsys):
    engine = Raising()
    VoiceController(engine).say("one. two.")  # in the thread of whoever says it: the scans'
    assert engine.said == ["one.", "two."]
    assert "could not say 'one.': KeyError: 'no such voice'" in capsys.readouterr().out
    engine = Raising()
    speaking = BackgroundVoice(VoiceController(engine))
    speaking.say("first")
    speaking.say("second")
    speaking.close()
    assert engine.said == ["first", "second"]


@pytest.mark.parametrize("told", [True, False])
def test_nothing_that_comes_of_saying_one_thing_ends_the_thread_that_speaks(
    told, monkeypatch, capsys
):
    class Broken(BlockingController):
        def say(self, text, lang="en-US", **kwargs):
            super().say(text)
            if text == "first":
                raise ValueError("of the controller's own")

    controller = Broken()
    speaking = BackgroundVoice(controller)
    speaking.prints = False
    queued(speaking, controller, "first")
    speaking.say("second")
    if not told:  # nor does having nowhere to say it
        shut = io.StringIO()
        shut.close()
        monkeypatch.setattr(sys, "stdout", shut)
    controller.gate.set()
    speaking.close()
    monkeypatch.undo()
    assert controller.said == ["first", "second"]
    reason = "could not say 'first': ValueError(\"of the controller's own\")"
    assert (reason in capsys.readouterr().out) is told


def test_a_machine_with_no_thread_to_give_costs_what_was_being_said_and_no_walk(
    monkeypatch, capsys
):
    # It went up through `say` into the scan loop, and that was the end of the walk.
    controller = BlockingController()
    controller.gate.set()
    speaking = BackgroundVoice(controller)

    def refused(thread):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as short:
        short.setattr(threading.Thread, "start", refused)
        speaking.say("lost")
    assert "could not say 'lost': can't start new thread" in capsys.readouterr().out
    assert speaking.idle  # so that a status is not held back for what nobody will say
    speaking.close()  # with no thread to wait for
    speaking.say("said", status=True)
    speaking.close()
    assert controller.said == ["said"]


def test_what_an_engine_is_given_is_text_whoever_asks(run, engines, tmp_path):
    from enodia.voice import _piped

    assert _piped("Sta\ud83drt") == "Sta\ufffdrt\n" and _piped("mark 3\n") == "mark 3\n"
    assert _piped("Ñandú 東京 \U0001f4e1") == "Ñandú 東京 \U0001f4e1\n"  # which is text
    ESpeak().say("wl\udcf1")
    ESpeak().generate_file(tmp_path / "x.wav", "wl\udcf1")
    assert [kwargs["input"] for _, kwargs in run.calls] == ["wl\ufffd\n", "wl\ufffd\n"]


def test_a_muted_voice_says_nothing_of_what_it_missed(capsys):
    controller = BlockingController()
    voice = BackgroundVoice(controller)
    queued(voice, controller, "first")
    voice.say("waiting")
    voice.mute(True)
    voice.say("missed")
    assert voice.pending == 0 and "missed" in capsys.readouterr().out
    voice.mute(False)
    voice.say("after")
    controller.gate.set()
    voice.close()
    assert controller.said == ["first", "after"]


# --- Cut short: what cannot wait for a name does not --------------------------------


@pytest.fixture
def slow_names(monkeypatch, tmp_path):
    """An engine that takes a minute over a name of a network and no time over the rest: a
    program, since ending one is what is tried. Gives what it was handed, a line each."""
    began, engine = tmp_path / "began", tmp_path / "espeak-ng"
    engine.write_text(
        f'#!/bin/sh\nread -r text\necho "$text" >> "{began}"\n'
        'case "$text" in net*) exec sleep 60;; esac\n'
    )
    engine.chmod(0o755)
    monkeypatch.setattr(voice.shutil, "which", lambda name: str(engine))

    def heard(least=0):
        until = time.monotonic() + 10
        while True:
            lines = began.read_text().splitlines() if began.exists() else []
            if len(lines) >= least:
                return lines
            assert time.monotonic() < until, lines
            time.sleep(0.005)

    return heard


def quiet(speaking):
    """Wait until there is nothing being said nor waiting."""
    with speaking._cv:
        assert speaking._cv.wait_for(lambda: not speaking._queue and not speaking._speaking, 10)


def test_a_mark_cuts_a_name_short_and_goes_before_the_names_that_wait(slow_names, capsys):
    speaking = BackgroundVoice(VoiceController(ESpeak()))
    speaking.say("net one. And the rest of it.", optional=True)
    slow_names(1)
    speaking.say("Bar", optional=True)
    speaking.say("New network found")
    began = time.monotonic()
    speaking.say("Mark 7", urgent=True)
    speaking.say("Scan failed on wlan0", urgent=True)
    quiet(speaking)
    assert time.monotonic() - began < 5  # and not the minute that the name takes
    assert slow_names() == [
        "net one.",
        "Mark 7",
        "Scan failed on wlan0",
        "Bar",
        "New network found",
    ]
    assert speaking.dropped == 1 and "could not say" not in capsys.readouterr().out
    speaking.close()


def test_what_is_urgent_waits_for_what_is_no_name():
    # A mark heard half way is a number that nobody can write down.
    controller = BlockingController()
    speaking = BackgroundVoice(controller)
    queued(speaking, controller, "Mark 7", urgent=True)
    speaking.say("Now connected to")
    speaking.say("Mark 8", urgent=True)
    assert not speaking._cut.made and speaking.dropped == 0
    controller.gate.set()
    speaking.close()
    assert controller.said == ["Mark 7", "Now connected to", "Mark 8"]


def test_muting_cuts_short_what_is_being_said_whatever_it_is(slow_names, capsys):
    speaking = BackgroundVoice(VoiceController(ESpeak()))
    speaking.say("net of a place, which is no name to drop")
    slow_names(1)
    speaking.mute(True)
    quiet(speaking)
    speaking.mute(False)
    speaking.say("mark 3")  # and the cut was of that one, not of the next
    quiet(speaking)
    assert slow_names() == ["net of a place, which is no name to drop", "mark 3"]
    assert "could not say" not in capsys.readouterr().out and speaking.available
    speaking.mute(True)  # with nothing being said there is nothing to cut
    speaking.close()


def test_a_cut_made_before_the_engine_starts_ends_it_as_it_starts(slow_names):
    cut = Cut()
    cut.make()
    began = time.monotonic()
    with pytest.raises(VoiceCut):
        ESpeak().say("net one", cut=cut)
    assert time.monotonic() - began < 5
    cut.make()  # of one that has ended, nothing comes
    controller = VoiceController(ESpeak())
    controller.say("mark 3", cut=cut)
    assert "mark 3" not in slow_names()


def test_an_engine_that_cannot_be_cut_ends_its_sentence_and_not_the_rest():
    class Another:
        def __init__(self):
            self.said, self.speaking, self.gate = [], threading.Event(), threading.Event()

        def say(self, text, lang="en-US"):  # with no `cut` to be given
            self.said.append(text)
            self.speaking.set()
            self.gate.wait(timeout=5)

    engine = Another()
    speaking = BackgroundVoice(VoiceController(engine))
    speaking.say("net one. And the rest of it.", optional=True)
    assert engine.speaking.wait(timeout=5)
    speaking.say("Mark 7", urgent=True)
    engine.gate.set()
    speaking.close()
    assert engine.said == ["net one.", "Mark 7"]


def test_an_engine_that_fails_says_with_what_status(monkeypatch, tmp_path):
    engine = tmp_path / "espeak-ng"
    engine.write_text("#!/bin/sh\nexit 3\n")
    engine.chmod(0o755)
    monkeypatch.setattr(voice.shutil, "which", lambda name: str(engine))
    with pytest.raises(VoiceError, match="exited with status 3"):
        ESpeak().say("hi")
