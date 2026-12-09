"""TP-Link Tapo camera driver.

Media: go2rtc ``tapo://`` (video, audio in, two-way audio backchannel) or RTSP.
Control: pytapo (needs the Tapo cloud account password) or ONVIF (needs the
"camera account" configured in the Tapo app; port 2020).

Battery models (C410 and similar) sleep when idle and are unreachable on the LAN meanwhile. A
connection attempt to the stream port wakes them within about a second for roughly 30 s, so
anything that connects regularly (health checks, a permanent video or audio stream) keeps the
camera awake and empties the battery. Such a camera is reported as ``low_power``: the core holds no
permanent stream for it and wakes it only on demand (see ``wake_host``). Battery models have no
RTSP/ONVIF; their PIR sensor and detections cannot be heard locally while they sleep.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import socket
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import quote

from justai_sdk.plugin import Plugin
from justai_sdk.ports.devices import (
    BaseDeviceHandle,
    Capability,
    DeviceHealth,
    DeviceInfo,
    Go2rtcMedia,
    ProbeResult,
)
from justai_sdk.ports.discovery import DiscoveredDevice, DiscoveryScope
from justai_sdk.ports.ptz import PtzCapabilities, PtzController, PtzPosition, PtzPreset

PORT_TAPO_STREAM = 8800
PORT_RTSP = 554
PORT_ONVIF = 2020
PORT_CONTROL = 443

CONFIG_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["host"],
    "properties": {
        "host": {"type": "string", "title": "IP address / host name",
                 "x-i18n": {"de": {"title": "IP-Adresse / Hostname"}, "it": {"title": "Indirizzo IP / nome host"}}},
        "cloud_password": {"type": "string", "title": "Tapo cloud password",
                           "description": "For the Tapo stream with two-way audio and local control",
                           "x-i18n": {"de": {"title": "Tapo-Cloud-Passwort",
                                             "description": "Für Tapo-Stream mit Zwei-Wege-Audio und lokale Steuerung"},
                                      "it": {"title": "Password cloud Tapo",
                                             "description": "Per lo stream Tapo con audio bidirezionale e controllo locale"}}},  # noqa: E501
        "password_hash": {"type": "string", "title": "Password hash (instead of the cloud password)",
                          "description": "Upper-case MD5/SHA256 hash of the cloud password",
                          "x-i18n": {"de": {"title": "Passwort-Hash (statt Cloud-Passwort)",
                                            "description": "Großgeschriebener MD5/SHA256-Hash des Cloud-Passworts"},
                                     "it": {"title": "Hash della password (invece della password cloud)",
                                            "description": "Hash MD5/SHA256 in maiuscolo della password cloud"}}},
        "camera_username": {"type": "string", "title": "Camera account user (RTSP/ONVIF)",
                            "x-i18n": {"de": {"title": "Kamerakonto Benutzer (RTSP/ONVIF)"},
                                       "it": {"title": "Utente dell'account della telecamera (RTSP/ONVIF)"}}},
        "camera_password": {"type": "string", "title": "Camera account password",
                            "x-i18n": {"de": {"title": "Kamerakonto Passwort"},
                                       "it": {"title": "Password dell'account della telecamera"}}},
        "stream": {"type": "string", "enum": ["tapo", "rtsp"], "default": "tapo"},
        "power_mode": {
            "type": "string", "enum": ["auto", "battery", "mains"], "default": "auto",
            "title": "Power supply",
            "description": "Battery cameras sleep when idle. JuStAI then keeps no permanent stream "
                           "and does not poll the camera (every connection wakes it and drains the "
                           "battery); it wakes the camera only when something needs it. 'auto' "
                           "detects a battery camera with the cloud password and wakes it once at "
                           "start, 'battery' never contacts it at start.",
            "x-i18n": {
                "de": {"title": "Stromversorgung",
                       "description": "Akku-Kameras schlafen im Leerlauf. JuStAI hält dann keinen "
                                      "Dauerstream und fragt die Kamera nicht ab (jede Verbindung "
                                      "weckt sie und kostet Akku), sondern weckt sie nur, wenn "
                                      "etwas von ihr gebraucht wird. 'auto' erkennt eine "
                                      "Akku-Kamera mit dem Cloud-Passwort und weckt sie beim Start "
                                      "einmal, 'battery' kontaktiert sie beim Start gar nicht."},
                "it": {"title": "Alimentazione",
                       "description": "Le telecamere a batteria dormono quando sono inattive. JuStAI "
                                      "non mantiene quindi uno stream permanente e non interroga la "
                                      "telecamera (ogni connessione la sveglia e consuma batteria), "
                                      "ma la sveglia solo quando serve. 'auto' riconosce una "
                                      "telecamera a batteria con la password cloud e la sveglia una "
                                      "volta all'avvio, 'battery' non la contatta all'avvio."}},
        },
        "horizontal_fov_deg": {"type": "number", "default": 95},
        "vertical_fov_deg": {"type": "number", "default": 54},
    },
    "additionalProperties": False,
}
SECRET_FIELDS = ["cloud_password", "password_hash", "camera_password"]


async def port_open(host: str, port: int, timeout: float = 1.5) -> bool:
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except (OSError, TimeoutError):
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await writer.wait_closed()
    return True


async def wake_host(host: str, timeout_s: float = 10.0) -> bool:
    """Wake a sleeping battery camera and wait until it accepts connections.

    A connection attempt to the stream port wakes the camera within about a second (measured on a
    C410); it then stays awake for roughly 30 s. The first attempts usually time out while it
    wakes up, so this retries until ``timeout_s``.
    """
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout_s
    while True:
        remaining = deadline - loop.time()
        if remaining <= 0:
            return False
        if await port_open(host, PORT_TAPO_STREAM, timeout=min(2.0, remaining)):
            return True
        await asyncio.sleep(0.3)


def tapo_source(host: str, config: dict[str, Any], subtype: int) -> str | None:
    if config.get("password_hash"):
        cred = f"admin:{quote(config['password_hash'], safe='')}"
    elif config.get("cloud_password"):
        cred = quote(config["cloud_password"], safe="")
    else:
        return None
    return f"tapo://{cred}@{host}?subtype={subtype}"


def rtsp_source(host: str, config: dict[str, Any], stream: int) -> str | None:
    if not config.get("camera_username") or not config.get("camera_password"):
        return None
    user = quote(config["camera_username"], safe="")
    pwd = quote(config["camera_password"], safe="")
    return f"rtsp://{user}:{pwd}@{host}:{PORT_RTSP}/stream{stream}"


class PytapoPtz:
    """PTZ through the local Tapo API (pytapo, synchronous -> worker thread)."""

    def __init__(self, tapo: Any, hfov: float, vfov: float, presets: bool,
                 lock: asyncio.Lock | None = None) -> None:
        self._tapo = tapo
        self._caps = PtzCapabilities(pan=True, tilt=True, relative=True, presets=presets,
                                     home=presets, horizontal_fov_deg=hfov, vertical_fov_deg=vfov,
                                     pan_range_deg=340, tilt_range_deg=114)
        self._lock = lock or asyncio.Lock()

    @property
    def ptz_capabilities(self) -> PtzCapabilities:
        return self._caps

    async def _call(self, fn: Any, *args: Any) -> Any:
        async with self._lock:
            return await asyncio.to_thread(fn, *args)

    async def move_relative(self, pan_fov: float, tilt_fov: float, zoom: float = 0.0) -> None:
        # Tapo motorMove takes relative coordinates in (approximately) degrees.
        x = round(pan_fov * self._caps.horizontal_fov_deg)
        y = round(tilt_fov * self._caps.vertical_fov_deg)
        if x or y:
            await self._call(self._tapo.moveMotor, x, y)

    async def continuous_move(self, pan_speed: float, tilt_speed: float, zoom_speed: float = 0.0,
                              duration_s: float = 0.5) -> None:
        await self.move_relative(pan_speed * duration_s, tilt_speed * duration_s)

    async def stop(self) -> None:
        return None  # relative moves stop by themselves

    async def get_position(self) -> PtzPosition | None:
        return None

    async def move_absolute(self, position: PtzPosition) -> None:
        raise NotImplementedError("Tapo cameras do not support absolute positioning")

    async def list_presets(self) -> list[PtzPreset]:
        presets = await self._call(self._tapo.getPresets)
        return [PtzPreset(id=str(k), name=str(v)) for k, v in (presets or {}).items()]

    async def goto_preset(self, preset_id: str) -> None:
        await self._call(self._tapo.setPreset, preset_id)

    async def save_preset(self, name: str) -> PtzPreset:
        await self._call(self._tapo.savePreset, name)
        for p in await self.list_presets():
            if p.name == name:
                return p
        raise RuntimeError("preset was not saved")

    async def delete_preset(self, preset_id: str) -> None:
        await self._call(self._tapo.deletePreset, preset_id)

    async def go_home(self) -> None:
        # The Tapo API has no home position: a preset named "home" serves as one.
        for p in await self.list_presets():
            if p.name.lower() in ("home", "start", "standard", "default"):
                await self.goto_preset(p.id)
                return
        raise NotImplementedError("no preset named 'home'")


class TapoPrivacy:
    """Privacy mode through the local Tapo API: lens off, no video or audio."""

    def __init__(self, tapo: Any, lock: asyncio.Lock,
                 connect: Callable[[], Awaitable[Any]] | None = None) -> None:
        """``tapo`` is an open session; a battery camera passes ``connect`` instead, which wakes the
        camera and logs in for each call, so no session is kept (or expires) while it sleeps."""
        self._tapo = tapo
        self._lock = lock
        self._connect = connect

    async def _call(self, method: str, *args: Any) -> Any:
        async with self._lock:
            tapo = self._tapo
            if tapo is None:
                if self._connect is None:
                    raise RuntimeError("no Tapo session")
                tapo = await self._connect()
            return await asyncio.to_thread(getattr(tapo, method), *args)

    async def get(self) -> bool:
        state = await self._call("getPrivacyMode")
        return str((state or {}).get("enabled", "off")) == "on"

    async def set(self, enabled: bool) -> None:
        await self._call("setPrivacyMode", enabled)


class TapoHandle(BaseDeviceHandle):
    def __init__(self, device_id: str, caps: set[str], media: Go2rtcMedia | None,
                 ptz: PtzController | None, host: str, privacy: TapoPrivacy | None = None,
                 low_power: bool = False) -> None:
        super().__init__(device_id, caps)
        self._media = media
        self._ptz = ptz
        self._privacy = privacy
        self.host = host
        self.low_power = low_power

    async def wake(self, timeout_s: float = 10.0) -> bool:
        return await wake_host(self.host, timeout_s)

    def privacy(self) -> TapoPrivacy | None:
        return self._privacy

    def media(self) -> Go2rtcMedia | None:
        return self._media

    def ptz(self) -> PtzController | None:
        return self._ptz

    async def health(self) -> DeviceHealth:
        if self.low_power:
            # A battery camera sleeps and is unreachable most of the time; every connection to
            # check on it would wake it for ~30 s. Its state is only known when it is used.
            return DeviceHealth(online=True, detail="sleeps when idle")
        ok = await port_open(self.host, PORT_TAPO_STREAM) or await port_open(self.host, PORT_RTSP)
        return DeviceHealth(online=ok, detail=None if ok else "camera not reachable")


class TapoDriver:
    driver_id = "tapo"
    display_name = "TP-Link Tapo"

    def config_schema(self) -> dict[str, Any]:
        return CONFIG_SCHEMA

    def secret_fields(self) -> list[str]:
        return SECRET_FIELDS

    async def _pytapo(self, host: str, config: dict[str, Any]) -> Any:
        if not config.get("cloud_password"):
            return None
        from pytapo import Tapo

        return await asyncio.to_thread(Tapo, host, "admin", config["cloud_password"],
                                       config["cloud_password"])

    def _probe_battery(self, host: str, config: dict[str, Any]) -> ProbeResult:
        """Power mode 'battery': describe the camera from the configuration alone. Nothing is sent
        to it, so it is not woken; what it can do is checked when it is first used."""
        main, sub = tapo_source(host, config, 0), tapo_source(host, config, 1)
        if main is None:
            return ProbeResult(ok=False, error="cloud password (or hash) required")
        caps = {Capability.VIDEO_INPUT, Capability.CAMERA_SNAPSHOT, Capability.AUDIO_INPUT,
                Capability.AUDIO_OUTPUT}
        if config.get("cloud_password"):
            caps.add(Capability.CAMERA_PRIVACY_MODE)
        media = Go2rtcMedia(sources=[main], sub_sources=[sub] if sub else [],
                            backchannel=True, backchannel_codec="pcma")
        return ProbeResult(ok=True, capabilities=sorted(caps), info=DeviceInfo(manufacturer="TP-Link"),
                           media=media, low_power=True,
                           warnings=["battery camera: not contacted until it is needed"])

    async def probe(self, config: dict[str, Any]) -> ProbeResult:
        host = str(config["host"]).strip()
        if config.get("power_mode") == "battery":
            return self._probe_battery(host, config)

        async def scan() -> dict[int, bool]:
            return {p: await port_open(host, p) for p in (PORT_TAPO_STREAM, PORT_RTSP, PORT_ONVIF,
                                                          PORT_CONTROL)}

        ports = await scan()
        if not any(ports.values()) and await wake_host(host, 6.0):
            ports = await scan()  # a sleeping battery camera needs a moment after the first attempt
        if not any(ports.values()):
            return ProbeResult(ok=False, error=f"{host} is not reachable")
        warnings: list[str] = []
        info = DeviceInfo(manufacturer="TP-Link")
        caps: set[str] = set()
        low_power = False

        use_rtsp = config.get("stream") == "rtsp"
        if use_rtsp and not ports[PORT_RTSP]:
            warnings.append("RTSP port closed (battery models have no RTSP); using the Tapo protocol")
            use_rtsp = False
        if use_rtsp:
            main, sub = rtsp_source(host, config, 1), rtsp_source(host, config, 2)
            backchannel = False
            if main is None:
                return ProbeResult(ok=False, error="RTSP needs the camera account")
            warnings.append("RTSP has no two-way audio; use the Tapo protocol for the speaker")
        else:
            main, sub = tapo_source(host, config, 0), tapo_source(host, config, 1)
            backchannel = True
            if main is None:
                if rtsp_source(host, config, 1) and ports[PORT_RTSP]:
                    main, sub, backchannel = rtsp_source(host, config, 1), rtsp_source(host, config, 2), False
                    warnings.append("no cloud password: RTSP without speaker")
                else:
                    return ProbeResult(ok=False, error="cloud password (or hash) required")
            elif not ports[PORT_TAPO_STREAM]:
                return ProbeResult(ok=False, error="Tapo stream port 8800 closed")
        # Media capabilities are verified by the core against the real go2rtc stream.
        caps |= {Capability.VIDEO_INPUT, Capability.CAMERA_SNAPSHOT, Capability.AUDIO_INPUT}
        if backchannel:
            caps.add(Capability.AUDIO_OUTPUT)

        tapo = None
        if config.get("cloud_password") and ports[PORT_CONTROL]:
            try:
                tapo = await self._pytapo(host, config)
                basic = await asyncio.to_thread(tapo.getBasicInfo)
                dev = basic.get("device_info", {}).get("basic_info", {})
                info = DeviceInfo(manufacturer="TP-Link", model=dev.get("device_model"),
                                  hardware_version=dev.get("hw_version"),
                                  firmware=dev.get("sw_version"), mac=dev.get("mac"),
                                  extra={"type": dev.get("device_type")})
                with contextlib.suppress(Exception):
                    # Not implemented by every firmware (C200: METHOD_DO_NOT_EXIST).
                    if await asyncio.to_thread(tapo.getMotorCapability):
                        caps |= {Capability.PTZ_PAN, Capability.PTZ_TILT}
                with contextlib.suppress(Exception):
                    # The preset API only exists on pan/tilt models, so it also proves the motor.
                    await asyncio.to_thread(tapo.getPresets)
                    caps |= {Capability.PTZ_PAN, Capability.PTZ_TILT, Capability.PTZ_PRESETS}
                with contextlib.suppress(Exception):
                    await asyncio.to_thread(tapo.getPrivacyMode)
                    caps.add(Capability.CAMERA_PRIVACY_MODE)
                if config.get("power_mode") != "mains":
                    with contextlib.suppress(Exception):
                        # Only battery models have a battery API (mains models: METHOD_DO_NOT_EXIST).
                        low_power = bool(await asyncio.to_thread(tapo.getBatteryStatus))
                    if low_power:
                        info.extra["battery"] = True
                        warnings.append("battery camera: kept asleep, woken only when needed "
                                        "(set the power supply to 'battery' to not wake it at start)")
            except Exception as exc:
                warnings.append(f"local Tapo API not usable: {type(exc).__name__}: {exc}")
        if Capability.PTZ_PAN not in caps and ports[PORT_ONVIF] and config.get("camera_username"):
            caps |= {Capability.PTZ_PAN, Capability.PTZ_TILT}  # confirmed via ONVIF on open()
        if Capability.PTZ_PAN not in caps and not config.get("cloud_password") \
                and not config.get("camera_username"):
            warnings.append("PTZ/presets need the cloud password (local API) or the camera account (ONVIF)")

        media = Go2rtcMedia(sources=[main], sub_sources=[sub] if sub else [],
                            backchannel=backchannel, backchannel_codec="pcma")
        return ProbeResult(ok=True, capabilities=sorted(caps), info=info, media=media,
                           warnings=warnings, low_power=low_power)

    async def open(self, device_id: str, config: dict[str, Any], probe: ProbeResult) -> TapoHandle:
        host = str(config["host"]).strip()
        caps = set(probe.capabilities)
        hfov = float(config.get("horizontal_fov_deg", 95))
        vfov = float(config.get("vertical_fov_deg", 54))
        ptz: PtzController | None = None
        privacy: TapoPrivacy | None = None
        tapo: Any = None
        lock = asyncio.Lock()  # pytapo is synchronous and not thread-safe: one call at a time
        if probe.low_power:
            # Battery camera: no session and no PTZ are opened here (that would wake it). Privacy
            # mode logs in per call, after waking the camera.
            caps -= {Capability.PTZ_PAN, Capability.PTZ_TILT, Capability.PTZ_PRESETS}
            if config.get("cloud_password") and Capability.CAMERA_PRIVACY_MODE in caps:
                async def connect() -> Any:
                    await wake_host(host, 10.0)
                    session = await self._pytapo(host, config)
                    if session is None:
                        raise RuntimeError("cloud password required")
                    return session

                privacy = TapoPrivacy(None, lock, connect)
            else:
                caps.discard(Capability.CAMERA_PRIVACY_MODE)
            return TapoHandle(device_id, caps, probe.media, None, host, privacy, low_power=True)
        if config.get("cloud_password") and (Capability.PTZ_PAN in caps or Capability.CAMERA_PRIVACY_MODE in caps):
            with contextlib.suppress(Exception):
                tapo = await self._pytapo(host, config)
        if tapo is not None and Capability.CAMERA_PRIVACY_MODE in caps:
            privacy = TapoPrivacy(tapo, lock)
        else:
            caps.discard(Capability.CAMERA_PRIVACY_MODE)
        if Capability.PTZ_PAN in caps:
            if tapo is not None:
                ptz = PytapoPtz(tapo, hfov, vfov, Capability.PTZ_PRESETS in caps, lock)
            if ptz is None and config.get("camera_username"):
                from justai_sdk.contrib.onvif_ptz import OnvifPtz

                onvif = OnvifPtz(host, PORT_ONVIF, config["camera_username"],
                                 config.get("camera_password", ""), hfov_deg=hfov, vfov_deg=vfov)
                try:
                    pc = await onvif.connect()
                    if pc.pan:
                        ptz = onvif
                        if pc.presets:
                            caps.add(Capability.PTZ_PRESETS)
                except Exception:
                    ptz = None
            if ptz is None:
                caps -= {Capability.PTZ_PAN, Capability.PTZ_TILT, Capability.PTZ_PRESETS}
        return TapoHandle(device_id, caps, probe.media, ptz, host, privacy)


class TapoDiscovery:
    """Finds Tapo cameras by their stream/control ports in authorised ranges."""

    discovery_id = "tapo"

    async def discover(self, scope: DiscoveryScope) -> list[DiscoveredDevice]:
        hosts: list[str] = []
        for cidr in scope.cidrs:
            net = ipaddress.ip_network(cidr, strict=False)
            hosts += [str(h) for h in net.hosts()][: scope.max_hosts - len(hosts)]
        sem = asyncio.Semaphore(128)

        async def check(host: str) -> DiscoveredDevice | None:
            async with sem:
                if not await port_open(host, PORT_TAPO_STREAM, timeout=0.8):
                    return None
                rtsp = await port_open(host, PORT_RTSP, timeout=0.8)
                onvif = await port_open(host, PORT_ONVIF, timeout=0.8)
            name = None
            with contextlib.suppress(Exception):
                name = (await asyncio.to_thread(socket.gethostbyaddr, host))[0]
            protocols = ["tapo"] + (["rtsp"] if rtsp else []) + (["onvif"] if onvif else [])
            fingerprint = "tapo:" + hashlib.sha1(host.encode()).hexdigest()[:12]
            return DiscoveredDevice(
                fingerprint=fingerprint, host=host, name=name, manufacturer="TP-Link",
                model="Tapo (battery model)" if not rtsp else "Tapo camera", protocols=protocols,
                suggested_driver="tapo", suggested_config={"host": host},
                requires_credentials=True, discovered_by="tapo")

        results = await asyncio.gather(*(check(h) for h in hosts))
        return [r for r in results if r is not None]


class TapoPlugin(Plugin):
    async def setup(self) -> None:
        self.ctx.register_provider("device_driver", TapoDriver())
        self.ctx.register_provider("discovery", TapoDiscovery())
