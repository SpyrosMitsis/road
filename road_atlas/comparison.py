"""Reporting-year comparison charts, controls, and summary cards."""

from functools import lru_cache

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from dash import dcc, html

from .components import empty, field, options, table
from .data import CASUALTIES, YEARS, filter_key, records
from .theme import COLORS, PLOT_LAYOUT
from .timing import (
    BUSIEST_WINDOW_LABEL,
    KSI_GROUP_LABEL,
    KSI_GROUP_NOTE,
    selection_summary,
)

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DECREASE, INCREASE, NEUTRAL = "#236ba2", "#b95218", "#677785"


def year_options(years):
    return [{"label": str(y), "value": str(y)} for y in years]


def change_text(before, after):
    return f"{after - before:+,} collisions" if before != after else "No change"


@lru_cache(maxsize=24)
def monthly_counts(severity, weather, district):
    selected = records(("all", severity, weather, district))
    return (
        selected.groupby(["collision_year", "month"])
        .size()
        .unstack(fill_value=0)
        .reindex(index=YEARS, columns=range(1, 13), fill_value=0)
    )


@lru_cache(maxsize=32)
def group_counts(key, month):
    selected = records(key)
    if month:
        selected = selected[selected.month.eq(month)]
    return (
        CASUALTIES[CASUALTIES.index.isin(selected.index)]
        .groupby("group", observed=True)
        .ksi.agg(all="size", severe="sum")
    )


def monthly_change_chart(then, now, before, after, delta, month):
    bars = go.Figure(
        go.Bar(
            x=MONTHS,
            y=delta,
            customdata=np.column_stack([before, after]),
            marker_color=[INCREASE if n > 0 else DECREASE if n < 0 else NEUTRAL for n in delta],
            marker_opacity=[1 if not month or i == month else 0.45 for i in range(1, 13)],
            hovertemplate=(
                f"%{{x}}<br>{then}: %{{customdata[0]:,}} collisions<br>{now}: %{{customdata[1]:,}} collisions"
                "<br>Change: %{y:+,}<extra></extra>"
            ),
        )
    )
    bars.update_layout(
        yaxis_title="Change in collisions",
        yaxis_zerolinecolor=COLORS["ink"],
        clickmode="event",
        xaxis=dict(type="category", tickmode="array", tickvals=MONTHS),
    )
    return bars


def road_user_change_chart(then, now, pairs, casualty_measure):
    if pairs.empty:
        return empty("No casualties match these filters.")
    users = go.Figure()
    for label, row in pairs.iterrows():
        users.add_scatter(
            x=[row["then"], row["now"]],
            y=[label, label],
            mode="lines",
            line=dict(width=3, color="#bac8d0"),
            hoverinfo="skip",
            showlegend=False,
        )
    for col, year, symbol, colour in [
        ("then", then, "circle-open", COLORS["muted"]),
        ("now", now, "circle", COLORS["ink"]),
    ]:
        users.add_scatter(
            x=pairs[col],
            y=pairs.index,
            mode="markers",
            name=f"{col.title()} · {year}",
            marker=dict(
                size=14 if col == "then" else 9, symbol=symbol, color=colour, line=dict(width=2)
            ),
            customdata=pairs[["then", "now", "change"]].to_numpy(),
            hovertemplate=(
                f"%{{y}}<br>{then}: %{{customdata[0]:,}} people<br>{now}: %{{customdata[1]:,}} people"
                "<br>Change: %{customdata[2]:+,}<extra></extra>"
            ),
        )
    users.update_layout(
        xaxis_title="Casualties"
        if casualty_measure == "all"
        else "People killed or seriously injured",
        yaxis=dict(
            categoryorder="array", categoryarray=pairs.index[::-1].tolist(), automargin=True
        ),
        legend=dict(orientation="h", y=1.02, yanchor="bottom"),
        xaxis_rangemode="tozero",
    )
    return users


