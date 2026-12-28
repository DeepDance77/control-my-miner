"""Fachlogik von ControlMyMiner: Miner verwalten, Pools zuweisen, Setups sichern, Uebertakten mit Schutzgrenzen.

Alle Methoden sind synchron und thread-sicher (Speicher mit Sperre). Fehler fuer den Anwender werfen ApiError.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .addresses import COINS, AddressError, check_stratum_user, with_worker
from .axeos import (POOL_FIELDS, RESTORABLE, AxeOSClient, MinerError, coerce, diff, dual_pool, flat_view, hosts_in, merge,
                    needs_restart, normalize_host, pool_changes, profile_of, restorable, strip_secrets, using_fallback)
from . import autotune as at
from . import disclaimer
from .store import Store

log = logging.getLogger("cmm")
VERSION = "0.3.10"

# Vorschlaege fuer Schutzgrenzen je ASIC-Typ. ANNAHMEN; pro Miner anpassbar. Laeuft der Miner beim Hinzufuegen schon
# hoeher, gilt sein Wert als Grenze (sonst koennte man die eigene Einstellung nicht mehr anfassen).
LIMIT_DEFAULTS: dict[str, dict[str, float]] = {
    "BM1370": {"max_frequency": 625, "max_core_voltage": 1200},
    "BM1368": {"max_frequency": 575, "max_core_voltage": 1250},
    "BM1366": {"max_frequency": 575, "max_core_voltage": 1250},
    "BM1397": {"max_frequency": 525, "max_core_voltage": 1400},
}
BASE_LIMITS = {"max_frequency": 550, "max_core_voltage": 1200, "max_temp": 68, "max_vr_temp": 85}
POWER_PER_ASIC = 25.0
LIMIT_RANGES = {"max_frequency": (100, 1500), "max_core_voltage": (800, 1600), "max_temp": (40, 90),
                "max_vr_temp": (40, 110), "max_power": (1, 500)}
MIN_FREQUENCY, MIN_CORE_VOLTAGE = 100, 800
GUARD_STRIKES = 2          # so oft hintereinander ueber der Grenze, dann wird zurueckgesetzt
# Fuer "nur Einstellungen vergleichen": Felder, die sich im Betrieb staendig aendern, bleiben weg.
COMPARE_KEYS = set(RESTORABLE) | {"ASICModel", "asicCount", "boardVersion", "version", "hostname", "overclockEnabled",
                                  "smallCoreCount", "deviceModel", "primaryPoolIndex", "secondaryPoolIndex", "poolMode", "poolBalance"}


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, details: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details

    def to_dict(self) -> dict:
        d: dict[str, Any] = {"error": self.code, "message": self.message}
        if self.details:
            d["details"] = self.details
        return d


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def same(a: Any, b: Any) -> bool:
    """Gleicher Wert, auch wenn der Miner 525.0 statt 525, 0 statt false oder "1" statt 1 meldet."""
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(_num(a) if not isinstance(a, bool) else a) == bool(_num(b) if not isinstance(b, bool) else b)
    fa, fb = _num(a), _num(b)
    if fa is not None and fb is not None:
        return fa == fb
    return str(a if a is not None else "") == str(b if b is not None else "")


def _int(v: Any, name: str, lo: int, hi: int) -> int:
    try:
        i = int(v)
    except (TypeError, ValueError):
        raise ApiError(400, "invalid", f"{name} must be a whole number", {name: "number"}) from None
    if not lo <= i <= hi:
        raise ApiError(400, "invalid", f"{name} must be between {lo} and {hi}", {name: f"{lo}-{hi}"})
    return i


def baseline_of(info: dict) -> dict:
    return {k: info[k] for k in ("frequency", "coreVoltage", "defaultFrequency", "defaultCoreVoltage") if _num(info.get(k))}


def default_limits(info: dict | None, baseline: dict | None = None) -> dict:
    """Vorschlaege fuer die Schutzgrenzen. baseline = Takt und Spannung beim Hinzufuegen (sonst die aktuellen Werte)."""
    info = info or {}
    ref = baseline or baseline_of(info)
    lim = dict(BASE_LIMITS)
    lim.update(LIMIT_DEFAULTS.get(str(info.get("ASICModel", "")), {}))
    for key, fields in (("max_frequency", ("frequency", "defaultFrequency")), ("max_core_voltage", ("coreVoltage", "defaultCoreVoltage"))):
        vals = [v for v in (_num(ref.get(f)) for f in fields) if v]
        lim[key] = max([lim[key], *vals])
    device_max = _num(info.get("maxPower"))              # die Firmware nennt selbst eine Hoechstleistung
    count = _num(info.get("asicCount")) or 1
    lim["max_power"] = device_max if device_max else round(POWER_PER_ASIC * max(1, count), 1)
    return lim


def parse_pool_url(url: str, port: Any) -> tuple[str, int]:
    """Nimmt "stratum+tcp://host:port", "host:port" oder "host" an. AxeOS erwartet nur den Hostnamen."""
    u = (url or "").strip()
    u = re.sub(r"^stratum\+(tcp|ssl|tls)://", "", u, flags=re.I)
    u = re.sub(r"^[a-z]+://", "", u, flags=re.I).rstrip("/")
    m = re.match(r"^(.*?):(\d{1,5})$", u)
    if m and not port:
        u, port = m.group(1), m.group(2)
    elif m:
        u = m.group(1)
    if not re.match(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$", u):
        raise ApiError(400, "invalid", "pool address must be a host name or IP address", {"url": "host"})
    return u, _int(port, "port", 1, 65535)


class Service:
    def __init__(self, store: Store, client: AxeOSClient | None = None, *, autotune_clock: Any = None, autotune_scale: float = 1.0):
        self.store = store
        self.client = client or AxeOSClient()
        self.autotune = at.AutoTuner(self, clock=autotune_clock, time_scale=autotune_scale)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._miner_locks: dict[int, threading.Lock] = {}
        self._locks_lock = threading.Lock()

    # ------------------------------------------------------------------ Hintergrund
    @property
    def poll_seconds(self) -> int:
        return int(self.store.settings().get("poll_seconds", 10))

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="poller", daemon=True)
        self._thread.start()
        self.autotune.recover()                 # Laeufe, die beim letzten Beenden noch aktiv waren, zuruecksetzen
        self.autotune.start_watch_loop()

    def stop(self) -> None:
        self._stop.set()
        self.autotune.shutdown()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_all()
            except Exception:  # noqa: BLE001
                log.exception("poll failed")
            self._stop.wait(self.poll_seconds)

    def _lock(self, mid: int) -> threading.Lock:
        with self._locks_lock:
            return self._miner_locks.setdefault(mid, threading.Lock())

    def poll_all(self) -> None:
        miners = self.store.miners()
        if not miners:
            return
        with ThreadPoolExecutor(max_workers=min(16, len(miners))) as ex:
            list(ex.map(lambda m: self._poll_one(m["id"]), miners))

    def _poll_one(self, mid: int) -> dict | None:
        with self._lock(mid):
            m = self.store.miner(mid)
            if m is None:
                return None
            try:
                info = self.client.info(m["host"])
            except MinerError as exc:
                self.store.update_miner(mid, last_error=str(exc))
                return None
            extra = {} if m.get("baseline") else {"baseline": baseline_of(info)}
            self.store.update_miner(mid, info=strip_secrets(info), last_seen=time.time(), last_error=None, **extra)
            m = self.store.miner(mid)
            assert m is not None
            self._guard(m, info)
            return info

    # ------------------------------------------------------------------ Schutzgrenzen
    def limits_of(self, m: dict) -> dict:
        lim = default_limits(m.get("info"), m.get("baseline"))
        lim.update({k: v for k, v in (m.get("limits") or {}).items() if v is not None})
        return lim

    @staticmethod
    def violations(info: dict, lim: dict) -> list[str]:
        out = []
        for key, limit in (("temp", "max_temp"), ("vrTemp", "max_vr_temp"), ("power", "max_power")):
            v = _num(info.get(key))
            if v is not None and v > 0 and v > lim[limit]:
                out.append(f"{key} {v:g} > {lim[limit]:g}")
        return out

    def _guard(self, m: dict, info: dict) -> None:
        """Nur aktiv, solange eigene Abstimmungswerte gesetzt sind (Sicherung vorhanden)."""
        if not m.get("tuning_backup"):
            return
        bad = self.violations(info, self.limits_of(m))
        if not bad:
            if m["guard_hits"]:
                self.store.update_miner(m["id"], guard_hits=0)
            return
        hits = m["guard_hits"] + 1
        if hits < GUARD_STRIKES:
            self.store.update_miner(m["id"], guard_hits=hits)
            return
        backup = m["tuning_backup"]
        try:
            self.client.patch(m["host"], backup)
            self.store.update_miner(m["id"], tuning_backup=None, guard_hits=0)
            self.store.log(m, "guard_reset", True, {"reason": bad, "restored": backup})
            log.warning("%s: limits exceeded (%s), tuning reset", m["name"], ", ".join(bad))
        except MinerError as exc:
            self.store.update_miner(m["id"], guard_hits=hits)
            self.store.log(m, "guard_reset", False, {"reason": bad, "error": str(exc)})

    # ------------------------------------------------------------------ Lesen
    def _idle(self, m: dict) -> None:
        if self.autotune.is_busy(m["id"]):
            raise ApiError(409, "autotune_running", "Auto-Tune is running on this miner; cancel it first")

    def _require(self, mid: Any) -> dict:
        m = self.store.miner(_int(mid, "id", 1, 2**31))
        if m is None:
            raise ApiError(404, "not_found", "miner not found")
        return m

    def _pool_label(self, url: Any, port: Any) -> str | None:
        for p in self.store.pools():
            if p["url"].lower() == str(url or "").lower() and int(p["port"]) == int(_num(port) or 0):
                return p["name"]
        return None

    def summary(self, m: dict) -> dict:
        info = m.get("info") or {}
        online = bool(m.get("last_seen")) and not m.get("last_error") and time.time() - m["last_seen"] < 3 * self.poll_seconds + 15
        hr = _num(info.get("hashRate"))
        power = _num(info.get("power"))
        fallback = using_fallback(info)
        side = POOL_FIELDS["fallback" if fallback else "main"]
        url, port = info.get(side["url"]), info.get(side["port"])
        lim = self.limits_of(m)
        return {
            "id": m["id"], "name": m["name"], "host": m["host"], "online": online, "last_seen": m.get("last_seen"),
            "error": m.get("last_error"), "hashrate_ghs": hr, "temp": _num(info.get("temp")), "vr_temp": _num(info.get("vrTemp")),
            "power": power, "efficiency_jth": round(power / (hr / 1000), 2) if power and hr else None,
            "shares_accepted": info.get("sharesAccepted"), "shares_rejected": info.get("sharesRejected"),
            "best_diff": info.get("bestDiff"), "best_session_diff": info.get("bestSessionDiff"),
            "uptime": info.get("uptimeSeconds"), "frequency": _num(info.get("frequency")),
            "core_voltage": _num(info.get("coreVoltage")), "core_voltage_actual": _num(info.get("coreVoltageActual")),
            "fan_rpm": info.get("fanrpm"), "asic": info.get("ASICModel"), "asic_count": info.get("asicCount"),
            "board": info.get("boardVersion") or info.get("deviceModel"), "firmware": info.get("version"),
            "hostname": info.get("hostname"), "using_fallback": fallback,
            "pool": {"url": url, "port": port, "user": info.get(side["user"]), "name": self._pool_label(url, port)} if url else None,
            "main_pool": {"url": info.get("stratumURL"), "port": info.get("stratumPort"), "user": info.get("stratumUser"),
                          "name": self._pool_label(info.get("stratumURL"), info.get("stratumPort"))} if info.get("stratumURL") else None,
            "fallback_pool": {"url": info.get("fallbackStratumURL"), "port": info.get("fallbackStratumPort"),
                              "user": info.get("fallbackStratumUser"),
                              "name": self._pool_label(info.get("fallbackStratumURL"), info.get("fallbackStratumPort"))}
            if info.get("fallbackStratumURL") else None,
            "has_fallback_setting": "fallbackStratumURL" in info,
            "profile": profile_of(info) if info else None, "can_clear_fallback": profile_of(info) != "esp-pools",
            "pool_change_needs_restart": profile_of(info) != "nerdqaxe", "dual_pool": dual_pool(info) if info else None,
            "found_blocks": info.get("totalFoundBlocks", info.get("blockFound")), "current_a": _num(info.get("currentA")),
            "max_current_a": _num(info.get("maxCurrentA")),
            "overclock_enabled": info.get("overclockEnabled"),
            "tuning_active": bool(m.get("tuning_backup")), "tuning_backup": m.get("tuning_backup"),
            "limits": lim, "custom_limits": m.get("limits") or {}, "default_limits": default_limits(info, m.get("baseline")),
            "violations": self.violations(info, lim) if info else [],
            "autotune": self._autotune_brief(m["id"]),
        }

    def _autotune_brief(self, mid: int) -> dict:
        d = self.autotune.brief(mid)
        w = self.store.watch(mid)
        brief: dict[str, Any] = {"state": d["state"] if d else None, "phase": d["phase"] if d else None, "run_id": d["id"] if d else None,
                                 "progress": at_progress(d) if d else None}
        brief["watch"] = {"enabled": bool(w.get("enabled")), "f_set": w.get("f_set"), "alarm": w.get("alarm")} if w else None
        return brief

    def overview(self) -> dict:
        ms = [self.summary(m) for m in self.store.miners()]
        on = [m for m in ms if m["online"]]
        return {
            "version": VERSION, "miners": ms, "pool_count": len(self.store.pools()),
            "totals": {"miners": len(ms), "online": len(on), "hashrate_ghs": sum(m["hashrate_ghs"] or 0 for m in on),
                       "power": round(sum(m["power"] or 0 for m in on), 1)},
            "poll_seconds": self.poll_seconds, "now": time.time(),
        }

    def miner_detail(self, mid: Any) -> dict:
        m = self._require(mid)
        return {**self.summary(m), "info": m.get("info") or {}}

    # ------------------------------------------------------------------ Miner verwalten
    def add_miner(self, body: Any) -> dict:
        b = body if isinstance(body, dict) else {}
        try:
            host = normalize_host(str(b.get("host", "")))
        except MinerError as exc:
            raise ApiError(400, "invalid", str(exc), {"host": "host"}) from None
        if self.store.miner_by_host(host):
            raise ApiError(409, "exists", "this miner is already in the list")
        try:
            info = self.client.info(host)
        except MinerError as exc:
            raise ApiError(502, exc.code, str(exc)) from None
        name = str(b.get("name") or info.get("hostname") or host).strip()[:60] or host
        mid = self.store.add_miner(host, name, strip_secrets(info), baseline_of(info))
        m = self.store.miner(mid)
        self.store.log(m, "added", True, {"host": host, "asic": info.get("ASICModel"), "firmware": info.get("version")})
        return self.summary(m)  # type: ignore[arg-type]

    def update_miner(self, mid: Any, body: Any) -> dict:
        m = self._require(mid)
        b = body if isinstance(body, dict) else {}
        fields: dict[str, Any] = {}
        if "name" in b:
            name = str(b["name"] or "").strip()[:60]
            if not name:
                raise ApiError(400, "invalid", "name must not be empty", {"name": "required"})
            fields["name"] = name
        if "limits" in b:
            raw = b["limits"] or {}
            if not isinstance(raw, dict):
                raise ApiError(400, "invalid", "limits must be an object")
            lim = {}
            for k, v in raw.items():
                if k not in LIMIT_RANGES:
                    raise ApiError(400, "invalid", f"unknown limit {k}")
                if v is None or v == "":
                    continue
                lo, hi = LIMIT_RANGES[k]
                f = _num(v)
                if f is None or not lo <= f <= hi:
                    raise ApiError(400, "invalid", f"{k} must be between {lo} and {hi}", {k: f"{lo}-{hi}"})
                lim[k] = f
            fields["limits"] = lim or None
        self.store.update_miner(m["id"], **fields)
        if fields:
            self.store.log(m, "edited", True, {k: v for k, v in fields.items()})
        return self.summary(self.store.miner(m["id"]))  # type: ignore[arg-type]

    def delete_miner(self, mid: Any) -> dict:
        m = self._require(mid)
        self._idle(m)
        self.store.delete_miner(m["id"])
        self.store.log(m, "removed", True, {"host": m["host"]})
        return {"ok": True}

    def refresh(self, mid: Any) -> dict:
        m = self._require(mid)
        self._poll_one(m["id"])
        return self.miner_detail(m["id"])

    def restart(self, mid: Any) -> dict:
        m = self._require(mid)
        self._idle(m)
        try:
            self.client.restart(m["host"])
        except MinerError as exc:
            self.store.log(m, "restart", False, {"error": str(exc)})
            raise ApiError(502, exc.code, str(exc)) from None
        self.store.log(m, "restart", True)
        return {"ok": True}

    # ------------------------------------------------------------------ Schreiben mit Kontrolle
    def _write(self, m: dict, changes: dict, action: str, restart: bool, extra: dict | None = None, *,
               v2: bool = False, force_restart: bool = False) -> dict:
        """PATCH, danach neu lesen und pruefen, ob der Miner die Werte uebernommen hat. Ergebnis kommt ins Protokoll."""
        with self._lock(m["id"]):
            try:
                before = self.client.info(m["host"])
                changes = coerce(before, changes)
                if v2:
                    self.client.patch_v2_settings(m["host"], changes)
                else:
                    self.client.patch(m["host"], changes)
                after = self.client.info(m["host"])
            except MinerError as exc:
                self.store.log(m, action, False, {"error": str(exc), **(extra or {})})
                raise ApiError(502, exc.code, str(exc)) from None
            want, fb, fa = flat_view(changes), flat_view(before), flat_view(after)
            if v2:                                   # NerdQAxe meldet poolMode/poolBalance im Objekt "stratum"
                st_b, st_a = before.get("stratum") or {}, after.get("stratum") or {}
                fb.update({k: st_b.get(k) for k in want})
                fa.update({k: st_a.get(k) for k in want})
            missing = {k: [v, fa.get(k)] for k, v in want.items() if k in fa and not same(fa.get(k), v)}
            self.store.update_miner(m["id"], info=strip_secrets(after), last_seen=time.time(), last_error=None)
            changed = {k: d for k, d in diff({k: fb.get(k) for k in want}, {k: fa.get(k) for k in want}).items() if not same(*d)}
            restarted = False
            restart_required = force_restart or needs_restart(before, changes)
            if restart and restart_required and not missing:
                try:
                    self.client.restart(m["host"])
                    restarted = True
                except MinerError as exc:
                    self.store.log(m, "restart", False, {"error": str(exc)})
            ok = not missing
            self.store.log(m, action, ok, {"changed": changed, "not_applied": missing, "restarted": restarted, **(extra or {})})
            return {"ok": ok, "changed": changed, "not_applied": missing, "restarted": restarted,
                    "restart_needed": restart_required and not restarted}

    # ------------------------------------------------------------------ Pools
    def coins(self) -> list[dict]:
        return [{"code": c.code, "name": c.name, "checked": c.checked, "default_port": c.default_port, "default_name": c.default_name,
                 "can_fetch_address": c.dashboard_port is not None}
                for c in COINS.values()]

    def pool_address(self, query: dict) -> dict:
        """Holt die Auszahladresse aus dem Dashboard unserer eigenen Pool-App (GET /api/payout), damit sie nicht abgetippt wird."""
        coin = COINS.get(str(query.get("coin", "")).upper())
        if coin is None or coin.dashboard_port is None:
            raise ApiError(400, "unsupported", "address lookup only works for our own pool apps", {"coin": "unsupported"})
        try:
            host = normalize_host(str(query.get("host", "")))
        except MinerError as exc:
            raise ApiError(400, "invalid", str(exc), {"url": "host"}) from None
        host = host.rsplit(":", 1)[0] if re.search(r":\d+$", host) else host
        try:
            data = self.client._request(f"{host}:{coin.dashboard_port}", "GET", "/api/payout", timeout=4)
        except MinerError as exc:
            raise ApiError(502, "pool_unreachable", f"{coin.default_name} did not answer at {host}:{coin.dashboard_port}: {exc}") from None
        addr = data.get("address") if isinstance(data, dict) else None
        if not addr or not isinstance(addr, str):
            raise ApiError(409, "no_address", f"{coin.default_name} has no payout address yet; enter it there first")
        try:
            check_stratum_user(coin.code, addr)
        except AddressError as exc:
            raise ApiError(409, "bad_address", f"the address stored in {coin.default_name} does not fit {coin.name}: {exc}") from None
        return {"address": addr, "source": f"{host}:{coin.dashboard_port}", "name": coin.default_name}

    @staticmethod
    def _public_pool(p: dict) -> dict:
        return {**{k: v for k, v in p.items() if k != "password"}, "tls": bool(p["tls"]), "password_set": bool(p["password"])}

    def pools(self) -> list[dict]:
        return [self._public_pool(p) for p in self.store.pools()]

    def _clean_pool(self, b: Any, old: dict | None = None) -> dict:
        b = b if isinstance(b, dict) else {}
        coin = str(b.get("coin", "")).upper()
        if coin not in COINS:
            raise ApiError(400, "invalid", "unknown coin", {"coin": "unknown"})
        known = COINS[coin]
        name = str(b.get("name", "")).strip()[:60] or known.default_name or ""   # bei eigenen Coins ergaenzt sich der Name selbst
        if not name:
            raise ApiError(400, "invalid", "name is required", {"name": "required"})
        port_in = b.get("port")
        if port_in in (None, "") and known.default_port and not re.search(r":\d{1,5}/?$", str(b.get("url", "")).strip()):
            port_in = known.default_port
        url, port = parse_pool_url(str(b.get("url", "")), port_in)
        user = str(b.get("user", "")).strip()
        if len(user) > 128:
            raise ApiError(400, "invalid", "user name too long", {"user": "max 128"})
        try:
            check_stratum_user(coin, user)
        except AddressError as exc:
            raise ApiError(400, "bad_address", f"payout address does not fit {COINS[coin].name}: {exc}", {"user": str(exc)}) from None
        pw = b.get("password")
        password = (old or {}).get("password", "x") if pw is None else str(pw)
        if len(password) > 64:
            raise ApiError(400, "invalid", "password too long", {"password": "max 64"})
        return {"name": name, "coin": coin, "url": url, "port": port, "user": user, "password": password, "tls": bool(b.get("tls"))}

    def create_pool(self, body: Any) -> dict:
        pid = self.store.save_pool(self._clean_pool(body))
        self.store.log(None, "pool_created", True, {"pool": self._public_pool(self.store.pool(pid))})  # type: ignore[arg-type]
        return self._public_pool(self.store.pool(pid))  # type: ignore[arg-type]

    def update_pool(self, pid: Any, body: Any) -> dict:
        old = self.store.pool(_int(pid, "id", 1, 2**31))
        if not old:
            raise ApiError(404, "not_found", "pool not found")
        self.store.save_pool(self._clean_pool(body, old), old["id"])
        new = self.store.pool(old["id"])
        self.store.log(None, "pool_edited", True, {"pool": self._public_pool(new)})  # type: ignore[arg-type]
        return self._public_pool(new)  # type: ignore[arg-type]

    def delete_pool(self, pid: Any) -> dict:
        old = self.store.pool(_int(pid, "id", 1, 2**31))
        if not old:
            raise ApiError(404, "not_found", "pool not found")
        self.store.delete_pool(old["id"])
        self.store.log(None, "pool_deleted", True, {"pool": self._public_pool(old)})
        return {"ok": True}

    def assign_pools(self, body: Any) -> dict:
        """Hauptpool und Fallback per Knopf, fuer einen oder mehrere Miner.
        fallback_pool_id: Zahl = setzen, 0 = Fallback leeren, null/fehlt = unveraendert."""
        b = body if isinstance(body, dict) else {}
        ids = b.get("miner_ids")
        if not isinstance(ids, list) or not ids:
            raise ApiError(400, "invalid", "choose at least one miner", {"miner_ids": "required"})
        main_id, fb_id = b.get("main_pool_id"), b.get("fallback_pool_id")
        main = self.store.pool(_int(main_id, "main_pool_id", 1, 2**31)) if main_id not in (None, "", 0) else None
        if main_id not in (None, "", 0) and not main:
            raise ApiError(404, "not_found", "main pool not found")
        fallback: dict | None = None
        if fb_id not in (None, "", 0):
            fallback = self.store.pool(_int(fb_id, "fallback_pool_id", 1, 2**31))
            if not fallback:
                raise ApiError(404, "not_found", "fallback pool not found")
        if main is None and fb_id in (None, ""):
            raise ApiError(400, "invalid", "choose a main pool or a fallback pool")
        if main and fallback and main["id"] == fallback["id"]:
            raise ApiError(400, "invalid", "main pool and fallback must differ")
        restart = bool(b.get("restart", True))
        results = []
        for mid in ids:
            m = self._require(mid)
            if self.autotune.is_busy(m["id"]):
                results.append({"miner_id": m["id"], "name": m["name"], "ok": False, "error": "Auto-Tune is running on this miner"})
                continue
            try:
                info = self.client.info(m["host"])        # frisch und vollstaendig (gespeicherte Werte sind ohne Geheimnisse)
                changes: dict = {}
                if main:   # ohne ".worker" im Pool-Benutzer wird der Miner-Name als Worker angehaengt
                    changes = merge(changes, pool_changes(info, "main", {**main, "user": with_worker(main["user"], m["name"])}))
                if fb_id not in (None, ""):
                    fb_eff = {**fallback, "user": with_worker(fallback["user"], m["name"])} if fallback else None
                    changes = merge(changes, pool_changes(info, "fallback", fb_eff))
                res = self._write(m, changes, "pools", restart,
                                  {"main": main["name"] if main else None,
                                   "fallback": (fallback["name"] if fallback else "-") if fb_id not in (None, "") else None})
                results.append({"miner_id": m["id"], "name": m["name"], **res})
            except (ApiError, MinerError) as exc:
                results.append({"miner_id": m["id"], "name": m["name"], "ok": False, "error": str(exc)})
        return {"results": results}

    # ------------------------------------------------------------------ Uebertakten
    def set_tuning(self, mid: Any, body: Any) -> dict:
        m = self._require(mid)
        self._idle(m)
        b = body if isinstance(body, dict) else {}
        lim = self.limits_of(m)
        freq = _int(b.get("frequency"), "frequency", MIN_FREQUENCY, int(lim["max_frequency"]))
        volt = _int(b.get("core_voltage"), "core_voltage", MIN_CORE_VOLTAGE, int(lim["max_core_voltage"]))
        try:
            info = self.client.info(m["host"])
        except MinerError as exc:
            raise ApiError(502, exc.code, str(exc)) from None
        if "frequency" not in info or "coreVoltage" not in info:
            raise ApiError(400, "unsupported", "this miner does not report frequency and core voltage")
        bad = self.violations(info, lim)
        lowering = freq <= (_num(info.get("frequency")) or 0) and volt <= (_num(info.get("coreVoltage")) or 0)
        if bad and not lowering:
            raise ApiError(409, "over_limit", "miner is already above a safety limit: " + ", ".join(bad) + " (only lowering is allowed)")
        changes: dict[str, Any] = {k: v for k, v in (("frequency", freq), ("coreVoltage", volt)) if not same(info.get(k), v)}
        if "overclockEnabled" in info and not info.get("overclockEnabled"):
            if not b.get("enable_overclock"):
                raise ApiError(409, "overclock_disabled", "overclocking is switched off in the miner; confirm to switch it on")
            changes["overclockEnabled"] = 1
        if not m.get("tuning_backup"):
            backup = {k: info[k] for k in ("frequency", "coreVoltage", "overclockEnabled") if k in info}
            self.store.update_miner(m["id"], tuning_backup=backup, guard_hits=0)
        res = self._write(self.store.miner(m["id"]), changes, "tuning", False)  # type: ignore[arg-type]
        return res

    def reset_tuning(self, mid: Any) -> dict:
        m = self._require(mid)
        self._idle(m)
        backup = m.get("tuning_backup")
        if not backup:
            raise ApiError(409, "no_backup", "there are no saved original values for this miner")
        res = self._write(m, backup, "tuning_reset", False)
        if res["ok"]:
            self.store.update_miner(m["id"], tuning_backup=None, guard_hits=0)
        return res

    # ------------------------------------------------------------------ Setups
    def snapshots(self, query: dict) -> list[dict]:
        mid = query.get("miner_id")
        return self.store.snapshots(_int(mid, "miner_id", 1, 2**31) if mid else None)

    def take_snapshot(self, mid: Any, body: Any) -> dict:
        m = self._require(mid)
        b = body if isinstance(body, dict) else {}
        try:
            info = self.client.info(m["host"])
        except MinerError as exc:
            raise ApiError(502, exc.code, str(exc)) from None
        name = str(b.get("name") or time.strftime("Setup %Y-%m-%d %H:%M")).strip()[:80]
        sid = self.store.add_snapshot(m["id"], m["name"], name, strip_secrets(info))
        self.store.log(m, "snapshot", True, {"snapshot": name})
        return {k: v for k, v in self.store.snapshot(sid).items() if k != "data"}  # type: ignore[union-attr]

    def snapshot(self, sid: Any) -> dict:
        s = self.store.snapshot(_int(sid, "id", 1, 2**31))
        if not s:
            raise ApiError(404, "not_found", "setup not found")
        return s

    def delete_snapshot(self, sid: Any) -> dict:
        s = self.snapshot(sid)
        self.store.delete_snapshot(s["id"])
        return {"ok": True}

    def restore_snapshot(self, sid: Any, body: Any) -> dict:
        s = self.snapshot(sid)
        b = body if isinstance(body, dict) else {}
        target = self._require(b.get("miner_id") or s["miner_id"])
        self._idle(target)
        try:
            info = self.client.info(target["host"])
        except MinerError as exc:
            raise ApiError(502, exc.code, str(exc)) from None
        if target["id"] != s["miner_id"] and str(info.get("ASICModel")) != str(s["data"].get("ASICModel")):
            raise ApiError(409, "different_model", "this setup comes from a miner with a different ASIC")
        lim = self.limits_of(target)
        wanted = restorable(info, s["data"])
        changes = {k: v for k, v in wanted.items() if k == "pools" or not same(info[k], v)}
        if _num(changes.get("frequency", 0)) and _num(changes["frequency"]) > lim["max_frequency"]:  # type: ignore[operator]
            raise ApiError(409, "over_limit", "setup frequency is above this miner's limit")
        if _num(changes.get("coreVoltage", 0)) and _num(changes["coreVoltage"]) > lim["max_core_voltage"]:  # type: ignore[operator]
            raise ApiError(409, "over_limit", "setup core voltage is above this miner's limit")
        if not changes:
            return {"ok": True, "changed": {}, "not_applied": {}, "restarted": False, "restart_needed": False}
        return self._write(target, changes, "restore", bool(b.get("restart", True)), {"snapshot": s["name"]})

    def _ref(self, ref: str) -> tuple[str, dict]:
        kind, _, raw = (ref or "").partition(":")
        if kind == "snap":
            s = self.snapshot(raw)
            return f"{s['miner_name']} · {s['name']}", s["data"]
        if kind == "miner":
            m = self._require(raw)
            return f"{m['name']} · live", m.get("info") or {}
        raise ApiError(400, "invalid", "compare with snap:<id> or miner:<id>")

    def compare(self, query: dict) -> dict:
        la, a = self._ref(query.get("a", ""))
        lb, b = self._ref(query.get("b", ""))
        a, b = self._compare_view(a), self._compare_view(b)
        keys = sorted(set(a) | set(b))
        if query.get("all") != "1":
            keys = [k for k in keys if k in COMPARE_KEYS or k.startswith("pool")]
        rows = [{"key": k, "a": a.get(k), "b": b.get(k), "same": same(a.get(k), b.get(k))} for k in keys]
        return {"a": la, "b": lb, "rows": rows, "differences": sum(1 for r in rows if not r["same"])}

    @staticmethod
    def _compare_view(d: dict) -> dict:
        out = flat_view(d)
        st = d.get("stratum")
        if isinstance(st, dict):
            out.update({k: st[k] for k in ("poolMode", "poolBalance") if k in st})
        return {k: v for k, v in out.items() if not isinstance(v, (dict, list))}

    # ------------------------------------------------------------------ Dual-Pool (NerdQAxe)
    def set_dual_pool(self, mid: Any, body: Any) -> dict:
        """Failover (0) oder Dual-Pool (1) und Aufteilung in Prozent fuer den Hauptpool."""
        m = self._require(mid)
        self._idle(m)
        b = body if isinstance(body, dict) else {}
        mode = _int(b.get("mode"), "mode", 0, 1)
        balance = _int(b.get("balance", 50), "balance", 0, 100)
        try:
            info = self.client.info(m["host"])
        except MinerError as exc:
            raise ApiError(502, exc.code, str(exc)) from None
        cur = dual_pool(info)
        if cur is None:
            raise ApiError(400, "unsupported", "only NerdQAxe firmware offers dual pool mining")
        if mode == 1 and not info.get("fallbackStratumURL"):
            raise ApiError(409, "invalid", "set a second pool (fallback) first; in dual mode it gets the rest of the hashrate")
        changes = {"poolMode": mode, "poolBalance": balance}
        mode_change = mode != cur["active_mode"]
        return self._write(m, changes, "dual_pool", bool(b.get("restart", True)), {"mode": mode, "balance": balance},
                           v2=True, force_restart=mode_change)

    def changes(self, query: dict) -> list[dict]:
        mid = query.get("miner_id")
        return self.store.changes(_int(mid, "miner_id", 1, 2**31) if mid else None, _int(query.get("limit", 200), "limit", 1, 1000))

    # ------------------------------------------------------------------ Suche im Netz
    def suggest_network(self, host: str | None) -> dict:
        h = (host or "").rsplit(":", 1)[0].strip("[]")
        saved = self.store.settings().get("scan_cidr")
        try:
            ip = ipaddress.ip_address(h)
            guess = str(ipaddress.ip_network(f"{ip}/24", strict=False)) if ip.version == 4 and ip.is_private and not ip.is_loopback else None
        except ValueError:
            guess = None
        return {"cidr": saved or guess or "192.168.1.0/24", "guessed": bool(guess and not saved)}

    def scan(self, body: Any) -> dict:
        b = body if isinstance(body, dict) else {}
        try:
            hosts = hosts_in(str(b.get("cidr", "")))
        except MinerError as exc:
            raise ApiError(400, "invalid", str(exc), {"cidr": "network"}) from None
        self.store.set_setting("scan_cidr", str(b.get("cidr")).strip())
        known = {m["host"] for m in self.store.miners()}

        def probe(h: str) -> dict | None:
            try:
                info = self.client.info(h, timeout=1.5)
            except MinerError:
                return None
            return {"host": h, "hostname": info.get("hostname"), "asic": info.get("ASICModel"), "firmware": info.get("version"),
                    "board": info.get("boardVersion") or info.get("deviceModel"), "known": h in known}

        started = time.time()
        with ThreadPoolExecutor(max_workers=64) as ex:
            found = [r for r in ex.map(probe, hosts) if r]
        return {"found": found, "scanned": len(hosts), "seconds": round(time.time() - started, 1)}

    # ------------------------------------------------------------------ Einstellungen
    def get_settings(self) -> dict:
        s = self.store.settings()
        return {"poll_seconds": int(s.get("poll_seconds", 10)), "scan_cidr": s.get("scan_cidr")}

    def update_settings(self, body: Any) -> dict:
        b = body if isinstance(body, dict) else {}
        if "poll_seconds" in b:
            self.store.set_setting("poll_seconds", _int(b["poll_seconds"], "poll_seconds", 5, 300))
        return self.get_settings()

    # ------------------------------------------------------------------ Auto-Tune
    def autotune_info(self) -> dict:
        ack = self.store.settings().get("autotune_ack")
        runs = [self._run_brief(r) for r in self._all_runs()]
        watch = {w["miner_id"]: {k: w.get(k) for k in ("enabled", "f_set", "f_ceiling", "alarm", "blocked_f", "blocked_until", "events")}
                 for w in self.store.watches()}
        return {"text_version": disclaimer.TEXT_VERSION, "accepted": ack if self._ack_valid(ack) else None,
                "disclaimer": disclaimer.TEXTS, "runs": runs, "watch": watch, "goals": list(at.GOALS), "presets": list(at.PRESETS),
                "max_parallel": at.MAX_RUNS_PARALLEL}

    @staticmethod
    def _ack_valid(ack: Any) -> bool:
        return isinstance(ack, dict) and ack.get("text_version") == disclaimer.TEXT_VERSION

    def _all_runs(self) -> list[dict]:
        live = {}
        for m in self.store.miners():
            d = self.autotune.run_data(m["id"])
            if d:
                live[d["id"]] = d
        rows = self.store.runs(limit=40)
        return [live.get(r["id"], r) for r in rows]

    @staticmethod
    def _run_brief(r: dict) -> dict:
        base = r.get("baseline") or {}
        return {"id": r["id"], "miner_id": r["miner_id"], "miner_name": r["miner_name"], "state": r["state"], "phase": r.get("phase"),
                "phase_detail": r.get("phase_detail"), "goal": r.get("goal"), "created_at": r.get("created_at"),
                "started_at": r.get("started_at"), "finished_at": r.get("finished_at"), "progress": at_progress(r),
                "winner": r.get("winner"), "result": r.get("result"), "abort": r.get("abort"), "baseline": base or None,
                "current": r.get("current"), "points": len(r.get("points") or [])}

    def autotune_ack(self, body: Any) -> dict:
        b = body if isinstance(body, dict) else {}
        lang = b.get("lang") if b.get("lang") in disclaimer.TEXTS else "de"
        if not b.get("checkbox"):
            raise ApiError(400, "invalid", "the confirmation box must be ticked", {"checkbox": "required"})
        if not disclaimer.phrase_ok(lang, b.get("phrase")):
            raise ApiError(400, "invalid", f"type {disclaimer.TEXTS[lang]['phrase']} to continue", {"phrase": "mismatch"})
        now = time.time()
        ack = {"ts": now, "iso": time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(now)), "app_version": VERSION,
               "text_version": disclaimer.TEXT_VERSION, "lang": lang, "phrase": disclaimer.TEXTS[lang]["phrase"]}
        self.store.set_setting("autotune_ack", ack)
        self.store.log(None, "autotune_ack", True, ack)
        return {"accepted": ack}

    def _require_ack(self) -> dict:
        ack = self.store.settings().get("autotune_ack")
        if not self._ack_valid(ack):
            raise ApiError(403, "ack_required", "confirm the risk notice before using Auto-Tune")
        return ack

    def _want(self, src: dict) -> dict:
        return {k: src.get(k) for k in ("f_min", "f_max", "v_min", "v_max") if src.get(k) not in (None, "")}

    def _run_power_limit(self, m: dict, want: Any, expert: bool) -> tuple[dict, bool, str | None]:
        """Leistungsgrenze fuer einen Lauf: (Grenzen, muss_gespeichert_werden, Problem).
        Normalmodus: hoechstens die Werksgrenze der Firmware (z. B. 100 W), auch wenn im Miner-Tab mehr gespeichert ist.
        Nur im Expertenmodus darf die Grenze darueber liegen (eingegeben oder die schon gespeicherte eigene Grenze)."""
        lim = self.limits_of(m)
        factory = default_limits(m.get("info"), m.get("baseline"))["max_power"]
        pm = _num(want)
        if pm is not None and pm > factory and not expert:
            return lim, False, "power_needs_expert"
        if pm is None:
            return ({**lim, "max_power": min(lim["max_power"], factory)} if not expert else lim), False, None
        return {**lim, "max_power": pm}, pm > factory and pm != lim["max_power"], None

    def autotune_preview(self, query: dict) -> dict:
        m = self._require(query.get("miner_id"))
        expert = str(query.get("expert", "")).lower() in ("1", "true", "yes")
        try:
            minutes = int(query.get("endurance_minutes") or 30)
        except ValueError:
            minutes = 30
        lim, _save, problem = self._run_power_limit(m, query.get("power_max"), expert)
        out = at.preview(m, lim, expert, self._want(query), str(query.get("preset") or "thorough"), minutes)
        if problem:
            out["problems"].append(problem)
        return out

    def autotune_start(self, body: Any) -> dict:
        b = body if isinstance(body, dict) else {}
        ack = self._require_ack()
        ids = b.get("miner_ids")
        if not isinstance(ids, list) or not ids:
            raise ApiError(400, "invalid", "choose at least one miner", {"miner_ids": "required"})
        lang = b.get("lang") if b.get("lang") in disclaimer.TEXTS else "de"
        if b.get("expert") and not disclaimer.phrase_ok(lang, b.get("expert_phrase"), expert=True):
            raise ApiError(400, "invalid", f"type {disclaimer.TEXTS[lang]['expert_phrase']} to unlock expert mode", {"expert_phrase": "mismatch"})
        try:
            params = at.validate_params(b)
        except ValueError as exc:
            raise ApiError(400, "invalid", str(exc)) from None
        params["lang"] = lang
        results = []
        for raw in ids:
            m = self._require(raw)
            lim, save, problem = self._run_power_limit(m, params.get("power_max"), params["expert"])
            if problem:
                results.append({"miner_id": m["id"], "name": m["name"], "ok": False, "problems": [problem]})
                continue
            if save:
                # wie im Miner-Tab: die hoehere Grenze wird dauerhaft als eigene Schutzgrenze gespeichert, damit Schutzwache und Waechter dieselbe nutzen
                self.update_miner(m["id"], {"limits": {**(m.get("limits") or {}), "max_power": params["power_max"]}})
                m = self._require(raw)
            pv = at.preview(m, lim, params["expert"], self._want(params), params["preset"], params["endurance_minutes"])
            if pv["problems"]:
                results.append({"miner_id": m["id"], "name": m["name"], "ok": False, "problems": pv["problems"]})
                continue
            if pv.get("needs_overclock_enable") and not params["enable_overclock"]:
                results.append({"miner_id": m["id"], "name": m["name"], "ok": False, "problems": ["overclock_disabled"]})
                continue
            if params["goal"] == "watt" and params["watt_limit"] > lim["max_power"]:
                results.append({"miner_id": m["id"], "name": m["name"], "ok": False, "problems": ["watt_limit_above_max_power"]})
                continue
            try:
                run = self.autotune.start(m, dict(params), lim, pv["ranges"], VERSION, ack)
            except RuntimeError as exc:
                results.append({"miner_id": m["id"], "name": m["name"], "ok": False, "problems": [str(exc)]})
                continue
            results.append({"miner_id": m["id"], "name": m["name"], "ok": True, "run_id": run["id"]})
        return {"results": results}

    def autotune_run(self, rid: Any) -> dict:
        r = self._get_run(rid)
        return {**r, "progress_pct": at_progress(r), "choices": at.choices(r)}

    def autotune_apply(self, rid: Any, body: Any) -> dict:
        """Ein anderes Ergebnis eines beendeten Laufs uebernehmen (zur Auswahl: Punkte-Sieger, sparsam, mittel)."""
        b = body if isinstance(body, dict) else {}
        ack = self._require_ack()
        r = self._get_run(rid)
        if r["state"] in at.ACTIVE_STATES:
            raise ApiError(409, "running", "this run is still active")
        key = str(b.get("choice") or "")
        pick = next((c for c in at.choices(r) if c["key"] == key), None)
        if pick is None:
            raise ApiError(400, "invalid", "unknown choice for this run")
        m = self._require(r["miner_id"])
        self._idle(m)
        expert = bool((r.get("params") or {}).get("expert"))
        lim, _save, problem = self._run_power_limit(m, None, expert)
        if problem:
            raise ApiError(400, "invalid", problem)
        params = {**r["params"], "apply_of": r["id"], "choice": key, "apply_f": int(pick["f"]), "apply_v": int(pick["v"]),
                  "settle": min(float(r["params"].get("settle", 90)), 90.0), "window": 60.0,
                  "watch_after": bool(b.get("watch", True))}
        try:
            run = self.autotune.start(m, params, lim, r["ranges"], VERSION, ack)
        except RuntimeError as exc:
            raise ApiError(409, str(exc), "cannot start: " + str(exc)) from None
        return {"run_id": run["id"]}

    def _get_run(self, rid: Any) -> dict:
        rid = _int(rid, "id", 1, 2**31)
        r = self.store.get_run(rid)
        if r is None:
            raise ApiError(404, "not_found", "run not found")
        live = self.autotune.run_data(r["miner_id"])
        return live if live and live["id"] == rid else r

    def autotune_cancel(self, rid: Any) -> dict:
        r = self._get_run(rid)
        if not self.autotune.cancel(r["miner_id"]):
            raise ApiError(409, "not_running", "this run is not active")
        return {"ok": True}

    def autotune_delete(self, rid: Any) -> dict:
        r = self._get_run(rid)
        if r["state"] in at.ACTIVE_STATES:
            raise ApiError(409, "running", "cancel the run first")
        self.store.delete_run(r["id"])
        return {"ok": True}

    def autotune_watch(self, mid: Any, body: Any) -> dict:
        m = self._require(mid)
        b = body if isinstance(body, dict) else {}
        self._require_ack()
        if b.get("enabled"):
            self._idle(m)
            info = m.get("info") or {}
            f, v = _num(info.get("frequency")), _num(info.get("coreVoltage"))
            if not f or not v or at.profile_for(info) is None:
                raise ApiError(409, "unsupported", "this miner cannot be watched (unknown chip or no frequency reported)")
            self.autotune.watch_enable(m["id"], int(f), int(v))
            self.store.log(m, "autotune_watch", True, {"event": "enabled", "f": f})
        else:
            self.autotune.watch_disable(m["id"])
            self.store.log(m, "autotune_watch", True, {"event": "disabled", "reason": "by user"})
        return {"watch": self.store.watch(m["id"])}


def at_progress(d: dict | None) -> int | None:
    """Grober Fortschritt in Prozent aus Phase und Zaehlern."""
    if not d:
        return None
    ph, pr = d.get("phase"), d.get("progress") or {}
    if d.get("state") in ("done", "done_no_gain"):
        return 100
    base = {"queued": 0, "preflight": 2, "baseline": 5}.get(ph)
    if base is not None:
        return base
    if ph == "coarse":
        return 5 + int(40 * (pr.get("coarse_done", 0) / max(1, pr.get("coarse_total", 1))))
    if ph == "fine":
        return 45 + int(25 * (pr.get("fine_done", 0) / max(1, pr.get("fine_total", 1))))
    if ph == "endurance":
        return 70 + int(28 * min(1.0, pr.get("endurance_elapsed", 0)))
    if ph == "apply":
        return 99
    return None
