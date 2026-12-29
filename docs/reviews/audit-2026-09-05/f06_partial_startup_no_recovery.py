"""F06 (P2), "Partial static startup failures persist until restart": reproduction of its
bus half, and since Release 2, Step 4b, the pin of its railroad half's repair.

THE AUDIT'S CLAIM (section 1 of docs/reviews/audit-2026-09-05.md, verbatim):

    "Railroad warmup retries when both systems fail. If one succeeds, it marks the
     aggregate `ready` and terminates. Injecting a first-call-only Metro-North
     failure left `MNR_stops=None`, aggregate status `ready`, and exactly one
     attempt per system, even after the shortened retry interval elapsed. Bus
     indexing likewise terminated after one injected failure although the second
     call was programmed to succeed. Partial bus builds also rely on a later
     startup for another build."

    Evidence links: backend/warmups.py L192, backend/bus_static.py L301,
    backend/main.py L323.

RECORDED DISPOSITION: PARTLY (claude/release2-step4b-refresh). The railroad half is FIXED:
a system that failed at boot is tried again, alone, on the warmups' rungs until it loads,
the other serving throughout (docs/design/static-refresh.md, 3.2 and 6.4; "Open at the
build", items 58 and 64). The bus half still reproduces, and Step 4d owes it.

BEFORE (this script's record at 31ee2d5, its railroad part as it measured there):

    A partial railroad warmup (LIRR cached, one injected Metro-North download failure)
    reaches status 'ready' with MNR stops None after exactly 1 attempt per system, and
    makes no further attempt across 100 shortened retry intervals, while the
    both-systems-fail control retries 76 times in the same window (that last count is the
    machine's: 92 in the 2026-09-05 ledger's run).

AMENDED ON claude/release2-step4b-refresh (Release 2, Step 4b; the design's 6.4), and Part A
is the only part that moved. Until that branch the warmup's return was the last anybody
heard of a railroad system whose first load had failed. Now the warmup hands that system to
the refresh worker (RefreshWorker.take_over), which loads it by the same call the warmup
makes (railroad_static._load_one), on the same rungs, until it holds a generation, and then
checks it on its timer like the other archives. So Part A drives the worker beside the
warmup, as main.lifespan starts them, and what it asserts of Metro-North is the recovery
where it asserted that none came. The old arm stays as the first control, the same warmup
with no worker behind it: 1 attempt per system across the same 100 intervals still, which
says that the recovery is the worker's. The both-systems-fail control is as it was, and the
test archives carry a stop_times.txt now, so that neither system loads with a member missing.
Parts B, C and D, their checks and their numbers did not move; Part D had counted the
worker's one task since Step 1. The old record passed on that branch unedited, because its
bare app has no worker, so it is this amendment that would notice the repair being undone.

WHAT THIS SCRIPT MEASURES, AND HOW.

  Part A (warmups.py and static_refresh.py, the railroads). Production code: the real
  warmups._warm_railroad_static, the real railroad_static loader (the cached check, the
  staged download over the real httpx client, the publication gates in their cold mode, the
  build), the real static_refresh.RefreshWorker and its own run() loop, both started as
  backend/main.py's lifespan starts them, and the real /api/railroad-stops and
  /api/railroad-routes over ASGI. Injected: (1) two hand-built minimal GTFS zips in a temp
  dir, with railroad_static.RAILROAD_STATIC_ZIPS pointed at them; LIRR's is present and valid
  before the run, Metro-North's is absent; (2) httpx's transport, answered by
  backend/tests/publishers.py, so no socket opens and a url it does not serve is an error:
  Metro-North's answers 503 from boot until 120 s in, and its archive after that; (3) a
  counting wrapper around the real _load_one, which is how attempts per system are counted,
  as they always were here; (4) the clock: time.time is this script's for the length of the
  arm, moved a second at a time, so the rungs are production's own 15, 30, 60 and 300 s and
  nothing waits for them; (5) the jitter, held at the middle of its 0.9 to 1.1.

  Its two controls run on the real clock with main.STATIC_RETRY_S shortened to 0.01s through
  the documented monkeypatch seam (warmups._rung caps every schedule rung at it), so a 1.0s
  observation window spans roughly 100 retry intervals, and with railroad_static._download_zip
  replaced by a fake that raises or writes a valid archive. The first is the partial load with
  no worker, the old record's own world. In the second BOTH systems fail, which measures how
  many retries that same window actually produces. No module source is edited.

  A page that was already open when Metro-North recovered is not measured here: what it does
  with the stations is A06's record, which measures it since Step 4c (the second world of
  ../audit-2026-10-12/a06_frontend_static_once.mjs).

  Part B (bus_static.py, the index task). Production code: the real
  bus_static.ensure_index, the real _build_index_sync, _download_borough and
  _process_zip. Injected: a temp cache dir, an httpx.MockTransport serving
  hand-built borough zips (bus_static's httpx reference is swapped for a shim whose
  Client() carries that transport, so no socket is opened), and a counting wrapper
  around _build_index_sync that raises once and then delegates to the real build,
  which under the healthy transport would succeed.

  Part C (what "a later startup" means). Same production build path, with two of
  the six borough downloads injected as HTTP 503. Measures which operators are
  missing, what the manifest records, and what it takes to get the missing ones.

  Part D (main.py, startup scheduling). Runtime: the REAL main.lifespan is driven
  as an async context manager with the warmups/pollers/bus index replaced by
  instant no-op coroutines and asyncio.create_task spied on, so every task the
  startup creates is counted. Static: main.lifespan's own source is parsed with ast,
  and the backend package the app imports (everything but tests/ and scripts/, whose
  tools run as their own processes) is scanned for other create_task sites and for
  any add_done_callback.

NO NJ TRANSIT ANYTHING. No NJT module is imported by this script's own code paths,
no NJT function is called, and the three credential variables that backend/.env
may carry are deleted from the environment after the imports. The refresh worker Part A
runs also checks NJ Transit's archive, but only one it holds, and its app holds none; it
never mints in any case. Nothing here can reach raildata.njtransit.com or spend a mint.

Fully hermetic and deterministic: no network, no live feed, no dependence on
today's date. Every archive it reads it wrote itself, seconds earlier.

RUN:
  .venv/bin/python docs/reviews/audit-2026-09-05/f06_partial_startup_no_recovery.py

Exits 0 while the record holds as written above (the railroad half repaired, the bus half
still open), non-zero (with the failed assertion named) if the code has changed underneath it.
"""

from __future__ import annotations

import ast
import asyncio
import csv
import inspect
import io
import json
import logging
import os
import sys
import tempfile
import time
import types
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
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

