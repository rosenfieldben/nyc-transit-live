"""Release 2, Step 3, the backend half: the page's stamp (the design's 3.7, 4.4 and 6.3, and
"Open at the build" items 17 to 23 and 30).

What is pinned here, each with literal expectations rather than a value read off the code
under test:

  - the stamp: the first 16 hexadecimal digits of a digest, lowercase, made in one place;
  - the twelve static-derived endpoints' headers, all listed in one test, each body byte for
    byte as at fa45da7 (Step 3's fork point), captured there by the same world this file builds:
    NJ Transit's two and AirTrain's, which have named a stamp since Step 3, the subway's, the
    railroads', PATH's and the ferry's two each since Step 4c, and the bus route's, which answers
    fa45da7's headers too;
  - the three stamped endpoints' bodies, byte for byte the fork point's for the committed
    publication and the committed AirTrain file;
  - the bare URL's 200 and a conditional request's bodiless 304, through the real ASGI app and
    its GZipMiddleware, with and without gzip, with a W/ validator and with a list;
  - `g`: live, a generation no longer held, malformed (each with its Cache-Control), and never
    reflected;
  - the same of the other systems' endpoints (Step 4c, items 78 to 80), over real builds;
  - the arrivals board's 409, and the order of its checks;
  - the rows' generation answered for its own `g` while the rows trail the live one (item 32);
  - AlertFeed's stamp, as of each system's last successful fetch, across a swap (item 36), read
    where that system's own response arrived, through the real fetch and the real poll
    (item 37), and a cold start's shape, which names none (item 38);
  - a swap held at the trains poll's await: no response pairs rows of one generation with the
    stamp of the other;
  - item 30's fault: an endpoint answers 200 unstamped under no-cache, logged once.
"""

from __future__ import annotations

import asyncio
import copy
import dataclasses
import gc
import gzip
import hashlib
import json
import logging
import weakref
from pathlib import Path

import httpx
import njt_generations
import pytest
from held_generations import hold
from test_feeds_alerts import _alert_feed
from test_static_builders import KNOWN, TABLES, _build, _write
from test_static_generation import TU, TU_NOW, archive, build

import airtrain_static
import bus_static
import cache
import feeds
import main as app_module
import njt_auth
import njt_static
import pollers
import static_generations
import static_refresh
import static_shared
from feeds import njt as njt_feed

pytestmark = pytest.mark.anyio

# Two contents, so two stamps, written out: A is generation A's, B generation B's.
CONTENT_A = "a1" * 32
CONTENT_B = "b2" * 32
STAMP_A = "a1a1a1a1a1a1a1a1"
STAMP_B = "b2b2b2b2b2b2b2b2"

# The committed publication's content digest (backend/tests/fixtures/njt_gtfs, zipped), and its
# stamp, read at fa45da7 by Release 2's own builder.
FIXTURE_CONTENT = "58032d169ddb74cdcc92130dfbde83ef6920bac0370d7fc9ac8b5e2e74d82cb6"
FIXTURE_STAMP = "58032d169ddb74cd"
# The committed AirTrain file's sha256 (shasum -a 256 data/airtrain_jfk.json) and its stamp.
AIRTRAIN_SHA256 = "171f0e1697d8fa44f63a66a49bf7d735569c74b6cac1433f2cdb374629db53eb"
AIRTRAIN_STAMP = "171f0e1697d8fa44"
AIRTRAIN_FILE = Path(__file__).resolve().parents[2] / "data" / "airtrain_jfk.json"


async def get(path: str, **headers: str) -> httpx.Response:
    """One request through the real ASGI app, GZipMiddleware included. `identity` encoding by
    default, so a body is read as sent; a test that wants gzip asks for it."""
    headers = {"accept-encoding": "identity", **headers}
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://stamp") as client:
        return await client.get(path, headers=headers)


# ---------------------------------------------------------------------------
# The stamp (item 17)
# ---------------------------------------------------------------------------


def test_the_stamp_is_a_digests_first_16_hexadecimal_digits_lowercase():
    assert static_shared.stamp(FIXTURE_CONTENT) == FIXTURE_STAMP
    assert static_shared.stamp(AIRTRAIN_SHA256) == AIRTRAIN_STAMP
    assert static_shared.stamp("ABCDEF0123456789ABCD") == "abcdef0123456789"
    assert static_shared.stamp("0123456789abcdef") == "0123456789abcdef"


@pytest.mark.parametrize(
    "digest",
    [None, "", "0123456789abcde", "test-generation", "gen-b", "0123456789abcdeg", "-" * 64],
    ids=["none", "empty", "fifteen", "words", "short-words", "a-g", "dashes"],
)
def test_no_stamp_is_made_of_what_is_not_a_digest(digest):
    with pytest.raises(ValueError):
        static_shared.stamp(digest)


# ---------------------------------------------------------------------------
# The world: every static-derived endpoint ready, from small literal tables
# ---------------------------------------------------------------------------

SUBWAY_ROUTES = [{"route": "A", "polylines": [[[40.7, -74.0], [40.71, -73.99]]]}]
SUBWAY_STATIONS = {
    "A27": {"name": "42 St-Port Authority Bus Terminal", "lat": 40.757, "lon": -73.99}
}
RAILROAD_ROUTES = {
    "LIRR": [
        {
            "route": "1",
            "name": "Babylon Branch",
            "color": "00985F",
            "text_color": "FFFFFF",
            "polylines": [[[40.7, -73.8], [40.69, -73.6]]],
        }
    ],
    "MNR": [],
}
RAILROAD_STOPS = {"LIRR": {"237": {"name": "Penn Station", "lat": 40.75, "lon": -73.99}}, "MNR": {}}
PATH_STOPS = {"26733": {"id": "26733", "name": "Hoboken", "lat": 40.735, "lon": -74.029}}
PATH_ROUTES = [
    {
        "id": "859",
        "name": "HOB-33",
        "color": "4D92FB",
        "text_color": "FFFFFF",
        "shape": [[[40.7, -74.0]]],
    }
]
FERRY_STOPS = {
    "4": {"id": "4", "name": "Wall St/Pier 11", "lat": 40.703, "lon": -74.006, "wheelchair": True}
}
FERRY_ROUTES = [
    {
        "id": "ER",
        "name": "East River",
        "color": "00839C",
        "text_color": "FFFFFF",
        "shape": [[[40.7, -74.0]]],
    }
]
NJT_STOPS = {
    "105": {"id": "105", "name": "New York Penn Station", "lat": 40.750568, "lon": -73.993519}
}
NJT_ROUTES = [
    {
        "route": "9",
        "name": "Northeast Corridor",
        "short_name": "NEC",
        "color": "EF3E42",
        "text_color": None,
        "polylines": [[[40.75, -73.99], [40.73, -74.16]]],
    }
]
BUS_ROUTE = {"route": "M15", "directions": [[[40.71, -74.0], [40.8, -73.93]]]}


def seed_twelve(setattr_) -> None:
    """Every one of the twelve static-derived endpoints ready. `setattr_` is monkeypatch's
    setattr, so each value is undone at the end of a test. The same world, read at fa45da7,
    gave this file's literals for the bodies of the nine endpoints Step 3 left alone."""
    state = app_module.app.state
    for name, value in (
        ("subway_static_status", "ready"),
        ("railroad_static_status", "ready"),
        ("path_static_status", "ready"),
        ("ferry_static_status", "ready"),
        ("njt_rows_generation", None),
    ):
        setattr_(state, name, value, raising=False)
    generation = njt_generations.from_tables(
        stops=NJT_STOPS, station_routes={"105": ["9"]}, routes=NJT_ROUTES, content=CONTENT_A
    )
    setattr_(state, "static", {"njt": generation}, raising=False)
    hold(
        state,
        subway_static_status="ready",
        subway_routes=SUBWAY_ROUTES,
        subway_stations=SUBWAY_STATIONS,
        subway_station_routes={"A27": ["A"]},
        subway_station_complexes={"A27": "611"},
        railroad_static_status="ready",
        railroad_routes=RAILROAD_ROUTES,
        railroad_stops=RAILROAD_STOPS,
        railroad_station_routes={"LIRR": {"237": ["1"]}},
        path_static_status="ready",
        path_stops=PATH_STOPS,
        path_station_routes={"26733": ["859"]},
        path_routes=PATH_ROUTES,
        ferry_static_status="ready",
        ferry_stops=FERRY_STOPS,
        ferry_station_routes={"4": ["ER"]},
        ferry_routes=FERRY_ROUTES,
        contents={
            "subway": "c3" * 32,
            "railroad_LIRR": "d1" * 32,
            "railroad_MNR": "d2" * 32,
            "path": "e4" * 32,
            "ferry": "f5" * 32,
        },
    )
    payload = airtrain_static.load_airtrain()
    setattr_(state, "airtrain", payload, raising=False)
    sha256 = hashlib.sha256(AIRTRAIN_FILE.read_bytes()).hexdigest()
    setattr_(state, "airtrain_read", (payload, sha256), raising=False)
    setattr_(bus_static, "status", lambda: "ready")
    setattr_(bus_static, "is_partial", lambda: False)
    setattr_(bus_static, "get_route_geometry", lambda route_id: {**BUS_ROUTE, "route": route_id})


@pytest.fixture
def twelve(monkeypatch):
    monkeypatch.setattr(app_module.app.state, "stamped_static_bodies", {}, raising=False)
    seed_twelve(monkeypatch.setattr)


def _seen(response: httpx.Response) -> dict:
    """What a pin compares: the status, the three cache headers, the stamp header and the
    body's bytes (by sha256 and length)."""
    return {
        "status": response.status_code,
        "cache-control": response.headers.get("cache-control"),
        "etag": response.headers.get("etag"),
        "x-static-generations": response.headers.get("x-static-generations"),
        "content-type": response.headers.get("content-type"),
        "sha256": hashlib.sha256(response.content).hexdigest(),
        "length": len(response.content),
    }


