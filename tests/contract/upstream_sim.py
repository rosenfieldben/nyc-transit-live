"""A controllable stand-in for every upstream the app polls (C6).

WHY THIS EXISTS. The hermetic suites test each layer against a stub of its
neighbour: pytest injects an httpx client, Playwright serves mock.js. Both are
fast and neither can catch the failure the third audit's closing diagnosis names,
where the backend, the envelopes and the frontend are each locally correct and the
composite a rider sees still lies. Catching that needs the REAL app polling a real
socket, with the thing on the other end under a test's control.

WHAT IT SERVES. One HTTP server, one path per upstream, matching the shapes PR 1's
env seams point at. GTFS-RT bodies are built FROM the committed golden fixtures
rather than handwritten, so entity counts, id formats and field population stay
realistic; the only thing rewritten is time. Static archives are derived from the
committed stops fixtures for the same reason, and PATH's is the committed GTFS
fixture verbatim. Poisoned bodies are raw bytes.

HOW A TEST DRIVES IT. Not by sleeping. Every feed carries a MODE and a FETCH
COUNT, both readable and writable over a control endpoint, so a scenario reads

    sim.set_mode("MNR", "frozen")
    sim.await_polls("MNR", 2)          # the app has now polled it twice, frozen

instead of guessing how long two polls take. That is the whole determinism story:
the observable a test waits on is the app's own behavior, never the clock. See
tests/contract/README.md for the rules this suite holds itself to.

THE MODES, and what each one models:
  live     the upstream is healthy and publishing; every fetch gets a body stamped
           NOW, so the app sees genuinely fresh data.
  frozen   the upstream is up but STUCK: byte-identical bodies forever, with the
           timestamp frozen at the moment of freezing. Deliberately NOT the same as
           an outage, and not a substitute for one: the fetch still succeeds, so
           every per-system health signal stays green and nothing is retained. The
           C2 scenarios therefore use `error`; `frozen` is what
           test_a_frozen_upstream_leaves_every_liveness_signal_green pins.
  empty    a successful 200 carrying b"" on the GET feeds. The C3 premise:
           ParseFromString(b"") SUCCEEDS, so this is the silent-failure shape a
           lenient decoder reports as a healthy feed with zero vehicles. IT MEANS
           SOMETHING ELSE ON THE TWO NJT ROUTES: a 13-byte header-only feed, which
           is the overnight shape the probe actually recorded (decoder law 6). See
           serve_njt_rt.
  error    a 503, for the ordinary transport failure.
  stale    a successful 200 carrying a body whose CONTENT CLOCK is already
           STALE_CONTENT_BY_S behind. Distinct from `frozen`, which starts at age
           zero and only becomes stale after 90 seconds of waiting that this
           tier's budget cannot afford: `stale` is the same end state reached
           immediately. The fetch succeeds and the poll advances, so every
           liveness signal stays green and only the content age shows it.
  zero-bytes  a successful 200 carrying literally nothing, ON ANY ROUTE INCLUDING
           THE NJT ONES. It exists because `empty` cannot express it there, and
           because NJ Transit's ALERTS endpoint really does answer this way when it
           has no active rail alerts (observed 2026-09-07; the app reads it as a
           served state, see feeds.njt_alerts_served_empty). On a GET feed it is
           the same bytes `empty` already serves, which is deliberate: the same
           mode name must mean the same thing everywhere, and a scenario that wants
           the zero-byte shape can say so without knowing which kind of route it is
           talking to.
  one-byte THE CONTROL FOR zero-bytes, and the reason it is a mode rather than a
           test constant: the served-empty rule must not widen from "no bytes" to
           "not enough bytes", so the scenario that proves the empty body is served
           has to be able to prove that ONE byte is still an outage, through the
           same route, in the same app lifetime.
Static archives take a publication NAME instead (good, headers-only-stops,
missing-member, corrupt-zip, no-shapes, unreadable-trips, damaged-shapes), because
"what did upstream publish" is the question there, not "is it up".

THE FIVE PUBLIC ARCHIVES ANSWER CONDITIONAL REQUESTS (Release 2, Step 4b). The subway's, the
LIRR's, Metro-North's, PATH's and the ferry's are served with an ETag and a Last-Modified,
both derived from the body, and a request that carries either back is answered 304 with no
body, as each real publisher answered it (docs/design/static-refresh.md, 2.2). So whatever
changes a body changes its two validators with it: republish(), which is a publisher
replacing its archive, and set_publication(), which is one replacing it with something bad.
archive_counts() says what each archive was asked and what that cost. The six bus archives
send no validators here, since nothing in the app sends one back to them yet.

NJ TRANSIT IS THE ONE UPSTREAM HERE THAT IS NOT A GET (15a). Every RailData
endpoint is POST multipart/form-data with a token as a form field, and the token
is minted by POSTing credentials to getToken. So the simulator grows two POST
routes and a third axis of control beside MODE and PUBLICATION: a TOKEN MODE
(`ok`, `reject-first`, `server-error`) that decides what getGTFS does with the
token it is handed. That axis exists for one fact the probes pinned and nothing
else in this repo has to survive: NJ TRANSIT ANSWERS A DEAD TOKEN WITH HTTP 500
AND {"errorMessage":"Invalid token."}, not 401 or 403, so a poller that reads it
as a server error backs off forever while the fix is a re-mint. `reject-first`
reproduces exactly that; `server-error` is the same-class control that must NOT
be mistaken for it.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
import struct
import threading
import time
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlparse

from google.transit import gtfs_realtime_pb2 as pb

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO_ROOT / "backend" / "tests" / "fixtures"

# The eight subway line groups, keyed as feeds/subway.py keys them. The URL suffix
# is the tail the app appends to SUBWAY_RT_BASE, and the empty string for "1-7+S"
# is not a typo: that group fetches the bare base, which is the one shape a
# simulator serving only suffixed paths would leave 404ing.
SUBWAY_GROUPS = {
    "1-7+S": "",
    "ACE": "-ace",
    "BDFM": "-bdfm",
    "G": "-g",
    "JZ": "-jz",
    "NQRW": "-nqrw",
    "L": "-l",
    "SIR": "-si",
}

ALERT_FEEDS = ("subway", "bus", "LIRR", "MNR", "ferry")

# The six borough zips bus_static.BUS_GTFS_URLS asks for, keyed by the tail it
# appends to BUS_STATIC_BASE. One simulator archive each; see _build_state.
BUS_BOROUGHS = {
    "manhattan": "gtfs_m",
    "brooklyn": "gtfs_b",
    "bronx": "gtfs_bx",
    "queens": "gtfs_q",
    "staten_island": "gtfs_si",
    "mta_bus_co": "gtfs_busco",
}

# The archives with a public URL that the app's refresh checks (Release 2, Step 4b), by this
# simulator's keys: the ones served with validators.
PUBLIC_ARCHIVES = ("subway", "lirr", "mnr", "path", "ferry")

# Every mode a feed may be put into, and every publication an archive may serve.
# Enumerated so set_mode/set_publication can REJECT a name instead of storing it:
# an unknown publication used to surface as a KeyError inside a handler thread,
# which the app sees as a connection reset, i.e. a plausible transport failure
# rather than the control-plane typo it actually is.
MODES = ("live", "frozen", "empty", "error", "stale", "zero-bytes", "one-byte")

# The one byte `one-byte` serves. 0x00 is not a valid protobuf tag, so this is
# garbage to any parser rather than a truncated-but-plausible message: what the
# control has to prove is that the served-empty rule keys on "no bytes at all", and
# the cheapest counterexample to that is the smallest body that is not empty.
ONE_BYTE_BODY = b"\x00"

# How far behind `stale` backdates a feed's content clock. Must exceed the app's
# FEED_STALE_AFTER_S (90, cache.py), and that constant is deliberately NOT
# overridable, so unlike every other cadence this tier compresses, this one cannot
# be shrunk: a scenario has to arrive already stale rather than wait to become so.
# 300 matches the hermetic suite's own _stale helper.
STALE_CONTENT_BY_S = 300.0
PUBLICATIONS = (
    "good",
    "headers-only-stops",
    "missing-member",
    "corrupt-zip",
    "no-shapes",
    "unreadable-trips",
    "damaged-shapes",
    "damaged-stop-times",
    # Release 2, Step 3: NJ Transit's publication with Newark Penn's stop id renumbered 112 ->
    # 9112, 2026-11-03's shape at this tier's scale. NJ Transit's archive alone serves it, and
    # while it does the trip updates call at 9112 too, so the trains are on it.
    "renumbered",
    # Release 2, Step 4c: a public archive with one station renamed and nothing else changed, the
    # smallest republication a rider can see. The five public archives serve it, and every train
    # joins it as it joined the good one.
    "renamed",
)

# What NJ Transit's getGTFS does with the token it is handed. Enumerated and
# validated for the same reason MODES and PUBLICATIONS are: an unknown name must
# be a 400 from the control endpoint, never a mystery failure the app reports as a
# bad upstream.
#
#   ok            every token this simulator minted is accepted.
#   reject-first  THE PROBE'S MOST DANGEROUS FACT, reproduced. The first token
#                 ever minted is refused with HTTP 500 and {"errorMessage":"Invalid
#                 token."}, the exact body NJ Transit serves for a dead token, and
#                 every token after it is accepted. A loader that re-mints once
#                 recovers inside one attempt; one that classifies 500 as an outage
#                 never does. Set it once NJ Transit has accepted that token: since
#                 Audit 6 a fresh token (never accepted, minted moments ago) buys no
#                 re-mint, so set at launch it is a refused fresh token, not expiry.
#   server-error  THE CONTROL. A genuine HTTP 500 with a DIFFERENT body, forever.
#                 It must not provoke a mint and must classify as an attempt
#                 failure. Without it, "re-mint on invalid token" and "re-mint on
#                 any 500" are indistinguishable, and the second one spends mints
#                 out of ten a day per account on every real NJT outage.
#   redirect      AUDIT 4, F2. getToken answers every mint with a 307 whose
#                 Location names NJT_REDIRECT_PATH on this same simulator, and that
#                 route counts what arrives and hands out a working token. httpx
#                 re-sends a POST body on a 307, so a loader that follows delivers
#                 the username and password to the Location and then looks
#                 perfectly healthy; one that never follows fails the attempt on the
#                 status and the arrival counter stays at zero. The Location is on
#                 this simulator rather than a second origin because the counter is
#                 the witness and a second listener would add nothing to it; the
#                 cross-origin half of the claim is carried by the hermetic
#                 transport tests in backend/tests.
#   reject-all    AUDIT 6, A01. Every mint is answered with a working-looking token
#                 and every token is refused with NJ Transit's exact invalid-token
#                 body, on every route. A mint that works and buys nothing is the
#                 shape the cooldown used to miss: the mint succeeding ended the
#                 hold, so every poll minted again. The app must treat a refused
#                 fresh token as a failed mint, and stop asking.
#   quota         THE DAILY BUDGET, SPENT. getToken answers every mint HTTP 500 with
#                 a body whose errorMessage begins "Daily usage limit", which is what
#                 NJ Transit does after the tenth mint of an Eastern day (observed
#                 2026-09-02). The status is the SAME 500 that server-error and
#                 reject-first use, and that is the whole difficulty: three different
#                 answers wear one status code and the app has to tell them apart
#                 from the body alone. One that gets it wrong reports a spent budget
#                 as an NJ Transit outage and sends its operator hunting one.
TOKEN_MODES = ("ok", "reject-first", "reject-all", "server-error", "redirect", "quota")

# Where the `redirect` token mode points a mint. Same simulator, its own route, so
# a credential that follows the redirect is COUNTED rather than lost.
NJT_REDIRECT_PATH = "/njt/getToken/elsewhere"

# Byte-for-byte what the 2026-08-05 probes recorded for a rejected token. Written
# as one literal so a test can assert against the same string the app sniffs for.
NJT_INVALID_TOKEN_BODY = b'{"errorMessage":"Invalid token."}'

# The daily-cap refusal. Only the PREFIX was observed, so the tail here is this
# simulator's invention, and it carries a token-shaped canary on purpose: a scenario
# asserts that nothing after the prefix reaches the backend log, which is the F3
# claim on the one getToken body the app is now allowed to read at all.
NJT_QUOTA_CANARY = "canary-tok-0123456789"
NJT_QUOTA_BODY = (
    b'{"errorMessage":"Daily usage limit of 10 reached. Token '
    + NJT_QUOTA_CANARY.encode()
    + b' was the last."}'
)

# A genuine NJT server error: same status, different body. The whole point is that
# only the BODY tells them apart.
NJT_SERVER_ERROR_BODY = b'{"errorMessage":"An unexpected error occurred."}'


@dataclass
class Feed:
    """One realtime upstream: how to build its body, and what it is doing now."""

    key: str
    template: bytes  # the golden fixture this feed's bodies are derived from
    mode: str = "live"
    fetches: int = 0
    frozen_body: bytes | None = None
    # Vehicles drift this far east per generation so the frontend has real
    # movement to interpolate; 0 for feeds with no vehicles.
    drift_deg: float = 0.0
    generation: int = 0


class Validators(NamedTuple):
    """The two response headers a client can send back to ask "has this changed?", None for
    one the publisher does not send."""

    etag: str | None = None
    last_modified: str | None = None

    def headers(self) -> dict[str, str]:
        sent = {"ETag": self.etag, "Last-Modified": self.last_modified}
        return {name: value for name, value in sent.items() if value is not None}

    def match(self, if_none_match: str | None, if_modified_since: str | None) -> bool:
        """Whether a request carrying these headers is answered 304 (RFC 9110, 13.2.2): the tag
        decides wherever one is carried, compared weakly, so W/"x" and "x" are one tag, and
        the date is read only where no tag is.

        THE DATE IS COMPARED FOR EQUALITY. A real publisher's 304 says "not since then", which
        is the same thing here: the only date the app sends back is one it was given, and this
        simulator derives its dates from the body, so a later publication's can be earlier."""
        if if_none_match is not None:
            carried = re.findall(r'"[^"]*"', if_none_match)
            return self.etag is not None and self.etag.removeprefix("W/") in carried
        return if_modified_since is not None and if_modified_since == self.last_modified


