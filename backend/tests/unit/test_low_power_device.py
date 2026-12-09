"""Battery cameras sleep when idle, and every connection to them wakes them (~30 s of battery).

The core therefore must not hold a permanent stream for such a device (video analysis, microphone),
must not measure its media at start, and wakes it only when something needs it."""

from __future__ import annotations

import asyncio
import contextlib
from types import SimpleNamespace
from typing import Any

import pytest
from justai_sdk.ports.devices import Capability, DeviceHealth, Go2rtcMedia, ProbeResult

from justai.audio.engine import AudioEngine
from justai.common.errors import Unavailable
from justai.devices.manager import DeviceManager, DeviceRuntime
from justai.vision.engine import VisionEngine

CAPS = [Capability.VIDEO_INPUT, Capability.CAMERA_SNAPSHOT, Capability.AUDIO_INPUT]


def _runtime(low_power: bool, handle: Any = None, stream: str | None = "cam") -> DeviceRuntime:
    rt = DeviceRuntime("dev", "Garden", "tapo", None, {})
    rt.status = "online"
    rt.handle = handle
    rt.stream = stream
    rt.probe = ProbeResult(ok=True, capabilities=[str(c) for c in CAPS], low_power=low_power)
    return rt


class _Go2rtc:
    def __init__(self) -> None:
        self.calls: list[str] = []
        self.measured = False

    async def snapshot(self, name: str, width: int | None = None) -> bytes:
        self.calls.append("go2rtc.snapshot")
        return b"jpeg"

    async def set_stream(self, name: str, sources: list[str]) -> None:
        return None

    async def delete_stream(self, name: str) -> None:
        return None

    async def probe_medias(self, name: str, timeout_s: float = 15.0) -> list[str]:
        self.measured = True
        return []

    def rtsp(self, name: str, *, audio_only: bool = False, video_only: bool = False) -> str:
        return f"rtsp://core/{name}"


def _manager(go2rtc: Any = None, devices: Any = None, driver: Any = None) -> DeviceManager:
    providers = SimpleNamespace(get=lambda _kind, _id: driver)
    bus = SimpleNamespace(publish=_noop)
    return DeviceManager(devices, providers, go2rtc, bus, None)  # type: ignore[arg-type]


async def _noop(*_a: Any, **_k: Any) -> None:
    return None


# ----------------------------------------------------------------------------- the flag
def test_runtime_is_low_power_only_when_the_probe_says_so() -> None:
    assert _runtime(True).low_power
    assert not _runtime(False).low_power
    assert not DeviceRuntime("d", "n", "x", None, {}).low_power  # not probed yet


# ----------------------------------------------------------------------------- waking
async def test_snapshot_of_a_sleeping_camera_wakes_it_first() -> None:
    go2rtc = _Go2rtc()
    handle = SimpleNamespace(capabilities=set(CAPS))

    async def wake(timeout_s: float) -> bool:
        go2rtc.calls.append(f"wake({timeout_s:g})")
        return True

    async def snapshot() -> None:
        return None

    handle.wake, handle.snapshot = wake, snapshot
    manager = _manager(go2rtc)
    manager._runtimes["dev"] = _runtime(True, handle)
    assert await manager.snapshot("dev") == b"jpeg"
    assert go2rtc.calls == [f"wake({DeviceManager.WAKE_TIMEOUT_S:g})", "go2rtc.snapshot"]


async def test_snapshot_fails_fast_when_the_camera_does_not_wake() -> None:
    go2rtc = _Go2rtc()

    async def wake(timeout_s: float) -> bool:
        return False

    manager = _manager(go2rtc)
    manager._runtimes["dev"] = _runtime(True, SimpleNamespace(capabilities=set(CAPS), wake=wake))
    with pytest.raises(Unavailable, match="did not wake up"):
        await manager.snapshot("dev")
    assert go2rtc.calls == []  # no stream was requested from a camera that is not there


async def test_a_camera_that_is_not_low_power_is_never_woken() -> None:
    go2rtc = _Go2rtc()

    async def wake(timeout_s: float) -> bool:
        raise AssertionError("woken although it is mains powered")

    async def snapshot() -> bytes:
        return b"direct"

    handle = SimpleNamespace(capabilities=set(CAPS), wake=wake, snapshot=snapshot)
    manager = _manager(go2rtc)
    manager._runtimes["dev"] = _runtime(False, handle)
    assert await manager.snapshot("dev") == b"direct"


async def test_a_low_power_device_without_a_wake_method_is_used_as_is() -> None:
    manager = _manager(_Go2rtc())
    await manager.wake(_runtime(True, SimpleNamespace(capabilities=set(CAPS))))  # no error


