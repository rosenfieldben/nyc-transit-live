#!/usr/bin/env node
/*
 * A06 (Medium): "Static schedules never refresh after successful startup", the FRONTEND sentence.
 * Reproduction of finding A06 of the 2026-10-12 audit (over main at 1e3e73d), rewritten on
 * claude/release2-step3-page-stamp-reload (Release 2, Step 3) to pin the page's repair for NJ
 * Transit, and again on claude/release2-step4c-stamps (Step 4c), where the server names the other
 * four systems' archives, to pin it for all ten loaders a live answer can name.
 *
 * THE AUDIT'S CLAIM, quoted from the report:
 *
 *     "Failure. Static warmups return when ready and are started once. File-age policies are
 *      checked during loading, not periodically in a long-running process. New schedules, trip
 *      IDs, routes and service-calendar expiry can therefore outlive the data loaded into
 *      memory. Frontend static loaders also stop after their first usable result."
 *
 *     "Repair. [...] Keep last-known-good data on failure and ensure browsers discover changed
 *      static generations. [...]"
 *
 * WHAT THIS SCRIPT MEASURES: the last sentence of the failure, and the repair's "ensure browsers
 * discover changed static generations". The backend half restates the 2026-09-05 F07; its
 * witnesses are f07_static_never_refreshes.py and, for NJ Transit, a06_njt_refresh_budget.py
 * (A06b) and a06_njt_refresh_evidence.py (A06c).
 *
 * BEFORE: the two lines this script printed until then (its records at fa45da7, VERIFIED, and at
 * 6224bd2, PARTLY) are printed at the end of every run.
 *
 * WHAT IS PRODUCTION CODE HERE.
 *   - THE PAGE: every first-party script frontend/index.html loads, read from its own <script>
 *     tags and run unmodified, in that order, in one node:vm context PER PAGE (three pages). Nothing
 *     calls a loader by name: the page's own boot starts the static loaders, its own retry helper
 *     paces them, its own polls carry the stamps, and its own reload refetches.
 *   - THE BACKEND'S POLICY: a contained Python probe (the 2026-09-05 _hermetic containment; no
 *     socket, no credential) drives the real ASGI app once, holding two generations of each of the
 *     six archives in turn, and reads what it does. Of each of the ten static endpoints: the cache
 *     header, validator and stamps of the bare URL, of the live `g`, of another `g`, of a
 *     conditional request, and of the `g` of the generation the rows were decoded under while a
 *     newer one is live (items 32 and 80). Of each envelope: which generation it names. Of each
 *     board: what it answers its rows' stamp, the live one's and, for a railroad's, the pair (items
 *     82 and 94). Of /api/alerts, over the real fetch and a stubbed transport: which generation it
 *     names after one poll and a swap (item 36), and after a swap made while one feed's response is
 *     still out (item 37). And of the railroads' two endpoints with Metro-North absent (item 79).
 *     The modelled server answers by that policy, so this script measures the step's backend half
 *     as well as its page, and each reading is a check of its own.
 *
 * WHAT IS INJECTED, AND NAMED AS SUCH.
 *   - THE SERVER'S DATA AND ITS CLOCK. The eleven static endpoints answer from tests/e2e/fixtures/
 *     api.js, the fixtures the e2e suite serves, every latitude tagged (a multiple of 1e-8 degrees,
 *     distinct per archive, table and version) so a coordinate on the map names its table and its
 *     version; and every route's name ends with its version. Each endpoint's first three requests
 *     are refused (503, 503, then an empty 200 that names no stamp).
 *   - THE FIRST WORLD, two pages on one HTTP cache, in simulated time:
 *         0 s        page 1 boots. Every archive at v1.
 *         60-360 s   the backend restarts (every endpoint 503) and loads the publications it held;
 *                    the deploy that restarted it changed AirTrain's file, to its v2.
 *         20-25 min  each archive's generation is swapped in the running process to v2, a minute
 *                    apart: NJ Transit's, the subway's, the LIRR's, Metro-North's, PATH's, the
 *                    ferry's. Each renumbers: NJ Transit's 2026-11-03's way (New York Penn 109 ->
 *                    105, Newark Penn 112 -> 107, 109 handed to North Elizabeth, Hoboken gone), the
 *                    others' the same made small (the station the rider follows gets a new id, and
 *                    its old one is handed to another station, its Annex). Every coordinate moves.
 *                    EACH POLL FAILS for twenty minutes, so each envelope keeps serving the rows it
 *                    decoded under v1: the rows' stamps trail the tables'.
 *         30 min     page 2 boots: within the hour of page 1's boot, inside that window.
 *         40-45 min  each archive's rows move, a minute apart, 5 s past the minute, between two of
 *                    each page's trains polls; and an open panel asks its board as they move (named
 *                    as injected below): its 409 moves the tables ahead of the vehicles on screen
 *                    until the page's next poll, item 33's window.
 *         1 h-13 h   both tabs hidden and offline, then back at 13 h and every hour after.
 *         13 h 30 m  the second swaps, to v3 (the same ids, moved again); the rows trail them by two
 *                    minutes and five seconds.
 *         25 h       the end.
 *     One more NJ Transit train (named as injected) dwells at New York Penn, 109 under v1 and 105
 *     from v2, so a link carried across tables would name North Elizabeth. /api/alerts carries one
 *     stop alert per system, always on the same id, which is another station from v2 on, in the
 *     numbering of the generation held at the server's last alerts fetch, modelled every minute at
 *     30 s past it.
 *   - THE SECOND WORLD (the design's 6.4), page 3 on a cache of its own: Metro-North's archive fails
 *     at boot, so it is absent from both railroad endpoints and from the railroads' envelope; its
 *     generation is assigned at t = 360 s and its first rows decoded five seconds later. Nothing
 *     else moves, and it ends at 15 min.
 *   - THE HTTP CACHE, modelled by URL under each response's Cache-Control and ETag: a max-age answer
 *     is reused while fresh; one with a validator is revalidated with If-None-Match, a 304 reusing
 *     the stored body; no-store, and no-cache without a validator, are never reused; a request with
 *     cache "reload" goes to the server.
 *   - THE CLOCK, THE TABS, NAVIGATION AND THE DEFERRAL APIs, as the first record modelled them:
 *     Date, setTimeout, setInterval, requestAnimationFrame (a frame a simulated minute),
 *     requestIdleCallback, queueMicrotask, scheduler.postTask and yield, performance and
 *     postMessage run on one fake clock, each page's timers its own; visibility, focus, page show
 *     and online events reach every listener; a navigation reboots its page and is counted. A
 *     window, navigator, L.Util or L.DomEvent member this script does not model is a GUARDED
 *     stand-in, and a function handed to one fails a setup check.
 *   - LEAFLET AND THE DOM are permissive stand-ins, except the layers: L.map, L.layerGroup,
 *     L.marker, L.circleMarker and L.polyline are TRACKED, each with its coordinates and the groups
 *     holding it, so "drawn now" is a question this script answers (a layer is drawn when a chain
 *     of groups holding it reaches the map), beside "drawn ever", every tagged latitude handed to
 *     any Leaflet call.
 *   - A RIDER'S BOARD: pages 1 and 2 open their station panel on New York Penn (page 1 at 6 min 40 s,
 *     after the restart; page 2 two minutes after its boot), close the panel as the rider leaves at
 *     1 h, reopen it at 13 h 20 m and close it at 14 h, so the panel asks for the board on its own
 *     cadence across both swaps. As each other archive's rows move page 1's rider is looking at that
 *     archive's station, and goes back to New York Penn after the last. Page 3's is on Jamaica. As
 *     the rows move the open board is asked once more by its own refresh (fetchPanelArrivals).
 *
 * WHAT TURNS IT RED. Each policy above read otherwise. For each of the ten loaders, a page that does
 * not ask once, at the stamped URL, each time its rows' stamp moves; for each archive, a changed
 * coordinate not drawn or a replaced one still drawn, an entry for a station its generation lacks, a
 * board URL without its own archive's stamp, a vehicle wearing a name or a track of another version
 * than its rows' while the two differ (and, for NJ Transit, a link drawn or a join that would give a
 * glide a stop of another table's), an alert joined across stamps or to a station its publisher did not mean, a board
 * asked without ?g= or read as another station's, a panel left on an old id, and a second page that
 * draws a cached table. A page that joined nothing at all: every such count has a control, taken by
 * the same reading while the stamps agree. In the second world, Metro-North not drawn after the first
 * poll that names it, or the LIRR disturbed. An AirTrain asked again, or not revalidated at a load.
 * And, as setup failures, any page error or console warning, a function handed to a guarded stand-in,
 * a tag collision, a stray or unclassified request, a page that stopped polling or navigated, or a
 * probe that could not read the backend.
 *
 * WHAT IT DOES NOT SHOW: that a system's marks are redrawn when its reloaded table lands (item 99;
 * reload.spec.js, R3k), a publication that draws no line (item 96; R3i, R3q), and the server's own
 * alerts wake (item 85; test_alerts_wake.py).
 *
 * HERMETIC: no socket (fetch is the stub below; the probe uses httpx's ASGI and mock transports
 * inside the containment), no credential, no wall clock in any measurement, nothing written to the
 * repository. About 20 s.
 *
 * RUN IT (from the repository root; PY names the Python with backend/requirements-dev.txt, as
 * run_all.sh's does, else backend/.venv/bin/python, else python3 on PATH):
 *     node docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs
 * Exits 0 while the record matches the code, 1 when it does not.
 *
 * RECORDED DISPOSITION: FIXED (claude/release2-step4c-stamps). Ten of the eleven loaders follow a
 * swap of their archive in an open page. AirTrain's is the eleventh, and is what it is on purpose:
 * its endpoint is stamped, a page load revalidates it, and no live answer names it, since its file is
 * in the repository and changes only with a deploy.
 */

import vm from "node:vm";
import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { spawnSync } from "node:child_process";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const REPO = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..", "..", "..");
const FIX = createRequire(import.meta.url)(path.join(REPO, "tests/e2e/fixtures/api.js"));

const BEFORE = [
  "DISPOSITION: VERIFIED  All 11 frontend static loaders retried through 3 refusals, took 1 usable answer each," +
  " then made 0 requests in 25 simulated hours while the backend restarted into a changed, announced publication" +
  " at t = 360 s, the tab came back 13 times and the page polled /api/subways 6001 times; 0 of the changed" +
  " coordinates reached the map. (fa45da7, before Release 2's Step 3)",
  "DISPOSITION: PARTLY  NJ Transit's 2 loaders followed both swaps of its generation in an open page, 1 request" +
  " each per stamp at the stamped URL, drawing every changed coordinate and none of a replaced table; a page loaded" +
  " within the hour revalidated and drew the new table; nothing joined across stamps. The other 9 loaders: no stamp" +
  " named, unchanged by rule until Step 4. Page 1 polled /api/subways 6001 times and came back 13 times." +
  " (6224bd2, before Step 4c)",
];

