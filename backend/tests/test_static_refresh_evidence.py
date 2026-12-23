"""The refresh worker's evidence triggers, Q3's rungs, the bound on downloads, and Q4's code
(Release 2, Step 2; the design's 3.2 and 6.2, and the Decisions' Q3, Q4, Q9, Q18 and Q21).

What these pin, by the design's numbers:
  A. respond_to_evidence and finish, pure: the start of a behind, MISS or stop run is a check
     at once, labelled by its trigger; while any run holds, each check takes the next of Q3's
     rungs from its end (600, 1200, 2400, 3600 s, jittered 0.9 to 1.1); once none holds the
     archive returns to its timer (mutation 3); after a promotion a run waits for the first
     rung; evidence that ends and starts again climbs the ladder, and only a timer or
     validity check that ends with none returns it to the first rung.
  B. Step 2's condition 7, through RefreshWorker: everything due in one poll is one check;
     a run that starts while a check is in flight, waits in Q25's settle, or waits out a
     mint hold with no token starts no second one; a usage-limit refusal takes no rung, and
     no run starts a check before its timer.
  C. Mutations 8, 9 and 11: the rungs end only once every run has ended, and a MISS count,
     or a count of trips at absent stop ids, moving about its trigger is one run, one check.
  D. Q4's static-refresh-failing: the failures arm at the third refusal, with /healthz still
     answering 200 (mutation 6's companion); held_back a good check (mutation 12); the age
     arm's boundary and the mint holds it leaves out; "expired"; nothing before a first check.
  E. The interlock judged by Q9's count of misses that are not ADDED.
  F. The clocks the evidence is read on: a swap between a run's start and the worker's look,
     a process with no evidence yet, and Eastern midnight for a hold's span.
  G. Extreme values stop nothing.

HERMETIC: no socket (getGTFS is an injected fetch, /healthz an ASGI transport), no credential,
and every clock injected. Where the worker's own loop runs, the test waits on events it sets
itself, never on time. Expectations are literals, or come from code these tests are not about
(zipfile, the decoder, zoneinfo).
"""

from __future__ import annotations

import asyncio
import copy
import io
import itertools
import json
import logging
import math
import types
import warnings
import zipfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import httpx
import pytest
from google.transit import gtfs_realtime_pb2
from held_generations import hold

import bus_static
import main as app_module
import njt_auth
import njt_static
import static_generations
import static_refresh
import static_shared
from feeds import njt as njt_feed
from feeds.shared import NYC_TZ
from routes import status as status_routes

pytestmark = pytest.mark.anyio

FIXTURES = Path(__file__).parent / "fixtures"
GTFS = FIXTURES / "njt_gtfs"
TU = (FIXTURES / "njt_tu.pb").read_bytes()
# The capture's own instant, inside the fixture's span (20260818 to 20270501), so a candidate
# built from it is in service on every clock these tests read.
TU_NOW = json.loads((FIXTURES / "njt_tu_expected.json").read_text(encoding="utf-8"))["now"]
# Q2's timer, 6 h, and the bound on its age arm, three of them (Q4).
PERIOD = 21600.0
THREE_PERIODS = 64800.0
MEMORY = {"vm_rss_kb": 300_000, "vm_hwm_kb": 310_000}
TOKEN = njt_auth.BorrowedToken("tok-1", 1)
# A base instant for the pure tests: any will do, and a whole one keeps every sum exact.
T = 1_000_000.0

Evidence = static_refresh.Evidence
NO_EVIDENCE = static_refresh.NO_EVIDENCE


# ---------------------------------------------------------------------------
# Archives, generations and a world to check in (after test_static_generation.py, whose
# helpers are private to it and change under its own branch's edits)
# ---------------------------------------------------------------------------


def members() -> dict[str, bytes]:
    """The committed fixture publication, member by member, as bytes."""
    return {path.name: path.read_bytes() for path in sorted(GTFS.glob("*.txt"))}


def archive(parts: dict[str, bytes] | None = None) -> bytes:
    """A deflated zip of `parts` (the fixture by default), every member dated alike so two
    builds of one member set are the same bytes."""
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for name, body in (parts or members()).items():
                info = zipfile.ZipInfo(name, date_time=(2026, 9, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, body)
    return buf.getvalue()


def renamed_trips(prefix: str = "R") -> dict[str, bytes]:
    """The fixture with every trip id replaced by one the capture's trains do not carry: a
    publication the trains are not on."""
    parts = members()
    for name in ("trips.txt", "stop_times.txt"):
        lines = parts[name].decode("utf-8").split("\r\n")
        out = [lines[0]] + [prefix + line if line else line for line in lines[1:]]
        parts[name] = "\r\n".join(out).encode("utf-8")
    return parts


def retitled(stop_id: str = "38", name: str = "A STATION RENAMED") -> dict[str, bytes]:
    """The fixture with one station's name changed: another publication whose trips the
    capture's trains are still on."""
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


def refused_candidate(prefix: str) -> bytes:
    """A publication the gate refuses (a stops.txt of headers only), its trips renamed by
    `prefix` so each prefix is another content: another candidate, not the same one again."""
    parts = renamed_trips(prefix)
    parts["stops.txt"] = parts["stops.txt"].split(b"\r\n", 1)[0] + b"\r\n"
    return archive(parts)


def build(tmp_path: Path, raw: bytes, name: str = "live.zip") -> njt_static.NjtGeneration:
    path = tmp_path / name
    path.write_bytes(raw)
    return njt_static.build_njt_generation(path, clock=lambda: 1.0)


class Clock:
    """The wall clock a check reads, moved by the test alone."""

    def __init__(self, now: float) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class MonoClock:
    """The token cache's monotonic clock, moved by the test."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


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
    body=None,
    borrowed: njt_auth.BorrowedToken | None = TOKEN,
    posts: list | None = None,
    during_fetch: float = 0.0,
    gate=None,
) -> static_refresh.RefreshIO:
    """A check's I/O: `body` is what getGTFS answers or raises (or a callable returning it,
    read at each POST), `during_fetch` the seconds the download takes on the clock, every
    POST appended to `posts`, and `gate`, when given, awaited inside the POST, which is how a
    test holds a check in flight."""

    async def fetch(token):
        if posts is not None:
            posts.append(token)
        if gate is not None:
            await gate()
        clock.advance(during_fetch)
        served = body() if callable(body) else body
        if isinstance(served, Exception):
            raise served
        return served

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


def held_world(live, clock: Clock, **io_kwargs):
    """An app holding `live` as assigned at clock.now, and a worker whose cold start promoted
    it then: the archive's first check, from whose end the timer runs (3.9)."""
    app = world(live)
    held = static_refresh.assign_njt(app, live, now=clock.now)
    worker = static_refresh.RefreshWorker(app, io_for(clock, **io_kwargs))
    worker.cold_start_promoted(held, None)
    return app, held, worker


async def look(worker: static_refresh.RefreshWorker, clock: Clock):
    """What the worker's loop does when it looks at clock.now (RefreshWorker.run without its
    waits): the check due now, run to its end, as (trigger, outcome); None when none is due."""
    action = worker.next_action()
    if action is None or action[0] > clock.now:
        return None
    return action[1], await worker.check(action[1])


def checks_ended(worker: static_refresh.RefreshWorker) -> asyncio.Event:
    """An event set as each check the worker's own loop runs returns, so a test waits on the
    check's end and never on time."""
    ended = asyncio.Event()
    real = worker.check

    async def check(trigger):
        try:
            return await real(trigger)
        finally:
            ended.set()

    worker.check = check  # run() calls self.check, which the instance attribute shadows
    return ended


async def settle_loop() -> None:
    """A few turns of the event loop, so the worker's loop reaches its next wait."""
    for _ in range(10):
        await asyncio.sleep(0)


async def stop(runner: asyncio.Task) -> None:
    runner.cancel()
    await asyncio.gather(runner, return_exceptions=True)


# The witnesses' runs, as feeds.njt hands them out, and the counts that move them.


def behind(at: float) -> njt_feed.BehindRun:
    return njt_feed.BehindRun(since=at, latest=at)


def miss(at: float) -> njt_feed.MissRun:
    return njt_feed.MissRun(at, at, None, None)


def stop_run(at: float) -> njt_feed.StopRun:
    return njt_feed.StopRun(since=at, latest=at)


def witnessed(
    *, running: int = 90, missed: int = 0, absent_stop_trips: int = 0, measured_pairs: int = 0
) -> njt_feed.WitnessCounts:
    return njt_feed.WitnessCounts(
        running=running,
        added=0,
        missed=missed,
        absent_stop_trips=absent_stop_trips,
        absent_stop_calls=absent_stop_trips,
        measured_pairs=measured_pairs,
        fast_pairs=0,
    )


def report(joined: int, checked: int, mismatches: int = 0) -> njt_feed.IdentityReport:
    warned = [njt_feed.IdentityWarning(njt_feed.NUMBER_MISMATCH, "") for _ in range(mismatches)]
    return njt_feed.IdentityReport(joined=joined, checked=checked, warnings=warned)


def decode(app, held, now: float, counts: njt_feed.WitnessCounts, found: njt_feed.IdentityReport):
    """One decode of the trains poll under `held`, the generation it decoded under the last
    time too, moving the three runs as pollers._refresh_njt and _read_witnesses move them."""
    state = app.state
    state.njt_behind_run = njt_feed.behind_run(getattr(state, "njt_behind_run", None), found, now)
    state.njt_miss_run = njt_feed.miss_run(
        getattr(state, "njt_miss_run", None), counts, found.checked, now
    )
    state.njt_stop_run = njt_feed.stop_run(getattr(state, "njt_stop_run", None), counts, now)
    state.njt_rows_generation = held


# The pure functions, each call with the middle of the jitter unless a test says otherwise.


def mid() -> float:
    return 0.5


def after_a_timer_check(ended_at: float = T) -> static_refresh.ArchiveRefresh:
    """A record whose last check was a timer check that ended `unchanged` with no evidence:
    the archive on its timer, its rung index at the first rung."""
    record = static_refresh.ArchiveRefresh()
    static_refresh.finish(record, "unchanged", trigger="timer", ended_at=ended_at, rand=mid)
    return record


def respond(record, evidence: Evidence, now: float, rand=mid) -> None:
    static_refresh.respond_to_evidence(record, evidence, now=now, rand=rand)


def answer(record, evidence: Evidence, *, trigger: str, ended_at: float, rand=mid) -> None:
    """A check that ended `unchanged` with `evidence` read at its end."""
    static_refresh.finish(
        record, "unchanged", trigger=trigger, ended_at=ended_at, rand=rand, evidence=evidence
    )


def arms(record, generation, now: float, holds=()) -> tuple[str, ...]:
    return static_refresh.refresh_failing_arms(record, generation, now=now, holds=holds)


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    """The fixture publication built once: a generation is frozen, and nothing here mutates
    one (assign_njt assigns a copy)."""
    return build(tmp_path_factory.mktemp("live"), archive())


@pytest.fixture(autouse=True)
def _stage_beside_the_cache(tmp_path, monkeypatch):
    """A check writes its stage beside the cache file, and promotes over it: a temp one; and
    the download record a check writes is this test's own."""
    monkeypatch.setattr(njt_static, "NJT_STATIC_ZIP", tmp_path / "cache" / "gtfs_njt.zip")
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})


def test_the_period_these_literals_assume_is_q2s_six_hours():
    """Every literal below is written against Q2's 6 h; an environment that overrode it
    (NJT_REFRESH_PERIOD_S) would fail here first, by name, rather than everywhere."""
    assert static_refresh.NJT_PERIOD_S == PERIOD == 6 * 3600
    assert static_refresh.HELD_BACK_RUNGS_S == (600.0, 1200.0, 2400.0, 3600.0)


# ---------------------------------------------------------------------------
# A. respond_to_evidence and finish, pure (3.2, Q3)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("evidence", "trigger"),
    [
        (Evidence(behind=behind(T + 100)), "behind"),
        (Evidence(miss=miss(T + 100)), "miss"),
        (Evidence(stop=stop_run(T + 100)), "stop"),
        # Two starting in one decode ask one check, labelled by the first in 3.5's order.
        (Evidence(miss=miss(T + 100), stop=stop_run(T + 100)), "miss"),
    ],
)
def test_a_runs_start_is_a_check_at_once_labelled_by_its_trigger(evidence, trigger):
    record = after_a_timer_check()
    respond(record, evidence, now=T + 100)
    assert (record.evidence_due, record.evidence_trigger) == (T + 100, trigger)
    assert (record.next_check_at, record.next_trigger) == (T + PERIOD, "timer"), "timer kept"


@pytest.mark.parametrize(
    ("rand", "steps"),
    [
        (0.5, [600.0, 1200.0, 2400.0, 3600.0, 3600.0]),
        (0.0, [540.0, 1080.0, 2160.0, 3240.0, 3240.0]),
        (1.0, [660.0, 1320.0, 2640.0, 3960.0, 3960.0]),
    ],
)
def test_while_evidence_holds_each_check_takes_the_next_rung_from_its_end(rand, steps):
    """Q3's rungs, 10, 20 and 40 minutes and then every 60, each from the END of the check
    before it (the rulings' item 1), jittered 0.9 to 1.1; labelled by the open run; and a run
    a check answered asks nothing again."""
    record = after_a_timer_check()
    evidence = Evidence(behind=behind(T + 100))
    respond(record, evidence, now=T + 100, rand=lambda: rand)
    end = T + 160
    taken = []
    for _ in range(5):
        answer(record, evidence, trigger="behind", ended_at=end, rand=lambda: rand)
        respond(record, evidence, now=end + 1, rand=lambda: rand)
        assert (record.evidence_due, record.next_trigger) == (None, "behind")
        taken.append(record.next_check_at - end)
        end = record.next_check_at + 45  # each rung's check takes 45 s
    if rand == 0.5:
        assert taken == steps
    else:
        assert taken == pytest.approx(steps)


def test_when_the_evidence_ends_the_archive_returns_to_its_timer():
    """MUTATION 3. Ended between two rungs: next_check_at goes back to the last check's end
    plus the period, labelled `timer`; and a rung's check during which it ended takes the
    period from its own end, not the next rung."""
    record = after_a_timer_check()
    evidence = Evidence(behind=behind(T + 100))
    respond(record, evidence, now=T + 100)
    answer(record, evidence, trigger="behind", ended_at=T + 160)
    answer(record, evidence, trigger="behind", ended_at=T + 800)
    assert record.next_check_at == T + 800 + 1200
    respond(record, NO_EVIDENCE, now=T + 900)
    assert (record.next_check_at, record.next_trigger) == (T + 800 + 21600, "timer")
    assert record.evidence_due is None

    record = after_a_timer_check()
    respond(record, evidence, now=T + 100)
    answer(record, evidence, trigger="behind", ended_at=T + 160)
    answer(record, NO_EVIDENCE, trigger="behind", ended_at=T + 790)
    assert (record.next_check_at, record.next_trigger) == (T + 790 + 21600, "timer")


