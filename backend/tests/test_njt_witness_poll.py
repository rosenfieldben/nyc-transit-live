"""The trains poll's witness step (Release 2, Step 2; the design's 6.2, 3.8, Q8 and Q9).

What these pin, through the real _refresh_njt over the real fetch and decoder:
  - Step 2's condition 6: a witness that raises costs a rider nothing. The rows, the boards
    and njt_feeds' Step 1 fields are what the decode alone makes, the seven witness counts
    are null, no run starts, lengthens or ends, no check is asked for, the fault is
    published as njt_feeds.witness_error and logged once per change;
  - the MISS and stop runs the stand-ins start, the counts njt_feeds publishes for them,
    /api/status njt_evidence, and njt-schedule-behind widened to name them on /healthz;
  - the last-stop name withheld from a marked unjoined train, on the trains and the boards;
  - a swap ends the runs held under the generation replaced;
  - the steady state (the committed capture under its own schedule) starts nothing;
  - a report with no body reads no witness and is no fault;
  - static-refresh-failing on /healthz at three failed checks, never gating.

HERMETIC: the POST is a stand-in returning committed bytes, no socket is opened, no
credential is read, and time.time is frozen to a list the test moves. Expectations are
literals, or are computed by the code each test is NOT about (zipfile, the decoder for the
rows a poll should serve), never by the witness step under test.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import types
import zipfile
from dataclasses import replace
from pathlib import Path

import httpx
import njt_generations
import pytest
from google.transit import gtfs_realtime_pb2 as pb

import main as app_module
import models
import njt_auth
import njt_static
import pollers
import static_refresh
import static_shared
from feeds import njt as njt_feed

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"
# The committed capture, and the two stand-ins gen_njt_stop_standin.py writes from it:
# stop ids moved by 2026-11-27's renumbering with the trip ids replaced by "1".."N"
# (2026-11-03's shape), and the same with the trip ids kept.
TU = (FIXTURES / "njt_tu.pb").read_bytes()
REPLACED = (FIXTURES / "njt_tu_stops_renumbered.pb").read_bytes()
KEPT = (FIXTURES / "njt_tu_stops_renumbered_trips_kept.pb").read_bytes()
# The capture's own instant, which is also all three bodies' header timestamp: the clock
# the golden decode of it is taken at (njt_tu_expected.json).
TU_NOW = json.loads((FIXTURES / "njt_tu_expected.json").read_text(encoding="utf-8"))["now"]
PERIOD = 6 * 3600.0
CODE = "njt-schedule-behind"
FAILING = "static-refresh-failing"

WITNESS_KEYS = (
    "running",
    "added",
    "missed",
    "absent_stop_trips",
    "absent_stop_calls",
    "measured_pairs",
    "fast_pairs",
)
NO_COUNTS = dict.fromkeys(WITNESS_KEYS)
# The counts the spec measured under njt_gtfs, written out rather than read back from the
# witness, so a witness that drifts fails here.
STEADY = {
    "running": 90,
    "added": 4,
    "missed": 0,
    "absent_stop_trips": 0,
    "absent_stop_calls": 0,
    "measured_pairs": 1130,
    "fast_pairs": 8,
}
STAND_IN = {
    "running": 90,
    "added": 4,
    "missed": 86,
    "absent_stop_trips": 85,
    "absent_stop_calls": 215,
    "measured_pairs": 919,
    "fast_pairs": 556,
}
STAND_IN_KEPT = {**STAND_IN, "missed": 0}
# Step 1's identity counts for the stand-in with trips replaced: nothing joins, so nothing
# is checked and nothing mismatches (which is why the behind run cannot see it).
REPLACED_IDENTITY = {
    "joined": 0,
    "checked": 0,
    "number_mismatches": 0,
    "no_identity": 0,
    "repeated_identity": 0,
}
DEFAULT_EVIDENCE = {"behind": None, "miss": None, "stop": None, "raised_by": []}


def _fixture_generation() -> njt_static.NjtGeneration:
    """The committed fixture publication, zipped by zipfile and derived by the real parse."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for path in sorted((FIXTURES / "njt_gtfs").glob("*.txt")):
            zf.writestr(path.name, path.read_bytes())
    return njt_generations.from_parse(njt_static._parse_zip(buffer))


