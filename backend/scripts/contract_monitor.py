#!/usr/bin/env python3
"""Live upstream contract monitor.

CI is deliberately hermetic: the golden fixtures pin decode behavior against
captured reality, so a green pipeline proves the code still parses YESTERDAY's
bytes. It cannot tell when live reality drifts out from under those goldens:
an upstream schema change, a moved or renamed feed URL, a dead community
bridge, a static feed that expired. This script is the other half. It runs on
a schedule (see .github/workflows/contract-monitor.yml), fetches every upstream
source and the production deployment, and decodes each with the SAME functions
production uses, so a pass means the actual app code paths still work against
today's live data.

Two guiding principles shape every check here:

  1. FAIL means a human should look TODAY; WARN means notable but expected in
     some conditions; PASS means healthy. A monitor that flaps gets muted, so
     every check bands its judgement (ranges, not exact counts) and knows which
     emptiness is normal (a railroad feed is legitimately thin overnight; the
     ferry is closed at night; an alerts feed with zero active alerts is good
     news). WHY each band sits where it does is spelled out at its constant or
     its check.

  2. Reuse, never reimplement. Every check calls the production parse/decode
     functions (feeds._decode_feed, feeds._decode_railroad_feed,
     feeds._decode_path_feed, feeds._decode_alerts, path_static._parse_zip,
     ferry_static._parse_zip, railroad_static._parse_stops, static_data's
     parsers). If a check ran forked logic, it could pass while production
     broke, or vice versa, defeating the point. Where a module exposes no
     bytes-level entry point (subway static parses from a fixed on-disk path),
     the monitor feeds it a temp copy rather than reimplement the parse.

Structure: each check is a small, individually testable function that returns a
Result (name, PASS | WARN | FAIL, detail). Fetching, the clock, and the
environment are injected so the whole suite runs hermetically in tests with no
network. main() wires the real httpx fetcher, the wall clock, and os.environ,
prints one line per check, writes a markdown table to the job summary when
running under GitHub Actions, and exits non-zero only when something FAILed
(WARNs never fail the run but always appear).

This monitor changes no app behavior: it adds no endpoint, touches no poller or
warmup, and is never a gate on the normal CI pipeline.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import string
import sys
import tempfile
import time
import zipfile
from datetime import UTC, datetime, timedelta
from datetime import time as dt_time
from pathlib import Path
from types import MappingProxyType
from typing import Callable, Mapping, NamedTuple, TypeGuard

import httpx
from google.protobuf.message import DecodeError
from google.transit import gtfs_realtime_pb2

# The gen_*.py scripts use this same two-line preamble so a script run directly
# (python scripts/contract_monitor.py) can import the app modules that live in
# backend/, which is not on sys.path when scripts/ is the entry directory.
REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

import env_seams  # noqa: E402
import feeds  # noqa: E402
import ferry_static  # noqa: E402
import njt_auth  # noqa: E402
import njt_static  # noqa: E402
import path_static  # noqa: E402
import railroad_static  # noqa: E402
import static_data  # noqa: E402
import static_shared  # noqa: E402
from cache import FEED_STALE_AFTER_S  # noqa: E402
from cache import _sanitize_upstream as _sanitize  # noqa: E402
from feeds import njt as njt_feed  # noqa: E402
from static_shared import archive_content_digest, archive_trailing_bytes  # noqa: E402

# ---------------------------------------------------------------------------
# Result model
# ---------------------------------------------------------------------------

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"

_SEVERITY = {PASS: 0, WARN: 1, FAIL: 2}


class Result(NamedTuple):
    name: str
    status: str
    detail: str
    # WHAT A STATIC LINE DOWNLOADED (the static refresh design's Step 0): its archive's
    # identity, and for njt-static its members and rows, or "" for a line that downloaded
    # nothing. Carried beside the reasons, never inside them, so each reader takes what it
    # needs without cutting printed text: the run log and the job summary print it after
    # the reasons (printed_detail), and the push carries the reasons alone
    # (push_file_body). With an empty default, so every other line is unchanged.
    identity: str = ""
    # THE ARCHIVES THIS LINE DID NOT TAKE, by static_archives' keys: each one the app's own
    # gate refused, or that this run asked for and could not download (Release 2, Step 4b,
    # "Open at the build" item 68). For production:healthz, which WARNs on
    # static-refresh-failing only where the run has seen why (_refresh_excused), and printed
    # nowhere. NOT "the line did not PASS": a floor, an end date and a member the app serves
    # without are the monitor's own to report, over a publication the app takes. By archive,
    # because railroad-static downloads two.
    untaken: tuple[str, ...] = ()


def _worst(statuses: list[str]) -> str:
    """The most severe status in the list (FAIL > WARN > PASS), or PASS when the
    list is empty. Checks accumulate per-concern statuses and fold them here so
    one FAIL among several PASSes still fails the whole check."""
    return max(statuses, key=lambda s: _SEVERITY[s]) if statuses else PASS


# ---------------------------------------------------------------------------
# Fetching (injected)
# ---------------------------------------------------------------------------


# A response that carried no headers, or a fetch a test built without them. Read-only, so
# the one default every FetchResult shares can never be written through.
_NO_HEADERS: Mapping[str, str] = MappingProxyType({})


class FetchResult(NamedTuple):
    status: int
    content: bytes
    # THE RESPONSE'S HEADERS, read only by archive_identity, which prints an archive's ETag
    # and Last-Modified (the static refresh design's Step 0). Last, with an empty default,
    # so every check that never reads them and every test that builds a FetchResult of two
    # is unchanged. Matched without regard to case (_header), because the real fetcher
    # hands over httpx's Headers and a test a plain dict.
    headers: Mapping[str, str] = _NO_HEADERS


# A fetcher takes (url, headers, params, files) and returns a FetchResult, or
# raises on a transport error. Injected everywhere so tests never touch the
# network. `files` is the NJ Transit addition (15a): passing it makes the request a
# POST carrying multipart/form-data, which is the ONLY shape the RailData
# endpoints answer. Every other source here is a GET and passes it as None.
Fetcher = Callable[..., FetchResult]

# One short pause between the two attempts. WHY exactly one retry: a single
# transient blip (a dropped connection, a momentary 5xx from a CDN) should not
# page a human, but a source that is genuinely down stays down across a few
# seconds, so a second consecutive miss is a real signal. More retries would
# only delay a true failure and mask a degrading source.
RETRY_DELAY_S = 3.0

# Per-request ceiling for the real fetcher. Generous: the largest download is
# the subway static zip (a few MB), and the monitor is not latency-sensitive.
REQUEST_TIMEOUT_S = 30.0


def _fetch_retrying(
    fetch: Fetcher,
    url: str,
    sleep: Callable[[float], None],
    *,
    headers: dict[str, str] | None = None,
    params: dict[str, str] | None = None,
    files: dict[str, str] | None = None,
) -> tuple[FetchResult | None, str]:
    """Fetch once, and on a transport error OR a non-200, wait a short delay and
    try exactly once more. Returns (result, "") on a 200, else (None, detail)
    where detail is a sanitized reason for the caller's FAIL line. Any URL in an
    exception string (including a key-bearing bus URL) is scrubbed by _sanitize,
    so a failure detail never leaks a secret.

    `files` turns the request into a POST (NJ Transit, 15a). RETRYING SUCH A
    REQUEST IS SAFE ONLY BECAUSE THE CALLER ALREADY HOLDS ITS TOKEN: the retry
    re-sends the same form, so it costs one more data fetch and no additional
    mint. The mint itself must never come through here, and does not."""
    last = ""
    for attempt in (1, 2):
        try:
            res = fetch(url, headers=headers, params=params, files=files)
        except Exception as exc:  # noqa: BLE001 - any transport failure is a miss
            last = f"transport error: {_sanitize(exc)}"
        else:
            if res.status == 200:
                return res, ""
            last = f"HTTP {res.status}"
        if attempt == 1:
            sleep(RETRY_DELAY_S)
    return None, last


def make_httpx_fetcher(
    timeout: float = REQUEST_TIMEOUT_S,
    client_factory: Callable[[], httpx.Client] | None = None,
) -> Fetcher:
    """The production fetcher: a follow-redirects GET, or, when `files` is given, a
    POST that never follows one.

    THE GET ARM FOLLOWS REDIRECTS because two static sources (ferry utility URL,
    the MTA developer static paths) 30x to their real zip. A GET carries no body,
    so there is nothing a redirect could deliver anywhere it should not go.

    THE POST ARM NEVER FOLLOWS ONE (Audit 4, F2), and the asymmetry is the point.
    The POST arm exists for NJ Transit and only for it: every RailData endpoint is
    POST multipart/form-data with the token as a form field, and the mint carries
    the username and password the same way. httpx re-sends a POST body on a 307 or
    308, to a different origin included, so a redirect from raildata would deliver
    this environment's credentials to whatever host the Location named. The GET
    arm's reasoning is about a body the upstream SENDS and does not extend to one we
    send. A 3xx comes back as the status it is, and every caller reads it as a
    non-200: _NjtToken fails the mint, _fetch_retrying fails the fetch.

    httpx sends multipart when handed `files`, and (None, value) is its documented
    way to put a plain text field into a multipart body without inventing a
    filename. It stays one fetcher rather than two so the injection seam the whole
    suite is built on does not fork.

    `client_factory` builds the httpx.Client each request goes through; None means a
    plain client. It is an injection seam so a test can prove the redirect rule of
    each arm against a real httpx client over a mock transport, with no socket and
    no monkeypatching of httpx. The timeout is still passed per request, so an
    injected client cannot loosen the ceiling by accident."""

    def client() -> httpx.Client:
        return httpx.Client() if client_factory is None else client_factory()

    def fetch(
        url: str,
        headers: dict[str, str] | None = None,
        params: dict[str, str] | None = None,
        files: dict[str, str] | None = None,
    ) -> FetchResult:
        with client() as http:
            if files is not None:
                resp = http.post(
                    url,
                    headers=headers,
                    params=params,
                    files={key: (None, value) for key, value in files.items()},
                    follow_redirects=False,
                    timeout=timeout,
                )
            else:
                resp = http.get(
                    url, headers=headers, params=params, follow_redirects=True, timeout=timeout
                )
        # THE HEADERS OF THE RESPONSE RETURNED, which on the GET arm is the last one after
        # its redirects: an archive's validators belong to the host that served its bytes,
        # not to a hop that only pointed there.
        return FetchResult(resp.status_code, resp.content, resp.headers)

    return fetch


# ---------------------------------------------------------------------------
# Thresholds and bands (WHY at each constant)
# ---------------------------------------------------------------------------

# Realtime freshness by feed header (the feed's own content clock). 10 minutes
# for the MTA feeds: they regenerate roughly every 30 seconds, so a 10 minute
# gap means the upstream stopped publishing, not ordinary jitter. This is a
# WARN per feed (a single lagging line group happens) and only a FAIL when
# EVERY live feed in a group is stale (a systemic publish outage).
REALTIME_STALE_S = 600.0

# PATH bridge freshness is tighter: the community bridge rewrites its feed about
# every 15 seconds, so a 5 minute gap already means it stopped writing. The
# bridge is a single source, so its staleness is a FAIL (there is no sibling
# feed to fall back to).
PATH_STALE_S = 300.0

# Share of PATH bridge trip-update entities whose stop ids must resolve against
# the 13a static parent table. A couple of unresolved is tolerable (one renamed
# station); a large share means the static table and the bridge diverged and
# rider trains are silently dropped from the map.
PATH_RESOLVE_FLOOR = 0.95

# Share of in-service ferry realtime trips that must join to a route through the
# static trips table. A ferry realtime trip carries an EMPTY route_id, so this
# join is the only way to color it; a low rate means the static/realtime trip id
# namespaces drifted apart. 90% leaves room for a handful of brand-new trip ids
# the static feed has not caught up to yet.
FERRY_JOIN_FLOOR = 0.90

# A published static feed whose end date is within this window is about to
# expire (WARN); one already past is expired (FAIL). Generous because publishers
# reissue every few weeks and a month of runway is plenty of warning.
FEED_END_WARN_DAYS = 30

# Production /api/status per-feed poll-age BANDS. Two edges, not one, because a
# single threshold forces a choice between crying wolf and saying nothing:
#
#   < 600s          PASS. Normal.
#   600s to 1800s   WARN. Worth a look. Upstream blips at this scale recover on
#                   their own, and the direct upstream checks above are the
#                   authoritative signal for whether the provider is down.
#   > 1800s         FAIL. Half an hour of no successful poll is not a blip, it is
#                   an outage a person should see today.
#
# The GAP between the two edges is the point: it is what keeps a flapping upstream
# from training the operator to ignore FAILs. A monitor whose red light is usually
# noise is worse than no monitor, so FAIL is reserved for "this is really broken".
PRODUCTION_FEED_STALE_S = 600.0
PRODUCTION_FEED_FAIL_S = 1800.0

# Mirrors feeds.alerts.ALERT_RETENTION_MAX_S (1800). MIRRORED, not imported: this
# script runs standalone in CI against the PUBLIC deployment with no app package on
# sys.path, which is what lets it catch a bad deploy rather than testing the code it
# was built from. The coupling is real, so if the backend's retention horizon moves,
# move this with it: past that horizon the backend has DROPPED a down system's
# retained alerts, so riders are no longer seeing them and the outage stops being
# invisible-but-covered.
PRODUCTION_ALERT_RETENTION_MAX_S = 1800.0

# The degraded codes /healthz publishes. MIRRORED, not imported, for exactly the
# reason stated just above: what the monitor DEMANDS of production has to be its
# own statement, so that editing the app cannot quietly edit the monitor's
# expectations. Importing models.HEALTH_DEGRADED_CODES would mean deleting a code
# there silently stops this watching that state, which is the F1 blindness all
# over again, one level up.
#
# The coupling is real and is held by a test rather than by an import:
# test_contract_monitor asserts this tuple equals models.HEALTH_DEGRADED_CODES,
# so teaching the probe a new degraded state without teaching the monitor to
# watch it fails CI.
PRODUCTION_HEALTH_CODES = (
    "no-feed-fresh",
    "bus-route-index-failed",
    "subway-static-failed",
    "feed-content-stale",
    "subway-groups-down",
    "njt-mint-quota",
    "observations-qualified",
    "njt-mint-allowance",
    "subway-lines-degraded",
    "subway-route-unmapped",
    "njt-schedule-behind",
    "static-refresh-failing",
)

# THE TWO RECOGNIZED CODES THAT ARE ALWAYS A WARN, NOT A FAIL, AND A THIRD THAT IS ONE IN ONE
# CASE (static-refresh-failing, below). Every other code names a state
# riders are paying for now; subway-route-unmapped (Amendment 1, Q1) names a route that a
# live subway group served, or the static routes index lists, and the app's route-to-group
# table has no row for. Nothing is
# broken for riders at that moment: what it costs is that a station served by that route
# may not name the route's group on its board when the group goes dark, so it asks for a
# table row in the next deploy, not a page. The run reads the routes and their groups from
# /api/status's subway_unmapped_routes and prints them (_unmapped_route_names).
#
# njt-schedule-behind is a WARN HERE AND A FAIL ELSEWHERE, because this line cannot tell
# its two causes apart and production:njt-schedule can: the same trains contradict
# production's schedule whether NJ Transit has published a newer one the refresh has not
# taken, or its realtime feed has moved ahead of its own schedule endpoint (run 445's
# shape, which neither the refresh nor a cold start can take while the endpoint lags).
# Failing on the code would page for the second.
# MIRRORED as literals for the reason PRODUCTION_HEALTH_CODES is.
_WARN_HEALTH_CODES = ("subway-route-unmapped", "njt-schedule-behind")

# static-refresh-failing is a FAIL, and a WARN IN A RUN WHOSE OWN STATIC LINES REFUSED OR
# COULD NOT DOWNLOAD EVERY ARCHIVE IT IS RAISED FOR (the design's Q4; Release 2, Step 4b,
# "Open at the build" item 68): the refresh's checks then refuse what the app's gate refuses,
# or miss the download this run missed, and this run has seen why; the static line is the one
# that FAILs that run, as production:njt-schedule's refused arm WARNs and leaves the FAIL to
# njt-static. The code is any of six archives', and static_archives says whose
# (_failing_refreshes). One failing archive this run did take keeps the FAIL, whatever the
# others did: that refresh is production's to answer for (_refresh_excused).
#
# WHERE static_archives DOES NOT SAY WHOSE, THE RULE IS THE ONE THIS CONSTANT IS NAMED FOR: a
# WARN in a run whose own njt-static line REFUSED its download, and nothing less. That is a
# production whose five public archives publish no refresh_failing, a release before Step 4b,
# where the code is NJ Transit's alone; and a /api/status that names no archive failing beside
# a /healthz, read seconds after it, that raises the code.
_WARN_WHEN_NJT_REFUSED = ("static-refresh-failing",)

# Every archive the process refreshes, as /api/status static_archives keys it, with the line
# of this run that downloads the same publication. A CLOSED SET, for the rule only recognized
# codes are printed by: an archive outside it is counted, never quoted, and keeps the FAIL.
# MIRRORED as literals for the reason PRODUCTION_HEALTH_CODES is, and held to the app's keys
# by a test.
_REFRESHED_ARCHIVES = {
    "subway": "subway-static",
    "railroad_LIRR": "railroad-static",
    "railroad_MNR": "railroad-static",
    "path": "path-static",
    "ferry": "ferry-static",
    "njt": "njt-static",
}

# The arms an archive's refresh_failing can name (static_refresh.refresh_failing_arms, and
# public_failing_arms, which has the first two), a closed set by the same rule. What each
# means is in static-refresh-failing's note below.
_REFRESH_ARMS = ("failures", "age", "expired")

# Prose for the codes whose NAME does not say what the operator should do. Seven need
# it. "njt-mint-quota" reports a budget that is spent, which is a different
# instruction from "something broke", and "njt-mint-allowance" reports production
# holding at its own share of that budget, which is the same instruction.
# "subway-lines-degraded" names what riders lost and not whose fault it is, which decides
# the cure: over a publication that draws nothing the running process takes the first that
# draws, and over one that draws a redeploy is what reloads the lines.
# "static-refresh-failing" does not name which of the six archives' refreshes is failing, by
# which of three arms, or where /api/status says so.
# "subway-route-unmapped" asks for a table row and "njt-schedule-behind" sends the reader
# to the line that can say whether the refresh has taken the publication, which neither name
# says.
# "observations-qualified" reports what riders are
# SHOWN rather than what a feed or the build did, and its name says none of what was
# qualified, from what age (REALTIME_STALE_S, the header band, never a rider's 90s),
# that nothing on the deployment's side can clear it, that a feed failing since a deploy
# reaches it only ten minutes after the new process first polls it, which waits for the
# feed's static data (Amendment 1's Q5; before Q5 a fresh process could not see such a
# feed at all), so a clean run inside that time is not proof of recovery, or that one
# railroad can trip it on a quiet night.
# Every
# other code names something broken, and its name is the whole instruction. OURS, not the
# deployment's: these are literals in this file keyed by codes from this file's own
# tuple, so the "only recognized codes are printed" rule in _check_production_health
# is not widened by them. Nothing from the wire is echoed.
_HEALTH_CODE_NOTES = {
    "subway-lines-degraded": (
        "production's subway serves every station without route lines; when /api/status "
        "static_archives.subway.degraded_members names shapes.txt, the publication it "
        "serves draws nothing and the fault is upstream's: the static refresh checks the "
        "archive every hour and takes the first publication its gates accept whose "
        "shapes.txt draws, with no redeploy, and this run's subway-static check reports "
        "whether upstream's draws; when it names nothing, the lines failed to load from an "
        "archive that draws, the refresh reads that same publication as unchanged at every "
        "check, and a redeploy restores them"
    ),
    "njt-mint-allowance": (
        "production has spent its own allowance of NJ Transit mints for the Eastern day "
        f"({njt_auth.DAILY_MINT_ALLOWANCE} by default; /api/status njt_mint_allowance "
        "carries the deployment's own figure) and is holding until midnight, so the rest "
        "of the account's ten stay for this monitor and for operator work; this is the "
        "budget, not an NJ Transit outage, and a redeploy does not fix it: the new "
        "process starts a fresh allowance, so against the same fault it spends up to "
        f"{njt_auth.DAILY_MINT_ALLOWANCE} more of the account's mints, which come out of "
        "this monitor's share"
    ),
    "njt-mint-quota": (
        "production has spent NJ Transit's ten mints for the Eastern day, so its NJ "
        "Transit layer is dark until midnight; this is the budget, not an NJ Transit "
        "outage, and a redeploy would spend another mint rather than fix it"
    ),
    "observations-qualified": (
        "a system has served riders nothing current for the operator band (every row "
        f"more than {int(REALTIME_STALE_S)}s old, undated where its provider dates rows, "
        "or of no known provenance), or has been failing past the retention cap with its "
        "rows dropped, or serves no row and has been failing, or has never decoded, for "
        f"more than {int(REALTIME_STALE_S)}s since its last decode or since the process "
        "first tried it; the cause is upstream or the failing feed, so a redeploy fixes "
        "nothing about it, and a feed failing since a deploy reaches this only ten minutes "
        "after the new process first polls it, which waits for the feed's static data, so "
        "a clean run inside that time is not proof of recovery (read /api/status: "
        "subway_feeds.failed, railroad_feeds.failed, "
        "path_feeds.failed, ferry_feeds.failed and njt_feeds.failed name every feed "
        "failing now); known false positive: a sparsely served LIRR (a late night with "
        f"few trips) can have every prediction older than {int(REALTIME_STALE_S)}s with "
        "nothing wrong"
    ),
    "subway-route-unmapped": (
        "a live subway group served, or the static routes index lists, a route the app's "
        "route-to-group table (feeds.SUBWAY_ROUTE_GROUPS) has no row for, so a station that "
        "route serves may not "
        "name the group on its board when the group goes dark; add the row from a capture of "
        "the feeds and redeploy, which is also what clears the code, since a running process "
        "holds it for its life"
    ),
    "njt-schedule-behind": (
        "for ten minutes of the NJ Transit decodes that could say, and through any outage or "
        "quiet night since, production's trains have disagreed with the schedule it holds, "
        "by the witness named here; riders are shown the trains' own numbers, and a train "
        "the schedule cannot speak for its own last stop or, where the stop witness marks "
        "it, its line and number; production:njt-schedule says whether the refresh has "
        "taken the publication"
    ),
    "static-refresh-failing": (
        "production's refresh of one or more of its six static archives (the subway's, the "
        "LIRR's, Metro-North's, PATH's, the ferry's and NJ Transit's) is failing, by any of "
        "three arms: failures, three refused or failed checks in a row; age, no good check "
        "for three of the archive's own timer periods (3 h for a public archive, 18 h for NJ "
        "Transit, whose time under a mint hold is left out); expired, NJ Transit's alone, "
        "the schedule it holds is past its last service day (read /api/status "
        "static_archives: each archive's refresh_failing names its arms, beside last_check, "
        "last_refresh_error, consecutive_failures and last_good_at, and NJ Transit's "
        "generation.service_through); a held-back check is a good check and raises nothing "
        "here; a WARN in a run whose own static lines refused or could not download every "
        "archive it is raised for, which those lines FAIL"
    ),
}

# The witnesses that raise njt-schedule-behind, as /api/status njt_evidence.raised_by names
# them (Release 2, Step 2; Q8, Q9), each with the words this line prints for it. A CLOSED
# SET, for the rule only recognized codes are printed by: a name outside it is counted.
_SCHEDULE_WITNESSES = {
    "behind": "the behind run (trains whose numbers contradict their trip ids')",
    "miss": "the MISS run (trip ids the schedule lacks)",
    "stop": "the stop run (stop ids the held table lacks, or speeds no train makes)",
}

# THE ONE RIDER-FACING BOARD THE PRODUCTION SECTION READS (contract 6.2): the subway
# station whose /api/subway-arrivals board production:board-clock and
# production:board-contributors judge. MIRRORED, a literal of this file's own, for the
# reason PRODUCTION_HEALTH_CODES is. G08 is Forest Hills-71 Av, served by the ACE, BDFM
# and NQRW feed groups, and the E and F stop there around the clock, so the board
# always has at least two contributors to tell apart, which is what the second check
# needs. The id is taken from MTA's published station ids and CANNOT be verified from
# committed data: the repository's subway captures carry only the 1-7+S platforms. A
# 404 from the deployment on this board means the id has gone and must be re-picked.
PRODUCTION_BOARD_STATION = "G08"

# How far apart the two /api/status probes sit when witnessing a replayed
# served_at. Two seconds, and both ends of that are chosen: long enough that a
# live deployment's second response is unambiguously built later (served_at is
# stamped per response from time.time(), so live deltas are never zero), and far
# inside FEED_STALE_AFTER_S (90) so nothing the two payloads report can
# legitimately change between them and no other check has to reason about which
# probe it read.
PRODUCTION_REPLAY_PROBE_GAP_S = 2.0

# A live second response is built at least PRODUCTION_REPLAY_PROBE_GAP_S after the
# first, because the monitor slept that long after receiving the first one. Half
# of it is therefore a wide margin that still fails a frozen served_at (delta 0),
# a clock stepped backwards (delta < 0), and a caching layer with a TTL up to half
# the gap. Kept as a fraction of the gap rather than an absolute so the two move
# together.
PRODUCTION_REPLAY_MIN_ADVANCE_RATIO = 0.5

# Static count floors, all set well below the real numbers so ordinary feed
# churn never trips them; they exist to catch a gutted or truncated feed.
SUBWAY_STATIC_MIN_STOPS = 100  # real stops.txt carries ~1900 platform+parent rows
RAILROAD_STATIC_MIN_STOPS = 20  # LIRR ~240, MNR ~180 stops
PATH_STATIC_MIN_PARENTS = 10  # 13 PATH parent stations
FERRY_STATIC_MIN_ROUTES = 7  # 9 NYC Ferry routes
FERRY_STATIC_MIN_STOPS = 40  # 50 NYC Ferry stops
NJT_STATIC_MIN_ROUTES = 10  # 12 NJ Transit rail routes (probed 2026-08-05)
# 172 NJ Transit stops on 2026-08-05 and still at run #425 (2026-11-02); 229 on
# 2026-11-06, 65 of them light-rail rows no trip calls at, so the 164 rail stations
# alone still clear the floor.
NJT_STATIC_MIN_STOPS = 140

# THE IDENTITY STATIONS, as (stop_code, station, lat, lon), and the radius that ties
# each code to its place. Keyed on the code and measured against the point, never on
# the id or the name: the reasons, with the run numbers, are over the check in
# check_njt_static. The points are the stations' published coordinates to four
# decimals; the 2026-11-06 rows sit 6 m (NY) and 5 m (NP) from them.
NJT_IDENTITY_STOPS = (
    ("NY", "Penn Station New York", 40.7500, -73.9924),
    ("NP", "Newark Penn Station", 40.7342, -74.1646),
)
# 200 M IS NOWHERE NEAR THE NEXT STATION (measured on the 2026-11-06 publication): the
# nearest other rail station is Hoboken, 3.4 km from the NY point, and Newark Broad
# Street, 1.6 km from the NP point. So a code reassigned to any other rail station
# fails it.
# NJ TRANSIT DOES MOVE PUBLISHED POINTS, though, and 200 m does not cover every move
# (measured 2026-11-06, joined by stop_code): from the 2026-09-01 capture to the
# 2026-11-06 publication 159 of 164 stations held within 1 m (Penn 0.2 m, Newark Penn
# 0.3 m) and 5 moved 33 to 285 m (Lyndhurst 285, South Orange 179, Radburn 118, Route
# 23 68, Lindenwold 33). A re-survey the size of Lyndhurst's at either identity station
# FAILs this check with the feed still sound; the FAIL gives the distance, and it is a
# come-and-look.
NJT_IDENTITY_RADIUS_M = 200.0
# The mean earth radius (IUGG), for _distance_m. A sphere is within about 0.5% of the
# ellipsoid, which is under a metre at the 200 m limit.
EARTH_MEAN_RADIUS_M = 6371008.8

# NJ Transit's staleness band, and it exists because this feed answers the
# staleness question differently from every other one here. There is NO
# feed_info.txt and therefore no feed_end_date, so _feed_end_date_status has
# nothing to read; service is the 8,697-row calendar_dates table, and the last day
# it schedules IS the feed's end date. The loader's validator draws the hard line
# (a feed that leads today by nothing cannot be served from at all); this is the
# approach warning, deliberately the same 30 days as FEED_END_WARN_DAYS so the two
# staleness stories read alike even though they read different tables.
NJT_SERVICE_WARN_DAYS = 30

# Required zip members per static source: the files the production parser opens.
# stop_times.txt is required for PATH and ferry (a real GTFS always ships it,
# and its absence in a live feed is a real truncation) even though the trimmed
# test fixtures omit it for size; the presence check is structural, separate
# from the parse.
# THE SUBWAY'S LIST IS THE APP'S LIST (the operator's ruling on review finding H8,
# claude/subway-hub-definition). It stayed ("stops.txt", "shapes.txt") through PR 116, which
# made trips.txt and stop_times.txt required members and relied on /healthz for the rest,
# and /healthz saw a cold start but not a warm process refusing a new publication: that
# process kept serving the last-known-good, reported ready, and the drift check passed the
# publication it had just refused. (Since Release 2's Step 4b a running process checks the
# subway's archive every hour, and /healthz names static-refresh-failing at the third refusal
# in a row; this line still says it at the first run.) So the monitor names every member
# static_data._REQUIRED_MEMBERS does, and test_contract_monitor holds the two equal.
# shapes.txt LEFT THAT LIST on claude/a02-publication-validation (the operator's ruling:
# geometry stays decorative): the app now serves a publication without usable lines,
# naming shapes.txt as a degraded member, rather than refusing it. So it is WATCHED here
# at WARN (see NJT_WATCHED_MEMBERS for why a WARN), and watched for more than presence:
# check_subway_static also WARNs when the member is there and draws nothing, read
# through the app's own route-shapes loader, because that publication is what the next
# deploy would serve without lines. The production half is /healthz's
# subway-lines-degraded, on PRODUCTION_HEALTH_CODES above.
SUBWAY_REQUIRED_MEMBERS = (
    "stops.txt",
    "trips.txt",
    "stop_times.txt",
    "transfers.txt",
)
SUBWAY_WATCHED_MEMBERS = ("shapes.txt",)
# routes.txt joined these three on claude/static-rule-siblings: each loader had required
# it for a long while (its _REQUIRED_MEMBERS) and the monitor's lists had not followed,
# which the roster test in test_contract_monitor now holds equal for all five.
RAILROAD_REQUIRED_MEMBERS = ("stops.txt", "trips.txt", "shapes.txt", "routes.txt")
# The railroads' routes-per-station index is DECORATIVE since claude/static-rule-siblings
# (D3): a publication without a stop_times.txt that builds it is served without the
# index, so its absence is a WARN, as the subway's and NJ Transit's shapes.txt are.
RAILROAD_WATCHED_MEMBERS = ("stop_times.txt",)
PATH_REQUIRED_MEMBERS = ("stops.txt", "trips.txt", "shapes.txt", "stop_times.txt", "routes.txt")
FERRY_REQUIRED_MEMBERS = ("stops.txt", "trips.txt", "shapes.txt", "stop_times.txt", "routes.txt")
# NJ Transit ships NO calendar.txt and NO feed_info.txt, by design, so neither can
# be required here; requiring either would FAIL the monitor on every valid
# publication. calendar_dates.txt takes calendar's place and IS required, because
# without it the feed carries no service span at all.
NJT_REQUIRED_MEMBERS = (
    "agency.txt",
    "routes.txt",
    "trips.txt",
    "stops.txt",
    "stop_times.txt",
    "calendar_dates.txt",
)

# Members the monitor WATCHES but the app does not need. A separate tuple with a
# separate band, because the two answer different questions and conflating them
# gets the severity wrong in the direction that matters.
#
# shapes.txt is the case. njt_static draws its route lines from it (15c) and does not
# require it, and a hermetic test pins that a publication without it still serves. So
# upstream dropping it is worth a HUMAN LOOK, which is what WARN means in this file,
# and is emphatically not "this is really broken", which is what FAIL means and what
# exits the run non-zero. Listing it as required turned the 6-hourly schedule red over
# a member the app was designed to survive losing. Present and drawing nothing is the
# same WARN, asked of the app's geometry gate (DECORATIVE_GATES).
NJT_WATCHED_MEMBERS = ("shapes.txt",)

# THE APP'S OWN PUBLICATION GATES, one per static check (claude/static-rule-siblings,
# D6). Each is the function its loader runs on a download before promoting it and on
# its cache before serving it, so a publication one of these refuses is one a deploy's
# cold start would not serve: the system is off the map until upstream republishes.
# The check runs the gate over the bytes it fetched (_app_gate) and reports a refusal
# as FAIL in the gate's words. The monitor asks the app here rather than keeping its
# own copy of the rules, which is how the subway check used to pass publications the
# app refused outright; test_contract_monitor pins this map against the loaders' gates.
STATIC_GATES: dict[str, Callable[..., None]] = {
    "subway-static": static_data.validate_subway_archive,
    "railroad-static": railroad_static.validate_railroad_publication,
    "path-static": path_static.validate_path_publication,
    "ferry-static": ferry_static.validate_ferry_publication,
    "njt-static": njt_static.validate_njt_publication,
}

# THE APP'S DECORATIVE GATES (claude/static-rule-siblings, D3), the members a deploy
# serves without: each decides, on a cold start, whether the publication's lines (the
# subway's and NJ Transit's shapes.txt) or index (the railroads' stop_times.txt) come
# with it. A refusal here is a WARN in the gate's words, never a FAIL: the deploy would
# serve every station without that member, and upstream's republication is the fix.
# test_contract_monitor pins this map by hand, beside STATIC_GATES.
DECORATIVE_GATES: dict[str, Callable[[zipfile.ZipFile], None]] = {
    "subway-static": static_data.validate_subway_geometry,
    "railroad-static": railroad_static.validate_railroad_stop_times,
    "njt-static": njt_static.validate_njt_geometry,
}

# What reading a publication with the app's own parsers can raise, from the app
# (static_shared): the archive's classes and the other read errors. The checks caught
# three of them (BadZipFile, KeyError, UnicodeDecodeError), so a parse that raised
# zlib.error or csv.Error, which the gate above now refuses by name, ended the run
# before the check's FAIL was reported. ValueError and OverflowError are the monitor's
# own addition: it reads members from the fetched bytes (BytesIO), where a bit-rotted
# central-directory offset raises ValueError rather than the file's OSError(EINVAL), and
# a zip64 offset past 2**63 raises OverflowError (ValueError on a file); the review of
# claude/static-rule-siblings found both ending the run.
_UNREADABLE = (*static_shared.UNREADABLE_MEMBER, ValueError, OverflowError)

# stops.txt columns the monitor needs on every row: the four njt_static._parse_stops
# READS to build a marker (the id, the name the marker shows, and the two coordinates a
# row without which is dropped), plus stop_code, which the parser does not keep and the
# identity check keys on (since NJ Transit renumbered its stops between #425 on
# 2026-11-02 and #426 on 2026-11-03).
# Watched BY NAME because that is the only way to notice the loss early: a
# publication that drops stop_lat still parses cleanly and simply yields zero stops,
# which arrives here as the min-stops FAIL with no hint that a column went missing
# rather than the feed emptying, and one that drops stop_code arrives as the identity
# check's FAIL on both codes, with the same lack of a hint.
NJT_STOPS_PARSER_COLUMNS = ("stop_id", "stop_name", "stop_lat", "stop_lon")
NJT_STOPS_REQUIRED_COLUMNS = (*NJT_STOPS_PARSER_COLUMNS, "stop_code")

# The two OPTIONAL GTFS columns that DESCRIBE a parent/child station model, listed
# by name rather than accepted as "any new column": a third column appearing is
# still worth someone reading the spec for, and a blanket allowance would hide it.
#
# THEIR PRESENCE IN THE HEADER MEANS NOTHING, which is the whole diagnosis behind
# the standing WARN this replaced. GTFS makes both optional and lets a publisher
# declare them with an EMPTY value on every row, which is exactly how a flat feed
# spells "flat"; NJ Transit began doing that between runs #110 and #111
# (2026-08-07). A header test therefore cannot tell "the feed went hierarchical"
# from "the publisher widened its header", and it answered WARN to both for a
# month. The shape lives in the ROWS, so that is where _njt_stops_shape looks.
NJT_STOPS_HIERARCHY_COLUMNS = ("location_type", "parent_station")

# NJ Transit Rail's daily service window in ET, and the two REALTIME bands, all
# three DERIVED FROM THE PEAK PROBE. The working is at THE FRESHNESS BUDGET,
# DERIVED in backend/feeds/njt.py and is not repeated here; the one line worth
# carrying is the probe's own caveat, that "the overnight numbers are optimistic
# by roughly 2x". A band set from an overnight sample would be about half of what
# peak needs and would page every weekday morning.
#
# THE WINDOW WRAPS MIDNIGHT, unlike the ferry's, because NJ Transit Rail does. The
# last trains reach their terminals after 01:00 and the first leave before 05:30,
# so a simple start <= t <= end test would call the busiest end of the night
# "closed" and the quietest part of the morning "in service". Generous at both
# ends for the same reason the ferry window is: a schedule that shifts by twenty
# minutes must not move the monitor.
NJT_SERVICE_START = dt_time(5, 0)
NJT_SERVICE_END = dt_time(1, 30)

# Header lag: how far behind the feed's own content clock may fall.
#
#   observed at peak   9s to 23s, worst observed rather than a tail estimate
#   generation period  ~11.8s
#
#   < 120s   PASS. Ten generation periods and over 5x the worst observed lag.
#   120-600s WARN. The publisher has missed several generations. Worth a look, and
#            deliberately not a page: brief publisher hiccups recover alone.
#   > 600s   FAIL. Matches the house REALTIME_STALE_S for the MTA feeds, and means
#            the same thing here: this is not jitter, the upstream stopped.
#
# The GAP between the edges is the point, exactly as at PRODUCTION_FEED_STALE_S: a
# monitor whose red light is usually noise is worse than no monitor.
NJT_HEADER_LAG_WARN_S = 120.0
NJT_HEADER_LAG_FAIL_S = 600.0

# Trips in flight before the placement claim below is worth making. The peak probe
# counted 745; well under any real service level, so a quiet Sunday afternoon
# still clears it, while a feed that has emptied out does not get a ratio computed
# from three trips.
NJT_MIN_TRIPS_FOR_RATIO = 20

# THE WATCHED RATIO, and the assumption it watches (15b directive).
#
# WHAT IS ASSUMED. feeds.njt._place records one assumption the probes did not
# measure directly: that this feed RETAINS ALREADY-PASSED STOPS. Placement is
# built on it. A running train is expected to have a passed call behind it and a
# future call ahead, so it lands in the dwelling case or the interpolate-between
# case. If NJ Transit ever starts PRUNING passed stops the way the railroad feeds
# do, every running train instead arrives at the not-yet-departed branch, where
# MAX_FUTURE_FIRST_STOP_S (180s, three minutes) drops anything whose first listed
# call is further out than that. NJT stop spacing at rush is minutes to tens of
# minutes, so nearly every train would vanish from the map while its arrivals
# stayed on the boards.
#
# WHY THIS IS A MONITOR CHECK AND NOT A COMMENT. A detectable failure signature
# belongs to the monitor rather than to a future rider's confusion. The decoder
# comment says what breaks; this says it out loud, on a schedule, before anyone
# has to notice a thinning map.
#
# THE DERIVATION, and why there is no invented percentage in it. The denominator
# is not "all trips": whether this feed carries the whole service day or only what
# is in flight is not something either probe settled, so a ratio over all trips
# would have an unknown healthy value and could not be banded honestly. The
# denominator is instead trips whose calls STRADDLE now, one behind and one ahead,
# which is the feed's own statement that the train is running this minute. That
# makes both halves of the check derivable rather than guessed:
#
#   1. STRADDLING COUNT. Under the assumption, service hours with hundreds of
#      trips in the feed always produce some straddling trips. Under the broken
#      assumption there are NONE, because there are no passed calls to straddle
#      with. Zero straddling trips while the feed is full IS the signature, and it
#      needs no percentage at all.
#   2. PLACED OVER STRADDLING. A trip with a call behind and a call ahead lands in
#      _place case 1 or case 3 by construction, so the healthy value is 1.0, not
#      an estimate. The floor allows for the handful of trips whose straddling
#      pair is missing both times on one side (the probe found both times present
#      on 103 of 103 calls, so this is headroom rather than an expected loss).
#
# Both are WARN. This watches an ASSUMPTION, and the honest response to "the thing
# we assumed may have changed" is a human reading the feed, not a page.
NJT_PLACEMENT_FLOOR = 0.95

# NYC Ferry daily service window in ET (~06:00 first departures to ~22:30 last
# arrivals). Used so an empty realtime feed reads as FAIL-worthy only when boats
# should be running; overnight emptiness is the normal closed state. Intentionally
# generous at both ends so a schedule that starts a touch earlier or runs later
# does not trip the monitor.
FERRY_SERVICE_START = dt_time(6, 0)
FERRY_SERVICE_END = dt_time(22, 30)

# NYC Ferry has no production realtime decoder yet (phase 14b is not built), so
# the monitor names the two Connexionz GTFS-RT endpoints here. FOLLOWUP: when
# ferry realtime lands in feeds/, delete these and import the URLs and decode
# from there, the same way the other realtime checks already reuse feeds.
_FERRY_RT_BASE = "https://nycferry.connexionz.net/rtt/public/utility/gtfsrealtime.aspx"
FERRY_RT_URLS = {
    "alert": _FERRY_RT_BASE + "/alert",
    "tripupdate": _FERRY_RT_BASE + "/tripupdate",
}

# Connexionz (ferry) is a community-hosted feed like the PATH bridge, so the
# monitor identifies itself with the project's courteous User-Agent, exactly as
# the app does for PATH, instead of an anonymous default.
_COURTEOUS_UA = {"User-Agent": feeds.PATH_USER_AGENT}


# ---------------------------------------------------------------------------
# Shared realtime helpers
# ---------------------------------------------------------------------------


def _parse_feed(raw: bytes) -> gtfs_realtime_pb2.FeedMessage:
    """Parse GTFS-Realtime bytes into a FeedMessage. Raises DecodeError on a
    body that is not a valid protobuf (the caller turns that into a FAIL). This
    is the same parse the production decoders do internally; it is called here
    only to count raw feed entities and read the header, independent of whether
    the static tables resolve those entities."""
    feed = gtfs_realtime_pb2.FeedMessage()
    feed.ParseFromString(raw)
    return feed


# ---------------------------------------------------------------------------
# Realtime checks
# ---------------------------------------------------------------------------


class _FeedObs(NamedTuple):
    """One realtime feed's observation, fed to the pure evaluators below."""

    key: str
    ok: bool  # fetched 200 AND decoded without raising
    detail: str  # failure reason when not ok
    header_ts: float | None
    entity_count: int


