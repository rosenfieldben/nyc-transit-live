"""Background poll loops and the per-feed refreshers.

The two _poll_* loops run for the app's lifetime (started by main's lifespan);
each _refresh_* decodes one system into the shared feed cache. A refresher takes
the app and an httpx client, records last-known-on-failure via the cache
helpers, and never raises out of the loop.

Depends on main for the feed fetchers (fetch_subway_trains, fetch_service_alerts,
...): those are the names the tests monkeypatch on the main module, so the
refreshers resolve them through `main.` at call time to keep
`monkeypatch.setattr(main, "fetch_subway_trains", ...)` effective after the
split. The non-swappable feed helpers (carry_forward_prev, match_path_identities,
merge_alert_generations, the feed-URL sets) are imported straight from feeds.
"""

from __future__ import annotations

import asyncio
import copy
import logging
import secrets
import time
from collections.abc import Callable, Iterable, Mapping
from typing import NamedTuple

import httpx
from fastapi import FastAPI
from google.protobuf.message import DecodeError

import env_seams
import main
import njt_auth
import static_generations
import static_refresh
from cache import (
    FEED_RETENTION_ENABLED,
    FEED_RETENTION_MAX_S,
    _note_failure,
    _sanitize_detail,
    _sanitize_upstream,
    fresh_alert_health,
    generation_stamp,
)
from feeds import (
    ALERT_RETENTION_MAX_S,
    FERRY_SYSTEM,
    NJT_ALERTS_SERVED_EMPTY_DETAIL,
    PATH_SYSTEM,
    RAILROAD_FEED_URLS,
    RAILROAD_FRESHNESS_SYSTEMS,
    SUBWAY_FEED_URLS,
    AllAlertFeedsFailed,
    active_alert_feeds,
    carry_forward_prev,
    combine_group_arrivals,
    combine_group_trains,
    drop_departed_rows,
    drop_expired_arrivals,
    match_path_identities,
    merge_alert_generations,
    merge_system_generations,
    new_path_identity_state,
    routes_outside_the_table,
)
from feeds import alerts as alerts_feed
from feeds import njt as njt_feed
from static_generations import STAMPED_ALERT_ARCHIVES

# Log through the "main" logger (not __name__) so records and main.py's logging
# config are unchanged by the split.
logger = logging.getLogger("main")

# The backend polls the MTA once and serves every browser client from this
# cache, so N clients never means N upstream fetches.
# Overridable (C6): the contract tier compresses every cadence so a scenario that
# has to outlive a threshold finishes in seconds instead of minutes. Unset, this is
# the prior literal.
POLL_INTERVAL_S = env_seams.seconds("POLL_INTERVAL_S", 20)

# Service alerts poll on their OWN slower loop: alerts change far more slowly than
# vehicle positions, and the subway alerts feed alone is ~400 KB, so re-pulling them
# all every 20s would be wasteful. A separate lifespan task on this cadence keeps
# the position poll lean and independent (an alert-feed outage never stalls it).
# Overridable (C6): the contract tier compresses every cadence so a scenario that
# has to outlive a threshold finishes in seconds instead of minutes. Unset, this is
# the prior literal.
ALERT_POLL_INTERVAL_S = env_seams.seconds("ALERT_POLL_INTERVAL_S", 60)
# What the alerts loop measures the rest of its minute by after a wake (item 111): monotonic, so a
# step of the wall clock moves no fetch. A name of its own, so a test drives it beside the sleep.
_alerts_clock = time.monotonic
# What a wake must leave of that minute beside ALERT_FEED_DEADLINE_S for a fetch to start (item
# 119): what a fetch takes after its last feed has answered or been given up, which that deadline
# does not bound. Measured on an eight-core Mac over loopback, the real fetch and its applying, past
# the deadline: 0.02 s where all six feeds time out, 0.11 s where one does and the other five have
# 2 MB each to decode, and 0.9 to 1.5 s more for each thread of Python busy beside it. The refresh
# worker builds in one. A cold start can build in six, 7.8 s, and a fetch that outlasts the margin
# there is _poll_alerts' to answer for.
ALERT_FETCH_MARGIN_S = 5.0

# THE INTERPRETER FLOOR IS 3.11, and C4 leans on it: asyncio.TaskGroup and
# ExceptionGroup are 3.11 builtins, as is the asyncio.timeout below that R2 added.
# Production pins 3.12 (nixpacks.toml) and both CI workflows install 3.12, so the
# floor is comfortably met; ruff.toml records it too, or the linter reports the
# group builtins as undefined names.
#
# A whole-task deadline for ONE system's refresh, applied per-child INSIDE the poll
# cycle's TaskGroup (see _poll_feeds). The httpx client timeout=30 bounds the gap
# between bytes,
# not the whole exchange, so a trickling upstream that dribbles a byte every few
# seconds can keep a single refresh alive indefinitely; and because the cycle awaits
# all five refreshers together, that one wedged refresh freezes every system's
# fetched_at with it. This is the hard ceiling on a single refresh: when it fires,
# the timeout surfaces as a TimeoutError that _bounded_refresh routes to the same
# _note_failure path every other failure takes (last-known data kept, the error
# recorded for /api/status and the R1 stale surfaces), while the other four
# refreshers finish the cycle normally.
#
# WHY 45s when the poll cadence is 20s: the deadline is deliberately generous
# relative to the cadence. The loop sleeps AFTER the cycle, so a slow-but-finishing
# refresh merely stretches the next tick a little (harmless); only a truly wedged
# refresh should ever be aborted. 45s exceeds any healthy fetch (a full subway
# multi-feed pull is low single-digit seconds) by a wide margin, so it never aborts
# a healthy-but-slow cycle during an upstream slowdown, while still guaranteeing
# every cycle is finite. This does NOT replace the httpx per-op timeout=30: that
# guards a stalled SOCKET (no bytes for 30s) and this guards a whole request that
# keeps trickling under that floor; they catch different failure shapes, so both stay.
REFRESH_DEADLINE_S = 45


async def _bounded_refresh(entry: dict, coro, mark_degraded=None) -> None:
    """Run one refresh coroutine under the whole-task REFRESH_DEADLINE_S. A timeout is
    converted here into the same last-known-on-failure record every other failure
    takes, so the cycle sees a NORMAL return for this system and the other systems
    still finish. Only TimeoutError is caught here; anything else is caught one layer
    out by _total_refresh, which is what keeps a surprise in one source from
    cancelling the other four through their shared TaskGroup (C4).

    The refreshers' only await is the upstream fetch, and everything after it (the
    entry.update, the feed_health and arrivals writes) is synchronous, so a deadline
    can only cancel the fetch, never a half-applied update: last-known state is left
    intact for _note_failure to preserve.

    THE app.state feed_health DICT IS MARKED TOO, through mark_degraded (Audit 5,
    F10). It used to be left at its last value, and the reason given was that this
    generic wrapper does not know each system's health shape. That reason was already
    obsolete when it was written: _feed_degrader knows every shape, the cycle already
    builds one per source, and _total_refresh one layer out already calls it for an
    unclassified failure. The deadline path simply never asked for it. So a tripped
    deadline recorded its 504 and flipped all eight subway envelope blocks to
    ok: false while /api/status reported subway_feeds 8 of 8 healthy and /healthz
    answered 200 with an empty degraded list, which is the one signal a watcher
    outside the process actually reads. The audit's control arm reported 0 of 8
    through the very same hook, so this is a call site rather than new machinery.

    mark_degraded stays OPTIONAL because two callers have nothing to mark: the tests
    that drive this wrapper directly to pin the entry-level contract, and any future
    source with no health dict. None is a no-op, exactly as it is in _total_refresh.

    THE C2 BLOCK IS NOT IN THAT EXEMPTION, and used to be by omission. A timeout
    lands HERE rather than in any refresher's own error handling, so the three
    envelopes that publish per-system freshness (subways, railroads and, since 15b,
    njt) kept serving `ok: true` beside retained data whenever a refresh was
    killed by this deadline. That is the same dishonesty the classified failure
    paths were fixed for: retention is only honest when the retained data is drawn
    AS stale, and a block still claiming ok is what turns dimmed last-known trains
    into ghost trains at full opacity.

    NJ TRANSIT IS THE MOST EXPOSED SOURCE TO THIS PATH, which is why 15b is where
    it surfaced. njt_auth.njt_post's worst case is four requests at
    REQUEST_TIMEOUT_S each (mint, POST, re-mint, POST) = 120s, and since Audit 6
    its ordinary worst case is three (POST, re-mint, POST) = 90s; either is
    comfortably past this 45s deadline, so a slow-but-alive RailData reliably
    arrives here rather than at _refresh_njt's own handler.

    _mark_all_systems_failed is generic (it walks whatever entry["systems"] holds
    and is a no-op when there is none), so it is safe for every source including
    the ones with no such block."""
    try:
        async with asyncio.timeout(REFRESH_DEADLINE_S):
            await coro
    except TimeoutError:
        _mark_all_systems_failed(entry)
        _note_failure(
            entry,
            504,
            f"Upstream did not complete within the {REFRESH_DEADLINE_S}s refresh "
            "deadline; keeping last-known data.",
        )
        # F10. The degrader marks the app.state health dict AND the per-system block;
        # the block is already marked above, and marking it twice is idempotent. The
        # call is not folded into the degrader because _mark_all_systems_failed must
        # still run for a caller that passes none.
        if mark_degraded is not None:
            mark_degraded()


# How many upstream feeds each source fans out over, for the health surface an
# unclassified failure has to mark. Buses are absent on purpose: that source
# publishes no per-feed health dict, so there is nothing to mark beyond its error.
_FEED_HEALTH_TOTALS = {"subways": len(SUBWAY_FEED_URLS), "railroads": len(RAILROAD_FEED_URLS)}
_SINGLE_FEED_HEALTH = {"path": PATH_SYSTEM, "ferry": FERRY_SYSTEM, "njt": njt_feed.SYSTEM}
# The systems each board family's poll tries, for the never-decoded block a failed first
# poll writes (Amendment 1, Q10; _mark_all_systems_failed). The subway joined the four
# families Q10 named by the ruling of 2026-11-08 ("and the subway"), so a subway board
# answers a total first-poll failure with a block for every expected group, not a 502.
_BOARD_SYSTEMS = {
    "subways": tuple(SUBWAY_FEED_URLS),
    "railroads": tuple(RAILROAD_FEED_URLS),
    "path": (PATH_SYSTEM,),
    "ferry": (FERRY_SYSTEM,),
    "njt": (njt_feed.SYSTEM,),
}


def _feed_degrader(app: FastAPI, name: str, entry: dict):
    """The per-source "mark everything down" hook handed to _total_refresh.

    Built HERE, at the cycle, because the shape is per source: the subway fans out
    over eight feed groups, the railroad over two, PATH and ferry over one each, and
    the bus feed publishes no health dict at all. It marks the same two surfaces every
    classified failure path in this module marks by hand: the app-state health dict
    and, where the envelope has one, the per-system block C2 publishes.
    """

    def mark() -> None:
        if name in _FEED_HEALTH_TOTALS:
            total = _FEED_HEALTH_TOTALS[name]
            urls = SUBWAY_FEED_URLS if name == "subways" else RAILROAD_FEED_URLS
            setattr(
                app.state,
                f"{name[:-1]}_feed_health",  # subways -> subway_feed_health
                {"total": total, "ok": 0, "failed": sorted(urls)},
            )
        elif name in _SINGLE_FEED_HEALTH:
            label = _SINGLE_FEED_HEALTH[name]
            setattr(app.state, f"{name}_feed_health", {"total": 1, "ok": 0, "failed": [label]})
        # The per-system freshness block, where this envelope has one. Same helper the
        # total-failure paths use, so a rider sees the same dimming either way, and the
        # same never-decoded block for a board family whose first poll this was (Q10).
        _mark_all_systems_failed(
            entry, _BOARD_SYSTEMS.get(name, ()), route_coverage=name == "subways"
        )
        # And the kept rows whose time has passed (Q9), which a refresher's own failure
        # arms prune and a deadline or an unclassified failure never reaches.
        _drop_departed_kept_rows(app, name)

    return mark


