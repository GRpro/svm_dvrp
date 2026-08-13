"""Tests for metric export CLI and CSV-only analysis orchestrator."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from metric.ocel_project import FAMILY_CSV_FILES, write_family_csvs


def _write_minimal_family_csvs(metric_dir: Path) -> None:
    metric_dir.mkdir(parents=True, exist_ok=True)
    bundle = {
        "drive_routes": [
            {
                "v_id": "v1",
                "s_loc": "a",
                "e_loc": "b",
                "s_time": 0,
                "e_time": 1,
                "drive_time": 1,
                "drive_distance": 2,
            }
        ],
        "vehicle_unloads": [
            {"v_id": "v1", "dist_trvl": 10, "u_time": 5, "cap": 1},
        ],
        "client_states": [
            {"c_id": "c1", "s_time": 0, "cap": 0, "full": False, "overflow": False},
        ],
        "vehicle_states": [
            {"v_id": "v1", "loc": "b", "event": "serve", "e_time": 1},
        ],
        "client_served": [
            {
                "v_id": "v1",
                "c_id": "c1",
                "cap": 1,
                "overflow": False,
                "done": True,
                "s_time": 1,
            }
        ],
        "dynamic_requests": [],
    }
    write_family_csvs(bundle, metric_dir)


def test_write_family_csvs_headers(tmp_path):
    written = write_family_csvs(
        {
            "drive_routes": [
                {
                    "v_id": "v1",
                    "s_loc": "depot",
                    "e_loc": "c1",
                    "s_time": 0,
                    "e_time": 10,
                    "drive_time": 10,
                    "drive_distance": 100,
                }
            ],
            "vehicle_unloads": [],
            "client_states": [],
            "vehicle_states": [],
            "client_served": [],
            "dynamic_requests": [],
        },
        tmp_path,
    )
    assert set(written) == set(FAMILY_CSV_FILES)
    header = written["drive_routes"].read_text(encoding="utf-8").splitlines()[0]
    assert header == (
        "vehicle_id,start_loc,end_loc,start_time,end_time,drive_time,drive_distance"
    )


def test_ocel_project_main_writes_csvs(tmp_path, capsys):
    from metric import ocel_project as mod

    ocel = tmp_path / "metric" / "run.jsonocel"
    ocel.parent.mkdir(parents=True)
    ocel.write_text("{}", encoding="utf-8")

    fake = {
        "drive_routes": [],
        "vehicle_unloads": [],
        "client_states": [],
        "vehicle_states": [],
        "client_served": [],
        "dynamic_requests": [],
    }
    fake_cfg = MagicMock()
    fake_cfg.vehicle_cap_max = 20000
    fake_cfg.client_cap_full = 990
    fake_cfg.client_cap_overflow = 1100
    with (
        patch.object(mod.OcelIndex, "from_path", return_value=MagicMock()),
        patch.object(mod, "project_all_metrics", return_value=fake) as project,
        patch("swmdcvrptw.run_config.load_build_config", return_value=fake_cfg),
    ):
        code = mod.main(["--root", str(tmp_path)])
    project.assert_called_once()
    assert project.call_args.kwargs["client_cap_full"] == 990
    assert project.call_args.kwargs["client_cap_overflow"] == 1100
    assert project.call_args.kwargs["vehicle_cap_max"] == 20000

    assert code == 0
    for name in FAMILY_CSV_FILES.values():
        assert (tmp_path / "metric" / name).is_file()
    out = capsys.readouterr().out
    assert "drive_routes: 0 rows" in out


def test_ocel_project_missing_ocel(tmp_path, capsys):
    from metric import ocel_project as mod

    code = mod.main(["--root", str(tmp_path)])
    assert code == 1
    assert "OCEL not found" in capsys.readouterr().err


def test_metric_all_runs_analyzers_then_diagram(tmp_path, capsys):
    from metric import all as metric_all

    _write_minimal_family_csvs(tmp_path / "metric")
    expected = tmp_path / "model" / "metric_vehicle_states_expected.csv"
    expected.parent.mkdir(parents=True)
    expected.write_text("vehicle_id,location,event,time\nv1,b,started_drive,0\n", encoding="utf-8")

    with (
        patch("metric.vehicle.compute") as v,
        patch("metric.unload.compute") as u,
        patch("metric.client.compute") as c,
        patch("metric.client_service.compute") as cs,
        patch("metric.route.compute") as r,
        patch("metric.dynamic.compute") as d,
        patch("metric.route_diagram.compute") as diagram,
    ):
        code = metric_all.main(["--root", str(tmp_path)])

    assert code == 0
    assert v.called and u.called and c.called and cs.called and r.called and d.called
    diagram.assert_called_once()
    kwargs = diagram.call_args.kwargs
    assert Path(kwargs["actual_path"]).name == "metric_vehicle_states.csv"
    assert "ocel_path" not in kwargs or kwargs.get("ocel_path") is None


def test_metric_all_no_diagram(tmp_path):
    from metric import all as metric_all

    _write_minimal_family_csvs(tmp_path / "metric")
    expected = tmp_path / "model" / "metric_vehicle_states_expected.csv"
    expected.parent.mkdir(parents=True)
    expected.write_text("vehicle_id,location,event,time\n", encoding="utf-8")

    with (
        patch("metric.vehicle.compute"),
        patch("metric.unload.compute"),
        patch("metric.client.compute"),
        patch("metric.client_service.compute"),
        patch("metric.route.compute"),
        patch("metric.dynamic.compute"),
        patch("metric.route_diagram.compute") as diagram,
    ):
        code = metric_all.main(["--root", str(tmp_path), "--no-diagram"])

    assert code == 0
    diagram.assert_not_called()


def test_metric_all_fail_fast_missing_csv(tmp_path, capsys):
    from metric import all as metric_all

    with patch("metric.route_diagram.compute") as diagram:
        code = metric_all.main(["--root", str(tmp_path)])

    assert code == 1
    assert "CSV not found" in capsys.readouterr().err
    diagram.assert_not_called()


def test_metric_vehicle_cli_csv_arg(tmp_path, capsys):
    from metric import vehicle as vehicle_mod

    csv_path = tmp_path / "metric_drive_routes.csv"
    csv_path.write_text(
        "vehicle_id,start_loc,end_loc,start_time,end_time,drive_time,drive_distance\n"
        "v1,depot,c1,0,10,10,100\n",
        encoding="utf-8",
    )
    code = vehicle_mod.main(["--csv", str(csv_path)])
    assert code == 0
    assert "PER-VEHICLE" in capsys.readouterr().out


def test_metric_vehicle_cli_missing_csv(tmp_path, capsys):
    from metric import vehicle as vehicle_mod

    code = vehicle_mod.main(["--root", str(tmp_path)])
    assert code == 1
    assert "CSV not found" in capsys.readouterr().err
