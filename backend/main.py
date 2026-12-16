"""FastAPI app exposing decoded MTA realtime data (buses + subways + commuter
rail / railroads) as JSON.

The composition root after the wiring split: this module owns app creation, the
lifespan (state init + background tasks), middleware, the router includes, and
the static-file mount. The feed/serving logic lives in sibling modules
(cache, pollers, warmups, routes/); this module RE-EXPORTS every name they moved
so the tests keep patching and calling them on `main` (main._refresh_path,
main._warm_ferry_static, main.fetch_subway_trains, ...) exactly as before. The
pollers and warmups read their swappable feed/loader dependencies back through
`main.` at call time, which is what keeps those monkeypatches effective; see
their module docstrings. __all__ declares that re-export surface (and silences
unused-import warnings for the names main exposes but does not itself call).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles

import airtrain_static
import bus_static
import env_seams
import ferry_static
import njt_static
import path_static
import railroad_static
import static_refresh

# The moved wiring, re-exported into main's namespace (see the module docstring
# and __all__). cache is a leaf; warmups/pollers read their swappable deps back
# through `main.` at call time, so importing them here before STATIC_RETRY_S is
# defined below is fine. routes are pure APIRouters, included after app creation.
from cache import (
    FEED_STALE_AFTER_S,
    _feed_age,
    _fresh_alerts_entry,
    _fresh_entry,
    _note_failure,
    _require_filled_cache,
    _sanitize_upstream,
    _serve_cached,
    _static_endpoint_ready,
    fresh_alert_health,
)
from feeds import (
    ALERT_RETENTION_MAX_S,
    fetch_ferry_data,
    fetch_njt_trains,
    fetch_path_trains,
    fetch_railroad_trains,
    fetch_service_alerts,
    fetch_subway_trains,
    fetch_vehicle_positions,
    new_path_identity_state,
)
from pollers import (
    _poll_alerts,
    _poll_feeds,
    _refresh_alerts,
    _refresh_buses,
    _refresh_ferry,
    _refresh_njt,
    _refresh_path,
    _refresh_railroads,
    _refresh_subways,
)
from routes import airtrain as airtrain_routes
from routes import buses as buses_routes
from routes import ferry as ferry_routes
from routes import njt as njt_routes
from routes import path as path_routes
from routes import railroad as railroad_routes
from routes import status as status_routes
from routes import subway as subway_routes
from static_data import (
    load_subway_route_shapes,
    load_subway_station_complexes,
    load_subway_station_routes,
    load_subway_stations,
    load_subway_stops,
)
from warmups import (
    _set_static_status,
    _warm_ferry_static,
    _warm_njt_static,
    _warm_path_static,
    _warm_railroad_static,
    _warm_subway_static,
)

logger = logging.getLogger(__name__)

# Uvicorn configures its own loggers but leaves the root logger bare, so
# module loggers (feeds, bus_static, static_data) would be invisible. Give
# root a handler if nothing else has; keep root at WARNING so third-party
# INFO noise (e.g. httpx per-request lines) stays out, and opt our modules in.
# static_refresh too (the seventh review round on PR #165, F1): the README's runbook reads
# the NJ Transit checks before the last in its log, one INFO line a check, which at root's
# WARNING production never wrote.
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s:     %(message)s")
for _mod in (__name__, "feeds", "bus_static", "static_data", "static_refresh"):
    logging.getLogger(_mod).setLevel(logging.INFO)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

# Static GTFS loads in the background, off the startup critical path (the durable
# version of the old _DOWNLOAD_DEADLINE_S stopgap). Each group runs its own warmup
# task with a "loading" -> "ready" | "failed" state machine: on failure it sleeps
# and retries until it succeeds or the app shuts down, so a degraded network at boot
# self-heals instead of stranding the map until the next deploy. How long it sleeps
# is the BACKOFF SCHEDULE below, which rises to this value and then holds; this
# constant is both that steady-state interval and the ceiling every earlier rung is
# capped at. Kept here (the composition root) rather than in warmups, because it is
# the name tests shorten (monkeypatch.setattr(main, "STATIC_RETRY_S", ...)); the
# warmups read main.STATIC_RETRY_S so that patch stays effective.
# Also overridable (C6), alongside the monkeypatch surface: the contract tier runs
# the real process, which has no monkeypatch available to it.
STATIC_RETRY_S = env_seams.seconds("STATIC_RETRY_S", 300)  # module-level so tests can shorten it

# The backoff schedule for the sleep BETWEEN warmup attempts (warmups._retry_delay
# walks it, then holds at the last rung, with jitter).
#
# WHY the early rungs exist: Railway's healthcheckTimeout is 300s (railway.json)
# and this used to be a FLAT STATIC_RETRY_S sleep, also 300s, so a transient
# first-attempt failure (a DNS blip, a slow upstream at boot) got its second
# attempt only at the very edge of the deployment window: effectively zero second
# chances inside it. Retrying at 15s and 30s puts two more attempts comfortably
# inside the window, which is where a cold start actually needs them. Anyone
# raising these rungs must raise healthcheckTimeout with them (recorded in the
# README deployment section, since JSON has no comments).
#
# WHY the last rung stays STATIC_RETRY_S: once the early retries have failed, the
# upstream is probably genuinely down, and hammering it helps nobody; 5 minutes is
# the right steady-state hum. Every rung is CAPPED at STATIC_RETRY_S (see
# _retry_delay), so that constant remains the single ceiling knob and the
# documented monkeypatch surface: shrinking it shrinks the whole schedule, which
# is what the warmup state-machine tests rely on.
#
# WHY jitter (+-10%, applied in _retry_delay): all four warmup tasks start
# together in lifespan, so a shared upstream outage would otherwise have them
# retry in lockstep forever, a self-inflicted stampede every rung. NOTE this is
# the opposite call from the frontend's retryUntil, which documents "no jitter"
# because determinism keeps its tests exact (frontend/helpers.js). The two differ
# because the situations do: the browser runs ONE retry loop per visitor against a
# server built to serve many, while here four tasks in one process hammer the same
# handful of upstreams together. The jitter source is injected (_retry_delay's
# `rand`), so the backend keeps exact tests too.
#
# NOT to be merged with STATIC_ATTEMPT_DEADLINE_S: this governs the sleep BETWEEN
# attempts, that one bounds the duration OF an attempt. They are different clocks
# on different failures, and collapsing them would silently couple "how long we
# wait for a hung download" to "how often we retry a dead one".
# Overridable as a comma-separated list of seconds (C6). The default still derives
# its last rung from STATIC_RETRY_S, so shrinking that alone still shrinks the whole
# schedule exactly as the tests below it rely on.
STATIC_RETRY_SCHEDULE_S = env_seams.seconds_tuple(
    "STATIC_RETRY_SCHEDULE_S", (15, 30, 60, STATIC_RETRY_S)
)

# Whole-ATTEMPT deadline for one static warmup (see warmups._warm_*). Each downloader
# already wraps just its transfer in its own asyncio.timeout(_DOWNLOAD_DEADLINE_S)
# (static_data / railroad_static / path_static / ferry_static); this is the OUTER
# ceiling on a whole attempt, so a warmup that wedges anywhere the transfer deadline
# does not cover (a redirect chain, a second download, an inline parse that awaits)
# still cannot stall its retry loop forever. Both layers stay: the inner one gives a
# clean per-transfer failure, this one is the backstop over the whole attempt. A
# timed-out attempt raises TimeoutError, which the warmups' existing `except Exception`
# catches and drives down the same failed-then-retry path as any other load failure.
#
# WHY 300s, not 120s (the inner per-transfer deadline) and not the 20s poll cadence: a
# static GTFS download is tens of MB and runs OFF the request path, retrying on failure,
# so a generous ceiling is right; the goal is finiteness, not speed. It must exceed the
# inner deadline with margin, because one legitimate attempt can incur MORE than one
# 120s transfer: load_path_static re-downloads after an unusable/empty parse (a second
# _download_zip in the same attempt), and load_railroad_static downloads LIRR and MNR
# (concurrently, but each can itself re-download). If the outer ceiling equalled the
# inner 120s, a healthy-but-slow attempt whose individual transfers each finished
# within their own 120s could still be aborted by the outer timeout mid-second-download
# and sent into a spurious retry. 300s clears two sequential 120s transfers plus the
# parse between them, so only a genuinely wedged attempt is cut off. NOTE the subway
# limit: load_subway_station_routes parses ~36 MB of stop_times in a THREAD
# (asyncio.to_thread), and a Python thread cannot be force-cancelled, so this deadline
# effectively bounds the DOWNLOAD and the inline parses (the parts that can trickle or
# await), not that thread parse, whose await may be abandoned while the thread runs to
# completion in the background. That is acceptable: a CPU-bound parse finishes on its
# own; it is the network transfer that can hang indefinitely, and that is bounded.
# Kept here (the composition root) alongside STATIC_RETRY_S for the same reason: it is
# the name tests shorten (monkeypatch.setattr(main, "STATIC_ATTEMPT_DEADLINE_S", ...)),
# and the warmups read main.STATIC_ATTEMPT_DEADLINE_S so that patch stays effective.
STATIC_ATTEMPT_DEADLINE_S = 300


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Static GTFS loads in the BACKGROUND (see _warm_subway_static /
    # _warm_railroad_static), so startup returns immediately and never spends
    # Railway's healthcheck window on a download. State starts empty and each
    # group starts "loading"; the warmup tasks fill these fields and flip to
    # "ready" (or "failed" and retry). Until subway static is ready the poller
    # notes a warming 503 and the static endpoints report loading; railroad
    # serves GPS-only trains until its stops arrive.
    app.state.subway_stops = None
    app.state.subway_routes = []
    app.state.subway_stations = {}
    # Routes-per-station index (H5): parent station_id -> [route_id] serving it,
    # so a station popup can surface a route-scoped alert even with no imminent
    # train there. Enrichment only, so an empty index (a failed derive) just
    # omits the routes; it never gates the markers.
    app.state.subway_station_routes = {}
    # Station complex index (transfers.txt): parent station_id -> complex_id. Empty
    # until the warmup loads it, and the endpoint serves complex_id None meanwhile,
    # which the frontend reads as "no complex named" and answers with F9's per-stop
    # rule, rather than claiming each stop is a complex of one.
    app.state.subway_station_complexes = {}
    app.state.subway_static_status = "loading"
    app.state.railroad_static = {}  # {system: {stops, trips, shapes, routes} | None}
    app.state.railroad_stops = {}
    app.state.railroad_routes = {}
    app.state.railroad_station_routes = {}  # {system: {stop_id: [route_id]}} (H5)
    app.state.railroad_static_status = "loading"
    # PATH static (13a) feeding the realtime decode and identity matcher (13b,
    # 13d). Own app.state fields, never merged into a shared namespace: numeric
    # PATH stop ids collide with MTA numeric ids across systems, the same
    # reason the alerts join is system-scoped.
    app.state.path_static = {}  # {stops, child_to_parent, trips, shapes, routes, stop_times} or {}
    app.state.path_stops = {}
    app.state.path_routes = []
    app.state.path_station_routes = {}  # {stop_id: [route_id]} (H5)
    # Ordered parent stations per (route_id, direction_id), the advance
    # matcher's successor relation; empty until the warmup builds it (the
    # matcher just never advance-matches meanwhile).
    app.state.path_station_order = {}
    app.state.path_static_status = "loading"
    # 13d synthetic identity state, carried across polls by _refresh_path. The
    # epoch is minted per process so ids can never collide across restarts (a
    # browser holding markers keyed on the old process's ids must not see them
    # silently rebound to unrelated trains). A failed poll leaves the state
    # untouched: failures are not generations, so they neither expire
    # identities nor advance anchors.
    app.state.path_identity = new_path_identity_state(secrets.token_hex(3))
    # NYC Ferry static (14a; realtime is a later phase). Own app.state fields,
    # never merged into a shared namespace: ferry stop ids are short numerics
    # that collide with MTA and PATH ids. ferry_static holds the full parsed
    # tables (including the trip -> route map 14b joins against, since ferry
    # realtime trip descriptors carry an empty route_id).
    app.state.ferry_static = {}  # {stops, trips, shapes, routes} or {}
    app.state.ferry_stops = {}
    app.state.ferry_routes = []
    app.state.ferry_station_routes = {}  # {stop_id: [route_id]} (H5)
    app.state.ferry_static_status = "loading"
    # THE GENERATIONS (Release 2, Step 1; the design's 3.1): one immutable object per
    # archive, keyed as static_archives is, replaced by one assignment. NJ Transit's
    # tables live in app.state.static["njt"] (njt_static.NjtGeneration) and nowhere else,
    # so a reader that takes it once reads one publication. Empty until the cold start's
    # first assignment; a reader finds no entry and answers as `loading` does. The other
    # archives keep their own fields until Step 4.
    app.state.static = {}
    # FOUR states, not three: "loading" | "ready" | "failed" | "not-configured".
    # A deployment with no NJT credentials reaches the fourth without touching the
    # network at all, and that is a configuration choice rather than an outage, so
    # it never wears "failed" (see warmups._warm_njt_static).
    app.state.njt_static_status = "loading"
    # 15b realtime: the per-stop arrivals index each successful NJT poll rebuilds
    # (a failed poll keeps it, less any row whose time has passed), and the
    # single-feed health block /api/status reads. Its own fields, never merged: NJT
    # ids collide with MTA, PATH and ferry ids.
    app.state.njt_arrivals = {}
    app.state.njt_feed_health = None
    # The run of NJ Transit decodes whose train numbers contradict the schedule
    # (feeds.njt.BehindRun), None from the start and once a decode has said otherwise. What
    # /healthz raises njt-schedule-behind from; a failed poll, and a decode with too few
    # trains to say, leave it alone.
    app.state.njt_behind_run = None
    # THE TWO WITNESSES' RUNS (Release 2, Step 2; feeds.njt.MissRun and StopRun), None from
    # the start, moved only by a decode the witnesses read (pollers._read_witnesses): the
    # MISS run of trip ids the schedule lacks and the stop run of stop ids it lacks or
    # impossible speeds. With the behind run, the evidence the refresh triggers on, and
    # what /healthz widens njt-schedule-behind from. And the last witness fault, so it is
    # logged once per change rather than every poll.
    app.state.njt_miss_run = None
    app.state.njt_stop_run = None
    app.state.njt_witness_fault = None
    # WHICH GENERATION THE LIVE NJ TRANSIT ROWS WERE DECODED UNDER (3.1's live-state rule):
    # the trains in feed_cache["njt"], njt_arrivals, njt_feed_health and njt_behind_run,
    # all written with it in one block of the trains poll. A board names its rows from
    # this generation and never the newest, and a behind run under another is no run.
    app.state.njt_rows_generation = None
    # The trains poll's latest trip-update body and when it decoded it
    # (feeds.njt.TripUpdateBody), kept for the refresh's interlock (Q21, 4.3).
    app.state.njt_trip_update_body = None
    # Set by a swap so the poll loop's sleep ends early (3.1); see pollers._poll_feeds.
    app.state.poll_wake = asyncio.Event()
    # AirTrain JFK is a committed static fixture (data/airtrain_jfk.json), not a
    # network download, so it loads SYNCHRONOUSLY here and is ready the instant the
    # server accepts requests (no warmup task, no "loading" state, no 503). Loading
    # it may raise and abort boot, which is intended: unlike the graceful network
    # loaders above, a bad committed fixture is a build bug that must fail loudly.
    app.state.airtrain, airtrain_sha256 = airtrain_static.read_airtrain()
    # THE BYTES' sha256 BESIDE THE PAYLOAD IT WAS PARSED FROM (Release 2, Step 3): what
    # /api/airtrain's stamp is made of. Kept as a pair so the stamp names this payload and no
    # other: a payload put in its place (a test's) is served unstamped (routes/airtrain.py).
    app.state.airtrain_read = (app.state.airtrain, airtrain_sha256)
    app.state.feed_cache = {
        "buses": _fresh_entry(),
        "subways": _fresh_entry(),
        "railroads": _fresh_entry(),
        "path": _fresh_entry(),
        "ferry": _fresh_entry(),
        "njt": _fresh_entry(),
    }
    # Active service-alerts index, refreshed by its own slower poll (_poll_alerts).
    app.state.alerts_cache = _fresh_alerts_entry()
    # Per-station arrivals index, rebuilt by each successful subway poll.
    app.state.subway_arrivals = {}
    # Same, per railroad system: {"LIRR": {...}, "MNR": {...}}, each system
    # replaced only on a poll where it decoded (a transient failure keeps its
    # last-known arrivals). Empty until the first successful railroad poll.
    app.state.railroad_arrivals = {}
    # Per-station PATH arrivals, rebuilt by each successful PATH poll (empty
    # until the first one; a failed poll keeps the last-known index, less any row
    # whose time has passed). Its own field, never merged with the MTA indexes:
    # PATH ids collide numerically.
    app.state.path_arrivals = {}
    # Per-dock NYC Ferry arrivals, rebuilt by each successful ferry poll (empty
    # until the first one; a failed poll keeps the last-known index, less any row
    # whose time has passed). Its own field, never merged: ferry ids collide
    # numerically with MTA and PATH ids.
    app.state.ferry_arrivals = {}
    # Per-trip previous-poll position, used to carry a prev interpolation anchor
    # forward when the feed pruned the just-departed stop (see carry_forward_prev).
    app.state.subway_positions = {}
    # Same, for the railroad placements, keyed by (system, trip_id).
    app.state.railroad_positions = {}
    # Per-feed-group health of the most recent subway poll (None until the first
    # poll), surfaced by /api/status so a partial feed outage is visible.
    app.state.subway_feed_health = None
    # Same, for the railroad feeds (LIRR + MNR).
    app.state.railroad_feed_health = None
    # Same, for the single PATH bridge feed.
    app.state.path_feed_health = None
    # Same, for the NYC Ferry realtime feeds (VehiclePositions + TripUpdates,
    # polled as one all-or-nothing feed).
    app.state.ferry_feed_health = None
    # Every route a live subway group has served in this process that has no row in
    # feeds.SUBWAY_ROUTE_GROUPS (Amendment 1, Q1), route id to the groups that served it.
    # Empty until one appears, and latched: see the check in pollers._refresh_subways.
    app.state.subway_unmapped_routes = {}
    # Background warmups: static GTFS (each group retries on failure) and the bus
    # route index. Startup never waits on any of them.
    app.state.subway_static_task = asyncio.create_task(_warm_subway_static(app))
    app.state.railroad_static_task = asyncio.create_task(_warm_railroad_static(app))
    app.state.path_static_task = asyncio.create_task(_warm_path_static(app))
    app.state.ferry_static_task = asyncio.create_task(_warm_ferry_static(app))
    # NJT joins the warmup group on the same rung schedule. With credentials absent
    # this task reaches "not-configured" and RETURNS immediately, having made no
    # network call, so an unconfigured deployment costs one scheduled coroutine and
    # nothing else; the rest of the app is entirely unaffected either way.
    app.state.njt_static_task = asyncio.create_task(_warm_njt_static(app))
    # THE REFRESH WORKER (Release 2, Step 1): one task, one check at a time, NJ Transit's
    # alone until Step 4. It does nothing until the NJ Transit warmup has assigned the
    # first generation, and with no credentials there never is one, so an unconfigured
    # deployment's worker sleeps for the life of the process.
    app.state.static_refresh = static_refresh.RefreshWorker(app)
    app.state.static_refresh_task = asyncio.create_task(app.state.static_refresh.run())
    app.state.feed_poll_task = asyncio.create_task(_poll_feeds(app))
    # Service alerts poll on their own slower loop, independent of the position poll.
    app.state.alert_poll_task = asyncio.create_task(_poll_alerts(app))
    # Bus route geometry indexes in the background, so startup never waits on
    # the ~52 MB of borough GTFS zips; /api/bus-route reports until ready.
    app.state.bus_index_task = asyncio.create_task(bus_static.ensure_index())
    yield
    # Signal the build thread first: task.cancel() alone can't interrupt the
    # worker thread, and interpreter exit would block joining it otherwise.
    bus_static.stop()
    app.state.bus_index_task.cancel()
    app.state.feed_poll_task.cancel()
    app.state.alert_poll_task.cancel()
    # cancel() during a warmup's retry sleep raises CancelledError inside the
    # sleep, so shutdown never waits out a mid-retry backoff delay (whichever
    # STATIC_RETRY_SCHEDULE_S rung that attempt had reached).
    app.state.subway_static_task.cancel()
    app.state.railroad_static_task.cancel()
    app.state.path_static_task.cancel()
    app.state.ferry_static_task.cancel()
    # Cancelling an already-finished task (which the not-configured NJT warmup is,
    # almost immediately) is a no-op, and awaiting it below simply returns.
    app.state.njt_static_task.cancel()
    # A check's build runs in a worker thread, which cannot be stopped; cancelling the
    # worker abandons a build in flight at its await, and the thread finishes on its own.
    app.state.static_refresh_task.cancel()
    # Await all so cleanup (e.g. the poller's client close) finishes before
    # shutdown proceeds; the stop event bounds how long the build task runs.
    for task in (
        app.state.bus_index_task,
        app.state.feed_poll_task,
        app.state.alert_poll_task,
        app.state.subway_static_task,
        app.state.railroad_static_task,
        app.state.path_static_task,
        app.state.ferry_static_task,
        app.state.njt_static_task,
        app.state.static_refresh_task,
    ):
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="NYC Transit Live", version="0.3.0", lifespan=lifespan)

# Feed payloads (thousands of buses, ~450 KB of route geometry) are JSON that
# compresses ~5-10x; only bodies over ~1 KB are worth the CPU.
app.add_middleware(GZipMiddleware, minimum_size=1024)

# Content-Security-Policy for the frontend document. default-src 'self' locks every
# resource to same-origin (script-src inherits it, so it stays strict: every script
# is a same-origin file, no inline <script>, no CDN since H2 self-hosted Leaflet).
# The narrow relaxations, each justified:
#   - img-src: the OSM basemap tile origin (frontend/systems/shared.js) plus data:
#     (a common, low-risk allowance; no data: image is used today).
#   - connect-src 'self': the /api/* polling, all same-origin.
#   - style-src adds 'unsafe-inline'. Verified necessary: the app renders inline
#     style="" attributes in its popup/marker HTML (route colors, the arr-badge
#     backgrounds, the bus-bearing SVG rotation), and without 'unsafe-inline' the
#     browser refuses them ("Refused to apply inline style ..."). This relaxes only
#     STYLES, never scripts; tightening it would mean moving those inline styles to
#     classes or CSS custom properties, a rendering refactor left as a followup.
# NO HSTS: Railway terminates TLS, so the app must not assert transport policy above
# the platform.
_CSP = (
    "default-src 'self'; "
    "img-src 'self' data: https://tile.openstreetmap.org; "
    "connect-src 'self'; "
    "style-src 'self' 'unsafe-inline'"
)

# Security headers apply to the browser-rendered frontend (index.html and its static
# assets), not to the JSON APIs or FastAPI's own /docs: a document CSP is meaningless
# on a fetched JSON response and would needlessly break the CDN-backed Swagger UI.
_NON_FRONTEND_PREFIXES = ("/api", "/healthz", "/docs", "/redoc", "/openapi.json")

_SECURITY_HEADERS = {
    "Content-Security-Policy": _CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "geolocation=(), camera=(), microphone=()",
}


@app.middleware("http")
async def security_headers(request, call_next):
    """Set the frontend security headers (CSP + friends) on the HTML/static surface.
    The e2e static server (tests/e2e/serve.js) mirrors these exact values so the
    Playwright browser enforces the same CSP against the real app; keep them in sync."""
    response = await call_next(request)
    if not request.url.path.startswith(_NON_FRONTEND_PREFIXES):
        response.headers.update(_SECURITY_HEADERS)
    return response


# One APIRouter per concern (see routes/); each carries the full /api/* paths, so
# no prefix. Order does not matter (paths are disjoint); the static mount below is
# last so /api/* wins.
app.include_router(buses_routes.router)
app.include_router(subway_routes.router)
app.include_router(railroad_routes.router)
app.include_router(path_routes.router)
app.include_router(ferry_routes.router)
app.include_router(njt_routes.router)
app.include_router(airtrain_routes.router)
app.include_router(status_routes.router)


class RevalidatingStaticFiles(StaticFiles):
    """StaticFiles that asks the browser to revalidate every load.

    The frontend assets are unhashed (no build step) and served under stable
    names (index.html, helpers.js, map.js, style.css), so a long-lived cache
    would serve a stale bundle after a deploy (the symptom this fixes). With
    no-cache the browser keeps the file but revalidates via the ETag and
    Last-Modified StaticFiles already sets, so an unchanged file is a cheap 304
    and a deployed change is picked up immediately.
    """

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


# Mounted last so /api/* routes take priority; html=True serves index.html at /.
app.mount("/", RevalidatingStaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")

# The re-export surface: every name the tests reach on `main` after the wiring
# split, plus the app/lifespan/logger. Listed so ruff treats the re-export-only
# imports as used and so the module's public interface is explicit. `time`,
# `path_static`, `ferry_static`, `railroad_static`, `njt_static` are here because
# tests patch through them (monkeypatch.setattr(main.time, "time", ...),
# monkeypatch.setattr(main.ferry_static, "load_ferry_static", ...)).
__all__ = [
    "app",
    "lifespan",
    "logger",
    "time",
    "path_static",
    "ferry_static",
    "njt_static",
    "railroad_static",
    "STATIC_RETRY_S",
    "STATIC_RETRY_SCHEDULE_S",
    "FEED_STALE_AFTER_S",
    "ALERT_RETENTION_MAX_S",
    "fetch_vehicle_positions",
    "fetch_subway_trains",
    "fetch_railroad_trains",
    "fetch_path_trains",
    "fetch_ferry_data",
    "fetch_njt_trains",
    "fetch_service_alerts",
    "new_path_identity_state",
    "load_subway_stops",
    "load_subway_stations",
    "load_subway_route_shapes",
    "load_subway_station_routes",
    "load_subway_station_complexes",
    "_fresh_entry",
    "_fresh_alerts_entry",
    "fresh_alert_health",
    "_feed_age",
    "_note_failure",
    "_sanitize_upstream",
    "_serve_cached",
    "_require_filled_cache",
    "_static_endpoint_ready",
    "_set_static_status",
    "_warm_subway_static",
    "_warm_railroad_static",
    "_warm_path_static",
    "_warm_ferry_static",
    "_warm_njt_static",
    "_refresh_buses",
    "_refresh_subways",
    "_refresh_railroads",
    "_refresh_path",
    "_refresh_ferry",
    "_refresh_njt",
    "_refresh_alerts",
    "_poll_feeds",
    "_poll_alerts",
]
