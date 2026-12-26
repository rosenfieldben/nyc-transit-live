"""The transfer keeps a response's validators and can carry them (Release 2, Step 4b; the
design's 3.2 and "Open at the build", item 61).

Two transfers: the cold start's download (static_shared.staged_fetch over _stream_to_file),
whose response's `ETag` and `Last-Modified` the generation's identity names, and the refresh's
conditional GET (static_shared.conditional_get). Both run here through the real httpx client
over a stub transport (publishers.py): no socket opens.
"""

import asyncio

import httpx
import pytest
from publishers import publish
from test_static_builders import (
    ARCHIVES,
    CACHES,
    KNOWN,
    _load,
    _write,
    caches,  # noqa: F401
)

import static_shared
from static_shared import NO_VALIDATORS, Answer, Validators

pytestmark = pytest.mark.anyio

REAL_TRANSFER = static_shared._stream_to_file
REAL_CONDITIONAL_GET = static_shared.conditional_get

WEDNESDAY = "Wed, 23 Dec 2026 12:20:29 GMT"
THURSDAY = "Thu, 24 Dec 2026 09:00:00 GMT"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def publishers(caches, monkeypatch):  # noqa: F811
    """No archive on disk, and each publisher serving edition one."""
    monkeypatch.setattr(static_shared, "_LAST_RESPONSE", {})
    monkeypatch.setattr(static_shared, "_stream_to_file", REAL_TRANSFER)
    world = publish(monkeypatch)
    for archive in ARCHIVES:
        body = CACHES[archive]().read_bytes()
        CACHES[archive]().unlink()
        world.serve(archive, body, etag=f'"{archive}-one"', last_modified=WEDNESDAY)
    return world


# ---------------------------------------------------------------------------
# The cold start's download, and the identity
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_cold_starts_identity_names_the_validators_its_bytes_came_with(archive, publishers):
    generation = await _load(archive)
    identity = generation.identity
    assert identity.sha256 == KNOWN[archive, "one"].sha256
    assert (identity.etag, identity.last_modified) == (f'"{archive}-one"', WEDNESDAY)
    assert identity.from_cache is False
    # The download itself carries none: there is nothing yet for a publisher to match.
    asked = [a for a in publishers.asked if a.archive == archive]
    assert [(a.if_none_match, a.if_modified_since) for a in asked] == [(None, None)]


async def test_a_weak_tag_and_a_missing_date_are_kept_as_the_publisher_sent_them(publishers):
    publishers.serving["ferry"].etag = 'W/"15a13ad94a90dd1:0"'
    publishers.serving["ferry"].last_modified = None
    identity = (await _load("ferry")).identity
    assert (identity.etag, identity.last_modified) == ('W/"15a13ad94a90dd1:0"', None)
    publishers.serving["path"].etag = None
    publishers.serving["path"].last_modified = ""
    identity = (await _load("path")).identity
    assert (identity.etag, identity.last_modified) == (None, None)


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_bytes_from_a_cache_file_name_no_validator_and_say_so(archive, caches, monkeypatch):  # noqa: F811
    monkeypatch.setattr(static_shared, "_LAST_RESPONSE", {})
    identity = (await _load(archive)).identity
    assert identity.sha256 == KNOWN[archive, "one"].sha256
    assert (identity.etag, identity.last_modified) == (None, None)
    assert identity.from_cache is True
    assert "from_cache" not in identity.published()


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_second_attempt_names_the_first_attempts_response(archive, publishers):
    """The first attempt's build fails after its download took the cache's place, and the
    second builds what it left: the same bytes, so the same response's validators, and not a
    start over a cache."""
    with pytest.MonkeyPatch.context() as mp:

        def torn(*args, **kwargs):
            raise static_shared.GenerationBuildError("not this time")

        mp.setattr(static_shared, "build_generation", torn)
        for module in ("static_data", "railroad_static", "path_static", "ferry_static"):
            mp.setattr(f"{module}.build_generation", torn)
        with pytest.raises(static_shared.GenerationBuildError):
            await _load(archive)
    identity = (await _load(archive)).identity
    assert len([a for a in publishers.asked if a.archive == archive]) == 1, "one download"
    assert (identity.etag, identity.last_modified) == (f'"{archive}-one"', WEDNESDAY)
    assert identity.from_cache is False


async def test_a_file_put_in_the_downloads_place_names_none_of_the_downloads_validators(publishers):
    """Matched by the bytes: other bytes on the cache path, whoever wrote them, came in no
    response this process kept."""
    await _load("path")
    _write(CACHES["path"](), "path", "two")
    identity = (await _load("path")).identity
    assert identity.sha256 == KNOWN["path", "two"].sha256
    assert (identity.etag, identity.last_modified) == (None, None)
    assert identity.from_cache is True


