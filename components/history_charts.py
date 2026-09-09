from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go

WAFER_RADIUS = 95000  # data 좌표 단위 (Si_Oxide_etch_89_points.csv의 X/Y 기준 최대 반경)


def make_actual_wafer_map(
    df: pd.DataFrame,
    color_range: tuple[float, float],
    title: str,
    value_col: str = "si_etch",
    highlight_point_id: str | None = None,
) -> go.Figure:
    """실측 si_etch 기준 wafer map. color_range는 여러 Lot 비교 시 동일하게 고정한다."""
    required = {"X", "Y", value_col, "point_id"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Wafer Map 컬럼 누락: {sorted(missing)}")

    plot_df = df.dropna(subset=["X", "Y", value_col]).copy()
    cmin, cmax = color_range

    sizes = [24 if pid == highlight_point_id else 15 for pid in plot_df["point_id"]]
    line_widths = [3 if pid == highlight_point_id else 0 for pid in plot_df["point_id"]]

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

    fig.add_trace(
        go.Scatter(
            x=plot_df["X"],
            y=plot_df["Y"],
            mode="markers",
            marker=dict(
                size=sizes,
                color=plot_df[value_col],
                colorscale="Turbo",
                cmin=cmin,
                cmax=cmax,
                showscale=True,
                colorbar=dict(title="Actual\nSi Etch"),
                line=dict(color="black", width=line_widths),
            ),
            customdata=plot_df[["point_id", value_col]],
            hovertemplate=(
                "%{customdata[0]}<br>X=%{x}<br>Y=%{y}<br>"
                "Actual Etch=%{customdata[1]:.4f}<extra></extra>"
            ),
        )
    )

    fig.update_yaxes(scaleanchor="x", scaleratio=1)
    fig.update_layout(
        title=title,
        xaxis_title="X",
        yaxis_title="Y",
        height=480,
        template="plotly_white",
        margin=dict(l=20, r=20, t=50, b=20),
    )
    return fig


def make_point_trend_chart(
    trend_df: pd.DataFrame,
    point_id: str,
    mode_label: str,
) -> go.Figure:
    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=trend_df["date"],
            y=trend_df["value"],
            mode="lines+markers",
            name="Actual Si Etch",
            line=dict(color="#1f77b4"),
            marker=dict(size=9),
        )
    )

    if (trend_df["std"] > 0).any():
        fig.add_trace(
            go.Scatter(
                x=pd.concat([trend_df["date"], trend_df["date"][::-1]]),
                y=pd.concat(
                    [trend_df["value"] + trend_df["std"], (trend_df["value"] - trend_df["std"])[::-1]]
                ),
                fill="toself",
                fillcolor="rgba(31,119,180,0.15)",
                line=dict(color="rgba(0,0,0,0)"),
                hoverinfo="skip",
                showlegend=False,
                name="+-1 std",
            )
        )

    fig.update_layout(
        title=f"{point_id} · Actual Si Etch Trend ({mode_label})",
        xaxis_title="Date",
        yaxis_title="Si Etch",
        height=380,
        template="plotly_white",
        margin=dict(l=20, r=20, t=50, b=20),
    )
    return fig