# THE TWELVE, as each answers its bare URL in the world above. EVERY sha256 AND LENGTH IS
# fa45da7's, read there with this file's seed_twelve and _seen on 2026-12-13, when the nine but
# NJ Transit's and AirTrain's answered public, max-age=3600 (the bus route, no Cache-Control at
# all) with no validator and no stamp. Eleven name a stamp now and answer those bytes under
# no-cache, with an ETag of the stamp and the body's hash, and the stamp header; the bus route
# still answers as it did there (Step 4d's).
TWELVE = {
    "/api/subway-routes": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"c3c3c3c3c3c3c3c3.9eed6a4a0b0ac174"',
        "x-static-generations": "subway=c3c3c3c3c3c3c3c3",
        "content-type": "application/json",
        "sha256": "9eed6a4a0b0ac17489433022cabe601effeba70d72426f39c59e0be94c733a7f",
        "length": 59,
    },
    "/api/subway-stops": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"c3c3c3c3c3c3c3c3.281fcedf611aa3a0"',
        "x-static-generations": "subway=c3c3c3c3c3c3c3c3",
        "content-type": "application/json",
        "sha256": "281fcedf611aa3a0b9935ffb4309273f90f6258d22bce3f7fd90f9a4bdd0c524",
        "length": 117,
    },
    "/api/railroad-routes": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"d1d1d1d1d1d1d1d1-d2d2d2d2d2d2d2d2.94cda9e7449c6281"',
        "x-static-generations": "railroad_LIRR=d1d1d1d1d1d1d1d1, railroad_MNR=d2d2d2d2d2d2d2d2",
        "content-type": "application/json",
        "sha256": "94cda9e7449c628129b1e5594cfa7751d7d0717b951fb58512f1e217ea98431f",
        "length": 137,
    },
    "/api/railroad-stops": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"d1d1d1d1d1d1d1d1-d2d2d2d2d2d2d2d2.72464eb47d0a726e"',
        "x-static-generations": "railroad_LIRR=d1d1d1d1d1d1d1d1, railroad_MNR=d2d2d2d2d2d2d2d2",
        "content-type": "application/json",
        "sha256": "72464eb47d0a726e81db296ce776996eafafd9bfb9a3270421015563a1a33f64",
        "length": 92,
    },
    "/api/path-stops": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"e4e4e4e4e4e4e4e4.ebdce68e96dc25da"',
        "x-static-generations": "path=e4e4e4e4e4e4e4e4",
        "content-type": "application/json",
        "sha256": "ebdce68e96dc25dad21ac057296144304c2a50352ce5b850b55c1f794daf9dde",
        "length": 77,
    },
    "/api/path-routes": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"e4e4e4e4e4e4e4e4.3faf447f82acd3af"',
        "x-static-generations": "path=e4e4e4e4e4e4e4e4",
        "content-type": "application/json",
        "sha256": "3faf447f82acd3af9981bfa56e0133dd1e651a68fef9dc159af9930a0d36bbc4",
        "length": 94,
    },
    "/api/ferry-stops": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"f5f5f5f5f5f5f5f5.0b123976ef05bced"',
        "x-static-generations": "ferry=f5f5f5f5f5f5f5f5",
        "content-type": "application/json",
        "sha256": "0b123976ef05bcedcb1dc0de1c6d57d6a655a874aab56e485c3e74b5c2840f26",
        "length": 98,
    },
    "/api/ferry-routes": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"f5f5f5f5f5f5f5f5.3d03e937c2d1422d"',
        "x-static-generations": "ferry=f5f5f5f5f5f5f5f5",
        "content-type": "application/json",
        "sha256": "3d03e937c2d1422d9ef4bc54fdf52bdd72472c02bc67f64e3cb1e082024f0f5b",
        "length": 97,
    },
    "/api/bus-route/M15": {
        "status": 200,
        "cache-control": None,
        "etag": None,
        "x-static-generations": None,
        "content-type": "application/json",
        "sha256": "4741d0f273b8eb64b4b96c4f1f6735fa65554b2241c66c345be7f743eacc46fd",
        "length": 60,
    },
    "/api/njt-stops": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"a1a1a1a1a1a1a1a1.8be7c0970df29540"',
        "x-static-generations": "njt=a1a1a1a1a1a1a1a1",
        "content-type": "application/json",
        "sha256": "8be7c0970df295401ecfc016c6fc1b652ad72f6ba6a627d8abf4e950bd78269d",
        "length": 93,
    },
    "/api/njt-routes": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"a1a1a1a1a1a1a1a1.3ca9e048a0b363dc"',
        "x-static-generations": "njt=a1a1a1a1a1a1a1a1",
        "content-type": "application/json",
        "sha256": "3ca9e048a0b363dcf8c3268b097779a300451a9bc892a45bd339a47f3bd74039",
        "length": 143,
    },
    "/api/airtrain": {
        "status": 200,
        "cache-control": "no-cache",
        "etag": '"171f0e1697d8fa44.df4bbbcbaa8fad4d"',
        "x-static-generations": "airtrain=171f0e1697d8fa44",
        "content-type": "application/json",
        "sha256": "df4bbbcbaa8fad4d661c9aa3c7d7ba94f343c01e4cdb2ab8947ffa38b125947c",
        "length": 6548,
    },
}


async def test_the_twelve_static_endpoints_answer_as_listed(twelve):
    """ONE TEST THAT LISTS ALL TWELVE (the brief's 5.1): the eleven that name a stamp answer
    fa45da7's bytes under the new headers, and the bus route header for header as there too.
    Step 3's mutation 12 (_static_endpoint_ready changed for its ten callers) moved the eight
    this listed under max-age; since Step 4c none of them is served through its ready arm."""
    seen = {url: _seen(await get(url)) for url in TWELVE}
    assert seen == TWELVE


# ---------------------------------------------------------------------------
# The three stamped bodies are fa45da7's, for the committed publication and AirTrain file
# ---------------------------------------------------------------------------

# Read at fa45da7 from the committed publication (backend/tests/fixtures/njt_gtfs, built by
# Release 2's builder) and the committed AirTrain file, 2026-12-13.
FORK_BODIES = {
    "/api/njt-stops": ("d40893679392d271e53e1a3856773997312d0e5928bbfb969a93f1bcf8fa7148", 13622),
    "/api/njt-routes": ("7bafa2691b7eaf4f1674c32fb29a43d05fb0a855b78fca650a0620cb98563b5c", 34668),
    "/api/airtrain": ("df4bbbcbaa8fad4d661c9aa3c7d7ba94f343c01e4cdb2ab8947ffa38b125947c", 6548),
}


@pytest.fixture
def committed(tmp_path, monkeypatch):
    """The real app holding the committed publication's generation and the committed AirTrain
    file as the process reads it at startup."""
    state = app_module.app.state
    monkeypatch.setattr(state, "stamped_static_bodies", {}, raising=False)
    generation = build(tmp_path, archive())
    monkeypatch.setattr(state, "static", {"njt": generation}, raising=False)
    monkeypatch.setattr(state, "njt_rows_generation", None, raising=False)
    payload, sha256 = airtrain_static.read_airtrain()
    monkeypatch.setattr(state, "airtrain", payload, raising=False)
    monkeypatch.setattr(state, "airtrain_read", (payload, sha256), raising=False)
    return generation


@pytest.mark.parametrize("path", list(FORK_BODIES))
@pytest.mark.parametrize("query", ["", f"?g={FIXTURE_STAMP}", f"?g={AIRTRAIN_STAMP}", "?g=x"])
async def test_the_three_bodies_are_the_fork_points_bytes_whatever_is_asked(committed, path, query):
    """A request with no `g` returns the same JSON bytes as fa45da7 for the same generation
    (the brief's 5.1), and so does every `g`: what a `g` changes is headers only."""
    assert committed.identity.content == FIXTURE_CONTENT
    response = await get(path + query)
    assert response.status_code == 200
    assert (hashlib.sha256(response.content).hexdigest(), len(response.content)) == FORK_BODIES[
        path
    ]


async def test_the_airtrain_stamp_is_of_the_files_bytes_as_read_at_startup(committed):
    response = await get("/api/airtrain")
    assert response.headers["x-static-generations"] == "airtrain=171f0e1697d8fa44"
    assert response.headers["etag"] == '"171f0e1697d8fa44.df4bbbcbaa8fad4d"'


async def test_the_stamped_answer_validates_against_the_routes_model_as_fastapi_does(monkeypatch):
    """The review round's F6. The stamped path serializes through the route's response field,
    its validation included, so a payload carrying a key the model does not name is served
    without it, byte for byte the body FastAPI's own path sends. The committed file's
    `_provenance` never reaches the route (the loader drops it), so only a payload put in its
    place shows this. Mutation 30 (the validation skipped) serves the extra key."""
    state = app_module.app.state
    monkeypatch.setattr(state, "stamped_static_bodies", {}, raising=False)
    payload, sha256 = airtrain_static.read_airtrain()
    carrying = {**payload, "_provenance": {"leak": "must not appear in the response"}}
    monkeypatch.setattr(state, "airtrain", carrying, raising=False)
    monkeypatch.setattr(state, "airtrain_read", (carrying, sha256), raising=False)
    response = await get("/api/airtrain")
    assert response.status_code == 200
    assert response.headers["x-static-generations"] == f"airtrain={AIRTRAIN_STAMP}", "stamped"
    assert set(response.json()) == {"stations", "routes"}
    assert (hashlib.sha256(response.content).hexdigest(), len(response.content)) == FORK_BODIES[
        "/api/airtrain"
    ]


# ---------------------------------------------------------------------------
# The bare URL: a 200, then a conditional request's bodiless 304 (item 20)
# ---------------------------------------------------------------------------

STAMPED = {
    "/api/njt-stops": ("njt=58032d169ddb74cd", '"58032d169ddb74cd.d40893679392d271"'),
    "/api/njt-routes": ("njt=58032d169ddb74cd", '"58032d169ddb74cd.7bafa2691b7eaf4f"'),
    "/api/airtrain": ("airtrain=171f0e1697d8fa44", '"171f0e1697d8fa44.df4bbbcbaa8fad4d"'),
}


@pytest.mark.parametrize("path", list(STAMPED))
@pytest.mark.parametrize(
    "encoding,validator",
    [
        ("identity", "{etag}"),
        ("gzip", "{etag}"),
        ("identity", "W/{etag}"),
        ("gzip", "W/{etag}"),
        ("identity", '"0000000000000000.0000000000000000", {etag}'),
        ("gzip", 'W/"other", W/{etag}'),
        ("identity", "*"),
    ],
    ids=["plain", "plain-gzip", "weak", "weak-gzip", "list", "weak-list-gzip", "star"],
)
async def test_a_conditional_request_for_the_bare_url_is_a_bodiless_304(
    committed, path, encoding, validator
):
    header, etag = STAMPED[path]
    first = await get(path, **{"accept-encoding": encoding})
    assert first.status_code == 200
    assert first.headers["etag"] == etag
    again = await get(
        path, **{"accept-encoding": encoding, "if-none-match": validator.format(etag=etag)}
    )
    assert again.status_code == 304
    assert again.content == b""
    assert again.headers["etag"] == etag
    assert again.headers["cache-control"] == "no-cache"
    assert again.headers["x-static-generations"] == header
    assert "content-encoding" not in again.headers


@pytest.mark.parametrize("path", list(STAMPED))
async def test_a_validator_that_does_not_match_is_answered_in_full(committed, path):
    _header, etag = STAMPED[path]
    stale = etag.replace(".", ".f")[:-2] + '"'
    response = await get(path, **{"if-none-match": stale})
    assert response.status_code == 200
    assert len(response.content) == FORK_BODIES[path][1]


