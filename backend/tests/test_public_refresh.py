"""One check of the subway's, a railroad's, PATH's or the ferry's archive (Release 2, Step 4b;
the design's 3.2 and 3.3, "Open at the build" items 60 to 62 and 75): each way it can end, what it
sends, and what it refuses.

The checks are the worker's own (RefreshWorker.check_public) over the real transfer, the real
gates and the real builders; only httpx's transport, the clock, the jitter and the memory
reading are the test's (public_world.py). Every digest expected is a literal measured outside
the code under test (test_static_builders.KNOWN).
"""

import asyncio
import dataclasses
import io
import logging
import math
import threading
import zipfile

import httpx
import pytest
from public_world import NOW, THURSDAY, WEDNESDAY, Process, body, repacked
from test_static_builders import (
    ARCHIVES,
    CACHES,
    KNOWN,
    ONE,
    ROUTES,
    SHAPES,
    STOP_TIMES,
    TABLES,
    _table,
    _tables,
    caches,  # noqa: F401
)

import ferry_static
import path_static
import public_archives
import railroad_static
import static_data
import static_generations
import static_refresh
import static_shared

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def process(caches, monkeypatch, tmp_path) -> Process:  # noqa: F811
    return Process(monkeypatch, tmp_path)


def stages(archive: str) -> list:
    return list(CACHES[archive]().parent.glob("*.part"))


def untouched(process: Process, archive: str, live: object) -> None:
    """The live generation, the file and the poll loop's sleep as they were, and no stage."""
    assert process.held(archive) is live
    assert CACHES[archive]().read_bytes() == body(archive, "one")
    assert not process.app.state.poll_wake.is_set()
    assert stages(archive) == []


# ---------------------------------------------------------------------------
# Each way a check ends (item 60)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_304_is_unchanged_with_no_body_read_and_nothing_built(archive, process):
    live = process.held(archive)
    assert await process.check(archive) == "unchanged"
    record = process.record(archive)
    assert record.last_check_body_bytes == 0
    assert process.publishers.bodies_read == 0
    assert process.built == []
    assert (record.last_check, record.last_refresh_error) == ("unchanged", None)
    assert static_shared.archive_status() == {}, "no download of this archive is on record"
    untouched(process, archive, live)


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_200_of_the_live_content_is_unchanged_and_its_validators_are_sent_next(
    archive, process
):
    """A re-upload: the same publication in other bytes, under another tag and another date."""
    live = process.held(archive)
    again = repacked(body(archive, "one"))
    process.publishers.serve(archive, again, etag='"again"', last_modified=THURSDAY)
    assert await process.check(archive) == "unchanged"
    assert process.record(archive).last_check_body_bytes == len(again)
    assert process.built == []
    untouched(process, archive, live)
    # The identity still names the response its own bytes came in.
    assert (live.identity.etag, live.identity.last_modified) == (f'"{archive}-one"', WEDNESDAY)
    # So the same bytes cost one body and not one at every check.
    assert await process.check(archive) == "unchanged"
    assert process.record(archive).last_check_body_bytes == 0
    assert process.carried(archive) == [
        (f'"{archive}-one"', WEDNESDAY),
        ('"again"', THURSDAY),
    ]


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_200_of_other_content_is_promoted_whole(archive, process):
    before = dict(process.app.state.static)
    process.publishers.serve(archive, body(archive, "two"), etag='W/"two"', last_modified=THURSDAY)
    process.clock.now = NOW + 3600
    assert await process.check(archive) == "promoted"

    held = process.held(archive)
    assert held is not before[archive]
    two = KNOWN[archive, "two"]
    assert (held.identity.sha256, held.identity.content, held.identity.size) == (
        two.sha256,
        two.content,
        two.size,
    )
    assert (held.identity.etag, held.identity.last_modified) == ('W/"two"', THURSDAY)
    assert held.identity.promoted_at == NOW + 3600
    assert held.identity.degraded_members == {}
    # Every table is the new publication's: not one is the old object's.
    old = _tables(before[archive])
    assert old == ONE[archive]
    names = {stop["name"] for stop in held.stops.values()}
    assert not any("one" in name for name in names if name) and any("two" in n for n in names if n)
    # The file, the sleep, and the other four archives' objects.
    assert CACHES[archive]().read_bytes() == body(archive, "two")
    assert process.app.state.poll_wake.is_set()
    assert stages(archive) == []
    assert all(process.held(other) is before[other] for other in ARCHIVES if other != archive)

    record = process.record(archive)
    assert (record.last_check, record.last_refresh_error) == ("promoted", None)
    assert record.last_check_body_bytes == two.size
    assert record.last_build_memory == {
        "vm_rss_kb_before": 1,
        "vm_rss_kb_after": 2,
        "vm_hwm_kb_before": 1,
        "vm_hwm_kb_after": 2,
    }
    assert static_shared.archive_status()[archive]["last_download_error"] is None
    # And the next request carries the new response's validators, the weak tag still weak.
    assert await process.check(archive) == "unchanged"
    assert process.carried(archive)[-1] == ('W/"two"', THURSDAY)


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_gates_failure_is_refused_with_its_reason(archive, process):
    live = process.held(archive)
    bad = body(archive, "two", stops="stop_id,stop_name,stop_lat,stop_lon\n")
    process.publishers.serve(archive, bad, etag='"bad"', last_modified=THURSDAY)
    assert await process.check(archive) == "refused"
    record = process.record(archive)
    reason = {
        "subway": "invalid archive: stops.txt yielded no usable parent stations",
        "path": "invalid archive: stops.txt yielded no usable parent stations",
        "ferry": "invalid archive: stops.txt yielded no usable docks",
    }.get(archive, "invalid archive: stops.txt yielded no usable stops")
    assert record.last_refresh_error == reason
    assert record.last_check_body_bytes == len(bad)
    assert process.built == []
    untouched(process, archive, live)
    download = static_shared.archive_status()[archive]
    assert (download["last_download_error"], download["failed_downloads"]) == (reason, 1)
    # A refused 200 changes nothing the next request carries.
    await process.check(archive)
    assert process.carried(archive) == [(f'"{archive}-one"', WEDNESDAY)] * 2


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_builders_raise_is_refused(archive, process, monkeypatch):
    live = process.held(archive)

    def raises(path, **more):
        raise ValueError("cannot convert float NaN to integer")

    entry = public_archives.PUBLIC[archive]
    monkeypatch.setitem(
        public_archives.PUBLIC, archive, static_refresh.replace(entry, build=raises)
    )
    process.publishers.serve(archive, body(archive, "two"), etag='"two"')
    assert await process.check(archive) == "refused"
    assert process.record(archive).last_refresh_error == "ValueError"
    assert process.record(archive).last_build_memory["vm_rss_kb_after"] == 2
    untouched(process, archive, live)


FAULTS = {
    "a transport fault": ({"fault": httpx.ConnectError("no route")}, "ConnectError"),
    "a cut transfer": (
        {"fault": httpx.RemoteProtocolError("peer closed connection")},
        "RemoteProtocolError",
    ),
    "a 500": ({"status": 500}, "HTTPStatusError"),
    "a 206": ({"status": 206}, "HTTPStatusError"),
}


@pytest.mark.parametrize("fault", FAULTS)
@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_failed_transfer_is_failed_and_on_the_record(archive, fault, process):
    live = process.held(archive)
    known, error = FAULTS[fault]
    process.publishers.serve(archive, b"part of a body", etag='"two"', **known)
    assert await process.check(archive) == "failed"
    record = process.record(archive)
    assert (record.last_check, record.last_refresh_error) == ("failed", error)
    assert record.last_check_body_bytes is None
    download = static_shared.archive_status()[archive]
    assert (download["last_download_error"], download["failed_downloads"]) == (error, 1)
    untouched(process, archive, live)


