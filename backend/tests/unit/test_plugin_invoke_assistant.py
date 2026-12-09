"""invoke_assistant brings a plugin's message to the residents and never to a guest endpoint."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from justai.plugins.backend import CoreServicesBackend


def endpoint(eid: str, room: str, role: str, *, speaker: bool = True, enabled: bool = True,
             priority: int = 0) -> SimpleNamespace:
    return SimpleNamespace(id=eid, room_id=room, enabled=enabled, priority=priority,
                           config=SimpleNamespace(conversation=SimpleNamespace(default_role=role)),
                           primary=lambda _role: "spk" if speaker else None)


def backend(endpoints: list[SimpleNamespace], sessions: list[SimpleNamespace]) -> tuple[CoreServicesBackend, list]:
    started: list[tuple[str, str, str]] = []
    audit: list[tuple[Any, ...]] = []
    by_id = {e.id: e for e in endpoints}

    async def get(eid: str) -> SimpleNamespace:
        return by_id[eid]

    async def list_(room_id: str | None = None) -> list[SimpleNamespace]:
        return [e for e in endpoints if room_id is None or e.room_id == room_id]

    async def start(eid: str, *, trigger: str, instruction: str) -> None:
        started.append((eid, trigger, instruction))

    async def record(*args: Any, **kw: Any) -> None:
        audit.append(args)

    c = SimpleNamespace(
        conversations=SimpleNamespace(active=lambda: sessions, start=start),
        endpoints=SimpleNamespace(get=get, list=list_), audio=SimpleNamespace(endpoints={e.id: 1 for e in endpoints}),
        audit=SimpleNamespace(record=record))
    return CoreServicesBackend(c), started  # type: ignore[arg-type]


def session(eid: str | None, room: str) -> SimpleNamespace:
    return SimpleNamespace(endpoint_id=eid, ctx=SimpleNamespace(room_id=room))


def invoke(b: CoreServicesBackend, room: str | None = None) -> dict[str, Any]:
    return asyncio.run(b.invoke_assistant("Lisa rang", room, "homeassistant"))


def test_ongoing_conversation_gets_the_message() -> None:
    b, started = backend([endpoint("ep-living", "living", "resident")], [session("ep-living", "living")])
    r = invoke(b, "kitchen")  # an ongoing dialog beats the fallback room
    assert r["delivered"] and r["mode"] == "inject" and started == [("ep-living", "automation", "Lisa rang")]


def test_guest_endpoint_conversation_never_gets_it() -> None:
    b, started = backend([endpoint("ep-out", "gate", "guest"), endpoint("ep-living", "living", "resident")],
                         [session("ep-out", "gate")])  # a visitor is talking at the outdoor unit
    r = invoke(b)  # without a room: any indoor endpoint, never the outdoor unit
    assert r["mode"] == "start" and started == [("ep-living", "automation", "Lisa rang")]
    b2, started2 = backend([endpoint("ep-out", "gate", "guest")], [session("ep-out", "gate")])
    assert invoke(b2)["delivered"] is False and started2 == []


def test_most_recent_conversation_wins() -> None:
    eps = [endpoint("a", "r1", "resident"), endpoint("b", "r2", "resident")]
    b, started = backend(eps, [session("a", "r1"), session("b", "r2")])
    assert invoke(b)["endpoint_id"] == "b" and started[0][0] == "b"


def test_fallback_room_skips_guest_disabled_and_speakerless_endpoints() -> None:
    eps = [endpoint("g", "room", "guest", priority=9), endpoint("off", "room", "resident", enabled=False),
           endpoint("mute", "room", "resident", speaker=False), endpoint("ok", "room", "resident", priority=1),
           endpoint("ok2", "room", "admin", priority=5)]
    b, started = backend(eps, [])
    assert invoke(b, "room")["endpoint_id"] == "ok2" and started[0][0] == "ok2"  # highest priority usable one


def test_nothing_to_deliver_to() -> None:
    b, started = backend([endpoint("g", "gate", "guest")], [session(None, "x")])
    assert invoke(b)["delivered"] is False  # no usable conversation, only a guest endpoint
    r = invoke(b, "gate")
    assert r["delivered"] is False and "no usable endpoint" in r["reason"] and started == []