@pytest.mark.parametrize("path", list(STAMPED))
async def test_gzip_leaves_the_strong_validator_as_it_is(committed, path):
    """MEASURED THROUGH THE REAL APP (item 20): Starlette's GZipMiddleware compresses the body
    of a bare-URL answer, adds Vary: Accept-Encoding, and leaves the strong ETag exactly as the
    route set it, neither weakened nor removed. A 304 is not compressed (above)."""
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://stamp") as client:
        async with client.stream("GET", path, headers={"accept-encoding": "gzip"}) as response:
            raw = b"".join([chunk async for chunk in response.aiter_raw()])
    assert response.headers["content-encoding"] == "gzip"
    assert response.headers["vary"] == "Accept-Encoding"
    assert response.headers["etag"] == STAMPED[path][1]
    assert hashlib.sha256(gzip.decompress(raw)).hexdigest() == FORK_BODIES[path][0]


async def test_two_builds_of_one_archive_whose_bodies_differ_have_two_etags_and_one_stamp(
    monkeypatch,
):
    """The ETag covers the body as well as the publication (3.7): the same archive built by
    code that serves another body is another validator, so a reload after such a deploy is
    answered 200 and not 304. Mutation 13 (the ETag of the stamp alone) gives both one ETag."""
    state = app_module.app.state
    monkeypatch.setattr(state, "stamped_static_bodies", {}, raising=False)
    one = njt_generations.from_tables(stops=NJT_STOPS, content=CONTENT_A)
    renamed = {"105": {**NJT_STOPS["105"], "name": "Penn Station New York"}}
    two = njt_generations.from_tables(stops=renamed, content=CONTENT_A)
    # ONE monkeypatch of the map, then the map changed in place: a second setattr of one
    # app.state name records it as absent under pytest 9.2 (the PR #130 note in test_api.py).
    held = {"njt": one}
    monkeypatch.setattr(state, "static", held, raising=False)
    first = await get("/api/njt-stops")
    held["njt"] = two
    second = await get("/api/njt-stops")
    assert first.headers["x-static-generations"] == second.headers["x-static-generations"]
    assert first.headers["x-static-generations"] == "njt=a1a1a1a1a1a1a1a1"
    for response in (first, second):
        body = hashlib.sha256(response.content).hexdigest()[:16]
        assert response.headers["etag"] == f'"a1a1a1a1a1a1a1a1.{body}"'
    assert second.headers["etag"] != first.headers["etag"]
    # And the first ETag no longer matches: the body it named is not the one served.
    stale = await get("/api/njt-stops", **{"if-none-match": first.headers["etag"]})
    assert stale.status_code == 200
    assert stale.json()[0]["name"] == "Penn Station New York"


async def test_the_body_and_etag_are_made_once_per_generation(committed, monkeypatch):
    """Made once per generation per endpoint, not once per request (item 20)."""
    made = []
    real = cache._make_stamped_body

    def counting(*args, **kwargs):
        made.append(args[0].url.path)
        return real(*args, **kwargs)

    monkeypatch.setattr(cache, "_make_stamped_body", counting)
    for _ in range(3):
        for path in STAMPED:
            assert (await get(path)).status_code == 200
    assert sorted(made) == sorted(STAMPED)


# ---------------------------------------------------------------------------
# `g` (item 19)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "query,cache_control",
    [
        ("", "no-cache"),
        (f"?g={FIXTURE_STAMP}", "public, max-age=3600"),
        ("?g=b2b2b2b2b2b2b2b2", "no-cache"),
        ("?g=58032D169DDB74CD", "no-cache"),
        ("?g=58032d169ddb74", "no-cache"),
        ("?g=58032d169ddb74cd0", "no-cache"),
        ("?g=zz032d169ddb74cd", "no-cache"),
        ("?g=", "no-cache"),
        (f"?g={FIXTURE_STAMP}&g={FIXTURE_STAMP}", "no-cache"),
        (f"?g={FIXTURE_STAMP}-{FIXTURE_STAMP}", "no-cache"),
    ],
    ids=[
        "bare",
        "live",
        "no-longer-held",
        "uppercase",
        "short",
        "long",
        "not-hex",
        "empty",
        "repeated",
        "two-stamps",
    ],
)
@pytest.mark.parametrize("path", ["/api/njt-stops", "/api/njt-routes"])
async def test_each_g_is_answered_with_the_live_generation_under_its_cache_rule(
    committed, path, query, cache_control
):
    """Only the live generation's `g` keeps the hour; every other, malformed or repeated ones
    included, is answered with the live generation under no-cache, its stamp in the header
    (item 19). Mutation 15 (a `g` naming another generation served max-age) fails here."""
    response = await get(path + query)
    assert response.status_code == 200
    assert response.headers["cache-control"] == cache_control
    assert response.headers["x-static-generations"] == "njt=58032d169ddb74cd"
    assert response.headers["etag"] == STAMPED[path][1]
    assert hashlib.sha256(response.content).hexdigest() == FORK_BODIES[path][0]


@pytest.mark.parametrize(
    "query,cache_control",
    [
        ("", "no-cache"),
        (f"?g={AIRTRAIN_STAMP}", "public, max-age=3600"),
        ("?g=58032d169ddb74cd", "no-cache"),
        ("?g=171F0E1697D8FA44", "no-cache"),
        ("?g=", "no-cache"),
    ],
    ids=["bare", "live", "another", "uppercase", "empty"],
)
async def test_airtrains_g(committed, query, cache_control):
    response = await get("/api/airtrain" + query)
    assert response.headers["cache-control"] == cache_control
    assert response.headers["x-static-generations"] == "airtrain=171f0e1697d8fa44"


@pytest.mark.parametrize(
    "asked",
    ["zzzzREFLECTEDzzzz", "b2b2b2b2b2b2b2b2", "%3Cscript%3E"],
    ids=["words", "stamp", "markup"],
)
async def test_g_is_never_reflected(committed, asked):
    """`g` is never reflected into a header or a body (item 19): the header names what the
    server holds, never what was asked."""
    for path in STAMPED:
        response = await get(f"{path}?g={asked}")
        seen = json.dumps(dict(response.headers)) + response.text
        assert "REFLECTED" not in seen
        assert "<script>" not in seen
        if asked == "b2b2b2b2b2b2b2b2":
            assert "b2b2b2b2b2b2b2b2" not in seen


# ---------------------------------------------------------------------------
# States other than ready do not change (item 21)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/njt-stops", "/api/njt-routes"])
@pytest.mark.parametrize("state_name", ["failed", "not-configured"])
async def test_a_load_that_is_not_ready_is_unstamped_and_unvalidated(path, state_name, monkeypatch):
    state = app_module.app.state
    monkeypatch.setattr(state, "static", {}, raising=False)
    monkeypatch.setattr(state, "njt_static_status", state_name, raising=False)
    response = await get(path + "?g=58032d169ddb74cd")
    assert response.status_code == 200
    assert response.json() == []
    assert response.headers["cache-control"] == "no-cache"
    assert "etag" not in response.headers
    assert "x-static-generations" not in response.headers


@pytest.mark.parametrize("path", ["/api/njt-stops", "/api/njt-routes"])
async def test_loading_is_still_a_503(path, monkeypatch):
    state = app_module.app.state
    monkeypatch.setattr(state, "static", {}, raising=False)
    monkeypatch.setattr(state, "njt_static_status", "loading", raising=False)
    response = await get(path)
    assert response.status_code == 503
    assert "etag" not in response.headers
    assert "x-static-generations" not in response.headers


# ---------------------------------------------------------------------------
# Item 30: a fault in the stamp costs no rider anything
# ---------------------------------------------------------------------------


async def test_a_generation_with_no_readable_content_is_served_unstamped(monkeypatch, caplog):
    """The injected fault of item 30: a generation whose `content` is not a digest. Each
    endpoint answers 200 with its body under no-cache, with no stamp and no validator, never a
    500, and the fault is logged at ERROR once per generation, not once per request. Mutation
    24 (the guard removed) answers 500 here."""
    state = app_module.app.state
    monkeypatch.setattr(state, "stamped_static_bodies", {}, raising=False)
    generation = njt_generations.from_tables(
        stops=NJT_STOPS, station_routes={"105": ["9"]}, routes=NJT_ROUTES, content="not a digest"
    )
    monkeypatch.setattr(state, "static", {"njt": generation}, raising=False)
    monkeypatch.setattr(cache, "_LOGGED_FAULTS", {})
    with caplog.at_level(logging.ERROR, logger="main"):
        for _ in range(3):
            stops = await get("/api/njt-stops")
            routes = await get("/api/njt-routes")
            for response in (stops, routes):
                assert response.status_code == 200
                assert response.headers["cache-control"] == "no-cache"
                assert "etag" not in response.headers
                assert "x-static-generations" not in response.headers
    assert stops.json() == [{**NJT_STOPS["105"], "routes": ["9"]}]
    assert routes.json() == NJT_ROUTES
    faults = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert sorted(r.getMessage().split(":")[0] for r in faults) == [
        "/api/njt-routes",
        "/api/njt-stops",
    ]


@pytest.mark.parametrize("where", ["stamp", "body"])
async def test_a_fault_making_the_stamp_or_the_body_is_a_200_unstamped(
    committed, monkeypatch, where
):
    def raises(*_args, **_kwargs):
        raise RuntimeError("injected")

    if where == "stamp":
        monkeypatch.setattr(static_shared, "stamp", raises)
    else:
        monkeypatch.setattr(cache, "_serialized_as_the_route_does", raises)
    monkeypatch.setattr(cache, "_LOGGED_FAULTS", {})
    for path in STAMPED:
        response = await get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"
        assert "etag" not in response.headers
        assert "x-static-generations" not in response.headers
        assert hashlib.sha256(response.content).hexdigest() == FORK_BODIES[path][0]


# ---------------------------------------------------------------------------
# The other systems' static endpoints (Release 2, Step 4c; items 78 to 80)
# ---------------------------------------------------------------------------
#
# Each archive's two publications of test_static_builders', "one" and "two", built by the real
# builders, with two's lines a degree north as well as its names two's, so that every one of
# these endpoints' bodies tells the two apart. A stamp here is the first 16 digits of a digest,
# taken by a slice of this file's and never by static_shared.stamp: edition one's digests are
# test_static_builders' KNOWN, taken outside the code under test.

LIRR, MNR = "railroad_LIRR", "railroad_MNR"
# Endpoint -> the archives it is built from, in the header's order.
PUBLIC = {
    "/api/subway-stops": ("subway",),
    "/api/subway-routes": ("subway",),
    "/api/railroad-stops": (LIRR, MNR),
    "/api/railroad-routes": (LIRR, MNR),
    "/api/path-stops": ("path",),
    "/api/path-routes": ("path",),
    "/api/ferry-stops": ("ferry",),
    "/api/ferry-routes": ("ferry",),
}
SINGLE = [path for path, archives in PUBLIC.items() if len(archives) == 1]
PUBLIC_GROUPS = {
    path: f"{path.removeprefix('/api/').rsplit('-', 1)[0]}_static_status" for path in PUBLIC
}


def known(archive: str) -> str:
    """Edition one's stamp, from the digest taken outside the code under test."""
    return KNOWN[archive, "one"].content[:16]


def named_header(*stamps: tuple[str, str]) -> str:
    return ", ".join(f"{archive}={value}" for archive, value in stamps)


