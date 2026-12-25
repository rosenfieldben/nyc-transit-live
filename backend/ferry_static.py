"""Download and load the static GTFS for NYC Ferry.

The phase-14a data foundation: NYC Ferry's stops, routes, shapes, and trips
loaded into memory. The schema is FLATTER than PATH's: stops have no
location_type and no parent_station (no child/parent split exists or is
needed), so _parse_stops returns a single stops table. Modeled on
path_static otherwise (opaque short-numeric stop ids, modal shape selection
per route and direction). main.py's lifespan warms this in the background and
the tables become one FerryGeneration (the design's 3.1) under its own key: ferry
stop ids are short numerics (e.g. 18) that collide with MTA and PATH numeric ids,
so they are never merged into any shared namespace (the same system-scoped
discipline as the alerts join).

The static feed is published by Connexionz on behalf of NYC Ferry
(agency_name "NYC Ferry", agency_url ferry.nyc).

REALTIME CONSTRAINT that shapes this static loader (14b consumes it, does not
re-parse it): NYC Ferry's realtime trip descriptors carry an EMPTY route_id,
so a realtime train's route can only be derived by joining its trip_id through
trips.txt. The parsed trips table therefore keys trip_id -> {route_id, ...},
and a golden pins that the trip -> route derivation resolves; 14b reads
route_id straight off this table rather than re-parsing trips.txt.
"""

from __future__ import annotations

import csv
import io
import logging
import time
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import IO, overload

import env_seams
from static_routes import fold_stop_routes
from static_shared import (
    UNREADABLE_AT_LOAD,
    ArchiveIdentity,
    arrived,
    build_generation,
    build_off_the_loop,
    cache_is_fresh,
    cached_archive_is_usable,
    parse_member,
    read_as_loaded,
    read_or_refuse,
    require_members,
    require_parsed,
    staged_fetch,
)

logger = logging.getLogger(__name__)

DATA_DIR = env_seams.directory("DATA_DIR", "data")
_STATIC_DIR = DATA_DIR / "gtfs_static"

# Verified 2026-07-09: the utility URL 302-REDIRECTS to the resource zip
# (~44 KB) on the same host, over https end-to-end. (An earlier note claimed
# only http:// was reachable; that was an artifact of a probe environment that
# blocked plain http, not of the server.) httpx does NOT follow redirects by
# default, so the shared transfer sets follow_redirects=True (C5 moved the flag
# into static_shared._stream_to_file, which every loader now uses); requesting the
# final resource URL directly would also work, but following keeps the loader
# honest if Connexionz moves the target.
# Overridable (C6), used whole. The simulator serves this path directly rather
# than reproducing the 302, so the redirect-following behavior stays pinned only
# by tests/test_ferry_static.py's loopback redirect server.
FERRY_STATIC_URL = env_seams.url(
    "FERRY_STATIC_URL", "https://nycferry.connexionz.net/rtt/public/utility/gtfs.aspx"
)
FERRY_STATIC_ZIP = _STATIC_DIR / "gtfs_ferry.zip"

# Re-download the static GTFS when the cached copy is older than this, the same
# policy as PATH and the railroads: the publisher republishes a few times a
# year (feed_info version dates), and stop coordinates change rarely.
MAX_AGE_DAYS = 30

# Members the ferry load READS and cannot degrade around. stop_times.txt is on
# this list, unlike the subway's and the railroads', because H5's routes-per-dock
# index is how a ROUTE-scoped ferry alert reaches a DOCK: without it a rider
# clicking a dock during a route suspension sees nothing, which is a silent wrong
# answer rather than a missing nicety.
_REQUIRED_MEMBERS = ("stops.txt", "trips.txt", "shapes.txt", "routes.txt", "stop_times.txt")


def validate_ferry_archive(zf: zipfile.ZipFile) -> None:
    """The first stage of validate_ferry_publication: the members, and the two tables
    whose emptiness is the failure (docks and routes). Raises StaticValidationError.

    It used to be the cached check on its own (the "light" validator), which left every
    other member the load reads checked for presence only; since
    claude/static-rule-siblings (D2) the cached check runs the whole publication gate,
    and this is only its cheap first half, run first so a missing member or an empty
    stops table is reported before the expensive parse.

    Deliberately STRICTER than _parse_zip, which tolerates a missing routes.txt or
    stop_times.txt at parse time. That leniency is about the parser's own tests and
    hand-built zips; this decides whether an archive may be served from at all, and
    one missing a member it should have is worth rejecting while the previous archive
    still serves.
    """
    require_members(zf, _REQUIRED_MEMBERS)
    # Nonempty through the loader's own parsers, so "validated" means "the load
    # will produce something", not "the files exist". The stops gate is the check
    # 14a's review grew here; it is third-audit finding 4's gate under another
    # name, and the subway is the loader that never had one.
    require_parsed(lambda: parse_member(zf, "stops.txt", _parse_stops), "stops.txt", "docks")
    require_parsed(lambda: parse_member(zf, "routes.txt", _parse_routes), "routes.txt", "routes")


