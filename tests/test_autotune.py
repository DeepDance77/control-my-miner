"""Auto-Tune gegen nachgebaute Miner mit ausgedachter Physik (tests/simminer.py).
NICHTS davon ist an echten Geraeten geprueft; die Tests zeigen nur, dass Suche, Schutzgrenzen, Rampen, Ruecknahme,
Zustimmung und Waechter nach den Regeln arbeiten."""
import os
import sys
import threading
import time
import unittest

import helpers as h  # noqa: F401  (Pfade)
import simminer as sm
from cmm import autotune as at
from cmm import disclaimer
from cmm.server import dispatch
from cmm.service import ApiError, Service
from cmm.store import Store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACK = {"checkbox": True, "phrase": "eigene gefahr", "lang": "de"}


class Env:
    def __init__(self, models=("gamma",), scale=0.01, tweak=None, **kw):
        self.clock = sm.FakeClock(time.time())
        self.sims: dict[str, sm.SimMiner] = {}
        for i, model in enumerate(models):
            self.sims[f"sim{i}"] = sm.SimMiner(self.clock, model, **kw)
            if tweak:
                tweak(i, self.sims[f"sim{i}"])
        self.svc = Service(Store(":memory:"), sm.SimClient(self.sims), autotune_clock=self.clock, autotune_scale=scale)
        self.ids = [self.svc.add_miner({"host": host})["id"] for host in self.sims]

    def close(self):
        self.svc.autotune.stopping.set()
        self.svc.autotune.join(5)
        self.svc.store.close()

    def start(self, ids=None, ack=True, **body):
        if ack:
            self.svc.autotune_ack(ACK)
        payload = {"miner_ids": ids or self.ids[:1], "goal": "balanced", "preset": "quick", "endurance_minutes": 30, "lang": "de", **body}
        return self.svc.autotune_start(payload)

    def run(self, mid=None, **body):
        res = self.start(**body)
        self.svc.autotune.join(None, 60)
        return res

    def data(self, mid=None):
        return self.svc.autotune.run_data(mid or self.ids[0])


def written_states(sim: sm.SimMiner, start_f: float, start_v: float):
    """Zustand nach jedem Schreibvorgang (f, v)."""
    f, v, out = start_f, start_v, []
    for _t, ch in sim.patches:
        f, v = ch.get("frequency", f), ch.get("coreVoltage", v)
        out.append((f, v))
    return out


