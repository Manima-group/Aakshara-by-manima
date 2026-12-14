# syntax=docker/dockerfile:1.7
# Aakshara API / worker / scheduler image (one image, different commands).
# Optional build secret `extra_ca` (PEM bundle) for builds behind a TLS-inspecting proxy; never stored in a layer.
ARG PYTHON_IMAGE=python:3.13-slim

FROM ${PYTHON_IMAGE} AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN --mount=type=secret,id=extra_ca \
    if [ -f /run/secrets/extra_ca ]; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install --no-cache-dir "uv==0.11.32"
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=extra_ca \
    if [ -f /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca UV_NATIVE_TLS=1; fi; \
    uv sync --frozen --no-dev --no-install-project
COPY aakshara ./aakshara
COPY alembic ./alembic
COPY alembic.ini ./
RUN --mount=type=secret,id=extra_ca \
    if [ -f /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca UV_NATIVE_TLS=1; fi; \
    uv sync --frozen --no-dev

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" \
    AAKSHARA_STORAGE_LOCAL_DIR=/var/lib/aakshara/storage
RUN groupadd --system --gid 10001 aakshara && useradd --system --uid 10001 --gid aakshara --home /app aakshara \
    && mkdir -p /var/lib/aakshara/storage && chown -R aakshara:aakshara /var/lib/aakshara
WORKDIR /app
COPY --from=build --chown=aakshara:aakshara /app /app
USER aakshara
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"
CMD ["uvicorn", "aakshara.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*", "--no-server-header"]