GENERATION = _fixture_generation()


def later(raw: bytes, seconds: float) -> bytes:
    """The same trains with the header moved `seconds` on: a later capture of them, so a
    poll that long after the first serves a feed /healthz still reads as fresh and the
    probe's status answers only for the codes under test."""
    feed = pb.FeedMessage.FromString(raw)
    feed.header.timestamp += int(seconds)
    return feed.SerializeToString()


def empty_body() -> bytes:
    """A valid feed of no trains: the overnight body, a decode that can say nothing."""
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(TU_NOW)
    return feed.SerializeToString()


def fallback(lines: dict[str, str], row: dict) -> str:
    """The name a row reads where its last stop is not named: line and number, or "Train"
    and the number with no line (feeds.njt's documented fallback), spelled out here."""
    line = lines.get(row["route_id"] or "")
    return f"{line} {row['train_num']}" if line else f"Train {row['train_num']}"


@pytest.fixture
def world(monkeypatch):
    """The real app holding the fixture generation, assigned as a cold start assigns it,
    with every field the trains poll writes primed so monkeypatch restores it, and the
    wall clock frozen to a list the test moves."""
    state = app_module.app.state
    for name, value in (
        ("static", {}),
        ("njt_static_status", "ready"),
        ("njt_rows_generation", None),
        ("njt_trip_update_body", None),
        ("njt_arrivals", {}),
        ("njt_feed_health", None),
        ("njt_behind_run", None),
        ("njt_miss_run", None),
        ("njt_stop_run", None),
        ("njt_witness_fault", None),
        ("poll_wake", asyncio.Event()),
        ("feed_cache", {name: app_module._fresh_entry() for name, _ in pollers.FEED_REFRESHERS}),
        # No refresh worker until a test assigns one. Patched to None, which every reader
        # takes as absent, so a test ASSIGNS its worker: pytest 9.2 undoes a name patched
        # twice on app.state with a KeyError (PR #130).
        ("static_refresh", None),
    ):
        monkeypatch.setattr(state, name, value, raising=False)
    # A failed check records its download here; a fresh map keeps it out of other tests.
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})
    # A token cache of this test's own, so no hold another test started reaches /healthz.
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    clock = [TU_NOW]
    monkeypatch.setattr(app_module.time, "time", lambda: clock[0])
    generation = static_refresh.assign_njt(app_module.app, GENERATION, now=TU_NOW)
    return types.SimpleNamespace(
        app=app_module.app, state=state, clock=clock, generation=generation
    )


async def poll(world, monkeypatch, raw: bytes, *, at: float) -> None:
    """One real trains poll at `at`: the real fetch and decoder over `raw`."""

    async def post(url, form=None, **_kwargs):
        assert url == njt_feed.NJT_TU_URL
        return raw

    world.clock[0] = at
    monkeypatch.setattr(njt_auth, "njt_post", post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)
    await pollers._refresh_njt(world.app, None)


def decode_alone(raw: bytes, generation, now: float):
    """(trains, arrivals, report) as the decoder alone makes them: what the poll serves
    when no witness step touches the rows."""
    trains, arrivals, _header, report = njt_feed.decode_njt_trip_updates(
        raw, generation.stops, generation.trips, now, generation.lines
    )
    return trains, arrivals, report


async def _get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://witness") as http:
        return await http.get(path)


def refresh_io(clock: list[float], *, fetch_error: Exception | None = None):
    """A refresh worker's I/O on the test's clock: a token to borrow, a download that
    raises `fetch_error` (none is expected otherwise), the jitter's middle, no real sleep."""

    async def fetch(_token):
        raise fetch_error or AssertionError("no check is expected to download here")

    async def no_sleep(_seconds):
        await asyncio.sleep(0)

    return static_refresh.RefreshIO(
        clock=lambda: clock[0],
        borrow=lambda: njt_auth.BorrowedToken("tok-1", 1),
        fetch=fetch,
        memory=lambda: {"vm_rss_kb": None, "vm_hwm_kb": None},
        rand=lambda: 0.5,  # each of Q3's rungs exactly as written
        sleep=no_sleep,
    )