# ------------------------------------------------------------------------- device start
class _Devices:
    def __init__(self, info: dict[str, Any]) -> None:
        self.device = SimpleNamespace(id="dev", driver_id="tapo", info=info)
        self.status_calls: list[dict[str, Any]] = []

    async def get(self, _device_id: str) -> Any:
        return self.device

    async def full_config(self, _device: Any) -> dict[str, Any]:
        return {"host": "192.168.0.50"}

    async def set_status(self, _device_id: str, **kw: Any) -> None:
        self.status_calls.append(kw)


async def _start(low_power: bool, info: dict[str, Any]) -> tuple[_Go2rtc, _Devices]:
    async def close() -> None:
        return None

    async def health() -> DeviceHealth:
        return DeviceHealth(online=True)

    handle = SimpleNamespace(capabilities=set(CAPS), close=close, health=health,
                             media=lambda: Go2rtcMedia(sources=["tapo://x@192.168.0.50"]))
    probe = ProbeResult(ok=True, capabilities=[str(c) for c in CAPS], low_power=low_power)

    async def probe_fn(_config: dict[str, Any]) -> ProbeResult:
        return probe

    async def open_fn(*_a: Any) -> Any:
        return handle

    driver = SimpleNamespace(probe=probe_fn, open=open_fn)
    go2rtc, devices = _Go2rtc(), _Devices(info)
    manager = _manager(go2rtc, devices, driver)
    runtime = DeviceRuntime("dev", "Garden", "tapo", None, {})
    task = asyncio.create_task(manager._run(runtime))
    try:
        await asyncio.wait_for(runtime.ready.wait(), 2)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    return go2rtc, devices


async def test_starting_a_sleeping_camera_does_not_measure_its_stream_and_keeps_its_info() -> None:
    go2rtc, devices = await _start(True, {"model": "C410", "firmware": "1.2.1"})
    assert not go2rtc.measured  # measuring would connect the camera for seconds
    online = devices.status_calls[0]
    assert online["status"] == "online" and online["info"]["model"] == "C410"


async def test_starting_an_ordinary_camera_measures_its_stream() -> None:
    go2rtc, _ = await _start(False, {})
    assert go2rtc.measured


# ------------------------------------------------------------------- permanent streams
class _Supervisor:
    def __init__(self) -> None:
        self.started: list[str] = []

    async def stop(self, _name: str) -> None:
        return None

    def start(self, name: str, _factory: Any, **_kw: Any) -> None:
        self.started.append(name)

    def has(self, name: str) -> bool:
        return name in self.started


def _vision(supervisor: _Supervisor, runtime: Any) -> VisionEngine:
    devices = SimpleNamespace(on_ready_change=lambda _l: None, get=lambda _id: runtime)
    return VisionEngine(db=None, bus=None, devices=devices, device_records=None, rooms=None,  # type: ignore[arg-type]
                        providers=None, go2rtc=None, identity=None, telemetry=None,  # type: ignore[arg-type]
                        supervisor=supervisor)  # type: ignore[arg-type]


@pytest.mark.parametrize(("low_power", "streams"), [(True, False), (False, True)])
async def test_video_analysis_only_holds_a_permanent_stream_for_cameras_that_do_not_sleep(
        low_power: bool, streams: bool) -> None:
    runtime = SimpleNamespace(device_id="dev", name="Garden", online=True, settings={}, room_id=None,
                              low_power=low_power)
    supervisor = _Supervisor()
    engine = _vision(supervisor, runtime)
    try:
        await engine.reconfigure("dev")
    finally:
        engine._pool.shutdown(wait=False)
    assert ("vision:dev" in supervisor.started) is streams
    assert "dev" in engine.cameras  # still configured: on-demand analysis (snapshots) keeps working


def _audio(supervisor: _Supervisor) -> AudioEngine:
    devices = SimpleNamespace(on_ready_change=lambda _l: None, get=lambda _id: None)
    return AudioEngine(devices, None, None, None, _Go2rtc(), None, None,  # type: ignore[arg-type]
                       SimpleNamespace(forget=lambda *_a: None), supervisor, core_url="http://core")  # type: ignore[arg-type]


@pytest.mark.parametrize(("low_power", "mic"), [(True, False), (False, True)])
async def test_the_microphone_is_only_opened_for_devices_that_do_not_sleep(low_power: bool, mic: bool) -> None:
    handle = SimpleNamespace(media=lambda: None, audio_source=lambda: None, audio_sink=lambda: None)
    runtime = SimpleNamespace(device_id="dev", handle=handle, capabilities={Capability.AUDIO_INPUT},
                              stream="cam", settings={}, room_id=None, low_power=low_power)
    supervisor = _Supervisor()
    engine = _audio(supervisor)
    await engine._on_device(runtime, True)  # type: ignore[arg-type]
    assert ("dev" in engine.mics) is mic
    assert ("mic:dev" in supervisor.started) is mic
