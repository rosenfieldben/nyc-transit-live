"""Download and load the static GTFS for the MTA railroads (LIRR + Metro-North).

The Phase-2 data foundation: each system's stops, trips, shapes, and routes
loaded into memory. Railroad GTFS diverges from the subway schema (opaque plain
stop_ids with no N/S suffix, different shape_id formats), so the subway helpers in
static_data are intentionally NOT reused. main.py's lifespan warms this in the
background, and each system's tables become one RailroadGeneration (the design's 3.1),
whose stops feeds._decode_railroad_placements uses to place the position-less trains at
their next station. The trips and shapes tables feed the route-geometry builder, and the
routes table supplies the rider-facing route names on /api/railroad-routes.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import time
import zipfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import overload

import env_seams
import route_geometry
from static_routes import fold_stop_routes
from static_shared import (
    UNREADABLE_AT_LOAD,
    ArchiveIdentity,
    GenerationBuildError,
    arrived,
    build_generation,
    build_off_the_loop,
    cache_is_fresh,
    cached_archive_draws,
    cached_archive_is_usable,
    read_as_loaded,
    read_or_refuse,
    require_decoration,
    require_members,
    require_parsed,
    staged_fetch,
)

logger = logging.getLogger(__name__)

DATA_DIR = env_seams.directory("DATA_DIR", "data")
_STATIC_DIR = DATA_DIR / "gtfs_static"

# The canonical S3 URLs the MTA developer paths 301 to, verified 2026-06-22
# (both serve 200 application/zip over https; the old plain-http
# web.mta.info/developers/data/... paths redirect here). The module and tests
# never depend on either URL resolving.
# Overridable base (C6), with the per-system filenames kept as suffixes because
# they are part of the MTA's publishing scheme rather than of the host.
RAILROAD_STATIC_BASE = env_seams.url("RAILROAD_STATIC_BASE", "https://rrgtfsfeeds.s3.amazonaws.com")
RAILROAD_STATIC_URLS = {
    "LIRR": RAILROAD_STATIC_BASE + "/gtfslirr.zip",
    "MNR": RAILROAD_STATIC_BASE + "/gtfsmnr.zip",
}
RAILROAD_STATIC_ZIPS = {
    "LIRR": _STATIC_DIR / "gtfs_lirr.zip",
    "MNR": _STATIC_DIR / "gtfs_mnr.zip",
}

# Re-download a system's static GTFS when the cached copy is older than this. The
# MTA republishes it a few times a year; stop coordinates change rarely.
MAX_AGE_DAYS = 30

# Members a railroad system's load READS and cannot degrade around: stops place
# every marker and every position-less train, trips and shapes draw the route
# lines, routes name them. stop_times.txt is excluded on purpose even though the
# load reads it: it feeds only the routes-per-station index (H5, popup
# enrichment), whose absence already yields an empty index, so requiring it would
# turn a small degradation into a whole system missing from the map. It has a gate
# of its own, validate_railroad_stop_times, with the two-mode rule that goes with
# being decorative (claude/static-rule-siblings, D3; see it).
_REQUIRED_MEMBERS = ("stops.txt", "trips.txt", "shapes.txt", "routes.txt")


def validate_railroad_archive(zf: zipfile.ZipFile) -> None:
    """The first stage of validate_railroad_publication: the members, and the two tables
    whose emptiness is the failure (stops and routes). Raises StaticValidationError.

    It used to be the cached check on its own (the "light" validator), which left every
    other member the load reads checked for presence only; since
    claude/static-rule-siblings (D2) the cached check runs the whole publication gate,
    and this is only its cheap first half, run first so a missing member or an empty
    stops table is reported before the expensive parse.

    Deliberately STRICTER than _parse_system, which treats routes.txt as optional
    at parse time. That leniency is about the parser's own tests and hand-built zips;
    this decides whether an archive may be served from at all, and a publication
    missing its route names is a broken one worth rejecting while the previous archive
    still serves.
    """
    require_members(zf, _REQUIRED_MEMBERS)
    # Nonempty through the loader's own parsers, so "validated" means "the load
    # will produce something" rather than "the files exist". This is the railroad's
    # copy of third-audit finding 4's gate, the check R3 grew here first.
    require_parsed(lambda: _parse_stops(zf), "stops.txt", "stops")
    require_parsed(lambda: _parse_routes(zf), "routes.txt", "routes")


def validate_railroad_publication(zf: zipfile.ZipFile) -> None:
    """THE GATE: a new archive must pass it before it may replace the cached one, and
    the cached one must pass it to be served (claude/static-rule-siblings, D2).

    It runs the REAL parse of every table the load reads and cannot degrade around, so
    "the gate passed" means "the load will read every member it requires"; the one it
    reads and degrades around, stop_times.txt, has a gate of its own with the two-mode
    rule (validate_railroad_stop_times, D3), and the load reads it around any failure.
    A publication with clean stops.txt
    and routes.txt but, say, an undecodable byte in trips.txt used to pass the first
    stage, be renamed over the last-known-good, and then be deleted by _load_one's
    residual arm: one bad publication, both archives gone. The cached check had the
    same hole from the other side until D2: it ran the first stage alone, so a cache
    that rotted in trips.txt or shapes.txt was "usable" and failed every load until
    MAX_AGE_DAYS.

    What it costs, measured by backend/scripts/measure_static_gates.py on the
    publications of 2026-10-14 (LIRR) and 2026-10-15 (Metro-North): 599 ms and 514 ms
    (medians of five), against about 1 ms for the first stage alone. It runs off the
    serving loop (static_shared.cached_archive_is_usable), at each process start and
    when the cache is re-checked, one system per thread. With stop_times.txt in it, as
    D2 first had it, Metro-North's took 1,894 ms; that member now costs its own gate
    (validate_railroad_stop_times), at a download and at the cached check of a usable
    cache.
    """
    validate_railroad_archive(zf)
    _parse_required(zf, read=read_or_refuse)


def validate_railroad_stop_times(zf: zipfile.ZipFile) -> None:
    """Can the routes-per-station index be built from this archive? Raises
    StaticValidationError if not. DECORATIVE (claude/static-rule-siblings, D3), so
    handed to staged_fetch as `validate_when_replacing`: the subway's two-mode rule for
    its route lines, applied to the one member this loader reads and degrades around.

      - Present and unreadable, reading to no stop times, or indexing nothing, through
        the load's own reader (_parse_stop_times) and the index's own join
        (derive_railroad_stop_routes: no stop time whose trip names a route in
        trips.txt, as when its trip_ids are foreign or its route_ids blank): refused
        when a cache whose own index builds is there to keep, and otherwise (a cold
        start, which is every deploy, or a cache that is itself without an index)
        promoted with stop_times.txt named under degraded_members on /api/status, the
        system served without the index. Before D3 the publication gate parsed it
        strictly, so such a publication was refused in both modes and a cold start left
        the system off the map entirely.
      - Absent: a failure like any other, refused over an index that builds and
        degraded on a cold start (the operator's ruling of 2026-10-16, the subway's
        behaviour). D3 had degraded it in both modes, because this loader has always
        served a publication without the member; the rule it refines to is that a
        publication is promotable when nothing is lost.

    THE JOIN, not only the rows (the review of claude/static-rule-siblings): a table that
    parses and joins nothing builds an empty index as surely as a damaged one, and NJ
    Transit's geometry gate and the subway's always-gate already ask what their builders
    build.

    THE MODE IS THE CACHE'S OWN VERDICT AGAINST THIS GATE (the operator's ruling of
    2026-10-16): _load_one asks it of a usable cache at the cached check
    (static_shared.cached_archive_draws) and hands staged_fetch the answer. So a cache
    promoted without an index is no cache to keep, and a newer publication replaces it
    whether or not its own index builds; and the cache's failure is recorded under
    degraded_members at every start, including a later one over a volume that persisted.
    Before the ruling the mode was the publication gate's verdict, which does not open
    this member, so such a cache "served", an equally broken publication was refused
    over it, and the stale cache was downloaded again at every start.

    The load reads it through _read_stop_times, which degrades on any read failure, so
    a promoted archive whose member cannot be read serves every station and train
    rather than reaching the residual arm.

    It runs at a download and, since the ruling, at the cached check of a usable cache:
    58 ms on LIRR's publication of 2026-10-14 and 1,448 ms on Metro-North's of
    2026-10-15, whose stop_times.txt is 470,274 rows (measure_static_gates.py, medians
    of five, with the join), in a worker thread either way. A deploy starts cold, with
    no cache to check."""
    require_decoration(zf, "stop_times.txt")
    stop_times = read_or_refuse(lambda: _parse_stop_times(zf), "stop_times.txt")
    require_parsed(lambda: stop_times, "stop_times.txt", "stop times")
    trips = read_or_refuse(lambda: _parse_trips(zf), "trips.txt")
    require_parsed(
        lambda: derive_railroad_stop_routes(trips, stop_times),
        "stop_times.txt",
        "routes-per-station index (a stop time whose trip names a route in trips.txt)",
    )


async def _download_zip(system: str, *, cache_serves: bool | None = None) -> None:
    """Stage, validate, then promote one system's archive (see static_shared). The
    stop_times.txt gate takes the two-mode rule, whose mode is `cache_serves`: the
    loader's own verdict on this system's cache, so the two cannot disagree."""
    await staged_fetch(
        RAILROAD_STATIC_URLS[system],
        RAILROAD_STATIC_ZIPS[system],
        validate_railroad_publication,
        key=f"railroad_{system}",
        label=f"{system} static GTFS",
        validate_when_replacing=validate_railroad_stop_times,
        cache_serves=cache_serves,
    )


def _parse_stops(zf: zipfile.ZipFile) -> dict[str, dict]:
    """stops.txt -> stop_id -> {name, lat, lon}. stop_ids are opaque plain ids
    (no N/S suffix); coords are kept at full precision. Rows with a missing or
    malformed coordinate are skipped."""
    stops: dict[str, dict] = {}
    with zf.open("stops.txt") as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
        for row in reader:
            stop_id = (row.get("stop_id") or "").strip()
            if not stop_id:
                continue
            try:
                lat = float(row.get("stop_lat") or "")
                lon = float(row.get("stop_lon") or "")
            except ValueError:
                continue
            stops[stop_id] = {
                "name": (row.get("stop_name") or "").strip() or None,
                "lat": lat,
                "lon": lon,
            }
    return stops


def _parse_trips(zf: zipfile.ZipFile) -> dict[str, dict]:
    """trips.txt -> trip_id -> {route_id, direction_id, shape_id, headsign}, each
    a stripped string or None when blank. Rows with no trip_id are skipped;
    first-writer-wins on a duplicate trip_id."""
    trips: dict[str, dict] = {}
    with zf.open("trips.txt") as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
        for row in reader:
            trip_id = (row.get("trip_id") or "").strip()
            if not trip_id or trip_id in trips:
                continue
            trips[trip_id] = {
                "route_id": (row.get("route_id") or "").strip() or None,
                "direction_id": (row.get("direction_id") or "").strip() or None,
                "shape_id": (row.get("shape_id") or "").strip() or None,
                "headsign": (row.get("trip_headsign") or "").strip() or None,
            }
    return trips


def _parse_shapes(zf: zipfile.ZipFile) -> dict[str, list]:
    """shapes.txt -> shape_id -> [[lat, lon], ...] ordered by shape_pt_sequence,
    coords rounded to 5 decimals (~1 m, matching the subway/bus shape rounding).
    Rows with a blank shape_id or a malformed point are skipped."""
    raw_points: dict[str, list] = defaultdict(list)
    with zf.open("shapes.txt") as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
        for row in reader:
            shape_id = (row.get("shape_id") or "").strip()
            if not shape_id:
                continue
            try:
                # Build the point first; a malformed row must not create an empty
                # shape entry via the defaultdict before the append.
                point = (
                    int(row["shape_pt_sequence"]),
                    round(float(row["shape_pt_lat"]), 5),
                    round(float(row["shape_pt_lon"]), 5),
                )
            except (KeyError, ValueError, TypeError):
                continue  # malformed point row
            raw_points[shape_id].append(point)
    shapes: dict[str, list] = {}
    for shape_id, points in raw_points.items():
        points.sort()  # by shape_pt_sequence
        shapes[shape_id] = [[lat, lon] for (_seq, lat, lon) in points]
    return shapes


def _parse_routes(zf: zipfile.ZipFile) -> dict[str, dict]:
    """routes.txt -> route_id -> {long_name, short_name, color, text_color}, each a
    stripped string or None when blank. Rows with no route_id are skipped;
    first-writer-wins on a duplicate route_id.

    routes.txt is treated as OPTIONAL: a zip without it yields an empty table
    rather than failing the whole system load, because the names are a rider-facing
    convenience, not load-critical like stops/trips/shapes.

    THIS COMMENT USED TO SAY: "route_color is deliberately NOT read: the project
    uses its own palette rather than agency branding (see the README MTA-branding
    note), so the agency colors are unused." THE BELIEF BEHIND IT WAS THAT THESE
    TWO FEEDS DO NOT PUBLISH A COLOUR, which is why njt_static was described as the
    one railroad-ish feed that did. Both halves are wrong, and both are corrected
    on claude/railroad-route-colors rather than deleted, because the reasoning is
    what future stages will reach for again.

    WHAT THE FEEDS ACTUALLY CARRY, probed 2026-09-18 against the live archives:

        LIRR  (gtfslirr.zip)  13 routes, route_color set on all 13,
                              route_text_color set on all 13. No
                              route_short_name COLUMN at all, so short_name is
                              None for every LIRR route. Ronkonkoma (4) and
                              Greenport (13) share A626AA.
        MNR   (gtfsmnr.zip)    6 routes, route_color set on all 6,
                              route_text_color set on all 6. The New Haven family
                              (New Haven 3, New Canaan 4, Danbury 5, Waterbury 6)
                              all carry one red, EE0034; Hudson and Harlem carry
                              their own green and blue.

    AND THE BRANDING ARGUMENT DOES NOT REACH THEM. A colour an agency publishes as
    route_color in its own GTFS is feed data, read like any other column, exactly
    as the ferry's colours already are (the README says so at the NYC Ferry note
    and now at the MTA-branding note). What stays off-limits is unchanged: the
    logos, the official map and the route symbols. The subway is the one system
    whose palette is still the project's own rather than the feed's, which the map
    redesign ledger ruled deliberately (R1), and nothing here touches it.

    CARRIED VERBATIM: the value is whitespace-stripped and otherwise untouched, so
    hex arrives exactly as published (no "#" added or removed, no case folded), the
    same rule njt_static._parse_routes follows. A parser that normalises hides what
    the feed said, and two feeds normalising differently is how a colour stops
    being comparable across systems. Neither field is defaulted to a fallback
    colour: inventing one would hide a blank column.
    """
    routes: dict[str, dict] = {}
    try:
        member = zf.open("routes.txt")
    except KeyError:
        return routes  # optional member absent: no names, not a load failure
    with member as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
        for row in reader:
            route_id = (row.get("route_id") or "").strip()
            if not route_id or route_id in routes:
                continue
            routes[route_id] = {
                "long_name": (row.get("route_long_name") or "").strip() or None,
                "short_name": (row.get("route_short_name") or "").strip() or None,
                "color": (row.get("route_color") or "").strip() or None,
                "text_color": (row.get("route_text_color") or "").strip() or None,
            }
    return routes


def _parse_stop_times(zf: zipfile.ZipFile) -> dict[str, list[str]]:
    """stop_times.txt -> trip_id -> [stop_id]. Only membership matters for the
    routes-per-station index (which stops a trip visits), so rows are collected
    unsorted. Railroad stop_ids are flat (no parent/child split), so these join
    straight to the stop markers. Treated as OPTIONAL, like routes.txt: a
    repackaged zip without it yields an empty table so the system still loads
    (the index just comes up empty), rather than failing the whole load.

    THE ONE READER OF stop_times.txt: the decorative gate (validate_railroad_stop_times)
    asks it for a nonempty table, and the load reads it through _read_stop_times."""
    trip_stops: dict[str, list[str]] = defaultdict(list)
    try:
        member = zf.open("stop_times.txt")
    except KeyError:
        return {}  # optional member absent: no routes-per-station, not a failure
    with member as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
        for row in reader:
            trip_id = (row.get("trip_id") or "").strip()
            stop_id = (row.get("stop_id") or "").strip()
            if not trip_id or not stop_id:
                continue
            trip_stops[trip_id].append(stop_id)
    return dict(trip_stops)


def _read_stop_times(zf: zipfile.ZipFile, label: str = "railroad") -> dict[str, list[str]]:
    """The LOAD's read of the decorative member: _parse_stop_times, degrading to an empty
    index on any Exception, logged, never failing the system. A publication whose
    stop_times.txt cannot be read is promoted on a cold start (validate_railroad_stop_times),
    so its load must read around the member; inside the residual arm it would discard
    the archive it was just given and drop the system. Nothing is discarded here, which
    is also why the environment's faults may degrade it.

    ANY EXCEPTION, not a list, because the gate that promoted the member degraded catches
    any (static_shared.validate_archive): a class this arm missed would raise out of
    _load_one, past its residual arm, and take both railroads down through the gather
    for the cache's life (a zip64 header offset past 2**63 raises ValueError; the review
    of claude/static-rule-siblings)."""
    try:
        return _parse_stop_times(zf)
    except Exception as exc:
        logger.warning(
            "%s stop_times.txt is unreadable (%s); serving without the routes-per-station index",
            label,
            type(exc).__name__ if isinstance(exc, OSError) else exc,
        )
        return {}


def derive_railroad_stop_routes(
    trips: dict[str, dict], stop_times: dict[str, list[str]]
) -> dict[str, list[str]]:
    """Pure: stop_id -> sorted [route_id] serving it, for ONE railroad system.
    Railroad stops are flat (no parent/child fold), so the stop_times stop ids
    join directly. Delegates the join to static_routes.fold_stop_routes after
    pulling route_id out of each trip record."""
    trip_routes = {trip_id: t.get("route_id") for trip_id, t in trips.items()}
    return fold_stop_routes(trip_routes, stop_times)


def _parse_system(zip_path: Path) -> dict:
    """Parse one railroad GTFS zip into {stops, trips, shapes, routes, stop_times}
    in a single open.

    Kept lenient about routes.txt and stop_times.txt (each yields an empty table
    when absent) even though validate_railroad_archive now requires routes.txt.
    The two answer different questions and the split is deliberate: the validator
    decides whether to ACCEPT an archive, this decides how to read one that is
    already here, and a parser that tolerates a missing optional member stays
    usable by the tests that feed it hand-built zips."""
    with zipfile.ZipFile(zip_path) as zf:
        return _parse_open(zf, zip_path.stem)


def _parse_required(zf: zipfile.ZipFile, read=read_as_loaded) -> dict:
    """The parse of every member the load reads and cannot degrade around, over an
    already-open archive, so validate_railroad_publication can run the REAL load against
    a staged file that has no cache path yet.

    `read` takes each member's read: the load's default lets a parser's error through
    to the residual arm, and the gate passes static_shared.read_or_refuse, which refuses
    it under the member's name. One sequence of reads for both (D2)."""
    return {
        "stops": read(lambda: _parse_stops(zf), "stops.txt"),
        "trips": read(lambda: _parse_trips(zf), "trips.txt"),
        "shapes": read(lambda: _parse_shapes(zf), "shapes.txt"),
        "routes": read(lambda: _parse_routes(zf), "routes.txt"),
    }