import httpx  # noqa: E402
from fastapi import FastAPI  # noqa: E402

import bus_static  # noqa: E402
import held_generations  # noqa: E402  (the shared setup helper: Release 2, Step 4a)
import main  # noqa: E402
import publishers  # noqa: E402  (the archives' publishers under httpx: Release 2, Step 4b)
import railroad_static  # noqa: E402
import static_refresh  # noqa: E402
import static_shared  # noqa: E402
import warmups  # noqa: E402
from routes import railroad as railroad_routes  # noqa: E402

# CONTAINMENT, ASSERTED NOW THAT THE BACKEND HAS BEEN IMPORTED. env_seams ran
# load_dotenv during those imports, so this is where the credentials it may have
# refilled are dropped again and where the addresses are checked against the real
# NJ Transit host. Raises rather than warns: a script that cannot prove it is
# contained must not run at all.
_hermetic.verify()


# The backend modules call load_dotenv at import, which copies backend/.env (if a
# developer has one) into os.environ. Nothing below touches NJ Transit, but the
# variables are removed anyway so no code path reached from here could mint.
# BLANKED, NOT POPPED. A pop deletes the key, and load_dotenv fills deleted keys:
# this backend loads the .env twice (env_seams and feeds.shared), so a pop here was
# undone by whichever import came next. See _hermetic.blank.
_hermetic.blank("NJT_USERNAME", "NJT_PASSWORD", "BUS_TIME_API_KEY")


# --------------------------------------------------------------------------
# Log capture. The warmups log through logging.getLogger("main"); capturing
# instead of printing keeps the retry loop's warnings out of the report while
# still letting the script count them as evidence.
# --------------------------------------------------------------------------
class _Capture(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def messages(self) -> list[str]:
        out = []
        for r in self.records:
            try:
                out.append(r.getMessage())
            except Exception:
                out.append(str(r.msg))
        return out


CAP = _Capture()
# backend/main.py calls logging.basicConfig at import, so the root logger already
# prints. Replace its handlers with the capture for the length of this run: the
# retry loop below logs a few hundred lines, and the ones that matter as evidence
# are printed back in the report blocks instead.
_ROOT = logging.getLogger()
_SAVED_HANDLERS = list(_ROOT.handlers)
_ROOT.handlers = [CAP]
_ROOT.setLevel(logging.INFO)

RETRY_CEILING_S = 0.01  # main.STATIC_RETRY_S for the controls; caps every backoff rung
OBSERVE_S = 1.0  # how long we watch a finished warmup for a retry it never makes

BRANCH = "claude/release2-step4b-refresh"
# The railroad half of this script's DISPOSITION line at 31ee2d5, the branch's fork point.
BEFORE = (
    "A partial railroad warmup (LIRR cached, one injected Metro-North download failure) reaches "
    "status 'ready' with MNR stops None after exactly 1 attempt per system, and makes no further "
    "attempt across 100 shortened retry intervals"
)

FAILURES: list[str] = []


def check(label: str, condition: bool) -> bool:
    """Record one assertion of the audit record without aborting the run, so the
    report prints every measured number before the script exits non-zero."""
    if not condition:
        FAILURES.append(label)
    return condition


def rule(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


# --------------------------------------------------------------------------
# Minimal railroad GTFS archives (test data, not logic under test)
# --------------------------------------------------------------------------
STOPS_COLS = ["stop_id", "stop_name", "stop_lat", "stop_lon"]
TRIPS_COLS = ["route_id", "service_id", "trip_id", "trip_headsign", "direction_id", "shape_id"]
SHAPES_COLS = ["shape_id", "shape_pt_sequence", "shape_pt_lat", "shape_pt_lon"]
ROUTES_COLS = ["route_id", "route_short_name", "route_long_name", "route_color"]
STOP_TIMES_COLS = ["trip_id", "stop_id", "stop_sequence"]


def csv_text(columns: list[str], rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=columns)
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c, "") for c in columns})
    return buf.getvalue()


def write_rail_zip(path: Path, system: str) -> None:
    """A minimal but genuinely valid archive for one railroad system: it passes
    railroad_static's two gates and builds, its routes-per-station index included."""
    stops = [
        {"stop_id": f"{system}1", "stop_name": f"{system} Terminal", "stop_lat": "40.7506",
         "stop_lon": "-73.9935"},
        {"stop_id": f"{system}2", "stop_name": f"{system} Outbound", "stop_lat": "40.8000",
         "stop_lon": "-73.9000"},
    ]
    trips = [
        {"route_id": f"{system}R", "service_id": "A", "trip_id": f"{system}_t1",
         "trip_headsign": "Outbound", "direction_id": "0", "shape_id": f"{system}_s1"},
    ]
    shapes = [
        {"shape_id": f"{system}_s1", "shape_pt_sequence": "1", "shape_pt_lat": "40.7506",
         "shape_pt_lon": "-73.9935"},
        {"shape_id": f"{system}_s1", "shape_pt_sequence": "2", "shape_pt_lat": "40.8000",
         "shape_pt_lon": "-73.9000"},
    ]
    routes = [
        {"route_id": f"{system}R", "route_short_name": "", "route_long_name": f"{system} Line",
         "route_color": "00B2A9"},
    ]
    stop_times = [
        {"trip_id": f"{system}_t1", "stop_id": f"{system}{n}", "stop_sequence": str(n)}
        for n in (1, 2)
    ]
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("stops.txt", csv_text(STOPS_COLS, stops))
        zf.writestr("trips.txt", csv_text(TRIPS_COLS, trips))
        zf.writestr("shapes.txt", csv_text(SHAPES_COLS, shapes))
        zf.writestr("routes.txt", csv_text(ROUTES_COLS, routes))
        zf.writestr("stop_times.txt", csv_text(STOP_TIMES_COLS, stop_times))


# --------------------------------------------------------------------------
# Part A: the railroad warmup, and the refresh worker behind it
# --------------------------------------------------------------------------
BOOT = 1_797_958_800.0  # the instant the script's clock starts at: 2026-12-22 17:00:00 UTC
OUTAGE_ENDS_S = 120  # Metro-North's publisher answers again from here, two minutes after boot
WATCHED_S = 4100  # past each system's first hourly timer after its assignment (3600, 4005)
SETTLE_LIMIT_S = 20.0  # real seconds the worker may take over what is due at one clock reading

# What the two endpoints serve, by id: the test archives name each stop and route after its
# system.
LIRR_ALONE = {"stops": ["LIRR1", "LIRR2"], "routes": ["LIRRR"]}
BOTH = {"stops": ["LIRR1", "LIRR2", "MNR1", "MNR2"], "routes": ["LIRRR", "MNRR"]}