def compare_plots(then, now, filters, month, casualty_measure):
    counts = monthly_counts(*filters)
    before, after = counts.loc[then], counts.loc[now]
    delta = after - before
    pairs = pd.concat(
        [group_counts((y, *filters), month)[casualty_measure] for y in (then, now)], axis=1
    )
    pairs.columns = ["then", "now"]
    pairs = pairs.fillna(0).astype(int)
    pairs["change"] = pairs["now"] - pairs["then"]
    pairs = pairs.sort_values("change", key=abs, ascending=False)
    bars = monthly_change_chart(then, now, before, after, delta, month)
    users = road_user_change_chart(then, now, pairs, casualty_measure)
    for fig in (bars, users):
        fig.update_layout(PLOT_LAYOUT, margin=dict(l=58, r=20, t=45, b=55))
    users.update_layout(margin_t=76, dragmode=False)
    month_rows = [
        (name, f"{old:,}", f"{new:,}", f"{change:+,}" if change else "0")
        for name, old, new, change in zip(MONTHS, before, after, delta)
    ]
    user_rows = [
        (name, f"{old:,}", f"{new:,}", f"{change:+,}" if change else "0")
        for name, old, new, change in pairs.itertuples()
    ]
    period = MONTHS[month - 1] if month else "full year"
    measure = "casualties" if casualty_measure == "all" else "people killed or seriously injured"
    columns = [str(then), str(now), "Change"]
    return (
        bars,
        users,
        table(["Month", *columns], month_rows, "View monthly collision counts"),
        table(["Road user", *columns], user_rows, f"View {measure} by road user ({period})")
        if user_rows
        else html.P("No casualties match these filters.", className="chart-insight", role="status"),
    )


def compare_panel():
    return html.Div(
        [
            html.Div(
                [
                    html.H3("Monthly change in collisions"),
                    dcc.Graph(
                        id="change-months",
                        responsive=True,
                        style={"height": "320px", "minHeight": "320px"},
                        config={"displaylogo": False},
                    ),
                    html.Div(id="monthly-results"),
                ],
                className="panel comparison-plot",
            ),
            html.Div(
                [
                    html.Div(
                        [
                            field(
                                "comparison-month",
                                "Map and casualty month",
                                options(dict(enumerate(MONTHS, 1)), "All months"),
                                "all",
                            ),
                            html.Button(
                                "Clear month",
                                id="clear-month",
                                type="button",
                                hidden=True,
                                **{"aria-controls": "comparison-month"},
                            ),
                        ],
                        className="comparison-month-controls",
                    ),
                    html.Div(
                        [
                            html.Label(
                                "Minimum earlier-year collisions per hexagon",
                                htmlFor="min-baseline",
                            ),
                            dcc.Input(
                                id="min-baseline",
                                type="number",
                                min=0,
                                step=1,
                                value=0,
                                debounce=True,
                            ),
                        ]
                    ),
                ],
                className="comparison-controls",
            ),
            html.P(
                "Blue shows fewer collisions, orange shows more, and pale grey shows little or no change.",
                className="help",
            ),
        ],
        id="compare-before",
        hidden=True,
    )


def comparison_users_panel():
    return html.Div(
        [
            html.Div(
                [
                    html.H3("Which road users saw the largest change?"),
                    field(
                        "casualty-measure",
                        "Count",
                        [
                            {"label": "All casualties", "value": "all"},
                            {"label": "Killed or seriously injured", "value": "severe"},
                        ],
                        "all",
                    ),
                ],
                className="cardhead",
            ),
            html.Div(
                dcc.Graph(
                    id="change-users",
                    responsive=True,
                    style={"height": "425px"},
                    config={"displaylogo": False, "scrollZoom": False},
                ),
                className="comparison-user-chart",
                role="region",
                tabIndex=0,
                **{
                    "aria-label": "Road-user comparison chart, scroll horizontally on small screens"
                },
            ),
            html.Div(id="casualty-results"),
        ],
        id="compare-after",
        className="panel comparison-plot",
        hidden=True,
    )


def comparison_summary(then, now, filters):
    keys = [filter_key(year, *filters) for year in (then, now)]
    old, new = (records(key) for key in keys)
    old_k, new_k = (int(frame.collision_severity.isin([1, 2]).sum()) for frame in (old, new))
    a, b = (selection_summary(key) for key in keys)
    items = [
        ("Reported collisions", a[0], b[0], change_text(len(old), len(new))),
        ("Serious or fatal collisions", f"{old_k:,}", f"{new_k:,}", change_text(old_k, new_k)),
        ("Serious or fatal share", a[1], b[1], "Share of reported collisions"),
        (KSI_GROUP_LABEL, a[2], b[2], KSI_GROUP_NOTE),
        (BUSIEST_WINDOW_LABEL, a[3], b[3], "By reported collision count"),
    ]
    return [
        dbc.Card(
            [
                html.Div(f"{now} · {title}", className="klabel"),
                html.Strong(after),
                html.Div(f"{then} · {before}", className="note"),
                html.Div(change, className="note"),
            ],
            className="kpi",
        )
        for title, before, after, change in items
    ]
