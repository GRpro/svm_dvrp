"""Tests for SimulationPaths fixture-root binding."""

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_from_root_layout(tmp_path):
    from swmdcvrptw.simulation_paths import SimulationPaths

    paths = SimulationPaths.from_root(tmp_path)
    assert paths.clients == tmp_path.resolve() / "clients.txt"
    assert paths.batch_routes() == tmp_path.resolve() / "model" / "result_batch_routes_1.txt"
    assert paths.metric_vehicle_states_expected() == (
        tmp_path.resolve() / "metric" / "metric_vehicle_states_expected_1.csv"
    )
    assert paths.metric_drive_routes() == tmp_path.resolve() / "metric" / "metric_drive_routes_1.csv"
    assert paths.ocel_dir == tmp_path.resolve() / "ocel"


def test_apply_to_user_module_rebinding(tmp_path):
    import importlib

    from swmdcvrptw.simulation_paths import SimulationPaths

    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    saved = (
        sim_user.base_path,
        sim_user.base_model_path,
        sim_user.input_path_clients,
        sim_user.input_path_batch_routes,
    )
    try:
        (tmp_path / "model").mkdir()
        routes = tmp_path / "model" / "result_batch_routes_1.txt"
        routes.write_text("", encoding="utf-8")
        SimulationPaths.from_root(tmp_path).apply_to_user_module(sim_user)
        assert sim_user.input_path_clients == str(tmp_path.resolve() / "clients.txt")
        assert Path(sim_user.input_path_batch_routes()).resolve() == routes.resolve()
    finally:
        sim_user.base_path, sim_user.base_model_path, sim_user.input_path_clients, _ = (
            saved[0],
            saved[1],
            saved[2],
            None,
        )
        # Restore path callables' bases by re-applying default.
        from swmdcvrptw.simulation_paths import SimulationPaths as SP

        SP.default_repo_simulate(PROJECT_ROOT).apply_to_user_module(sim_user)


def test_write_input_reads_fixture_batch_routes(tmp_path):
    import importlib

    from common.datatype import Location, VehicleRoute
    from swmdcvrptw.simulation_paths import SimulationPaths
    from swmdcvrptw.mtdvrptw import build_net

    sim_user = importlib.import_module("swmdcvrptw.sim_user")
    SP = SimulationPaths.default_repo_simulate(PROJECT_ROOT)
    try:
        (tmp_path / "model").mkdir(parents=True)
        (tmp_path / "metric").mkdir(parents=True)
        vr = VehicleRoute.new("v1", Location("depot", 0), [Location("c1", 10)])
        routes_path = tmp_path / "model" / "result_batch_routes_1.txt"
        routes_path.write_text(vr.as_cpn_ms() + "\n", encoding="utf-8")
        # Minimal init inputs so build_net succeeds; WriteInput only needs Available* tokens.
        (tmp_path / "clients.txt").write_text('1`"c1"@0\n', encoding="utf-8")
        (tmp_path / "vehicles.txt").write_text('1`"v1"@0\n', encoding="utf-8")
        (tmp_path / "route_states_partitions.txt").write_text("1`0@0\n", encoding="utf-8")
        (tmp_path / "client_states_partitions.txt").write_text("1`0@0\n", encoding="utf-8")
        (tmp_path / "route_states_0.txt").write_text("", encoding="utf-8")
        (tmp_path / "client_states_0.txt").write_text("", encoding="utf-8")

        SimulationPaths.from_root(tmp_path).apply_to_user_module(sim_user)
        from swmdcvrptw.mtdvrptw import NetConfig

        cpn, marking, context = build_net(
            sim_user, NetConfig.from_defaults(batch_routes_path=routes_path)
        )
        transition = cpn.get_transition_by_name("batch_algorithm.WriteInput")
        marking.set_tokens("main.AvailableClients", [["c1"]])
        marking.set_tokens("main.AvailableVehicles", [["v1"]])
        marking.set_tokens("main.BatchTrainEnabled", [1])
        cpn.fire_transition(transition, marking, context)
        pending = marking.get_multiset("main.PendingVehicleRoute").tokens
        assert len(pending) == 1
        assert pending[0].value["_$1"]["id"] == "v1"
    finally:
        SP.apply_to_user_module(sim_user)
