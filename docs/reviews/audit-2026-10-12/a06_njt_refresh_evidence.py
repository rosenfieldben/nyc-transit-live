"""A06's evidence half, "a changing upstream publication without a restart" in each of the
three incidents' shapes: the audit witness of Release 2, Step 2 (the design,
docs/design/static-refresh.md, its 6.2, the second Witness bullet).

THE RECORD'S CLAIM (docs/reviews/audit-2026-10-12.md, A06's Repair): "Coordinate NJT refresh
with the authentication budget. Test a process crossing a service-day boundary and a changing
upstream publication without a restart." Step 1 took a changing publication on its 6 h timer
(f07's Part C; a06_njt_refresh_budget.py, A06b, its token budget). Step 2 (the design's 6.2)
checks AT ONCE on the evidence the trains poll's own decode gives, and keeps checking on Q3's
rungs while that evidence holds: a behind run (njt-schedule-behind's, number mismatches), a
MISS run (Q9: misses that are not ADDED, trip ids the held schedule lacks) and a stop run (Q8:
trips calling at stop ids the held table lacks, or impossible speeds). Where its checks cannot
complete it raises static-refresh-failing on /healthz (Q4, Q18), never gating.

RECORDED DISPOSITION: FIXED (claude/release2-step2-evidence-triggers). Every shape below runs
in the real app, and each acceptance claim of the design's 6.2 holds as written.

BEFORE: not measured by this script, which is new with the repair. By the design's 6.1 a
Step 1 process checked on its cold start, its 6 h timer and its validity crossings only, so a
publication that moved the trains reached it at the next timer check, up to 6 h later, and no
code said that its checks were failing.

WHAT IT DRIVES. The REAL lifespan (main.lifespan) with its REAL NJ Transit warmup, trains
poll (pollers._refresh_njt and its two witnesses, pollers._read_witnesses) and refresh worker
(static_refresh.RefreshWorker); the REAL njt_auth.njt_post, njt_post_borrowed, TokenCache and
_httpx_post over a REAL socket to a fake getToken, getGTFS and getTripUpdates on 127.0.0.1;
/api/status and /healthz read through httpx.ASGITransport; and the monitor's
production:njt-schedule line, contract_monitor._check_production_njt_schedule loaded by path,
put to each /api/status as the monitor would put it, beside the monitor's own decode of the
fake feed against the publication the fake getGTFS serves (None while getGTFS refuses, since
the monitor's run would be refused too). The other five archives' loads, the bus index and
every other poll are stubbed as f07's Part A stubs them; the worker checks those five archives
on their own hourly timer, and each of those checks is answered 304.

THE CLOCK. time.time is replaced for the run by a clock this script alone moves and that
STANDS STILL between moves, so every instant printed is one the script set and every run
prints the same instants. The token cache's two clocks are that clock too, so a token ages
past MAX_TOKEN_AGE_S, and an allowance hold runs, on the timeline the script moves. The
worker's jitter is pinned at its middle (rand 0.5), so each of Q3's rungs is exactly 10, 20,
40 or 60 minutes. A step is a barrier: with no trains poll in flight and the worker parked
with no wake pending it changes what the fake serves and sets the clock (World.at says why),
then waits for a decode at the new instant and for the worker to be quiet (three more decodes
with no check in flight or begun), then reads /api/status and /healthz. Nothing waits for real
time beyond the app's own 5 ms poll interval.

THE SHAPES, each from a fresh world: a cold start at T0, 09:00 Eastern on 2026-09-01, onto
njt_gtfs (the committed fixture) with the committed capture njt_tu.pb, in step. Instants are
printed as offsets from T0.
  (1)  2026-11-03's: the trains move to trip ids njt_gtfs lacks and getGTFS serves the
       publication with them: the MISS run starts a check at once, which adopts it, the
       mismatch rule having seen nothing (joined 0, checked 0).
  (2)  2026-11-22's: trip ids renumbered (a rotation, 78 trains refuted, 8 missed): the behind
       run starts a check at once, which adopts the publication they are on.
  (3)  Run 445's: the trains contradict the held schedule while getGTFS still serves it: the
       rungs retry (unchanged at 10, 20, 40, 60 min) until the fake publishes the matching
       one, then stop when the evidence ends.
  (4)  2026-11-22's with its misses thinned under Q9's trigger while the trains are still
       refuted: the MISS run ends and the rungs continue while the behind run is open.
  (5)  Misses that are not ADDED moving between 2 and 3: one check.
  (6)  Trips at an absent stop id moving between 4 and 5 (built from the stop stand-in whose
       trip ids are kept): one check.
  (7)  Three successive candidates the gate refuses: static-refresh-failing on the third,
       /healthz 200.
  (8)  getGTFS refusing every token: outside a hold the age arm raises the code at three
       timer periods; inside an allowance hold the held time is left out and nothing is raised.
  (9)  A usage-limit refusal while a behind run is open: failed, no rung before its timer.
  (10) The API first: a candidate whose trip ids the trains do not carry is held back for
       more than three timer periods with one held_back_since and no code, then promoted
       once the feed moves.
  (11) Steady state: nothing triggers.
Per shape it prints each check with its trigger, instant and outcome (asserted to be what
/api/status static_archives.njt reads after it: last_check_trigger, last_checked_at,
last_check, next_check_at), the generation's promoted_at, njt_feeds and njt_evidence as they
change, the codes /healthz raised and when, production:njt-schedule's line as the monitor
prints it whenever its verdict changes, and the getGTFS POSTs the shape made (the bound on
downloads, Step 2's condition 7).

HERMETIC. Every NJ Transit address seam points at a non-resolvable host before the backend is
imported and at the fake on 127.0.0.1 after it; njt_auth._httpx_post is wrapped by a guard
that refuses any other host. No request leaves for the other five archives either: their
checks' transfer is the 304 above, and their download refuses to run. The credentials are
fabricated, and start "f05-" for A01's reason: _hermetic.verify() accepts a fabricated pair only
under the two prefixes its own records use. The data directory is a temp directory.
NJT_REFRESH_PERIOD_S is pinned to Q2's 21600 s and PUBLIC_REFRESH_PERIOD_S to its 3600 s before
the import, so a developer's .env cannot change a period under the record.

AMENDED ON claude/release2-step4b-refresh (Release 2, Step 4b; "Open at the build", item 67,
beside items 59 and 65), and no number, instant or claim about NJ Transit moved. The one worker
now checks the subway's, LIRR's, Metro-North's, PATH's and the ferry's archives too, each an hour
from its last check's end, and /healthz names static-refresh-failing when ANY of the six has an
arm, the age arm past three hours for those five. This script's steps are hours long, so where
nothing answered the five's checks the code was raised for them at a world's first six-hour step.
What changed is the world. The five's checks happen in it as production's worker makes them:
RefreshWorker.next_check chooses each and make runs it, in the real loop, and only the transfer
is this script's (static_shared.conditional_get, answering a 304: the publisher's own word that
nothing changed). Metro-North is held too, as a cold start that loaded both railroads holds it:
left without a generation, its download would be the worker's to try again on the warmups' rungs.
A step now waits for the five's checks as it waits for NJ Transit's (World.settle), so /healthz
is read once every check due at that instant has ended. One check is new, the last, which says
those checks were made and how each ended.

RUN (from the repository root):
  .venv/bin/python docs/reviews/audit-2026-10-12/a06_njt_refresh_evidence.py

Exits 0 while the repair holds as written, non-zero with the failed check named.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import importlib.util
import io
import json
import logging
import os
import re
import sys
import tempfile
import time
import zipfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
FIXTURES = BACKEND / "tests" / "fixtures"
BRANCH = "claude/release2-step2-evidence-triggers"

# Everything below is set BEFORE the first backend import: each seam is read once, at import,
# and load_dotenv fills only keys that are absent, so a value set here is the one used.
_TMP = Path(tempfile.mkdtemp(prefix="a06c-data-"))
os.environ["DATA_DIR"] = str(_TMP)
os.environ["NJT_USERNAME"] = "f05-a06c-fabricated-user"
os.environ["NJT_PASSWORD"] = "f05-a06c-fabricated-pass"
for _seam in ("NJT_TOKEN_URL", "NJT_STATIC_URL", "NJT_TU_URL", "NJT_ALERTS_URL"):
    os.environ[_seam] = f"http://a06c-no-such-host.invalid/{_seam.lower()}"
# Q2's period, pinned: every instant this record names is counted in it.
os.environ["NJT_REFRESH_PERIOD_S"] = "21600"
# And the other five archives' (Release 2, Step 4b), whose checks the last check counts.
os.environ["PUBLIC_REFRESH_PERIOD_S"] = "3600"

sys.path.insert(0, str(REPO / "docs" / "reviews" / "audit-2026-09-05"))
import _hermetic  # noqa: E402

_hermetic.contain(keep_credentials=True)
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "tests"))

import bus_static  # noqa: E402
import ferry_static  # noqa: E402
import held_generations  # noqa: E402  (the shared setup helper: Release 2, Step 4a)
import httpx  # noqa: E402
import main  # noqa: E402
import njt_auth  # noqa: E402
import njt_static  # noqa: E402
import path_static  # noqa: E402
import pollers  # noqa: E402
import railroad_static  # noqa: E402
import static_data  # noqa: E402
import static_generations  # noqa: E402
import static_refresh  # noqa: E402
import static_shared  # noqa: E402
from feeds import njt as njt_feed  # noqa: E402
from feeds.shared import NYC_TZ  # noqa: E402
from google.transit import gtfs_realtime_pb2 as pb  # noqa: E402

_REAL_HTTPX_POST = njt_auth._httpx_post


async def _guarded_post(url, form, timeout_s, **kwargs):
    """The real transport, for 127.0.0.1 only: no NJ Transit request leaves this machine."""
    if urlparse(url).hostname != "127.0.0.1":
        raise SystemExit(f"GUARD: refused an NJ Transit request to {url!r}")
    return await _REAL_HTTPX_POST(url, form, timeout_s, **kwargs)


njt_auth._httpx_post = _guarded_post
_hermetic.verify(expect_configured=True)

# The monitor, loaded by path as its tests load it: scripts/ is not a package.
_CM_PATH = BACKEND / "scripts" / "contract_monitor.py"
_spec = importlib.util.spec_from_file_location("contract_monitor_for_a06c", _CM_PATH)
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)

FAILURES: list[str] = []
CAPTURED_LOGS: list[str] = []
# The worker's own "unexpected error" log, kept apart so the wait loop reads a flag rather
# than every line the polls logged: after one, the worker sleeps 60 s of real time.
UNEXPECTED: list[str] = []
H = 3600
PERIOD = static_refresh.NJT_PERIOD_S
INVALID = b'{"errorMessage":"Invalid token."}'
# getToken's daily-cap body (njt_auth.is_mint_quota_error), the shape a06_njt_refresh_budget.py
# models getGTFS's usage-limit refusal on, since getGTFS's own is not probed.
USAGE_LIMIT = b'{"errorMessage":"Daily usage limit of 10 exceeded"}'


class _Collector(logging.Handler):
    def emit(self, record: logging.LogRecord) -> None:
        line = f"{record.levelname} {record.name}: {record.getMessage()}"
        if record.exc_info and record.exc_info[1] is not None:
            # The exception itself, so a worker fault reads as what it was.
            line += f" [{type(record.exc_info[1]).__name__}: {record.exc_info[1]}]"
        CAPTURED_LOGS.append(line)
        if "unexpected error" in line:
            UNEXPECTED.append(line)


def check(label: str, condition: bool, detail: str = "") -> bool:
    """One acceptance claim. The detail is what was found, printed with a FAIL only: a PASS's
    facts are the step lines above it."""
    shown = f"  ({detail})" if detail and not condition else ""
    print(f"   [{'PASS' if condition else 'FAIL'}] {label}{shown}")
    if not condition:
        FAILURES.append(label + (f" ({detail})" if detail else ""))
    return condition


# ---------------------------------------------------------------------------
# The clock
# ---------------------------------------------------------------------------


class Clock:
    """The wall clock every module reads through time.time, frozen between the script's
    moves: an instant printed is an instant set, and a check's last_checked_at is the step's
    own instant whatever the check cost in real time."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def set(self, at: float) -> None:
        self.now = float(at)