class Public:
    """The real app holding what a test gives it, with the generations it was given."""

    def __init__(self, tmp_path) -> None:
        self.state = app_module.app.state
        self.tmp_path = tmp_path
        self.built: dict[tuple[str, str], object] = {}

    def build(self, archive: str, edition: str = "one", *, again: bool = False):
        """An edition's generation, one object however often it is asked for, or, `again`, a
        second build of the same archive."""
        if again or (archive, edition) not in self.built:
            more = {}
            if edition == "two":
                more["shapes"] = TABLES[archive]("two")["shapes"].replace(",40.", ",41.")
            file = self.tmp_path / f"{archive}-{edition}.zip"
            made = _build(archive, _write(file, archive, edition, **more))
            if again:
                return made
            self.built[archive, edition] = made
        return self.built[archive, edition]

    def hold(self, *archives: str, edition: str = "one") -> None:
        """Assign an edition of each archive as the app does, together."""
        static_generations.assign(
            app_module.app, *(self.build(archive, edition) for archive in archives), now=TU_NOW
        )

    def stamp(self, archive: str, edition: str = "one") -> str:
        """An edition's stamp: one's from outside, two's off its own digest."""
        found = self.build(archive, edition).identity.content[:16]
        assert edition != "one" or found == known(archive)
        assert edition == "one" or found != known(archive)
        return found

    def rows_under(self, archive: str) -> None:
        """Record the archive's live rows as decoded under the generation held now."""
        static_generations.note_rows(app_module.app, archive, self.state.static[archive])

    def bodies(self, path: str) -> int:
        return len(self.state.stamped_static_bodies.get(path, ()))


@pytest.fixture
def public(tmp_path, monkeypatch):
    state = app_module.app.state
    for name, value in {
        "static": {},
        "rows_generations": {},
        "stamped_static_bodies": {},
        **dict.fromkeys(static_generations.GROUPS, "loading"),
    }.items():
        monkeypatch.setattr(state, name, value, raising=False)
    monkeypatch.setattr(cache, "_LOGGED_FAULTS", {})
    return Public(tmp_path)


class _NeverCompared:
    """A generation nothing may compare: its tables are every station and line of an archive."""

    def __eq__(self, other: object) -> bool:
        raise AssertionError("a request compared two generations' tables")

    __hash__ = object.__hash__


def test_an_answers_generations_are_told_apart_by_identity_and_never_by_their_tables():
    """Every request to a stamped endpoint asks whether the answer it holds is still of the
    generations held now, so the question reads which objects they are and nothing inside them.
    Mutant: the tuples compared with ==."""
    lirr, mnr, again = _NeverCompared(), _NeverCompared(), _NeverCompared()
    assert cache._made_from_the_same((lirr, mnr), (lirr, mnr))
    assert not cache._made_from_the_same((lirr, mnr), (lirr, again))
    assert not cache._made_from_the_same((lirr, mnr), (mnr, lirr))
    assert not cache._made_from_the_same((lirr, mnr), (lirr,)), "one system's, and then both"
    assert not cache._made_from_the_same((lirr,), lirr)


@pytest.fixture
def makes(monkeypatch):
    """The path of every stamped answer made, in order."""
    made: list[str] = []
    real = cache._make_stamped_body

    def counting(request, *args, **kwargs):
        made.append(request.url.path)
        return real(request, *args, **kwargs)

    monkeypatch.setattr(cache, "_make_stamped_body", counting)
    return made


def _etag(g: str, body: bytes) -> str:
    return f'"{g}.{hashlib.sha256(body).hexdigest()[:16]}"'


@pytest.mark.parametrize("path", PUBLIC)
async def test_a_public_endpoints_urls_each_answer_under_their_own_rule(public, path):
    """Item 78, as items 19 and 20 have it for NJ Transit's: the bare URL under no-cache with a
    validator and the stamps; the URL that names what is live the same bytes under max-age; any
    other `g` the live answer under no-cache, none of it reflected; and a bodiless 304 to the
    validator on each. Mutants: a `g` reflected; the ETag of the stamp alone; any `g` kept."""
    archives = PUBLIC[path]
    public.hold(*archives)
    stamps = [(archive, known(archive)) for archive in archives]
    g = "-".join(value for _, value in stamps)
    bare = await get(path)
    assert bare.status_code == 200 and len(bare.json()) > 0
    assert bare.headers["cache-control"] == "no-cache"
    assert bare.headers["x-static-generations"] == named_header(*stamps)
    assert bare.headers["etag"] == _etag(g, bare.content)
    asked = {
        "": "no-cache",
        f"?g={g}": "public, max-age=3600",
        f"?g={STAMP_B}": "no-cache",
        f"?g={g.upper()}": "no-cache",
        f"?g={g[:-1]}": "no-cache",
        f"?g={g}-{g}": "no-cache",
        f"?g={g}&g={g}": "no-cache",
        "?g=": "no-cache",
        "?g=zzREFLECTEDzz": "no-cache",
    }
    for query, cache_control in asked.items():
        answer = await get(path + query)
        assert answer.status_code == 200
        assert answer.content == bare.content, query
        assert answer.headers["cache-control"] == cache_control, query
        for name in ("etag", "x-static-generations", "content-type"):
            assert answer.headers[name] == bare.headers[name], query
        assert STAMP_B not in str(dict(answer.headers)) + answer.text
        assert "REFLECTED" not in str(dict(answer.headers)) + answer.text
        for validator in (bare.headers["etag"], f"W/{bare.headers['etag']}"):
            again = await get(path + query, **{"if-none-match": validator})
            assert (again.status_code, again.content) == (304, b"")
            assert again.headers["cache-control"] == cache_control
            assert again.headers["etag"] == bare.headers["etag"]
            assert again.headers["x-static-generations"] == named_header(*stamps)
    moved = await get(path, **{"if-none-match": f'"{g}.{"0" * 16}"'})
    assert moved.status_code == 200 and moved.content == bare.content


@pytest.mark.parametrize("path", PUBLIC)
async def test_a_public_endpoints_body_is_made_once_for_a_generation(public, makes, path):
    public.hold(*PUBLIC[path])
    for query in ("", "?g=x", "", f"?g={'-'.join(known(a) for a in PUBLIC[path])}", ""):
        assert (await get(path + query)).status_code == 200
    assert makes == [path]
    assert public.bodies(path) == 1
    public.hold(PUBLIC[path][-1], edition="two")
    for _ in range(3):
        assert (await get(path)).status_code == 200
    assert makes == [path] * 2
    assert public.bodies(path) == 1, "the replaced generation's answer is let go"


@pytest.mark.parametrize("path", PUBLIC)
async def test_an_answer_kept_keeps_no_replaced_generation_alive(public, path):
    """Item 79's last words, for one archive and for two: the answer is held, what it was made
    from is not. The builder's own references are dropped first."""
    archives = PUBLIC[path]
    public.hold(*archives)
    assert (await get(path)).status_code == 200
    gone = [weakref.ref(public.state.static[archive]) for archive in archives]
    public.built.clear()
    public.hold(*archives, edition="two")
    gc.collect()
    assert [ref() for ref in gone] == [None] * len(archives)
    assert public.bodies(path) == 1, "its answer is still there, until the next request"
    assert (await get(path)).headers["x-static-generations"] == named_header(
        *((archive, public.stamp(archive, "two")) for archive in archives)
    )
    assert public.bodies(path) == 1


@pytest.mark.parametrize("path", SINGLE)
async def test_a_public_rows_g_is_the_rows_generations_tables_while_they_trail(public, makes, path):
    """Item 80, as item 32 has it for NJ Transit's. The rows decoded under one, two promoted: the
    rows' `g` is answered with one's tables, stamps and ETag under no-cache, and a 304 to that
    validator; the bare URL and two's `g` are two's; six alternating requests remake neither;
    and once the rows move on, one's `g` is any other `g` and its answer is dropped. Mutants:
    the rows' `g` answered with the live tables; the rows' `g` keeping the hour."""
    (archive,) = PUBLIC[path]
    public.hold(archive)
    public.rows_under(archive)
    was = await get(path)
    public.hold(archive, edition="two")
    one, two = known(archive), public.stamp(archive, "two")
    for _ in range(3):
        rows, bare = await get(f"{path}?g={one}"), await get(path)
        assert rows.content == was.content != bare.content
        assert rows.headers["cache-control"] == "no-cache"
        assert rows.headers["x-static-generations"] == f"{archive}={one}"
        assert rows.headers["etag"] == was.headers["etag"] == _etag(one, was.content)
        assert bare.headers["x-static-generations"] == f"{archive}={two}"
        assert bare.headers["etag"] == _etag(two, bare.content)
        assert bare.headers["cache-control"] == "no-cache"
    assert makes == [path] * 2 and public.bodies(path) == 2
    kept = await get(f"{path}?g={two}")
    assert kept.headers["cache-control"] == "public, max-age=3600"
    assert kept.content == bare.content
    for g, etag, status in (
        (one, was.headers["etag"], 304),
        (one, bare.headers["etag"], 200),
        (two, was.headers["etag"], 200),
    ):
        assert (await get(f"{path}?g={g}", **{"if-none-match": etag})).status_code == status
    # A repeated rows' `g` is not one `g`.
    assert (await get(f"{path}?g={one}&g={one}")).content == bare.content

    public.rows_under(archive)
    moved_on = await get(f"{path}?g={one}")
    assert moved_on.content == bare.content
    assert moved_on.headers["x-static-generations"] == f"{archive}={two}"
    assert moved_on.headers["cache-control"] == "no-cache"
    assert public.bodies(path) == 1 and makes == [path] * 2


@pytest.mark.parametrize("path", [path for path in SINGLE if path.endswith("-routes")])
async def test_a_publication_that_draws_no_line_is_named_like_any_other(public, path):
    """A generation held with no route, which its stops alone make ready: [] with its stamp and
    its validator, revalidated at the bare URL and kept at the one that names it, where before
    Step 4c PATH's and the ferry's were an unnamed [] under no-cache. The page takes an answer
    that names a stamp though it is empty, and asks again after one that names none."""
    (archive,) = PUBLIC[path]
    public.hold(archive)
    held = public.state.static[archive]
    static_generations.assign(app_module.app, dataclasses.replace(held, routes=[]), now=TU_NOW)
    bare, kept = await get(path), await get(f"{path}?g={known(archive)}")
    assert bare.json() == kept.json() == []
    assert bare.headers["x-static-generations"] == f"{archive}={known(archive)}"
    assert bare.headers["etag"] == kept.headers["etag"] == _etag(known(archive), b"[]")
    assert bare.headers["cache-control"] == "no-cache"
    assert kept.headers["cache-control"] == "public, max-age=3600"


RAILROADS = [path for path, archives in PUBLIC.items() if archives == (LIRR, MNR)]


