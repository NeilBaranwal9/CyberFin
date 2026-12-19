# CyberFin V2 — Production Container Image (FastAPI + Streamlit SOC Command Center)
FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    LANG=C.UTF-8 \
    LC_ALL=C.UTF-8 \
    PIP_NO_CACHE_DIR=1 \
    STREAMLIT_SERVER_PORT=8501 \
    STREAMLIT_SERVER_ADDRESS=0.0.0.0 \
    STREAMLIT_BROWSER_GATHER_USAGE_STATS=false

WORKDIR /app

# libgomp1 is required by LightGBM; gcc/g++ build wheels cleanly if needed
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgomp1 \
        gcc \
        g++ \
    && rm -rf /var/lib/apt/lists/*

# Layer-cached dependencies (install CPU-only PyTorch first to keep image lean)
COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip install --index-url https://download.pytorch.org/whl/cpu "torch>=2.2.0" && \
    pip install -r requirements.txt

# Copy application source
COPY . .

# Create runtime directories owned by non-root user
RUN useradd --create-home --shell /bin/bash cyberfin && \
    mkdir -p /app/data /app/models && \
    chown -R cyberfin:cyberfin /app

USER cyberfin

EXPOSE 8000 8501

# Pure-Python health check (no curl dependency in slim image)
HEALTHCHECK --interval=30s --timeout=10s --start-period=45s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8501/_stcore/health', timeout=5)"

CMD ["sh", "-c", "python scripts/bootstrap.py && exec streamlit run dashboard_enhanced.py --server.address=0.0.0.0 --server.port=8501"]