CLOCK = Clock()


def ny(day: str, hour: int, minute: int = 0, second: int = 0) -> float:
    return (
        datetime.strptime(day, "%Y%m%d")
        .replace(hour=hour, minute=minute, second=second, tzinfo=NYC_TZ)
        .timestamp()
    )


# Inside njt_gtfs's span (20260818 to 20270501), on the capture's own date, and in the
# morning, so a shape's 25 hours cross one Eastern midnight and no validity crossing.
T0 = ny("20260901", 9)


def fmt(offset: float | None) -> str:
    """An offset from T0 as +HH:MM:SS, hours past 24 kept as hours."""
    if offset is None:
        return "null"
    whole = round(abs(offset) * 1000)
    seconds, millis = divmod(whole, 1000)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    text = f"{'-' if offset < 0 else '+'}{hours:02d}:{minutes:02d}:{secs:02d}"
    return text + (f".{millis:03d}" if millis else "")


def rel(at: float | None) -> str:
    return "null" if at is None else fmt(at - T0)


# ---------------------------------------------------------------------------
# Publications and trip-update bodies, built from the committed fixtures
# ---------------------------------------------------------------------------

TU = (FIXTURES / "njt_tu.pb").read_bytes()
STOP_STANDIN_KEPT = (FIXTURES / "njt_tu_stops_renumbered_trips_kept.pb").read_bytes()
_SR = pb.TripDescriptor.ScheduleRelationship


def members() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted((FIXTURES / "njt_gtfs").glob("*.txt"))}


def zip_bytes(parts: dict[str, bytes]) -> bytes:
    """A deflated archive of `parts`, every member dated alike, so its content digest is the
    members' and not the moment it was written."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 9, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, body)
    return buf.getvalue()


def held_trip_ids(parts: dict[str, bytes]) -> list[str]:
    return [line.split(",", 1)[0] for line in parts["trips.txt"].decode().split("\r\n")[1:] if line]


def retripped(parts: dict[str, bytes], rename) -> dict[str, bytes]:
    """`parts` with each trip id (the first column of trips.txt and stop_times.txt) through
    `rename`: the same trains under the ids another publication gives them."""
    out = dict(parts)
    for name in ("trips.txt", "stop_times.txt"):
        lines = out[name].decode("utf-8").split("\r\n")
        rows = [lines[0]]
        for line in lines[1:]:
            if line:
                trip_id, rest = line.split(",", 1)
                line = f"{rename(trip_id)},{rest}"
            rows.append(line)
        out[name] = "\r\n".join(rows).encode("utf-8")
    return out


def only_day(parts: dict[str, bytes], day: str) -> dict[str, bytes]:
    """`parts` with a calendar whose only added day is `day` (test_static_generation's
    only_day): before today, a schedule the always-gate refuses as expired."""
    out = dict(parts)
    services = sorted(
        {line.split(",")[2] for line in out["trips.txt"].decode().split("\r\n")[1:] if line}
    )
    rows = "".join(f"{service},{day},1\r\n" for service in services)
    out["calendar_dates.txt"] = ("service_id,date,exception_type\r\n" + rows).encode()
    return out


def rekeyed(raw: bytes, rename, *, drop: frozenset[str] = frozenset()) -> bytes:
    """`raw` with every non-empty trip id through `rename`, and the trip updates whose own id
    is in `drop` taken out: the trains NJ Transit's realtime feed sends under another
    publication's ids."""
    feed = pb.FeedMessage.FromString(raw)
    kept = []
    for entity in feed.entity:
        if entity.HasField("trip_update") and entity.trip_update.trip.trip_id:
            trip = entity.trip_update.trip
            if trip.trip_id in drop:
                continue
            trip.trip_id = rename(trip.trip_id)
        kept.append(entity)
    del feed.entity[:]
    feed.entity.extend(kept)
    return feed.SerializeToString()


def scheduled_trip_ids(raw: bytes, held: set[str]) -> list[str]:
    """The running, SCHEDULED trip updates' ids that join `held`, in feed order."""
    found = []
    for entity in pb.FeedMessage.FromString(raw).entity:
        trip = entity.trip_update.trip if entity.HasField("trip_update") else None
        if (
            trip is not None
            and trip.schedule_relationship == _SR.Value("SCHEDULED")
            and trip.trip_id in held
        ):
            found.append(trip.trip_id)
    return found


def with_standin_trips(count: int) -> bytes:
    """njt_tu.pb with its first `count` running trip updates that call at a stop id
    njt_gtfs lacks in the stop stand-in (stop ids renumbered as on 2026-11-03, trip ids kept)
    taken from the stand-in: `count` trips at an absent stop id, every train still joined."""
    capture = pb.FeedMessage.FromString(TU)
    standin = pb.FeedMessage.FromString(STOP_STANDIN_KEPT)
    stops = GENERATIONS["A"].stops
    swapped = 0
    for mine, theirs in zip(capture.entity, standin.entity, strict=True):
        if swapped == count:
            break
        if not theirs.HasField("trip_update"):
            continue
        if theirs.trip_update.trip.schedule_relationship in (
            _SR.Value("CANCELED"),
            _SR.Value("DELETED"),
        ):
            continue
        if any(
            stu.stop_id and stu.stop_id not in stops for stu in theirs.trip_update.stop_time_update
        ):
            mine.CopyFrom(theirs)
            swapped += 1
    return capture.SerializeToString()


BASE = members()
IDS = held_trip_ids(BASE)
JOINED = scheduled_trip_ids(TU, set(IDS))
# 2026-11-22's renumbering: eight of the trains given ids njt_gtfs lacks (missed), the rest
# rotated among njt_gtfs's other ids (joined, every one another train: refuted).
NOV22_MISSED = frozenset(JOINED[:8])
_REST = sorted(set(IDS) - NOV22_MISSED)
NOV22 = {trip: _REST[(i + 1) % len(_REST)] for i, trip in enumerate(_REST)}
NOV22.update({trip: f"X{trip}" for trip in NOV22_MISSED})
# Run 445's: every id rotated among njt_gtfs's own, so every train joins another train.
_ALL = sorted(IDS)
ROTATED = {trip: _ALL[(i + 1) % len(_ALL)] for i, trip in enumerate(_ALL)}

PUB = {
    "A": zip_bytes(BASE),
    "N": zip_bytes(retripped(BASE, lambda t: f"N{t}")),
    "NOV22": zip_bytes(retripped(BASE, lambda t: NOV22.get(t, t))),
    "ROT": zip_bytes(retripped(BASE, lambda t: ROTATED.get(t, t))),
    "E": zip_bytes(retripped(BASE, lambda t: f"E{t}")),
    "ONLY0829": zip_bytes(only_day(BASE, "20260829")),
    "ONLY0830": zip_bytes(only_day(BASE, "20260830")),
    "ONLY0831": zip_bytes(only_day(BASE, "20260831")),
}
CONTENT = {key: static_shared.archive_content_digest(raw) for key, raw in PUB.items()}


def build(raw: bytes):
    path = _TMP / "built" / f"{hashlib.sha256(raw).hexdigest()}.zip"
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(raw)
    return njt_static.build_njt_generation(path)


GENERATIONS = {key: build(PUB[key]) for key in ("A", "N", "NOV22", "ROT", "E")}

BODY = {
    "TU": TU,
    "N": rekeyed(TU, lambda t: f"N{t}"),
    "NOV22": rekeyed(TU, lambda t: NOV22.get(t, t)),
    "NOV22_THIN": rekeyed(TU, lambda t: NOV22.get(t, t), drop=NOV22_MISSED),
    "ROT": rekeyed(TU, lambda t: ROTATED.get(t, t)),
    "MISS3": rekeyed(TU, lambda t: f"Q{t}" if t in JOINED[:3] else t),
    "MISS2": rekeyed(TU, lambda t: f"Q{t}" if t in JOINED[:2] else t),
    "STOP5": with_standin_trips(5),
    "STOP4": with_standin_trips(4),
    "E": rekeyed(TU, lambda t: f"E{t}"),
}


