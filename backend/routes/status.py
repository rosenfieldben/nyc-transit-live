"""Alerts, operational status, and the readiness probe."""

from __future__ import annotations

import sys
import time
from collections.abc import Mapping
from typing import NamedTuple

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

import bus_static
import njt_auth
import static_data
import static_generations
import static_refresh
import static_shared
from cache import (
    FEED_RETENTION_MAX_S,
    FEED_STALE_AFTER_S,
    OPERATOR_STALE_AFTER_S,
    _feed_age,
)
from feeds import (
    FERRY_SYSTEM,
    PATH_SYSTEM,
    RAILROAD_FRESHNESS_SYSTEMS,
    SUBWAY_ROUTE_GROUPS,
    iter_rows,
)
from feeds import njt as njt_feed
from models import (
    HEALTH_BUS_INDEX_FAILED,
    HEALTH_FEED_CONTENT_STALE,
    HEALTH_GATING_CODES,
    HEALTH_NJT_MINT_ALLOWANCE,
    HEALTH_NJT_MINT_QUOTA,
    HEALTH_NJT_SCHEDULE_BEHIND,
    HEALTH_NO_FEED_FRESH,
    HEALTH_OBSERVATIONS_QUALIFIED,
    HEALTH_STATIC_REFRESH_FAILING,
    HEALTH_SUBWAY_GROUPS_DOWN,
    HEALTH_SUBWAY_LINES_DEGRADED,
    HEALTH_SUBWAY_ROUTE_UNMAPPED,
    HEALTH_SUBWAY_STATIC_FAILED,
    AlertFeed,
    HealthzResponse,
    StatusResponse,
)

router = APIRouter()


@router.get("/api/alerts", response_model=AlertFeed)
async def get_alerts(request: Request, response: Response) -> dict:
    """Active service alerts from the in-memory index: {fetched_at, served_at,
    alerts: [...]}, one entry per alert active now across the subway/bus/LIRR/MNR
    and NYC Ferry feeds.

    served_at is stamped here at response build (see THE THREE TIMESTAMPS in
    cache.py). THE FRESHNESS HEDGE KEYS ON fetched_at, NOT served_at: the frontend
    ages the banner/popup "alerts may be out of date" marker against fetched_at,
    because that only advances on a poll that decoded, while served_at is stamped per
    response and so is fresh by construction even when this index is one the poller
    could not refresh. The docstring used to say served_at here, which was the bug.
    Do not drop fetched_at from this payload; the client has no second request to get
    it from. no-store
    for the same reason as the live feeds: a cached copy would freeze served_at and
    lie about freshness. An index that decoded zero active alerts serves an empty
    list, NOT an error; a 503 surfaces only until the first successful poll fills
    the index (mirrors _serve_cached's warming path)."""
    entry = request.app.state.alerts_cache
    if entry["alerts"] is not None:
        response.headers["Cache-Control"] = "no-store"
        health_map = entry.get("health") or {}
        # THE ENVELOPE'S CONTENT CLOCK, by the same union discipline the arrivals
        # boards use: the oldest content time among the systems actually contributing,
        # and None if any of them cannot be dated rather than letting the others speak
        # for it. Equal to the oldest served alert's own observed_at, which is what
        # test_alerts_envelope_content_clock_equals_the_alerts_observed_at pins.
        contributing = {(alert.get("system") or "") for alert in (entry["alerts"] or [])} & set(
            health_map
        )
        clocks = [health_map[system].get("content_at") for system in sorted(contributing)]
        envelope_content_at = None if not clocks or any(c is None for c in clocks) else min(clocks)
        return {
            "fetched_at": entry["fetched_at"],
            "feed_timestamp": envelope_content_at,
            "served_at": time.time(),
            "alerts": entry["alerts"],
            # C2: the per-system block, projected from the health map C1 made
            # truthful. It rides HERE rather than only on /api/status because the
            # client never fetches /api/status: without it a partial alerts outage
            # (one feed down, four healthy) is a successful poll that advances the
            # top-level fetched_at, so the rider-facing freshness marker could not
            # see it. fresh_at is this system's last decode, which is exactly the
            # per-system fetched_at the shared contract asks for.
            "systems": {
                system: {
                    "fetched_at": health["fresh_at"],
                    "feed_timestamp": health.get("content_at"),
                    "ok": health["last_error"] is None,
                    "retained_since": health["retained_since"],
                }
                for system, health in health_map.items()
            },
            # Release 2, Step 3 (Q24; "Open at the build" items 22 and 36): by archive, the
            # stamp of the generation the server held when that system's alerts were last
            # fetched successfully (pollers._note_alert_generations), never the one held as it
            # answers. The page joins a system's alerts to its stations only while its own
            # stamp for them agrees.
            "static_generations": _fetched_generations(entry),
        }
    if entry["error"]:
        raise HTTPException(entry["error"]["status"], entry["error"]["detail"])
    raise HTTPException(
        status_code=503, detail="Alerts cache is warming up; try again in a few seconds."
    )


def _fetched_generations(entry: dict) -> dict[str, str] | None:
    """AlertFeed.static_generations (items 36 and 37): archive to the stamp of the generation
    the server held when that system's own alerts response arrived, in the poll that last
    decoded it, for each system static_generations.STAMPED_ALERT_ARCHIVES names (item 84); null
    where no such response has arrived under a held generation, and then left off the wire."""
    return dict(entry.get("static_generations") or {}) or None