async def part_a(tmp: Path) -> dict:
    rule("PART A  the railroads' partial load: backend/warmups.py _warm_railroad_static,\n"
         "        and backend/static_refresh.py RefreshWorker behind it")

    saved = {
        "zips": railroad_static.RAILROAD_STATIC_ZIPS,
        "download": railroad_static._download_zip,
        "load_one": railroad_static._load_one,
        "retry_s": main.STATIC_RETRY_S,
        "transport": httpx.AsyncHTTPTransport.handle_async_request,
        "time": time.time,
    }
    real_load_one = saved["load_one"]
    zips = {"LIRR": tmp / "gtfs_lirr.zip", "MNR": tmp / "gtfs_mnr.zip"}
    # Every _load_one in the order it began: (system, time.time() then).
    loads: list[tuple[str, float]] = []

    async def counting_load_one(system: str, *build: object):
        """`build` is the loader's own (Release 2, Step 4a: what each system's archive is
        built into) and is not this counter's business: it goes to the real one as it came."""
        loads.append((system, time.time()))
        return await real_load_one(system, *build)

    railroad_static.RAILROAD_STATIC_ZIPS = zips
    railroad_static._load_one = counting_load_one
    # For the whole part, the controls included: from here no request of httpx's async client
    # can leave the process, whatever makes it.
    world = publishers.publish(types.SimpleNamespace(setattr=setattr))
    try:
        recovery = await part_a_recovery(zips, world, loads)
        time.time = saved["time"]
        main.STATIC_RETRY_S = RETRY_CEILING_S
        return {**recovery, **await part_a_controls(zips, loads)}
    finally:
        railroad_static.RAILROAD_STATIC_ZIPS = saved["zips"]
        railroad_static._download_zip = saved["download"]
        railroad_static._load_one = saved["load_one"]
        main.STATIC_RETRY_S = saved["retry_s"]
        httpx.AsyncHTTPTransport.handle_async_request = saved["transport"]
        time.time = saved["time"]


