"""Dashboard shell and map controls."""

from dash import dcc, html

from .comparison import (
    DECREASE,
    INCREASE,
    MONTHS,
    compare_panel,
    comparison_users_panel,
    year_options,
)
from .components import field, kpi, options
from .data import DISTRICTS, NAMES, SEVERITY, WEATHER, YEARS, district_name
from .map_data import HEX_WIDTHS, MAP_EXTENTS
from .people import flow_editor
from .theme import COLLISION_COUNT_SCALE, COLORS
from .timing import BUSIEST_WINDOW_LABEL, KSI_GROUP_LABEL, KSI_GROUP_NOTE

VIEWS = {
    "where": (
        "Where",
        "Where do collisions cluster?",
        "Darker hexagons contain more matching collisions. Zoom in to see individual collision pins.",
    ),
    "when": (
        "When",
        "When are collisions most frequent?",
        "Read across a weekday to compare hourly counts in local time. Darker cells mean more "
        "recorded collisions. Use the table to look up exact counts and severity by hour.",
    ),
    "who": (
        "Who & What",
        "Who was injured, and what was involved?",
        "Each person contributes one path. For pedestrians, the middle column identifies the linked vehicle. "
        "For occupants and riders it shows a linked injured pedestrian, then the other vehicle in a two-vehicle collision, "
        "or a multiple-vehicle context. Single-vehicle cases use recorded object strikes. "
        "The last column shows each person’s injury severity. Select items in any column to filter the diagram. Select a node to trace its paths end to end.",
    ),
    "compare": (
        "Then vs Now",
        "How did reported collisions change?",
        "Choose a month or select a monthly bar to update the map and road-user counts. "
        "The summary cards compare full years.",
    ),
}


def spatial_panel(app):
    return html.Div(
        [
            dcc.Store(
                id="map-settings",
                data=dict(
                    url=app.get_relative_path("/hex-data"),
                    land=app.get_asset_url("land.json"),
                    widths=HEX_WIDTHS,
                    extents=MAP_EXTENTS,
                    names=NAMES,
                    colors={role: COLORS[role] for role in ("ink", "muted", "paper", "map-water")},
                    count_colors=[color for _, color in COLLISION_COUNT_SCALE],
                    change_colors=[DECREASE, "#eeeeeb", INCREASE],
                    months=MONTHS,
                ),
            ),
            dcc.Store(id="map-ready"),
            html.Dialog(
                [
                    html.Canvas(
                        id="collision-map",
                        tabIndex=0,
                        **{
                            "aria-label": "Collision map. Arrow keys pan; plus and minus zoom. Visible map data follows the map."
                        },
                    ),
                    html.Div(
                        [
                            html.Button(label, id=ident, title=title, **{"aria-label": title})
                            for label, ident, title in [
                                ("+", "hex-in", "Zoom in"),
                                ("−", "hex-out", "Zoom out"),
                                ("⌂", "hex-home", "Fit selected district or Great Britain"),
                            ]
                        ],
                        className="hex-nav",
                    ),
                    html.Div(
                        [
                            html.Button(
                                "Full screen mode",
                                id="map-theatre",
                                type="button",
                                **{"aria-controls": "map-frame", "aria-pressed": "false"},
                            ),
                            html.Div(
                                id="hex-size",
                                className="hex-size",
                                hidden=True,
                                title="Hexagon diameter is measured corner to opposite corner.",
                            ),
                        ],
                        className="hex-toolbar",
                    ),
                    html.Div(
                        [
                            html.Div(id="hex-legend", role="status"),
                            html.Button(
                                "Retry map data", id="hex-retry", type="button", hidden=True
                            ),
                        ],
                        className="hex-legend",
                    ),
                    html.Div(
                        [
                            html.P(id="hex-tip-text"),
                            html.Button(
                                "Filter to this district",
                                id="hex-tip-district",
                                type="button",
                                hidden=True,
                            ),
                        ],
                        id="hex-tip",
                        className="hex-tip",
                        hidden=True,
                    ),
                    html.A(
                        "© OpenStreetMap contributors",
                        href="https://www.openstreetmap.org/copyright",
                        className="map-credit",
                        target="_blank",
                        rel="noopener",
                    ),
                ],
                id="map-frame",
                open=True,
                className="hex-map panel",
                **{"aria-label": "Collision map"},
            ),
            html.P(
                "Tap the map for details. Open Full screen mode to pan in any direction.",
                className="map-touch-help",
            ),
            html.Details(
                [
                    html.Summary("View map data"),
                    html.P(id="map-data-status", role="status"),
                    html.Div(
                        html.Table(
                            [
                                html.Thead(html.Tr(id="map-data-head")),
                                html.Tbody(id="map-data-rows"),
                            ],
                            id="map-data-table",
                        ),
                        className="overflow",
                        tabIndex=0,
                        role="region",
                        id="map-data-scroll",
                        **{"aria-label": "Visible map data"},
                    ),
                    html.Div(
                        [
                            html.Button("Previous page", id="map-data-prev", type="button"),
                            html.Button("Next page", id="map-data-next", type="button"),
                        ],
                        id="map-data-pages",
                        className="map-data-pages",
                        hidden=True,
                    ),
                ],
                id="map-data",
                className="map-data",
            ),
        ],
        id="spatial-panel",
    )