@router.get("/api/status", response_model=StatusResponse)
async def get_status(request: Request, response: Response) -> dict:
    """Operational snapshot: per-feed cache freshness and last recorded error,
    bus route index state, static subway GTFS age, each static group's warmup
    state (loading / ready / failed), and each static ARCHIVE's download honesty
    (when it was last promoted, why the last download was rejected, how many have
    been rejected since). No secrets, no filesystem paths. A top-level
    served_at (this response's build time; see THE THREE TIMESTAMPS in cache.py) and
    no-store, matching the live feeds: status is a live operational read."""
    app = request.app
    response.headers["Cache-Control"] = "no-store"
    now = time.time()
    feeds = {}
    for name, entry in getattr(app.state, "feed_cache", {}).items():
        feed_age = _feed_age(entry)
        feeds[name] = {
            "fetched_at": entry["fetched_at"],
            "age_s": round(now - entry["fetched_at"], 1)
            if entry["fetched_at"] is not None
            else None,
            "feed_age_s": round(feed_age, 1) if feed_age is not None else None,
            "last_error": entry["error"],
        }
    static_gtfs = None
    try:
        mtime = static_data.SUBWAY_GTFS_ZIP.stat().st_mtime
        static_gtfs = {"mtime": mtime, "age_s": round(now - mtime, 1)}
    except OSError:
        pass  # not downloaded (yet); reported as null
    # Alert feed health: poll age, last recorded error, and the active vs held-back
    # planned counts. suppressed_planned is the not-yet-active work the last poll
    # excluded from the index, so an operator can see there is upcoming service work.
    alerts_entry = getattr(app.state, "alerts_cache", None)
    alerts = None
    if alerts_entry is not None:
        fetched_at = alerts_entry["fetched_at"]
        # Per-system health (14a-style visibility): `systems` exposes each alert
        # feed's last-decode time, whether its alerts are currently retained from a
        # down feed, any current failure AND WHY, and the one success worth a
        # sentence (`served_empty`, NJ Transit's zero-byte 200 meaning no active
        # alerts); `degraded_systems` is the sorted set of systems failing right
        # now, so a partial outage the poll-level fields (which stay green on a
        # partial failure) would hide is still surfaced. A served-empty system is
        # NOT degraded: it decoded, so it is absent from that list by construction.
        health = alerts_entry.get("health", {})
        alerts = {
            "fetched_at": fetched_at,
            "age_s": round(now - fetched_at, 1) if fetched_at is not None else None,
            "last_error": alerts_entry["error"],
            "active": alerts_entry["active"],
            "suppressed_planned": alerts_entry["suppressed"],
            "systems": health,
            "degraded_systems": sorted(
                system for system, h in health.items() if h["last_error"] is not None
            ),
        }
    return {
        # served_at = when this snapshot was built (this server's clock), so a
        # client can tell a live status read from a replayed cached one and can
        # skew-correct the ages below. The per-feed fetched_at/age_s/feed_age_s
        # remain server-derived (no browser clock involved).
        "served_at": now,
        "feeds": feeds,
        "bus_route_index": {
            "status": bus_static.status(),
            "partial": bus_static.is_partial(),
        },
        "static_subway_gtfs": static_gtfs,
        "subway_static": static_generations.static_status(app.state, "subway_static_status"),
        "railroad_static": static_generations.static_status(app.state, "railroad_static_status"),
        # PATH stays "failed" until a retry succeeds (single system, so an empty
        # load is a full failure, not a lenient GPS-only degradation), so its
        # warmup state must be visible in the operational snapshot the way every
        # other group's is. Railroad reaches that same failed-and-retrying state
        # only when EVERY system came back empty (R3); a partial load still
        # settles as ready, which is the lenient degradation described above.
        "path_static": static_generations.static_status(app.state, "path_static_status"),
        # Same single-system rationale as PATH: an empty ferry load is a full
        # failure, so the warmup state must be visible in the snapshot.
        "ferry_static": static_generations.static_status(app.state, "ferry_static_status"),
        # NJ Transit (15a), the only group with a FOURTH state. Besides loading /
        # ready / failed it can be "not-configured", which is what a deployment
        # without NJT_USERNAME and NJT_PASSWORD reports: no credentials means no
        # network attempt of any kind, so there is nothing failing and nothing
        # retrying. Publishing it distinctly is the whole point. An operator
        # reading "failed" would go looking for a broken upstream; one reading
        # "not-configured" knows the answer is a secret nobody set, and a
        # deployment that MEANT to run NJT can see at a glance that it is not.
        "njt_static": static_refresh.njt_static_status(app.state),
        # NJ TRANSIT MINTING, beside the group state rather than inside it (Audit 5,
        # F05). The group state answers "can I serve NJ Transit"; this answers "why
        # am I not asking NJ Transit for a token right now", which since F05 is a
        # state the app can be in for half an hour at a time with no request going
        # out at all. Null whenever a mint may be attempted, so an operator reads
        # this key only when there is something to read.
        #
        # IT IS THE ONLY SURFACE THAT COVERS A COLD START. In a running process the
        # cooldown also reaches the njt feed's last_error through the poller's arm,
        # but during a cold start the feed poller is gated off behind a static group
        # that is still loading, so a cooldown holding the warmup back would appear
        # nowhere. Read off the token cache for the reason /healthz reads the quota
        # flag off it: that cache is what every mint in this process goes through,
        # so the answer cannot be stale the way a flag somebody remembered to set
        # could be.
        "njt_mint_cooldown": _njt_mint_cooldown(),
        # THE DAILY ALLOWANCE (Audit 6, A01): the Eastern day, the getToken POSTs this
        # process has sent on it, the limit, and whether it is holding until the next
        # Eastern midnight. Off the same cache, for the same reason as the cooldown.
        "njt_mint_allowance": njt_auth.TOKEN_CACHE.allowance(),
        # Per-ARCHIVE download honesty (C5), beside the group states above rather
        # than inside them: a group state answers "can I serve this system", these
        # answer "which schedule am I serving it from, since when, and, where a download
        # was tried and failed, why no newer one". Read together they make the
        # deliberate ready-but-behind state legible, the one a refresh enters when a
        # publication fails its gates and the generation held keeps serving. The contract
        # monitor reads one thing here, whose refresh is failing when /healthz says one is:
        # it watches the publications themselves from the upstream side, so the two vantage
        # points stay independent on purpose.
        "static_archives": _static_archives(app.state, now),
        # THE INTERPRETER'S VERSION (the design's "Open at the build", item 12): zipfile's
        # search for an archive's end record reaches a different distance on different patch
        # releases of one minor version, so whether a body followed by 65,536 bytes opens,
        # and so whether a refresh reaches its content, is the running interpreter's. The
        # deployment pins "3.12" and no more (nixpacks.toml); the day-one read records which.
        "python_version": sys.version,
        "subway_feeds": getattr(app.state, "subway_feed_health", None),
        # The route-to-group table's check (Amendment 1, Q1): the routes it lacks, by name,
        # for the code /healthz raises over them (models.HEALTH_SUBWAY_ROUTE_UNMAPPED).
        "subway_unmapped_routes": _unmapped_subway_routes(app.state),
        "railroad_feeds": getattr(app.state, "railroad_feed_health", None),
        # The position ladder's counts per railroad system (contract 6.3), beside
        # railroad_feeds rather than inside it: see models.StatusResponse.
        "railroad_positions": _railroad_positions(app),
        "path_feeds": getattr(app.state, "path_feed_health", None),
        "ferry_feeds": getattr(app.state, "ferry_feed_health", None),
        # NJ Transit's, the operator copy of its failure that was written on every poll and
        # served nowhere (the 2026-10-12 record's H5) until Amendment 1's Q5 named a failing
        # NJ Transit on /healthz, which an operator then needs to read the failure beside.
        "njt_feeds": getattr(app.state, "njt_feed_health", None),
        # THE EVIDENCE THE REFRESH TRIGGERS ON (Release 2, Step 2): the three runs under the
        # generation held, read the way /healthz reads them, and which raise
        # njt-schedule-behind, so the operator, and the monitor's note on the code, can
        # say which witness raised it.
        "njt_evidence": _njt_evidence(app.state),
        "alerts": alerts,
    }


