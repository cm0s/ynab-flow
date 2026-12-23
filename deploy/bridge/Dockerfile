# Proton Mail Bridge for the hosted app, built from Proton's own source at a pinned release
# (OpenSpec change deploy-to-coolify, design D4). There is no official image; community images are not used.
#
#   docker build -t proton-bridge:local deploy/bridge
#
# To update: set BRIDGE_VERSION to the new release tag and BRIDGE_COMMIT to the commit it points to
# (gh api repos/ProtonMail/proton-bridge/git/ref/tags/<tag>), check go.mod's toolchain line against
# GO_IMAGE, and rebuild. The build stops if the tag no longer points to the recorded commit.

ARG BRIDGE_VERSION=v3.27.3
ARG BRIDGE_COMMIT=4bc8b5de314532a03d5a02fedbed919adb8740eb
ARG GO_IMAGE=golang:1.26.7-trixie
ARG RUNTIME_IMAGE=debian:trixie-slim

FROM ${GO_IMAGE} AS build
ARG BRIDGE_VERSION
ARG BRIDGE_COMMIT
RUN apt-get update \
    && apt-get install -y --no-install-recommends libsecret-1-dev libfido2-dev libcbor-dev libssl-dev \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /src
RUN git clone --depth 1 --branch "${BRIDGE_VERSION}" https://github.com/ProtonMail/proton-bridge.git . \
    && actual="$(git rev-parse HEAD)" \
    && if [ "${actual}" != "${BRIDGE_COMMIT}" ]; then \
         echo "Tag ${BRIDGE_VERSION} points to ${actual}, expected ${BRIDGE_COMMIT}" >&2; exit 1; \
       fi
# GOTOOLCHAIN=local: build with the image's Go, never a toolchain downloaded at build time
RUN GOTOOLCHAIN=local BRIDGE_APP_VERSION="${BRIDGE_VERSION#v}" make build-nogui

FROM ${RUNTIME_IMAGE}
ARG BRIDGE_VERSION
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates gnupg pass socat \
       libsecret-1-0 libfido2-1 libcbor0.10 libssl3t64 \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --uid 10002 --create-home --home-dir /home/bridge --shell /usr/sbin/nologin bridge
COPY --from=build /src/bridge /usr/local/bin/bridge
COPY entrypoint.sh /usr/local/bin/bridge-entrypoint
RUN chmod 0755 /usr/local/bin/bridge-entrypoint
LABEL org.opencontainers.image.title="proton-bridge" \
      org.opencontainers.image.description="Proton Mail Bridge ${BRIDGE_VERSION}, built from github.com/ProtonMail/proton-bridge" \
      org.opencontainers.image.source="https://github.com/cm0s/ynab-flow" \
      org.opencontainers.image.version="${BRIDGE_VERSION}"
ENV HOME=/home/bridge BRIDGE_VERSION=${BRIDGE_VERSION}
USER bridge
WORKDIR /home/bridge
# Bridge's accounts, vault, keychain (pass + GPG) and certificate all live under the home directory
VOLUME ["/home/bridge"]
EXPOSE 11143
ENTRYPOINT ["bridge-entrypoint"]
CMD ["run"]
