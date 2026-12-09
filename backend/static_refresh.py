"""NJ Transit's schedule refreshes inside the running process (Release 2, Step 1).

THE PROBLEM. NJ Transit republishes its schedule almost daily and renumbers its trips, and
until this module the app loaded each schedule once per process: five times between
2026-11-03 and 2026-12-06 production served another train's destination or another
station's name until a deploy reloaded it (the 2026-10-12 ledger's A06, the 2026-09-05
record's F07). The design is docs/design/static-refresh.md; this module is its section 6.1.

WHAT IT DOES, IN THE ORDER A CHECK RUNS (the design's 3.2):
  1. A check falls due: the 6 h timer, run from the last check's END (the rulings' item 1),
     a held-back check's rung, or the validity trigger, once when today in New York first
     comes within 30 days of the live generation's last service day and once when today
     first passes it (Q19).
  2. It BORROWS the token the pollers are being served and posts getGTFS once on it, and
     never mints, invalidates or confirms (3.4). No token, or a token getGTFS refused, is
     `deferred`; a refused token is posted once, and the next post waits for a token of a
     different mint (Q18). A usage-limit refusal is `failed` and waits for its timer (Q2).
  3. A body whose `content` equals the live generation's is `unchanged`, and where the live
     generation names a degraded member its bytes must equal the live one's too, or the
     decorative gate alone must find it no better (reads_unchanged). Otherwise the
     candidate runs every gate a cold start runs, and the
     refusals only a refresh makes (Q12 (a), Q13, items 13 and 14), and is built off the
     loop (njt_static.refresh_gates, build_njt_generation). A refusal, or a builder that
     raises, is `refused`, and the live generation keeps serving untouched.
  4. THE INTERLOCK (Q21): the trains poll's latest trip-update body is decoded against the
     candidate and against the live generation; while the trains are in step under the live
     one and not under the candidate, the check is `held_back` and the live generation
     stays. While neither decode can judge (no body decoded within OBS_MAX_S, or too few
     trips checked), it holds for at most one timer period from the candidate's first hold,
     then promotes.
  5. Q12 (a) again, when the Eastern date moved since the gates judged it: a candidate
     with no service on the new date, where the live generation has, is `refused`.
  6. `promoted`: one assignment, `app.state.static["njt"] = gen`; the poll loop's sleep is
     cut short so the next cycle decodes under the new generation; the stage is renamed
     over the cache file, which is a cache of the bytes and not the state.
Every check publishes what it did on /api/status, static_archives.njt (3.5; record).

ONE CHECK AT A TIME. The worker is one task and awaits each check to its end, and starts no
build until each cold-start warmup has ended its first attempt and the bus build has
returned (Q25), so no build runs beside the cold start's loads.

WHAT IS NOT HERE YET. The evidence triggers (a behind run, a MISS run, a stop run) and their
rungs are Step 2's, so a `refused` or `failed` check waits for its timer; the other five
archives and the bus index are Step 4's; the page following a swap is Step 3's.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import random
import tempfile
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from datetime import time as time_of_day
from pathlib import Path

from fastapi import FastAPI

import cache
import env_seams
import njt_auth
import njt_static
import static_shared
from feeds import njt as njt_feed
from feeds.shared import NYC_TZ
from njt_auth import BorrowedToken
from njt_static import NjtGeneration
from static_shared import ArchiveIdentity, StaticValidationError, describe_failure

logger = logging.getLogger(__name__)

# The key of NJ Transit's generation in app.state.static and of its entry in
# /api/status static_archives (static_shared records it under the same key).
NJT = "njt"

# THE TIMER (Q2): every 6 hours, four full downloads a day at about 4.4 MB each, and not
# jittered (the third ruling's reading "The period"), so the read before a deploy can hold
# last_checked_at to 6 h. It runs from a check's END (the rulings' item 1).
# Overridable (C6), so the contract tier can see a refresh in a scenario of seconds; unset,
# it is the six hours Q2 decided. STRICT (positive_seconds), not seconds(): each check is a
# full getGTFS download, so a period of 0, a negative or nan would download without pause,
# the spending A13 records the plain parser letting through for the other cadences.
NJT_PERIOD_S = env_seams.positive_seconds("NJT_REFRESH_PERIOD_S", 6 * 3600.0)

# THE RUNGS a held-back check retries on (Q3): 10, 20 and 40 minutes, then every 60, 60
# being the ceiling, each jittered 0.9 to 1.1 as the warmups' rungs are (3.2).
HELD_BACK_RUNGS_S = (600.0, 1200.0, 2400.0, 3600.0)

# THE VALIDITY BAND (Q19), the same band the monitor's njt-static line WARNs inside
# (contract_monitor.NJT_SERVICE_WARN_DAYS): "within" when fewer than 30 days of service
# lead today, "past" once none does.
VALIDITY_BAND_DAYS = 30

# How often a check that is ready to build asks whether the cold start has settled (Q25).
# Only a check that falls due during the cold start ever waits, and none does in
# production, whose first timer tick is six hours after it.
SETTLE_POLL_S = 1.0

# After an error nothing expected (a bug in this module), how long the worker sleeps before
# it looks again, so a fault that repeats cannot spin the loop. A plain sleep: the trains
# poll's decode, every 20 s, must not cut it short.
IDLE_AFTER_ERROR_S = 60.0

# While a check is deferred on a refused token, how often the worker reads the cache again
# for a token of another mint (Q18). The decode that wakes it is not the only way one is
# served: while getTripUpdates fails the trains poll decodes nothing, and the token its
# re-mint or the alerts poll's leaves in the cache would otherwise wait for a decode that
# may not come. borrow() is a pure read, so this sends nothing.
MINT_RECHECK_S = 60.0

# The six outcomes of a check (3.2's table; Q18 and Q21).
UNCHANGED = "unchanged"
PROMOTED = "promoted"
REFUSED = "refused"
FAILED = "failed"
DEFERRED = "deferred"
HELD_BACK = "held_back"

# What started a check (3.5). Step 1 builds three of the six: the cold start, the timer and
# the validity trigger; `behind`, `miss` and `stop` are Step 2's evidence. A held-back
# check's rung, and a deferred check's re-run, carry the trigger of the check they retry.
COLD_START = "cold-start"
TIMER = "timer"
VALIDITY = "validity"

# The interlock's reason, word for word the design's (3.2, 6.1).
TRAINS_NOT_ON_IT = "the trains are not on this publication yet"
NO_TOKEN = "no NJ Transit token to borrow; waiting for the trains poll's next decode"
TOKEN_REFUSED = (
    "getGTFS refused the borrowed token; the next post waits for a token of a different mint"
)

# The proc file a Linux process reads its resident memory from (Q6): absent elsewhere.
_PROC_STATUS = Path("/proc/self/status")


# ---------------------------------------------------------------------------
# Reading the generation, and the status derived from it
# ---------------------------------------------------------------------------


def njt_generation(state: object) -> NjtGeneration | None:
    """The NJ Transit generation readers hold, or None before the first is assigned.

    THE READER RULE (3.1): a reader takes this ONCE, per poll or per request, and reads only
    that generation, so a reader that awaits across a swap finishes on the generation it
    took. A state with no `static` map (a test's bare namespace) holds none."""
    static = getattr(state, "static", None) or {}
    return static.get(NJT)


def njt_static_status(state: object) -> str:
    """NJ Transit's group state, DERIVED from the generation (3.1): `ready` exactly when a
    generation is held, else the cold start's own stored state, `failed` or
    `not-configured`, else `loading`.

    So the status and the tables cannot disagree: nothing can read `ready` beside tables
    that are not there, as a stored string could. `not-configured` stays the cold start's
    terminal state (warmups._warm_njt_static), set where there are no credentials."""
    if njt_generation(state) is not None:
        return "ready"
    stored = getattr(state, "njt_static_status", None)
    return stored if stored in ("failed", "not-configured") else "loading"


def read_memory(path: Path = _PROC_STATUS) -> dict[str, int | None]:
    """The process's resident memory and its high-water mark, in kB as /proc/self/status
    prints them (VmRSS, VmHWM); each None where the file or the line is absent (Q6)."""
    found: dict[str, int | None] = {"VmRSS": None, "VmHWM": None}
    try:
        text = path.read_text(encoding="ascii", errors="replace")
    except OSError:
        return {"vm_rss_kb": None, "vm_hwm_kb": None}
    for line in text.splitlines():
        key, _, rest = line.partition(":")
        if key in found:
            number = rest.strip().split(" ")[0]
            found[key] = int(number) if number.isdigit() else None
    return {"vm_rss_kb": found["VmRSS"], "vm_hwm_kb": found["VmHWM"]}


def build_memory(before: dict[str, int | None], after: dict[str, int | None]) -> dict:
    """last_build_memory: the readings taken before and after one build (3.5, 3.10)."""
    return {
        "vm_rss_kb_before": before["vm_rss_kb"],
        "vm_rss_kb_after": after["vm_rss_kb"],
        "vm_hwm_kb_before": before["vm_hwm_kb"],
        "vm_hwm_kb_after": after["vm_hwm_kb"],
    }


# ---------------------------------------------------------------------------
# What the operator sees (3.5): one record per archive
# ---------------------------------------------------------------------------


@dataclass
class ArchiveRefresh:
    """The refresh fields of one archive's static_archives entry, and the worker's own
    bookkeeping for it. Written only by the worker's one task, on the loop.

    THE NULLS, each a state and never a default:
      - last_checked_at, last_check, last_check_trigger: null until the archive's first
        check, which for NJ Transit is the cold start's promotion.
      - last_refresh_error: null after `unchanged` and `promoted`, which have nothing to
        say; set after every other outcome, `held_back` included (its reason).
      - next_check_at: null while a check waits for an event rather than a time
        (`deferred`: the trains poll's next decode, or a token of a different mint).
      - held_back_since, held_back_content: null when no hold is current.
      - interlock_counts: null when the last check judged nothing (unchanged, refused,
        failed, deferred, a cold start's promotion); set with its three members null when
        the interlock had no usable body.
      - last_build_memory: null until a check builds; then the last building check's.
    """

    last_checked_at: float | None = None
    last_check: str | None = None
    last_check_trigger: str | None = None
    last_refresh_error: str | None = None
    consecutive_failures: int = 0
    next_check_at: float | None = None
    held_back_since: float | None = None
    held_back_content: str | None = None
    interlock_counts: dict | None = None
    last_build_memory: dict | None = None
    # The worker's bookkeeping, not published.
    next_trigger: str = TIMER
    held_rung: int = 0
    waiting: str | None = None  # "decode" or "mint" while deferred
    refused_token: BorrowedToken | None = None
    validity_fired: set[tuple[str | None, str]] = field(default_factory=set)

    def published(self) -> dict:
        """The fields /api/status serves for this archive (models.StaticArchiveStatus)."""
        return {
            "last_checked_at": self.last_checked_at,
            "last_check": self.last_check,
            "last_check_trigger": self.last_check_trigger,
            "last_refresh_error": self.last_refresh_error,
            "consecutive_failures": self.consecutive_failures,
            "next_check_at": self.next_check_at,
            "held_back_since": self.held_back_since,
            "held_back_content": self.held_back_content,
            "interlock_counts": _copy_counts(self.interlock_counts),
            "last_build_memory": dict(self.last_build_memory)
            if self.last_build_memory is not None
            else None,
        }


def _copy_counts(counts: dict | None) -> dict | None:
    if counts is None:
        return None
    return {
        "trip_updates": counts["trip_updates"],
        "live": dict(counts["live"]) if counts["live"] is not None else None,
        "candidate": dict(counts["candidate"]) if counts["candidate"] is not None else None,
    }


def _rung_delay(index: int, rand: Callable[[], float]) -> float:
    """A held-back check's next wait: the rung for its `index`-th hold in a row, held at
    the last (Q3), jittered 0.9 to 1.1 as the warmups' rungs are (warmups._retry_delay)."""
    rung = HELD_BACK_RUNGS_S[min(index, len(HELD_BACK_RUNGS_S) - 1)]
    return rung * (0.9 + 0.2 * rand())


def finish(
    record: ArchiveRefresh,
    outcome: str,
    *,
    trigger: str,
    ended_at: float,
    error: str | None = None,
    content: str | None = None,
    counts: dict | None = None,
    neither_could_judge: bool = False,
    rand: Callable[[], float] = random.random,
) -> None:
    """Write one check's outcome into its archive's record. PURE over the record, so every
    rule of 3.5's table is tested here without a download.

    THE RULES, each the design's:
      - last_checked_at is the instant the check ENDED (the rulings' item 2).
      - consecutive_failures counts `refused` and `failed`; `unchanged`, `promoted` and
        `held_back` are good checks and reset it to 0; a deferral neither counts nor resets
        it (Q18; the second ruling).
      - A hold sets held_back_since and held_back_content: since is kept while later holds
        are of the same content and taken anew for another (the second ruling). `unchanged`
        and `promoted` clear both, and so does a `refused` check whose candidate's content
        is known and differs from held_back_content (the fourth ruling); `failed`,
        `deferred`, a refused check that reached no content and a refused check of the same
        content leave both.
      - interlock_counts is the check's own when it judged (`held_back`, a refresh's
        `promoted`, and a `refused` check the assignment's second look refused after the
        interlock judged it), and null otherwise (the third ruling: "at every check in which
        it judges").
      - next_check_at runs from the check's end: the period after any outcome but a hold;
        a hold's rung, and while neither decode can judge, no later than one period after
        the hold began, when the bound promotes; null while deferred (the rulings' item 1).
    """
    record.last_checked_at = ended_at
    record.last_check = outcome
    record.last_check_trigger = trigger
    record.last_refresh_error = None if outcome in (UNCHANGED, PROMOTED) else error
    record.interlock_counts = counts if outcome in (HELD_BACK, PROMOTED, REFUSED) else None
    if outcome in (REFUSED, FAILED):
        record.consecutive_failures += 1
    elif outcome in (UNCHANGED, PROMOTED, HELD_BACK):
        record.consecutive_failures = 0
    if outcome == HELD_BACK:
        if record.held_back_content != content or record.held_back_since is None:
            record.held_back_since = ended_at
            record.held_back_content = content
            record.held_rung = 0
        delay = _rung_delay(record.held_rung, rand)
        record.held_rung += 1
        record.next_check_at = ended_at + delay
        if neither_could_judge:
            record.next_check_at = min(record.next_check_at, record.held_back_since + NJT_PERIOD_S)
        record.next_trigger = trigger
    else:
        clears_hold = outcome in (UNCHANGED, PROMOTED) or (
            outcome == REFUSED and content is not None and content != record.held_back_content
        )
        if clears_hold:
            record.held_back_since = None
            record.held_back_content = None
        record.held_rung = 0
        if outcome == DEFERRED:
            record.next_check_at = None
            record.next_trigger = trigger
        else:
            record.next_check_at = ended_at + NJT_PERIOD_S
            record.next_trigger = TIMER
    if outcome != DEFERRED:
        record.waiting = None


# ---------------------------------------------------------------------------
# The validity trigger (Q19)
# ---------------------------------------------------------------------------


def validity_crossings(service_through: str | None) -> dict[str, float]:
    """The two instants the validity trigger fires at for a generation whose last service
    day is `service_through`: "band", the New York midnight that starts the first day with
    fewer than 30 days of service ahead, and "past", the midnight after the last service day.
    Empty for a generation with no span.

    A CROSSING THAT CANNOT BE COMPUTED IS NO CROSSING, and the other is still returned
    (Claude's pass on PR #163, change 4). The publisher writes the date, and the gate takes
    any real calendar day: "99991231", the ordinary GTFS way to write "no end", has no
    midnight after it in Python's calendar, and the band's 29 days before a date in January
    of year 1 have none either; each raises OverflowError. Raised here, it raised on every
    pass of the worker's loop (next_action) and at the cold start's first record
    (cold_start_promoted), so no timer check ever ran again for that generation.
    """
    if service_through is None:
        return {}
    try:
        last = date(int(service_through[:4]), int(service_through[4:6]), int(service_through[6:8]))
    except ValueError:
        return {}

    crossings: dict[str, float] = {}
    for name, offset in (("band", -(VALIDITY_BAND_DAYS - 1)), ("past", 1)):
        try:
            day = last + timedelta(days=offset)
            crossings[name] = datetime.combine(day, time_of_day(0), tzinfo=NYC_TZ).timestamp()
        except (OverflowError, ValueError):
            continue
    return crossings


def mark_crossings_passed(record: ArchiveRefresh, generation: NjtGeneration, now: float) -> None:
    """At an assignment, mark the new generation's crossings that are already behind it as
    fired, so a generation promoted already inside its band, or already past its span, is
    checked on its timer (3.2: a trigger that fired at every check while a span was past
    would never stop)."""
    content = generation.identity.content
    record.validity_fired = {key for key in record.validity_fired if key[0] == content}
    for name, at in validity_crossings(generation.identity.service_through).items():
        if at <= now:
            record.validity_fired.add((content, name))


def next_validity_crossing(record: ArchiveRefresh, generation: NjtGeneration) -> float | None:
    """The earliest crossing of the live generation the trigger has not fired for."""
    content = generation.identity.content
    pending = [
        at
        for name, at in validity_crossings(generation.identity.service_through).items()
        if (content, name) not in record.validity_fired
    ]
    return min(pending, default=None)


# ---------------------------------------------------------------------------
# The one assignment (3.1)
# ---------------------------------------------------------------------------


def assign_njt(app: FastAPI, generation: NjtGeneration, *, now: float) -> NjtGeneration:
    """Make `generation` the one readers hold: ONE assignment, its promoted_at the wall-clock
    instant of it (3.1). Returns the generation as assigned.

    Nothing is assigned beside it. Then the poll loop's sleep is cut short (3.1), so the
    next cycle decodes under the new generation at once; a cycle in flight is neither cut
    short nor joined by a second NJ Transit poll (pollers._poll_feeds)."""
    promoted = replace(generation, identity=replace(generation.identity, promoted_at=now))
    static = getattr(app.state, "static", None)
    if static is None:
        static = {}
        app.state.static = static
    static[NJT] = promoted
    wake = getattr(app.state, "poll_wake", None)
    if wake is not None:
        wake.set()
    return promoted


# ---------------------------------------------------------------------------
# One check
# ---------------------------------------------------------------------------


def _default_fetch(borrowed: BorrowedToken) -> Awaitable[bytes]:
    return njt_static.fetch_borrowed(borrowed)


def _default_borrow() -> BorrowedToken | None:
    return njt_auth.TOKEN_CACHE.borrow()


def _default_clock() -> float:
    return time.time()


@dataclass
class RefreshIO:
    """Everything a check reaches outside its own arguments, injected so the check is
    tested without a socket or a real clock. Each default reads its module at CALL time,
    so a witness that swaps njt_auth.TOKEN_CACHE or time.time reaches the check too."""

    clock: Callable[[], float] = _default_clock
    borrow: Callable[[], BorrowedToken | None] = _default_borrow
    fetch: Callable[[BorrowedToken], Awaitable[bytes]] = _default_fetch
    memory: Callable[[], dict[str, int | None]] = read_memory
    rand: Callable[[], float] = random.random
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    max_body_age_s: float = cache.OBS_MAX_S


def reads_unchanged(
    content: str | None,
    sha256: str,
    live: ArchiveIdentity,
    decorative_failure: str | None = None,
) -> bool:
    """Whether a download is the publication the live generation already serves (3.1, and
    3.2's `unchanged`): its `content` equals the live one's, and one of these holds:
      (a) the live generation names no degraded member;
      (b) its `sha256` equals the live identity's;
      (c) the decorative gate, run alone on the download, failed on a member the live
          generation names degraded (`decorative_failure`, njt_static.decorative_failure),
          so the download is no better than the copy serving.
    Pure: the caller runs the gate, and only where (a) and (b) both fail.

    WHY NOT CONTENT ALONE (Claude's pass on PR #163, change 1). `content` is read from the
    central directory: each member's name, CRC-32 and size as the directory RECORDS them,
    not as the member's data holds them. A copy whose shapes.txt data was damaged (one byte
    flipped in a stored zip, which reading then refuses as "Bad CRC-32") has the healthy
    publication's content. A cold start promotes that copy with shapes.txt degraded and no
    lines drawn, and compared by content alone every later healthy download of the same
    publication read `unchanged`. A live generation that names no degraded member had every
    member it serves from read whole, its CRC checked, so its content is the whole
    comparison (a); the live bytes themselves are the copy serving (b).

    WHY (c) (Claude's confirmation at f8d70e4, the pass's F1). Without it, over a
    publication whose own shapes.txt draws nothing, every download in other bytes was built
    and swapped in again, or held on the rungs at about 8 downloads a period, and whether
    two downloads of one publication are the same bytes is unmeasured (Q17). A healthy copy
    of a damaged one passes the gate, so it still goes on and is promoted.
    """
    if content is None or content != live.content:
        return False
    if not live.degraded_members or sha256 == live.sha256:
        return True
    return decorative_failure is not None and decorative_failure in live.degraded_members


def _identify(raw: bytes) -> tuple[str | None, str]:
    """The download's `content` and `sha256`, as archive_identity computes them."""
    return static_shared.archive_content_digest(raw), hashlib.sha256(raw).hexdigest()


def cold_start_settled(state: object) -> bool:
    """Whether every cold-start warmup has ended its first attempt and the bus build has
    returned (Q25): no group still reads `loading`, and the bus task is done. A group a
    state does not carry has no warmup to wait for."""
    for name in (
        "subway_static_status",
        "railroad_static_status",
        "path_static_status",
        "ferry_static_status",
    ):
        if getattr(state, name, None) == "loading":
            return False
    if njt_static_status(state) == "loading":
        return False
    bus = getattr(state, "bus_index_task", None)
    return bus is None or bus.done()


def _write_stage(raw: bytes) -> Path:
    """Write the downloaded bytes to a stage file beside the cache, where the gates and the
    builder read them; run in the check's worker thread (the design moves the write off the
    loop, 3.1)."""
    dest = njt_static.NJT_STATIC_ZIP
    dest.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        dir=dest.parent, prefix=f"{dest.stem}.refresh.", suffix=".part", delete=False
    )
    try:
        with handle:
            handle.write(raw)
    except BaseException:
        # A write cut short (a full or read-only volume) leaves no partial file behind: the
        # check that called this never holds a path to unlink.
        Path(handle.name).unlink(missing_ok=True)
        raise
    return Path(handle.name)