async def part_a_recovery(zips: dict[str, Path], world: publishers.World,
                          loads: list[tuple[str, float]]) -> dict:
    """The finding's own world with the app's refresh worker in it: LIRR cached, Metro-North's
    publisher down at boot and for two minutes after it."""
    clock = {"now": BOOT}
    time.time = lambda: clock["now"]

    def seconds() -> int:
        return round(time.time() - BOOT)

    def attempts() -> dict[str, list[int]]:
        return {s: [round(at - BOOT) for system, at in loads if system == s] for s in zips}

    # LIRR starts with a valid cache; Metro-North starts with nothing.
    write_rail_zip(zips["LIRR"], "LIRR")
    write_rail_zip(zips["MNR"], "MNR")
    mnr_archive = zips["MNR"].read_bytes()
    zips["MNR"].unlink()

    app = FastAPI()
    app.include_router(railroad_routes.router)
    app.state.railroad_static_status = "loading"  # what main.lifespan sets
    # NO OTHER WARMUP RUNS HERE, and the worker waits for each one's first attempt to end
    # before it tries a system again (static_refresh.cold_start_settled). A group this state
    # names no status for has none to wait for; NJ Transit's is what a deployment with no
    # credentials reads, and it is the one that has to be said.
    app.state.njt_static_status = "not-configured"

    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://f06")

    async def served() -> dict:
        """What the two endpoints answer now: the ids they serve, or the status of a refusal."""
        out = {}
        for name, key in (("stops", "id"), ("routes", "route")):
            answer = await client.get(f"/api/railroad-{name}")
            out[name] = (sorted(row[key] for row in answer.json()) if answer.status_code == 200
                         else answer.status_code)
        return out

    asked: list[dict] = []  # one row per request Metro-North's publisher got

    async def on_request() -> None:
        """Runs while the request is unanswered, so `served` is what a rider got meanwhile."""
        asked.append({"at": seconds(), "by": "the worker" if warmup.done() else "the warmup",
                      "answer": world.serving["railroad_MNR"].status, "served": await served()})

    world.serve("railroad_LIRR", zips["LIRR"].read_bytes(), etag='"lirr-one"')
    world.serve("railroad_MNR", b"", status=503, before=on_request)

    def held(system: str) -> object:
        return (getattr(app.state, "static", None) or {}).get(f"railroad_{system}")

    def entry(system: str) -> dict:
        """The system's static_archives entry, by the function /api/status serves it from."""
        return static_refresh.archive_entries(
            app.state, static_shared.archive_status(), now=time.time()
        )[f"railroad_{system}"]

    before = len(CAP.records)
    # As main.lifespan makes them: the warmup's task, the worker, and the worker's one task.
    warmup = asyncio.create_task(warmups._warm_railroad_static(app))
    worker = static_refresh.RefreshWorker(app, static_refresh.RefreshIO(rand=lambda: 0.5))
    app.state.static_refresh = worker
    running = asyncio.create_task(worker.run())

    async def at_rest() -> bool:
        """Wait until the worker has done everything due by the clock as it stands."""
        limit = time.monotonic() + SETTLE_LIMIT_S
        while time.monotonic() < limit:
            await asyncio.sleep(0)
            due = worker.next_check()
            if due is None or due[0] > time.time():
                return True
            await asyncio.sleep(0.001)
        return False

    try:
        await asyncio.wait_for(asyncio.shield(warmup), timeout=10)
        rested = await at_rest()
        tables = held_generations.held(app.state)
        at_boot = {
            "attempts": attempts(),
            "status": app.state.railroad_static_status,
            "stops": tables.railroad_stops,
            "routes": tables.railroad_routes,
            "served": await served(),
            "lirr": entry("LIRR"),
            "warmup_done": warmup.done(),
        }
        lirr = held("LIRR")
        lirr_kept = True
        after = [entry("MNR")]  # Metro-North's record after each of its attempts
        recovered = None

        # THE CLOCK, A SECOND AT A TIME. The worker is told to look again at each, as its
        # poke() is for, and decides for itself what is due.
        while rested and seconds() < WATCHED_S:
            clock["now"] += 1
            if seconds() == OUTAGE_ENDS_S:
                world.serve("railroad_MNR", mnr_archive, etag='"mnr-one"', before=on_request)
            worker.poke()
            rested = await at_rest()
            lirr_kept &= held("LIRR") is lirr
            if len(attempts()["MNR"]) > len(after):
                after.append(entry("MNR"))
            if recovered is None and held("MNR") is not None:
                recovered = {"at": seconds(), "served": await served(), "entry": entry("MNR")}
        new_logs = CAP.messages()[before:]
        tried = attempts()
        at_end = {system: entry(system) for system in zips}
        worker_alive = not running.done()
    finally:
        warmup.cancel()
        running.cancel()
        await asyncio.gather(warmup, running, return_exceptions=True)
        await client.aclose()

    def since_boot(instant: float | None) -> str:
        return "None" if instant is None else f"{instant - BOOT:.0f} s"

    recovered = recovered or {"at": None, "served": None, "entry": after[-1]}
    print(f"  BEFORE (31ee2d5): {BEFORE}")
    print()
    print(f"  the rungs main.STATIC_RETRY_SCHEDULE_S : {main.STATIC_RETRY_SCHEDULE_S} s, "
          "their jitter held at 1.0")
    print(f"  Metro-North's publisher                : 503 until {OUTAGE_ENDS_S} s after boot, "
          "then its archive")
    print()
    print("  THE COLD START, at 0 s on the script's clock:")
    print(f"    _load_one attempts                   : LIRR={len(at_boot['attempts']['LIRR'])}  "
          f"MNR={len(at_boot['attempts']['MNR'])}")
    print(f"    app.state.railroad_static_status     : {at_boot['status']!r}")
    print(f"    railroad_stops['LIRR']               : {sorted(at_boot['stops']['LIRR'] or {})}")
    print(f"    railroad_stops['MNR']                : {at_boot['stops']['MNR']!r}")
    print(f"    railroad_routes['MNR']               : {at_boot['routes']['MNR']!r}")
    print(f"    warmup task done()                   : {at_boot['warmup_done']}")
    print(f"    LIRR's check over its cached file    : {at_boot['lirr'].get('last_check')!r}, "
          "the same publication")
    print(f"    /api/railroad-stops                  : {at_boot['served']['stops']}")
    print(f"    /api/railroad-routes                 : {at_boot['served']['routes']}")
    print()
    print("  EACH ATTEMPT AT METRO-NORTH, and its download's record after it:")
    print("    at      by          answer  failed_downloads  last_download_error  "
          "/api/railroad-stops meanwhile")
    for row, record in zip(asked, after):
        print(f"    {row['at']:>3} s   {row['by']}  {row['answer']}     "
              f"{record['failed_downloads']}                 "
              f"{record['last_download_error']!s:<19}  {row['served']['stops']}")
    print()
    print("  attempts per system, and when each recovered:")
    print(f"    LIRR  {len(tried['LIRR'])} attempt, at {tried['LIRR']} s; serving from 0 s, "
          f"one generation throughout: {lirr_kept}")
    print(f"    MNR   {len(tried['MNR'])} attempts, at {tried['MNR']} s; recovered at "
          f"{recovered['at']} s")
    print("    BEFORE: 1 attempt per system across 100 shortened retry intervals, and "
          "Metro-North never recovered")
    print(f"  once Metro-North loaded, at {recovered['at']} s, in the same process:")
    for name in ("stops", "routes"):
        shown = recovered["served"][name] if recovered["served"] else None
        print(f"    /api/railroad-{name:<23}: {shown}")
    first = recovered["entry"]
    print(f"    its first check                      : {first.get('last_check')!r}, trigger "
          f"{first.get('last_check_trigger')!r}")
    print(f"    its next check, on its timer         : {since_boot(first.get('next_check_at'))}")
    print(f"  by {WATCHED_S} s:")
    for system, end in at_end.items():
        print(f"    {system:<4}  last check {end.get('last_check')!r}, trigger "
              f"{end.get('last_check_trigger')!r}, at {since_boot(end.get('last_checked_at'))}, "
              f"body bytes {end.get('last_check_body_bytes')}")
    print(f"    requests Metro-North's publisher got : at {[row['at'] for row in asked]} s")
    print(f"    the worker's one task still running  : {worker_alive}")
    print()
    print("  log records emitted by the warmup and the worker (this script's own reads of the "
          "endpoints left out):")
    for m in new_logs:
        if "http://f06/" not in m:
            print(f"    | {m.splitlines()[0].replace(str(zips['MNR'].parent), '<temp dir>')}")

    check("A: the worker finished what was due at every reading of the clock", rested)
    # The cold start, as the record had it.
    check("A: aggregate status is ready", at_boot["status"] == "ready")
    check("A: MNR stops are None", at_boot["stops"]["MNR"] is None)
    check("A: MNR routes are empty", at_boot["routes"]["MNR"] == [])
    check("A: LIRR loaded 2 stops", len(at_boot["stops"]["LIRR"] or {}) == 2)
    check("A: exactly one attempt per system at settle",
          at_boot["attempts"] == {"LIRR": [0], "MNR": [0]})
    check("A: the warmup task terminated", at_boot["warmup_done"])
    check("A: no failure was logged for the partial load",
          not [m for m in new_logs if "railroad_static_status failed" in m])
    check("A: the cold start serves LIRR alone", at_boot["served"] == LIRR_ALONE)
    # The repair.
    check("A: Metro-North is tried again on the rungs 15, 30, 60 and 300 s until it loads",
          tried["MNR"] == [0, 15, 45, 105, 405])
    check("A: the first attempt is the warmup's and every later one the worker's",
          [row["by"] for row in asked[:5]] == ["the warmup"] + ["the worker"] * 4)
    check("A: each attempt is one request, and its timer's check the only other",
          [row["at"] for row in asked] == [0, 15, 45, 105, 405, 4005])
    check("A: LIRR is loaded once", tried["LIRR"] == [0])
    check("A: LIRR alone is served while each of the worker's tries is out",
          [row["served"] for row in asked[1:5]] == [LIRR_ALONE] * 4)
    check("A: LIRR serves one and the same generation throughout",
          lirr is not None and lirr_kept)
    check("A: Metro-North's record counts each failed download, and the one that loaded clears it",
          [(e["failed_downloads"], e["last_download_error"]) for e in after]
          == [(1, "HTTPStatusError"), (2, "HTTPStatusError"), (3, "HTTPStatusError"),
              (4, "HTTPStatusError"), (0, None)])
    check("A: while it holds none it has no generation and no check of one on its record",
          all(e["generation"] is None and e.get("last_check") is None for e in after[:4]))
    check("A: Metro-North is held at 405 s, its first rung after its publisher's return",
          recovered["at"] == 405)
    check("A: both systems' stops and routes are served from then", recovered["served"] == BOTH)
    check("A: its assignment is its first check, a promoted cold-start",
          (first.get("last_check"), first.get("last_check_trigger")) == ("promoted", "cold-start"))
    check("A: from then on it is on its timer, an hour later",
          first.get("next_check_at") == BOOT + 4005)
    check("A: each system's timer then finds its publication unchanged",
          [(e.get("last_check"), e.get("last_check_trigger"), e.get("last_checked_at"),
            e.get("last_check_body_bytes")) for e in (at_end["LIRR"], at_end["MNR"])]
          == [("unchanged", "timer", BOOT + 3600, 0), ("unchanged", "timer", BOOT + 4005, 0)])
    check("A: one worker task did it, and it is still running", worker_alive)

    return {"attempts": tried, "recovered_at": recovered["at"]}


