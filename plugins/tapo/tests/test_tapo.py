"""Tapo driver tests. A battery camera sleeps and every connection wakes it for ~30 s, so what
matters here is what the driver does NOT do: no probe, health check or session against a camera
that is configured as (or detected as) battery powered. No network is used."""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from pathlib import Path
from typing import Any

from justai_sdk.ports.devices import Capability

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("tapo_plugin", ROOT / "plugin.py")
assert spec and spec.loader
tapo = importlib.util.module_from_spec(spec)
sys.modules["tapo_plugin"] = tapo  # pydantic resolves postponed annotations through it
spec.loader.exec_module(tapo)

HOST = "192.168.0.50"
CONFIG = {"host": HOST, "cloud_password": "pw"}


async def boom(*_a: Any, **_k: Any) -> Any:
    raise AssertionError("the camera was contacted")


class FakeTapo:
    """The parts of pytapo's ``Tapo`` the driver uses."""

    def __init__(self, battery: bool) -> None:
        self.battery = battery
        self.privacy = "off"

    def getBasicInfo(self) -> dict[str, Any]:
        return {"device_info": {"basic_info": {"device_model": "C410", "sw_version": "1.2.1"}}}

    def getMotorCapability(self) -> Any:
        raise RuntimeError("METHOD_DO_NOT_EXIST")

    def getPresets(self) -> Any:
        raise RuntimeError("METHOD_DO_NOT_EXIST")

    def getPrivacyMode(self) -> dict[str, str]:
        return {"enabled": self.privacy}

    def setPrivacyMode(self, enabled: bool) -> None:
        self.privacy = "on" if enabled else "off"

    def getBatteryStatus(self) -> dict[str, Any]:
        if not self.battery:
            raise RuntimeError("METHOD_DO_NOT_EXIST")
        return {"battery": {"status": {"percent": 80}}}


