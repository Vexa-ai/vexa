"""MAX_CONCURRENT_TRANSCRIPTIONS device-aware default + TRANSCRIPTION_TIMEOUT_S.

Regression coverage for a deadlock on CPU: a GPU-sized default (20) was
admitted on a CPU-only worker, none of the 20 concurrent jobs finished in bounded time, the
semaphore that gates admission was never released, and the worker answered 200 on /health while
503-ing every /v1/audio/transcriptions request for hours until it was restarted by hand.

Three independent fixes, three independent test groups:
- the concurrency default is device-aware (20 only for an explicit "cuda", the conservative
  cap for everything else - including "auto", which can resolve to CPU at runtime), normalized
  (stripped/lowercased) before comparison, and an operator-set MAX_ACTIVE_REQUESTS/
  MAX_CONCURRENT_TRANSCRIPTIONS still wins over the default either way.
- a bounded per-request timeout on the blocking model.transcribe() call guarantees the semaphore
  permit is always reclaimed, even if that call itself never returns - the concurrency default
  alone does not guarantee this (see the comment on LoadSettings.time_limit_s).
- the executor is sized with headroom over the semaphore, because reclaiming the permit alone
  does not free up a thread to run the next request in (the reclaimed permit is otherwise
  useless - see the comment on the worker threads).
"""
from __future__ import annotations

import io
import threading
import time

import numpy as np
import soundfile as sf

from conftest import make_service, settings_of
from vexa_transcription.model import too_slow_for_cpu
from vexa_transcription.settings import default_max_active

# --- default selection: pure function, no env/import gymnastics needed -----------------------

def test_default_max_concurrent_is_small_on_cpu():
    assert default_max_active("cpu") == 2


def test_default_max_concurrent_is_twenty_on_cuda():
    assert default_max_active("cuda") == 20


def test_default_max_concurrent_treats_unknown_device_as_cpu_like():
    # Inverted on purpose: only the exact literal "cuda" gets the GPU-benchmarked default.
    # "auto" (faster-whisper's runtime-resolved device, which can land on CPU) and anything else
    # unrecognized must NOT silently inherit the GPU default just for not being "cpu".
    assert default_max_active("mps") == 2
    assert default_max_active("auto") == 2


def test_default_max_concurrent_requires_exact_lowercase_cuda():
    # The function itself does no normalization - normalization happens once at the reading
    # of DEVICE (see test_device_env_is_normalized below). A caller that passes an unnormalized
    # string does not get the GPU default.
    assert default_max_active("CUDA") == 2
    assert default_max_active(" cuda ") == 2


# --- the same default, wired end to end through the reading of the settings ----------------------

def test_module_default_is_two_on_cpu():
    s = settings_of(DEVICE="cpu")
    assert s.load.max_active == 2


def test_module_default_is_twenty_on_cuda():
    s = settings_of(DEVICE="cuda")
    assert s.load.max_active == 20


def test_explicit_env_overrides_default_on_cpu():
    s = settings_of(DEVICE="cpu", MAX_ACTIVE_REQUESTS="7")
    assert s.load.max_active == 7


def test_explicit_env_overrides_default_on_cuda():
    s = settings_of(DEVICE="cuda", MAX_ACTIVE_REQUESTS="3")
    assert s.load.max_active == 3


def test_legacy_env_name_still_honored():
    # MAX_CONCURRENT_TRANSCRIPTIONS is the back-compat name; MAX_ACTIVE_REQUESTS takes priority
    # when both are set (unchanged precedence, just re-asserted here since the default it falls
    # back to is no longer a bare literal).
    s = settings_of(DEVICE="cpu", MAX_CONCURRENT_TRANSCRIPTIONS="9")
    assert s.load.max_active == 9
    s = settings_of(DEVICE="cpu", MAX_ACTIVE_REQUESTS="5", MAX_CONCURRENT_TRANSCRIPTIONS="9")
    assert s.load.max_active == 5


