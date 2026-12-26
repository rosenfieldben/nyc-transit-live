"""F07 (P2), "Static schedules do not refresh after successful warmup": reproduction,
and since Release 2, Steps 1 and 4b, the pin of its repair for NJ Transit and for the five
archives with a public URL.

THE AUDIT'S CLAIM (section 1 of docs/reviews/audit-2026-09-05.md, verbatim):

    "Cache-age and service-calendar checks run when loaders execute. Successful
     warmup tasks return permanently. A long-lived process can cross an archive-age
     threshold or a schedule's validity boundary without reloading, revalidating or
     attempting a new publication."

    Evidence links: backend/main.py L323 (startup-only tasks), backend/warmups.py
    L184 (successful warmup returns), backend/njt_static.py L968 (NJT load-time
    age/validity checks).

    Acceptance: "simulate a validity boundary and a changed publication in a running
    service; the new snapshot is adopted without restarting, while a bad replacement
    leaves the prior usable snapshot intact."

RECORDED DISPOSITION: PARTLY. FIXED for the five archives with a public URL (the subway,
LIRR, Metro-North, PATH and the ferry) on claude/release2-step4b-refresh: a running process
checks each on a timer and at its validity crossings, and takes its next publication itself
(the design, docs/design/static-refresh.md, its 6.4). FIXED for NJ Transit on
claude/release2-step1-njt-refresh (its 6.1). OPEN for the bus route index, which one task
builds once and nothing builds again until Step 4d ("Open at the build", item 58).

BEFORE (this script's record at e96e4cc, every part as it measured then):

    DISPOSITION: VERIFIED - all 6 static tasks return permanently, each loader runs
    exactly once, and a 30-day-stale, calendar-expired NJT snapshot keeps serving as
    ready with max-age while nothing reloads or revalidates.

    Its Part C held the committed NJ Transit fixture in a running app across 40 poll
    cycles past its archive-age threshold and its last service day: load_njt_static ran
    once, the warmup task was done, /api/njt-stops served the expired snapshot under
    max-age, and only a call this script made by hand fetched a renewed publication,
    which the process never took up.

BEFORE, FOR THE FIVE (this script's record at 31ee2d5, the last without their refresh): each
archive was loaded once and checked never. Their four tasks returned, each loader ran once
across 40 poll cycles and had one production call site, its warmup's.

WHAT THIS SCRIPT MEASURES NOW, AND HOW.

  Part A, the task census (production: backend/main.py's real lifespan). Every loader and
    feed refresher replaced by a counting no-op and the poll interval shortened; the
    lifespan, the warmups and the poll loops real. The bus index's task still returns
    after one load and nothing runs it again (OPEN). The five archives' warmups and NJ
    Transit's return too, as they always have, and beside them the lifespan now runs the
    refresh worker, which is alive after the warmups are done and holds a next check for
    each of the five (the AFTER).

  Part B, the thresholds and the call sites (production: the six modules' own constants
    and the served process's source). Each loader has one call site, its warmup's or the
    lifespan's. The AFTER is where the refresh calls each builder, and the 30 day rule,
    which the bus index alone still has.

  Part C, NJ Transit's arm, rewritten for the repair (the design's 6.1, its Witness):
    the REAL lifespan, the REAL NJ Transit warmup, poll and refresh worker, the real
    njt_auth.njt_post, TokenCache and _httpx_post, over a REAL socket to a fake getToken,
    getGTFS and getTripUpdates on 127.0.0.1. The other five archives and their polls are
    stubbed as in Part A, and their publisher has nothing new to give. Publications, each
    built from the committed fixture backend/tests/fixtures/njt_gtfs and offered in turn:
      A  the fixture, which the cold start loads;
      B  A with one station renamed and its calendar ending 20260902, adopted at a timer
         tick;
      C  B with a shapes.txt of headers only, refused by the geometry gate over B's lines
         that draw;
      D  A with another station renamed, adopted when the clock crosses B's last service
         day, at once and before the timer's next tick (the validity trigger);
      E  A with every trip id replaced, held back while the trains, whose trip ids are the
         fixture's (njt_tu.pb), join D in step, and promoted once the trip-update body
         moves to E's ids.
    The clock is moved by this script alone: time.time is replaced for the run by the
    wall clock plus an offset, so the timer's 6 hours, the rungs and the calendar
    crossing are reached by setting the offset, and nothing waits for real hours. The
    trains poll keeps running underneath, every 0.05 s, and each tick waits for it to decode
    the body then being served, after the clock moved, so the interlock judges each check on
    that one.
    It prints, per tick: the check's trigger and outcome, held_back_since,
    held_back_content and interlock_counts, the held generation's sha256 before and after,
    how many times the NJ Transit loader ran, and the getToken POSTs the fake server has
    answered, which must stay at the cold start's one.

  Part D, the five public archives' arms (the design's 6.4, its Witness): the REAL lifespan,
    the REAL four warmups, loaders, gates, builders, transfers and refresh worker, over a
    REAL socket to the five publishers on 127.0.0.1, which answer a conditional GET as the
    real ones do (the design's 2.2): 304 with no body where If-None-Match carries the tag of
    what they serve, else the whole body. The polls, NJ Transit's loader and the bus index's
    are Part A's stubs, and the clock is Part C's. Every archive goes through one run of one
    process, its publications small and built here, each naming its stations after itself:
      A  what the cold start downloads, offered again at the first tick: a 304;
      B  its service ending 20260901, promoted at the next timer tick;
      C  one table a rider needs, of headers only (the subway's transfers.txt, the others'
         routes.txt), refused by the always-gate at the next, B serving;
      D  taken when the clock crosses B's last service day, before the timer's next tick
         (the validity trigger), and unchanged, a 304, at the tick after it.
    It prints a row per archive: checks made, 304s, body bytes downloaded, promotions and
    refusals, beside the old record's "loaded once, checked never". What each check did is
    read off /api/status, what serves off the archive's own endpoint, and the bytes twice,
    as the publisher sent them and as the check counted them.

AMENDED ON claude/release2-step4b-refresh (Release 2, Step 4b), the design's 6.4 and "Open at
the build" items 58, 63 and 65. Until then the five read OPEN beside the bus index: Part A's
"the five archives' tasks and the bus index's RETURNED, and nothing runs them again" and
"each of the five archives' loaders and the bus index ran EXACTLY ONCE", and Part B's one call
site each and "all six static modules still use the same 30 day age policy", which item 65
ended for every loader but the bus index's. Those checks now say the five's half as a repair
and keep the bus index's half in its own words, and Part D is new. Part C's checks are as they
were. Three things in the setup changed with the app. A process that serves an archive from a
cache checks it at once (item 65), so each stand-in for a download now names the response it
stands for, as the real one does, and is not taken for a cache's. The worker tries again, on
its own, a railroad system that holds nothing (item 64), so Metro-North's stand-in now holds
a network of its own where it held none. And the five's publishers are contained beside NJ
Transit's endpoints, below, since the app now asks them on its own.

NO NETWORK ACCESS, BY CONSTRUCTION. The address seams of NJ Transit's endpoints and of the
static publishers point at a non-resolvable host or the loopback discard port before the
backend is imported and at the fakes on 127.0.0.1 after it. njt_auth._httpx_post, the one
place an NJ Transit POST leaves the process, is wrapped by a guard that refuses any host but
127.0.0.1, and so is httpx's own transport, which every other request of the app's leaves
through. The credentials are fabricated here; no mint is spent.

RUN (from the repository root):
  .venv/bin/python docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py

Exits 0 while the record holds as written above (NJ Transit's arm and the five's repaired, the
bus index still open), non-zero with the failed check named if the code has changed under it.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import logging
import os
import re
import sys
import tempfile
import time
import zipfile
from collections import Counter
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
FIXTURES = BACKEND / "tests" / "fixtures"
NJT_FIXTURE_DIR = FIXTURES / "njt_gtfs"
NJT_BRANCH = "claude/release2-step1-njt-refresh"
FIVE_BRANCH = "claude/release2-step4b-refresh"
BEFORE = (
    "DISPOSITION: VERIFIED - all 6 static tasks return permanently, each loader runs exactly "
    "once, and a 30-day-stale, calendar-expired NJT snapshot keeps serving as ready with "
    "max-age while nothing reloads or revalidates."
)
# What the record at 31ee2d5, the last without the five's refresh, measured for each of them.
OLD_RECORD = "loaded once, checked never"

# The whole data root moves to a temp directory BEFORE the backend is imported:
# every static loader resolves its cache path from DATA_DIR at import time, so a
# later override would be too late and this run could otherwise read or overwrite
# the developer's real archives.
_TMP = Path(tempfile.mkdtemp(prefix="f07-data-"))
os.environ["DATA_DIR"] = str(_TMP)
# Fabricated credentials. is_configured() only needs both variables non-empty and not
# the documented placeholders; every NJ Transit request goes to the fake on 127.0.0.1.
os.environ["NJT_USERNAME"] = "f07-fabricated-user"
os.environ["NJT_PASSWORD"] = "f07-fabricated-pass"
# Until the fake is listening, the two seams this script names point nowhere.
os.environ["NJT_TOKEN_URL"] = "http://f07-no-such-host.invalid/getToken"
os.environ["NJT_STATIC_URL"] = "http://f07-no-such-host.invalid/getGTFS"
# The five publishers' seams, and the bus index's, at the loopback discard port: since Release
# 2, Step 4b the app asks the five on its own, so an address left at its default is a request
# to a real publisher.
for _seam in (
    "SUBWAY_GTFS_URL",
    "RAILROAD_STATIC_BASE",
    "PATH_STATIC_URL",
    "FERRY_STATIC_URL",
    "BUS_STATIC_BASE",
):
    os.environ[_seam] = "http://127.0.0.1:9/f07-no-publisher-yet"

# CONTAINMENT. This script drives the app as a CONFIGURED deployment, which is the
# finding rather than an oversight, so it keeps the fabricated credentials it set above.
# contain() leaves those alone and fills every NJ Transit address seam this script did
# not set for itself. See _hermetic.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.contain(keep_credentials=True)

sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

import bus_static  # noqa: E402
import ferry_static  # noqa: E402
import held_generations  # noqa: E402  (the shared setup helper: Release 2, Step 4a)
import httpx  # noqa: E402
import main  # noqa: E402
import njt_auth  # noqa: E402
import njt_static  # noqa: E402
import path_static  # noqa: E402
import pollers  # noqa: E402
import railroad_static  # noqa: E402
import static_data  # noqa: E402
import static_refresh  # noqa: E402
import static_shared  # noqa: E402
from feeds import njt as njt_feed  # noqa: E402
from feeds.shared import NYC_TZ  # noqa: E402
from google.transit import gtfs_realtime_pb2 as pb  # noqa: E402

FAILURES: list[str] = []
CAPTURED_LOGS: list[str] = []


class _Collector(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        CAPTURED_LOGS.append(f"{record.levelname} {record.name}: {record.getMessage()}")


def check(label: str, condition: bool, detail: str = "") -> bool:
    mark = "PASS" if condition else "FAIL"
    print(f"  [{mark}] {label}" + (f"  ({detail})" if detail else ""))
    if not condition:
        FAILURES.append(label + (f" ({detail})" if detail else ""))
    return condition


def section(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


# ---------------------------------------------------------------------------
# The network guards: no request may leave this machine
# ---------------------------------------------------------------------------

_REAL_HTTPX_POST = njt_auth._httpx_post


async def _guarded_post(url: str, form: dict, timeout_s: float, **kwargs):
    """The real transport, for 127.0.0.1 only."""
    if urlparse(url).hostname != "127.0.0.1":
        raise SystemExit(f"GUARD: refused an NJ Transit request to {url!r}")
    return await _REAL_HTTPX_POST(url, form, timeout_s, **kwargs)


njt_auth._httpx_post = _guarded_post

_REAL_TRANSPORT = httpx.AsyncHTTPTransport.handle_async_request


async def _guarded_transport(self, request: httpx.Request) -> httpx.Response:
    """httpx's own transport, for 127.0.0.1 only: the downloads and the checks of the five."""
    if request.url.host != "127.0.0.1":
        raise SystemExit(f"GUARD: refused a request to {str(request.url)!r}")
    return await _REAL_TRANSPORT(self, request)