@pytest.mark.parametrize("path", RAILROADS)
@pytest.mark.parametrize("alone", [LIRR, MNR])
async def test_a_railroad_answer_names_the_systems_it_was_built_from(public, makes, path, alone):
    """Item 79. With one system held the header names that one and the `g` is its one stamp;
    with the other assigned beside it, both, in the header's order whichever came first, joined
    by a hyphen: a new URL, and the one-system `g` is then any other `g`. Each answer is made
    once for the generations it was built from. Mutant: one named where two are held."""
    system = alone.removeprefix("railroad_")
    public.hold(alone)
    first = await get(path)
    assert {row["system"] for row in first.json()} == {system}
    assert first.headers["x-static-generations"] == f"{alone}={known(alone)}"
    assert first.headers["etag"] == _etag(known(alone), first.content)
    kept = await get(f"{path}?g={known(alone)}")
    assert kept.headers["cache-control"] == "public, max-age=3600"

    other = {LIRR: MNR, MNR: LIRR}[alone]
    public.hold(other)
    pair = f"{known(LIRR)}-{known(MNR)}"
    both = await get(path)
    assert [row["system"] for row in both.json()] == sorted(
        (row["system"] for row in both.json()), key=["LIRR", "MNR"].index
    )
    assert {row["system"] for row in both.json()} == {"LIRR", "MNR"}
    assert both.headers["x-static-generations"] == named_header(
        (LIRR, known(LIRR)), (MNR, known(MNR))
    )
    assert both.headers["etag"] == _etag(pair, both.content)
    for g, cache_control in (
        (pair, "public, max-age=3600"),
        (known(alone), "no-cache"),
        (f"{known(MNR)}-{known(LIRR)}", "no-cache"),
    ):
        answer = await get(f"{path}?g={g}")
        assert answer.content == both.content
        assert answer.headers["cache-control"] == cache_control
    assert makes == [path] * 2 and public.bodies(path) == 1


@pytest.mark.parametrize("path", RAILROADS)
@pytest.mark.parametrize("swapped", [LIRR, MNR])
async def test_a_railroad_g_does_not_outlive_either_systems_swap(public, path, swapped):
    """Item 79: the `g` names both, so a swap of either makes it another generation's, answered
    with the live tables under no-cache. Mutant: a `g` that survives the other system's swap."""
    public.hold(LIRR, MNR)
    was = await get(path)
    old = f"{known(LIRR)}-{known(MNR)}"
    public.hold(swapped, edition="two")
    now = {LIRR: known(LIRR), MNR: known(MNR), swapped: public.stamp(swapped, "two")}
    g = f"{now[LIRR]}-{now[MNR]}"
    for asked, cache_control in ((old, "no-cache"), (g, "public, max-age=3600"), ("", "no-cache")):
        answer = await get(path + (f"?g={asked}" if asked else ""))
        assert answer.headers["cache-control"] == cache_control, asked
        assert answer.headers["x-static-generations"] == named_header(*now.items())
        assert answer.headers["etag"] == _etag(g, answer.content) != was.headers["etag"]
        assert answer.content != was.content


@pytest.mark.parametrize("path", RAILROADS)
@pytest.mark.parametrize("trailing", [LIRR, MNR])
async def test_a_railroad_rows_g_is_made_system_by_system(public, makes, path, trailing):
    """Item 80. One system's rows trail its swap; the other's are recorded under the live one, or
    not recorded at all (its feed has decoded nothing): the rows' `g` names the first's old
    generation and the second's live one, and is answered with exactly those tables, under
    no-cache. Mutant: the rows' `g` refused where one system's rows are recorded nowhere."""
    beside = {LIRR: MNR, MNR: LIRR}[trailing]
    public.hold(LIRR, MNR)
    was = await get(path)
    public.rows_under(trailing)
    public.hold(trailing, edition="two")
    live = await get(path)
    old = f"{known(LIRR)}-{known(MNR)}"
    for recorded in (False, True):
        if recorded:
            public.rows_under(beside)
        for _ in range(2):
            rows = await get(f"{path}?g={old}")
            assert rows.content == was.content != live.content
            assert rows.headers["x-static-generations"] == was.headers["x-static-generations"]
            assert rows.headers["etag"] == was.headers["etag"]
            assert rows.headers["cache-control"] == "no-cache"
            assert (await get(path)).content == live.content
    assert makes == [path] * 2 and public.bodies(path) == 2
    # The other system is swapped too, and has no rows of its own schedule to trail by: the
    # rows' `g` moves with it.
    public.hold(beside, edition="two")
    public.rows_under(beside)
    assert (await get(f"{path}?g={old}")).content == (await get(path)).content
    mixed = {trailing: known(trailing), beside: public.stamp(beside, "two")}
    answer = await get(f"{path}?g={mixed[LIRR]}-{mixed[MNR]}")
    assert answer.headers["x-static-generations"] == named_header(
        (LIRR, mixed[LIRR]), (MNR, mixed[MNR])
    )
    assert answer.headers["cache-control"] == "no-cache"
    assert public.bodies(path) == 2
    public.rows_under(trailing)
    assert (await get(f"{path}?g={old}")).headers["cache-control"] == "no-cache"
    assert public.bodies(path) == 1


@pytest.mark.parametrize("path", RAILROADS)
@pytest.mark.parametrize("alone", [LIRR, MNR])
async def test_a_lone_railroads_rows_g_is_its_one_stamp(public, makes, path, alone):
    """Items 80 and 97. One railroad is held, its archive swapped while its rows trail: the rows'
    `g` is its one stamp, and is answered with the rows' tables under no-cache. A page that knows
    one railroad's schedule asks by exactly that."""
    public.hold(alone)
    was = await get(path)
    public.rows_under(alone)
    public.hold(alone, edition="two")
    live = await get(path)
    assert live.content != was.content
    for _ in range(2):
        rows = await get(f"{path}?g={known(alone)}")
        assert rows.content == was.content
        assert rows.headers["x-static-generations"] == f"{alone}={known(alone)}"
        assert rows.headers["etag"] == was.headers["etag"]
        assert rows.headers["cache-control"] == "no-cache"
    assert makes == [path] * 2 and public.bodies(path) == 2


@pytest.mark.parametrize("path", PUBLIC)
async def test_two_builds_of_one_public_archive_are_two_answers_under_one_stamp(
    public, monkeypatch, path
):
    """The ETag covers the body (3.7), and an answer is told apart by the generation and not by
    its stamp (item 79). A second build of one archive whose tables differ is another body and
    another validator under the same `g`. Mutant: an ETag of the stamp alone."""
    archives = PUBLIC[path]
    public.hold(*archives)
    first = await get(path)
    archive = archives[0]
    again = public.build(archive, again=True)
    table = {"stops": "stations" if archive == "subway" else "stops", "routes": "routes"}[
        path.rsplit("-", 1)[1]
    ]
    changed = copy.deepcopy(getattr(again, table))
    if isinstance(changed, dict):
        next(iter(changed.values()))["lat"] = 1.25
    else:
        changed[0]["polylines" if "polylines" in changed[0] else "shape"] = [[[1.25, 2.5]] * 2]
    static_generations.assign(
        app_module.app, dataclasses.replace(again, **{table: changed}), now=TU_NOW
    )
    second = await get(path)
    assert "1.25" in second.text and "1.25" not in first.text
    assert second.headers["x-static-generations"] == first.headers["x-static-generations"]
    assert (
        second.headers["etag"]
        == _etag("-".join(known(a) for a in archives), second.content)
        != first.headers["etag"]
    )
    stale = await get(path, **{"if-none-match": first.headers["etag"]})
    assert stale.status_code == 200 and stale.content == second.content


@pytest.mark.parametrize("path", PUBLIC)
@pytest.mark.parametrize("where", ["content", "stamp", "body", "rows"])
async def test_a_fault_in_a_public_stamp_costs_the_stamp_and_nothing_else(
    public, monkeypatch, caplog, path, where
):
    """Item 30 for these: the body the route always returned, under no-cache with no stamp and no
    validator, logged at ERROR once for the generations and not once a request. A fault in the
    ROWS' answer alone serves the live one, as any other `g` is."""
    archives = PUBLIC[path]
    public.hold(*archives)
    good = await get(path)
    public.state.stamped_static_bodies.clear()
    if where in ("content", "rows"):
        held = public.state.static[archives[-1]]
        broken = dataclasses.replace(
            held, identity=dataclasses.replace(held.identity, content="not a digest")
        )
        if where == "content":
            public.state.static[archives[-1]] = broken
        else:
            static_generations.note_rows(app_module.app, archives[-1], broken)
    else:

        def raises(*_args, **_kwargs):
            raise RuntimeError("injected")

        name = {"stamp": (static_shared, "stamp"), "body": (cache, "_serialized_as_the_route_does")}
        monkeypatch.setattr(*name[where], raises)
    with caplog.at_level(logging.ERROR, logger="main"):
        for _ in range(3):
            answer = await get(f"{path}?g={STAMP_B}")
            assert answer.status_code == 200
            assert answer.content == good.content
            assert answer.headers["cache-control"] == "no-cache"
            named = {"etag", "x-static-generations"} & set(answer.headers)
            assert named == ({"etag", "x-static-generations"} if where == "rows" else set())
    faults = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(faults) == 1 and faults[0].startswith(path)


@pytest.mark.parametrize("path", PUBLIC)
@pytest.mark.parametrize("where", ["stamp", "body"])
async def test_a_rows_answer_that_cannot_be_made_is_answered_by_the_live_one(
    public, monkeypatch, caplog, path, where
):
    """Items 30 and 32: the rows' own `g`, asked while their generation's stamp or its body cannot
    be made, is any other `g`: the live answer whole, under no-cache with the live stamp, and never
    a 500; logged at ERROR once for the generation. Mutant: the fault let out of _rows_answer."""
    archives = PUBLIC[path]
    public.hold(*archives)
    for held in archives:
        public.rows_under(held)
    rows_g = "-".join(known(held) for held in archives)
    public.hold(*archives, edition="two")
    live = await get(path)
    real = {"stamp": static_shared.stamp, "body": cache._serialized_as_the_route_does}[where]
    old = {public.build(held).identity.content for held in archives}

    def faulty(*args):
        # The live answer is made already, so any body made now is the rows'.
        if where == "body" or args[0] in old:
            raise RuntimeError("injected")
        return real(*args)

    module, name = {
        "stamp": (static_shared, "stamp"),
        "body": (cache, "_serialized_as_the_route_does"),
    }[where]
    monkeypatch.setattr(module, name, faulty)
    with caplog.at_level(logging.ERROR, logger="main"):
        for _ in range(3):
            answer = await get(f"{path}?g={rows_g}")
            assert answer.status_code == 200
            assert answer.content == live.content
            assert answer.headers["cache-control"] == "no-cache"
            for header in ("etag", "x-static-generations"):
                assert answer.headers[header] == live.headers[header]
    faults = [r.getMessage() for r in caplog.records if r.levelno == logging.ERROR]
    assert len(faults) == 1 and faults[0].startswith(f"{path} (the rows' generation)")