def _railroad_positions(app) -> dict[str, dict]:
    """Each railroad system's position-ladder counts, read off the per-system blocks
    /api/railroads serves (pollers._system_freshness writes them), or {} before the
    first railroad decode.

    A PROJECTION, NOT A SECOND RECORD, so the operator's snapshot and the rider's
    envelope cannot disagree about a count, and the last-known rule a failing system's
    block follows reaches this key without being restated here. A system whose block
    carries no counts yet is absent rather than null.
    """
    entry = getattr(app.state, "feed_cache", {}).get("railroads") or {}
    return {
        system: block["positions"]
        for system, block in sorted((entry.get("systems") or {}).items())
        if block.get("positions") is not None
    }


def _static_archives(state: object, now: float) -> dict[str, dict]:
    """static_archives: each archive's download record (static_shared.archive_status), with
    the generation readers hold and its refresh's fields (the design's 3.5): the subway's, the
    railroads', PATH's and the ferry's (static_refresh.archive_entries, Step 4b) and NJ
    Transit's (static_refresh.njt_archive_entry).

    `refresh_failing` is which of static-refresh-failing's arms hold for the archive at this
    read, by the rule and the clock /healthz uses (the review round's F5: the code named
    nothing that said which arm, and the age arm's start, last_good_at, was on no surface).
    Null with no refresh to judge, as before the cold start's first check."""
    archives = static_refresh.archive_entries(state, static_shared.archive_status(), now=now)
    njt = static_refresh.njt_archive_entry(state, archives.get(static_refresh.NJT))
    if njt is not None:
        checked = njt.get("last_check") is not None
        njt["refresh_failing"] = list(_static_refresh_failing(state, now)) if checked else None
        archives[static_refresh.NJT] = njt
    return archives


def _njt_evidence(state: object) -> dict:
    """/api/status njt_evidence: the runs static_refresh.read_evidence reads, the ones held
    under the generation the process holds, and which have held past their hold."""
    evidence = static_refresh.read_evidence(state)

    def run(found: object) -> dict | None:
        return found._asdict() if found is not None else None  # type: ignore[attr-defined]

    return {
        "behind": run(evidence.behind),
        "miss": run(evidence.miss),
        "stop": run(evidence.stop),
        "raised_by": list(evidence.raised_by()),
    }


def _any_refresh_failing(state: object, now: float) -> bool:
    """Whether static-refresh-failing holds for ANY of the six archives ("Open at the build",
    item 67): /healthz's one code, whose archives static_archives.<archive>.refresh_failing
    names."""
    return bool(_static_refresh_failing(state, now)) or any(
        static_refresh.public_failing_arms(
            static_refresh.public_record(state, archive),
            static_generations.generation(state, archive),
            now=now,
        )
        for archive in static_generations.ARCHIVES
    )


def _static_refresh_failing(state: object, now: float) -> tuple[str, ...]:
    """static-refresh-failing's arms for NJ Transit now (static_refresh.refresh_failing_arms),
    with the mint holds the token cache recorded; none without a refresh worker."""
    worker = getattr(state, "static_refresh", None)
    record = worker.njt if isinstance(worker, static_refresh.RefreshWorker) else None
    return static_refresh.refresh_failing_arms(
        record,
        static_refresh.njt_generation(state),
        now=now,
        holds=njt_auth.TOKEN_CACHE.mint_hold_spans(),
    )


def _njt_mint_cooldown() -> dict | None:
    """The NJ Transit mint cooldown for the snapshot, or None when there is none.

    `seconds_remaining` is the machine half and `detail` the human one, and both
    come from a single read of the cache so the number and the sentence cannot
    disagree. The detail names the failure that started the window, which is
    already free of any getToken body by construction (Audit 4, F3).
    """
    running = njt_auth.TOKEN_CACHE.cooldown()
    if running is None:
        return None
    remaining, detail = running
    return {"seconds_remaining": round(remaining, 1), "detail": detail}


# The prose each gating code contributes to `reasons`. Verbatim from before F1:
# these strings are what a deploy log has said for two years, and the codes exist
# so nothing has to parse them.
_HEALTH_REASONS = {
    HEALTH_NO_FEED_FRESH: "no feed has fresh data",
    HEALTH_BUS_INDEX_FAILED: "bus route index failed to build",
    HEALTH_SUBWAY_STATIC_FAILED: "subway static GTFS failed to load",
}


