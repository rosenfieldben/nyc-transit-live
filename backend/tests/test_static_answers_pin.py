"""What the four systems' endpoints answer, pinned byte for byte (Release 2, Step 4a).

WHY THIS EXISTS (the design's "Open at the build", item 43, its first half). Step 4a moves
the subway's, the railroads', PATH's and the ferry's static tables out of separate app.state
fields and into one frozen generation per archive, and nothing a rider reads may change with
it. So this module was committed alone, before the first line of that move, green on the
code the branch started from: the real app is booted through its real lifespan, its real
warmups and its real poll loop, over archives and feed bodies written below, and the sha256
of every body it answers is recorded here as a literal. The move has to answer the same
bytes. A literal is never regenerated to make a change pass: a body that moved is a rider
seeing something else, and that is the question to answer first.

WHAT IT READS. HTTP answers only. It names no app.state field, so the fields can go without
an edit here.

FOUR WORLDS:
  ready       every archive loaded and every feed answering
  loading     every archive's download held open, so each group is still loading
  mnr-absent  Metro-North's archive refused at boot, LIRR's served (F06's world)
  ace-failing the subway's ACE group failing after polls that decoded it

THE ONE SEAM IS THE SOCKET. httpx's transport is replaced, so an archive reaches the cache
through the real staged download and its gates, and a feed body reaches the app through the
real fetchers. THE CLOCK IS HELD: time.time() answers one instant throughout, which holds
every field that carries a clock (fetched_at, served_at, feed_timestamp, retained_since),
and the PATH identity epoch, minted from random bytes at boot, is held at one value. The poll
loop's own schedule runs on the event loop's monotonic clock and is not held.

ONE MEMBER IS CUT BEFORE A LIVE BODY IS HASHED (Release 2, Step 4c; the design's "Open at the
build", item 91). An envelope and a board gain `static_generations`, which names the schedule
their rows were decoded under, and must otherwise be the bytes they were: so that one member
is taken out of the bytes received (without_the_stamps) and what is left is hashed against the
literal as first committed. The eight static tables are hashed whole: nothing is added to them.
"""

import asyncio
import csv
import hashlib
import io
import json
import time
import zipfile

import httpx
import pytest
from google.transit import gtfs_realtime_pb2

import bus_static
import ferry_static
import main as app_module
import path_static
import pollers
import railroad_static
import static_data
from feeds import path as path_feed
from feeds.alerts import KEYLESS_ALERT_FEEDS
from feeds.ferry import FERRY_RT_BASE
from feeds.railroad import RAILROAD_FEED_URLS
from feeds.subway import SUBWAY_FEED_URLS

pytestmark = pytest.mark.anyio

# 2026-12-22 17:00:00 UTC, noon in New York.
NOW = 1_797_958_800.0

# ---------------------------------------------------------------------------
# The archives
# ---------------------------------------------------------------------------