def _parse_open(zf: zipfile.ZipFile, label: str = "railroad") -> dict:
    """The load's parse: the required members, then the decorative stop_times.txt,
    which degrades to an empty index rather than failing the system (D3)."""
    return {**_parse_required(zf), "stop_times": _read_stop_times(zf, label)}


def build_railroad_route_shapes(
    trips: dict[str, dict], shapes: dict[str, list], route_names: dict[str, dict] | None = None
) -> list[dict]:
    """Per-route representative polylines for one railroad system.

    Returns [{"route": route_id, "name", "color", "text_color", "polylines"}, ...]
    sorted by route_id. `name` is the rider-facing route name (long_name, else
    short_name, else null) looked up in `route_names` (the parsed routes.txt
    table); `color` and `text_color` are that table's route_color and
    route_text_color, carried verbatim (see _parse_routes). Pass the table to fill
    all three, omit it for a geometry-only build, which leaves all three null. A pure
    transform over the already-parsed tables (no zip read, no network), which
    generation_from_parse calls inside the build (build_railroad_generation).
    A route dropped here for having no usable geometry (below) also loses its
    name: it has no line to draw and no trains to place, so it is invisible either
    way (documented on the /api/railroad-routes endpoint).

    Railroad shape_ids are not route-encoded (unlike the subway A..N04R form), so
    routes are grouped via trips.txt (trip -> route_id, shape_id) rather than a
    shape_id regex. This also serves MNR, whose realtime trip_ids do not join
    trips.txt: the route line is built from the STATIC trips/shapes only, and the
    frontend associates a train with its route by route_id plus coordinate
    projection, never by the realtime trip_id.

    For each route the distinct shape_ids its trips use are collected (blank
    shape_ids skipped), polylines pulled from `shapes`, and added-geometry dedup
    keeps branch variants while collapsing shared-track and reverse-direction
    variants. Both steps are route_geometry.route_polylines, which is where that
    rule and its determinism argument now live: 15c gave it a second caller (NJ
    Transit), and a rule that decides whether a branch appears on the map is the
    last thing that should exist as two copies drifting apart.
    """
    routes: list[dict] = []
    # Drop a route with no usable geometry (deliberately unlike the subway
    # load_subway_route_shapes, which appends every route even with empty
    # polylines); a railroad route line is only emitted when it has geometry.
    # route_polylines omits such a route, so this comprehension inherits the rule.
    for route_id, kept in route_geometry.route_polylines(trips, shapes).items():
        info = (route_names or {}).get(route_id) or {}
        name = info.get("long_name") or info.get("short_name")
        # .get() rather than [] on the two colours, so a geometry-only build (no
        # route_names at all) yields None instead of raising, exactly as `name` does.
        routes.append(
            {
                "route": route_id,
                "name": name,
                "color": info.get("color"),
                "text_color": info.get("text_color"),
                "polylines": kept,
            }
        )
    return routes


