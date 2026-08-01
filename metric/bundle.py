"""Shared in-memory metric payloads (compute separate from CSV write)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Mapping, MutableMapping, Sequence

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


def bundle_from_collectors(
    *,
    m_drive: Sequence[Dict[str, Any]] | None = None,
    m_unload: Sequence[Dict[str, Any]] | None = None,
    m_cstate: Sequence[Dict[str, Any]] | None = None,
    m_vstate: Sequence[Dict[str, Any]] | None = None,
    m_served: Sequence[Dict[str, Any]] | None = None,
) -> MetricBundle:
    """Copy WriteMetrics collector list-tokens into a MetricBundle."""
    return {
        "drive_routes": [dict(row) for row in (m_drive or [])],
        "vehicle_unloads": [dict(row) for row in (m_unload or [])],
        "client_states": [dict(row) for row in (m_cstate or [])],
        "vehicle_states": [dict(row) for row in (m_vstate or [])],
        "client_served": [dict(row) for row in (m_served or [])],
    }


def normalize_metric_bundle(bundle: Mapping[str, Sequence[Mapping[str, Any]]]) -> MetricBundle:
    """Stable structure for equality: families sorted, rows sorted by sorted item tuples."""

    def _row_key(row: Mapping[str, Any]) -> tuple:
        return tuple(sorted((k, _freeze(v)) for k, v in row.items()))

    out: MetricBundle = empty_metric_bundle()
    for key in METRIC_FAMILY_KEYS:
        rows = [dict(r) for r in bundle.get(key, [])]
        rows.sort(key=_row_key)
        out[key] = rows
    return out


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return tuple(sorted((k, _freeze(v)) for k, v in value.items()))
    if isinstance(value, list):
        return tuple(_freeze(v) for v in value)
    return value


def write_metric_bundle(
    bundle: Mapping[str, Sequence[Mapping[str, Any]]],
    metric_dir: Path | str,
    *,
    day: int = 1,
) -> Dict[str, Path]:
    """Write the five CSV families via ``sim_user`` writers; return paths."""
    from swmdcvrptw.sim_user import (
        write_metric_client_served_to_file,
        write_metric_client_states_to_file,
        write_metric_drive_routes_to_file,
        write_metric_vehicle_states_to_file,
        write_metric_vehicle_unloads_to_file,
    )

    metric_dir = Path(metric_dir)
    metric_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "drive_routes": metric_dir / f"metric_drive_routes_{day}.csv",
        "vehicle_unloads": metric_dir / f"metric_vehicle_unloads_{day}.csv",
        "client_states": metric_dir / f"metric_client_states_{day}.csv",
        "vehicle_states": metric_dir / f"metric_vehicle_states_{day}.csv",
        "client_served": metric_dir / f"metric_client_served_{day}.csv",
    }
    write_metric_drive_routes_to_file(str(paths["drive_routes"]), list(bundle.get("drive_routes", [])))
    write_metric_vehicle_unloads_to_file(
        str(paths["vehicle_unloads"]), list(bundle.get("vehicle_unloads", []))
    )
    write_metric_client_states_to_file(
        str(paths["client_states"]), list(bundle.get("client_states", []))
    )
    write_metric_vehicle_states_to_file(
        str(paths["vehicle_states"]), list(bundle.get("vehicle_states", []))
    )
    write_metric_client_served_to_file(
        str(paths["client_served"]), list(bundle.get("client_served", []))
    )
    return paths


def stash_last_metric_flush(env: MutableMapping[str, Any], bundle: MetricBundle) -> None:
    env["last_metric_flush"] = {
        key: [dict(row) for row in bundle.get(key, [])] for key in METRIC_FAMILY_KEYS
    }