async def check_njt(
    app: FastAPI, record: ArchiveRefresh, trigger: str, io: RefreshIO | None = None
) -> str | None:
    """Run ONE NJ Transit check and record it; return its outcome, or None when no
    generation is held (the cold start's warmup owns NJ Transit until there is one)."""
    io = io or RefreshIO()
    live = njt_generation(app.state)
    if live is None:
        return None

    def done(outcome: str, **kwargs) -> str:
        finish(record, outcome, trigger=trigger, ended_at=io.clock(), rand=io.rand, **kwargs)
        logger.info(
            "NJ Transit static check (%s): %s%s",
            trigger,
            outcome,
            f" ({record.last_refresh_error})" if record.last_refresh_error else "",
        )
        return outcome

    borrowed = io.borrow()
    if borrowed is None:
        record.waiting = "decode"
        return done(DEFERRED, error=NO_TOKEN)
    if record.refused_token is not None and borrowed == record.refused_token:
        # POSTED ONCE (Q18): getGTFS refused this very token, and re-posting it after each
        # decode would send about 2,160 posts in 12 h to an endpoint whose limits nobody has
        # recorded. The next post waits for a token of a different mint.
        record.waiting = "mint"
        return done(DEFERRED, error=TOKEN_REFUSED)
    try:
        raw = await io.fetch(borrowed)
    except njt_auth.NjtTokenRefused:
        record.refused_token = borrowed
        record.waiting = "mint"
        return done(DEFERRED, error=TOKEN_REFUSED)
    except njt_auth.NjtUsageLimitError as exc:
        # A FAILURE THAT CLIMBS NO RUNGS (Q2): it waits for its timer. Its message is
        # njt_auth's constant, never the body.
        static_shared._record(NJT, promoted=False, error=str(exc))
        return done(FAILED, error=str(exc))
    except Exception as exc:  # noqa: BLE001 - every transfer failure is this check's `failed`
        # A cut transfer, a deadline (TimeoutError from fetch_borrowed's asyncio.timeout),
        # a 5xx: recorded here, by the worker, so a check cut off by its deadline is on
        # /api/status too (3.3, 4.2), where staged_fetch's own record skips a cancellation.
        static_shared._record(NJT, promoted=False, error=describe_failure(exc))
        return done(FAILED, error=describe_failure(exc))
    record.refused_token = None

    stage: Path | None = None
    try:
        try:
            decision = await _decide(app, record, raw, live, io)
            if isinstance(decision, _Ended):
                return done(decision.outcome, **decision.fields)
            stage = decision.stage
        except Exception as exc:  # noqa: BLE001 - see below
            # A FAULT AFTER THE DOWNLOAD that no gate names (a full or read-only data
            # directory writing the stage, a bug): this check's `failed`, recorded like
            # any other (3.3, 4.2), so next_check_at moves on to the timer and the fault is
            # on /api/status. Left to the worker's loop it went unrecorded, and every
            # decode that woke the loop downloaded the archive again.
            logger.exception("NJ Transit static check (%s): fault after the download", trigger)
            error = f"the check could not finish: {describe_failure(exc)}"
            static_shared._record(NJT, promoted=False, error=error)
            return done(FAILED, error=error)

        # THE DATE, READ AGAIN AT THE ASSIGNMENT (Claude's pass on PR #163, change 3). The
        # gates judged the date on the Eastern date at their own instant, and the build and
        # the interlock come between them and here: a check that crosses midnight in between
        # would promote a candidate with no service on the day it starts serving. Judged
        # again, only when the date moved, by the two rules that read it: the always-gate's
        # service-date guard, on the candidate's own span (3.3: a refresh never promotes what
        # a cold start would refuse; the second review's F2), then Q12 (a), on the
        # candidate's calendar as built. The instant read for it is the one the assignment is
        # stamped with. Such a refusal comes after the interlock judged, so it publishes the
        # counts it judged by (the third ruling; the second review's F5).
        assigned_at = io.clock()
        refusal = _second_look(live, decision, njt_static.service_day(assigned_at))
        if refusal is not None:
            error = describe_failure(StaticValidationError(refusal))
            static_shared._record(NJT, promoted=False, error=error)
            return done(REFUSED, error=error, content=decision.content, counts=decision.counts)
        promoted = assign_njt(app, decision.candidate, now=assigned_at)
        mark_crossings_passed(record, promoted, promoted.identity.promoted_at or 0.0)
        static_shared._record(NJT, promoted=True, degraded=promoted.identity.degraded_members)
        try:
            stage.replace(njt_static.NJT_STATIC_ZIP)
        except OSError as exc:
            # THE FILE IS A CACHE OF THE BYTES, NOT THE STATE (3.1): the generation is
            # assigned and serving, and no reader opens the file again.
            logger.warning(
                "NJ Transit refresh promoted, but the cache file was not replaced (%s)", exc
            )
        return done(PROMOTED, content=decision.content, counts=decision.counts)
    finally:
        if stage is not None:
            stage.unlink(missing_ok=True)


