from __future__ import annotations

import asyncio
import time
from typing import Any

from PyP100 import PyP110
import requests

from kasa import Credentials, Discover, Module


class TapoController:
    def __init__(self, ip: str, email: str, password: str) -> None:
        self.ip = ip
        self.email = email
        self.password = password
        self._plug = None
        self._backend = "unknown"
        self.last_attempts = 0

    def _run_async(self, coro):
        return asyncio.run(coro)

    async def _kasa_connect(self) -> None:
        dev = await Discover.discover_single(
            self.ip,
            credentials=Credentials(self.email, self.password),
            discovery_timeout=8,
        )
        if dev is None:
            raise RuntimeError("discover_single returned None")
        await dev.update()
        await dev.disconnect()

    async def _kasa_turn_on(self) -> None:
        dev = await Discover.discover_single(
            self.ip,
            credentials=Credentials(self.email, self.password),
            discovery_timeout=8,
        )
        if dev is None:
            raise RuntimeError("discover_single returned None")
        await dev.turn_on()
        await dev.update()
        await dev.disconnect()

    async def _kasa_turn_off(self) -> None:
        dev = await Discover.discover_single(
            self.ip,
            credentials=Credentials(self.email, self.password),
            discovery_timeout=8,
        )
        if dev is None:
            raise RuntimeError("discover_single returned None")
        await dev.turn_off()
        await dev.update()
        await dev.disconnect()

    async def _kasa_device_on(self) -> bool:
        dev = await Discover.discover_single(
            self.ip,
            credentials=Credentials(self.email, self.password),
            discovery_timeout=8,
        )
        if dev is None:
            raise RuntimeError("discover_single returned None")
        await dev.update()
        value = bool(dev.is_on)
        await dev.disconnect()
        return value

    async def _kasa_current_power_watt(self) -> float | None:
        dev = await Discover.discover_single(
            self.ip,
            credentials=Credentials(self.email, self.password),
            discovery_timeout=8,
        )
        if dev is None:
            raise RuntimeError("discover_single returned None")
        await dev.update()
        energy = dev.modules.get(Module.Energy)
        if energy is None:
            await dev.disconnect()
            return None
        value = energy.current_consumption
        await dev.disconnect()
        return None if value is None else float(value)

    def connect(self) -> None:
        try:
            self._run_async(self._kasa_connect())
            self._backend = "python-kasa"
            return
        except Exception:
            pass

        self._plug = PyP110.P110(self.ip, self.email, self.password)
        try:
            self._plug.handshake()
            self._plug.login()
            self._backend = "pyp100"
        except KeyError as exc:
            if str(exc) == "'result'":
                diag = self._diagnose_handshake_error()
                raise RuntimeError(
                    "Handshake failed: device did not return 'result'. "
                    f"diagnostic={diag}. This usually means protocol mismatch (new firmware / KLAP) "
                    "or local-network control is not enabled in Tapo app."
                ) from exc
            raise

    def _diagnose_handshake_error(self) -> str:
        try:
            payload = {
                "method": "handshake",
                "params": {
                    "key": self._plug.publicKey.decode("utf-8"),
                    "requestTimeMils": 0,
                },
            }
            resp = requests.post(f"http://{self.ip}/app", json=payload, timeout=3)
            body = resp.json()
            if isinstance(body, dict) and "error_code" in body:
                return f"error_code={body.get('error_code')}"
            return f"http_status={resp.status_code}, body={str(body)[:160]}"
        except Exception as exc:  # pragma: no cover
            return f"diagnose_failed={exc}"

    def _ensure_connected(self) -> None:
        if self._backend == "python-kasa":
            return
        if self._plug is None:
            self.connect()

    def _retry(self, action_name: str, retries: int, fn) -> Any:
        last_error = None
        for attempt in range(1, retries + 1):
            try:
                self._ensure_connected()
                self.last_attempts = attempt
                return fn()
            except Exception as exc:  # pragma: no cover
                last_error = exc
                if self._backend != "python-kasa":
                    self._plug = None
                time.sleep(0.5)
        raise RuntimeError(f"{action_name} failed after {retries} retries: {last_error}")

    def turn_on(self, retries: int = 3) -> int:
        if self._backend == "python-kasa":
            self._retry("turn_on", retries, lambda: self._run_async(self._kasa_turn_on()))
        else:
            self._retry("turn_on", retries, lambda: self._plug.turnOn())
        return self.last_attempts

    def turn_off(self, retries: int = 3) -> int:
        if self._backend == "python-kasa":
            self._retry("turn_off", retries, lambda: self._run_async(self._kasa_turn_off()))
        else:
            self._retry("turn_off", retries, lambda: self._plug.turnOff())
        return self.last_attempts

    def device_on(self, retries: int = 3) -> bool:
        if self._backend == "python-kasa":
            return bool(self._retry("device_on", retries, lambda: self._run_async(self._kasa_device_on())))
        info = self._retry("getDeviceInfo", retries, lambda: self._plug.getDeviceInfo())
        return bool(info.get("result", {}).get("device_on", False))

    def current_power_watt(self, retries: int = 3) -> float | None:
        if self._backend == "python-kasa":
            value = self._retry("current_power", retries, lambda: self._run_async(self._kasa_current_power_watt()))
            return None if value is None else float(value)
        usage = self._retry("getEnergyUsage", retries, lambda: self._plug.getEnergyUsage())
        result = usage.get("result", {})
        for key in ["current_power", "current_power_w", "power"]:
            if key in result:
                value = result.get(key)
                if value is None:
                    return None
                if key == "current_power":
                    return float(value) / 1000.0
                return float(value)
        return None

    def disconnect(self) -> None:
        if self._backend == "python-kasa":
            return
        if self._plug is not None:
            try:
                self._plug.session.close()
            except Exception:
                pass
            self._plug = None
