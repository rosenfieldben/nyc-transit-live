#!/usr/bin/env python3
"""F09 (P2), "Invalid numeric coordinates can corrupt output or kill warmup": reproduction.

THE AUDIT'S CLAIM, quoted from docs/reviews/audit-2026-09-05.md section 1:

    "`float()` accepts values such as `nan` and `inf`. The parsers do not
    consistently apply finite and geographic range checks. An actual subway-stops
    ASGI response containing a parsed NaN returned **HTTP 200 with `lat:null`**,
    rather than a 500; the frontend passes that coordinate directly to Leaflet,
    where null is numerically coerced to zero.

     A separate NJT reproduction passed accepted NaN shape points into the real
     geometry builder. It raised `ValueError: cannot convert float NaN to
     integer`. Because derived geometry is built outside the warmup's
     catch/retry block, the task terminated while its status remained `loading`."

RUN IT (from the repo root):

    cd /home/user/nyc-transit-live && \
      ./.venv/bin/python docs/reviews/audit-2026-09-05/f09_nonfinite_coordinates.py

WHAT THIS SCRIPT MEASURES, AND HOW.

Half (a), the subway side:
  1. The REAL parsers backend/static_data.py::_parse_stops_rows and
     ::_parse_stations_rows (the second is the audit's L146 anchor) are fed a
     stops.txt whose coordinate column carries nan / inf / -inf / an out-of-range
     number / junk / empty. Which tokens survive the parse is the measurement.
  2. The REAL ASGI app (backend/main.py::app, driven over httpx.ASGITransport with
     no lifespan) serves GET /api/subway-stops from that parsed dict. The status
     code and the response bytes are printed verbatim.
  3. The REAL vendored Leaflet 1.9.4 (frontend/vendor/leaflet/leaflet.js, the
     production asset) is loaded into a node:vm and handed the coordinates out of
     THAT response body through the same call the production line makes
     (frontend/systems/subway.js: L.circleMarker([station.lat, station.lon])).
     Leaflet's own projection (L.CRS.EPSG3857.latLngToPoint) then says where the
     marker lands. Both source support and execution, as reported below.
  4. Blast radius beyond the marker: the REAL subway decoder
     backend/feeds/subway.py::_decode_trains is run over the committed capture
     backend/tests/fixtures/subway_1_7_s.pb with one stop of the committed
     subway_1_7_s_stops.json holding a NaN latitude.

Half (b), the NJ Transit side:
  5. The REAL parser backend/njt_static.py::_parse_shapes (the audit's L316
     anchor) reads the COMMITTED fixture backend/tests/fixtures/njt_gtfs/shapes.txt
     with one row's shape_pt_lat overwritten by nan / inf / -inf.
  6. The REAL builder njt_static.build_njt_route_shapes consumes the whole
     fixture publication parsed by the REAL njt_static._parse_open, and the exact
     exception (type, message, raising line) is printed.
  7. The REAL warmup backend/warmups.py::_warm_njt_static is driven as an asyncio
     task against the real app object, over a stand-in load_njt_static that runs the
     REAL builder (njt_static.build_njt_generation, in asyncio.to_thread as the real
     loader runs it) over step 6's publication with its nan, written to a temp file.
     Where the builder is called from, what each attempt raised and through which
     frames, the warmup's own log line, whether the task is still running after three
     failed attempts, the derived status, what app.state holds, and the live
     /api/njt-stops, /api/njt-routes and /api/status answers are printed. FIXED on
     claude/release2-step1-njt-refresh: see BEFORE AND AFTER below.
  8. Since Step 1 a running process also builds NJ Transit generations, in its refresh
     (backend/static_refresh.py::check_njt). The same publication is offered as a
     candidate to the real app holding a generation built from the clean fixture: the
     refresh gates' verdict on it alone, the check's outcome and record, the generation
     held after it, the cache directory and the served endpoints are printed (the
     design's 5.1 item 40).

BEFORE AND AFTER, half (b) step 7. docs/design/static-refresh.md, section 6's last
paragraph: F09 rides "Step 1 for NJ Transit's builder"; its 5.1 item 40: the builder
"raising on a nonfinite coordinate ... is a refusal that keeps the live generation".
  BEFORE (this script's record at e96e4cc, measured by step 7 on the tree at that
  commit): build_njt_route_shapes was called at warmups.py:463, after the warmup's try
  (line 415) and its 'except Exception' (431). The warmup task terminated with
  "ValueError: cannot convert float NaN to integer" escaping there (raised at
  route_geometry.py:345), so no retry was scheduled; njt_static_status stayed "loading"
  forever; /api/njt-stops and /api/njt-routes answered 503 and /api/status njt_static
  "loading"; and partial state was published before the raise (njt_stops and
  njt_station_routes, 164 each, while njt_routes, njt_trips and njt_stop_schedule were
  never assigned).
  AFTER, asserted below: build_njt_route_shapes is called from
  njt_static.generation_from_parse, which build_njt_generation calls, which
  load_njt_static runs in asyncio.to_thread at the warmup's own awaited call inside its
  try. The builder's ValueError lands in the warmup's 'except Exception', which logs the
  failed load and retries (_fail_and_wait): the task is still running after three failed
  attempts. The derived status (static_refresh.njt_static_status) reads "failed"; no
  generation is held and no other app.state field is assigned, so no partial table is
  published; /api/njt-stops and /api/njt-routes answer [] under no-cache and /api/status
  njt_static reads "failed". Step 8: a refresh offered the same publication reads
  "refused", keeps the live generation (the same object) and serves it on.

RECORDED DISPOSITION: PARTLY. Half (a), and half (b) steps 5 and 6, reproduce as the audit
recorded them: the finite and range checks the parsers lack are not built on
claude/release2-step1-njt-refresh (5.1 item 40), so nan still parses and the builder still
raises. Half (b) step 7, the NJ Transit warmup, is FIXED there.

WHAT IS INJECTED (everything else is production code or committed fixture bytes):
  * the nonfinite coordinate tokens in the CSV rows listed above,
  * njt_static.load_njt_static, replaced by a coroutine that runs the REAL
    njt_static.build_njt_generation in asyncio.to_thread, as load_njt_static does once
    its archive is on disk, over the poisoned publication written to a temp file (this
    is what keeps the run hermetic: no download, no NJT host, NO MINT),
  * njt_auth.is_configured, replaced by a lambda returning True so the warmup
    does not take its not-configured short circuit. NO NJT credential is set,
    read or invented anywhere in this file.
  * main.STATIC_RETRY_S, shrunk to 0.05 s: the documented ceiling every rung of the
    warmup's retry schedule is capped at, so three retries take a fraction of a second.
  * the app.state fields backend/main.py's lifespan would set, assigned directly
    because the lifespan (which would start pollers and downloads) is not run.
  * step 8 only: njt_static.NJT_STATIC_ZIP, pointed into the temp directory (a refresh
    writes its stage beside the cache file), and a static_refresh.RefreshIO whose clock
    is the instant recorded in the committed njt_tu_expected.json, whose fetch returns
    the poisoned bytes without a socket, and whose borrow returns a placeholder
    BorrowedToken: no NJ Transit token, read by nothing but the injected fetch, which
    ignores it.

HERMETIC: a socket guard installed below fails the run if anything attempts a
connect or a DNS lookup. No wall-clock dependence: the subway decoder is driven
at the `now` recorded in the committed subway_1_7_s_expected.json, and the refresh
at the one in njt_tu_expected.json, not today.

EXIT: 0 while every recorded behavior still holds, 1 with the failing checks named.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import math
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import traceback
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
FIXTURES = BACKEND / "tests" / "fixtures"
FRONTEND = REPO / "frontend"
# CONTAINMENT, INSTALLED BEFORE THE FIRST BACKEND IMPORT. The pop below this used to
# be the whole scrub and it was not one: env_seams calls load_dotenv when it is
# imported, which refills any credential the pop removed. The addresses set here are
# what make this process unable to reach NJ Transit at all, credentials or not. See
# _hermetic for the leak this closes and the measurement behind it.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.contain()

sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))


# ---------------------------------------------------------------------------
# Hermeticity guard: nothing here may reach the network, and NJT least of all.
# ---------------------------------------------------------------------------
class _NetworkAttempted(RuntimeError):
    pass


_dial_attempts: list[str] = []


def _blocked(*args, **kwargs):
    _dial_attempts.append(repr(args[:2]))
    raise _NetworkAttempted("this reproduction is hermetic; no outbound connection is allowed")


socket.socket.connect = _blocked  # type: ignore[method-assign]
socket.socket.connect_ex = _blocked  # type: ignore[method-assign]
socket.create_connection = _blocked  # type: ignore[assignment]
socket.getaddrinfo = _blocked  # type: ignore[assignment]

# main must be imported before warmups: warmups imports main, and main imports
# names back out of warmups, so importing warmups first hits the half-built module.
import main  # noqa: E402
import warmups  # noqa: E402

import feeds  # noqa: E402
import held_generations  # noqa: E402  (the shared setup helper: Release 2, Step 4a)
import httpx  # noqa: E402
import njt_auth  # noqa: E402
import njt_static  # noqa: E402
import static_data  # noqa: E402
import static_refresh  # noqa: E402
import static_shared  # noqa: E402

# CONTAINMENT, ASSERTED NOW THAT THE BACKEND HAS BEEN IMPORTED. env_seams ran
# load_dotenv during those imports, so this is where the credentials it may have
# refilled are dropped again and where the addresses are checked against the real
# NJ Transit host. Raises rather than warns: a script that cannot prove it is
# contained must not run at all.
_hermetic.verify()



CHECKS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, detail: str = "") -> bool:
    CHECKS.append((bool(ok), label, detail))
    return bool(ok)


def rule(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def nonfinite(value) -> bool:
    return isinstance(value, float) and not math.isfinite(value)


def describe(value) -> str:
    if isinstance(value, float) and math.isnan(value):
        return "nan"
    return repr(value)


# ---------------------------------------------------------------------------
# Half (a) step 1: the real subway coordinate parsers.
# ---------------------------------------------------------------------------
rule("F09 (a1)  backend/static_data.py: what the subway coordinate parsers accept")

# A real coordinate, lifted from the committed capture's stop table rather than
# invented, so the control row is fixture data.
_committed_stops = json.loads((FIXTURES / "subway_1_7_s_stops.json").read_text())
_control_id = sorted(_committed_stops)[0]
GOOD_LAT = _committed_stops[_control_id]["lat"]
GOOD_LON = _committed_stops[_control_id]["lon"]
print(f"control coordinate from subway_1_7_s_stops.json[{_control_id}]: {GOOD_LAT}, {GOOD_LON}")

# THE INJECTION. Every row below is the committed control coordinate with one
# column overwritten by the token named in stop_name. location_type=1 makes them
# parent stations, which is what /api/subway-stops serves.
ROWS = [
    ("101", "control row untouched", str(GOOD_LAT), str(GOOD_LON)),
    ("102", "injected nan latitude", "nan", str(GOOD_LON)),
    ("103", "injected nan longitude", str(GOOD_LAT), "nan"),
    ("104", "injected nan in both columns", "nan", "nan"),
    ("105", "injected inf latitude", "inf", str(GOOD_LON)),
    ("106", "injected -inf latitude", "-inf", str(GOOD_LON)),
    ("107", "injected out-of-range latitude", "9999.5", str(GOOD_LON)),
    ("108", "injected non-numeric latitude", "not-a-number", str(GOOD_LON)),
    ("109", "injected empty latitude", "", str(GOOD_LON)),
]
STOPS_TXT = "stop_id,stop_name,stop_lat,stop_lon,location_type\n" + "".join(
    f"{sid},{name},{lat},{lon},1\n" for sid, name, lat, lon in ROWS
)

float_lines = [
    n
    for n, line in enumerate(( BACKEND / "static_data.py").read_text().splitlines(), 1)
    if 'float(row.get("stop_lat")' in line
]
print(f"float() coordinate conversions in static_data.py at lines: {float_lines}")

stations = static_data._parse_stations_rows(io.BytesIO(STOPS_TXT.encode()))
platforms = static_data._parse_stops_rows(io.BytesIO(STOPS_TXT.encode()))
print()
print(f"{'row':<5}{'injected token':<32}{'_parse_stations_rows lat':<28}kept?")
for sid, name, lat, lon in ROWS:
    kept = sid in stations
    got = describe(stations[sid]["lat"]) if kept else "(row dropped)"
    print(f"{sid:<5}{name:<32}{got:<28}{'yes' if kept else 'no'}")
print()
print(f"_parse_stations_rows kept {len(stations)}/{len(ROWS)} rows: {sorted(stations)}")
print(f"_parse_stops_rows     kept {len(platforms)}/{len(ROWS)} rows: {sorted(platforms)}")

accepted_nonfinite = sorted(
    sid for sid, s in stations.items() if nonfinite(s["lat"]) or nonfinite(s["lon"])
)
print(f"rows accepted carrying a NONFINITE coordinate: {accepted_nonfinite}")
print(f"row 107 (latitude 9999.5, far outside any geographic range) kept: {'107' in stations}")

check(
    accepted_nonfinite == ["102", "103", "104", "105", "106"],
    "static_data parsers accept nan, inf and -inf coordinates",
    f"nonfinite rows kept = {accepted_nonfinite}",
)
check(
    "107" in stations and "108" not in stations and "109" not in stations,
    "the same parsers keep an out-of-range 9999.5 and reject only unparseable text",
    f"107 kept={'107' in stations}, 108 kept={'108' in stations}, 109 kept={'109' in stations}",
)


# ---------------------------------------------------------------------------
# Half (a) step 2: the real ASGI app.
# ---------------------------------------------------------------------------
rule("F09 (a2)  the real ASGI app: GET /api/subway-stops with a parsed NaN in state")

app = main.app
# The fields backend/main.py's lifespan sets for the subway group, assigned here
# because the lifespan itself would start pollers and downloads.
held_generations.hold(
    app.state,
    subway_stations=stations,
    subway_station_routes={},
    subway_static_status="ready",
)


async def _get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://reproduction") as client:
        return await client.get(path)


response = asyncio.run(_get("/api/subway-stops"))
body = response.text
print(f"HTTP status code : {response.status_code}")
print(f"content-type     : {response.headers.get('content-type')}")
print(f"cache-control    : {response.headers.get('cache-control')}")
print("response body (verbatim):")
for row in json.loads(body):
    print("   " + json.dumps(row))
print()
served = {row["id"]: row for row in json.loads(body)}
null_lat = sorted(sid for sid, row in served.items() if row["lat"] is None)
null_lon = sorted(sid for sid, row in served.items() if row["lon"] is None)
print(f"rows served with lat null: {null_lat}")
print(f"rows served with lon null: {null_lon}")
_literal = '"lat":null'
print(f"raw response bytes contain the literal {_literal} : {_literal in body}")
print(f"row 107 served its out-of-range latitude verbatim: {served['107']['lat']}")

check(
    response.status_code == 200,
    "the subway-stops response is HTTP 200, not a 500",
    f"status={response.status_code}",
)
check(
    '"lat":null' in body and null_lat == ["102", "104", "105", "106"],
    "nan/inf/-inf latitudes are serialized as JSON null (not a 500, not NaN)",
    f"null lat rows={null_lat}",
)
check(
    served["107"]["lat"] == 9999.5,
    "an out-of-range but finite latitude is served verbatim",
    f"107 lat={served['107']['lat']}",
)


# ---------------------------------------------------------------------------
# Half (a) step 3: the real Leaflet, on the real response bytes.
# ---------------------------------------------------------------------------
rule("F09 (a3)  the real vendored Leaflet: what it does with those null coordinates")

subway_js = (FRONTEND / "systems" / "subway.js").read_text().splitlines()
marker_line = next(
    n for n, line in enumerate(subway_js, 1) if "L.circleMarker([station.lat, station.lon]" in line
)
print("production consumer, frontend/systems/subway.js:")
print(f"   {marker_line}: {subway_js[marker_line - 1].strip()}")
print("   (station is one element of the /api/subway-stops body printed above;")
print("    stationLayer is on the map: frontend/systems/shared.js:163)")
stations_js = (FRONTEND / "stations.js").read_text().splitlines()
pan_lines = [n for n, line in enumerate(stations_js, 1) if "map.panTo([entry.lat, entry.lon])" in line]
print(f"second consumer, frontend/stations.js lines {pan_lines}: map.panTo([entry.lat, entry.lon])")

node = shutil.which("node")
if not check(
    bool(node),
    "node is available to execute the vendored Leaflet",
    "" if node else "node not found on PATH",
):
    print("cannot execute Leaflet without node; the frontend half cannot be measured")
    sys.exit(1)

LEAFLET_HARNESS = r"""
const fs = require("fs");
const vm = require("vm");
const [leafletPath, bodyPath] = process.argv.slice(2);
const src = fs.readFileSync(leafletPath, "utf8");

