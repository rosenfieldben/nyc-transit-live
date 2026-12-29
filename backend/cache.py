"""Feed-cache primitives shared by the pollers and the route handlers.

The in-memory cache entry shapes, the warming/last-known-on-failure serving
contract, the freshness threshold, and the upstream-error sanitizer. A leaf
module: it imports nothing from main/pollers/routes, so everything else can
import it without a cycle. _serve_cached takes the app explicitly (rather than
closing over a module global) precisely so it can live here.
"""

from __future__ import annotations

import hashlib
import logging
import re
import time
import weakref
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TypeVar

from fastapi import HTTPException, Request, Response

import env_seams
import static_shared
from feeds import SUBWAY_ROUTE_GROUPS, active_alert_feeds, iter_rows

# Log through the "main" logger (not __name__) so records and main.py's logging
# config are unchanged by the split, the same discipline the feeds package uses.
logger = logging.getLogger("main")

# Upstream-staleness threshold: how far the feed's CONTENT time (MTA's clock)
# may lag the poll time (this server's clock) before the data is considered
# stale. Used by /healthz and reported via /api/status. Computed from two
# server-captured timestamps (fetched_at - feed_timestamp), so the browser
# clock is never involved; the frontend mirrors this in helpers.js.
FEED_STALE_AFTER_S = 90
# NOT overridable, unlike the frontend constant it is mirrored by (C6 gave that one
# a flag-gated query override so the contract tier can watch the page dim without
# waiting 90s). The two can therefore disagree, but only inside a browser that
# asked for it: this value still governs /healthz and /api/status for everyone.
#
# NJ TRANSIT IS THE TIGHTEST-MARGIN SYSTEM UNDER THIS SHARED BUDGET (15b), so if
# this number ever moves, that is the derivation to re-check first: 23s worst
# observed peak header lag plus a healthy poll gap is a 45s typical worst age, and
# a cycle that burns a full REFRESH_DEADLINE_S takes that to 88s, which leaves
# nothing. Crossing it reports STALE rather than serving anything wrong, so the
# edge is noisy rather than dangerous. The full working, including why the probe's
# overnight figures must be doubled before they are compared against anything, is
# at THE FRESHNESS BUDGET, DERIVED in feeds/njt.py. It is not repeated here so the
# two cannot drift into disagreeing versions.

# THE OPERATOR'S THRESHOLD FOR WHAT RIDERS ARE SERVED, and deliberately not the one
# above. FEED_STALE_AFTER_S is the rider's (the design's OBS_FRESH_S): past it a board
# row reads "as of 2m ago", which a rider uses beside the countdown and which is not an
# incident. This is when /healthz tells an operator, through observations-qualified:
# the contract monitor's own upstream header band (scripts/contract_monitor.py
# REALTIME_STALE_S), with its strict `>`, so the probe and production:board-clock call
# one served board old at one age. models.HEALTH_OBSERVATIONS_QUALIFIED says why the
# two audiences get two numbers. Not overridable, like FEED_STALE_AFTER_S: the contract
# tier compresses the retention cap below, never this. The monitor imports nothing
# from the app, so tests/test_contract_monitor.py holds the two copies equal.
OPERATOR_STALE_AFTER_S = 600.0

# THE POSITION LADDER'S TWO NUMBERS (sections 3.3 and 3.4 of
# docs/design/freshness-contract.md, contract 6.3): how old a vehicle's own observation
# may be before the railroad shared rule stops drawing it as it stands. feeds.railroad
# reads both when a decode runs rather than importing them, because this module imports
# feeds before it defines anything (feeds.railroad._observation_limits says why that
# order cannot be turned around).
#
# OBS_FRESH_S IS FEED_STALE_AFTER_S: ONE NUMBER, NOT TWO (design 3.3). It is the rider's
# threshold one level down. A position older than it reads "live GPS, as of {age} ago"
# and dims, and a prediction newer than it may stand in for the position (step 2).
# Aliased rather than restated so the two cannot drift, and not overridable for the
# reason FEED_STALE_AFTER_S is not. SENSITIVITY, measured on the committed LIRR capture at
# its header (design 3.4 and Q4): at 90 s its 68 served vehicles split 27 reported, 6
# estimated, 11 qualified, 0 placed and 24 not drawn. Letting step 2 accept a prediction
# up to 300 s old gives 27/8/9/0/24, up to 600 s 27/11/6/0/24, and with no limit at all
# 27/15/6/0/20, which rescues 4 of the 24 only by estimating from predictions between
# 1114 and 52538 s old. The estimate threshold decides how honest a label is on 6 to 11
# markers; it is not the number that decides whether the 24 exist.
OBS_FRESH_S = FEED_STALE_AFTER_S

# OBS_MAX_S IS THE RETENTION CAP'S NUMBER AND NOT ITS SEAM. Q2 adopted
# FEED_RETENTION_MAX_S's value and its argument together ("a ten-minute-old train
# position, rendered AS stale, is honest context a rider can use, while an hour-old one
# is a ghost"): past it a vehicle is drawn only if a prediction within it still places
# the train, and is otherwise counted rather than drawn. It is its own literal because an
# alias would take the C6 override along with the value, and the contract tier
# compresses the retention cap to 20 s (tests/contract/conftest.py): under an alias every
# LIRR vehicle more than 20 s old would leave that tier's map, a gate nobody chose.
# tests/test_position_ladder.py holds the two equal where the seam is unset, and holds
# this one at 600 where it is set. SENSITIVITY (Q2), same capture: at 600 s the 24 are
# not drawn; at 1800 s 15 of them stay, dimmed and labeled, and 9 go; at 3600 s 20 stay
# and 4 go.
OBS_MAX_S = 600.0