async def test_a_deadline_is_failed_and_on_the_record(process, monkeypatch):
    """The transfer's own (DOWNLOAD_DEADLINE_S, 120 s), which staged_fetch's record would skip as
    the cancellation it arrives as. THE CHECK GIVES IT NONE OF ITS OWN, so what is read here is
    the deadline a check in production has: without one, a publisher that trickles its body
    holds the one worker, and every archive's refresh with it."""
    live = process.held("path")
    given = []
    real = asyncio.timeout

    def hurried(seconds):
        given.append(seconds)
        return real(0.01 if seconds == 120 else seconds)

    monkeypatch.setattr(static_shared.asyncio, "timeout", hurried)
    process.publishers.serving["path"].before = asyncio.Event().wait
    ended = await asyncio.wait_for(process.worker.check_public("path", "timer"), 10)
    assert (ended, given) == ("failed", [120])
    assert process.record("path").last_refresh_error == "TimeoutError"
    assert static_shared.archive_status()["path"]["last_download_error"] == "TimeoutError"
    untouched(process, "path", live)


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_fault_after_the_download_is_failed_and_says_so(archive, process, monkeypatch):
    live = process.held(archive)

    def full(*args, **kwargs):
        raise OSError(28, "No space left on device", "/a/path/of/ours")

    monkeypatch.setattr(static_refresh.tempfile, "NamedTemporaryFile", full)
    process.publishers.serve(archive, body(archive, "two"), etag='"two"')
    assert await process.check(archive) == "failed"
    record = process.record(archive)
    assert record.last_refresh_error == "the check could not finish: OSError"
    # The transfer itself did not fail, so its bytes are what it received.
    assert record.last_check_body_bytes == KNOWN[archive, "two"].size
    download = static_shared.archive_status()[archive]
    assert download["last_download_error"] == "the check could not finish: OSError"
    untouched(process, archive, live)


async def test_a_rename_that_fails_changes_nothing_else(process, monkeypatch, caplog):
    """The file is a cache of the bytes and not the state (3.1)."""
    process.publishers.serve("ferry", body("ferry", "two"), etag='"two"')

    def fails(self, target):
        raise OSError(30, "Read-only file system")

    with monkeypatch.context() as patched:
        patched.setattr("pathlib.Path.replace", fails)
        assert await process.check("ferry") == "promoted"
    assert process.held("ferry").identity.sha256 == KNOWN["ferry", "two"].sha256
    assert CACHES["ferry"]().read_bytes() == body("ferry", "one")
    assert "the cache file was not replaced" in caplog.text
    assert stages("ferry") == []


async def test_the_assignment_comes_before_the_file(process, monkeypatch):
    """The generation is the state and the file its cache: whoever finds the new file finds the
    new generation held."""
    process.publishers.serve("path", body("path", "two"), etag='"two"')
    held_at_the_rename = []
    real = type(CACHES["path"]()).replace

    def watched(self, target):
        held_at_the_rename.append(process.held("path").identity.sha256)
        return real(self, target)

    with monkeypatch.context() as patched:
        patched.setattr("pathlib.Path.replace", watched)
        assert await process.check("path") == "promoted"
    assert held_at_the_rename == [KNOWN["path", "two"].sha256]


async def test_a_stage_a_hard_kill_left_is_swept_by_the_next(process):
    """With a usable cache no start downloads, so nothing else would ever remove it. Another
    archive's stage, and the cold start's own, are not this check's to sweep."""
    cache = CACHES["ferry"]()
    mine = cache.with_name(f"{cache.stem}.refresh.abc123.part")
    others = [cache.with_name("path.refresh.abc123.part"), cache.with_name("ferry.xyz.part")]
    for stage in (mine, *others):
        stage.write_bytes(b"half an archive")
    process.publishers.serve("ferry", b"not a zip", etag='"x"')
    assert await process.check("ferry") == "refused"
    assert not mine.exists() and all(stage.exists() for stage in others)


async def test_an_archive_that_holds_nothing_is_not_checked(process):
    process.app.state.static.pop("ferry")
    entry = public_archives.PUBLIC["ferry"]
    record = static_refresh.ArchiveRefresh()
    found = await static_refresh.check_public(process.app, entry, record, "timer", process.io)
    assert found is None and record.last_check is None
    assert process.publishers.asked == []


async def test_each_check_is_one_line_in_the_log(process, caplog):
    """/api/status keeps the last check only; the log keeps each (the runbook reads it)."""
    process.publishers.serve("ferry", b"", status=503)
    with caplog.at_level(logging.INFO, logger="static_refresh"):
        await process.check("path")
        await process.check("ferry", "validity")
    said = [record.getMessage() for record in caplog.records]
    assert "PATH static GTFS check (timer): unchanged" in said
    assert "NYC Ferry static GTFS check (validity): failed (HTTPStatusError)" in said


# ---------------------------------------------------------------------------
# The validators (item 61)
# ---------------------------------------------------------------------------


async def test_what_each_request_carries_across_a_promotion_a_304_and_a_reupload(process):
    """The cold start's response, then whichever 200 last carried the generation held."""
    one, two = body("ferry", "one"), body("ferry", "two")
    await process.check("ferry")  # 304
    process.publishers.serve("ferry", two, etag='W/"b"', last_modified=THURSDAY)
    await process.check("ferry")  # promoted
    await process.check("ferry")  # 304
    process.publishers.serve("ferry", repacked(two), etag='"c"')
    await process.check("ferry")  # the same content, with no date this time
    await process.check("ferry")  # 304
    process.publishers.serve("ferry", b"garbage", etag='"d"', last_modified=THURSDAY)
    await process.check("ferry")  # refused
    process.publishers.serve("ferry", one, etag='"e"', last_modified=WEDNESDAY)
    await process.check("ferry")  # promoted
    await process.check("ferry")  # 304
    assert process.carried("ferry") == [
        ('"ferry-one"', WEDNESDAY),
        ('"ferry-one"', WEDNESDAY),
        ('W/"b"', THURSDAY),
        ('W/"b"', THURSDAY),
        ('"c"', None),
        ('"c"', None),
        ('"c"', None),
        ('"e"', WEDNESDAY),
    ]


async def test_a_publisher_that_sends_no_validator_is_asked_plainly(process):
    process.publishers.serve("path", body("path", "one"))
    assert await process.check("path") == "unchanged"
    assert await process.check("path") == "unchanged"
    assert process.carried("path") == [('"path-one"', WEDNESDAY), (None, None)]
    assert process.record("path").last_check_body_bytes == KNOWN["path", "one"].size


@pytest.mark.parametrize(
    "served,tag",
    [("one", 'W/"ferry-one"'), ("one", '"another"'), ("two", '"ferry-one"')],
    ids=["the live bytes, tag weak", "the live bytes, another tag", "new bytes, the stored tag"],
)
async def test_no_validators_text_is_the_archives_identity_or_proof_of_a_change(
    served, tag, process
):
    """6.3's "Owed to Step 4". The ferry's host printed two texts for one archive's bytes. A
    200 is judged by its bytes alone: the live ones under the weak form of the stored tag
    (which a strict comparison would call a change) and under another tag (which any
    comparison would) are `unchanged`, and new ones under the stored tag itself are promoted."""
    live = process.held("ferry")
    process.publishers.serve("ferry", body("ferry", served), etag=tag, conditional=False)
    outcome = await process.check("ferry")
    if served == "one":
        assert outcome == "unchanged"
        assert process.built == [] and process.held("ferry") is live
    else:
        assert outcome == "promoted"
        assert process.held("ferry").identity.sha256 == KNOWN["ferry", "two"].sha256
        assert process.held("ferry").identity.etag == '"ferry-one"'


async def test_the_identity_names_its_own_response_and_not_a_later_one(process):
    """Two texts, two places: the generation's are the response it was built from, whatever
    later response the next request matches."""
    process.publishers.serve("path", repacked(body("path", "one")), etag='"later"')
    await process.check("path")
    assert process.held("path").identity.etag == '"path-one"'
    assert process.record("path").validators.etag == '"later"'


# ---------------------------------------------------------------------------
# The gates (item 62)
# ---------------------------------------------------------------------------


