# One image for the hosted app (OpenSpec change deploy-to-coolify, design D2): the built frontend and the API,
# served from one origin by src.server (API under /api). Build from the repository root:
#   docker build --build-arg APP_REVISION=$(git rev-parse HEAD) -t ynab-flow .

# --- Frontend: static build that calls the API on its own origin (/api) ---
FROM node:22-bookworm-slim AS frontend
RUN corepack enable && corepack prepare pnpm@12.15.0 --activate
WORKDIR /build
COPY frontend/package.json frontend/pnpm-lock.yaml frontend/pnpm-workspace.yaml frontend/.npmrc ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
RUN VITE_BASE_PATH=/ pnpm run build

# --- App: Python API + the frontend files ---
FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
# curl: Coolify runs the health check inside the container
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/ ./
COPY --from=frontend /build/dist ./static
# The models live on a volume mounted here; an empty volume takes this directory's owner
RUN mkdir -p /app/models && chown app:app /app/models

ARG APP_REVISION=dev
ENV APP_REVISION=${APP_REVISION} \
    STATIC_DIR=/app/static
LABEL org.opencontainers.image.source="https://github.com/cm0s/ynab-flow" \
      org.opencontainers.image.revision="${APP_REVISION}"

USER app
EXPOSE 8000
# One process: the sign-in limits and job locks live in memory. FORWARDED_ALLOW_IPS (Uvicorn's own setting,
# default 127.0.0.1) names the reverse proxy whose X-Forwarded-For is trusted.
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn src.server:app --host 0.0.0.0 --port 8000 --proxy-headers"]