@pytest.mark.parametrize("promoted_by", ["cold-start", "timer"])
def test_after_a_promotion_a_run_waits_for_the_first_rung_from_its_end(promoted_by):
    """3.2: the check that promoted the generation read the publication moments before, so
    a run's start asks the NEXT rung from that check's end, and at once once that is past."""
    for rand, due in ((0.5, T + 600), (0.0, T + 540)):
        record = static_refresh.ArchiveRefresh()
        static_refresh.finish(record, "promoted", trigger=promoted_by, ended_at=T, rand=mid)
        respond(record, Evidence(stop=stop_run(T + 20)), now=T + 20, rand=lambda: rand)
        assert (record.evidence_due, record.evidence_trigger) == (pytest.approx(due), "stop")
    record = static_refresh.ArchiveRefresh()
    static_refresh.finish(record, "promoted", trigger=promoted_by, ended_at=T, rand=mid)
    respond(record, Evidence(behind=behind(T + 700)), now=T + 700)
    assert (record.evidence_due, record.evidence_trigger) == (T + 700, "behind")


def test_evidence_that_ends_and_starts_again_climbs_the_ladder_it_does_not_restart_it():
    """The second run waits for rung 1, 1200 s after the last check's end, where a restart
    would check at once; at once only where that rung is already past. The wait spends no
    rung (as the wait after a promotion spends none), so its own check takes rung 1 from its
    end and the index then reads 2: the build's rule, measured into the design's bound."""
    record = after_a_timer_check()
    first = Evidence(behind=behind(T + 100))
    respond(record, first, now=T + 100)
    assert record.evidence_due == T + 100
    answer(record, first, trigger="behind", ended_at=T + 160)
    assert record.next_check_at == T + 160 + 600
    respond(record, NO_EVIDENCE, now=T + 300)
    assert record.next_check_at == T + 160 + 21600, "back on the timer"
    late = copy.deepcopy(record)

    second = Evidence(miss=miss(T + 400))
    respond(record, second, now=T + 400)
    assert (record.evidence_due, record.evidence_trigger) == (T + 160 + 1200, "miss")
    answer(record, second, trigger="miss", ended_at=T + 1400)
    assert (record.next_check_at, record.next_trigger) == (T + 1400 + 1200, "miss")
    answer(record, second, trigger="miss", ended_at=T + 2700)
    assert record.next_check_at == T + 2700 + 2400

    respond(late, Evidence(miss=miss(T + 5000)), now=T + 5000)
    assert late.evidence_due == T + 5000


@pytest.mark.parametrize("resets", ["timer", "validity"])
def test_the_rung_index_returns_to_the_first_only_at_a_timer_or_validity_check_with_none(resets):
    record = after_a_timer_check()
    first = Evidence(behind=behind(T + 100))
    respond(record, first, now=T + 100)
    answer(record, first, trigger="behind", ended_at=T + 160)
    answer(record, first, trigger="behind", ended_at=T + 800)
    assert record.evidence_rung == 2
    end = T + 2000
    for index, trigger in ((3, "behind"), (4, "miss"), (5, "stop")):
        # An evidence check that ends with none: the period, and a rung spent all the same,
        # since the evidence asked for it (the review round: a run that ended while its
        # check was in flight, or during a hold, must not buy a check at once again).
        answer(record, NO_EVIDENCE, trigger=trigger, ended_at=end)
        assert (record.next_check_at, record.evidence_rung) == (end + 21600, index)
        end += 21600
    # A new run 100 s after the last end waits for the ceiling's rung from it: the index is
    # what it reads, held at the last of Q3's rungs.
    probe = copy.deepcopy(record)
    last = record.last_checked_at
    respond(probe, Evidence(stop=stop_run(last + 100)), now=last + 100)
    assert probe.evidence_due == last + 3600
    # A timer check that ends WITH evidence takes the ceiling's rung and climbs.
    other = Evidence(stop=stop_run(end - 10))
    answer(record, other, trigger="timer", ended_at=end)
    assert (record.next_check_at, record.evidence_rung) == (end + 3600, 6)
    # The timer (or a crossing) ending with none: the first rung again.
    end += 3600
    answer(record, NO_EVIDENCE, trigger=resets, ended_at=end)
    assert (record.next_check_at, record.next_trigger, record.evidence_rung) == (
        end + 21600,
        "timer",
        0,
    )
    respond(record, Evidence(miss=miss(end + 50)), now=end + 50)
    assert record.evidence_due == end + 50, "a run's start is a check at once again"


def _hold(record, evidence: Evidence, *, trigger: str, ended_at: float) -> None:
    """A check that ended `held_back` on one candidate, with `evidence` read at its end."""
    static_refresh.finish(
        record,
        "held_back",
        trigger=trigger,
        ended_at=ended_at,
        content="candidate",
        counts={"trip_updates": None, "live": None, "candidate": None},
        rand=mid,
        evidence=evidence,
    )


def test_a_run_that_ends_and_starts_again_during_a_hold_climbs_the_ladder():
    """THE REVIEW ROUND'S FINDING, condition 7: a held-back check spent no rung, so during a
    hold a behind run that ended and started again bought a check at once at every start,
    15 getGTFS POSTs in 1,050 s through the worker where a plain episode makes 1. Now a
    check the evidence asked for spends a rung whatever its outcome: each start after the
    first waits for the next of Q3's rungs from the last check's end."""
    record = after_a_timer_check()
    _hold(record, NO_EVIDENCE, trigger="timer", ended_at=T + 10)
    assert record.evidence_rung == 0
    starts = []
    last_end = T + 10
    for k in range(5):
        at = last_end + 20
        run = Evidence(behind=behind(at))
        respond(record, run, now=at)
        starts.append(record.evidence_due - last_end)
        ended = max(at, record.evidence_due) + 30
        _hold(record, run, trigger="behind", ended_at=ended)
        respond(record, NO_EVIDENCE, now=ended + 20)
        last_end = ended
    # At once, then 1200, 2400, 3600 and 3600 from the last check's end: the ladder, not five
    # checks at once. A start after the check at once waits for the rung that check spent's
    # successor (the index stands at 1), so a run that keeps ending and starting again
    # skips the first rung, as the plain flapping episode does: fewer downloads, not more.
    assert starts == [20.0, 1200.0, 2400.0, 3600.0, 3600.0]
    assert record.evidence_rung == 5


def test_a_run_that_ends_while_its_check_is_in_flight_still_spends_the_rung():
    """The same finding's other door: a run that started a check and ended before it did
    (a download at peak takes seconds, a decode comes every 20 s) left the index where it
    was, so the next start was a check at once again."""
    record = after_a_timer_check()
    first = Evidence(stop=stop_run(T + 100))
    respond(record, first, now=T + 100)
    assert record.evidence_due == T + 100
    answer(record, NO_EVIDENCE, trigger="stop", ended_at=T + 130)
    assert record.evidence_rung == 1
    respond(record, Evidence(stop=stop_run(T + 150)), now=T + 150)
    assert record.evidence_due == T + 130 + 1200


def test_a_held_back_timer_check_that_ends_with_none_returns_to_the_first_rung():
    """The review round's second finding: the held_back branch skipped the reset a timer,
    validity or cold-start check ending with no evidence makes."""
    record = after_a_timer_check()
    respond(record, Evidence(miss=miss(T + 100)), now=T + 100)
    answer(record, Evidence(miss=miss(T + 100)), trigger="miss", ended_at=T + 160)
    assert record.evidence_rung == 1
    _hold(record, NO_EVIDENCE, trigger="timer", ended_at=T + 30000)
    assert record.evidence_rung == 0
    respond(record, Evidence(behind=behind(T + 30050)), now=T + 30050)
    assert record.evidence_due == T + 30050, "a run's start is a check at once again"


def test_a_run_that_starts_during_a_held_back_check_is_answered_by_it():
    """Condition 7 where the ladder does not cover it: a hold whose own rung has climbed to
    the ceiling, 60 minutes, while the evidence's ladder stands at its first step. A run that
    starts while that check is in flight is answered by it, read at its end, so the next
    check is the hold's rung; were it not marked answered, it would buy a check at the
    evidence's next rung, 20 minutes on, a second check for evidence that arrived during
    the first (mutation C7)."""
    record = after_a_timer_check()
    end = T + 10
    for _ in range(3):
        _hold(record, NO_EVIDENCE, trigger="timer", ended_at=end)
        end = record.next_check_at
    assert (record.held_rung, record.evidence_rung) == (3, 0)
    started = Evidence(behind=behind(end - 5))
    _hold(record, started, trigger="timer", ended_at=end)
    assert record.next_check_at == end + 3600
    respond(record, started, now=end + 1)
    assert (record.evidence_due, record.evidence_trigger) == (None, None)
    assert record.next_check_at == end + 3600


def test_a_usage_limit_refusal_and_a_promotion_spend_no_rung():
    """Q2: a usage-limit refusal climbs no rungs, evidence or not, and a promotion is the end
    a run under the new generation takes its next rung from (3.2): neither moves the index."""
    record = after_a_timer_check()
    run = Evidence(behind=behind(T + 100))
    static_refresh.finish(
        record,
        "failed",
        trigger="behind",
        ended_at=T + 130,
        error="NJ Transit getGTFS usage limit reached",
        rand=mid,
        evidence=run,
        usage_limited=True,
    )
    assert record.evidence_rung == 0
    static_refresh.finish(
        record, "promoted", trigger="behind", ended_at=T + 22000, rand=mid, evidence=NO_EVIDENCE
    )
    assert record.evidence_rung == 0
    respond(record, Evidence(behind=behind(T + 22020)), now=T + 22020)
    assert record.evidence_due == T + 22000 + 600


def shortest() -> float:
    """The jitter's low end: each rung 0.9 of what is written, the most checks it allows."""
    return 0.0


def _ended(record, outcome: str, *, ended_at: float, content=None, evidence=NO_EVIDENCE):
    """One check of trigger "behind" that ended `outcome`, with `evidence` read at its end."""
    static_refresh.finish(
        record,
        outcome,
        trigger="behind",
        ended_at=ended_at,
        error=None if outcome in ("unchanged", "promoted") else "the reason",
        content=content,
        counts={"trip_updates": None, "live": None, "candidate": None},
        rand=mid,
        evidence=evidence,
    )


def test_the_holds_rung_returns_to_the_first_only_where_the_hold_is_cleared():
    """Item 4 on PR #165: `failed`, `deferred`, a refused check of the same content and one
    that reached no content leave the hold, and so its rung; the next hold of that content
    waits the rung after the last. Another content's refusal and `unchanged` clear the hold
    and the rung with it."""
    run = Evidence(behind=behind(T + 1))
    record = after_a_timer_check()
    _ended(record, "held_back", ended_at=T + 10, content="candidate", evidence=run)
    assert record.held_rung == 1
    _ended(record, "failed", ended_at=T + 20, evidence=run)
    _ended(record, "refused", ended_at=T + 30, content="candidate", evidence=run)
    _ended(record, "refused", ended_at=T + 40, evidence=run)
    _ended(record, "deferred", ended_at=T + 50, evidence=run)
    assert (record.held_rung, record.held_back_content) == (1, "candidate")
    _ended(record, "held_back", ended_at=T + 60, content="candidate", evidence=run)
    assert record.next_check_at == T + 60 + 1200, "the second rung, not the first again"
    assert (record.held_rung, record.held_back_since) == (2, T + 10)
    _ended(record, "refused", ended_at=T + 70, content="another", evidence=run)
    assert (record.held_rung, record.held_back_content) == (0, None)
    _ended(record, "held_back", ended_at=T + 80, content="candidate", evidence=run)
    assert record.next_check_at == T + 80 + 600
    _ended(record, "unchanged", ended_at=T + 90, evidence=run)
    assert (record.held_rung, record.held_back_content) == (0, None)


def _checks_under_an_open_run(outcomes: list[str], *, cycle: bool, horizon: float) -> list[float]:
    """The instants of every check from a timer check at 0 that ended with none, under a
    behind run that starts at 1 and holds throughout, at the shortest jitter, each check
    ending at its own start: the outcomes in turn, cycled or the last repeated. A hold is
    always of one candidate. Pure: finish and respond_to_evidence alone, as the worker
    drives them."""
    record = static_refresh.ArchiveRefresh()
    static_refresh.finish(record, "unchanged", trigger="timer", ended_at=0.0, rand=shortest)
    run = Evidence(behind=behind(1.0))
    times, now = [0.0], 0.0
    for n in range(10_000):
        static_refresh.respond_to_evidence(record, run, now=now + 1, rand=shortest)
        due = min(at for at in (record.evidence_due, record.next_check_at) if at is not None)
        now = max(now + 1, due)
        if now >= horizon:
            return times
        times.append(now)
        outcome = outcomes[n % len(outcomes)] if cycle else outcomes[min(n, len(outcomes) - 1)]
        static_refresh.finish(
            record,
            outcome,
            trigger="behind",
            ended_at=now,
            error=None if outcome in ("held_back", "unchanged") else "the reason",
            content={"held_back": "candidate", "refused": "another"}.get(outcome),
            counts={"trip_updates": None, "live": None, "candidate": None},
            rand=shortest,
            evidence=run,
        )
    raise AssertionError("the horizon was not reached")


def test_held_back_and_failed_checks_of_one_candidate_alternating_against_the_bound():
    """The outside review's P2 (item 4): held_back and failed checks of one candidate
    alternating under an open run. Its rung returned to the first at every failure, which
    made 15 checks in the first 6 h here and 49 in 24 h (the review measured 14 and 48 on its
    own shape). Kept, the rung climbs: 11 and 31, one above Q3's 10 and 30, because the hold's
    ladder climbs at every other check while the evidence's climbs at each (the PR body's
    bound table)."""
    six_h = _checks_under_an_open_run(["held_back", "failed"], cycle=True, horizon=21600.0)
    assert six_h == [0, 1, 541, 1621, 2701, 5941, 8101, 11341, 14581, 17821, 21061]
    day = _checks_under_an_open_run(["held_back", "failed"], cycle=True, horizon=86400.0)
    assert len(day) == 31


def test_three_failed_checks_then_holds_of_one_candidate_are_the_bounds_worst_case():
    """The worst any sequence of held_back, failed and same-content refused checks of one
    candidate reaches under an open run (searched over every sequence of the first nine,
    held or flapping evidence): the evidence's ladder climbs through three failures, then
    the first hold starts the hold's own ladder at its first rung (Step 1's rule, which
    item 4 keeps). 12 in the first 6 h and 32 in 24 h, against Q3's 10 and 30: left for a
    ruling, since holding it to Q3's would take the hold's rung from the evidence's."""
    six_h = _checks_under_an_open_run(
        ["failed", "failed", "failed", "held_back"], cycle=False, horizon=21600.0
    )
    assert six_h == [0, 1, 541, 1621, 3781, 4321, 5401, 7561, 10801, 14041, 17281, 20521]
    day = _checks_under_an_open_run(
        ["failed", "failed", "failed", "held_back"], cycle=False, horizon=86400.0
    )
    assert len(day) == 32


@pytest.mark.parametrize("between", ["unchanged", "refused"])
def test_a_hold_cleared_between_its_checks_begins_its_rungs_again_as_ruled(between):
    """The second adversarial round's F6, pinned, a planning estimate (ruling A): a hold of one
    candidate cleared between its checks, by `unchanged` (getGTFS serving the live
    publication in turn) or by a refusal of another content, begins its rungs again at each
    hold, as Step 1's rule and item 4 have it ("returns to the first only where the hold is
    cleared"). Under an open run that reads 15 in the first 6 h and 49 in 24 h, the pace of a
    publisher serving two publications in turn, like the bound's last row."""
    six_h = _checks_under_an_open_run(["held_back", between], cycle=True, horizon=21600.0)
    assert len(six_h) == 15
    day = _checks_under_an_open_run(["held_back", between], cycle=True, horizon=86400.0)
    assert len(day) == 49


