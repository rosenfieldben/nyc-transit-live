"""Railroad (LIRR + Metro-North) endpoints: cached trains, static routes/stops,
per-station arrivals."""

from __future__ import annotations

import re
import time
from collections.abc import Mapping

from fastapi import APIRouter, HTTPException, Request, Response

import static_generations
from cache import (
    _require_filled_cache,
    _serve_cached,
    _static_endpoint_ready,
    _system_content_at,
    _system_fetched_at,
    _system_freshness_block,
    refuse_a_stale_board,
)
from models import RailroadFeed, RailroadRoute, RailroadStationArrivals, RailroadStop
from railroad_static import RailroadGeneration

router = APIRouter()

# Railroad stop_ids are purely numeric in both fixtures (LIRR and MNR are each
# 1 to 3 digit opaque ids, e.g. "1", "12", "237"); allow up to 4 digits for
# headroom. This is only a cheap malformed-input pre-filter: membership in the
# system's static stops (belt-and-suspenders, like _STATION_ID_RE) is the real
# gate. The two systems' namespaces are independent, so the endpoint is keyed by
# (system, stop_id).
_RAILROAD_STATION_ID_RE = re.compile(r"^[0-9]{1,4}$")
_RAILROAD_SYSTEMS = frozenset({"LIRR", "MNR"})


@router.get("/api/railroads", response_model=RailroadFeed)
async def get_railroads(request: Request, response: Response) -> dict:
    """Cached LIRR + Metro-North trains: {fetched_at, feed_timestamp, served_at,
    data: [{system, trip_id, route_id, latitude, longitude, bearing, train_num,
    ...}, ...]}. Includes both GPS-positioned trains and schedule-placed trains
    positioned at their next station (the latter only when static railroad stops
    are loaded for that system); a placed train carries null bearing and filled
    direction/next_time/prev_* anchors. served_at is stamped per response (see THE
    THREE TIMESTAMPS in cache.py), and static_generations names, for each system by
    itself, the schedule its trains were decoded under."""
    body = _serve_cached(request.app, "railroads", response, with_systems=True)
    # EACH SYSTEM BY ITSELF: the two are two archives, and one can be on a new schedule while the
    # other's kept rows are still the old one's, or hold no schedule at all.
    body["static_generations"] = static_generations.rows_stamps(
        request.app.state, "/api/railroads", *static_generations.RAILROADS.values()
    )
    return body


@router.get("/api/railroad-routes", response_model=list[RailroadRoute])
async def get_railroad_routes(request: Request, response: Response) -> Response | list[dict]:
    """Static LIRR + Metro-North route geometry for drawing and gliding: one entry
    per (system, route) with its rider-facing `name` (from routes.txt, null when
    the route has no name), the feed's own `color` and `text_color`, and polylines
    as [lat, lon] point lists. Built once per publication, at startup and at each
    one a refresh promotes (Release 2, Step 4b), and named by the publications it was
    built from, one for each system held (Step 4c): the bare URL revalidates by its
    ETag, and the URL that names them (?g=, the two stamps joined by a hyphen) keeps
    for an hour, a change of either being a new URL. Keyed by system because LIRR and
    MNR route ids collide (both have a "1").

    THE TWO COLOURS ARE THE AGENCY'S OWN, from routes.txt's route_color and
    route_text_color, hex with no leading "#" and null when the feed leaves the
    column blank. Both feeds fill both on every route today, so unlike
    /api/njt-routes a client here should PREFER text_color rather than computing its
    own ink; null still has to be handled, because a future publication may blank
    a column and the field is not defaulted.

    PREFER, NOT TRUST, and that word was corrected rather than left (map redesign
    stage MR3, finding N1). Measured 2026-09-19: only 11 of the 19 published
    (colour, ink) pairs carry 4.5:1. Four publish an ink no rider can read on their
    own colour (Babylon 3.71, Oyster Bay 2.92, Long Beach 2.98, Hudson 3.65) and the
    New Haven family's shared EE0034 clears with neither white nor dark. A client
    printing on these has to verify the pair it was given. ADDITIVE SINCE
    claude/railroad-route-colors: a client that predates the two fields is
    unaffected, which matters because a client can hold this answer for an hour.

    KNOWN GAP: the builder drops a route with no usable geometry, so a
    geometry-less route's name never reaches the frontend. That is acceptable:
    such a route has no line to draw and no trains to place, so it is equally
    invisible whether or not its name is known.

    503 while the railroad static GTFS is still loading. Once either system's is
    held this answers for the systems that are, and names those alone: one whose
    static failed has no entry, GPS-only, until the refresh worker's retry of it
    loads, which is another answer under another `g`."""
    app = request.app
    live = _by_archive(static_generations.railroads(app.state))
    status = static_generations.static_status(app.state, "railroad_static_status")
    if not live or status != "ready":
        # Loading and failed answer as they always have, unstamped (cache.py, item 21).
        _static_endpoint_ready(status, response, "Static railroad GTFS is still loading.")
        return []
    return static_generations.serve_tables(
        request, response, endpoint="/api/railroad-routes", live=live, tables=_lines_of
    )


def _by_archive(generations: Mapping[str, RailroadGeneration]) -> dict[str, RailroadGeneration]:
    """The generations held, by archive and in the order the two systems are served in: what an
    answer built from both is made from and named by."""
    return {static_generations.RAILROADS[system]: held for system, held in generations.items()}


def _of_each_system(
    held: Mapping[str, RailroadGeneration],
) -> list[tuple[str, RailroadGeneration]]:
    """(system, its generation) for each system `held` has one of, in the order they are served."""
    return [
        (system, held[archive])
        for system, archive in static_generations.RAILROADS.items()
        if archive in held
    ]


