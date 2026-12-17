"""Auto-Tune: sucht fuer AxeOS-Miner (Bitaxe, NerdQAxe) Frequenz und Kernspannung mit dem besten Verhaeltnis aus
Hashrate und Leistung. Vollautomatisch, mit Schutzgrenzen, Sicherung der Originalwerte und Waechter-Modus.

Getestet gegen einen nachgebauten Miner mit ausgedachter Physik (tests/simminer.py) und erprobt an einem NerdQAxe++ und
einem Bitaxe Gamma 601; andere Geraete und Firmware-Staende sind nicht geprueft. Alle Grenzwerte hier sind vorsichtige ANNAHMEN, keine Herstellerangaben; sie stuetzen sich nur auf die
Auswahllisten und Schutzschwellen der Firmware-Quellen (ESP-Miner device_config.h und power_management_task.c, NerdQAxe++
Firmware). Es wird kein Code aus GPL-Projekten uebernommen (Bitaxe-Hashrate-Benchmark, AxeBench u. a.); das Verfahren ist
eine eigene Umsetzung der allgemein bekannten Idee (Spannung festhalten, Frequenz stufenweise erhoehen).

Was die Firmware selbst misst und wir nutzen (aus den Quellen gelesen):
* Soll-Hashrate in GH/s = Frequenz * smallCoreCount * asicCount / 1000 (ESP-Miner: power_management_task.c).
* Frequenz und Kernspannung wirken live (die Strom-Verwaltung liest sie laufend aus dem Speicher), kein Neustart noetig.
* Eigene Abschaltung der Firmware: ESP-Miner ab 75 C Chip / 105 C Spannungsregler (Sicherheitsmodus, danach -100 MHz/-100 mV);
  NerdQAxe++: Schwelle ``overheat_temp`` (Voreinstellung 70 C), danach Abschaltung der Kernspannung.
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

from . import disclaimer
from .axeos import AxeOSClient, MinerError, coerce

log = logging.getLogger("cmm.autotune")

TICK = 5.0                 # Sekunden zwischen zwei Messungen
RAMP_MAX_DF = 25           # groesster Frequenzschritt je Schreibvorgang (MHz)
RAMP_MAX_DV = 25           # groesster Spannungsschritt je Schreibvorgang (mV)
RAMP_WAIT = 5.0            # Wartezeit nach jedem Schreibvorgang
UNREACHABLE_TICKS = 3      # so viele Lesefehler hintereinander = nicht erreichbar
RESTORE_RETRY_SECONDS = 15 * 60
MAX_RUNS_PARALLEL = 8
MAX_LOG = 400
MAX_POINTS = 160
RATIO_MIN = 0.94           # gemessene / rechnerische Hashrate, darunter gilt ein Punkt als instabil
ERR_PCT_MAX = 2.0          # Fehlerrate (errorPercentage) der Firmware
REJECT_PCT_MAX = 5.0       # abgelehnte Shares, nur bei genug Shares
MIN_SHARES_FOR_REJECT = 20
DUP_NONCES_MAX = 30        # NerdQAxe: doppelte Hardware-Nonces je Messfenster (Annahme)
FINE_F, FINE_V = 5, 10     # Feinsuche-Schrittweiten
ABS_CHIP_TEMP = 72         # absolute Obergrenze der Chip-Temperatur, auch wenn der Nutzer mehr einstellt
ABS_VR_TEMP = 100          # ... und des Spannungsreglers

GOALS = ("efficient", "max", "balanced", "watt")
PRESETS = {
    "thorough": {"settle": 120, "window": 120, "coarse_f": 25, "max_points": 120},
    "quick": {"settle": 75, "window": 60, "coarse_f": 25, "max_points": 80},
}
ACTIVE_STATES = ("queued", "running", "recovering")


# ======================================================================= Profile
@dataclass(frozen=True)
class AsicProfile:
    model: str
    stock_f: int
    stock_v: int
    f_min: int
    f_max: int
    v_min: int
    v_max: int
    xf_max: int      # Expertenmodus
    xv_max: int


# Harte Grenzen: ANNAHMEN. Grundlage sind die Auswahllisten der Firmware (z. B. BM1370: 400-690 MHz, 1000-1250 mV) plus ein
# kleiner Spielraum, weil Betreiber ueblicherweise etwas darueber laufen. Unbekannte Chips werden nicht getunt.
PROFILES: dict[str, AsicProfile] = {
    "BM1370": AsicProfile("BM1370", 525, 1150, 400, 750, 1000, 1300, 800, 1350),
    "BM1368": AsicProfile("BM1368", 490, 1166, 400, 625, 1100, 1350, 675, 1400),
    "BM1366": AsicProfile("BM1366", 485, 1200, 400, 625, 1100, 1350, 675, 1400),
    "BM1397": AsicProfile("BM1397", 425, 1400, 400, 650, 1100, 1450, 700, 1500),
}


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def same(a: Any, b: Any) -> bool:
    fa, fb = _num(a), _num(b)
    return fa is not None and fb is not None and abs(fa - fb) < 0.5


def profile_for(info: dict) -> AsicProfile | None:
    return PROFILES.get(str(info.get("ASICModel", "")))


def stock_point(info: dict, prof: AsicProfile) -> tuple[int, int]:
    f = _num(info.get("defaultFrequency")) or prof.stock_f
    v = _num(info.get("defaultCoreVoltage")) or prof.stock_v
    return int(f), int(v)


def ranges_for(info: dict, prof: AsicProfile, expert: bool, want: dict | None = None) -> dict:
    """Erlaubter Suchbereich = Wunsch des Nutzers, begrenzt durch die harten Grenzen (nie darueber)."""
    f_hi, v_hi = (prof.xf_max, prof.xv_max) if expert else (prof.f_max, prof.v_max)
    out = {"f_min": prof.f_min, "f_max": f_hi, "v_min": prof.v_min, "v_max": v_hi}
    for key in ("f_min", "f_max", "v_min", "v_max"):
        w = _num((want or {}).get(key))
        if w is not None:
            out[key] = int(w)
    out["f_min"], out["f_max"] = max(prof.f_min, out["f_min"]), min(f_hi, out["f_max"])
    out["v_min"], out["v_max"] = max(prof.v_min, out["v_min"]), min(v_hi, out["v_max"])
    out["hard"] = {"f_min": prof.f_min, "f_max": f_hi, "v_min": prof.v_min, "v_max": v_hi}
    return out


def expected_ghs(info: dict, freq: float | None = None) -> float | None:
    f = freq if freq is not None else _num(info.get("frequency"))
    cores, n = _num(info.get("smallCoreCount")), _num(info.get("asicCount")) or 1
    if not f or not cores:
        return None
    return f * cores * n / 1000.0


# ======================================================================= Rampe
def _legs(cur: int, tgt: int, step: int) -> list[int]:
    out, x = [], cur
    while x != tgt:
        x = min(x + step, tgt) if tgt > x else max(x - step, tgt)
        out.append(x)
    return out


def plan_ramp(cur_f: int, cur_v: int, tgt_f: int, tgt_v: int, max_df: int = RAMP_MAX_DF, max_dv: int = RAMP_MAX_DV) -> list[tuple[int, int]]:
    """Zwischenschritte von (cur_f, cur_v) nach (tgt_f, tgt_v), jeder Schritt hoechstens max_df MHz und max_dv mV.
    Reihenfolge, die immer die sicherere Seite zuerst nimmt: Frequenz senken, Spannung erhoehen, Frequenz erhoehen, Spannung senken."""
    steps: list[tuple[int, int]] = []
    f, v = cur_f, cur_v
    if tgt_f < f:
        for x in _legs(f, tgt_f, max_df):
            f = x
            steps.append((f, v))
    if tgt_v > v:
        for x in _legs(v, tgt_v, max_dv):
            v = x
            steps.append((f, v))
    if tgt_f > f:
        for x in _legs(f, tgt_f, max_df):
            f = x
            steps.append((f, v))
    if tgt_v < v:
        for x in _legs(v, tgt_v, max_dv):
            v = x
            steps.append((f, v))
    return steps


# ======================================================================= Messung und Bewertung
def violations(info: dict, lim: dict) -> list[str]:
    """Verletzte Sicherheitsgrenzen (Chip-/VR-Temperatur, Leistung, Eingangsspannung)."""
    out = []
    chip = min(lim["max_temp"], ABS_CHIP_TEMP)
    ot = _num(info.get("overheat_temp"))
    if ot:
        chip = min(chip, ot - 4)                                  # NerdQAxe: vor der eigenen Abschaltschwelle bleiben
    for key in ("temp", "temp2", "vrTemp", "vrTempInt"):
        v = _num(info.get(key))
        if v is None or v <= 0:
            continue
        limit = min(lim["max_vr_temp"], ABS_VR_TEMP) if key.startswith("vr") else chip
        if v > limit:
            out.append(f"{key} {v:g} > {limit:g}")
    p = _num(info.get("power"))
    if p is not None and p > lim["max_power"]:
        out.append(f"power {p:g} > {lim['max_power']:g}")
    vin = _num(info.get("voltage"))
    if vin:                                                       # Eingangsspannung (mV); zu niedrig = Netzteil schwach
        low = None
        if _num(info.get("minVoltage")):
            low = _num(info.get("minVoltage")) * 1000 * 0.97
        elif _num(info.get("nominalVoltage")):
            low = _num(info.get("nominalVoltage")) * 1000 * 0.90
        if low and vin < low:
            out.append(f"input voltage {vin / 1000:.2f} V too low")
    return out


def firmware_stopped(info: dict) -> str | None:
    if info.get("overheat_mode") in (1, True):
        return "the miner firmware entered its overheat safe mode"
    if info.get("shutdown") in (1, True):
        return "the miner firmware shut the ASIC down"
    if info.get("miningPaused") in (1, True):
        return "mining is paused"
    return None


def summarize(samples: list[dict], info_first: dict, freq: int) -> dict:
    """Kennzahlen eines Messfensters aus mehreren Messungen."""
    hs = [s["hash"] for s in samples if s.get("hash") is not None]
    ps = [s["power"] for s in samples if s.get("power") is not None]
    hash_ghs = sum(hs) / len(hs) if hs else 0.0
    power = sum(ps) / len(ps) if ps else None
    exp = expected_ghs(info_first, freq)
    errs = [s["err"] for s in samples if s.get("err") is not None]
    last, first = samples[-1], samples[0]
    acc = (last.get("acc") or 0) - (first.get("acc") or 0)
    rej = (last.get("rej") or 0) - (first.get("rej") or 0)
    dup = None
    if last.get("dup") is not None and first.get("dup") is not None:
        dup = last["dup"] - first["dup"]
    return {
        "hash_ghs": round(hash_ghs, 2),
        "power_w": round(power, 2) if power is not None else None,
        "eff_jth": round(power / (hash_ghs / 1000.0), 3) if power and hash_ghs > 0 else None,
        "temp_max": max([s["temp"] for s in samples if s.get("temp") is not None], default=None),
        "vr_max": max([s["vr"] for s in samples if s.get("vr") is not None], default=None),
        "ratio": round(hash_ghs / exp, 4) if exp else None,
        "err_pct": round(max(errs), 3) if errs else None,
        "reject_pct": round(100.0 * rej / (acc + rej), 2) if acc + rej >= MIN_SHARES_FOR_REJECT else None,
        "dup_nonces": dup, "samples": len(samples),
    }


def unstable_reasons(m: dict, ratio_min: float = RATIO_MIN) -> list[str]:
    out = []
    if m.get("ratio") is None or m["ratio"] < ratio_min:
        out.append(f"hashrate ratio {m.get('ratio')} < {ratio_min}")
    if m.get("err_pct") is not None and m["err_pct"] > ERR_PCT_MAX:
        out.append(f"error rate {m['err_pct']} % > {ERR_PCT_MAX} %")
    if m.get("reject_pct") is not None and m["reject_pct"] > REJECT_PCT_MAX:
        out.append(f"rejected shares {m['reject_pct']} % > {REJECT_PCT_MAX} %")
    if m.get("dup_nonces") is not None and m["dup_nonces"] > DUP_NONCES_MAX:
        out.append(f"duplicate hardware nonces {m['dup_nonces']} > {DUP_NONCES_MAX}")
    return out


def score(goal: str, m: dict, ref: dict | None, lim: dict, watt_limit: float | None = None) -> float:
    """Hoeher = besser. Nur fuer stabile Punkte. Alles relativ zum Bezugspunkt (Einheiten kuerzen sich weg)."""
    h, p = m.get("hash_ghs") or 0.0, m.get("power_w")
    if h <= 0 or not p:
        return 0.0
    eff = h / p                                                    # GH/s je Watt
    h0 = (ref or {}).get("hash_ghs") or h
    e0 = ((ref or {}).get("hash_ghs") or h) / ((ref or {}).get("power_w") or p)
    if goal == "efficient":
        base = eff / e0
    elif goal == "max":
        base = h / h0
    elif goal == "watt":
        if watt_limit is not None and p > watt_limit:
            return 0.0
        base = h / h0
    else:                                                          # balanced
        base = (h / h0) ** 0.6 * (eff / e0) ** 0.4
    stab = min(1.0, (m.get("ratio") or 0) / 0.98) ** 4
    if m.get("reject_pct") is not None:
        stab *= max(0.0, 1.0 - m["reject_pct"] / 10.0)
    chip = min(lim["max_temp"], ABS_CHIP_TEMP)
    t = m.get("temp_max")
    if t is not None and t > chip - 6:
        stab *= max(0.5, 1.0 - 0.03 * (t - (chip - 6)))
    return round(base * stab, 5)


def coarse_voltages(v_min: int, v_max: int, stock_v: int | None = None, levels: int = 6) -> list[int]:
    """Etwa `levels` Spannungsstufen (Vielfache von 25 mV) im Bereich, aufsteigend; die Werksspannung ist dabei, wenn sie im Bereich liegt."""
    if v_max < v_min:
        return []
    span = v_max - v_min
    step = max(25, -(-span // max(1, levels - 1) // 25) * 25) if span else 25
    out = list(range(v_min, v_max + 1, step))
    if out[-1] != v_max and v_max - out[-1] >= 15:
        out.append(v_max)
    if stock_v and v_min <= stock_v <= v_max and all(abs(stock_v - x) >= 15 for x in out):
        out.append(stock_v)
    return sorted(set(out))


def pick_candidates(points: list[dict], n: int = 3, min_df: int = 10, min_dv: int = 20) -> list[dict]:
    """Die besten n stabilen Punkte, nicht zu nah beieinander (sonst testet man dreimal fast dasselbe)."""
    ranked = sorted((p for p in points if p["status"] == "stable" and (p.get("score") or 0) > 0), key=lambda p: -p["score"])
    out: list[dict] = []
    for p in ranked:
        if all(abs(p["f"] - q["f"]) >= min_df or abs(p["v"] - q["v"]) >= min_dv for q in out):
            out.append(p)
        if len(out) >= n:
            break
    return out


def neighbours(p: dict, rng: dict, tested: set[tuple[int, int]], df: int = FINE_F, dv: int = FINE_V) -> list[tuple[int, int]]:
    out = []
    for dvv in (-dv, 0, dv):
        for dff in (-df, 0, df):
            f, v = p["f"] + dff, p["v"] + dvv
            if (dff or dvv) and rng["f_min"] <= f <= rng["f_max"] and rng["v_min"] <= v <= rng["v_max"] and (f, v) not in tested:
                out.append((f, v))
    return sorted(out, key=lambda t: (t[1], t[0]))


CHOICE_KEYS = ("f", "v", "hash_ghs", "power_w", "eff_jth", "temp_max", "vr_max", "ratio", "score")


def choices(d: dict) -> list[dict]:
    """Ergebnisse zur Auswahl: "winner" (beste Punktzahl, wird automatisch uebernommen), "low" (beste Hashrate im unteren Drittel
    der gemessenen Leistung = wenig Watt) und "mid" (beste Hashrate im mittleren Drittel). Nur stabile Punkte; Punkte aus dem
    Dauertest gelten als geprueft, alle anderen nur als Kurzmessung."""
    if (d.get("params") or {}).get("apply_of"):
        return []
    pool: dict[tuple[int, int], dict] = {}
    for p in d.get("points") or []:
        if p.get("stage") in ("baseline", "apply") or p.get("status") != "stable" or not p.get("hash_ghs") or p.get("power_w") is None or (p.get("score") or 0) <= 0:
            continue
        key = (p["f"], p["v"])
        if key not in pool or p.get("stage") == "endurance" or pool[key].get("stage") != "endurance":
            pool[key] = p
    out: list[dict] = []
    win = d.get("winner")
    taken: set[tuple[int, int]] = set()
    if win and win.get("f") is not None:
        wp = pool.get((int(win["f"]), int(win["v"])))
        out.append({"key": "winner", **{k: win.get(k) for k in CHOICE_KEYS}, "tested": "endurance" if wp is None or wp.get("stage") == "endurance" else "short"})
        taken.add((int(win["f"]), int(win["v"])))
    pts = list(pool.values())
    if len(pts) >= 3:
        lo = min(p["power_w"] for p in pts)
        hi = max(p["power_w"] for p in pts)
        if hi - lo >= 0.03 * hi:
            third = (hi - lo) / 3
            bands = {"low": [p for p in pts if p["power_w"] <= lo + third],
                     "mid": [p for p in pts if lo + third < p["power_w"] <= lo + 2 * third]}
            for key in ("low", "mid"):
                for p in sorted(bands[key], key=lambda q: (-q["hash_ghs"], q["power_w"])):
                    if (p["f"], p["v"]) in taken:
                        continue
                    taken.add((p["f"], p["v"]))
                    out.append({"key": key, **{k: p.get(k) for k in CHOICE_KEYS}, "tested": "endurance" if p.get("stage") == "endurance" else "short"})
                    break
    return out


def snapshot(d: dict) -> dict:
    """Kopie eines Laufs, waehrend der Thread weiterschreibt."""
    for _ in range(5):
        try:
            return copy.deepcopy(d)
        except RuntimeError:
            time.sleep(0.01)
    return copy.deepcopy(d)


# ======================================================================= Uhr
class RealClock:
    def time(self) -> float:
        return time.time()

    def sleep(self, seconds: float, cancel: threading.Event | None = None) -> None:
        if seconds <= 0:
            return
        if cancel is not None:
            cancel.wait(seconds)
        else:
            time.sleep(seconds)


# ======================================================================= Ausnahmen
class Abort(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


class Violation(Exception):
    def __init__(self, reasons: list[str]):
        super().__init__("; ".join(reasons))
        self.reasons = reasons


class Cancelled(Exception):
    pass


# ======================================================================= Lauf
class Session:
    """Ein Auto-Tune-Lauf fuer einen Miner. Laeuft in einem eigenen Thread."""

    def __init__(self, tuner: "AutoTuner", data: dict):
        self.t, self.d = tuner, data
        self.cancel = threading.Event()
        self.mid = data["miner_id"]
        self.host = ""
        self.cur: tuple[int, int] | None = None          # zuletzt geschriebener Punkt
        self.first_info: dict = {}
        self.prof: AsicProfile
        self.lim: dict = data["limits"]
        self.rng: dict = data["ranges"]
        self.safe: tuple[int, int] = (0, 0)
        self.orig: dict = data["original"]
        self.fails = 0
        self.stock: tuple[int, int] = (0, 0)
        self.reference: tuple[int, int] = (0, 0)

    # ---------------------------------------------------------------- Hilfen
    @property
    def p(self) -> dict:
        return self.d["params"]

    def log(self, msg: str, level: str = "info") -> None:
        self.d["log"].append({"ts": self.t.clock.time(), "level": level, "msg": msg})
        del self.d["log"][:-MAX_LOG]
        getattr(log, "warning" if level == "warn" else "info")("autotune %s: %s", self.d["miner_name"], msg)

    def save(self) -> None:
        self.t.store.save_run(self.d)

    def phase(self, name: str, detail: str = "") -> None:
        self.d["phase"], self.d["phase_detail"] = name, detail
        self.save()

    def sleep(self, seconds: float) -> None:
        self.t.clock.sleep(seconds, self.cancel)
        if self.cancel.is_set():
            raise Cancelled()

    def read(self) -> dict:
        """Liest den Miner; mehrere Fehler hintereinander = nicht erreichbar."""
        last: MinerError | None = None
        for i in range(UNREACHABLE_TICKS):
            if self.cancel.is_set():
                raise Cancelled()
            try:
                info = self.t.client.info(self.host, timeout=5)
                self.fails = 0
                return info
            except MinerError as exc:
                last = exc
                if exc.code != "unreachable":
                    raise Abort(exc.code, str(exc)) from None
                self.sleep(TICK)
        raise Abort("unreachable", str(last))

    def sample(self, info: dict) -> dict:
        return {
            "t": self.t.clock.time(), "hash": _num(info.get("hashRate")), "power": _num(info.get("power")),
            "temp": max([x for x in (_num(info.get("temp")), _num(info.get("temp2"))) if x is not None], default=None),
            "vr": max([x for x in (_num(info.get("vrTemp")), _num(info.get("vrTempInt"))) if x is not None], default=None),
            "err": _num(info.get("errorPercentage")), "acc": _num(info.get("sharesAccepted")), "rej": _num(info.get("sharesRejected")),
            "dup": _num(info.get("duplicateHWNonces")),
        }

    def check(self, info: dict, want: tuple[int, int] | None, *, lower_ok: bool = False) -> None:
        """Sicherheitspruefung nach jeder Messung."""
        stopped = firmware_stopped(info)
        if stopped:
            raise Abort("firmware_stopped", stopped)
        if want is not None and not (same(info.get("frequency"), want[0]) and same(info.get("coreVoltage"), want[1])):
            raise Abort("settings_changed", f"the miner reports {info.get('frequency')} MHz / {info.get('coreVoltage')} mV instead of "
                                            f"{want[0]} MHz / {want[1]} mV (changed by someone else or reset by the safety guard)")
        bad = violations(info, self.lim)
        if bad and not lower_ok:
            raise Violation(bad)
        cur = {"f": info.get("frequency"), "v": info.get("coreVoltage"), "temp": _num(info.get("temp")), "vr": _num(info.get("vrTemp")),
               "power": _num(info.get("power")), "hash": _num(info.get("hashRate")), "ts": self.t.clock.time()}
        exp = expected_ghs(info)
        cur["ratio"] = round(cur["hash"] / exp, 3) if cur["hash"] is not None and exp else None
        self.d["current"] = cur

    # ---------------------------------------------------------------- Schreiben
    def write(self, f: int, v: int, extra: dict | None = None) -> dict:
        """Ein Schreibvorgang (Frequenz und Spannung), danach lesen und pruefen, dass der Miner ihn uebernommen hat."""
        hard = self.rng["hard"]
        cap_f = max(hard["f_max"], _num(self.orig.get("frequency")) or 0)      # der Rueckweg zu den eigenen Originalwerten bleibt erlaubt
        cap_v = max(hard["v_max"], _num(self.orig.get("coreVoltage")) or 0)
        if not (hard["f_min"] <= f <= cap_f and hard["v_min"] <= v <= cap_v):
            raise Abort("hard_limit", f"refusing to write {f} MHz / {v} mV: outside the hard limits")
        with self.t.service._lock(self.mid):
            try:
                before = self.t.client.info(self.host, timeout=5)
                changes = {"frequency": f, "coreVoltage": v, **(extra or {})}
                self.t.client.patch(self.host, coerce(before, changes))
            except MinerError as exc:
                raise Abort("write_failed" if exc.code != "unreachable" else "unreachable", str(exc)) from None
        self.cur = (f, v)
        self.t.clock.sleep(1.0 if self.t.stopping.is_set() else RAMP_WAIT, self.cancel)
        return {}

    def goto(self, f: int, v: int, *, lower_ok: bool = False) -> None:
        """Faehrt in kleinen Schritten zum Zielpunkt. Bei einer Ueberschreitung auf dem Weg nach oben: Violation."""
        info = self.read()
        cf, cv = int(round(_num(info.get("frequency")) or f)), int(round(_num(info.get("coreVoltage")) or v))
        for sf, sv in plan_ramp(cf, cv, f, v):
            if self.cancel.is_set() and not lower_ok:
                raise Cancelled()
            self.write(sf, sv)
            info = self.read()
            self.check(info, (sf, sv), lower_ok=lower_ok)

    # ---------------------------------------------------------------- Messen
    def measure(self, f: int, v: int, settle: float, window: float, *, tag: str = "") -> dict:
        """Setzt den Punkt, wartet die Einschwingzeit ab (verworfen) und misst dann ein Fenster. Wirft Violation/Abort."""
        self.goto(f, v)
        t0 = self.t.clock.time()
        while self.t.clock.time() - t0 < settle:
            self.sleep(min(TICK, settle - (self.t.clock.time() - t0)))
            self.check(self.read(), (f, v))
        samples: list[dict] = []
        info = self.read()
        t0 = self.t.clock.time()
        while True:
            self.check(info, (f, v))
            samples.append(self.sample(info))
            if self.t.clock.time() - t0 >= window or len(samples) > 4000:
                break
            self.sleep(min(TICK, max(0.01, window - (self.t.clock.time() - t0))))
            info = self.read()
        return summarize(samples, info, f)

    def point(self, f: int, v: int, stage: str, settle: float, window: float) -> dict:
        pt: dict[str, Any] = {"f": f, "v": v, "stage": stage, "ts": self.t.clock.time()}
        self.d["current_target"] = {"f": f, "v": v, "stage": stage}
        try:
            m = self.measure(f, v, settle, window)
        except Violation as exc:
            pt.update(status="limit", reason=exc.reasons, score=0)
            self.log(f"{f} MHz / {v} mV: limit reached ({'; '.join(exc.reasons)})", "warn")
            self.d["points"].append(pt)
            self.save()
            self.retreat()
            return pt
        pt.update(m)
        bad = unstable_reasons(m)
        if bad:
            pt.update(status="unstable", reason=bad, score=0)
        elif self.p["goal"] == "watt" and m["power_w"] and m["power_w"] > self.p["watt_limit"]:
            pt.update(status="limit", reason=[f"power {m['power_w']} W > {self.p['watt_limit']} W (watt target)"], score=0)
        else:
            if self.ref() is None:
                self.d["score_ref"] = {k: m.get(k) for k in ("hash_ghs", "power_w", "eff_jth")}
            pt.update(status="stable", reason=[], score=score(self.p["goal"], m, self.ref(), self.lim, self.p.get("watt_limit")))
            pmin = self.p.get("power_min")
            if pmin and m["power_w"] is not None and m["power_w"] < pmin:
                pt.update(score=0, reason=[f"power {m['power_w']} W below the wanted minimum {pmin} W"])
        self.log(f"{f} MHz / {v} mV: {pt['status']} – {m['hash_ghs']} GH/s, {m['power_w']} W, {m['temp_max']} °C, ratio {m['ratio']}")
        self.d["points"].append(pt)
        del self.d["points"][:-MAX_POINTS * 3]
        self.save()
        return pt

    def retreat(self, to: tuple[int, int] | None = None) -> None:
        """Nach einer Ueberschreitung sofort zurueck (Frequenz zuerst) und warten, bis die Temperaturen sich beruhigt haben:
        keine Grenzverletzung mehr und seit mindestens 20 Sekunden kaum noch Aenderung (hoechstens 1 Grad)."""
        tgt = to or self.safe
        self.phase("cooldown", f"{tgt[0]} MHz / {tgt[1]} mV")
        self.goto(*tgt, lower_ok=True)
        waited, last = 0.0, None
        while waited <= 600:
            info = self.read()
            self.check(info, tgt, lower_ok=True)
            t = max([x for x in (_num(info.get("temp")), _num(info.get("vrTemp"))) if x is not None], default=0.0)
            ok_now = not violations(info, self.lim)
            if ok_now and waited >= 60 and last is not None and abs(t - last) < 1.0:
                return
            if waited % 20 == 0:
                last = t
            self.sleep(10)
            waited += 10
        raise Abort("cooldown_failed", "the miner is still over a limit 10 minutes after going back to the safe values")

    # ---------------------------------------------------------------- Suche
    def ref(self) -> dict | None:
        """Bezugspunkt der Bewertung: der Startpunkt, sonst der erste stabile Punkt."""
        return self.d.get("baseline") or self.d.get("score_ref")

    def coarse(self) -> None:
        self.phase("coarse", "")
        rng, pr = self.rng, self.p
        volts = coarse_voltages(rng["v_min"], rng["v_max"], self.stock[1])
        step = pr["coarse_f"]
        prev_fmax: int | None = None
        stale = 0
        self.d["progress"]["coarse_total"] = len(volts)
        for i, v in enumerate(volts):
            self.d["progress"]["coarse_done"] = i
            self.phase("coarse", f"{v} mV")
            if len([p for p in self.d["points"] if p["stage"] == "coarse"]) >= pr["max_points"]:
                self.log("maximum number of coarse points reached", "warn")
                break
            start = self.stock[0] if prev_fmax is None else prev_fmax - 2 * step
            f = min(max(rng["f_min"], start), rng["f_max"])
            fmax: int | None = None
            hit_limit = False
            # A: einen stabilen Startpunkt finden (bei Instabilitaet stufenweise tiefer)
            while True:
                pt = self.point(f, v, "coarse", pr["settle"], pr["window"])
                if pt["status"] == "stable":
                    fmax = f
                    break
                if pt["status"] == "limit":
                    hit_limit = True
                    break
                if f - step < rng["f_min"]:
                    break
                f -= step
            # B: Frequenz hochfahren, bis es nicht mehr stabil ist oder eine Grenze erreicht wird
            if fmax is not None and not hit_limit:
                f = fmax + step
                while f <= rng["f_max"]:
                    pt = self.point(f, v, "coarse", pr["settle"], pr["window"])
                    if pt["status"] != "stable":
                        break
                    fmax = f
                    f += step
            if fmax is not None:
                self.log(f"{v} mV: highest stable frequency {fmax} MHz")
                stale = stale + 1 if prev_fmax is not None and fmax <= prev_fmax else 0
                prev_fmax = fmax if prev_fmax is None else max(prev_fmax, fmax)
            elif hit_limit:
                self.log(f"{v} mV: limit reached before any stable point, higher voltages are skipped", "warn")
                break
            if stale >= 2:
                self.log("no further gain from higher voltage, coarse search ends")
                break
        self.d["progress"]["coarse_done"] = len(volts)

    def fine(self) -> None:
        self.phase("fine", "")
        tested = {(p["f"], p["v"]) for p in self.d["points"]}
        cands = pick_candidates(self.d["points"], 3)
        todo: list[tuple[int, int]] = []
        for c in cands:
            for nb in neighbours(c, self.rng, tested):
                if nb not in todo:
                    todo.append(nb)
        todo.sort(key=lambda t: (t[1], t[0]))
        self.d["progress"]["fine_total"] = len(todo)
        for i, (f, v) in enumerate(todo):
            self.d["progress"]["fine_done"] = i
            self.phase("fine", f"{f} MHz / {v} mV")
            self.point(f, v, "fine", self.p["settle"], self.p["window"])
        self.d["progress"]["fine_done"] = len(todo)

    def endurance(self) -> list[dict]:
        cands = pick_candidates(self.d["points"], 3)
        self.d["candidates"] = [{"f": c["f"], "v": c["v"], "score": c["score"], "status": "pending"} for c in cands]
        self.save()
        minutes = self.p["endurance_minutes"] * self.t.time_scale
        results = []
        for i, c in enumerate(cands):
            self.phase("endurance", f"{i + 1}/{len(cands)}: {c['f']} MHz / {c['v']} mV")
            slot = self.d["candidates"][i]
            slot["status"] = "running"
            self.save()
            try:
                total = minutes * 60
                chunk = 300.0 * self.t.time_scale
                self.goto(c["f"], c["v"])
                self.sleep(self.p["settle"])
                self.check(self.read(), (c["f"], c["v"]))
                samples: list[dict] = []
                t0 = self.t.clock.time()
                info = self.read()
                ok, why = True, []
                next_chunk = t0 + chunk
                last_chunk_start = 0
                while ok:
                    self.check(info, (c["f"], c["v"]))
                    samples.append(self.sample(info))
                    now = self.t.clock.time()
                    self.d["progress"]["endurance_elapsed"] = (i * total + (now - t0)) / (len(cands) * total)
                    if now >= next_chunk:                          # zwischendurch pruefen, nicht nur am Ende
                        part = summarize(samples[last_chunk_start:], info, c["f"])
                        why = unstable_reasons(part)
                        ok = not why
                        last_chunk_start = len(samples)
                        next_chunk += chunk
                    if now - t0 >= total or not ok:
                        break
                    self.sleep(min(TICK, max(0.01, total - (now - t0))))
                    info = self.read()
                if ok:
                    body = samples[int(len(samples) * 0.2):] or samples          # die ersten 20 % verwerfen
                    m = summarize(body, info, c["f"])
                    why = unstable_reasons(m)
                    ok = not why
                    pt = {"f": c["f"], "v": c["v"], "stage": "endurance", "ts": self.t.clock.time(), **m,
                          "status": "stable" if ok else "unstable", "reason": why,
                          "score": score(self.p["goal"], m, self.ref(), self.lim, self.p.get("watt_limit")) if ok else 0}
                    if ok and self.p.get("power_min") and m["power_w"] is not None and m["power_w"] < self.p["power_min"]:
                        pt.update(score=0, reason=["below the wanted minimum power"])
                        ok = False
                    if ok and self.p["goal"] == "watt" and m["power_w"] and m["power_w"] > self.p["watt_limit"]:
                        pt.update(status="limit", score=0, reason=["watt target exceeded"])
                        ok = False
                    self.d["points"].append(pt)
                    slot.update(status="passed" if ok else "failed", score=pt["score"], metrics=m, reason=why)
                    if ok:
                        results.append(pt)
                    self.log(f"endurance {c['f']} MHz / {c['v']} mV: {'passed' if ok else 'failed'} – {m['hash_ghs']} GH/s, {m['power_w']} W, score {pt['score']}")
                else:
                    slot.update(status="failed", reason=why)
                    self.log(f"endurance {c['f']} MHz / {c['v']} mV: failed ({'; '.join(why)})", "warn")
            except Violation as exc:
                slot.update(status="failed", reason=exc.reasons)
                self.log(f"endurance {c['f']} MHz / {c['v']} mV: limit reached ({'; '.join(exc.reasons)})", "warn")
                self.retreat()
            self.save()
        return results

    # ---------------------------------------------------------------- Ablauf
    def run(self) -> None:
        d = self.d
        d["state"] = "running"
        d["started_at"] = self.t.clock.time()
        try:
            self.preflight()
            if self.p.get("apply_of"):
                self.apply_choice()
                return
            self.phase("baseline", "")
            ref = self.reference
            pt = self.point(ref[0], ref[1], "baseline", self.p["settle"], self.p["window"])
            if pt["status"] == "stable":
                d["baseline"] = {k: pt.get(k) for k in ("hash_ghs", "power_w", "eff_jth", "temp_max", "vr_max", "ratio", "err_pct")}
                d["baseline"].update(f=ref[0], v=ref[1])
                pt["score"] = score(self.p["goal"], d["baseline"], d["baseline"], self.lim, self.p.get("watt_limit"))
            elif pt["status"] == "unstable" and pt.get("hash_ghs", 0) <= 0:
                raise Abort("no_hashrate", "the miner reports no hashrate at the starting point (is a pool connected?)")
            else:
                self.log("the starting point itself is not stable or over a limit; continuing from the factory values", "warn")
                d["baseline"] = None
            self.coarse()
            self.fine()
            winners = self.endurance()
            self.finish(winners)
        except Cancelled:
            self.abort_restore("cancelled", "cancelled by user")
        except Abort as exc:
            self.log(f"abort: {exc.message}", "warn")
            if exc.code == "unreachable":
                self.recover_unreachable(exc)
            else:
                self.abort_restore("aborted", exc.message, exc.code)
        except Violation as exc:                                   # sollte durch point() abgefangen sein
            self.abort_restore("aborted", "; ".join(exc.reasons), "limit")
        except Exception as exc:  # noqa: BLE001
            log.exception("autotune crashed")
            self.abort_restore("aborted", f"internal error: {exc}", "internal")
        finally:
            d["finished_at"] = self.t.clock.time()
            self.save()
            self.t.finished(self)

    def apply_choice(self) -> None:
        """Faehrt zu einem ausgewaehlten Ergebnis eines frueheren Laufs, misst kurz nach und stellt sonst die vorherigen Werte wieder her."""
        d = self.d
        f, v = int(self.p["apply_f"]), int(self.p["apply_v"])
        self.phase("apply", f"{f} MHz / {v} mV")
        pt = self.point(f, v, "apply", self.p["settle"], self.p["window"])
        if pt["status"] == "stable":
            d["winner"] = {k: pt.get(k) for k in CHOICE_KEYS}
            d["state"] = "done"
            d["result"] = {"message": "applied the chosen setting", "gain": None}
            self.log(f"chosen setting applied: {f} MHz / {v} mV")
            self.t.store.log(self.t.miner(self.mid), "autotune_done", True, {"winner": d["winner"], "choice": self.p.get("choice"), "original": self.orig})
            if self.p.get("watch_after"):
                self.t.watch_enable(self.mid, f, v, d["id"])
        else:
            self.phase("restore", "")
            self.goto(*self.restore_target(), lower_ok=True)
            d["state"] = "done_no_gain"
            d["result"] = {"message": "the chosen setting was not stable; the previous values were restored", "gain": None}
            self.log(f"{f} MHz / {v} mV was not stable now ({'; '.join(pt.get('reason') or [])}); previous values restored", "warn")
            self.t.store.log(self.t.miner(self.mid), "autotune_done", True, {"winner": None, "choice": self.p.get("choice"), "original": self.orig})
            self.t.drop_backup_if_equal(self.mid, self.orig)
        d["phase"], d["phase_detail"] = "finished", ""

    def preflight(self) -> None:
        d = self.d
        self.phase("preflight", "")
        info = self.read()
        self.first_info = info
        prof = profile_for(info)
        if prof is None:
            raise Abort("unsupported_chip", f"unknown ASIC model {info.get('ASICModel')}")
        self.prof = prof
        self.stock = stock_point(info, prof)
        cf, cv = int(round(_num(info.get("frequency")) or 0)), int(round(_num(info.get("coreVoltage")) or 0))
        self.orig = d["original"]
        in_range = prof.f_min <= cf <= self.rng["hard"]["f_max"] and prof.v_min <= cv <= self.rng["hard"]["v_max"]
        bad_now = violations(info, self.lim)
        if bad_now or not in_range:
            self.safe = self.stock
            self.reference = self.stock
            self.log("the miner is outside the limits or ranges right now; starting from the factory values "
                     f"({self.stock[0]} MHz / {self.stock[1]} mV)" + (f" – {'; '.join(bad_now)}" if bad_now else ""), "warn")
        else:
            self.safe = (cf, cv)
            self.reference = (cf, cv)
        if self.reference[0] > self.rng["f_max"] or self.reference[1] > self.rng["v_max"]:
            self.reference = (min(self.reference[0], self.rng["f_max"]), min(self.reference[1], self.rng["v_max"]))
            self.safe = self.reference
        d["reference"] = {"f": self.reference[0], "v": self.reference[1], "original_in_use": self.reference == (cf, cv)}
        stop = firmware_stopped(info)
        if stop:
            raise Abort("firmware_stopped", stop)
        if (_num(info.get("hashRate")) or 0) <= 0:
            raise Abort("no_hashrate", "the miner reports no hashrate; start it and connect a pool first")
        self.log(f"start: {info.get('ASICModel')} {info.get('hostname') or ''}, limits chip {min(self.lim['max_temp'], ABS_CHIP_TEMP)} °C, "
                 f"VR {min(self.lim['max_vr_temp'], ABS_VR_TEMP)} °C, power {self.lim['max_power']} W")
        if "overclockEnabled" in info and not info.get("overclockEnabled"):
            if not self.p.get("enable_overclock"):
                raise Abort("overclock_disabled", "overclocking is switched off in the miner and was not confirmed")
            with self.t.service._lock(self.mid):
                self.t.client.patch(self.host, coerce(info, {"overclockEnabled": 1}))
            self.log("overclocking switched on in the miner (it was off)")

    def finish(self, winners: list[dict]) -> None:
        d = self.d
        base = d.get("baseline")
        best = max(winners, key=lambda p: p["score"]) if winners else None
        orig = self.orig
        gain = None
        if best and base:
            gain = {"hash_pct": round(100 * (best["hash_ghs"] / base["hash_ghs"] - 1), 1),
                    "power_pct": round(100 * (best["power_w"] / base["power_w"] - 1), 1),
                    "eff_pct": round(100 * (base["eff_jth"] / best["eff_jth"] - 1), 1) if best.get("eff_jth") and base.get("eff_jth") else None}
        better = bool(best) and (not base or best["score"] > 1.01 * score(self.p["goal"], base, base, self.lim, self.p.get("watt_limit")))
        if better and best:
            self.phase("apply", f"{best['f']} MHz / {best['v']} mV")
            self.goto(best["f"], best["v"])
            d["winner"] = {k: best.get(k) for k in ("f", "v", "hash_ghs", "power_w", "eff_jth", "temp_max", "vr_max", "ratio", "score")}
            d["state"] = "done"
            d["result"] = {"message": "applied the best tested setting", "gain": gain}
            self.log(f"winner applied: {best['f']} MHz / {best['v']} mV")
            self.t.store.log(self.t.miner(self.mid), "autotune_done", True, {"winner": d["winner"], "gain": gain, "original": orig})
            if self.p.get("watch_after"):
                self.t.watch_enable(self.mid, best["f"], best["v"], d["id"])
        else:
            self.phase("restore", "")
            self.goto(*self.restore_target(), lower_ok=True)
            d["state"] = "done_no_gain"
            d["result"] = {"message": "no better setting found; the starting values stay", "gain": gain}
            self.log("no better setting than the starting point; original values restored" if base else "no stable setting found; original values restored")
            self.t.store.log(self.t.miner(self.mid), "autotune_done", True, {"winner": None, "original": orig})
            self.t.drop_backup_if_equal(self.mid, orig)
        d["phase"], d["phase_detail"] = "finished", ""

    def restore_target(self) -> tuple[int, int]:
        return int(self.orig["frequency"]), int(self.orig["coreVoltage"])

    def abort_restore(self, state: str, message: str, code: str = "") -> None:
        d = self.d
        d["abort"] = {"code": code or state, "message": message}
        self.phase("restore", "")
        try:
            self.cancel.clear()
            self.goto(*self.restore_target(), lower_ok=True)
            if self.orig.get("overclockEnabled") is not None and "overclockEnabled" in self.first_info and not same(self.first_info.get("overclockEnabled"), 1):
                with self.t.service._lock(self.mid):
                    self.t.client.patch(self.host, coerce(self.first_info, {"overclockEnabled": 0}))
            d["state"] = state
            self.log(f"original values restored ({self.orig['frequency']} MHz / {self.orig['coreVoltage']} mV)")
            self.t.store.log(self.t.miner(self.mid), "autotune_abort", True, {"reason": message, "code": code or state, "restored": self.orig})
        except (Abort, Cancelled) as exc:
            if getattr(exc, "code", "") == "unreachable":
                self.recover_unreachable(exc)  # type: ignore[arg-type]
                return
            d["state"] = "aborted"
            d["abort"]["message"] += f" – restoring failed: {getattr(exc, 'message', exc)}"
            self.t.store.log(self.t.miner(self.mid), "autotune_abort", False, {"reason": message, "restore_error": str(exc)})
        d["phase"], d["phase_detail"] = "finished", ""
        self.t.drop_backup_if_equal(self.mid, self.orig)

    def recover_unreachable(self, exc: Abort) -> None:
        """Miner nicht erreichbar: weiter versuchen, die Originalwerte zurueckzuschreiben (bis zu 15 Minuten)."""
        d = self.d
        d["state"], d["abort"] = "recovering", {"code": "unreachable", "message": exc.message}
        self.phase("recover", "")
        self.log("the miner is not reachable; trying to restore the original values every 30 seconds", "warn")
        self.t.store.log(self.t.miner(self.mid), "autotune_abort", False, {"reason": exc.message, "code": "unreachable", "original": self.orig})
        waited = 0.0
        while waited < RESTORE_RETRY_SECONDS and not self.t.stopping.is_set() and not self.cancel.is_set():
            self.t.clock.sleep(30, self.cancel)
            waited += 30
            try:
                self.t.client.info(self.host, timeout=5)
            except MinerError:
                continue
            try:
                self.cancel.clear()
                self.goto(*self.restore_target(), lower_ok=True)
                d["state"] = "aborted"
                d["abort"]["message"] += " – the miner came back and the original values were restored"
                self.log("the miner is back; original values restored")
                self.t.store.log(self.t.miner(self.mid), "autotune_restore", True, {"restored": self.orig})
                d["phase"] = "finished"
                return
            except (Abort, Cancelled):
                continue
        d["state"] = "unreachable"
        d["phase"] = "finished"
        self.log("the miner stayed unreachable; see the rescue instructions", "warn")


# ======================================================================= Verwaltung
class AutoTuner:
    def __init__(self, service: Any, clock: Any = None, time_scale: float = 1.0):
        self.service = service
        self.store = service.store
        self.client: AxeOSClient = service.client
        self.clock = clock or RealClock()
        self.time_scale = time_scale          # nur fuer Tests (Dauertest kuerzen); die API erlaubt 30-60 Minuten
        self.sessions: dict[int, Session] = {}
        self.threads: dict[int, threading.Thread] = {}
        self.lock = threading.RLock()
        self.stopping = threading.Event()
        self._watch_thread: threading.Thread | None = None

    # ---------------------------------------------------------------- Hilfen
    def miner(self, mid: int) -> dict | None:
        return self.store.miner(mid)

    def is_busy(self, mid: int) -> bool:
        with self.lock:
            s = self.sessions.get(mid)
            return bool(s and s.d["state"] in ACTIVE_STATES)

    def drop_backup_if_equal(self, mid: int, orig: dict) -> None:
        m = self.store.miner(mid)
        if m and m.get("tuning_backup") and all(same((m["tuning_backup"] or {}).get(k), orig.get(k)) for k in ("frequency", "coreVoltage")):
            self.store.update_miner(mid, tuning_backup=None, guard_hits=0)

    def finished(self, s: Session) -> None:
        with self.lock:
            if self.sessions.get(s.mid) is s and s.d["state"] not in ACTIVE_STATES:
                pass                                           # Sitzung bleibt fuer die Anzeige, bis ein neuer Lauf startet

    # ---------------------------------------------------------------- Start
    def start(self, m: dict, params: dict, limits: dict, ranges: dict, version: str, ack: dict) -> dict:
        info = m.get("info") or {}
        with self.lock:
            if self.is_busy(m["id"]):
                raise RuntimeError("busy")
            if sum(1 for s in self.sessions.values() if s.d["state"] in ACTIVE_STATES) >= MAX_RUNS_PARALLEL:
                raise RuntimeError("too_many")
            orig = {k: info.get(k) for k in ("frequency", "coreVoltage", "overclockEnabled") if k in info}
            data = {
                "id": 0, "miner_id": m["id"], "miner_name": m["name"], "state": "queued", "phase": "queued", "phase_detail": "",
                "goal": params["goal"], "params": params, "limits": limits, "ranges": ranges, "original": orig, "reference": None,
                "baseline": None, "points": [], "candidates": [], "winner": None, "result": None, "abort": None, "log": [],
                "current": None, "progress": {}, "version": version, "ack": ack, "created_at": self.clock.time(),
                "started_at": None, "finished_at": None, "ambient_c": params.get("ambient_c"),
                "firmware": {"asic": info.get("ASICModel"), "board": info.get("boardVersion") or info.get("deviceModel"),
                             "version": info.get("version")},
            }
            data["id"] = self.store.save_run(data)
            s = Session(self, data)
            s.host = m["host"]
            self.sessions[m["id"]] = s
        # Sicherung: Setup und Originalwerte (damit die vorhandene Schutzwache und "Zuruecksetzen" mitwirken)
        try:
            self.service.take_snapshot(m["id"], {"name": f"Vor Auto-Tune #{data['id']}"})
        except Exception as exc:  # noqa: BLE001
            s.log(f"could not save a setup before the run: {exc}", "warn")
        self.store.update_miner(m["id"], tuning_backup={k: v for k, v in orig.items() if v is not None}, guard_hits=0)
        self.store.log(m, "autotune_start", True, {"run": data["id"], "goal": params["goal"], "original": orig, "ranges": {k: v for k, v in ranges.items() if k != "hard"}})
        th = threading.Thread(target=s.run, name=f"autotune-{m['id']}", daemon=True)
        self.threads[m["id"]] = th
        th.start()
        return data

    def cancel(self, mid: int) -> bool:
        with self.lock:
            s = self.sessions.get(mid)
        if s and s.d["state"] in ACTIVE_STATES:
            s.cancel.set()
            return True
        return False

    def brief(self, mid: int) -> dict | None:
        """Kleine Kennzahlen des laufenden/letzten Laufs, ohne den ganzen Lauf zu kopieren."""
        with self.lock:
            s = self.sessions.get(mid)
        if not s:
            return None
        d = s.d
        return {"state": d["state"], "phase": d["phase"], "id": d["id"], "progress": dict(d.get("progress") or {})}

    def run_data(self, mid: int) -> dict | None:
        with self.lock:
            s = self.sessions.get(mid)
        return snapshot(s.d) if s else None

    def shutdown(self, wait: float = 8.0) -> None:
        """Beim Beenden: laufende Laeufe abbrechen und die Originalwerte zurueckschreiben (soweit die Zeit reicht)."""
        self.stopping.set()
        with self.lock:
            sessions = list(self.sessions.values())
        for s in sessions:
            s.cancel.set()
        end = time.time() + wait
        for th in list(self.threads.values()):
            th.join(max(0.0, end - time.time()))

    def join(self, mid: int | None = None, timeout: float = 30) -> None:
        for k, th in list(self.threads.items()):
            if mid is None or k == mid:
                th.join(timeout)

    # ---------------------------------------------------------------- Neustart des Dienstes
    def recover(self) -> None:
        """Nach einem Neustart: Laeufe, die mittendrin endeten, als unterbrochen markieren und die Originalwerte zurueckschreiben."""
        for run in self.store.runs(states=ACTIVE_STATES):
            m = self.store.miner(run["miner_id"])
            run["state"], run["phase"] = "interrupted", "finished"
            run["abort"] = {"code": "interrupted", "message": "ControlMyMiner was restarted during the run"}
            self.store.save_run(run)
            if m is None:
                continue
            threading.Thread(target=self._recover_one, args=(m, run), daemon=True, name=f"autotune-recover-{m['id']}").start()

    def _recover_one(self, m: dict, run: dict) -> None:
        orig = run.get("original") or {}
        if "frequency" not in orig or "coreVoltage" not in orig:
            return
        s = Session(self, run)
        s.host, s.orig = m["host"], orig
        s.rng = run["ranges"]
        s.lim = run["limits"]
        s.cancel = threading.Event()
        waited = 0.0
        while waited < RESTORE_RETRY_SECONDS and not self.stopping.is_set():
            try:
                info = self.client.info(m["host"], timeout=5)
                s.first_info = info
                s.goto(int(orig["frequency"]), int(orig["coreVoltage"]), lower_ok=True)
                run["log"].append({"ts": self.clock.time(), "level": "info", "msg": "original values restored after the restart"})
                self.store.save_run(run)
                self.store.log(m, "autotune_restore", True, {"restored": orig, "run": run["id"]})
                self.drop_backup_if_equal(m["id"], orig)
                return
            except (Abort, Cancelled, MinerError):
                self.clock.sleep(30)
                waited += 30
        self.store.log(m, "autotune_restore", False, {"restored": orig, "run": run["id"], "error": "miner unreachable"})

    # ---------------------------------------------------------------- Waechter
    def watch_enable(self, mid: int, f: int, v: int, run_id: int | None = None) -> None:
        self.store.save_watch(mid, {"enabled": True, "f_set": f, "v": v, "f_ceiling": f, "blocked_f": None, "blocked_until": 0,
                                    "last_change": self.clock.time(), "cool_since": None, "run": run_id, "alarm": None, "hot_ticks": 0,
                                    "events": []})

    def watch_disable(self, mid: int, why: str = "") -> None:
        w = self.store.watch(mid)
        if w:
            w["enabled"] = False
            if why:
                w["alarm"] = why
            self.store.save_watch(mid, w)

    def start_watch_loop(self, interval: float = 30.0) -> None:
        def loop() -> None:
            while not self.stopping.wait(interval):
                try:
                    self.watch_tick()
                except Exception:  # noqa: BLE001
                    log.exception("watch tick failed")
        self._watch_thread = threading.Thread(target=loop, name="autotune-watch", daemon=True)
        self._watch_thread.start()

    def watch_tick(self) -> list[dict]:
        out = []
        for w in self.store.watches():
            if not w.get("enabled") or self.is_busy(w["miner_id"]):
                continue
            m = self.store.miner(w["miner_id"])
            if m is None:
                continue
            act = self.watch_step(m, w)
            if act:
                out.append(act)
        return out

    def watch_step(self, m: dict, w: dict) -> dict | None:
        """Eine Entscheidung des Waechters. Gibt die Aktion zurueck (oder None)."""
        now = self.clock.time()
        info = m.get("info") or {}
        if not m.get("last_seen") or time.time() - m["last_seen"] > 90:
            return None                                              # keine frischen Daten
        lim = self.service.limits_of(m)
        prof = profile_for(info)
        if prof is None:
            return None
        cur_f = _num(info.get("frequency"))
        if cur_f is not None and abs(cur_f - w["f_set"]) > 1.5:
            self.watch_disable(m["id"], "frequency was changed by hand; watchdog switched off")
            self.store.log(m, "autotune_watch", True, {"event": "disabled", "reason": "frequency changed by hand"})
            return {"miner": m["id"], "event": "disabled"}
        chip = min(lim["max_temp"], ABS_CHIP_TEMP)
        vr = min(lim["max_vr_temp"], ABS_VR_TEMP)
        temp = max([x for x in (_num(info.get("temp")), _num(info.get("temp2"))) if x is not None], default=None)
        vrt = max([x for x in (_num(info.get("vrTemp")), _num(info.get("vrTempInt"))) if x is not None], default=None)
        power = _num(info.get("power"))
        exp = expected_ghs(info)
        hr = _num(info.get("hashRate"))
        ratio = hr / exp if hr is not None and exp else None
        since = now - w["last_change"]
        over = bool(violations(info, lim))
        warm = (temp is not None and temp >= chip - 2) or (vrt is not None and vrt >= vr - 3) or (power is not None and power >= lim["max_power"])
        weak = ratio is not None and since > 150 and ratio < RATIO_MIN - 0.02 and (hr or 0) > 0
        floor = max(prof.f_min, int(prof.stock_f * 0.8))
        if (over or ((warm or weak) and since >= 120)) and w["f_set"] > floor:
            new_f = max(floor, w["f_set"] - FINE_F * (2 if over else 1))
            res = self.service._write(m, {"frequency": new_f}, "autotune_watch", False,
                                      {"event": "lower", "from": w["f_set"], "reason": "over limit" if over else ("warm" if warm else "hashrate low")})
            if res["ok"]:
                w.update(f_set=new_f, last_change=now, cool_since=None, blocked_f=min(w["blocked_f"] or w["f_set"], w["f_set"]),
                         blocked_until=now + 6 * 3600)
                self._watch_event(w, now, f"lowered to {new_f} MHz")
                self.store.save_watch(m["id"], w)
                return {"miner": m["id"], "event": "lower", "f": new_f}
            return None
        if over and w["f_set"] <= floor:
            w["alarm"] = "limit exceeded at the lowest watchdog frequency; the safety guard resets the original values"
            self.store.save_watch(m["id"], w)
            return {"miner": m["id"], "event": "alarm"}
        cool = (temp is None or temp <= chip - 8) and (vrt is None or vrt <= vr - 10) and (power is None or power <= 0.95 * lim["max_power"]) \
            and (ratio is None or ratio >= 0.97)
        if cool and not warm:
            if w.get("cool_since") is None:
                w["cool_since"] = now
                self.store.save_watch(m["id"], w)
            elif now - w["cool_since"] >= 30 * 60 and since >= 15 * 60 and w["f_set"] < w["f_ceiling"]:
                new_f = min(w["f_ceiling"], w["f_set"] + FINE_F)
                blocked = w.get("blocked_f") is not None and now < w.get("blocked_until", 0) and new_f >= w["blocked_f"]
                if not blocked:
                    res = self.service._write(m, {"frequency": new_f}, "autotune_watch", False, {"event": "raise", "from": w["f_set"], "reason": "cool"})
                    if res["ok"]:
                        w.update(f_set=new_f, last_change=now, cool_since=now)
                        self._watch_event(w, now, f"raised to {new_f} MHz")
                        self.store.save_watch(m["id"], w)
                        return {"miner": m["id"], "event": "raise", "f": new_f}
        else:
            if w.get("cool_since") is not None:
                w["cool_since"] = None
                self.store.save_watch(m["id"], w)
        return None

    @staticmethod
    def _watch_event(w: dict, now: float, text: str) -> None:
        w.setdefault("events", []).append({"ts": now, "text": text})
        del w["events"][:-30]


# ======================================================================= Voranzeige / Pruefung vor dem Start
def preview(m: dict, lim: dict, expert: bool, want: dict | None = None, preset: str = "thorough", endurance_minutes: int = 30) -> dict:
    info = m.get("info") or {}
    problems: list[str] = []
    warnings: list[str] = []
    prof = profile_for(info)
    out: dict[str, Any] = {"miner_id": m["id"], "name": m["name"], "asic": info.get("ASICModel"), "board": info.get("boardVersion") or info.get("deviceModel"),
                           "firmware": info.get("version"), "limits": lim}
    if m.get("last_error") or not info:
        problems.append("offline")
    if prof is None:
        problems.append("unsupported_chip")
    elif "frequency" not in info or "coreVoltage" not in info or not _num(info.get("smallCoreCount")):
        problems.append("no_tuning_fields")
    if info and (_num(info.get("hashRate")) or 0) <= 0:
        problems.append("no_hashrate")
    if info and firmware_stopped(info):
        problems.append("firmware_stopped")
    if prof is not None and info:
        rng = ranges_for(info, prof, expert, want)
        sf, sv = stock_point(info, prof)
        out.update(ranges=rng, stock={"f": sf, "v": sv}, current={"f": info.get("frequency"), "v": info.get("coreVoltage")},
                   needs_overclock_enable=("overclockEnabled" in info and not info.get("overclockEnabled")))
        if rng["f_min"] > rng["f_max"] or rng["v_min"] > rng["v_max"]:
            problems.append("empty_range")
        bad = violations(info, lim)
        if bad:
            warnings.append("over_limit_now: " + "; ".join(bad))
        pr = PRESETS.get(preset, PRESETS["thorough"])
        n_volts = len(coarse_voltages(rng["v_min"], rng["v_max"], sv))
        per = pr["settle"] + pr["window"] + 4 * RAMP_WAIT
        points = 1 + n_volts * 4 + 20
        out["estimate_minutes"] = round((points * per) / 60 + endurance_minutes * 3 + 5)
    out["problems"], out["warnings"] = problems, warnings
    return out


def validate_params(body: dict, lim_ranges: dict | None = None) -> dict:
    """Prueft und ergaenzt die Startparameter. Wirft ValueError(code, text)."""
    goal = body.get("goal", "balanced")
    if goal not in GOALS:
        raise ValueError("goal must be one of " + ", ".join(GOALS))
    preset = body.get("preset", "thorough")
    if preset not in PRESETS:
        raise ValueError("preset must be thorough or quick")
    try:
        minutes = int(body.get("endurance_minutes", 30))
    except (TypeError, ValueError):
        raise ValueError("endurance_minutes must be a whole number") from None
    if not 30 <= minutes <= 60:
        raise ValueError("endurance_minutes must be between 30 and 60")
    watt = _num(body.get("watt_limit"))
    if goal == "watt" and (watt is None or watt <= 0):
        raise ValueError("a watt limit is required for the goal 'watt'")
    amb = _num(body.get("ambient_c"))
    if amb is not None and not -20 <= amb <= 60:
        raise ValueError("ambient_c must be between -20 and 60")
    pmin, pmax = _num(body.get("power_min")), _num(body.get("power_max"))
    if pmin is not None and pmin <= 0 or pmax is not None and pmax <= 0:
        raise ValueError("power_min and power_max must be positive")
    if pmin is not None and pmax is not None and pmin >= pmax:
        raise ValueError("power_min must be smaller than power_max")
    out = {"goal": goal, "preset": preset, "power_min": pmin, "power_max": pmax, "endurance_minutes": minutes, "watt_limit": watt if goal == "watt" else None,
           "ambient_c": amb, "enable_overclock": bool(body.get("enable_overclock")), "watch_after": bool(body.get("watch_after", True)),
           "expert": bool(body.get("expert")), **{k: v for k, v in PRESETS[preset].items()}}
    for k in ("f_min", "f_max", "v_min", "v_max"):
        w = _num(body.get(k))
        if w is not None:
            out[k] = int(w)
    return out