# How long ONE failed subsystem's data is carried forward inside an aggregate
# envelope before it is dropped (C2). Ten minutes, and the reasoning is the same
# shape as the alerts retention cap but at a much shorter horizon because vehicle
# positions decay faster than service alerts: a ten-minute-old train position,
# rendered AS stale, is honest context a rider can use, while an hour-old one is a
# ghost. Past this the data goes and only the system's SystemFreshness block
# remains, still reporting the outage. Absence plus an explanation beats a
# confident wrong position.
# Overridable (C6): the contract tier compresses every cadence so a scenario that
# has to outlive a threshold finishes in seconds instead of minutes. Unset, this is
# the prior literal.
FEED_RETENTION_MAX_S = env_seams.seconds("FEED_RETENTION_MAX_S", 600)

# WHETHER A FAILED SUBSYSTEM'S DATA IS ACTUALLY CARRIED FORWARD.
#
# ON as of C2 PR2, and THIS FLAG MUST ONLY EVER MOVE IN THE SAME COMMIT AS THE
# CLIENT-SIDE STALE RENDERING. Retention is honest only when the retained data is
# drawn AS stale (dimmed markers, an "as of Xm ago" popup line, a status line that
# names the degraded system, and a glide that freezes instead of dead-reckoning a
# dead feed). PR1 shipped the per-system blocks with this off precisely because
# nothing read them yet: turning it on then would have put a failed group's trains
# on the map at full opacity with no staleness marker, trading honest absence for
# ghost trains, which is worse than the defect being fixed. PR2 flips it here and
# lands that rendering in the same commit, so the two can never be separated by a
# revert of one half. The retention cap in FEED_RETENTION_MAX_S above states the
# same condition ("rendered AS stale") as its own justification.
#
# If a future change ever needs to disable the dimming, disable retention with it.
# The e2e spec "C2b" pins the pairing: the first frame retained data appears, it is
# already dimmed.
FEED_RETENTION_ENABLED = True


# THE THREE TIMESTAMPS (the freshness contract, canonical description; the
# models and the frontend reference this by name rather than restating it):
#
#   feed_timestamp = the UPSTREAM GENERATION time (the MTA/GTFS/bridge clock):
#       when the provider produced this content. Stored in the cache entry.
#   fetched_at     = OUR LAST SUCCESSFUL POLL time (this server's clock): when we
#       last decoded a good response from the provider. Stored in the cache entry;
#       a failed poll keeps the previous value (last-known-on-failure).
#   served_at      = THIS RESPONSE's time (this server's clock): stamped fresh in
#       the handler at response build, and DELIBERATELY NOT stored in the cache
#       entry, because its whole job is to keep moving while fetched_at holds.
#
# Each GAP is a different failure's signature, all comparing same-clock pairs so
# no browser skew enters:
#   fetched_at - feed_timestamp  = upstream lag (the provider's own feed stalled).
#   served_at  - fetched_at      = server cache age (OUR poller stopped; we keep
#                                  serving frozen last-known data). This gap is the
#                                  one the frontend was previously blind to: on a
#                                  first load against an already-stale cache it read
#                                  ~zero, so stale looked fresh. served_at makes it
#                                  explicit and skew-free.
#
# THE PER-SYSTEM RULE (C2), for the AGGREGATE endpoints only (subways: 8 feed
# groups; railroads: LIRR + MNR; alerts: 5 systems). Those fan out over several
# upstream systems, and a partial failure is still a SUCCESSFUL poll, so:
#
#   an aggregate's top-level fetched_at means "THIS POLL RAN".
#   each system's own fetched_at means "THIS SYSTEM'S DATA IS THIS OLD".
#
# They are equal on a healthy poll and DIVERGE EXACTLY WHEN SOMETHING IS WRONG,
# which is what makes the pair informative. Before C2 only the aggregate existed,
# so one failed subway group advanced the same timestamp as the seven healthy
# ones and its riders were served retained data wearing a fresh clock (or, worse,
# no data and no explanation). The per-system block is models.SystemFreshness and
# travels IN the data envelope, because the client that needs it never fetches
# /api/status. Anything reading an aggregate fetched_at as DATA freshness now has
# a truthful alternative and should be using it.


def _feed_age(entry: dict) -> float | None:
    """Seconds the feed content lagged the poll, or None if not computable.
    Both inputs are server-captured at poll time, so this is clock-skew free."""
    if entry["fetched_at"] is None or entry["feed_timestamp"] is None:
        return None
    return entry["fetched_at"] - entry["feed_timestamp"]


def _fresh_entry() -> dict:
    # fetched_at = this server's poll time; feed_timestamp = the feed's content
    # time (MTA's clock). Both are stored so freshness can be judged without the
    # browser clock (see _feed_age and FEED_STALE_AFTER_S).
    return {"data": None, "fetched_at": None, "feed_timestamp": None, "error": None}


def fresh_alert_health() -> dict:
    """One alert system's health block, at its pre-poll zero.

    TWO SITES SEED THIS and they drifted the moment a field was added: the cache
    builds the map once, and pollers._reconcile_alert_health seeds a system that
    gains credentials in-process. Both call this now, so a key added here reaches
    both or neither.

    content_at is this system's own CONTENT time, the clock the alerts decoder reads
    off each feed's header (contract 6.1). Seeded null like fresh_at, because nothing
    has decoded yet.
    """
    return {
        "fresh_at": None,
        "content_at": None,
        "retained_since": None,
        "last_error": None,
        "served_empty": None,
    }