def measured(body: str, publication: str) -> dict[str, int]:
    """One body under one publication, by the decoder and the witness: the shape's premise."""
    generation = GENERATIONS[publication]
    *_, report = njt_feed.decode_njt_trip_updates(
        BODY[body], generation.stops, generation.trips, T0, generation.lines
    )
    witness = njt_feed.read_witnesses(BODY[body], generation.stops, generation.trips)
    return {**report.counts(), **witness.counts()}


# ---------------------------------------------------------------------------
# The fake NJ Transit, on a real socket
# ---------------------------------------------------------------------------


class FakeNjt:
    """getToken, getGTFS and getTripUpdates on 127.0.0.1. getToken issues a new token each
    time; getTripUpdates answers `tu` to any token; getGTFS answers `gtfs` in mode "serve",
    the invalid-token refusal in "refuse_token", the usage-limit refusal in "usage_limit".
    Every request is counted by path."""

    def __init__(self) -> None:
        self.port = 0
        self.reset()

    def reset(self) -> None:
        self.gtfs = PUB["A"]
        self.tu = TU
        self.mode = "serve"
        self.counts: Counter = Counter()

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/{name}"

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            name = lines[0].split(" ")[1].rsplit("/", 1)[-1]
            length = 0
            for line in lines[1:]:
                if line.lower().startswith("content-length:"):
                    length = int(line.split(":", 1)[1])
            if length:
                await reader.readexactly(length)
            self.counts[name] += 1
            status = 200
            if name == "getToken":
                body = json.dumps({"UserToken": f"a06c-token-{self.counts[name]}"}).encode()
            elif name == "getGTFS":
                if self.mode == "refuse_token":
                    status, body = 500, INVALID
                elif self.mode == "usage_limit":
                    status, body = 500, USAGE_LIMIT
                else:
                    body = self.gtfs
            else:
                body = self.tu
            reason = b"OK" if status == 200 else b"Internal Server Error"
            writer.write(
                b"HTTP/1.1 %d %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
                % (status, reason, len(body))
            )
            writer.write(body)
            await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            # A poll cancelled at a world's shutdown: nothing to answer, nothing measured.
            pass
        finally:
            writer.close()


# ---------------------------------------------------------------------------
# Stubs for the five other archives and every other poll (f07's Part A)
# ---------------------------------------------------------------------------

SUBWAY_STOPS = {"101N": {"name": "Van Cortlandt Park", "lat": 40.889, "lon": -73.898}}
RAILROAD_DATA = {
    "LIRR": {
        "stops": {"1": {"name": "Amagansett", "lat": 40.976, "lon": -72.143}},
        "trips": {"t1": {"route_id": "5", "shape_id": "s1"}},
        "shapes": {"s1": [[40.7, -74.0], [40.71, -74.01]]},
        "routes": {"5": {"long_name": "Montauk Branch", "short_name": None}},
        "stop_times": {"t1": ["1"]},
    },
    # Held as LIRR is: a system with no generation is the refresh worker's to download again.
    "MNR": {
        "stops": {"1": {"name": "Grand Central", "lat": 40.753, "lon": -73.977}},
        "trips": {"m1": {"route_id": "1", "shape_id": "s1"}},
        "shapes": {"s1": [[40.753, -73.977], [40.805, -73.939]]},
        "routes": {"1": {"long_name": "Hudson", "short_name": None}},
        "stop_times": {"m1": ["1"]},
    },
}
PATH_DATA = {
    "stops": {"26733": {"id": "26733", "name": "Newark", "lat": 40.73, "lon": -74.16}},
    "child_to_parent": {"781718": "26733"},
    "trips": {"p1": {"route_id": "862", "direction_id": "0", "shape_id": "s1"}},
    "shapes": {"s1": [[40.73, -74.16], [40.71, -74.01]]},
    "routes": {"862": {"long_name": "Newark - WTC", "short_name": None, "color": "d93a30"}},
    "stop_times": {"p1": ["781718"]},
}
FERRY_DATA = {
    "stops": {"18": {"id": "18", "name": "Pier 11", "lat": 40.703, "lon": -74.005}},
    "trips": {"f1": {"route_id": "ER", "direction_id": "0", "shape_id": "s1", "headsign": None}},
    "shapes": {"s1": [[40.709, -73.967], [40.703, -74.005]]},
    "routes": {"ER": {"long_name": "East River", "short_name": None}},
}


# The other five archives' checks, in every world: (archive, trigger, outcome) as each ended.
OTHER_CHECKS: list[tuple[str, str, str | None]] = []
# (offset, archive, arms) for each of the five /api/status read as failing.
OTHER_ARMS: list[tuple[str, str, list[str]]] = []


async def _not_modified(url: str, held: object, **_: object) -> static_shared.Answer:
    """The transfer of a check of one of the other five archives: its publisher's 304."""
    return static_shared.Answer(None)


async def _no_download(url: str, *_: object) -> None:
    """The cold start's transfer, which nothing here should reach: their loads are canned."""
    raise SystemExit(f"GUARD: refused a download of {url!r}")


def install_stubs() -> list[tuple[object, str, object]]:
    """Every loader but NJ Transit's and every refresher but the trains poll's, replaced by a
    no-op that serves something fresh, so /healthz reads the NJ Transit codes this record is
    about and no other archive's. Returns the undo list."""
    saved: list[tuple[object, str, object]] = []

    def swap(module: object, name: str, value: object) -> None:
        saved.append((module, name, getattr(module, name)))
        setattr(module, name, value)

    async def subway_stops():
        return dict(SUBWAY_STOPS)

    async def railroad_load():
        return {k: (dict(v) if v else None) for k, v in RAILROAD_DATA.items()}

    async def path_load():
        return dict(PATH_DATA)

    async def ferry_load():
        return dict(FERRY_DATA)

    async def bus_index():
        return None

    swap(main, "load_subway_stops", subway_stops)
    # What the real one leaves for the build to read (Release 2, Step 4a), as f07's does.
    swap(static_data, "SUBWAY_GTFS_ZIP", held_generations.SubwayArchive(SUBWAY_STOPS))
    # One line that draws, so /healthz reads no subway geometry fault (f07's reason).
    swap(
        main,
        "load_subway_route_shapes",
        lambda _archive: [{"route": "1", "polylines": [[[40.7, -74.0], [40.71, -74.01]]]}],
    )
    swap(main, "load_subway_stations", lambda _archive: {})
    swap(main, "load_subway_station_routes", lambda _archive: {})
    swap(main, "load_subway_station_complexes", lambda _archive: {})
    swap(
        railroad_static,
        "load_railroad_static",
        held_generations.canned_load(railroad_static, railroad_load),
    )
    swap(path_static, "load_path_static", held_generations.canned_load(path_static, path_load))
    swap(
        ferry_static, "load_ferry_static", held_generations.canned_load(ferry_static, ferry_load)
    )
    swap(bus_static, "ensure_index", bus_index)
    # Their refresh is the real worker's, over this transfer (Release 2, Step 4b).
    swap(static_shared, "conditional_get", _not_modified)
    swap(static_shared, "_stream_to_file", _no_download)

    for feed in ("buses", "subways", "railroads", "path", "ferry"):

        def make(name: str):
            async def refresher(app, client):
                # A poll that worked, dated by the script's clock, so a feed is fresh at
                # every instant the script reads /healthz at.
                entry = app.state.feed_cache[name]
                entry["data"] = []
                entry["fetched_at"] = time.time()
                entry["feed_timestamp"] = time.time()
                entry["error"] = None

            return refresher

        swap(pollers, f"_refresh_{feed}", make(feed))

    async def refresh_alerts(app, client):
        return None

    swap(pollers, "_refresh_alerts", refresh_alerts)

    real_refresh_njt = pollers._refresh_njt

    async def gated_refresh_njt(app, client):
        # THE TRAINS POLL, REAL, BEHIND THE STEP'S GATE: a step moves the clock only while it
        # holds the gate, so every poll, its request, its re-mint and its decode, happens
        # wholly at one instant (World.at).
        async with POLL_GATE:
            await real_refresh_njt(app, client)

    swap(pollers, "_refresh_njt", gated_refresh_njt)
    # The trains poll decodes every 5 ms of real time, at whatever instant the script set.
    swap(pollers, "POLL_INTERVAL_S", 0.005)
    swap(pollers, "ALERT_POLL_INTERVAL_S", 0.005)
    return saved


def undo(saved: list[tuple[object, str, object]]) -> None:
    for module, name, value in reversed(saved):
        setattr(module, name, value)


# Held by the trains poll for each poll and by a step while it moves the clock.
POLL_GATE = asyncio.Lock()


async def wait_for(predicate, what: str, timeout_s: float = 30.0) -> None:
    """Yield until `predicate` holds. The bound is a failure bound, never a measurement: a
    run that reaches it has hung, and says on what."""
    deadline = time.monotonic() + timeout_s
    while not predicate():
        if time.monotonic() > deadline:
            raise SystemExit(f"HUNG: waited {timeout_s} s for {what}")
        if UNEXPECTED:
            raise SystemExit(f"the refresh worker logged an unexpected error: {UNEXPECTED[0]}")
        await asyncio.sleep(0.001)


# ---------------------------------------------------------------------------
# One world: the real app, a fresh token cache, a fresh data directory
# ---------------------------------------------------------------------------


@dataclass
class Check:
    at: float
    trigger: str
    outcome: str | None
    error: str | None
    posts: int
    runs_at_start: tuple[tuple[str, float], ...]
    feeds_at_start: dict | None
    interlock: dict | None
    next_at: float | None
    next_trigger: str
    held_since: float | None
    failures: int


@dataclass
class Reading:
    at: float
    archive: dict
    feeds: dict
    evidence: dict
    healthz: int
    degraded: tuple[str, ...]
    monitor: str
    monitor_status: str
    arms: tuple[str, ...]
    getgtfs: int


