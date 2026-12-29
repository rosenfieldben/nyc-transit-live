"""An assignment that an alert system's stamp waits on ends the alerts poll's sleep (Release 2,
Step 4c; the design's "Open at the build", item 85).

WHY IT IS WORTH A WAKE. From the moment a system's stations are replaced, or first loaded, the page
leaves that system's stop and route alerts off its stations until /api/alerts names the generation
the stations came from (Q24). /api/alerts names it only from the server's next alerts response, so
the poll's own minute is the window's first half. Its second half is the page's own poll, and is
not this file's.

The loop driven here is the real one (pollers._poll_alerts). Its inter-cycle sleep is asyncio.sleep
of ALERT_POLL_INTERVAL_S, or of what is left of it after a wake (item 111), held here until a test
lets it end, so "the next fetch did not wait for the sleep" is read and not timed.
"""

from __future__ import annotations

import asyncio
import json
import time
import types
from typing import NamedTuple

import pytest
from test_njt_auth import (
    INVALID_TOKEN,
    NOON_EDT,
    TOKEN_URL,
    URL,
    RecordingTransport,
    _Clock,
)
from test_static_builders import caches  # noqa: F401  (a fixture)
from test_static_generations import one_and_two
from test_static_stamp import (  # noqa: F401  (rows_world and alerts_world are fixtures)
    NJT_ALERT_FEED,
    STAMP_A,
    STAMP_B,
    TU_NOW,
    AlertsWire,
    _generation_b,
    alerts_world,
    get,
    rows_world,
)

import bus_static
import feeds
import main
import njt_auth
import pollers
import static_generations
import static_refresh
import warmups
from conftest import fresh_wakes

pytestmark = pytest.mark.anyio

# The archives whose assignment wakes the alerts poll, written out: each alert system's whose
# stations a stamped archive supplies.
WAKES = {"subway", "railroad_LIRR", "railroad_MNR", "ferry", "njt"}
ARCHIVES = ("subway", "railroad_LIRR", "railroad_MNR", "path", "ferry", "njt")
# The token door itself, taken before any fixture stands in for it.
REAL_NJT_POST = njt_auth.njt_post


@pytest.fixture
def anyio_backend():
    return "asyncio"


async def settle(turns: int = 30) -> None:
    """Enough turns of the loop that anything able to run has run."""
    for _ in range(turns):
        await asyncio.sleep(0)


class Loop:
    """The real alerts loop with its fetch, its sleep and its clock in the test's hands. `fetches`
    is how many have started, `woken` whether each was told the wake started it, `flying` how many
    are out now and `most` the most at once; `sleeps` how many times the loop reached its sleep,
    each of which ends when `end_sleep` is called, and `asked` how long each was to be. `now` is
    what the loop measures its minute by (pollers._alerts_clock), and moves when a test moves it."""

    def __init__(self, monkeypatch, app) -> None:
        self.app = app
        self.fetches = self.flying = self.most = self.sleeps = 0
        self.gates: list[asyncio.Event] = []
        self.held = False
        self.release = asyncio.Event()
        self.now = 1_000.0
        self.asked: list[float] = []
        self.woken: list[bool] = []
        real_sleep = asyncio.sleep

        async def refresh(_app, _client, *, woken: bool = False) -> None:
            self.fetches += 1
            if self.fetches > 500:
                raise asyncio.CancelledError  # a loop that never sleeps: end it here
            self.woken.append(woken)
            self.flying += 1
            self.most = max(self.most, self.flying)
            try:
                if self.held:
                    await self.release.wait()
            finally:
                self.flying -= 1

        async def sleep(delay, *args, **kwargs):
            if delay <= 0:
                return await real_sleep(delay, *args, **kwargs)
            self.sleeps += 1
            self.asked.append(delay)
            gate = asyncio.Event()
            self.gates.append(gate)
            await gate.wait()

        monkeypatch.setattr(pollers, "_refresh_alerts", refresh)
        monkeypatch.setattr(pollers.asyncio, "sleep", sleep)
        monkeypatch.setattr(pollers, "_alerts_clock", lambda: self.now)

    def end_sleep(self) -> None:
        self.now += self.asked[-1]
        self.gates[-1].set()

    async def __aenter__(self) -> Loop:
        self.task = asyncio.create_task(pollers._poll_alerts(self.app))
        await settle()
        return self

    async def __aexit__(self, *_exc) -> None:
        self.task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await self.task


@pytest.fixture
def app():
    """An app that is nothing but the state an assignment and this loop read."""
    return types.SimpleNamespace(
        state=types.SimpleNamespace(
            static={},
            poll_wake=asyncio.Event(),
            alerts_wake=asyncio.Event(),
            alerts_cache=main._fresh_alerts_entry(),
        )
    )


@pytest.fixture
def editions(caches, tmp_path):  # noqa: F811
    """(first, second) of an archive, built once each."""
    built: dict[str, tuple] = {}

    def of(archive: str) -> tuple:
        if archive not in built:
            built[archive] = one_and_two(tmp_path, archive)
        return built[archive]

    return of


def assign(app, archive: str, generation) -> None:
    if archive == "njt":
        static_refresh.assign_njt(app, generation, now=TU_NOW)
    else:
        static_generations.assign(app, generation, now=TU_NOW)


# ---------------------------------------------------------------------------
# Which assignments wake it
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_an_assignment_of_an_alert_systems_archive_sets_the_wake(
    archive,
    app,
    editions,
    rows_world,  # noqa: F811
):
    """A first assignment as well as a replacement: a cold start's window is Q24's too. PATH has
    no alerts feed, so its never does."""
    pair = (rows_world, _generation_b(rows_world)) if archive == "njt" else editions(archive)
    for generation in pair:
        app.state.alerts_wake.clear()
        assign(app, archive, generation)
        assert app.state.alerts_wake.is_set() is (archive in WAKES)