def _fresh_alerts_entry() -> dict:
    # alerts = the active-alert index (None until the first successful poll, [] once
    # a poll decoded zero active alerts); active/suppressed are the counts /api/status
    # reports. Same last-known-on-failure rule as the feed cache: a failed poll keeps
    # the last index and its fetched_at, and only a poll that decoded ever ADDS to it.
    # A failed poll can still SHRINK the content, though, because the expiry re-filter
    # and the retention cap re-run over the existing index: an alert whose own ends_at
    # passed during an outage drops rather than being pinned alive by the outage. See
    # pollers._refresh_alerts, which owns that rule and explains why the shrinkage is
    # honesty rather than data loss.
    # health = per-system freshness, so an outage (one feed down, or all of them) is
    # visible instead of silently thinning the index: fresh_at is the last decode,
    # retained_since marks a system whose alerts are being carried forward from a
    # down feed (null when fresh or once the retention cap drops them), last_error
    # flags a system failing this poll AND now says why, served_empty carries the one
    # SUCCESS worth a sentence (NJ Transit's zero-byte 200, which means no active
    # alerts rather than no feed; see feeds.njt_alerts_served_empty). Keyed by the
    # same alert systems this process actually polls (feeds.active_alert_feeds).
    # On a TOTAL outage every system asked is marked, so degraded_systems is truthful
    # then too; it is not a partial-outage-only signal. (A fetch an assignment brought
    # forward can leave NJ Transit unasked, and its block then stands: item 105.)
    return {
        "alerts": None,
        "fetched_at": None,
        "error": None,
        "active": 0,
        "suppressed": 0,
        "health": {
            system: fresh_alert_health()
            # THE ACTIVE SET (15b): an unconfigured NJ Transit is not seeded here at
            # all, so it cannot sit in degraded_systems forever on a deployment that
            # does not run it. Same single source the gather and the total-outage
            # path read (feeds.active_alert_feeds).
            for system in active_alert_feeds()
        },
    }


def _note_failure(entry: dict, status: int, detail: str, log: bool = True) -> None:
    """Record why the latest poll failed. Last-known data keeps being served;
    the error only surfaces to clients while the cache has never been filled.
    log=False suppresses the warning for an EXPECTED, recurring condition (the
    subway warming path notes a 503 every poll while static loads, but the single
    transition warning belongs to _set_static_status, not every 20s poll)."""
    entry["error"] = {"status": status, "detail": detail}
    if log:
        logger.warning("feed poll failed (%d): %s", status, detail)


_URL_RE = re.compile(r"https?://\S+")


def _sanitize_detail(detail: str) -> str:
    """The same URL scrub as _sanitize_upstream, for a reason that arrives ALREADY
    as a string rather than as a live exception.

    The alerts fetch is the caller that needs this: it catches each feed's failure
    at the gather and hands the poller a per-feed reason it has already turned into
    text, so there is no exception left to sanitize by the time the poller records
    it against a system's health. One regex, two entry points, so a detail cannot
    reach /api/status scrubbed by one rule and not the other."""
    return _URL_RE.sub("<feed url>", detail)


def _sanitize_upstream(exc: BaseException) -> str:
    """Strip URLs from upstream error text before recording it: httpx error
    strings embed the full request URL, which for the bus feed includes the
    API key query parameter, and recorded details are served by /api/status
    and the never-filled error paths."""
    return _sanitize_detail(str(exc))


def _serve_cached(
    app, name: str, response: Response, data_key: str = "data", with_systems: bool = False
) -> dict:
    """Serve {fetched_at, feed_timestamp, served_at, <data_key>} from the cache.
    Stale-but-present data is still served; the frontend judges staleness from the
    fetched_at / feed_timestamp pair (upstream lag) plus the served_at / fetched_at
    pair (server cache age), so a stuck poller serving frozen data still surfaces.
    served_at is stamped HERE at response build (never stored in the cache entry);
    see THE THREE TIMESTAMPS above. Errors only reach clients while the cache has
    never successfully filled.

    data_key names the payload field in the envelope: the MTA feeds use "data"
    (the default), the PATH feed uses "trains" (its PathFeed model). Keeping the
    envelope/warming/never-filled contract in one place means a change here
    (a header, a reworded 503) reaches every feed endpoint, PATH included.

    The app is passed in (not a module global) so this can live in the leaf cache
    module; the route handlers hand it request.app and their own response.

    Cache-Control no-store: a live feed response must never be reused from a shared
    or browser heuristic cache. A cached copy is both a staleness lie (its served_at
    would freeze at the moment it was stored) and calibration poison (the frontend
    calibrates its clock skew off served_at, so a replayed old served_at would skew
    every countdown). The warming/static no-cache and static max-age schemes live on
    the disjoint static endpoints and are untouched.
    """
    entry = app.state.feed_cache[name]
    if entry["data"] is not None:
        response.headers["Cache-Control"] = "no-store"
        body = {
            "fetched_at": entry["fetched_at"],
            "feed_timestamp": entry["feed_timestamp"],
            "served_at": time.time(),
            data_key: entry["data"],
        }
        # OPT-IN, not automatic: only the AGGREGATE feeds have subsystems. Buses,
        # PATH and ferry are each a single upstream, so their top-level fetched_at
        # already means what a per-system block would say, and adding an empty or
        # one-entry block to their envelopes would be noise the client has to
        # special-case. See THE PER-SYSTEM RULE above. Their station BOARDS are
        # another matter (Amendment 1, Q10): nothing at a board's top level says
        # `ok`, so PATH's and the ferry's pollers write the block and their boards
        # serve it, while these vehicle envelopes still leave it out.
        if with_systems:
            body["systems"] = entry.get("systems")
        return body
    if entry["error"]:
        raise HTTPException(entry["error"]["status"], entry["error"]["detail"])
    raise HTTPException(
        status_code=503, detail="Feed cache is warming up; try again in a few seconds."
    )


def _require_filled_cache(entry: dict) -> None:
    """Warming gate shared by the arrivals endpoints: until the feed's cache
    has filled once there is no per-station index worth serving, so surface
    the recorded error when there is one, else the generic warming 503. Same
    contract _serve_cached keeps for the feed endpoints; the three arrivals
    endpoints each carried an identical inline copy until the 13d-era cleanup.

    EXCEPT A FAMILY WHOSE POLL RAN AND FAILED BEFORE IT EVER DECODED (Amendment 1,
    Q10). Its poller has written each system it tried a never-decoded block
    (pollers._mark_all_systems_failed: fetched_at null, ok false), and the board
    answers 200 with that block and no rows, where it used to raise the recorded
    error: a 502 whose detail was the upstream's own text with only its URLs
    scrubbed, which the popup and the panel printed and the panel spoke (H6 on the
    2026-10-12 record's live list). The detail stays on /api/status, the operator's
    surface. Which boards that reaches is the pollers' choice of who writes the
    block: PATH, the ferry and NJ Transit, a railroad board with both railroads
    failing, and a subway board whose every group failed (the ruling of 2026-11-08,
    "and the subway"). A poll that never ran writes none, so the 503 before any poll
    stays, and so does the recorded 503 of a static group still loading or of NJ
    Transit not configured. The vehicle envelopes do not change: _serve_cached keeps
    raising the recorded error until data arrives."""
    if entry["data"] is None and not entry.get("systems"):
        if entry["error"]:
            raise HTTPException(entry["error"]["status"], entry["error"]["detail"])
        raise HTTPException(
            status_code=503, detail="Feed cache is warming up; try again in a few seconds."
        )