def _evaluate_subway(obs: list[_FeedObs], now: float, stale_s: float) -> Result:
    """Pure banding for the subway feed group (kept separate from fetching so the
    boundary cases are unit-testable with synthetic observations).

    Bands:
      - Any feed that failed to fetch or decode is a FAIL (a line group is
        unreadable). Those feeds are excluded from the emptiness/staleness
        tallies below so a down feed is not also counted as merely empty.
      - Zero entities on EVERY live feed is a system-wide outage (FAIL); zero on
        SOME feeds is ordinary off-peak on a single line group (WARN).
      - Stale header on EVERY live feed is a systemic publish freeze (FAIL);
        stale on some is a single lagging group (WARN). A feed that omits its
        header timestamp is a lesser WARN (unusual but not an outage).
    """
    failed = [o for o in obs if not o.ok]
    live = [o for o in obs if o.ok]
    statuses: list[str] = []
    details: list[str] = []

    if failed:
        statuses.append(FAIL)
        details.append("down: " + ", ".join(f"{o.key} ({o.detail})" for o in failed))

    if live:
        empty = [o for o in live if o.entity_count == 0]
        if len(empty) == len(live):
            statuses.append(FAIL)
            details.append("every live feed carried zero entities")
        elif empty:
            statuses.append(WARN)
            details.append("no entities: " + ", ".join(o.key for o in empty))

        stale = [o for o in live if o.header_ts is not None and now - o.header_ts > stale_s]
        no_ts = [o for o in live if o.header_ts is None]
        if len(stale) == len(live):
            statuses.append(FAIL)
            details.append(f"every live feed header older than {int(stale_s)}s")
        elif stale:
            statuses.append(WARN)
            details.append("stale header: " + ", ".join(o.key for o in stale))
        if no_ts:
            statuses.append(WARN)
            details.append("no header timestamp: " + ", ".join(o.key for o in no_ts))

    if not statuses:
        return Result("subway-realtime", PASS, f"{len(live)} feeds fresh and carrying data")
    return Result("subway-realtime", _worst(statuses), "; ".join(details))


def check_subway_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    stops: dict[str, dict],
    *,
    feed_urls: dict[str, str] | None = None,
    stale_s: float = REALTIME_STALE_S,
) -> Result:
    """Every subway feed: reachable (200), decodable, header fresh, and carrying
    entities (banded by _evaluate_subway). Runs the production _decode_feed on
    each payload so schema drift the bare protobuf parse tolerates (a renamed
    field the decoder reads, a shape the walk assumes) still surfaces here."""
    return _subway_realtime(fetch, sleep, now, stops, feed_urls=feed_urls, stale_s=stale_s)[0]


def _subway_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    stops: dict[str, dict],
    *,
    feed_urls: dict[str, str] | None = None,
    stale_s: float = REALTIME_STALE_S,
) -> tuple[Result, dict[str, float | None]]:
    """check_subway_realtime's Result, plus the header each group that decoded carried.

    THE SECOND HALF IS FOR production:board-contributors (contract 6.2), which needs
    ground truth for "this contributor really is aged", and the only honest ground
    truth is the header the upstream itself published. ONE READ SERVES BOTH: fetching
    the eight groups a second time would double this monitor's load on MTA and, worse,
    let two reads taken seconds apart disagree about which group was aged. So the
    reading is kept here and run_all carries it across, which is the only place that
    hand-off is expressed. A group that failed to fetch or decode is absent, having no
    header to be dated by; one that decoded without a header timestamp maps to None.
    """
    feed_urls = feed_urls if feed_urls is not None else feeds.SUBWAY_FEED_URLS
    obs: list[_FeedObs] = []
    for key, url in feed_urls.items():
        res, detail = _fetch_retrying(fetch, url, sleep)
        if res is None:
            obs.append(_FeedObs(key, False, detail, None, 0))
            continue
        try:
            feed = _parse_feed(res.content)
            # Run the real decoder end to end. Its return is discarded: this call
            # exists to prove the production decode path does not raise on live
            # data. The entity count and header come from the bare parse above so
            # they do not depend on whether `stops` resolved anything.
            feeds._decode_feed(res.content, stops, key, now)
        except DecodeError as exc:
            obs.append(_FeedObs(key, False, f"undecodable ({_sanitize(exc)})", None, 0))
            continue
        except Exception as exc:  # noqa: BLE001 - decoder raising on live data is the break
            obs.append(_FeedObs(key, False, f"decoder raised ({_sanitize(exc)})", None, 0))
            continue
        obs.append(_FeedObs(key, True, "", feeds._header_timestamp(feed), len(feed.entity)))
    headers = {o.key: o.header_ts for o in obs if o.ok}
    return _evaluate_subway(obs, now, stale_s), headers


def check_railroad_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    stops_by_system: dict[str, dict],
    *,
    feed_urls: dict[str, str] | None = None,
    stale_s: float = REALTIME_STALE_S,
) -> Result:
    """The railroad-realtime line, _railroad_realtime's Result: what it checks and prints
    is said there."""
    return _railroad_realtime(
        fetch, sleep, now, stops_by_system, feed_urls=feed_urls, stale_s=stale_s
    )[0]


def _railroad_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    stops_by_system: dict[str, dict],
    *,
    feed_urls: dict[str, str] | None = None,
    stale_s: float = REALTIME_STALE_S,
) -> tuple[Result, dict[str, float | None]]:
    """Every railroad feed: reachable, decodable, and the placement/arrivals
    decode plus direction inference run without raising. NO entity floor: the
    railroads run thin overnight and a legitimately empty feed is normal.
    Freshness is judged only for systems whose header tracks publish time
    (RAILROAD_FRESHNESS_SYSTEMS, today LIRR); MNR stamps a lagging shared clock
    the app deliberately ignores, so flagging MNR on it would be a false alarm.

    _decode_railroad_feed exercises the direction-inference heuristic internally
    (the most fragile railroad path, since it reads live stop progressions), so
    calling it is enough to prove inference does not raise.

    THE CLOCK LINE, ON EVERY RUN. For each system whose header it judges, the line
    also prints the header's age beside the age of the newest clock the feed's own
    entities carry (a vehicle's timestamp or a trip update's, whichever is newest),
    whatever the status. It decides nothing: no WARN or FAIL reads it. It is there
    because the header alone cannot say whether a stale header means a stopped feed
    or a header that lags a feed whose entities are current, and that is the question
    the freshness contract's 2.1 erratum left open (runs 399 to 404 and 421 WARNed on
    LIRR's header with counts and no entity clocks in the log). With the line, every
    WARN answers it on its face, and so does every PASS. A clock the provider left
    unset (protobuf zero) is no clock, the idiom _header_timestamp uses.

    Both ages are taken against `now`, the run's one clock, read by main() before
    run_all starts and shared by every check, the header WARN above included. This check
    fetches after the static checks and the subway's, so both printed ages read short by
    the seconds the run took to get here (less than the whole job, which took 27 s and
    29 s in scheduled runs 434 and 435, setup included). They read short ALIKE, so the
    gap between them, which is what the line is for, is exact.

    THE SECOND HALF IS FOR THE ALARM'S VERDICT (upstream_only): the header of each system
    whose header the line judges, None when that system decoded with none, and nothing
    for a system that did not decode or whose header it does not judge. ONE READ SERVES
    BOTH, as the subway's headers do (_subway_realtime): when production:healthz names
    railroads past the app's cutoff, the header this line printed is what says whether
    the LIRR itself is publishing old content, and a second fetch could disagree with
    the line about it. run_all carries it across."""
    feed_urls = feed_urls if feed_urls is not None else feeds.RAILROAD_FEED_URLS
    statuses: list[str] = []
    details: list[str] = []
    clock_lines: list[str] = []
    headers: dict[str, float | None] = {}
    live = 0
    for system, url in feed_urls.items():
        res, detail = _fetch_retrying(fetch, url, sleep)
        if res is None:
            statuses.append(FAIL)
            details.append(f"{system} down ({detail})")
            continue
        stops = stops_by_system.get(system, {})
        try:
            feed = _parse_feed(res.content)
            feeds._decode_railroad_feed(res.content, system, stops, now)
        except DecodeError as exc:
            statuses.append(FAIL)
            details.append(f"{system} undecodable ({_sanitize(exc)})")
            continue
        except Exception as exc:  # noqa: BLE001 - decoder raising on live data is the break
            statuses.append(FAIL)
            details.append(f"{system} decoder raised ({_sanitize(exc)})")
            continue
        live += 1
        if system in feeds.RAILROAD_FRESHNESS_SYSTEMS:
            ts = feeds._header_timestamp(feed)
            headers[system] = ts
            if ts is None:
                statuses.append(WARN)
                details.append(f"{system} omitted its header timestamp")
            elif now - ts > stale_s:
                statuses.append(WARN)
                details.append(f"{system} header older than {int(stale_s)}s")
            clock_lines.append(
                f"{system} header {_clock_age(now, ts)}, "
                f"newest entity clock {_clock_age(now, _newest_entity_clock(feed))}"
            )
    if not statuses:
        summary = f"{live} feeds decoded, direction inference ran"
        return Result("railroad-realtime", PASS, "; ".join([summary, *clock_lines])), headers
    return Result(
        "railroad-realtime", _worst(statuses), "; ".join([*details, *clock_lines])
    ), headers


def _newest_entity_clock(feed) -> float | None:
    """The newest clock a realtime feed's own entities carry: a vehicle's timestamp or a
    trip update's, whichever is newest, or None when no entity carries one. Protobuf
    zero is unset, not the epoch."""
    stamps = [
        float(stamp)
        for entity in feed.entity
        for stamp in (
            entity.vehicle.timestamp if entity.HasField("vehicle") else 0,
            entity.trip_update.timestamp if entity.HasField("trip_update") else 0,
        )
        if stamp
    ]
    return max(stamps) if stamps else None


def _clock_age(now: float, clock: float | None) -> str:
    """A clock's age for the clock line, whole seconds, or "none" for no clock. A clock
    later than the run's `now` prints a negative age rather than being clamped, since
    the line exists to show what the provider sent. Negative does not by itself mean the
    provider's clock is ahead: `now` is the run's start (check_railroad_realtime), so a
    clock written after the run began and before this fetch reads negative too."""
    return "none" if clock is None else f"{int(now - clock)}s old"


def check_path_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    stops: dict[str, dict],
    *,
    url: str | None = None,
    stale_s: float = PATH_STALE_S,
    resolve_floor: float = PATH_RESOLVE_FLOOR,
) -> Result:
    """The PATH community bridge: reachable, decodable, fresh, TripUpdate-only in
    shape, and its stop ids resolving against the static parent table above the
    floor. Sent with the courteous User-Agent the app uses for the bridge.

    Note on retries: the bridge regenerates faster than the upstream refreshes,
    so identical content across polls is NORMAL for PATH; the monitor makes no
    content-changed staleness inference here (it retries only on failure, and
    freshness rides on the bridge write time, not on content changing)."""
    url = url if url is not None else feeds.PATH_RT_URL
    res, detail = _fetch_retrying(fetch, url, sleep, headers=_path_ua())
    if res is None:
        return Result("path-realtime", FAIL, f"bridge unreachable ({detail})")
    try:
        feed = _parse_feed(res.content)
        _, _, feed_ts, unresolved = feeds._decode_path_feed(res.content, stops, now)
    except DecodeError as exc:
        return Result("path-realtime", FAIL, f"undecodable ({_sanitize(exc)})")
    except Exception as exc:  # noqa: BLE001 - decoder raising on live data is the break
        return Result("path-realtime", FAIL, f"decoder raised ({_sanitize(exc)})")

    statuses: list[str] = []
    details: list[str] = []
    trip_updates = [e for e in feed.entity if e.HasField("trip_update")]

    if any(e.HasField("vehicle") for e in feed.entity):
        # The decoder assumes the bridge serves only trip updates. A vehicle
        # entity means the feed shape changed under it: notable, not an outage.
        statuses.append(WARN)
        details.append("feed now carries VehiclePositions (decoder assumes TripUpdate-only)")

    if feed_ts is None:
        statuses.append(WARN)
        details.append("feed omitted its header timestamp")
    elif now - feed_ts > stale_s:
        statuses.append(FAIL)
        details.append(f"bridge write time older than {int(stale_s)}s")

    if not trip_updates:
        # PATH runs ~20 hours and even the small hours carry a few trains, so an
        # entirely empty bridge feed is worth a look, but bands to WARN: one
        # empty snapshot should not page anyone.
        statuses.append(WARN)
        details.append("bridge feed carried no trip updates")
    elif not stops:
        # The static parent table did not load (its own static check reports the
        # reason). Stop resolution cannot be assessed without it, so do NOT emit
        # a 0%-resolved FAIL: that would misdirect an operator toward a realtime
        # id mismatch when the real cause is a monitor-side static-fetch blip.
        details.append("stop resolution not checked (static parent table unavailable)")
    else:
        # unresolved counts entities whose stop ids match no known parent station
        # (a static-vs-bridge id mismatch); a SKIPPED/NO_DATA stop at a known
        # station is not counted. So resolved is the share NOT id-mismatched.
        resolved = len(trip_updates) - unresolved
        rate = resolved / len(trip_updates)
        if rate < resolve_floor:
            statuses.append(FAIL)
            details.append(
                f"only {resolved}/{len(trip_updates)} entities resolved "
                f"({rate:.0%} < {resolve_floor:.0%})"
            )

    if not statuses:
        # A note with no status (resolution skipped because the static table was
        # unavailable) still belongs in the PASS line so the operator sees why.
        if details:
            return Result("path-realtime", PASS, "; ".join(details))
        return Result(
            "path-realtime", PASS, f"{len(trip_updates)} trains, stop ids resolved, fresh"
        )
    return Result("path-realtime", _worst(statuses), "; ".join(details))


def _in_ferry_service_hours(now: float, tz) -> bool:
    """True when `now` falls inside NYC Ferry's daily service window in ET. The
    window is closed-interval on both ends so the boundary minutes count as in
    service, and it is judged in the ferry's local timezone so it stays correct
    across DST without any offset math here."""
    local = datetime.fromtimestamp(now, tz).time()
    return FERRY_SERVICE_START <= local <= FERRY_SERVICE_END


def check_ferry_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    trips: dict[str, dict],
    *,
    urls: dict[str, str] | None = None,
    tz=None,
    join_floor: float = FERRY_JOIN_FLOOR,
) -> Result:
    """Both NYC Ferry realtime endpoints: reachable and decodable. The tripupdate
    entity floor and the trip->route join floor apply ONLY during service hours;
    outside them an empty feed is the normal closed state and passes with a note.

    The route join mirrors the 14a static contract: a realtime ferry trip carries
    an EMPTY route_id, so its route is recovered by joining trip_id through the
    static trips table. Deadheads carry an empty trip_id and are excluded from
    the join denominator."""
    urls = urls if urls is not None else FERRY_RT_URLS
    tz = tz if tz is not None else feeds.NYC_TZ
    in_service = _in_ferry_service_hours(now, tz)
    statuses: list[str] = []
    details: list[str] = []

    # Alert endpoint: decodable is all we require; ferry alerts are sporadic, so
    # empty is always fine and there is no floor.
    a_res, a_detail = _fetch_retrying(fetch, urls["alert"], sleep, headers=_ferry_ua())
    if a_res is None:
        statuses.append(FAIL)
        details.append(f"alert endpoint unreachable ({a_detail})")
    else:
        try:
            _parse_feed(a_res.content)
        except DecodeError as exc:
            statuses.append(FAIL)
            details.append(f"alert endpoint undecodable ({_sanitize(exc)})")

    # Tripupdate endpoint: the live vehicle feed.
    t_res, t_detail = _fetch_retrying(fetch, urls["tripupdate"], sleep, headers=_ferry_ua())
    if t_res is None:
        statuses.append(FAIL)
        details.append(f"tripupdate endpoint unreachable ({t_detail})")
    else:
        try:
            feed = _parse_feed(t_res.content)
        except DecodeError as exc:
            statuses.append(FAIL)
            details.append(f"tripupdate undecodable ({_sanitize(exc)})")
        else:
            trip_updates = [e for e in feed.entity if e.HasField("trip_update")]
            if not trip_updates:
                if in_service:
                    statuses.append(WARN)
                    details.append("no trip updates during service hours")
                # Outside service hours an empty feed is the normal closed state;
                # the "(closed)" summary already conveys it, so no note is added.
            elif in_service:
                joinable = [e for e in trip_updates if e.trip_update.trip.trip_id]
                if not trips:
                    # The static trips table did not load (its own static check
                    # reports why). The route join cannot be assessed without it,
                    # so do NOT emit a 0%-joined FAIL that would misattribute a
                    # monitor-side static-fetch blip to a realtime namespace break.
                    details.append("route join not checked (static trips table unavailable)")
                elif not joinable:
                    # Trip updates are present but NONE carry a trip_id, so the
                    # route join (the only way to color a ferry trip, whose
                    # realtime route_id is empty) is impossible for every one of
                    # them. Surface it rather than passing silently: this is the
                    # namespace drift the join floor exists to catch. WARN, not
                    # FAIL, to stay non-flapping if a rare all-deadhead lull
                    # (every trip carrying an empty trip id) ever occurs.
                    statuses.append(WARN)
                    details.append(f"{len(trip_updates)} trip updates but none carry a trip_id")
                else:
                    resolved = sum(
                        1
                        for e in joinable
                        if (trips.get(e.trip_update.trip.trip_id) or {}).get("route_id")
                    )
                    rate = resolved / len(joinable)
                    if rate < join_floor:
                        statuses.append(FAIL)
                        details.append(
                            f"only {resolved}/{len(joinable)} trips joined to a route "
                            f"({rate:.0%} < {join_floor:.0%})"
                        )

    if not statuses:
        note = "in service" if in_service else "closed"
        base = f"endpoints decodable ({note})"
        # Surface any status-less note (e.g. the join skipped because the static
        # trips table was unavailable) alongside the healthy summary.
        detail = base + ("; " + "; ".join(details) if details else "")
        return Result("ferry-realtime", PASS, detail)
    return Result("ferry-realtime", _worst(statuses), "; ".join(details))


def check_alerts_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    *,
    feed_urls: dict[str, str] | None = None,
) -> Result:
    """Every KEYLESS service-alerts feed: reachable and decodable by the production
    _decode_alerts. NO entity floor: zero active alerts is a valid, common, and
    good steady state, so emptiness is never a fault here.

    "EMPTINESS" MEANS A VALID FEED WITH NO ENTITIES, never a zero-byte body. The
    served-empty exemption 2026-09-07 added is NJ Transit's alerts feed alone
    (feeds.njt_alerts_served_empty keys on the system for exactly this reason), so a
    keyless feed answering 200 with nothing in it is still the C3 failure it has
    always been, and one of the tests below pins that.

    NJ TRANSIT'S ALERT FEED IS NOT CHECKED HERE, and its absence is structural
    rather than an oversight. That feed is a POST carrying a token, so a GET at it
    returns nothing decodable and this check would report a permanent FAIL against
    a feed it never spoke to. It is checked by check_njt_realtime, which holds the
    run's one minted token; feeds.KEYLESS_ALERT_FEEDS is the seam, and the tests
    below pin njt out of this set and into the full one so the split stays
    deliberate."""
    feed_urls = feed_urls if feed_urls is not None else feeds.KEYLESS_ALERT_FEEDS
    statuses: list[str] = []
    details: list[str] = []
    for key, url in feed_urls.items():
        res, detail = _fetch_retrying(fetch, url, sleep)
        if res is None:
            statuses.append(FAIL)
            details.append(f"{key} down ({detail})")
            continue
        try:
            feeds._decode_alerts(res.content, key, now)
        except DecodeError as exc:
            statuses.append(FAIL)
            details.append(f"{key} undecodable ({_sanitize(exc)})")
        except Exception as exc:  # noqa: BLE001 - decoder raising on live data is the break
            statuses.append(FAIL)
            details.append(f"{key} decoder raised ({_sanitize(exc)})")
    if not statuses:
        return Result("alerts-realtime", PASS, f"{len(feed_urls)} alert feeds decodable")
    return Result("alerts-realtime", _worst(statuses), "; ".join(details))


def _in_njt_service_hours(now: float, tz) -> bool:
    """True when `now` falls inside NJ Transit Rail's daily service window in ET.

    THE WINDOW WRAPS MIDNIGHT (05:00 to 01:30), so this cannot be the ferry's
    simple start <= t <= end test: that would call 00:30, when the last trains are
    still running, "closed", and it would call 04:00, when nothing is moving,
    "in service". Judged in local time so it stays correct across DST with no
    offset arithmetic here.
    """
    local = datetime.fromtimestamp(now, tz).time()
    return local >= NJT_SERVICE_START or local <= NJT_SERVICE_END


def _njt_straddling_trips(feed, now: float, stops: dict[str, dict]) -> set[str]:
    """Trip ids the feed itself says are running RIGHT NOW: one call behind `now`,
    one ahead.

    READ STRAIGHT OFF THE WIRE, never through the decoder, and that is the whole
    point of the check this feeds. Computing the denominator with the code whose
    output is the numerator would make a decoder that placed nothing look like a
    feed with nothing running in it, which is the exact failure being watched for.

    CANCELED trips are excluded, because they are not running and the decoder is
    right to drop them; counting them would put a permanent gap between numerator
    and denominator that has nothing to do with the assumption.
    """
    straddling: set[str] = set()
    for entity in feed.entity:
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        if tu.trip.schedule_relationship in feeds._DROP_TRIP_RELATIONSHIPS:
            continue
        behind = ahead = False
        for stu in tu.stop_time_update:
            # THE SAME TWO DROP RULES THE DECODER APPLIES, both of them, because a
            # ratio whose numerator and denominator filter differently reports a
            # gap that is its own arithmetic rather than a change in the feed.
            # feeds.njt._ordered_calls drops a call for EITHER reason:
            #
            #   * an unknown stop_id. njt_static drops a stops.txt row whose
            #     coordinates will not parse, so a live feed can name a stop the
            #     static table does not have.
            #   * any relationship in _DROP_STOP_RELATIONSHIPS, which is SKIPPED
            #     AND NO_DATA. Checking SKIPPED alone left NO_DATA counted here and
            #     dropped there, and this producer already ships 238
            #     relationship-with-times calls a peak poll, so a NO_DATA carrying
            #     times is exactly its habit.
            #
            # Either mismatch pushes placed/straddling below the floor and reports
            # "the feed stopped retaining passed stops" when nothing of the kind
            # happened. NJT_PLACEMENT_FLOOR's derivation claims the healthy value
            # is 1.0 by construction, and that claim is only true if both sides
            # filter identically.
            if not stu.stop_id or stu.stop_id not in stops:
                continue
            if stu.schedule_relationship in feeds._DROP_STOP_RELATIONSHIPS:
                continue
            for when in (stu.arrival, stu.departure):
                if not when.time:
                    continue
                behind = behind or when.time <= now
                ahead = ahead or when.time > now
        if behind and ahead and tu.trip.trip_id:
            straddling.add(tu.trip.trip_id)
    return straddling


# How many of the decoder's entity.id/trip_short_name pairs njt-realtime's cross-check
# WARN names before the rest are only counted. The two overnight runs that printed the
# WARN (434 and 441) counted 7 and 1, and a drift that starts across the whole feed would
# count hundreds: five pairs are enough to see which side moved, and a bounded line keeps
# the job summary's one row from growing with the feed.
_MAX_NAMED_MISMATCHES = 5

# How many characters of one id the WARN prints. NJ Transit's train numbers are four
# digits and its trip ids one to four, so this truncates nothing real, and it keeps a
# hostile or broken id from making one pair as long as the feed.
_MAX_ID_CHARS = 24


def _markdown_literal(text: str) -> str:
    """One upstream string, made inert for the job summary, which renders markdown.

    Every ASCII punctuation character is backslash-escaped (CommonMark lets any of them
    be), so an id carrying `*`, `_`, `[`, `<` or a bare domain renders as its own
    characters and never as emphasis, a link or HTML. The pipe is the one exception,
    because format_summary_table escapes it for every detail and a second escape would
    print the backslash. A character that is not printable (a newline, a control
    character, a line separator) is written as its escape sequence, so one id cannot end
    the table row or format_lines' one line. Truncated past _MAX_ID_CHARS, marked."""
    out = []
    for ch in text[:_MAX_ID_CHARS]:
        if ch in string.punctuation and ch != "|":
            out.append("\\" + ch)
        elif ch.isprintable():
            out.append(ch)
        else:
            out.append(ch.encode("unicode_escape").decode("ascii"))
    return "".join(out) + ("..." if len(text) > _MAX_ID_CHARS else "")


def _mismatch_pairs(mismatches: list[njt_feed.IdentityWarning]) -> tuple[list[str], int]:
    """The number mismatches' named pairs, `entity.id/trip_short_name on trip trip_id`, at
    most _MAX_NAMED_MISMATCHES of them in the decoder's order, and how many were left
    unnamed past that cap."""
    named = [
        f"{_markdown_literal(m.entity_id)}/{_markdown_literal(m.short_name)} "
        f"on trip {_markdown_literal(m.trip_id)}"
        for m in mismatches[:_MAX_NAMED_MISMATCHES]
    ]
    return named, len(mismatches) - len(named)


def _identity_clauses(report: njt_feed.IdentityReport) -> list[str]:
    """What one decode found wrong with its trains' identities, one clause per KIND that
    has any, and none when there are none.

    EACH KIND IS ITS OWN CLAUSE UNDER ITS OWN WORDS. They were one count under the number
    mismatch's words, and runs 452 and 455 printed "3" and "1 entity.id/trip_short_name
    mismatches" for warnings that were none of them a mismatch, which sent a reader
    looking for a schedule drift that was not there."""
    clauses = []
    mismatches = report.of_kind(njt_feed.NUMBER_MISMATCH)
    if mismatches:
        # THE PAIRS EXPLAIN IT. A count alone says something moved and not which side, so
        # up to five pairs are named, each through _markdown_literal, the rest counted.
        named, unnamed = _mismatch_pairs(mismatches)
        parts = named + ([f"{unnamed} more not named"] if unnamed else [])
        clauses.append(
            f"{len(mismatches)} entity.id/trip_short_name mismatches of {report.checked} checked "
            "(probe: 0 of 745): " + ", ".join(parts)
        )
    if report.joined >= NJT_MIN_TRIPS_FOR_RATIO and not njt_feed.mostly_checked(
        report.joined, report.checked
    ):
        # A publication that dropped its train numbers, or a feed that dropped its ids, would
        # join everything and contradict nothing, which reads as agreement to every count
        # above.
        clauses.append(
            f"only {report.checked} of {report.joined} joined trips carry a number on both sides "
            "to check"
        )
    nameless = len(report.of_kind(njt_feed.NO_IDENTITY))
    if nameless:
        clauses.append(f"{nameless} trip updates with neither a trip_id nor an entity.id")
    repeated = len(report.of_kind(njt_feed.REPEATED_IDENTITY))
    if repeated:
        clauses.append(f"{repeated} trip updates repeating an earlier one's identity")
    return clauses


def check_njt_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    parsed: dict | None,
    username: str | None,
    password: str | None,
    *,
    token: _NjtToken | None = None,
    token_url: str | None = None,
    tu_url: str | None = None,
    alerts_url: str | None = None,
    tz=None,
) -> Result:
    """NJ Transit realtime: TripUpdates and alerts, both POSTed behind the run's
    one token, both decoded by the production code.

    WARN-SKIPPED WITH NO CREDENTIALS, exactly like check_njt_static and
    check_bus_realtime: the monitor cannot reach a credentialed feed without
    credentials, and that is a configuration choice rather than an outage. Every
    fork and pull request context takes this path, which is precisely where a live
    NJ Transit POST must not happen.

    IT SHARES THE STATIC CHECK'S TOKEN. run_all builds one _NjtToken and hands it
    to both, so a run with three RailData consumers still costs one mint. The
    tests assert that arithmetic through run_all rather than trusting the wiring.

    THE ALERTS FEED IS CHECKED HERE rather than in check_alerts_realtime, and the
    split is structural: that check's fetcher GETs, and this endpoint answers only
    a POST carrying a token. feeds.KEYLESS_ALERT_FEEDS is the seam, and both sides
    of the split are asserted so it cannot decay into a gap.

    WHAT IT ASSERTS, in order of what a failure would mean:

      1. BOTH FEEDS REACHABLE AND STRICTLY PARSEABLE, through feeds.parse_feed and
         the production decoders. A pass means the real code path works against
         today's bytes, not that a protobuf arrived. THE ONE EXEMPTION is the
         alerts feed's zero-byte 200, which since 2026-09-07 is known to be how
         this endpoint says "no active rail alerts" (feeds.njt_alerts_served_empty).
         It passes AND SAYS SO in the summary, so a quiet night and a healthy busy
         night do not produce the same line. One byte of garbage still fails.
      2. HEADER LAG inside the bands derived at NJT_HEADER_LAG_WARN_S from the
         PEAK probe (never the overnight one).
      3. TRIPS PRESENT during service hours. Empty overnight is the correct
         answer, and the probe's own 13-byte valid feed is why an empty feed is
         never a fault outside those hours.
      4. THE WATCHED PLACEMENT RATIO, which is the 15b directive: the derivation
         and the assumption it guards are at NJT_PLACEMENT_FLOOR above.
      5. THE TRAINS' IDENTITIES AGAINST THE SCHEDULE JUST DOWNLOADED, by kind
         (_identity_clauses).
    """
    return _njt_realtime(
        fetch,
        sleep,
        now,
        parsed,
        username,
        password,
        token=token,
        token_url=token_url,
        tu_url=tu_url,
        alerts_url=alerts_url,
        tz=tz,
    )[0]


