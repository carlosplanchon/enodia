"""Text-to-speech for Enodia.

Derived from ligeia 0.1 (2019, same author) and rewritten to call the speech
engine with argument lists instead of shell strings: the text Enodia speaks
includes the SSIDs of nearby networks, which anyone around can choose.

One engine is supported: `ESpeak` (espeak-ng, or the classic espeak binary),
which speaks through its own audio output. SVOX Pico used to be the other one,
and was dropped because nobody maintains it: its last change upstream is from 2018.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any, Protocol

from enodia.netlog import shown, writable

_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


class Speaker(Protocol):
    """What the monitor needs from a voice: `say`, and nothing else.

    Both `VoiceController` (speaks now) and `BackgroundVoice` (queues) are one.
    """

    def say(
        self,
        text: str,
        *,
        lang: str = ...,
        silent: bool = ...,
        optional: bool = ...,
        status: bool = ...,
    ) -> None: ...


class VoiceError(RuntimeError):
    """The speech engine failed."""


class VoiceUnavailable(VoiceError):
    """The speech engine is not installed."""


def split_into_sentences(text: str) -> list[str]:
    """Split text where '.', '!' or '?' is followed by whitespace."""
    return [sentence for sentence in _SENTENCE_END.split(text.strip()) if sentence]


def say_print(text: str, silent: bool, silent_text: str = "Say") -> None:
    """Print the text about to be said and whether it is only printed.

    Through `shown`, since what is said is often a network's name, and a name
    is whatever the stranger who chose it put in it: this line is printed for
    every one of them, on the terminal the walk was started from.
    """
    print(f"{silent_text} (Silent: {silent}) > {shown(text)}")


def _which(*names: str) -> str | None:
    """Path of the first installed binary among `names`, or None."""
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def _run(argv: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess:
    """Run `argv` (never through a shell) and translate failures into VoiceError.

    One that could not be started is a failure as well: a machine that has no process or
    no open file left to give for a moment, or a binary that is not for it. It is not an
    engine that is not installed, which is given up on, since the next time it may start.
    """
    try:
        return subprocess.run(list(argv), check=True, **kwargs)
    except FileNotFoundError as exc:
        raise VoiceUnavailable(f"{argv[0]} is not installed") from exc
    except subprocess.CalledProcessError as exc:
        message = f"{argv[0]} exited with status {exc.returncode}"
        stderr = (
            exc.stderr.decode(errors="replace")
            if isinstance(exc.stderr, bytes)
            else (exc.stderr or "")
        )
        if stderr.strip():
            message = f"{message}: {stderr.strip()}"
        raise VoiceError(message) from exc
    except OSError as exc:
        raise VoiceError(f"{argv[0]} could not be run: {exc.strerror or exc}") from exc


def _terminated(text: str) -> str:
    """The text with a final newline, which espeak-ng needs to say a trailing number.

    Read from stdin, espeak-ng holds a number back until it knows the digits
    are over, and at end of file without a newline it drops them: "mark 3"
    comes out as "mark", "signal quality is 100" as "signal quality is". Words
    survive, digits do not. A newline closes the number.
    """
    return text if text.endswith("\n") else text + "\n"


def _piped(text: str) -> str:
    """The text as an engine is given it on its standard input, which takes all of it.

    Half of a pair is text that no pipe writes, and a name held one: a place,
    read out of a map that another program made. The pipe refused it where the
    name was to be said, in the thread that speaks, and that was the end of the
    thread: the run went on, and nothing of it was said from there to the end.
    A map is read without one now, and whoever else hands a name over, each is
    the mark of a character that could not be read, as it is in a log
    (`writable`), which espeak-ng says nothing for. The name is said in the two
    parts it is left in.
    """
    return _terminated(writable(text))


class ESpeak:
    """eSpeak NG, falling back to the classic `espeak` binary.

    Text goes in through stdin, so nothing in it can be read as an option, and
    always with a final newline, without which a trailing number is lost.
    """

    binaries = ("espeak-ng", "espeak")

    def __init__(
        self,
        pitch: int = 30,
        amplitude: int = 200,
        extra_args: Sequence[str] = (),
    ) -> None:
        self.pitch = pitch
        self.amplitude = amplitude
        self.extra_args = list(extra_args)

    @staticmethod
    def voice_for(lang: str) -> str:
        """eSpeak names voices by language code: 'es-ES' -> 'es'."""
        return lang.split("-")[0].lower()

    def _argv(self, lang: str) -> list[str]:
        binary = _which(*self.binaries)
        if binary is None:
            raise VoiceUnavailable("espeak-ng is not installed")
        return [
            binary,
            "-v",
            self.voice_for(lang),
            "-p",
            str(self.pitch),
            "-a",
            str(self.amplitude),
            *self.extra_args,
        ]

    def say(self, text: str, lang: str = "en-US") -> None:
        """Speak `text` through the engine's audio output."""
        _run([*self._argv(lang), "--stdin"], input=_piped(text), text=True, encoding="utf-8")

    def try_silently(self, lang: str = "en-US") -> None:
        """Have the engine work a word out in `lang` without a sound, or raise as `say` would."""
        argv = [*self._argv(lang), "-q", "--stdin"]
        _run(argv, input=_piped("Preflight"), text=True, encoding="utf-8")

    def generate_file(
        self,
        destiny_path: str | Path,
        text: str,
        lang: str = "en-US",
    ) -> subprocess.CompletedProcess:
        """Write `text` as a WAV file at `destiny_path`."""
        argv = [*self._argv(lang), "-w", str(destiny_path), "--stdin"]
        return _run(argv, input=_piped(text), text=True, encoding="utf-8")


