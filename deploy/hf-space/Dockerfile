# ProcessGuard on a Hugging Face Docker Space (public demo).
# Same two stages as the repository Dockerfile, adapted to the Space runtime:
#   - the Space runs the container as user id 1000, so the app user is uid 1000;
#   - the Space proxy terminates HTTPS and forwards to app_port (7860, set in the Space README);
#   - public demo mode is on: per-visitor isolation, rate limits, CSRF and HTTPS checks (docs/SECURITY.md).
# PG_PUBLIC_ORIGIN must be set as a Space variable to https://<your-space-host> (the server refuses to start without it).
# Mock model unless PG_LLM_MODE=hf, HF_TOKEN (secret) and PG_DEPLOYMENT_CAP_USD are set and a model is selected and frozen.

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.11-slim
RUN useradd -m -u 1000 pg && mkdir -p /data && chown pg /data
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PG_DATA_DIR=/data \
    PG_WEB_DIST=/app/web/dist \
    PG_BIND_HOST=0.0.0.0 \
    PG_PUBLIC_DEMO=1 \
    PG_PUBLIC_EXAMPLES=on \
    PG_TRUSTED_PROXY_HOPS=1 \
    PG_SWEEP_FILE=/app/sweep/grid_results.json
WORKDIR /app
COPY --chown=pg processguard/ processguard/
COPY --chown=pg evidence/ evidence/
COPY --chown=pg pyproject.toml ./
COPY --chown=pg sweep/ sweep/
COPY --chown=pg --from=web /web/dist web/dist
USER pg
EXPOSE 7860
CMD ["python", "-m", "processguard.server.api", "--port", "7860"]