def _second_look(live: NjtGeneration, decision: _Promote, day: str) -> str | None:
    """The refusal the assignment's date makes of a candidate the gates passed on another
    date, or None: nothing when the date has not moved."""
    if day == decision.judged_on:
        return None
    through = decision.candidate.identity.service_through
    expired = njt_static.schedule_expired(through, day) if through is not None else None
    return expired or njt_static.no_service_today(live.calendar, decision.candidate.calendar, day)


@dataclass(frozen=True)
class _Ended:
    """A check that ended short of a promotion, with what finish() records of it."""

    outcome: str
    fields: dict


@dataclass(frozen=True)
class _Promote:
    """A candidate that passed every gate and the interlock, staged and built."""

    stage: Path
    candidate: NjtGeneration
    content: str | None
    counts: dict
    # The Eastern date Q12 (a) was judged on at the gates, YYYYMMDD.
    judged_on: str


async def _decide(
    app: FastAPI, record: ArchiveRefresh, raw: bytes, live: NjtGeneration, io: RefreshIO
) -> _Ended | _Promote:
    """Everything a check does between the download and the assignment: the content
    comparison, Q25's settle, the stage, the gates, the build and the interlock. Returns
    how the check ended, or the candidate to promote; a stage it wrote and does not hand
    back is unlinked here."""
    content, sha256 = await asyncio.to_thread(_identify, raw)
    if reads_unchanged(content, sha256, live.identity):
        # THE SAME PUBLICATION, whatever its bytes where the live copy was read whole, or
        # the very bytes serving (3.1): nothing is gated or built, and trailing bytes after
        # an archive the process already serves change nothing (Q13 is a refusal of a
        # CHANGED download, 4.1). reads_unchanged says why each arm.
        return _Ended(UNCHANGED, {})

    # Q25: no gate or build beside the cold start's loads.
    while not cold_start_settled(app.state):
        await io.sleep(SETTLE_POLL_S)

    if content is not None and content == live.identity.content:
        # Arm (c): the same content in other bytes over a live copy with a degraded member.
        # The decorative gate alone, off the loop, says whether this copy is any better.
        failed = await asyncio.to_thread(njt_static.decorative_failure, raw)
        if reads_unchanged(content, sha256, live.identity, failed):
            return _Ended(UNCHANGED, {})

    stage = await asyncio.to_thread(_write_stage, raw)
    handed_back = False
    try:
        gates_at = io.clock()
        try:
            degraded = await asyncio.to_thread(
                njt_static.refresh_gates, stage, raw, live, now=gates_at
            )
        except StaticValidationError as exc:
            static_shared._record(NJT, promoted=False, error=describe_failure(exc))
            return _Ended(REFUSED, {"error": describe_failure(exc), "content": content})
        before = io.memory()
        try:
            candidate = await asyncio.to_thread(
                njt_static.build_njt_generation, stage, degraded_members=degraded, clock=io.clock
            )
        except Exception as exc:  # noqa: BLE001 - a builder that raises is a refusal (3.1, 3.3)
            record.last_build_memory = build_memory(before, io.memory())
            static_shared._record(NJT, promoted=False, error=describe_failure(exc))
            return _Ended(REFUSED, {"error": describe_failure(exc), "content": content})
        record.last_build_memory = build_memory(before, io.memory())
        if not candidate.stops:
            error = "invalid archive: the build serves no station"
            static_shared._record(NJT, promoted=False, error=error)
            return _Ended(REFUSED, {"error": error, "content": content})

        # THE INTERLOCK (Q21), on the body the trains poll kept, taken NOW, after the
        # download and the build (the rulings' item 4).
        body = getattr(app.state, "njt_trip_update_body", None)
        taken_at = io.clock()
        if njt_feed.interlock_body_is_usable(body, taken_at, io.max_body_age_s):
            assert body is not None
            judged = await asyncio.to_thread(_judge, body, live, candidate)
            counts: dict = {
                "trip_updates": judged[0],
                "live": njt_feed.interlock_counts(judged[1]),
                "candidate": njt_feed.interlock_counts(judged[2]),
            }
            hold = njt_feed.holds_candidate_back(judged[1], judged[2])
            neither = njt_feed.neither_can_judge(judged[1], judged[2])
        else:
            counts = {"trip_updates": None, "live": None, "candidate": None}
            hold = False
            neither = True
        held = {"error": TRAINS_NOT_ON_IT, "content": content, "counts": counts}
        if hold:
            return _Ended(HELD_BACK, held)
        if neither:
            bounded = (
                record.held_back_content == content
                and record.held_back_since is not None
                and taken_at - record.held_back_since >= NJT_PERIOD_S
            )
            if not bounded:
                return _Ended(HELD_BACK, {**held, "neither_could_judge": True})
        handed_back = True
        return _Promote(stage, candidate, content, counts, njt_static.service_day(gates_at))
    finally:
        if not handed_back:
            stage.unlink(missing_ok=True)