def feeds_text(feeds: dict | None) -> str:
    if not feeds:
        return "null"
    return (
        f"joined {feeds.get('joined')}, checked {feeds.get('checked')}, mismatches "
        f"{feeds.get('number_mismatches')}; running {feeds.get('running')}, added "
        f"{feeds.get('added')}, missed {feeds.get('missed')}; absent-stop trips "
        f"{feeds.get('absent_stop_trips')}; fast {feeds.get('fast_pairs')} of "
        f"{feeds.get('measured_pairs')} pairs"
    )


def runs_text(runs: tuple[tuple[str, float], ...]) -> str:
    return ", ".join(f"{name} since {rel(since)}" for name, since in runs) or "none"


def open_runs(evidence: dict) -> tuple[tuple[str, float], ...]:
    """/api/status njt_evidence's open runs as (name, since): which run, not how long."""
    return tuple(
        (name, evidence[name]["since"]) for name in ("behind", "miss", "stop") if evidence.get(name)
    )


def evidence_text(evidence: dict) -> str:
    return f"open {runs_text(open_runs(evidence))}; raised_by {evidence.get('raised_by')}"


def side_text(side: dict | None) -> str:
    if side is None:
        return "null"
    # The stop witness's counts and verdict too, since ruling M judges by them (Claude's
    # fifth pass on PR #165): a FAIL on a stop-arm hold names what held it.
    return (
        f"{side['joined']}/{side['checked']}/{side['number_mismatches']}/{side['missed']}/"
        f"{side.get('absent_stop_trips')}/{side.get('measured_pairs')}/"
        f"{side.get('fast_pairs')}/{side.get('stop_past')}"
    )


def counts_text(counts: dict | None) -> str:
    if counts is None:
        return "null"
    return (
        f"live {side_text(counts['live'])}, candidate {side_text(counts['candidate'])} "
        "(joined/checked/mismatches/missed/absent stop trips/measured pairs/fast pairs/"
        "stop past)"
    )


_MONITOR_BUILDS: dict[str, object] = {}


def _monitor_generation(fake: FakeNjt):
    """The publication the fake getGTFS serves, built once per content, as the monitor run
    downloads it; None while getGTFS refuses (the run's download would be refused too) or the
    publication does not build."""
    if fake.mode != "serve":
        return None
    key = hashlib.sha256(fake.gtfs).hexdigest()
    if key not in _MONITOR_BUILDS:
        try:
            _MONITOR_BUILDS[key] = build(fake.gtfs)
        except Exception:  # noqa: BLE001 - a publication the run could not read: no decode
            _MONITOR_BUILDS[key] = None
    return _MONITOR_BUILDS[key]


def monitor_fresh(fake: FakeNjt):
    """The monitor run's own decode, beside production's: the fake feed against the
    publication the fake getGTFS serves, None where there is none (_monitor_generation)."""
    generation = _monitor_generation(fake)
    if generation is None:
        return None
    *_, report = njt_feed.decode_njt_trip_updates(
        fake.tu, generation.stops, generation.trips, CLOCK(), generation.lines
    )
    return report


def monitor_own(fake: FakeNjt):
    """The monitor run's own witness read of the same feed against the same publication's
    served stops and trips, as the monitor reads it beside its decode (Claude's fourth pass
    on PR #165: without it the line has nothing to vouch with, and its FAIL says this run
    does not vouch for its download, ruling L's words in Claude's fifth pass)."""
    generation = _monitor_generation(fake)
    if generation is None:
        return None
    return njt_feed.read_witnesses(fake.tu, generation.stops, generation.trips)


class World:
    def __init__(self, app, fake: FakeNjt) -> None:
        self.app = app
        self.fake = fake
        self.worker = app.state.static_refresh
        self.checks: list[Check] = []
        self.readings: list[Reading] = []
        self.in_flight = False
        self.parked = False
        self.decodes = 0
        self.others = 0  # checks begun of the other five archives
        self.client: httpx.AsyncClient | None = None
        self._shown: dict[str, object] = {}
        self._printed = 0
        self._interlock_shown: object = None
        self._error_shown: object = None
        # Each check against /api/status read after it: trigger, instant, outcome and the
        # next check, which the CHECK lines print, must be what the operator reads.
        self.api_mismatches: list[str] = []

    def instrument(self) -> None:
        """Count the worker's checks and the trains poll's decodes, and know when the worker is
        parked, by wrapping the four methods its loop and the poll call by name (instance
        attributes shadow them). The other five archives' checks are kept apart from NJ
        Transit's, which `checks` holds and every shape counts."""
        worker = self.worker
        real_check = worker.check
        real_check_public = worker.check_public
        real_note = worker.note_njt_decode
        real_wait = worker._wait

        async def parked(timeout):
            self.parked = True
            try:
                await real_wait(timeout)
            finally:
                self.parked = False

        async def counted(trigger: str):
            self.in_flight = True
            posts = self.fake.counts["getGTFS"]
            runs = static_refresh.read_evidence(self.app.state).runs()
            feeds = dict(getattr(self.app.state, "njt_feed_health", None) or {})
            try:
                outcome = await real_check(trigger)
            finally:
                self.in_flight = False
            record = worker.njt
            row = Check(
                CLOCK(),
                trigger,
                outcome,
                record.last_refresh_error,
                self.fake.counts["getGTFS"] - posts,
                runs,
                feeds,
                record.interlock_counts,
                record.next_check_at,
                record.next_trigger,
                record.held_back_since,
                record.consecutive_failures,
            )
            self.checks.append(row)
            return outcome

        async def counted_other(archive: str, trigger: str):
            self.in_flight = True
            self.others += 1
            try:
                outcome = await real_check_public(archive, trigger)
            finally:
                self.in_flight = False
            OTHER_CHECKS.append((archive, trigger, outcome))
            return outcome

        def noted() -> None:
            self.decodes += 1
            real_note()

        worker.check = counted
        worker.check_public = counted_other
        worker.note_njt_decode = noted
        worker._wait = parked

    async def settle(self) -> None:
        """Until the worker is quiet: three decodes at this instant with no check in flight and
        none begun, of any of the six archives. Each decode wakes the worker, so three in a row
        with nothing begun means it found nothing due."""
        while True:
            if self.in_flight:
                await wait_for(lambda: not self.in_flight, "a check to end")
                continue
            begun, decodes = self.begun(), self.decodes
            await wait_for(
                lambda begun=begun, decodes=decodes: (
                    self.in_flight or self.begun() != begun or self.decodes >= decodes + 3
                ),
                "three decodes",
            )
            if not self.in_flight and self.begun() == begun and self.decodes >= decodes + 3:
                return

    def begun(self) -> int:
        """The checks so far, of all six archives."""
        return len(self.checks) + self.others

    async def at(
        self,
        offset: float,
        *,
        tu: str | None = None,
        gtfs: str | None = None,
        mode: str | None = None,
        say: str | None = None,
    ) -> list[Check]:
        """Move the world to T0 + `offset`, first changing what the fake serves, and return the
        checks that ran there.

        THE MOVE IS A BARRIER. Holding the gate, no trains poll is in flight; then the worker
        is let park with no wake pending (each decode wakes it, and none can come while the
        gate is held); then the fake and the clock change. So nothing acts at the new instant
        before a poll has decoded there: a timer check due where the poll's token reaches
        MAX_TOKEN_AGE_S meets the token that poll re-minted, as it does in production, where
        the poll runs every 20 s and a check falls due between polls. Without the barrier a
        wake left from the old instant could run that check first, find no token to borrow and
        defer once (a06_njt_refresh_budget.py's R2), at a moment set by real-time scheduling."""
        if say:
            print(f"   {fmt(offset)}  {say}")
        begun = len(self.checks)
        async with POLL_GATE:
            await wait_for(
                lambda: self.parked and not self.worker._wake.is_set() and not self.in_flight,
                "the worker to park",
            )
            if tu is not None:
                self.fake.tu = BODY[tu]
            if gtfs is not None:
                self.fake.gtfs = PUB[gtfs]
            if mode is not None:
                self.fake.mode = mode
            CLOCK.set(T0 + offset)
            asked = self.fake.counts["getTripUpdates"]
        # A WHOLE DECODE AT THE NEW INSTANT, the first poll after the gate opened.
        await wait_for(lambda: self.fake.counts["getTripUpdates"] >= asked + 1, "a decode")
        await self.settle()
        await self.read()
        return self.checks[begun:]

    async def read(self, *, quiet: bool = False) -> Reading:
        assert self.client is not None
        status = (await self.client.get("/api/status")).json()
        probe = await self.client.get("/healthz")
        archives = status.get("static_archives") or {}
        njt = archives.get("njt") or {}
        for name in static_generations.ARCHIVES:
            if archives[name]["refresh_failing"]:
                OTHER_ARMS.append((rel(CLOCK()), name, archives[name]["refresh_failing"]))
        result = cm._check_production_njt_schedule(
            status, monitor_fresh(self.fake), own=monitor_own(self.fake)
        )
        arms = static_refresh.refresh_failing_arms(
            self.worker.njt,
            static_refresh.njt_generation(self.app.state),
            now=CLOCK(),
            holds=njt_auth.TOKEN_CACHE.mint_hold_spans(),
        )
        reading = Reading(
            CLOCK(),
            njt,
            status.get("njt_feeds") or {},
            status.get("njt_evidence") or {},
            probe.status_code,
            tuple(probe.json().get("degraded", [])),
            cm.format_lines([result]).rstrip("\n"),
            result.status,
            arms,
            self.fake.counts["getGTFS"],
        )
        self.readings.append(reading)
        self._print_changes(reading, quiet=quiet)
        return reading

    def _print_check(self, c: Check) -> None:
        # An error or interlock count the previous check printed is not printed again.
        said = c.error if c.error and c.error != self._error_shown else None
        self._error_shown = c.error
        parts = [f"check {c.trigger} -> {c.outcome}" + (f" ({said})" if said else "")]
        parts.append(f"{c.posts} getGTFS POST" + ("" if c.posts == 1 else "s"))
        if c.runs_at_start:
            parts.append(f"open at its start: {runs_text(c.runs_at_start)}")
        if c.interlock is not None and c.interlock != self._interlock_shown:
            self._interlock_shown = c.interlock
            parts.append(f"interlock {counts_text(c.interlock)}")
        parts.append(f"next {rel(c.next_at)} {c.next_trigger}")
        print(f"   {rel(c.at)}  " + "; ".join(parts))

    def _print_changes(self, r: Reading, *, quiet: bool = False) -> None:
        """Print the checks that ran since the last read, then each surface whose line
        changed. `quiet` records the lines without printing them (the cold start's read,
        which world() prints as one line)."""
        new = self.checks[self._printed :]
        self._printed = len(self.checks)
        for c in new:
            self._print_check(c)
        if new:
            last = new[-1]
            read = (
                r.archive.get("last_check_trigger"),
                r.archive.get("last_checked_at"),
                r.archive.get("last_check"),
                r.archive.get("next_check_at"),
            )
            if read != (last.trigger, last.at, last.outcome, last.next_at):
                self.api_mismatches.append(f"{rel(last.at)}: worker {last}, /api/status {read}")
        generation = r.archive.get("generation") or {}
        content = generation.get("content")
        which = next((name for name, digest in CONTENT.items() if digest == content), None)
        lines = {
            "archive": (
                f"static_archives.njt: generation {which or (content or '')[:12]}, promoted_at "
                f"{rel(generation.get('promoted_at'))}; held_back_since "
                f"{rel(r.archive.get('held_back_since'))}; consecutive_failures "
                f"{r.archive.get('consecutive_failures')}"
            ),
            "feeds": f"njt_feeds: {feeds_text(r.feeds)}",
            "evidence": f"njt_evidence: {evidence_text(r.evidence)}",
            "healthz": f"/healthz {r.healthz}, degraded {list(r.degraded)}",
            "monitor": r.monitor,
        }
        for key, line in lines.items():
            # The monitor's line is printed when its verdict changes, not each time a count in
            # it does: the counts are on the njt_feeds line.
            seen = re.sub(r"\d+", "#", line) if key == "monitor" else line
            if self._shown.get(key) != seen:
                self._shown[key] = seen
                if not quiet:
                    print(f"   {rel(r.at)}  {line}")

    def reading(self, offset: float) -> Reading:
        """The read taken at T0 + `offset` (the last, where a step was read twice)."""
        return [r for r in self.readings if r.at == T0 + offset][-1]

    def checks_between(self, start: float, end: float) -> list[Check]:
        return [c for c in self.checks if T0 + start <= c.at < T0 + end]

    def code_readings(self, code: str) -> list[float]:
        return [r.at - T0 for r in self.readings if code in r.degraded]

    def posts(self) -> int:
        count = self.fake.counts["getGTFS"]
        print(
            f"   getGTFS POSTs this shape made: {count}, the cold start's 1 included; getToken "
            f"POSTs {self.fake.counts['getToken']}; checks {len(self.checks)}"
        )
        return count