def _static_endpoint_ready(status: str, response: Response, warming_detail: str) -> bool:
    """Shared warming behavior for the static-derived (decorative) endpoints.

    - loading: raise a 503 (the data is coming; do not cache anything).
    - ready: set the long cache header and return True so the caller serves data. NO CALLER
      ASKS IT SINCE STEP 4c: a ready answer names what it was built from, and is served under
      its own headers by serve_stamped_static, below.
    - failed (retrying): set no-cache and return False so the caller serves [] that
      a browser will NOT cache, so a later retry success is not masked for an hour.
    Returning [] under a max-age here (the old behavior) was the cold-start bug:
    a browser could cache an empty payload for the whole warmup.

    ANY OTHER STATE TAKES THE FAILED ARM, which is what NJ Transit's fourth state
    ("not-configured", 15a) wants: it is not loading, so a 503 promising data would
    lie, and it is not ready, so caching an empty list for an hour would pin that
    lie in the browser. Serving [] under no-cache says "nothing here, ask again"
    without asserting why; the why is on /api/status, where an operator reads it.
    """
    if status == "loading":
        raise HTTPException(status_code=503, detail=warming_detail)
    if status == "ready":
        response.headers["Cache-Control"] = "public, max-age=3600"
        return True
    response.headers["Cache-Control"] = "no-cache"  # failed: never cache the empty
    return False


# ---------------------------------------------------------------------------
# The page's stamp on the static endpoints (Release 2, Steps 3 and 4c; the design's 3.7 and 4.4,
# "Open at the build" items 17 to 21, 30, 32 and 78 to 80)
# ---------------------------------------------------------------------------
#
# WHICH, AND WHY NOT _static_endpoint_ready. The static-derived endpoints a generation or a
# committed file stands behind name a stamp: NJ Transit's two and AirTrain's since Step 3, and
# the subway's, the railroads', PATH's and the ferry's two each since Step 4c. The ten a
# generation stands behind call _static_endpoint_ready only for the states other than ready
# (item 21: loading is still a 503, a failed or not-configured load still [] under no-cache with
# no stamp and no validator). /api/bus-route names none until Step 4d gives the bus index a
# generation.
#
# TWO URLS (items 19 and 32). The bare URL is answered under no-cache with a validator, so a
# reload revalidates for a bodiless 304 rather than reusing an hour-old table; the stamped URL,
# `?g=<stamps joined by a hyphen>`, names one generation for its whole life and so keeps
# public, max-age=3600. Any other `g`, malformed ones included, is answered with the live
# generation under no-cache, its stamp in the header, but one (items 32 and 80): the `g` of the
# generation that system's live rows were decoded under, while that is not the live one, is
# answered with that generation under no-cache, its own stamp in the header. `g` is never
# reflected into a header or a body: the header names the generation the answer was made from,
# never what was asked.

# The header a stamped answer names its generations in: `archive=stamp` pairs, joined by a
# comma and a space, in a fixed order per endpoint (item 18).
STATIC_GENERATIONS_HEADER = "X-Static-Generations"
# A URL naming the live generation is that generation for its life (item 19).
STAMPED_CACHE_CONTROL = "public, max-age=3600"
# The bare URL's, and every `g` other than the live one's (items 19 and 20).
REVALIDATE_CACHE_CONTROL = "no-cache"


@dataclass(frozen=True)
class StampedBody:
    """One endpoint's answer for one generation: the body bytes as FastAPI's own response path
    serializes them, the ETag, the header and the `g` that names it. Made ONCE per generation
    per endpoint, not once per request (item 20), and served until the generation changes.

    `made_from` answers what the answer was made from (a generation, a tuple of them for an
    endpoint that serves several archives in one list, or AirTrain's payload), or None once any
    of it is gone. A generation is held through a weak reference, so an answer kept here never
    keeps a replaced generation's tables alive."""

    made_from: Callable[[], object | None]
    body: bytes
    etag: str
    header: str
    g: str


def generations_header(stamps: Sequence[tuple[str, str]]) -> str:
    """`archive=stamp` pairs joined by a comma and a space, in the order given (item 18)."""
    return ", ".join(f"{archive}={value}" for archive, value in stamps)


def generations_g(stamps: Sequence[tuple[str, str]]) -> str:
    """The `g` that names these generations: the stamps in the header's order, joined by a
    hyphen (item 19)."""
    return "-".join(value for _, value in stamps)


def etag_matches(if_none_match: str | None, etag: str) -> bool:
    """If-None-Match compared WEAKLY (RFC 9110, 13.1.2 and 13.1.3; item 20): a validator
    matches whether or not either side carries the W/ prefix, a comma-separated list matches
    when any member does, and `*` matches any current representation. An intermediary that
    weakens the ETag on a compressed body (W/"...") still revalidates for a 304."""
    if not if_none_match:
        return False
    ours = etag.removeprefix("W/")
    for candidate in if_none_match.split(","):
        tag = candidate.strip()
        if tag == "*" or tag.removeprefix("W/") == ours:
            return True
    return False


def _held_by(source: object) -> Callable[[], object | None]:
    """A reference to `source` that does not keep it alive where it can be weakly referenced
    (a generation), and a plain one where it cannot (AirTrain's payload, a dict, which is held
    by app.state for the process's life anyway). For a tuple of generations, one to each, and
    None once any is gone: a tuple is held by nobody else, so a plain reference to it would keep
    every replaced generation it names alive."""
    if isinstance(source, tuple):
        parts = [_held_by(part) for part in source]

        def together() -> object | None:
            held = tuple(part() for part in parts)
            return None if any(part is None for part in held) else held

        return together
    try:
        return weakref.ref(source)
    except TypeError:
        return lambda: source