async def _total_refresh(name: str, entry: dict, coro, mark_degraded=None) -> None:
    """Run one source's refresh so it CANNOT raise into the poll cycle (C4).

    THE CONTRACT: a child's failure is that SYSTEM'S failure, never the cycle's.
    With this in place the cycle's own exceptions are exclusively cancellation and
    bugs in the cycle plumbing itself, which is what lets the cycle join every child
    under a TaskGroup without one source's surprise taking down the generation.

    Every refresher already routes its EXPECTED failures itself (an upstream error,
    a config error, an undecodable body) and _bounded_refresh routes the deadline.
    What reaches here is the unexpected: a shape no handler names. Recording it as
    this system's failure is strictly better than the pre-C4 behavior, where it
    escaped into the cycle handler and was logged with no cache entry marked at all,
    so /api/status showed that source as fine while it silently stopped updating.

    CancelledError IS RE-RAISED, and that ordering is load-bearing. Shutdown cancels
    the poll task, the TaskGroup cancels its children, and a child that swallowed the
    cancellation would hang the group and then the lifespan. It is a BaseException in
    3.8+, so `except Exception` below would not catch it anyway; naming it explicitly
    is a guard against anyone widening that clause later.

    BUT NOT EVERY CancelledError IS OUR SHUTDOWN, and the difference matters because
    a TaskGroup DISCARDS a child that ends cancelled: no error, no log, the cycle
    reports success and sleeps. So a refresher (or a library under it) that raises a
    bare CancelledError while nobody asked it to would silently stop polling that
    system forever, with the cache showing no error at all. Task.cancelling() is the
    discriminator the runtime gives us: nonzero exactly when a cancellation was
    actually requested of this task. When it is zero the cancellation is spurious and
    gets recorded like any other unclassified failure; it is re-raised either way,
    because swallowing a real one is the worse mistake.

    mark_degraded IS NOT OPTIONAL POLISH. Recording entry["error"] alone leaves every
    PER-SYSTEM surface claiming health: /api/status builds degraded_systems from the
    per-system last_error and never looks at entry["error"], C2's blocks keep
    reporting ok: true so the client will not dim, and the contract monitor reads
    neither. An unclassified failure would therefore stop a system polling while every
    operator surface stayed green, which is the exact false-green this audit arc
    exists to remove. The hook comes from the CALLER because only it knows the shape:
    a generic wrapper cannot know that the subway has eight groups and the ferry has
    one (this is the same reasoning _bounded_refresh documents for leaving health
    alone, and the reason that decision is revisited here rather than copied).
    """
    try:
        await coro
    except asyncio.CancelledError:
        task = asyncio.current_task()
        if task is None or task.cancelling() == 0:
            logger.exception("%s refresh raised CancelledError with no cancellation pending", name)
            _note_failure(entry, 500, f"Internal error refreshing {name} (CancelledError)")
            if mark_degraded is not None:
                mark_degraded()
        raise
    except Exception as exc:
        # 500, not 502: 502 means "the upstream misbehaved", and by construction this
        # is a failure nobody classified, which is far more likely to be ours.
        #
        # THE TYPE, NOT THE MESSAGE. This detail is served publicly by /api/status and,
        # while a cache has never filled, by the feed endpoint itself, and str(exc) of
        # an arbitrary exception is arbitrary text: a filesystem path, a config value,
        # a chunk of upstream body. _sanitize_upstream only strips URLs, which is the
        # right tool for an httpx error and not for this. The class name says as much
        # as a reader outside the logs can act on, cannot be empty (which
        # `f"...: {exc}"` can), and the full exception with its traceback is one line
        # above in the log.
        logger.exception("%s refresh failed unexpectedly", name)
        _note_failure(entry, 500, f"Internal error refreshing {name} ({type(exc).__name__})")
        if mark_degraded is not None:
            mark_degraded()


async def _refresh_buses(app: FastAPI, client: httpx.AsyncClient) -> None:
    entry = app.state.feed_cache["buses"]
    try:
        data, feed_timestamp = await main.fetch_vehicle_positions(client)
    except RuntimeError as exc:
        # Missing/placeholder API key: a configuration problem, not a 500.
        _note_failure(entry, 503, str(exc))
        return
    except httpx.HTTPError as exc:
        _note_failure(entry, 502, f"Upstream MTA feed error: {_sanitize_upstream(exc)}")
        return
    except DecodeError:
        # HTTP 200 with a non-protobuf body (CDN error page, maintenance HTML).
        _note_failure(entry, 502, "Upstream bus feed returned undecodable data")
        return
    entry.update(data=data, fetched_at=time.time(), feed_timestamp=feed_timestamp, error=None)


def _merge_feed_systems(
    entry: dict,
    prev_by_system: dict,
    fresh_by_system: dict,
    failed_systems: list[str],
    now: float,
    retain: bool | None = None,
) -> tuple[dict, dict[str, float]]:
    """Merge one poll's per-system data with the previous poll's, retaining a
    failed system's data (C2). Thin glue over the pure merge_system_generations:
    it threads the retention clock out of the cache entry and stores this poll's
    by-system data back under prev_key for the next poll to retain from.

    Called once per kind of data (trains, arrivals), each handed ITS OWN previous
    generation, because the two live in different places: trains in the cache
    entry, arrivals in the app-state index the endpoint reads. Both return the same
    retained_since, because the retention clock is a property of the SYSTEM rather
    than of the data kind: it is threaded from entry["systems"], written once.
    Gating one kind on the other's result was a bug worth naming here, since it
    reads plausible: a system with no retained TRAINS (it had none running, or the
    process just started) would have had its arrivals dropped as if the cap had
    fired, even though its retention had never begun.

    THE RETAINED DATA IS DEEP-COPIED. carry_forward_prev mutates the train dicts
    it is handed (it writes prev_* anchors in place), and retained trains come
    straight out of the entry that a previous response already serialized. Without
    the copy this poll would be editing objects an earlier response handed out,
    and the retained trains would silently acquire fresh anchors on every poll
    they survived, which is the opposite of frozen.
    """
    # Resolved HERE, not as a parameter default: a default binds at definition time,
    # so the flag's value would be frozen at import and no override could reach it.
    if retain is None:
        retain = FEED_RETENTION_ENABLED
    prev_retained = {
        system: block["retained_since"]
        for system, block in (entry.get("systems") or {}).items()
        if block.get("retained_since") is not None
    }
    merged, retained_since = merge_system_generations(
        fresh_by_system,
        prev_by_system if retain else {},
        failed_systems,
        prev_retained,
        now,
        FEED_RETENTION_MAX_S,
    )
    failed = set(failed_systems)
    merged = {
        system: (copy.deepcopy(items) if system in failed else items)
        for system, items in merged.items()
    }
    return merged, retained_since


def _mark_all_systems_failed(
    entry: dict, systems: Iterable[str] = (), *, route_coverage: bool = False
) -> None:
    """Flip every per-system `ok` to False after a TOTAL poll failure.

    The total-failure paths return early, keeping the whole last-known envelope
    (pre-C2 behavior, deliberately unchanged), so without this the per-system block
    that envelope carries still reports ok: True for every system when not one of
    them decoded. The aggregate error and the frozen aggregate fetched_at already
    say the poll failed; this makes the per-system half say it too, which is the
    half the client reads.

    Each system's fetched_at is left alone: it is already honest ("this system's
    data is from then"), and a total outage does not change when the data was
    fetched. retained_since is left alone because no merge ran on this path, and
    restarting that clock here would be the same defect the write-ordering comments
    in the refreshers guard against.

    `systems` NAMES THE SYSTEMS A FAILED POLL TRIED, and each one with no block yet gets
    the block of a system that has NEVER DECODED (Amendment 1, Q10): fetched_at null,
    feed_timestamp null, ok false, written by _system_freshness like every other block.
    That block is what lets a single-system board, a railroad board with both railroads
    failing, and (since the ruling of 2026-11-08) a subway board whose every group failed,
    answer a failed first poll with a 200 board saying so rather than the recorded 502
    (cache._require_filled_cache). A caller whose poll never ran (a static group still
    loading, NJ Transit not configured) passes none: with no block there is nothing to
    correct, and the warming cache serves 503 (or the recorded error) rather than an
    envelope.
    """
    for block in (entry.get("systems") or {}).values():
        block["ok"] = False
    missing = [system for system in systems if system not in (entry.get("systems") or {})]
    if missing:
        # `route_coverage` is the subway's: its blocks list the routes their drawn trains
        # cover, [] for a group with nothing drawn, where null means an envelope that does no
        # route coverage at all (_system_freshness's `routes`).
        entry["systems"] = {
            **(entry.get("systems") or {}),
            **_system_freshness(
                None, missing, missing, {}, time.time(), {} if route_coverage else None
            ),
        }


def _note_first_attempt(entry: dict) -> None:
    """Record, once, when this process first tried this family's realtime poll.

    THE CLOCK A NEVER-DECODED SYSTEM IS AGED BY on /healthz's observations-qualified
    (Amendment 1's Q5; routes/status.py _dark_past_the_operator_band). Such a system's
    block has no fetched_at, and its retained_since starts over after the retention cap (the
    2026-10-12 record's H4), so neither says how long it has been dark. This is written on
    the first attempt and never again: nothing resets it, the cap included, so it counts
    from that attempt for the life of the process. Kept in the cache entry beside the
    blocks rather than in them, so no envelope serves it, and set where each refresher is
    about to fetch: a poll held back by a static group still loading, or by NJ Transit not
    being configured, tried nothing.
    """
    entry.setdefault("first_attempt_at", time.time())


# THE ARRIVALS INDEXES EACH FAMILY KEEPS WHOLE ON A TOTAL FAILURE, which Amendment 1's Q9
# prunes. PATH, the ferry and NJ Transit keep their last decode on every failed poll, and
# the railroads and the subway on a TOTAL failure return before any merge; none of them
# ran drop_expired_arrivals, so a departed train was served as `reported`, counting down
# to "now", for as long as the outage lasted (A1.2 measured an NJ Transit row reading
# "as of 4h ago departs now"). The subway joined Q9's four by the ruling of 2026-11-08
# ("and the subway"), with both its indexes: the combined one its boards read and the
# per-group one membership and /healthz read. Each index is named with whether it is keyed
# by system, since a keyed index keeps every system's key, emptied, and a flat one does not.
_KEPT_ARRIVALS = {
    "subways": (("subway_arrivals", False), ("subway_arrivals_by_system", True)),
    "railroads": (("railroad_arrivals", True),),
    "path": (("path_arrivals", False),),
    "ferry": (("ferry_arrivals", False),),
    "njt": (("njt_arrivals", False),),
}


def _drop_departed_kept_rows(app: FastAPI, name: str) -> None:
    """Prune the rows a failed poll kept for `name` whose time has passed (Q9), by
    feeds.row_departed's rule with its zero grace: the same rule drop_expired_arrivals
    applies to a retaining family's failed system. RETENTION IS UNCHANGED: nothing that has
    not departed is dropped, and every kept row keeps its provenance and its clock. So an
    outage empties these boards into the four states Amendment 1 defines, the way a
    retaining family's partial failure always has.

    Called on every TOTAL failure: by each of the five refreshers' own failure arms, and
    by _feed_degrader for the deadline and an unclassified failure, which never reach
    them. A no-op for any other source. A per-system index keeps its system keys
    (drop_expired_arrivals over every system), because an ABSENT system key means "the
    merge removed it" to /healthz's dropped rung (routes/status.py's _was_dropped); a flat
    index is pruned whole.
    """
    now = time.time()
    for index, by_system in _KEPT_ARRIVALS.get(name, ()):
        kept = getattr(app.state, index, None) or {}
        if by_system:
            setattr(app.state, index, drop_expired_arrivals(kept, now, kept))
        else:
            setattr(app.state, index, drop_departed_rows(kept, now))


def _routes_by_system(data_by_system: dict[str, list[dict]]) -> dict[str, list[str]]:
    """Which route ids each system's SERVED data covers (C2 PR2, subway only).

    The client needs this to point a stale system's block at the markers it
    describes: a subway train carries a route_id and nothing naming its feed group,
    so without the mapping the client could know the ACE group is stale and still
    have no way to dim its trains. Derived from the by-group partition the poller
    already holds rather than from a hand-maintained table, so it cannot drift from
    SUBWAY_FEED_URLS, and it stays true for retained data (a carried-forward group
    still lists its routes; one the cap has emptied lists none, which is right
    because it has no markers left). The route-to-group table Amendment 1 added
    (feeds.SUBWAY_ROUTE_GROUPS) answers another question, which groups a station
    expects, and this does not read it.

    Sorted for a stable payload. A train with no route_id contributes nothing.
    """
    return {
        system: sorted({train["route_id"] for train in trains if train.get("route_id")})
        for system, trains in data_by_system.items()
    }