def _njt_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    parsed: dict | None,
    username: str | None,
    password: str | None,
    *,
    token: _NjtToken | None = None,
    token_url: str | None = None,
    tu_url: str | None = None,
    alerts_url: str | None = None,
    tz=None,
) -> tuple[Result, njt_feed.IdentityReport | None, njt_feed.WitnessCounts | None, str | None]:
    """check_njt_realtime's Result, plus what the decode found about its trains'
    identities, or None when this run decoded no feed against a schedule, and what the two
    witnesses (feeds.njt.read_witnesses) read off the same body against the stops a
    generation of the same parse serves (_njt_served_stops), None wherever the first is and
    wherever the witnesses could not read it; and, where they could not, the type of what
    they raised, which this line WARNs on.

    THE SECOND TO FOURTH ARE FOR production:njt-schedule, whose question ("is production's
    schedule behind, or is NJ Transit disagreeing with itself?") only a decode against a
    schedule downloaded this minute can answer. ONE READ SERVES ALL THREE, as the subway
    headers do (_subway_realtime), so production's check costs no request and no mint;
    run_all carries it across, which is the only place that hand-off is expressed.
    """
    creds = _njt_credentials(username, password)
    if creds is None:
        return (
            Result(
                "njt-realtime",
                WARN,
                f"skipped ({njt_auth.USERNAME_VAR}/{njt_auth.PASSWORD_VAR} not set)",
            ),
            None,
            None,
            None,
        )
    username, password = creds
    tz = tz if tz is not None else feeds.NYC_TZ
    mint_url = token_url if token_url is not None else njt_auth.NJT_TOKEN_URL
    trip_url = tu_url if tu_url is not None else njt_feed.NJT_TU_URL
    alert_url = alerts_url if alerts_url is not None else njt_feed.NJT_ALERTS_URL

    minter = token if token is not None else _NjtToken(fetch, mint_url, username, password)
    minted_token, mint_detail = minter.get()
    if minted_token is None:
        return Result("njt-realtime", FAIL, mint_detail), None, None, None
    form = {"token": minted_token}

    statuses: list[str] = []
    details: list[str] = []
    in_service = _in_njt_service_hours(now, tz)

    # -- the alerts feed, the simpler of the two ---------------------------
    alerts_res, alerts_detail = _fetch_retrying(fetch, alert_url, sleep, files=form)
    if alerts_res is None:
        statuses.append(FAIL)
        details.append(f"alerts down ({alerts_detail})")
    elif feeds.njt_alerts_served_empty(feeds.NJT_ALERT_SYSTEM, alerts_res.content):
        # THE ZERO-BYTE 200 IS A SERVED STATE HERE FOR THE SAME REASON IT IS ONE IN
        # THE APP (see feeds.njt_alerts_served_empty for the 2026-09-07 evidence and
        # the ambiguity the rule accepts). It is asked BEFORE the decode rather than
        # relying on the decode's own arm, because a silent PASS would be the wrong
        # answer: this check's whole job is to say what today's bytes were, and a
        # quiet night and an undecodable feed must not produce the same summary
        # line. NOTED, not WARNed: an empty rail-alerts feed is the ordinary state
        # most of the time, and a monitor that flags the ordinary state gets muted.
        details.append(f"alerts {feeds.NJT_ALERTS_SERVED_EMPTY_DETAIL}")
    else:
        try:
            feeds._decode_alerts(alerts_res.content, feeds.NJT_ALERT_SYSTEM, now)
        except Exception as exc:  # noqa: BLE001 - the decoder raising on live data IS the break
            statuses.append(FAIL)
            details.append(f"alerts undecodable ({_sanitize(exc)})")
    # NO ENTITY FLOOR ON ALERTS, matching check_alerts_realtime: zero active
    # alerts is a valid, common and good steady state.

    # -- trip updates ------------------------------------------------------
    tu_res, tu_detail = _fetch_retrying(fetch, trip_url, sleep, files=form)
    if tu_res is None:
        statuses.append(FAIL)
        details.append(f"trip updates down ({tu_detail})")
        return Result("njt-realtime", _worst(statuses), "; ".join(details)), None, None, None
    try:
        feed = feeds.parse_feed(tu_res.content)
    except Exception as exc:  # noqa: BLE001 - a strict-parse failure is the break
        statuses.append(FAIL)
        details.append(f"trip updates undecodable ({_sanitize(exc)})")
        return Result("njt-realtime", _worst(statuses), "; ".join(details)), None, None, None

    header_ts = feeds._header_timestamp(feed)
    if header_ts is None:
        statuses.append(WARN)
        details.append("trip updates carry no header timestamp, so freshness cannot be judged")
    else:
        lag = now - header_ts
        if lag > NJT_HEADER_LAG_FAIL_S:
            statuses.append(FAIL)
            details.append(f"header {int(lag)}s behind (> {int(NJT_HEADER_LAG_FAIL_S)}s)")
        elif lag > NJT_HEADER_LAG_WARN_S:
            statuses.append(WARN)
            details.append(f"header {int(lag)}s behind (> {int(NJT_HEADER_LAG_WARN_S)}s)")

    trips_table = (parsed or {}).get("trips") or {}
    stops_table = (parsed or {}).get("stops") or {}
    entities = sum(1 for e in feed.entity if e.HasField("trip_update"))
    if not entities:
        if in_service:
            statuses.append(WARN)
            details.append("no trip updates during service hours")
        # Outside service hours an empty feed is the normal closed state and the
        # probe recorded exactly that as a 13-byte valid body. The "(closed)"
        # summary already conveys it, so no note is added.
        return _njt_rt_result(statuses, details, in_service, entities), None, None, None

    if not stops_table or not trips_table:
        # The static check failed and its own result says why. The placement claim
        # cannot be assessed without those tables, and emitting a 0%-placed WARN
        # here would misattribute a monitor-side archive blip to the realtime feed.
        details.append("placement not checked (static NJ Transit tables unavailable)")
        return _njt_rt_result(statuses, details, in_service, entities), None, None, None

    trains, _arrivals, _ts, identity = njt_feed.decode_njt_trip_updates(
        tu_res.content, stops_table, trips_table, now
    )
    # THE TWO WITNESSES OVER THE SAME BODY AND THE SAME SCHEDULE, for production:njt-schedule
    # to set beside production's (Claude's pass on PR #165, item 2). They read nothing this
    # line judges, so whatever they raise is caught: a fault in the run's own read is nothing
    # to set beside production's counts, and never a crash that would cost the run its other
    # lines, as the app keeps a witness fault off a rider (pollers._read_witnesses).
    #
    # AGAINST THE SERVED STOPS, NOT THE PARSE'S EVERY ROW (the second review round's F1).
    # Production's witnesses read its generation's `stops`, which are only the stops a
    # scheduled trip calls at (njt_static.served_stops), so a call at a row the publication
    # lists and schedules no trip to, an event station such as Meadowlands (81), is absent to
    # production. Read against the parse, the same call was present here, and on the SAME
    # publication production read past and this run under: a FAIL saying the refresh did not
    # take where no refresh could change anything. Read against the same table, a difference
    # between the two is the
    # publications' and never the filter's. The decode above keeps the parse's stops: the
    # counts that line reads from it (joined, checked, number_mismatches) are the trip
    # table's and its train numbers', which no stop changes.
    #
    # A FAULT IS KEPT BY ITS TYPE AND SHOWN (the second review round's F12): the type and never
    # the text, as the app publishes its own (pollers._witness_fault), on this line as a WARN
    # and in production:njt-schedule's reason, so a run that cannot read its own witnesses
    # says so rather than reading as one production was never past.
    witness: njt_feed.WitnessCounts | None
    witness_fault: str | None = None
    try:
        served = _njt_served_stops(parsed or {})
        witness = njt_feed.read_witnesses(tu_res.content, served, trips_table)
    except Exception as exc:  # noqa: BLE001 - see above: the run's own witness read never stops a run
        witness, witness_fault = None, type(exc).__name__
        statuses.append(WARN)
        details.append(
            f"this run's own witness read failed ({witness_fault}), so production:njt-schedule "
            "has nothing to set beside production's witnesses"
        )
    # WARN rather than FAIL, and the reason is which schedule this decode read. It is the
    # one this run just downloaded, so a number mismatch here is NJ Transit's realtime feed
    # disagreeing with its own schedule endpoint (run 445, 2026-11-10: 41, and the next
    # run's download agreed), which is upstream's to settle and nothing a deploy can.
    #
    # THIS COMMENT USED TO SAY NOTHING IS SERVED WRONG WHEN IT DRIFTS, AND THAT WAS FALSE.
    # It is true of this process, which serves nobody. A deployment holding a schedule NJ
    # Transit has replaced, production from 2026-11-12 to 2026-11-22, served another
    # train's destination and number on every joined row read on the 22nd, with this check
    # green, because its own schedule was always new. production:njt-schedule reads the
    # deployment's count now.
    clauses = _identity_clauses(identity)
    if clauses:
        statuses.append(WARN)
        details += clauses

    straddling = _njt_straddling_trips(feed, now, stops_table)
    if entities >= NJT_MIN_TRIPS_FOR_RATIO and in_service:
        if not straddling:
            # THE ASSUMPTION'S SIGNATURE, and the reason this check exists. No trip
            # in a busy feed has a call behind it and a call ahead of it, which is
            # what "NJ Transit stopped retaining passed stops" looks like from
            # here. Placement would collapse next (see NJT_PLACEMENT_FLOOR).
            statuses.append(WARN)
            details.append(
                f"{entities} trips and NONE straddle now: the feed may have stopped "
                "retaining passed stops, which feeds.njt._place assumes it does"
            )
        else:
            placed = {t["trip_id"] for t in trains} & straddling
            rate = len(placed) / len(straddling)
            if rate < NJT_PLACEMENT_FLOOR:
                statuses.append(WARN)
                details.append(
                    f"only {len(placed)}/{len(straddling)} running trips placed "
                    f"({rate:.0%} < {NJT_PLACEMENT_FLOOR:.0%})"
                )
    return _njt_rt_result(statuses, details, in_service, entities), identity, witness, witness_fault


def _njt_rt_result(
    statuses: list[str], details: list[str], in_service: bool, entities: int
) -> Result:
    """The njt-realtime summary line, shared by every return above so a healthy run
    and a noted-but-healthy run read the same way."""
    if not statuses:
        note = "in service" if in_service else "closed"
        base = f"{entities} trip updates, both feeds decodable ({note})"
        return Result("njt-realtime", PASS, base + ("; " + "; ".join(details) if details else ""))
    return Result("njt-realtime", _worst(statuses), "; ".join(details))


def check_bus_realtime(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    api_key: str | None,
    *,
    url: str | None = None,
    stale_s: float = REALTIME_STALE_S,
) -> Result:
    """The MTA bus VehiclePositions feed, which needs a key. WARN-skipped when no
    key is available (the monitor cannot reach the feed without one, and that is
    a config choice, not an outage). The key rides as a query param through the
    injected fetcher and any error detail is sanitized, so the key-bearing URL
    never prints.

    NOTE: fetch_vehicle_positions decodes inline (no exposed bytes-level bus
    decoder), so this check does a minimal protobuf parse and a vehicle-entity
    count rather than the full _in_nyc/route decode. FOLLOWUP: extract a
    _decode_vehicles(raw) from feeds.buses so the monitor can exercise the whole
    bus decode the way it does the other systems."""
    if not api_key:
        return Result("bus-realtime", WARN, "skipped (MTA_BUS_API_KEY not set)")
    url = url if url is not None else feeds.VEHICLE_POSITIONS_URL
    res, detail = _fetch_retrying(fetch, url, sleep, params={"key": api_key})
    if res is None:
        return Result("bus-realtime", FAIL, f"feed unreachable ({detail})")
    try:
        feed = _parse_feed(res.content)
    except DecodeError as exc:
        return Result("bus-realtime", FAIL, f"undecodable ({_sanitize(exc)})")
    vehicles = sum(1 for e in feed.entity if e.HasField("vehicle"))
    ts = feeds._header_timestamp(feed)
    statuses: list[str] = []
    details: list[str] = []
    if vehicles == 0:
        # NYC buses run overnight, so an empty vehicle feed is unusual, but it
        # bands to WARN: depot lulls and holiday schedules can thin it, and a
        # flapping FAIL on a best-effort keyed check would get muted.
        statuses.append(WARN)
        details.append("no vehicles in feed")
    if ts is not None and now - ts > stale_s:
        statuses.append(WARN)
        details.append(f"header older than {int(stale_s)}s")
    if not statuses:
        return Result("bus-realtime", PASS, f"{vehicles} vehicles, fresh")
    return Result("bus-realtime", _worst(statuses), "; ".join(details))


# Small indirections so a test can point the courteous UA without reaching into
# feeds, and so the intent (community host) reads clearly at each call site.
def _path_ua() -> dict[str, str]:
    return dict(_COURTEOUS_UA)


def _ferry_ua() -> dict[str, str]:
    return dict(_COURTEOUS_UA)


# ---------------------------------------------------------------------------
# Static checks
# ---------------------------------------------------------------------------


def _parse_zip_bytes(parse_zip: Callable[[Path], dict], raw: bytes, filename: str) -> dict:
    """Run a production _parse_zip(path) parser over fetched bytes by writing them
    to a temp file first (those parsers take a filesystem path). Reused for PATH
    and ferry, whose _parse_zip functions return the whole parsed feed."""
    with tempfile.TemporaryDirectory() as td:
        zpath = Path(td) / filename
        zpath.write_bytes(raw)
        return parse_zip(zpath)


def _parse_subway_bytes(raw: bytes) -> dict:
    """Parse subway stops/stations/route-shapes from fetched zip bytes by reusing
    static_data's parsers, handed the temp copy the gate below reads too. WHY not
    fork the parse: reimplementing its stops.txt / shapes.txt parse is exactly the
    divergence this monitor exists to catch.
    load_subway_stations / load_subway_route_shapes swallow their own errors and
    return empty, so stops (which raises on a bad zip) is the parse-validity
    signal.

    "geometry" is the app's own route-lines gate over the same bytes: None when it
    passes, else its reason. That gate, not the loader's output, decides whether a cold
    start promotes this publication with its lines degraded (static_shared.staged_fetch),
    and the loader keeps one-point polylines that draw nothing, so asking it instead
    would pass a publication the app degrades (the A02 branch's review)."""
    with tempfile.TemporaryDirectory() as td:
        zpath = Path(td) / "gtfs_subway.zip"
        zpath.write_bytes(raw)
        stops = static_data._parse_stops(zpath)
        stations = static_data.load_subway_stations(zpath)
        shapes = static_data.load_subway_route_shapes(zpath)
        try:
            static_shared.validate_archive(zpath, DECORATIVE_GATES["subway-static"])
            geometry = None
        except static_shared.StaticValidationError as exc:
            geometry = str(exc)
    return {"stops": stops, "stations": stations, "shapes": shapes, "geometry": geometry}


def _app_gate(raw: bytes, filename: str, gate: Callable[[zipfile.ZipFile], None]) -> str | None:
    """The app's publication gate over fetched bytes, through the app's own boundary
    (static_shared.validate_archive, which turns every way of failing to read into the
    one refusal type): None when it passes, else the refusal in the gate's words."""
    with tempfile.TemporaryDirectory() as td:
        zpath = Path(td) / filename
        zpath.write_bytes(raw)
        try:
            static_shared.validate_archive(zpath, gate)
        except static_shared.StaticValidationError as exc:
            return _sanitize(exc)
    return None


def _refused(refusal: str, system: str, prefix: str = "") -> str:
    """The detail for a publication the app's gate refuses (STATIC_GATES says why FAIL)."""
    return (
        f"{prefix}the app refuses this publication, so a deploy now would serve no "
        f"{system} ({refusal})"
    )


def _unparseable(exc: BaseException, refusal: str | None, system: str, prefix: str = "") -> str:
    detail = f"{prefix}unparseable ({_sanitize(exc)})"
    return detail if refusal is None else f"{detail}; {_refused(refusal, system)}"


# ---------------------------------------------------------------------------
# What each static line downloaded (the static refresh design's Step 0)
# ---------------------------------------------------------------------------
#
# WHY EVERY STATIC LINE SAYS WHAT IT DOWNLOADED. Three facts about NJ Transit's archive
# had never been measured, and the design's Step 1 (docs/design/static-refresh.md 6.1)
# builds on all of them: whether two downloads of one publication are byte-identical
# (its Q17), whether getGTFS sends an ETag or a Last-Modified (the app drops the
# response's headers), and how big the archive and its members are now. Every run
# already downloads every archive, NJ Transit's on the run's one token, so printing what
# it got costs no mint and no request. The four public lines print the same, which the
# design's Step 5 compares with what production holds.

# How much of one publisher's string a line prints. An ETag is a quoted hash and a
# Last-Modified an HTTP date, both far shorter; a broken or hostile one must not flood the
# run log's line or the job summary's row. The push never carries it (push_file_body).
_PUBLISHER_TEXT_CHARS = 128

# THE CHARACTERS EACH KIND OF PUBLISHER TEXT KEEPS: the ones its own grammar uses, a subset
# of printable ASCII, so the pipe, the backtick and every line break are never among them.
# An ETag is a quoted token and has no space; a Last-Modified is an HTTP date and has no
# "="; a member name is a file path and has neither. So none can write " key=" or "; ",
# the line's own separators, and forge a field or a clause beside the real ones (the
# adversarial round's F12), and none carries the brackets, parentheses, angle brackets or
# asterisks that would make a link, an image, HTML or emphasis of it in the job summary,
# which renders markdown (its F13). Every value the first field read printed (2026-12-06,
# all four public archives) is made of these.
_ETAG_CHARS = frozenset(string.ascii_letters + string.digits + '"/:.+=_-')
_DATE_CHARS = frozenset(string.ascii_letters + string.digits + " ,:-")
_NAME_CHARS = frozenset(string.ascii_letters + string.digits + "._/-")


def _publisher_text(value: str, keep: frozenset[str]) -> str:
    """One string a publisher wrote (a header's value, a member's name), safe to print:
    every character outside `keep` replaced by "?", and at most _PUBLISHER_TEXT_CHARS
    characters, the last three "..." when it was cut.

    WHY THE BRIEF'S THREE FIRST. A line break would end format_lines' one line and the job
    summary's table row; a pipe would split the row's cells wherever the summary's escape
    is not applied (the run log is not markdown); a backtick opens a code span that
    swallows the rest of the row. What else `keep` leaves out is said at _ETAG_CHARS.
    Replaced rather than escaped, because this text is read, never reconstructed."""
    clean = "".join(ch if ch in keep else "?" for ch in value)
    if len(clean) <= _PUBLISHER_TEXT_CHARS:
        return clean
    return clean[: _PUBLISHER_TEXT_CHARS - 3] + "..."


def _header(headers: Mapping[str, str], name: str, keep: frozenset[str]) -> str:
    """Header `name` as _publisher_text prints it, matched without regard to case as HTTP
    names are; "none" when the response carried none. httpx's Headers already match that
    way and a plain dict does not, and the fetcher's seam takes either."""
    wanted = name.lower()
    for key, value in headers.items():
        if key.lower() == wanted:
            return _publisher_text(value, keep)
    return "none"


_NO_CONTENT = "unreadable (zipfile cannot open these bytes)"


def archive_identity(raw: bytes, headers: Mapping[str, str]) -> str:
    """What one archive download was, as a line prints it: `sha256` of the bytes as
    received, `content` (archive_content_digest), `bytes`, `etag` and `last_modified` as
    the response carried them ("none" when it carried none), and `trailing`, the bytes
    after the archive's end (archive_trailing_bytes).

    OF THE BYTES THE FETCHER RETURNED, never of a temp copy or a re-read, because a hash of
    a copy proves only the copy (the design's 6.0, mutation 5). Bytes zipfile cannot open
    still have a sha256 and a size, which is what such a download is; for them the line
    says there is no content and no end to count from."""
    content = archive_content_digest(raw)
    trailing = archive_trailing_bytes(raw)
    return (
        f"sha256={hashlib.sha256(raw).hexdigest()} "
        f"content={content if content is not None else _NO_CONTENT} "
        f"bytes={len(raw)} "
        f"etag={_header(headers, 'ETag', _ETAG_CHARS)} "
        f"last_modified={_header(headers, 'Last-Modified', _DATE_CHARS)} "
        f"trailing={trailing if trailing is not None else 'unreadable'}"
    )


def _untaken(archive: str, refusal: str | None) -> tuple[str, ...]:
    """Result.untaken for one archive this run did download: the archive where the app's
    gate refused it (`refusal`, _app_gate's), and nothing where it did not, whatever else
    the line reports. A download that failed is its own return in each check."""
    return (archive,) if refusal is not None else ()


def _identity_of(downloaded: list[str]) -> str:
    """Result.identity for a static line: what it downloaded, its clauses in order, ""
    when no download returned bytes."""
    return "; ".join(downloaded)


def printed_detail(r: Result) -> str:
    """A line's detail as the run log and the job summary print it: its reasons, then what
    it downloaded, ALWAYS LAST, so a reader meets a FAIL's reason before any hash."""
    return f"{r.detail}; {r.identity}" if r.identity else r.detail


# How many members njt-static names. NJ Transit's archive carries seven; a broken or hostile
# one can carry tens of thousands (the A09 witness promoted 70,005), and one line must not
# grow with it.
_MAX_NAMED_MEMBERS = 20

# The tables whose data rows njt-static counts: the three a schedule's size is told in
# (its trips, their calls and its service days), and the three a refresh compares a
# candidate by (the design's Step 1).
NJT_COUNTED_MEMBERS = ("trips.txt", "stop_times.txt", "calendar_dates.txt")


def _data_rows(zf: zipfile.ZipFile, name: str) -> str:
    """How many data rows `name` holds, read exactly as njt_static reads a member
    (csv.DictReader over the member as UTF-8 with an optional byte-order mark), so the
    count is the rows the app's parsers iterate: the header and blank rows are not counted.
    "absent" when the archive lacks it, "unreadable" when reading it raises."""
    if name not in zf.namelist():
        return "absent"
    try:
        with zf.open(name) as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
            return str(sum(1 for _row in reader))
    except Exception:  # noqa: BLE001 - a count printed as evidence must never end the run
        # BROADER THAN _UNREADABLE ON PURPOSE. This runs before the line's own parse, which
        # judges the member and names its error; a read this one did not foresee must leave
        # that verdict to it, not escape run_all and take every other line down with it.
        return "unreadable"


def _njt_downloaded(raw: bytes, headers: Mapping[str, str]) -> list[str]:
    """What njt-static prints of its download, in order: the archive's identity, each
    member's uncompressed size from the central directory (sorted by name, at most
    _MAX_NAMED_MEMBERS), and the data rows of NJT_COUNTED_MEMBERS. Only the identity when
    zipfile cannot open the bytes, since it already says so."""
    clauses = [f"archive {archive_identity(raw, headers)}"]
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:  # noqa: BLE001 - as archive_content_digest: the bytes are in memory
        return clauses
    with zf:
        entries = sorted(zf.infolist(), key=lambda info: info.filename)
        named = [
            f"{_publisher_text(info.filename, _NAME_CHARS)}={info.file_size}"
            for info in entries[:_MAX_NAMED_MEMBERS]
        ]
        more = len(entries) - len(named)
        sizes = " ".join(named) if named else "none"
        clauses.append(f"members {sizes}" + (f" and {more} more" if more else ""))
        rows = " ".join(f"{name}={_data_rows(zf, name)}" for name in NJT_COUNTED_MEMBERS)
        clauses.append(f"rows {rows}")
    return clauses


# Static feeds we have explicitly, individually acknowledged as expired-but-live:
# the upstream publisher has not republished, its last-published file is genuinely
# past its feed_end_date, yet the schedule/topology it ships is still correct and
# no code change on our side can fix the date. For such a feed a past feed_end_date
# downgrades from FAIL to WARN, so the monitor still SHOWS the condition on every
# run (it is not silenced) but stops crying wolf with a red FAIL nothing can clear.
#
# Keyed on (feed key, the EXACT expired end date) on purpose: the acknowledgment is
# pinned to the specific stale file. When the upstream finally republishes, its new
# feed_end_date will not be in this map, so it FAILs again and forces a fresh human
# look. Remove an entry once its feed republishes. Each value is a dated reason.
#
# This is a hand-maintained allowlist, not a policy knob. FOLLOWUP: if it ever grows
# past two or three entries, that is the signal the FAIL policy itself needs
# rethinking (a general staleness grace, a different cadence), not another entry.
ACKNOWLEDGED_EXPIRED_FEEDS: dict[tuple[str, str], str] = {
    ("path", "20260601"): (
        "2026-07-12: Trillium has not republished the PATH GTFS since May 2025;"
        " the path-realtime stop-id join resolved live stop ids against this"
        " topology at 100% on that date and FAILs below its resolve floor on any"
        " poll that carries trains, which remains the real guard"
    ),
}


def _feed_end_date_status(
    key: str, zf: zipfile.ZipFile, members: set[str], now: float, tz
) -> tuple[str, str] | None:
    """(status, detail) from feed_info.txt's feed_end_date, or None when the zip
    ships no feed_info/feed_end_date (the check is 'where provided'). An end date
    already past means the published schedule has expired (FAIL, or WARN when this
    feed+date pair is in ACKNOWLEDGED_EXPIRED_FEEDS); one within FEED_END_WARN_DAYS
    is about to (WARN). The date is treated as valid through the END of that day (a
    one-day grace) so the last service day is not flagged. `key` is the feed's short
    identifier (e.g. "path") used only to look up an acknowledgment.

    No production module parses feed_info today, so this small reader is
    monitor-local; it does not fork any existing parser. FOLLOWUP: promote it to
    a shared helper if a phase ever needs feed_info in the app."""
    if "feed_info.txt" not in members:
        return None
    with zf.open("feed_info.txt") as raw:
        reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
        row = next(reader, None)
    if not row:
        return None
    end = (row.get("feed_end_date") or "").strip()
    if not end:
        return None
    try:
        end_day = datetime(int(end[:4]), int(end[4:6]), int(end[6:8]), tzinfo=tz)
        # Valid through the END of that day (a one-day grace) so the last service
        # day is not flagged. A far-future "never expires" sentinel (e.g.
        # 99991231) pushes end_day + one day past datetime.max, and .timestamp()
        # on an extreme year can also overflow; either way the feed is
        # unambiguously not expiring soon, so treat it as healthy (no line)
        # rather than let the OverflowError propagate and abort the whole run.
        end_ts = (end_day + timedelta(days=1)).timestamp()
    except (ValueError, IndexError, OverflowError, OSError):
        return None  # malformed or beyond-range date is not this check's to police
    if end_ts < now:
        ack = ACKNOWLEDGED_EXPIRED_FEEDS.get((key, end))
        if ack is not None:
            # Explicitly acknowledged expired-but-live feed: still surfaced, but as
            # WARN not FAIL. The acknowledgment is pinned to this exact end date, so
            # a future republish that expires is a different (key, date) pair and
            # FAILs normally.
            return (WARN, f"feed_end_date {end} is in the past (acknowledged: {ack})")
        return (FAIL, f"feed_end_date {end} is in the past")
    if end_ts - now < FEED_END_WARN_DAYS * 86400:
        return (WARN, f"feed_end_date {end} is within {FEED_END_WARN_DAYS} days")
    return (PASS, f"feed_end_date {end}")


def _apply_end_status(
    statuses: list[str], details: list[str], end_status: tuple[str, str] | None, prefix: str = ""
) -> None:
    """Fold an end-date result into a check's accumulators, surfacing only WARN or
    FAIL (a comfortably-future end date needs no line)."""
    if end_status is None or end_status[0] == PASS:
        return
    statuses.append(end_status[0])
    details.append(prefix + end_status[1])


def check_subway_static(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    *,
    url: str | None = None,
    tz=None,
) -> tuple[Result, dict | None]:
    """Subway static zip: reachable, a valid zip, required members present, accepted
    by the app's own always-gate (STATIC_GATES), parseable by the production parsers,
    and a generous stop-count floor. Returns the parsed tables so the subway realtime
    check can decode against real stops."""
    url = url if url is not None else static_data.SUBWAY_GTFS_URL
    tz = tz if tz is not None else feeds.NYC_TZ
    res, detail = _fetch_retrying(fetch, url, sleep)
    if res is None:
        unreachable = f"unreachable ({detail})"
        return Result("subway-static", FAIL, unreachable, untaken=("subway",)), None
    # FROM THE BYTES RETURNED, before any temp copy of them is written (archive_identity).
    downloaded = [f"archive {archive_identity(res.content, res.headers)}"]
    refusal = _app_gate(res.content, "gtfs_subway.zip", STATIC_GATES["subway-static"])
    try:
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            members = set(zf.namelist())
            end_status = _feed_end_date_status("subway", zf, members, now, tz)
        parsed = _parse_subway_bytes(res.content)
    except _UNREADABLE as exc:
        unparseable = _unparseable(exc, refusal, "subway")
        return Result(
            "subway-static",
            FAIL,
            unparseable,
            _identity_of(downloaded),
            _untaken("subway", refusal),
        ), None
    statuses: list[str] = []
    details: list[str] = []
    _check_members(statuses, details, members, SUBWAY_REQUIRED_MEMBERS)
    _check_members(statuses, details, members, SUBWAY_WATCHED_MEMBERS, status=WARN)
    # THE ALWAYS-GATE (STATIC_GATES): an undecodable byte in trips.txt, tables that do
    # not join, a header-only transfers.txt. Until claude/static-rule-siblings this check
    # parsed stops and checked members only, so it passed publications the app refuses.
    if refusal is not None:
        statuses.append(FAIL)
        details.append(_refused(refusal, "subway"))
    # PRESENT AND DRAWING NOTHING, the case presence cannot see (SUBWAY_WATCHED_MEMBERS
    # says why a WARN): a header-only shapes.txt, shape ids that drifted from the route
    # pattern, one point per shape, or bytes nothing can read. Asked of the app's own
    # route-lines gate (_parse_subway_bytes), the one that decides whether a deploy
    # draws this publication's lines.
    if "shapes.txt" in members and parsed["geometry"] is not None:
        statuses.append(WARN)
        details.append(
            "shapes.txt draws no route lines (a deploy now would serve every station "
            f"without them: {_sanitize(parsed['geometry'])})"
        )
    stops = parsed["stops"]
    if len(stops) < SUBWAY_STATIC_MIN_STOPS:
        statuses.append(FAIL)
        details.append(f"only {len(stops)} stops (< {SUBWAY_STATIC_MIN_STOPS})")
    _apply_end_status(statuses, details, end_status)
    if not statuses:
        passed = f"{len(stops)} stops parsed"
        return Result("subway-static", PASS, passed, _identity_of(downloaded)), parsed
    return Result(
        "subway-static",
        _worst(statuses),
        "; ".join(details),
        _identity_of(downloaded),
        _untaken("subway", refusal),
    ), parsed


def check_railroad_static(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    *,
    urls: dict[str, str] | None = None,
    tz=None,
) -> tuple[Result, dict]:
    """Both railroad static zips (LIRR, MNR): reachable, valid, required members
    present, accepted by the app's publication gate (STATIC_GATES), parseable by
    railroad_static._parse_stops, and a generous stop floor each. Returns
    {system: stops} for the railroad realtime check."""
    urls = urls if urls is not None else railroad_static.RAILROAD_STATIC_URLS
    tz = tz if tz is not None else feeds.NYC_TZ
    parsed: dict[str, dict] = {}
    statuses: list[str] = []
    details: list[str] = []
    # ONE ARCHIVE PER SYSTEM, so one identity each, named for its system and taken from
    # that system's own download: the line's reasons for both systems come first, then
    # these, in the order the systems were fetched. Whether each was taken (Result.untaken)
    # is one answer per system too: the LIRR's download failing says nothing of Metro-North's.
    downloaded: list[str] = []
    untaken: list[str] = []
    for system, url in urls.items():
        res, detail = _fetch_retrying(fetch, url, sleep)
        if res is None:
            statuses.append(FAIL)
            details.append(f"{system} unreachable ({detail})")
            untaken.append(f"railroad_{system}")
            continue
        downloaded.append(f"{system} archive {archive_identity(res.content, res.headers)}")
        refusal = _app_gate(
            res.content, f"gtfs_{system.lower()}.zip", STATIC_GATES["railroad-static"]
        )
        untaken += _untaken(f"railroad_{system}", refusal)
        try:
            with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
                members = set(zf.namelist())
                stops = railroad_static._parse_stops(zf)
                # Per-system key (lirr/mnr) so the two railroad feeds can be
                # acknowledged independently if one ever needs it; neither is today.
                end_status = _feed_end_date_status(system.lower(), zf, members, now, tz)
        except _UNREADABLE as exc:
            statuses.append(FAIL)
            details.append(_unparseable(exc, refusal, system, prefix=f"{system} "))
            continue
        parsed[system] = stops
        _check_members(statuses, details, members, RAILROAD_REQUIRED_MEMBERS, prefix=f"{system} ")
        _check_members(
            statuses, details, members, RAILROAD_WATCHED_MEMBERS, prefix=f"{system} ", status=WARN
        )
        if refusal is not None:
            statuses.append(FAIL)
            details.append(_refused(refusal, system, prefix=f"{system} "))
        # PRESENT AND INDEXING NOTHING, asked of the app's own index gate (DECORATIVE_GATES).
        if "stop_times.txt" in members:
            index = _app_gate(
                res.content, f"gtfs_{system.lower()}.zip", DECORATIVE_GATES["railroad-static"]
            )
            if index is not None:
                statuses.append(WARN)
                details.append(
                    f"{system} stop_times.txt builds no routes-per-station index (a deploy now "
                    f"would serve {system} without it: {index})"
                )
        if len(stops) < RAILROAD_STATIC_MIN_STOPS:
            statuses.append(FAIL)
            details.append(f"{system} only {len(stops)} stops (< {RAILROAD_STATIC_MIN_STOPS})")
        _apply_end_status(statuses, details, end_status, prefix=f"{system} ")
    if not statuses:
        counts = ", ".join(f"{s} {len(st)}" for s, st in parsed.items())
        passed = f"stops within bands ({counts})"
        return Result("railroad-static", PASS, passed, _identity_of(downloaded)), parsed
    failed = "; ".join(details)
    return Result(
        "railroad-static", _worst(statuses), failed, _identity_of(downloaded), tuple(untaken)
    ), parsed


def check_path_static(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    *,
    url: str | None = None,
    tz=None,
) -> tuple[Result, dict | None]:
    """PATH static zip: reachable, valid, required members present (including
    stop_times.txt), accepted by the app's publication gate (STATIC_GATES), parseable
    by path_static._parse_zip, parent count above the floor, and the identity spot
    check (station 26733 exists and is named Newark). Returns the parsed tables for the
    PATH realtime check."""
    url = url if url is not None else path_static.PATH_STATIC_URL
    tz = tz if tz is not None else feeds.NYC_TZ
    res, detail = _fetch_retrying(fetch, url, sleep)
    if res is None:
        unreachable = f"unreachable ({detail})"
        return Result("path-static", FAIL, unreachable, untaken=("path",)), None
    # FROM THE BYTES RETURNED, before any temp copy of them is written (archive_identity).
    downloaded = [f"archive {archive_identity(res.content, res.headers)}"]
    refusal = _app_gate(res.content, "gtfs_path.zip", STATIC_GATES["path-static"])
    try:
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            members = set(zf.namelist())
            # The "path" key can resolve an ACKNOWLEDGED_EXPIRED_FEEDS entry that
            # downgrades an expired PATH feed_end_date to WARN. That acknowledgment is
            # only honest because check_path_realtime independently verifies, on every
            # poll that carries trains, that live PATH stop ids still resolve against
            # this static topology above the resolve floor. If that realtime check is
            # ever removed or weakened, this acknowledgment must go with it: the WARN
            # would no longer have a real guard behind it.
            end_status = _feed_end_date_status("path", zf, members, now, tz)
        parsed = _parse_zip_bytes(path_static._parse_zip, res.content, "gtfs_path.zip")
    except _UNREADABLE as exc:
        unparseable = _unparseable(exc, refusal, "PATH")
        return Result(
            "path-static",
            FAIL,
            unparseable,
            _identity_of(downloaded),
            _untaken("path", refusal),
        ), None
    statuses: list[str] = []
    details: list[str] = []
    _check_members(statuses, details, members, PATH_REQUIRED_MEMBERS)
    if refusal is not None:
        statuses.append(FAIL)
        details.append(_refused(refusal, "PATH"))
    stops = parsed.get("stops") or {}
    if len(stops) < PATH_STATIC_MIN_PARENTS:
        statuses.append(FAIL)
        details.append(f"only {len(stops)} parent stations (< {PATH_STATIC_MIN_PARENTS})")
    newark = stops.get("26733")
    if newark is None:
        statuses.append(FAIL)
        details.append("identity stop 26733 missing")
    elif "Newark" not in (newark.get("name") or ""):
        statuses.append(FAIL)
        details.append(f"stop 26733 name is {newark.get('name')!r}, expected Newark")
    _apply_end_status(statuses, details, end_status)
    if not statuses:
        passed = f"{len(stops)} parents, 26733=Newark"
        return Result("path-static", PASS, passed, _identity_of(downloaded)), parsed
    return Result(
        "path-static",
        _worst(statuses),
        "; ".join(details),
        _identity_of(downloaded),
        _untaken("path", refusal),
    ), parsed


def check_ferry_static(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    *,
    url: str | None = None,
    tz=None,
) -> tuple[Result, dict | None]:
    """NYC Ferry static zip: reachable, valid, required members present (including
    stop_times.txt), accepted by the app's publication gate (STATIC_GATES), parseable
    by ferry_static._parse_zip, route and stop counts above their floors, and the
    identity spot check (route ER exists). Fetched with the courteous UA (Connexionz
    is a community host). Returns the parsed tables so the ferry realtime check can
    join trips to routes."""
    url = url if url is not None else ferry_static.FERRY_STATIC_URL
    tz = tz if tz is not None else feeds.NYC_TZ
    res, detail = _fetch_retrying(fetch, url, sleep, headers=_ferry_ua())
    if res is None:
        unreachable = f"unreachable ({detail})"
        return Result("ferry-static", FAIL, unreachable, untaken=("ferry",)), None
    # FROM THE BYTES RETURNED, before any temp copy of them is written (archive_identity),
    # and from the RESPONSE's headers, never the courteous ones this request sent.
    downloaded = [f"archive {archive_identity(res.content, res.headers)}"]
    refusal = _app_gate(res.content, "gtfs_ferry.zip", STATIC_GATES["ferry-static"])
    try:
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            members = set(zf.namelist())
            end_status = _feed_end_date_status("ferry", zf, members, now, tz)
        parsed = _parse_zip_bytes(ferry_static._parse_zip, res.content, "gtfs_ferry.zip")
    except _UNREADABLE as exc:
        unparseable = _unparseable(exc, refusal, "NYC Ferry")
        return Result(
            "ferry-static",
            FAIL,
            unparseable,
            _identity_of(downloaded),
            _untaken("ferry", refusal),
        ), None
    statuses: list[str] = []
    details: list[str] = []
    _check_members(statuses, details, members, FERRY_REQUIRED_MEMBERS)
    if refusal is not None:
        statuses.append(FAIL)
        details.append(_refused(refusal, "NYC Ferry"))
    routes = parsed.get("routes") or {}
    stops = parsed.get("stops") or {}
    if len(routes) < FERRY_STATIC_MIN_ROUTES:
        statuses.append(FAIL)
        details.append(f"only {len(routes)} routes (< {FERRY_STATIC_MIN_ROUTES})")
    if len(stops) < FERRY_STATIC_MIN_STOPS:
        statuses.append(FAIL)
        details.append(f"only {len(stops)} stops (< {FERRY_STATIC_MIN_STOPS})")
    if "ER" not in routes:
        statuses.append(FAIL)
        details.append("identity route ER (East River) missing")
    _apply_end_status(statuses, details, end_status)
    if not statuses:
        passed = f"{len(routes)} routes, {len(stops)} stops, ER"
        return Result("ferry-static", PASS, passed, _identity_of(downloaded)), parsed
    return Result(
        "ferry-static",
        _worst(statuses),
        "; ".join(details),
        _identity_of(downloaded),
        _untaken("ferry", refusal),
    ), parsed