@contextlib.asynccontextmanager
async def world(title: str, fake: FakeNjt, *, allowance: int = 4):
    """A fresh process: a new token cache on the script's clock, a new data directory and a
    cold start at T0 onto njt_gtfs with njt_tu.pb in step, through the real lifespan."""
    print()
    print(f"== {title}")
    fake.reset()
    CLOCK.set(T0)
    njt_auth.TOKEN_CACHE = njt_auth.TokenCache(
        clock=CLOCK, wall_clock=CLOCK, daily_allowance=allowance
    )
    folder = _TMP / f"world-{len(list(_TMP.glob('world-*')))}"
    folder.mkdir()
    njt_static.NJT_STATIC_ZIP = folder / "gtfs_njt.zip"
    static_shared.reset_archive_status()
    app = main.app
    async with main.lifespan(app):
        w = World(app, fake)
        # Q3's rungs exactly as written: the jitter's middle, set before the first check.
        w.worker.io.rand = lambda: 0.5
        w.instrument()
        await wait_for(
            lambda: w.worker.njt.last_check_trigger == static_refresh.COLD_START, "the cold start"
        )
        await wait_for(lambda: w.decodes >= 2, "the first decodes")
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://a06c"
        ) as client:
            w.client = client
            await w.settle()
            first = await w.read(quiet=True)
            feeds = first.feeds
            print(
                f"   {fmt(0)}  cold start onto njt_gtfs: getToken {fake.counts['getToken']}, "
                f"getGTFS {fake.counts['getGTFS']}; last_check {first.archive.get('last_check')} "
                f"({first.archive.get('last_check_trigger')}), next "
                f"{rel(first.archive.get('next_check_at'))}; "
                f"njt_feeds {feeds.get('number_mismatches')} of {feeds.get('checked')} refuted, "
                f"missed {feeds.get('missed')}, absent-stop trips "
                f"{feeds.get('absent_stop_trips')}; "
                f"runs open {runs_text(open_runs(first.evidence))}; /healthz {first.healthz} "
                f"{list(first.degraded)}; production:njt-schedule {first.monitor_status}"
            )
            yield w
            label = title.split(" ", 1)[0]
            check(
                f"{label} every check's trigger, instant, outcome and next check as /api/status "
                "static_archives.njt read them after it",
                not w.api_mismatches,
                "; ".join(w.api_mismatches),
            )


# ---------------------------------------------------------------------------
# The shapes
# ---------------------------------------------------------------------------


# THE INCIDENT'S INSTANT: five minutes after the first timer check read `unchanged`. Inside
# Q3's first rung of that check, so a check "at once" (+06:05:00) and one "at the next rung"
# (+06:10:00) are told apart: 3.2's at-once rule is for a run that starts after a check that
# promoted nothing.
E = 6 * H + 300


async def timer_unchanged(w: World, n: str) -> None:
    """The first timer check, the steady state every incident shape starts from: unchanged."""
    ran = await w.at(6 * H)
    check(
        f"({n}) steady state first: the timer check at +06:00:00 reads unchanged",
        [(c.trigger, c.outcome) for c in ran] == [("timer", "unchanged")],
        str([(c.trigger, c.outcome) for c in ran]),
    )


def opened_text(checks: list[Check]) -> str:
    return "; ".join(
        f"{c.trigger} at {rel(c.at)}, open {runs_text(c.runs_at_start)}" for c in checks
    )


async def shape_1(fake: FakeNjt) -> None:
    async with world(
        "(1) 2026-11-03's shape: the trains move to trip ids the held schedule lacks", fake
    ) as w:
        await timer_unchanged(w, "1")
        ran = await w.at(
            E,
            tu="N",
            gtfs="N",
            say="the feed moves to njt_tu.pb with every trip id given N; getGTFS serves "
            "njt_gtfs with the same ids",
        )
        await w.at(E + 600)
        await w.at(E + 1800)
        posts = w.posts()
        first = ran[0] if ran else None
        check(
            f"(1) the MISS run started a check at once: one check, trigger miss, at {fmt(E)}, "
            "the instant the feed moved, not at the first rung of the timer's check",
            len(ran) == 1
            and first.trigger == "miss"
            and first.at == T0 + E
            and first.runs_at_start == (("miss", T0 + E),),
            opened_text(ran),
        )
        after = w.reading(E)
        check(
            f"(1) the publication adopted: promoted, its generation N's, promoted_at {fmt(E)}; "
            f"/api/status reads last_check_trigger miss at {fmt(E)}",
            first is not None
            and first.outcome == "promoted"
            and after.archive["generation"]["content"] == CONTENT["N"]
            and after.archive["generation"]["promoted_at"] == T0 + E
            and (after.archive["last_check_trigger"], after.archive["last_checked_at"])
            == ("miss", T0 + E),
        )
        check(
            "(1) the mismatch rule saw nothing: the live decode joined 0 and checked 0 (missed "
            "86), and the behind run never opened",
            first is not None
            and first.interlock
            == {
                "trip_updates": 112,
                "live": {
                    "joined": 0,
                    "checked": 0,
                    "number_mismatches": 0,
                    "missed": 86,
                    "absent_stop_trips": 0,
                    "absent_stop_calls": 0,
                    "measured_pairs": 1130,
                    "fast_pairs": 8,
                    "stop_past": False,
                },
                "candidate": {
                    "joined": 86,
                    "checked": 86,
                    "number_mismatches": 0,
                    "missed": 0,
                    "absent_stop_trips": 0,
                    "absent_stop_calls": 0,
                    "measured_pairs": 1130,
                    "fast_pairs": 8,
                    "stop_past": False,
                },
            }
            and all(r.evidence.get("behind") is None for r in w.readings),
            counts_text(first.interlock if first else None),
        )
        last = w.readings[-1]
        check(
            "(1) after the adoption nothing is open and the next check is the timer's: no check "
            f"to {fmt(E + 1800)}, next_check_at {fmt(E + 6 * H)}, njt-schedule-behind never raised",
            len(w.checks) == 2
            and last.evidence.get("miss") is None
            and last.evidence.get("raised_by") == []
            and last.archive["next_check_at"] == T0 + E + 6 * H
            and not w.code_readings("njt-schedule-behind"),
        )
        check(
            "(1) getGTFS POSTs: 3 (the cold start, the timer, the MISS check)",
            posts == 3,
            str(posts),
        )