def _lines_of(held: Mapping[str, RailroadGeneration]) -> list[dict]:
    """/api/railroad-routes' payload for the generations held."""
    return [
        {
            "system": system,
            "route": entry["route"],
            "name": entry["name"],
            "color": entry["color"],
            "text_color": entry["text_color"],
            "polylines": entry["polylines"],
        }
        for system, generation in _of_each_system(held)
        for entry in generation.routes
    ]


@router.get("/api/railroad-stops", response_model=list[RailroadStop])
async def get_railroad_stops(request: Request, response: Response) -> Response | list[dict]:
    """LIRR + Metro-North station markers ({system, id, name, lat, lon}) from the
    static GTFS, keyed by system because the two stop_id namespaces are
    independent. The held publications', which the refresh replaces in a running
    process (Release 2, Step 4b), named, revalidated and kept as /api/railroad-routes'
    are; 503 while the railroad static GTFS is still loading. A system whose static
    failed to load holds no generation, contributes nothing and is not named,
    GPS-only, until a retry of it loads."""
    app = request.app
    live = _by_archive(static_generations.railroads(app.state))
    status = static_generations.static_status(app.state, "railroad_static_status")
    if not live or status != "ready":
        _static_endpoint_ready(status, response, "Static railroad GTFS is still loading.")
        return []
    return static_generations.serve_tables(
        request, response, endpoint="/api/railroad-stops", live=live, tables=_stations_of
    )


def _stations_of(held: Mapping[str, RailroadGeneration]) -> list[dict]:
    """/api/railroad-stops' payload for the generations held."""
    return [
        {
            "system": system,
            "id": sid,
            "name": s["name"],
            "lat": s["lat"],
            "lon": s["lon"],
            # Routes serving this stop (H5), scoped to the system (LIRR/MNR ids
            # are independent namespaces). Empty when the derive found none.
            "routes": generation.station_routes.get(sid, []),
        }
        for system, generation in _of_each_system(held)
        for sid, s in generation.stops.items()
    ]


@router.get("/api/railroad-arrivals/{system}/{stop_id}", response_model=RailroadStationArrivals)
async def get_railroad_arrivals(request: Request, system: str, stop_id: str) -> dict:
    """Upcoming trains at a railroad station, grouped by direction bucket, from
    the in-memory index refreshed each railroad poll.

    The bucket keys are asymmetric by system: LIRR reads "Outbound"/"Inbound"
    straight from the realtime direction_id, while a trip with no usable
    direction_id (all of MNR, plus a rare LIRR trip missing it) has its direction
    INFERRED from the stop progression toward the NYC anchor (a heuristic, not
    feed data). "Trains" is the residual bucket for trips whose direction could be
    neither read nor inferred. `directions` carries only the buckets that actually
    have upcoming trains at this station, so a station shows some subset of
    {Outbound, Inbound, Trains} (unlike the subway endpoint, which always emits
    both platform directions); an empty {} means nothing is upcoming. GPS trains
    ARE included here (a positioned train still stops at stations), even though
    the marker layer draws them from their live position.

    404 for a system outside {LIRR, MNR}; 503 while the railroad cache has never
    filled (consistent with /api/subway-arrivals); then 409 where the request names
    the stamp of a schedule other than the one this board is answered from
    (cache.refuse_a_stale_board); then 404 for a malformed or unknown stop_id (regex
    plus membership in that system's static stops)."""
    app = request.app
    if system not in _RAILROAD_SYSTEMS:
        raise HTTPException(status_code=404, detail=f"Unknown system {system}.")
    entry = app.state.feed_cache["railroads"]
    _require_filled_cache(entry)
    # This system's rows' own generation, never the newest (3.1's live-state rule), unless
    # only the newest names the station, whose board then serves none of those rows (items 70
    # and 76, static_generations.answered_from).
    board = static_generations.railroad_board(app.state, system, stop_id)
    named = static_generations.board_stamps(
        app.state,
        f"/api/railroad-arrivals/{system}",
        static_generations.RAILROADS[system],
        board,
    )
    # OR THE PAIR THE PAGE BEFORE STEP 4c ASKS BY (item 94), which a tab open since before that
    # deploy goes on doing: both systems' stamps, of which this one's is judged.
    refuse_a_stale_board(request, named, pair=tuple(static_generations.RAILROADS.values()))
    generation = board.generation
    stops = generation.stops if generation is not None else {}
    if not _RAILROAD_STATION_ID_RE.match(stop_id) or stop_id not in stops:
        raise HTTPException(status_code=404, detail=f"Unknown {system} station {stop_id}.")
    arrivals = board.of(getattr(app.state, "railroad_arrivals", None))
    station_arrivals = arrivals.get(system, {}).get(stop_id, {})
    return {
        # THIS SYSTEM'S OWN poll time, not the aggregate's (C2). The audit's sharpest
        # sub-claim: a retained MNR arrival used to be stamped with the envelope's
        # fetched_at, which a healthy LIRR keeps advancing, so a rider reading an MNR
        # popup during an MNR outage saw countdowns presented as current while the
        # data behind them was frozen. Falls back to the aggregate only before the
        # first poll has written a per-system block.
        "fetched_at": _system_fetched_at(entry, system),
        # THIS SYSTEM'S OWN CONTENT TIME (6.1), by the same argument one line up:
        # the aggregate's would let a healthy LIRR speak for a frozen MNR. Null on
        # Metro-North, whose header is not a usable freshness signal at all.
        "feed_timestamp": _system_content_at(entry, system),
        "system": system,
        "stop_id": stop_id,
        "stop_name": stops[stop_id]["name"],
        "directions": station_arrivals,
        "served_at": time.time(),
        "systems": _system_freshness_block(entry, system),
        # The one schedule this board is answered from, which the request's `g` was judged by.
        "static_generations": named,
    }