def validate_ferry_publication(zf: zipfile.ZipFile) -> None:
    """THE GATE: a new archive must pass it before it may replace the cached one, and
    the cached one must pass it to be served (claude/static-rule-siblings, D2).

    It runs the REAL parse of every table the load reads, so "the gate passed" means
    "the load will read every member it opens". A publication with clean stops.txt
    and routes.txt but an undecodable byte in a table the first stage only checks for
    presence used to pass validation, be renamed over the last-known-good, and then be
    deleted by the residual arm: one bad publication, both archives gone. The cached
    check had the same hole from the other side until D2: it ran the first stage
    alone, so a cache that rotted in trips.txt or stop_times.txt was "usable" and
    failed every load until MAX_AGE_DAYS.

    What it costs, measured by backend/scripts/measure_static_gates.py on the
    publication of 2026-10-12: 13.3 ms (median of five), against 0.3 ms for the first
    stage alone. It runs off the serving loop (static_shared.cached_archive_is_usable),
    at each process start and when the cache is re-checked.
    """
    validate_ferry_archive(zf)
    _parse_open(zf, read=read_or_refuse)


async def _download_zip() -> None:
    """Stage, validate, then promote the NYC Ferry archive (see static_shared).

    The 302 the utility URL serves is followed by the shared transfer
    (static_shared._stream_to_file passes follow_redirects=True), where the note
    about why that is load-bearing rather than tidy now lives: an unfollowed 302
    reads as a successful EMPTY body, which is exactly the silent failure the
    staged pipeline exists to catch.
    """
    await staged_fetch(
        FERRY_STATIC_URL,
        FERRY_STATIC_ZIP,
        validate_ferry_publication,
        key="ferry",
        label="NYC Ferry static GTFS",
    )


# The parsers take file-like binary streams (what ZipFile.open yields) so tests
# can inject fixture tables via io.BytesIO without touching disk or network.


def _parse_stops(raw: IO[bytes]) -> dict[str, dict]:
    """stops.txt -> stop_id -> {id, name, lat, lon, wheelchair}.

    NYC Ferry stops are FLAT: no location_type, no parent_station, so every row
    with a usable id and coordinate is a marker (there is no parent/child split
    like PATH). wheelchair_boarding is carried through as a bool (GTFS 1 means
    accessible; blank/other means unknown) because it is display-relevant to a
    later phase. Rows with a blank stop_id or a missing/malformed coordinate
    are skipped; first-writer-wins on a duplicate stop_id.
    """
    stops: dict[str, dict] = {}
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        stop_id = (row.get("stop_id") or "").strip()
        if not stop_id or stop_id in stops:
            continue
        try:
            lat = float(row.get("stop_lat") or "")
            lon = float(row.get("stop_lon") or "")
        except ValueError:
            continue
        stops[stop_id] = {
            "id": stop_id,
            "name": (row.get("stop_name") or "").strip() or None,
            "lat": lat,
            "lon": lon,
            # Only "1" (accessible) is affirmative; blank/"0"/"2" all read as
            # "no affirmative accessibility info", which the bool captures.
            "wheelchair": (row.get("wheelchair_boarding") or "").strip() == "1",
        }
    return stops


def _parse_routes(raw: IO[bytes]) -> dict[str, dict]:
    """routes.txt -> route_id -> {long_name, short_name, color, text_color},
    each a stripped string or None when blank. Rows with no route_id are
    skipped; first-writer-wins on a duplicate route_id.

    Like PATH, NYC Ferry's route_color/route_text_color ARE read: all nine
    routes ship rider-recognizable colors and rider-facing route_long_names,
    and the project has no palette of its own for them.
    """
    routes: dict[str, dict] = {}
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


