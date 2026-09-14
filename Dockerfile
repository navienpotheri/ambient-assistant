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

EXPOSE 8000

# Railway injects $PORT at runtime; shell form so it actually expands.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
