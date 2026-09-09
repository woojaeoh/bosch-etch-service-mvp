from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

from components.history_charts import WAFER_RADIUS


def make_sensitivity_curve(
    sweep_df: pd.DataFrame,
    current_value: float,
    current_prediction: float,
    feature_name: str,
) -> go.Figure:
    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=sweep_df["feature_value"],
            y=sweep_df["predicted_si_etch"],
            mode="lines+markers",
            name="Predicted Si Etch",
            line=dict(color="#1f77b4"),
            marker=dict(size=6),
        )
    )

    fig.add_trace(
        go.Scatter(
            x=[current_value],
            y=[current_prediction],
            mode="markers",
            name="Current Value",
            marker=dict(size=16, color="#d62728", symbol="star"),
        )
    )

    fig.update_layout(
        title=f"Point Sensitivity Curve — {feature_name}",
        xaxis_title=feature_name,
        yaxis_title="Predicted Si Etch",
        height=420,
        template="plotly_white",
        margin=dict(l=20, r=20, t=50, b=20),
    )
    return fig


def _wafer_scatter_trace(df: pd.DataFrame, value_col: str, cmin: float, cmax: float, colorscale: str, colorbar_title: str):
    return go.Scatter(
        x=df["X"],
        y=df["Y"],
        mode="markers",
        marker=dict(
            size=15,
            color=df[value_col],
            colorscale=colorscale,
            cmin=cmin,
            cmax=cmax,
            showscale=True,
            colorbar=dict(title=colorbar_title),
        ),
        customdata=df[["point_id", value_col]],
        hovertemplate=(
            "%{customdata[0]}<br>X=%{x}<br>Y=%{y}<br>"
            + value_col
            + "=%{customdata[1]:.4f}<extra></extra>"
        ),
    )


def _base_wafer_figure(title: str) -> go.Figure:
    fig = go.Figure()
    fig.add_shape(
        type="circle",
        x0=-WAFER_RADIUS,
        y0=-WAFER_RADIUS,
        x1=WAFER_RADIUS,
        y1=WAFER_RADIUS,
        line=dict(color="#888", width=1.5),
        fillcolor="rgba(0,0,0,0.02)",
        layer="below",
    )
    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    fig.update_layout(
        title=title,
        xaxis_title="X",
        yaxis_title="Y",
        height=440,
        template="plotly_white",
        margin=dict(l=20, r=20, t=50, b=20),
    )
    return fig


def make_wafer_prediction_map(df: pd.DataFrame, value_col: str, title: str) -> go.Figure:
    cmin = float(df[value_col].min())
    cmax = float(df[value_col].max())
    fig = _base_wafer_figure(title)
    fig.add_trace(_wafer_scatter_trace(df, value_col, cmin, cmax, "Turbo", "Predicted\nSi Etch"))
    return fig


def make_wafer_difference_map(df: pd.DataFrame, title: str = "Difference Map (Simulated - Baseline)") -> go.Figure:
    limit = float(df["delta"].abs().max()) or 1.0
    fig = _base_wafer_figure(title)
    fig.add_trace(_wafer_scatter_trace(df, "delta", -limit, limit, "RdBu", "Δ Etch"))
    return fig