def _made_from_the_same(one: object, other: object) -> bool:
    """Whether two answers have one source, BY IDENTITY: the same object, or, for answers built
    from several generations, the same ones in the same order. One publication built twice is two
    generations, whose tables a deploy or a repaired build can make differ, so it is two answers."""
    if isinstance(one, tuple) and isinstance(other, tuple):
        return len(one) == len(other) and all(a is b for a, b in zip(one, other))
    return one is other


def _serialized_as_the_route_does(request: Request, content: object) -> bytes:
    """`content` serialized to the bytes FastAPI's own response path sends for this route: its
    response field's validation, then its JSON dump with the route's own include, exclude and
    alias settings (fastapi.routing.serialize_response's fast path, dump_json). So the body a
    stamped answer sends is byte for byte the body the route sent before this step for the
    same generation."""
    route = request.scope["route"]
    field = route.response_field
    value, errors = field.validate(content, {}, loc=("response",))
    if errors:
        raise ValueError(f"the response does not validate against its model ({len(errors)})")
    return field.serialize_json(
        value,
        include=route.response_model_include,
        exclude=route.response_model_exclude,
        by_alias=route.response_model_by_alias,
        exclude_unset=route.response_model_exclude_unset,
        exclude_defaults=route.response_model_exclude_defaults,
        exclude_none=route.response_model_exclude_none,
    )


def _make_stamped_body(
    request: Request,
    source: object,
    digests: Sequence[tuple[str, str | None]],
    content: object,
) -> StampedBody:
    """The answer for one generation. Raises if a stamp, the body or the ETag cannot be made."""
    stamps = [(archive, static_shared.stamp(digest)) for archive, digest in digests]  # type: ignore[arg-type]
    body = _serialized_as_the_route_does(request, content)
    # A STRONG ETag of the stamp and a hash of the body as sent before compression (3.7; item
    # 20): a deploy that changes what an endpoint builds from the same archive changes the
    # ETag, as a deployed change to a script changes the ETag StaticFiles sets for it. An ETag
    # of the stamp alone would answer 304 to a body built by older code until the publisher
    # next changed the archive.
    body_stamp = static_shared.stamp(hashlib.sha256(body).hexdigest())
    g = generations_g(stamps)
    return StampedBody(
        made_from=_held_by(source),
        body=body,
        etag=f'"{g}.{body_stamp}"',
        header=generations_header(stamps),
        g=g,
    )


# The faults already logged: endpoint (or envelope) -> what it was making when it faulted, so a
# fault is logged at ERROR once per generation (item 30) and not on every request.
_LOGGED_FAULTS: dict[str, Callable[[], object | None]] = {}


def log_stamp_fault_once(where: str, source: object) -> None:
    """Log at ERROR that a stamp, an ETag or a stamped body could not be made for `source`,
    once per generation (item 30): the first request that meets the fault logs it, and the
    requests after it, which meet the same fault on the same generation, do not."""
    logged = _LOGGED_FAULTS.get(where)
    if logged is not None and _made_from_the_same(logged(), source):
        return
    _LOGGED_FAULTS[where] = _held_by(source)
    logger.exception(
        "%s: the static generation's stamp could not be made; answering unstamped", where
    )


_Payload = TypeVar("_Payload")


def serve_stamped_static(
    request: Request,
    response: Response,
    *,
    endpoint: str,
    source: object,
    digests: Sequence[tuple[str, str | None]],
    content: Callable[[], _Payload],
    rows: RowsGeneration | None = None,
) -> Response | _Payload:
    """Answer one of the stamped static endpoints in its ready state (items 18 to 20, 30, 32 and
    78 to 80).

    `source` is what the answer is made from: a generation, AirTrain's payload, or, for an
    endpoint that serves several archives in one list, the tuple of their generations in the
    header's order (item 79), told apart from another by each one's identity. `digests` is the
    (archive, digest) pairs its stamps are made from, in that order, and `content` the payload
    the route returned before it was stamped. `rows` is what that system's live rows were
    decoded under (items 32 and 80), or None where nothing live is joined to the table.

    - No `g`: the bare URL. 200 under no-cache with the ETag and the stamp header, or a 304
      with no body and the same three headers when If-None-Match matches.
    - `g` equal to the live generation's: as above under public, max-age=3600.
    - `g` equal to the rows' generation's, where that is not the live generation (item 32):
      the rows' generation's tables, its own stamp in the header and its own ETag, under
      no-cache, and a bodiless 304 for its own validator. Only the live generation's stamped
      URL keeps the hour. Where the two generations carry one stamp, the request is the live
      one's.
    - Any other `g`, malformed or repeated ones included: the live generation under no-cache.
      Once the rows have moved on, the old generation's `g` is one of these.
    - A fault making the stamp, the ETag or the body (item 30): the payload the route returned
      before this step, through FastAPI's own response path, under no-cache with no stamp and
      no validator, never a 500 for the stamp's sake; logged at ERROR once per generation. A
      fault making the rows' generation's answer serves the live one, as any other `g` is.

    THE ANSWERS HELD (item 32): one per generation per endpoint, the live generation's and,
    while the rows trail it, the rows' generation's, each made once, so requests alternating
    between the two remake neither; an answer made for a generation that is neither is dropped.
    """
    made_bodies: dict[str, list[StampedBody]] | None = getattr(
        request.app.state, "stamped_static_bodies", None
    )
    if made_bodies is None:
        made_bodies = {}
        request.app.state.stamped_static_bodies = made_bodies
    trailing = rows if rows is not None and not _made_from_the_same(rows.source, source) else None
    still_held = (source,) if trailing is None else (source, trailing.source)
    held = [
        kept
        for kept in made_bodies.get(endpoint, ())
        if any(_made_from_the_same(kept.made_from(), of) for of in still_held)
    ]
    made_bodies[endpoint] = held
    made = _made_for(held, source)
    if made is None:
        try:
            made = _make_stamped_body(request, source, digests, content())
        except Exception:  # noqa: BLE001 - item 30: a fault in the stamp costs no rider anything
            log_stamp_fault_once(endpoint, source)
            response.headers["Cache-Control"] = REVALIDATE_CACHE_CONTROL
            return content()
        held.append(made)
    asked = request.query_params.getlist("g")
    serving = made
    cache_control = REVALIDATE_CACHE_CONTROL
    if len(asked) == 1 and asked[0] == made.g:
        cache_control = STAMPED_CACHE_CONTROL
    elif trailing is not None and len(asked) == 1:
        serving = _rows_answer(request, endpoint, held, trailing, asked[0]) or made
    headers = {
        "Cache-Control": cache_control,
        "ETag": serving.etag,
        STATIC_GENERATIONS_HEADER: serving.header,
    }
    if etag_matches(request.headers.get("if-none-match"), serving.etag):
        return Response(status_code=304, headers=headers)
    return Response(content=serving.body, media_type="application/json", headers=headers)