# ------------------------------------------------------------------- battery mode: no contact
def test_battery_mode_probe_sends_nothing(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(tapo, "port_open", boom)
    monkeypatch.setattr(tapo.TapoDriver, "_pytapo", boom)
    result = asyncio.run(tapo.TapoDriver().probe({**CONFIG, "power_mode": "battery"}))
    assert result.ok and result.low_power
    caps = set(result.capabilities)
    assert {Capability.VIDEO_INPUT, Capability.CAMERA_SNAPSHOT, Capability.AUDIO_INPUT,
            Capability.AUDIO_OUTPUT, Capability.CAMERA_PRIVACY_MODE} <= caps
    assert Capability.PTZ_PAN not in caps
    assert result.media and result.media.backchannel
    assert result.media.sources[0].startswith("tapo://") and result.media.sub_sources


def test_battery_mode_still_needs_a_password() -> None:
    result = asyncio.run(tapo.TapoDriver().probe({"host": HOST, "power_mode": "battery"}))
    assert not result.ok and "password" in (result.error or "")


def test_health_of_a_battery_camera_never_connects(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(tapo, "port_open", boom)
    handle = tapo.TapoHandle("dev", set(), None, None, HOST, low_power=True)
    assert asyncio.run(handle.health()).online


def test_health_of_a_mains_camera_still_checks_the_ports(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async def closed(*_a: Any, **_k: Any) -> bool:
        return False

    monkeypatch.setattr(tapo, "port_open", closed)
    handle = tapo.TapoHandle("dev", set(), None, None, HOST)
    assert not asyncio.run(handle.health()).online


def test_opening_a_battery_camera_keeps_no_session_and_logs_in_per_privacy_call(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    sessions: list[FakeTapo] = []
    wakes: list[str] = []

    async def pytapo(_self: Any, _host: str, _config: dict[str, Any]) -> FakeTapo:
        sessions.append(FakeTapo(battery=True))
        return sessions[-1]

    async def wake(host: str, timeout_s: float = 10.0) -> bool:
        wakes.append(host)
        return True

    monkeypatch.setattr(tapo.TapoDriver, "_pytapo", pytapo)
    monkeypatch.setattr(tapo, "wake_host", wake)
    config = {**CONFIG, "power_mode": "battery"}

    async def scenario() -> None:
        driver = tapo.TapoDriver()
        handle = await driver.open("dev", config, await driver.probe(config))
        assert sessions == [] and wakes == []  # opening did not touch the camera
        assert handle.low_power and handle.ptz() is None
        privacy = handle.privacy()
        assert privacy is not None
        assert await privacy.get() is False
        await privacy.set(True)
        assert len(sessions) == 2 and wakes == [HOST, HOST]  # woken and logged in for each call
        assert sessions[1].privacy == "on"
        assert await handle.wake(3.0)
        assert wakes == [HOST, HOST, HOST]

    asyncio.run(scenario())


# ------------------------------------------------------------------------------------ waking
def test_wake_host_retries_until_the_camera_answers(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    answers = iter([False, False, True])

    async def port_open(_host: str, _port: int, timeout: float = 1.5) -> bool:
        return next(answers)

    monkeypatch.setattr(tapo, "port_open", port_open)
    assert asyncio.run(tapo.wake_host(HOST, 5.0))


def test_wake_host_gives_up_after_the_timeout(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    async def never(_host: str, _port: int, timeout: float = 1.5) -> bool:
        await asyncio.sleep(0.05)
        return False

    monkeypatch.setattr(tapo, "port_open", never)
    assert not asyncio.run(tapo.wake_host(HOST, 0.4))


# --------------------------------------------------------------------- auto mode: detection
def _probe(monkeypatch, fake: FakeTapo, extra: dict[str, Any] | None = None):  # type: ignore[no-untyped-def]
    async def open_port(_host: str, port: int, timeout: float = 1.5) -> bool:
        return port in (tapo.PORT_TAPO_STREAM, tapo.PORT_CONTROL)

    async def pytapo(_self: Any, _host: str, _config: dict[str, Any]) -> FakeTapo:
        return fake

    monkeypatch.setattr(tapo, "port_open", open_port)
    monkeypatch.setattr(tapo.TapoDriver, "_pytapo", pytapo)
    return asyncio.run(tapo.TapoDriver().probe({**CONFIG, **(extra or {})}))


def test_auto_mode_detects_a_battery_camera(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    result = _probe(monkeypatch, FakeTapo(battery=True))
    assert result.ok and result.low_power
    assert result.info.extra["battery"] is True and result.info.model == "C410"


def test_auto_mode_leaves_a_mains_camera_alone(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    result = _probe(monkeypatch, FakeTapo(battery=False))
    assert result.ok and not result.low_power


def test_mains_setting_skips_the_battery_detection(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    result = _probe(monkeypatch, FakeTapo(battery=True), {"power_mode": "mains"})
    assert result.ok and not result.low_power


def test_probe_wakes_a_sleeping_camera_and_scans_again(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    awake = {"yes": False}

    async def port_open(_host: str, port: int, timeout: float = 1.5) -> bool:
        return awake["yes"] and port in (tapo.PORT_TAPO_STREAM, tapo.PORT_CONTROL)

    async def wake(_host: str, timeout_s: float = 10.0) -> bool:
        awake["yes"] = True
        return True

    async def pytapo(_self: Any, _host: str, _config: dict[str, Any]) -> FakeTapo:
        return FakeTapo(battery=True)

    monkeypatch.setattr(tapo, "port_open", port_open)
    monkeypatch.setattr(tapo, "wake_host", wake)
    monkeypatch.setattr(tapo.TapoDriver, "_pytapo", pytapo)
    result = asyncio.run(tapo.TapoDriver().probe(CONFIG))
    assert result.ok and result.low_power


def test_config_schema_offers_the_power_mode() -> None:
    prop = tapo.CONFIG_SCHEMA["properties"]["power_mode"]
    assert prop["enum"] == ["auto", "battery", "mains"] and prop["default"] == "auto"
    assert "de" in prop["x-i18n"] and "it" in prop["x-i18n"]
