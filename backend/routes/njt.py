"""NJ Transit Rail endpoints: station markers (15a) plus live trains and the
realtime arrivals index (15b).

Route lines arrived in 15c: /api/njt-routes serves the per-route polylines built
from shapes.txt, on the same warming and caching semantics as every other
static-derived endpoint here.

WHY AN ARRIVALS ENDPOINT EXISTS HERE when the 15b deliverables name only
/api/njt-trains: the trap matrix's central claim is "no phantom arrival at stop
109", and at the contract tier that claim is only expressible against a served
endpoint. Every sibling system already has one (/api/path-arrivals,
/api/ferry-arrivals, /api/railroad-arrivals), so this is the consistent shape
rather than a new surface, and it is what 15c's panel will read.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request, Response

import static_generations
import static_refresh
from cache import STALE_BOARD_DETAIL as STALE_BOARD_DETAIL_OF_ANY
from cache import (
    RowsGeneration,
    _require_filled_cache,
    _serve_cached,
    _static_endpoint_ready,
    _system_content_at,
    _system_freshness_block,
    generation_stamp,
    refuse_a_stale_board,
    serve_stamped_static,
)
from models import NjtFeed, NjtRoute, NjtStationArrivals, NjtStop

router = APIRouter()

# The one system key the NJ Transit envelope's blocks are filed under, matching
# feeds.njt.SYSTEM. A literal rather than an import so this module keeps importing
# nothing from feeds, which is what keeps the NJ Transit credential path out of the
# route layer entirely.
_NJT_SYSTEM = "njt"

# NJT stop ids are integers: 1..176 at the 2026-08-05 probe, and up to 43599 in the
# 2026-11-06 publication, after NJ Transit renumbered its stops (13 rail stations now
# carry five-digit ids); six digits still leave headroom.
# They are not stable across publications, so nothing may hold one from an earlier
# archive. Like the other station-id regexes this is only a cheap
# malformed-input pre-filter: membership in app.state.njt_stops is the real gate.
# NJT ids live in their own namespace (84.9% of the 2026-08-05 ids collided with an
# id in one of our other feeds), so this never mixes with those regexes.
_NJT_STOP_ID_RE = re.compile(r"^[0-9]{1,6}$")


@router.get("/api/njt-stops", response_model=list[NjtStop])
async def get_njt_stops(request: Request, response: Response) -> Response | list[dict]:
    """NJ Transit rail station markers ({id, name, lat, lon, routes}) from the
    static GTFS. Flat, like the ferry docks and unlike PATH's platforms: this feed
    declares location_type and parent_station and leaves both empty on every row,
    so every parsed stop that a scheduled trip calls at is a marker. A stop no trip
    calls at is not served (njt_static.served_stops: 65 light-rail rows in the
    2026-11-06 publication), so every marker here carries at least one route, except
    when the filter would leave nothing, when the whole parse is served (see
    njt_static.served_stops).

    NO wheelchair FIELD, unlike /api/ferry-stops. The ferry feed publishes
    wheelchair_boarding and NJ Transit's publishes no accessibility data at all, so
    the marker carries none rather than a hardcoded False a client would read as
    "not accessible".

    Same warming semantics as the other static-derived endpoints: cacheable once
    ready (the bare URL revalidates by its ETag, the stamped URL keeps for an
    hour); 503 while the static GTFS is still loading; a failed (and retrying)
    load serves [] under no-cache, so an empty 200 means "ask again later", never
    success. A deployment with no NJT credentials reaches "not-configured" and
    takes that same [] under no-cache arm, because it is not loading (nothing is
    coming) and not ready (there is nothing to serve); the reason is published on
    /api/status rather than guessed at from an empty list.
    """
    app = request.app
    # ONE GENERATION PER REQUEST (the design's reader rule, 3.1): the stations and their
    # routes come from one publication, and the status is derived from it.
    generation = static_refresh.njt_generation(app.state)
    status = static_refresh.njt_static_status(app.state)
    if generation is None or status != "ready":
        # Loading, failed and not-configured answer exactly as before this step (the
        # design's "Open at the build" item 21): a 503, or [] under no-cache with no stamp
        # and no validator.
        _static_endpoint_ready(status, response, "Static NJ Transit GTFS is still loading.")
        return []
    # THE STAMP (Release 2, Step 3): the bare URL under no-cache with an ETag, the stamped
    # URL under max-age; the same JSON bytes as before for the same generation (cache.py).
    # The `g` of the generation the trains' rows were decoded under is answered with that
    # generation while the rows trail the live one (item 32).
    return serve_stamped_static(
        request,
        response,
        endpoint="/api/njt-stops",
        source=generation,
        digests=((_NJT_SYSTEM, generation.identity.content),),
        content=_stations_of(generation),
        rows=_rows_generation(app.state, _stations_of),
    )


def _stations_of(generation) -> Callable[[], list[dict]]:
    """/api/njt-stops' payload for one generation, as the route built it before Step 3, read
    from the generation when it is made."""

    def stations() -> list[dict]:
        stops = generation.stops
        station_routes = generation.station_routes
        # Merge the routes-per-station index (H5) onto each stop dict without mutating
        # the cached app.state stops. Each station carries the route ids its trips run
        # under, which is what the feed says: Port Jervis's came back as MAIN and BERG
        # while it had no route id of its own (2026-08-05 probe), and from the 2026-11-06
        # publication it has one, route 6 "Port Jervis Line" (see
        # njt_static.derive_njt_stop_routes, whose docstring the fixture refresh revisits).
        return [{**stop, "routes": station_routes.get(sid, [])} for sid, stop in stops.items()]

    return stations


def _routes_of(generation) -> Callable[[], list[dict]]:
    """/api/njt-routes' payload for one generation, as the route built it before Step 3, read
    from the generation when it is made."""
    return lambda: generation.routes


def _rows_generation(state: object, content_of) -> RowsGeneration | None:
    """The generation the trains' rows were decoded under (app.state.njt_rows_generation), as
    a stamped endpoint answers it (Release 2, Step 3; "Open at the build" item 32), or None
    where none is held. The process holds it for as long as the rows were decoded under it,
    so a page whose tables are newer than the rows can take the rows' tables and open their
    boards; serve_stamped_static answers it only for its own `g`, and only where it is not
    the live generation."""
    rows = getattr(state, "njt_rows_generation", None)
    if rows is None:
        return None
    # Read defensively: a generation whose `content` cannot be read has no stamp, and its `g`
    # is then never asked for (cache._rows_answer logs the fault once, item 30).
    digest = getattr(getattr(rows, "identity", None), "content", None)
    return RowsGeneration(source=rows, digests=((_NJT_SYSTEM, digest),), content=content_of(rows))


@router.get("/api/njt-routes", response_model=list[NjtRoute])
async def get_njt_routes(request: Request, response: Response) -> Response | list[dict]:
    """Static NJ Transit rail route geometry for drawing and gliding: one entry per
    route with its rider-facing `name`, the feed's own `color` and `text_color`,
    and `polylines` as [lat, lon] point lists. Built once per publication from
    shapes.txt, at startup and at each one a refresh promotes, and cacheable as
    /api/njt-stops is.

    NOT KEYED BY SYSTEM, unlike /api/railroad-routes: LIRR and Metro-North route
    ids collide with each other, NJ Transit's do not collide with themselves.

    text_color IS NULL ON EVERY ROUTE as this feed publishes it, so a client that
    prints text on `color` has to compute its own readable ink. Said here rather
    than left to be discovered, because the failure mode is dark text on a dark
    line, which is invisible rather than obviously broken.

    AN EMPTY LIST IS A VALID ANSWER, and it means the publication carried no
    drawable geometry: shapes.txt is optional (route lines are additive, so a
    publication without it still serves stations and trains and still reports
    ready). A route with no geometry is likewise absent rather than present with an
    empty polyline list, the same known gap /api/railroad-routes documents: such a
    route has no line to draw and no trains to place, so it is invisible either
    way. NJ Transit has a live example rather than a hypothetical, the
    event-only Meadowlands Rail Line, which a publication without Meadowlands
    service references no shape for.

    503 while the NJT static GTFS is still loading; once ready, cacheable. A failed
    (and retrying) load, and a deployment with no NJT credentials, both serve []
    under no-cache, so an empty 200 never means "there is definitively nothing
    here"; /api/status carries the reason.
    """
    app = request.app
    generation = static_refresh.njt_generation(app.state)
    status = static_refresh.njt_static_status(app.state)
    if generation is None or status != "ready":
        # As before this step for every state but ready ("Open at the build" item 21).
        _static_endpoint_ready(status, response, "Static NJ Transit GTFS is still loading.")
        return []
    # As /api/njt-stops: the rows' generation answered for its own `g` (item 32).
    return serve_stamped_static(
        request,
        response,
        endpoint="/api/njt-routes",
        source=generation,
        digests=((_NJT_SYSTEM, generation.identity.content),),
        content=_routes_of(generation),
        rows=_rows_generation(app.state, _routes_of),
    )


@router.get("/api/njt-trains", response_model=NjtFeed)
async def get_njt_trains(request: Request, response: Response) -> dict:
    """Cached live NJ Transit trains: {fetched_at, feed_timestamp, served_at,
    trains, systems}.

    SCHEDULE-DERIVED POSITIONS, not GPS. Each train is placed from the
    TripUpdates feed's own arrival and departure times against 15a's stop
    coordinates: standing at a platform inside its dwell window, or interpolated
    along the straight segment between the stop it left and the stop it is
    heading for. NJ Transit's vehicle positions feed is deliberately never
    fetched; the numbers behind that decision are at the poller registry in
    pollers.py.

    An empty trains list is a VALID served state, not a warming 503: the probe
    recorded a 13-byte valid-but-empty feed overnight, and zero trains at 03:00 is
    the correct answer rather than a failure. 503 only until the FIRST successful
    poll fills the cache. served_at is stamped per response (see THE THREE
    TIMESTAMPS in cache.py).

    The `systems` block is the C2 per-system freshness, keyed "njt". It is a
    single-entry map on purpose: a client reads the same shape here as from the
    subway and railroad envelopes, so NJ Transit needs no special case on the
    frontend.
    """
    body = _serve_cached(request.app, "njt", response, data_key="trains", with_systems=True)
    # THE STAMP OF THE GENERATION THESE ROWS WERE DECODED UNDER (Release 2, Step 3; the
    # design's "Open at the build" item 22), read in the same synchronous block as the rows,
    # with no await between, from the generation the trains poll wrote beside them
    # (njt_rows_generation), never the newest: a page first sees a new stamp on the poll whose
    # rows are new, so its tables and the rows change together (3.7). Null when no decoded
    # rows are held, or when the stamp cannot be made (cache.generation_stamp).
    body["static_generations"] = _rows_generations(request.app.state, "/api/njt-trains")
    return body


# The 409's detail (item 23): a fixed sentence, with no upstream text and nothing of the request
# in it. The page never prints it. True whichever side is newer: a tab's table older than the
# rows, or a page loaded after a swap whose tables are newer than the rows the trains poll last
# decoded (first built as "no longer serves", which the second case made false; the review
# round's F11).
STALE_BOARD_DETAIL = (
    "This board's stop id is from an NJ Transit schedule other than the one the server's "
    "departures were decoded under."
)


def _rows_generations(state: object, where: str) -> dict[str, str] | None:
    """`static_generations` for an envelope of NJ Transit's rows: the stamp of the generation
    they were decoded under, or None where none is held (item 22)."""
    value = generation_stamp(where, getattr(state, "njt_rows_generation", None))
    return {_NJT_SYSTEM: value} if value is not None else None


@router.get("/api/njt-arrivals/{stop_id}", response_model=NjtStationArrivals)
async def get_njt_arrivals(request: Request, stop_id: str) -> dict:
    """Upcoming NJ Transit departures at one stop, from the in-memory index each
    poll rebuilds.

    FLAT AND CHRONOLOGICAL, unlike the bucketed subway/railroad/ferry arrivals:
    every row carries its own route and headsign, and a departure board reads by
    time. A stop id names a station only within one publication: Penn Station New
    York was stop 109 until NJ Transit renumbered its stops (between contract
    monitor runs #425 and #426, 2026-11-02/03) and is stop 105 in the 2026-11-06
    publication, where 109 is North Elizabeth. Its stop_code, NY, held.

    THE PHANTOM CANNOT BE HERE. A trip-level CANCELED trip keeps full arrival and
    departure times on every stop it marks SKIPPED (8% of peak Penn
    stop_time_updates were that shape), so it is filtered in the decoder before
    either product is built, which is what makes it impossible to reconstruct one
    from this endpoint rather than merely unlikely.

    503 while the NJT cache has never filled (consistent with the other arrivals
    endpoints); then 409 where the request names the stamp of a schedule other than
    the one this board is answered from; then 404 for a malformed or unknown stop id
    (regex plus membership in the served NJT stops, so a parsed stop no trip calls at
    is unknown here too).
    """
    app = request.app
    entry = app.state.feed_cache["njt"]
    _require_filled_cache(entry)
    # THE ROWS' OWN GENERATION NAMES THEM (the design's live-state rule, 3.1): the one the
    # poll that wrote njt_arrivals decoded under, which until the first poll under a new
    # generation lands is the old one. Naming them from the newest would put another
    # station's name on a board keyed by the old ids, as on 100 of 144 boards when a swap
    # landed during the poll's await (verify_m4a.py part E). A STOP ONLY THE NEWEST NAMES IS
    # ANSWERED FROM THAT ONE, with none of those rows (items 70, 76 and 83), as the other four
    # systems' boards are: a 404 here lasted as long as an outage of the trains feed did.
    rows_generation = getattr(app.state, "njt_rows_generation", None)
    board = static_generations.answered_from(
        rows_generation, static_refresh.njt_generation(app.state), stop_id
    )
    # THE STALE ANSWER (Release 2, Step 3; the design's 3.7 and 5.1 item 33, "Open at the
    # build" item 23). A board's URL carries the stamp of the table its id came from, and a
    # `g` other than that of the generation this board is answered from is answered 409, never
    # joined: under 2026-11-03's renumbering 101 of 172 ids named another station, so an id
    # carried across tables would open that station's departures. The order is the never-filled
    # 503 above, then this, then the 404 below. A request with no `g` is answered exactly as
    # before Step 3, so a tab still running the page from before that deploy behaves as it did.
    # Where no decoded rows are held there is no generation for a `g` to be stale against, and
    # the board answers as before that step too.
    named = None
    if rows_generation is not None:
        value = generation_stamp("/api/njt-arrivals", board.generation)
        named = {_NJT_SYSTEM: value} if value is not None else None
    refuse_a_stale_board(
        request,
        named,
        # NJ Transit's own sentence says what the departures were decoded under, which is what
        # this board is answered from but in the last case, where the others' says it truly.
        detail=STALE_BOARD_DETAIL if board.serves_the_rows else STALE_BOARD_DETAIL_OF_ANY,
    )
    generation = board.generation
    stops = generation.stops if generation is not None else {}
    if not _NJT_STOP_ID_RE.match(stop_id) or stop_id not in stops:
        raise HTTPException(status_code=404, detail=f"Unknown NJ Transit stop {stop_id}.")
    return {
        "fetched_at": entry["fetched_at"],
        # NJ Transit's one system, whose header is the clock behind every row here
        # and a good one (9s to 23s of lag at peak, measured).
        "feed_timestamp": _system_content_at(entry, _NJT_SYSTEM),
        "stop_id": stop_id,
        "stop_name": stops[stop_id]["name"],
        # The one field read off the rows: none of them for a stop their generation does not
        # name. The clocks above and the block below are the feed's, the same on every board.
        "arrivals": board.of(getattr(app.state, "njt_arrivals", None)).get(stop_id, []),
        "served_at": time.time(),
        "systems": _system_freshness_block(entry, _NJT_SYSTEM),
        # The stamp of the one generation this board is answered from, which the `g` above was
        # judged by (items 22 and 83).
        "static_generations": named,
    }