def _njt_service_status(latest: str | None, now: float, tz) -> tuple[str, str]:
    """(status, detail) for how far NJ Transit's published service still reaches.

    THE BAND THIS FEED NEEDS AND NO OTHER ONE DOES. Every other static source here
    answers "has this publication expired" from feed_info.txt's feed_end_date, and
    NJ Transit ships no feed_info.txt at all. Its 8,697-row calendar_dates table IS
    the schedule (there is no calendar.txt either), so the last ADDED service day is
    the only end date that exists.

    FAIL when the feed leads today by NOTHING, WARN inside NJT_SERVICE_WARN_DAYS,
    otherwise PASS. That is deliberately the same shape as _feed_end_date_status'
    bands so the two staleness stories read alike, and deliberately a DIFFERENT
    reader because they read different tables.

    The split with the app is the point: njt_static's validator draws the hard line
    (it refuses to promote a publication whose service has entirely expired, so the
    last good archive keeps serving), and this bands the APPROACH, so a human sees
    the edge coming a month out rather than the morning it lands.
    """
    if latest is None:
        return (FAIL, "calendar_dates.txt schedules no service days")
    today = datetime.fromtimestamp(now, tz)
    try:
        last_day = datetime(int(latest[:4]), int(latest[4:6]), int(latest[6:8]), tzinfo=tz)
    except (ValueError, IndexError, OverflowError, OSError):
        # The parser already dropped anything that is not eight digits, so this is
        # a value like 20261332: shaped right, not a date. Not this check's to
        # police, and not something to abort the whole run over.
        return (WARN, f"last service date {latest} is not a valid date")
    lead_days = (last_day.date() - today.date()).days
    if lead_days < 0:
        return (FAIL, f"service ended {latest}, {-lead_days} days ago")
    if lead_days < NJT_SERVICE_WARN_DAYS:
        return (WARN, f"service ends {latest}, in {lead_days} days")
    return (PASS, f"service through {latest}")


class _NjtToken:
    """THE RUN'S SINGLE NJ TRANSIT TOKEN, minted on first use and shared after.

    THE MONITOR'S ANSWER TO njt_auth.TokenCache, and deliberately a much smaller
    one: this process is single-threaded and lives for one run, so there is no
    lock, no age ceiling, and no re-mint. Only the property that matters here is
    kept, and by 15b there are three consumers of it (the static archive, the
    realtime trip updates, and the realtime alerts).

    ONE MINT PER RUN, AND THE ARITHMETIC IS TIGHT ENOUGH TO CARE. NJ Transit
    issues ten tokens per account per Eastern day (observed 2026-09-02; the whole
    budget is at njt_auth.DAILY_MINT_LIMIT), every attempt counts whether or not it
    yields a token, and tokens are product-scoped so we cannot read our own counter.
    This job spends 4 of the 10 at its 6-hourly cadence and production spends 2 more
    from its own twelve-hour MAX_TOKEN_AGE_S ceiling, which is 6 committed on a
    quiet day. Three checks that each minted would make this job's line 12 on its
    own and
    take NJ Transit dark IN PRODUCTION, because the monitor and the deployment share
    one account.

    A FAILED MINT IS REMEMBERED, NOT RETRIED. Every consumer after the first gets
    the same failure detail rather than a second doomed POST at the same endpoint,
    which is the shape a rate limit punishes hardest. `get` therefore returns
    (token, detail) with exactly one of them set.
    """

    def __init__(self, fetch: Fetcher, url: str, username: str, password: str) -> None:
        self._fetch = fetch
        self._url = url
        self._username = username
        self._password = password
        self._done = False
        self._token: str | None = None
        self._detail = ""

    def get(self) -> tuple[str | None, str]:
        if not self._done:
            self._done = True
            self._token, self._detail = self._mint()
        return self._token, self._detail

    def _mint(self) -> tuple[str | None, str]:
        # Deliberately not through _fetch_retrying: that helper retries once on a
        # non-200, which for getToken would mean two mints against a cap we cannot
        # measure. A single miss here is worth a FAIL a human reads.
        try:
            minted = self._fetch(
                self._url, files={"username": self._username, "password": self._password}
            )
        except Exception as exc:  # noqa: BLE001 - any transport failure is a miss
            return None, f"mint failed (transport: {_sanitize(exc)})"
        if minted.status != 200:
            # THE DAILY CAP FIRST, through the app's own sniff. The refusal is an
            # HTTP 500, so without this it reports as "mint failed (HTTP 500)",
            # which is what a dead getToken endpoint also says, and a run at 06:17
            # would send somebody looking for an NJ Transit outage when the answer
            # is that the account's ten mints are gone until Eastern midnight. The
            # detail is njt_auth's constant, never the body, so the F3 rule below
            # holds on this arm too: a constant matched against a known phrase is
            # not a quote.
            #
            # IMPORTED RATHER THAN MIRRORED, unlike PRODUCTION_HEALTH_CODES just
            # above, and the two rules do not conflict. A mirrored constant is what
            # this monitor DEMANDS of a deployment that may be running a different
            # revision. This is a fact about the UPSTREAM, which both sides read
            # from the same wire on the same day, and reimplementing it would be
            # the "reuse, never reimplement" rule broken in the file that states it.
            if njt_auth.is_mint_quota_error(minted.status, minted.content):
                return None, f"mint failed ({njt_auth.MINT_QUOTA_MESSAGE})"
            # STATUS ONLY, NEVER THE BODY (Audit 4, F3). The body used to be quoted
            # because it is the only place NJ Transit says why, and for every data
            # endpoint that reasoning holds. Not for getToken: its body may be the
            # token itself, whatever the status, and this detail is written to the
            # job summary and the Actions log. A 3xx lands here too, because the
            # fetcher's POST arm never follows a redirect (F2).
            return None, f"mint failed (HTTP {minted.status})"
        try:
            return njt_auth.extract_token(minted.content), ""
        except njt_auth.NjtAuthError as exc:
            return None, f"mint failed ({_sanitize(exc)})"


def _njt_credentials(username: str | None, password: str | None):
    """The monitor's idea of "configured", taken from the app rather than re-derived.

    THROUGH njt_auth.credentials, NEVER a bare truthiness test on the two strings.
    Reuse, never reimplement, is this file's second guiding principle, and here it
    is load-bearing rather than tidy: the app treats the placeholders .env.example
    ships as ABSENT, and a re-derived `if not username or not password` reads
    "your-njt-username" as configured. That sends a doomed mint to the live
    getToken endpoint on every run, out of the ten the account gets for the day,
    and reports the rejection as an NJ Transit outage instead of the WARN-skip the
    operator was promised. Whitespace-only values behave the same way, and GitHub
    renders an unavailable secret as an EMPTY STRING rather than leaving it unset,
    so this is also the path every fork and pull request context takes.
    """
    return njt_auth.credentials(
        {njt_auth.USERNAME_VAR: username or "", njt_auth.PASSWORD_VAR: password or ""}
    )


# The explicit yes a dispatch or a run by hand needs before it may mint. The workflow maps
# its `njt_mint` dispatch input here (`${{ inputs.njt_mint }}`, "true" when ticked); a run
# by hand sets it in the shell. Only the exact string "true" is a yes.
NJT_MINT_VAR = "MONITOR_NJT_MINT"

# An attempt number as GitHub writes it: ASCII digits only. int() alone would also take
# " 2", "+2", "1_0" and non-ASCII digits, none of which GitHub sets.
_ATTEMPT_RE = re.compile(r"[0-9]+")


def njt_mint_permitted(env: Mapping[str, str]) -> tuple[bool, str]:
    """Whether this run may spend an NJ Transit mint, and why, from the run's env alone.

    THE README'S BUDGET RULES, MADE CODE. On the Eastern day 2026-11-08 the account
    reached nine of its ten mints (njt_auth.DAILY_MINT_LIMIT, shared with production)
    because run 439 was dispatched and then re-run twice, and run 438 was re-run once.
    Every one of those runs minted exactly as a scheduled run does. So the monitor mints
    on its schedule, or on an explicit yes, and never on a re-run.

    IT READS THREE VARIABLES. GITHUB_EVENT_NAME and GITHUB_RUN_ATTEMPT are default
    variables GitHub sets in every step and a workflow cannot overwrite;
    NJT_MINT_VAR is the explicit yes. In order:

      - GITHUB_RUN_ATTEMPT, when present, must be a positive integer, and any attempt
        above 1 is refused whatever the event or the yes. A re-run keeps the original
        run's event (run 438's attempt 2 reads `schedule`), so without this arm a
        re-run of a scheduled run would mint; a second read is a new dispatch, never
        a re-run.
      - no GITHUB_EVENT_NAME at all is a run by hand: permitted only on the yes.
      - an event without an attempt number is refused: GitHub always sets both.
      - `schedule`, attempt 1: permitted. This is the budget's four a day.
      - `workflow_dispatch`, attempt 1: permitted only on the yes.
      - anything else is refused.

    A RE-RUN THEREFORE NEVER RE-CHECKS NJ TRANSIT. Its two lines WARN-skip and main()
    exits 0 on WARNs, so a run that went red only on NJ Transit reads green on its re-run,
    while the first attempt's FAIL and its notification stand. Reading NJ Transit again is
    a dispatch with njt_mint ticked, as the README's Config list for the monitor says.

    NOTHING FROM THE ENV IS ECHOED but the attempt number, which is digits by the
    pattern above: the reason is written to the job summary, which renders markdown.
    """
    attempt_raw = env.get("GITHUB_RUN_ATTEMPT")
    event = env.get("GITHUB_EVENT_NAME")
    said_yes = env.get(NJT_MINT_VAR) == "true"
    if attempt_raw is not None:
        try:
            attempt = int(attempt_raw) if _ATTEMPT_RE.fullmatch(attempt_raw) else 0
        except ValueError:  # more digits than int() will read
            attempt = 0
        if attempt < 1:
            return False, "GITHUB_RUN_ATTEMPT is not a positive integer"
        if attempt > 1:
            return False, f"attempt {attempt} is a re-run, and a re-run never mints"
    if event is None:
        if said_yes:
            return True, f"a run by hand with {NJT_MINT_VAR}=true"
        return False, f"a run by hand mints only with {NJT_MINT_VAR}=true"
    if attempt_raw is None:
        return False, "GITHUB_RUN_ATTEMPT is not a positive integer"
    if event == "schedule":
        return True, "a scheduled run, its first attempt"
    if event == "workflow_dispatch":
        if said_yes:
            return True, "a dispatch with njt_mint ticked"
        return False, "a dispatch mints only with njt_mint ticked"
    return False, (
        "only a scheduled run, a dispatch with njt_mint ticked, or a run by hand with "
        f"{NJT_MINT_VAR}=true mints"
    )


def _njt_mint_refused(name: str, reason: str) -> Result:
    """The WARN-skip both NJ Transit checks report when the rule refuses this run.

    A WARN, as the skip without credentials is: a run that was not allowed to spend a
    mint has checked nothing, which is never a PASS, and it was a choice rather than an
    outage, which is never a FAIL. The detail names the reason and the budget, so whoever
    reads a skipped line knows what a second read costs before asking for one."""
    return Result(
        name,
        WARN,
        f"skipped ({reason}; each mint is one of the account's {njt_auth.DAILY_MINT_LIMIT} "
        "a day, shared with production)",
    )


def check_njt_static(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    username: str | None,
    password: str | None,
    *,
    token: _NjtToken | None = None,
    token_url: str | None = None,
    url: str | None = None,
    tz=None,
) -> tuple[Result, dict | None]:
    """NJ Transit's static GTFS, behind the credentialed RailData API.

    WARN-SKIPPED WITH NO CREDENTIALS, exactly like check_bus_realtime with no bus
    key: the monitor cannot reach a credentialed feed without credentials, and that
    is a configuration choice rather than an outage. Full coverage in CI needs
    NJT_USERNAME and NJT_PASSWORD added as Actions secrets, which is a repo-owner
    decision and is flagged in the 15a handoff rather than assumed here.

    ONE MINT PER RUN, and it is not an optimization. NJ Transit issues ten tokens
    per account per Eastern day (observed 2026-09-02, njt_auth.DAILY_MINT_LIMIT),
    this job and production share the account, and 6 of the 10 are already committed
    on a quiet day. Since 15b the mint lives in _NjtToken and is SHARED with the
    realtime check rather than made here, so a run with three NJ Transit consumers
    still costs one token; run_all builds that object and hands the same one to both
    checks. The `token` argument defaults to None
    so a standalone call still works exactly as before, minting its own. The
    archive fetch that follows keeps the house one-retry behavior, because it
    REUSES the token and therefore costs nothing extra.

    Everything else is the ordinary static shape: reachable, a valid zip, required
    members present, accepted by the app's publication gate (STATIC_GATES, run over
    the archive already fetched, so it costs no mint), parseable by the production
    parser (njt_static._parse_zip, so a pass here means the real code path works
    against today's bytes), counts above their floors, an identity spot check, and
    the service-date band above. Returns the parsed tables so a future NJT realtime
    check can join against them.
    """
    return _njt_static(
        fetch, sleep, now, username, password, token=token, token_url=token_url, url=url, tz=tz
    )[:2]


def _njt_static(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    username: str | None,
    password: str | None,
    *,
    token: _NjtToken | None = None,
    token_url: str | None = None,
    url: str | None = None,
    tz=None,
    clock: Callable[[], float] | None = None,
) -> tuple[Result, dict | None, bool, float | None, str | None]:
    """check_njt_static's two, plus whether the APP'S GATE refused the publication, when
    this run's download of it completed, or None when no archive was downloaded, and the
    download's content digest, or None when there was no download or zipfile cannot open it.

    THE THIRD IS FOR production:njt-schedule, which must not say the refresh did not take a
    publication the app would not load. It is not "did this check FAIL": the identity check
    and the count floors are the monitor's own and fail on publications the app serves. Nor
    is it Result.untaken, which also names an archive this run asked for and could not
    download, where there was no publication to refuse.

    THE FOURTH IS FOR production:njt-schedule's FAIL too (Claude's pass on PR #165, item 5).
    A promotion of production's after the run's download is one the run did not see, which
    the README's runbook names among what weighs against a cold start (Step 2's ruling 1),
    and the run printed no time for it, so the FAIL prints this beside production's
    generation.promoted_at. `clock` is read once, as soon as the archive's response is in
    hand; main() hands it the wall clock.

    THE FIFTH IS FOR production:njt-schedule too (Claude's second pass on PR #165, item 2):
    archive_content_digest of the bytes the fetcher returned, the function archive_identity
    calls for the `content` this line prints and static_shared.archive_identity calls for
    the generation.content production publishes, so equal digests mean one publication.
    """
    creds = _njt_credentials(username, password)
    if creds is None:
        return (
            Result(
                "njt-static",
                WARN,
                f"skipped ({njt_auth.USERNAME_VAR}/{njt_auth.PASSWORD_VAR} not set)",
            ),
            None,
            False,
            None,
            None,
        )
    username, password = creds
    tz = tz if tz is not None else feeds.NYC_TZ
    mint_url = token_url if token_url is not None else njt_auth.NJT_TOKEN_URL
    data_url = url if url is not None else njt_static.NJT_STATIC_URL

    minter = token if token is not None else _NjtToken(fetch, mint_url, username, password)
    minted_token, mint_detail = minter.get()
    if minted_token is None:
        return Result("njt-static", FAIL, mint_detail), None, False, None, None

    res, detail = _fetch_retrying(fetch, data_url, sleep, files={"token": minted_token})
    if res is None:
        unreachable = f"unreachable ({detail})"
        return Result("njt-static", FAIL, unreachable, untaken=("njt",)), None, False, None, None
    # WHEN THE DOWNLOAD COMPLETED, read before anything else is done with the bytes, so the
    # time is the response's and not the gate's or the parser's. WITHOUT A CLOCK IT IS `now`,
    # the run's own instant: a caller that injects none (every test that predates item 5)
    # stays deterministic, and an instant at or before the real one can only make a promotion
    # read as after the download: a reason against a cold start shown where there may be
    # none, never one hidden.
    downloaded_at = clock() if clock is not None else now
    # WHAT THIS RUN DOWNLOADED ON ITS ONE TOKEN (_njt_downloaded), read from the bytes and
    # headers already in hand: no second token, no second download, no mint. Its content
    # digest is taken apart for production:njt-schedule, by the same function from the same
    # bytes, rather than parsed back out of the printed identity.
    downloaded = _njt_downloaded(res.content, res.headers)
    content = archive_content_digest(res.content)
    # A 200 is not proof of authorization here: the probe's invalid-token response
    # IS an HTTP 500, so _fetch_retrying would have reported it as an ordinary
    # unreachable above. Reaching this line means the token was accepted.
    #
    # THE GATE COSTS NO MINT: it reads the archive this run already holds. `now` is the
    # run's clock, so the gate's service-date guard reads the same day the band does.
    gate = STATIC_GATES["njt-static"]
    refusal = _app_gate(res.content, "gtfs_njt.zip", lambda zf: gate(zf, now=now))
    try:
        with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
            members = set(zf.namelist())
            # THE SPAN THE GATE GUARDS, read by the gate's own code: the later of
            # calendar.txt's end_date and the last added calendar_dates day. A span of
            # the monitor's own, from calendar_dates alone, would FAIL a publication that
            # adopts calendar.txt while the app served it. Unreadable, the gate's refusal
            # above already says so, and the band is not asked.
            try:
                latest: str | None = njt_static.service_span(zf)
                span_read = True
            except static_shared.StaticValidationError:
                latest, span_read = None, False
        parsed = _parse_zip_bytes(njt_static._parse_zip, res.content, "gtfs_njt.zip")
    except _UNREADABLE as exc:
        unparseable = _unparseable(exc, refusal, "NJ Transit")
        result = Result(
            "njt-static", FAIL, unparseable, _identity_of(downloaded), _untaken("njt", refusal)
        )
        return result, None, refusal is not None, downloaded_at, content

    statuses: list[str] = []
    details: list[str] = []
    _check_members(statuses, details, members, NJT_REQUIRED_MEMBERS)
    if refusal is not None:
        statuses.append(FAIL)
        details.append(_refused(refusal, "NJ Transit"))
    _check_members(statuses, details, members, NJT_WATCHED_MEMBERS, status=WARN)
    # PRESENT AND DRAWING NOTHING, asked of the app's own geometry gate (DECORATIVE_GATES)
    # over the archive this run already holds, so it costs no mint.
    if "shapes.txt" in members:
        lines = _app_gate(res.content, "gtfs_njt.zip", DECORATIVE_GATES["njt-static"])
        if lines is not None:
            statuses.append(WARN)
            details.append(
                "shapes.txt draws no route lines (a deploy now would serve NJ Transit "
                f"without them: {lines})"
            )
    # THE SHAPE-CHANGE WATCH, which is the monitor's job in the way a floor is not.
    # njt_static treats this feed as FLAT: every parsed row is a boardable marker.
    # If that stops being true the loader's parser drops the non-boardable rows
    # (correct, and it keeps entrances off the map), but "should the marker set
    # become the PARENT stations, the way subway and PATH do it" is a design
    # decision a human owes an answer to. Nothing else can see it: NJT_STATIC_MIN_STOPS
    # is a lower bound, so 172 becoming 400 sails past, and the identity check, which
    # reads a station's stop_code and place rather than its name, still passes while
    # each code stays on one row at its station, as a parent's would. Both arms below
    # are WARN, not FAIL: the app keeps serving correctly throughout, and each is a
    # "come and look" rather than a "something is broken".
    if "stops.txt" in members:
        missing_columns, hierarchy_in_use = _njt_stops_shape(res.content)
        if missing_columns:
            # NAMED BY WHO READS IT: stop_code is not the parser's column, so a message
            # blaming _parse_stops for it would send the reader to the wrong code.
            readers: list[str] = []
            if any(c in NJT_STOPS_PARSER_COLUMNS for c in missing_columns):
                readers.append("njt_static._parse_stops")
            if "stop_code" in missing_columns:
                readers.append("the identity check")
            statuses.append(WARN)
            details.append(
                f"stops.txt header no longer carries {', '.join(missing_columns)}, which "
                f"{' and '.join(readers)} {'reads' if len(readers) == 1 else 'read'} "
                "on every row"
            )
        if hierarchy_in_use:
            statuses.append(WARN)
            details.append(
                f"stops.txt now USES {', '.join(hierarchy_in_use)}; the loader treats this "
                "feed as FLAT and a parent/child model is a human decision"
            )
    routes = parsed.get("routes") or {}
    stops = parsed.get("stops") or {}
    if len(routes) < NJT_STATIC_MIN_ROUTES:
        statuses.append(FAIL)
        details.append(f"only {len(routes)} routes (< {NJT_STATIC_MIN_ROUTES})")
    if len(stops) < NJT_STATIC_MIN_STOPS:
        statuses.append(FAIL)
        details.append(f"only {len(stops)} stops (< {NJT_STATIC_MIN_STOPS})")
    # IDENTITY SPOT CHECK, KEYED ON stop_code AND PLACE: the row whose code is NY must
    # lie within NJT_IDENTITY_RADIUS_M of Penn Station New York, and the row whose code
    # is NP within it of Newark Penn Station. Each row is found by its code FIRST and
    # then measured (_njt_identity), and the PASS prints the id and name each carries
    # today, because neither is the key.
    #
    # NOT THE ID (renumbered between #425, 2026-11-02 21:45 UTC, and #426, 2026-11-03
    # 06:55 UTC). This check was keyed on stop 109 and stop 112 (probed 2026-08-05).
    # NJ Transit then moved the ids of 115 of the 164 stations in the 2026-09-01
    # capture: Penn Station New York 109 -> 105, Newark Penn Station 112 -> 107. From
    # #426 on the id-keyed check read NORTH ELIZABETH at 109 and ORANGE at 112, and
    # every run through #433 FAILED on it.
    #
    # NOT THE NAME (the 2026-11-06 publication). The names went upper case, 133 of
    # the 164 differing only by case, and 31 were reworded (MSU, SECAUCUS UPPER LEVEL,
    # PRINCETON JCT.). The old test was a case-sensitive substring ("New York" in the
    # name), so it would have failed even at the right id: "NEW YORK PENN STATION"
    # does not contain "New York".
    #
    # THE CODE AND A RADIUS, BOTH. stop_code held on 164 of 164 stations across the two
    # publications seen (the 2026-09-01 capture and 2026-11-06), so it is the key; but
    # a code alone could be reassigned to another station, and the radius ties it to
    # the place. The 2026-11-06 rows sit 6 m and 5 m from the points.
    #
    # CODE FIRST, NEVER "THE NEAREST STOP" (2026-11-06): two light-rail rows, 26326 and
    # 42545, sit 108 m from the Newark Penn point, inside the radius, and no trip calls
    # at either. A search by place finds three rows there; the code picks the station
    # and the radius checks it.
    #
    # AND THE ROW MUST BE THE STATION THE APP SERVES AT ITS ID. The rows are read raw,
    # while the app reads the same file through njt_static._parse_stops, which skips a
    # row with no stop_id and keeps the FIRST of two rows that share one, and then serves
    # as stations only the stops a scheduled trip calls at (njt_static.served_stops,
    # since the 2026-11-06 publication added 65 light-rail rows no trip calls at). The
    # id-keyed check read the parsed stops, so it could not PASS without a marker; this
    # one is handed the served stations, asked the app's own way, for the same reason.
    served = _njt_served_stops(parsed)
    identity_failures, identity_found = _njt_identity(res.content, served)
    for failure in identity_failures:
        statuses.append(FAIL)
        details.append(failure)
    service_status, service_detail = (
        _njt_service_status(latest, now, tz) if span_read else (PASS, "service span unread")
    )
    if service_status != PASS:
        statuses.append(service_status)
        details.append(service_detail)
    if not statuses:
        return (
            Result(
                "njt-static",
                PASS,
                f"{len(routes)} routes, {len(stops)} stops, "
                f"{', '.join(identity_found)}, {service_detail}",
                _identity_of(downloaded),
            ),
            parsed,
            False,
            downloaded_at,
            content,
        )
    result = Result(
        "njt-static",
        _worst(statuses),
        "; ".join(details),
        _identity_of(downloaded),
        _untaken("njt", refusal),
    )
    return result, parsed, refusal is not None, downloaded_at, content


def _njt_served_stops(parsed: dict) -> dict[str, dict]:
    """The stops a generation built from this parse serves, built as the app builds a
    generation's `stops` (njt_static.generation_from_parse): njt_static.served_stops over
    the routes-per-station index of the parse's trips and stop_times. One function for the
    identity check (_njt_static) and this run's own witness read (_njt_realtime), so each
    asks of the table production asks of, never of a row the parse kept and no trip calls
    at."""
    return njt_static.served_stops(
        parsed.get("stops") or {},
        njt_static.derive_njt_stop_routes(
            parsed.get("trips") or {}, parsed.get("stop_times") or {}
        ),
    )


def _njt_stops_shape(body: bytes) -> tuple[list[str], list[str]]:
    """Read stops.txt out of the archive and answer the two questions that matter.

    Returns (required columns the header no longer carries, hierarchy columns the
    ROWS actually use). Both lists empty is the current publication.

    THE DIAGNOSIS THIS FUNCTION ENCODES, because the version it replaces produced a
    WARN on every run from #111 (2026-08-07) onward and three ledger entries noted
    it as pre-existing. That version read the first line of stops.txt and warned if
    the strings "location_type" or "parent_station" appeared among the column
    names. It was reading a HEADER to answer a question about DATA. GTFS makes both
    columns optional and a publisher may declare either with an empty value on
    every row, which is precisely how a flat feed spells "flat", so the header
    cannot distinguish a feed that went hierarchical from a publisher that widened
    its header. NJ Transit did the second: the archive captured on 2026-09-01
    (backend/tests/fixtures/njt_gtfs/stops.txt) carries both columns and an EMPTY
    value in both on all 164 of its rows, that capture being the trim of a 172-stop
    publication, and njt_static._parse_stops keeps every one of them, because its
    filter is `location_type not in ("", "0")`. The feed is as flat as it was on
    2026-08-05. Only the header grew.

    So the columns are accepted BY NAME (NJT_STOPS_HIERARCHY_COLUMNS) and the watch
    moved to the values: a non-empty parent_station, or a location_type that is not
    "" or "0", is the parser's own definition of a row that is not a boardable
    stop, and one of those really is the design question a human owes an answer to.

    A ROW SCAN, and it costs nothing worth naming: 164 rows today, and the loop
    stops as soon as both columns have been seen in use.
    """
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        with zf.open("stops.txt") as raw:
            reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
            declared = set(reader.fieldnames or ())
            missing = [c for c in NJT_STOPS_REQUIRED_COLUMNS if c not in declared]
            in_use: set[str] = set()
            for row in reader:
                if (row.get("parent_station") or "").strip():
                    in_use.add("parent_station")
                # The parser's own test, verbatim (njt_static._parse_stops): blank
                # and "0" are boardable stops, every other location_type is a
                # parent, entrance, node or boarding area, and none of those is a
                # place a train calls at.
                if (row.get("location_type") or "").strip() not in ("", "0"):
                    in_use.add("location_type")
                if len(in_use) == len(NJT_STOPS_HIERARCHY_COLUMNS):
                    break
    return missing, [c for c in NJT_STOPS_HIERARCHY_COLUMNS if c in in_use]


def _njt_identity(body: bytes, stations: dict[str, dict]) -> tuple[list[str], list[str]]:
    """Find each NJT_IDENTITY_STOPS station BY ITS CODE, then measure it.

    Returns (FAIL details, PASS parts). A code fails when no row carries it, when more
    than one row does (naming every id, since which one is meant is the question), when
    its row's coordinates do not read as a latitude and a longitude, when its row lies
    outside NJT_IDENTITY_RADIUS_M of the station's point, or when its row is one the app
    places but `stations` (the stations the app serves from the same archive, by
    njt_static.served_stops) holds no station for it at its id, or holds another row
    there. A code that passes contributes "NY=105 'NEW YORK PENN STATION'": the id and
    name the publication uses today.

    READ RAW from the archive, as _njt_stops_shape is, because njt_static._parse_stops
    keeps no stop_code (a marker does not need one) and the app's parser is not the
    monitor's to widen. Every row counts, whatever its location_type: a code on two
    rows is ambiguous whichever of them the parser keeps.

    THE CODE IS FOUND BEFORE ANYTHING IS MEASURED, and that order is the point: two
    light-rail rows lie 108 m from the Newark Penn point in the 2026-11-06 publication,
    so "the stop nearest the point", or "a stop inside the radius", is a question with
    three answers there.
    """
    by_code: dict[str, list[dict[str, str]]] = {code: [] for code, *_ in NJT_IDENTITY_STOPS}
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        with zf.open("stops.txt") as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                # Stripped, so " NY" is NY; a blank code is no identity code's key, so
                # it matches nothing.
                code = (row.get("stop_code") or "").strip()
                if code in by_code:
                    by_code[code].append(row)
    failures: list[str] = []
    found: list[str] = []
    for code, station, lat, lon in NJT_IDENTITY_STOPS:
        rows = by_code[code]
        ids = [(r.get("stop_id") or "").strip() for r in rows]
        if not rows:
            failures.append(f"identity code {code} ({station}) missing from stops.txt")
            continue
        if len(rows) > 1:
            failures.append(
                f"identity code {code} ({station}) is on {len(rows)} rows, ids {', '.join(ids)}"
            )
            continue
        row = rows[0]
        name = (row.get("stop_name") or "").strip()
        try:
            row_lat = float(row.get("stop_lat") or "")
            row_lon = float(row.get("stop_lon") or "")
        except ValueError:
            row_lat = row_lon = math.nan
        # A PLACE ON THE GLOBE, OR UNREADABLE. The range test is the finite test too:
        # "nan" parses as a float and fails every comparison, and "inf" fails the range.
        # Either would otherwise reach the distance, and a NaN distance compares False
        # against the limit, which would PASS a row with no place at all. A comparison
        # and not math.isfinite, because audit F09 (docs/reviews/audit-2026-09-05) pins
        # every finite-check call site under backend/ by file and would go red.
        if not (-90.0 <= row_lat <= 90.0 and -180.0 <= row_lon <= 180.0):
            failures.append(
                f"identity code {code} ({station}) is stop {ids[0]} with unreadable "
                f"coordinates {row.get('stop_lat')!r}, {row.get('stop_lon')!r}"
            )
            continue
        distance = _distance_m(lat, lon, row_lat, row_lon)
        if distance > NJT_IDENTITY_RADIUS_M:
            failures.append(
                f"identity code {code} is stop {ids[0]} {name!r}, {round(distance)} m from "
                f"{station} (limit {NJT_IDENTITY_RADIUS_M:.0f} m)"
            )
            continue
        # THE STATION THE APP SERVES AT THAT ID MUST BE THIS ROW (reviews of this check,
        # 2026-11-06, measured on the 2026-09-01 capture and the 2026-11-06 rows).
        # Without this arm a NY row given a blank id, or id 1 after Aberdeen-Matawan's
        # row 1, PASSES ("NY= ..." and "NY=1 ...") while the app has no Penn station at
        # all: the parser skips a blank id and keeps the first row of a repeated one.
        # And a NY row no trip calls at PASSES while the app serves no station there.
        # Asked only of a row the parser places (a blank or "0" location_type): any
        # other row is no marker by design, and the shape watch in check_njt_static
        # reports that world.
        # COMPARED AS THE APP PRESENTS IT: the place, and the name as the parser shows
        # it (njt_static.display_name of the raw name, which mixes the 2026-11-06
        # publication's upper case), so the raw "NEW YORK PENN STATION" matches its own
        # station's "New York Penn Station", while another row at the same place (26326
        # and 42545 share one coordinate in that publication) is still another row.
        if (row.get("location_type") or "").strip() in ("", "0"):
            served = stations.get(ids[0])
            if served is None:
                failures.append(
                    f"identity code {code} ({station}) is on a row the app serves no "
                    f"station for (stop_id {ids[0]!r})"
                )
                continue
            if (served.get("name"), served.get("lat"), served.get("lon")) != (
                njt_static.display_name(name),
                row_lat,
                row_lon,
            ):
                failures.append(
                    f"identity code {code} is stop {ids[0]} {name!r}, but the app's station "
                    f"at stop {ids[0]} is another row, {served.get('name')!r}"
                )
                continue
        found.append(f"{code}={ids[0]} {name!r}")
    return failures, found


def _distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres, by the haversine on a sphere of
    EARTH_MEAN_RADIUS_M. A sphere and not the ellipsoid because the question is "is
    this row within 200 m of the station", where the sphere's error is under a metre
    and the margin is about 194 m (the 2026-11-06 rows sit 6 m and 5 m from the
    points)."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    half_dphi = (phi2 - phi1) / 2
    half_dlambda = math.radians(lon2 - lon1) / 2
    h = math.sin(half_dphi) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(half_dlambda) ** 2
    # Clamped: rounding can carry h a hair past 1 for near-antipodal points, and asin
    # of anything above 1 raises.
    return 2 * EARTH_MEAN_RADIUS_M * math.asin(min(1.0, math.sqrt(h)))


def _check_members(
    statuses: list[str],
    details: list[str],
    members: set[str],
    required: tuple[str, ...],
    prefix: str = "",
    status: str = FAIL,
) -> None:
    """Fold a member-presence check into a static check's accumulators.

    A missing member defaults to FAIL (the feed is structurally truncated). `status`
    exists for the members a loader deliberately does not need: NJ Transit's
    shapes.txt is watched rather than required, so its absence is a WARN, and the
    band has to be the CALLER's choice because only the caller knows whether the app
    can serve without it. See NJT_WATCHED_MEMBERS."""
    missing = [m for m in required if m not in members]
    if missing:
        statuses.append(status)
        details.append(prefix + "missing members: " + ", ".join(missing))


# ---------------------------------------------------------------------------
# Production deployment check
# ---------------------------------------------------------------------------


def _deployment_base(configured: str) -> str:
    """The deployment base URL, from either operator form of MONITOR_STATUS_URL.

    ONE VARIABLE, TWO PATHS SINCE F1. The monitor now probes /healthz as well as
    /api/status, and that deliberately did NOT become a second environment
    variable: two URLs naming one deployment is two things to get wrong, and the
    failure mode of getting the second one wrong is a health probe pointed at
    something that is not the deployment, reporting green forever."""
    # .strip() first: a pasted repository variable very often carries a trailing
    # newline or space, and without this the value would be non-empty (so it passes
    # the unset check) but produce a request to a URL with whitespace in it.
    trimmed = configured.strip().rstrip("/")
    # Case-insensitive for the same reason both forms are accepted at all:
    # /API/STATUS is the same intent, and rejecting it teaches nothing.
    if trimmed.lower().endswith("/api/status"):
        trimmed = trimmed[: -len("/api/status")].rstrip("/")
    return trimmed


def _resolve_health_url(configured: str) -> str:
    """The /healthz URL to probe, from the same variable /api/status comes from."""
    return _deployment_base(configured) + "/healthz"


def _resolve_njt_routes_url(configured: str) -> str:
    """The /api/njt-routes URL to probe, from that same one variable. Third path on
    it, and for the reason _deployment_base gives: one deployment, one variable."""
    return _deployment_base(configured) + "/api/njt-routes"


def _resolve_railroads_url(configured: str) -> str:
    """/api/railroads, where production serves each railroad system's own content clock,
    from that same one variable. Read only when production:healthz names railroads past
    the app's cutoff, to say which system (_railroad_systems)."""
    return _deployment_base(configured) + "/api/railroads"


def _resolve_board_url(configured: str) -> str:
    """The subway arrivals board to read (contract 6.2), from that same one variable.
    Fourth path on it, for the same reason as the other three."""
    return f"{_deployment_base(configured)}/api/subway-arrivals/{PRODUCTION_BOARD_STATION}"


def _resolve_status_url(configured: str) -> str:
    """Accept either operator form of MONITOR_STATUS_URL and return the /api/status
    URL to fetch.

    The variable holds the deployment BASE url and this appends the path, but the
    natural instinct is to paste the full status URL you just looked at, which
    produced /api/status/api/status and a baffling 404 FAIL (hit 2026-07-24, and
    the setup instructions themselves said it the wrong way round twice). Both
    forms are now correct, because being strict here buys nothing: there is exactly
    one path this monitor ever wants, and guessing it right is not a test of the
    operator's attention."""
    # .strip() first: a pasted repository variable very often carries a trailing
    # newline or space, and without this the value would be non-empty (so it passes
    # the unset check) but produce a request to a URL with whitespace in it, i.e. a
    # permanent FAIL that looks like the deployment is down rather than like a typo.
    # Case-insensitive suffix test for the same reason the two forms are accepted at
    # all: /API/STATUS is the same intent, and rejecting it teaches nothing.
    trimmed = configured.strip().rstrip("/")
    if trimmed.lower().endswith("/api/status"):
        return trimmed
    return trimmed + "/api/status"