def faulty(monkeypatch, name: str) -> dict:
    """Replace feeds.njt's `name` with one that raises RuntimeError while the returned
    switch is on, and calls the real one once it is turned off."""
    real = getattr(njt_feed, name)
    switch = {"on": True}

    def broken(*args, **kwargs):
        if switch["on"]:
            raise RuntimeError("a fault the witness step must swallow")
        return real(*args, **kwargs)

    monkeypatch.setattr(njt_feed, name, broken)
    return switch


def fault_lines(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if "witness fault" in r.getMessage()]


def held_runs(world) -> tuple[njt_feed.MissRun, njt_feed.StopRun]:
    """A MISS run and a stop run already held under the generation the app holds, as a
    decode before this test's polls left them."""
    miss = njt_feed.MissRun(TU_NOW - 300, TU_NOW - 20, TU_NOW - 300, TU_NOW - 20)
    stop = njt_feed.StopRun(TU_NOW - 300, TU_NOW - 20)
    world.state.njt_rows_generation = world.generation
    world.state.njt_miss_run = miss
    world.state.njt_stop_run = stop
    return miss, stop


# ---------------------------------------------------------------------------
# Step 2's condition 6: a witness fault costs a rider nothing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("broken", ["read_witnesses", "miss_run", "stop_run"])
async def test_a_witness_that_cannot_count_costs_the_poll_nothing(
    world, monkeypatch, caplog, broken
):
    """CONDITION 6, the counting half. Whichever of the three raises (reading the counts,
    moving the MISS run, moving the stop run), the poll serves exactly the decode's rows,
    njt_feeds carries the decode's Step 1 counts and generation with the seven witness
    counts null and the fault named, and the runs held before are the very objects held
    after: none started, lengthened or ended on a count that was not made. Logged once
    over two polls (it would repeat every 20 s), cleared by the next good poll, and logged
    again when it comes back."""
    state = world.state
    miss, stop = held_runs(world)
    switch = faulty(monkeypatch, broken)
    with caplog.at_level(logging.WARNING, logger="main"):
        await poll(world, monkeypatch, REPLACED, at=TU_NOW)
        await poll(world, monkeypatch, REPLACED, at=TU_NOW + 20)

    trains, arrivals, report = decode_alone(REPLACED, world.generation, TU_NOW + 20)
    assert state.feed_cache["njt"]["data"] == trains
    assert state.njt_arrivals == arrivals
    # NOT VACUOUS: the witness, had it read, withholds this train's name (the next test's
    # "Main Line 0053"); served as the decode named it, nothing was withheld.
    (train,) = [t for t in state.feed_cache["njt"]["data"] if t["train_num"] == "0053"]
    assert (train["trip_id"], train["headsign"]) == ("1", "Pearl River")
    error = "the witness could not count: RuntimeError"
    assert report.counts() == REPLACED_IDENTITY
    assert state.njt_feed_health == {
        "total": 1,
        "ok": 1,
        "failed": [],
        **REPLACED_IDENTITY,
        "generation": "test-generation",
        **NO_COUNTS,
        "witness_error": error,
    }
    assert (await _get("/api/status")).json()["njt_feeds"] == state.njt_feed_health
    assert state.njt_miss_run is miss
    assert state.njt_stop_run is stop
    assert fault_lines(caplog) == [f"NJ Transit witness fault ({error})"]

    # The next good poll reads, moves the runs on from the ones held, and clears the fault.
    switch["on"] = False
    await poll(world, monkeypatch, REPLACED, at=TU_NOW + 40)
    assert {key: state.njt_feed_health[key] for key in WITNESS_KEYS} == STAND_IN
    assert state.njt_feed_health["witness_error"] is None
    assert state.njt_witness_fault is None
    assert state.njt_miss_run == (TU_NOW - 300, TU_NOW + 40, TU_NOW - 300, TU_NOW + 40)
    assert state.njt_stop_run == (TU_NOW - 300, TU_NOW + 40)

    # A fault that comes back after a good poll is a change, so it is logged again.
    switch["on"] = True
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="main"):
        await poll(world, monkeypatch, REPLACED, at=TU_NOW + 60)
    assert fault_lines(caplog) == [f"NJ Transit witness fault ({error})"]


