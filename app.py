"""Interactive STATS19 explorer. Run with Python in a Dash environment."""
from pyproj import Transformer
from functools import lru_cache
from pathlib import Path
import math
import gzip
from flask import Response, abort, request

import dash_bootstrap_components as dbc
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.colors import get_colorscale
from dash import ClientsideFunction, Dash, Input, Output, State, ctx, dcc, html, no_update

DATA = Path(__file__).resolve().parent / "data"
COLORS = {
    "ink": "#172e43",
    "muted": "#4e6171",
    "paper": "#ffffff",
    "line": "#cbd2d5",
    "control-border": "#818f98",
    "control-fill": "#edf3f7",
    "control-hover": "#e2ebf1",
    "control-active": "#d4e2eb",
    "link": "#234e70",
    "focus": "#b15d16",
    "alert": "#954a27",
    "masthead": "#152c40",
    "accent": "#d59a53",
    "map-water": "#e5eeea",
}
PLOT_LAYOUT = dict(
    font=dict(family="Inter, Arial, sans-serif", size=14, color=COLORS["ink"]),
    hoverlabel=dict(bgcolor=COLORS["paper"], font_size=14),
    paper_bgcolor=COLORS["paper"],
    plot_bgcolor=COLORS["paper"],
)
COLLISION_COUNT_SCALE = get_colorscale("Cividis_r")
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = [f"{h:02d}:00" for h in range(24)]
WINDOWS = [f"{h:02d}:00–{h+2:02d}:00" for h in range(0, 24, 2)]
SEVERITY = {1: "Fatal", 2: "Serious", 3: "Slight"}
WEATHER = {1: "Fine", 2: "Rain", 3: "Snow", 4: "Fine with high winds",
           5: "Rain with high winds", 6: "Snow with high winds", 7: "Fog or mist",
           8: "Other", 9: "Unknown", -1: "Unrecorded"}
ROAD_CLASS = {1: "Motorway", 2: "A(M)", 3: "A road", 4: "B road",
             5: "C road", 6: "Unclassified road", -1: "Unknown road"}
NAMES = pd.read_csv(DATA / "district-names.csv", index_col="code")["name"].to_dict()
VRU = ["Pedestrians", "Pedal cyclists", "Motorcyclists"]


def district_name(code):
    return NAMES.get(code, code)


def read_table(kind, columns):
    file = DATA / f"dft-road-casualty-statistics-{kind}-last-5-years.csv"
    return pd.read_csv(file, usecols=columns.split(), dtype={"collision_index": str})


def link_context(casualties):
    """Attach one context per casualty using the collision and vehicle references."""
    keys = ["collision_index", "vehicle_reference"]
    vehicles = read_table("vehicle", """collision_index vehicle_reference vehicle_type
                          hit_object_in_carriageway hit_object_off_carriageway""")
    t = vehicles.vehicle_type
    vehicles["vehicle"] = np.select(
        [t.isin([8, 9]), t.eq(1), t.isin([2, 3, 4, 5, 23, 97]),
         t.isin([10, 11]), t.isin([19, 20, 21, 98]), t.eq(33)],
        ["Car / taxi", "Pedal cycle", "Motorcycle", "Bus / minibus", "Goods vehicle",
         "Powered transporter"], default="Other / unknown vehicle")
    groups = vehicles.groupby("collision_index", sort=False)
    vehicles["vehicles"] = groups.vehicle_reference.transform("size")
    # Within an exactly two-vehicle collision, each row's peer is the other row.
    pair = vehicles.loc[vehicles.vehicles.eq(2)]
    peers = pair.groupby("collision_index", sort=False).vehicle
    vehicles.loc[pair.index, "peer"] = peers.shift().fillna(peers.shift(-1))
    injuries = casualties.merge(vehicles, on=keys, how="left", validate="many_to_one")
    pedestrian = injuries.group.eq("Pedestrians")
    linked_pedestrian = injuries[keys].merge(
        injuries.loc[pedestrian, keys].drop_duplicates().assign(injured_pedestrian=True),
        on=keys, how="left", validate="many_to_one").injured_pedestrian.eq(True)
    on, off = injuries.hit_object_in_carriageway, injuries.hit_object_off_carriageway
    injuries["context"] = np.select(
        [injuries.vehicles.isna(), pedestrian, linked_pedestrian, injuries.vehicles.eq(2),
         injuries.vehicles.gt(2), (off.isin([1, 2, 3, 5, 6, 7, 11]) | on.isin([5, 6, 7, 9, 10])),
         off.gt(0) & off.lt(99), on.gt(0) & on.lt(99), on.eq(0) & off.eq(0)],
        ["Unresolved", injuries.vehicle.fillna("Unresolved"), "Injured pedestrian",
         injuries.peer.fillna("Unresolved"), "Multiple vehicles", "Road infrastructure",
         "Other roadside contact", "Carriageway object", "No object recorded"],
        default="Unresolved")
    return injuries.set_index("collision_index")[["group", "outcome", "ksi", "context"]].astype(
        {"group": "category", "outcome": "category", "context": "category"})


def load_data():
    c = read_table("collision", """collision_index collision_year collision_severity date time
        weather_conditions local_authority_ons_district first_road_class first_road_number
        junction_detail longitude latitude location_easting_osgr location_northing_osgr""")
    c = c.set_index("collision_index")
    if not c.index.is_unique:
        raise ValueError("Collision identifiers must be unique.")
    c["district"] = c.pop("local_authority_ons_district").replace("-1", "Unrecorded").fillna("Unrecorded")
    date = pd.to_datetime(c.pop("date"), format="%d/%m/%Y")
    c["weekday"] = date.dt.day_of_week
    c["month"] = date.dt.month
    c["hour"] = pd.to_numeric(c.pop("time").str[:2], errors="coerce")
    rc, rn = c.pop("first_road_class"), c.pop("first_road_number")
    c["road"] = rc.map(ROAD_CLASS).fillna("Unknown road")
    for code, prefix in [(1, "M"), (2, "A"), (3, "A"), (4, "B"), (5, "C")]:
        mask = rc.eq(code) & rn.gt(0)
        c.loc[mask, "road"] = prefix + rn[mask].astype(str) + ("(M)" if code == 2 else "")
    j = c.pop("junction_detail")
    c["junction"] = np.select([j.eq(0), j.isin([13, 16, 17, 18, 19])],
                              ["Away from junction", "At or near junction"], default="Junction unknown")
    casualties = read_table("casualty", "collision_index vehicle_reference casualty_type casualty_severity")
    t = casualties.pop("casualty_type")
    casualties["group"] = np.select(
        [t.eq(0), t.eq(1), t.isin([2, 3, 4, 5, 23, 97]), t.isin([8, 9]),
         t.isin([10, 11]), t.isin([19, 20, 21, 98]), t.eq(33)],
        [*VRU, "Car & taxi occupants", "Bus & minibus occupants", "Goods vehicle occupants",
         "Powered transporter users"],
        default="Other / unrecorded")
    casualties["outcome"] = casualties.casualty_severity.map(SEVERITY).fillna("Unknown severity")
    casualties["ksi"] = casualties.pop("casualty_severity").isin([1, 2])
    return c, link_context(casualties)


COLLISIONS, CASUALTIES = load_data()
YEARS = sorted(int(y) for y in COLLISIONS.collision_year.unique())
DISTRICTS = sorted(COLLISIONS.district.unique(), key=district_name)


