"""Shared allowlists and CPN projection for teaching Streamlit subnet views."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from typing import Iterable, Mapping

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from cpnpy.cpn.colorsets import ColorSetParser
from cpnpy.cpn.cpn_imp import CPN, EvaluationContext, Marking, Place, Token

from swmdcvrptw.execute_dynamic_subnet import add_execute_dynamic_subnet
from swmdcvrptw.mtdvrptw import MTDVRPTW_CS_DEFINITIONS, NetConfig

# Pure white canvas for teaching Streamlit graphs (cpn_graph default is #fafafa).
EXAMPLE_GRAPH_BACKGROUND = "#ffffff"

# Combined-view hubs required before add_execute_dynamic_subnet (then projected away as needed).
_BOUNDARY_SPECS = (
    ("main.ClientRequest", "CLIENT_REQUEST"),
    ("main.PendingVehicleRoute", "VEHICLE_ROUTE"),
    ("main.Map", "ROUTES"),
    ("main.FreeVehicle", "VEHICLE_ID"),
)

_EXTRA_HUB_SPECS = (
    ("main.CurrentRoutes", "VEHICLE_ROUTES"),
    ("main.ClientStates", "CLIENT_STATES"),
    ("main.ClientStateUpdate", "CLIENT_STATE"),
    ("metrics.HandledDynamicRequests", "METRIC_CLIENT_REQUESTS"),
)

DYNAMIC_ALLOWLIST: frozenset[str] = frozenset(
    {
        "main.Map",
        "main.CurrentRoutes",
        "main.ClientRequest",
        "metrics.HandledDynamicRequests",
        "execute_route.CancelPendingClient",
        "execute_route.ServedClient",
        "dynamic_algorithm.InProgress",
        "dynamic_algorithm.IgnoredUnableToHandle",
        "dynamic_algorithm.IgnoredAttemptsExceeded",
        "dynamic_algorithm.ApplyRejects",
        "dynamic_algorithm.RouteUpdateGroup",
        "dynamic_algorithm.Accept",
        "dynamic_algorithm.DynamicRequestHandle",
        "dynamic_algorithm.Skip",
        "dynamic_algorithm.ApplyRouteUpdate",
    }
)

EXECUTE_ALLOWLIST: frozenset[str] = frozenset(
    {
        "main.Map",
        "main.CurrentRoutes",
        "main.FreeVehicle",
        "main.PendingVehicleRoute",
        "main.ClientStateUpdate",
        "main.ClientStates",
        "main.SetState",
        "execute_route.Driving",
        "execute_route.FinishedRoute",
        "execute_route.Waiting",
        "execute_route.Depot",
        "execute_route.Serving",
        "execute_route.Unloading",
        "execute_route.ServedClient",
        "execute_route.StartRoute",
        "execute_route.Drive",
        "execute_route.Park",
        "execute_route.Serve",
        "execute_route.Unload",
        "execute_route.WaitAtDepot",
        "execute_route.WaitAtClient",
        "execute_route.WaitAtUnload",
    }
)


def project_cpn(src: CPN, allow_names: Iterable[str]) -> CPN:
    """Return a new CPN containing only allowlisted places/transitions and internal arcs.

    CPN is add-only; place/transition objects are shared by reference with ``src``.
    """
    allow = frozenset(allow_names)
    dst = CPN()
    for place in src.places:
        if place.name in allow:
            dst.add_place(place)
    for transition in src.transitions:
        if transition.name in allow:
            dst.add_transition(transition)
    for arc in src.arcs:
        src_name = getattr(arc.source, "name", None)
        tgt_name = getattr(arc.target, "name", None)
        if src_name in allow and tgt_name in allow:
            dst.add_arc(arc)
    return dst


def apply_guard_overrides(
    cpn: CPN,
    overrides: Mapping[str, str | None],
) -> None:
    """Replace ``guard_expr`` on named transitions (examples / teaching views only).

    Keys are full transition names. Values are the new guard string, or ``None``
    to clear the guard. Unknown names raise ``KeyError``. Production nets must
    not call this — keep overrides in ``examples/*/build_view.py``.
    """
    if not overrides:
        return
    by_name = {t.name: t for t in cpn.transitions}
    missing = sorted(set(overrides) - set(by_name))
    if missing:
        raise KeyError(f"guard override: unknown transition(s): {missing}")
    for name, guard in overrides.items():
        by_name[name].guard_expr = guard


def arc_override_key(source_name: str, target_name: str) -> str:
    """Canonical key for arc inscription overrides: ``source->target``."""
    return f"{source_name}->{target_name}"


def apply_arc_inscription_overrides(
    cpn: CPN,
    overrides: Mapping[str, str],
) -> None:
    """Replace ``expression`` on arcs keyed ``source->target`` (examples only).

    Applies to every arc matching the directed pair. Unknown keys raise
    ``KeyError``. Production nets must not call this — keep overrides in
    ``examples/*/build_view.py``.
    """
    if not overrides:
        return
    by_key: dict[str, list] = {}
    for arc in cpn.arcs:
        src = getattr(arc.source, "name", None)
        tgt = getattr(arc.target, "name", None)
        if src is None or tgt is None:
            continue
        by_key.setdefault(arc_override_key(src, tgt), []).append(arc)
    missing = sorted(set(overrides) - set(by_key))
    if missing:
        raise KeyError(f"arc inscription override: unknown arc(s): {missing}")
    for key, expression in overrides.items():
        for arc in by_key[key]:
            arc.expression = expression


def build_combined_view_source(
    user_code=None,
    config: NetConfig | None = None,
):
    """Build the unseeded combined teaching source (Metric_SC / batch-join off)."""
    if user_code is None:
        user_code = importlib.import_module("swmdcvrptw.sim_user")
    if config is None:
        config = NetConfig.from_defaults(
            dynamic_enabled=True,
            horizon_seconds=120,
            dynamic_handle_delay=2,
        )

    colorsets = ColorSetParser().parse_definitions(MTDVRPTW_CS_DEFINITIONS)
    context = EvaluationContext(user_code=user_code)
    context.env["Token"] = Token
    config.bind_to_env(context.env)
    global_marking = context.install_global_marking()

    cpn = CPN()
    marking = Marking()
    place_objs: dict[str, Place] = {}
    trans_objs: dict = {}

    for name, cs_key in (*_BOUNDARY_SPECS, *_EXTRA_HUB_SPECS):
        place_objs[name] = Place(name, colorsets[cs_key])
        cpn.add_place(place_objs[name])

    add_execute_dynamic_subnet(
        cpn,
        place_objs,
        trans_objs,
        colorsets,
        config,
        global_marking=global_marking,
        include_metric_sc=False,
        include_batch_join=False,
    )
    return cpn, marking, context


def assert_allowlist_exact(cpn: CPN, allow_names: frozenset[str], *, label: str) -> None:
    """Raise if place/transition names are not exactly ``allow_names``."""
    names = {p.name for p in cpn.places} | {t.name for t in cpn.transitions}
    missing = allow_names - names
    extra = names - allow_names
    if missing or extra:
        raise AssertionError(
            f"{label} allowlist mismatch: missing={sorted(missing)} extra={sorted(extra)}"
        )
    for arc in cpn.arcs:
        for end in (arc.source, arc.target):
            n = getattr(end, "name", None)
            if n not in allow_names:
                raise AssertionError(f"{label}: arc end {n!r} outside allowlist")