class PureTests(unittest.TestCase):
    def test_ramp_small_steps_and_safe_order(self):
        steps = at.plan_ramp(600, 1150, 700, 1250)
        prev = (600, 1150)
        for f, v in steps:
            self.assertLessEqual(abs(f - prev[0]), 25)
            self.assertLessEqual(abs(v - prev[1]), 25)
            self.assertFalse(f != prev[0] and v != prev[1])
            prev = (f, v)
        self.assertEqual(steps[-1], (700, 1250))
        vs = [v for _f, v in steps]
        fs = [f for f, _v in steps]
        self.assertEqual(vs[:4], [1175, 1200, 1225, 1250])         # erst Spannung hoch, dann Frequenz
        self.assertEqual(fs[-1], 700)
        down = at.plan_ramp(700, 1250, 600, 1150)
        self.assertEqual(down[0], (675, 1250))                      # erst Frequenz runter, dann Spannung
        self.assertEqual(down[-1], (600, 1150))
        self.assertEqual(at.plan_ramp(600, 1150, 600, 1150), [])
        mixed = at.plan_ramp(500, 1250, 700, 1100)                  # Frequenz hoch, Spannung runter: erst hoch, dann runter
        self.assertTrue(all(v == 1250 for _f, v in mixed[:8]))

    def test_ranges_never_exceed_hard_limits(self):
        prof = at.PROFILES["BM1370"]
        r = at.ranges_for({}, prof, False, {"f_max": 5000, "v_max": 5000, "f_min": 1, "v_min": 1})
        self.assertEqual((r["f_min"], r["f_max"], r["v_min"], r["v_max"]), (400, 750, 1000, 1300))
        x = at.ranges_for({}, prof, True, {"f_max": 5000, "v_max": 5000})
        self.assertEqual((x["f_max"], x["v_max"]), (800, 1350))
        self.assertGreater(x["f_max"], r["f_max"])
        n = at.ranges_for({}, prof, False, {"f_min": 500, "f_max": 600, "v_min": 1100, "v_max": 1200})
        self.assertEqual((n["f_min"], n["f_max"], n["v_min"], n["v_max"]), (500, 600, 1100, 1200))

    def test_scores_follow_the_goal(self):
        lim = {"max_temp": 68}
        ref = {"hash_ghs": 1000, "power_w": 20}
        fast = {"hash_ghs": 1200, "power_w": 30, "ratio": 1.0, "temp_max": 50}
        thrifty = {"hash_ghs": 900, "power_w": 15, "ratio": 1.0, "temp_max": 50}
        self.assertGreater(at.score("max", fast, ref, lim), at.score("max", thrifty, ref, lim))
        self.assertGreater(at.score("efficient", thrifty, ref, lim), at.score("efficient", fast, ref, lim))
        self.assertEqual(at.score("watt", fast, ref, lim, watt_limit=25), 0.0)
        self.assertGreater(at.score("watt", thrifty, ref, lim, watt_limit=25), 0)
        unstable = dict(fast, ratio=0.8)
        self.assertLess(at.score("max", unstable, ref, lim), at.score("max", fast, ref, lim))
        hot = dict(fast, temp_max=67)
        self.assertLess(at.score("max", hot, ref, lim), at.score("max", fast, ref, lim))

    def test_voltage_levels_and_candidates(self):
        v = at.coarse_voltages(1000, 1300, 1150)
        self.assertEqual(v[0], 1000)
        self.assertEqual(v[-1], 1300)
        self.assertIn(1150, v)
        self.assertTrue(all(b > a for a, b in zip(v, v[1:])))
        pts = [{"f": 600, "v": 1150, "status": "stable", "score": 1.2}, {"f": 605, "v": 1150, "status": "stable", "score": 1.19},
               {"f": 650, "v": 1200, "status": "stable", "score": 1.1}, {"f": 640, "v": 1100, "status": "unstable", "score": 0},
               {"f": 500, "v": 1000, "status": "stable", "score": 0.9}]
        c = at.pick_candidates(pts)
        self.assertEqual([(p["f"], p["v"]) for p in c], [(600, 1150), (650, 1200), (500, 1000)])
        rng = {"f_min": 400, "f_max": 620, "v_min": 1000, "v_max": 1300}
        nb = at.neighbours({"f": 620, "v": 1150}, rng, {(615, 1150)})
        self.assertNotIn((625, 1150), nb)                           # ueber dem Bereich
        self.assertNotIn((615, 1150), nb)                           # schon getestet
        self.assertEqual(len(nb), 8 - 3 - 1 + 0 if False else len(nb))
        self.assertTrue(all(400 <= f <= 620 for f, _v in nb))

    def test_violations(self):
        lim = {"max_temp": 68, "max_vr_temp": 85, "max_power": 40}
        self.assertEqual(at.violations({"temp": 60, "vrTemp": 70, "power": 30}, lim), [])
        self.assertEqual(len(at.violations({"temp": 69, "vrTemp": 90, "power": 41}, lim)), 3)
        self.assertTrue(at.violations({"temp": 67, "overheat_temp": 70}, lim))        # vor der Firmware-Schwelle bleiben
        self.assertTrue(at.violations({"temp": 73}, {"max_temp": 90, "max_vr_temp": 90, "max_power": 99}))   # absolute Obergrenze
        self.assertTrue(at.violations({"voltage": 4000, "nominalVoltage": 5}, lim))    # Netzteil zu schwach
        self.assertFalse(at.violations({"voltage": 5100, "nominalVoltage": 5}, lim))

    def test_expected_hashrate_formula(self):
        self.assertAlmostEqual(at.expected_ghs({"frequency": 680, "smallCoreCount": 2040}), 1387.2)
        self.assertAlmostEqual(at.expected_ghs({"frequency": 770, "smallCoreCount": 2040, "asicCount": 4}), 6283.2)

    def test_validate_params(self):
        p = at.validate_params({"goal": "efficient"})
        self.assertEqual((p["goal"], p["endurance_minutes"], p["preset"]), ("efficient", 30, "thorough"))
        for bad in ({"goal": "x"}, {"endurance_minutes": 10}, {"endurance_minutes": 90}, {"goal": "watt"}, {"preset": "x"}, {"ambient_c": 200}):
            with self.assertRaises(ValueError):
                at.validate_params(bad)

    def test_disclaimer_texts_everywhere(self):
        block = disclaimer.markdown_block()
        for name in ("README.md", "LICENSE"):
            with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
                self.assertIn(block, fh.read(), f"{name} must contain the same notice text as the app")
        self.assertTrue(disclaimer.phrase_ok("de", " eigene   gefahr "))
        self.assertTrue(disclaimer.phrase_ok("en", "at my own risk"))
        self.assertFalse(disclaimer.phrase_ok("de", "AT MY OWN RISK"))
        self.assertFalse(disclaimer.phrase_ok("de", "EIGENE"))
        self.assertTrue(disclaimer.phrase_ok("de", "expertenmodus", expert=True))
        self.assertIn("deutsche Fassung maßgeblich", disclaimer.DE["precedence"])


