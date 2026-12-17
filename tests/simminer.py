"""Nachgebauter Miner MIT AUSGEDACHTER PHYSIK fuer die Auto-Tune-Tests. Nichts hier ist an echten Geraeten gemessen.

Modell (alles Annahmen, nur damit Suche, Schutzgrenzen und Ruecknahme pruefbar sind):
* stabile Obergrenze der Frequenz je Spannung: fmax(V) = f0 + slope * (V - 1000)
* ueber fmax sinkt die Hashrate gegenueber der Rechnung (Fehler), darunter ist sie gleich der Rechnung
* Leistung = base + k * f * (V/1000)^2, Temperaturen steigen linear mit der Leistung
* nach jeder Aenderung meldet der Miner `settle` Sekunden lang eine zu niedrige Hashrate (Einschwingen)
Die Uhr ist eine FakeClock; Schreibvorgaenge werden mit Zeit aufgezeichnet.
"""
from __future__ import annotations

import copy
import json
import os
import threading

from cmm.axeos import MinerError

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")


class FakeClock:
    def __init__(self, start: float):
        self.t = start
        self.hooks = []
        self.lock = threading.Lock()

    def time(self) -> float:
        return self.t

    def sleep(self, seconds: float, cancel=None) -> None:
        if cancel is not None and cancel.is_set():
            return
        with self.lock:
            self.t += seconds
            for h in list(self.hooks):
                h(self.t)


class SimMiner:
    def __init__(self, clock: FakeClock, model: str = "gamma", *, f0=470.0, slope=1.15, ambient=25.0, base_w=4.0, k=0.0245,
                 temp_per_w=1.1, vr_per_w=0.9, settle=60.0, creep_per_min=0.0, creep_after=300.0):
        fx = {"gamma": "gamma_601_esp_miner_2.15.4.json", "nerdqaxe": "nerdqaxe_pp_1.1.2.json"}[model]
        with open(os.path.join(FIX, fx), encoding="utf-8") as fh:
            self.info_base = json.load(fh)
        self.model, self.clock = model, clock
        self.f0, self.slope, self.ambient, self.base_w, self.k, self.temp_per_w = f0, slope, ambient, base_w, k, temp_per_w
        self.vr_per_w = vr_per_w
        self.settle, self.creep, self.creep_after = settle, creep_per_min, creep_after
        self.f = float(self.info_base["frequency"])
        self.v = float(self.info_base["coreVoltage"])
        self.oc = int(self.info_base.get("overclockEnabled", 1))
        self.last_change = clock.time() - 1e6
        self.offline = False
        self.reject = False
        self.patches: list[tuple[float, dict]] = []
        self.hash_zero = False
        self.overheat_mode = 0
        self.max_temp_seen = 0.0
        self.max_vr_seen = 0.0
        self.max_power_seen = 0.0
        self.shares = 100
        self.override: dict = {}
        self.asic_model = self.info_base["ASICModel"]
        self.cores = float(self.info_base["smallCoreCount"])
        self.count = float(self.info_base.get("asicCount", 1))

    def fmax(self) -> float:
        t = self.clock.time() - self.last_change
        creep = 0.0
        if self.creep and t > self.creep_after:
            creep = self.creep * (t - self.creep_after) / 60.0
        return self.f0 + self.slope * (self.v - 1000.0) - creep

    def power(self) -> float:
        return self.base_w + self.k * self.f * (self.v / 1000.0) ** 2 * (self.count if self.count > 1 else 1)

    def info(self) -> dict:
        if self.offline:
            raise MinerError("unreachable", "miner not reachable (simulated)")
        d = copy.deepcopy(self.info_base)
        p = self.power()
        fm = self.fmax()
        over = max(0.0, self.f - fm)
        true_ratio = max(0.1, 1.0 - 4.0 * over / fm) if fm > 0 else 0.1
        exp = self.f * self.cores * self.count / 1000.0
        since = self.clock.time() - self.last_change
        hr = exp * true_ratio * (1.0 if since >= self.settle else 0.55)
        if self.hash_zero or self.overheat_mode:
            hr = 0.0
        temp = self.ambient + self.temp_per_w * p
        vr = self.ambient + 10 + self.vr_per_w * p
        if temp > 75 or vr > 105:
            self.overheat_mode = 1
        self.max_temp_seen = max(self.max_temp_seen, temp)
        self.max_vr_seen = max(self.max_vr_seen, vr)
        self.max_power_seen = max(self.max_power_seen, p)
        self.shares += 2
        d.update(frequency=self.f, coreVoltage=self.v, overclockEnabled=self.oc, hashRate=round(hr, 3), power=round(p, 3),
                 temp=round(temp, 2), vrTemp=round(vr, 2), errorPercentage=round(over * 0.2, 3), expectedHashrate=exp,
                 sharesAccepted=self.shares, sharesRejected=0, overheat_mode=self.overheat_mode, ASICModel=self.asic_model)
        if "defaultFrequency" not in d and self.model == "gamma":
            pass
        d.update(self.override)
        return d


class SimClient:
    """Ersetzt AxeOSClient: Adresse -> SimMiner."""

    def __init__(self, miners: dict[str, SimMiner]):
        self.miners = miners

    def info(self, host: str, timeout: float | None = None) -> dict:
        return self.miners[host].info()

    def patch(self, host: str, changes: dict) -> None:
        m = self.miners[host]
        if m.offline:
            raise MinerError("unreachable", "miner not reachable (simulated)")
        if m.reject:
            raise MinerError("miner_rejected", "the miner rejected the values (HTTP 400)")
        m.patches.append((m.clock.time(), dict(changes)))
        if "frequency" in changes:
            m.f = float(changes["frequency"])
            m.last_change = m.clock.time()
        if "coreVoltage" in changes:
            m.v = float(changes["coreVoltage"])
            m.last_change = m.clock.time()
        if "overclockEnabled" in changes:
            m.oc = int(bool(changes["overclockEnabled"]))

    def patch_v2_settings(self, host: str, changes: dict) -> None:
        self.patch(host, changes)

    def restart(self, host: str) -> None:
        pass
