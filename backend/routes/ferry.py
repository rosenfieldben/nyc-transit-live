"""NYC Ferry endpoints: stop markers and route geometry (14a static foundation),
plus live boats and per-dock arrivals (14b realtime)."""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, HTTPException, Request, Response

import static_generations
from cache import (
    _oldest_row_observed_at,
    _require_filled_cache,
    _serve_cached,
    _static_endpoint_ready,
    _system_freshness_block,
    refuse_a_stale_board,
)
from feeds import FERRY_SYSTEM
from ferry_static import FerryGeneration
from models import FerryFeed, FerryRoute, FerryStationArrivals, FerryStop

router = APIRouter()

# NYC Ferry stop ids are short numerics (e.g. "18"); allow up to 6 digits for
# headroom. Like the other station-id regexes this is only a cheap malformed-input
# pre-filter: membership in the generation's stops is the real gate. Ferry ids live
# in their own namespace (they collide numerically with MTA and PATH ids), so this
# never mixes with those regexes.
_FERRY_STOP_ID_RE = re.compile(r"^[0-9]{1,6}$")


@router.get("/api/ferry-stops", response_model=list[FerryStop])
async def get_ferry_stops(request: Request, response: Response) -> Response | list[dict]:
    """NYC Ferry stop markers ({id, name, lat, lon, wheelchair}) from the
    static GTFS. Flat (no parent/child split like PATH), so every parsed stop
    is a marker. The held publication's, which the refresh replaces in a running
    process (Release 2, Step 4b), and it says which one
    (static_generations.serve_tables): once ready the bare URL revalidates by its
    ETag, and the URL that names the publication (?g=) keeps for an hour; 503 while
    the static GTFS is still loading; a failed (retrying) load serves [] under
    no-cache and names nothing, so an empty 200 that names no publication means "ask
    again later", never success."""
    app = request.app
    generation = static_generations.ferry(app.state)
    status = static_generations.static_status(app.state, "ferry_static_status")
    if generation is None or status != "ready":
        # Loading and failed answer as they always have, unstamped (cache.py, item 21).
        _static_endpoint_ready(status, response, "Static NYC Ferry GTFS is still loading.")
        return []
    return static_generations.serve_tables(
        request,
        response,
        endpoint="/api/ferry-stops",
        live={static_generations.FERRY: generation},
        tables=lambda held: _stops_of(held[static_generations.FERRY]),
    )


def _stops_of(generation: FerryGeneration) -> list[dict]:
    """/api/ferry-stops' payload for one generation."""
    # Merge the routes-per-station index (H5) onto each stop dict without
    # mutating the generation's stops. Empty from the committed trim (no
    # stop_times.txt); the live feed populates it. A route-scoped ferry alert
    # now reaches the DOCK via these routes, not only the boats on that route.
    return [
        {**s, "routes": generation.station_routes.get(sid, [])}
        for sid, s in generation.stops.items()
    ]


@router.get("/api/ferry-routes", response_model=list[FerryRoute])
async def get_ferry_routes(request: Request, response: Response) -> Response | list[dict]:
    """Static NYC Ferry route geometry and branding for drawing: one entry per
    route with its rider-facing name, route_color/route_text_color, and the
    modal polyline(s) as [lat, lon] point lists (variant shapes are short-run
    or reroute patterns; see build_ferry_route_shapes). Built once per
    publication, at warmup and at each one a refresh promotes, and named,
    revalidated and kept as /api/ferry-stops is. Same warming semantics too: 503
    while loading, [] under no-cache while failed. An empty list that names a
    publication is that publication's answer, as /api/path-routes says of its own."""
    app = request.app
    generation = static_generations.ferry(app.state)
    status = static_generations.static_status(app.state, "ferry_static_status")
    if generation is None or status != "ready":
        # Loading and failed answer as they always have, unstamped (cache.py, item 21).
        _static_endpoint_ready(status, response, "Static NYC Ferry GTFS is still loading.")
        return []
    return static_generations.serve_tables(
        request,
        response,
        endpoint="/api/ferry-routes",
        live={static_generations.FERRY: generation},
        tables=lambda held: held[static_generations.FERRY].routes,
    )


