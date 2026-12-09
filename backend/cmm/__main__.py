"""Start: `python -m cmm`.

Umgebungsvariablen (Standardwerte):
  DATA_DIR=/data              Datenbank (controlmyminer.sqlite)
  PORT=8786                   Port des Dashboards
  FRONTEND_DIR=/app/frontend  gebautes Frontend
  ALLOWED_HOSTS=              zusaetzliche erlaubte Hostnamen (Komma-getrennt)
  FRAME_ANCESTORS=            zusaetzliche erlaubte Einbettungs-Urspruenge
  LOG_LEVEL=INFO
"""
from __future__ import annotations

import logging
import os
import signal
import threading

from .server import serve
from .service import VERSION, Service
from .store import Store


def main() -> None:
    logging.basicConfig(level=os.environ.get("LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    data = os.environ.get("DATA_DIR", "/data")
    port = int(os.environ.get("PORT", "8786"))
    service = Service(Store(os.path.join(data, "controlmyminer.sqlite")))
    service.start()
    httpd = serve(service, "0.0.0.0", port, os.environ.get("FRONTEND_DIR", "/app/frontend"))
    stop = threading.Event()

    def shutdown(*_a: object) -> None:
        if not stop.is_set():
            stop.set()
            threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, shutdown)
    signal.signal(signal.SIGINT, shutdown)
    logging.getLogger("cmm").info("ControlMyMiner %s on port %d", VERSION, port)
    httpd.serve_forever()
    service.stop()


if __name__ == "__main__":
    main()