def _judge(
    body: njt_feed.TripUpdateBody, live: NjtGeneration, candidate: NjtGeneration
) -> tuple[int, njt_feed.IdentityReport, njt_feed.IdentityReport]:
    """The interlock's two decodes of one body, with the pure decoder, in the worker's
    thread (3.2), at the instant the trains poll decoded it."""
    trip_updates = njt_feed.count_trip_updates(body.raw)
    *_, live_report = njt_feed.decode_njt_trip_updates(
        body.raw, live.stops, live.trips, body.decoded_at, live.lines
    )
    *_, candidate_report = njt_feed.decode_njt_trip_updates(
        body.raw, candidate.stops, candidate.trips, body.decoded_at, candidate.lines
    )
    return trip_updates, live_report, candidate_report


# ---------------------------------------------------------------------------
# The worker
# ---------------------------------------------------------------------------


class RefreshWorker:
    """THE ONE REFRESH WORKER (3.2, 3.10): one task, one check at a time.

    It sleeps until the next thing due, the timer or a rung (next_check_at) or the live
    generation's next validity crossing, or until something it waits on happens: the trains
    poll's decode (note_njt_decode), which is what a deferred check waits for, and while a
    refused token is waited out also a fresh read of the cache each MINT_RECHECK_S. It never
    starts a task of its own: each check is awaited to its end before the next is chosen.
    """

    def __init__(self, app: FastAPI, io: RefreshIO | None = None) -> None:
        self.app = app
        self.io = io or RefreshIO()
        self.njt = ArchiveRefresh()
        self._wake = asyncio.Event()

    def note_njt_decode(self) -> None:
        """The trains poll decoded a body: a deferred check may run now."""
        self._wake.set()

    def poke(self) -> None:
        """Look again at what is due: for a caller that moved the clock."""
        self._wake.set()

    def cold_start_promoted(self, generation: NjtGeneration, memory: dict | None) -> None:
        """THE ARCHIVE'S FIRST `promoted` CHECK (3.9): the cold start's assignment, from
        whose instant the timer runs. It has no interlock, so its interlock_counts is null,
        and its build is the attempt's, whose memory the warmup read around it."""
        at = generation.identity.promoted_at or self.io.clock()
        finish(self.njt, PROMOTED, trigger=COLD_START, ended_at=at, rand=self.io.rand)
        self.njt.interlock_counts = None
        if memory is not None:
            self.njt.last_build_memory = memory
        mark_crossings_passed(self.njt, generation, at)
        self._wake.set()

    def next_action(self) -> tuple[float, str] | None:
        """(when, trigger) of the next check, or None while nothing but an event can start
        one. A validity crossing that has come goes first: a timer tick also due then is
        that same check."""
        generation = njt_generation(self.app.state)
        record = self.njt
        if generation is None or record.last_checked_at is None:
            return None
        now = self.io.clock()
        crossing = next_validity_crossing(record, generation)
        due_crossing = crossing is not None and crossing <= now
        if record.waiting is not None:
            borrowed = self.io.borrow()
            if borrowed is None:
                return None
            if record.waiting == "mint" and borrowed == record.refused_token:
                return None
            # A crossing that came during the wait is answered by this same re-run, labelled
            # `validity`, as a crossing due with the timer is: re-run as the timer, it would
            # leave the crossing unfired and a second download would follow at once.
            return now, VALIDITY if due_crossing else record.next_trigger
        if due_crossing:
            return now, VALIDITY
        options = []
        if record.next_check_at is not None:
            options.append((record.next_check_at, record.next_trigger))
        if crossing is not None:
            options.append((crossing, VALIDITY))
        return min(options, default=None)

    async def check(self, trigger: str) -> str | None:
        """One check, the validity crossing it answers marked fired first."""
        generation = njt_generation(self.app.state)
        if trigger == VALIDITY and generation is not None:
            now = self.io.clock()
            for name, at in validity_crossings(generation.identity.service_through).items():
                if at <= now:
                    self.njt.validity_fired.add((generation.identity.content, name))
        return await check_njt(self.app, self.njt, trigger, self.io)

    async def _wait(self, timeout: float | None) -> None:
        try:
            async with asyncio.timeout(timeout):
                await self._wake.wait()
        except TimeoutError:
            pass

    async def run(self) -> None:
        """The worker's loop, for the app's lifetime."""
        while True:
            self._wake.clear()
            try:
                action = self.next_action()
                if action is None:
                    await self._wait(MINT_RECHECK_S if self.njt.waiting == "mint" else None)
                    continue
                due, trigger = action
                delay = due - self.io.clock()
                if delay > 0:
                    await self._wait(delay)
                    continue
                await self.check(trigger)
            except asyncio.CancelledError:
                raise
            except Exception:
                # The loop dying would end every later refresh for the process's life, the
                # very defect this module exists to remove, so a fault is logged and waited
                # out instead.
                logger.exception("NJ Transit static refresh: unexpected error; continuing")
                await self.io.sleep(IDLE_AFTER_ERROR_S)


