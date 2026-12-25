"""One check of the subway's, a railroad's, PATH's or the ferry's archive (Release 2, Step 4b;
the design's 3.2 and 3.3, "Open at the build" items 60 to 62): each way it can end, what it
sends, and what it refuses.

The checks are the worker's own (RefreshWorker.check_public) over the real transfer, the real
gates and the real builders; only httpx's transport, the clock, the jitter and the memory
reading are the test's (public_world.py). Every digest expected is a literal measured outside
the code under test (test_static_builders.KNOWN).
"""

import asyncio
import io
import logging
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
    SHAPES,
    STOP_TIMES,
    _table,
    _tables,
    caches,  # noqa: F401
)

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