def test_the_table_of_alert_archives_is_in_the_words_of_the_modules_that_own_them():
    table = static_generations.STAMPED_ALERT_ARCHIVES
    assert pollers.STAMPED_ALERT_ARCHIVES is table
    assert set(table.values()) == WAKES
    assert table[feeds.NJT_ALERT_SYSTEM] == static_refresh.NJT
    assert set(table) <= set(feeds.ALERT_FEED_URLS)
    assert set(table.values()) <= {static_refresh.NJT, *static_generations.ARCHIVES}
    for system, archive in static_generations.RAILROADS.items():
        assert table.get(system, archive) == archive


async def test_a_state_with_no_wake_is_assigned_all_the_same(app, editions):
    del app.state.alerts_wake
    first, _ = editions("subway")
    static_generations.assign(app, first, now=TU_NOW)
    assert app.state.static["subway"].identity.sha256 == first.identity.sha256


# ---------------------------------------------------------------------------
# When the next fetch starts
# ---------------------------------------------------------------------------


async def test_set_during_the_sleep_it_ends_the_sleep_then(app, monkeypatch, rows_world):  # noqa: F811
    async with Loop(monkeypatch, app) as loop:
        assert (loop.fetches, loop.sleeps) == (1, 1)
        assign(app, "njt", rows_world)
        await settle()
        assert (loop.fetches, loop.sleeps) == (2, 2), "one more fetch, then the rest of the sleep"
        assert loop.woken == [False, True]
        assert not app.state.alerts_wake.is_set()
        # And one wake is one fetch: the next waits for its sleep's own end.
        await settle()
        assert loop.fetches == 2
        loop.end_sleep()
        await settle()
        assert (loop.fetches, loop.sleeps) == (3, 3)
        assert loop.woken == [False, True, False]
        assert loop.most == 1


async def test_a_wake_adds_a_fetch_and_moves_no_scheduled_one(app, monkeypatch, rows_world):  # noqa: F811
    """Item 111. The minute runs from the end of the last scheduled fetch: after a woken one the
    loop sleeps what is left of it, however many wakes there are. In a cycle no wake touches it
    calls asyncio.sleep(ALERT_POLL_INTERVAL_S), once. Mutant: the minute started again by a woken
    fetch."""
    minute = pollers.ALERT_POLL_INTERVAL_S
    async with Loop(monkeypatch, app) as loop:
        for seconds in (10, 15, 10):
            loop.now += seconds
            assign(app, "njt", rows_world)
            await settle()
        assert loop.asked == [minute, minute - 10, minute - 25, minute - 35]
        assert loop.woken == [False, True, True, True]
        loop.end_sleep()
        await settle()
        assert loop.woken[4:] == [False], "at the second it would have with no wake"
        assert loop.now == 1_000.0 + minute
        assert loop.asked[4:] == [minute]
        loop.end_sleep()
        await settle()
        assert (loop.woken[5:], loop.asked[5:]) == ([False], [minute])


# What a wake must leave of the minute for a fetch to start (item 119).
ENOUGH = feeds.alerts.ALERT_FEED_DEADLINE_S + pollers.ALERT_FETCH_MARGIN_S


@pytest.mark.parametrize("left", [ENOUGH, ENOUGH - 1, 20, 7, 0])
async def test_a_wake_with_too_little_of_the_minute_left_waits_for_the_scheduled_fetch(
    app,
    monkeypatch,
    rows_world,  # noqa: F811
    left,
):
    """Items 111 and 119: a fetch can take ALERT_FEED_DEADLINE_S and then what it takes to end, so
    one woken with less than that and the margin left could still be out as the minute ends, and
    would put the scheduled one off. It is not started: the scheduled fetch answers the wake at its
    own second, and any other set by then. Mutants: a wake there starts a fetch; the margin taken
    out."""
    minute = pollers.ALERT_POLL_INTERVAL_S
    async with Loop(monkeypatch, app) as loop:
        loop.now += minute - left
        assign(app, "njt", rows_world)
        await settle()
        if left == ENOUGH:
            assert loop.woken == [False, True], "just enough"
        elif left:
            assert (loop.woken, loop.asked) == ([False], [minute, left])
            assign(app, "njt", rows_world)
            await settle()
            assert loop.woken == [False], "nor does another start one"
        if left:
            loop.end_sleep()
            await settle()
        assert loop.woken[1:] == ([True, False] if left == ENOUGH else [False])
        assert loop.now == 1_000.0 + minute, "and at the second it was due"
        assert loop.asked[-1] == minute
        assert not app.state.alerts_wake.is_set()


@pytest.mark.parametrize(
    "left, takes, starts",
    [(50, 20, True), (45, 20, True), (44, 20, False), (25, 20, False), (25, 25, False)],
    ids=["enough", "just enough", "not enough", "the margin's worth", "none"],
)
async def test_a_wake_set_during_a_woken_fetch_is_measured_when_that_fetch_ends(
    app,
    monkeypatch,
    rows_world,  # noqa: F811
    left,
    takes,
    starts,
):
    """Items 111 and 119: a woken fetch that takes a feed's whole deadline, and an assignment while
    it is out. What is left of the minute as it ends decides, and none starts beside it."""
    minute = pollers.ALERT_POLL_INTERVAL_S
    async with Loop(monkeypatch, app) as loop:
        loop.now += minute - left
        loop.held = True
        assign(app, "njt", rows_world)
        await settle()
        assert (loop.woken, loop.flying) == ([False, True], 1)
        assign(app, "njt", rows_world)
        loop.now += takes
        await settle()
        assert (loop.fetches, loop.most) == (2, 1)
        loop.held = False
        loop.release.set()
        await settle()
        if takes < left:
            assert loop.woken == [False, True, *([True] if starts else [])]
            assert loop.asked == [minute, left - takes]
            loop.end_sleep()
            await settle()
        assert loop.woken[-1] is False and loop.asked[-1] == minute
        assert loop.now == 1_000.0 + minute, "the scheduled one at its own second"
        assert loop.most == 1
        assert not app.state.alerts_wake.is_set()


