#!/usr/bin/env python3
"""A02b (Medium), "Related medium-priority NJT variant" of A02: the repair, pinned.

THE ID. The auditor gave this paragraph no ID of its own. It sits inside A02 ("Subway
archive validation can replace good data with a persistent failure", High) under the
heading "Related medium-priority NJT variant.", and "A02b" is THIS REPOSITORY'S label
for it, not the auditor's. The priority (Medium) is the auditor's word, from that
heading.

THE AUDIT'S CLAIM (the 2026-10-12 report, "Prioritized findings", A02, the paragraph
headed "Related medium-priority NJT variant.", verbatim):

    "An optional shapes.txt member with damaged DEFLATE data passes NJT publication
     validation, then raises an uncaught zlib.error during parsing. Three local
     attempts failed with zero repair downloads. Honor the promised optional-geometry
     degradation for decompression errors, or reject the publication coherently
     before promotion."

    Code evidence cited for it: backend/njt_static.py:608 (validate_njt_publication)
    and backend/njt_static.py:856 (the shapes.txt parse in _parse_shapes_member).
    The article's other three links (backend/static_data.py:142, :232, :438) belong to
    A02's subway case and are not exercised here.

FIXED ON claude/a02-publication-validation, by the first of the two repairs the audit
offers ("Honor the promised optional-geometry degradation for decompression errors"),
which is the 15c decision this module was built to: shapes.txt stays optional and stays
out of the publication gate, and an unreadable one degrades to no route lines, loudly.
zlib.error joins the except tuple around the shapes parse, so the damaged member costs
the lines and nothing else; it joins the residual arm's tuple too, so a cached archive
whose REQUIRED member has damaged DEFLATE data is discarded and re-fetched instead of
failing every attempt. The two comments that said the publication gate runs the shapes
parse now say what it opens.

BEFORE (this script's record at d5f6d70): the damaged publication passed
validate_njt_publication (which never opens shapes.txt) and was promoted as a clean
success (failed_downloads 0); each of the audit's 3 warmup attempts raised zlib.error out
of load_njt_static with 0 repair downloads, and so did all 30 attempts sampled across
the cache's 30-day life; NJ Transit was 'failed' with 0 of 164 stations served. The
CRC-caught control (BadZipFile) degraded as promised, to 164 stations and 0 lines.

AFTER, asserted: the same publication passes the gate and is promoted on a cold start,
and the warmup reaches ready on attempt 1 with 1 download, 164 of 164 stations and 0
route lines. SINCE claude/static-rule-siblings (D3) THE TWO-MODE RULE REFINES 15c: a
second gate, validate_njt_geometry, asks whether shapes.txt draws a line, and its
verdict depends on the cache: the cache's own verdict against that same gate, asked at
the cached check (the operator's ruling of 2026-10-16). With no cache whose lines draw
(this cold start) the publication is promoted as before and /api/status names
shapes.txt in the archive's degraded_members, so the lost lines are reported rather
than silent; over a cache that draws, the same publication is refused and the lines
riders have keep drawing; over a cache already without lines it is promoted, nothing
being lost (section 6); and a start over the degraded archive names shapes.txt too,
with no download (section 5). WHAT REMAINED ENDS SINCE RELEASE 2, STEP 4b: the lines
stayed gone for the cache's life, because the age policy, not the parse, decided when
the archive was fetched again (a start 29 days later downloaded nothing and drew no
lines; one 30 days and an hour later re-fetched and the lines returned). Now a start
over that cache serves it without lines at either age, and the refresh's first check,
due at once, brings the healthy copy and the lines (section 5). A CACHE
WHOSE REQUIRED stop_times.txt CARRIES THE SAME DAMAGE: since claude/static-rule-siblings
(D2) the cached check runs the publication gate, which parses that member, so such a
cache is refused at the check, named by member, and attempt 1 downloads and reaches
ready (section 7). On claude/a02-publication-validation the check was the light
validator, which never opened the member: the cache was called usable, the residual arm
discarded it on attempt 1, and attempt 2 downloaded. The arm itself is pinned since then
by the unit tests (backend/tests/test_njt_static.py), on a cache that rots after its
check, the one way a load can still meet bytes its check did not see.

SINCE RELEASE 2, STEP 1 (docs/design/static-refresh.md section 6.1), where this script
reads changed and what it asserts did not. NJ Transit's tables are ONE generation,
app.state.static["njt"] (njt_static.NjtGeneration), assigned by static_refresh.assign_njt;
the njt_static group state is derived from it ("ready" exactly when one is held); and
load_njt_static returns that generation, or None on a failure, where it returned the
parse dict ({} on a failure). So each drive starts with no generation held, the wrapper
counts the stations and route lines of the generation the load returned, and the
checks that name an archive also compare the generation readers hold with it, by its
identity's sha256. /api/status's static_archives.njt last_promoted_at is REDEFINED: the
instant the held generation was assigned (its promoted_at), null only when none is held.
So the checks that read it as "a download was promoted in this process" read
static_shared.archive_status()["njt"]["last_promoted_at"] instead, which is still the
rename instant of this process's last download and None with none, and they assert
/api/status's field at its new meaning beside it (BEFORE: null; AFTER: the held
generation's promoted_at).

AMENDED ON claude/release2-step4b-refresh (Release 2, Step 4b; "Open at the build", item
65), and the finding stays FIXED. The 30-day rule (MAX_AGE_DAYS and the age test) left
njt_static: a start serves a usable cache whatever its age and sends NJ Transit nothing,
and the archive's first check, the refresh worker's, is due at once, on the token the
trains poll is being served, so after that poll's first decode. So a start past the old
window no longer downloads, and the drives that used one to put a publication in front of
a cache put it there as the app now does, or ask for what they measure by name:
  * Section 5's third check said the restart 30 days and an hour on re-fetches. It says
    now that the restart serves the cache with no download and the refresh's first check
    brings the healthy copy, read off /api/status and /api/njt-routes. Its first check's
    reason for the 29-day start is a usable cache's, where it was the age policy's.
  * Section 6's two checks are about the staged download's two modes, and keep their words
    and their numbers. No load makes that download over a usable cache now, so it is asked
    for by name (njt_static._download_zip) with the verdict the loader handed it, the
    cache's own against the geometry gate, and the warmup then starts over what it left.
  * Three checks are new, on what the refresh does over the generation held: the DAMAGED
    copy of the publication serving reads unchanged, a damaged NEXT publication is refused
    by member over lines that draw, and one is promoted, still named, over a generation
    without them.

WHAT IS PRODUCTION CODE HERE (unmodified, called as the app calls it):
  * warmups._warm_njt_static: the real retry loop, its `except Exception` arm,
    _fail_and_wait, _retry_delay (main.STATIC_RETRY_SCHEDULE_S), the one assignment
    (static_refresh.assign_njt) and the group status it publishes.
  * njt_static.load_njt_static: the cached-archive validity test, _download_zip,
    build_njt_generation (the parse and the six builders, in a worker thread) and the
    residual arm under the build.
  * The staged publication path: njt_static._download_zip ->
    static_shared.staged_fetch -> njt_static._download_via_token (real) ->
    static_shared.validate_archive -> njt_static.validate_njt_publication, then
    njt_static.validate_njt_geometry in the mode the loader's verdict on the cache
    sets -> promote or refuse, with static_shared's real per-archive record.
  * njt_static._parse_open and its shapes.txt parse, reached through the load.
  * static_refresh.RefreshWorker, handed the generation by the warmup: its own loop (run)
    making the check due, static_refresh.check_njt over njt_static.fetch_borrowed, the
    refresh's gates (njt_static.refresh_gates), the builder, the interlock and the one
    assignment (sections 5 and 6); and the trains poll whose decode it waits for,
    pollers._refresh_njt, once.
  * The served surfaces, through the real ASGI app (httpx.ASGITransport, no
    lifespan): GET /api/njt-stops, GET /api/njt-routes and GET /api/status (its
    njt_static group state and its static_archives.njt record), all three reading the
    generation held; beside them static_shared.archive_status()["njt"], the download
    record /api/status's entry is built on, and the generation itself.

WHAT IS INJECTED (and nothing else):
  1. DATA_DIR points at a fresh temp directory before any backend import, so the NJT
     cache path is a temp path and data/ is never read or written. And the record is
     taken at the shipped retry schedule or not at all: after the backend import,
     STATIC_RETRY_S and STATIC_RETRY_SCHEDULE_S, as env_seams parses them from the
     environment and from the .env its load_dotenv reads, are compared with env_seams'
     own registry defaults, and an override stops the run with a message naming the
     variable (exit 1, no DISPOSITION line) instead of a red that blames the finding.
  2. njt_auth.njt_post, the ONE call _download_via_token makes, and
     njt_auth.njt_post_borrowed, the one njt_static.fetch_borrowed makes, are replaced by
     a fake RailData static endpoint that returns the publication staged for the phase,
     counts every request (a request here IS a download attempt), and hard-fails on
     any URL naming njtransit or raildata. The trains poll's own njt_post gets the
     committed capture backend/tests/fixtures/njt_tu.pb, whose trains are in step with
     the fixture, and leaves a made-up token to borrow, as the real one leaves the token
     it was served; before it there is none. njt_auth._httpx_post, the transport
     beneath every mint, is replaced by one that hard-fails if it is ever called, so
     no mint can be attempted at all (and none is: the count is checked). That is a
     private seam; if it ever moved, its count would read 0 vacuously, and the
     socket block (every connect and DNS lookup raises, and that count is checked
     too) is the guard that would still hold.
  3. njt_auth.is_configured is replaced by `lambda env=None: True`, as f09 does, so
     the warmup and the loader do not take their not-configured short circuit. NO
     credential is set, read or invented: the containment below blanks both, and with
     njt_post faked nothing would read them anyway.
  4. njt_static.load_njt_static, AS THE WARMUP RESOLVES IT, is the real function with
     its documented `now` argument fixed at 2026-10-12 12:00 New York (the audit's
     date, inside the committed fixture's service span 20260818..20270501). Without
     that, the service-date guard reads the wall clock and this script would turn red
     on 2027-05-02 for a reason unrelated to the finding. The wrapper also records,
     per attempt, what the real function returned or raised and how many downloads
     the fake saw during it. That is how "attempt" is counted.
  5. Time, for the duration of each warmup drive only. asyncio.sleep records the
     delay the warmup asked for and returns at once (the f05 technique), and THE SAME
     DELAY MOVES THE CLOCK THE CODE READS: time.time, time.monotonic, time.perf_counter
     and their _ns forms return real time plus an offset that only the drive moves
     (patched on the time module, which is how every backend module reads them, and
     also wherever a backend module holds one of those functions bound at module
     level, found by identity, not by name). So attempt 2 runs 14.72 s and attempt 3
     46.45 s after attempt 1, as in production, and a repair keyed on elapsed time
     sees that time pass wherever it lives. (A drive that returned from sleep without
     moving time measured a tight loop: a 10 s "re-download after a failed parse"
     grace escaped it.) Moving asyncio's clock is safe here because no timer is
     pending across the retry sleep: the warmup's attempt deadline is entered and
     left inside each attempt. random is seeded, so the +-10% jitter is reproducible.
     Since Release 2, Step 4b the wall clock starts each drive at item 4's instant, not
     at the real one, because a refresh judges the schedule's service dates on it; a
     cache a drive starts over is dated that instant, so its age is the drive's offset;
     and the surfaces are read before the clock is put back.
     Not moved: datetime.now(), and a clock captured in a default argument or a
     closure; nothing on this path reads time that way at 1e3e73d.
     THE HORIZON. The audit's three attempts run at the warmup's own cadence. The
     drive then keeps the same warmup task running and samples the rest of the cached
     archive's life: each later attempt is taken at the next of these clock offsets
     from the first download (or the warmup's own delay, if that is later): one per
     day from 1 to 29 days, then 30 days less an hour, then 30 days plus an hour. The
     retries in between are not run, so 34 attempts stand for about 8,600, and the one
     repair this horizon cannot see is one that waits for more than 33 consecutive
     failures rather than for time. 30 days is the freshness window load_njt_static
     applied from 1e3e73d until Release 2, Step 4b; it is written here as a number, the
     record, not read from the code by name, so renaming the constant could not turn this
     script red and changing the window was a change of the record.
  6. The publications. Each is the committed fixture backend/tests/fixtures/
     njt_gtfs/ (seven members) zipped with ZIP_DEFLATED, byte for byte, except:
       DAMAGED (the finding): ONE byte of shapes.txt's DEFLATE stream, its first
         block header, rewritten so the block type bits read 11, which RFC 1951
         reserves as an error. Inflate itself rejects the stream ("invalid block
         type"). The stored CRC-32 and both sizes are untouched, so this is damage
         INSIDE the deflate data, not a CRC mismatch, and the script proves the read
         raises zlib.error and not zipfile.BadZipFile before it uses the archive.
       CRC-CAUGHT (the control): one byte of the same stream flipped at its
         midpoint (or the first position after it where the outcome holds), which
         inflate decodes to wrong bytes without complaint, so the member's CRC check
         raises zipfile.BadZipFile at the end of the read. Most single-byte flips
         land here (15,793 of the 15,830 positions in the second half of this
         stream when measured once while writing this script; only 36 raised
         zlib.error), which is why the finding's damage has to be chosen rather
         than flipped at random. The control shows the degradation the loader
         promises for an unreadable shapes.txt does fire for that exception type.
       GOOD (the baseline): no damage.
       DAMAGED_NEXT (Release 2, Step 4b): another publication, one station renamed in
         stops.txt, with DAMAGED's damage in its shapes.txt. DAMAGED records the same
         members, CRCs and sizes as GOOD, so the refresh reads it as the publication
         GOOD is; this one it cannot.
     Position is immaterial to the mechanism: whatever inflate rejects surfaces as
     zlib.error wherever it sits in the stream, and the first block header is the one
     position where every inflate implementation must reject it.

THE PROMISE THE FINDING HOLDS THE CODE TO is in the docstring of the shapes.txt parse
(the ledger row quotes it with its line; this script does not read it): an unreadable
shapes.txt "degrades to no lines, loudly, and the rest of the load carries on."

WHAT "UNCAUGHT" MEANT, measured when this was a record of the defect: neither the
shapes.txt parse's degradation arm nor load_njt_static's residual arm handled
zlib.error, so it left load_njt_static as an exception; the warmup's generic `except
Exception` caught it and retried the same cached bytes, fresh by mtime, for 30 days.
Now the drive of the damaged publication ends at ready on attempt 1, and the 30-day
window is measured by process starts instead (section 5): a start inside it and a start
past it both read the same degraded archive without a download, which is the witness
that no age test is left in the loader.

HERMETIC: _hermetic.contain() before the first backend import and _hermetic.verify()
after; every socket connect and DNS lookup raises (the count is printed and must be
zero); no credential, no mint, no network, no NJ Transit host. Deterministic: the
service-date clock is fixed (item 4), the jitter is seeded, the moved clock is real
time plus offsets the drive sets, and no wall-clock instant reaches a printed number
or a check's value: the checks that read a promotion instant ask only whether there is
one, or whether two are the same instant. Runs in a few seconds.

RUN IT (from the repository root):

    backend/.venv/bin/python docs/reviews/audit-2026-10-12/a02b_njt_shapes_zlib_error.py

Exits 0 while the repair holds, 1 with every check that moved named.

RECORDED DISPOSITION: FIXED (claude/a02-publication-validation). The BEFORE paragraph
above is the record this script used to pin; each check below prints the BEFORE beside
what it measures.
"""