async def shape_2(fake: FakeNjt) -> None:
    async with world(
        "(2) 2026-11-22's shape: trip ids renumbered, most joined trains refuted", fake
    ) as w:
        await timer_unchanged(w, "2")
        ran = await w.at(
            E,
            tu="NOV22",
            gtfs="NOV22",
            say="the feed moves to njt_tu.pb renumbered (78 rotated onto other trains' ids, 8 "
            "onto ids njt_gtfs lacks); getGTFS serves the publication those ids are on",
        )
        await w.at(E + 600)
        posts = w.posts()
        first = ran[0] if ran else None
        check(
            f"(2) the behind run started a check at once: one check, trigger behind, at {fmt(E)}, "
            "a behind and a MISS run open at its start",
            len(ran) == 1
            and first.trigger == "behind"
            and first.at == T0 + E
            and first.runs_at_start == (("behind", T0 + E), ("miss", T0 + E)),
            opened_text(ran),
        )
        check(
            f"(2) the publication adopted at {fmt(E)}, judged by 78 of 78 refuted under the live "
            "decode and 0 of 86 under the candidate's",
            first is not None
            and first.outcome == "promoted"
            and first.interlock["live"]
            == {
                "joined": 78,
                "checked": 78,
                "number_mismatches": 78,
                "missed": 8,
                "absent_stop_trips": 0,
                "absent_stop_calls": 0,
                "measured_pairs": 1130,
                "fast_pairs": 8,
                "stop_past": False,
            }
            and first.interlock["candidate"]
            == {
                "joined": 86,
                "checked": 86,
                "number_mismatches": 0,
                "missed": 0,
                "absent_stop_trips": 0,
                "absent_stop_calls": 0,
                "measured_pairs": 1130,
                "fast_pairs": 8,
                "stop_past": False,
            }
            and w.readings[-1].archive["generation"]["content"] == CONTENT["NOV22"],
            counts_text(first.interlock if first else None),
        )
        check(
            "(2) after it no run open, no check, njt-schedule-behind never raised",
            len(w.checks) == 2
            and w.readings[-1].evidence.get("raised_by") == []
            and w.readings[-1].evidence.get("behind") is None
            and not w.code_readings("njt-schedule-behind"),
        )
        check("(2) getGTFS POSTs: 3", posts == 3, str(posts))


async def shape_3(fake: FakeNjt) -> None:
    async with world(
        "(3) Run 445's shape: the trains contradict a schedule getGTFS still serves", fake
    ) as w:
        await timer_unchanged(w, "3")
        e = E
        await w.at(
            e,
            tu="ROT",
            say="the feed moves to njt_tu.pb rotated (every train on another's id); getGTFS "
            "still serves njt_gtfs",
        )
        for rung in (600, 1800, 4200, 7800):
            await w.at(e + rung)
        await w.at(
            e + 9600,
            gtfs="ROT",
            say="the fake publishes the publication the trains are on, between two rungs",
        )
        promoted = await w.at(e + 11400)
        for after in (600, 1800, 4200):
            await w.at(e + 11400 + after)
        timer = await w.at(e + 11400 + 6 * H)
        posts = w.posts()
        rungs = w.checks_between(e, e + 11400)
        check(
            "(3) the rungs retried while the trains contradicted the schedule served: unchanged "
            f"at {fmt(e)} and 10, 20, 40 and 60 minutes after each, every one trigger behind",
            [(c.at - T0, c.trigger, c.outcome) for c in rungs]
            == [(e + d, "behind", "unchanged") for d in (0, 600, 1800, 4200, 7800)],
            str([(rel(c.at), c.trigger, c.outcome) for c in rungs]),
        )
        published = w.reading(e + 9600)
        check(
            f"(3) the publication taken at the next rung, {fmt(e + 11400)}, 60 minutes after the "
            "last, and not before: the monitor's line FAILs 'the refresh did not take' in between, "
            "saying this run vouches for its download",
            [(c.trigger, c.outcome) for c in promoted] == [("behind", "promoted")]
            and published.monitor_status == "FAIL"
            and "the refresh did not take" in published.monitor
            # The vouch clause too (the fifth review round on PR #165, F4, in ruling L's words,
            # Claude's fifth pass): a FAIL this run does not vouch for opens with the same
            # words, so without this the run's own witness read (monitor_own) could go
            # missing unseen.
            and "; this run vouches for its download (" in published.monitor
            and w.reading(e + 11400).archive["generation"]["promoted_at"] == T0 + e + 11400,
        )
        check(
            "(3) the rungs stopped when the evidence ended: no check at 10, 30 or 70 minutes "
            f"after the promotion, the timer's unchanged at {fmt(e + 11400 + 6 * H)}",
            w.checks_between(e + 11400 + 1, e + 11400 + 6 * H) == []
            and [(c.trigger, c.outcome) for c in timer] == [("timer", "unchanged")],
            str(
                [
                    (rel(c.at), c.trigger, c.outcome)
                    for c in w.checks_between(e + 11400 + 1, e + 11400 + 6 * H + 1)
                ]
            ),
        )
        raised = w.code_readings("njt-schedule-behind")
        check(
            f"(3) njt-schedule-behind raised by the behind run from {fmt(e + 600)} to the "
            "promotion, the monitor's line a WARN (NJ Transit's feed disagrees with its own "
            "schedule) while getGTFS served the old schedule",
            raised
            and raised[0] == e + 600
            and max(raised) < e + 11400
            and all(
                r.monitor_status == "WARN" and "disagrees with its own schedule" in r.monitor
                for r in w.readings
                if T0 + e + 600 <= r.at < T0 + e + 9600
            ),
            str([fmt(x) for x in raised]),
        )
        check(
            "(3) getGTFS POSTs: 9 (the cold start, 2 timers, 6 on the evidence)",
            posts == 9,
            str(posts),
        )


async def shape_4(fake: FakeNjt) -> None:
    async with world(
        "(4) 2026-11-22's shape again, its misses thinned under Q9's trigger", fake
    ) as w:
        await timer_unchanged(w, "4")
        e = E
        await w.at(
            e,
            tu="NOV22",
            say="the feed moves to 2026-11-22's renumbering; getGTFS still serves njt_gtfs",
        )
        await w.at(
            e + 300,
            tu="NOV22_THIN",
            say="the 8 missed trains leave the feed: 0 misses, the 78 still refuted",
        )
        for rung in (600, 1800, 4200):
            await w.at(e + rung)
        posts = w.posts()
        thinned = w.reading(e + 300)
        check(
            f"(4) the MISS run ended at {fmt(e + 300)} with the behind run still open",
            thinned.evidence.get("miss") is None
            and thinned.evidence.get("behind") is not None
            and thinned.feeds.get("missed") == 0,
            evidence_text(thinned.evidence),
        )
        rungs = w.checks_between(e, e + 4201)
        check(
            f"(4) the rungs continued while the behind run was open: checks at {fmt(e)}, then "
            f"{fmt(e + 600)}, {fmt(e + 1800)} and {fmt(e + 4200)}, each trigger behind, "
            "unchanged, the MISS run closed at the start of the last three",
            [(c.at - T0, c.trigger, c.outcome) for c in rungs]
            == [(e + d, "behind", "unchanged") for d in (0, 600, 1800, 4200)]
            and all(c.runs_at_start == (("behind", T0 + e),) for c in rungs[1:]),
            "; ".join(f"{rel(c.at)} {c.trigger}, open {runs_text(c.runs_at_start)}" for c in rungs),
        )
        check("(4) getGTFS POSTs: 6", posts == 6, str(posts))


async def toggling(
    w: World, n: str, trigger: str, high: str, low: str, raises_at: float | None
) -> None:
    """A run of decodes moving between a count past the witness's trigger and one under it,
    once a minute inside the first rung's ten minutes, then the first rung itself.
    `raises_at` is where njt-schedule-behind is due by this witness's own hold, or None where
    the count never meets the code's threshold."""
    e = E
    for minute in range(10):
        body = high if minute % 2 == 0 else low
        await w.at(e + 60 * minute, tu=body)
    rung = await w.at(e + 600, tu=high)
    posts = w.posts()
    window = w.checks_between(e, e + 600)
    check(
        f"({n}) one check in the ten minutes the count moved about the trigger: trigger "
        f"{trigger} at {fmt(e)}, its first crossing, one getGTFS POST",
        [(c.at - T0, c.trigger) for c in window] == [(e, trigger)]
        and sum(c.posts for c in window) == 1,
        str([(rel(c.at), c.trigger, c.outcome) for c in window]),
    )
    runs = [r.evidence.get(trigger) for r in w.readings if r.at >= T0 + e]
    check(
        f"({n}) one {trigger} run throughout, since {fmt(e)} at every read: a decode under the "
        "trigger neither ends it nor starts another",
        len(runs) == 11 and all(run is not None and run["since"] == T0 + e for run in runs),
        str([None if run is None else rel(run["since"]) for run in runs]),
    )
    check(
        f"({n}) the {trigger} run alone keeps the archive on Q3's rungs: the next check is the "
        f"first rung, {fmt(e + 600)}, trigger {trigger}",
        [(c.trigger, c.outcome) for c in rung] == [(trigger, "unchanged")],
        str([(c.trigger, c.outcome) for c in rung]),
    )
    check(f"({n}) getGTFS POSTs: 4", posts == 4, str(posts))
    raised = w.code_readings("njt-schedule-behind")
    if raises_at is None:
        check(
            f"({n}) njt-schedule-behind never raised: 3 misses never meet the code's 5",
            not raised,
            str([fmt(x) for x in raised]),
        )
    else:
        check(
            f"({n}) njt-schedule-behind raised at {fmt(raises_at)}, the {trigger} run held 600 s "
            f"through the decodes under the trigger, raised_by ['{trigger}'], and not before",
            raised == [raises_at] and w.reading(raises_at).evidence.get("raised_by") == [trigger],
            str([fmt(x) for x in raised]),
        )


async def shape_5(fake: FakeNjt) -> None:
    async with world("(5) Misses that are not ADDED moving between 2 and 3", fake) as w:
        await timer_unchanged(w, "5")
        print(
            f"   the feed alternates each minute from {fmt(E)}: 3 trains on ids njt_gtfs lacks, "
            "then 2"
        )
        await toggling(w, "5", "miss", "MISS3", "MISS2", None)
        seen = sorted({r.feeds.get("missed") for r in w.readings if r.at >= T0 + E})
        check("(5) the misses read moved between 2 and 3", seen == [2, 3], str(seen))