def _parse_shapes(raw: IO[bytes]) -> dict[str, list]:
    """shapes.txt -> shape_id -> [[lat, lon], ...] ordered by shape_pt_sequence,
    coords rounded to 5 decimals (~1 m, matching every other system's shape
    rounding). Rows with a blank shape_id or a malformed point are skipped."""
    raw_points: dict[str, list] = defaultdict(list)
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


def _parse_trips(raw: IO[bytes]) -> dict[str, dict]:
    """trips.txt -> trip_id -> {route_id, direction_id, shape_id, headsign},
    each a stripped string or None when blank. Rows with no trip_id are
    skipped; first-writer-wins on a duplicate trip_id.

    Two consumers: build_ferry_route_shapes groups these for the modal shape
    selection, AND (the 14a-specific reason this table is returned from
    load_ferry_static, not consumed internally only) 14b joins a realtime
    train's trip_id here to recover its route_id, because the realtime feed's
    trip descriptors carry an EMPTY route_id. So route_id per trip is the
    load-bearing field; a golden pins that the derivation resolves.
    """
    trips: dict[str, dict] = {}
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


def _parse_stop_times(raw: IO[bytes]) -> dict[str, list[str]]:
    """stop_times.txt -> trip_id -> [stop_id]. Only membership matters for the
    routes-per-station index (which stops a trip visits), so rows are collected
    unsorted. NYC Ferry stops are FLAT (no parent/child split), so these ids join
    straight to the stop markers. Rows with a blank trip_id/stop_id are skipped."""
    trip_stops: dict[str, list[str]] = defaultdict(list)
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        trip_id = (row.get("trip_id") or "").strip()
        stop_id = (row.get("stop_id") or "").strip()
        if not trip_id or not stop_id:
            continue
        trip_stops[trip_id].append(stop_id)
    return dict(trip_stops)


def derive_ferry_stop_routes(
    trips: dict[str, dict], stop_times: dict[str, list[str]]
) -> dict[str, list[str]]:
    """Pure: stop_id -> sorted [route_id] serving it. Ferry stops are flat (no
    parent/child fold), so the stop_times stop ids join directly. Delegates the
    join to static_routes.fold_stop_routes after pulling route_id out of each
    trip record. No zip read: generation_from_parse calls it on the parsed tables, like
    build_ferry_route_shapes."""
    trip_routes = {trip_id: t.get("route_id") for trip_id, t in trips.items()}
    return fold_stop_routes(trip_routes, stop_times)


def _parse_zip(zip_path: Path) -> dict:
    """Parse the NYC Ferry GTFS zip into {stops, trips, shapes, routes,
    stop_times} in a single open.

    Kept lenient about routes.txt and stop_times.txt (each yields an empty table
    when absent) even though validate_ferry_archive now requires both. The two
    answer different questions and the split is deliberate: the validator decides
    whether to ACCEPT an archive, this decides how to read one that is already
    here, and a parser that tolerates a missing optional member stays usable by
    the tests and the fixture tooling that feed it hand-built zips. (The committed
    trim carries no stop_times.txt, so the index comes up empty from the fixture;
    the live feed does carry it, verified again for C5. See the routes-per-station
    note in the H5 handoff.)"""
    with zipfile.ZipFile(zip_path) as zf:
        return _parse_open(zf)


def _parse_open(zf: zipfile.ZipFile, read=read_as_loaded) -> dict:
    """The parse itself, over an already-open archive, so validate_ferry_publication
    can run the REAL load against a staged file that has no cache path yet.

    `read` takes each member's read: the load's default lets a parser's error through
    to the residual arm, and the gate passes static_shared.read_or_refuse, which refuses
    it under the member's name. One sequence of reads for both (D2)."""
    present = set(zf.namelist())

    def table(member: str, parse):
        return read(lambda: parse_member(zf, member, parse), member)

    stops = table("stops.txt", _parse_stops)
    trips = table("trips.txt", _parse_trips)
    shapes = table("shapes.txt", _parse_shapes)
    routes = table("routes.txt", _parse_routes) if "routes.txt" in present else {}
    stop_times = table("stop_times.txt", _parse_stop_times) if "stop_times.txt" in present else {}
    return {
        "stops": stops,
        "trips": trips,
        "shapes": shapes,
        "routes": routes,
        "stop_times": stop_times,
    }


# A second direction's modal shape is kept only if it adds more than this
# fraction of new geometry, the same threshold and point-set test as PATH and
# the railroad/subway route lines: the reverse-direction shape shares all its
# points and collapses, while a direction that genuinely diverges survives.
_MIN_NEW_GEOMETRY = 0.05


