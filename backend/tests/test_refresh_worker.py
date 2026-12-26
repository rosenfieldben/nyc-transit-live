"""The one refresh worker over six archives (Release 2, Step 4b; the design's 3.2 and 3.10,
"Open at the build" items 59 and 63 to 67): its timers, its queue, the cold start's handoff, the
retry of a railroad system the cold start left without a generation, a start over a cache, and
what /api/status and /healthz say of it all.

The clock is the test's, and a period is an hour as deployed: `run_until` makes each check the
worker chooses, at the instant it is due, as RefreshWorker.run does. The loop itself is driven
in the tests that are about the loop.
"""

import asyncio
import time
import types

import httpx
import pytest
import test_static_generation as njt_world
from public_world import NOW, THURSDAY, WEDNESDAY, Process, body, repacked
from test_public_refresh import NO_PLATFORM, emptied_in_place, lost
from test_static_builders import (
    ARCHIVES,
    CACHES,
    KNOWN,
    caches,  # noqa: F401
)

import main
import models
import njt_auth
import njt_static
import pollers
import public_archives
import railroad_static
import static_generations
import static_refresh
import static_shared
import warmups
from conftest import configure_njt
from feeds import njt as njt_feed
from routes import status as status_routes

pytestmark = pytest.mark.anyio

