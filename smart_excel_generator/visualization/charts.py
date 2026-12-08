"""Interactive Plotly charts for sensor time series, bounds, step changes, and correlations."""
"""Plotly.js-compatible chart figure builders (lightweight, zero Python plotly dependency)."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Sequence
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import plotly.graph_objects as go

from config.settings import SensorConfig


class ChartFigure:
    """Lightweight container matching `.to_plotly_json()` for Plotly.js frontend rendering."""

    def __init__(self, data: List[Dict[str, Any]], layout: Dict[str, Any]) -> None:
        self.data = data
        self.layout = layout

    def to_plotly_json(self) -> Dict[str, Any]:
        return {"data": self.data, "layout": self.layout}


def _iso_x(values: Sequence[Any]) -> List[Any]:
    return [v.isoformat() if isinstance(v, datetime) else v for v in values]


def _hline_shape(y_val: float, color: str, dash: str, label: str, pos: str) -> tuple[Dict[str, Any], Dict[str, Any]]:
    shape = {
        "type": "line",
        "xref": "paper",
        "x0": 0,
        "x1": 1,
        "yref": "y",
        "y0": y_val,
        "y1": y_val,
        "line": {"color": color, "width": 1.5, "dash": dash},
    }
    x_anchor = "right" if "right" in pos else "left"
    x_pos = 1.0 if "right" in pos else 0.0
    y_anchor = "bottom" if "top" in pos else "top"
    annotation = {
        "xref": "paper",
        "x": x_pos,
        "yref": "y",
        "y": y_val,
        "text": label,
        "showarrow": False,
        "xanchor": x_anchor,
        "yanchor": y_anchor,
        "font": {"size": 11, "color": color},
    }
    return shape, annotation


def build_sensor_timeseries_chart(
    config: SensorConfig,
    values: Sequence[float],
    timestamps: Optional[Sequence[Optional[datetime]]] = None,
    effective_targets: Optional[Sequence[float]] = None,
) -> go.Figure:
) -> ChartFigure:
    """Plot a sensor's generated readings with strict min/max limits and target line."""
    x_axis = (
    x_raw = (
        [ts if ts is not None else i + 1 for i, ts in enumerate(timestamps)]
        if timestamps is not None and len(timestamps) == len(values)
        else list(range(1, len(values) + 1))
    )
    x_axis = _iso_x(x_raw)

    unit = "°C" if config.sensor_type == "temperature" else "%"
    line_color = "#E11D48" if config.sensor_type == "temperature" else "#0284C7"
    line_color = "#DC2626" if config.sensor_type == "temperature" else "#0284C7"

    fig = go.Figure()

    # Strict upper and lower boundary lines
    fig.add_hline(
        y=config.upper_bound,
        line_dash="dash",
        line_color="#d9534f",
        annotation_text=f"Max {config.upper_bound}{unit}",
        annotation_position="top right",
    )
    fig.add_hline(
        y=config.lower_bound,
        line_dash="dash",
        line_color="#d9534f",
        annotation_text=f"Min {config.lower_bound}{unit}",
        annotation_position="bottom right",
    )
    fig.add_hline(
        y=config.target,
        line_dash="dot",
        line_color="#6c757d",
        annotation_text=f"Target {config.target}{unit}",
        annotation_position="top left",
    )

    traces: List[Dict[str, Any]] = []
    if effective_targets is not None and len(effective_targets) == len(values):
        fig.add_trace(
            go.Scatter(
                x=x_axis,
                y=list(effective_targets),
                mode="lines",
                name="Effective Target",
                line=dict(color="#adb5bd", width=1.5, dash="dot"),
            )
        traces.append(
            {
                "type": "scatter",
                "x": x_axis,
                "y": list(effective_targets),
                "mode": "lines",
                "name": "Effective Target",
                "line": {"color": "#94A3B8", "width": 1.5, "dash": "dot"},
            }
        )

    fig.add_trace(
        go.Scatter(
            x=x_axis,
            y=list(values),
            mode="lines+markers",
            marker=dict(size=4),
            line=dict(color=line_color, width=2),
            name=f"{config.column_name} (Synthetic)",
        )
    traces.append(
        {
            "type": "scatter",
            "x": x_axis,
            "y": list(values),
            "mode": "lines+markers",
            "marker": {"size": 4},
            "line": {"color": line_color, "width": 2},
            "name": f"{config.column_name} (Synthetic)",
        }
    )

    shapes: List[Dict[str, Any]] = []
    annotations: List[Dict[str, Any]] = []
    for y_val, color, dash, label, pos in [
        (config.upper_bound, "#DC2626", "dash", f"Max {config.upper_bound}{unit}", "top right"),
        (config.lower_bound, "#DC2626", "dash", f"Min {config.lower_bound}{unit}", "bottom right"),
        (config.target, "#64748B", "dot", f"Target {config.target}{unit}", "top left"),
    ]:
        s, a = _hline_shape(y_val, color, dash, label, pos)
        shapes.append(s)
        annotations.append(a)

    pad = config.variation * 0.15
    fig.update_layout(
        title=f"{config.column_name} ({config.sensor_type.title()}) — Strict Range [{config.lower_bound}, {config.upper_bound}]",
        xaxis_title="Timestamp" if timestamps is not None else "Row Index",
        yaxis_title=f"Reading ({unit})",
        yaxis=dict(range=[config.lower_bound - pad, config.upper_bound + pad], gridcolor="#E2E8F0"),
        xaxis=dict(gridcolor="#E2E8F0"),
        template="plotly_white",
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#F8FAFC",
        font=dict(color="#0F172A"),
        height=360,
        margin=dict(l=40, r=20, t=50, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig
    layout = {
        "title": f"{config.column_name} ({config.sensor_type.title()}) — Strict Range [{config.lower_bound}, {config.upper_bound}]",
        "xaxis": {"title": "Timestamp" if timestamps is not None else "Row Index", "gridcolor": "#E2E8F0"},
        "yaxis": {
            "title": f"Reading ({unit})",
            "range": [config.lower_bound - pad, config.upper_bound + pad],
            "gridcolor": "#E2E8F0",
        },
        "shapes": shapes,
        "annotations": annotations,
        "paper_bgcolor": "#FFFFFF",
        "plot_bgcolor": "#F8FAFC",
        "font": {"color": "#0F172A"},
        "height": 360,
        "margin": {"l": 45, "r": 20, "t": 50, "b": 40},
        "legend": {"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
    }
    return ChartFigure(data=traces, layout=layout)


def build_step_change_histogram(
    values: Sequence[float],
    column_name: str,
    max_change: Optional[float] = None,
) -> go.Figure:
) -> ChartFigure:
    """Plot distribution of reading-to-reading changes to verify smooth transitions."""
    diffs = np.diff(np.asarray(values, dtype=float)) if len(values) > 1 else np.array([])
    fig = go.Figure()
    fig.add_trace(
        go.Histogram(
            x=diffs,
            nbinsx=30,
            marker_color="#4F46E5",
            name="Step Δ",
        )
    )
    diffs = np.diff(np.asarray(values, dtype=float)).tolist() if len(values) > 1 else []
    traces = [
        {
            "type": "histogram",
            "x": diffs,
            "nbinsx": 30,
            "marker": {"color": "#0F766E"},
            "name": "Step Δ",
        }
    ]
    shapes: List[Dict[str, Any]] = []
    if max_change is not None:
        fig.add_vline(x=max_change, line_dash="dash", line_color="#d9534f", annotation_text=f"+{max_change}")
        fig.add_vline(x=-max_change, line_dash="dash", line_color="#d9534f", annotation_text=f"-{max_change}")
        for x_val in (max_change, -max_change):
            shapes.append(
                {
                    "type": "line",
                    "x0": x_val,
                    "x1": x_val,
                    "yref": "paper",
                    "y0": 0,
                    "y1": 1,
                    "line": {"color": "#DC2626", "width": 1.5, "dash": "dash"},
                }
            )

    fig.update_layout(
        title=f"{column_name} — Step-to-Step Change Distribution",
        xaxis_title="Δ Between Consecutive Readings",
        yaxis_title="Frequency",
        xaxis=dict(gridcolor="#E2E8F0"),
        yaxis=dict(gridcolor="#E2E8F0"),
        template="plotly_white",
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#F8FAFC",
        font=dict(color="#0F172A"),
        height=300,
        margin=dict(l=40, r=20, t=50, b=40),
    )
    return fig
    layout = {
        "title": f"{column_name} — Step-to-Step Change Distribution",
        "xaxis": {"title": "Δ Between Consecutive Readings", "gridcolor": "#E2E8F0"},
        "yaxis": {"title": "Frequency", "gridcolor": "#E2E8F0"},
        "shapes": shapes,
        "paper_bgcolor": "#FFFFFF",
        "plot_bgcolor": "#F8FAFC",
        "font": {"color": "#0F172A"},
        "height": 300,
        "margin": {"l": 45, "r": 20, "t": 50, "b": 40},
    }
    return ChartFigure(data=traces, layout=layout)


def build_correlation_scatter(
    temp_name: str,
    temp_values: Sequence[float],
    hum_name: str,
    hum_values: Sequence[float],
) -> go.Figure:
) -> ChartFigure:
    """Scatter plot illustrating temperature vs. humidity relationship."""
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=list(temp_values),
            y=list(hum_values),
            mode="markers",
            marker=dict(size=6, opacity=0.65, color="#0284C7"),
            name="Readings",
        )
    )
    corr = float(np.corrcoef(temp_values, hum_values)[0, 1]) if len(temp_values) > 1 else 0.0
    fig.update_layout(
        title=f"{temp_name} vs. {hum_name} (Pearson r = {corr:.3f})",
        xaxis_title=f"{temp_name} (°C)",
        yaxis_title=f"{hum_name} (%)",
        xaxis=dict(gridcolor="#E2E8F0"),
        yaxis=dict(gridcolor="#E2E8F0"),
        template="plotly_white",
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#F8FAFC",
        font=dict(color="#0F172A"),
        height=320,
        margin=dict(l=40, r=20, t=50, b=40),
    )
    return fig
    traces = [
        {
            "type": "scatter",
            "x": list(temp_values),
            "y": list(hum_values),
            "mode": "markers",
            "marker": {"size": 6, "opacity": 0.65, "color": "#0284C7"},
            "name": "Readings",
        }
    ]
    layout = {
        "title": f"{temp_name} vs. {hum_name} (Pearson r = {corr:.3f})",
        "xaxis": {"title": f"{temp_name} (°C)", "gridcolor": "#E2E8F0"},
        "yaxis": {"title": f"{hum_name} (%)", "gridcolor": "#E2E8F0"},
        "paper_bgcolor": "#FFFFFF",
        "plot_bgcolor": "#F8FAFC",
        "font": {"color": "#0F172A"},
        "height": 320,
        "margin": {"l": 45, "r": 20, "t": 50, "b": 40},
    }
    return ChartFigure(data=traces, layout=layout)


def build_door_study_chart(
    timestamps: Sequence[datetime],
    series_dict: Dict[str, List[float]],
    title: str,
    y_title: str,
    set_value: float,
    room_value: Optional[float],
    events: Sequence[object],
    is_temperature: bool = True,
) -> go.Figure:
) -> ChartFigure:
    """Plot Door Open/Close Study time series with shaded door-open intervals."""
    palette = (
        ["#E11D48", "#F97316", "#BE123C", "#EA580C"]
        ["#DC2626", "#EA580C", "#BE123C", "#F97316"]
        if is_temperature
        else ["#0284C7", "#4F46E5", "#0EA5E9", "#6366F1"]
        else ["#0284C7", "#0F766E", "#0EA5E9", "#0369A1"]
    )
    x_axis = _iso_x(timestamps)

    fig = go.Figure()
    traces: List[Dict[str, Any]] = []
    for idx, (name, vals) in enumerate(series_dict.items()):
        fig.add_trace(
            go.Scatter(
                x=list(timestamps),
                y=vals,
                mode="lines+markers",
                marker=dict(size=4),
                line=dict(color=palette[idx % len(palette)], width=2.2),
                name=name,
            )
        traces.append(
            {
                "type": "scatter",
                "x": x_axis,
                "y": vals,
                "mode": "lines+markers",
                "marker": {"size": 4},
                "line": {"color": palette[idx % len(palette)], "width": 2.2},
                "name": name,
            }
        )

    fig.add_hline(
        y=set_value,
        line_dash="dot",
        line_color="#0F766E",
        annotation_text=f"SV ({set_value})",
        annotation_position="top left",
    )
    shapes: List[Dict[str, Any]] = []
    annotations: List[Dict[str, Any]] = []

    s_sv, a_sv = _hline_shape(set_value, "#0F766E", "dot", f"SV ({set_value})", "top left")
    shapes.append(s_sv)
    annotations.append(a_sv)

    if room_value is not None:
        fig.add_hline(
            y=room_value,
            line_dash="dash",
            line_color="#94A3B8",
            annotation_text=f"Room ({room_value})",
            annotation_position="bottom right",
        )
        s_rm, a_rm = _hline_shape(room_value, "#94A3B8", "dash", f"Room ({room_value})", "bottom right")
        shapes.append(s_rm)
        annotations.append(a_rm)

    for ev in events:
        fig.add_vrect(
            x0=ev.open_dt,
            x1=ev.close_dt,
            fillcolor="rgba(239, 68, 68, 0.14)",
            line_width=1,
            line_color="rgba(239, 68, 68, 0.45)",
            annotation_text="Door Open",
            annotation_position="top left",
        shapes.append(
            {
                "type": "rect",
                "xref": "x",
                "x0": ev.open_dt.isoformat(),
                "x1": ev.close_dt.isoformat(),
                "yref": "paper",
                "y0": 0,
                "y1": 1,
                "fillcolor": "rgba(239, 68, 68, 0.14)",
                "line": {"width": 1, "color": "rgba(239, 68, 68, 0.45)"},
            }
        )

    fig.update_layout(
        title=title,
        xaxis_title="Time",
        yaxis_title=y_title,
        xaxis=dict(gridcolor="#E2E8F0"),
        yaxis=dict(gridcolor="#E2E8F0"),
        template="plotly_white",
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#F8FAFC",
        font=dict(color="#0F172A"),
        height=380,
        margin=dict(l=40, r=20, t=55, b=40),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
    )
    return fig
    layout = {
        "title": title,
        "xaxis": {"title": "Time", "gridcolor": "#E2E8F0"},
        "yaxis": {"title": y_title, "gridcolor": "#E2E8F0"},
        "shapes": shapes,
        "annotations": annotations,
        "paper_bgcolor": "#FFFFFF",
        "plot_bgcolor": "#F8FAFC",
        "font": {"color": "#0F172A"},
        "height": 380,
        "margin": {"l": 45, "r": 20, "t": 55, "b": 40},
        "legend": {"orientation": "h", "yanchor": "bottom", "y": 1.02, "xanchor": "right", "x": 1},
    }
    return ChartFigure(data=traces, layout=layout)
