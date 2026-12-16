#!/usr/bin/env node
/*
 * A06 (Medium): "Static schedules never refresh after successful startup", the FRONTEND sentence.
 * Reproduction of finding A06 of the 2026-10-12 audit (over main at 1e3e73d), REWRITTEN on
 * claude/release2-step3-page-stamp-reload (Release 2, Step 3) to pin the page's repair for NJ
 * Transit, the one archive a server names a stamp for at that step, and to go on recording the
 * finding for the other nine loaders until Step 4 names theirs.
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
 * BEFORE (this script's record until Release 2, Step 3; its run at fa45da7, exit 0):
 *     DISPOSITION: VERIFIED  All 11 frontend static loaders retried through 3 refusals, took 1
 *     usable answer each, then made 0 requests in 25 simulated hours while the backend restarted
 *     into a changed, announced publication at t = 360 s, the tab came back 13 times and the page
 *     polled /api/subways 6001 times; 0 of the changed coordinates reached the map.
 *
 * WHAT IS PRODUCTION CODE HERE.
 *   - THE PAGE: every first-party script frontend/index.html loads, read from its own <script>
 *     tags and run unmodified, in that order, in one node:vm context PER PAGE (two pages). Nothing
 *     calls a loader by name: the page's own boot starts the static loaders, its own retry helper
 *     paces them, its own polls carry the stamps, and its own reload refetches.
 *   - THE BACKEND'S POLICY: a contained Python probe (the 2026-09-05 _hermetic containment; no
 *     socket, no credential) drives the real ASGI app once and reads what it does: the cache
 *     header, validator and stamp header of /api/njt-stops and /api/airtrain on the bare URL, the
 *     live `g`, another `g` and a conditional request; whether /api/njt-trains names a stamp; what
 *     /api/njt-arrivals answers a `g` other than its rows'; what /api/njt-stops answers the `g` of
 *     the generation the rows were decoded under while a newer one is live (the correction round's
 *     item 32: that generation, under its own stamp); and which generation /api/alerts names after
 *     one successful alerts fetch and a swap (item 36: the one held at the fetch; item 22, as first
 *     built: the one held as it answers). The modelled server answers by that policy, so this
 *     script measures the step's backend half as well as its page: over fa45da7's code the probe
 *     reads max-age, no validator and no stamp.
 *
 * WHAT IS INJECTED, AND NAMED AS SUCH.
 *   - THE SERVER'S DATA AND ITS CLOCK. The eleven static endpoints answer from tests/e2e/fixtures/
 *     api.js, the fixtures the e2e suite serves, every latitude tagged (a multiple of 1e-8 degrees,
 *     distinct per endpoint and version) so a coordinate on the map names its endpoint and
 *     version. Each endpoint's first three requests are refused (503, 503, then an empty 200), as
 *     the old record had it. THE TIMELINE, in simulated time:
 *         0 s        page 1 boots. Every archive at v1; NJ Transit's generation stamped s1.
 *         60-360 s   the backend restarts (every endpoint 503), and from 360 s the eight
 *                    unstamped static endpoints and AirTrain serve v2 (a deploy), as the old
 *                    record's world did. NJ Transit's cold start loads the publication it held.
 *         20 min     NJ Transit's generation is swapped in the running process to v2 (s2): its
 *                    stops renumbered 2026-11-03's way (New York Penn 109 -> 105, Newark Penn
 *                    112 -> 107, 109 handed to North Elizabeth, Hoboken gone), its coordinates
 *                    moved. THE TRAINS POLL FAILS until 40 min, so /api/njt-trains keeps serving
 *                    the rows it decoded under s1: the rows' stamp trails the tables' 20 minutes.
 *         30 min     page 2 boots: within the hour of page 1's boot, inside that window.
 *         40 min 5 s the rows move (5 s past the minute, between two of each page's trains polls),
 *                    and each page's open panel asks its board as they move (named as injected
 *                    below): its 409 moves the tables ahead of the trains on screen until the
 *                    page's next trains poll, the correction round's item 33's window.
 *         1 h-13 h   both tabs hidden and offline, then back at 13 h and every hour after.
 *         13 h 30 m  NJ Transit's second swap, to v3 (s3, the same ids, moved again); the rows
 *                    trail it to 13 h 32 m 5 s, where each open panel asks its board again.
 *         25 h       the end.
 *     NJ Transit's trains name v2's ids once their rows are v2's (a train heading for 109 heads for
 *     North Elizabeth then), and one more train (named as injected) dwells at New York Penn, 109
 *     under v1 and 105 from v2, so a link carried across tables would name North Elizabeth.
 *     /api/alerts carries one stop alert in the numbering of the generation the server held at its
 *     last alerts fetch, modelled every minute at 30 s past it: New York Penn (109) under v1, North
 *     Elizabeth (109) from v2.
 *   - THE HTTP CACHE BOTH PAGES SHARE, modelled by URL under each response's Cache-Control and
 *     ETag: a max-age answer is reused while fresh; one with a validator is revalidated with
 *     If-None-Match, a 304 reusing the stored body; no-store, and no-cache without a validator,
 *     are never reused; a request with cache "reload" goes to the server.
 *   - THE CLOCK, THE TABS, NAVIGATION AND THE DEFERRAL APIs, as the old record modelled them:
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
 *   - A RIDER'S BOARD: each page opens its station panel and selects New York Penn (page 1 at
 *     6 min 40 s, after the restart; page 2 two minutes after its boot), closes the panel as the
 *     rider leaves at 1 h, reopens it at 13 h 20 m and closes it at 14 h, so the panel asks for the
 *     board on its own cadence across both swaps and every NJ Transit arrivals request is counted;
 *     and, as the rows move, each open panel's board is asked once more by its own refresh
 *     (fetchPanelArrivals), before the page's next trains poll (item 33's window, above).
 *
 * WHAT TURNS IT RED: for NJ Transit, a page that does not follow a swap (no request, one without
 * the stamped URL, or more than one per loader per stamp), that lacks a changed coordinate or
 * still draws a replaced one, that keeps a coordinate or an entry for an id the generation lacks,
 * that draws a train's link or glides a train toward a coordinate of a table of another stamp than
 * the rows on screen at any step at which the two differ (item 33), that joins an alert across
 * stamps, that asks a board without ?g= or reads
 * another station's board under a held id, whose panel station stays on its old id, or a second
 * page that draws the old table before its first poll; for the other nine, any request after a
 * loader's first usable answer or any of their v2 drawn (the finding, until Step 4); and, as
 * setup failures, any page error or console warning, a function handed to a guarded stand-in, a
 * tag collision, a stray or unclassified request, a page that stopped polling or navigated, or a
 * probe that could not read the backend.
 *
 * HERMETIC: no socket (fetch is the stub below; the probe uses httpx's ASGI transport inside the
 * containment), no credential, no wall clock in any measurement, nothing written to the
 * repository. About 10 s.
 *
 * RUN IT (from the repository root; PY names the Python with backend/requirements-dev.txt, as
 * run_all.sh's does, else backend/.venv/bin/python, else python3 on PATH):
 *     node docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs
 * Exits 0 while the record matches the code, 1 when it does not.
 *
 * RECORDED DISPOSITION: PARTLY. NJ Transit's two loaders follow both swaps in an open page, one
 * request per loader per stamp at the stamped URL, replacing their tables whole; a page loaded
 * within the hour revalidates and draws the new table; nothing joins across stamps. The other
 * nine loaders, whose archives no server names a stamp for until Step 4, still take one usable
 * answer and stop: "no stamp named, unchanged by rule".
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

const BEFORE =
  "DISPOSITION: VERIFIED  All 11 frontend static loaders retried through 3 refusals, took 1 usable answer each," +
  " then made 0 requests in 25 simulated hours while the backend restarted into a changed, announced publication" +
  " at t = 360 s, the tab came back 13 times and the page polled /api/subways 6001 times; 0 of the changed" +
  " coordinates reached the map.";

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
import httpx
import airtrain_static
import main as app_module
import njt_auth
import njt_static
import pollers
import static_refresh
from feeds import AlertsFetch
_hermetic.verify(announce=False)
gtfs = REPO / "backend" / "tests" / "fixtures" / "njt_gtfs"
archive = Path(tempfile.mkdtemp()) / "njt.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
    for member in sorted(gtfs.glob("*.txt")):
        zf.writestr(zipfile.ZipInfo(member.name, date_time=(2026, 9, 1, 0, 0, 0)), member.read_bytes())
gen = njt_static.build_njt_generation(archive, clock=lambda: 1.0)
gen = replace(gen, identity=replace(gen.identity, content="a1" * 32))
app = app_module.app
app.state.static = {}
static_refresh.assign_njt(app, gen, now=2.0)
app.state.njt_rows_generation = app.state.static["njt"]
entry = app_module._fresh_entry()
entry.update(data=[], fetched_at=1.0, feed_timestamp=1.0, error=None)
app.state.feed_cache = {"njt": entry}
stop_id = next(iter(gen.stops))
app.state.njt_arrivals = {stop_id: []}
alerts = app_module._fresh_alerts_entry()
alerts.update(alerts=[], fetched_at=1.0, health={})
app.state.alerts_cache = alerts
if hasattr(airtrain_static, "read_airtrain"):
    payload, sha = airtrain_static.read_airtrain()
    app.state.airtrain = payload
    app.state.airtrain_read = (payload, sha)
else:
    app.state.airtrain = airtrain_static.load_airtrain()


def seen(r):
    if r is None:
        return None
    return {"status": r.status_code, "cache_control": r.headers.get("cache-control"),
            "etag": r.headers.get("etag") is not None,
            "stamp": r.headers.get("x-static-generations") is not None, "length": len(r.content)}


async def go():
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://probe",
                                 headers={"accept-encoding": "identity"}) as c:
        out = {}
        for name, path in (("njt", "/api/njt-stops"), ("airtrain", "/api/airtrain")):
            bare = await c.get(path)
            named = bare.headers.get("x-static-generations")
            live = await c.get(path + "?g=" + named.split("=", 1)[1]) if named else None
            other = await c.get(path + "?g=ffffffffffffffff")
            etag = bare.headers.get("etag")
            conditional = await c.get(path, headers={"if-none-match": etag}) if etag else None
            out[name] = {"bare": seen(bare), "live": seen(live), "other": seen(other), "conditional": seen(conditional)}
        out["envelope_names_rows"] = "static_generations" in (await c.get("/api/njt-trains")).json()
        out["stale_board_status"] = (await c.get("/api/njt-arrivals/" + stop_id + "?g=ffffffffffffffff")).status_code
        # ALERTFEED'S STAMP: one successful alerts fetch under A (a stubbed fetch, dummy credentials,
        # nothing sent), then B promoted: does /api/alerts name the generation held at the fetch, the one
        # held as it answers, or none? The stub reads the poller's stamp readers where its response
        # arrives, at once, as the real fetch reads them since item 37.
        os.environ[njt_auth.USERNAME_VAR] = "a06-probe"
        os.environ[njt_auth.PASSWORD_VAR] = "a06-probe"

        async def fetched(_client, *, stamp_readers=None):
            stamps = {system: read() for system, read in (stamp_readers or {}).items()}
            return AlertsFetch(alerts=[], suppressed=0, failed={}, served_empty=[], stamps=stamps)

        app_module.fetch_service_alerts = fetched
        await pollers._refresh_alerts(app, None)
        b = replace(gen, identity=replace(gen.identity, content="b2" * 32))
        static_refresh.assign_njt(app, b, now=3.0)
        named = ((await c.get("/api/alerts")).json().get("static_generations") or {}).get("njt")
        out["alerts_stamp"] = {"a1" * 8: "fetch", "b2" * 8: "answer"}.get(named)
        out["alerts_name_held"] = out["alerts_stamp"] is not None
        # THE ROWS' g WHILE THE ROWS TRAIL: the rows decoded under A, B live, A's g asked.
        rows = await c.get("/api/njt-stops?g=" + "a1" * 8)
        out["njt"]["rows"] = {**seen(rows), "names": {"njt=" + "a1" * 8: "rows", "njt=" + "b2" * 8: "live"}.get(
            rows.headers.get("x-static-generations"))}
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
const STATIC = {
  "/api/subway-routes": "subwayRoutes", "/api/subway-stops": "subwayStops", "/api/railroad-routes": "railroadRoutes",
  "/api/railroad-stops": "railroadStops", "/api/airtrain": "airtrain", "/api/path-routes": "pathRoutes",
  "/api/path-stops": "pathStops", "/api/ferry-routes": "ferryRoutes", "/api/ferry-stops": "ferryStops",
  "/api/njt-routes": "njtRoutes", "/api/njt-stops": "njtStops",
};
const NJT = ["/api/njt-stops", "/api/njt-routes"];
const OTHERS = Object.keys(STATIC).filter((u) => !NJT.includes(u));
const LIVE = {
  "/api/buses": "buses", "/api/subways": "subways", "/api/railroads": "railroads", "/api/path": "path",
  "/api/ferry": "ferry", "/api/njt-trains": "njt", "/api/alerts": "alerts",
};
const BOARDS = { subway: "subwayArrivals", railroad: "railroadArrivals", path: "pathArrivals", ferry: "ferryArrivals" };
const ORIGIN = "http://localhost";
const MIN = 60_000;
const HOUR = 60 * MIN;
const [RESTART, BACK] = [60_000, 360_000];
// The rows move 5 s past the minute, between two of each page's trains polls (every 15 s from its
// boot), so a board asked as they move is answered 409 before the next trains poll (item 33's window).
const [SWAP1, ROWS1] = [20 * MIN, 40 * MIN + 5_000];
const PAGE2 = 30 * MIN;
const [SWAP2, ROWS2] = [13 * HOUR + 30 * MIN, 13 * HOUR + 32 * MIN + 5_000];
const END = 25 * HOUR;
const FRAME_MS = MIN;
const STAMP = { 1: "5150aa11c0ffee01", 2: "5150aa22c0ffee02", 3: "5150aa33c0ffee03" };
const AIR_STAMP = { 1: "a1a1a1a1a1a1a1a1", 2: "a2a2a2a2a2a2a2a2" };
const HIDE = ["visibilitychange", "blur", "freeze", "pagehide", "offline"];
const SHOW = ["online", "resume", "pageshow", "visibilitychange", "focus"];
let now = 0; // fake ms since FROZEN_MS

const heldNjt = (t) => (t < SWAP1 ? 1 : t < SWAP2 ? 2 : 3);
const rowsNjt = (t) => (t < ROWS1 ? 1 : t < ROWS2 ? 2 : 3);
const deployed = (t) => (t < BACK ? 1 : 2); // the eight unstamped archives and AirTrain
const down = (t) => t >= RESTART && t < BACK;

// NJ Transit's three publications. v2 is 2026-11-03's renumbering; v3 moves v2's stations again.
const NJT_V2_IDS = { 109: "105", 112: "107" };
const njtStopsAt = (v) => {
  if (v === 1) return FIX.njtStops();
  const moved = FIX.njtStops()
    .filter((s) => NJT_V2_IDS[s.id])
    .map((s) => ({ ...s, id: NJT_V2_IDS[s.id], lat: s.lat + 0.05 * (v - 1) }));
  return [...moved, { id: "109", name: "North Elizabeth", lat: 40.695 + 0.05 * (v - 1), lon: -74.2155, routes: ["9"] }];
};
const njtRoutesAt = (v) => mapLats(FIX.njtRoutes(), (lat) => lat + 0.05 * (v - 1));
const njtVersions = { "/api/njt-stops": njtStopsAt, "/api/njt-routes": njtRoutesAt };

/* ==== OBSERVATION: tagged latitudes ==== */
const tags = new Map(); // tagged latitude -> "endpoint vN"
const collisions = [];
const drawnEver = new Map(); // "endpoint vN" -> latitudes handed to Leaflet
function isPair(v) {
  return Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === "number");
}
function mapLats(v, f) {
  return isPair(v) ? [f(v[0]), v[1]] : Array.isArray(v) ? v.map((x) => mapLats(x, f))
    : v && typeof v === "object" ? Object.fromEntries(Object.entries(v).map(([k, x]) =>
      [k, k === "lat" && typeof x === "number" ? f(x) : mapLats(x, f)])) : v;
}
const added = (e) => ({ ...e, ...(e.id != null && { id: `${e.id}-a06` }), ...(e.route != null && { route: `${e.route}-a06` }) });
const grow = (pub) => (Array.isArray(pub) ? [...pub, ...pub.map(added)]
  : Object.fromEntries(Object.entries(pub).map(([k, v]) => [k, Array.isArray(v) ? grow(v) : v])));