@pytest.mark.parametrize("broken", ["read_witnesses", "miss_run", "stop_run"])
async def test_a_witness_that_cannot_count_starts_no_run_and_asks_for_no_check(
    world, monkeypatch, broken
):
    """CONDITION 6, the refresh's half: with no run held, a poll whose witness raises
    starts none, so the worker (after its cold start) asks for no evidence check and keeps
    its timer. The same body read whole starts the MISS run, and the worker asks for its
    check at Q3's first rung after the promotion: so the quiet above is the fault's, not a
    worker that would never have asked."""
    state = world.state
    worker = static_refresh.RefreshWorker(world.app, refresh_io(world.clock))
    state.static_refresh = worker
    worker.cold_start_promoted(world.generation, None)
    switch = faulty(monkeypatch, broken)

    await poll(world, monkeypatch, REPLACED, at=TU_NOW + 20)
    assert (state.njt_miss_run, state.njt_stop_run) == (None, None)
    assert worker.next_action() == (TU_NOW + PERIOD, "timer")
    assert (worker.njt.evidence_due, worker.njt.evidence_trigger) == (None, None)

    switch["on"] = False
    await poll(world, monkeypatch, REPLACED, at=TU_NOW + 40)
    assert worker.next_action() == (TU_NOW + 600, "miss")
    assert (worker.njt.evidence_due, worker.njt.evidence_trigger) == (TU_NOW + 600, "miss")


async def test_a_witness_that_cannot_withhold_keeps_the_counts_and_moves_the_runs(
    world, monkeypatch, caplog
):
    """CONDITION 6, the withholding half. The counts were read and the runs moved on them,
    so both stand; only the names are left as the decode made them, and njt_feeds says
    the witness could not withhold."""
    state = world.state
    miss, stop = held_runs(world)
    faulty(monkeypatch, "withhold_names")
    with caplog.at_level(logging.WARNING, logger="main"):
        await poll(world, monkeypatch, REPLACED, at=TU_NOW)
        await poll(world, monkeypatch, REPLACED, at=TU_NOW + 20)

    trains, arrivals, _report = decode_alone(REPLACED, world.generation, TU_NOW + 20)
    assert state.feed_cache["njt"]["data"] == trains
    assert state.njt_arrivals == arrivals
    (train,) = [t for t in state.feed_cache["njt"]["data"] if t["train_num"] == "0053"]
    assert train["headsign"] == "Pearl River"
    error = "the witness could not withhold: RuntimeError"
    assert state.njt_feed_health == {
        "total": 1,
        "ok": 1,
        "failed": [],
        **REPLACED_IDENTITY,
        "generation": "test-generation",
        **STAND_IN,
        "witness_error": error,
    }
    assert state.njt_miss_run == (miss.since, TU_NOW + 20, miss.code_since, TU_NOW + 20)
    assert state.njt_stop_run == (stop.since, TU_NOW + 20)
    assert fault_lines(caplog) == [f"NJ Transit witness fault ({error})"]