def _table(*rows: dict) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(rows[0]), restval="")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def _archive(**tables: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, text in tables.items():
            zf.writestr(f"{name}.txt", text)
    return buf.getvalue()


def _stop(stop_id: str, name: str, lat: str, lon: str, **more: str) -> dict:
    return {
        "stop_id": stop_id,
        "stop_name": name,
        "stop_lat": lat,
        "stop_lon": lon,
        "location_type": more.get("location_type", ""),
        "parent_station": more.get("parent_station", ""),
        "wheelchair_boarding": more.get("wheelchair_boarding", ""),
    }


def _station(stop_id: str, name: str, lat: str, lon: str) -> list[dict]:
    """A subway parent station and its two platforms."""
    return [
        _stop(stop_id, name, lat, lon, location_type="1"),
        _stop(f"{stop_id}N", name, lat, lon, parent_station=stop_id),
        _stop(f"{stop_id}S", name, lat, lon, parent_station=stop_id),
    ]


def _shape(shape_id: str, *points: tuple[str, str]) -> list[dict]:
    return [
        {
            "shape_id": shape_id,
            "shape_pt_sequence": str(i + 1),
            "shape_pt_lat": lat,
            "shape_pt_lon": lon,
        }
        for i, (lat, lon) in enumerate(points)
    ]


def _route(route_id: str, short: str, long: str, color: str = "", text: str = "") -> dict:
    return {
        "route_id": route_id,
        "route_short_name": short,
        "route_long_name": long,
        "route_color": color,
        "route_text_color": text,
    }


def _trip(route_id: str, trip_id: str, shape_id: str, direction: str = "", head: str = "") -> dict:
    return {
        "route_id": route_id,
        "service_id": "wk",
        "trip_id": trip_id,
        "trip_headsign": head,
        "direction_id": direction,
        "shape_id": shape_id,
    }


def _calls(trip_id: str, *stop_ids: str) -> list[dict]:
    return [
        {"trip_id": trip_id, "stop_id": stop_id, "stop_sequence": str(i + 1)}
        for i, stop_id in enumerate(stop_ids)
    ]


SUBWAY = _archive(
    stops=_table(
        *_station("101", "Van Cortlandt Park-242 St", "40.889248", "-73.898583"),
        *_station("103", "238 St", "40.884667", "-73.90087"),
        *_station("127", "Times Sq-42 St", "40.75529", "-73.987495"),
        *_station("725", "Times Sq-42 St", "40.755477", "-73.987691"),
        *_station("A27", "42 St-Port Authority Bus Terminal", "40.757308", "-73.989735"),
        *_station("A02", "Inwood-207 St", "40.868072", "-73.919899"),
    ),
    routes=_table(_route("1", "1", "Broadway - 7 Avenue Local", "D82233")),
    trips=_table(
        _trip("1", "s1", "1..N03R", "0"),
        _trip("7", "s7", "7..N95R", "0"),
        _trip("A", "sa", "A..N54R", "0"),
        _trip("A", "sa2", "A..N55R", "0"),
    ),
    stop_times=_table(
        *_calls("s1", "127N", "103N", "101N"),
        *_calls("s7", "725N"),
        *_calls("sa", "A27N", "A02N"),
        *_calls("sa2", "A27S"),
    ),
    shapes=_table(
        *_shape(
            "1..N03R", ("40.75529", "-73.987495"), ("40.8", "-73.95"), ("40.889248", "-73.8986")
        ),
        *_shape("7..N95R", ("40.755477", "-73.987691"), ("40.74", "-73.9")),
        *_shape("A..N54R", ("40.757308", "-73.989735"), ("40.868072", "-73.919899")),
        *_shape("A..N55R", ("40.757308", "-73.989735"), ("40.6", "-73.8"), ("40.58", "-73.81")),
    ),
    transfers=_table(
        {
            "from_stop_id": "101",
            "to_stop_id": "101",
            "transfer_type": "2",
            "min_transfer_time": "180",
        },
        {
            "from_stop_id": "127",
            "to_stop_id": "725",
            "transfer_type": "2",
            "min_transfer_time": "0",
        },
        {
            "from_stop_id": "725",
            "to_stop_id": "A27",
            "transfer_type": "2",
            "min_transfer_time": "300",
        },
    ),
)

LIRR = _archive(
    stops=_table(
        _stop("8", "Hicksville", "40.76717", "-73.52853", wheelchair_boarding="1"),
        _stop("12", "Jamaica", "40.69960", "-73.80860", wheelchair_boarding="1"),
        _stop("237", "Penn Station", "40.75058", "-73.99358", wheelchair_boarding="2"),
    ),
    routes=_table(
        _route("5", "", "Montauk Branch", "00B2A9", "121212"),
        _route("9", "PJ", "", "", ""),
    ),
    trips=_table(
        _trip("5", "GO5_1", "L1", "1", "Penn Station"),
        _trip("5", "GO5_2", "L1", "1", "Penn Station"),
        _trip("9", "GO9_1", "L2", "0", "Hicksville"),
    ),
    stop_times=_table(
        *_calls("GO5_1", "8", "12", "237"),
        *_calls("GO5_2", "8", "12"),
        *_calls("GO9_1", "12", "8"),
    ),
    shapes=_table(
        *_shape(
            "L1", ("40.76717", "-73.52853"), ("40.6996", "-73.8086"), ("40.75058", "-73.99358")
        ),
        *_shape("L2", ("40.6996", "-73.8086"), ("40.71", "-73.6"), ("40.76717", "-73.52853")),
    ),
)

MNR = _archive(
    stops=_table(
        _stop("1", "Grand Central", "40.752998", "-73.977056", wheelchair_boarding="1"),
        _stop("4", "Harlem-125 St", "40.805157", "-73.939149", wheelchair_boarding="1"),
        _stop("56", "Fordham", "40.8615", "-73.89058"),
    ),
    routes=_table(_route("2", "", "Harlem", "0039A6", "FFFFFF")),
    trips=_table(
        _trip("2", "M1", "H1", "0", "Fordham"), _trip("2", "M2", "H2", "1", "Grand Central")
    ),
    stop_times=_table(*_calls("M1", "1", "4", "56"), *_calls("M2", "56", "4", "1")),
    shapes=_table(
        *_shape(
            "H1", ("40.752998", "-73.977056"), ("40.805157", "-73.939149"), ("40.8615", "-73.89058")
        ),
        *_shape(
            "H2", ("40.8615", "-73.89058"), ("40.805157", "-73.939149"), ("40.752998", "-73.977056")
        ),
    ),
)

PATH = _archive(
    stops=_table(
        _stop(
            "26733", "Newark", "40.73454", "-74.16375", location_type="1", wheelchair_boarding="1"
        ),
        _stop("781718", "Newark Track 1", "40.73454", "-74.16375", parent_station="26733"),
        _stop("26729", "Journal Square", "40.73301", "-74.06289", location_type="1"),
        _stop("781719", "Journal Square 2", "40.73301", "-74.06289", parent_station="26729"),
        _stop("26734", "World Trade Center", "40.71271", "-74.01193", location_type="1"),
        _stop("781750", "WTC Track 5", "40.71271", "-74.01193", parent_station="26734"),
    ),
    routes=_table(_route("862", "", "Newark - World Trade Center", "d93a30", "ffffff")),
    trips=_table(
        _trip("862", "p1", "P1", "1", "World Trade Center"),
        _trip("862", "p2", "P2", "0", "Newark"),
        _trip("862", "p3", "P2", "0", "Newark"),
    ),
    stop_times=_table(
        *_calls("p1", "781718", "781719", "781750"),
        *_calls("p2", "781750", "781719", "781718"),
        *_calls("p3", "781750", "781719"),
    ),
    shapes=_table(
        *_shape(
            "P1", ("40.73454", "-74.16375"), ("40.73301", "-74.06289"), ("40.71271", "-74.01193")
        ),
        *_shape("P2", ("40.71271", "-74.01193"), ("40.7", "-74.1"), ("40.73454", "-74.16375")),
    ),
)

FERRY = _archive(
    stops=_table(
        _stop("18", "Wall St/Pier 11", "40.70309", "-74.00531", wheelchair_boarding="1"),
        _stop("20", "East 34th Street", "40.74453", "-73.97091", wheelchair_boarding="1"),
        _stop("4", "Greenpoint", "40.72962", "-73.96184", wheelchair_boarding="0"),
    ),
    routes=_table(
        _route("ER", "ER", "East River", "00839C", "FFFFFF"),
        _route("SB", "SB", "South Brooklyn", "FFD100", "000000"),
    ),
    trips=_table(
        _trip("ER", "f1", "F1", "0", "East 34th Street"),
        _trip("ER", "f2", "F1", "0", "East 34th Street"),
        _trip("SB", "f3", "F2", "1", "Wall St/Pier 11"),
    ),
    stop_times=_table(
        *_calls("f1", "18", "4", "20"), *_calls("f2", "4", "20"), *_calls("f3", "20", "18")
    ),
    shapes=_table(
        *_shape(
            "F1", ("40.70309", "-74.00531"), ("40.72962", "-73.96184"), ("40.74453", "-73.97091")
        ),
        *_shape("F2", ("40.74453", "-73.97091"), ("40.65", "-74.03"), ("40.70309", "-74.00531")),
    ),
)

ARCHIVES = {
    static_data.SUBWAY_GTFS_URL: SUBWAY,
    railroad_static.RAILROAD_STATIC_URLS["LIRR"]: LIRR,
    railroad_static.RAILROAD_STATIC_URLS["MNR"]: MNR,
    path_static.PATH_STATIC_URL: PATH,
    ferry_static.FERRY_STATIC_URL: FERRY,
}

# ---------------------------------------------------------------------------
# The feed bodies
# ---------------------------------------------------------------------------


def _feed(*entities: gtfs_realtime_pb2.FeedEntity, header_age_s: int = 10) -> bytes:
    message = gtfs_realtime_pb2.FeedMessage()
    message.header.gtfs_realtime_version = "2.0"
    message.header.timestamp = int(NOW) - header_age_s
    message.entity.extend(entities)
    return message.SerializeToString()


def _update(
    trip_id: str,
    route_id: str,
    *calls: tuple[str, int],
    direction: int | None = None,
    age_s: int | None = None,
    entity: gtfs_realtime_pb2.FeedEntity | None = None,
) -> gtfs_realtime_pb2.FeedEntity:
    """A trip_update calling at (stop_id, seconds from NOW)."""
    entity = entity or gtfs_realtime_pb2.FeedEntity(id=f"tu-{trip_id}")
    update = entity.trip_update
    update.trip.trip_id = trip_id
    update.trip.route_id = route_id
    if direction is not None:
        update.trip.direction_id = direction
    if age_s is not None:
        update.timestamp = int(NOW) - age_s
    for stop_id, offset in calls:
        call = update.stop_time_update.add(stop_id=stop_id)
        call.arrival.time = int(NOW) + offset
        call.departure.time = int(NOW) + offset
    return entity


def _vehicle(
    trip_id: str,
    route_id: str,
    lat: float | None = None,
    lon: float | None = None,
    *,
    age_s: int = 20,
    label: str = "",
    speed: float | None = None,
    entity: gtfs_realtime_pb2.FeedEntity | None = None,
) -> gtfs_realtime_pb2.FeedEntity:
    entity = entity or gtfs_realtime_pb2.FeedEntity(id=f"v-{trip_id}")
    vehicle = entity.vehicle
    vehicle.trip.trip_id = trip_id
    if route_id:
        vehicle.trip.route_id = route_id
    vehicle.timestamp = int(NOW) - age_s
    vehicle.vehicle.id = f"unit-{trip_id}"
    if label:
        vehicle.vehicle.label = label
    if lat is not None and lon is not None:
        vehicle.position.latitude = lat
        vehicle.position.longitude = lon
        if speed is not None:
            vehicle.position.speed = speed
    return entity


FEEDS = {
    SUBWAY_FEED_URLS["1-7+S"]: _feed(
        _update("1-a", "1", ("127N", -120), ("103N", 90), ("101N", 300)),
        _vehicle("1-a", "1", age_s=35),
        _update("1-b", "1", ("127N", 240), ("103N", 700)),
        _update("7-a", "7", ("725S", 60)),
    ),
    SUBWAY_FEED_URLS["ACE"]: _feed(
        _update("A-a", "A", ("A27N", -90), ("A02N", 150)),
        _update("A-b", "A", ("A27S", 45)),
        header_age_s=12,
    ),
    # LIRR's split layout: the vehicle is an entity of its own, joined by trip id.
    RAILROAD_FEED_URLS["LIRR"]: _feed(
        _vehicle("GO5_1", "5", 40.73, -73.66, age_s=25, label="7712"),
        _update("GO5_1", "5", ("8", -200), ("12", 420), ("237", 1500), direction=1),
        _update("GO5_2", "5", ("8", 180), ("12", 1300), direction=1, age_s=40),
        _update("GO9_1", "9", ("12", 600), ("8", 1900), direction=0, age_s=30),
    ),
    # Metro-North's combined entity: the vehicle and its trip_update on one.
    RAILROAD_FEED_URLS["MNR"]: _feed(
        _update(
            "1541",
            "2",
            ("1", -300),
            ("4", 200),
            ("56", 900),
            entity=_vehicle("1541", "2", 40.79, -73.95, age_s=15, label="1541"),
        ),
        _update("1544", "2", ("56", 100), ("4", 800), ("1", 1500)),
    ),
    path_feed.PATH_RT_URL: _feed(
        _update("hash-1", "862", ("26729", 95), direction=1, age_s=22),
        _update("hash-2", "862", ("26733", 340), direction=0, age_s=22),
        _update("hash-3", "862", ("99999", 340), direction=0, age_s=22),
    ),
    f"{FERRY_RT_BASE}/vehicleposition": _feed(
        _vehicle("f1", "", 40.715, -73.975, age_s=18, label="Lunchbox", speed=9.5),
        _vehicle("unjoined", "", 40.6, -74.02, age_s=19, label="Opportunity"),
    ),
    f"{FERRY_RT_BASE}/tripupdate": _feed(
        _update("f1", "", ("4", 210), ("20", 800)),
        _update("f3", "", ("20", 500), ("18", 1400)),
    ),
}

QUIET = _feed()  # every other feed: a header and no entity, which decodes and carries nothing

# ---------------------------------------------------------------------------
# The world, and the app booted in it
# ---------------------------------------------------------------------------


@pytest.fixture
def anyio_backend():
    return "asyncio"


class World:
    """What the publishers answer. `refused` urls answer 500, and `held` ones never."""

    def __init__(self) -> None:
        self.refused: set[str] = set()
        self.held: set[str] = set()
        self.asked: dict[str, int] = {}

    async def answer(self, _transport, request: httpx.Request) -> httpx.Response:
        url = str(request.url.copy_with(query=None))
        self.asked[url] = self.asked.get(url, 0) + 1
        if url in self.held:
            await asyncio.Event().wait()
        if url in self.refused:
            return httpx.Response(500, request=request)
        if url in ARCHIVES:
            return httpx.Response(200, content=ARCHIVES[url], request=request)
        if url in FEEDS:
            return httpx.Response(200, content=FEEDS[url], request=request)
        if url in SUBWAY_FEED_URLS.values() or url in KEYLESS_ALERT_FEEDS.values():
            return httpx.Response(200, content=QUIET, request=request)
        raise AssertionError(f"the pin's world serves no {url}")


@pytest.fixture
def world(tmp_path, monkeypatch) -> World:
    world = World()
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", world_answer(world))
    monkeypatch.setattr(static_data, "SUBWAY_GTFS_ZIP", tmp_path / "gtfs_subway.zip")
    monkeypatch.setattr(
        railroad_static,
        "RAILROAD_STATIC_ZIPS",
        {"LIRR": tmp_path / "gtfs_lirr.zip", "MNR": tmp_path / "gtfs_mnr.zip"},
    )
    monkeypatch.setattr(path_static, "PATH_STATIC_ZIP", tmp_path / "gtfs_path.zip")
    monkeypatch.setattr(ferry_static, "FERRY_STATIC_ZIP", tmp_path / "gtfs_ferry.zip")

    async def no_bus_index() -> None:
        return None  # the bus index is six more archives and no part of this pin

    monkeypatch.setattr(bus_static, "ensure_index", no_bus_index)
    monkeypatch.setattr(pollers, "POLL_INTERVAL_S", 0.02)
    monkeypatch.setattr(app_module.secrets, "token_hex", lambda _n=None: "abc123")
    monkeypatch.setattr(time, "time", lambda: NOW)
    return world


def world_answer(world: World):
    async def handle_async_request(transport, request: httpx.Request) -> httpx.Response:
        return await world.answer(transport, request)

    return handle_async_request


STATUSES = ("subway_static", "railroad_static", "path_static", "ferry_static")

ASKED = (
    "/api/subway-stops",
    "/api/subway-routes",
    "/api/railroad-stops",
    "/api/railroad-routes",
    "/api/path-stops",
    "/api/path-routes",
    "/api/ferry-stops",
    "/api/ferry-routes",
    "/api/subways",
    "/api/railroads",
    "/api/path",
    "/api/ferry",
    "/api/subway-arrivals/A27",
    "/api/railroad-arrivals/LIRR/12",
    "/api/railroad-arrivals/MNR/4",
    "/api/path-arrivals/26729",
    "/api/ferry-arrivals/20",
)


async def _statics(client: httpx.AsyncClient, *expected: str) -> None:
    """Wait until /api/status reports the four groups as `expected`."""
    found: tuple = ()
    for _ in range(1000):
        status = (await client.get("/api/status")).json()
        found = tuple(status[name] for name in STATUSES)
        if found == expected:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"the static groups never read {expected}; last {found}")