def _health_codes(
    *,
    cache: dict,
    bus_index_status: str,
    subway_static_status: str | None,
    subway_feed_health: dict | None,
    njt_mint_quota: bool,
    now: float,
    observations_qualified: bool = False,
    njt_mint_allowance: bool = False,
    subway_lines_degraded: bool = False,
    subway_route_unmapped: bool = False,
    njt_schedule_behind: bool = False,
    static_refresh_failing: bool = False,
) -> list[str]:
    """Every degraded classification true of this instance right now, as codes.

    Pure and injected so the bands are testable without a client or a clock, the
    same shape the contract monitor's checks use. Returns codes in a fixed order
    so two probes of an unchanged instance compare equal.

    A feed is fresh if it has data AND neither (a) the upstream content was stale
    at the last poll (feed_age; unknown is tolerated, having data beats penalizing
    a missing timestamp) nor (b) the poll loop has stalled (now - fetched_at).
    The poll-age term catches a stuck poller that keeps serving frozen last-good
    data, which feed_age alone cannot see. Both use server-recorded times, so no
    clock skew. The `<` boundary matches the frontend (helpers.js flags at
    age >= FEED_STALE_AFTER_S).
    """
    codes: list[str] = []
    fresh, content_stale = [], []
    for name, entry in cache.items():
        if entry["data"] is None:
            continue
        feed_age = _feed_age(entry)
        upstream_ok = feed_age is None or feed_age < FEED_STALE_AFTER_S
        if not upstream_ok:
            content_stale.append(name)
        poll_ok = (now - entry["fetched_at"]) < FEED_STALE_AFTER_S
        if upstream_ok and poll_ok:
            fresh.append(name)
    if not fresh:
        codes.append(HEALTH_NO_FEED_FRESH)
    if bus_index_status == "failed":
        codes.append(HEALTH_BUS_INDEX_FAILED)
    # A failed subway static load is degraded (symmetric with the bus index), but
    # it retries in the background, so this clears once a retry succeeds. "loading"
    # is not degraded (cold-start warmup). Railroad static is intentionally omitted
    # (its failure is a lenient GPS-only degradation, per the handler docstring).
    if subway_static_status == "failed":
        codes.append(HEALTH_SUBWAY_STATIC_FAILED)

    # NEW WITH F1, AND NOT A REASON TO 503. One endpoint serving content that is
    # lagging is a real degradation a human should see, and no reason at all to
    # refuse a build: the status code is read only while a deployment is being
    # promoted (see models.HEALTH_GATING_CODES), and the upstream being late is a
    # property of the world rather than of the code being promoted. Gating on it
    # would block a good deploy for something no deploy can fix, and would keep
    # blocking for as long as the upstream lagged. A restart is not the alternative
    # being weighed here: the platform does not restart a live container on this
    # probe at all. Note the granularity this reports at, because it is not
    # the obvious one: feed_cache is keyed per ENDPOINT (subways, railroads, path,
    # ferry, buses), so this names an endpoint and never a subway line group. One
    # frozen group still reaches here, because feeds/subway.py folds the eight
    # group headers with min() and hands the cache the OLDEST of them.
    if content_stale:
        codes.append(HEALTH_FEED_CONTENT_STALE)

    # ALSO NEW, ALSO NOT A REASON TO 503, and the one place a threshold had to be
    # chosen rather than reused. The app carries no notion of "most groups": the
    # contract monitor's own _evaluate_subway bands on all-vs-some, which is the
    # house precedent and is deliberately not what this does. All-vs-some is right
    # for the monitor, which is reading the eight upstreams directly and can call a
    # single dead group a WARN. It is wrong here, because this is the only signal
    # that survives to something which watches: below a majority the map still
    # draws most lines and a single flapping group every six hours is how a monitor
    # gets muted, while above it a rider sees a mostly empty map and the probe
    # still answers 200.
    if _most_subway_groups_down(subway_feed_health):
        codes.append(HEALTH_SUBWAY_GROUPS_DOWN)

    # THE BUDGET, NOT AN OUTAGE, and the only code here that describes something
    # about US rather than about an upstream. NJ Transit issues ten tokens per
    # account per Eastern day (njt_auth.DAILY_MINT_LIMIT, observed 2026-09-02) and
    # this instance shares that account with the contract monitor and with every
    # fixture pull. When the eleventh is refused, the NJ Transit layer goes dark
    # while NJ Transit itself is perfectly healthy, and every other signal the app
    # publishes says exactly what a real outage says: njt_static "failed", the njt
    # feed erroring, the archive's last_download_error set. This code is the one
    # place the difference is written down.
    #
    # NOT GATING, and see HEALTH_GATING_CODES for the reason, which is stronger
    # here than for any other non-gating code because gating has a PRICE rather than
    # merely no benefit: a 503 refuses the promotion, a refused promotion is retried,
    # and each fresh process mints on its first NJ Transit request. The probe would
    # spend the budget it exists to report.
    #
    # Read off the token cache rather than app.state because that cache is what
    # every mint in this process goes through, so the answer cannot be stale in the
    # way a flag somebody remembered to set would be. It clears itself on the next
    # mint that answers anything else, which after Eastern midnight is the first
    # one the warmup's retry schedule makes.
    if njt_mint_quota:
        codes.append(HEALTH_NJT_MINT_QUOTA)

    # CONTRACT 6.2, AND ALSO NOT A REASON TO 503. The only code read off what riders
    # are SERVED rather than off a feed, a warmup or a budget: some system has served
    # riders nothing current for as long as an operator tolerates. The rule, why its
    # threshold is the operator's and not the rider's, and its measured shape live at
    # models.HEALTH_OBSERVATIONS_QUALIFIED; the handler computes it off the arrivals
    # indexes with _systems_serving_nothing_current below and hands in the answer, so
    # this function stays pure over its inputs like every code above.
    #
    # LAST, so every ordered list this probe published before it keeps its order. And
    # DEFAULTED, so a caller that predates it keeps working: the F10 reproduction
    # (docs/reviews/audit-2026-09-05/f10_deadline_health_disagreement.py) calls this
    # with exactly the six keywords above. The handler always passes it.
    if observations_qualified:
        codes.append(HEALTH_OBSERVATIONS_QUALIFIED)

    # THIS PROCESS'S OWN BUDGET, AND NOT A REASON TO 503 (Audit 6, A01). Where
    # njt-mint-quota is NJ Transit refusing the account's eleventh mint, this is the
    # instance holding at its own allowance (njt_auth.DAILY_MINT_ALLOWANCE) so that the
    # rest of the ten stay for the monitor and for operator work. Not gating for the
    # reason the quota code is not: a refused promotion is retried, each fresh process
    # mints on its first NJ Transit request, and a probe that refused the build would
    # spend the budget this code exists to protect. LAST, and defaulted, for the reason
    # observations-qualified is.
    if njt_mint_allowance:
        codes.append(HEALTH_NJT_MINT_ALLOWANCE)

    # THE SUBWAY SERVING WITHOUT ITS LINES, AND NOT A REASON TO 503 (the two-mode rule,
    # claude/a02-publication-validation). A cold start promotes a publication whose
    # shapes.txt draws nothing, so the group is "ready" with every station and no line,
    # a state no code above sees; models.HEALTH_SUBWAY_LINES_DEGRADED says why it does
    # not gate and why it is read off what riders are served. The handler computes it
    # (_draws_a_line) and hands in the answer, as it does the allowance. LAST, and
    # defaulted, for the reason observations-qualified is.
    if subway_lines_degraded:
        codes.append(HEALTH_SUBWAY_LINES_DEGRADED)

    # A ROUTE THE ROUTE-TO-GROUP TABLE LACKS, AND NOT A REASON TO 503 (Amendment 1, Q1).
    # A live group served a route feeds.SUBWAY_ROUTE_GROUPS has no row for, so a station
    # board can miss that route's group among its expected contributors;
    # models.HEALTH_SUBWAY_ROUTE_UNMAPPED says why it is latched and never gates.
    # /api/status names the routes. LAST, and defaulted, for the reason
    # observations-qualified is.
    if subway_route_unmapped:
        codes.append(HEALTH_SUBWAY_ROUTE_UNMAPPED)

    # THE NJ TRANSIT SCHEDULE THIS PROCESS HOLDS IS NOT THE ONE ITS TRAINS RUN TO, AND NOT
    # A REASON TO 503 (the 2026-11-22 incident). The trains themselves say so, by their
    # own numbers, on every decode for ten minutes; models.HEALTH_NJT_SCHEDULE_BEHIND says
    # what a rider is shown meanwhile, what clears it and why it never gates. LAST, and
    # defaulted, for the reason observations-qualified is.
    if njt_schedule_behind:
        codes.append(HEALTH_NJT_SCHEDULE_BEHIND)

    # THE STATIC REFRESH CANNOT COMPLETE ITS CHECKS, AND NOT A REASON TO 503 (Release 2,
    # Step 2; Q4): models.HEALTH_STATIC_REFRESH_FAILING says what raises it and why it never
    # gates. LAST, and defaulted, for the reason observations-qualified is.
    if static_refresh_failing:
        codes.append(HEALTH_STATIC_REFRESH_FAILING)
    return codes