def build_ferry_route_shapes(
    trips: dict[str, dict], shapes: dict[str, list], routes: dict[str, dict] | None = None
) -> list[dict]:
    """Per-route representative polylines for NYC Ferry.

    Returns [{"id": route_id, "name", "color", "text_color", "shape"}, ...]
    sorted by route id, where "shape" is the kept polylines ([[lat, lon], ...]
    lists). A pure transform over the already-parsed tables (no zip read, no
    network), which generation_from_parse calls inside the build
    (build_ferry_generation). name/color/text_color come from the routes table (null
    when absent).

    Identical modal-shape discipline to build_path_route_shapes: pick the MOST
    COMMON shape_id per (route_id, direction_id) by trip count (five NYC Ferry
    routes carry multiple shape variants per direction, East River up to 4;
    the variants are short-run or reroute patterns, so the modal shape is the
    rider-facing line). Ties break to the smallest shape_id for determinism
    across restarts. The per-direction modal shapes then go through the same
    added-geometry dedup, so a reverse-direction shape (same point set,
    opposite order) collapses to one polyline while a genuinely divergent
    direction survives.

    A route whose modal shapes are all missing or degenerate (<2 points) is
    dropped: it has no line to draw.
    """
    # (route_id -> direction_id -> shape_id -> trip count). direction_id None
    # (blank in trips.txt) is its own group rather than being folded into a
    # real direction, so a partially-tagged feed cannot skew a modal count.
    counts: dict[str, dict[str | None, Counter]] = defaultdict(lambda: defaultdict(Counter))
    for trip in trips.values():
        route_id, shape_id = trip.get("route_id"), trip.get("shape_id")
        if route_id and shape_id:
            counts[route_id][trip.get("direction_id")][shape_id] += 1

    out: list[dict] = []
    for route_id in sorted(counts):
        modal: list[list] = []
        # Sort directions (None last) so the modal list is deterministic.
        for direction in sorted(counts[route_id], key=lambda d: (d is None, d or "")):
            tally = counts[route_id][direction]
            # Highest trip count wins; ties break to the smallest shape_id.
            shape_id = min(tally, key=lambda s: (-tally[s], s))
            points = shapes.get(shape_id) or []
            if len(points) >= 2:
                modal.append(points)
        # Longest first so the dedup keeps the fullest line (the sort is stable,
        # so equal-length directions keep their direction order).
        modal.sort(key=len, reverse=True)
        kept: list[list] = []
        covered: set[tuple] = set()
        for polyline in modal:
            point_set = {tuple(p) for p in polyline}
            if len(point_set - covered) / max(len(point_set), 1) > _MIN_NEW_GEOMETRY:
                kept.append(polyline)
                covered |= point_set
        if not kept:
            continue
        info = (routes or {}).get(route_id) or {}
        out.append(
            {
                "id": route_id,
                "name": info.get("long_name") or info.get("short_name"),
                "color": info.get("color"),
                "text_color": info.get("text_color"),
                "shape": kept,
            }
        )
    return out


# ---------------------------------------------------------------------------
# The generation (Release 2, Step 4a; the design's 3.1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FerryGeneration:
    """Everything the ferry's readers read, built from one publication and assigned in one
    statement (static_generations.assign).

    `stops` are the docks (the markers and the boards' names), `routes` the drawn lines and
    `station_routes` the routes calling at each dock. `trips` and `route_records` are the
    parsed trips.txt and routes.txt, kept because the decode joins every boat and every
    departure against them, a realtime trip descriptor carrying no route of its own
    (feeds.ferry, 14b); nothing else of the parse is kept (Q14). Frozen at the top and by
    convention below it, as NjtGeneration is."""

    identity: ArchiveIdentity
    stops: dict[str, dict]
    routes: list[dict]
    station_routes: dict[str, list[str]]
    trips: dict[str, dict]
    route_records: dict[str, dict]


def generation_from_parse(data: dict, *, identity: ArchiveIdentity) -> FerryGeneration:
    """The ferry's generation from its parsed tables (_parse_open's dict). Pure.

    .get("stop_times"): the committed trim carries no such table, and without it the index
    comes up empty and dock popups omit their routes."""
    return FerryGeneration(
        identity=identity,
        stops=data["stops"],
        routes=build_ferry_route_shapes(data["trips"], data["shapes"], data["routes"]),
        station_routes=derive_ferry_stop_routes(data["trips"], data.get("stop_times") or {}),
        trips=data["trips"],
        route_records=data["routes"],
    )