def test_module_default_is_two_on_auto():
    # "auto" is not the literal "cuda" - faster-whisper resolves it to whatever CTranslate2 finds
    # at runtime, which can be CPU, so it must get the conservative default, not the GPU one.
    s = settings_of(DEVICE="auto")
    assert s.load.max_active == 2


def test_device_env_is_normalized():
    # Stray casing/whitespace in the operator-set DEVICE must not defeat the "cuda"-only GPU
    # default, and must not defeat the "cpu"-only CPU_THREADS branch either.
    s = settings_of(DEVICE="CUDA")
    assert s.model.device == "cuda"
    assert s.load.max_active == 20
    s = settings_of(DEVICE=" cpu ")
    assert s.model.device == "cpu"
    assert s.load.max_active == 2


def test_unset_device_still_defaults_to_cuda():
    # Existing GPU deployments that never set DEVICE must keep getting the GPU default.
    s = settings_of()
    assert s.model.device == "cuda"
    assert s.load.max_active == 20


# --- TRANSCRIPTION_TIMEOUT_S: default + override -----------------------------------------------

def test_timeout_default_is_120s():
    # A hang backstop, not a latency governor - it must sit well above legitimate worst-case
    # work, not under the bot's 30s per-attempt AbortController. Measured on a reference CPU
    # deployment, a full-size (~30s) chunk takes ~28.5-29.0s wall clock on its own; 120s leaves
    # ~4x margin over that. See the comment on LoadSettings.time_limit_s.
    s = settings_of(DEVICE="cpu")
    assert s.load.time_limit_s == 120.0


def test_timeout_env_override():
    s = settings_of(DEVICE="cpu", TRANSCRIPTION_TIMEOUT_S="5")
    assert s.load.time_limit_s == 5.0


# --- the mechanism itself: a call that never returns must not wedge the worker -----------------

class _HangingModel:
    """Stands in for WhisperModel: transcribe() blocks well past the test's timeout budget."""

    def transcribe(self, *_args, **_kwargs):
        time.sleep(0.5)
        return iter(()), type("Info", (), {"language": "en", "language_probability": 1.0})()


def _silent_wav_bytes() -> bytes:
    buf = io.BytesIO()
    sf.write(buf, np.zeros(1600, dtype=np.float32), 16000, format="WAV")
    return buf.getvalue()


def test_hanging_transcription_call_times_out_and_frees_the_slot():
    service = make_service(_HangingModel(), time_limit_s=0.05)

    r = service.client.post(
        "/v1/audio/transcriptions",
        files={"file": ("a.wav", _silent_wav_bytes(), "audio/wav")},
        data={"model": "large-v3-turbo"},
    )

    assert r.status_code == 504
    # The permit must be reclaimed even though the underlying call is still asleep in its
    # worker thread - this is exactly the invariant that deadlock violated.
    assert service.slots._free._value == service.settings.load.max_active
    assert service.slots.waiting == 0
    assert service.slots.active == {"realtime": 0, "deferred": 0}


# --- the invariant that makes the timeout MEAN something: reclaiming the semaphore permit -----
# must actually buy a runnable thread, not just an accounting fiction. The test above only
# checks the semaphore/waiting-request counters, which a same-sized executor would also satisfy
# while still leaving every request queued behind zombie threads (the reviewer's repro) - these
# tests inspect the worker threads itself so that regression cannot slip back in unnoticed.

def test_executor_has_headroom_over_the_semaphore():
    service = make_service()
    # Without at least +1 headroom, reclaiming a semaphore permit is worthless: the zombie
    # thread from a timed-out call still occupies its ThreadPoolExecutor slot (see the
    # the worker threads comment), so a newly-admitted request just queues behind it.
    assert service.transcriber._threads._max_workers > service.settings.load.max_active


