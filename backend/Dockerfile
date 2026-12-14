# SERN Backend Production Container
# Build from repository root: docker build -f backend/Dockerfile -t sern2-backend .
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Install system dependencies for PostgreSQL client libs and healthcheck probe
RUN apt-get update && apt-get install -y --no-install-recommends \
    gcc \
    g++ \
    libpq-dev \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Copy backend requirements and install
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy ML inference package and trained artifact (read-only) + backend source
COPY AccidentDetectionML/ml_module /app/AccidentDetectionML/ml_module
COPY AccidentDetectionML/models /app/AccidentDetectionML/models
COPY backend /app/backend

# Create non-root runtime user and prepare writable uploads directory
RUN groupadd --system sern && useradd --system --gid sern --home /app sern \
    && mkdir -p /app/backend/uploads \
    && chown -R sern:sern /app

WORKDIR /app/backend
USER sern

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD sh -c 'curl -fsS "http://127.0.0.1:${PORT:-8000}/api/health" || exit 1'

CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers"]