# The year the derived Last-Modified dates fall in, 2025: before any run of this tier, since a
# date later than the response's own is one no publisher may send (RFC 9110, 8.8.2.1).
_LAST_MODIFIED_FROM = 1735689600
_LAST_MODIFIED_SPAN_S = 365 * 86400


def _validators_of(body: bytes) -> Validators:
    """What a publisher sends with `body`: a tag that is its MD5, as S3 tags the subway's and
    both railroads' (docs/design/static-refresh.md, 2.2), and a date the same digest picks. Two
    bodies differ in both, and one body has the same two at every request."""
    digest = hashlib.md5(body, usedforsecurity=False).hexdigest()
    at = _LAST_MODIFIED_FROM + int(digest, 16) % _LAST_MODIFIED_SPAN_S
    return Validators(f'"{digest}"', formatdate(at, usegmt=True))


@dataclass
class Archive:
    """One static GTFS upstream: which publication it is currently serving."""

    key: str
    publication: str = "good"
    fetches: int = 0
    bodies: dict[str, bytes] = field(default_factory=dict)
    # The members every publication in `bodies` was built from, so republish() can change one
    # table and build them all again.
    members: dict[str, str] = field(default_factory=dict)
    # What answering cost, beside `fetches`: how many of the requests got a 304, and the body
    # bytes sent with the others. A conditional check that finds nothing new is the first
    # moving and the second standing still.
    not_modified: int = 0
    body_bytes: int = 0
    # Set by set_validators() for a scenario about a publisher that sends one of the two, or a
    # weak tag; None where they are the body's own (_validators_of).
    sends: Validators | None = None

    def body(self) -> bytes:
        return self.bodies[self.publication]

    def validators(self) -> Validators:
        if self.key not in PUBLIC_ARCHIVES:
            return Validators()
        return self.sends if self.sends is not None else _validators_of(self.body())


@dataclass
class NjtApi:
    """NJ Transit's credentialed API surface: the mint counter and the token mode.

    SEPARATE FROM Archive rather than folded into it, because the two answer
    different questions and a scenario asserts on both at once: the Archive says
    what NJ Transit PUBLISHED (good, headers-only, ...), this says what it did with
    the TOKEN. The token-expiry scenario needs a good publication AND a rejected
    token simultaneously, which one field could not express.

    `mints` is the number the conservation claim is made against: "the loader
    succeeded with exactly two mints" is an assertion about this counter, not about
    a log line.
    """

    token_mode: str = "ok"
    # TWO COUNTERS, for the reason njt_auth.TokenCache carries two: `mints` counts
    # tokens ISSUED, `mint_requests` counts getToken POSTS RECEIVED. A request that
    # this simulator refuses (missing credentials) never becomes a token, so a
    # scenario asserting only on `mints` is blind to exactly the traffic that spends
    # a real rate cap. Every conservation claim here reads BOTH.
    mints: int = 0
    mint_requests: int = 0
    gtfs_requests: int = 0
    # 15b: the two realtime routes, counted together. Separate from gtfs_requests
    # because the conservation claim is about mints ACROSS all three consumers, so
    # a scenario has to be able to say "the archive was fetched once and realtime
    # many times, and there was still exactly one mint".
    rt_requests: int = 0
    # Tokens this simulator has issued, in order. reject-first keys on POSITION:
    # the FIRST token ever minted is the dead one, everything after it is live,
    # which is what models "the token we were holding expired" rather than "the
    # endpoint is flaky".
    issued: list[str] = field(default_factory=list)
    # POSTs that arrived at NJT_REDIRECT_PATH carrying a username and password:
    # the credentials delivered to a redirect's Location. Under `redirect` this is
    # the number a scenario asserts is ZERO, and it is counted only when the body
    # really carried the secret so a stray empty POST cannot fake the finding.
    redirect_arrivals: int = 0
    # WHEN each getToken POST arrived, on this process's monotonic clock (Audit 6,
    # A01). A count cannot tell a re-mint inside one attempt from a mint on the next
    # one after a hold; the spacing between two POSTs can, and only as a lower bound,
    # since a slow machine can only widen it.
    mint_times: list[float] = field(default_factory=list)


def _restamp(raw: bytes, now: float, drift_deg: float = 0.0, generation: int = 0) -> bytes:
    """Rewrite a golden fixture's clock to `now`, optionally moving its vehicles.

    The captures are months old, so serving them verbatim would have the app
    correctly judge every feed stale before a scenario even started. Only time and
    position are touched; entity ids, trip descriptors, stop sequences and every
    other field stay exactly as the real upstream published them, which is the
    point of building on captures rather than handwriting protobufs.

    THE SHIFT IS ONE DELTA FOR THE WHOLE FEED, never a per-field stamp. The
    capture's internal spacing is data: PATH's identity matcher discriminates
    trains sharing a (route, direction, stop) slot BY their predicted arrival
    times, so collapsing every arrival onto a single value would leave two trains
    at one platform indistinguishable, fail the matcher's bilateral-uniqueness
    check, and churn every id on every poll. Shifting preserves it exactly.

    WHAT IS DELIBERATELY NOT SHIFTED, and the consequence: trip.start_date and
    trip.start_time. Those two feed feeds.shared._trip_start_ts, which is the sole
    input to the TRIP_START_GRACE_S "has this trip departed yet" gate in the subway
    and railroad decoders. Left at capture values they sit weeks in the past, so the
    gate never fires and IS INERT THROUGHOUT THIS TIER -- deleting it would not fail
    a single scenario here. It cannot be fixed by shifting: _trip_start_ts derives
    the start from service-day midnight plus a prefix of the TRIP ID (centiminutes
    after midnight), so making the gate live would mean rewriting trip ids, and trip
    ids are the identity every matcher and every dedup in the app keys on. Rebasing
    only start_date onto today was measured and is worse: it moves every trip to the
    capture's time of day, which at most run times filters all 160 subway trips and
    empties the map. The gate stays a hermetic-tier claim; see tests/contract/README.md.
    """
    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    # A capture with no header timestamp has no origin to shift from; stamping the
    # header and leaving the entity times alone is the only honest thing left, and
    # every committed capture does carry one, so this is a guard rather than a path.
    delta = int(now) - feed.header.timestamp if feed.header.timestamp else 0
    feed.header.timestamp = int(now)
    for entity in feed.entity:
        if entity.HasField("vehicle"):
            vehicle = entity.vehicle
            if vehicle.timestamp:
                vehicle.timestamp += delta
            if drift_deg and vehicle.HasField("position"):
                vehicle.position.longitude += drift_deg * generation
        if entity.HasField("trip_update"):
            if entity.trip_update.timestamp:
                entity.trip_update.timestamp += delta
            for stop_time in entity.trip_update.stop_time_update:
                for when in (stop_time.arrival, stop_time.departure):
                    if when.time:
                        when.time += delta
    return feed.SerializeToString()


def _njt_empty_feed(now: float) -> bytes:
    """A VALID GTFS-RT feed with a header and no entities.

    The overnight state the probe recorded as a 13-byte body (decoder law 6), and
    the reason NJT's "empty" mode cannot reuse the zero-byte body the keyless
    feeds use: zero bytes is a C3 parse failure and the app is right to record it
    as one. Zero TRAINS is a served state; zero BYTES is an outage, and a scenario
    about the first must not accidentally be about the second.
    """
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(now)
    return feed.SerializeToString()


def _alerts_body(raw: bytes, now: float, ends_in_s: float | None) -> bytes:
    """The alerts fixture, restamped, with every alert's active window rewritten.

    `ends_in_s` is what makes C1's expiry observable inside a short scenario: set
    it to a few seconds and every alert in the feed goes inactive at a moment the
    test chose, while the feed itself stays frozen. That is the exact shape C1 is
    about, an alert that must disappear because its window closed rather than
    because a poll succeeded.
    """
    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    feed.header.timestamp = int(now)
    for entity in feed.entity:
        if not entity.HasField("alert"):
            continue
        alert = entity.alert
        del alert.active_period[:]
        period = alert.active_period.add()
        period.start = int(now) - 3600
        if ends_in_s is not None:
            period.end = int(now + ends_in_s)
    return feed.SerializeToString()


def _csv(header: str, rows: list[str]) -> str:
    return header + "\r\n" + "".join(row + "\r\n" for row in rows)


