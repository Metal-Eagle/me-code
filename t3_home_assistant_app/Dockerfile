# T3 Code's Linux release needs glibc, so not Alpine. T3 Code itself is not in the
# image: the app downloads the official release and checks it.
# Node.js is for agents, and for the tools they use.
FROM node:24-trixie-slim@sha256:fc3d17e5f2086c620cceb5410af6a7b1e44e6e3079865fbd991101784c896fe6 AS node

FROM python:3.13-slim-trixie@sha256:8ecf205d1da0963036b80808e1d91b2a92c6eb305ecf9e663b5b4934e33d0f1f

# What the installers of agents need, and agents themselves.
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates curl git procps unzip \
    && rm -rf /var/lib/apt/lists/*
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx \
    # T3 Code and its agents run as this user, the app itself as root. /private is only for the app.
    && useradd --uid 1000 --no-create-home --home-dir /data/home --shell /bin/bash t3 \
    && mkdir -m 700 /private

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.txt
COPY t3ha t3ha
COPY integration integration

ARG BUILD_VERSION=dev
ARG BUILD_ARCH=amd64
ENV APP_VERSION=${BUILD_VERSION} PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
LABEL org.opencontainers.image.source="https://github.com/Metal-Eagle/t3-home-assistant-app"
LABEL io.hass.type="app" io.hass.version="${BUILD_VERSION}" io.hass.arch="${BUILD_ARCH}"

HEALTHCHECK --interval=60s --timeout=5s --start-period=30s \
    CMD ["python", "-c", "import urllib.request as r; r.urlopen('http://127.0.0.1:8099/health', timeout=4)"]
CMD ["python", "-m", "t3ha"]
