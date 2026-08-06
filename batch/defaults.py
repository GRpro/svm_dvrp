"""Batch-local timing and solver defaults (independent of NetConfig)."""

UNLOAD_SECONDS = 360  # 6 minutes
SERVICE_SECONDS = 180  # 3 minutes

MAX_UNLOADS_PET_TRIP = 10
MAX_VEHICLE_TRIPS = 5

VEHICLE_TRUNK_CAPACITY = 20000  # dm3

MAX_BATCH_MODEL_COMPUTE_TIME_SEC = 3600 * 6  # 6 hours
