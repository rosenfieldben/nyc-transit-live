"""A06's NJ Transit half, "Coordinate NJT refresh with the authentication budget": the pin of
its repair (Release 2, Step 1; the design, docs/design/static-refresh.md, its 3.4 and 6.1).

THE RECORD'S CLAIM (docs/reviews/audit-2026-10-12.md, A06's Repair, ledger:267 at 16d1c19):
"Coordinate NJT refresh with the authentication budget. Test a process crossing a
service-day boundary and a changing upstream publication without a restart." The ledger
states the rule twice: a refresh reuses the live token, so it costs no mint (ledger:693-694,
:927-929). The crossing and the changing publication are F07's witness's
(docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py, its Part C); this script is
the budget's.

RECORDED DISPOSITION: FIXED (claude/release2-step1-njt-refresh). Every case below runs a
refresh check through the code production runs, and the refresh sends 0 getToken POSTs in
every one.

BEFORE (measured for the design on 2026-11-28 through the shipped chain on a local fake,
m9_token_during_refresh.py and v9_witness.py, the design's 2.7): a static refresh is a
download through njt_auth.njt_post on the process-wide TOKEN_CACHE, whose get() mints when
the token is absent or past MAX_TOKEN_AGE_S. It sent 0 getToken POSTs on a token 6 h old,
1 at MAX_TOKEN_AGE_S (m9's R2), 1 on an accepted token refused (R3), and 2 in one attempt
(v9's V6), the most the code allows; it called confirm() on any 200, so a close-delimited
200 cut short counted as the token's acceptance (T3); and it promoted a complete archive
followed by the 33-byte invalid-token body (T4).

WHAT IT DRIVES. The REAL njt_auth.njt_post_borrowed, TokenCache.borrow and _httpx_post over
a REAL socket to a fake getToken, getGTFS and getTripUpdates on 127.0.0.1, through the
refresh's own check (static_refresh.check_njt, its transfer njt_static.fetch_borrowed), the
trains poll's own door (njt_auth.njt_post to getTripUpdates) and, for the cold start's half
of one case, the real njt_static.load_njt_static. The live generation is built from the
committed fixture (backend/tests/fixtures/njt_gtfs); the candidate is the same publication
with one station renamed, whose trips the committed capture's trains (njt_tu.pb) join, so a
check that reaches the interlock promotes it.

ITS CASES are 6.1's and 3.4's, by the labels the design measured them under:
  R1   a token 6 h old: borrowed, 0 getToken POSTs, promoted.
  R2   a token at MAX_TOKEN_AGE_S outside a hold: nothing to borrow, the check deferred with
       nothing sent; the next poll sends the 1 getToken POST it sends today; the next check
       borrows that token.
  R5b  an over-age token served through an allowance hold: borrowed, 0 getToken POSTs.
  R3   a token refused at request start: deferred, nothing more sent by the refresh; the
       poll meets the refusal and re-mints once; the next check posts the new token.
  Q18  the same token refused by getGTFS alone, met by two decodes: one getGTFS POST, and
       the next post only on a token of a different mint.
  Q2   getGTFS answering a usage-limit refusal (modelled on getToken's "Daily usage limit"
       body, njt_auth.py:140-143, since getGTFS's is not probed): `failed` with that reason,
       waiting for its timer, no rung.
  E1   the token killed after half the body, the connection cut: failed, the live
       generation untouched; the poll beside it re-mints once.
  E2   the same with the body finished: the check promotes; the poll re-mints once.
  T1   200 with Content-Length, cut at a third: failed.
  T2   200 chunked, cut with no last chunk: failed.
  T3   200 close-delimited, cut at a third: refused, "not a readable zip archive".
  T3b  the close-delimited cut on a borrowed token no poll has yet seen accepted: refused,
       and the token is still unconfirmed and still fresh (no confirm()).
  T4   the whole archive, then the invalid-token body: in a refresh refused, "bytes after the
       archive's end", the live generation byte-identical; at a cold start promoted, its
       33 trailing bytes recorded in the identity.
  T7   6,000 bytes in 300-byte pieces 0.3 s apart under a 1.5 s transfer deadline: failed,
       TimeoutError, no mint of the refresh's own in flight to cancel.
It prints, per case: getToken POSTs from the refresh and in the world, getGTFS POSTs from
the refresh, the outcome, whether the cache file and the live generation are unchanged, and
the token state after.

HERMETIC. Every NJ Transit address seam points at a non-resolvable host before the backend
is imported and at the fake on 127.0.0.1 after it; njt_auth._httpx_post is wrapped by a
guard that refuses any other host. The credentials are fabricated, and start "f05-" for
A01's reason: _hermetic.verify() accepts a fabricated pair only under the two prefixes its
own records use. The token cache's clocks are injected and its wall clock pinned to a
morning in New York, so no case crosses an Eastern midnight and resets the allowance.

RUN (from the repository root):
  .venv/bin/python docs/reviews/audit-2026-10-12/a06_njt_refresh_budget.py

Exits 0 while the repair holds as written, non-zero with the failed check named.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import sys
import tempfile
import time
import types
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
FIXTURES = BACKEND / "tests" / "fixtures"
BRANCH = "claude/release2-step1-njt-refresh"

_TMP = Path(tempfile.mkdtemp(prefix="a06-data-"))
os.environ["DATA_DIR"] = str(_TMP)
os.environ["NJT_USERNAME"] = "f05-a06-fabricated-user"
os.environ["NJT_PASSWORD"] = "f05-a06-fabricated-pass"
for _seam in ("NJT_TOKEN_URL", "NJT_STATIC_URL", "NJT_TU_URL", "NJT_ALERTS_URL"):
    os.environ[_seam] = f"http://a06-no-such-host.invalid/{_seam.lower()}"

sys.path.insert(0, str(REPO / "docs" / "reviews" / "audit-2026-09-05"))
import _hermetic  # noqa: E402

_hermetic.contain(keep_credentials=True)
sys.path.insert(0, str(BACKEND))

import njt_auth  # noqa: E402
import njt_static  # noqa: E402
import static_refresh  # noqa: E402
import static_shared  # noqa: E402
from feeds import njt as njt_feed  # noqa: E402
from feeds.shared import NYC_TZ  # noqa: E402

_REAL_HTTPX_POST = njt_auth._httpx_post


async def _guarded_post(url, form, timeout_s, **kwargs):
    if urlparse(url).hostname != "127.0.0.1":
        raise SystemExit(f"GUARD: refused an NJ Transit request to {url!r}")
    return await _REAL_HTTPX_POST(url, form, timeout_s, **kwargs)


njt_auth._httpx_post = _guarded_post
_hermetic.verify(expect_configured=True)

FAILURES: list[str] = []
INVALID = b'{"errorMessage":"Invalid token."}'
USAGE_LIMIT = b'{"errorMessage":"Daily usage limit of 10 exceeded"}'
TU = (FIXTURES / "njt_tu.pb").read_bytes()


def check(label: str, condition: bool, detail: str = "") -> bool:
    print(f"   [{'PASS' if condition else 'FAIL'}] {label}" + (f"  ({detail})" if detail else ""))
    if not condition:
        FAILURES.append(label + (f" ({detail})" if detail else ""))
    return condition


# ---------------------------------------------------------------------------
# Publications
# ---------------------------------------------------------------------------


def members() -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted((FIXTURES / "njt_gtfs").glob("*.txt"))}


def zip_bytes(parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in parts.items():
            info = zipfile.ZipInfo(name, date_time=(2026, 9, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, body)
    return buf.getvalue()


def renamed_station(parts: dict[str, bytes]) -> dict[str, bytes]:
    out = dict(parts)
    lines = out["stops.txt"].decode("utf-8").split("\r\n")
    header = lines[0].split(",")
    at, named = header.index("stop_id"), header.index("stop_name")
    rows = [lines[0]]
    for line in lines[1:]:
        cells = line.split(",")
        if line and cells[at] == "38":
            cells[named] = '"A06 CANDIDATE"'
        rows.append(",".join(cells))
    out["stops.txt"] = "\r\n".join(rows).encode("utf-8")
    return out


LIVE = zip_bytes(members())
CANDIDATE = zip_bytes(renamed_station(members()))


# ---------------------------------------------------------------------------
# The fake NJ Transit, on a real socket
# ---------------------------------------------------------------------------


class Server:
    """getToken issues tok-1, tok-2 and so on; getTripUpdates answers the capture; getGTFS
    answers in `mode`. A token in `dead` is refused everywhere, one in `gtfs_refuses` by
    getGTFS alone."""

    def __init__(self) -> None:
        self.issued = 0
        self.dead: set[str] = set()
        self.gtfs_refuses: set[str] = set()
        self.mode = "full"
        self.body = CANDIDATE
        self.log: list[tuple[str, str | None]] = []
        self.port = 0

    def count(self, name: str) -> int:
        return sum(1 for path, _token in self.log if path == name)

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/{name}"

    async def handle(self, reader, writer) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode("latin-1").split("\r\n")
            path = lines[0].split(" ")[1].rsplit("/", 1)[-1]
            length = 0
            for line in lines[1:]:
                if line.lower().startswith("content-length:"):
                    length = int(line.split(":", 1)[1])
            body = await reader.readexactly(length) if length else b""
            found = re.search(rb'name="token"\r\n\r\n(.*?)\r\n', body)
            token = found.group(1).decode() if found else None
            self.log.append((path, token))
            await self.respond(path, token, writer)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()

    async def send(self, writer, status: int, body: bytes) -> None:
        reason = b"OK" if status == 200 else b"Internal Server Error"
        writer.write(
            b"HTTP/1.1 %d %s\r\nContent-Length: %d\r\nConnection: close\r\n\r\n"
            % (status, reason, len(body))
        )
        writer.write(body)
        await writer.drain()

    async def respond(self, path: str, token: str | None, writer) -> None:
        if path == "getToken":
            self.issued += 1
            await self.send(writer, 200, json.dumps({"UserToken": f"tok-{self.issued}"}).encode())
            return
        if token in self.dead or (path == "getGTFS" and token in self.gtfs_refuses):
            await self.send(writer, 500, INVALID)
            return
        if path != "getGTFS":
            await self.send(writer, 200, TU)
            return
        body, mode = self.body, self.mode
        if mode == "full":
            await self.send(writer, 200, body)
        elif mode == "usage_limit":
            await self.send(writer, 500, USAGE_LIMIT)
        elif mode == "trailing":
            await self.send(writer, 200, body + INVALID)
        elif mode == "cl_cut":
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
            )
            writer.write(body[: len(body) // 3])
            await writer.drain()
        elif mode == "chunk_cut":
            writer.write(
                b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
            )
            part = body[: len(body) // 3]
            for at in range(0, len(part), 8192):
                piece = part[at : at + 8192]
                writer.write(b"%x\r\n%s\r\n" % (len(piece), piece))
            await writer.drain()
        elif mode == "close_cut":
            writer.write(b"HTTP/1.1 200 OK\r\nConnection: close\r\n\r\n")
            writer.write(body[: len(body) // 3])
            await writer.drain()
        elif mode == "trickle":
            total, piece, gap = 6000, 300, 0.3
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % total
            )
            for at in range(0, total, piece):
                writer.write(body[at : at + piece])
                await writer.drain()
                await asyncio.sleep(gap)
        elif mode.startswith("expire_mid"):
            how = mode.split(":")[1]
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % len(body)
            )
            writer.write(body[: len(body) // 2])
            await writer.drain()
            await asyncio.sleep(0.2)
            self.dead.add(token)
            if how == "cut":
                return
            await asyncio.sleep(0.2)
            writer.write(body[len(body) // 2 :])
            await writer.drain()
        else:
            raise AssertionError(mode)


# ---------------------------------------------------------------------------
# One world per case: a token cache, a live generation, the poll and the refresh
# ---------------------------------------------------------------------------

MORNING = datetime(2026, 11, 28, 9, 0, tzinfo=NYC_TZ).timestamp()


class Clock:
    """The token cache's two clocks, moved together by the case: monotonic `now` and a wall
    clock pinned to a New York morning, so no case crosses an Eastern midnight."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.wall = MORNING

    def __call__(self) -> float:
        return self.now

    def wall_clock(self) -> float:
        return self.wall

    def advance(self, seconds: float) -> None:
        self.now += seconds
        self.wall += seconds


