"""Subway endpoints: cached placements, static routes/stops, per-station arrivals."""

from __future__ import annotations

import re
import time

from fastapi import APIRouter, HTTPException, Request, Response

import static_generations
from cache import (
    _contributing_freshness,
    _oldest_contributing_content_at,
    _oldest_contributing_fetched_at,
    _require_filled_cache,
    _serve_cached,
    _static_endpoint_ready,
    refuse_a_stale_board,
)
from models import StationArrivals, SubwayFeed, SubwayRoute, SubwayStop
from static_data import SubwayGeneration

router = APIRouter()

# Station ids index the in-memory arrivals dict; validate the path parameter
# to reject malformed input (and any traversal-shaped surprises) up front.
_STATION_ID_RE = re.compile(r"^[A-Za-z0-9]{1,6}$")


@router.get("/api/subways", response_model=SubwayFeed)
async def get_subways(request: Request, response: Response) -> dict:
    """Cached train placements: {fetched_at, feed_timestamp, served_at, data:
    [{trip_id, route_id, latitude, longitude, stop_id, stop_name, direction},
    ...]}. served_at is stamped per response (see THE THREE TIMESTAMPS in cache.py), and
    static_generations names the schedule these trains were decoded under
    (static_generations.rows_stamps), read in the same step as they are."""
    body = _serve_cached(request.app, "subways", response, with_systems=True)
    body["static_generations"] = static_generations.rows_stamps(
        request.app.state, "/api/subways", static_generations.SUBWAY
    )
    return body


@router.get("/api/subway-routes", response_model=list[SubwayRoute])
async def get_subway_routes(request: Request, response: Response) -> Response | list[dict]:
    """Static subway route geometry for drawing: one entry per route with its
    polylines as [lat, lon] point lists. The held publication's, which the refresh
    replaces in a running process (Release 2, Step 4b), and it says which one
    (static_generations.serve_tables): once ready the bare URL revalidates by its
    ETag, and the URL that names the publication (?g=) keeps for an hour. 503 while
    the static GTFS is still loading (do not cache a warming empty)."""
    app = request.app
    generation = static_generations.subway(app.state)
    status = static_generations.static_status(app.state, "subway_static_status")
    if generation is None or status != "ready":
        # Loading and failed answer as they always have, unstamped (cache.py, item 21).
        _static_endpoint_ready(status, response, "Static subway GTFS is still loading.")
        return []
    return static_generations.serve_tables(
        request,
        response,
        endpoint="/api/subway-routes",
        live={static_generations.SUBWAY: generation},
        tables=lambda held: held[static_generations.SUBWAY].routes,
    )


@router.get("/api/subway-stops", response_model=list[SubwayStop])
async def get_subway_stops(request: Request, response: Response) -> Response | list[dict]:
    """Subway station markers ({id, name, lat, lon}) from the static GTFS.
    The held publication's, named, revalidated and kept as /api/subway-routes' is.
    503 while the static GTFS is still loading (do not cache a warming empty)."""
    app = request.app
    generation = static_generations.subway(app.state)
    status = static_generations.static_status(app.state, "subway_static_status")
    if generation is None or status != "ready":
        _static_endpoint_ready(status, response, "Static subway GTFS is still loading.")
        return []
    return static_generations.serve_tables(
        request,
        response,
        endpoint="/api/subway-stops",
        live={static_generations.SUBWAY: generation},
        tables=lambda held: _stations_of(held[static_generations.SUBWAY]),
    )


def _stations_of(generation: SubwayGeneration) -> list[dict]:
    """/api/subway-stops' payload for one generation."""
    return [
        {
            "id": sid,
            "name": s["name"],
            "lat": s["lat"],
            "lon": s["lon"],
            # Routes serving this station (H5), so a station popup can join
            # route-scoped alerts for every route here, not only routes with an
            # imminent train. Empty when the derive found none or was skipped.
            "routes": generation.station_routes.get(sid, []),
            # The station complex (transfers.txt), which the hub predicate, the
            # ring and the kicker read. None only when no index is loaded: a loaded
            # index names every station, alone ones by their own id.
            "complex_id": generation.station_complexes.get(sid),
        }
        for sid, s in generation.stations.items()
    ]


