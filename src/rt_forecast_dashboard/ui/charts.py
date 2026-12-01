from __future__ import annotations

import pandas as pd
import numpy as np
import plotly.express as px
import plotly.graph_objects as go

from rt_forecast_dashboard.ui.analytics import MODEL_FAMILY_ORDER


def _add_brussels_delivery_time(frame: pd.DataFrame) -> pd.DataFrame:
    plot = frame.copy()
    plot['timestamp'] = pd.to_datetime(plot['timestamp'], utc=True)
    # Plot against distinct UTC instants; apply explicit Brussels labels below.
    # Naive local times collapse the two 02:00 hours when clocks go back.
    plot["delivery_time_brussels"] = plot.timestamp
    identity = [col for col in ('zone','target') if col in plot]
    identity += ['model' if 'model' in plot else 'model_label'] if 'model' in plot or 'model_label' in plot else []
    order = [col for col in ('run_date','run_at') if col in plot]
    if order:
        plot = plot.sort_values(order)
    plot = plot.drop_duplicates(identity+['timestamp'], keep='last')
    return plot


def _brussels_axis(fig):
    """A continuous UTC date axis with unambiguous local ticks and hover text."""
    all_times = []
    for trace in fig.data:
        if trace.x is None or not len(trace.x):
            continue
        times = pd.DatetimeIndex(pd.to_datetime(trace.x, utc=True))
        all_times.extend(times)
        labels = times.tz_convert('Europe/Brussels').strftime('%Y-%m-%d %H:%M %Z (UTC%z)')
        existing = np.asarray(trace.customdata, dtype=object) if trace.customdata is not None else np.empty((len(times),0),dtype=object)
        if existing.ndim == 1:
            existing = existing[:,None]
        slot = existing.shape[1]
        trace.customdata = np.column_stack([existing,labels])
        if trace.hoverinfo != 'skip':
            local_time = '%{customdata['+str(slot)+']}'
            template = trace.hovertemplate or '%{y:,.1f} MW<extra>%{fullData.name}</extra>'
            trace.hovertemplate = template.replace('%{x}',local_time) if '%{x}' in template else local_time+'<br>'+template
    if all_times:
        times = pd.DatetimeIndex(all_times).unique().sort_values()
        # Adjacent transition ticks are only an hour apart and collide on a
        # multi-day chart. Reserve one compact label for the transition, then
        # admit ordinary ticks only where there is enough horizontal space.
        transition_labels = {}
        local = times.tz_convert('Europe/Brussels')
        for index in range(1,len(times)):
            if local[index].utcoffset() != local[index-1].utcoffset():
                before, after = local[index-1], local[index]
                if before.strftime('%Y-%m-%d %H:%M') == after.strftime('%Y-%m-%d %H:%M'):
                    label = after.strftime('%b %d')+'<br>'+before.strftime('%H:%M %Z')+'<br>→ '+after.strftime('%H:%M %Z')
                else:
                    label = after.strftime('%b %d<br>%H:%M %Z')
                transition_labels[times[index]] = label
        spacing = (times[-1]-times[0])/3
        ticks = []
        candidates = list(transition_labels)+list(times[np.linspace(0,len(times)-1,min(4,len(times)),dtype=int)])
        for candidate in candidates:
            if candidate not in ticks and all(abs(candidate-existing)>=spacing for existing in ticks):
                ticks.append(candidate)
        ticks = pd.DatetimeIndex(sorted(ticks))
        labels = [transition_labels.get(t,t.tz_convert('Europe/Brussels').strftime('%b %d<br>%H:%M %Z')) for t in ticks]
        fig.update_xaxes(type='date', hoverformat='%Y-%m-%d %H:%M UTC', tickmode='array',tickvals=ticks,
                         ticktext=labels, tickangle=0, tickfont=dict(size=11), automargin=True,
                         title='Delivery time (CET/CEST)')
    return fig


def _add_line_segments(frame: pd.DataFrame, group_cols: list[str]) -> pd.DataFrame:
    plot = frame.sort_values([*group_cols, "delivery_time_brussels"]).copy()
    gap = plot.groupby(group_cols, dropna=False)["delivery_time_brussels"].diff().gt(pd.Timedelta(hours=1.5))
    plot["_segment"] = gap.fillna(False).groupby([plot[col] for col in group_cols], dropna=False).cumsum().astype(int)
    plot["line_id"] = (
        plot[group_cols].astype(str).agg("|".join, axis=1)
        + "|segment="
        + plot["_segment"].astype(str)
    )
    return plot.drop(columns="_segment")


