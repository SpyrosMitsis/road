"""Spatial index, viewport aggregation, and the map data endpoint."""

import gzip
import math
from functools import lru_cache

import numpy as np
from flask import Response, abort, request
from pyproj import Transformer

from .data import (
    COLLISIONS,
    DISTRICTS,
    FILTER_COLUMNS,
    YEARS,
    apply_filters,
    filter_key,
    records,
)

# Physical hex widths by integer map zoom, in metres across parallel edges.
HEX_WIDTHS = (48000, 48000, 32000, 24000, 12000, 8000, 5000, 3000, 1600, 900, 500, 300, 150, 80, 50)
GRID_TO_LONLAT = Transformer.from_crs(27700, 4326, always_xy=True)
LONLAT_TO_GRID = Transformer.from_crs(4326, 27700, always_xy=True)
BLOCK = 24000


GRID_COORDINATES = ["location_easting_osgr", "location_northing_osgr"]
CELL_COORDINATES = ["q", "r"]
HEX_FIELDS = ["n", "fatal", "serious", "junctions", "district", "road", "lon", "lat", "ring"]
COMPARISON_FIELDS = ["before", "after"]
PIN_FIELDS = ["longitude", "latitude", "collision_severity", "road"]
EMPTY_HEX_PAYLOAD = gzip.compress(b"[]")