def _neither_hold(record, *, ended_at: float, content: str = "candidate") -> None:
    """A check that ended held back because neither decode could judge (Q21's bounded hold)."""
    static_refresh.finish(
        record,
        "held_back",
        trigger="timer",
        ended_at=ended_at,
        error=static_refresh.TRAINS_NOT_ON_IT,
        content=content,
        counts={"trip_updates": None, "live": None, "candidate": None},
        neither_could_judge=True,
        rand=mid,
    )


def test_a_check_that_keeps_the_bounded_hold_waits_no_later_than_its_bound():
    """The second adversarial round's F7: while neither decode can judge, the hold promotes
    one period from its start (Q21). A failed check, or a refusal of the same content, before
    that bound waits no later than it, with a run open or not, and so does the timer the
    evidence falls back to; one that ends at or after the bound keeps its own wait, so a
    transfer failing there is not retried at once. A hold the live decode judged has no such
    bound, and a cleared hold leaves none behind."""
    bound = T + 21600
    record = after_a_timer_check()
    _neither_hold(record, ended_at=T)
    assert record.next_check_at == T + 600
    _ended(record, "failed", ended_at=T + 20460)
    assert (record.next_check_at, record.next_trigger) == (bound, "timer")
    _ended(record, "refused", ended_at=T + 20500, content="candidate")
    assert record.next_check_at == bound
    run = Evidence(behind=behind(T + 20000))
    _ended(record, "failed", ended_at=T + 21000, evidence=run)
    assert (record.next_check_at, record.on_evidence) == (bound, True)
    respond(record, NO_EVIDENCE, now=T + 21100)
    assert (record.next_check_at, record.next_trigger) == (bound, "timer")
    _ended(record, "failed", ended_at=T + 21700)
    assert record.next_check_at == T + 21700 + 21600, "at the bound: its own wait, no loop"

    record = after_a_timer_check()
    _ended(record, "held_back", ended_at=T, content="candidate")
    _ended(record, "failed", ended_at=T + 20460)
    assert record.next_check_at == T + 20460 + 21600, "a judged hold has no bound"

    record = after_a_timer_check()
    _neither_hold(record, ended_at=T)
    _ended(record, "unchanged", ended_at=T + 1000)
    assert record.held_unjudged_since is None
    _ended(record, "failed", ended_at=T + 20460)
    assert record.next_check_at == T + 20460 + 21600


def _judged_then_unjudged() -> static_refresh.ArchiveRefresh:
    """A candidate the interlock held back by its judgment at T - 5000, then could not judge
    at T: held_back_since the judged hold's end, held_unjudged_since the unjudged one's."""
    record = after_a_timer_check(ended_at=T - 6000)
    _ended(record, "held_back", ended_at=T - 5000, content="candidate")
    _neither_hold(record, ended_at=T)
    assert (record.held_back_since, record.held_unjudged_since) == (T - 5000, T)
    return record


def test_a_usage_limit_refusal_keeps_its_period_through_the_bounded_hold():
    """Claude's second pass on PR #165, item 3: a hold neither decode could judge, then a
    usage-limit refusal 310 minutes into it. Its next check is a whole period after the
    refusal (Q2), not the hold's bound 50 minutes later, since the bound's promotion needs a
    download getGTFS has just refused; with a run open or not. A failed check that was not
    usage-limited is still pulled back to the bound. Since ruling O (Claude's sixth pass on
    PR #165) that bound is read from held_unjudged_since, so the candidate here was judged
    and held 5,000 s before the hold no decode could judge: counted from held_back_since, the
    bound would have passed before the failure, and nothing would pull it back."""
    for evidence in (NO_EVIDENCE, Evidence(behind=behind(T + 18000))):
        record = _judged_then_unjudged()
        static_refresh.finish(
            record,
            "failed",
            trigger="timer",
            ended_at=T + 18600,
            error="NJ Transit getGTFS usage limit reached",
            rand=mid,
            evidence=evidence,
            usage_limited=True,
        )
        assert (record.next_check_at, record.next_trigger) == (T + 18600 + 21600, "timer")
        # A run that starts after the refusal asks nothing before that wait (Q2). (The third
        # review round's F6: this step used to respond with no evidence, which could not fail.)
        respond(record, Evidence(stop=stop_run(T + 18700)), now=T + 18700)
        assert (record.evidence_due, record.next_check_at) == (None, T + 18600 + 21600)
    record = _judged_then_unjudged()
    _ended(record, "failed", ended_at=T + 18600)
    assert record.next_check_at == T + 21600, "not usage-limited: the bound still holds"


# RULING O (Claude's sixth pass on PR #165, on the sixth review round's F2 and the sixth
# outside review's second finding): Q21's bound counts not knowing, and nothing else. Its
# period runs from held_unjudged_since, the first of a candidate's unbroken run of holds no
# decode could judge; a judged hold ends that run, and held_back_since stays the first hold of
# any kind.


def test_a_judged_hold_then_unjudged_ones_count_the_bound_from_the_first_unjudged():
    """Ruling O (a) and (b): a candidate the interlock judged and held at T, then could not
    judge from T + 30000 on. held_back_since stays T; held_unjudged_since is the first
    unjudged hold's end, and both pull-backs fall one period after it, at T + 51600: finish's
    for a hold whose rung runs past it, _held_bound's for a failure a second before it. Not
    one period after held_back_since, T + 21600, long past, and not a second before."""
    record = after_a_timer_check(ended_at=T - 1000)
    _ended(record, "held_back", ended_at=T, content="candidate")
    assert (record.held_back_since, record.held_unjudged_since, record.next_check_at) == (
        T,
        None,
        T + 600,
    )
    _neither_hold(record, ended_at=T + 30000)
    assert (record.held_back_since, record.held_unjudged_since, record.next_check_at) == (
        T,
        T + 30000,
        T + 31200,
    )
    _neither_hold(record, ended_at=T + 49000)
    assert (record.held_back_since, record.held_unjudged_since, record.next_check_at) == (
        T,
        T + 30000,
        T + 51400,
    )
    _neither_hold(record, ended_at=T + 51000)
    assert record.next_check_at == T + 51600, "the rung, 3600 s, pulled back to the bound"
    _ended(record, "failed", ended_at=T + 51599)
    assert record.next_check_at == T + 51600, "a second before the bound: pulled back to it"
    _ended(record, "failed", ended_at=T + 51600)
    assert record.next_check_at == T + 51600 + 21600, "at the bound: its own wait"


def test_a_judged_hold_between_two_unjudged_runs_starts_the_count_again():
    """Ruling O (a): a judged hold ends the run and the count, and the next hold that cannot
    be judged starts a new one. Two unjudged holds from T, a judged one at T + 1800, an
    unjudged one at T + 4200: the bound is T + 25800, so a failure at T + 25000 waits for it
    and not for its own period; counted from the first run, T + 21600, it would have passed."""
    record = after_a_timer_check(ended_at=T - 1000)
    _neither_hold(record, ended_at=T)
    _neither_hold(record, ended_at=T + 600)
    assert (record.held_back_since, record.held_unjudged_since) == (T, T)
    _ended(record, "held_back", ended_at=T + 1800, content="candidate")
    assert (record.held_back_since, record.held_unjudged_since, record.next_check_at) == (
        T,
        None,
        T + 4200,
    )
    _neither_hold(record, ended_at=T + 4200)
    assert (record.held_back_since, record.held_unjudged_since, record.next_check_at) == (
        T,
        T + 4200,
        T + 7800,
    )
    _ended(record, "failed", ended_at=T + 25000)
    assert record.next_check_at == T + 25800


def test_a_candidate_never_judged_is_bounded_from_its_first_hold_as_before():
    """Q21 as it stood, for a candidate no decode could ever judge: held_unjudged_since is its
    first hold's end, as held_back_since is, through every hold of the run, and the bound's
    check falls one period after it (test_static_generation's
    test_with_no_usable_body_the_hold_publishes_null_counts promotes there, unchanged)."""
    record = after_a_timer_check(ended_at=T - 1000)
    nexts = []
    for at in (T, T + 600, T + 1800, T + 4200, T + 21000):
        _neither_hold(record, ended_at=at)
        assert (record.held_back_since, record.held_unjudged_since) == (T, T)
        nexts.append(record.next_check_at)
    assert nexts == [T + 600, T + 1800, T + 4200, T + 7800, T + 21600]


def test_another_candidates_unjudged_hold_starts_its_own_run():
    """A hold of another content is another candidate: its first hold no decode could judge
    starts its own run, as it starts its own held_back_since (the second ruling)."""
    record = after_a_timer_check(ended_at=T - 1000)
    _neither_hold(record, ended_at=T)
    _neither_hold(record, ended_at=T + 600, content="another")
    assert (
        record.held_back_since,
        record.held_back_content,
        record.held_unjudged_since,
        record.next_check_at,
    ) == (T + 600, "another", T + 600, T + 1200)


@pytest.mark.parametrize(
    "outcome,content,after",
    [
        pytest.param("failed", None, (T - 500, "candidate", T), id="failed-leaves-it"),
        pytest.param("deferred", None, (T - 500, "candidate", T), id="deferred-leaves-it"),
        pytest.param("refused", "candidate", (T - 500, "candidate", T), id="refused-same"),
        pytest.param("refused", None, (T - 500, "candidate", T), id="refused-no-content"),
        pytest.param("unchanged", None, (None, None, None), id="unchanged-clears-it"),
        pytest.param("promoted", None, (None, None, None), id="promoted-clears-it"),
        pytest.param("refused", "another", (None, None, None), id="refused-another"),
    ],
)
def test_held_unjudged_since_goes_with_the_hold_and_nothing_unjudged_ends_its_run(
    outcome, content, after
):
    """Ruling O (a): the instant is cleared wherever the hold is, by `unchanged`, `promoted`
    and a refusal of another content; `failed`, `deferred` and a refusal of the same content
    or of none judge nothing, so they leave the hold and leave the run as it was. A judged
    hold at T - 500 first, so held_back_since and held_unjudged_since differ here."""
    record = after_a_timer_check(ended_at=T - 1000)
    _ended(record, "held_back", ended_at=T - 500, content="candidate")
    _neither_hold(record, ended_at=T)
    _ended(record, outcome, ended_at=T + 100, content=content)
    assert (record.held_back_since, record.held_back_content, record.held_unjudged_since) == after


def test_published_serves_held_unjudged_since_and_null_on_a_judged_hold():
    """Ruling O (c): static_archives.njt serves the instant, so the read shows which kind of
    hold stands and when its bound falls (at it plus the timer period): the instant after a
    hold no decode could judge, null after a judged one, held_back_since kept."""
    record = after_a_timer_check(ended_at=T - 1000)
    _neither_hold(record, ended_at=T)
    assert record.published() == {
        "last_checked_at": T,
        "last_check": "held_back",
        "last_check_trigger": "timer",
        "last_refresh_error": "the trains are not on this publication yet",
        "consecutive_failures": 0,
        "next_check_at": T + 600,
        "last_good_at": T,
        "held_back_since": T,
        "held_back_content": "candidate",
        "held_unjudged_since": T,
        "interlock_counts": {"trip_updates": None, "live": None, "candidate": None},
        "last_build_memory": None,
    }
    _ended(record, "held_back", ended_at=T + 600, content="candidate")
    assert record.published() == {
        "last_checked_at": T + 600,
        "last_check": "held_back",
        "last_check_trigger": "behind",
        "last_refresh_error": "the reason",
        "consecutive_failures": 0,
        "next_check_at": T + 1800,
        "last_good_at": T + 600,
        "held_back_since": T,
        "held_back_content": "candidate",
        "held_unjudged_since": None,
        "interlock_counts": {"trip_updates": None, "live": None, "candidate": None},
        "last_build_memory": None,
    }


async def test_the_checks_bound_counts_from_the_first_hold_it_could_not_judge(live):
    """Ruling O through static_refresh.check_njt, the MISS arm's hold (the trains' trip ids
    are not the candidate's: 86 missed beside 0). Judged and held at TU_NOW + 60; a period
    on, the trains poll's body is still the one decoded at TU_NOW, too old to judge. Counted
    from held_back_since, that check promoted (the sixth outside review's second finding);
    now it holds, and starts the period: held a second short of it, promoted at it."""
    app = world(live)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    io = io_for(clock, body=archive(renamed_trips()))
    keep_body(app, TU, TU_NOW)

    def hold() -> tuple:
        return (
            record.last_check,
            record.held_back_since,
            record.held_unjudged_since,
            record.next_check_at,
        )

    assert await static_refresh.check_njt(app, record, "timer", io) == "held_back"
    assert (record.interlock_counts["live"]["missed"], record.interlock_counts["candidate"]) == (
        0,
        {
            "joined": 0,
            "checked": 0,
            "number_mismatches": 0,
            "missed": 86,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        },
    )
    assert hold() == ("held_back", TU_NOW + 60, None, TU_NOW + 660)
    clock.now = TU_NOW + 60 + PERIOD
    assert await static_refresh.check_njt(app, record, "timer", io) == "held_back"
    assert record.interlock_counts == {"trip_updates": None, "live": None, "candidate": None}
    assert hold() == ("held_back", TU_NOW + 60, TU_NOW + 60 + PERIOD, TU_NOW + 60 + PERIOD + 1200)
    clock.now = TU_NOW + 60 + 2 * PERIOD - 1
    assert await static_refresh.check_njt(app, record, "timer", io) == "held_back"
    assert hold() == ("held_back", TU_NOW + 60, TU_NOW + 60 + PERIOD, TU_NOW + 60 + 2 * PERIOD)
    clock.now = TU_NOW + 60 + 2 * PERIOD
    assert await static_refresh.check_njt(app, record, "timer", io) == "promoted"
    assert app.state.static["njt"] is not live
    assert hold() == ("promoted", None, None, TU_NOW + 60 + 3 * PERIOD)