def default_voice() -> ESpeak | None:
    """eSpeak NG, or the classic espeak, when installed; else None (print only)."""
    if _which(*ESpeak.binaries):
        return ESpeak()
    return None


class VoiceController:
    """Speaks through a loaded voice, or only prints when there is none or `silent` is set."""

    def __init__(self, voice: Any = None, prefix: str = "Enodia > ") -> None:
        self.selected_voice: Any = None
        self.prefix = prefix
        self.disabled_reason: str | None = None
        if voice is not None:
            self.load_voice(voice)

    def load_voice(self, voice_object: Any) -> None:
        """Load a voice: an engine class (instantiated here) or an instance."""
        self.selected_voice = voice_object() if isinstance(voice_object, type) else voice_object
        self.disabled_reason = None

    @property
    def available(self) -> bool:
        """True if a voice is loaded and has not failed for lack of an engine."""
        return self.selected_voice is not None and self.disabled_reason is None

    def say(
        self,
        text: str,
        lang: str = "en-US",
        silent: bool = False,
        say_silent: bool = False,
        print_statement: bool = False,
        split_sentences: bool = True,
        silent_text: str = "Say",
        optional: bool = False,
        status: bool = False,
    ) -> None:
        """Say `text` with the loaded voice.

        What cannot be said is printed with the reason, whatever the engine raised, and
        the next thing is tried: nothing an engine does is where a walk ends.

        :param silent: only print, do not speak.
        :param say_silent: do not print the "Say (...) > text" line.
        :param print_statement: print each sentence as it is spoken.
        :param split_sentences: speak sentence by sentence.
        :param optional: this utterance may be dropped when speech falls behind.
        :param status: this utterance reports a state, not an event, and is only
            worth saying while it is current.
            Both are ignored here, where speaking is synchronous and nothing is
            queued; `BackgroundVoice` is what honours them.
        """
        if not say_silent:
            say_print(text, silent, silent_text)
        if silent or not text or not self.available:
            return
        statements = split_into_sentences(text) if split_sentences else [text]
        for statement in statements:
            if print_statement:
                print(f"{self.prefix}{shown(statement)}")
            try:
                self.selected_voice.say(text=statement, lang=lang)
            except VoiceUnavailable as exc:
                self.disabled_reason = str(exc)
                print(f"{self.prefix}voice disabled: {exc}")
                return
            except VoiceError as exc:
                print(f"{self.prefix}could not say {statement!r}: {exc}")
            # An engine is whatever was loaded, and need not raise what the one here does.
            except Exception as exc:  # noqa: BLE001
                print(f"{self.prefix}could not say {statement!r}: {type(exc).__name__}: {exc}")

    def generate_file(
        self,
        destiny_path: str | Path,
        text: str,
        lang: str = "en-US",
    ) -> subprocess.CompletedProcess:
        """Write `text` as a WAV file with the loaded voice."""
        if self.selected_voice is None:
            raise VoiceUnavailable("no voice loaded")
        return self.selected_voice.generate_file(destiny_path, text, lang)


