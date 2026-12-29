"""The switch of Release 2, Step 4a (the design's 3.1; "Open at the build", items 42, 44 and
47 to 49): the subway, each railroad, PATH and the ferry held as one generation each, made by
one assignment, with every group's status derived from what is held.

The archives are test_static_builders' two publications of each, whose digests were taken
outside the code under test, loaded by the REAL warmups from a warm cache or a canned
download. Nothing here reads an expected value off the function it checks.
"""

from __future__ import annotations

import ast
import asyncio
import threading
import time
import types
from pathlib import Path

import httpx
import njt_generations
import pytest
import test_static_generation as njt_world
from test_static_builders import (  # noqa: F401  (caches is a fixture)
    ARCHIVES,
    CACHES,
    DERIVATIONS,
    FACTS,
    KNOWN,
    ONE,
    _build,
    _tables,
    _write,
    caches,
)

import bus_static
import ferry_static
import main
import njt_static
import path_static
import railroad_static
import static_data
import static_generations
import static_refresh
import static_shared
import warmups

pytestmark = pytest.mark.anyio

BACKEND = Path(__file__).resolve().parent.parent
# An hour ahead of the real clock, so the archives these tests write, stamped by the real
# one, are never ahead of the held one.
NOW = float(int(time.time()) + 3600)

