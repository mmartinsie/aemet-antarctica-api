# Image of the API. Built by compose.yaml (service "api").
FROM python:3.12-slim

# No .pyc files, logs straight to the console, no pip cache inside the image.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install .

# Run as a normal user, not root. It can only write to /data, where the SQLite cache lives
# (a volume in compose.yaml, so the cache survives restarts and new images).
RUN useradd --create-home app && mkdir /data && chown app /data
USER app
ENV DATABASE_PATH=/data/aemet_cache.sqlite3

EXPOSE 8000
# One process: the per-station download lock lives in memory (see docs/DECISIONS.md).
CMD ["uvicorn", "aemet_api.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000"]