// Minimum browser surface Leaflet touches while loading. No DOM behaviour is
// simulated: the code under test (toLatLng, LatLng, CircleMarker, the CRS
// projection) is pure arithmetic over the coordinates handed to it.
const el = () => ({
  style: {}, children: [],
  classList: { add() {}, remove() {}, contains() { return false; } },
  appendChild() {}, removeChild() {}, setAttribute() {}, getAttribute() { return null; },
  addEventListener() {}, removeEventListener() {}, getElementsByTagName() { return []; },
});
const documentStub = {
  documentElement: el(), body: el(), head: el(),
  createElement: () => el(), createElementNS: () => el(),
  addEventListener() {}, removeEventListener() {},
};
const navigatorStub = { userAgent: "node", platform: "node", maxTouchPoints: 0 };
const windowStub = {
  devicePixelRatio: 1, document: documentStub, navigator: navigatorStub,
  screen: { width: 800, height: 600 },
  addEventListener() {}, removeEventListener() {},
};
const sandbox = {
  window: windowStub, document: documentStub, navigator: navigatorStub,
  screen: windowStub.screen, setTimeout, clearTimeout, console,
  module: { exports: {} },
};
sandbox.exports = sandbox.module.exports;
sandbox.self = sandbox;
sandbox.globalThis = sandbox;
vm.createContext(sandbox);
vm.runInContext(src, sandbox, { filename: "leaflet.js" });
const L = sandbox.module.exports;