httpx.AsyncHTTPTransport.handle_async_request = _guarded_transport
# The trains poll as production runs it, before Part A's stubs replace it.
REAL_REFRESH_NJT = pollers._refresh_njt
njt_auth.TOKEN_CACHE = njt_auth.TokenCache()

# CONTAINMENT, ASSERTED, through njt_auth's resolved values: the credentials in this
# process are this script's own fabricated pair, and no real host is reachable.
_hermetic.verify(expect_configured=True)


# ---------------------------------------------------------------------------
# Hermetic stand-ins for the five static groups and the two poll loops
# ---------------------------------------------------------------------------

SUBWAY_STOPS = {"101N": {"name": "Van Cortlandt Park", "lat": 40.889, "lon": -73.898}}
RAILROAD_DATA = {
    "LIRR": {
        "stops": {"1": {"name": "Amagansett", "lat": 40.976, "lon": -72.143}},
        "trips": {"t1": {"route_id": "5", "shape_id": "s1"}},
        "shapes": {"s1": [[40.7, -74.0], [40.71, -74.01]]},
        "routes": {"5": {"long_name": "Montauk Branch", "short_name": None}},
        "stop_times": {"t1": ["1"]},
    },
    # A network of its own, where this was None until Step 4b: a system that holds nothing is
    # the refresh worker's to load again (F06's record, not this one's).
    "MNR": {
        "stops": {"1": {"name": "Grand Central", "lat": 40.752, "lon": -73.977}},
        "trips": {"t1": {"route_id": "1", "shape_id": "s1"}},
        "shapes": {"s1": [[40.75, -73.98], [40.81, -73.94]]},
        "routes": {"1": {"long_name": "Hudson", "short_name": None}},
        "stop_times": {"t1": ["1"]},
    },
}
PATH_DATA = {
    "stops": {"26733": {"id": "26733", "name": "Newark", "lat": 40.73, "lon": -74.16}},
    "child_to_parent": {"781718": "26733"},
    "trips": {"p1": {"route_id": "862", "direction_id": "0", "shape_id": "s1"}},
    "shapes": {"s1": [[40.73, -74.16], [40.71, -74.01]]},
    "routes": {"862": {"long_name": "Newark - WTC", "short_name": None, "color": "d93a30"}},
    "stop_times": {"p1": ["781718"]},
}
FERRY_DATA = {
    "stops": {"18": {"id": "18", "name": "Pier 11", "lat": 40.703, "lon": -74.005}},
    "trips": {"f1": {"route_id": "ER", "direction_id": "0", "shape_id": "s1", "headsign": None}},
    "shapes": {"s1": [[40.709, -73.967], [40.703, -74.005]]},
    "routes": {"ER": {"long_name": "East River", "short_name": None}},
}
NJT_STUB_DATA = {
    "stops": {"109": {"id": "109", "name": "New York Penn Station", "lat": 40.75, "lon": -73.99}},
    "routes": {"1": {"long_name": "Atlantic City Rail Line", "short_name": "ACRL"}},
    "trips": {"T1": {"route_id": "1", "headsign": "Atlantic City", "short_name": "4600"}},
    "stop_times": {"T1": [{"stop_id": "109", "arrival": 100, "departure": 120, "seq": 1}]},
    "shapes": {"sh1": [[40.75, -73.99], [39.36, -74.44]]},
    "calendar_dates": {"S1": {"20260905"}},
}

FEED_NAMES = ("buses", "subways", "railroads", "path", "ferry", "njt")
# The five archives with a public URL, by their keys in app.state.static.
FIVE = ("subway", "railroad_LIRR", "railroad_MNR", "path", "ferry")
# The tag of the response each stand-in below stands for.
STUB_TAG = '"f07-stub"'


def as_downloaded(load: Callable[..., Awaitable]) -> Callable[..., Awaitable]:
    """`load`, a stand-in for a loader that downloads, its generations naming the response
    their bytes came in, as the real one's do (static_shared.arrived): the validators the
    worker's checks of them then carry."""
    response = static_shared.Validators(etag=STUB_TAG)

    async def loaded(build: object = None):
        built = await load(build)
        if isinstance(built, dict):
            return {
                system: found and static_shared.with_validators(found, response)
                for system, found in built.items()
            }
        return static_shared.with_validators(built, response)

    return loaded


def counted(counts: Counter, name: str, load: Callable[..., Awaitable]) -> Callable[..., Awaitable]:
    """The real `load`, its runs counted."""

    async def loaded(*args, **kwargs):
        counts[name] += 1
        return await load(*args, **kwargs)

    return loaded


