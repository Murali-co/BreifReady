FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    NLI_MODEL_PATH=/app/models/nli-deberta-v3-small-onnx

WORKDIR /app

RUN pip install --no-cache-dir uv==0.13.9

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev

# Download the NLI model during build
COPY scripts ./scripts
RUN uv run python scripts/download_nli_model.py

COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
COPY scripts ./scripts

EXPOSE 8000

CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