def test_a_fresh_job_can_start_while_the_pool_is_full_of_hung_jobs():
    """Direct reproduction of the reviewer's repro against the service's real threads: fill
    every semaphore-sized slot with a job that never returns on its own (standing in for a
    timed-out-but-still-running transcription), then confirm a freshly submitted job still gets
    a thread and runs - instead of queueing behind the hung ones, which is what a 1:1
    executor-to-semaphore ratio produces."""
    service = make_service()
    threads = service.transcriber._threads
    release = threading.Event()

    def _hang():
        release.wait(timeout=5)

    hung = [threads.submit(_hang) for _ in range(service.settings.load.max_active)]
    try:
        started = threading.Event()
        threads.submit(started.set)
        assert started.wait(timeout=1.0), "fresh job queued behind the hung ones instead of starting"
    finally:
        release.set()
        for f in hung:
            f.result(timeout=5)


class _EndlessModel:
    """Stands in for WhisperModel while `hang` is set: its segments never end, as a model that decodes a
    long file segment by segment. Each segment takes a few milliseconds of its thread."""

    def __init__(self):
        self.hang = threading.Event()
        self.stop = threading.Event()
        self.running = 0
        self._lock = threading.Lock()

    def transcribe(self, *_args, **_kwargs):
        info = type("Info", (), {"language": "en", "language_probability": 1.0})()
        if not self.hang.is_set():
            return iter([_segment("ok")]), info
        return self._endless(), info

    def _endless(self):
        with self._lock:
            self.running += 1
        try:
            while not self.stop.is_set():
                time.sleep(0.01)
                yield _segment("again")
        finally:
            with self._lock:
                self.running -= 1


def _segment(text):
    return type("Segment", (), {"start": 0.0, "end": 0.5, "text": text, "avg_logprob": -0.1,
                                "compression_ratio": 1.0, "no_speech_prob": 0.0, "words": None})()


def test_calls_past_their_time_limit_give_their_threads_back():
    """Three calls whose model never finishes would hold every thread of a worker with two slots, and
    every later request would wait behind them until it timed out too."""
    model = _EndlessModel()
    service = make_service(model, max_active=2, time_limit_s=0.3)
    ask = {"files": {"file": ("a.wav", _silent_wav_bytes(), "audio/wav")}, "data": {"model": "m"}}
    model.hang.set()
    try:
        for _ in range(3):
            assert service.client.post("/v1/audio/transcriptions", **ask).status_code == 504
        model.hang.clear()
        for _ in range(100):
            if model.running == 0:
                break
            time.sleep(0.02)
        assert model.running == 0, "a call past its time limit still holds its thread"
        answer = service.client.post("/v1/audio/transcriptions", **ask)
        assert answer.status_code == 200
        assert answer.json()["text"] == "ok"
    finally:
        model.stop.set()


# --- the CPU-model startup warning: which MODEL_SIZE family it should fire for -----------------
# meetings/transcription/deploy/docker-compose.cpu.yml already documents the CPU-safe/unsafe split (its
# own default `small` keeps pace; `medium` sheds load with 503 and gets NO transcript) - the
# heuristic here must match that split, not invent its own, and must not flag `distil-large-v3`
# (a model distilled specifically to be faster) just because it contains the substring "large".

def test_cpu_unsafe_model_size_flags_medium_and_large_family():
    assert too_slow_for_cpu("medium") is True
    assert too_slow_for_cpu("medium.en") is True
    assert too_slow_for_cpu("large-v3-turbo") is True  # this service's own default
    assert too_slow_for_cpu("large-v2") is True


def test_cpu_unsafe_model_size_does_not_flag_the_compose_files_cpu_safe_default():
    assert too_slow_for_cpu("small") is False
    assert too_slow_for_cpu("base") is False
    assert too_slow_for_cpu("tiny") is False


def test_cpu_unsafe_model_size_does_not_slander_distil_models():
    # distil-large-v3 is distilled specifically to be faster than large-v3 - the measured
    # ~0.95x-realtime figure was never measured against it, so it must not be flagged just
    # because "large" appears as a substring of its name.
    assert too_slow_for_cpu("distil-large-v3") is False
    assert too_slow_for_cpu("distil-medium.en") is False


def test_cpu_unsafe_model_size_is_normalized():
    assert too_slow_for_cpu("LARGE-V3") is True
    assert too_slow_for_cpu(" medium ") is True
