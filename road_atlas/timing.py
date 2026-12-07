"""Collision timing charts and summaries."""

from functools import lru_cache

import numpy as np
import plotly.graph_objects as go
from dash import html

from .components import graph, table
from .data import CASUALTIES, VRU, records
from .theme import COLLISION_COUNT_SCALE

DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = [f"{h:02d}:00" for h in range(24)]
WINDOWS = [f"{h:02d}:00–{h + 2:02d}:00" for h in range(0, 24, 2)]


KSI_GROUP_LABEL = "Most killed or seriously injured"
KSI_GROUP_NOTE = "Pedestrians, pedal cyclists and motorcyclists"
BUSIEST_WINDOW_LABEL = "Busiest two-hour window"


@lru_cache(maxsize=12)
def breakdowns(key):
    collisions = records(key)
    counts = collisions.groupby(["weekday", "hour"]).size().unstack(fill_value=0)
    counts = counts.reindex(index=range(7), columns=range(24), fill_value=0).to_numpy()
    severe = (
        collisions[collisions.collision_severity.isin([1, 2])].groupby(["weekday", "hour"]).size()
    )
    ksi = severe.unstack(fill_value=0).reindex(index=range(7), columns=range(24), fill_value=0)
    people = (
        CASUALTIES[CASUALTIES.index.isin(collisions.index)]
        .groupby("group")
        .ksi.agg(n="size", ksi="sum")
    )
    people["rate"] = 100 * people.ksi / people.n
    return counts, ksi.to_numpy(), people.sort_values("ksi", ascending=False)


def time_chart(key):
    counts, ksi, _ = breakdowns(key)
    if not counts.sum():
        return html.P(
            "No collisions with a recorded time match these filters.",
            className="panel chart-insight",
            role="status",
        )
    rates = np.divide(100 * ksi, counts, out=np.zeros_like(counts, dtype=float), where=counts > 0)
    fig = go.Figure(
        go.Heatmap(
            z=counts,
            y=DAYS,
            x=HOURS,
            colorscale=COLLISION_COUNT_SCALE,
            colorbar=dict(title="Collisions", thickness=12),
            xgap=2,
            ygap=2,
            customdata=np.stack([ksi, rates], axis=-1),
            hovertemplate="%{y} %{x}<br>%{z:,} collisions<br>%{customdata[0]:,} serious or fatal"
            "<br>Serious or fatal share %{customdata[1]:.1f}%<extra></extra>",
        )
    )
    fig.update_layout(
        yaxis=dict(autorange="reversed"),
        xaxis=dict(
            tickangle=0,
            title="Hour of day · local time",
            tickvals=HOURS[::3],
            ticktext=[f"{h:02d}h" for h in range(0, 24, 3)],
        ),
        margin=dict(l=48, t=40, b=70, r=10),
    )
    peaks = []
    for label, days in [("Weekday", counts[:5]), ("Weekend", counts[5:])]:
        by_hour = days.sum(axis=0)
        if by_hour.sum():
            winners = np.flatnonzero(by_hour == by_hour.max())
            peaks.append(
                f"{label} peak at {HOURS[winners[0]]} ({by_hour.max():,} collisions"
                + (", tied" if len(winners) > 1 else "")
                + ")"
            )
    rows = [
        (
            day,
            hour,
            f"{counts[d, h]:,}",
            f"{ksi[d, h]:,}",
            f"{rates[d, h]:.1f}%" if counts[d, h] else "—",
        )
        for d, day in enumerate(DAYS)
        for h, hour in enumerate(HOURS)
    ]
    return html.Div(
        [
            html.P(" · ".join(peaks), className="chart-insight"),
            graph(fig, "Collision counts by weekday and hour", "time-graph"),
            table(
                [
                    "Day",
                    "Hour (local time)",
                    "Collisions",
                    "Serious or fatal",
                    "Serious or fatal share",
                ],
                rows,
                "View collision counts and severity by hour",
            ),
        ],
        className="panel",
    )


def selection_summary(key):
    collisions = records(key)
    counts, _, people = breakdowns(key)
    vulnerable = people.ksi.reindex(VRU, fill_value=0)
    top = "—"
    if vulnerable.max() > 0:
        top = " / ".join(vulnerable.index[vulnerable == vulnerable.max()])
    counts = counts.reshape(7, 12, 2).sum(axis=2)
    peak = "—"
    if counts.sum():
        day, block = np.unravel_index(counts.argmax(), counts.shape)
        peak = f"{DAYS[day]} {WINDOWS[block]}"
        if (counts == counts.max()).sum() > 1:
            peak += " (tied)"
    return (
        f"{len(collisions):,}",
        f"{100 * collisions.collision_severity.isin([1, 2]).mean():.1f}%"
        if len(collisions)
        else "—",
        top,
        peak,
    )
