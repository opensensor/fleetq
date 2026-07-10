#!/usr/bin/env bash
# Vendor the local fleetq source into the add-on build context so the image can
# be built BEFORE fleetq is published to git/PyPI. Run this from the add-on dir
# right before building the add-on locally.
#
#   ./build-prep.sh          # copies ../../fleetq -> ./fleetq_src
#
# For production, skip this: the Dockerfile falls back to installing fleetq from
# git (FLEETQ_REPO/FLEETQ_REF in build.yaml).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
src="${here}/../../fleetq"
dst="${here}/fleetq_src"

if [ ! -f "${src}/pyproject.toml" ]; then
    echo "error: fleetq source not found at ${src}" >&2
    exit 1
fi

rm -rf "${dst}"
mkdir -p "${dst}"
# Copy the package + packaging metadata, skipping venv/build/data cruft.
cp -r "${src}/fleetq" "${src}/pyproject.toml" "${src}/README.md" "${dst}/"
echo "Vendored fleetq -> ${dst}"
