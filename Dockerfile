# syntax=docker/dockerfile:1
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/app/.cache/huggingface

WORKDIR /app

# Install runtime dependencies first to leverage Docker layer caching.
# Defaults to CPU-only PyTorch wheels for smaller image size; override with
# --build-arg TORCH_INDEX_URL=https://download.pytorch.org/whl/cu121 for CUDA.
ARG TORCH_INDEX_URL=https://download.pytorch.org/whl/cpu
COPY requirements.txt pyproject.toml README.md ./
RUN pip install --upgrade pip \
    && pip install --extra-index-url "${TORCH_INDEX_URL}" -r requirements.txt

# Copy package source, prompts, and frozen corpus/index artifacts
COPY src ./src
COPY prompts ./prompts
COPY data/versions/corpus-v0.2 ./data/versions/corpus-v0.2
COPY data/versions/corpus-v2.1 ./data/versions/corpus-v2.1
COPY experiments/indexes/corpus-v2.1 ./experiments/indexes/corpus-v2.1

RUN pip install --no-deps -e . \
    && useradd --create-home --shell /bin/bash appuser \
    && mkdir -p /app/.cache /app/experiments/runs/generation/traces \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=3)" || exit 1

CMD ["uvicorn", "legal_rag.api.app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