@pytest.mark.parametrize("again", [False, True], ids=["one wake", "another during the fetch"])
async def test_as_built_a_woken_fetch_that_outlasts_the_margin_is_followed_at_once_by_one(
    app,
    monkeypatch,
    rows_world,  # noqa: F811
    again,
):
    """Item 119's third point, as built: a fetch woken with just enough left that takes three
    seconds more than its feeds' deadline and the margin. None is started beside it, one starts as
    it ends, and that is a scheduled one, whatever else is set. So the schedule is three seconds
    late, and by no more than what it outlasted the two by. Mutant: the one that follows taken for
    woken."""
    minute = pollers.ALERT_POLL_INTERVAL_S
    async with Loop(monkeypatch, app) as loop:
        loop.now += minute - ENOUGH
        loop.held = True
        assign(app, "njt", rows_world)
        await settle()
        loop.now += ENOUGH + 3
        if again:
            assign(app, "njt", rows_world)
        await settle()
        assert (loop.woken, loop.most) == ([False, True], 1)
        loop.held = False
        loop.release.set()
        await settle()
        assert loop.woken == [False, True, False]
        assert loop.now == 1_000.0 + minute + 3
        assert loop.asked == [minute, minute], "and the next is a minute after it"
        assert not app.state.alerts_wake.is_set()
        assert loop.most == 1
    assert pollers.REFRESH_DEADLINE_S > ENOUGH


@pytest.mark.parametrize("interval", [0.0, -1.0])
async def test_a_minute_of_nothing_or_less_still_gives_way_once_a_cycle(app, monkeypatch, interval):
    """env_seams takes such an interval (the 2026-10-12 audit's A13), and a loop that made no sleep
    of it would hold the event loop for good. Mutant: no sleep where nothing is left of the
    minute, a scheduled fetch's cycle included."""
    cycles = 0

    async def refresh(_app, _client) -> None:
        nonlocal cycles
        cycles += 1
        if cycles > 1_000:
            raise asyncio.CancelledError  # the loop never gave way: end it here

    monkeypatch.setattr(pollers, "_refresh_alerts", refresh)
    monkeypatch.setattr(pollers, "ALERT_POLL_INTERVAL_S", interval)
    task = asyncio.create_task(pollers._poll_alerts(app))
    await settle()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert 1 <= cycles <= 30, "one a turn of the event loop at the most"


async def test_a_wake_of_another_event_loop_is_never_taken_for_one(app, monkeypatch):
    """The app has one event loop, and a suite run as one process has many: a test that starts the
    app leaves its wake on app.state, bound to a loop that has ended, and waiting on it raises at
    once. A loop that took that for a wake never came to its whole sleep again, and
    test_pollers_concurrency.py, after test_api.py, waited for one (CI's runs 917 and 918). Mutant:
    a sleep that did not run out taken for a wake."""

    def bound_elsewhere() -> asyncio.Event:
        wake = asyncio.Event()

        async def bind() -> None:
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(wake.wait(), 0.001)

        asyncio.run(bind())
        return wake

    app.state.alerts_wake = await asyncio.to_thread(bound_elsewhere)
    async with Loop(monkeypatch, app) as loop:
        await settle()
        assert loop.fetches > 1 and not any(loop.woken)
        assert set(loop.asked) == {pollers.ALERT_POLL_INTERVAL_S}, "each its whole sleep"


def test_no_test_starts_with_a_wake_that_another_left(monkeypatch):
    """Item 121: what conftest.py does before every test. The app's wakes as a test that started it
    leaves them, bound to an event loop that has ended, are new ones then: unset, bound to none."""
    left = asyncio.Event()

    async def bind() -> None:
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(left.wait(), 0.001)

    asyncio.run(bind())
    left.set()
    state = types.SimpleNamespace(poll_wake=left, alerts_wake=left, feed_cache={})
    fresh_wakes(state)
    for wake in (state.poll_wake, state.alerts_wake):
        assert wake is not left and not wake.is_set()
        asyncio.run(_set_and_waited_for(wake))
    assert vars(state).keys() == {"poll_wake", "alerts_wake", "feed_cache"}
    fresh_wakes(None)  # a test that never imported the app


async def _set_and_waited_for(wake: asyncio.Event) -> None:
    asyncio.get_running_loop().call_soon(wake.set)
    await asyncio.wait_for(wake.wait(), 5)


def test_the_minute_is_measured_by_a_clock_that_no_step_of_the_wall_clock_moves():
    assert pollers._alerts_clock is time.monotonic


async def test_a_sleep_that_ends_as_the_wake_is_set_is_followed_by_a_scheduled_fetch(
    app,
    monkeypatch,
    rows_world,  # noqa: F811
):
    """Item 111: both at once, and the minute is up. A loop that read the wake first would find
    none of the minute left, so it is so whichever is asked."""
    async with Loop(monkeypatch, app) as loop:
        loop.end_sleep()
        assign(app, "njt", rows_world)
        await settle()
        assert loop.woken == [False, False]
        assert not app.state.alerts_wake.is_set()