def _rows(table: str) -> list[dict]:
    """A committed .txt member as dicts. By header NAME, never by column index:
    the fixtures' column orders differ (ferry routes.txt leads with route_id,
    path trips.txt does not), and a positional read would silently pick up the
    wrong field."""
    return list(csv.DictReader(io.StringIO(table)))


_STOPS_HEADER = (
    "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station,wheelchair_boarding"
)


def _stops_table(stops: dict, shape: str) -> str:
    """stops.txt rows for one system, derived from its committed stops fixture.

    THE ARCHIVES ARE BUILT FROM THE SAME CAPTURES AS THE FEEDS, which is what makes
    the sim's two halves agree: the subway golden references platform ids like
    "103N", so an archive of invented stops would place no trains at all and every
    scenario would assert against an empty map. Deriving both from one fixture
    means a train in the feed has a stop in the archive by construction.

    `shape` picks the id convention the loader expects:
      platforms  the subway: fixture ids are platforms (103N/103S), and the parent
                 station is the id minus its trailing direction letter. Both rows
                 are emitted, because C5's gate requires a nonempty PARENT table.
      flat       railroad and ferry: no parent/child split exists in those feeds.

    PATH is deliberately absent from this list: its archive is the committed
    path_gtfs fixture rather than anything synthesized here. See _fixture_members.
    """
    rows: list[str] = []
    if shape == "platforms":
        seen: dict[str, dict] = {}
        for sid, stop in stops.items():
            seen.setdefault(sid[:-1] if sid[-1:] in ("N", "S") else sid, stop)
        for pid, stop in sorted(seen.items()):
            rows.append(f"{pid},{stop['name']},{stop['lat']},{stop['lon']},1,,1")
        for sid, stop in stops.items():
            parent = sid[:-1] if sid[-1:] in ("N", "S") else ""
            rows.append(f"{sid},{stop['name']},{stop['lat']},{stop['lon']},0,{parent},")
    else:
        for sid, stop in stops.items():
            rows.append(f"{sid},{stop['name']},{stop['lat']},{stop['lon']},,,1")
    return _csv(_STOPS_HEADER, rows)


def _archive_members(
    stops: dict, shape: str, routes: tuple[str, str] = ("R1", "R2")
) -> dict[str, str]:
    """A synthesized static archive over `stops`, its two routes named `routes`.

    THE SUBWAY'S ARE REAL ROUTE IDS, "1" and "2". Since the freshness contract's Amendment
    1 (Q1) the app holds every route its static subway index names against the
    route-to-group table, and a route the table lacks raises subway-route-unmapped on
    /healthz, so the invented R1 and R2 made a healthy simulated app report a degraded
    code. The other archives keep R1 and R2: nothing checks their route ids.
    """
    child = next(iter(stops), "1")
    first, second = routes
    return {
        "stops.txt": _stops_table(stops, shape),
        "routes.txt": _csv(
            "route_id,route_short_name,route_long_name,route_color",
            [f"{first},{first},Contract Line,00839C", f"{second},{second},Contract Branch,EE352E"],
        ),
        "trips.txt": _csv(
            "route_id,service_id,trip_id,trip_headsign,direction_id,shape_id",
            [f"{first},wk,t1,Uptown,0,s1..N01R", f"{second},wk,t2,Downtown,1,s2..N01R"],
        ),
        "shapes.txt": _csv(
            "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon",
            [
                "s1..N01R,1,40.70,-74.00",
                "s1..N01R,2,40.71,-74.01",
                "s2..N01R,1,40.72,-74.02",
                "s2..N01R,2,40.73,-74.03",
            ],
        ),
        "stop_times.txt": _csv("trip_id,stop_id,stop_sequence", [f"t1,{child},1", f"t2,{child},1"]),
    }


def _subway_transfers(stops: dict) -> str:
    """transfers.txt for the subway archive: the COMMITTED LIVE TABLE, cut to the
    sim's own stations (claude/subway-hub-definition).

    It is a required member now, so an archive without one would fail the load and
    take the whole subway off this tier's map. The rows are the MTA's own, from
    backend/tests/fixtures/subway_gtfs, keeping only the pairs whose two stations the
    sim's stops table has, which is how the rest of this archive is built: ids that
    agree across the two halves by construction rather than by invention. The capture
    is the 1/7/S group, so Times Square's 127, 725 and 902 are here and join into one
    complex through the real loader; its A27 and R16 are not in the table and are not
    coined."""
    parents = {sid[:-1] if sid[-1:] in ("N", "S") else sid for sid in stops}
    table = (FIXTURES / "subway_gtfs" / "transfers.txt").read_text(encoding="utf-8-sig")
    rows = [
        f"{row['from_stop_id']},{row['to_stop_id']},{row['transfer_type']},{row['min_transfer_time']}"
        for row in _rows(table)
        if row["from_stop_id"] in parents and row["to_stop_id"] in parents
    ]
    return _csv("from_stop_id,to_stop_id,transfer_type,min_transfer_time", rows)


def _zip_of(members: dict[str, str | bytes], drop: tuple[str, ...] = ()) -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in members.items():
            if name not in drop:
                zf.writestr(name, body)
    return buf.getvalue()


def _fixture_members(dirname: str) -> dict[str, str]:
    """A committed GTFS fixture directory, as archive members.

    PATH uses this instead of _archive_members because its realtime feed is joined
    to the archive by ROUTE as well as by stop: build_path_station_order keys the
    13d matcher's successor relation on (route_id, direction_id), and the bridge
    feed names routes 859-862. A synthesized routes.txt cannot name those without
    reinventing the fixture that already sits in backend/tests/fixtures/path_gtfs,
    so PATH borrows the real one and its station order comes out real too.
    """
    return {
        member.name: member.read_text(encoding="utf-8")
        for member in sorted((FIXTURES / dirname).iterdir())
        if member.suffix == ".txt"
    }


def _ferry_members() -> dict[str, str]:
    """The committed ferry GTFS trim, plus the one member it does not carry.

    ferry_static._REQUIRED_MEMBERS includes stop_times.txt and the committed trim
    omits it (the real download's copy is enormous and the routes-per-station work
    that needed it used a synthetic table). So one is synthesized here -- but over
    the REAL dock ids from the trim's own stops.txt, which is the whole point: the
    realtime fixture's stop ids join against real docks or against nothing, never
    against another system's stations by numeric coincidence.

    WHAT THE SYNTHESIS IS NOT GOOD FOR, stated because the failure it would cause is
    the quiet kind: one trip per route calling at every dock means the derived
    routes-per-station index gives all 50 docks all 9 routes. Real service does not
    look like that, and no ferry routes-per-station claim can be made at this tier
    against it. Inventing a per-route dock subset would be no more true and would
    read as though it were, which is the trap the Metro-North substitution fell into;
    a correct table would have to come from the real stop_times.txt.
    """
    members = _fixture_members("ferry_gtfs")
    dock_ids = [row["stop_id"] for row in _rows(members["stops.txt"]) if row.get("stop_id")]
    # One REAL trip id per route, read from the trim's own trips.txt. Synthetic trip
    # ids would parse fine and then fold to nothing: static_routes.fold_stop_routes
    # joins stop_times to routes THROUGH trips.txt, so a trip id that is not in
    # trips.txt contributes no route to any dock.
    first_trip_per_route: dict[str, str] = {}
    for row in _rows(members["trips.txt"]):
        route, trip = row.get("route_id"), row.get("trip_id")
        if route and trip:
            first_trip_per_route.setdefault(route, trip)
    rows = [
        f"{trip},{dock},{seq + 1}"
        for trip in first_trip_per_route.values()
        for seq, dock in enumerate(dock_ids)
    ]
    members["stop_times.txt"] = _csv("trip_id,stop_id,stop_sequence", rows)
    return members


# ---------------------------------------------------------------------------
# NJ Transit realtime (15b): THE TRAP MATRIX
# ---------------------------------------------------------------------------
#
# HANDWRITTEN, and the one place in this simulator where that is the right call.
# Everywhere else a capture beats a synthetic feed because real upstreams carry
# shapes nobody thinks to write down. Here the opposite holds: the shapes under
# test are exactly the ones the 2026-08-05 rush probe NAMED, they must all be
# present in one feed at one moment, and a real capture cannot be relied on to
# contain a partial cancellation and an ADDED trip on the same poll. (ADDED was
# never observed in either probe at all, so no capture will ever carry it.)
#
# EVERY TRIP JOINS THE SYNTHESIZED ARCHIVE ABOVE except the ADDED one, which is
# supposed to miss. The ids here and the ids in _njt_members are two hand-written
# lists that must agree; _njt_static_ids below is asserted against both, so a stop
# or trip renamed on one side fails loudly instead of producing a feed that
# decodes to nothing and a scenario that passes because it found nothing to
# object to.
#
# THE SIX ROWS, and what each one is the trap for:
#
#   T1  healthy       NEC 3800, Newark Penn -> NY Penn. The control. Places, and
#                     serves the arrival at 109 that every "no phantom" claim is
#                     measured against.
#   T3  CANCELED      Trip-level CANCELED, every stop SKIPPED WITH FULL TIMES
#                     (decoder law 1, and 8% of peak Penn stop_time_updates).
#                     THE PHANTOM. Its 109 time is deliberately plausible and
#                     close, so a decoder that reads only the stop level or only
#                     the trip level puts a train that is not running on a
#                     rider's board.
#   T4  partial       Trip-level SCHEDULED, running normally through Newark, then
#                     109 SKIPPED with a plausible delay still attached. The probe
#                     watched this exact shape. Its SURVIVING stop must still
#                     serve; only the dropped one goes.
#   T5  bare SKIPPED  The second observed SKIPPED variant (35 seen): the stop is
#                     marked skipped and carries NO times at all. Ordering must
#                     survive a call with nothing to sort by.
#   T7  headsigned    Skipping Penn while headsigned FOR Penn. Decoder law 2's
#       victim        named victim, kept as its own row because it is the row a
#                     rider would actually act on.
#   A9  ADDED         TWO of them, both with an EMPTY trip_id, which is what the
#       A9b            live feed publishes (36 of 164 trip_updates, all empty).
#                      Route lives on the realtime descriptor only (decoder law 3).
#                      Must be named by their own last stop and stay TWO trains: a
#                      decoder keying on trip_id merges them, and that is 35 trains
#                      vanishing at the scale the real feed runs extras.
NJT_TRAP_TRIPS = ("T1", "T3", "T4", "T5", "T7", "A9", "A9b")

# Stop and trip ids _njt_members publishes, restated so the trap feed can be
# checked against them rather than trusted to match.
_NJT_STATIC_STOPS = ("109", "112", "38")
_NJT_STATIC_TRIPS = ("T1", "T2", "T3", "T4", "T5", "T7")