def njt_archive_entry(state: object, recorded: dict | None) -> dict | None:
    """static_archives.njt as /api/status serves it: the download fields static_shared
    records, with the generation's identity and the refresh's fields (3.5, 4.5). None when
    nothing has touched NJ Transit (no download, no generation): an unconfigured deployment
    publishes no key, as before.

    THE REFRESH'S FIELDS DESCRIBE CHECKS OF A HELD GENERATION, so with none held they are
    all null: before the cold start's first assignment there has been no check, and the
    first is that assignment (3.9)."""
    generation = njt_generation(state)
    if generation is None and recorded is None:
        return None
    worker = getattr(state, "static_refresh", None)
    record = worker.njt if isinstance(worker, RefreshWorker) and generation is not None else None
    entry = dict(
        recorded
        or {
            "last_promoted_at": None,
            "last_download_error": None,
            "failed_downloads": 0,
            "degraded_members": {},
        }
    )
    # REDEFINED (3.5): the instant of the assignment readers hold, not of the file's rename.
    entry["last_promoted_at"] = generation.identity.promoted_at if generation else None
    if generation is not None:
        entry["degraded_members"] = dict(generation.identity.degraded_members)
    entry["generation"] = generation.identity.published() if generation else None
    entry.update((record or ArchiveRefresh()).published())
    if record is None or record.last_check is None:
        entry["consecutive_failures"] = None
    return entry
