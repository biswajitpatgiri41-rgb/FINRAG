FROM python:3.13.12-slim-bookworm@sha256:a58daefb915e1e03ad48f3ca4df8832065412c5c35cacb9d39f4229184de12b6 AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/finrag-venv

WORKDIR /workspace
RUN python -m pip install --no-cache-dir uv==0.13.15
COPY . .

ARG FINRAG_PACKAGE=finrag-api
ARG FINRAG_EXTRA=
RUN if [ -n "$FINRAG_EXTRA" ]; then \
      uv sync --frozen --no-dev --no-editable --package "$FINRAG_PACKAGE" --extra "$FINRAG_EXTRA"; \
    else \
      uv sync --frozen --no-dev --no-editable --package "$FINRAG_PACKAGE"; \
    fi

FROM python:3.13.12-slim-bookworm@sha256:a58daefb915e1e03ad48f3ca4df8832065412c5c35cacb9d39f4229184de12b6 AS runtime

ENV PATH="/opt/finrag-venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FINRAG_DATA_DIR=/var/lib/finrag

RUN groupadd --system finrag \
    && useradd --system --gid finrag --home-dir /var/lib/finrag finrag \
    && mkdir -p /var/lib/finrag \
    && chown finrag:finrag /var/lib/finrag
COPY --from=builder /opt/finrag-venv /opt/finrag-venv
COPY --from=builder /workspace/configs/model-pricing.json /app/configs/model-pricing.json
WORKDIR /app
USER finrag

FROM runtime AS mcp
HEALTHCHECK NONE
EXPOSE 8010
CMD ["finrag-mcp"]

FROM runtime AS worker
USER root
RUN apt-get update \
    && apt-get install --no-install-recommends -y tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*
USER finrag
HEALTHCHECK NONE
CMD ["finrag-worker"]

FROM runtime AS api
ENV FINRAG_MODEL_PRICING_FILE=/app/configs/model-pricing.json
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=2)" || exit 1
CMD ["uvicorn", "finrag_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
