"""NJ Transit's generation, its swap and its refresh (Release 2, Step 1; the design's 6.1).

What these pin, by the design's numbers:
  - the builder is pure and runs off the serving loop, and a builder that raises assigns
    nothing (3.1; verify_m4a.py parts D and F);
  - a poll held at its await across a swap names its rows from its own generation, and a
    swap starts no second NJ Transit poll (3.1; verify_m4a.py part E; mutations 2 and 8);
  - one check at a time, and none builds before the cold start settles (Q25);
  - the interlock (Q21) and the three fields it writes, through all four rulings;
  - ruling O (Claude's sixth pass on PR #165): Q21's bound counts from the first of an
    unbroken run of holds no decode could judge, so a hold the interlock judged is not
    promoted by the first stale or thin body a period on, and /api/status serves that
    instant as held_unjudged_since;
  - Q12 (a), Q13 and the rulings' items 13 and 14: what a refresh refuses that a cold start
    promotes;
  - the borrow-only token path (3.4; Q2, Q18; 5.1 item 25);
  - the rulings on "Open at the build": the timer from a check's end (item 1),
    last_checked_at at the end (item 2), the body's age at the interlock (item 4), the
    checks that reach no content (items 5 and 12), and the interpreter's version (item 12).

HERMETIC: no socket is opened (the borrowed post goes through an injected transport), no
credential is read (configure_njt fabricates them where a loader needs them), and every
clock is injected. Expectations are literals or are computed by the code each test is NOT
about (the decoder, zipfile itself), never by the module under test.
"""

from __future__ import annotations

import asyncio
import importlib.util
import io
import json
import math
import re
import socket
import sys
import time
import types
import warnings
import zipfile
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from google.transit import gtfs_realtime_pb2 as pb
from held_generations import hold

import main as app_module
import njt_auth
import njt_static
import pollers
import static_generations
import static_refresh
import static_shared
from conftest import configure_njt
from feeds import njt as njt_feed
from feeds.shared import NYC_TZ

pytestmark = pytest.mark.anyio

# The monitor, loaded from its file as its own tests load it, for the band it WARNs inside.
_CM_PATH = Path(__file__).resolve().parent.parent / "scripts" / "contract_monitor.py"
_spec = importlib.util.spec_from_file_location("contract_monitor_for_generation", _CM_PATH)
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)

FIXTURES = Path(__file__).parent / "fixtures"
GTFS = FIXTURES / "njt_gtfs"
TU = (FIXTURES / "njt_tu.pb").read_bytes()
# The capture's own instant: inside the fixture's span (20260818 to 20270501), and the
# clock the golden decode of it is taken at (njt_tu_expected.json).
TU_NOW = json.loads((FIXTURES / "njt_tu_expected.json").read_text(encoding="utf-8"))["now"]
PERIOD = 6 * 3600.0
MEMORY = {"vm_rss_kb": 300_000, "vm_hwm_kb": 310_000}


# ---------------------------------------------------------------------------
# Archives, generations and a world to check in
# ---------------------------------------------------------------------------


def members() -> dict[str, bytes]:
    """The committed fixture publication, member by member, as bytes."""
    return {path.name: path.read_bytes() for path in sorted(GTFS.glob("*.txt"))}


def archive(
    parts: dict[str, bytes] | None = None,
    *,
    duplicate: str | None = None,
    shared_header: str | None = None,
) -> bytes:
    """A deflated zip of `parts` (the fixture by default), every member dated alike so two
    builds of one member set are the same bytes.

    `duplicate` names a member written twice as TWO WHOLE ENTRIES, each with its own local
    header and data, the second last, as zipfile's lookup reads it: every interpreter reads
    both. `shared_header` names one whose two central-directory entries point at ONE local
    header (the same ZipInfo written twice, its offset moved to the second copy), which
    CPython 3.12.3's zipfile refuses to read as "Overlapped entries" and 3.12.13's reads
    (Claude's pass on PR #163, change 5)."""

    def entry(name: str) -> zipfile.ZipInfo:
        info = zipfile.ZipInfo(name, date_time=(2026, 9, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        return info

    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # zipfile warns on a duplicate name, which is the case
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, body in (parts or members()).items():
                info = entry(name)
                zf.writestr(info, body)
                if name == duplicate:
                    zf.writestr(entry(name), body)
                if name == shared_header:
                    zf.writestr(info, body)
    return buf.getvalue()


def renamed_trips(prefix: str = "R") -> dict[str, bytes]:
    """The fixture with every trip id replaced by one the capture's trains do not carry:
    a publication the trains are not on (the design's 6.1, the case mutation 11 needs)."""
    parts = members()
    for name in ("trips.txt", "stop_times.txt"):
        lines = parts[name].decode("utf-8").split("\r\n")
        out = [lines[0]] + [prefix + line if line else line for line in lines[1:]]
        parts[name] = "\r\n".join(out).encode("utf-8")
    return parts


def retitled(stop_id: str = "38", name: str = "A STATION RENAMED") -> dict[str, bytes]:
    """The fixture with one station's name changed: another publication (another content)
    whose trips the capture's trains are still on."""
    parts = members()
    lines = parts["stops.txt"].decode("utf-8").split("\r\n")
    header = lines[0].split(",")
    at, named = header.index("stop_id"), header.index("stop_name")
    out = [lines[0]]
    for line in lines[1:]:
        cells = line.split(",")
        if line and cells[at] == stop_id:
            cells[named] = f'"{name}"'
        out.append(",".join(cells))
    parts["stops.txt"] = "\r\n".join(out).encode("utf-8")
    return parts


def calendar_shifted(days: int) -> dict[str, bytes]:
    """The fixture with every calendar_dates day moved `days` later (m8_calendar_and_age.py)."""
    parts = members()
    lines = parts["calendar_dates.txt"].decode("utf-8").split("\r\n")
    out = [lines[0]]
    for line in lines[1:]:
        if not line:
            out.append(line)
            continue
        service, day, kind = line.split(",")
        moved = datetime.strptime(day, "%Y%m%d").toordinal() + days
        out.append(f"{service},{datetime.fromordinal(moved).strftime('%Y%m%d')},{kind}")
    parts["calendar_dates.txt"] = "\r\n".join(out).encode("utf-8")
    return parts


def only_day(day: str) -> dict[str, bytes]:
    """The fixture with a calendar whose only added day is `day` (v8_probe.py part A)."""
    parts = members()
    services = sorted(
        {line.split(",")[2] for line in parts["trips.txt"].decode().split("\r\n")[1:] if line}
    )
    rows = "".join(f"{service},{day},1\r\n" for service in services)
    parts["calendar_dates.txt"] = ("service_id,date,exception_type\r\n" + rows).encode()
    return parts


def build(tmp_path: Path, raw: bytes, name: str = "live.zip") -> njt_static.NjtGeneration:
    path = tmp_path / name
    path.write_bytes(raw)
    return njt_static.build_njt_generation(path, clock=lambda: 1.0)


def noon(day: str) -> float:
    """Noon in New York on a YYYYMMDD day: a check's clock for a calendar question."""
    return datetime.strptime(day, "%Y%m%d").replace(hour=12, tzinfo=NYC_TZ).timestamp()


def cut_body(raw: bytes, keep: int) -> bytes:
    """The capture with only its first `keep` trip updates that join the fixture, so the
    decodes check fewer than the floor (can_judge_schedule) and neither can judge."""
    feed = pb.FeedMessage.FromString(raw)
    trips = {line.split(",")[0] for line in members()["trips.txt"].decode().split("\r\n")[1:]}
    kept = [
        e for e in feed.entity if e.HasField("trip_update") and e.trip_update.trip.trip_id in trips
    ]
    del feed.entity[:]
    feed.entity.extend(kept[:keep])
    return feed.SerializeToString()


class Clock:
    """The wall clock a check reads, moved by the test alone."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def world(live: njt_static.NjtGeneration, **state) -> types.SimpleNamespace:
    """An app whose NJ Transit generation is `live`, its cold start settled."""
    values = {
        "static": {"njt": live},
        "njt_static_status": "ready",
        "njt_trip_update_body": None,
        **state,
    }
    app = types.SimpleNamespace(state=types.SimpleNamespace(**values))
    # The other five archives held, or the group `state` names in the state it names.
    hold(app.state, **{group: state.get(group, "ready") for group in static_generations.GROUPS})
    return app


def io_for(
    clock: Clock,
    *,
    body: bytes | Exception | None = None,
    borrowed: njt_auth.BorrowedToken | None = njt_auth.BorrowedToken("tok-1", 1),
    posts: list | None = None,
    during_fetch: float = 0.0,
) -> static_refresh.RefreshIO:
    """A check's I/O: `body` is what getGTFS answers (or raises), `during_fetch` the
    seconds the download takes on the clock, and every POST is appended to `posts`."""

    async def fetch(token):
        if posts is not None:
            posts.append(token)
        clock.advance(during_fetch)
        if isinstance(body, Exception):
            raise body
        return body

    async def no_sleep(_seconds):
        await asyncio.sleep(0)

    return static_refresh.RefreshIO(
        clock=clock,
        borrow=lambda: borrowed,
        fetch=fetch,
        memory=lambda: dict(MEMORY),
        rand=lambda: 0.5,  # the jitter's middle: each rung exactly as written
        sleep=no_sleep,
    )


def keep_body(app, raw: bytes, decoded_at: float) -> None:
    app.state.njt_trip_update_body = njt_feed.TripUpdateBody(raw, decoded_at)


def decode_counts(raw: bytes, generation: njt_static.NjtGeneration) -> dict[str, int]:
    """One decode's interlock entry, by the decoder, IdentityReport.counts() and, from Step 2,
    the witness's MISS count (feeds.njt.read_witnesses), by which the interlock judges."""
    *_, report = njt_feed.decode_njt_trip_updates(
        raw, generation.stops, generation.trips, TU_NOW, generation.lines
    )
    counts = report.counts()
    witness = njt_feed.read_witnesses(raw, generation.stops, generation.trips)
    return {
        **{key: counts[key] for key in ("joined", "checked", "number_mismatches")},
        "missed": witness.missed,
        "absent_stop_trips": witness.absent_stop_trips,
        "absent_stop_calls": witness.absent_stop_calls,
        "measured_pairs": witness.measured_pairs,
        "fast_pairs": witness.fast_pairs,
        "stop_past": njt_feed.stop_past_threshold(witness),
    }


@pytest.fixture
def live(tmp_path):
    return build(tmp_path, archive())


@pytest.fixture(autouse=True)
def _stage_beside_the_cache(tmp_path, monkeypatch):
    """A check writes its stage beside the cache file, and promotes over it: a temp one."""
    monkeypatch.setattr(njt_static, "NJT_STATIC_ZIP", tmp_path / "cache" / "gtfs_njt.zip")
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})


# ---------------------------------------------------------------------------
# The builder: pure, whole, off the loop (3.1)
# ---------------------------------------------------------------------------


def test_the_builder_writes_no_app_state_and_opens_no_socket(tmp_path, monkeypatch):
    """PURE: it reads the file at its path once and returns a generation, with every
    socket call refused and the app's state untouched."""

    def refused(*_args, **_kwargs):
        raise AssertionError("the builder opened a socket")

    for name in ("create_connection", "getaddrinfo"):
        monkeypatch.setattr(socket, name, refused)
    monkeypatch.setattr(socket.socket, "connect", refused)
    before = dict(app_module.app.state._state)

    generation = build(tmp_path, archive())

    assert dict(app_module.app.state._state) == before
    assert (len(generation.stops), len(generation.trips), len(generation.routes)) == (164, 131, 11)
    identity = generation.identity
    assert identity.content == static_shared.archive_content_digest(archive())
    assert (identity.service_from, identity.service_through) == ("20260818", "20270501")
    assert (identity.trailing_bytes, identity.promoted_at, identity.etag) == (0, None, None)


async def test_a_builder_that_raises_assigns_nothing(tmp_path, live, monkeypatch):
    """THE SWAP IS ONE REFERENCE (verify_m4a.py part F's instrument, 2.4.9). With a builder
    made to raise on a second build, nothing on app.state changes: the generation is the
    same object, every other attribute the same, and the check reads `refused`. Mutation 1
    (fields assigned one at a time) leaves new fields beside old ones and fails here."""

    def boom(*_args, **_kwargs):
        raise ValueError("verifier: injected")

    monkeypatch.setattr(njt_static, "build_njt_route_shapes", boom)
    app = world(live)
    keep_body(app, TU, TU_NOW)
    clock = Clock(TU_NOW + 60)
    before = dict(vars(app.state))
    before_static = dict(app.state.static)

    outcome = await static_refresh.check_njt(
        app, static_refresh.ArchiveRefresh(), "timer", io_for(clock, body=archive(retitled()))
    )

    assert outcome == "refused"
    assert app.state.static["njt"] is live
    assert {k: v for k, v in vars(app.state).items() if k != "static"} == {
        k: v for k, v in before.items() if k != "static"
    }
    assert app.state.static == before_static
    assert static_refresh.njt_static_status(app.state) == "ready"


def _heavy_members(copies: int) -> dict[str, bytes]:
    """The fixture with every trip and its calls written `copies` times under new ids, so
    a build takes long enough to time against a heartbeat (a09's arm 1d's precondition)."""
    parts = members()
    for name in ("trips.txt", "stop_times.txt"):
        lines = parts[name].decode("utf-8").split("\r\n")
        body = [line for line in lines[1:] if line]
        out = [lines[0]] + [f"C{n}x{line}" for n in range(copies) for line in body]
        parts[name] = ("\r\n".join(out) + "\r\n").encode("utf-8")
    return parts


async def _ticked(run) -> float:
    """The longest gap, in ms, a 1 ms heartbeat on the loop saw while `run` ran."""
    stamps: list[float] = []
    stop = asyncio.Event()

    async def ticker():
        # A STAMP AFTER THE STOP TOO, as a09's _ticker takes one: a stall at the very end of
        # `run` (the cold start's build is its load's last step) ends only when the ticker
        # next runs, and a ticker that left without stamping would never measure it.
        while True:
            stamps.append(time.perf_counter())
            if stop.is_set():
                return
            await asyncio.sleep(0.001)

    beat = asyncio.create_task(ticker())
    await asyncio.sleep(0.005)
    try:
        await run()
    finally:
        stop.set()
        await beat
    return max((b - a for a, b in zip(stamps, stamps[1:])), default=0.0) * 1000


# A BUILD OF AT LEAST 1.2 s ALONE, the size A09's arm was written against (Claude's pass on
# PR #163, change 6): a quarter of it, 300 ms, is several times a loaded machine's
# scheduling noise. At 322 ms alone the limit was 80.5 ms, and on a two-core Linux box under
# the suite's load the refresh path's longest gaps read 94, 116 and 99 ms in 2 of about 12
# runs, with the code unchanged (the flake list, docs/reviews/map-redesign-rounds.md).
BUILD_ALONE_MS = 1200.0


def _timed_heavy_build(stage: Path) -> tuple[bytes, float]:
    """(the archive, its build's shortest time alone in ms of three): the fixture's trips
    copied until one build alone takes at least BUILD_ALONE_MS on the machine running this.
    The count is read off a line through two single builds, 16 and 48 copies, aiming at a
    third over the floor; a count that still falls short is scaled up and timed again."""

    def alone(copies: int, times: int) -> tuple[bytes, float]:
        heavy = archive(_heavy_members(copies))
        stage.write_bytes(heavy)
        took = []
        for _ in range(times):
            started = time.perf_counter()
            njt_static.build_njt_generation(stage)
            took.append((time.perf_counter() - started) * 1000)
        return heavy, min(took)

    _, low = alone(16, 1)
    _, high = alone(48, 1)
    per_copy = max((high - low) / 32, 0.1)
    copies = max(16, math.ceil(48 + (BUILD_ALONE_MS * 4 / 3 - high) / per_copy))
    while True:
        heavy, s_ms = alone(copies, 3)
        if s_ms >= BUILD_ALONE_MS:
            return heavy, s_ms
        copies = math.ceil(copies * BUILD_ALONE_MS * 4 / 3 / s_ms)


@pytest.mark.parametrize("path", ["refresh", "cold start"])
async def test_a_build_runs_off_the_serving_loop(tmp_path, live, monkeypatch, path):
    """A09'S RULE (a09_unbounded_upstream.py:92-96, `max_gap_ms < s_ms / 4` at :1089): the
    shortest of three builds' longest heartbeat gaps is under a quarter of the same build
    timed alone, the quarter leaving room for a garbage collection on the worker thread.
    Inline, NJ Transit's build held the loop for 2,813.1 ms (verify_m4a.py part D). Through
    the refresh's check and through the cold start's load (mutation 4 at either)."""
    heavy, s_ms = _timed_heavy_build(tmp_path / "timed.zip")
    assert s_ms >= BUILD_ALONE_MS, f"precondition: a build long enough to time ({s_ms:.0f} ms)"

    configure_njt(monkeypatch)
    gaps = []
    for attempt in range(3):
        if path == "refresh":
            app = world(live)
            keep_body(app, TU, TU_NOW)

            async def run():
                await static_refresh.check_njt(
                    app,
                    static_refresh.ArchiveRefresh(),
                    "timer",
                    io_for(Clock(TU_NOW + 60), body=heavy),
                )
        else:
            cache = tmp_path / f"cold{attempt}" / "gtfs_njt.zip"
            cache.parent.mkdir()
            cache.write_bytes(heavy)
            monkeypatch.setattr(njt_static, "NJT_STATIC_ZIP", cache)

            async def run():
                assert await njt_static.load_njt_static(now=TU_NOW) is not None

        gaps.append(await _ticked(run))
        if gaps[-1] < s_ms / 4:
            # The rule is the SHORTEST of three: once one run is under the quarter the
            # verdict is reached, and the other runs would only spend time to repeat it.
            break
    assert min(gaps) < s_ms / 4, f"longest gaps {gaps} ms against {s_ms:.0f} ms alone"


# ---------------------------------------------------------------------------
# The reader rule and the live-state rule (3.1): a swap during a poll
# ---------------------------------------------------------------------------


def _renamed_stations(live: njt_static.NjtGeneration) -> njt_static.NjtGeneration:
    """Generation B: every station id of A naming another station (the names rotated one
    place), as 2026-11-03's renumbering made 101 of 172 ids do (ledger:610)."""
    ids = sorted(live.stops)
    names = [live.stops[i]["name"] for i in ids]
    stops = {i: {**live.stops[i], "name": names[(n + 1) % len(ids)]} for n, i in enumerate(ids)}
    return njt_static.NjtGeneration(
        identity=static_shared.ArchiveIdentity(**{**vars(live.identity), "content": "gen-b"}),
        stops=stops,
        station_routes=live.station_routes,
        routes=live.routes,
        trips=live.trips,
        lines=live.lines,
        stop_schedule=live.stop_schedule,
        calendar=live.calendar,
    )


@pytest.fixture
def njt_world(live, monkeypatch):
    """The real app holding generation A, with NJ Transit's poll fields fresh."""
    state = app_module.app.state
    for name, value in (
        ("static", {"njt": live}),
        ("njt_static_status", "ready"),
        ("njt_rows_generation", None),
        ("njt_trip_update_body", None),
        ("njt_arrivals", {}),
        ("njt_feed_health", None),
        ("njt_behind_run", None),
        # Step 2's two runs, which the trains poll writes on the real app's state unpatched:
        # an earlier test's poll can leave one standing, and a check reads them at its end
        # (read_evidence), so a promotion's or a failure's next_check_at would follow the
        # evidence's rungs or the timer by the order the tests ran in.
        ("njt_miss_run", None),
        ("njt_stop_run", None),
        ("poll_wake", asyncio.Event()),
        ("feed_cache", {name: app_module._fresh_entry() for name, _ in pollers.FEED_REFRESHERS}),
    ):
        monkeypatch.setattr(state, name, value, raising=False)
    _no_refresh_worker(monkeypatch, state)
    monkeypatch.setattr(app_module.time, "time", lambda: TU_NOW)
    return app_module.app


def _no_refresh_worker(monkeypatch, state) -> None:
    """njt_world's worker slot, emptied so that a test's own assignment is undone at teardown
    (the seventh review round's F8). monkeypatch.delattr records nothing for an attribute
    that is absent, so a RefreshWorker a test then assigned stayed on the real app.state for
    later tests; setattr to None records the absence and removes the slot on undo. Readers
    take None as no worker (getattr(state, "static_refresh", None))."""
    monkeypatch.setattr(state, "static_refresh", None, raising=False)


async def _boards(app) -> tuple[int, int, int]:
    """(boards served, served under a name that is not the rows' generation's, 404s) for
    every stop the poll wrote rows for (verify_m4a.py part E's count)."""
    transport = httpx.ASGITransport(app=app)
    rows_generation = app.state.njt_rows_generation
    served = wrong = missing = 0
    async with httpx.AsyncClient(transport=transport, base_url="http://swap") as client:
        for stop_id in app.state.njt_arrivals:
            response = await client.get(f"/api/njt-arrivals/{stop_id}")
            if response.status_code == 404:
                missing += 1
                continue
            served += 1
            if response.json()["stop_name"] != rows_generation.stops[stop_id]["name"]:
                wrong += 1
    return served, wrong, missing


async def test_a_poll_held_across_a_swap_names_its_rows_from_its_own_generation(
    njt_world, live, monkeypatch
):
    """THE MEASURED MIX, AT ZERO (3.1; verify_m4a.py part E, where 100 of 144 boards named
    another station and 20 of 164 keys answered 404). The real _refresh_njt over the real
    decoder, held at its POST while generation B is assigned: its rows are A's, named from
    A, every key answers. Mutation 2 (the poll reading the generation again after its await)
    names A's rows with B's stations and fails here."""
    waiting, release = asyncio.Event(), asyncio.Event()

    async def held_post(url, form=None, **_kwargs):
        assert url == njt_feed.NJT_TU_URL
        waiting.set()
        await release.wait()
        return TU

    monkeypatch.setattr(njt_auth, "njt_post", held_post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)
    poll = asyncio.create_task(pollers._refresh_njt(njt_world, None))
    await waiting.wait()
    swapped = static_refresh.assign_njt(njt_world, _renamed_stations(live), now=TU_NOW)
    release.set()
    await poll

    assert njt_world.state.njt_rows_generation is live
    served, wrong, missing = await _boards(njt_world)
    assert (served, wrong, missing) == (len(njt_world.state.njt_arrivals), 0, 0)
    assert served == 164
    # NOT VACUOUS: under B's names those same rows would be wrong on most boards.
    assert (
        sum(swapped.stops[k]["name"] != live.stops[k]["name"] for k in njt_world.state.njt_arrivals)
        == 164
    )