GROUPS = {
    "subway_static_status": ("subway",),
    "railroad_static_status": ("railroad_LIRR", "railroad_MNR"),
    "path_static_status": ("path",),
    "ferry_static_status": ("ferry",),
}
WARMUPS = {
    "subway_static_status": warmups._warm_subway_static,
    "railroad_static_status": warmups._warm_railroad_static,
    "path_static_status": warmups._warm_path_static,
    "ferry_static_status": warmups._warm_ferry_static,
}
# The key each group has on /api/status, and one endpoint that answers by its status; the
# other is the same path with "-routes".
SERVED = {
    "subway_static_status": ("subway_static", "/api/subway-stops"),
    "railroad_static_status": ("railroad_static", "/api/railroad-stops"),
    "path_static_status": ("path_static", "/api/path-stops"),
    "ferry_static_status": ("ferry_static", "/api/ferry-stops"),
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def bare(**state) -> types.SimpleNamespace:
    """An app that is nothing but its state, seeded as the lifespan seeds these groups."""
    seeded = {"static": {}, **dict.fromkeys(GROUPS, "loading"), **state}
    return types.SimpleNamespace(state=types.SimpleNamespace(**seeded))


@pytest.fixture
def served(monkeypatch):
    """The real app before its warmups run: nothing held, every group loading."""
    state = main.app.state
    for name, value in {
        "static": {},
        **dict.fromkeys(GROUPS, "loading"),
        "njt_static_status": "not-configured",
        "feed_cache": {
            name: main._fresh_entry()
            for name in ("buses", "subways", "railroads", "path", "ferry", "njt")
        },
    }.items():
        monkeypatch.setattr(state, name, value, raising=False)
    # The attempt's clock and rungs, both the test's.
    monkeypatch.setattr(main, "STATIC_RETRY_S", 0.001)
    monkeypatch.setattr(warmups.time, "time", lambda: NOW)
    return main.app


async def get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://step4a") as http:
        return await http.get(path)


async def warm(app, group: str) -> None:
    await asyncio.wait_for(WARMUPS[group](app), 30)


# ---------------------------------------------------------------------------
# No table lives anywhere else (item 44, Q14)
# ---------------------------------------------------------------------------

# Release 1's fields, every one of them gone.
FIELDS = frozenset(
    """
    subway_stops subway_routes subway_stations subway_station_routes subway_station_complexes
    railroad_static railroad_stops railroad_routes railroad_station_routes
    path_static path_stops path_routes path_station_routes path_station_order
    ferry_static ferry_stops ferry_routes ferry_station_routes
    """.split()
)


def _touches(source: str) -> list[str]:
    """Every read or write of one of FIELDS as an attribute: `x.name`, and getattr, setattr,
    hasattr or delattr naming it."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Attribute) and node.attr in FIELDS:
            found.append(f"{node.lineno}: {ast.unparse(node)}")
        if (
            isinstance(node, ast.Call)
            and ast.unparse(node.func).endswith(("getattr", "setattr", "hasattr", "delattr"))
            and any(isinstance(arg, ast.Constant) and arg.value in FIELDS for arg in node.args)
        ):
            found.append(f"{node.lineno}: {ast.unparse(node)}")
    return found


def test_no_app_code_reads_or_writes_a_field_the_generations_replaced():
    assert len(FIELDS) == 18
    sources = [
        *BACKEND.glob("*.py"),
        *(BACKEND / "routes").glob("*.py"),
        *(BACKEND / "feeds").glob("*.py"),
    ]
    assert {"warmups.py", "pollers.py", "main.py", "subway.py", "path.py"} <= {
        source.name for source in sources
    }, "the glob still finds the app"
    touched = {
        str(path.relative_to(BACKEND)): found
        for path in sources
        if (found := _touches(path.read_text(encoding="utf-8")))
    }
    assert touched == {}


@pytest.mark.parametrize(
    "line",
    [
        "stops = app.state.subway_stops",
        "state.path_station_order = {}",
        "getattr(app.state, 'railroad_stops', {})",
        "setattr(state, 'ferry_static', data)",
    ],
)
def test_the_scan_sees_each_way_a_field_was_touched(line):
    assert len(_touches(line)) == 1


# ---------------------------------------------------------------------------
# One assignment (item 47)
# ---------------------------------------------------------------------------


def one_and_two(tmp_path: Path, archive: str) -> tuple:
    """`archive`'s two publications, built."""
    return tuple(
        _build(archive, _write(tmp_path / f"{archive}-{edition}.zip", archive, edition))
        for edition in ("one", "two")
    )


@pytest.mark.parametrize("group", GROUPS)
async def test_a_warmup_assigns_its_generations_and_nothing_beside_them(group, caches):  # noqa: F811
    """Whole, stamped with the instant of the assignment, and the only thing written but the
    warmup's own record of its attempt."""
    app = bare()
    seeded = set(vars(app.state))
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(warmups.time, "time", lambda: NOW)
        await warm(app, group)
    assert set(vars(app.state)) == seeded
    assert sorted(app.state.static) == sorted(GROUPS[group])
    for archive in GROUPS[group]:
        generation = app.state.static[archive]
        assert _tables(generation) == ONE[archive]
        assert generation.identity.sha256 == KNOWN[archive, "one"].sha256
        assert generation.identity.promoted_at == NOW
    assert getattr(app.state, group) == "ready"
    others = [name for name in GROUPS if name != group]
    assert [getattr(app.state, name) for name in others] == ["loading"] * 3


async def test_both_railroads_are_assigned_in_one_statement(caches):  # noqa: F811
    """No reader can find one system's without the other's: the map is written once."""
    writes = []

    class Watched(dict):
        def update(self, *args, **kwargs):
            super().update(*args, **kwargs)
            writes.append(sorted(self))

        def __setitem__(self, key, value):
            super().__setitem__(key, value)
            writes.append(sorted(self))

    app = bare(static=Watched())
    await warm(app, "railroad_static_status")
    assert writes == [["railroad_LIRR", "railroad_MNR"]]


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_replacement_ends_the_poll_loops_sleep_and_a_first_assignment_does_not(
    archive, tmp_path
):
    first, second = one_and_two(tmp_path, archive)
    app = bare(poll_wake=asyncio.Event())
    static_generations.assign(app, first, now=NOW)
    assert not app.state.poll_wake.is_set()
    static_generations.assign(app, second, now=NOW + 5)
    assert app.state.poll_wake.is_set()
    assert app.state.static[archive].identity.sha256 == KNOWN[archive, "two"].sha256
    assert app.state.static[archive].identity.promoted_at == NOW + 5
    # What was handed in is not what is held: the instant is the assignment's own.
    assert first.identity.promoted_at is None and second.identity.promoted_at is None


async def test_one_railroads_first_assignment_beside_the_other_ends_no_sleep(tmp_path):
    app = bare(poll_wake=asyncio.Event())
    lirr, lirr_two = one_and_two(tmp_path, "railroad_LIRR")
    mnr, _ = one_and_two(tmp_path, "railroad_MNR")
    static_generations.assign(app, lirr, now=NOW)
    static_generations.assign(app, mnr, now=NOW)
    assert not app.state.poll_wake.is_set()
    static_generations.assign(app, lirr_two, mnr, now=NOW)
    assert app.state.poll_wake.is_set()


# ---------------------------------------------------------------------------
# The statuses (item 48)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("group", GROUPS)
async def test_a_groups_status_is_what_it_holds_and_then_what_its_warmup_recorded(
    group,
    served,
    caches,  # noqa: F811
    tmp_path,
):
    """`ready` exactly when a generation is held, whatever the stored string says, and with
    none held `failed` where the last attempt failed and `loading` otherwise: a stored
    "ready" with nothing held is `loading`. On /api/status and at both the group's
    endpoints, whose answer names a stamp where one is held and at no other time: a failed
    group's [] is under the same status and Cache-Control as a held table (item 78)."""
    key, stops = SERVED[group]

    async def reads() -> tuple:
        status = (await get("/api/status")).json()[key]
        assert static_generations.static_status(served.state, group) == status
        answers = [await get(path) for path in (stops, stops.replace("-stops", "-routes"))]
        (one, other) = [(a.status_code, a.headers.get("cache-control")) for a in answers]
        assert one == other
        for answer in answers:
            assert ("x-static-generations" in answer.headers) is (status == "ready")
        return status, *one

    for stored, expected in (
        ("loading", ("loading", 503, None)),
        ("failed", ("failed", 200, "no-cache")),
        ("ready", ("loading", 503, None)),
    ):
        setattr(served.state, group, stored)
        status, code, cached = await reads()
        assert (status, code) == expected[:2]
        if expected[2]:
            assert cached == expected[2]

    # The bare URL, revalidated since Step 4c (item 78).
    for archive in GROUPS[group]:
        generation = _build(archive, CACHES[archive]())
        served.state.static = {archive: generation}  # for the railroads, either one alone
        for stored in ("loading", "failed", "ready"):
            setattr(served.state, group, stored)
            assert await reads() == ("ready", 200, "no-cache")
    served.state.static = {archive: _build(archive, CACHES[archive]()) for archive in GROUPS[group]}
    assert await reads() == ("ready", 200, "no-cache")


async def test_healthz_reads_the_subways_derived_status(served, caches):  # noqa: F811
    """subway-static-failed: raised while its attempt has failed with nothing held, whatever
    was recorded before, and gone the moment a generation is held, with the lines it draws."""

    async def degraded() -> list[str]:
        return (await get("/healthz")).json()["degraded"]

    assert "subway-static-failed" not in await degraded()
    served.state.subway_static_status = "failed"
    assert "subway-static-failed" in await degraded()
    served.state.static = {"subway": _build("subway", CACHES["subway"]())}
    held = await degraded()
    assert "subway-static-failed" not in held
    assert "subway-lines-degraded" not in held


async def test_the_cold_start_settles_when_each_group_has_ended_its_first_attempt(tmp_path):
    """Q25's settle, which NJ Transit's first check waits on: false while any of the four
    is in its first attempt, and true once each holds a generation or has failed. A stored
    "ready" with nothing held settles nothing."""
    built = {
        archive: _build(archive, _write(tmp_path / f"{archive}.zip", archive))
        for archive in ARCHIVES
    }
    app = bare(static={"njt": njt_generations.from_tables()}, njt_static_status="ready")
    settled = static_refresh.cold_start_settled
    assert not settled(app.state)

    static_generations.assign(app, built["subway"], now=NOW)
    static_generations.assign(app, built["path"], now=NOW)
    app.state.ferry_static_status = "failed"
    assert not settled(app.state), "the railroads are still in their first attempt"
    app.state.railroad_static_status = "ready"
    assert not settled(app.state), "and a string alone does not end it"
    static_generations.assign(app, built["railroad_MNR"], now=NOW)
    assert settled(app.state), "one system held is the group's first attempt ended"

    for group, archives in GROUPS.items():
        alone = bare(static=dict(app.state.static), njt_static_status="ready")
        for name in GROUPS:
            setattr(alone.state, name, "failed")
        assert settled(alone.state)
        for archive in archives:
            alone.state.static.pop(archive, None)
        assert settled(alone.state), "a failed attempt has ended too"
        setattr(alone.state, group, "loading")
        assert not settled(alone.state), group


# ---------------------------------------------------------------------------
# /api/status (item 42 a and b; the design's 3.5 and 4.8)
# ---------------------------------------------------------------------------

REFRESH_FIELDS = (
    "last_checked_at",
    "last_check",
    "last_check_trigger",
    "last_refresh_error",
    "consecutive_failures",
    "next_check_at",
    "held_back_since",
    "held_back_content",
    "held_unjudged_since",
    "interlock_counts",
    "last_build_memory",
    "last_good_at",
    "refresh_failing",
)


async def test_a_warm_caches_archives_are_published_with_the_generation_held(
    served,
    caches,  # noqa: F811
):
    """Nothing downloaded in this process, so static_shared has recorded nothing, and still
    each of the five has its entry (4.8): the identity of the generation readers hold and the
    instant it was assigned. The refresh's fields are the refresh worker's records, null in
    this world that starts none (test_public_refresh.py has them)."""
    assert (await get("/api/status")).json()["static_archives"] == {}
    for group in GROUPS:
        await warm(served, group)
    assert static_shared.archive_status() == {}
    archives = (await get("/api/status")).json()["static_archives"]
    assert sorted(archives) == ["ferry", "path", "railroad_LIRR", "railroad_MNR", "subway"]
    for archive, entry in archives.items():
        known = KNOWN[archive, "one"]
        generation = entry["generation"]
        assert (generation["sha256"], generation["content"], generation["size"]) == (
            known.sha256,
            known.content,
            known.size,
        )
        assert generation["promoted_at"] == entry["last_promoted_at"] == NOW
        assert (
            generation["feed_version"],
            generation["service_from"],
            generation["service_through"],
        ) == FACTS[archive]
        assert (generation["etag"], generation["last_modified"]) == (None, None)
        assert entry["degraded_members"] == generation["degraded_members"] == {}
        assert (entry["last_download_error"], entry["failed_downloads"]) == (None, 0)
        assert [name for name in REFRESH_FIELDS if entry[name] is not None] == []


BUILDERS = {
    "subway_static_status": (static_data, "build_subway_generation"),
    "railroad_static_status": (railroad_static, "build_railroad_generation"),
    "path_static_status": (path_static, "build_path_generation"),
    "ferry_static_status": (ferry_static, "build_ferry_generation"),
}


@pytest.mark.parametrize("group", GROUPS)
async def test_the_instant_is_the_assignments_and_not_the_renames(
    group,
    served,
    caches,  # noqa: F811
    monkeypatch,
):
    """An ordinary cold start: the download takes the cache's place, the build takes seven
    seconds, and the generation is assigned. The entry says when readers began to hold it."""
    archives = GROUPS[group]
    for archive in archives:
        CACHES[archive]().unlink()
    clock = [NOW]
    monkeypatch.setattr(warmups.time, "time", lambda: clock[0])
    metro_north = railroad_static.RAILROAD_STATIC_URLS["MNR"]

    async def publish(url, dest, deadline_s):
        _write(dest, "railroad_MNR" if url == metro_north else archives[0])

    module, name = BUILDERS[group]
    real = getattr(module, name)
    # The railroads' two builds meet here, so both downloads are in before the clock moves.
    building = threading.Barrier(len(archives))

    def slow(*args, **kwargs):
        building.wait(30)
        clock[0] = NOW + 7
        return real(*args, **kwargs)

    monkeypatch.setattr(static_shared, "_stream_to_file", publish)
    monkeypatch.setattr(module, name, slow)
    await warm(served, group)
    entries = (await get("/api/status")).json()["static_archives"]
    for archive in archives:
        assert static_shared.archive_status()[archive]["last_promoted_at"] == NOW
        entry = entries[archive]
        assert entry["last_promoted_at"] == entry["generation"]["promoted_at"] == NOW + 7


async def test_an_entry_is_the_generation_held_and_not_the_newest_file(
    served,
    caches,  # noqa: F811
    monkeypatch,
):
    """After a download is promoted onto the cache path, the entry still names what readers
    hold, and its instant is the assignment's and not the rename's."""
    await warm(served, "ferry_static_status")
    monkeypatch.setattr(warmups.time, "time", lambda: NOW + 60)

    async def publish(url, dest, deadline_s):
        _write(dest, "ferry", "two")

    await static_shared.staged_fetch(
        "https://invalid.example/ferry.zip",
        CACHES["ferry"](),
        lambda zf: None,
        key="ferry",
        label="ferry",
        download=publish,
    )
    assert static_shared.archive_status()["ferry"]["last_promoted_at"] == NOW + 60
    entry = (await get("/api/status")).json()["static_archives"]["ferry"]
    assert entry["generation"]["sha256"] == KNOWN["ferry", "one"].sha256
    assert entry["last_promoted_at"] == entry["generation"]["promoted_at"] == NOW


async def test_a_failed_download_with_nothing_held_keeps_its_record_and_names_no_generation(
    served, monkeypatch
):
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})
    static_shared._record("path", promoted=False, error="ConnectionError")
    entry = (await get("/api/status")).json()["static_archives"]["path"]
    assert entry["generation"] is None
    assert entry["last_promoted_at"] is None
    assert entry["failed_downloads"] == 1


