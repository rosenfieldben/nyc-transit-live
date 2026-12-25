"""Download and load the static GTFS for PATH (Port Authority Trans-Hudson).

The phase-13a data foundation: PATH's stops, routes, shapes, and trips loaded
into memory. PATH's schema is close to the railroads (opaque plain stop ids
with no N/S suffix), so this module is modeled on railroad_static, not on the
subway helpers in static_data. main.py's lifespan warms this in the background
and the tables become one PathGeneration (the design's 3.1) under its own key: PATH stop
ids are numeric and collide with MTA numeric ids, so they are never merged into any
shared namespace (the same system-scoped discipline as the alerts join).

The static feed is published by Trillium on behalf of the Port Authority of
New York and New Jersey (PANYNJ) and is subject to PANYNJ license terms.

PATH has no official GTFS-Realtime feed; feeds.fetch_path_trains consumes the
community bridge feed instead (13b). REALTIME TRIP IDS ARE UNSTABLE: the bridge
feed was probed live on 2026-07-05 and showed 100% id churn across upstream refreshes,
including 29 of 50 trains whose ids changed while their arrival payloads were
byte-identical. Nothing in this module or any later PATH phase may key anything
on PATH trip ids. The static trips table parsed here is used ONLY as internal
grouping input (modal shape selection, and picking the representative trip for
the 13d station order) and is never joined to realtime;
feeds.match_path_identities synthesizes train identity from stable fields
(route, direction, next stop, nearest arrival time) instead, walking this
module's build_path_station_order output for its advance matching.

The realtime bridge references PARENT station ids, so the parent stations
(location_type=1) are the marker set; the child platform to parent map exists
because stop_times.txt speaks in platform ids and build_path_station_order
(13d) must fold them up to the station level the bridge uses.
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

# Verified 2026-07-05: 200, ~1.2 MB, application/zip. The http:// variant
# redirects; use https. The module and tests never depend on the URL resolving.
# Overridable (C6), used whole.
PATH_STATIC_URL = env_seams.url(
    "PATH_STATIC_URL", "https://data.trilliumtransit.com/gtfs/path-nj-us/path-nj-us.zip"
)
PATH_STATIC_ZIP = _STATIC_DIR / "gtfs_path.zip"

# Re-download the static GTFS when the cached copy is older than this, the same
# policy as the railroads: Trillium republishes a few times a year and stop
# coordinates change rarely.
MAX_AGE_DAYS = 30

# Members the PATH load READS and cannot degrade around. stop_times.txt is on
# this list, unlike the subway's and the railroads', because for PATH it is not
# enrichment: build_path_station_order (13d) walks it to produce the station
# order the identity matcher uses for advance matching, which is how a train that
# moved between polls is recognized as the same train. The cost of listing it is
# that a pre-13d cache (published before the member existed) no longer serves as
# a fallback and is re-downloaded instead; every such cache is long past
# MAX_AGE_DAYS by now, so it would have been re-downloaded regardless.
_REQUIRED_MEMBERS = ("stops.txt", "trips.txt", "shapes.txt", "routes.txt", "stop_times.txt")


def validate_path_archive(zf: zipfile.ZipFile) -> None:
    """The first stage of validate_path_publication: the members, and the two tables
    whose emptiness is the failure (parent stations and routes). Raises
    StaticValidationError.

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
    # will produce something", not "the files exist". PATH's parent-station gate
    # is the check 13a's review grew here; it is third-audit finding 4's gate
    # under another name, and the subway is the loader that never had one.
    require_parsed(
        lambda: parse_member(zf, "stops.txt", _parse_stops)[0], "stops.txt", "parent stations"
    )
    require_parsed(lambda: parse_member(zf, "routes.txt", _parse_routes), "routes.txt", "routes")


