"""A proactive session never borrows the automation owner's identity at a guest endpoint."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

from justai_sdk.events import Event

from justai.automation.engine import AutomationEngine
from justai.common.errors import NotFound


def engine(default_role: str | None) -> SimpleNamespace:
    async def get(endpoint_id: str) -> SimpleNamespace:
        if default_role is None:
            raise NotFound(endpoint_id)
        return SimpleNamespace(config=SimpleNamespace(conversation=SimpleNamespace(default_role=default_role)))

    return SimpleNamespace(c=SimpleNamespace(endpoints=SimpleNamespace(get=get)))


def person(default_role: str | None, payload: dict | None = None) -> str | None:
    auto = SimpleNamespace(owner_person_id="person-owner")
    event = Event(type="x.y", payload=payload or {})
    return asyncio.run(AutomationEngine._session_person(engine(default_role), "ep", event, auto))  # type: ignore[arg-type]


def test_owner_identity_is_lent_to_resident_endpoints() -> None:
    assert person("resident") == "person-owner"
    assert person("admin") == "person-owner"


def test_owner_identity_is_not_lent_to_guest_endpoints() -> None:
    assert person("guest") is None  # e.g. the outdoor intercom: the visitor is not the owner


def test_person_named_by_the_event_still_counts_everywhere() -> None:
    assert person("guest", {"person_id": "person-lisa"}) == "person-lisa"
    assert person("resident", {"person_id": "person-lisa"}) == "person-lisa"


def test_unknown_endpoint_gets_no_identity() -> None:
    assert person(None) is None


def test_no_event_falls_back_to_the_endpoint_rule() -> None:
    auto = SimpleNamespace(owner_person_id="person-owner")
    assert asyncio.run(AutomationEngine._session_person(engine("resident"), "ep", None, auto)) == "person-owner"  # type: ignore[arg-type]
    assert asyncio.run(AutomationEngine._session_person(engine("guest"), "ep", None, auto)) is None  # type: ignore[arg-type]