def _system_freshness(
    prev: dict | None,
    all_systems: Iterable[str],
    failed_systems: list[str],
    retained_since: dict[str, float],
    now: float,
    routes: dict[str, list[str]] | None = None,
    feed_timestamps: dict[str, float | None] | None = None,
    positions: dict[str, dict[str, int]] | None = None,
) -> dict[str, dict]:
    """Build the per-system freshness block published in the aggregate envelope.

    fetched_at is THIS SYSTEM'S last poll that decoded, so it freezes while the
    system is failing while the envelope's own fetched_at keeps advancing; that
    divergence is the entire signal (see THE PER-SYSTEM RULE in cache.py). Shape
    matches models.SystemFreshness, and deliberately carries no error text: `ok`
    plus the age are the whole public signal, and sanitized detail stays on
    /api/status.

    feed_timestamp is THIS SYSTEM'S OWN CONTENT TIME (contract 6.1), and it is the
    field without which the audit's acceptance case cannot be written: every other
    key here describes OUR relationship with the provider, so a system can report
    ok=True with a fetched_at one second old while serving ten minute old content,
    which is exactly what F03 measures. It follows the same last-known rule as
    fetched_at above, and for the same reason: a failed system's frozen content time
    is informative, and blanking it would turn a real outage into an unknown, which the
    page reads as no lag at all (helpers.js, systemLag). The railroad envelope keeps its
    own clock by the same rule, for /healthz (see the comment at _refresh_railroads).

    NULL IS A REAL ANSWER HERE. A system whose header is not a usable freshness
    signal reports None rather than a number that would mislead. Metro-North is the
    standing case and the exclusion is NOT restated here: the railroad producer records
    MNR with None whenever it decodes (feeds.RAILROAD_FRESHNESS_SYSTEMS does not admit
    it), so this function never learns MNR has a header at all, and never mistakes the
    exclusion for a failure either (contract 3.5's membership clause).

    `routes` is the optional per-system route coverage (see _routes_by_system);
    only the subway passes it, because only its entities lack a system name of
    their own. A system missing from the mapping publishes an EMPTY list rather
    than null: null means "this envelope does not do route coverage at all" (the
    railroad and alerts blocks), and the client's fail-safe for that is to dim on
    the source's worst system, which would be wrong here.

    `positions` is the railroad's per-system position-ladder counts (contract 6.3),
    under the same last-known rule as feed_timestamp: a system present in the mapping
    decoded this poll and publishes its counts, and one absent from it did not, so it
    keeps the counts it last published rather than blanking them. Only the railroad
    passes it. Without it a block carries no counts and serves null, which is the
    model's answer for a system with no ladder.
    """
    failed = set(failed_systems)
    previous = prev or {}
    fresh_timestamps = feed_timestamps or {}
    blocks: dict[str, dict] = {}
    for system in all_systems:
        was = previous.get(system) or {}
        # THE SAME LAST-KNOWN RULE AS fetched_at, AND THE TWO REASONS A VALUE CAN BE
        # MISSING ARE NOT THE SAME ONE. A system ABSENT from the map did not decode
        # this poll, so it keeps the content time it last reported rather than
        # blanking it. A system PRESENT with a None value decoded and sent no usable
        # header (none at all, or one the policy excludes, as Metro-North's), which is
        # a fact about this poll and must be published as None: carrying the
        # previous poll's number forward there would age it by one interval every
        # interval, without bound, while the feed looked healthy. The producers
        # encode the difference deliberately (feeds/subway.py records a key for every
        # group that decoded, and feeds/railroad.py for every system since Amendment
        # 1's A10 repair), and reading it with .get() would throw it away.
        if system in fresh_timestamps:
            content_at = fresh_timestamps[system]
        else:
            content_at = was.get("feed_timestamp")
        blocks[system] = {
            # A failed system keeps its last decode time; a healthy one stamps now.
            "fetched_at": was.get("fetched_at") if system in failed else now,
            "feed_timestamp": content_at,
            "ok": system not in failed,
            "retained_since": retained_since.get(system),
            "routes": None if routes is None else routes.get(system, []),
        }
        if positions is not None:
            blocks[system]["positions"] = (
                positions[system] if system in positions else was.get("positions")
            )
    return blocks


async def _refresh_subways(app: FastAPI, client: httpx.AsyncClient) -> None:
    entry = app.state.feed_cache["subways"]
    # THE GENERATION IS TAKEN ONCE, HERE, BEFORE THE AWAIT (the design's reader rule, 3.1),
    # as in every poll below and as _refresh_njt says why: a swap while this poll awaits its
    # feeds leaves it decoding under the generation it took.
    generation = static_generations.subway(app.state)
    if generation is None or not generation.stops:
        # Static GTFS not ready yet (still loading, or a failed attempt retrying in
        # the background). No restart needed: the warmup retries automatically.
        # log=False: this recurs every poll during warmup, so the only log is the
        # single transition warning from _set_static_status (no per-poll spam).
        _note_failure(
            entry,
            503,
            "Static subway GTFS is still loading; it will retry automatically. Try again shortly.",
            log=False,
        )
        return
    total_feeds = len(SUBWAY_FEED_URLS)
    _note_first_attempt(entry)
    try:
        (
            trains,
            arrivals,
            feed_timestamp,
            failed_feeds,
            trains_by_group,
            arrivals_by_group,
            feed_ts_by_group,
        ) = await main.fetch_subway_trains(generation.stops, client)
    except RuntimeError as exc:
        # Every subway feed failed this poll. A block for each group, never decoded where it
        # has none yet, and the departed kept rows pruned: the httpx arm below says why.
        app.state.subway_feed_health = {
            "total": total_feeds,
            "ok": 0,
            "failed": sorted(SUBWAY_FEED_URLS),
        }
        _mark_all_systems_failed(entry, SUBWAY_FEED_URLS, route_coverage=True)
        _drop_departed_kept_rows(app, "subways")
        _note_failure(entry, 502, _sanitize_upstream(exc))
        return
    except httpx.HTTPError as exc:
        app.state.subway_feed_health = {
            "total": total_feeds,
            "ok": 0,
            "failed": sorted(SUBWAY_FEED_URLS),
        }
        # Every group failed: a block for each, never decoded where it has none yet, so a
        # board answers a total first-poll failure with its expected groups rather than the
        # 502 (Q10), and the kept rows whose time has passed pruned (Q9); both by the ruling
        # of 2026-11-08 that brought the subway into the two decisions.
        _mark_all_systems_failed(entry, SUBWAY_FEED_URLS, route_coverage=True)
        _drop_departed_kept_rows(app, "subways")
        _note_failure(entry, 502, f"Upstream MTA feed error: {_sanitize_upstream(exc)}")
        return
    # Partial failures still return data, so without this a vanished line group
    # would leave no trace (the entry error is cleared below, and feed_timestamp
    # is the min over only the surviving feeds). Record which groups dropped so
    # /api/status can surface the partial outage.
    app.state.subway_feed_health = {
        "total": total_feeds,
        "ok": total_feeds - len(failed_feeds),
        "failed": failed_feeds,
    }
    # THE ROUTE-TO-GROUP TABLE'S CHECK, ITS FEED SIDE (Amendment 1, Q1): every route a
    # group that decoded this poll served is in feeds.SUBWAY_ROUTE_GROUPS. A route outside
    # it is named on /api/status and raises the non-gating subway-route-unmapped on
    # /healthz, beside the static index's side, which those surfaces read themselves
    # (routes/status.py, _unmapped_subway_routes). LATCHED FOR THE PROCESS, never cleared
    # by a later poll: the table is code, so only a deploy can add the row, and a route
    # that runs for an hour overnight would otherwise be gone before the six-hourly
    # monitor could read it. Route id to the sorted groups that served it.
    unmapped = dict(getattr(app.state, "subway_unmapped_routes", None) or {})
    for route, group in routes_outside_the_table(trains_by_group, arrivals_by_group):
        unmapped[route] = sorted({*unmapped.get(route, []), group})
    app.state.subway_unmapped_routes = unmapped
    now = time.time()
    # C2: carry a FAILED group's trains and arrivals forward instead of publishing
    # survivors only, so its riders see stale-but-labelled data rather than an empty
    # map. The merge runs BEFORE carry_forward_prev, deliberately: that helper
    # rebuilds its anchor memory from exactly the list it is handed, so a retained
    # train left out of that list would lose its anchor and re-enter as a first
    # sighting the moment the group recovered.
    #
    # NOTHING OF ANOTHER GENERATION IS CARRIED IN (3.1's live-state rule, Q22). At the first
    # decoded poll after a swap a failed group's trains and rows are the old publication's,
    # and the envelope is one archive's, so they are dropped, not merged, and that group
    # leaves the map until it decodes; and every anchor holds an old stop's coordinates, so
    # each train starts without one. The retention clock is the group's and keeps running.
    swapped = static_generations.rows_are_of_another(
        app.state, static_generations.SUBWAY, generation
    )
    held_trains = {} if swapped else entry.get("trains_by_system") or {}
    held_arrivals = {} if swapped else getattr(app.state, "subway_arrivals_by_system", None) or {}
    anchors = {} if swapped else getattr(app.state, "subway_positions", {})
    merged_trains_by_group, retained_since = _merge_feed_systems(
        entry, held_trains, trains_by_group, failed_feeds, now
    )
    merged_arrivals_by_group, _ = _merge_feed_systems(
        entry,
        held_arrivals,
        arrivals_by_group,
        failed_feeds,
        now,
    )
    entry["trains_by_system"] = merged_trains_by_group
    # Prune arrivals whose time has already passed BEFORE combining. A retained
    # group's rows keep their original absolute times, and the trim sorts
    # soonest-first, so an expired row is the smallest number in its bucket and
    # would fill the per-direction cap ahead of every live arrival: one failed
    # group could evict the healthy groups' fresh rows from a shared station.
    merged_arrivals_by_group = drop_expired_arrivals(merged_arrivals_by_group, now, failed_feeds)
    app.state.subway_arrivals_by_system = merged_arrivals_by_group
    trains = combine_group_trains(merged_trains_by_group)
    arrivals = combine_group_arrivals(merged_arrivals_by_group)
    # AFTER both merges, never between them: this write resets retained_since, and
    # a merge running afterwards would read the reset value as "no previous
    # retention", restart the clock at `now`, and never reach the cap.
    entry["systems"] = _system_freshness(
        entry.get("systems"),
        SUBWAY_FEED_URLS,
        failed_feeds,
        retained_since,
        now,
        # Route coverage comes from the MERGED trains, not the fresh ones: those are
        # the trains actually on the map, retained ones included, and dimming has to
        # reach exactly them.
        _routes_by_system(merged_trains_by_group),
        # THE FRESH headers, not the merged ones: a retained group's content time is
        # the one it last reported, which the helper's last-known rule restores from
        # the previous block. A group that decoded this poll overwrites it.
        feed_ts_by_group,
    )
    # Carry each trip's previous-poll stop forward as its prev interpolation anchor
    # when the feed pruned the departed stop (mutates trains in place), then remember
    # this poll's positions for the next one.
    app.state.subway_positions = carry_forward_prev(trains, anchors)
    entry.update(data=trains, fetched_at=now, feed_timestamp=feed_timestamp, error=None)
    # Replace the arrivals index only on success, so a failed poll keeps the
    # last-known arrivals on the same fetched_at, consistent with the cache.
    app.state.subway_arrivals = arrivals
    # THE GENERATION THE ROWS ABOVE WERE DECODED UNDER, in the same block, no await between:
    # a board names them from it (routes/subway.py).
    static_generations.note_rows(app, static_generations.SUBWAY, generation)