# ---------------------------------------------------------------------------
# The stand-ins through the real poll: the runs, the counts, the code
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "counts", "miss_opens", "raised"),
    [
        (REPLACED, STAND_IN, True, ["miss", "stop"]),
        (KEPT, STAND_IN_KEPT, False, ["stop"]),
    ],
    ids=["trips replaced", "trips kept"],
)
async def test_the_stand_ins_start_their_runs_and_raise_the_code_ten_minutes_on(
    world, monkeypatch, raw, counts, miss_opens, raised
):
    """2026-11-03's renumbering, measured. Trip ids replaced start the MISS run and the stop
    run at the first decode; trip ids kept start the stop run alone (every trip joins, so
    there is no miss). njt_feeds carries the witnesses' counts, njt_evidence the runs with
    since and latest at the poll's instant and nothing raised yet; at 590 s still nothing,
    and at 600 s /healthz names njt-schedule-behind, 200 throughout, with raised_by naming
    the witnesses."""
    await poll(world, monkeypatch, raw, at=TU_NOW)
    status = (await _get("/api/status")).json()
    assert {key: status["njt_feeds"][key] for key in WITNESS_KEYS} == counts
    assert status["njt_feeds"]["witness_error"] is None
    miss_run = (
        {"since": TU_NOW, "latest": TU_NOW, "code_since": TU_NOW, "code_latest": TU_NOW}
        if miss_opens
        else None
    )
    assert status["njt_evidence"] == {
        "behind": None,
        "miss": miss_run,
        "stop": {"since": TU_NOW, "latest": TU_NOW},
        "raised_by": [],
    }
    response = await _get("/healthz")
    assert response.status_code == 200
    assert CODE not in response.json()["degraded"]

    await poll(world, monkeypatch, later(raw, 590), at=TU_NOW + 590)
    assert CODE not in (await _get("/healthz")).json()["degraded"]

    await poll(world, monkeypatch, later(raw, 600), at=TU_NOW + 600)
    response = await _get("/healthz")
    assert response.status_code == 200, "never gating"
    assert CODE in response.json()["degraded"]
    evidence = (await _get("/api/status")).json()["njt_evidence"]
    assert evidence["raised_by"] == raised
    assert evidence["stop"] == {"since": TU_NOW, "latest": TU_NOW + 600}
    if miss_opens:
        assert evidence["miss"] == {
            "since": TU_NOW,
            "latest": TU_NOW + 600,
            "code_since": TU_NOW,
            "code_latest": TU_NOW + 600,
        }
    else:
        assert evidence["miss"] is None


async def test_a_marked_unjoined_train_reads_its_line_and_number_on_every_board(world, monkeypatch):
    """Q8's withholding, served. Under the stand-in with trips replaced every train is
    unjoined and every one is marked, so every train and every board row reads its line
    and number (or "Train" and the number with no line), where the decode alone named 62
    of the 65 trains from the renumbered table: train 0053 "Pearl River", read here as
    "Main Line 0053"."""
    await poll(world, monkeypatch, REPLACED, at=TU_NOW)
    lines = world.generation.lines
    trains = (await _get("/api/njt-trains")).json()["trains"]
    assert len(trains) == 65
    assert all(train["identity"] == "unjoined" for train in trains)
    assert [t["headsign"] for t in trains] == [fallback(lines, t) for t in trains]
    (train,) = [t for t in trains if t["train_num"] == "0053"]
    assert (train["trip_id"], train["headsign"]) == ("1", "Main Line 0053")
    assert [t["headsign"] for t in trains if t["route_id"] is None] == ["Train 3127"]

    rows = []
    for stop_id in world.state.njt_arrivals:
        response = await _get(f"/api/njt-arrivals/{stop_id}")
        assert response.status_code == 200
        rows += response.json()["arrivals"]
    assert len(rows) == 556
    assert [row["headsign"] for row in rows] == [fallback(lines, row) for row in rows]

    # NOT VACUOUS: the decode alone names most of these trains from the renumbered table.
    decoded, _arrivals, _report = decode_alone(REPLACED, world.generation, TU_NOW)
    assert sum(t["headsign"] != fallback(lines, t) for t in decoded) == 62


async def test_with_trips_kept_only_the_marked_unjoined_trains_lose_their_names(world, monkeypatch):
    """A clean join keeps its headsign even where the stop witness marks its trip: the mark
    withholds only what the held table named for a train the schedule cannot speak for.
    Under the stand-in with trips kept, train 0053 is a marked clean join and keeps "Port
    Jervis"; train 3598 is unjoined and marked, and reads its line and number where the
    renumbered table named it "New Bridge Landing"."""
    await poll(world, monkeypatch, KEPT, at=TU_NOW)
    trains = {t["train_num"]: t for t in (await _get("/api/njt-trains")).json()["trains"]}
    assert ("identity" in trains["0053"], trains["0053"]["headsign"]) == (False, "Port Jervis")
    assert (trains["3598"]["identity"], trains["3598"]["headsign"]) == (
        "unjoined",
        "North Jersey Coast Line 3598",
    )
    assert (trains["6355"]["identity"], trains["6355"]["headsign"]) == (
        "unjoined",
        "Morris & Essex Line 6355",
    )
    decoded, _arrivals, _report = decode_alone(KEPT, world.generation, TU_NOW)
    by_number = {t["train_num"]: t["headsign"] for t in decoded}
    assert (by_number["3598"], by_number["6355"]) == ("New Bridge Landing", "Secaucus Station")
    changed = [n for n, t in trains.items() if t["headsign"] != by_number[n]]
    assert sorted(changed) == ["3598", "6355"]