async def test_api_status_serves_held_unjudged_since(live, monkeypatch):
    """Ruling O (c) on the served surface, through the real worker and /api/status: after a
    hold no decode could judge (no trip-update body kept), static_archives.njt's
    held_unjudged_since is that check's end; after a judged hold it is null, held_back_since
    kept."""
    clock = Clock(TU_NOW + 60)
    app, held, worker = held_world(live, clock, body=archive(renamed_trips()))
    serve_healthz(monkeypatch, held, worker, clock)

    async def njt_entry() -> dict:
        transport = httpx.ASGITransport(app=app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://status") as client:
            entry = (await client.get("/api/status")).json()["static_archives"]["njt"]
        return {key: entry[key] for key in ("last_check", "held_back_since", "held_unjudged_since")}

    clock.advance(1000)
    assert await worker.check("timer") == "held_back"
    unjudged = clock.now
    assert await njt_entry() == {
        "last_check": "held_back",
        "held_back_since": unjudged,
        "held_unjudged_since": unjudged,
    }
    clock.advance(600)
    keep_body(app, TU, clock.now)
    assert await worker.check("timer") == "held_back"
    assert await njt_entry() == {
        "last_check": "held_back",
        "held_back_since": unjudged,
        "held_unjudged_since": None,
    }


async def test_two_refusals_and_a_failure_read_as_three_failures_and_the_log_tells_them_apart(
    live, caplog
):
    """The sixth outside review's P3, as the runbook's (e) now states it: static_archives.njt
    shows the last check only, so two refusals and a failure are served exactly as three
    failures are, and the checks before the last are read in the worker's log, one line each,
    "NJ Transit static check (<trigger>): <outcome>" with its error."""
    failure = njt_auth.NjtUpstreamError("NJ Transit returned HTTP 503")

    async def served_after(bodies) -> dict:
        app = world(live)
        record = static_refresh.ArchiveRefresh()
        clock = Clock(TU_NOW + 60)
        for body in bodies:
            await static_refresh.check_njt(app, record, "timer", io_for(clock, body=body))
            clock.advance(100)
        return record.published()

    three_failures = await served_after([failure, failure, failure])
    caplog.clear()
    caplog.set_level(logging.INFO, logger="static_refresh")
    mixed = await served_after([refused_candidate("A"), refused_candidate("B"), failure])
    assert mixed == three_failures
    assert (mixed["last_check"], mixed["consecutive_failures"], mixed["last_refresh_error"]) == (
        "failed",
        3,
        "NjtUpstreamError",
    )
    assert [r.getMessage() for r in caplog.records if r.name == "static_refresh"] == [
        "NJ Transit static check (timer): refused "
        "(invalid archive: stops.txt yielded no usable stops)",
        "NJ Transit static check (timer): refused "
        "(invalid archive: stops.txt yielded no usable stops)",
        "NJ Transit static check (timer): failed (NjtUpstreamError)",
    ]


# Claude's second pass on PR #165, item 5: the bound restated as what it is. The figures by
# shape are measured counts (planning estimates, ruling A). The property below is the
# harness's lattice's figure (ruling D withdrew it as the code's): the worker enforces no
# spacing between checks, and the one rule about requests it enforces is the usage-limit wait
# (Claude's second pass, item 3, and third pass, item 3).
_LADDER_OUTCOMES = (
    "held_back",
    "held_back_neither",
    "failed",
    "usage_limited",
    "refused_same",
    "refused_other",
    "unchanged",
    "promoted",
)


def _ladder(outcomes, *, cycle: bool, horizon: float) -> list[float]:
    """The instants of every check from a timer check at 0 that ended with none, under a stop
    run that starts at 1 and holds throughout, at the shortest jitter, each check ending at
    its own start: `outcomes` in turn, cycled or the last repeated. Holds and same-content
    refusals are of one content, another content's refusal of a second. THE WORKER'S OWN
    BOUND IS MODELLED: a hold neither decode can judge, of one content, a period after the
    first of its unbroken run of such holds (held_unjudged_since, ruling O), is a promotion
    (_decide's `bounded`), or the harness would loop on an outcome the worker cannot
    return. A promotion's own evidence is none, and a run under the new
    generation starts at its first decode. Pure: finish and respond_to_evidence alone."""
    record = static_refresh.ArchiveRefresh()
    static_refresh.finish(record, "unchanged", trigger="timer", ended_at=0.0, rand=shortest)
    since = 1.0
    times, now = [0.0], 0.0
    for n in range(10_000):
        run = Evidence(stop=njt_feed.StopRun(since, since))
        static_refresh.respond_to_evidence(record, run, now=now + 1, rand=shortest)
        due = min(at for at in (record.evidence_due, record.next_check_at) if at is not None)
        now = max(now + 1, due)
        if now >= horizon:
            return times
        times.append(now)
        outcome = outcomes[n % len(outcomes)] if cycle else outcomes[min(n, len(outcomes) - 1)]
        if (
            outcome == "held_back_neither"
            and record.held_back_content == "A"
            and record.held_unjudged_since is not None
            and now - record.held_unjudged_since >= static_refresh.NJT_PERIOD_S
        ):
            outcome = "promoted"
        ended = {"trigger": "stop", "ended_at": now, "rand": shortest}
        if outcome in ("held_back", "held_back_neither"):
            static_refresh.finish(
                record,
                "held_back",
                error=static_refresh.TRAINS_NOT_ON_IT,
                content="A",
                counts={"trip_updates": None, "live": None, "candidate": None},
                neither_could_judge=outcome == "held_back_neither",
                evidence=run,
                **ended,
            )
        elif outcome in ("failed", "usage_limited"):
            static_refresh.finish(
                record,
                "failed",
                error="the reason",
                evidence=run,
                usage_limited=outcome == "usage_limited",
                **ended,
            )
        elif outcome in ("refused_same", "refused_other"):
            content = "A" if outcome == "refused_same" else "B"
            static_refresh.finish(
                record, "refused", error="the reason", content=content, evidence=run, **ended
            )
        elif outcome == "unchanged":
            static_refresh.finish(record, "unchanged", evidence=run, **ended)
        else:
            static_refresh.finish(
                record,
                "promoted",
                counts={"trip_updates": None, "live": None, "candidate": None},
                evidence=NO_EVIDENCE,
                **ended,
            )
            since = now + 1
    raise AssertionError("the horizon was not reached")


def _most_in_any(times: list[float], span: float) -> int:
    """The most checks in any window of `span` seconds, by two pointers over sorted times."""
    most, start = 0, 0
    for end, at in enumerate(times):
        while at - times[start] >= span:
            start += 1
        most = max(most, end - start + 1)
    return most


@pytest.mark.parametrize(
    "outcomes,cycle,horizon,count",
    [
        pytest.param(["failed"] * 3 + ["held_back"], False, 21600.0, 12, id="one-candidate-6h"),
        pytest.param(
            ["failed"] * 3
            + ["held_back"]
            + ["failed"] * 6
            + ["held_back_neither", "failed", "held_back"],
            False,
            86400.0,
            32,
            id="one-candidate-24h-the-outside-reviews-sequence",
        ),
        pytest.param(["held_back", "held_back", "unchanged"], True, 21600.0, 16, id="two-6h"),
        pytest.param(["held_back", "unchanged", "held_back"], True, 86400.0, 57, id="two-24h"),
        pytest.param(["held_back", "unchanged"], True, 21600.0, 15, id="f6-6h"),
        pytest.param(["held_back", "unchanged"], True, 86400.0, 49, id="f6-24h"),
        pytest.param(["held_back", "failed"], True, 21600.0, 11, id="alternation-6h"),
        pytest.param(["held_back", "failed"], True, 86400.0, 31, id="alternation-24h"),
    ],
)
def test_the_bounds_measured_rows_are_counts_by_shape(outcomes, cycle, horizon, count):
    """Item 5 (a): the bound's table, row by row, as measured counts from the timer check at
    0 (planning estimates by shape, ruling A, not maxima). One candidate: 12 in 6 h (three
    failures, then holds); 32 in 24 h by the outside review's sequence under a stop run since
    ruling O, 33 before it (the test below says which check went). Two publications served
    in turn: 16 in 6 h and 57 in 24 h, not 15 and 49, which are the plain alternation's. The
    held_back and failed alternation: 11 and 31."""
    assert len(_ladder(outcomes, cycle=cycle, horizon=horizon)) == count


def test_the_outside_reviews_sequence_reaches_its_32nd_check_at_23_h_42_min_1_s():
    """The outside review's sequence: three failures, a judged hold at 3,781 s, six failures,
    a hold no decode could judge at 23,761 s, a failure at 24,841 s, then judged holds. It
    made 33 checks in 24 h, the 33rd at 23 h 51 min 1 s, while the bound counted from
    held_back_since: the failure was pulled back to a bound a period after the JUDGED hold,
    25,381 s, one check more. Since ruling O (Claude's sixth pass on PR #165) the bound
    counts from the unjudged hold, to 45,361 s, and the judged hold after the failure ends
    that run, so no check falls at 25,381 s and the 32nd, the last, comes at 23 h 42 min 1 s."""
    review = ["failed"] * 3 + ["held_back"] + ["failed"] * 6
    times = _ladder(
        review + ["held_back_neither", "failed", "held_back"], cycle=False, horizon=86400.0
    )
    assert (times[4], times[11], times[12], times[13]) == (3781.0, 23761.0, 24841.0, 28081.0)
    assert 25381.0 not in times
    assert (len(times), times[31]) == (32, 23 * 3600 + 42 * 60 + 1)


def test_no_check_begins_within_the_first_rungs_shortest_wait_of_the_one_before():
    """Item 5 (b), as the pass asked it: over every sequence of the eight outcomes up to 5
    long, cycled or the last repeated (74,888 runs), no check begins less than the first
    rung's shortest wait, 540 s, after the one before it, the one check at once apart (1 s
    after the timer check, the run's start), so at most 41 checks in any 6 h and 161 in any
    24 h, each reached.

    ON THIS HARNESS'S LATTICE ONLY (the third review round's F3; ruling D): at the
    shortest jitter every rung and the period are multiples of 540 s, and each check ends at
    its own start. The worker does not enforce the 540 s: a bounded hold's promotion, and a
    check pulled back to it, can begin sooner (the test below pins two such cases), so this
    is a figure of the harness, not a guarantee of the code. Ruling D: it stays, as the
    lattice's figure; no floor is added to the worker."""
    runs, shortest_gap, most_6h, most_24h = 0, float("inf"), 0, 0
    for length in range(1, 6):
        for outcomes in itertools.product(_LADDER_OUTCOMES, repeat=length):
            for cycle in (True, False) if length > 1 else (True,):
                times = _ladder(list(outcomes), cycle=cycle, horizon=86400.0)
                runs += 1
                assert times[1] - times[0] == 1, outcomes
                shortest_gap = min([shortest_gap] + [b - a for a, b in zip(times[1:], times[2:])])
                most_6h = max(most_6h, _most_in_any(times, 21600.0))
                most_24h = max(most_24h, _most_in_any(times, 86400.0))
    assert (runs, shortest_gap, most_6h, most_24h) == (74888, 540.0, 41, 161)


def test_the_worker_does_not_enforce_the_540_s_ceiling_off_the_lattice():
    """The third review round's F3, pinned as ruling D has it: the ceiling of item 5 (b)
    is the harness's, not the code's. (1) A hold neither decode can judge, of one content,
    begun at 100 s at the jitter 0.96 (rand 0.3): its rungs land at 676 to 21,412 s, and the
    bounded promotion, a period after the hold began, comes 288 s after the last of them.
    (2) At the shortest jitter, a failed check that ends 5 s before such a hold's bound is
    followed by the bound's check 5 s later. Making 540 s a guarantee would take a floor on
    the spacing of checks in the worker, which ruling D declines: it would delay the
    bounded hold's promotion and the check at once to save one request per hold."""
    record = after_a_timer_check(ended_at=0.0)
    starts, now = [], 100.0
    while not (
        record.held_back_content == "candidate"
        and record.held_unjudged_since is not None
        and now - record.held_unjudged_since >= static_refresh.NJT_PERIOD_S
    ):
        starts.append(round(now))
        static_refresh.finish(
            record,
            "held_back",
            trigger="timer",
            ended_at=now,
            error=static_refresh.TRAINS_NOT_ON_IT,
            content="candidate",
            counts={"trip_updates": None, "live": None, "candidate": None},
            neither_could_judge=True,
            rand=lambda: 0.3,
        )
        now = record.next_check_at
    assert starts == [100, 676, 1828, 4132, 7588, 11044, 14500, 17956, 21412]
    assert (round(now), round(now - starts[-1])) == (21700, 288), "the promotion's check"

    record = after_a_timer_check(ended_at=0.0)
    static_refresh.finish(
        record,
        "held_back",
        trigger="timer",
        ended_at=0.0,
        error=static_refresh.TRAINS_NOT_ON_IT,
        content="candidate",
        counts={"trip_updates": None, "live": None, "candidate": None},
        neither_could_judge=True,
        rand=shortest,
    )
    static_refresh.finish(
        record, "failed", trigger="timer", ended_at=21595.0, error="the reason", rand=shortest
    )
    assert record.next_check_at == 21600.0


def test_promotions_in_turn_pass_q3s_10_and_30_with_nothing_failed_and_no_hold():
    """The third review round's F3, its second half: Q3's 10 in 6 h and 30 in 24 h hold
    where nothing fails, no hold stands and nothing is promoted. A run starting under each
    new generation after each promotion reads 12 and 32 with an unchanged check between,
    and 41 and 161 with none, a publication every nine minutes (the ceiling's own row)."""
    assert len(_ladder(["promoted", "unchanged"], cycle=True, horizon=21600.0)) == 12
    assert len(_ladder(["promoted", "unchanged"], cycle=True, horizon=86400.0)) == 32
    assert len(_ladder(["promoted"], cycle=True, horizon=21600.0)) == 41
    assert len(_ladder(["promoted"], cycle=True, horizon=86400.0)) == 161
    assert len(_ladder(["unchanged"], cycle=True, horizon=86400.0)) == 30


def test_a_run_that_starts_on_the_rungs_or_with_an_ask_pending_asks_nothing_more():
    """One check answers them all (respond_to_evidence; Claude's mutation (a) on PR #165,
    item 9): a run that starts while the archive is on the evidence's rungs leaves the rung
    as the next check and asks for none at once; one that starts while an ask is pending
    leaves that ask, its instant and its trigger as they were."""
    record = after_a_timer_check()
    answer(record, Evidence(behind=behind(T + 100)), trigger="behind", ended_at=T + 130)
    assert (record.on_evidence, record.next_check_at) == (True, T + 130 + 600)
    respond(record, Evidence(behind=behind(T + 100), miss=miss(T + 200)), now=T + 200)
    assert record.evidence_due is None
    assert (record.next_check_at, record.next_trigger) == (T + 130 + 600, "behind")

    record = after_a_timer_check()
    respond(record, Evidence(behind=behind(T + 100)), now=T + 100)
    assert (record.evidence_due, record.evidence_trigger) == (T + 100, "behind")
    respond(record, Evidence(behind=behind(T + 100), stop=stop_run(T + 110)), now=T + 110)
    assert (record.evidence_due, record.evidence_trigger) == (T + 100, "behind")


def test_an_evidence_check_that_promotes_at_a_climbed_rung_leaves_the_ladder_there():
    """A promotion is no timer check (finish; Claude's mutation (b) on PR #165, item 9): an
    evidence check at the third rung that promotes, its own evidence none under the new
    generation, leaves the index where it is, so a run under the new generation waits that
    rung from the promotion's end, 2400 s, not the first's 600."""
    record = after_a_timer_check()
    run = Evidence(behind=behind(T + 100))
    answer(record, run, trigger="behind", ended_at=T + 130)
    answer(record, run, trigger="behind", ended_at=T + 730)
    assert record.evidence_rung == 2
    static_refresh.finish(
        record, "promoted", trigger="behind", ended_at=T + 1930, rand=mid, evidence=NO_EVIDENCE
    )
    assert record.evidence_rung == 2
    respond(record, Evidence(behind=behind(T + 1950)), now=T + 1950)
    assert record.evidence_due == T + 1930 + 2400


async def test_the_rungs_retry_while_the_trains_contradict_and_stop_when_they_agree(live):
    """Run 445's shape, through the worker: the publication unchanged while the trains
    contradict it. A check at the run's start, then 10, 20, 40 and 60 minutes, each from its
    check's end; when a decode finds the trains in step the next check is the timer's, from
    the last check's end (mutation 3)."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    app, held, worker = held_world(live, clock, body=archive(), posts=posts, during_fetch=30)
    clock.advance(1000)
    refuted = report(86, 86, 30)
    decode(app, held, clock.now, witnessed(), refuted)
    rungs = []
    for _ in range(5):
        assert await look(worker, clock) == ("behind", "unchanged")
        end = clock.now
        rungs.append(worker.njt.next_check_at - end)
        clock.now = worker.njt.next_check_at
        decode(app, held, clock.now, witnessed(), refuted)
    assert rungs == [600.0, 1200.0, 2400.0, 3600.0, 3600.0]
    decode(app, held, clock.now, witnessed(), report(86, 86, 0))
    assert app.state.njt_behind_run is None
    assert worker.next_action() == (end + 21600, "timer")
    assert len(posts) == 5


# ---------------------------------------------------------------------------
# B. The bound on downloads (Step 2's condition 7), through the worker
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("due", ["the timer", "a hold's rung"])
async def test_everything_due_in_one_poll_is_one_check(live, due):
    """The timer due (or a hold's rung), and a behind, a MISS and a stop run all starting in
    the one decode: ONE check, one getGTFS POST, labelled by the first run, and next_check_at
    on a rung (the evidence's first, or the hold's second)."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    candidate = archive(renamed_trips())
    served = {"raw": archive()}
    app, held, worker = held_world(
        live, clock, body=lambda: served["raw"], posts=posts, during_fetch=30
    )
    clock.now = worker.njt.next_check_at
    rung = 600.0
    if due == "a hold's rung":
        served["raw"] = candidate
        keep_body(app, TU, clock.now)
        assert await look(worker, clock) == ("timer", "held_back")
        assert worker.njt.next_check_at == clock.now + 600
        clock.now = worker.njt.next_check_at
        keep_body(app, TU, clock.now)
        rung = 1200.0
    del posts[:]
    app.state.njt_rows_generation = held
    app.state.njt_behind_run = behind(clock.now)
    app.state.njt_miss_run = miss(clock.now)
    app.state.njt_stop_run = stop_run(clock.now)

    assert worker.next_action() == (clock.now, "behind")
    outcome = await look(worker, clock)
    end = clock.now
    assert outcome == ("behind", "unchanged" if due == "the timer" else "held_back")
    assert posts == [TOKEN]
    assert worker.next_action() == (end + rung, "behind")


async def test_a_run_that_starts_while_a_check_is_in_flight_starts_no_second_check(live):
    """The worker's own loop. The timer's check is in its download when a decode starts a
    behind run and wakes the worker: that check, read at its end, answers it. One POST, and
    the next check is the first rung from that end."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    in_flight, release = asyncio.Event(), asyncio.Event()

    async def gate():
        in_flight.set()
        await release.wait()

    app, held, worker = held_world(
        live, clock, body=archive(), posts=posts, during_fetch=30, gate=gate
    )
    app.state.njt_rows_generation = held
    clock.now = worker.njt.next_check_at
    ended = checks_ended(worker)
    runner = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(in_flight.wait(), 30)
        app.state.njt_behind_run = behind(clock.now)
        worker.note_njt_decode()
        release.set()
        await asyncio.wait_for(ended.wait(), 30)
        await settle_loop()
        end = clock.now
        assert posts == [TOKEN]
        assert (worker.njt.last_check, worker.njt.last_check_trigger) == ("unchanged", "timer")
        assert worker.njt.next_check_at == end + 600
        assert worker.next_action() == (end + 600, "behind")
    finally:
        await stop(runner)


async def test_a_run_that_starts_during_q25s_settle_starts_no_second_check(live):
    """A check that falls due while a warmup is still in its first attempt waits in Q25's
    settle with a candidate to build; a behind run starting then is answered by that check,
    which ends held back: one POST, and the hold's own first rung next."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    app, held, worker = held_world(
        live, clock, body=archive(renamed_trips()), posts=posts, during_fetch=30
    )
    app.state.njt_rows_generation = held
    hold(app.state, subway_static_status="loading")
    settling, settled = asyncio.Event(), asyncio.Event()

    async def settle(_seconds):
        settling.set()
        await settled.wait()

    worker.io.sleep = settle
    clock.now = worker.njt.next_check_at
    keep_body(app, TU, clock.now)
    ended = checks_ended(worker)
    runner = asyncio.create_task(worker.run())
    try:
        await asyncio.wait_for(settling.wait(), 30)
        assert posts == [TOKEN]
        app.state.njt_behind_run = behind(clock.now)
        worker.note_njt_decode()
        hold(app.state, subway_static_status="ready")
        settled.set()
        await asyncio.wait_for(ended.wait(), 30)
        await settle_loop()
        end = clock.now
        assert posts == [TOKEN]
        assert (worker.njt.last_check, worker.njt.last_check_trigger) == ("held_back", "timer")
        assert worker.next_action() == (end + 600, "timer")
    finally:
        await stop(runner)


async def test_a_run_during_a_mint_hold_with_no_token_waits_for_one_then_is_one_check(live):
    """No token to borrow (a mint hold the pollers wait out): the check is deferred, waiting
    for a decode. Runs starting then start nothing while there is nothing to borrow; once a
    token is, the deferred check runs again, by its own trigger, and is the one check."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    token: dict = {"value": None}
    app, held, worker = held_world(live, clock, body=archive(), posts=posts, during_fetch=30)
    worker.io.borrow = lambda: token["value"]
    clock.now = worker.njt.next_check_at
    assert await look(worker, clock) == ("timer", "deferred")
    assert (worker.njt.waiting, worker.njt.next_check_at) == ("decode", None)
    clock.advance(20)
    app.state.njt_rows_generation = held
    app.state.njt_behind_run = behind(clock.now)
    assert worker.next_action() is None
    clock.advance(20)
    app.state.njt_stop_run = stop_run(clock.now)
    assert worker.next_action() is None
    assert posts == []
    token["value"] = njt_auth.BorrowedToken("tok-2", 2)
    assert worker.next_action() == (clock.now, "timer")
    assert await look(worker, clock) == ("timer", "unchanged")
    end = clock.now
    assert posts == [njt_auth.BorrowedToken("tok-2", 2)]
    assert worker.next_action() == (end + 600, "behind")


async def test_a_usage_limit_refusal_takes_no_rung_and_no_run_starts_a_check_before_the_timer(
    live,
):
    """Q2: getGTFS's usage limit while a behind run is open is `failed`, its next check the
    timer from its end and no rung; a MISS run starting before that timer starts nothing.
    At the timer the check runs, and with the runs still open the rungs begin."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    served: dict = {"raw": njt_auth.NjtUsageLimitError(njt_auth.GTFS_USAGE_LIMIT_MESSAGE)}
    app, held, worker = held_world(
        live, clock, body=lambda: served["raw"], posts=posts, during_fetch=30
    )
    clock.advance(700)
    app.state.njt_rows_generation = held
    app.state.njt_behind_run = behind(clock.now)
    assert await look(worker, clock) == ("behind", "failed")
    end = clock.now
    record = worker.njt
    assert record.last_refresh_error == "NJ Transit getGTFS usage limit reached"
    assert (record.next_check_at, record.next_trigger) == (end + 21600, "timer")
    clock.advance(60)
    app.state.njt_miss_run = miss(clock.now)
    assert worker.next_action() == (end + 21600, "timer")
    clock.now = end + 21600 - 1
    assert await look(worker, clock) is None
    assert posts == [TOKEN]
    clock.now = end + 21600
    served["raw"] = archive()
    assert await look(worker, clock) == ("timer", "unchanged")
    assert worker.next_action() == (clock.now + 600, "behind")
    assert len(posts) == 2


@pytest.mark.parametrize("crossing_name", ["band", "past"])
async def test_a_usage_limit_wait_defers_a_validity_crossing_to_its_end(live, crossing_name):
    """Claude's third pass on PR #165, item 3 (Q2), at both crossings of a schedule ending
    2027-05-01 (2027-04-02 and 2027-05-02, New York midnight): a stop check refused for the
    usage limit 60 s before the crossing waits a whole period, and the crossing starts no
    check of its own during the wait (it used to start one at the crossing, a second POST
    60 s after the refusal). The check at the wait's end answers the crossing, labelled
    `validity`, and no second follows it."""
    crossing = static_refresh.validity_crossings("20270501")[crossing_name]
    clock = Clock(crossing - 2000)
    posts: list = []
    served: dict = {"raw": njt_auth.NjtUsageLimitError(njt_auth.GTFS_USAGE_LIMIT_MESSAGE)}
    app, held, worker = held_world(live, clock, body=lambda: served["raw"], posts=posts)
    clock.now = crossing - 60
    app.state.njt_rows_generation = held
    app.state.njt_stop_run = njt_feed.StopRun(clock.now, clock.now)
    assert await look(worker, clock) == ("stop", "failed")
    end = clock.now
    assert worker.njt.next_check_at == end + PERIOD
    # A crossing still to come inside the wait labels the wait's end already (the fourth
    # review round's F10: only the due half was asserted).
    assert worker.next_action() == (end + PERIOD, "validity"), "the crossing to come"
    clock.now = crossing
    assert worker.next_action() == (end + PERIOD, "validity"), "the crossing waits for the wait"
    assert await look(worker, clock) is None
    clock.now = crossing + 3600
    assert await look(worker, clock) is None
    assert posts == [TOKEN], "one POST until the refusal plus a period"
    clock.now = end + PERIOD
    app.state.njt_stop_run = None
    served["raw"] = archive()
    assert await look(worker, clock) == ("validity", "unchanged")
    assert (held.identity.content, crossing_name) in worker.njt.validity_fired
    assert worker.next_action() == (end + 2 * PERIOD, "timer"), "no second check after it"
    assert len(posts) == 2


def _scheduled(live, first: float, outcomes, *, horizon: float, download_s: float = 1.0, runs=None):
    """The instants checks begin at, as the worker's own scheduler (RefreshWorker.next_action)
    puts them, from a cold start a period before `first`, at the shortest jitter, each check
    taking `download_s` and ending as `outcomes` gives in turn (the last repeated), with no
    download and no build: next_action and finish alone, the validity crossing marked
    answered by RefreshWorker.check's own rule (answer_crossings). A stop run opens 2 s
    after the first check and holds throughout, unless `runs` says otherwise: (seconds after
    the first check, the run open from then on, or None for none) in order, the scheduler
    asked again at each change as the trains poll's decode would wake it. Each outcome is
    (outcome, content)."""
    clock = Clock(first - PERIOD)
    app = world(live)
    held = static_refresh.assign_njt(app, live, now=clock.now)
    app.state.njt_rows_generation = held
    io = static_refresh.RefreshIO(clock=clock, borrow=lambda: TOKEN, rand=shortest)
    worker = static_refresh.RefreshWorker(app, io)
    worker.cold_start_promoted(held, None)
    starts: list[float] = []
    pending = list(runs or [])
    n = -1
    for _ in range(10_000):
        if runs is None and starts and getattr(app.state, "njt_stop_run", None) is None:
            clock.now = starts[0] + 2
            app.state.njt_stop_run = njt_feed.StopRun(clock.now, clock.now)
        while pending and first + pending[0][0] <= clock.now:
            at, is_open = pending.pop(0)
            app.state.njt_stop_run = njt_feed.StopRun(first + at, first + at) if is_open else None
        action = worker.next_action()
        assert action is not None
        when, trigger = action
        if pending and first + pending[0][0] < max(clock.now, when):
            clock.now = first + pending[0][0]
            continue
        clock.now = max(clock.now, when)
        if clock.now >= first + horizon:
            return starts
        starts.append(clock.now)
        if trigger == "validity":
            static_refresh.answer_crossings(worker.njt, held, clock.now)
        n += 1
        outcome, content = outcomes[min(n, len(outcomes) - 1)]
        clock.advance(download_s)
        static_refresh.finish(
            worker.njt,
            outcome,
            trigger=trigger,
            ended_at=clock.now,
            error=None if outcome == "unchanged" else static_refresh.TRAINS_NOT_ON_IT,
            content=content,
            counts={"trip_updates": None, "live": None, "candidate": None},
            rand=shortest,
            evidence=static_refresh.read_evidence(app.state),
        )
    raise AssertionError("the horizon was not reached")


def _two_publications_held_in_turn() -> list[tuple[str, str | None]]:
    """An unchanged timer check, an unchanged stop check, then holds of two publications in
    turn (B, C, B, ...), each a new candidate whose hold begins at the first rung."""
    holds = [("held_back", "B" if k % 2 == 0 else "C") for k in range(400)]
    return [("unchanged", None), ("unchanged", None), *holds]


def test_a_validity_crossings_check_begins_58_s_after_the_check_before_it(live):
    """Claude's third pass on PR #165, item 4 (b), the mechanism (ruling D: the worker
    enforces no spacing between checks): an unchanged timer check at 23:59, a stop run's check
    at once 2 s later, and the crossing's check at New York midnight, 58 s after the stop
    check, as next_action schedules them."""
    first = static_refresh.validity_crossings("20270501")["past"] - 60
    starts = _scheduled(live, first, _two_publications_held_in_turn(), horizon=700.0)
    assert [round(at - first) for at in starts] == [0, 2, 60, 601]


@pytest.mark.parametrize(
    "offset,runs,counts",
    [
        pytest.param(86400, [(2, True)], (10, 30), id="no-crossing-in-the-day"),
        pytest.param(-10800, [(2, True)], (11, 31), id="a-crossing-at-3-h-the-run-held"),
        pytest.param(
            -60,
            [(2, True), (59, False), (62, True)],
            (12, 32),
            id="the-run-ends-before-the-crossing-and-opens-after",
        ),
    ],
)
def test_nothing_failed_no_hold_nothing_promoted_beside_a_validity_crossing(
    live, offset, runs, counts
):
    """The fourth review round's F4 (ruling D: every figure a tested sequence's count): with
    every check unchanged, Q3's 10 and 30 hold where no validity crossing falls in the window.
    A crossing three hours in, the run held throughout, adds its own check: 11 and 31. A run
    that ends a second before the crossing and opens again two seconds after it adds two:
    the crossing's check ends with no run open, which returns the evidence's ladder to its
    first rung, so the new run's start is a check at once again (12 and 32)."""
    crossings = static_refresh.validity_crossings("20270501")
    # A day past the band crossing, the past crossing a month away: no crossing in the day.
    first = crossings["band"] + 86400 if offset == 86400 else crossings["past"] + offset
    unchanged = [("unchanged", None)]
    six_h = _scheduled(live, first, unchanged, horizon=21600.0, runs=runs)
    day = _scheduled(live, first, unchanged, horizon=86400.0, runs=runs)
    assert (len(six_h), len(day)) == counts


def test_the_outside_reviews_stress_case_through_the_scheduler(live):
    """Item 4 (b), the stress case itself, replayed through next_action and finish with
    one-second checks and no download (a few milliseconds): the timer check at 23:59, the
    stop check 2 s later, the validity check at midnight, then two rejected archives held
    back in turn at the shortest wait. 42 checks in the first 6 h and 162 in 24 h, the
    162nd at 23 h 54 min 39 s: the outside review's count, observed, and no maximum."""
    first = static_refresh.validity_crossings("20270501")["past"] - 60
    six_h = _scheduled(live, first, _two_publications_held_in_turn(), horizon=21600.0)
    day = _scheduled(live, first, _two_publications_held_in_turn(), horizon=86400.0)
    assert (len(six_h), len(day)) == (42, 162)
    assert round(day[-1] - first) == 23 * 3600 + 54 * 60 + 39


def test_production_writes_the_workers_check_lines():
    """The seventh review round's F1: the README's runbook reads the checks before the last in
    the worker's log (its (e)), one INFO line a check, and main opts the worker's logger into
    INFO as it does feeds and static_data; at root's WARNING production wrote none."""
    import main  # noqa: F401 - main sets the levels when it is imported

    assert logging.getLogger("static_refresh").level == logging.INFO


def test_neither_can_judge_says_where_the_bound_counts_from():
    """The seventh review round's F7: the docstring next to the rule states ruling O's bound,
    not the one it replaced."""
    doc = " ".join(njt_feed.neither_can_judge.__doc__.split())
    assert "the candidate's first hold in an unbroken run of holds no decode could judge" in doc
    assert "A hold the interlock judged ends that run and has no bound." in doc


def test_the_failures_arm_counts_refusals_as_it_counts_failures(live):
    """The fifth review round's F1, kept as a fact about refresh_failing's failures arm
    (ruling L, Claude's fifth pass on PR #165): finish counts a refusal as it counts a
    failure (Q4: "three refused or failed in a row"), so two refusals of a publication only
    the refresh's own gates refuse, then one transient failure, name failures and read as a
    failing refresh. The runbook asks the reader to see which the last checks were."""
    record = after_a_timer_check(ended_at=T)
    for k, outcome in enumerate(("refused", "refused", "failed"), start=1):
        static_refresh.finish(
            record,
            outcome,
            trigger="timer",
            ended_at=T + 100 * k,
            error="x",
            content="X" if outcome == "refused" else None,
            rand=mid,
        )
    assert (record.consecutive_failures, record.last_check) == (3, "failed")
    assert static_refresh.refresh_failing_arms(record, live, now=T + 360) == ("failures",)


async def test_a_working_worker_keeps_out_what_a_cold_start_would_load(live, monkeypatch, tmp_path):
    """Claude's third pass on PR #165, item 1, the outside review's P1, through the real
    worker: a publisher serving A and B in turn. The monitor's run downloads A at D and FAILs
    naming A; the worker's checks at D - 11 min, D - 1 min and D + 19 min are each served B,
    which its interlock holds back (the trains are not on it). static_archives.njt as served
    after each: the hold on record from the first, held_back_since staying the first hold's
    while last_checked_at and last_good_at move to the last, held_back_content B, never A.
    The second pass's four clauses all let that FAIL stand (no promotion after D, the code
    still named, a hold of another content than the FAIL names, begun before D); and a cold
    start at that moment loads B, what NJ Transit serves then, the very publication the
    working worker keeps out. The demonstration under the runbook's 1 (b) (ruling L, Ben's
    decision, Claude's fifth pass): while the refresh is working its next check is the cure,
    and a cold start has no interlock and loads whatever NJ Transit serves at that moment."""
    a_raw, b_raw = archive(retitled()), archive(renamed_trips())
    a_content = static_shared.archive_content_digest(a_raw)
    b_content = static_shared.archive_content_digest(b_raw)
    assert a_content != b_content
    download = TU_NOW + 3600
    clock = Clock(download - 2000)
    app, held, worker = held_world(live, clock, body=b_raw)
    first_end = None
    for minutes in (-11, -1, 19):
        clock.now = download + minutes * 60
        keep_body(app, TU, clock.now)
        assert await worker.check("timer") == "held_back"
        first_end = first_end if first_end is not None else clock.now
        served = worker.njt.published()
        assert (served["last_check"], served["held_back_content"]) == ("held_back", b_content)
        assert (served["held_back_since"], served["last_checked_at"]) == (first_end, clock.now)
        assert served["last_good_at"] == clock.now
        assert served["last_refresh_error"] == static_refresh.TRAINS_NOT_ON_IT
    assert app.state.static["njt"] is held, "the worker kept B out"
    assert worker.njt.published()["held_back_since"] == download - 660

    monkeypatch.setenv(njt_auth.USERNAME_VAR, "rider")
    monkeypatch.setenv(njt_auth.PASSWORD_VAR, "secret")
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    monkeypatch.setattr(njt_static, "NJT_STATIC_ZIP", tmp_path / "cold.zip")

    async def publisher_now(url, form, timeout_s):
        if url.endswith("getToken"):
            return 200, b'{"UserToken":"t1"}'
        return 200, b_raw

    monkeypatch.setattr(njt_auth, "_httpx_post", publisher_now)
    cold = await njt_static.load_njt_static(now=clock.now)
    assert cold is not None and cold.identity.content == b_content, "a cold start loads B"


# ---------------------------------------------------------------------------
# C. Mutations 8, 9 and 11, the runs moved by feeds.njt, the checks by the worker
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("ends", ["miss", "behind"])
async def test_the_rungs_continue_while_any_one_run_holds(live, ends):
    """MUTATION 8, on 2026-11-22's shape: 42 of 50 joined trips refuted and 8 missed. One
    run then ends at a decode that can judge (the misses thinned to none while the trains
    are still refuted, or the trains in step while 8 still miss), the other holds: the
    first rung stands, and the check at it takes the second."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    app, held, worker = held_world(live, clock, body=archive(), posts=posts, during_fetch=30)
    clock.advance(1000)
    shape, refuted = witnessed(running=50, missed=8), report(42, 42, 42)
    decode(app, held, clock.now, shape, refuted)
    assert worker.next_action() == (clock.now, "behind")
    assert await look(worker, clock) == ("behind", "unchanged")
    first_end = clock.now
    if ends == "miss":
        after = (witnessed(running=50, missed=0), refuted)
    else:
        after = (shape, report(42, 42, 0))
    clock.advance(20)
    decode(app, held, clock.now, *after)
    still = {"miss": app.state.njt_miss_run, "behind": app.state.njt_behind_run}
    assert still.pop(ends) is None and None not in still.values(), "one ended, one holds"
    assert worker.next_action()[0] == first_end + 600, "still on the first rung"
    clock.now = first_end + 600
    decode(app, held, clock.now, *after)
    assert (await look(worker, clock))[1] == "unchanged"
    assert worker.njt.next_check_at == clock.now + 1200, "the second rung: the rungs go on"
    assert len(posts) == 2


@pytest.mark.parametrize("first", ["unchanged", "held_back"])
async def test_a_miss_count_moving_about_its_trigger_is_one_run_and_one_check(live, first):
    """MUTATION 9. Misses 2, 3, 2, 3 across decodes of four checked trips, none of which can
    end a run: one MISS run, from the first 3, and one check, whether that check put the
    archive on the evidence's rungs or on a hold's."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    raw = archive() if first == "unchanged" else archive(renamed_trips())
    app, held, worker = held_world(live, clock, body=raw, posts=posts, during_fetch=30)
    clock.advance(1000)
    start = clock.now
    checks = []
    for missed in (2, 3, 2, 3):
        clock.advance(20)
        keep_body(app, TU, clock.now)
        decode(app, held, clock.now, witnessed(running=10, missed=missed), report(4, 4))
        done = await look(worker, clock)
        if done is not None:
            checks.append(done)
    assert checks == [("miss", first)]
    assert posts == [TOKEN]
    assert app.state.njt_miss_run.since == start + 40
    assert worker.next_action() == (start + 40 + 30 + 600, "miss")


@pytest.mark.parametrize("first", ["unchanged", "held_back"])
async def test_a_stop_count_moving_about_its_trigger_is_one_run_and_one_check(live, first):
    """MUTATION 11. Trips at an absent stop id 4, 5, 4, 5 in decodes that measured no pair,
    so none can end a stop run: one stop run, from the first 5, and one check."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    raw = archive() if first == "unchanged" else archive(renamed_trips())
    app, held, worker = held_world(live, clock, body=raw, posts=posts, during_fetch=30)
    clock.advance(1000)
    start = clock.now
    checks = []
    for absent in (4, 5, 4, 5):
        clock.advance(20)
        keep_body(app, TU, clock.now)
        decode(app, held, clock.now, witnessed(absent_stop_trips=absent), report(86, 86))
        done = await look(worker, clock)
        if done is not None:
            checks.append(done)
    assert checks == [("stop", first)]
    assert posts == [TOKEN]
    # From the first 5 to the last, the check's 30 s download between them.
    assert app.state.njt_stop_run == njt_feed.StopRun(since=start + 40, latest=start + 110)
    assert worker.next_action() == (start + 40 + 30 + 600, "stop")


# ---------------------------------------------------------------------------
# D. static-refresh-failing (Q4, Q18)
# ---------------------------------------------------------------------------

# The arrivals indexes /healthz's observations-qualified rule reads, empty for these probes.
_ARRIVALS_INDEXES = (
    "subway_arrivals_by_system",
    "railroad_arrivals",
    "path_arrivals",
    "ferry_arrivals",
    "njt_arrivals",
)


def serve_healthz(monkeypatch, generation, worker, clock: Clock) -> None:
    """The real app's /healthz over a state holding `generation` and `worker`, one fresh feed,
    and nothing else degraded, read on `clock`: a token cache of its own, so no other test's
    mint holds reach the age arm."""
    state = app_module.app.state
    monkeypatch.setattr(status_routes, "time", types.SimpleNamespace(time=clock))
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    monkeypatch.setattr(bus_static, "_status", "ready")
    values = {
        "feed_cache": {
            "buses": {"data": [1], "fetched_at": None, "feed_timestamp": None, "error": None}
        },
        "static": {"njt": generation},
        "static_refresh": worker,
        "njt_rows_generation": None,
        "njt_behind_run": None,
        "njt_miss_run": None,
        "njt_stop_run": None,
        "subway_static_status": "loading",
        "subway_feed_health": None,
        "subway_unmapped_routes": {},
        **{index: {} for index in _ARRIVALS_INDEXES},
    }
    for name, value in values.items():
        monkeypatch.setattr(state, name, value, raising=False)


async def healthz(clock: Clock) -> tuple[int, dict]:
    """GET /healthz at clock.now, the one feed polled just now."""
    app_module.app.state.feed_cache["buses"].update(
        fetched_at=clock.now, feed_timestamp=clock.now - 5
    )
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://healthz") as client:
        response = await client.get("/healthz")
    return response.status_code, response.json()


async def test_three_refused_candidates_raise_failures_at_the_third_and_healthz_answers_200(
    live, monkeypatch
):
    """Q4, and MUTATION 6's companion: three successive candidates the gate refuses, on the
    rungs a behind run keeps the archive on, raise the code at the third and not the second,
    and /healthz answers 200 throughout, the code among `degraded` and never a reason."""
    clock = Clock(TU_NOW + 60)
    app, held, worker = held_world(live, clock)
    serve_healthz(monkeypatch, held, worker, clock)
    assert await healthz(clock) == (200, {"status": "pass", "degraded": []})
    clock.advance(1000)
    app.state.njt_rows_generation = held
    app.state.njt_behind_run = behind(clock.now)
    seen = []
    for prefix in ("A", "B", "C"):
        worker.io = io_for(clock, body=refused_candidate(prefix), during_fetch=30)
        clock.now = max(clock.now, worker.next_action()[0])
        assert await look(worker, clock) == ("behind", "refused")
        seen.append(
            (
                worker.njt.consecutive_failures,
                arms(worker.njt, held, clock.now),
                await healthz(clock),
            )
        )
    healthy = (200, {"status": "pass", "degraded": []})
    assert seen == [
        (1, (), healthy),
        (2, (), healthy),
        (3, ("failures",), (200, {"status": "pass", "degraded": ["static-refresh-failing"]})),
    ]


async def test_a_candidate_held_back_past_three_periods_raises_no_arm(live):
    """MUTATION 12 (the second ruling): a held-back check is a good check. After one failed
    check, a candidate held back at every check for more than three timer periods: the
    failures reset by the first hold, held_back_since the first hold's time throughout, and
    no arm raised at any check or the instant before it."""
    clock = Clock(TU_NOW + 60)
    app, held, worker = held_world(live, clock)
    clock.now = worker.njt.next_check_at
    worker.io = io_for(
        clock, body=njt_auth.NjtUpstreamError("NJ Transit returned HTTP 503"), during_fetch=30
    )
    assert await look(worker, clock) == ("timer", "failed")
    assert worker.njt.consecutive_failures == 1
    worker.io = io_for(clock, body=archive(renamed_trips()), during_fetch=30)
    first_hold = None
    holds = 0
    while first_hold is None or clock.now - first_hold <= THREE_PERIODS:
        clock.now = worker.njt.next_check_at
        assert arms(worker.njt, held, clock.now) == ()
        keep_body(app, TU, clock.now)
        assert await look(worker, clock) == ("timer", "held_back")
        holds += 1
        first_hold = first_hold or clock.now
        assert (worker.njt.consecutive_failures, worker.njt.held_back_since) == (0, first_hold)
        assert arms(worker.njt, held, clock.now) == ()
    assert holds == 21  # 630, 1230 and 2430 s apart, then 3630 each, past 64800 s


def test_the_age_arm_is_raised_one_second_past_three_periods_and_not_at_them(live):
    """Strictly older than three timer periods, 64800 s at Q2's 6 h."""
    record = after_a_timer_check()
    assert arms(record, live, T + 64800) == ()
    assert arms(record, live, T + 64801) == ("age",)


def test_the_time_under_a_mint_hold_is_left_out_of_the_age_arm_once(live):
    """Q4 and Q18: only time under a hold that njt-mint-allowance or njt-mint-quota names is
    left out, clipped to [last good check, now], and overlapping spans counted once."""
    record = after_a_timer_check()
    cases = [
        (((T + 1000, T + 8200),), 7200),  # two hours, wholly inside
        (((T - 3600, T + 3600),), 3600),  # begun before the good check: from it
        (((T + 1000, T + 5000), (T + 3000, T + 8000)), 7000),  # overlapping, once
        (((T - 9000, T - 1000), (T + 90000, T + 99000)), 0),  # before it, and after now
    ]
    for holds, left_out in cases:
        assert arms(record, live, T + 64800 + left_out, holds) == (), holds
        assert arms(record, live, T + 64801 + left_out, holds) == ("age",), holds


def test_a_span_nested_inside_a_longer_one_is_counted_once_with_the_longer():
    """Claude's mutation (c) on PR #165, item 9: an allowance hold inside a quota hold's
    span leaves the longer span's end where it was; the nested one adds nothing."""
    spans = [(T, T + 3600), (T + 600, T + 1200)]
    assert static_refresh.time_under_mint_holds(spans, T - 100, T + 7200) == 3600
    assert static_refresh.time_under_mint_holds(spans, T + 900, T + 7200) == 2700


def test_the_seventeenth_daily_hold_forgets_the_first_and_its_time_counts_again(live):
    """Item 6 on PR #165, accepted as built: a TokenCache keeps the newest
    MINT_HOLD_SPANS_KEPT, 16, holds. Sixteen whole days under a hold each, from the last good
    check, raise no age arm; at the seventeenth the first day is forgotten, so its 86,400 s
    count, past the arm's 64,800, and the arm is raised. The day's spans are recorded through
    the cache's own bookkeeping, as its quota and allowance branches record them."""
    assert njt_auth.MINT_HOLD_SPANS_KEPT == 16
    wall = [T]
    cache = njt_auth.TokenCache(clock=MonoClock(), wall_clock=lambda: wall[0])
    record = after_a_timer_check(ended_at=T)
    for day in range(16):
        wall[0] = T + day * 86400
        cache._record_mint_hold(86400.0)
    assert cache.mint_hold_spans()[0] == (T, T + 86400)
    assert arms(record, live, T + 16 * 86400, cache.mint_hold_spans()) == ()
    wall[0] = T + 16 * 86400
    cache._record_mint_hold(86400.0)
    assert len(cache.mint_hold_spans()) == 16
    assert cache.mint_hold_spans()[0] == (T + 86400, T + 2 * 86400)
    assert arms(record, live, T + 17 * 86400, cache.mint_hold_spans()) == ("age",)


@pytest.mark.parametrize("hold", ["allowance", "quota"])
async def test_a_hold_begun_at_23_00_eastern_is_left_out_to_the_next_midnight_and_a_minute(
    live, hold
):
    """The token cache records each hold /healthz names on the wall clock it was injected
    with; one begun at 23:00 Eastern runs to the next Eastern midnight plus the 60 s margin,
    and the age arm leaves exactly that span out."""
    wall = datetime(2026, 12, 9, 23, 0, tzinfo=NYC_TZ).timestamp()
    cache = njt_auth.TokenCache(
        clock=MonoClock(), wall_clock=lambda: wall, daily_allowance=0 if hold == "allowance" else 4
    )

    async def mint():
        if hold == "allowance":
            raise AssertionError("no getToken POST once the allowance is spent")
        raise njt_auth.NjtMintQuotaError("NJ Transit refused the mint: daily quota")

    with pytest.raises(njt_auth.NjtAuthError):
        await cache.get(mint)
    end = datetime(2026, 12, 10, 0, 1, tzinfo=NYC_TZ).timestamp()
    assert cache.mint_hold_spans() == ((wall, end),)
    assert end - wall == 3660
    record = after_a_timer_check(ended_at=wall - 3600)
    now = wall - 3600 + 64800 + 3660
    assert arms(record, live, now, cache.mint_hold_spans()) == ()
    assert arms(record, live, now + 1, cache.mint_hold_spans()) == ("age",)


async def test_a_getgtfs_refusing_every_new_token_raises_age_at_three_periods_outside_a_hold(live):
    """Q18's backstop: each token getGTFS refuses is posted once and the check deferred for
    a token of another mint; deferred time outside a hold counts, so the age arm is raised
    one second past three periods from the last good check. Inside an allowance hold the
    deferral raises nothing, and time after the hold counts again."""
    clock = Clock(TU_NOW + 60)
    start = clock.now
    posts: list = []
    tokens = {"value": TOKEN}
    refused = njt_auth.NjtTokenRefused("NJ Transit refused the borrowed token (HTTP 500)")
    app, held, worker = held_world(live, clock, body=refused, posts=posts)
    worker.io.borrow = lambda: tokens["value"]
    clock.now = worker.njt.next_check_at
    assert await look(worker, clock) == ("timer", "deferred")
    for mint in (2, 3):
        clock.advance(3 * 3600)
        assert await look(worker, clock) is None, "the refused token is not posted again"
        tokens["value"] = njt_auth.BorrowedToken(f"tok-{mint}", mint)
        assert await look(worker, clock) == ("timer", "deferred")
    assert [token.token for token in posts] == ["tok-1", "tok-2", "tok-3"]
    assert (worker.njt.last_check, worker.njt.next_check_at) == ("deferred", None)

    assert arms(worker.njt, held, start + 64800) == ()
    assert arms(worker.njt, held, start + 64801) == ("age",)
    allowance = ((start + PERIOD, start + PERIOD + 86400),)
    assert arms(worker.njt, held, start + 64801, allowance) == ()
    assert arms(worker.njt, held, start + 64800 + 86400, allowance) == ()
    assert arms(worker.njt, held, start + 64801 + 86400, allowance) == ("age",)


def test_expired_is_raised_from_the_midnight_after_the_last_service_day(live):
    assert live.identity.service_through == "20270501"
    past = datetime(2027, 5, 2, tzinfo=NYC_TZ).timestamp()
    record = after_a_timer_check(ended_at=past - 100)
    assert arms(record, live, past - 1) == ()
    assert arms(record, live, past) == ("expired",)


def test_no_arm_before_the_archives_first_check(live):
    """A process that has checked nothing, or holds nothing, has no refresh to fail."""
    never = static_refresh.ArchiveRefresh(consecutive_failures=99)
    far = datetime(2028, 1, 1, tzinfo=NYC_TZ).timestamp()
    assert arms(never, live, far) == ()
    assert arms(None, live, far) == ()
    record = after_a_timer_check()
    record.consecutive_failures = 3
    assert arms(record, None, far) == ()
    assert status_routes._static_refresh_failing(types.SimpleNamespace(), far) == ()


# ---------------------------------------------------------------------------
# E. The interlock, judged by Q9's count (Q21, 6.2)
# ---------------------------------------------------------------------------


async def test_the_interlock_holds_back_by_q9s_count_and_publishes_it(live):
    """The capture's trains join the live generation in step and miss none; a candidate whose
    trip ids they do not carry misses all 86 that are not ADDED: held back, each decode's
    entry with its `missed`."""
    app = world(live)
    keep_body(app, TU, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    clock = Clock(TU_NOW + 60)
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(clock, body=archive(renamed_trips()))
    )
    assert outcome == "held_back"
    assert app.state.static["njt"] is live
    assert record.last_refresh_error == "the trains are not on this publication yet"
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
            "joined": 0,
            "checked": 0,
            "number_mismatches": 0,
            "missed": 86,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        },
    }


