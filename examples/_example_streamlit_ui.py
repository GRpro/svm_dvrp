"""Streamlit visualizer helpers for teaching examples (import only under Streamlit)."""

from __future__ import annotations

from cpnpy.visualization.streamlit import CPNStreamlitVisualizer

from examples._visual_subnet_common import EXAMPLE_GRAPH_BACKGROUND


class WhiteBackgroundVisualizer(CPNStreamlitVisualizer):
    """Teaching Streamlit visualizer with a pure white ``cpn_graph`` canvas."""

    graph_background: str = EXAMPLE_GRAPH_BACKGROUND

    def _prepare_data(self, *args, **kwargs):
        payload = super()._prepare_data(*args, **kwargs)
        payload["background"] = self.graph_background
        return payload
