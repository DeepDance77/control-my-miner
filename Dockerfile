# ControlMyMiner: Dashboard und Backend in EINEM Prozess, nur Python-Standardbibliothek.
# Baubar fuer linux/amd64 und linux/arm64 (Raspberry Pi 5):
#   docker buildx build --platform linux/amd64,linux/arm64 -t control-my-miner:dev .

# ---------- Stufe 1: Frontend bauen ----------
FROM node:22-bookworm-slim AS frontend
WORKDIR /src
COPY frontend/package.json ./
RUN npm install --no-audit --no-fund --loglevel=error
COPY frontend/ ./
RUN node build.mjs && test -f dist/index.html

# ---------- Stufe 2: Laufzeit ----------
FROM python:3.12-slim-bookworm AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN apt-get update && apt-get install -y --no-install-recommends tini && rm -rf /var/lib/apt/lists/*
COPY backend /build/backend
RUN pip install /build/backend && rm -rf /build
RUN groupadd -g 1000 cmm && useradd -u 1000 -g 1000 -m cmm && mkdir -p /data /app/frontend && chown -R 1000:1000 /data
COPY --from=frontend /src/dist /app/frontend
ENV DATA_DIR=/data PORT=8786 FRONTEND_DIR=/app/frontend LOG_LEVEL=INFO
USER cmm
VOLUME ["/data"]
EXPOSE 8786
HEALTHCHECK --interval=30s --timeout=10s --start-period=20s --retries=3 \
  CMD ["python", "-c", "import os,sys,urllib.request as u; sys.exit(0 if u.urlopen('http://127.0.0.1:%s/api/health/live' % os.environ.get('PORT','8786'), timeout=5).status == 200 else 1)"]
ENTRYPOINT ["/usr/bin/tini", "--", "python", "-m", "cmm"]
