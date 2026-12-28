import unittest

import helpers as h
from cmm.addresses import AddressError, check_stratum_user, validate_address

H20 = bytes(range(20))


class AddressTest(unittest.TestCase):
    def ok(self, coin, addr):
        validate_address(coin, addr)

    def bad(self, coin, addr):
        with self.assertRaises(AddressError, msg=f"{coin} {addr}"):
            validate_address(coin, addr)

    def test_btc(self):
        self.ok("BTC", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa")
        self.ok("BTC", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw")            # Spendenadresse des Projekts
        self.ok("BTC", "bc1p5d7rjq7g6rdk2yhzks9smlaqtedr4dekq08ge8ztwac72sfr9rusxg3297")  # BIP-350 Taproot
        self.bad("BTC", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zx")           # Tippfehler
        self.bad("BTC", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNb")
        self.bad("BTC", h.b58check(0x1E, H20))                                   # DigiByte-Adresse

    def test_dgb_ppc(self):
        self.ok("DGB", "DAzY8UGC1uKqAYuzVCrgYgkekutP6PtRhh")
        self.ok("DGB", h.bech32("dgb", 0, H20))
        self.bad("DGB", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw")
        self.ok("PPC", h.b58check(0x37, H20))
        self.ok("PPC", h.b58check(0x75, H20))
        self.ok("PPC", h.bech32("pc", 0, H20))
        self.bad("PPC", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa")

    def test_cashaddr(self):
        self.ok("BCH", "bitcoincash:qr8t5jaywy4zqus7kvrvxltxxhxjldg35cdlq47hyh")
        self.ok("BCH", "qr8t5jaywy4zqus7kvrvxltxxhxjldg35cdlq47hyh")             # ohne Praefix, wie im BCH-Pool
        self.bad("BCH", "qr8t5jaywy4zqus7kvrvxltxxhxjldg35cdlq47hyx")
        xec = h.cashaddr("ecash", 0, H20)
        self.ok("XEC", xec)
        self.ok("XEC", xec.split(":")[1])
        self.bad("BCH", xec)
        self.bad("XEC", "bitcoincash:qr8t5jaywy4zqus7kvrvxltxxhxjldg35cdlq47hyh")

    def test_cheetahcoin(self):
        self.ok("CHTA", h.b58check(0x1C, H20))                                   # C...-Adresse (Version 28)
        self.ok("CHTA", h.b58check(0x05, H20))                                   # 3...-Adresse (P2SH)
        self.bad("CHTA", h.b58check(0x00, H20))                                  # Bitcoin-Adresse
        self.bad("CHTA", h.b58check(0x58, H20))                                  # Testnet (Version 88)
        self.bad("CHTA", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw")           # Bech32 gibt es dort nicht
        self.assertTrue(h.b58check(0x1C, H20).startswith("C"))

    def test_deutsche_emark(self):
        self.ok("DEM", h.b58check(0x35, H20))                                    # N...-Adresse (Version 53)
        self.ok("DEM", h.b58check(0x1E, H20))                                    # D...-Adresse (P2SH, Version 30)
        self.bad("DEM", h.b58check(0x00, H20))                                   # Bitcoin-Adresse
        self.bad("DEM", h.b58check(0x05, H20))                                   # Bitcoin-Skript-Adresse
        self.bad("DEM", h.b58check(0x6F, H20))                                   # Testnet (Version 111)
        self.bad("DEM", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw")            # Bech32 gibt es dort nicht
        self.assertTrue(h.b58check(0x35, H20).startswith("N"))

    def test_bitcoin_sv(self):
        self.ok("BSV", h.b58check(0x00, H20))                                    # 1...-Adresse (gleich wie bei Bitcoin)
        self.ok("BSV", h.b58check(0x05, H20))                                    # 3...-Adresse
        self.bad("BSV", h.b58check(0x6F, H20))                                   # Testnet (Version 111)
        self.bad("BSV", h.b58check(0x35, H20))                                   # eMark-Adresse
        self.bad("BSV", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw")            # Bech32 gibt es bei Bitcoin SV nicht
        self.bad("BSV", "bitcoincash:qr8t5jaywy4zqus7kvrvxltxxhxjldg35cdlq47hyh")  # CashAddr gibt es dort nicht

    def test_bitcoin_silver_and_worker(self):
        from cmm.addresses import with_worker, worker_name
        self.bad("BTCS", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw")
        self.ok("BTCS", "BTnhorL7o36FbEgohbNiCgisToS3PSAoAx")
        self.assertEqual(with_worker("abc", "Deep Dance.1"), "abc.Deep_Dance_1")
        self.assertEqual(with_worker("abc.x", "m"), "abc.x")
        self.assertEqual(with_worker("bitcoincash:qr8", "m1"), "bitcoincash:qr8.m1")
        self.assertEqual(worker_name("  "), "")

    def test_unchecked_and_user(self):
        self.ok("BCH2", "irgendwas")
        r = check_stratum_user("BTC", "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw.gamma")
        self.assertEqual(r, {"checked": True, "address": "bc1qa50v6fdy0r9hcenw37nl253w9f3w48xj87u3zw"})
        self.assertTrue(check_stratum_user("BCH", "bitcoincash:qr8t5jaywy4zqus7kvrvxltxxhxjldg35cdlq47hyh.w1")["checked"])
        self.assertFalse(check_stratum_user("OTHER", "user.w")["checked"])
        for bad in ("", "bc1q a", "nonsense.worker"):
            with self.assertRaises(AddressError):
                check_stratum_user("BTC", bad)


if __name__ == "__main__":
    unittest.main()