from __future__ import annotations

import asyncio
import atexit
import hashlib
import io
import logging
import os
import random
import shutil
import socket
import struct
import sys
import tempfile
import time
import unittest.mock
import zipfile
import zlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
FIXTURE_DIR = BACKEND / "tests" / "fixtures" / "njt_gtfs"

# The cache root is read once, at import, through env_seams, so it is set first.
_TMP = Path(tempfile.mkdtemp(prefix="a02b-audit-2026-10-12-"))
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)  # a crash leaves nothing behind either
os.environ["DATA_DIR"] = str(_TMP / "data")

# CONTAINMENT, BEFORE THE FIRST BACKEND IMPORT (see docs/reviews/audit-2026-09-05/
# _hermetic.py for the leak this closes). No credentials are kept: this script never
# needs to look configured to njt_auth, only to the two is_configured() callers, and
# item 3 of the docstring handles those without a credential.
sys.path.insert(0, str(REPO / "docs" / "reviews" / "audit-2026-09-05"))
import _hermetic  # noqa: E402

_hermetic.contain()


# Nothing here may open a socket. Installed before the backend imports so an import
# that dialled out would be caught too.
class _NetworkAttempted(RuntimeError):
    pass


_DIALS: list[str] = []


def _blocked(*args, **kwargs):
    _DIALS.append(repr(args[:2]))
    raise _NetworkAttempted("this reproduction is hermetic; no outbound connection is allowed")


socket.socket.connect = _blocked  # type: ignore[method-assign]
socket.socket.connect_ex = _blocked  # type: ignore[method-assign]
socket.create_connection = _blocked  # type: ignore[assignment]
socket.getaddrinfo = _blocked  # type: ignore[assignment]

sys.path.insert(0, str(BACKEND))

# main before warmups: warmups imports main, and main imports names back out of
# warmups, so importing warmups first hits the half-built module (f09's note).
import main  # noqa: E402
import pollers  # noqa: E402
import warmups  # noqa: E402