async def _refresh_railroads(app: FastAPI, client: httpx.AsyncClient) -> None:
    entry = app.state.feed_cache["railroads"]
    # BOTH SYSTEMS' GENERATIONS, TAKEN TOGETHER BEFORE THE AWAIT (3.1). A system that holds
    # none is absent, and the decode serves it GPS-only.
    generations = static_generations.railroads(app.state)
    total_feeds = len(RAILROAD_FEED_URLS)
    _note_first_attempt(entry)
    try:
        (
            trains,
            arrivals_by_system,
            feed_timestamp,
            failed_feeds,
            feed_ts_by_system,
            position_steps,
        ) = await main.fetch_railroad_trains(
            client, {system: generation.stops for system, generation in generations.items()}
        )
    except RuntimeError as exc:
        # Every railroad feed failed this poll.
        app.state.railroad_feed_health = {
            "total": total_feeds,
            "ok": 0,
            "failed": sorted(RAILROAD_FEED_URLS),
        }
        _mark_all_systems_failed(entry, RAILROAD_FEED_URLS)
        _drop_departed_kept_rows(app, "railroads")
        _note_failure(entry, 502, _sanitize_upstream(exc))
        return
    except httpx.HTTPError as exc:
        app.state.railroad_feed_health = {
            "total": total_feeds,
            "ok": 0,
            "failed": sorted(RAILROAD_FEED_URLS),
        }
        _mark_all_systems_failed(entry, RAILROAD_FEED_URLS)
        _drop_departed_kept_rows(app, "railroads")
        _note_failure(entry, 502, f"Upstream MTA feed error: {_sanitize_upstream(exc)}")
        return
    # Partial failures still return data; record which systems dropped so
    # /api/status surfaces the partial outage (parallel to _refresh_subways).
    app.state.railroad_feed_health = {
        "total": total_feeds,
        "ok": total_feeds - len(failed_feeds),
        "failed": failed_feeds,
    }
    now = time.time()
    # C2: retain a failed SYSTEM's trains rather than publishing the survivor only,
    # so a down MNR leaves stale-but-labelled markers instead of an empty map. Unlike
    # the subway the decode already tags every train with its system, so the
    # partition is a group-by rather than a change to the decoder. Runs BEFORE
    # carry_forward_prev for the same anchor-memory reason as the subway.
    fresh_by_system: dict[str, list[dict]] = {system: [] for system in RAILROAD_FEED_URLS}
    for train in trains:
        fresh_by_system.setdefault(train["system"], []).append(train)
    for system in failed_feeds:
        # Only DECODING systems may appear: an empty list here would read as
        # "decoded, nothing running" and replace the retained data.
        fresh_by_system.pop(system, None)
    merged_by_system, retained_since = _merge_feed_systems(
        entry, entry.get("trains_by_system") or {}, fresh_by_system, failed_feeds, now
    )
    entry["trains_by_system"] = merged_by_system
    trains = [train for system_trains in merged_by_system.values() for train in system_trains]
    # The arrivals merge runs HERE, before the systems write below, and that
    # ordering is load-bearing. The write resets retained_since; a merge running
    # after it would read the reset value as "no previous retention", restart the
    # clock at `now` every poll, and never reach the cap. Same rule as the subway
    # refresher, which happened to have it right by accident.
    #
    # Keys on the FAILURE LIST, not on a system's absence from arrivals_by_system: a
    # system that decoded but has no static stops loaded contributes no arrivals
    # while never appearing in failed_feeds, and key-absence retention would serve
    # its stale arrivals forever while /api/status counted it healthy.
    merged_arrivals, _ = _merge_feed_systems(
        entry,
        getattr(app.state, "railroad_arrivals", None) or {},
        arrivals_by_system,
        failed_feeds,
        now,
        # NOT gated: railroad arrivals already retained per system BEFORE C2 (the
        # old code updated only the decoded systems' keys), so switching this off
        # with the flag would REGRESS main rather than preserve it. C2 only makes
        # that existing retention bounded, deterministic and honestly dated.
        retain=True,
    )
    app.state.railroad_arrivals = drop_expired_arrivals(merged_arrivals, now, failed_feeds)
    entry["systems"] = _system_freshness(
        entry.get("systems"),
        RAILROAD_FEED_URLS,
        failed_feeds,
        retained_since,
        now,
        # No route coverage on the railroad blocks: its trains name their own system.
        None,
        # METRO-NORTH IS IN THIS MAP WITH None, AND THAT VALUE IS THE WHOLE EXCLUSION.
        # The map has a key for every system that decoded (contract 3.5's membership
        # clause), and the producer writes None for one feeds.RAILROAD_FRESHNESS_SYSTEMS
        # does not admit, so MNR's block reports None without this function, this call
        # site, or the model ever naming it. Absence is kept for its one meaning, did
        # not decode. The reason lives once, above that frozenset.
        feed_ts_by_system,
        # What the position ladder did with each decoded system's vehicles (contract
        # 6.3), last-known for a failed one. The rider's status line reads the
        # suppression count here, and /api/status projects the same blocks.
        positions=position_steps,
    )
    # Carry each placed train's prev station forward across polls (the feeds prune
    # the just-departed stop, so the decode leaves prev_* null), giving the gliding
    # increment a previous-station anchor. GPS trains have next_time None, so the
    # forward-bracket guard skips them and they never synthesize a prev. Keyed by
    # (system, trip_id) since LIRR and MNR trip_ids are independent; mutates the
    # placed trains in place, then the memory is remembered for the next poll.
    #
    # EACH SYSTEM IS AN ARCHIVE OF ITS OWN (3.1's live-state rule). One that decoded under
    # another generation than its held rows' loses its anchors here, which hold the old
    # stops' coordinates. One that FAILED keeps its rows, its anchors and the generation
    # they were decoded under, whatever the other did, until it decodes or the cap takes
    # the rows, which leaves nothing to name.
    decoded = [system for system in RAILROAD_FEED_URLS if system not in failed_feeds]
    swapped = {
        system
        for system in decoded
        if static_generations.rows_are_of_another(
            app.state, static_generations.RAILROADS[system], generations.get(system)
        )
    }
    app.state.railroad_positions = carry_forward_prev(
        trains,
        {
            (system, trip): anchor
            for (system, trip), anchor in getattr(app.state, "railroad_positions", {}).items()
            if system not in swapped
        },
        key=lambda t: (t["system"], t["trip_id"]),
    )
    for system in RAILROAD_FEED_URLS:
        if system in decoded:
            static_generations.note_rows(
                app, static_generations.RAILROADS[system], generations.get(system)
            )
        elif system not in merged_by_system and system not in merged_arrivals:
            static_generations.note_rows(app, static_generations.RAILROADS[system], None)
    # feed_timestamp comes from LIRR's header only (MNR's lagging shared clock is
    # excluded; see feeds.RAILROAD_FRESHNESS_SYSTEMS). A TOTAL failure returns above
    # and keeps the last-known timestamp. Below, THE LAST CLOCK IS KEPT EXACTLY WHEN A
    # FRESHNESS-BEARING SYSTEM (LIRR) IS IN THIS POLL'S FAILED LIST (Amendment 1's Q7):
    # Metro-North decoded and fetched_at advances, while the fold comes back None for
    # want of LIRR. Writing that None would blank a real outage into an unknown age,
    # which /healthz tolerates as healthy (routes/status.py, `upstream_ok`), so "LIRR
    # down, Metro-North up" would read green; kept, a dated clock ages with each poll and
    # /healthz reads feed-content-stale once it is FEED_STALE_AFTER_S old. WHAT IS KEPT IS
    # WHAT THE ENVELOPE LAST PUBLISHED, and after a headerless LIRR success that is None:
    # an outage that follows one has no clock to age, so /healthz names it through
    # observations-qualified alone, at that code's 600 s band from LIRR's last decode,
    # read off LIRR's block (Amendment 1's Q5, which closed PR #138's F1; routes/status.py
    # _dark_past_the_operator_band). On every poll where LIRR decoded, the fold is written
    # as it came back, None included: a None there is a generation whose header carried
    # no time, a fact about this poll as it is on LIRR's own block. Before Q7 this branch
    # keyed on the None itself and fired
    # on that success too, so a feed that decoded every poll was served its last dated
    # clock, aging one interval per interval into feed-content-stale (A10's arm D, 20 s
    # to 100 s over five polls). The signal for a headerless LIRR is the contract
    # monitor's railroad-realtime WARN, which names the cause.
    lirr_failed = not RAILROAD_FRESHNESS_SYSTEMS.isdisjoint(failed_feeds)
    entry.update(
        data=trains,
        fetched_at=now,
        feed_timestamp=entry["feed_timestamp"] if lirr_failed else feed_timestamp,
        error=None,
    )


# How often a draw that repeats the epoch it replaces is drawn again: one draw in 16,777,216
# does, so the second is already beyond any day's odds.
_EPOCH_DRAWS = 8


def _new_path_epoch(old: str) -> str:
    """An epoch no id of `old`'s can carry. Drawn as the lifespan draws the first, and again
    where the draw repeats the epoch it replaces, A BOUNDED NUMBER OF TIMES: a source that only
    repeats (a test's, which holds it at one value) never let the poll end, so a fault in what
    calls for a new epoch hung the run that would have shown it."""
    for _ in range(_EPOCH_DRAWS):
        epoch = secrets.token_hex(3)
        if epoch != old:
            return epoch
    return f"{old}x"


async def _refresh_path(app: FastAPI, client: httpx.AsyncClient) -> None:
    """Refresh the PATH trains + arrivals from the community bridge feed.

    Same cache contract as the other systems: a failed poll keeps the
    last-known trains AND arrivals (the error only surfaces to clients while
    the cache has never filled), the arrivals less any whose time has passed
    (Amendment 1's Q9), and both are replaced only on a poll that decoded.
    Deliberately NO carry_forward_prev here: that anchor memory keys on trip
    ids, and PATH bridge trip ids do not survive an upstream refresh
    (see path_static's module docstring). Identity and anchors come from
    match_path_identities instead (13d), which each successful poll threads
    its state through; a failed poll leaves that state untouched too, since a
    failure is not a generation and must not expire identities.
    """
    entry = app.state.feed_cache["path"]
    # ONE GENERATION FOR THE DECODE AND THE IDENTITY MATCHER, taken before the await (3.1):
    # the station order the matcher advances along is the order of the stops the trains were
    # placed at, whatever is assigned while the bridge answers.
    generation = static_generations.path(app.state)
    if generation is None or not generation.stops:
        # The 13a static group is not ready yet: neither placement nor
        # arrivals can resolve parent station ids. Same quiet warming path as
        # the subway refresher: log=False because this recurs every poll
        # during warmup and the single transition log belongs to
        # _set_static_status, not the 20s poll loop.
        _note_failure(
            entry,
            503,
            "Static PATH GTFS is still loading; it will retry automatically. Try again shortly.",
            log=False,
        )
        return
    _note_first_attempt(entry)
    try:
        trains, arrivals, feed_timestamp, unresolved = await main.fetch_path_trains(
            client, generation.stops
        )
    except httpx.HTTPError as exc:
        app.state.path_feed_health = {"total": 1, "ok": 0, "failed": [PATH_SYSTEM]}
        _mark_all_systems_failed(entry, (PATH_SYSTEM,))
        _drop_departed_kept_rows(app, "path")
        _note_failure(entry, 502, f"Upstream PATH bridge feed error: {_sanitize_upstream(exc)}")
        return
    except DecodeError:
        # HTTP 200 with a non-protobuf body (bridge error page, proxy HTML).
        app.state.path_feed_health = {"total": 1, "ok": 0, "failed": [PATH_SYSTEM]}
        _mark_all_systems_failed(entry, (PATH_SYSTEM,))
        _drop_departed_kept_rows(app, "path")
        _note_failure(entry, 502, "Upstream PATH bridge feed returned undecodable data")
        return
    # A nonzero unresolved count means the bridge referenced station ids the
    # static stops table lacks (a renumber, or a lagging 13a snapshot): those
    # trains are silently absent from the map, so the condition must be
    # operator-visible. Logged only when it APPEARS or CLEARS (comparing
    # against the previous poll's health, so a persistent drift never spams
    # the 20s loop, matching _set_static_status's transition-only rule) and
    # carried on path_feed_health so /api/status shows it while it lasts. A
    # failed poll in between resets the memory (its health dict has no count),
    # so the warning refires after an outage: acceptable, it is still news.
    was_drifting = bool((getattr(app.state, "path_feed_health", None) or {}).get("unresolved"))
    if bool(unresolved) != was_drifting:
        if unresolved:
            logger.warning(
                "PATH decode is dropping %d entities whose station ids are missing "
                "from the static stops table (bridge and static GTFS may disagree)",
                unresolved,
            )
        else:
            logger.info("PATH unknown-station drops cleared")
    app.state.path_feed_health = {"total": 1, "ok": 1, "failed": [], "unresolved": unresolved}
    # feed_timestamp is the bridge's write time; it advances even when the
    # content is a re-served identical generation, which is NORMAL for PATH
    # (the bridge regenerates faster than the upstream refreshes), so content
    # sameness across polls is never treated as staleness.
    # Thread the decode through the synthetic identity matcher: the served
    # trains carry a stable `id` (and anchors on an advance) instead of the
    # bridge's unstable trip hash, which never leaves the backend.
    #
    # A NEW EPOCH AT THE FIRST DECODE UNDER ANOTHER GENERATION (3.1's live-state rule): an
    # identity sits at a stop id of the old tables, and an advance would carry it along the
    # new station order, so each train starts again, its id one no train has worn.
    identities = app.state.path_identity
    if static_generations.rows_are_of_another(app.state, static_generations.PATH, generation):
        identities = new_path_identity_state(_new_path_epoch(identities["epoch"]))
    served, app.state.path_identity = match_path_identities(
        identities,
        trains,
        generation.station_order,
    )
    now = time.time()
    entry.update(
        data=served,
        fetched_at=now,
        feed_timestamp=feed_timestamp,
        error=None,
        # THE BOARD'S PER-SYSTEM BLOCK (Amendment 1, Q10), single-entry as NJ Transit's is,
        # so a PATH station board can say `ok` in a field: nothing at a board's top level
        # does. The vehicle envelope does not serve it (cache._serve_cached opts the
        # aggregates in, and PATH's top-level fetched_at already says what a block would).
        # Its content clock is None BY POLICY: feed_timestamp here is the bridge's WRITE
        # time, which advances on every regeneration whether or not anything upstream
        # moved, so it dates nothing a rider is shown; the board dates its rows by their
        # own trip clocks (cache._oldest_row_observed_at).
        systems=_system_freshness(
            entry.get("systems"), [PATH_SYSTEM], [], {}, now, None, {PATH_SYSTEM: None}
        ),
    )
    # Replace the arrivals index only on success, so a failed poll keeps the
    # last-known arrivals on the same fetched_at, consistent with the cache, less
    # any whose time has passed (_drop_departed_kept_rows, Amendment 1's Q9).
    app.state.path_arrivals = arrivals
    # The generation these rows were decoded under, in the same block (routes/path.py).
    static_generations.note_rows(app, static_generations.PATH, generation)