/* ==== THE BACKEND'S POLICY, read from the real app (see the docstring) ==== */
const PROBE_SOURCE = String.raw`
import asyncio, json, os, sys, tempfile, zipfile
from dataclasses import replace
from pathlib import Path
REPO = Path(sys.argv[1])
sys.path.insert(0, str(REPO / "docs" / "reviews" / "audit-2026-09-05"))
import _hermetic
_hermetic.contain()
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "backend" / "tests"))
import httpx
import airtrain_static
import held_generations
import main as app_module
import njt_auth
import njt_static
import pollers
import static_generations
import static_refresh
from google.transit import gtfs_realtime_pb2
_hermetic.verify(announce=False)
app = app_module.app
A, B = "a1" * 32, "b2" * 32
FIVE = ["subway", "railroad_LIRR", "railroad_MNR", "path", "ferry"]
ARCHIVES = FIVE + ["njt"]
ENDPOINTS = {
    "/api/subway-routes": ["subway"], "/api/subway-stops": ["subway"],
    "/api/railroad-routes": ["railroad_LIRR", "railroad_MNR"], "/api/railroad-stops": ["railroad_LIRR", "railroad_MNR"],
    "/api/path-routes": ["path"], "/api/path-stops": ["path"], "/api/ferry-routes": ["ferry"], "/api/ferry-stops": ["ferry"],
    "/api/njt-routes": ["njt"], "/api/njt-stops": ["njt"],
}
ENVELOPE = {"subway": "/api/subways", "railroad_LIRR": "/api/railroads", "railroad_MNR": "/api/railroads",
            "path": "/api/path", "ferry": "/api/ferry", "njt": "/api/njt-trains"}
ALERTS = {"subway": "subway", "LIRR": "railroad_LIRR", "MNR": "railroad_MNR", "ferry": "ferry", "njt": "njt"}

# The six archives' generations, A's: NJ Transit's built from its committed fixture, the others holding one
# station and one line each (held_generations, the shared setup helper).
gtfs = REPO / "backend" / "tests" / "fixtures" / "njt_gtfs"
archive = Path(tempfile.mkdtemp()) / "njt.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
    for member in sorted(gtfs.glob("*.txt")):
        zf.writestr(zipfile.ZipInfo(member.name, date_time=(2026, 9, 1, 0, 0, 0)), member.read_bytes())
app.state.static = {}
one = {"1": {"id": "1", "name": "One", "lat": 40.7, "lon": -73.9}}
line = [{"id": "L", "name": "Line", "color": "112233", "text_color": "FFFFFF", "shape": [[[40.7, -73.9], [40.8, -73.9]]]}]
rail = [{"route": "L", "name": "Line", "color": "112233", "text_color": "FFFFFF", "polylines": [[[40.7, -73.9], [40.8, -73.9]]]}]
held_generations.hold(
    app.state, **dict.fromkeys(static_generations.GROUPS, "ready"),
    subway_stops=one, subway_stations=one, subway_routes=[{"route": "1", "polylines": [[[40.7, -73.9], [40.8, -73.9]]]}],
    railroad_stops={"LIRR": one, "MNR": one}, railroad_routes={"LIRR": rail, "MNR": rail},
    path_stops=one, path_routes=line, ferry_stops={"1": {**one["1"], "wheelchair": False}}, ferry_routes=line)
gen = njt_static.build_njt_generation(archive, clock=lambda: 1.0)
static_refresh.assign_njt(app, gen, now=2.0)
of_a = {a: replace(g, identity=replace(g.identity, content=A)) for a, g in app.state.static.items()}
of_b = {a: replace(g, identity=replace(g.identity, content=B)) for a, g in of_a.items()}


def held(generations):
    app.state.static = {**app.state.static, **generations}


def rows_under(generations):
    """What each archive's poll records when it stores rows decoded under these generations."""
    app.state.rows_generations = {a: generations[a] for a in FIVE if a in generations}
    app.state.njt_rows_generation = generations.get("njt")


held(of_a)
rows_under(of_a)
app.state.feed_cache = {}
for key in ("subways", "railroads", "path", "ferry", "njt"):
    app.state.feed_cache[key] = app_module._fresh_entry()
    app.state.feed_cache[key].update(data=[], fetched_at=1.0, feed_timestamp=1.0, error=None)
for name in ("subway_arrivals", "railroad_arrivals", "path_arrivals", "ferry_arrivals", "njt_arrivals"):
    setattr(app.state, name, {})
app.state.alerts_cache = app_module._fresh_alerts_entry()
app.state.alerts_cache.update(alerts=[], fetched_at=1.0, health={})
payload, sha = airtrain_static.read_airtrain()
app.state.airtrain, app.state.airtrain_read = payload, (payload, sha)
njt_stop = next(iter(gen.stops))
BOARD = {"subway": "/api/subway-arrivals/1", "railroad_LIRR": "/api/railroad-arrivals/LIRR/1",
         "railroad_MNR": "/api/railroad-arrivals/MNR/1", "path": "/api/path-arrivals/1", "ferry": "/api/ferry-arrivals/1",
         "njt": "/api/njt-arrivals/" + njt_stop}
HEX = {"a": A[:16], "b": B[:16]}


def g_of(archives, letters):
    return "-".join(HEX[letter] for _, letter in zip(archives, letters, strict=True))


def names(r):
    """Which generation of each archive the header names, as letters in its own order, or null."""
    header = r.headers.get("x-static-generations")
    letters = {v: k for k, v in HEX.items()}
    return None if header is None else {part.split("=")[0]: letters.get(part.split("=")[1], "?") for part in header.split(", ")}


def seen(r):
    return {"status": r.status_code, "cache_control": r.headers.get("cache-control"),
            "etag": r.headers.get("etag") is not None, "names": names(r)}


feed = gtfs_realtime_pb2.FeedMessage()
feed.header.gtfs_realtime_version = "2.0"
EMPTY_FEED = feed.SerializeToString()
os.environ[njt_auth.USERNAME_VAR] = os.environ[njt_auth.PASSWORD_VAR] = "a06-probe"


async def njt_alerts(_url, _form=None, **_more):
    return EMPTY_FEED


njt_auth.njt_post = njt_alerts


async def alerts_poll(meanwhile=None):
    """One real alerts poll over a stubbed transport (nothing is sent). With meanwhile, the bus feed's response is
    held until every other system's has arrived and meanwhile has run."""
    out, go_on, arrived = asyncio.Event(), asyncio.Event(), []

    async def answer(request):
        if meanwhile is not None and "bus" in str(request.url):
            out.set()
            await go_on.wait()
        arrived.append(str(request.url))
        return httpx.Response(200, content=EMPTY_FEED)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        poll = asyncio.create_task(pollers._refresh_alerts(app, client))
        if meanwhile is not None:
            await out.wait()
            for _ in range(200):
                await asyncio.sleep(0)
            assert len(arrived) == 4, arrived
            meanwhile()
            go_on.set()
        await poll


async def go():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://probe", headers={"accept-encoding": "identity"}) as c:
        out = {"static": {}, "alone": {}, "envelope": {}, "board": {}, "alerts_poll": {}, "alerts_arrival": {}}

        async def alerts_named():
            named = (await c.get("/api/alerts")).json().get("static_generations") or {}
            return {system: {A[:16]: "a", B[:16]: "b"}.get(named.get(archive)) for system, archive in ALERTS.items()}

        # UNDER A, the rows' and the live generation: the bare URL, the live g, another g, a conditional request.
        for path, archives in ENDPOINTS.items():
            bare = await c.get(path)
            etag = bare.headers.get("etag")
            out["static"][path] = {
                "bare": seen(bare), "live": seen(await c.get(path + "?g=" + g_of(archives, "a" * len(archives)))),
                "other": seen(await c.get(path + "?g=ffffffffffffffff")),
                "conditional": (await c.get(path, headers={"if-none-match": etag})).status_code if etag else None}
        air = await c.get("/api/airtrain")
        air_etag = air.headers.get("etag")
        air_named = air.headers.get("x-static-generations")
        out["static"]["/api/airtrain"] = {
            "bare": {**seen(air), "names": {"airtrain": "a"} if air_named else None},
            "conditional": (await c.get("/api/airtrain", headers={"if-none-match": air_etag})).status_code if air_etag else None}
        # ITEM 36: one alerts poll under A, then B promoted: which does /api/alerts name?
        await alerts_poll()
        held(of_b)
        out["alerts_poll"] = {s: {"a": "fetch", "b": "answer"}.get(v) for s, v in (await alerts_named()).items()}
        # UNDER B, THE ROWS STILL A'S: the rows' g (item 32), the envelopes, the boards.
        for path, archives in ENDPOINTS.items():
            out["static"][path]["rows"] = seen(await c.get(path + "?g=" + g_of(archives, "a" * len(archives))))
        for archive, path in ENVELOPE.items():
            named = (await c.get(path)).json().get("static_generations") or {}
            out["envelope"][archive] = {A[:16]: "a", B[:16]: "b"}.get(named.get(archive))
        for archive, path in BOARD.items():
            asked = {"own": HEX["a"], "stale": HEX["b"]}
            if archive.startswith("railroad"):
                asked["pair"] = g_of(ENDPOINTS["/api/railroad-stops"], "ab" if archive.endswith("LIRR") else "ba")
            out["board"][archive] = {how: (await c.get(path + "?g=" + g)).status_code for how, g in asked.items()}
        # ITEM 37: every stamped system's response arrives under A, B is promoted while the bus's is still out.
        held(of_a)
        await alerts_poll(meanwhile=lambda: held(of_b))
        out["alerts_arrival"] = {s: {"a": "arrival", "b": "gather"}.get(v) for s, v in (await alerts_named()).items()}
        # ONE RAILROAD ALONE: what its two answers name while Metro-North holds no schedule.
        app.state.static = {k: v for k, v in of_a.items() if k != "railroad_MNR"}
        rows_under({k: v for k, v in of_a.items() if k != "railroad_MNR"})
        for path in ("/api/railroad-routes", "/api/railroad-stops"):
            r = await c.get(path)
            out["alone"][path] = {**seen(r), "systems": sorted({row["system"] for row in r.json()})}
        print("PROBE " + json.dumps(out))


asyncio.run(go())
`;