# THE APP'S OWN CUTOFF FOR feed-content-stale (cache.FEED_STALE_AFTER_S, imported above),
# where PRODUCTION_HEALTH_CODES is mirrored. That tuple is what the monitor DEMANDS of
# production, so it has to be the monitor's own statement. This number only says WHICH
# feeds the probe counted when it raised the code: a copy could drift and name a feed the
# probe did not count, or miss one it did, and a threshold of the monitor's own would be
# the second opinion _production_health's docstring rules out. Nothing here raises or
# clears a code; it names and compares. It is also the bar this run's own read of an
# upstream is held to (upstream_only), so "old" means one thing on both sides.
#
# THE SIX FEEDS production polls, by the keys /api/status serves them under (main.py
# builds feed_cache with them, and pollers.FEED_REFRESHERS registers each). MIRRORED as
# literals, because importing either module would start building the app; a test holds
# them equal to pollers.FEED_REFRESHERS. Only a key in this set is printed, and printed as
# this file's literal: anything else /api/status serves is counted, never quoted.
PRODUCTION_FEED_NAMES = ("buses", "subways", "railroads", "path", "ferry", "njt")

# The railroad systems, the app's own (feeds.RAILROAD_FEED_URLS): the closed set a system
# /api/railroads names is matched against before it is printed.
RAILROAD_SYSTEMS = tuple(feeds.RAILROAD_FEED_URLS)

# Each family's health block on /api/status, whose `failed` lists the members that failed
# the last poll. A poll that fails for some members still returns data, so the feed's own
# last_error stays null and this block is the only place that poll's error shows. Buses
# publish no such block (pollers._FEED_HEALTH_TOTALS says why).
_FEED_FAMILY_HEALTH = {
    "subways": "subway_feeds",
    "railroads": "railroad_feeds",
    "path": "path_feeds",
    "ferry": "ferry_feeds",
    "njt": "njt_feeds",
}


class StaleFeed(NamedTuple):
    """One feed /api/status serves with content past the app's cutoff, as production says
    it: its name (from PRODUCTION_FEED_NAMES) and the label production:healthz prints for
    it, its poll age (age_s, None when unreadable) and its content age at that poll
    (feed_age_s), why that poll carries an error ("" when it carries none), and, for
    railroads, the systems /api/railroads serves past the cutoff and how many more it
    serves past it under a name outside RAILROAD_SYSTEMS. Last, production's content clock
    for the feed, the header time it holds (None when /api/status does not let it be read):
    what the verdict compares this run's own read of the upstream with (upstream_only)."""

    name: str
    label: str
    poll_age_s: float | None
    content_age_s: float
    poll_error: str
    systems: tuple[str, ...]
    unnamed_systems: int
    content_clock: float | None


class HealthReading(NamedTuple):
    """What production:healthz read, for the alarm's verdict (upstream_only): the
    recognized codes that fail the line, in PRODUCTION_HEALTH_CODES' order; how many codes
    it did not recognize; and, when feed-content-stale is reported, the feeds past the
    cutoff and how many more /api/status serves past it under a name outside
    PRODUCTION_FEED_NAMES."""

    failing: tuple[str, ...]
    unknown: int
    stale: tuple[StaleFeed, ...]
    unnamed: int


def _finite(value: object) -> float | None:
    """A served number as a float, or None for anything that is not a finite number: a
    bool, null, text, the NaN and Infinity Python's json reads, or an integer too large
    for a float, which float() refuses with OverflowError (the adversarial round's F4: it
    would have stopped the run before its lines were printed or its push file written)."""
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _plural(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _past_the_cutoff(status: object) -> tuple[list[tuple[str, dict, float]], int]:
    """Each feed /api/status serves with content past the app's cutoff, as (name, entry,
    content age) in PRODUCTION_FEED_NAMES' order, and how many more it serves past it under
    a name outside that set. Past means feed_age_s of FEED_STALE_AFTER_S or more, the
    probe's own rule (routes/status.py: a feed's content is fresh while its feed_age is
    under FEED_STALE_AFTER_S). /api/status rounds feed_age_s to a tenth and the probe
    compares the unrounded age, so a feed within 0.05 s under the cutoff can be named here
    that the probe did not count (the adversarial round's F5). That only ever leans loud:
    the verdict then wants a direct read of a feed past the cutoff and does not find one."""
    feeds_map = status.get("feeds") if isinstance(status, dict) else None
    if not isinstance(feeds_map, dict):
        return [], 0
    past: dict[str, tuple[dict, float]] = {}
    unnamed = 0
    for key, entry in feeds_map.items():
        content = _finite(entry.get("feed_age_s")) if isinstance(entry, dict) else None
        if content is None or content < FEED_STALE_AFTER_S:
            continue
        if key in PRODUCTION_FEED_NAMES:
            past[key] = (entry, content)
        else:
            unnamed += 1
    ordered = [(name, *past[name]) for name in PRODUCTION_FEED_NAMES if name in past]
    return ordered, unnamed


def _poll_error(status: dict, name: str, entry: dict) -> str:
    """Why the feed's last poll carries an error, or "" when it carries none, from its own
    last_error and its family block's `failed` (_FEED_FAMILY_HEALTH). A field missing or of
    another shape is never read as clean: what it cannot show to be clean is an error."""
    if "last_error" not in entry:
        return "it shows no last_error"
    if entry["last_error"] is not None:
        return "its last_error is set"
    family = _FEED_FAMILY_HEALTH.get(name)
    if family is None:
        return ""
    block = status.get(family)
    failed = block.get("failed") if isinstance(block, dict) else None
    if not isinstance(failed, list):
        return f"{family} unreadable"
    if failed:
        return f"{family} names {len(failed)} failing"
    return ""


def _railroad_systems(
    fetch: Fetcher, sleep: Callable[[float], None], url: str
) -> tuple[tuple[str, ...], int, str]:
    """The railroad systems /api/railroads serves with content past the app's cutoff, in
    RAILROAD_SYSTEMS' order; how many more it serves past it under a name outside that set;
    and why it could not be read, or "".

    A system's content age is its block's fetched_at (that system's last decode) less its
    feed_timestamp (its content clock), the per-system form of feed_age_s. Metro-North's
    clock is null by the app's policy (feeds.RAILROAD_FRESHNESS_SYSTEMS), so it is never
    past the cutoff here. Which system production holds old content for is read off what
    production serves rather than off that constant, since the deployment may run another
    revision than this monitor."""
    res, detail = _fetch_retrying(fetch, url, sleep)
    if res is None:
        return (), 0, f"/api/railroads unreachable ({detail})"
    try:
        body = json.loads(res.content)
    except (ValueError, UnicodeDecodeError):
        return (), 0, "/api/railroads non-JSON"
    blocks = body.get("systems") if isinstance(body, dict) else None
    if not isinstance(blocks, dict):
        return (), 0, "/api/railroads serves no systems"
    past: set[str] = set()
    unnamed = 0
    for key, block in blocks.items():
        if not isinstance(block, dict):
            continue
        decoded, clock = _finite(block.get("fetched_at")), _finite(block.get("feed_timestamp"))
        if decoded is None or clock is None or decoded - clock < FEED_STALE_AFTER_S:
            continue
        if key in RAILROAD_SYSTEMS:
            past.add(key)
        else:
            unnamed += 1
    return tuple(system for system in RAILROAD_SYSTEMS if system in past), unnamed, ""


def _stale_label(name: str, systems: tuple[str, ...], unnamed: int, unread: str) -> str:
    """The feed as the line names it: its name, and for railroads which system, or why no
    system is named."""
    if name != "railroads":
        return name
    if unread:
        return f"{name} (no system named: {unread})"
    parts = [*systems, *([f"{unnamed} with an unrecognized name"] if unnamed else [])]
    if not parts:
        return f"{name} (no system past the cutoff on /api/railroads)"
    return f"{name} ({', '.join(parts)})"


def _read_stale(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    status: object,
    railroads_url: str | None,
) -> tuple[tuple[StaleFeed, ...], int]:
    """The feeds past the app's cutoff as production serves them, and how many more under
    a name outside the closed set. /api/railroads is read only when railroads is among
    them: it is the one feed production attributes to a system, the LIRR or Metro-North."""
    payload = status if isinstance(status, dict) else {}
    past, unnamed = _past_the_cutoff(payload)
    stale = []
    for name, entry, content in past:
        systems: tuple[str, ...] = ()
        unnamed_systems, unread = 0, ""
        if name == "railroads":
            if railroads_url:
                systems, unnamed_systems, unread = _railroad_systems(fetch, sleep, railroads_url)
            else:
                unread = "/api/railroads not read"
        poll = _finite(entry.get("age_s"))
        # PRODUCTION'S CONTENT CLOCK, the header time it holds, read back off what
        # /api/status serves: fetched_at less feed_age_s. Production dates every feed by a
        # GTFS-realtime header time (feeds._header_timestamp floats a uint64), so the clock
        # is a whole second, and the nearest whole second undoes the tenth feed_age_s is
        # rounded to: it is the clock exactly, on the publisher's own clock, so neither
        # machine's clock skew enters the comparison the verdict makes with it.
        fetched = _finite(entry.get("fetched_at"))
        clock = None if fetched is None else float(round(fetched - content))
        stale.append(
            StaleFeed(
                name=name,
                label=_stale_label(name, systems, unnamed_systems, unread),
                poll_age_s=None if poll is None or poll < 0 else poll,
                content_age_s=content,
                poll_error=_poll_error(payload, name, entry),
                systems=systems,
                unnamed_systems=unnamed_systems,
                content_clock=clock,
            )
        )
    return tuple(stale), unnamed


def _stale_clause(stale: tuple[StaleFeed, ...], unnamed: int) -> str | None:
    """What production:healthz adds when it reports feed-content-stale: each feed past the
    app's cutoff with its poll age and its content age at that poll, both as production
    serves them, and a count of any under a name outside the closed set. None when
    /api/status serves none past it, which leaves the line exactly as it was."""
    shown = [
        f"{feed.label} polled {feed.poll_age_s:.1f}s ago with content {feed.content_age_s:.1f}s old"
        if feed.poll_age_s is not None
        else f"{feed.label} with content {feed.content_age_s:.1f}s old, its poll age unreadable"
        for feed in stale
    ]
    if unnamed:
        shown.append(f"{_plural(unnamed, 'feed')} with an unrecognized name")
    if not shown:
        return None
    return f"content past the app's {int(FEED_STALE_AFTER_S)}s cutoff: " + ", ".join(shown)


# 503 is /healthz ANSWERING, not failing to. The probe replies 503 exactly when it
# is degraded, which is the whole case this check exists for, so anything that
# treats a non-200 as a miss reports the most interesting probe as the least
# informative failure available.
_HEALTH_ANSWERED = (200, 503)


def _fetch_health(
    fetch: Fetcher, url: str, sleep: Callable[[float], None]
) -> tuple[FetchResult | None, str]:
    """Fetch /healthz with one retry, accepting 200 and 503 alike.

    A near-twin of _fetch_retrying rather than a flag on it, because every other
    caller in this file wants "200 or it did not happen" and widening that
    contract for one caller would quietly let a 503 count as a successful fetch
    for eight upstream checks that have no business tolerating one.
    """
    last = ""
    for attempt in (1, 2):
        try:
            res = fetch(url, headers=None, params=None, files=None)
        except Exception as exc:  # noqa: BLE001 - any transport failure is a miss
            last = f"transport error: {_sanitize(exc)}"
        else:
            if res.status in _HEALTH_ANSWERED:
                return res, ""
            last = f"HTTP {res.status}"
        if attempt == 1:
            sleep(RETRY_DELAY_S)
    return None, last


def _check_production_health(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    health_url: str,
    unmapped_routes: object = None,
) -> Result:
    """The production:healthz line with no /api/status payload to name feeds from:
    _production_health's Result, whose docstring says what the line is."""
    return _production_health(fetch, sleep, health_url, unmapped_routes)[0]


def _production_health(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    health_url: str,
    unmapped_routes: object = None,
    *,
    status: object = None,
    railroads_url: str | None = None,
    upstream_njt_refused: bool = False,
    upstream_untaken: frozenset[str] = frozenset(),
) -> tuple[Result, HealthReading | None]:
    """The /healthz classification, surfaced rather than re-derived.

    THE PROBE CLASSIFIES, THIS REPORTS. Every band lives in the app, beside the
    state it is judging, and this check contributes no threshold of its own: the
    monitor asking "is age_s over 600" about raw feed data is how it ended up able
    to see a dead deployment and not a sick one, because each new degraded state
    then needed the monitor to grow a second opinion about it.

    ONLY RECOGNIZED CODES ARE PRINTED. `degraded` is a JSON array from a URL an
    operator pasted into a repository variable, and this detail string is written
    to the run log and to $GITHUB_STEP_SUMMARY, which GitHub renders as markdown.
    Echoing an unrecognized string there would let anything that can answer that
    URL write into the job summary. Unrecognized codes are COUNTED instead, which
    still says "this deployment knows something I do not" without quoting it.

    EVERY RECOGNIZED CODE FAILS THE RUN BUT TWO, subway-route-unmapped and
    njt-schedule-behind (_WARN_HEALTH_CODES says why each), AND A THIRD IN ONE CASE:
    static-refresh-failing WARNs in a run whose own static lines refused or could not download
    every archive it is raised for (`upstream_untaken`), and, where /api/status does not say
    which those are, in a run whose own njt-static line refused its download
    (`upstream_njt_refused`); _WARN_WHEN_NJT_REFUSED says why of both. The archives and their
    arms are named, WARN or FAIL, read from /api/status's static_archives in `status`
    (_failing_refreshes), under the rule above. The first names the routes and
    the groups that served
    them, read from /api/status's subway_unmapped_routes, which run_all hands over as
    `unmapped_routes`; the names are printed only when they look like a route id and a
    group key, under the rule above, and counted otherwise. njt-schedule-behind names the
    witness that raised it, read from /api/status's njt_evidence.raised_by in `status`
    (_schedule_witness_clause), by the same rule.

    THE LINE NAMES THE FEED when it reports feed-content-stale (claude/monitor-upstream-
    quiet). The code says only that some feed's content is old, and run 496's line said
    nothing more while the LIRR was the one. So each feed /api/status (`status`, the
    payload check_production already parsed) serves with content past the app's own cutoff
    is named, with its poll age and its content age, and for railroads the system,
    read off /api/railroads (`railroads_url`) only then (_read_stale). The rules above
    hold: the cutoff is the app's constant, not a band of this file's, so the verdict
    stays the probe's, and only names from the closed sets are printed, anything else
    counted. The second half of the return is what the line read (HealthReading), for the
    alarm's verdict (upstream_only); None when /healthz gave no classification to read.
    """
    res, detail = _fetch_health(fetch, health_url, sleep)
    if res is None:
        return Result("production:healthz", FAIL, f"/healthz unreachable ({detail})"), None
    try:
        body = json.loads(res.content)
    except (ValueError, UnicodeDecodeError) as exc:
        return Result("production:healthz", FAIL, f"/healthz non-JSON ({_sanitize(exc)})"), None
    if not isinstance(body, dict):
        return Result("production:healthz", FAIL, "/healthz returned non-object JSON"), None

    codes = body.get("degraded")
    if codes is None:
        # SILENCE MUST BE CHOSEN, NEVER DEFAULTED, the same rule an unset
        # MONITOR_STATUS_URL is held to. A deployment that publishes no `degraded`
        # key is running code from before the classification existed, so every
        # state this check was added to watch is unwatched on it. Passing here
        # would make an unmonitored deployment look exactly like a healthy one.
        return Result(
            "production:healthz",
            FAIL,
            "/healthz publishes no 'degraded' key, so this deployment predates the health "
            "classification and its degraded states are UNWATCHED. Redeploy from a revision "
            "that includes it.",
        ), None
    if not isinstance(codes, list) or any(not isinstance(code, str) for code in codes):
        return Result(
            "production:healthz", FAIL, "/healthz 'degraded' is not a list of strings"
        ), None

    known = [code for code in PRODUCTION_HEALTH_CODES if code in codes]
    unknown = len([code for code in codes if code not in PRODUCTION_HEALTH_CODES])
    stale: tuple[StaleFeed, ...] = ()
    unnamed = 0
    if "feed-content-stale" in known:
        stale, unnamed = _read_stale(fetch, sleep, status, railroads_url)
    refreshes = _failing_refreshes(status)
    excused = (
        upstream_njt_refused if refreshes is None else _refresh_excused(refreshes, upstream_untaken)
    )
    warn_codes = _WARN_HEALTH_CODES + (_WARN_WHEN_NJT_REFUSED if excused else ())
    reading = HealthReading(
        failing=tuple(code for code in known if code not in warn_codes),
        unknown=unknown,
        stale=stale,
        unnamed=unnamed,
    )
    if known or unknown:
        parts = []
        if known:
            parts.append("degraded: " + ", ".join(known))
            clause = _stale_clause(stale, unnamed)
            if clause is not None:
                parts.append(clause)
            # WHOSE REFRESH, BEFORE THE NOTE THAT SAYS WHAT A FAILING ONE MEANS: the phone push
            # keeps a detail's first monitor_push.DETAIL_CHARS characters, and after the note
            # the archive's name was past them.
            if "static-refresh-failing" in known and refreshes is not None:
                parts.append(_refresh_raised_for(refreshes))
            # A code whose name reads like an outage and is not one gets its
            # sentence, so the job summary answers "what do I do about this"
            # without the reader having to know the vocabulary.
            parts += [_HEALTH_CODE_NOTES[code] for code in known if code in _HEALTH_CODE_NOTES]
            if "subway-route-unmapped" in known:
                parts.append(_unmapped_route_names(unmapped_routes))
            if "njt-schedule-behind" in known:
                parts.append(_schedule_witness_clause(status))
            if "static-refresh-failing" in known and excused:
                parts.append(_refresh_excuse(refreshes))
        if unknown:
            # Counted, never quoted. See the docstring.
            parts.append(f"{unknown} unrecognized code(s), newer than this monitor")
        failing = bool(unknown) or any(code not in warn_codes for code in known)
        return Result("production:healthz", FAIL if failing else WARN, "; ".join(parts)), reading
    return Result("production:healthz", PASS, "no degraded states reported"), reading


def _schedule_witness_clause(status: object) -> str:
    """Which witness raised njt-schedule-behind, from /api/status's njt_evidence.raised_by
    (Release 2, Step 2; Q8, Q9: the code's "note widened to name which witness raised
    it"). Only names in _SCHEDULE_WITNESSES are printed; any other is counted, and a
    production that publishes no njt_evidence (a revision before Step 2) is said to."""
    evidence = status.get("njt_evidence") if isinstance(status, dict) else None
    raised = evidence.get("raised_by") if isinstance(evidence, dict) else None
    if not isinstance(raised, list):
        return "/api/status names no witness (no njt_evidence.raised_by: a release before Step 2)"
    # A name is read only as a string: a list or an object there (anything a URL can answer)
    # is counted with the unknown names, never looked up, since it cannot be a key.
    names = [name for name in raised if isinstance(name, str)]
    named = [_SCHEDULE_WITNESSES[name] for name in _SCHEDULE_WITNESSES if name in names]
    others = len(raised) - sum(1 for name in names if name in _SCHEDULE_WITNESSES)
    words = [" and ".join(named)] if named else []
    if others:
        noun = "witness" if others == 1 else "witnesses"
        words.append(f"{others} {noun} this monitor does not know")
    if not words:
        return "/api/status names no witness past its hold (njt_evidence.raised_by is empty)"
    return "raised by " + "; and ".join(words)


class FailingRefreshes(NamedTuple):
    """Whose refresh /api/status says is failing (_failing_refreshes): by archive, in
    _REFRESHED_ARCHIVES' order, the arms this monitor knows and how many more it does not;
    and how many failing archives it does not know."""

    archives: dict[str, tuple[tuple[str, ...], int]]
    unknown: int


def _failing_refreshes(status: object) -> FailingRefreshes | None:
    """The archives static-refresh-failing is raised for: every static_archives entry whose
    refresh_failing is not empty (Release 2, Step 4b; "Open at the build", item 68). None
    where the payload does not say, which leaves the rule _WARN_WHEN_NJT_REFUSED is named for:
      - none of the five public archives publishes a refresh_failing, a null counting as
        none: a release before Step 4b, whose one refresh is NJ Transit's; or
      - no archive's is failing at this read, which came seconds before /healthz's.

    Only _REFRESHED_ARCHIVES' keys and _REFRESH_ARMS are taken by name; anything else a URL
    can answer is counted. A value that is neither null nor a list counts as one arm this
    monitor does not know, so it is never read as a refresh that works."""
    archives = status.get("static_archives") if isinstance(status, dict) else None
    published: dict[str, list] = {}
    for key, entry in archives.items() if isinstance(archives, dict) else ():
        arms = entry.get("refresh_failing") if isinstance(entry, dict) else None
        if arms is not None:
            published[key] = arms if isinstance(arms, list) else [None]
    unknown = sum(1 for key, arms in published.items() if arms and key not in _REFRESHED_ARCHIVES)
    named = {
        key: (
            tuple(arm for arm in _REFRESH_ARMS if arm in published[key]),
            sum(1 for arm in published[key] if arm not in _REFRESH_ARMS),
        )
        for key in _REFRESHED_ARCHIVES
        if published.get(key)
    }
    public = any(key in published for key in _REFRESHED_ARCHIVES if key != "njt")
    if unknown or (public and named):
        return FailingRefreshes(named, unknown)
    return None


def _refresh_excused(refreshes: FailingRefreshes, untaken: frozenset[str]) -> bool:
    """Whether this run has seen why EVERY failing refresh fails, which is when
    static-refresh-failing WARNs: each archive is one its own static line refused or could
    not download (`untaken`, Result.untaken over the run's lines). Each, and not any: the
    LIRR's download failing says nothing of Metro-North's refresh. An archive or an arm this
    monitor does not know is one it cannot have seen the reason of."""
    return not refreshes.unknown and all(
        archive in untaken and not more for archive, (_, more) in refreshes.archives.items()
    )


def _refresh_raised_for(refreshes: FailingRefreshes) -> str:
    """The archives static-refresh-failing is raised for, each with its arms. It names the code,
    since another code's note can come between it and its own."""
    names = []
    for archive, (arms, more) in refreshes.archives.items():
        words = list(arms)
        if more:
            words.append(f"{_plural(more, 'arm')} this monitor does not know")
        names.append(f"{archive} ({' and '.join(words)})")
    raised = [", ".join(names)] if names else []
    if refreshes.unknown:
        raised.append(f"{_plural(refreshes.unknown, 'archive')} this monitor does not know")
    return "static-refresh-failing raised for " + "; and ".join(raised)


def _refresh_excuse(refreshes: FailingRefreshes | None) -> str:
    """Why static-refresh-failing is a WARN in this run: the lines of it that refused or could
    not download the archives it is raised for; and where /api/status names none, that
    njt-static refused its download."""
    warned = "static-refresh-failing is a WARN in this run, whose "
    if refreshes is None:
        return warned + "njt-static line refused its download"
    lines = list(dict.fromkeys(_REFRESHED_ARCHIVES[key] for key in refreshes.archives))
    return (
        f"{warned}{' and '.join(lines)} line{'s' if len(lines) > 1 else ''} refused or "
        f"could not download {'them' if len(refreshes.archives) > 1 else 'it'}"
    )


# A subway route id as the feeds and routes.txt spell them ("1", "6X", "GS", "SI"). The
# names in subway_unmapped_routes come off the wire, so only what matches this is printed.
_SAFE_ROUTE_RE = re.compile(r"^[A-Za-z0-9]{1,8}\Z")


def _unmapped_route_names(unmapped_routes: object) -> str:
    """The routes /api/status says the route-to-group table lacks, each with where it was
    seen, for subway-route-unmapped's WARN: the feed groups that served it, and "static"
    when the app's static routes-per-station index lists it. A route or a source that does
    not look like one is counted, never quoted (_check_production_health's rule), and so is
    a route listing more sources than there are (eight feed groups and the index). At most
    _MAX_NAMED_SYSTEMS routes are named and the rest counted, for the reason that cap
    exists: one oversized line can cost the job summary its whole table."""
    if not isinstance(unmapped_routes, dict) or not unmapped_routes:
        return "/api/status names no route (subway_unmapped_routes is empty or unreadable)"
    shown, hidden = [], 0
    for route in sorted(unmapped_routes, key=str):
        sources = unmapped_routes[route]
        if not (
            isinstance(route, str)
            and _SAFE_ROUTE_RE.match(route)
            and isinstance(sources, list)
            and 0 < len(sources) <= 9
            and all(isinstance(g, str) and _SAFE_GROUP_RE.match(g) for g in sources)
        ):
            hidden += 1
            continue
        groups = sorted(g for g in sources if g != "static")
        where = [f"served by {' and '.join(groups)}"] if groups else []
        if "static" in sources:
            where.append("listed in the static routes index")
        shown.append(f"route {route} ({', '.join(where)})")
    parts = shown[:_MAX_NAMED_SYSTEMS]
    over = len(shown) - len(parts)
    if over:
        parts.append(f"{over} more not named (over the {_MAX_NAMED_SYSTEMS} name cap)")
    if hidden:
        parts.append(f"{hidden} with an unprintable name")
    return "not in the route-to-group table: " + ", ".join(parts)


def _served_at_of(payload: object) -> float | None:
    """The payload's served_at as a number, or None if it has none worth reading."""
    if not isinstance(payload, dict):
        return None
    value = payload.get("served_at")
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    return float(value)


def _check_production_served_at(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    first: object,
    status_url: str,
    *,
    gap_s: float = PRODUCTION_REPLAY_PROBE_GAP_S,
) -> Result:
    """Witness that /api/status is being BUILT, not replayed.

    A REPLAY CANNOT BE SEEN IN ONE READ. served_at is stamped per response, so a
    single probe of a cached copy looks exactly like a probe of a live one: the
    payload is well formed, every age it reports is internally consistent, and
    every other check in this file passes on it happily while the deployment
    behind it could be gone. Only comparison distinguishes them, so this probes
    twice, spaced.

    NOTHING PERSISTS BETWEEN CRON RUNS. Both reads happen inside one run, six
    hours apart being both useless (any cache TTL is shorter) and a state store
    this monitor deliberately does not have.

    The advance is measured against the gap we ASKED FOR, not against wall time,
    so the judgement is the same whether sleep is time.sleep or a test's no-op.
    A live deployment builds the second response at least gap_s after the first,
    because that is how long the monitor waited before asking for it.
    """
    before = _served_at_of(first)
    if before is None:
        return Result(
            "production:served_at", FAIL, "/api/status carries no usable served_at to compare"
        )
    sleep(gap_s)
    res, detail = _fetch_retrying(fetch, status_url, sleep)
    if res is None:
        # The first probe already proved reachability, so a second one failing
        # seconds later is not a cold deployment; it is one answering
        # inconsistently, which is worth a look on its own.
        return Result(
            "production:served_at", FAIL, f"second /api/status probe unreachable ({detail})"
        )
    try:
        second = json.loads(res.content)
    except (ValueError, UnicodeDecodeError) as exc:
        return Result("production:served_at", FAIL, f"second probe non-JSON ({_sanitize(exc)})")
    after = _served_at_of(second)
    if after is None:
        return Result("production:served_at", FAIL, "second probe carries no usable served_at")

    advance = after - before
    required = gap_s * PRODUCTION_REPLAY_MIN_ADVANCE_RATIO
    if advance < required:
        return Result(
            "production:served_at",
            FAIL,
            f"served_at advanced {advance:.1f}s across two probes {gap_s:.0f}s apart, under the "
            f"{required:.1f}s floor. The deployment is not building these responses: a cache or "
            "proxy in front of it is replaying one, or its clock stepped backwards.",
        )
    return Result("production:served_at", PASS, f"served_at advanced {advance:.1f}s between probes")


def check_production(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    status_url: str | None,
    *,
    skip: bool = False,
    stale_s: float = PRODUCTION_FEED_STALE_S,
    fail_s: float = PRODUCTION_FEED_FAIL_S,
    upstream_subway_headers: dict[str, float | None] | None = None,
    upstream_njt_identity: njt_feed.IdentityReport | None = None,
    upstream_njt_refused: bool = False,
    upstream_njt_witness: njt_feed.WitnessCounts | None = None,
    upstream_njt_witness_fault: str | None = None,
    upstream_njt_downloaded_at: float | None = None,
    upstream_njt_content: str | None = None,
    upstream_untaken: frozenset[str] = frozenset(),
) -> list[Result]:
    """The production section's lines, _production's Result list: what each line is, and
    why, is said there."""
    return _production(
        fetch,
        sleep,
        now,
        status_url,
        skip=skip,
        stale_s=stale_s,
        fail_s=fail_s,
        upstream_subway_headers=upstream_subway_headers,
        upstream_njt_identity=upstream_njt_identity,
        upstream_njt_refused=upstream_njt_refused,
        upstream_njt_witness=upstream_njt_witness,
        upstream_njt_witness_fault=upstream_njt_witness_fault,
        upstream_njt_downloaded_at=upstream_njt_downloaded_at,
        upstream_njt_content=upstream_njt_content,
        upstream_untaken=upstream_untaken,
    )[0]


def _production(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    status_url: str | None,
    *,
    skip: bool = False,
    stale_s: float = PRODUCTION_FEED_STALE_S,
    fail_s: float = PRODUCTION_FEED_FAIL_S,
    upstream_subway_headers: dict[str, float | None] | None = None,
    upstream_njt_identity: njt_feed.IdentityReport | None = None,
    upstream_njt_refused: bool = False,
    upstream_njt_witness: njt_feed.WitnessCounts | None = None,
    upstream_njt_witness_fault: str | None = None,
    upstream_njt_downloaded_at: float | None = None,
    upstream_njt_content: str | None = None,
    upstream_untaken: frozenset[str] = frozenset(),
) -> tuple[list[Result], HealthReading | None]:
    """The live deployment via MONITOR_STATUS_URL (either form, see
    _resolve_status_url). Returns a line each for: reachability (FAIL on
    non-200/non-JSON/non-object), each static group's state (FAIL unless ready),
    per-feed poll freshness (PASS/WARN/FAIL on the bands above), alert-system
    degradation (WARN, escalating to FAIL past the retention horizon), the
    /healthz degraded classification, whether served_at is being built rather
    than replayed, whether the NJ Transit schedule it holds is the one its trains run
    to, whether NJ Transit route geometry is served, and two lines about
    one subway arrivals board (PRODUCTION_BOARD_STATION): whether its served content
    clock is present and within the header check's bands, and whether its
    contributors stay distinguishable when one of them is aged.

    THE LAST TWO ARE CONTRACT 6.2, and the first lines here that read what a RIDER is
    shown: every other line reads an operator surface. The second needs to know which
    feed groups are really aged, which only the upstream can say, so run_all hands in
    the per-group headers check_subway_realtime read this run as
    `upstream_subway_headers`. Without them that line cannot judge and says so. The NJ
    Transit schedule line is handed this run's own decode the same way, as
    `upstream_njt_identity`, and for the same reason, with whether the app's gate refused
    the archive it was decoded against, the two witnesses' counts over the same body
    (`upstream_njt_witness`), the type of any fault that kept them from reading it
    (`upstream_njt_witness_fault`), when that archive's download completed
    (`upstream_njt_downloaded_at`) and its content digest (`upstream_njt_content`). The
    /healthz line is handed the archives this run's own static lines refused or could not
    download (`upstream_untaken`), by static_archives' keys, for static-refresh-failing.

    THE /healthz AND served_at LINES ARE F1. Before them this section read one
    endpoint once, which let it tell that production was DEAD but never that it was
    ILL: a failed bus route index, upstream content frozen behind successful polls,
    most of the subway dark, and a cached response replaying a served_at were all
    invisible here while /api/status answered 200 with a well-formed body. The
    classification for the first three lives in /healthz beside the state it judges;
    the fourth cannot be classified from one read at all and is witnessed by
    comparison.

    SILENCE MUST BE CHOSEN, NEVER DEFAULTED. An unset MONITOR_STATUS_URL used to
    WARN-skip this entire section, which meant a completely unmonitored production
    looked the same as a healthy one: green. That is the one failure a monitor may
    never have, because it is invisible precisely when it matters. So an unset
    variable is now a FAIL, and the legitimate reasons to have no deployment to
    check (a fork, a local dispatch run) get an EXPLICIT opt-out that says so out
    loud in the summary.

    THE SECOND HALF OF THE RETURN is what production:healthz read (HealthReading), which
    run_all hands the alarm's verdict (upstream_only); None when the section read no
    classification (skipped, unset, /api/status unreadable) or /healthz gave none."""
    if skip:
        return [
            Result(
                "production", WARN, "production checks explicitly skipped (MONITOR_SKIP_PRODUCTION)"
            )
        ], None
    # .strip() in the emptiness test too: a variable set to whitespace is set as far
    # as Actions is concerned but names no deployment, and without this it would pass
    # here and then request the nonsense URL "/api/status".
    if not (status_url or "").strip():
        return [
            Result(
                "production",
                FAIL,
                "MONITOR_STATUS_URL is not set, so the deployment is UNMONITORED. Set it to the "
                "deployment base URL (for example https://your-app.up.railway.app; the full "
                "/api/status URL is accepted too) under Settings -> Secrets and variables -> "
                "Actions -> Variables. To run without a deployment on purpose, set "
                "MONITOR_SKIP_PRODUCTION=1.",
            )
        ], None
    url = _resolve_status_url(status_url)
    res, detail = _fetch_retrying(fetch, url, sleep)
    if res is None:
        return [Result("production:status", FAIL, f"/api/status unreachable ({detail})")], None
    try:
        data = json.loads(res.content)
    except (ValueError, UnicodeDecodeError) as exc:
        return [Result("production:status", FAIL, f"/api/status non-JSON ({_sanitize(exc)})")], None
    if not isinstance(data, dict):
        # Valid JSON but not an object (null, a list, a bare number/string from a
        # proxy or error page). Fail only this line rather than letting the later
        # data.get(...) raise and abort the whole run, discarding every other
        # check's Result.
        return [Result("production:status", FAIL, "/api/status returned non-object JSON")], None

    results = [Result("production:status", PASS, "/api/status reachable")]

    # Every static group /api/status publishes, mapped to the states that are
    # acceptable for it. ANY group outside its set is a FAIL, not just a
    # definitively "failed" one. A static group that is not ready means a whole mode
    # is dark for riders: no stops, no route lines, and for subway/PATH/ferry no
    # vehicles at all, because their pollers gate on the static being loaded.
    # "Loading" is only benign if you know it is transient, and a probe that sees it
    # cannot know that.
    #
    # A MAP RATHER THAN A TUPLE, because NJ Transit (15a) has a legitimate fourth
    # state. "not-configured" means the deployment was given no NJT credentials,
    # which is a supported configuration that makes no network call at all; failing
    # on it would paint every deployment that does not run NJT permanently red. It
    # is listed HERE, beside the group, rather than special-cased at the comparison,
    # so adding a sixth group forces the same decision explicitly.
    #
    # THIS MAP IS THE ONLY THING THAT SEES A DARK NJT LAYER. check_njt_static probes
    # the RailData API from the runner and says nothing about the deployment; when
    # the runner has no credentials it WARN-skips, and a WARN never fails a run. So
    # a production instance whose NJT credentials were revoked, or whose publication
    # is stuck, is visible in exactly one place: this line.
    static_states = {
        "subway_static": ("ready",),
        "railroad_static": ("ready",),
        "path_static": ("ready",),
        "ferry_static": ("ready",),
        "njt_static": ("ready", "not-configured"),
    }
    # ACCEPTED COST, stated so the next person knows it was chosen: a scheduled run
    # that lands inside a redeploy's warmup window now goes red where it used to go
    # yellow. That is the deliberate trade. A cold start reaches ready in seconds
    # against a warm cache, the schedule is 6-hourly, and the alternative (tolerating
    # not-ready) is exactly the blind spot this PR exists to close. If redeploy-window
    # flapping ever shows up in practice, the fix is to re-check after a delay, not to
    # go back to calling a dark system yellow.
    not_ready = [f for f, allowed in static_states.items() if data.get(f) not in allowed]
    if not_ready:
        results.append(
            Result(
                "production:statics",
                FAIL,
                "not ready: " + ", ".join(f"{f}={data.get(f)!r}" for f in not_ready),
            )
        )
    else:
        results.append(Result("production:statics", PASS, "all static groups ready"))

    # isinstance guards below: /api/status is our own modeled endpoint, but a
    # proxy or error page in front of the deployment could return a differently
    # shaped JSON object. Coercing an unexpected type to empty keeps a malformed
    # body from raising (the same crash class as the non-object guard above); the
    # empty then surfaces as the FAIL immediately below, so a wrong-shaped payload
    # is reported as a regression rather than aborting every other check.
    feeds_raw = data.get("feeds")
    feeds_map = feeds_raw if isinstance(feeds_raw, dict) else {}
    if not feeds_map:
        # A healthy running deployment always reports its live feeds here; an empty,
        # absent, or wrong-typed map means the feed cache never populated (a broken
        # startup or a payload shape change), which the "0 feeds fresh" PASS would
        # otherwise hide. That is a DEPLOY regression, not an upstream mood, so it
        # fails at once rather than aging into a threshold.
        results.append(Result("production:feeds", FAIL, "no feeds reported by /api/status"))
    else:
        # age_s is computed server-side (served_at minus that feed's last successful
        # poll), so it is already free of any clock skew between this runner and the
        # deployment. Do not recompute it here from the monitor's own clock.
        never, aged, stale, invalid = [], [], [], []
        for name, entry in sorted(feeds_map.items()):
            age = entry.get("age_s") if isinstance(entry, dict) else None
            if age is None:
                # NULL age means fetched_at is None: this feed has NEVER had a
                # successful poll (routes/status.py only computes age_s once
                # fetched_at is set). That is NOT a deploy regression, and treating
                # it as one was a false FAIL: a deployment carrying no bus API key
                # serves buses.age_s = null FOREVER, which the app explicitly
                # supports (the README promises a missing key does not take down an
                # otherwise-working map, and /healthz stays healthy on it). Failing
                # there would paint a healthy deployment red on every 6-hourly run,
                # forever, which is precisely the cry-wolf outcome the two-edge band
                # exists to prevent. It is also boot-order dependent: the same
                # upstream outage would walk PASS -> WARN -> FAIL if it began after
                # boot, so failing on it would make the verdict depend on when the
                # process happened to start. WARN, unless NOTHING has ever polled.
                never.append(name)
            elif not isinstance(age, (int, float)) or isinstance(age, bool):
                # Present but not a number: the field changed shape. A real payload
                # regression, unlike the null above.
                invalid.append(f"{name}={age!r}")
            elif age < 0:
                # A negative age means fetched_at is AHEAD of served_at: a clock step
                # or a restored backup. Without this it would pass every band and
                # read as fresh, which is the monitor going blind rather than loud.
                invalid.append(f"{name}={age}")
            elif age > fail_s:
                aged.append(f"{name}={age}")
            elif age > stale_s:
                stale.append(f"{name}={age}")
        # Every feed unpolled is a different animal from one or two: nothing has ever
        # succeeded, so the cache never populated at all, which IS a broken startup.
        nothing_ever_polled = len(never) == len(feeds_map)
        if invalid or aged or nothing_ever_polled:
            parts = []
            if nothing_ever_polled:
                parts.append("no feed has ever polled: " + ", ".join(never))
            if invalid:
                parts.append("unusable age: " + ", ".join(invalid))
            if aged:
                parts.append(f"older than {fail_s:.0f}s: " + ", ".join(aged))
            if stale:
                parts.append(f"older than {stale_s:.0f}s: " + ", ".join(stale))
            if never and not nothing_ever_polled:
                parts.append("never polled: " + ", ".join(never))
            results.append(Result("production:feeds", FAIL, "; ".join(parts)))
        elif stale or never:
            parts = []
            if stale:
                parts.append(f"older than {stale_s:.0f}s: " + ", ".join(stale))
            if never:
                parts.append("never polled: " + ", ".join(never))
            results.append(Result("production:feeds", WARN, "; ".join(parts)))
        else:
            results.append(Result("production:feeds", PASS, f"{len(feeds_map)} feeds fresh"))

    results.append(_check_production_alerts(data))
    # CONTRACT 6.3, and here rather than beside the board lines below because it is a
    # FIELD OF THE PAYLOAD ALREADY PARSED, not another read of the deployment: it costs
    # no fetch, so it cannot lengthen the request sequence
    # test_production_accepts_both_url_forms pins.
    results.append(_check_production_railroad_positions(data))
    # Another field of that payload, judged beside this run's own decode, so it costs no
    # fetch either.
    results.append(
        _check_production_njt_schedule(
            data,
            upstream_njt_identity,
            upstream_njt_refused,
            own=upstream_njt_witness,
            own_fault=upstream_njt_witness_fault,
            downloaded_at=upstream_njt_downloaded_at,
            content=upstream_njt_content,
        )
    )
    # F1. Both of these probe the deployment AGAIN, after every judgement above has
    # been made from the first payload, so a slow or flapping second probe can only
    # add a line rather than change one.
    results.append(_check_production_served_at(fetch, sleep, data, url))
    # The healthz line is handed the payload above to name from it the feeds past the app's
    # cutoff and the archives whose refresh is failing, and the railroads URL to say which
    # system; its reading rides out for the alarm's verdict.
    health, reading = _production_health(
        fetch,
        sleep,
        _resolve_health_url(status_url),
        data.get("subway_unmapped_routes"),
        status=data,
        railroads_url=_resolve_railroads_url(status_url),
        upstream_njt_refused=upstream_njt_refused,
        upstream_untaken=upstream_untaken,
    )
    results.append(health)
    # 15c, and LAST for the same reason the F1 pair comes after the payload lines:
    # it is another READ of the deployment, not another field of the one already
    # parsed. /api/status publishes nothing at all about route geometry, which is
    # exactly why nothing above could see a deployment serving no NJ Transit lines.
    results.append(
        _check_production_njt_routes(
            fetch, sleep, _resolve_njt_routes_url(status_url), data.get("njt_static")
        )
    )
    # CONTRACT 6.2, after njt-routes for the same reason: one more READ of the
    # deployment rather than a field of the payload above. The first rider-facing data
    # this monitor has ever fetched (design 4.5 records that it read /api/status,
    # /healthz and /api/njt-routes and no board or vehicle payload at all). Fetched ONCE
    # and handed to both lines, so the two judge the same body and cannot disagree
    # because the board moved between two reads.
    board, board_problem = _fetch_production_board(fetch, sleep, _resolve_board_url(status_url))
    results.append(_check_production_board_clock(board, board_problem))
    results.append(
        _check_production_board_contributors(board, board_problem, upstream_subway_headers)
    )
    return results, reading


def _check_production_alerts(data: dict) -> Result:
    """The alerts line: WARN while a down system's alerts are still being carried
    forward, FAIL once that carry-forward has stopped protecting riders.

    A degraded alert system is normally NOT urgent: the backend retains the down
    system's last-known alerts, so riders keep seeing them and the outage is covered.
    Two things end that grace, and both are a FAIL:

      1. retained_since older than PRODUCTION_ALERT_RETENTION_MAX_S. Past that
         horizon the backend has dropped the retained alerts, so the coverage the
         WARN was predicated on is gone and riders now see nothing for that system.
      2. A degraded system whose last successful decode (fresh_at) is older than the
         same horizon. This catches a system that is failing without ever having
         established a retention clock.

    Ages are computed against the payload's own served_at, NOT this runner's clock:
    fresh_at and retained_since are stamped by the deployment, so mixing in the
    monitor's clock would fold host skew into a 30 minute threshold.

    THE POLL-LEVEL AGE IS CHECKED FIRST, and the reason has CHANGED. It used to be
    that the per-system map could not be trusted at all during a total outage:
    pollers._refresh_alerts recorded the poll error and RETURNED before touching
    `health`, so every per-system field stayed frozen at its last healthy value,
    degraded_systems came back empty, and a total outage read PASS off the per-system
    data alone. C1 fixed that at the source; the app now marks every system failed on
    that path, so degraded_systems is truthful during a total outage and is in fact the
    most informative thing in the payload, because it names which feeds are down.

    The ordering stays, for two reasons that survive the fix. First, the poll age DATES
    the whole payload: per-system fields describe the last poll that decoded, so
    knowing how old that poll is comes before reading anything it produced. Second it
    is defence in depth against a shape this function cannot otherwise see, a poller
    that has stopped running entirely, where every field including health is frozen by
    definition. Do not delete this check on the grounds that health is now truthful:
    health being truthful is a property of the CURRENT app, and this monitor exists
    precisely to catch a deployment that is not behaving as the current app should."""
    alerts_obj = data.get("alerts")
    if not isinstance(alerts_obj, dict):
        # The app always emits this object; a missing or wrong-typed one is a payload
        # regression, and returning PASS here would report health we never checked.
        return Result("production:alerts", FAIL, "no alerts object reported by /api/status")
    degraded_raw = alerts_obj.get("degraded_systems")
    degraded = degraded_raw if isinstance(degraded_raw, list) else []
    systems_raw = alerts_obj.get("systems")
    systems = systems_raw if isinstance(systems_raw, dict) else {}

    # POLL-LEVEL first: it dates every per-system field below, and it is the one signal
    # that still moves if the poller has stopped entirely. Same two-edge band as the
    # feeds, for the same anti-flapping reason.
    poll_age = alerts_obj.get("age_s")
    if poll_age is None:
        # NEVER POLLED. On its own this is a warming deployment, which is why it warns.
        # But a never-polled index whose systems are ALL degraded is not warming, it is
        # a deployment that has never once reached an alert feed: a revoked key, a DNS
        # failure, rotated upstream URLs. That cannot heal on its own and must not sit
        # at WARN forever. (This escalation only fires on a payload the post-C1 app
        # produces; an older deployment reports no per-system errors here and still
        # warns, so it cannot raise a false alarm during a rollout.)
        if degraded and len(degraded) == len(systems) and systems:
            return Result(
                "production:alerts",
                FAIL,
                "alerts have never polled AND every system is degraded ("
                + ", ".join(str(s) for s in sorted(degraded))
                + "), so this deployment has never reached an alert feed",
            )
        return Result("production:alerts", WARN, "alerts have never polled")
    if isinstance(poll_age, (int, float)) and not isinstance(poll_age, bool):
        if poll_age < 0 or poll_age > PRODUCTION_FEED_FAIL_S:
            # The message names the per-system detail rather than telling the operator
            # to distrust it. Before C1 the health map really was frozen here and the
            # message said so; now it is truthful and is the fastest route to WHICH
            # feeds are down, so pointing away from it was actively unhelpful.
            detail = (
                f"alerts poll is {poll_age}s old (past {PRODUCTION_FEED_FAIL_S:.0f}s), so the "
                "alert index is not being refreshed"
            )
            if degraded:
                detail += "; degraded: " + ", ".join(str(s) for s in sorted(degraded))
            return Result("production:alerts", FAIL, detail)
    else:
        return Result("production:alerts", FAIL, f"alerts age_s is unusable ({poll_age!r})")

    served_at = data.get("served_at")
    horizon = PRODUCTION_ALERT_RETENTION_MAX_S
    expired = []
    if isinstance(served_at, (int, float)) and not isinstance(served_at, bool):
        for name, health in sorted(systems.items()):
            if not isinstance(health, dict):
                continue
            retained_since = health.get("retained_since")
            fresh_at = health.get("fresh_at")
            if isinstance(retained_since, (int, float)) and not isinstance(retained_since, bool):
                if served_at - retained_since > horizon:
                    expired.append(f"{name} retained {served_at - retained_since:.0f}s")
                    continue
            if name in degraded:
                if fresh_at is None:
                    # Degraded AND never successfully decoded: broken since process
                    # start, so there are no retained alerts to protect riders and no
                    # retention clock either. The isinstance guard below would skip
                    # exactly this case, leaving it permanently WARN and unable to
                    # ever escalate, which is the worst state to be lenient about.
                    expired.append(f"{name} has never decoded")
                elif (
                    isinstance(fresh_at, (int, float))
                    and not isinstance(fresh_at, bool)
                    and served_at - fresh_at > horizon
                ):
                    expired.append(f"{name} last decoded {served_at - fresh_at:.0f}s ago")
    elif degraded:
        # No skew-free way to age the deployment's timestamps, so the escalation
        # cannot be assessed. Say so rather than implying it was checked and passed.
        return Result(
            "production:alerts",
            WARN,
            "degraded alert systems (" + ", ".join(str(s) for s in degraded) + "); "
            "served_at missing so the retention horizon could not be checked",
        )

    if expired:
        return Result(
            "production:alerts",
            FAIL,
            f"alert coverage lost (past the {horizon:.0f}s retention horizon): "
            + ", ".join(expired),
        )
    if degraded:
        names = ", ".join(str(s) for s in degraded)
        return Result(
            "production:alerts", WARN, "degraded alert systems (alerts still retained): " + names
        )
    return Result("production:alerts", PASS, "no degraded alert systems")


# ---------------------------------------------------------------------------
# Production: the position ladder's counts (contract 6.3)
# ---------------------------------------------------------------------------

# Railroad system names safe to print, for the reason _SAFE_ROUTE_ID_RE gives below:
# railroad_positions' keys arrive from the same operator-pasted URL and this detail is
# rendered as markdown in $GITHUB_STEP_SUMMARY. What matches is named, what does not is
# counted. "LIRR" and "MNR" are four characters; this is wide, not tight.
#
# ITS OWN NAME, THOUGH THE PATTERN EQUALS _SAFE_ROUTE_ID_RE's TODAY, because the two
# describe different populations: NJ Transit route ids and railroad system keys widen for
# different reasons, and one constant would make widening either one widen both silently.
#
# \Z, NOT $, AND THAT IS THE WHOLE POINT OF THE ANCHOR. Python's $ also matches just
# BEFORE a final newline, so "LIRR\n" matched a pattern written to mean "four safe
# characters and nothing else" and was interpolated verbatim into the detail. One raw
# newline breaks a GitHub-flavored markdown table mid-cell and corrupts every row after
# it, and format_lines' one-line-per-check promise with it, so the escape hatch this
# pattern exists to close was open on any key an operator-pasted URL chose to end with a
# newline. \Z matches at the end of the string and nowhere else. THE SAME HOLE WAS OPEN
# IN _SAFE_ROUTE_ID_RE AND _SAFE_GROUP_RE, both of which PREDATE this branch and are
# therefore live in production:njt-routes and the board-contributor line today; the
# 6.3 whole-branch review found all three and this commit closes all three.
_SAFE_RAILROAD_SYSTEM_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}\Z")