import env_seams  # noqa: E402
import httpx  # noqa: E402
import njt_auth  # noqa: E402
import njt_static  # noqa: E402
import static_refresh  # noqa: E402
import static_shared  # noqa: E402
from feeds import njt as njt_feed  # noqa: E402

_hermetic.verify()


# The record is measured at the shipped retry schedule. The three attempts and their
# times (14.72 s, 46.45 s) are the warmup's own backoff, which these two env seams
# set, and env_seams' load_dotenv fills them from a developer's .env, where an
# override would change what this script measures and blame the finding for it. So
# each is compared with env_seams' own registry default, through env_seams' own parser
# (the value the backend read at import, wherever it keeps it), and a difference stops
# the run naming the variable instead.
TIMING_SEAMS = ("STATIC_RETRY_S", "STATIC_RETRY_SCHEDULE_S")


def timing_overrides() -> list[str]:
    found = []
    for name in TIMING_SEAMS:
        if name not in env_seams.DEFAULTS or os.environ.get(name) is None:
            continue
        default = env_seams.DEFAULTS[name]
        parse = env_seams.seconds_tuple if isinstance(default, tuple) else env_seams.seconds
        if parse(name, default) != default:
            found.append(f"{name}={os.environ[name]!r} (shipped default {default!r})")
    return found


_OVERRIDDEN = timing_overrides()
if _OVERRIDDEN:
    raise SystemExit(
        "A02b NOT RUN: this record is measured at the shipped retry schedule, and the "
        f"environment (or a .env file, which env_seams loads) overrides "
        f"{'; '.join(_OVERRIDDEN)}. The attempts and the times it prints are walked off "
        "that schedule, so a run under the override says nothing about the finding. "
        "Unset it and run again."
    )

NY = ZoneInfo("America/New_York")
# The audit's date, noon in New York. Inside the committed fixture's service span,
# which the GOOD baseline proves by passing the real service-date guard at it.
FIXED_NOW = datetime(2026, 10, 12, 12, 0, tzinfo=NY).timestamp()
ATTEMPTS_TO_DRIVE = 3  # the audit's "three local attempts"

# The rest of the cached archive's life, as the drive samples it after those three
# (docstring item 5). FRESH_DAYS is the record, measured at 1e3e73d: the age at
# which load_njt_static stopped treating a valid cache as fresh, until Release 2, Step 4b.
DAY = 86400.0
FRESH_DAYS = 30
IN_WINDOW_AT = [d * DAY for d in range(1, FRESH_DAYS)] + [FRESH_DAYS * DAY - 3600]
AGED_OUT_AT = FRESH_DAYS * DAY + 3600
LATER_AT = IN_WINDOW_AT + [AGED_OUT_AT]

APP = main.app
CACHE = njt_static.NJT_STATIC_ZIP


class VirtualClock:
    """Real time plus an offset that only a warmup drive moves (docstring item 5), the wall
    clock from FIXED_NOW at each install.

    Installed on the time module for the duration of a drive, and on any backend
    module attribute that IS one of the real clock functions (a `from time import
    monotonic` binding), found by identity so no module or name is pinned here."""

    REAL = {
        name: getattr(time, name)
        for name in (
            "time", "time_ns", "monotonic", "monotonic_ns", "perf_counter", "perf_counter_ns"
        )
    }

    def __init__(self) -> None:
        self.offset = 0.0
        self.base = 0.0  # FIXED_NOW less the real wall clock, as the drive began

    def _fake(self, name: str):
        real, wall = self.REAL[name], name in ("time", "time_ns")
        if name.endswith("_ns"):
            return lambda: real() + int(
                (self.offset + (self.base if wall else 0.0)) * 1_000_000_000
            )
        return lambda: real() + self.offset + (self.base if wall else 0.0)

    def install(self) -> list[tuple[object, str, object]]:
        self.base = FIXED_NOW - self.REAL["time"]()
        fakes = {name: self._fake(name) for name in self.REAL}
        by_id = {id(real): fakes[name] for name, real in self.REAL.items()}
        undo: list[tuple[object, str, object]] = []
        for name, fake in fakes.items():
            undo.append((time, name, getattr(time, name)))
            setattr(time, name, fake)
        for module in list(sys.modules.values()):
            origin = Path(getattr(module, "__file__", None) or "/")
            if origin.parent != BACKEND:
                continue
            for attr, value in list(vars(module).items()):
                fake = by_id.get(id(value))  # REAL keeps the originals alive, so ids are unique
                if fake is not None:
                    undo.append((module, attr, value))
                    setattr(module, attr, fake)
        return undo

    @staticmethod
    def uninstall(undo: list[tuple[object, str, object]]) -> None:
        for owner, attr, value in reversed(undo):
            setattr(owner, attr, value)


CLOCK = VirtualClock()


def fmt_offset(seconds: float) -> str:
    """A clock offset from the drive's start, as printed (deterministic: the drive
    sets every offset from seeded delays and the fixed sample points)."""
    if seconds < DAY:
        return f"t+{seconds:.2f}s"
    days, rest = divmod(round(seconds), int(DAY))
    return f"t+{days}d {rest // 3600:02d}h{rest % 3600 // 60:02d}m"


# ---------------------------------------------------------------------------
# Checks
# ---------------------------------------------------------------------------

CHECKS: list[tuple[bool, str, str]] = []


def check(ok: bool, label: str, measured: str, audit: str = "not stated") -> bool:
    CHECKS.append((bool(ok), label, f"measured {measured}; audit: {audit}"))
    print(f"  [{'PASS' if ok else 'FAIL'}] {label}")
    print(f"         measured {measured}; audit: {audit}")
    return bool(ok)


def rule(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


class LogCapture(logging.Handler):
    """What an operator would read in the process log, per phase. Printed, never
    asserted on: log wording is not behavior this record pins."""

    def __init__(self) -> None:
        super().__init__(level=logging.INFO)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.levelname} {record.name}: {record.getMessage()}")

    def drain(self) -> list[str]:
        out, self.lines = self.lines, []
        return out


# "main" is the warmups' logger (warmups.py logs under main's name). Captured here and
# not propagated, so the log lands in order on stdout instead of on the root handler
# main.py installs at import.
LOG = LogCapture()
for _name in ("njt_static", "static_shared", "static_refresh", "main"):
    logging.getLogger(_name).addHandler(LOG)
    logging.getLogger(_name).setLevel(logging.INFO)
    logging.getLogger(_name).propagate = False


# ---------------------------------------------------------------------------
# The publications, built from the committed fixture
# ---------------------------------------------------------------------------

FIXTURE = {p.name: p.read_bytes() for p in sorted(FIXTURE_DIR.iterdir()) if p.is_file()}
SHAPES = "shapes.txt"


