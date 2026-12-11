"""HTTP-Client fuer Miner mit AxeOS-Schnittstelle und die Regeln, wie jede Firmware Einstellungen annimmt.

Die Schnittstelle hat kein Passwort. ControlMyMiner spricht sie nur vom Server aus an, nie aus dem Browser.

Drei Firmware-Profile (aus dem Quellcode und echten Ausgaben der Projekt-Geraete, siehe docs/miner-api.md):

* ``esp-pools``  ESP-Miner ab 2.15 (Bitaxe, gemessen: Gamma 601 mit v2.15.4-LAN). Pools stehen im Array ``pools``
  mit ``id``; welcher Eintrag Haupt- und Fallback-Pool ist, sagen ``primaryPoolIndex``/``secondaryPoolIndex``.
  Ein geschriebener Pool-Eintrag wird KOMPLETT ersetzt (fehlende Felder = Standardwert), deshalb schicken wir den
  bisherigen Eintrag mit unseren Aenderungen. ``stratumPassword: "*****"`` behaelt das alte Passwort.
  Die Pruefung ist alles-oder-nichts: ein falsches Feld, und nichts wird gespeichert.
* ``nerdqaxe``   NerdQAxe-Firmware (shufps, gemessen: NerdQAxe++ mit v1.1.2). Flache Pool-Felder; Ja/Nein-Felder
  muessen echte JSON-Booleans sein, sonst werden sie still ignoriert. Pool-Aenderungen wirken sofort (Neuverbindung),
  nur der Wechsel zwischen Failover und Dual-Pool braucht einen Neustart. Dual-Pool ueber PATCH /api/v2/settings.
* ``flat``       aeltere ESP-Miner (< 2.15) mit flachen Feldern. Nicht an einem Geraet gemessen.

Grundregel beim Schreiben: nur Felder, die der Miner selbst meldet (Ausnahme: Passwoerter, die er nie zurueckgibt).
"""
from __future__ import annotations

import copy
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
POOL_FLAT_KEYS = {f for side in POOL_FIELDS.values() for f in side.values()}
# Pool-Felder eines Eintrags im ESP-Miner-Array, die wir vergleichen/anzeigen.
ENTRY_KEYS = ("stratumURL", "stratumPort", "stratumUser", "stratumTLS")
KEEP_PASSWORD = "*****"

# Felder, die ein Setup zurueckschreiben darf (nur wenn im Setup UND im Miner vorhanden).
RESTORABLE = (
    "stratumURL", "stratumPort", "stratumUser", "fallbackStratumURL", "fallbackStratumPort", "fallbackStratumUser",
    "stratumTLS", "fallbackStratumTLS", "frequency", "coreVoltage", "overclockEnabled", "autofanspeed", "manualFanSpeed",
    "minFanSpeed", "temptarget", "pidTargetTemp", "overheat_temp", "flipscreen", "invertscreen", "rotation",
    "autoscreenoff", "displayTimeout", "statsFrequency", "invertfanpolarity", "jobInterval", "stratum_keep",
)
# NerdQAxe: diese Felder nimmt PATCH nur als JSON-Boolean an (ArduinoJson is<bool>()).
NERD_BOOL_FIELDS = {"stratumTLS", "fallbackStratumTLS", "flipscreen", "invertscreen", "autoscreenoff", "invertfanpolarity",
                    "stratumEnonceSubscribe", "fallbackStratumEnonceSubscribe", "stratum_keep"}
SECRET_RE = re.compile(r"pass|^ssid$|secret|token|key$", re.I)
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


def strip_secrets(obj: Any) -> Any:
    """Entfernt (auch verschachtelt) alles, was nach Zugangsdaten aussieht: WLAN-Name, Passwoerter, Schluessel."""
    if isinstance(obj, dict):
        return {k: strip_secrets(v) for k, v in obj.items() if not SECRET_RE.search(str(k))}
    if isinstance(obj, list):
        return [strip_secrets(v) for v in obj]
    return obj


def looks_like_axeos(info: Any) -> bool:
    return isinstance(info, dict) and "ASICModel" in info and "hashRate" in info


def profile_of(info: dict) -> str:
    st = info.get("stratum")
    if isinstance(st, dict) and "poolMode" in st:
        return "nerdqaxe"
    pools = info.get("pools")
    if isinstance(pools, list) and pools and all(isinstance(p, dict) and "id" in p for p in pools):
        return "esp-pools"
    return "flat"


def using_fallback(info: dict) -> bool:
    if "isUsingFallbackStratum" in info:
        return bool(info.get("isUsingFallbackStratum"))
    st = info.get("stratum")
    return bool(st.get("usingFallback")) if isinstance(st, dict) else False


def dual_pool(info: dict) -> dict | None:
    """NerdQAxe: {"mode": 0|1, "active_mode": 0|1, "balance": 0..100}; sonst None."""
    st = info.get("stratum")
    if profile_of(info) != "nerdqaxe" or not isinstance(st, dict):
        return None
    return {"mode": int(st.get("poolMode", 0)), "active_mode": int(st.get("activePoolMode", st.get("poolMode", 0))),
            "balance": int(st.get("poolBalance", 50))}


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
                raw = res.read(2 * 1024 * 1024)
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise MinerError("miner_locked", "the miner refused the change (OTP/2FA active or network not allowed)") from None
            if exc.code == 400:
                raise MinerError("miner_rejected", "the miner rejected the values (HTTP 400)") from None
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

    def patch_v2_settings(self, host: str, changes: dict) -> None:
        """NerdQAxe: speichert poolMode/poolBalance unabhaengig vom gerade laufenden Modus."""
        self._request(host, "PATCH", "/api/v2/settings", changes)

    def restart(self, host: str) -> None:
        try:
            self._request(host, "POST", "/api/system/restart", {})
        except MinerError as exc:
            if exc.code != "unreachable":     # manche Firmware trennt schon waehrend der Antwort
                raise