async def test_set_during_a_fetch_the_next_starts_when_that_one_ends_and_never_beside_it(
    app,
    monkeypatch,
    rows_world,  # noqa: F811
):
    async with Loop(monkeypatch, app) as loop:
        loop.held = True
        loop.end_sleep()
        await settle()
        assert (loop.fetches, loop.flying) == (2, 1), "the second fetch is out"
        # A whole cold start's worth of assignments while it is.
        for generation in (rows_world, _generation_b(rows_world), rows_world):
            assign(app, "njt", generation)
            await settle()
            assert (loop.fetches, loop.flying) == (2, 1), "none starts beside it"
        loop.held = False
        loop.release.set()
        await settle()
        # One more fetch for the three, and no sleep between the two. The wake started it, so it is
        # told so (item 105). Mutant: a wake set during a fetch not counted as one.
        assert (loop.fetches, loop.sleeps) == (3, 2)
        assert loop.woken == [False, False, True]
        assert loop.most == 1


async def test_paths_assignment_leaves_the_sleep_alone(app, monkeypatch, editions):
    async with Loop(monkeypatch, app) as loop:
        for generation in editions("path"):
            static_generations.assign(app, generation, now=TU_NOW)
        await settle()
        assert (loop.fetches, loop.sleeps) == (1, 1)


async def test_the_poll_after_a_swap_names_the_new_generation_without_the_minutes_wait(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
):
    """The window's server half, through the real loop, fetch and answer: B is promoted while the
    loop sleeps, and /api/alerts names it with that sleep never having ended by itself."""
    monkeypatch.setattr(main.app.state, "alerts_wake", asyncio.Event(), raising=False)
    # The poller's own name for httpx, so this file's requests to the app keep the real client.
    monkeypatch.setattr(
        pollers,
        "httpx",
        types.SimpleNamespace(AsyncClient=lambda **_kwargs: _Holding(alerts_world)),
    )
    # A woken fetch asks NJ Transit with the token the pollers are being served (item 105).
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", await _cache_holding_a_token())

    async def borrowed_post(url, _form, _borrowed):
        return await alerts_world.njt_post(url)

    monkeypatch.setattr(njt_auth, "njt_post_borrowed", borrowed_post)
    real_sleep, parked = asyncio.sleep, asyncio.Event()

    async def sleep(delay, *args, **kwargs):
        if delay == pollers.ALERT_POLL_INTERVAL_S:
            await parked.wait()
        return await real_sleep(0 if delay == pollers.ALERT_POLL_INTERVAL_S else delay)

    monkeypatch.setattr(pollers.asyncio, "sleep", sleep)
    task = asyncio.create_task(pollers._poll_alerts(main.app))
    try:
        await settle(60)
        assert (await get("/api/alerts")).json()["static_generations"] == {"njt": STAMP_A}
        static_refresh.assign_njt(main.app, _generation_b(rows_world), now=TU_NOW)
        await settle(60)
        assert (await get("/api/alerts")).json()["static_generations"] == {"njt": STAMP_B}
        assert not parked.is_set()
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


async def _cache_holding_a_token(clock: _Clock | None = None) -> njt_auth.TokenCache:
    """A token cache as the pollers leave it at a start: a token minted, and not yet accepted."""
    clock = clock or _Clock()
    cache = njt_auth.TokenCache(clock=clock, wall_clock=clock.wall_clock)

    async def minted() -> str:
        return "the pollers' token"

    await cache.get(minted)
    return cache


class _Holding:
    """`async with httpx.AsyncClient(...)` handing over the test's wire."""

    def __init__(self, wire) -> None:
        self.wire = wire

    async def __aenter__(self):
        return self.wire

    async def __aexit__(self, *_exc) -> None:
        return None


async def test_the_lifespan_gives_the_real_loop_its_wake(monkeypatch, rows_world):  # noqa: F811
    """The app as it boots: the wake main.py seeds is the one an assignment sets and the loop
    sleeps on. Its warmups and its other loops are parked; nothing is fetched."""

    async def parked(*_args, **_kwargs):
        await asyncio.Event().wait()

    for name in dir(warmups):
        if name.startswith("_warm_") and hasattr(main, name):
            monkeypatch.setattr(main, name, parked)
    monkeypatch.setattr(bus_static, "ensure_index", parked)
    monkeypatch.setattr(main, "_poll_feeds", parked)
    loop = Loop(monkeypatch, main.app)
    async with main.lifespan(main.app):
        await settle()
        assert (loop.fetches, loop.sleeps) == (1, 1)
        static_refresh.assign_njt(main.app, rows_world, now=TU_NOW)
        await settle()
        assert (loop.fetches, loop.sleeps, loop.most) == (2, 2, 1)


# ---------------------------------------------------------------------------
# What a woken fetch costs NJ Transit
# ---------------------------------------------------------------------------

FAILING = [(503, "upstream down")]
# Seconds into the process at which an assignment wakes the alerts poll: a cold start's four, then
# swaps at and beside the moments a failed mint's hold ends (600 s and 1800 s, njt_auth's ladder).
WAKES_AT = [8, 19, 26, 33, 599, 601, 1187, 1799, 1801, 2400, 3599]


class Hour(NamedTuple):
    """What one simulated hour cost: each getToken POST as (its second, its status), each alerts
    fetch as (its second, whether the wake started it), and the seconds at which a trains poll was
    refused."""

    mints: list[tuple[int, int]]
    fetches: list[tuple[int, bool]]
    refused: list[int]

    @property
    def scheduled(self) -> list[int]:
        """The seconds of the alerts loop's scheduled fetches."""
        return [second for second, woken in self.fetches if not woken]