async def part_a_controls(zips: dict[str, Path], loads: list[tuple[str, float]]) -> dict:
    """The old record's two worlds, on the real clock and the shortened rungs, no worker in
    either."""
    load_calls: dict[str, int] = {"LIRR": 0, "MNR": 0}
    download_calls: dict[str, int] = {"LIRR": 0, "MNR": 0}

    def count_loads() -> dict[str, int]:
        """The attempts made since the last call to loads.clear()."""
        return {s: sum(system == s for system, _ in loads) for s in load_calls}

    async def fake_download(system: str, **_kwargs: object) -> None:
        """The injected fault, and only here. Metro-North's FIRST download raises;
        every later call publishes a valid archive, so a second attempt would have
        recovered the system. The keywords are the loader's own (since
        claude/static-rule-siblings it hands _download_zip its cache verdict,
        cache_serves) and are not this fake's business: it writes the archive itself."""
        download_calls[system] += 1
        if system == "MNR" and download_calls["MNR"] == 1:
            raise RuntimeError("injected first-call-only Metro-North download failure")
        write_rail_zip(zips[system], system)

    railroad_static._download_zip = fake_download
    write_rail_zip(zips["LIRR"], "LIRR")
    zips["MNR"].unlink(missing_ok=True)
    loads.clear()

    rung0 = warmups._rung(0)
    print()
    print("  CONTROL 1 (the warmup alone, no refresh worker behind it: the old record's world):")
    app = FastAPI()
    app.state.railroad_static_status = "loading"
    await asyncio.wait_for(warmups._warm_railroad_static(app), timeout=10)
    at_settle = count_loads()
    await asyncio.sleep(OBSERVE_S)
    after_wait = count_loads()
    stops = held_generations.held(app.state).railroad_stops
    print(f"    retry ceiling main.STATIC_RETRY_S       : {main.STATIC_RETRY_S}s")
    print(f"    observation window after it settled     : {OBSERVE_S}s "
          f"(= {OBSERVE_S / rung0:.0f} retry intervals)")
    print(f"    _load_one attempts at settle            : LIRR={at_settle['LIRR']}  "
          f"MNR={at_settle['MNR']}")
    print(f"    _load_one attempts after the window     : LIRR={after_wait['LIRR']}  "
          f"MNR={after_wait['MNR']}")
    print(f"    railroad_stops['MNR']                   : {stops['MNR']!r}")
    check("A-control: with no worker, still exactly one attempt per system after the window",
          at_settle == after_wait == {"LIRR": 1, "MNR": 1})
    check("A-control: with no worker, MNR was never re-downloaded", download_calls["MNR"] == 1)
    check("A-control: with no worker, MNR stops are None", stops["MNR"] is None)

    # ---- control: prove the window really does contain many retries ----
    print()
    print("  CONTROL 2 (both systems failing, same shortened interval and window):")
    loads.clear()
    download_calls["LIRR"] = download_calls["MNR"] = 0
    gate = {"open": False}

    async def gated_download(system: str, **_kwargs: object) -> None:
        download_calls[system] += 1
        if not gate["open"]:
            raise RuntimeError("injected outage for both systems")
        write_rail_zip(zips[system], system)

    railroad_static._download_zip = gated_download
    zips["LIRR"].unlink(missing_ok=True)
    zips["MNR"].unlink(missing_ok=True)

    app2 = FastAPI()
    app2.state.railroad_static_status = "loading"
    ctask = asyncio.create_task(warmups._warm_railroad_static(app2))
    await asyncio.sleep(OBSERVE_S)
    control_attempts = count_loads()
    control_status = app2.state.railroad_static_status
    gate["open"] = True
    for _ in range(400):
        if app2.state.railroad_static_status == "ready":
            break
        await asyncio.sleep(0.005)
    control_final = app2.state.railroad_static_status
    ctask.cancel()
    await asyncio.gather(ctask, return_exceptions=True)

    print(f"    attempts inside the SAME {OBSERVE_S}s window : "
          f"LIRR={control_attempts['LIRR']}  MNR={control_attempts['MNR']}")
    print(f"    status while both were failing           : {control_status!r}")
    print(f"    status once the outage cleared           : {control_final!r}")
    check("A-control: the all-fail loop retries many times in the same window",
          min(control_attempts.values()) >= 10)
    check("A-control: all-fail is marked failed, not ready", control_status == "failed")
    check("A-control: all-fail recovers by itself", control_final == "ready")

    return {"alone_attempts": after_wait, "control_attempts": control_attempts, "rung0": rung0}


# --------------------------------------------------------------------------
# Borough GTFS archives and a mock transport for the bus index
# --------------------------------------------------------------------------
BUS_TRIPS_COLS = ["route_id", "service_id", "trip_id", "direction_id", "shape_id"]
BUS_SHAPES_COLS = ["shape_id", "shape_pt_sequence", "shape_pt_lat", "shape_pt_lon"]

ROUTES_BY_BOROUGH = {
    "manhattan": ["M1", "M2"],
    "brooklyn": ["B1"],
    "bronx": ["BX1"],
    "queens": ["Q1"],
    "staten_island": ["S1", "S2"],
    "mta_bus_co": ["QM1"],
}


def borough_zip_bytes(key: str) -> bytes:
    trips, shapes = [], []
    for i, route in enumerate(ROUTES_BY_BOROUGH[key]):
        shape_id = f"{route}_sh"
        trips.append({"route_id": route, "service_id": "A", "trip_id": f"{route}_t1",
                      "direction_id": "0", "shape_id": shape_id})
        for seq in (1, 2):
            shapes.append({"shape_id": shape_id, "shape_pt_sequence": str(seq),
                           "shape_pt_lat": f"{40.70 + i / 100 + seq / 1000:.5f}",
                           "shape_pt_lon": f"{-73.90 - i / 100 - seq / 1000:.5f}"})
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("trips.txt", csv_text(BUS_TRIPS_COLS, trips))
        zf.writestr("shapes.txt", csv_text(BUS_SHAPES_COLS, shapes))
    return buf.getvalue()


BOROUGH_ZIPS = {key: borough_zip_bytes(key) for key in ROUTES_BY_BOROUGH}
KEY_BY_PATH = {httpx.URL(url).path: key for key, url in bus_static.BUS_GTFS_URLS.items()}