async def _refresh_ferry(app: FastAPI, client: httpx.AsyncClient) -> None:
    """Refresh the NYC Ferry boats + arrivals from the two realtime endpoints.

    Same cache contract as the other systems with ONE deliberate divergence,
    flagged for reviewers: an EMPTY successful poll REPLACES the boats. NYC Ferry
    stops running roughly 22:30-06:00 ET, and the feeds then return zero entities
    with fresh headers. That empty decode is VALID DATA (the boats went home), so
    it replaces the cache like any other successful poll and the map correctly
    empties; only a FAILED poll (HTTP or decode error, below) keeps the last-known
    boats via _note_failure. This is the standard success-replaces /
    failure-retains split, but it matters more here than for a rail system, where
    an empty feed would be unusual: for ferries an empty feed is the nightly norm
    and must never linger as stale daytime boats.

    The ferry's generation is a hard dependency: the decode joins each realtime trip_id
    through its trip -> route map (14a), so the poll waits for that warmup, the
    same quiet warming path the PATH refresher takes while its static loads.
    """
    entry = app.state.feed_cache["ferry"]
    # Taken once, before the await (3.1): the decode joins through this one's two tables.
    generation = static_generations.ferry(app.state)
    if generation is None:
        # 14a static not ready: the trip -> route join cannot run. Same log=False
        # warming path as the PATH/subway refreshers (the single transition log
        # belongs to _set_static_status, not the 20s poll loop).
        _note_failure(
            entry,
            503,
            "Static NYC Ferry GTFS is still loading; it will retry automatically. "
            "Try again shortly.",
            log=False,
        )
        return
    _note_first_attempt(entry)
    try:
        boats, arrivals, feed_timestamp = await main.fetch_ferry_data(
            client, {"trips": generation.trips, "routes": generation.route_records}
        )
    except httpx.HTTPError as exc:
        app.state.ferry_feed_health = {"total": 1, "ok": 0, "failed": [FERRY_SYSTEM]}
        _mark_all_systems_failed(entry, (FERRY_SYSTEM,))
        _drop_departed_kept_rows(app, "ferry")
        _note_failure(entry, 502, f"Upstream NYC Ferry feed error: {_sanitize_upstream(exc)}")
        return
    except DecodeError:
        # HTTP 200 with a non-protobuf body (CDN error page, maintenance HTML).
        app.state.ferry_feed_health = {"total": 1, "ok": 0, "failed": [FERRY_SYSTEM]}
        _mark_all_systems_failed(entry, (FERRY_SYSTEM,))
        _drop_departed_kept_rows(app, "ferry")
        _note_failure(entry, 502, "Upstream NYC Ferry feed returned undecodable data")
        return
    app.state.ferry_feed_health = {"total": 1, "ok": 1, "failed": []}
    # feed_timestamp is the VehiclePositions header time (the boats' feed); a
    # failed poll keeps the last-known timestamp, same as the other caches. An
    # empty boats list REPLACES the cache here on purpose (see the docstring).
    now = time.time()
    entry.update(
        data=boats,
        fetched_at=now,
        feed_timestamp=feed_timestamp,
        error=None,
        # THE BOARD'S PER-SYSTEM BLOCK (Amendment 1, Q10), as PATH's above. Its content
        # clock is None BY POLICY: feed_timestamp here is the VehiclePositions header, which
        # dates the BOATS and not the dock predictions a board shows, and the board dates
        # those by the TripUpdates header each row carries (cache._oldest_row_observed_at).
        systems=_system_freshness(
            entry.get("systems"), [FERRY_SYSTEM], [], {}, now, None, {FERRY_SYSTEM: None}
        ),
    )
    # Replace the arrivals index only on success, so a failed poll keeps the
    # last-known arrivals on the same fetched_at, consistent with the cache, less
    # any whose time has passed (_drop_departed_kept_rows, Amendment 1's Q9).
    app.state.ferry_arrivals = arrivals
    # The generation these rows were decoded under, in the same block (routes/ferry.py):
    # their buckets are keyed by its routes' long names, and a successful poll replaces the
    # boats and the rows whole, so nothing of another generation is ever carried in.
    static_generations.note_rows(app, static_generations.FERRY, generation)


async def _refresh_njt(app: FastAPI, client: httpx.AsyncClient) -> None:
    """Refresh the NJ Transit trains + arrivals from the TripUpdates feed.

    THE CLIENT ARGUMENT IS UNUSED, and that is the point rather than an oversight.
    Every other refresher fetches with the poll loop's shared httpx client; NJT
    goes through njt_auth.njt_post, because the token cache behind that door is
    what makes this poller, the alerts poller and the static loader share ONE
    token and produce exactly one re-mint when it expires. A direct client.post
    here would route around the single-flight lock and turn one expiry into three
    mints, out of the ten NJ Transit allows this account per Eastern day
    (njt_auth.DAILY_MINT_LIMIT). The parameter stays
    so this refresher has the same signature as its five siblings and the registry
    below needs no special case.

    NOT-CONFIGURED EXTENDS FROM 15a UNCHANGED. With no credentials the loader
    never reached ready, so the static guard below already short-circuits this
    poll before any network call; njt_post would refuse anyway. The two together
    are why an unconfigured deployment makes zero NJT requests of any kind rather
    than merely failing them quietly.

    Same cache contract as the other systems with the ferry's deliberate
    divergence, and for a sharper reason: an EMPTY successful poll REPLACES the
    trains. The overnight probe recorded a 13-byte valid feed with no entities, so
    zero trains at 03:00 is the correct answer; retaining the evening's trains
    through the night would be a map full of ghosts. Only a FAILED poll keeps the
    last-known trains.
    """
    entry = app.state.feed_cache["njt"]

    def fail(status: int, detail: str, *, log: bool = True, polled: bool = True) -> None:
        """Record one failed NJT poll on all three surfaces it has to reach.

        THE THIRD SURFACE IS THE ONE THAT WAS MISSED, and the contract tier is what
        found it: the C2 per-system block on the /api/njt-trains envelope kept
        reporting ok: True through an outage, because only the subway and railroad
        refreshers called _mark_all_systems_failed and the unclassified-failure
        degrader was the sole path here that did. So a CLASSIFIED failure (an
        upstream 502, a refused token) left the client every reason to draw the
        retained trains at full opacity with no staleness marker, which is exactly
        the ghost-train trade C2 exists to refuse. Retention is only honest when
        the retained data is drawn AS stale.

        A single system's envelope makes every failure a TOTAL one, so there is no
        partial case to distinguish here. _mark_all_systems_failed leaves each
        block's fetched_at alone on purpose: "this system's data is from then" is
        already true, and the frozen fetched_at beside the envelope's advancing one
        IS the staleness signal the client measures.
        """
        # THE OPERATOR COPY (/api/status njt_feeds, Amendment 1's Q5, closing the
        # 2026-10-12 record's H5) reports a POLL. One that never ran (static loading, not
        # configured) has no health to report, as PATH's and the ferry's static-loading
        # arms write none, and njt_static says why: a deployment that is not configured
        # never wears "failed" (main.py's static states).
        app.state.njt_feed_health = (
            {"total": 1, "ok": 0, "failed": [njt_feed.SYSTEM]} if polled else None
        )
        # A poll that ran and failed writes NJ Transit's never-decoded block if it has none
        # (Amendment 1, Q10); one that never ran (static loading, not configured) does not,
        # so its board keeps answering 503 with the app's own reason.
        _mark_all_systems_failed(entry, (njt_feed.SYSTEM,) if polled else ())
        _drop_departed_kept_rows(app, "njt")
        _note_failure(entry, status, detail, log=log)

    # THE GENERATION IS TAKEN ONCE, HERE, BEFORE THE AWAIT (the design's reader rule, 3.1),
    # and every write below names the rows by it: a swap while this poll awaits its POST
    # leaves this poll decoding, and its rows named, under the generation it took. Reading
    # app.state.static["njt"] again after the await would name rows decoded under one
    # publication with another's stations (100 of 144 boards, verify_m4a.py part E).
    generation = static_refresh.njt_generation(app.state)
    if generation is None:
        # Not ready covers BOTH the warming case and the not-configured one, and
        # they must read differently to an operator. "not-configured" is terminal
        # and says so; anything else is the ordinary quiet warming path the PATH
        # and ferry refreshers take (log=False, because the single transition log
        # belongs to _set_static_status rather than to a poll loop running every
        # POLL_INTERVAL_S).
        if static_refresh.njt_static_status(app.state) == "not-configured":
            fail(
                503,
                f"NJ Transit is not configured ({njt_auth.NOT_CONFIGURED_WHY}); "
                "no realtime poll is attempted.",
                log=False,
                polled=False,
            )
        else:
            fail(
                503,
                "Static NJ Transit GTFS is still loading; it will retry automatically. "
                "Try again shortly.",
                log=False,
                polled=False,
            )
        return
    _note_first_attempt(entry)
    try:
        trains, arrivals, feed_timestamp, identity = await main.fetch_njt_trains(
            generation.stops, generation.trips, generation.lines
        )
    except njt_auth.NjtNotConfigured as exc:
        # Unreachable behind the status guard above, and handled anyway so the
        # distinct state cannot degrade into a generic 500 two frames from where
        # the distinction was made.
        fail(503, str(exc), log=False, polled=False)
        return
    except njt_auth.NjtAuthError as exc:
        # A rejected token AFTER the one permitted re-mint, or a failed mint. Not
        # a 500: the upstream answered, it just refused us.
        #
        # ONE ARM, TWO SENTENCES, AND THE SINGLE ARM IS THE POINT. A spent daily
        # mint budget arrives here as NjtMintQuotaError, a SUBCLASS of this type,
        # and is routed by that inheritance rather than by an except clause of its
        # own. An arm of its own would work exactly as well if the type were
        # unrelated to this one, which is precisely the property that must not be
        # allowed to rot: every other NJT caller (the warmup's rung schedule,
        # njt_static's lenient empty result, any future consumer that catches the
        # documented error) depends on the subclassing and none of them can witness
        # it. This handler can, so it does the witnessing for all of them, and a
        # regression to an unrelated type escapes here as an unhandled RuntimeError
        # instead of degrading quietly.
        #
        # The branch below is ONLY about the wording. Same 502, same `fail`, same
        # absence of a retry: "rejected our credentials" is true of a refused token
        # and false of a spent budget, where the credentials are fine, NJ Transit is
        # fine, and nothing is wrong but the clock. /api/status is a surface an
        # operator reads, so it says which of the two happened rather than
        # describing a credential problem nobody has.
        #
        # THE QUOTA DETAIL IS njt_auth's CONSTANT AND NOTHING ELSE (F3). It rides
        # through _sanitize_upstream like every sibling here, which strips URLs and
        # leaves a message carrying none unchanged, so the getToken body still has
        # no path to /api/status.
        #
        # THE COOLDOWN JOINS THE SAME ARM (Audit 5, F05), and for the same reason
        # the quota refusal is in it: "rejected our credentials" would be false
        # twice over. Nothing was rejected because nothing was sent, and the
        # credentials were never in question. Its message already names the
        # cooldown, the failure that started it and the seconds left, so this
        # publishes it whole rather than prefixing a diagnosis of its own. A quota
        # refusal reaches the app as NjtMintQuotaError once and as a cooldown
        # carrying MINT_QUOTA_MESSAGE for every poll after it, so the surface reads
        # the same either way. THE ALLOWANCE HOLD JOINS IT TOO (Audit 6, A01): the
        # app spent its own daily allowance, nothing was sent, and its message says
        # so and how long is left.
        if isinstance(
            exc,
            (
                njt_auth.NjtMintCooldownError,
                njt_auth.NjtMintQuotaError,
                njt_auth.NjtMintAllowanceError,
            ),
        ):
            fail(502, _sanitize_upstream(exc))
        else:
            fail(502, f"NJ Transit rejected our credentials: {_sanitize_upstream(exc)}")
        return
    except (njt_auth.NjtUpstreamError, httpx.HTTPError) as exc:
        fail(502, f"Upstream NJ Transit feed error: {_sanitize_upstream(exc)}")
        return
    except DecodeError:
        # HTTP 200 with a non-protobuf body (an error page, a proxy's HTML).
        fail(502, "Upstream NJ Transit feed returned undecodable data")
        return
    njt_feed.log_cross_check(identity)
    now = time.time()
    # THE SAME GENERATION AS THE LAST DECODE'S, or a swap since. A run held under ANOTHER
    # generation says nothing about this one: the swap ends it, and this decode starts one
    # if the trains contradict the new schedule too (4.3). All three runs alike.
    same = getattr(app.state, "njt_rows_generation", None) is generation
    # THE TWO WITNESSES (Step 2), read apart from the decode and guarded, with the MISS
    # and stop runs they move and the last-stop names they withhold. A fault anywhere in
    # them costs no rider anything (Step 2's condition 6): the rows, the boards and
    # njt_feeds' Step 1 fields are what the decode made, no run starts or ends on a count
    # that was not made, and the fault is published as njt_feeds.witness_error.
    witnessed = _read_witnesses(
        app, identity, generation, now, same=same, trains=trains, arrivals=arrivals
    )
    trains, arrivals = witnessed.trains, witnessed.arrivals
    app.state.njt_feed_health = {
        "total": 1,
        "ok": 1,
        "failed": [],
        # What the decode found about its trains' identities, each kind its own count
        # (feeds.njt.IdentityReport). Surfaced on /api/status rather than only logged, so
        # a drift that starts is visible without reading logs.
        **identity.counts(),
        # The generation those counts were decoded under (3.5), by its content digest.
        "generation": generation.identity.content,
        # The witnesses' counts (3.8), null where no witness read this body.
        **witnessed.counts,
        "witness_error": witnessed.error,
    }
    # The run njt-schedule-behind is raised from. A failed poll never reaches here, so
    # only a decode can start, lengthen or end it (feeds.njt.behind_run says why).
    previous_run = getattr(app.state, "njt_behind_run", None) if same else None
    app.state.njt_behind_run = njt_feed.behind_run(previous_run, identity, now)
    entry.update(
        data=trains,
        fetched_at=now,
        feed_timestamp=feed_timestamp,
        error=None,
        # THE C2 PER-SYSTEM BLOCK, single-entry. Written on every successful poll so
        # the envelope's block and its top-level fetched_at agree while healthy;
        # a failed poll leaves this untouched, which is exactly the divergence the
        # client dims on.
        systems=_system_freshness(
            entry.get("systems"),
            [njt_feed.SYSTEM],
            [],
            {},
            now,
            None,
            # One system, one header, and a good one: 9s to 23s of lag at peak.
            {njt_feed.SYSTEM: feed_timestamp},
        ),
    )
    # Replace the arrivals index only on success, so a failed poll keeps the
    # last-known arrivals on the same fetched_at, consistent with the cache, less
    # any whose time has passed (_drop_departed_kept_rows, Amendment 1's Q9).
    app.state.njt_arrivals = arrivals
    # THE GENERATION THE ROWS ABOVE WERE DECODED UNDER, written in the same block, with no
    # await between, as the rows themselves: a board names these rows from it, never from
    # the newest generation (routes/njt.py), so a swap that landed during this poll's await
    # serves no row under the other generation's names.
    app.state.njt_rows_generation = generation
    # The body this decode read, kept for the refresh's interlock (Q21, 4.3), and the
    # worker told a decode happened, which a deferred check waits for.
    if identity.body is not None:
        app.state.njt_trip_update_body = identity.body
    worker = getattr(app.state, "static_refresh", None)
    if worker is not None:
        worker.note_njt_decode()


