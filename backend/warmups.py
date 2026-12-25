"""Background static-GTFS warmup tasks: build each static group's first generation off the
startup critical path, retrying on failure, assign it, and return.

ONE BUILD, ONE ASSIGNMENT (Release 2, Steps 1 and 4a; the design's 3.1). Each attempt makes
whole, immutable generations inside its own `try`, and static_generations.assign hands them
to the readers in one statement, so a build that raises assigns nothing and is retried on
the rungs. The status strings written here are the warmups' record of their last attempt,
for the transition log; readers derive a group's state from what is held.

Depends on main for the subway loaders and the retry constants (STATIC_RETRY_S,
STATIC_RETRY_SCHEDULE_S, STATIC_ATTEMPT_DEADLINE_S): those are the names the tests
monkeypatch on the main module (main is the composition root), so the warmups
resolve them through `main.` at call time to keep
`monkeypatch.setattr(main, "load_subway_stops", ...)` and
`main.STATIC_RETRY_S` effective after the split. The railroad/path/ferry static
modules are patched at their own module
(monkeypatch.setattr(main.ferry_static, "load_ferry_static", ...) sets it on the
shared module object), so those are imported directly.

Retry timing lives in two separate knobs that must not be conflated: the backoff
SCHEDULE (STATIC_RETRY_SCHEDULE_S, walked by _retry_delay) governs how long to
wait BETWEEN attempts, while STATIC_ATTEMPT_DEADLINE_S bounds how long a single
attempt may run. STATIC_RETRY_S is the steady-state interval AND the ceiling every
schedule rung is capped at, which is what keeps shrinking it in a test enough to
make the whole schedule instant.
"""

from __future__ import annotations

import asyncio
import logging
import random
import time
from collections.abc import Callable

from fastapi import FastAPI

import ferry_static
import main
import njt_auth
import njt_static
import path_static
import railroad_static
import static_data
import static_generations
import static_refresh
from static_generations import Generation

# Log through the "main" logger (not __name__) so the transition logs and the
# tests' caplog(logger="main") targeting are unchanged by the split.
logger = logging.getLogger("main")


def _set_static_status(
    app: FastAPI,
    field: str,
    status: str,
    exc: BaseException | None = None,
    retry_in_s: float | None = None,
) -> None:
    """Set a static group's status, logging only on a TRANSITION so a long retry
    loop (or the per-poll checks that read this) never spams the log. `field` is one
    of "subway_static_status", "railroad_static_status", "path_static_status",
    "ferry_static_status", or "njt_static_status". retry_in_s is the delay actually
    scheduled for the next attempt: the retry interval is a backoff schedule now,
    not a flat constant, so the log must report the real wait rather than the
    steady-state ceiling. Because this logs only the TRANSITION, the delay it names
    is the FIRST rung; _fail_and_wait logs each later escalation, so the whole
    schedule stays visible without one line per attempt.

    "not-configured" (NJT only, 15a) is a TERMINAL state, not a failure: it is
    logged once at INFO rather than WARNING and names no retry, because there is
    nothing to retry and nothing broken. An operator who did not mean to leave NJ
    Transit unconfigured needs to see the line; one who did must not see a
    warning about it on every deploy."""
    if getattr(app.state, field, None) == status:
        return
    setattr(app.state, field, status)
    if status == "failed":
        delay = main.STATIC_RETRY_S if retry_in_s is None else retry_in_s
        logger.warning("%s failed to load (%s); retrying in %.0fs", field, _describe(exc), delay)
    elif status == "ready":
        logger.info("%s ready", field)
    elif status == "not-configured":
        logger.info("%s not configured (%s); this system is disabled", field, _describe(exc))


def _describe(exc: BaseException | None) -> str:
    """A non-empty reason for the failure log. str(exc) is EMPTY for several
    argument-less exceptions the warmups actually hit, the important one being the
    R2 attempt deadline: str(TimeoutError()) is "", which would log a bare "failed
    to load ()" and name no cause at all. Fall back to the class name so every
    failure says something.

    str(exc) is called EAGERLY here, where the old lazy "%s" left it to the logging
    machinery, so a pathological __str__ that raises would now propagate out of
    _fail_and_wait and kill the retry loop for good. A describer that can itself
    fail is worse than a vague message, so it degrades to the class name."""
    if exc is None:
        return "unknown"
    try:
        return str(exc) or type(exc).__name__
    except Exception:
        return type(exc).__name__