# The ladder's five rungs in the order section 3.4 puts them, which is the order the
# detail prints and the order models.PositionSteps declares.
_LADDER_RUNGS = ("reported", "estimated", "qualified", "placed", "suppressed")

# How many systems the detail may NAME before the rest are only counted, the way an
# unprintable name already is. The safe pattern above bounds each name at 16 characters
# but NOT the number of them, and a system's phrase runs about 35 bytes, so a payload
# with 20,000 well-formed blocks writes a ~700 KB detail as one summary-table row.
# GitHub caps a job summary at 1 MiB per step and DROPS everything past the cap, so that
# one row would suppress the whole table, FAIL rows about that same deployment included.
# A monitor that a malformed payload can silence is worse than a truncated line.
#
# TEN, because the deployment serves one block per railroad it polls and
# feeds.RAILROAD_FEED_URLS holds two (LIRR, MNR). Five times the real number means no
# honest publication reaches this cap and no real run is ever truncated by it, so a
# detail that says "N more" is itself the signal that the payload is not the
# deployment's.
#
# THIS IS ONE INSTANCE OF A CLASS, not the whole of it. production:feeds joins the
# /api/status feed keys (contract_monitor.py:2356-2371) and production:alerts joins the
# degraded system names (contract_monitor.py:2526, 2538) from the same operator-pasted
# URL with the same absence of a count cap. Those predate this branch and are left as
# they are; this is the instance the 6.3 branch review reached.
_MAX_NAMED_SYSTEMS = 10


def _check_production_railroad_positions(data: dict) -> Result:
    """How many railroad trains the deployment is drawing, and how many it is withholding.

    THE BLIND SPOT THIS CLOSES. Contract 6.3 stopped the map drawing an LIRR train whose
    own GPS fix is over ten minutes old and whose predictions are no better, and on the
    committed capture that is 24 of 68 trains. Every existing line would call that
    deployment healthy, and correctly: the feeds decode (railroad-realtime), the headers
    are fresh (production:feeds), the statics are ready. The trains are simply not there.
    An operator reading this summary should not have to open the map to learn that a
    quarter of a railroad went unshown, so the counts ride every arm of this line, the way
    production:njt-routes carries "12 routes, 8214 points" whether it passes or warns.

    NO COUNT WARRANTS A WARN, AND THAT IS A DECISION RATHER THAN AN OMISSION. The obvious
    candidate is `suppressed > 0`, and it is wrong: 24 withheld trains is what the
    committed evening looks like with nothing wrong at all, so that band would warn on
    every run and this file's opening rule is that a monitor which flaps gets muted. The
    next candidate, a system drawing nothing while withholding something, is untested
    rather than safe: a thin overnight LIRR is exactly the shape that produces it, and
    _HEALTH_CODE_NOTES["observations-qualified"] already records that a sparsely served
    LIRR can have every prediction past 600 s with nothing wrong. Nobody knows this
    distribution yet. Open question 1 of docs/reviews/audit-2026-09-05.md asks for a week
    of deployed measurement of how old LIRR's predictions are when nothing is wrong, and
    the honest band is the one that week hands back. Until then this line is detection and
    not severity, which is the rule production:njt-routes already states for itself, and
    the railroads keep their existing severity elsewhere: railroad-realtime fails on a feed
    that will not decode, and production:healthz carries observations-qualified.

    SO IT NEVER FAILS. There are four non-PASS arms, all WARN, and they divide into two
    kinds. THE PAYLOAD IS NOT THERE TO READ, which is a fact about the deployment rather
    than about the railroads: railroad_positions absent or null (a release older than
    6.3), not a mapping at all (a proxy or an error page answering in the deployment's
    place), or an empty mapping (models.py defaults it, and a deployment that has not yet
    completed a railroad poll serves {}, each block keeping its last known counts through
    a failed poll). THE PAYLOAD IS THERE AND PART OF IT WILL NOT PRINT, which is the
    fourth arm and is NOT about the payload being missing: a block whose counts read fine
    can still sit under a system key the safe pattern rejects, and a key that reads fine
    can still carry counts that are not five non-negative ints (a rung missing, a
    negative, a bool, or 27 served as the string "27"). Either one WARNs while every
    other system's counts are still printed in the same detail. None of the four is worth
    an exit code.
    """
    name = "production:railroad-positions"
    positions = data.get("railroad_positions")
    if positions is None:
        return Result(
            name, WARN, "/api/status served no railroad_positions (a release older than 6.3)"
        )
    if not isinstance(positions, dict):
        return Result(name, WARN, f"railroad_positions is unusable ({type(positions).__name__})")
    if not positions:
        return Result(
            name, WARN, "railroad_positions is empty: no railroad has completed a poll yet"
        )

    named: list[str] = []
    unprintable = 0
    unusable: list[str] = []
    for system in sorted(positions):
        if not _SAFE_RAILROAD_SYSTEM_RE.match(str(system)):
            # Counted, never quoted. See _SAFE_RAILROAD_SYSTEM_RE.
            unprintable += 1
            continue
        steps = positions[system]
        counts = [steps.get(rung) for rung in _LADDER_RUNGS] if isinstance(steps, dict) else []
        # The length is checked as well as the values: all() of an empty list is True, so
        # a block that is not a mapping at all would otherwise read as five good counts.
        if len(counts) != len(_LADDER_RUNGS) or not all(
            isinstance(n, int) and not isinstance(n, bool) and n >= 0 for n in counts
        ):
            unusable.append(str(system))
            continue
        drawn = "/".join(str(n) for n in counts[:4])
        named.append(f"{system} {drawn} drawn, {counts[4]} not shown")

    # ONE BUDGET ACROSS BOTH LISTS, spent on the counts first and on the unusable names
    # with what is left, because both are wire-supplied and either one alone can run to
    # 20,000 entries. APPLIED AFTER EVERY BLOCK IS CLASSIFIED, so the cap changes what
    # the detail PRINTS and never what the line SAYS: the status below is still read off
    # the full `unusable` list, and a bad block past the cap still WARNs.
    shown = named[:_MAX_NAMED_SYSTEMS]
    shown_unusable = sorted(unusable)[: _MAX_NAMED_SYSTEMS - len(shown)]
    over = (len(named) - len(shown)) + (len(unusable) - len(shown_unusable))

    parts = list(shown)
    if over:
        parts.append(f"{over} more not named (over the {_MAX_NAMED_SYSTEMS} name cap)")
    if unprintable:
        parts.append(f"{unprintable} with an unprintable system name")
    if shown_unusable:
        parts.append("unusable counts: " + ", ".join(shown_unusable))
    summary = "; ".join(parts)
    if unprintable or unusable:
        return Result(name, WARN, summary)
    return Result(name, PASS, summary)


# The counts /api/status publishes for NJ Transit's last decode (models.NjtFeedHealth).
# MIRRORED as literals for the reason PRODUCTION_HEALTH_CODES is, and held to the app's by
# a test for the reason that tuple is: a count the app renamed must be missed here, and
# must not be missed in CI. The first two are the ones the verdict is read from.
_NJT_VERDICT_COUNTS = ("checked", "number_mismatches")
_NJT_OTHER_COUNTS = ("joined", "no_identity", "repeated_identity")