def test_a_fault_in_one_archives_stamp_is_logged_once_for_it_where_an_answer_names_several(
    public, caplog
):
    """Item 30 for the two answers that name several archives, the railroads' envelope and
    AlertFeed: each archive's fault is a line of its own, once for its generation, however many
    answers follow. Under one name for the two, each fault would forget the other's and both would
    be logged at every request. Mutants: the archive left out of either name."""
    public.hold(LIRR, MNR)
    for system in (LIRR, MNR):
        held = public.state.static[system]
        public.state.static[system] = dataclasses.replace(
            held, identity=dataclasses.replace(held.identity, content="not a digest")
        )
        public.rows_under(system)
    readers = pollers._alert_stamp_readers(public.state)
    with caplog.at_level(logging.ERROR, logger="main"):
        for _ in range(3):
            assert static_generations.rows_stamps(public.state, "/api/railroads", LIRR, MNR) is None
            assert readers["LIRR"]() is None and readers["MNR"]() is None
    named = [record.getMessage().split(":")[0] for record in caplog.records]
    assert sorted(named) == [
        f"/api/{of} ({system})" for of in ("alerts", "railroads") for system in (LIRR, MNR)
    ]


@pytest.mark.parametrize("path", PUBLIC)
async def test_a_public_endpoint_that_is_not_ready_answers_as_it_always_has(public, path):
    """Item 21: a 503 while its group loads, and [] under no-cache where its load failed, neither
    with a stamp or a validator, whatever is asked."""
    for stored, status, cache_control in (("loading", 503, None), ("failed", 200, "no-cache")):
        setattr(public.state, PUBLIC_GROUPS[path], stored)
        for query in ("", f"?g={STAMP_A}"):
            answer = await get(path + query)
            assert answer.status_code == status
            assert answer.headers.get("cache-control") == cache_control
            assert not {"etag", "x-static-generations"} & set(answer.headers)
            if status == 200:
                assert answer.json() == []


# ---------------------------------------------------------------------------
# The live envelopes and the board (items 22 and 23)
# ---------------------------------------------------------------------------


def _generation_b(a: njt_static.NjtGeneration) -> njt_static.NjtGeneration:
    """Generation B: A with every station id naming another station (the names rotated one
    place, as 2026-11-03's renumbering made 101 of 172 ids do, ledger:610), Hoboken's id 63
    gone, and its own content."""
    ids = sorted(a.stops)
    names = [a.stops[i]["name"] for i in ids]
    stops = {
        i: {**a.stops[i], "name": names[(n + 1) % len(ids)]} for n, i in enumerate(ids) if i != "63"
    }
    return njt_static.NjtGeneration(
        identity=static_shared.ArchiveIdentity(**{**vars(a.identity), "content": CONTENT_B}),
        stops=stops,
        station_routes=a.station_routes,
        routes=a.routes,
        trips=a.trips,
        lines=a.lines,
        stop_schedule=a.stop_schedule,
        calendar=a.calendar,
    )


@pytest.fixture
def rows_world(tmp_path, monkeypatch):
    """The real app holding generation A (the committed publication, content CONTENT_A), the
    trains poll answered with the committed capture through the real fetch and decode."""
    state = app_module.app.state
    a = build(tmp_path, archive())
    a = njt_static.NjtGeneration(
        **{
            **vars(a),
            "identity": static_shared.ArchiveIdentity(**{**vars(a.identity), "content": CONTENT_A}),
        }
    )
    for name, value in (
        ("static", {"njt": a}),
        ("njt_static_status", "ready"),
        ("njt_rows_generation", None),
        ("njt_trip_update_body", None),
        ("njt_arrivals", {}),
        ("njt_feed_health", None),
        ("njt_behind_run", None),
        ("njt_miss_run", None),
        ("njt_stop_run", None),
        ("poll_wake", asyncio.Event()),
        ("feed_cache", {name: app_module._fresh_entry() for name, _ in pollers.FEED_REFRESHERS}),
        ("alerts_cache", app_module._fresh_alerts_entry()),
        ("static_refresh", None),
        ("stamped_static_bodies", {}),
    ):
        monkeypatch.setattr(state, name, value, raising=False)
    monkeypatch.setattr(app_module.time, "time", lambda: TU_NOW)

    async def post(url, form=None, **_kwargs):
        assert url == njt_feed.NJT_TU_URL
        return TU

    monkeypatch.setattr(njt_auth, "njt_post", post)
    monkeypatch.setattr(app_module, "fetch_njt_trains", njt_feed.fetch_njt_trains)
    return a


async def test_the_envelopes_name_the_rows_generation(rows_world):
    await pollers._refresh_njt(app_module.app, None)
    trains = await get("/api/njt-trains")
    assert trains.json()["static_generations"] == {"njt": STAMP_A}
    stop_id = next(iter(app_module.app.state.njt_arrivals))
    board = await get(f"/api/njt-arrivals/{stop_id}")
    assert board.json()["static_generations"] == {"njt": STAMP_A}


async def test_the_board_answers_g(rows_world):
    """Item 23. Generation A's rows; a board asked with A's stamp is served, with no `g` is
    served exactly as before this step, and with any other `g` is 409, no-store, the rows'
    stamp in the header, a fixed sentence and no row. Mutation 16 (the `g` check dropped)
    serves the 409s here as 200s."""
    await pollers._refresh_njt(app_module.app, None)
    stop_id = "105"
    assert stop_id in app_module.app.state.njt_arrivals
    bare = await get(f"/api/njt-arrivals/{stop_id}")
    live = await get(f"/api/njt-arrivals/{stop_id}?g={STAMP_A}")
    assert bare.status_code == live.status_code == 200
    assert bare.json()["arrivals"] == live.json()["arrivals"]
    assert len(live.json()["arrivals"]) == len(app_module.app.state.njt_arrivals[stop_id])
    for asked in (STAMP_B, STAMP_A.upper(), STAMP_A[:15], "", f"{STAMP_A}&g={STAMP_A}"):
        stale = await get(f"/api/njt-arrivals/{stop_id}?g={asked}")
        assert stale.status_code == 409, asked
        assert stale.headers["cache-control"] == "no-store"
        assert stale.headers["x-static-generations"] == "njt=a1a1a1a1a1a1a1a1"
        # The sentence is true whichever side is newer: STAMP_B here is newer than the rows.
        assert stale.json() == {
            "detail": "This board's stop id is from an NJ Transit schedule other than the one "
            "the server's departures were decoded under."
        }


async def test_an_id_the_new_table_gave_another_station_is_stale_never_that_stations_board(
    rows_world,
):
    """2026-11-03's case. A tab holding A's table asks for an id that, once the trains decode
    under B, names another station: 409 under A's stamp, never a 200 under the other station's
    name. The same id under B's stamp is B's station's board."""
    a = rows_world
    await pollers._refresh_njt(app_module.app, None)
    b = static_refresh.assign_njt(app_module.app, _generation_b(a), now=TU_NOW)
    # Before the next decode the rows are still A's: A's stamp is current, B's is not.
    assert (await get(f"/api/njt-arrivals/105?g={STAMP_A}")).json()["stop_name"] == a.stops["105"][
        "name"
    ]
    assert (await get(f"/api/njt-arrivals/105?g={STAMP_B}")).status_code == 409
    await pollers._refresh_njt(app_module.app, None)
    assert app_module.app.state.njt_rows_generation is b
    assert a.stops["105"]["name"] != b.stops["105"]["name"]
    old = await get(f"/api/njt-arrivals/105?g={STAMP_A}")
    assert old.status_code == 409
    assert old.headers["x-static-generations"] == "njt=b2b2b2b2b2b2b2b2"
    assert "stop_name" not in old.json()
    new = await get(f"/api/njt-arrivals/105?g={STAMP_B}")
    assert new.status_code == 200
    assert new.json()["stop_name"] == b.stops["105"]["name"]


async def test_an_id_gone_from_the_new_table(rows_world):
    """Hoboken's 63, gone from B: 409 under A's stamp (the check comes before the 404), and
    404 under B's or with no `g`."""
    a = rows_world
    await pollers._refresh_njt(app_module.app, None)
    static_refresh.assign_njt(app_module.app, _generation_b(a), now=TU_NOW)
    await pollers._refresh_njt(app_module.app, None)
    assert (await get(f"/api/njt-arrivals/63?g={STAMP_A}")).status_code == 409
    assert (await get(f"/api/njt-arrivals/63?g={STAMP_B}")).status_code == 404
    assert (await get("/api/njt-arrivals/63")).status_code == 404


async def test_the_never_filled_503_comes_before_g(rows_world):
    assert (await get(f"/api/njt-arrivals/105?g={STAMP_B}")).status_code == 503


# ---------------------------------------------------------------------------
# The rows' generation, answered for its own `g` while the rows trail (item 32)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("path", ["/api/njt-stops", "/api/njt-routes"])
async def test_the_rows_g_is_the_rows_generation_while_the_rows_trail(rows_world, path):
    """Item 32 (F1's ruling). Rows decoded under A, B promoted: the `g` of A, the generation the
    rows were decoded under, is answered with A's tables, A's stamp in the header, A's own ETag
    and no-cache, and a bodiless 304 for A's ETag. The bare URL and B's `g` answer exactly as
    before in that world, and a board asked with A's `g` is A's. Once the next decode moves the
    rows to B, A's `g` is any other `g`: B under no-cache. Mutations 37 to 42 fail here."""
    a = rows_world
    await pollers._refresh_njt(app_module.app, None)
    while_a = await get(path)  # A live and the rows' own: what A's tables are, as served
    assert while_a.headers["x-static-generations"] == "njt=a1a1a1a1a1a1a1a1"
    assert while_a.headers["etag"].startswith('"a1a1a1a1a1a1a1a1.')
    static_refresh.assign_njt(app_module.app, _generation_b(a), now=TU_NOW)
    assert app_module.app.state.njt_rows_generation is a

    rows = await get(f"{path}?g={STAMP_A}")
    assert rows.status_code == 200
    assert rows.headers["cache-control"] == "no-cache"
    assert rows.headers["x-static-generations"] == "njt=a1a1a1a1a1a1a1a1"
    assert rows.headers["etag"] == while_a.headers["etag"]
    assert rows.content == while_a.content
    revalidated = await get(f"{path}?g={STAMP_A}", **{"if-none-match": while_a.headers["etag"]})
    assert revalidated.status_code == 304
    assert revalidated.content == b""
    assert revalidated.headers["cache-control"] == "no-cache"
    assert revalidated.headers["x-static-generations"] == "njt=a1a1a1a1a1a1a1a1"
    assert revalidated.headers["etag"] == while_a.headers["etag"]

    # The bare URL and the live `g` are unchanged in that world: B's, each under its rule.
    bare = await get(path)
    live = await get(f"{path}?g={STAMP_B}")
    for response, cache_control in ((bare, "no-cache"), (live, "public, max-age=3600")):
        assert response.status_code == 200
        assert response.headers["cache-control"] == cache_control
        assert response.headers["x-static-generations"] == "njt=b2b2b2b2b2b2b2b2"
        assert response.headers["etag"].startswith('"b2b2b2b2b2b2b2b2.')
    assert bare.headers["etag"] == live.headers["etag"] != while_a.headers["etag"]
    # The bare URL's validator is B's alone: A's is answered in full.
    assert (await get(path, **{"if-none-match": while_a.headers["etag"]})).status_code == 200
    if path == "/api/njt-stops":
        # B gave A's ids other names (_generation_b): the two bodies differ in what a rider reads.
        assert bare.content != while_a.content
        assert {s["id"]: s["name"] for s in rows.json()}["105"] == a.stops["105"]["name"]
        assert {s["id"]: s["name"] for s in bare.json()}["105"] != a.stops["105"]["name"]

    # A board asked with the rows' `g` is the rows' generation's board.
    board = await get(f"/api/njt-arrivals/105?g={STAMP_A}")
    assert board.status_code == 200
    assert board.json()["stop_name"] == a.stops["105"]["name"]
    assert board.json()["static_generations"] == {"njt": STAMP_A}

    # The next decode moves the rows to B: A's `g` is now any other `g`, B under no-cache.
    await pollers._refresh_njt(app_module.app, None)
    moved_on = await get(f"{path}?g={STAMP_A}")
    assert moved_on.status_code == 200
    assert moved_on.headers["cache-control"] == "no-cache"
    assert moved_on.headers["x-static-generations"] == "njt=b2b2b2b2b2b2b2b2"
    assert moved_on.headers["etag"] == bare.headers["etag"]
    assert moved_on.content == bare.content


