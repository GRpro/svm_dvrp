"""Tests for batch scheduling input loading and filtering."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_load_batch_scheduling_inputs_reads_repo_csvs():
    from batch.batch_scheduling import load_batch_scheduling_inputs

    refs = load_batch_scheduling_inputs(PROJECT_ROOT)
    assert refs.client_contracts
    assert refs.vehicle_contracts
    assert refs.collection_windows
    assert refs.route_states
    assert (PROJECT_ROOT / "routes_config" / "client_contracts.csv").is_file()


def test_train_and_write_batch_model_writes_under_simulate_root(tmp_path):
    from batch.batch_scheduling import train_and_write_batch_model
    from swmdcvrptw.simulation_paths import SimulationPaths

    import shutil
    from unittest.mock import patch

    from common.datatype import Location
    from batch.routes_batch import ScheduledRoute

    (tmp_path / "routes_config").mkdir()
    for name in ("client_contracts.csv", "vehicle_contracts.csv", "collection_windows.csv"):
        shutil.copy(PROJECT_ROOT / "routes_config" / name, tmp_path / "routes_config" / name)
    shutil.copy(PROJECT_ROOT / "locations.csv", tmp_path / "locations.csv")
    shutil.copy(PROJECT_ROOT / "route_states.csv", tmp_path / "route_states.csv")

    run_root = tmp_path / "my_run"
    scheduled = [
        ScheduledRoute("v1", [Location("depot", 0), Location("c1", 10), Location("depot", 20)])
    ]
    paths = SimulationPaths.from_root(run_root)

    with (
        patch(
            "batch.batch_scheduling.schedule_batch_vehicle_routes",
            return_value=scheduled,
        ),
        patch("batch.batch_scheduling.write_pretrained_batch_routes") as write_fn,
    ):
        write_fn.return_value = (paths.batch_routes(), paths.metric_vehicle_states_expected())
        out = train_and_write_batch_model(project_root=tmp_path, simulate_root=run_root)

    assert out is scheduled
    write_fn.assert_called_once()
    kwargs = write_fn.call_args.kwargs
    assert Path(kwargs["routes_path"]) == paths.batch_routes()
    assert Path(kwargs["expected_states_csv_path"]) == paths.metric_vehicle_states_expected()

def test_schedule_batch_vehicle_routes_filters_and_calls_solver():
    from common.datatype import (
        ClientContract,
        ClientContractWindow,
        CollectionWindow,
        VehicleContract,
    )
    from batch.batch_scheduling import (
        BatchSchedulingInputs,
        schedule_batch_vehicle_routes,
    )

    refs = BatchSchedulingInputs(
        client_contracts=[
            ClientContract("c1", [ClientContractWindow(0, 100, 1)], 10),
            ClientContract("c2", [ClientContractWindow(0, 100, 1)], 10),
        ],
        vehicle_contracts=[
            VehicleContract("v1", 100, 1000, 0, 5),
            VehicleContract("v2", 100, 1000, 0, 5),
        ],
        collection_windows=[CollectionWindow(0, 100)],
        route_states={},
    )

    calls = []

    class _SR:
        pass

    def fake_create(**kwargs):
        calls.append(kwargs)
        return [_SR()]

    out = schedule_batch_vehicle_routes(
        ["c1"],
        ["v1"],
        refs,
        create_routes=fake_create,
    )
    assert len(out) == 1
    assert isinstance(out[0], _SR)
    assert len(calls) == 1
    assert [c.client_id for c in calls[0]["client_contracts"]] == ["c1"]
    assert [v.vehicle_id for v in calls[0]["vehicle_contracts"]] == ["v1"]
    assert calls[0]["scheduling_windows"] == [(0, 100)]


def test_write_pretrained_batch_routes_writes_ms_and_expected_csv(tmp_path):
    from batch.batch_scheduling import write_pretrained_batch_routes
    from common.datatype import Location
    from batch.routes_batch import ScheduledRoute

    scheduled = [
        ScheduledRoute("v1", [Location("depot", 0), Location("c1", 10), Location("depot", 20)])
    ]
    routes_out = tmp_path / "model" / "result_batch_routes.txt"
    expected_out = tmp_path / "model" / "metric_vehicle_states_expected.csv"
    written_routes, written_expected = write_pretrained_batch_routes(
        scheduled,
        routes_path=routes_out,
        expected_states_csv_path=expected_out,
    )
    assert written_routes == routes_out
    assert written_expected == expected_out
    text = routes_out.read_text(encoding="utf-8")
    assert "v1" in text
    expected_text = expected_out.read_text(encoding="utf-8")
    assert "vehicle_id,location,event,time" in expected_text
    assert "started_drive" in expected_text
    assert "c1" in expected_text


def test_write_batch_route_artifacts_keeps_routes_and_expected_in_sync(tmp_path):
    from batch.batch_scheduling import write_batch_route_artifacts
    from common.datatype import Location, Locations, VehicleRoute, VehicleRoutes, VehicleState

    vr = VehicleRoute(
        state=VehicleState("v1", 20000, 0, Location("depot", 0)),
        locations=Locations(
            locations=[
                Location("c1", 100),
                Location("unload", 940),
                Location("depot", 1400),
            ]
        ),
    )
    routes_out = tmp_path / "result_batch_routes.txt"
    expected_out = tmp_path / "metric_vehicle_states_expected.csv"
    write_batch_route_artifacts(
        VehicleRoutes([vr]),
        routes_path=routes_out,
        expected_states_csv_path=expected_out,
    )
    assert "leave_at=100" in routes_out.read_text(encoding="utf-8")
    lines = expected_out.read_text(encoding="utf-8").strip().splitlines()
    assert lines[0] == "vehicle_id,location,event,time"
    assert "v1,c1,started_drive,100" in lines
    assert "v1,unload,started_drive,940" in lines


def test_init_collection_windows_returns_windows(tmp_path):
    from common.datatype import init_collection_windows

    out = tmp_path / "windows.csv"
    windows = init_collection_windows(str(out))
    assert len(windows) == 7
    assert windows[0].start_time == 0
    assert out.is_file()