# ---------------------------------------------------------------------------
# The generation (Release 2, Step 4a; the design's 3.1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RailroadGeneration:
    """Everything one railroad system's readers read, built from one publication and
    assigned in one statement (static_generations.assign). LIRR and Metro-North are two
    archives, so each has its own.

    `stops` place the trains, name the boards and are the markers; `routes` are the drawn
    lines; `station_routes` are the routes calling at each stop. The parse they were built
    from is not kept (Q14). Frozen at the top and by convention below it, as NjtGeneration
    is: the tables are plain dicts and lists that readers serve and nothing writes into."""

    identity: ArchiveIdentity
    stops: dict[str, dict]
    routes: list[dict]
    station_routes: dict[str, list[str]]


def generation_from_parse(data: dict, *, identity: ArchiveIdentity) -> RailroadGeneration:
    """One system's generation from its parsed tables (_parse_system's dict). Pure.

    .get("stop_times"): the member is decorative (validate_railroad_stop_times), so without
    it the index comes up empty and station popups omit their routes."""
    return RailroadGeneration(
        identity=identity,
        stops=data["stops"],
        routes=build_railroad_route_shapes(data["trips"], data["shapes"], data["routes"]),
        station_routes=derive_railroad_stop_routes(data["trips"], data.get("stop_times") or {}),
    )