@router.get("/api/ferry", response_model=FerryFeed)
async def get_ferry(request: Request, response: Response) -> dict:
    """Cached live NYC Ferry boats from the VehiclePositions feed: {fetched_at,
    feed_timestamp, served_at, boats}. Each boat carries its real GPS position, hull label,
    trip_id, route_id (from the static trip -> route join, null on a miss), speed,
    current_status, and updated_at; bearing is omitted (the feed reports only
    0.0).

    An empty boats list is a VALID served state (overnight the boats go home), not
    a warming 503: a successful poll that decoded zero boats fills the cache with
    [], which serves normally. 503 only until the FIRST successful poll fills the
    cache. The envelope key is `boats` via _serve_cached's data_key, so the
    warming / never-filled contract stays shared with the other feed endpoints.
    served_at is stamped per response (see THE THREE TIMESTAMPS in cache.py), and
    static_generations names the schedule these boats' trips were joined to."""
    body = _serve_cached(request.app, "ferry", response, data_key="boats")
    body["static_generations"] = static_generations.rows_stamps(
        request.app.state, "/api/ferry", static_generations.FERRY
    )
    return body


@router.get("/api/ferry-arrivals/{stop_id}", response_model=FerryStationArrivals)
async def get_ferry_arrivals(request: Request, stop_id: str) -> dict:
    """Upcoming boats at a NYC Ferry dock, grouped by route, from the in-memory
    index refreshed each ferry poll.

    Modeled on /api/path-arrivals (single system, no direction segment). Bucket
    keys are route long names (the feed carries no direction_id, and route reads
    better at a multi-route dock), present only when populated; an empty {} means
    nothing upcoming, and a join-missed trip lands in a "Ferry" residual bucket.
    Rows carry route_id, trip_id, arrival, and departure (docks report both as a
    dwell). 503 while the ferry cache has never filled (consistent with the other
    arrivals endpoints); then 409 where the request names the stamp of a schedule
    other than the one this board is answered from (cache.refuse_a_stale_board); then
    404 for a malformed or unknown stop id (regex plus membership in the static ferry
    stops)."""
    app = request.app
    entry = app.state.feed_cache["ferry"]
    _require_filled_cache(entry)
    # The rows' own generation names them, never the newest (3.1's live-state rule), unless
    # only the newest names the station, whose board then serves none of those rows (items 70
    # and 76, static_generations.answered_from).
    board = static_generations.ferry_board(app.state, stop_id)
    named = static_generations.board_stamps(
        app.state, "/api/ferry-arrivals", static_generations.FERRY, board
    )
    refuse_a_stale_board(request, named)
    generation = board.generation
    stops = generation.stops if generation is not None else {}
    if not _FERRY_STOP_ID_RE.match(stop_id) or stop_id not in stops:
        raise HTTPException(status_code=404, detail=f"Unknown NYC Ferry stop {stop_id}.")
    rows = board.of(getattr(app.state, "ferry_arrivals", None)).get(stop_id, {})
    return {
        "fetched_at": entry["fetched_at"],
        # FROM THE ROWS, AND THE ROWS CARRY THE TRIPUPDATES HEADER. The envelope's
        # feed_timestamp is the VehiclePositions header: it dates the BOATS, and a
        # dock prediction aged against it would be aged against a feed it did not
        # come from. That is the audit's F03 remedy for the ferry, in one line.
        "feed_timestamp": _oldest_row_observed_at(rows),
        "stop_id": stop_id,
        "stop_name": stops[stop_id]["name"],
        "routes": rows,
        "served_at": time.time(),
        # THE FERRY'S ONE BLOCK (Amendment 1, Q10), as PATH's: the ferry is one
        # all-or-nothing feed pair, and its board now says `ok` in a field, with
        # fetched_at null when the pair has never decoded in this process.
        "systems": _system_freshness_block(entry, FERRY_SYSTEM),
        # The one schedule this board is answered from, which the request's `g` was judged by.
        "static_generations": named,
    }