const ZOOM = 12;
const stations = JSON.parse(fs.readFileSync(bodyPath, "utf8"));
const out = { version: L.version, zoom: ZOOM, rows: [] };
for (const station of stations) {
  const row = { id: station.id, lat: station.lat, lon: station.lon };
  // EXACTLY the production call in frontend/systems/subway.js.
  let marker = null;
  try {
    marker = L.circleMarker([station.lat, station.lon], { radius: 4 });
    row.constructed = true;
    row.latlng = marker._latlng === null
      ? null
      : { lat: marker._latlng.lat, lng: marker._latlng.lng };
  } catch (e) {
    row.constructed = false;
    row.constructError = e.constructor.name + ": " + e.message;
  }
  if (marker) {
    try {
      // What Leaflet does to place the marker on the map.
      const point = L.CRS.EPSG3857.latLngToPoint(marker._latlng, ZOOM);
      row.point = { x: point.x, y: point.y };
    } catch (e) {
      row.projectError = e.constructor.name + ": " + e.message;
    }
  }
  out.rows.push(row);
}

// retryUntil is production code (frontend/helpers.js) and is what map.js wraps
// loadStations in; this shows what it does with a throw from that loop.
const helpers = require(process.argv[4]);
let calls = 0;
const slept = [];
const thrower = async () => {
  calls += 1;
  // The throw a null-latitude marker produces when Leaflet projects it.
  L.CRS.EPSG3857.latLngToPoint(L.latLng([null, -73.9]), ZOOM);
  return true;
};
const run = helpers.retryUntil(thrower, {
  baseMs: 500, capMs: 8000,
  sleep: async (ms) => { slept.push(ms); if (slept.length >= 4) throw new Error("STOP"); },
});
run.catch(() => {}).then(() => {
  out.retry = { calls, slept };
  console.log("RESULT " + JSON.stringify(out));
});
"""

with tempfile.TemporaryDirectory() as tmp:
    harness = Path(tmp) / "leaflet_harness.js"
    body_path = Path(tmp) / "subway_stops_body.json"
    harness.write_text(LEAFLET_HARNESS)
    body_path.write_text(body)
    proc = subprocess.run(
        [
            node,
            str(harness),
            str(FRONTEND / "vendor" / "leaflet" / "leaflet.js"),
            str(body_path),
            str(FRONTEND / "helpers.js"),
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
if proc.returncode != 0:
    print(proc.stdout)
    print(proc.stderr, file=sys.stderr)
    check(False, "the Leaflet harness ran", f"node exited {proc.returncode}")
    leaflet = {"rows": [], "version": "?", "zoom": 12, "retry": {"calls": 0, "slept": []}}
else:
    leaflet = json.loads(next(l for l in proc.stdout.splitlines() if l.startswith("RESULT "))[7:])

print()
print(f"vendored Leaflet version: {leaflet['version']} (self-hosted, frontend/vendor/leaflet)")
print(f"{'row':<5}{'lat, lon served':<26}{'L.circleMarker _latlng':<30}projected pixel (zoom 12)")
by_id = {}
for row in leaflet["rows"]:
    served_pair = f"{row['lat']}, {row['lon']}"
    latlng = "null (no LatLng built)" if row.get("latlng") is None else (
        f"LatLng({row['latlng']['lat']}, {row['latlng']['lng']})"
    )
    if "point" in row:
        placed = f"x={row['point']['x']:.1f} y={row['point']['y']:.1f}"
    else:
        placed = row.get("projectError", "?")
    print(f"{row['id']:<5}{served_pair:<26}{latlng:<30}{placed}")
    by_id[row["id"]] = row

control = by_id["101"]
nan_lat_row = by_id["102"]
nan_lon_row = by_id["103"]
both_row = by_id["104"]
print()
if "point" in control and "point" in nan_lon_row:
    drift = abs(nan_lon_row["point"]["x"] - control["point"]["x"])
    print(
        "row 103 (null LONGITUDE) is the audit's coercion: Leaflet builds "
        f"LatLng({nan_lon_row['latlng']['lat']}, {nan_lon_row['latlng']['lng']}), which projects "
        f"{drift:.1f} pixels east of the control at zoom {leaflet['zoom']} "
        "(longitude 0, the Prime Meridian, with the latitude untouched)."
    )
print(
    "rows 102 and 104 (null LATITUDE) do NOT coerce: Leaflet's toLatLng returns null for an "
    "array whose first element is null (typeof null === 'object' fails its array test), the "
    "marker is constructed with _latlng === null, and the projection that places it raises "
    f"{nan_lat_row.get('projectError')!r}."
)
print(
    f"frontend/helpers.js::retryUntil swallows that throw: {leaflet['retry']['calls']} calls, "
    f"backing off {leaflet['retry']['slept']} ms, so loadStations restarts forever and every "
    "station after the bad row stays off the map."
)
out_of_range = by_id["107"]
print(
    "row 107 (finite but out of range, latitude 9999.5) throws nothing at all: Leaflet builds "
    f"LatLng({out_of_range['latlng']['lat']}, {out_of_range['latlng']['lng']}) and Mercator pins "
    f"it at y={out_of_range['point']['y']:.1f}, the top edge of the world, silently."
)

check(
    nan_lon_row.get("latlng") is not None and nan_lon_row["latlng"]["lng"] == 0,
    "a null LONGITUDE is numerically coerced to zero, as the audit describes",
    f"row 103 latlng={nan_lon_row.get('latlng')}",
)
check(
    nan_lat_row.get("latlng") is None
    and both_row.get("latlng") is None
    and "Cannot read properties of null" in (nan_lat_row.get("projectError") or ""),
    "a null LATITUDE is NOT coerced to zero: Leaflet yields a null LatLng that cannot project",
    f"row 102 latlng={nan_lat_row.get('latlng')} projectError={nan_lat_row.get('projectError')}",
)
check(
    leaflet["retry"]["calls"] >= 2,
    "helpers.retryUntil treats that throw as 'not yet' and retries the whole loader",
    f"calls={leaflet['retry']['calls']}",
)


# ---------------------------------------------------------------------------
# Half (a) step 4: the same NaN reaches train placements, not only markers.
# ---------------------------------------------------------------------------
rule("F09 (a4)  blast radius: the real subway decoder over the committed capture")

capture = (FIXTURES / "subway_1_7_s.pb").read_bytes()
expected = json.loads((FIXTURES / "subway_1_7_s_expected.json").read_text())
capture_now = expected["now"]  # the fixture's own recorded instant, never today's clock
clean_stops = json.loads((FIXTURES / "subway_1_7_s_stops.json").read_text())
clean_trains = feeds._decode_trains(capture, clean_stops, expected["feed_key"], capture_now)

victim = "106N"
poisoned_stops = {sid: dict(stop) for sid, stop in clean_stops.items()}
poisoned_stops[victim]["lat"] = float("nan")  # THE INJECTION: one stops.txt row
poisoned_trains = feeds._decode_trains(capture, poisoned_stops, expected["feed_key"], capture_now)
nan_placed = [t for t in poisoned_trains if nonfinite(t["latitude"]) or nonfinite(t["longitude"])]

print(f"capture              : backend/tests/fixtures/subway_1_7_s.pb, feed {expected['feed_key']}")
print(f"decoded at           : now={capture_now} (from subway_1_7_s_expected.json, not today)")
print(f"stops table          : {len(clean_stops)} committed stops, 1 latitude replaced by NaN ({victim})")
print(f"trains decoded clean : {len(clean_trains)}")
print(f"trains decoded after : {len(poisoned_trains)}, of which {len(nan_placed)} carry a NaN position")
if nan_placed:
    t = nan_placed[0]
    print(
        f"example              : trip {t['trip_id']} route {t['route_id']} at "
        f"({describe(t['latitude'])}, {t['longitude']}) next stop {t['stop_id']}"
    )
check(
    len(poisoned_trains) == len(clean_trains) and len(nan_placed) == 1,
    "one NaN stops.txt row also poisons live train placement (no bounds check there either)",
    f"{len(nan_placed)} of {len(poisoned_trains)} trains placed at NaN",
)


# ---------------------------------------------------------------------------
# Half (b) step 5 and 6: the NJT shape parser and the real geometry builder.
# ---------------------------------------------------------------------------
rule("F09 (b1)  backend/njt_static.py + route_geometry.py over the committed NJT fixture")

FIXTURE_GTFS = FIXTURES / "njt_gtfs"
members = {p.name: p.read_text() for p in sorted(FIXTURE_GTFS.iterdir())}
print(f"committed publication: backend/tests/fixtures/njt_gtfs/ ({', '.join(sorted(members))})")

njt_float_lines = [
    n
    for n, line in enumerate((BACKEND / "njt_static.py").read_text().splitlines(), 1)
    if 'float(row["shape_pt_lat"])' in line
]
print(f"shape coordinate conversion in njt_static.py at line(s): {njt_float_lines}")


def zip_of(members_map: dict[str, str]) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in members_map.items():
            zf.writestr(name, text)
    buf.seek(0)
    return zipfile.ZipFile(buf)


def inject_shape_lat(token: str) -> dict[str, str]:
    """Overwrite the FIRST shapes.txt data row's shape_pt_lat with `token`."""
    lines = members["shapes.txt"].split("\n")
    header = lines[0].split(",")
    lat_col = header.index("shape_pt_lat")
    parts = lines[1].split(",")
    original = parts[lat_col]
    parts[lat_col] = token
    lines[1] = ",".join(parts)
    poisoned = dict(members)
    poisoned["shapes.txt"] = "\n".join(lines)
    poisoned["_injection"] = f"row 1 shape_pt_lat {original} -> {token}"
    return poisoned


