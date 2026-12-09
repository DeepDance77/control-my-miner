"""HTTP-Client fuer Miner mit AxeOS-Schnittstelle (ESP-Miner: Bitaxe; NerdQAxe-Firmware ist aehnlich aufgebaut).

Die Schnittstelle hat kein Passwort. ControlMyMiner spricht sie nur vom Server aus an, nie aus dem Browser
(AxeOS prueft seit 2.5.0 die Herkunft von Browser-Anfragen).

Grundregel beim Schreiben: Es werden nur Felder geschickt, die der Miner in /api/system/info selbst meldet
(Ausnahme: Pool-Passwoerter, die AxeOS nie zuruecksendet). So schreibt ControlMyMiner keine Felder, die eine
Firmware-Version nicht kennt.

Quellen der Feldnamen: oeffentliche AxeOS-API-Beschreibungen (siehe docs/miner-api.md). An echten Geraeten des
Projekts noch NICHT gemessen.
"""
from __future__ import annotations

import ipaddress
import json
import re
import socket
import urllib.error
import urllib.request
from typing import Any

POOL_FIELDS = {
    "main": {"url": "stratumURL", "port": "stratumPort", "user": "stratumUser", "password": "stratumPassword", "tls": "stratumTLS"},
    "fallback": {"url": "fallbackStratumURL", "port": "fallbackStratumPort", "user": "fallbackStratumUser",
                 "password": "fallbackStratumPassword", "tls": "fallbackStratumTLS"},
}
# Felder, die beim Wiederherstellen eines Setups zurueckgeschrieben werden duerfen (nur wenn im Setup vorhanden).
RESTORABLE = (
    "stratumURL", "stratumPort", "stratumUser", "fallbackStratumURL", "fallbackStratumPort", "fallbackStratumUser",
    "stratumTLS", "fallbackStratumTLS", "frequency", "coreVoltage", "autofanspeed", "fanspeed", "temptarget",
    "minFanSpeed", "flipscreen", "invertscreen", "autoscreenoff", "displayTimeout", "statsFrequency",
)
# Diese Felder schreiben die Pools um; die Aenderung wirkt erst nach einem Neustart des Miners.
NEEDS_RESTART = {f for side in POOL_FIELDS.values() for f in side.values()}
SECRET_RE = re.compile(r"pass|ssid|secret|token|key$|apikey", re.I)
HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(?::\d{1,5})?$")


class MinerError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def normalize_host(value: str) -> str:
    """IP-Adresse oder Hostname, optional mit Port. Kein Schema, kein Pfad."""
    v = (value or "").strip()
    v = re.sub(r"^https?://", "", v, flags=re.I).rstrip("/")
    if not HOST_RE.match(v):
        raise MinerError("bad_host", "enter an IP address or host name, e.g. 192.168.1.50")
    return v.lower()


def strip_secrets(info: dict) -> dict:
    """Entfernt alles, was nach Zugangsdaten aussieht (WLAN-Name/-Passwort, Pool-Passwoerter)."""
    return {k: v for k, v in info.items() if not SECRET_RE.search(k)}


def looks_like_axeos(info: Any) -> bool:
    return isinstance(info, dict) and ("ASICModel" in info or "asicModel" in info) and "hashRate" in info


class AxeOSClient:
    def __init__(self, timeout: float = 5.0):
        self.timeout = timeout

    def _request(self, host: str, method: str, path: str, body: dict | None = None, timeout: float | None = None) -> Any:
        url = f"http://{host}{path}"
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, method=method, headers={"Accept": "application/json"})
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as res:  # noqa: S310 (nur http im Heimnetz)
                raw = res.read(1024 * 1024)
        except urllib.error.HTTPError as exc:
            raise MinerError("http_error", f"miner answered HTTP {exc.code}") from None
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise MinerError("unreachable", f"miner not reachable ({reason})") from None
        if not raw.strip():
            return None
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            return raw.decode("utf-8", "replace")[:200]

    def info(self, host: str, timeout: float | None = None) -> dict:
        data = self._request(host, "GET", "/api/system/info", timeout=timeout)
        if not looks_like_axeos(data):
            raise MinerError("not_axeos", "this device does not answer like an AxeOS miner")
        return data

    def patch(self, host: str, changes: dict) -> None:
        if changes:
            self._request(host, "PATCH", "/api/system", changes)

    def restart(self, host: str) -> None:
        try:
            self._request(host, "POST", "/api/system/restart", {})
        except MinerError as exc:
            # Manche Firmware trennt die Verbindung schon waehrend der Antwort.
            if exc.code != "unreachable":
                raise


def pool_changes(info: dict, side: str, pool: dict | None) -> dict:
    """Felder, die einen Pool (oder "kein Fallback") auf eine Seite schreiben. Nur Felder, die der Miner kennt."""
    f = POOL_FIELDS[side]
    if f["url"] not in info:
        raise MinerError("unsupported", f"this miner has no {side} pool setting")
    if pool is None:
        out = {f["url"]: "", f["user"]: ""}
        return {k: v for k, v in out.items() if k in info}
    out: dict[str, Any] = {f["url"]: pool["url"], f["port"]: int(pool["port"]), f["user"]: pool["user"]}
    if pool.get("password"):
        out[f["password"]] = pool["password"]
    if f["tls"] in info:
        out[f["tls"]] = 1 if pool.get("tls") else 0
    elif pool.get("tls"):
        raise MinerError("unsupported", "this miner firmware does not offer TLS for pools")
    return {k: v for k, v in out.items() if k in info or k == f["password"]}


def diff(before: dict, after: dict) -> dict:
    """{feld: [vorher, nachher]} fuer alle Felder mit unterschiedlichem Wert."""
    keys = sorted(set(before) | set(after))
    return {k: [before.get(k), after.get(k)] for k in keys if before.get(k) != after.get(k)}


def hosts_in(cidr: str, limit: int = 1024) -> list[str]:
    try:
        net = ipaddress.ip_network(cidr.strip(), strict=False)
    except ValueError:
        raise MinerError("bad_cidr", "enter a network like 192.168.1.0/24") from None
    if net.version != 4 or not net.is_private:
        raise MinerError("bad_cidr", "only private IPv4 home networks can be scanned")
    if net.num_addresses > limit:
        raise MinerError("bad_cidr", f"network too large (max {limit} addresses, e.g. /24)")
    return [str(h) for h in net.hosts()]