def _njt_trip_updates(now: float) -> bytes:
    """The trap matrix as a TripUpdates feed, timed relative to `now`.

    Times are minutes either side of now so every trip has a PASSED stop and a
    FUTURE one. That is not decoration: feeds.njt._place needs a call behind the
    train to interpolate from, and feeds.shared.MAX_FUTURE_FIRST_STOP_S drops a
    trip whose first call is implausibly far ahead, so a feed of future-only stops
    would decode to zero trains and every assertion below would pass vacuously.
    The same requirement is recorded at _place in the decoder.
    """
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(now)

    def add(
        trip_id: str,
        entity_id: str,
        route_id: str,
        calls,
        *,
        canceled=False,
        added=False,
    ):
        entity = feed.entity.add()
        entity.id = entity_id
        tu = entity.trip_update
        tu.trip.trip_id = trip_id
        tu.trip.route_id = route_id
        if canceled:
            tu.trip.schedule_relationship = pb.TripDescriptor.CANCELED
        elif added:
            tu.trip.schedule_relationship = pb.TripDescriptor.ADDED
        tu.timestamp = int(now)
        for seq, stop_id, offset_s, skipped, with_times, delay in calls:
            stu = tu.stop_time_update.add()
            # SPARSE AND NON-CONTIGUOUS sequence numbers, matching decoder law 5:
            # stop_sequence is an ordering key and never an index, and a decoder
            # using it to index would fail here rather than in production.
            stu.stop_sequence = seq
            stu.stop_id = stop_id
            if skipped:
                stu.schedule_relationship = pb.TripUpdate.StopTimeUpdate.SKIPPED
            if with_times:
                when = int(now + offset_s)
                stu.arrival.time = when
                stu.departure.time = when + 30
                if delay:
                    stu.arrival.delay = delay
                    stu.departure.delay = delay

    # T1: the healthy control. Left Newark 4 minutes ago, into Penn in 6.
    add(
        "T1",
        "3800",
        "1",
        [(10, "112", -240, False, True, 0), (20, "109", 360, False, True, 0)],
    )
    # T3: THE PHANTOM. Canceled at the trip level, every stop still carrying a
    # full, plausible, nearly-arriving time.
    add(
        "T3",
        "3802",
        "1",
        [(10, "112", -180, True, True, 120), (20, "109", 420, True, True, 120)],
        canceled=True,
    )
    # T4: the partial cancellation. Hoboken passed, Newark still served and still
    # ahead, Penn dropped with a two-minute delay still attached to the dropped row.
    add(
        "T4",
        "3804",
        "1",
        [
            (5, "38", -600, False, True, 0),
            (15, "112", 300, False, True, 0),
            (25, "109", 900, True, True, 120),
        ],
    )
    # T5: the bare SKIPPED variant, and the only westbound row (Penn -> Newark ->
    # Hoboken, PASC 1602). Newark is skipped carrying NO arrival, NO departure and
    # no delay at all, so the ordering pass has to survive a call with nothing to
    # sort by; Hoboken is the future call that keeps the train on the map.
    add(
        "T5",
        "1602",
        "13",
        [
            (5, "109", -300, False, True, 0),
            (15, "112", 0, True, False, 0),
            (25, "38", 600, False, True, 0),
        ],
    )
    # T7: decoder law 2's named victim, and the sharpest row here. It joins a
    # static trip HEADSIGNED "New York" and its only future call is New York,
    # SKIPPED. A decoder that drops the stop but keeps the train shows a rider a
    # train to Penn that will not stop at Penn.
    add(
        "T7",
        "3806",
        "1",
        [(10, "112", -120, False, True, 0), (20, "109", 480, True, True, 0)],
    )
    # A9: ADDED, an extra Northeast Corridor train into Penn. No static trip, so
    # its destination is the last stop of its own update, which is Penn, and its
    # number is entity.id. Routed INTO 109 on purpose: the claim worth making about ADDED
    # is that it reaches a rider's board, not merely that it fails to crash.
    # TWO of them, with EMPTY trip_ids, which is the shape NJ Transit actually
    # publishes: a live capture carried 36 ADDED trips out of 164 trip_updates and
    # every one had trip_id "". One extra could never reveal the hazard, because a
    # collapse needs at least two entities sharing the empty id before merging them
    # is visible; the matrix carried exactly one until that capture landed.
    add(
        "",
        "9001",
        "1",
        [(10, "112", -200, False, True, 0), (20, "109", 540, False, True, 0)],
        added=True,
    )
    add(
        "",
        "9002",
        "1",
        [(10, "112", -160, False, True, 0), (20, "109", 600, False, True, 0)],
        added=True,
    )
    return feed.SerializeToString()


def _njt_members(now: float) -> dict[str, str]:
    """NJ Transit archive members, SYNTHESIZED rather than taken from a fixture.

    THE OPPOSITE CALL FROM PATH AND THE FERRY, and the reason is specific rather
    than convenient. Those two borrow committed GTFS fixtures because their
    REALTIME feeds join to the archive by id, and a synthesized id space either
    matches nothing or (worse) matches by accident. NJ Transit has no realtime in
    this phase at all: 15a is static plus the token plumbing, so there is no join
    for a wrong id to corrupt. What the NJT scenarios assert is the AUTH DANCE and
    the validation pipeline, and neither reads a stop name.

    It also keeps this tier independent of a fixture that cannot be generated
    without credentials. backend/tests/fixtures/njt_gtfs/ is produced by
    backend/scripts/gen_njt_fixture.py against the live credentialed API; until it
    is committed the hermetic goldens are dormant, and the contract tier must not
    be dormant with them.

    THE SHAPE IS THE PROBED SHAPE, though, in every way a validator can see:
      * NO calendar.txt AND NO feed_info.txt. Both are absent from the real feed by
        design, so an archive carrying either would test a loader that does not
        exist. This is the member set njt_static._REQUIRED_MEMBERS was written for.
      * route_type=113 on every route, the GTFS extended "Rail Service" type that
        anything switch-casing 0-7 falls through, with route_text_color EMPTY.
      * calendar_dates.txt carrying ADDED (exception_type=1) rows only, which is
        what the real 8,697-row table is.

    THE SERVICE DATES ARE WRITTEN RELATIVE TO NOW, which is the same rewrite
    _restamp performs on the realtime captures and for the same reason: NJ
    Transit's service-date guard rejects a publication whose schedule has entirely
    expired, so a table of fixed dates would quietly turn every NJT scenario red on
    whatever day it aged past. Only the dates move; nothing else does.
    """
    day = 86400.0
    dates = [
        time.strftime("%Y%m%d", time.localtime(now + offset * day))
        # A week behind through six months ahead: comfortably inside the guard, and
        # wide enough that a scenario running across local midnight cannot land on
        # an empty span.
        for offset in (-7, 0, 1, 30, 180)
    ]
    return {
        "agency.txt": _csv(
            "agency_id,agency_name,agency_url,agency_timezone",
            ["NJT,NJ TRANSIT,https://www.njtransit.com,America/New_York"],
        ),
        # route_type 113 and an EMPTY route_text_color on both, matching the real
        # feed's 12 routes. NEC and PASC are used because the probe named Pascack
        # Valley as the one first-class west-of-Hudson route.
        "routes.txt": _csv(
            "route_id,route_short_name,route_long_name,route_type,route_color,route_text_color",
            [
                "1,NEC,Northeast Corridor,113,EF3E42,",
                "13,PASC,Pascack Valley,113,A2A4A3,",
            ],
        ),
        "stops.txt": _csv(
            "stop_id,stop_code,stop_name,stop_lat,stop_lon",
            [
                "109,NY,New York Penn Station,40.750568,-73.993519",
                "112,NP,Newark Penn Station,40.734924,-74.164581",
                "38,HB,Hoboken,40.734984,-74.027683",
            ],
        ),
        # EVERY TRAP-MATRIX TRIP EXCEPT THE ADDED ONE JOINS HERE, which is what
        # makes the realtime scenarios assert on real headsigns and train numbers
        # rather than on synthesized fallbacks. trip_short_name matches the
        # realtime entity.id on each row, so the decoder's 745-of-745 cross-check
        # stays silent unless something drifts. T7 is headsigned NEW YORK and its
        # realtime row skips New York: decoder law 2's named victim needs the
        # static side to supply the headsign it is lying about.
        # shape_id ARRIVED IN 15c and is the only link between a route and its
        # geometry in this feed: NJT shape_ids encode no route, so the route a shape
        # belongs to can only be learned from the trips that reference it. One shape
        # per route here, which is what makes the route-lines scenario's claim
        # ("the served line passes through the stations the trips call at") a
        # statement about the whole pipeline rather than about one member.
        "trips.txt": _csv(
            "route_id,service_id,trip_id,trip_headsign,direction_id,trip_short_name,shape_id",
            [
                "1,SVC1,T1,New York,0,3800,s1",
                "13,SVC1,T2,Hoboken,1,1600,s13",
                "1,SVC1,T3,New York,0,3802,s1",
                "1,SVC1,T4,New York,0,3804,s1",
                "13,SVC1,T5,Hoboken,1,1602,s13",
                "1,SVC1,T7,New York,0,3806,s1",
            ],
        ),
        "stop_times.txt": _csv(
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence",
            [
                "T1,07:00:00,07:00:00,112,1",
                "T1,07:20:00,07:20:00,109,2",
                "T2,08:00:00,08:00:00,38,1",
                "T2,08:25:00,08:25:00,112,2",
                "T3,07:05:00,07:05:00,112,1",
                "T3,07:25:00,07:25:00,109,2",
                "T4,06:45:00,06:45:00,38,1",
                "T4,07:10:00,07:10:00,112,2",
                "T4,07:30:00,07:30:00,109,3",
                "T5,06:50:00,06:50:00,109,1",
                "T5,07:15:00,07:15:00,112,2",
                "T5,07:35:00,07:35:00,38,3",
                "T7,07:12:00,07:12:00,112,1",
                "T7,07:32:00,07:32:00,109,2",
            ],
        ),
        "calendar_dates.txt": _csv(
            "service_id,date,exception_type",
            [f"SVC1,{date},1" for date in dates],
        ),
        # PARSED AS OF 15c, and its coordinates are the STOPS' OWN, vertex for
        # vertex. That is what lets the route-lines scenario assert something a
        # synthesized-but-arbitrary polyline could not: every station a route's trips
        # call at lies ON the line served for that route, which is the end-to-end
        # form of the hermetic geometry golden. Both shapes trace the same corridor
        # in the same direction (112, 38, 109) because both routes call at all three
        # stops here; s99 is referenced by nothing and must never be parsed, which is
        # decision (b) of the phase (the parse is bounded to what the map can draw)
        # made observable at this tier.
        "shapes.txt": _csv(
            "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon",
            [
                "s1,1,40.734924,-74.164581",
                "s1,2,40.734984,-74.027683",
                "s1,3,40.750568,-73.993519",
                "s13,1,40.734924,-74.164581",
                "s13,2,40.734984,-74.027683",
                "s13,3,40.750568,-73.993519",
                "s99,1,41.100000,-75.100000",
                "s99,2,41.200000,-75.200000",
            ],
        ),
    }


def _with_invalid_byte(body: str) -> bytes:
    """`body` as UTF-8 with one 0xFF in place of the first character of its first data
    row: a byte no UTF-8 text contains, so the member fails to decode wherever a
    reader reaches it, and the zip around it is sound (A02's shape)."""
    raw = bytearray(body.encode("utf-8"))
    raw[raw.index(b"\n") + 1] = 0xFF
    return bytes(raw)