def build_ferry_generation(
    path: Path, *, clock: Callable[[], float] = time.time
) -> FerryGeneration:
    """THE PURE BUILDER: the ferry's generation from the archive at `path`, read once
    (static_shared.build_generation says what pure means here). The ferry has no
    decorative member, so its identity names none degraded."""

    def read(raw: bytes) -> dict:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            data = _parse_open(zf)
        _log_loaded(data)
        return data

    return build_generation(
        "ferry",
        path,
        read=read,
        derive=lambda data, identity: generation_from_parse(data, identity=identity),
        clock=clock,
    )


def _log_loaded(data: dict) -> None:
    logger.info(
        "Loaded NYC Ferry static GTFS: %d stops, %d routes, %d shapes, %d trips",
        len(data["stops"]),
        len(data["routes"]),
        len(data["shapes"]),
        len(data["trips"]),
    )


# What load_ferry_static is handed to build the generation with.
Build = Callable[[Path], FerryGeneration]


@overload
async def load_ferry_static() -> dict: ...
@overload
async def load_ferry_static(build: Build) -> FerryGeneration | None: ...
async def load_ferry_static(build: Build | None = None) -> dict | FerryGeneration | None:
    """Ensure/refresh the NYC Ferry GTFS zip and read it.

    HANDED A `build` (build_ferry_generation, the warmup's), it returns the generation the
    build makes of the file, in a worker thread, or None on the failures below. With none
    it returns the parsed tables, for the tests and the fixture tooling. Both take the
    same downloads, gates and failures; a derivation that raises is raised.

    Returns {stops, trips, shapes, routes} on success, or {} on any failure.
    Lenient by design, matching load_path_static: a download or parse failure
    logs and yields an EMPTY result rather than raising, because the warmup
    task in main.py owns retrying. NYC Ferry is a single system, so the caller
    treats an empty result as the whole group failing.
    """
    zip_path = FERRY_STATIC_ZIP
    # FRESH NOW MEANS VALID AND RECENT (C5). The empty-valid-cache re-download
    # 13a's review hardened lived here: a cache that parsed to zero stops was
    # unlinked and refetched, because a fresh mtime would otherwise wedge the
    # single-system ferry group on a transiently-empty upstream until
    # MAX_AGE_DAYS. That special case is now the general rule from two
    # directions: validate_ferry_archive refuses to promote such a publication,
    # and cached_archive_is_valid rejects one already on disk before it is
    # parsed, so the retry re-fetches by itself.
    # THE CACHED CHECK IS THE PUBLICATION GATE (D2), so "usable" means the load will
    # read every member it opens, and a cache that rotted anywhere the load reads is
    # treated as absent and re-downloaded rather than failing every attempt.
    usable = await cached_archive_is_usable(zip_path, validate_ferry_publication)
    fresh = cache_is_fresh(zip_path, usable=usable, max_age_days=MAX_AGE_DAYS)
    if not fresh:
        try:
            await _download_zip()
        except Exception as exc:
            if not usable:
                logger.warning("NYC Ferry static GTFS download failed (%s); no cached copy", exc)
                return {} if build is None else None
            # Serving old while new is bad, INCLUDING past MAX_AGE_DAYS: the age
            # policy exists to pick up upstream's corrections, so it yields to
            # validity rather than dropping a working system. staged_fetch
            # recorded the reason for /api/status.
            logger.warning(
                "NYC Ferry static GTFS re-download failed (%s); using the cached copy", exc
            )
    try:
        if build is not None:
            return arrived(await build_off_the_loop(build, zip_path))
        data = _parse_zip(zip_path)
    except UNREADABLE_AT_LOAD as exc:
        # THE RESIDUAL ARM, the backstop below a check that already parsed this same
        # archive with this same parse (validate_ferry_publication, at the cached check
        # and before any promotion). Reaching here means the bytes changed after the
        # check (rot, a torn write). Unlink is right in exactly that case: this file IS
        # the cache, nothing better sits behind it, and keeping it would wedge every
        # retry on the same bytes. The classes are the ones every loader shares
        # (static_shared.UNREADABLE_AT_LOAD, which says why OSError is not one).
        logger.warning("Cached NYC Ferry static GTFS is unparseable (%s); discarding", exc)
        zip_path.unlink(missing_ok=True)
        return {} if build is None else None
    _log_loaded(data)
    return data
