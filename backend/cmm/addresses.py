"""Pruefung von Auszahladressen im Stratum-Benutzernamen ("<adresse>.<worker>").

Eigene Umsetzung von Base58Check, Bech32/Bech32m (BIP-173/350) und CashAddr. Sie verhindert Tippfehler, bevor
ControlMyMiner einen Pool auf einen Miner schreibt. Fuer Coins ohne gesicherte Parameter (BCH2) wird nicht geprueft,
das meldet die Antwort ausdruecklich ("checked": False).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
B32 = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"


class AddressError(ValueError):
    pass


@dataclass(frozen=True)
class Coin:
    code: str
    name: str
    base58: frozenset = field(default_factory=frozenset)   # erlaubte Versionsbytes
    hrp: str | None = None                                # Bech32-Praefix
    cashaddr: str | None = None                           # CashAddr-Praefix
    checked: bool = True
    default_port: int | None = None     # Stratum-Port unseres eigenen Solo-Pools (Vorgabe im Formular)
    default_name: str | None = None     # Name der eigenen Solo-Pool-App
    dashboard_port: int | None = None   # Dashboard der eigenen Pool-App (liefert die Auszahladresse)


COINS: dict[str, Coin] = {
    "BTC": Coin("BTC", "Bitcoin", frozenset({0x00, 0x05}), hrp="bc", default_port=9881, default_name="Bitcoin Solo Pool", dashboard_port=8785),
    "FB": Coin("FB", "Fractal Bitcoin", frozenset({0x00, 0x05}), hrp="bc", default_port=9883, default_name="Fractal Bitcoin Solo Pool", dashboard_port=8788),
    "CHTA": Coin("CHTA", "Cheetahcoin", frozenset({0x1C, 0x05}), default_port=9884, default_name="Cheetahcoin Solo Pool", dashboard_port=8791),
    "BSV": Coin("BSV", "Bitcoin SV", frozenset({0x00, 0x05}), default_port=9886, default_name="Bitcoin SV Solo Pool", dashboard_port=8794),
    "DEM": Coin("DEM", "Deutsche eMark", frozenset({0x35, 0x1E}), default_port=9885, default_name="Deutsche eMark Solo Pool", dashboard_port=8793),
    "BCH": Coin("BCH", "Bitcoin Cash", frozenset({0x00, 0x05}), cashaddr="bitcoincash", default_port=9879, default_name="Bitcoin Cash Solo Pool", dashboard_port=8783),
    "BCH2": Coin("BCH2", "Bitcoin Cash II", checked=False, default_port=9880, default_name="BCH2 Solo Pool", dashboard_port=8784),
    "BTCS": Coin("BTCS", "Bitcoin Silver", frozenset({0x1A, 0x05}), hrp="bs", default_port=9882, default_name="Bitcoin Silver Solo Pool", dashboard_port=8787),
    "DGB": Coin("DGB", "DigiByte", frozenset({0x1E, 0x3F, 0x05}), hrp="dgb", default_port=9878, default_name="DigiByte Solo Pool", dashboard_port=8782),
    "XEC": Coin("XEC", "eCash", cashaddr="ecash", default_port=9877, default_name="eCash Solo Pool", dashboard_port=8781),
    "PPC": Coin("PPC", "Peercoin", frozenset({0x37, 0x75}), hrp="pc", default_port=9876, default_name="Peercoin Solo Pool", dashboard_port=8780),
    "OTHER": Coin("OTHER", "Anderer Coin", checked=False),
}


# ---------------------------------------------------------------- Base58Check
def base58check_decode(s: str) -> tuple[int, bytes]:
    n = 0
    for ch in s:
        i = B58.find(ch)
        if i < 0:
            raise AddressError("invalid base58 character")
        n = n * 58 + i
    raw = n.to_bytes((n.bit_length() + 7) // 8, "big") if n else b""
    raw = b"\x00" * (len(s) - len(s.lstrip("1"))) + raw
    if len(raw) < 5:
        raise AddressError("address too short")
    data, check = raw[:-4], raw[-4:]
    if hashlib.sha256(hashlib.sha256(data).digest()).digest()[:4] != check:
        raise AddressError("checksum mismatch")
    return data[0], data[1:]


# ---------------------------------------------------------------- Bech32 / Bech32m
def _bech32_polymod(values: list[int]) -> int:
    gen = [0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3]
    chk = 1
    for v in values:
        top = chk >> 25
        chk = (chk & 0x1FFFFFF) << 5 ^ v
        for i in range(5):
            chk ^= gen[i] if (top >> i) & 1 else 0
    return chk


def _convertbits(data: list[int], frombits: int, tobits: int, pad: bool) -> list[int]:
    acc = bits = 0
    out: list[int] = []
    maxv = (1 << tobits) - 1
    for v in data:
        acc = (acc << frombits) | v
        bits += frombits
        while bits >= tobits:
            bits -= tobits
            out.append((acc >> bits) & maxv)
    if pad and bits:
        out.append((acc << (tobits - bits)) & maxv)
    elif not pad and (bits >= frombits or (acc << (tobits - bits)) & maxv):
        raise AddressError("invalid padding")
    return out


def segwit_decode(hrp: str, addr: str) -> tuple[int, bytes]:
    if addr.lower() != addr and addr.upper() != addr:
        raise AddressError("mixed case")
    addr = addr.lower()
    pos = addr.rfind("1")
    if pos < 1 or pos + 7 > len(addr) or len(addr) > 90 or addr[:pos] != hrp:
        raise AddressError("wrong prefix or length")
    try:
        data = [B32.index(c) for c in addr[pos + 1:]]
    except ValueError:
        raise AddressError("invalid bech32 character") from None
    const = _bech32_polymod([ord(c) >> 5 for c in hrp] + [0] + [ord(c) & 31 for c in hrp] + data)
    if not data:
        raise AddressError("empty data")
    witver = data[0]
    if const not in (1, 0x2BC830A3) or (witver == 0) != (const == 1):
        raise AddressError("checksum mismatch")
    prog = bytes(_convertbits(data[1:-6], 5, 8, False))
    if witver > 16 or not 2 <= len(prog) <= 40 or (witver == 0 and len(prog) not in (20, 32)):
        raise AddressError("invalid witness program")
    return witver, prog


# ---------------------------------------------------------------- CashAddr
def _cash_polymod(values: list[int]) -> int:
    gen = [0x98F2BC8E61, 0x79B76D99E2, 0xF33E5FB3C4, 0xAE2EABE2A8, 0x1E4F43E470]
    c = 1
    for d in values:
        c0 = c >> 35
        c = ((c & 0x07FFFFFFFF) << 5) ^ d
        for i in range(5):
            if (c0 >> i) & 1:
                c ^= gen[i]
    return c ^ 1


def cashaddr_decode(prefix: str, addr: str) -> bytes:
    a = addr.strip()
    if a.lower() != a and a.upper() != a:
        raise AddressError("mixed case")
    a = a.lower()
    if ":" in a:
        p, a = a.split(":", 1)
        if p != prefix:
            raise AddressError(f"wrong prefix (expected {prefix}:)")
    try:
        data = [B32.index(c) for c in a]
    except ValueError:
        raise AddressError("invalid cashaddr character") from None
    if len(data) < 9:
        raise AddressError("address too short")
    if _cash_polymod([ord(c) & 31 for c in prefix] + [0] + data) != 0:
        raise AddressError("checksum mismatch")
    payload = bytes(_convertbits(data[:-8], 5, 8, False))
    version, h = payload[0], payload[1:]
    if version & 0x80 or len(h) not in (20, 24, 28, 32, 40, 48, 56, 64):
        raise AddressError("invalid cashaddr payload")
    return payload


# ---------------------------------------------------------------- Oeffentlich
def validate_address(coin_code: str, address: str) -> None:
    """Wirft AddressError, wenn die Adresse fuer den Coin sicher falsch ist."""
    coin = COINS.get(coin_code)
    if coin is None:
        raise AddressError("unknown coin")
    a = address.strip()
    if not a:
        raise AddressError("empty address")
    if not coin.checked:
        return
    errors: list[str] = []
    if coin.cashaddr:
        try:
            cashaddr_decode(coin.cashaddr, a)
            return
        except AddressError as exc:
            errors.append(str(exc))
    if coin.hrp and a.lower().startswith(coin.hrp + "1"):
        try:
            segwit_decode(coin.hrp, a)
            return
        except AddressError as exc:
            errors.append(str(exc))
    if coin.base58:
        try:
            version, payload = base58check_decode(a)
            if version in coin.base58 and len(payload) == 20:
                return
            errors.append(f"address belongs to another coin or network (version byte {version})")
        except AddressError as exc:
            errors.append(str(exc))
    raise AddressError(errors[0] if errors else "not a valid address")


def check_stratum_user(coin_code: str, user: str) -> dict:
    """Prueft den Stratum-Benutzernamen "<adresse>[.<worker>]". -> {"checked": bool, "address": str}."""
    u = (user or "").strip()
    if not u:
        raise AddressError("empty user name")
    if any(c.isspace() for c in u):
        raise AddressError("user name contains spaces")
    coin = COINS.get(coin_code)
    if coin is None:
        raise AddressError("unknown coin")
    # CashAddr enthaelt einen Doppelpunkt, der Worker-Name folgt nach dem ersten Punkt.
    address = u.split(".", 1)[0]
    validate_address(coin_code, address)
    return {"checked": coin.checked, "address": address}


def worker_name(miner_name: str) -> str:
    """Macht aus dem Miner-Namen einen gueltigen Worker-Namen (keine Leerzeichen, Punkte oder Sonderzeichen)."""
    w = "".join(c if c.isalnum() or c in "_-" else "_" for c in (miner_name or "").strip())
    return w.strip("_")[:40]


def with_worker(user: str, miner_name: str) -> str:
    """Steht im Pool-Benutzer kein ".worker", wird der Miner-Name als Worker angehaengt. Sonst bleibt alles wie eingegeben."""
    u = (user or "").strip()
    if "." in u:
        return u
    w = worker_name(miner_name)
    return f"{u}.{w}" if u and w else u