def _renumbered(parts: dict[str, bytes], old: str, new: str) -> dict[str, bytes]:
    """A schedule with stop id `old` renumbered `new` in stops.txt and stop_times.txt alike:
    every train it schedules joins as before, and a body still calling at `old` calls at a
    stop id it lacks."""
    parts = dict(parts)
    stops = parts["stops.txt"].decode("utf-8").split("\r\n")
    parts["stops.txt"] = "\r\n".join(
        new + line[len(old) :] if line.startswith(old + ",") else line for line in stops
    ).encode("utf-8")
    calls = parts["stop_times.txt"].decode("utf-8").split("\r\n")
    out = []
    for line in calls:
        cells = line.split(",")
        if len(cells) > 3 and cells[3] == old:
            cells[3] = new
        out.append(",".join(cells))
    parts["stop_times.txt"] = "\r\n".join(out).encode("utf-8")
    return parts


def _hoboken_renumbered() -> dict[str, bytes]:
    """The committed schedule with Hoboken's stop id 63 renumbered 9063 (the fifth outside
    review's first finding)."""
    return _renumbered(members(), "63", "9063")


def _calling_at_9063(raw: bytes) -> bytes:
    """The committed capture with its calls at 63 made calls at 9063: the trains on the
    renumbered publication."""
    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    for entity in feed.entity:
        for stu in entity.trip_update.stop_time_update:
            if stu.stop_id == "63":
                stu.stop_id = "9063"
    return feed.SerializeToString()


async def _hoboken_board(app, stop_id: str) -> int:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://board") as client:
        response = await client.get(f"/api/njt-arrivals/{stop_id}")
    assert response.status_code == 200, response.text
    return len(response.json()["arrivals"])


def _trains_poll_serves(monkeypatch, body: bytes = TU) -> None:
    """The trains poll's POST answered with `body`, through the real fetch and decode, so a
    test reads the boards a real poll writes."""

    async def post(url, form=None, **_kwargs):
        assert url == njt_feed.NJT_TU_URL
        return body

    monkeypatch.setattr(njt_auth, "njt_post", post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)


# One decode's interlock entry on the committed capture, by the schedule it reads. In step:
# the committed schedule, as Claude reproduced it at b2b4222 (86 joined, 86 checked, 0
# mismatches, 0 missed, 0 calls at an absent stop id, 8 fast pairs of 1,130). Short: the
# committed schedule lacking Hoboken's 63 (36 calls at it) or New York Penn's 109 (42), each
# renumbered, the trains still calling at the old id.
_IN_STEP = {
    "joined": 86,
    "checked": 86,
    "number_mismatches": 0,
    "missed": 0,
    "absent_stop_trips": 0,
    "absent_stop_calls": 0,
    "measured_pairs": 1130,
    "fast_pairs": 8,
    "stop_past": False,
}
_HOBOKEN_SHORT = {
    "joined": 86,
    "checked": 86,
    "number_mismatches": 0,
    "missed": 0,
    "absent_stop_trips": 36,
    "absent_stop_calls": 36,
    "measured_pairs": 1094,
    "fast_pairs": 8,
    "stop_past": True,
}
_PENN_SHORT = {
    "joined": 86,
    "checked": 86,
    "number_mismatches": 0,
    "missed": 0,
    "absent_stop_trips": 42,
    "absent_stop_calls": 42,
    "measured_pairs": 1090,
    "fast_pairs": 8,
    "stop_past": True,
}


async def test_a_publication_one_stop_short_is_held_and_hobokens_board_keeps_its_trains(
    njt_world, live, monkeypatch
):
    """The fifth outside review's first finding, through the real poll, the real check and the
    real board, held now by ruling N's comparison of counts (Claude's sixth pass on PR #165)
    where ruling M held it by a comparison of verdicts. Hoboken renumbered 63 to 9063 in a
    candidate, the trains still calling at 63: the candidate joins, checks and misses as the
    live generation does, so before the stop arm the check promoted it and Hoboken's board
    went from 6 arrivals to none. Now the check ends held_back because the candidate leaves 36
    calls at a stop id it lacks beside the live side's 0, static_archives.njt serves both
    sides' counts so the operator can read why, and the board still serves Hoboken's 6. A body
    calling at 9063 promotes it at the next check: there the live side leaves the 36 calls."""
    posted = {"body": TU}

    async def post(url, form=None, **_kwargs):
        assert url == njt_feed.NJT_TU_URL
        return posted["body"]

    monkeypatch.setattr(njt_auth, "njt_post", post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)
    await pollers._refresh_njt(njt_world, None)
    assert await _hoboken_board(njt_world, "63") == 6

    # The worker's own record, so /api/status serves the check below (njt_archive_entry reads
    # static_refresh.njt). Assigned, not patched: njt_world removed it with monkeypatch, which
    # puts it back at teardown (the pin of PR #130).
    worker = static_refresh.RefreshWorker(njt_world, io_for(Clock(TU_NOW)))
    njt_world.state.static_refresh = worker
    record = worker.njt
    candidate = archive(_hoboken_renumbered())
    io = io_for(Clock(TU_NOW + 60), body=candidate)
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert record.last_refresh_error == "the trains are not on this publication yet"
    # AS /api/status SERVES IT (the sixth review round's F5): its response model drops a key
    # it does not declare, so the record's reason for the hold is pinned where the operator
    # reads it: on each side the calls at absent stop ids ruling N compares, and beside them
    # the stop witness's other counts and its verdict, which the stop run reads.
    transport = httpx.ASGITransport(app=njt_world)
    async with httpx.AsyncClient(transport=transport, base_url="http://status") as client:
        served = (await client.get("/api/status")).json()["static_archives"]["njt"]
    assert served["interlock_counts"] == record.interlock_counts
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        },
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 36,
            "absent_stop_calls": 36,
            "measured_pairs": 1094,
            "fast_pairs": 8,
            "stop_past": True,
        },
    }
    await pollers._refresh_njt(njt_world, None)
    assert await _hoboken_board(njt_world, "63") == 6, "the board as it was after the hold"

    posted["body"] = _calling_at_9063(TU)
    await pollers._refresh_njt(njt_world, None)
    io = io_for(Clock(TU_NOW + 120), body=candidate)
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert njt_world.state.static["njt"] is not live
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 36,
            "absent_stop_calls": 36,
            "measured_pairs": 1094,
            "fast_pairs": 8,
            "stop_past": True,
        },
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        },
    }


async def test_a_live_generation_one_stop_short_too_does_not_hold_a_candidate_back(
    njt_world, live, tmp_path, monkeypatch
):
    """EQUAL GAPS PROMOTED, ruling N's first named trade (Claude's sixth pass on PR #165): the
    live generation lacks Hoboken's 63 as well (renumbered 8063), so on the one body each side
    leaves the same 36 calls at a stop id it lacks. The stop arm holds a candidate back only
    where it leaves more than the live side, so a gap both schedules share holds nothing and
    the candidate is promoted: it is no worse for riders than what is serving."""
    parts = _hoboken_renumbered()
    for name in ("stops.txt", "stop_times.txt"):
        parts[name] = parts[name].replace(b"9063", b"8063")
    short_live = build(tmp_path, archive(parts), "short.zip")
    # Assigned, not patched: njt_world has patched it once, and a second patch of app.state
    # breaks the first one's undo (the pin of PR #130).
    njt_world.state.static = {"njt": short_live}
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(_hoboken_renumbered()))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _HOBOKEN_SHORT,
        "candidate": _HOBOKEN_SHORT,
    }


def _train_numbers_moved(parts: dict[str, bytes]) -> dict[str, bytes]:
    """Every train number in trips.txt (trip_short_name and block_id) one higher: a schedule
    behind by its numbers, every train it joins contradicted by the feed's."""
    rows = parts["trips.txt"].decode("utf-8").split("\r\n")
    out = [rows[0]]
    for line in rows[1:]:
        cells = line.split(",")
        if len(cells) > 6 and cells[4].isdigit():
            cells[4] = str(int(cells[4]) + 1)
            cells[6] = cells[4]
        out.append(",".join(cells))
    return {**parts, "trips.txt": "\r\n".join(out).encode("utf-8")}


async def test_a_live_generation_behind_does_not_hold_back_a_candidate_one_stop_short(
    njt_world, tmp_path
):
    """The precedence, Step 1's, which ruling N keeps (Claude's sixth pass on PR #165), through
    the real check: the stop arm compares calls only beside a live side in step, and a live
    generation behind by its numbers is protected from nothing, so a candidate that cures it
    is promoted though it leaves 36 calls at a stop id it lacks beside the live side's 0
    (Hoboken 63 renumbered 9063). The stop run it opens keeps the code named."""
    behind_live = build(tmp_path, archive(_train_numbers_moved(members())), "behind.zip")
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    njt_world.state.static = {"njt": behind_live}
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(_hoboken_renumbered()))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert record.interlock_counts["live"] == {
        "joined": 86,
        "checked": 86,
        "number_mismatches": 86,
        "missed": 0,
        "absent_stop_trips": 0,
        "absent_stop_calls": 0,
        "measured_pairs": 1130,
        "fast_pairs": 8,
        "stop_past": False,
    }
    assert record.interlock_counts["candidate"] == {
        "joined": 86,
        "checked": 86,
        "number_mismatches": 0,
        "missed": 0,
        "absent_stop_trips": 36,
        "absent_stop_calls": 36,
        "measured_pairs": 1094,
        "fast_pairs": 8,
        "stop_past": True,
    }


async def test_a_candidate_short_by_more_calls_than_a_live_side_already_short_is_held(
    njt_world, tmp_path, monkeypatch
):
    """THE SIXTH REVIEW ROUND'S F1 AND THE SIXTH OUTSIDE REVIEW'S FIRST FINDING, closed by
    ruling N (Claude's sixth pass on PR #165), through the real poll, the real check and the
    real board. The live generation already lacks New York Penn's 109 (renumbered 7109: 42
    calls at a stop id it lacks), and the candidate lacks 109 and Hoboken's 63 (78 calls).
    Ruling M compared verdicts, both sides past, and promoted it, and Hoboken's board then
    answered 404. Ruling N compares the calls, 78 beside 42, and holds it, so Hoboken's board
    keeps its 6 trains through the next poll."""
    _trains_poll_serves(monkeypatch)
    penn_short = _renumbered(members(), "109", "7109")
    short_live = build(tmp_path, archive(penn_short), "short.zip")
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    njt_world.state.static = {"njt": short_live}
    await pollers._refresh_njt(njt_world, None)
    assert await _hoboken_board(njt_world, "63") == 6
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(_renumbered(penn_short, "63", "9063")))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert njt_world.state.static["njt"] is short_live
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _PENN_SHORT,
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 78,
            "absent_stop_calls": 78,
            "measured_pairs": 1054,
            "fast_pairs": 8,
            "stop_past": True,
        },
    }
    await pollers._refresh_njt(njt_world, None)
    assert await _hoboken_board(njt_world, "63") == 6, "the board as it was after the hold"


async def test_a_station_under_the_stop_threshold_is_held_by_its_four_calls(njt_world, live):
    """A STATION UNDER THE THRESHOLD (ruling N (b), Claude's sixth pass on PR #165, one of the
    four cases Claude reproduced at b2b4222): Hackettstown's stop 54 renumbered 9054 in the
    candidate, and four trains in the capture call at it. Four trips are under Q8's threshold
    of five, so ruling M's verdicts, neither side past, promoted it. Ruling N holds it, 4 calls
    beside 0: the same trip updates read under two schedules, so the 4 are the schedules'
    difference and not noise."""
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(_renumbered(members(), "54", "9054")))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 4,
            "absent_stop_calls": 4,
            "measured_pairs": 1126,
            "fast_pairs": 8,
            "stop_past": False,
        },
    }


async def test_a_second_station_lost_on_the_same_trains_is_held_by_its_calls(njt_world, tmp_path):
    """CALLS, NOT TRIPS (ruling N, Claude's sixth pass on PR #165: "candidate
    absent_stop_calls greater than live absent_stop_calls"). The live generation lacks New
    York Penn's 109, 42 calls on 42 trips; the candidate lacks Secaucus's 145 as well, and
    every train in the capture that calls at 145 calls at 109 too, so it leaves 73 calls on
    the same 42 trips. Counted by trips the two sides are equal and the candidate would pass;
    counted by calls, as the rule counts, it is held. No trip in the committed capture calls
    twice at one stop, so here the two counts part by two stations on one train."""
    penn_short = _renumbered(members(), "109", "7109")
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    njt_world.state.static = {"njt": build(tmp_path, archive(penn_short), "short.zip")}
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(_renumbered(penn_short, "145", "9145")))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _PENN_SHORT,
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 42,
            "absent_stop_calls": 73,
            "measured_pairs": 1059,
            "fast_pairs": 8,
            "stop_past": True,
        },
    }


def test_njt_worlds_worker_slot_is_undone_even_where_it_was_absent():
    """The seventh review round's F8: njt_world's worker slot must put back what was there,
    absence included, so a RefreshWorker a test assigns does not stay on the real app.state
    for the tests after it. monkeypatch.delattr records nothing for an absent attribute."""
    state = types.SimpleNamespace()
    patch = pytest.MonkeyPatch()
    _no_refresh_worker(patch, state)
    assert state.static_refresh is None
    state.static_refresh = "the worker a test assigned"
    patch.undo()
    assert not hasattr(state, "static_refresh")


async def test_a_live_side_short_by_more_calls_than_trips_is_read_by_its_calls(njt_world, tmp_path):
    """THE LIVE SIDE'S CALLS, NOT ITS TRIPS (the seventh review round's F3: every live side
    the suite built had as many calls at absent stop ids as trips, so a rule handed the live
    side's trips passed it). The live generation lacks Penn's 109 and Secaucus's 145: 42
    trips, 73 calls. The candidate lacks 145 and Hoboken's 63: fewer calls than the live
    side, so it is promoted by ruling N's count; read by the live side's trips (42) it would
    be held."""
    live_parts = _renumbered(_renumbered(members(), "109", "7109"), "145", "9145")
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    njt_world.state.static = {"njt": build(tmp_path, archive(live_parts), "short.zip")}
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    candidate = archive(_renumbered(_renumbered(members(), "145", "9145"), "63", "9063"))
    io = io_for(Clock(TU_NOW + 60), body=candidate)
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 42,
            "absent_stop_calls": 73,
            "measured_pairs": 1059,
            "fast_pairs": 8,
            "stop_past": True,
        },
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 67,
            "absent_stop_calls": 67,
            "measured_pairs": 1065,
            "fast_pairs": 8,
            "stop_past": True,
        },
    }


def _trips_renamed(parts: dict[str, bytes], trip_ids: set[str]) -> dict[str, bytes]:
    """A schedule with `trip_ids` renamed in trips.txt and stop_times.txt alike, so the trains
    that carry them join it no more."""
    parts = dict(parts)
    for name in ("trips.txt", "stop_times.txt"):
        lines = parts[name].decode("utf-8").split("\r\n")
        out = [lines[0]]
        for line in lines[1:]:
            first, _, rest = line.partition(",")
            out.append(f"R{first},{rest}" if first in trip_ids else line)
        parts[name] = "\r\n".join(out).encode("utf-8")
    return parts


async def test_a_live_side_that_cannot_judge_beside_a_candidate_that_can_is_no_bounded_hold(
    njt_world, tmp_path
):
    """NEITHER MEANS BOTH (the seventh review round's F6: ruling O hangs held_unjudged_since on
    `neither`, and nothing pinned that it needs both decodes unable to judge). A body of
    seven trains; the live generation lacks three of their trip ids, so it checks fewer than
    the floor and cannot judge, where the candidate, the committed schedule, can. Step 1's
    precedence promotes at once (a live side that cannot judge is protected from nothing): no
    hold, bounded or not, and nothing for held_unjudged_since to start."""
    body = cut_body(TU, 7)
    feed = pb.FeedMessage.FromString(body)
    three = {e.trip_update.trip.trip_id for e in list(feed.entity)[:3]}
    live_parts = _trips_renamed(members(), three)
    njt_world.state.static = {"njt": build(tmp_path, archive(live_parts), "thin.zip")}
    keep_body(njt_world, body, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(members()))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert (record.held_back_since, record.held_unjudged_since) == (None, None)
    sides = record.interlock_counts
    assert (sides["live"]["checked"], sides["candidate"]["checked"]) == (3, 6)


# A trip update that is not running, and a stop_time_update that is not a call: what the
# stop witness drops before it counts (WitnessCounts), named here from the bindings so the
# thinning below keeps exactly the calls the witness would count.
_NOT_RUNNING = frozenset({pb.TripDescriptor.CANCELED, pb.TripDescriptor.DELETED})
_NOT_A_CALL = frozenset(
    {pb.TripUpdate.StopTimeUpdate.SKIPPED, pb.TripUpdate.StopTimeUpdate.NO_DATA}
)


def _calls_kept_on(raw: bytes, stop_id: str, trains: int) -> bytes:
    """The capture with its calls at `stop_id` thinned to `trains` trips: the first that many
    running trip updates that make a call there keep it, and every other trip update loses its
    stop_time_updates there. Those trains are still on the stop, so a schedule that lacks it
    leaves `trains` calls at a stop id it lacks."""
    feed = pb.FeedMessage.FromString(raw)
    kept = 0
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        calls_there = tu.trip.schedule_relationship not in _NOT_RUNNING and any(
            stu.stop_id == stop_id and stu.schedule_relationship not in _NOT_A_CALL
            for stu in tu.stop_time_update
        )
        if calls_there and kept < trains:
            kept += 1
            continue
        others = [stu for stu in tu.stop_time_update if stu.stop_id != stop_id]
        del tu.stop_time_update[:]
        tu.stop_time_update.extend(others)
    return feed.SerializeToString()


async def test_a_stop_arm_hold_is_kept_when_the_calls_at_the_lost_stop_thin_to_four_and_one(
    njt_world, live
):
    """THE SIXTH OUTSIDE REVIEW'S REPLAY (ruling N (b), Claude's sixth pass on PR #165): ruling
    M let Hoboken's hold go at the ten-minute rung when the calls at 63 fell to four, the
    trains still on 63, because four trips are under Q8's threshold and its verdict then read
    not past. Ruling N compares the calls on each body, so the same candidate is still held at
    the ten-minute rung on a body where four trains call at 63 (4 beside 0) and at the next
    rung on one where one does (1 beside 0). The hold at one call is ruling N's third named
    trade, pinned so it can be contested: one call at a stop id only the live schedule has
    holds a candidate back for as long as the feed makes it."""
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    candidate = archive(_hoboken_renumbered())
    io = io_for(Clock(TU_NOW + 60), body=candidate)
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": _HOBOKEN_SHORT,
    }
    assert record.next_check_at == TU_NOW + 660, "the ten-minute rung"

    keep_body(njt_world, _calls_kept_on(TU, "63", 4), TU_NOW + 630)
    io = io_for(Clock(TU_NOW + 660), body=candidate)
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert record.held_back_since == TU_NOW + 60, "the same hold, kept"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1098,
            "fast_pairs": 8,
            "stop_past": False,
        },
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 4,
            "absent_stop_calls": 4,
            "measured_pairs": 1094,
            "fast_pairs": 8,
            "stop_past": False,
        },
    }
    assert record.next_check_at == TU_NOW + 1860, "the twenty-minute rung"

    keep_body(njt_world, _calls_kept_on(TU, "63", 1), TU_NOW + 1830)
    io = io_for(Clock(TU_NOW + 1860), body=candidate)
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert record.held_back_since == TU_NOW + 60, "the same hold, kept"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1095,
            "fast_pairs": 8,
            "stop_past": False,
        },
        "candidate": {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 1,
            "absent_stop_calls": 1,
            "measured_pairs": 1094,
            "fast_pairs": 8,
            "stop_past": False,
        },
    }


async def test_penn_restored_and_hoboken_lost_is_promoted_as_ruling_ns_named_trade(
    njt_world, tmp_path
):
    """RULING N'S FIRST NAMED TRADE, pinned so it can be contested (Claude's sixth pass on PR
    #165): the live generation lacks New York Penn's 109 (42 calls at a stop id it lacks), and
    the candidate restores it while losing Hoboken's 63 (36 calls). The candidate leaves fewer
    calls at absent stop ids than the live side, so the stop arm holds nothing and it is
    promoted, Hoboken's trains given up for Penn's: the rule compares how many calls each
    side leaves, not which stations. A comparison of the absent stop sets is owed to the stop
    identity's branch."""
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    njt_world.state.static = {
        "njt": build(tmp_path, archive(_renumbered(members(), "109", "7109")), "short.zip")
    }
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(_hoboken_renumbered()))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _PENN_SHORT,
        "candidate": _HOBOKEN_SHORT,
    }


# The sixth outside review's fast-pair case: train number (entity id) to how many of its
# last calls it keeps. Four are bound for New York Penn and keep Newark Penn (112), Secaucus
# (145) and New York Penn (109), about 8 and 7 km apart; 4168 is Princeton's shuttle, whose one
# pair, Princeton (131) to Princeton Junction (132), is about 4.1 km.
_FIVE_TRAINS = {"3270": 3, "3512": 3, "3864": 3, "3866": 3, "4168": 2}


def _five_trains_a_minute_apart(raw: bytes) -> bytes:
    """The capture cut to _FIVE_TRAINS, each cut to its last calls, every call's arrival and
    departure set together a minute after the call before, from five minutes past the
    capture's instant. At a minute a pair is above 250 km/h past about 4.17 km, so each
    train for New York Penn makes two fast pairs and the shuttle one slow one."""
    feed = pb.FeedMessage.FromString(raw)
    kept = [entity for entity in feed.entity if entity.id in _FIVE_TRAINS]
    del feed.entity[:]
    feed.entity.extend(kept)
    for entity in feed.entity:
        calls = entity.trip_update.stop_time_update
        del calls[: -_FIVE_TRAINS[entity.id]]
        for position, stu in enumerate(calls):
            stu.arrival.time = stu.departure.time = int(TU_NOW) + 300 + 60 * position
    return feed.SerializeToString()


async def test_a_repair_past_by_its_share_of_fast_pairs_alone_is_promoted(njt_world, tmp_path):
    """THE SIXTH OUTSIDE REVIEW'S FAST-PAIR CASE, rebuilt here on the committed capture
    (ruling N (b), Claude's sixth pass on PR #165): a hold by the share of fast pairs alone
    kept a valid repair out past 24 hours. The live generation lacks New York Penn's 109, and
    the candidate is the committed schedule, the repair. On a quiet body of five trains a
    minute apart the repair measures 9 pairs, 8 of them above 250 km/h, so its stop witness is
    past by the share alone (5 or more fast and a quarter or more of those measured); the live
    side drops its four calls at 109 before pairing, measures 5 with 4 fast, under the floor
    of 5, and is not past. Ruling M's comparison of verdicts held the repair here; ruling N
    compares the calls at absent stop ids, 0 beside 4, and promotes it. The share is the stop
    run's to read, not the interlock's."""
    body = _five_trains_a_minute_apart(TU)
    # NOT VACUOUS: the body is the one the docstring describes, call by call.
    assert [
        [stu.stop_id for stu in entity.trip_update.stop_time_update]
        for entity in pb.FeedMessage.FromString(body).entity
    ] == [["112", "145", "109"]] * 4 + [["131", "132"]]
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    njt_world.state.static = {
        "njt": build(tmp_path, archive(_renumbered(members(), "109", "7109")), "short.zip")
    }
    keep_body(njt_world, body, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive())
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert record.interlock_counts == {
        "trip_updates": 5,
        "live": {
            "joined": 5,
            "checked": 5,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 4,
            "absent_stop_calls": 4,
            "measured_pairs": 5,
            "fast_pairs": 4,
            "stop_past": False,
        },
        "candidate": {
            "joined": 5,
            "checked": 5,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 9,
            "fast_pairs": 8,
            "stop_past": True,
        },
    }


