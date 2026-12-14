# syntax=docker/dockerfile:1.7
# Aakshara web (Next.js standalone output). API_ORIGIN is baked into the same-origin /api rewrite at build time.
ARG NODE_IMAGE=node:24-alpine

FROM ${NODE_IMAGE} AS deps
WORKDIR /app
COPY package.json package-lock.json .npmrc ./
RUN --mount=type=secret,id=extra_ca \
    if grep -qs "BEGIN CERTIFICATE" /run/secrets/extra_ca; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi; \
    npm ci --no-audit --no-fund

FROM ${NODE_IMAGE} AS build
ARG API_ORIGIN=http://api:8000
# NODE_USE_ENV_PROXY lets next/font's fetch honour HTTPS_PROXY when a build proxy is configured (no-op otherwise).
ENV NEXT_TELEMETRY_DISABLED=1 NEXT_OUTPUT=standalone API_ORIGIN=${API_ORIGIN} NODE_USE_ENV_PROXY=1
WORKDIR /app
COPY --from=deps /app/node_modules ./node_modules
COPY . .
# next/font downloads the Google fonts at build time and self-hosts them (no runtime calls to Google).
RUN --mount=type=secret,id=extra_ca \
    if grep -qs "BEGIN CERTIFICATE" /run/secrets/extra_ca; then export NODE_EXTRA_CA_CERTS=/run/secrets/extra_ca; fi; \
    npm run build

FROM ${NODE_IMAGE} AS runtime
# OS_UPGRADE=false only for offline/air-gapped builds; release builds keep the default.
ARG OS_UPGRADE=true
ENV NODE_ENV=production NEXT_TELEMETRY_DISABLED=1 PORT=3000 HOSTNAME=0.0.0.0
WORKDIR /app
# OS security updates; npm/corepack are build-time only, so they are removed from the runtime image.
RUN --mount=type=secret,id=extra_ca \
    if grep -qs "BEGIN CERTIFICATE" /run/secrets/extra_ca; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    if [ "$OS_UPGRADE" = "true" ]; then apk upgrade --no-cache; fi; \
    rm -rf /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/corepack /usr/local/bin/npm /usr/local/bin/npx /usr/local/bin/corepack
RUN addgroup -S -g 10001 aakshara && adduser -S -u 10001 -G aakshara aakshara
COPY --from=build --chown=aakshara:aakshara /app/.next/standalone ./
COPY --from=build --chown=aakshara:aakshara /app/.next/static ./.next/static
COPY --from=build --chown=aakshara:aakshara /app/public ./public
USER aakshara
EXPOSE 3000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=5 \
  CMD wget -q -O /dev/null http://127.0.0.1:3000/ || exit 1
CMD ["node", "server.js"]