HOUR = 3600.0
WARMUPS = {
    "subway_static_status": warmups._warm_subway_static,
    "railroad_static_status": warmups._warm_railroad_static,
    "path_static_status": warmups._warm_path_static,
    "ferry_static_status": warmups._warm_ferry_static,
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def process(caches, monkeypatch, tmp_path) -> Process:  # noqa: F811
    return Process(monkeypatch, tmp_path)


@pytest.fixture
def starting(caches, monkeypatch, tmp_path) -> Process:  # noqa: F811
    """A process whose warmups have not run: nothing held, every group loading, the publishers
    serving edition one and the caches holding it."""
    process = Process(monkeypatch, tmp_path, held=())
    for group in WARMUPS:
        setattr(process.app.state, group, "loading")
    for archive in ARCHIVES:
        process.publishers.serve(
            archive, body(archive), etag=f'"{archive}-one"', last_modified=WEDNESDAY
        )
    monkeypatch.setattr(static_shared, "_stream_to_file", REAL_TRANSFER)
    monkeypatch.setattr(warmups.time, "time", process.clock)
    return process


REAL_TRANSFER = static_shared._stream_to_file


async def warm(process: Process, *groups: str) -> None:
    for group in groups or WARMUPS:
        await asyncio.wait_for(WARMUPS[group](process.app), 30)


async def run_until(process: Process, end: float) -> list[tuple[float, str, str, str | None]]:
    """Every check the worker makes by `end`: (when, archive, trigger, outcome)."""
    made = []
    for _ in range(1000):
        chosen = process.worker.next_check()
        if chosen is None or chosen[0] > end:
            process.clock.now = max(process.clock.now, end)
            return made
        when, archive, trigger = chosen
        process.clock.now = max(process.clock.now, when)
        made.append((when, archive, trigger, await process.worker.make(archive, trigger)))
    raise AssertionError("the worker never came to rest")


# ---------------------------------------------------------------------------
# The timers (item 63)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("jitter,wait", [(0.0, 3240.0), (0.5, 3600.0), (1.0, 3960.0)])
@pytest.mark.parametrize("answer", ["304", "refused", "failed", "promoted"])
async def test_the_next_check_is_the_timers_whatever_the_outcome(answer, jitter, wait, process):
    """One period from the check's END, jittered 0.9 to 1.1, and no rung after a refusal or a
    failure (Q20)."""
    process.jitter = jitter
    if answer == "refused":
        process.publishers.serve("path", b"not a zip", etag='"x"')
    elif answer == "failed":
        process.publishers.serve("path", b"", status=503)
    elif answer == "promoted":
        process.publishers.serve("path", body("path", "two"), etag='"x"')

    async def takes_nine_seconds():
        process.clock.now += 9

    process.publishers.serving["path"].before = takes_nine_seconds
    process.clock.now = NOW + 4000
    expected = {"304": "unchanged"}.get(answer, answer)
    assert await process.check("path") == expected
    record = process.record("path")
    assert record.last_checked_at == NOW + 4009
    assert record.next_check_at == NOW + 4009 + wait
    assert process.worker.next_public("path") == (NOW + 4009 + wait, "timer")


async def test_a_refused_publication_is_asked_for_once_an_hour(process):
    process.publishers.serve("ferry", b"not a zip", etag='"x"', conditional=False)
    made = [m for m in await run_until(process, NOW + 5 * HOUR) if m[1] == "ferry"]
    assert made == [(NOW + n * HOUR, "ferry", "timer", "refused") for n in range(1, 6)]
    assert process.record("ferry").consecutive_failures == 5


async def test_each_archives_failures_are_counted_apart_and_a_good_check_ends_the_count(process):
    process.publishers.serve("ferry", b"", status=503)
    process.publishers.serve("path", b"not a zip", etag='"x"')
    await run_until(process, NOW + 2 * HOUR)
    assert {a: process.record(a).consecutive_failures for a in ARCHIVES} == {
        "ferry": 2,
        "path": 2,
        "railroad_LIRR": 0,
        "railroad_MNR": 0,
        "subway": 0,
    }
    process.publishers.serve("ferry", repacked(body("ferry")), etag='"y"')
    process.publishers.serve("path", body("path", "two"), etag='"y"')
    await run_until(process, NOW + 3 * HOUR)
    assert process.record("ferry").consecutive_failures == 0
    assert process.record("path").consecutive_failures == 0
    assert process.record("ferry").last_good_at == NOW + 3 * HOUR


# The subway's fixture serves through 20270131. New York's midnights that start the first day
# with fewer than 30 days of service ahead (the monitor's band) and the day after the last.
BAND = 1_798_866_000.0  # 2027-01-02 05:00 UTC
PAST = 1_801_458_000.0  # 2027-02-01 05:00 UTC


async def test_the_validity_trigger_fires_once_at_each_crossing(process):
    """A check at once when under 30 days are left, and one when the span has passed, and the
    timer between and after."""
    held = process.held("subway")
    assert held.identity.service_through == "20270131"
    process.jitter = 0.5
    record = process.record("subway")
    record.next_check_at = BAND + 1000  # a timer check due after the crossing
    process.clock.now = BAND - 5
    assert process.worker.next_public("subway") == (BAND, "validity")
    process.clock.now = BAND
    assert await process.check("subway", "validity") == "unchanged"
    assert (record.last_check_trigger, record.next_check_at) == ("validity", BAND + HOUR)
    assert process.worker.next_public("subway") == (BAND + HOUR, "timer")
    record.next_check_at = PAST - 10  # the timer's comes first, and then the crossing's
    process.clock.now = PAST - 10
    assert process.worker.next_public("subway") == (PAST - 10, "timer")
    assert await process.check("subway") == "unchanged"
    assert process.worker.next_public("subway") == (PAST, "validity")
    process.clock.now = PAST
    await process.check("subway", "validity")
    for hour in range(1, 4):
        when, trigger = process.worker.next_public("subway")
        assert (when, trigger) == (PAST + hour * HOUR, "timer")
        process.clock.now = when
        await process.check("subway")


@pytest.mark.parametrize("outcome", ["refused", "failed"])
async def test_a_crossing_whose_check_ends_badly_does_not_fire_again(outcome, process):
    """One request at the crossing and then the timer's: marked fired by the check that answers
    it, whatever its end, or a publisher down that day would be asked without a pause."""
    known = {"status": 503} if outcome == "failed" else {"etag": '"x"', "conditional": False}
    process.publishers.serve("subway", b"not a zip", **known)
    process.clock.now = BAND - 5
    process.record("subway").next_check_at = BAND + 50 * HOUR
    made = await run_until(process, BAND + 3 * HOUR)
    assert [m for m in made if m[1] == "subway"] == [
        (BAND, "subway", "validity", outcome),
        (BAND + HOUR, "subway", "timer", outcome),
        (BAND + 2 * HOUR, "subway", "timer", outcome),
        (BAND + 3 * HOUR, "subway", "timer", outcome),
    ]


async def test_a_crossing_and_a_timer_due_together_are_one_validity_check(process):
    process.record("subway").next_check_at = BAND - 30
    process.clock.now = BAND + 30
    assert process.worker.next_public("subway") == (BAND - 30, "validity")
    await process.check("subway", "validity")
    assert process.worker.next_public("subway") == (BAND + 30 + HOUR, "timer")


def _through(process: Process, archive: str, day: str | None) -> None:
    generation = process.held(archive)
    identity = static_refresh.replace(generation.identity, service_through=day)
    process.assign_cold(static_refresh.replace(generation, identity=identity))


@pytest.mark.parametrize("through", ["20260601", None, "99991231"])
async def test_a_span_already_past_or_none_or_endless_fires_nothing(through, process):
    """PATH's has been past its span since 2026-06-01: a trigger that fired while a span was
    past would never stop for it."""
    _through(process, "path", through)
    made = [m for m in await run_until(process, NOW + 48 * HOUR) if m[1] == "path"]
    assert len(made) == 48 and {m[2] for m in made} == {"timer"}


# ---------------------------------------------------------------------------
# The queue (item 59)
# ---------------------------------------------------------------------------


async def test_the_check_due_earliest_is_made_first(process):
    for offset, archive in enumerate(("ferry", "path", "railroad_MNR", "subway", "railroad_LIRR")):
        process.record(archive).next_check_at = NOW + offset
    assert [m[1] for m in await run_until(process, NOW + 10)] == [
        "ferry",
        "path",
        "railroad_MNR",
        "subway",
        "railroad_LIRR",
    ]


def with_njt(process: Process, *, due: float, borrowed=True, raw: bytes | None = None) -> list:
    """NJ Transit held beside the five, its next check due at `due`. Returns its posts."""
    posts: list = []
    token = njt_auth.BorrowedToken("tok-1", 1)

    async def fetch(sent):
        posts.append(sent)
        return raw if raw is not None else njt_world.archive()

    process.io.borrow = lambda: token if borrowed else None
    process.io.fetch = fetch
    held = njt_static.build_njt_generation(process.njt_path)
    static_refresh.assign_njt(process.app, held, now=process.clock.now)
    process.worker.cold_start_promoted(process.app.state.static["njt"], None)
    process.app.state.njt_static_status = "ready"
    process.worker.njt.next_check_at = due
    return posts


@pytest.fixture
def njt_beside(process, tmp_path, monkeypatch):
    process.njt_path = tmp_path / "njt-live.zip"
    process.njt_path.write_bytes(njt_world.archive())
    monkeypatch.setattr(njt_static, "NJT_STATIC_ZIP", tmp_path / "njt.zip")
    return process


async def test_checks_due_together_run_nj_transits_first_and_then_in_order(njt_beside):
    process = njt_beside
    with_njt(process, due=NOW + 60)
    for archive in ARCHIVES:
        process.record(archive).next_check_at = NOW + 60
    made = await run_until(process, NOW + 60)
    assert [(m[1], m[3]) for m in made] == [
        ("njt", "unchanged"),
        ("subway", "unchanged"),
        ("railroad_LIRR", "unchanged"),
        ("railroad_MNR", "unchanged"),
        ("path", "unchanged"),
        ("ferry", "unchanged"),
    ]


async def test_nj_transits_waits_for_the_check_in_flight_and_for_no_other(njt_beside):
    """Three public checks fall due before it while one runs. Read as due when the worker
    looks, NJ Transit's is next; by the instants alone it would wait for all three."""
    process = njt_beside
    for at, archive in enumerate(("subway", "path", "ferry", "railroad_LIRR")):
        process.record(archive).next_check_at = NOW + at
    with_njt(process, due=NOW + 5)

    async def takes_ten_seconds():
        process.clock.now += 10

    process.publishers.serving["subway"].before = takes_ten_seconds
    made = await run_until(process, NOW + 11)
    assert [m[1] for m in made] == ["subway", "njt", "path", "ferry", "railroad_LIRR"]


@pytest.mark.parametrize(
    "asked_by,trigger",
    [("a decode", "timer"), ("a crossing", "validity"), ("the evidence", "behind")],
)
async def test_what_starts_nj_transits_check_at_once_goes_ahead_of_the_overdue(
    asked_by, trigger, njt_beside
):
    """ON A CLOCK THAT MOVES BETWEEN TWO READINGS, as a real one does. These checks are due at
    the instant the worker reads, not at a time written down before, and read against an
    earlier instant each was still to come: the five overdue went first, one after another."""
    process = njt_beside
    with_njt(process, due=NOW + 6 * HOUR)
    for archive in ARCHIVES:
        process.record(archive).next_check_at = NOW - 10
    state, record = process.app.state, process.worker.njt
    if asked_by == "a decode":
        record.waiting, record.next_check_at, record.next_trigger = "decode", None, "timer"
    elif asked_by == "a crossing":
        live = state.static["njt"]
        identity = static_refresh.replace(live.identity, service_through="20270110")
        state.static["njt"] = static_refresh.replace(live, identity=identity)
    else:
        record.last_check = "unchanged"
        state.njt_behind_run = njt_feed.BehindRun(since=NOW - 1, latest=NOW - 1)

    def ticking():
        process.clock.now += 1e-3
        return process.clock.now

    process.io.clock = ticking
    chosen = process.worker.next_check()
    assert chosen is not None and chosen[1:] == ("njt", trigger)


async def test_a_token_of_another_mint_is_looked_for_while_the_fives_timers_run(
    njt_beside, monkeypatch
):
    """NJ Transit's check waiting for a new mint, no train decoding and nothing due for an hour
    among the five: the cache is read again each MINT_RECHECK_S, and not at the next check."""
    monkeypatch.setattr(static_refresh, "MINT_RECHECK_S", 0.02)
    process = njt_beside
    with_njt(process, due=NOW)
    token = {"value": njt_auth.BorrowedToken("tok-1", 1)}
    posts: list = []

    async def fetch(borrowed):
        posts.append(borrowed.token)
        if borrowed.token == "tok-1":
            raise njt_auth.NjtTokenRefused("refused")
        return njt_world.archive()

    process.io.borrow = lambda: token["value"]
    process.io.fetch = fetch
    loop = asyncio.create_task(process.worker.run())
    try:
        for _ in range(500):
            if process.worker.njt.waiting == "mint":
                break
            await asyncio.sleep(0.01)
        assert process.worker.next_check()[:2] == (NOW + HOUR, "subway")
        token["value"] = njt_auth.BorrowedToken("tok-2", 2)  # minted by a poll; nothing wakes
        for _ in range(500):
            if process.worker.njt.last_check == "unchanged":
                break
            await asyncio.sleep(0.01)
    finally:
        loop.cancel()
        await asyncio.gather(loop, return_exceptions=True)
    assert posts == ["tok-1", "tok-2"]
    assert process.clock.now == NOW  # and no timer had to come due for it


async def test_nj_transits_wait_for_a_token_holds_no_other_archive_back(njt_beside):
    process = njt_beside
    posts = with_njt(process, due=NOW, borrowed=False)
    process.record("path").next_check_at = NOW + 1
    made = await run_until(process, NOW + 5)
    assert [(m[1], m[3]) for m in made] == [("njt", "deferred"), ("path", "unchanged")]
    assert posts == [] and process.worker.njt.next_check_at is None


async def test_two_archives_due_at_once_are_built_one_after_the_other(process, monkeypatch):
    """6.4's serialization case, through the worker's own loop, woken all the while by the trains
    poll's decodes: the second builder enters after the first returns."""
    events, running, most = [], [0], [0]
    for archive in ("subway", "ferry"):
        entry = public_archives.PUBLIC[archive]

        def slow(path, archive=archive, entry=entry, **more):
            running[0] += 1
            most[0] = max(most[0], running[0])
            events.append(("enters", archive))
            time.sleep(0.05)
            built = entry.build(path, **more)
            events.append(("returns", archive))
            running[0] -= 1
            return built

        monkeypatch.setitem(
            public_archives.PUBLIC, archive, static_refresh.replace(entry, build=slow)
        )
        process.publishers.serve(archive, body(archive, "two"), etag='"two"')
        process.record(archive).next_check_at = NOW
    loop = asyncio.create_task(process.worker.run())
    try:
        for _ in range(2000):
            process.worker.note_njt_decode()
            process.worker.poke()
            if process.record("ferry").last_check_trigger == "timer":
                break
            await asyncio.sleep(0.001)
    finally:
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop
    assert events == [
        ("enters", "subway"),
        ("returns", "subway"),
        ("enters", "ferry"),
        ("returns", "ferry"),
    ]
    assert most == [1]
    assert len(process.publishers.asked) == 2


async def test_the_loop_sleeps_until_the_next_check_and_wakes_for_a_handoff(starting):
    """Nothing held, the worker waits for an event; an archive handed over starts its timer."""
    process = starting
    assert process.worker.next_check() is None
    loop = asyncio.create_task(process.worker.run())
    try:
        await asyncio.sleep(0)
        CACHES["path"]().unlink()
        await warm(process, "path_static_status")
        process.record("path").next_check_at = process.clock.now
        for _ in range(2000):
            if process.record("path").last_check == "unchanged":
                break
            await asyncio.sleep(0.001)
        assert process.record("path").last_check_trigger == "timer"
        assert not loop.done()
    finally:
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop


# ---------------------------------------------------------------------------
# The cold start's handoff (item 66), and a start over a cache (item 65, Q10)
# ---------------------------------------------------------------------------


async def test_each_warmup_hands_over_what_it_assigned_as_its_first_check(starting):
    process = starting
    for archive in ARCHIVES:
        CACHES[archive]().unlink()
    process.app.state.njt_static_status = "not-configured"
    await warm(process)
    for archive in ARCHIVES:
        held, record = process.held(archive), process.record(archive)
        assert held.identity.promoted_at == NOW
        assert (record.last_check, record.last_check_trigger) == ("promoted", "cold-start")
        assert record.last_checked_at == record.last_good_at == NOW
        assert record.next_check_at == NOW + HOUR
        assert record.last_check_body_bytes is None
        assert (record.consecutive_failures, record.last_refresh_error) == (0, None)
        assert set(record.last_build_memory) == {
            "vm_rss_kb_before",
            "vm_rss_kb_after",
            "vm_hwm_kb_before",
            "vm_hwm_kb_after",
        }
        # The download's validators, so the first timer check is conditional.
        assert (held.identity.etag, held.identity.last_modified) == (
            f'"{archive}-one"',
            WEDNESDAY,
        )
        assert record.validators == (f'"{archive}-one"', WEDNESDAY)
    made = await run_until(process, NOW + HOUR)
    assert [m[1:] for m in made] == [
        (archive, "timer", "unchanged") for archive in static_generations.ARCHIVES
    ]
    assert [process.record(a).last_check_body_bytes for a in ARCHIVES] == [0] * 5


async def test_a_warmup_in_an_app_with_no_worker_hands_over_nothing(starting):
    del starting.app.state.static_refresh
    await warm(starting)
    assert sorted(starting.app.state.static) == ARCHIVES


async def test_a_start_over_a_cache_checks_each_archive_at_once_and_plainly(starting):
    """The file may be of any age, so its archive's first check is due at once, and it kept no
    validator, so that check costs one whole body; the next is conditional."""
    process = starting
    await warm(process)
    for archive in ARCHIVES:
        record = process.record(archive)
        assert record.last_check_trigger == "cold-start"
        assert (record.next_check_at, record.last_checked_at) == (NOW, NOW)
        identity = process.held(archive).identity
        assert (identity.etag, identity.last_modified) == (None, None)
    made = await run_until(process, NOW)
    assert [m[1:] for m in made] == [
        (archive, "timer", "unchanged") for archive in static_generations.ARCHIVES
    ]
    for archive in ARCHIVES:
        assert process.carried(archive) == [(None, None)]
        assert process.record(archive).last_check_body_bytes == KNOWN[archive, "one"].size
    await run_until(process, NOW + HOUR)
    assert process.carried("ferry") == [(None, None), ('"ferry-one"', WEDNESDAY)]
    assert process.record("ferry").last_check_body_bytes == 0


async def test_a_start_over_an_old_cache_takes_the_publishers_archive_at_once(starting):
    process = starting
    process.publishers.serve("subway", body("subway", "two"), etag='"two"')
    await warm(process)
    assert process.held("subway").identity.sha256 == KNOWN["subway", "one"].sha256
    await run_until(process, NOW)
    assert process.held("subway").identity.sha256 == KNOWN["subway", "two"].sha256


async def njt_starts_over_a_cache(process: Process, monkeypatch) -> static_refresh.ArchiveRefresh:
    """NJ Transit's own warmup over a usable cache, configured and sending nothing, with the
    other five's checks out of the way. Returns the record of its refresh."""
    njt_static.NJT_STATIC_ZIP.write_bytes(njt_world.archive())
    configure_njt(monkeypatch)
    monkeypatch.setattr(warmups.time, "time", process.clock)
    process.app.state.njt_static_status = "loading"
    process.clock.now = njt_world.TU_NOW
    monkeypatch.setattr(njt_static.time, "time", process.clock)

    async def no_request(url, form, timeout_s):
        raise AssertionError(f"a start over a cache sent {url}")

    with monkeypatch.context() as patched:
        patched.setattr(njt_auth, "_httpx_post", no_request)
        await asyncio.wait_for(warmups._warm_njt_static(process.app), 30)
    record = process.worker.njt
    assert process.app.state.static["njt"].identity.from_cache is True
    assert (record.last_check, record.last_check_trigger) == ("promoted", "cold-start")
    assert record.next_check_at == record.last_checked_at == njt_world.TU_NOW
    for archive in ARCHIVES:
        process.record(archive).next_check_at = None
    return record


async def test_nj_transits_start_over_a_cache_is_checked_once_there_is_a_token_to_borrow(
    njt_beside, monkeypatch
):
    """The one change to NJ Transit's path (item 65). The check due at once has no token to
    borrow yet, so it is `deferred` until there is one, as any other is, and mints nothing.
    Here the trains poll's mint is the first."""
    process = njt_beside
    record = await njt_starts_over_a_cache(process, monkeypatch)
    lent, posts = [None], []

    async def fetch(token):
        posts.append(token)
        return njt_world.archive()

    process.io.borrow, process.io.fetch = lambda: lent[0], fetch
    made = await run_until(process, njt_world.TU_NOW + 5)
    assert [m[1:] for m in made] == [("njt", "timer", "deferred")]
    lent[0] = njt_auth.BorrowedToken("tok-1", 1)  # the trains poll has decoded a body
    process.worker.note_njt_decode()
    made = await run_until(process, njt_world.TU_NOW + 5)
    assert [m[1:] for m in made] == [("njt", "timer", "unchanged")]
    assert len(posts) == 1
    assert record.next_check_at == njt_world.TU_NOW + 5 + 6 * HOUR


class NjTransit:
    """NJ Transit as the token door meets it: a mint, no active alert, and getGTFS."""

    def __init__(self, archive: bytes) -> None:
        self.archive = archive
        self.posts: list[tuple[str, str | None]] = []

    async def __call__(self, url, form, timeout_s):
        name = {
            njt_auth.NJT_TOKEN_URL: "getToken",
            njt_static.NJT_STATIC_URL: "getGTFS",
        }.get(url, "getAlerts")
        self.posts.append((name, form.get("token")))
        body = {"getToken": b'{"UserToken": "tok-1"}', "getGTFS": self.archive}.get(name, b"")
        return 200, body


async def the_alerts_poll_mints(process: Process, monkeypatch, njt: NjTransit) -> None:
    """One alerts poll of this app's, which posts through njt_auth.njt_post as the trains poll
    does and so mints where the cache is cold. The other feeds' requests are refused here."""
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    monkeypatch.setattr(njt_auth, "_httpx_post", njt)

    def refused(request):
        return httpx.Response(503, request=request)

    process.app.state.alerts_cache = main._fresh_alerts_entry()
    async with httpx.AsyncClient(transport=httpx.MockTransport(refused)) as client:
        await pollers._refresh_alerts(process.app, client)
    assert njt.posts == [("getToken", None), ("getAlerts", "tok-1")]


@pytest.mark.parametrize("lent", ["before the worker looks", "after it was deferred"])
async def test_a_token_the_alerts_poll_minted_starts_it_before_any_decode(
    lent, njt_beside, monkeypatch
):
    """WHAT IT WAITS FOR IS A TOKEN, NOT A DECODE (item 65, amended). The trains poll is not the
    only one that mints: the alerts poll posts through the same door, and the refresh borrows
    whatever token the pollers are being served. So a check due at once can run with no trains
    decoded in this process: at the worker's first look, or, deferred there, at its next, which
    a lent token does not itself bring on."""
    process = njt_beside
    record = await njt_starts_over_a_cache(process, monkeypatch)
    njt = NjTransit(njt_world.archive())
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    if lent == "after it was deferred":
        made = await run_until(process, njt_world.TU_NOW)
        assert [m[1:] for m in made] == [("njt", "timer", "deferred")]
        assert process.worker.next_check() is None, "nothing to borrow, so nothing to make"
        process.worker._wake.clear()
    await the_alerts_poll_mints(process, monkeypatch, njt)
    assert getattr(process.app.state, "njt_trip_update_body", None) is None, "no trains decoded"
    if lent == "after it was deferred":
        assert not process.worker._wake.is_set(), "the alerts poll wakes no worker"
    made = await run_until(process, njt_world.TU_NOW)
    assert [m[1:] for m in made] == [("njt", "timer", "unchanged")]
    assert njt.posts[2:] == [("getGTFS", "tok-1")], "posted once, on that token, and no mint"
    assert record.next_check_at == njt_world.TU_NOW + 6 * HOUR


async def test_a_changed_publication_met_before_any_decode_is_held_back(njt_beside, monkeypatch):
    """What that costs where NJ Transit has republished since the cache was written: the check
    has no trains to judge the new publication by, so it is held back, unjudged, and the hold's
    own rung looks again, by when the trains poll has decoded."""
    process = njt_beside
    record = await njt_starts_over_a_cache(process, monkeypatch)
    held = process.app.state.static["njt"]
    njt = NjTransit(njt_world.archive(njt_world.retitled()))
    await the_alerts_poll_mints(process, monkeypatch, njt)
    made = await run_until(process, njt_world.TU_NOW)
    assert [m[1:] for m in made] == [("njt", "timer", "held_back")]
    assert process.app.state.static["njt"] is held
    assert record.held_back_since == record.held_unjudged_since == njt_world.TU_NOW
    assert record.interlock_counts == {"trip_updates": None, "live": None, "candidate": None}
    assert njt.posts[2:] == [("getGTFS", "tok-1")]

    rung = record.next_check_at
    assert njt_world.TU_NOW < rung < njt_world.TU_NOW + 6 * HOUR
    process.app.state.njt_trip_update_body = njt_feed.TripUpdateBody(njt_world.TU, njt_world.TU_NOW)
    process.io.max_body_age_s = rung - njt_world.TU_NOW + 60
    made = await run_until(process, rung)
    assert [m[1:] for m in made] == [("njt", "timer", "promoted")]


async def test_nj_transits_cold_start_with_no_cache_waits_its_six_hours(njt_beside):
    process = njt_beside
    with_njt(process, due=0)
    process.worker.cold_start_promoted(process.app.state.static["njt"], None)
    assert process.worker.njt.next_check_at == NOW + 6 * HOUR


# ---------------------------------------------------------------------------
# The retry of one railroad system (item 64; Q20)
# ---------------------------------------------------------------------------


def _mnr_down_at_boot(process: Process) -> None:
    for system in ("LIRR", "MNR"):
        CACHES[f"railroad_{system}"]().unlink()
    process.publishers.serve("railroad_MNR", b"", status=503)


async def _settle(process: Process) -> None:
    for archive in ("subway", "path", "ferry"):
        CACHES[archive]().unlink()
    await warm(process, "subway_static_status", "path_static_status", "ferry_static_status")


@pytest.mark.parametrize(
    "jitter,tries",
    [
        # The rungs 15, 30, 60, 300 and 300, each at 0.9, 1.0 and 1.1 of itself, summed.
        (0.0, [13.5, 40.5, 94.5, 364.5, 634.5]),
        (0.5, [15.0, 45.0, 105.0, 405.0, 705.0]),
        (1.0, [16.5, 49.5, 115.5, 445.5, 775.5]),
    ],
)
async def test_a_system_that_failed_at_boot_is_tried_on_the_rungs_until_it_loads(
    jitter, tries, starting
):
    """Metro-North refused at boot and until its fifth try, LIRR serving throughout."""
    process = starting
    process.jitter = jitter
    _mnr_down_at_boot(process)
    await _settle(process)
    await warm(process, "railroad_static_status")
    lirr = process.held("railroad_LIRR")
    assert process.held("railroad_MNR") is None
    assert process.app.state.railroad_static_status == "ready"
    assert static_shared.archive_status()["railroad_MNR"]["failed_downloads"] == 1

    asked = []

    async def when():
        asked.append(pytest.approx(process.clock.now - NOW))
        if len(asked) == 5:
            process.publishers.serve("railroad_MNR", body("railroad_MNR"), etag='"back"')
            raise httpx.ConnectError("and its next answer is the archive")

    process.publishers.serving["railroad_MNR"].before = when
    process.app.state.poll_wake.clear()
    made = await run_until(process, NOW + 800)
    assert asked == tries
    # The fifth met a fault; the sixth, another 300 s on, loads it.
    assert {m[1] for m in made} == {"railroad_MNR"}
    assert static_shared.archive_status()["railroad_MNR"]["failed_downloads"] == 6
    assert process.held("railroad_LIRR") is lirr
    entry = static_refresh.archive_entries(
        process.app.state, static_shared.archive_status(), now=process.clock.now
    )["railroad_MNR"]
    assert entry["generation"] is None and "last_check" not in entry

    before = process.held("railroad_LIRR")
    recovered = await run_until(process, NOW + 1200)
    assert [m[1:] for m in recovered] == [("railroad_MNR", "cold-start", "promoted")]
    held, record = process.held("railroad_MNR"), process.record("railroad_MNR")
    assert held.identity.sha256 == KNOWN["railroad_MNR", "one"].sha256
    assert held.identity.etag == '"back"'
    assert (record.last_check, record.last_check_trigger) == ("promoted", "cold-start")
    assert record.next_check_at == pytest.approx(
        held.identity.promoted_at + HOUR * (0.9 + 0.2 * jitter)
    )
    assert record.retry_at is None
    # The memory at each end of the load that built it: the five tries before it read once each.
    assert record.last_build_memory == {
        "vm_rss_kb_before": 6,
        "vm_rss_kb_after": 7,
        "vm_hwm_kb_before": 6,
        "vm_hwm_kb_after": 7,
    }
    assert process.held("railroad_LIRR") is before
    # A first assignment ends no sleep: its first rows arrive on the next cycle.
    assert not process.app.state.poll_wake.is_set()
    assert static_shared.archive_status()["railroad_MNR"]["last_download_error"] is None


async def test_the_recovered_system_drops_none_of_the_others_live_state(starting):
    process = starting
    _mnr_down_at_boot(process)
    await _settle(process)
    await warm(process, "railroad_static_status")
    rows = {"railroad_LIRR": process.held("railroad_LIRR")}
    process.app.state.rows_generations = dict(rows)
    process.publishers.serve("railroad_MNR", body("railroad_MNR"), etag='"back"')
    await run_until(process, NOW + 15)
    assert process.held("railroad_MNR") is not None
    assert process.app.state.rows_generations == rows
    assert not static_generations.rows_are_of_another(
        process.app.state, "railroad_LIRR", process.held("railroad_LIRR")
    )


async def test_both_systems_held_leaves_the_worker_nothing_to_retry(starting):
    await warm(starting, "railroad_static_status")
    assert [starting.record(a).retry_at for a in ARCHIVES] == [None] * 5


async def test_a_retry_waits_for_the_cold_start_to_settle_and_holds_no_other_check(starting):
    """A try opens with a gate (Q25). The worker looks again rather than wait inside it."""
    process = starting
    _mnr_down_at_boot(process)
    await warm(process, "railroad_static_status", "path_static_status")
    process.record("path").next_check_at = NOW + 20
    process.publishers.asked.clear()
    process.clock.now = NOW + 15
    assert process.worker.next_check() == (NOW + 16, "railroad_MNR", "cold-start")
    process.clock.now = NOW + 20
    assert process.worker.next_check() == (NOW + 20, "path", "timer")
    assert process.publishers.asked == []
    await warm(process, "subway_static_status", "ferry_static_status")
    process.record("path").next_check_at = NOW + 4000
    for archive in ("subway", "ferry"):
        process.record(archive).next_check_at = NOW + 4000
    assert process.worker.next_check() == (NOW + 15, "railroad_MNR", "cold-start")


@pytest.mark.parametrize(
    "ends,error",
    [
        (OSError(24, "Too many open files"), "OSError"),
        (static_shared.GenerationBuildError("a derivation"), "GenerationBuildError"),
        (TimeoutError(), "TimeoutError"),
        (None, "invalid archive: the file could not be read after its gates passed"),
        ("empty", "invalid archive: the build serves no station"),
    ],
    ids=["a fault", "a build", "the attempt's deadline", "a torn file", "no station"],
)
async def test_a_try_that_ends_any_way_but_loaded_is_on_the_record(ends, error, process, caplog):
    """staged_fetch records a download that failed. What else can end a try, the worker does,
    and the log has the text of a fault the record names by its type."""
    process.app.state.static.pop("railroad_MNR")
    live = process.held("railroad_LIRR")

    async def load(system):
        assert system == "MNR"
        if isinstance(ends, Exception):
            raise ends
        if ends == "empty":
            return static_refresh.replace(live, stops={})
        return None

    process.io.load = load
    process.worker.take_over("railroad_MNR")
    process.clock.now = NOW + 15
    assert await process.check("railroad_MNR", "cold-start") is None
    record = static_shared.archive_status()["railroad_MNR"]
    assert (record["last_download_error"], record["failed_downloads"]) == (error, 1)
    assert process.held("railroad_MNR") is None
    assert process.worker.next_public("railroad_MNR") == (NOW + 45, "cold-start")
    said = [r.getMessage() for r in caplog.records if "retry failed" in r.getMessage()]
    raised = f"MNR static GTFS retry failed ({error}: {ends})"
    assert said == ([raised] if isinstance(ends, Exception) else [])


async def test_a_retry_is_under_the_cold_starts_attempt_deadline(process, monkeypatch):
    monkeypatch.setattr(main, "STATIC_ATTEMPT_DEADLINE_S", 0.01)

    async def hangs(system, build=None):
        await asyncio.Event().wait()

    monkeypatch.setattr(railroad_static, "_load_one", hangs)
    process.app.state.static.pop("railroad_MNR")
    process.worker.take_over("railroad_MNR")
    assert await process.check("railroad_MNR", "cold-start") is None
    error = static_shared.archive_status()["railroad_MNR"]["last_download_error"]
    assert error == "TimeoutError"


async def test_a_fault_in_one_system_leaves_no_load_running_beside_the_retry(starting, monkeypatch):
    """4a's known gap. An OSError in LIRR's cached check while Metro-North's download is held
    past the first rung: the attempt ends when both have, so its retry finds Metro-North's
    archive in the cache. Ended at once, it left the download running, and the retry swept its
    stage and downloaded again beside it."""
    process = starting
    CACHES["railroad_MNR"]().unlink()
    monkeypatch.setattr(main, "STATIC_RETRY_S", 0.01)
    real, faults = railroad_static.cached_archive_is_usable, [OSError(24, "Too many open files")]

    async def usable(path, validate):
        if path == CACHES["railroad_LIRR"]() and faults:
            raise faults.pop()
        return await real(path, validate)

    monkeypatch.setattr(railroad_static, "cached_archive_is_usable", usable)
    started, release = asyncio.Event(), asyncio.Event()

    async def held():
        started.set()
        await release.wait()

    process.publishers.serving["railroad_MNR"].before = held
    warming = asyncio.create_task(warm(process, "railroad_static_status"))
    await asyncio.wait_for(started.wait(), 30)
    await asyncio.sleep(0.05)  # past the first rung, 0.01 s
    assert not warming.done() and faults == []
    release.set()
    await warming
    assert len(process.carried("railroad_MNR")) == 1, "one download"
    record = static_shared.archive_status()["railroad_MNR"]
    assert (record["failed_downloads"], record["last_download_error"]) == (0, None)
    assert process.held("railroad_LIRR") and process.held("railroad_MNR")


# ---------------------------------------------------------------------------
# static-refresh-failing's arms (item 67)
# ---------------------------------------------------------------------------


def arms(process: Process, archive: str) -> tuple[str, ...]:
    return static_refresh.public_failing_arms(
        process.record(archive), process.held(archive), now=process.clock.now
    )


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_the_failures_arm_holds_from_the_third_in_a_row(archive, process):
    process.publishers.serve(archive, b"not a zip", etag='"x"', conditional=False)
    seen = []
    for _ in range(4):
        await process.check(archive)
        seen.append(arms(process, archive))
    assert seen == [(), (), ("failures",), ("failures",)]
    process.publishers.serve(archive, body(archive), etag='"y"')
    await process.check(archive)
    assert arms(process, archive) == ()


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_the_age_arm_holds_past_three_hours_and_not_at_them(archive, process):
    """Three of ITS periods, and no mint hold is left out: these checks need no token."""
    process.clock.now = NOW + 3 * HOUR
    assert arms(process, archive) == ()
    process.clock.now = NOW + 3 * HOUR + 1
    assert arms(process, archive) == ("age",)


async def test_nj_transits_age_is_judged_at_its_own_period(njt_beside):
    process = njt_beside
    with_njt(process, due=NOW + 6 * HOUR)
    for hours, expected in ((4, ()), (18, ()), (18.01, ("age",))):
        found = static_refresh.refresh_failing_arms(
            process.worker.njt, process.app.state.static["njt"], now=NOW + hours * HOUR
        )
        assert tuple(arm for arm in found if arm != "expired") == expected


async def test_no_public_archive_has_an_expired_arm(process):
    """Q12 (b) is NJ Transit's. PATH has been past its span since 2026-06-01."""
    _through(process, "path", "20260601")
    assert arms(process, "path") == ()


# ---------------------------------------------------------------------------
# /api/status and /healthz (item 67)
# ---------------------------------------------------------------------------

REFRESH_FIELDS = {
    "last_checked_at",
    "last_check",
    "last_check_trigger",
    "last_refresh_error",
    "consecutive_failures",
    "next_check_at",
    "last_build_memory",
    "last_good_at",
    "refresh_failing",
    "last_check_body_bytes",
}
NJ_TRANSITS_ALONE = {
    "held_back_since",
    "held_back_content",
    "held_unjudged_since",
    "interlock_counts",
}


@pytest.fixture
def served(process, monkeypatch):
    """The real app serving this process's state, on its clock."""
    for name in ("static", "static_refresh", "rows_generations", "njt_static_status"):
        value = getattr(process.app.state, name)
        monkeypatch.setattr(main.app.state, name, value, raising=False)
    monkeypatch.setattr(status_routes.time, "time", process.clock)
    return process


async def get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://step4b") as http:
        return await http.get(path)


async def entry(archive: str) -> dict:
    return (await get("/api/status")).json()["static_archives"][archive]


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_an_entry_says_what_the_last_check_did(archive, served):
    process = served
    cold = await entry(archive)
    assert (cold["last_check"], cold["last_check_trigger"]) == ("promoted", "cold-start")
    assert (cold["last_check_body_bytes"], cold["refresh_failing"]) == (None, [])
    assert cold["next_check_at"] == NOW + HOUR

    process.clock.now = NOW + HOUR
    await process.check(archive)
    found = await entry(archive)
    assert (found["last_check"], found["last_check_trigger"]) == ("unchanged", "timer")
    assert found["last_check_body_bytes"] == 0
    assert found["last_checked_at"] == found["last_good_at"] == NOW + HOUR
    assert found["generation"] == cold["generation"]

    process.publishers.serve(archive, b"not a zip", etag='"x"')
    process.clock.now = NOW + 2 * HOUR
    await process.check(archive)
    found = await entry(archive)
    refused = "invalid archive: not a readable zip archive (File is not a zip file)"
    assert (found["last_check"], found["last_refresh_error"]) == ("refused", refused)
    assert (found["last_check_body_bytes"], found["consecutive_failures"]) == (9, 1)
    assert found["last_good_at"] == NOW + HOUR
    assert found["generation"] == cold["generation"]

    process.publishers.serve(archive, b"", status=500)
    await process.check(archive)
    found = await entry(archive)
    assert (found["last_check"], found["last_refresh_error"]) == ("failed", "HTTPStatusError")
    assert (found["last_check_body_bytes"], found["consecutive_failures"]) == (None, 2)

    process.publishers.serve(archive, body(archive, "two"), etag='"two"', last_modified=THURSDAY)
    process.clock.now = NOW + 3 * HOUR
    await process.check(archive)
    found = await entry(archive)
    two = KNOWN[archive, "two"]
    assert (found["last_check"], found["last_refresh_error"]) == ("promoted", None)
    assert (found["last_check_body_bytes"], found["consecutive_failures"]) == (two.size, 0)
    assert found["last_promoted_at"] == found["generation"]["promoted_at"] == NOW + 3 * HOUR
    assert (found["generation"]["sha256"], found["generation"]["etag"]) == (two.sha256, '"two"')
    assert found["generation"]["last_modified"] == THURSDAY
    assert found["last_build_memory"]["vm_rss_kb_before"] is not None
    # Item 6, with the fourth field: the interlock's are null on these five always.
    assert {name for name in NJ_TRANSITS_ALONE if found[name] is not None} == set()
    assert set(found) >= REFRESH_FIELDS | NJ_TRANSITS_ALONE


async def test_a_system_with_no_generation_has_null_refresh_fields(served):
    process = served
    process.app.state.static.pop("railroad_MNR")
    process.worker.public["railroad_MNR"] = static_refresh.ArchiveRefresh()
    process.publishers.serve("railroad_MNR", b"", status=503)
    process.worker.take_over("railroad_MNR")
    CACHES["railroad_MNR"]().unlink()
    static_shared._record("railroad_MNR", promoted=False, error="HTTPStatusError")
    found = await entry("railroad_MNR")
    assert {name for name in REFRESH_FIELDS if found[name] is not None} == set()
    assert (found["generation"], found["last_download_error"], found["failed_downloads"]) == (
        None,
        "HTTPStatusError",
        1,
    )


async def test_nj_transits_entry_has_no_body_count(njt_beside, served):
    process = served
    with_njt(process, due=NOW)
    main.app.state.static["njt"] = process.app.state.static["njt"]
    await run_until(process, NOW)
    found = await entry("njt")
    assert (found["last_check"], found["last_check_body_bytes"]) == ("unchanged", None)


@pytest.mark.parametrize("archive", [*ARCHIVES, "njt"])
async def test_healthz_names_the_code_when_any_one_archive_has_an_arm(archive, njt_beside, served):
    process = served
    with_njt(process, due=NOW + 6 * HOUR)
    main.app.state.static["njt"] = process.app.state.static["njt"]
    live = process.app.state.static["njt"]
    identity = static_refresh.replace(live.identity, service_through="20270601")
    main.app.state.static["njt"] = static_refresh.replace(live, identity=identity)
    before = await get("/healthz")
    assert "static-refresh-failing" not in before.json()["degraded"]
    record = process.worker.njt if archive == "njt" else process.record(archive)
    record.consecutive_failures = 3
    answer = await get("/healthz")
    assert answer.json()["degraded"].count("static-refresh-failing") == 1
    entries = (await get("/api/status")).json()["static_archives"]
    assert {name: found["refresh_failing"] for name, found in entries.items()} == {
        name: ["failures"] if name == archive else [] for name in entries
    }
    assert len(entries) == 6
    # Never gating: it is said, and moves neither the status nor a reason for one.
    assert "static-refresh-failing" not in models.HEALTH_GATING_CODES
    said = [(a.status_code, a.json()["status"], a.json().get("reasons")) for a in (before, answer)]
    assert said[0] == said[1]


async def test_a_loss_refused_three_times_is_on_healthz_until_it_is_corrected(served):
    """The subway published with no platform that can be placed (item 75): no other check of
    this app or of its monitor says so, and the third refusal is what brings it to somebody. The
    publisher's correction is taken at the next check, and the code goes with it."""
    process = served
    live = process.held("subway")
    damaged = emptied_in_place("subway", "its platforms' places blank")
    process.publishers.serve("subway", damaged, etag='"damaged"')
    named = []
    for _ in range(3):
        process.clock.now += HOUR
        for archive in ARCHIVES:
            await process.check(archive)
        named.append("static-refresh-failing" in (await get("/healthz")).json()["degraded"])
    found = await entry("subway")
    assert (named, found["refresh_failing"]) == ([False, False, True], ["failures"])
    assert found["last_refresh_error"] == f"invalid archive: {lost(NO_PLATFORM)}"
    assert process.held("subway") is live
    process.publishers.serve("subway", body("subway", "two"), etag='"mended"')
    process.clock.now += HOUR
    assert await process.check("subway") == "promoted"
    assert "static-refresh-failing" not in (await get("/healthz")).json()["degraded"]
    assert (await entry("subway"))["refresh_failing"] == []


# ---------------------------------------------------------------------------
# NJ Transit beside them (item 59: nothing of its own changes)
# ---------------------------------------------------------------------------


async def test_nj_transits_checks_run_as_before_with_the_fives_between(njt_beside, monkeypatch):
    """Its cold start, a timer check that finds the same publication, one held back while the
    trains are not on it, and one promoted, with the five checked hourly throughout."""
    process = njt_beside
    monkeypatch.setattr(njt_static.time, "time", process.clock)
    process.clock.now = start = njt_world.TU_NOW
    for archive in ARCHIVES:
        process.assign_cold(process.held(archive))
    serving = [njt_world.archive()]
    with_njt(process, due=start + 6 * HOUR)

    async def fetch(_token):
        return serving[0]

    process.io.fetch = fetch
    first = process.app.state.static["njt"]

    made = await run_until(process, start + 6 * HOUR)
    njt = [m for m in made if m[1] == "njt"]
    assert njt == [(start + 6 * HOUR, "njt", "timer", "unchanged")]
    assert process.app.state.static["njt"] is first
    five = [m for m in made if m[1] != "njt"]
    assert len(five) == 30 and {m[3] for m in five} == {"unchanged"}

    serving[0] = njt_world.archive(njt_world.renamed_trips())
    process.publishers.serve("ferry", body("ferry", "two"), etag='"two"')
    process.clock.now = start + 12 * HOUR
    njt_world.keep_body(process.app, njt_world.TU, process.clock.now)
    made = await run_until(process, start + 12 * HOUR)
    assert [m[3] for m in made if m[1] == "njt"] == ["held_back"]
    assert [m[3] for m in made if m[1] == "ferry"] == ["promoted"]
    record = process.worker.njt
    assert record.held_back_since == start + 12 * HOUR
    assert process.app.state.static["njt"] is first
    assert record.next_check_at == start + 12 * HOUR + 600  # its rung, and not the five's timer

    serving[0] = njt_world.archive(njt_world.retitled())
    process.clock.now = start + 12 * HOUR + 600
    njt_world.keep_body(process.app, njt_world.TU, process.clock.now)
    made = await run_until(process, start + 12 * HOUR + 600)
    assert [m[1:] for m in made] == [("njt", "timer", "promoted")]
    assert process.app.state.static["njt"].stops["38"]["name"] == "A Station Renamed"
    assert record.next_check_at == start + 18 * HOUR + 600


async def test_a_fault_in_the_loop_ends_no_later_check(process, monkeypatch):
    """The loop's own fault is logged and waited out; the archives' next checks still come."""
    faults = [RuntimeError("a bug")]
    real = process.worker.next_check

    def next_check():
        if faults:
            raise faults.pop()
        return real()

    monkeypatch.setattr(process.worker, "next_check", next_check)
    process.record("path").next_check_at = NOW
    loop = asyncio.create_task(process.worker.run())
    try:
        for _ in range(2000):
            if process.record("path").last_check == "unchanged":
                break
            await asyncio.sleep(0.001)
        assert process.record("path").last_check == "unchanged"
        assert process.slept == [60.0]
    finally:
        loop.cancel()
        with pytest.raises(asyncio.CancelledError):
            await loop


def test_the_worker_keeps_a_record_for_every_archive_and_starts_with_none_due():
    app = types.SimpleNamespace(state=types.SimpleNamespace(static={}))
    worker = static_refresh.RefreshWorker(app)
    assert tuple(worker.public) == static_generations.ARCHIVES
    assert worker.next_check() is None
