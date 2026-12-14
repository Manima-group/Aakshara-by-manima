# syntax=docker/dockerfile:1.7
# Aakshara API / worker / scheduler image (one image, different commands).
# Optional build secret `extra_ca` (PEM bundle) for builds behind a TLS-inspecting proxy; never stored in a layer.
ARG PYTHON_IMAGE=python:3.13-slim

FROM ${PYTHON_IMAGE} AS build
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
RUN --mount=type=secret,id=extra_ca \
    if grep -qs "BEGIN CERTIFICATE" /run/secrets/extra_ca; then export PIP_CERT=/run/secrets/extra_ca; fi; \
    pip install --no-cache-dir "uv==0.11.32"
COPY pyproject.toml uv.lock ./
RUN --mount=type=secret,id=extra_ca \
    if grep -qs "BEGIN CERTIFICATE" /run/secrets/extra_ca; then export SSL_CERT_FILE=/run/secrets/extra_ca UV_NATIVE_TLS=1; fi; \
    uv sync --frozen --no-dev --no-install-project
COPY aakshara ./aakshara
COPY alembic ./alembic
COPY alembic.ini ./
RUN --mount=type=secret,id=extra_ca \
    if grep -qs "BEGIN CERTIFICATE" /run/secrets/extra_ca; then export SSL_CERT_FILE=/run/secrets/extra_ca UV_NATIVE_TLS=1; fi; \
    uv sync --frozen --no-dev

FROM ${PYTHON_IMAGE} AS runtime
# OS_UPGRADE=false only for offline/air-gapped builds; release builds keep the default.
ARG OS_UPGRADE=true
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PATH="/app/.venv/bin:$PATH" \
    AAKSHARA_STORAGE_LOCAL_DIR=/var/lib/aakshara/storage
# Security updates for the base OS; drop pip/ensurepip (vendored copies trip scanners and are unused at runtime).
RUN --mount=type=secret,id=extra_ca \
    set -eu; APT_OPTS=""; \
    if grep -qs "BEGIN CERTIFICATE" /run/secrets/extra_ca; then install -m 0644 /run/secrets/extra_ca /tmp/extra_ca.pem; \
      APT_OPTS="-o Acquire::https::CAInfo=/tmp/extra_ca.pem"; \
      sed -i 's|http://deb.debian.org|https://deb.debian.org|g' /etc/apt/sources.list.d/debian.sources; fi; \
    if [ "$OS_UPGRADE" = "true" ]; then apt-get $APT_OPTS update && apt-get $APT_OPTS -y upgrade && rm -rf /var/lib/apt/lists/*; fi; \
    rm -f /tmp/extra_ca.pem; \
    rm -rf /usr/local/lib/python3*/site-packages/pip* /usr/local/lib/python3*/ensurepip /usr/local/bin/pip*
RUN groupadd --system --gid 10001 aakshara && useradd --system --uid 10001 --gid aakshara --home /app aakshara \
    && mkdir -p /var/lib/aakshara/storage && chown -R aakshara:aakshara /var/lib/aakshara
WORKDIR /app
COPY --from=build --chown=aakshara:aakshara /app /app
USER aakshara
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"
ENV API_WORKERS=2
# Multiple worker processes per container (Python request handling is CPU-bound per process); scale containers too.
CMD ["sh", "-c", "exec uvicorn aakshara.main:app --host 0.0.0.0 --port 8000 --workers \"$API_WORKERS\" --proxy-headers --forwarded-allow-ips '*' --no-server-header"]