def _exchanged(parts: dict[str, bytes], one: str, other: str) -> dict[str, bytes]:
    """A schedule with stop ids `one` and `other` exchanged in stops.txt and stop_times.txt
    alike: every id the trains call at is still in it, each now naming the other station."""
    swap = {one: other, other: one}
    parts = dict(parts)
    for name, column in (("stops.txt", 0), ("stop_times.txt", 3)):
        out = []
        for line in parts[name].decode("utf-8").split("\r\n"):
            cells = line.split(",")
            if len(cells) > column and cells[column] in swap:
                cells[column] = swap[cells[column]]
            out.append(",".join(cells))
        parts[name] = "\r\n".join(out).encode("utf-8")
    return parts


async def _rows_off_their_trips_schedule(app, parts: dict[str, bytes]) -> tuple[int, int]:
    """(rows whose trip `parts` schedules but not at the board's stop, rows) on the served
    boards of Hoboken (63) and New York Penn (109): the measure the stop identity's branch
    owes, read by the test from stop_times.txt and the served boards alone."""
    scheduled: dict[str, set[str]] = {}
    for line in parts["stop_times.txt"].decode("utf-8").split("\r\n")[1:]:
        cells = line.split(",")
        if len(cells) > 3:
            scheduled.setdefault(cells[0], set()).add(cells[3])
    off = rows = 0
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://board") as client:
        for stop_id in ("63", "109"):
            response = await client.get(f"/api/njt-arrivals/{stop_id}")
            assert response.status_code == 200, response.text
            for row in response.json()["arrivals"]:
                rows += 1
                off += row["trip_id"] in scheduled and stop_id not in scheduled[row["trip_id"]]
    return off, rows


async def test_stations_whose_ids_are_exchanged_are_promoted_as_owed(njt_world, monkeypatch):
    """PINNED AS OWED, ruling N's fourth named trade (Claude's sixth pass on PR #165): the
    sixth outside review's third finding. Hoboken's 63 and New York Penn's 109 exchanged in
    the candidate: every id the trains call at is in it, so it leaves no call at an absent
    stop id (0 beside 0, and 8 fast pairs of 1,130 on both sides), nothing holds it, and it
    is promoted; after the next poll the board at 63 is named Penn Station New York and
    serves Hoboken's trains. The interlock's stop identity is owed to a branch of its own, and
    this is that branch's first test: whether each trip's calls are stops that trip is
    scheduled to make. On the boards of 63 and 109, 11 of 12 rows after the promotion beside
    0 before it (the twelfth a train no schedule has)."""
    _trains_poll_serves(monkeypatch)
    await pollers._refresh_njt(njt_world, None)
    committed = members()
    assert await _rows_off_their_trips_schedule(njt_world, committed) == (0, 12)
    exchanged = _exchanged(committed, "63", "109")
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(exchanged))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "promoted"
    assert record.interlock_counts == {"trip_updates": 112, "live": _IN_STEP, "candidate": _IN_STEP}
    await pollers._refresh_njt(njt_world, None)
    transport = httpx.ASGITransport(app=njt_world)
    async with httpx.AsyncClient(transport=transport, base_url="http://board") as client:
        board = (await client.get("/api/njt-arrivals/63")).json()
    assert (board["stop_name"], len(board["arrivals"])) == ("Penn Station New York", 6)
    assert await _rows_off_their_trips_schedule(njt_world, exchanged) == (11, 12)


# RULING R (Claude's eighth pass on PR #165, which withdrew ruling P): the stop arm is ruling
# N's comparison again, so one call more at a stop id the candidate lacks holds it whatever
# trains it restores or corrects. Stop 46 is the one stop of the committed capture that a
# single running trip calls at (2131345), so a candidate renumbering it leaves 1 call at a
# stop id it lacks; a live schedule with trip ids renamed misses those trains, and a
# candidate that carries them restores them.


def _first_running(count: int) -> set[str]:
    """The first `count` trip ids of the committed capture, in its order, of trains running,
    not ADDED and carried by the committed schedule: the trains a schedule that renamed them
    misses. There are 86, the committed schedule's `checked`."""
    scheduled = {
        line.partition(",")[0] for line in members()["trips.txt"].decode("utf-8").split("\r\n")
    }
    picked = [
        entity.trip_update.trip.trip_id
        for entity in pb.FeedMessage.FromString(TU).entity
        if entity.HasField("trip_update")
        and entity.trip_update.trip.schedule_relationship not in _NOT_RUNNING
        and entity.trip_update.trip.schedule_relationship != pb.TripDescriptor.ADDED
        and entity.trip_update.trip.trip_id in scheduled
    ]
    assert len(picked) == 86
    return set(picked[:count])


async def _checked_beside(njt_world, tmp_path, live_parts, candidate_parts, body=TU):
    """One timer check of `candidate_parts` beside a live generation built from `live_parts`,
    on `body`, the committed capture unless told otherwise: its outcome, the record it
    wrote, and whether the generation serving after it is still the live one."""
    beside = build(tmp_path, archive(live_parts), "beside.zip")
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    njt_world.state.static = {"njt": beside}
    keep_body(njt_world, body, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(candidate_parts))
    outcome = await static_refresh.check_njt(njt_world, record, "timer", io)
    return outcome, record, njt_world.state.static["njt"] is beside


# The candidate of the cases below that lose stop 46: the committed schedule with it
# renumbered 9046, beside which the one trip of the capture that calls there calls at an id
# the candidate lacks.
_STOP_46_SHORT = {
    "joined": 86,
    "checked": 86,
    "number_mismatches": 0,
    "missed": 0,
    "absent_stop_trips": 1,
    "absent_stop_calls": 1,
    "measured_pairs": 1129,
    "fast_pairs": 8,
    "stop_past": False,
}


@pytest.mark.parametrize(("restored", "live_checked"), [(1, 85), (4, 82), (8, 78)])
async def test_a_candidate_that_restores_trains_and_leaves_one_call_is_held(
    njt_world, tmp_path, restored, live_checked
):
    """RULING R (c), THE SEVENTH REVIEW ROUND'S F2 AS RULING N'S THIRD TRADE. The live
    schedule with the capture's first trip ids renamed misses those trains and leaves 0 calls
    at an absent stop id; the replacement misses none and leaves 1 call (stop 46). It is
    held, a judged hold with no bound (ruling O), for as long as the feed makes the call: a
    train restored is no row riders gain
    (test_four_trains_restored_or_corrected_change_no_row_riders_see) and the call lost is a
    board row (test_a_call_lost_is_a_board_row). The misses stay under the code's five, and 8
    under its tenth of 90, so nothing is named: a judged hold that lasts, named, is owed to
    the alarms branch. Ruling P promoted these; `main` takes them at its timer."""
    outcome, record, kept = await _checked_beside(
        njt_world,
        tmp_path,
        _trips_renamed(members(), _first_running(restored)),
        _renumbered(members(), "46", "9046"),
    )
    assert (outcome, kept) == ("held_back", True)
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {**_IN_STEP, "joined": live_checked, "checked": live_checked, "missed": restored},
        "candidate": _STOP_46_SHORT,
    }


async def test_a_candidate_that_restores_no_train_is_held_by_its_one_call(njt_world, live):
    """RULING N'S THIRD TRADE, as ruling R (c) has it: one call at a stop id only the live
    schedule has holds a candidate back for as long as the feed makes it, a judged hold having
    no bound (ruling O), as `main`'s own judged holds have none. A judged hold that lasts,
    named, is owed to the alarms branch (Known gaps at merge); the hold kept as the calls at
    Hoboken thin to one is the same trade by another road
    (test_a_stop_arm_hold_is_kept_when_the_calls_at_the_lost_stop_thin_to_four_and_one)."""
    keep_body(njt_world, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(_renumbered(members(), "46", "9046")))
    assert await static_refresh.check_njt(njt_world, record, "timer", io) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": _STOP_46_SHORT,
    }


@pytest.mark.parametrize(("restored", "live_checked"), [(4, 82), (35, 51), (36, 50)])
async def test_hobokens_36_calls_hold_a_candidate_whatever_trains_it_restores(
    njt_world, tmp_path, restored, live_checked
):
    """RULING R: Hoboken's 63 renumbered in the candidate (36 calls at a stop id it lacks)
    beside a live schedule that misses trains the candidate carries, 4, 35 or 36 of them:
    held each, the calls weighed against nothing (ruling P promoted it at 36, a call and a
    train weighed one for one)."""
    outcome, record, kept = await _checked_beside(
        njt_world,
        tmp_path,
        _trips_renamed(members(), _first_running(restored)),
        _hoboken_renumbered(),
    )
    assert (outcome, kept) == ("held_back", True)
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {**_IN_STEP, "joined": live_checked, "checked": live_checked, "missed": restored},
        "candidate": _HOBOKEN_SHORT,
    }


async def test_a_candidate_that_misses_two_more_and_leaves_one_call_is_held(njt_world, tmp_path):
    """Ruling N's comparison: one call more holds a candidate whatever it misses; the MISS arm
    alone, 2 more, is under its margin of three and would pass it."""
    outcome, record, kept = await _checked_beside(
        njt_world,
        tmp_path,
        members(),
        _trips_renamed(_renumbered(members(), "46", "9046"), _first_running(2)),
    )
    assert (outcome, kept) == ("held_back", True)
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": {**_STOP_46_SHORT, "joined": 84, "checked": 84, "missed": 2},
    }


async def test_a_candidate_that_restores_hoboken_and_misses_three_more_is_held(njt_world, tmp_path):
    """RULING R (d), NAMED SO IT CAN BE CONTESTED: the MISS arm holds a candidate that misses
    three more trains whatever calls it restores (the fourth outside review's first case),
    where riders could go without rows at a stop only the candidate has. The live schedule
    lacks Hoboken's 63 (36 calls); the candidate restores it and misses 3 trains the live
    schedule carries."""
    outcome, record, kept = await _checked_beside(
        njt_world,
        tmp_path,
        _hoboken_renumbered(),
        _trips_renamed(members(), _first_running(3)),
    )
    assert (outcome, kept) == ("held_back", True)
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _HOBOKEN_SHORT,
        "candidate": {**_IN_STEP, "joined": 83, "checked": 83, "missed": 3},
    }


# THE EIGHTH REVIEW ROUND (Claude's seventh pass on PR #165, over ruling P at 5190996), each
# finding sorted by ruling R (c): F1 is ruling N's third trade; F2 is closed by ruling P's
# withdrawal, and its measurement, widened, is the pin of what ruling R rests on; F3 and F5
# go with the weighing; F4 is ruling N's second trade as it stood before ruling P widened it.


def _numbers_moved_on(parts: dict[str, bytes], trip_ids: set[str]) -> dict[str, bytes]:
    """A schedule with the train number of each of `trip_ids` one higher (trip_short_name
    and block_id): those trips still join, and the feed's own number refutes each."""
    rows = parts["trips.txt"].decode("utf-8").split("\r\n")
    out = [rows[0]]
    for line in rows[1:]:
        cells = line.split(",")
        if len(cells) > 6 and cells[0] in trip_ids and cells[4].isdigit():
            cells[4] = str(int(cells[4]) + 1)
            cells[6] = cells[4]
        out.append(",".join(cells))
    return {**parts, "trips.txt": "\r\n".join(out).encode("utf-8")}


@pytest.mark.parametrize(
    ("refuted", "outcome"), [(4, "held_back"), (21, "held_back"), (22, "promoted")]
)
async def test_a_candidate_correcting_trains_the_live_side_refutes_is_held_for_a_call(
    njt_world, tmp_path, refuted, outcome
):
    """RULING R (c), THE EIGHTH REVIEW ROUND'S F1 AS RULING N'S THIRD TRADE: the seventh
    round's F2 with the live side's trains refuted rather than missed. The live schedule
    carries the capture's first trip ids under other train numbers, so it refutes them, under
    the behind rule's share up to 21 of 86; the candidate corrects them and leaves 1 call
    (stop 46), and is held, a judged hold with no bound, whatever trains it corrects. A train
    corrected is no row riders gain
    (test_four_trains_restored_or_corrected_change_no_row_riders_see). At 22 the live side is
    behind and is protected from nothing (Step 1's precedence), so all three, this tip,
    ruling N's comparison and `main`, promote."""
    checked, record, kept = await _checked_beside(
        njt_world,
        tmp_path,
        _numbers_moved_on(members(), _first_running(refuted)),
        _renumbered(members(), "46", "9046"),
    )
    assert (checked, kept) == (outcome, outcome == "held_back")
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {**_IN_STEP, "number_mismatches": refuted},
        "candidate": _STOP_46_SHORT,
    }


# The cases ruling P promoted that ruling N's comparison holds again (ruling R (c): the eighth
# round's F3 and F5 go with the weighing, F4 is ruling N's second trade as it stood, which
# names only a body with no call at the lost station). Each: the live parts, the candidate's,
# the body, and both sides' counts. The seventh pass's case of the trains restored net of the
# candidate's own misses is not among them: ruling P held it too, 4 calls beside 2 restored
# (the ninth review round's F3), and ruling N's own case of stop 54's 4 calls is its pin.
_HELD_AGAIN = {
    "F3, 4 refuted re-joins beside 4 calls at 54": (
        lambda: _trips_renamed(members(), _first_running(4)),
        lambda: _numbers_moved_on(_renumbered(members(), "54", "9054"), _first_running(4)),
        lambda: TU,
        {**_IN_STEP, "joined": 82, "checked": 82, "missed": 4},
        {
            **_IN_STEP,
            "number_mismatches": 4,
            "absent_stop_trips": 4,
            "absent_stop_calls": 4,
            "measured_pairs": 1126,
        },
    ),
    "F4, a body with 4 calls at Hoboken": (
        lambda: _trips_renamed(members(), _first_running(4)),
        _hoboken_renumbered,
        lambda: _calls_kept_on(TU, "63", 4),
        {**_IN_STEP, "joined": 82, "checked": 82, "missed": 4, "measured_pairs": 1098},
        {**_HOBOKEN_SHORT, "absent_stop_trips": 4, "absent_stop_calls": 4, "stop_past": False},
    ),
    "F5, 2131345 restored and its call at 46 lost": (
        lambda: _trips_renamed(members(), {"2131345"}),
        lambda: _renumbered(members(), "46", "9046"),
        lambda: TU,
        {**_IN_STEP, "joined": 85, "checked": 85, "missed": 1},
        _STOP_46_SHORT,
    ),
}


@pytest.mark.parametrize("case", list(_HELD_AGAIN))
async def test_the_cases_ruling_p_promoted_are_held_by_one_call_more(njt_world, tmp_path, case):
    """RULING R (c): each of the eighth review round's cases ruling P promoted by weighing
    calls against trains restored, F3, F4 and F5, is held again by ruling N's comparison,
    through the real check, one call more being one call more whatever the trains."""
    live_parts, candidate_parts, body, live_counts, candidate_counts = _HELD_AGAIN[case]
    outcome, record, kept = await _checked_beside(
        njt_world, tmp_path, live_parts(), candidate_parts(), body=body()
    )
    assert (outcome, kept) == ("held_back", True)
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": live_counts,
        "candidate": candidate_counts,
    }


# THE MEASUREMENT RULING R RESTS ON (the eighth review round's F2, widened by Claude's eighth
# pass on PR #165): what riders are served, row for row, under a schedule that restores or
# corrects trains, beside a call lost.


async def _riders_served(app, tmp_path, parts: dict[str, bytes], name: str):
    """What riders are served on the committed capture under a schedule built from `parts`:
    the trains poll's real fetch, decode, witness read and withheld names
    (pollers._refresh_njt, _read_witnesses, withhold_names), read through the real endpoints,
    the map's trains from /api/njt-trains and every board the poll wrote rows for from
    /api/njt-arrivals. The poll's POST must be answered (_trains_poll_serves)."""
    # Assigned, not patched: njt_world has patched it once (the pin of PR #130).
    app.state.static = {"njt": build(tmp_path, archive(parts), name)}
    await pollers._refresh_njt(app, None)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://riders") as client:
        response = await client.get("/api/njt-trains")
        assert response.status_code == 200, response.text
        trains = response.json()["trains"]
        boards = {}
        for stop_id in sorted(app.state.njt_arrivals):
            response = await client.get(f"/api/njt-arrivals/{stop_id}")
            assert response.status_code == 200, response.text
            boards[stop_id] = response.json()["arrivals"]
    return trains, boards


def _rows(served) -> list[tuple[str, dict]]:
    """Every row served, with where it is served: the map's trains, then each board's rows."""
    trains, boards = served
    return [("map", row) for row in trains] + [
        (stop_id, row) for stop_id in sorted(boards) for row in boards[stop_id]
    ]


def _unmarked(served) -> list[tuple[str, dict]]:
    """The rows as riders read them: everything served but the `identity` mark."""
    return [
        (where, {key: value for key, value in row.items() if key != "identity"})
        for where, row in _rows(served)
    ]


def _marks(served) -> dict[str, tuple[int, int]]:
    """Each `identity` mark served, with how many map rows and how many board rows carry it."""
    rows = [(where, row["identity"]) for where, row in _rows(served) if "identity" in row]
    return {
        mark: (
            sum(1 for where, kind in rows if kind == mark and where == "map"),
            sum(1 for where, kind in rows if kind == mark and where != "map"),
        )
        for mark in sorted({kind for _, kind in rows})
    }


@pytest.mark.parametrize(
    ("kind", "schedule", "marks"),
    [
        ("unjoined", _trips_renamed, {"unjoined": (7, 35)}),
        ("refuted", _numbers_moved_on, {"refuted": (4, 21), "unjoined": (3, 14)}),
    ],
)
async def test_four_trains_restored_or_corrected_change_no_row_riders_see(
    njt_world, tmp_path, monkeypatch, kind, schedule, marks
):
    """WHAT RULING R RESTS ON, AT 4 TRAINS. Under the committed schedule riders are served 68
    trains on the map and 648 rows on 164 boards, the capture's 3 ADDED trains marked
    unjoined (3 map rows, 14 board rows). Under a schedule lacking the capture's first 4 trip
    ids (unjoined) or carrying them under other train numbers (refuted), every row is served
    as it was, in its place, but for the mark, which the 4 trains carry on the map and on 21
    board rows; and the page does not read the mark
    (test_the_page_reads_no_rows_identity_mark). So a candidate that restores or corrects
    those 4 trains gives riders no row, and one call it leaves at a stop id it lacks takes
    one."""
    _trains_poll_serves(monkeypatch)
    clean = await _riders_served(njt_world, tmp_path, members(), "clean.zip")
    four = await _riders_served(
        njt_world, tmp_path, schedule(members(), _first_running(4)), "four.zip"
    )
    assert (len(clean[0]), len(clean[1]), len(_rows(clean))) == (68, 164, 68 + 648)
    assert _marks(clean) == {"unjoined": (3, 14)}
    assert _unmarked(four) == _unmarked(clean)
    assert _marks(four) == marks


_EVERY_TRAIN_RENAMED = {
    # The 6 trips the stop witness marks, which make the capture's 8 fast pairs, read their
    # line and number once the schedule cannot speak for them (withhold_names).
    ("2131698", "Gladstone", "Gladstone Branch 0435"),
    ("2131923", "Gladstone", "Gladstone Branch 0433"),
    ("2132007", "Gladstone", "Gladstone Branch 6437"),
    ("2132029", "Long Branch", "North Jersey Coast Line 3267"),
    ("2132094", "Bay Head", "North Jersey Coast Line 3363"),
    ("2132098", "Gladstone", "Gladstone Branch 6431"),
    # The one whose own last stop is not the schedule's headsign (_destination).
    ("2134083", "Raritan", "High Bridge"),
}


@pytest.mark.parametrize(
    ("kind", "schedule", "marks"),
    [
        ("unjoined", _trips_renamed, {"unjoined": (68, 648)}),
        ("refuted", _numbers_moved_on, {"refuted": (65, 634), "unjoined": (3, 14)}),
    ],
)
async def test_every_train_unjoined_or_refuted_changes_seven_headsigns_and_no_row(
    njt_world, tmp_path, monkeypatch, kind, schedule, marks
):
    """WHAT RULING R RESTS ON, AT EVERY RUNNING TRAIN: all 86 the committed schedule carries,
    unjoined or refuted. No row is gone or new and none moves; 7 trains change, on 7 map rows
    and 72 board rows, in the headsign alone: the 6 the stop witness marks read their line
    and number, and one reads its own last stop. Every other row is as it was but for the
    mark. What a train restored or corrected changes for a rider is the destination's words
    on some rows, and no row (ruling R (d))."""
    _trains_poll_serves(monkeypatch)
    clean = _rows(await _riders_served(njt_world, tmp_path, members(), "clean.zip"))
    served = await _riders_served(
        njt_world, tmp_path, schedule(members(), _first_running(86)), "every.zip"
    )
    every = _rows(served)
    assert [(where, row["trip_id"]) for where, row in every] == [
        (where, row["trip_id"]) for where, row in clean
    ]
    changed = []
    for (where, before), (_, after) in zip(clean, every, strict=True):
        differ = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        if differ - {"identity"}:
            assert differ - {"identity"} == {"headsign"}, (where, differ)
            changed.append((where, before["trip_id"], before["headsign"], after["headsign"]))
    assert {(trip, was, now) for _, trip, was, now in changed} == _EVERY_TRAIN_RENAMED
    assert sum(where == "map" for where, *_ in changed) == 7
    assert sum(where != "map" for where, *_ in changed) == 72
    assert _marks(served) == marks


async def test_a_call_lost_is_a_board_row(njt_world, tmp_path, monkeypatch):
    """WHAT RULING R RESTS ON, A CALL LOST: under stop 46 renumbered, the one row at 46 (trip
    2131345's call) is gone and its board with it, 647 rows on 163 boards; every other row,
    and the map, served as under the committed schedule."""
    _trains_poll_serves(monkeypatch)
    clean_trains, clean_boards = await _riders_served(njt_world, tmp_path, members(), "clean.zip")
    short = await _riders_served(
        njt_world, tmp_path, _renumbered(members(), "46", "9046"), "short.zip"
    )
    assert [row["trip_id"] for row in clean_boards["46"]] == ["2131345"]
    assert short == (clean_trains, {k: v for k, v in clean_boards.items() if k != "46"})
    assert (len(short[1]), sum(len(rows) for rows in short[1].values())) == (163, 647)


FRONTEND = Path(__file__).resolve().parents[2] / "frontend"