def install_stubs(
    counts: Counter, *, stub_njt: bool, stub_five: bool = True
) -> list[tuple[object, str, object]]:
    """Replace every loader and refresher with a counting no-op. Returns the undo
    list. `stub_njt` False leaves the REAL njt_static.load_njt_static in place, and
    `stub_five` False the five archives' real loaders, their runs counted."""
    saved: list[tuple[object, str, object]] = []

    def swap(module: object, name: str, value: object) -> None:
        saved.append((module, name, getattr(module, name)))
        setattr(module, name, value)

    async def subway_stops():
        counts["subway_static"] += 1
        # And the response it came in, which the real download records beside its bytes.
        with static_data.SUBWAY_GTFS_ZIP.open("rb") as archive:
            sha256 = hashlib.sha256(archive.read()).hexdigest()
        static_shared._LAST_RESPONSE["subway"] = (sha256, static_shared.Validators(etag=STUB_TAG))
        return dict(SUBWAY_STOPS)

    async def railroad_load():
        counts["railroad_static"] += 1
        return {k: (dict(v) if v else None) for k, v in RAILROAD_DATA.items()}

    async def path_load():
        counts["path_static"] += 1
        return dict(PATH_DATA)

    async def ferry_load():
        counts["ferry_static"] += 1
        return dict(FERRY_DATA)

    async def njt_load():
        # The loader's generation (Release 2, Step 1), built from the stub's tables.
        counts["njt_static"] += 1
        return njt_static.generation_from_parse(
            NJT_STUB_DATA,
            identity=static_shared.archive_identity("njt", b"f07-stub", built_at=0.0),
            calendar=njt_static.ServiceCalendar(added=frozenset({"20260905"}), weekly=()),
        )

    async def bus_index():
        counts["bus_index"] += 1

    if stub_five:
        swap(main, "load_subway_stops", subway_stops)
        # What the real one leaves for the build to read (Release 2, Step 4a): an archive of
        # those stops on the cache path. The other three stubs' parses go through each
        # module's own derivation, for the same reason.
        swap(static_data, "SUBWAY_GTFS_ZIP", held_generations.SubwayArchive(SUBWAY_STOPS))
        # One drawable line, not none: since the A02 branch /healthz reads the subway's
        # served lines (subway-lines-degraded), and a stub that drew nothing would make the
        # probe report a geometry fault this record is not about.
        swap(
            main,
            "load_subway_route_shapes",
            lambda _archive: [{"route": "1", "polylines": [[[40.7, -74.0], [40.71, -74.01]]]}],
        )
        swap(main, "load_subway_stations", lambda _archive: {})
        swap(main, "load_subway_station_routes", lambda _archive: {})
        swap(main, "load_subway_station_complexes", lambda _archive: {})
        for module, name, load in (
            (railroad_static, "load_railroad_static", railroad_load),
            (path_static, "load_path_static", path_load),
            (ferry_static, "load_ferry_static", ferry_load),
        ):
            swap(module, name, as_downloaded(held_generations.canned_load(module, load)))
    else:
        for module, name, counter in (
            (main, "load_subway_stops", "subway_static"),
            (railroad_static, "load_railroad_static", "railroad_static"),
            (path_static, "load_path_static", "path_static"),
            (ferry_static, "load_ferry_static", "ferry_static"),
        ):
            swap(module, name, counted(counts, counter, getattr(module, name)))
    swap(bus_static, "ensure_index", bus_index)
    if stub_njt:
        swap(njt_static, "load_njt_static", njt_load)

    for feed in FEED_NAMES:
        attr = f"_refresh_{feed}"

        def make(name: str):
            async def refresher(app, client):
                counts[f"poll:{name}"] += 1
                # Record a successful poll the way a real refresher would, so the
                # realtime side of the app is genuinely HEALTHY while the static
                # side sits expired. That is the state F07 is about.
                entry = app.state.feed_cache[name]
                entry["data"] = []
                entry["fetched_at"] = time.time()
                entry["feed_timestamp"] = time.time()
                entry["error"] = None

            return refresher

        swap(pollers, attr, make(feed))

    async def refresh_alerts(app, client):
        counts["poll:alerts"] += 1

    swap(pollers, "_refresh_alerts", refresh_alerts)
    swap(pollers, "POLL_INTERVAL_S", 0.004)
    swap(pollers, "ALERT_POLL_INTERVAL_S", 0.004)
    return saved


def undo(saved: list[tuple[object, str, object]]) -> None:
    for module, name, value in reversed(saved):
        setattr(module, name, value)


async def wait_for(predicate, timeout_s: float = 10.0, step: float = 0.005) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(step)
    return predicate()


def task_census(app) -> dict[str, object]:
    """Every background task the REAL lifespan put on app.state, read from the live
    state dictionary rather than transcribed from main.py."""
    live = getattr(app.state, "_state", None) or vars(app.state)
    return {name: obj for name, obj in live.items() if name.endswith("_task")}


# ---------------------------------------------------------------------------
# Part A: the task census, on the real lifespan
# ---------------------------------------------------------------------------

STATIC_TASKS = (
    "subway_static_task",
    "railroad_static_task",
    "path_static_task",
    "ferry_static_task",
    "njt_static_task",
    "bus_index_task",
)
POLL_TASKS = ("feed_poll_task", "alert_poll_task")
LOADER_COUNTERS = (
    "subway_static",
    "railroad_static",
    "path_static",
    "ferry_static",
    "njt_static",
    "bus_index",
)


async def part_a() -> dict:
    counts: Counter = Counter()
    saved = install_stubs(counts, stub_njt=True)
    app = main.app
    result: dict = {}
    try:
        async with main.lifespan(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://f07") as client:
                ready = await wait_for(
                    lambda: all(
                        getattr(app.state, f, None) == "ready"
                        for f in (
                            "subway_static_status",
                            "railroad_static_status",
                            "path_static_status",
                            "ferry_static_status",
                            "njt_static_status",
                        )
                    )
                )
                result["all_ready"] = ready
                census = task_census(app)
                result["task_names"] = sorted(census)
                counts_at_ready = dict(counts)
                result["counts_at_ready"] = counts_at_ready
                # Let the running app do real work for a while: dozens of poll
                # cycles, each one a full TaskGroup generation over all six feeds.
                await wait_for(lambda: counts["poll:subways"] >= 40, timeout_s=15.0)
                result["poll_cycles"] = counts["poll:subways"]
                result["alert_cycles"] = counts["poll:alerts"]
                result["counts_after_polling"] = {k: counts[k] for k in LOADER_COUNTERS}
                result["static_done"] = {
                    name: bool(census[name].done()) for name in STATIC_TASKS if name in census
                }
                result["static_exceptions"] = {
                    name: repr(census[name].exception())
                    for name in STATIC_TASKS
                    if name in census and census[name].done() and not census[name].cancelled()
                }
                result["poll_alive"] = {
                    name: not census[name].done() for name in POLL_TASKS if name in census
                }
                worker = census.get("static_refresh_task")
                result["refresh_alive"] = worker is not None and not worker.done()
                # Each of the five's next check, in seconds from the cold start's assignment.
                result["next_check_in"] = {
                    archive: record.next_check_at - record.last_checked_at
                    for archive, record in app.state.static_refresh.public.items()
                    if record.next_check_at is not None and record.last_checked_at is not None
                }
                res = await client.get("/api/status")
                result["status_code"] = res.status_code
                result["status_json"] = res.json()
    finally:
        undo(saved)
    return result


# ---------------------------------------------------------------------------
# The five publishers, over a real socket (Parts C and D)
# ---------------------------------------------------------------------------


class FakePublishers:
    """The five archives' publishers on 127.0.0.1: one publication each at a time, this
    script's to set, answering a conditional GET as the real five do (the design's 2.2): 304
    and no body where If-None-Match carries its tag, else the whole body. Every request is
    kept, with the tag it carried and the body bytes it was sent."""

    def __init__(self) -> None:
        self.serving: dict[str, tuple[bytes, str]] = {}  # archive -> (body, tag)
        self.asked: dict[str, list[dict]] = {archive: [] for archive in FIVE}
        self.port = 0

    def serve(self, archive: str, body: bytes, tag: str) -> None:
        self.serving[archive] = (body, tag)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = (await reader.readuntil(b"\r\n\r\n")).decode("latin-1").split("\r\n")
            archive = head[0].split(" ")[1].strip("/").removesuffix(".zip")
            carried = None
            for line in head[1:]:
                if line.lower().startswith("if-none-match:"):
                    carried = line.split(":", 1)[1].strip()
            body, tag = self.serving[archive]
            status, sent = ("304 Not Modified", b"") if carried == tag else ("200 OK", body)
            self.asked[archive].append({"carried": carried, "status": status, "bytes": len(sent)})
            length = f"Content-Length: {len(sent)}\r\n" if status == "200 OK" else ""
            answer = f"HTTP/1.1 {status}\r\nETag: {tag}\r\n{length}Connection: close\r\n\r\n"
            writer.write(answer.encode("latin-1") + sent)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass  # a check cancelled at shutdown, as FakeNjt has it
        finally:
            writer.close()

    def point_the_five_here(self, saved: list[tuple[object, str, object]]) -> None:
        """Point each loader's address at this server, the undo kept in `saved`. A check
        reads the address off its loader's module when it asks (public_archives)."""

        def url(archive: str) -> str:
            return f"http://127.0.0.1:{self.port}/{archive}.zip"

        for module, name, value in (
            (static_data, "SUBWAY_GTFS_URL", url("subway")),
            (
                railroad_static,
                "RAILROAD_STATIC_URLS",
                {"LIRR": url("railroad_LIRR"), "MNR": url("railroad_MNR")},
            ),
            (path_static, "PATH_STATIC_URL", url("path")),
            (ferry_static, "FERRY_STATIC_URL", url("ferry")),
        ):
            saved.append((module, name, getattr(module, name)))
            setattr(module, name, value)


# ---------------------------------------------------------------------------
# Part C: NJ Transit's arm, the refresh in a running process
# ---------------------------------------------------------------------------

TU_CAPTURE = (FIXTURES / "njt_tu.pb").read_bytes()


def fixture_members() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(NJT_FIXTURE_DIR.glob("*.txt"))}