class _Witnessed(NamedTuple):
    """What _read_witnesses hands back to the trains poll: the rows to serve, njt_feeds'
    witness counts (each None where no witness read the body) and the fault, if any."""

    trains: list[dict]
    arrivals: dict[str, list[dict]]
    counts: Mapping[str, int | None]
    error: str | None


def _read_witnesses(
    app: FastAPI,
    identity: njt_feed.IdentityReport,
    generation: object,
    now: float,
    *,
    same: bool,
    trains: list[dict],
    arrivals: dict[str, list[dict]],
) -> _Witnessed:
    """Read the MISS count and the stop witness off the body this poll decoded, move the
    MISS run and the stop run, and withhold the last-stop names the stop witness marks
    (the design's 3.8, Q8 and Q9; Step 2).

    A FAULT HERE NEVER COSTS A RIDER A POLL (Step 2's condition 6). The decode has already
    made the rows; this runs after it, apart from it, and every exception is caught:
      - a fault reading the counts or moving the runs leaves the rows as the decode made
        them, the counts null, and the MISS and stop runs exactly as they were (no run
        starts, lengthens or ends on a count that was not made; a swap still ends the old
        generation's), and returns the fault for njt_feeds.witness_error;
      - a fault withholding the names leaves the rows as the decode made them, with the
        counts and the runs, which were read, kept.
    A report with no body (built by hand, as the tests' stand-in fetches build them) has
    nothing to read and is no fault: counts null, runs left. Logged once per change of the
    fault, not once per poll, since it would repeat every 20 s."""
    nulls: dict[str, int | None] = dict.fromkeys(njt_feed.WITNESS_COUNT_KEYS)
    if not same:
        app.state.njt_miss_run = None
        app.state.njt_stop_run = None
    body = identity.body
    if body is None:
        # Nothing to read is no fault, and it ends one: a fault after it is news again.
        app.state.njt_witness_fault = None
        return _Witnessed(trains, arrivals, nulls, None)
    stops = getattr(generation, "stops", {})
    try:
        counts = njt_feed.read_witnesses(body.raw, stops, getattr(generation, "trips", {}))
        miss = njt_feed.miss_run(
            getattr(app.state, "njt_miss_run", None), counts, identity.checked, now
        )
        stop = njt_feed.stop_run(getattr(app.state, "njt_stop_run", None), counts, now)
    except Exception as exc:  # noqa: BLE001 - see the docstring: no witness fault reaches a rider
        return _Witnessed(trains, arrivals, nulls, _witness_fault(app, "could not count", exc))
    app.state.njt_miss_run = miss
    app.state.njt_stop_run = stop
    try:
        served = njt_feed.withhold_names(
            trains, arrivals, counts.marked, getattr(generation, "lines", {})
        )
    except Exception as exc:  # noqa: BLE001 - as above
        return _Witnessed(
            trains, arrivals, counts.counts(), _witness_fault(app, "could not withhold", exc)
        )
    app.state.njt_witness_fault = None
    return _Witnessed(served[0], served[1], counts.counts(), None)


def _witness_fault(app: FastAPI, what: str, exc: BaseException) -> str:
    """The fault as njt_feeds.witness_error publishes it: what failed and the exception's
    type, never its text, as describe_failure publishes a download's. Logged when it
    differs from the last poll's."""
    error = f"the witness {what}: {type(exc).__name__}"
    if getattr(app.state, "njt_witness_fault", None) != error:
        logger.warning("NJ Transit witness fault (%s)", error, exc_info=exc)
    app.state.njt_witness_fault = error
    return error


# EVERY SOURCE THE POLL CYCLE REFRESHES, and the single place that list exists.
#
# MODULE LEVEL RATHER THAN INLINE IN THE CYCLE, so a test can read it. That is not
# tidiness: _poll_feeds looks up cache[name] for each entry BEFORE the TaskGroup
# children start, so a feed_cache missing one key raises in the cycle BODY rather
# than in a child. The loop then logs, sleeps, and goes round again, and under a
# test clock that turns the sleep into a no-op the whole suite spins at full speed
# instead of failing. Adding "njt" here without updating the fixtures did exactly
# that. tests/test_pollers_registry.py is the coupling test that makes it
# impossible to repeat: comments had already failed as this project's
# countermeasure, so this one has a test behind it.
#
# NJ TRANSIT'S VEHICLE POSITIONS FEED IS DELIBERATELY ABSENT, AND THAT IS A
# DECISION WITH NUMBERS BEHIND IT (15b). getVehiclePositions is not fetched, not
# parsed, and not modelled. The 2026-08-05 probes measured, at peak: 89% of
# coordinates FROZEN, a worst observed age of 3h18m, and a CANCELED train still
# broadcasting a position. Serving any of that would put confidently wrong trains
# on the map, which is strictly worse than the schedule-derived placement the
# TripUpdates feed supports (and which /api/njt-trains labels as derived through
# `status`).
#
# This note is HERE, at the registry, because this is where the next person adding
# a feed will be standing. If you are about to helpfully add it: the numbers above
# are the reason not to, and they have not changed unless you re-probed.
# occupancy_status is the ONE field that could ever earn a gated return, since it
# has no position to be wrong about; that is a ledger followup, not code.
# NAMES, NOT FUNCTION OBJECTS, and that is load-bearing rather than a style
# choice. The concurrency suite swaps refreshers with
# monkeypatch.setattr(pollers, "_refresh_subways", ...) to hold a child open and
# watch what the cycle does meanwhile. A tuple of function OBJECTS binds at import
# and freezes the originals, so those patches would apply to a module attribute
# the cycle no longer reads and every one of those tests would silently exercise
# the real refresher instead. (Measured: the first extraction did exactly that and
# five C4 tests went red on the real subway refresher reaching for app state a
# fake app does not have.) Resolving through globals() at call time is the same
# read-it-back-at-call-time discipline main and the warmups already document.
FEED_REFRESHERS = (
    ("buses", "_refresh_buses"),
    ("subways", "_refresh_subways"),
    ("railroads", "_refresh_railroads"),
    ("path", "_refresh_path"),
    ("ferry", "_refresh_ferry"),
    ("njt", "_refresh_njt"),
)


async def _sleep_between_cycles(app: FastAPI) -> None:
    """The poll loop's sleep after a cycle: POLL_INTERVAL_S, or less when a static
    generation was swapped (the design's 3.1).

    A SWAP ENDS THE SLEEP and never the cycle. static_refresh.assign_njt sets
    app.state.poll_wake; set during a cycle, the next one starts as soon as this one ends,
    and set during the sleep, the sleep ends then. Either way the next NJ Transit poll is
    the next cycle's, never one started beside the poll in flight, which holds the old
    generation and would end last and overwrite the new poll's rows (mutation 8).

    asyncio.sleep(POLL_INTERVAL_S) STAYS THE TIMING PRIMITIVE, raced against the wake,
    so the tests that clock this loop by patching that sleep still see one call a cycle."""
    await _sleep_unless_woken(getattr(app.state, "poll_wake", None), POLL_INTERVAL_S)


async def _sleep_unless_woken(wake: asyncio.Event | None, seconds: float) -> bool:
    """One poll loop's sleep of `seconds`, or less where `wake` is set, before it or during it.
    The wake is taken with the sleep it ended, so one set ends one sleep, however many
    assignments set it while the loop was busy. True where the wake ended it and False where the
    sleep ran out, the two together included: what follows is then due by the schedule. False too
    of a wake that could not be waited on, one bound to another event loop, which ends the wait at
    once and was never set."""
    if wake is None:
        await asyncio.sleep(seconds)
        return False
    if wake.is_set():
        wake.clear()
        return True
    sleeper = asyncio.ensure_future(asyncio.sleep(seconds))
    waker = asyncio.ensure_future(wake.wait())
    try:
        await asyncio.wait({sleeper, waker}, return_when=asyncio.FIRST_COMPLETED)
        return not sleeper.done() and wake.is_set()
    finally:
        sleeper.cancel()
        waker.cancel()
        wake.clear()


