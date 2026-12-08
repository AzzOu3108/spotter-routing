# One image for the whole app (DEV-34): Django serves the API and the built React app
# on one port. Runs as-is on any host that runs containers (Railway, Fly.io, Render...).
#
# How to build and run it: backend/README.md, "Production". No secret is baked in: the
# provider key and the Django secret key are passed as environment variables at run time.

# --- 1. Build the React app -------------------------------------------------------------
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# --- 2. Django + gunicorn -----------------------------------------------------------------
FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000
WORKDIR /app/backend
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt
COPY backend/ ./
COPY --from=frontend /app/frontend/dist /app/frontend/dist
# Gzip and Brotli copies next to each file; WhiteNoise sends the smallest one the browser
# accepts. Brotli copies need the Brotli package, which is not installed: gzip only.
RUN python -m whitenoise.compress --quiet /app/frontend/dist \
    && useradd --no-create-home --uid 10001 app
USER app
EXPOSE 8000
# The deploy check stops a misconfigured or incomplete container before it serves
# anything (missing secret key, missing frontend build...). gunicorn.conf.py holds the
# server settings.
CMD ["sh", "-c", "python manage.py check --deploy --fail-level WARNING && exec gunicorn config.wsgi"]
