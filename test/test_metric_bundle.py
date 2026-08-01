"""Tests for shared MetricBundle compute/write."""

from pathlib import Path


def test_bundle_from_collectors_copies_rows():
    from metric.bundle import bundle_from_collectors, normalize_metric_bundle

    drive = [{"v_id": "v1", "s_loc": "a", "e_loc": "b", "s_time": 1, "e_time": 2, "drive_time": 1, "drive_distance": 10}]
    bundle = bundle_from_collectors(m_drive=drive, m_served=[])
    assert bundle["drive_routes"][0]["drive_distance"] == 10
    drive[0]["drive_distance"] = 99
    assert bundle["drive_routes"][0]["drive_distance"] == 10
    norm = normalize_metric_bundle(bundle)
    assert norm["drive_routes"][0]["v_id"] == "v1"


def test_write_metric_bundle_empty_writes_headers(tmp_path):
    from metric.bundle import empty_metric_bundle, write_metric_bundle

    paths = write_metric_bundle(empty_metric_bundle(), tmp_path, day=1)
    text = Path(paths["drive_routes"]).read_text(encoding="utf-8")
    assert "vehicle_id" in text
    assert text.strip().count("\n") == 0 or text.splitlines()[0].startswith("vehicle_id")


def test_write_projected_metrics_delegates(tmp_path):
    from metric.ocel_project import write_projected_metrics

    metrics = {
        "drive_routes": [],
        "vehicle_unloads": [],
        "client_states": [],
        "vehicle_states": [],
        "client_served": [
            {"v_id": "v1", "c_id": "c1", "cap": 1, "overflow": False, "done": True, "s_time": 10}
        ],
    }
    paths = write_projected_metrics(metrics, tmp_path, period=1)
    served = Path(paths["client_served"]).read_text(encoding="utf-8")
    assert "c1" in served