async def shape_6(fake: FakeNjt) -> None:
    async with world("(6) Trips at an absent stop id moving between 4 and 5", fake) as w:
        await timer_unchanged(w, "6")
        print(
            f"   the feed alternates each minute from {fmt(E)}: 5 trips taken from the stop "
            "stand-in (2026-11-03's stop ids, trip ids kept), then 4"
        )
        await toggling(w, "6", "stop", "STOP5", "STOP4", E + 600)
        seen = sorted({r.feeds.get("absent_stop_trips") for r in w.readings if r.at >= T0 + E})
        check(
            "(6) the trips at an absent stop id read moved between 4 and 5",
            seen == [4, 5],
            str(seen),
        )


async def shape_7(fake: FakeNjt) -> None:
    async with world("(7) Three successive candidates the gate refuses", fake) as w:
        results = []
        for hours, key in ((6, "ONLY0829"), (12, "ONLY0830"), (18, "ONLY0831")):
            results.append(
                await w.at(
                    hours * H,
                    gtfs=key,
                    say=f"getGTFS serves a calendar whose only day is {key[4:6]}/{key[6:]}, "
                    "before today",
                )
            )
        posts = w.posts()
        checks = [c for ran in results for c in ran]
        check(
            "(7) three timer checks at +06:00:00, +12:00:00 and +18:00:00, each refused by the "
            "always-gate's service-date guard, consecutive_failures 1, 2, 3",
            [(c.at - T0, c.trigger, c.outcome, c.failures) for c in checks]
            == [(h * H, "timer", "refused", n) for n, h in ((1, 6), (2, 12), (3, 18))]
            and all(
                (c.error or "").startswith("invalid archive: service ended 202608") for c in checks
            ),
            str([(rel(c.at), c.outcome, c.failures, c.error) for c in checks]),
        )
        by_step = {r.at - T0: r for r in w.readings}
        check(
            "(7) static-refresh-failing raised on the third refusal and not before, by the "
            "failures arm, and /healthz answered 200 at every read",
            "static-refresh-failing" not in by_step[6 * H].degraded
            and "static-refresh-failing" not in by_step[12 * H].degraded
            and "static-refresh-failing" in by_step[18 * H].degraded
            and by_step[18 * H].arms == ("failures",)
            and all(r.healthz == 200 for r in w.readings),
            f"arms at the third: {by_step[18 * H].arms}",
        )
        check(
            "(7) the live generation kept serving: njt_gtfs, promoted at the cold start",
            w.readings[-1].archive["generation"]["content"] == CONTENT["A"]
            and w.readings[-1].archive["generation"]["promoted_at"] == T0,
        )
        check(
            "(7) getGTFS POSTs: 4 (the cold start and one per refused candidate)",
            posts == 4,
            str(posts),
        )


async def shape_8(fake: FakeNjt) -> None:
    async with world("(8a) getGTFS refusing every token, outside a hold", fake) as w:
        await w.at(
            6 * H, mode="refuse_token", say="from here getGTFS refuses every token it is sent"
        )
        await w.at(12 * H, say="the trains poll's token reaches MAX_TOKEN_AGE_S: it mints another")
        await w.at(18 * H)
        await w.at(18 * H + 1)
        posts = w.posts()
        check(
            "(8a) deferred at +06:00:00 and again at +12:00:00 on the new token, one getGTFS POST "
            "each, consecutive_failures 0",
            [(c.at - T0, c.outcome, c.posts, c.failures) for c in w.checks]
            == [(6 * H, "deferred", 1, 0), (12 * H, "deferred", 1, 0)],
            str([(rel(c.at), c.outcome, c.posts) for c in w.checks]),
        )
        by_step = {r.at - T0: r for r in w.readings}
        check(
            "(8a) static-refresh-failing raised by the age arm one second past three timer "
            "periods (+18:00:01) and not at them (+18:00:00), /healthz 200",
            "static-refresh-failing" not in by_step[18 * H].degraded
            and "static-refresh-failing" in by_step[18 * H + 1].degraded
            and by_step[18 * H + 1].arms == ("age",)
            and all(r.healthz == 200 for r in w.readings),
            f"raised at {[fmt(x) for x in w.code_readings('static-refresh-failing')]}",
        )
        check("(8a) getGTFS POSTs: 3", posts == 3, str(posts))

    async with world(
        "(8b) getGTFS refusing every token, inside an allowance hold (an allowance of 1 a day)",
        fake,
        allowance=1,
    ) as w:
        await w.at(
            6 * H, mode="refuse_token", say="from here getGTFS refuses every token it is sent"
        )
        await w.at(
            12 * H,
            say="the token reaches MAX_TOKEN_AGE_S with the day's allowance spent: the "
            "allowance hold",
        )
        await w.at(
            15 * H + 120,
            say="past the next Eastern midnight and its 60 s margin: the hold has ended",
        )
        for offset in (18 * H, 18 * H + 1, 21 * H + 60, 21 * H + 61):
            await w.at(offset)
        posts = w.posts()
        spans = njt_auth.TOKEN_CACHE.mint_hold_spans()
        print(f"   the token cache's mint holds: {[(rel(a), rel(b)) for a, b in spans]}")
        check(
            "(8b) the allowance hold ran from +12:00:00 to +15:01:00 (the next Eastern midnight "
            "and its 60 s margin), named on /healthz as njt-mint-allowance",
            [(a - T0, b - T0) for a, b in spans] == [(12 * H, 15 * H + 60)]
            and "njt-mint-allowance" in {r.at - T0: r for r in w.readings}[12 * H].degraded,
            str([(rel(a), rel(b)) for a, b in spans]),
        )
        check(
            "(8b) deferred at +06:00:00, nothing posted during the hold, deferred again on the "
            "token minted after it",
            [(c.at - T0, c.outcome, c.posts) for c in w.checks]
            == [(6 * H, "deferred", 1), (15 * H + 120, "deferred", 1)],
            str([(rel(c.at), c.outcome, c.posts) for c in w.checks]),
        )
        by_step = {r.at - T0: r for r in w.readings}
        check(
            "(8b) nothing raised at +18:00:01, where (8a) raised the code: the hold's 3 h 1 min "
            "left out, the age arm reaches its band only at +21:01:01, and not at +21:01:00",
            "static-refresh-failing" not in by_step[18 * H + 1].degraded
            and by_step[18 * H + 1].arms == ()
            and "static-refresh-failing" not in by_step[21 * H + 60].degraded
            and "static-refresh-failing" in by_step[21 * H + 61].degraded
            and all(r.healthz == 200 for r in w.readings),
            f"raised at {[fmt(x) for x in w.code_readings('static-refresh-failing')]}",
        )
        check("(8b) getGTFS POSTs: 3", posts == 3, str(posts))


async def shape_9(fake: FakeNjt) -> None:
    async with world("(9) A usage-limit refusal while a behind run is open", fake) as w:
        await timer_unchanged(w, "9")
        e = E
        ran = await w.at(
            e,
            tu="NOV22_THIN",
            mode="usage_limit",
            say="the feed moves to 2026-11-22's renumbering (78 refuted, none missed); getGTFS "
            "answers the usage-limit refusal",
        )
        await w.at(e + 600)
        await w.at(e + 1800)
        await w.at(
            e + 2400, tu="NOV22", say="the 8 trains on ids njt_gtfs lacks return: a MISS run starts"
        )
        for offset in (4200, 7800, 11400, 15000, 18600):
            await w.at(e + offset)
        timer = await w.at(
            e + 6 * H,
            gtfs="NOV22",
            mode="serve",
            say="getGTFS serves again, the publication the trains are on",
        )
        posts = w.posts()
        first = ran[0] if ran else None
        check(
            "(9) the behind run's check at once failed on the usage limit, its next check the "
            f"timer's, {fmt(e + 6 * H)}",
            first is not None
            and (first.at - T0, first.trigger, first.outcome, first.error)
            == (e, "behind", "failed", njt_auth.GTFS_USAGE_LIMIT_MESSAGE)
            and (first.next_at, first.next_trigger) == (T0 + e + 6 * H, "timer"),
            f"{first.trigger} -> {first.outcome} ({first.error}), next {rel(first.next_at)} "
            f"{first.next_trigger}"
            if first
            else "no check",
        )
        opened = w.reading(e + 2400)
        check(
            f"(9) no rung before the timer: no check from {fmt(e)} to {fmt(e + 6 * H)} with the "
            f"behind run open throughout and a MISS run started at {fmt(e + 2400)}",
            w.checks_between(e + 1, e + 6 * H) == []
            and opened.evidence.get("miss") is not None
            and all(
                r.evidence.get("behind") is not None
                for r in w.readings
                if T0 + e <= r.at < T0 + e + 6 * H
            ),
            str([(rel(c.at), c.trigger) for c in w.checks_between(e + 1, e + 6 * H)]),
        )
        check(
            f"(9) the timer's check at {fmt(e + 6 * H)} adopted the publication",
            [(c.trigger, c.outcome) for c in timer] == [("timer", "promoted")],
            str([(c.trigger, c.outcome) for c in timer]),
        )
        raised = w.code_readings("njt-schedule-behind")
        check(
            f"(9) njt-schedule-behind raised from {fmt(e + 600)} while the behind run held, never "
            "static-refresh-failing",
            raised and raised[0] == e + 600 and not w.code_readings("static-refresh-failing"),
            str([fmt(x) for x in raised[:1]]),
        )
        check("(9) getGTFS POSTs: 4", posts == 4, str(posts))