function readBackendPolicy() {
  const local = path.join(REPO, "backend/.venv/bin/python");
  const py = process.env.PY || (fs.existsSync(local) ? local : "python3");
  const run = spawnSync(py, ["-I", "-B", "-c", PROBE_SOURCE, REPO], { encoding: "utf8", timeout: 180_000 });
  const line = (run.stdout || "").split("\n").find((l) => l.startsWith("PROBE "));
  if (!line) {
    const tail = (run.stderr || String(run.error || "")).trim().split("\n").slice(-3).join(" | ");
    return { error: `${py}: exit ${run.status}; ${tail}` };
  }
  return JSON.parse(line.slice("PROBE ".length));
}
const POLICY = readBackendPolicy();

/* ==== THE WORLD ==== */
// The six archives a live answer names: the entries' key prefix, the loaders' two endpoints, the feed that carries
// its rows, its alert system (PATH has none), the station a rider follows, and what its first station's id becomes.
const ARCHIVES = {
  njt: { key: "NJT", stops: "/api/njt-stops", routes: "/api/njt-routes", feed: "/api/njt-trains", alerts: "njt", station: "New York Penn Station" },
  subway: { key: "subway", stops: "/api/subway-stops", routes: "/api/subway-routes", feed: "/api/subways", alerts: "subway", station: "Times Sq-42 St", id: ["127", "128"] },
  railroad_LIRR: { key: "LIRR", stops: "/api/railroad-stops", routes: "/api/railroad-routes", feed: "/api/railroads", alerts: "LIRR", station: "Jamaica", id: ["12", "13"] },
  railroad_MNR: { key: "MNR", stops: "/api/railroad-stops", routes: "/api/railroad-routes", feed: "/api/railroads", alerts: "MNR", station: "Grand Central", id: ["1", "2"] },
  path: { key: "PATH", stops: "/api/path-stops", routes: "/api/path-routes", feed: "/api/path", alerts: null, station: "World Trade Center", id: ["26734", "26735"] },
  ferry: { key: "ferry", stops: "/api/ferry-stops", routes: "/api/ferry-routes", feed: "/api/ferry", alerts: "ferry", station: "Wall St/Pier 11", id: ["18", "19"] },
};
const NAMES = Object.keys(ARCHIVES);
const FOUR = NAMES.filter((a) => a !== "njt"); // the subway's, the two railroads', PATH's and the ferry's: Step 4c's
const AIRTRAIN = "/api/airtrain";
// Each static endpoint's archives, in the order its header and its `g` name them.
const STATIC = { [AIRTRAIN]: ["airtrain"] };
for (const name of NAMES) for (const table of ["stops", "routes"]) (STATIC[ARCHIVES[name][table]] ??= []).push(name);
const TEN = Object.keys(STATIC).filter((u) => u !== AIRTRAIN);
const tableOf = (url) => (/-stops$/.test(url) ? "stops" : "routes");
const FIXTURE = { njt: ["njtStops", "njtRoutes"], subway: ["subwayStops", "subwayRoutes"], railroad_LIRR: ["railroadStops", "railroadRoutes"],
  railroad_MNR: ["railroadStops", "railroadRoutes"], path: ["pathStops", "pathRoutes"], ferry: ["ferryStops", "ferryRoutes"] };
const LIVE = { "/api/buses": "buses", "/api/subways": "subways", "/api/railroads": "railroads", "/api/path": "path",
  "/api/ferry": "ferry", "/api/njt-trains": "njt", "/api/alerts": "alerts" };
const BOARDS = { subway: "subwayArrivals", railroad: "railroadArrivals", path: "pathArrivals", ferry: "ferryArrivals", njt: "njtArrivals" };
function boardOf(url) {
  const m = /^\/api\/(subway|railroad|path|ferry|njt)-arrivals\/(?:(LIRR|MNR)\/)?([^/]+)$/.exec(url);
  return m && { kind: m[1], archive: m[2] ? `railroad_${m[2]}` : m[1], id: decodeURIComponent(m[3]) };
}
const ORIGIN = "http://localhost";
const MIN = 60_000;
const HOUR = 60 * MIN;
const [RESTART, BACK] = [60_000, 360_000];
// The archives swap a minute apart, in NAMES' order, and each one's rows move 5 s past a minute, between two of each
// page's trains polls (every 15 s from its boot), so a board asked as they move is answered 409 before the next trains
// poll (item 33's window).
const at = (base) => (archive) => base + NAMES.indexOf(archive) * MIN;
const [SWAP1, ROWS1] = [at(20 * MIN), at(40 * MIN + 5_000)];
const PAGE2 = 30 * MIN;
const [SWAP2, ROWS2] = [at(13 * HOUR + 30 * MIN), at(13 * HOUR + 32 * MIN + 5_000)];
const ALL_ROWS1 = ROWS1(NAMES.at(-1));
const END = 25 * HOUR;
const FRAME_MS = MIN;
const STAMP = Object.fromEntries([...NAMES, "airtrain"].map((name, i) =>
  [name, Object.fromEntries([1, 2, 3].map((v) => [v, `5150aa${v}${v}c0ff${i}${i}0${v}`]))]));
const HIDE = ["visibilitychange", "blur", "freeze", "pagehide", "offline"];
const SHOW = ["online", "resume", "pageshow", "visibilitychange", "focus"];
let now = 0; // fake ms since FROZEN_MS

// THE FIRST WORLD: every archive's generation swapped twice in the running process, its rows trailing each swap; a
// restart that reloads the same publications; and a deploy, with that restart, that changes AirTrain's file.
const FIRST = {
  board: "njt", cache: new Map(), count: new Map(),
  held: (a) => (a === "airtrain" ? (now < BACK ? 1 : 2) : now < SWAP1(a) ? 1 : now < SWAP2(a) ? 2 : 3),
  rows: (a) => (now < ROWS1(a) ? 1 : now < ROWS2(a) ? 2 : 3),
  heldAt: (a, t) => (t < SWAP1(a) ? 1 : t < SWAP2(a) ? 2 : 3),
  down: () => now >= RESTART && now < BACK,
};
// THE SECOND WORLD (the design's 6.4): Metro-North's archive fails at boot and loads at t = 360 s; nothing else moves.
const [ASSIGNED, DECODED, WORLD2_END] = [360_000, 365_000, 15 * MIN];
const absent = (from) => (a) => (a === "railroad_MNR" && now < from ? null : 1);
const SECOND = {
  board: "railroad_LIRR", cache: new Map(), count: new Map(),
  held: absent(ASSIGNED), rows: absent(DECODED), heldAt: () => 1, down: () => false,
};

// EACH ARCHIVE'S THREE PUBLICATIONS. NJ Transit's v2 is 2026-11-03's renumbering; the others' v2 is that shape made
// small: the station the rider follows gets a new id, and its old id is handed to another, its Annex. v3 keeps v2's ids.
// Every version's coordinates move, and every route's name says which version it is of.
const NJT_V2_IDS = { 109: "105", 112: "107" };
function stopsAt(archive, v) {
  const rows = FIX[FIXTURE[archive][0]]().filter((s) => !s.system || `railroad_${s.system}` === archive);
  const shift = (s) => ({ ...s, lat: s.lat + 0.05 * (v - 1) });
  if (v === 1) return rows;
  if (archive === "njt") {
    const moved = rows.filter((s) => NJT_V2_IDS[s.id]).map((s) => shift({ ...s, id: NJT_V2_IDS[s.id] }));
    return [...moved, shift({ id: "109", name: "North Elizabeth", lat: 40.695, lon: -74.2155, routes: ["9"] })];
  }
  const { id: [was, is], station } = ARCHIVES[archive];
  const theirs = rows.find((s) => s.id === was);
  return [...rows.map((s) => shift(s.id === was ? { ...s, id: is } : s)), shift({ ...theirs, name: `${station} Annex`, lat: theirs.lat + 0.02 })];
}
const routesAt = (archive, v) => mapLats(FIX[FIXTURE[archive][1]]().filter((r) => !r.system || `railroad_${r.system}` === archive), (lat) => lat + 0.05 * (v - 1))
  .map((r) => (r.name == null ? r : { ...r, name: `${r.name} v${v}` }));

/* ==== OBSERVATION: tagged latitudes ==== */
const tags = new Map(); // tagged latitude -> "archive table vN"
const collisions = [];
const drawnEver = new Map(); // "archive table vN" -> latitudes handed to Leaflet
function isPair(v) {
  return Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === "number");
}
function mapLats(v, f) {
  return isPair(v) ? [f(v[0]), v[1]] : Array.isArray(v) ? v.map((x) => mapLats(x, f))
    : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) =>
      [k, k === "lat" && typeof x === "number" ? f(x) : mapLats(x, f)])) : v;
}
const PUB = {};
const publish = (label, i, raw) => {
  PUB[label] = mapLats(raw, (lat) => {
    const tagged = lat + i * 1e-8;
    if (tags.has(tagged) && tags.get(tagged) !== label) collisions.push(tagged);
    tags.set(tagged, label);
    return tagged;
  });
};
let nth = 0;
for (const name of NAMES) for (const v of [1, 2, 3]) {
  publish(`${name} stops v${v}`, ++nth, stopsAt(name, v));
  publish(`${name} routes v${v}`, ++nth, routesAt(name, v));
}
for (const v of [1, 2]) publish(`airtrain all v${v}`, ++nth, mapLats(FIX.airtrain(), (lat) => lat + 0.05 * (v - 1)));
const tagsOf = (label) => [...tags].filter(([, l]) => l === label).map(([lat]) => lat);
function watch(v, depth = 0) {
  if (typeof v === "number" && tags.has(v)) drawnEver.set(tags.get(v), (drawnEver.get(tags.get(v)) ?? 0) + 1);
  else if (depth < 6 && v && typeof v === "object" && !v.__tracked) for (const x of Object.values(v)) watch(x, depth + 1);
}

/* ==== THE SERVER, under the backend's own policy ==== */
const bodyHash = (body) => crypto.createHash("sha256").update(JSON.stringify(body)).digest("hex").slice(0, 16);
const restamp = (v) => (Array.isArray(v) ? v.map(restamp) : !v || typeof v !== "object" ? v
  : Object.fromEntries(Object.entries(v).map(([k, x]) => [k,
    typeof x === "number" && /(_at|_time|timestamp)$/.test(k) ? x + Math.floor(now / 1000) : restamp(x)])));