@pytest.mark.parametrize("path", ["/api/njt-stops", "/api/njt-routes"])
async def test_one_stamp_held_twice_is_the_live_ones(rows_world, path):
    """Where the rows' generation and the live one carry one stamp (a republication of the same
    bytes), the request is the live one's: its body, under public, max-age=3600."""
    a = rows_world
    await pollers._refresh_njt(app_module.app, None)
    again = njt_static.NjtGeneration(**{**vars(_generation_b(a)), "identity": a.identity})
    static_refresh.assign_njt(app_module.app, again, now=TU_NOW)
    assert app_module.app.state.njt_rows_generation is a
    response = await get(f"{path}?g={STAMP_A}")
    assert response.headers["cache-control"] == "public, max-age=3600"
    assert response.headers["x-static-generations"] == "njt=a1a1a1a1a1a1a1a1"
    assert response.content == (await get(path)).content
    if path == "/api/njt-stops":
        assert {s["id"]: s["name"] for s in response.json()}["105"] == again.stops["105"]["name"]


async def test_alternating_requests_make_two_bodies_per_endpoint(rows_world, monkeypatch):
    """The body and ETag are made once per generation per endpoint with both in play: six
    requests alternating between the rows' `g` and the bare URL make two bodies per endpoint,
    and an answer made for a generation no longer held is dropped once the rows move on.
    Mutation 43 (the body remade on each alternation) makes six."""
    a = rows_world
    await pollers._refresh_njt(app_module.app, None)
    static_refresh.assign_njt(app_module.app, _generation_b(a), now=TU_NOW)
    made = []
    real = cache._make_stamped_body

    def counting(*args, **kwargs):
        made.append(args[0].url.path)
        return real(*args, **kwargs)

    monkeypatch.setattr(cache, "_make_stamped_body", counting)
    for path in ("/api/njt-stops", "/api/njt-routes"):
        for query in (f"?g={STAMP_A}", "", f"?g={STAMP_A}", "", f"?g={STAMP_A}", ""):
            assert (await get(path + query)).status_code == 200
    assert sorted(made) == ["/api/njt-routes"] * 2 + ["/api/njt-stops"] * 2
    # The rows' answer, first made here while B was live, is A's tables: stop 105 named as A's
    # generation names it, and the bare URL's (B's) names it otherwise (the confirmation pass's
    # mutant, B's tables under A's stamp, passed this file whole without it).
    rows_names = {s["id"]: s["name"] for s in (await get(f"/api/njt-stops?g={STAMP_A}")).json()}
    bare_names = {s["id"]: s["name"] for s in (await get("/api/njt-stops")).json()}
    assert rows_names["105"] == a.stops["105"]["name"]
    assert bare_names["105"] != a.stops["105"]["name"]
    bodies = app_module.app.state.stamped_static_bodies
    assert {path: len(held) for path, held in bodies.items()} == {
        "/api/njt-stops": 2,
        "/api/njt-routes": 2,
    }
    await pollers._refresh_njt(app_module.app, None)
    for path in ("/api/njt-stops", "/api/njt-routes"):
        assert (await get(path)).status_code == 200
    assert {path: len(held) for path, held in bodies.items()} == {
        "/api/njt-stops": 1,
        "/api/njt-routes": 1,
    }
    assert len(made) == 4


# ---------------------------------------------------------------------------
# AlertFeed's stamp: the generation held where each system's own response arrived, in the
# poll that last decoded it (items 36 and 37), and a cold start's shape (item 38)
# ---------------------------------------------------------------------------

# NJ Transit's alert on stop 105, as its feed publishes it, and a feed with nothing to say.
NJT_ALERT_FEED = _alert_feed(
    [{"id": "njt-penn-platforms", "stops": ["105"], "header": [("Platforms closed", "en")]}]
)
QUIET_FEED = _alert_feed([])
ALERT_SYSTEMS = ("subway", "bus", "LIRR", "MNR", "ferry", "njt")


class AlertsWire:
    """Every alert feed's answer for the real fetch (feeds.fetch_service_alerts): the five
    keyless feeds through the client handed to the real poll, NJ Transit's through
    njt_auth.njt_post, the seam the fetch uses. A feed answers its feed (NJ Transit's alert on
    stop 105, the others nothing), fails, answers an undecodable body, or is held until
    released. Nothing is sent anywhere."""

    def __init__(self) -> None:
        self.answer: dict[str, str] = {}
        self.holds: dict[str, tuple[asyncio.Event, asyncio.Event]] = {}
        self.arrived: dict[str, bool] = {}
        self.system_of = {feeds.ALERT_FEED_URLS[system]: system for system in ALERT_SYSTEMS}

    def hold(self, system: str) -> tuple[asyncio.Event, asyncio.Event]:
        """Hold `system`'s response in the next poll: (waiting, release)."""
        self.holds[system] = (asyncio.Event(), asyncio.Event())
        return self.holds[system]

    async def respond(self, system: str) -> bytes:
        if system in self.holds:
            waiting, release = self.holds.pop(system)
            waiting.set()
            await release.wait()
        answer = self.answer.get(system, "ok")
        if answer == "fail":
            if system == "njt":
                raise njt_auth.NjtUpstreamError("upstream 502")
            raise httpx.ConnectError("upstream down")
        self.arrived[system] = True
        if answer == "undecodable":
            return b"\x00"
        return NJT_ALERT_FEED if system == "njt" else QUIET_FEED

    async def get(self, url: str) -> "AlertsWire":
        self._content = await self.respond(self.system_of[url])
        return self

    @property
    def content(self) -> bytes:
        return self._content

    def raise_for_status(self) -> None:
        pass

    async def njt_post(self, url, form=None, **_kwargs) -> bytes:
        assert url == feeds.ALERT_FEED_URLS["njt"]
        return await self.respond("njt")

    def outcome(self, failed) -> None:
        """The next poll's answers: every system in `failed` fails, or every system for "all"."""
        down = set(ALERT_SYSTEMS) if failed == "all" else set(failed)
        self.answer = {system: "fail" if system in down else "ok" for system in ALERT_SYSTEMS}
        self.arrived = {}

    async def refresh(self) -> None:
        await pollers._refresh_alerts(app_module.app, self)  # type: ignore[arg-type]

    async def poll(self, failed) -> dict:
        self.outcome(failed)
        await self.refresh()
        return (await get("/api/alerts")).json()


@pytest.fixture
def alerts_world(rows_world, monkeypatch):
    """The real alerts poll through the real fetch, NJ Transit configured (dummy credentials;
    its POST answered by the wire, so nothing is sent)."""
    monkeypatch.setenv(njt_auth.USERNAME_VAR, "stamp-test-user")
    monkeypatch.setenv(njt_auth.PASSWORD_VAR, "stamp-test-password")
    # Refilled in place: rows_world patched app.state.alerts_cache already, and a second patch of
    # one app.state attribute breaks its teardown under pytest 9.2.
    entry = app_module.app.state.alerts_cache
    entry.clear()
    entry.update(app_module._fresh_alerts_entry())
    assert sorted(entry["health"]) == sorted(ALERT_SYSTEMS)
    wire = AlertsWire()
    monkeypatch.setattr(njt_auth, "njt_post", wire.njt_post)
    return wire


def _alert_ids(body: dict) -> list[str]:
    return [alert["id"] for alert in body["alerts"]]


def _systems_ok(body: dict) -> dict[str, bool]:
    return {system: block["ok"] for system, block in body["systems"].items()}


async def test_alerts_name_the_generation_held_at_their_last_successful_fetch(
    rows_world, alerts_world
):
    """Item 36. AlertFeed names, for NJ Transit, the stamp of the generation the server held when
    its alerts were last fetched successfully, never the one held as it answers: across a swap
    between two alert polls it stays A until the next successful NJ Transit fetch; a poll in
    which every feed failed, and one in which another system alone succeeded, leave it with the
    alerts kept; the next success moves it. Through the real fetch and the real poll since item
    37. Mutations 51 to 53 fail here."""
    wire = alerts_world
    first = await wire.poll(set())
    assert first["static_generations"] == {"njt": STAMP_A}
    assert _alert_ids(first) == ["njt-penn-platforms"]

    static_refresh.assign_njt(app_module.app, _generation_b(rows_world), now=TU_NOW)
    between = await get("/api/alerts")
    assert between.json()["static_generations"] == {"njt": STAMP_A}

    outage = await wire.poll("all")
    assert outage["static_generations"] == {"njt": STAMP_A}
    assert _alert_ids(outage) == ["njt-penn-platforms"]

    others_only = await wire.poll({"njt"})
    assert others_only["static_generations"] == {"njt": STAMP_A}
    assert _alert_ids(others_only) == ["njt-penn-platforms"]
    assert [alert["provenance"] for alert in others_only["alerts"]] == ["retained"]

    moved = await wire.poll(set())
    assert moved["static_generations"] == {"njt": STAMP_B}


