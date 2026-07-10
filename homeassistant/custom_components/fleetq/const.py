"""Constants for the fleetq integration."""

from __future__ import annotations

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "fleetq"

DEFAULT_URL = "http://localhost:8000"

CONF_URL = "url"

SCAN_INTERVAL = timedelta(seconds=15)

PLATFORMS: list[Platform] = [Platform.SENSOR, Platform.BUTTON]

# Events fired on the HA bus when a job transitions to a terminal state.
EVENT_JOB_FINISHED = "fleetq_job_finished"
EVENT_JOB_FAILED = "fleetq_job_failed"

# Service names.
SERVICE_ENQUEUE = "enqueue"
SERVICE_JOB_ACTION = "job_action"
SERVICE_CANCEL_JOB = "cancel_job"
SERVICE_APPROVE_CONNECT_PRINTER = "approve_connect_printer"