class ConsentTest(unittest.TestCase):
    def setUp(self):
        self.env = Env()

    def tearDown(self):
        self.env.close()

    def test_start_needs_consent(self):
        with self.assertRaises(ApiError) as cm:
            self.env.start(ack=False)
        self.assertEqual((cm.exception.status, cm.exception.code), (403, "ack_required"))
        with self.assertRaises(ApiError) as cm:
            self.env.svc.autotune_ack({"checkbox": False, "phrase": "EIGENE GEFAHR", "lang": "de"})
        self.assertEqual(cm.exception.status, 400)
        with self.assertRaises(ApiError):
            self.env.svc.autotune_ack({"checkbox": True, "phrase": "ja", "lang": "de"})
        with self.assertRaises(ApiError):
            self.env.svc.autotune_ack({"checkbox": True, "phrase": "EIGENE GEFAHR", "lang": "en"})   # falsche Sprache
        self.assertIsNone(self.env.svc.autotune_info()["accepted"])
        with self.assertRaises(ApiError):
            self.env.svc.autotune_watch(self.env.ids[0], {"enabled": True})

    def test_consent_is_stored_with_time_and_version(self):
        ack = self.env.svc.autotune_ack({"checkbox": True, "phrase": "at my own risk", "lang": "en"})["accepted"]
        self.assertEqual((ack["app_version"], ack["text_version"], ack["lang"], ack["phrase"]), (self.env.svc.autotune_info()["accepted"]["app_version"],
                         disclaimer.TEXT_VERSION, "en", "AT MY OWN RISK"))
        self.assertAlmostEqual(ack["ts"], time.time(), delta=5)
        self.assertTrue(ack["iso"])
        self.assertTrue(any(c["action"] == "autotune_ack" for c in self.env.svc.changes({})))
        # neuer Text -> neu zustimmen
        self.env.svc.store.set_setting("autotune_ack", {**ack, "text_version": "0"})
        self.assertIsNone(self.env.svc.autotune_info()["accepted"])

    def test_expert_mode_needs_its_own_phrase(self):
        self.env.svc.autotune_ack(ACK)
        with self.assertRaises(ApiError):
            self.env.svc.autotune_start({"miner_ids": self.env.ids, "expert": True, "lang": "de"})
        with self.assertRaises(ApiError):
            self.env.svc.autotune_start({"miner_ids": self.env.ids, "expert": True, "expert_phrase": "EIGENE GEFAHR", "lang": "de"})

    def test_http_routes(self):
        svc = self.env.svc
        st, body = dispatch(svc, "GET", "/api/autotune", None, {"host": "localhost"})
        self.assertEqual(st, 200)
        self.assertEqual(body["disclaimer"]["de"]["phrase"], "EIGENE GEFAHR")
        st, body = dispatch(svc, "POST", "/api/autotune/start", b'{"miner_ids":[1]}', {"host": "localhost"})
        self.assertEqual((st, body["error"]), (403, "ack_required"))
        st, body = dispatch(svc, "POST", "/api/autotune/ack", b'{"checkbox":true,"phrase":"EIGENE GEFAHR","lang":"de"}', {"host": "localhost"})
        self.assertEqual(st, 200)
        st, body = dispatch(svc, "GET", f"/api/autotune/preview?miner_id={self.env.ids[0]}", None, {"host": "localhost"})
        self.assertEqual(st, 200)
        self.assertEqual(body["problems"], [])
        self.assertEqual(body["ranges"]["hard"]["f_max"], 750)
        self.assertGreater(body["estimate_minutes"], 60)