def zip_fixture(**replaced: bytes) -> bytes:
    """The fixture as a publication, with any member replaced (stops= for stops.txt).
    Every member carries one fixed timestamp, so the archive is byte-identical on every
    run (writestr with a bare name would stamp each member with the current local time)."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in FIXTURE.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 10, 12, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, replaced.get(name.removesuffix(".txt"), data))
    return buf.getvalue()


def stream_span(archive: bytes, member: str) -> tuple[int, int]:
    """(first byte, length) of `member`'s compressed stream inside `archive`, read
    from its local file header (30 fixed bytes, then the name, then the extra)."""
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        info = zf.getinfo(member)
    fixed = archive[info.header_offset + 26 : info.header_offset + 30]
    name_len, extra_len = struct.unpack("<HH", fixed)
    return info.header_offset + 30 + name_len + extra_len, info.compress_size


def read_outcome(archive: bytes, member: str) -> BaseException | None:
    """Read `member` end to end exactly as a parser would; the exception, or None."""
    with zipfile.ZipFile(io.BytesIO(archive)) as zf:
        try:
            with zf.open(member) as raw:
                while raw.read(1 << 16):
                    pass
        except Exception as exc:  # noqa: BLE001 - the exception is the measurement
            return exc
    return None


def describe(exc: BaseException | None) -> str:
    if exc is None:
        return "read cleanly"
    return f"{type(exc).__module__}.{type(exc).__qualname__}: {exc}"


GOOD = zip_fixture()
SHAPES_START, SHAPES_LEN = stream_span(GOOD, SHAPES)

# DAMAGED: the first deflate block header's BTYPE bits (bits 1 and 2) set to 11.
_damaged = bytearray(GOOD)
_damaged[SHAPES_START] = (_damaged[SHAPES_START] & 0b11111001) | 0b00000110
DAMAGED = bytes(_damaged)
DAMAGED_OFFSET = 0

# DAMAGED_NEXT: the same damage in another publication, one station renamed in it.
_renamed = FIXTURE["stops.txt"].replace(b",Absecon,", b",Absecon Station,")
_damaged_next = bytearray(zip_fixture(stops=_renamed))
_next_start, _ = stream_span(bytes(_damaged_next), SHAPES)
_damaged_next[_next_start] = (_damaged_next[_next_start] & 0b11111001) | 0b00000110
DAMAGED_NEXT = bytes(_damaged_next)

# DAMAGED_STOP_TIMES: the same block-type damage in stop_times.txt, a REQUIRED member
# the light validator never opens and the publication gate parses: since D2 the cached
# check is the gate, so a cache carrying it is refused before any load (section 7).
STOP_TIMES = "stop_times.txt"
STOP_TIMES_START, _ = stream_span(GOOD, STOP_TIMES)
_damaged_st = bytearray(GOOD)
_damaged_st[STOP_TIMES_START] = (_damaged_st[STOP_TIMES_START] & 0b11111001) | 0b00000110
DAMAGED_STOP_TIMES = bytes(_damaged_st)

# CRC-CAUGHT: a byte flipped from the stream's midpoint on, at the first position
# where inflate completes and the CRC check is what fails. Deterministic: the
# fixture, the compressor and the search order are all fixed.
CRC_CAUGHT = b""
CRC_OFFSET = -1
for _offset in range(SHAPES_LEN // 2, SHAPES_LEN):
    _candidate = bytearray(GOOD)
    _candidate[SHAPES_START + _offset] ^= 0xFF
    if isinstance(read_outcome(bytes(_candidate), SHAPES), zipfile.BadZipFile):
        CRC_CAUGHT, CRC_OFFSET = bytes(_candidate), _offset
        break


# ---------------------------------------------------------------------------
# The injections
# ---------------------------------------------------------------------------


def guard(url: str) -> None:
    lowered = str(url).lower()
    if "njtransit" in lowered or "raildata" in lowered:
        raise SystemExit(f"A02b CONTAINMENT BREACH: a request was addressed to {url!r}")


class FakeRailDataStatic:
    """The NJ Transit static endpoint, in process. One request is one download."""

    def __init__(self) -> None:
        self.publication: bytes | None = None
        self.requests = 0
        self.urls: list[str] = []
        self.trains_polls = 0
        # The token the trains poll is being served, there to borrow once it has polled.
        self.token: njt_auth.BorrowedToken | None = None

    async def njt_post(self, url: str, form: dict | None = None, **_: object) -> bytes:
        guard(url)
        if url == njt_feed.NJT_TU_URL:
            self.trains_polls += 1
            self.token = njt_auth.BorrowedToken("a02b-made-up-token", 1)
            return TRAINS
        self.urls.append(url)
        if self.publication is None:
            raise AssertionError("no publication is staged for this phase")
        self.requests += 1
        return self.publication

    async def njt_post_borrowed(
        self, url: str, form: dict | None, borrowed: object, **_: object
    ) -> bytes:
        if self.token is None or borrowed != self.token:
            raise AssertionError(f"a refresh posted a token nothing lent it: {borrowed!r}")
        return await self.njt_post(url, form)


TRAINS = (BACKEND / "tests" / "fixtures" / "njt_tu.pb").read_bytes()
UPSTREAM = FakeRailDataStatic()
MINT_TRANSPORT_CALLS: list[str] = []


async def _forbidden_transport(url: str, form: dict, timeout_s: float, **_: object):
    MINT_TRANSPORT_CALLS.append(url)
    raise SystemExit(
        f"A02b CONTAINMENT BREACH: the real NJ Transit transport was called for {url!r}"
    )


njt_auth.njt_post = UPSTREAM.njt_post
njt_auth.njt_post_borrowed = UPSTREAM.njt_post_borrowed
njt_auth._httpx_post = _forbidden_transport
njt_auth.is_configured = lambda env=None: True  # no credential is set or read

_REAL_LOAD = njt_static.load_njt_static
ATTEMPTS: list[dict] = []


async def _load_at_fixed_now(*args, **kwargs):
    """The REAL load_njt_static with its `now` seam fixed, recording each attempt
    and the drive's clock offset when it started."""
    kwargs.setdefault("now", FIXED_NOW)
    record: dict = {
        "at": CLOCK.offset, "downloads": 0, "raised": None, "stations": None, "lines": None
    }
    ATTEMPTS.append(record)
    before = UPSTREAM.requests
    try:
        generation = await _REAL_LOAD(*args, **kwargs)
    except BaseException as exc:
        record["raised"] = exc
        raise
    finally:
        record["downloads"] = UPSTREAM.requests - before
    # Since Release 2, Step 1 the load returns an NjtGeneration, or None on a failure,
    # where it returned the parse dict ({} on a failure). The generation keeps no shapes
    # table (the whole parse is gone), so its route lines are counted where the parse's
    # shapes were, and its stations where the parse's stops were.
    if generation is not None:
        record["stations"] = len(generation.stops)
        record["lines"] = len(generation.routes)
    return generation


njt_static.load_njt_static = _load_at_fixed_now


# ---------------------------------------------------------------------------
# Driving the real warmup, and reading the served surfaces
# ---------------------------------------------------------------------------


async def _get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=APP)
    async with httpx.AsyncClient(transport=transport, base_url="http://a02b") as client:
        return await client.get(path)


def reset_world(cache: bytes | None = None, *, keep_cache: bool = False) -> None:
    """A process start: no archive record, and the NJT fields as main.py's lifespan
    sets them before the warmup runs (the lifespan itself is not run). The cache is
    removed (a cold start), kept as it is (a restart over the archive the last process
    left), or written from `cache` (an archive placed by hand); one a start finds is
    dated FIXED_NOW, the drive's own zero, so `start_at` is its age."""
    if not keep_cache:
        CACHE.unlink(missing_ok=True)
    if cache is not None:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_bytes(cache)
    if CACHE.exists():
        os.utime(CACHE, (FIXED_NOW, FIXED_NOW))
    if CACHE.parent.exists():
        for orphan in CACHE.parent.glob("*.part"):
            orphan.unlink()
    static_shared.reset_archive_status()
    # Since Release 2, Step 1 NJ Transit's tables live only in the generation, and the
    # group state is derived from it, so a start holds none: the lifespan's empty map.
    # The old app.state.njt_* tables are read by nothing now and are not set.
    APP.state.static = {}
    APP.state.njt_static_status = "loading"
    # The refresh worker, as the lifespan makes one, and the trains poll's fields it reads.
    # Its token is the fake's to lend, and its random is its own, so the seeded one stays
    # the warmup's alone.
    APP.state.static_refresh = static_refresh.RefreshWorker(
        APP,
        static_refresh.RefreshIO(borrow=lambda: UPSTREAM.token, rand=lambda: 0.5),
    )
    APP.state.feed_cache = {
        name: main._fresh_entry()
        for name in ("buses", "subways", "railroads", "path", "ferry", "njt")
    }
    APP.state.njt_arrivals = {}
    for name in ("rows_generation", "trip_update_body", "behind_run", "miss_run", "stop_run"):
        setattr(APP.state, f"njt_{name}", None)
    UPSTREAM.token = None
    ATTEMPTS.clear()
    LOG.drain()


async def staged_by_name() -> dict:
    """The staged download over the cache on disk, asked for by name with the verdict
    load_njt_static handed it until Release 2, Step 4b: the cache's own, against the
    geometry gate."""
    draws = await static_shared.cached_archive_draws(
        CACHE, njt_static.validate_njt_geometry, key="njt"
    )
    refusal = None
    try:
        await njt_static._download_zip(now=FIXED_NOW, cache_serves=draws)
    except static_shared.StaticValidationError as exc:
        refusal = str(exc)
    return {"draws": draws, "refusal": refusal}


async def first_check() -> dict:
    """The refresh worker's first check, made by its REAL loop (RefreshWorker.run), and the
    surfaces after it. main.lifespan starts that loop beside the warmup; here it starts once
    the warmup has returned and been read, so what a start serves before the check is seen.
    With no token to borrow yet the check is deferred, and it runs when the trains poll, the
    real one, has decoded a body. A check that never comes ends at the bound below, and the
    caller's check is red on what /api/status then says."""
    record = APP.state.static_refresh.njt
    clock = VirtualClock.REAL["monotonic"]

    async def until(ended) -> None:
        give_up = clock() + 10.0
        while not ended() and not loop.done() and clock() < give_up:
            await asyncio.sleep(0.001)

    before = UPSTREAM.requests
    loop = asyncio.create_task(APP.state.static_refresh.run())
    await until(lambda: record.last_check == "deferred")
    deferred = (record.last_check, UPSTREAM.requests - before)
    await pollers._refresh_njt(APP, None)
    await until(lambda: record.last_check not in ("deferred", None))
    loop.cancel()
    try:
        await loop
    except asyncio.CancelledError:
        pass
    return {
        **await read_surfaces(), "deferred": deferred, "downloads": UPSTREAM.requests - before
    }