def _retry_delay(attempt: int, rand: Callable[[], float] = random.random) -> float:
    """Seconds to wait before retry number `attempt` (0-based: attempt 0 is the
    wait after the FIRST failed load).

    Walks main.STATIC_RETRY_SCHEDULE_S and then holds at its final rung, applying
    +-10% jitter (see the constant's comment for why the schedule has that shape).
    `rand` is injected so a test can pin the jitter to its bounds instead of
    sampling; production uses random.random.

    Every rung is capped at main.STATIC_RETRY_S. That is not a special case: the
    schedule RISES to the steady-state interval, so no rung should ever exceed it.
    Keeping the cap live (read at call time, not baked into the tuple) is what
    preserves STATIC_RETRY_S as the single ceiling knob and the documented
    monkeypatch surface: a test that shrinks it to 0.01 shrinks every rung with
    it, so the warmup state-machine tests keep driving retries instantly."""
    return _rung(attempt) * (0.9 + 0.2 * rand())


def _rung(attempt: int) -> float:
    """The scheduled interval for retry number `attempt` BEFORE jitter: the
    schedule entry, held at the last one once the schedule runs out, capped at the
    steady-state ceiling. Separate from _retry_delay so an escalation can be
    detected by comparing rungs, which jitter would otherwise blur."""
    schedule = main.STATIC_RETRY_SCHEDULE_S or (main.STATIC_RETRY_S,)
    rung = schedule[min(max(attempt, 0), len(schedule) - 1)]
    return min(rung, main.STATIC_RETRY_S)


async def _fail_and_wait(app: FastAPI, field: str, exc: BaseException, attempt: int) -> int:
    """Record a failed warmup attempt, sleep this attempt's backoff delay, and
    return the next attempt index.

    Shared by EVERY warmup failure path so they all advance one schedule: the
    exception path (which an R2 attempt-deadline TimeoutError also takes, since
    `except Exception` catches it) and, for the single-system groups, the
    empty-result path. Routing them all through here is what keeps a timed-out
    attempt and a returned-nothing attempt indistinguishable from the retry
    loop's point of view, and keeps the transition logging in exactly one place
    (so neither path can double-log).

    Logging: _set_static_status fires only on the loading -> failed TRANSITION, so
    on its own it would report the FIRST rung (about 15s) and never speak again,
    leaving the log claiming a 15s cadence through an outage that has long since
    settled onto the 300s one. So each ESCALATION to a longer rung logs once too.
    That is bounded by the length of the schedule (a handful of lines per outage,
    then silence), which keeps the no-per-attempt-spam rule intact while making the
    real cadence honest."""
    delay = _retry_delay(attempt)
    _set_static_status(app, field, "failed", exc, retry_in_s=delay)
    # Compare the RUNGS, not the jittered delays, so jitter alone never logs.
    if attempt and _rung(attempt) > _rung(attempt - 1):
        logger.warning(
            "%s still failing (%s); backing off, next retry in %.0fs",
            field,
            _describe(exc),
            delay,
        )
    await asyncio.sleep(delay)
    return attempt + 1


def _assign(app: FastAPI, *generations: Generation, before: dict[str, int | None]) -> None:
    """Assign what an attempt built, and hand each archive to the refresh worker as its first
    `promoted` check ("Open at the build", item 66), from whose instant its timer runs; the
    warmup then returns, and the worker owns those archives. `before` is the memory read as
    the attempt began: the load builds inside it, so the reading brackets the whole attempt,
    as NJ Transit's does (Q6). A bare app with no worker (a test's) is handed nothing."""
    promoted = static_generations.assign(app, *generations, now=time.time())
    worker = getattr(app.state, "static_refresh", None)
    if worker is not None:
        memory = static_refresh.build_memory(before, static_refresh.read_memory())
        worker.cold_start_assigned(*promoted, memory=memory)


