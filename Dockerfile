# ProcessGuard local container (M3). Local use only: no public deployment, no paid services.
# Stage 1 builds the React frontend; stage 2 is the Python 3.11 standard-library server.

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PG_DATA_DIR=/data \
    PG_WEB_DIST=/app/web/dist \
    # Inside the container only; docker-compose publishes the port on the host's 127.0.0.1.
    PG_BIND_HOST=0.0.0.0
WORKDIR /app
COPY processguard/ processguard/
COPY evidence/ evidence/
COPY pyproject.toml ./
COPY --from=web /web/dist web/dist
RUN useradd --system --uid 10001 pg && mkdir -p /data && chown pg /data
USER pg
# No VOLUME instruction on purpose: an anonymous volume would be a mount point and would be reported as durable,
# yet it is discarded when the container is recreated. Mount a named volume at /data (docker-compose.yml) for
# durable history; without one, /data is the container's writable layer and /healthz reports "ephemeral".
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz').status==200 else 1)"
CMD ["python", "-m", "processguard.server.api", "--port", "8000"]