async def _poll_feeds(app: FastAPI) -> None:
    """Refresh the feeds every POLL_INTERVAL_S for the app's lifetime.

    One shared client for the task's lifetime; per-feed errors are recorded
    in the cache, and anything unexpected is logged rather than allowed to
    kill the loop.
    """
    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            try:
                # A CYCLE ENDS ONLY WHEN EVERY CHILD HAS ENDED (C4). asyncio.TaskGroup
                # is what guarantees that: the `async with` does not exit until all
                # five tasks have completed, so a generation can never overlap its
                # successor, and cancelling this task propagates into whatever is
                # in flight instead of leaving it detached.
                #
                # THE COMMENT THAT USED TO BE HERE WAS WRONG, and the bug was real.
                # It claimed gather "keeps NO return_exceptions, so an unexpected
                # error still fails the whole cycle", implying the cycle ended there.
                # gather does not cancel or await its siblings when one child raises:
                # the first exception propagated, this loop logged it and slept, and
                # the four orphans kept running into the NEXT generation, where they
                # wrote their stale results into app.state after the new cycle had
                # already started.
                #
                # THE INVARIANT LIVES IN TWO HALVES, and it is worth being exact
                # about which half does what, because the obvious reading is wrong.
                #
                # _total_refresh is what actually removes the orphan today: with
                # children that cannot raise, even gather waits for all five, because
                # gather only abandons siblings when one of them RAISES. The fix for
                # the audited bug is the totality, not the group. (Verified by
                # mutation: with the wrapper in place and gather restored, the overlap
                # tests still pass.)
                #
                # The TaskGroup is the STRUCTURAL BACKSTOP for when that assumption
                # breaks. A BaseException (SystemExit, KeyboardInterrupt) passes
                # straight through the wrapper by design, and a future child added
                # without the wrapper would not be caught by review alone. In either
                # case a group cancels its siblings and does not exit until they have
                # stopped, where gather would detach them to write into the next
                # generation. It also keeps the wrapper a POLICY choice (record this
                # as the system's failure) rather than the only thing standing
                # between the loop and a leak.
                #
                # Together: every source runs to completion, every failure is recorded
                # against its own entry, and no child outlives the generation that
                # created it under any exit path.
                #
                # Each refresh keeps its OWN deadline (see _bounded_refresh) so a
                # wedged upstream still bounds only its system, exactly as R2 left it.
                cache = app.state.feed_cache
                async with asyncio.TaskGroup() as group:
                    for name, refresher_name in FEED_REFRESHERS:
                        # Resolved HERE, per cycle, so a monkeypatched refresher
                        # is the one that runs (see the registry's comment).
                        refresh = globals()[refresher_name]
                        entry = cache[name]
                        # ONE DEGRADER, BOTH FAILURE PATHS (F10). The deadline is
                        # caught by _bounded_refresh and an unclassified error by
                        # _total_refresh one layer out; both are total failures for
                        # this source, so both mark the same surfaces. Handing the
                        # same closure to each is what keeps them from drifting.
                        degrade = _feed_degrader(app, name, entry)
                        group.create_task(
                            _total_refresh(
                                name,
                                entry,
                                _bounded_refresh(entry, refresh(app, client), degrade),
                                degrade,
                            )
                        )
            except Exception:
                # DEFENSIVE, AND IT SHOULD BE UNREACHABLE. Every child is total, so
                # what is left is a bug in this cycle's own plumbing (a KeyError on
                # the cache map, a TaskGroup misuse). It stays because the loop dying
                # silently is the worst outcome available: the app would keep serving
                # last-known data forever with nothing to say why.
                #
                # This does NOT catch shutdown. CancelledError is a BaseException, and
                # a TaskGroup that is cancelled raises BaseExceptionGroup rather than
                # ExceptionGroup, so neither is an Exception and both pass straight
                # through to the lifespan that owns them.
                logger.exception("feed poll cycle failed unexpectedly")
            await _sleep_between_cycles(app)


# The per-system detail for a system that failed while the poll could not say WHY:
# a tripped refresh deadline cancels the gather before any feed is classified, and
# so does an unexpected error inside the refresher. Kept as a named fallback rather
# than deleted, because a health block with no detail at all would be worse than a
# vague one; every path that HAS a reason now carries it instead.
ALERT_FEED_UNAVAILABLE_DETAIL = "alert feed unavailable this poll"


def _alert_failure_details(entry: dict, detail: str) -> dict[str, str]:
    """Mark EVERY system this process polls as failed, with one shared reason.

    The system list comes from the health map's own keys for the reason the
    total-outage path below gives at length: that key set IS what this process
    polls (cache._fresh_alerts_entry seeds it from feeds.active_alert_feeds), so
    taking it from the map about to be rewritten keeps the failed set and the health
    write consistent by construction rather than by a second import agreeing with
    the first."""
    return dict.fromkeys(entry["health"], detail)


def _apply_alert_generation(
    entry: dict,
    fresh_alerts: list[dict],
    failed_systems: Mapping[str, str],
    now: float,
    *,
    served_empty: Iterable[str] = (),
    write_index: bool = True,
    headers: Mapping[str, float | None] | None = None,
    left: Iterable[str] = (),
) -> None:
    """Merge this poll's fresh alerts into the served index and rewrite per-system
    health. Shared by the partial-failure and the total-outage paths so the expiry
    re-filter, the retention cap and the health surface behave identically in both:
    a total outage is simply the case where nothing is fresh and EVERY system failed.

    failed_systems MAPS EACH FAILED SYSTEM TO WHY IT FAILED, and iterating it still
    yields exactly the failed system keys, which is all the merge below ever wanted.
    The reason is recorded verbatim into that system's last_error detail, so
    /api/status answers "why is this alert feed down" instead of leaving the answer
    in a log line nobody is reading at 03:00.

    served_empty NAMES THE SYSTEMS THAT DECODED A SERVED-EMPTY BODY (today only
    NJ Transit's; see feeds.njt_alerts_served_empty). They are NOT failed: their
    alerts are replaced wholesale like any other decode, their retained alerts are
    released, fresh_at advances and last_error stays null. The only thing this adds
    is a sentence on the health block, so an operator reading zero NJ Transit alerts
    can tell "upstream said there are none" from "upstream said nothing".

    left NAMES THE SYSTEMS A WOKEN FETCH LEFT TO THE NEXT SCHEDULED ONE (item 105; NJ
    Transit's alone). Neither fresh nor failed, so everything held of them stands as the last
    fetch left it: their alerts, retained ones under the clock they were retained by, and
    their health block whole. The next scheduled fetch settles all of it.

    Writes only the CONTENT fields (alerts, active) plus health. fetched_at, error
    and suppressed stay with the caller because they differ by path: fetched_at means
    "the last poll that decoded", so a total outage must not advance it.

    write_index=False rewrites health WITHOUT touching the served index, for the one
    caller whose index has never filled. Health must still be written there: a process
    that starts while every feed is down is exactly when an operator needs to see five
    degraded systems, and skipping this left /api/status reporting last_error null for
    all of them, i.e. the same "everything looks healthy while nothing works" that this
    change exists to remove. The index itself must stay None, because writing the
    merge's empty result would turn a warming deployment into one confidently serving
    "no active alerts".

    SAFE TO RUN ON CONSECUTIVE FAILING POLLS, which is what the total-outage path
    needs. The retention cap compares `now` against the retention START threaded out
    of health (prev_retained_since below), not against the previous poll, and the
    expiry re-filter drops on absolute ends_at. Both are therefore idempotent: a
    partial failure following a total one re-runs the same arithmetic over an
    already-shrunk index and reaches the same answer. No retention is double-charged
    and no retention clock restarts.
    """
    health = entry["health"]
    served_empty_systems = set(served_empty)
    left_systems = set(left)
    feed_headers = headers
    # Thread the prior retention clock through the pure merge so the cap measures
    # total time down, not time-since-this-poll.
    prev_retained_since = {
        system: h["retained_since"]
        for system, h in health.items()
        if h["retained_since"] is not None
    }
    standing = [a for a in entry["alerts"] or () if a.get("system") in left_systems]
    merged, retained_since = merge_alert_generations(
        entry["alerts"],
        [*fresh_alerts, *standing],
        failed_systems,
        prev_retained_since,
        now,
        ALERT_RETENTION_MAX_S,
    )
    for system, h in health.items():
        if system in left_systems:
            continue
        if system in failed_systems:
            # THE FETCH'S OWN REASON, sanitized the way every other system's detail
            # is. It used to be one fixed marker for every alerts failure, because
            # fetch_service_alerts returned only the failed feed KEYS: a connect
            # error, a 502, a per-feed deadline and an undecodable body all reached
            # /api/status as the same sentence, and the difference between them
            # lived only in the poll log. _sanitize_detail (not _sanitize_upstream)
            # because the reason arrives as text, the exception having been caught
            # inside the gather; the scrub is the same regex either way, so an httpx
            # message carrying a key-bearing URL cannot reach this surface. fresh_at
            # is kept so an operator can see how long ago the system last decoded.
            detail = failed_systems.get(system) or ALERT_FEED_UNAVAILABLE_DETAIL
            h["last_error"] = {"status": 502, "detail": _sanitize_detail(detail)}
            h["retained_since"] = retained_since.get(system)
            # content_at is NOT touched on a failed poll, for the same reason fresh_at
            # is kept: the last content time this system reported is what its retained
            # alerts are actually as of, and blanking it would turn an outage into an
            # unknown.
            # A system cannot be failed and served-empty in the same poll, and this
            # is what keeps a stale sentence from outliving the state it described.
            h["served_empty"] = None
        else:
            h["fresh_at"] = now
            h["retained_since"] = None
            h["last_error"] = None
            # THE FEED CLOCK THE DECODER ALREADY READ (contract 6.1). Absent from the
            # map means this system did not decode; present with None means it decoded
            # and its body carried no header, which is NJ Transit's served-empty state
            # and is a real answer rather than a gap.
            if feed_headers is not None and system in feed_headers:
                h["content_at"] = feed_headers[system]
            h["served_empty"] = (
                NJT_ALERTS_SERVED_EMPTY_DETAIL if system in served_empty_systems else None
            )
    if write_index:
        entry.update(alerts=merged, active=len(merged))


def _reconcile_alert_health(entry: dict) -> None:
    """Make the health map's keys match the feeds this process will actually poll.

    THE HEALTH MAP IS SEEDED ONCE, at cache construction, while the active set is
    re-read on every poll (feeds.active_alert_feeds calls njt_auth.credentials,
    which reads os.environ live). Those two can therefore disagree if credentials
    change in-process, and every other rule in this module reads the health map's
    keys as the authoritative system list, so the disagreement propagates:

      * CREDENTIALS DISAPPEAR. "njt" stays in health but leaves the active set, so
        it is neither fetched nor failed. _apply_alert_generation's not-failed
        branch then stamps fresh_at = now and last_error = None on it every poll,
        for a feed nobody is fetching, while merge_alert_generations deletes its
        alerts as neither fresh nor retained. Silent thinning under a green health
        surface, which is the exact failure the health map exists to prevent.
      * CREDENTIALS APPEAR. "njt" is fetched and merged but has no health key, so
        the retention clock threaded out of that map is never persisted for it. Its
        retained_since restarts at now on every failing poll and
        ALERT_RETENTION_MAX_S can never fire, so its alerts are carried forward
        indefinitely.

    Cold start is already safe (load_dotenv runs at feeds.shared import, well
    before main builds the cache), so this closes a structural gap rather than a
    live bug. It is four lines, it runs once per poll, and it means the rest of
    this module's "take the system list from health's own keys" rule stays true
    instead of being true only while the environment holds still.
    """
    active = active_alert_feeds()
    health = entry["health"]
    for system in active:
        # The same four keys cache._fresh_alerts_entry seeds, because everything
        # downstream reads them without a .get().
        health.setdefault(
            system,
            fresh_alert_health(),
        )
    for system in [s for s in health if s not in active]:
        del health[system]


