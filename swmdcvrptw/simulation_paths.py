"""Configurable simulation I/O roots (fixture or production ``simulate/``)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SimulationPaths:
    """Fixed relative layout under a single fixture/production root."""

    root: Path

    @classmethod
    def from_root(cls, root: Path | str) -> "SimulationPaths":
        return cls(root=Path(root).resolve())

    @classmethod
    def default_repo_simulate(cls, project_root: Path | str | None = None) -> "SimulationPaths":
        if project_root is None:
            project_root = Path(__file__).resolve().parents[1]
        return cls.from_root(Path(project_root) / "simulate")

    @property
    def model_dir(self) -> Path:
        return self.root / "model"

    @property
    def metric_dir(self) -> Path:
        return self.root / "metric"

    @property
    def ocel_dir(self) -> Path:
        return self.root / "ocel"

    @property
    def clients(self) -> Path:
        return self.root / "clients.txt"

    @property
    def vehicles(self) -> Path:
        return self.root / "vehicles.txt"

    @property
    def map_partitions(self) -> Path:
        return self.root / "route_states_partitions.txt"

    @property
    def client_state_partitions(self) -> Path:
        return self.root / "client_states_partitions.txt"

    def route_states(self, partition: int) -> Path:
        return self.root / f"route_states_{partition}.txt"

    def client_states(self, partition: int) -> Path:
        return self.root / f"client_states_{partition}.txt"

    def batch_routes(self, day: int = 1) -> Path:
        return self.model_dir / f"result_batch_routes_{day}.txt"

    def metric_vehicle_states_expected(self, day: int = 1) -> Path:
        return self.metric_dir / f"metric_vehicle_states_expected_{day}.csv"

    def metric_drive_routes(self, day: int = 1) -> Path:
        return self.metric_dir / f"metric_drive_routes_{day}.csv"

    def apply_to_user_module(self, mod: Any) -> None:
        """Rebind path attributes on ``sim_user`` (or compatible module) before ``build_net``."""
        root = str(self.root)
        if not root.endswith(("/", "\\")):
            root = root + "/"
        model = str(self.model_dir) + "/"
        metric = str(self.metric_dir) + "/"

        mod.base_path = root
        mod.base_model_path = model
        mod.base_metric_path = metric
        mod.input_path_clients = str(self.clients)
        mod.input_path_vehicles = str(self.vehicles)
        mod.input_path_map_partitions = str(self.map_partitions)
        mod.input_path_client_state_partitions = str(self.client_state_partitions)