async def _an_hour_of_the_alerts_loop(
    monkeypatch,
    generation,
    *,
    wakes: list[int],
    trains_poll: bool = True,
    trains_woken: bool = False,
    answers=None,
    refused_from: int | None = None,
    issuer_down: tuple[int, int] = (0, 0),
    slow: dict[tuple[int, bool], int] | None = None,
    lasts: int = 3600,
) -> Hour:
    """One simulated hour, or its first `lasts` seconds, of the real loop (pollers._poll_alerts),
    its real refresh, its real fetch and the process's one token cache, with NJ Transit's POSTs
    recorded where httpx would send them and an assignment of NJ Transit's schedule at each second
    in `wakes`. `trains_poll` puts the trains poll's calls through the same door every
    POLL_INTERVAL_S; without it NJ Transit's schedule has not loaded, and the trains poll asks
    nothing.

    WHICH LOOPS AN ASSIGNMENT WAKES. The first of the subway's, a railroad's or the ferry's wakes
    the alerts poll alone, and that is this hour's: the state has no poll_wake for the assignment to
    set. A replacement of any archive, and NJ Transit's every one, wake the feeds loop too, on
    `main` as here: with `trains_woken` the trains poll asks at that second, and its next is a whole
    interval after it (pollers._sleep_between_cycles).

    `answers` scripts getToken by the call, as RecordingTransport does. Or by the second: from
    `refused_from` NJ Transit refuses every token minted before it, and getToken answers 503 from
    the first second of `issuer_down` to the last. `slow` has the alerts fetch that starts at a
    second, by a wake or by the schedule, take so many: NJ Transit is asked at its start, and
    another feed answers at its end."""
    clock = _Clock()
    opened = clock.now
    mints: list[tuple[int, int]] = []
    second = lambda: int(clock.now - opened)  # noqa: E731

    class Transport(RecordingTransport):
        async def __call__(self, url, form, timeout_s):
            status, body = await super().__call__(url, form, timeout_s)
            if url == TOKEN_URL:
                if issuer_down[0] <= second() < issuer_down[1]:
                    status, body = 503, b"upstream down"
                elif answers is None:
                    body = json.dumps({"UserToken": f"minted at {second()}"}).encode()
                mints.append((second(), status))
            elif refused_from is not None and second() >= refused_from:
                if int(form["token"].removeprefix("minted at ")) < refused_from:
                    status, body = 500, INVALID_TOKEN
            return status, body

    transport = Transport(mint_responses=answers, data_responses=[(200, NJT_ALERT_FEED)])
    monkeypatch.setattr(njt_auth, "_httpx_post", transport)
    monkeypatch.setattr(njt_auth, "NJT_TOKEN_URL", TOKEN_URL)
    cache = njt_auth.TokenCache(clock=clock, wall_clock=clock.wall_clock)
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", cache)
    state = main.app.state
    monkeypatch.setattr(state, "alerts_wake", asyncio.Event(), raising=False)
    # Set and not patched: rows_world patched it already, and a second patch of one app.state
    # attribute breaks its teardown under pytest 9.2.
    state.poll_wake = asyncio.Event() if trains_woken else None
    monkeypatch.setattr(pollers, "_alerts_clock", clock)
    monkeypatch.setattr(
        pollers,
        "httpx",
        types.SimpleNamespace(AsyncClient=lambda **_kwargs: _Holding(AlertsWire())),
    )
    real_sleep, real_refresh = asyncio.sleep, pollers._refresh_alerts
    # What is still to come, by its second; and, of the loop, the end of its sleep while it sleeps.
    events: list[tuple[float, str]] = [(opened + at, "wake") for at in wakes]
    every = int(pollers.POLL_INTERVAL_S)
    if trains_poll:
        events += [(opened + at, "trains") for at in range(0, lasts, every)]
    asleep: list[tuple[float, asyncio.Event]] = []
    answer = asyncio.Event()
    fetches: list[tuple[int, bool]] = []
    refused: list[int] = []

    async def sleep(delay, *args, **kwargs):
        if delay <= 0:
            return await real_sleep(delay, *args, **kwargs)
        mine = (clock.now + delay, asyncio.Event())
        asleep[:] = [mine]
        try:
            await mine[1].wait()
        finally:
            if mine in asleep:
                asleep.remove(mine)

    async def refresh(app, client, *, woken=False):
        fetches.append((second(), woken))
        takes = (slow or {}).get((second(), woken))
        await real_refresh(app, client, woken=woken)
        if takes:
            answer.clear()
            events.append((clock.now + takes, "answered"))
            await answer.wait()

    monkeypatch.setattr(pollers.asyncio, "sleep", sleep)
    monkeypatch.setattr(pollers, "_refresh_alerts", refresh)
    loop = asyncio.create_task(pollers._poll_alerts(main.app))
    try:
        while True:
            await settle(60)
            # The next thing to happen: an event of the hour's, or the end of the loop's own sleep.
            events.sort()
            at, what = min([*events[:1], *((due, "sleep over") for due, _gate in asleep)])
            if at >= opened + lasts:
                break
            if what != "sleep over":
                events.pop(0)
            clock.now, clock.wall = at, NOON_EDT + (at - opened)
            if what == "sleep over":
                asleep[0][1].set()
            elif what == "answered":
                answer.set()
            elif what == "wake":
                # A wake is a fetch then, where the loop sleeps and has enough left of its minute;
                # and otherwise none yet (items 111 and 119).
                due = asleep[0][0] if asleep else clock.now
                starts = due - clock.now >= ENOUGH
                before = len(fetches)
                static_refresh.assign_njt(main.app, generation, now=TU_NOW)
                await settle(60)
                assert len(fetches) == before + starts
                if trains_poll and trains_woken and state.poll_wake.is_set():
                    state.poll_wake.clear()
                    events[:] = [event for event in events if event[1] != "trains"]
                    events += [(at + d, "trains") for d in range(0, lasts, every)]
            else:
                try:
                    await njt_auth.njt_post(URL)
                except njt_auth.NjtAuthError:
                    refused.append(second())
    finally:
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop
    assert cache.mint_requests == transport.mints == len(mints)
    return Hour(mints, fetches, refused)