def three_trip_ids_changed() -> tuple[bytes, dict[str, str]]:
    """The committed capture with three of its joined trains carrying trip ids the fixture
    publication lacks, each its own with "X" appended (Claude's reproduction on PR #165, item
    1): under the live generation they are three misses that are not ADDED. The body, and the
    ids changed, old to new."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(TU)
    trips = {line.split(",")[0] for line in (GTFS / "trips.txt").read_text().splitlines()[1:]}
    changed: dict[str, str] = {}
    for entity in feed.entity:
        trip = entity.trip_update.trip
        if len(changed) < 3 and trip.schedule_relationship == 0 and trip.trip_id in trips:
            changed[trip.trip_id] = trip.trip_id + "X"
            trip.trip_id = changed[trip.trip_id]
    return feed.SerializeToString(), changed


def with_trip_ids(renamed: dict[str, str]) -> dict[str, bytes]:
    """The fixture publication with the trip ids in `renamed` replaced, in trips.txt and
    stop_times.txt alike: one that carries the ids the trains now do."""
    parts = members()
    for name in ("trips.txt", "stop_times.txt"):
        lines = parts[name].decode("utf-8").split("\r\n")
        out = [lines[0]]
        for line in lines[1:]:
            cells = line.split(",")
            if line and cells[0] in renamed:
                cells[0] = renamed[cells[0]]
            out.append(",".join(cells))
        parts[name] = "\r\n".join(out).encode("utf-8")
    return parts


async def test_a_candidate_far_worse_than_a_live_generation_that_misses_three_is_held(live):
    """Claude's reproduction (item 1): the live generation misses 3 of the trains, a
    candidate misses all 86 that are not ADDED. Held back: the live decode's own misses are
    the baseline, not a reason to stop judging (df2ec8b promoted it; Step 1 held it)."""
    body, _ = three_trip_ids_changed()
    app = world(live)
    keep_body(app, body, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(Clock(TU_NOW + 60), body=archive(renamed_trips()))
    )
    assert outcome == "held_back"
    assert app.state.static["njt"] is live
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            "joined": 83,
            "checked": 83,
            "number_mismatches": 0,
            "missed": 3,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        },
        "candidate": {
            "joined": 0,
            "checked": 0,
            "number_mismatches": 0,
            "missed": 86,
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        },
    }


async def test_a_candidate_that_carries_the_three_ids_the_live_one_misses_is_promoted(live):
    """The same trains, and a candidate that carries the three ids the live generation lacks:
    it misses none, fewer than the live decode's 3. Promoted."""
    body, changed = three_trip_ids_changed()
    app = world(live)
    keep_body(app, body, TU_NOW)
    record = static_refresh.ArchiveRefresh()
    outcome = await static_refresh.check_njt(
        app, record, "timer", io_for(Clock(TU_NOW + 60), body=archive(with_trip_ids(changed)))
    )
    assert outcome == "promoted"
    assert app.state.static["njt"] is not live
    assert record.interlock_counts == {
        "trip_updates": 112,
        "live": {
            "joined": 83,
            "checked": 83,
            "number_mismatches": 0,
            "missed": 3,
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
            "absent_stop_trips": 0,
            "absent_stop_calls": 0,
            "measured_pairs": 1130,
            "fast_pairs": 8,
            "stop_past": False,
        },
    }


