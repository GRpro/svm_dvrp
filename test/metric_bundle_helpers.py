"""Test-only MetricBundle equality helpers (not used by production metric CLIs)."""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

METRIC_FAMILY_KEYS = (
    "drive_routes",
    "vehicle_unloads",
    "client_states",
    "vehicle_states",
    "client_served",
)

MetricBundle = Dict[str, List[Dict[str, Any]]]


def empty_metric_bundle() -> MetricBundle:
    return {key: [] for key in METRIC_FAMILY_KEYS}


def normalize_metric_bundle(bundle: Mapping[str, Sequence[Mapping[str, Any]]]) -> MetricBundle:
    """Stable structure for equality: families sorted, rows sorted by sorted item tuples."""

    def _freeze(value: Any) -> Any:
        if isinstance(value, dict):
            return tuple(sorted((k, _freeze(v)) for k, v in value.items()))
        if isinstance(value, list):
            return tuple(_freeze(v) for v in value)
        return value

    def _row_key(row: Mapping[str, Any]) -> tuple:
        return tuple(sorted((k, _freeze(v)) for k, v in row.items()))

    out: MetricBundle = empty_metric_bundle()
    for key in METRIC_FAMILY_KEYS:
        rows = [dict(r) for r in bundle.get(key, [])]
        rows.sort(key=_row_key)
        out[key] = rows
    return out
