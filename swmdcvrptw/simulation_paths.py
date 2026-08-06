"""Configurable simulation I/O roots (fixture or production ``simulate/``)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any


def parse_cli_root(value: str) -> Path | None:
    """Argparse type for ``--root``: blank / whitespace → omitted (default simulate/)."""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    return Path(stripped)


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

    @classmethod
    def from_cli_root(
        cls,
        root: Path | str | None,
        project_root: Path | str | None = None,
    ) -> "SimulationPaths":
        """Resolve ``--root`` (None / blank → default repo ``simulate/``)."""
        if root is None:
            return cls.default_repo_simulate(project_root)
        if isinstance(root, str) and not root.strip():
            return cls.default_repo_simulate(project_root)
        return cls.from_root(root)

    def require_core_inputs(self) -> None:
        """Fail fast when the run root is missing the files needed to build the net."""
        required = (
            self.clients,
            self.vehicles,
            self.map_partitions,
            self.client_state_partitions,
        )
        missing = [p for p in required if not p.is_file()]
        if not missing:
            return
        names = ", ".join(p.name for p in missing)
        raise FileNotFoundError(
            f"Run root {self.root} is missing required input(s): {names}. "
            "Pass a valid folder with --root, or export SIMULATION_ROOT to a "
            "populated run directory (e.g. simulate_mini) and use "
            '--root "$SIMULATION_ROOT".'
        )

    @property
    def model_dir(self) -> Path:
        return self.root / "model"

    @property
    def metric_dir(self) -> Path:
        return self.root / "metric"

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

    def batch_routes(self) -> Path:
        return self.model_dir / "result_batch_routes.txt"

    def metric_vehicle_states_expected(self) -> Path:
        return self.model_dir / "metric_vehicle_states_expected.csv"

    def metric_drive_routes(self) -> Path:
        return self.metric_dir / "metric_drive_routes.csv"

    def ocel_path(self) -> Path:
        return self.metric_dir / "run.jsonocel"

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