async def read_surfaces() -> dict:
    """What the app serves, the download's record, the generation held and the cache."""
    stops = await _get("/api/njt-stops")
    routes = await _get("/api/njt-routes")
    status = (await _get("/api/status")).json()
    cached = CACHE.read_bytes() if CACHE.exists() else None
    # The generation readers hold (taken once, by the readers' own accessor), and the
    # download record /api/status's entry is built on: since Release 2, Step 1 that
    # entry's last_promoted_at is the held generation's assignment instant, and the
    # record's is still the rename instant of this process's last download.
    held = static_refresh.njt_generation(APP.state)
    return {
        "held": None if held is None else held.identity.sha256[:16],
        "held_promoted_at": None if held is None else held.identity.promoted_at,
        "record": static_shared.archive_status().get("njt") or {},
        "stops_status": stops.status_code,
        "stations": len(stops.json()) if stops.status_code == 200 else None,
        "routes_status": routes.status_code,
        "route_lines": len(routes.json()) if routes.status_code == 200 else None,
        "njt_static": status.get("njt_static"),
        "archive": (status.get("static_archives") or {}).get("njt") or {},
        "cache": "absent" if cached is None else digest(cached),
        "log": LOG.drain(),
    }


async def drive(
    publication: bytes,
    *,
    cache: bytes | None = None,
    keep_cache: bool = False,
    start_at: float = 0.0,
    staged: bool = False,
    refresh: bool = False,
) -> dict:
    """Start the real NJT warmup against `publication` and let the same task run until
    it reaches ready or has failed every attempt the horizon names: the audit's three
    at the warmup's own cadence, then one at each LATER_AT clock offset. A cold start
    unless `cache` places an archive or `keep_cache` restarts over the last one;
    `start_at` is how far the clock has moved since the cache was written. `staged` asks
    for the staged download by name first (staged_by_name), and `refresh` lets the refresh
    make its first check after the warmup has been read (first_check): "refresh" in what
    this returns, whose other fields are the start's own."""
    reset_world(cache, keep_cache=keep_cache)
    UPSTREAM.publication = publication
    downloads_before = UPSTREAM.requests
    random.seed(20261012)
    CLOCK.offset = start_at
    delays: list[float] = []
    horizon = ATTEMPTS_TO_DRIVE + len(LATER_AT)
    real_sleep = asyncio.sleep

    async def recording_sleep(delay, *args, **kwargs):
        # The delay the warmup asked for is the time that passes before its next
        # attempt; past the audit's three, the next attempt is also held back to its
        # sample point if that is later.
        delays.append(float(delay))
        CLOCK.offset += float(delay)
        sample = len(delays) - ATTEMPTS_TO_DRIVE
        if 0 <= sample < len(LATER_AT):
            CLOCK.offset = max(CLOCK.offset, LATER_AT[sample])
        await real_sleep(0)

    undo = CLOCK.install()
    try:
        by_name = await staged_by_name() if staged else None
        with unittest.mock.patch.object(asyncio, "sleep", recording_sleep):
            task = asyncio.create_task(warmups._warm_njt_static(APP))
            spins = 0
            while not task.done() and len(delays) < horizon and spins < 1_000_000:
                spins += 1
                await real_sleep(0)
            still_running = not task.done()
            if still_running:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        result = {
            **await read_surfaces(),
            "attempts": [dict(a) for a in ATTEMPTS],
            "downloads": UPSTREAM.requests - downloads_before,
            "delays": delays,
            "clock_end": CLOCK.offset,
            "still_retrying": still_running,
            "by_name": by_name,
        }
        result["refresh"] = await first_check() if refresh else None
    finally:
        VirtualClock.uninstall(undo)
    return result


def outcome(a: dict) -> str:
    exc = a["raised"]
    if exc is not None:
        return f"raised {type(exc).__module__}.{type(exc).__qualname__}: {exc}"
    if a["stations"] is None:
        return "returned None"
    return f"returned a generation of {a['stations']} stations, {a['lines']} route lines"


def promoted_word(at: object) -> str:
    """A promotion instant as printed: whether there is one, never its value (the moved
    clock is real time plus an offset, so the value is not deterministic)."""
    return "set" if at is not None else "None"


def is_assignment_instant(result: dict) -> bool:
    """Whether /api/status's last_promoted_at is the held generation's promoted_at, the
    field's meaning since Release 2, Step 1 (None == None where none is held)."""
    return result["archive"].get("last_promoted_at") == result["held_promoted_at"]


def checked(after: dict) -> tuple[str | None, str | None, int]:
    """The refresh's check as /api/status names it, and the downloads it made."""
    archive = after["archive"]
    return archive.get("last_check"), archive.get("last_check_trigger"), after["downloads"]


def checked_word(after: dict) -> str:
    outcome_, trigger, downloads = checked(after)
    return f"{outcome_} ({trigger}, {downloads} download(s))"


def assignment_word(result: dict) -> str:
    return "equal" if is_assignment_instant(result) else "NOT equal"


def show(result: dict) -> None:
    if result["by_name"] is not None:
        refusal = result["by_name"]["refusal"]
        print("    the staged download, by name    : the cache's own verdict, it draws: "
              f"{result['by_name']['draws']}; {'refused' if refusal else 'promoted'}")
    # The audit's attempts one per line; later ones grouped where they look alike.
    rows = [
        (n, a, f"downloads {a['downloads']}, {outcome(a)}")
        for n, a in enumerate(result["attempts"], 1)
    ]
    i = 0
    while i < len(rows):
        j = i
        if rows[i][0] > ATTEMPTS_TO_DRIVE:
            while j + 1 < len(rows) and rows[j + 1][2] == rows[i][2]:
                j += 1
        first, last = rows[i][1], rows[j][1]
        if i == j:
            print(f"    attempt {rows[i][0]} ({fmt_offset(first['at'])}): {rows[i][2]}")
        else:
            print(f"    attempts {rows[i][0]}-{rows[j][0]} ({fmt_offset(first['at'])} .. "
                  f"{fmt_offset(last['at'])}, {j - i + 1} attempts): each {rows[i][2]}")
        i = j + 1
    delays = [round(d, 2) for d in result["delays"]]
    shown = delays if len(delays) <= 6 else delays[:6] + ["..."]
    print(f"    retry delays the warmup asked for : {shown} ({len(delays)} in all)")
    print(f"    warmup still retrying when stopped: {result['still_retrying']}")
    show_surfaces(result)
    after = result["refresh"]
    if after is not None:
        archive = after["archive"]
        print(f"    THE REFRESH'S FIRST CHECK         : {after['deferred'][0]} with no token to "
              f"borrow, {after['deferred'][1]} getGTFS POSTs; after the trains poll's first "
              f"decode {archive.get('last_check')} ({archive.get('last_check_trigger')}), "
              f"{after['downloads']} getGTFS POST")
        show_surfaces(after)


def show_surfaces(result: dict) -> None:
    print(f"    GET /api/status njt_static        : {result['njt_static']!r}")
    print(f"    GET /api/status static_archives.njt: "
          f"last_promoted_at={promoted_word(result['archive'].get('last_promoted_at'))}"
          f"  last_download_error={result['archive'].get('last_download_error')!r}"
          f"  failed_downloads={result['archive'].get('failed_downloads')}"
          f"  degraded_members={sorted(result['archive'].get('degraded_members') or {})}")
    print(f"      (its last_promoted_at since Release 2, Step 1: the held generation's "
          f"assignment instant, {assignment_word(result)} to that generation's promoted_at)")
    print(f"    static_shared archive record      : "
          f"last_promoted_at={promoted_word(result['record'].get('last_promoted_at'))} "
          f"(the rename instant of this process's last download)")
    print(f"    generation held                   : "
          f"{'none' if result['held'] is None else 'sha256 ' + result['held']}")
    print(f"    GET /api/njt-stops                : HTTP {result['stops_status']}, "
          f"{result['stations']} stations")
    print(f"    GET /api/njt-routes               : HTTP {result['routes_status']}, "
          f"{result['route_lines']} route lines")
    print(f"    cache on disk                     : {result['cache']}")
    for line in result["log"]:
        print(f"    log: {line}")


def validator_verdict(archive: bytes, validator) -> tuple[str, str, list[str]]:
    """The REAL validator at the boundary staged_fetch uses (validate_archive), at the
    fixed instant, plus the members it opened (printed, not asserted)."""
    path = _TMP / "verdict.zip"
    path.write_bytes(archive)
    opened: list[str] = []
    real_open = zipfile.ZipFile.open

    def spy(self, name, *args, **kwargs):
        opened.append(name if isinstance(name, str) else name.filename)
        return real_open(self, name, *args, **kwargs)

    with unittest.mock.patch.object(zipfile.ZipFile, "open", spy):
        try:
            static_shared.validate_archive(path, lambda zf: validator(zf, now=FIXED_NOW))
        except static_shared.StaticValidationError as exc:
            return "REJECTED", str(exc), opened
    return "ACCEPTED", "", opened