@pytest.mark.parametrize("trains_poll", [True, False], ids=["both polls", "alerts alone"])
@pytest.mark.parametrize(
    "answers,expected", [(None, 1), (FAILING, 3)], ids=["mints work", "mints fail"]
)
async def test_a_woken_fetch_spends_no_mint_a_scheduled_one_would_not(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
    answers,
    expected,
    trains_poll,
):
    """Where the issuer is up for the hour, or down for it, the hour costs what it costs with no
    wake: one token serves it, or the ladder alone spaces the mints that fail (a first, then one
    after each hold, 600 s and 1200 s). Through the real loop, woken by real assignments. NOT
    BECAUSE A FETCH BROUGHT FORWARD TAKES THE NEXT ONE'S PLACE, as this first said: an issuer that
    comes back in between tells the two apart, and that is the next test's (item 105). A woken fetch
    mints nothing, and the scheduled ones stay where they were (item 111), so each mint is at its
    own second. Mutant: the token dropped by a wake."""
    monkeypatch.setattr(njt_auth, "njt_post", REAL_NJT_POST)  # alerts_world stands in for it
    hour = {"answers": answers, "trains_poll": trains_poll}
    with monkeypatch.context() as patched:
        scheduled = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[])
    assert (len(scheduled.mints), len(scheduled.fetches)) == (expected, 60)
    with monkeypatch.context() as patched:
        woken = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=WAKES_AT)
    assert woken.mints == scheduled.mints
    assert woken.scheduled == scheduled.scheduled
    # The cold start's four and the three swaps with enough left of their minute.
    assert [at for at, by_a_wake in woken.fetches if by_a_wake] == [8, 19, 26, 33, 601, 1801, 2400]


# NJ Transit refuses the held token from second 1205, and getToken answers 503 until 1210.
DOWN_AT_1205 = {"refused_from": 1205, "issuer_down": (1205, 1210)}


@pytest.mark.parametrize("wake", [1145, 1148, 1149, 1203, 1204, 1208, 1211, 1212])
async def test_a_wake_of_the_alerts_poll_alone_changes_no_mint_and_no_second_of_one(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
    wake,
):
    """Items 105 and 111 together, on Claude's hour: with no wake the trains poll of 1220 meets the
    refusal and mints. A wake at 1208 whose fetch could mint met the 503 (item 105), and so did a
    scheduled fetch that a wake at 1148 had put off to 1208 (item 111): a failed mint of the day's
    four, and a hold that refused every trains poll of the next ten minutes. Mutants: the woken
    fetch through njt_post; the minute started again by a woken fetch."""
    monkeypatch.setattr(njt_auth, "njt_post", REAL_NJT_POST)
    with monkeypatch.context() as patched:
        scheduled = await _an_hour_of_the_alerts_loop(patched, rows_world, **DOWN_AT_1205, wakes=[])
    assert (scheduled.mints, scheduled.refused) == ([(0, 200), (1220, 200)], [])
    assert scheduled.fetches == [(at, False) for at in range(0, 3600, 60)]
    with monkeypatch.context() as patched:
        woken = await _an_hour_of_the_alerts_loop(patched, rows_world, **DOWN_AT_1205, wakes=[wake])
    assert (woken.mints, woken.refused) == (scheduled.mints, [])
    assert woken.scheduled == scheduled.scheduled
    assert (wake, True) in woken.fetches


async def test_a_wake_that_lands_during_a_fetch_changes_no_mint_either(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
):
    """The same hour, the fetch of 1200 waiting seven seconds for its slowest feed and the
    assignment at 1203: the fetch that starts as it ends, in the outage, is a woken one."""
    monkeypatch.setattr(njt_auth, "njt_post", REAL_NJT_POST)
    hour = {**DOWN_AT_1205, "slow": {(1200, False): 7}}
    with monkeypatch.context() as patched:
        scheduled = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[])
    with monkeypatch.context() as patched:
        woken = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[1203])
    assert (1207, True) in woken.fetches
    assert woken.mints == scheduled.mints == [(0, 200), (1220, 200)]
    assert woken.refused == scheduled.refused == []
    assert woken.scheduled == scheduled.scheduled
    assert scheduled.scheduled[20:23] == [1200, 1267, 1327], "the minute runs from a fetch's end"


async def test_a_wake_at_1255_with_a_feed_out_for_17_s_costs_no_mint_and_no_trains(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
):
    """Item 111, the build's second stop: the token refused from 1265 and the issuer down until
    1275. A fetch woken at 1255 and out for one feed's 17 s held the scheduled one of 1260 to 1272,
    which met the refusal first and minted into the outage: getToken at 0, 1272 (503) and 1872, and
    30 trains polls refused. Nothing had failed but the token. Mutant: a wake with too little of the
    minute left starts a fetch."""
    monkeypatch.setattr(njt_auth, "njt_post", REAL_NJT_POST)
    hour = {"refused_from": 1265, "issuer_down": (1265, 1275), "slow": {(1255, True): 17}}
    with monkeypatch.context() as patched:
        still = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[])
    with monkeypatch.context() as patched:
        woken = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[1255])
    assert woken == still == Hour([(0, 200), (1280, 200)], still.fetches, [])