clean_publication = njt_static._parse_open(zip_of(members))
clean_lines = njt_static.build_njt_route_shapes(
    clean_publication["trips"], clean_publication["shapes"], clean_publication["routes"]
)
print(
    f"clean parse: {len(clean_publication['stops'])} stops, {len(clean_publication['trips'])} trips, "
    f"{len(clean_publication['shapes'])} shapes, {len(clean_publication['routes'])} routes"
)
print(
    f"clean build: {len(clean_lines)} route entries, "
    f"{sum(len(entry['polylines']) for entry in clean_lines)} polylines, no exception"
)
print()

geometry_failures: dict[str, tuple[str, str, str, int]] = {}
for token in ("nan", "inf", "-inf"):
    poisoned = inject_shape_lat(token)
    note = poisoned.pop("_injection")
    parsed = njt_static._parse_open(zip_of(poisoned))
    bad_points = [
        (shape_id, point)
        for shape_id, points in parsed["shapes"].items()
        for point in points
        if nonfinite(point[0]) or nonfinite(point[1])
    ]
    print(f"injected {token!r} ({note})")
    print(
        f"   _parse_shapes accepted it: {len(bad_points)} nonfinite point(s), "
        f"e.g. shape {bad_points[0][0]} -> [{describe(bad_points[0][1][0])}, {bad_points[0][1][1]}]"
        if bad_points
        else "   _parse_shapes rejected it"
    )
    try:
        njt_static.build_njt_route_shapes(parsed["trips"], parsed["shapes"], parsed["routes"])
        print("   build_njt_route_shapes returned normally (NO exception)")
    except Exception as exc:  # noqa: BLE001 - the exception is the measurement
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        where = f"{Path(frame.filename).name}:{frame.lineno}"
        print(f"   build_njt_route_shapes raised {type(exc).__name__}: {exc}")
        print(f"      at {where}  {frame.line}")
        geometry_failures[token] = (type(exc).__name__, str(exc), where, frame.lineno)
        check(
            bool(bad_points),
            f"njt_static._parse_shapes accepts a {token!r} coordinate",
            f"nonfinite points={len(bad_points)}",
        )

check(
    geometry_failures.get("nan", ("", "", "", 0))[:2]
    == ("ValueError", "cannot convert float NaN to integer"),
    "build_njt_route_shapes raises ValueError: cannot convert float NaN to integer",
    f"nan -> {geometry_failures.get('nan')}",
)
check(
    geometry_failures.get("nan", ("", "", "", 0))[2].startswith("route_geometry.py"),
    "the raise comes from backend/route_geometry.py (the audit's L343 block)",
    f"raised at {geometry_failures.get('nan', ('', '', '?', 0))[2]}",
)
check(
    {t: v[0] for t, v in geometry_failures.items() if t in ("inf", "-inf")}
    == {"inf": "OverflowError", "-inf": "OverflowError"},
    "inf and -inf raise OverflowError there, not ValueError",
    f"inf -> {geometry_failures.get('inf')}, -inf -> {geometry_failures.get('-inf')}",
)


# ---------------------------------------------------------------------------
# Half (b) step 7: the real warmup. FIXED on claude/release2-step1-njt-refresh.
# ---------------------------------------------------------------------------
rule("F09 (b2)  the real warmup backend/warmups.py::_warm_njt_static with that publication")