def zip_bytes(members: dict[str, bytes]) -> bytes:
    """A deflated archive of `members`, every member dated alike, so its content digest
    is the members' and not the moment it was written."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in members.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 9, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, body)
    return buf.getvalue()


def renamed_station(members: dict[str, bytes], stop_id: str, name: str) -> dict[str, bytes]:
    out = dict(members)
    lines = out["stops.txt"].decode("utf-8").split("\r\n")
    header = lines[0].split(",")
    at, named = header.index("stop_id"), header.index("stop_name")
    rows = [lines[0]]
    for line in lines[1:]:
        cells = line.split(",")
        if line and cells[at] == stop_id:
            cells[named] = f'"{name}"'
        rows.append(",".join(cells))
    out["stops.txt"] = "\r\n".join(rows).encode("utf-8")
    return out


def calendar_through(members: dict[str, bytes], last_day: str) -> dict[str, bytes]:
    out = dict(members)
    lines = out["calendar_dates.txt"].decode("utf-8").split("\r\n")
    kept = [lines[0]] + [line for line in lines[1:] if line and line.split(",")[1] <= last_day]
    out["calendar_dates.txt"] = ("\r\n".join(kept) + "\r\n").encode("utf-8")
    return out


def renamed_trips(members: dict[str, bytes], prefix: str) -> dict[str, bytes]:
    out = dict(members)
    for name in ("trips.txt", "stop_times.txt"):
        lines = out[name].decode("utf-8").split("\r\n")
        rows = [prefix + line if line else line for line in lines[1:]]
        out[name] = "\r\n".join([lines[0], *rows]).encode("utf-8")
    return out


def rekeyed_capture(prefix: str) -> bytes:
    """njt_tu.pb with every trip id given `prefix`: the trains moved onto E's ids."""
    feed = pb.FeedMessage.FromString(TU_CAPTURE)
    for entity in feed.entity:
        if entity.HasField("trip_update") and entity.trip_update.trip.trip_id:
            entity.trip_update.trip.trip_id = prefix + entity.trip_update.trip.trip_id
    return feed.SerializeToString()


class FakeNjt:
    """getToken, getGTFS and getTripUpdates on 127.0.0.1, over a real socket: what each
    answers is this script's to set, and every request is counted by path."""

    def __init__(self) -> None:
        self.gtfs = b""
        self.tu = TU_CAPTURE
        self.counts: Counter = Counter()
        self.port = 0

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            path = lines[0].split(" ")[1]
            length = 0
            for line in lines[1:]:
                if line.lower().startswith("content-length:"):
                    length = int(line.split(":", 1)[1])
            if length:
                await reader.readexactly(length)
            name = path.rsplit("/", 1)[-1]
            self.counts[name] += 1
            if name == "getToken":
                body = b'{"UserToken":"f07-token-%d"}' % self.counts[name]
            elif name == "getGTFS":
                body = self.gtfs
            else:
                body = self.tu
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
            )
            writer.write(body)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            # A client that went away mid-request (a poll cancelled at shutdown): nothing
            # to answer, and nothing this record measures.
            pass
        finally:
            writer.close()

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/{name}"


def ny(day: str, hour: int, minute: int = 0, second: int = 0) -> float:
    return (
        datetime.strptime(day, "%Y%m%d")
        .replace(hour=hour, minute=minute, second=second, tzinfo=NYC_TZ)
        .timestamp()
    )


async def part_c() -> dict:
    counts: Counter = Counter()
    saved = install_stubs(counts, stub_njt=False)
    # The trains poll is NJ Transit's real one here, every 0.05 s, so each check judges on
    # a body decoded after the clock moved.
    saved.append((pollers, "_refresh_njt", pollers._refresh_njt))
    pollers._refresh_njt = REAL_REFRESH_NJT
    pollers.POLL_INTERVAL_S = 0.05

    base = fixture_members()
    publications = {
        "A": zip_bytes(base),
        "B": zip_bytes(calendar_through(renamed_station(base, "38", "B STATION"), "20260902")),
        "D": zip_bytes(renamed_station(base, "38", "D STATION")),
        "E": zip_bytes(renamed_trips(base, "E")),
    }
    broken = calendar_through(renamed_station(base, "38", "B STATION"), "20260902")
    broken["shapes.txt"] = broken["shapes.txt"].split(b"\r\n", 1)[0] + b"\r\n"
    publications["C"] = zip_bytes(broken)
    content = {key: static_shared.archive_content_digest(raw) for key, raw in publications.items()}

    fake = FakeNjt()
    fake.gtfs = publications["A"]
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    fake.port = server.sockets[0].getsockname()[1]
    for module, name, value in (
        (njt_auth, "NJT_TOKEN_URL", fake.url("getToken")),
        (njt_static, "NJT_STATIC_URL", fake.url("getGTFS")),
        (njt_feed, "NJT_TU_URL", fake.url("getTripUpdates")),
    ):
        saved.append((module, name, getattr(module, name)))
        setattr(module, name, value)
    # The five, whose hourly checks fall due as this part moves the clock: each publisher
    # serves the response its stand-in names, so it has nothing new to give.
    publishers = FakePublishers()
    for archive in FIVE:
        publishers.serve(archive, b"", STUB_TAG)
    five_server = await asyncio.start_server(publishers.handle, "127.0.0.1", 0)
    publishers.port = five_server.sockets[0].getsockname()[1]
    publishers.point_the_five_here(saved)

    njt_load_calls: list[float] = []
    real_load = njt_static.load_njt_static

    async def counting_load(*args, **kwargs):
        njt_load_calls.append(time.monotonic())
        return await real_load(*args, **kwargs)

    saved.append((njt_static, "load_njt_static", real_load))
    njt_static.load_njt_static = counting_load

    # THE CLOCK: the wall clock plus an offset this script sets. Every wall-clock read in
    # the app (the refresh, the gates' "today", the trains poll's decode time) moves with
    # it; asyncio's own clock and the token cache's are monotonic and do not.
    real_time = time.time
    offset = [ny("20260901", 15) - real_time()]
    saved.append((time, "time", real_time))
    time.time = lambda: real_time() + offset[0]

    def set_clock(at: float) -> None:
        offset[0] = at - real_time()

    result: dict = {"ticks": []}
    app = main.app
    try:
        async with main.lifespan(app):
            worker = app.state.static_refresh
            record = worker.njt

            def held():
                return static_refresh.njt_generation(app.state)

            await wait_for(lambda: held() is not None, timeout_s=20)
            result["cold_start"] = {
                "content": held().identity.content,
                "trigger": record.last_check_trigger,
                "loads": len(njt_load_calls),
                "get_token": fake.counts["getToken"],
            }
            await wait_for(lambda: app.state.njt_trip_update_body is not None, timeout_s=10)

            async def tick(label: str, serve: str, at: float, *, tu: bytes | None = None) -> dict:
                fake.gtfs = publications[serve]
                if tu is not None:
                    fake.tu = tu
                before_sha = held().identity.sha256
                before_checked = record.last_checked_at
                due_before = record.next_check_at
                # TIME PASSES, it does not jump: the clock is set two seconds short of the
                # tick and held there until the trains poll has decoded a body at that
                # time, so the check judges on a body as fresh as a running process's,
                # where a body decoded before a jump of hours is past OBS_MAX_S and neither
                # decode could judge (the fourth ruling's no-usable-body hold).
                #
                # THE BODY NOW SERVED, and not only one decoded late enough: a poll already in
                # flight when the trains moved decodes the old one after the clock is set, and
                # the check then held E back for trains that had left (once in seven runs of
                # the harness on Claude's machine, 2026-12-25; at every run with the answer
                # held 0.2 s). And the clock HELD, set again at each look, so that NJ Transit's
                # timer does not come due on the old body while the trains are waited for,
                # however slow the machine. (The new body can start its check before then: a
                # MISS run asks for one at once, which judges by that same body.)
                def decoded_now() -> bool:
                    set_clock(at - 2)
                    body = app.state.njt_trip_update_body
                    return body is not None and body.decoded_at >= at - 2 and body.raw == fake.tu

                if not await wait_for(decoded_now, timeout_s=20):
                    print(f"  {label}: 20 s, and the trains served now were not decoded")
                set_clock(at)
                worker.poke()
                ran = await wait_for(lambda: record.last_checked_at != before_checked, timeout_s=20)
                row = {
                    "label": label,
                    "served": serve,
                    "ran": ran,
                    "clock": at,
                    "due_before": due_before,
                    "trigger": record.last_check_trigger,
                    "outcome": record.last_check,
                    "error": record.last_refresh_error,
                    "checked_at": record.last_checked_at,
                    "held_back_since": record.held_back_since,
                    "held_back_content": record.held_back_content,
                    "interlock_counts": record.interlock_counts,
                    "consecutive_failures": record.consecutive_failures,
                    "sha_before": before_sha,
                    "sha_after": held().identity.sha256,
                    "held_content": held().identity.content,
                    "loads": len(njt_load_calls),
                    "get_token": fake.counts["getToken"],
                    "get_gtfs": fake.counts["getGTFS"],
                }
                result["ticks"].append(row)
                return row

            # B replaces A at the timer's tick: 6 h after the cold start's assignment.
            await tick("B at the timer", "B", record.next_check_at + 1)
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://f07"
            ) as client:
                # C, refused by the geometry gate: B keeps serving, lines and all.
                await tick("C at the timer", "C", record.next_check_at + 1)
                stops = await client.get("/api/njt-stops")
                routes = await client.get("/api/njt-routes")
                result["after_c"] = {
                    "stops_http": stops.status_code,
                    "station_38": next(s["name"] for s in stops.json() if s["id"] == "38"),
                    "routes": len(routes.json()),
                }
                # B again, unchanged, at each tick until B's last service day is behind.
                while record.next_check_at < ny("20260903", 0):
                    await tick("B again", "B", record.next_check_at + 1)
                # The clock crosses B's last service day, 20260902: a check at once.
                await tick("D at the crossing", "D", ny("20260903", 0, 0, 1))
                # E, whose trip ids the trains do not carry, held back while they join D.
                await tick("E at the timer", "E", record.next_check_at + 1)
                await tick("E at the rung", "E", record.next_check_at + 1)
                # The trains move onto E's ids: the next check promotes E.
                await tick(
                    "E at the next rung, the trains on it",
                    "E",
                    record.next_check_at + 1,
                    tu=rekeyed_capture("E"),
                )
                status = (await client.get("/api/status")).json()
                result["status_njt"] = status["static_archives"].get("njt")
                result["python_version"] = status.get("python_version")
            result["njt_task_done"] = app.state.njt_static_task.done()
            result["worker_alive"] = not app.state.static_refresh_task.done()
            result["poll_njt"] = fake.counts["getTripUpdates"]
            result["content"] = content
            result["five_asked"] = [one for asked in publishers.asked.values() for one in asked]
    finally:
        for listening in (server, five_server):
            listening.close()
            await listening.wait_closed()
        undo(saved)
    return result