def validate_path_publication(zf: zipfile.ZipFile) -> None:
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
    publication Trillium has served since 2025-06-06: 874 ms (median of five; 153,927
    stop_times rows), against 0.4 ms for the first stage alone. It runs off the serving
    loop (static_shared.cached_archive_is_usable), at each process start and when the
    cache is re-checked.
    """
    validate_path_archive(zf)
    _parse_open(zf, read=read_or_refuse)


async def _download_zip() -> None:
    """Stage, validate, then promote the PATH archive (see static_shared)."""
    await staged_fetch(
        PATH_STATIC_URL,
        PATH_STATIC_ZIP,
        validate_path_publication,
        key="path",
        label="PATH static GTFS",
    )


# The parsers take file-like binary streams (what ZipFile.open yields) so tests
# can inject fixture tables via io.BytesIO without touching disk or network.


def _parse_stops(raw: IO[bytes]) -> tuple[dict[str, dict], dict[str, str]]:
    """stops.txt -> (parents, child_to_parent).

    parents: stop_id -> {id, name, lat, lon} for parent stations only
    (location_type=1). The realtime bridge references parent station ids, so
    parents are the marker set; child platforms never become markers. Parent
    rows with a missing or malformed coordinate are skipped.

    child_to_parent: child stop_id -> parent stop_id for every row carrying a
    parent_station. build_path_station_order resolves stop_times' platform ids
    through it up to the station level the bridge uses; a child row needs no
    usable coordinate to be mapped.
    """
    parents: dict[str, dict] = {}
    child_to_parent: dict[str, str] = {}
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        stop_id = (row.get("stop_id") or "").strip()
        if not stop_id:
            continue
        parent = (row.get("parent_station") or "").strip()
        if parent:
            child_to_parent[stop_id] = parent
        if (row.get("location_type") or "").strip() != "1":
            continue
        try:
            lat = float(row.get("stop_lat") or "")
            lon = float(row.get("stop_lon") or "")
        except ValueError:
            continue
        parents[stop_id] = {
            "id": stop_id,
            "name": (row.get("stop_name") or "").strip() or None,
            "lat": lat,
            "lon": lon,
        }
    return parents, child_to_parent


def _parse_trips(raw: IO[bytes]) -> dict[str, dict]:
    """trips.txt -> trip_id -> {route_id, direction_id, shape_id, headsign},
    each a stripped string or None when blank. Rows with no trip_id are skipped;
    first-writer-wins on a duplicate trip_id.

    The trip_id keys here are STATIC schedule ids used only to group trips for
    the modal shape selection; they are never joined to realtime (the bridge
    feed's trip ids are unstable, see the module docstring).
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


def _parse_shapes(raw: IO[bytes]) -> dict[str, list]:
    """shapes.txt -> shape_id -> [[lat, lon], ...] ordered by shape_pt_sequence,
    coords rounded to 5 decimals (~1 m, matching the subway/railroad shape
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


def _parse_stop_times(raw: IO[bytes]) -> dict[str, list[str]]:
    """stop_times.txt -> trip_id -> stop ids ordered by stop_sequence.

    The stop ids here are CHILD PLATFORM ids (7817xx, 7947xx), NOT the parent
    station ids the realtime bridge uses; callers must resolve them through
    the child_to_parent map before joining anything realtime-facing (see
    build_path_station_order). Rows with a blank trip_id/stop_id or a
    non-integer stop_sequence are skipped; a duplicate (trip, sequence) keeps
    the first row seen, matching the first-writer-wins discipline of the
    other parsers.
    """
    raw_seqs: dict[str, dict[int, str]] = defaultdict(dict)
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        trip_id = (row.get("trip_id") or "").strip()
        stop_id = (row.get("stop_id") or "").strip()
        if not trip_id or not stop_id:
            continue
        try:
            seq = int((row.get("stop_sequence") or "").strip())
        except ValueError:
            continue
        raw_seqs[trip_id].setdefault(seq, stop_id)
    return {
        trip_id: [stop_id for _seq, stop_id in sorted(seqs.items())]
        for trip_id, seqs in raw_seqs.items()
    }


def build_path_station_order(
    trips: dict[str, dict],
    stop_times: dict[str, list[str]],
    child_to_parent: dict[str, str],
    parents: dict[str, dict] | set[str],
) -> dict[tuple[str, str | None], list[str]]:
    """Ordered PARENT-station list per (route_id, direction_id), for the 13d
    advance matcher's successor relation (feeds.match_path_identities).

    For each (route_id, direction_id) the representative trip is the one with
    the MOST stop_times rows (the full-length run; short-turn variants stop
    early), ties broken to the smallest trip_id so the pick is deterministic
    across regenerations. Every sequence entry is resolved through
    child_to_parent BEFORE the order is built: stop_times.txt lists child
    platform ids, which the realtime bridge never uses, so an unresolved
    sequence would contain zero feed-visible ids and the matcher's
    predecessor lookups would all miss. Entries with no parent mapping are
    dropped, and repeat visits keep only the first occurrence (a well-formed
    run visits each station once; several platforms of one station must not
    make the station its own predecessor).

    `parents` is the MARKER set (load_path_static's stops, or any container
    supporting `in`): a resolved parent not in it is dropped from the order.
    WHY: _parse_stops skips a location_type=1 row with a malformed coordinate
    from the marker set, but its children still populate child_to_parent, so
    without this filter a coordinate-skipped station would enter the order as
    a "phantom" the realtime feed never places a train at (the decode drops
    ids not in the marker set). The matcher would then read the phantom as a
    predecessor, never find a vanished identity there, and reset identity at
    the next real station instead of gliding through. Dropping it links the
    phantom's renderable neighbors directly, so identity carries across the
    unrenderable station. Real feeds never trip this (a golden asserts every
    child_to_parent target is a marker parent), but the parser is
    deliberately lenient about malformed rows, so the order must be too.

    Orders shorter than 2 stations are dropped: a successor relation needs at
    least one edge. A pure transform (no zip read, no network), like
    build_path_route_shapes, so the builder derives it from the tables it
    has already parsed.
    """
    best: dict[tuple[str, str | None], tuple[int, str]] = {}
    for trip_id, seq in stop_times.items():
        trip = trips.get(trip_id)
        if not trip or not trip.get("route_id"):
            continue
        key = (trip["route_id"], trip.get("direction_id"))
        rank = (-len(seq), trip_id)  # most stops wins; ties to smallest trip_id
        if key not in best or rank < (-best[key][0], best[key][1]):
            best[key] = (len(seq), trip_id)

    order: dict[tuple[str, str | None], list[str]] = {}
    for key, (_length, trip_id) in best.items():
        ordered: list[str] = []
        seen: set[str] = set()
        for stop_id in stop_times[trip_id]:
            parent = child_to_parent.get(stop_id)
            if parent and parent in parents and parent not in seen:
                ordered.append(parent)
                seen.add(parent)
        if len(ordered) >= 2:
            order[key] = ordered
    return order


def derive_path_station_routes(
    trips: dict[str, dict],
    stop_times: dict[str, list[str]],
    child_to_parent: dict[str, str],
) -> dict[str, list[str]]:
    """Pure: parent station_id -> sorted [route_id] serving it. stop_times speaks
    in child platform ids, so they fold up to parent stations through
    child_to_parent (the same fold build_path_station_order does), leaving the
    index keyed by the parent-station markers get_path_stops serves. Delegates
    the join to static_routes.fold_stop_routes after pulling route_id out of each
    trip record. No zip read: generation_from_parse calls it on the parsed tables, like
    build_path_route_shapes and build_path_station_order."""
    trip_routes = {trip_id: t.get("route_id") for trip_id, t in trips.items()}
    return fold_stop_routes(trip_routes, stop_times, child_to_parent)


def _parse_routes(raw: IO[bytes]) -> dict[str, dict]:
    """routes.txt -> route_id -> {long_name, short_name, color, text_color},
    each a stripped string or None when blank. Rows with no route_id are
    skipped; first-writer-wins on a duplicate route_id.

    Unlike the railroads (own palette), PATH's route_color/route_text_color ARE
    read: the seven PATH routes ship rider-recognizable colors and the project
    has no palette of its own for them. route_desc is deliberately NEVER read:
    the live feed carries stale 2020 Sandy-closure text on route 862.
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


def _parse_zip(zip_path: Path) -> dict:
    """Parse the PATH GTFS zip into {stops, child_to_parent, trips, shapes,
    routes, stop_times} in a single open.

    Kept lenient about routes.txt and stop_times.txt (each yields an empty table
    when absent) even though validate_path_archive now requires both. The two
    answer different questions and the split is deliberate: the validator decides
    whether to ACCEPT an archive, this decides how to read one that is already
    here, and a parser that tolerates a missing optional member stays usable by
    the tests and the fixture tooling that feed it hand-built zips."""
    with zipfile.ZipFile(zip_path) as zf:
        return _parse_open(zf)


def _parse_open(zf: zipfile.ZipFile, read=read_as_loaded) -> dict:
    """The parse itself, over an already-open archive, so validate_path_publication
    can run the REAL load against a staged file that has no cache path yet.

    `read` takes each member's read: the load's default lets a parser's error through
    to the residual arm, and the gate passes static_shared.read_or_refuse, which refuses
    it under the member's name. One sequence of reads for both (D2)."""
    present = set(zf.namelist())

    def table(member: str, parse):
        return read(lambda: parse_member(zf, member, parse), member)

    stops, child_to_parent = table("stops.txt", _parse_stops)
    trips = table("trips.txt", _parse_trips)
    shapes = table("shapes.txt", _parse_shapes)
    routes = table("routes.txt", _parse_routes) if "routes.txt" in present else {}
    stop_times = table("stop_times.txt", _parse_stop_times) if "stop_times.txt" in present else {}
    return {
        "stops": stops,
        "child_to_parent": child_to_parent,
        "trips": trips,
        "shapes": shapes,
        "routes": routes,
        "stop_times": stop_times,
    }


# A second direction's modal shape is kept only if it adds more than this
# fraction of new geometry, the same threshold and point-set test as the
# railroad and subway route lines: the reverse-direction shape shares all its
# points and collapses, while a direction that genuinely diverges survives.
_MIN_NEW_GEOMETRY = 0.05


def build_path_route_shapes(
    trips: dict[str, dict], shapes: dict[str, list], routes: dict[str, dict] | None = None
) -> list[dict]:
    """Per-route representative polylines for PATH.

    Returns [{"id": route_id, "name", "color", "text_color", "shape"}, ...]
    sorted by route id, where "shape" is the kept polylines ([[lat, lon], ...]
    lists). A pure transform over the already-parsed tables (no zip read, no
    network), which generation_from_parse calls inside the build
    (build_path_generation). name/color/text_color come from the routes table (null
    when absent); route_desc never surfaces (stale text, see _parse_routes).

    Unlike build_railroad_route_shapes (which keeps every shape variant that
    adds geometry), PATH picks the MOST COMMON shape_id per (route_id,
    direction_id) by trip count. Some PATH routes carry many shape ids (1024
    has 18, 862 has 10), but the variants are short-turn or track-work
    patterns; the modal shape is the rider-facing line, so the variants are
    dropped rather than deduped. Ties break to the smallest shape_id so the
    pick is deterministic across process restarts. The per-direction modal
    shapes then go through the same added-geometry dedup as the railroads, so
    a reverse-direction shape (same point set, opposite order) collapses to
    one polyline while a genuinely divergent direction survives.

    A route whose modal shapes are all missing or degenerate (<2 points) is
    dropped: it has no line to draw. Routes are grouped via trips.txt, never
    via realtime ids (PATH bridge trip ids are unstable, see the module
    docstring).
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
        # Longest first so the dedup keeps the fullest line, matching the
        # railroad builder's discipline (the sort is stable, so equal-length
        # directions keep their direction order).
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
class PathGeneration:
    """Everything PATH's readers read, built from one publication and assigned in one
    statement (static_generations.assign).

    `stops` are the PARENT stations, which place the trains, name the boards and are the
    markers; `routes` the drawn lines; `station_order` what the identity matcher walks to
    tell an advance from a new train (feeds.match_path_identities); `station_routes` the
    routes calling at each station. The parse they were built from is not kept (Q14).
    Frozen at the top and by convention below it, as NjtGeneration is."""

    identity: ArchiveIdentity
    stops: dict[str, dict]
    routes: list[dict]
    station_order: dict[tuple[str, str | None], list[str]]
    station_routes: dict[str, list[str]]


def generation_from_parse(data: dict, *, identity: ArchiveIdentity) -> PathGeneration:
    """PATH's generation from its parsed tables (_parse_open's dict). Pure.

    .get("stop_times"): a parse without the table (a hand-built zip) still builds, with no
    station order (advance matching degrades to same-stop only, which _log_loaded warns
    of) and an empty routes index (station popups omit their routes)."""
    stop_times = data.get("stop_times") or {}
    return PathGeneration(
        identity=identity,
        stops=data["stops"],
        routes=build_path_route_shapes(data["trips"], data["shapes"], data["routes"]),
        station_order=build_path_station_order(
            data["trips"], stop_times, data["child_to_parent"], data["stops"]
        ),
        station_routes=derive_path_station_routes(
            data["trips"], stop_times, data["child_to_parent"]
        ),
    )


def build_path_generation(path: Path, *, clock: Callable[[], float] = time.time) -> PathGeneration:
    """THE PURE BUILDER: PATH's generation from the archive at `path`, read once
    (static_shared.build_generation says what pure means here). PATH has no decorative
    member, so its identity names none degraded."""

    def read(raw: bytes) -> dict:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            data = _parse_open(zf)
        _log_loaded(data)
        return data

    return build_generation(
        "path",
        path,
        read=read,
        derive=lambda data, identity: generation_from_parse(data, identity=identity),
        clock=clock,
    )


def _log_loaded(data: dict) -> None:
    if not data["stop_times"]:
        # The member is required (so it is present) but a header-only table still
        # parses to nothing, and advance matching (13d) degrades to same-stop-only
        # until a publication carries rows again. Worth one line so an operator can
        # tell degraded matching from a code bug.
        logger.warning("PATH stop_times.txt has no usable rows; advance matching disabled")
    logger.info(
        "Loaded PATH static GTFS: %d parent stations, %d child platforms, "
        "%d trips, %d shapes, %d routes, %d trips with stop_times",
        len(data["stops"]),
        len(data["child_to_parent"]),
        len(data["trips"]),
        len(data["shapes"]),
        len(data["routes"]),
        len(data["stop_times"]),
    )


# What load_path_static is handed to build the generation with.
Build = Callable[[Path], PathGeneration]


@overload
async def load_path_static() -> dict: ...
@overload
async def load_path_static(build: Build) -> PathGeneration | None: ...
async def load_path_static(build: Build | None = None) -> dict | PathGeneration | None:
    """Ensure/refresh the PATH GTFS zip and read it.

    HANDED A `build` (build_path_generation, the warmup's), it returns the generation the
    build makes of the file, in a worker thread, or None on the failures below. With none
    it returns the parsed tables, for the tests and the fixture tooling. Both take the
    same downloads, gates and failures; a derivation that raises is raised.

    Returns {stops, child_to_parent, trips, shapes, routes, stop_times} on
    success, or {} on any failure. Lenient by design, matching load_railroad_static: a
    download or parse failure logs and yields an EMPTY result rather than
    raising, because the warmup task in main.py owns retrying. PATH is a
    single system, so the caller treats an empty result as the whole group
    failing (there is no other system to stay up for).
    """
    zip_path = PATH_STATIC_ZIP
    # FRESH NOW MEANS VALID AND RECENT (C5). 13a's empty-valid-cache re-download
    # lived here: a cache that parsed to zero parent stations was unlinked and
    # refetched, because a fresh mtime would otherwise wedge the single-system
    # PATH group on a transiently-empty upstream until MAX_AGE_DAYS. That special
    # case is now the general rule from two directions: validate_path_archive
    # refuses to promote such a publication, and cached_archive_is_valid rejects
    # one already on disk before it is parsed, so the retry re-fetches by itself.
    # THE CACHED CHECK IS THE PUBLICATION GATE (D2), so "usable" means the load will
    # read every member it opens, and a cache that rotted anywhere the load reads is
    # treated as absent and re-downloaded rather than failing every attempt.
    usable = await cached_archive_is_usable(zip_path, validate_path_publication)
    fresh = cache_is_fresh(zip_path, usable=usable, max_age_days=MAX_AGE_DAYS)
    if not fresh:
        try:
            await _download_zip()
        except Exception as exc:
            if not usable:
                logger.warning("PATH static GTFS download failed (%s); no cached copy", exc)
                return {} if build is None else None
            # Serving old while new is bad, INCLUDING past MAX_AGE_DAYS: the age
            # policy exists to pick up upstream's corrections, so it yields to
            # validity rather than dropping a working system. staged_fetch
            # recorded the reason for /api/status.
            logger.warning("PATH static GTFS re-download failed (%s); using the cached copy", exc)
    try:
        if build is not None:
            return arrived(await build_off_the_loop(build, zip_path))
        data = _parse_zip(zip_path)
    except UNREADABLE_AT_LOAD as exc:
        # THE RESIDUAL ARM, the backstop below a check that already parsed this same
        # archive with this same parse (validate_path_publication, at the cached check
        # and before any promotion). Reaching here means the bytes changed after the
        # check (rot, a torn write). Unlink is right in exactly that case: this file IS
        # the cache, nothing better sits behind it, and keeping it would wedge every
        # retry on the same bytes. The classes are the ones every loader shares
        # (static_shared.UNREADABLE_AT_LOAD, which says why OSError is not one).
        logger.warning("Cached PATH static GTFS is unparseable (%s); discarding", exc)
        zip_path.unlink(missing_ok=True)
        return {} if build is None else None
    _log_loaded(data)
    return data