def _missing(missed: int) -> njt_feed.WitnessCounts:
    """A decode's witness read that misses `missed` trains and whose stop witness is quiet."""
    return witnessed(missed=missed)


# A stop witness past its threshold on its own (Q8's absent-stop arm, 5 trips), the shape of
# the fifth outside review's Hoboken: 36 trips calling at a stop id the schedule lacks.
ONE_STOP_SHORT = witnessed(absent_stop_trips=36)

# A stop witness past its threshold by its other arm, Q8's share: 5 of 20 measured pairs
# faster than a train runs, at no absent stop id (the 2026-11-03 shape, stop ids reassigned
# to other places). The sixth review round's F4: no case of the rule's tables read this arm.
# Since ruling N the rule reads calls at absent stop ids alone, so a witness past by the share
# holds nothing back, and the monitor alone reads it (its own addition, ruling N (c)).
SHARE_PAST = njt_feed.WitnessCounts(
    running=90,
    added=0,
    missed=0,
    absent_stop_trips=0,
    absent_stop_calls=0,
    measured_pairs=20,
    fast_pairs=5,
)
# A quarter fast on four pairs: under Q8's floor of five, so not past.
SHARE_UNDER_FLOOR = njt_feed.WitnessCounts(
    running=90,
    added=0,
    missed=0,
    absent_stop_trips=0,
    absent_stop_calls=0,
    measured_pairs=16,
    fast_pairs=4,
)


