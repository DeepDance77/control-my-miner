#!/usr/bin/env python3
"""Nachgebaute Miner fuer Tests und Vorfuehrung (KEINE echten Geraete).

Ausgangswerte sind die echten /api/system/info-Ausgaben der Projekt-Geraete (tests/fixtures, ohne WLAN-Name).
Das Schreibverhalten folgt dem Quellcode der jeweiligen Firmware:

* gamma     ESP-Miner 2.15.4: Pools nur ueber das Array "pools" (Eintrag wird komplett ersetzt, fehlende Felder =
            Standard, "*****" behaelt das Passwort); Pruefung alles-oder-nichts (HTTP 400); flache Pool-Felder ignoriert.
* nerdqaxe  NerdQAxe 1.1.2: flache Felder, Typen streng (Ja/Nein nur als JSON-Boolean, Zahlen nur ganzzahlig, sonst
            still ignoriert); Pools wirken sofort; Dual-Pool ueber PATCH /api/v2/settings, Moduswechsel erst nach Neustart.

Temperatur und Leistung steigen mit Frequenz und Spannung (ausgedachte Formel), damit sich die Schutzgrenzen pruefen lassen.

    python scripts/fake_miner.py --port 8091 --model gamma
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

FIXTURES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tests", "fixtures")
FILES = {"gamma": "gamma_601_esp_miner_2.15.4.json", "nerdqaxe": "nerdqaxe_pp_1.1.2.json"}
POOL_DEFAULTS = {"stratumProtocol": "SV1", "stratumURL": "", "stratumPort": 3333, "stratumUser": "", "stratumSuggestedDifficulty": 0,
                 "stratumExtranonceSubscribe": False, "stratumTLS": 0, "stratumCert": "", "stratumDecodeCoinbase": True,
                 "stratumV2ChannelType": "extended", "stratumV2AuthorityPubkey": "", "stratumV2RequireAuth": False}
NERD_BOOLS = {"stratumTLS", "fallbackStratumTLS", "flipscreen", "invertscreen", "autoscreenoff", "invertfanpolarity",
              "stratumEnonceSubscribe", "fallbackStratumEnonceSubscribe", "stratum_keep"}
NERD_STR = {"stratumURL", "stratumUser", "stratumPassword", "fallbackStratumURL", "fallbackStratumUser", "fallbackStratumPassword", "hostname"}
NERD_INT = {"stratumPort", "fallbackStratumPort", "frequency", "coreVoltage", "jobInterval", "overheat_temp", "autofanspeed",
            "manualFanSpeed", "pidTargetTemp", "poolMode", "stratumProtocol", "fallbackStratumProtocol"}


class BadRequest(Exception):
    pass


class FakeMiner:
    def __init__(self, model: str = "gamma"):
        self.model = model
        with open(os.path.join(FIXTURES, FILES[model]), encoding="utf-8") as fh:
            self.state = json.load(fh)
        self.base = {k: float(self.state[k]) for k in ("frequency", "coreVoltage", "power", "temp", "vrTemp")}
        self.passwords = {0: "x", 1: "x"} if model == "gamma" else {"stratumPassword": "x", "fallbackStratumPassword": "x"}
        self.lock = threading.Lock()
        self.restarts = 0
        self.patches: list[dict] = []
        self.v2_patches: list[dict] = []
        self.extra_heat = 0.0
        self.unreachable = False

    # ------------------------------------------------------------ Lesen
    def info(self) -> dict:
        with self.lock:
            s = copy.deepcopy(self.state)
        f, v, b = float(s["frequency"]), float(s["coreVoltage"]), self.base
        scale = (f / b["frequency"]) * (v / b["coreVoltage"]) ** 2
        s["power"] = round(b["power"] * scale, 3)
        s["temp"] = round(b["temp"] + (f - b["frequency"]) * 0.12 + (v - b["coreVoltage"]) * 0.05 + self.extra_heat, 2)
        s["vrTemp"] = round(b["vrTemp"] + (s["temp"] - b["temp"]), 2)
        s["hashRate"] = round(f * s["smallCoreCount"] * s.get("asicCount", 1) / 1000, 3)
        if self.model == "gamma":
            for side, idx_key, prefix in (("p", "primaryPoolIndex", ""), ("f", "secondaryPoolIndex", "fallback")):
                e = next(p for p in s["pools"] if p["id"] == s[idx_key])
                for k in ("stratumURL", "stratumPort", "stratumUser", "stratumTLS"):
                    s[(prefix + k[0].upper() + k[1:]) if prefix else k] = e[k]
        return s

    # ------------------------------------------------------------ Schreiben
    def patch(self, changes: dict) -> None:
        with self.lock:
            self.patches.append(copy.deepcopy(changes))
            (self._patch_gamma if self.model == "gamma" else self._patch_nerd)(changes)

    def _patch_gamma(self, c: dict) -> None:
        # alles pruefen, dann alles speichern (wie check_settings_and_update)
        for k in ("frequency", "coreVoltage", "manualFanSpeed", "temptarget"):
            if k in c and (isinstance(c[k], bool) or not isinstance(c[k], (int, float))):
                raise BadRequest(k)
        if "overclockEnabled" in c and not isinstance(c["overclockEnabled"], (int, bool)):
            raise BadRequest("overclockEnabled")
        pools = c.get("pools")
        if pools is not None:
            if not isinstance(pools, list):
                raise BadRequest("pools")
            for p in pools:
                if not isinstance(p.get("id"), int) or not 0 <= p["id"] <= 1:
                    raise BadRequest("id")
                if not p.get("stratumURL") or not p.get("stratumUser") or not isinstance(p.get("stratumPort"), int):
                    raise BadRequest("pool")
        for k, v in c.items():
            if k != "pools" and k in self.state and k not in ("stratumURL", "stratumPort", "stratumUser", "fallbackStratumURL",
                                                               "fallbackStratumPort", "fallbackStratumUser", "stratumTLS"):
                self.state[k] = v
        for p in pools or []:
            new = {k: p.get(k, d) for k, d in POOL_DEFAULTS.items()}
            pw = p.get("stratumPassword")
            self.passwords[p["id"]] = self.passwords[p["id"]] if pw == "*****" else (pw if isinstance(pw, str) else "x")
            new = {"id": p["id"], **new, "stratumPassword": "*****"}
            self.state["pools"] = [new if e["id"] == p["id"] else e for e in self.state["pools"]]

    def _patch_nerd(self, c: dict) -> None:
        for k, v in c.items():
            if k in NERD_BOOLS and not isinstance(v, bool):
                continue                                   # still ignoriert wie is<bool>()
            if k in NERD_INT and (isinstance(v, bool) or not isinstance(v, int)):
                continue
            if k in NERD_STR and not isinstance(v, str):
                continue
            if k in self.passwords:
                self.passwords[k] = v
            elif k == "poolBalance":
                if self.state["stratum"]["activePoolMode"] == 1 and isinstance(v, int):
                    self.state["stratum"]["poolBalance"] = v
            elif k == "poolMode":
                self.state["stratum"]["poolMode"] = v
            elif k in self.state:
                self.state[k] = int(v) if isinstance(v, bool) and isinstance(self.state[k], int) and not isinstance(self.state[k], bool) else v

    def patch_v2(self, c: dict) -> None:
        with self.lock:
            self.v2_patches.append(dict(c))
            for k in ("poolMode", "poolBalance"):
                if isinstance(c.get(k), int) and not isinstance(c.get(k), bool):
                    self.state["stratum"][k] = c[k]

    def restart(self) -> None:
        with self.lock:
            self.restarts += 1
            if self.model == "nerdqaxe":
                self.state["stratum"]["activePoolMode"] = self.state["stratum"]["poolMode"]


def make_server(miner: FakeMiner, port: int = 0) -> ThreadingHTTPServer:
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a: object) -> None:
            pass

        def _json(self, code: int, data: object) -> None:
            body = json.dumps(data).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _gone(self) -> bool:
            if miner.unreachable:
                self.close_connection = True
                self.connection.close()
                return True
            return False

        def _body(self) -> dict:
            n = int(self.headers.get("content-length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self) -> None:
            if self._gone():
                return
            if self.path == "/api/system/info":
                self._json(200, miner.info())
            else:
                self._json(404, {"error": "not found"})

        def do_PATCH(self) -> None:
            if self._gone():
                return
            body = self._body()
            try:
                if self.path == "/api/system":
                    miner.patch(body)
                elif self.path == "/api/v2/settings" and miner.model == "nerdqaxe":
                    miner.patch_v2(body)
                else:
                    self._json(404, {"error": "not found"})
                    return
            except BadRequest as exc:
                self._json(400, {"error": f"invalid {exc}"})
                return
            self._json(200, {})

        def do_POST(self) -> None:
            if self._gone():
                return
            self._body()
            if self.path == "/api/system/restart":
                miner.restart()
                self._json(200, {"message": "restarting"})
            else:
                self._json(404, {"error": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.daemon_threads = True
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8091)
    ap.add_argument("--model", choices=sorted(FILES), default="gamma")
    a = ap.parse_args()
    srv = make_server(FakeMiner(a.model), a.port)
    print(f"fake {a.model} on http://127.0.0.1:{a.port}")
    srv.serve_forever()