# ---------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------


async def amain() -> int:
    rule("A02b  NJT shapes.txt with damaged DEFLATE data (the repair)")
    print(f"fixture         : backend/tests/fixtures/njt_gtfs/ ({', '.join(FIXTURE)})")
    print(f"DATA_DIR seam   : {os.environ['DATA_DIR']}")
    print(f"static URL      : {njt_static.NJT_STATIC_URL}  (answered by the in-process fake)")
    print("service clock   : load_njt_static(now=2026-10-12 12:00 America/New_York)")
    print("retry seams     : "
          + ", ".join(f"{n}={env_seams.DEFAULTS.get(n, '(not a seam)')}" for n in TIMING_SEAMS)
          + " (the shipped defaults)")

    # ---- 1. the damage, proved before it is used ---------------------------
    rule("1  THE DAMAGE: inside the deflate stream, and what reading it raises")
    good_info = zipfile.ZipFile(io.BytesIO(GOOD)).getinfo(SHAPES)
    bad_info = zipfile.ZipFile(io.BytesIO(DAMAGED)).getinfo(SHAPES)
    damaged_exc = read_outcome(DAMAGED, SHAPES)
    control_exc = read_outcome(CRC_CAUGHT, SHAPES) if CRC_CAUGHT else None
    print(f"  shapes.txt stream          : {SHAPES_LEN} compressed bytes at archive offset "
          f"{SHAPES_START} ({good_info.file_size} bytes inflated)")
    print(f"  DAMAGED, stream byte {DAMAGED_OFFSET:<6}: "
          f"0x{GOOD[SHAPES_START]:02x} -> 0x{DAMAGED[SHAPES_START]:02x} (block type bits now 11)")
    print(f"     reading shapes.txt      : {describe(damaged_exc)}")
    print(f"  CRC-CAUGHT, stream byte {CRC_OFFSET:<4}: flipped (0xFF xor)")
    print(f"     reading shapes.txt      : {describe(control_exc)}")
    print(f"  zlib.error's ancestry      : {[c.__name__ for c in zlib.error.__mro__]}")
    others_clean = all(
        read_outcome(archive, name) is None
        for archive in (DAMAGED, CRC_CAUGHT)
        for name in FIXTURE
        if name != SHAPES
    )
    differing = [i for i, (a, b) in enumerate(zip(GOOD, DAMAGED, strict=True)) if a != b]
    prerequisites = [
        check(
            isinstance(damaged_exc, zlib.error) and not isinstance(damaged_exc, zipfile.BadZipFile),
            "the DAMAGED shapes.txt raises zlib.error on read, not BadZipFile",
            describe(damaged_exc),
            "zlib.error",
        ),
        check(
            differing == [SHAPES_START]
            and (bad_info.CRC, bad_info.compress_size, bad_info.file_size)
            == (good_info.CRC, good_info.compress_size, good_info.file_size),
            "the damage is one byte inside the deflate stream; stored CRC-32 and sizes intact",
            f"{len(differing)} byte(s) differ, at archive offset(s) {differing}; CRC "
            f"{bad_info.CRC:08x} vs {good_info.CRC:08x}",
            "damaged DEFLATE data",
        ),
        check(
            isinstance(control_exc, zipfile.BadZipFile),
            "the CRC-CAUGHT control raises zipfile.BadZipFile on read",
            describe(control_exc),
        ),
        check(
            others_clean,
            "every other member of both damaged archives reads cleanly",
            "all six read cleanly" if others_clean else "a second member is unreadable",
        ),
    ]
    if not all(prerequisites):
        print()
        print("the damaged archives are not what this record needs; "
              "nothing below would mean anything")
        print("DISPOSITION: NOT AS RECORDED, see the failed checks above")
        shutil.rmtree(_TMP, ignore_errors=True)
        return 1

    # ---- 2. the publication gate -------------------------------------------
    rule("2  THE PUBLICATION GATE: validate_njt_publication on each archive")
    verdicts = {}
    for label, archive in (("GOOD", GOOD), ("DAMAGED", DAMAGED), ("CRC-CAUGHT", CRC_CAUGHT)):
        verdict, message, opened = validator_verdict(archive, njt_static.validate_njt_publication)
        verdicts[label] = verdict
        print(f"  {label:<11}: {verdict} {message}")
        print(f"               members it asked to open: {sorted(set(opened))}")
        print(f"               shapes.txt opened: {'yes' if SHAPES in opened else 'no'}")
    # Informational only (no check reads it): the cached-archive validator's verdict.
    # Looked up softly so a rename of that helper cannot crash the record.
    light_validator = getattr(njt_static, "validate_njt_archive", None)
    light = (
        validator_verdict(DAMAGED, light_validator)[0] if light_validator else "n/a under that name"
    )
    print(f"  DAMAGED through the light cached-archive validator: {light}")
    check(verdicts["GOOD"] == "ACCEPTED", "the GOOD publication passes at the fixed instant",
          verdicts["GOOD"])
    check(verdicts["DAMAGED"] == "ACCEPTED",
          "the DAMAGED publication still passes NJT publication validation (by the 15c "
          "decision: shapes.txt is optional and stays out of the gate)",
          verdicts["DAMAGED"], "passes NJT publication validation (unchanged by the repair)")
    # The two-mode rule's own gate (claude/static-rule-siblings, D3), which staged_fetch
    # runs after the publication gate; what its verdict costs depends on the cache
    # (sections 4 and 6).
    geometry = {}
    for label, archive in (("GOOD", GOOD), ("DAMAGED", DAMAGED)):
        verdict, message, _ = validator_verdict(
            archive, lambda zf, now: njt_static.validate_njt_geometry(zf)
        )
        geometry[label] = (verdict, message)
        print(f"  {label:<11} through validate_njt_geometry: {verdict} {message}")
    check(
        geometry["GOOD"][0] == "ACCEPTED" and geometry["DAMAGED"][0] == "REJECTED"
        and geometry["DAMAGED"][1].startswith("shapes.txt is not readable (error: "),
        "the geometry gate accepts the GOOD publication and refuses the DAMAGED one by "
        "member",
        f"GOOD {geometry['GOOD'][0]}; DAMAGED {geometry['DAMAGED'][0]} "
        f"{geometry['DAMAGED'][1]!r}",
        "not stated (the two-mode rule postdates the audit)",
    )

    # ---- 3. baseline -------------------------------------------------------
    rule("3  BASELINE: the GOOD publication through the real warmup, cold start")
    good = await drive(GOOD)
    show(good)
    good_stations = good["stations"] or 0
    good_lines = good["route_lines"] or 0
    check(
        len(good["attempts"]) == 1 and good["attempts"][0]["raised"] is None
        and good["njt_static"] == "ready" and good["downloads"] == 1,
        "the GOOD publication is downloaded once and reaches ready on attempt 1",
        f"{len(good['attempts'])} attempt(s), {good['downloads']} download(s), "
        f"status {good['njt_static']!r}",
    )
    check(good_stations > 0 and good_lines > 0,
          "the GOOD publication serves stations and route lines",
          f"{good_stations} stations, {good_lines} route lines")

    # ---- 4. the finding, repaired ------------------------------------------
    rule("4  THE FINDING: the DAMAGED publication through the real warmup, cold start")
    bad = await drive(DAMAGED)
    show(bad)
    every = bad["attempts"]
    first = every[0] if every else None
    check(
        len(every) == 1 and first is not None and first["raised"] is None
        and first["downloads"] == 1 and bad["njt_static"] == "ready",
        "the warmup reaches ready on attempt 1, one download, nothing raised",
        f"{len(every)} attempt(s), "
        f"{outcome(first) if first else 'none'}, {bad['downloads']} download(s), status "
        f"{bad['njt_static']!r}",
        "BEFORE: 3 of 3 attempts raised zlib.error, then 30 more across the cache's life",
    )
    check(
        bad["stations"] == good_stations and bad["route_lines"] == 0,
        "the damaged shapes.txt costs the route lines and nothing else: every station served",
        f"{bad['stations']} of {good_stations} stations, {bad['route_lines']} route lines",
        "BEFORE: 0 of 164 stations, NJ Transit 'failed'",
    )
    # "Promoted" is the download record's rename instant: since Release 2, Step 1
    # /api/status's last_promoted_at is the held generation's assignment instant, set
    # whenever one is held, so it no longer says a download was promoted.
    check(
        bad["record"].get("last_promoted_at") is not None
        and bad["archive"].get("last_download_error") is None
        and bad["cache"] == digest(DAMAGED)
        and bad["held"] == digest(DAMAGED),
        "the publication was promoted and is the cache (it is servable, so promoting it is "
        "right), and the generation readers hold is built from it",
        f"promoted={'yes' if bad['record'].get('last_promoted_at') is not None else 'no'} "
        f"(static_shared's record), "
        f"last_download_error={bad['archive'].get('last_download_error')!r}, "
        f"cache {bad['cache']}, generation held {bad['held']}",
        "BEFORE: promoted as a clean success too, then unservable",
    )
    named = bad["archive"].get("degraded_members") or {}
    check(
        list(named) == [SHAPES]
        and named[SHAPES].startswith("shapes.txt is not readable (error: "),
        "and /api/status names shapes.txt as the archive's degraded member, in the gate's "
        "words (the two-mode rule's cold mode)",
        f"degraded_members={named!r}",
        "BEFORE: a clean success, nothing named (on claude/a02-publication-validation too)",
    )

    # ---- 5. what remained: the degraded cache's life ------------------------
    rule("5  WHAT REMAINED: the degraded archive serves without lines until a check")
    print("  A restart over the damaged cache 29 days on, and one 30 days and an hour on,")
    print("  with a readable publication (GOOD) now upstream; the second runs on into its")
    print("  refresh's first check.")
    day29 = await drive(GOOD, keep_cache=True, start_at=29 * DAY)
    show(day29)
    aged = await drive(GOOD, keep_cache=True, start_at=AGED_OUT_AT, refresh=True)
    show(aged)
    lit = aged["refresh"]
    check(
        day29["downloads"] == 0 and day29["njt_static"] == "ready"
        and day29["stations"] == good_stations and day29["route_lines"] == 0,
        "29 days on, a restart downloads nothing and still draws no lines (a usable cache "
        "is served as it is, whatever its age)",
        f"{day29['downloads']} download(s), status {day29['njt_static']!r}, "
        f"{day29['stations']} stations, {day29['route_lines']} route lines",
        "not stated (what remains after the repair, by decision D4)",
    )
    named29 = day29["archive"].get("degraded_members") or {}
    # "No download promoted in this process" is read where it lives since Release 2,
    # Step 1: static_shared's record (its last_promoted_at is still the rename instant,
    # None with no download), and the generation held is the cache served before. The
    # /api/status field this check used to read is now the held generation's assignment
    # instant, and is asserted at that meaning.
    check(
        list(named29) == [SHAPES]
        and named29[SHAPES].startswith("shapes.txt is not readable (error: ")
        and day29["record"].get("last_promoted_at") is None
        and day29["held"] == digest(DAMAGED)
        and day29["held_promoted_at"] is not None
        and is_assignment_instant(day29),
        "and that start, with no download, still names shapes.txt degraded: the cached check "
        "asks the geometry gate of the cache and records its failure (the operator's ruling "
        "of 2026-10-16); nothing was promoted by a download in this process",
        f"degraded_members={named29!r}; static_shared's last_promoted_at="
        f"{promoted_word(day29['record'].get('last_promoted_at'))}; generation held "
        f"{day29['held']} (the cache served before: {digest(DAMAGED)}); /api/status "
        f"last_promoted_at={promoted_word(day29['archive'].get('last_promoted_at'))}, "
        f"{assignment_word(day29)} to the held generation's promoted_at",
        "BEFORE (claude/static-rule-siblings before the ruling): a start over the archive "
        "named nothing, since only a promotion recorded a degraded member. /api/status's "
        "last_promoted_at BEFORE (until Release 2, Step 1): null; AFTER: the held "
        "generation's promoted_at, the instant it was assigned",
    )
    check(
        aged["downloads"] == 0 and aged["njt_static"] == "ready"
        and aged["stations"] == good_stations and aged["route_lines"] == 0
        and aged["held_promoted_at"] is not None
        and aged["archive"].get("next_check_at") == aged["held_promoted_at"]
        and lit["deferred"] == ("deferred", 0)
        and checked(lit) == ("promoted", "timer", 1) and lit["njt_static"] == "ready"
        and lit["stations"] == good_stations and lit["route_lines"] == good_lines
        and lit["held"] == digest(GOOD) and lit["cache"] == digest(GOOD)
        and (lit["archive"].get("generation") or {}).get("sha256", "")[:16] == digest(GOOD)
        and not lit["archive"].get("degraded_members"),
        f"{FRESH_DAYS} days and an hour on, the restart serves that cache too, with no "
        "download, and the refresh's first check, due at once and made on the token the "
        "trains poll's first decode left to borrow, brings the healthy copy: the lines "
        "return on /api/njt-routes and /api/status names it, nothing degraded",
        f"the start {aged['downloads']} download(s), {aged['route_lines']} route lines; the "
        f"check {checked_word(lit)}, {lit['route_lines']} of {good_lines} route lines, "
        f"generation held {lit['held']}, cache {lit['cache']}, degraded_members="
        f"{sorted(lit['archive'].get('degraded_members') or {})}",
        "BEFORE (until Release 2, Step 4b): the restart's own load re-fetched here, 1 "
        "download and 11 of 11 route lines, by the 30-day rule, and nothing before it did",
    )

    # ---- 6. the two-mode rule's other mode -----------------------------------
    rule("6  OVER A CACHE: refused over lines that draw, promoted over a cache without them")
    print("  The staged download asked for by name, with DAMAGED upstream, then a start over")
    print("  what it left: one over a GOOD cache (lines drawn), one over a DAMAGED cache")
    print("  (stations, no lines). No start makes that download over a usable cache now.")
    over = await drive(DAMAGED, cache=GOOD, start_at=AGED_OUT_AT, staged=True)
    show(over)
    over_error = over["archive"].get("last_download_error") or ""
    # "The refused publication did not replace the cache" is read where it lives since
    # Release 2, Step 1: static_shared's record (no rename in this process) and the
    # generation held (the GOOD cache served before). /api/status's last_promoted_at is
    # now that generation's assignment instant, asserted at that meaning.
    check(
        len(over["attempts"]) == 1 and over["downloads"] == 1 and over["njt_static"] == "ready"
        and over["stations"] == good_stations and over["route_lines"] == good_lines
        and over["cache"] == digest(GOOD)
        and over["record"].get("last_promoted_at") is None
        and over["held"] == digest(GOOD)
        and over["held_promoted_at"] is not None
        and is_assignment_instant(over)
        and over["archive"].get("failed_downloads") == 1
        and over_error.startswith("invalid archive: shapes.txt is not readable (error: ")
        and not over["archive"].get("degraded_members"),
        "over a cache that draws, the DAMAGED publication is refused by member and the "
        "lines riders have keep drawing (never worse than what is served)",
        f"{over['downloads']} download(s), status {over['njt_static']!r}, "
        f"{over['stations']} stations, {over['route_lines']} of {good_lines} route lines, "
        f"cache {over['cache']}, static_shared's last_promoted_at="
        f"{promoted_word(over['record'].get('last_promoted_at'))}, generation held "
        f"{over['held']} (the cache served before: {digest(GOOD)}), /api/status "
        f"last_promoted_at={promoted_word(over['archive'].get('last_promoted_at'))} "
        f"{assignment_word(over)} to the held generation's promoted_at, "
        f"last_download_error={over_error!r}",
        "BEFORE (15c, claude/a02-publication-validation): promoted here too, and the lines "
        "were gone for the cache's life. /api/status's last_promoted_at BEFORE (until "
        "Release 2, Step 1): null; AFTER: the held generation's promoted_at, the instant it "
        "was assigned",
    )
    same = await drive(DAMAGED, cache=DAMAGED, start_at=AGED_OUT_AT, staged=True)
    show(same)
    same_error = same["archive"].get("last_download_error") or ""
    same_named = same["archive"].get("degraded_members") or {}
    # "Promoted" is the download record's rename instant, as in section 4: /api/status's
    # last_promoted_at is set whenever a generation is held since Release 2, Step 1.
    check(
        len(same["attempts"]) == 1 and same["downloads"] == 1 and same["njt_static"] == "ready"
        and same["stations"] == good_stations and same["route_lines"] == 0
        and same["cache"] == digest(DAMAGED)
        and same["held"] == digest(DAMAGED)
        and same["record"].get("last_promoted_at") is not None and not same_error
        and list(same_named) == [SHAPES],
        "over a cache already without lines the same damage is promoted, still named "
        "degraded: that cache does not draw, so nothing is lost and there is nothing to keep "
        "(the operator's ruling of 2026-10-16)",
        f"{same['downloads']} download(s), status {same['njt_static']!r}, "
        f"{same['stations']} stations, {same['route_lines']} route lines, "
        f"promoted={'yes' if same['record'].get('last_promoted_at') is not None else 'no'} "
        f"(static_shared's record), generation held {same['held']}, "
        f"last_download_error={same_error!r}, degraded_members={sorted(same_named)}",
        "BEFORE (claude/static-rule-siblings before the ruling): refused, since that cache "
        "served by the always-gate's verdict, and every start past the window downloaded "
        "again",
    )

    # What the refresh does with the damage, over the generation held (Release 2, Step 4b).
    print()
    print("  The refresh's first check over each generation held, by its real loop: DAMAGED,")
    print("  then DAMAGED_NEXT, over GOOD's lines; and DAMAGED_NEXT over a generation without.")
    copy = await drive(DAMAGED, cache=GOOD, refresh=True)
    show(copy)
    copied = copy["refresh"]
    check(
        checked(copied) == ("unchanged", "timer", 1) and copied["held"] == digest(GOOD)
        and copied["cache"] == digest(GOOD) and copied["stations"] == good_stations
        and copied["route_lines"] == good_lines
        and copied["held_promoted_at"] == copy["held_promoted_at"]
        and copied["archive"].get("failed_downloads") == 0,
        "the refresh reads the DAMAGED copy of the publication it already serves as "
        "unchanged, and the lines riders have keep drawing",
        f"the check {checked_word(copied)}, {copied['stations']} stations, "
        f"{copied['route_lines']} of {good_lines} route lines, generation held "
        f"{copied['held']}, cache {copied['cache']}",
        "not stated (no process refreshed an archive when the audit was written)",
    )
    nxt = await drive(DAMAGED_NEXT, cache=GOOD, refresh=True)
    show(nxt)
    kept = nxt["refresh"]
    kept_error = kept["archive"].get("last_download_error") or ""
    check(
        checked(kept) == ("refused", "timer", 1) and kept["held"] == digest(GOOD)
        and kept["cache"] == digest(GOOD) and kept["stations"] == good_stations
        and kept["route_lines"] == good_lines
        and kept["record"].get("last_promoted_at") is None
        and kept["archive"].get("failed_downloads") == 1
        and kept_error.startswith("invalid archive: shapes.txt is not readable (error: ")
        and not kept["archive"].get("degraded_members"),
        "and it refuses the next publication, damaged the same way, by member: the lines "
        "riders have keep drawing",
        f"the check {checked_word(kept)}, {kept['stations']} stations, {kept['route_lines']} "
        f"of {good_lines} route lines, generation held {kept['held']}, cache {kept['cache']}, "
        f"failed_downloads={kept['archive'].get('failed_downloads')}, "
        f"last_download_error={kept_error!r}",
        "not stated (no process refreshed an archive when the audit was written)",
    )
    dark = await drive(DAMAGED_NEXT, cache=DAMAGED, refresh=True)
    show(dark)
    moved = dark["refresh"]
    check(
        dark["held"] == digest(DAMAGED) and checked(moved) == ("promoted", "timer", 1)
        and moved["held"] == digest(DAMAGED_NEXT) and moved["cache"] == digest(DAMAGED_NEXT)
        and moved["stations"] == good_stations and moved["route_lines"] == 0
        and moved["archive"].get("last_download_error") is None
        and list(moved["archive"].get("degraded_members") or {}) == [SHAPES],
        "over a generation already without lines it promotes that next publication, still "
        "named degraded: nothing is lost, and its other tables are taken",
        f"the check {checked_word(moved)}, {moved['stations']} stations, "
        f"{moved['route_lines']} route lines, generation held {moved['held']}, "
        f"degraded_members={sorted(moved['archive'].get('degraded_members') or {})}",
        "not stated (no process refreshed an archive when the audit was written)",
    )

    # ---- 7. a cache the check refuses ---------------------------------------
    rule("7  A CACHE WHOSE REQUIRED stop_times.txt HAS THE SAME DAMAGE: refused at the check")
    st_exc = read_outcome(DAMAGED_STOP_TIMES, STOP_TIMES)
    print(f"  reading stop_times.txt from that archive: {describe(st_exc)}")
    light = validator_verdict(DAMAGED_STOP_TIMES, njt_static.validate_njt_archive)
    print(f"  the light validator (the first stage) on it: {light[0]} {light[1]}")
    gate = validator_verdict(DAMAGED_STOP_TIMES, njt_static.validate_njt_publication)
    print(f"  the publication gate (the cached check) on it: {gate[0]} {gate[1]}")
    arm = await drive(GOOD, cache=DAMAGED_STOP_TIMES)
    show(arm)
    arm_first = arm["attempts"][0] if arm["attempts"] else None
    check(
        isinstance(st_exc, zlib.error) and light[0] == "ACCEPTED" and gate[0] == "REJECTED"
        and gate[1].startswith("stop_times.txt is not readable (error: "),
        "the premise: stop_times.txt raises zlib.error on read, the light validator "
        "accepts the archive, and the publication gate refuses it by member",
        f"{describe(st_exc)}; light validator {light[0]}; gate {gate[0]} {gate[1]!r}",
        "not stated",
    )
    check(
        len(arm["attempts"]) == 1 and arm_first is not None and arm_first["raised"] is None
        and arm_first["downloads"] == 1 and arm["downloads"] == 1
        and arm["njt_static"] == "ready" and arm["cache"] == digest(GOOD)
        and arm["route_lines"] == good_lines,
        "the cached check refuses that cache, treats it as absent, and attempt 1 downloads "
        "and reaches ready with the lines: the load never meets the damage",
        f"{len(arm['attempts'])} attempt(s), {arm['downloads']} download(s), first "
        f"{outcome(arm_first) if arm_first else 'none'}, status {arm['njt_static']!r}, "
        f"cache {arm['cache']}, {arm['route_lines']} route lines",
        "BEFORE (claude/a02-publication-validation): the light check called it usable, the "
        "residual arm discarded it on attempt 1, and attempt 2 downloaded; at d5f6d70 "
        "zlib.error escaped the arm and the cache was kept",
    )

    # ---- 8. the control ----------------------------------------------------
    rule("8  CONTROL: the same member damaged so the CRC catches it (BadZipFile)")
    ctl = await drive(CRC_CAUGHT)
    show(ctl)
    check(
        len(ctl["attempts"]) == 1 and ctl["attempts"][0]["raised"] is None
        and ctl["njt_static"] == "ready" and ctl["stations"] == good_stations
        and ctl["route_lines"] == 0,
        "a BadZipFile shapes.txt degrades as promised: every station, no route lines "
        "(unchanged)",
        f"{len(ctl['attempts'])} attempt(s), status {ctl['njt_static']!r}, "
        f"{ctl['stations']} of {good_stations} stations, {ctl['route_lines']} route lines",
    )

    # ---- verdict -----------------------------------------------------------
    rule("CHECKS")
    failed = [(label, detail) for ok, label, detail in CHECKS if not ok]
    print(f"  {len(CHECKS) - len(failed)}/{len(CHECKS)} checks hold")
    print(f"  NJ Transit mint transport calls : {len(MINT_TRANSPORT_CALLS)} (must be 0)")
    print(f"  outbound connection attempts    : {len(_DIALS)} (must be 0)")
    print(f"  static requests the fake served : {UPSTREAM.requests}, "
          f"all to {sorted(set(UPSTREAM.urls))}")
    print(f"  trains polls it answered        : {UPSTREAM.trains_polls}")
    if MINT_TRANSPORT_CALLS or _DIALS:
        failed.append(("the run stayed hermetic", f"mints {MINT_TRANSPORT_CALLS}, dials {_DIALS}"))
    shutil.rmtree(_TMP, ignore_errors=True)
    print()
    if failed:
        for label, detail in failed:
            print(f"  FAILED: {label} ({detail})")
        print("DISPOSITION: NOT AS RECORDED, see the failed checks above")
        return 1
    print(
        "DISPOSITION: FIXED (claude/a02-publication-validation)  BEFORE: a shapes.txt whose "
        "DEFLATE stream inflate rejects passed validate_njt_publication and was promoted, "
        "then all 3 warmup attempts raised zlib.error out of load_njt_static with 0 repair "
        "downloads, as did all 30 sampled across the cache's 30-day life, leaving NJ Transit "
        "'failed' with 0 of 164 stations. AFTER: on a cold start the same publication is "
        f"promoted and reaches ready on attempt 1 with {bad['stations']} of {good_stations} "
        f"stations and {bad['route_lines']} route lines, the degradation the module "
        "promises, with shapes.txt named degraded on /api/status; over a cache that draws it "
        "is refused and the lines keep drawing, and over a cache already without lines it is "
        "promoted, still named (the two-mode rule, claude/static-rule-siblings, which refines "
        "15c, its mode the cache's own geometry verdict); a start over a degraded cache "
        "downloads nothing at 29 days or past 30 and names shapes.txt, and the refresh's "
        "first check, due at once, brings the healthy copy and the lines (until Release 2, "
        "Step 4b they stayed gone for the cache's life by the age policy); over a generation "
        "that draws the refresh refuses a damaged publication by member; "
        "and a cache whose required stop_times.txt "
        "carries the same damage is refused at the cached check, which is the publication "
        "gate since claude/static-rule-siblings, and re-fetched on attempt 1. The "
        "CRC-caught control degrades as before, to "
        f"{ctl['stations']} stations and 0 route lines."
    )
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(amain()))
