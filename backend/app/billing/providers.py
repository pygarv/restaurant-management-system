"""Payment providers.

A provider turns a pending payment into a checkout the guest can complete, and later confirms or
refunds it. The sandbox provider needs no account and is used for demos and tests. A real gateway
is added per client by writing one more class and registering it; nothing else changes.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from dataclasses import dataclass
from typing import Protocol

from app.config import get_settings
from app.core.errors import NotFound, Unauthorized


@dataclass(frozen=True)
class Checkout:
    provider_ref: str
    checkout_url: str | None = None


@dataclass(frozen=True)
class WebhookEvent:
    provider_ref: str
    ok: bool
    error: str | None = None


class PaymentProvider(Protocol):
    name: str
    online: bool

    async def create_checkout(self, payment_id: uuid.UUID, amount: int) -> Checkout: ...

    def parse_webhook(self, headers: dict[str, str], body: bytes) -> WebhookEvent: ...

    async def refund(self, provider_ref: str | None, amount: int) -> str | None: ...


class ManualProvider:
    """Cash, card machine and counter UPI: staff record what the customer paid."""

    name = "manual"
    online = False

    async def create_checkout(self, payment_id: uuid.UUID, amount: int) -> Checkout:
        raise NotFound("Manual payments are recorded by staff, not paid online")

    def parse_webhook(self, headers: dict[str, str], body: bytes) -> WebhookEvent:
        raise NotFound("Manual payments have no webhook")

    async def refund(self, provider_ref: str | None, amount: int) -> str | None:
        return None  # staff hand the money back


class SandboxProvider:
    """A fake gateway. Its webhook is signed with an HMAC of the body, like a real one."""

    name = "sandbox"
    online = True
    signature_header = "x-sandbox-signature"

    async def create_checkout(self, payment_id: uuid.UUID, amount: int) -> Checkout:
        ref = f"sbx_{payment_id.hex[:16]}"
        return Checkout(provider_ref=ref, checkout_url=f"/pay/sandbox/{ref}")

    def sign(self, body: bytes) -> str:
        key = get_settings().hmac_key
        return hmac.new(key, body, hashlib.sha256).hexdigest()

    def parse_webhook(self, headers: dict[str, str], body: bytes) -> WebhookEvent:
        given = headers.get(self.signature_header, "")
        if not hmac.compare_digest(given, self.sign(body)):
            raise Unauthorized("Bad webhook signature")
        data = json.loads(body)
        return WebhookEvent(
            provider_ref=str(data["provider_ref"]),
            ok=bool(data.get("ok", True)),
            error=data.get("error"),
        )

    async def refund(self, provider_ref: str | None, amount: int) -> str | None:
        return f"rfnd_{uuid.uuid4().hex[:12]}"


_registry: dict[str, PaymentProvider] = {}


def register(provider: PaymentProvider) -> None:
    _registry[provider.name] = provider


def get_provider(name: str) -> PaymentProvider:
    try:
        return _registry[name]
    except KeyError:
        raise NotFound(f"Payment provider '{name}' is not set up") from None


register(ManualProvider())
register(SandboxProvider())