const PUB = {};
Object.keys(STATIC).forEach((url, i) => {
  for (const version of NJT.includes(url) ? [1, 2, 3] : [1, 2]) {
    const raw = NJT.includes(url) ? njtVersions[url](version)
      : version === 1 ? FIX[STATIC[url]]() : mapLats(grow(FIX[STATIC[url]]()), (lat) => lat + 0.05);
    PUB[`${url} v${version}`] = mapLats(raw, (lat) => {
      const tagged = lat + (3 * i + version) * 1e-8;
      if (tags.has(tagged) && tags.get(tagged) !== `${url} v${version}`) collisions.push(tagged);
      tags.set(tagged, `${url} v${version}`);
      return tagged;
    });
  }
});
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
const NJT_STOP_ALERT = (v) => ({
  id: v === 1 ? "njt-stop-penn" : "njt-stop-north-elizabeth", system: "njt",
  header: v === 1 ? "New York Penn Station platforms closed" : "North Elizabeth platforms closed",
  description: null, effect: "NO_SERVICE", cause: "MAINTENANCE", routes: [], stops: ["109"],
  starts_at: FIX.FROZEN_S - 600, ends_at: null,
});
const ALERT_HEADERS = [NJT_STOP_ALERT(1).header, NJT_STOP_ALERT(2).header];
const staticCount = new Map(); // endpoint -> requests that reached the server (its first three are refused)
function serverAnswer(url, ifNoneMatch) {
  const u = url.split("?")[0];
  const g = new URLSearchParams(url.split("?")[1] ?? "").getAll("g");
  if (STATIC[u]) {
    const n = staticCount.get(u) ?? 0;
    staticCount.set(u, n + 1);
    if (down(now) || n < 2) return { status: 503, body: { detail: "warming" }, head: {}, refused: true };
    if (n === 2) return { status: 200, body: [], head: { "cache-control": "no-cache" }, refused: true };
    const live = NJT.includes(u) ? heldNjt(now) : deployed(now);
    const archive = NJT.includes(u) ? "njt" : u === "/api/airtrain" ? "airtrain" : null;
    if (!archive) return { status: 200, body: structuredClone(PUB[`${u} v${live}`]), head: { "cache-control": "public, max-age=3600" }, version: live };
    const policy = POLICY[archive];
    // ITEM 32, WHERE THE PROBE READ IT: the `g` of the generation the rows were decoded under, while
    // that is not the live one, answered with the rows' generation under its own stamp.
    const rows = archive === "njt" ? rowsNjt(now) : null;
    const rowsG = policy.rows && policy.rows.names === "rows" && rows !== live && g.length === 1 && g[0] === STAMP[rows];
    const version = rowsG ? rows : live;
    const body = structuredClone(PUB[`${u} v${version}`]);
    const stamp = archive === "njt" ? STAMP[version] : AIR_STAMP[version];
    const kind = rowsG ? "rows" : !g.length ? "bare" : g.length === 1 && g[0] === stamp ? "live" : "other";
    const rule = policy[kind] ?? policy.bare;
    const etag = rule.etag ? `"${stamp}.${bodyHash(body)}"` : null;
    const head = { "cache-control": rule.cache_control, ...(etag && { etag }),
      ...(rule.stamp && { "x-static-generations": `${archive}=${stamp}` }) };
    const matches = etag && ifNoneMatch && ifNoneMatch.split(",").some((t) => t.trim().replace(/^W\//, "") === etag);
    if (matches && policy.conditional && policy.conditional.status === 304) return { status: 304, body: null, head, version };
    return { status: 200, body, head, version };
  }
  if (down(now) && (LIVE[u] || /-arrivals\//.test(u))) return { status: 503, body: { detail: "warming" }, head: {} };
  if (u === "/api/njt-trains") {
    const rows = rowsNjt(now);
    const body = restamp(FIX.njt());
    // Hoboken is gone from v2 on: its dwelling train is at Newark Penn, 107, instead. The train
    // heading for 109 heads for North Elizabeth under v2, which is what 109 names then.
    if (rows > 1) for (const t of body.trains) if (t.stop_id === "12") t.stop_id = "107";
    // A train dwelling at New York Penn (named as injected), at the id its rows' generation gives it:
    // 109 under v1, which v2 hands to North Elizabeth, and 105 from v2. Its link is item 33's case.
    body.trains.push({ ...body.trains.find((t) => t.id === "NJ_6633"), id: "NJ_A06", trip_id: "NJ_A06", train_num: "A06",
      route_id: "9", headsign: "Trenton", stop_id: rows > 1 ? "105" : "109", stop_name: "New York Penn Station",
      latitude: 40.750568, longitude: -73.993519 });
    if (POLICY.envelope_names_rows) body.static_generations = { njt: STAMP[rows] };
    return { status: 200, body, head: { "cache-control": "no-store" }, rows };
  }
  if (u === "/api/alerts") {
    // THE SERVER'S ALERTS POLL, every minute at 30 s past it: the alerts it serves are its last
    // fetch's, numbered as the generation it held then. AlertFeed names that generation where the
    // probe read item 36's rule, and the one held as it answers where it read item 22's.
    const fetchedAt = Math.floor((now - 30_000) / MIN) * MIN + 30_000;
    const held = POLICY.alerts_stamp === "answer" ? heldNjt(now) : heldNjt(fetchedAt);
    const body = { ...restamp(FIX.alerts()), alerts: [NJT_STOP_ALERT(heldNjt(fetchedAt))] };
    if (POLICY.alerts_stamp) body.static_generations = { njt: STAMP[held] };
    return { status: 200, body, head: { "cache-control": "no-store" }, held };
  }
  if (u.startsWith("/api/njt-arrivals/")) {
    const rows = rowsNjt(now);
    const id = decodeURIComponent(u.split("/").pop());
    const stops = Object.fromEntries(njtStopsAt(rows).map((s) => [s.id, s]));
    if (POLICY.stale_board_status === 409 && g.length && (g.length !== 1 || g[0] !== STAMP[rows])) {
      return { status: 409, body: { detail: "stale" }, head: { "cache-control": "no-store", "x-static-generations": `njt=${STAMP[rows]}` }, rows };
    }
    if (!stops[id]) return { status: 404, body: { detail: `Unknown NJ Transit stop ${id}.` }, head: {}, rows };
    const body = { ...restamp(FIX.njtArrivals()), stop_id: id, stop_name: stops[id].name,
      ...(POLICY.envelope_names_rows && { static_generations: { njt: STAMP[rows] } }) };
    return { status: 200, body, head: { "cache-control": "no-store" }, rows };
  }
  const board = /^\/api\/(subway|railroad|path|ferry)-arrivals\//.exec(u);
  if (board) return { status: 200, body: restamp(FIX[BOARDS[board[1]]]()), head: { "cache-control": "no-store" } };
  if (LIVE[u]) return { status: 200, body: restamp(FIX[LIVE[u]]()), head: { "cache-control": "no-store" } };
  return null;
}

/* ==== THE HTTP CACHE BOTH PAGES SHARE ==== */
const httpCache = new Map(); // url -> { body, head, storedAt, maxAge, etag }
const cacheStats = { hits: 0, revalidated: 0, notModified: 0 };
function storeable(answer) {
  const cc = answer.head["cache-control"] ?? "";
  if (answer.status !== 200 || /no-store/.test(cc)) return null;
  const maxAge = /no-cache/.test(cc) ? 0 : Number((/max-age=(\d+)/.exec(cc) ?? [])[1] ?? 0);
  if (!maxAge && !answer.head.etag) return null;
  return { body: answer.body, head: answer.head, storedAt: now, maxAge, etag: answer.head.etag ?? null, version: answer.version };
}
function viaCache(url, init) {
  const stored = init.cache === "reload" ? null : httpCache.get(url);
  if (stored && stored.maxAge > 0 && now - stored.storedAt < stored.maxAge * 1000) {
    cacheStats.hits += 1;
    return { ...stored, status: 200, fromCache: true };
  }
  const answer = serverAnswer(url, stored?.etag ?? null);
  if (!answer) return null;
  if (stored?.etag) cacheStats.revalidated += 1;
  if (answer.status === 304 && stored) {
    cacheStats.notModified += 1;
    const refreshed = { ...stored, head: { ...stored.head, ...answer.head }, storedAt: now };
    httpCache.set(url, refreshed);
    return { ...refreshed, status: 200, server: true };
  }
  const keep = storeable(answer);
  if (keep) httpCache.set(url, keep);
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

function makePage(name, selectAfterMs) {
  const page = { name, gen: 0, boots: 0, requests: [], navigations: [], listeners: [], visible: true, calls: 0,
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
    // The name the page holds for an NJ Transit id at the moment it asks for that id's board.
    if (record.path.startsWith("/api/njt-arrivals/")) {
      const key = `NJT|${decodeURIComponent(record.path.split("/").pop())}`;
      record.held = inPage(page, `(stationRegistry.find((e) => e.key === ${JSON.stringify(key)}) || {}).name`);
    }
    page.requests.push(record);
    const answer = viaCache(url, init);
    if (!answer) { record.answer = "unclassified"; return new Promise(() => {}); }
    Object.assign(record, { status: answer.status, fromCache: !!answer.fromCache, server: !!answer.server,
      refused: !!answer.refused || answer.status === 503, version: answer.version, rows: answer.rows,
      held_v: answer.held, named: answer.body && answer.body.stop_name });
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
  // A RIDER'S BOARD (named as injected): the panel open and New York Penn selected, so the panel
  // asks for its board on its own cadence.
  timeout(() => {
    inPage(page, "stationsPanel.hidden = false;");
    const key = inPage(page, `(stationRegistry.find((e) => e.kind === "njt" && e.name === "New York Penn Station") || {}).key`);
    if (key) inPage(page, `selectStation(${JSON.stringify(key)})`);
    page.selected = key ?? null;
  }, page.selectAfterMs);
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
// The version of the NJ Transit stations table a page holds, read off its registry's tagged latitudes.
function njtTable(page) {
  const lats = inPage(page, `stationRegistry.filter((e) => e.kind === "njt").map((e) => e.lat)`);
  const versions = new Set(lats.map((lat) => tags.get(lat)).filter(Boolean).map((l) => Number(l.split(" v")[1])));
  return versions.size === 1 ? [...versions][0] : versions.size ? "mixed" : null;
}
const tally = { alertsAcross: 0, mixed: 0, samples: 0, stepsAcross: 0, linksAcross: 0, glidesJoinedAcross: 0,
  linksAgreed: 0, glidesAgreed: 0 };
// ITEM 33: the links the page draws for its NJ Transit trains (njt.js's popup composes exactly this,
// njtAtItsStation then crossLinkHtml), and the version of the table each glide's target came from.
const LINKS = "[...njtTrainRecords.values()].filter((r) => njtAtItsStation(r.latest) && crossLinkHtml(`NJT|${r.latest.stop_id}`)).length";
const GLIDE_LATS = "[...njtTrainRecords.values()].filter((r) => r.glide).map((r) => r.glide.latitude)";
function sample(page) {
  if (!page.gen || page.loaded.length !== scripts.length) return;
  // Only after a timer that asked something: a countdown tick changes no table and no row.
  if (page.sampledAt === page.requests.length) return;
  page.sampledAt = page.requests.length;
  tally.samples += 1;
  const table = njtTable(page);
  if (table === "mixed") tally.mixed += 1;
  if (table == null) return;
  // The generation the last trains answer the page took was decoded under, against the table it holds.
  const trains = page.requests.findLast((r) => r.path === "/api/njt-trains" && r.status === 200);
  // ITEM 33, AT EVERY STEP AT WHICH THE TABLE'S STAMP DIFFERS FROM THE STAMP OF THE ENVELOPE THAT
  // SUPPLIED THE TRAINS ON SCREEN: the links drawn, and the glides joined to the table of another
  // stamp than their rows' (a glide's target latitude names its table's version). Counted while
  // the two agree as well, so a page that drew nothing at all would not pass for one that withheld.
  if (trains) {
    const links = inPage(page, LINKS);
    const joined = inPage(page, GLIDE_LATS).filter((lat) => Number(String(tags.get(lat) ?? "").split(" v")[1]) !== trains.rows).length;
    const glides = inPage(page, GLIDE_LATS).length;
    if (trains.rows !== table) {
      tally.stepsAcross += 1;
      tally.linksAcross += links;
      tally.glidesJoinedAcross += joined;
    } else {
      tally.linksAgreed += links;
      tally.glidesAgreed += glides;
    }
  }
  // AN NJ TRANSIT ALERT JOINED TO A STATION WHILE THE PAGE'S TABLE AND ALERTFEED'S DIFFERED: the
  // generation the last alerts answer the page took was the server's, against the page's table.
  const alerts = page.requests.findLast((r) => r.path === "/api/alerts" && r.status === 200);
  if (alerts && alerts.held_v !== table) {
    const blocks = inPage(page, `stationRegistry.filter((e) => e.kind === "njt").map((e) => stationAlertsBlock("njt", e, null)).join("")`);
    tally.alertsAcross += ALERT_HEADERS.filter((h) => blocks.includes(h)).length;
  }
}

/* ==== RUN THE WORLD ==== */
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
function snapshot(label) {
  snapshots[label] = pages.filter((p) => p.gen).map((page) => ({
    page: page.name, drawn: tagsDrawnNow(page), table: njtTable(page),
    coords: inPage(page, "[...njtStopCoords.keys()]"),
    registry: inPage(page, "stationRegistry.map((e) => e.key)"),
    panel: inPage(page, "panelStation ? panelStation.key : null"),
  }));
}
const drawnOf = (drawn, label) => [...drawn.values()].filter((l) => l === label).length;

const page1 = makePage("page 1", BACK + 40_000);
const page2 = makePage("page 2", 2 * MIN);
boot(page1);
await settle();
let returns = 0;
const events = [
  [PAGE2, async () => {
    boot(page2);
    await settle();
    await settle();
    const drawn = tagsDrawnNow(page2);
    page2.firstDraw = { v1: drawnOf(drawn, "/api/njt-stops v1"), v2: drawnOf(drawn, "/api/njt-stops v2"),
      cached: page2.requests.filter((r) => OTHERS.includes(r.path) && r.fromCache).length };
  }],
  // The rider closes the panel as they leave at 1 h, reopens it at 13 h 20 m to watch New York Penn
  // across the second swap, and closes it at 14 h (a rider's actions, named as injected; a board's
  // one-second countdown otherwise runs for all 25 hours on both pages, at no gain to any claim).
  // Through the panel's own state (its hidden flag, and stopPanelArrivals and resumePanelArrivals,
  // which its close and open call), not the close and open paths themselves, whose focus and
  // inertness walks have no end over stand-in elements.
  [1 * HOUR, async () => { for (const p of pages) { inPage(p, "stationsPanel.hidden = true; stopPanelArrivals();"); p.visible = false; dispatch(p, HIDE); } }],
  [13 * HOUR + 20 * MIN, async () => { for (const p of pages) inPage(p, "stationsPanel.hidden = false; resumePanelArrivals();"); }],
  [14 * HOUR, async () => { for (const p of pages) inPage(p, "stationsPanel.hidden = true; stopPanelArrivals();"); }],
  [SWAP2 - 5 * MIN, async () => snapshot("before the second swap")],
  // ITEM 33'S WINDOW (named as injected): as the rows move, each page's open panel asks its board, by
  // its own refresh, before the page's next trains poll. Its 409 moves the page's tables ahead of the
  // trains on screen until that poll, and every step until then is sampled.
  ...[ROWS1, ROWS2].map((at) => [at, async () => {
    for (const p of pages.filter((q) => q.gen)) {
      inPage(p, "fetchPanelArrivals({ refresh: true });");
      await settle();
      sample(p);
    }
  }]),
];
for (let hour = 13; hour <= 25; hour += 1) {
  events.push([hour * HOUR, async () => { returns += 1; for (const p of pages) { p.visible = true; dispatch(p, SHOW); } }]);
}
events.sort((a, b) => a[0] - b[0]);
for (const [at, fn] of events) {
  await runUntil(at);
  await fn();
  await settle();
}
await runUntil(END);
snapshot("at the end");

/* ==== THE CHECKS ==== */
const results = [];
const check = (name, ok, measured, expected) => {
  results.push(ok);
  console.log(`  ${ok ? "PASS" : "FAIL"}  ${name}\n        measured: ${measured}\n        expected: ${expected}`);
};
const clockOf = (ms) => `${Math.floor(ms / MIN)} min ${(ms % MIN) / 1000} s`;
const asked = (page, from, to, paths) => page.requests.filter((r) => r.t >= from && r.t < to && paths.includes(r.path));
const arrivals = pages.flatMap((p) => p.requests.filter((r) => r.path.startsWith("/api/njt-arrivals/")));

console.log("A06 (Medium): frontend static loaders and a changed static generation");
console.log(`  page scripts, one node:vm context per page, in index.html order: ${page1.loaded.join(", ")}`);
console.log(`  the backend's policy, read from the real app: ${JSON.stringify(POLICY)}`);
console.log(`  timeline: restart ${RESTART / 1000} to ${BACK / 1000} s; NJ Transit swapped at ${SWAP1 / MIN} min (its rows at`
  + ` ${clockOf(ROWS1)}) and at ${SWAP2 / MIN} min (its rows at ${clockOf(ROWS2)}); page 2 at ${PAGE2 / MIN} min; the end at ${END / HOUR} h`);
console.log(`  the shared HTTP cache: ${cacheStats.hits} answers reused while fresh, ${cacheStats.revalidated} revalidated,`
  + ` ${cacheStats.notModified} answered 304`);
console.log("\n  static endpoint        page 1: requests (s) after its first usable answer              page 2: requests (s)");
for (const url of Object.keys(STATIC)) {
  const first = page1.requests.find((r) => r.path === url && r.status === 200 && !r.refused);
  const later = first ? page1.requests.filter((r) => r.path === url && r.t > first.t) : [];
  const fmt = (rs) => JSON.stringify(rs.map((r) => `${Math.round(r.t / 1000)}${r.url.includes("?g=") ? " g" : ""}`
    + `${r.fromCache ? " cached" : ""}`).slice(0, 5));
  console.log(`  ${url.padEnd(22)} ${fmt(later).padEnd(62)} ${fmt(page2.requests.filter((r) => r.path === url))}`);
}
console.log(`\n  NJ Transit boards asked: ${arrivals.length}, ${arrivals.filter((r) => r.status === 409).length} answered 409`
  + ` (never printed); samples taken after every timer: ${tally.samples}`);
console.log(`  item 33: ${tally.stepsAcross} steps at which the table's stamp differed from the trains' envelope's: links drawn`
  + ` ${tally.linksAcross}, glides joined ${tally.glidesJoinedAcross} (while they agreed: ${tally.linksAgreed} links,`
  + ` ${tally.glidesAgreed} glides)`);

console.log("\nSETUP");
for (const page of pages) {
  check(`${page.name}: every first-party script index.html loads ran`, page.loaded.length === scripts.length && scripts.length > 0,
    `${page.loaded.length} of ${scripts.length}`, "all of them");
}
check("the pages raised no error and logged no warning", pageErrors.length === 0,
  `${pageErrors.length}${pageErrors.length ? `, first: ${pageErrors[0]}` : ""}`, "0");
check("no function was handed to a member this script does not model (its callback would never run)", handed.length === 0,
  `${handed.length}${handed.length ? `, first: ${handed[0]}` : ""}`, "0");
check("every tagged latitude names one endpoint and one version", collisions.length === 0 && tags.size > 0,
  `${tags.size} tagged latitudes, ${collisions.length} collisions`, "0 collisions");
check("no request left the page's origin", strays.length === 0, `${strays.length} ${JSON.stringify(strays.slice(0, 3))}`, "0");
const unclassified = pages.flatMap((p) => p.requests.filter((r) => r.answer === "unclassified").map((r) => r.path));
check("every request was classified (a new endpoint needs this script re-read)", unclassified.length === 0,
  `${unclassified.length} ${JSON.stringify(unclassified.slice(0, 3))}`, "0");
check("the backend's policy was read from the real app", !POLICY.error, POLICY.error ?? "read", "read");
for (const page of pages) {
  const polls = page.requests.filter((r) => r.path === "/api/subways");
  check(`${page.name} polled to the end and was never navigated`,
    polls.length > 24 && polls.at(-1).t >= END - MIN && page.navigations.length === 0,
    `${polls.length} polls, the last at ${polls.length ? polls.at(-1).t / 1000 : "never"} s; ${page.navigations.length} navigations`,
    "more than 24, the last in the final minute; 0");
}

console.log("\nCONTROL: before a usable answer the loaders retry, and what they take reaches the map");
const retried = Object.keys(STATIC).filter((url) => page1.requests.filter((r) => r.path === url).findIndex((r) => !r.refused) === 3);
check("page 1: each loader retried through all three refusals before its first usable answer", retried.length === 11,
  `${retried.length} of 11`, "11 of 11");
const reached = Object.keys(STATIC).filter((url) => (drawnEver.get(`${url} v1`) ?? 0) > 0);
check("each loader's first usable answer (v1) reached the map", reached.length === 11, `${reached.length} of 11`, "11 of 11");

console.log("\nTHE REPAIR, NJ TRANSIT: an open page follows each swap of its generation");
for (const [label, from, to, rowsAt, stamp] of [["the first swap", SWAP1, SWAP2, ROWS1, STAMP[2]], ["the second swap", SWAP2, END + 1, ROWS2, STAMP[3]]]) {
  const rs = asked(page1, from, to, NJT);
  check(`page 1, ${label}: one request per NJ Transit loader, at the stamped URL, once the rows named the stamp`,
    rs.length === 2 && NJT.every((u) => rs.filter((r) => r.path === u).length === 1) && rs.every((r) => r.url.endsWith(`?g=${stamp}`) && r.t >= rowsAt),
    JSON.stringify(rs.map((r) => `${r.url} at ${r.t / 1000} s`)), `one each, ?g=${stamp}, from ${rowsAt / 1000} s (before Step 3: none)`);
}
const othersAsked = [...asked(page1, BACK, END + 1, OTHERS), ...asked(page2, PAGE2 + 10_000, END + 1, OTHERS)];
check("no request for a loader whose archive no answer named a stamp for", othersAsked.length === 0,
  `${othersAsked.length} ${JSON.stringify(othersAsked.slice(0, 3).map((r) => r.url))}`, "0");
for (const [label, version] of [["before the second swap", 2], ["at the end", 3]]) {
  for (const snap of snapshots[label]) {
    const want = NJT.map((u) => tagsOf(`${u} v${version}`).length);
    const have = NJT.map((u) => drawnOf(snap.drawn, `${u} v${version}`));
    check(`${snap.page}, ${label}: every coordinate of NJ Transit's v${version} drawn, stations and lines`,
      have[0] === want[0] && have[1] === want[1], `${have[0]} of ${want[0]} station and ${have[1]} of ${want[1]} line latitudes`,
      "all of them (before Step 3: none)");
    const replaced = [1, 2, 3].filter((n) => n !== version).flatMap((n) => NJT.map((u) => drawnOf(snap.drawn, `${u} v${n}`)))
      .reduce((a, b) => a + b, 0);
    check(`${snap.page}, ${label}: no coordinate of a replaced NJ Transit table still drawn`, replaced === 0, `${replaced}`, "0");
    const ids = new Set(njtStopsAt(version).map((s) => s.id));
    const stale = snap.coords.filter((id) => !ids.has(id));
    check(`${snap.page}, ${label}: no njtStopCoords entry for an id the generation lacks`, stale.length === 0, JSON.stringify(stale), "[]");
    const dupes = snap.registry.filter((k, i) => snap.registry.indexOf(k) !== i);
    const lacking = snap.registry.filter((k) => k.startsWith("NJT|") && !ids.has(k.slice(4)));
    check(`${snap.page}, ${label}: no duplicate registry entry, and none for an id the generation lacks`,
      dupes.length === 0 && lacking.length === 0, `${dupes.length} duplicates; ${JSON.stringify(lacking)}`, "0; []");
    check(`${snap.page}, ${label}: its panel's station followed New York Penn to its new id`, snap.panel === "NJT|105",
      String(snap.panel), "NJT|105");
  }
}
check(`item 33: at the ${tally.stepsAcross} steps at which the table's stamp and that of the envelope supplying the trains on screen differed, no link drawn`,
  tally.stepsAcross > 0 && tally.linksAcross === 0, `${tally.linksAcross} links at ${tally.stepsAcross} steps`, "0, at more than 0 steps");
check("item 33: at those steps, no train glided toward a coordinate of a table of another stamp than its rows'", tally.glidesJoinedAcross === 0,
  `${tally.glidesJoinedAcross}`, "0");
check("item 33's control: while the two agreed, the page drew links and glided trains (the counts above can see them)",
  tally.linksAgreed > 0 && tally.glidesAgreed > 0, `${tally.linksAgreed} links, ${tally.glidesAgreed} glides`, "more than 0 each");
check("no NJ Transit alert joined to a station while AlertFeed's generation and the page's table differed",
  tally.alertsAcross === 0, `${tally.alertsAcross}`, "0");
check("no page held two NJ Transit tables at once", tally.mixed === 0, `${tally.mixed} samples`, "0");
const bare = arrivals.filter((r) => !r.url.includes("?g="));
check("every NJ Transit board was asked with ?g= of the table its id came from", bare.length === 0 && arrivals.length > 0,
  `${bare.length} of ${arrivals.length} without it`, "0 of more than 0");
const wrong = arrivals.filter((r) => r.status === 200 && r.held && r.named !== r.held);
check("no board was answered under another station's name than the page holds for its id", wrong.length === 0,
  `${wrong.length} ${JSON.stringify(wrong.slice(0, 2).map((r) => `${r.url}: held ${r.held}, answered ${r.named}`))}`, "0");

console.log("\nTHE REPAIR, A SECOND PAGE WITHIN THE HOUR, through the cache the first one filled");
const first = page2.firstDraw ?? {};
check("page 2, before its first poll: the server's NJ Transit table (v2), revalidated, and none of the cached v1",
  first.v2 === tagsOf("/api/njt-stops v2").length && first.v1 === 0,
  `${first.v2} v2 and ${first.v1} v1 station latitudes drawn`, `${tagsOf("/api/njt-stops v2").length} and 0`);
// Each loader's requests after its first usable answer, while the rows trailed its tables.
const ahead = NJT.flatMap((u) => {
  const log = asked(page2, PAGE2, ROWS1, [u]);
  return log.slice(log.findIndex((r) => r.status === 200 && !r.refused) + 1);
});
check("page 2, while the rows trail its tables: one request per NJ Transit loader after its first answer, no more (ruling 26)",
  ahead.length === 2 && NJT.every((u) => ahead.filter((r) => r.path === u).length === 1),
  `${ahead.length} over ${(ROWS1 - PAGE2) / MIN} minutes of polls: ${JSON.stringify(ahead.map((r) => r.url))}`, "2, one per loader");

console.log("\nTHE FINDING'S REMAINDER: the other nine loaders, which no server names a stamp for until Step 4");
const otherV2 = OTHERS.filter((u) => u !== "/api/airtrain")
  .map((u) => drawnOf(snapshots["at the end"].find((s) => s.page === "page 1").drawn, `${u} v2`)).reduce((a, b) => a + b, 0);
check("page 1: no stamp named, unchanged by rule: the nine took one usable answer, and none of their v2 is drawn",
  asked(page1, BACK, END + 1, OTHERS).length === 0 && otherV2 === 0,
  `${asked(page1, BACK, END + 1, OTHERS).length} requests; ${otherV2} v2 latitudes drawn`, "0; 0 (Step 4 changes this)");
console.log(`  page 2 took ${first.cached} of the nine tables from the cache page 1 filled within the hour, as on main;`
  + " AirTrain's is stamped and revalidates, and no live answer names AirTrain.");

const polls = page1.requests.filter((r) => r.path === "/api/subways").length;
if (results.every(Boolean)) {
  console.log(`\nDISPOSITION: PARTLY  NJ Transit's 2 loaders followed both swaps of its generation in an open page, 1 request`
    + ` each per stamp at the stamped URL, drawing every changed coordinate and none of a replaced table; a page loaded`
    + ` within the hour revalidated and drew the new table; nothing joined across stamps. The other 9 loaders: no stamp`
    + ` named, unchanged by rule until Step 4. Page 1 polled /api/subways ${polls} times and came back ${returns} times.`);
  console.log(`BEFORE: ${BEFORE}`);
  process.exit(0);
}
console.log("\nDISPOSITION: NOT AS RECORDED, see the failed checks above");
console.log(`BEFORE: ${BEFORE}`);
process.exit(1);