def _with_damaged_deflate(archive: bytes, member: str) -> bytes:
    """`archive` with `member`'s first DEFLATE block header set to the block type RFC
    1951 reserves (BTYPE 11), its stored CRC-32 and sizes untouched. Reading the member
    raises zlib.error from inflate, not the BadZipFile a CRC mismatch raises (A02b's
    shape): the error the NJ Transit shapes parse did not catch."""
    payload = bytearray(archive)
    with zipfile.ZipFile(BytesIO(archive)) as zf:
        offset = zf.getinfo(member).header_offset
    name_len, extra_len = struct.unpack("<HH", payload[offset + 26 : offset + 30])
    start = offset + 30 + name_len + extra_len
    payload[start] = (payload[start] & 0b11111001) | 0b00000110
    return bytes(payload)


# THE RENUMBERED STOP (Release 2, Step 3): Newark Penn's id in the "renumbered" publication.
NJT_RENUMBERED_FROM, NJT_RENUMBERED_TO = "112", "9112"


def _njt_renumbered_members(members: dict[str, str]) -> dict[str, str]:
    """NJ Transit's members with Newark Penn renumbered, in stops.txt and stop_times.txt
    alike, its stop_code (NP) and every other field kept: a publication whose every train
    joins as before and whose station 112 is now 9112, as New York Penn's 109 became 105."""

    def renumber(text: str, column: int) -> str:
        lines = text.split("\r\n")
        out = [lines[0]]
        for line in lines[1:]:
            cells = line.split(",")
            if len(cells) > column and cells[column] == NJT_RENUMBERED_FROM:
                cells[column] = NJT_RENUMBERED_TO
            out.append(",".join(cells))
        return "\r\n".join(out)

    return {
        **members,
        "stops.txt": renumber(members["stops.txt"], 0),
        "stop_times.txt": renumber(members["stop_times.txt"], 3),
    }


def _njt_calls_renumbered(raw: bytes) -> bytes:
    """A trip-updates body with its calls at the renumbered stop moved to its new id."""
    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    for entity in feed.entity:
        for stu in entity.trip_update.stop_time_update:
            if stu.stop_id == NJT_RENUMBERED_FROM:
                stu.stop_id = NJT_RENUMBERED_TO
    return feed.SerializeToString()


def renamed_station(members: dict[str, str]) -> tuple[str, str]:
    """The station a public archive's "renamed" publication renames, the first its stops.txt
    names, and the name it gives it."""
    name = next(_named_stations(members))
    return name, f"{name} (renamed)"


def _named_stations(members: dict[str, str]) -> Iterator[str]:
    return (row["stop_name"] for row in _rows(members["stops.txt"]) if row.get("stop_name"))


def _renamed_members(members: dict[str, str]) -> dict[str, str]:
    """A public archive's members with that station renamed, on every row that carries the name
    (a subway station's is on its platforms' too), and every other byte kept. An archive that
    names no station (a republication may be of any table) is served as it is."""
    if next(_named_stations(members), None) is None:
        return members
    old, new = renamed_station(members)
    assert f",{old}," in members["stops.txt"], f"no stop is named {old!r}"
    return {**members, "stops.txt": members["stops.txt"].replace(f",{old},", f",{new},")}


def _publications(members: dict[str, str]) -> dict[str, bytes]:
    """The publications a static upstream can serve, one per name in PUBLICATIONS.

    Written here rather than imported from backend/tests/test_static_shared.py on
    purpose: that module belongs to the C5 hermetic suite and imports the backend's
    loaders, and a contract test depending on it would couple two tiers that are
    supposed to be able to fail independently. The shapes are the ones C5 named,
    and the loaders' own validators are what judge them either way.
    """
    return {
        "good": _zip_of(members),
        # THE FINDING-4 SHAPE: structurally perfect, stops.txt has a header and no
        # data rows, so it parses cleanly to nothing. The header is taken from the
        # publication's own stops.txt rather than a constant, so this stays the
        # finding-4 shape for a fixture-derived archive too.
        "headers-only-stops": _zip_of(
            {**members, "stops.txt": members["stops.txt"].splitlines()[0] + "\r\n"}
        ),
        "missing-member": _zip_of(members, drop=("stops.txt",)),
        "corrupt-zip": b"<!doctype html><html><body>503 from the origin</body></html>",
        # 15c: the archive with no shapes.txt. It is here rather than in the NJT
        # branch alone because the same drop means DIFFERENT THINGS per loader, and
        # being able to say both is the point: NJ Transit treats shapes.txt as
        # decorative (route lines are additive, so on a cold start the group still
        # reaches ready, serves an empty /api/njt-routes and names shapes.txt degraded,
        # and over a cache whose lines draw it is refused), while PATH and the ferry
        # both list it among the members they READ and cannot degrade around, so for
        # them this is a missing REQUIRED member and the load fails. A member set that
        # has no shapes.txt at all gets a body identical to "good", which is honest:
        # there is nothing to drop.
        "no-shapes": _zip_of(members, drop=("shapes.txt",)),
        # A02: a sound zip whose trips.txt holds one byte that is not UTF-8. Before
        # claude/a02-publication-validation the subway validator never opened
        # trips.txt, so this was promoted over a working cache and every warmup
        # attempt then failed reading it, for the cache's whole life. A member set
        # with no trips.txt gets a body identical to "good".
        "unreadable-trips": (
            _zip_of({**members, "trips.txt": _with_invalid_byte(members["trips.txt"])})
            if "trips.txt" in members
            else _zip_of(members)
        ),
        # A02b: shapes.txt present, its DEFLATE stream damaged. Like no-shapes, it
        # means different things per loader, and that is the point: the subway and,
        # since claude/static-rule-siblings, NJ Transit gate it as decorative, refusing
        # it only over a cache that draws and otherwise promoting it with shapes.txt
        # named degraded; PATH and the ferry read it and refuse the publication at
        # validation.
        "damaged-shapes": (
            _with_damaged_deflate(_zip_of(members), "shapes.txt")
            if "shapes.txt" in members
            else _zip_of(members)
        ),
        # The same damage in stop_times.txt, which is DECORATIVE for the railroads (it
        # feeds only the routes-per-station index; claude/static-rule-siblings, D3) and
        # required everywhere else, where it is refused at validation.
        "damaged-stop-times": (
            _with_damaged_deflate(_zip_of(members), "stop_times.txt")
            if "stop_times.txt" in members
            else _zip_of(members)
        ),
    }


def _bodies_of(key: str, members: dict[str, str]) -> dict[str, bytes]:
    """Every publication the archive `key` can serve over `members`: _publications', for NJ
    Transit's alone the renumbered one, and for the public ones the renamed."""
    bodies = _publications(members)
    if key == "njt":
        bodies["renumbered"] = _zip_of(_njt_renumbered_members(members))
    if key in PUBLIC_ARCHIVES:
        bodies["renamed"] = _zip_of(_renamed_members(members))
    return bodies


def _archive(key: str, members: dict[str, str]) -> Archive:
    return Archive(key, bodies=_bodies_of(key, members), members=members)


