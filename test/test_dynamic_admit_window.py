"""Dynamic admit window: enable_at / disable_at vs Accept and Measure."""

from __future__ import annotations

from cpnpy.simulation.simu import get_enabled_transitions

from test.ssa.harness import build, mini_config, pairwise_map_edges, tokens
from test.ssa.worlds import seed_post_init


def _fire_named(cpn, marking, context, name: str) -> None:
    enabled = get_enabled_transitions(cpn, marking, context)
    matches = [t for t in enabled if t.name == name]
    assert matches, f"{name} not enabled among {[t.name for t in enabled]}"
    cpn.fire_transition(matches[0], marking, context)


def _advance_to(cpn, marking, context, target_time: int, max_steps: int = 50_000) -> None:
    steps = 0
    while steps < max_steps:
        enabled = get_enabled_transitions(cpn, marking, context)
        disable = [t for t in enabled if t.name == "scheduler.Disable"]
        if disable and marking.global_clock >= target_time:
            cpn.fire_transition(disable[0], marking, context)
            return
        if marking.global_clock >= target_time and not disable:
            return
        if enabled:
            pick = disable[0] if disable else enabled[0]
            cpn.fire_transition(pick, marking, context)
        else:
            before = marking.global_clock
            cpn.advance_global_clock(marking)
            if marking.global_clock == before:
                break
        steps += 1


def _window_world(*, enable_at: int, disable_at: int, horizon: int = 100):
    clients = ("c1",)
    vehicles = ("v1",)
    edges = pairwise_map_edges(["depot", "unload", "c1"])
    cfg = mini_config(
        clients=clients,
        vehicles=vehicles,
        edges=edges,
        client_caps=(0,),
        dynamic_enabled=True,
        horizon_seconds=horizon,
        dynamic_enable_at=enable_at,
        dynamic_disable_at=disable_at,
    )
    cpn, marking, context = build(cfg)
    seed_post_init(
        marking,
        clients=clients,
        vehicles=vehicles,
        edges=edges,
        client_caps=(0,),
    )
    return cpn, marking, context


def test_enable_token_stamped_at_enable_at():
    cpn, marking, context = _window_world(enable_at=20, disable_at=80, horizon=100)
    _fire_named(cpn, marking, context, "scheduler.StartRun")
    _fire_named(cpn, marking, context, "scheduler.DynamicPeriod")
    enable_toks = marking.get_multiset("main.DynamicRequestEnabled").tokens
    assert len(enable_toks) == 1
    assert enable_toks[0].timestamp == 20
    disable_toks = marking.get_multiset("scheduler.DisableToken").tokens
    assert len(disable_toks) == 1
    assert disable_toks[0].timestamp == 80
    horizon_toks = marking.get_multiset("scheduler.HorizonEndToken").tokens
    assert horizon_toks[0].timestamp == 100


def test_disable_clears_enable_before_horizon():
    cpn, marking, context = _window_world(enable_at=0, disable_at=40, horizon=100)
    _fire_named(cpn, marking, context, "scheduler.StartRun")
    _fire_named(cpn, marking, context, "scheduler.DynamicPeriod")
    assert tokens(marking, "main.DynamicRequestEnabled")
    _advance_to(cpn, marking, context, 40)
    assert not tokens(marking, "main.DynamicRequestEnabled")
    assert marking.global_clock >= 40


def test_disable_beats_accept_at_boundary_priority():
    """scheduler.Disable priority must be strictly better than Accept/Measure."""
    cfg = mini_config(
        dynamic_enabled=True,
        horizon_seconds=50,
        dynamic_enable_at=0,
        dynamic_disable_at=50,
    )
    cpn, marking, context = build(cfg)
    disable = next(t for t in cpn.transitions if t.name == "scheduler.Disable")
    accept = next(t for t in cpn.transitions if t.name == "dynamic_algorithm.Accept")
    measure = next(t for t in cpn.transitions if t.name == "main.Measure")
    assert disable.priority < accept.priority
    assert disable.priority < measure.priority