async def _warm_subway_static(app: FastAPI) -> None:
    """Build the subway's first generation (stops, route lines, station markers, the
    routes and complex indexes) in the background, retrying on the
    STATIC_RETRY_SCHEDULE_S backoff until it succeeds, then assign it. A failed attempt
    assigns nothing, so the poller keeps noting a warming 503 and /healthz reports the
    failure until a retry succeeds."""
    attempt = 0
    while True:
        try:
            # Whole-attempt deadline (see main.STATIC_ATTEMPT_DEADLINE_S). It bounds the
            # download; the build after it runs in a thread, which cannot be stopped, so
            # an expiry there is delivered once the build has ended
            # (static_shared.build_off_the_loop). A timeout raises TimeoutError, caught by
            # `except Exception` below and driven down the same failed-then-retry path.
            before = static_refresh.read_memory()
            async with asyncio.timeout(main.STATIC_ATTEMPT_DEADLINE_S):
                # The download and its gates, which ensure the archive the build reads.
                await main.load_subway_stops()
                # EVERY TABLE FROM ONE READ, and all of it off the event loop. The heavy
                # two were threaded already: shapes.txt (150,744 rows on the live
                # publication, about half a second; claude/static-rule-siblings, D5, A09's
                # next arm) and stop_times.txt (~36 MB, millions of rows). The loaders are
                # looked up on main, as this module's docstring says.
                generation = await static_data.load_subway_generation(loaders=main)
        except Exception as exc:
            attempt = await _fail_and_wait(app, "subway_static_status", exc, attempt)
            continue
        _assign(app, generation, before=before)
        _set_static_status(app, "subway_static_status", "ready")
        return


async def _warm_railroad_static(app: FastAPI) -> None:
    """Build each railroad system's first generation in the background, retrying on the
    STATIC_RETRY_SCHEDULE_S backoff. load_railroad_static is lenient per system (a
    download or parse failure for one system yields None for it, GPS-only, without
    raising), and that PARTIAL result still reaches ready: one system down is a
    real degraded state worth serving, since the other system's stops still place
    its trains, and the refresh worker tries the one that failed again from here, on
    these rungs (RefreshWorker.take_over). What does NOT reach ready is a load where
    EVERY system came back empty (below), whether that is None or a parse that yielded
    no stops: that is a
    total failure wearing a success's clothes, and it used to be marked ready and
    never retried, so a boot-time outage that cleared a minute later stayed broken
    until the next deploy. A BUILD THAT RAISES fails the whole attempt, both systems of
    it, and the rungs retry it ("Open at the build", item 49)."""
    attempt = 0
    while True:
        try:
            # Whole-attempt deadline (main.STATIC_ATTEMPT_DEADLINE_S): a backstop over
            # the per-transfer asyncio.timeout each downloader already holds, so a
            # wedged attempt cannot stall this retry loop forever. A timeout raises
            # TimeoutError, caught below and retried like any other load failure.
            before = static_refresh.read_memory()
            async with asyncio.timeout(main.STATIC_ATTEMPT_DEADLINE_S):
                loaded = await railroad_static.load_railroad_static(
                    railroad_static.build_railroad_generation
                )
        except Exception as exc:
            attempt = await _fail_and_wait(app, "railroad_static_status", exc, attempt)
            continue
        built = [generation for generation in loaded.values() if generation is not None]
        if not any(generation.stops for generation in built):
            # EVERY system failed. The loader is deliberately lenient per system and
            # never raises for this (its per-system None contract is load-bearing for
            # the single-failure case), so the AGGREGATE judgment lives here, in the
            # caller that owns the retry loop. Same shape as the PATH and ferry
            # empty-result paths below: a second failure path in the same loop,
            # routed through _fail_and_wait so it is indistinguishable from a raised
            # error or an R2 deadline timeout, and logged exactly once by the shared
            # transition guard.
            #
            # The test is EMPTINESS, not None-ness, deliberately matching those
            # siblings: a system that downloaded and parsed but yielded zero stops is
            # just as unusable as one that returned None (it places no trains and its
            # endpoint would serve [] under a one-hour cache header), so it must not
            # be the thing that rescues the group from retrying.
            attempt = await _fail_and_wait(
                app,
                "railroad_static_status",
                RuntimeError("railroad static GTFS unavailable for every system"),
                attempt,
            )
            continue
        # BOTH SYSTEMS IN ONE STATEMENT. A system the loader gave no tables for holds no
        # generation (GPS-only, never a crash), and is the refresh worker's to try again on
        # these same rungs until it holds one (F06; "Open at the build", item 64).
        _assign(app, *built, before=before)
        _set_static_status(app, "railroad_static_status", "ready")
        worker = getattr(app.state, "static_refresh", None)
        for system, archive in static_generations.RAILROADS.items():
            if loaded.get(system) is None:
                logger.warning("%s static GTFS did not load; retrying it alone", system)
                if worker is not None:
                    worker.take_over(archive)
        return


