#!/usr/bin/env bash
set -euxo pipefail

PMIX_VERSION="${1:-${PMIX_VERSION:-5.0.9}}"
PRTE_VERSION="${2:-${PRTE_VERSION:-3.0.9}}"
PMIX_PREFIX="${PMIX_PREFIX:-/opt/pmix}"
PRTE_PREFIX="${PRTE_PREFIX:-/opt/prte}"
BUILD_DIR="/tmp/build-stack"

echo ">>> Building PMIx v${PMIX_VERSION} + PRRTE v${PRTE_VERSION}"

rm -rf "${BUILD_DIR}"
mkdir -p "${BUILD_DIR}"
cd "${BUILD_DIR}"

if command -v apt-get &>/dev/null; then
    apt-get update
    apt-get install -y --no-install-recommends \
        libevent-dev libhwloc-dev curl build-essential \
        autoconf automake libtool flex pkg-config
elif command -v yum &>/dev/null; then
    yum install -y libevent-devel hwloc-devel autoconf automake libtool flex pkgconfig
elif command -v apk &>/dev/null; then
    apk add --no-cache libevent-dev hwloc-dev autoconf automake libtool flex pkgconf
else
    echo "ERROR: No supported package manager found"
    exit 1
fi

# ── PMIx ──────────────────────────────────────────────────────────────────
PMIX_SRC="pmix-${PMIX_VERSION}"
curl -fsSL \
    "https://github.com/openpmix/openpmix/releases/download/v${PMIX_VERSION}/${PMIX_SRC}.tar.bz2" \
    -o "${PMIX_SRC}.tar.bz2"
tar -xjf "${PMIX_SRC}.tar.bz2"
cd "${PMIX_SRC}"
./configure \
    --prefix="${PMIX_PREFIX}" \
    --enable-shared \
    --disable-static \
    --disable-sphinx
make -j"$(nproc)"
make install
cd "${BUILD_DIR}"

PRTE_SRC="prrte-${PRTE_VERSION}"
curl -fsSL \
    "https://github.com/openpmix/prrte/releases/download/v${PRTE_VERSION}/${PRTE_SRC}.tar.gz" \
    -o "${PRTE_SRC}.tar.gz"
tar -xzf "${PRTE_SRC}.tar.gz"
cd "${PRTE_SRC}"
PKG_CONFIG_PATH="${PMIX_PREFIX}/lib/pkgconfig" \
./configure \
    --prefix="${PRTE_PREFIX}" \
    --with-pmix="${PMIX_PREFIX}" \
    --enable-shared \
    --disable-static
make -j"$(nproc)"
make install

echo ">>> PMIx v${PMIX_VERSION} → ${PMIX_PREFIX}"
echo ">>> PRRTE v${PRTE_VERSION} → ${PRTE_PREFIX}"