class UpstreamSim:
    """The server plus its state. Start it, point the app's env at it, drive it."""

    def __init__(self) -> None:
        self.feeds: dict[str, Feed] = {}
        self.archives: dict[str, Archive] = {}
        self.njt = NjtApi()
        self.not_found: list[str] = []
        self._lock = threading.Lock()
        self._server: ThreadingHTTPServer | None = None
        # The base URL once bound, so the `redirect` token mode can name an
        # absolute Location on this simulator.
        self._base: str = ""
        self._thread: threading.Thread | None = None
        self._build_state()

    # -- state -------------------------------------------------------------

    def _build_state(self) -> None:
        subway = (FIXTURES / "subway_1_7_s.pb").read_bytes()
        lirr = (FIXTURES / "railroad_lirr.pb").read_bytes()
        mnr = (FIXTURES / "railroad_mnr.pb").read_bytes()
        alerts = (FIXTURES / "alerts_mnr.pb").read_bytes()
        path = (FIXTURES / "path_rt_gen_a.pb").read_bytes()
        ferry_vp = (FIXTURES / "ferry_vp_a.pb").read_bytes()
        ferry_tu = (FIXTURES / "ferry_tu_a.pb").read_bytes()

        for group in SUBWAY_GROUPS:
            # EVERY GROUP SERVES THE SAME CAPTURE, and the consequence is stronger
            # than "their contents do not differ". subway.combine_group_trains and
            # combine_group_arrivals dedupe by trip_id ACROSS groups, and eight
            # identical captures carry identical trip ids, so exactly one group ever
            # contributes a row: /api/subways serves 148 trains, not eight times
            # that. What this tier can therefore observe about subway groups is
            # which one FAILS and which keep advancing (the per-system blocks, which
            # are per-group and real); what it cannot observe is any claim about a
            # specific group's DATA, including a failed group's retained arrivals.
            # A scenario needing that would need eight distinct captures.
            self.feeds[f"subway:{group}"] = Feed(f"subway:{group}", subway, drift_deg=0.0002)
        self.feeds["LIRR"] = Feed("LIRR", lirr, drift_deg=0.0002)
        self.feeds["MNR"] = Feed("MNR", mnr, drift_deg=0.0002)
        # ONE MNR CAPTURE SERVED AS ALL FIVE ALERT SYSTEMS, and the limitation that
        # buys is worth naming because it is the same shape as the ferry/Metro-North
        # collision this simulator fixed elsewhere. The capture's informed_entity
        # rows carry route ids 1-6 (Metro-North's Hudson/Harlem/New Haven branches),
        # and 1-6 are also SUBWAY route ids -- so an alert served on the subway feed
        # joins onto subway routes by numeric coincidence. The per-system HEALTH
        # claims this tier makes are unaffected (a feed's system comes from which
        # feed it was, never from the alert's contents), but no alert-to-ROUTE join
        # can be asserted here, including H5's routes-per-station union. Fixing it
        # needs one capture per system; only alerts_mnr.pb is committed.
        for system in ALERT_FEEDS:
            self.feeds[f"alerts:{system}"] = Feed(f"alerts:{system}", alerts)
        # THE BUS FEED BORROWS THE FERRY VEHICLE CAPTURE, which is the least wrong
        # option available and worth stating plainly. buses.fetch_vehicle_positions
        # skips every entity without a position and then drops anything outside the
        # NYC box; the subway capture that used to sit here has 98 vehicles and ZERO
        # positions (correct for NYCT, which publishes none), so /api/buses served an
        # empty list forever while every liveness signal stayed green and no test
        # noticed. The ferry capture's 28 vehicles all carry positions in New York
        # harbour, inside the bus box, so the decode path actually runs. What it does
        # NOT make realistic is route identity: the capture's route_id is blank, so
        # every simulated bus has route_id None and no route-keyed bus behavior is
        # exercised here. test_smoke asserts the endpoint is non-empty so this cannot
        # silently regress to the old state.
        self.feeds["buses"] = Feed("buses", ferry_vp, drift_deg=0.0002)
        self.feeds["PATH"] = Feed("PATH", path)
        self.feeds["ferry:vehicle"] = Feed("ferry:vehicle", ferry_vp, drift_deg=0.0002)
        self.feeds["ferry:tripupdate"] = Feed("ferry:tripupdate", ferry_tu)

        def load(name: str) -> dict:
            return json.loads((FIXTURES / name).read_text())

        subway_stops = load("subway_1_7_s_stops.json")
        for key, stop_table, shape in (
            ("subway", subway_stops, "platforms"),
            ("lirr", load("railroad_lirr_stops.json"), "flat"),
            ("mnr", load("railroad_mnr_stops.json"), "flat"),
        ):
            members = _archive_members(
                stop_table, shape, ("1", "2") if key == "subway" else ("R1", "R2")
            )
            if key == "subway":
                # A required member of the subway archive and no other (_subway_transfers).
                members["transfers.txt"] = _subway_transfers(stop_table)
            self.archives[key] = _archive(key, members)
        # PATH and ferry take their archives from the committed GTFS fixtures, not
        # from a synthesized table, because both join realtime to static by ID and a
        # synthesized id space either matches nothing or, worse, matches by accident.
        # The ferry archive USED to borrow the Metro-North stops table on the stated
        # grounds that "the ferry realtime fixture carries no stops"; ferry_tu_a.pb
        # carries 24 stop ids, both id spaces are bare integers, and 21 of those 24
        # collided with MNR station ids, so ferry arrivals resolved successfully to
        # Metro-North stations in the Hudson Valley. A wrong-but-plausible join is
        # worse than an empty one, and it is exactly what this tier exists to catch.
        self.archives["path"] = _archive("path", _fixture_members("path_gtfs"))
        # The archive fixes the STOP join and can do nothing about the ROUTE one:
        # both committed ferry captures carry a blank route_id on every entity, so
        # every simulated boat and every ferry arrival is route-unknown here whatever
        # routes.txt says. Freshness, alerts and dock resolution are exercised; route
        # colouring and route-keyed ferry behavior are not.
        self.archives["ferry"] = _archive("ferry", _ferry_members())
        # One Archive PER BOROUGH ZIP. They could share one (the app treats them as
        # one index), but then a single warmup cycle would bump one counter six
        # times and await_polls' contract -- "the app has fetched this upstream N
        # more times" -- would silently mean something else for that key. Separate
        # keys also make the partial shape expressible: one borough corrupt, five
        # fine, which is the failure bus_static is most likely to meet in production.
        for borough in BUS_BOROUGHS:
            self.archives[f"bus:{borough}"] = _archive(
                f"bus:{borough}", _archive_members(subway_stops, "platforms")
            )
        # NJ Transit (15a). Synthesized rather than fixture-derived, for the reason
        # _njt_members states at length; served over POST behind a token, which is
        # what the routes and the token mode below are for.
        self.archives["njt"] = _archive("njt", _njt_members(time.time()))
        # NJ Transit realtime (15b), two more POST routes behind the SAME token.
        # Ordinary Feed objects, so every mode the other realtime upstreams have
        # (live / frozen / empty / error) works here unchanged and a scenario can
        # take NJT down without inventing a second control vocabulary.
        #
        # THE TRAP FEED IS BUILT ONCE AND RESTAMPED PER SERVE, exactly like the
        # captures: _restamp shifts every stop time by the same delta it moves the
        # header, so a trip whose calls sit at now-4min and now+6min at
        # construction still sits four minutes behind and six ahead when a scenario
        # fetches it ten minutes later. The relative spacing is the data.
        self.feeds["njt:tripupdate"] = Feed("njt:tripupdate", _njt_trip_updates(time.time()))
        # NJ Transit's ALERTS feed borrows the Metro-North capture, with the same
        # limitation stated for the five GET alert feeds above: what this tier can
        # assert is per-system health and membership, never an alert-to-route join.
        self.feeds["njt:alerts"] = Feed("njt:alerts", alerts)

        # Alerts end this far out by default: comfortably beyond any scenario, so
        # nothing expires unless a test asks for it.
        self.alerts_end_in_s: float | None = 3600.0

    # -- lifecycle ---------------------------------------------------------

    def start(self, port: int = 0) -> str:
        """Bind and serve. Port 0 picks a free one, which is what the pytest
        fixture wants; the browser tier passes a fixed port because a spec running
        in a page cannot be handed one at runtime."""
        handler = _make_handler(self)
        self._server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        host, port = self._server.server_address
        self._base = f"http://{host}:{port}"
        return self._base

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    # -- control -----------------------------------------------------------

    def set_mode(self, key: str, mode: str) -> None:
        """One of MODES; see the module docstring for what each one models.
        Freezing captures the CURRENT body.

        Both arguments are validated. An unknown MODE used to fall through
        serve_feed's if-chain to the healthy body, so a typo silently did nothing
        and the scenario failed much later blaming the app for not noticing an
        outage that never happened. The names are NOT re-listed here, because this
        list fell two modes behind MODES while claiming to be it."""
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}; expected one of {MODES}")
        with self._lock:
            feed = self.feeds[key]
            if mode == "frozen" and feed.mode != "frozen":
                feed.frozen_body = self._body_for(feed)
            if mode != "frozen":
                feed.frozen_body = None
            feed.mode = mode

    def set_publication(self, key: str, publication: str) -> None:
        """Validated for the same reason set_mode is, and a sharper one: an unknown
        name reached serve_archive as a KeyError inside a handler thread, which
        socketserver turns into a closed socket with no response, which the app
        records as a DOWNLOAD FAILURE. A control-plane typo was thereby disguised
        as the product behavior a C5 scenario is trying to distinguish from it."""
        if publication not in PUBLICATIONS:
            raise ValueError(f"unknown publication {publication!r}; expected one of {PUBLICATIONS}")
        with self._lock:
            # A publication one archive alone serves ("renumbered", NJ Transit's) is refused for
            # the others here, rather than as a KeyError inside a handler thread later.
            if publication not in self.archives[key].bodies:
                raise ValueError(f"{key} serves no {publication!r} publication")
            self.archives[key].publication = publication
            self.archives[key].sends = None  # this body's own two validators

    def republish(self, key: str, change: dict[str, str] | bytes) -> None:
        """THE PUBLISHER REPLACES ITS ARCHIVE: the body, its ETag and its Last-Modified together
        (Release 2, Step 4b). `change` is the whole text of each table that changes, by member
        name, the rest as they were; or the whole body, as bytes.

        WITH TABLES, EVERY PUBLICATION OF THE ARCHIVE IS BUILT AGAIN over the changed members,
        and the one being served stays the one served. So set_publication after it serves the
        damaged forms OF THE NEW publication, which is how a scenario has one refused. The
        damaged forms of the publication the app already serves are no substitute where the
        damage is inside a member's data: names, CRC-32s and sizes in the central directory are
        then the healthy copy's, those are the app's whole comparison (`content`, the design's
        3.1), and the check reads "unchanged" without a gate being run.

        With bytes, only the publication being served changes."""
        with self._lock:
            archive = self.archives[key]
            if isinstance(change, bytes):
                archive.bodies[archive.publication] = change
            else:
                unknown = sorted(set(change) - set(archive.members))
                if unknown:
                    raise ValueError(f"{key} publishes no {unknown}: {sorted(archive.members)}")
                archive.members = {**archive.members, **change}
                archive.bodies = _bodies_of(key, archive.members)
            archive.sends = None

    def set_validators(self, key: str, etag: str | None, last_modified: str | None) -> None:
        """What a public archive's responses name from now on, None for a header it stops
        sending, until its body changes. For the publishers that send one of the two or a weak
        tag; nothing else needs it, since each body has two of its own."""
        if key not in PUBLIC_ARCHIVES:
            raise ValueError(f"{key} sends no validators; expected one of {PUBLIC_ARCHIVES}")
        with self._lock:
            self.archives[key].sends = Validators(etag, last_modified)

    def archive_body(self, key: str) -> bytes:
        """The body `key` is serving: what a scenario holds a generation's sha256 against."""
        with self._lock:
            return self.archives[key].body()

    def archive_validators(self, key: str) -> Validators:
        """The two validators `key` is served with."""
        with self._lock:
            return self.archives[key].validators()

    def archive_counts(self, key: str) -> dict[str, int]:
        """What `key` has been asked and what answering cost, read together: `requests`, how many
        of them got a 304 (`not_modified`), and the body bytes sent with the rest
        (`body_bytes`)."""
        with self._lock:
            archive = self.archives[key]
            return {
                "requests": archive.fetches,
                "not_modified": archive.not_modified,
                "body_bytes": archive.body_bytes,
            }

    def set_token_mode(self, mode: str) -> None:
        """One of TOKEN_MODES. Validated like set_mode and set_publication, and for
        the sharper of the two reasons: an unknown token mode falling through to the
        healthy body would make a scenario about token expiry pass without ever
        expiring a token."""
        if mode not in TOKEN_MODES:
            raise ValueError(f"unknown token mode {mode!r}; expected one of {TOKEN_MODES}")
        with self._lock:
            self.njt.token_mode = mode

    def mints(self) -> int:
        """How many tokens NJ Transit has ISSUED in this scenario."""
        with self._lock:
            return self.njt.mints

    def mint_requests(self) -> int:
        """How many getToken POSTs NJ Transit has RECEIVED, issued or not. THE
        number a conservation claim should be made against: a refused mint costs
        the same against a rate limit as a successful one, and `mints` cannot see
        it."""
        with self._lock:
            return self.njt.mint_requests

    def mint_gaps(self) -> list[float]:
        """Seconds between consecutive getToken POSTs as they arrived, in order."""
        with self._lock:
            t = self.njt.mint_times
            return [b - a for a, b in zip(t, t[1:])]

    def gtfs_requests(self) -> int:
        """How many getGTFS POSTs NJ Transit has received, accepted or rejected."""
        with self._lock:
            return self.njt.gtfs_requests

    def redirect_arrivals(self) -> int:
        """How many credentialed POSTs arrived at the `redirect` mode's Location.
        THE F2 WITNESS: a loader that follows a 307 with its body puts the username
        and password here; one that never follows leaves this at zero."""
        with self._lock:
            return self.njt.redirect_arrivals

    def rt_requests(self) -> int:
        """How many REALTIME POSTs (getTripUpdates + getAlerts) NJ Transit has
        received, accepted or rejected. Counted together and separately from
        gtfs_requests so a scenario can say "realtime was polled many times and
        there was still exactly one mint", which is the 15b conservation claim."""
        with self._lock:
            return self.njt.rt_requests

    def await_mints(self, count: int, deadline_s: float = 30.0) -> int:
        """Block until at least `count` getToken POSTs have arrived, then return the
        total. Used to reach a known point before asserting NO FURTHER mints
        happened: an assertion that a counter stayed at N is only meaningful once
        it has definitely reached N, and sleeping to find out would break rule 2."""
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            if self.mint_requests() >= count:
                return self.mint_requests()
            time.sleep(0.05)
        raise AssertionError(
            f"NJ Transit received {self.mint_requests()} getToken POSTs in {deadline_s}s, "
            f"expected at least {count}. The app may not be reaching getToken at all."
        )

    def fetches(self, key: str) -> int:
        with self._lock:
            if key in self.feeds:
                return self.feeds[key].fetches
            return self.archives[key].fetches

    def await_fetched(self, key: str, count: int = 1, deadline_s: float = 60.0) -> int:
        """Block until `key` has been fetched `count` times IN TOTAL.

        Absolute, where await_polls is relative, and the distinction matters for the
        static archives: a loader fetches its archive once at warmup and the refresh
        next asks for it a whole period later (an hour, NJ Transit's six), so
        `await_polls(key, 1)`, which waits for one MORE fetch, would wait out its
        whole deadline against a perfectly healthy app."""
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            if self.fetches(key) >= count:
                return self.fetches(key)
            time.sleep(0.05)
        raise AssertionError(
            f"upstream {key} was fetched {self.fetches(key)} times in {deadline_s}s, expected "
            f"{count}. The app may never ask for it at all."
        )

    def await_polls(self, key: str, count: int, deadline_s: float = 60.0) -> int:
        """Block until the app has fetched `key` `count` more times. THE waiting
        primitive of this suite: it waits on the app's own behavior, so it is
        correct whatever the poll interval happens to be, and it fails loudly
        rather than proceeding early."""
        start = self.fetches(key)
        target = start + count
        end = time.monotonic() + deadline_s
        while time.monotonic() < end:
            if self.fetches(key) >= target:
                return self.fetches(key)
            time.sleep(0.05)
        raise AssertionError(
            f"upstream {key} was fetched {self.fetches(key) - start} times in {deadline_s}s, "
            f"expected {count}. The app may not be polling it at all."
        )

    # -- bodies ------------------------------------------------------------

    # Every feed whose body is an ALERTS feed, whatever its key looks like. A set
    # rather than a key prefix test, because 15b's NJ Transit alerts feed is served
    # over POST and is keyed "njt:alerts" to sit with its sibling realtime route:
    # under the old startswith("alerts:") test it would have fallen through to
    # _restamp, which leaves active_period alone, and every alert in it would have
    # sat at the capture's months-old window. The alerts would simply never have
    # been active, and the membership scenario would have failed blaming the app.
    _ALERTS_BODY_FEEDS = frozenset({f"alerts:{system}" for system in ALERT_FEEDS} | {"njt:alerts"})

    def _body_for(self, feed: Feed, age_s: float = 0.0) -> bytes:
        # age_s backdates the whole body, header and entity times together, which
        # is what _restamp's single-delta rule already guarantees. An upstream
        # publishing late is late about everything, not just its header.
        now = time.time() - age_s
        if feed.key in self._ALERTS_BODY_FEEDS:
            return _alerts_body(feed.template, now, self.alerts_end_in_s)
        body = _restamp(feed.template, now, feed.drift_deg, feed.generation)
        # The trains follow NJ Transit's renumbered publication while it is served (Step 3).
        if feed.key == "njt:tripupdate" and self.archives["njt"].publication == "renumbered":
            body = _njt_calls_renumbered(body)
        return body

    def serve_feed(self, key: str) -> tuple[int, bytes]:
        with self._lock:
            feed = self.feeds[key]
            feed.fetches += 1
            feed.generation += 1
            mode = feed.mode
            if mode == "error":
                return 503, b""
            if mode in ("empty", "zero-bytes"):
                # THE SAME BYTES FOR BOTH on a GET feed, and that is the point of
                # `zero-bytes` existing at all: the two names diverge only on the
                # NJT POST routes (serve_njt_rt), where `empty` is a valid
                # header-only feed. A scenario asking for zero bytes gets zero bytes
                # from any route it names.
                return 200, b""
            if mode == "one-byte":
                return 200, ONE_BYTE_BODY
            if mode == "frozen":
                assert feed.frozen_body is not None
                return 200, feed.frozen_body
            if mode == "stale":
                return 200, self._body_for(feed, age_s=STALE_CONTENT_BY_S)
            return 200, self._body_for(feed)

    def serve_archive(
        self, key: str, if_none_match: str | None = None, if_modified_since: str | None = None
    ) -> tuple[int, bytes, dict[str, str]]:
        """An archive's GET: (status, body, the validators' headers). A 304, which only the five
        public archives answer, has no body."""
        with self._lock:
            archive = self.archives[key]
            archive.fetches += 1
            validators = archive.validators()
            if validators.match(if_none_match, if_modified_since):
                archive.not_modified += 1
                return 304, b"", validators.headers()
            body = archive.body()
            archive.body_bytes += len(body)
            return 200, body, validators.headers()

    def serve_njt_token(self, fields: dict[str, str]) -> tuple[int, bytes]:
        """getToken: hand out a token, permissively.

        PERMISSIVE ABOUT CREDENTIALS on purpose. What this tier tests is the app's
        behavior around a token (single-flight minting, one re-mint on the probe's
        500, never a mint on a real 500), not NJ Transit's password check, and a
        credential check here would only add a way for the harness to fail that
        looks like a product bug. Any non-empty username and password work.

        NOT A FIXED TOKEN, which is the one deliberate deviation from "the sim
        returns a fixed token". Numbered tokens are what make the expiry scenario
        expressible at all: reject-first has to distinguish the token that died
        from the one that replaced it, and identical strings cannot.
        """
        with self._lock:
            # Counted BEFORE the guard: the POST was made whether or not it yields
            # a token, and it is the POST that costs.
            self.njt.mint_requests += 1
            self.njt.mint_times.append(time.monotonic())
            if self.njt.token_mode == "redirect":
                # The body is empty and the status is the whole answer; the handler
                # adds the Location. The POST still counted above, because it was
                # made, and a redirect is what it was answered with.
                return 307, b""
            if self.njt.token_mode == "quota":
                # Refused, and STILL COUNTED above: NJ Transit charges every attempt
                # against the ten, refused ones included, which is exactly why a
                # retry loop is the worst available reaction to this response.
                return 500, NJT_QUOTA_BODY
            if not fields.get("username") or not fields.get("password"):
                return 400, b'{"errorMessage":"Missing credentials."}'
            return 200, self._issue_token()

    def _issue_token(self) -> bytes:
        """Mint the next numbered token. Caller holds the lock."""
        self.njt.mints += 1
        token = f"njt-token-{self.njt.mints}"
        self.njt.issued.append(token)
        return json.dumps({"UserToken": token}).encode()

    def redirect_location(self) -> str:
        """The absolute Location the `redirect` token mode answers with."""
        return f"{self._base}{NJT_REDIRECT_PATH}"

    def serve_njt_redirect_target(self, fields: dict[str, str]) -> tuple[int, bytes]:
        """Where a followed redirect lands. Counts a body that carried the
        credentials, then hands out a WORKING token, so a loader that followed
        looks healthy from the outside: the finding is a silent one, and the
        scenario has to be able to see it through the counter alone."""
        with self._lock:
            if fields.get("username") and fields.get("password"):
                self.njt.redirect_arrivals += 1
            return 200, self._issue_token()

    def serve_njt_gtfs(self, fields: dict[str, str]) -> tuple[int, bytes]:
        """getGTFS: the archive, behind whatever the token mode says about tokens.

        THE 500s HERE ARE THE POINT OF THE WHOLE ROUTE. NJ Transit answers a dead
        token with HTTP 500 and {"errorMessage":"Invalid token."}, and answers a
        real fault with HTTP 500 and something else. Both shapes are served here,
        under `reject-first` and `server-error`, so a scenario can prove the app
        tells them apart rather than asserting it reads the code that does.

        The archive fetch counter advances on every request INCLUDING a rejected
        one, because upstream really was asked; await_fetched therefore means "the
        app reached getGTFS", which is what the hermeticity smoke test needs it to
        mean.
        """
        with self._lock:
            archive = self.archives["njt"]
            archive.fetches += 1
            self.njt.gtfs_requests += 1
            token = fields.get("token") or ""
            mode = self.njt.token_mode
            if mode == "server-error":
                # A GENUINE fault: same status, different body, and it never ends.
                # An app that re-mints on this is spending mints on an outage.
                return 500, NJT_SERVER_ERROR_BODY
            if token not in self.njt.issued:
                # A token this simulator never issued (or none at all) is dead by
                # definition, and gets the real upstream's answer for that.
                return 500, NJT_INVALID_TOKEN_BODY
            if mode == "reject-first" and token == self.njt.issued[0]:
                # THE EXPIRY. The first token ever minted is the one that died; the
                # re-mint that follows works. Keyed on the token rather than on a
                # request counter so a loader that retried with the SAME token
                # still fails, which is the behavior the scenario is about.
                return 500, NJT_INVALID_TOKEN_BODY
            if mode == "reject-all":
                # Every token, the re-mint included: nothing this mint issues works.
                return 500, NJT_INVALID_TOKEN_BODY
            body = archive.body()
            archive.body_bytes += len(body)
            return 200, body

    def serve_njt_rt(self, key: str, fields: dict[str, str]) -> tuple[int, bytes]:
        """A realtime NJT feed, behind the same token gate as getGTFS.

        THE TOKEN LOGIC IS SHARED WITH THE ARCHIVE ROUTE ON PURPOSE, because the
        claim 15b has to prove is about the door and not about one endpoint: when
        the static loader, the trains poller and the alerts poller all meet an
        expired token in the same window, njt_auth's single-flight cache must turn
        that into exactly ONE re-mint. That claim is only expressible if every
        route can reject the same dead token, so reject-first keys on the same
        issued-token list here as there.

        The feed's own mode is applied FIRST. A scenario that takes NJT realtime
        down wants a transport failure, not a token failure, and an "error" feed
        that still checked the token would make the two indistinguishable.
        """
        with self._lock:
            feed = self.feeds[key]
            feed.fetches += 1
            feed.generation += 1
            mode = feed.mode
            self.njt.rt_requests += 1
            if mode == "error":
                return 503, b""
            if mode == "empty":
                # THE OVERNIGHT SHAPE (decoder law 6) is a VALID feed with no
                # entities, not zero bytes, so "empty" means something different
                # for NJT than it does for the keyless feeds: on the TRIP UPDATES
                # feed a zero-byte body is a C3 parse failure and the app is right
                # to call it one. A 13-byte valid header is what the probe actually
                # recorded. The zero-byte shape has its own mode below, because the
                # ALERTS feed genuinely serves it.
                return 200, _njt_empty_feed(time.time())
            if mode == "zero-bytes":
                # WHAT NJ TRANSIT'S ALERTS ENDPOINT ANSWERS WITH WHEN THERE ARE NO
                # ACTIVE RAIL ALERTS (observed 2026-09-07: production never decoded
                # this feed from 00:30 Eastern, decoded once around 16:33, and was
                # empty again after; the contract monitor's own fetch at 17:35 saw
                # the same body, and njtransit.com listed every rail line as "No
                # current alerts or advisories" at that hour). Served BEFORE the
                # token gate, with the other body modes, because what a scenario
                # wants here is a healthy 200 that happens to be empty, not an auth
                # failure wearing one.
                return 200, b""
            if mode == "one-byte":
                # THE CONTROL. One byte is not "nearly empty", it is garbage, and
                # the app must still fail this feed. Same placement as zero-bytes so
                # the two differ by exactly one byte and nothing else.
                return 200, ONE_BYTE_BODY
            token = fields.get("token") or ""
            mode_token = self.njt.token_mode
            if mode_token == "server-error":
                return 500, NJT_SERVER_ERROR_BODY
            if token not in self.njt.issued:
                return 500, NJT_INVALID_TOKEN_BODY
            if mode_token == "reject-first" and token == self.njt.issued[0]:
                return 500, NJT_INVALID_TOKEN_BODY
            if mode_token == "reject-all":
                return 500, NJT_INVALID_TOKEN_BODY
            if mode == "frozen":
                assert feed.frozen_body is not None
                return 200, feed.frozen_body
            return 200, self._body_for(feed)

    def record_not_found(self, path: str) -> None:
        """Remember a path the app asked for that no route matched.

        THE OTHER HALF OF HERMETICITY. Comparing seam NAMES proves a seam exists and
        is pointed here; it says nothing about whether this simulator can answer what
        the app actually builds from it. A base seam with no matching route, or a
        path scheme that drifts (a filename change, a new query suffix), shows up as
        a 404 -- which the app records as an ordinary download failure and no
        scenario looks at. Collected here so a smoke test can assert there were none,
        and so the failure names the exact path."""
        with self._lock:
            self.not_found.append(path)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "feeds": {k: {"mode": f.mode, "fetches": f.fetches} for k, f in self.feeds.items()},
                "archives": {
                    k: {
                        "publication": a.publication,
                        "fetches": a.fetches,
                        "not_modified": a.not_modified,
                        "body_bytes": a.body_bytes,
                    }
                    for k, a in self.archives.items()
                },
                "njt": {
                    "token_mode": self.njt.token_mode,
                    "mints": self.njt.mints,
                    "mint_requests": self.njt.mint_requests,
                    "gtfs_requests": self.njt.gtfs_requests,
                    "rt_requests": self.njt.rt_requests,
                },
                "not_found": list(self.not_found),
            }

    # -- the env the app runs with -----------------------------------------

    def env(self, base: str, data_dir: Path) -> dict[str, str]:
        """Every PR 1 seam, pointed here. Nothing is left aimed at a real host, so
        a scenario that somehow escapes this map fails on a refused connection
        rather than quietly reaching the internet."""
        return {
            "SUBWAY_RT_BASE": f"{base}/rt/subway",
            "RAILROAD_RT_BASE": f"{base}/rt/rail",
            "BUS_RT_URL": f"{base}/rt/bus",
            "ALERTS_RT_BASE": f"{base}/rt/alerts",
            "FERRY_ALERTS_URL": f"{base}/rt/alerts/ferry",
            "PATH_RT_URL": f"{base}/rt/path",
            "FERRY_RT_BASE": f"{base}/rt/ferry",
            "SUBWAY_GTFS_URL": f"{base}/static/subway.zip",
            "RAILROAD_STATIC_BASE": f"{base}/static/rail",
            "PATH_STATIC_URL": f"{base}/static/path.zip",
            "FERRY_STATIC_URL": f"{base}/static/ferry.zip",
            "BUS_STATIC_BASE": f"{base}/static/bus",
            # BOTH NJT seams, together. Pointing only the archive here would leave
            # the MINT aimed at raildata.njtransit.com, so every contract run would
            # spend a real token out of the account's ten a day and the tier would
            # stop being hermetic in the one place it is hardest to notice.
            "NJT_TOKEN_URL": f"{base}/njt/getToken",
            "NJT_STATIC_URL": f"{base}/njt/getGTFS",
            # 15b's two realtime seams, pointed here for the same reason: leaving
            # either aimed at raildata.njtransit.com would have every contract run
            # poll the real API every 20 seconds behind a real token.
            "NJT_TU_URL": f"{base}/njt/getTripUpdates",
            "NJT_ALERTS_URL": f"{base}/njt/getAlerts",
            "DATA_DIR": str(data_dir),
            "BUS_TIME_API_KEY": "contract-tier-not-a-real-key",
            # Credentials, not seams (the monitor needs the real ones set, so they
            # are deliberately outside SEAM_NAMES). Present by default because the
            # DEFAULT contract app is a configured one; the not-configured scenario
            # launches with them emptied instead.
            "NJT_USERNAME": "contract-tier-not-a-real-user",
            "NJT_PASSWORD": "contract-tier-not-a-real-password",
        }