class World:
    def __init__(self, server: Server, name: str) -> None:
        self.server = server
        self.clock = Clock()
        self.cache = njt_auth.TokenCache(clock=self.clock, wall_clock=self.clock.wall_clock)
        njt_auth.TOKEN_CACHE = self.cache
        cache_file = _TMP / name / "gtfs_njt.zip"
        cache_file.parent.mkdir(parents=True)
        cache_file.write_bytes(LIVE)
        njt_static.NJT_STATIC_ZIP = cache_file
        static_shared.reset_archive_status()
        self.live = njt_static.build_njt_generation(cache_file)
        self.app = types.SimpleNamespace(
            state=types.SimpleNamespace(
                static={"njt": self.live},
                njt_static_status="ready",
                njt_trip_update_body=None,
            )
        )
        self.record = static_refresh.ArchiveRefresh()
        # The refresh's clock: the wall clock a check reads, here the case's own.
        self.check_clock = [MORNING + 3600]

    async def poll(self) -> str:
        """The trains poll's door: getTripUpdates through njt_post, and its body kept as the
        poll keeps it, decoded now."""
        try:
            raw = await njt_auth.njt_post(njt_feed.NJT_TU_URL, {})
        except Exception as exc:  # noqa: BLE001 - the poll's outcome is what is printed
            return type(exc).__name__
        self.app.state.njt_trip_update_body = njt_feed.TripUpdateBody(raw, self.check_clock[0])
        return "ok"

    async def refresh(self, *, deadline_s: float | None = None) -> dict:
        """One refresh check, counted: the getToken and getGTFS POSTs the server saw while it
        ran, and nothing else ran beside it."""
        tokens, gtfs = self.server.count("getToken"), self.server.count("getGTFS")
        cache_file = njt_static.NJT_STATIC_ZIP
        before_file = cache_file.read_bytes()
        held_before = static_refresh.njt_generation(self.app.state)

        async def fetch(token):
            if deadline_s is None:
                return await njt_static.fetch_borrowed(token)
            return await njt_static.fetch_borrowed(token, deadline_s=deadline_s)

        io_ = static_refresh.RefreshIO(clock=lambda: self.check_clock[0], fetch=fetch)
        started = time.monotonic()
        outcome = await static_refresh.check_njt(self.app, self.record, "timer", io_)
        held_after = static_refresh.njt_generation(self.app.state)
        return {
            "outcome": outcome,
            "error": self.record.last_refresh_error,
            "seconds": round(time.monotonic() - started, 3),
            "refresh_get_token": self.server.count("getToken") - tokens,
            "refresh_get_gtfs": self.server.count("getGTFS") - gtfs,
            "cache_unchanged": cache_file.read_bytes() == before_file,
            "live_unchanged": held_after is held_before,
        }

    def token_state(self) -> str:
        token = self.cache.peek()
        return (
            f"token {token}, fresh {self.cache.is_fresh(token) if token else None}, "
            f"unconfirmed {self.cache._unconfirmed}, "
            f"hold {round(self.cache.cooldown_remaining() or 0, 1)} s, "
            f"mints sent {self.cache.mint_requests}"
        )