@router.get("/api/subway-arrivals/{station_id}", response_model=StationArrivals)
async def get_subway_arrivals(request: Request, station_id: str) -> dict:
    """Upcoming trains at a station, grouped by direction, from the in-memory
    index refreshed each subway poll. 503 until the first successful poll
    fills it (consistent with _serve_cached); then 409 where the request names the
    stamp of a schedule other than the one this board is answered from
    (cache.refuse_a_stale_board); then 404 for an unknown or malformed station id."""
    app = request.app
    entry = app.state.feed_cache["subways"]
    _require_filled_cache(entry)
    # THE ROWS' OWN GENERATION NAMES THEM, never the newest (3.1's live-state rule): until the
    # first decoded poll after a swap the rows below are keyed by the old publication's ids.
    # A station only the newest names is answered from that one, with none of the rows below:
    # not the arrivals, and not the groups' own, which say who took part (items 70 and 76,
    # static_generations.answered_from).
    board = static_generations.subway_board(app.state, station_id)
    named = static_generations.board_stamps(
        app.state, "/api/subway-arrivals", static_generations.SUBWAY, board
    )
    refuse_a_stale_board(request, named)
    generation = board.generation
    stations = generation.stations if generation is not None else {}
    if generation is None or not _STATION_ID_RE.match(station_id) or station_id not in stations:
        raise HTTPException(status_code=404, detail=f"Unknown station {station_id}.")
    station_arrivals = board.of(getattr(app.state, "subway_arrivals", None)).get(station_id, {})
    by_system = board.of(getattr(app.state, "subway_arrivals_by_system", None))
    # THE STATION'S STATIC ROUTES, which name the groups it EXPECTS (Amendment 1, Q1): the
    # three selectors below read the expected groups united with the ones that have rows
    # here, so a group whose last row at this station has expired, or that has never
    # decoded, is still named (cache._contributing_systems).
    routes_here = generation.station_routes.get(station_id, [])
    return {
        # THE OLDEST CONTRIBUTING GROUP'S poll time, not the aggregate's (C2). A
        # railroad station belongs to exactly one system, but a subway station is
        # served by several feed groups at once, so there is no single per-system
        # clock to copy: the honest answer for a UNION is the worst of its parts. If
        # the ACE feed is down and its retained arrivals are still being shown here
        # alongside fresh NQRW ones, this reports the ACE age, so the popup cannot
        # claim to be fresher than the stalest thing in it.
        #
        # THE REASONING SURVIVED 6.1 AND THE SENTENCE STOPPED BEING THE WHOLE ANSWER.
        # Everything above is still true of POLL time, and poll time was never the
        # clock F03 was about: a feed that keeps returning the same old bytes
        # successfully keeps this number one second old forever. The contributor rule
        # is right; what was missing was a second selector applying it to CONTENT
        # time, which is the line below.
        "fetched_at": _oldest_contributing_fetched_at(entry, by_system, station_id, routes_here),
        # The same three rules over the same contributors, asked of what the
        # providers SENT rather than of when we fetched it.
        "feed_timestamp": _oldest_contributing_content_at(
            entry, by_system, station_id, routes_here
        ),
        "station_id": station_id,
        "station_name": stations[station_id]["name"],
        "directions": {
            "Northbound": station_arrivals.get("Northbound", []),
            "Southbound": station_arrivals.get("Southbound", []),
        },
        # Stamped per response so a stuck poller is visible here as it already is on
        # the vehicle envelopes (THE THREE TIMESTAMPS in cache.py).
        "served_at": time.time(),
        # WHICH CONTRIBUTORS, not every system: the acceptance clause is that other
        # healthy contributors stay distinguishable, and that is a fact about a field
        # only if the board can name them.
        "systems": _contributing_freshness(entry, by_system, station_id, routes_here),
        # The one schedule this board is answered from, which the request's `g` was judged by.
        "static_generations": named,
    }