# ---------------------------------------------------------------------------
# Routing
# ---------------------------------------------------------------------------
#
# Paths are matched on the RAW request path, percent-encoding included, because
# that is what the app sends: the MTA Dataservice feed names carry a literal %2F
# that must not be decoded (the decoded form is a different, 403ing route
# upstream), and the sim has to accept exactly what the app asks for.

_STATIC_ROUTES = {
    "/static/subway.zip": "subway",
    "/static/rail/gtfslirr.zip": "lirr",
    "/static/rail/gtfsmnr.zip": "mnr",
    "/static/path.zip": "path",
    "/static/ferry.zip": "ferry",
}


def _resolve(path: str) -> tuple[str, str] | None:
    """(kind, key) for a request path, or None for 404."""
    if path in _STATIC_ROUTES:
        return "archive", _STATIC_ROUTES[path]
    for borough, stem in BUS_BOROUGHS.items():
        if path == f"/static/bus/{stem}.zip":
            return "archive", f"bus:{borough}"
    for group, suffix in SUBWAY_GROUPS.items():
        if path == f"/rt/subway{suffix}":
            return "feed", f"subway:{group}"
    if path == "/rt/rail/lirr%2Fgtfs-lirr":
        return "feed", "LIRR"
    if path == "/rt/rail/mnr%2Fgtfs-mnr":
        return "feed", "MNR"
    if path == "/rt/alerts/ferry":
        return "feed", "alerts:ferry"
    for system in ("subway", "bus", "lirr", "mnr"):
        if path == f"/rt/alerts/camsys%2F{system}-alerts":
            key = {"lirr": "LIRR", "mnr": "MNR"}.get(system, system)
            return "feed", f"alerts:{key}"
    if path == "/rt/bus":
        return "feed", "buses"
    if path == "/rt/path":
        return "feed", "PATH"
    if path == "/rt/ferry/vehicleposition":
        return "feed", "ferry:vehicle"
    if path == "/rt/ferry/tripupdate":
        return "feed", "ferry:tripupdate"
    return None