async def test_a_refused_download_leaves_no_validator_behind(publishers):
    """The response whose archive no gate passed is nobody's: the next one's are named."""
    publishers.serve("path", b"not a zip", etag='"bad"', last_modified=THURSDAY)
    assert await _load("path") is None
    assert static_shared._LAST_RESPONSE == {}


# ---------------------------------------------------------------------------
# The refresh's conditional GET
# ---------------------------------------------------------------------------

URL = "https://nycferry.connexionz.net/rtt/public/utility/gtfs.aspx"
FINAL = "https://nycferry.connexionz.net/rtt/public/resource/gtfs.zip"


def answering(monkeypatch, *answers):
    """httpx's transport answering these in turn; returns the requests it was sent."""
    asked: list[httpx.Request] = []
    left = list(answers)

    async def handle_async_request(_transport, request):
        asked.append(request)
        found = left.pop(0)
        if isinstance(found, Exception):
            raise found
        status, headers, body = found
        return httpx.Response(status, headers=headers, content=body, request=request)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle_async_request)
    return asked


async def test_a_304_is_an_answer_and_not_an_error(monkeypatch):
    asked = answering(monkeypatch, (304, {"etag": '"another-text"'}, b""))
    held = Validators('"held"', WEDNESDAY)
    assert await REAL_CONDITIONAL_GET(URL, held) == Answer(None, NO_VALIDATORS)
    assert asked[0].headers["if-none-match"] == '"held"'
    assert asked[0].headers["if-modified-since"] == WEDNESDAY


@pytest.mark.parametrize(
    "held,carried",
    [
        (Validators('W/"weak"', None), {"if-none-match": 'W/"weak"'}),
        (Validators(None, WEDNESDAY), {"if-modified-since": WEDNESDAY}),
        (NO_VALIDATORS, {}),
        # httpx cannot encode it: sent, it would end every check as a failure.
        (Validators('"é"', WEDNESDAY), {"if-modified-since": WEDNESDAY}),
    ],
)
async def test_each_validator_is_sent_only_where_held_and_as_received(monkeypatch, held, carried):
    asked = answering(monkeypatch, (200, {"etag": 'W/"next"'}, b"body"))
    assert await REAL_CONDITIONAL_GET(URL, held) == Answer(b"body", Validators('W/"next"', None))
    sent = {
        name: value
        for name, value in asked[0].headers.items()
        if name in ("if-none-match", "if-modified-since")
    }
    assert sent == carried


async def test_the_validators_are_carried_through_the_ferrys_redirect(monkeypatch):
    asked = answering(
        monkeypatch, (302, {"location": FINAL, "etag": '"the-302s"'}, b""), (304, {}, b"")
    )
    held = Validators('"held"', WEDNESDAY)
    assert await REAL_CONDITIONAL_GET(URL, held) == Answer(None)
    assert [str(request.url) for request in asked] == [URL, FINAL]
    assert asked[1].headers["if-none-match"] == '"held"'
    assert asked[1].headers["if-modified-since"] == WEDNESDAY


async def test_the_validators_are_the_final_responses(monkeypatch):
    answering(
        monkeypatch,
        (302, {"location": FINAL, "etag": '"the-302s"'}, b""),
        (200, {"etag": '"the-zips"', "last-modified": THURSDAY}, b"zip"),
    )
    answer = await REAL_CONDITIONAL_GET(URL, NO_VALIDATORS)
    assert answer == Answer(b"zip", Validators('"the-zips"', THURSDAY))


@pytest.mark.parametrize("status", [204, 206, 404, 500, 503])
async def test_any_status_but_200_and_304_is_raised(monkeypatch, status):
    """A 206 is part of a body and a 204 none: neither is this archive."""
    answering(monkeypatch, (status, {"etag": '"x"'}, b"" if status == 204 else b"part"))
    with pytest.raises(httpx.HTTPStatusError) as raised:
        await REAL_CONDITIONAL_GET(URL, NO_VALIDATORS)
    assert static_shared.describe_failure(raised.value) == "HTTPStatusError"


async def test_the_whole_transfer_is_under_its_deadline(monkeypatch):
    async def hangs(_transport, request):
        await asyncio.Event().wait()

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", hangs)
    with pytest.raises(TimeoutError):
        await REAL_CONDITIONAL_GET(URL, NO_VALIDATORS, deadline_s=0.01)


async def test_a_transport_fault_is_raised(monkeypatch):
    answering(monkeypatch, httpx.ConnectError("no route"))
    with pytest.raises(httpx.ConnectError):
        await REAL_CONDITIONAL_GET(URL, NO_VALIDATORS)