# ---------------------------------------------------------------------------
# Part D: the five public archives' arms, the refresh in a running process
# ---------------------------------------------------------------------------

# Where a rider meets each archive's stations: the endpoint, and the system it answers for
# where it answers for two.
STATIONS_OF = {
    "subway": ("/api/subway-stops", None),
    "railroad_LIRR": ("/api/railroad-stops", "LIRR"),
    "railroad_MNR": ("/api/railroad-stops", "MNR"),
    "path": ("/api/path-stops", None),
    "ferry": ("/api/ferry-stops", None),
}
# C's bad table, one its always-gate wants rows of: where the subway's complexes come from,
# and the other four's route names.
EMPTIED_IN_C = dict.fromkeys(FIVE, "routes.txt") | {"subway": "transfers.txt"}
REFUSED_WITH = dict.fromkeys(FIVE, "invalid archive: routes.txt yielded no usable routes") | {
    "subway": "invalid archive: transfers.txt yielded no usable cross-stop transfers"
}
START = ("20260901", 20, 33)  # New York; B's last service day, and why 20:33: see part_d
B_THROUGH = "20260901"


def public_members(archive: str, letter: str, through: str) -> dict[str, str]:
    """One small publication all five loaders read: two stations with a platform each, one
    trip between them on route A along its shape, and a service running daily to `through`.
    Every station is named after the archive and the publication, so what serves says which."""
    name = f"{archive} {letter}"
    return {
        "stops.txt": (
            "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station\n"
            f"1,{name},40.70,-74.00,1,\n"
            f"1N,{name},40.70,-74.00,,1\n"
            f"2,{name} terminal,40.74,-73.97,1,\n"
            f"2N,{name} terminal,40.74,-73.97,,2\n"
        ),
        "routes.txt": (
            "route_id,route_short_name,route_long_name,route_color,route_text_color\n"
            "A,A,Route A,0039A6,FFFFFF\n"
        ),
        "trips.txt": (
            "route_id,service_id,trip_id,trip_headsign,direction_id,shape_id\n"
            f"A,daily,t1,{name} terminal,0,A..N01R\n"
        ),
        "stop_times.txt": "trip_id,stop_id,stop_sequence\nt1,1N,1\nt1,2N,2\n",
        "shapes.txt": (
            "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon\n"
            "A..N01R,1,40.70,-74.00\nA..N01R,2,40.74,-73.97\n"
        ),
        "transfers.txt": "from_stop_id,to_stop_id,transfer_type\n1,2,2\n",
        "calendar.txt": (
            "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,"
            f"start_date,end_date\ndaily,1,1,1,1,1,1,1,20260801,{through}\n"
        ),
    }


def public_publications(archive: str) -> dict[str, bytes]:
    """A, B, C and D of one archive (the docstring's Part D)."""
    c = public_members(archive, "C", "20261231")
    emptied = EMPTIED_IN_C[archive]
    c[emptied] = c[emptied].split("\n", 1)[0] + "\n"
    members = {
        "A": public_members(archive, "A", "20261231"),
        "B": public_members(archive, "B", B_THROUGH),
        "C": c,
        "D": public_members(archive, "D", "20261231"),
    }
    return {
        letter: zip_bytes({name: text.encode() for name, text in tables.items()})
        for letter, tables in members.items()
    }


async def part_d() -> dict:
    """Each of the five through A, B, C and D in one run of one process: five ticks, each an
    instant at which every one of the five is due and is checked once.

    THE START IS PICKED SO THAT B'S CROSSING FALLS BETWEEN TWO TIMER TICKS WHATEVER THE JITTER
    (0.9 to 1.1 of the hour, left as production draws it): from 20:33 the third tick comes
    between 23:15 and 23:51 and the timer's next no earlier than 00:09, so at midnight, when
    B's last service day is over, no timer check is due. Six hours is never reached, so NJ
    Transit's stand-in is never checked here."""
    counts: Counter = Counter()
    saved = install_stubs(counts, stub_njt=True, stub_five=False)
    pollers.POLL_INTERVAL_S = 0.05
    static_shared.reset_archive_status()
    publications = {archive: public_publications(archive) for archive in FIVE}
    publishers = FakePublishers()

    def offer(letter: str) -> None:
        for archive in FIVE:
            publishers.serve(archive, publications[archive][letter], f'"{archive}-{letter}"')

    offer("A")
    server = await asyncio.start_server(publishers.handle, "127.0.0.1", 0)
    publishers.port = server.sockets[0].getsockname()[1]
    publishers.point_the_five_here(saved)

    # Part C's clock: the wall clock plus an offset this script sets.
    real_time = time.time
    offset = [ny(*START) - real_time()]
    saved.append((time, "time", real_time))
    time.time = lambda: real_time() + offset[0]

    result: dict = {"ticks": [], "publications": publications, "asked": publishers.asked}
    app = main.app
    try:
        async with main.lifespan(app):
            records = app.state.static_refresh.public
            result["cold"] = await wait_for(
                lambda: all(
                    record.last_check == static_refresh.PROMOTED for record in records.values()
                ),
                timeout_s=20,
            )
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://f07"
            ) as client:

                async def reading() -> dict[str, dict]:
                    """What each archive's entry says, and the name of the station it serves."""
                    entries = (await client.get("/api/status")).json()["static_archives"]
                    found = {}
                    for archive, (endpoint, system) in STATIONS_OF.items():
                        answer = await client.get(endpoint)
                        stations = answer.json() if answer.status_code == 200 else []
                        found[archive] = {
                            **(entries.get(archive) or {}),
                            "station": next(
                                (
                                    station["name"]
                                    for station in stations
                                    if station["id"] == "1"
                                    and (system is None or station["system"] == system)
                                ),
                                None,
                            ),
                        }
                    return found

                result["cold_reading"] = await reading()

                async def tick(label: str, serve: str, at: float) -> bool:
                    offer(serve)
                    before = {a: record.last_checked_at for a, record in records.items()}
                    due = {a: record.next_check_at for a, record in records.items()}
                    offset[0] = at - real_time()
                    app.state.static_refresh.poke()
                    ran = await wait_for(
                        lambda: all(r.last_checked_at != before[a] for a, r in records.items()),
                        timeout_s=10,
                    )
                    result["ticks"].append(
                        {
                            "label": label,
                            "served": serve,
                            "clock": at,
                            "due": due,
                            "ran": ran,
                            "archives": await reading(),
                        }
                    )
                    return ran

                def timer() -> float:
                    """The first instant at which every one of the five's timers has run out."""
                    return max(record.next_check_at for record in records.values()) + 1

                # A tick that checks nothing ends the part: no later one would say more.
                if result["cold"]:
                    _ = (
                        await tick("A again, at the timer", "A", timer())
                        and await tick("B at the timer", "B", timer())
                        and await tick("C at the timer", "C", timer())
                        and await tick("D at the crossing", "D", ny("20260902", 0, 0, 1))
                        and await tick("D again, at the timer", "D", timer())
                    )
            result["loads"] = dict(counts)
            result["worker_alive"] = not app.state.static_refresh_task.done()
            result["warmups_done"] = all(
                getattr(app.state, f"{name}_static_task").done()
                for name in ("subway", "railroad", "path", "ferry")
            )
    finally:
        server.close()
        await server.wait_closed()
        undo(saved)
    return result