async def shape_10(fake: FakeNjt) -> None:
    async with world("(10) The API first: a candidate the trains are not on yet", fake) as w:
        first_hold = 6 * H
        await w.at(
            first_hold,
            gtfs="E",
            say="getGTFS serves njt_gtfs with every trip id given E; the trains stay on njt_gtfs's",
        )
        record = w.worker.njt
        while (
            record.next_check_at is not None
            and record.next_check_at - T0 <= first_hold + 3 * PERIOD + H
        ):
            await w.at(record.next_check_at - T0)
        held = list(w.checks)
        move = held[-1].at - T0 + 1800
        moved = await w.at(move, tu="E", say="the feed moves to the candidate's ids")
        await w.at(move + 600)
        posts = w.posts()
        check(
            f"(10) held back at every one of {len(held)} checks from +06:00:00 to "
            f"{fmt(held[-1].at - T0)}, more than three timer periods, with "
            "'the trains are not on this publication yet'",
            all(
                c.outcome == "held_back" and c.error == static_refresh.TRAINS_NOT_ON_IT
                for c in held
            )
            and held[0].at - T0 == first_hold
            and held[-1].at - T0 - first_hold > 3 * PERIOD
            and held[0].interlock["live"]
            == {
                "joined": 86,
                "checked": 86,
                "number_mismatches": 0,
                "missed": 0,
                "absent_stop_trips": 0,
                "absent_stop_calls": 0,
                "measured_pairs": 1130,
                "fast_pairs": 8,
                "stop_past": False,
            }
            and held[0].interlock["candidate"]
            == {
                "joined": 0,
                "checked": 0,
                "number_mismatches": 0,
                "missed": 86,
                "absent_stop_trips": 0,
                "absent_stop_calls": 0,
                "measured_pairs": 1130,
                "fast_pairs": 8,
                "stop_past": False,
            },
            counts_text(held[0].interlock),
        )
        during = [r for r in w.readings if T0 + first_hold <= r.at <= held[-1].at]
        check(
            "(10) one held_back_since, +06:00:00, at every read until the promotion; "
            "consecutive_failures 0; no static-refresh-failing at any read",
            {r.archive.get("held_back_since") for r in during} == {T0 + first_hold}
            and all(r.archive.get("consecutive_failures") == 0 for r in during)
            and not w.code_readings("static-refresh-failing")
            and all(r.healthz == 200 for r in w.readings),
        )
        check(
            f"(10) the promotion once the feed moved, at {fmt(move)}: its MISS run's check at once",
            [(c.at - T0, c.trigger, c.outcome) for c in moved] == [(move, "miss", "promoted")]
            and w.readings[-1].archive["generation"]["content"] == CONTENT["E"]
            and w.readings[-1].archive["held_back_since"] is None,
            str([(rel(c.at), c.trigger, c.outcome) for c in moved]),
        )
        check(
            f"(10) getGTFS POSTs: {len(held) + 2} (the cold start, {len(held)} holds, the "
            "promotion)",
            posts == len(held) + 2,
            str(posts),
        )


async def shape_11(fake: FakeNjt) -> None:
    async with world("(11) Steady state: njt_tu.pb and njt_gtfs unchanged", fake) as w:
        for hour in range(1, 14):
            await w.at(hour * H)
        posts = w.posts()
        check(
            "(11) nothing triggers: the only checks are the timer's, at +06:00:00 and +12:00:00, "
            "each unchanged",
            [(c.at - T0, c.trigger, c.outcome) for c in w.checks]
            == [(6 * H, "timer", "unchanged"), (12 * H, "timer", "unchanged")],
            str([(rel(c.at), c.trigger, c.outcome) for c in w.checks]),
        )
        check(
            "(11) no run opened at any read; njt_feeds 90 running, 4 ADDED, 0 missed, 0 trips at "
            "an absent stop id, 8 of 1130 pairs fast",
            all(
                open_runs(r.evidence) == () and r.evidence.get("raised_by") == []
                for r in w.readings
            )
            and all(
                (
                    r.feeds.get("running"),
                    r.feeds.get("added"),
                    r.feeds.get("missed"),
                    r.feeds.get("absent_stop_trips"),
                    r.feeds.get("fast_pairs"),
                    r.feeds.get("measured_pairs"),
                )
                == (90, 4, 0, 0, 8, 1130)
                for r in w.readings
            ),
        )
        check(
            "(11) no NJ Transit code at any read, every monitor line PASS",
            not w.code_readings("njt-schedule-behind")
            and not w.code_readings("static-refresh-failing")
            and all(r.monitor_status == "PASS" for r in w.readings),
        )
        check("(11) getGTFS POSTs: 3", posts == 3, str(posts))


def premises() -> None:
    """Each body under the publication it is decoded against, by the decoder and the witness:
    what each shape assumes, so a fixture that moved fails here and not as a shape's riddle."""
    print()
    print("== The bodies, as the decoder and the witness read them (each shape's premise)")
    rows = [
        ("TU", "A", (86, 86, 0, 90, 4, 0, 0)),
        ("N", "A", (0, 0, 0, 90, 4, 86, 0)),
        ("N", "N", (86, 86, 0, 90, 4, 0, 0)),
        ("NOV22", "A", (78, 78, 78, 90, 4, 8, 0)),
        ("NOV22", "NOV22", (86, 86, 0, 90, 4, 0, 0)),
        ("NOV22_THIN", "A", (78, 78, 78, 82, 4, 0, 0)),
        ("ROT", "A", (86, 86, 86, 90, 4, 0, 0)),
        ("ROT", "ROT", (86, 86, 0, 90, 4, 0, 0)),
        ("MISS3", "A", (83, 83, 0, 90, 4, 3, 0)),
        ("MISS2", "A", (84, 84, 0, 90, 4, 2, 0)),
        ("STOP5", "A", (86, 86, 0, 90, 4, 0, 5)),
        ("STOP4", "A", (86, 86, 0, 90, 4, 0, 4)),
        ("E", "A", (0, 0, 0, 90, 4, 86, 0)),
        ("TU", "E", (0, 0, 0, 90, 4, 86, 0)),
    ]
    for body, publication, expected in rows:
        got = measured(body, publication)
        key = (
            got["joined"],
            got["checked"],
            got["number_mismatches"],
            got["running"],
            got["added"],
            got["missed"],
            got["absent_stop_trips"],
        )
        check(
            f"premise: {body} under {publication}: joined/checked/mismatches "
            f"{key[0]}/{key[1]}/{key[2]}, running {key[3]}, added {key[4]}, missed {key[5]}, "
            f"absent-stop trips {key[6]}, fast {got['fast_pairs']} of {got['measured_pairs']}",
            key == expected,
            "" if key == expected else f"expected {expected}",
        )


SHAPES = (
    shape_1,
    shape_2,
    shape_3,
    shape_4,
    shape_5,
    shape_6,
    shape_7,
    shape_8,
    shape_9,
    shape_10,
    shape_11,
)


async def amain() -> None:
    fake = FakeNjt()
    server = await asyncio.start_server(fake.handle, "127.0.0.1", 0)
    fake.port = server.sockets[0].getsockname()[1]
    saved = install_stubs()
    for module, name, value in (
        (njt_auth, "NJT_TOKEN_URL", fake.url("getToken")),
        (njt_static, "NJT_STATIC_URL", fake.url("getGTFS")),
        (njt_feed, "NJT_TU_URL", fake.url("getTripUpdates")),
    ):
        saved.append((module, name, getattr(module, name)))
        setattr(module, name, value)
    saved.append((njt_auth, "TOKEN_CACHE", njt_auth.TOKEN_CACHE))
    saved.append((njt_static, "NJT_STATIC_ZIP", njt_static.NJT_STATIC_ZIP))
    real_time = time.time
    time.time = CLOCK
    try:
        for shape in SHAPES:
            await shape(fake)
    finally:
        time.time = real_time
        server.close()
        await server.wait_closed()
        undo(saved)


def others_were_checked() -> None:
    """The world's premise since Release 2, Step 4b: the other five archives were checked beside
    NJ Transit's in every world, so a static-refresh-failing read above is NJ Transit's own."""
    print()
    print("== The other five archives, checked by the same worker in every world above")
    counted = Counter(archive for archive, _, _ in OTHER_CHECKS)
    ended = {(trigger, outcome) for _, trigger, outcome in OTHER_CHECKS}
    check(
        "every check of the other five was the timer's and ended unchanged on a 304, and no "
        f"read found one of them failing: {', '.join(f'{k} {n}' for k, n in counted.items())} "
        "(the subway's twelve more are its first check in each world, due at once because its "
        "canned archive is read off the cache path)",
        counted
        == {"subway": 73, "railroad_LIRR": 61, "railroad_MNR": 61, "path": 61, "ferry": 61}
        and ended == {("timer", "unchanged")}
        and not OTHER_ARMS,
        f"{dict(counted)}, {sorted(map(str, ended))}, arms {OTHER_ARMS[:5]}",
    )


def main_script() -> int:
    root = logging.getLogger()
    for existing in list(root.handlers):
        root.removeHandler(existing)
    root.addHandler(_Collector())
    root.setLevel(logging.INFO)
    print("A06 NJ Transit evidence: the refresh's triggers in a running process, over 127.0.0.1")
    print(f"python {sys.version.split()[0]}, data dir {_TMP}, timer period {PERIOD:.0f} s")
    print(
        f"T0 = the cold start, {datetime.fromtimestamp(T0, NYC_TZ).isoformat()}; instants are "
        "offsets from it"
    )
    premises()
    asyncio.run(amain())
    others_were_checked()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed:")
        for item in FAILURES:
            print(f"  - {item}")
        print("DISPOSITION: NOT AS RECORDED, see the failed checks above")
        return 1
    print(
        f"DISPOSITION: FIXED ({BRANCH})  In the real app over a fake NJ Transit, the evidence "
        "starts a check at once and Q3's rungs follow it: on 2026-11-03's shape the MISS run "
        "checked at the decode that opened it and adopted the publication the trains were on, "
        "the live decode having joined and checked 0; on 2026-11-22's the behind run did the "
        "same; on run 445's the rungs read unchanged at 10, 20, 40 and 60 minutes, took the "
        "publication at the rung after the fake published it and stopped with the evidence; "
        "with the misses thinned to 0 the rungs went on while the trains stayed refuted; counts "
        "moving about Q9's 3 and Q8's 5 made one check each; three refused candidates raised "
        "static-refresh-failing on the third with /healthz 200; a getGTFS refusing every token "
        "raised it at three timer periods plus one second outside a hold and 3 h 1 min later "
        "inside an allowance hold; a usage-limit refusal took no rung before its timer; a "
        "candidate the trains were not on was held back for more than three timer periods with "
        "one held_back_since and no code, then promoted when the feed moved; and steady state "
        "triggered nothing."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main_script())
