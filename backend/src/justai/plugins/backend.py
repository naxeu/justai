"""Core operations offered to plugins through ``ctx.services`` (permission-checked
in the plugin context before they reach this backend)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from justai_sdk.ports.ai import ChatMessage, Role

from justai.ai.config import ModelRole
from justai.common.errors import Unavailable
from justai.endpoints.service import DeviceRole

if TYPE_CHECKING:
    from justai.container import Container


class CoreServicesBackend:
    def __init__(self, container: Container) -> None:
        self.c = container

    async def list_devices(self) -> list[dict[str, Any]]:
        return [{"id": d.id, "name": d.name, "room_id": d.room_id, "status": d.status,
                 "capabilities": d.capabilities} for d in await self.c.device_records.list()]

    async def list_rooms(self) -> list[dict[str, Any]]:
        return [{"id": r.id, "name": r.name} for r in await self.c.rooms.list()]

    async def snapshot(self, device_id: str) -> bytes:
        return await self.c.devices.snapshot(device_id)

    async def memory_search(self, query: str, person_id: str | None, limit: int) -> list[dict[str, Any]]:
        if self.c.memory is None:
            return []
        hits = await self.c.memory.search(query, person_id=person_id, limit=limit,
                                          scopes=("shared", "system", "room"))
        return [h.model_dump(mode="json") for h in hits]

    async def say(self, room_id: str, text: str, plugin_id: str) -> None:
        speech = self.c.extensions.get("speech")
        if speech is None:
            raise Unavailable("speech output not available")
        decision = speech.resolve(target_room_id=room_id, system=True)
        await self.c.audit.record(f"plugin:{plugin_id}", "output.say", room_id, text=text[:200])
        await speech.say(text, decision)

    async def show(self, room_id: str, document: dict[str, Any], plugin_id: str) -> str:
        display = self.c.extensions.get("display")
        if display is None:
            raise Unavailable("displays not available")
        presentation = await display.present(document, target_room_id=room_id, system=True,
                                             source=f"plugin:{plugin_id}")
        return str(presentation.id)

    async def complete(self, prompt: str, role: str) -> str:
        result = await self.c.ai.chat(ModelRole(role), [ChatMessage(role=Role.USER, content=prompt)])
        return result.text

    async def analyze_image(self, jpeg: bytes, question: str | None) -> dict[str, Any]:
        vision = self.c.extensions.get("vision")
        if vision is None:
            raise Unavailable("vision not available")
        result: dict[str, Any] = await vision.analyze_external_image(jpeg, question)
        return result

    async def _is_guest_endpoint(self, endpoint_id: str) -> bool:
        return str((await self.c.endpoints.get(endpoint_id)).config.conversation.default_role) == "guest"

    async def invoke_assistant(self, instruction: str, room_id: str | None, plugin_id: str) -> dict[str, Any]:
        """Bring a message to the residents: into the ongoing conversation if there is one, otherwise a new
        conversation in ``room_id``. Endpoints with the role ``guest`` (an outdoor unit) are never used:
        what is meant for the residents must not reach a visitor."""
        conversations = self.c.conversations
        for session in reversed(conversations.active()):  # most recent first
            endpoint_id = session.endpoint_id
            if endpoint_id is None or await self._is_guest_endpoint(endpoint_id):
                continue
            await self.c.audit.record(f"plugin:{plugin_id}", "assistant.invoke", session.ctx.room_id or "",
                                      text=instruction[:200], mode="inject")
            await conversations.start(endpoint_id, trigger="automation", instruction=instruction)
            return {"delivered": True, "mode": "inject", "room_id": session.ctx.room_id, "endpoint_id": endpoint_id}
        candidates = [e for e in await self.c.endpoints.list(room_id=room_id)  # no room: every room
                      if e.enabled and e.primary(DeviceRole.SPEAKER) and e.id in self.c.audio.endpoints
                      and e.config.conversation.default_role != "guest"]
        candidates.sort(key=lambda e: -e.priority)
        if not candidates:
            return {"delivered": False, "reason": "no usable endpoint with a speaker"
                    + (" in that room" if room_id else "")}
        chosen = candidates[0]
        await self.c.audit.record(f"plugin:{plugin_id}", "assistant.invoke", chosen.room_id, text=instruction[:200],
                                  mode="start")
        await conversations.start(chosen.id, trigger="automation", instruction=instruction)
        return {"delivered": True, "mode": "start", "room_id": chosen.room_id, "endpoint_id": chosen.id}
