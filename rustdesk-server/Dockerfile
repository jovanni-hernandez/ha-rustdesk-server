ARG BUILD_FROM=ghcr.io/home-assistant/base:3.24
FROM ${BUILD_FROM}

SHELL ["/bin/bash", "-o", "pipefail", "-c"]

RUN apk add --no-cache python3

ARG RUSTDESK_SERVER_VERSION=1.1.16
ARG RUSTDESK_SERVER_AMD64_SHA256=0565c41affe6c3f409b0bddfaf5a24ccbf3f64f5f8e3fec250b69a0d5f6bdbcf

RUN \
    apk add --no-cache --virtual .build-deps curl unzip \
    && curl --fail --location --retry 3 --output /tmp/rustdesk-server.zip \
        "https://github.com/rustdesk/rustdesk-server/releases/download/${RUSTDESK_SERVER_VERSION}/rustdesk-server-linux-amd64.zip" \
    && echo "${RUSTDESK_SERVER_AMD64_SHA256}  /tmp/rustdesk-server.zip" | sha256sum -c - \
    && unzip -q /tmp/rustdesk-server.zip -d /tmp/rustdesk-server \
    && mkdir -p /opt/rustdesk-server \
    && mv /tmp/rustdesk-server/amd64/hbbs /opt/rustdesk-server/hbbs \
    && mv /tmp/rustdesk-server/amd64/hbbr /opt/rustdesk-server/hbbr \
    && chmod 0755 /opt/rustdesk-server/hbbs /opt/rustdesk-server/hbbr \
    && rm -rf /tmp/rustdesk-server /tmp/rustdesk-server.zip \
    && apk del --no-cache --purge .build-deps

RUN \
    addgroup -S rustdesk \
    && adduser -S -D -H -h /data -s /bin/false -G rustdesk rustdesk

COPY rootfs /

RUN chmod 0755 \
    /etc/s6-overlay/s6-rc.d/data-init/run \
    /etc/s6-overlay/s6-rc.d/rustdesk-panel/run \
    /usr/local/bin/rustdesk-panel.py

ARG BUILD_DATE
ARG BUILD_DESCRIPTION
ARG BUILD_NAME
ARG BUILD_REF
ARG BUILD_REPOSITORY
ARG BUILD_VERSION

LABEL \
    io.hass.type="app" \
    io.hass.name="${BUILD_NAME}" \
    io.hass.description="${BUILD_DESCRIPTION}" \
    io.hass.version="${BUILD_VERSION}" \
    io.hass.arch="amd64" \
    org.opencontainers.image.created="${BUILD_DATE}" \
    org.opencontainers.image.revision="${BUILD_REF}" \
    org.opencontainers.image.source="https://github.com/${BUILD_REPOSITORY}"