@dataclass(frozen=True)
class RowsGeneration:
    """What a live envelope's rows were decoded under, as a stamped endpoint answers it (items 32
    and 80): what its answer is made from, the (archive, digest) pairs its stamps are made of in
    the header's order, and its payload as the route builds it. For an endpoint of several
    archives it is one for each: an archive's rows' generation where one is recorded, the live
    one where none is."""

    source: object
    digests: Sequence[tuple[str, str | None]]
    content: Callable[[], object]


def _made_for(held: Sequence[StampedBody], source: object) -> StampedBody | None:
    """The answer already made for `source`, by identity, or None."""
    return next((kept for kept in held if _made_from_the_same(kept.made_from(), source)), None)


def _rows_answer(
    request: Request,
    endpoint: str,
    held: list[StampedBody],
    rows: RowsGeneration,
    asked: str,
) -> StampedBody | None:
    """The rows' generation's answer where `asked` is its `g` (item 32), made once and kept in
    `held` beside the live generation's; None where `asked` is not its `g`, or where its stamp
    or its answer cannot be made (logged at ERROR once per generation, and the live generation
    is served, as for any other `g`)."""
    where = f"{endpoint} (the rows' generation)"
    try:
        stamps = [(archive, static_shared.stamp(digest)) for archive, digest in rows.digests]  # type: ignore[arg-type]
        g = generations_g(stamps)
    except Exception:  # noqa: BLE001 - item 30: a fault in the stamp costs no rider anything
        log_stamp_fault_once(where, rows.source)
        return None
    if asked != g:
        return None
    made = _made_for(held, rows.source)
    if made is None:
        try:
            made = _make_stamped_body(request, rows.source, rows.digests, rows.content())
        except Exception:  # noqa: BLE001 - item 30: a fault in the stamp costs no rider anything
            log_stamp_fault_once(where, rows.source)
            return None
        held.append(made)
    return made


def generation_stamp(where: str, generation: object | None) -> str | None:
    """The stamp of one archive's generation for a live envelope, a board or an alert system
    (items 22, 23, 37, 81 and 82), or None where there is no generation, or where its stamp
    cannot be made (item 30: logged at ERROR once per generation for each `where`, and the
    answer names no stamp, which the page reads as unchanged)."""
    if generation is None:
        return None
    try:
        return static_shared.stamp(generation.identity.content)  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - item 30: a fault in the stamp costs no rider anything
        log_stamp_fault_once(where, generation)
        return None


# The 409's detail (item 82): a fixed sentence, with no upstream text and nothing of the request
# in it. The page never prints it. "The one this board is answered from" is true of both the
# generations that can be: the one the station's rows were decoded under, and, for a station only
# the newest schedule names, the newest (static_generations.answered_from).
STALE_BOARD_DETAIL = (
    "This board's station id is from a schedule other than the one this board is answered from."
)

# A stamp as static_shared.stamp makes one.
_STAMP_RE = re.compile(rf"[0-9a-f]{{{static_shared.STAMP_DIGITS}}}")


def refuse_a_stale_board(
    request: Request,
    named: Mapping[str, str] | None,
    *,
    detail: str = STALE_BOARD_DETAIL,
    pair: Sequence[str] = (),
) -> None:
    """Answer 409 where a board is asked with a `g` other than the stamp in `named`, the one
    generation the board is answered from by archive (items 23 and 82), and return otherwise.

    A board's URL carries the stamp of the table its station's id came from, and an id is a
    station's name only within one publication: under 2026-11-03's NJ Transit renumbering 101 of
    172 ids named another station. So another generation's `g`, a malformed or repeated one
    included, is never joined to this one's rows. Under no-store, with the header naming the
    generation the board would have been answered from, which is what the page reloads its table
    by. NOTHING IS REFUSED where no `g` is asked, so a page from before the stamps is answered as
    it always was, nor where `named` names nothing: no rows' generation is recorded, or its stamp
    could not be made, and there is nothing for a `g` to be stale against.

    `pair`, for a railroad's board alone (item 94), is the archives its table is asked by, in the
    header's order. The page before Step 4c put both systems' stamps on every railroad board, and
    a tab goes on running it until it is reloaded, so two well-formed stamps joined by a hyphen
    pass where the half in this board's archive's place is its stamp: that half names the table
    the id came from. The other names a table it did not come from, and is not judged."""
    asked = request.query_params.getlist("g")
    if not asked or not named:
        return
    stamps = tuple(named.items())
    if asked == [generations_g(stamps)]:
        return
    if pair and len(asked) == 1:
        halves = asked[0].split("-")
        if (
            len(halves) == len(pair)
            and all(_STAMP_RE.fullmatch(half) for half in halves)
            and all(halves[pair.index(archive)] == value for archive, value in stamps)
        ):
            return
    raise HTTPException(
        status_code=409,
        detail=detail,
        headers={
            "Cache-Control": "no-store",
            STATIC_GENERATIONS_HEADER: generations_header(stamps),
        },
    )


