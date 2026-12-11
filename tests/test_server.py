import json
import threading
import unittest
import urllib.error
import urllib.request

import helpers as h
from cmm.axeos import AxeOSClient
from cmm.server import dispatch, host_allowed, serve
from cmm.service import Service
from cmm.store import Store


class DispatchTest(unittest.TestCase):
    def setUp(self):
        self.svc = Service(Store(":memory:"), AxeOSClient(timeout=1))

    def tearDown(self):
        self.svc.store.close()

    def call(self, method, path, body=None, **headers):
        hd = {"host": "192.168.1.5:8786", **headers}
        return dispatch(self.svc, method, path, json.dumps(body).encode() if body is not None else None, hd)

    def test_hosts(self):
        for ok in ("192.168.1.5:8786", "umbrel", "umbrel.local", "localhost:1", "[::1]:80", "pi.tail1234.ts.net"):
            self.assertTrue(host_allowed(ok), ok)
        for bad in ("evil.example.com", "evil.com:8786"):
            self.assertFalse(host_allowed(bad), bad)
        self.assertEqual(self.call("GET", "/api/overview", host="evil.example.com")[0], 403)

    def test_csrf(self):
        body = {"name": "p", "coin": "OTHER", "url": "a", "port": 1, "user": "u"}
        self.assertEqual(self.call("POST", "/api/pools", body, origin="http://evil.example.com")[0], 403)
        self.assertEqual(self.call("POST", "/api/pools", body, **{"sec-fetch-site": "cross-site"})[0], 403)
        self.assertEqual(self.call("POST", "/api/pools", body, origin="null")[0], 403)
        st, data = self.call("POST", "/api/pools", body, origin="http://192.168.1.5:8786")
        self.assertEqual(st, 200, data)
        self.assertEqual(self.call("GET", "/api/pools", origin="http://evil.example.com")[0], 200)  # Lesen bleibt erlaubt

    def test_errors(self):
        self.assertEqual(self.call("GET", "/api/nope")[0], 404)
        self.assertEqual(self.call("PUT", "/api/overview")[0], 405)
        st, data = dispatch(self.svc, "POST", "/api/pools", b"{x", {"host": "a"})
        self.assertEqual((st, data["error"]), (400, "bad_json"))
        self.assertEqual(self.call("GET", "/api/miners/abc")[0], 400)
        self.assertEqual(self.call("GET", "/api/miners/5")[0], 404)
        self.svc.overview = lambda: 1 / 0
        st, data = self.call("GET", "/api/overview")
        self.assertEqual(st, 500)
        self.assertNotIn("ZeroDivision", json.dumps(data))


class HttpTest(unittest.TestCase):
    def test_end_to_end(self):
        fleet = h.Fleet()
        gamma, host = fleet.add("gamma")
        svc = Service(Store(":memory:"), AxeOSClient(timeout=2))
        srv = serve(svc, "127.0.0.1", 0, None)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{srv.server_address[1]}"

        def req(method, path, body=None):
            r = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                       headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(r, timeout=10) as res:
                    return res.status, json.loads(res.read()), res.headers
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read()), e.headers
        try:
            st, m, hd = req("POST", "/api/miners", {"host": host})
            self.assertEqual(st, 200, m)
            self.assertEqual(hd["X-Content-Type-Options"], "nosniff")
            st, p, _ = req("POST", "/api/pools", {"name": "BTC", "coin": "BTC", "url": "10.0.0.2:9876",
                                                  "user": "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw.g"})
            self.assertEqual(st, 200, p)
            st, r, _ = req("POST", "/api/assign", {"miner_ids": [m["id"]], "main_pool_id": p["id"]})
            self.assertTrue(r["results"][0]["ok"], r)
            self.assertEqual(gamma.state["pools"][0]["stratumURL"], "10.0.0.2")
            st, ov, _ = req("GET", "/api/overview")
            self.assertEqual(ov["miners"][0]["main_pool"]["name"], "BTC")
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(base + "/", timeout=5)
            self.assertEqual(cm.exception.code, 404)       # ohne gebautes Frontend
            cm.exception.close()
        finally:
            srv.shutdown()
            srv.server_close()
            fleet.close()
            svc.store.close()


if __name__ == "__main__":
    unittest.main()