# The source a route outside the route-to-group table is named under when the static
# routes-per-station index lists it, beside the feed groups that served it.
UNMAPPED_IN_STATIC_INDEX = "static"


def _unmapped_subway_routes(state: object) -> dict[str, list[str]]:
    """Every subway route outside the route-to-group table (Amendment 1, Q1), with where it
    was seen: the feed groups that served it in this process (the poller's latch,
    pollers._refresh_subways) and UNMAPPED_IN_STATIC_INDEX when the static routes-per-station
    index names it. ONE ANSWER FOR BOTH SURFACES, /api/status's subway_unmapped_routes and
    /healthz's subway-route-unmapped, so the two cannot disagree.

    BOTH SIDES, BECAUSE MEMBERSHIP READS THE STATIC ONE. A station's expected groups come
    from the index (cache._expected_groups), so a route the index names and the table lacks
    expects nothing at the stations it serves, and a group failing there drops out of their
    boards unnamed: A03's shape, at those stations. The feed side alone missed that (this
    branch's adversarial round, its F2): such a route may never reach a feed under that id.
    The index is the held generation's, so it is read here rather than latched. Sorted, for
    a stable payload; typed defensively, because this reads app.state.
    """
    found: dict[str, set[str]] = {
        route: set(groups)
        for route, groups in (getattr(state, "subway_unmapped_routes", None) or {}).items()
    }
    generation = static_generations.subway(state)
    for routes in generation.station_routes.values() if generation is not None else ():
        for route in routes or []:
            if route not in SUBWAY_ROUTE_GROUPS:
                found.setdefault(route, set()).add(UNMAPPED_IN_STATIC_INDEX)
    return {route: sorted(found[route]) for route in sorted(found)}


def _draws_a_line(routes: list) -> bool:
    """Whether the route lines being served draw anything: a polyline of two points or
    more, the measure validate_subway_geometry applies to a publication."""
    return any(len(line) >= 2 for route in routes for line in route.get("polylines", ()))


class _ServedSystem(NamedTuple):
    """One system's served arrival rows, as _systems_serving_nothing_current reads them.

    `rows` is whatever nesting that system's index uses (a flat list per stop for NJ
    Transit, {stop: {bucket: [row]}} for the rest), walked with feeds.iter_rows so this
    rule and the retention stamp cannot disagree about what a row is. None, as opposed
    to an empty container, means the system has NO ENTRY in its index at all, which is
    one of the facts _was_dropped turns on. `block` is the system's per-system
    freshness block, which every family passes since Amendment 1's Q5 (see
    _served_arrival_systems), and `first_attempt` is when this process first tried its
    family's poll (pollers._note_first_attempt), the clock a never-decoded system is aged
    by in _dark_past_the_operator_band.
    """

    rows: object
    age_gated: bool
    block: Mapping | None = None
    first_attempt: float | None = None