# ---------------------------------------------------------------------------
# A swap, and a decode that cannot say
# ---------------------------------------------------------------------------


def _generation_b():
    """Another publication with the same tables (another content): the same trains decode
    alike under it, so any difference in the runs is the swap's alone."""
    return replace(GENERATION, identity=replace(GENERATION.identity, content="gen-b"))


async def test_a_swap_ends_the_miss_and_stop_runs(world, monkeypatch):
    """4.3's live-state rule for the two new runs: a run held under generation A says
    nothing about B, so the first decode under B starts them from none. Lengthened from
    A's, they would read since TU_NOW - 300 and the MISS run would already be past its
    hold."""
    state = world.state
    held_runs(world)
    b = static_refresh.assign_njt(world.app, _generation_b(), now=TU_NOW + 10)
    await poll(world, monkeypatch, REPLACED, at=TU_NOW + 20)
    assert state.njt_rows_generation is b
    assert state.njt_feed_health["generation"] == "gen-b"
    assert state.njt_miss_run == (TU_NOW + 20, TU_NOW + 20, TU_NOW + 20, TU_NOW + 20)
    assert state.njt_stop_run == (TU_NOW + 20, TU_NOW + 20)


@pytest.mark.parametrize("broken", ["read_witnesses", "miss_run", "stop_run"])
async def test_a_witness_fault_after_a_swap_still_ends_the_old_generations_runs(
    world, monkeypatch, broken
):
    """Condition 6 across a swap (the review round's F11): a fault leaves the runs as they
    were only under the SAME generation. Runs held under A must not survive a decode under B
    whose witness faulted: read under B's rows, they would be B's evidence and start a
    check, a trigger from a count that was never made. The swap's reset comes before the
    witness is read, so it holds through the fault."""
    state = world.state
    held_runs(world)
    faulty(monkeypatch, broken)
    b = static_refresh.assign_njt(world.app, _generation_b(), now=TU_NOW + 10)
    await poll(world, monkeypatch, REPLACED, at=TU_NOW + 20)
    assert state.njt_rows_generation is b
    assert state.njt_feed_health["witness_error"] == "the witness could not count: RuntimeError"
    assert (state.njt_miss_run, state.njt_stop_run) == (None, None)
    assert static_refresh.read_evidence(state) == static_refresh.NO_EVIDENCE


async def test_a_decode_that_cannot_say_keeps_the_runs_and_a_swap_ends_them(world, monkeypatch):
    """A valid feed of no trains measures no pair and checks no trip, so under the same
    generation it leaves both runs as they were, the very objects; after a swap the same
    body leaves none, because the swap, not the decode, ended them."""
    state = world.state
    miss, stop = held_runs(world)
    await poll(world, monkeypatch, empty_body(), at=TU_NOW + 20)
    assert state.njt_miss_run is miss
    assert state.njt_stop_run is stop
    assert {key: state.njt_feed_health[key] for key in WITNESS_KEYS} == dict.fromkeys(
        WITNESS_KEYS, 0
    )

    static_refresh.assign_njt(world.app, _generation_b(), now=TU_NOW + 30)
    await poll(world, monkeypatch, empty_body(), at=TU_NOW + 40)
    assert (state.njt_miss_run, state.njt_stop_run) == (None, None)


# ---------------------------------------------------------------------------
# The steady state, and a report with no body
# ---------------------------------------------------------------------------


