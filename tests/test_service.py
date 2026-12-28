"""Fachlogik gegen nachgebaute Miner, die sich wie die echten Geraete des Projekts verhalten
(Bitaxe Gamma 601 mit ESP-Miner 2.15.4, NerdQAxe++ mit Firmware 1.1.2; siehe scripts/fake_miner.py)."""
import time
import unittest

import helpers as h
from cmm.axeos import AxeOSClient, MinerError
from cmm.service import ApiError, Service, parse_pool_url, same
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
        btc = self.svc.create_pool({"name": "BTC lokal", "coin": "BTC", "url": "stratum+tcp://192.168.0.161:9876", "user": f"{BTC}.w"})
        dgb = self.svc.create_pool({"name": "DGB lokal", "coin": "DGB", "url": "192.168.0.161", "port": 9878, "user": f"{DGB}.w", "password": "geheim"})
        return btc, dgb

    def test_same(self):
        self.assertTrue(same(False, 0) and same(1, True) and same(525.0, 525) and same("1", 1) and same(None, ""))
        self.assertFalse(same(False, 1) or same("a", "b") or same(680, 681))

    def test_add_real_devices(self):
        g = self.svc.add_miner({"host": "http://" + self.gamma_host + "/"})
        n = self.svc.add_miner({"host": self.nerd_host})
        self.assertEqual((g["name"], g["profile"], g["board"], g["firmware"]), ("DeepDance3", "esp-pools", "601", "v2.15.4-LAN"))
        self.assertEqual((n["name"], n["profile"], n["board"], n["firmware"]), ("DeepDance1", "nerdqaxe", "NerdQAxe++", "v1.1.2"))
        # Grenzen: eigene Einstellung (680 MHz / 770 MHz) ist erlaubt, Leistung nach Angabe der Firmware
        self.assertEqual((g["limits"]["max_frequency"], g["limits"]["max_core_voltage"], g["limits"]["max_power"]), (680, 1200, 40))
        self.assertEqual((n["limits"]["max_frequency"], n["limits"]["max_core_voltage"], n["limits"]["max_power"]), (770, 1270, 100))
        self.assertEqual(n["violations"], ["power 108.125 > 100"])           # NerdQAxe zieht mehr, als die Firmware als Maximum nennt
        self.assertEqual(g["violations"], [])
        self.assertEqual(n["found_blocks"], 8)
        self.assertEqual(n["dual_pool"], {"mode": 0, "active_mode": 0, "balance": 85})
        self.assertFalse(g["can_clear_fallback"])
        self.assertFalse(n["pool_change_needs_restart"])
        self.assertEqual(n["main_pool"]["url"], "192.168.0.161")
        self.assertEqual(g["fallback_pool"]["port"], 4567)
        gi = self.svc.store.miner(g["id"])["info"]
        ni = self.svc.store.miner(n["id"])["info"]
        self.assertNotIn("ssid", gi)
        self.assertTrue(all("stratumPassword" not in p for p in gi["pools"]))
        self.assertNotIn("sv2AuthorityPubkey", ni)

    def test_gamma_pools_via_array(self):
        btc, dgb = self.add_pools()
        m = self.svc.add_miner({"host": self.gamma_host})
        r = self.svc.assign_pools({"miner_ids": [m["id"]], "main_pool_id": btc["id"], "fallback_pool_id": dgb["id"]})["results"][0]
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["restarted"])
        sent = self.gamma.patches[-1]
        self.assertEqual(set(sent), {"pools"})                       # keine flachen Felder (ignoriert 2.15.4)
        p0, p1 = sent["pools"]
        self.assertEqual((p0["id"], p0["stratumURL"], p0["stratumPort"], p0["stratumUser"]), (0, "192.168.0.161", 9876, f"{BTC}.w"))
        self.assertFalse(p0["stratumDecodeCoinbase"])                # bisherige Einstellung bleibt erhalten
        self.assertEqual(p0["stratumV2ChannelType"], "extended")
        self.assertEqual(self.gamma.passwords, {0: "x", 1: "geheim"})
        self.assertIn("pool0.stratumPort", r["changed"])
        s = self.svc.miner_detail(m["id"])
        self.assertEqual((s["main_pool"]["name"], s["fallback_pool"]["name"]), ("BTC lokal", "DGB lokal"))
        # Fallback leeren kann diese Firmware nicht
        r = self.svc.assign_pools({"miner_ids": [m["id"]], "fallback_pool_id": 0})["results"][0]
        self.assertFalse(r["ok"])
        self.assertIn("cannot leave the fallback pool empty", r["error"])

    def test_known_coin_fills_name_and_port(self):
        p = self.svc.create_pool({"coin": "DGB", "url": "192.168.0.161", "user": DGB})
        self.assertEqual((p["name"], p["port"]), ("DigiByte Solo Pool", 9878))
        q = self.svc.create_pool({"name": "Mein Pool", "coin": "BTC", "url": "10.0.0.2", "port": 3333, "user": BTC})
        self.assertEqual((q["name"], q["port"]), ("Mein Pool", 3333))                 # eigene Eingaben bleiben
        with self.assertRaises(ApiError):                                             # unbekannter Coin: Name und Port bleiben Pflicht
            self.svc.create_pool({"coin": "OTHER", "url": "a", "user": "u"})
        codes = {c["code"]: c for c in self.svc.coins()}
        self.assertEqual([codes[k]["default_port"] for k in ("PPC", "XEC", "DGB", "BCH", "BCH2", "BTC", "BTCS", "FB", "CHTA", "DEM", "BSV")],
                         [9876, 9877, 9878, 9879, 9880, 9881, 9882, 9883, 9884, 9885, 9886])
        self.assertEqual(codes["BSV"]["default_name"], "Bitcoin SV Solo Pool")

    def test_worker_name_from_miner_name(self):
        p = self.svc.create_pool({"coin": "BTC", "url": "192.168.0.161", "user": BTC})   # kein .worker
        w = self.svc.create_pool({"name": "mit Worker", "coin": "DGB", "url": "192.168.0.161", "port": 9878, "user": f"{DGB}.eigen"})
        g = self.svc.add_miner({"host": self.gamma_host})
        n = self.svc.add_miner({"host": self.nerd_host})
        r = self.svc.assign_pools({"miner_ids": [g["id"], n["id"]], "main_pool_id": p["id"], "fallback_pool_id": w["id"]})["results"]
        self.assertTrue(all(x["ok"] for x in r), r)
        self.assertEqual(self.gamma.patches[-1]["pools"][0]["stratumUser"], f"{BTC}.DeepDance3")   # Miner-Name als Worker
        self.assertEqual(self.gamma.patches[-1]["pools"][1]["stratumUser"], f"{DGB}.eigen")         # eigener Worker bleibt
        self.assertEqual(self.nerd.patches[-1]["stratumUser"], f"{BTC}.DeepDance1")
        self.assertEqual(self.svc.store.pool(p["id"])["user"], BTC)                                  # gespeicherter Pool bleibt unveraendert

    def test_pool_address_from_pool_app(self):
        import http.server, json, threading
        answer = {"address": DGB}
        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(answer).encode() if self.path == "/api/payout" else b"{}"
                self.send_response(200 if self.path == "/api/payout" else 404)
                self.end_headers(); self.wfile.write(body)
            def log_message(self, *a): pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        import cmm.addresses as ad
        old = ad.COINS["DGB"]
        ad.COINS["DGB"] = ad.Coin(**{**old.__dict__, "dashboard_port": srv.server_address[1]})
        try:
            r = self.svc.pool_address({"coin": "dgb", "host": "127.0.0.1"})
            self.assertEqual((r["address"], r["name"]), (DGB, "DigiByte Solo Pool"))
            answer["address"] = BTC                                  # falsche Adresse im Pool -> klare Meldung
            with self.assertRaises(ApiError) as cm:
                self.svc.pool_address({"coin": "DGB", "host": "127.0.0.1"})
            self.assertEqual(cm.exception.code, "bad_address")
            answer["address"] = ""
            with self.assertRaises(ApiError) as cm:
                self.svc.pool_address({"coin": "DGB", "host": "127.0.0.1"})
            self.assertEqual(cm.exception.code, "no_address")
        finally:
            ad.COINS["DGB"] = old
            srv.shutdown()
        with self.assertRaises(ApiError):
            self.svc.pool_address({"coin": "OTHER", "host": "127.0.0.1"})
        with self.assertRaises(ApiError) as cm:
            self.svc.pool_address({"coin": "PPC", "host": "127.0.0.1"})    # nichts hoert auf 8780
        self.assertEqual(cm.exception.code, "pool_unreachable")

    def test_gamma_rejects_bad_values(self):
        with self.assertRaises(MinerError) as cm:
            AxeOSClient().patch(self.gamma_host, {"pools": [{"id": 0, "stratumURL": "", "stratumUser": "u", "stratumPort": 1}]})
        self.assertEqual(cm.exception.code, "miner_rejected")

    def test_nerd_pools_live_and_bool_types(self):
        btc, dgb = self.add_pools()
        m = self.svc.add_miner({"host": self.nerd_host})
        self.svc.update_pool(btc["id"], {"name": "BTC lokal", "coin": "BTC", "url": "192.168.0.161", "port": 9876, "user": f"{BTC}.w", "tls": True})
        r = self.svc.assign_pools({"miner_ids": [m["id"]], "main_pool_id": btc["id"], "fallback_pool_id": dgb["id"]})["results"][0]
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["restarted"])                              # NerdQAxe verbindet sofort neu
        self.assertFalse(r["restart_needed"])
        sent = self.nerd.patches[-1]
        self.assertIs(sent["stratumTLS"], True)
        self.assertIs(sent["fallbackStratumTLS"], False)
        self.assertEqual(self.nerd.state["stratumPort"], 9876)
        self.assertIs(self.nerd.state["stratumTLS"], True)
        self.assertEqual(self.nerd.passwords["fallbackStratumPassword"], "geheim")
        self.assertEqual(self.nerd.restarts, 0)

    def test_nerd_dual_pool(self):
        m = self.svc.add_miner({"host": self.nerd_host})
        r = self.svc.set_dual_pool(m["id"], {"mode": 1, "balance": 60})
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["restarted"])                               # Moduswechsel braucht Neustart
        self.assertEqual(self.nerd.v2_patches[-1], {"poolMode": 1, "poolBalance": 60})
        self.assertEqual(self.svc.refresh(m["id"])["dual_pool"], {"mode": 1, "active_mode": 1, "balance": 60})
        r = self.svc.set_dual_pool(m["id"], {"mode": 1, "balance": 40})
        self.assertTrue(r["ok"])
        self.assertFalse(r["restarted"])                              # nur Aufteilung: wirkt sofort
        self.assertEqual(self.nerd.restarts, 1)
        self.assertEqual(self.svc.changes({})[0]["action"], "dual_pool")
        with self.assertRaises(ApiError):
            self.svc.set_dual_pool(m["id"], {"mode": 1, "balance": 101})
        g = self.svc.add_miner({"host": self.gamma_host})
        with self.assertRaises(ApiError) as cm:
            self.svc.set_dual_pool(g["id"], {"mode": 1, "balance": 50})
        self.assertEqual(cm.exception.code, "unsupported")
        self.nerd.state["fallbackStratumURL"] = ""
        with self.assertRaises(ApiError):
            self.svc.set_dual_pool(m["id"], {"mode": 1, "balance": 50})

    def test_gamma_tuning_and_guard(self):
        m = self.svc.add_miner({"host": self.gamma_host})
        with self.assertRaises(ApiError):
            self.svc.set_tuning(m["id"], {"frequency": 700, "core_voltage": 1200})     # ueber eigener Grenze 680
        self.svc.update_miner(m["id"], {"limits": {"max_frequency": 720, "max_core_voltage": 1250}})
        r = self.svc.set_tuning(m["id"], {"frequency": 700, "core_voltage": 1220})
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.svc.store.miner(m["id"])["tuning_backup"], {"frequency": 680, "coreVoltage": 1200, "overclockEnabled": 1})
        self.gamma.extra_heat = 20
        self.svc.poll_all()
        self.assertEqual(self.gamma.state["frequency"], 700)
        self.svc.poll_all()
        self.assertEqual((self.gamma.state["frequency"], self.gamma.state["coreVoltage"]), (680, 1200))
        self.assertEqual(self.svc.changes({})[0]["action"], "guard_reset")

    def test_nerd_over_limit_only_lowering(self):
        m = self.svc.add_miner({"host": self.nerd_host})
        r = self.svc.set_tuning(m["id"], {"frequency": 770, "core_voltage": 1270})       # gleich bleiben ist erlaubt
        self.assertEqual(r["changed"], {})
        with self.assertRaises(ApiError) as cm:
            self.svc.set_tuning(m["id"], {"frequency": 780, "core_voltage": 1270})       # hoeher trotz Ueberschreitung: nein
        with self.assertRaises(ApiError) as cm:
            self.svc.set_tuning(m["id"], {"frequency": 760, "core_voltage": 1280})
        self.assertEqual(cm.exception.status, 400)                   # 1280 > Grenze 1270
        r = self.svc.set_tuning(m["id"], {"frequency": 700, "core_voltage": 1200})
        self.assertTrue(r["ok"], r)
        self.assertEqual((self.nerd.state["frequency"], self.nerd.state["coreVoltage"]), (700, 1200))
        self.assertEqual(self.svc.refresh(m["id"])["violations"], [])
        self.assertEqual(self.svc.miner_detail(m["id"])["limits"]["max_frequency"], 770)   # Grenze bleibt beim Ausgangswert
        r = self.svc.reset_tuning(m["id"])
        self.assertEqual((self.nerd.state["frequency"], self.nerd.state["coreVoltage"]), (770, 1270))

    def test_snapshot_restore_compare(self):
        btc, dgb = self.add_pools()
        g = self.svc.add_miner({"host": self.gamma_host})
        n = self.svc.add_miner({"host": self.nerd_host})
        snap = self.svc.take_snapshot(g["id"], {"name": "Original"})
        self.assertNotIn("ssid", self.svc.snapshot(snap["id"])["data"])
        self.svc.assign_pools({"miner_ids": [g["id"]], "main_pool_id": btc["id"], "restart": False})
        self.gamma.patch({"frequency": 650, "manualFanSpeed": 80})
        self.svc.refresh(g["id"])
        cmp = self.svc.compare({"a": f"snap:{snap['id']}", "b": f"miner:{g['id']}"})
        diffs = {r["key"] for r in cmp["rows"] if not r["same"]}
        self.assertTrue({"frequency", "manualFanSpeed", "pool0.stratumPort", "pool0.stratumUser"} <= diffs, diffs)
        self.assertNotIn("hashRate", {r["key"] for r in cmp["rows"]})
        self.gamma.passwords[0] = "geheim0"
        r = self.svc.restore_snapshot(snap["id"], {})
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["restarted"])
        st = self.gamma.state
        self.assertEqual((st["frequency"], st["manualFanSpeed"], st["pools"][0]["stratumPort"]), (680, 100, 9878))
        self.assertEqual(self.gamma.passwords[0], "geheim0")         # "*****" behaelt das Passwort
        self.assertEqual(self.svc.restore_snapshot(snap["id"], {})["changed"], {})
        # NerdQAxe: Ja/Nein-Feld wird als Boolean geschrieben
        ns = self.svc.take_snapshot(n["id"], {})
        self.nerd.state["flipscreen"] = 1
        r = self.svc.restore_snapshot(ns["id"], {})
        self.assertTrue(r["ok"], r)
        self.assertIs(self.nerd.patches[-1]["flipscreen"], False)
        self.assertEqual(self.nerd.state["flipscreen"], 0)
        with self.assertRaises(ApiError):
            self.svc.snapshot(999)

    def test_pool_validation_and_offline(self):
        self.assertEqual(parse_pool_url("stratum+tcp://pool.local:3333", None), ("pool.local", 3333))
        with self.assertRaises(ApiError) as cm:
            self.svc.create_pool({"name": "x", "coin": "BTC", "url": "a", "port": 1, "user": DGB})
        self.assertEqual(cm.exception.code, "bad_address")
        self.svc.create_pool({"name": "eCash", "coin": "XEC", "url": "a", "port": 9877, "user": "qr5gu7wh6deukeyrys3c8c9zzlpk3rpx8crflt7dgr.DeepDance1"})
        with self.assertRaises(ApiError):
            self.svc.create_pool({"name": "x", "coin": "BCH", "url": "a", "port": 9879, "user": "qr5gu7wh6deukeyrys3c8c9zzlpk3rpx8crflt7dgr"})
        m = self.svc.add_miner({"host": self.gamma_host})
        self.gamma.unreachable = True
        self.svc.poll_all()
        s = self.svc.summary(self.svc.store.miner(m["id"]))
        self.assertFalse(s["online"])
        self.assertIn("not reachable", s["error"])
        self.assertEqual(self.svc.suggest_network("192.168.0.50:8786"), {"cidr": "192.168.0.0/24", "guessed": True})
        with self.assertRaises(ApiError):
            self.svc.scan({"cidr": "8.8.8.0/24"})
        t = time.time()
        self.assertEqual(self.svc.scan({"cidr": "127.0.0.0/30"})["scanned"], 2)
        self.assertLess(time.time() - t, 10)


if __name__ == "__main__":
    unittest.main()