async def test_a_generations_degraded_member_is_the_entrys(served, caches):  # noqa: F811
    _write(CACHES["railroad_MNR"](), "railroad_MNR", stop_times=None)
    await warm(served, "railroad_static_status")
    archives = (await get("/api/status")).json()["static_archives"]
    absent = {"stop_times.txt": "stop_times.txt is absent from the publication"}
    assert archives["railroad_MNR"]["degraded_members"] == absent
    assert archives["railroad_MNR"]["generation"]["degraded_members"] == absent
    assert archives["railroad_LIRR"]["degraded_members"] == {}


async def test_a_later_downloads_degraded_member_is_not_the_held_generations(
    served,
    caches,  # noqa: F811
):
    """The record is of the last file promoted, the entry of the generation held. They part
    as soon as a file is promoted that no generation was built from."""
    await warm(served, "subway_static_status")
    static_shared._record("subway", promoted=True, degraded={"shapes.txt": "the later file's"})
    assert static_shared.archive_status()["subway"]["degraded_members"] != {}
    entry = (await get("/api/status")).json()["static_archives"]["subway"]
    assert entry["degraded_members"] == entry["generation"]["degraded_members"] == {}


# ---------------------------------------------------------------------------
# A build that raises (item 42 c, item 49)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_raise_in_a_build_assigns_nothing_reads_failed_and_is_retried(
    archive,
    served,
    caches,  # noqa: F811
    monkeypatch,
):
    """At the fork point the railroads', PATH's and the ferry's derivations ran between the
    assignments and outside the `try`: a raise left the task dead, the status `loading` for
    good and the fields part assigned (2.4.9). Now the attempt fails, both railroads of it,
    and the next rung assigns every table at once."""
    group = next(name for name, archives in GROUPS.items() if archive in archives)
    key, path = SERVED[group]
    module, name = DERIVATIONS[archive]
    real = getattr(module, name)
    broken = threading.Event()
    broken.set()
    calls = []

    def derivation(*args, **kwargs):
        calls.append(1)
        if broken.is_set():
            raise KeyError("a derivation's own fault")
        return real(*args, **kwargs)

    monkeypatch.setattr(module, name, derivation)
    task = asyncio.create_task(WARMUPS[group](served))
    try:
        for _ in range(2000):
            if len(calls) >= 3 and getattr(served.state, group) == "failed":
                break
            await asyncio.sleep(0.005)
        assert len(calls) >= 3, "the rungs go on"
        assert served.state.static == {}, "nothing assigned"
        assert (await get("/api/status")).json()[key] == "failed"
        response = await get(path)
        assert (response.status_code, response.json()) == (200, [])
        assert response.headers["cache-control"] == "no-cache"
        assert not task.done()
        broken.clear()
        await asyncio.wait_for(task, 30)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert (await get("/api/status")).json()[key] == "ready"
    assert {held: _tables(served.state.static[held]) for held in served.state.static} == {
        held: ONE[held] for held in GROUPS[group]
    }
    assert CACHES[archive]().exists(), "the archive was not at fault, so it is kept"


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_raise_in_a_second_build_leaves_the_live_generation_whole_and_served(
    archive,
    served,
    caches,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    group = next(name for name, archives in GROUPS.items() if archive in archives)
    await warm(served, group)
    live = served.state.static[archive]
    before = await get(SERVED[group][1])
    module, name = DERIVATIONS[archive]

    def raises(*args, **kwargs):
        raise KeyError("a derivation's own fault")

    monkeypatch.setattr(module, name, raises)
    second = _write(tmp_path / "second.zip", archive, "two")
    with pytest.raises((static_shared.GenerationBuildError, KeyError)):
        _build(archive, second)
    assert served.state.static[archive] is live
    assert _tables(live) == ONE[archive]
    after = await get(SERVED[group][1])
    assert (after.status_code, after.content) == (200, before.content)


async def test_a_deadline_that_expires_in_a_build_waits_for_it_before_the_retry(
    served,
    caches,  # noqa: F811
    monkeypatch,
):
    """A thread cannot be stopped, so an attempt whose deadline expires during its build ends
    when the build has: the retry never builds beside it (item 45)."""
    release = threading.Event()
    running = {"now": 0, "most": 0, "builds": 0}
    real = static_data.build_subway_generation

    def slow_once(*args, **kwargs):
        running["now"] += 1
        running["builds"] += 1
        running["most"] = max(running["most"], running["now"])
        try:
            if running["builds"] == 1:
                assert release.wait(30)
            return real(*args, **kwargs)
        finally:
            running["now"] -= 1

    monkeypatch.setattr(static_data, "build_subway_generation", slow_once)
    monkeypatch.setattr(main, "STATIC_ATTEMPT_DEADLINE_S", 0.05)
    task = asyncio.create_task(WARMUPS["subway_static_status"](served))
    try:
        await asyncio.sleep(0.4)  # eight deadlines
        assert running == {"now": 1, "most": 1, "builds": 1}
        assert served.state.subway_static_status == "loading", "the attempt has not ended"
        monkeypatch.setattr(main, "STATIC_ATTEMPT_DEADLINE_S", 30)
        release.set()
        await asyncio.wait_for(task, 30)
    finally:
        release.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    assert running == {"now": 0, "most": 1, "builds": 2}
    assert _tables(served.state.static["subway"]) == ONE["subway"]


async def test_a_build_given_up_on_is_not_logged_as_an_exception_nobody_read(caplog):
    entered, release = threading.Event(), threading.Event()

    def build():
        entered.set()
        assert release.wait(30)
        raise ValueError("the build's own fault, after its caller has gone")

    waiting = asyncio.create_task(static_shared.build_off_the_loop(build))
    await asyncio.to_thread(entered.wait, 30)
    waiting.cancel()
    await asyncio.sleep(0.01)
    assert not waiting.done(), "the await outlives the cancellation until the thread returns"
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await waiting
    await asyncio.sleep(0)
    assert "never retrieved" not in caplog.text


# ---------------------------------------------------------------------------
# NJ Transit beside them (item 47: its assignment, check and worker do not change)
# ---------------------------------------------------------------------------


async def test_njts_cold_start_timer_check_and_promotion_run_as_before_beside_the_five(
    caches,  # noqa: F811
    tmp_path,
    monkeypatch,
):
    """The five held by their real warmups, then NJ Transit's cold start, a timer check that
    finds the same publication, and one that promotes the next: the same outcomes as with
    nothing else held (test_static_generation drives them so), and not one of the five
    objects changed by any of it."""
    app = bare(
        njt_static_status="loading",
        njt_trip_update_body=None,
        njt_arrivals={},
        poll_wake=asyncio.Event(),
    )
    for group in GROUPS:
        await warm(app, group)
    five = dict(app.state.static)
    assert sorted(five) == ["ferry", "path", "railroad_LIRR", "railroad_MNR", "subway"]
    assert not app.state.poll_wake.is_set()
    assert not static_refresh.cold_start_settled(app.state), "NJ Transit's own is not ended"

    cold = njt_world.build(tmp_path, njt_world.archive(), "cold.zip")

    async def load():
        return cold

    monkeypatch.setattr(njt_static, "load_njt_static", load)
    monkeypatch.setattr(njt_static.njt_auth, "is_configured", lambda: True)
    await asyncio.wait_for(warmups._warm_njt_static(app), 30)
    held = app.state.static["njt"]
    assert held.identity.sha256 == cold.identity.sha256
    assert app.state.poll_wake.is_set(), "its first assignment still ends the sleep"
    assert static_refresh.cold_start_settled(app.state)

    monkeypatch.setattr(njt_static, "NJT_STATIC_ZIP", tmp_path / "njt.zip")
    record = static_refresh.ArchiveRefresh()
    clock = njt_world.Clock(njt_world.TU_NOW + 60)
    same = njt_world.io_for(clock, body=njt_world.archive())
    assert await static_refresh.check_njt(app, record, "timer", same) == "unchanged"
    assert app.state.static["njt"] is held

    njt_world.keep_body(app, njt_world.TU, njt_world.TU_NOW)
    retitled = njt_world.archive(njt_world.retitled())
    promoting = njt_world.io_for(clock, body=retitled)
    assert await static_refresh.check_njt(app, record, "timer", promoting) == "promoted"
    assert app.state.static["njt"].stops["38"]["name"] == "A Station Renamed"
    assert {archive: app.state.static[archive] for archive in five} == five
    assert all(app.state.static[archive] is five[archive] for archive in five)


async def test_the_lifespan_seeds_the_map_and_the_four_records_and_no_table(monkeypatch):
    """The real startup, its warmups parked: every group loading, nothing held."""

    async def parked(*args, **kwargs):
        await asyncio.Event().wait()

    for name in (*(w.__name__ for w in WARMUPS.values()), "_warm_njt_static"):
        monkeypatch.setattr(warmups, name, parked)
        if hasattr(main, name):
            monkeypatch.setattr(main, name, parked)
    monkeypatch.setattr(bus_static, "ensure_index", parked)
    for name in ("_poll_feeds", "_poll_alerts"):
        monkeypatch.setattr(main, name, parked)
    async with main.lifespan(main.app):
        state = main.app.state
        assert state.static == {}
        assert [getattr(state, group) for group in GROUPS] == ["loading"] * 4
        assert [name for name in FIELDS if getattr(state, name, None) is not None] == []