// One stop alert per system, always on the same id: the followed station's under v1, and from v2 the station that id
// was handed to. Its header names the station its publisher means.
const OLD_ID = (archive) => (archive === "njt" ? "109" : ARCHIVES[archive].id[0]);
const MEANT = (archive, v) => stopsAt(archive, v).find((s) => s.id === OLD_ID(archive)).name;
const STOP_ALERT = (archive, v) => ({
  id: `${archive}-stop-v${Math.min(v, 2)}`, system: ARCHIVES[archive].alerts, header: `${MEANT(archive, v)} platforms closed`,
  description: null, effect: "NO_SERVICE", cause: "MAINTENANCE", routes: [], stops: [OLD_ID(archive)],
  starts_at: FIX.FROZEN_S - 600, ends_at: null,
});
const ALERTED = NAMES.filter((a) => ARCHIVES[a].alerts);
const gOf = (archives, version) => archives.map((a) => STAMP[a][version(a)]).join("-");
function staticAnswer(world, url, ifNoneMatch) {
  const [u, query] = url.split("?");
  const g = new URLSearchParams(query ?? "").getAll("g");
  const n = world.count.get(u) ?? 0;
  world.count.set(u, n + 1);
  if (world.down() || n < 2) return { status: 503, body: { detail: "warming" }, head: {}, refused: true };
  if (n === 2) return { status: 200, body: [], head: { "cache-control": "no-cache" }, refused: true };
  const policy = POLICY.static[u];
  const archives = STATIC[u].filter((a) => world.held(a) != null);
  const live = (a) => world.held(a);
  const rows = (a) => (u === AIRTRAIN ? live(a) : world.rows(a) ?? live(a));
  // ITEMS 32 AND 80, WHERE THE PROBE READ THEM: the `g` of the generations the rows were decoded under, system by
  // system, while they are not the live ones, answered with theirs under their own stamps.
  const named = (letter) => !!policy.rows?.names && Object.values(policy.rows.names).every((v) => v === letter);
  const kind = !g.length ? "bare" : g.length === 1 && g[0] === gOf(archives, live) ? "live"
    : g.length === 1 && g[0] === gOf(archives, rows) && named("a") ? "rows" : "other";
  const version = kind === "rows" ? rows : live;
  const body = structuredClone(u === AIRTRAIN ? PUB[`airtrain all v${live("airtrain")}`]
    : archives.flatMap((a) => PUB[`${a} ${tableOf(u)} v${version(a)}`]));
  const rule = policy[kind] ?? policy.bare;
  const etag = rule.etag ? `"${gOf(archives, version)}.${bodyHash(body)}"` : null;
  const head = { "cache-control": rule.cache_control, ...(etag && { etag }),
    ...(rule.names && { "x-static-generations": archives.map((a) => `${a}=${STAMP[a][version(a)]}`).join(", ") }) };
  const versions = Object.fromEntries(archives.map((a) => [a, version(a)]));
  const matches = etag && ifNoneMatch && ifNoneMatch.split(",").some((t) => t.trim().replace(/^W\//, "") === etag);
  if (matches && policy.conditional === 304) return { status: 304, body: null, head, versions };
  return { status: 200, body, head, versions };
}
// The generation an envelope or a board names for its rows, where the probe read that it does.
const stampsOf = (world, archives) => {
  const out = Object.fromEntries(archives.filter((a) => POLICY.envelope[a] && world.rows(a) != null).map((a) =>
    [a, STAMP[a][POLICY.envelope[a] === "a" ? world.rows(a) : world.held(a)]]));
  return Object.keys(out).length ? { static_generations: out } : {};
};
function serverAnswer(world, url, ifNoneMatch) {
  const [u, query] = url.split("?");
  if (STATIC[u]) return staticAnswer(world, url, ifNoneMatch);
  const live = { "cache-control": "no-store" };
  if (world.down() && (LIVE[u] || boardOf(u))) return { status: 503, body: { detail: "warming" }, head: {} };
  if (u === "/api/alerts") {
    // THE SERVER'S ALERTS POLL, every minute at 30 s past it: the alerts it serves are its last fetch's, numbered as
    // the generation it held then. AlertFeed names that generation where the probe read item 36's rule, and the one
    // held as it answers where it did not. (An assignment starts a fetch at once since Step 4c, item 85, which is the
    // server's own business and narrows the window this world keeps open.)
    const fetchedAt = Math.floor((now - 30_000) / MIN) * MIN + 30_000;
    const held = {}, stamps = {};
    const alerts = ALERTED.filter((a) => world.held(a) != null).map((a) => {
      held[a] = world.heldAt(a, fetchedAt);
      const policy = POLICY.alerts_poll[ARCHIVES[a].alerts];
      if (policy) stamps[a] = STAMP[a][policy === "fetch" ? held[a] : world.held(a)];
      return STOP_ALERT(a, held[a]);
    });
    return { status: 200, body: { ...restamp(FIX.alerts()), alerts, ...(Object.keys(stamps).length && { static_generations: stamps }) }, head: live, held };
  }
  const board = boardOf(u);
  if (board) {
    const g = new URLSearchParams(query ?? "").getAll("g");
    const rows = world.rows(board.archive) ?? world.held(board.archive);
    const own = STAMP[board.archive][rows];
    if (POLICY.board[board.archive].stale === 409 && g.length && (g.length !== 1 || g[0] !== own)) {
      return { status: 409, body: { detail: "stale" }, head: { ...live, "x-static-generations": `${board.archive}=${own}` }, rows };
    }
    const stop = stopsAt(board.archive, rows).find((s) => s.id === board.id);
    if (!stop) return { status: 404, body: { detail: `Unknown stop ${board.id}.` }, head: {}, rows };
    const body = { ...restamp(FIX[BOARDS[board.kind]]()), stop_id: board.id, stop_name: stop.name, ...stampsOf(world, [board.archive]) };
    if (board.kind === "subway") body.station_id = board.id;
    return { status: 200, body, head: live, rows, named: stop.name };
  }
  if (!LIVE[u]) return null;
  const archives = NAMES.filter((a) => ARCHIVES[a].feed === u);
  const rows = Object.fromEntries(archives.map((a) => [a, world.rows(a)]));
  const body = { ...restamp(FIX[LIVE[u]]()), ...stampsOf(world, archives) };
  if (u === "/api/railroads") body.data = body.data.filter((t) => rows[`railroad_${t.system}`] != null);
  if (u === "/api/njt-trains") {
    // Hoboken is gone from v2 on: its dwelling train is at Newark Penn, 107, instead. The train heading for 109 heads
    // for North Elizabeth under v2, which is what 109 names then.
    if (rows.njt > 1) for (const t of body.trains) if (t.stop_id === "12") t.stop_id = "107";
    // A train dwelling at New York Penn (named as injected), at the id its rows' generation gives it: 109 under v1,
    // which v2 hands to North Elizabeth, and 105 from v2. Its link is item 33's case.
    body.trains.push({ ...body.trains.find((t) => t.id === "NJ_6633"), id: "NJ_A06", trip_id: "NJ_A06", train_num: "A06",
      route_id: "9", headsign: "Trenton", stop_id: rows.njt > 1 ? "105" : "109", stop_name: "New York Penn Station",
      latitude: 40.750568, longitude: -73.993519 });
  }
  return { status: 200, body, head: live, rows };
}

/* ==== THE HTTP CACHE A WORLD'S PAGES SHARE ==== */
const cacheStats = { hits: 0, revalidated: 0, notModified: 0 };
function storeable(answer) {
  const cc = answer.head["cache-control"] ?? "";
  if (answer.status !== 200 || /no-store/.test(cc)) return null;
  const maxAge = /no-cache/.test(cc) ? 0 : Number((/max-age=(\d+)/.exec(cc) ?? [])[1] ?? 0);
  if (!maxAge && !answer.head.etag) return null;
  return { body: answer.body, head: answer.head, storedAt: now, maxAge, etag: answer.head.etag ?? null, versions: answer.versions };
}
function viaCache(world, url, init) {
  const stored = init.cache === "reload" ? null : world.cache.get(url);
  if (stored && stored.maxAge > 0 && now - stored.storedAt < stored.maxAge * 1000) {
    cacheStats.hits += 1;
    return { ...stored, status: 200, fromCache: true };
  }
  const answer = serverAnswer(world, url, stored?.etag ?? null);
  if (!answer) return null;
  if (stored?.etag) cacheStats.revalidated += 1;
  if (answer.status === 304 && stored) {
    cacheStats.notModified += 1;
    const refreshed = { ...stored, head: { ...stored.head, ...answer.head }, storedAt: now };
    world.cache.set(url, refreshed);
    return { ...refreshed, status: 200, server: true, notModified: true };
  }
  const keep = storeable(answer);
  if (keep) world.cache.set(url, keep);
  return { ...answer, server: true };
}

/* ==== LEAFLET: permissive stand-ins, the layers tracked ==== */
function standIn(onCall, onSet) {
  const own = new Map();
  return new Proxy(function () {}, {
    get: (_t, key) => (key === "then" ? undefined : key === Symbol.toPrimitive ? () => ""
      : key === Symbol.iterator ? function* () {} : key === "length" ? 0
        : own.has(key) ? own.get(key) : own.set(key, standIn(onCall)).get(key)),
    // A function stored on a stand-in is handed to it, as one passed in a call is.
    set: (_t, key, value) => (onSet?.(key, value), typeof value === "function" && onCall?.([value]),
      own.set(key, value) !== null),
    apply: (_t, _self, args) => { onCall?.(args); return standIn(onCall); },
    construct: (_t, args) => { onCall?.(args); return standIn(onCall); },
  });
}
const tracked = new Set();
function trackedLayer(kind, coords, page) {
  const self = { kind, coords, page, parents: new Set(), members: new Set(), props: new Map() };
  const methods = {
    addTo(target) { target.addLayer(proxy); return proxy; },
    remove() { for (const p of [...self.parents]) p.removeLayer(proxy); return proxy; },
    addLayer(layer) { self.members.add(layer); if (layer && layer.__tracked) layer.__self.parents.add(proxy); return proxy; },
    removeLayer(layer) { self.members.delete(layer); if (layer && layer.__tracked) layer.__self.parents.delete(proxy); return proxy; },
    hasLayer(layer) { return self.members.has(layer); },
    getLayers() { return [...self.members]; },
    clearLayers() { for (const layer of [...self.members]) methods.removeLayer(layer); return proxy; },
    eachLayer(fn) { for (const layer of [...self.members]) fn(layer); return proxy; },
    getLatLng() {
      const c = self.coords;
      return Array.isArray(c) ? { lat: c[0], lng: c[1] } : { lat: c?.lat, lng: c?.lng ?? c?.lon };
    },
    setLatLng(ll) { watch(ll); self.coords = Array.isArray(ll) ? ll : [ll.lat, ll.lng]; return proxy; },
    getLatLngs() { return self.coords; },
  };
  // ANY OTHER MEMBER is the permissive stand-in's, except that calling it returns the layer, as
  // Leaflet's fluent API does (bindPopup, on, setIcon, setStyle ... return `this`), so a chain
  // keeps the layer it started from; and a member the page set is read back as it set it.
  const fallback = standIn(watch);
  const member = (key) => new Proxy(function () {}, {
    get: (_t, k) => fallback[key][k],
    apply: (_t, _self, args) => { fallback[key](...args); return proxy; },
  });
  const proxy = new Proxy(function () {}, {
    get: (_t, key) => (key === "__tracked" ? true : key === "__self" ? self : key === "then" ? undefined
      : Object.hasOwn(methods, key) ? methods[key] : self.props.has(key) ? self.props.get(key)
        : typeof key === "symbol" ? fallback[key] : member(key)),
    set: (_t, key, value) => { self.props.set(key, value); fallback[key] = value; return true; },
    apply: () => standIn(watch),
  });
  tracked.add(proxy);
  return proxy;
}
function drawnNow(proxy, seen = new Set()) {
  if (seen.has(proxy)) return false;
  seen.add(proxy);
  return proxy.__self.kind === "map" || [...proxy.__self.parents].some((p) => drawnNow(p, seen));
}
function tagsDrawnNow(page) {
  const out = new Map();
  const walk = (v) => {
    if (typeof v === "number" && tags.has(v)) out.set(v, tags.get(v));
    else if (Array.isArray(v)) v.forEach(walk);
    else if (v && typeof v === "object") Object.values(v).forEach(walk);
  };
  for (const proxy of tracked) {
    const self = proxy.__self;
    if (self.page === page && (self.kind === "marker" || self.kind === "line") && drawnNow(proxy)) walk(self.coords);
  }
  return out;
}
function leaflet(page) {
  const leaf = (kind) => (coords) => { watch(coords); return trackedLayer(kind, coords, page); };
  const base = standIn(watch);
  return new Proxy(base, {
    get: (t, key) => (key === "map" ? () => trackedLayer("map", null, page)
      : key === "layerGroup" || key === "featureGroup" ? () => trackedLayer("group", null, page)
        : key === "marker" || key === "circleMarker" ? leaf("marker")
          : key === "polyline" ? leaf("line")
            : key === "Util" || key === "DomEvent" ? page.guarded(`L.${String(key)}`) : t[key]),
  });
}

/* ==== THE CLOCK, THE PAGES, THE BROWSER ==== */
const timers = new Map();
let nextId = 0;
const pageErrors = [];
const handed = [];
const note = (...a) => pageErrors.push(a.join(" "));
process.on("unhandledRejection", (err) => note(`${now} ms: unhandled rejection: ${err && err.message}`));
const html = fs.readFileSync(path.join(REPO, "frontend/index.html"), "utf8");
const scripts = [...html.matchAll(/<script\b[^>]*\bsrc="([^"]+)"/g)].map((m) => m[1]).filter((s) => !s.startsWith("vendor/"));
const metaRefresh = [...html.matchAll(/<meta\b[^>]*>/gi)].map((m) => m[0]).find((m) => /http-equiv=["']?refresh/i.test(m));
const refreshS = Number(/content=["']?\s*(\d+)/i.exec(metaRefresh ?? "")?.[1] ?? NaN);
const strays = [];
const pages = [];

function makePage(name, world, selectAfterMs) {
  const page = { name, world, gen: 0, boots: 0, requests: [], taken: new Map(), navigations: [], listeners: [], visible: true, calls: 0,
    frames: 0, loaded: [], unmodelled: new Map(), selectAfterMs };
  page.guarded = (label) => page.unmodelled.get(label) ?? page.unmodelled.set(label, standIn((args) =>
    args.some((a) => typeof a === "function") && handed.push(`${name}: ${label} at ${now / 1000} s`))).get(label);
  pages.push(page);
  return page;
}
const inPage = (page, code) => vm.runInContext(code, page.ctx);

function boot(page) {
  page.gen += 1;
  page.boots += 1;
  page.listeners = [];
  page.loaded = [];
  page.navigated = false;
  page.unmodelled = new Map();
  page.bornAt = now;
  const gen = page.gen;
  const schedule = (every) => (fn, ms = 0, ...args) => (timers.set(++nextId,
    { fn: () => fn(...args), page, gen, due: now + Math.max(0, ms), every: every ? Math.max(1, ms) : 0 }), nextId);
  const [timeout, interval, drop] = [schedule(false), schedule(true), (id) => timers.delete(id)];
  const navigate = (how) => { page.navigations.push(`${how} at ${now / 1000} s`); page.navigated = true; };
  const listen = (type, fn) => page.listeners.push([type, fn]);
  const loc = new Proxy({ origin: ORIGIN, href: `${ORIGIN}/`, host: "localhost", pathname: "/", search: "", hash: "",
    toString: () => `${ORIGIN}/`, reload: () => navigate("reload"), assign: (u) => navigate(`assign ${u}`),
    replace: (u) => navigate(`replace ${u}`) }, { set: (t, key, value) => (key === "hash" ? (t.hash = value)
    : navigate(`${String(key)} = ${value}`), true) });
  const onSet = (key, value) => (key === "location" ? value !== loc && navigate(`location = ${value}`)
    : typeof value === "function" && /^on/.test(String(key)) && page.listeners.push([String(key).slice(2), value]));
  const doc = Object.assign(standIn(null, onSet), { location: loc, addEventListener: listen });
  page.doc = doc;
  const fetchStub = (input, init = {}) => {
    if (gen !== page.gen) return new Promise(() => {}); // a page navigated away asks nothing
    const url = String(input?.url ?? input).replace(ORIGIN, "");
    if (!url.startsWith("/api/")) { strays.push(url); return Promise.reject(new TypeError(`refused: ${url}`)); }
    const record = { t: now, url, path: url.split("?")[0] };
    // The name the page holds for a station's id at the moment it asks for that id's board.
    const board = boardOf(record.path);
    if (board) {
      record.board = board.archive;
      record.held = inPage(page, `(stationRegistry.find((e) => e.key === ${JSON.stringify(`${ARCHIVES[board.archive].key}|${board.id}`)}) || {}).name`);
    }
    page.requests.push(record);
    const answer = viaCache(page.world, url, init);
    if (!answer) { record.answer = "unclassified"; return new Promise(() => {}); }
    Object.assign(record, { status: answer.status, fromCache: !!answer.fromCache, server: !!answer.server,
      refused: !!answer.refused || answer.status === 503, versions: answer.versions, rows: answer.rows,
      held_v: answer.held, notModified: !!answer.notModified, named: answer.body && answer.body.stop_name });
    if (record.status === 200 && !record.refused) page.taken.set(record.path, record);
    const head = { date: new Date(FIX.FROZEN_MS + now).toUTCString(), ...answer.head };
    const headers = { get: (name) => head[String(name).toLowerCase()] ?? null };
    const body = answer.body;
    return Promise.resolve({ ok: answer.status >= 200 && answer.status < 300, status: answer.status, headers,
      json: async () => structuredClone(body) });
  };
  const here = page.ctx = vm.createContext(Object.defineProperty({
    document: doc, navigator: Object.assign(page.guarded("navigator"), { onLine: true }), L: leaflet(page),
    history: Object.assign(standIn(), { go: (n = 0) => !n && navigate("history.go(0)") }),
    fetch: fetchStub, setTimeout: timeout, setInterval: interval, clearTimeout: drop, clearInterval: drop,
    cancelAnimationFrame: drop, requestAnimationFrame: (fn) => timeout(() => { page.frames += 1; fn(now); }, FRAME_MS),
    requestIdleCallback: (fn) => timeout(() => fn({ didTimeout: false, timeRemaining: () => 50 })),
    cancelIdleCallback: drop, queueMicrotask: (fn) => void Promise.resolve().then(fn),
    scheduler: { postTask: (fn, { delay = 0 } = {}) => new Promise((ok) => timeout(() => ok(fn()), delay)),
      yield: () => new Promise((ok) => timeout(ok)) },
    postMessage: (data) => timeout(() => dispatch(page, ["message"], { data, origin: ORIGIN, source: here.window })),
    addEventListener: listen, AbortSignal: { timeout: () => ({}) }, URL, URLSearchParams,
    performance: { now: () => now - page.bornAt, timeOrigin: FIX.FROZEN_MS + page.bornAt },
    console: { log() {}, info() {}, debug() {}, warn: note, error: note },
    __clock: () => FIX.FROZEN_MS + now,
  }, "location", { get: () => loc, set: (u) => navigate(`location = ${u}`) }));
  // window (and self, top, parent, frames, globalThis, document.defaultView) is the global, as in a browser.
  const realm = vm.runInContext("this", here);
  here.window = here.self = here.top = here.parent = here.frames = here.globalThis = doc.defaultView = new Proxy(
    realm, { get: (t, k) => (typeof k !== "string" || k in t ? t[k] : page.guarded(`window.${k}`)) });
  vm.runInContext("Date = class extends Date { constructor(...a) { super(...(a.length ? a : [__clock()])); }"
    + " static now() { return __clock(); } };", here);
  dispatch(page, []);
  if (refreshS >= 0) timeout(() => navigate(`meta refresh ${refreshS} s`), refreshS * 1000);
  for (const rel of scripts) {
    try { vm.runInContext(fs.readFileSync(path.join(REPO, "frontend", rel), "utf8"), here, { filename: rel }); }
    catch (err) { note(`${page.name} load ${rel}: ${err && err.message}`); break; }
    page.loaded.push(rel);
  }
  // A RIDER'S BOARD (named as injected): the panel open and one station selected, so the panel asks for
  // its board on its own cadence.
  timeout(() => {
    inPage(page, "stationsPanel.hidden = false;");
    select(page, page.world.board);
  }, page.selectAfterMs);
}
// The rider picks an archive's own station from the panel, by its name, whatever id the table gives it.
function select(page, archive) {
  const { key, station } = ARCHIVES[archive];
  const found = inPage(page, `(stationRegistry.find((e) => e.key.startsWith(${JSON.stringify(`${key}|`)}) && e.name === ${JSON.stringify(station)}) || {}).key`);
  if (found) inPage(page, `selectStation(${JSON.stringify(found)})`);
}

function dispatch(page, types, detail = {}) {
  Object.assign(page.doc, { hidden: !page.visible, visibilityState: page.visible ? "visible" : "hidden" });
  if (page.ctx) page.ctx.navigator.onLine = page.visible;
  for (const type of types) {
    const bare = page.ctx && typeof page.ctx[`on${type}`] === "function" ? [page.ctx[`on${type}`]] : [];
    for (const fn of [...page.listeners.filter(([t]) => t === type).map(([, f]) => f), ...bare]) {
      page.calls += 1;
      try { fn.call(page.doc, { type, target: page.doc, persisted: true, preventDefault() {}, ...detail }); }
      catch (err) { note(`${page.name} ${type}: ${err}`); }
    }
  }
}

/* ==== MEASURED AS THE WORLD RUNS ==== */
const versionOf = (label) => Number(String(label ?? "").split(" v")[1]) || null;
// The version of each archive's stations table a page holds, read off its registry's tagged latitudes.
function stopsTables(page) {
  const out = {};
  for (const [key, lat] of inPage(page, "stationRegistry.map((e) => [e.key, e.lat])")) {
    const archive = NAMES.find((a) => key.startsWith(`${ARCHIVES[a].key}|`));
    if (archive && tags.has(lat)) (out[archive] ??= new Set()).add(versionOf(tags.get(lat)));
  }
  return Object.fromEntries(Object.entries(out).map(([a, versions]) => [a, versions.size === 1 ? [...versions][0] : "mixed"]));
}
const lastTaken = (page, path) => page.taken.get(path); // the last usable answer the page was given from an endpoint
const perArchive = () => ({ across: 0, joinedAcross: 0, joinedAgreed: 0, joinedWrong: 0, alertSteps: 0, alertsAcross: 0, alertsAgreed: 0, misplaced: 0 });
const tally = { samples: 0, mixed: 0, links: { across: 0, agreed: 0 }, glides: { across: 0, agreed: 0 },
  of: Object.fromEntries(NAMES.map((a) => [a, perArchive()])) };
// WHAT A VEHICLE MAY TAKE FROM ITS ROUTES TABLE AT THIS STEP (ruling 24; item 33), asked of the page's own functions: its
// route's name, which carries its table's version, and, for the subway, whose route id is its name, the track it would be
// given to glide along, whose latitudes do. Not the track it has: that is cut when its row is applied and kept until the
// next, so at a step the tables moved without the rows it is the rows' own whatever the page's rule (the review of Step 4c).
const JOINS = `(() => {
  const at = correctedNow();
  return {
    subway: [...trains.values()].map((r) => subwayGeometry(r.latest.route_id)?.[0]?.points[0] ?? ""),
    railroad_LIRR: [...railroads.values()].filter((r) => r.latest.system === "LIRR").map((r) => railroadMarkerName(r.latest, at)),
    railroad_MNR: [...railroads.values()].filter((r) => r.latest.system === "MNR").map((r) => railroadMarkerName(r.latest, at)),
    path: [...pathTrainRecords.values()].map((r) => pathMarkerName(r.latest, at)),
    ferry: [...ferryBoatRecords.values()].map((r) => ferryMarkerName(r.latest)),
    njt: [...njtTrainRecords.values()].map((r) => njtMarkerName(r.latest, at)),
  };
})()`;
// ITEM 33 FOR NJ TRANSIT'S STOPS: the links the page draws for its trains (njt.js's popup composes exactly this), and
// the version of the table that the page's join (staticJoin) would let each one's glide find its stop in. THE JOIN AND NOT
// THE GLIDE: this is applyNjt's line written out again, for the reason the subway's track is asked for and not read, so it
// is red where the join is wrong and says nothing of a page whose applyNjt no longer asks it. reload.spec.js R2i holds that.
const LINKS = "[...njtTrainRecords.values()].filter((r) => njtAtItsStation(r.latest) && crossLinkHtml(`NJT|${r.latest.stop_id}`)).length";
const GLIDE_LATS = `[...njtTrainRecords.values()].map((r) => (staticJoin(["njtStops"], "njt") ? njtGlideTrain(r.latest, njtStopCoords) : null))
  .filter(Boolean).map((glide) => glide.latitude)`;
function sample(page) {
  if (!page.live || page.loaded.length !== scripts.length) return;
  // Only after a timer that asked something: a countdown tick changes no table and no row.
  if (page.sampledAt === page.requests.length) return;
  page.sampledAt = page.requests.length;
  tally.samples += 1;
  const stops = stopsTables(page);
  tally.mixed += Object.values(stops).filter((v) => v === "mixed").length;
  // For each archive: the generation of the last vehicles answer the page took, against the tables it holds. While they
  // differ every step is read; while they agree, one in ten, so that a page that joined nothing at all would not pass.
  const rows = Object.fromEntries(NAMES.map((a) => [a, lastTaken(page, ARCHIVES[a].feed)?.rows?.[a] ?? null]));
  const routes = Object.fromEntries(NAMES.map((a) => [a, lastTaken(page, ARCHIVES[a].routes)?.versions?.[a] ?? null]));
  const alerts = lastTaken(page, "/api/alerts");
  const tenth = tally.samples % 10 === 0;
  if (tenth || NAMES.some((a) => rows[a] && ((routes[a] && rows[a] !== routes[a]) || (stops[a] && rows[a] !== stops[a])))) {
    const joins = inPage(page, JOINS);
    for (const a of NAMES) {
      if (!rows[a] || !routes[a]) continue;
      const joined = joins[a].map((x) => (typeof x === "string" ? Number(/ v([123])\b/.exec(x)?.[1]) || null
        : versionOf(tags.get(Object.values(x).find((n) => tags.has(n)))))).filter(Boolean);
      if (rows[a] !== routes[a]) {
        tally.of[a].across += 1;
        tally.of[a].joinedAcross += joined.filter((v) => v !== rows[a]).length;
      } else {
        tally.of[a].joinedAgreed += joined.length;
        tally.of[a].joinedWrong += joined.filter((v) => v !== rows[a]).length;
      }
    }
    if (rows.njt && stops.njt) {
      const how = rows.njt !== stops.njt ? "across" : "agreed";
      const lats = inPage(page, GLIDE_LATS);
      tally.links[how] += inPage(page, LINKS);
      tally.glides[how] += how === "across" ? lats.filter((lat) => versionOf(tags.get(lat)) !== rows.njt).length : lats.length;
    }
  }
  // AN ALERT JOINED TO A STATION WHILE THE PAGE'S TABLE AND ALERTFEED'S DIFFERED, and one joined to a station its
  // publisher did not mean, whatever the stamps say.
  if (!alerts) return;
  for (const a of ALERTED) {
    const [table, fed] = [stops[a], alerts.held_v[a]];
    if (!table || !fed || (table === fed && !tenth)) continue;
    if (table !== fed) tally.of[a].alertSteps += 1;
    const headers = [STOP_ALERT(a, 1).header, STOP_ALERT(a, 2).header];
    const blocks = inPage(page, `stationRegistry.filter((e) => e.key.startsWith(${JSON.stringify(`${ARCHIVES[a].key}|`)})).map((e) => [e.name, stationAlertsBlock(${JSON.stringify(ARCHIVES[a].alerts)}, e, null)])`);
    for (const [name, block] of blocks) for (const header of headers) {
      if (!block.includes(header)) continue;
      tally.of[a][table === fed ? "alertsAgreed" : "alertsAcross"] += 1;
      if (header !== `${name} platforms closed`) tally.of[a].misplaced += 1;
    }
  }
}

/* ==== RUN THE WORLDS ==== */
async function settle() {
  await new Promise((resolve) => setImmediate(resolve)); // drain every promise chain the last step started
  for (const page of pages) {
    if (page.navigated && page.boots <= 10) { boot(page); await new Promise((resolve) => setImmediate(resolve)); }
  }
}
async function runUntil(end) {
  for (;;) {
    const [id, tm] = [...timers].reduce((a, b) => (!a || b[1].due < a[1].due ? b : a), null) ?? [];
    if (!tm || tm.due > end) break;
    now = tm.due;
    if (tm.every && tm.gen === tm.page.gen) tm.due += tm.every; else timers.delete(id);
    if (tm.gen !== tm.page.gen) continue;
    const asked = tm.page.requests.length;
    try { tm.fn(); } catch (err) { note(`${tm.page.name} ${now} ms: ${err && err.message}`); }
    // A periodic timer that asked nothing (a board's one-second countdown) leaves no chain to
    // drain; every other timer is settled before the next runs, as the old record settled all.
    if (tm.every && tm.page.requests.length === asked) continue;
    await settle();
    sample(tm.page);
  }
  now = end;
}
const snapshots = {};
function snapshot(label, of) {
  snapshots[label] = of.filter((p) => p.live).map((page) => ({
    page: page.name, drawn: tagsDrawnNow(page), tables: stopsTables(page),
    coords: inPage(page, "[...njtStopCoords.keys()]"),
    registry: inPage(page, "stationRegistry.map((e) => [e.key, e.arrivalsUrl])"),
    panel: inPage(page, "panelStation ? panelStation.key : null"),
  }));
}
const drawnOf = (drawn, label) => [...drawn.values()].filter((l) => l === label).length;

if (POLICY.error) {
  console.log(`A06: the backend's policy could not be read from the real app (${POLICY.error})`);
  console.log("\nDISPOSITION: NOT AS RECORDED, see the failed checks above");
  process.exit(1);
}
const page1 = makePage("page 1", FIRST, BACK + 40_000);
const page2 = makePage("page 2", FIRST, 2 * MIN);
const page3 = makePage("page 3", SECOND, 2 * MIN);
const firstWorld = () => [page1, page2].filter((p) => p.live);
const start = (page) => { page.live = true; boot(page); };
start(page1);
start(page3);
await settle();
let returns = 0;
const askNow = async (page) => {
  inPage(page, "fetchPanelArrivals({ refresh: true });");
  await settle();
  sample(page);
};
const events = [
  [PAGE2, async () => {
    start(page2);
    await settle();
    await settle();
    const drawn = tagsDrawnNow(page2);
    const count = (v) => Object.fromEntries(NAMES.flatMap((a) => ["stops", "routes"].map((t) => [`${a} ${t}`, drawnOf(drawn, `${a} ${t} v${v}`)])));
    page2.firstDraw = { v1: count(1), v2: count(2), air: [1, 2].map((v) => drawnOf(drawn, `airtrain all v${v}`)) };
  }],
  // The rider closes the panel as they leave at 1 h, reopens it at 13 h 20 m to watch New York Penn
  // across the second swap, and closes it at 14 h (a rider's actions, named as injected; a board's
  // one-second countdown otherwise runs for all 25 hours on both pages, at no gain to any claim).
  // Through the panel's own state (its hidden flag, and stopPanelArrivals and resumePanelArrivals,
  // which its close and open call), not the close and open paths themselves, whose focus and
  // inertness walks have no end over stand-in elements.
  [1 * HOUR, async () => { for (const p of firstWorld()) { inPage(p, "stationsPanel.hidden = true; stopPanelArrivals();"); p.visible = false; dispatch(p, HIDE); } }],
  [13 * HOUR + 20 * MIN, async () => { for (const p of firstWorld()) inPage(p, "stationsPanel.hidden = false; resumePanelArrivals();"); }],
  [14 * HOUR, async () => { for (const p of firstWorld()) inPage(p, "stationsPanel.hidden = true; stopPanelArrivals();"); }],
  [13 * HOUR + 25 * MIN, async () => snapshot("before the second swap", [page1, page2])],
  // ITEM 33'S WINDOW (named as injected): as an archive's rows move, an open panel asks its board, by its own refresh,
  // before the page's next trains poll. Its 409 moves the page's tables ahead of the trains on screen until that poll,
  // and every step until then is sampled. Both pages hold New York Penn's board as NJ Transit's rows move; page 1's
  // rider then looks at one station of each other archive in turn, as its rows move, and goes back to New York Penn.
  ...[ROWS1, ROWS2].flatMap((rowsMove) => [
    [rowsMove("njt"), async () => { for (const p of firstWorld()) await askNow(p); }],
    ...FOUR.flatMap((a) => [[rowsMove(a) - 25_000, async () => select(page1, a)], [rowsMove(a), async () => askNow(page1)]]),
    [rowsMove(NAMES.at(-1)) + 35_000, async () => select(page1, "njt")],
  ]),
  [ASSIGNED - 1_000, async () => snapshot("before Metro-North loads", [page3])],
  [WORLD2_END, async () => {
    snapshot("after Metro-North loads", [page3]);
    page3.live = false;
    page3.gen += 1; // the second world ends: its page asks nothing more
  }],
];
for (let hour = 13; hour <= 25; hour += 1) {
  events.push([hour * HOUR, async () => { returns += 1; for (const p of firstWorld()) { p.visible = true; dispatch(p, SHOW); } }]);
}
events.sort((a, b) => a[0] - b[0]);
for (const [when, fn] of events) {
  await runUntil(when);
  await fn();
  await settle();
}
await runUntil(END);
snapshot("at the end", [page1, page2]);

/* ==== THE CHECKS ==== */
const results = [];
const check = (name, ok, measured, expected) => {
  results.push(ok);
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}\n        measured: ${measured}\n        expected: ${expected}`);
};
const seconds = (ms) => `${ms / 1000} s`;
const count = (o) => Object.values(o).reduce((a, b) => a + b, 0);
// A loader's requests after its first usable answer, in the page's own time.
const later = (page, url) => {
  const log = page.requests.filter((r) => r.path === url);
  return log.slice(log.findIndex((r) => r.status === 200 && !r.refused) + 1);
};
const boards = pages.flatMap((p) => p.requests.filter((r) => r.board));

console.log("A06 (Medium): frontend static loaders and a changed static generation");
console.log(`  page scripts, one node:vm context per page, in index.html order: ${page1.loaded.join(", ")}`);
console.log(`  timeline, first world: restart ${RESTART / 1000} to ${BACK / 1000} s; the six archives swapped from ${SWAP1("njt") / MIN} min and from`
  + ` ${SWAP2("njt") / MIN} min, a minute apart, each one's rows from ${seconds(ROWS1("njt"))} and ${seconds(ROWS2("njt"))}; page 2 at ${PAGE2 / MIN} min; the end at ${END / HOUR} h`);
console.log(`  timeline, second world: Metro-North absent until ${seconds(ASSIGNED)}, its first rows decoded at ${seconds(DECODED)}; the end at ${WORLD2_END / MIN} min`);
console.log(`  the HTTP caches: ${cacheStats.hits} answers reused while fresh, ${cacheStats.revalidated} revalidated, ${cacheStats.notModified} answered 304`);
console.log("\n  static endpoint        requests (s) after the first usable answer: page 1 | page 2 | page 3");
for (const url of Object.keys(STATIC)) {
  const fmt = (page) => JSON.stringify(later(page, url).map((r) => `${Math.round(r.t / 1000)}${r.url.includes("?g=") ? " g" : ""}${r.fromCache ? " cached" : ""}`).slice(0, 6));
  console.log(`  ${url.padEnd(22)} ${fmt(page1)} | ${fmt(page2)} | ${fmt(page3)}`);
}
console.log(`\n  samples taken after every timer that asked something: ${tally.samples}; per archive, while its rows and its table differ, and while they agree:`);
for (const a of NAMES) console.log(`    ${a.padEnd(14)} ${JSON.stringify(tally.of[a])}`);
console.log(`    NJ Transit's links ${JSON.stringify(tally.links)}, its glides to a stop ${JSON.stringify(tally.glides)}`);

console.log("\nSETUP");
for (const page of pages) {
  check(`${page.name}: every first-party script index.html loads ran`, page.loaded.length === scripts.length && scripts.length > 0,
    `${page.loaded.length} of ${scripts.length}`, "all of them");
}
check("the pages raised no error and logged no warning", pageErrors.length === 0,
  `${pageErrors.length}${pageErrors.length ? `, first: ${pageErrors[0]}` : ""}`, "0");
check("no function was handed to a member this script does not model (its callback would never run)", handed.length === 0,
  `${handed.length}${handed.length ? `, first: ${handed[0]}` : ""}`, "0");
check("every tagged latitude names one archive's table and one version", collisions.length === 0 && tags.size > 0,
  `${tags.size} tagged latitudes, ${collisions.length} collisions`, "0 collisions");
check("no request left the page's origin", strays.length === 0, `${strays.length} ${JSON.stringify(strays.slice(0, 3))}`, "0");
const unclassified = pages.flatMap((p) => p.requests.filter((r) => r.answer === "unclassified").map((r) => r.path));
check("every request was classified (a new endpoint needs this script re-read)", unclassified.length === 0,
  `${unclassified.length} ${JSON.stringify(unclassified.slice(0, 3))}`, "0");
for (const page of [page1, page2]) {
  const polls = page.requests.filter((r) => r.path === "/api/subways");
  check(`${page.name} polled to the end and was never navigated`,
    polls.length > 24 && polls.at(-1).t >= END - MIN && page.navigations.length === 0,
    `${polls.length} polls, the last at ${polls.length ? polls.at(-1).t / 1000 : "never"} s; ${page.navigations.length} navigations`,
    "more than 24, the last in the final minute; 0");
}

console.log("\nTHE BACKEND'S POLICY, read from the real app: what the page's following rests on");
const off = (entries) => JSON.stringify(entries.filter(([, ok]) => !ok).map(([name, , got]) => `${name}: ${JSON.stringify(got)}`).slice(0, 4));
const policy = (name, entries, expected) => check(name, entries.length > 0 && entries.every(([, ok]) => ok), `${entries.filter(([, ok]) => ok).length} of ${entries.length}; ${off(entries)}`, expected);
const all = (names, letter) => !!names && Object.values(names).length > 0 && Object.values(names).every((v) => v === letter);
policy("each of the ten endpoints names its generations on the bare URL, revalidated, and keeps the hour at the live g alone",
  TEN.map((u) => { const p = POLICY.static[u]; return [u, all(p.bare.names, "a") && Object.keys(p.bare.names).join() === STATIC[u].join() && p.bare.cache_control === "no-cache" && p.bare.etag
    && p.live.cache_control === "public, max-age=3600" && p.other.cache_control === "no-cache" && p.conditional === 304, p]; }), "10 of 10");
policy("item 32 (and 80): the g of the generation the rows were decoded under is answered with that generation, revalidated, while a newer is live",
  TEN.map((u) => { const p = POLICY.static[u].rows; return [u, all(p.names, "a") && p.cache_control === "no-cache", p]; }), "10 of 10, each naming the rows'");
policy("an envelope names the generation its rows were decoded under, while a newer is live", NAMES.map((a) => [a, POLICY.envelope[a] === "a", POLICY.envelope[a]]), "6 of 6");
policy("a board answers its rows' stamp and refuses the live one's 409, and a railroad's takes the pair on its own half",
  NAMES.map((a) => { const b = POLICY.board[a]; return [a, b.own === 200 && b.stale === 409 && (!a.startsWith("railroad") || b.pair === 200), b]; }), "6 of 6");
policy("item 36: /api/alerts names the generation held at the last successful alerts fetch, not the one held as it answers",
  Object.entries(POLICY.alerts_poll).map(([s, v]) => [s, v === "fetch", v]), "5 of 5");
policy("item 37: each system's is the one held when its own response arrived, not when the slowest feed's did",
  Object.entries(POLICY.alerts_arrival).map(([s, v]) => [s, v === "arrival", v]), "5 of 5");
policy("with Metro-North absent, the railroads' two answers serve and name the LIRR alone",
  Object.entries(POLICY.alone).map(([u, p]) => [u, JSON.stringify(p.names) === '{"railroad_LIRR":"a"}' && p.systems.join() === "LIRR", p]), "2 of 2");

console.log("\nCONTROL: before a usable answer the loaders retry, and what they take reaches the map");
const retried = Object.keys(STATIC).filter((url) => page1.requests.filter((r) => r.path === url).findIndex((r) => !r.refused) === 3);
check("page 1: each loader retried through all three refusals before its first usable answer", retried.length === 11,
  `${retried.length} of 11`, "11 of 11");
const TABLES = NAMES.flatMap((a) => [`${a} stops`, `${a} routes`]);
const reached = [...TABLES.map((t) => `${t} v1`), "airtrain all v1"].filter((label) => (drawnEver.get(label) ?? 0) > 0);
check("each archive's first tables (v1) reached the map", reached.length === TABLES.length + 1, `${reached.length} of ${TABLES.length + 1}`, "all of them");

console.log("\nTHE REPAIR: an open page follows each swap of each of the six archives (ten loaders)");
// What each loader owes: one request, at the stamped URL of the rows' generations, each time its archives' rows move.
const owed = (url, from) => {
  const archives = STATIC[url];
  const moves = archives.flatMap((a) => [[ROWS1(a), a], [ROWS2(a), a]]).sort((x, y) => x[0] - y[0]);
  return [...from, ...moves.map(([t]) => t)].map((t) => {
    const version = (a) => (t < ROWS1(a) ? 1 : t < ROWS2(a) ? 2 : 3);
    return { t, url: `${url}?g=${gOf(archives, version)}` };
  });
};
for (const [page, from] of [[page1, []], [page2, [PAGE2]]]) {
  for (const url of TEN) {
    const got = later(page, url).filter((r) => page !== page1 || r.t >= BACK);
    const want = owed(url, from);
    check(`${page.name}, ${url}: one request each time its rows' stamp moved, at the stamped URL${from.length ? ", the first for the rows its first answer was ahead of (ruling 26)" : ""}`,
      got.length === want.length && want.every((w, i) => got[i].url === w.url && got[i].t >= w.t && got[i].t <= w.t + 15_000),
      JSON.stringify(got.map((r) => `${r.url.split("?")[1] ?? "bare"} at ${seconds(r.t)}`)), JSON.stringify(want.map((w) => `${w.url.split("?")[1]} from ${seconds(w.t)}`)));
  }
}
for (const [label, version] of [["before the second swap", 2], ["at the end", 3]]) {
  for (const snap of snapshots[label]) {
    const short = TABLES.filter((t) => drawnOf(snap.drawn, `${t} v${version}`) !== tagsOf(`${t} v${version}`).length);
    check(`${snap.page}, ${label}: every coordinate of every archive's v${version} drawn, stations and lines`, short.length === 0,
      `${TABLES.length - short.length} of ${TABLES.length} tables whole; ${JSON.stringify(short.slice(0, 4))}`, "12 of 12 (before Step 3: none; before Step 4c: NJ Transit's 2)");
    const stale = TABLES.flatMap((t) => [1, 2, 3].filter((v) => v !== version).map((v) => [`${t} v${v}`, drawnOf(snap.drawn, `${t} v${v}`)])).filter(([, n]) => n);
    check(`${snap.page}, ${label}: no coordinate of a replaced table still drawn`, stale.length === 0, JSON.stringify(stale.slice(0, 4)), "[]");
    const want = NAMES.flatMap((a) => stopsAt(a, version).map((s) => `${ARCHIVES[a].key}|${s.id}`)).sort();
    const have = snap.registry.map(([key]) => key).filter((k) => !k.startsWith("airtrain|")).sort();
    check(`${snap.page}, ${label}: its stations are the generations', each once, and njtStopCoords holds no other id`,
      JSON.stringify(have) === JSON.stringify(want) && snap.coords.every((id) => want.includes(`NJT|${id}`)), `${have.length} entries of ${want.length}; ${snap.coords.length} coordinates`, "the same");
    const unlike = snap.registry.filter(([key, url]) => { const a = NAMES.find((n) => key.startsWith(`${ARCHIVES[n].key}|`)); return a && !String(url).endsWith(`?g=${STAMP[a][version]}`); });
    check(`${snap.page}, ${label}: every station's board URL carries its own archive's stamp alone (item 86)`, unlike.length === 0, `${unlike.length} ${JSON.stringify(unlike.slice(0, 2))}`, "0");
    check(`${snap.page}, ${label}: its panel's station followed New York Penn to its new id`, snap.panel === "NJT|105", String(snap.panel), "NJT|105");
  }
}

console.log("\nNOTHING JOINED ACROSS STAMPS, for each archive, with the control that the same reading sees joins while the stamps agree");
for (const a of NAMES) {
  const t = tally.of[a];
  check(`${a}: at the steps its rows and its routes table differed, no vehicle had a name or a track of another version than its rows' (item 33)`,
    t.across > 0 && t.joinedAcross === 0, `${t.joinedAcross} at ${t.across} steps`, "0, at more than 0 steps");
  check(`${a}, the control: while they agreed its vehicles were joined to it, and to no other version`, t.joinedAgreed > 0 && t.joinedWrong === 0,
    `${t.joinedAgreed} joined, ${t.joinedWrong} of another version`, "more than 0; 0");
}
check("NJ Transit: at those steps no link was drawn, and the page's join gave no train's glide a stop of another table's", tally.links.across === 0 && tally.glides.across === 0,
  `${tally.links.across} links, ${tally.glides.across} glides`, "0; 0");
check("NJ Transit, the control: while they agreed the page drew links, and its join gave glides their stops", tally.links.agreed > 0 && tally.glides.agreed > 0,
  `${tally.links.agreed} links, ${tally.glides.agreed} glides`, "more than 0 each");
for (const a of ALERTED) {
  const t = tally.of[a];
  check(`${a}: no alert joined a station while AlertFeed's generation and the page's table differed, and none ever a station its publisher did not mean`,
    t.alertSteps > 0 && t.alertsAcross === 0 && t.misplaced === 0, `${t.alertsAcross} at ${t.alertSteps} steps; ${t.misplaced}`, "0, at more than 0 steps; 0");
  check(`${a}, the control: while they agreed, its alert was on its station`, t.alertsAgreed > 0, `${t.alertsAgreed}`, "more than 0");
}
check("no page held two tables of one archive at once", tally.mixed === 0, `${tally.mixed} samples`, "0");

console.log("\nTHE BOARDS, of every archive");
const bare = boards.filter((r) => !r.url.includes("?g="));
check("every board was asked with ?g= of the table its id came from", bare.length === 0 && boards.length > 0, `${bare.length} of ${boards.length} without it`, "0 of more than 0");
const wrong = boards.filter((r) => r.status === 200 && r.held && r.named !== r.held);
check("no board was answered under another station's name than the page holds for its id", wrong.length === 0,
  `${wrong.length} ${JSON.stringify(wrong.slice(0, 2).map((r) => `${r.url}: held ${r.held}, answered ${r.named}`))}`, "0");
const asked = Object.fromEntries(NAMES.map((a) => [a, [200, 409, 404].map((s) => boards.filter((r) => r.board === a && r.status === s).length)]));
check("each archive's board was answered, refused as its rows moved, and never unknown", NAMES.every((a) => asked[a][0] > 0 && asked[a][1] > 0 && asked[a][2] === 0),
  JSON.stringify(asked), "[200s, 409s, 404s]: more than 0, more than 0, 0");

console.log("\nA SECOND PAGE WITHIN THE HOUR, through the cache the first one filled");
const first = page2.firstDraw;
const whole = TABLES.filter((t) => first.v2[t] === tagsOf(`${t} v2`).length);
check("page 2, before its first poll: every archive's live table (v2), revalidated, and none of the cached v1", whole.length === TABLES.length && count(first.v1) === 0,
  `${whole.length} of ${TABLES.length} tables whole; ${count(first.v1)} v1 latitudes drawn`, "12 of 12; 0 (before Step 4c: NJ Transit's 2)");

console.log("\nAIRTRAIN, which no live answer names: its file changes only with a deploy, and a page load revalidates it");
const air = { asked: later(page1, AIRTRAIN).length, v1: drawnOf(snapshots["at the end"][0].drawn, "airtrain all v1"), v2: drawnOf(snapshots["at the end"][0].drawn, "airtrain all v2") };
check("page 1, open since before the deploy: asked nothing after its first usable answer, and draws the file it was given", air.asked === 0 && air.v1 === tagsOf("airtrain all v1").length && air.v2 === 0,
  JSON.stringify(air), "0 requests; every v1 latitude; no v2");
const airBoot = page2.requests.find((r) => r.path === AIRTRAIN);
check("page 2, loaded after it: revalidated what the cache held and drew the deploy's", airBoot.server && !airBoot.fromCache && first.air[0] === 0 && first.air[1] === tagsOf("airtrain all v2").length,
  `asked the server: ${airBoot.server}; v1 ${first.air[0]}, v2 ${first.air[1]} latitudes`, `true; 0, ${tagsOf("airtrain all v2").length}`);

console.log("\nTHE SECOND WORLD: Metro-North's archive fails at boot and loads at t = 360 s, in an open page (the design's 6.4)");
const [without] = snapshots["before Metro-North loads"];
const [withIt] = snapshots["after Metro-North loads"];
const mnr = (snap) => ["stops", "routes"].map((t) => drawnOf(snap.drawn, `railroad_MNR ${t} v1`));
const lirr = (snap) => ["stops", "routes"].map((t) => drawnOf(snap.drawn, `railroad_LIRR ${t} v1`));
const wantOf = (a) => ["stops", "routes"].map((t) => tagsOf(`${a} ${t} v1`).length);
const RAIL = ["/api/railroad-stops", "/api/railroad-routes"];
check("before it loads: the LIRR is drawn and Metro-North is not, the LIRR's boards carry its stamp alone, and neither loader asks again",
  `${lirr(without)}` === `${wantOf("railroad_LIRR")}` && `${mnr(without)}` === "0,0" && RAIL.every((u) => later(page3, u).every((r) => r.t >= ASSIGNED))
    && without.registry.filter(([k]) => k.startsWith("LIRR|")).every(([, url]) => url.endsWith(`?g=${STAMP.railroad_LIRR[1]}`)),
  `LIRR ${lirr(without)}, Metro-North ${mnr(without)} latitudes; ${RAIL.map((u) => later(page3, u).filter((r) => r.t < ASSIGNED).length)} requests`, `${wantOf("railroad_LIRR")}; 0,0; 0,0`);
const pair = `?g=${STAMP.railroad_LIRR[1]}-${STAMP.railroad_MNR[1]}`;
const after = RAIL.map((u) => later(page3, u));
check("after the first poll that names it: one request per railroad loader, for both, and none after",
  after.every((log) => log.length === 1 && log[0].url.endsWith(pair) && log[0].t >= DECODED && log[0].t <= DECODED + 15_000),
  JSON.stringify(after.map((log) => log.map((r) => `${r.url.split("?")[1]} at ${seconds(r.t)}`))), `one each, ${pair.slice(1)}, from ${seconds(DECODED)}`);
check("and the open page draws Metro-North's stations and routes, the LIRR's as they were", `${mnr(withIt)}` === `${wantOf("railroad_MNR")}` && `${lirr(withIt)}` === `${wantOf("railroad_LIRR")}`,
  `Metro-North ${mnr(withIt)}, LIRR ${lirr(withIt)} latitudes`, `${wantOf("railroad_MNR")}; ${wantOf("railroad_LIRR")}`);
check("its boards carry its own stamp, and the open LIRR board was answered throughout",
  withIt.registry.filter(([k]) => k.startsWith("MNR|")).length > 0 && withIt.registry.filter(([k]) => k.startsWith("MNR|")).every(([, url]) => url.endsWith(`?g=${STAMP.railroad_MNR[1]}`))
    && page3.requests.some((r) => r.board) && page3.requests.filter((r) => r.board).every((r) => r.status === 200),
  `${JSON.stringify(withIt.registry.filter(([k]) => k.startsWith("MNR|")).map(([, url]) => url))}; ${page3.requests.filter((r) => r.board && r.status !== 200).length} refused`, "Metro-North's stamp; 0");

const polls = page1.requests.filter((r) => r.path === "/api/subways").length;
if (results.every(Boolean)) {
  console.log(`\nAll ${results.length} checks passed.`);
  console.log(`DISPOSITION: FIXED (claude/release2-step4c-stamps)  Ten of the 11 frontend static loaders followed both swaps of their`
    + ` archive in an open page, 1 request each per stamp at the stamped URL, drawing every changed coordinate and none of a`
    + ` replaced table, with nothing joined across stamps; a page loaded within the hour revalidated and drew the live tables;`
    + ` a railroad absent at boot was drawn in the open page once a poll named it. AirTrain's, which no live answer names,`
    + ` changes only with a deploy and is revalidated at a page load. Page 1 polled /api/subways ${polls} times and came back ${returns} times.`);
  for (const line of BEFORE) console.log(`BEFORE: ${line}`);
  process.exit(0);
}
console.log(`\n${results.filter((ok) => !ok).length} of ${results.length} checks failed.`);
console.log("DISPOSITION: NOT AS RECORDED, see the failed checks above");
for (const line of BEFORE) console.log(`BEFORE: ${line}`);
process.exit(1);
