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
from dash import ClientsideFunction, Dash, Input, Output, State, ctx, dcc, html, no_update
from plotly.colors import sample_colorscale

DATA = Path(__file__).resolve().parent / "data"
SOURCE = "https://www.gov.uk/government/statistical-data-sets/road-safety-open-data"
INK, MUTED, TEAL = "#172f3a", "#465d67", "#006e65"
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HOURS = [f"{h:02d}:00" for h in range(24)]
WINDOWS = [f"{h:02d}:00–{h+2:02d}:00" for h in range(0, 24, 2)]
SEVERITY = {1: "Fatal", 2: "Serious", 3: "Slight"}
WEATHER = {1: "Fine", 2: "Rain", 3: "Snow", 4: "Fine with high winds",
           5: "Rain with high winds", 6: "Snow with high winds", 7: "Fog or mist",
           8: "Other", 9: "Unknown", -1: "Unrecorded"}
ROAD_CLASS = {1: "Motorway", 2: "A(M)", 3: "A road", 4: "B road",
             5: "C road", 6: "Unclassified road", -1: "Unknown road"}
# The source supplies ONS identifiers. Retain them in every district option.
NAMES = {"E08000025": "Birmingham", "E08000035": "Leeds", "E09000033": "Westminster",
         "E09000022": "Lambeth", "E08000032": "Bradford", "E09000030": "Tower Hamlets",
         "E09000008": "Croydon", "E06000052": "Cornwall", "E08000003": "Manchester",
         "E08000012": "Liverpool", "E06000023": "Bristol", "S12000049": "Glasgow City",
         "S12000036": "City of Edinburgh", "W06000015": "Cardiff"}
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
    c["weekday"] = pd.to_datetime(c.pop("date"), format="%d/%m/%Y").dt.day_of_week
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
               "collision_year", "collision_severity", "weather_conditions", "district", "road", "junction"]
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
def hex_payload(key, width, bounds):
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
    return gzip.compress(g[fields].to_json(orient="values", double_precision=6).encode(), compresslevel=2)


EMPTY_HEX_PAYLOAD = gzip.compress(b"[]")


def map_request():
    try:
        key = filter_key(*(request.args[name] for name in ("year","severity","weather","district")))
        width = int(request.args["width"])
        west,south,east,north = map(float, request.args["bounds"].split(","))
        if width not in HEX_WIDTHS or not all(map(math.isfinite, (west,south,east,north))):
            raise ValueError
        if key[3] != "all" and key[3] not in DISTRICTS:
            raise ValueError
    except (ValueError, KeyError):
        abort(400)
    # Intersect the buffered viewport with Great Britain before projecting it.
    west, south, east, north = max(-9,west), max(49,south), min(3,east), min(62,north)
    payload = EMPTY_HEX_PAYLOAD
    if west < east and south < north:
        a,b,c,d = LONLAT_TO_GRID.transform_bounds(west,south,east,north)
        step = 8*width
        bounds = (math.floor(a/step)*step-width, math.floor(b/step)*step-width,
                  math.ceil(c/step)*step+width, math.ceil(d/step)*step+width)
        payload = hex_payload(key,width,bounds)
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
    fig.update_layout(font=dict(family="Inter, Arial, sans-serif", size=14, color=INK),
                      hoverlabel=dict(bgcolor="white", font_size=14),
                      paper_bgcolor="white", plot_bgcolor="white", autosize=True)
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
        html.Tbody([html.Tr([html.Td(v) for v in row]) for row in rows])]), className="overflow")])