def _row_is_past_the_operator_band(row: Mapping, age_gated: bool, now: float) -> bool:
    """Whether this row, by itself, is nothing an operator counts as current.

    THE OPERATOR'S RULE, AND DELIBERATELY NOT THE RIDER'S. A board qualifies a row for a
    rider at FEED_STALE_AFTER_S (90 s, the design's OBS_FRESH_S) and every carried-forward
    row at once (design 3.2). An operator is told at OPERATOR_STALE_AFTER_S (600 s, the
    contract monitor's header band, with its strict `>`), and
    models.HEALTH_OBSERVATIONS_QUALIFIED says why the two audiences get two numbers.
    Three clauses:

      - A row with a clock is aged by it, reported and carried forward alike, and counts
        only once it is MORE than OPERATOR_STALE_AFTER_S old. A group down for one poll
        serves carried-forward rows seconds old: its riders read "showing last known",
        and nothing about it is an operator's business yet. Kept failing, its rows pass
        the band, or the cap takes them and _was_dropped answers.
      - A row with no clock counts at once when its system dates rows: it cannot be
        aged, and a provider that dates rows leaving one undated is an anomaly at any
        age (design 3.2, clause c). One whose provider never dates (Metro-North) does
        not: its age is unknowable by design. A Metro-North failure reaches the operator
        through _was_dropped once the cap takes its carried rows; in a total railroad
        outage no merge runs, so its rows are not carried, only pruned as each departs
        (Amendment 1's Q9), and the code names LIRR instead, once LIRR's remaining rows
        have aged past the band, until the last of them departs.
      - A row whose provenance is neither "reported" nor "retained" (unknown, absent, or
        a position value no prediction can carry) counts at once, read the pessimistic
        way the client's fail-safe reads it (design 3.1).
    """
    provenance = row.get("provenance")
    if provenance not in ("reported", "retained"):
        return True
    observed_at = row.get("observed_at")
    if observed_at is None:
        return age_gated
    return now - observed_at > OPERATOR_STALE_AFTER_S


def _was_dropped(system: _ServedSystem, now: float) -> bool:
    """The ladder's last rung: failing past the retention cap, with nothing left to serve.

    DECIDED BY HOW LONG THE SYSTEM HAS BEEN FAILING, NEVER BY WHETHER ITS RETENTION
    CLOCK IS SET, because that clock does not stay stopped once the cap fires. The poll
    that passes the cap drops the rows and writes retained_since None. On the next
    failed poll pollers._merge_feed_systems rebuilds the previous clocks only from
    blocks whose retained_since is set, so feeds.merge_system_generations opens a NEW
    window at `now`, with nothing left to carry. A rule that read "retained_since None"
    as "the cap fired" was therefore true on the cap poll alone, then quiet until the
    new window capped in turn. Measured on that first version: ACE failing for 45
    minutes at a 22 s poll under the 600 s cap published the code on 3 of the 94 polls
    after the first cap poll. fetched_at is the clock that holds still for the whole
    outage (a failing system keeps its last decode time), so the rule ages that.

    FOUR FACTS, ALL REQUIRED:
      - ok is False: failing now. A healthy system serving nothing has nothing running.
      - fetched_at is set: it has decoded in this process. One that never has took
        nothing from anyone here. That includes a group already failing when this process
        started, which the other road names since Amendment 1's Q5, from this process's
        first attempt (_dark_past_the_operator_band).
      - NO ENTRY in its index (rows None, not an empty container). A TOTAL outage
        returns before any merge runs: _mark_all_systems_failed flips every ok and the
        index keeps every entry, an empty one included, so an empty entry means nothing
        was taken away. The F10 reproduction
        (docs/reviews/audit-2026-09-05/f10_deadline_health_disagreement.py) drives
        exactly that over eight groups, and a version that read the block alone reported
        all eight as dropped. test_a_total_outage_leaves_an_empty_entry_undropped pins
        both sides.
      - now - fetched_at >= FEED_RETENTION_MAX_S: failing at least as long as the cap,
        the same env-seam value the merge reads and the same `>=`. A system failing
        inside its window with nothing to carry (it went down holding no rows) also has
        no entry, and this clause is what keeps it quiet.

    THE CAP, NOT THE OPERATOR BAND, and in production the two are one number, 600 s
    (cache.FEED_RETENTION_MAX_S and cache.OPERATOR_STALE_AFTER_S). A failing subway
    group or railroad, the systems that retain, therefore reaches the operator at about
    ten minutes by either road: its carried rows aging past the band, or the cap taking
    them. A system that does not retain (NJ Transit, the ferry, PATH) and fails while
    serving nothing, or whose last kept row has departed (Amendment 1's Q9 prunes it), has
    no row to age and none to drop, and neither has a total railroad outage once its last
    kept row has departed (the prune keeps each system's key, emptied, so an emptied entry
    is never read as one the merge removed): since Amendment 1's Q5 those reach the
    operator by the other road, _dark_past_the_operator_band. This road reads the cap
    because once the rows are gone riders are served nothing at all, whatever any band
    says. The contract tier compresses the cap and never the band, which is why its outage
    scenario reaches the code by this road first.

    MEASURED FROM THE LAST DECODE, while the merge's window counts from the first failed
    poll, so the two edges sit one poll interval apart: a system that went down holding
    nothing can be named up to one interval before its window closes. A system still
    carrying rows never reaches this function, because its rows decide it.
    test_healthz_names_a_dropped_group_on_every_poll_of_its_outage in
    backend/tests/test_api.py drives the real refresher through the cap and 94 polls
    past it.
    """
    block = system.block
    if block is None or system.rows is not None:
        return False
    fetched_at = block.get("fetched_at")
    return (
        block.get("ok") is False
        and fetched_at is not None
        and now - fetched_at >= FEED_RETENTION_MAX_S
    )


def _dark_past_the_operator_band(system: _ServedSystem, now: float) -> bool:
    """Amendment 1's Q5: a system failing, or never decoded, with no row served, dark for
    longer than the operator band.

    THE FOUR STATES, AS AN OPERATOR HEARS THEM. Fresh and empty (ok, no row) says nothing:
    an empty feed is an ordinary overnight state. Stale is the row rule
    (_row_is_past_the_operator_band), which only a system serving rows reaches. Failed and
    never decoded are read off the block's `ok` and named once the system has been dark
    for more than OPERATOR_STALE_AFTER_S, the band the row rule uses, with its strict `>`:
    counted from its last decode (`fetched_at`) or, never decoded in this process, from
    the first attempt this process made at its family's poll (`first_attempt`). NEVER FROM
    `retained_since`, which starts over after the retention cap (the 2026-10-12 record's H4):
    a rule reading it would go quiet on the poll after the cap and stay quiet until the
    next window capped.

    WHAT THE DROPPED RUNG (_was_dropped) COULD NOT SEE, and this does: a system that never
    decoded here; PATH, the ferry and NJ Transit failing with nothing to show, or once
    their last kept row has departed (Q9); a total outage whose entries are empty rather
    than absent; and an LIRR outage after a headerless success (PR #138's F1), which has
    no content clock for feed-content-stale to age. A family that is not configured never
    polls and is not handed to this rule (_served_arrival_systems).
    """
    block = system.block
    if block is None or block.get("ok") is not False:
        return False
    dark_since = block.get("fetched_at")
    if dark_since is None:
        dark_since = system.first_attempt
    return dark_since is not None and now - dark_since > OPERATOR_STALE_AFTER_S