def show(label: str, world: World, result: dict) -> None:
    print(f"\n== {label}")
    print(
        f"   getToken POSTs from the refresh {result['refresh_get_token']}, in the world "
        f"{world.server.count('getToken')}; getGTFS POSTs from the refresh "
        f"{result['refresh_get_gtfs']}"
    )
    print(f"   outcome {result['outcome']}" + (f": {result['error']}" if result["error"] else ""))
    print(
        f"   cache file unchanged {result['cache_unchanged']}, live generation unchanged "
        f"{result['live_unchanged']}; {world.token_state()}"
    )


async def warm(world: World) -> None:
    """The trains poll's first decode: the one mint of the morning, accepted."""
    assert await world.poll() == "ok"
    assert world.server.count("getToken") == 1


# ---------------------------------------------------------------------------
# The cases
# ---------------------------------------------------------------------------


async def run_cases(server: Server) -> None:
    def fresh(name: str, *, mode: str = "full", body: bytes = CANDIDATE) -> World:
        server.__init__()
        server.port = PORT
        server.mode, server.body = mode, body
        return World(server, name)

    # R1: a token 6 h old.
    w = fresh("r1")
    await warm(w)
    w.clock.advance(6 * 3600)
    r = await w.refresh()
    show("R1 a token 6 h old", w, r)
    check(
        "R1 borrowed: 0 getToken POSTs, promoted",
        (r["refresh_get_token"], r["outcome"]) == (0, "promoted"),
    )

    # R2: a token at MAX_TOKEN_AGE_S outside a hold.
    w = fresh("r2")
    await warm(w)
    w.clock.advance(njt_auth.MAX_TOKEN_AGE_S)
    r = await w.refresh()
    show("R2 a token at MAX_TOKEN_AGE_S outside a hold", w, r)
    check(
        "R2 nothing to borrow: deferred, nothing sent by the refresh",
        (r["outcome"], r["refresh_get_token"], r["refresh_get_gtfs"]) == ("deferred", 0, 0),
    )
    world_before = server.count("getToken")
    assert await w.poll() == "ok"
    check(
        "R2 the next poll sends the 1 getToken POST it sends today",
        server.count("getToken") - world_before == 1,
    )
    r = await w.refresh()
    check(
        "R2 the next check borrows that token: 0 getToken POSTs, promoted",
        (r["refresh_get_token"], r["outcome"]) == (0, "promoted"),
    )

    # R5b: an over-age token served through an allowance hold.
    w = fresh("r5b")
    await warm(w)
    w.cache._allowance_spent = w.cache._allowance  # the day's allowance already sent
    w.clock.advance(njt_auth.MAX_TOKEN_AGE_S + 60)
    assert await w.poll() == "ok"  # the poll, served the over-age token through the hold
    r = await w.refresh()
    show("R5b an over-age token served through an allowance hold", w, r)
    check(
        "R5b borrowed through the hold: 0 getToken POSTs anywhere, promoted",
        (r["refresh_get_token"], server.count("getToken"), r["outcome"]) == (0, 1, "promoted")
        and w.cache.cooldown_remaining() is not None,
    )

    # R3: an accepted token refused at request start.
    w = fresh("r3")
    await warm(w)
    server.dead.add("tok-1")
    r = await w.refresh()
    show("R3 a token refused at request start", w, r)
    check(
        "R3 deferred: one getGTFS POST, 0 getToken, the token left in the cache for the poll",
        (r["outcome"], r["refresh_get_gtfs"], r["refresh_get_token"], w.cache.peek())
        == ("deferred", 1, 0, "tok-1"),
    )
    assert await w.poll() == "ok"
    check("R3 the poll meets the refusal and re-mints once", server.count("getToken") == 2)
    r = await w.refresh()
    check(
        "R3 the next check posts the new token: promoted, 0 getToken",
        (r["outcome"], r["refresh_get_token"]) == ("promoted", 0),
    )

    # Q18: one token refused by getGTFS alone, met by two decodes.
    w = fresh("q18")
    await warm(w)
    server.gtfs_refuses.add("tok-1")
    results = [await w.refresh()]
    assert await w.poll() == "ok"
    results.append(await w.refresh())
    assert await w.poll() == "ok"
    results.append(await w.refresh())
    show("Q18 the same refused token met by two decodes", w, results[-1])
    check(
        "Q18 one getGTFS POST on the refused token across two decodes",
        [r["refresh_get_gtfs"] for r in results] == [1, 0, 0]
        and all(r["outcome"] == "deferred" for r in results),
        str([(r["outcome"], r["refresh_get_gtfs"]) for r in results]),
    )
    w.clock.advance(njt_auth.MAX_TOKEN_AGE_S)
    assert await w.poll() == "ok"  # the poll's own re-mint at the ceiling: a different mint
    r = await w.refresh()
    check(
        "Q18 the next post only on a token of a different mint: posted, promoted, 0 getToken",
        (r["refresh_get_gtfs"], r["outcome"], r["refresh_get_token"]) == (1, "promoted", 0),
    )

    # Q2: a usage-limit refusal.
    w = fresh("q2", mode="usage_limit")
    await warm(w)
    r = await w.refresh()
    show("Q2 getGTFS answering a usage-limit refusal", w, r)
    check(
        "Q2 failed with that reason, waiting for its timer, no rung, 0 getToken POSTs",
        (r["outcome"], r["error"], r["refresh_get_token"])
        == ("failed", njt_auth.GTFS_USAGE_LIMIT_MESSAGE, 0)
        and w.record.next_check_at == w.check_clock[0] + static_refresh.NJT_PERIOD_S,
    )

    # E1 and E2: the token killed mid-download, cut and finished.
    for label, how, expected in (("E1", "cut", "failed"), ("E2", "finish", "promoted")):
        w = fresh(label.lower(), mode=f"expire_mid:{how}")
        await warm(w)
        r = await w.refresh()
        assert await w.poll() == "ok"
        show(
            f"{label} the token killed mid-download, the body {how}ed"
            if how == "finish"
            else f"{label} the token killed mid-download, the body cut",
            w,
            r,
        )
        check(
            f"{label} {expected}, 0 getToken POSTs from the refresh; the poll re-minted once",
            (r["outcome"], r["refresh_get_token"], server.count("getToken")) == (expected, 0, 2)
            and r["live_unchanged"] == (expected != "promoted"),
        )

    # T1 to T3: the three cuts.
    for label, mode, expected, error in (
        ("T1 Content-Length, cut at a third", "cl_cut", "failed", "NjtUpstreamError"),
        ("T2 chunked, cut with no last chunk", "chunk_cut", "failed", "NjtUpstreamError"),
        (
            "T3 close-delimited, cut at a third",
            "close_cut",
            "refused",
            "invalid archive: not a readable zip archive",
        ),
    ):
        w = fresh(label.split()[0].lower(), mode=mode)
        await warm(w)
        r = await w.refresh()
        show(label, w, r)
        check(
            f"{label.split()[0]} {expected}, the cache and live generation untouched, 0 getToken",
            (r["outcome"], r["refresh_get_token"], r["cache_unchanged"], r["live_unchanged"])
            == (expected, 0, True, True)
            and (r["error"] or "").startswith(error),
            r["error"] or "",
        )

    # T3b: the close-delimited cut on a borrowed token no poll has yet seen accepted.
    w = fresh("t3b", mode="close_cut")

    async def mint():
        return await njt_auth.mint(transport=njt_auth._httpx_post)

    await w.cache.get(mint)  # minted, never answered with a 200
    r = await w.refresh()
    show("T3b the close-delimited cut on a token no poll has seen accepted", w, r)
    check(
        "T3b refused, and the token still unconfirmed and still fresh (no confirm())",
        (r["outcome"], w.cache._unconfirmed, w.cache.is_fresh("tok-1"))
        == ("refused", "tok-1", True),
    )

    # T4: the archive, then the invalid-token body.
    w = fresh("t4", mode="trailing")
    await warm(w)
    r = await w.refresh()
    show("T4 the whole archive, then the invalid-token body", w, r)
    check(
        "T4 refused in a refresh, bytes after the archive's end, the live generation the same",
        (
            r["outcome"],
            r["error"],
            r["cache_unchanged"],
            r["live_unchanged"],
            r["refresh_get_token"],
        )
        == ("refused", "invalid archive: bytes after the archive's end", True, True, 0),
    )
    cold_file = _TMP / "t4-cold" / "gtfs_njt.zip"
    njt_static.NJT_STATIC_ZIP = cold_file
    cold = await njt_static.load_njt_static(now=MORNING)
    trailing = cold.identity.trailing_bytes if cold else None
    print(f"   a cold start over the same publication: trailing_bytes {trailing}")
    check(
        "T4 a cold start promotes it and records its 33 trailing bytes",
        cold is not None and cold.identity.trailing_bytes == 33,
    )

    # T7: a transfer cut by its deadline.
    w = fresh("t7", mode="trickle")
    await warm(w)
    r = await w.refresh(deadline_s=1.5)
    show("T7 6,000 bytes in 300-byte pieces 0.3 s apart under a 1.5 s deadline", w, r)
    check(
        "T7 failed, TimeoutError, near the deadline, nothing of the refresh's own in flight",
        (r["outcome"], r["error"], r["refresh_get_token"], r["live_unchanged"])
        == ("failed", "TimeoutError", 0, True)
        and 1.4 <= r["seconds"] < 2.5,
        f"{r['seconds']} s",
    )