async def _polls(world: World, more: int = 3) -> None:
    """Wait for `more` further poll cycles to start: the last but one has then ended."""
    lirr = RAILROAD_FEED_URLS["LIRR"]  # asked once a cycle, static loaded or not
    target = world.asked.get(lirr, 0) + more
    for _ in range(1000):
        if world.asked.get(lirr, 0) >= target:
            return
        await asyncio.sleep(0.01)
    raise AssertionError("the poll loop stopped")


# The one member an envelope or a board gains, as the wire carries it: after the member before
# it, since a model's last field is served last. Inside a JSON string its quotes would be
# escaped, so these bytes are a member's name and never a value's text.
STAMPS_MEMBER = b',"static_generations":'
# The static tables, which gain nothing and are hashed as received.
TABLES = ("-stops", "-routes")


def without_the_stamps(body: bytes) -> bytes:
    """`body` with its `static_generations` member cut out, that member and nothing else, and
    `body` itself where it has none. The rest is not parsed and written again: what is hashed
    is the bytes that were sent."""
    at = body.find(STAMPS_MEMBER)
    if at < 0:
        return body
    assert body.count(STAMPS_MEMBER) == 1, "one answer names its generations once"
    after = body[at + len(STAMPS_MEMBER) :].decode()
    _, length = json.JSONDecoder().raw_decode(after)
    return body[:at] + after[length:].encode()


