#!/usr/bin/env python3
"""Nachgebauter AxeOS-Miner fuer Tests und Vorfuehrung (KEIN echtes Geraet).

Antwortet auf GET /api/system/info, PATCH /api/system und POST /api/system/restart mit den Feldnamen aus der
oeffentlichen AxeOS-Beschreibung. Temperatur und Leistung steigen mit Frequenz und Spannung, damit sich die
Schutzgrenzen pruefen lassen. Die Werte sind ausgedacht, nicht gemessen.

    python scripts/fake_miner.py --port 8091 --model gamma
"""
from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODELS = {
    "gamma": {"ASICModel": "BM1370", "asicCount": 1, "smallCoreCount": 2040, "boardVersion": "601", "hostname": "bitaxe-gamma",
              "version": "v2.9.0", "frequency": 525, "coreVoltage": 1150, "overclockEnabled": 0},
    "nerdqaxe": {"ASICModel": "BM1370", "asicCount": 4, "smallCoreCount": 2040, "deviceModel": "NerdQAxe++", "hostname": "nerdqaxe",
                 "version": "v1.0.36", "frequency": 490, "coreVoltage": 1150},
}


class FakeMiner:
    def __init__(self, model: str = "gamma"):
        base = MODELS[model]
        self.lock = threading.Lock()
        self.restarts = 0
        self.patches: list[dict] = []
        self.extra_heat = 0.0
        self.unreachable = False
        self.state = {
            **base, "stratumURL": "public-pool.io", "stratumPort": 21496, "stratumUser": "bc1qexample.gamma",
            "stratumPassword": "x", "fallbackStratumURL": "", "fallbackStratumPort": 3333, "fallbackStratumUser": "",
            "fallbackStratumPassword": "x", "isUsingFallbackStratum": 0, "ssid": "MeinWLAN", "wifiPass": "geheim",
            "autofanspeed": 1, "fanspeed": 60, "temptarget": 60, "flipscreen": 1, "invertscreen": 0,
            "sharesAccepted": 1234, "sharesRejected": 3, "bestDiff": "1.2G", "bestSessionDiff": "45.1M", "uptimeSeconds": 3600,
            "fanrpm": 4200,
        }

    def info(self) -> dict:
        with self.lock:
            s = dict(self.state)
        f, v, n = float(s["frequency"]), float(s["coreVoltage"]), int(s["asicCount"])
        s["hashRate"] = round(f * s["smallCoreCount"] * n / 1000, 1)
        s["power"] = round(15.0 * n * (f / 525) * (v / 1150) ** 2, 2)
        s["temp"] = round(50 + (f - 525) * 0.15 + (v - 1150) * 0.05 + self.extra_heat, 1)
        s["vrTemp"] = round(s["temp"] + 8, 1)
        s["coreVoltageActual"] = v - 12
        for k in ("stratumPassword", "fallbackStratumPassword", "wifiPass"):
            s.pop(k, None)
        return s

    def patch(self, changes: dict) -> None:
        with self.lock:
            self.patches.append(dict(changes))
            for k, v in changes.items():
                if k in self.state:                     # unbekannte Felder ignoriert der Miner
                    self.state[k] = v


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

        def do_GET(self) -> None:
            if self._gone():
                return
            if self.path == "/api/system/info":
                self._json(200, miner.info())
            else:
                self._json(404, {"error": "not found"})

        def _body(self) -> dict:
            n = int(self.headers.get("content-length") or 0)
            return json.loads(self.rfile.read(n) or b"{}")

        def do_PATCH(self) -> None:
            if self._gone():
                return
            if self.path == "/api/system":
                miner.patch(self._body())
                self._json(200, {})
            else:
                self._json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self._gone():
                return
            self._body()
            if self.path == "/api/system/restart":
                miner.restarts += 1
                self._json(200, {"message": "restarting"})
            else:
                self._json(404, {"error": "not found"})

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    srv.daemon_threads = True
    return srv


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8091)
    ap.add_argument("--model", choices=sorted(MODELS), default="gamma")
    a = ap.parse_args()
    srv = make_server(FakeMiner(a.model), a.port)
    print(f"fake {a.model} on http://127.0.0.1:{a.port}")
    srv.serve_forever()