async def _refresh_alerts(app: FastAPI, client: httpx.AsyncClient, *, woken: bool = False) -> None:
    """Refresh the active-alerts index. Same cache contract as the feeds: a failed
    poll keeps the last-known index and its fetched_at (the error is recorded but
    only surfaces to clients while the index has never filled).

    THE INDEX CONTENT MAY ALSO SHRINK ON A FAILED POLL. This used to say the index is
    replaced only on a poll that decoded, and that was the finding: a total outage
    left the index BYTE-FROZEN, so alerts that expired mid-outage stayed visible,
    the retention cap never fired, and per-system health kept reporting its last
    happy value while /api/alerts served the whole thing as a 200. Now a failed poll
    still never ADDS anything (there is nothing fresh to add) but it does re-run the
    expiry re-filter and the retention cap over the existing index, so content can
    shrink. That shrinkage is honesty, not data loss: what drops is exactly the
    alerts whose own ends_at has passed, plus systems held past
    ALERT_RETENTION_MAX_S, and the alternative is showing riders alerts that have
    demonstrably finished.

    A partial failure (some feeds down, not all) is still a SUCCESSFUL poll, but it
    no longer silently drops the down systems' alerts. It USED TO: fetch_service_alerts
    returns only the systems that decoded, so replacing the index wholesale deleted a
    down system's alerts while recording success, an asymmetry with the railroad
    arrivals that already retain per system. Now the poll carries the down systems'
    alerts forward through merge_alert_generations (bounded by an activity re-filter
    and a retention cap), and records per-system health so the partial outage is
    visible in /api/status even though the poll succeeds.

    On the all-feeds-failed path the poll-level 502 is still recorded and fetched_at
    still holds the last poll that decoded, but per-system health is no longer left at
    its last partial-poll value: every system asked is marked failed, so degraded_systems
    tells the truth during a total outage. That closes the blind spot AT THE SOURCE
    which R4's monitor had to work around by consulting the poll age first, because
    the frozen per-system map used to read fully healthy while every feed was down.

    `woken` is true of a refresh an assignment brought forward (_poll_alerts), which never mints
    for NJ Transit (item 105): fetch_service_alerts says how, and names what it left."""
    entry = app.state.alerts_cache
    _reconcile_alert_health(entry)
    left: tuple[str, ...] = ()
    try:
        # THIS REFRESHER OWNS ITS OWN DEADLINE rather than riding _bounded_refresh the
        # way the feed refreshers do (see _poll_alerts, which calls this directly).
        # REVIEW FIX: the generic wrapper catches the TimeoutError OUTSIDE this
        # function, so it could only call _note_failure; the total-outage machinery
        # below never ran and the index stayed byte-frozen. A trickling alerts feed is
        # exactly the shape REFRESH_DEADLINE_S exists to catch, so that route left the
        # headline defect of this change unfixed for the most likely way it happens.
        # Bounding the fetch here means both total-outage shapes, an all-feeds error
        # and a deadline, land on one path. One deadline, not two: nesting this inside
        # _bounded_refresh's identical 45s window would be a race over which fires.
        # Everything after this await is synchronous, so bounding the fetch bounds the
        # whole refresh.
        async with asyncio.timeout(REFRESH_DEADLINE_S):
            fetched = await main.fetch_service_alerts(
                client,
                stamp_readers=_alert_stamp_readers(app.state),
                **({"woken": True} if woken else {}),
            )
    except (RuntimeError, TimeoutError) as exc:
        # Every alert feed failed this poll, or the whole fetch outran the deadline.
        # Either way keep the last-known index. Unlike the single-fetch refreshers
        # (buses/subways), there is no httpx.HTTPError to catch here:
        # fetch_service_alerts gathers every feed with return_exceptions=True, so a
        # per-feed HTTP or decode error is captured inside it and only the all-failed
        # RuntimeError ever propagates. CancelledError is a BaseException, so a real
        # cancellation (app shutdown) still passes straight through.
        if isinstance(exc, TimeoutError):
            # Same status and wording _bounded_refresh used, so /api/status and the R1
            # stale surfaces read identically to before for this failure.
            _note_failure(
                entry,
                504,
                f"Upstream did not complete within the {REFRESH_DEADLINE_S}s refresh "
                "deadline; keeping last-known data.",
            )
            # A DEADLINE HAS NO PER-FEED REASONS TO CARRY. It cancels the gather
            # before any feed is classified, so every system gets this one sentence,
            # which at least names the deadline rather than leaving the block blank.
            failed_details = _alert_failure_details(
                entry, f"no alerts poll completed within {REFRESH_DEADLINE_S}s"
            )
        else:
            _note_failure(entry, 502, _sanitize_upstream(exc))
            # AllAlertFeedsFailed carries every feed's own reason; anything else
            # reaching here is a RuntimeError from somewhere else in the fetch, which
            # has no per-feed detail to give. Systems missing from feed_errors (the
            # health map and the gather disagreeing mid-poll) fall back inside
            # _apply_alert_generation rather than silently losing their entry.
            failed_details = _alert_failure_details(entry, ALERT_FEED_UNAVAILABLE_DETAIL)
            if isinstance(exc, AllAlertFeedsFailed):
                left = exc.left
                failed_details = {
                    system: exc.feed_errors.get(system, detail)
                    for system, detail in failed_details.items()
                    if system not in left
                }
        if entry["alerts"] is None:
            # NEVER FILLED: there is no index to re-filter, and writing the merge's
            # empty result would flip /api/alerts from its warming state to a 200
            # serving "no active alerts", which is the same false-green this change
            # exists to remove. But per-system health is still written, or a process
            # that started while every feed was down would report five perfectly
            # healthy systems for as long as the outage lasted.
            _apply_alert_generation(
                entry, [], failed_details, time.time(), write_index=False, left=left
            )
            return
        # Run the ordinary machinery with nothing fresh and every system asked failed.
        # health is seeded from the ACTIVE feed set (cache._fresh_alerts_entry reads
        # feeds.active_alert_feeds), so its key set IS the list of systems this
        # process polls; taking it from the map we are about to rewrite keeps the
        # failed set and the health write consistent by construction rather than by a
        # second import agreeing with the first (_alert_failure_details is where that
        # happens). That matters more since 15b, because the active set is now smaller
        # than the full table on any deployment without NJ Transit credentials:
        # reading the table here would mark "njt" failed in a health map that never
        # had the key.
        _apply_alert_generation(entry, [], failed_details, time.time(), left=left)
        # suppressed is deliberately left alone: like fetched_at it describes the last
        # poll that DECODED, and this poll decoded nothing to recount. NOTE the
        # asymmetry this creates in /api/status, which the review flagged: `active` is
        # recomputed here from the shrunk index while `suppressed_planned` still comes
        # from the last decode, so during a long outage the two counts can be up to
        # ALERT_RETENTION_MAX_S apart. That is the lesser of the two evils. `active`
        # MUST match what /api/alerts is actually serving or status would misreport the
        # live index, whereas suppressed_planned counts not-yet-active work that only a
        # decode can observe, so freezing it is the honest option. fetched_at is the
        # field that dates both, which is why it must not advance on this path.
        return

    now = time.time()
    _apply_alert_generation(
        entry,
        fetched.alerts,
        fetched.failed,
        now,
        served_empty=fetched.served_empty,
        headers=fetched.headers,
        left=fetched.left,
    )
    # What a woken fetch left out it did not count either (item 105), so the count stands with the
    # rest of what is held of that system, until the next scheduled fetch counts them all.
    suppressed = entry["suppressed"] if fetched.left else fetched.suppressed
    entry.update(fetched_at=now, error=None, suppressed=suppressed)
    _note_alert_generations(entry, fetched.stamps)


def _alert_stamp_readers(state: object) -> dict[str, Callable[[], str | None]]:
    """Each stamped alert system's reader of the stamp of the generation the server holds,
    handed to fetch_service_alerts, which calls it where that system's own response arrives
    (item 37): feeds/alerts.py never reads the app's state. None where none is held. A fault is
    logged once for each archive's generation, so each is named apart."""

    def reader(archive: str) -> Callable[[], str | None]:
        return lambda: generation_stamp(
            f"/api/alerts ({archive})", static_generations.generation(state, archive)
        )

    return {system: reader(archive) for system, archive in STAMPED_ALERT_ARCHIVES.items()}


def _note_alert_generations(entry: dict, stamps: Mapping[str, str | None]) -> None:
    """AlertFeed's stamps, as of each system's last decoded response (items 36 and 37).

    `stamps` holds, for each stamped system that DECODED this poll, the stamp read where its own
    response arrived (fetch_service_alerts), never one read here, after the gather: the gather
    waits for every feed, each for up to ALERT_FEED_DEADLINE_S, and a swap in that wait would
    label NJ Transit's alerts, fetched under the old generation, with the new one's stamp, and the
    page would join them to the new tables: one station's closure on another, where a swap
    renumbers stops. A system absent from `stamps` (it failed this poll, an undecodable body
    included, was left to the next scheduled one, or is not polled) keeps its stamp as it was,
    with the alerts kept with it; so do a poll in which every feed failed and the retention cap.
    A reading of None (no generation held when the response arrived, or a stamp that could not be
    made) leaves it off."""
    named = entry.setdefault("static_generations", {})
    for system, archive in STAMPED_ALERT_ARCHIVES.items():
        if system not in stamps:
            continue
        held = stamps[system]
        if held is None:
            named.pop(archive, None)
        else:
            named[archive] = held


async def _poll_alerts(app: FastAPI) -> None:
    """Refresh the alerts index every ALERT_POLL_INTERVAL_S for the app's lifetime, and sooner
    after an assignment that an alert system's stamp waits on, where there is time for it.

    THE WAKE (the design's "Open at the build" item 85). An assignment of an archive in
    STAMPED_ALERT_ARCHIVES, a first one or a replacement, ends this loop's sleep as poll_wake
    ends the trains poll's, where enough of the minute is left (item 111, below): set during a
    fetch, the next starts when that one ends; set during the sleep, the sleep ends then. This
    loop awaits one fetch at a time, so none is ever started beside another. A cold start's four
    assignments are at most four more fetches in its first minute.

    A WAKE ADDS A FETCH AND MOVES NO SCHEDULED ONE (item 111). The minute runs from the end of the
    last scheduled fetch, and a woken one does not start it again: after one the loop sleeps what is
    left of it. A wake starts a fetch only where ALERT_FEED_DEADLINE_S and ALERT_FETCH_MARGIN_S of
    the minute are left, so a fetch that ends within the two has ended before the minute is up; a
    wake that comes later is answered by the scheduled fetch, at its own second. (Out for 17 s, one
    feed's wait, a fetch woken five seconds before the minute's end put the scheduled one off by
    twelve, and into an outage of the issuer's that it would have missed.) One that outlasts both
    can put the scheduled one off, by at most what it outlasts them by: 20 s and its own ending,
    since REFRESH_DEADLINE_S bounds the wait and not what follows it. A fetch that starts because
    the minute is up is a scheduled one, whatever else is set.

    A FETCH THE WAKE STARTS NEVER MINTS (item 105). It is told so, and asks NJ Transit with the
    token the pollers are being served or not at all: brought forward, a fetch that could mint can
    meet a refused token while the issuer is down for a moment the schedule would have missed. The
    trains poll's own wake is another matter, and may mint (_sleep_between_cycles; item 112).

    A separate task from _poll_feeds (own client, slower cadence): alerts change
    slowly and the feeds are large, and keeping it independent means an alert-feed
    outage never delays a position poll. Anything unexpected is logged rather than
    allowed to kill the loop, matching _poll_feeds.

    NO TASKGROUP HERE, DELIBERATELY (C4). This cycle has exactly ONE child, so the
    await below already IS the join: there is no sibling to orphan and no generation
    that can overlap its successor. What C4 changes here is the other half, the
    child's totality: an unexpected error is now recorded against the alerts cache
    rather than escaping into the cycle handler, which used to log it while leaving
    /api/status reporting the alerts feed as fine. Adding a group around a single
    child would be ceremony that implies a guarantee the await already provides."""
    # Whether the wake started the fetch below. Handed on only where it did, so a stand-in for the
    # refresh or the fetch that takes no such word still stands in for a scheduled one.
    woken = False
    due = 0.0
    async with httpx.AsyncClient(timeout=30) as client:
        while True:
            try:
                # Same whole-task deadline as the feed refreshers (REFRESH_DEADLINE_S
                # < the 60s alerts cadence): a trickling alerts feed can no longer
                # wedge this loop forever, and a timeout keeps the last-known index.
                # The deadline lives INSIDE _refresh_alerts rather than in
                # _bounded_refresh here, because a timeout has to run the alert-specific
                # outage machinery (expiry re-filter, retention cap, per-system health)
                # and the generic wrapper cannot: it catches the timeout outside the
                # refresher, where the only thing it can do is record the error.
                entry = app.state.alerts_cache
                await _total_refresh(
                    "alerts",
                    entry,
                    _refresh_alerts(app, client, **({"woken": True} if woken else {})),
                    # An unclassified failure is a TOTAL outage as far as the health
                    # map is concerned, and running the shared generation applier is
                    # what keeps the expiry re-filter and the retention cap honest on
                    # a poll that died halfway. write_index is False while the index
                    # has never filled, for the same reason the total-outage path
                    # gives: writing the merge's empty result would turn a warming
                    # deployment into one confidently serving "no active alerts".
                    lambda: _apply_alert_generation(
                        entry,
                        # Same reasoning as the total-outage path above, and taken
                        # from the same place for the same reason: the health map's
                        # own keys, never the URL table. No per-feed reason exists on
                        # this path either, because the refresher died before it
                        # classified anything; _total_refresh records the real cause
                        # against the poll-level error.
                        [],
                        _alert_failure_details(entry, ALERT_FEED_UNAVAILABLE_DETAIL),
                        time.time(),
                        write_index=entry["alerts"] is not None,
                    ),
                )
            except Exception:
                # Defensive and, as in _poll_feeds, unreachable by construction now
                # that the child is total: what is left is a bug in this cycle itself.
                # Shutdown passes through untouched (CancelledError is a
                # BaseException, and _total_refresh re-raises it).
                logger.exception("alert poll cycle failed unexpectedly")
            wake = getattr(app.state, "alerts_wake", None)
            if woken:
                left = due - _alerts_clock()
            else:
                left = ALERT_POLL_INTERVAL_S
                due = _alerts_clock() + left
            # Slept whatever is left: a cycle no wake touches always gives way here, one whose
            # interval is nothing or less included (the 2026-10-12 audit's A13).
            woken = await _sleep_unless_woken(wake, left)
            enough = alerts_feed.ALERT_FEED_DEADLINE_S + ALERT_FETCH_MARGIN_S
            if woken and (left := due - _alerts_clock()) < enough:
                # Too late in the minute for a fetch that is sure to end inside it, or past its end
                # after one that outlasted the margin. The next is the schedule's.
                woken = False
                if left > 0:
                    await asyncio.sleep(left)
            if not woken and wake is not None:
                # The scheduled fetch starts now, and is the one any wake set by now asks for.
                wake.clear()