def time_chart(key):
    counts, ksi, _ = breakdowns(key)
    rates = np.divide(100*ksi, counts, out=np.zeros_like(counts, dtype=float), where=counts>0)
    fig = go.Figure(go.Heatmap(z=counts, y=DAYS, x=HOURS, colorscale="Cividis",
         colorbar=dict(title="Incidents", thickness=12), xgap=2, ygap=2,
         customdata=np.stack([ksi, rates], axis=-1),
         hovertemplate="%{y} %{x}<br>%{z:,} incidents<br>%{customdata[0]:,} severe or fatal"
                       "<br>Severe & fatal rate %{customdata[1]:.1f}%<extra></extra>"))
    if not counts.sum():
        fig = empty("No incidents with a recorded time in this selection.")
    else:
        fig.update_layout(yaxis=dict(autorange="reversed"), xaxis=dict(tickangle=0, title="Hour of day · local time",tickvals=HOURS[::3],
                                     ticktext=[f"{h:02d}h" for h in range(0,24,3)]),
                          margin=dict(l=48, t=12, b=90, r=10))
    peaks = []
    for label, days in [("Weekday", counts[:5]), ("Weekend", counts[5:])]:
        by_hour = days.sum(axis=0)
        if by_hour.sum():
            winners = np.flatnonzero(by_hour == by_hour.max())
            peaks.append(f"{label} peak at {HOURS[winners[0]]} ({by_hour.max():,} incidents"
                         + (", tied" if len(winners) > 1 else "") + ")")
    return html.Div([html.P(" · ".join(peaks), className="chart-insight"),
                     graph(fig, "Incident counts by weekday and hour", "time-graph"),
                     table(["Day", *HOURS], [[day, *row] for day, row in zip(DAYS, counts)],
                           "View counts by time window")], className="panel")


@lru_cache(maxsize=12)
def casualty_paths(key):
    selected = CASUALTIES.loc[CASUALTIES.index.isin(records(key).index)]
    return selected.groupby(["group", "context", "outcome"], observed=True).size().rename("n").reset_index()


FLOW_STAGES = {"group": "Injured road user", "context": "Counterpart or context", "outcome": "Injury outcome"}
PATH_LIMITS = [5, 15, 40, 100, None]
DEFAULT_DETAIL = 2


def flow_editor():
    picks = []
    highlights = {}
    for stage, heading in FLOW_STAGES.items():
        labels = sorted(CASUALTIES[stage].unique())
        ident = f"flow-{stage}"
        picks.append(html.Div([html.Label(heading, htmlFor=ident),
                               dcc.Dropdown(labels, [], multi=True, id=ident,
                                            placeholder="All items", searchable=True)]))
        highlights.update({f"{stage}:{label}": f"{heading} · {label}" for label in labels})
    return html.Div([
        html.Div(picks, className="flow-picks"),
        html.Div([
            html.Div([html.Label("Path detail · most common first", htmlFor="flow-detail"),
                      dcc.Slider(0, 4, step=1, value=DEFAULT_DETAIL, id="flow-detail",
                                 marks={i: str(n) if n else "All" for i, n in enumerate(PATH_LIMITS)})]),
            field("flow-layout", "Node spacing", options({"compact":"Compact", "spacious":"Spacious"},
                                                        "Standard"), "all"),
            field("flow-focus", "Highlight connected paths", options(highlights, "No highlight"), "all"),
            html.Button("Reset diagram", id="flow-reset")
        ], className="flow-tuning")
    ], id="flow-wrap", className="flow-editor", hidden=True)