class BackgroundVoice:
    """Speaks from its own thread, so the scan loop never waits for audio.

    The scan loop is what gives Enodia its resolution along the route, and
    speech is slow: espeak-ng takes nearly four seconds just to say the time.
    Spoken synchronously, a cycle that announces every new network stretches
    from the five seconds asked for to forty or more, and it does so exactly
    where the networks are densest, which is where the route matters most.
    Here `say` only queues, and the scanning goes on.

    The queue is bounded, so falling behind costs speech and never time. An
    utterance marked `optional` -- a network name -- is dropped when the queue
    is full; one that is not makes room by dropping the oldest optional, or
    failing that the oldest utterance of all. The newest is always kept,
    because a stale announcement of the time is worth less than a fresh one.

    An utterance marked `status` -- "Scanning", the signal, the time -- is only
    queued while the voice is idle. A status that arrives while speech is
    behind would be heard late, and the time is the one thing that must not
    be: the notebook is written from it. The next cycle brings a current one.
    Events are never gated this way.

    What is said is printed too, unless `prints` is False: a run that draws on
    the whole terminal shows it there.
    """

    def __init__(self, controller: VoiceController, maxsize: int = 8) -> None:
        self.controller = controller
        self.maxsize = maxsize
        self.prints = True
        self.muted = False
        self.dropped = 0
        self.skipped = 0
        self._speaking = False
        self._queue: deque[tuple[str, str, bool]] = deque()
        self._cv = threading.Condition()
        self._closed = False
        self._thread: threading.Thread | None = None

    @property
    def available(self) -> bool:
        return self.controller.available

    @property
    def pending(self) -> int:
        """Utterances waiting to be spoken."""
        with self._cv:
            return len(self._queue)

    @property
    def idle(self) -> bool:
        """Nothing queued and nothing being said: a status said now is heard now."""
        with self._cv:
            return not self._queue and not self._speaking

    def say(
        self,
        text: str,
        lang: str = "en-US",
        silent: bool = False,
        optional: bool = False,
        status: bool = False,
        silent_text: str = "Say",
        **kwargs: Any,
    ) -> None:
        """Queue `text` to be spoken. Prints immediately, returns at once."""
        if self.prints:
            say_print(text, silent, silent_text)
        if silent or not text or not self.controller.available:
            return
        with self._cv:
            if self._closed or self.muted:
                return
            if status and (self._queue or self._speaking):
                self.skipped += 1
                return
            if len(self._queue) >= self.maxsize:
                if optional:
                    self.dropped += 1
                    return
                self._make_room()
            self._queue.append((text, lang, optional))
            self._start()
            self._cv.notify()

    def mute(self, muted: bool) -> None:
        """Say nothing from now on, what was waiting to be said included, or speak again.

        What is being said is said to its end. Nothing that was not said meanwhile is said
        afterwards, since by then it is of somewhere else.
        """
        with self._cv:
            self.muted = muted
            if muted:
                self._queue.clear()

    def _start(self) -> None:
        """Start the speaking thread on first use. Called holding the lock.

        A machine with no thread left to give refuses one with a RuntimeError, and that
        went up through `say` into the scan loop and ended the walk. What was to be said
        is lost, and the next thing said asks for a thread again.
        """
        if self._thread is not None:
            return
        thread = threading.Thread(target=self._speak_queued, name="enodia-voice", daemon=True)
        try:
            thread.start()
        except RuntimeError as exc:
            for text, _, _ in self._queue:
                print(f"{self.controller.prefix}could not say {text!r}: {exc}")
            self._queue.clear()
        else:
            self._thread = thread

    def _make_room(self) -> None:
        """Drop the oldest optional utterance, or the oldest of all. Called holding the lock."""
        for index, (_, _, optional) in enumerate(self._queue):
            if optional:
                del self._queue[index]
                break
        else:
            self._queue.popleft()
        self.dropped += 1

    def _speak_queued(self) -> None:
        """Say what is queued, one thing after another, until the voice is closed.

        Whatever comes of saying one, the next is said. This thread ended at the first
        thing raised that was no `VoiceError`, an engine that the system would not start
        for a moment, and nothing started another: the walk went on, its log filling as
        it should, and nothing of it was heard from there to the end.
        """
        while True:
            with self._cv:
                while not self._queue and not self._closed:
                    self._cv.wait()
                if self._closed and not self._queue:
                    return
                text, lang, _ = self._queue.popleft()
                self._speaking = True
                self._cv.notify_all()
            try:
                self.controller.say(text, lang=lang, say_silent=True)
            # The controller answers for its engine, so this is of the controller, or of
            # printing what it had to say. Where that is what fails, this cannot say so.
            except Exception as exc:  # noqa: BLE001
                with suppress(Exception):
                    print(f"{self.controller.prefix}could not say {text!r}: {exc!r}")
            finally:
                with self._cv:
                    self._speaking = False
                    self._cv.notify_all()

    def close(self, timeout: float = 5.0) -> None:
        """Let what is queued be spoken, then stop the thread."""
        if self._thread is None:
            return
        deadline = time.monotonic() + timeout
        with self._cv:
            while self._queue and time.monotonic() < deadline:
                self._cv.wait(timeout=max(0.0, deadline - time.monotonic()))
            self._closed = True
            self._queue.clear()
            self._cv.notify_all()
        self._thread.join(timeout=max(0.0, deadline - time.monotonic()))

    def generate_file(self, destiny_path: str | Path, text: str, lang: str = "en-US"):
        """Write `text` as a WAV file. Synchronous: nothing is queued."""
        return self.controller.generate_file(destiny_path, text, lang)