# The sources the page loads, by their path under frontend/: a moved or renamed page fails
# here rather than leaving nothing to scan.
_PAGE_SOURCES = {
    "helpers.js",
    "index.html",
    "map.js",
    "stations.js",
    "systems/airtrain.js",
    "systems/buses.js",
    "systems/ferry.js",
    "systems/njt.js",
    "systems/path.js",
    "systems/railroad.js",
    "systems/shared.js",
    "systems/subway.js",
}

# Every line of the page's code, comments aside, that holds the word `identity` today: an
# alert's identity, never a row's mark. Any other line of code holding the word reads the
# mark, whatever its form (a presence test, a destructured binding of any shape, a key held
# in a constant), which no pattern of reads could list (the ninth review round's F1).
_IDENTITY_IN_CODE = {
    ("helpers.js", "function describeIdentity(identity) {"),
    ("helpers.js", 'const [source, system] = String(identity).split("|");'),
}

# The mark named anywhere in a source, comments included: its key quoted or read as a
# property, or either of its two values quoted.
_NAMES_THE_MARK = re.compile(r"""\.identity\b|["'`]identity["'`]|["'`](?:unjoined|refuted)["'`]""")


def _page_sources(root: Path) -> dict[str, str]:
    """Every script and document under `root` the page could load, by its path under `root`,
    module scripts included; the tests and the vendored libraries left out by their place
    under `root`, so a checkout that itself sits in a directory named vendor is still read
    (the ninth review round's F2)."""
    return {
        path.relative_to(root).as_posix(): path.read_text(encoding="utf-8")
        for path in sorted(root.rglob("*"))
        if path.suffix in {".js", ".mjs", ".cjs", ".html"}
        and "vendor" not in path.relative_to(root).parts
        and not path.name.endswith(".test.js")
    }


def _without_comments(text: str) -> str:
    """`text` with its block, HTML and line comments blanked and its lines where they were."""
    text = re.sub(r"/\*.*?\*/", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    text = re.sub(r"<!--.*?-->", lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)
    return re.sub(r"(^|[\s;{}()])//[^\n]*", r"\1", text, flags=re.M)


def _reads_of_the_mark(root: Path) -> list[tuple[str, str]]:
    """Each place a page source under `root` reads the mark: where it names the mark, and
    each line of its code that holds the word `identity` and is not one of _IDENTITY_IN_CODE."""
    found = []
    for name, text in _page_sources(root).items():
        found += [(name, match.group(0)) for match in _NAMES_THE_MARK.finditer(text)]
        found += [
            (name, line.strip())
            for line in _without_comments(text).split("\n")
            if re.search(r"\bidentity\b", line) and (name, line.strip()) not in _IDENTITY_IN_CODE
        ]
    return found


def test_the_page_reads_no_rows_identity_mark():
    """WHAT RULING R RESTS ON, THE PAGE: the endpoints serve the `identity` mark, so what the
    trains restored or corrected change for riders (above) holds only while the page does not
    read it. No source the page loads names the mark, and no line of its code holds the word
    but the two that name an alert's identity; a page that showed riders a train as
    unconfirmed, by any ordinary read of the mark
    (test_every_ordinary_read_of_the_mark_is_found_wherever_the_page_sits), would fail here,
    and the measurement with it."""
    assert _PAGE_SOURCES <= set(_page_sources(FRONTEND))
    assert _reads_of_the_mark(FRONTEND) == []


@pytest.mark.parametrize(
    ("read", "found"),
    [
        ("return r.identity ? 1 : 0;", [".identity", "return r.identity ? 1 : 0;"]),
        ("return r?.identity;", [".identity", "return r?.identity;"]),
        ('return r["identity"];', ['"identity"', 'return r["identity"];']),
        ('return "identity" in r;', ['"identity"', 'return "identity" in r;']),
        (
            'return Object.hasOwn(r, "identity");',
            ['"identity"', 'return Object.hasOwn(r, "identity");'],
        ),
        (
            'return r.hasOwnProperty("identity");',
            ['"identity"', 'return r.hasOwnProperty("identity");'],
        ),
        (
            "for (const { identity } of rows) return identity;",
            ["for (const { identity } of rows) return identity;"],
        ),
        (
            "return rows.map(({ headsign, identity }, i) => identity || i);",
            ["return rows.map(({ headsign, identity }, i) => identity || i);"],
        ),
        ("const [{ identity }] = rows;", ["const [{ identity }] = rows;"]),
        (
            "const { identity, position: { lat } } = r;",
            ["const { identity, position: { lat } } = r;"],
        ),
        (
            'const MARK = "identity"; return r[MARK];',
            ['"identity"', 'const MARK = "identity"; return r[MARK];'],
        ),
        ('return r.kind === "refuted";', ['"refuted"']),
        ("return r.kind === 'unjoined';", ["'unjoined'"]),
        ("return r.kind; // a row's identity, an alert's word", []),
        ("return r.kind; /* the identity of an alert */", []),
    ],
)
def test_every_ordinary_read_of_the_mark_is_found_wherever_the_page_sits(tmp_path, read, found):
    """THE NINTH REVIEW ROUND'S F1 AND F2, the page check's reach: each ordinary way a script
    reads a row's field, a presence test and a destructured binding of every shape among them,
    is found in a module script the page has never had, under a checkout that itself sits in a
    directory named vendor; the word in a comment is not a read; and the vendored libraries and
    the tests under the page are left out."""
    root = tmp_path / "vendor" / "checkout" / "frontend"
    (root / "systems").mkdir(parents=True)
    (root / "vendor").mkdir()
    (root / "systems" / "extra.mjs").write_text(
        f"export function label(r, rows) {{\n  {read}\n}}\n", encoding="utf-8"
    )
    (root / "vendor" / "library.js").write_text("export const a = (r) => r.identity;\n")
    (root / "systems" / "extra.test.js").write_text("const b = (r) => r.identity;\n")
    assert _reads_of_the_mark(root) == [("systems/extra.mjs", each) for each in found]


# THE NINTH REVIEW ROUND (Claude's eighth pass on PR #165, over ruling R at e07df48): where the
# words ruling R rests on reach no further than the committed capture, and the hold's loud
# case, each pinned as built through the real poll or the real check.


def _route_cleared(raw: bytes, trip_id: str) -> bytes:
    """The capture with the route_id of `trip_id`'s trip update cleared, as a feed that names
    no route would send it."""
    feed = pb.FeedMessage.FromString(raw)
    for entity in feed.entity:
        if entity.trip_update.trip.trip_id == trip_id:
            entity.trip_update.trip.ClearField("route_id")
    return feed.SerializeToString()


async def test_a_train_restored_whose_trip_update_names_no_route_takes_its_line_back(
    njt_world, tmp_path, monkeypatch
):
    """THE NINTH REVIEW ROUND'S F4, PINNED AS BUILT AND RECORDED (Known gaps at merge, ruling
    N's third trade): what a train restored or corrected changes for riders is the
    destination's words on some rows, and no row, on the committed capture, where every
    scheduled trip update names its route. A clean join takes the schedule's route where its
    trip update names none (_identity); an unjoined or refuted one has only the trip update's.
    With 2131408's route cleared (route 6, the Main Line, to Port Jervis), a schedule lacking
    its trip id serves its map row and its 2 board rows with no route where the committed
    schedule serves "6", the headsigns alike: a candidate restoring it gives riders its line
    on 3 rows, and one leaving a call too is held all the same."""
    _trains_poll_serves(monkeypatch, _route_cleared(TU, "2131408"))
    clean = _rows(await _riders_served(njt_world, tmp_path, members(), "clean.zip"))
    missing = _rows(
        await _riders_served(
            njt_world, tmp_path, _trips_renamed(members(), {"2131408"}), "missing.zip"
        )
    )
    changed = []
    for (where, before), (_, after) in zip(clean, missing, strict=True):
        differ = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
        if differ - {"identity"}:
            changed.append((where, before["trip_id"], sorted(differ - {"identity"})))
            assert (before["route_id"], after["route_id"]) == ("6", None)
            assert before["headsign"] == after["headsign"] == "Port Jervis"
    assert changed == [
        ("map", "2131408", ["route_id"]),
        ("118", "2131408", ["route_id"]),
        ("130", "2131408", ["route_id"]),
    ]


def _without_trips_at(parts: dict[str, bytes], stop_id: str) -> dict[str, bytes]:
    """A schedule lacking every trip that calls at `stop_id`, in trips.txt and stop_times.txt
    alike: its generation serves no station there (njt_static.served_stops)."""
    calls = parts["stop_times.txt"].decode("utf-8").split("\r\n")
    gone = {line.split(",")[0] for line in calls[1:] if line.split(",")[3:4] == [stop_id]}
    parts = dict(parts)
    for name in ("trips.txt", "stop_times.txt"):
        lines = parts[name].decode("utf-8").split("\r\n")
        parts[name] = "\r\n".join(
            [lines[0]] + [line for line in lines[1:] if line.partition(",")[0] not in gone]
        ).encode("utf-8")
    return parts


async def test_a_stop_only_trains_the_live_side_lacks_serve_comes_back_with_them(
    njt_world, tmp_path, monkeypatch
):
    """THE NINTH REVIEW ROUND'S F5, the words' one exception, which the rule reads: a
    generation serves only the stops some scheduled trip calls at (njt_static.served_stops),
    so a live schedule lacking all 4 trips that call at Hackettstown's 54 serves riders no
    board there and cannot place 2133226: 67 trains and 645 rows on 163 boards. A candidate
    restoring the 4 trains brings the board, its rows and the train back (68, 648 and 164), so
    there a train restored is rows riders gain. Their calls at 54 are the live side's calls at
    a stop id it lacks (4 beside 0), so the rule counts them and promotes it."""
    _trains_poll_serves(monkeypatch)
    trains, boards = await _riders_served(
        njt_world, tmp_path, _without_trips_at(members(), "54"), "without54.zip"
    )
    assert (len(trains), len(boards), sum(len(rows) for rows in boards.values())) == (67, 163, 645)
    assert "54" not in boards
    assert "2133226" not in {train["trip_id"] for train in trains}
    outcome, record, kept = await _checked_beside(
        njt_world, tmp_path, _without_trips_at(members(), "54"), members()
    )
    assert (outcome, kept) == ("promoted", False)
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            **_IN_STEP,
            "joined": 82,
            "checked": 82,
            "missed": 4,
            "absent_stop_trips": 4,
            "absent_stop_calls": 4,
            "measured_pairs": 1126,
        },
        "candidate": _IN_STEP,
    }


async def test_a_candidate_restoring_trains_past_the_code_is_held_as_trains_not_on_it(
    njt_world, tmp_path
):
    """THE NINTH REVIEW ROUND'S F6, PINNED AS BUILT AND RECORDED (Known gaps at merge, ruling
    N's third trade): the seventh round's F2 at 9 restored, where the live side's misses meet
    the code (9 of 90 running: five, and a tenth). Held, and published as every hold is, "the
    trains are not on this publication yet", though the candidate carries 9 trains more; and
    nothing names stop 46. Production's MISS witness meets the code, so njt-schedule-behind is
    named and production:njt-schedule FAILs without vouching for as long as the trains call
    at 46 (test_ruling_n_vouches_at_0_calls_at_an_absent_stop_id_and_not_at_1,
    test_ruling_l_a_witness_fail_that_does_not_vouch_is_loud), which the operator cannot
    clear: the runbook's (e) rules a Redeploy out."""
    live_parts = _trips_renamed(members(), _first_running(9))
    outcome, record, kept = await _checked_beside(
        njt_world, tmp_path, live_parts, _renumbered(members(), "46", "9046")
    )
    assert (outcome, kept) == ("held_back", True)
    assert record.last_refresh_error == "the trains are not on this publication yet"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {**_IN_STEP, "joined": 77, "checked": 77, "missed": 9},
        "candidate": _STOP_46_SHORT,
    }
    held = build(tmp_path, archive(live_parts), "held.zip")
    production = njt_feed.read_witnesses(TU, held.stops, held.trips)
    assert (production.running, production.missed) == (90, 9)
    assert njt_feed.miss_meets_code(production)


async def test_a_swap_during_a_poll_starts_no_second_poll(njt_world, live, monkeypatch):
    """THE REAL POLL LOOP across a swap (3.1; mutation 8). The NJ Transit poll in flight
    holds generation A; B is assigned while it awaits. The loop's sleep is cut short so the
    next cycle decodes under B at once, and at no instant are two _refresh_njt calls in
    flight; once a write carries B no later one carries A."""
    monkeypatch.setattr(pollers, "POLL_INTERVAL_S", 30.0)  # the wake, not the sleep, moves it
    for name in (
        "_refresh_buses",
        "_refresh_subways",
        "_refresh_railroads",
        "_refresh_path",
        "_refresh_ferry",
    ):

        async def idle(app, client):
            return None

        monkeypatch.setattr(pollers, name, idle)
    in_flight = {"now": 0, "most": 0}
    writes: list[object] = []
    real = pollers._refresh_njt

    async def counted(app, client):
        in_flight["now"] += 1
        in_flight["most"] = max(in_flight["most"], in_flight["now"])
        try:
            await real(app, client)
        finally:
            in_flight["now"] -= 1
            writes.append(app.state.njt_rows_generation)

    monkeypatch.setattr(pollers, "_refresh_njt", counted)
    first_waiting, release = asyncio.Event(), asyncio.Event()
    calls = {"n": 0}

    async def post(url, form=None, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            first_waiting.set()
            await release.wait()
        return TU

    monkeypatch.setattr(njt_auth, "njt_post", post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)
    loop = asyncio.create_task(pollers._poll_feeds(njt_world))
    try:
        await asyncio.wait_for(first_waiting.wait(), 5)
        b = static_refresh.assign_njt(njt_world, _renamed_stations(live), now=TU_NOW)
        await asyncio.sleep(0.05)
        assert in_flight["most"] == 1, "no second poll beside the one in flight"
        release.set()
        for _ in range(500):
            if len(writes) >= 2:
                break
            await asyncio.sleep(0.01)
    finally:
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)
    assert in_flight["most"] == 1
    assert writes[:2] == [live, b], "the in-flight poll writes A, the next cycle B, at once"
    assert all(w is b for w in writes[1:])


# ---------------------------------------------------------------------------
# One build at a time, none before the cold start settles (Q25)
# ---------------------------------------------------------------------------


def _counting_settle(io: static_refresh.RefreshIO) -> list[float]:
    """Each sleep a check takes in Q25's settle loop, which sleeps only while the cold start
    has not settled: the wait itself, observed, where a build's timing would not show it."""
    settles: list[float] = []

    async def sleep(seconds):
        settles.append(seconds)
        await asyncio.sleep(0.001)

    io.sleep = sleep
    return settles


async def _settles_again(settles: list[float]) -> bool:
    """Whether the check takes another settle sleep within 2 s: it is still waiting."""
    seen = len(settles)
    for _ in range(2000):
        if len(settles) > seen:
            return True
        await asyncio.sleep(0.001)
    return False


async def test_no_build_starts_before_every_warmup_and_the_bus_build_have_returned(
    live, monkeypatch
):
    """A check that falls due while a warmup is in its first attempt, or before the bus
    build has returned, starts no build until both have: the build began after the subway
    warmup's failed first attempt AND after the bus build's return (Q25)."""
    monkeypatch.setattr(static_refresh, "SETTLE_POLL_S", 0.001)
    bus_done = asyncio.Event()
    bus = asyncio.create_task(bus_done.wait())
    app = world(live, subway_static_status="loading", bus_index_task=bus)
    keep_body(app, TU, TU_NOW)
    events: list[str] = []
    real_build = njt_static.build_njt_generation

    def recording(*args, **kwargs):
        events.append("build")
        return real_build(*args, **kwargs)

    monkeypatch.setattr(njt_static, "build_njt_generation", recording)
    io = io_for(Clock(TU_NOW + 60), body=archive(retitled()))
    settles = _counting_settle(io)
    check = asyncio.create_task(
        static_refresh.check_njt(app, static_refresh.ArchiveRefresh(), "timer", io)
    )
    assert await _settles_again(settles), "the check waits in Q25's settle loop"
    assert events == []
    app.state.subway_static_status = "failed"  # the first attempt ended, failing
    events.append("subway's first attempt ended")
    assert await _settles_again(settles), "and still waits, for the bus build"
    assert events == ["subway's first attempt ended"]
    bus_done.set()
    await bus
    events.append("bus build returned")
    assert await asyncio.wait_for(check, 10) == "promoted"
    assert events == ["subway's first attempt ended", "bus build returned", "build"]


# ---------------------------------------------------------------------------
# The interlock (Q21) and interlock_counts (the third and fourth rulings)
# ---------------------------------------------------------------------------


async def test_a_candidate_the_trains_are_not_on_is_held_back(tmp_path, live):
    """THE CASE MUTATION 11 NEEDS. The real decoder over njt_tu.pb: the trains join the live
    generation in step (86 joined, 86 checked, none contradicting), and a candidate whose
    trip ids they do not carry joins none of them. Held back, the live generation the same
    object, the reason the design's words, and the counts the two decodes' own."""
    candidate_raw = archive(renamed_trips())
    candidate = build(tmp_path, candidate_raw, "candidate.zip")
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh(consecutive_failures=2)
    clock = Clock(TU_NOW + 60)

    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(clock, body=candidate_raw)
    )

    assert outcome == "held_back"
    assert app.state.static["njt"] is live
    assert record.last_refresh_error == "the trains are not on this publication yet"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": decode_counts(TU, live),
        "candidate": decode_counts(TU, candidate),
    }
    # From Step 2 each decode's entry carries Q9's count, `missed`, by which the interlock
    # judges: none under the live generation, and all 86 trains that joined it under the
    # candidate, whose trip ids they do not carry (the 4 ADDED miss neither).
    assert record.interlock_counts["live"] == {
        "joined": 86,
        "checked": 86,
        "number_mismatches": 0,
        "missed": 0,
        "absent_stop_trips": 0,
        "absent_stop_calls": 0,
        "measured_pairs": 1130,
        "fast_pairs": 8,
        "stop_past": False,
    }
    assert record.interlock_counts["candidate"] == {
        "joined": 0,
        "checked": 0,
        "number_mismatches": 0,
        "missed": 86,
        "absent_stop_trips": 0,
        "absent_stop_calls": 0,
        "measured_pairs": 1130,
        "fast_pairs": 8,
        "stop_past": False,
    }
    # A GOOD CHECK (the second ruling): the count resets, and the hold is recorded.
    assert record.consecutive_failures == 0
    assert (record.held_back_since, record.held_back_content) == (
        TU_NOW + 60,
        static_shared.archive_content_digest(candidate_raw),
    )
    # The next of Q3's rungs, from the check's end: 10 minutes.
    assert record.next_check_at == TU_NOW + 60 + 600


async def test_neither_decode_can_judge_holds_for_one_period_then_promotes(tmp_path, live):
    """With the body cut to 4 joined trips, neither decode can judge (checked under 5): the
    candidate is held, its next check no later than one timer period after the hold began,
    and promoted then. Both checks publish the two decodes' counts, checked under 5 in each
    (the case mutation 15 needs); the promotion clears both hold fields."""
    body = cut_body(TU, 4)
    candidate_raw = archive(renamed_trips())
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    keep_body(app, body, clock.now - 30)

    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=candidate_raw))
        == "held_back"
    )
    first = record.held_back_since
    assert record.interlock_counts["live"]["checked"] == 4
    assert record.interlock_counts["candidate"]["checked"] == 0
    assert record.next_check_at == first + 600

    clock.advance(PERIOD - 1)
    keep_body(app, body, clock.now - 30)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=candidate_raw))
        == "held_back"
    )
    assert record.held_back_since == first, "kept across holds of one content"
    assert record.next_check_at == first + PERIOD, "the bound, sooner than the rung"

    clock.advance(1)
    keep_body(app, body, clock.now - 30)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=candidate_raw))
        == "promoted"
    )
    assert app.state.static["njt"] is not live
    assert app.state.static["njt"].identity.content == static_shared.archive_content_digest(
        candidate_raw
    )
    assert (record.held_back_since, record.held_back_content) == (None, None)
    assert record.interlock_counts["live"]["checked"] == 4
    assert record.interlock_counts["candidate"]["checked"] == 0


@pytest.mark.parametrize("kept", ["no body", "a body 601 s old"])
async def test_with_no_usable_body_the_hold_publishes_null_counts(tmp_path, live, kept):
    """THE FOURTH RULING: with no trip-update body kept, as before the trains poll's first
    decode, and with one decoded more than OBS_MAX_S (600 s) before the interlock takes it,
    neither decode can judge: held, interlock_counts set with its three members null, and
    promoted one timer period after held_back_since. The second case is the one mutation 17
    needs (a stale body judged as if fresh publishes counts)."""
    candidate_raw = archive(renamed_trips())
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    if kept != "no body":
        keep_body(app, TU, clock.now - 601)

    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=candidate_raw))
        == "held_back"
    )
    assert record.interlock_counts == {"trip_updates": None, "live": None, "candidate": None}
    since = record.held_back_since
    clock.now = since + PERIOD
    if kept != "no body":
        keep_body(app, TU, clock.now - 601)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=candidate_raw))
        == "promoted"
    )
    assert record.interlock_counts == {"trip_updates": None, "live": None, "candidate": None}


async def test_a_promotion_with_no_hold_before_it_publishes_its_own_two_decodes(tmp_path, live):
    """A refresh that promotes a candidate whose content differs and whose trips the body's
    trains join in step publishes its own two decodes' counts, where no hold's could stand
    in for them (the third ruling; mutation 15)."""
    candidate_raw = archive(retitled())
    candidate = build(tmp_path, candidate_raw, "candidate.zip")
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()

    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(Clock(TU_NOW + 60), body=candidate_raw)
    )

    assert outcome == "promoted"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": decode_counts(TU, live),
        "candidate": decode_counts(TU, candidate),
    }
    assert record.interlock_counts["candidate"]["joined"] == 86
    held = app.state.static["njt"]
    assert held.identity.promoted_at == TU_NOW + 60
    assert held.stops["38"]["name"] != live.stops["38"]["name"]


# ---------------------------------------------------------------------------
# Ruling O: Q21's bound counts not knowing, and nothing else
# ---------------------------------------------------------------------------

# What a check that cannot judge publishes, by its body. With none usable (decoded more than
# OBS_MAX_S before) the interlock takes no body, so the three members are null (the fourth
# ruling). With the capture cut to four trains both decodes read it, each checking 4, under
# the floor of 5. All four of those trains call at Hoboken's 63, so the candidate leaves 4
# calls at a stop id it lacks beside the live side's 0, and the stop arm still holds
# nothing: a live side that cannot judge protects nothing (Step 1's precedence, which ruling
# N keeps), so that hold too is the bound's, by not knowing.
_NO_USABLE_BODY = {"trip_updates": None, "live": None, "candidate": None}
_FOUR_TRAINS_AT_HOBOKEN = {
    "trip_updates": 4,
    "live": {
        "joined": 4,
        "checked": 4,
        "number_mismatches": 0,
        "missed": 0,
        "absent_stop_trips": 0,
        "absent_stop_calls": 0,
        "measured_pairs": 39,
        "fast_pairs": 0,
        "stop_past": False,
    },
    "candidate": {
        "joined": 4,
        "checked": 4,
        "number_mismatches": 0,
        "missed": 0,
        "absent_stop_trips": 4,
        "absent_stop_calls": 4,
        "measured_pairs": 35,
        "fast_pairs": 0,
        "stop_past": False,
    },
}
_STALE = "a body 601 s old"
_FOUR_TRAINS = "a fresh body of four trains"