BRANCH = "claude/release2-step1-njt-refresh"
# THIS ARM'S RECORD AT e96e4cc, measured by this section as it stood there, on the tree at
# that commit (the script itself is unchanged since). Literals, because the code they
# describe is gone: each is what a regression would bring back, printed beside the
# measurement that replaced it.
BEFORE_BUILD_CALL = (
    "build_njt_route_shapes called at warmups.py:463, after the try at 415 and its "
    "'except Exception' at 431"
)
BEFORE_TASK = (
    "done: ValueError: cannot convert float NaN to integer escaped at warmups.py:463 "
    "(raised at route_geometry.py:345); no retry was scheduled"
)
BEFORE_STATUS = "'loading', forever: nothing calls a finished task again"
BEFORE_ENDPOINTS = "/api/njt-stops 503, /api/njt-routes 503, /api/status njt_static 'loading'"
BEFORE_PARTIAL = (
    "njt_stops (164) and njt_station_routes (164) published before the raise; njt_routes, "
    "njt_trips and njt_stop_schedule never assigned"
)
print("BEFORE (this arm's record at e96e4cc):")
print(f"   the builder call   : {BEFORE_BUILD_CALL}")
print(f"   the warmup task    : {BEFORE_TASK}")
print(f"   njt_static_status  : {BEFORE_STATUS}")
print(f"   the endpoints      : {BEFORE_ENDPOINTS}")
print(f"   app.state          : {BEFORE_PARTIAL}")
print()


def top_level_span(lines: list[str], header: str) -> tuple[int, int]:
    """(first, last) 1-based lines of the top-level def that starts with `header`: up to
    the next line at column 0 that does not close the def's own signature."""
    first = next(n for n, line in enumerate(lines, 1) if line.startswith(header))
    last = next(
        (
            n - 1
            for n, line in enumerate(lines, 1)
            if n > first and line and not line[0].isspace() and not line.startswith(")")
        ),
        len(lines),
    )
    return first, last


def lines_with(lines: list[str], span: tuple[int, int], needle: str) -> list[int]:
    return [n for n in range(span[0], span[1] + 1) if needle in lines[n - 1]]


# WHERE THE BUILDER RUNS NOW. The BEFORE located build_njt_route_shapes in warmups.py after
# the warmup's except; Step 1 moved every builder into the generation, so the source fact
# that is true now is the call chain from the warmup's try down to the builder.
warm_lines = (BACKEND / "warmups.py").read_text().splitlines()
warm_span = top_level_span(warm_lines, "async def _warm_njt_static(")
try_line = next(
    n for n in range(warm_span[0], warm_span[1] + 1) if warm_lines[n - 1].strip() == "try:"
)
load_line = next(
    n
    for n in range(try_line, warm_span[1] + 1)
    if "await njt_static.load_njt_static(" in warm_lines[n - 1]
)
except_line = next(
    n
    for n in range(try_line, warm_span[1] + 1)
    if "except Exception as exc:" in warm_lines[n - 1]
)
fail_line = next(
    n
    for n in range(except_line, warm_span[1] + 1)
    if "await _fail_and_wait(app, \"njt_static_status\", exc, attempt)" in warm_lines[n - 1]
)
handlers_between = [
    n for n in range(except_line + 1, fail_line) if warm_lines[n - 1].lstrip().startswith("except ")
]
builder_in_warmup = lines_with(warm_lines, warm_span, "build_njt_route_shapes(")

njt_lines = (BACKEND / "njt_static.py").read_text().splitlines()
gfp_span = top_level_span(njt_lines, "def generation_from_parse(")
bng_span = top_level_span(njt_lines, "def build_njt_generation(")
load_span = top_level_span(njt_lines, "async def load_njt_static(")
builder_in_gfp = lines_with(njt_lines, gfp_span, "build_njt_route_shapes(")
gfp_in_bng = [
    n for n in lines_with(njt_lines, bng_span, "generation_from_parse(") if n != bng_span[0]
]
to_thread_in_load = [
    n
    for n in lines_with(njt_lines, load_span, "await asyncio.to_thread(")
    if "build_njt_generation," in njt_lines[n] or "build_njt_generation," in njt_lines[n - 1]
]
print("AFTER (measured now):")
print(
    f"   warmups.py          : try at line {try_line}, load_njt_static awaited at line "
    f"{load_line}, its 'except Exception' at line {except_line}, _fail_and_wait at line "
    f"{fail_line}; build_njt_route_shapes( appears in _warm_njt_static at lines "
    f"{builder_in_warmup}"
)
print(
    f"   njt_static.py       : load_njt_static runs asyncio.to_thread(build_njt_generation) "
    f"at line(s) {to_thread_in_load}; build_njt_generation calls generation_from_parse at "
    f"{gfp_in_bng}; generation_from_parse calls build_njt_route_shapes at {builder_in_gfp}"
)

check(
    try_line < load_line < except_line < fail_line
    and not handlers_between
    and builder_in_warmup == []
    and len(to_thread_in_load) == 1
    and len(gfp_in_bng) == 1
    and len(builder_in_gfp) == 1,
    "AFTER: the builder runs inside the warmup's try: build_njt_route_shapes is called from "
    "njt_static.generation_from_parse, which build_njt_generation calls, which "
    "load_njt_static runs in asyncio.to_thread at the warmup's own awaited call",
    f"BEFORE: {BEFORE_BUILD_CALL}. AFTER: load_njt_static awaited at warmups.py:{load_line} "
    f"between try {try_line} and except {except_line} (then _fail_and_wait at {fail_line}); "
    f"builder calls left in the warmup {builder_in_warmup}",
)