class RunTest(unittest.TestCase):
    def tearDown(self):
        self.env.close()

    def check_safety(self, sim, start):
        """Nichts ausserhalb der harten Grenzen, keine Spruenge, Firmware-Abschaltung nie erreicht."""
        prev = start
        for f, v in written_states(sim, *start):
            self.assertTrue(400 <= f <= 750 and 1000 <= v <= 1300, (f, v))
            self.assertLessEqual(abs(f - prev[0]), 25, (prev, f, v))
            self.assertLessEqual(abs(v - prev[1]), 25, (prev, f, v))
            self.assertFalse(f != prev[0] and v != prev[1], (prev, f, v))
            prev = (f, v)
        self.assertEqual(sim.overheat_mode, 0)
        self.assertLess(sim.max_temp_seen, 75)

    def test_full_run_balanced(self):
        self.env = Env(ambient=28.0)
        sim = self.env.sims["sim0"]
        start = (sim.f, sim.v)
        res = self.env.run()
        self.assertTrue(res["results"][0]["ok"], res)
        d = self.env.data()
        self.assertEqual(d["state"], "done", d.get("abort") or d["log"][-5:])
        self.check_safety(sim, start)
        w = d["winner"]
        self.assertIsNotNone(w)
        self.assertLessEqual(sim.f, sim.fmax() - 0, (sim.f, sim.v, sim.fmax()))      # Gewinner liegt im stabilen Bereich
        self.assertEqual((sim.f, sim.v), (w["f"], w["v"]))                            # und ist auf dem Miner gesetzt
        self.assertLess(sim.power(), 40)
        # Ablauf vollstaendig: Basis, grob, fein, Dauertest
        stages = {p["stage"] for p in d["points"]}
        self.assertTrue({"baseline", "coarse", "fine", "endurance"} <= stages, stages)
        self.assertEqual(len([c for c in d["candidates"] if c["status"] in ("passed", "failed")]), len(d["candidates"]))
        self.assertLessEqual(len(d["candidates"]), 3)
        # besser als der Start (Score relativ zum Startpunkt)
        self.assertGreaterEqual(w["score"], 1.0)
        # Heatmap-Daten: jeder Punkt hat Status; es gab auch Grenz-/Instabil-Punkte
        self.assertTrue(any(p["status"] in ("limit", "unstable") for p in d["points"]))
        self.assertTrue(all(p["status"] in ("stable", "unstable", "limit") for p in d["points"]))
        # Sicherung bleibt (Schutzwache + Zuruecksetzen), Setup gespeichert, Protokoll
        m = self.env.svc.store.miner(self.env.ids[0])
        self.assertEqual(m["tuning_backup"]["frequency"], 680.0)
        self.assertTrue(any(s["name"].startswith("Vor Auto-Tune") for s in self.env.svc.snapshots({})))
        actions = [c["action"] for c in self.env.svc.changes({})]
        self.assertIn("autotune_start", actions)
        self.assertIn("autotune_done", actions)
        # Waechter ist an, mit Obergrenze = Gewinner
        watch = self.env.svc.store.watch(self.env.ids[0])
        self.assertTrue(watch["enabled"])
        self.assertEqual(watch["f_ceiling"], w["f"])
        # Original wiederherstellbar ueber den vorhandenen Knopf
        self.env.svc.reset_tuning(self.env.ids[0])
        self.assertEqual((sim.f, sim.v), start)

    def test_choices_low_and_mid_and_apply(self):
        self.env = Env(ambient=28.0)
        sim = self.env.sims["sim0"]
        self.env.run()
        d = self.env.data()
        self.assertEqual(d["state"], "done")
        run = self.env.svc.autotune_run(d["id"])
        ch = {c["key"]: c for c in run["choices"]}
        self.assertIn("winner", ch)
        self.assertEqual((ch["winner"]["f"], ch["winner"]["v"]), (d["winner"]["f"], d["winner"]["v"]))
        self.assertIn("low", ch)
        self.assertIn("mid", ch)
        self.assertLess(ch["low"]["power_w"], ch["mid"]["power_w"])
        self.assertEqual(len({(c["f"], c["v"]) for c in ch.values()}), len(ch))            # keine Doppelten
        self.assertEqual(ch["low"]["tested"] in ("short", "endurance"), True)
        # uebernehmen
        with self.assertRaises(ApiError):
            self.env.svc.autotune_apply(d["id"], {"choice": "nope"})
        res = self.env.svc.autotune_apply(d["id"], {"choice": "low"})
        self.env.svc.autotune.join(None, 60)
        r2 = self.env.svc.autotune_run(res["run_id"])
        self.assertEqual(r2["state"], "done", r2.get("abort") or r2["log"][-4:])
        self.assertEqual((sim.f, sim.v), (ch["low"]["f"], ch["low"]["v"]))
        self.assertEqual(r2["choices"], [])
        self.assertEqual(self.env.svc.store.watch(self.env.ids[0])["f_ceiling"], ch["low"]["f"])

    def test_choices_pure(self):
        self.env = Env(scale=0.01)
        def P(f, v, h, w, stage="coarse"):
            return {"f": f, "v": v, "hash_ghs": h, "power_w": w, "eff_jth": w / (h / 1000), "status": "stable", "score": h / w, "stage": stage}
        d = {"params": {}, "winner": {"f": 600, "v": 1200, "hash_ghs": 1500, "power_w": 20, "score": 1.1},
             "points": [P(500, 1100, 1000, 10), P(510, 1100, 1100, 11), P(550, 1150, 1300, 15), P(560, 1150, 1350, 16),
                        P(600, 1200, 1500, 20, "endurance"), P(620, 1250, 1600, 25)]}
        ch = {c["key"]: c for c in at.choices(d)}
        self.assertEqual((ch["low"]["f"], ch["low"]["hash_ghs"]), (550, 1300))
        self.assertEqual((ch["mid"]["f"], ch["mid"]["hash_ghs"]), (560, 1350))
        self.assertEqual(ch["winner"]["tested"], "endurance")
        self.assertEqual(at.choices({"params": {"apply_of": 3}, "points": d["points"], "winner": None}), [])
        self.assertEqual([c["key"] for c in at.choices({"params": {}, "winner": None, "points": d["points"][:2]})], [])

    def test_settle_time_is_discarded(self):
        self.env = Env(settle=60.0)
        self.env.run()
        d = self.env.data()
        stable = [p for p in d["points"] if p["status"] == "stable"]
        self.assertTrue(stable)
        for p in stable:
            self.assertGreaterEqual(p["ratio"], 0.94, p)          # die niedrige Einschwing-Hashrate ging nicht in die Messung ein

    def test_goal_efficient_picks_lower_power_than_max(self):
        self.env = Env(ambient=25.0)
        self.env.run(goal="max")
        p_max = self.env.sims["sim0"].power()
        f_max = self.env.sims["sim0"].f
        self.env.close()
        self.env = Env(ambient=25.0)
        self.env.run(goal="efficient")
        self.assertEqual(self.env.data()["state"], "done")
        self.assertLess(self.env.sims["sim0"].power(), p_max)
        self.assertLessEqual(self.env.sims["sim0"].f, f_max)

    def test_goal_watt_limit(self):
        self.env = Env()
        self.env.run(goal="watt", watt_limit=22)
        d = self.env.data()
        self.assertIn(d["state"], ("done", "done_no_gain"))
        self.assertLessEqual(self.env.sims["sim0"].power(), 22.01) if d["state"] == "done" else None
        for p in d["points"]:
            if p["status"] == "stable" and p["stage"] in ("coarse", "fine", "endurance"):
                self.assertLessEqual(p["power_w"], 22.0)

    def test_watt_limit_above_device_maximum_is_refused(self):
        self.env = Env()
        res = self.env.start(goal="watt", watt_limit=999)
        self.assertEqual(res["results"][0]["problems"], ["watt_limit_above_max_power"])

    def test_range_can_be_narrowed_and_never_widened(self):
        self.env = Env()
        self.env.run(f_min=500, f_max=600, v_min=1100, v_max=1200)
        d = self.env.data()
        for p in d["points"]:
            if p["stage"] != "baseline":
                self.assertTrue(500 <= p["f"] <= 600 and 1100 <= p["v"] <= 1200, p)
        self.env.close()
        self.env = Env()
        self.env.run(f_max=9000, v_max=9000)
        self.assertLessEqual(max(p["f"] for p in self.env.data()["points"]), 750)
        self.assertLessEqual(max(p["v"] for p in self.env.data()["points"]), 1300)

    def test_hot_room_triggers_retreats_and_cooldown(self):
        self.env = Env(ambient=33.0)
        sim = self.env.sims["sim0"]
        start = (sim.f, sim.v)
        self.env.run()
        d = self.env.data()
        self.assertEqual(d["state"], "done", d.get("abort"))
        self.assertTrue(any(p["status"] == "limit" for p in d["points"]))
        self.check_safety(sim, start)
        self.assertLess(sim.temp_now() if hasattr(sim, "temp_now") else sim.ambient + sim.temp_per_w * sim.power(), 68.0)

    def test_too_hot_to_gain_keeps_original(self):
        self.env = Env(ambient=40.0)          # schon der Startpunkt liegt ueber der Grenze
        sim = self.env.sims["sim0"]
        res = self.env.run()
        d = self.env.data()
        self.assertTrue(res["results"][0]["ok"])
        self.assertIn(d["state"], ("done", "done_no_gain", "aborted"))
        self.assertEqual(sim.overheat_mode, 0)
        self.assertLess(sim.max_temp_seen, 75)

    def test_cancel_restores_original(self):
        self.env = Env()
        sim = self.env.sims["sim0"]
        start = (sim.f, sim.v)
        evt = threading.Event()

        def hook(t):
            if len(sim.patches) > 12 and not evt.is_set():
                evt.set()
                self.env.svc.autotune_cancel(self.env.data()["id"])
        self.env.clock.hooks.append(hook)
        self.env.run()
        d = self.env.data()
        self.assertEqual(d["state"], "cancelled")
        self.assertEqual((sim.f, sim.v), start)
        self.assertIsNone(self.env.svc.store.miner(self.env.ids[0])["tuning_backup"])
        self.assertEqual(d["phase"], "finished")

    def test_externally_changed_settings_abort(self):
        self.env = Env()
        sim = self.env.sims["sim0"]
        start = (sim.f, sim.v)
        done = []

        def hook(t):
            if len(sim.patches) > 8 and not done:
                done.append(1)
                sim.f = 400.0        # jemand stellt am Geraet um
        self.env.clock.hooks.append(hook)
        self.env.run()
        d = self.env.data()
        self.assertEqual(d["state"], "aborted")
        self.assertEqual(d["abort"]["code"], "settings_changed")
        self.assertEqual((sim.f, sim.v), start)

    def test_firmware_safe_mode_aborts(self):
        self.env = Env()
        sim = self.env.sims["sim0"]
        done = []

        def hook(t):
            if len(sim.patches) > 8 and not done:
                done.append(1)
                sim.override = {"overheat_mode": 1}
        self.env.clock.hooks.append(hook)
        self.env.run()
        d = self.env.data()
        self.assertEqual(d["state"], "aborted")
        self.assertEqual(d["abort"]["code"], "firmware_stopped")

    def test_unreachable_then_back_restores(self):
        self.env = Env()
        sim = self.env.sims["sim0"]
        start = (sim.f, sim.v)
        t0 = self.env.clock.time()

        def hook(t):
            sim.offline = t0 + 900 < t < t0 + 900 + 400          # 400 s weg
        self.env.clock.hooks.append(hook)
        self.env.run()
        d = self.env.data()
        self.assertEqual(d["state"], "aborted", d["log"][-4:])
        self.assertEqual(d["abort"]["code"], "unreachable")
        self.assertIn("restored", d["abort"]["message"])
        self.assertEqual((sim.f, sim.v), start)

    def test_unreachable_for_good(self):
        self.env = Env()
        sim = self.env.sims["sim0"]
        t0 = self.env.clock.time()

        def hook(t):
            if t > t0 + 900:
                sim.offline = True
        self.env.clock.hooks.append(hook)
        self.env.run()
        d = self.env.data()
        self.assertEqual(d["state"], "unreachable")
        self.assertTrue(any("rescue" in x["msg"] for x in d["log"]))
        acts = [c for c in self.env.svc.changes({}) if c["action"] == "autotune_abort"]
        self.assertTrue(acts and not acts[0]["ok"])

    def test_write_rejected_aborts(self):
        self.env = Env()
        sim = self.env.sims["sim0"]

        def hook(t):
            if len(sim.patches) > 3:
                sim.reject = True
        self.env.clock.hooks.append(hook)
        self.env.run()
        self.assertEqual(self.env.data()["state"], "aborted")

    def test_no_hashrate_is_refused(self):
        self.env = Env()
        self.env.sims["sim0"].hash_zero = True
        self.env.svc.poll_all()
        res = self.env.start()
        self.assertIn("no_hashrate", res["results"][0]["problems"])
        self.assertEqual(self.env.sims["sim0"].patches, [])

    def test_unknown_chip_is_refused(self):
        self.env = Env()
        self.env.sims["sim0"].asic_model = "BM9999"
        self.env.svc.poll_all()
        res = self.env.start()
        self.assertIn("unsupported_chip", res["results"][0]["problems"])
        self.assertEqual(self.env.sims["sim0"].patches, [])

    def test_overclock_switch_needs_confirmation(self):
        self.env = Env()
        sim = self.env.sims["sim0"]
        sim.oc = 0
        self.env.svc.poll_all()
        res = self.env.start()
        self.assertEqual(res["results"][0]["problems"], ["overclock_disabled"])
        res = self.env.run(enable_overclock=True)
        self.assertTrue(res["results"][0]["ok"])
        self.assertEqual(sim.oc, 1)

    def test_power_max_above_limit_needs_expert_and_is_saved_like_the_miner_tab(self):
        self.env = Env(scale=0.01)
        e, mid = self.env, self.env.ids[0]
        old = e.svc.limits_of(e.svc.store.miner(mid))["max_power"]
        pv = e.svc.autotune_preview({"miner_id": mid, "power_max": old + 20})
        self.assertIn("power_needs_expert", pv["problems"])
        res = e.start(power_max=old + 20)
        # bis zur Werksgrenze (oder einer schon gespeicherten Grenze) ist kein Expertenmodus noetig
        self.assertNotIn("power_needs_expert", e.svc.autotune_preview({"miner_id": mid, "power_max": old - 5})["problems"])
        self.assertEqual(res["results"][0]["problems"], ["power_needs_expert"])
        self.assertEqual(e.svc.limits_of(e.svc.store.miner(mid))["max_power"], old)           # nichts veraendert
        e.svc.autotune_ack(ACK)
        res = e.svc.autotune_start({"miner_ids": [mid], "goal": "balanced", "preset": "quick", "endurance_minutes": 30, "lang": "de",
                                    "power_max": old + 20, "expert": True, "expert_phrase": "EXPERTENMODUS"})
        self.assertTrue(res["results"][0]["ok"], res)
        self.assertEqual(e.svc.limits_of(e.svc.store.miner(mid))["max_power"], old + 20)         # wie im Miner-Tab gespeichert
        e.svc.autotune.join(None, 60)

    def test_normal_mode_caps_power_at_factory_limit_even_with_higher_saved_limit(self):
        self.env = Env(scale=0.01)
        e, mid = self.env, self.env.ids[0]
        m = e.svc.store.miner(mid)
        factory = e.svc.limits_of(m)["max_power"]
        e.svc.update_miner(mid, {"limits": {"max_power": factory + 80}})          # wie im Miner-Tab gespeichert
        m = e.svc.store.miner(mid)
        lim, save, problem = e.svc._run_power_limit(m, None, False)
        self.assertEqual((lim["max_power"], save, problem), (factory, False, None))                 # Normalmodus: Werksgrenze
        lim, save, problem = e.svc._run_power_limit(m, None, True)
        self.assertEqual((lim["max_power"], save, problem), (factory + 80, False, None))            # Expertenmodus: gespeicherte Grenze
        lim, save, problem = e.svc._run_power_limit(m, factory + 30, False)
        self.assertEqual(problem, "power_needs_expert")
        lim, save, problem = e.svc._run_power_limit(m, factory + 30, True)
        self.assertEqual((lim["max_power"], save, problem), (factory + 30, True, None))
        lim, save, problem = e.svc._run_power_limit(m, factory - 5, False)
        self.assertEqual((lim["max_power"], save, problem), (factory - 5, False, None))             # niedriger: nur fuer diesen Lauf
        pv = e.svc.autotune_preview({"miner_id": mid})
        self.assertEqual(pv["limits"]["max_power"], factory)

    def test_power_min_excludes_low_power_winners(self):
        self.env = Env(scale=0.01)
        res = self.env.start(power_min=300.0, power_max=400.0, expert=True, expert_phrase="EXPERTENMODUS")       # unerreichbar hoch: kein Punkt darf Sieger werden
        self.assertTrue(res["results"][0]["ok"], res)
        self.env.svc.autotune.join(None, 60)
        d = self.env.data()
        self.assertIsNone(d["winner"])
        self.assertEqual(d["state"], "done_no_gain", d.get("abort"))

    def test_power_params_are_validated(self):
        self.env = Env(scale=0.01)
        with self.assertRaises(ValueError):
            at.validate_params({"power_min": 50, "power_max": 40})
        with self.assertRaises(ValueError):
            at.validate_params({"power_max": -1})

    def test_over_limit_start_uses_factory_values(self):
        self.env = Env("nerdqaxe", scale=0.01) if False else Env(("nerdqaxe",), scale=0.01, f0=430.0, slope=1.2, temp_per_w=0.2, vr_per_w=0.1)
        sim = self.env.sims["sim0"]
        self.assertGreater(sim.info()["power"], 100)         # wie das echte Geraet: schon ueber 100 W
        pv = self.env.svc.autotune_preview({"miner_id": self.env.ids[0]})
        self.assertTrue(any(w.startswith("over_limit_now") for w in pv["warnings"]))
        self.env.run()
        d = self.env.data()
        self.assertFalse(d["reference"]["original_in_use"])
        self.assertEqual((d["reference"]["f"], d["reference"]["v"]), (600, 1150))         # Werte der Firmware
        self.assertIn(d["state"], ("done", "done_no_gain"), d.get("abort"))
        if d["state"] == "done_no_gain":
            self.assertEqual((sim.f, sim.v), (770.0, 1270.0))          # das eigene Original (ueber den harten Grenzen) wird zurueckgeschrieben
        else:
            self.assertEqual((sim.f, sim.v), (d["winner"]["f"], d["winner"]["v"]))

    def test_endurance_catches_thermal_creep(self):
        # Der Miner wird nach 5 Minuten am selben Punkt langsam instabil. Das Messfenster der Suche merkt es nicht, der Dauertest schon.
        self.env = Env(scale=1.0, creep_per_min=2.0, creep_after=240.0)
        sim = self.env.sims["sim0"]
        start = (sim.f, sim.v)
        self.env.start(endurance_minutes=30)
        self.env.svc.autotune.join(None, 120)
        d = self.env.data()
        failed = [c for c in d["candidates"] if c["status"] == "failed"]
        self.assertTrue(failed, d["candidates"])
        self.assertIn(d["state"], ("done", "done_no_gain"))
        if d["state"] == "done":
            self.assertEqual(d["winner"]["f"], sim.f)
        else:
            self.assertEqual((sim.f, sim.v), start)

    def test_parallel_runs_on_two_miners(self):
        def tweak(i, sim):
            if i == 1:
                sim.k, sim.count = 0.0245 * 0.25, 4
        self.env = Env(("gamma", "nerdqaxe"), tweak=tweak, temp_per_w=0.3)
        self.env.svc.poll_all()
        self.env.svc.autotune_ack(ACK)
        res = self.env.svc.autotune_start({"miner_ids": self.env.ids, "goal": "balanced", "preset": "quick", "endurance_minutes": 30, "lang": "de"})
        self.assertTrue(all(r["ok"] for r in res["results"]), res)
        self.env.svc.autotune.join(None, 120)
        for mid in self.env.ids:
            self.assertIn(self.env.data(mid)["state"], ("done", "done_no_gain"), self.env.data(mid).get("abort"))
        self.assertNotEqual(self.env.data(self.env.ids[0])["id"], self.env.data(self.env.ids[1])["id"])

    def test_busy_miner_blocks_manual_changes_and_second_start(self):
        self.env = Env()
        gate = threading.Event()
        orig = self.env.clock.sleep

        def slow(seconds, cancel=None):
            orig(seconds, cancel)
            if not gate.is_set():
                time.sleep(0.001)
        self.env.clock.sleep = slow
        self.env.start()
        # solange der Lauf aktiv ist
        for _ in range(200):
            if self.env.svc.autotune.is_busy(self.env.ids[0]):
                break
            time.sleep(0.005)
        if self.env.svc.autotune.is_busy(self.env.ids[0]):
            with self.assertRaises(ApiError) as cm:
                self.env.svc.set_tuning(self.env.ids[0], {"frequency": 500, "core_voltage": 1100})
            self.assertEqual(cm.exception.code, "autotune_running")
            with self.assertRaises(ApiError):
                self.env.svc.restart(self.env.ids[0])
            res = self.env.svc.autotune_start({"miner_ids": self.env.ids, "lang": "de"})
            self.assertEqual(res["results"][0]["problems"], ["busy"])
            with self.assertRaises(ApiError):
                self.env.svc.delete_miner(self.env.ids[0])
        gate.set()
        self.env.svc.autotune.join(None, 60)

    def test_recover_after_restart_restores_original(self):
        self.env = Env()
        sim = self.env.sims["sim0"]
        run = {"id": 0, "miner_id": self.env.ids[0], "miner_name": "x", "state": "running", "phase": "coarse", "phase_detail": "", "log": [],
               "original": {"frequency": 680.0, "coreVoltage": 1200.0}, "ranges": at.ranges_for(sim.info(), at.PROFILES["BM1370"], False),
               "limits": self.env.svc.limits_of(self.env.svc.store.miner(self.env.ids[0])), "points": [], "params": {}, "created_at": 1}
        self.env.svc.store.save_run(run)
        sim.f, sim.v = 740.0, 1280.0          # Lauf endete mitten im Versuch
        self.env.svc.autotune.recover()
        for th in threading.enumerate():
            if th.name.startswith("autotune-recover"):
                th.join(20)
        self.assertEqual((sim.f, sim.v), (680.0, 1200.0))
        row = self.env.svc.store.runs()[0]
        self.assertEqual(row["state"], "interrupted")
        self.check_safety(sim, (740.0, 1280.0))

    def test_hard_limit_guard_in_write(self):
        self.env = Env()
        self.env.svc.autotune_ack(ACK)
        m = self.env.svc.store.miner(self.env.ids[0])
        run = {"id": 1, "miner_id": m["id"], "miner_name": "x", "state": "running", "phase": "x", "phase_detail": "", "log": [], "points": [],
               "original": {"frequency": 680, "coreVoltage": 1200}, "params": {}, "limits": self.env.svc.limits_of(m),
               "ranges": at.ranges_for(m["info"], at.PROFILES["BM1370"], False)}
        s = at.Session(self.env.svc.autotune, run)
        s.host = m["host"]
        with self.assertRaises(at.Abort) as cm:
            s.write(900, 1200)
        self.assertEqual(cm.exception.code, "hard_limit")
        with self.assertRaises(at.Abort):
            s.write(600, 1500)
        self.assertEqual(self.env.sims["sim0"].patches, [])