async def test_the_steady_state_counts_and_starts_no_run(world, monkeypatch):
    """The committed capture under its own schedule: 90 running, 4 added, no miss, no stop
    id the table lacks, 8 of 1,130 pairs above 250 km/h. No run starts, the six marked
    trips are all clean joins so the rows are the decode's own, and ten minutes on
    /healthz names nothing for the schedule."""
    state = world.state
    await poll(world, monkeypatch, TU, at=TU_NOW)
    assert {key: state.njt_feed_health[key] for key in WITNESS_KEYS} == STEADY
    assert state.njt_feed_health["witness_error"] is None
    assert (state.njt_behind_run, state.njt_miss_run, state.njt_stop_run) == (None, None, None)
    trains, arrivals, _report = decode_alone(TU, world.generation, TU_NOW)
    assert state.feed_cache["njt"]["data"] == trains
    assert state.njt_arrivals == arrivals

    await poll(world, monkeypatch, later(TU, 600), at=TU_NOW + 600)
    response = await _get("/healthz")
    assert response.status_code == 200
    assert CODE not in response.json()["degraded"]
    assert (await _get("/api/status")).json()["njt_evidence"] == DEFAULT_EVIDENCE


async def test_a_report_with_no_body_reads_no_witness_and_leaves_the_runs(world, monkeypatch):
    """A report built by hand, as the tests' stand-in fetches build them, carries no body:
    there is nothing to read, which is no fault. The counts are null, witness_error is
    null, and the runs held are left as they were."""
    state = world.state
    miss, stop = held_runs(world)
    report = njt_feed.IdentityReport(40, 40, [])

    async def fetch(stops, trips, lines):
        return [], {}, TU_NOW, report

    monkeypatch.setattr(app_module, "fetch_njt_trains", fetch)
    await pollers._refresh_njt(world.app, None)
    assert state.njt_feed_health == {
        "total": 1,
        "ok": 1,
        "failed": [],
        "joined": 40,
        "checked": 40,
        "number_mismatches": 0,
        "no_identity": 0,
        "repeated_identity": 0,
        "generation": "test-generation",
        **NO_COUNTS,
        "witness_error": None,
    }
    assert state.njt_miss_run is miss
    assert state.njt_stop_run is stop
    assert state.njt_witness_fault is None


# ---------------------------------------------------------------------------
# /healthz static-refresh-failing, and njt_evidence's default shape
# ---------------------------------------------------------------------------


async def test_healthz_names_static_refresh_failing_at_three_failed_checks_and_never_gates(
    world, monkeypatch
):
    """Q4's first arm on the probe: the worker's NJ Transit record after its third failed
    check in a row. Two are not enough; the third raises the code, last of the degraded
    list, and the probe still answers 200 (it is never a reason to refuse a build)."""
    state = world.state
    # A fresh NJ Transit feed, so the probe's status answers for nothing but the codes.
    await poll(world, monkeypatch, TU, at=TU_NOW)
    worker = static_refresh.RefreshWorker(
        world.app, refresh_io(world.clock, fetch_error=OSError("connection cut"))
    )
    state.static_refresh = worker
    worker.cold_start_promoted(world.generation, None)
    for n in (1, 2, 3):
        world.clock[0] = TU_NOW + n
        assert await worker.check("timer") == "failed"
        response = await _get("/healthz")
        assert response.status_code == 200
        assert (FAILING in response.json()["degraded"]) == (n == 3)
    assert worker.njt.consecutive_failures == 3
    degraded = (await _get("/healthz")).json()["degraded"]
    assert degraded[-1] == FAILING
    assert FAILING not in models.HEALTH_GATING_CODES


async def test_njt_evidence_has_its_default_shape_on_a_fresh_state(world, monkeypatch):
    """Before the first decode every run is null and nothing is raised, whether a
    generation is held or not; and njt_feeds is null, since no poll has run."""
    status = (await _get("/api/status")).json()
    assert status["njt_evidence"] == DEFAULT_EVIDENCE
    assert status["njt_feeds"] is None
    # The fixture's own map, emptied in place rather than patched again (PR #130's rule).
    world.state.static.pop("njt")
    assert static_refresh.njt_generation(world.state) is None
    assert (await _get("/api/status")).json()["njt_evidence"] == DEFAULT_EVIDENCE