def archive_bytes(members_map: dict[str, str]) -> bytes:
    """The same deflated zip zip_of opens, as the bytes a file on disk carries."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in members_map.items():
            zf.writestr(name, text)
    return buf.getvalue()


poisoned = inject_shape_lat("nan")
poisoned.pop("_injection")
# Under TMPDIR, which the run sets to a fresh directory: nothing is written in the checkout
# or in the backend's data directory.
SCRATCH = Path(tempfile.mkdtemp(prefix="f09_njt_"))
POISONED_RAW = archive_bytes(poisoned)
POISONED_ZIP = SCRATCH / "poisoned_gtfs_njt.zip"
POISONED_ZIP.write_bytes(POISONED_RAW)
load_calls: list[dict] = []


async def _injected_load(*args, **kwargs):
    """Stands in for njt_static.load_njt_static. THIS IS THE HERMETIC SEAM, and it runs
    the REAL build: what load_njt_static does once its archive is on disk,
    asyncio.to_thread(build_njt_generation, path, degraded_members=...), over the
    poisoned publication written to a temp file. No download, no NJT host, NO MINT.
    Whatever the builder raises leaves this coroutine as it leaves load_njt_static; it
    is recorded on the way out, never swallowed."""
    call: dict = {"exception": None}
    load_calls.append(call)
    try:
        return await asyncio.to_thread(
            njt_static.build_njt_generation, POISONED_ZIP, degraded_members={}
        )
    except Exception as exc:
        call["exception"] = exc
        raise


njt_static.load_njt_static = _injected_load
njt_auth.is_configured = lambda env=None: True  # no credential is set or read
# THE RETRY CLOCK, SHRUNK. main.STATIC_RETRY_S is the documented ceiling every rung of
# STATIC_RETRY_SCHEDULE_S is capped at (warmups._rung), so 0.05 s makes the whole
# 15/30/60/300 s schedule 0.05 s, and "it retries" is measured in a fraction of a second
# rather than read off the source. The schedule's shape is not what this arm measures.
main.STATIC_RETRY_S = 0.05


class _LogCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.levelname} {record.getMessage()}")


# The warmup logs through the "main" logger (warmups.logger): its failure line is the
# warmup's own word that the exception reached its catch.
warm_log = _LogCapture()
logging.getLogger("main").addHandler(warm_log)

# The njt fields backend/main.py's lifespan sets before the warmup runs, since Step 1: the
# generations map (empty until the first assignment) and the stored status string.
app.state.static = {}
app.state.njt_static_status = "loading"
state_before_warmup = dict(app.state._state)
static_before_warmup = dict(app.state.static)
ATTEMPTS = 3
_MISSING = object()


async def _drive_warmup() -> dict:
    task = asyncio.create_task(warmups._warm_njt_static(app))
    loop = asyncio.get_running_loop()
    give_up = loop.time() + 30

    def failed_attempts() -> int:
        return sum(call["exception"] is not None for call in load_calls)

    while failed_attempts() < ATTEMPTS and not task.done() and loop.time() < give_up:
        await asyncio.sleep(0.01)
    result: dict = {
        "failed_attempts": failed_attempts(),
        "done": task.done(),
        "exception": task.exception() if task.done() and not task.cancelled() else None,
        "stored_status": getattr(app.state, "njt_static_status", None),
        "derived_status": static_refresh.njt_static_status(app.state),
        "held": static_refresh.njt_generation(app.state),
        "state_after": dict(app.state._state),
        "static_after": dict(getattr(app.state, "static", None) or {}),
    }
    result["stops_response"] = await _get("/api/njt-stops")
    result["routes_response"] = await _get("/api/njt-routes")
    result["status_response"] = await _get("/api/status")
    result["done_after_requests"] = task.done()
    # This script ends the retry loop; nothing in the warmup would.
    task.cancel()
    with contextlib.suppress(BaseException):
        await task
    result["cancelled_by_this_script"] = task.cancelled()
    return result


# The warmup's failure line also reaches stderr through the app's own log handler; flushing
# first keeps it after the lines above when both streams go to one file.
sys.stdout.flush()
warm = asyncio.run(_drive_warmup())
attempt_errors = [call["exception"] for call in load_calls if call["exception"] is not None]
first_error = attempt_errors[0] if attempt_errors else None
first_frames = traceback.extract_tb(first_error.__traceback__) if first_error is not None else []
build_path = [
    f"{Path(f.filename).name}:{f.lineno} {f.name}"
    for f in first_frames
    if Path(f.filename).name in ("njt_static.py", "route_geometry.py")
]
path_names = [entry.split(" ")[-1] for entry in build_path]
assigned_by_warmup = sorted(
    key
    for key in set(state_before_warmup) | set(warm["state_after"])
    if state_before_warmup.get(key, _MISSING) is not warm["state_after"].get(key, _MISSING)
)
old_fields_present = sorted(
    key
    for key in warm["state_after"]
    if key
    in (
        "njt_static",
        "njt_stops",
        "njt_routes",
        "njt_station_routes",
        "njt_trips",
        "njt_lines",
        "njt_stop_schedule",
    )
)
WARM_FAILURE_PREFIX = (
    "WARNING njt_static_status failed to load (cannot convert float NaN to integer); retrying in"
)
warm_failure_lines = [line for line in warm_log.lines if line.startswith(WARM_FAILURE_PREFIX)]
status_body = json.loads(warm["status_response"].text)
stops_r, routes_r = warm["stops_response"], warm["routes_response"]

print()
print(f"stand-in load_njt_static calls : {len(load_calls)}, each the real build_njt_generation "
      "in asyncio.to_thread over the poisoned archive")
print(f"attempts that raised           : {len(attempt_errors)}, every one "
      f"{sorted({f'{type(e).__name__}: {e}' for e in attempt_errors})}")
print("   attempt 1's raise, through  : " + " -> ".join(build_path))
print("the warmup's own log (logger 'main'):")
for line in warm_log.lines:
    print(f"   {line}")
print(f"warmup task done after {warm['failed_attempts']} failed attempts: {warm['done']}"
      f"   (BEFORE: {BEFORE_TASK})")
print(f"   still running after the requests below: {not warm['done_after_requests']}; "
      f"cancelled by this script: {warm['cancelled_by_this_script']}")
print(f"app.state.njt_static_status (stored)  : {warm['stored_status']!r}")
print(f"static_refresh.njt_static_status      : {warm['derived_status']!r}   "
      f"(BEFORE: {BEFORE_STATUS})")
print(f"generation held, app.state.static     : {warm['held']!r}, {warm['static_after']!r}")
print(f"app.state fields the warmup assigned  : {assigned_by_warmup}")
print(f"pre-Step-1 table fields on app.state  : {old_fields_present}   (BEFORE: {BEFORE_PARTIAL})")
print(f"GET /api/njt-stops   : {stops_r.status_code} cache-control="
      f"{stops_r.headers.get('cache-control')!r} {stops_r.text}")
print(f"GET /api/njt-routes  : {routes_r.status_code} cache-control="
      f"{routes_r.headers.get('cache-control')!r} {routes_r.text}")
print(f"GET /api/status      : njt_static {status_body.get('njt_static')!r}, "
      f"static_archives.njt {(status_body.get('static_archives') or {}).get('njt')!r}")
print(f"   (BEFORE: {BEFORE_ENDPOINTS})")

check(
    len(attempt_errors) >= ATTEMPTS
    and all(
        isinstance(e, ValueError) and str(e) == "cannot convert float NaN to integer"
        for e in attempt_errors
    )
    and path_names[:3]
    == ["build_njt_generation", "generation_from_parse", "build_njt_route_shapes"]
    and bool(build_path)
    and build_path[-1].startswith("route_geometry.py:"),
    "AFTER: every attempt's real build raises the geometry ValueError, out of "
    "build_njt_generation via generation_from_parse and build_njt_route_shapes",
    f"BEFORE: the same ValueError, raised inside the warmup itself. AFTER: "
    f"{len(attempt_errors)} attempts raised it, through {' -> '.join(build_path)}",
)
check(
    len(warm_failure_lines) >= 1,
    "AFTER: the ValueError lands in the warmup's catch: the warmup logs the failed load "
    "with the builder's message and a scheduled retry",
    f"BEFORE: it escaped the warmup, outside the catch/retry block. AFTER: {warm_failure_lines}",
)
check(
    warm["failed_attempts"] >= ATTEMPTS
    and not warm["done"]
    and not warm["done_after_requests"]
    and warm["exception"] is None
    and warm["cancelled_by_this_script"],
    f"AFTER: the warmup task is NOT done after {ATTEMPTS} failed attempts: it retries "
    "(_fail_and_wait) until this script cancels it",
    f"BEFORE: {BEFORE_TASK}. AFTER: done={warm['done']} after "
    f"{warm['failed_attempts']} failed attempts, cancelled by this script="
    f"{warm['cancelled_by_this_script']}",
)
check(
    warm["derived_status"] == "failed" and warm["stored_status"] == "failed",
    'AFTER: the derived status reads "failed", not "loading"',
    f"BEFORE: {BEFORE_STATUS}. AFTER: static_refresh.njt_static_status="
    f"{warm['derived_status']!r} (stored {warm['stored_status']!r})",
)
check(
    stops_r.status_code == 200
    and stops_r.json() == []
    and stops_r.headers.get("cache-control") == "no-cache"
    and routes_r.status_code == 200
    and routes_r.json() == []
    and routes_r.headers.get("cache-control") == "no-cache"
    and status_body.get("njt_static") == "failed",
    "AFTER: /api/njt-stops and /api/njt-routes answer [] under no-cache, and /api/status "
    "njt_static agrees: failed",
    f"BEFORE: {BEFORE_ENDPOINTS}. AFTER: njt-stops {stops_r.status_code} {stops_r.text} "
    f"({stops_r.headers.get('cache-control')}), njt-routes {routes_r.status_code} "
    f"{routes_r.text} ({routes_r.headers.get('cache-control')}), status.njt_static="
    f"{status_body.get('njt_static')!r}",
)
check(
    warm["held"] is None
    and "njt" not in warm["static_after"]
    and warm["state_after"].get("static") is state_before_warmup["static"]
    and static_before_warmup == warm["static_after"] == {}
    and assigned_by_warmup == ["njt_static_status"]
    and old_fields_present == [],
    "AFTER: no generation is held and nothing else on app.state was assigned, so no partial "
    "table is published",
    f"BEFORE: {BEFORE_PARTIAL}. AFTER: app.state.static={warm['static_after']!r}, fields "
    f"assigned={assigned_by_warmup}, pre-Step-1 table fields present={old_fields_present}",
)


# ---------------------------------------------------------------------------
# Half (b) step 8: the same publication offered to a running process's refresh.
# ---------------------------------------------------------------------------
rule("F09 (b3)  since Step 1: the same publication as a refresh candidate (check_njt)")

BEFORE_REFRESH = "no refresh existed: NJ Transit's static loaded once per process (F07)"
# The fixture's own recorded instant (the capture the golden decode is taken at), inside
# the fixture's service span, so the calendar gate judges the same day on every run.
REFRESH_NOW = json.loads((FIXTURES / "njt_tu_expected.json").read_text())["now"]
# A refresh writes its stage beside the cache file and renames it over the cache only on a
# promotion, so the cache path is pointed into the scratch directory.
njt_static.NJT_STATIC_ZIP = SCRATCH / "cache" / "gtfs_njt.zip"
CLEAN_ZIP = SCRATCH / "clean_gtfs_njt.zip"
CLEAN_ZIP.write_bytes(archive_bytes(members))
held_live = static_refresh.assign_njt(
    app, njt_static.build_njt_generation(CLEAN_ZIP, clock=lambda: REFRESH_NOW), now=REFRESH_NOW
)
# (a2)'s subway went with the map (b1) emptied, and since Release 2, Step 4a a group's status
# is derived from what is held, which the check's settle (Q25) reads: held again.
held_generations.hold(app.state, subway_static_status="ready")

# THE GATES ALONE, on a stage of their own: they pass the candidate, so a refusal below is
# the builder's raise (5.1 item 40) and not a gate's.
gate_stage = SCRATCH / "gate_stage.zip"
gate_stage.write_bytes(POISONED_RAW)
try:
    njt_static.refresh_gates(gate_stage, POISONED_RAW, held_live, now=REFRESH_NOW)
    gate_verdict = "passed"
except static_shared.StaticValidationError as exc:
    gate_verdict = f"refused: {exc}"

fetches: list = []


async def _fetch_poisoned(borrowed):
    """getGTFS's stand-in: the poisoned bytes, no socket."""
    fetches.append(borrowed)
    return POISONED_RAW


