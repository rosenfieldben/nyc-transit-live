"""An assignment that an alert system's stamp waits on ends the alerts poll's sleep (Release 2,
Step 4c; the design's "Open at the build", item 85).

WHY IT IS WORTH A WAKE. From the moment a system's stations are replaced, or first loaded, the page
leaves that system's stop and route alerts off its stations until /api/alerts names the generation
the stations came from (Q24). /api/alerts names it only from the server's next alerts response, so
the poll's own minute is the window's first half. Its second half is the page's own poll, and is
not this file's.

The loop driven here is the real one (pollers._poll_alerts). Its inter-cycle sleep is asyncio.sleep
of ALERT_POLL_INTERVAL_S, held here until a test lets it end, so "the next fetch did not wait for
the sleep" is read and not timed.
"""

from __future__ import annotations

import asyncio
import contextlib
import types

import pytest
from test_njt_auth import (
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
    """The real alerts loop with its fetch and its sleep in the test's hands. `fetches` is how
    many have started, `flying` how many are out now and `most` the most at once; `sleeps` how
    many times the loop reached its sleep, each of which ends when `end_sleep` is called."""

    def __init__(self, monkeypatch, app) -> None:
        self.app = app
        self.fetches = self.flying = self.most = self.sleeps = 0
        self.gates: list[asyncio.Event] = []
        self.held = False
        self.release = asyncio.Event()
        real_sleep = asyncio.sleep

        async def refresh(_app, _client) -> None:
            self.fetches += 1
            self.flying += 1
            self.most = max(self.most, self.flying)
            try:
                if self.held:
                    await self.release.wait()
            finally:
                self.flying -= 1

        async def sleep(delay, *args, **kwargs):
            if delay != pollers.ALERT_POLL_INTERVAL_S:
                return await real_sleep(delay, *args, **kwargs)
            self.sleeps += 1
            gate = asyncio.Event()
            self.gates.append(gate)
            await gate.wait()

        monkeypatch.setattr(pollers, "_refresh_alerts", refresh)
        monkeypatch.setattr(pollers.asyncio, "sleep", sleep)

    def end_sleep(self) -> None:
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
        assert (loop.fetches, loop.sleeps) == (2, 2), "one more fetch, then the ordinary sleep"
        assert not app.state.alerts_wake.is_set()
        # And one wake is one fetch: the next waits for its sleep's own end.
        await settle()
        assert loop.fetches == 2
        loop.end_sleep()
        await settle()
        assert (loop.fetches, loop.sleeps) == (3, 3)
        assert loop.most == 1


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
        # One more fetch for the three, and no sleep between the two.
        assert (loop.fetches, loop.sleeps) == (3, 2)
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


async def _an_hour_of_the_alerts_loop(
    monkeypatch, generation, *, answers, trains_poll: bool, wakes: list[int]
) -> tuple[int, int]:
    """One simulated hour of the real loop (pollers._poll_alerts), its real refresh, its real fetch
    and the process's one token cache, with NJ Transit's POSTs recorded where httpx would send them
    and an assignment of NJ Transit's schedule at each second in `wakes`. `trains_poll` puts the
    trains poll's calls through the same door every 15 s; without it NJ Transit's schedule has not
    loaded, and the trains poll asks nothing. The getToken POSTs, and the loop's fetches."""
    clock = _Clock()
    opened = clock.now
    transport = RecordingTransport(mint_responses=answers, data_responses=[(200, NJT_ALERT_FEED)])
    monkeypatch.setattr(njt_auth, "_httpx_post", transport)
    monkeypatch.setattr(njt_auth, "NJT_TOKEN_URL", TOKEN_URL)
    cache = njt_auth.TokenCache(clock=clock, wall_clock=clock.wall_clock)
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", cache)
    monkeypatch.setattr(main.app.state, "alerts_wake", asyncio.Event(), raising=False)
    monkeypatch.setattr(
        pollers,
        "httpx",
        types.SimpleNamespace(AsyncClient=lambda **_kwargs: _Holding(AlertsWire())),
    )
    real_sleep, real_refresh = asyncio.sleep, pollers._refresh_alerts
    asleep: list[tuple[float, asyncio.Event]] = []
    fetches = 0

    async def sleep(delay, *args, **kwargs):
        if delay != pollers.ALERT_POLL_INTERVAL_S:
            return await real_sleep(delay, *args, **kwargs)
        asleep[:] = [(clock.now + delay, asyncio.Event())]
        await asleep[0][1].wait()

    async def refresh(app, client):
        nonlocal fetches
        fetches += 1
        await real_refresh(app, client)

    monkeypatch.setattr(pollers.asyncio, "sleep", sleep)
    monkeypatch.setattr(pollers, "_refresh_alerts", refresh)
    events = [(opened + at, "wake") for at in wakes]
    if trains_poll:
        events += [(opened + at, "trains") for at in range(0, 3600, int(pollers.POLL_INTERVAL_S))]
    events.sort()
    loop = asyncio.create_task(pollers._poll_alerts(main.app))
    try:
        while True:
            await settle(60)
            # The next thing to happen: an event of the hour's, or the end of the loop's own sleep.
            due = asleep[0][0]
            if min([due, *(at for at, _what in events[:1])]) >= opened + 3600:
                break
            if events and events[0][0] <= due:
                at, what = events.pop(0)
            else:
                at, what = due, "sleep over"
            clock.now, clock.wall = at, NOON_EDT + (at - opened)
            if what == "wake":
                before = fetches
                static_refresh.assign_njt(main.app, generation, now=TU_NOW)
                await settle(60)
                assert fetches == before + 1, "a wake is a fetch, then"
            elif what == "trains":
                with contextlib.suppress(njt_auth.NjtAuthError):
                    await njt_auth.njt_post(URL)
            else:
                asleep[0][1].set()
    finally:
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop
    assert cache.mint_requests == transport.mints
    return transport.mints, fetches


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
    """A mint is made where no live token is held and no hold runs, whoever asks, so a fetch
    brought forward takes the next one's place: one token serves the hour, and where every mint
    fails the ladder alone spaces them (a first, then one after each hold, 600 s and 1200 s).
    Through the real loop, woken by real assignments. Mutant: the token dropped by a wake."""
    monkeypatch.setattr(njt_auth, "njt_post", REAL_NJT_POST)  # alerts_world stands in for it
    hour = {"answers": answers, "trains_poll": trains_poll}
    with monkeypatch.context() as patched:
        scheduled = await _an_hour_of_the_alerts_loop(patched, rows_world, **hour, wakes=[])
    assert scheduled == (expected, 60)
    with monkeypatch.context() as patched:
        mints, fetches = await _an_hour_of_the_alerts_loop(
            patched, rows_world, **hour, wakes=WAKES_AT
        )
    assert mints == expected
    assert fetches > 60