def _is_count(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


# How pollers._witness_fault opens the fault of the step that withholds names, the second of
# its two (the first is "the witness could not count"). The app's own words, so a change to
# them is a change this line must be told about; tests pin both.
_WITHHOLD_FAULT = "the witness could not withhold"


def _check_production_njt_schedule(
    data: dict,
    fresh: njt_feed.IdentityReport | None,
    refused: bool = False,
    *,
    own: njt_feed.WitnessCounts | None = None,
    own_fault: str | None = None,
    downloaded_at: float | None = None,
    content: str | None = None,
) -> Result:
    """production:njt-schedule: the worse of its two arms' verdicts, the mismatch count's
    (_judge_production_njt_schedule) and the two witnesses' (_judge_production_witnesses),
    with the second's clauses after the first's detail; and where production's witnesses
    faulted on its last decode, a WARN that says what the fault cost.

    THE WITNESS ARM (Claude's pass on PR #165, item 2, on the review round's F1). In
    2026-11-03's shapes, trip ids or stop ids the held schedule lacks, nothing production
    can check contradicts it: a trip id it lacks joins nothing, and a trip whose stop ids
    moved still carries its number. So the mismatch arm alone PASSes on such a production
    (the stop ids moved, the trip ids kept) or WARNs (the trip ids replaced too), and never
    FAILs, so the line could not say the refresh did not take for the shape the witnesses
    were built to see. The witness arm reads production's MISS and stop counts as the
    mismatch arm reads its mismatch count, row for row, and its FAIL ends its opening as the
    mismatch arm's does, with whether this run vouches for its download (_vouches, one
    function for both arms; ruling L, Claude's fifth pass on PR #165, item 2 (a)), which is
    why this run's own witness read is handed to both.

    THE LINE SAYS WHAT IT READ AND INSTRUCTS NOTHING (ruling L, Ben's decision, 2026-12-11).
    A cold start for NJ Transit's refresh is Ben's recorded decision, and no line of this
    monitor stands in for it: five review rounds and five outside reviews each found a way
    for the line's words, as last restated, to send a cold start onto a publication a
    working worker was keeping out. So a FAIL says the refresh did not take, whether this
    run vouches for its download, and the two instants and two contents a decision reads
    (_fail_times), and the README's runbook is where what weighs against a cold start is
    named.

    NO HOLD OF ITS OWN, as the mismatch arm has none: it sets one reading beside another
    made in the same minutes. A FAIL read in the minute before production's own check
    promotes the publication prints the two instants that show it (_fail_times).

    `content` IS THIS RUN'S DOWNLOAD'S DIGEST (Claude's second pass on PR #165, item 2), as
    archive_identity computes the content njt-static prints, or None where there was no
    download or zipfile could not open it. Equal to the content production holds, either
    arm's FAIL is a WARN, since nothing differs between the two schedules
    (_one_publication), and every FAIL prints it beside production's, after the two
    instants.

    A WITNESS FAULT ALARMS NOWHERE ELSE (Release 2, Step 2; the review round's F7). The app
    keeps it from costing a rider anything (njt_feeds.witness_error, condition 6), and so it
    raises no code; this line reads njt_feeds already, so it carries it: a PASS becomes a
    WARN, and any verdict says why, the app's own words only where they render as
    themselves. THE TWO FAULTS READ DIFFERENTLY (item 8). "could not count" means no count
    was made and the MISS and stop runs did not move, so the refresh's evidence for
    2026-11-03's shape is off; "could not withhold" means the counts were made and the runs
    moved, and what failed is the rider's side: the last-stop names the stop witness marks
    were not withheld. Production's counts are published for the second, so the witness arm
    reads them."""
    result = _judge_production_njt_schedule(data, fresh, refused, downloaded_at, content, own)
    witnesses = _judge_production_witnesses(
        data, fresh, own, refused, downloaded_at, own_fault, content
    )
    if witnesses is not None:
        status, said_by_witnesses = witnesses
        result = Result(
            result.name,
            _worst([result.status, status]),
            f"{result.detail}; {said_by_witnesses}",
        )
    health = data.get("njt_feeds")
    error = health.get("witness_error") if isinstance(health, dict) else None
    if error is None:
        return result
    said = (
        f"'{error}'"
        if isinstance(error, str) and _SAFE_REFRESH_ERROR_RE.match(error)
        else "an error this monitor does not quote"
    )
    # Told apart by the app's own opening words, read whether or not the rest is quotable;
    # anything else, a fault this monitor does not know included, keeps the counting clause.
    if isinstance(error, str) and error.startswith(_WITHHOLD_FAULT):
        clause = (
            "production's witnesses counted its last decode and moved its MISS and stop runs, "
            f"but could not withhold (njt_feeds.witness_error: {said}), so the last-stop names "
            "the stop witness marks were not withheld and a refuted or unjoined train may "
            "still carry the held table's name"
        )
    else:
        clause = (
            f"production's witnesses read nothing on its last decode (njt_feeds.witness_error: "
            f"{said}), so its MISS and stop runs are not moving"
        )
    status = WARN if result.status == PASS else result.status
    return Result(result.name, status, f"{result.detail}; {clause}")


def _production_witness_counts(health: object) -> njt_feed.WitnessCounts | None:
    """Production's two witnesses' counts off njt_feeds, or None where they say nothing: any
    of the seven absent (a release before Step 2), null (a failed poll, a witness that could
    not count, a report with no body) or not a count, or counts no decode could make, a part
    larger than its whole (the mismatch arm refuses more mismatches than trips checked for
    the same reason). None leaves the line exactly as the mismatch arm has it."""
    if not isinstance(health, dict):
        return None
    counts: dict[str, int] = {}
    for key in njt_feed.WITNESS_COUNT_KEYS:
        value = health.get(key)
        if not _is_count(value):
            return None
        counts[key] = value
    read = njt_feed.WitnessCounts(
        running=counts["running"],
        added=counts["added"],
        missed=counts["missed"],
        absent_stop_trips=counts["absent_stop_trips"],
        absent_stop_calls=counts["absent_stop_calls"],
        measured_pairs=counts["measured_pairs"],
        fast_pairs=counts["fast_pairs"],
    )
    if (
        read.added + read.missed > read.running
        or read.absent_stop_trips > read.running
        or read.absent_stop_trips > read.absent_stop_calls
        or read.fast_pairs > read.measured_pairs
    ):
        return None
    return read


def _miss_named(prod: njt_feed.WitnessCounts, own: njt_feed.WitnessCounts | None) -> str:
    """The MISS witness by production's counts, and this run's beside them where it has any.
    Every value printed is a count read through _is_count or one of this run's own."""
    beside = (
        f"; {own.missed} of {own.running} against the schedule this run downloaded"
        if own is not None
        else ""
    )
    return (
        f"the MISS witness ({prod.missed} of {prod.running} running trains carry a trip id "
        f"production's schedule lacks and are not marked ADDED{beside})"
    )


def _stop_named(prod: njt_feed.WitnessCounts, own: njt_feed.WitnessCounts | None) -> str:
    """The stop witness by production's counts, and this run's beside them where it has
    any. The speed is the decoder's own mark, a number of this code's, not the wire's."""
    beside = (
        f"; {own.absent_stop_trips} trips and {own.fast_pairs} of {own.measured_pairs} pairs "
        "against the schedule this run downloaded"
        if own is not None
        else ""
    )
    return (
        f"the stop witness ({prod.absent_stop_trips} trips call at a stop id production's "
        f"schedule lacks, {prod.fast_pairs} of {prod.measured_pairs} measured pairs above "
        f"{njt_feed.STOP_SPEED_KMH:.0f} km/h{beside})"
    )


def _judge_production_witnesses(
    data: dict,
    fresh: njt_feed.IdentityReport | None,
    own: njt_feed.WitnessCounts | None,
    refused: bool,
    downloaded_at: float | None,
    own_fault: str | None = None,
    content: str | None = None,
) -> tuple[str, str] | None:
    """production:njt-schedule's witness arm (Claude's pass on PR #165, item 2): its verdict
    and its clauses, or None when it says nothing, which leaves the line as the mismatch arm
    has it.

    PRODUCTION PAST THE CODE'S THRESHOLD, each witness on its own: the MISS witness where
    njt_feed.miss_meets_code holds of production's counts, the stop witness where
    njt_feed.stop_past_threshold does (its share arm with item 3's floor of five fast
    pairs). A witness production is not past says nothing.

    THIS RUN'S OWN DECODE FIRST, asked what the mismatch arm asks of it before that arm sets
    anything beside production (the second review round's F2), so this arm cannot say the
    refresh did not take on a decode the mismatch arm would set nothing beside:

      * no decode, a decode that cannot judge (can_judge_schedule) or one that checked less
        than half of what it joined (mostly_checked): nothing to set beside it, WARN, saying
        why in the mismatch arm's words;
      * a decode that disagrees with its own schedule (schedule_disagrees): NJ Transit at
        odds with itself, WARN, for every witness production is past;
      * a clean decode whose witnesses could not read the feed: nothing to set beside it,
        WARN, naming the fault's type (_njt_realtime keeps it, F12).

    ONLY A CLEAN DECODE READS ITS WITNESSES, which were read off the same body against the
    stops a generation of the schedule this run downloaded serves, the table production's
    witnesses read (_njt_served_stops, F1). Each witness production is past is then one of:

      * this run's own read past: WARN, NJ Transit at odds with itself, and a cold start
        would load a schedule the trains are not on either. For the MISS witness, njt_feed.
        MISS_RUN_MIN misses that are not ADDED, its trigger; for the stop witness,
        stop_past_threshold, whose trigger and threshold are one;
      * the stop witness's own read that cannot say (F3): neither past nor what would end a
        stop run in the app (njt_feed.stop_run: a trip at an absent stop id, no measured
        pair, or at or past a quarter on fewer than five fast pairs): nothing to set beside
        it, WARN;
      * this run under, and the app's gate refuses the download: WARN, in the mismatch
        arm's words, since a cold start onto it would serve no NJ Transit;
      * this run under, and production's counts decoded under another generation than the
        one it holds (_counts_of_another_generation, F8): WARN, since the counts describe a
        schedule production no longer holds;
      * this run under, and production holding the very publication this run downloaded
        (_one_publication, Claude's second pass on PR #165, item 2): WARN, since the two
        reads differ by the feed's own movement between them;
      * this run under: FAIL, "the refresh did not take", naming the witness, both sides'
        counts and what the refresh last did (_refresh_did_not_take, or the old opening
        against a production publishing none), its opening ending with whether this run
        vouches for its download (_vouches), then _fail_times' two instants and two
        contents.

    The three rows before the FAIL are asked in that order, the first that applies naming
    itself (item 2): each is a row where nothing differs or nothing is known.

    THE INTERLOCK IS NO ROW (ruling L, Claude's fifth pass on PR #165, item 2 (c), on the
    fifth review round's F3 and the outside review's replay of it). Until then a download
    the interlock would hold back, asked beside production at its strongest, turned this
    FAIL into a WARN, so where production was past a witness's threshold and this run could
    not vouch, the line and production:healthz both WARNed, the monitor exited 0 and no push
    was sent, where the mismatch arm stayed loud in the same case. Now the witness arm does
    as the mismatch arm does: production past and this run under on a clean decode is a
    FAIL whether or not this run vouches, and the clause _vouches gives says which. So the
    fourth outside review's first case (production 4 checked, this run 5 of 8 with 3
    missed) is a FAIL that does not vouch, and so are the two that were costs while the row
    stood, the same four trains missing from both schedules in both bodies (4 beside 4,
    ruling E's) and a production that checks none (86 of 90 missed) beside this run's 3
    (ruling I's): nothing is withheld from them now, so they are costs no longer.

    Each row is one clause naming every witness that reads so; the arm's verdict is the
    worst of them. A fault in this run's own witness read never crashes the run."""
    if data.get("njt_static") == "not-configured":
        return None
    prod = _production_witness_counts(data.get("njt_feeds"))
    if prod is None:
        return None
    past: list[tuple[str, Callable[[njt_feed.WitnessCounts, njt_feed.WitnessCounts | None], str]]]
    past = []
    if njt_feed.miss_meets_code(prod):
        past.append(("miss", _miss_named))
    if njt_feed.stop_past_threshold(prod):
        past.append(("stop", _stop_named))
    if not past:
        return None
    why: str | None = None
    if fresh is None:
        why = "it made no decode against a schedule"
    elif not njt_feed.can_judge_schedule(fresh.checked) or not njt_feed.mostly_checked(
        fresh.joined, fresh.checked
    ):
        why = f"its own decode checked {fresh.checked} of {fresh.joined} joined"
    elif njt_feed.schedule_disagrees(fresh.counts()["number_mismatches"], fresh.checked):
        # The trains contradict the schedule this run downloaded minutes ago, so whatever its
        # witnesses read of that schedule, a cold start would load one the trains disagree
        # with too: the mismatch arm's WARN, for every witness.
        named = " and ".join(name(prod, own) for _, name in past)
        return WARN, (
            "NJ Transit's realtime feed disagrees with its own schedule by this run's decode "
            f"({fresh.counts()['number_mismatches']} of {fresh.checked} against the schedule "
            "this run downloaded), so a cold start would load one that disagrees too: "
            f"production past the code's threshold by {named}"
        )
    elif own is None:
        why = (
            f"its own witnesses could not read the feed ({own_fault})"
            if own_fault is not None
            else "its own witnesses read nothing"
        )
    if fresh is None or own is None or why is not None:
        named = " and ".join(name(prod, None) for _, name in past)
        return WARN, (
            f"production past the code's threshold by {named}; this run has nothing to set "
            f"beside it ({why}), so it cannot say whether the refresh did not take or NJ "
            "Transit is at odds with itself"
        )
    reads = {
        # THE MISS WITNESS AS RULED: under its trigger is under (ruling B on the second review
        # round's F3, kept; Claude's second pass on PR #165, item 6). One or two misses on a
        # clean decode is a measurement, where each of the stop witness's cannot-say cases
        # below is no measurement or a sign against the download itself; a process started on
        # that download starts no MISS run and cannot meet the code. So this run at three or
        # more is NJ Transit at odds with itself (WARN); at two or fewer, with production past
        # the code, the refresh did not take (FAIL). And where the stop witness is the one
        # under, this run missing three or more is a FAIL that does not vouch for its
        # download (_vouches, beside production at its strongest, rulings E and I); where
        # the MISS witness is, so is this run leaving any call at a stop id its schedule
        # lacks (ruling N) or its own stop witness past (the monitor's own addition).
        "miss": _OWN_PAST if own.missed >= njt_feed.MISS_RUN_MIN else _OWN_UNDER,
        "stop": _own_stop_read(own),
    }
    cannot = " and ".join(name(prod, own) for key, name in past if reads[key] == _OWN_CANNOT_SAY)
    at_odds = " and ".join(name(prod, own) for key, name in past if reads[key] == _OWN_PAST)
    under = " and ".join(name(prod, own) for key, name in past if reads[key] == _OWN_UNDER)
    verdicts: list[str] = []
    clauses: list[str] = []
    if cannot:
        verdicts.append(WARN)
        clauses.append(
            f"production past the code's threshold by {cannot}; this run has nothing to set "
            "beside it (its own stop witness cannot say: it would neither start a stop run in "
            "the app nor end one), so it cannot say whether the refresh did not take or NJ "
            "Transit is at odds with itself"
        )
    if at_odds:
        verdicts.append(WARN)
        clauses.append(
            "NJ Transit's realtime feed is at odds with its own schedule, so a cold start would "
            f"load a schedule the trains are not on either: {at_odds}"
        )
    # THE ROWS THAT TURN THIS ARM'S FAIL INTO A WARN, in item 2's order (Claude's second pass on
    # PR #165), the first that applies naming itself, each a row where nothing differs or
    # nothing is known. The interlock is not one of them since ruling L (the docstring's): a
    # download this run cannot vouch for is still the refresh not taking, so it FAILs, and
    # _vouches says it does not vouch and why.
    if under and refused:
        verdicts.append(WARN)
        clauses.append(
            f"production's schedule is not the one NJ Transit's trains run to, by {under}, and "
            "the app's gate refuses that publication (njt-static), so a cold start would serve "
            "no NJ Transit: wait for one it accepts"
        )
    elif under and _counts_of_another_generation(data):
        verdicts.append(WARN)
        clauses.append(
            "production's last poll read its schedule as not the one NJ Transit's trains run "
            f"to, by {under}, but {_ANOTHER_GENERATION}"
        )
    elif under and content is not None and _one_publication(data, content):
        verdicts.append(WARN)
        clauses.append(
            "production's last poll read its schedule as not the one NJ Transit's trains run "
            f"to, by {under}, but {_same_publication(content)}"
        )
    elif under:
        verdicts.append(FAIL)
        took = _refresh_did_not_take(data)
        vouch = _vouches(fresh, own)
        times = _fail_times(data, downloaded_at, content)
        if took is None:
            # A production that publishes no refresh fields keeps the opening it had, which
            # says what it reads and instructs nothing, and then the same clause.
            clauses.append(
                f"production's schedule is not the one NJ Transit's trains run to, by {under}; "
                f"{vouch}; {times}"
            )
        else:
            clauses.append(
                "the refresh did not take: production's schedule is not the one NJ Transit's "
                f"trains run to, by {under}, and {took}; {vouch}; {times}"
            )
    return _worst(verdicts), "; ".join(clauses)


def _interlock_would_hold(fresh: njt_feed.IdentityReport, own: njt_feed.WitnessCounts) -> bool:
    """Whether the app's interlock would hold this run's download back beside production read
    at its strongest (Claude's fourth pass on PR #165, ruling I): njt_feed.interlock_holds_back
    ITSELF, never a copy of its rule, asked with the live side as this run's own decode has
    it at its best (this run's checked, no mismatch, no miss, no call at a stop id its
    schedule lacks) and this run's own decode of its download as the candidate (its checked
    and mismatches, and its witnesses' missed and calls at stop ids its schedule lacks).

    THE STOP QUESTION IS RULING N'S COUNTS (Claude's sixth pass on PR #165, in place of
    ruling M's verdicts): the rule compares the calls each side leaves at stop ids its
    schedule lacks, so asked with the live side's 0 it holds back a download that leaves any
    such call, a station under the stop witness's threshold included (stop 54 lost: 4
    calls). Whether this run's own stop witness is past its threshold is no longer the
    rule's question, and is not asked here: _vouches asks it beside this one, as the
    monitor's own addition (ruling N (c), for the fifth review round's F12), so that this
    function answers only what the worker would do.

    ONE QUESTION, BOTH ARMS, asked through _vouches alone: whether this run vouches for its
    download is the clause every FAIL of the line ends its opening with (ruling L, Claude's
    fifth pass on PR #165), by the same words of the same rule on either arm.

    WHY IT IS ASKED. The worker promotes a download only where the rule does not hold it
    back, and a cold start has no interlock (the README's runbook), so a download the rule
    holds back is one the line must not call vouched for. Reproduced by Claude (the second
    pass's item 1): production one stop id short (42 trips at it, 0 missed) beside a
    download lacking three of the feed's trip ids, which the worker held back.

    WHY PRODUCTION'S COUNTS ARE NOT READ. The worker sets the live decode against the
    candidate's on ONE trip-update body, and production's counts are all of another, its
    last poll. Ruling E (Claude's third pass on PR #165, item 2) set production's missed to
    0 for that reason; ruling I does the same for its checked and number_mismatches, and
    ruling N for its calls at absent stop ids. Read off production, a production behind or
    unable to judge was a live side the rule holds nothing back from, so this run's three
    misses read as vouched for beside it (the fourth outside review's first case: production
    4 checked, this run 5 of 8 with 3 missed); and read off production's calls, a
    production already short a station would let a download short the same station, or
    another with no more calls, read as vouched for. On this run's own body the strongest
    live side the worker could hold is this run's own decode in step, missing none and
    leaving no call at an absent stop id (under the committed schedule the committed capture
    reads 0, ruling N (a)), so: this run missing MISS_RUN_MIN or more that are not ADDED, or
    leaving one call or more at a stop id its schedule lacks, is held back, whatever
    production's counts read.

    WHAT IT COSTS IS A CLAUSE, NOT A VERDICT. Where the worker reading one body would promote
    (the same four trains missing from both schedules in both bodies, 4 beside 4; a
    production that checks none, 86 of 90 missed, beside this run's 3; and from ruling N a
    gap both schedules share, the same 4 calls at a stop id each lacks), the line says this
    run does not vouch, and is the FAIL it would be either way (ruling L)."""
    return njt_feed.interlock_holds_back(
        # This run's own decode at its best, not production's counts: production's are of
        # another trip-update body (rulings E and I), and the strongest live side the worker
        # could set against this download on this run's own body is one that checks what
        # this run checked, contradicts none of it and misses no train.
        live_checked=fresh.checked,
        live_mismatches=0,
        live_missed=0,
        # The live side with no call at an absent stop id, at its strongest too (ruling N,
        # Claude's sixth pass on PR #165): production's calls are of another body as its
        # misses are, and beside 0 the rule holds back a download that leaves any call at a
        # stop id its own schedule lacks, the worker's stop arm asked here.
        live_absent_calls=0,
        candidate_checked=fresh.checked,
        candidate_mismatches=fresh.counts()["number_mismatches"],
        candidate_missed=own.missed,
        candidate_absent_calls=own.absent_stop_calls,
    )


# THE TWO CLAUSES every FAIL of production:njt-schedule ends its opening with, by either arm
# (ruling L, Claude's fifth pass on PR #165, item 2 (a)): what this run says of its own
# download, decided by _vouches alone.
_VOUCHES = "this run vouches for its download"
_DOES_NOT_VOUCH = "this run does not vouch for its download: "


def _vouches(fresh: njt_feed.IdentityReport, own: njt_feed.WitnessCounts | None) -> str:
    """Whether this run vouches for its download, as the clause every FAIL of
    production:njt-schedule ends its opening with, on either arm (ruling L, Claude's fifth
    pass on PR #165, item 2 (a) and (b)): _VOUCHES, or _DOES_NOT_VOUCH and why. Asked of a
    decode both arms have already found clean and able to judge.

    IT VOUCHES where its witnesses were read, the app's interlock, asked beside production
    at its strongest (_interlock_would_hold), would not hold its download back, and its own
    stop witness is not past its threshold. By the rule, it misses fewer than three running
    trains that are not ADDED (rulings I and J) and leaves no call at a stop id its schedule
    lacks (ruling N, Claude's sixth pass on PR #165: the rule's counts, asked with the live
    side's 0). THE STOP WITNESS IS THE MONITOR'S OWN ADDITION, NOT THE RULE'S (ruling N (c),
    for the fifth review round's F12): the rule no longer reads stop_past_threshold, so a
    download past it by its share of fast pairs alone, leaving no call at an absent stop id,
    is one the worker would promote; the line still does not vouch for it, so that it never
    calls good a download whose own stop witness the witness arm would read as past (F12
    found the mismatch arm doing so in the line that read the same witness as at odds).
    Together they keep the fifth outside review's second finding closed: a download that
    restores ten trip ids, or corrects 22 train numbers, and is itself one stop short is not
    vouched for, on either arm. Where its witnesses read nothing there is no count to ask
    the rule of, so it does not vouch either: it vouches on a count, never on the absence of
    one.

    THE RULE AND THE ADDITION DECIDE, AND THE REASONS ONLY SAY WHICH HELD, each that holds,
    in this run's own counts: the rule's arms first, in its own order (interlock_holds_back:
    a decode behind its own schedule, which none reaches here, since both arms WARN on a
    decode that disagrees, but the rule has the arm and the clause can name it; calls at a
    stop id its schedule lacks; misses at Q9's trigger or more), then the addition's, a
    stop witness past its threshold. WHERE THE STOP ARM AND THE ADDITION BOTH HOLD, BOTH
    PRINT (a choice, named so it can be contested): Hoboken's 63 lost leaves 36 calls and
    puts the witness past by 36 trips, and the first reason says the worker would hold the
    download back while the second gives the trips and the share of fast pairs the addition
    read, so a reader can tell it from a download under the threshold (stop 54 lost: 4
    calls, the first alone) and from one past it by the share alone (the second alone). A
    reason is never asked in the decision's place, so the clause cannot drift from what
    decided it.

    WHAT IT SAYS DECIDES NOTHING. A cold start for NJ Transit's refresh is Ben's recorded
    decision (ruling L), and the README's runbook names a run that does not vouch for its
    download among what weighs against one: the clause is what the run read, for him to
    read."""
    if own is None:
        return _DOES_NOT_VOUCH + "its own witnesses read nothing"
    # THE MONITOR'S OWN ADDITION, NOT THE RULE'S (ruling N (c), Claude's sixth pass on PR
    # #165, for the fifth review round's F12): nor does it vouch for a download whose own stop
    # witness is past its threshold, its share of fast pairs included, which the rule no
    # longer reads.
    if not _interlock_would_hold(fresh, own) and not njt_feed.stop_past_threshold(own):
        return _VOUCHES
    mismatches = fresh.counts()["number_mismatches"]
    why: list[str] = []
    # The rule's arms in interlock_holds_back's own order, each as _interlock_would_hold
    # asks it (the live side in step, missing none, leaving no call at an absent stop id).
    if njt_feed.schedule_behind(mismatches, fresh.checked):
        why.append(
            f"its own decode is behind its schedule ({mismatches} of {fresh.checked} checked "
            "trips contradict it)"
        )
    if own.absent_stop_calls > 0:
        calls = "call" if own.absent_stop_calls == 1 else "calls"
        why.append(f"it leaves {own.absent_stop_calls} {calls} at a stop id its schedule lacks")
    if own.missed >= njt_feed.MISS_RUN_MIN:
        why.append(
            f"it lacks the trip ids of {own.missed} running trains not marked ADDED, "
            f"{njt_feed.MISS_RUN_MIN} or more"
        )
    # The addition last, beside the stop arm where both hold (the docstring's choice): its
    # trips and share of fast pairs are what it read, which the calls above do not say.
    if njt_feed.stop_past_threshold(own):
        why.append(
            f"its own stop witness is past its threshold ({own.absent_stop_trips} trips at a "
            f"stop id its schedule lacks, {own.fast_pairs} of {own.measured_pairs} pairs above "
            f"{njt_feed.STOP_SPEED_KMH:.0f} km/h)"
        )
    return _DOES_NOT_VOUCH + ", and ".join(why)


# This run's own read of one witness, set beside production's past it.
_OWN_PAST = "past"
_OWN_UNDER = "under"
_OWN_CANNOT_SAY = "cannot say"

# Any run in progress: stop_run is handed one so that what it returns says whether this
# decode would end it (None), lengthen it (past) or leave it as it found it (cannot say).
_A_STOP_RUN = njt_feed.StopRun(0.0, 0.0)


def _own_stop_read(own: njt_feed.WitnessCounts) -> str:
    """This run's own stop witness as the app would take the same counts (the second review
    round's F3): past where stop_past_threshold holds, under only where the decode would END
    a stop run in the app, and otherwise cannot say.

    UNDER IS ASKED OF njt_feed.stop_run ITSELF, not of a copy of its rule: no trip at an
    absent stop id and under a quarter of at least one measured pair fast (stop_share_under).
    Since item 3 the rest is not under: a decode at or past a quarter on fewer than five fast
    pairs, one that measured no pair, and one with one to four trips at absent stop ids each
    leave a run as they found it, and read as under here they FAILed the line, saying the
    refresh did not take, on a decode the app itself would not let end a run."""
    if njt_feed.stop_past_threshold(own):
        return _OWN_PAST
    if njt_feed.stop_run(_A_STOP_RUN, own, 0.0) is None:
        return _OWN_UNDER
    return _OWN_CANNOT_SAY


# What a FAIL from either arm says instead where production's counts are of another
# generation than the one it holds (_counts_of_another_generation).
_ANOTHER_GENERATION = (
    "production's counts were decoded under another generation than the one it now holds, a "
    "swap since its last poll, so they describe a schedule it no longer holds: read again "
    "after the next poll"
)


def _same_publication(content: str) -> str:
    """What a FAIL from either arm says instead where production holds the publication this
    run downloaded (_one_publication), naming it by the first 16 hex digits of this run's
    own digest, which is equal to production's and computed here, so it is printed as it
    is."""
    return (
        f"production holds the publication this run downloaded (content "
        f"{content[:_CONTENT_PRINTED]}), so the two reads differ by the feed's own movement "
        "between them and a cold start would load the schedule production already holds"
    )


def _counts_of_another_generation(data: dict) -> bool:
    """Whether production's NJ Transit counts were decoded under another generation than the
    one it holds (the second review round's F8): njt_feeds.generation, the content digest the
    last poll decoded under, and static_archives.njt.generation.content, the one held now,
    both text and different.

    WHY IT TURNS A FAIL INTO A WARN. njt_feeds is written by the trains poll and the
    generation by the refresh's swap, so for up to one poll after a swap the counts are the
    previous generation's beside the new one's promoted_at. A FAIL read off them describes
    a schedule production no longer holds, and a promotion before this run's download does
    not show it, since _fail_times shows only a promotion after. Either value absent, null
    or not text (a release before Step 1 published them, a failed poll) changes nothing:
    there is nothing to compare."""
    health = data.get("njt_feeds")
    decoded_under = health.get("generation") if isinstance(health, dict) else None
    generation = _held_generation(data)
    holds = generation.get("content") if generation is not None else None
    return isinstance(decoded_under, str) and isinstance(holds, str) and decoded_under != holds


def _judge_production_njt_schedule(
    data: dict,
    fresh: njt_feed.IdentityReport | None,
    refused: bool = False,
    downloaded_at: float | None = None,
    content: str | None = None,
    own: njt_feed.WitnessCounts | None = None,
) -> Result:
    """Is the NJ Transit schedule the deployment holds the one its trains are running?

    THE BLIND SPOT THIS CLOSED. A process loaded NJ Transit's schedule once until Release 2's
    static refresh (Steps 1 and 2), and NJ Transit renumbers its trips in each publication.
    From 2026-11-12 to 2026-11-22 production held one that had been replaced at least three
    times, and on 11-22 it served every joined
    train under another train's destination and number, while all 23 of this monitor's
    scheduled runs between (448 to 470) ended with 0 FAIL: njt-static and njt-realtime
    read the schedule the run downloads, which is always new, and production's own count
    was on /api/status where nothing read it.

    THE APP'S THRESHOLD FOR PRODUCTION (feeds.njt.schedule_behind), and then this run's own
    decode of the same feed against a schedule minutes old, called clean when fewer than
    one in four of its checked trips contradict it. The two together say what neither does
    alone:

      * production over it and this run's decode clean: production's schedule is behind NJ
        Transit's publication, and the refresh did not take it. FAIL, naming what the
        refresh last did (static_archives.njt's last_check, last_checked_at and
        last_refresh_error, _refresh_did_not_take), its opening ending with whether this
        run vouches for its download (_vouches: its own witnesses read, the app's
        interlock, asked beside production at its strongest, would not hold it back, and its
        own stop witness is not past its threshold; ruling L, Claude's fifth pass on PR
        #165, completing rulings I and J, and ruling N in the sixth). Against a
        production that publishes no refresh fields, a release before Release 2, it opens
        with what it reads, "production's schedule is behind NJ Transit's publication", and
        instructs nothing. Either FAIL ends with the two instants and two contents
        (_fail_times; Claude's pass on PR #165, item 5). A FAIL that does not vouch stays a
        FAIL: production is behind, and that alarm stays loud.
      * that FAIL's case, with production's counts decoded under another generation than
        the one it now holds (_counts_of_another_generation, the second review round's F8):
        WARN, since the counts describe a schedule it no longer holds.
      * that FAIL's case, with production holding the very publication this run downloaded
        (_one_publication: this run's content digest equal to static_archives.njt.
        generation.content; Claude's second pass on PR #165, item 2): WARN, since the two
        reads differ by the feed's own movement between them and a cold start would load
        the schedule production already holds.
      * production over it, this run's decode not clean: NJ Transit's realtime feed and its
        own schedule endpoint disagree (run 445's shape). Riders are read the trains' own
        words meanwhile, and a cold start would load a schedule that disagrees too. WARN.
        The floor of five is not asked of this run's decode: four of five is a quiet feed at
        odds with itself, and reading it as clean would say the refresh did not take.
      * production over it and nothing to set beside it: WARN, since it cannot say which.
        That is a run with no credentials or that may not mint, a feed or an archive that
        would not read, and a decode that checked too few trips or too small a part of what
        it joined.
      * production over it, this run's decode clean, and the archive one the APP'S GATE
        refuses: WARN, and the refresh is not said to have failed to take it. A cold start
        onto it would serve no NJ Transit, which is worse than trains read their own words.
        njt-static FAILs the run.
      * production too thin to judge (fewer than five checked, or too few mismatches to
        be over it and too large a share to be in step): PASS, saying so, since a quiet
        night is not news. WARN when this run checked a full feed's worth in the same
        minutes, which is a schedule without the trips, the 2026-11-03 shape.
      * production joining a full feed and able to check less than half of it: WARN, since
        a held schedule without its train numbers contradicts nothing whatever it says.

    THE ROWS THAT TURN THE FAIL INTO A WARN are asked in one order (Claude's second pass on
    PR #165, item 2), the first that applies naming itself, each a row where nothing differs
    or nothing is known: the app's gate refuses the download, production's counts are of
    another generation, one publication on both sides. Whether this run vouches is asked
    after them and turns nothing into a WARN, on this arm (ruling J) as on the witness arm
    (ruling L): it is the clause the FAIL's opening ends with.

    NO HOLD OF ITS OWN. The app waits ten minutes before its /healthz code, because it has
    nothing to compare against and upstream's two surfaces do not move at one instant; this
    line has the comparison, so one reading is enough. THE WITNESS ARM
    (_judge_production_witnesses) holds none either, for the same reason.

    NEVER A FAIL FOR A PAYLOAD IT CANNOT READ. A release older than the split, a failed
    poll's nulls and counts that cannot be counts are each a WARN that says so:
    production:feeds is the line that fails on a feed that has stopped. The two counts the
    verdict is read from are the only ones that can hide it; one of the other three being
    unreadable turns a PASS into a WARN and leaves every other answer alone.
    """
    name = "production:njt-schedule"
    if data.get("njt_static") == "not-configured":
        return Result(name, PASS, "njt_static is not-configured, so no trip joins a schedule")
    health = data.get("njt_feeds")
    if not isinstance(health, dict):
        return Result(name, WARN, "/api/status served no njt_feeds, so there is no decode to judge")
    if any(key not in health for key in _NJT_VERDICT_COUNTS):
        return Result(
            name, WARN, "njt_feeds carries no count of checked trips and mismatches to judge by"
        )
    checked, mismatches = (health[key] for key in _NJT_VERDICT_COUNTS)
    if checked is None and mismatches is None:
        return Result(
            name, WARN, "production's last NJ Transit poll failed, so there is no decode to judge"
        )
    if not (_is_count(checked) and _is_count(mismatches) and mismatches <= checked):
        return Result(name, WARN, "njt_feeds' checked and number_mismatches are not two counts")
    others = [health.get(key) for key in _NJT_OTHER_COUNTS]
    joined, nameless, repeated = (
        str(n) if _is_count(n) else "an unreadable number" for n in others
    )
    in_step = PASS if all(_is_count(n) for n in others) else WARN
    summary = (
        f"{mismatches} of {checked} checked trips contradict the schedule's train number "
        f"({joined} joined, {nameless} with no identity, {repeated} repeated)"
    )
    if (
        _is_count(others[0])
        and others[0] >= NJT_MIN_TRIPS_FOR_RATIO
        and not njt_feed.mostly_checked(others[0], checked)
    ):
        return Result(name, WARN, f"{summary}: too little of what joined can be checked to judge")
    if not njt_feed.schedule_behind(mismatches, checked):
        if njt_feed.can_judge_schedule(checked) and not njt_feed.schedule_disagrees(
            mismatches, checked
        ):
            return Result(name, in_step, summary)
        if fresh is not None and fresh.checked >= NJT_MIN_TRIPS_FOR_RATIO:
            return Result(
                name,
                WARN,
                f"{summary}: too few to judge, beside {fresh.checked} this run checked against "
                "the schedule it downloaded, so production's schedule may not have these trips",
            )
        return Result(name, in_step, f"{summary}: too few to judge")
    if fresh is None:
        why = "it made no decode against a schedule"
    elif not njt_feed.can_judge_schedule(fresh.checked) or not njt_feed.mostly_checked(
        fresh.joined, fresh.checked
    ):
        why = f"its own decode checked {fresh.checked} of {fresh.joined} joined"
    else:
        why = None
    if fresh is None or why is not None:
        return Result(
            name,
            WARN,
            f"{summary}; this run has nothing to set beside it ({why}), so it cannot say "
            "whether production's schedule is behind or NJ Transit disagrees with itself",
        )
    # Named apart from `own`, this run's witness read, which _vouches reads below.
    decoded = fresh.counts()
    beside = (
        f"{decoded['number_mismatches']} of {decoded['checked']} against the schedule this run "
        "downloaded"
    )
    if njt_feed.schedule_disagrees(decoded["number_mismatches"], decoded["checked"]):
        return Result(
            name,
            WARN,
            "NJ Transit's realtime feed disagrees with its own schedule, so a cold start would "
            f"load one that disagrees too: {summary}; {beside}",
        )
    if refused:
        return Result(
            name,
            WARN,
            "production's schedule is behind NJ Transit's publication, and the app's gate "
            "refuses that publication (njt-static), so a cold start would serve no NJ Transit: "
            f"wait for one it accepts ({summary}; {beside})",
        )
    if _counts_of_another_generation(data):
        return Result(
            name,
            WARN,
            "production's last poll read its schedule as behind NJ Transit's publication "
            f"({summary}; {beside}), but {_ANOTHER_GENERATION}",
        )
    if content is not None and _one_publication(data, content):
        return Result(
            name,
            WARN,
            "production's last poll read its schedule as behind NJ Transit's publication "
            f"({summary}; {beside}), but {_same_publication(content)}",
        )
    # NO INTERLOCK ROW HERE, AND STILL THE INTERLOCK'S QUESTION (Claude's fourth pass on PR
    # #165, ruling J, and ruling L in the fifth). This FAIL needs production behind, so it
    # stays a FAIL whatever this run's download is: the alarm is loud. Whether this run
    # vouches for its download is the clause its opening ends with, by the question the
    # witness arm asks too (_vouches): asked of production's own counts the rule held
    # nothing back from a live generation that is behind, so this run's three or more
    # misses read as vouched for (the review's second case: 5 of 10 beside a decode missing
    # 5), and by the misses alone a download one stop short did (the fifth round's F12,
    # which the rule's calls at absent stop ids and the monitor's own read of its stop
    # witness now each answer, ruling N).
    took = _refresh_did_not_take(data)
    vouch = _vouches(fresh, own)
    times = _fail_times(data, downloaded_at, content)
    # A production with no refresh fields keeps the opening it had before Release 2, which
    # says what it reads and, since ruling L, instructs nothing.
    opening = (
        "production's schedule is behind NJ Transit's publication"
        if took is None
        else "the refresh did not take: production's schedule is behind NJ Transit's "
        f"publication, and {took}"
    )
    return Result(name, FAIL, f"{opening}; {vouch} ({summary}; {beside}); {times}")


# The outcomes a check can record (static_refresh's six), the only last_check this line
# prints, under the rule that only recognized words are printed.
_REFRESH_OUTCOMES = ("unchanged", "promoted", "refused", "failed", "deferred", "held_back")

# What of production's last_refresh_error is printed: words, digits, spaces and the
# punctuation the app's own reasons use that renders as itself in the job summary, which
# renders markdown. Anything else, or anything longer, is said to be there and not quoted.
_SAFE_REFRESH_ERROR_RE = re.compile(r"^[A-Za-z0-9 .,:;()'/=+-]{1,200}\Z")


def _refresh_did_not_take(data: dict) -> str | None:
    """What production's NJ Transit refresh last did, for production:njt-schedule's FAIL:
    static_archives.njt's last_check, last_checked_at (UTC) and last_refresh_error, or
    None when production publishes no refresh fields (a release before Release 2), whose
    FAIL keeps its old words. A value it cannot read is said to be unreadable; an error it
    will not quote is said to be there."""
    archives = data.get("static_archives")
    entry = archives.get("njt") if isinstance(archives, dict) else None
    if not isinstance(entry, dict) or "last_check" not in entry:
        return None
    check = entry.get("last_check")
    outcome = check if check in _REFRESH_OUTCOMES else "unreadable"
    when = _utc_second(entry.get("last_checked_at")) or "unreadable"
    error = entry.get("last_refresh_error")
    if error is None:
        said = "no error"
    elif isinstance(error, str) and _SAFE_REFRESH_ERROR_RE.match(error):
        said = f"error '{error}'"
    else:
        said = "an error this monitor does not quote"
    return f"static_archives.njt reads last_check {outcome} at {when}, {said}"


def _utc_second(value: object, *, up: bool = False) -> str | None:
    """An instant as UTC to the second, as this line prints every time, its fraction dropped,
    or with `up` rounded up to the next whole second where it has one, in each case before it
    is converted; None where it is no finite number (_finite) or one no calendar holds
    (fromtimestamp's three refusals)."""
    at = _finite(value)
    if at is None:
        return None
    # THE WHOLE SECOND FIRST, THEN THE CALENDAR (Claude's second pass on PR #165, item 4).
    # fromtimestamp rounds a float's fraction to the microsecond, so a fraction within half a
    # microsecond of the next second carried a floored instant up a whole second:
    # 1796870310.9999998 printed 02:38:31, the second a promotion at 1796870311.0 prints, and
    # a promotion after the download read as in the same second. Floor division (of the
    # negation, negated, for `up`) is exact on a float, and int() of its result is exact, so
    # fromtimestamp is handed a whole number it has no fraction of to round; and with no call
    # into math, since audit F09 pins every finite check by file.
    second = int(-(-at // 1) if up else at // 1)
    try:
        return datetime.fromtimestamp(second, tz=UTC).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return None


def _fail_times(data: dict, downloaded_at: float | None, content: str | None = None) -> str:
    """The two instants every FAIL on production:njt-schedule ends with, by either arm and
    whether or not this run vouches for its download (Claude's pass on PR #165, item 5;
    ruling L, Claude's fifth pass on PR #165, item 2 (e)): when this run's NJ Transit
    download completed, and production's static_archives.njt.generation.promoted_at, each
    UTC to the second. A promotion later than the download is one the run did not see, which
    the README's runbook names among what weighs against a cold start (Step 2's ruling 1),
    and a decision on one reads it here. Production's is "not published" where the payload
    carries none (no entry, no generation, or a null) and "unreadable" where it carries
    something that is no instant; this run's is "not recorded" where its caller handed none.

    AND THE TWO CONTENTS BESIDE THEM (Claude's second pass on PR #165, item 2): this run's
    download's content digest (`content`, as archive_identity computes it) and production's
    static_archives.njt.generation.content, the first 16 hex digits of each. The pair says
    at a glance that the two sides hold different publications, which every FAIL now needs
    (_one_publication), and the first names the publication a hold on record may be of.
    Production's is "not published" where the payload carries none and "unreadable" where
    it is not text opening with 16 lowercase hex digits: it is the wire's text, and the job
    summary renders markdown. This run's is "not recorded" where its caller handed none.

    EACH ROUNDS TOWARD SHOWING A PROMOTION AFTER THE DOWNLOAD (the second review round's
    F9). The download's fraction is dropped, so it can only print earlier than it was, and a
    promotion with a fraction rounds UP to the next second, so it can only print later.
    Floored too, a promotion 0.8 s after the download printed as the same second, and a
    reader missed a reason against a cold start; now a promotion after the download always
    prints after it, and one in the same second as the download may print after it too,
    which shows a reason that may not be there: the side to err on."""
    downloaded = _utc_second(downloaded_at) or "not recorded"
    generation = _held_generation(data)
    value = generation.get("promoted_at") if generation is not None else None
    promoted = "not published" if value is None else (_utc_second(value, up=True) or "unreadable")
    held = generation.get("content") if generation is not None else None
    if held is None:
        holds = "not published"
    elif isinstance(held, str) and _CONTENT_PREFIX_RE.match(held):
        holds = held[:_CONTENT_PRINTED]
    else:
        holds = "unreadable"
    own = content[:_CONTENT_PRINTED] if content is not None else "not recorded"
    return (
        f"this run's NJ Transit download completed at {downloaded} and production's "
        f"generation was promoted at {promoted}; the download's content is {own} and the "
        f"generation's is {holds}"
    )


# How much of a content digest a FAIL prints, and what production's must open with to be
# printed: 16 lowercase hex digits, 64 bits, ample to tell two publications apart by eye.
# \A, not ^ with $: only the opening is asked, and \A cannot match after a newline.
_CONTENT_PRINTED = 16
_CONTENT_PREFIX_RE = re.compile(r"\A[0-9a-f]{16}")


def _held_generation(data: dict) -> dict | None:
    """static_archives.njt.generation, the generation production holds, or None where the
    payload carries none as an object (a release before Step 1, a null, anything else)."""
    archives = data.get("static_archives")
    entry = archives.get("njt") if isinstance(archives, dict) else None
    generation = entry.get("generation") if isinstance(entry, dict) else None
    return generation if isinstance(generation, dict) else None


def _one_publication(data: dict, content: str | None) -> bool:
    """Whether production holds the publication this run downloaded (Claude's second pass on
    PR #165, item 2): this run's download's content digest and production's
    static_archives.njt.generation.content, both text and equal.

    WHY IT TURNS A FAIL INTO A WARN. The two sides then read one schedule, so a FAIL between
    them is the feed's own movement between production's last poll and this run's read (six
    event trains in production's sample and gone a moment later), not a schedule the refresh
    did not take, and a cold start would spend a mint to load the schedule production
    already holds. Either absent, null or not text changes nothing: there is nothing to
    compare."""
    generation = _held_generation(data)
    held = generation.get("content") if generation is not None else None
    return isinstance(content, str) and isinstance(held, str) and content == held


# Route ids safe to print. The detail string below is written to the run log AND to
# $GITHUB_STEP_SUMMARY, which GitHub renders as MARKDOWN, and this payload comes
# from a URL an operator pasted into a repository variable. Same rule
# _check_production_health holds itself to: what matches is named, what does not is
# counted, so nothing that can answer that URL gets to write into the job summary.
# NJ Transit rail route ids are 1..12 today, so this is wide, not tight.
#
# \Z, not $, for the reason spelled out at _SAFE_RAILROAD_SYSTEM_RE: $ also matches
# before a final newline, so "1\n" passed this pattern and printed. This one PREDATES
# the 6.3 branch, so the hole was live in production:njt-routes; the branch review found
# it while reading the copy 6.3 added.
_SAFE_ROUTE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,16}\Z")


def _check_production_njt_routes(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    routes_url: str,
    njt_static_state: object,
) -> Result:
    """Does the deployment actually serve NJ Transit route lines?

    THE BLIND SPOT THIS CLOSES. 15c made route geometry ADDITIVE on purpose: a
    publication carrying no shapes.txt still parses, still serves stations and
    trains, and still reaches njt_static="ready", so /api/njt-routes answers 200
    with []. That is the state the app chose, and it is the right one, because the
    alternative is a whole mode dark over a member the loader does not need. But it
    means every existing production line reads green while the map has no NJ
    Transit lines on it at all: production:statics sees "ready", production:feeds
    sees fresh polls, and /healthz classifies nothing, because from the app's point
    of view nothing is wrong.

    ALWAYS WARN, NEVER FAIL, including on an unreachable or malformed response.
    Route lines are additive, so their absence must never exit the 6-hourly run
    non-zero and page someone; a deployment that is actually down is already red on
    production:status, which probes the same host. This line adds detection, not
    severity.

    NOT-CONFIGURED IS NOT AN EMPTY MAP. A deployment given no NJ Transit
    credentials serves [] here for a reason production:statics already reports and
    already accepts, so warning on it too would manufacture exactly the kind of
    standing WARN a monitor gets muted for. Read from the /api/status payload the
    caller already has rather than guessed at from the empty list, which is what
    the endpoint's own docstring says to do.

    THE COUNTS ARE IN THE SUMMARY on every arm, because "12 routes, 8214 points" is
    the number that makes the next run's "12 routes, 0 points" legible at a glance.
    """
    name = "production:njt-routes"
    if njt_static_state == "not-configured":
        return Result(name, PASS, "njt_static is not-configured, so no route geometry is expected")
    res, detail = _fetch_retrying(fetch, routes_url, sleep)
    if res is None:
        return Result(name, WARN, f"/api/njt-routes unreachable ({detail})")
    try:
        body = json.loads(res.content)
    except (ValueError, UnicodeDecodeError) as exc:
        return Result(name, WARN, f"/api/njt-routes non-JSON ({_sanitize(exc)})")
    if not isinstance(body, list):
        return Result(name, WARN, "/api/njt-routes returned non-list JSON")
    if not any(isinstance(entry, dict) for entry in body) and body:
        return Result(name, WARN, f"/api/njt-routes served {len(body)} entries, none an object")
    if not body:
        return Result(
            name,
            WARN,
            "0 routes, 0 points: the deployment is serving no NJ Transit route geometry, so "
            "the map draws no NJT lines. Expected when the publication carries no shapes.txt, "
            "which reaches ready by design; nothing else reports it.",
        )

    points = {}
    for index, entry in enumerate(body):
        route = entry.get("route") if isinstance(entry, dict) else None
        polylines = entry.get("polylines") if isinstance(entry, dict) else None
        total = (
            sum(len(line) for line in polylines if isinstance(line, list))
            if isinstance(polylines, list)
            else 0
        )
        # The index keys the dict so two entries claiming the same route id (or a
        # missing one) are still counted separately rather than collapsing.
        points[index] = (route, total)

    total_points = sum(count for _route, count in points.values())
    summary = f"{len(points)} routes, {total_points} points"
    empty = [route for route, count in points.values() if count == 0]
    if not empty:
        return Result(name, PASS, summary)
    named = sorted(str(r) for r in empty if _SAFE_ROUTE_ID_RE.match(str(r)))
    unnamed = len(empty) - len(named)
    parts = [f"{len(empty)} of {len(points)} routes carry NO points"]
    if named:
        parts.append("route " + ", ".join(named))
    if unnamed:
        # Counted, never quoted. See _SAFE_ROUTE_ID_RE.
        parts.append(f"{unnamed} with an unprintable route id")
    return Result(name, WARN, f"{summary}; " + "; ".join(parts))


# ---------------------------------------------------------------------------
# Production: one rider-facing board (contract 6.2)
# ---------------------------------------------------------------------------

# Contributor names safe to print, for the reason _SAFE_ROUTE_ID_RE gives: the board's
# `systems` keys come from the same operator-pasted URL, and this detail is rendered as
# markdown in the job summary. What looks like a feed-group key ("ACE", "1-7+S") is
# named and anything else is counted. The plus sign is the one character the 1-7+S
# group adds to that rule.
#
# \Z, not $, for the reason spelled out at _SAFE_RAILROAD_SYSTEM_RE: $ also matches
# before a final newline, so "ACE\n" passed this pattern and printed. This one PREDATES
# the 6.3 branch too, so the hole was live in the board-contributor line; the branch
# review found it while reading the copy 6.3 added.
_SAFE_GROUP_RE = re.compile(r"^[A-Za-z0-9+_-]{1,16}\Z")

# What a non-200 from the board means, where it means something in particular. Keyed
# by the status line _fetch_retrying writes and worded here, so nothing from the wire
# is echoed into the summary.
_BOARD_STATUS_NOTES = {
    "HTTP 404": "the deployment does not know this station, so re-pick PRODUCTION_BOARD_STATION",
    "HTTP 503": "the subway arrivals cache is still warming",
}


def _fetch_production_board(
    fetch: Fetcher, sleep: Callable[[float], None], board_url: str
) -> tuple[dict | None, str]:
    """The board both contract 6.2 lines judge, parsed once, or None and why not.

    EVERY FAILURE HERE ENDS AS A WARN, NEVER A FAIL, on the njt-routes precedent: this
    is another read of the deployment rather than a field of a payload already parsed,
    and a deployment that is actually down is already red on production:status, which
    probes the same host. The reason says WHICH failure it was, because an unreachable
    board, an unknown station and a warming cache each ask for something different.
    """
    where = f"/api/subway-arrivals/{PRODUCTION_BOARD_STATION}"
    res, detail = _fetch_retrying(fetch, board_url, sleep)
    if res is None:
        if detail.startswith("HTTP "):
            note = _BOARD_STATUS_NOTES.get(detail)
            return None, f"{where} answered {detail}" + (f": {note}" if note else "")
        return None, f"{where} unreachable ({detail})"
    try:
        body = json.loads(res.content)
    except (ValueError, UnicodeDecodeError) as exc:
        return None, f"{where} non-JSON ({_sanitize(exc)})"
    if not isinstance(body, dict):
        return None, f"{where} returned non-object JSON"
    return body, ""


def _number(value: object) -> float | None:
    """A JSON number as a float, or None for anything else, a bool included."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    return None


def _group_list(names: list[str], ages: dict[str, float] | None = None) -> str:
    """Contributor names for a detail line: the printable ones by name, with their age
    when `ages` is given, and the rest counted, never quoted (see _SAFE_GROUP_RE)."""
    shown = sorted(name for name in names if _SAFE_GROUP_RE.match(name))
    parts = [f"{name} {ages[name]:.0f}s" if ages is not None else name for name in shown]
    hidden = len(names) - len(shown)
    if hidden:
        parts.append(f"{hidden} with an unprintable name")
    return ", ".join(parts)


def _board_row_count(board: dict) -> int:
    """How many arrival rows the board serves, across all of its directions."""
    directions = board.get("directions")
    if not isinstance(directions, dict):
        return 0
    return sum(len(rows) for rows in directions.values() if isinstance(rows, list))


class _BoardClocks(NamedTuple):
    """A populated board's clocks: the instant it was served, each dated contributor's
    own, and the contributors that have never decoded in the deployment's process."""

    served_at: float
    clocks: dict[str, float]
    never_decoded: list[str]


def _never_decoded(block: object) -> bool:
    """Whether the board names this contributor as one that has NEVER DECODED in the
    deployment's process (the freshness contract's Amendment 1, Q2): ok false, fetched_at
    null AND feed_timestamp null, the block the backend writes for it. All three: a block
    can carry a null poll clock with ok true (a page's substitute block has exactly that
    shape), which is not this state, and one that carries a content clock is a clock to
    judge, never one to excuse."""
    return (
        isinstance(block, dict)
        and block.get("ok") is False
        and block.get("fetched_at") is None
        and block.get("feed_timestamp") is None
    )


def _board_contributor_clocks(board: dict) -> tuple[_BoardClocks | None, str]:
    """Each contributor's content clock off a populated board, beside the board's
    served_at, or None and what the board lacks.

    Every piece is required, because each is a clock a rider qualifier is built on:
    served_at, the envelope's own feed_timestamp, a systems map, and a feed_timestamp on
    every contributor in it. Absent and null are judged alike: either way the deployment
    is serving a row it cannot date. The clocks come back AS SERVED, never rebuilt from
    an age, because production:board-contributors compares them for identity and a
    subtraction round trip is not exact.

    BUT A NEVER-DECODED CONTRIBUTOR IS ITS OWN STATE, not a missing clock (Amendment 1,
    Q2). Since that amendment a board names every group its station expects, and a group
    that has not decoded since the deployment started is served as a block with
    fetched_at null and ok false, no clock by design, which by the board's own rule 3
    also leaves the envelope's feed_timestamp null. Both lines used to FAIL that board as
    "lacks a feed_timestamp"; it now comes back named in never_decoded, its clock is
    neither required nor counted, and the envelope's null is excused only when such a
    contributor is there to explain it. A contributor that DID decode and still serves no
    clock (ok true, a headerless generation) is still a missing clock.
    """
    missing: list[str] = []
    served_at = _number(board.get("served_at"))
    systems = board.get("systems")
    if not isinstance(systems, dict) or not systems:
        systems = {}
    never = sorted(name for name, block in systems.items() if _never_decoded(block))
    if served_at is None:
        missing.append("served_at")
    if _number(board.get("feed_timestamp")) is None and not never:
        missing.append("the envelope feed_timestamp")
    if not systems:
        missing.append("the systems map")
    clocks = {
        name: _number(block.get("feed_timestamp")) if isinstance(block, dict) else None
        for name, block in systems.items()
        if name not in never
    }
    undated = [name for name, clock in clocks.items() if clock is None]
    if undated:
        missing.append("a feed_timestamp on " + _group_list(undated))
    if never and not clocks:
        # Rows, and not one contributor that has decoded to date them: whatever served
        # them, the board cannot say how old they are, which is this rule's whole case.
        missing.append(
            "a contributor that has decoded (never decoded in this process: "
            + _group_list(never)
            + ")"
        )
    if missing or served_at is None:
        return None, "lacks " + ", ".join(missing)
    dated = {name: clock for name, clock in clocks.items() if clock is not None}
    return _BoardClocks(served_at, dated, never), ""


def _never_decoded_clause(never: list[str]) -> str:
    """The named state for a populated board's never-decoded contributors, or ""."""
    if not never:
        return ""
    return f"; never decoded in this process: {_group_list(never)}, so no clock to judge"


def _empty_board(
    name: str, board: dict, reason: str, stale_s: float | None = None
) -> Result | None:
    """An EMPTY board, judged by its blocks (Amendment 1, A1.3's four states), as the
    (status, detail) both lines give it; `reason` is the line's own clause for an empty
    board whose contributors are all reporting. Always a WARN, never a FAIL, for the
    reason an unfetched board is one: production:status already fails a deployment that
    is down, and an outage riders are served nothing from is /healthz's to report.

    THE FOUR STATES, read off the blocks the board serves:
      - fresh and empty, every contributor reporting: the WARN as it always read, because
        a board with nothing on it has no row to judge;
      - EVERY contributor failed or never decoded: a different, named WARN, because that
        board's "No trains" says nothing about service and the reason above stops being
        true;
      - some failing among reporting ones: the first WARN, with the failing ones named;
      - on production:board-clock (`stale_s` given), a reporting contributor whose content
        is past the band is named as well.
    A board with no systems map at all (a deployment older than contract 6.1) keeps the
    first WARN. Returns None for a populated board, which is the caller's to judge.
    """
    if _board_row_count(board):
        return None
    systems = board.get("systems")
    served_at = _number(board.get("served_at"))
    where = f"board {PRODUCTION_BOARD_STATION} serves no arrival rows"
    if not isinstance(systems, dict) or not systems:
        return Result(name, WARN, f"{where}, so it {reason}")
    never = sorted(name for name, block in systems.items() if _never_decoded(block))
    failed = sorted(
        name
        for name, block in systems.items()
        if name not in never and isinstance(block, dict) and block.get("ok") is False
    )
    last_decode = {
        name: served_at - fetched
        for name in failed
        if served_at is not None
        and (fetched := _number((systems[name] or {}).get("fetched_at"))) is not None
    }
    clauses = []
    if never:
        clauses.append(f"never decoded in this process: {_group_list(never)}")
    if failed:
        aged = sorted(last_decode) == failed
        clauses.append(
            "failed, last decoded: " + _group_list(failed, last_decode if aged else None)
        )
    if len(never) + len(failed) == len(systems):
        return Result(
            name,
            WARN,
            f"{where} and none of its contributors is reporting ({'; '.join(clauses)}), "
            "so its empty board says nothing about service",
        )
    if stale_s is not None and served_at is not None:
        stale = {
            name: served_at - clock
            for name, block in systems.items()
            if name not in never and name not in failed and isinstance(block, dict)
            for clock in [_number(block.get("feed_timestamp"))]
            if clock is not None and served_at - clock > stale_s
        }
        if stale:
            clauses.append(
                f"content older than {int(stale_s)}s: " + _group_list(list(stale), stale)
            )
    return Result(name, WARN, f"{where}, so it {reason}" + "".join(f"; {c}" for c in clauses))


def _undated_board(rows: int, lacks: str) -> str:
    """The FAIL detail both board lines give a populated board with no content clock."""
    return (
        f"board serves {rows} arrival rows but {lacks}. Silence must be chosen, never "
        "defaulted: a deployment serving rows it cannot date predates contract 6.1 or "
        "cannot date a contributor, and every rider qualifier built on that clock is "
        "unwatched"
    )


def _check_production_board_clock(
    board: dict | None, problem: str, *, stale_s: float = REALTIME_STALE_S
) -> Result:
    """The served-observation age check: the board's content clock, present and in band.

    THE FINDING THIS CLOSES (design 4.5). check_subway_realtime reads the eight feed
    headers straight from MTA, and until contract 6.1 no arrivals payload carried a
    content clock, so nothing here could compare what a rider is SHOWN against what
    the feed said. Now the board carries one per contributor, and this bands it exactly
    as _evaluate_subway bands the headers: every contributor older than
    REALTIME_STALE_S is a FAIL (the board serves nothing but old predictions), some is
    a WARN naming them, none is a PASS. Strict `>`, the header check's edge, so the two
    cannot disagree about a group sitting on it. It is the OPERATOR'S band, and
    /healthz's observations-qualified applies the same one to served rows
    (cache.OPERATOR_STALE_AFTER_S, held equal to REALTIME_STALE_S by a test), never the
    rider's 90 s: a board whose riders read "as of 91s ago" is no operator's business.

    A POPULATED BOARD WITH NO CONTENT CLOCK IS A FAIL, by the rule the healthz line
    holds: SILENCE MUST BE CHOSEN, NEVER DEFAULTED. Passing it would make a deployment
    whose rider qualifiers are all unwatched look like a healthy one. A contributor the
    board names as NEVER DECODED is not a missing clock but its own state, named in a WARN
    beside the band verdict of the rest (_board_contributor_clocks). An EMPTY board is only
    a WARN, judged by its blocks in Amendment 1's four states (_empty_board), and a fetch
    that failed is a WARN for the reason _fetch_production_board gives.
    """
    name = "production:board-clock"
    if board is None:
        return Result(name, WARN, problem)
    empty = _empty_board(name, board, "has no clock to judge", stale_s)
    if empty is not None:
        return empty
    rows = _board_row_count(board)
    board_clocks, lacks = _board_contributor_clocks(board)
    if board_clocks is None:
        return Result(name, FAIL, _undated_board(rows, lacks))
    # AGED AS served_at MINUS EACH CONTRIBUTOR'S OWN feed_timestamp, both read off the
    # payload, so no skew between this runner and the deployment can enter; the alerts
    # line keeps the same discipline. A contributor that failed after decoding is aged by
    # the clock it kept, against the same band, as it always was.
    served_at = board_clocks.served_at
    ages = {group: served_at - clock for group, clock in board_clocks.clocks.items()}
    never = _never_decoded_clause(board_clocks.never_decoded)
    stale = [group for group, age in ages.items() if age > stale_s]
    if ages and len(stale) == len(ages):
        return Result(
            name,
            FAIL,
            f"every contributor's content is older than {int(stale_s)}s: "
            + _group_list(stale, ages)
            + never,
        )
    if stale:
        return Result(
            name, WARN, f"content older than {int(stale_s)}s: " + _group_list(stale, ages) + never
        )
    return Result(
        name,
        WARN if never else PASS,
        f"{rows} rows from {len(ages)} contributors, every content clock inside {int(stale_s)}s"
        + never,
    )


def _carried_on_the_board(block: object) -> bool:
    """Whether the board itself says this contributor is not being decoded right now:
    failed on its last poll (ok False) or served from carried-forward rows
    (retained_since set). Its clock is then last-known BY DESIGN, not a fresh claim."""
    return isinstance(block, dict) and (
        block.get("ok") is False or block.get("retained_since") is not None
    )


def _check_production_board_contributors(
    board: dict | None,
    problem: str,
    upstream_headers: dict[str, float | None] | None,
    *,
    stale_s: float = REALTIME_STALE_S,
) -> Result:
    """The contributor distinguishability probe: the acceptance case's second clause.

    "Other healthy contributors remain distinguishable" (design 1.3), and design 4.5's
    second addition states the probe: "With one group's content aged and the rest
    current, assert that the envelope reports different feed_timestamp values per
    system." What it watches for is THE FOLD, one clock carried across contributors the
    upstream dates apart, and the fold has two directions. A current contributor on the
    aged one's clock is what the envelope did before the per-system clock existed. An
    aged contributor on the current one's clock is F03's own shape, the one per-system
    clocks fall back into if they are ever rebuilt from a single poll time. Both are a
    FAIL, and both are the same test: CLOCK IDENTITY, an aged contributor and a current
    one carrying the SAME feed_timestamp on the board.

    IDENTITY, NOT AN AGE CLASS, because the board and the upstream read are two reads of
    a world that moves between them. The first version classed each contributor's BOARD
    age against the band and failed a current one reported aged, and that failed correct
    boards: a group whose header sits just inside the band when this runner reads it is
    past the band by the time the board, the run's last fetch, is served, and the
    deployment reporting that group's own true clock read as the fold. It also let F03's
    own shape through as a WARN. A board that gives each contributor a clock of its own
    is doing what the design asks whatever those clocks say about age, and banding the
    ages is production:board-clock's line. So a group that recovered between the two
    reads, carrying its own new clock, is no fold either. A correct deployment can put
    an aged and a current group on one clock only by coincidence (one group recovering
    in the seconds between the deployment's last poll and this runner's read, having
    last published the other's exact header), and that is accepted rather than softened.

    GROUND TRUTH IS THE MONITOR'S OWN UPSTREAM READ, never the board, since the board is
    what is under test. Which group is really aged is decided by the headers
    check_subway_realtime took from MTA this run (run_all hands them over), each aged AT
    THE BOARD'S INSTANT, served_at minus the header, so both sides of the comparison
    share one clock and this runner's never enters. Only the contributors the upstream
    read also dated are compared. A contributor the board reports failed or retained
    (_carried_on_the_board) is NOT JUDGED and is named as such: its clock is last-known
    by design, and MTA serving that group fine to this runner says nothing about the
    deployment's last read of it.

    The verdicts:
      - no judged contributor aged upstream, or every one aged, or none judged at all:
        PASS, nothing to distinguish (the age itself is production:board-clock's line);
      - aged and current both present: an aged and a current contributor sharing a
        feed_timestamp is the fold, a FAIL; distinct clocks are a PASS;
      - no upstream readings, or none for the judged contributors: WARN, nothing to
        judge by;
      - a populated board with no per-system clocks: FAIL, as production:board-clock;
      - a contributor the board names as never decoded: no clock, so not judged, and named
        beside the verdict of the rest;
      - an empty board: WARN, judged by its blocks (_empty_board).
    """
    name = "production:board-contributors"
    if board is None:
        return Result(name, WARN, problem)
    empty = _empty_board(name, board, "has no contributors to tell apart")
    if empty is not None:
        return empty
    rows = _board_row_count(board)
    board_clocks, lacks = _board_contributor_clocks(board)
    if board_clocks is None:
        return Result(name, FAIL, _undated_board(rows, lacks))
    if upstream_headers is None:
        return Result(
            name,
            WARN,
            "no upstream subway headers were read this run, so which contributor is really "
            "aged cannot be known",
        )
    served_at, clocks, never = board_clocks
    systems = board["systems"]
    carried = [group for group in clocks if _carried_on_the_board(systems[group])]
    not_judged = (
        f"; not judged: {_group_list(carried)}, failed or retained on the board and so "
        "on a last-known clock by design"
        if carried
        else ""
    ) + _never_decoded_clause(never)
    judged = [group for group in clocks if group not in carried]
    if not judged:
        return Result(
            name,
            PASS,
            "every contributor is failed or retained on the board, so there was nothing "
            "to distinguish" + not_judged,
        )
    upstream_ages = {
        group: served_at - header
        for group, header in upstream_headers.items()
        if header is not None
    }
    compared = [group for group in judged if group in upstream_ages]
    if not compared:
        return Result(
            name,
            WARN,
            "the upstream read dated none of the board's contributors ("
            + _group_list(judged)
            + "), so there is no ground truth to compare against"
            + not_judged,
        )
    aged = [group for group in compared if upstream_ages[group] > stale_s]
    current = [group for group in compared if group not in aged]
    if not aged:
        return Result(
            name,
            PASS,
            f"no contributor is aged upstream at the board's served_at "
            f"({_group_list(current)} current), so there was nothing to distinguish" + not_judged,
        )
    if not current:
        return Result(
            name,
            PASS,
            f"every dated contributor is aged upstream at the board's served_at "
            f"({_group_list(aged)}), so there is nothing to distinguish; "
            "production:board-clock judges the age" + not_judged,
        )
    folds = []
    for clock in sorted({clocks[group] for group in aged}):
        sharing_current = [group for group in current if clocks[group] == clock]
        if sharing_current:
            sharing_aged = [group for group in aged if clocks[group] == clock]
            folds.append(
                f"aged {_group_list(sharing_aged)} and current {_group_list(sharing_current)} "
                f"share one feed_timestamp, {served_at - clock:.0f}s old on the board"
            )
    if folds:
        return Result(
            name,
            FAIL,
            "; ".join(folds) + ": one clock across contributors that upstream dates apart, "
            "the fold the per-system clock exists to prevent" + not_judged,
        )
    return Result(
        name,
        PASS,
        f"the board dates its contributors apart as upstream does: aged "
        f"{_group_list(aged)}, current {_group_list(current)}, each on a clock of its own"
        + not_judged,
    )


# ---------------------------------------------------------------------------
# Runner and output
# ---------------------------------------------------------------------------


def run_all(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    env: dict[str, str],
    *,
    clock: Callable[[], float] | None = None,
) -> list[Result]:
    """Every check's Result, _run_all's first half: how the run is ordered is said there."""
    return _run_all(fetch, sleep, now, env, clock=clock)[0]


def _run_all(
    fetch: Fetcher,
    sleep: Callable[[float], None],
    now: float,
    env: dict[str, str],
    *,
    clock: Callable[[], float] | None = None,
) -> tuple[list[Result], UpstreamVerdict]:
    """Run every check and return the full result list. Statics run first because
    each yields the parsed tables the matching realtime decoder needs; a failed
    static passes an empty table on, so the realtime decode still runs (just
    without resolving stops) rather than being skipped.

    And the alarm's verdict on the run (upstream_only), which main() hands the push file.
    This is the one place its inputs meet: production:healthz's reading, this run's own
    reads of the subway's and the LIRR's headers, and the run's clock.

    `clock` is read when NJ Transit's archive download completes (_njt_static), the one
    instant the run prints that `now` cannot stand for; main() hands it the wall clock."""
    results: list[Result] = []

    subway_res, subway = check_subway_static(fetch, sleep, now)
    railroad_res, railroad = check_railroad_static(fetch, sleep, now)
    path_res, path = check_path_static(fetch, sleep, now)
    ferry_res, ferry = check_ferry_static(fetch, sleep, now)
    # ONE TOKEN FOR THE WHOLE RUN, built here and handed to both NJ Transit checks.
    # This is the only place the sharing is expressed, which is why the tests make
    # their conservation claim against run_all rather than against either check:
    # a wiring mistake here would leave both checks passing and the run quietly
    # spending two mints a time out of the ten the account gets for the Eastern day
    # (njt_auth.DAILY_MINT_LIMIT), 6 of which are already committed.
    #
    # AND ONLY WHEN THE RUN MAY MINT AT ALL (njt_mint_permitted), read before anything
    # NJ Transit is built. A refused run builds no _NjtToken and calls neither check, so
    # nothing below can reach getToken; both report the rule's reason as a WARN-skip.
    # With no credentials the checks run and WARN-skip on their own before minting,
    # which keeps a fork or pull request context, where the secrets resolve to empty
    # strings, from touching NJ Transit whatever the rule says.
    njt_creds = _njt_credentials(env.get(njt_auth.USERNAME_VAR), env.get(njt_auth.PASSWORD_VAR))
    mint_permitted, mint_reason = njt_mint_permitted(env)
    mint_refused = njt_creds is not None and not mint_permitted
    njt_token = (
        _NjtToken(fetch, njt_auth.NJT_TOKEN_URL, njt_creds[0], njt_creds[1])
        if njt_creds is not None and mint_permitted
        else None
    )
    njt_archive_refused = False
    njt_downloaded_at: float | None = None
    njt_content: str | None = None
    if mint_refused:
        njt_res, njt = _njt_mint_refused("njt-static", mint_reason), None
    else:
        njt_res, njt, njt_archive_refused, njt_downloaded_at, njt_content = _njt_static(
            fetch,
            sleep,
            now,
            env.get(njt_auth.USERNAME_VAR),
            env.get(njt_auth.PASSWORD_VAR),
            token=njt_token,
            clock=clock,
        )
    results += [subway_res, railroad_res, path_res, ferry_res, njt_res]
    # WHICH ARCHIVES THIS RUN DID NOT TAKE, each line's own word (Result.untaken), kept for
    # production:healthz: static-refresh-failing is a WARN only where every archive it is
    # raised for is one of these. An njt-static that skipped, or got no token, asked for no
    # archive, so it has seen nothing of NJ Transit's and names none.
    untaken = frozenset(archive for result in results for archive in result.untaken)

    # THE SUBWAY UPSTREAM READ IS KEPT, not only judged (contract 6.2). The eight headers
    # it took are the ground truth production:board-contributors compares the board
    # against, so they are carried to check_production below instead of being fetched a
    # second time. This hand-off is expressed nowhere else, which is why
    # test_run_all_hands_the_subway_upstream_read_to_the_board_check pins it here.
    subway_realtime, subway_headers = _subway_realtime(
        fetch, sleep, now, (subway or {}).get("stops", {})
    )
    results.append(subway_realtime)
    # THE LIRR HEADER IS KEPT TOO, for the alarm's verdict: when production says the
    # railroads' content is old, it is what says whether the LIRR itself publishes it so.
    railroad_realtime, railroad_headers = _railroad_realtime(fetch, sleep, now, railroad)
    results.append(railroad_realtime)
    results.append(check_path_realtime(fetch, sleep, now, (path or {}).get("stops", {})))
    results.append(check_ferry_realtime(fetch, sleep, now, (ferry or {}).get("trips", {})))
    results.append(check_alerts_realtime(fetch, sleep, now))
    # THE NJ TRANSIT DECODE IS KEPT, not only judged, for the reason the subway headers
    # are: production:njt-schedule sets production's counts beside it. A refused run has
    # none, and that check says it has nothing to compare. Whether the app's gate refused
    # the archive it was decoded against goes with it, because a cold start onto one the app
    # refuses would serve no NJ Transit at all. So do the two witnesses' counts over the
    # same body, which that line sets beside production's, the type of any fault that kept
    # them from reading it, which that line names, when the archive's download completed,
    # which its FAIL prints for ruling 1's void clause, and the archive's content digest,
    # which says whether production holds that same publication (Claude's second pass on PR
    # #165, item 2) and which its FAIL prints beside production's.
    njt_identity: njt_feed.IdentityReport | None = None
    njt_witness: njt_feed.WitnessCounts | None = None
    njt_witness_fault: str | None = None
    if mint_refused:
        njt_realtime = _njt_mint_refused("njt-realtime", mint_reason)
    else:
        njt_realtime, njt_identity, njt_witness, njt_witness_fault = _njt_realtime(
            fetch,
            sleep,
            now,
            njt,
            env.get(njt_auth.USERNAME_VAR),
            env.get(njt_auth.PASSWORD_VAR),
            token=njt_token,
        )
    results.append(njt_realtime)
    results.append(check_bus_realtime(fetch, sleep, now, env.get("MTA_BUS_API_KEY")))

    # MONITOR_SKIP_PRODUCTION is read as "set to anything non-empty", the usual
    # shell-variable convention, so =1, =true, or =yes all work and only an unset or
    # empty value means "do check production".
    production, reading = _production(
        fetch,
        sleep,
        now,
        env.get("MONITOR_STATUS_URL"),
        skip=bool(env.get("MONITOR_SKIP_PRODUCTION")),
        upstream_subway_headers=subway_headers,
        upstream_njt_identity=njt_identity,
        upstream_njt_refused=njt_archive_refused,
        upstream_njt_witness=njt_witness,
        upstream_njt_witness_fault=njt_witness_fault,
        upstream_njt_downloaded_at=njt_downloaded_at,
        upstream_njt_content=njt_content,
        upstream_untaken=untaken,
    )
    results += production
    # Keyed by production's feed names, and only the two this run reads a content clock
    # of in the way production dates that feed: every other feed has no direct read here,
    # so it can never be called upstream-only.
    direct = {"subways": subway_headers, "railroads": railroad_headers}
    return results, upstream_only(results, reading, direct, now)


def format_lines(results: list[Result]) -> str:
    """One aligned line per check for the run log, a static line's identity last."""
    return "".join(f"{r.status:4}  {r.name}: {printed_detail(r)}\n" for r in results)


def format_summary_table(results: list[Result]) -> str:
    """A GitHub-flavored markdown table for the Actions job summary, a static line's
    identity last."""
    lines = ["| Check | Status | Detail |", "| --- | --- | --- |"]
    for r in results:
        detail = printed_detail(r).replace("|", "\\|")
        lines.append(f"| {r.name} | {r.status} | {detail} |")
    return "\n".join(lines) + "\n"


# Two of upstream_only's loud reasons, named so alarm_line can tell the run it explains (one
# FAIL, production:healthz, on feed-content-stale) from the others by the verdict alone.
_NO_CLASSIFICATION = "production:healthz has no classification to read"
_NOT_STALE = "production:healthz does not report feed-content-stale"


class UpstreamVerdict(NamedTuple):
    """The alarm's verdict on a run (upstream_only): whether it is upstream-only, its
    reasons (feed by feed why it is, or each reason it is not), and, when it is, the feeds
    it names."""

    quiet: bool
    reasons: tuple[str, ...]
    feeds: tuple[StaleFeed, ...]


def _direct_read(
    feed: StaleFeed, headers: Mapping[str, float | None] | None, now: float
) -> tuple[bool, str, float | None]:
    """Whether this run's own read of the feed's upstream also finds its content past the
    app's cutoff, what that read found, and the clock it judged (the oldest it compared),
    None when it found none to judge.

    For railroads it is each system production names, by its header, which is the clock
    production dates that system by; a system this run has no dated read of, or one
    production names under a name outside the closed set, cannot be compared. For any
    other feed it is the oldest header this run read of it, as production folds its
    groups' headers with min() (feeds/subway.py). Ages are taken against the run's clock,
    which this run's fetches come after, so they can only read young: an error toward
    loud. The edge is the app's: past means FEED_STALE_AFTER_S or more."""
    cutoff = int(FEED_STALE_AFTER_S)
    if not headers:
        return False, "this run has no direct read of it", None
    if feed.name == "railroads":
        if not feed.systems:
            return False, "production names no system to compare with this run's read", None
        if feed.unnamed_systems:
            unread = _plural(feed.unnamed_systems, "system")
            return False, f"production names {unread} this run has no read of", None
        reads, clocks = [], []
        for system in feed.systems:
            clock = headers.get(system)
            if clock is None:
                return False, f"this run has no dated read of {system}'s header", None
            age = now - clock
            read = f"this run's own read of {system}'s header is {int(age)}s old"
            if age < FEED_STALE_AFTER_S:
                return False, f"{read}, inside the app's {cutoff}s", clock
            reads.append(read)
            clocks.append(clock)
        return True, " and ".join(reads), min(clocks)
    dated = [clock for clock in headers.values() if clock is not None]
    if not dated:
        return False, "this run has no dated read of it", None
    oldest = min(dated)
    age = now - oldest
    read = f"this run's own read of its oldest header is {int(age)}s old"
    if age < FEED_STALE_AFTER_S:
        return False, f"{read}, inside the app's {cutoff}s", oldest
    return True, read, oldest


def upstream_only(
    results: list[Result],
    reading: HealthReading | None,
    upstream: Mapping[str, Mapping[str, float | None]],
    now: float,
) -> UpstreamVerdict:
    """Whether a run is UPSTREAM-ONLY, and why or why not. Pure: the run's results, what
    production:healthz read (HealthReading, None when it read no classification), this
    run's own reads of upstream content clocks keyed by production's feed names, and the
    run's clock.

    THE CASE. Since about 05:54 UTC on 2026-12-06 the LIRR's public feed has published in
    snapshots about ten minutes apart. Production polls it correctly and reports
    feed-content-stale, so every scheduled run was red and pushed at high priority for
    something nobody here can fix. Ben chose quiet for that shape on 2026-12-06: the run
    stays red and its lines are unchanged, the push goes at ntfy's low priority with a
    title that says so, and no issue is opened (monitor_push, monitor_issue).

    UPSTREAM-ONLY WHEN ALL OF THESE HOLD, and loud otherwise, with every one that fails
    named:
      1. production:healthz is the run's only FAIL;
      2. that line's failing codes are exactly feed-content-stale, with no unrecognized
         code (a WARN code beside it fails nothing, as a run of WARNs pushes nothing);
      3. for every feed /api/status serves past the app's cutoff, production's poll is
         fresh (under FEED_STALE_AFTER_S) and carries no error, and a feed served under a
         name outside the closed set fails this;
      4. this run's own read of that feed's upstream also finds its content past the
         cutoff (_direct_read), and production holds content no older than that read: its
         content clock (StaleFeed.content_clock) is not before the header this run read.
         Where this run has no direct read of it (path, ferry, NJ Transit and buses
         today), it is not upstream-only.
    So the run is quiet only when production is doing its job and the upstream itself,
    read from outside, is the one publishing old content. The second half of rule 4 is the
    adversarial round's F1: without it a production holding content an hour old (a stuck
    mirror, a fold that kept a dead clock) passed for upstream-only whenever the upstream
    happened to be past the cutoff too, as the LIRR's ten-minute snapshots are most of the
    time. It compares the publisher's clocks on both sides, so it needs no band: if the
    upstream publishes between production's last poll and this run's read, production
    reads as behind and the run is loud, which is the side to err on.

    ONE KNOWN GAP (the adversarial round's F3, kept): the feeds named come from the
    /api/status payload read first, and the code from /healthz, read some seconds later
    (after the served_at probe). A feed with no direct read that crosses the cutoff in
    between is counted by the probe and not named here, so that run alone can go quiet.
    No pair of reads closes it, the probe names no feed, and a feed that stays stale makes
    the next run loud."""
    cutoff = int(FEED_STALE_AFTER_S)
    loud: list[str] = []
    fails = [r.name for r in results if r.status == FAIL]
    others = [name for name in fails if name != "production:healthz"]
    if others:
        loud.append("a FAIL besides production:healthz: " + ", ".join(others))
    if "production:healthz" not in fails:
        loud.append("production:healthz is not a FAIL")
    if reading is None:
        loud.append(_NO_CLASSIFICATION)
        return UpstreamVerdict(False, tuple(loud), ())
    besides = [code for code in reading.failing if code != "feed-content-stale"]
    if besides:
        loud.append("production:healthz also fails on " + ", ".join(besides))
    if "feed-content-stale" not in reading.failing:
        loud.append(_NOT_STALE)
    if reading.unknown:
        loud.append(f"production:healthz reports {_plural(reading.unknown, 'unrecognized code')}")
    if reading.unnamed:
        loud.append(f"{_plural(reading.unnamed, 'feed')} past the cutoff with an unrecognized name")
    if not reading.stale and not reading.unnamed:
        loud.append(f"/api/status names no feed past the app's {cutoff}s cutoff")
    quiet: list[str] = []
    for feed in reading.stale:
        problems = []
        if feed.poll_age_s is None:
            problems.append("production's poll age is unreadable")
        elif feed.poll_age_s >= FEED_STALE_AFTER_S:
            problems.append(
                f"production's poll is {feed.poll_age_s:.1f}s old, past the app's {cutoff}s"
            )
        if feed.poll_error:
            problems.append(f"production's poll carries an error ({feed.poll_error})")
        corroborated, read, read_clock = _direct_read(feed, upstream.get(feed.name), now)
        if not corroborated:
            problems.append(read)
        elif feed.content_clock is None:
            problems.append("production's content clock is unreadable")
        elif read_clock is not None and feed.content_clock < read_clock:
            behind = int(read_clock - feed.content_clock)
            problems.append(f"production's content is {behind}s older than this run's own read")
        if problems:
            loud.append(f"{feed.label}: " + "; ".join(problems))
        else:
            quiet.append(
                f"{feed.label}: production's poll is fresh and carries no error, and {read}, "
                "no newer than production's"
            )
    if loud:
        return UpstreamVerdict(False, tuple(loud), ())
    return UpstreamVerdict(True, tuple(quiet), reading.stale)


def alarm_line(results: list[Result], verdict: UpstreamVerdict | None) -> str:
    """ONE LINE UNDER THE JOB SUMMARY'S TABLE: which alarm the run sends, and why (Release 2,
    Step 2's ruling 5, owed since PR #162's F7). Pure over the run's results and the
    alarm's verdict (upstream_only); it decides nothing, it reads what monitor_push and
    monitor_issue will do with them:
      - no FAIL: none, since nothing is pushed;
      - the verdict quiet: a quiet push at low priority and no issue, naming the feeds the
        verdict names;
      - otherwise loud: a push at high priority, with the count of FAILs. And where the
        run's only FAIL is production:healthz and it reports feed-content-stale, yet the run
        is loud, the verdict's reasons, which until this line were shown nowhere: the case
        PR #162's quiet push was built for, made loud by something the operator should see
        (another failing code beside it among them, which the reasons then name).
    Escaped as format_summary_table escapes a cell, its pipes, so no reason can split a
    row of the table above it."""
    fails = [r.name for r in results if r.status == FAIL]
    if not fails:
        line = "Alarm: none, no FAIL, so nothing is pushed"
    elif verdict is not None and verdict.quiet:
        named = ", ".join(feed.label for feed in verdict.feeds)
        line = f"Alarm: quiet, a low-priority push and no issue: upstream only ({named})"
    else:
        line = f"Alarm: loud, a high-priority push: {_plural(len(fails), 'FAIL')}"
        explains = (
            fails == ["production:healthz"]
            and verdict is not None
            and _NO_CLASSIFICATION not in verdict.reasons
            and _NOT_STALE not in verdict.reasons
        )
        if explains and verdict is not None:
            line += (
                "; production:healthz, the only FAIL, reports feed-content-stale, and the run is "
                "loud because: " + "; ".join(verdict.reasons)
            )
    return line.replace("|", "\\|") + "\n"


# THE PUSH'S HAND-OFF (backend/scripts/monitor_push.py, the design's Q5 (a)). The workflow
# names a file under runner.temp here, and its last step, which runs only when the job has
# failed, reads the FAILs from it and pushes them to the operator's phone.
PUSH_FILE_VAR = "MONITOR_PUSH_FILE"


def push_file_body(results: list[Result], verdict: UpstreamVerdict | None = None) -> str | None:
    """The run's FAILs, name and detail in the monitor's order, and its counts, as JSON
    for the push step; None when nothing FAILed. And, only when the run is upstream-only
    (`verdict`, upstream_only's), that verdict: the feeds it names and its reasons, under
    "upstream_only", which the push sends at low priority and the issue step answers with
    no issue. A loud run's file carries no such key, so it is byte for byte what it was.

    None writes no file, and the absence is half the hand-off: the push step reads a
    missing file as a run that never got this far, so a file must exist exactly when the
    run has FAIL lines to show. Only FAILs travel because only FAILs fail the run, and
    the counts are the summary line's three numbers, so the file says what that line
    says to whoever reads it from the runner.

    EACH FAIL'S REASONS ONLY, never what a static line downloaded (Result.identity), which
    the run log and the job summary keep. A static FAIL's identity fills most of the 600
    characters the push keeps of a detail, and the push drops whole lines from the end to
    fit its 3,000 bytes (monitor_push.DETAIL_CHARS, MESSAGE_BYTES), so five static FAILs
    with theirs pushed both production lines out of the message (the adversarial round's
    F3, measured; Claude's pass at 2339e1e took its option (b)). A phone needs the reason
    to decide whether to look; the hashes are read in the run."""
    fails = [r for r in results if r.status == FAIL]
    if not fails:
        return None
    body: dict[str, object] = {
        "fails": [{"name": r.name, "detail": r.detail} for r in fails],
        "counts": {
            "fail": len(fails),
            "warn": sum(1 for r in results if r.status == WARN),
            "checks": len(results),
        },
    }
    if verdict is not None and verdict.quiet:
        body["upstream_only"] = {
            "feeds": [{"name": feed.name, "systems": list(feed.systems)} for feed in verdict.feeds],
            "reasons": list(verdict.reasons),
        }
    return json.dumps(body)


def _write_push_file(path: str, body: str) -> None:
    """Write the push's hand-off, and on any error say so in one line and go on.

    The run's result is its checks. A file for a notification is not one of them, so
    failing to write it must not change the exit code, raise out of main(), or stop the
    summary below it; the push step then reports the run as unfinished, which still
    tells the operator to look. Only the exception's class is printed, as anywhere a
    path or an upstream string could ride in its text."""
    try:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(body)
    except Exception as exc:
        sys.stdout.write(
            f"::warning::could not write the push file ({type(exc).__name__}); "
            "this run's result is unchanged\n"
        )


def main() -> int:
    env = dict(os.environ)
    now = time.time()
    fetch = make_httpx_fetcher()
    results, verdict = _run_all(fetch, time.sleep, now, env, clock=time.time)

    sys.stdout.write(format_lines(results))

    # Straight after the lines, before the job summary: a summary file that cannot be
    # written stops main() with a traceback, and the push should still carry the FAILs.
    push_path = env.get(PUSH_FILE_VAR)
    push_body = push_file_body(results, verdict)
    if push_path and push_body is not None:
        _write_push_file(push_path, push_body)

    summary_path = env.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(format_summary_table(results))
            # Where the table is, and nowhere else: the run log's lines and the push are
            # unchanged (ruling 5).
            fh.write("\n" + alarm_line(results, verdict))

    fails = [r for r in results if r.status == FAIL]
    warns = [r for r in results if r.status == WARN]
    sys.stdout.write(f"\n{len(fails)} FAIL, {len(warns)} WARN, {len(results)} checks total\n")
    # Exit non-zero ONLY on a FAIL. WARNs always appear but never fail the run,
    # so the schedule stays green through the normal, expected conditions.
    return 1 if fails else 0


if __name__ == "__main__":
    # The monitor's value is that it watches the REAL upstreams from outside the
    # app, so it refuses to start if anything has redirected them (C6 made every
    # endpoint overridable; see backend/env_seams.assert_unset).
    #
    # AT THE ENTRY POINT, not inside main(). main() is driven directly by a unit
    # test, and a guard in there would make that test fail whenever a developer had
    # one of these set in their shell or .env, which the README presents as a
    # supported way to point a feed at a mirror. The real invocation is the script,
    # and the script is what CI runs, so guarding here loses no protection.
    env_seams.assert_unset("the contract monitor")
    sys.exit(main())