async def _no_sleep(_seconds: float) -> None:
    await asyncio.sleep(0)


refresh_io = static_refresh.RefreshIO(
    clock=lambda: REFRESH_NOW,
    # A placeholder the injected fetch ignores: it is no NJ Transit token and it never
    # leaves this process. check_njt defers without something to borrow.
    borrow=lambda: njt_auth.BorrowedToken("placeholder-not-a-token", 0),
    fetch=_fetch_poisoned,
    memory=lambda: {"vm_rss_kb": None, "vm_hwm_kb": None},
    rand=lambda: 0.5,
    sleep=_no_sleep,
)
refresh_record = static_refresh.ArchiveRefresh()
state_before_check = dict(app.state._state)
static_before_check = dict(app.state.static)
outcome = asyncio.run(
    static_refresh.check_njt(app, refresh_record, static_refresh.TIMER, refresh_io)
)
state_after_check = dict(app.state._state)
assigned_by_check = sorted(
    key
    for key in set(state_before_check) | set(state_after_check)
    if state_before_check.get(key, _MISSING) is not state_after_check.get(key, _MISSING)
)
cache_dir = njt_static.NJT_STATIC_ZIP.parent
cache_left = sorted(p.name for p in cache_dir.iterdir()) if cache_dir.exists() else []
served_stops = asyncio.run(_get("/api/njt-stops"))
served_routes = asyncio.run(_get("/api/njt-routes"))

print(f"live generation        : built from the clean fixture, {len(held_live.stops)} stops, "
      f"{len(held_live.routes)} routes, content {held_live.identity.content[:12]}")
print(f"candidate              : the poisoned publication of (b2), content "
      f"{(static_shared.archive_content_digest(POISONED_RAW) or '')[:12]}")
print(f"njt_static.refresh_gates on the candidate alone: {gate_verdict}")
print(f"check_njt outcome      : {outcome!r}   (BEFORE: {BEFORE_REFRESH})")
print(f"   last_refresh_error  : {refresh_record.last_refresh_error!r}, consecutive_failures "
      f"{refresh_record.consecutive_failures}, getGTFS stand-in calls {len(fetches)}")
print(f"generation held after  : the same object as before: "
      f"{app.state.static.get('njt') is held_live}")
print(f"app.state fields the check assigned: {assigned_by_check}")
print(f"cache directory after  : {cache_left} (the stage removed, the cache never written)")
print(f"GET /api/njt-stops     : {served_stops.status_code}, {len(served_stops.json())} stops, "
      f"cache-control={served_stops.headers.get('cache-control')!r}")
print(f"GET /api/njt-routes    : {served_routes.status_code}, {len(served_routes.json())} routes")

check(
    gate_verdict == "passed",
    "AFTER: every refresh gate passes the poisoned candidate: the parsers still accept nan, "
    "so what refuses it is the builder",
    f"BEFORE: {BEFORE_REFRESH}. AFTER: njt_static.refresh_gates {gate_verdict}",
)
check(
    outcome == "refused"
    and refresh_record.last_check == "refused"
    and refresh_record.last_refresh_error == "ValueError"
    and refresh_record.consecutive_failures == 1
    and len(fetches) == 1,
    'AFTER: a refresh offered the same publication reads "refused", the builder\'s '
    "ValueError its recorded reason (5.1 item 40)",
    f"BEFORE: {BEFORE_REFRESH}. AFTER: outcome={outcome!r}, last_refresh_error="
    f"{refresh_record.last_refresh_error!r}, consecutive_failures="
    f"{refresh_record.consecutive_failures}",
)
check(
    app.state.static.get("njt") is held_live
    and static_before_check == dict(app.state.static)
    and assigned_by_check == []
    and cache_left == [],
    "AFTER: the refusal keeps the live generation, the same object, assigns nothing else on "
    "app.state and writes no cache file",
    f"BEFORE: {BEFORE_REFRESH}. AFTER: same object={app.state.static.get('njt') is held_live}, "
    f"fields assigned={assigned_by_check}, cache directory={cache_left}",
)
check(
    served_stops.status_code == 200
    and len(served_stops.json()) == len(held_live.stops) > 0
    and served_routes.status_code == 200
    and len(served_routes.json()) == len(held_live.routes) > 0,
    "AFTER: the endpoints keep serving the live generation's stations and lines",
    f"BEFORE: {BEFORE_REFRESH}. AFTER: njt-stops {served_stops.status_code} with "
    f"{len(served_stops.json())} stops, njt-routes {served_routes.status_code} with "
    f"{len(served_routes.json())} routes",
)
shutil.rmtree(SCRATCH, ignore_errors=True)


# ---------------------------------------------------------------------------
# The consistency question: where do the geographic range checks apply?
# ---------------------------------------------------------------------------
rule("F09 (c)  are the geographic range checks applied consistently?")

PREDICATES = ("_in_nyc", "_in_railroad_box")
STATIC_MODULES = [
    "static_data.py",
    "static_shared.py",
    "njt_static.py",
    "railroad_static.py",
    "path_static.py",
    "ferry_static.py",
    "bus_static.py",
    "airtrain_static.py",
    "route_geometry.py",
]
REALTIME_MODULES = [
    "feeds/subway.py",
    "feeds/buses.py",
    "feeds/railroad.py",
    "feeds/path.py",
    "feeds/ferry.py",
    "feeds/njt.py",
]