async def _answers(client: httpx.AsyncClient) -> dict[str, tuple[int, str]]:
    found = {}
    for path in ASKED:
        response = await client.get(path)
        body = response.content if path.endswith(TABLES) else without_the_stamps(response.content)
        found[path] = (response.status_code, hashlib.sha256(body).hexdigest())
    return found


def _app_client() -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app_module.app)
    return httpx.AsyncClient(
        transport=transport, base_url="http://pin", headers={"accept-encoding": "identity"}
    )


# ---------------------------------------------------------------------------
# The literals
# ---------------------------------------------------------------------------

READY: dict[str, tuple[int, str]] = {
    "/api/subway-stops": (
        200,
        "aac52d44c4bc2d0089870f71c97796a33cb0abdc307e51beb478a3a65f077fc9",
    ),
    "/api/subway-routes": (
        200,
        "130421fed472b3f4e1d15ae0dd4776eb5440cc2968b6432ae6af604cd9735cf7",
    ),
    "/api/railroad-stops": (
        200,
        "8a3460019905d852c2edc5e22953de37d705ae60e20780b8839aad215f25740a",
    ),
    "/api/railroad-routes": (
        200,
        "c0983596ddcb93f9f8bbe739bdc44467684ae2a4f1e48d25eb34f0a484fc14cb",
    ),
    "/api/path-stops": (
        200,
        "fff408fe43cbdcfd5f5b9cd12877a2ebfdc60eeb0ce71630974b35be3d290636",
    ),
    "/api/path-routes": (
        200,
        "d65644086adbe87b027759b67000dca39b651232482ab8fbbea69b7623d4c250",
    ),
    "/api/ferry-stops": (
        200,
        "505bffd505646538c30e8081a96753cb13ad89574c512ab2a3d6081ff5550b49",
    ),
    "/api/ferry-routes": (
        200,
        "c9aa83d5c52b0cfa541689b8dc674c592e9e8fb2d66c5394c9d7dffd96f1b95f",
    ),
    "/api/subways": (
        200,
        "97a3c950ae7b1c14b9b4352c5fb38ab43198398f795684b071b1c54092a06e19",
    ),
    "/api/railroads": (
        200,
        "2f117ec3fc43232ac70ff6ac19f4cb41d79e9860f108821f43f4ea49e2d6ff3b",
    ),
    "/api/path": (
        200,
        "bd936b02ac7161f3da1ce7d112fd352a67e3c10adcd342d8934c4a472781fa09",
    ),
    "/api/ferry": (
        200,
        "7d5f97c6ef1e457908783607e6a567ab9037a94c029e233aa16aee1acc156889",
    ),
    "/api/subway-arrivals/A27": (
        200,
        "fd5b9cd9b131857c69baf2db38b54dffc0133597066ece5bed715d9a8dbae0b5",
    ),
    "/api/railroad-arrivals/LIRR/12": (
        200,
        "693d94ab9f4b83891131111acde240b452c0c3a74ba6a815c213038f1f8d5f6c",
    ),
    "/api/railroad-arrivals/MNR/4": (
        200,
        "2b3d1766e2414cb5dd7fdf64dc20220fd89a7ccfa3dc45b666833ff7d4c787d4",
    ),
    "/api/path-arrivals/26729": (
        200,
        "170effe3a789a22260c4d17652dadf515fb38d71adf4e6ef179cf851b1a68c8f",
    ),
    "/api/ferry-arrivals/20": (
        200,
        "fcfd34ecb6a6613a0ad035dc9fd118cc73a9061c3a2cb5f2deafbca5970c02ce",
    ),
}
LOADING: dict[str, tuple[int, str]] = {
    "/api/subway-stops": (
        503,
        "465e35db41ab3873bc94a9d67b74847d46d841f6d8ffd344d0e30e1931ba6170",
    ),
    "/api/subway-routes": (
        503,
        "465e35db41ab3873bc94a9d67b74847d46d841f6d8ffd344d0e30e1931ba6170",
    ),
    "/api/railroad-stops": (
        503,
        "7387def42086e1f403d18b75f66970fb13965d6d63daa7437951307683b8b255",
    ),
    "/api/railroad-routes": (
        503,
        "7387def42086e1f403d18b75f66970fb13965d6d63daa7437951307683b8b255",
    ),
    "/api/path-stops": (
        503,
        "29be010699f95416f0db16538572e4499b94239460f334679c72e3f9fb701ad2",
    ),
    "/api/path-routes": (
        503,
        "29be010699f95416f0db16538572e4499b94239460f334679c72e3f9fb701ad2",
    ),
    "/api/ferry-stops": (
        503,
        "9cce835fbe8eee615a6cfd99d79430a2d9f8e523d775f5ccdbf2a46c4cc8e6c8",
    ),
    "/api/ferry-routes": (
        503,
        "9cce835fbe8eee615a6cfd99d79430a2d9f8e523d775f5ccdbf2a46c4cc8e6c8",
    ),
    "/api/subways": (
        503,
        "ee64e80ddc2bd409f221c40780f9a2707f9e9f5fbf7c910eed469b2847ca8352",
    ),
    "/api/railroads": (
        200,
        "4cd486d667e68c7783cc6a0e7393d2f837212f855184b32c9a316ed82bf17f68",
    ),
    "/api/path": (
        503,
        "ebb3ce99e3f158bbf459c4f427c8bea432d081f8cb03095d94115dbf0defcdde",
    ),
    "/api/ferry": (
        503,
        "e2eddd00c901c756f5874cc0ef60d26207a25390da0c7dd3204d8a03093c1aa7",
    ),
    "/api/subway-arrivals/A27": (
        503,
        "ee64e80ddc2bd409f221c40780f9a2707f9e9f5fbf7c910eed469b2847ca8352",
    ),
    "/api/railroad-arrivals/LIRR/12": (
        404,
        "c669e3a8272c696add4f3ad8ed506288fcd34ac6d1645b2d00bd8c0e287cee3f",
    ),
    "/api/railroad-arrivals/MNR/4": (
        404,
        "128fde03422e77410ec8d7a591c98998c9a0363999e7a101ee084992105a7933",
    ),
    "/api/path-arrivals/26729": (
        503,
        "ebb3ce99e3f158bbf459c4f427c8bea432d081f8cb03095d94115dbf0defcdde",
    ),
    "/api/ferry-arrivals/20": (
        503,
        "e2eddd00c901c756f5874cc0ef60d26207a25390da0c7dd3204d8a03093c1aa7",
    ),
}
MNR_ABSENT: dict[str, tuple[int, str]] = {
    "/api/subway-stops": (
        200,
        "aac52d44c4bc2d0089870f71c97796a33cb0abdc307e51beb478a3a65f077fc9",
    ),
    "/api/subway-routes": (
        200,
        "130421fed472b3f4e1d15ae0dd4776eb5440cc2968b6432ae6af604cd9735cf7",
    ),
    "/api/railroad-stops": (
        200,
        "3eedc57c19bf801d125ff97b6af95ac52719e972a8579a0bf4e467cf6afbebaa",
    ),
    "/api/railroad-routes": (
        200,
        "d6d6ce564b165d7f6e2b47e1a121d4e2cc9f5aa6a9253c20caca7a725614cf46",
    ),
    "/api/path-stops": (
        200,
        "fff408fe43cbdcfd5f5b9cd12877a2ebfdc60eeb0ce71630974b35be3d290636",
    ),
    "/api/path-routes": (
        200,
        "d65644086adbe87b027759b67000dca39b651232482ab8fbbea69b7623d4c250",
    ),
    "/api/ferry-stops": (
        200,
        "505bffd505646538c30e8081a96753cb13ad89574c512ab2a3d6081ff5550b49",
    ),
    "/api/ferry-routes": (
        200,
        "c9aa83d5c52b0cfa541689b8dc674c592e9e8fb2d66c5394c9d7dffd96f1b95f",
    ),
    "/api/subways": (
        200,
        "97a3c950ae7b1c14b9b4352c5fb38ab43198398f795684b071b1c54092a06e19",
    ),
    "/api/railroads": (
        200,
        "3661d335b7eb708c4613bdb2efd75a05a8f12dc42dca9059cd20e37c95c668db",
    ),
    "/api/path": (
        200,
        "bd936b02ac7161f3da1ce7d112fd352a67e3c10adcd342d8934c4a472781fa09",
    ),
    "/api/ferry": (
        200,
        "7d5f97c6ef1e457908783607e6a567ab9037a94c029e233aa16aee1acc156889",
    ),
    "/api/subway-arrivals/A27": (
        200,
        "fd5b9cd9b131857c69baf2db38b54dffc0133597066ece5bed715d9a8dbae0b5",
    ),
    "/api/railroad-arrivals/LIRR/12": (
        200,
        "693d94ab9f4b83891131111acde240b452c0c3a74ba6a815c213038f1f8d5f6c",
    ),
    "/api/railroad-arrivals/MNR/4": (
        404,
        "128fde03422e77410ec8d7a591c98998c9a0363999e7a101ee084992105a7933",
    ),
    "/api/path-arrivals/26729": (
        200,
        "170effe3a789a22260c4d17652dadf515fb38d71adf4e6ef179cf851b1a68c8f",
    ),
    "/api/ferry-arrivals/20": (
        200,
        "fcfd34ecb6a6613a0ad035dc9fd118cc73a9061c3a2cb5f2deafbca5970c02ce",
    ),
}
ACE_FAILING: dict[str, tuple[int, str]] = {
    "/api/subway-stops": (
        200,
        "aac52d44c4bc2d0089870f71c97796a33cb0abdc307e51beb478a3a65f077fc9",
    ),
    "/api/subway-routes": (
        200,
        "130421fed472b3f4e1d15ae0dd4776eb5440cc2968b6432ae6af604cd9735cf7",
    ),
    "/api/railroad-stops": (
        200,
        "8a3460019905d852c2edc5e22953de37d705ae60e20780b8839aad215f25740a",
    ),
    "/api/railroad-routes": (
        200,
        "c0983596ddcb93f9f8bbe739bdc44467684ae2a4f1e48d25eb34f0a484fc14cb",
    ),
    "/api/path-stops": (
        200,
        "fff408fe43cbdcfd5f5b9cd12877a2ebfdc60eeb0ce71630974b35be3d290636",
    ),
    "/api/path-routes": (
        200,
        "d65644086adbe87b027759b67000dca39b651232482ab8fbbea69b7623d4c250",
    ),
    "/api/ferry-stops": (
        200,
        "505bffd505646538c30e8081a96753cb13ad89574c512ab2a3d6081ff5550b49",
    ),
    "/api/ferry-routes": (
        200,
        "c9aa83d5c52b0cfa541689b8dc674c592e9e8fb2d66c5394c9d7dffd96f1b95f",
    ),
    "/api/subways": (
        200,
        "43233474b2cf88bdc66dc72209d58642a5d0002dd657f6467a415e583fbb2743",
    ),
    "/api/railroads": (
        200,
        "2f117ec3fc43232ac70ff6ac19f4cb41d79e9860f108821f43f4ea49e2d6ff3b",
    ),
    "/api/path": (
        200,
        "bd936b02ac7161f3da1ce7d112fd352a67e3c10adcd342d8934c4a472781fa09",
    ),
    "/api/ferry": (
        200,
        "7d5f97c6ef1e457908783607e6a567ab9037a94c029e233aa16aee1acc156889",
    ),
    "/api/subway-arrivals/A27": (
        200,
        "95c072c3fcf24e0bd227ad50d78004e375e2c3e96718f1f75aeae64bd7c2dee2",
    ),
    "/api/railroad-arrivals/LIRR/12": (
        200,
        "693d94ab9f4b83891131111acde240b452c0c3a74ba6a815c213038f1f8d5f6c",
    ),
    "/api/railroad-arrivals/MNR/4": (
        200,
        "2b3d1766e2414cb5dd7fdf64dc20220fd89a7ccfa3dc45b666833ff7d4c787d4",
    ),
    "/api/path-arrivals/26729": (
        200,
        "170effe3a789a22260c4d17652dadf515fb38d71adf4e6ef179cf851b1a68c8f",
    ),
    "/api/ferry-arrivals/20": (
        200,
        "fcfd34ecb6a6613a0ad035dc9fd118cc73a9061c3a2cb5f2deafbca5970c02ce",
    ),
}


