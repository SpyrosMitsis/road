"""Reusable dashboard controls and accessible chart components."""

import dash_bootstrap_components as dbc
import plotly.graph_objects as go
from dash import dcc, html

from .theme import PLOT_LAYOUT


def graph(fig, name, ident):
    fig.update_layout(PLOT_LAYOUT, autosize=True)
    return html.Div(
        dcc.Graph(
            id=ident,
            figure=fig,
            responsive=True,
            style={"height": "100%"},
            config={"displaylogo": False, "responsive": True, "scrollZoom": False},
        ),
        className="plot",
        role="group",
        **{"aria-label": name},
    )


def empty(message):
    fig = go.Figure()
    fig.add_annotation(text=message, x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False)
    fig.update_layout(xaxis_visible=False, yaxis_visible=False)
    return fig


def table(head, rows, caption):
    return html.Details(
        [
            html.Summary(caption),
            html.Div(
                html.Table(
                    [
                        html.Thead(html.Tr([html.Th(h, scope="col") for h in head])),
                        html.Tbody(
                            [
                                html.Tr(
                                    [html.Th(row[0], scope="row"), *[html.Td(v) for v in row[1:]]]
                                )
                                for row in rows
                            ]
                        ),
                    ]
                ),
                className="overflow",
                tabIndex=0,
                role="region",
                **{"aria-label": caption},
            ),
        ]
    )


def options(mapping, all_label):
    return [{"label": all_label, "value": "all"}] + [
        {"label": label, "value": value} for value, label in mapping.items()
    ]


def field(ident, label, choices, value):
    # Native selects provide platform keyboard navigation and a programmatic label.
    return html.Div(
        [
            html.Label(label, htmlFor=ident),
            dbc.Select(id=ident, options=choices, value=str(value), name=ident),
        ]
    )


def kpi(label, ident, note):
    return dbc.Card(
        [
            html.Div(label, className="klabel"),
            html.Strong(id=ident),
            html.Div(note, className="note"),
        ],
        className="kpi",
    )