def people_chart(key, groups, contexts, outcomes, detail, spacing, focus):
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
        return graph(empty("No casualties match these filters and items."), "No matching casualties", "people-graph")

    paths = paths.copy()
    stage_name, _, item = (focus or "all").partition(":")
    focused = stage_name in FLOW_STAGES
    paths["highlight"] = paths[stage_name].eq(item) if focused else False
    focused_count = int(paths.loc[paths.highlight, "n"].sum())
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

    pad, height = {"compact": (7, 450), "spacious": (23, 790)}.get(spacing, (13, 610))
    fig = go.Figure(go.Sankey(
        arrangement="fixed", valueformat=",d",
        node=dict(label=labels, color=node_fill, pad=pad, thickness=14,
                  line=dict(width=.5, color="#314657"), customdata=[100*n/total for n in amounts],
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
    return html.Div([html.P(status,
                            className="chart-insight"),
                     html.Div(graph(fig, "Injured road user to collision context to injury outcome",
                                    "people-graph"), className="flow-scroll", style={"--flow-height": f"{height}px"}, tabIndex=0,
                              role="region", **{"aria-label":"Casualty flow diagram, scroll horizontally on small screens"}),
                     table([*headings, "Casualties", "Share of selection"],
                           [(r.group, r.context, r.outcome, f"{r.n:,}", f"{100*r.n/total:.1f}%")
                            for r in rows], "View displayed casualty pathways")], className="panel")


def spatial_panel():
    # Keep one map and one GPU polygon source alive across filters and tab changes.
    basemap = go.Figure(go.Scattermap(lon=[None], lat=[None], mode="markers", showlegend=False))
    basemap.update_layout(map=dict(style="open-street-map", center=dict(lon=-3,lat=55), zoom=4),
                          margin=dict(l=0,r=0,t=0,b=0), uirevision="hex-basemap")
    headers = ["Leading district", "Most frequent road", "Centre (°N, °E)", "Incidents", "Fatal", "Serious", "Danger"]
    return html.Div([
        dcc.Store(id="map-settings", data=dict(extents=MAP_EXTENTS, names=NAMES, widths=HEX_WIDTHS,
                  colors=sample_colorscale("Cividis", np.linspace(0,1,8)), url=app.get_relative_path("/hex-data"))),
        dcc.Store(id="map-ready"),
        html.Div([html.Div([html.H3(id="hex-area"), html.Span(id="hex-width")], className="cardhead"),
                  html.Div([dcc.Graph(id="flat", figure=basemap, responsive=True, className="plot",
                                      config={"displayModeBar":False, "scrollZoom":True}),
                            html.Div([html.Button("+", id="hex-in", title="Zoom in"),
                                      html.Button("−", id="hex-out", title="Zoom out")], className="hex-nav"),
                            html.Div(id="hex-legend", className="hex-legend"),
                            html.Div(id="hex-tip", className="hex-tip", hidden=True)], className="hex-map")],
                 className="panel"),
        html.P(id="hex-status", className="help", role="status"),
        html.Details([html.Summary("View the 10 highest-scoring visible hexagons"), html.Div(html.Table([
            html.Thead(html.Tr([html.Th(h,scope="col") for h in headers])), html.Tbody(id="hex-rows")]),
            className="overflow")])], id="spatial-panel")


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
CSS = """
:root{--ink:#172e43;--muted:#4e6171;--line:#cbd2d5;--paper:#f8f8f4;--accent:#954a27;--serif:'STIX Two Text',Georgia,'Times New Roman',serif}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:var(--paper);font:16px/1.45 'Inter',Arial,sans-serif}
main,.headinner{width:min(1510px,94%);margin:auto}main{padding-bottom:32px}
header{background:#152c40;color:#fff;border-top:4px solid #d59a53}.headinner{display:flex;align-items:center;justify-content:space-between;gap:32px;padding:15px 0}
.brand{font-size:14px;letter-spacing:.085em;text-transform:uppercase;color:#cedae1;font-weight:600;display:flex;align-items:center;gap:8px}
.mark{width:24px;height:17px;display:inline-block;background:repeating-linear-gradient(118deg,transparent 0 4px,#dfb27c 4px 6px,transparent 6px 9px);transform:skew(-12deg)}
h1,h2,h3,p{margin:0}h1{font:normal clamp(30px,3vw,46px)/1.1 var(--serif);letter-spacing:-.05em;margin-top:3px}
header p{max-width:38ch;color:#e0e8ed;font-size:15px;text-wrap:pretty}
.filterbar{display:grid;grid-template-columns:1fr 1fr 1.15fr 1.55fr auto;align-items:end;gap:16px;padding:15px 0;border-bottom:1px solid var(--line)}
label,.klabel,.eyebrow,.cardhead span{font-size:14px;font-weight:650;color:var(--muted)}
label{display:block;margin-bottom:3px}select,button{font:inherit;color:var(--ink);min-height:38px;border:1px solid #b8c2c7;border-radius:4px;background:white;padding:5px 10px}
select{width:100%;text-overflow:ellipsis}button{cursor:pointer;background:transparent}button:hover,summary:hover{background:#e8eef0}
:focus-visible{outline:3px solid #b15d16!important;outline-offset:3px}
.kpis{display:grid;grid-template-columns:.95fr 1fr 1.15fr 1.15fr;margin:15px 0 17px}
.kpi{padding:0 20px;border-left:1px solid var(--line);min-width:0}.kpi:first-child{padding-left:0;border-left:0}
.kpi strong{display:block;font:normal clamp(22px,2.4vw,36px)/1.25 var(--serif);letter-spacing:-.05em;font-variant-numeric:lining-nums tabular-nums}
.klabel{color:#40556a}.note,footer{font-size:14px;color:var(--muted)}.kpi .note{margin-top:1px}
.tabs{display:flex;border-top:1px solid var(--line);border-bottom:1px solid var(--line);gap:7px}
.view-tab{flex:none!important;width:auto!important;font-size:15px;font-weight:650;padding:10px 20px!important;color:var(--muted)!important;background:transparent!important;border:0!important}
.selected-tab{color:#fff!important;background:var(--ink)!important}
.sectiontop{display:flex;align-items:center;justify-content:space-between;gap:18px;margin:17px 0 12px}.eyebrow{display:none}
h2{font:normal clamp(25px,2.6vw,39px)/1.12 var(--serif);letter-spacing:-.045em}.metric{min-width:225px}.metric>div{display:flex;align-items:center;gap:10px}.metric label{white-space:nowrap;margin:0}
.hex-map{position:relative}.hex-nav,.hex-legend,.hex-tip{position:absolute;background:white;border-radius:4px;box-shadow:0 1px 5px #192c4140;z-index:2}
.hex-nav{top:12px;left:12px;display:grid}.hex-nav button{min-width:40px;font-size:20px;line-height:1}
.hex-legend{bottom:30px;left:12px;padding:7px 10px;font-size:14px}.hex-legend i{display:inline-block;width:80px;height:8px;margin:0 6px}
.hex-tip{pointer-events:none;white-space:pre-line;padding:8px 12px;font-size:14px;max-width:260px}
.help{margin:12px 0;color:var(--muted);max-width:105ch;font-size:15px}
.panel{min-width:0;overflow:hidden;background:white;border:1px solid var(--line);border-radius:5px}
.cardhead{padding:14px 18px 10px;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;align-items:baseline;gap:10px}
.cardhead h3{font:normal clamp(20px,1.8vw,28px)/1.2 var(--serif);letter-spacing:-.04em}
.cardhead span{color:var(--accent);font-weight:550}
.plot{height:clamp(335px,34vw,540px);min-width:0}.panel details{margin:10px;border:0}


details{padding:9px 14px;background:white;border:1px solid var(--line);border-radius:4px}summary{cursor:pointer;font-weight:600}.overflow{overflow:auto}
table{width:100%;border-collapse:collapse;font-size:14px}th,td{text-align:left;padding:8px;border-bottom:1px solid #d5dfde}
.flow-editor{padding:14px 16px;margin-bottom:12px;background:white;border:1px solid var(--line);border-radius:5px}.flow-picks,.flow-tuning{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:14px}.flow-tuning{grid-template-columns:minmax(200px,1.4fr) minmax(110px,.65fr) minmax(180px,1.5fr) auto;align-items:end;margin-top:12px}.flow-tuning>div:first-child{padding:0 12px 0 0}.flow-editor button{min-height:32px}@media(max-width:850px){.flow-picks,.flow-tuning{grid-template-columns:1fr 1fr}}@media(max-width:550px){.flow-picks,.flow-tuning{grid-template-columns:1fr}}.chart-insight{padding:12px 16px;color:var(--ink);border-bottom:1px solid var(--line);font-size:15px}.flow-scroll{overflow:auto}.flow-scroll .plot{min-width:780px;height:var(--flow-height,610px)}footer{margin-top:20px;border-top:1px solid var(--line);padding-top:12px}a{color:#234e70}
@media(max-width:850px){.headinner{gap:20px}.filterbar{gap:7px;grid-template-columns:1fr 1fr 1.2fr 1.4fr auto}.kpi{padding:0 10px}.plot{height:clamp(340px,60vw,490px)}}
@media(max-width:650px){main,.headinner{width:92%}.headinner{display:block;padding:13px 0}.headinner p{max-width:none;margin-top:6px}.filterbar{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px 10px}.filterbar button{grid-column:span 2;justify-self:end;min-height:32px}.kpis{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 0}.kpi:nth-child(3){padding-left:0;border:0}.tabs{gap:1px}.view-tab{padding:10px 8px!important;flex:1!important;font-size:14px}.sectiontop{align-items:flex-start;flex-direction:column;gap:8px}.metric{width:100%}.plot{height:335px}.cardhead{padding:10px 12px}.brand{font-size:14px}}
.headinner{display:grid;grid-template-columns:1.2fr 1fr;gap:4vw;padding:0;align-items:center}
.headinner>div{padding:24px 0}.headinner .story{max-width:56ch;margin-top:12px}
.hero-relief{margin:0;background:#f1f4f5;display:grid;justify-items:center;align-content:center;color:var(--ink);padding:4px 12px 8px}
.hero-relief img{width:100%;height:clamp(170px,15vw,230px);object-fit:contain;display:block}
.hero-relief figcaption{font-size:14px;color:#42586c}.headinner h1{font-size:clamp(34px,4vw,60px)}
@media(max-width:650px){.headinner{grid-template-columns:1fr;gap:0}.headinner>div{padding:15px 0}
.hero-relief{margin-bottom:10px}.hero-relief img{height:150px}.headinner .story{margin-top:5px}}
"""
app.index_string = app.index_string.replace("</head>", "<style>" + CSS + "</style></head>").replace(
    "<html>", '<html lang="en">')
VIEWS = {
    "where": ("Spatial hotspots", "Where do collisions cluster?",
              "Each hexagon groups collisions by location."),
    "when": ("Time patterns", "When are collisions most frequent?",
             "Read across a weekday to compare hourly counts in local time. Brighter cells mean more "
             "recorded collisions. Hover for the count and the percentage that were serious or fatal."),
    "who": ("Collision dynamics", "Who was injured, and what was involved?",
            "Each person contributes one path. For pedestrians, the middle column identifies the linked vehicle. "
            "For occupants and riders it shows a linked injured pedestrian, then the other vehicle in a two-vehicle collision, "
            "or a multiple-vehicle context. Single-vehicle cases use recorded object strikes. "
            "The last column shows each person’s injury severity. Select items in any column to filter the diagram. Click a node to highlight its paths end to end. Click it again to clear.")}


app.layout = html.Div([
    html.Header(html.Div([html.Div([html.Div([html.Span(className="mark", **{"aria-hidden": "true"}),
                                    f"Great Britain   /   STATS19   /   {YEARS[0]}–{YEARS[-1]}"], className="brand"),
        html.H1("Road Safety Atlas"),
        html.P("Locate collision hotspots, compare their busiest hours, then trace who was injured and what was involved.",
               className="story")]),
        html.Figure([html.Img(src=app.get_asset_url("national-collision-relief.webp"),
                         alt="Oblique relief of Great Britain with tall collision-count peaks around major cities."),
                     html.Figcaption(f"National collision relief · {YEARS[0]}–{YEARS[-1]}")], className="hero-relief")
        ], className="headinner")),
    html.Main([
        html.Section([
            field("year", "Reporting year", options({str(y): str(y) for y in YEARS}, "All years"), "all"),
            field("severity", "Collision severity", options(SEVERITY, "All severities"), "all"),
            field("weather", "Weather", options(WEATHER, "All weather"), "all"),
            field("district", "Local authority district",
                  options({c: f"{NAMES[c]} · {c}" if c in NAMES else c for c in DISTRICTS},
                          "All Great Britain"), "all"),
            html.Button("Reset filters", id="reset", title="Show all years, severities, weather and districts")
        ], className="filterbar", **{"aria-label": "Global filters"}),
        html.Section([kpi("Total incidents", "total", "Reported injury collisions"),
                      kpi("Severe & fatal rate", "rate", "Share of all selected collisions"),
                      kpi("Most vulnerable group", "group-kpi", "Highest severe casualty count¹"),
                      kpi("Peak risk window", "peak", "Most incidents in a two-hour window")],
                     className="kpis", **{"aria-label": "Selection summary", "aria-live": "polite"}),
        dcc.Tabs(id="active-view", value="where", className="tabs", mobile_breakpoint=0,
                 children=[dcc.Tab(label=label, value=t, className="view-tab",
                                   selected_className="selected-tab")
                           for t, label in zip(VIEWS, ["Where · Hotspots", "When · Timing", "Who & what · Dynamics"])]),
        html.Section([html.Div([html.Div([html.Div(id="rq", className="eyebrow"), html.H2(id="question")]),
                     html.Div(field("metric", "Map measure", [
                         {"value":"score", "label":"Severity-weighted danger"},
                         {"value":"n", "label":"Total incidents"}], "n"), id="metric-wrap", className="metric"),
                     ], className="sectiontop"), flow_editor(), spatial_panel(), dcc.Loading(html.Div(id="charts"), color="#284e69"), html.P(id="help", className="help")
                     ], id="view", **{"aria-labelledby":"question"}),
        html.Footer([html.A("STATS19 road safety open data", href=SOURCE),
                     f" · {YEARS[0]}–{YEARS[-1]} · Police-reported personal injury collisions in Great Britain. "
                     "¹ Compares pedestrians, pedal cyclists and motorcyclists by the number killed or seriously injured. Coastline: Natural Earth."])
    ])
])


@app.callback(Output("year", "value"), Output("severity", "value"), Output("weather", "value"),
              Output("district", "value"), Input("reset", "n_clicks"), prevent_initial_call=True)
def reset_filters(_):
    return ("all",) * 4



@app.callback(*[Output(f"flow-{i}", "value") for i in ("group", "context", "outcome", "detail", "layout", "focus")],
              Input("flow-reset", "n_clicks"), Input("people-graph", "clickData", allow_optional=True),
              State("flow-focus", "value"), prevent_initial_call=True)
def edit_flow(_, click, current):
    if ctx.triggered_id == "flow-reset":
        return [], [], [], DEFAULT_DETAIL, "all", "all"
    point = next(iter((click or {}).get("points", [])), {})
    # Dash exposes scalar Sankey node fields in clickData. Links lack node depth.
    depth, label = point.get("depth"), point.get("label")
    if depth in (0, 1, 2) and isinstance(label, str):
        key = f"{list(FLOW_STAGES)[depth]}:{label}"
        return (no_update,) * 5 + ("all" if current == key else key,)
    return (no_update,) * 6


def filter_key(year, severity, weather, district):
    return tuple(int(v) if v != "all" else v for v in (year, severity, weather)) + (district,)


FILTERS = [Input(i, "value") for i in ("year", "severity", "weather", "district")]


app.clientside_callback(
    ClientsideFunction(namespace="atlas", function_name="mapView"),
    Output("map-ready","data"), Output("spatial-panel","hidden"),
    Input("active-view","value"), Input("metric","value"), *FILTERS, Input("reset","n_clicks"),
    State("map-settings","data"))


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


@app.callback(Output("rq", "children"), Output("question", "children"), Output("help", "children"),
              Output("metric-wrap", "hidden"), Output("flow-wrap", "hidden"), Output("charts", "children"),
              Input("active-view", "value"), Input("metric", "value"), *[Input(f"flow-{i}", "value") for i in ("group", "context", "outcome", "detail", "layout", "focus")], *FILTERS)
def render(view, metric, groups, contexts, outcomes, detail, spacing, focus, *selection):
    key = filter_key(*selection)
    label, title, caption = VIEWS[view]
    if view == "where":
        caption = ("Brighter hexagons contain more reported collisions." if metric == "n" else
                   "Brighter hexagons have a higher mean severity. Fatal collisions count as 5, serious as 3, "
                   "and slight as 1. A single fatal collision can give a cell the maximum score.")
        chart = None
    elif view == "when":
        chart = time_chart(key)
    else:
        chart = people_chart(key, groups, contexts, outcomes, detail, spacing, focus)
    return label, title, caption, view != "where", view != "who", chart


if __name__ == "__main__":
    app.run(debug=False)