def with_a_repeated_name(raw: bytes) -> bytes:
    out = io.BytesIO(raw)
    with pytest.warns(UserWarning, match="Duplicate name"), zipfile.ZipFile(out, "a") as archive:
        archive.writestr("agency.txt", "agency_id\n1\n")
        archive.writestr("agency.txt", "agency_id\n2\n")
    return out.getvalue()


FRAMING = {
    "trailing bytes": (
        lambda raw: raw + b"\n<!-- a proxy's note -->",
        "bytes after the archive's end",
    ),
    "leading bytes": (lambda raw: b"\xef\xbb\xbf" + raw, "bytes before the archive's start"),
    "a repeated name": (with_a_repeated_name, "a member name appears twice"),
}


@pytest.mark.parametrize("framing", FRAMING)
@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_publications_framing_is_refused_in_a_refresh(archive, framing, process):
    """Q13 and items 13 and 14, every archive's in a refresh. A cold start promotes all three."""
    live = process.held(archive)
    damage, reason = FRAMING[framing]
    served = damage(body(archive, "two"))
    assert static_shared.archive_content_digest(served) is not None, "its content is known"
    process.publishers.serve(archive, served, etag='"two"')
    assert await process.check(archive) == "refused"
    assert process.record(archive).last_refresh_error == f"invalid archive: {reason}"
    assert process.built == []
    untouched(process, archive, live)


async def test_trailing_bytes_after_the_live_publication_change_nothing(process):
    """Q13 is a refusal of a CHANGED download: `unchanged` is ruled out first."""
    process.publishers.serve("subway", body("subway", "one") + b"\n", etag='"x"')
    assert await process.check("subway") == "unchanged"


DECORATIVE = {
    "subway": ("shapes.txt", "shapes", _table(SHAPES)),
    "railroad_LIRR": ("stop_times.txt", "stop_times", _table(STOP_TIMES)),
    "railroad_MNR": ("stop_times.txt", "stop_times", _table(STOP_TIMES)),
}


def decorated(archive: str, generation) -> bool:
    return bool(generation.routes if archive == "subway" else generation.station_routes)


@pytest.mark.parametrize("archive", DECORATIVE)
async def test_a_layer_that_serves_is_kept_over_a_candidate_whose_member_fails(archive, process):
    """The decorative gate in replacing mode, where the thing to keep is the live generation."""
    live = process.held(archive)
    member, table, empty = DECORATIVE[archive]
    process.publishers.serve(archive, body(archive, "two", **{table: empty}), etag='"two"')
    assert await process.check(archive) == "refused"
    assert process.record(archive).last_refresh_error.startswith(
        f"invalid archive: {member} yielded no usable"
    )
    assert decorated(archive, process.held(archive))
    untouched(process, archive, live)


def hold_without_its_member(process: Process, archive: str, edition: str = "one") -> bytes:
    """What a cold start holds after a publication whose decorative member draws nothing."""
    member, table, empty = DECORATIVE[archive]
    served = body(archive, edition, **{table: empty})
    path = CACHES[archive]()
    path.write_bytes(served)
    generation = public_archives.PUBLIC[archive].build(path)
    process.built.clear()
    assert list(generation.identity.degraded_members) == [member]
    assert not decorated(archive, generation)
    process.assign_cold(generation)
    return served


@pytest.mark.parametrize("archive", DECORATIVE)
async def test_a_generation_without_the_member_is_replaced_by_one_that_has_it(archive, process):
    hold_without_its_member(process, archive)
    process.publishers.serve(archive, body(archive, "two"), etag='"two"')
    assert await process.check(archive) == "promoted"
    held = process.held(archive)
    assert decorated(archive, held) and held.identity.degraded_members == {}
    assert static_shared.archive_status()[archive]["degraded_members"] == {}


@pytest.mark.parametrize("archive", DECORATIVE)
async def test_a_generation_without_the_member_is_replaced_by_one_no_better(archive, process):
    """Nothing is lost by it, and what else it changed is gained (3.3)."""
    member, table, empty = DECORATIVE[archive]
    hold_without_its_member(process, archive)
    process.publishers.serve(archive, body(archive, "two", **{table: empty}), etag='"two"')
    assert await process.check(archive) == "promoted"
    held = process.held(archive)
    assert list(held.identity.degraded_members) == [member]
    assert list(static_shared.archive_status()[archive]["degraded_members"]) == [member]


@pytest.mark.parametrize("archive", DECORATIVE)
async def test_the_same_degraded_publication_in_other_bytes_is_unchanged(archive, process):
    """reads_unchanged's arm (c): the content serving, and no better a copy of it."""
    served = hold_without_its_member(process, archive)
    live = process.held(archive)
    process.publishers.serve(archive, repacked(served), etag='"again"')
    assert await process.check(archive) == "unchanged"
    assert process.built == [] and process.held(archive) is live
    # The next request carries that response's validators, as any 200 of the live content's.
    await process.check(archive)
    assert process.carried(archive)[-1] == ('"again"', None)


async def test_a_healthy_copy_of_a_damaged_one_is_promoted(process):
    """One content, two copies: the held one's shapes.txt is damaged where it lies, so its
    directory still records the healthy member, and the publisher's own copy reads."""
    healthy = repacked(body("subway", "one"))
    at = healthy.index(b"1..N03R,1,40.87")
    damaged = healthy[:at] + b"X" + healthy[at + 1 :]
    path = CACHES["subway"]()
    path.write_bytes(damaged)
    generation = static_data.build_subway_generation(path)
    assert generation.identity.content == static_shared.archive_content_digest(healthy)
    assert list(generation.identity.degraded_members) == ["shapes.txt"]
    process.assign_cold(generation)
    process.publishers.serve("subway", healthy, etag='"healthy"')
    assert await process.check("subway") == "promoted"
    assert decorated("subway", process.held("subway"))


async def test_the_subway_reports_its_lines_back_in_the_running_process(process, monkeypatch):
    """/healthz's subway-lines-degraded is read off what is served, so it clears at the swap."""
    from routes import status as status_routes

    hold_without_its_member(process, "subway")
    assert not status_routes._draws_a_line(process.held("subway").routes)
    process.publishers.serve("subway", body("subway", "two"), etag='"two"')
    assert await process.check("subway") == "promoted"
    assert status_routes._draws_a_line(process.held("subway").routes)


# 5.1's item 39, and a candidate that serves no station: the archive, the reader the lenient
# loader reads its member through, and what the refusal says.
EMPTIED = {
    "the subway's stations": (
        "subway",
        (static_data, "_parse_stations_rows"),
        "invalid archive: the build serves no station",
    ),
    "the subway's lines": (
        "subway",
        (static_data, "_iter_shape_points"),
        "invalid archive: the build made nothing of a shapes.txt its gate passed",
    ),
    "a railroad's index": (
        "railroad_MNR",
        (railroad_static, "_parse_stop_times"),
        "invalid archive: the build made nothing of a stop_times.txt its gate passed",
    ),
}