def install_bus_transport(failing: set[str]) -> None:
    """Swap bus_static's httpx reference for a shim whose Client carries a
    MockTransport. The real httpx.Client, streaming, raise_for_status and chunk
    loop all still run; only the socket is gone."""

    def handler(request: httpx.Request) -> httpx.Response:
        key = KEY_BY_PATH.get(request.url.path)
        if key is None:
            return httpx.Response(404, text="unknown borough url")
        if key in failing:
            return httpx.Response(503, text=f"injected {key} borough failure")
        return httpx.Response(200, content=BOROUGH_ZIPS[key])

    shim = types.SimpleNamespace(
        Client=lambda *a, **kw: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    bus_static.httpx = shim


def reset_bus_module(cache: Path) -> None:
    cache.mkdir(parents=True, exist_ok=True)
    for f in cache.glob("*"):
        f.unlink()
    bus_static.BUS_CACHE_DIR = cache
    bus_static.MANIFEST_PATH = cache / "_manifest.json"
    bus_static._status = "missing"
    bus_static._partial = False
    bus_static._stop.clear()


# --------------------------------------------------------------------------
# Part B: the bus index task stops after one failure
# --------------------------------------------------------------------------
async def part_b(tmp: Path) -> dict:
    rule("PART B  backend/bus_static.py:301  ensure_index, one failed build")

    saved = {
        "cache": bus_static.BUS_CACHE_DIR,
        "manifest": bus_static.MANIFEST_PATH,
        "httpx": bus_static.httpx,
        "build": bus_static._build_index_sync,
        "status": bus_static._status,
        "partial": bus_static._partial,
    }
    real_build = saved["build"]
    cache = tmp / "bus_b"
    try:
        reset_bus_module(cache)
        install_bus_transport(failing=set())  # every borough healthy: a build WOULD work
        builds = {"n": 0}

        def counting_build():
            builds["n"] += 1
            if builds["n"] == 1:
                raise RuntimeError("injected first-call-only bus index build failure")
            return real_build()  # programmed to succeed, with all six boroughs healthy

        bus_static._build_index_sync = counting_build

        before = len(CAP.records)
        started = time.monotonic()
        await bus_static.ensure_index()  # the exact call backend/main.py line 337 makes
        settle_s = time.monotonic() - started
        builds_at_settle = builds["n"]

        await asyncio.sleep(OBSERVE_S)
        builds_after = builds["n"]
        status_after = bus_static.status()
        route_files = sorted(p.name for p in cache.glob("*.json"))
        logs = CAP.messages()[before:]

        print(f"  ensure_index returned after            : {settle_s * 1000:.1f} ms")
        print(f"  _build_index_sync calls at return      : {builds_at_settle}")
        print(f"  _build_index_sync calls after {OBSERVE_S}s idle : {builds_after}")
        print(f"  bus_static.status()                    : {status_after!r}")
        print(f"  bus_static.is_partial()                : {bus_static.is_partial()}")
        print(f"  route geometry files written           : {route_files}")
        print(f"  manifest exists                        : {bus_static.MANIFEST_PATH.exists()}")
        print("  log records:")
        for m in logs:
            print(f"    | {m}")

        ok = True
        ok &= check("B: exactly one build attempt", builds_at_settle == 1)
        ok &= check("B: no second build ever happens on its own", builds_after == 1)
        ok &= check("B: status is failed", status_after == "failed")
        ok &= check("B: no route geometry was produced", route_files == [])

        # The second call was genuinely programmed to succeed: prove it by making
        # the call the application never makes.
        print()
        print("  Same process, ensure_index() invoked a SECOND time by hand")
        print("  (this is what a restart would do; nothing in the app does it):")
        await bus_static.ensure_index()
        recovered_status = bus_static.status()
        recovered_files = sorted(p.stem for p in cache.glob("*.json") if p.stem != "_manifest")
        print(f"    _build_index_sync calls               : {builds['n']}")
        print(f"    bus_static.status()                   : {recovered_status!r}")
        print(f"    routes now on disk                    : {recovered_files}")
        ok &= check("B: the programmed second build does succeed when invoked",
                    builds["n"] == 2 and recovered_status == "ready")
        ok &= check("B: the second build produces all eight routes",
                    len(recovered_files) == 8)

        return {"ok": ok, "builds_at_settle": builds_at_settle, "builds_after": builds_after,
                "status": status_after, "recovered_status": recovered_status,
                "recovered_routes": len(recovered_files)}
    finally:
        bus_static.BUS_CACHE_DIR = saved["cache"]
        bus_static.MANIFEST_PATH = saved["manifest"]
        bus_static.httpx = saved["httpx"]
        bus_static._build_index_sync = saved["build"]
        bus_static._status = saved["status"]
        bus_static._partial = saved["partial"]


# --------------------------------------------------------------------------
# Part C: what a partial bus build leaves behind, and what repairs it
# --------------------------------------------------------------------------
async def part_c(tmp: Path) -> dict:
    rule("PART C  what 'partial builds rely on a later startup' means concretely")

    saved = {
        "cache": bus_static.BUS_CACHE_DIR,
        "manifest": bus_static.MANIFEST_PATH,
        "httpx": bus_static.httpx,
        "build": bus_static._build_index_sync,
        "status": bus_static._status,
        "partial": bus_static._partial,
    }
    real_build = saved["build"]
    cache = tmp / "bus_c"
    failing = {"staten_island", "mta_bus_co"}
    try:
        reset_bus_module(cache)
        install_bus_transport(failing=failing)
        builds = {"n": 0}

        def counting_build():
            builds["n"] += 1
            return real_build()

        bus_static._build_index_sync = counting_build

        print("  the six downloads a build performs (bus_static.BUS_GTFS_URLS):")
        for key, url in bus_static.BUS_GTFS_URLS.items():
            mark = "INJECTED FAILURE" if key in failing else "healthy"
            print(f"    {key:<15} {httpx.URL(url).path:<16} {mark}")
        print(f"  rebuild age policy bus_static.MAX_AGE_DAYS : {bus_static.MAX_AGE_DAYS} days")
        print()

        before = len(CAP.records)
        await bus_static.ensure_index()
        manifest = json.loads(bus_static.MANIFEST_PATH.read_text(encoding="utf-8"))
        on_disk = sorted(p.stem for p in cache.glob("*.json") if p.stem != "_manifest")
        missing = sorted(r for key in failing for r in ROUTES_BY_BOROUGH[key])
        geometry_probe = {r: bus_static.get_route_geometry(r) for r in missing}
        logs = CAP.messages()[before:]

        print(f"  first build: _build_index_sync calls   : {builds['n']}")
        print(f"  bus_static.status()                    : {bus_static.status()!r}")
        print(f"  bus_static.is_partial()                : {bus_static.is_partial()}")
        print(f"  manifest['failed']                     : {manifest['failed']}")
        print(f"  manifest['routes'] ({len(manifest['routes'])})".ljust(41)
              + f": {manifest['routes']}")
        print(f"  route files on disk ({len(on_disk)})".ljust(41) + f": {on_disk}")
        print(f"  routes of the failed operators ({len(missing)})".ljust(41) + f": {missing}")
        print(f"  get_route_geometry for each of those   : "
              f"{ {k: v for k, v in geometry_probe.items()} }")
        print("  log records:")
        for m in logs:
            print(f"    | {m}")

        ok = True
        ok &= check("C: the partial build is reported ready", bus_static.status() == "ready")
        ok &= check("C: is_partial() flags the gap", bus_static.is_partial() is True)
        ok &= check("C: the manifest names the failed operators",
                    manifest["failed"] == ["staten_island", "mta_bus_co"])
        ok &= check("C: only the healthy operators' routes exist",
                    on_disk == ["B1", "BX1", "M1", "M2", "Q1"])
        ok &= check("C: every missing route serves no geometry",
                    all(v is None for v in geometry_probe.values()))

        # Nothing inside the running process repairs it.
        await asyncio.sleep(OBSERVE_S)
        print()
        print(f"  after {OBSERVE_S}s of the same process running:")
        print(f"    _build_index_sync calls               : {builds['n']}")
        print(f"    get_route_geometry('S1')              : "
              f"{bus_static.get_route_geometry('S1')!r}")
        ok &= check("C: no rebuild happens inside the process", builds["n"] == 1)
        ok &= check("C: the missing operator stays missing",
                    bus_static.get_route_geometry("S1") is None)

        # A LATER STARTUP: a new lifespan calls ensure_index again. The partial
        # manifest is younger than MAX_AGE_DAYS, so it is served AND rebuilt.
        print()
        print("  simulating the LATER STARTUP (a second ensure_index, boroughs repaired):")
        install_bus_transport(failing=set())
        before2 = len(CAP.records)
        await bus_static.ensure_index()
        manifest2 = json.loads(bus_static.MANIFEST_PATH.read_text(encoding="utf-8"))
        on_disk2 = sorted(p.stem for p in cache.glob("*.json") if p.stem != "_manifest")
        logs2 = CAP.messages()[before2:]
        print(f"    _build_index_sync calls               : {builds['n']}")
        print(f"    bus_static.status() / is_partial()    : {bus_static.status()!r} / "
              f"{bus_static.is_partial()}")
        print(f"    manifest['failed']                    : {manifest2['failed']}")
        print(f"    route files on disk ({len(on_disk2)})".ljust(43) + f": {on_disk2}")
        print(f"    get_route_geometry('S1') is not None  : "
              f"{bus_static.get_route_geometry('S1') is not None}")
        print("    log records:")
        for m in logs2:
            print(f"      | {m}")

        ok &= check("C: the later startup rebuilds", builds["n"] == 2)
        ok &= check("C: the later startup repairs the gap",
                    manifest2["failed"] == [] and len(on_disk2) == 8
                    and bus_static.is_partial() is False)

        return {"ok": ok, "failed_operators": manifest["failed"],
                "routes_partial": len(on_disk), "routes_full": len(on_disk2),
                "builds": builds["n"]}
    finally:
        bus_static.BUS_CACHE_DIR = saved["cache"]
        bus_static.MANIFEST_PATH = saved["manifest"]
        bus_static.httpx = saved["httpx"]
        bus_static._build_index_sync = saved["build"]
        bus_static._status = saved["status"]
        bus_static._partial = saved["partial"]


# --------------------------------------------------------------------------
# Part D: startup scheduling, and the absence of any re-scheduling
# --------------------------------------------------------------------------
async def _stub_warm_subway_static(app):
    return None


async def _stub_warm_railroad_static(app):
    return None


async def _stub_warm_path_static(app):
    return None


async def _stub_warm_ferry_static(app):
    return None


async def _stub_warm_njt_static(app):
    return None


async def _stub_poll_feeds(app):
    return None


async def _stub_poll_alerts(app):
    return None


async def _stub_ensure_index():
    return None


class _AsyncioSpy:
    """Proxies the asyncio module, recording every create_task the lifespan makes."""

    def __init__(self, log: list[str], labels: dict) -> None:
        self._log = log
        self._labels = labels

    def __getattr__(self, name):
        return getattr(asyncio, name)

    def create_task(self, coro, *a, **kw):
        self._log.append(self._labels.get(coro.cr_code, coro.cr_code.co_qualname))
        return asyncio.create_task(coro, *a, **kw)


async def part_d() -> dict:
    rule("PART D  backend/main.py:323  startup scheduling, and no re-scheduling")

    stubs = {
        "_warm_subway_static": _stub_warm_subway_static,
        "_warm_railroad_static": _stub_warm_railroad_static,
        "_warm_path_static": _stub_warm_path_static,
        "_warm_ferry_static": _stub_warm_ferry_static,
        "_warm_njt_static": _stub_warm_njt_static,
        "_poll_feeds": _stub_poll_feeds,
        "_poll_alerts": _stub_poll_alerts,
    }
    labels = {fn.__code__: name for name, fn in stubs.items()}
    labels[_stub_ensure_index.__code__] = "bus_static.ensure_index"

    saved_main = {name: getattr(main, name) for name in stubs}
    saved_ensure = bus_static.ensure_index
    saved_asyncio = main.asyncio
    created: list[str] = []
    try:
        for name, fn in stubs.items():
            setattr(main, name, fn)
        bus_static.ensure_index = _stub_ensure_index
        main.asyncio = _AsyncioSpy(created, labels)

        app = FastAPI()
        async with main.lifespan(app):
            await asyncio.sleep(0.05)  # every stub task has finished by now
            during_startup = list(created)
            finished = {
                "subway": app.state.subway_static_task.done(),
                "railroad": app.state.railroad_static_task.done(),
                "path": app.state.path_static_task.done(),
                "ferry": app.state.ferry_static_task.done(),
                "njt": app.state.njt_static_task.done(),
                "bus_index": app.state.bus_index_task.done(),
            }
            await asyncio.sleep(0.3)  # 30 shortened retry intervals of doing nothing
            after_idle = list(created)
    finally:
        main.asyncio = saved_asyncio
        for name, fn in saved_main.items():
            setattr(main, name, fn)
        bus_static.ensure_index = saved_ensure
        bus_static._stop.clear()  # lifespan shutdown set it

    counts: dict[str, int] = {}
    for name in during_startup:
        counts[name] = counts.get(name, 0) + 1

    print("  RUNTIME: tasks created by one real main.lifespan startup")
    for name in sorted(counts):
        print(f"    {name:<28} created {counts[name]} time(s)")
    print(f"    total create_task calls      : {len(during_startup)}")
    print(f"    every warmup task done()     : {finished}")
    print(f"    create_task calls after they finished and 0.3s passed: "
          f"{len(after_idle) - len(during_startup)}")

    ok = True
    ok &= check("D: each warmup is scheduled exactly once",
                all(counts.get(n) == 1 for n in stubs))
    ok &= check("D: the bus index is scheduled exactly once",
                counts.get("bus_static.ensure_index") == 1)
    ok &= check("D: every warmup task ran to completion", all(finished.values()))
    ok &= check("D: nothing is scheduled again after they complete",
                after_idle == during_startup)

    # Static structure: the same claim read off the source.
    src = inspect.getsource(main.lifespan)
    tree = ast.parse(src)
    scheduled: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "create_task" and node.args:
            inner = node.args[0]
            if isinstance(inner, ast.Call):
                f = inner.func
                scheduled.append(f.id if isinstance(f, ast.Name)
                                 else f"{getattr(f.value, 'id', '?')}.{f.attr}")
    print()
    print("  STATIC: asyncio.create_task calls in main.lifespan's own source")
    print(f"    {scheduled}")

    watched = ("_warm_subway_static", "_warm_railroad_static", "_warm_path_static",
               "_warm_ferry_static", "_warm_njt_static", "bus_static.ensure_index")
    ok &= check("D: source shows one create_task per warmup",
                all(scheduled.count(w) == 1 for w in watched))

    # No other scheduler and no completion hook anywhere in the backend package.
    # The question is whether the SERVED app has a second scheduler, so the two
    # directories the app never imports are skipped: tests/, and scripts/, whose tools
    # run as their own processes (measure_subway_validation.py schedules the real subway
    # warmup in its own event loop to time it, as the audit scripts under docs/ do).
    # Matched on the path BELOW backend/, never the absolute one: a checkout that sits
    # under a directory named tests or scripts would otherwise skip every file and pass
    # this check vacuously.
    other_sites: list[str] = []
    done_callbacks: list[str] = []
    for py in sorted(BACKEND.glob("*.py")) + sorted(BACKEND.glob("*/*.py")):
        if py.relative_to(BACKEND).parts[0] in ("tests", "scripts"):
            continue
        text = py.read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), start=1):
            if "add_done_callback" in line:
                done_callbacks.append(f"{py.relative_to(REPO)}:{i}")
            if "create_task(" in line and any(w.split(".")[-1] in line for w in watched):
                where = f"{py.relative_to(REPO)}:{i}"
                if py.name != "main.py":
                    other_sites.append(where)
    print(f"    create_task sites for these tasks outside main.py : {other_sites}")
    print(f"    add_done_callback anywhere in the backend package : {done_callbacks}")
    ok &= check("D: main.lifespan is the only scheduler", other_sites == [])
    ok &= check("D: no completion hook re-arms a finished task", done_callbacks == [])

    return {"ok": ok, "counts": counts, "rescheduled": len(after_idle) - len(during_startup)}