def test_holds_candidate_back_compares_the_two_decodes_misses():
    """Item 1's rule: the live side is Step 1's (can judge, not behind); the candidate is held
    when it is behind or misses at least MISS_RUN_MIN more that are not ADDED."""

    def holds(live, candidate, live_missed, candidate_missed):
        return njt_feed.holds_candidate_back(
            live, candidate, _missing(live_missed), _missing(candidate_missed)
        )

    in_step = report(86, 86)
    assert holds(in_step, report(0, 0), 3, 86), "the reproduction: 83 more misses"
    assert not holds(in_step, in_step, 3, 0), "live 3, candidate 0: promoted"
    assert not holds(in_step, in_step, 5, 7), "live 5, candidate 7: 2 more, under the margin"
    assert holds(in_step, in_step, 5, 8), "live 5, candidate 8: 3 more, the margin"
    assert holds(in_step, in_step, 0, 3), "live 0, candidate 3"
    assert not holds(in_step, in_step, 0, 2)
    assert holds(in_step, report(86, 86, 22), 0, 0), "the candidate's decode behind"
    assert holds(in_step, report(86, 86, 22), 5, 0), "behind holds whatever the misses"
    assert not holds(in_step, report(0, 0), 0, 0), "joining none with no miss holds nothing"
    assert not holds(report(86, 86, 22), report(0, 0), 0, 86), "the live decode behind"
    assert not holds(report(0, 0), report(86, 86), 86, 0), "2026-11-03: live cannot judge"
    assert not holds(report(0, 0), report(0, 0), 86, 90), "nor a worse candidate under it"
    assert not holds(report(4, 4), report(0, 0), 0, 86), "the live decode cannot judge"


def test_the_stop_arm_compares_the_calls_each_side_leaves_at_absent_stop_ids():
    """Ruling N (Claude's sixth pass on PR #165), the rule's own table: with the live side in
    step, a candidate is held back where, on the one body, it leaves more calls at stop ids
    it lacks than the live side does, one more included; equal counts are not held (a gap
    both schedules share), nor is a candidate that leaves fewer (Penn restored, 42 calls,
    Hoboken lost, 36). The share of fast pairs is no longer in the rule, so a stop witness
    past by it alone holds nothing back (the sixth outside review's repair kept out a day).
    THE PRECEDENCE IS STEP 1'S: a live side behind by its numbers, or unable to judge, is
    protected from nothing, so a candidate that cures it is promoted even one stop short."""
    in_step, quiet = report(86, 86), _missing(0)
    holds = njt_feed.holds_candidate_back
    assert holds(in_step, in_step, quiet, ONE_STOP_SHORT), "Hoboken lost, 0 beside 36: held"
    penn_short = witnessed(absent_stop_trips=42)
    penn_and_hoboken = witnessed(absent_stop_trips=78)
    assert holds(in_step, in_step, penn_short, penn_and_hoboken), "42 beside 78: held"
    assert holds(in_step, in_step, quiet, witnessed(absent_stop_trips=4)), "0 beside 4: held"
    assert holds(in_step, in_step, quiet, witnessed(absent_stop_trips=1)), "0 beside 1: held"
    assert not holds(in_step, in_step, ONE_STOP_SHORT, ONE_STOP_SHORT), "36 beside 36: equal"
    assert not holds(in_step, in_step, penn_short, ONE_STOP_SHORT), "42 beside 36: fewer"
    assert not holds(in_step, in_step, ONE_STOP_SHORT, quiet), "the candidate cures the stop"
    assert not holds(in_step, in_step, quiet, SHARE_PAST), "past by the share alone: promoted"
    assert not holds(in_step, in_step, SHARE_PAST, SHARE_PAST), "both past by the share"
    assert not holds(report(86, 86, 30), in_step, quiet, ONE_STOP_SHORT), "live behind: cured"
    assert not holds(report(4, 4), in_step, quiet, ONE_STOP_SHORT), "live cannot judge"


def test_the_stop_arm_holds_one_call_more_whatever_trains_the_candidate_restores_or_corrects():
    """Ruling R (Claude's eighth pass on PR #165, which withdrew ruling P), the rule's own
    table at ruling N's comparison: with the live side in step, a candidate is held back
    where it leaves more calls at absent stop ids than the live side does, whatever trains it
    restores or corrects, since the rule holds on any one measure and weighs none against
    another (ruling R (d)). The seventh review round's F2 (4 restored beside 1 call, and so
    with 8 and with 1) and the eighth round's F1 (the live side refuting 4, or 21, that the
    candidate corrects) are held, as ruling N's third trade; at 22 refuted the live side is
    behind and is protected from nothing. The MISS arm after the stop arm holds a candidate
    that misses three more whatever calls it restores (ruling R (d)); one that misses two
    more and leaves no call is promoted."""
    in_step, quiet = report(86, 86), _missing(0)
    holds = njt_feed.holds_candidate_back
    one_call = witnessed(absent_stop_trips=1)
    assert holds(in_step, in_step, _missing(4), one_call), "F2: 4 restored beside 1 call"
    assert holds(in_step, in_step, _missing(8), one_call), "8 restored beside 1 call"
    assert holds(in_step, in_step, _missing(1), one_call), "1 restored beside 1 call"
    assert holds(in_step, in_step, quiet, one_call), "none restored beside 1 call"
    assert holds(report(86, 86, 4), in_step, quiet, one_call), "F1: 4 corrected beside 1 call"
    assert holds(report(86, 86, 21), in_step, quiet, one_call), "21 corrected beside 1 call"
    assert not holds(report(86, 86, 22), in_step, quiet, one_call), "22: the live side behind"
    assert holds(in_step, in_step, _missing(4), ONE_STOP_SHORT), "Hoboken, 4 restored"
    assert holds(in_step, in_step, _missing(35), ONE_STOP_SHORT), "Hoboken, 35 restored"
    assert holds(in_step, in_step, _missing(36), ONE_STOP_SHORT), "Hoboken, 36 restored"
    assert holds(in_step, in_step, quiet, witnessed(missed=2, absent_stop_trips=1)), "2 more"
    assert holds(in_step, in_step, _missing(4), witnessed(missed=2, absent_stop_trips=2))
    penn_short_more = witnessed(missed=36, absent_stop_trips=42)
    assert holds(in_step, in_step, penn_short_more, witnessed(absent_stop_trips=78))
    assert not holds(in_step, in_step, ONE_STOP_SHORT, witnessed(missed=2, absent_stop_trips=36))
    assert not holds(in_step, in_step, quiet, _missing(2)), "no call, 2 more missed: promoted"
    assert holds(in_step, in_step, ONE_STOP_SHORT, _missing(3)), "restores 36 calls, misses 3"
    assert not holds(report(4, 4), in_step, _missing(4), one_call), "live cannot judge"