# At every read, but for the stations: the strict indexes read those too, and a build that
# raises is refused for the raise.
@pytest.mark.parametrize(
    "table,faults",
    [(table, "once") for table in EMPTIED]
    + [("the subway's lines", "at every read"), ("a railroad's index", "at every read")],
)
async def test_a_lenient_loaders_empty_result_is_refused_in_a_refresh(
    table, faults, process, monkeypatch, caplog
):
    """A fault INSIDE the loader, which answers it with an empty table and a log line: the
    gates have passed the member, so its emptiness is the fault's and not the archive's. Met
    again as the build asks its own gate why the layer is empty, the fault names the member
    degraded, which the stage's gate did not: refused all the same."""
    archive, (module, reader), reason = EMPTIED[table]
    live = process.held(archive)
    real = getattr(module, reader)
    building = threading.local()
    entry = public_archives.PUBLIC[archive]
    met = []

    def in_the_build(path, **more):
        building.on = True
        try:
            return entry.build(path, **more)
        finally:
            building.on = False

    def faulty(raw):
        if not getattr(building, "on", False) or (met and faults == "once"):
            return real(raw)
        met.append(reader)
        raise MemoryError("a fault the loader swallows")

    monkeypatch.setitem(
        public_archives.PUBLIC, archive, static_refresh.replace(entry, build=in_the_build)
    )
    monkeypatch.setattr(module, reader, faulty)
    process.publishers.serve(archive, body(archive, "two"), etag='"two"')
    assert await process.check(archive) == "refused"
    assert met and "a fault the loader swallows" in caplog.text
    assert process.record(archive).last_refresh_error == reason
    untouched(process, archive, live)


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_candidate_that_serves_no_station_is_refused(archive, process, monkeypatch):
    live = process.held(archive)
    entry = public_archives.PUBLIC[archive]

    def stationless(path, **more):
        return static_refresh.replace(entry.build(path, **more), stops={})

    monkeypatch.setitem(
        public_archives.PUBLIC, archive, static_refresh.replace(entry, build=stationless)
    )
    process.publishers.serve(archive, body(archive, "two"), etag='"two"')
    assert await process.check(archive) == "refused"
    reason = "invalid archive: the build serves no station"
    assert process.record(archive).last_refresh_error == reason
    untouched(process, archive, live)


async def test_a_cold_start_promotes_what_a_refresh_refuses(caches, monkeypatch):  # noqa: F811
    """Its rules do not change: with nothing held, an archive with bytes after its end, or lines
    that draw nothing, serves every station, where refusing it would serve none."""
    path = CACHES["subway"]()
    path.write_bytes(body("subway", "one", shapes=_table(SHAPES)) + b"\nnote")
    await static_data.load_subway_stops()
    generation = await static_data.load_subway_generation()
    assert generation.stations and generation.routes == []
    assert generation.identity.trailing_bytes == 5
    assert list(generation.identity.degraded_members) == ["shapes.txt"]


# ---------------------------------------------------------------------------
# Nothing a reader is served goes from something to nothing (item 75)
# ---------------------------------------------------------------------------


def only_its_header(archive: str, table: str, edition: str) -> str:
    return TABLES[archive](edition)[table].splitlines()[0] + "\n"


def matching_nothing(archive: str, table: str, column: str, edition: str) -> str:
    """The table with every row kept and every id of one column another. The dash matters for
    the subway alone, whose shape ids name their route themselves: "none-1..N03R" names none,
    where "none1..N03R" would be a line of the route none1."""
    head, *rows = TABLES[archive](edition)[table].splitlines()
    at = head.split(",").index(column)
    cells = [row.split(",") for row in rows]
    return _table(head, *(",".join((*c[:at], f"none-{c[at]}", *c[at + 1 :])) for c in cells))


# Six ways a publication can lose a layer: the table each damages, and how.
DAMAGE = {
    "shapes.txt cut": ("shapes", None),
    "trips.txt cut": ("trips", None),
    "stop_times.txt cut": ("stop_times", None),
    "its shape ids": ("shapes", "shape_id"),
    "its calls' trip ids": ("stop_times", "trip_id"),
    "its calls' stop ids": ("stop_times", "stop_id"),
}


def damaged(archive: str, damage: str, edition: str = "two") -> bytes:
    table, column = DAMAGE[damage]
    text = (
        only_its_header(archive, table, edition)
        if column is None
        else matching_nothing(archive, table, column, edition)
    )
    return body(archive, edition, **{table: text})


def lost(*what: str) -> str:
    return f"the build has none of these, and the schedule serving has: {', '.join(what)}"


NO_LINES = lost("routes", "lines drawn")
NO_PLACE = "stations that can be placed"
NO_PLATFORM = "platforms that can be placed"
NO_DIRECTION = "orders that name a direction"
LINE_NAMES = ("routes.name", "routes.color", "routes.text_color")
NO_INDEX = "stop_times.txt yielded no usable routes-per-station index"
RAILROAD = {
    "shapes.txt cut": NO_LINES,
    "trips.txt cut": NO_INDEX,
    "stop_times.txt cut": "stop_times.txt yielded no usable stop times",
    "its shape ids": NO_LINES,
    "its calls' trip ids": NO_INDEX,
    "its calls' stop ids": lost("stations with a route"),
}
# What refuses each of the thirty: a gate, by its first words, or what would go, whole.
REFUSED_FOR = {
    "subway": {
        "shapes.txt cut": "shapes.txt yielded no usable drawable route shapes",
        "trips.txt cut": "trips.txt yielded no usable trips",
        "stop_times.txt cut": "stop_times.txt yielded no usable stop times",
        "its shape ids": "shapes.txt yielded no usable drawable route shapes",
        "its calls' trip ids": "stop_times.txt yielded no usable call of a trip",
        "its calls' stop ids": "stop_times.txt yielded no usable call of a trip",
    },
    "railroad_LIRR": RAILROAD,
    "railroad_MNR": RAILROAD,
    "path": {
        "shapes.txt cut": NO_LINES,
        "trips.txt cut": lost(
            "routes",
            "station_order",
            "station_routes",
            "stations with a route",
            "lines drawn",
            NO_DIRECTION,
        ),
        "stop_times.txt cut": lost(
            "station_order", "station_routes", "stations with a route", NO_DIRECTION
        ),
        "its shape ids": NO_LINES,
        "its calls' trip ids": lost(
            "station_order", "station_routes", "stations with a route", NO_DIRECTION
        ),
        # The index keeps its entries, each of a station nobody serves.
        "its calls' stop ids": lost("station_order", "stations with a route", NO_DIRECTION),
    },
    "ferry": {
        "shapes.txt cut": NO_LINES,
        "trips.txt cut": lost(
            "routes",
            "station_routes",
            "trips",
            "stations with a route",
            "lines drawn",
            "trips with a route on record",
        ),
        "stop_times.txt cut": lost("station_routes", "stations with a route"),
        "its shape ids": NO_LINES,
        "its calls' trip ids": lost("station_routes", "stations with a route"),
        "its calls' stop ids": lost("stations with a route"),
    },
}
THIRTY = [(archive, damage) for archive in ARCHIVES for damage in DAMAGE]
# Promoted until item 75, and by a cold start still.
EIGHTEEN = [
    (archive, damage)
    for archive, damage in THIRTY
    if REFUSED_FOR[archive][damage].startswith("the build has none")
]


async def refused_and_untouched(process: Process, archive: str, served: bytes, why: str) -> None:
    """One check of a publisher serving this: refused, for this, with nothing moved by it."""
    live = process.held(archive)
    process.publishers.serve(archive, served, etag='"damaged"', last_modified=THURSDAY)
    assert await process.check(archive) == "refused"
    record = process.record(archive)
    assert record.last_refresh_error.startswith(f"invalid archive: {why}")
    if why.startswith("the build has none"):
        assert record.last_refresh_error == f"invalid archive: {why}"
    assert record.last_check_body_bytes == len(served)
    assert record.next_check_at == process.clock.now + 3600
    untouched(process, archive, live)
    download = static_shared.archive_status()[archive]
    assert download["last_download_error"] == record.last_refresh_error
    assert download["failed_downloads"] == record.consecutive_failures == 1
    # And the next request carries what was held before it.
    await process.check(archive)
    assert process.carried(archive) == [(f'"{archive}-one"', WEDNESDAY)] * 2


@pytest.mark.parametrize("archive,damage", THIRTY)
async def test_a_publication_that_would_take_a_layer_from_riders_is_refused(
    archive, damage, process
):
    """Each of the five, each of the six ways. A cold start would load most of these, as it
    always has; until item 75 a refresh took eighteen of them, so a map that drew its lines
    stopped drawing them within the hour, with nothing on /healthz."""
    await refused_and_untouched(
        process, archive, damaged(archive, damage), REFUSED_FOR[archive][damage]
    )


