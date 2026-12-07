"""Connect dashboard controls to their view and data functions."""

from dash import ClientsideFunction, Input, Output, State, ctx, no_update

from .comparison import MONTHS, compare_plots, comparison_summary, year_options
from .data import FILTER_COLUMNS, YEARS, filter_key
from .layout import VIEWS
from .people import DEFAULT_DETAIL, FLOW_STAGES, people_chart
from .timing import selection_summary, time_chart

FILTERS = [Input(name, "value") for name in FILTER_COLUMNS]
SHARED_FILTERS = FILTERS[1:]
FLOW_CONTROLS = [f"flow-{stage}" for stage in FLOW_STAGES] + ["flow-detail"]


def register_callbacks(app):
    @app.callback(
        *[Output(name, "value") for name in FILTER_COLUMNS],
        Input("reset", "n_clicks"),
        prevent_initial_call=True,
    )
    def reset_filters(_):
        return ("all",) * len(FILTER_COLUMNS)

    @app.callback(
        *[Output(ident, "value") for ident in FLOW_CONTROLS],
        Output("flow-focus", "data"),
        Input("flow-reset", "n_clicks"),
        Input("people-graph", "clickData", allow_optional=True),
        State("flow-focus", "data"),
        prevent_initial_call=True,
    )
    def edit_flow(_, click, current):
        if ctx.triggered_id == "flow-reset":
            return [], [], [], DEFAULT_DETAIL, "all"
        point = next(iter((click or {}).get("points", [])), {})
        # Dash exposes scalar Sankey node fields in clickData. Links lack node depth.
        depth, label = point.get("depth"), point.get("label")
        if isinstance(depth, int) and 0 <= depth < len(FLOW_STAGES) and isinstance(label, str):
            stage = list(FLOW_STAGES)[depth]
            key = f"{stage}:{label}"
            return (no_update,) * len(FLOW_CONTROLS) + ("all" if current == key else key,)
        return (no_update,) * (len(FLOW_CONTROLS) + 1)

    app.clientside_callback(
        ClientsideFunction(namespace="atlas", function_name="mapView"),
        Output("map-ready", "data"),
        Input("active-view", "data"),
        *FILTERS,
        Input("reset", "n_clicks"),
        *[Input(i, "value") for i in ("then-year", "now-year", "comparison-month", "min-baseline")],
        State("map-settings", "data"),
    )

    @app.callback(
        Output("total", "children"),
        Output("rate", "children"),
        Output("group-kpi", "children"),
        Output("peak", "children"),
        *FILTERS,
    )
    def summary(*selection):
        return selection_summary(filter_key(*selection))

    @app.callback(
        Output("question", "children"),
        Output("help", "children"),
        Output("spatial-panel", "hidden"),
        Output("flow-wrap", "hidden"),
        Output("charts", "children"),
        Input("active-view", "data"),
        *[Input(ident, "value") for ident in FLOW_CONTROLS],
        Input("flow-focus", "data"),
        *FILTERS,
    )
    def render(view, groups, contexts, outcomes, detail, focus, *selection):
        key = filter_key(*selection)
        _, title, caption = VIEWS[view]
        chart = None
        if view == "when":
            chart = time_chart(key)
        elif view == "who":
            chart = people_chart(key, groups, contexts, outcomes, detail, focus)
        return title, caption, view not in ("where", "compare"), view != "who", chart

    @app.callback(
        *[
            Output(i, "hidden")
            for i in (
                "one-year",
                "two-years",
                "ordinary-kpis",
                "comparison-kpis",
                "compare-before",
                "compare-after",
            )
        ],
        Input("active-view", "data"),
    )
    def comparison_visibility(view):
        compare = view == "compare"
        return compare, not compare, compare, not compare, not compare, not compare

    @app.callback(
        Output("then-year", "options"),
        Output("now-year", "options"),
        Input("then-year", "value"),
        Input("now-year", "value"),
    )
    def valid_year_choices(then, now):
        return year_options(y for y in YEARS if y < int(now)), year_options(
            y for y in YEARS if y > int(then)
        )

    @app.callback(
        Output("comparison-month", "value"),
        Input("change-months", "clickData"),
        Input("clear-month", "n_clicks"),
        Input("reset", "n_clicks"),
        prevent_initial_call=True,
    )
    def pick_month(click, *_):
        if ctx.triggered_id in ("reset", "clear-month"):
            return "all"
        point = next(iter((click or {}).get("points", [])), {})
        return str(MONTHS.index(point["x"]) + 1) if point.get("x") in MONTHS else no_update

    app.clientside_callback(
        """function (month) {
            const hidden = month === "all";
            if (hidden && document.activeElement?.id === "clear-month") {
                document.getElementById("comparison-month").focus();
            }
            return hidden;
        }""",
        Output("clear-month", "hidden"),
        Input("comparison-month", "value"),
    )

    @app.callback(
        Output("then-year", "value"),
        Output("now-year", "value"),
        Output("min-baseline", "value"),
        Output("casualty-measure", "value"),
        Input("reset", "n_clicks"),
        prevent_initial_call=True,
    )
    def reset_comparison(_):
        return str(YEARS[0]), str(YEARS[-1]), 0, "all"

    @app.callback(
        Output("change-months", "figure"),
        Output("change-users", "figure"),
        Output("monthly-results", "children"),
        Output("casualty-results", "children"),
        Input("active-view", "data"),
        Input("then-year", "value"),
        Input("now-year", "value"),
        Input("comparison-month", "value"),
        Input("casualty-measure", "value"),
        *SHARED_FILTERS,
    )
    def update_comparison(view, then, now, month, measure, *selection):
        if view != "compare":
            return (no_update,) * 4
        return compare_plots(
            int(then),
            int(now),
            filter_key("all", *selection)[1:],
            0 if month == "all" else int(month),
            measure,
        )

    @app.callback(
        Output("comparison-kpis", "children"),
        Input("active-view", "data"),
        Input("then-year", "value"),
        Input("now-year", "value"),
        *SHARED_FILTERS,
    )
    def comparison_kpis(view, then, now, *filters):
        if view != "compare":
            return no_update
        return comparison_summary(then, now, filters)
