# ---- frontend build stage ----
FROM node:20-slim AS frontend-build
WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---- python runtime stage ----
FROM python:3.11-slim

WORKDIR /app

# Playwright needs its own browser binary plus OS-level libs (fonts, codecs) that
# aren't in the slim base image - `playwright install --with-deps` pulls both.
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY app ./app
COPY scripts ./scripts

RUN pip install --no-cache-dir -e . \
    && playwright install --with-deps chromium

# Built dashboard SPA - same relative path (frontend/dist) as local dev, so
# app/routes/web.py and app/main.py resolve it identically in both environments.
COPY --from=frontend-build /frontend/dist ./frontend/dist

EXPOSE 8000

# Railway injects $PORT at runtime; shell form so it actually expands.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