def spatial_index():
    columns = [
        *GRID_COORDINATES,
        "latitude",
        "longitude",
        *FILTER_COLUMNS.values(),
        "month",
        "road",
        "junction",
    ]
    frame = COLLISIONS[columns].dropna(subset=GRID_COORDINATES).reset_index(drop=True)
    for col in ("road", "district", "junction"):
        frame[col] = frame[col].astype("category")
    by_block = frame.groupby(
        [frame.location_easting_osgr // BLOCK, frame.location_northing_osgr // BLOCK], sort=False
    ).indices
    extents = frame.groupby("district", observed=True).agg(
        west=("longitude", "min"),
        east=("longitude", "max"),
        south=("latitude", "min"),
        north=("latitude", "max"),
    )
    cameras = {d: [r.west, r.south, r.east, r.north] for d, r in extents.iterrows()}
    cameras["all"] = [
        frame.longitude.min(),
        frame.latitude.min(),
        frame.longitude.max(),
        frame.latitude.max(),
    ]
    return frame, by_block, cameras


MAPPED, BLOCK_ROWS, MAP_EXTENTS = spatial_index()


def hex_indices(easting, northing, width):
    """Round fractional axial coordinates to the nearest pointy-top hex centre."""
    r = 2 * northing / (math.sqrt(3) * width)
    q = easting / width - r / 2
    s = -q - r
    iq, ir, is_ = np.rint(q), np.rint(r), np.rint(s)
    dq, dr, ds = abs(iq - q), abs(ir - r), abs(is_ - s)
    fix_q = (dq >= dr) & (dq >= ds)
    return (
        np.where(fix_q, -ir - is_, iq).astype(int),
        np.where(~fix_q & (dr >= ds), -iq - is_, ir).astype(int),
    )


def viewport_rows(key, bounds, comparison):
    west, south, east, north = bounds
    blocks = [
        rows
        for (block_x, block_y), rows in BLOCK_ROWS.items()
        if (block_x + 1) * BLOCK >= west
        and block_x * BLOCK <= east
        and (block_y + 1) * BLOCK >= south
        and block_y * BLOCK <= north
    ]
    if not blocks:
        return MAPPED.iloc[:0]
    rows = MAPPED.iloc[np.concatenate(blocks)]
    inside = rows.location_easting_osgr.between(west, east) & rows.location_northing_osgr.between(
        south, north
    )
    mask = apply_filters(rows, key, inside)
    if comparison:
        earlier, later, month = comparison
        mask &= rows.collision_year.isin([earlier, later])
        if month:
            mask &= rows.month.eq(month)
    return rows.loc[mask]


def count_cells(rows, width, comparison):
    rows = rows.copy()
    rows["q"], rows["r"] = hex_indices(
        rows.location_easting_osgr.to_numpy(), rows.location_northing_osgr.to_numpy(), width
    )
    rows["fatal"] = rows.collision_severity.eq(1)
    rows["serious"] = rows.collision_severity.eq(2)
    rows["junctions"] = rows.junction.eq("At or near junction")
    grouped = rows.groupby(CELL_COORDINATES, sort=False)
    cells = grouped.agg(
        n=("fatal", "size"),
        fatal=("fatal", "sum"),
        serious=("serious", "sum"),
        junctions=("junctions", "sum"),
    )
    if comparison:
        earlier, _, _ = comparison
        cells["before"] = (
            rows.collision_year.eq(earlier).groupby([rows.q, rows.r], sort=False).sum()
        )
        cells["after"] = cells.n - cells.before
    for field in ("district", "road"):
        frequencies = (
            rows.groupby([*CELL_COORDINATES, field], observed=True)
            .size()
            .rename("count")
            .reset_index()
        )
        # Prefer the alphabetically first label when frequencies tie.
        winners = frequencies.sort_values(
            ["count", field], ascending=[False, True]
        ).drop_duplicates(CELL_COORDINATES)
        cells = cells.join(winners.set_index(CELL_COORDINATES)[field])
    return cells.reset_index()


@lru_cache(maxsize=96)
def hex_payload(key, width, bounds, comparison=None):
    """Cache compressed viewport cells. A one-cell halo preserves complete cell counts."""
    west, south, east, north = bounds
    rows = viewport_rows(
        key, (west - width, south - width, east + width, north + width), comparison
    )
    if rows.empty:
        return EMPTY_HEX_PAYLOAD

    cells = count_cells(rows, width, comparison)
    easting = width * (cells.q + cells.r / 2)
    northing = width * math.sqrt(3) / 2 * cells.r
    visible = easting.between(west, east) & northing.between(south, north)
    cells = cells.loc[visible].copy()
    if cells.empty:
        return EMPTY_HEX_PAYLOAD

    x = easting[visible].to_numpy()
    y = northing[visible].to_numpy()
    cells["lon"], cells["lat"] = GRID_TO_LONLAT.transform(x, y)
    angles = np.radians([30, 90, 150, 210, 270, 330])
    radius = width / math.sqrt(3)
    lon, lat = GRID_TO_LONLAT.transform(
        x[:, None] + radius * np.cos(angles), y[:, None] + radius * np.sin(angles)
    )
    cells["ring"] = np.stack((lon, lat), axis=-1).round(6).tolist()
    fields = [*HEX_FIELDS, *COMPARISON_FIELDS] if comparison else HEX_FIELDS
    return compress_rows(cells[fields])


def compress_rows(frame):
    return gzip.compress(
        frame.to_json(orient="values", double_precision=6).encode(), compresslevel=2
    )


def pin_payload(key, bounds):
    west, south, east, north = bounds
    rows = records(key)
    visible = rows.longitude.between(west, east) & rows.latitude.between(south, north)
    return compress_rows(rows.loc[visible, PIN_FIELDS].reset_index())


def parse_map_query(args):
    key = filter_key(*(args[name] for name in FILTER_COLUMNS))
    district = key[-1]
    if district != "all" and district not in DISTRICTS:
        raise ValueError("Invalid district")

    comparison = None
    if "then" in args:
        earlier, later, month = (int(args[name]) for name in ("then", "now", "month"))
        if not (earlier in YEARS and later in YEARS and earlier < later and 0 <= month <= 12):
            raise ValueError("Invalid comparison period")
        comparison = earlier, later, month

    width = int(args["width"])
    if width not in (0, *HEX_WIDTHS) or (width == 0 and comparison):
        raise ValueError("Invalid hex width")

    west, south, east, north = map(float, args["bounds"].split(","))
    if not all(map(math.isfinite, (west, south, east, north))):
        raise ValueError("Invalid viewport")
    # Intersect the buffered viewport with Great Britain before projecting it.
    bounds = max(-9, west), max(49, south), min(3, east), min(62, north)
    return key, width, bounds, comparison


def buffered_grid_bounds(bounds, width):
    west, south, east, north = LONLAT_TO_GRID.transform_bounds(*bounds)
    # Snap to common bounds so small pans can reuse the cached payload.
    step = 8 * width
    return (
        math.floor(west / step) * step - width,
        math.floor(south / step) * step - width,
        math.ceil(east / step) * step + width,
        math.ceil(north / step) * step + width,
    )


def map_request():
    try:
        key, width, bounds, comparison = parse_map_query(request.args)
    except (ValueError, KeyError):
        abort(400)

    west, south, east, north = bounds
    if width == 0:
        payload = pin_payload(key, bounds)
    elif west < east and south < north:
        payload = hex_payload(key, width, buffered_grid_bounds(bounds, width), comparison)
    else:
        payload = EMPTY_HEX_PAYLOAD
    return Response(
        payload,
        mimetype="application/json",
        headers={"Content-Encoding": "gzip", "Cache-Control": "private, max-age=3600"},
    )