def _keep_a_body_no_decode_can_judge(app, kind: str, at: float) -> None:
    """The trains poll's body as a check ending at `at` takes it, one no decode can judge
    by: the capture decoded 601 s before, past OBS_MAX_S (600 s), or the capture cut to four
    trains (cut_body) and decoded 30 s before."""
    if kind == _STALE:
        keep_body(app, TU, at - 601)
    else:
        keep_body(app, cut_body(TU, 4), at - 30)


async def _check_at(app, record, at: float, body: bytes | Exception) -> str:
    """One timer check through the real check_njt, its clock standing at `at` throughout, so
    the check takes its body, ends and stamps its hold at `at`."""
    return await static_refresh.check_njt(app, record, "timer", io_for(Clock(at), body=body))


async def _served_hold(app) -> dict:
    """static_archives.njt's hold fields as /api/status serves them (ruling O (c)): what the
    operator reads to tell a hold the interlock judged, which no bound ends, from one Q21's
    bound will end, and when."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://status") as client:
        entry = (await client.get("/api/status")).json()["static_archives"]["njt"]
    return {
        key: entry[key]
        for key in ("last_check", "held_back_since", "held_unjudged_since", "next_check_at")
    }


@pytest.mark.parametrize(
    ("unjudged", "unjudged_counts"),
    [
        pytest.param(_STALE, _NO_USABLE_BODY, id=_STALE),
        pytest.param(_FOUR_TRAINS, _FOUR_TRAINS_AT_HOBOKEN, id=_FOUR_TRAINS),
    ],
)
async def test_a_stop_arm_hold_a_period_old_is_kept_by_a_check_that_cannot_judge(
    njt_world, live, unjudged, unjudged_counts
):
    """THE AS-BUILT PIN REVERSED (ruling O, Claude's sixth pass on PR #165, on the sixth
    review round's F2 and the sixth outside review's second finding). Hoboken's 63 renumbered
    9063 in the candidate, held by the stop arm on the capture, 36 calls beside 0: a hold the
    interlock judged. A timer period later a check cannot judge, its body too old or four
    trains thin. Q21's bound counted its period from held_back_since, which the judged hold
    had set, so that check promoted the candidate and Hoboken's trains left their board; but
    the bound exists so that not knowing cannot keep a publication out, and here the
    interlock knew. Now that check holds and starts the bound's count, and the candidate is
    held a second short of a full period from it and promoted at it.

    Read where the operator reads it, /api/status's static_archives.njt (ruling O (c)):
    held_unjudged_since null after the judged hold, which no bound ends, and then the first
    unjudged check's end; held_back_since the candidate's first hold throughout, served as
    before; next_check_at the rung until the bound comes first."""
    # The worker's own record, so /api/status serves the checks below (njt_archive_entry reads
    # static_refresh.njt). Assigned, not patched: njt_world removed it with monkeypatch, which
    # puts it back at teardown (the pin of PR #130).
    worker = static_refresh.RefreshWorker(njt_world, io_for(Clock(TU_NOW)))
    njt_world.state.static_refresh = worker
    record = worker.njt
    candidate = archive(_hoboken_renumbered())

    judged = TU_NOW + 60
    keep_body(njt_world, TU, TU_NOW)
    assert await _check_at(njt_world, record, judged, candidate) == "held_back"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": _HOBOKEN_SHORT,
    }
    assert await _served_hold(njt_world) == {
        "last_check": "held_back",
        "held_back_since": judged,
        "held_unjudged_since": None,
        "next_check_at": judged + 600,
    }

    first = judged + PERIOD
    _keep_a_body_no_decode_can_judge(njt_world, unjudged, first)
    assert await _check_at(njt_world, record, first, candidate) == "held_back", (
        "promoted here before ruling O"
    )
    assert njt_world.state.static["njt"] is live
    assert record.interlock_counts == unjudged_counts
    assert await _served_hold(njt_world) == {
        "last_check": "held_back",
        "held_back_since": judged,
        "held_unjudged_since": first,
        "next_check_at": first + 1200,
    }

    _keep_a_body_no_decode_can_judge(njt_world, unjudged, first + PERIOD - 1)
    assert await _check_at(njt_world, record, first + PERIOD - 1, candidate) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert await _served_hold(njt_world) == {
        "last_check": "held_back",
        "held_back_since": judged,
        "held_unjudged_since": first,
        "next_check_at": first + PERIOD,
    }, "a second short of the period, its next check the bound, sooner than the rung"

    _keep_a_body_no_decode_can_judge(njt_world, unjudged, first + PERIOD)
    assert await _check_at(njt_world, record, first + PERIOD, candidate) == "promoted"
    assert njt_world.state.static["njt"].identity.content == (
        static_shared.archive_content_digest(candidate)
    )
    assert record.interlock_counts == unjudged_counts
    assert await _served_hold(njt_world) == {
        "last_check": "promoted",
        "held_back_since": None,
        "held_unjudged_since": None,
        "next_check_at": first + 2 * PERIOD,
    }


async def test_a_judged_hold_between_two_runs_no_decode_could_judge_starts_the_count_again(
    njt_world, live
):
    """RULING O (a), through the real check: the period runs from the first hold of an
    UNBROKEN run of holds no decode could judge, and a hold the interlock judged ends the run
    and its count. Hoboken's candidate is held with no usable body (a run from `first`), then
    judged on the capture (36 calls beside 0), then not judged again from the instant the
    first run's bound would have fallen: held there, where a count kept from `first` would
    have promoted it, and promoted a full period after the second run's first hold.

    THE PULL-BACK READS THE SAME INSTANT (ruling O (b), _held_bound): a failed transfer after
    the judged hold waits its whole period, since no bound ends a judged hold, and one inside
    the second run is pulled back to that run's bound, not to a period after the candidate's
    first hold, which has passed."""
    record = static_refresh.ArchiveRefresh()
    candidate = archive(_hoboken_renumbered())
    upstream = njt_auth.NjtUpstreamError("NJ Transit returned HTTP 503")

    def hold() -> tuple:
        return (record.held_back_since, record.held_unjudged_since, record.next_check_at)

    first = TU_NOW + 60
    keep_body(njt_world, TU, first - 601)
    assert await _check_at(njt_world, record, first, candidate) == "held_back"
    assert record.interlock_counts == _NO_USABLE_BODY
    assert hold() == (first, first, first + 600)

    judged = first + 600
    keep_body(njt_world, TU, judged - 30)
    assert await _check_at(njt_world, record, judged, candidate) == "held_back"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": _HOBOKEN_SHORT,
    }
    assert hold() == (first, None, judged + 1200), "the run and its count ended"

    assert await _check_at(njt_world, record, judged + 1200, upstream) == "failed"
    assert hold() == (first, None, judged + 1200 + PERIOD), "no bound to pull it back to"

    second = first + PERIOD
    keep_body(njt_world, TU, second - 601)
    assert await _check_at(njt_world, record, second, candidate) == "held_back", (
        "the first run's bound, which the judged hold ended"
    )
    assert njt_world.state.static["njt"] is live
    assert record.interlock_counts == _NO_USABLE_BODY
    assert hold() == (first, second, second + 2400)

    assert await _check_at(njt_world, record, second + 600, upstream) == "failed"
    assert hold() == (first, second, second + PERIOD), "pulled back to the second run's bound"

    keep_body(njt_world, TU, second + PERIOD - 1 - 601)
    assert await _check_at(njt_world, record, second + PERIOD - 1, candidate) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert hold() == (first, second, second + PERIOD)

    keep_body(njt_world, TU, second + PERIOD - 601)
    assert await _check_at(njt_world, record, second + PERIOD, candidate) == "promoted"
    assert njt_world.state.static["njt"].identity.content == (
        static_shared.archive_content_digest(candidate)
    )
    assert hold() == (None, None, second + 2 * PERIOD)


# The candidate's entry where the interlock judged a hold by an arm other than the stop arm,
# each on the capture beside a live side in step (_IN_STEP). The MISS arm: a publication the
# trains are not on (renamed_trips), none of the 86 joining, all 86 missed beside 0. Behind:
# every train number moved one (_train_numbers_moved), all 86 checked contradicted.
_MISSED_EVERY_TRAIN = {
    "joined": 0,
    "checked": 0,
    "number_mismatches": 0,
    "missed": 86,
    "absent_stop_trips": 0,
    "absent_stop_calls": 0,
    "measured_pairs": 1130,
    "fast_pairs": 8,
    "stop_past": False,
}
_BEHIND_ON_EVERY_TRAIN = {
    "joined": 86,
    "checked": 86,
    "number_mismatches": 86,
    "missed": 0,
    "absent_stop_trips": 0,
    "absent_stop_calls": 0,
    "measured_pairs": 1130,
    "fast_pairs": 8,
    "stop_past": False,
}


@pytest.mark.parametrize(
    ("parts", "judged_counts"),
    [
        pytest.param(renamed_trips, _MISSED_EVERY_TRAIN, id="the MISS arm"),
        pytest.param(lambda: _train_numbers_moved(members()), _BEHIND_ON_EVERY_TRAIN, id="behind"),
    ],
)
async def test_holds_judged_by_the_miss_arm_and_behind_are_kept_a_period_on(
    njt_world, live, parts, judged_counts
):
    """RULING O (d): "a MISS-arm or behind-arm hold the same", through the real check. The
    count from held_back_since predates the stop arm, and it undid a hold by any arm. Each
    candidate is held on the capture by its own arm, and a timer period later, the trains
    poll's body still the one decoded then and too old to judge, it is held, where that count
    promoted it. The check starts the bound's count, so its next check is the rung and not
    the bound a period after the judged hold."""
    record = static_refresh.ArchiveRefresh()
    candidate = archive(parts())
    judged = TU_NOW + 60
    keep_body(njt_world, TU, TU_NOW)
    assert await _check_at(njt_world, record, judged, candidate) == "held_back"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": judged_counts,
    }
    assert (record.held_back_since, record.held_unjudged_since) == (judged, None)

    later = judged + PERIOD
    assert await _check_at(njt_world, record, later, candidate) == "held_back", (
        "promoted here before ruling O"
    )
    assert njt_world.state.static["njt"] is live
    assert record.interlock_counts == _NO_USABLE_BODY
    assert (record.held_back_since, record.held_unjudged_since, record.next_check_at) == (
        judged,
        later,
        later + 1200,
    )


async def test_another_candidates_hold_no_decode_could_judge_starts_its_own_run(njt_world, live):
    """RULING O (a)'s run is of ONE candidate. Hoboken's candidate is held by the stop arm on
    the capture, then with the body grown too old (its run from `run`); then a publication of
    another content is held with no usable body. Its run is its own, from its own first hold,
    as held_back_since is: at the instant the first candidate's bound would fall it is held,
    and its next check is its own bound."""
    record = static_refresh.ArchiveRefresh()
    hoboken, other = archive(_hoboken_renumbered()), archive(renamed_trips())
    keep_body(njt_world, TU, TU_NOW)
    assert await _check_at(njt_world, record, TU_NOW + 60, hoboken) == "held_back"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": _IN_STEP,
        "candidate": _HOBOKEN_SHORT,
    }
    run = TU_NOW + 660
    assert await _check_at(njt_world, record, run, hoboken) == "held_back"
    assert record.interlock_counts == _NO_USABLE_BODY
    assert (record.held_back_since, record.held_unjudged_since) == (TU_NOW + 60, run)

    own = run + 600
    assert await _check_at(njt_world, record, own, other) == "held_back"
    assert (record.held_back_since, record.held_back_content, record.held_unjudged_since) == (
        own,
        static_shared.archive_content_digest(other),
        own,
    )
    assert await _check_at(njt_world, record, run + PERIOD, other) == "held_back"
    assert njt_world.state.static["njt"] is live
    assert (record.held_back_since, record.held_unjudged_since, record.next_check_at) == (
        own,
        own,
        own + PERIOD,
    )


# ---------------------------------------------------------------------------
# The hold's two fields and consecutive_failures (the second and fourth rulings)
# ---------------------------------------------------------------------------


async def _hold(app, record, clock, candidate_raw, *, trigger="timer"):
    keep_body(app, TU, clock.now - 30)
    outcome = await static_refresh.check_njt(
        app, record, trigger, io_for(clock, body=candidate_raw)
    )
    assert outcome == "held_back"


async def test_a_failed_check_then_a_hold_reads_consecutive_failures_zero(live):
    """THE CASE MUTATION 13 NEEDS: a held-back check is a good check, which resets the
    count; counted apart, as a deferral is, the count would read 1 after it."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    await static_refresh.check_njt(
        app,
        record,
        "timer",
        io_for(clock, body=njt_auth.NjtUpstreamError("NJ Transit returned HTTP 503")),
    )
    assert (record.last_check, record.consecutive_failures) == ("failed", 1)
    await _hold(app, record, clock, archive(renamed_trips()))
    assert record.consecutive_failures == 0


async def test_a_second_hold_of_one_content_keeps_its_time_and_another_takes_its_own(live):
    """THE CASE MUTATION 14 NEEDS: held_back_since is the FIRST hold's time while later
    holds are of the same content, and a hold of another content takes its own."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    e_raw = archive(renamed_trips("R"))
    await _hold(app, record, clock, e_raw)
    clock.advance(600)
    await _hold(app, record, clock, e_raw)
    assert (record.held_back_since, record.held_back_content) == (
        TU_NOW + 60,
        static_shared.archive_content_digest(e_raw),
    )
    f_raw = archive(renamed_trips("S"))
    clock.advance(1200)
    await _hold(app, record, clock, f_raw)
    assert (record.held_back_since, record.held_back_content) == (
        TU_NOW + 60 + 1800,
        static_shared.archive_content_digest(f_raw),
    )


async def test_failed_and_deferred_checks_between_holds_leave_both_fields(live):
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    e_raw = archive(renamed_trips())
    await _hold(app, record, clock, e_raw)
    held = (record.held_back_since, record.held_back_content)
    clock.advance(600)
    failed = io_for(clock, body=njt_auth.NjtUpstreamError("NJ Transit request failed"))
    assert await static_refresh.check_njt(app, record, "timer", failed) == "failed"
    assert (record.held_back_since, record.held_back_content) == held
    assert record.interlock_counts is None
    clock.advance(600)
    no_token = io_for(clock, body=e_raw, borrowed=None)
    assert await static_refresh.check_njt(app, record, "timer", no_token) == "deferred"
    assert (record.held_back_since, record.held_back_content) == held
    assert (record.interlock_counts, record.next_check_at) == (None, None)
    assert record.consecutive_failures == 1, "a deferral neither counts nor resets"


async def test_a_refused_check_of_the_held_content_leaves_the_hold_and_of_another_clears_it(
    tmp_path, live
):
    """THE CASE MUTATION 16 NEEDS (the fourth ruling). A hold on candidate E. E refused on a
    later injected Eastern date, by Q12 (a): its calendar runs no service that day while the
    live one does, and the refusal is of the held content, which leaves the hold. Then a
    candidate of ANOTHER content refused by a gate (a stops.txt of headers only) clears both
    fields: a changed publication is a new candidate."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    e_parts = renamed_trips()
    # E schedules service on the capture's day and not on 20260902.
    services = sorted(
        {line.split(",")[2] for line in e_parts["trips.txt"].decode().split("\r\n")[1:] if line}
    )
    e_parts["calendar_dates.txt"] = (
        "service_id,date,exception_type\r\n"
        + "".join(f"{s},20260901,1\r\n{s},20270501,1\r\n" for s in services)
    ).encode()
    e_raw = archive(e_parts)
    clock = Clock(TU_NOW + 60)
    await _hold(app, record, clock, e_raw)
    held = (record.held_back_since, record.held_back_content)
    assert record.interlock_counts["candidate"]["joined"] == 0, "the hold judged"
    assert live.calendar.runs_on("20260902")

    clock.now = noon("20260902")
    outcome = await static_refresh.check_njt(app, record, "timer", io_for(clock, body=e_raw))
    assert outcome == "refused"
    assert record.last_refresh_error.startswith(
        "invalid archive: schedules no service today (20260902)"
    )
    assert (record.held_back_since, record.held_back_content) == held
    assert record.interlock_counts is None, "a refusal judged nothing (the third ruling)"

    other = members()
    other["stops.txt"] = other["stops.txt"].split(b"\r\n", 1)[0] + b"\r\n"
    clock.advance(600)
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(clock, body=archive(other))
    )
    assert outcome == "refused"
    assert (record.held_back_since, record.held_back_content) == (None, None)
    assert record.interlock_counts is None
    assert record.consecutive_failures == 2
    assert app.state.static["njt"] is live, "a refusal never touches the live generation"


async def test_a_refused_check_that_reached_no_content_leaves_the_hold(live):
    """An archive cut short has no central directory zipfile can read, so no content: refused
    as "not a readable zip archive" (3.4's table), the hold left as it was."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    await _hold(app, record, clock, archive(renamed_trips()))
    held = (record.held_back_since, record.held_back_content)
    cut = archive(retitled())[:30_000]
    assert static_shared.archive_content_digest(cut) is None
    clock.advance(600)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=cut)) == "refused"
    )
    assert record.last_refresh_error.startswith("invalid archive: not a readable zip archive")
    assert (record.held_back_since, record.held_back_content) == held


async def test_unchanged_clears_the_hold_and_judges_nothing(live):
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    await _hold(app, record, clock, archive(renamed_trips()))
    clock.advance(600)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=archive()))
        == "unchanged"
    )
    assert (record.held_back_since, record.held_back_content, record.interlock_counts) == (
        None,
        None,
        None,
    )
    assert (record.last_refresh_error, record.consecutive_failures) == (None, 0)


async def test_a_cold_start_promotion_judges_nothing(live):
    """A cold start has no interlock (3.9): its promotion is the archive's first `promoted`
    check, by trigger cold-start, interlock_counts null, the timer from its instant."""
    app = world(live)
    worker = static_refresh.RefreshWorker(app, io_for(Clock(TU_NOW)))
    promoted = static_refresh.assign_njt(app, live, now=TU_NOW)
    worker.cold_start_promoted(
        promoted,
        {"vm_rss_kb_before": 1, "vm_rss_kb_after": 2, "vm_hwm_kb_before": 3, "vm_hwm_kb_after": 4},
    )
    record = worker.njt
    assert (record.last_check, record.last_check_trigger) == ("promoted", "cold-start")
    assert (record.last_checked_at, record.next_check_at) == (TU_NOW, TU_NOW + PERIOD)
    assert record.interlock_counts is None
    assert record.last_build_memory == {
        "vm_rss_kb_before": 1,
        "vm_rss_kb_after": 2,
        "vm_hwm_kb_before": 3,
        "vm_hwm_kb_after": 4,
    }


# ---------------------------------------------------------------------------
# What a refresh refuses that a cold start promotes: Q12 (a), Q13, items 13 and 14
# ---------------------------------------------------------------------------


async def _cold_start(
    tmp_path, monkeypatch, raw: bytes, now: float
) -> njt_static.NjtGeneration | None:
    """The real cold start's load over a fake getGTFS serving `raw`: one mint, one download."""
    configure_njt(monkeypatch)
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    cache = tmp_path / "coldstart" / "gtfs_njt.zip"
    monkeypatch.setattr(njt_static, "NJT_STATIC_ZIP", cache)

    async def transport(url, form, timeout_s):
        if url.endswith("getToken"):
            return 200, b'{"UserToken":"cold"}'
        return 200, raw

    monkeypatch.setattr(njt_auth, "_httpx_post", transport)
    return await njt_static.load_njt_static(now=now)


def _shift_to_future(day: str) -> int:
    """m8_calendar_and_age.py's shift: the fixture moved so its first day is 30 days after
    `day`, which on 20261128 is the design's 132 days."""
    first = datetime.strptime("20260818", "%Y%m%d").toordinal()
    return datetime.strptime(day, "%Y%m%d").toordinal() - first + 30


@pytest.mark.parametrize(
    "shape",
    ["the fixture shifted 132 days", "a calendar whose only added day is 20270127"],
)
async def test_a_candidate_that_runs_no_service_today_is_refused_in_a_refresh_and_promoted_cold(
    tmp_path, live, monkeypatch, shape
):
    """Q12 (a) IN ITS TWO MEASURED SHAPES, the design's shift of 132 days from 20261128 and
    its only day 20270127, judged on 20261130: the fixture's 131 trips run on no weekend
    day, and a day counts only where a trip's service runs (change 2 of Claude's pass on PR
    #163), so the Saturday the design measured on is a day the live fixture runs nothing.
    In a refresh, refused with the live generation the same object; the same archive at a
    cold start, promoted as today."""
    assert _shift_to_future("20261128") == 132
    raw = archive(
        calendar_shifted(132) if shape.startswith("the fixture") else only_day("20270127")
    )
    now = noon("20261130")
    assert live.calendar.runs_on("20261130"), "precondition: the live one runs that day"
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    outcome = await static_refresh.check_njt(app, record, "timer", io_for(Clock(now), body=raw))
    assert outcome == "refused"
    assert record.last_refresh_error == (
        "invalid archive: schedules no service today (20261130), where the schedule serving does"
    )
    assert app.state.static["njt"] is live
    assert record.interlock_counts is None

    cold = await _cold_start(tmp_path, monkeypatch, raw, now)
    assert cold is not None and cold.identity.content == static_shared.archive_content_digest(raw)


def _real_door(monkeypatch, served: bytes) -> list[str]:
    """The refresh's real transfer (njt_static.fetch_borrowed, njt_auth.njt_post_borrowed)
    over a transport that serves `served` for getGTFS; returns the URLs posted."""
    configure_njt(monkeypatch)
    posted: list[str] = []

    async def transport(url, form, timeout_s):
        posted.append(url.rsplit("/", 1)[-1])
        if url.endswith("getToken"):
            return 200, b'{"UserToken":"minted"}'
        return 200, served

    monkeypatch.setattr(njt_auth, "_httpx_post", transport)
    monkeypatch.setattr(njt_static, "NJT_STATIC_URL", "http://127.0.0.1:9/getGTFS")
    return posted