# ---------------------------------------------------------------------------
# Part B: is there a periodic static refresh anywhere in production code?
# ---------------------------------------------------------------------------

LOADER_CALLS = (
    "load_subway_stops",
    "load_railroad_static",
    "load_path_static",
    "load_ferry_static",
    "load_njt_static",
    "ensure_index",
)


def production_sources() -> list[Path]:
    files = sorted(BACKEND.glob("*.py")) + sorted((BACKEND / "routes").glob("*.py"))
    files += sorted((BACKEND / "feeds").glob("*.py"))
    return files


def call_site_census(files: list[Path] | None = None) -> dict[str, list[str]]:
    """Every call site of a static loader in `files`, excluding its definition."""
    sites: dict[str, list[str]] = {name: [] for name in LOADER_CALLS}
    for path in files if files is not None else production_sources():
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.strip()
            if stripped.startswith(("#", '"', "'")) or stripped.startswith(("def ", "async def ")):
                continue
            for name in LOADER_CALLS:
                if re.search(rf"\b{name}\s*\(", line):
                    sites[name].append(f"{path.relative_to(REPO)}:{lineno}")
    return sites


def find_lines(pattern: str) -> list[str]:
    """Every production line matching `pattern`, as path:lineno, derived at run time
    so the line numbers in this report cannot go stale."""
    found: list[str] = []
    for path in production_sources():
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.strip().startswith(("#", "def ", "async def ")):
                continue
            if re.search(pattern, line):
                found.append(f"{path.relative_to(REPO)}:{lineno}")
    return found


def max_age_census() -> dict[str, int | None]:
    """Each static module's age limit in days, None where it has none."""
    ages: dict[str, int | None] = {}
    for module in (static_data, railroad_static, path_static, ferry_static, njt_static, bus_static):
        ages[module.__name__] = getattr(module, "MAX_AGE_DAYS", None)
    return ages


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

# The five archives' four warmups (the two railroads share one), as Part A counts them.
FIVE_LOADERS = ("subway_static", "railroad_static", "path_static", "ferry_static")
FIVE_TASKS = tuple(f"{name}_task" for name in FIVE_LOADERS)


def _short(value: str | None) -> str:
    return value[:12] if value else str(value)


def report_part_d(d: dict) -> None:
    """Part D's table and its checks. A tick that was never made leaves its checks failing by
    name, not a traceback: `at` answers {} for it."""
    ticks = {row["label"]: row for row in d["ticks"]}
    sizes = {a: {k: len(raw) for k, raw in found.items()} for a, found in d["publications"].items()}
    digests = {
        a: {k: hashlib.sha256(raw).hexdigest() for k, raw in found.items()}
        for a, found in d["publications"].items()
    }

    def at(label: str, archive: str) -> dict:
        return ticks.get(label, {}).get("archives", {}).get(archive, {})

    def said(entry: dict) -> tuple:
        """What an entry says the last check was and did, and which bytes and stations serve."""
        return (
            entry.get("last_check_trigger"),
            entry.get("last_check"),
            entry.get("last_check_body_bytes"),
            (entry.get("generation") or {}).get("sha256"),
            entry.get("station"),
        )

    def brief(entry: dict) -> str:
        trigger, outcome, body_bytes, sha256, station = said(entry)
        return f"{trigger} {outcome}, {body_bytes} bytes, serving {_short(sha256)} {station!r}"

    def each(label: str, holds: Callable[[str], bool], detail: Callable[[str], object]) -> None:
        """One check over the five, its detail each one's, or the ones it fails for."""
        failing = [archive for archive in FIVE if not holds(archive)]
        shown = {archive: detail(archive) for archive in failing or FIVE}
        check(label, not failing, ("FAILS FOR " if failing else "") + str(shown))

    print("  per tick (the clock moved by this script; every one of the five due and checked):")
    for row in d["ticks"]:
        clock = datetime.fromtimestamp(row["clock"], NYC_TZ).strftime("%Y-%m-%d %H:%M:%S")
        print(f"   - {row['label']}: served {row['served']}, clock {clock} Eastern")
        for archive, entry in row["archives"].items():
            print(f"       {archive:<14} {brief(entry)}")
            if entry.get("last_refresh_error"):
                print(f"       {'':<14} error={entry['last_refresh_error']!r}")
    print()
    print("  per archive, every check after the cold start's own download:")
    print(
        f"    {'archive':<15}{'checks':>6}{'304s':>6}{'body bytes':>12}{'promotions':>12}"
        f"{'refusals':>10}   the old record"
    )
    totals: dict[str, tuple] = {}
    for archive in FIVE:
        entries = [row["archives"][archive] for row in d["ticks"] if row["ran"]]
        outcomes = Counter(entry.get("last_check") for entry in entries)
        after_cold = d["asked"][archive][1:]
        totals[archive] = (
            len(after_cold),
            sum(one["status"] == "304 Not Modified" for one in after_cold),
            sum(one["bytes"] for one in after_cold),
            outcomes["promoted"],
            outcomes["refused"],
        )
        checks, not_modified, body_bytes, promotions, refusals = totals[archive]
        print(
            f"    {archive:<15}{checks:>6}{not_modified:>6}{body_bytes:>12}{promotions:>12}"
            f"{refusals:>10}   {OLD_RECORD}"
        )
    print()

    each(
        "each of the five's cold start downloaded A and serves it, with one plain GET",
        lambda a: (
            d["cold"]
            and said(d["cold_reading"][a])
            == ("cold-start", "promoted", None, digests[a]["A"], f"{a} A")
            and d["asked"][a][:1] == [{"carried": None, "status": "200 OK", "bytes": sizes[a]["A"]}]
        ),
        lambda a: d["cold_reading"][a].get("station"),
    )
    check(
        "every tick checked every one of the five",
        len(d["ticks"]) == 5 and all(row["ran"] for row in d["ticks"]),
        str({row["label"]: row["ran"] for row in d["ticks"]}),
    )
    each(
        "AFTER: an unchanged publication is a 304 at the timer's tick: `unchanged`, 0 body bytes",
        lambda a: (
            said(at("A again, at the timer", a))
            == ("timer", "unchanged", 0, digests[a]["A"], f"{a} A")
        ),
        lambda a: said(at("A again, at the timer", a))[:3],
    )
    each(
        "AFTER: B replaces A at a timer tick, with no restart, and the archive's own endpoint "
        "serves B's stations",
        lambda a: (
            said(at("B at the timer", a))
            == ("timer", "promoted", sizes[a]["B"], digests[a]["B"], f"{a} B")
        ),
        lambda a: brief(at("B at the timer", a)),
    )
    each(
        "AFTER: a bad replacement C is refused by its gate at the timer's tick, and B keeps "
        "serving",
        lambda a: (
            said(at("C at the timer", a))
            == ("timer", "refused", sizes[a]["C"], digests[a]["B"], f"{a} B")
            and at("C at the timer", a)["last_refresh_error"] == REFUSED_WITH[a]
            and at("C at the timer", a)["consecutive_failures"] == 1
        ),
        lambda a: (
            brief(at("C at the timer", a)),
            at("C at the timer", a).get("last_refresh_error"),
        ),
    )
    crossing = ticks.get("D at the crossing", {})
    held = {a: at("B at the timer", a).get("generation") or {} for a in FIVE}
    each(
        "AFTER: the clock crosses B's last service day and a check runs at once, `validity`, "
        "before the timer's next tick, and adopts D",
        lambda a: (
            held[a].get("service_through") == B_THROUGH
            and said(at("D at the crossing", a))
            == ("validity", "promoted", sizes[a]["D"], digests[a]["D"], f"{a} D")
            and at("D at the crossing", a)["last_checked_at"] < crossing["due"][a]
        ),
        lambda a: (
            f"{brief(at('D at the crossing', a))} at "
            f"{at('D at the crossing', a).get('last_checked_at')} against the tick at "
            f"{crossing.get('due', {}).get(a)}"
        ),
    )
    each(
        "AFTER: the tick after the crossing is the timer's again, and D unchanged, a 304",
        lambda a: (
            said(at("D again, at the timer", a))
            == ("timer", "unchanged", 0, digests[a]["D"], f"{a} D")
        ),
        lambda a: said(at("D again, at the timer", a))[:3],
    )
    each(
        "AFTER: each request carried the tag of the publication then serving, C's never, since C "
        "never served",
        lambda a: (
            [one["carried"] for one in d["asked"][a]]
            == [None, *(f'"{a}-{letter}"' for letter in ("A", "A", "B", "B", "D"))]
        ),
        lambda a: [one["carried"] for one in d["asked"][a]],
    )
    each(
        "AFTER: per archive 5 checks, 2 answered 304, the body bytes of B, C and D and no other, "
        "2 promotions and 1 refusal",
        lambda a: totals[a] == (5, 2, sizes[a]["B"] + sizes[a]["C"] + sizes[a]["D"], 2, 1),
        lambda a: totals[a],
    )
    check(
        "AFTER: with no restart: the four warmups returned, each loader ran once, at the cold "
        "start, and the worker is alive",
        d["warmups_done"]
        and d["worker_alive"]
        and all(d["loads"].get(name) == 1 for name in FIVE_LOADERS),
        str(d["loads"]),
    )
    check(
        "OPEN: across those hours the bus index was built once and nothing asked for it again",
        d["loads"].get("bus_index") == 1,
        str(d["loads"].get("bus_index")),
    )


