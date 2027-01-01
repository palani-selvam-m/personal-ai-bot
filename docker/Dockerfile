# The app with everything it needs: the pages, the backend, and the Teams connector.

FROM --platform=$BUILDPLATFORM node:24-slim AS pages
WORKDIR /pages
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# Unofficial, so always the version that was looked at. See README, "Teams".
FROM --platform=$BUILDPLATFORM node:24-slim AS teams
RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates
RUN git clone https://github.com/Vishnuhh/msteams-personal-mcp.git /teams \
    && cd /teams && git checkout b7a594b && npm ci --omit=dev --ignore-scripts && rm -rf .git

FROM node:24-slim AS node

# What the daily backup runs in.
FROM postgres:17-alpine AS backup
RUN apk add --no-cache curl
COPY docker/backup.sh /backup.sh
ENTRYPOINT ["sh", "/backup.sh"]

FROM python:3.12-slim AS app
RUN apt-get update && apt-get install -y --no-install-recommends libstdc++6 libatomic1 \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
WORKDIR /app/backend
# The packages first: they change less often than the code, so an update is quick.
COPY backend/pyproject.toml docker/constraints.txt /tmp/
RUN python -c "import tomllib; print(*tomllib.load(open('/tmp/pyproject.toml', 'rb'))['project']['dependencies'], sep='\n')" > /tmp/wanted.txt \
    && pip install --no-cache-dir -r /tmp/wanted.txt -c /tmp/constraints.txt
COPY --from=teams /teams /app/vendor/msteams-personal-mcp
COPY --from=pages /pages/dist /app/frontend/dist
COPY backend/src ./src
COPY docker/start.sh /start.sh
ENV PYTHONPATH=/app/backend/src PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
RUN useradd --uid 10001 --create-home app && mkdir data && chown app data \
    && ln -s /run/app/env /app/.env
ENTRYPOINT ["sh", "/start.sh"]
# One process only: what is new is passed to open pages in its memory.
CMD ["python", "-m", "uvicorn", "assistant.interfaces.http.app:app", "--host", "0.0.0.0", \
     "--port", "8000", "--timeout-graceful-shutdown", "5"]