async def _warm_path_static(app: FastAPI) -> None:
    """Build PATH's first generation in the background, retrying on the
    STATIC_RETRY_SCHEDULE_S backoff. load_path_static is lenient (a download or
    parse failure yields None without raising), and PATH is a SINGLE system: unlike
    the railroad group, which reaches ready with one system None because the other
    still deserves serving, an empty PATH result means the only system failed,
    so the group stays failed and retries. That keeps the endpoint contract
    honest: while failed they serve [] under no-cache ("ask again later"), and
    ready-with-cache-headers is only ever reached with real data."""
    attempt = 0
    while True:
        try:
            # Whole-attempt deadline (main.STATIC_ATTEMPT_DEADLINE_S): the OUTER
            # ceiling layered over path_static's own per-transfer
            # asyncio.timeout(_DOWNLOAD_DEADLINE_S) (13a). Both stay: the inner bounds
            # just the download, this bounds the whole attempt. A timeout raises
            # TimeoutError, caught below and retried like any other load failure.
            before = static_refresh.read_memory()
            async with asyncio.timeout(main.STATIC_ATTEMPT_DEADLINE_S):
                generation = await path_static.load_path_static(path_static.build_path_generation)
        except Exception as exc:
            attempt = await _fail_and_wait(app, "path_static_status", exc, attempt)
            continue
        if generation is None or not generation.stops:
            attempt = await _fail_and_wait(
                app,
                "path_static_status",
                RuntimeError("PATH static GTFS unavailable or empty"),
                attempt,
            )
            continue
        _assign(app, generation, before=before)
        _set_static_status(app, "path_static_status", "ready")
        return


async def _warm_ferry_static(app: FastAPI) -> None:
    """Build the ferry's first generation in the background, retrying on the
    STATIC_RETRY_SCHEDULE_S backoff. Exactly the PATH single-system pattern: load_ferry_static
    is lenient (None on any failure, no raise), and an empty result means the
    only system failed, so the group stays failed and retries. That keeps the
    endpoint contract honest: while failed they serve [] under no-cache ("ask
    again later"), and ready-with-cache-headers is only reached with real data."""
    attempt = 0
    while True:
        try:
            # Whole-attempt deadline (main.STATIC_ATTEMPT_DEADLINE_S): a backstop over
            # ferry_static's own per-transfer asyncio.timeout, so a wedged attempt
            # cannot stall this retry loop forever. A timeout raises TimeoutError,
            # caught below and retried like any other load failure.
            before = static_refresh.read_memory()
            async with asyncio.timeout(main.STATIC_ATTEMPT_DEADLINE_S):
                generation = await ferry_static.load_ferry_static(
                    ferry_static.build_ferry_generation
                )
        except Exception as exc:
            attempt = await _fail_and_wait(app, "ferry_static_status", exc, attempt)
            continue
        if generation is None or not generation.stops:
            attempt = await _fail_and_wait(
                app,
                "ferry_static_status",
                RuntimeError("NYC Ferry static GTFS unavailable or empty"),
                attempt,
            )
            continue
        _assign(app, generation, before=before)
        _set_static_status(app, "ferry_static_status", "ready")
        return