def test_eighteen_of_the_thirty_are_item_75s():
    """All of PATH's, all of the ferry's, and three of each railroad's."""
    counted = {archive: [a for a, _ in EIGHTEEN].count(archive) for archive in ARCHIVES}
    assert counted == {
        "subway": 0,
        "railroad_LIRR": 3,
        "railroad_MNR": 3,
        "path": 6,
        "ferry": 6,
    }


@pytest.mark.parametrize("table", ["routes", "trips"])
async def test_ferry_trips_that_name_no_route_on_record_are_refused(table, process):
    """The feed's trips carry no route, so this join is every boat's and every departure's:
    without it each is served uncoloured, under no route's name. Every table keeps its rows. (The
    lines are joined to the same records, and lose their names and colours with it.)"""
    served = body("ferry", "two", **{table: matching_nothing("ferry", table, "route_id", "two")})
    why = lost(*LINE_NAMES, "trips with a route on record")
    await refused_and_untouched(process, "ferry", served, why)


def hold(process: Process, archive: str, served: bytes) -> None:
    """What a cold start holds of these bytes."""
    path = CACHES[archive]()
    path.write_bytes(served)
    process.assign_cold(public_archives.PUBLIC[archive].build(path))
    process.built.clear()


@pytest.mark.parametrize("archive,damage", EIGHTEEN)
async def test_a_publication_no_worse_than_what_serves_is_promoted(archive, damage, process):
    """The same loss, already the live generation's: a cold start loaded it so. Nothing more
    goes, and what else the publisher changed is gained."""
    hold(process, archive, damaged(archive, damage, "one"))
    process.publishers.serve(archive, damaged(archive, damage), etag='"two"')
    assert await process.check(archive) == "promoted"
    names = {stop["name"] for stop in process.held(archive).stops.values()}
    assert any("two" in name for name in names)


@pytest.mark.parametrize("archive", ["path", "ferry"])
async def test_a_mended_publication_is_promoted_after_a_refused_one(archive, process):
    """The publisher takes the damage back with its next upload, and nothing about the refusal
    is remembered against it."""
    process.publishers.serve(archive, damaged(archive, "trips.txt cut"), etag='"damaged"')
    assert await process.check(archive) == "refused"
    process.publishers.serve(archive, body(archive, "two"), etag='"mended"')
    assert await process.check(archive) == "promoted"
    assert process.held(archive).identity.sha256 == KNOWN[archive, "two"].sha256
    record = process.record(archive)
    assert (record.last_refresh_error, record.consecutive_failures) == (None, 0)


async def test_a_loss_counts_whatever_the_stages_gate_let_through(process):
    """The stage's gate lets a failing member by where the live generation is already without
    it. That says nothing of the rest: this one has no index of routes and has its lines, which
    go on being kept."""
    hold(process, "railroad_LIRR", body("railroad_LIRR", stop_times=_table(STOP_TIMES)))
    live = process.held("railroad_LIRR")
    assert list(live.identity.degraded_members) == ["stop_times.txt"] and live.routes
    served = body("railroad_LIRR", "two", stop_times=_table(STOP_TIMES), shapes=_table(SHAPES))
    process.publishers.serve("railroad_LIRR", served, etag='"two"')
    assert await process.check("railroad_LIRR") == "refused"
    assert process.record("railroad_LIRR").last_refresh_error == f"invalid archive: {NO_LINES}"
    assert process.held("railroad_LIRR") is live


# A loss that leaves every row in its place: what it does to edition two's tables, for the
# archives it can be done to, and what would go. The rider's end of each is the comment.
def with_column(archive: str, table: str, column: str, value: str, edition: str) -> str:
    head, *rows = TABLES[archive](edition)[table].splitlines()
    at = head.split(",").index(column)
    cells = [row.split(",") for row in rows]
    return _table(head, *(",".join((*c[:at], value, *c[at + 1 :])) for c in cells))


def renamed_column(archive: str, table: str, column: str, edition: str) -> str:
    return TABLES[archive](edition)[table].replace(column, f"no_{column}", 1)


def without_column(archive: str, table: str, column: str, edition: str) -> str:
    head, *rows = TABLES[archive](edition)[table].splitlines()
    at = head.split(",").index(column)
    cells = [row.split(",") for row in (head, *rows)]
    return _table(*(",".join((*c[:at], *c[at + 1 :])) for c in cells))


def with_stops(archive: str, edition: str, change) -> str:
    """stops.txt with what `change(row, its number)` gives put into each row."""
    head, *rows = TABLES[archive](edition)["stops"].splitlines()
    cells = [dict(zip(head.split(","), row.split(","))) for row in rows]
    return _table(head, *(",".join({**c, **change(c, n)}.values()) for n, c in enumerate(cells)))


def every(what: str) -> dict[str, tuple[str, ...]]:
    """The same of each archive's stops, and of the subway's stations beside them."""
    return {
        archive: (f"stops.{what}", *([f"stations.{what}"] if archive == "subway" else ()))
        for archive in ARCHIVES
    }


UNPLACED = {
    archive: (NO_PLACE, *([NO_PLATFORM] if archive == "subway" else ())) for archive in ARCHIVES
}


def every_and_unplaced(what: str) -> dict[str, tuple[str, ...]]:
    return {archive: (*lost, *UNPLACED[archive]) for archive, lost in every(what).items()}