@lru_cache(maxsize=6)
def records(key):
    year, severity, weather, district = key
    mask = np.ones(len(COLLISIONS), dtype=bool)
    for col, value in [("collision_year", year), ("collision_severity", severity),
                       ("weather_conditions", weather), ("district", district)]:
        if value != "all":
            mask &= COLLISIONS[col].eq(value).to_numpy()
    return COLLISIONS.loc[mask]


# Physical hex widths by integer map zoom, in metres across parallel edges.
HEX_WIDTHS = (48000, 48000, 32000, 24000, 12000, 8000, 5000, 3000, 1600,
              900, 500, 300, 150, 80, 50)
GRID_TO_LONLAT = Transformer.from_crs(27700, 4326, always_xy=True)
LONLAT_TO_GRID = Transformer.from_crs(4326, 27700, always_xy=True)
BLOCK = 24000


def spatial_index():
    columns = ["location_easting_osgr", "location_northing_osgr", "latitude", "longitude",
               "collision_year", "month", "collision_severity", "weather_conditions", "district", "road", "junction"]
    frame = COLLISIONS[columns].dropna(subset=columns[:2]).reset_index(drop=True)
    for col in ("road", "district", "junction"):
        frame[col] = frame[col].astype("category")
    by_block = frame.groupby([frame.location_easting_osgr // BLOCK, frame.location_northing_osgr // BLOCK],
                             sort=False).indices
    extents = frame.groupby("district", observed=True).agg(west=("longitude", "min"), east=("longitude", "max"),
                                                        south=("latitude", "min"), north=("latitude", "max"))
    cameras = {d: [r.west,r.south,r.east,r.north] for d,r in extents.iterrows()}
    cameras["all"] = [frame.longitude.min(), frame.latitude.min(), frame.longitude.max(), frame.latitude.max()]
    return frame, by_block, cameras


MAPPED, BLOCK_ROWS, MAP_EXTENTS = spatial_index()


def hex_indices(easting, northing, width):
    """Round fractional axial coordinates to the nearest pointy-top hex centre."""
    r = 2 * northing / (math.sqrt(3) * width)
    q = easting / width - r / 2
    s = -q - r
    iq, ir, is_ = np.rint(q), np.rint(r), np.rint(s)
    dq, dr, ds = abs(iq-q), abs(ir-r), abs(is_-s)
    fix_q = (dq >= dr) & (dq >= ds)
    return (np.where(fix_q, -ir-is_, iq).astype(int),
            np.where(~fix_q & (dr >= ds), -iq-is_, ir).astype(int))


@lru_cache(maxsize=96)
def hex_payload(key, width, bounds, comparison=None):
    """Cache compressed viewport cells. A one-cell halo preserves complete cell counts.

    Each row carries the raw counts required for both map measures. The browser
    computes mean danger as (5*fatal + 3*serious + slight)/n without another request.
    """
    west, south, east, north = bounds
    blocks = [rows for (bx, by), rows in BLOCK_ROWS.items()
              if (bx+1)*BLOCK >= west-width and bx*BLOCK <= east+width
              and (by+1)*BLOCK >= south-width and by*BLOCK <= north+width]
    if not blocks:
        return EMPTY_HEX_PAYLOAD
    d = MAPPED.iloc[np.concatenate(blocks)]
    mask = (d.location_easting_osgr.between(west-width, east+width)
            & d.location_northing_osgr.between(south-width, north+width))
    for col, value in zip(("collision_year", "collision_severity", "weather_conditions", "district"), key):
        if value != "all":
            mask &= d[col].eq(value)
    if comparison:
        earlier, later, month = comparison
        mask &= d.collision_year.isin([earlier,later])
        if month:
            mask &= d.month.eq(month)
    d = d.loc[mask].copy()
    if d.empty:
        return EMPTY_HEX_PAYLOAD
    d["q"], d["r"] = hex_indices(d.location_easting_osgr.to_numpy(), d.location_northing_osgr.to_numpy(), width)
    d["fatal"] = d.collision_severity.eq(1)
    d["serious"] = d.collision_severity.eq(2)
    d["junctions"] = d.junction.eq("At or near junction")
    cells = ["q", "r"]
    g = d.groupby(cells, sort=False).agg(n=("fatal","size"), fatal=("fatal","sum"),
                                         serious=("serious","sum"), junctions=("junctions","sum"))
    if comparison:
        g["before"] = d.collision_year.eq(earlier).groupby([d.q,d.r],sort=False).sum()
        g["after"] = g.n - g.before
    for field in ("district", "road"):
        frequencies = d.groupby([*cells, field], observed=True).size().rename("count").reset_index()
        winners = frequencies.sort_values(["count", field], ascending=[False, True]).drop_duplicates(cells)
        g = g.join(winners.set_index(cells)[field])
    g = g.reset_index()
    x = width*(g.q + g.r/2)
    y = width*math.sqrt(3)/2*g.r
    keep = x.between(west,east) & y.between(south,north)
    g = g.loc[keep].copy()
    x, y = x[keep].to_numpy(), y[keep].to_numpy()
    if not len(g):
        return EMPTY_HEX_PAYLOAD
    g["lon"], g["lat"] = GRID_TO_LONLAT.transform(x, y)
    angles = np.radians([30, 90, 150, 210, 270, 330])
    radius = width/math.sqrt(3)
    lon, lat = GRID_TO_LONLAT.transform(x[:, None]+radius*np.cos(angles), y[:, None]+radius*np.sin(angles))
    g["ring"] = np.stack((lon,lat),axis=-1).round(6).tolist()
    fields = ["n","fatal","serious","junctions","district","road","lon","lat","ring"]
    if comparison:
        fields.extend(["before","after"])
    return gzip.compress(g[fields].to_json(orient="values", double_precision=6).encode(), compresslevel=2)


EMPTY_HEX_PAYLOAD = gzip.compress(b"[]")


def pin_payload(key, west, south, east, north):
    rows = records(key)
    visible = rows.longitude.between(west, east) & rows.latitude.between(south, north)
    pins = rows.loc[visible, ["longitude", "latitude", "collision_severity", "road"]]
    return gzip.compress(pins.reset_index().to_json(orient="values", double_precision=6).encode(),
                         compresslevel=2)


def map_request():
    try:
        key = filter_key(*(request.args[name] for name in ("year","severity","weather","district")))
        comparison = None
        if "then" in request.args:
            a,b,m = (int(request.args[k]) for k in ("then","now","month"))
            if not (a in YEARS and b in YEARS and a < b and 0 <= m <= 12):
                raise ValueError
            comparison = a,b,m
        width = int(request.args["width"])
        west,south,east,north = map(float, request.args["bounds"].split(","))
        if (width == 0 and comparison) or width not in (0, *HEX_WIDTHS) or not all(map(math.isfinite, (west,south,east,north))):
            raise ValueError
        if key[3] != "all" and key[3] not in DISTRICTS:
            raise ValueError
    except (ValueError, KeyError):
        abort(400)
    # Intersect the buffered viewport with Great Britain before projecting it.
    west, south, east, north = max(-9,west), max(49,south), min(3,east), min(62,north)
    payload = EMPTY_HEX_PAYLOAD
    if width == 0:
        payload = pin_payload(key, west, south, east, north)
    elif west < east and south < north:
        a,b,c,d = LONLAT_TO_GRID.transform_bounds(west,south,east,north)
        step = 8*width
        bounds = (math.floor(a/step)*step-width, math.floor(b/step)*step-width,
                  math.ceil(c/step)*step+width, math.ceil(d/step)*step+width)
        payload = hex_payload(key,width,bounds,comparison)
    return Response(payload, mimetype="application/json", headers={"Content-Encoding":"gzip",
                    "Cache-Control":"private, max-age=3600"})


@lru_cache(maxsize=12)
def breakdowns(key):
    d = records(key)
    counts = d.groupby(["weekday", "hour"]).size().unstack(fill_value=0)
    counts = counts.reindex(index=range(7), columns=range(24), fill_value=0).to_numpy()
    severe = d[d.collision_severity.isin([1, 2])].groupby(["weekday", "hour"]).size()
    ksi = severe.unstack(fill_value=0).reindex(index=range(7), columns=range(24), fill_value=0)
    people = CASUALTIES[CASUALTIES.index.isin(d.index)].groupby("group").ksi.agg(n="size", ksi="sum")
    people["rate"] = 100 * people.ksi / people.n
    return counts, ksi.to_numpy(), people.sort_values("ksi", ascending=False)


def graph(fig, name, ident):
    fig.update_layout(PLOT_LAYOUT, autosize=True)
    return html.Div(dcc.Graph(id=ident, figure=fig, responsive=True, style={"height": "100%"},
                              config={"displaylogo": False, "responsive": True,
                                      "scrollZoom": False}), className="plot",
                    role="group", **{"aria-label": name})


def empty(message):
    fig = go.Figure()
    fig.add_annotation(text=message, x=.5, y=.5, xref="paper", yref="paper", showarrow=False)
    fig.update_layout(xaxis_visible=False, yaxis_visible=False)
    return fig


def table(head, rows, caption):
    return html.Details([html.Summary(caption), html.Div(html.Table([
        html.Thead(html.Tr([html.Th(h, scope="col") for h in head])),
        html.Tbody([html.Tr([html.Th(row[0], scope="row"), *[html.Td(v) for v in row[1:]]])
                    for row in rows])]), className="overflow", tabIndex=0, role="region",
        **{"aria-label": caption})])


def time_chart(key):
    counts, ksi, _ = breakdowns(key)
    rates = np.divide(100*ksi, counts, out=np.zeros_like(counts, dtype=float), where=counts>0)
    fig = go.Figure(go.Heatmap(z=counts, y=DAYS, x=HOURS, colorscale=COLLISION_COUNT_SCALE,
         colorbar=dict(title="Collisions", thickness=12), xgap=2, ygap=2,
         customdata=np.stack([ksi, rates], axis=-1),
         hovertemplate="%{y} %{x}<br>%{z:,} collisions<br>%{customdata[0]:,} serious or fatal"
                       "<br>Serious or fatal share %{customdata[1]:.1f}%<extra></extra>"))
    if not counts.sum():
        return html.P("No collisions with a recorded time match these filters.",
                      className="panel chart-insight", role="status")
    else:
        fig.update_layout(yaxis=dict(autorange="reversed"), xaxis=dict(tickangle=0, title="Hour of day · local time",tickvals=HOURS[::3],
                                     ticktext=[f"{h:02d}h" for h in range(0,24,3)]),
                          margin=dict(l=48, t=40, b=70, r=10))
    peaks = []
    for label, days in [("Weekday", counts[:5]), ("Weekend", counts[5:])]:
        by_hour = days.sum(axis=0)
        if by_hour.sum():
            winners = np.flatnonzero(by_hour == by_hour.max())
            peaks.append(f"{label} peak at {HOURS[winners[0]]} ({by_hour.max():,} collisions"
                         + (", tied" if len(winners) > 1 else "") + ")")
    rows = [(day, hour, f"{counts[d, h]:,}", f"{ksi[d, h]:,}",
             f"{rates[d, h]:.1f}%" if counts[d, h] else "—")
            for d, day in enumerate(DAYS) for h, hour in enumerate(HOURS)]
    return html.Div([html.P(" · ".join(peaks), className="chart-insight"),
                     graph(fig, "Collision counts by weekday and hour", "time-graph"),
                     table(["Day", "Hour (local time)", "Collisions", "Serious or fatal", "Serious or fatal share"],
                           rows, "View collision counts and severity by hour")], className="panel")


@lru_cache(maxsize=12)
def casualty_paths(key):
    selected = CASUALTIES.loc[CASUALTIES.index.isin(records(key).index)]
    return selected.groupby(["group", "context", "outcome"], observed=True).size().rename("n").reset_index()


FLOW_STAGES = {"group": "Injured road user", "context": "Counterpart or context", "outcome": "Injury outcome"}
PATH_LIMITS = [5, 15, 40, 100, None]
DEFAULT_DETAIL = PATH_LIMITS.index(15)


def flow_editor():
    picks = {}
    for stage, heading in FLOW_STAGES.items():
        labels = sorted(CASUALTIES[stage].unique())
        ident = f"flow-{stage}"
        picks[stage] = html.Div([html.Label(heading, htmlFor=ident),
                                dcc.Dropdown(labels, [], multi=True, id=ident,
                                             placeholder="All items", searchable=True)])
    return html.Div([
        dcc.Store(id="flow-focus", data="all"),
        html.Div([picks["group"], picks["outcome"], html.Button("Reset diagram", id="flow-reset")],
                 className="flow-picks"),
        html.Details([html.Summary("More options"), html.Div([picks["context"],
            html.Div([html.Label("Path detail · most common first", htmlFor="flow-detail"),
                      dcc.Slider(0, 4, step=1, value=DEFAULT_DETAIL, id="flow-detail", allow_direct_input=False,
                                 marks={i: str(n) if n else "All" for i, n in enumerate(PATH_LIMITS)})]),
        ], className="flow-extra")])
    ], id="flow-wrap", className="flow-editor", hidden=True)


def people_chart(key, groups, contexts, outcomes, detail, focus):
    paths = casualty_paths(key)
    for stage, selected in zip(FLOW_STAGES, (groups, contexts, outcomes)):
        if selected:
            paths = paths.loc[paths[stage].isin(selected)]
    paths = paths.sort_values(["n", *FLOW_STAGES], ascending=[False, True, True, True])
    eligible, eligible_people = len(paths), int(paths.n.sum())
    limit = PATH_LIMITS[detail]
    if limit:
        paths = paths.head(limit)
    total = int(paths.n.sum())
    if not total:
        return html.P("No casualties match these filters and items.",
                      className="panel chart-insight", role="status")

    paths = paths.copy()
    stage_name, _, item = (focus or "all").partition(":")
    has_selection = stage_name in FLOW_STAGES
    paths["highlight"] = paths[stage_name].eq(item) if has_selection else False
    focused_count = int(paths.loc[paths.highlight, "n"].sum())
    focused = focused_count > 0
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
            src = indices[left, start]
            source.append(src)
            target.append(indices[right, end])
            weights.append(int(amount))
            shares.append(100*amount/amounts[src])
            color = colors[target[-1]] if right == "outcome" else colors[src]
            rgb = tuple(int(color[i:i+2], 16) for i in (1, 3, 5))
            alpha = (.82 if lit else .055) if focused else .36
            ribbons.append(f"rgba({rgb[0]},{rgb[1]},{rgb[2]},{alpha})")

    fig = go.Figure(go.Sankey(
        arrangement="fixed", valueformat=",d",
        node=dict(label=labels, color=node_fill, pad=13, thickness=14,
                  line=dict(width=.5, color=COLORS["ink"]), customdata=[100*n/total for n in amounts],
                  hovertemplate="%{label}<br>%{value:,} casualties · %{customdata:.1f}% of displayed casualties<extra></extra>"),
        link=dict(source=source, target=target, value=weights, color=ribbons, customdata=shares,
                  hovertemplate="%{source.label} → %{target.label}<br>%{value:,} casualties"
                                "<br>%{customdata:.1f}% of the source group<extra></extra>")))
    for x, label, anchor in zip([0, .5, 1], headings, ["left", "center", "right"]):
        fig.add_annotation(x=x, y=1.065, text=f"<b>{label}</b>", xref="paper", yref="paper",
                           xanchor=anchor, showarrow=False)
    fig.update_layout(margin=dict(l=18, r=18, t=48, b=16))
    rows = paths.sort_values("n", ascending=False).itertuples(index=False)
    status = (f"{len(paths):,} of {eligible:,} paths · {total:,} of {eligible_people:,} matching casualties")
    if focused:
        status += f" · {item}: {focused_count:,} displayed casualties highlighted"
    elif has_selection:
        status += f" · No displayed paths match {item}"
    return html.Div([html.P(status,
                            className="chart-insight", role="status"),
                     html.Div(graph(fig, "Injured road user to collision context to injury outcome",
                                    "people-graph"), className="flow-scroll", tabIndex=0,
                              role="region", **{"aria-label":"Casualty flow diagram, scroll horizontally on small screens"}),
                     table([*headings, "Casualties", "Share of selection"],
                           [(r.group, r.context, r.outcome, f"{r.n:,}", f"{100*r.n/total:.1f}%")
                            for r in rows], "View displayed casualty pathways")], className="panel")


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DECREASE, INCREASE, NEUTRAL = "#236ba2", "#b95218", "#677785"
KSI_GROUP_LABEL = "Most killed or seriously injured"
KSI_GROUP_NOTE = "Pedestrians, pedal cyclists and motorcyclists"
BUSIEST_WINDOW_LABEL = "Busiest two-hour window"


def year_options(years):
    return [{"label": str(y), "value": str(y)} for y in years]


def change_text(before, after):
    return f"{after-before:+,} collisions" if before != after else "No change"


@lru_cache(maxsize=24)
def monthly_counts(severity, weather, district):
    selected = records(("all", severity, weather, district))
    return selected.groupby(["collision_year", "month"]).size().unstack(fill_value=0).reindex(
        index=YEARS, columns=range(1,13), fill_value=0)


@lru_cache(maxsize=32)
def group_counts(key, month):
    selected = records(key)
    if month:
        selected = selected[selected.month.eq(month)]
    return CASUALTIES[CASUALTIES.index.isin(selected.index)].groupby("group", observed=True).ksi.agg(
        all="size", severe="sum")


def compare_plots(then, now, filters, month, casualty_measure):
    counts = monthly_counts(*filters)
    before, after = counts.loc[then], counts.loc[now]
    delta = after-before
    bars = go.Figure(go.Bar(x=MONTHS, y=delta, customdata=np.column_stack([before,after]),
        marker_color=[INCREASE if n>0 else DECREASE if n<0 else NEUTRAL for n in delta],
        marker_opacity=[1 if not month or i==month else .45 for i in range(1,13)],
        hovertemplate=(f"%{{x}}<br>{then}: %{{customdata[0]:,}} collisions<br>{now}: %{{customdata[1]:,}} collisions"
                       "<br>Change: %{y:+,}<extra></extra>")))
    bars.update_layout(yaxis_title="Change in collisions", yaxis_zerolinecolor=COLORS["ink"], clickmode="event",
                       xaxis=dict(type="category",tickmode="array",tickvals=MONTHS))
    pairs = pd.concat([group_counts((y,*filters),month)[casualty_measure] for y in (then,now)],axis=1)
    pairs.columns = ["then","now"]
    pairs = pairs.fillna(0).astype(int)
    pairs["change"] = pairs["now"] - pairs["then"]
    pairs = pairs.sort_values("change",key=abs, ascending=False)
    if pairs.empty:
        users = empty("No casualties match these filters.")
    else:
        users = go.Figure()
        for label, row in pairs.iterrows():
            users.add_scatter(x=[row["then"],row["now"]], y=[label,label], mode="lines",
                              line=dict(width=3,color="#bac8d0"),hoverinfo="skip",showlegend=False)
        for col, year, symbol, colour in [("then", then, "circle-open", COLORS["muted"]),
                                          ("now", now, "circle", COLORS["ink"])]:
            users.add_scatter(x=pairs[col], y=pairs.index, mode="markers", name=f"{col.title()} · {year}",
                marker=dict(size=14 if col=="then" else 9,symbol=symbol,color=colour,line=dict(width=2)),
                customdata=pairs[["then","now","change"]].to_numpy(),
                hovertemplate=(f"%{{y}}<br>{then}: %{{customdata[0]:,}} people<br>{now}: %{{customdata[1]:,}} people"
                               "<br>Change: %{customdata[2]:+,}<extra></extra>"))
        users.update_layout(xaxis_title="Casualties" if casualty_measure=="all" else "People killed or seriously injured",
                            yaxis=dict(categoryorder="array",categoryarray=pairs.index[::-1].tolist(),automargin=True),
                            legend=dict(orientation="h", y=1.02, yanchor="bottom"),xaxis_rangemode="tozero")
    for fig in (bars,users):
        fig.update_layout(PLOT_LAYOUT, margin=dict(l=58, r=20, t=45, b=55))
    users.update_layout(margin_t=76, dragmode=False)
    month_rows = [(name, f"{old:,}", f"{new:,}", f"{change:+,}" if change else "0")
                  for name, old, new, change in zip(MONTHS, before, after, delta)]
    user_rows = [(name, f"{old:,}", f"{new:,}", f"{change:+,}" if change else "0")
                 for name, old, new, change in pairs.itertuples()]
    period = MONTHS[month-1] if month else "full year"
    measure = "casualties" if casualty_measure == "all" else "people killed or seriously injured"
    columns = [str(then), str(now), "Change"]
    return (bars, users, table(["Month", *columns], month_rows, "View monthly collision counts"),
            table(["Road user", *columns], user_rows, f"View {measure} by road user ({period})") if user_rows
            else html.P("No casualties match these filters.", className="chart-insight", role="status"))


def compare_panel():
    return html.Div([
        html.Div([html.H3("Monthly change in collisions"),
                  dcc.Graph(id="change-months", responsive=True, style={"height":"320px","minHeight":"320px"},
                            config={"displaylogo":False}), html.Div(id="monthly-results")],
                 className="panel comparison-plot"),
        html.Div([html.Div([
                      field("comparison-month", "Map and casualty month",
                            options(dict(enumerate(MONTHS, 1)), "All months"), "all"),
                      html.Button("Clear month", id="clear-month", type="button", hidden=True,
                                  **{"aria-controls": "comparison-month"}),
                  ], className="comparison-month-controls"),
                  html.Div([html.Label("Minimum earlier-year collisions per hexagon", htmlFor="min-baseline"),
                            dcc.Input(id="min-baseline",type="number",min=0,step=1,value=0,debounce=True)])],
                 className="comparison-controls"),
        html.P("Blue shows fewer collisions, orange shows more, and pale grey shows little or no change.",
               className="help")
    ], id="compare-before", hidden=True)


def spatial_panel():
    return html.Div([
        dcc.Store(id="map-settings", data=dict(url=app.get_relative_path("/hex-data"),
                  land=app.get_asset_url("land.json"), widths=HEX_WIDTHS, extents=MAP_EXTENTS, names=NAMES,
                  colors={role: COLORS[role] for role in ("ink", "muted", "paper", "map-water")},
                  count_colors=[color for _, color in COLLISION_COUNT_SCALE],
                  change_colors=[DECREASE, "#eeeeeb", INCREASE], months=MONTHS)),
        dcc.Store(id="map-ready"),
        html.Dialog([
            html.Canvas(id="collision-map", tabIndex=0, **{"aria-label":
                        "Collision map. Arrow keys pan; plus and minus zoom. Visible map data follows the map."}),
            html.Div([html.Button(label, id=ident, title=title, **{"aria-label": title})
                      for label, ident, title in [("+", "hex-in", "Zoom in"), ("−", "hex-out", "Zoom out"),
                                                  ("⌂", "hex-home", "Fit selected district or Great Britain")]],
                     className="hex-nav"),
            html.Div([html.Button("Full screen mode", id="map-theatre", type="button",
                                 **{"aria-controls": "map-frame", "aria-pressed": "false"}),
                      html.Div(id="hex-size", className="hex-size", hidden=True,
                               title="Hexagon diameter is measured corner to opposite corner.")],
                     className="hex-toolbar"),
            html.Div([html.Div(id="hex-legend", role="status"),
                      html.Button("Retry map data", id="hex-retry", type="button", hidden=True)],
                     className="hex-legend"),
            html.Div([html.P(id="hex-tip-text"),
                      html.Button("Filter to this district", id="hex-tip-district", type="button", hidden=True)],
                     id="hex-tip", className="hex-tip", hidden=True),
            html.A("© OpenStreetMap contributors", href="https://www.openstreetmap.org/copyright",
                   className="map-credit", target="_blank", rel="noopener"),
        ], id="map-frame", open=True, className="hex-map panel", **{"aria-label": "Collision map"}),
        html.P("Tap the map for details. Open Full screen mode to pan in any direction.",
               className="map-touch-help"),
        html.Details([html.Summary("View map data"),
                      html.P(id="map-data-status", role="status"),
                      html.Div(html.Table([html.Thead(html.Tr(id="map-data-head")),
                                           html.Tbody(id="map-data-rows")], id="map-data-table"),
                               className="overflow", tabIndex=0, role="region", id="map-data-scroll",
                               **{"aria-label": "Visible map data"}),
                      html.Div([html.Button("Previous page", id="map-data-prev", type="button"),
                                html.Button("Next page", id="map-data-next", type="button")],
                               id="map-data-pages", className="map-data-pages", hidden=True)],
                     id="map-data", className="map-data")
    ], id="spatial-panel")


def options(mapping, all_label):
    return [{"label": all_label, "value": "all"}] + [
        {"label": label, "value": value} for value, label in mapping.items()]


def field(ident, label, choices, value):
    # Native selects provide platform keyboard navigation and a programmatic label.
    return html.Div([html.Label(label, htmlFor=ident),
                     dbc.Select(id=ident, options=choices, value=str(value), name=ident)])


def kpi(label, ident, note):
    return dbc.Card([html.Div(label, className="klabel"), html.Strong(id=ident),
                     html.Div(note, className="note")], className="kpi")


app = Dash(__name__, title="Road Safety Atlas", suppress_callback_exceptions=True)
server = app.server
server.add_url_rule("/hex-data", "hex_data", map_request)
CSS = ":root{" + "".join(f"--{role}:{color};" for role, color in COLORS.items()) + """
--serif:'STIX Two Text',Georgia,'Times New Roman',serif}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--paper);font:16px/1.45 'Inter',Arial,sans-serif}
main,.headinner{width:min(1510px,94%);margin:auto}main{padding-bottom:32px}
header{background:var(--masthead);color:var(--paper);border-top:4px solid var(--accent)}.headinner{display:flex;align-items:center;justify-content:space-between;gap:32px;padding:15px 0}
.brand{font-size:14px;letter-spacing:.085em;text-transform:uppercase;color:#cedae1;font-weight:600;display:flex;align-items:center;gap:8px}
.mark{width:24px;height:17px;display:inline-block;background:repeating-linear-gradient(118deg,transparent 0 4px,#dfb27c 4px 6px,transparent 6px 9px);transform:skew(-12deg)}
h1,h2,h3,p{margin:0}h1{font:normal clamp(30px,3vw,46px)/1.1 var(--serif);letter-spacing:-.05em;margin-top:3px}
header p{max-width:38ch;color:#e0e8ed;font-size:15px;text-wrap:pretty}
.filterbar{display:grid;grid-template-columns:1fr 1fr 1.15fr 1.55fr auto;align-items:end;gap:16px;padding:15px 0;border-bottom:1px solid var(--line)}
label,.klabel,.cardhead span{font-size:14px;font-weight:650;color:var(--muted)}
label{display:block;margin-bottom:3px}select,button{font:inherit;color:var(--ink);min-height:44px;border:1px solid var(--control-border);border-radius:4px;background:var(--paper);padding:5px 10px}
select{width:100%;text-overflow:ellipsis}button{cursor:pointer;background:transparent}button:hover,summary:hover{background:var(--control-hover)}
:focus-visible{outline:3px solid var(--focus)!important;outline-offset:3px}
.kpis{display:grid;grid-template-columns:.95fr 1fr 1.15fr 1.15fr;margin:15px 0 17px}
.kpi{padding:0 20px;border-left:1px solid var(--line);min-width:0}.kpi:first-child{padding-left:0;border-left:0}
.kpi strong{display:block;font:normal clamp(22px,2.4vw,36px)/1.25 var(--serif);letter-spacing:-.05em;font-variant-numeric:lining-nums tabular-nums}
.note{font-size:14px;color:var(--muted)}.kpi .note{margin-top:1px}
.tabs{display:flex;border-top:1px solid var(--line);border-bottom:1px solid var(--line);gap:7px}
.view-tab{flex:none!important;width:auto!important;font-size:15px;font-weight:650;padding:10px 20px!important;color:var(--muted)!important;background:transparent!important;border:0!important}
.view-tab[aria-selected="true"]{color:var(--paper)!important;background:var(--ink)!important}
.sectiontop{margin:20px 0 12px}
h2{font:normal clamp(25px,2.6vw,39px)/1.12 var(--serif);letter-spacing:-.04em;text-wrap:balance}
.hex-map{position:relative}.hex-nav,.hex-legend,.hex-tip,.hex-size{position:absolute;background:var(--paper);border-radius:4px;box-shadow:0 1px 5px #192c4140;z-index:2}
dialog.hex-map{width:100%;margin:0;padding:0;color:inherit}
dialog.hex-map:modal{position:fixed;inset:0;width:100%;height:100%;max-width:none;max-height:none;border:0;border-radius:0}
dialog.hex-map:modal #collision-map{height:100%;touch-action:none}
body:has(.hex-map:modal){overflow:hidden}
#map-theatre{background:var(--paper)}
.hex-toolbar{position:absolute;inset:12px 12px auto 66px;display:flex;align-items:flex-start;justify-content:space-between;flex-wrap:wrap;gap:6px;pointer-events:none}
.hex-toolbar button{pointer-events:auto}
.hex-size{position:static;padding:5px 9px;color:var(--ink);font-size:14px;font-variant-numeric:tabular-nums}
#collision-map{display:block;width:100%;height:clamp(435.6px,66.55vh,726px);background:var(--map-water);touch-action:pan-y pinch-zoom;cursor:grab}
#collision-map:active{cursor:grabbing}
.map-credit{position:absolute;bottom:0;right:0;padding:2px 6px;background:var(--paper);font-size:12px}
.hex-nav{top:12px;left:12px;display:grid}.hex-nav button{min-width:44px;font-size:20px;line-height:1}
.hex-legend{bottom:30px;left:12px;max-width:calc(100% - 24px);padding:7px 10px;font-size:14px}.hex-legend i{display:inline-block;width:80px;height:8px;margin:0 6px}
#hex-legend[data-state="error"]{color:var(--alert)}
#hex-retry{margin-top:6px}
.hex-tip{pointer-events:none;padding:8px 12px;font-size:14px;width:max-content;max-width:min(260px,100%);overflow-wrap:anywhere;z-index:3}
.hex-tip p{white-space:pre-line}
.hex-tip button{pointer-events:auto;font-size:1rem;margin-top:8px}
.help{margin:12px 0;color:var(--muted);max-width:105ch;font-size:15px}
.help:empty{display:none}
.panel{min-width:0;overflow:hidden;background:var(--paper);border:1px solid var(--line);border-radius:5px}
.cardhead{padding:14px 18px 10px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.cardhead h3{font:normal clamp(20px,1.8vw,28px)/1.2 var(--serif);letter-spacing:-.04em}
.plot{height:clamp(335px,34vw,540px);min-width:0}.panel details{margin:10px;border:0}


details{padding:9px 14px;background:var(--paper);border:1px solid var(--line);border-radius:4px}summary{cursor:pointer;font-weight:600}.overflow{overflow:auto}
.map-data{margin-top:8px}.map-data-pages{display:flex;flex-wrap:wrap;gap:6px;margin-top:8px}
.map-data-pages [aria-disabled="true"]{color:var(--muted);cursor:default}
.map-data #map-data-status{margin:8px 0}
.map-touch-help{display:none;margin-top:8px;font-size:14px;color:var(--muted)}
table{width:100%;border-collapse:collapse;font-size:14px;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:8px;border-bottom:1px solid var(--line)}
.flow-editor{padding:14px 16px;margin-bottom:12px;background:var(--paper);border:1px solid var(--line);border-radius:5px}
.chart-insight{padding:12px 16px;color:var(--ink);border-bottom:1px solid var(--line);font-size:15px}
.flow-scroll{overflow:auto}.flow-scroll .plot{min-width:780px;height:610px}
a{color:var(--link);text-underline-offset:.16em}
@media(max-width:850px){.headinner{gap:20px}.filterbar{gap:7px;grid-template-columns:1fr 1fr 1.2fr 1.4fr auto}.kpi{padding:0 10px}.plot{height:clamp(340px,60vw,490px)}}
@media(max-width:650px){main,.headinner{width:92%}.headinner{display:block;padding:13px 0}.headinner p{max-width:none;margin-top:6px}.view-tab{padding:10px 8px!important;font-size:14px}.plot{height:335px}.cardhead{padding:10px 12px}}
.headinner{display:grid;grid-template-columns:1.2fr 1fr;gap:4vw;padding:0;align-items:center}
.headinner>div{padding:24px 0}.headinner .story{max-width:56ch;margin-top:12px}
.hero-relief{margin:0;display:grid;place-items:center}
.hero-relief img{display:block;width:100%;height:clamp(225px,23vw,340px);object-fit:cover}
.headinner h1{font-size:clamp(34px,4vw,60px)}
@media(max-width:650px){.headinner{grid-template-columns:1fr;gap:0}.headinner>div{padding:15px 0}
.hero-relief img{height:auto;max-height:240px}.headinner .story{margin-top:5px}}
[hidden]{display:none!important}#two-years{display:flex;gap:8px}#two-years>div{flex:1}
.comparison-plot h3{margin:12px 16px;font:normal 24px var(--serif)}
.comparison-controls{display:flex;gap:14px 24px;flex-wrap:wrap;align-items:end;margin:15px 0}
.comparison-month-controls{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:8px;width:min(100%,18rem)}
.comparison-month-controls>div{display:contents}
.comparison-month-controls label{grid-column:1/-1}
.comparison-month-controls select{grid-column:1/-1;grid-row:2}
.comparison-month-controls:has(#clear-month:not([hidden])) select{grid-column:1}
#clear-month{padding-inline:12px;background:var(--control-fill);font-weight:600;white-space:nowrap}
#clear-month:hover,.comparison-controls .dash-input-stepper:hover:not(:disabled){background:var(--control-hover)}
#clear-month:active,.comparison-controls .dash-input-stepper:active:not(:disabled){background:var(--control-active)}
.comparison-controls .dash-input-container{
  display:grid;grid-template-columns:44px minmax(0,1fr) 44px;width:min(100%,10rem);height:auto;min-height:46px;
  padding:0;border:1px solid var(--control-border);border-radius:4px;background:var(--paper);box-shadow:none
}
.comparison-controls #min-baseline{
  grid-column:2;grid-row:1;width:100%;min-width:0;min-height:44px;padding:4px 6px;
  border:0;border-inline:1px solid var(--line);border-radius:0;text-align:center;
  color:var(--ink);font:inherit;font-variant-numeric:tabular-nums
}
.comparison-controls .dash-input-stepper{
  grid-row:1;width:44px;min-height:44px;padding:0;border:0;border-radius:4px;
  color:var(--ink);background:var(--control-fill);font-size:18px
}
.comparison-controls .dash-stepper-decrement{grid-column:1}
.comparison-controls .dash-stepper-increment{grid-column:3}
.comparison-controls .dash-input-stepper:disabled{background:var(--paper);color:var(--muted);opacity:.55;cursor:default}
.comparison-controls .dash-input-container :focus-visible{outline-offset:-3px}
.comparison-kpis{grid-template-columns:repeat(5,minmax(0,1fr))}
#compare-after{margin-top:16px}.comparison-kpis .note{font-variant-numeric:tabular-nums}
@media(max-width:850px){.comparison-kpis{grid-template-columns:repeat(2,minmax(0,1fr));row-gap:12px}.tabs{flex-wrap:wrap}.comparison-plot .cardhead{flex-wrap:wrap}}

/* Keep navigation ahead of the controls and results it changes. */
.flow-picks{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;align-items:end;gap:14px}
.flow-editor details{margin-top:8px;padding:4px 0 0;border:0}
.flow-extra{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin-top:8px}
@media(max-width:550px){.flow-picks,.flow-extra{grid-template-columns:minmax(0,1fr)}
  .flow-editor button{justify-self:start}}
.headinner{grid-template-columns:minmax(0,2fr) minmax(0,3fr);gap:clamp(16px,3vw,48px)}
.headinner h1{letter-spacing:-.04em}
.headinner .brand{font-size:12px;letter-spacing:.11em}
.tabs{margin-top:16px;border:0;border-bottom:1px solid var(--line);gap:4px}
.view-tab{border-radius:5px 5px 0 0;min-height:44px}
.view-tab[aria-selected="false"]:hover{background:var(--control-hover)!important;color:var(--ink)!important}
.view-tab[aria-selected="true"]{box-shadow:inset 0 -3px var(--accent)}
@media(max-width:500px){
  #time-graph .xaxislayer-above .xtick:nth-child(even){display:none}
}
.filterbar{grid-template-columns:minmax(178px,1fr) minmax(120px,1fr) minmax(120px,1fr) minmax(145px,1.35fr) auto;gap:12px}
.filterbar>div,#two-years>div,.flow-picks>div,.flow-extra>div{min-width:0}
.filterbar select,.filterbar button,.flow-editor button,.flow-editor .dash-dropdown-trigger{min-height:44px}
.flow-editor .dash-dropdown-trigger{font-size:1rem}
.brand-years{white-space:nowrap}
.kpis{gap:1px;background:var(--line);border:1px solid var(--line);border-radius:7px;overflow:hidden}
.kpis>.kpi{padding:10px 14px;background:var(--paper);border:0}
.kpi strong{margin:2px 0;letter-spacing:-.035em}
@media(max-width:950px){
  .filterbar{grid-template-columns:minmax(170px,1.25fr) 1fr 1fr;gap:8px 12px}
  .filterbar>div:has(#district){grid-column:span 2}
  .filterbar #reset{align-self:end;justify-self:start}
  .comparison-kpis{grid-template-columns:repeat(3,minmax(0,1fr))}
  .comparison-kpis>.kpi:last-child{grid-column:span 2}
}
@media(max-width:650px){
  .headinner{display:block;padding-bottom:0}.headinner .story{margin-top:6px}
  .hero-relief{display:none}
  .tabs{display:grid!important;grid-template-columns:1fr 1fr;gap:3px;padding:3px;background:var(--control-fill);border:0;border-radius:7px;margin-top:12px}
  .tabs .view-tab{width:100%!important;border-radius:4px;display:grid;place-items:center}
  .filterbar{grid-template-columns:repeat(2,minmax(0,1fr))}
  .filterbar>div:has(#district){grid-column:auto}
  .filterbar:has(#two-years:not([hidden])) #two-years{grid-column:1/-1}
  .filterbar #reset{grid-column:2;justify-self:stretch}
  .kpis,.comparison-kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:1px}
  .kpis>.kpi{padding:8px 10px}.kpi .note{font-size:13px}
  .comparison-user-chart{overflow:auto}
  .comparison-user-chart #change-users{min-width:450px}
  #collision-map{height:clamp(300px,60svh,540px)}
}
@media(max-width:385px){
  .filterbar>div:has(#district),.filterbar:not(:has(#two-years:not([hidden])))>div:has(#weather){grid-column:1/-1}
}
@media(pointer:coarse){
  summary{min-height:44px;padding-block:10px}
  .comparison-controls>div{min-width:0}
  .flow-editor,.comparison-controls{overflow-wrap:anywhere}
  .map-touch-help{display:block}
}
@media(max-height:500px) and (orientation:landscape){
  #collision-map{height:clamp(260px,75svh,380px)}
  dialog.hex-map:modal #collision-map{height:100%}
  .hero-relief img{height:145px}
}
"""
app.index_string = app.index_string.replace("</head>", "<style>" + CSS + "</style></head>").replace(
    "<html>", '<html lang="en">')
VIEWS = {
    "where": ("Where do collisions cluster?",
              "Darker hexagons contain more matching collisions. Zoom in to see individual collision pins."),
    "when": ("When are collisions most frequent?",
             "Read across a weekday to compare hourly counts in local time. Darker cells mean more "
             "recorded collisions. Use the table to look up exact counts and severity by hour."),
    "who": ("Who was injured, and what was involved?",
            "Each person contributes one path. For pedestrians, the middle column identifies the linked vehicle. "
            "For occupants and riders it shows a linked injured pedestrian, then the other vehicle in a two-vehicle collision, "
            "or a multiple-vehicle context. Single-vehicle cases use recorded object strikes. "
            "The last column shows each person’s injury severity. Select items in any column to filter the diagram. Select a node to trace its paths end to end."),
    "compare": ("How did reported collisions change?",
                "Choose a month or select a monthly bar to update the map and road-user counts. "
                "The summary cards compare full years."),
}


app.layout = html.Div([
    html.Header(html.Div([html.Div([html.Div([html.Span(className="mark", **{"aria-hidden": "true"}),
                                    html.Span(["Great Britain / STATS19 / ",
                                               html.Span(f"{YEARS[0]}–{YEARS[-1]}", className="brand-years")])],
                                   className="brand"),
        html.H1("Road Safety Atlas"),
        html.P("Locate collision hotspots, compare their busiest hours, then trace who was injured and what was involved.",
               className="story")]),
        html.Figure(html.Img(src=app.get_asset_url("atlas-relief.svg"), alt=""),
                    className="hero-relief", **{"aria-hidden": "true"})
        ], className="headinner")),
    html.Main([
        dcc.Store(id="active-view", data="where"),
        html.Div([html.Button(label, id=f"tab-{view}", type="button", role="tab", className="view-tab",
                              tabIndex=0 if view == "where" else -1, **{
                                  "aria-selected": str(view == "where").lower(), "aria-controls": "view",
                                  "data-view": view,
                              })
                  for view, label in zip(VIEWS, ["Where", "When", "Who & What", "Then vs Now"])],
                 id="view-tabs", className="tabs", role="tablist", **{"aria-label": "Analysis views"}),
        html.Section([
            html.Div(field("year", "Reporting year", options({str(y): str(y) for y in YEARS}, "All years"), "all"),id="one-year"),
            html.Div([field("then-year","Then",year_options(YEARS[:-1]),YEARS[0]),
                      field("now-year","Now",year_options(YEARS[1:]),YEARS[-1])],id="two-years",hidden=True),
            field("severity", "Collision severity", options(SEVERITY, "All severities"), "all"),
            field("weather", "Weather", options(WEATHER, "All weather"), "all"),
            field("district", "Local authority district",
                  options({c: district_name(c) for c in DISTRICTS},
                          "All Great Britain"), "all"),
            html.Button("Reset filters", id="reset", title="Show all years, severities, weather and districts")
        ], className="filterbar", **{"aria-label": "Global filters"}),
        html.Section([kpi("Reported collisions", "total", "Police-reported injury collisions"),
                      kpi("Serious or fatal share", "rate", "Share of selected collisions"),
                      kpi(KSI_GROUP_LABEL, "group-kpi", KSI_GROUP_NOTE),
                      kpi(BUSIEST_WINDOW_LABEL, "peak", "By reported collision count")],
                     id="ordinary-kpis", className="kpis", **{"aria-label": "Selection summary", "aria-live": "polite"}),
        html.Section(id="comparison-kpis",className="kpis comparison-kpis",hidden=True, **{"aria-live":"polite"}),
        html.Section([html.H2(id="question", className="sectiontop"), flow_editor(), compare_panel(), spatial_panel(),
                     html.Div([html.Div([html.H3("Which road users saw the largest change?"),
                          field("casualty-measure","Count",[{"label":"All casualties","value":"all"},
                                {"label":"Killed or seriously injured","value":"severe"}],"all")],className="cardhead"),
                          html.Div(dcc.Graph(id="change-users", responsive=True, style={"height": "425px"},
                                             config={"displaylogo": False, "scrollZoom": False}),
                                   className="comparison-user-chart", role="region", tabIndex=0,
                                   **{"aria-label": "Road-user comparison chart, scroll horizontally on small screens"}),
                          html.Div(id="casualty-results")],
                          id="compare-after",className="panel comparison-plot",hidden=True), dcc.Loading(html.Div(id="charts"), color=COLORS["link"]), html.P(id="help", className="help")
                     ], id="view", role="tabpanel", **{"aria-labelledby":"tab-where"}),
    ])
])


@app.callback(Output("year", "value"), Output("severity", "value"), Output("weather", "value"),
              Output("district", "value"), Input("reset", "n_clicks"), prevent_initial_call=True)
def reset_filters(_):
    return ("all",) * 4



@app.callback(*[Output(f"flow-{i}", "value") for i in ("group", "context", "outcome", "detail")],
              Output("flow-focus", "data"),
              Input("flow-reset", "n_clicks"), Input("people-graph", "clickData", allow_optional=True),
              State("flow-focus", "data"), prevent_initial_call=True)
def edit_flow(_, click, current):
    if ctx.triggered_id == "flow-reset":
        return [], [], [], DEFAULT_DETAIL, "all"
    point = next(iter((click or {}).get("points", [])), {})
    # Dash exposes scalar Sankey node fields in clickData. Links lack node depth.
    depth, label = point.get("depth"), point.get("label")
    if depth in (0, 1, 2) and isinstance(label, str):
        stage = list(FLOW_STAGES)[depth]
        key = f"{stage}:{label}"
        return (no_update,) * 4 + ("all" if current == key else key,)
    return (no_update,) * 5


def filter_key(year, severity, weather, district):
    return tuple(int(v) if v != "all" else v for v in (year, severity, weather)) + (district,)


FILTERS = [Input(i, "value") for i in ("year", "severity", "weather", "district")]

app.clientside_callback(
    ClientsideFunction(namespace="atlas", function_name="mapView"),
    Output("map-ready", "data"), Input("active-view", "data"), *FILTERS,
    Input("reset", "n_clicks"), *[Input(i,"value") for i in
        ("then-year","now-year","comparison-month","min-baseline")], State("map-settings", "data"))


@app.callback(Output("total", "children"), Output("rate", "children"),
              Output("group-kpi", "children"), Output("peak", "children"), *FILTERS)
def summary(*selection):
    key = filter_key(*selection)
    d = records(key)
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
    return (f"{len(d):,}", f"{100*d.collision_severity.isin([1, 2]).mean():.1f}%" if len(d) else "—",
            top, peak)


@app.callback(Output("question", "children"), Output("help", "children"),
              Output("spatial-panel", "hidden"), Output("flow-wrap", "hidden"), Output("charts", "children"),
              Input("active-view", "data"), *[Input(f"flow-{i}", "value") for i in ("group", "context", "outcome", "detail")],
              Input("flow-focus", "data"), *FILTERS)
def render(view, groups, contexts, outcomes, detail, focus, *selection):
    key = filter_key(*selection)
    title, caption = VIEWS[view]
    if view == "where":
        chart = None
    elif view == "when":
        chart = time_chart(key)
    elif view == "compare":
        chart = None
    else:
        chart = people_chart(key, groups, contexts, outcomes, detail, focus)
    return title, caption, view not in ("where","compare"), view != "who", chart


@app.callback(*[Output(i,"hidden") for i in ("one-year","two-years","ordinary-kpis","comparison-kpis",
                                              "compare-before","compare-after")],Input("active-view","data"))
def comparison_visibility(view):
    compare = view == "compare"
    return compare, not compare, compare, not compare, not compare, not compare


@app.callback(Output("then-year","options"), Output("now-year","options"),
              Input("then-year","value"), Input("now-year","value"))
def valid_year_choices(then, now):
    return year_options(y for y in YEARS if y < int(now)), year_options(y for y in YEARS if y > int(then))


@app.callback(Output("comparison-month","value"),Input("change-months","clickData"),
              Input("clear-month","n_clicks"),Input("reset","n_clicks"),prevent_initial_call=True)
def pick_month(click, *_):
    if ctx.triggered_id in ("reset","clear-month"):
        return "all"
    point = next(iter((click or {}).get("points",[])),{})
    return str(MONTHS.index(point["x"])+1) if point.get("x") in MONTHS else no_update


app.clientside_callback(
    """function (month) {
        const hidden = month === "all";
        if (hidden && document.activeElement?.id === "clear-month") {
            document.getElementById("comparison-month").focus();
        }
        return hidden;
    }""",
    Output("clear-month", "hidden"), Input("comparison-month", "value"),
)


@app.callback(Output("then-year","value"),Output("now-year","value"),Output("min-baseline","value"),
              Output("casualty-measure","value"),
              Input("reset","n_clicks"),prevent_initial_call=True)
def reset_comparison(_):
    return str(YEARS[0]),str(YEARS[-1]),0,"all"


@app.callback(Output("change-months","figure"),Output("change-users","figure"),
              Output("monthly-results","children"),Output("casualty-results","children"),
              Input("active-view","data"),Input("then-year","value"),Input("now-year","value"),
              Input("comparison-month","value"),Input("casualty-measure","value"),*FILTERS[1:])
def update_comparison(view, then, now, month, measure, *selection):
    if view != "compare":
        return (no_update,)*4
    return compare_plots(int(then),int(now),filter_key("all",*selection)[1:],
                         0 if month=="all" else int(month), measure)


@app.callback(Output("comparison-kpis","children"),Input("active-view","data"),Input("then-year","value"),
              Input("now-year","value"),*FILTERS[1:])
def comparison_kpis(view, then, now, *filters):
    if view != "compare":
        return no_update
    old, new = (records(filter_key(y,*filters)) for y in (then,now))
    old_k, new_k = (int(frame.collision_severity.isin([1,2]).sum()) for frame in (old,new))
    a,b = (summary(y,*filters) for y in (then,now))
    items = [("Reported collisions",a[0],b[0],change_text(len(old),len(new))),
             ("Serious or fatal collisions",f"{old_k:,}",f"{new_k:,}",change_text(old_k,new_k)),
             ("Serious or fatal share",a[1],b[1],"Share of reported collisions"),
             (KSI_GROUP_LABEL,a[2],b[2],KSI_GROUP_NOTE),
             (BUSIEST_WINDOW_LABEL,a[3],b[3],"By reported collision count")]
    return [dbc.Card([html.Div(f"{now} · {title}",className="klabel"),html.Strong(after),
                      html.Div(f"{then} · {before}",className="note"),html.Div(change,className="note")],
                     className="kpi") for title,before,after,change in items]


if __name__ == "__main__":
    app.run(debug=False)