def main_script() -> int:
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(_Collector())
    root.setLevel(logging.INFO)

    print("F07 verification: static schedules do not refresh after a successful warmup")
    print(f"repo:     {REPO}")
    print(f"data dir: {_TMP}  (temp; the repository's data/ is untouched)")
    print(f"BEFORE:   {BEFORE}")

    section("PART A: every background task the REAL lifespan starts, and whether it can run again")
    CAPTURED_LOGS.append("---- part A: the task census ----")
    a = asyncio.run(part_a())
    print(f"  tasks found on app.state: {len(a['task_names'])}")
    for name in a["task_names"]:
        if name in STATIC_TASKS:
            kind, state = "STATIC", "done (returned)" if a["static_done"].get(name) else "running"
        elif name == "static_refresh_task":
            kind, state = "REFRESH", "running" if a["refresh_alive"] else "done"
        else:
            kind, state = "REALTIME", "running" if a["poll_alive"].get(name) else "done"
        print(f"    {kind:<9}{name:<22} {state}")
    print()
    print(
        f"  poll cycles observed while the app ran: {a['poll_cycles']} feed, "
        f"{a['alert_cycles']} alerts"
    )
    print("  loader executions, at readiness -> after all those poll cycles:")
    for name in LOADER_COUNTERS:
        print(
            f"    {name:<18} {a['counts_at_ready'].get(name, 0)} -> "
            f"{a['counts_after_polling'][name]}"
        )
    print()
    check(
        "the lifespan starts 9 background tasks: the 8 it started before, and the refresh worker",
        sorted(a["task_names"]) == sorted([*STATIC_TASKS, *POLL_TASKS, "static_refresh_task"]),
        f"found {a['task_names']}",
    )
    check("all five static warmup groups reached ready", a["all_ready"])
    check(
        "OPEN: the bus index's task RETURNED, and nothing runs it again",
        a["static_done"].get("bus_index_task") is True,
        str(a["static_done"].get("bus_index_task")),
    )
    check(
        "the five archives' warmups returned too, as they always have: the cold start is their "
        "only load",
        all(a["static_done"].get(name) for name in FIVE_TASKS),
        str({name: a["static_done"].get(name) for name in FIVE_TASKS}),
    )
    check(
        "no static task ended in an exception",
        all(v == "None" for v in a["static_exceptions"].values()),
        str(a["static_exceptions"]),
    )
    check(
        "NJ Transit's warmup returned too, as it always has: the cold start is its only load",
        a["static_done"].get("njt_static_task") is True,
        str(a["static_done"].get("njt_static_task")),
    )
    check(
        "AFTER: the refresh worker is alive once every warmup is done",
        a["refresh_alive"] is True,
    )
    waits = a["next_check_in"]
    check(
        "AFTER: the worker holds a next check for each of the five, an hour from its cold start "
        "(0.9 to 1.1 of it, the jitter)",
        sorted(waits) == sorted(FIVE) and all(3240 <= wait <= 3960 for wait in waits.values()),
        str({archive: round(wait) for archive, wait in waits.items()}),
    )
    check(
        "both realtime poll tasks are still running",
        len(a["poll_alive"]) == 2 and all(a["poll_alive"].values()),
        str(a["poll_alive"]),
    )
    check(
        "the app really ran (40+ feed poll cycles)",
        a["poll_cycles"] >= 40,
        f"{a['poll_cycles']} cycles",
    )
    check(
        "OPEN: the bus index ran EXACTLY ONCE",
        a["counts_after_polling"]["bus_index"] == 1,
        str(a["counts_after_polling"]["bus_index"]),
    )
    check(
        "each of the five archives' loaders ran once too: a later generation is the refresh's to "
        "build, not a loader's",
        all(a["counts_after_polling"][n] == 1 for n in FIVE_LOADERS),
        str({n: a["counts_after_polling"][n] for n in FIVE_LOADERS}),
    )
    check("/api/status answered 200 the whole time", a["status_code"] == 200)

    section("PART B: the thresholds the loaders use, and where a load can run")
    ages = max_age_census()
    for module_name, days in ages.items():
        limit = "none" if days is None else f"{days} days = {days * 86400} seconds"
        print(f"    {module_name + '.MAX_AGE_DAYS':<34} = {limit}")
    print(f"    {'the timer, NJ Transit':<34} = {static_refresh.NJT_PERIOD_S:.0f} seconds")
    print(
        f"    {'the timer, each of the five':<34} = {static_refresh.PUBLIC_PERIOD_S:.0f} seconds, "
        "0.9 to 1.1 of it"
    )
    sites = call_site_census()
    print("  call sites of each static loader in the SERVED process (backend/*.py,")
    print("  backend/routes/, backend/feeds/; tests excluded):")
    for name, found in sites.items():
        print(f"    {name:<22} {len(found)} site(s): {', '.join(found) or 'none'}")
    refresh_sites = find_lines(r"njt_static\.build_njt_generation\b|njt_static\.refresh_gates\b")
    print("  AFTER, NJ Transit: where the running process builds a new generation:")
    for site in refresh_sites:
        print(f"    {site}")
    five_sites = find_lines(r"_(static|data)\.build_(subway|railroad|path|ferry)_generation\(")
    print("  AFTER, the five: where the running process builds a new generation of each:")
    for site in five_sites:
        print(f"    {site}")
    print()
    check(
        "OPEN: the bus index alone still uses the 30 day age policy; the five's and NJ Transit's "
        'went with their refresh ("Open at the build", item 65)',
        ages
        == {
            "static_data": None,
            "railroad_static": None,
            "path_static": None,
            "ferry_static": None,
            "njt_static": None,
            "bus_static": 30,
        },
        str(ages),
    )
    check(
        "OPEN: the bus index's loader has exactly ONE production call site",
        len(sites["ensure_index"]) == 1 and "main.py" in sites["ensure_index"][0],
        str(sites["ensure_index"]),
    )
    check(
        "each of the five archives' loaders has exactly ONE production call site, its warmup's",
        all(
            len(sites[name]) == 1 and "warmups.py" in sites[name][0]
            for name in LOADER_CALLS
            if name not in ("load_njt_static", "ensure_index")
        ),
        str({name: found for name, found in sites.items() if name != "ensure_index"}),
    )
    check(
        "AFTER: the refresh builds each of the five's generations in the served process "
        "(backend/public_archives.py, the entries static_refresh.check_public runs)",
        len(five_sites) == 4 and all("public_archives.py" in site for site in five_sites),
        str(five_sites),
    )
    check(
        "AFTER: the refresh builds NJ Transit generations in the served process "
        "(backend/static_refresh.py)",
        any("static_refresh.py" in site for site in refresh_sites),
        str(refresh_sites),
    )

    section("PART C: NJ Transit's arm, in a running process over 127.0.0.1")
    CAPTURED_LOGS.append("---- part C: the NJ Transit refresh ----")
    c = asyncio.run(part_c())
    cold = c["cold_start"]
    print(
        f"  cold start: generation {_short(cold['content'])}, trigger {cold['trigger']}, "
        f"loader runs {cold['loads']}, getToken POSTs {cold['get_token']}"
    )
    print()
    print("  per tick (the clock moved by this script; the trains poll every 0.05 s):")
    for row in c["ticks"]:
        clock = datetime.fromtimestamp(row["clock"], NYC_TZ).strftime("%Y-%m-%d %H:%M:%S")
        print(f"   - {row['label']}: served {row['served']}, clock {clock} Eastern")
        print(f"       trigger={row['trigger']} outcome={row['outcome']} error={row['error']!r}")
        print(
            f"       held_back_since={row['held_back_since']} "
            f"held_back_content={_short(row['held_back_content'])} "
            f"consecutive_failures={row['consecutive_failures']}"
        )
        print(f"       interlock_counts={row['interlock_counts']}")
        print(
            f"       sha256 {_short(row['sha_before'])} -> {_short(row['sha_after'])}, "
            f"loader runs {row['loads']}, getToken POSTs {row['get_token']}, "
            f"getGTFS POSTs {row['get_gtfs']}"
        )
    beside = Counter(one["status"] for one in c["five_asked"])
    print(
        f"  beside it the worker made the five's own checks: {sum(beside.values())} requests, "
        f"{dict(beside)}, {sum(one['bytes'] for one in c['five_asked'])} body bytes"
    )
    print()
    ticks = {row["label"]: row for row in c["ticks"]}
    content = c["content"]
    b, cc, d = ticks["B at the timer"], ticks["C at the timer"], ticks["D at the crossing"]
    e1, e2, e3 = (
        ticks["E at the timer"],
        ticks["E at the rung"],
        ticks["E at the next rung, the trains on it"],
    )
    check("every tick ran a check", all(row["ran"] for row in c["ticks"]))
    check(
        "AFTER: B replaces A at a timer tick, with no restart: the generation reads B's identity",
        (b["trigger"], b["outcome"], b["held_content"]) == ("timer", "promoted", content["B"])
        and b["sha_before"] != b["sha_after"],
        f"{b['trigger']} {b['outcome']} {_short(b['held_content'])}",
    )
    check(
        "AFTER: the trains judged B in step, and the interlock's counts say so",
        b["interlock_counts"] is not None
        and b["interlock_counts"]["candidate"]["joined"] == 86
        and b["interlock_counts"]["live"]["joined"] == 86,
        str(b["interlock_counts"]),
    )
    check(
        "AFTER: a bad replacement C is refused by the gate at the timer's tick, and B keeps "
        "serving, lines and all",
        (cc["trigger"], cc["outcome"]) == ("timer", "refused")
        and (cc["error"] or "").startswith("invalid archive: shapes.txt")
        and cc["held_content"] == content["B"]
        and c["after_c"] == {"stops_http": 200, "station_38": "B Station", "routes": 11},
        f"{cc['trigger']} {cc['outcome']} {cc['error']!r} {c['after_c']}",
    )
    check(
        "AFTER: C's refusal judged nothing, so its interlock_counts read null, not B's",
        cc["interlock_counts"] is None,
        str(cc["interlock_counts"]),
    )
    check(
        "AFTER: the clock crosses B's last service day and a check runs at once, `validity`, "
        "before the timer's next tick, and adopts D",
        (d["trigger"], d["outcome"], d["held_content"]) == ("validity", "promoted", content["D"])
        and d["checked_at"] < d["due_before"],
        f"{d['trigger']} {d['outcome']} at {d['checked_at']} against the tick at {d['due_before']}",
    )
    check(
        "AFTER: E, whose trip ids the trains do not carry while they join D in step, is held "
        "back with the design's words, D serving",
        (e1["outcome"], e1["error"], e1["held_content"])
        == ("held_back", "the trains are not on this publication yet", content["D"])
        and e1["interlock_counts"]["candidate"]["joined"] == 0,
        f"{e1['outcome']} {e1['error']!r} {e1['interlock_counts']}",
    )
    check(
        "AFTER: at each hold consecutive_failures reads 0, held_back_content E's content, and "
        "held_back_since the first hold's time",
        all(row["consecutive_failures"] == 0 for row in (e1, e2))
        and e1["held_back_content"] == e2["held_back_content"] == content["E"]
        and e1["held_back_since"] == e2["held_back_since"] == e1["checked_at"]
        and e2["outcome"] == "held_back",
        f"{e1['held_back_since']} {e2['held_back_since']}",
    )
    check(
        "AFTER: once the trains move onto E's ids, E is promoted and both fields read null",
        (e3["outcome"], e3["held_content"], e3["held_back_since"], e3["held_back_content"])
        == ("promoted", content["E"], None, None),
        f"{e3['outcome']} {e3['held_back_since']} {e3['held_back_content']}",
    )
    check(
        "AFTER: the fake answered one getToken POST across every tick, the cold start's (the "
        "refresh's own budget, case by case, is A06b's: this clock never ages the token)",
        cold["get_token"] == 1 and all(row["get_token"] == 1 for row in c["ticks"]),
        str([row["get_token"] for row in c["ticks"]]),
    )
    check(
        "AFTER: the NJ Transit loader ran once, at the cold start; every later generation came "
        "from the refresh",
        cold["loads"] == 1 and all(row["loads"] == 1 for row in c["ticks"]),
        str([row["loads"] for row in c["ticks"]]),
    )
    check(
        "the warmup task returned, the refresh worker is alive, and the trains polled throughout",
        c["njt_task_done"] and c["worker_alive"] and c["poll_njt"] > len(c["ticks"]),
        f"{c['njt_task_done']} {c['worker_alive']} {c['poll_njt']} polls",
    )
    status = c["status_njt"] or {}
    check(
        "AFTER: /api/status names the generation, its last check and the next (F07's remedy)",
        (status.get("generation") or {}).get("content") == content["E"]
        and status.get("last_check") == "promoted"
        and status.get("next_check_at") is not None
        and (status.get("generation") or {}).get("service_through") == "20270501",
        str({k: status.get(k) for k in ("last_check", "last_check_trigger", "next_check_at")}),
    )

    section("PART D: the five public archives' arms, in a running process over 127.0.0.1")
    CAPTURED_LOGS.append("---- part D: the five's refresh ----")
    report_part_d(asyncio.run(part_d()))

    section("Everything production code logged during this run (INFO and above)")
    for line in CAPTURED_LOGS or ["(nothing logged)"]:
        print(f"    {line}")
    ready_lines = [line for line in CAPTURED_LOGS if line.endswith("_static_status ready")]
    print()
    check(
        "each static group logged 'ready' exactly once per lifespan run and never again",
        len(ready_lines) == 15,
        f"{len(ready_lines)} ready lines across the three lifespan runs (expected 5 + 5 + 5)",
    )

    section("VERDICT")
    if FAILURES:
        print(f"  {len(FAILURES)} check(s) FAILED; reality has changed under the record:")
        for item in FAILURES:
            print(f"    - {item}")
        print()
        print(
            "DISPOSITION: RECORDED AS PARTLY, BUT THE RECORD NO LONGER HOLDS: "
            f"{len(FAILURES)} check(s) failed, listed above."
        )
        return 1
    print(
        f"DISPOSITION: PARTLY ({FIVE_BRANCH})  THE FIVE ARCHIVES' ARMS FIXED: in one running "
        "process the subway, LIRR, Metro-North, PATH and the ferry were each checked 5 times "
        "after the cold start: an unchanged publication was a 304 of 0 body bytes, B replaced A "
        "at a timer tick and was served with no restart, a bad C was refused with B serving, and "
        f"crossing B's last service day adopted D at once, where the record had each {OLD_RECORD}. "
        f"NJ TRANSIT ARM FIXED ({NJT_BRANCH}): in a running process B "
        "replaced A at a timer tick, a bad C was refused with B serving, crossing B's last "
        "service day adopted D at once, and E was held back until the trains were on it, "
        "with 0 getToken POSTs from the refresh and the loader run once. "
        "THE BUS INDEX OPEN until Step 4d: its task returns and its loader runs once. "
        f"BEFORE: {BEFORE}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main_script())
