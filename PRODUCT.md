# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Road safety practitioners investigating local collision patterns in Great Britain. They use the atlas to identify collision clusters, see when they are busiest, understand who was injured and what was involved, and examine how recorded patterns changed over time.

## Product Purpose

Road Safety Atlas makes police-reported personal injury collisions in STATS19 explorable. A practitioner can narrow the records to a local authority district, move from a summary count to the location, timing or people involved, and compare reporting years under the same district, severity and weather filters.

## Operating Context

- **Where** maps collision counts as hexagons and reveals individual collision pins at closer zoom levels. Full screen mode expands the map and preserves the map state and filters on exit.
- **When** shows recorded collisions by weekday and hour in local time, with counts and the share that were serious or fatal.
- **Who & What** links injured road users, recorded collision context and injury outcomes. Each person contributes one path. Practitioners can filter or highlight paths to inspect a group.
- **Then vs Now** compares two reporting years. Selecting a month updates the map and road-user comparison for that month while the annual totals continue to show full years.

## Capabilities and Constraints

- Filters use reporting year, collision severity, weather and local authority district. District names are display labels for the underlying STATS19 codes.
- The source covers police-reported personal injury collisions. The atlas reports counts and shares of recorded collisions or casualties. It has no exposure denominator for rates per trip or distance travelled.
- Collision severity and injury severity are distinct. Map and time views count collisions, and the casualty flow counts people. The vulnerable road-user summary compares pedestrians, pedal cyclists and motorcyclists by the number killed or seriously injured.
- Collision context comes from linked casualty and vehicle records and may be unresolved.

## Evidence on Hand

- The bundled [collision](data/dft-road-casualty-statistics-collision-last-5-years.csv), [vehicle](data/dft-road-casualty-statistics-vehicle-last-5-years.csv) and [casualty](data/dft-road-casualty-statistics-casualty-last-5-years.csv) tables cover reporting years 2021–2025. The app derives its year range from the loaded data.
- The [district lookup](data/district-names.csv) maps STATS19 district codes to display names. [README.md](README.md) records its provenance and documents interactions.

## Product Principles

- Carry the practitioner’s district, severity and weather selections across analytical views so they can follow a local pattern through the dashboard.
- Keep the unit, time period and filter scope visible so counts and comparisons can be interpreted correctly.
- Preserve unknown and unresolved categories where the source records cannot support a more specific label.