def tracked_backend_modules() -> list[Path]:
    """Every backend .py file GIT TRACKS, outside tests. Not whatever is on disk.

    THE DIFFERENCE IS THE WHOLE MEASUREMENT. This scan asserts that the backend
    contains NO math.isfinite / isnan / isinf call at all outside one pinned
    configuration parser (see FINITE_SITES_KNOWN), which is the audit's finding.
    BACKEND.rglob("*.py") walks the directory, and a developer checkout has
    backend/.venv inside it: measured on this machine, 22 call sites, every one of
    them in a vendored package under .venv and none in this repository. So the scan
    reported the finding as refuted on any checkout with a virtualenv in the
    conventional place, which is every checkout the contract tier documents.

    Same rule and same fix as the tracked-file scans in f13, and the same one PR 99
    applied to the backend module scan ("Scan tracked backend modules, not whatever
    is on disk"). git ls-files answers with the repository's own contents, so a venv,
    a build directory, an editor backup and a stray notebook are all invisible to it.
    """
    out = subprocess.run(
        ["git", "ls-files", "--", "backend/*.py"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split("\n")
    return [
        REPO / rel
        for rel in (line.strip() for line in out)
        if rel and "/tests/" not in rel and not rel.startswith("backend/tests/")
    ]


def call_sites(relative: str) -> int:
    text = (BACKEND / relative).read_text().splitlines()
    return sum(
        1
        for line in text
        if not line.lstrip().startswith("def ")
        and any(re.search(rf"\b{name}\(", line) for name in PREDICATES)
    )


print("bounds predicates live in backend/feeds/shared.py:")
print(f"   NYC box      : lat [{feeds.NYC_LAT_MIN}, {feeds.NYC_LAT_MAX}] "
      f"lon [{feeds.NYC_LON_MIN}, {feeds.NYC_LON_MAX}]")
print(f"   railroad box : lat [{feeds.RAILROAD_LAT_MIN}, {feeds.RAILROAD_LAT_MAX}] "
      f"lon [{feeds.RAILROAD_LON_MIN}, {feeds.RAILROAD_LON_MAX}]")
print()
print("call sites of those predicates:")
static_total = 0
for relative in STATIC_MODULES:
    n = call_sites(relative)
    static_total += n
    print(f"   {'backend/' + relative:<34}{n}   (static GTFS parser / derived geometry)")
realtime_total = 0
for relative in REALTIME_MODULES:
    n = call_sites(relative)
    realtime_total += n
    print(f"   {'backend/' + relative:<34}{n}   (realtime decoder)")
print(f"   TOTAL static parsers: {static_total}     TOTAL realtime decoders: {realtime_total}")
print()
# AMENDED ON claude/a01-mint-allowance (Audit 6, A01). That branch added the backend's
# first finite check, env_seams.positive_seconds, which refuses a nonfinite override of
# an NJ Transit mint cooldown base at import. It parses one configuration value and
# never sees a coordinate, so it is pinned here BY FILE: the check below now asserts
# that it is the only call site, and a finite check anywhere else (the fix this
# finding asks for, or anything else) still turns the record red.
#
# AMENDED ON claude/monitor-upstream-quiet, the same way. The contract monitor's _finite
# (backend/scripts/contract_monitor.py) refuses a NaN or Infinity in the ages and clocks
# it reads off /api/status and /api/railroads, which Python's json accepts, so that one
# cannot pass for a fresh poll and quiet the alarm. It is a script that runs in the
# monitor's workflow, not in the app, and it reads served ages, never a coordinate, so
# it is pinned by file too: the fix this finding asks for still turns the record red.
#
# AMENDED ON claude/release2-step2-evidence-triggers, the same way (Claude's pass on PR #165,
# item 7). The stop witness's _distance_m (backend/feeds/njt.py) reads a pair of held
# stops' coordinates for one number, the speed between them, and leaves the pair unmeasured
# when that is not a finite number, so a NaN place neither thins Q8's share nor ends a stop
# run. It reads a place for the operator's witness and never one the map draws or a static
# parser keeps: the rows with a NaN or infinite coordinate are still loaded and served, which
# is this finding, so it is pinned by file too and the record stays red for the fix F09 asks.
#
# NOTED ON claude/release2-step4b-refresh, 2026-12-25 (Release 2, Step 4b; "Open at the build",
# item 75), with no number moved. backend/public_archives.py asks whether a number is finite as
# well, by comparing it with infinity, which this count of math's three does not see and is not
# meant to: a refresh refuses a publication NONE of whose coordinates is finite over a schedule
# that has some. It keeps no row out of what is served, at a start or in a refresh, so a NaN
# among good coordinates is still loaded and served, which is this finding.
FINITE_SITES_KNOWN = {
    "backend/env_seams.py": 1,
    "backend/scripts/contract_monitor.py": 1,
    "backend/feeds/njt.py": 1,
}
finite_sites = {
    str(path.relative_to(REPO)): n
    for path in tracked_backend_modules()
    if (n := len(re.findall(r"math\.(isfinite|isnan|isinf)\(", path.read_text())))
}
finite_calls = sum(finite_sites.values())
print(f"math.isfinite / isnan / isinf call sites in backend production code: {finite_calls}"
      f" {finite_sites}")
print()
print("what the predicates would have done with the injected values:")
for label, lat, lon in (
    ("nan latitude", float("nan"), GOOD_LON),
    ("inf latitude", float("inf"), GOOD_LON),
    ("-inf latitude", float("-inf"), GOOD_LON),
    ("9999.5 latitude", 9999.5, GOOD_LON),
    ("the control row", GOOD_LAT, GOOD_LON),
):
    print(
        f"   {label:<18}_in_nyc={feeds._in_nyc(lat, lon)!s:<6}"
        f"_in_railroad_box={feeds._in_railroad_box(lat, lon)}"
    )

check(
    static_total == 0 and realtime_total >= 3,
    "the range checks are applied ONLY in realtime decoders, never in a static parser",
    f"static call sites={static_total}, realtime call sites={realtime_total}",
)
check(
    finite_sites == FINITE_SITES_KNOWN,
    "no call of math's finite checks exists anywhere in the backend but the configuration parser "
    "env_seams.positive_seconds, the contract monitor's reading of served ages and the stop "
    "witness's distance, none of which keeps a coordinate out of what is served",
    f"math.isfinite/isnan/isinf call sites={finite_sites}",
)
check(
    feeds._in_nyc(float("nan"), GOOD_LON) is False and feeds._in_nyc(float("inf"), GOOD_LON) is False,
    "the existing predicates would have rejected nan and inf had a static parser called them",
    "comparison against NaN is False, so the box test rejects it",
)


# ---------------------------------------------------------------------------
# Verdict.
# ---------------------------------------------------------------------------
rule("CHECKS")
failed = [(label, detail) for ok, label, detail in CHECKS if not ok]
for ok, label, detail in CHECKS:
    print(f"   [{'PASS' if ok else 'FAIL'}] {label}")
    if detail:
        print(f"          {detail}")
print()
print(f"{len(CHECKS) - len(failed)}/{len(CHECKS)} checks hold")

print(f"outbound connection attempts during this run: {len(_dial_attempts)} (must be 0)")
if _dial_attempts:
    failed.append(("the run stayed hermetic", f"dial attempts: {_dial_attempts}"))

if failed:
    print()
    print("REALITY HAS CHANGED SINCE THE AUDIT RECORD. Failing checks:")
    for label, detail in failed:
        print(f"   - {label}: {detail}")
    print()
    print("DISPOSITION: RECORD BROKEN. The recorded F09 behavior no longer reproduces as written.")
    sys.exit(1)

print()
print(
    f"DISPOSITION: PARTLY VERIFIED, THE NJ TRANSIT WARMUP HALF FIXED ({BRANCH}). The rest still "
    "reproduces: HTTP 200 with lat:null from the real app, nan/inf/-inf accepted by the subway "
    "and NJT parsers, and ValueError: cannot convert float NaN to integer from the real NJT "
    "geometry builder (inf raises OverflowError rather than ValueError); Leaflet coerces null "
    "to zero only for a null LONGITUDE, while a null LATITUDE yields a null LatLng that throws "
    "when projected. FIXED: BEFORE (e96e4cc) that ValueError escaped the real NJT warmup at "
    "warmups.py:463, outside its catch/retry block, ending the task with 164 stops published "
    "and the status 'loading' forever. AFTER, the builder runs inside load_njt_static in the "
    "warmup's try: the raise is a failed attempt the warmup retries, the status reads "
    "'failed', no generation is held and nothing is published (/api/njt-stops and "
    "/api/njt-routes serve [] under no-cache), and a refresh offered the same publication "
    "reads 'refused' and keeps the live generation."
)