def build_railroad_generation(
    system: str, path: Path, *, clock: Callable[[], float] = time.time
) -> RailroadGeneration:
    """THE PURE BUILDER for one system: its generation from the archive at `path`, read once
    (static_shared.build_generation says what pure means here). Raises what the parse
    raises for bytes it cannot read, and GenerationBuildError for a derivation's fault."""

    def read(raw: bytes) -> dict:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            data = _parse_open(zf, path.stem)
        _log_loaded(system, data)
        return data

    return build_generation(
        f"railroad_{system}",
        path,
        read=read,
        derive=lambda data, identity: generation_from_parse(data, identity=identity),
        decorative_gate=validate_railroad_stop_times,
        # An index that names a route is the one validate_railroad_stop_times builds and asks
        # to be there, from the same two readers.
        decorated=lambda generation: bool(generation.station_routes),
        clock=clock,
    )


def _log_loaded(system: str, data: dict) -> None:
    logger.info(
        "Loaded %s static GTFS: %d stops, %d trips, %d shapes, %d routes",
        system,
        len(data["stops"]),
        len(data["trips"]),
        len(data["shapes"]),
        len(data["routes"]),
    )


# What load_railroad_static is handed to build a system's generation with.
Build = Callable[[str, Path], RailroadGeneration]