# A body as FastAPI sends one, around the member: what stands before it, and what follows.
STAMPED_BODIES = {
    "last": (b'{"fetched_at":1.5,"trains":[{"id":"t"}]', b"}"),
    "before another member": (b'{"systems":{"path":{"ok":true}}', b',"served_at":2.0}'),
    "beside names like it": (b'{"static_generation":"x","n":[{"a":{}}]', b',"generations":{}}'),
    "beside its own name in a value": (
        b'{"name":"a \\",\\"static_generations\\":{}\\" station \xc3\xa9"',
        b"}",
    ),
}
STAMPS = {
    "one archive": b'{"path":"0123456789abcdef"}',
    "two archives": b'{"railroad_LIRR":"0123456789abcdef","railroad_MNR":"fedcba9876543210"}',
    "null": b"null",
}


@pytest.mark.parametrize("around", list(STAMPED_BODIES))
@pytest.mark.parametrize("stamps", list(STAMPS))
def test_the_cut_takes_the_one_member_and_no_other_byte(around, stamps):
    before, after = STAMPED_BODIES[around]
    body = before + STAMPS_MEMBER + STAMPS[stamps] + after
    whole = json.loads(body)
    assert without_the_stamps(body) == before + after
    assert whole.pop("static_generations", "absent") != "absent"
    assert json.loads(without_the_stamps(body)) == whole
    # And a body that names no generation is its own bytes.
    assert without_the_stamps(before + after) == before + after