def _oldest_row_observed_at(rows) -> float | None:
    """The oldest observation time among the arrival rows actually served.

    THE THIRD SELECTOR, for the two endpoints whose per-system block carries no content
    clock to read: PATH and the ferry are single-feed sources, and the one block each
    board serves since Amendment 1's Q10 holds None there by policy, for the reasons
    below. Reading the cache entry's own feed_timestamp instead would
    be wrong on both, and differently wrong on each: PATH's is the bridge's WRITE
    time, which advances on every regeneration whether or not anything upstream
    moved, and the ferry's is the VehiclePositions header, which dates the BOATS and
    not the dock predictions these rows came from.

    So the answer is taken from the rows themselves, which the decoders now date.
    Same rule as the other two, applied one level down: the worst of the parts, and
    None if any part cannot be dated, because a row with no clock must not be spoken
    for by its neighbours.

    A ROW IS TOLD FROM A CONTAINER STRUCTURALLY, not by looking for the key, and the
    walk that does it lives in feeds.iter_rows so the retention stamp cannot drift
    from this. The first version asked "does this dict carry observed_at", which
    quietly made the one case the rule exists for impossible: a row that LACKS the
    key was treated as a container, walked into, and contributed nothing, so its
    neighbours dated the board on its behalf. An undated row now forces None.

    `rows` is any nesting of dicts and lists the two callers use: {bucket: [row]} for
    PATH and {route: [row]} for the ferry. It is deliberately not used by NJ Transit
    or the railroads, whose envelopes carry a per-system block to read instead.

    An EMPTY board returns None, and that is "nothing here to date" rather than
    "cannot be dated". The two are distinguishable in the payload a client actually
    holds: an empty directions/routes map beside a null clock is the first, a
    populated one beside a null clock is the second. That is why this differs from
    _oldest_contributing_fetched_at, which falls back to the aggregate: a poll time
    is a fact about US and exists whether or not any row does, while a content time
    is a fact about rows that are not there.
    """
    found = [row.get("observed_at") for row in iter_rows(rows)]
    if not found or any(value is None for value in found):
        return None
    return min(value for value in found if value is not None)


def _system_content_at(entry: dict, system: str) -> float | None:
    """One system's own CONTENT time out of an aggregate cache entry (contract 6.1).

    The single-system counterpart of _oldest_contributing_content_at, for the four
    arrivals endpoints that serve exactly one system and therefore need no union
    rule. No fallback to the aggregate, unlike _system_fetched_at below: that
    fallback exists so an endpoint never returns null where it used to return a
    number, and this field never returned a number before. A system with no block
    yet, or one whose header is not a usable freshness signal at all (Metro-North),
    reports None, which is the honest answer and the one the model declares.
    """
    return ((entry.get("systems") or {}).get(system) or {}).get("feed_timestamp")


def _system_freshness_block(entry: dict, system: str) -> dict | None:
    """One system's per-system block, keyed by its own name, or None before the
    first poll wrote one. The single-system form of _contributing_freshness."""
    block = (entry.get("systems") or {}).get(system)
    return {system: block} if block is not None else None


def _system_fetched_at(entry: dict, system: str) -> float | None:
    """One system's own poll time out of an aggregate cache entry, falling back to
    the aggregate's when no per-system block has been written yet (C2).

    Used by the per-station arrivals endpoints, which serve ONE system's data and
    must therefore date it with that system's clock. Stamping the aggregate there
    was the defect: a healthy sibling keeps the aggregate advancing, so a retained
    system's arrivals were served wearing a fresh timestamp and the client had no
    way to tell. The fallback keeps the pre-C2 answer for an entry seeded directly
    or read before the first poll, so the endpoint never returns null where it
    previously returned a number.
    """
    block = (entry.get("systems") or {}).get(system)
    if block is None:
        return entry["fetched_at"]
    return block["fetched_at"]


def _expected_groups(station_routes: Iterable[str]) -> set[str]:
    """The feed groups a station EXPECTS to hear from (Amendment 1, Q1): the group of each
    route the static routes-per-station index gives it, through feeds.SUBWAY_ROUTE_GROUPS.

    "Expected" is "may serve", not "is serving": the index is a union over weekday,
    Saturday and Sunday service, so a weekend station can expect a group whose route runs
    there only on weekdays, which is harmless (a healthy group with no rows is fresh and
    empty). A route the table lacks expects nothing here; routes/status.py's
    _unmapped_subway_routes names it on /api/status and raises subway-route-unmapped on
    /healthz, whether the static index lists it or a live feed serves it.
    """
    return {SUBWAY_ROUTE_GROUPS[route] for route in station_routes if route in SUBWAY_ROUTE_GROUPS}


def _contributing_systems(
    entry: dict, arrivals_by_system: dict, station_id: str, station_routes: Iterable[str]
) -> list[str]:
    """The systems that take part in one station's board, in sorted order: the groups the
    station EXPECTS (_expected_groups), UNITED with every group that has rows indexed there.

    Shared by the three selectors below so they can never disagree about WHO is being
    asked. A group not expected at this station, with no rows here, does not participate:
    a down SIR feed must not age a Manhattan station's popup it was never going to appear
    in.

    WHY EXPECTED, AND WHY THE UNION (Amendment 1, A1.3 and Q1). Membership used to be the
    per-group arrivals index alone, and a group that has left the index is exactly the
    case it could not see: a failed group's last retained row at a station expires, or the
    retention cap drops it, and its key leaves the index, so the board stopped naming the
    group while /api/status still listed it failed (A03, measured at Prospect Av), and a
    group that has never decoded in this process was never in the index at all. Expected
    alone fails the other way: a diverted group's rows at a station its routes do not
    serve would stop voting (the committed capture carries route 5 at seven Lexington
    Avenue stations the static index does not list for it), and F03's own acceptance world,
    whose static index is empty, would name no contributor (A1.4 measured both).

    THE INDEX'S ARGUMENT SURVIVES, ITS PREMISE DOES NOT. combine_group_arrivals dedups
    trips across groups and _trim_arrivals caps each bucket, so a group can have rows at
    this station and still have none of them survive into the response. It keeps its vote
    anyway: the alternative is letting the survivors vouch for a group whose data is still
    behind them, and the only safe direction for a union clock is the one that cannot
    overstate freshness. The visible consequence is that an envelope may report a time
    OLDER than every row it carries, which the acceptance test asserts rather than
    tolerates. What changed is only that the index is no longer the whole of membership.

    A GROUP WITH NO BLOCK DOES NOT TAKE PART, whether expected or seen. The poller writes a
    block for all eight groups on every poll that decodes any of them (a never-decoded one
    reads fetched_at null, ok false), and a board is served only after such a poll, so in a
    running process every expected group has one. A directly seeded entry may not, and
    there nothing is invented for it.
    """
    systems = entry.get("systems") or {}
    seen = {
        system
        for system, station_map in arrivals_by_system.items()
        if station_id in (station_map or {})
    }
    return sorted(system for system in _expected_groups(station_routes) | seen if system in systems)


