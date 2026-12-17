FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HOME=/tmp \
    MPLCONFIGDIR=/tmp/matplotlib

WORKDIR /app

# Minimal OS packages: curl for Docker healthcheck, DejaVu fonts for Matplotlib/ReportLab rendering
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates \
    curl \
    fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system appuser && useradd --system --gid appuser --home-dir /tmp appuser

COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

COPY pyproject.toml ./pyproject.toml
COPY app ./app

RUN mkdir -p /app/data/uploads /tmp/matplotlib \
    && chown -R appuser:appuser /app/data /tmp/matplotlib

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
    CMD ["curl", "-fsS", "http://127.0.0.1:8000/api/v1/ready"]

# Single Uvicorn worker ensures deterministic SQLite writes, in-process TTL/LRU cache metrics,
# and threading.Timer DuckDB query interrupts stay synchronized without cross-worker lock contention.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
