"""Load and filter the STATS19 collision, casualty, and vehicle tables."""

from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parents[1] / "data"


SEVERITY = {1: "Fatal", 2: "Serious", 3: "Slight"}
WEATHER = {
    1: "Fine",
    2: "Rain",
    3: "Snow",
    4: "Fine with high winds",
    5: "Rain with high winds",
    6: "Snow with high winds",
    7: "Fog or mist",
    8: "Other",
    9: "Unknown",
    -1: "Unrecorded",
}
ROAD_CLASS = {
    1: "Motorway",
    2: "A(M)",
    3: "A road",
    4: "B road",
    5: "C road",
    6: "Unclassified road",
    -1: "Unknown road",
}
NAMES = pd.read_csv(DATA / "district-names.csv", index_col="code")["name"].to_dict()
VRU = ["Pedestrians", "Pedal cyclists", "Motorcyclists"]
FILTER_COLUMNS = {
    "year": "collision_year",
    "severity": "collision_severity",
    "weather": "weather_conditions",
    "district": "district",
}


def district_name(code):
    return NAMES.get(code, code)


def read_table(kind, columns):
    file = DATA / f"dft-road-casualty-statistics-{kind}-last-5-years.csv"
    return pd.read_csv(file, usecols=columns.split(), dtype={"collision_index": str})


def link_context(casualties):
    """Attach one context per casualty using the collision and vehicle references."""
    keys = ["collision_index", "vehicle_reference"]
    vehicles = read_table(
        "vehicle",
        """collision_index vehicle_reference vehicle_type
                          hit_object_in_carriageway hit_object_off_carriageway""",
    )
    vehicle_type = vehicles.vehicle_type
    vehicles["vehicle"] = np.select(
        [
            vehicle_type.isin([8, 9]),
            vehicle_type.eq(1),
            vehicle_type.isin([2, 3, 4, 5, 23, 97]),
            vehicle_type.isin([10, 11]),
            vehicle_type.isin([19, 20, 21, 98]),
            vehicle_type.eq(33),
        ],
        [
            "Car / taxi",
            "Pedal cycle",
            "Motorcycle",
            "Bus / minibus",
            "Goods vehicle",
            "Powered transporter",
        ],
        default="Other / unknown vehicle",
    )
    groups = vehicles.groupby("collision_index", sort=False)
    vehicles["vehicles"] = groups.vehicle_reference.transform("size")
    # Within an exactly two-vehicle collision, each row's peer is the other row.
    pair = vehicles.loc[vehicles.vehicles.eq(2)]
    peers = pair.groupby("collision_index", sort=False).vehicle
    vehicles.loc[pair.index, "peer"] = peers.shift().fillna(peers.shift(-1))
    injuries = casualties.merge(vehicles, on=keys, how="left", validate="many_to_one")
    pedestrian = injuries.group.eq("Pedestrians")
    linked_pedestrian = (
        injuries[keys]
        .merge(
            injuries.loc[pedestrian, keys].drop_duplicates().assign(injured_pedestrian=True),
            on=keys,
            how="left",
            validate="many_to_one",
        )
        .injured_pedestrian.eq(True)
    )
    on_road = injuries.hit_object_in_carriageway
    off_road = injuries.hit_object_off_carriageway
    infrastructure_hit = off_road.isin([1, 2, 3, 5, 6, 7, 11]) | on_road.isin([5, 6, 7, 9, 10])
    # np.select uses the first match. Vehicle links take precedence over object strikes.
    injuries["context"] = np.select(
        [
            injuries.vehicles.isna(),
            pedestrian,
            linked_pedestrian,
            injuries.vehicles.eq(2),
            injuries.vehicles.gt(2),
            infrastructure_hit,
            off_road.gt(0) & off_road.lt(99),
            on_road.gt(0) & on_road.lt(99),
            on_road.eq(0) & off_road.eq(0),
        ],
        [
            "Unresolved",
            injuries.vehicle.fillna("Unresolved"),
            "Injured pedestrian",
            injuries.peer.fillna("Unresolved"),
            "Multiple vehicles",
            "Road infrastructure",
            "Other roadside contact",
            "Carriageway object",
            "No object recorded",
        ],
        default="Unresolved",
    )
    return injuries.set_index("collision_index")[["group", "outcome", "ksi", "context"]].astype(
        {"group": "category", "outcome": "category", "context": "category"}
    )