def _oldest_contributing_content_at(
    entry: dict, arrivals_by_system: dict, station_id: str, station_routes: Iterable[str]
) -> float | None:
    """The oldest CONTENT time among the systems that take part in a station's board.

    THE SIBLING OF _oldest_contributing_fetched_at, and the reason F03 needed one.
    That function answers "how long ago did we last POLL the feeds behind this
    board", which a repeatedly successful fetch of stale bytes keeps answering
    "one second ago" forever. This one answers "how old is what they SENT", which is
    the question a countdown depends on and the one no arrivals payload could
    express.

    THE SAME THREE RULES, deliberately, because two selectors over one contributor
    set that disagreed about which one wins would be worse than either alone:

      1. THE WORST CONTRIBUTOR ANSWERS. For a union there is no single clock, and
         reporting the newest would let a fresh group vouch for a stale one sharing
         the platform.
      2. A GROUP NOT EXPECTED HERE, WITH NO ROWS HERE, DOES NOT PARTICIPATE
         (_contributing_systems).
      3. ONE CONTRIBUTOR THAT CANNOT BE DATED MAKES THE ANSWER None, rather than
         letting the others speak for it. The difference from its sibling is what
         that means: there, never having decoded; here, either that or a system
         whose header is not a usable freshness signal at all (Metro-North), or a
         generation that sent none. All are "this cannot be dated", and all must
         refuse to be averaged away. Since Amendment 1 an EXPECTED group that has
         never decoded takes part, so one such group makes a populated board's
         content clock None too (Q2 states that cost); each row still carries its own.

    There is no aggregate fallback. The envelope's feed_timestamp is a min() over
    every system that decoded, including ones with no arrivals at this station, so
    using it here would reintroduce exactly the overstatement rule 2 exists to
    prevent.
    """
    systems = entry.get("systems") or {}
    contributing = [
        systems[system].get("feed_timestamp")
        for system in _contributing_systems(entry, arrivals_by_system, station_id, station_routes)
    ]
    if not contributing or any(value is None for value in contributing):
        return None
    return min(value for value in contributing if value is not None)


def _contributing_freshness(
    entry: dict, arrivals_by_system: dict, station_id: str, station_routes: Iterable[str]
) -> dict | None:
    """The per-system blocks of the systems that take part in this station's board, every
    expected group's among them (Amendment 1, Q2): a group that is failing with nothing
    left here is named as failed, and one that has never decoded in this process is named
    by the block the poller wrote for it, fetched_at null and ok false.

    "Other healthy contributors remain distinguishable" is the audit's acceptance
    clause, and it is a fact about a FIELD only if the board can name which
    contributor is behind. Publishing every system's block would answer a question
    the rider did not ask (a down SIR group means nothing at a Manhattan station).
    Publishing only the groups with rows here was the other mistake: it answered the
    rider's question only while the group still had a row, so a contributor whose rows
    had expired or been capped vanished from the one field that could say it was down.
    None only where nothing takes part, which on the live index is no station.
    """
    systems = entry.get("systems") or {}
    names = _contributing_systems(entry, arrivals_by_system, station_id, station_routes)
    return {name: systems[name] for name in names} or None


def _oldest_contributing_fetched_at(
    entry: dict, arrivals_by_system: dict, station_id: str, station_routes: Iterable[str]
) -> float | None:
    """The oldest poll time among the systems that take part in one station's board, or
    the aggregate's when none does (C2).

    For a UNION of several systems' data there is no single per-system clock to
    report, and reporting the newest (or the aggregate, which tracks the newest)
    would let one fresh group vouch for a stale one sharing the same platform. The
    worst contributor is the only answer that cannot overstate freshness.

    A group not expected here, with no rows here, does not participate: a down SIR feed
    must not age a Manhattan station's popup it was never going to appear in.
    """
    systems = entry.get("systems") or {}
    contributing = [
        systems[system]["fetched_at"]
        for system in _contributing_systems(entry, arrivals_by_system, station_id, station_routes)
    ]
    if not contributing:
        # NOTHING TAKES PART: no group is expected at this station and none has a row here,
        # or the entry has no per-system blocks at all (a directly seeded one). The
        # aggregate is the pre-C2 answer, kept for that case alone. On the live index no
        # station reaches it since Amendment 1's Q1: every one of the 496 has a route the
        # route-to-group table places (FS, which alone serves S01, S03 and S04, included).
        # It is what served A03's 0 s old fetched_at, when a failed group's last row at a
        # station expired and the station was left with no contributor.
        return entry["fetched_at"]
    if any(ts is None for ts in contributing):
        # A contributor exists that has NEVER decoded, so its data cannot be dated. Do not
        # let the others speak for it, and do not let the aggregate either: before
        # Amendment 1 a board whose every contributor had never decoded fell back to the
        # aggregate's clock, which dated a board nothing behind it had ever filled.
        return None
    return min(contributing)
