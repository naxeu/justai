"""A wake phrase only counts if the VAD heard speech right before it (noise the model mistakes)."""

from __future__ import annotations

import numpy as np
from justai_sdk.ports.wakeword import WakeDetection

from justai.audio.dsp import SR
from justai.audio.echo import PlaybackTracker, ReferenceBuffer
from justai.audio.processor import EndpointAudioProcessor, WakeCandidate
from justai.endpoints.service import AudioConfig, WakewordConfig

T0 = 100.0
STEP = 320  # 20 ms


class AlwaysFires:
    """A model that is sure it heard the wake phrase in every 80 ms block."""

    frame_samples = 1280

    def process(self, pcm16k: np.ndarray) -> list[WakeDetection]:
        return [WakeDetection(model="hey_justi", score=0.95)]

    def reset(self) -> None:
        pass


class ScriptedVad:
    """Stands in for Silero: speech probability by time, so the test needs no models."""

    def __init__(self) -> None:
        self.t = 0.0
        self.speech_between: tuple[float, float] | None = None

    def process(self, pcm: np.ndarray) -> float:
        self.t += pcm.size / SR
        lo, hi = self.speech_between or (1.0, -1.0)
        return 0.9 if lo <= self.t < hi else 0.02


def make(wakeword: WakewordConfig | None = None) -> tuple[EndpointAudioProcessor, ScriptedVad]:
    proc = EndpointAudioProcessor(
        "ep", AudioConfig(noise_suppression=False), wakeword or WakewordConfig(models=["hey_justi"]),
        AlwaysFires(), reference=ReferenceBuffer(keep_s=5), tracker=PlaybackTracker(),
        output_latency_s=0.5, full_duplex_capable=False)
    vad = ScriptedVad()
    proc._vad = vad  # type: ignore[assignment]
    return proc, vad


async def run(proc: EndpointAudioProcessor, seconds: float) -> list[WakeCandidate]:
    wakes: list[WakeCandidate] = []
    quiet = (np.random.default_rng(0).normal(0, 3, STEP)).astype(np.int16)
    for i in range(int(seconds * SR / STEP)):
        out = await proc.feed(T0 + i * STEP / SR, quiet)
        wakes += out.wakes
    proc.close()
    return wakes


async def test_model_firing_on_noise_without_speech_is_dropped() -> None:
    proc, _ = make()
    wakes = await run(proc, 6.0)
    assert wakes == []
    # counted once per refractory period, not once per 80 ms block
    assert 1 <= proc.stats.no_speech_wakes <= 6.0 / 1.5 + 1
    assert proc._vad_trace() == [0.02] * 6, "log trace: highest VAD per 250 ms of the last 1.5 s"


async def test_wake_with_speech_just_before_is_accepted() -> None:
    proc, vad = make()
    vad.speech_between = (2.0, 3.0)
    wakes = await run(proc, 3.2)
    assert wakes, "a wake phrase with speech must pass"
    assert wakes[0].t - T0 >= 1.9, "nothing may fire before the speech started"


async def test_rejected_noise_does_not_use_up_the_refractory_period() -> None:
    proc, vad = make()
    vad.speech_between = (3.0, 3.5)  # model fires from the start, speech only arrives at 3.0 s
    wakes = await run(proc, 3.6)
    assert wakes and 2.9 <= wakes[0].t - T0 < 3.2


async def test_speech_older_than_the_window_does_not_count() -> None:
    proc, vad = make()
    vad.speech_between = (0.5, 1.0)  # 1.5 s window: gone from 2.5 s on
    wakes = await run(proc, 6.0)
    assert all(w.t - T0 < 2.6 for w in wakes)


async def test_check_can_be_switched_off() -> None:
    proc, _ = make(WakewordConfig(models=["hey_justi"], min_speech_vad=0.0))
    wakes = await run(proc, 3.0)
    assert wakes
    assert proc.stats.no_speech_wakes == 0