def masthead(app):
    return html.Header(
        html.Div(
            [
                html.Div(
                    [
                        html.Div(
                            [
                                html.Span(className="mark", **{"aria-hidden": "true"}),
                                html.Span(
                                    [
                                        "Great Britain / STATS19 / ",
                                        html.Span(
                                            f"{YEARS[0]}–{YEARS[-1]}",
                                            className="brand-years",
                                        ),
                                    ]
                                ),
                            ],
                            className="brand",
                        ),
                        html.H1("Road Safety Atlas"),
                        html.P(
                            "Locate collision hotspots, compare their busiest hours, then trace who was injured and what was involved.",
                            className="story",
                        ),
                    ]
                ),
                html.Figure(
                    html.Img(src=app.get_asset_url("atlas-relief.svg"), alt=""),
                    className="hero-relief",
                    **{"aria-hidden": "true"},
                ),
            ],
            className="headinner",
        )
    )


def view_tabs():
    return html.Div(
        [
            html.Button(
                label,
                id=f"tab-{view}",
                type="button",
                role="tab",
                className="view-tab",
                tabIndex=0 if view == "where" else -1,
                **{
                    "aria-selected": str(view == "where").lower(),
                    "aria-controls": "view",
                    "data-view": view,
                },
            )
            for view, (label, _, _) in VIEWS.items()
        ],
        id="view-tabs",
        className="tabs",
        role="tablist",
        **{"aria-label": "Analysis views"},
    )


def global_filters():
    return html.Section(
        [
            html.Div(
                field(
                    "year",
                    "Reporting year",
                    options({str(y): str(y) for y in YEARS}, "All years"),
                    "all",
                ),
                id="one-year",
            ),
            html.Div(
                [
                    field("then-year", "Then", year_options(YEARS[:-1]), YEARS[0]),
                    field("now-year", "Now", year_options(YEARS[1:]), YEARS[-1]),
                ],
                id="two-years",
                hidden=True,
            ),
            field(
                "severity",
                "Collision severity",
                options(SEVERITY, "All severities"),
                "all",
            ),
            field("weather", "Weather", options(WEATHER, "All weather"), "all"),
            field(
                "district",
                "Local authority district",
                options({c: district_name(c) for c in DISTRICTS}, "All Great Britain"),
                "all",
            ),
            html.Button(
                "Reset filters",
                id="reset",
                title="Show all years, severities, weather and districts",
            ),
        ],
        className="filterbar",
        **{"aria-label": "Global filters"},
    )


def summary_cards():
    return html.Section(
        [
            kpi("Reported collisions", "total", "Police-reported injury collisions"),
            kpi("Serious or fatal share", "rate", "Share of selected collisions"),
            kpi(KSI_GROUP_LABEL, "group-kpi", KSI_GROUP_NOTE),
            kpi(BUSIEST_WINDOW_LABEL, "peak", "By reported collision count"),
        ],
        id="ordinary-kpis",
        className="kpis",
        **{"aria-label": "Selection summary", "aria-live": "polite"},
    )


def analysis_panel(app):
    return html.Section(
        [
            html.H2(id="question", className="sectiontop"),
            flow_editor(),
            compare_panel(),
            spatial_panel(app),
            comparison_users_panel(),
            dcc.Loading(html.Div(id="charts"), color=COLORS["link"]),
            html.P(id="help", className="help"),
        ],
        id="view",
        role="tabpanel",
        **{"aria-labelledby": "tab-where"},
    )


def build_layout(app):
    return html.Div(
        [
            masthead(app),
            html.Main(
                [
                    dcc.Store(id="active-view", data="where"),
                    view_tabs(),
                    global_filters(),
                    summary_cards(),
                    html.Section(
                        id="comparison-kpis",
                        className="kpis comparison-kpis",
                        hidden=True,
                        **{"aria-live": "polite"},
                    ),
                    analysis_panel(app),
                ]
            ),
        ]
    )