async def _warm_njt_static(app: FastAPI) -> None:
    """Load the NJ Transit static GTFS in the background, retrying on the
    STATIC_RETRY_SCHEDULE_S backoff. The PATH/ferry single-system pattern, plus the
    one state no other group has.

    THE NOT-CONFIGURED SHORT CIRCUIT, AND WHY IT IS FIRST. NJ Transit is the only
    upstream in this app behind credentials the deployment may simply not have.
    Without this arm, an unconfigured deployment would enter the ordinary retry
    loop and stay in it forever: every attempt would fail identically, every
    failure would look like a broken upstream on /api/status, and each attempt
    would POST at a mint endpoint that allows ten calls per account per Eastern day
    (observed 2026-09-02; see njt_auth.DAILY_MINT_LIMIT, where 6 of the 10 are
    already committed on a quiet day and production shares the account). So the
    check runs BEFORE the loop, the state is its own string rather than a shade of
    "failed", and the task RETURNS rather than sleeping. Credentials cannot appear
    mid-process (they are read from the environment at boot), so there is nothing
    to wake up for.

    The check is deliberately duplicated with load_njt_static's own guard. That one
    is what makes "absent credentials reach no socket" a property of the LOADER,
    provable in a hermetic test with no app at all; this one is what keeps the app
    from spinning a retry loop around it. Neither subsumes the other, and the
    NjtNotConfigured arm below catches the case where a loader raises it from
    somewhere the pre-check could not see.

    Everything else matches the ferry warmup exactly: load_njt_static is lenient
    ({} on any failure, no raise), NJ Transit is a single system, so an empty
    result means the only system failed and the group stays failed and retries.
    """
    if not njt_auth.is_configured():
        _set_static_status(
            app,
            "njt_static_status",
            "not-configured",
            RuntimeError(njt_auth.NOT_CONFIGURED_WHY),
        )
        return
    attempt = 0
    while True:
        try:
            # Whole-attempt deadline (main.STATIC_ATTEMPT_DEADLINE_S): the OUTER
            # ceiling over njt_static's own per-transfer asyncio.timeout, so a
            # wedged attempt cannot stall this retry loop forever. For NJT that
            # attempt may contain up to three POSTs (a mint, a rejected fetch, a
            # re-mint and its retry), which is exactly the kind of multi-request
            # attempt the 300s ceiling was sized for.
            # The memory the attempt's build is read between (Q6): the load builds inside
            # it, so at a cold start the readings bracket the whole attempt, download
            # included, and the high-water mark after it holds the build's peak whatever
            # else the attempt did.
            before = static_refresh.read_memory()
            async with asyncio.timeout(main.STATIC_ATTEMPT_DEADLINE_S):
                generation = await njt_static.load_njt_static()
        except njt_auth.NjtNotConfigured as exc:
            # Belt and braces with the pre-check above. Reaching here means the
            # credentials went away between the check and the load, which no
            # supported path does; treating it as the terminal state rather than a
            # failure keeps the two answers consistent whichever one fires.
            _set_static_status(app, "njt_static_status", "not-configured", exc)
            return
        except Exception as exc:
            # A BUILDER THAT RAISES LANDS HERE (F09's NJ Transit half): the parse and the
            # build run inside load_njt_static since Step 1, so the geometry builder's
            # ValueError on a nonfinite coordinate is a failed attempt the rungs retry,
            # where it used to escape the warmup after half the tables were assigned.
            attempt = await _fail_and_wait(app, "njt_static_status", exc, attempt)
            continue
        if generation is None or not generation.stops:
            attempt = await _fail_and_wait(
                app,
                "njt_static_status",
                RuntimeError("NJ Transit static GTFS unavailable or empty"),
                attempt,
            )
            continue
        # ONE ASSIGNMENT (Release 2, Step 1; the design's 3.1): the generation readers take,
        # built whole off the loop by load_njt_static, so no reader can see one
        # publication's stops beside another's trips and a builder that raises assigns
        # nothing. The status is derived from it (static_refresh.njt_static_status); the
        # stored string is set for the log line and for the states before the first.
        promoted = static_refresh.assign_njt(app, generation, now=time.time())
        _set_static_status(app, "njt_static_status", "ready")
        # THE ARCHIVE'S FIRST `promoted` CHECK (3.9), from whose instant the refresh
        # worker's 6 h timer runs. The warmup then returns, as it always has: the worker
        # owns NJ Transit from here.
        worker = getattr(app.state, "static_refresh", None)
        if worker is not None:
            worker.cold_start_promoted(
                promoted, static_refresh.build_memory(before, static_refresh.read_memory())
            )
        return