def _systems_serving_nothing_current(systems: Mapping[str, _ServedSystem], now: float) -> list[str]:
    """The systems serving riders nothing current, sorted: the observations-qualified rule.

    CURRENT IN THE OPERATOR'S SENSE. A system counts when it serves at least one row and
    EVERY one of them is past the operator band (_row_is_past_the_operator_band), or when
    it serves none because the retention cap dropped them (_was_dropped), or when it serves
    none and has been failing, or has never decoded, for longer than the band
    (_dark_past_the_operator_band, Amendment 1's Q5). A rider is told
    far sooner and one row at a time, at FEED_STALE_AFTER_S; this code tells the
    operator, at OPERATOR_STALE_AFTER_S, and never at the rider's threshold
    (models.HEALTH_OBSERVATIONS_QUALIFIED says why). One row inside the band keeps a
    whole system quiet, and that threshold is measured rather than chosen:
    models.HEALTH_OBSERVATIONS_QUALIFIED has the LIRR numbers that rule out a version
    where any one row would do.

    A system serving no rows is quiet while it is healthy (a group with nothing running
    right now) and while it has been dark for no longer than the band: one failing inside
    its retention window with nothing to carry, one a total outage caught holding an empty
    entry, one that has never decoded, and a family in a total outage whose last kept row
    has departed. Past the band each of those is named, from its block (Amendment 1's Q5),
    which closed models.HEALTH_OBSERVATIONS_QUALIFIED's two KNOWN BLIND SPOTS; and a system
    the cap has dropped is named by that rung on every poll until it decodes again
    (_was_dropped says why that needed saying).

    Pure and clock-injected, like _health_codes; the healthz handler builds `systems`
    off app.state with _served_arrival_systems.
    """
    serving_nothing = []
    for name in sorted(systems):
        system = systems[name]
        rows = list(iter_rows(system.rows))
        if rows:
            if all(_row_is_past_the_operator_band(row, system.age_gated, now) for row in rows):
                serving_nothing.append(name)
        elif _was_dropped(system, now) or _dark_past_the_operator_band(system, now):
            serving_nothing.append(name)
    return serving_nothing


def _served_arrival_systems(state: object) -> dict[str, _ServedSystem]:
    """Every arrivals index this instance serves, one entry per system, off app.state.

    Named by kind so a subway group and a railroad can never collide: "subway:ACE",
    "railroad:LIRR", "path", "ferry", "njt". ARRIVAL ROWS ONLY: vehicle positions get
    their own age gate in contract 6.3, and alerts are governed by retention rather than
    by age (design 3.3), so neither is read here.

    THE SUBWAY IS READ PER GROUP, from subway_arrivals_by_system, and not from the
    combined index a board is built from, because the combined index no longer says
    which group a row came from: a subway row names a route, not a feed group, and
    combine_group_arrivals has already deduplicated and trimmed across groups.

    EVERY SYSTEM IS AGE-GATED BUT A RAILROAD OUTSIDE feeds.RAILROAD_FRESHNESS_SYSTEMS,
    and the set is read rather than restated. It is the one place the railroad whose
    header is not a usable clock is named (design 4.2), and that railroad's rows carry
    no observed_at at all, so gating them would qualify a whole railroad forever.

    EVERY FAMILY PASSES ITS BLOCKS SINCE AMENDMENT 1's Q5, which reads a failing or
    never-decoded system off its block's `ok` (_dark_past_the_operator_band), and each
    system carries its family's first-attempt clock from the same cache entry
    (pollers._note_first_attempt). Only the subway groups and the railroads retain, and
    only their indexes are keyed by system, which is what lets an ABSENT entry mean the
    merge removed it (_was_dropped). PATH, the ferry and NJ Transit keep their last rows
    on a failed poll, each until its time has passed (Amendment 1's Q9), and never
    retain, so ok False with retained_since None there is a failed poll rather than a cap
    that fired, and each index is one flat map with no per-system entry that could go
    missing: it is handed over as a map, empty before the first poll, never as None.

    A FAMILY THAT IS NOT CONFIGURED IS LEFT OUT: NJ Transit with no credentials
    (njt_static_status "not-configured") never polls, which is a deployment's choice and
    not an outage, the distinction the page keeps too (isNotConfigured in
    frontend/helpers.js).

    Typed defensively, because this reads app.state, whose indexes are None or absent
    before the first poll.
    """
    cache = getattr(state, "feed_cache", None) or {}

    def family(name: str) -> tuple[dict, float | None]:
        entry = cache.get(name) or {}
        return entry.get("systems") or {}, entry.get("first_attempt_at")

    systems: dict[str, _ServedSystem] = {}
    subway_rows = getattr(state, "subway_arrivals_by_system", None) or {}
    subway_blocks, subway_attempt = family("subways")
    for group in set(subway_rows) | set(subway_blocks):
        systems[f"subway:{group}"] = _ServedSystem(
            subway_rows.get(group), True, subway_blocks.get(group), subway_attempt
        )
    railroad_rows = getattr(state, "railroad_arrivals", None) or {}
    railroad_blocks, railroad_attempt = family("railroads")
    for system in set(railroad_rows) | set(railroad_blocks):
        systems[f"railroad:{system}"] = _ServedSystem(
            railroad_rows.get(system),
            system in RAILROAD_FRESHNESS_SYSTEMS,
            railroad_blocks.get(system),
            railroad_attempt,
        )
    for name, index, system in (
        ("path", "path_arrivals", PATH_SYSTEM),
        ("ferry", "ferry_arrivals", FERRY_SYSTEM),
        ("njt", "njt_arrivals", njt_feed.SYSTEM),
    ):
        if name == "njt" and static_refresh.njt_static_status(state) == "not-configured":
            continue
        blocks, attempt = family(name)
        systems[name] = _ServedSystem(
            getattr(state, index, None) or {}, True, blocks.get(system), attempt
        )
    return systems