async def _load_one(system: str, build: Build | None = None) -> dict | RailroadGeneration | None:
    """Ensure/refresh one system's zip and read it, or None when its archive fails: its
    parsed tables, or, handed a `build`, the generation it makes of the file in a worker
    thread. Both take the same downloads, gates and failures; the warmup hands one.

    Lenient by design: a failed download, or a cached archive this system cannot read,
    logs and returns None rather than raising, so one system's archive can never take
    the other down through load_railroad_static's gather. The archive's errors are
    static_shared.UNREADABLE_AT_LOAD, the residual arm every loader shares; before
    claude/static-rule-siblings this arm named four of them, and a damaged DEFLATE
    stream in a cached member (zlib.error) escaped it and failed LIRR and Metro-North
    together.

    AN ENVIRONMENT FAULT IS RAISED, NOT RETURNED AS None (the operator's ruling on
    claude/a02-publication-validation, kept here): an OSError while reading a cache
    says nothing about the archive, so the cache is kept and the attempt fails for both
    systems, and the warmup's next rung reads both caches again. Returning None for it
    would be worse, not kinder: a partial result reaches ready and the missing system is
    never retried (F06, A05), so one EMFILE would drop a system until the next deploy.
    A BUILD THAT RAISES is raised for the same reason: it says nothing about the archive
    (static_shared.GenerationBuildError), and None for it would be never retried too.
    """
    zip_path = RAILROAD_STATIC_ZIPS[system]
    # FRESH NOW MEANS VALID AND RECENT (C5). R3's invalidate-on-empty-parse lived
    # here: it raised on a clean parse yielding zero stops and unlinked the cache,
    # because a just-downloaded bad zip is fresh by mtime and every later attempt
    # would otherwise re-parse the same bad bytes forever. That special case is now
    # the general rule from two directions: validate_railroad_archive refuses to
    # promote such a publication at all, and cached_archive_is_valid rejects one
    # already on disk before it is parsed, so the retry re-fetches by itself.
    # THE CACHED CHECK IS THE PUBLICATION GATE (D2), so "usable" means the load will
    # read every member it opens, and a cache that rotted anywhere the load reads is
    # treated as absent and re-downloaded rather than failing every attempt.
    usable = await cached_archive_is_usable(zip_path, validate_railroad_publication)
    # AND ITS INDEX, against the gate that decides the two-mode rule's mode (the
    # operator's ruling of 2026-10-16): a usable cache whose stop_times.txt builds no
    # index (rotted, absent, joining nothing) is recorded degraded here, and is no cache
    # to keep against a publication that is no worse.
    indexes = usable and await cached_archive_draws(
        zip_path, validate_railroad_stop_times, key=f"railroad_{system}"
    )
    fresh = cache_is_fresh(zip_path, usable=usable, max_age_days=MAX_AGE_DAYS)
    if not fresh:
        try:
            # THE VERDICT THIS ATTEMPT ACTS ON, handed to the two-mode rule: a cache whose
            # index builds keeps it through a bad stop_times.txt, and one whose index does
            # not (or no usable cache at all) is no cache to keep, whatever a second read
            # would say.
            await _download_zip(system, cache_serves=indexes)
        except Exception as exc:
            if not usable:
                logger.warning("%s static GTFS download failed (%s); no cached copy", system, exc)
                return None
            # Serving old while new is bad, INCLUDING past MAX_AGE_DAYS: the age
            # policy exists to pick up upstream's corrections, so it yields to
            # validity rather than dropping a working system. staged_fetch recorded
            # the reason for /api/status.
            logger.warning(
                "%s static GTFS re-download failed (%s); using the cached copy", system, exc
            )
    try:
        if build is not None:
            return arrived(await build_off_the_loop(build, system, zip_path))
        data = _parse_system(zip_path)
    except UNREADABLE_AT_LOAD as exc:
        # THE RESIDUAL ARM, the backstop below a check that already parsed this same
        # archive with this same parse (validate_railroad_publication, at the cached
        # check and before any promotion). Reaching here means the bytes changed after
        # the check (rot, a torn write). Unlink is right in exactly that case: this
        # file IS the cache, nothing better sits behind it, and keeping it would wedge
        # every retry on the same bytes. The classes are the ones every loader shares
        # (static_shared.UNREADABLE_AT_LOAD); see the docstring for what is raised.
        logger.warning("Cached %s static GTFS is unparseable (%s); discarding", system, exc)
        zip_path.unlink(missing_ok=True)
        return None
    _log_loaded(system, data)
    return data