PORT = 0


async def amain() -> None:
    global PORT
    server = Server()
    listener = await asyncio.start_server(server.handle, "127.0.0.1", 0)
    PORT = listener.sockets[0].getsockname()[1]
    server.port = PORT
    njt_auth.NJT_TOKEN_URL = f"http://127.0.0.1:{PORT}/getToken"
    njt_static.NJT_STATIC_URL = f"http://127.0.0.1:{PORT}/getGTFS"
    njt_feed.NJT_TU_URL = f"http://127.0.0.1:{PORT}/getTripUpdates"
    try:
        await run_cases(server)
    finally:
        listener.close()
        await listener.wait_closed()


def main() -> int:
    print("A06 NJ Transit half: the static refresh's token budget, over 127.0.0.1")
    print(f"python {sys.version.split()[0]}, data dir {_TMP}")
    asyncio.run(amain())
    print()
    if FAILURES:
        print(f"{len(FAILURES)} check(s) failed:")
        for item in FAILURES:
            print(f"  - {item}")
        print("DISPOSITION: NOT AS RECORDED, see the failed checks above")
        return 1
    print(
        f"DISPOSITION: FIXED ({BRANCH})  The NJ Transit refresh borrows the token the pollers "
        "are served and sent 0 getToken POSTs in every case: a token 6 h old, one at "
        "MAX_TOKEN_AGE_S, one over-age through an allowance hold, one refused at request "
        "start, one refused by getGTFS alone (posted once across two decodes), a usage-limit "
        "refusal (failed, no rung), a token killed mid-download, three cut framings, trailing "
        "bytes (refused in a refresh, promoted cold) and a transfer cut by its deadline. "
        "BEFORE: through njt_post the refresh sent 1 getToken POST at MAX_TOKEN_AGE_S (m9 R2) "
        "and 2 in one attempt (v9 V6), confirmed a cut close-delimited 200 (T3) and promoted "
        "trailing bytes (T4)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