def forecast_line_chart(frame: pd.DataFrame) -> go.Figure:
    plot = _add_brussels_delivery_time(frame).sort_values(["target", "zone", "model_label", "run_date", "timestamp"])
    plot = _add_line_segments(plot, ["zone", "target", "model_label"])
    fig = px.line(
        plot,
        x="delivery_time_brussels",
        y="forecast_mw",
        color="model_label",
        line_dash="target",
        line_group="line_id",
        facet_row="target",
        render_mode="svg",
        labels={"forecast_mw": "Forecast (MW)", "delivery_time_brussels": "Delivery time (CET/CEST)", "model_label": "Model"},
        height=680,
    )
    fig.update_layout(
        margin=dict(l=20, r=20, t=40, b=155),
        legend=dict(orientation="h", yanchor="top", y=-0.20, xanchor="center", x=0.5),
        hovermode="x unified",
    )
    fig.update_yaxes(matches=None)
    fig.update_xaxes(
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikedash="dash",
        spikecolor="#111827",
        spikethickness=1,
        automargin=True,
        title_standoff=18,
    )
    fig.update_traces(connectgaps=False)
    return _brussels_axis(fig)


def zone_summary(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame()
    return (
        frame.groupby(["zone", "target", "model_label"], as_index=False)
        .agg(avg_forecast_mw=("forecast_mw", "mean"), peak_forecast_mw=("forecast_mw", "max"), first_delivery=("timestamp", "min"))
        .sort_values(["zone", "target", "model_label"])
    )


def deterministic_forecast_chart(frame: pd.DataFrame, title: str) -> go.Figure:
    plot = _add_brussels_delivery_time(frame).sort_values(["zone", "model_label", "run_date", "timestamp"])
    if "actual_mw" in plot.columns and plot["actual_mw"].notna().any():
        forecast = plot[["zone", "run_date", "timestamp", "delivery_time_brussels", "model_label", "forecast_mw"]].rename(columns={"forecast_mw": "value"})
        forecast["series"] = forecast["model_label"]
        actual = (
            plot[["zone", "timestamp", "delivery_time_brussels", "actual_mw"]]
            .dropna()
            .drop_duplicates(["zone", "timestamp"])
            .rename(columns={"actual_mw": "value"})
        )
        actual["run_date"] = "actual"
        actual["series"] = "Actual"
        plot_long = pd.concat(
            [
                forecast[["zone", "run_date", "timestamp", "delivery_time_brussels", "series", "value"]],
                actual[["zone", "run_date", "timestamp", "delivery_time_brussels", "series", "value"]],
            ],
            ignore_index=True,
        )
    else:
        plot_long = plot.rename(columns={"forecast_mw": "value"}).copy()
        plot_long["series"] = plot_long["model_label"]
    plot_long = _add_line_segments(plot_long, ["zone", "series"])
    fig = px.line(
        plot_long,
        x="delivery_time_brussels",
        y="value",
        color="series",
        line_group="line_id",
        facet_row="zone",
        render_mode="svg",
        labels={"value": "MW", "delivery_time_brussels": "Delivery time (CET/CEST)", "series": "Model"},
        title=title,
        height=max(500, 280 * max(1, plot_long["zone"].nunique())),
    )
    fig.update_yaxes(matches=None)
    fig.update_layout(
        margin=dict(l=20, r=20, t=60, b=165),
        legend=dict(orientation="h", yanchor="top", y=-0.20, xanchor="center", x=0.5),
        hovermode="x unified",
    )
    fig.update_xaxes(
        showspikes=True,
        spikemode="across",
        spikesnap="cursor",
        spikedash="dash",
        spikecolor="#111827",
        spikethickness=1,
        automargin=True,
        title_standoff=18,
    )
    fig.update_traces(connectgaps=False)
    return _brussels_axis(fig)


def accuracy_summary_chart(frame: pd.DataFrame, metric: str = "RMSE", title: str | None = None, show_legend: bool = True) -> go.Figure:
    plot = frame.dropna(subset=[metric]).copy()
    x_col = "display_family" if "display_family" in plot.columns else "display_model"
    color_col = "display_family" if "display_family" in plot.columns else "base_model"
    present_order = [family for family in MODEL_FAMILY_ORDER if family in set(plot[x_col].dropna())]
    present_color_order = [family for family in MODEL_FAMILY_ORDER if family in set(plot[color_col].dropna())]
    fig = px.bar(
        plot,
        x=x_col,
        y=metric,
        color=color_col,
        facet_col="country",
        category_orders={x_col: present_order, color_col: present_color_order},
        labels={x_col: "Model Family", metric: metric, color_col: "Model Family"},
        title=title or metric,
        height=420,
    )
    fig.update_xaxes(tickangle=35)
    fig.update_layout(
        margin=dict(l=20, r=20, t=60, b=120),
        showlegend=show_legend,
        legend=dict(orientation="h", y=1.05, x=1, xanchor="right"),
    )
    return fig


def rmae_leaderboard_chart(summary: pd.DataFrame) -> go.Figure:
    plot = summary.sort_values("mean_rMAE", ascending=True).copy()
    fig = px.bar(
        plot,
        x="mean_rMAE",
        y="display_family",
        color="mean_rMAE",
        orientation="h",
        text=plot["mean_rMAE"].map(lambda value: f"{value:.2f}"),
        color_continuous_scale=[(0.0, "#166534"), (0.5, "#86efac"), (1.0, "#dc2626")],
        range_color=[max(0.0, float(plot["mean_rMAE"].min()) - 0.05), max(1.05, float(plot["mean_rMAE"].max()))],
        labels={"mean_rMAE": "Mean rMAE vs TSO", "display_family": "Model Family"},
        height=max(340, 48 * len(plot) + 110),
    )
    fig.add_vline(x=1.0, line_dash="dash", line_color="#475569", annotation_text="TSO baseline")
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_layout(
        coloraxis_showscale=False,
        margin=dict(l=20, r=70, t=35, b=60),
        yaxis={"categoryorder": "array", "categoryarray": plot["display_family"].tolist()[::-1]},
    )
    return fig


def rmae_heatmap_chart(detail: pd.DataFrame) -> go.Figure:
    family_order = [family for family in MODEL_FAMILY_ORDER if family in set(detail["display_family"])]
    series_order = list(dict.fromkeys(detail.sort_values(["target", "zone"])["series"].tolist()))
    matrix = detail.pivot(index="display_family", columns="series", values="rMAE").reindex(
        index=family_order, columns=series_order
    )
    text = matrix.map(lambda value: "" if pd.isna(value) else f"{value:.2f}")
    fig = go.Figure(
        data=go.Heatmap(
            z=matrix.to_numpy(dtype=float),
            x=matrix.columns.tolist(),
            y=matrix.index.tolist(),
            text=text.to_numpy(),
            texttemplate="%{text}",
            colorscale=[
                [0.0, "#166534"],
                [0.45, "#86efac"],
                [0.5, "#f8fafc"],
                [0.75, "#fca5a5"],
                [1.0, "#991b1b"],
            ],
            zmid=1.0,
            colorbar=dict(title="rMAE"),
            hovertemplate="Model Family=%{y}<br>Series=%{x}<br>rMAE=%{z:.3f}<extra></extra>",
        )
    )
    fig.update_layout(
        xaxis_title="Forecast Series",
        yaxis_title="Model Family",
        xaxis=dict(tickangle=40, side="top"),
        height=max(430, 58 * len(matrix.index) + 150),
        margin=dict(l=110, r=30, t=150, b=30),
    )
    return fig


def scatter_diagnostics_chart(frame: pd.DataFrame, title: str) -> go.Figure:
    plot = frame.dropna(subset=["actual_mw", "forecast_mw"]).copy()
    fig = px.scatter(
        plot,
        x="actual_mw",
        y="forecast_mw",
        color="model_label",
        facet_col="zone",
        opacity=0.62,
        labels={"actual_mw": "Actual (MW)", "forecast_mw": "Forecast (MW)", "model_label": "Model"},
        title=title,
        height=460,
    )
    if not plot.empty:
        lo = float(min(plot["actual_mw"].min(), plot["forecast_mw"].min()))
        hi = float(max(plot["actual_mw"].max(), plot["forecast_mw"].max()))
        for idx in range(plot["zone"].nunique()):
            axis_suffix = "" if idx == 0 else str(idx + 1)
            fig.add_shape(
                type="line",
                x0=lo,
                y0=lo,
                x1=hi,
                y1=hi,
                xref=f"x{axis_suffix}",
                yref=f"y{axis_suffix}",
                line=dict(color="#1f2937", dash="dash", width=1),
            )
        fig.update_xaxes(range=[lo, hi])
        fig.update_yaxes(range=[lo, hi], scaleanchor=None)
    fig.update_layout(
        margin=dict(l=20, r=20, t=60, b=105),
        legend=dict(orientation="h", yanchor="top", y=-0.16, xanchor="center", x=0.5),
        hovermode="closest",
    )
    return fig


def conformal_forecast_chart(frame: pd.DataFrame, levels=(80, 95), title='Conformal prediction') -> go.Figure:
    """One model per figure, with nested bands and no bridging missing days."""
    plot = _add_brussels_delivery_time(frame).sort_values('timestamp').reset_index(drop=True)
    fig = go.Figure()
    styles = {80: 'rgba(37,99,235,0.24)', 90: 'rgba(37,99,235,0.16)', 95: 'rgba(37,99,235,0.10)'}
    for level in sorted(levels, reverse=True):
        valid = plot.dropna(subset=[f'lower_{level}', f'upper_{level}']).copy()
        if valid.empty:
            continue
        # Segment separately per band so polygons cannot cross absent intervals.
        split = valid.timestamp.diff().gt(pd.Timedelta(hours=1.5)).cumsum()
        for index, (_, part) in enumerate(valid.groupby(split, sort=False)):
            x = part.delivery_time_brussels
            fig.add_trace(go.Scatter(x=x, y=part[f'upper_{level}'], mode='lines',
                                    line=dict(width=0), hoverinfo='skip', showlegend=False,
                                    legendgroup=f'band{level}', connectgaps=False))
            fig.add_trace(go.Scatter(x=x, y=part[f'lower_{level}'], mode='lines', fill='tonexty',
                                    fillcolor=styles.get(level, 'rgba(37,99,235,0.16)'),
                                    line=dict(width=0), name=f'{level}% interval', legendgroup=f'band{level}',
                                    showlegend=index == 0, customdata=part[[f'lower_{level}', f'upper_{level}']],
                                    hovertemplate=f'{level}% interval: '+ '%{customdata[0]:,.1f}–%{customdata[1]:,.1f} MW<extra></extra>',
                                    connectgaps=False))
    reconstructed = plot.get('source', pd.Series('', index=plot.index)).eq('retrospective_weather_reconstruction')
    segments = (plot.timestamp.diff().gt(pd.Timedelta(hours=1.5)) | reconstructed.ne(reconstructed.shift())).cumsum()
    legends = set()
    for index, (_, part) in enumerate(plot.groupby(segments, sort=False)):
        is_reconstruction = bool(reconstructed.loc[part.index].iloc[0])
        label = 'Forecast (retrospective)' if is_reconstruction else 'Forecast'
        show = label not in legends
        legends.add(label)
        fig.add_trace(go.Scatter(x=part.delivery_time_brussels, y=part.forecast_mw, mode='lines',
                                name=label, legendgroup=label, showlegend=show,
                                line=dict(color='#d97706' if is_reconstruction else '#2563eb', width=2,
                                          dash='dash' if is_reconstruction else 'solid'), connectgaps=False,
                                hovertemplate='%{y:,.1f} MW<extra>'+label+'</extra>'))
    # Actual measurements stay continuous when only forecast provenance changes.
    actual_segments = plot.timestamp.diff().gt(pd.Timedelta(hours=1.5)).cumsum()
    for index, (_, part) in enumerate(plot.groupby(actual_segments, sort=False)):
        fig.add_trace(go.Scatter(x=part.delivery_time_brussels, y=part.actual_mw, mode='lines',
                                name='Actual', legendgroup='actual', showlegend=index == 0,
                                line=dict(color='#111827', width=1.7), connectgaps=False,
                                hovertemplate='%{y:,.1f} MW<extra>Actual</extra>'))
    # Reserve a header row for the legend instead of competing with the local
    # time ticks and axis title in the footer (especially in narrow panels).
    fig.update_layout(title=dict(text=title, x=0, y=0.98, yanchor='top'),
                      height=440, template='plotly_white', hovermode='x unified',
                      margin=dict(l=25, r=15, t=110, b=100),
                      legend=dict(orientation='h', yanchor='bottom', y=1.04, x=0, xanchor='left'))
    fig.update_xaxes(title='Delivery time (CET/CEST)', title_standoff=20)
    fig.update_yaxes(title='MW', rangemode='tozero')
    return _brussels_axis(fig)