async def _refused_in_a_refresh_and_cold(tmp_path, live, monkeypatch, raw: bytes):
    """(the refresh's outcome, its error, the generation a cold start of the same bytes
    promotes or None), the refresh over the real door: the live generation the same object
    after it and 0 getToken POSTs from it."""
    assert static_shared.archive_content_digest(raw) is not None, "its content is known"
    posted = _real_door(monkeypatch, raw)
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60))
    io.fetch = lambda token: njt_static.fetch_borrowed(token)
    outcome = await static_refresh.check_njt(app, record, "timer", io)
    assert app.state.static["njt"] is live
    assert posted == ["getGTFS"], "0 getToken POSTs from the refresh"
    cold = await _cold_start(tmp_path, monkeypatch, raw, TU_NOW + 60)
    return outcome, record.last_refresh_error, cold


@pytest.mark.parametrize(
    ("damage", "reason"),
    [
        ("bytes before the archive's start", "invalid archive: bytes before the archive's start"),
        ("a member name appears twice", "invalid archive: a member name appears twice"),
        ("33 bytes after the archive's end", "invalid archive: bytes after the archive's end"),
    ],
)
async def test_framing_a_cold_start_promotes_is_refused_in_a_refresh(
    tmp_path, live, monkeypatch, damage, reason
):
    """THE RULINGS' ITEMS 13 AND 14, AND Q13. In a refresh each is refused with its reason,
    its content known, the live generation the same object and 0 getToken POSTs; at a cold
    start each is promoted as today (and the trailing bytes recorded in the identity). The
    repeated name is two whole entries, which every interpreter reads (change 5 of Claude's
    pass on PR #163)."""
    good = archive(retitled())
    if damage.startswith("bytes before"):
        raw = b"\x00" * 100 + good
    elif damage.startswith("a member"):
        raw = archive(retitled(), duplicate="stops.txt")
        assert _reads_every_entry(raw), "zipfile reads both entries on this interpreter"
    else:
        raw = good + b'{"errorMessage":"Invalid token."}'
    outcome, error, cold = await _refused_in_a_refresh_and_cold(tmp_path, live, monkeypatch, raw)
    assert (outcome, error) == ("refused", reason)
    assert cold is not None
    assert cold.identity.trailing_bytes == (33 if damage.startswith("33") else 0)


def _reads_every_entry(raw: bytes) -> bool:
    """zipfile's own verdict, on the interpreter running this test, on reading every entry
    of the central directory and every name through its lookup."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf, warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for info in zf.infolist():
                zf.read(info)
            for name in zf.namelist():
                zf.read(name)
        return True
    except zipfile.BadZipFile:
        return False


async def test_a_repeated_name_sharing_one_header_agrees_with_zipfiles_own_verdict(
    tmp_path, live, monkeypatch
):
    """THE OTHER SHAPE OF ITEM 14: two central-directory entries of stops.txt pointing at one
    local header. Where the running zipfile reads it (3.12.13, 3.14.3), it is item 14's
    case: refused in a refresh as "a member name appears twice" and promoted at a cold
    start. Where it does not (3.12.3: "Overlapped entries: 'stops.txt' (possible zip
    bomb)"), the cold start's own gate refuses it first, in a refresh and at a cold start,
    naming stops.txt."""
    raw = archive(retitled(), shared_header="stops.txt")
    reads = _reads_every_entry(raw)
    outcome, error, cold = await _refused_in_a_refresh_and_cold(tmp_path, live, monkeypatch, raw)
    assert outcome == "refused"
    if reads:
        assert error == "invalid archive: a member name appears twice"
        assert cold is not None
    else:
        assert error.startswith("invalid archive: stops.txt"), error
        assert cold is None


def _opens(raw: bytes) -> bool:
    """zipfile's own verdict, on the interpreter running this test."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)):
            return True
    except Exception:  # noqa: BLE001 - any failure to open is "does not open"
        return False


@pytest.mark.parametrize("trailing", [65_535, 65_536, 65_537])
async def test_near_zipfiles_bound_a_refresh_agrees_with_zipfiles_own_verdict(live, trailing):
    """THE RULINGS' ITEMS 5 AND 12: no test pins the bound. During a hold on E, a candidate
    of another content followed by `trailing` zero bytes is refused either way: where the
    running zipfile opens it, under Q13 with its content known, which clears the hold;
    where it cannot, as reaching no content, which leaves it (3.12.3 opens 65,536 bytes
    after an archive, 3.12.13 and 3.14.3 do not)."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    await _hold(app, record, clock, archive(renamed_trips()))
    held = (record.held_back_since, record.held_back_content)
    raw = archive(retitled()) + b"\x00" * trailing
    opens = _opens(raw)
    clock.advance(600)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=raw)) == "refused"
    )
    if opens:
        assert record.last_refresh_error == "invalid archive: bytes after the archive's end"
        assert (record.held_back_since, record.held_back_content) == (None, None)
    else:
        assert record.last_refresh_error.startswith("invalid archive: not a readable zip archive")
        assert (record.held_back_since, record.held_back_content) == held
    assert app.state.static["njt"] is live


async def test_trailing_bytes_after_the_live_publication_read_unchanged(live):
    """Q13 refuses a CHANGED download (4.1): the publication the process serves, served again
    with bytes after it, has the same content and reads unchanged, nothing gated or built."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    raw = archive() + b'{"errorMessage":"Invalid token."}'
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(Clock(TU_NOW), body=raw))
        == "unchanged"
    )


async def test_bad_geometry_is_refused_over_lines_that_draw_and_promoted_over_none(tmp_path, live):
    """THE DECORATIVE GATE IN REPLACING MODE (3.3; mutation 5). Over a live generation whose
    lines draw, a candidate whose shapes.txt draws nothing is refused, and /api/njt-routes
    keeps the live lines (mutation 6 would serve none); over one promoted without its lines,
    the same candidate is promoted, its member named degraded, as a cold start would."""
    bad = retitled()
    bad["shapes.txt"] = bad["shapes.txt"].split(b"\r\n", 1)[0] + b"\r\n"
    raw = archive(bad)
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(Clock(TU_NOW + 60), body=raw))
        == "refused"
    )
    assert record.last_refresh_error.startswith("invalid archive: shapes.txt")
    assert app.state.static["njt"] is live and len(app.state.static["njt"].routes) == 11

    lineless = static_shared.ArchiveIdentity(
        **{**vars(live.identity), "degraded_members": {"shapes.txt": "draws nothing"}}
    )
    app = world(njt_static.NjtGeneration(**{**vars(live), "identity": lineless, "routes": []}))
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(Clock(TU_NOW + 60), body=raw))
        == "promoted"
    )
    assert list(app.state.static["njt"].identity.degraded_members) == ["shapes.txt"]


# ---------------------------------------------------------------------------
# The rulings on "Open at the build": items 1, 2 and 4
# ---------------------------------------------------------------------------


async def test_the_timer_and_the_rung_run_from_the_checks_end(live):
    """ITEMS 1 AND 2. A check whose download takes 90 s on the clock: last_checked_at is the
    clock at its END, and next_check_at is that end plus the period, not the start's; a
    held-back check's next is its end plus the rung."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    started = clock.now
    io = io_for(clock, body=archive(), during_fetch=90)
    assert await static_refresh.check_njt(app, record, "timer", io) == "unchanged"
    assert record.last_checked_at == started + 90
    assert record.next_check_at == started + 90 + PERIOD
    assert record.next_check_at != started + PERIOD

    started = clock.now
    keep_body(app, TU, clock.now)
    io = io_for(clock, body=archive(renamed_trips()), during_fetch=90)
    assert await static_refresh.check_njt(app, record, "timer", io) == "held_back"
    assert record.last_checked_at == started + 90 == record.held_back_since
    assert record.next_check_at == started + 90 + 600


@pytest.mark.parametrize(
    ("age_at_start", "held_for", "judged"),
    [
        (590, 20, False),  # 590 s at the check's start, 610 s when the interlock takes it
        (599, 0, True),
        (600, 0, True),  # within the bound, as a row exactly OBS_MAX_S old is
        (601, 0, False),
    ],
)
async def test_the_bodys_age_is_taken_when_the_interlock_takes_it(
    live, age_at_start, held_for, judged
):
    """ITEM 4. The age is the interlock's moment less the poll's decode time, on the wall
    clock, within at exactly OBS_MAX_S: a body 590 s old when the check starts and 610 s
    old after a download held 20 s is past the bound, so neither decode can judge and the
    counts are null; 599 s and 600 s are judged (both decodes' counts); 601 s is not."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 1000)
    keep_body(app, TU, clock.now - age_at_start)
    io = io_for(clock, body=archive(renamed_trips()), during_fetch=held_for)
    assert await static_refresh.check_njt(app, record, "timer", io) == "held_back"
    if judged:
        assert record.interlock_counts["trip_updates"] == 112
        assert record.interlock_counts["live"] == {
            "joined": 86,
            "checked": 86,
            "number_mismatches": 0,
            "missed": 0,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        }
    else:
        assert record.interlock_counts == {"trip_updates": None, "live": None, "candidate": None}


# ---------------------------------------------------------------------------
# Borrow, never mint (3.4; Q2, Q18; 5.1 item 25)
# ---------------------------------------------------------------------------


class MonoClock:
    """The token cache's monotonic clock, moved by the test."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


async def _cache_with_a_token(clock: MonoClock) -> njt_auth.TokenCache:
    cache = njt_auth.TokenCache(clock=clock, wall_clock=lambda: noon("20261128") - 3 * 3600)

    async def mint():
        return "tok-1"

    assert await cache.get(mint) == "tok-1"
    return cache


async def test_borrow_reads_the_token_the_pollers_are_served_and_never_mints():
    """The borrow is a pure read (3.4): the live token under MAX_TOKEN_AGE_S; none at the
    ceiling outside a hold, where the next poll mints as it would anyway; and through a
    hold the held token whatever its age (R5b's shape; 5.1 item 25, reversed)."""
    clock = MonoClock()
    cache = await _cache_with_a_token(clock)
    requests = cache.mint_requests
    clock.now += 6 * 3600
    assert cache.borrow() == njt_auth.BorrowedToken("tok-1", 1)
    clock.now += 6 * 3600  # exactly MAX_TOKEN_AGE_S: over-age, as _live_token reads it
    assert cache.borrow() is None
    cache._allowance_spent = cache._allowance  # the day's allowance spent: an allowance hold
    assert cache._spend_allowance() is not None
    assert cache.cooldown_remaining() is not None
    assert cache.borrow() == njt_auth.BorrowedToken("tok-1", 1), "the over-age token, held"
    assert cache.mint_requests == requests, "a borrow sends no getToken POST"
    cache.invalidate("tok-1")
    assert cache.borrow() is None, "a token NJ Transit refused is not there to borrow"


async def test_the_borrowed_post_confirms_nothing_invalidates_nothing_and_mints_nothing(
    monkeypatch,
):
    """MUTATIONS 3, 9 AND 10, at the door. A 200 on the borrowed token leaves it unconfirmed
    and still fresh (confirm would end both); a refusal leaves it cached (invalidate would
    drop it before any poll met the refusal); and neither sends a getToken POST."""
    clock = MonoClock()
    cache = await _cache_with_a_token(clock)
    # THE PROCESS'S CACHE IS THIS ONE. The door takes no cache argument, so a confirm or an
    # invalidate added to it could reach only njt_auth.TOKEN_CACHE; a cache of the test's
    # own, unseen by the door, would hold whatever the door did.
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", cache)
    configure_njt(monkeypatch)
    posted: list[str] = []
    answers = {"getGTFS": (200, b"PK body")}

    async def transport(url, form, timeout_s):
        name = url.rsplit("/", 1)[-1]
        posted.append(name)
        return answers[name]

    borrowed = cache.borrow()
    body = await njt_auth.njt_post_borrowed(
        "http://127.0.0.1:9/getGTFS", {}, borrowed, transport=transport
    )
    assert body == b"PK body"
    assert cache.is_fresh("tok-1"), "not confirmed: the token's state is the pollers'"
    assert cache._unconfirmed == "tok-1"
    answers["getGTFS"] = (500, b'{"errorMessage":"Invalid token."}')
    with pytest.raises(njt_auth.NjtTokenRefused):
        await njt_auth.njt_post_borrowed(
            "http://127.0.0.1:9/getGTFS", {}, borrowed, transport=transport
        )
    assert cache.peek() == "tok-1", "not invalidated"
    assert cache.cooldown_remaining() is None, "no hold started"
    assert posted == ["getGTFS", "getGTFS"]
    assert cache.mint_requests == 1, "the one mint that issued the token, and no other"


async def test_a_refused_token_is_posted_once_until_a_token_of_another_mint(live):
    """Q18 AND MUTATION 12: getGTFS refuses the borrowed token; the check defers; after the
    trains poll's next decode the same token is not posted again (one getGTFS POST across
    two decodes); a token of a different mint is."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    posts: list = []
    refused = njt_auth.NjtTokenRefused("NJ Transit refused the borrowed token (HTTP 500)")
    io = io_for(clock, body=refused, posts=posts)
    assert await static_refresh.check_njt(app, record, "timer", io) == "deferred"
    assert (record.waiting, record.next_check_at) == ("mint", None)
    assert await static_refresh.check_njt(app, record, "timer", io) == "deferred"
    assert len(posts) == 1, "one getGTFS POST on one refused token, across two decodes"
    io = io_for(clock, body=archive(), posts=posts, borrowed=njt_auth.BorrowedToken("tok-2", 2))
    assert await static_refresh.check_njt(app, record, "timer", io) == "unchanged"
    assert [p.token for p in posts] == ["tok-1", "tok-2"]


async def test_a_usage_limit_refusal_is_failed_and_waits_for_its_timer(live, monkeypatch):
    """Q2: getGTFS answering a usage-limit refusal (modelled on getToken's "Daily usage
    limit" body, njt_auth.py:140-143) is `failed` with that reason, counted, and waits for
    its timer: no rung, and 0 getToken POSTs."""
    configure_njt(monkeypatch)
    posted: list[str] = []

    async def transport(url, form, timeout_s):
        posted.append(url.rsplit("/", 1)[-1])
        return 500, b'{"errorMessage":"Daily usage limit of 10 exceeded"}'

    monkeypatch.setattr(njt_auth, "_httpx_post", transport)
    monkeypatch.setattr(njt_static, "NJT_STATIC_URL", "http://127.0.0.1:9/getGTFS")
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    io = io_for(clock)
    io.fetch = lambda token: njt_static.fetch_borrowed(token)
    assert await static_refresh.check_njt(app, record, "timer", io) == "failed"
    assert record.last_refresh_error == "NJ Transit getGTFS usage limit reached"
    assert (record.consecutive_failures, record.next_check_at) == (1, clock.now + PERIOD)
    assert posted == ["getGTFS"]


async def test_no_token_to_borrow_defers_until_the_trains_poll_decodes(live):
    """No token: `deferred`, nothing sent, next_check_at null; the worker's next check
    waits for the trains poll's next decode and a token to borrow."""
    app = world(live)
    clock = Clock(TU_NOW + 60)
    token = {"value": None}
    worker = static_refresh.RefreshWorker(app, io_for(clock, body=archive()))
    worker.io.borrow = lambda: token["value"]
    worker.cold_start_promoted(live, None)
    clock.now = worker.njt.next_check_at
    assert worker.next_action() == (clock.now, "timer")
    assert await worker.check("timer") == "deferred"
    assert worker.njt.next_check_at is None
    assert worker.next_action() is None, "nothing to borrow yet"
    token["value"] = njt_auth.BorrowedToken("tok-1", 1)
    assert worker.next_action() == (clock.now, "timer"), "the deferred check's trigger"


# ---------------------------------------------------------------------------
# last_build_memory (Q6) and what /api/status serves (3.5, 4.5)
# ---------------------------------------------------------------------------


def test_memory_is_read_from_proc_and_null_without_it(tmp_path):
    status = tmp_path / "status"
    status.write_text("Name:\tpython\nVmHWM:\t  310272 kB\nVmRSS:\t  301056 kB\n", encoding="ascii")
    assert static_refresh.read_memory(status) == {"vm_rss_kb": 301056, "vm_hwm_kb": 310272}
    assert static_refresh.read_memory(tmp_path / "absent") == {"vm_rss_kb": None, "vm_hwm_kb": None}


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="Linux's /proc only")
def test_memory_is_numbers_where_proc_exists():
    """Where /proc/self/status exists, as on Railway and on CI's runner, the reading is
    numbers: a resident set and a high-water mark at or above it (Q6)."""
    memory = static_refresh.read_memory()
    assert isinstance(memory["vm_rss_kb"], int) and memory["vm_rss_kb"] > 0
    assert isinstance(memory["vm_hwm_kb"], int) and memory["vm_hwm_kb"] >= memory["vm_rss_kb"]


async def test_each_check_that_builds_publishes_its_memory(live):
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    keep_body(app, TU, TU_NOW)
    await static_refresh.check_njt(
        app, record, "timer", io_for(Clock(TU_NOW + 60), body=archive(retitled()))
    )
    assert record.last_build_memory == {
        "vm_rss_kb_before": 300_000,
        "vm_rss_kb_after": 300_000,
        "vm_hwm_kb_before": 310_000,
        "vm_hwm_kb_after": 310_000,
    }
    memory = record.last_build_memory
    assert (
        await static_refresh.check_njt(
            app, record, "timer", io_for(Clock(TU_NOW + 90), body=archive(retitled()))
        )
        == "unchanged"
    )
    assert record.last_build_memory == memory, "a check that builds nothing keeps the last"


async def test_api_status_serves_njt_s_refresh_fields_and_the_interpreter(live, monkeypatch):
    """3.5'S FIELDS ON static_archives.njt, from the cold start's assignment on, and the
    interpreter's version (the rulings' item 12); an archive that holds no generation, the
    subway here, carries the new fields null."""
    state = app_module.app.state
    worker = static_refresh.RefreshWorker(app_module.app, io_for(Clock(TU_NOW)))
    monkeypatch.setattr(state, "static", {}, raising=False)
    monkeypatch.setattr(state, "static_refresh", worker, raising=False)
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})
    static_shared._record("subway", promoted=True)
    promoted = static_refresh.assign_njt(app_module.app, live, now=TU_NOW)
    worker.cold_start_promoted(promoted, None)
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://status") as client:
        body = (await client.get("/api/status")).json()
    assert body["python_version"] == sys.version
    njt = body["static_archives"]["njt"]
    assert njt["generation"]["content"] == live.identity.content
    assert njt["generation"]["service_through"] == "20270501"
    assert njt["last_promoted_at"] == njt["generation"]["promoted_at"] == TU_NOW
    assert {
        key: njt[key]
        for key in (
            "last_checked_at",
            "last_check",
            "last_check_trigger",
            "last_refresh_error",
            "consecutive_failures",
            "next_check_at",
            "held_back_since",
            "held_back_content",
            "interlock_counts",
            "last_build_memory",
        )
    } == {
        "last_checked_at": TU_NOW,
        "last_check": "promoted",
        "last_check_trigger": "cold-start",
        "last_refresh_error": None,
        "consecutive_failures": 0,
        "next_check_at": TU_NOW + PERIOD,
        "held_back_since": None,
        "held_back_content": None,
        "interlock_counts": None,
        "last_build_memory": None,
    }
    subway = body["static_archives"]["subway"]
    assert (subway["generation"], subway["last_check"], subway["consecutive_failures"]) == (
        None,
        None,
        None,
    )


# ---------------------------------------------------------------------------
# The validity trigger (Q19) and the worker's timetable
# ---------------------------------------------------------------------------


def test_the_validity_crossings_are_the_monitors_band_edges():
    """The trigger fires where the monitor's njt-static band changes (Q19's 30 days):
    "band" at the New York midnight after which fewer than 30 days of service lead today,
    "past" at the midnight after the last service day."""
    crossings = static_refresh.validity_crossings("20270501")
    assert crossings == {
        "band": datetime(2027, 4, 2, tzinfo=NYC_TZ).timestamp(),
        "past": datetime(2027, 5, 2, tzinfo=NYC_TZ).timestamp(),
    }
    band = [cm._njt_service_status("20270501", crossings["band"] + d, NYC_TZ)[0] for d in (-1, 0)]
    past = [cm._njt_service_status("20270501", crossings["past"] + d, NYC_TZ)[0] for d in (-1, 0)]
    assert (band, past) == ([cm.PASS, cm.WARN], [cm.WARN, cm.FAIL])


async def test_a_crossing_starts_a_check_before_the_timers_next_tick(live):
    """THE CROSSING OF THE LAST SERVICE DAY (6.1's acceptance; mutation 7): a check at once,
    `validity`, before the timer's next tick; and a generation promoted already past its
    span (or inside its band) is checked on its timer, the crossings behind it spent."""
    app = world(live)
    clock = Clock(datetime(2027, 5, 1, 23, 0, tzinfo=NYC_TZ).timestamp())
    worker = static_refresh.RefreshWorker(app, io_for(clock, body=archive()))
    worker.cold_start_promoted(live, None)
    assert "20270501" == live.identity.service_through
    past = static_refresh.validity_crossings("20270501")["past"]
    assert worker.next_action() == (past, "validity"), "the crossing is due before the timer"
    clock.now = past + 1
    assert worker.next_action() == (past + 1, "validity")
    assert await worker.check("validity") == "unchanged"
    assert worker.njt.last_check_trigger == "validity"
    assert worker.next_action() == (past + 1 + PERIOD, "timer"), "fired once, then the timer"

    later = static_refresh.RefreshWorker(app, io_for(Clock(past + 86_400), body=archive()))
    later.cold_start_promoted(live, None)
    assert later.next_action() == (past + 86_400 + PERIOD, "timer")


async def test_the_worker_loop_runs_a_due_check_and_promotes(tmp_path, live, monkeypatch):
    """The worker's own loop over a real event loop: a timer check falls due and promotes
    B, the generation readers hold then; the worker never starts a task of its own."""
    candidate_raw = archive(retitled())
    app = world(live)
    # THE CAPTURE'S OWN INSTANT, NOT THE WALL CLOCK: the fixture's service ends 20270501, and
    # a check judged after it would refuse the candidate as expired.
    clock = Clock(TU_NOW + 60)
    keep_body(app, TU, TU_NOW)
    worker = static_refresh.RefreshWorker(
        app,
        static_refresh.RefreshIO(
            clock=clock,
            borrow=lambda: njt_auth.BorrowedToken("tok-1", 1),
            fetch=lambda token: asyncio.sleep(0, candidate_raw),
            memory=lambda: dict(MEMORY),
        ),
    )
    worker.cold_start_promoted(static_refresh.assign_njt(app, live, now=clock.now - PERIOD), None)
    created: list = []
    real_create_task = asyncio.create_task
    monkeypatch.setattr(
        asyncio, "create_task", lambda *a, **k: created.append(a) or real_create_task(*a, **k)
    )
    runner = real_create_task(worker.run())
    try:
        for _ in range(500):
            if worker.njt.last_check == "promoted" and worker.njt.last_check_trigger == "timer":
                break
            await asyncio.sleep(0.01)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert worker.njt.last_check_trigger == "timer"
    assert app.state.static["njt"].identity.content == static_shared.archive_content_digest(
        candidate_raw
    )
    assert created == []


# ---------------------------------------------------------------------------
# The review round (the adversarial review at 487a9ab)
# ---------------------------------------------------------------------------