def _most_subway_groups_down(health: dict | None) -> bool:
    """True when a strict majority of the subway feed groups failed their last poll.

    Typed defensively because this reads app.state, which is None before the first
    poll and could carry a partly-built shape during one; a health block that
    cannot be read is NOT reported as an outage, since "I do not know" and "most of
    the subway is down" are different answers and only one of them is alarming.
    """
    if not isinstance(health, dict):
        return False
    total, ok = health.get("total"), health.get("ok")
    if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
        return False
    if not isinstance(ok, int) or isinstance(ok, bool) or ok < 0:
        return False
    return (total - ok) * 2 > total


@router.get("/healthz", include_in_schema=False)
async def healthz(request: Request) -> JSONResponse:
    """Readiness probe for the platform (Railway points its healthcheck here).
    Unlike the always-200 /api/status snapshot, this returns 503 when the app
    can't serve fresh data.

    Lenient by design: ready as long as AT LEAST ONE feed has fresh data, so a
    misconfigured key (which only stops the bus feed) doesn't take down an
    otherwise-working subway map. Degraded when no feed is fresh, the bus route
    index build has failed, or the subway static load has failed (and is
    retrying). A still-LOADING static group or bus index is NOT degraded, so a
    cold-start deploy stays healthy through the warmup (within Railway's
    healthcheckTimeout) instead of flapping; the failed states, which retry,
    surface until a retry succeeds. Railroad static failure is deliberately NOT a
    reason: a system whose static did not load degrades to GPS-only (still useful)
    rather than taking the probe down, matching its lenient per-system loading.

    THE STATUS CODE AND THE CLASSIFICATION ARE TWO DIFFERENT ANSWERS since F1.
    `status`/`reasons`/503 mean what they always meant, "should traffic come
    here", and that question is asked exactly once: Railway reads this probe while
    a deployment is being promoted and stops reading it once the deployment is live
    (models.HEALTH_GATING_CODES carries the citation; a live container is restarted
    on a process exit under the separate restart policy, never on this probe). So
    the status code answers "may this build go live", and a lagging upstream is not
    a reason to refuse one. `degraded` means "is this instance sick", is a superset
    of the gating reasons, and is what the contract monitor reads: it is the only
    channel that says anything about a deployment that is ALREADY live, which is
    why the superset exists. Before F1 the monitor probed only /api/status and
    could tell that production was dead but never that it was ill.

    ONE OF THE CODES IS NOT A SICKNESS AT ALL. `njt-mint-quota` says this instance
    spent the NJ Transit account's ten mints for the Eastern day, so that layer is
    dark until midnight without anything being broken. It is published here because
    every other surface reports it exactly as it reports a real NJ Transit outage,
    and telling the two apart is otherwise a matter of finding the right log line.

    ONE OF THE CODES IS READ OFF WHAT RIDERS ARE SERVED. `observations-qualified` is
    computed from the arrivals indexes themselves (_served_arrival_systems), not from a
    feed header or a warmup state, and says some system is serving riders nothing
    current. models.HEALTH_OBSERVATIONS_QUALIFIED carries the rule, why
    feed-content-stale is not the same code, and why the threshold is a whole system
    rather than a single row."""
    app = request.app
    now = time.time()
    subway = static_generations.subway(app.state)
    codes = _health_codes(
        cache=getattr(app.state, "feed_cache", {}),
        bus_index_status=bus_static.status(),
        subway_static_status=static_generations.static_status(app.state, "subway_static_status"),
        subway_feed_health=getattr(app.state, "subway_feed_health", None),
        njt_mint_quota=njt_auth.TOKEN_CACHE.mint_quota_refused,
        now=now,
        observations_qualified=bool(
            _systems_serving_nothing_current(_served_arrival_systems(app.state), now)
        ),
        njt_mint_allowance=njt_auth.TOKEN_CACHE.mint_allowance_spent,
        subway_lines_degraded=subway is not None and not _draws_a_line(subway.routes),
        subway_route_unmapped=bool(_unmapped_subway_routes(app.state)),
        # Any of the three witnesses' runs held past its hold, under the generation held
        # (Q8, Q9; static_refresh.read_evidence reads them as /api/status njt_evidence does).
        njt_schedule_behind=bool(static_refresh.read_evidence(app.state).raised_by()),
        static_refresh_failing=_any_refresh_failing(app.state, now),
    )
    reasons = [_HEALTH_REASONS[code] for code in codes if code in HEALTH_GATING_CODES]
    # The service-alerts feed is deliberately NOT a health input. Alerts are a
    # decorative overlay (like railroad static): an alert-feed outage degrades only
    # the alerts layer and must not fail the readiness probe that gates the whole
    # app, so alerts_cache is not consulted here.
    # The PATH bridge feed, by contrast, IS a health input: it rides feed_cache
    # like the MTA feeds, so a fresh PATH poll counts toward the "at least one
    # fresh feed" test above. That is intentional (PATH trains are a real served
    # layer, not a decorative overlay), with one caveat worth knowing: the bridge
    # is an unofficial community service, so under a total MTA-upstream outage a
    # still-fresh PATH bridge alone keeps the probe green. That is acceptable
    # here (the app genuinely can serve PATH data, and a total MTA outage 503s
    # every instance identically, so there is no healthier instance to fail over
    # to); per-feed detail stays visible in /api/status regardless.

    body = HealthzResponse(
        status="fail" if reasons else "pass", reasons=reasons, degraded=codes
    ).model_dump()
    # `reasons` omitted when empty, byte-identical to the pre-F1 healthy body.
    # `degraded` is NOT omitted when empty: a watcher has to be able to tell "this
    # deployment classified itself and found nothing" from "this deployment is too
    # old to classify itself", and an absent key is the only way the second one can
    # announce itself.
    if not reasons:
        body.pop("reasons")
    return JSONResponse(body, status_code=503 if reasons else 200)
