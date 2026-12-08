"""Tests for in-memory MetricBundle helpers."""


def test_empty_and_normalize_metric_bundle():
    from test.metric_bundle_helpers import empty_metric_bundle, normalize_metric_bundle

    empty = empty_metric_bundle()
    assert set(empty) == {
        "drive_routes",
        "vehicle_unloads",
        "client_states",
        "vehicle_states",
        "client_served",
    }
    assert all(v == [] for v in empty.values())

    bundle = {
        "drive_routes": [{"v_id": "v2"}, {"v_id": "v1"}],
        "client_served": [],
    }
    norm = normalize_metric_bundle(bundle)
    assert [r["v_id"] for r in norm["drive_routes"]] == ["v1", "v2"]
    assert norm["vehicle_unloads"] == []