@pytest.mark.parametrize("trains_poll", [True, False], ids=["both polls", "alerts alone"])
@pytest.mark.parametrize("takes", [0, 17, 20, 23])
async def test_no_second_a_wake_lands_on_and_no_length_of_its_fetch_changes_a_mint(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
    takes,
    trains_poll,
):
    """Items 105, 111 and 119, every second of a minute, the fetch a wake starts taking as long as
    it can: its feeds' whole deadline, and three seconds of the margin to end in. The token is
    refused from 301 and the issuer down until 319, which is where a scheduled fetch put off by a
    wake of that minute comes; with no wake the trains poll of 320 mints, or without one the fetch
    of 360. 60 hours each, cut to their first eight minutes. Mutants: a wake with too little left
    starts a fetch; the margin taken out; the minute started again by a woken fetch."""
    monkeypatch.setattr(njt_auth, "njt_post", REAL_NJT_POST)
    hour = {"refused_from": 301, "issuer_down": (301, 319), "trains_poll": trains_poll}
    with monkeypatch.context() as patched:
        still = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[], lasts=480)
    assert still.mints == [(0, 200), (320 if trains_poll else 360, 200)]
    by_a_wake = 0
    for wake in range(240, 300):
        with monkeypatch.context() as patched:
            woken = await _an_hour_of_the_alerts_loop(
                patched, rows_world, **hour, wakes=[wake], slow={(wake, True): takes}, lasts=480
            )
        assert (woken.mints, woken.refused) == (still.mints, []), wake
        assert woken.scheduled == still.scheduled, wake
        by_a_wake += len(woken.fetches) - len(still.fetches)
    assert by_a_wake == 36, "each with 25 s of its minute left, the wake at 275 the last"


@pytest.mark.parametrize(
    "issuer_down, wake, unwoken, as_woken",
    [
        pytest.param(
            (1205, 1210),
            1208,
            ([(0, 200), (1220, 200)], []),
            ([(0, 200), (1208, 503), (1808, 200)], list(range(1208, 1808, 20))),
            id="an outage the wake meets",
        ),
        pytest.param(
            (1218, 1222),
            1195,
            ([(0, 200), (1220, 503), (1820, 200)], list(range(1220, 1820, 20))),
            ([(0, 200), (1215, 200)], []),
            id="an outage the wake misses",
        ),
    ],
)
async def test_as_on_main_a_wake_of_the_trains_poll_moves_the_second_a_dead_token_is_met(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
    issuer_down,
    wake,
    unwoken,
    as_woken,
):
    """Item 112, AS FOUND AND NO DEFECT OF THIS BRANCH'S: a replacement of an archive, and NJ
    Transit's every assignment, end the feeds loop's sleep as well (poll_wake, `main`'s since Steps
    1 and 4b), and the trains poll that starts mints where the token is dead. A wake adds no
    getToken POST where the issuer answers. It moves the second at which a dead token is first met,
    and the cycles after it, by less than one interval, and an outage it then meets is one it could
    as well have missed: the first hour here has the one, and the second the other. The alerts poll
    is woken beside it, as in the app, and mints nothing in either."""
    monkeypatch.setattr(njt_auth, "njt_post", REAL_NJT_POST)
    hour = {"refused_from": 1205, "issuer_down": issuer_down, "trains_woken": True}
    with monkeypatch.context() as patched:
        still = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[])
    assert (still.mints, still.refused) == unwoken
    with monkeypatch.context() as patched:
        woken = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[wake])
    assert (woken.mints, woken.refused) == as_woken
    assert woken.scheduled == still.scheduled


def _token_state(cache: njt_auth.TokenCache) -> dict:
    """Everything the cache holds but its clocks and its lock, as it stands now: its spans are a
    list, which it changes in place."""
    held = {k: v for k, v in vars(cache).items() if not callable(v) and "lock" not in k}
    return {k: list(v) if isinstance(v, list) else v for k, v in held.items()}


# What NJ Transit answers a woken fetch, and what becomes of its alerts: taken, left to the next
# scheduled fetch, or failed as a scheduled fetch's would have been.
WOKEN_ANSWERS = {
    "its alerts": ((200, NJT_ALERT_FEED), "taken"),
    "nothing at all": ((200, b""), "taken"),
    "the token refused": ((500, INVALID_TOKEN), "left"),
    "no token to borrow": (None, "left"),
    "a fault": ((502, b"bad gateway"), "failed"),
    "a usage limit": ((500, b'{"errorMessage":"Daily usage limit reached."}'), "failed"),
    "a dead socket": (OSError("reset"), "failed"),
}


