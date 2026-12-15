"""Delivery channels. The console channel prints; the cloud channel calls Meta's WhatsApp API."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.config import get_settings
from app.messaging.templates import Template

log = logging.getLogger("rms.messaging")


@dataclass(frozen=True)
class SendResult:
    ok: bool
    provider_id: str | None = None
    error: str | None = None
    retry: bool = False  # worth trying again later


class Channel(Protocol):
    async def send(self, to: str, template: Template, values: dict[str, str]) -> SendResult: ...


@dataclass
class ConsoleChannel:
    """Logs messages instead of sending them. Keeps them in memory so tests can read them."""

    outbox: list[tuple[str, str, str]] = field(default_factory=list)

    async def send(self, to: str, template: Template, values: dict[str, str]) -> SendResult:
        text = template.render(values)
        self.outbox.append((to, template.name, text))
        log.info("console message to %s [%s]: %s", to, template.name, text)
        return SendResult(ok=True, provider_id=f"console-{len(self.outbox)}")


class WhatsAppCloudChannel:
    """Sends approved templates through the WhatsApp Business Cloud API."""

    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    async def send(self, to: str, template: Template, values: dict[str, str]) -> SendResult:
        settings = get_settings()
        if not (settings.whatsapp_token and settings.whatsapp_phone_id):
            return SendResult(ok=False, error="WhatsApp is not configured")
        url = (
            f"https://graph.facebook.com/{settings.whatsapp_graph_version}"
            f"/{settings.whatsapp_phone_id}/messages"
        )
        components: list[dict[str, Any]] = [
            {
                "type": "body",
                "parameters": [{"type": "text", "text": v} for v in template.ordered(values)],
            }
        ]
        if template.category == "authentication":
            # Authentication templates also carry the code on their copy-code button.
            components.append(
                {
                    "type": "button",
                    "sub_type": "url",
                    "index": "0",
                    "parameters": [{"type": "text", "text": values["code"]}],
                }
            )
        payload = {
            "messaging_product": "whatsapp",
            "to": to.lstrip("+"),
            "type": "template",
            "template": {
                "name": template.name,
                "language": {"code": template.language},
                "components": components,
            },
        }
        headers = {"Authorization": f"Bearer {settings.whatsapp_token.get_secret_value()}"}
        try:
            if self._client is not None:
                response = await self._client.post(url, json=payload, headers=headers)
            else:
                async with httpx.AsyncClient(timeout=15) as client:
                    response = await client.post(url, json=payload, headers=headers)
        except httpx.HTTPError as exc:
            return SendResult(ok=False, error=f"Network error: {exc}"[:300], retry=True)
        return self._read(response)

    @staticmethod
    def _read(response: httpx.Response) -> SendResult:
        if response.status_code < 300:
            messages = response.json().get("messages") or [{}]
            return SendResult(ok=True, provider_id=messages[0].get("id"))
        try:
            detail = response.json().get("error", {})
            text = f"{detail.get('code')}: {detail.get('message')}"
        except ValueError:
            text = response.text
        # Rate limits and server errors may pass; a bad template or number will not.
        return SendResult(
            ok=False, error=text[:300], retry=response.status_code in {429, 500, 502, 503, 504}
        )


_channel: Channel | None = None


def get_channel() -> Channel:
    global _channel
    if _channel is None:
        _channel = (
            WhatsAppCloudChannel()
            if get_settings().whatsapp_provider == "cloud"
            else ConsoleChannel()
        )
    return _channel


def set_channel(channel: Channel | None) -> None:
    """Swap the channel, for tests."""
    global _channel
    _channel = channel
