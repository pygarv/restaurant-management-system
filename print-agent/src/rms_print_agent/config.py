"""Settings come from environment variables so the same build runs at every outlet."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    api_url: str
    token: str
    printers: dict[str, str] = field(default_factory=dict)  # printer name -> target
    default_printer: str | None = None
    poll_seconds: float = 2.0
    batch: int = 5
    timeout: float = 5.0


def parse_printers(raw: str) -> dict[str, str]:
    """Read 'Kitchen=tcp://10.0.0.5:9100,Bill=usb:/dev/usb/lp0' into a dict."""
    printers: dict[str, str] = {}
    for part in filter(None, (p.strip() for p in raw.split(","))):
        name, sep, target = part.partition("=")
        if not sep or not name.strip() or not target.strip():
            raise ConfigError(f"Printer entry '{part}' must look like Name=target")
        printers[name.strip()] = target.strip()
    return printers


def load(env: Mapping[str, str] | None = None) -> Config:
    env = os.environ if env is None else env
    url, token = env.get("RMS_API_URL", "").rstrip("/"), env.get("RMS_DEVICE_TOKEN", "")
    if not url or not token:
        raise ConfigError("Set RMS_API_URL and RMS_DEVICE_TOKEN")
    printers = parse_printers(env.get("RMS_PRINTERS", ""))
    default = env.get("RMS_DEFAULT_PRINTER") or (
        next(iter(printers)) if len(printers) == 1 else None
    )
    if default and default not in printers:
        raise ConfigError(f"RMS_DEFAULT_PRINTER '{default}' is not in RMS_PRINTERS")
    return Config(
        api_url=url,
        token=token,
        printers=printers,
        default_printer=default,
        poll_seconds=float(env.get("RMS_POLL_SECONDS", "2")),
    )