async def test_alerts_name_no_stamp_before_a_fetch_or_where_none_was_held(
    rows_world, alerts_world, monkeypatch
):
    """Left off where no successful NJ Transit fetch has landed, and where none was held at the
    last one; and left as it was by the retention cap."""
    wire = alerts_world
    entry = app_module.app.state.alerts_cache
    entry.update(alerts=[], fetched_at=TU_NOW)
    assert "static_generations" not in (await get("/api/alerts")).json()
    assert (await wire.poll({"njt"})).get("static_generations") is None
    assert (await wire.poll(set()))["static_generations"] == {"njt": STAMP_A}
    # Past the retention cap with NJ Transit failing: its kept alerts drop, its stamp stays.
    later = TU_NOW + pollers.ALERT_RETENTION_MAX_S + 60
    await wire.poll({"njt"})
    monkeypatch.setattr(app_module.time, "time", lambda: later)
    capped = await wire.poll({"njt"})
    assert capped["alerts"] == []
    assert capped["static_generations"] == {"njt": STAMP_A}
    app_module.app.state.static = {}
    assert "static_generations" not in await wire.poll(set())


async def test_alerts_name_the_generation_held_when_njts_own_response_arrived(
    rows_world, alerts_world
):
    """Item 37. NJ Transit's alerts arrive while A is held; B is promoted while the ferry's feed
    is still pending; the ferry's feed lands. AlertFeed names A over NJ Transit's alert, all six
    systems ok: the stamp is read where NJ Transit's own response arrived, not when the slowest
    feed landed (at 027a787 it named B, and the page joined A's alert to B's tables)."""
    wire = alerts_world
    wire.outcome(set())
    waiting, release = wire.hold("ferry")
    poll = asyncio.create_task(wire.refresh())
    await waiting.wait()
    assert wire.arrived.get("njt") is True
    static_refresh.assign_njt(app_module.app, _generation_b(rows_world), now=TU_NOW)
    release.set()
    await poll
    body = (await get("/api/alerts")).json()
    assert body["static_generations"] == {"njt": STAMP_A}
    assert _alert_ids(body) == ["njt-penn-platforms"]
    assert _systems_ok(body) == dict.fromkeys(ALERT_SYSTEMS, True)


async def test_alerts_name_the_generation_held_when_a_held_njt_response_arrives(
    rows_world, alerts_world
):
    """Item 37. NJ Transit's own response held across the promotion, the other five landed:
    it arrives under B, and AlertFeed names B."""
    wire = alerts_world
    wire.outcome(set())
    waiting, release = wire.hold("njt")
    poll = asyncio.create_task(wire.refresh())
    await waiting.wait()
    await asyncio.sleep(0)
    assert {system for system, landed in wire.arrived.items() if landed} == set(ALERT_SYSTEMS) - {
        "njt"
    }
    static_refresh.assign_njt(app_module.app, _generation_b(rows_world), now=TU_NOW)
    release.set()
    await poll
    body = (await get("/api/alerts")).json()
    assert body["static_generations"] == {"njt": STAMP_B}
    assert _alert_ids(body) == ["njt-penn-platforms"]


async def test_an_undecodable_njt_response_leaves_the_stamp_as_it_was(rows_world, alerts_world):
    """Item 37. A system that fails the poll, an undecodable response included, leaves its stamp
    as it was, whatever was read at its arrival: NJ Transit's response arrives under A, B is
    promoted while the ferry's is pending, and the body does not decode. The stamp is what it
    was before the poll, none (the poll before it landed while no generation was held), and
    neither A, read at the arrival, nor B, held when the poll's results are written."""
    wire = alerts_world
    a = app_module.app.state.static["njt"]
    app_module.app.state.static = {}
    before = await wire.poll(set())
    assert "static_generations" not in before
    assert _alert_ids(before) == ["njt-penn-platforms"]
    static_refresh.assign_njt(app_module.app, a, now=TU_NOW)
    wire.outcome(set())
    wire.answer["njt"] = "undecodable"
    waiting, release = wire.hold("ferry")
    poll = asyncio.create_task(wire.refresh())
    await waiting.wait()
    assert wire.arrived.get("njt") is True
    static_refresh.assign_njt(app_module.app, _generation_b(rows_world), now=TU_NOW)
    release.set()
    await poll
    body = (await get("/api/alerts")).json()
    assert "static_generations" not in body
    assert _alert_ids(body) == ["njt-penn-platforms"]
    assert [alert["provenance"] for alert in body["alerts"]] == ["retained"]
    assert _systems_ok(body)["njt"] is False


async def test_a_cold_starts_alerts_name_no_stamp_through_retention_and_a_promotion(
    rows_world, alerts_world
):
    """Item 38's server half, pinned as built. The first alerts poll lands while no NJ Transit
    generation is held (main.py starts the alerts poll with the app, so on a cold start it can
    land before the schedule has loaded): no stamp is taken. Ten NJ Transit alert polls fail and
    keep the alert, retained, still with none; B is promoted; AlertFeed still names none, the
    alert kept. The page (item 38) joins it to no stamped table."""
    wire = alerts_world
    app_module.app.state.static = {}
    first = await wire.poll(set())
    assert "static_generations" not in first
    assert _alert_ids(first) == ["njt-penn-platforms"]
    for _ in range(10):
        kept = await wire.poll({"njt"})
        assert "static_generations" not in kept
        assert _alert_ids(kept) == ["njt-penn-platforms"]
        assert [alert["provenance"] for alert in kept["alerts"]] == ["retained"]
    static_refresh.assign_njt(app_module.app, _generation_b(rows_world), now=TU_NOW)
    promoted = await wire.poll({"njt"})
    assert "static_generations" not in promoted
    assert _alert_ids(promoted) == ["njt-penn-platforms"]
    assert [alert["provenance"] for alert in promoted["alerts"]] == ["retained"]


# The other alert systems whose stations a stamped archive supplies (Step 4c, item 84), each with
# that archive.
ALERTED = {"subway": "subway", "LIRR": LIRR, "MNR": MNR, "ferry": "ferry"}


@pytest.mark.parametrize("system", ALERTED)
async def test_each_systems_stamp_is_read_where_its_own_response_arrives(
    rows_world, alerts_world, tmp_path, system
):
    """Item 37's rule for the others. A swap while ANOTHER feed is still out names what was held
    when this system's response landed; a swap while its own is out, what is held when it lands;
    a poll it fails leaves its stamp with its alerts. NJ Transit's beside it does not move.
    Mutants: the stamps read after the gather; read as /api/alerts answers."""
    wire, archive, made = alerts_world, ALERTED[system], Public(tmp_path)
    one, two = made.stamp(archive), made.stamp(archive, "two")
    beside = {"njt": STAMP_A}
    assert (await wire.poll(set()))["static_generations"] == beside, "none held, so none named"
    made.hold(archive)
    assert (await get("/api/alerts")).json()["static_generations"] == beside
    assert (await wire.poll(set()))["static_generations"] == {**beside, archive: one}

    async def a_swap_while(held: str, edition: str) -> dict:
        wire.outcome(set())
        waiting, release = wire.hold(held)
        poll = asyncio.create_task(wire.refresh())
        await waiting.wait()
        await asyncio.sleep(0)
        made.hold(archive, edition=edition)
        release.set()
        await poll
        body = (await get("/api/alerts")).json()
        assert _systems_ok(body) == dict.fromkeys(ALERT_SYSTEMS, True)
        return body["static_generations"]

    assert await a_swap_while("bus", "two") == {**beside, archive: one}
    assert await a_swap_while(system, "one") == {**beside, archive: one}
    assert await a_swap_while(system, "two") == {**beside, archive: two}
    made.hold(archive)
    assert (await wire.poll({system}))["static_generations"] == {**beside, archive: two}
    assert (await wire.poll(set()))["static_generations"] == {**beside, archive: one}


@pytest.mark.parametrize("system", [*ALERTED, "njt"])
async def test_a_reader_that_raises_costs_its_system_the_stamp_and_never_its_alerts(
    rows_world, alerts_world, tmp_path, monkeypatch, system
):
    """Choice 24, pinned (6.3's "Owed to Step 4"). The fault is logged and that system's stamp
    left off; its alerts, and every other system's stamp, are as they were. Mutant: the guard in
    fetch_service_alerts' read_stamp removed, by which the system fails the poll."""
    wire, made = alerts_world, Public(tmp_path)
    made.hold(*dict.fromkeys(ALERTED.values()))
    whole = await wire.poll(set())
    archives = {**ALERTED, "njt": "njt"}
    assert sorted(whole["static_generations"]) == sorted(set(archives.values()))
    real = pollers._alert_stamp_readers

    def one_raises(state):
        def broken():
            raise RuntimeError("injected")

        return {**real(state), system: broken}

    monkeypatch.setattr(pollers, "_alert_stamp_readers", one_raises)
    body = await wire.poll(set())
    left = {k: v for k, v in whole["static_generations"].items() if k != archives[system]}
    assert body.get("static_generations", {}) == left
    assert _alert_ids(body) == ["njt-penn-platforms"]
    assert [alert["provenance"] for alert in body["alerts"]] == ["reported"]
    assert _systems_ok(body) == dict.fromkeys(ALERT_SYSTEMS, True)


async def test_a_swap_held_at_the_trains_polls_await_pairs_no_rows_with_the_others_stamp(
    rows_world, monkeypatch
):
    """THE SWAP HELD AT THE AWAIT. The real trains poll is held at its POST while generation B
    is assigned, and the trains and every board are read during the hold, after it, and after
    the next decode. Every response names the generation its rows were decoded under, and
    every board's stop name is that generation's name for its id: 0 responses pair rows of one
    generation with the stamp of the other. Mutation 11 (the envelope's stamp read from the
    newest generation) pairs A's rows with B's stamp during the hold and after it."""
    a = rows_world
    await pollers._refresh_njt(app_module.app, None)
    waiting, release = asyncio.Event(), asyncio.Event()

    async def held(url, form=None, **_kwargs):
        waiting.set()
        await release.wait()
        return TU

    monkeypatch.setattr(njt_auth, "njt_post", held)
    poll = asyncio.create_task(pollers._refresh_njt(app_module.app, None))
    await waiting.wait()
    b = static_refresh.assign_njt(app_module.app, _generation_b(a), now=TU_NOW)
    by_stamp = {STAMP_A: a, STAMP_B: b}
    mismatched = read = 0

    async def read_all() -> None:
        nonlocal mismatched, read
        trains = (await get("/api/njt-trains")).json()
        rows = app_module.app.state.njt_rows_generation
        read += 1
        if by_stamp[trains["static_generations"]["njt"]] is not rows:
            mismatched += 1
        for stop_id in list(app_module.app.state.njt_arrivals)[:40]:
            board = (await get(f"/api/njt-arrivals/{stop_id}")).json()
            read += 1
            named = by_stamp[board["static_generations"]["njt"]]
            if named.stops.get(stop_id, {}).get("name") != board["stop_name"]:
                mismatched += 1

    await read_all()  # during the hold: A's rows, B held
    release.set()
    await poll
    assert app_module.app.state.njt_rows_generation is a  # the reader rule: it took A
    await read_all()  # after it: still A's rows
    monkeypatch.setattr(njt_auth, "njt_post", lambda *a_, **k_: asyncio.sleep(0, result=TU))
    await pollers._refresh_njt(app_module.app, None)
    assert app_module.app.state.njt_rows_generation is b
    await read_all()  # after the next decode: B's rows
    assert read > 100
    assert mismatched == 0