@overload
async def load_railroad_static() -> dict[str, dict | None]: ...
@overload
async def load_railroad_static(build: Build) -> dict[str, RailroadGeneration | None]: ...
async def load_railroad_static(build: Build | None = None) -> dict:
    """Load per-system static GTFS for the railroads.

    Returns {"LIRR": {stops, trips, shapes} | None, "MNR": {...} | None}, or with a
    `build` (build_railroad_generation, the warmup's) each system's generation in place
    of its tables. Each
    system is ensured/refreshed and parsed independently and leniently: a failure
    for one leaves it None without raising or affecting the other, so this never
    raises on a single-system failure even though placement consumes it. The
    systems load concurrently to keep cold-start under the healthcheck window;
    _load_one turns its own archive's failures into None, so a plain gather (no
    return_exceptions) preserves the per-system None semantics. What it raises fails the
    attempt for both systems on purpose (see _load_one): the warmup retries it with both
    caches kept.

    A DERIVATION'S RAISE (GenerationBuildError), OR A CANCELLATION (the attempt's deadline, a
    shutdown), IS RAISED ONCE THE OTHER SYSTEM'S LOAD HAS ENDED TOO: the derivations ran after
    both loads until they moved into the builds, and a load left running here would have the
    retry's build of the same archive beside its own ("Open at the build", item 45). ANY OTHER
    FAULT IS RAISED AT ONCE (the environment's OSError, a MemoryError, no thread to be had)
    and leaves the other's load to end by itself, as before Step 4a. Whichever is met first
    decides. A derivation's raise is logged before that wait, and after it what the other's
    load raised, unless a deadline has ended the wait.

    NOTE the caller now reads the AGGREGATE (warmups._warm_railroad_static, R3): a
    result where EVERY system came back unusable (None, or parsed but carrying no
    stops) counts as a failed attempt and retries, while a partial result (one
    system usable) still reaches ready. That judgment
    deliberately lives in the warmup, not here: this function's per-system None
    contract is load-bearing both for the single-failure case (the surviving
    system must still be served) and for the tests that assert it, so nothing
    about the return shape changed. Only the interpretation of an all-None result
    moved, from "ready, fully degraded, never retried" to "failed, retry".
    """
    systems = list(RAILROAD_STATIC_URLS)
    loads = [asyncio.ensure_future(_load_one(system, build)) for system in systems]
    try:
        results = await asyncio.gather(*loads)
    except (GenerationBuildError, asyncio.CancelledError) as first:
        if isinstance(first, GenerationBuildError):
            # Said here, because a deadline that ends the wait is what the attempt then raises.
            logger.warning("Railroad static build failed (%s); the attempt fails with it", first)
        else:
            # A cancellation met just as a load failed finds the gather over, and reaches
            # neither load. ONCE EACH: a second would end build_off_the_loop's own wait.
            for load in loads:
                if not load.cancelling():
                    load.cancel()
        # Cancelled while it waits, this gather cancels whatever load is still running.
        ends = await asyncio.gather(*loads, return_exceptions=True)
        for system, end in zip(systems, ends):
            if isinstance(end, Exception) and end is not first:
                logger.warning(
                    "%s static GTFS load failed too (%s: %s)", system, type(end).__name__, end
                )
        raise
    return dict(zip(systems, results))
