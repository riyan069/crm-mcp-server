# Slim image, runs as a non-root user.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src \
    MCP_TRANSPORT=http \
    MCP_HOST=0.0.0.0 \
    CRM_DB_PATH=/app/data/crm.db

WORKDIR /app

# Install dependencies first so Docker can cache this layer.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src ./src

# Create an unprivileged user and give it the folder where SQLite writes its file.
RUN useradd --create-home --uid 10001 appuser \
    && mkdir -p /app/data \
    && chown -R appuser:appuser /app/data
USER appuser

# Render sets PORT itself (default 10000); 8000 is the fallback for local `docker run`.
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/health' % os.environ.get('PORT','8000'), timeout=3)" || exit 1

# MCP_API_TOKEN must be provided at runtime (never baked into the image).
CMD ["python", "-m", "crm_mcp.server"]
