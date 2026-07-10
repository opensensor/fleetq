#!/usr/bin/with-contenv bashio
# Entry point: translate add-on options into fleetq's env vars and launch it.
set -e

export FLEETQ_HOST="0.0.0.0"
export FLEETQ_PORT="8000"
# Persistent add-on storage — SQLite DB and uploaded g-code survive restarts.
export FLEETQ_DATA_DIR="/data"
export FLEETQ_POLL_INTERVAL="$(bashio::config 'poll_interval')"

# Absolute URL printers use to reach us (for push-mode g-code download URLs).
if bashio::config.has_value 'public_url'; then
    export FLEETQ_PUBLIC_URL="$(bashio::config 'public_url')"
    bashio::log.info "Public URL for phone-home printers: ${FLEETQ_PUBLIC_URL}"
else
    bashio::log.warning \
        "No 'public_url' set — push-mode (phone-home) printers won't be able to \
download g-code until you set it to this host's LAN address, e.g. http://192.168.1.10:8000"
fi

bashio::log.info "Starting fleetq on :${FLEETQ_PORT} (data=${FLEETQ_DATA_DIR}, poll=${FLEETQ_POLL_INTERVAL}s)"
exec python3 -m fleetq