# --------------------------------------------------------------------------
async def amain() -> int:
    with tempfile.TemporaryDirectory(prefix="f06_") as td:
        tmp = Path(td)
        a = await part_a(tmp)
        b = await part_b(tmp)
        c = await part_c(tmp)
        d = await part_d()

    rule("SUMMARY  measured numbers")
    tries = ", ".join(str(at) for at in a["attempts"]["MNR"])
    print(f"  (a) railroad partial startup, Metro-North's publisher down until "
          f"{OUTAGE_ENDS_S} s after boot")
    print(f"      attempts per system: LIRR {len(a['attempts']['LIRR'])}, "
          f"MNR {len(a['attempts']['MNR'])} (at {tries} s)")
    print(f"      recovered: LIRR serving from 0 s, MNR from {a['recovered_at']} s, no restart")
    print("      BEFORE: LIRR 1, MNR 1 across 100 shortened retry intervals; MNR never recovered")
    print(f"      control (the warmup with no worker, {OBSERVE_S / a['rung0']:.0f} shortened "
          f"intervals): LIRR {a['alone_attempts']['LIRR']} attempt, "
          f"MNR {a['alone_attempts']['MNR']} attempt")
    print(f"      control (both systems failing, same window): "
          f"LIRR {a['control_attempts']['LIRR']} attempts, "
          f"MNR {a['control_attempts']['MNR']} attempts")
    print(f"  (b) bus index build attempts: {b['builds_at_settle']} at return, "
          f"{b['builds_after']} after {OBSERVE_S}s idle; status {b['status']!r}")
    print(f"      the programmed second build, invoked by hand: {b['recovered_status']!r} "
          f"with {b['recovered_routes']} routes")
    print(f"  (c) partial build: failed operators {c['failed_operators']}, "
          f"{c['routes_partial']}/{c['routes_full']} routes present; "
          f"repaired only by a second ensure_index")
    print(f"  (d) tasks created by one startup: "
          f"{ {k: v for k, v in sorted(d['counts'].items())} }; "
          f"re-scheduled afterwards: {d['rescheduled']}")

    print()
    if FAILURES:
        print("REALITY HAS CHANGED. These recorded behaviors no longer hold:")
        for f in FAILURES:
            print(f"  - {f}")
        print()
        print("DISPOSITION: FAILED TO CONFIRM THE RECORD (see the list above)")
        return 1

    print(f"DISPOSITION: PARTLY ({BRANCH})  RAILROAD HALF FIXED: with Metro-North's publisher "
          f"down at boot, the refresh worker tried Metro-North again, alone, on the warmups' "
          f"rungs, {len(a['attempts']['MNR'])} attempts in all at {tries} s, and it serves from "
          f"{a['recovered_at']} s with no restart, LIRR loaded once and serving one generation "
          "throughout. BUS HALF STILL REPRODUCES, owed to Step 4d: "
          "ensure_index runs _build_index_sync exactly once and never reaches the "
          "second build that was programmed to succeed; a partial build leaves "
          "staten_island and mta_bus_co missing (5 of 8 routes) until another "
          "ensure_index, which only a new startup makes, since main.lifespan schedules "
          "it exactly once with no re-scheduling and no done callback. "
          f"BEFORE: DISPOSITION: VERIFIED  {BEFORE}.")
    return 0


if __name__ == "__main__":
    try:
        _code = asyncio.run(amain())
    finally:
        _ROOT.handlers = _SAVED_HANDLERS
    sys.exit(_code)