@pytest.mark.parametrize("hold", [False, True], ids=["no hold", "in a hold"])
@pytest.mark.parametrize("answer", WOKEN_ANSWERS)
async def test_a_woken_fetch_leaves_the_token_as_the_pollers_left_it(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
    answer,
    hold,
):
    """Item 105, whatever NJ Transit answers: no mint, no confirm, no invalidate, no refusal
    counted. Where it had no token or a refused one its alerts, its stamp, its health and its
    retention clock stand as the last fetch left them, since nothing failed that a scheduled fetch
    would not have met; a fault is a fault, as a scheduled fetch's is."""
    given, becomes = WOKEN_ANSWERS[answer]
    clock = _Clock()
    empty = njt_auth.TokenCache(clock=clock, wall_clock=clock.wall_clock)
    cache = empty if given is None else await _cache_holding_a_token(clock)
    if hold:
        cache._cooldown_until = clock.now + 500
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", cache)
    wire = alerts_world
    before = await wire.poll(set())
    assert before["static_generations"] == {"njt": STAMP_A}
    assert [alert["id"] for alert in before["alerts"]] == ["njt-penn-platforms"]
    entry = main.app.state.alerts_cache
    health = dict(entry["health"]["njt"])
    monkeypatch.setattr(main.time, "time", lambda: TU_NOW + 5)

    async def transport(url, form, timeout_s):
        assert url != TOKEN_URL and form["token"] == "the pollers' token"
        if isinstance(given, Exception):
            raise given
        return given

    monkeypatch.setattr(njt_auth, "_httpx_post", transport)
    held = _token_state(cache)
    entry["suppressed"] = 7
    static_refresh.assign_njt(main.app, _generation_b(rows_world), now=TU_NOW)
    wire.outcome({"ferry"})
    await pollers._refresh_alerts(main.app, wire, woken=True)
    assert _token_state(cache) == held

    after = (await get("/api/alerts")).json()
    ids = [alert["id"] for alert in after["alerts"]]
    # The other systems' share of the fetch is what it always is.
    assert entry["health"]["ferry"]["last_error"]["status"] == 502
    assert entry["health"]["subway"]["fresh_at"] > health["fresh_at"]
    if becomes == "left":
        assert entry["health"]["njt"] == health
        assert entry["suppressed"] == 7, "nor is its planned work uncounted"
        assert after["alerts"] == before["alerts"]
        assert after["static_generations"] == {"njt": STAMP_A}
    elif becomes == "taken":
        assert entry["suppressed"] == 0
        assert entry["health"]["njt"]["last_error"] is None
        assert ids == (["njt-penn-platforms"] if answer == "its alerts" else [])
        assert after["static_generations"] == {"njt": STAMP_B}
    else:
        assert entry["health"]["njt"]["last_error"]["status"] == 502
        assert "getGTFS" not in entry["health"]["njt"]["last_error"]["detail"]
        assert after["static_generations"] == {"njt": STAMP_A}


async def test_a_woken_fetch_that_left_njt_out_moves_no_retention_clock_of_its(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
):
    """Its alerts retained already, by a scheduled fetch that failed: a woken fetch that leaves it
    keeps them under the same clock and the same words, and one in which every feed that was asked
    failed says so of those and of NJ Transit nothing."""
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    wire = alerts_world
    await wire.poll(set())
    retained = await wire.poll({"njt"})
    entry = main.app.state.alerts_cache
    health = dict(entry["health"]["njt"])
    assert health["retained_since"] is not None and health["last_error"] is not None
    for failed in (set(), "all"):
        wire.outcome(failed)
        await pollers._refresh_alerts(main.app, wire, woken=True)
        assert entry["health"]["njt"] == health
        assert (await get("/api/alerts")).json()["alerts"] == retained["alerts"]
    assert entry["error"]["status"] == 502
    assert all(
        block["last_error"]["status"] == 502
        for system, block in entry["health"].items()
        if system != "njt"
    )


async def test_a_woken_fetch_that_left_njt_out_of_an_unfilled_index_says_nothing_of_it(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
):
    """A process that starts in an outage: its first fetch, a scheduled one, failed for every feed,
    and nothing has decoded when an assignment starts another with no token to borrow. NJ Transit's
    block says of it what the first did, and not that it is up. Mutant: a left system passed as
    neither to the health write."""
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    wire = alerts_world
    entry = main.app.state.alerts_cache
    await wire.poll("all")
    health = dict(entry["health"]["njt"])
    assert health["last_error"]["status"] == 502 and entry["alerts"] is None
    wire.outcome("all")
    await pollers._refresh_alerts(main.app, wire, woken=True)
    assert entry["health"]["njt"] == health
    assert entry["alerts"] is None


async def test_a_woken_fetch_names_the_new_stamp_once_its_slowest_feed_has_answered(
    rows_world,  # noqa: F811
    alerts_world,  # noqa: F811
    monkeypatch,
):
    """Item 108: the server's half of Q24's window is a whole fetch. The six are asked together and
    what they brought is applied when the last of them has answered, so a feed that takes 17 of its
    20 s, failing nothing, holds every system's stamp for that long. The event loop's own clock is
    moved, so the 17 s are the deadline's: at 21 the feed has failed, which ends the wait too."""
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", await _cache_holding_a_token())

    async def borrowed_post(url, _form, _borrowed):
        return await alerts_world.njt_post(url)

    monkeypatch.setattr(njt_auth, "njt_post_borrowed", borrowed_post)
    loop = asyncio.get_running_loop()
    real_time, moved = loop.time, [0.0]
    monkeypatch.setattr(loop, "time", lambda: real_time() + moved[0])
    wire = alerts_world
    await wire.poll(set())

    async def named() -> dict:
        return (await get("/api/alerts")).json()["static_generations"]

    for generation, before, after, seconds in (
        (_generation_b(rows_world), STAMP_A, STAMP_B, 17),
        (rows_world, STAMP_B, STAMP_A, 21),
    ):
        static_refresh.assign_njt(main.app, generation, now=TU_NOW)
        wire.outcome(set())
        waiting, release = wire.hold("ferry")
        fetch = asyncio.create_task(pollers._refresh_alerts(main.app, wire, woken=True))
        await waiting.wait()
        await settle()
        assert wire.arrived["njt"], "NJ Transit has answered"
        moved[0] += seconds
        await settle()
        assert fetch.done() == (seconds > 20)
        if seconds < 20:
            assert await named() == {"njt": before}, "and is not yet named"
            release.set()
        await fetch
        assert await named() == {"njt": after}
        ok = {name: b["ok"] for name, b in (await get("/api/alerts")).json()["systems"].items()}
        assert [name for name, up in ok.items() if not up] == ([] if seconds < 20 else ["ferry"])
