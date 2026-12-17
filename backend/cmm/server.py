"""HTTP-Schicht: JSON-API unter /api, gebautes Frontend fuer alles andere. Nur Python-Standardbibliothek.

Kein Passwort. Schutz wie bei den DeepDance-Pools: Host-Pruefung gegen DNS-Rebinding und Origin-Pruefung gegen
fremde Webseiten (CSRF). Die App nur im Heimnetz betreiben, nie ins Internet freigeben.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import math
import mimetypes
import os
import re
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qsl, urlsplit

from .service import ApiError, Service

log = logging.getLogger("cmm.http")
MAX_BODY = 256 * 1024
SECURITY_HEADERS = {"X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


@dataclass(frozen=True)
class Route:
    method: str
    pattern: str
    handler: str
    args: tuple = ()

    @property
    def regex(self) -> re.Pattern:
        return re.compile("^" + re.sub(r"\{(\w+)\}", r"(?P<\1>[^/]+)", self.pattern) + "$")


ROUTES = [
    Route("GET", "/api/health/live", "_live"),
    Route("GET", "/api/overview", "overview"),
    Route("GET", "/api/miners/{id}", "miner_detail", ("path:id",)),
    Route("POST", "/api/miners", "add_miner", ("body",)),
    Route("PATCH", "/api/miners/{id}", "update_miner", ("path:id", "body")),
    Route("DELETE", "/api/miners/{id}", "delete_miner", ("path:id",)),
    Route("POST", "/api/miners/{id}/refresh", "refresh", ("path:id",)),
    Route("POST", "/api/miners/{id}/restart", "restart", ("path:id",)),
    Route("POST", "/api/miners/{id}/tuning", "set_tuning", ("path:id", "body")),
    Route("POST", "/api/miners/{id}/tuning/reset", "reset_tuning", ("path:id",)),
    Route("POST", "/api/miners/{id}/snapshots", "take_snapshot", ("path:id", "body")),
    Route("POST", "/api/miners/{id}/dual-pool", "set_dual_pool", ("path:id", "body")),
    Route("GET", "/api/coins", "coins"),
    Route("GET", "/api/pool-address", "pool_address", ("query",)),
    Route("GET", "/api/pools", "pools"),
    Route("POST", "/api/pools", "create_pool", ("body",)),
    Route("PUT", "/api/pools/{id}", "update_pool", ("path:id", "body")),
    Route("DELETE", "/api/pools/{id}", "delete_pool", ("path:id",)),
    Route("POST", "/api/assign", "assign_pools", ("body",)),
    Route("GET", "/api/snapshots", "snapshots", ("query",)),
    Route("GET", "/api/snapshots/{id}", "snapshot", ("path:id",)),
    Route("DELETE", "/api/snapshots/{id}", "delete_snapshot", ("path:id",)),
    Route("POST", "/api/snapshots/{id}/restore", "restore_snapshot", ("path:id", "body")),
    Route("GET", "/api/compare", "compare", ("query",)),
    Route("GET", "/api/changes", "changes", ("query",)),
    Route("GET", "/api/scan/suggest", "suggest_network", ("host",)),
    Route("POST", "/api/scan", "scan", ("body",)),
    Route("GET", "/api/autotune", "autotune_info"),
    Route("POST", "/api/autotune/ack", "autotune_ack", ("body",)),
    Route("GET", "/api/autotune/preview", "autotune_preview", ("query",)),
    Route("POST", "/api/autotune/start", "autotune_start", ("body",)),
    Route("GET", "/api/autotune/runs/{id}", "autotune_run", ("path:id",)),
    Route("POST", "/api/autotune/runs/{id}/cancel", "autotune_cancel", ("path:id",)),
    Route("POST", "/api/autotune/runs/{id}/apply", "autotune_apply", ("path:id", "body")),
    Route("DELETE", "/api/autotune/runs/{id}", "autotune_delete", ("path:id",)),
    Route("PUT", "/api/miners/{id}/autotune-watch", "autotune_watch", ("path:id", "body")),
    Route("GET", "/api/settings", "get_settings"),
    Route("PUT", "/api/settings", "update_settings", ("body",)),
]
_COMPILED = [(r, r.regex) for r in ROUTES]


def jsonable(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {str(k): jsonable(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [jsonable(v) for v in obj]
    return obj


def _hostname(value: str | None) -> str:
    v = (value or "").strip().lower()
    if v.startswith("["):
        return v[1:v.find("]")] if "]" in v else v
    return v.rsplit(":", 1)[0] if v.count(":") == 1 else v


def host_allowed(value: str | None, extra: tuple[str, ...] = ()) -> bool:
    """Nur Namen, die im Heimnetz ueblich sind (IP, localhost, Namen ohne Punkt, *.local usw.) oder ALLOWED_HOSTS."""
    h = _hostname(value)
    if not h or h in extra or h == "localhost":
        return True
    try:
        ipaddress.ip_address(h)
        return True
    except ValueError:
        pass
    return "." not in h or h.endswith((".local", ".lan", ".home", ".internal", ".localdomain", ".localhost", ".ts.net"))


def check_request_origin(method: str, headers: dict[str, str], host: str | None) -> None:
    extra = tuple(h.strip().lower() for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h.strip())
    if not host_allowed(host, extra):
        raise ApiError(403, "host_not_allowed", "this host name is not allowed (set ALLOWED_HOSTS to add it)")
    if method in ("POST", "PUT", "PATCH", "DELETE"):
        if headers.get("sec-fetch-site") == "cross-site":
            raise ApiError(403, "cross_site", "cross-site requests are not allowed")
        origin = headers.get("origin")
        if origin == "null" or (origin and host and urlsplit(origin).netloc.lower() != host.strip().lower()):
            raise ApiError(403, "cross_site", "request origin does not match the dashboard address")


def dispatch(service: Service, method: str, target: str, body: bytes | None, headers: dict[str, str]) -> tuple[int, Any]:
    """-> (Status, JSON). Wirft nie; nie ein Stacktrace nach aussen."""
    try:
        parts = urlsplit(target)
        path = parts.path.rstrip("/") or "/"
        query = dict(parse_qsl(parts.query))
        allowed, route, params = [], None, {}
        for r, rx in _COMPILED:
            m = rx.match(path)
            if m:
                allowed.append(r.method)
                if r.method == method:
                    route, params = r, m.groupdict()
                    break
        if route is None:
            if allowed:
                raise ApiError(405, "method_not_allowed", f"{method} is not allowed here")
            raise ApiError(404, "not_found", "unknown endpoint")
        host = headers.get("host")
        check_request_origin(method, headers, host)
        data = None
        if method in ("POST", "PUT", "PATCH") and body:
            try:
                data = json.loads(body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                raise ApiError(400, "bad_json", "request body is not valid JSON") from None
        if route.handler == "_live":
            return 200, {"ok": True}
        ctx = {"body": data, "query": query, "host": host}
        args = [params[a[5:]] if a.startswith("path:") else ctx[a] for a in route.args]
        fn: Callable = getattr(service, route.handler)
        return 200, jsonable(fn(*args))
    except ApiError as exc:
        return exc.status, exc.to_dict()
    except Exception:  # noqa: BLE001
        log.exception("unhandled error in %s %s", method, target)
        return 500, {"error": "internal", "message": "internal error"}


def make_handler(service: Service, static_dir: str | None) -> type[BaseHTTPRequestHandler]:
    root = os.path.realpath(static_dir) if static_dir and os.path.isdir(static_dir) else None
    csp = ("default-src 'self'; connect-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
           f"frame-ancestors {(chr(39) + 'self' + chr(39) + ' ' + os.environ.get('FRAME_ANCESTORS', '')).strip()}")

    class Handler(BaseHTTPRequestHandler):
        server_version = "ControlMyMiner"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *a: Any) -> None:  # noqa: D401
            log.debug("%s " + fmt, self.address_string(), *a)

        def _send(self, status: int, payload: bytes, ctype: str, extra: dict | None = None) -> None:
            self.send_response(status)
            for k, v in {**SECURITY_HEADERS, **(extra or {})}.items():
                self.send_header(k, v)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(payload)

        def _api(self) -> None:
            length = int(self.headers.get("content-length") or 0)
            if length > MAX_BODY:
                self._send(413, b'{"error":"too_large","message":"request body too large"}', "application/json")
                return
            body = self.rfile.read(length) if length else None
            headers = {k.lower(): v for k, v in self.headers.items()}
            status, data = dispatch(service, self.command, self.path, body, headers)
            self._send(status, json.dumps(data).encode(), "application/json", {"Cache-Control": "no-store", "X-Frame-Options": "DENY"})

        def _static(self) -> None:
            if not root:
                self._send(404, b"frontend not built", "text/plain")
                return
            rel = urlsplit(self.path).path.lstrip("/")
            cand = os.path.realpath(os.path.join(root, rel))
            target = cand if rel and cand.startswith(root + os.sep) and os.path.isfile(cand) else os.path.join(root, "index.html")
            with open(target, "rb") as fh:
                payload = fh.read()
            ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
            cache = "public, max-age=31536000, immutable" if "/assets/" in target else "no-cache"
            self._send(200, payload, ctype, {"Content-Security-Policy": csp, "Cache-Control": cache})

        def _route(self) -> None:
            if self.path.startswith("/api/") or self.path == "/api":
                self._api()
            elif self.command in ("GET", "HEAD"):
                self._static()
            else:
                self._send(405, b"", "text/plain")

        do_GET = do_HEAD = do_POST = do_PUT = do_PATCH = do_DELETE = _route

    return Handler


def serve(service: Service, host: str, port: int, static_dir: str | None) -> ThreadingHTTPServer:
    httpd = ThreadingHTTPServer((host, port), make_handler(service, static_dir))
    httpd.daemon_threads = True
    return httpd