ROUTED = ("railroad_LIRR", "railroad_MNR", "path")
EMPTY_IN_PLACE = {
    # No marker and no board has a name.
    "stop_name's column renamed": (
        lambda a, e: {"stops": renamed_column(a, "stops", "stop_name", e)},
        every("name"),
    ),
    # No marker can be placed: each is served at null.
    "every latitude nan": (
        lambda a, e: {"stops": with_column(a, "stops", "stop_lat", "nan", e)},
        every_and_unplaced("lat"),
    ),
    # No line can be drawn, for the same reason; the subway's gate counts two points of nan.
    "every shape point's latitude nan": (
        lambda a, e: {"shapes": with_column(a, "shapes", "shape_pt_lat", "nan", e)},
        {archive: ("lines drawn",) for archive in ARCHIVES},
    ),
    # Every line is drawn, unnamed and in one colour.
    "its routes' ids": (
        lambda a, e: {"routes": matching_nothing(a, "routes", "route_id", e)},
        dict.fromkeys(ROUTED, LINE_NAMES),
    ),
    # No interchange is one: Times Square is five stations apart.
    "its transfers' stations": (
        lambda a, e: {"transfers": _table("from_stop_id,to_stop_id,transfer_type", "X1,X2,2")},
        {"subway": ("stations sharing a complex",)},
    ),
}
NINETEEN = [(archive, how) for how, (_, whose) in EMPTY_IN_PLACE.items() for archive in whose]
# And the same losses made another way.
ALSO_EMPTY = {
    "every longitude inf": (
        lambda a, e: {"stops": with_column(a, "stops", "stop_lon", "inf", e)},
        every_and_unplaced("lon"),
    ),
    "every station's name blank": (
        lambda a, e: {"stops": with_column(a, "stops", "stop_name", "", e)},
        every("name"),
    ),
    "every route's name and colours blank": (
        lambda a, e: {"routes": _table(ROUTES, *(f"{r},,,," for r in route_ids(a, e)))},
        {
            **dict.fromkeys(ROUTED, LINE_NAMES),
            "ferry": (
                *LINE_NAMES,
                *(f"route_records.{k}" for k in ("long_name", "short_name", "color", "text_color")),
            ),
        },
    ),
}
# And four that leave each table its entries and each attribute some entry that has it, or one
# that reads as having it: the last four losses item 75 was widened for, and it is closed.
READ_AS_NOTHING = {
    # No train is drawn and every board is empty, with every station still on the map: a row
    # with a blank coordinate is not loaded, and the feed names every call by a platform.
    "its platforms' places blank": (
        lambda a, e: {
            "stops": with_stops(
                a, e, lambda c, _: {"stop_lat": "", "stop_lon": ""} if c["parent_station"] else {}
            )
        },
        {"subway": (NO_PLATFORM,)},
    ),
    # No dock is marked accessible: a column that is not there is read as False.
    "its wheelchair_boarding dropped": (
        lambda a, e: {"stops": without_column(a, "stops", "wheelchair_boarding", e)},
        {"ferry": ("stops.wheelchair",)},
    ),
    # No train glides to its next station: the matcher asks by a direction.
    "its direction_id dropped": (
        lambda a, e: {"trips": without_column(a, "trips", "direction_id", e)},
        {"path": (NO_DIRECTION,)},
    ),
    # No marker can be placed, though half have a latitude and half a longitude. The subway's
    # rows are a station and its platform by turns, so its pattern is by twos and shifted.
    "one coordinate or the other nan": (
        lambda a, e: {
            "stops": with_stops(
                a, e, lambda _, n: {("stop_lat", "stop_lon")[(n + n // 2) % 2]: "nan"}
            )
        },
        UNPLACED,
    ),
}
IN_PLACE = {**EMPTY_IN_PLACE, **ALSO_EMPTY, **READ_AS_NOTHING}
EVERY_IN_PLACE = [(archive, how) for how, (_, whose) in IN_PLACE.items() for archive in whose]


def route_ids(archive: str, edition: str) -> list[str]:
    return [row.split(",")[0] for row in TABLES[archive](edition)["routes"].splitlines()[1:]]


def emptied_in_place(archive: str, how: str, edition: str = "two") -> bytes:
    # agency.txt says which edition, where the only names that did are the ones now blank.
    more = {"agency": _table("agency_id,agency_name", f"1,{edition}")}
    return body(archive, edition, **IN_PLACE[how][0](archive, edition), **more)


def test_they_are_the_nineteen_that_were_promoted_with_every_row_kept():
    assert len(NINETEEN) == 19
    for archive, how in EVERY_IN_PLACE:
        for name, text in IN_PLACE[how][0](archive, "two").items():
            if name != "transfers":  # one row of one, joined to nothing
                assert len(text.splitlines()) == len(TABLES[archive]("two")[name].splitlines())


@pytest.mark.parametrize("archive,how", EVERY_IN_PLACE)
async def test_a_publication_that_empties_what_its_rows_say_is_refused(archive, how, process):
    """No gate refuses one, and until item 75 was widened neither did a refresh: every table
    has its entries, and what a rider reads off each, or off two together, is gone."""
    why = lost(*IN_PLACE[how][1][archive])
    await refused_and_untouched(process, archive, emptied_in_place(archive, how), why)


@pytest.mark.parametrize("archive,how", EVERY_IN_PLACE)
async def test_one_no_emptier_than_what_serves_is_promoted(archive, how, process):
    hold(process, archive, emptied_in_place(archive, how, "one"))
    live = process.held(archive)
    process.publishers.serve(archive, emptied_in_place(archive, how), etag='"two"')
    assert await process.check(archive) == "promoted"
    assert process.held(archive) is not live


async def test_one_mended_is_promoted_after_it_was_refused(process):
    process.publishers.serve("subway", emptied_in_place("subway", "every latitude nan"))
    assert await process.check("subway") == "refused"
    process.publishers.serve("subway", body("subway", "two"), etag='"mended"')
    assert await process.check("subway") == "promoted"
    assert process.record("subway").consecutive_failures == 0


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_value_that_is_there_and_wrong_is_taken(archive, process):
    """Where the rule ends. Every station at 0, 0 is a loss to a rider and no count goes to
    zero for it: nothing this process holds can say which of two publications is right."""
    head, *rows = with_column(archive, "stops", "stop_lat", "0", "two").splitlines()
    at = head.split(",").index("stop_lon")
    cells = [row.split(",") for row in rows]
    stops = _table(head, *(",".join((*c[:at], "0", *c[at + 1 :])) for c in cells))
    process.publishers.serve(archive, body(archive, "two", stops=stops), etag='"0"')
    assert await process.check(archive) == "promoted"
    assert {(s["lat"], s["lon"]) for s in process.held(archive).stops.values()} == {(0.0, 0.0)}


# The measures alone. Each archive's type, and every table it holds.
def tables_of(generation) -> list[str]:
    return [field.name for field in dataclasses.fields(generation) if field.name != "identity"]


EVERY_TABLE = [
    (archive, table)
    for archive, kind in {
        "subway": static_data.SubwayGeneration,
        "railroad_LIRR": railroad_static.RailroadGeneration,
        "railroad_MNR": railroad_static.RailroadGeneration,
        "path": path_static.PathGeneration,
        "ferry": ferry_static.FerryGeneration,
    }.items()
    for table in tables_of(kind)
]


def names_what_goes(archive: str, candidate, live) -> list[str]:
    """What refuse_a_loss says would go, [] where it refuses nothing."""
    try:
        public_archives.refuse_a_loss(public_archives.PUBLIC[archive], candidate, live)
    except static_shared.StaticValidationError as exc:
        said = str(exc)
        assert said.startswith(lost(""))
        return said.removeprefix(lost("")).split(", ")
    return []


@pytest.mark.parametrize(
    "value,something",
    [
        *((nothing, False) for nothing in (None, "", [], {}, math.nan, math.inf, -math.inf, False)),
        *((held, True) for held in (0, 0.0, -73.9, True, "0", [None], {"name": None})),
    ],
    ids=repr,
)
def test_what_holds_something(value, something):
    """0 is a coordinate; a flag is something where it is set, since a column that is not there
    is read as one that is not. A container is judged by its being empty alone: what is in a
    record is measured attribute by attribute."""
    assert public_archives._holds_something(value) is something


@pytest.mark.parametrize("archive", ARCHIVES)
def test_every_attribute_of_every_record_is_measured(archive, process):
    """Driven by the records' own keys, so an attribute a later step gives a record is asked for
    here as it is counted there."""
    live = process.held(archive)
    asked = []
    for table in tables_of(live):
        held = getattr(live, table)
        records = held.values() if isinstance(held, dict) else held
        for key in {key: None for record in records if isinstance(record, dict) for key in record}:
            blank = [{**record, key: None} for record in records]
            blanked = dict(zip(held, blank)) if isinstance(held, dict) else blank
            candidate = dataclasses.replace(live, **{table: blanked})
            assert f"{table}.{key}" in names_what_goes(archive, candidate, live), (table, key)
            assert names_what_goes(archive, candidate, candidate) == []
            assert names_what_goes(archive, live, candidate) == []
            asked.append(f"{table}.{key}")
            # One record that has it, the last that does, is enough.
            full = getattr(thickened(live), table)
            rows = list(full.values()) if isinstance(full, dict) else full
            few = 2 if table == "stations" else 1  # a complex is of two, whatever they are called
            kept = [n for n, row in enumerate(rows) if row[key]][-few:]
            assert kept[0] > 0
            left = [row if n in kept else {**row, key: None} for n, row in enumerate(rows)]
            most = dict(zip(full, left)) if isinstance(full, dict) else left
            thinned = dataclasses.replace(thickened(live), **{table: most})
            assert names_what_goes(archive, thinned, thickened(live)) == [], (table, key)
    assert {"stops.name", "stops.lat", "stops.lon"} <= set(asked) and len(asked) >= 8, asked


def test_an_attribute_only_some_records_carry_is_one_that_can_go(process):
    """And one the candidate's records do not carry at all is one they do not hold."""
    one = process.held("path")
    first, *others = one.stops
    live = dataclasses.replace(one, stops={**one.stops, first: {**one.stops[first], "code": "NWK"}})
    assert others and names_what_goes("path", one, live) == ["stops.code"]
    assert names_what_goes("path", live, one) == []


@pytest.mark.parametrize("archive,table", EVERY_TABLE)
def test_every_table_of_every_type_is_measured(archive, table, process):
    """Driven by the types' own fields, so a table a later step adds is asked for here as it is
    counted there; and it has to have an entry in edition one, or this says nothing of it. A
    table that goes is named without its attributes, which go with it."""
    live = process.held(archive)
    assert len(getattr(live, table)) > 0, f"edition one gives {archive} no {table}"
    emptied = dataclasses.replace(live, **{table: type(getattr(live, table))()})
    named = names_what_goes(archive, emptied, live)
    assert table in named and not any(what.startswith(f"{table}.") for what in named)
    assert names_what_goes(archive, emptied, emptied) == []
    assert names_what_goes(archive, live, live) == []
    # A generation that lacks it is no reason to refuse one that has it.
    assert names_what_goes(archive, live, emptied) == []


def test_a_table_added_to_a_type_later_is_measured_too(process):
    live = process.held("path")
    later = dataclasses.make_dataclass(
        "Later", [("platforms", dict)], bases=(path_static.PathGeneration,), frozen=True
    )
    tables = {name: getattr(live, name) for name in ("identity", *tables_of(live))}
    with_it, without_it = (later(**tables, platforms=held) for held in ({"26733": "1"}, {}))
    assert names_what_goes("path", without_it, with_it) == ["platforms"]


@pytest.mark.parametrize("archive", ARCHIVES)
def test_an_index_of_stations_nobody_serves_is_none(archive, process):
    """Counted by the stops endpoint's own lookup: the index has as many entries as before, or
    the same stations with nothing against them, and every popup's list of routes is empty."""
    live = process.held(archive)
    for index, gone in (
        ({f"none-{sid}": routes for sid, routes in live.station_routes.items()}, []),
        ({sid: [] for sid in live.station_routes}, ["station_routes"]),
    ):
        candidate = dataclasses.replace(live, station_routes=index)
        assert len(candidate.station_routes) == len(live.station_routes)
        assert names_what_goes(archive, candidate, live) == [*gone, "stations with a route"]


@pytest.mark.parametrize("archive", ARCHIVES)
def test_an_entry_that_draws_nothing_is_no_line(archive, process):
    """The routes endpoint serves an entry whose polylines are of one point, or of points that
    are nowhere, or none at all. One that draws beside a stray point is a line, kept as one and
    lost as one."""
    live = process.held(archive)
    key = "shape" if archive in ("path", "ferry") else "polylines"
    (drawn,), point = live.routes[0][key], [[40.7, -73.9]]

    def drawing(*lines):
        return dataclasses.replace(live, routes=[{**live.routes[0], key: list(lines)}])

    # A line with one coordinate that is no number is one the page cannot draw.
    broken = [[*drawn[0]], [math.nan, drawn[1][1]]]
    for nothing in (drawing(point), drawing(broken), drawing(point, broken)):
        assert names_what_goes(archive, nothing, live) == ["lines drawn"]
        assert names_what_goes(archive, nothing, drawing(point, drawn)) == ["lines drawn"]
    assert names_what_goes(archive, drawing(), live) == [f"routes.{key}", "lines drawn"]
    for something in (drawing(drawn, point), drawing(point, drawn)):
        assert names_what_goes(archive, something, live) == []


def test_a_subway_platform_is_not_a_station_with_a_route(process):
    """Its stops endpoint serves the stations. Named by platform alone, the index gives the
    markers and the boards nothing."""
    live = process.held("subway")
    by_platform = {f"{sid}N": routes for sid, routes in live.station_routes.items()}
    assert set(by_platform) < set(live.stops)
    candidate = dataclasses.replace(live, station_routes=by_platform)
    assert names_what_goes("subway", candidate, live) == ["stations with a route"]


@pytest.mark.parametrize("nowhere", [None, math.nan, math.inf], ids=repr)
@pytest.mark.parametrize("archive", ARCHIVES)
def test_a_station_with_one_coordinate_is_not_placed(archive, nowhere, process):
    """A latitude at one station and a longitude at another place neither, though each attribute
    has an entry that holds it. One station with both is enough."""
    live = process.held(archive)
    table = public_archives.PUBLIC[archive].stations
    (first, one), (second, other) = getattr(live, table).items()
    no_lat, no_lon = {**one, "lat": nowhere}, {**other, "lon": nowhere}
    neither = dataclasses.replace(live, **{table: {first: no_lat, second: no_lon}})
    assert names_what_goes(archive, neither, live) == list(UNPLACED[archive])
    for left in ({first: no_lat, second: other}, {first: one, second: no_lon}):
        assert names_what_goes(archive, dataclasses.replace(live, **{table: left}), live) == []


def test_a_subway_platform_is_what_the_decoder_reads_as_one(process):
    """Every train is drawn at a platform. The parent stations beside them in `stops` are none:
    they keep the table and its attributes, which is why no other measure sees this."""
    live = process.held("subway")
    parents = {sid: live.stops[sid] for sid in live.stations}
    here = live.stops["101N"]

    def beside(**platforms):
        return dataclasses.replace(live, stops={**parents, **platforms})

    elsewhere = {sid: {**s, "lon": math.nan} for sid, s in live.stations.items() if sid == "101"}
    for what, none in {
        "the stations alone": beside(),
        "of a station nobody serves": beside(**{"900N": here}),
        "of a platform and not of a station": beside(**{"101NN": here}),
        "of no direction": beside(**{"101E": here}),
        "with no latitude": beside(**{"101N": {**here, "lat": None}}),
        "with no longitude": beside(**{"101N": {**here, "lon": math.nan}}),
        "of a station with one coordinate": dataclasses.replace(
            beside(**{"101N": here}), stations={**live.stations, **elsewhere}
        ),
    }.items():
        assert names_what_goes("subway", none, live) == [NO_PLATFORM], what
    for one in ({"101N": here}, {"103S": here}, {"900N": here, "101E": here, "103N": here}):
        assert names_what_goes("subway", beside(**one), live) == []


@pytest.mark.parametrize("nowhere", [None, ""], ids=repr)
def test_an_order_under_no_direction_is_none(nowhere, process):
    """feeds.match_path_identities asks for an order by route and direction, and never by None."""
    live = process.held("path")
    order = live.station_order["862", "1"]

    def ordered(*keys):
        return dataclasses.replace(live, station_order=dict.fromkeys(keys, order))

    under_none = ordered(("862", nowhere), ("859", nowhere))
    assert names_what_goes("path", under_none, live) == [NO_DIRECTION]
    assert names_what_goes("path", ordered(("862", nowhere), ("859", "0")), live) == []


def test_a_dock_that_is_not_marked_keeps_no_mark(process):
    """The flag's rule on a smaller schedule: the one dock left is not accessible, so every mark
    is gone, whatever took the other. With a marked one left, none is."""
    live = process.held("ferry")
    assert [dock["wheelchair"] for dock in live.stops.values()] == [True, False]
    for dock, gone in (("20", ["stops.wheelchair"]), ("18", [])):
        smaller = dataclasses.replace(live, stops={dock: live.stops[dock]})
        assert names_what_goes("ferry", smaller, live) == gone


def thickened(generation):
    """The generation with two more entries like the first in every table, before its own, so
    that each table, and each measure read across two of them, can lose most of what it has and
    keep some."""

    def more(table):
        if isinstance(table, list):
            return [*table[:1] * 2, *table]
        key, first = next(iter(table.items()))
        # PATH's orders are kept by route and direction, and two more are of two more routes.
        two = [
            (name, *key[1:]) if isinstance(key, tuple) else name for name in ("more-0", "more-1")
        ]
        return {**dict.fromkeys(two, first), **table}

    return dataclasses.replace(
        generation, **{name: more(getattr(generation, name)) for name in tables_of(generation)}
    )


@pytest.mark.parametrize("archive,table", EVERY_TABLE)
def test_a_layer_thinned_and_not_lost_is_not_refused(archive, table, process):
    """Item 75 is about a total loss. One entry left of a table is a table left, and so with
    its attributes, and with each measure that reads one table by another."""
    live = thickened(process.held(archive))
    # Two for the subway's stations and their complexes: a complex is of two.
    few = 2 if table in ("stations", "station_complexes") else 1
    # The last of them and not the first, so that a count which stops at the first is caught; and
    # the last that has every attribute, which the ferry's second dock, not marked, has not.
    held = getattr(live, table)
    whole = [
        (key, entry)
        for key, entry in (enumerate(held) if isinstance(held, list) else held.items())
        if not isinstance(entry, dict) or all(entry.values())
    ][-few:]
    left = [entry for _, entry in whole] if isinstance(held, list) else dict(whole)
    assert len(held) > len(left) == few and whole[0][0] not in (0, "more-0")
    thinned = dataclasses.replace(live, **{table: left})
    assert names_what_goes(archive, thinned, live) == []


async def test_a_ferry_route_that_ends_is_taken(process):
    """The publisher drops one of two routes, with its dock, its boat's trip and its line: a
    smaller schedule and a true one."""
    one = TABLES["ferry"]("one")
    extra = {
        "stops": "87,Rockaway one,40.59,-73.8,,,\n",
        "routes": "RW,RW,Rockaway,B218AA,FFFFFF\n",
        "trips": "RW,wk,r1,Rockaway,0,R1\n",
        "stop_times": "r1,18,1\nr1,87,2\n",
        "shapes": "R1,1,40.703,-74.005\nR1,2,40.59,-73.8\n",
    }
    hold(process, "ferry", body("ferry", **{name: one[name] + extra[name] for name in extra}))
    assert set(process.held("ferry").route_records) == {"ER", "RW"}
    process.publishers.serve("ferry", body("ferry", "two"), etag='"two"')
    assert await process.check("ferry") == "promoted"
    assert set(process.held("ferry").route_records) == {"ER"}


# ---------------------------------------------------------------------------
# Q25, and a build that a shutdown meets
# ---------------------------------------------------------------------------


async def test_no_gate_and_no_build_starts_before_the_cold_start_has_settled(process, monkeypatch):
    """The transfer and the comparison go ahead; what waits is the CPU (item 60's step 3)."""
    process.app.state.path_static_status = "loading"
    path = process.app.state.static.pop("path")
    gated = []
    real = public_archives.refuse_the_stage

    def watched(*args):
        gated.append(process.app.state.static.get("path") is path)
        return real(*args)

    monkeypatch.setattr(public_archives, "refuse_the_stage", watched)
    process.publishers.serve("ferry", body("ferry", "two"), etag='"two"')
    check = asyncio.create_task(process.check("ferry"))
    for _ in range(2000):
        if len(process.slept) >= 5 or check.done():
            break
        await asyncio.sleep(0.001)
    assert (gated, process.built, stages("ferry")) == ([], [], [])
    assert set(process.slept) == {1.0}
    process.app.state.static["path"] = path  # its warmup's assignment settles the cold start
    assert await check == "promoted"
    assert gated == [True]


async def test_the_decorative_gate_run_alone_waits_for_the_cold_start_too(process, monkeypatch):
    """Arm (c)'s, over a generation serving without its lines: it reads every shape, and is a
    gate as much as the stage's are (Q25)."""
    damaged = hold_without_its_member(process, "subway")
    process.app.state.path_static_status = "loading"
    path = process.app.state.static.pop("path")
    gated = []
    real = public_archives.decorative_failure

    def watched(*args):
        gated.append(process.app.state.static.get("path") is path)
        return real(*args)

    monkeypatch.setattr(public_archives, "decorative_failure", watched)
    process.publishers.serve("subway", repacked(damaged), etag='"two"')
    check = asyncio.create_task(process.check("subway"))
    for _ in range(2000):
        if len(process.slept) >= 5 or check.done():
            break
        await asyncio.sleep(0.001)
    assert gated == []
    process.app.state.static["path"] = path
    assert await check == "unchanged"
    assert gated == [True]


@pytest.mark.parametrize(
    "fault,said",
    [
        ("503", "HTTPStatusError: Server error '503 Service Unavailable' for url "),
        ("a builder's raise", "GenerationBuildError: PATH's trips table could not be built"),
        ("a gate's", None),
    ],
)
async def test_the_log_says_what_the_status_leaves_out(fault, said, process, monkeypatch, caplog):
    """/api/status publishes a fault's type and never its text; the log has the text, as the
    cold start's does, so a moved url is told from a block and a builder's fault has a name."""
    if fault == "503":
        process.publishers.serve("path", b"", status=503)
    elif fault == "a gate's":
        process.publishers.serve("path", b"not a zip", etag='"x"')
    else:
        process.publishers.serve("path", body("path", "two"), etag='"two"')

        def broken(path, **more):
            raise static_shared.GenerationBuildError("PATH's trips table could not be built")

        entry = static_refresh.replace(public_archives.PUBLIC["path"], build=broken)
        monkeypatch.setitem(public_archives.PUBLIC, "path", entry)
    caplog.set_level("INFO")
    await process.check("path")
    warned = [r.getMessage() for r in caplog.records if r.levelname == "WARNING"]
    if said is None:
        assert warned == []  # our own words, which last_refresh_error publishes whole
    else:
        assert len(warned) == 1 and f"check (timer): {said}" in warned[0]
        assert process.record("path").last_refresh_error == said.partition(":")[0]


async def test_an_unchanged_check_waits_for_no_cold_start(process):
    process.app.state.path_static_status = "loading"
    process.app.state.static.pop("path")
    assert await process.check("ferry") == "unchanged"
    process.publishers.serve("ferry", repacked(body("ferry", "one")), etag='"x"')
    assert await process.check("ferry") == "unchanged"
    assert process.slept == []


async def test_a_shutdown_in_a_build_waits_for_it_and_leaves_no_stage(process, monkeypatch):
    live = process.held("path")
    entry = public_archives.PUBLIC["path"]
    entered, release, ended = threading.Event(), threading.Event(), []

    def slow(path, **more):
        entered.set()
        assert release.wait(30)
        built = entry.build(path, **more)  # the stage is still there to be read
        ended.append(True)
        return built

    monkeypatch.setitem(public_archives.PUBLIC, "path", static_refresh.replace(entry, build=slow))
    process.publishers.serve("path", body("path", "two"), etag='"two"')
    check = asyncio.create_task(process.worker.check_public("path", "timer"))
    try:
        await asyncio.to_thread(entered.wait, 30)
        check.cancel()
        for _ in range(20):
            await asyncio.sleep(0)
        assert not check.done() and stages("path")
    finally:
        release.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(check, 30)
    assert ended == [True]
    untouched(process, "path", live)
    # Not an upstream's failure: a shutdown is on no record.
    assert static_shared.archive_status() == {}


async def test_the_gates_and_the_build_run_off_the_serving_loop(process, monkeypatch):
    threads = []
    for name in ("refuse_the_stage", "decorative_failure"):
        real = getattr(public_archives, name)

        def watched(*args, real=real):
            threads.append(threading.get_ident())
            return real(*args)

        monkeypatch.setattr(public_archives, name, watched)
    entry = public_archives.PUBLIC["subway"]

    def build(path, **more):
        threads.append(threading.get_ident())
        return entry.build(path, **more)

    monkeypatch.setitem(
        public_archives.PUBLIC, "subway", static_refresh.replace(entry, build=build)
    )
    served = hold_without_its_member(process, "subway")
    threads.clear()
    process.publishers.serve("subway", repacked(served), etag='"again"')
    assert await process.check("subway") == "unchanged"  # arm (c)'s gate
    process.publishers.serve("subway", body("subway", "two"), etag='"two"')
    assert await process.check("subway") == "promoted"
    assert len(threads) == 3 and threading.get_ident() not in threads


def test_the_entries_are_the_five_and_each_loaders_own():
    """The archive each entry names is where its loader's cold start keeps it."""
    assert tuple(public_archives.PUBLIC) == (
        "subway",
        "railroad_LIRR",
        "railroad_MNR",
        "path",
        "ferry",
    )
    assert tuple(public_archives.PUBLIC) == static_generations.ARCHIVES
    for archive, entry in public_archives.PUBLIC.items():
        assert entry.cache() == CACHES[archive]()
        assert (entry.decoration is None) == (archive in ("path", "ferry"))
