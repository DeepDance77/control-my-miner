"""Test-Hilfen: Adressen erzeugen (Base58Check, Bech32, CashAddr) und nachgebaute Miner starten."""
import hashlib
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "backend"), os.path.join(ROOT, "scripts")]

from cmm.addresses import B32, B58, _bech32_polymod, _cash_polymod, _convertbits  # noqa: E402
from fake_miner import FakeMiner, make_server  # noqa: E402


def b58check(version: int, payload: bytes) -> str:
    data = bytes([version]) + payload
    raw = data + hashlib.sha256(hashlib.sha256(data).digest()).digest()[:4]
    n = int.from_bytes(raw, "big")
    out = ""
    while n:
        n, r = divmod(n, 58)
        out = B58[r] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def bech32(hrp: str, witver: int, prog: bytes) -> str:
    data = [witver] + _convertbits(list(prog), 8, 5, True)
    const = 1 if witver == 0 else 0x2BC830A3
    values = [ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp] + data
    pm = _bech32_polymod(values + [0] * 6) ^ const
    return hrp + "1" + "".join(B32[d] for d in data + [(pm >> 5 * (5 - i)) & 31 for i in range(6)])


def cashaddr(prefix: str, version: int, h: bytes) -> str:
    data = _convertbits(list(bytes([version]) + h), 8, 5, True)
    pm = _cash_polymod([ord(c) & 31 for c in prefix] + [0] + data + [0] * 8)
    return prefix + ":" + "".join(B32[d] for d in data + [(pm >> 5 * (7 - i)) & 31 for i in range(8)])


class Fleet:
    """Startet nachgebaute Miner auf freien Ports."""
    def __init__(self):
        self.servers = []

    def add(self, model="gamma"):
        m = FakeMiner(model)
        srv = make_server(m)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.servers.append(srv)
        return m, f"127.0.0.1:{srv.server_address[1]}"

    def close(self):
        for s in self.servers:
            s.shutdown()
            s.server_close()