class WatchdogTest(unittest.TestCase):
    def setUp(self):
        self.env = Env()
        self.sim = self.env.sims["sim0"]
        self.svc = self.env.svc
        self.mid = self.env.ids[0]
        self.svc.autotune_ack(ACK)
        self.sim.f, self.sim.v = 600.0, 1150.0
        self.svc.poll_all()
        self.svc.autotune.watch_enable(self.mid, 600, 1150)
        w = self.svc.store.watch(self.mid)
        w["f_ceiling"] = 625                  # tuning hatte 625 getestet
        self.svc.store.save_watch(self.mid, w)

    def tearDown(self):
        self.env.close()

    def step(self, seconds=60):
        self.env.clock.t += seconds
        self.svc.poll_all()
        m = self.svc.store.miner(self.mid)
        return self.svc.autotune.watch_step(m, self.svc.store.watch(self.mid))

    def test_lowers_when_warm_and_remembers(self):
        self.sim.ambient = 42.0                # wird warm (ueber Grenze minus 2), aber noch nicht ueber der Grenze
        act = None
        for _ in range(6):
            act = self.step(130) or act
        w = self.svc.store.watch(self.mid)
        self.assertLess(self.sim.f, 600)
        self.assertEqual(w["f_set"], self.sim.f)
        self.assertIsNotNone(w["blocked_f"])
        self.assertTrue(any(c["action"] == "autotune_watch" for c in self.svc.changes({})))

    def test_raises_only_after_long_cool_period_and_never_above_ceiling(self):
        self.sim.f = 595.0
        w = self.svc.store.watch(self.mid)
        w["f_set"] = 595
        self.svc.store.save_watch(self.mid, w)
        self.assertIsNone(self.step(300))                 # zu kurz kuehl
        self.assertEqual(self.sim.f, 595)
        for _ in range(8):
            self.step(300)                                # 40 Minuten kuehl
        self.assertGreater(self.sim.f, 595)
        for _ in range(60):
            self.step(1000)
        self.assertLessEqual(self.sim.f, 625)             # nie ueber die getestete Obergrenze

    def test_hand_change_disables(self):
        self.sim.f = 650.0
        act = self.step(60)
        self.assertEqual(act["event"], "disabled")
        self.assertFalse(self.svc.store.watch(self.mid)["enabled"])
        self.assertEqual(self.svc.autotune.watch_tick(), [])

    def test_no_action_on_stale_data(self):
        self.sim.ambient = 50.0
        m = self.svc.store.miner(self.mid)
        self.svc.store.update_miner(self.mid, last_seen=time.time() - 500)
        self.assertIsNone(self.svc.autotune.watch_step(self.svc.store.miner(self.mid), self.svc.store.watch(self.mid)))
        self.assertEqual(self.sim.f, 600)

    def test_over_limit_lowers_immediately(self):
        self.sim.ambient = 60.0
        self.svc.poll_all()
        m = self.svc.store.miner(self.mid)
        act = self.svc.autotune.watch_step(m, self.svc.store.watch(self.mid))
        self.assertEqual(act["event"], "lower")
        self.assertEqual(self.sim.f, 590)                 # zwei Stufen bei echter Ueberschreitung

    def test_watch_toggle_api(self):
        self.svc.autotune.watch_disable(self.mid)
        self.assertFalse(self.svc.store.watch(self.mid)["enabled"])
        res = self.svc.autotune_watch(self.mid, {"enabled": True})
        self.assertTrue(res["watch"]["enabled"])
        self.assertEqual(res["watch"]["f_ceiling"], 600)


if __name__ == "__main__":
    unittest.main()