def load_collisions():
    collisions = read_table(
        "collision",
        """collision_index collision_year collision_severity date time
        weather_conditions local_authority_ons_district first_road_class first_road_number
        junction_detail longitude latitude location_easting_osgr location_northing_osgr""",
    )
    collisions = collisions.set_index("collision_index")
    if not collisions.index.is_unique:
        raise ValueError("Collision identifiers must be unique.")
    collisions["district"] = (
        collisions.pop("local_authority_ons_district")
        .replace("-1", "Unrecorded")
        .fillna("Unrecorded")
    )
    date = pd.to_datetime(collisions.pop("date"), format="%d/%m/%Y")
    collisions["weekday"] = date.dt.day_of_week
    collisions["month"] = date.dt.month
    collisions["hour"] = pd.to_numeric(collisions.pop("time").str[:2], errors="coerce")
    road_class, road_number = (
        collisions.pop("first_road_class"),
        collisions.pop("first_road_number"),
    )
    collisions["road"] = road_class.map(ROAD_CLASS).fillna("Unknown road")
    for code, prefix in [(1, "M"), (2, "A"), (3, "A"), (4, "B"), (5, "C")]:
        mask = road_class.eq(code) & road_number.gt(0)
        collisions.loc[mask, "road"] = (
            prefix + road_number[mask].astype(str) + ("(M)" if code == 2 else "")
        )
    junction = collisions.pop("junction_detail")
    collisions["junction"] = np.select(
        [junction.eq(0), junction.isin([13, 16, 17, 18, 19])],
        ["Away from junction", "At or near junction"],
        default="Junction unknown",
    )
    return collisions


def load_casualties():
    casualties = read_table(
        "casualty", "collision_index vehicle_reference casualty_type casualty_severity"
    )
    casualty_type = casualties.pop("casualty_type")
    casualties["group"] = np.select(
        [
            casualty_type.eq(0),
            casualty_type.eq(1),
            casualty_type.isin([2, 3, 4, 5, 23, 97]),
            casualty_type.isin([8, 9]),
            casualty_type.isin([10, 11]),
            casualty_type.isin([19, 20, 21, 98]),
            casualty_type.eq(33),
        ],
        [
            *VRU,
            "Car & taxi occupants",
            "Bus & minibus occupants",
            "Goods vehicle occupants",
            "Powered transporter users",
        ],
        default="Other / unrecorded",
    )
    casualties["outcome"] = casualties.casualty_severity.map(SEVERITY).fillna("Unknown severity")
    casualties["ksi"] = casualties.pop("casualty_severity").isin([1, 2])
    return link_context(casualties)


COLLISIONS = load_collisions()
CASUALTIES = load_casualties()
YEARS = sorted(int(y) for y in COLLISIONS.collision_year.unique())
DISTRICTS = sorted(COLLISIONS.district.unique(), key=district_name)


def apply_filters(frame, key, mask=None):
    """Apply the shared filters to either the full table or a map viewport."""
    if mask is None:
        mask = pd.Series(True, index=frame.index)
    for column, value in zip(FILTER_COLUMNS.values(), key, strict=True):
        if value != "all":
            mask &= frame[column].eq(value)
    return mask


@lru_cache(maxsize=6)
def records(key):
    return COLLISIONS.loc[apply_filters(COLLISIONS, key)]


def filter_key(year, severity, weather, district):
    return tuple(int(v) if v != "all" else v for v in (year, severity, weather)) + (district,)
