import time
import unittest

import helpers as h
from cmm.axeos import AxeOSClient
from cmm.service import ApiError, Service, parse_pool_url
from cmm.store import Store

BTC = "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw"
DGB = "DAzY8UGC1uKqAYuzVCrgYgkekutP6PtRhh"


class ServiceTest(unittest.TestCase):
    def setUp(self):
        self.fleet = h.Fleet()
        self.gamma, self.gamma_host = self.fleet.add("gamma")
        self.nerd, self.nerd_host = self.fleet.add("nerdqaxe")
        self.svc = Service(Store(":memory:"), AxeOSClient(timeout=2))

    def tearDown(self):
        self.fleet.close()
        self.svc.store.close()

    def add_pools(self):
        btc = self.svc.create_pool({"name": "BTC lokal", "coin": "BTC", "url": "stratum+tcp://192.168.1.10:9876", "user": f"{BTC}.gamma"})
        dgb = self.svc.create_pool({"name": "DGB lokal", "coin": "DGB", "url": "192.168.1.10", "port": 9877, "user": f"{DGB}.w", "password": "x"})
        return btc, dgb

    def test_add_miner_and_overview(self):
        m = self.svc.add_miner({"host": "http://" + self.gamma_host + "/"})
        self.assertEqual(m["name"], "bitaxe-gamma")
        self.assertEqual(m["asic"], "BM1370")
        self.assertTrue(m["online"])
        self.assertAlmostEqual(m["hashrate_ghs"], 1071.0)
        self.assertEqual(m["limits"]["max_frequency"], 625)
        self.assertEqual(m["limits"]["max_power"], 25)
        with self.assertRaises(ApiError) as cm:
            self.svc.add_miner({"host": self.gamma_host})
        self.assertEqual(cm.exception.code, "exists")
        n = self.svc.add_miner({"host": self.nerd_host, "name": "Nerd"})
        self.assertEqual(n["limits"]["max_power"], 100)
        ov = self.svc.overview()
        self.assertEqual(ov["totals"]["online"], 2)
        self.assertNotIn("ssid", self.svc.miner_detail(m["id"])["info"])
        self.assertNotIn("wifiPass", self.svc.store.miner(m["id"])["info"])

    def test_add_unreachable(self):
        with self.assertRaises(ApiError) as cm:
            self.svc.add_miner({"host": "127.0.0.1:1"})
        self.assertEqual(cm.exception.status, 502)
        with self.assertRaises(ApiError):
            self.svc.add_miner({"host": "evil host/x"})

    def test_pool_validation(self):
        self.assertEqual(parse_pool_url("stratum+tcp://pool.local:3333", None), ("pool.local", 3333))
        with self.assertRaises(ApiError) as cm:
            self.svc.create_pool({"name": "x", "coin": "BTC", "url": "a", "port": 1, "user": DGB})
        self.assertEqual(cm.exception.code, "bad_address")
        p = self.svc.create_pool({"name": "x", "coin": "BCH2", "url": "a", "port": 1, "user": "whatever.w"})
        self.assertNotIn("password", p)
        self.assertTrue(p["password_set"])          # Standard "x"
        p2 = self.svc.update_pool(p["id"], {"name": "y", "coin": "BCH2", "url": "a", "port": 2, "user": "w"})
        self.assertEqual(self.svc.store.pool(p2["id"])["password"], "x")   # leer gelassen = behalten

    def test_assign_main_and_fallback_with_restart(self):
        btc, dgb = self.add_pools()
        m = self.svc.add_miner({"host": self.gamma_host})
        r = self.svc.assign_pools({"miner_ids": [m["id"]], "main_pool_id": btc["id"], "fallback_pool_id": dgb["id"]})["results"][0]
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["restarted"])
        self.assertEqual(self.gamma.restarts, 1)
        st = self.gamma.state
        self.assertEqual((st["stratumURL"], st["stratumPort"], st["stratumUser"]), ("192.168.1.10", 9876, f"{BTC}.gamma"))
        self.assertEqual((st["fallbackStratumURL"], st["fallbackStratumPort"]), ("192.168.1.10", 9877))
        self.assertEqual(st["fallbackStratumPassword"], "x")
        self.assertNotIn("stratumTLS", self.gamma.patches[-1])       # Feld kennt dieser Miner nicht
        s = self.svc.summary(self.svc.store.miner(m["id"]))
        self.assertEqual(s["main_pool"]["name"], "BTC lokal")
        self.assertEqual(s["fallback_pool"]["name"], "DGB lokal")
        log = self.svc.changes({})
        self.assertEqual(log[0]["action"], "pools")
        self.assertNotIn("stratumPassword", log[0]["detail"]["changed"])
        # Fallback leeren, ohne Neustart
        r = self.svc.assign_pools({"miner_ids": [m["id"]], "fallback_pool_id": 0, "restart": False})["results"][0]
        self.assertTrue(r["ok"])
        self.assertTrue(r["restart_needed"])
        self.assertEqual(self.gamma.state["fallbackStratumURL"], "")
        self.assertEqual(self.gamma.restarts, 1)

    def test_assign_reports_not_applied(self):
        btc, _ = self.add_pools()
        m = self.svc.add_miner({"host": self.gamma_host})
        orig = self.gamma.patch
        self.gamma.patch = lambda c: None                 # Miner nimmt nichts an
        r = self.svc.assign_pools({"miner_ids": [m["id"]], "main_pool_id": btc["id"]})["results"][0]
        self.gamma.patch = orig
        self.assertFalse(r["ok"])
        self.assertIn("stratumURL", r["not_applied"])
        self.assertFalse(r["restarted"])                  # ohne uebernommene Werte kein Neustart

    def test_tuning_limits_and_guard(self):
        m = self.svc.add_miner({"host": self.gamma_host})
        with self.assertRaises(ApiError) as cm:
            self.svc.set_tuning(m["id"], {"frequency": 700, "core_voltage": 1150})
        self.assertEqual(cm.exception.status, 400)
        with self.assertRaises(ApiError) as cm:
            self.svc.set_tuning(m["id"], {"frequency": 575, "core_voltage": 1180})
        self.assertEqual(cm.exception.code, "overclock_disabled")
        r = self.svc.set_tuning(m["id"], {"frequency": 575, "core_voltage": 1180, "enable_overclock": True})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.gamma.state["frequency"], 575)
        self.assertEqual(self.gamma.state["overclockEnabled"], 1)
        self.assertEqual(self.svc.store.miner(m["id"])["tuning_backup"], {"frequency": 525, "coreVoltage": 1150, "overclockEnabled": 0})
        # zweiter Schritt behaelt die urspruengliche Sicherung
        self.svc.set_tuning(m["id"], {"frequency": 600, "core_voltage": 1200})
        self.assertEqual(self.svc.store.miner(m["id"])["tuning_backup"]["frequency"], 525)
        # Hitze: erst beim zweiten Mal ueber der Grenze wird zurueckgesetzt
        self.gamma.extra_heat = 30
        self.svc.poll_all()
        self.assertEqual(self.gamma.state["frequency"], 600)
        self.svc.poll_all()
        self.assertEqual(self.gamma.state["frequency"], 525)
        self.assertEqual(self.gamma.state["coreVoltage"], 1150)
        self.assertIsNone(self.svc.store.miner(m["id"])["tuning_backup"])
        self.assertEqual(self.svc.changes({})[0]["action"], "guard_reset")
        # bereits zu heiss: keine neue Abstimmung
        with self.assertRaises(ApiError) as cm:
            self.svc.set_tuning(m["id"], {"frequency": 550, "core_voltage": 1150})
        self.assertEqual(cm.exception.code, "over_limit")

    def test_tuning_reset_and_custom_limits(self):
        m = self.svc.add_miner({"host": self.nerd_host})
        self.svc.update_miner(m["id"], {"limits": {"max_frequency": 520}})
        with self.assertRaises(ApiError):
            self.svc.set_tuning(m["id"], {"frequency": 525, "core_voltage": 1150})
        self.svc.set_tuning(m["id"], {"frequency": 510, "core_voltage": 1160})
        self.assertEqual(self.nerd.state["frequency"], 510)
        r = self.svc.reset_tuning(m["id"])
        self.assertTrue(r["ok"])
        self.assertEqual(self.nerd.state["frequency"], 490)
        with self.assertRaises(ApiError):
            self.svc.reset_tuning(m["id"])
        with self.assertRaises(ApiError):
            self.svc.update_miner(m["id"], {"limits": {"max_temp": 200}})

    def test_snapshot_restore_compare(self):
        a = self.svc.add_miner({"host": self.gamma_host})
        b = self.svc.add_miner({"host": self.nerd_host})
        snap = self.svc.take_snapshot(a["id"], {"name": "Original"})
        self.assertNotIn("ssid", self.svc.snapshot(snap["id"])["data"])
        self.gamma.patch({"frequency": 550, "stratumURL": "other.pool", "fanspeed": 80})
        self.svc.refresh(a["id"])
        cmp = self.svc.compare({"a": f"snap:{snap['id']}", "b": f"miner:{a['id']}"})
        diffs = {r["key"] for r in cmp["rows"] if not r["same"]}
        self.assertEqual(diffs, {"frequency", "stratumURL", "fanspeed"})
        self.assertNotIn("hashRate", {r["key"] for r in cmp["rows"]})
        r = self.svc.restore_snapshot(snap["id"], {})
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["restarted"])
        self.assertEqual((self.gamma.state["frequency"], self.gamma.state["stratumURL"]), (525, "public-pool.io"))
        cmp2 = self.svc.compare({"a": f"miner:{a['id']}", "b": f"miner:{b['id']}"})
        self.assertGreater(cmp2["differences"], 0)
        self.assertEqual(self.svc.restore_snapshot(snap["id"], {})["changed"], {})

    def test_offline_and_scan(self):
        m = self.svc.add_miner({"host": self.gamma_host})
        self.gamma.unreachable = True
        self.svc.poll_all()
        s = self.svc.summary(self.svc.store.miner(m["id"]))
        self.assertFalse(s["online"])
        self.assertIn("not reachable", s["error"])
        self.gamma.unreachable = False
        self.assertEqual(self.svc.suggest_network("192.168.178.40:8786"), {"cidr": "192.168.178.0/24", "guessed": True})
        with self.assertRaises(ApiError):
            self.svc.scan({"cidr": "8.8.8.0/24"})
        with self.assertRaises(ApiError):
            self.svc.scan({"cidr": "10.0.0.0/8"})
        t = time.time()
        res = self.svc.scan({"cidr": "127.0.0.0/30"})        # nur 127.0.0.1/.2 auf Port 80: nichts gefunden, aber schnell
        self.assertLess(time.time() - t, 10)
        self.assertEqual(res["scanned"], 2)
        self.assertEqual(self.svc.suggest_network(None)["cidr"], "127.0.0.0/30")


if __name__ == "__main__":
    unittest.main()
