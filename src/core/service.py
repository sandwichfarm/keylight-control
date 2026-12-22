from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Optional

try:
    import aiohttp
except ImportError:  # pragma: no cover
    aiohttp = None  # type: ignore

from .models import KeyLight


DEFAULT_PORT = 9123


class ProbeError(Exception):
    """Nothing usable answered at the address."""


class LightRefused(ProbeError):
    """The device accepted the connection and then dropped the request."""


class NotALight(ProbeError):
    """Something answered, but it is not a Key Light."""


@dataclass
class LightInfo:
    """What a light says about itself."""

    ip: str
    port: int
    name: str
    mac_address: str


def device_id(data: dict) -> str:
    """Stable identifier from an accessory-info reply ("" if it has none)."""
    value = data.get("macAddress") or data.get("mac") or data.get("serialNumber") or ""
    return str(value).upper().replace(":", "").replace("-", "")


class KeyLightService:
    """HTTP service for interacting with Elgato Key Light devices."""

    def __init__(self, timeout_seconds: float = 2.0) -> None:
        self._timeout = timeout_seconds

    async def set_light_state(self, keylight: KeyLight) -> None:
        """Send state update to a device."""
        if aiohttp is None:
            return

        url = f"http://{keylight.ip}:{keylight.port}/elgato/lights"
        data = {
            "numberOfLights": 1,
            "lights": [
                {
                    "on": 1 if keylight.on else 0,
                    "brightness": keylight.brightness,
                    "temperature": keylight.temperature,
                }
            ],
        }
        try:
            timeout = aiohttp.ClientTimeout(total=self._timeout)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.put(url, json=data) as response:
                    if response.status != 200:
                        # Keep silent to avoid UI spam in production
                        pass
        except asyncio.TimeoutError:
            pass
        except Exception:
            pass

    async def probe(self, ip: str, port: int = DEFAULT_PORT) -> LightInfo:
        """Ask the device at an address to identify itself. Raises ProbeError."""
        if aiohttp is None:
            raise ProbeError("aiohttp not available")
        url = f"http://{ip}:{port}/elgato/accessory-info"
        try:
            timeout = aiohttp.ClientTimeout(total=max(self._timeout, 3.0))
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status != 200:
                        raise NotALight(f"HTTP {response.status}")
                    data = json.loads(await response.text())
        except aiohttp.ClientConnectorError as exc:
            raise ProbeError(str(exc)) from exc
        except (aiohttp.ServerDisconnectedError, ConnectionResetError, aiohttp.ClientOSError) as exc:
            raise LightRefused(str(exc)) from exc
        except (ValueError, aiohttp.ClientPayloadError, aiohttp.ClientResponseError) as exc:
            raise NotALight(str(exc)) from exc
        except (asyncio.TimeoutError, aiohttp.ClientError, OSError) as exc:
            raise ProbeError(str(exc)) from exc
        identifier = device_id(data) if isinstance(data, dict) else ""
        if not identifier or "productName" not in data:
            raise NotALight("unexpected accessory-info reply")
        name = data.get("displayName") or f"{data['productName']} {identifier[-4:]}"
        return LightInfo(ip, port, name, identifier)

    async def fetch_light_state(self, keylight: KeyLight) -> Optional[dict]:
        """Fetch current device state. Returns dict or None on failure."""
        if aiohttp is None:
            return None

        url = f"http://{keylight.ip}:{keylight.port}/elgato/lights"
        try:
            timeout = aiohttp.ClientTimeout(total=self._timeout)
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    if response.status == 200:
                        return await response.json()
        except Exception:
            pass
        return None