def test_the_rule_says_a_call_holds_whatever_trains_the_candidate_restores_or_corrects():
    """Ruling R's words, which Known gaps at merge repeats for ruling N's third trade: the
    docstring names the trade, the measurement the ruling rests on (a train restored or
    corrected adds no row and removes none; a call lost is a board row), and the two ways the
    measurement reaches no further than the capture (the ninth review round's F4 and F5)."""
    said = " ".join(njt_feed.interlock_holds_back.__doc__.split())
    assert (
        "one call at a stop id only the live schedule has holds a candidate back for as long "
        "as the feed makes it, whatever trains the candidate restores or corrects, a judged "
        "hold having no bound (ruling O), as `main`'s own judged holds have none"
    ) in said
    assert (
        "every running train unjoined or refuted changes the headsign alone of 7 trains, on 7 "
        "map rows and 72 board rows, and adds or removes none; and a call lost is a board row "
        "(stop 46 renumbered: 648 rows, 647)"
    ) in said
    assert (
        "a trip update that names no route takes its line from the schedule only when it "
        "joins, so restoring that train gives its rows their line, and a candidate leaving a "
        "call is held all the same; and a stop the live schedule serves by none of its trips "
        "has no board, so restoring those trains brings it back, but their calls there are the "
        "live side's calls at a stop id it lacks, which this arm counts"
    ) in said


def test_the_interlocks_rule_over_counts_is_the_one_the_worker_reads():
    """Claude's second pass on PR #165, item 1 (a): one rule, two readers. The rule over the
    counts reads as holds_candidate_back does over the decodes and witness reads that carry
    them, case for case, ruling N's stop arm among them."""
    cases = [
        (report(86, 86), report(0, 0), _missing(3), _missing(86), True),
        (report(86, 86), report(86, 86), _missing(3), _missing(0), False),
        (report(86, 86), report(86, 86), _missing(5), _missing(7), False),
        (report(86, 86), report(86, 86), _missing(5), _missing(8), True),
        (report(86, 86), report(86, 86, 22), _missing(0), _missing(0), True),
        (report(86, 86, 22), report(0, 0), _missing(0), _missing(86), False),
        (report(0, 0), report(86, 86), _missing(86), _missing(0), False),
        (report(4, 4), report(0, 0), _missing(0), _missing(86), False),
        (report(86, 86), report(86, 86), _missing(0), ONE_STOP_SHORT, True),
        (report(86, 86), report(86, 86), ONE_STOP_SHORT, ONE_STOP_SHORT, False),
        (report(86, 86, 30), report(86, 86), _missing(0), ONE_STOP_SHORT, False),
        (report(86, 86), report(86, 86), _missing(0), witnessed(absent_stop_trips=1), True),
        (report(86, 86), report(86, 86), witnessed(absent_stop_trips=42), ONE_STOP_SHORT, False),
        (report(86, 86), report(86, 86), _missing(0), SHARE_PAST, False),
        (report(86, 86), report(86, 86), _missing(0), SHARE_UNDER_FLOOR, False),
        (report(86, 86), report(86, 86), SHARE_PAST, _missing(0), False),
        # Ruling R: one call more holds, whatever trains the candidate restores or corrects.
        (report(86, 86), report(86, 86), _missing(4), witnessed(absent_stop_trips=1), True),
        (report(86, 86, 21), report(86, 86), _missing(0), witnessed(absent_stop_trips=1), True),
        (report(86, 86, 22), report(86, 86), _missing(0), witnessed(absent_stop_trips=1), False),
        (report(86, 86), report(86, 86), _missing(36), ONE_STOP_SHORT, True),
        (
            report(86, 86),
            report(86, 86),
            ONE_STOP_SHORT,
            witnessed(missed=2, absent_stop_trips=36),
            False,
        ),
    ]
    for live, candidate, live_witness, candidate_witness, held in cases:
        assert (
            njt_feed.holds_candidate_back(live, candidate, live_witness, candidate_witness) is held
        )
        counts = njt_feed.interlock_holds_back(
            live_checked=live.checked,
            live_mismatches=len(live.of_kind(njt_feed.NUMBER_MISMATCH)),
            live_missed=live_witness.missed,
            live_absent_calls=live_witness.absent_stop_calls,
            candidate_checked=candidate.checked,
            candidate_mismatches=len(candidate.of_kind(njt_feed.NUMBER_MISMATCH)),
            candidate_missed=candidate_witness.missed,
            candidate_absent_calls=candidate_witness.absent_stop_calls,
        )
        assert counts is held


def test_interlock_counts_carries_missed_and_the_stop_witness_for_each_decode():
    assert njt_feed.interlock_counts(report(83, 83), _missing(3)) == {
        "joined": 83,
        "checked": 83,
        "number_mismatches": 0,
        "missed": 3,
        "absent_stop_trips": 0,
        "absent_stop_calls": 0,
        "measured_pairs": 0,
        "fast_pairs": 0,
        "stop_past": False,
    }
    # Past by the share alone: no absent stop id, and the pairs that held it published beside
    # the verdict (the sixth review round's F6).
    assert njt_feed.interlock_counts(report(86, 86), SHARE_PAST) == {
        "joined": 86,
        "checked": 86,
        "number_mismatches": 0,
        "missed": 0,
        "absent_stop_trips": 0,
        "absent_stop_calls": 0,
        "measured_pairs": 20,
        "fast_pairs": 5,
        "stop_past": True,
    }
    assert njt_feed.interlock_counts(report(86, 86), ONE_STOP_SHORT) == {
        "joined": 86,
        "checked": 86,
        "number_mismatches": 0,
        "missed": 0,
        "absent_stop_trips": 36,
        "absent_stop_calls": 36,
        "measured_pairs": 0,
        "fast_pairs": 0,
        "stop_past": True,
    }


# ---------------------------------------------------------------------------
# F. The clocks the evidence is read on
# ---------------------------------------------------------------------------


async def test_runs_held_under_another_generation_start_no_check(tmp_path, live):
    """4.3: runs written under generation A, then B assigned before the worker looks: under B
    they are no evidence, and the worker's next check is its timer."""
    clock = Clock(TU_NOW + 60)
    app, held_a, worker = held_world(live, clock, body=archive())
    clock.advance(1000)
    decode(app, held_a, clock.now, witnessed(running=50, missed=8), report(42, 42, 42))
    assert static_refresh.read_evidence(app.state).runs() == (
        ("behind", clock.now),
        ("miss", clock.now),
    )
    static_refresh.assign_njt(app, build(tmp_path, archive(retitled()), "b.zip"), now=clock.now)
    assert static_refresh.read_evidence(app.state) == NO_EVIDENCE
    assert worker.next_action() == (TU_NOW + 60 + 21600, "timer")
    assert worker.njt.evidence_due is None


async def test_a_promotion_s_own_evidence_is_the_new_generation_s(live):
    """The swap made by the evidence's own check: runs under A start a check that promotes
    B; at its end the runs are A's, no evidence under B, so the timer follows. B's first
    decode that contradicts it starts a run, which waits for the first rung after the
    promotion (3.2)."""
    clock = Clock(TU_NOW + 60)
    posts: list = []
    app, held_a, worker = held_world(
        live, clock, body=archive(retitled()), posts=posts, during_fetch=30
    )
    clock.advance(1000)
    keep_body(app, TU, clock.now)
    decode(app, held_a, clock.now, witnessed(running=50, missed=8), report(42, 42, 42))
    assert await look(worker, clock) == ("behind", "promoted")
    end = clock.now
    held_b = app.state.static["njt"]
    assert held_b is not held_a
    assert worker.next_action() == (end + 21600, "timer")
    clock.advance(20)
    app.state.njt_behind_run = app.state.njt_miss_run = None  # the poller's reset at a swap
    decode(app, held_b, clock.now, witnessed(), report(86, 86, 30))
    assert worker.next_action() == (end + 600, "behind")
    assert posts == [TOKEN]


def test_a_process_with_no_evidence_attributes_reads_none_and_the_worker_still_looks(live):
    """A state from before the first decode, or one no lifespan primed: no run attribute and
    no rows generation. No evidence, and the worker's timetable reads as ever."""
    assert static_refresh.read_evidence(types.SimpleNamespace()) == NO_EVIDENCE
    bare = types.SimpleNamespace(static={"njt": live})
    assert static_refresh.read_evidence(bare) == NO_EVIDENCE
    assert (NO_EVIDENCE.runs(), NO_EVIDENCE.raised_by()) == ((), ())
    clock = Clock(TU_NOW + 60)
    app, _held, worker = held_world(live, clock, body=archive())
    for name in ("njt_behind_run", "njt_miss_run", "njt_stop_run", "njt_rows_generation"):
        assert not hasattr(app.state, name)
    assert worker.next_action() == (TU_NOW + 60 + 21600, "timer")


# ---------------------------------------------------------------------------
# G. Extreme values stop nothing
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("at", [math.nan, math.inf, 1e300, -1e300])
async def test_runs_at_extreme_instants_stop_no_look_and_no_check(live, at):
    """Runs whose instants no clock reads (a bug upstream of the worker): the worker still
    looks, starts its one check, and looks again; the pure functions answer."""
    clock = Clock(TU_NOW + 60)
    forever = replace(live, identity=replace(live.identity, service_through="99991231"))
    app, held, worker = held_world(forever, clock, body=archive(), during_fetch=30)
    app.state.njt_rows_generation = held
    app.state.njt_behind_run = njt_feed.BehindRun(at, at)
    app.state.njt_miss_run = njt_feed.MissRun(at, at, at, at)
    app.state.njt_stop_run = njt_feed.StopRun(at, at)
    clock.advance(1000)
    assert worker.next_action() == (clock.now, "behind")
    assert await look(worker, clock) == ("behind", "unchanged")
    assert worker.next_action() == (clock.now + 600, "behind")
    evidence = static_refresh.read_evidence(app.state)
    record = static_refresh.ArchiveRefresh(last_checked_at=at, last_check="unchanged")
    respond(record, evidence, now=clock.now)
    static_refresh.finish(
        record, "unchanged", trigger="behind", ended_at=at, rand=mid, evidence=evidence
    )
    arms(worker.njt, forever, clock.now)


@pytest.mark.parametrize("last_good_at", [math.nan, math.inf, 1e300, -1e300])
def test_q4s_arms_read_extreme_values_without_raising(live, last_good_at):
    """A service_through of 99991231 (no midnight after it in Python's calendar), a count of
    failures no int64 holds, and spans of nan and infinities: the arms are read, failures
    among them, and no expiry."""
    forever = replace(live, identity=replace(live.identity, service_through="99991231"))
    record = static_refresh.ArchiveRefresh(
        last_checked_at=T, last_check="refused", consecutive_failures=10**100
    )
    record.last_good_at = last_good_at
    holds = ((math.nan, math.nan), (-math.inf, math.inf), (1e300, -1e300))
    found = arms(record, forever, T, holds)
    assert found[0] == "failures"
    assert "expired" not in found


# ---------------------------------------------------------------------------
# The review round's findings on the operator's surfaces (F5, F6, F10)
# ---------------------------------------------------------------------------


async def test_healthz_leaves_out_the_mint_holds_the_process_token_cache_recorded(
    live, monkeypatch
):
    """/healthz hands the process's own token cache's hold spans to the age arm (the review
    round's F10: every hold test handed the spans to refresh_failing_arms itself, so /healthz
    reading none went unseen). An allowance hold from 01:00 to the next Eastern midnight and a
    minute, recorded in njt_auth.TOKEN_CACHE, keeps the code down one second past three
    periods from the last good check, and the age arm comes back once the hold's time is
    spent."""
    clock = Clock(TU_NOW + 60)
    app, held, worker = held_world(live, clock, body=archive())
    serve_healthz(monkeypatch, held, worker, clock)
    start = worker.njt.last_good_at
    wall = {"now": start + 3600}
    cache = njt_auth.TokenCache(
        clock=MonoClock(), wall_clock=lambda: wall["now"], daily_allowance=0
    )
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", cache)

    async def mint():
        raise AssertionError("no getToken POST once the allowance is spent")

    with pytest.raises(njt_auth.NjtAuthError):
        await cache.get(mint)
    ((hold_start, hold_end),) = cache.mint_hold_spans()
    assert hold_start == start + 3600
    # The hold itself is named, njt-mint-allowance, on the token cache's own clock, which
    # this test does not move; static-refresh-failing is the code under test.
    clock.now = start + 3 * 21600 + 1
    assert (await healthz(clock))[1]["degraded"] == ["njt-mint-allowance"]
    clock.now = start + 3 * 21600 + (hold_end - hold_start) + 1
    assert (await healthz(clock))[1]["degraded"] == [
        "njt-mint-allowance",
        "static-refresh-failing",
    ]


async def test_api_status_names_the_arm_and_the_last_good_check(live, monkeypatch):
    """static_archives.njt says which of static-refresh-failing's arms hold and when the last
    good check ended (F5: the code named nothing that said why, and the age arm's start was on
    no surface): [] and the cold start's end before, ["age"] one second past three periods."""
    clock = Clock(TU_NOW + 60)
    app, held, worker = held_world(live, clock, body=archive())
    serve_healthz(monkeypatch, held, worker, clock)
    start = worker.njt.last_good_at
    monkeypatch.setattr(status_routes, "time", types.SimpleNamespace(time=clock))

    async def njt_entry() -> dict:
        transport = httpx.ASGITransport(app=app_module.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://status") as client:
            return (await client.get("/api/status")).json()["static_archives"]["njt"]

    entry = await njt_entry()
    assert (entry["refresh_failing"], entry["last_good_at"]) == ([], start)
    clock.now = start + 3 * 21600 + 1
    entry = await njt_entry()
    assert (entry["refresh_failing"], entry["last_good_at"]) == (["age"], start)


def test_next_check_at_is_the_evidences_rung_when_that_comes_first():
    """F07's "next refresh" on /api/status includes a check the evidence asked for at a rung
    (F6: it stood at the timer while a check was due in minutes): a run that starts after a
    promotion waits for the first rung from its end, and next_check_at says so."""
    record = static_refresh.ArchiveRefresh()
    static_refresh.finish(record, "promoted", trigger="cold-start", ended_at=T, rand=mid)
    assert record.published()["next_check_at"] == T + 21600
    respond(record, Evidence(behind=behind(T + 60)), now=T + 60)
    assert record.evidence_due == T + 600
    assert record.published()["next_check_at"] == T + 600
    assert record.next_check_at == T + 21600, "the record's own timer is kept"