# NJ Transit's two POST routes. Kept out of _resolve, which answers for GETs: the
# app never GETs these and a GET that reached one would be a real defect worth the
# 404 (and worth appearing in the not_found list the hermeticity smoke test reads).
_NJT_ROUTES = (
    "/njt/getToken",
    NJT_REDIRECT_PATH,
    "/njt/getGTFS",
    "/njt/getTripUpdates",
    "/njt/getAlerts",
)

# Which Feed key each realtime NJT route serves. A dict rather than an if-chain so
# a new RailData realtime endpoint is one line and cannot be added to _NJT_ROUTES
# while being forgotten in the handler.
_NJT_RT_FEEDS = {
    "/njt/getTripUpdates": "njt:tripupdate",
    "/njt/getAlerts": "njt:alerts",
}


def _multipart_fields(body: bytes, content_type: str) -> dict[str, str]:
    """Field name -> value out of a multipart/form-data body.

    Hand-rolled rather than reached for from the standard library, because the
    obvious tool (cgi.FieldStorage) is gone in modern Python and the alternatives
    want a full email message. The bodies here are a handful of short text fields
    with no filenames and no nested parts, which is exactly the case a dozen lines
    covers correctly.

    A body this cannot parse yields an EMPTY mapping, which makes the request look
    tokenless and therefore gets NJ Transit's invalid-token answer. That is the
    right failure: a scenario fails visibly rather than a harness bug being served
    as a healthy archive.
    """
    match = re.search(r'boundary="?([^";]+)"?', content_type or "")
    if not match:
        return {}
    boundary = b"--" + match.group(1).encode()
    fields: dict[str, str] = {}
    for part in body.split(boundary):
        head, sep, value = part.partition(b"\r\n\r\n")
        if not sep:
            continue
        name = re.search(rb'name="([^"]*)"', head)
        if not name:
            continue
        # split() consumed the delimiter, so each part still carries the CRLF that
        # preceded it. The final part is the closing "--\r\n" and has no header,
        # so it never reaches here.
        if value.endswith(b"\r\n"):
            value = value[:-2]
        fields[name.group(1).decode()] = value.decode("utf-8", errors="replace")
    return fields


def _make_handler(sim: UpstreamSim):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args) -> None:  # noqa: A003
            pass  # the app's own logs are the interesting ones

        def _send(
            self,
            status: int,
            body: bytes,
            content_type: str,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in (extra_headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path == "/__control":
                body = json.dumps(sim.snapshot()).encode()
                self._send(200, body, "application/json")
                return
            resolved = _resolve(path)
            if resolved is None:
                sim.record_not_found(path)
                self._send(404, b"no such upstream", "text/plain")
                return
            kind, key = resolved
            if kind == "archive":
                status, body, validators = sim.serve_archive(
                    key,
                    if_none_match=self.headers.get("If-None-Match"),
                    if_modified_since=self.headers.get("If-Modified-Since"),
                )
                if status == 304:
                    # The status line and the validators, and nothing that describes a body:
                    # there is none, by the status alone (RFC 9110, 15.4.5).
                    self.send_response(status)
                    for name, value in validators.items():
                        self.send_header(name, value)
                    self.end_headers()
                    return
                self._send(status, body, "application/zip", validators)
            else:
                status, body = sim.serve_feed(key)
                self._send(status, body, "application/x-protobuf")

        def do_POST(self) -> None:  # noqa: N802
            path = urlparse(self.path).path
            if path in _NJT_ROUTES:
                length = int(self.headers.get("Content-Length", 0))
                fields = _multipart_fields(
                    self.rfile.read(length), self.headers.get("Content-Type", "")
                )
                if path == "/njt/getToken":
                    status, body = sim.serve_njt_token(fields)
                    # A 307 needs its Location, and it is absolute so the client
                    # cannot resolve it relative to anything but this simulator.
                    headers = {"Location": sim.redirect_location()} if status == 307 else None
                    self._send(status, body, "application/json", headers)
                elif path == NJT_REDIRECT_PATH:
                    status, body = sim.serve_njt_redirect_target(fields)
                    self._send(status, body, "application/json")
                elif path in _NJT_RT_FEEDS:
                    status, body = sim.serve_njt_rt(_NJT_RT_FEEDS[path], fields)
                    kind = "application/x-protobuf" if status == 200 else "application/json"
                    self._send(status, body, kind)
                else:
                    status, body = sim.serve_njt_gtfs(fields)
                    # An error body is JSON, a success body is the zip. Sending the
                    # right content type for each keeps the app's own handling
                    # honest rather than letting it succeed on a mislabeled body.
                    kind = "application/zip" if status == 200 else "application/json"
                    self._send(status, body, kind)
                return
            if path != "/__control":
                sim.record_not_found(path)
                self._send(404, b"", "text/plain")
                return
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length) or b"{}")
            # 400 ON ANYTHING NOT ACTED ON. The browser tier's only check on a
            # control call is response.ok(), so a 200 for an ignored payload made
            # that assertion meaningless: a renamed field or a mistyped key would
            # sail through and the spec would fail a minute later blaming the
            # frontend for not reacting to an outage nobody caused.
            try:
                if "mode" in payload:
                    sim.set_mode(payload["key"], payload["mode"])
                elif "publication" in payload:
                    sim.set_publication(payload["key"], payload["publication"])
                elif "token_mode" in payload:
                    sim.set_token_mode(payload["token_mode"])
                elif "alerts_end_in_s" in payload:
                    sim.alerts_end_in_s = payload["alerts_end_in_s"]
                else:
                    raise ValueError(
                        f"control payload names none of "
                        f"mode/publication/token_mode/alerts_end_in_s: {sorted(payload)}"
                    )
            except (ValueError, KeyError) as exc:
                self._send(400, json.dumps({"error": str(exc)}).encode(), "application/json")
                return
            self._send(200, b'{"ok":true}', "application/json")

    return Handler