def _full_disk(_raw):
    raise OSError(28, "No space left on device")


async def test_a_fault_writing_the_stage_is_a_failed_check_that_waits_for_its_timer(
    live, monkeypatch
):
    """A FULL DATA DIRECTORY. The stage write raising after a changed download is this
    check's `failed`, with its reason, counted, and its next check at its timer: on
    /api/status, where before it was on no field and every decode downloaded again."""
    monkeypatch.setattr(static_refresh, "_write_stage", _full_disk)
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(clock, body=archive(retitled()))
    )
    assert outcome == "failed"
    assert record.last_refresh_error == "the check could not finish: OSError"
    assert (record.consecutive_failures, record.next_check_at) == (1, clock.now + PERIOD)
    assert static_shared.archive_status()["njt"]["last_download_error"] == (
        "the check could not finish: OSError"
    )
    assert app.state.static["njt"] is live


async def test_a_stage_write_cut_short_leaves_no_partial_file(tmp_path, live, monkeypatch):
    """The real _write_stage, its write failing after 1,000 bytes as a full volume does:
    no partial stage is left in the cache's directory, where each try left one."""
    real = static_refresh.tempfile.NamedTemporaryFile

    def cut_short(*args, **kwargs):
        handle = real(*args, **kwargs)

        def write(data):
            handle.file.write(data[:1000])
            raise OSError(28, "No space left on device")

        handle.write = write
        return handle

    monkeypatch.setattr(static_refresh.tempfile, "NamedTemporaryFile", cut_short)
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    for _ in range(3):
        outcome = await static_refresh.check_njt(
            app, record, "timer", io_for(clock, body=archive(retitled()))
        )
        assert outcome == "failed"
    assert sorted(path.name for path in (tmp_path / "cache").iterdir()) == []
    assert record.consecutive_failures == 3


async def test_a_fault_after_the_stage_is_failed_and_unlinks_it(tmp_path, live, monkeypatch):
    """A fault past the stage (the interlock's decode raising): `failed`, and the stage the
    check wrote is gone."""

    def broken(*_args):
        raise RuntimeError("a bug in the decode")

    monkeypatch.setattr(static_refresh, "_judge", broken)
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(clock, body=archive(retitled()))
    )
    assert (outcome, record.last_refresh_error) == (
        "failed",
        "the check could not finish: RuntimeError",
    )
    assert sorted(path.name for path in (tmp_path / "cache").iterdir()) == []
    assert app.state.static["njt"] is live


async def test_the_worker_sleeps_a_fault_out_whatever_decodes_come(live, monkeypatch):
    """A FAULT THE CHECK DOES NOT RECORD (a bug in the worker's own path) is slept out for
    IDLE_AFTER_ERROR_S: twenty trains decodes, which wake a deferred check, do not cut the
    sleep short and start no second check."""
    app = world(live)
    clock = Clock(TU_NOW + 60)
    slept: list[float] = []
    never = asyncio.Event()

    async def sleep(seconds):
        slept.append(seconds)
        await never.wait()

    io = io_for(clock, body=archive())
    io.sleep = sleep
    worker = static_refresh.RefreshWorker(app, io)
    worker.cold_start_promoted(live, None)
    clock.now = worker.njt.next_check_at
    checks: list[str] = []

    async def broken(_app, _record, trigger, _io):
        checks.append(trigger)
        raise RuntimeError("a bug")

    monkeypatch.setattr(static_refresh, "check_njt", broken)
    runner = asyncio.create_task(worker.run())
    try:
        for _ in range(20):
            worker.note_njt_decode()
            await asyncio.sleep(0.01)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert (checks, slept) == (["timer"], [60.0])


async def test_a_crossing_that_comes_during_a_deferral_is_answered_by_its_rerun(live):
    """ONE CHECK FOR ONE CROSSING. A timer check deferred an hundred seconds before the
    past crossing, re-run ten seconds after it once a token is there: that re-run is the
    crossing's check, `validity`, one getGTFS POST, and the next is the timer's."""
    app = world(live)
    past = static_refresh.validity_crossings("20270501")["past"]
    clock = Clock(past - PERIOD - 100)
    posts: list = []
    token: dict = {"value": None}
    worker = static_refresh.RefreshWorker(app, io_for(clock, body=archive(), posts=posts))
    worker.io.borrow = lambda: token["value"]
    worker.cold_start_promoted(live, None)
    clock.now = past - 100
    assert worker.next_action() == (past - 100, "timer")
    assert await worker.check("timer") == "deferred"
    clock.now = past + 10
    assert worker.next_action() is None, "nothing to borrow yet"
    token["value"] = njt_auth.BorrowedToken("tok-1", 1)
    assert worker.next_action() == (past + 10, "validity")
    assert await worker.check("validity") == "unchanged"
    assert worker.next_action() == (past + 10 + PERIOD, "timer"), "the crossing answered once"
    assert len(posts) == 1


async def test_a_refused_token_holds_the_worker_loop_to_one_post_and_the_loop_yields(live):
    """THE GUARD IN next_action, through the worker's own loop (Q18): getGTFS refuses the
    borrowed token; twenty decodes later it has been posted once, and the loop turned about
    once a decode. Without the guard the loop re-ran the check, which defers without an
    await, and never yielded: the process stopped serving."""
    app = world(live)
    clock = Clock(TU_NOW + 60)
    posts: list = []
    refused = njt_auth.NjtTokenRefused("NJ Transit refused the borrowed token (HTTP 500)")
    worker = static_refresh.RefreshWorker(app, io_for(clock, body=refused, posts=posts))
    worker.cold_start_promoted(live, None)
    clock.now = worker.njt.next_check_at
    turns = [0]
    real_next_action = worker.next_action

    def counted():
        turns[0] += 1
        if turns[0] > 10_000:
            raise RuntimeError("the worker re-evaluated 10,000 times without yielding")
        return real_next_action()

    worker.next_action = counted
    runner = asyncio.create_task(worker.run())
    try:
        for _ in range(20):
            worker.note_njt_decode()
            await asyncio.sleep(0.01)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert len(posts) == 1
    assert (worker.njt.last_check, worker.njt.waiting) == ("deferred", "mint")
    assert turns[0] < 100, f"{turns[0]} turns of the loop for 20 decodes"


async def test_a_token_of_another_mint_is_posted_with_no_decode_to_wake_the_worker(
    live, monkeypatch
):
    """Q18's "once the pollers are served a token of a different mint", with the trains
    poll decoding nothing (getTripUpdates failing): the worker reads the cache again each
    MINT_RECHECK_S and posts the new token, where it slept until a decode."""
    monkeypatch.setattr(static_refresh, "MINT_RECHECK_S", 0.02)
    app = world(live)
    clock = Clock(TU_NOW + 60)
    posts: list = []
    answers: list = [njt_auth.NjtTokenRefused("refused"), archive()]
    token = {"value": njt_auth.BorrowedToken("tok-1", 1)}

    async def fetch(borrowed):
        posts.append(borrowed)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    io = io_for(clock)
    io.fetch = fetch
    io.borrow = lambda: token["value"]
    worker = static_refresh.RefreshWorker(app, io)
    worker.cold_start_promoted(live, None)
    clock.now = worker.njt.next_check_at
    runner = asyncio.create_task(worker.run())
    try:
        for _ in range(200):
            if posts:
                break
            await asyncio.sleep(0.01)
        token["value"] = njt_auth.BorrowedToken("tok-2", 2)  # re-minted; no decode
        for _ in range(200):
            if worker.njt.last_check == "unchanged":
                break
            await asyncio.sleep(0.01)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert [borrowed.token for borrowed in posts] == ["tok-1", "tok-2"]
    assert worker.njt.last_check == "unchanged"


async def test_a_refused_check_after_a_promotion_publishes_null_counts(live):
    """The third ruling after a promotion: the promotion's counts are its own two decodes,
    and a refusal after it judged nothing, so null."""
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    assert (
        await static_refresh.check_njt(
            app, record, "timer", io_for(clock, body=archive(retitled()))
        )
        == "promoted"
    )
    assert record.interlock_counts["trip_updates"] is not None
    other = members()
    other["stops.txt"] = other["stops.txt"].split(b"\r\n", 1)[0] + b"\r\n"
    clock.advance(PERIOD)
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(clock, body=archive(other))
    )
    assert (outcome, record.interlock_counts) == ("refused", None)


def test_service_from_is_the_first_day_a_weekly_pattern_runs():
    """service_from for the weekly shape: a Saturdays-only pattern from Monday 20261130 with
    Saturday 20261205 removed first runs on 20261212, which runs_on agrees with; added days
    and a pattern starting on its own weekday read as before."""
    saturdays = (False, False, False, False, False, True, False)
    calendar = njt_static.ServiceCalendar(
        added=frozenset(),
        weekly=(("20261130", "20270501", saturdays, frozenset({"20261205"})),),
    )
    assert calendar.first_day() == "20261212"
    assert [calendar.runs_on(day) for day in ("20261130", "20261205", "20261212")] == [
        False,
        False,
        True,
    ]
    assert (
        njt_static.ServiceCalendar(
            added=frozenset({"20261201"}),
            weekly=(("20261205", "20270501", saturdays, frozenset()),),
        ).first_day()
        == "20261201"
    )
    assert (
        njt_static.ServiceCalendar(
            added=frozenset(), weekly=(("20261205", "20270501", saturdays, frozenset()),)
        ).first_day()
        == "20261205"
    )
    assert (
        njt_static.ServiceCalendar(
            added=frozenset(), weekly=(("20261130", "20261204", saturdays, frozenset()),)
        ).first_day()
        is None
    ), "a pattern none of whose days falls on its weekdays schedules nothing"


async def test_a_behind_run_held_under_another_generation_ends_at_the_swap(
    njt_world, live, monkeypatch
):
    """4.3's live-state rule, the poller's half: a run held under generation A says nothing
    about B. A decode under A carries A's run on; the first decode under B starts from none."""

    async def post(url, form=None, **_kwargs):
        return TU

    monkeypatch.setattr(njt_auth, "njt_post", post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)
    seen: list = []
    real_behind_run = njt_feed.behind_run

    def spy(run, report, now):
        seen.append(run)
        return real_behind_run(run, report, now)

    monkeypatch.setattr(njt_feed, "behind_run", spy)
    run = njt_feed.BehindRun(since=TU_NOW - 900, latest=TU_NOW - 20)
    njt_world.state.njt_behind_run = run
    njt_world.state.njt_rows_generation = live
    await pollers._refresh_njt(njt_world, None)
    static_refresh.assign_njt(njt_world, _renamed_stations(live), now=TU_NOW)
    njt_world.state.njt_behind_run = run
    await pollers._refresh_njt(njt_world, None)
    assert seen == [run, None]


def test_healthz_names_no_behind_run_held_under_another_generation(live):
    """4.3's live-state rule, /healthz's half: a run whose rows were decoded under another
    generation names a schedule the process no longer holds, so it is no run. From Step 2
    /healthz reads the three runs as the refresh does (static_refresh.read_evidence)."""
    run = njt_feed.BehindRun(since=1.0, latest=2.0)
    b = _renamed_stations(live)
    state = types.SimpleNamespace(static={"njt": b}, njt_behind_run=run, njt_rows_generation=live)
    assert static_refresh.read_evidence(state).behind is None
    state.njt_rows_generation = b
    assert static_refresh.read_evidence(state).behind is run


# ---------------------------------------------------------------------------
# The review round, its vacuity angle: rules a mutant could break with every test green
# ---------------------------------------------------------------------------


async def test_a_deferred_check_runs_again_at_the_trains_polls_next_decode(
    njt_world, live, monkeypatch
):
    """3.2's deferred row, through the real poll: a check deferred for want of a token runs
    again when the trains poll decodes, and not before. A token appearing wakes nothing; the
    poll's note to the worker does."""

    async def post(url, form=None, **_kwargs):
        return TU

    monkeypatch.setattr(njt_auth, "njt_post", post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)
    token: dict = {"value": None}
    clock = Clock(TU_NOW + 60)
    io = io_for(clock, body=archive())
    io.borrow = lambda: token["value"]
    worker = static_refresh.RefreshWorker(njt_world, io)
    # Assigned, not patched a second time (the pin of PR #130): njt_world's slot puts it back
    # at teardown (_no_refresh_worker).
    njt_world.state.static_refresh = worker
    worker.cold_start_promoted(live, None)
    clock.now = worker.njt.next_check_at
    runner = asyncio.create_task(worker.run())
    try:
        for _ in range(200):
            if worker.njt.last_check == "deferred":
                break
            await asyncio.sleep(0.01)
        assert worker.njt.last_check == "deferred"
        token["value"] = njt_auth.BorrowedToken("tok-1", 1)
        await asyncio.sleep(0.1)
        assert worker.njt.last_check == "deferred", "a token alone wakes nothing"
        await pollers._refresh_njt(njt_world, None)
        for _ in range(200):
            if worker.njt.last_check == "unchanged":
                break
            await asyncio.sleep(0.01)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert (worker.njt.last_check, worker.njt.last_check_trigger) == ("unchanged", "timer")


def test_held_back_checks_climb_q3s_rungs_jittered():
    """Q3's rungs for a hold: 10, 20 and 40 min, then every 60, from each check's end, each
    jittered 0.9 to 1.1 (4.10)."""
    record = static_refresh.ArchiveRefresh()
    end = 1000.0
    steps = []
    for _ in range(6):
        static_refresh.finish(
            record, "held_back", trigger="timer", ended_at=end, content="E", rand=lambda: 0.5
        )
        steps.append(record.next_check_at - end)
        end = record.next_check_at
    assert steps == pytest.approx([600, 1200, 2400, 3600, 3600, 3600])
    for rand, step in ((0.0, 540.0), (1.0, 660.0)):
        record = static_refresh.ArchiveRefresh()
        static_refresh.finish(
            record, "held_back", trigger="timer", ended_at=0.0, content="E", rand=lambda: rand
        )
        assert record.next_check_at == pytest.approx(step)


def _report(joined: int, checked: int, mismatches: int = 0) -> njt_feed.IdentityReport:
    warnings = [njt_feed.IdentityWarning(njt_feed.NUMBER_MISMATCH, "") for _ in range(mismatches)]
    return njt_feed.IdentityReport(joined=joined, checked=checked, warnings=warnings)


def _missing(missed: int) -> njt_feed.WitnessCounts:
    """A decode's witness read that misses `missed` of 90 running trains and leaves no call at
    an absent stop id: its two counts the interlock judges by, the MISS count and, from ruling
    N (Claude's sixth pass on PR #165), absent_stop_calls."""
    return njt_feed.WitnessCounts(90, 0, missed, 0, 0, 0, 0)


def test_the_interlocks_margin_and_its_two_other_arms():
    """Q21's arms as Step 2 reads them (the design's 3.2: "Step 2 replaces 'joins fewer' with
    Q9's count of misses that are not ADDED"), with Claude's item 1 on PR #165: the candidate
    held when it misses at least Q9's trigger, 3, more that are not ADDED than the live decode,
    or when its numbers are behind; a live decode that is itself behind or cannot judge holds
    nothing back. Joining fewer is no arm by itself any more: a trip neither decode joins is
    ADDED or a miss."""

    def holds(live, candidate, live_missed, candidate_missed):
        return njt_feed.holds_candidate_back(
            live, candidate, _missing(live_missed), _missing(candidate_missed)
        )

    live = _report(86, 86)
    assert not holds(live, _report(86, 86), 0, 2), "two misses are under Q9's trigger"
    assert holds(live, _report(84, 84), 0, 3), "three misses reach it"
    assert not holds(live, _report(64, 64), 0, 0), "joining fewer with no miss holds nothing"
    assert holds(live, _report(86, 86, mismatches=22), 0, 0), "all joined, the numbers behind"
    assert not holds(live, _report(86, 86, mismatches=4), 0, 0)
    assert not holds(_report(86, 86, mismatches=22), _report(0, 0), 0, 86), "live itself behind"
    assert not holds(_report(4, 4), _report(0, 0), 0, 86), "live cannot judge"
    assert holds(_report(86, 86), _report(0, 0), 3, 86), "live misses 3, the candidate 83 more"
    assert not holds(_report(86, 86), _report(86, 86), 3, 5), "two more than live's 3"
    assert holds(_report(86, 86), _report(86, 86), 3, 6), "three more than live's 3"


def test_q12a_refuses_nothing_while_the_live_generation_runs_no_service_today(tmp_path):
    """Q12 (a)'s other half: "while the live generation does". At the past crossing the live
    generation runs nothing today, and a publication that starts tomorrow is not refused."""
    expired = build(tmp_path, archive(only_day("20260901")), "expired.zip")
    candidate = archive(only_day("20260905"))
    stage = tmp_path / "candidate.zip"
    stage.write_bytes(candidate)
    today = noon("20260903")
    assert not expired.calendar.runs_on("20260903")
    assert njt_static.refresh_gates(stage, candidate, expired, now=today) == {}


@pytest.mark.parametrize(
    "warmup",
    ["subway_static_status", "railroad_static_status", "path_static_status", "ferry_static_status"],
)
async def test_no_build_starts_while_any_warmup_is_in_its_first_attempt(live, monkeypatch, warmup):
    """Q25's warmup half, for each warmup, the bus build already returned: no build until
    that warmup's first attempt has ended."""
    monkeypatch.setattr(static_refresh, "SETTLE_POLL_S", 0.001)
    app = world(live, **{warmup: "loading"})
    keep_body(app, TU, TU_NOW)
    events: list[str] = []
    real_build = njt_static.build_njt_generation

    def recording(*args, **kwargs):
        events.append("build")
        return real_build(*args, **kwargs)

    monkeypatch.setattr(njt_static, "build_njt_generation", recording)
    io = io_for(Clock(TU_NOW + 60), body=archive(retitled()))
    settles = _counting_settle(io)
    check = asyncio.create_task(
        static_refresh.check_njt(app, static_refresh.ArchiveRefresh(), "timer", io)
    )
    assert await _settles_again(settles), "the check waits in Q25's settle loop"
    assert events == []
    hold(app.state, **{warmup: "ready"})
    events.append("the warmup's first attempt ended")
    assert await asyncio.wait_for(check, 10) == "promoted"
    assert events == ["the warmup's first attempt ended", "build"]


def _calendar_until(day: str) -> dict[str, bytes]:
    """The fixture with every calendar_dates row after `day` dropped: its service ends then."""
    parts = members()
    lines = parts["calendar_dates.txt"].decode("utf-8").split("\r\n")
    kept = [lines[0]] + [line for line in lines[1:] if line and line.split(",")[1] <= day]
    parts["calendar_dates.txt"] = ("\r\n".join(kept) + "\r\n").encode("utf-8")
    return parts


async def test_crossings_behind_a_refresh_promotion_are_spent(live):
    """A refresh that promotes a publication already inside its 30-day band spends that
    crossing: the next check is the timer's, not a validity check at once (and a second
    download)."""
    app = world(live)
    clock = Clock(TU_NOW + 60 - PERIOD)
    candidate = archive(_calendar_until("20260910"))
    worker = static_refresh.RefreshWorker(app, io_for(clock, body=candidate))
    worker.cold_start_promoted(live, None)
    clock.now = TU_NOW + 60
    keep_body(app, TU, TU_NOW)
    assert worker.next_action() == (TU_NOW + 60, "timer")
    assert await worker.check("timer") == "promoted"
    assert app.state.static["njt"].identity.service_through == "20260910"
    assert worker.next_action() == (TU_NOW + 60 + PERIOD, "timer")


async def test_a_retried_check_carries_its_trigger_and_a_crossing_due_with_the_timer_wins(live):
    """The trigger-carry rule: a held-back validity check's rung, and a deferred validity
    check's re-run, are `validity`; and a crossing due at the same time as the timer makes
    one check, `validity`."""
    record = static_refresh.ArchiveRefresh()
    static_refresh.finish(
        record, "held_back", trigger="validity", ended_at=0.0, content="E", rand=lambda: 0.5
    )
    assert (record.next_check_at, record.next_trigger) == (600.0, "validity")

    app = world(live)
    past = static_refresh.validity_crossings("20270501")["past"]
    clock = Clock(past - PERIOD - 100)
    token: dict = {"value": None}
    worker = static_refresh.RefreshWorker(app, io_for(clock, body=archive()))
    worker.io.borrow = lambda: token["value"]
    worker.cold_start_promoted(live, None)
    clock.now = past + 5
    assert worker.njt.next_check_at == past - 100, "the timer came due before the crossing"
    assert worker.next_action() == (past + 5, "validity"), "the timer and the crossing, one"
    assert await worker.check("validity") == "deferred", "nothing to borrow"
    assert worker.next_action() is None
    token["value"] = njt_auth.BorrowedToken("tok-1", 1)
    assert worker.next_action() == (past + 5, "validity"), "the re-run carries `validity`"


async def test_a_new_candidate_takes_its_own_bounded_hold(live):
    """The neither-can-judge bound runs from EACH candidate's first hold: E held past one
    period, then F, a new publication, is held from its own first check, not promoted."""
    body = cut_body(TU, 4)
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    keep_body(app, body, clock.now - 30)
    e_raw, f_raw = archive(renamed_trips("E")), archive(renamed_trips("F"))
    io = io_for(clock, body=e_raw)
    assert await static_refresh.check_njt(app, record, "timer", io) == "held_back"
    clock.advance(PERIOD + 10)
    keep_body(app, body, clock.now - 30)
    io = io_for(clock, body=f_raw)
    assert await static_refresh.check_njt(app, record, "timer", io) == "held_back"
    assert (record.held_back_since, record.held_back_content) == (
        clock.now,
        static_shared.archive_content_digest(f_raw),
    )
    assert app.state.static["njt"] is live


async def test_a_builds_memory_is_read_before_it_and_after_it(live, monkeypatch):
    """Q6's two readings bracket the build: the reader answers 100 and 110 before the
    build ran and 200 and 250 after it."""
    built: list[bool] = []
    real_build = njt_static.build_njt_generation

    def recording(*args, **kwargs):
        generation = real_build(*args, **kwargs)
        built.append(True)
        return generation

    monkeypatch.setattr(njt_static, "build_njt_generation", recording)
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(TU_NOW + 60), body=archive(retitled()))
    io.memory = lambda: (
        {"vm_rss_kb": 200, "vm_hwm_kb": 250} if built else {"vm_rss_kb": 100, "vm_hwm_kb": 110}
    )
    assert await static_refresh.check_njt(app, record, "timer", io) == "promoted"
    assert record.last_build_memory == {
        "vm_rss_kb_before": 100,
        "vm_rss_kb_after": 200,
        "vm_hwm_kb_before": 110,
        "vm_hwm_kb_after": 250,
    }


# ---------------------------------------------------------------------------
# Claude's pass on PR #163 at 5b78123: changes 1 to 4
# ---------------------------------------------------------------------------