async def test_every_answer_with_every_archive_loaded_and_every_feed_decoding(world):
    async with app_module.lifespan(app_module.app), _app_client() as client:
        await _statics(client, "ready", "ready", "ready", "ready")
        await _polls(world)
        found = await _answers(client)
        # The premises, so a hash of an empty answer cannot pass for a full one.
        assert len((await client.get("/api/subway-stops")).json()) == 6
        # Four of the five trips: 1-b's first call is too far off to place it, and it is on boards.
        assert len((await client.get("/api/subways")).json()["data"]) == 4
        assert len((await client.get("/api/railroads")).json()["data"]) == 5
        assert len((await client.get("/api/path")).json()["trains"]) == 2
        assert len((await client.get("/api/ferry")).json()["boats"]) == 2
        board = (await client.get("/api/subway-arrivals/A27")).json()
        assert board["station_name"] == "42 St-Port Authority Bus Terminal"
    assert found == READY


async def test_every_answer_while_static_is_still_loading(world):
    world.held = set(ARCHIVES)
    async with app_module.lifespan(app_module.app), _app_client() as client:
        await _statics(client, "loading", "loading", "loading", "loading")
        await _polls(world)
        found = await _answers(client)
        # The railroads poll without their stops: the two trains with a position of their own.
        assert len((await client.get("/api/railroads")).json()["data"]) == 2
    assert found == LOADING


async def test_every_answer_with_metro_norths_archive_refused_at_boot(world):
    world.refused = {railroad_static.RAILROAD_STATIC_URLS["MNR"]}
    async with app_module.lifespan(app_module.app), _app_client() as client:
        await _statics(client, "ready", "ready", "ready", "ready")
        await _polls(world)
        found = await _answers(client)
        stops = (await client.get("/api/railroad-stops")).json()
        assert {stop["system"] for stop in stops} == {"LIRR"}
        trains = (await client.get("/api/railroads")).json()["data"]
        assert sorted(train["system"] for train in trains) == ["LIRR", "LIRR", "LIRR", "MNR"]
    assert found == MNR_ABSENT


async def test_every_answer_with_one_subway_group_failing_after_a_good_poll(world):
    async with app_module.lifespan(app_module.app), _app_client() as client:
        await _statics(client, "ready", "ready", "ready", "ready")
        await _polls(world)
        world.refused = {SUBWAY_FEED_URLS["ACE"]}
        await _polls(world)
        found = await _answers(client)
        envelope = (await client.get("/api/subways")).json()
        assert envelope["systems"]["ACE"]["ok"] is False
        assert len(envelope["data"]) == 4, "the failed group's trains are retained"
    assert found == ACE_FAILING