# ---------------------------------------------------------------- Werte passend zur Firmware
def coerce(info: dict, changes: dict) -> dict:
    """Bringt Werte in den Typ, den die Firmware annimmt (NerdQAxe: Booleans; ganze Zahlen ohne .0)."""
    prof = profile_of(info)
    out: dict[str, Any] = {}
    for k, v in changes.items():
        if prof == "nerdqaxe" and k in NERD_BOOL_FIELDS:
            v = bool(v)
        elif isinstance(v, float) and v.is_integer():
            v = int(v)
        out[k] = v
    return out


def _entry(info: dict, side: str) -> dict:
    idx = int(info.get("primaryPoolIndex" if side == "main" else "secondaryPoolIndex", 0 if side == "main" else 1))
    for p in info.get("pools") or []:
        if isinstance(p, dict) and int(p.get("id", -1)) == idx:
            return p
    raise MinerError("unsupported", f"the miner reports no pool entry {idx}")


def pool_changes(info: dict, side: str, pool: dict | None) -> dict:
    """Aenderungen, die einen Pool (oder None = Fallback leeren) auf eine Seite schreiben, im Format der Firmware."""
    prof = profile_of(info)
    if prof == "esp-pools":
        if pool is None:
            raise MinerError("unsupported", "this firmware cannot leave the fallback pool empty")
        e = copy.deepcopy(_entry(info, side))
        e.update({"stratumURL": pool["url"], "stratumPort": int(pool["port"]), "stratumUser": pool["user"],
                  "stratumPassword": pool.get("password") or KEEP_PASSWORD})
        if "stratumTLS" in e:
            e["stratumTLS"] = 1 if pool.get("tls") else 0
        elif pool.get("tls"):
            raise MinerError("unsupported", "this miner firmware does not offer TLS for pools")
        return {"pools": [e]}
    f = POOL_FIELDS[side]
    if f["url"] not in info:
        raise MinerError("unsupported", f"this miner has no {side} pool setting")
    if pool is None:
        return {k: "" for k in (f["url"], f["user"]) if k in info}
    out: dict[str, Any] = {f["url"]: pool["url"], f["port"]: int(pool["port"]), f["user"]: pool["user"]}
    if pool.get("password"):
        out[f["password"]] = pool["password"]
    if f["tls"] in info:
        out[f["tls"]] = bool(pool.get("tls")) if prof == "nerdqaxe" else (1 if pool.get("tls") else 0)
    elif pool.get("tls"):
        raise MinerError("unsupported", "this miner firmware does not offer TLS for pools")
    return {k: v for k, v in out.items() if k in info or k == f["password"]}


def merge(a: dict, b: dict) -> dict:
    """Fuegt zwei Aenderungen zusammen; Pool-Arrays werden verbunden."""
    out = dict(a)
    for k, v in b.items():
        if k == "pools" and "pools" in out:
            out["pools"] = [*out["pools"], *v]
        else:
            out[k] = v
    return out


def flat_view(d: dict) -> dict:
    """Pool-Arrays als einzelne Felder ("pool0.stratumURL"), ohne Passwoerter. Fuer Pruefen, Protokoll, Vergleich."""
    out = {k: v for k, v in d.items() if k != "pools" and not SECRET_RE.search(k)}
    for p in d.get("pools") or []:
        if isinstance(p, dict) and "id" in p:
            for k in ENTRY_KEYS:
                if k in p:
                    out[f"pool{p['id']}.{k}"] = p[k]
    return out


def needs_restart(info: dict, changes: dict) -> bool:
    """NerdQAxe verbindet Pools sofort neu; ESP-Miner braucht fuer Pools einen Neustart."""
    if profile_of(info) == "nerdqaxe":
        return False
    return "pools" in changes or any(k in POOL_FLAT_KEYS for k in changes)


def restorable(info: dict, data: dict) -> dict:
    """Aenderungen, um ein gesichertes Setup auf diesen Miner zu schreiben (nur Felder, die beide kennen)."""
    prof = profile_of(info)
    keys = [k for k in RESTORABLE if k in data and k in info]
    if prof == "esp-pools":
        keys = [k for k in keys if k not in POOL_FLAT_KEYS]
    changes = {k: data[k] for k in keys}
    if prof == "esp-pools" and isinstance(data.get("pools"), list):
        current = {int(p["id"]): p for p in info.get("pools") or [] if isinstance(p, dict) and "id" in p}
        entries = []
        for p in data["pools"]:
            if isinstance(p, dict) and "id" in p and int(p["id"]) in current:
                e = {k: v for k, v in p.items() if not SECRET_RE.search(k)}
                e["stratumPassword"] = KEEP_PASSWORD           # ohne das setzt ESP-Miner das Passwort auf "x"
                if any(e.get(k) != current[int(p["id"])].get(k) for k in ENTRY_KEYS):
                    entries.append(e)
        if entries:
            changes["pools"] = entries
    return changes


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
