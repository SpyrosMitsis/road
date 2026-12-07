"""Casualty pathways, filtering controls, and the Sankey diagram."""

from functools import lru_cache

import plotly.graph_objects as go
from dash import dcc, html

from .components import graph, table
from .data import CASUALTIES, records
from .theme import COLORS


@lru_cache(maxsize=12)
def casualty_paths(key):
    selected = CASUALTIES.loc[CASUALTIES.index.isin(records(key).index)]
    return (
        selected.groupby(["group", "context", "outcome"], observed=True)
        .size()
        .rename("n")
        .reset_index()
    )


FLOW_STAGES = {
    "group": "Injured road user",
    "context": "Counterpart or context",
    "outcome": "Injury outcome",
}
PATH_LIMITS = [5, 15, 40, 100, None]
DEFAULT_DETAIL = PATH_LIMITS.index(15)


def flow_editor():
    picks = {}
    for stage, heading in FLOW_STAGES.items():
        labels = sorted(CASUALTIES[stage].unique())
        ident = f"flow-{stage}"
        picks[stage] = html.Div(
            [
                html.Label(heading, htmlFor=ident),
                dcc.Dropdown(
                    labels, [], multi=True, id=ident, placeholder="All items", searchable=True
                ),
            ]
        )
    return html.Div(
        [
            dcc.Store(id="flow-focus", data="all"),
            html.Div(
                [picks["group"], picks["outcome"], html.Button("Reset diagram", id="flow-reset")],
                className="flow-picks",
            ),
            html.Details(
                [
                    html.Summary("More options"),
                    html.Div(
                        [
                            picks["context"],
                            html.Div(
                                [
                                    html.Label(
                                        "Path detail · most common first", htmlFor="flow-detail"
                                    ),
                                    dcc.Slider(
                                        0,
                                        len(PATH_LIMITS) - 1,
                                        step=1,
                                        value=DEFAULT_DETAIL,
                                        id="flow-detail",
                                        allow_direct_input=False,
                                        marks={
                                            i: str(n) if n else "All"
                                            for i, n in enumerate(PATH_LIMITS)
                                        },
                                    ),
                                ]
                            ),
                        ],
                        className="flow-extra",
                    ),
                ]
            ),
        ],
        id="flow-wrap",
        className="flow-editor",
        hidden=True,
    )


def people_chart(key, groups, contexts, outcomes, detail, focus):
    paths = casualty_paths(key)
    for stage, selected in zip(FLOW_STAGES, (groups, contexts, outcomes)):
        if selected:
            paths = paths.loc[paths[stage].isin(selected)]
    paths = paths.sort_values(["n", *FLOW_STAGES], ascending=[False, *([True] * len(FLOW_STAGES))])
    eligible, eligible_people = len(paths), int(paths.n.sum())
    limit = PATH_LIMITS[detail]
    if limit:
        paths = paths.head(limit)
    total = int(paths.n.sum())
    if not total:
        return html.P(
            "No casualties match these filters and items.",
            className="panel chart-insight",
            role="status",
        )

    paths = paths.copy()
    stage_name, _, item = (focus or "all").partition(":")
    has_selection = stage_name in FLOW_STAGES
    paths["highlight"] = paths[stage_name].eq(item) if has_selection else False
    focused_count = int(paths.loc[paths.highlight, "n"].sum())
    focused = focused_count > 0
    fig = sankey_figure(paths, total, focused)
    headings = list(FLOW_STAGES.values())
    rows = paths.sort_values("n", ascending=False).itertuples(index=False)
    status = f"{len(paths):,} of {eligible:,} paths · {total:,} of {eligible_people:,} matching casualties"
    if focused:
        status += f" · {item}: {focused_count:,} displayed casualties highlighted"
    elif has_selection:
        status += f" · No displayed paths match {item}"
    return html.Div(
        [
            html.P(status, className="chart-insight", role="status"),
            html.Div(
                graph(
                    fig, "Injured road user to collision context to injury outcome", "people-graph"
                ),
                className="flow-scroll",
                tabIndex=0,
                role="region",
                **{"aria-label": "Casualty flow diagram, scroll horizontally on small screens"},
            ),
            table(
                [*headings, "Casualties", "Share of selection"],
                [
                    (r.group, r.context, r.outcome, f"{r.n:,}", f"{100 * r.n / total:.1f}%")
                    for r in rows
                ],
                "View displayed casualty pathways",
            ),
        ],
        className="panel",
    )


def sankey_figure(paths, total, focused):
    stages, headings = list(FLOW_STAGES), list(FLOW_STAGES.values())
    node_fill = []
    labels, colors, amounts = [], [], []
    source, target, weights, ribbons, shares = [], [], [], [], []
    indices = {}
    outcome_colors = {"Fatal": "#382d50", "Serious": "#b56729", "Slight": "#668994"}
    for stage, color in zip(stages, ["#365a78", "#597e88", "#885f63"]):
        totals = paths.groupby(stage, observed=True).n.sum().sort_values(ascending=False)
        for label, amount in totals.items():
            indices[stage, label] = len(labels)
            labels.append(label)
            colors.append(outcome_colors.get(label, color))
            amounts.append(int(amount))
            active = not focused or paths.loc[paths.highlight, stage].eq(label).any()
            node_fill.append(colors[-1] if active else "#dce1e4")

    for left, right in zip(stages, stages[1:]):
        # Split mixed ribbons before aggregation so a highlighted downstream
        # segment contains only people who traversed the selected node.
        pairs = paths.groupby([left, right, "highlight"], observed=True).n.sum()
        for (start, end, lit), amount in pairs.items():
            source_index = indices[left, start]
            target_index = indices[right, end]
            source.append(source_index)
            target.append(target_index)
            weights.append(int(amount))
            shares.append(100 * amount / amounts[source_index])
            color = colors[target_index] if right == "outcome" else colors[source_index]
            rgb = tuple(int(color[i : i + 2], 16) for i in (1, 3, 5))
            alpha = (0.82 if lit else 0.055) if focused else 0.36
            ribbons.append(f"rgba({rgb[0]},{rgb[1]},{rgb[2]},{alpha})")

    fig = go.Figure(
        go.Sankey(
            arrangement="fixed",
            valueformat=",d",
            node=dict(
                label=labels,
                color=node_fill,
                pad=13,
                thickness=14,
                line=dict(width=0.5, color=COLORS["ink"]),
                customdata=[100 * n / total for n in amounts],
                hovertemplate="%{label}<br>%{value:,} casualties · %{customdata:.1f}% of displayed casualties<extra></extra>",
            ),
            link=dict(
                source=source,
                target=target,
                value=weights,
                color=ribbons,
                customdata=shares,
                hovertemplate="%{source.label} → %{target.label}<br>%{value:,} casualties"
                "<br>%{customdata:.1f}% of the source group<extra></extra>",
            ),
        )
    )
    for x, label, anchor in zip([0, 0.5, 1], headings, ["left", "center", "right"]):
        fig.add_annotation(
            x=x,
            y=1.065,
            text=f"<b>{label}</b>",
            xref="paper",
            yref="paper",
            xanchor=anchor,
            showarrow=False,
        )
    fig.update_layout(margin=dict(l=18, r=18, t=48, b=16))
    return fig