def _stored_with_shapes_damaged() -> tuple[bytes, bytes]:
    """(healthy, damaged): a STORED zip of the fixture, and the same bytes with one byte of
    shapes.txt's data flipped. The central directory is untouched, so it records the
    healthy member's CRC-32 and size for the damaged one too."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for name, body in members().items():
            zf.writestr(zipfile.ZipInfo(name, date_time=(2026, 9, 1, 0, 0, 0)), body)
    healthy = buf.getvalue()
    with zipfile.ZipFile(io.BytesIO(healthy)) as zf:
        info = zf.getinfo("shapes.txt")
    # The local header: 30 fixed bytes, then the name and the extra field, whose two lengths
    # are its last four bytes; the member's data follows, stored as written.
    start = info.header_offset
    name_len = int.from_bytes(healthy[start + 26 : start + 28], "little")
    extra_len = int.from_bytes(healthy[start + 28 : start + 30], "little")
    at = start + 30 + name_len + extra_len + info.file_size // 2
    damaged = bytearray(healthy)
    damaged[at] ^= 0x01
    return healthy, bytes(damaged)


async def _served(app) -> tuple[int, int]:
    """(stations, route lines) as /api/njt-stops and /api/njt-routes serve them."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://served") as client:
        stops = await client.get("/api/njt-stops")
        routes = await client.get("/api/njt-routes")
    assert (stops.status_code, routes.status_code) == (200, 200)
    return len(stops.json()), len(routes.json())


async def test_unchanged_never_hides_a_damaged_live_copy(tmp_path, njt_world, monkeypatch):
    """CHANGE 1. `content` is read from the central directory, so a copy whose shapes.txt
    data was damaged has the healthy copy's content, and reading the member is refused as
    "Bad CRC-32". A cold start from it serves the stations and no lines, shapes.txt named
    degraded; the same damaged bytes downloaded again read `unchanged` (the bytes are the
    live ones); the healthy copy, the same content in other bytes, ends `promoted` and
    /api/njt-routes serves the lines."""
    healthy, damaged = _stored_with_shapes_damaged()
    digest = static_shared.archive_content_digest
    assert digest(damaged) == digest(healthy) == digest(archive()), "one content, three copies"
    with zipfile.ZipFile(io.BytesIO(damaged)) as zf, pytest.raises(zipfile.BadZipFile) as bad:
        zf.read("shapes.txt")
    assert "Bad CRC-32" in str(bad.value), "zipfile's own verdict on the damaged copy"

    cold = await _cold_start(tmp_path, monkeypatch, damaged, TU_NOW + 60)
    assert cold is not None and list(cold.identity.degraded_members) == ["shapes.txt"]
    app = njt_world
    app.state.static["njt"] = static_refresh.assign_njt(app, cold, now=TU_NOW)
    assert await _served(app) == (164, 0), "the stations and no lines"

    record = static_refresh.ArchiveRefresh()
    keep_body(app, TU, TU_NOW)
    clock = Clock(TU_NOW + 60)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=damaged))
        == "unchanged"
    )
    assert app.state.static["njt"].identity.sha256 == cold.identity.sha256

    clock.advance(60)
    assert (
        await static_refresh.check_njt(app, record, "timer", io_for(clock, body=healthy))
        == "promoted"
    )
    held = app.state.static["njt"]
    assert (held.identity.content, held.identity.degraded_members) == (digest(healthy), {})
    assert held.identity.sha256 != cold.identity.sha256
    assert await _served(app) == (164, 11), "the stations and the lines"


def _calendar_with(parts: dict[str, bytes], *, drop: set[str], add: list[str]) -> dict[str, bytes]:
    """`parts` with every calendar_dates row on a day in `drop` removed and the rows in `add`
    (service_id,YYYYMMDD) appended as added days."""
    lines = parts["calendar_dates.txt"].decode("utf-8").split("\r\n")
    kept = [lines[0]] + [line for line in lines[1:] if line and line.split(",")[1] not in drop]
    rows = kept + [f"{row},1" for row in add]
    return {**parts, "calendar_dates.txt": ("\r\n".join(rows) + "\r\n").encode("utf-8")}


def _trip_services() -> set[str]:
    rows = members()["trips.txt"].decode("utf-8").split("\r\n")
    at = rows[0].split(",").index("service_id")
    return {row.split(",")[at] for row in rows[1:] if row}


@pytest.mark.parametrize("shape", ["a calendar_dates row", "a calendar.txt weekly pattern"])
async def test_a_day_only_a_service_no_trip_uses_runs_on_is_no_service(tmp_path, live, shape):
    """CHANGE 2. A candidate whose only service today (20261130, a Monday) is under a
    service_id no trip references, as a calendar_dates row or as a calendar.txt pattern
    running every weekday, every trip id still joining, is `refused` under Q12 (a) and the
    live generation is the same object."""
    assert "NO-TRIP-RUNS-IT" not in _trip_services()
    if shape == "a calendar_dates row":
        parts = _calendar_with(members(), drop={"20261130"}, add=["NO-TRIP-RUNS-IT,20261130"])
        assert b"NO-TRIP-RUNS-IT,20261130,1" in parts["calendar_dates.txt"], "a row for today"
    else:
        parts = _with_calendar_txt(
            "NO-TRIP-RUNS-IT,1,1,1,1,1,1,1,20261101,20261231",
            _calendar_with(members(), drop={"20261130"}, add=[]),
        )
    raw = archive(parts)
    candidate = build(tmp_path, raw, "candidate.zip")
    assert decode_counts(TU, candidate) == decode_counts(TU, live), "every trip id still joins"
    assert live.calendar.runs_on("20261130"), "precondition: the live one runs that day"

    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(noon("20261130")), body=raw)
    io.max_body_age_s = noon("20261130") - TU_NOW + 60
    assert await static_refresh.check_njt(app, record, "timer", io) == "refused"
    assert record.last_refresh_error == (
        "invalid archive: schedules no service today (20261130), where the schedule serving does"
    )
    assert app.state.static["njt"] is live


def test_service_from_is_a_trips_first_day_and_service_through_the_gates_span(tmp_path):
    """CHANGE 2'S SIDE ANSWER. `service_from` moves with the rule: it is the first day
    ServiceCalendar.runs_on answers yes for, and a day only a service no trip uses runs
    on (20260801) is not one. `service_through` does not: it is the gate's own span, the
    one a cold start's calendar guard judges, which counts every service (20270601)."""
    parts = _calendar_with(
        members(), drop=set(), add=["NO-TRIP-RUNS-IT,20260801", "NO-TRIP-RUNS-IT,20270601"]
    )
    generation = build(tmp_path, archive(parts))
    identity = generation.identity
    assert (identity.service_from, identity.service_through) == ("20260818", "20270601")


async def test_the_date_is_read_again_at_the_assignment(tmp_path, live, monkeypatch):
    """CHANGE 3, on the injected clock. The gates judge at 23:59:59 Eastern on 20261130 and
    the assignment comes at 00:00:02 on 20261201: a candidate that runs on the 30th and not
    on the 1st, where the live generation runs on both, is `refused` there under Q12 (a),
    recorded as every refusal is (the download record, a hold of other content cleared) and
    with the counts the interlock judged it by (the second review's F5 and F10). The same
    candidate with the date unmoved is promoted, and a candidate that runs on the 1st is
    promoted across the same midnight: the second look refuses only what the new date
    refuses."""
    midnight = datetime(2026, 12, 1, tzinfo=NYC_TZ).timestamp()
    assert live.calendar.runs_on("20261130") and live.calendar.runs_on("20261201")
    not_the_first = archive(_calendar_with(members(), drop={"20261201"}, add=[]))
    outcome, record, app = await _across_midnight(live, not_the_first, monkeypatch, crosses=True)
    error = (
        "invalid archive: schedules no service today (20261201), where the schedule serving does"
    )
    assert (outcome, record.last_refresh_error) == ("refused", error)
    assert app.state.static["njt"] is live
    assert record.last_checked_at == midnight + 2
    entry = static_shared.archive_status()["njt"]
    assert (entry["last_download_error"], entry["failed_downloads"]) == (error, 1)
    assert (record.held_back_since, record.held_back_content) == (None, None), "F10: cleared"
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": decode_counts(TU, live),
        "candidate": decode_counts(TU, build(tmp_path, not_the_first, "candidate.zip")),
    }

    outcome, record, _app = await _across_midnight(live, not_the_first, monkeypatch, crosses=False)
    assert outcome == "promoted", record.last_refresh_error
    outcome, record, app = await _across_midnight(
        live, archive(retitled()), monkeypatch, crosses=True
    )
    assert outcome == "promoted", record.last_refresh_error
    assert app.state.static["njt"].identity.promoted_at == midnight + 2


async def test_the_second_look_refuses_what_a_cold_start_would_on_the_new_date(
    tmp_path, monkeypatch
):
    """THE SECOND REVIEW'S F2 (3.3: a refresh never promotes what a cold start would refuse).
    A candidate whose last service day is 20261130 passes the gates at 23:59:59 that day;
    at 00:00:02 on 20261201 the cold start's service-date guard refuses it, and so does the
    second look, though the live generation runs no train on the 1st and Q12 (a) refuses
    nothing there."""
    live = build(tmp_path, archive(_calendar_with(members(), drop={"20261201"}, add=[])))
    assert not live.calendar.runs_on("20261201")
    ends_on_the_30th = archive(_calendar_until("20261130"))
    outcome, record, app = await _across_midnight(live, ends_on_the_30th, monkeypatch, crosses=True)
    expired = "service ended 20261130, before today (20261201); the schedule has expired"
    assert (outcome, record.last_refresh_error) == ("refused", f"invalid archive: {expired}")
    assert app.state.static["njt"] is live
    stage = tmp_path / "ends.zip"
    stage.write_bytes(ends_on_the_30th)
    midnight = datetime(2026, 12, 1, tzinfo=NYC_TZ).timestamp()
    with zipfile.ZipFile(stage) as zf, pytest.raises(static_shared.StaticValidationError) as gate:
        njt_static.validate_njt_publication(zf, now=midnight + 2)
    assert str(gate.value) == expired, "the cold start's own verdict at that instant"


async def _across_midnight(live, raw: bytes, monkeypatch, *, crosses: bool):
    """(outcome, record, app) of one check whose gates judge at 23:59:59 Eastern on
    20261130; when `crosses`, the clock reads 00:00:02 on 20261201 from the gates' return
    on. The record starts in a hold of another content, which a refusal clears."""
    midnight = datetime(2026, 12, 1, tzinfo=NYC_TZ).timestamp()
    real_gates = njt_static.refresh_gates
    app = world(live)
    keep_body(app, TU, TU_NOW)
    clock = Clock(midnight - 1)

    def gates_then_the_clock_moves(*args, **kwargs):
        judged = real_gates(*args, **kwargs)
        if crosses:
            clock.now = midnight + 2
        return judged

    monkeypatch.setattr(njt_static, "refresh_gates", gates_then_the_clock_moves)
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})
    io = io_for(clock, body=raw)
    io.max_body_age_s = midnight - TU_NOW + 60  # the capture decodes at its own instant
    record = static_refresh.ArchiveRefresh(
        held_back_since=midnight - 3600, held_back_content="another publication"
    )
    outcome = await static_refresh.check_njt(app, record, "timer", io)
    return outcome, record, app


@pytest.mark.parametrize(
    ("service_through", "crossings"),
    [
        ("99991231", {"band": datetime(9999, 12, 2, tzinfo=NYC_TZ).timestamp()}),
        ("00010110", {"past": datetime(1, 1, 11, tzinfo=NYC_TZ).timestamp()}),
    ],
)
async def test_a_served_date_with_no_computable_crossing_stops_no_timer_check(
    live, service_through, crossings
):
    """CHANGE 4. 99991231 has no midnight after it, and the band's 29 days before a date in
    January of year 1 have none: each such crossing is no crossing, the other still is.
    The cold start's first record is taken, and the worker's own loop runs the timer
    check when it falls due."""
    assert static_refresh.validity_crossings(service_through) == crossings
    identity = static_shared.ArchiveIdentity(
        **{**vars(live.identity), "service_through": service_through}
    )
    generation = njt_static.NjtGeneration(**{**vars(live), "identity": identity})
    app = world(generation)
    clock = Clock(TU_NOW)
    posts: list = []
    worker = static_refresh.RefreshWorker(app, io_for(clock, body=archive(), posts=posts))
    worker.cold_start_promoted(static_refresh.assign_njt(app, generation, now=TU_NOW), None)
    assert worker.next_action() == (TU_NOW + PERIOD, "timer")
    clock.now = TU_NOW + PERIOD
    runner = asyncio.create_task(worker.run())
    try:
        for _ in range(500):
            if posts:
                break
            await asyncio.sleep(0.01)
    finally:
        runner.cancel()
        await asyncio.gather(runner, return_exceptions=True)
    assert len(posts) == 1, "the timer check ran"
    assert (worker.njt.last_check, worker.njt.last_check_trigger) == ("unchanged", "timer")


async def test_the_live_side_counts_only_a_trips_service_too(live):
    """CHANGE 2, THE LIVE SIDE. On 20261128, a Saturday, the fixture's calendar_dates has rows
    only for services no trip uses, so the live generation runs no train that day; a
    candidate with no row at all on it is not refused under Q12 (a), and is promoted."""
    assert "20261128" in members()["calendar_dates.txt"].decode("utf-8"), "rows that day"
    assert not live.calendar.runs_on("20261128")
    raw = archive(_calendar_with(retitled(), drop={"20261128"}, add=[]))
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    io = io_for(Clock(noon("20261128")), body=raw)
    io.max_body_age_s = noon("20261128") - TU_NOW + 60  # the capture decodes at its own instant
    assert await static_refresh.check_njt(app, record, "timer", io) == "promoted"


def _with_calendar_txt(row: str, parts: dict[str, bytes] | None = None) -> dict[str, bytes]:
    """`parts` (the fixture by default) with a calendar.txt of one row (the GTFS columns in
    order)."""
    header = (
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date"
    )
    return {**(parts or members()), "calendar.txt": f"{header}\r\n{row}\r\n".encode()}


def test_a_weekly_pattern_on_no_weekday_to_99991231_builds(tmp_path):
    """BESIDE CHANGE 4. A calendar.txt row with every weekday 0, its days left to
    calendar_dates, running to 99991231: the build ends, service_from is calendar_dates'
    first trip day and service_through the gate's span, 99991231, whose crossing past it
    is no crossing. Walked a day at a time, service_from took about 7 s and then raised
    OverflowError, and every build of such a publication failed."""
    service = sorted(_trip_services())[0]
    started = time.perf_counter()
    # The pattern starts before calendar_dates' first trip day, so a pattern on no weekday
    # counted from its start_date would read 20260101 (the second review's F8).
    generation = build(
        tmp_path, archive(_with_calendar_txt(f"{service},0,0,0,0,0,0,0,20260101,99991231"))
    )
    assert time.perf_counter() - started < 5, "the build ends without walking the range"
    identity = generation.identity
    assert (identity.service_from, identity.service_through) == ("20260818", "99991231")
    assert list(static_refresh.validity_crossings(identity.service_through)) == ["band"]


def test_a_pattern_on_no_weekday_runs_on_no_day_and_is_never_walked():
    """BESIDE CHANGE 4, the walk itself: a pattern with no weekday flagged, over every day of
    the calendar from 00010101 to 99991231, runs on no day and is answered without walking
    its 3.65 million days; a pattern on Sundays alone over the same range starts on the
    first Sunday, 00010107 (00010101 was a Monday in Python's proleptic calendar)."""
    assert datetime(1, 1, 1).weekday() == 0
    every_day = ("00010101", "99991231")
    started = time.perf_counter()
    nothing = njt_static.ServiceCalendar(
        added=frozenset(), weekly=((*every_day, (False,) * 7, frozenset()),)
    )
    assert nothing.first_day() is None
    sundays = njt_static.ServiceCalendar(
        added=frozenset(), weekly=((*every_day, (False,) * 6 + (True,), frozenset()),)
    )
    assert sundays.first_day() == "00010107"
    assert time.perf_counter() - started < 1, "answered without walking the range"


def test_the_walk_ends_on_a_patterns_last_day_and_never_past_it():
    """THE SECOND REVIEW'S F9, the ordinal walk's two ends. A pattern on Saturdays alone from
    Monday 20261130 to Saturday 20261205 starts on its last day, 20261205 (the range's end
    is inclusive). A pattern on Thursdays alone whose range is the calendar's last day,
    99991231, a Friday, runs on no day, and asking raises nothing: a walk a day at a time
    steps past 99991231 and raises OverflowError. On Fridays alone it starts that day."""
    saturdays = (False,) * 5 + (True, False)
    last_day = njt_static.ServiceCalendar(
        added=frozenset(), weekly=(("20261130", "20261205", saturdays, frozenset()),)
    )
    assert last_day.first_day() == "20261205"
    assert datetime(9999, 12, 31).weekday() == 4
    thursdays = (False,) * 3 + (True,) + (False,) * 3
    fridays = (False,) * 4 + (True,) + (False,) * 2
    for flags, first in ((thursdays, None), (fridays, "99991231")):
        calendar = njt_static.ServiceCalendar(
            added=frozenset(), weekly=(("99991231", "99991231", flags, frozenset()),)
        )
        assert calendar.first_day() == first


def _lineless_publication(tmp_path, degraded_as: str = "shapes.txt"):
    """(raw, rezipped, live): a publication whose own shapes.txt draws nothing, the same
    members zipped again in other bytes (another member date), and a live generation built
    from the first that names `degraded_as` degraded."""
    parts = members()
    parts["shapes.txt"] = parts["shapes.txt"].split(b"\r\n", 1)[0] + b"\r\n"
    raw = archive(parts)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in parts.items():
            zf.writestr(zipfile.ZipInfo(name, date_time=(2026, 9, 2, 0, 0, 0)), body)
    rezipped = buf.getvalue()
    digest = static_shared.archive_content_digest
    assert digest(rezipped) == digest(raw) and rezipped != raw, "one content, other bytes"
    built = build(tmp_path, raw, "lineless.zip")
    identity = static_shared.ArchiveIdentity(
        **{**vars(built.identity), "degraded_members": {degraded_as: "draws nothing"}}
    )
    return raw, rezipped, njt_static.NjtGeneration(**{**vars(built), "identity": identity})


def _recording(monkeypatch, module, name: str) -> list:
    """Every call of module.name, recorded, the real one still run."""
    calls: list = []
    real = getattr(module, name)

    def recorded(*args, **kwargs):
        calls.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, recorded)
    return calls


async def test_over_a_live_copy_degraded_by_its_publication_other_bytes_read_unchanged(
    tmp_path, monkeypatch
):
    """F1, NARROWED (Claude's confirmation at f8d70e4): arm (c). A live generation whose
    shapes.txt draws nothing in the publication itself, not by damage: the same members in
    other bytes fail the decorative gate, run alone, on that same member, so the download
    is no better than the copy serving and reads `unchanged`, the live generation the same
    object and no build run; with NJ Transit's 33-byte trailer after it, too, since the
    gate runs alone and Q13's refusal does not. The very bytes serving read `unchanged` by
    arm (b), the gate never run."""
    raw, rezipped, lineless = _lineless_publication(tmp_path)
    builds = _recording(monkeypatch, njt_static, "build_njt_generation")
    gates = _recording(monkeypatch, njt_static, "decorative_failure")
    app = world(lineless)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    assert await static_refresh.check_njt(app, record, "timer", io_for(clock, body=raw)) == (
        "unchanged"
    )
    assert gates == [], "arm (b): the very bytes serving, no gate run"
    trailer = b'{"errorMessage":"Invalid token."}'
    for body in (rezipped, rezipped + trailer):
        clock.advance(60)
        assert await static_refresh.check_njt(app, record, "timer", io_for(clock, body=body)) == (
            "unchanged"
        )
    assert len(gates) == 2, "arm (c) ran for each copy in other bytes"
    assert app.state.static["njt"] is lineless
    assert builds == [], "no build ran"


async def test_arm_c_counts_only_a_member_the_live_generation_names_degraded(tmp_path, monkeypatch):
    """F1's arm (c) asks whether the gate failed on a member THE LIVE GENERATION NAMES
    DEGRADED. Over a live generation that names another member, the same content in other
    bytes, whose shapes.txt the gate fails on, goes on to the gates: in replacing mode,
    since the live generation does not name shapes.txt, it is refused there."""
    _raw, rezipped, live_other = _lineless_publication(tmp_path, degraded_as="stop_times.txt")
    gates = _recording(monkeypatch, njt_static, "decorative_failure")
    app = world(live_other)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(Clock(TU_NOW + 60), body=rezipped)
    )
    assert len(gates) == 1
    assert outcome == "refused"
    assert record.last_refresh_error.startswith("invalid archive: shapes.txt")
    assert app.state.static["njt"] is live_other


async def test_arm_c_runs_after_q25s_settle_and_only_where_a_and_b_fail(
    tmp_path, live, monkeypatch
):
    """F1's arm (c) runs only where arms (a) and (b) both fail, and after Q25's settle:
    over a live generation that names no degraded member, other bytes of its content read
    `unchanged` with the gate never run; over one that does, with a warmup still in its
    first attempt, the check waits in the settle loop before the gate runs."""
    gates = _recording(monkeypatch, njt_static, "decorative_failure")
    app = world(live)
    io_whole = io_for(Clock(TU_NOW + 60), body=archive() + b"\x00" * 10)
    outcome = await static_refresh.check_njt(
        app, static_refresh.ArchiveRefresh(), "timer", io_whole
    )
    assert outcome == "unchanged"
    assert gates == [], "arm (a): no gate run"

    monkeypatch.setattr(static_refresh, "SETTLE_POLL_S", 0.001)
    _raw, rezipped, lineless = _lineless_publication(tmp_path)
    app = world(lineless, subway_static_status="loading")
    io = io_for(Clock(TU_NOW + 60), body=rezipped)
    settles = _counting_settle(io)
    check = asyncio.create_task(
        static_refresh.check_njt(app, static_refresh.ArchiveRefresh(), "timer", io)
    )
    assert await _settles_again(settles), "the check waits in Q25's settle loop"
    assert gates == [], "no gate before the settle"
    hold(app.state, subway_static_status="ready")
    assert await asyncio.wait_for(check, 10) == "unchanged"
    assert len(gates) == 1


async def test_the_second_look_refuses_nothing_where_the_live_generation_runs_nothing(
    tmp_path, monkeypatch
):
    """Claude's surviving mutant of no_service_today (its live side cut away): across the
    same midnight, a candidate with no service on 20261201 and a span that runs past it,
    over a live generation with none that day either, is `promoted`. Q12 (a) refuses only
    where the live generation runs that day."""
    live = build(tmp_path, archive(_calendar_with(members(), drop={"20261201"}, add=[])))
    assert not live.calendar.runs_on("20261201")
    candidate = archive(_calendar_with(retitled(), drop={"20261201"}, add=[]))
    outcome, record, app = await _across_midnight(live, candidate, monkeypatch, crosses=True)
    assert outcome == "promoted", record.last_refresh_error
    assert app.state.static["njt"].identity.service_through == "20270501", "a span past it"
