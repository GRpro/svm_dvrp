"""Streamlit CPN visualizer with concise, style-driven labels (same cpn_graph UI)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import streamlit as st
from cpnpy.visualization.streamlit.helpers import (
    DEFAULT_LAYOUT_STRATEGY,
    MAX_SPACING_PCT,
    MIN_SPACING_PCT,
    arc_edge_id,
    estimate_place_ellipse_size,
)
from cpnpy.visualization.streamlit.ui import CPNStreamlitVisualizer

from examples._visual_subnet_common import EXAMPLE_GRAPH_BACKGROUND

_TIMED_RE = re.compile(r"@\+(?:\s*[^\s\]]+)?")
_DEFAULT_STYLE_PATH = Path(__file__).resolve().parent / "diagram_style.json"

_BW_NODE = {
    "background": "#ffffff",
    "border": "#000000",
    "highlight": {"background": "#ffffff", "border": "#000000"},
}
_BW_EDGE = {"color": "#000000", "inherit": False}

_LAYOUT_STRATEGY_LABELS = ("Force", "Flow LR", "Cluster", "Layered LR")
_LAYOUT_STRATEGY_BY_LABEL = {
    "Force": "force",
    "Flow LR": "flow_lr",
    "Cluster": "cluster",
    "Layered LR": "layered_lr",
}
_LAYOUT_LABEL_BY_STRATEGY = {v: k for k, v in _LAYOUT_STRATEGY_BY_LABEL.items()}


def load_diagram_style(path: Path | None = None) -> dict[str, Any]:
    style_path = path or _DEFAULT_STYLE_PATH
    if not style_path.is_file():
        return {}
    with style_path.open(encoding="utf-8") as fh:
        return json.load(fh)


def _short_fallback(name: str) -> str:
    for prefix in ("dynamic_algorithm.", "execute_route.", "metrics.", "main."):
        if name.startswith(prefix):
            return name[len(prefix) :]
    if "." in name:
        return name.rsplit(".", 1)[-1]
    return name


def _timed_fragment(expr: str | None) -> str:
    """Teaching label for timed arcs: show ``@+`` (drop the delay variable/value)."""
    if not expr:
        return ""
    if "@+" in str(expr):
        return "@+"
    return ""


def _pair_key(a: str, b: str) -> frozenset[str]:
    return frozenset((a, b))


def _unwrap_list_expr(expr: str) -> str:
    """Strip a single outer ``[…]`` wrap so ``vrs`` and ``[vrs]`` compare equal."""
    text = (expr or "").strip()
    if text.startswith("[") and text.endswith("]"):
        return text[1:-1].strip()
    return text


def _identity_restore_pairs(cpn) -> set[frozenset[str]]:
    """Place↔transition pairs where the out-arc restores the same token as the in-arc.

    Matches ``x`` / ``[x]`` / ``x`` (read-modify-write of an unchanged binding),
    but not ``vrs`` / ``[vrs1]`` (updated routes).
    """
    place_names = {p.name for p in cpn.places}
    inbound: dict[tuple[str, str], list[str]] = {}
    outbound: dict[tuple[str, str], list[str]] = {}
    for arc in cpn.arcs:
        src = getattr(arc.source, "name", None)
        tgt = getattr(arc.target, "name", None)
        if not src or not tgt:
            continue
        expr = str(getattr(arc, "expression", "") or "")
        if src in place_names and tgt not in place_names:
            inbound.setdefault((src, tgt), []).append(expr)
        elif src not in place_names and tgt in place_names:
            outbound.setdefault((tgt, src), []).append(expr)

    pairs: set[frozenset[str]] = set()
    for key, in_exprs in inbound.items():
        out_exprs = outbound.get(key) or []
        in_bases = {_unwrap_list_expr(e) for e in in_exprs}
        out_bases = {_unwrap_list_expr(e) for e in out_exprs}
        if in_bases & out_bases:
            place, trans = key
            pairs.add(_pair_key(place, trans))
    return pairs


def _display_inscription(label: str) -> str:
    """Collapse timed delay markers to ``@+``; leave other teaching labels as-is."""
    if "@+" in (label or ""):
        return "@+"
    return label or ""


class ConciseTeachingVisualizer(CPNStreamlitVisualizer):
    """Diagram-oriented Streamlit ``cpn_graph``: concise labels, optional B&W, no sim UI."""

    def __init__(
        self,
        *args,
        diagram_style: dict[str, Any] | None = None,
        arc_inscription_overrides: dict[str, str] | None = None,
        **kwargs,
    ):
        super().__init__(*args, **kwargs)
        self._diagram_style = diagram_style or load_diagram_style()
        self._node_labels: dict[str, str] = dict(
            self._diagram_style.get("node_labels") or {}
        )
        # Net-level ARC_INSCRIPTION_OVERRIDES first; diagram_style may refine.
        # Must be in ``_arc_overrides`` so ``inscription_mode: timed`` does not
        # drop non-``@+`` teaching labels (e.g. ``"?"``).
        self._arc_overrides: dict[str, str] = {}
        if arc_inscription_overrides:
            self._arc_overrides.update(arc_inscription_overrides)
        self._arc_overrides.update(
            dict(self._diagram_style.get("arc_inscriptions") or {})
        )
        explicit_bi = {
            _pair_key(a, b)
            for pair in (self._diagram_style.get("bidirectional_pairs") or [])
            if len(pair) == 2
            for a, b in (pair,)
        }
        # Always merge identity restore arcs (x / [x]); style list can add more.
        self._bi_pairs = explicit_bi | _identity_restore_pairs(self.cpn)
        self._inscription_mode = (
            self._diagram_style.get("inscription_mode") or "timed"
        )
        self._hide_colorsets = bool(self._diagram_style.get("hide_colorsets", True))
        self._hide_action_suffix = bool(
            self._diagram_style.get("hide_action_suffix", True)
        )
        self._hide_guards = bool(self._diagram_style.get("hide_guards", True))
        self._hide_tokens = bool(self._diagram_style.get("hide_tokens", True))
        self._hide_priority = bool(self._diagram_style.get("hide_priority", True))
        self._black_and_white = bool(
            self._diagram_style.get("black_and_white", True)
        )
        self._diagram_only = bool(self._diagram_style.get("diagram_only", True))
        self._graph_background = str(
            self._diagram_style.get("graph_background") or EXAMPLE_GRAPH_BACKGROUND
        )

    def _display_name(self, node_id: str) -> str:
        return self._node_labels.get(node_id) or _short_fallback(node_id)

    def _resolve_inscription(self, src: str, tgt: str, expression: str) -> str:
        key = f"{src}->{tgt}"
        if key in self._arc_overrides:
            return _display_inscription(self._arc_overrides[key])
        rev = f"{tgt}->{src}"
        if rev in self._arc_overrides:
            return _display_inscription(self._arc_overrides[rev])
        mode = self._inscription_mode
        if mode == "override_only" or mode == "none":
            return ""
        if mode == "all":
            return expression or ""
        # timed: hide ordinary variable inscriptions; show ``@+`` for delays.
        # Non-timed teaching labels must be listed in arc_inscription_overrides.
        return _timed_fragment(expression)

    def _place_node(self, place, now: int) -> dict:
        node = super()._place_node(place, now)
        display = self._display_name(place.name)
        node["label"] = f"<b>{display}</b>"
        width, height = estimate_place_ellipse_size(display)
        node["width"] = width
        node["height"] = height
        node["place_half_w"] = width // 2
        node["place_half_h"] = height // 2
        # Teaching diagrams: timed places show ``@`` instead of the colorset name.
        if getattr(place.colorset, "timed", False) or node.get("is_timed"):
            node["corner_tr"] = "@"
        elif self._hide_colorsets:
            node["corner_tr"] = ""
        if self._hide_colorsets:
            node["colorset_name"] = ""
        if self._hide_tokens:
            node["token_avail"] = 0
            node["token_future"] = 0
            node["full_tokens"] = []
        if self._black_and_white:
            node["color"] = dict(_BW_NODE)
        return node

    def _transition_node(
        self,
        trans,
        enabled_names: list[str],
        animating_transition: str | None,
        guard_error_names: set[str] | list[str] | None = None,
    ) -> dict:
        node = super()._transition_node(
            trans, enabled_names, animating_transition, guard_error_names,
        )
        display = self._display_name(trans.name)
        if self._hide_action_suffix:
            node["label"] = f"<b>{display}</b>"
        else:
            has_action = "\n<code>action</code>" in (node.get("label") or "")
            suffix = "\n<code>action</code>" if has_action else "\n "
            node["label"] = f"<b>{display}</b>{suffix}"
        if self._hide_guards:
            node["external_top"] = ""
        if self._hide_priority:
            node["external_bl"] = ""
            node["external_bottom"] = ""
        if self._black_and_white:
            node["color"] = dict(_BW_NODE)
        return node

    def _prepare_data(
        self,
        enabled_names: list[str],
        animate_in: list[dict] | None = None,
        animate_out: list[dict] | None = None,
        animation_timings: dict[str, int] | None = None,
        animating_transition: str | None = None,
        guard_error_names: set[str] | list[str] | None = None,
    ):
        # Diagram mode: never animate firings or highlight enabled transitions.
        if self._diagram_only:
            enabled_names = []
            animate_in = []
            animate_out = []
            animating_transition = None
            guard_error_names = set()
        payload = super()._prepare_data(
            enabled_names,
            animate_in,
            animate_out,
            animation_timings,
            animating_transition,
            guard_error_names,
        )
        payload["edges"] = self._rewrite_edges(payload.get("edges") or [])
        payload["background"] = self._graph_background
        if self._diagram_only:
            payload["sync_graph_select"] = False
            payload["enabled_names"] = []
            payload["animate_in"] = []
            payload["animate_out"] = []
            payload["animating_transition"] = None
            payload["notifications"] = []
        return payload

    def _rewrite_edges(self, edges: list[dict]) -> list[dict]:
        place_ids = {p.name for p in self.cpn.places}
        rewritten: list[dict] = []
        drawn_bi: set[frozenset[str]] = set()

        by_pair: dict[frozenset[str], list[dict]] = {}
        for edge in edges:
            pk = _pair_key(edge["from"], edge["to"])
            by_pair.setdefault(pk, []).append(edge)

        for edge in edges:
            src, tgt = edge["from"], edge["to"]
            pk = _pair_key(src, tgt)
            if pk in self._bi_pairs:
                if pk in drawn_bi:
                    continue
                drawn_bi.add(pk)
                if src in place_ids:
                    a, b = src, tgt
                elif tgt in place_ids:
                    a, b = tgt, src
                else:
                    a, b = sorted((src, tgt))
                label = ""
                title_parts = []
                for e in by_pair.get(pk, []):
                    title_parts.append(
                        f"{e['from']} → {e['to']}: {e.get('label') or ''}"
                    )
                    cand = self._resolve_inscription(
                        e["from"], e["to"], str(e.get("label") or ""),
                    )
                    if cand:
                        label = cand
                edge_color = dict(_BW_EDGE) if self._black_and_white else {
                    "color": "#999999", "inherit": False,
                }
                merged = {
                    "id": arc_edge_id(a, b, 0),
                    "from": a,
                    "to": b,
                    "label": label,
                    "arrows": {"to": {"enabled": True}, "from": {"enabled": True}},
                    "font": {"size": 12, "align": "top", "color": "#000000"},
                    "color": edge_color,
                    "smooth": False,
                    "is_curved": False,
                    "arc_key": f"{a}|{b}",
                    "title": " ↔ ".join(sorted(pk))
                    if not title_parts
                    else "\n".join(title_parts),
                }
                rewritten.append(merged)
                continue

            new_edge = dict(edge)
            new_edge["label"] = self._resolve_inscription(
                src, tgt, str(edge.get("label") or ""),
            )
            if self._black_and_white:
                new_edge["color"] = dict(_BW_EDGE)
                font = dict(new_edge.get("font") or {})
                font["color"] = "#000000"
                new_edge["font"] = font
            rewritten.append(new_edge)

        return rewritten

    def _render_diagram_layout_sidebar(self) -> None:
        """Layout-only controls (no stepping / batch / metrics)."""
        strategy_key = self._k("graph_layout_strategy")
        current_strategy = st.session_state.get(
            strategy_key, DEFAULT_LAYOUT_STRATEGY,
        )
        if current_strategy in ("auto", "grid"):
            current_strategy = "force" if current_strategy == "auto" else "cluster"
        strategy_index = (
            _LAYOUT_STRATEGY_LABELS.index(_LAYOUT_LABEL_BY_STRATEGY[current_strategy])
            if current_strategy in _LAYOUT_LABEL_BY_STRATEGY
            else 0
        )
        strategy_label = st.selectbox(
            "Layout strategy",
            _LAYOUT_STRATEGY_LABELS,
            index=strategy_index,
        )
        st.session_state[strategy_key] = _LAYOUT_STRATEGY_BY_LABEL[strategy_label]
        st.slider(
            "Spacing %",
            min_value=MIN_SPACING_PCT,
            max_value=MAX_SPACING_PCT,
            step=5,
            key=self._k("graph_layout_spacing_pct"),
        )
        st.button(
            "Fit graph in view",
            key=self._k("fit_graph_in_view_btn"),
            on_click=self._request_fit_graph_in_view,
            use_container_width=True,
        )
        st.button(
            "Reset graph layout",
            key=self._k("reset_graph_layout"),
            on_click=self._request_clear_graph_layout,
            use_container_width=True,
        )
        self._render_layout_export_controls(batch_running=False)
        uploaded_layout = st.file_uploader(
            "Import graph layout",
            type=["json"],
            accept_multiple_files=False,
            key=self._k("import_graph_layout"),
        )
        self._try_import_layout_file(uploaded_layout)

    def render(self, height: int = 800):
        if not self._diagram_only:
            return super().render(height=height)

        self._inject_sidebar_compact_css()
        self._flush_rerun()

        with st.sidebar:
            st.caption("Diagram only — no simulation.")
            self._render_diagram_layout_sidebar()

        # Graph only; layout tools live in the sidebar.
        self._render_graph_panel(
            height,
            enabled_names=[],
            last_fired={},
            guard_error_names=set(),
        )
        self._flush_rerun()
