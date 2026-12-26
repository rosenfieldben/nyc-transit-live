"""Hermetic tests for the live contract monitor (backend/scripts/contract_monitor.py).

No test here touches the network: the fetcher, clock, and environment the
monitor depends on are all injected. Each check function is exercised two ways,
matching the house discipline:

  - against the SAME committed goldens the decoders are pinned to (subway,
    railroad, PATH, alerts realtime; PATH and ferry static), so a check that
    passes here is decoding the exact bytes production decodes;
  - against synthetic degraded inputs (a feed that will not decode, a missing
    zip member, a stale header, a failed route join, empty-at-night vs
    empty-at-noon for the ferry), so every band and threshold is asserted at
    its edge.

The ferry service-hours boundary is tested at both edges with an injected clock,
since that boundary is what decides whether an empty ferry feed is a fault or
the normal closed state.

The monitor lives under scripts/ (not an importable package), so it is loaded
from its file path, the same way it would run.
"""

import ast
import asyncio
import contextlib
import csv
import hashlib
import importlib.util
import io
import json
import re
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest
from google.transit import gtfs_realtime_pb2 as pb

import feeds
from tests.archive_damage import bad_central_directory_offset, damaged_stream

_CM_PATH = Path(__file__).resolve().parent.parent / "scripts" / "contract_monitor.py"
_spec = importlib.util.spec_from_file_location("contract_monitor", _CM_PATH)
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)

FIX = Path(__file__).parent / "fixtures"

# A no-op sleep: the retry delay is real time we never want to spend in tests.
NO_SLEEP = lambda _s: None  # noqa: E731

# Capture-time header timestamps of the realtime goldens (probed once): a
# healthy freshness check uses `now` just after these so the fixed, months-old
# fixtures still read as fresh.
SUBWAY_GOLDEN_TS = 1781380197.0
LIRR_GOLDEN_TS = 1782006915.0
PATH_GOLDEN_TS = 1783297522.0


# ---------------------------------------------------------------------------
# Fakes and builders
# ---------------------------------------------------------------------------


class FakeFetcher:
    """Injected fetcher. `mapping` is url -> response, where a response is:
    bytes (served as HTTP 200), an int (served as that status with an empty
    body), a FetchResult (served verbatim, for a non-200 that CARRIES a body), a
    BaseException (raised, simulating a transport error), or a list of any of
    those consumed one per call (to script a retry sequence). Every call is
    recorded so tests can assert call counts and that a secret rode in params,
    not in the url.

    THE FetchResult FORM ARRIVED WITH F1 and is not a convenience: /healthz
    answers 503 precisely when it has something to say, so status-and-body is a
    real upstream shape here, and until this existed a test could express the
    status or the body but never both."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []
        # POST form fields, recorded separately so `calls` stays the 3-tuples every
        # pre-15a assertion unpacks. NJ Transit is the only source that POSTs.
        self.forms = []

    def __call__(self, url, headers=None, params=None, files=None):
        self.calls.append((url, headers, params))
        self.forms.append(files)
        if url not in self.mapping:
            raise AssertionError(f"unexpected fetch of {url}")
        value = self.mapping[url]
        if isinstance(value, list):
            value = value.pop(0)
        return self._materialize(value)

    @staticmethod
    def _materialize(value):
        if isinstance(value, BaseException):
            raise value
        if isinstance(value, cm.FetchResult):
            return value
        # After FetchResult, because FetchResult is a NamedTuple and `bool` is an
        # int; neither should be caught by the int branch below.
        if isinstance(value, int):
            return cm.FetchResult(value, b"")
        if isinstance(value, (bytes, bytearray)):
            return cm.FetchResult(200, bytes(value))
        raise AssertionError(f"bad fake response: {value!r}")


def _rt_feed(entities=(), header_ts=None):
    """Serialize a GTFS-Realtime FeedMessage. `entities` is a list of callables
    that each populate one feed.entity."""
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    if header_ts is not None:
        feed.header.timestamp = int(header_ts)
    for populate in entities:
        populate(feed.entity.add())
    return feed.SerializeToString()


def _trip_update(entity_id, trip_id, stops=()):
    def populate(ent):
        ent.id = entity_id
        ent.trip_update.trip.trip_id = trip_id
        for stop_id, when in stops:
            stu = ent.trip_update.stop_time_update.add()
            stu.stop_id = stop_id
            if when is not None:
                stu.arrival.time = int(when)

    return populate


def _vehicle(entity_id, lat=40.7, lon=-74.0):
    def populate(ent):
        ent.id = entity_id
        ent.vehicle.position.latitude = lat
        ent.vehicle.position.longitude = lon

    return populate


def _zip_bytes(members):
    """A zip archive from {member_name: bytes}."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in members.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _fixture_txt_members(dirname):
    """Every .txt file under a committed GTFS fixture dir, as {name: bytes}."""
    return {p.name: p.read_bytes() for p in (FIX / dirname).glob("*.txt")}


def _subway_stops_csv(n):
    """A minimal subway stops.txt with n coordinate-bearing rows."""
    rows = ["stop_id,stop_name,stop_lat,stop_lon,location_type"]
    for i in range(n):
        rows.append(f"S{i},Station {i},40.7{i:03d},-73.9{i:03d},0")
    return ("\n".join(rows) + "\n").encode()


def _railroad_stops_csv(n):
    rows = ["stop_id,stop_name,stop_lat,stop_lon"]
    for i in range(n):
        rows.append(f"R{i},Halt {i},40.7{i:03d},-73.8{i:03d}")
    return ("\n".join(rows) + "\n").encode()


def _yyyymmdd(ts, tz):
    return datetime.fromtimestamp(ts, tz).strftime("%Y%m%d")


# WHAT A STATIC LINE DOWNLOADED IS CARRIED BESIDE ITS REASONS (the static refresh design's
# Step 0; Result.identity), so a test that pins a static line's reasons pins its detail,
# and asks that the identity is there: every line whose download returned bytes has one.
_DOWNLOADED = re.compile(r"(?:[A-Z]+ )?archive sha256=[0-9a-f]{64} ")


def _reasons(result):
    """A static line's reasons, its detail, once its identity is seen to be there."""
    assert _DOWNLOADED.match(result.identity), f"no archive identity: {result!r}"
    return result.detail


# ---------------------------------------------------------------------------
# _fetch_retrying: one retry, then give up
# ---------------------------------------------------------------------------


def test_fetch_retrying_retries_once_then_succeeds():
    fetch = FakeFetcher({"u": [500, b"ok"]})
    res, detail = cm._fetch_retrying(fetch, "u", NO_SLEEP)
    assert res is not None and res.content == b"ok"
    assert detail == ""
    assert len(fetch.calls) == 2  # one miss, one retry that succeeded


def test_fetch_retrying_gives_up_after_two_misses():
    fetch = FakeFetcher({"u": [500, 503]})
    res, detail = cm._fetch_retrying(fetch, "u", NO_SLEEP)
    assert res is None
    assert "HTTP 503" in detail
    assert len(fetch.calls) == 2  # exactly two attempts, never a third


def test_fetch_retrying_sanitizes_transport_error_urls():
    fetch = FakeFetcher({"u": RuntimeError("boom https://secret.example/feed?key=abc")})
    res, detail = cm._fetch_retrying(fetch, "u", NO_SLEEP)
    assert res is None
    assert "secret.example" not in detail and "abc" not in detail
    assert "<feed url>" in detail


# ---------------------------------------------------------------------------
# Subway realtime
# ---------------------------------------------------------------------------


def test_subway_realtime_healthy_golden_passes():
    raw = (FIX / "subway_1_7_s.pb").read_bytes()
    stops = json.loads((FIX / "subway_1_7_s_stops.json").read_text())
    fetch = FakeFetcher({"u": raw})
    result = cm.check_subway_realtime(
        fetch, NO_SLEEP, SUBWAY_GOLDEN_TS + 30, stops, feed_urls={"1-7+S": "u"}
    )
    assert result.status == cm.PASS


def test_subway_realtime_feed_down_is_fail():
    fetch = FakeFetcher({"u": 500})
    result = cm.check_subway_realtime(
        fetch, NO_SLEEP, SUBWAY_GOLDEN_TS + 30, {}, feed_urls={"1-7+S": "u"}
    )
    assert result.status == cm.FAIL
    assert "down" in result.detail


def test_subway_realtime_undecodable_is_fail():
    fetch = FakeFetcher({"u": b"not a protobuf"})
    result = cm.check_subway_realtime(
        fetch, NO_SLEEP, SUBWAY_GOLDEN_TS + 30, {}, feed_urls={"1-7+S": "u"}
    )
    assert result.status == cm.FAIL


def _obs(key, count, header_ts, ok=True):
    return cm._FeedObs(key, ok, "", header_ts, count)


def test_evaluate_subway_zero_on_all_is_fail():
    now = 1000.0
    obs = [_obs("a", 0, now), _obs("b", 0, now)]
    assert cm._evaluate_subway(obs, now, cm.REALTIME_STALE_S).status == cm.FAIL


def test_evaluate_subway_zero_on_one_is_warn():
    now = 1000.0
    obs = [_obs("a", 5, now), _obs("b", 0, now)]
    result = cm._evaluate_subway(obs, now, cm.REALTIME_STALE_S)
    assert result.status == cm.WARN
    assert "no entities: b" in result.detail


def test_evaluate_subway_all_stale_is_fail():
    now = 10_000.0
    old = now - cm.REALTIME_STALE_S - 1
    obs = [_obs("a", 5, old), _obs("b", 5, old)]
    assert cm._evaluate_subway(obs, now, cm.REALTIME_STALE_S).status == cm.FAIL


def test_evaluate_subway_one_stale_is_warn():
    now = 10_000.0
    old = now - cm.REALTIME_STALE_S - 1
    obs = [_obs("a", 5, now), _obs("b", 5, old)]
    result = cm._evaluate_subway(obs, now, cm.REALTIME_STALE_S)
    assert result.status == cm.WARN
    assert "stale header: b" in result.detail


def test_evaluate_subway_healthy_is_pass():
    now = 1000.0
    obs = [_obs("a", 5, now), _obs("b", 9, now)]
    assert cm._evaluate_subway(obs, now, cm.REALTIME_STALE_S).status == cm.PASS


def test_evaluate_subway_no_header_timestamp_is_warn():
    now = 1000.0
    # A live feed that decoded and carries entities but omitted its header
    # timestamp: freshness cannot be judged, so it is a WARN, not a pass.
    obs = [_obs("a", 5, now), _obs("b", 5, None)]
    result = cm._evaluate_subway(obs, now, cm.REALTIME_STALE_S)
    assert result.status == cm.WARN
    assert "no header timestamp: b" in result.detail


# ---------------------------------------------------------------------------
# Railroad realtime
# ---------------------------------------------------------------------------


def test_railroad_realtime_healthy_goldens_pass():
    lirr = (FIX / "railroad_lirr.pb").read_bytes()
    mnr = (FIX / "railroad_mnr.pb").read_bytes()
    stops = {
        "LIRR": json.loads((FIX / "railroad_lirr_stops.json").read_text()),
        "MNR": json.loads((FIX / "railroad_mnr_stops.json").read_text()),
    }
    fetch = FakeFetcher({"lirr": lirr, "mnr": mnr})
    result = cm.check_railroad_realtime(
        fetch, NO_SLEEP, LIRR_GOLDEN_TS + 30, stops, feed_urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert result.status == cm.PASS


def test_railroad_realtime_empty_feed_has_no_floor():
    # An empty railroad feed is normal overnight, so it must NOT fault.
    fetch = FakeFetcher({"lirr": _rt_feed(header_ts=LIRR_GOLDEN_TS + 30)})
    result = cm.check_railroad_realtime(
        fetch, NO_SLEEP, LIRR_GOLDEN_TS + 30, {"LIRR": {}}, feed_urls={"LIRR": "lirr"}
    )
    assert result.status == cm.PASS


def test_railroad_realtime_undecodable_is_fail():
    fetch = FakeFetcher({"lirr": b"garbage"})
    result = cm.check_railroad_realtime(
        fetch, NO_SLEEP, LIRR_GOLDEN_TS + 30, {"LIRR": {}}, feed_urls={"LIRR": "lirr"}
    )
    assert result.status == cm.FAIL


def test_railroad_realtime_mnr_header_not_used_for_freshness():
    # MNR's header is a lagging shared clock the app ignores, so even a very old
    # MNR header must not raise a staleness WARN.
    old = _rt_feed(entities=[_trip_update("e", "t")], header_ts=1.0)
    fetch = FakeFetcher({"mnr": old})
    result = cm.check_railroad_realtime(
        fetch, NO_SLEEP, 10_000_000.0, {"MNR": {}}, feed_urls={"MNR": "mnr"}
    )
    assert result.status == cm.PASS


def test_railroad_realtime_stale_lirr_header_is_warn():
    # LIRR's header DOES track publish time, so a stale one is a real signal.
    old = _rt_feed(entities=[_trip_update("e", "t")], header_ts=1000.0)
    fetch = FakeFetcher({"lirr": old})
    result = cm.check_railroad_realtime(
        fetch,
        NO_SLEEP,
        1000.0 + cm.REALTIME_STALE_S + 60,
        {"LIRR": {}},
        feed_urls={"LIRR": "lirr"},
    )
    assert result.status == cm.WARN
    assert "older than" in result.detail


def test_railroad_realtime_lirr_missing_header_is_warn():
    # A LIRR feed that omits its header timestamp: freshness cannot be judged.
    headerless = _rt_feed(entities=[_trip_update("e", "t")])  # no header_ts
    fetch = FakeFetcher({"lirr": headerless})
    result = cm.check_railroad_realtime(
        fetch, NO_SLEEP, 10_000.0, {"LIRR": {}}, feed_urls={"LIRR": "lirr"}
    )
    assert result.status == cm.WARN
    assert "omitted its header timestamp" in result.detail


def _lirr_generation(header_ts, vehicle_ts=None, trip_ts=None):
    """A LIRR feed carrying one positioned vehicle and one trip update, each dated by its
    own clock when given, the header dated when given."""
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    if header_ts is not None:
        feed.header.timestamp = int(header_ts)
    vehicle = feed.entity.add(id="v1").vehicle
    vehicle.trip.trip_id = "t1"
    vehicle.position.latitude, vehicle.position.longitude = 40.7, -73.8
    if vehicle_ts is not None:
        vehicle.timestamp = int(vehicle_ts)
    trip_update = feed.entity.add(id="u1").trip_update
    trip_update.trip.trip_id = "t1"
    if trip_ts is not None:
        trip_update.timestamp = int(trip_ts)
    return feed.SerializeToString()


def _railroad_rt(now, lirr, mnr=None):
    urls = {"LIRR": "lirr"} if mnr is None else {"LIRR": "lirr", "MNR": "mnr"}
    fetch = FakeFetcher({"lirr": lirr, "mnr": mnr})
    return cm.check_railroad_realtime(fetch, NO_SLEEP, now, {}, feed_urls=urls)


def test_railroad_realtime_prints_the_newest_entity_clock_beside_the_header_on_a_pass():
    """THE CLOCK LINE (freshness contract 2.1's erratum): every run prints LIRR's header age
    beside the age of the newest clock its entities carry. On the committed captures 30 s
    after LIRR's header, the newest entity clock is a trip update stamped at the header
    itself (the newest vehicle is 4 s older), so both read 30 s. Metro-North's header is
    not judged and gets no line."""
    lirr = (FIX / "railroad_lirr.pb").read_bytes()
    mnr = (FIX / "railroad_mnr.pb").read_bytes()
    result = _railroad_rt(LIRR_GOLDEN_TS + 30, lirr, mnr)
    assert result.status == cm.PASS
    assert result.detail == (
        "2 feeds decoded, direction inference ran; LIRR header 30s old, newest entity clock 30s old"
    )


def test_railroad_realtime_a_stale_header_says_whether_the_entities_lagged_with_it():
    """The question runs 399 to 404 and 421 could not answer: a header older than 600 s
    over entities that are current (the header alone lagged), and over entities as old as
    the header (the feed stopped). The status is the same WARN either way, as before;
    only the line tells them apart. Whichever entity clock is newer is the one printed,
    the vehicle's or the trip update's."""
    now = 10_000.0
    header = now - 660
    lagging_header = _railroad_rt(
        now, _lirr_generation(header, vehicle_ts=now - 5, trip_ts=now - 40)
    )
    assert lagging_header.status == cm.WARN
    assert lagging_header.detail == (
        "LIRR header older than 600s; LIRR header 660s old, newest entity clock 5s old"
    )
    stopped = _railroad_rt(now, _lirr_generation(header, vehicle_ts=header - 30, trip_ts=header))
    assert stopped.status == cm.WARN
    assert stopped.detail == (
        "LIRR header older than 600s; LIRR header 660s old, newest entity clock 660s old"
    )


def test_railroad_realtime_the_clock_line_raises_nothing_of_its_own():
    """No new WARN and no new FAIL: entities hours old under a current header PASS, as
    they did before the line existed, and a feed whose header and entities carry no
    clock at all is the existing missing-header WARN, nothing more."""
    now = 10_000.0
    old_entities = _railroad_rt(now, _lirr_generation(now - 5, vehicle_ts=now - 9000))
    assert old_entities.status == cm.PASS
    assert old_entities.detail == (
        "1 feeds decoded, direction inference ran; "
        "LIRR header 5s old, newest entity clock 9000s old"
    )
    clockless = _railroad_rt(now, _lirr_generation(None))
    assert clockless.status == cm.WARN
    assert clockless.detail == (
        "LIRR omitted its header timestamp; LIRR header none, newest entity clock none"
    )


def test_railroad_realtime_a_clock_later_than_the_runs_prints_its_negative_age():
    """`now` is the run's start, so a header or an entity clock written before the fetch
    can be later than it, as can a provider clock that runs ahead. Either prints its age
    as measured, negative, never clamped to zero, so the line shows what was sent (the
    adversarial round's F6)."""
    now = 10_000.0
    ahead = _railroad_rt(now, _lirr_generation(now + 3, vehicle_ts=now - 2, trip_ts=now + 7))
    assert ahead.status == cm.PASS
    assert ahead.detail == (
        "1 feeds decoded, direction inference ran; LIRR header -3s old, newest entity clock -7s old"
    )


# ---------------------------------------------------------------------------
# PATH realtime
# ---------------------------------------------------------------------------


def _path_stops():
    return json.loads((FIX / "path_stops.json").read_text())


def test_path_realtime_healthy_golden_passes():
    raw = (FIX / "path_rt_gen_a.pb").read_bytes()
    fetch = FakeFetcher({"u": raw})
    result = cm.check_path_realtime(fetch, NO_SLEEP, PATH_GOLDEN_TS + 30, _path_stops(), url="u")
    assert result.status == cm.PASS


def test_path_realtime_sends_courteous_user_agent():
    raw = (FIX / "path_rt_gen_a.pb").read_bytes()
    fetch = FakeFetcher({"u": raw})
    cm.check_path_realtime(fetch, NO_SLEEP, PATH_GOLDEN_TS + 30, _path_stops(), url="u")
    _url, headers, _params = fetch.calls[0]
    assert headers and headers.get("User-Agent") == feeds.PATH_USER_AGENT


def test_path_realtime_stale_bridge_is_fail():
    raw = (FIX / "path_rt_gen_a.pb").read_bytes()
    fetch = FakeFetcher({"u": raw})
    result = cm.check_path_realtime(
        fetch, NO_SLEEP, PATH_GOLDEN_TS + cm.PATH_STALE_S + 60, _path_stops(), url="u"
    )
    assert result.status == cm.FAIL
    assert "write time older" in result.detail


def test_path_realtime_unresolved_stops_is_fail():
    # A NON-empty but mismatched parent table (real stations, wrong ids): the
    # golden feed's stop ids resolve against none of them, so the resolution rate
    # collapses and the check FAILs. (Empty stops is a different case, below: it
    # means the static load failed and resolution is skipped, not FAILed.)
    raw = (FIX / "path_rt_gen_a.pb").read_bytes()
    mismatched = {"99999": {"id": "99999", "name": "Nowhere", "lat": 40.7, "lon": -74.0}}
    fetch = FakeFetcher({"u": raw})
    result = cm.check_path_realtime(fetch, NO_SLEEP, PATH_GOLDEN_TS + 30, mismatched, url="u")
    assert result.status == cm.FAIL
    assert "resolved" in result.detail


def test_path_realtime_skips_resolution_when_static_unavailable():
    # An empty stops table means the PATH static load failed (its own check
    # reports why). The resolution band must be skipped with a note, not FAILed,
    # so the operator is not misdirected to a realtime id mismatch.
    raw = (FIX / "path_rt_gen_a.pb").read_bytes()
    fetch = FakeFetcher({"u": raw})
    result = cm.check_path_realtime(fetch, NO_SLEEP, PATH_GOLDEN_TS + 30, {}, url="u")
    assert result.status == cm.PASS
    assert "static parent table unavailable" in result.detail


def test_path_realtime_vehicle_entity_warns_on_shape_change():
    feed = _rt_feed(
        entities=[_trip_update("t", "trip", stops=[("26733", PATH_GOLDEN_TS)]), _vehicle("v")],
        header_ts=PATH_GOLDEN_TS,
    )
    fetch = FakeFetcher({"u": feed})
    result = cm.check_path_realtime(fetch, NO_SLEEP, PATH_GOLDEN_TS + 30, _path_stops(), url="u")
    assert result.status == cm.WARN
    assert "VehiclePositions" in result.detail


def test_path_realtime_a_missing_header_timestamp_is_warn():
    """A bridge generation that decodes and carries trains but no header time: its write
    time cannot be judged, which is a WARN and not the stale-bridge FAIL. Unpinned until
    Amendment 1's A1.4 found it so; the only detail is that one, since the train's stop
    resolves."""
    feed = _rt_feed(entities=[_trip_update("t", "trip", stops=[("26733", PATH_GOLDEN_TS)])])
    fetch = FakeFetcher({"u": feed})
    result = cm.check_path_realtime(fetch, NO_SLEEP, PATH_GOLDEN_TS + 30, _path_stops(), url="u")
    assert result.status == cm.WARN
    assert result.detail == "feed omitted its header timestamp"


# ---------------------------------------------------------------------------
# Ferry service-hours boundary (both edges, injected clock)
# ---------------------------------------------------------------------------


def _et(y, mo, d, h, mi):
    return datetime(y, mo, d, h, mi, tzinfo=feeds.NYC_TZ).timestamp()


def test_ferry_service_hours_start_edge():
    tz = feeds.NYC_TZ
    assert cm._in_ferry_service_hours(_et(2026, 7, 10, 5, 59), tz) is False
    assert cm._in_ferry_service_hours(_et(2026, 7, 10, 6, 0), tz) is True


def test_ferry_service_hours_end_edge():
    tz = feeds.NYC_TZ
    assert cm._in_ferry_service_hours(_et(2026, 7, 10, 22, 30), tz) is True
    assert cm._in_ferry_service_hours(_et(2026, 7, 10, 22, 31), tz) is False


# ---------------------------------------------------------------------------
# Ferry realtime
# ---------------------------------------------------------------------------


def _ferry_rt_urls():
    return {"alert": "a", "tripupdate": "t"}


def test_ferry_realtime_empty_at_night_is_pass():
    empty = _rt_feed()
    fetch = FakeFetcher({"a": empty, "t": empty})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 3, 0), {}, urls=_ferry_rt_urls()
    )
    assert result.status == cm.PASS
    assert "closed" in result.detail


def test_ferry_realtime_empty_at_noon_is_warn():
    empty = _rt_feed()
    fetch = FakeFetcher({"a": empty, "t": empty})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 12, 0), {}, urls=_ferry_rt_urls()
    )
    assert result.status == cm.WARN
    assert "service hours" in result.detail


def test_ferry_realtime_join_above_floor_passes():
    trips = {f"t{i}": {"route_id": "ER"} for i in range(10)}
    tu = _rt_feed(entities=[_trip_update(f"e{i}", f"t{i}") for i in range(10)])
    fetch = FakeFetcher({"a": _rt_feed(), "t": tu})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 12, 0), trips, urls=_ferry_rt_urls()
    )
    assert result.status == cm.PASS


def test_ferry_realtime_join_below_floor_is_fail():
    trips = {f"t{i}": {"route_id": "ER"} for i in range(8)}  # t8, t9 will not join
    tu = _rt_feed(entities=[_trip_update(f"e{i}", f"t{i}") for i in range(10)])
    fetch = FakeFetcher({"a": _rt_feed(), "t": tu})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 12, 0), trips, urls=_ferry_rt_urls()
    )
    assert result.status == cm.FAIL
    assert "joined to a route" in result.detail


def test_ferry_realtime_deadheads_excluded_from_join():
    # 8 real trips (all join) plus one empty-trip-id deadhead. The counts are
    # chosen to DISTINGUISH exclusion from inclusion: excluding the deadhead is
    # 8/8 = 1.0 = PASS, but including it would be 8/9 = 0.89 < 0.90 = FAIL. So a
    # green here can only mean the deadhead was excluded, as intended.
    trips = {f"t{i}": {"route_id": "ER"} for i in range(8)}
    entities = [_trip_update(f"e{i}", f"t{i}") for i in range(8)]
    entities.append(_trip_update("dead", ""))  # deadhead: empty trip id
    fetch = FakeFetcher({"a": _rt_feed(), "t": _rt_feed(entities=entities)})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 12, 0), trips, urls=_ferry_rt_urls()
    )
    assert result.status == cm.PASS


def test_ferry_realtime_all_empty_trip_ids_during_service_is_warn():
    # Every in-service trip update carries an empty trip_id (namespace drift, or
    # an all-deadhead snapshot): the route join is impossible for all of them, so
    # the check must surface it rather than pass silently.
    trips = {"t0": {"route_id": "ER"}}
    entities = [_trip_update(f"e{i}", "") for i in range(5)]
    fetch = FakeFetcher({"a": _rt_feed(), "t": _rt_feed(entities=entities)})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 12, 0), trips, urls=_ferry_rt_urls()
    )
    assert result.status == cm.WARN
    assert "none carry a trip_id" in result.detail


def test_ferry_realtime_skips_join_when_static_trips_unavailable():
    # A failed ferry static load hands an empty trips table to the realtime
    # check. With no table the join cannot be assessed, so it must NOT emit a
    # 0%-joined FAIL that would misattribute a static blip to a realtime break.
    entities = [_trip_update(f"e{i}", f"t{i}") for i in range(5)]
    fetch = FakeFetcher({"a": _rt_feed(), "t": _rt_feed(entities=entities)})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 12, 0), {}, urls=_ferry_rt_urls()
    )
    assert result.status == cm.PASS
    assert "static trips table unavailable" in result.detail


def test_ferry_realtime_endpoint_down_is_fail():
    fetch = FakeFetcher({"a": 500, "t": _rt_feed()})
    result = cm.check_ferry_realtime(
        fetch, NO_SLEEP, _et(2026, 7, 10, 3, 0), {}, urls=_ferry_rt_urls()
    )
    assert result.status == cm.FAIL


# ---------------------------------------------------------------------------
# Alerts realtime
# ---------------------------------------------------------------------------


def test_alerts_realtime_healthy_golden_passes():
    raw = (FIX / "alerts_mnr.pb").read_bytes()
    fetch = FakeFetcher({"u": raw})
    result = cm.check_alerts_realtime(fetch, NO_SLEEP, 1.0, feed_urls={"MNR": "u"})
    assert result.status == cm.PASS


def test_alerts_realtime_empty_is_pass():
    fetch = FakeFetcher({"u": _rt_feed()})
    result = cm.check_alerts_realtime(fetch, NO_SLEEP, 1.0, feed_urls={"MNR": "u"})
    assert result.status == cm.PASS


def test_alerts_realtime_undecodable_is_fail():
    fetch = FakeFetcher({"u": b"nope"})
    result = cm.check_alerts_realtime(fetch, NO_SLEEP, 1.0, feed_urls={"MNR": "u"})
    assert result.status == cm.FAIL


def test_alerts_realtime_default_feeds_include_ferry_and_count_five():
    # The alerts-realtime check ITERATES its feed table rather than hardcoding four,
    # so adding "ferry" makes it check the fifth feed and the count in the detail moves
    # to 5. Run with the default (real) feed set, every feed decodable.
    assert "ferry" in cm.feeds.KEYLESS_ALERT_FEEDS
    valid = _rt_feed()
    fetch = FakeFetcher({url: valid for url in cm.feeds.KEYLESS_ALERT_FEEDS.values()})
    result = cm.check_alerts_realtime(fetch, NO_SLEEP, 1.0)  # default feed_urls
    assert result.status == cm.PASS
    assert "5 alert feeds decodable" in result.detail


def test_alerts_realtime_never_gets_the_njt_feed_which_only_answers_a_post():
    """The split named in check_alerts_realtime's docstring, asserted from both
    sides so it cannot become an accidental gap.

    NJ Transit publishes an alerts feed and this app polls it, so it IS in the
    production table. But it answers only a POST carrying a token, and this check's
    fetcher GETs. Pointed at the full table it would report a permanent FAIL
    against a feed it never spoke to, and (worse, in a pull request context with no
    credentials) it would reach a live NJ Transit endpoint from a fork.

    The other side of the split lives in check_njt_realtime, which holds the run's
    one minted token; test_njt_realtime_checks_the_alerts_feed_through_the_door
    pins that the feed is checked SOMEWHERE, so this exclusion cannot quietly
    become "nobody checks NJT alerts".
    """
    assert "njt" in cm.feeds.ALERT_FEED_URLS, "the app does poll this feed"
    assert "njt" not in cm.feeds.KEYLESS_ALERT_FEEDS, "but not with a GET"
    valid = _rt_feed()
    fetch = FakeFetcher({url: valid for url in cm.feeds.ALERT_FEED_URLS.values()})
    result = cm.check_alerts_realtime(fetch, NO_SLEEP, 1.0)  # default feed_urls
    assert result.status == cm.PASS
    njt_calls = [url for url, _h, _p in fetch.calls if "njtransit" in url]
    assert njt_calls == [], f"alerts-realtime must not touch an NJT endpoint, got {njt_calls}"


# ---------------------------------------------------------------------------
# Bus realtime (key-gated, secret-safe)
# ---------------------------------------------------------------------------


def test_bus_realtime_skipped_without_key():
    fetch = FakeFetcher({})
    result = cm.check_bus_realtime(fetch, NO_SLEEP, 1000.0, None)
    assert result.status == cm.WARN
    assert not fetch.calls  # never even attempted


def test_bus_realtime_healthy_passes_and_hides_key():
    feed = _rt_feed(entities=[_vehicle("bus1")], header_ts=1000.0)
    fetch = FakeFetcher({"u": feed})
    result = cm.check_bus_realtime(fetch, NO_SLEEP, 1030.0, "secretkey", url="u")
    assert result.status == cm.PASS
    url, _headers, params = fetch.calls[0]
    assert params == {"key": "secretkey"}  # key rides as a param
    assert "secretkey" not in url  # never baked into the url


def test_bus_realtime_empty_feed_is_warn():
    fetch = FakeFetcher({"u": _rt_feed(header_ts=1000.0)})
    result = cm.check_bus_realtime(fetch, NO_SLEEP, 1030.0, "k", url="u")
    assert result.status == cm.WARN


def test_bus_realtime_stale_header_is_warn():
    # Vehicles present but the header is older than the freshness window.
    feed = _rt_feed(entities=[_vehicle("bus1")], header_ts=1000.0)
    fetch = FakeFetcher({"u": feed})
    result = cm.check_bus_realtime(fetch, NO_SLEEP, 1000.0 + cm.REALTIME_STALE_S + 60, "k", url="u")
    assert result.status == cm.WARN
    assert "older than" in result.detail


# ---------------------------------------------------------------------------
# Static: PATH (committed golden)
# ---------------------------------------------------------------------------


def test_path_static_golden_passes_and_returns_tables():
    zbytes = _zip_bytes(_fixture_txt_members("path_gtfs"))
    fetch = FakeFetcher({"u": zbytes})
    result, parsed = cm.check_path_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.PASS
    assert parsed is not None and parsed["stops"]["26733"]["name"].startswith("Newark")


def test_path_static_missing_stop_times_member_is_fail():
    members = _fixture_txt_members("path_gtfs")
    members.pop("stop_times.txt")
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, _parsed = cm.check_path_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert "stop_times.txt" in result.detail


def test_path_static_bad_zip_is_fail():
    fetch = FakeFetcher({"u": b"not a zip"})
    result, parsed = cm.check_path_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert parsed is None


def test_path_static_unreachable_is_fail():
    fetch = FakeFetcher({"u": 500})
    result, _parsed = cm.check_path_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL


# ---------------------------------------------------------------------------
# Static: ferry (committed golden + synthetic stop_times for the member check)
# ---------------------------------------------------------------------------


def _ferry_members_with_stop_times():
    # The trimmed ferry fixture omits stop_times.txt for size, but the real feed
    # ships it, so a faithful member check needs one present. A header-only stub
    # satisfies the structural check (ferry_static._parse_zip never reads it).
    members = _fixture_txt_members("ferry_gtfs")
    members["stop_times.txt"] = b"trip_id,stop_id,stop_sequence\n"
    return members


def test_ferry_static_golden_passes_and_returns_tables():
    fetch = FakeFetcher({"u": _zip_bytes(_ferry_members_with_stop_times())})
    result, parsed = cm.check_ferry_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.PASS
    assert parsed is not None and "ER" in parsed["routes"]


def test_ferry_static_missing_stop_times_member_is_fail():
    fetch = FakeFetcher({"u": _zip_bytes(_fixture_txt_members("ferry_gtfs"))})
    result, _parsed = cm.check_ferry_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert "stop_times.txt" in result.detail


def test_ferry_static_sends_courteous_user_agent():
    fetch = FakeFetcher({"u": _zip_bytes(_ferry_members_with_stop_times())})
    cm.check_ferry_static(fetch, NO_SLEEP, 1000.0, url="u")
    _url, headers, _params = fetch.calls[0]
    assert headers and headers.get("User-Agent") == feeds.PATH_USER_AGENT


# ---------------------------------------------------------------------------
# Static: subway (synthetic zip; no committed subway static golden exists)
# ---------------------------------------------------------------------------


_SUBWAY_SHAPES_COLS = b"shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon\n"
# One line of route 1, two points: what the monitor's WARN for geometry that draws
# nothing (check_subway_static) needs in order to stay quiet.
_DRAWABLE_SHAPES = _SUBWAY_SHAPES_COLS + b"1..N01R,1,40.7,-74.0\n1..N01R,2,40.71,-74.01\n"


def _subway_members(n_stops):
    """A synthetic subway archive carrying every member the app requires, and what the
    app's always-gate asks of them since the monitor runs it (claude/static-rule-siblings,
    D6): stop S0 is a parent station, one trip names route 1, one call joins that trip
    to S0, and one transfers row crosses two stops. Plus a shapes.txt that draws one
    line: the monitor checks presence, runs the gate, parses stops and stations, and
    WARNs on geometry that draws nothing."""
    stops = _subway_stops_csv(n_stops).replace(
        b"S0,Station 0,40.7000,-73.9000,0", b"S0,Station 0,40.7000,-73.9000,1"
    )
    return {
        "stops.txt": stops,
        "shapes.txt": _DRAWABLE_SHAPES,
        "trips.txt": b"route_id,service_id,trip_id\n1,wk,T1\n",
        "stop_times.txt": b"trip_id,stop_id,stop_sequence\nT1,S0,1\n",
        "transfers.txt": b"from_stop_id,to_stop_id,transfer_type\nS1,S2,2\n",
    }


def test_subway_static_healthy_synthetic_passes():
    members = _subway_members(120)
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, parsed = cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.PASS
    assert parsed is not None and len(parsed["stops"]) == 120


def test_subway_static_too_few_stops_is_fail():
    members = _subway_members(5)
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, _parsed = cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL


# THE APP'S REQUIRED MEMBERS, WRITTEN OUT BY HAND, for the reason test_static_shared's
# EXPECTED_REQUIRED is: a parametrization read from the module under test cannot notice the
# module doing less. Each one missing is a FAIL naming it.
SUBWAY_REQUIRED = ["stop_times.txt", "stops.txt", "transfers.txt", "trips.txt"]


@pytest.mark.parametrize("missing", SUBWAY_REQUIRED)
def test_subway_static_missing_required_member_is_fail(missing):
    members = _subway_members(120)
    del members[missing]
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, _parsed = cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert missing in result.detail


def test_subway_static_missing_shapes_is_a_warn_naming_it():
    """shapes.txt left the app's required list on claude/a02-publication-validation
    (geometry stays decorative: a publication without usable lines is served, with
    shapes.txt named as a degraded member), so upstream dropping it is a WARN here, a
    human look, as NJ Transit's shapes.txt is, and never the FAIL that exits the run."""
    members = _subway_members(120)
    del members["shapes.txt"]
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, parsed = cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.WARN
    assert "shapes.txt" in result.detail
    assert parsed is not None and len(parsed["stops"]) == 120


@pytest.mark.parametrize(
    "shapes",
    [
        _SUBWAY_SHAPES_COLS,
        _DRAWABLE_SHAPES.replace(b"1..N01R", b"1-N01R"),
        _SUBWAY_SHAPES_COLS + b"1..N01R,1,40.7\xff,-74.0\n1..N01R,2,40.71,-74.01\n",
        _SUBWAY_SHAPES_COLS + b"1..N01R,1,40.7,-74.0\n1..N02R,1,40.71,-74.01\n",
    ],
    ids=["header only", "format drift", "one 0xFF", "one point per shape"],
)
def test_subway_static_shapes_that_draw_nothing_is_a_warn(shapes):
    """PRESENT IS NOT DRAWING (the A02 branch's review). The app promotes such a
    publication on a cold start with every line gone (the two-mode rule), so presence
    alone would pass the very publication the next deploy serves without lines. Asked of
    the app's own route-lines gate, not of the loader's output: the loader keeps a
    one-point polyline, which draws nothing and which that gate refuses (the second
    round). A WARN, as the member's absence is, carrying the gate's reason."""
    members = _subway_members(120)
    members["shapes.txt"] = shapes
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, parsed = cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.WARN
    assert "shapes.txt draws no route lines" in result.detail
    assert parsed is not None and parsed["geometry"] is not None
    assert parsed["geometry"].startswith("shapes.txt ")
    assert len(parsed["stops"]) == 120


def test_subway_static_drawable_shapes_raise_no_warn():
    """The converse, so the WARN above cannot pass by warning on everything."""
    fetch = FakeFetcher({"u": _zip_bytes(_subway_members(120))})
    result, parsed = cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.PASS
    assert parsed is not None and parsed["geometry"] is None
    assert [r["route"] for r in parsed["shapes"]] == ["1"]


def test_the_monitor_requires_what_the_app_requires():
    """Review finding H8, closed on the operator's ruling: the monitor's subway list
    stayed ("stops.txt", "shapes.txt") while the app's grew to five, so a publication
    production refuses passed the drift check. The two are held equal here, and each is
    held to the hand-written list, so neither can move without a test moving. The app's
    list is four since shapes.txt became decorative, and the monitor watches it instead."""
    assert sorted(cm.SUBWAY_REQUIRED_MEMBERS) == SUBWAY_REQUIRED
    assert sorted(cm.static_data._REQUIRED_MEMBERS) == SUBWAY_REQUIRED
    assert cm.SUBWAY_WATCHED_MEMBERS == ("shapes.txt",)


# ---------------------------------------------------------------------------
# The app's own publication gates (claude/static-rule-siblings, D6)
# ---------------------------------------------------------------------------


def test_the_monitor_runs_the_gate_each_loader_runs():
    """Written out by hand, as SUBWAY_REQUIRED is: each loader's publication gate, the
    function its cached check and its staged download run (test_static_shared's Loader
    table and test_njt_static pin that side). The monitor asks these, not a copy."""
    assert cm.STATIC_GATES == {
        "subway-static": cm.static_data.validate_subway_archive,
        "railroad-static": cm.railroad_static.validate_railroad_publication,
        "path-static": cm.path_static.validate_path_publication,
        "ferry-static": cm.ferry_static.validate_ferry_publication,
        "njt-static": cm.njt_static.validate_njt_publication,
    }


# THE ROSTER: every member list the monitor keeps beside a loader's, both held to one
# hand-written list. routes.txt was missing from the railroad's, PATH's and the ferry's
# until claude/static-rule-siblings.
ROSTER = [
    ("subway", "SUBWAY_REQUIRED_MEMBERS", "static_data", SUBWAY_REQUIRED),
    (
        "railroad",
        "RAILROAD_REQUIRED_MEMBERS",
        "railroad_static",
        ["routes.txt", "shapes.txt", "stops.txt", "trips.txt"],
    ),
    (
        "path",
        "PATH_REQUIRED_MEMBERS",
        "path_static",
        ["routes.txt", "shapes.txt", "stop_times.txt", "stops.txt", "trips.txt"],
    ),
    (
        "ferry",
        "FERRY_REQUIRED_MEMBERS",
        "ferry_static",
        ["routes.txt", "shapes.txt", "stop_times.txt", "stops.txt", "trips.txt"],
    ),
    (
        "njt",
        "NJT_REQUIRED_MEMBERS",
        "njt_static",
        [
            "agency.txt",
            "calendar_dates.txt",
            "routes.txt",
            "stop_times.txt",
            "stops.txt",
            "trips.txt",
        ],
    ),
]


@pytest.mark.parametrize(
    ("_name", "mirror", "loader", "expected"), ROSTER, ids=[r[0] for r in ROSTER]
)
def test_each_mirrored_member_list_is_its_loaders(_name, mirror, loader, expected):
    assert sorted(getattr(cm, mirror)) == expected
    assert sorted(getattr(cm, loader)._REQUIRED_MEMBERS) == expected


def _refused_in_its_words(detail: str, system: str, words: str) -> bool:
    return (
        f"the app refuses this publication, so a deploy now would serve no {system} ({words}"
        in detail
    )


def test_subway_static_a_publication_the_app_refuses_is_a_fail_in_its_words():
    """One 0xFF deep in trips.txt, which the monitor's own reads (members, stops,
    stations, shapes) never open and the app's always-gate does: before D6 this passed,
    and a deploy's cold start would have refused it and served no subway. The stops are
    still returned for the realtime decode. A publication the gate passes is unchanged
    (test_subway_static_healthy_synthetic_passes)."""
    members = _subway_members(120)
    filler = b"".join(b"1,wk,F%d\n" % i for i in range(400))
    members["trips.txt"] += filler + b"1,wk,T\xff2\n"
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, parsed = cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert _refused_in_its_words(
        result.detail, "subway", "trips.txt is not readable as CSV ('utf-8' codec can't decode"
    )
    assert parsed is not None and len(parsed["stops"]) == 120


def test_railroad_static_a_publication_the_app_refuses_is_a_fail_for_that_system():
    """LIRR's trips.txt carries one 0xFF the monitor's stops parse never reads; the
    railroad's publication gate refuses it, under LIRR's name, and Metro-North's
    publication, which the gate passes, adds nothing to the detail."""
    trips = b"trip_id,route_id\nT1,1\n" + b"".join(b"F%d,1\n" % i for i in range(400))
    lirr = _railroad_zip(240, **{"trips.txt": trips + b"T\xff2,1\n"})
    fetch = FakeFetcher({"lirr": lirr, "mnr": _railroad_zip(120)})
    result, parsed = cm.check_railroad_static(
        fetch, NO_SLEEP, 1000.0, urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert result.status == cm.FAIL
    assert result.detail.startswith("LIRR ")
    assert _refused_in_its_words(result.detail, "LIRR", "trips.txt is not readable as CSV (")
    assert "MNR" not in _reasons(result)
    assert set(parsed) == {"LIRR", "MNR"}


def test_path_static_a_publication_the_app_refuses_is_a_fail_in_its_words():
    """A header-only routes.txt: the monitor's PATH check has no route floor, the app's
    gate does (a publication with no route names is one it will not serve)."""
    members = _fixture_txt_members("path_gtfs")
    members["routes.txt"] = members["routes.txt"].split(b"\n")[0] + b"\n"
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, _parsed = cm.check_path_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert _refused_in_its_words(result.detail, "PATH", "routes.txt yielded no usable routes)")


def test_ferry_static_a_publication_the_app_refuses_is_a_fail_not_a_crash():
    """The ferry's gate reads what its parse reads, so a refusal arrives with the parse's
    own failure: here trips.txt's DEFLATE stream is damaged, and zlib.error, outside the
    three classes the check used to catch, ended the whole run before it. Now the check
    catches the app's classes and reports both, the refusal in the gate's words."""
    archive = damaged_stream(_zip_bytes(_ferry_members_with_stop_times()), "trips.txt")
    fetch = FakeFetcher({"u": archive})
    result, parsed = cm.check_ferry_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert result.detail.startswith("unparseable (Error -3 while decompressing data")
    assert _refused_in_its_words(result.detail, "NYC Ferry", "trips.txt is not readable (error: ")
    assert parsed is None


def test_njt_static_a_publication_the_app_refuses_is_a_fail_and_costs_no_mint():
    """A header-only trips.txt: no NJ Transit floor in the monitor counts trips, and the
    app's gate refuses a feed whose stops can never carry a train. The gate reads the
    archive the run already holds, so the run still mints exactly once."""
    head = _NJT_TRIPS.split("\n")[0] + "\n"
    fetch = _njt_fetch(**{NJT_DATA: _njt_zip(**{"trips.txt": head})})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert _refused_in_its_words(result.detail, "NJ Transit", "trips.txt yielded no usable trips)")
    assert [url for url, _h, _p in fetch.calls].count(NJT_TOKEN) == 1


def test_the_monitor_warns_through_each_decorative_gate_the_app_runs():
    """The members a deploy serves without (claude/static-rule-siblings, D3), and the
    gate that decides each, written out by hand as STATIC_GATES is: the monitor WARNs
    in that gate's words and watches the member's presence at WARN too."""
    assert cm.DECORATIVE_GATES == {
        "subway-static": cm.static_data.validate_subway_geometry,
        "railroad-static": cm.railroad_static.validate_railroad_stop_times,
        "njt-static": cm.njt_static.validate_njt_geometry,
    }
    assert cm.SUBWAY_WATCHED_MEMBERS == ("shapes.txt",)
    assert cm.RAILROAD_WATCHED_MEMBERS == ("stop_times.txt",)
    assert cm.NJT_WATCHED_MEMBERS == ("shapes.txt",)


@pytest.mark.parametrize(
    ("stop_times", "words"),
    [
        (b"trip_id,stop_id,stop_sequence\n", "stop_times.txt yielded no usable stop times"),
        (
            b"trip_id,stop_id,stop_sequence\nNOPE,R0,1\n",
            "stop_times.txt yielded no usable routes-per-station index",
        ),
        (None, "missing members: stop_times.txt"),
    ],
    ids=["header only", "joins no trip", "absent"],
)
def test_railroad_static_a_publication_without_its_index_is_a_warn(stop_times, words):
    """A LIRR publication the app serves without its routes-per-station index (promoted
    on a cold start, the member named degraded) reads WARN in the index gate's words, or
    as a missing member, never FAIL, and Metro-North adds nothing (the review of
    claude/static-rule-siblings: the monitor never asked this gate)."""
    if stop_times is None:
        with zipfile.ZipFile(io.BytesIO(_railroad_zip(240))) as zf:
            lirr = _zip_bytes({n: zf.read(n) for n in zf.namelist() if n != "stop_times.txt"})
    else:
        lirr = _railroad_zip(240, **{"stop_times.txt": stop_times})
    fetch = FakeFetcher({"lirr": lirr, "mnr": _railroad_zip(120)})
    result, _parsed = cm.check_railroad_static(
        fetch, NO_SLEEP, 1000.0, urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert result.status == cm.WARN, result.detail
    assert result.detail.startswith("LIRR ") and words in result.detail
    assert "MNR" not in _reasons(result)


@pytest.mark.parametrize(
    ("shapes", "words"),
    [
        ("damaged", "shapes.txt is not readable (error: "),
        ("header only", "shapes.txt yielded no usable route lines"),
    ],
)
def test_njt_static_a_publication_whose_lines_do_not_draw_is_a_warn(shapes, words):
    """NJ Transit's shapes.txt present and drawing nothing (A02b's publication among
    them): the app promotes it on a cold start without lines, so the monitor WARNs in
    the geometry gate's words, as it does for the subway, and still mints once. It
    passed before the review of claude/static-rule-siblings, which watched presence."""
    archive = (
        damaged_stream(_njt_zip(), "shapes.txt")
        if shapes == "damaged"
        else _njt_zip(**{"shapes.txt": _NJT_SHAPES.split("\n")[0] + "\n"})
    )
    fetch = _njt_fetch(**{NJT_DATA: archive})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.WARN, result.detail
    assert "shapes.txt draws no route lines" in result.detail and words in result.detail
    assert [url for url, _h, _p in fetch.calls].count(NJT_TOKEN) == 1


def test_njt_static_bands_the_span_the_gate_guards():
    """The band reads the gate's own span (njt_static.service_span): a publication that
    adopts calendar.txt, running to 20271231, with a calendar_dates.txt of removals only,
    is one the app serves, and the monitor used to FAIL it as scheduling no service days
    from calendar_dates alone (the review of claude/static-rule-siblings)."""
    calendar = (
        "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date\n"
        "S,1,1,1,1,1,1,1,20260101,20271231\n"
    )
    archive = _njt_zip(
        **{
            "calendar.txt": calendar,
            "calendar_dates.txt": "service_id,date,exception_type\nS,20260901,2\n",
        }
    )
    result, _parsed = _check_njt(_njt_fetch(**{NJT_DATA: archive}))
    assert result.status == cm.PASS, result.detail
    assert "service through 20271231" in result.detail


def test_a_rotted_central_directory_is_a_fail_in_every_check_not_a_crash():
    """A bit-rotted central-directory offset: the gate (a file) refuses it as OSError, and
    the check's own reads from the fetched bytes raised ValueError, outside the classes
    the parse arms caught, which ended the whole run before any FAIL was written (the
    review of claude/static-rule-siblings). Each check now reports FAIL with the gate's
    refusal beside the parse's failure."""
    rotted = {
        "subway": bad_central_directory_offset(
            _zip_bytes({**_subway_members(120), "feed_info.txt": b"feed_end_date\n20991231\n"})
        ),
        "railroad": bad_central_directory_offset(_railroad_zip(240)),
    }
    subway, _ = cm.check_subway_static(
        FakeFetcher({"u": rotted["subway"]}), NO_SLEEP, 1000.0, url="u"
    )
    railroad, _ = cm.check_railroad_static(
        FakeFetcher({"lirr": rotted["railroad"], "mnr": _railroad_zip(120)}),
        NO_SLEEP,
        1000.0,
        urls={"LIRR": "lirr", "MNR": "mnr"},
    )
    for result, system in ((subway, "subway"), (railroad, "LIRR")):
        assert result.status == cm.FAIL, result.detail
        assert "unparseable (" in result.detail
        assert f"the app refuses this publication, so a deploy now would serve no {system}" in (
            result.detail
        )


def test_subway_static_parse_does_not_leak_module_path():
    # _parse_subway_bytes swaps a module constant during the parse; it must be
    # restored afterward so nothing else in the process sees the temp path.
    original = cm.static_data.SUBWAY_GTFS_ZIP
    members = _subway_members(120)
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    cm.check_subway_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert cm.static_data.SUBWAY_GTFS_ZIP == original


# ---------------------------------------------------------------------------
# Static: railroad (synthetic zips for both systems)
# ---------------------------------------------------------------------------


def _railroad_zip(n_stops, **members):
    """Every member railroad_static requires, the one route its publication gate (which
    the monitor runs since claude/static-rule-siblings, D6) asks routes.txt for, and a
    stop_times.txt whose one call joins a trip of that route, which its index gate (the
    monitor's WARN since the same branch's review) asks for."""
    return _zip_bytes(
        {
            "stops.txt": _railroad_stops_csv(n_stops),
            "trips.txt": b"trip_id,route_id\nT1,1\n",
            "shapes.txt": b"shape_id\n",
            "routes.txt": b"route_id,route_long_name\n1,Main Line\n",
            "stop_times.txt": b"trip_id,stop_id,stop_sequence\nT1,R0,1\n",
            **members,
        }
    )


def test_railroad_static_healthy_synthetic_passes():
    fetch = FakeFetcher({"lirr": _railroad_zip(240), "mnr": _railroad_zip(120)})
    result, parsed = cm.check_railroad_static(
        fetch, NO_SLEEP, 1000.0, urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert result.status == cm.PASS
    assert set(parsed) == {"LIRR", "MNR"}


def test_railroad_static_too_few_stops_is_fail():
    fetch = FakeFetcher({"lirr": _railroad_zip(3), "mnr": _railroad_zip(120)})
    result, _parsed = cm.check_railroad_static(
        fetch, NO_SLEEP, 1000.0, urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert result.status == cm.FAIL
    # The reasons alone: every railroad detail now ends with "LIRR archive ...".
    assert _reasons(result) == "LIRR only 3 stops (< 20)"


# ---------------------------------------------------------------------------
# feed_info end-date banding
# ---------------------------------------------------------------------------


def _zip_with_feed_info(end_date):
    body = f"feed_end_date\n{end_date}\n".encode()
    return _zip_bytes({"stops.txt": b"stop_id\n", "feed_info.txt": body})


def _end_date_status(end_date, now, key="unittest"):
    # key defaults to a feed that is never in ACKNOWLEDGED_EXPIRED_FEEDS, so the
    # banding tests below see the plain (un-acknowledged) FAIL/WARN/PASS behavior.
    tz = feeds.NYC_TZ
    with zipfile.ZipFile(io.BytesIO(_zip_with_feed_info(end_date))) as zf:
        return cm._feed_end_date_status(key, zf, set(zf.namelist()), now, tz)


def test_feed_end_date_future_is_pass():
    now = _et(2026, 7, 10, 12, 0)
    end = _yyyymmdd(now + 200 * 86400, feeds.NYC_TZ)
    status, _detail = _end_date_status(end, now)
    assert status == cm.PASS


def test_feed_end_date_within_window_is_warn():
    now = _et(2026, 7, 10, 12, 0)
    end = _yyyymmdd(now + 10 * 86400, feeds.NYC_TZ)
    status, _detail = _end_date_status(end, now)
    assert status == cm.WARN


def test_feed_end_date_past_is_fail():
    now = _et(2026, 7, 10, 12, 0)
    end = _yyyymmdd(now - 10 * 86400, feeds.NYC_TZ)
    status, _detail = _end_date_status(end, now)
    assert status == cm.FAIL


def test_feed_end_date_absent_is_none():
    tz = feeds.NYC_TZ
    with zipfile.ZipFile(io.BytesIO(_zip_bytes({"stops.txt": b"stop_id\n"}))) as zf:
        assert cm._feed_end_date_status("unittest", zf, set(zf.namelist()), 1000.0, tz) is None


def test_feed_end_date_far_future_sentinel_does_not_crash():
    # A "never expires" sentinel (99991231) overflows datetime.max when the
    # one-day grace is added. That must be swallowed to None (healthy), not raised
    # as an OverflowError that would abort the whole monitor run.
    now = _et(2026, 7, 10, 12, 0)
    assert _end_date_status("99991231", now) is None


# ---------------------------------------------------------------------------
# ACKNOWLEDGED_EXPIRED_FEEDS: an acknowledged expired feed downgrades to WARN
# ---------------------------------------------------------------------------


def test_feed_end_date_acknowledged_expired_is_warn_with_reason(monkeypatch):
    # An expired feed listed in ACKNOWLEDGED_EXPIRED_FEEDS for its exact end date
    # downgrades FAIL -> WARN and carries the reason text, so the condition is still
    # surfaced every run rather than silenced. Uses a synthetic entry so the test
    # holds independently of whatever real acknowledgments the allowlist carries.
    now = _et(2026, 7, 10, 12, 0)
    end = _yyyymmdd(now - 10 * 86400, feeds.NYC_TZ)
    reason = "2026-07-10: upstream frozen, topology verified live"
    monkeypatch.setitem(cm.ACKNOWLEDGED_EXPIRED_FEEDS, ("acktest", end), reason)
    status, detail = _end_date_status(end, now, key="acktest")
    assert status == cm.WARN
    assert reason in detail
    assert end in detail  # still names the expired date, just downgraded


def test_feed_end_date_acknowledgment_pinned_to_exact_date(monkeypatch):
    # The acknowledgment is pinned to the EXACT expired date: a different past date
    # for the same feed still FAILs, so a future republish that later expires cannot
    # be silently covered by a stale acknowledgment.
    now = _et(2026, 7, 10, 12, 0)
    acked = _yyyymmdd(now - 10 * 86400, feeds.NYC_TZ)
    other = _yyyymmdd(now - 40 * 86400, feeds.NYC_TZ)
    monkeypatch.setitem(cm.ACKNOWLEDGED_EXPIRED_FEEDS, ("acktest", acked), "reason")
    status, detail = _end_date_status(other, now, key="acktest")
    assert status == cm.FAIL
    assert "acknowledged" not in detail


def test_feed_end_date_acknowledgment_scoped_to_feed_key(monkeypatch):
    # The acknowledgment is scoped to ITS feed: the same expired date on a DIFFERENT
    # feed key FAILs, so acknowledging one feed never downgrades another.
    now = _et(2026, 7, 10, 12, 0)
    end = _yyyymmdd(now - 10 * 86400, feeds.NYC_TZ)
    monkeypatch.setitem(cm.ACKNOWLEDGED_EXPIRED_FEEDS, ("acktest", end), "reason")
    status, _detail = _end_date_status(end, now, key="otherfeed")
    assert status == cm.FAIL


def test_feed_end_date_unacknowledged_past_is_fail():
    # Existing behavior pinned: a past date for a feed with NO acknowledgment FAILs
    # and carries no acknowledgment text.
    now = _et(2026, 7, 10, 12, 0)
    end = _yyyymmdd(now - 10 * 86400, feeds.NYC_TZ)
    status, detail = _end_date_status(end, now, key="unlisted")
    assert status == cm.FAIL
    assert "acknowledged" not in detail


def test_feed_end_date_acknowledgment_does_not_touch_soon_expiring_warn(monkeypatch):
    # Acknowledgment applies only to ALREADY-past dates. A feed whose date is still
    # in the future but within the warn window gets the plain "within N days" WARN,
    # never the acknowledgment reason (its exact past date is not the future one).
    now = _et(2026, 7, 10, 12, 0)
    soon = _yyyymmdd(now + 10 * 86400, feeds.NYC_TZ)
    monkeypatch.setitem(cm.ACKNOWLEDGED_EXPIRED_FEEDS, ("acktest", soon), "reason")
    status, detail = _end_date_status(soon, now, key="acktest")
    assert status == cm.WARN
    assert "within" in detail
    assert "acknowledged" not in detail


def test_path_expired_feed_is_acknowledged_as_warn():
    # Pins the live acknowledgment this change exists for: PATH's expired 20260601
    # feed_end_date downgrades to WARN carrying the reason, not FAIL. When Trillium
    # republishes and the entry is removed from ACKNOWLEDGED_EXPIRED_FEEDS, this test
    # fails on purpose, the reminder to re-verify and drop it.
    assert ("path", "20260601") in cm.ACKNOWLEDGED_EXPIRED_FEEDS
    now = _et(2026, 7, 12, 12, 0)  # after 20260601
    status, detail = _end_date_status("20260601", now, key="path")
    assert status == cm.WARN
    assert cm.ACKNOWLEDGED_EXPIRED_FEEDS[("path", "20260601")] in detail


def test_check_path_static_acknowledged_expired_feed_is_warn_not_fail():
    # End to end through check_path_static (proving the "path" key is threaded to
    # _feed_end_date_status and the WARN folds into the Result): an otherwise-healthy
    # PATH zip carrying the expired 20260601 feed_end_date returns WARN, not FAIL,
    # and still yields the parsed tables the realtime check needs.
    members = _fixture_txt_members("path_gtfs")
    members["feed_info.txt"] = b"feed_end_date\n20260601\n"
    now = _et(2026, 7, 12, 12, 0)  # after 20260601
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, parsed = cm.check_path_static(fetch, NO_SLEEP, now, url="u")
    assert result.status == cm.WARN
    assert "20260601" in result.detail
    assert parsed is not None and parsed["stops"]["26733"]["name"].startswith("Newark")


def test_check_path_static_acknowledged_expired_plus_structural_fail_is_fail():
    # The acknowledgment must not weaken OTHER failure modes on the same feed. A PATH
    # zip that is BOTH acknowledged-expired (20260601) AND structurally broken (here
    # the 26733=Newark identity check fails) must still FAIL: the ack only appends a
    # WARN via _apply_end_status, and _worst folds it with the concurrent FAIL rather
    # than letting the downgrade mask a genuine break. Renaming 26733 keeps the zip
    # parseable (so this exercises the fold, not the early unparseable-return path).
    members = _fixture_txt_members("path_gtfs")
    members["feed_info.txt"] = b"feed_end_date\n20260601\n"
    members["stops.txt"] = members["stops.txt"].replace(b"26733,,,Newark,", b"26733,,,Elsewhere,")
    now = _et(2026, 7, 12, 12, 0)  # after 20260601
    fetch = FakeFetcher({"u": _zip_bytes(members)})
    result, _parsed = cm.check_path_static(fetch, NO_SLEEP, now, url="u")
    assert result.status == cm.FAIL
    assert "26733" in result.detail  # the structural failure, not silenced by the ack WARN


def _subway_zip_with_feed_info(end_date):
    return _zip_bytes(
        {
            **_subway_members(120),
            "feed_info.txt": f"feed_end_date\n{end_date}\n".encode(),
        }
    )


def test_static_check_folds_expired_feed_info_into_fail():
    # End to end (not just the helper): a static zip whose feed_end_date is past
    # must make check_*_static return FAIL, proving _apply_end_status folds the
    # end-date result into the real check Result.
    now = _et(2026, 7, 10, 12, 0)
    past = _yyyymmdd(now - 10 * 86400, feeds.NYC_TZ)
    fetch = FakeFetcher({"u": _subway_zip_with_feed_info(past)})
    result, _parsed = cm.check_subway_static(fetch, NO_SLEEP, now, url="u")
    assert result.status == cm.FAIL
    assert "past" in result.detail


def test_static_check_folds_soon_expiring_feed_info_into_warn():
    now = _et(2026, 7, 10, 12, 0)
    soon = _yyyymmdd(now + 10 * 86400, feeds.NYC_TZ)
    fetch = FakeFetcher({"u": _subway_zip_with_feed_info(soon)})
    result, _parsed = cm.check_subway_static(fetch, NO_SLEEP, now, url="u")
    assert result.status == cm.WARN
    assert "within" in result.detail


# ---------------------------------------------------------------------------
# Production /api/status
# ---------------------------------------------------------------------------


def _status_json(**overrides):
    base = {
        "subway_static": "ready",
        "railroad_static": "ready",
        "path_static": "ready",
        "ferry_static": "ready",
        # NJT's fourth state is acceptable here BY DESIGN (15a): a deployment given
        # no NJ Transit credentials makes no network call at all, and failing on
        # that would paint every non-NJT deployment permanently red. The
        # njt_static-specific bands are asserted separately below.
        "njt_static": "ready",
        "feeds": {"subway": {"age_s": 5.0}, "buses": {"age_s": 8.0}},
        # age_s is part of a healthy alerts payload: the poll-level age is what
        # catches a TOTAL outage, where the per-system map freezes and looks fine.
        "alerts": {"age_s": 30.0, "degraded_systems": []},
        # CONTRACT 6.3: a healthy deployment serves the ladder's counts per railroad,
        # and 24 withheld LIRR trains is what the committed evening looks like with
        # nothing wrong, so the happy path carries a non-zero `suppressed` deliberately.
        # A release older than 6.3 serves no such key, which is its own band below.
        "railroad_positions": {
            "LIRR": {
                "reported": 27,
                "estimated": 6,
                "qualified": 11,
                "placed": 0,
                "suppressed": 24,
            },
            "MNR": {"reported": 33, "estimated": 0, "qualified": 0, "placed": 0, "suppressed": 0},
        },
        # What a healthy NJ Transit decode finds about its trains' identities, by kind
        # (the 2026-11-22 incident): every joined train the train its schedule says it is.
        "njt_feeds": {
            "total": 1,
            "ok": 1,
            "failed": [],
            "joined": 51,
            "checked": 51,
            "number_mismatches": 0,
            "no_identity": 0,
            "repeated_identity": 0,
        },
    }
    base.update(overrides)
    return json.dumps(base).encode()


_PROD_BASE = "https://app.example"
_PROD_STATUS = f"{_PROD_BASE}/api/status"
_PROD_HEALTH = f"{_PROD_BASE}/healthz"
_PROD_NJT_ROUTES = f"{_PROD_BASE}/api/njt-routes"
_PROD_SERVED_AT = 1000.0

# NOTE what _status_json deliberately does NOT carry: served_at. Several tests
# below depend on its absence to reach the "cannot age this honestly" branches, so
# the happy path adds it explicitly rather than the builder defaulting it.


def _njt_routes_json(routes=None):
    """An /api/njt-routes body. The default is the 15c shape: twelve routes, each
    with drawable geometry. `polylines` is a LIST of polylines and each polyline is
    a list of [lat, lon] pairs, so a route's point count is the total across all of
    them and a route with no geometry is [] rather than [[]]."""
    if routes is None:
        routes = [(str(i), 40) for i in range(1, 13)]
    return json.dumps(
        [
            {
                "route": route,
                "name": f"Line {route}",
                "color": "EF3E42",
                "text_color": None,
                "polylines": [[[40.7 + n / 1000, -74.0] for n in range(points)]] if points else [],
            }
            for route, points in routes
        ]
    ).encode()


def _healthz_json(**overrides):
    """A healthy /healthz body. `degraded` present and empty is the healthy shape,
    not an omission: the monitor treats an ABSENT key as an unwatched deployment."""
    body = {"status": "pass", "degraded": []}
    body.update(overrides)
    return json.dumps(body).encode()


# The one subway board the production section reads (contract 6.2). Spelled out
# rather than built from cm.PRODUCTION_BOARD_STATION, so re-picking the station is a
# decision a test has to be told about.
_PROD_BOARD = f"{_PROD_BASE}/api/subway-arrivals/G08"

# The upstream subway headers run_all hands check_production, with every contributor
# on the healthy board current. That is what lets the healthy board's
# distinguishability line PASS on "nothing to distinguish" instead of WARNing on
# "nothing to judge by", which is what it says when no reading is handed over at all.
_HEALTHY_UPSTREAM = {"ACE": _PROD_SERVED_AT - 5.0, "BDFM": _PROD_SERVED_AT - 10.0}


def _board_json(clocks=None, *, rows=2, served_at=_PROD_SERVED_AT, **overrides):
    """A /api/subway-arrivals board in the contract 6.1 shape. `clocks` maps each
    contributor to its own content clock; the default is the healthy two-contributor
    board Forest Hills serves, ACE five seconds behind and BDFM ten. The envelope's
    feed_timestamp follows the production union rule: the oldest contributor, or null
    when any contributor cannot be dated."""
    if clocks is None:
        clocks = {"ACE": served_at - 5.0, "BDFM": served_at - 10.0}
    values = list(clocks.values())
    body = {
        "fetched_at": served_at - 1.0,
        "feed_timestamp": None if not values or None in values else min(values),
        "station_id": "G08",
        "station_name": "Forest Hills-71 Av",
        "directions": {
            "Northbound": [
                {"route_id": "E", "trip_id": f"e-{n}", "arrival": served_at + 60.0 * (n + 1)}
                for n in range(rows)
            ],
            "Southbound": [],
        },
        "served_at": served_at,
        "systems": {
            group: {
                "fetched_at": served_at - 1.0,
                "feed_timestamp": clock,
                "ok": True,
                "retained_since": None,
                "routes": ["E"],
            }
            for group, clock in clocks.items()
        },
    }
    body.update(overrides)
    return json.dumps(body).encode()


def _healthy_prod(*, health=None, advance=None, njt_routes=None, board=None, **status_overrides):
    """Every URL check_production probes, wired for the full happy path.

    /api/status is a LIST, which FakeFetcher consumes one entry per call, so the
    two replay probes see served_at advance the way a live deployment's does. A
    single body would replay itself and fail the served_at witness, which is the
    point of that witness and would otherwise make every production test here
    look like a caching proxy. The board is the healthy two-contributor one unless
    `board` says otherwise, in any form FakeFetcher accepts.
    """
    gap = cm.PRODUCTION_REPLAY_PROBE_GAP_S if advance is None else advance
    return FakeFetcher(
        {
            _PROD_STATUS: [
                _status_json(served_at=_PROD_SERVED_AT, **status_overrides),
                _status_json(served_at=_PROD_SERVED_AT + gap, **status_overrides),
            ],
            _PROD_HEALTH: _healthz_json() if health is None else health,
            _PROD_NJT_ROUTES: _njt_routes_json(njt_routes),
            _PROD_BOARD: _board_json() if board is None else board,
        }
    )


def test_production_unset_url_is_fail_not_a_silent_skip():
    # R4 CHANGED THIS: an unset MONITOR_STATUS_URL used to WARN-skip the whole
    # production section, so a completely unmonitored deployment looked exactly like
    # a healthy one (green). Silence must be chosen, never defaulted.
    fetch = FakeFetcher({})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, None)
    assert len(results) == 1 and results[0].status == cm.FAIL
    assert not fetch.calls  # still no request attempted
    detail = results[0].detail
    # The message has to TEACH, since whoever sees it may not know the variable.
    assert "MONITOR_STATUS_URL" in detail  # names the variable
    assert "base URL" in detail  # says what it holds
    assert "Secrets and variables" in detail and "Variables" in detail  # says where
    assert "MONITOR_SKIP_PRODUCTION" in detail  # offers the legitimate way out


def test_production_explicit_skip_is_warn():
    # The escape hatch for the legitimate cases (a fork, a local dispatch run with
    # no deployment). It is a WARN, and it says out loud that it was deliberate, so
    # the summary never implies production was checked when it was not.
    fetch = FakeFetcher({})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, None, skip=True)
    assert len(results) == 1 and results[0].status == cm.WARN
    assert "MONITOR_SKIP_PRODUCTION" in results[0].detail
    assert not fetch.calls


def test_production_explicit_skip_wins_even_with_a_url_set():
    # Opting out is unconditional: it must not silently start probing just because
    # a stale variable is still lying around in the environment.
    fetch = FakeFetcher({"https://app.example/api/status": _status_json()})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example", skip=True)
    assert len(results) == 1 and results[0].status == cm.WARN
    assert not fetch.calls


@pytest.mark.parametrize(
    "configured",
    [
        "https://app.example",  # the documented base form
        "https://app.example/",  # base with a trailing slash
        "https://app.example/api/status",  # the full status URL an operator pastes
        "https://app.example/api/status/",  # ...with a trailing slash
    ],
    ids=["base", "base-slash", "full-status", "full-status-slash"],
)
def test_production_accepts_both_url_forms(configured):
    # THE 2026-07-24 INCIDENT: the variable holds a base and the monitor appends
    # /api/status, but the instinct is to paste the status URL you were just
    # looking at, which produced /api/status/api/status and a baffling 404 FAIL.
    # Every form must resolve to the same single request.
    fetch = _healthy_prod()
    results = cm.check_production(
        fetch, NO_SLEEP, 1000.0, configured, upstream_subway_headers=_HEALTHY_UPSTREAM
    )
    # ALL FOUR paths resolve off the one variable, in every form. F1 added /healthz
    # without adding a second environment variable, 15c added /api/njt-routes the
    # same way and contract 6.2 the subway board, so the form that used to be only
    # about /api/status is now also what proves every extra probe is pointed at the
    # same deployment. The board is read EXACTLY ONCE: both of its lines judge the
    # one body.
    assert [call[0] for call in fetch.calls] == [
        _PROD_STATUS,
        _PROD_STATUS,
        _PROD_HEALTH,
        _PROD_NJT_ROUTES,
        _PROD_BOARD,
    ]
    assert all(r.status == cm.PASS for r in results)


def test_production_healthy_is_all_pass():
    """THE GREEN PATH. A monitor that cries wolf gets muted, so a deployment with
    nothing wrong with it has to come back clean across every line F1 and contract 6.2
    added. The upstream readings are the ones run_all hands over on a healthy day:
    with none at all, the distinguishability line cannot judge and says so."""
    fetch = _healthy_prod()
    results = cm.check_production(
        fetch, NO_SLEEP, 1000.0, "https://app.example", upstream_subway_headers=_HEALTHY_UPSTREAM
    )
    assert all(r.status == cm.PASS for r in results), [r for r in results if r.status != cm.PASS]
    assert {r.name for r in results} >= {
        "production:healthz",
        "production:served_at",
        "production:board-clock",
        "production:board-contributors",
    }


def test_production_failed_static_is_fail():
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(path_static="failed")})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example/")
    statics = next(r for r in results if r.name == "production:statics")
    assert statics.status == cm.FAIL
    assert "path_static" in statics.detail


@pytest.mark.parametrize("state", ["loading", "failed", None, "unexpected"])
def test_production_any_not_ready_static_is_fail(state):
    # R4 CHANGED THIS: "loading" used to be a tolerated WARN on the grounds that a
    # probe must not flap red mid-warmup. But a static group that is not ready means
    # a whole mode is dark for riders (no stops, no lines, and for subway/PATH/ferry
    # no vehicles, since those pollers gate on the static), and a probe cannot know
    # whether the not-ready it is seeing is transient. Any state but "ready" fails.
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(subway_static=state)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    statics = next(r for r in results if r.name == "production:statics")
    assert statics.status == cm.FAIL
    assert "subway_static" in statics.detail


def test_production_non_object_json_is_fail():
    # Valid JSON but not an object (a bare null/list/number) must FAIL only its
    # own line, not raise an AttributeError that aborts the whole run.
    for body in (b"null", b"[]", b"42", b'"a string"'):
        fetch = FakeFetcher({"https://app.example/api/status": body})
        results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
        assert len(results) == 1 and results[0].status == cm.FAIL


def test_production_empty_feeds_map_is_fail():
    # R4 CHANGED THIS (WARN -> FAIL): a healthy deployment always reports its live
    # feeds, so an empty map is a deploy regression (broken startup or a payload
    # shape change), not an upstream mood. It does not age into a threshold.
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(feeds={})})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    feedline = next(r for r in results if r.name == "production:feeds")
    assert feedline.status == cm.FAIL
    assert "no feeds" in feedline.detail


def test_production_malformed_nested_shapes_do_not_crash():
    # A proxy/error page could return a status object whose feeds/alerts are the
    # wrong JSON type. The check must coerce and WARN, not raise .items()/.get()
    # and abort the run. A non-empty list for feeds is the only .items()-crashing
    # case (an empty list is falsy and handled by the empty-map branch).
    body = json.dumps(
        {
            "subway_static": "ready",
            "railroad_static": "ready",
            "path_static": "ready",
            "ferry_static": "ready",
            "njt_static": "ready",
            "feeds": [1, 2, 3],
            "alerts": [],
        }
    ).encode()
    fetch = FakeFetcher({"https://app.example/api/status": body})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    assert results[0].status == cm.PASS  # reachable
    feedline = next(r for r in results if r.name == "production:feeds")
    # R4: the coerced-to-empty case now fails with the same reasoning as an
    # explicitly empty map. Still surfaced, still not crashed, which is the point.
    assert feedline.status == cm.FAIL


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        (599.0, "PASS"),  # just inside the fresh band
        (601.0, "WARN"),  # just past PRODUCTION_FEED_STALE_S: worth a look
        (1799.0, "WARN"),  # still only worth a look
        (1801.0, "FAIL"),  # past PRODUCTION_FEED_FAIL_S: an outage, not a blip
    ],
    ids=["599-pass", "601-warn", "1799-warn", "1801-fail"],
)
def test_production_feed_age_bands_at_the_exact_edges(age, expected):
    # The two edges exist so a flapping upstream cannot train the operator to ignore
    # FAILs: everything between 600s and 1800s is a WARN nobody has to act on.
    feeds_map = {"subway": {"age_s": 5.0}, "buses": {"age_s": age}}
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(feeds=feeds_map)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    feedline = next(r for r in results if r.name == "production:feeds")
    assert feedline.status == getattr(cm, expected)


def test_production_never_polled_feed_is_warn_not_a_permanent_fail():
    # REVIEW FIX (was a critical false FAIL): age_s is null exactly when fetched_at is
    # None, i.e. the feed has NEVER had a successful poll. A deployment carrying no
    # bus API key serves buses.age_s = null FOREVER, and the app supports that
    # explicitly (the README promises a missing key does not take down the map, and
    # /healthz stays healthy). Failing on it painted a healthy deployment red on
    # every 6-hourly run, indefinitely. It is also boot-order dependent: the same
    # upstream outage walks PASS -> WARN -> FAIL if it starts AFTER boot.
    feeds_map = {"subway": {"age_s": 5.0}, "buses": {"age_s": None}}
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(feeds=feeds_map)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    feedline = next(r for r in results if r.name == "production:feeds")
    assert feedline.status == cm.WARN
    assert "never polled" in feedline.detail and "buses" in feedline.detail


def test_production_no_feed_has_ever_polled_is_fail():
    # The other side of that line: EVERY feed unpolled is not a tolerated subset, it
    # means the cache never populated at all, which really is a broken startup.
    feeds_map = {"subway": {"age_s": None}, "buses": {"age_s": None}}
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(feeds=feeds_map)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    feedline = next(r for r in results if r.name == "production:feeds")
    assert feedline.status == cm.FAIL
    assert "ever polled" in feedline.detail


@pytest.mark.parametrize("age", ["recent", True, [], {}], ids=["string", "bool", "list", "dict"])
def test_production_feed_with_a_nonnumeric_age_is_fail(age):
    # Present but not a number: the field changed shape, a real payload regression
    # (distinct from the null above). True is excluded explicitly because bool is a
    # subclass of int and would otherwise read as age 1.
    feeds_map = {"subway": {"age_s": 5.0}, "buses": {"age_s": age}}
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(feeds=feeds_map)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    feedline = next(r for r in results if r.name == "production:feeds")
    assert feedline.status == cm.FAIL
    assert "buses" in feedline.detail


def test_production_negative_feed_age_is_fail_not_silently_fresh():
    # REVIEW FIX: a negative age means fetched_at is AHEAD of served_at (a clock step
    # or a restored backup). Without an explicit check it passes every band and reads
    # as fresh, which is the monitor going BLIND rather than loud.
    feeds_map = {"subway": {"age_s": 5.0}, "buses": {"age_s": -4000.0}}
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(feeds=feeds_map)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    feedline = next(r for r in results if r.name == "production:feeds")
    assert feedline.status == cm.FAIL
    assert "buses" in feedline.detail


def test_production_degraded_alerts_is_warn_while_alerts_are_retained():
    # Still a WARN: the backend carries a down system's last-known alerts forward,
    # so riders keep seeing them and the outage is covered.
    alerts = {
        "age_s": 30.0,  # the poll itself is healthy; the per-system fields are what vary
        "degraded_systems": ["LIRR"],
        "systems": {"LIRR": {"fresh_at": 900.0, "retained_since": 900.0, "last_error": {}}},
    }
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=1000.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.WARN and "LIRR" in alertline.detail


def test_production_a_served_empty_njt_system_needs_no_rule_of_its_own():
    """THE CLAIM THAT production:alerts NEEDED NO CHANGE, asserted rather than
    reasoned about.

    A served-empty NJ Transit feed decoded, so the app leaves it out of
    degraded_systems, advances its fresh_at and clears its retention clock. Every
    escalation in this rule keys on one of those three, so the state passes through
    green by construction. Pinned here because the reasoning is only as durable as a
    test: a future rule that read `served_empty` as a problem, or one that started
    treating a system with zero alerts as unhealthy, would break here first.
    """
    alerts = {
        "age_s": 30.0,
        "degraded_systems": [],
        "systems": {
            "njt": {
                "fresh_at": 990.0,
                "retained_since": None,
                "last_error": None,
                "served_empty": cm.feeds.NJT_ALERTS_SERVED_EMPTY_DETAIL,
            },
            "subway": {"fresh_at": 990.0, "retained_since": None, "last_error": None},
        },
    }
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=1000.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.PASS, alertline.detail
    assert alertline.detail == "no degraded alert systems"


def test_production_alerts_retained_past_the_horizon_is_fail():
    # Past PRODUCTION_ALERT_RETENTION_MAX_S the backend has DROPPED the retained
    # alerts, so the coverage the WARN was predicated on is gone: riders now see
    # nothing for that system, which is a FAIL.
    alerts = {
        "age_s": 30.0,  # the poll itself is healthy; the per-system fields are what vary
        "degraded_systems": ["LIRR"],
        "systems": {"LIRR": {"fresh_at": 900.0, "retained_since": 900.0, "last_error": {}}},
    }
    # served_at - retained_since = 1801s, one second past the horizon.
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=2701.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.FAIL
    assert "LIRR" in alertline.detail and "retention horizon" in alertline.detail


def test_production_degraded_system_stale_without_retention_clock_is_fail():
    # A system failing without ever establishing a retention clock: retained_since is
    # null, so rule 1 cannot catch it; the fresh_at edge does.
    alerts = {
        "age_s": 30.0,  # the poll itself is healthy; the per-system fields are what vary
        "degraded_systems": ["MNR"],
        "systems": {"MNR": {"fresh_at": 100.0, "retained_since": None, "last_error": {}}},
    }
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=2000.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.FAIL and "MNR" in alertline.detail


def test_production_total_alerts_outage_is_fail_not_pass():
    # C1b REWROTE THIS TEST, which had stopped guarding anything real. It used to build
    # degraded_systems: [] with every per-system last_error null, on the premise that
    # the app froze its health map during a total outage. C1 removed that premise: the
    # app now marks every system failed, so this test was pinning a payload no
    # deployment can emit any more, while reading like the total-outage regression test.
    #
    # The invariant that still matters is the ordering: a poll that has not succeeded
    # in a day is a FAIL on the POLL AGE, before and regardless of anything the
    # per-system fields say. So the payload here is the one the app really produces.
    alerts = {
        "age_s": 99000.0,  # the poll itself has not succeeded in a day
        "last_error": {"status": 502, "detail": "alert feed unavailable"},
        "degraded_systems": ["LIRR", "MNR", "bus", "ferry", "subway"],
        "systems": {
            s: {"fresh_at": 1000.0, "retained_since": 1000.0, "last_error": {"status": 502}}
            for s in ("subway", "bus", "LIRR", "MNR", "ferry")
        },
    }
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=100000.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.FAIL
    assert "not being refreshed" in alertline.detail  # names the real problem
    # And it POINTS AT the per-system detail rather than telling the operator to
    # distrust it: naming which feeds are down is the fastest route to a diagnosis.
    assert "degraded: LIRR, MNR, bus, ferry, subway" in alertline.detail


def test_production_stale_poll_still_fails_when_no_system_is_degraded():
    # The poll-age check must not become conditional on the per-system data. A poller
    # that has stopped running leaves BOTH frozen, so a stale poll age with an empty
    # degraded list is exactly the shape that needs catching, and it must still FAIL
    # (just without a degraded list to name).
    alerts = {
        "age_s": 99000.0,
        "degraded_systems": [],
        "systems": {"subway": {"fresh_at": 1000.0, "retained_since": None, "last_error": None}},
    }
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=100000.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.FAIL
    assert "not being refreshed" in alertline.detail
    assert "degraded:" not in alertline.detail  # nothing to name, so nothing claimed


def test_production_never_polled_with_every_system_degraded_is_fail():
    # C1b ADDITION. A never-polled index is normally a warming deployment (WARN). But
    # never-polled AND every system degraded is a deployment that has never once
    # reached an alert feed (revoked key, DNS failure, rotated URLs). That cannot heal
    # on its own, so it must not sit at WARN indefinitely. This shape only became
    # observable once C1 made the app write health on the never-filled path.
    alerts = {
        "age_s": None,  # never polled
        "degraded_systems": ["LIRR", "MNR", "bus", "ferry", "subway"],
        "systems": {
            s: {"fresh_at": None, "retained_since": None, "last_error": {"status": 502}}
            for s in ("subway", "bus", "LIRR", "MNR", "ferry")
        },
    }
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(alerts=alerts)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.FAIL
    assert "never reached an alert feed" in alertline.detail


def test_production_never_polled_while_still_warming_is_only_warn():
    # The other side of that line, and the reason the escalation is conditional: a
    # genuinely warming deployment reports no per-system errors yet. It must stay WARN,
    # or every cold start would go red. An older deployment predating C1 reports this
    # same shape during a total outage, so a rollout cannot raise a false alarm either.
    alerts = {
        "age_s": None,
        "degraded_systems": [],
        "systems": {
            s: {"fresh_at": None, "retained_since": None, "last_error": None}
            for s in ("subway", "bus", "LIRR", "MNR", "ferry")
        },
    }
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(alerts=alerts)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.WARN
    assert "never polled" in alertline.detail


def test_production_degraded_system_that_never_decoded_is_fail():
    # REVIEW FIX (high): a system broken since process start has fresh_at = null, so
    # the isinstance guard skipped exactly that case and left it permanently WARN,
    # unable to ever escalate. There are no retained alerts protecting riders here
    # and no retention clock either, so it is the worst state to be lenient about.
    alerts = {
        "age_s": 30.0,
        "degraded_systems": ["ferry"],
        "systems": {"ferry": {"fresh_at": None, "retained_since": None, "last_error": {}}},
    }
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=2000.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.FAIL
    assert "never decoded" in alertline.detail


def test_production_missing_alerts_object_is_fail():
    # The app always emits this object; PASS here would report health never checked.
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(alerts=None)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.FAIL


def test_production_alerts_without_served_at_do_not_fail_on_age():
    # No served_at means no skew-free way to age the deployment's timestamps, and a
    # monitor must not FAIL on a number it cannot compute honestly. It degrades to
    # the WARN the degraded list alone justifies (an older backend, or a proxy that
    # stripped the field, must not turn the run red on arithmetic it cannot do).
    alerts = {
        "age_s": 30.0,  # healthy poll age, so the check reaches the served_at logic
        "degraded_systems": ["LIRR"],
        "systems": {"LIRR": {"fresh_at": 1.0, "retained_since": 1.0}},  # ancient
    }
    fetch = FakeFetcher({"https://app.example/api/status": _status_json(alerts=alerts)})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.WARN
    # Pin the BRANCH, not just the status: this must be the "could not check" WARN,
    # naming the missing field, and not the ordinary retained-grace WARN. Otherwise a
    # regression that silently aged against the runner clock would still read WARN
    # here and the test would not notice.
    assert "served_at missing" in alertline.detail
    assert "LIRR" in alertline.detail


def test_production_alert_ages_use_served_at_not_the_runner_clock():
    # fresh_at and retained_since are stamped by the DEPLOYMENT, so they must be
    # compared against the payload's own served_at. Same-clock pairs only, matching
    # the app's own freshness discipline.
    #
    # The runner clock here is deliberately FAR AHEAD of the deployment's, which is
    # what makes this test non-vacuous: any substitution of `now` for served_at
    # computes an age of ~5e6s, blows past the 1800s horizon, and FAILs. (An
    # earlier version of this test put the deployment stamps in the runner's future,
    # so mixing clocks produced a NEGATIVE age that sailed under the horizon and the
    # test passed either way.)
    alerts = {
        "age_s": 30.0,  # healthy poll age, so the check reaches the served_at logic
        "degraded_systems": ["LIRR"],
        "systems": {"LIRR": {"fresh_at": 100.0, "retained_since": 100.0}},
    }
    fetch = FakeFetcher(
        {"https://app.example/api/status": _status_json(alerts=alerts, served_at=200.0)}
    )
    results = cm.check_production(fetch, NO_SLEEP, 5_000_000.0, "https://app.example")
    alertline = next(r for r in results if r.name == "production:alerts")
    assert alertline.status == cm.WARN  # 100s of retention, nowhere near the horizon
    assert "still retained" in alertline.detail  # the grace message, not an expiry
    assert "coverage lost" not in alertline.detail


def test_production_non_200_is_fail():
    fetch = FakeFetcher({"https://app.example/api/status": 502})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    assert results[0].status == cm.FAIL


def test_production_non_json_is_fail():
    fetch = FakeFetcher({"https://app.example/api/status": b"<html>oops</html>"})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    assert results[0].status == cm.FAIL


# ---------------------------------------------------------------------------
# NJ Transit static (credentialed, mint-conserving)
# ---------------------------------------------------------------------------
#
# The check has one property no other check here has: it SPENDS something. NJ
# Transit issues ten tokens per account per Eastern day (njt_auth.DAILY_MINT_LIMIT,
# observed 2026-09-02) and this job shares the account with production, so "exactly
# one mint per run" is asserted directly rather than trusted, and the WARN-skip with
# no credentials is asserted to make no request at all.

NJT_TOKEN = "https://njt.example/getToken"

# A run the mint rule permits (njt_mint_permitted): a scheduled run's first attempt, as
# GitHub sets it. Every run_all test that means to mint states it, because since the
# rule a run with no event is a run by hand and mints only on an explicit yes.
SCHEDULED_RUN = {"GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1"}
NJT_DATA = "https://njt.example/getGTFS"

# The probe's exact invalid-token response (2026-08-05). Written out here rather
# than imported from the simulator: this is the hermetic tier, and the two are
# supposed to be able to fail independently.
NJT_INVALID_TOKEN = b'{"errorMessage":"Invalid token."}'

_NJT_ROUTES = (
    "route_id,route_short_name,route_long_name,route_type,route_color,route_text_color\n"
    + "".join(f"{i},R{i},Line {i},113,EF3E42,\n" for i in range(1, 13))
)
_NJT_STOPS = "stop_id,stop_code,stop_name,stop_lat,stop_lon\n" + "".join(
    f"{i},C{i},Station {i},40.7{i:03d},-74.0{i:03d}\n"
    for i in range(1, 200)
    if i != 109 and i != 112
)
_NJT_IDENTITY = (
    "109,NY,New York Penn Station,40.750568,-73.993519\n"
    "112,NP,Newark Penn Station,40.734924,-74.164581\n"
)
# THE TRIP CARRIES A SHAPE OF TWO POINTS, so the publication draws a line: the monitor
# asks the app's geometry gate since the review of claude/static-rule-siblings, and a
# healthy publication must pass it.
_NJT_TRIPS = (
    "route_id,service_id,trip_id,trip_headsign,direction_id,trip_short_name,shape_id\n"
    "1,S,T1,NY,0,3800,s1\n"
)
# T1 CALLS AT BOTH IDENTITY STATIONS, because the identity check confirms the station
# the app SERVES at each, and the app serves only a stop some scheduled trip calls at
# (njt_static.served_stops, since the 2026-11-06 publication).
_NJT_STOP_TIMES = (
    "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
    "T1,07:00:00,07:00:00,109,1\n"
    "T1,07:20:00,07:20:00,112,2\n"
)
_NJT_AGENCY = (
    "agency_id,agency_name,agency_url,agency_timezone\nNJT,NJ TRANSIT,https://x,America/New_York\n"
)
_NJT_SHAPES = (
    "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon\ns1,1,40.7,-74.0\ns1,2,40.71,-74.01\n"
)

NJT_NOW = datetime(2026, 8, 6, 12, 0, tzinfo=feeds.NYC_TZ).timestamp()


def _njt_zip(*, last_service="20270501", **overrides):
    """An NJT-shaped archive: no calendar.txt, no feed_info.txt, route_type 113."""
    members = {
        "agency.txt": _NJT_AGENCY,
        "routes.txt": _NJT_ROUTES,
        "stops.txt": _NJT_STOPS + _NJT_IDENTITY,
        "trips.txt": _NJT_TRIPS,
        "stop_times.txt": _NJT_STOP_TIMES,
        "calendar_dates.txt": f"service_id,date,exception_type\nS,{last_service},1\n",
        "shapes.txt": _NJT_SHAPES,
    }
    members.update(overrides)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in members.items():
            if body is not None:
                zf.writestr(name, body)
    return buf.getvalue()


def _njt_token(token="tok"):
    return json.dumps({"UserToken": token}).encode()


def _njt_fetch(**overrides):
    mapping = {NJT_TOKEN: _njt_token(), NJT_DATA: _njt_zip()}
    mapping.update(overrides)
    return FakeFetcher(mapping)


def _check_njt(fetch, now=NJT_NOW, user="rider", password="secret"):
    return cm.check_njt_static(
        fetch, NO_SLEEP, now, user, password, token_url=NJT_TOKEN, url=NJT_DATA
    )


# ---------------------------------------------------------------------------
# NJ Transit realtime (15b): the shared mint, the bands, and the WATCHED ratio
# ---------------------------------------------------------------------------

NJT_TU = "https://njt.example/getTripUpdates"
NJT_ALERTS = "https://njt.example/getAlerts"

# The static tables check_njt_realtime joins against, in the shape check_njt_static
# returns. Three stops so a trip can straddle a middle one.
NJT_RT_STOPS = {
    "109": {"id": "109", "name": "New York Penn Station", "lat": 40.750568, "lon": -73.993519},
    "112": {"id": "112", "name": "Newark Penn Station", "lat": 40.734924, "lon": -74.164581},
    "38": {"id": "38", "name": "Hoboken", "lat": 40.734984, "lon": -74.027683},
}
NJT_RT_TRIPS = {
    f"T{i}": {"route_id": "1", "headsign": "New York", "short_name": f"{3800 + i}"}
    for i in range(60)
}
NJT_RT_PARSED = {"stops": NJT_RT_STOPS, "trips": NJT_RT_TRIPS}

# 2026-08-06 18:15 EDT, the rush probe's own hour and comfortably inside service.
NJT_RT_NOW = datetime(2026, 8, 6, 18, 15, tzinfo=feeds.NYC_TZ).timestamp()
# 03:00 EDT, outside the 05:00-01:30 window.
NJT_RT_CLOSED = datetime(2026, 8, 6, 3, 0, tzinfo=feeds.NYC_TZ).timestamp()


def _njt_tu(
    count=30,
    *,
    header_ts=None,
    straddling=True,
    entity_ids=True,
    prefix="T",
    canceled=0,
    canceled_skips_stops=True,
):
    """A TripUpdates feed of `count` trips, each with a passed call and a future one.

    `straddling=False` PRUNES the passed calls, which is exactly what "NJ Transit
    stopped retaining passed stops" looks like on the wire and is the failure the
    watched ratio exists to catch.
    """
    now = NJT_RT_NOW
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(header_ts if header_ts is not None else now)
    for i in range(count):
        entity = feed.entity.add()
        entity.id = f"{3800 + i}" if entity_ids else f"x{i}"
        tu = entity.trip_update
        tu.trip.trip_id = f"{prefix}{i}"
        tu.trip.route_id = "1"
        if i < canceled:
            # The probe's phantom shape: canceled at the trip level, every stop
            # marked SKIPPED and still carrying full plausible times.
            tu.trip.schedule_relationship = pb.TripDescriptor.CANCELED
        calls = [("112", 300)] if not straddling else [("38", -300), ("112", 300)]
        for seq, (stop_id, offset) in enumerate(calls):
            stu = tu.stop_time_update.add()
            stu.stop_sequence = (seq + 1) * 10
            stu.stop_id = stop_id
            if i < canceled and canceled_skips_stops:
                stu.schedule_relationship = pb.TripUpdate.StopTimeUpdate.SKIPPED
            stu.arrival.time = int(now + offset)
            stu.departure.time = int(now + offset + 30)
    return feed.SerializeToString()


def _njt_rt_fetch(**overrides):
    mapping = {
        NJT_TOKEN: _njt_token(),
        NJT_TU: _njt_tu(),
        NJT_ALERTS: _rt_feed(),
    }
    mapping.update(overrides)
    return FakeFetcher(mapping)


def _check_njt_rt(fetch, now=NJT_RT_NOW, parsed=NJT_RT_PARSED, user="rider", password="secret"):
    return cm.check_njt_realtime(
        fetch,
        NO_SLEEP,
        now,
        parsed,
        user,
        password,
        token_url=NJT_TOKEN,
        tu_url=NJT_TU,
        alerts_url=NJT_ALERTS,
    )


def test_njt_realtime_skipped_without_credentials():
    """The same WARN-skip check_njt_static and check_bus_realtime take, and the
    same reason it must reach NO endpoint: every fork and pull request context
    arrives here with the secrets resolved to empty strings."""
    fetch = FakeFetcher({})
    result = _check_njt_rt(fetch, user="", password="")
    assert result.status == cm.WARN
    assert "not set" in result.detail
    assert not fetch.calls, "credentials-absent must reach no NJ Transit endpoint at all"


def test_njt_realtime_placeholder_credentials_are_treated_as_absent():
    """The .env.example values copied verbatim. Re-deriving "configured" as a
    truthiness test would send a doomed mint to the live endpoint on every run."""
    result = _check_njt_rt(FakeFetcher({}), user="your-njt-username", password="your-njt-password")
    assert result.status == cm.WARN


def test_njt_realtime_healthy_passes_with_exactly_one_mint():
    fetch = _njt_rt_fetch()
    result = _check_njt_rt(fetch)
    assert result.status == cm.PASS, result.detail
    assert "30 trip updates" in result.detail
    assert "in service" in result.detail
    mints = [url for url, _h, _p in fetch.calls if url == NJT_TOKEN]
    assert len(mints) == 1, f"one mint per check, got {len(mints)}"
    # The token rode as a FORM FIELD on both realtime POSTs, which is the only
    # shape RailData answers.
    posted = [f for f in fetch.forms if f and "token" in f]
    assert len(posted) == 2, "both trip updates and alerts POST behind the token"


def test_njt_realtime_a_down_feed_fails():
    assert _check_njt_rt(_njt_rt_fetch(**{NJT_TU: 503})).status == cm.FAIL
    assert _check_njt_rt(_njt_rt_fetch(**{NJT_ALERTS: 503})).status == cm.FAIL


def test_njt_realtime_undecodable_trip_updates_fail():
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: b"not-a-protobuf"}))
    assert result.status == cm.FAIL
    assert "undecodable" in result.detail


def test_njt_realtime_checks_the_alerts_feed_through_the_door():
    """THE OTHER HALF of check_alerts_realtime's deliberate exclusion.

    That check cannot reach this feed (its fetcher GETs; this endpoint answers
    only a POST carrying a token), so the exclusion is only safe if SOMEBODY
    checks it. This is that somebody, and this test is what stops the split from
    decaying into a gap: an undecodable alerts body has to fail HERE.
    """
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_ALERTS: b"not-a-protobuf-\xff"}))
    assert result.status == cm.FAIL
    assert "alerts undecodable" in result.detail
    assert "njt" not in cm.feeds.KEYLESS_ALERT_FEEDS, "and the GET check still excludes it"


def test_njt_realtime_a_served_empty_alerts_body_passes_and_says_so():
    """NJ Transit answers its ALERTS endpoint HTTP 200 with a zero-byte body when it
    has no active rail alerts (observed 2026-09-07: production never decoded this
    feed from 00:30 Eastern, decoded once around 16:33 and was empty again after;
    this monitor's own fetch at 17:35 saw the same body while njtransit.com listed
    every rail line as "No current alerts or advisories").

    IT PASSES, because failing every quiet night is how a monitor gets muted, and a
    muted monitor sees nothing at all. IT SAYS SO, because a check whose whole job is
    to report what today's bytes were must not answer identically for a healthy busy
    night and a body it could not read a word of.
    """
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_ALERTS: b""}))
    assert result.status == cm.PASS, result.detail
    assert cm.feeds.NJT_ALERTS_SERVED_EMPTY_DETAIL in result.detail
    assert "30 trip updates" in result.detail, "and the rest of the check still ran"


def test_njt_realtime_a_one_byte_alerts_body_still_fails():
    """THE CONTROL, and the reason the served-empty rule keys on "no bytes at all"
    rather than "not enough bytes": a truncated or corrupted body is the silent
    upstream failure the strict parse exists to catch, and one byte of it must not
    ride in on the exemption."""
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_ALERTS: b"\x00"}))
    assert result.status == cm.FAIL
    assert "alerts undecodable" in result.detail
    assert cm.feeds.NJT_ALERTS_SERVED_EMPTY_DETAIL not in result.detail


def test_a_zero_byte_body_on_a_KEYLESS_alert_feed_is_still_a_failure():
    """The other edge of the same rule, on the other check. The exemption is NJ
    Transit's alone, so the five keyless feeds must keep failing a zero-byte 200:
    they carry a header even when they have nothing to report, so an empty body from
    one of them is the C3 signature and nothing else. Widening the arm to any alerts
    feed kills this test."""
    urls = {"subway": "https://mta.example/subway-alerts"}
    fetch = FakeFetcher({urls["subway"]: b""})
    result = cm.check_alerts_realtime(fetch, NO_SLEEP, NJT_RT_NOW, feed_urls=urls)
    assert result.status == cm.FAIL
    assert "subway undecodable" in result.detail
    assert "njt" not in cm.feeds.KEYLESS_ALERT_FEEDS, "and njt is still checked elsewhere"


def test_njt_realtime_empty_feed_is_a_warn_in_service_and_fine_when_closed():
    """Decoder law 6's 13-byte valid feed, judged against the clock.

    Zero trains at 03:00 is the correct answer, so an empty feed outside service
    hours is a PASS. Inside them it means trains that should be running are not
    being published, which is worth a look and deliberately not a page.
    """
    empty = _rt_feed(header_ts=NJT_RT_NOW)
    assert _check_njt_rt(_njt_rt_fetch(**{NJT_TU: empty})).status == cm.WARN

    closed = _rt_feed(header_ts=NJT_RT_CLOSED)
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: closed}), now=NJT_RT_CLOSED)
    assert result.status == cm.PASS
    assert "closed" in result.detail


def test_njt_realtime_header_lag_bands():
    """The two edges derived from the PEAK probe (9s to 23s observed), never the
    overnight sample the probe called optimistic by roughly 2x."""
    fresh = _njt_tu(header_ts=NJT_RT_NOW - 20)  # inside the worst observed peak lag
    assert _check_njt_rt(_njt_rt_fetch(**{NJT_TU: fresh})).status == cm.PASS

    lagging = _njt_tu(header_ts=NJT_RT_NOW - 200)
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: lagging}))
    assert result.status == cm.WARN
    assert "behind" in result.detail

    dead = _njt_tu(header_ts=NJT_RT_NOW - 900)
    assert _check_njt_rt(_njt_rt_fetch(**{NJT_TU: dead})).status == cm.FAIL


def test_njt_realtime_a_missing_header_timestamp_is_warn():
    """Trip updates that decode, in service and otherwise healthy, with no header time:
    the lag bands above cannot judge it, which is a WARN and neither band. Unpinned
    until Amendment 1's A1.4 found it so."""
    feed = pb.FeedMessage.FromString(_njt_tu())
    feed.header.ClearField("timestamp")
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: feed.SerializeToString()}))
    assert result.status == cm.WARN
    assert result.detail == "trip updates carry no header timestamp, so freshness cannot be judged"


def test_njt_realtime_warns_when_the_feed_stops_retaining_passed_stops():
    """DIRECTIVE 1, AND THE POINT OF THIS WHOLE CHECK.

    feeds.njt._place assumes this feed RETAINS ALREADY-PASSED STOPS; placement is
    built on it and neither probe measured it directly. If NJ Transit ever starts
    pruning them, every running train arrives at the not-yet-departed branch where
    MAX_FUTURE_FIRST_STOP_S (180s) drops anything further out than three minutes,
    and the map thins out while the boards stay full.

    THE SIGNATURE IS ZERO STRADDLING TRIPS in a busy feed, and that needs no
    invented percentage: a trip with a call behind and a call ahead is the feed's
    own statement that the train is running this minute, so a feed full of trips
    where NONE straddles has stopped saying where trains have been.

    A detectable failure signature belongs to the monitor, not to a future rider's
    confusion.
    """
    pruned = _njt_tu(count=30, straddling=False)
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: pruned}))
    assert result.status == cm.WARN, result.detail
    assert "retaining passed stops" in result.detail
    assert "_place" in result.detail or "njt._place" in result.detail


def test_njt_realtime_warns_when_running_trips_stop_being_placed(monkeypatch):
    """The second half of the watched ratio: trips the feed says are running that
    the decoder did not place.

    THIS IS DRIVEN BY MONKEYPATCHING THE DECODER, and that is the finding rather
    than a shortcut. Once the denominator drops exactly what the decoder drops (see
    the test below), there is NO well-formed feed that straddles `now` and fails to
    place: a call behind and a call ahead, both at known stops, both carrying
    times, lands in _place's dwelling case or its interpolate-between case, always.
    That unreachability IS NJT_PLACEMENT_FLOOR's derivation, stated as a test
    rather than only as a comment.

    So what this branch guards is not an input, it is a REGRESSION: a future change
    to _place that starts dropping running trains. Simulating that directly is the
    only honest way to exercise it, and the 95% floor is the headroom that keeps an
    ordinary poll from tripping it.
    """
    real = cm.njt_feed.decode_njt_trip_updates

    def half(*args, **kwargs):
        trains, arrivals, ts, warnings = real(*args, **kwargs)
        return trains[: len(trains) // 2], arrivals, ts, warnings

    monkeypatch.setattr(cm.njt_feed, "decode_njt_trip_updates", half)
    result = _check_njt_rt(_njt_rt_fetch())
    assert result.status == cm.WARN, result.detail
    assert "running trips placed" in result.detail
    assert "15/30" in result.detail, result.detail


def test_the_straddling_denominator_drops_exactly_what_the_decoder_drops(monkeypatch):
    """THE RATIO'S TWO SIDES MUST FILTER IDENTICALLY, or the WARN is arithmetic
    rather than news.

    NJT_PLACEMENT_FLOOR's derivation claims the healthy placement rate is 1.0 "by
    construction, not an estimate". That is only true if the denominator drops the
    same calls feeds.njt._ordered_calls does, and it drops a call for EITHER an
    unknown stop_id or a relationship in _DROP_STOP_RELATIONSHIPS, which is SKIPPED
    AND NO_DATA.

    Both mismatches are reachable on real bytes. njt_static drops a stops.txt row
    whose coordinates will not parse, so the realtime feed can name a stop the
    static table lacks; and this producer's habit is relationships that still carry
    times (238 SKIPPED-with-times a peak poll), so a NO_DATA with times is its
    shape, not a hypothetical. Either one used to be counted as running here and
    dropped by the decoder, pushing the ratio under the floor and blaming an
    assumption that had not changed.
    """
    now = NJT_RT_NOW
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(now)

    def add(trip_id, stop_behind, rel=None):
        entity = feed.entity.add()
        entity.id = trip_id
        tu = entity.trip_update
        tu.trip.trip_id = trip_id
        for stop_id, offset in ((stop_behind, -300), ("109", 300)):
            stu = tu.stop_time_update.add()
            stu.stop_id = stop_id
            if stop_id == stop_behind and rel is not None:
                stu.schedule_relationship = rel
            stu.arrival.time = int(now + offset)
            stu.departure.time = int(now + offset + 30)

    add("RUNNING", "112")  # the control: a real straddle
    add("UNKNOWN_STOP", "99999")  # behind-call at a stop the static does not have
    add("NO_DATA", "112", pb.TripUpdate.StopTimeUpdate.NO_DATA)
    add("SKIPPED", "112", pb.TripUpdate.StopTimeUpdate.SKIPPED)

    straddling = cm._njt_straddling_trips(feed, now, NJT_RT_STOPS)
    assert straddling == {"RUNNING"}, (
        f"only the trip with a usable call behind it is running; got {sorted(straddling)}"
    )
    # And the decoder agrees, which is the whole claim: same input, same drops.
    trains, _arrivals, _ts, _w = cm.njt_feed.decode_njt_trip_updates(
        feed.SerializeToString(), NJT_RT_STOPS, NJT_RT_TRIPS, now
    )
    placed = {t["trip_id"] for t in trains} & straddling
    assert placed == {"RUNNING"}, (
        "every trip the monitor calls running must be one the decoder places, or the "
        f"ratio warns about its own arithmetic; placed {sorted(placed)}"
    )


def test_njt_realtime_does_not_judge_placement_on_a_thin_feed():
    """Below NJT_MIN_TRIPS_FOR_RATIO the ratio is not computed at all: a quiet
    stretch must not produce a percentage derived from three trips."""
    thin = _njt_tu(count=3, straddling=False)
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: thin}))
    assert result.status == cm.PASS, result.detail


def test_njt_realtime_does_not_judge_placement_without_the_static_tables():
    """A failed static check must not surface as a realtime placement WARN. Its
    own result already says why the archive is unavailable, and blaming the
    realtime feed for it would point the reader at the wrong upstream."""
    result = _check_njt_rt(_njt_rt_fetch(), parsed=None)
    assert result.status == cm.PASS
    assert "placement not checked" in result.detail


def test_njt_realtime_warns_on_entity_id_cross_check_drift():
    """The 745-of-745 agreement feeds.njt._identity was built on. The schedule this decode
    reads is the one the run just downloaded, so a mismatch HERE is NJ Transit disagreeing
    with itself, which no deploy fixes: a WARN. A DEPLOYMENT holding a replaced schedule is
    production:njt-schedule's to fail on."""
    drifted = _njt_tu(count=30, entity_ids=False)
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: drifted}))
    assert result.status == cm.WARN
    assert "entity.id" in result.detail


def test_njt_realtime_cross_check_names_five_pairs_and_counts_the_rest():
    """THE WARN EXPLAINS ITSELF. Runs 434 (7) and 441 (1) printed only a count, which says
    something moved and not which side. The decoder's own warnings name each pair, read
    back here through the real decoder, five at most, in the feed's order."""
    drifted = _njt_tu(count=8, entity_ids=False)
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: drifted}))
    assert result.status == cm.WARN
    assert result.detail == (
        "8 entity.id/trip_short_name mismatches of 8 checked (probe: 0 of 745): "
        "x0/3800 on trip T0, "
        "x1/3801 on trip T1, x2/3802 on trip T2, x3/3803 on trip T3, x4/3804 on trip T4, "
        "3 more not named"
    )


def test_njt_realtime_cross_check_escapes_a_markdown_active_id():
    """An id is NJ Transit's string, and the detail is rendered as markdown in the job
    summary. A link-shaped id prints as its characters and a newline as its escape
    sequence, so the summary table keeps its one row and the log its one line."""
    feed = pb.FeedMessage()
    feed.ParseFromString(_njt_tu(count=2))
    feed.entity[0].id = "[x](http://evil.example)"
    feed.entity[1].id = "38\n01"
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: feed.SerializeToString()}))
    assert result.detail == (
        "2 entity.id/trip_short_name mismatches of 2 checked (probe: 0 of 745): "
        "\\[x\\]\\(http\\:\\/\\/evil\\.example\\)/3800 on trip T0, 38\\n01/3801 on trip T1"
    )
    assert len(cm.format_summary_table([result]).splitlines()) == 3
    assert len(cm.format_lines([result]).splitlines()) == 1


def test_njt_realtime_cross_check_counts_a_warning_of_another_kind():
    """The decoder's other two warnings (no identity at all, a repeated identity) are each
    their own clause in their own words. They were counted under the number mismatch's
    words until 2026-11-22, which is how runs 452 and 455 came to report mismatches that
    were none. Four updates: one with no identity, one mismatched, and one scheduled train
    sent twice, so one of each kind beside a joined count that says what it is a share of."""
    feed = pb.FeedMessage()
    feed.ParseFromString(_njt_tu(count=4))
    feed.entity[0].id = ""
    feed.entity[0].trip_update.trip.trip_id = ""
    feed.entity[1].id = "x1"
    feed.entity[3].id = feed.entity[2].id
    feed.entity[3].trip_update.trip.trip_id = feed.entity[2].trip_update.trip.trip_id
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: feed.SerializeToString()}))
    assert result.status == cm.WARN
    assert result.detail == (
        "1 entity.id/trip_short_name mismatches of 3 checked (probe: 0 of 745): "
        "x1/3801 on trip T1; "
        "1 trip updates with neither a trip_id nor an entity.id; "
        "1 trip updates repeating an earlier one's identity"
    )


def test_njt_realtime_cross_check_says_so_when_no_warning_is_a_pair():
    """RUNS 452 AND 455, as they should have read. A decode whose warnings are all of the
    decoder's other kinds says nothing of a mismatch, because there is none."""
    feed = pb.FeedMessage()
    feed.ParseFromString(_njt_tu(count=2))
    feed.entity[0].id = ""
    feed.entity[0].trip_update.trip.trip_id = ""
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: feed.SerializeToString()}))
    assert result.status == cm.WARN
    assert result.detail == "1 trip updates with neither a trip_id nor an entity.id"


@pytest.mark.parametrize(
    "joined,checked,detail",
    [
        (20, 0, "only 0 of 20 joined trips carry a number on both sides to check"),
        (20, 9, "only 9 of 20 joined trips carry a number on both sides to check"),
        (20, 10, "20 trip updates, both feeds decodable (in service)"),
        (19, 0, "19 trip updates, both feeds decodable (in service)"),
    ],
)
def test_njt_realtime_says_when_a_full_feed_could_not_be_checked(joined, checked, detail):
    """A publication without its train numbers joins every trip and contradicts none, which
    reads as agreement to every count (the first round's F1). Twenty joined trips and less
    than half of them checkable is the WARN; a thin feed is not asked."""
    trips = {
        trip: row if n < checked else {**row, "short_name": None}
        for n, (trip, row) in enumerate(NJT_RT_TRIPS.items())
    }
    result = _check_njt_rt(
        _njt_rt_fetch(**{NJT_TU: _njt_tu(count=joined)}),
        parsed={"stops": NJT_RT_STOPS, "trips": trips},
    )
    warns = detail.startswith("only")
    assert (result.status, result.detail) == (cm.WARN if warns else cm.PASS, detail)


def test_njt_realtime_cross_check_reads_an_id_repr_writes_in_double_quotes():
    """An id holding a single quote, which the pairs' old reading (a pattern over the
    decoder's own repr) needed a second arm for. The pair comes off the warning itself."""
    feed = pb.FeedMessage()
    feed.ParseFromString(_njt_tu(count=2))
    feed.entity[0].id = "it's"
    result = _check_njt_rt(_njt_rt_fetch(**{NJT_TU: feed.SerializeToString()}))
    assert result.detail == (
        "1 entity.id/trip_short_name mismatches of 2 checked (probe: 0 of 745): "
        "it\\'s/3800 on trip T0"
    )


@pytest.mark.parametrize(
    "text,expected",
    [
        ("3800", "3800"),
        ("*3800*", "\\*3800\\*"),
        ("a|b", "a|b"),
        ("a\tb", "a\\tb"),
        ("\u2028", "\\u2028"),
        ("x" * 25, "x" * 24 + "..."),
    ],
)
def test_markdown_literal_escapes_markdown_and_leaves_the_pipe_to_the_table(text, expected):
    """Punctuation escaped, the pipe left to format_summary_table (a second escape would
    print the backslash), an unprintable character as its escape sequence, a long id cut
    and marked."""
    assert cm._markdown_literal(text) == expected


@pytest.mark.parametrize(
    "hour,minute,expected",
    [
        (5, 0, True),  # first trains, the window opens
        (12, 0, True),
        (18, 15, True),  # the rush probe's hour
        (1, 30, True),  # last trains still reaching terminals, past midnight
        (3, 0, False),  # the quiet middle
        (4, 59, False),
    ],
)
def test_njt_service_hours_wrap_midnight(hour, minute, expected):
    """The window is 05:00 to 01:30 and therefore WRAPS, unlike the ferry's. A
    simple start <= t <= end test would call 01:30 closed while the last trains
    are still running and 03:00 in service while nothing is."""
    when = datetime(2026, 8, 6, hour, minute, tzinfo=feeds.NYC_TZ).timestamp()
    assert cm._in_njt_service_hours(when, feeds.NYC_TZ) is expected


@pytest.mark.parametrize(
    "trigger,expected_mints",
    [
        pytest.param(
            {"GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1"}, 1, id="schedule"
        ),
        pytest.param(
            {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_RUN_ATTEMPT": "1",
                "MONITOR_NJT_MINT": "true",
            },
            1,
            id="dispatch-ticked",
        ),
        pytest.param({"MONITOR_NJT_MINT": "true"}, 1, id="by-hand-yes"),
        pytest.param(
            {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_RUN_ATTEMPT": "1",
                "MONITOR_NJT_MINT": "false",
            },
            0,
            id="dispatch-unticked",
        ),
        pytest.param(
            {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_RUN_ATTEMPT": "2",
                "MONITOR_NJT_MINT": "true",
            },
            0,
            id="re-run-of-a-ticked-dispatch",
        ),
        pytest.param({"GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "2"}, 0, id="re-run"),
        pytest.param({}, 0, id="by-hand-no-yes"),
    ],
)
def test_run_all_mints_exactly_one_token_for_both_njt_checks(trigger, expected_mints, monkeypatch):
    """THE CONSERVATION CLAIM, made where it actually has to hold: run_all.

    EXACTLY ONCE WHEN THE MINT RULE PERMITS THE RUN, AND NEVER WHEN IT REFUSES
    (njt_mint_permitted). On the Eastern day 2026-11-08 a dispatch run three times and
    one re-run took the account to nine of its ten, each of them minting as a schedule
    does. So the count is asserted for every arm that mints and every arm that must not,
    and so is the number of _NjtToken objects built: a refused run builds none, which is
    what keeps a token built before the rule is read from ever reaching a check.

    By 15b three RailData consumers run in one pass (the static archive, the
    realtime trip updates, and the realtime alerts). Minting is rate-limited below
    the data cap at ten a day per account (njt_auth.DAILY_MINT_LIMIT, observed
    2026-09-02), and tokens are product-scoped so we cannot read our own usage.
    Production shares that account, so this job overspending takes NJ Transit dark
    for RIDERS, not just for the run. A wiring mistake that let each check mint its
    own would leave every check PASSING and quietly triple what the 6-hourly
    schedule spends, which is exactly the kind of defect no per-check test can see.

    Asserted against run_all rather than either check, because run_all is the only
    place the sharing is expressed.
    """
    built = []

    class CountingToken(cm._NjtToken):
        def __init__(self, *args, **kwargs):
            built.append(args)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(cm, "_NjtToken", CountingToken)
    calls = []

    def fetch(url, headers=None, params=None, files=None):
        calls.append(url)
        if url == cm.njt_auth.NJT_TOKEN_URL:
            return cm.FetchResult(200, _njt_token())
        if url == cm.njt_static.NJT_STATIC_URL:
            return cm.FetchResult(200, _njt_zip())
        if url == cm.njt_feed.NJT_TU_URL:
            # A PREFIX THAT CANNOT COLLIDE with the 15a archive fixture, which knows
            # exactly one trip (T1, short name 3800). A colliding id carrying a
            # different short name would raise the entity.id cross-check WARN, which
            # would be the check working correctly and would say nothing about the
            # mint arithmetic this test is here for.
            return cm.FetchResult(200, _njt_tu(prefix="X"))
        if url == cm.njt_feed.NJT_ALERTS_URL:
            return cm.FetchResult(200, _rt_feed())
        # Every other upstream fails; this test is only about the mint count.
        return cm.FetchResult(500, b"")

    results = cm.run_all(
        fetch,
        NO_SLEEP,
        NJT_RT_NOW,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_SKIP_PRODUCTION": "1",
            **trigger,
        },
    )
    mints = [url for url in calls if url == cm.njt_auth.NJT_TOKEN_URL]
    assert len(mints) == expected_mints, (
        f"{expected_mints} token(s) for the whole run, got {len(mints)}. Each NJ Transit "
        "check minting its own would triple what the schedule spends out of the account's "
        "ten a day, and a refused run minting at all is the 2026-11-08 day again."
    )
    assert len(built) == expected_mints, f"{len(built)} _NjtToken built"
    by_name = {r.name: r for r in results}
    njt_data = [cm.njt_static.NJT_STATIC_URL, cm.njt_feed.NJT_TU_URL, cm.njt_feed.NJT_ALERTS_URL]
    if expected_mints:
        # Non-vacuous: all three consumers really did fetch behind that one token.
        assert [url for url in njt_data if url in calls] == njt_data
        assert by_name["njt-static"].status == cm.PASS, by_name["njt-static"].detail
        assert by_name["njt-realtime"].status == cm.PASS, by_name["njt-realtime"].detail
    else:
        assert [url for url in njt_data if url in calls] == []
        assert by_name["njt-static"].status == cm.WARN
        assert by_name["njt-realtime"].status == cm.WARN


def test_run_all_a_failed_mint_fails_both_njt_checks_with_the_same_reason():
    """THE OTHER HALF OF THE CONSERVATION CLAIM, and the half a mint counter cannot
    make. One token per run is only correct if the FAILURE is shared too: a run
    whose mint is refused must fail both NJ Transit checks off that one refusal,
    rather than the second check quietly trying again on its own.

    The assertion is therefore the count AND the two details together. Each check
    minting for itself would produce two getToken POSTs here and could produce two
    different-looking failures, which is the shape that turns one refused mint into
    two spent attempts against a budget of ten a day.

    A REFUSED BUDGET IS THE RIGHT REFUSAL TO TEST IT WITH, because it is the one
    where a second attempt is worst: it is charged to the same ten it is waiting on.
    _NjtToken remembers the failure rather than re-minting, and both checks read
    that memory.
    """
    calls = []

    def fetch(url, headers=None, params=None, files=None):
        calls.append(url)
        if url == cm.njt_auth.NJT_TOKEN_URL:
            return cm.FetchResult(500, NJT_QUOTA_REFUSAL)
        return cm.FetchResult(500, b"")

    results = cm.run_all(
        fetch,
        NO_SLEEP,
        NJT_RT_NOW,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_SKIP_PRODUCTION": "1",
            **SCHEDULED_RUN,
        },
    )
    mints = [url for url in calls if url == cm.njt_auth.NJT_TOKEN_URL]
    assert len(mints) == 1, (
        f"one refused mint must be remembered, not repeated, got {len(mints)} getToken POSTs"
    )
    by_name = {r.name: r for r in results}
    expected = f"mint failed ({cm.njt_auth.MINT_QUOTA_MESSAGE})"
    assert by_name["njt-static"].status == cm.FAIL
    assert by_name["njt-realtime"].status == cm.FAIL
    assert by_name["njt-static"].detail == expected
    assert by_name["njt-realtime"].detail == expected, (
        "both checks must fail off the SAME refusal; a second, differently worded "
        "failure means the realtime check minted for itself"
    )
    # Non-vacuous: neither check went on to fetch behind a token it never got.
    assert cm.njt_static.NJT_STATIC_URL not in calls
    assert cm.njt_feed.NJT_TU_URL not in calls
    assert cm.njt_feed.NJT_ALERTS_URL not in calls
    # And NJ Transit alone is dark. Every other upstream in this run is answering
    # 500 too, so the useful claim is the reverse one: nothing about the shared
    # token stopped the other checks from running and reporting for themselves.
    assert {"subway-static", "railroad-static", "alerts-realtime"} <= set(by_name)


def test_the_monitor_does_not_share_the_app_cache_or_inherit_its_cooldown():
    """THE MONITOR'S TOKEN IS ITS OWN (Audit 5, F05).

    _NjtToken is this process's whole answer to njt_auth.TokenCache and it mints
    once per run with no retry, so the cooldown the app grew in F05 buys it nothing
    and must cost it nothing either. TWO DIRECTIONS, and both are failures worth
    naming:

      * A monitor that reached njt_auth.TOKEN_CACHE would be gated by a cooldown
        some OTHER process started, and would report an NJ Transit fault it never
        observed. The monitor's entire value is being an independent vantage point.
      * A monitor whose own failure landed on the app's shared cache would leave a
        window behind for a production process to trip over.

    The cache is pre-loaded with a live token here, so a monitor that consulted it
    would skip minting altogether and this test would see zero getToken POSTs. Then
    a failing run is driven and the cache is asserted untouched.
    """
    # A cache that already holds a live token AND is inside a cooldown, so both
    # failure directions are observable: a monitor that read this cache would use
    # "app-token" and mint nothing, and a monitor that wrote to it would move one of
    # the counters below.
    loaded = cm.njt_auth.TokenCache()

    async def _load():
        await loaded.get(_returns("app-token"))
        with contextlib.suppress(cm.njt_auth.NjtAuthError):
            loaded.invalidate(None)
            await loaded.get(_raises(cm.njt_auth.NjtAuthError("getToken returned HTTP 503")))

    asyncio.run(_load())
    assert loaded.cooldown() is not None, "the fixture really is in a cooldown"
    monkeypatch_global = cm.njt_auth.TOKEN_CACHE
    cm.njt_auth.TOKEN_CACHE = loaded
    try:
        _assert_monitor_keeps_its_own_token(loaded)
    finally:
        cm.njt_auth.TOKEN_CACHE = monkeypatch_global


def _returns(token):
    async def mint():
        return token

    return mint


def _raises(exc):
    async def mint():
        raise exc

    return mint


def _assert_monitor_keeps_its_own_token(shared):
    before = (shared.peek(), shared.mints, shared.mint_requests, shared.cooldown()[1])

    calls = []

    def fetch(url, headers=None, params=None, files=None):
        calls.append(url)
        return cm.FetchResult(500, b"")

    cm.run_all(
        fetch,
        NO_SLEEP,
        NJT_RT_NOW,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_SKIP_PRODUCTION": "1",
            **SCHEDULED_RUN,
        },
    )
    assert [url for url in calls if url == cm.njt_auth.NJT_TOKEN_URL], (
        "the monitor minted for itself rather than reading a token out of the app's cache"
    )
    assert "app-token" not in [str(url) for url in calls], "and never carried the app's token"
    assert (shared.peek(), shared.mints, shared.mint_requests, shared.cooldown()[1]) == before, (
        "and its failure left no state on the process-wide cache for anyone else to meet"
    )


def test_run_all_does_not_mint_at_all_without_credentials():
    """The other side: a run with no credentials must not POST getToken even once.

    _NjtToken is built lazily precisely so this holds. Both checks WARN-skip before
    reaching it, which is what keeps a fork or pull request context, where GitHub
    resolves an unavailable secret to an empty string, from touching NJ Transit.
    """
    fetch = FakeFetcher({})
    fetch.mapping = {}

    def permissive(url, headers=None, params=None, files=None):
        fetch.calls.append((url, headers, params))
        fetch.forms.append(files)
        return cm.FetchResult(500, b"")

    results = cm.run_all(
        permissive, NO_SLEEP, NJT_RT_NOW, env={"MONITOR_SKIP_PRODUCTION": "1", **SCHEDULED_RUN}
    )
    njt_calls = [url for url, _h, _p in fetch.calls if "njt" in url.lower()]
    assert njt_calls == [], f"no credentials must mean no NJ Transit traffic, got {njt_calls}"
    by_name = {r.name: r for r in results}
    assert by_name["njt-static"].status == cm.WARN
    assert by_name["njt-realtime"].status == cm.WARN


# ---------------------------------------------------------------------------
# The mint rule (njt_mint_permitted): the README's budget rules, made code
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("yes", [None, "", "true", "false"])
def test_mint_rule_a_scheduled_runs_first_attempt_mints(yes):
    """The budget's four a day. The schedule needs no yes, and on a scheduled run the
    workflow maps the empty inputs context to "", which changes nothing."""
    env = {"GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1"}
    if yes is not None:
        env["MONITOR_NJT_MINT"] = yes
    assert cm.njt_mint_permitted(env) == (True, "a scheduled run, its first attempt")


@pytest.mark.parametrize(
    "env,expected",
    [
        (
            {"GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "2"},
            (False, "attempt 2 is a re-run, and a re-run never mints"),
        ),
        (
            {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_RUN_ATTEMPT": "3",
                "MONITOR_NJT_MINT": "true",
            },
            (False, "attempt 3 is a re-run, and a re-run never mints"),
        ),
        (
            {"GITHUB_RUN_ATTEMPT": "2", "MONITOR_NJT_MINT": "true"},
            (False, "attempt 2 is a re-run, and a re-run never mints"),
        ),
        (
            {"GITHUB_EVENT_NAME": "push", "GITHUB_RUN_ATTEMPT": "50"},
            (False, "attempt 50 is a re-run, and a re-run never mints"),
        ),
    ],
)
def test_mint_rule_any_attempt_above_one_is_refused(env, expected):
    """Whatever the event or the yes. A re-run keeps its original run's event (run 438's
    attempt 2 reads `schedule`, run 439's attempts 2 and 3 `workflow_dispatch`), so an
    arm that read only the event would let a re-run of a scheduled run mint."""
    assert cm.njt_mint_permitted(env) == expected


@pytest.mark.parametrize(
    "yes,expected",
    [
        ("true", (True, "a dispatch with njt_mint ticked")),
        ("false", (False, "a dispatch mints only with njt_mint ticked")),
        ("", (False, "a dispatch mints only with njt_mint ticked")),
        ("True", (False, "a dispatch mints only with njt_mint ticked")),
        ("1", (False, "a dispatch mints only with njt_mint ticked")),
        (None, (False, "a dispatch mints only with njt_mint ticked")),
    ],
)
def test_mint_rule_a_dispatch_mints_only_on_the_yes(yes, expected):
    """The workflow maps the ticked box as the string "true"; nothing else is a yes."""
    env = {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "1"}
    if yes is not None:
        env["MONITOR_NJT_MINT"] = yes
    assert cm.njt_mint_permitted(env) == expected


@pytest.mark.parametrize(
    "yes,expected",
    [
        ("true", (True, "a run by hand with MONITOR_NJT_MINT=true")),
        (None, (False, "a run by hand mints only with MONITOR_NJT_MINT=true")),
        ("1", (False, "a run by hand mints only with MONITOR_NJT_MINT=true")),
        ("TRUE", (False, "a run by hand mints only with MONITOR_NJT_MINT=true")),
    ],
)
def test_mint_rule_a_run_by_hand_mints_only_on_the_yes(yes, expected):
    """No GITHUB_EVENT_NAME at all is a run outside Actions: a developer's shell, where
    the project-root .env carries real credentials."""
    env = {} if yes is None else {"MONITOR_NJT_MINT": yes}
    assert cm.njt_mint_permitted(env) == expected


@pytest.mark.parametrize(
    "event", ["push", "pull_request", "workflow_run", "repository_dispatch", "", "Schedule"]
)
def test_mint_rule_any_other_event_is_refused(event):
    """Even with the yes. The workflow fires on its schedule and on dispatch only, so any
    other event is a workflow this rule was not written for."""
    env = {"GITHUB_EVENT_NAME": event, "GITHUB_RUN_ATTEMPT": "1", "MONITOR_NJT_MINT": "true"}
    assert cm.njt_mint_permitted(env) == (
        False,
        "only a scheduled run, a dispatch with njt_mint ticked, or a run by hand with "
        "MONITOR_NJT_MINT=true mints",
    )


@pytest.mark.parametrize(
    "attempt", [None, "0", "-1", "x", "", " 1", "+1", "1.0", "1_0", "\u0661", "9" * 5000]
)
def test_mint_rule_an_attempt_that_is_not_a_positive_integer_is_refused(attempt):
    """GitHub writes the attempt as ASCII digits from 1, in every step. A missing one
    beside an event, or anything int() would accept that GitHub never writes (a sign,
    a space, an underscore, an Arabic-Indic one, more digits than int() reads), is no
    attempt number, and a run that cannot say which attempt it is does not mint."""
    env = {"GITHUB_EVENT_NAME": "schedule", "MONITOR_NJT_MINT": "true"}
    if attempt is not None:
        env["GITHUB_RUN_ATTEMPT"] = attempt
    assert cm.njt_mint_permitted(env) == (False, "GITHUB_RUN_ATTEMPT is not a positive integer")


@pytest.mark.parametrize(
    "trigger,detail",
    [
        (
            {
                "GITHUB_EVENT_NAME": "workflow_dispatch",
                "GITHUB_RUN_ATTEMPT": "1",
                "MONITOR_NJT_MINT": "false",
            },
            "skipped (a dispatch mints only with njt_mint ticked; each mint is one of the "
            "account's 10 a day, shared with production)",
        ),
        (
            {"GITHUB_EVENT_NAME": "workflow_dispatch", "GITHUB_RUN_ATTEMPT": "2"},
            "skipped (attempt 2 is a re-run, and a re-run never mints; each mint is one of "
            "the account's 10 a day, shared with production)",
        ),
        (
            {},
            "skipped (a run by hand mints only with MONITOR_NJT_MINT=true; each mint is one "
            "of the account's 10 a day, shared with production)",
        ),
    ],
)
def test_a_refused_run_skips_both_njt_checks_in_the_rules_words(trigger, detail):
    """THE SKIP NAMES THE REASON AND THE BUDGET, on both NJ Transit lines, as a WARN: a
    run that was not allowed to spend a mint has checked nothing (never a PASS) by choice
    (never a FAIL). These are the two lines the post-merge dispatch and its re-run print."""
    results = cm.run_all(
        FakeFetcher({}),
        NO_SLEEP,
        NJT_RT_NOW,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_SKIP_PRODUCTION": "1",
            **trigger,
        },
    )
    by_name = {r.name: r for r in results}
    assert (by_name["njt-static"].status, by_name["njt-static"].detail) == (cm.WARN, detail)
    assert (by_name["njt-realtime"].status, by_name["njt-realtime"].detail) == (cm.WARN, detail)


def test_without_credentials_the_skip_still_names_the_credentials():
    """The rule speaks only for a run that could have minted. With no credentials there
    was nothing to refuse, and the line says what is missing, as it always has: on a run
    the rule permits, so the credentials arm is what skips it, and on one it refuses."""
    for trigger in (SCHEDULED_RUN, {}):
        _assert_the_credentials_skip(
            cm.run_all(
                FakeFetcher({}),
                NO_SLEEP,
                NJT_RT_NOW,
                env={"MONITOR_SKIP_PRODUCTION": "1", **trigger},
            )
        )


def _assert_the_credentials_skip(results):
    by_name = {r.name: r for r in results}
    for name in ("njt-static", "njt-realtime"):
        assert (by_name[name].status, by_name[name].detail) == (
            cm.WARN,
            "skipped (NJT_USERNAME/NJT_PASSWORD not set)",
        )


def test_a_refused_run_keeps_the_roster_of_23_checks():
    """A refusal changes two lines' words and nothing else: the same 23 checks in the same
    order as a run that minted, production included."""

    def run(trigger):
        production = _healthy_prod()

        def fetch(url, headers=None, params=None, files=None):
            if url == cm.njt_auth.NJT_TOKEN_URL:
                return cm.FetchResult(200, _njt_token())
            if url == cm.njt_static.NJT_STATIC_URL:
                return cm.FetchResult(200, _njt_zip())
            if url == cm.njt_feed.NJT_TU_URL:
                return cm.FetchResult(200, _njt_tu(prefix="X"))
            if url == cm.njt_feed.NJT_ALERTS_URL:
                return cm.FetchResult(200, _rt_feed())
            if url.startswith(_PROD_BASE):
                return production(url, headers, params, files)
            return cm.FetchResult(500, b"")

        env = {
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_STATUS_URL": _PROD_BASE,
            **trigger,
        }
        return [r.name for r in cm.run_all(fetch, NO_SLEEP, NJT_RT_NOW, env=env)]

    minted = run({"GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "1"})
    refused = run({"GITHUB_EVENT_NAME": "schedule", "GITHUB_RUN_ATTEMPT": "2"})
    assert len(minted) == 23
    assert refused == minted
    assert minted[minted.index("production:railroad-positions") + 1] == "production:njt-schedule"


# ---------------------------------------------------------------------------
# production:njt-schedule (the 2026-11-22 incident)
# ---------------------------------------------------------------------------

# What the mismatch arm's FAIL opens with against a production that publishes no refresh
# fields, beside a run that vouches for its download (ruling L, Claude's fifth pass on PR
# #165): what it reads, and nothing it instructs.
BEHIND = "production's schedule is behind NJ Transit's publication; this run vouches for its"


def _fresh(checked, mismatches=0, *, others=0):
    """This run's own decode: `checked` trips that could be, `mismatches` of them number
    mismatches, and `others` warnings of the other two kinds, each."""
    kinds = [cm.njt_feed.NUMBER_MISMATCH] * mismatches
    kinds += [cm.njt_feed.NO_IDENTITY, cm.njt_feed.REPEATED_IDENTITY] * others
    return cm.njt_feed.IdentityReport(
        checked + 3, checked, [cm.njt_feed.IdentityWarning(kind, "a warning") for kind in kinds]
    )


def _njt_feeds(checked, mismatches, nameless=0, repeated=0, **overrides):
    return {
        "total": 1,
        "ok": 1,
        "failed": [],
        "joined": checked + 1 if isinstance(checked, int) else None,
        "checked": checked,
        "number_mismatches": mismatches,
        "no_identity": nameless,
        "repeated_identity": repeated,
        **overrides,
    }


# When this run's NJ Transit download completed, as every schedule line below is handed it
# unless a test says otherwise: 2026-12-10 02:38:30.75 UTC, which prints to the second,
# truncated (Claude's pass on PR #165, item 5).
_DOWNLOADED_AT = 1796870310.75

# What every FAIL ends with since Claude's second pass on PR #165, item 2 (b), where
# the line is handed no content of this run's download (as _schedule_line hands none unless a
# test says otherwise) and production publishes no generation.content: the two contents,
# after the two instants.
_NO_CONTENTS = "; the download's content is not recorded and the generation's is not published"

# What every FAIL ends with against a production that serves no generation's promoted_at, as
# _status_json serves none: the two instants a promotion since the download is read from
# (item 5), and the two contents (the second pass's item 2 (b)).
_TIMES_NOT_PUBLISHED = (
    "; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
    "generation was promoted at not published" + _NO_CONTENTS
)


# What _schedule_line hands as this run's own witness read where a test names none: the
# committed capture's (_OWN_CAPTURE), missing no train, beside any decode. run_all hands a
# decode with its witness read, and since ruling L (Claude's fifth pass on PR #165) every
# FAIL ends its opening with whether that read vouches for the download, so a test of
# anything else about that FAIL (the refresh's fields, the instants, the contents) is handed
# one that vouches. A test of a read that is absent passes own=None.
_A_CLEAN_READ = object()


def _schedule_line(
    fresh,
    *,
    own=_A_CLEAN_READ,
    refused=False,
    downloaded_at=_DOWNLOADED_AT,
    content=None,
    **status_overrides,
):
    """production:njt-schedule as check_production reads it, handed this run's own decode
    (`fresh`), its own witnesses' counts (`own`: the committed capture's beside a decode,
    none without one, unless a test says otherwise), whether the app's gate refused its
    download, when that download completed and its content digest (none unless a test says
    otherwise), as run_all hands them."""
    if own is _A_CLEAN_READ:
        own = _witness_counts() if fresh is not None else None
    results = cm.check_production(
        _healthy_prod(**status_overrides),
        NO_SLEEP,
        1000.0,
        _PROD_BASE,
        upstream_njt_identity=fresh,
        upstream_njt_refused=refused,
        upstream_njt_witness=own,
        upstream_njt_downloaded_at=downloaded_at,
        upstream_njt_content=content,
    )
    (line,) = [r for r in results if r.name == "production:njt-schedule"]
    return line


def _assert_instructs_nothing(line):
    """Ruling L (Claude's fifth pass on PR #165, item 2): no clause of production:njt-schedule
    speaks of a licence or tells the reader to redeploy, whatever its verdict."""
    said = line.detail.lower()
    assert "licen" not in said and "redeploy" not in said, line.detail


_WITNESS_FAULT_CLAUSE = (
    "production's witnesses read nothing on its last decode (njt_feeds.witness_error: "
    "'the witness could not count: ZeroDivisionError'), so its MISS and stop runs are not "
    "moving"
)


def test_a_witness_fault_turns_an_in_step_pass_into_a_warn_that_says_so():
    """The review round's F7: a fault in the app's witnesses costs no poll and raises no
    code, so while it lasts the MISS and stop triggers are off and only njt_feeds says so.
    This line reads njt_feeds, so it carries it: an in-step PASS becomes a WARN."""
    error = "the witness could not count: ZeroDivisionError"
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(40, 0, witness_error=error))
    assert (line.status, line.detail) == (
        cm.WARN,
        "0 of 40 checked trips contradict the schedule's train number (41 joined, 0 with no "
        "identity, 0 repeated); " + _WITNESS_FAULT_CLAUSE,
    )


def test_a_witness_fault_beside_a_fail_keeps_the_fail_and_says_so():
    """A FAIL stays a FAIL, and says the witnesses read nothing too; a fault text the safe
    pattern refuses is said to be there and not quoted; a null witness_error says nothing."""
    error = "the witness could not count: ZeroDivisionError"
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(37, 37, witness_error=error))
    assert line.status == cm.FAIL
    assert line.detail.endswith("; " + _WITNESS_FAULT_CLAUSE)
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(40, 0, witness_error="[x](y)"))
    assert (line.status, line.detail.split("; ", 1)[1]) == (
        cm.WARN,
        "production's witnesses read nothing on its last decode (njt_feeds.witness_error: an "
        "error this monitor does not quote), so its MISS and stop runs are not moving",
    )
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(40, 0, witness_error=None))
    assert line.status == cm.PASS


def test_production_behind_a_clean_decode_fails_and_says_what_it_reads():
    """THE INCIDENT, as this check would have read it on 2026-11-22: production's 37 checked
    trains all contradicting its schedule, and run 470's own decode, 51 trips against the
    schedule it had just downloaded, contradicting nothing. Production publishes no refresh
    fields, so the FAIL opens with what it reads and, since ruling L (Claude's fifth pass on
    PR #165), instructs nothing: the clause after the opening says this run vouches for its
    download."""
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(37, 37))
    assert line.status == cm.FAIL
    assert line.detail == (
        "production's schedule is behind NJ Transit's publication; this run vouches for its "
        "download (37 of 37 checked trips contradict the schedule's train number (38 joined, 0 "
        "with no identity, 0 repeated); 0 of 51 against the schedule this run downloaded); "
        "this run's "
        "NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
        "generation was promoted at not published; the download's content is not recorded and "
        "the generation's is not published"
    )


# What the incident's FAIL sets production beside, the same in every case below.
_INCIDENT_TAIL = (
    "(37 of 37 checked trips contradict the schedule's train number (38 joined, 0 with no "
    "identity, 0 repeated); 0 of 51 against the schedule this run downloaded)"
)

# 2025-12-10T20:33:19.286 UTC as an epoch float; the line prints whole seconds, truncated.
_CHECKED_AT = 1765398799.286


def _njt_refresh(**fields):
    """static_archives as a Release 2 production serves it, NJ Transit's entry carrying the
    three fields the FAIL reads (an unchanged check, no error) and any changed by name."""
    entry = {
        "last_check": "unchanged",
        "last_checked_at": _CHECKED_AT,
        "last_refresh_error": None,
        **fields,
    }
    return {"njt": entry}


def _incident_with(static_archives):
    return _schedule_line(_fresh(51), njt_feeds=_njt_feeds(37, 37), static_archives=static_archives)


def test_production_behind_with_the_refresh_published_says_the_refresh_did_not_take():
    """THE INCIDENT AGAIN, on a production with Release 2's refresh (the design's 4.6, 4.10):
    the trains contradict a schedule the process could have refreshed and did not, so the
    FAIL names what the refresh last did, and its opening ends with whether this run vouches
    for its download (ruling L). The twin of
    test_production_behind_a_clean_decode_fails_and_says_what_it_reads, whose production
    publishes no refresh fields and keeps the opening it had."""
    line = _incident_with(_njt_refresh())
    assert (line.status, line.detail) == (
        cm.FAIL,
        "the refresh did not take: production's schedule is behind NJ Transit's publication, "
        "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        "error; this run vouches for its download (37 of 37 checked trips contradict "
        "the schedule's train number (38 joined, 0 with no identity, 0 repeated); 0 of 51 "
        "against the schedule this run downloaded); this run's NJ Transit download completed "
        "at 2026-12-10T02:38:30+00:00 and production's generation was promoted at not "
        "published; the download's content is not recorded and the generation's is not "
        "published",
    )
    _assert_instructs_nothing(line)


_TOOK = "the refresh did not take: production's schedule is behind NJ Transit's publication, and "
_VOUCHED = "; this run vouches for its download " + _INCIDENT_TAIL + _TIMES_NOT_PUBLISHED


@pytest.mark.parametrize(
    "fields,reads",
    [
        *[
            (
                {"last_check": outcome},
                f"last_check {outcome} at 2025-12-10T20:33:19+00:00, no error",
            )
            for outcome in ("unchanged", "promoted", "refused", "failed", "deferred", "held_back")
        ],
        # Production's own error, in words the safe pattern takes: quoted.
        (
            {"last_check": "failed", "last_refresh_error": "getGTFS answered HTTP 503 (retry)"},
            "last_check failed at 2025-12-10T20:33:19+00:00, "
            "error 'getGTFS answered HTTP 503 (retry)'",
        ),
        # The pattern's 200-character bound, from each side.
        (
            {"last_refresh_error": "e" * 200},
            "last_check unchanged at 2025-12-10T20:33:19+00:00, error '" + "e" * 200 + "'",
        ),
        (
            {"last_refresh_error": "e" * 201},
            "last_check unchanged at 2025-12-10T20:33:19+00:00, "
            "an error this monitor does not quote",
        ),
        # Markdown the job summary would render, or too long: said to be there, never quoted.
        (
            {"last_refresh_error": "bad *zip*"},
            "last_check unchanged at 2025-12-10T20:33:19+00:00, "
            "an error this monitor does not quote",
        ),
        (
            {"last_refresh_error": "[x](https://evil.example)"},
            "last_check unchanged at 2025-12-10T20:33:19+00:00, "
            "an error this monitor does not quote",
        ),
        (
            {"last_refresh_error": "x" * 300},
            "last_check unchanged at 2025-12-10T20:33:19+00:00, "
            "an error this monitor does not quote",
        ),
        (
            {"last_refresh_error": 503},
            "last_check unchanged at 2025-12-10T20:33:19+00:00, "
            "an error this monitor does not quote",
        ),
        # Only the six outcomes are printed.
        (
            {"last_check": "exploded"},
            "last_check unreadable at 2025-12-10T20:33:19+00:00, no error",
        ),
        (
            {"last_check": "<b>promoted</b>"},
            "last_check unreadable at 2025-12-10T20:33:19+00:00, no error",
        ),
        ({"last_check": None}, "last_check unreadable at 2025-12-10T20:33:19+00:00, no error"),
        # A time that is no finite number, or one no calendar holds.
        ({"last_checked_at": float("nan")}, "last_check unchanged at unreadable, no error"),
        ({"last_checked_at": "1765398799.286"}, "last_check unchanged at unreadable, no error"),
        ({"last_checked_at": 1e300}, "last_check unchanged at unreadable, no error"),
        ({"last_checked_at": True}, "last_check unchanged at unreadable, no error"),
        ({"last_checked_at": None}, "last_check unchanged at unreadable, no error"),
        ({"last_checked_at": 10**400}, "last_check unchanged at unreadable, no error"),
    ],
    ids=[
        "unchanged",
        "promoted",
        "refused",
        "failed",
        "deferred",
        "held_back",
        "error-quoted",
        "error-200",
        "error-201",
        "error-asterisk",
        "error-bracket",
        "error-300",
        "error-not-text",
        "outcome-unknown",
        "outcome-markup",
        "outcome-null",
        "at-nan",
        "at-text",
        "at-1e300",
        "at-bool",
        "at-null",
        "at-too-large-for-a-float",
    ],
)
def test_the_refresh_did_not_take_names_only_what_it_can_read(fields, reads):
    """Every field comes off the wire and into the job summary, so each is printed only in
    a form the monitor recognizes: the six outcomes, a finite time as UTC, an error in the
    safe pattern. Anything else is said to be unreadable, or there, and the FAIL stands."""
    line = _incident_with(_njt_refresh(**fields))
    assert (line.status, line.detail) == (
        cm.FAIL,
        _TOOK + "static_archives.njt reads " + reads + _VOUCHED,
    )


@pytest.mark.parametrize(
    "static_archives,contents",
    [
        ({}, _NO_CONTENTS),
        ({"njt": None}, _NO_CONTENTS),
        ({"njt": "ready"}, _NO_CONTENTS),
        ({"subway": {"last_check": "unchanged"}}, _NO_CONTENTS),
        # Release 1's entry: a generation, and no refresh fields at all. Its content is eight
        # hex digits, short of the sixteen a FAIL prints, so it is unreadable (Claude's second
        # pass on PR #165, item 2 (b)).
        (
            {"njt": {"generation": {"content": "0f22be6c"}}},
            "; the download's content is not recorded and the generation's is unreadable",
        ),
        ({"njt": {"last_checked_at": _CHECKED_AT, "last_refresh_error": None}}, _NO_CONTENTS),
        ([], _NO_CONTENTS),
    ],
    ids=["empty", "null", "text", "subway-only", "release-1", "no-last_check", "a-list"],
)
def test_a_production_without_refresh_fields_keeps_the_old_opening(static_archives, contents):
    """last_check is what says the refresh is there to have taken it. Without it the FAIL
    opens as it did before Release 2, with what it reads, and since ruling L (Claude's fifth
    pass on PR #165) it instructs nothing: the old instruction after the opening is gone, and
    the opening ends with whether this run vouches for its download, as every FAIL's does."""
    line = _incident_with(static_archives)
    assert (line.status, line.detail) == (
        cm.FAIL,
        "production's schedule is behind NJ Transit's publication; this run vouches for its "
        "download "
        + _INCIDENT_TAIL
        + "; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
        "production's generation was promoted at not published" + contents,
    )


def test_production_and_this_run_both_dirty_is_upstream_disagreeing_with_itself():
    """RUN 445's SHAPE: the schedule this run downloaded is contradicted too, so a cold start
    would load it, and the line neither fails nor instructs anything."""
    line = _schedule_line(_fresh(45, 41), njt_feeds=_njt_feeds(44, 40))
    assert line.status == cm.WARN
    assert line.detail == (
        "NJ Transit's realtime feed disagrees with its own schedule, so a cold start would "
        "load one that disagrees too: 40 of 44 checked trips contradict the schedule's train "
        "number (45 joined, 0 with no identity, 0 repeated); 41 of 45 against the schedule "
        "this run downloaded"
    )


@pytest.mark.parametrize(
    "fresh,why",
    [
        (None, "it made no decode against a schedule"),
        (_fresh(0), "its own decode checked 0 of 3 joined"),
        (_fresh(4), "its own decode checked 4 of 7 joined"),
        # Most of what it joined could not be checked, so what could says little (the second
        # round's F8).
        (cm.njt_feed.IdentityReport(60, 5, []), "its own decode checked 5 of 60 joined"),
    ],
    ids=["none", "empty", "four", "mostly-unchecked"],
)
def test_production_behind_with_nothing_to_set_beside_it_warns(fresh, why):
    """It cannot say which side moved, and says that, and why it cannot."""
    line = _schedule_line(fresh, njt_feeds=_njt_feeds(37, 37))
    assert line.status == cm.WARN
    assert line.detail == (
        "37 of 37 checked trips contradict the schedule's train number (38 joined, 0 with no "
        f"identity, 0 repeated); this run has nothing to set beside it ({why}), so it cannot "
        "say whether production's schedule is behind or NJ Transit disagrees with itself"
    )


@pytest.mark.parametrize(
    "checked,mismatches,behind",
    [(20, 5, True), (21, 5, False), (17, 4, False), (40, 9, False), (40, 10, True)],
)
def test_production_is_behind_at_the_apps_own_threshold(checked, mismatches, behind):
    """Five, and a quarter: the numbers the app's /healthz code uses, each side of both."""
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(checked, mismatches))
    assert (line.status, BEHIND in line.detail) == ((cm.FAIL, True) if behind else (cm.PASS, False))


@pytest.mark.parametrize(
    "own,status",
    [
        ((51, 12), "FAIL"),
        ((51, 13), "WARN"),
        ((5, 5), "WARN"),
        ((5, 4), "WARN"),
        ((5, 2), "WARN"),
        ((5, 1), "FAIL"),
    ],
)
def test_this_runs_decode_is_clean_under_one_in_four(own, status):
    """Not "zero": a stray mismatch in the fresh decode is not a feed at odds with itself,
    and would otherwise be what turned a FAIL into a WARN. And not "under five": four of
    five is (the branch's review, F4)."""
    assert _schedule_line(_fresh(*own), njt_feeds=_njt_feeds(37, 37)).status == status


def test_the_other_kinds_say_nothing_of_either_schedule():
    """Sixteen entities of the other two kinds in this run's decode, and sixty in
    production's: neither is a mismatch, so the incident still FAILs and a deployment in
    step still PASSes."""
    assert _schedule_line(_fresh(51, others=8), njt_feeds=_njt_feeds(37, 37)).status == cm.FAIL
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(48, 1, 30, 31))
    assert (line.status, line.detail) == (
        cm.PASS,
        "1 of 48 checked trips contradict the schedule's train number (49 joined, 30 with no "
        "identity, 31 repeated)",
    )


@pytest.mark.parametrize(
    "fresh,checked,mismatches,status,tail",
    [
        (_fresh(51), 4, 4, "WARN", "beside 51 this run checked"),
        # A quarter or more contradicted without the five to be over the threshold by: not
        # in step, and not enough to say behind (the second round's F2).
        (_fresh(51), 5, 4, "WARN", "beside 51 this run checked"),
        (_fresh(51), 16, 4, "WARN", "beside 51 this run checked"),
        (_fresh(19), 16, 4, "PASS", None),
        (_fresh(51), 0, 0, "WARN", "beside 51 this run checked"),
        (_fresh(20), 0, 0, "WARN", "beside 20 this run checked"),
        (_fresh(19), 4, 4, "PASS", None),
        (_fresh(0), 0, 0, "PASS", None),
        (None, 4, 4, "PASS", None),
    ],
)
def test_production_with_too_few_trips_to_judge_says_so(fresh, checked, mismatches, status, tail):
    """A quiet night is a PASS that claims nothing. Beside a full feed's worth checked by
    this run in the same minutes it is a schedule that does not have the trips, the
    2026-11-03 shape, which no mismatch can show (the branch's review, F2)."""
    line = _schedule_line(fresh, njt_feeds=_njt_feeds(checked, mismatches))
    assert line.status == status
    assert "too few to judge" in line.detail
    if tail is None:
        assert line.detail.endswith(": too few to judge")
    else:
        assert tail in line.detail


@pytest.mark.parametrize(
    "njt_feeds,detail",
    [
        (None, "/api/status served no njt_feeds, so there is no decode to judge"),
        ([1], "/api/status served no njt_feeds, so there is no decode to judge"),
        (
            {"total": 1, "ok": 1, "failed": [], "cross_check_failures": 41},
            "njt_feeds carries no count of checked trips and mismatches to judge by",
        ),
        (
            {**_njt_feeds(None, None, None, None), "ok": 0, "failed": ["njt"]},
            "production's last NJ Transit poll failed, so there is no decode to judge",
        ),
        (_njt_feeds(37, "37"), "njt_feeds' checked and number_mismatches are not two counts"),
        (_njt_feeds(37, True), "njt_feeds' checked and number_mismatches are not two counts"),
        (_njt_feeds(37, -1), "njt_feeds' checked and number_mismatches are not two counts"),
        (_njt_feeds(37, 3.5), "njt_feeds' checked and number_mismatches are not two counts"),
        (_njt_feeds(37, None), "njt_feeds' checked and number_mismatches are not two counts"),
        # More mismatches than trips that could be checked is no reading of any decode.
        (_njt_feeds(3, 37), "njt_feeds' checked and number_mismatches are not two counts"),
        (_njt_feeds(0, 5), "njt_feeds' checked and number_mismatches are not two counts"),
    ],
)
def test_production_counts_it_cannot_read_warn_and_never_fail(njt_feeds, detail):
    line = _schedule_line(_fresh(51), njt_feeds=njt_feeds)
    assert (line.status, line.detail) == (cm.WARN, detail)


def test_a_count_too_large_for_a_float_is_judged_and_aborts_nothing():
    line = _schedule_line(_fresh(51), njt_feeds=_njt_feeds(10**400, 5))
    assert line.status == cm.PASS


@pytest.mark.parametrize(
    "joined,checked,status",
    [(126, 0, "WARN"), (126, 62, "WARN"), (126, 63, "PASS"), (20, 9, "WARN"), (19, 5, "PASS")],
)
def test_a_held_schedule_without_its_train_numbers_is_not_read_as_agreement(
    joined, checked, status
):
    """It joins a full feed and can check less than half of it, so it contradicts nothing
    whatever it says (the second round's F4). Beside any decode of this run's, or none."""
    for fresh in (_fresh(51), None):
        line = _schedule_line(fresh, njt_feeds=_njt_feeds(checked, 0, joined=joined))
        assert line.status == status
        assert ("too little of what joined" in line.detail) is (status == "WARN")


@pytest.mark.parametrize("key", ["joined", "no_identity", "repeated_identity"])
@pytest.mark.parametrize("value", ["absent", None, "x", -1])
def test_a_count_the_verdict_does_not_need_never_hides_it(key, value):
    """The incident in full, with one of the other three counts unreadable: it FAILs all the
    same (the branch's review, F16)."""
    counts = _njt_feeds(37, 37)
    if value == "absent":
        del counts[key]
    else:
        counts[key] = value
    line = _schedule_line(_fresh(51), njt_feeds=counts)
    assert line.status == cm.FAIL
    assert "an unreadable number" in line.detail
    # And it turns a PASS into a WARN, in step or too thin to say (the second round's F5).
    for checked in (48, 4):
        line = _schedule_line(
            None, njt_feeds={**counts, "checked": checked, "number_mismatches": 0}
        )
        assert line.status == cm.WARN, line


def test_the_counts_this_reads_are_the_counts_the_app_publishes():
    """Mirrored literals, held to the app's own names so a rename fails here and not in a
    scheduled run that reads the new release as an old one."""
    import models

    mirrored = {*cm._NJT_VERDICT_COUNTS, *cm._NJT_OTHER_COUNTS}
    assert mirrored == set(cm.njt_feed.IdentityReport(0, 0, []).counts())
    # `generation` (Release 2, Step 1) names the publication the counts were decoded
    # under and is no count, so it joins the exclusion set rather than the mirror (the
    # design's 4.8).
    not_counts = {"total", "ok", "failed", "generation"}
    # The two witnesses' counts and their fault (Release 2, Step 2; the design's 3.8) are
    # served beside the identity counts and NOT mirrored with them: the mismatch arm judges
    # the mismatch rule, and the witness arm (Claude's pass on PR #165, item 2) reads the
    # seven counts by the decoder's own names, WITNESS_COUNT_KEYS, as the last assertion
    # holds them. Named as a literal, so a field added to NjtFeedHealth must be put on one
    # side of this split or the other by a person.
    witness = {
        "running",
        "added",
        "missed",
        "absent_stop_trips",
        "absent_stop_calls",
        "measured_pairs",
        "fast_pairs",
        "witness_error",
    }
    fields = set(models.NjtFeedHealth.model_fields)
    assert mirrored == fields - not_counts - witness
    assert fields == mirrored | not_counts | witness
    assert not (mirrored & witness) and not (not_counts & witness)
    # The seven counts are the decoder's own names for them, witness_error the poll's.
    assert witness - {"witness_error"} == set(cm.njt_feed.WITNESS_COUNT_KEYS)


def test_production_not_configured_has_no_schedule_to_be_behind():
    line = _schedule_line(None, njt_static="not-configured", njt_feeds=None)
    assert (line.status, line.detail) == (
        cm.PASS,
        "njt_static is not-configured, so no trip joins a schedule",
    )


# THE NOTE ON njt-schedule-behind, PINNED AS A LITERAL ("Open at the build", item 11: "Pin
# the text in the test item 11 names"), here so the witness tests below share one copy.
# Release 2, Step 2 rewrote it (4.6): the code is raised by any of three witnesses. Since
# ruling L (Claude's fifth pass on PR #165) ruling 3's clause keeps its first half, that
# production:njt-schedule says whether the refresh has taken the publication, and drops the
# half that named a FAIL as licensing anything: nothing does.
_SCHEDULE_BEHIND_NOTE = (
    "for ten minutes of the NJ Transit decodes that could say, and through any outage or "
    "quiet night since, production's trains have disagreed with the schedule it holds, by "
    "the witness named here; riders are shown the trains' own numbers, and a train the "
    "schedule cannot speak for its own last stop or, where the stop witness marks it, its "
    "line and number; production:njt-schedule says whether the refresh has taken the "
    "publication"
)


def _schedule_health_line(*codes, **status_overrides):
    results = cm.check_production(
        _healthy_prod(health=_healthz_json(degraded=list(codes)), **status_overrides),
        NO_SLEEP,
        1000.0,
        _PROD_BASE,
    )
    return next(r for r in results if r.name == "production:healthz")


def test_the_schedule_code_is_a_warn_on_the_health_line_with_its_note():
    """njt-schedule-behind cannot tell a replaced schedule from run 445's shape, and
    production:njt-schedule can, so the health line says what the code means and the other
    line is the one that fails the run. Beside any other recognized code it still FAILs.
    _status_json publishes no njt_evidence, a production before Step 2, so the line says
    it names no witness rather than naming one."""
    import models

    assert "njt-schedule-behind" not in models.HEALTH_GATING_CODES

    line = _schedule_health_line("njt-schedule-behind")
    assert (line.status, line.detail) == (
        cm.WARN,
        "degraded: njt-schedule-behind; for ten minutes of the NJ Transit decodes that could "
        "say, and through any outage or quiet night since, production's trains have "
        "disagreed with the schedule it holds, by the witness named here; riders are shown "
        "the trains' own numbers, and a train the schedule cannot speak for its own last "
        "stop or, where the stop witness marks it, its line and number; "
        "production:njt-schedule says whether the refresh has taken the publication; "
        "/api/status names no witness (no njt_evidence.raised_by: a release before Step 2)",
    )
    assert line.detail == (
        "degraded: njt-schedule-behind; "
        + _SCHEDULE_BEHIND_NOTE
        + "; /api/status names no witness (no njt_evidence.raised_by: a release before Step 2)"
    )
    assert _schedule_health_line("njt-schedule-behind", "subway-groups-down").status == cm.FAIL


_BEHIND_WORDS = "the behind run (trains whose numbers contradict their trip ids')"
_NO_WITNESS_PAST_HOLD = (
    "/api/status names no witness past its hold (njt_evidence.raised_by is empty)"
)
_NO_WITNESS_PUBLISHED = (
    "/api/status names no witness (no njt_evidence.raised_by: a release before Step 2)"
)
_MISS_WORDS = "the MISS run (trip ids the schedule lacks)"
_STOP_WORDS = "the stop run (stop ids the held table lacks, or speeds no train makes)"


@pytest.mark.parametrize(
    "evidence,clause",
    [
        ({"raised_by": ["behind"]}, "raised by " + _BEHIND_WORDS),
        ({"raised_by": ["miss"]}, "raised by " + _MISS_WORDS),
        ({"raised_by": ["stop"]}, "raised by " + _STOP_WORDS),
        ({"raised_by": ["miss", "stop"]}, f"raised by {_MISS_WORDS} and {_STOP_WORDS}"),
        # In the closed set's order whatever order production serves them in.
        (
            {"raised_by": ["stop", "miss", "behind"]},
            f"raised by {_BEHIND_WORDS} and {_MISS_WORDS} and {_STOP_WORDS}",
        ),
        # A name outside the closed set comes off the wire into a markdown summary, so it
        # is counted and never quoted.
        ({"raised_by": ["<b>late</b>"]}, "raised by 1 witness this monitor does not know"),
        # One unknown beside a known name, and two (the review round: they once printed
        # "witnesss").
        (
            {"raised_by": ["behind", "**x**"]},
            f"raised by {_BEHIND_WORDS}; and 1 witness this monitor does not know",
        ),
        (
            {"raised_by": ["behind", "x", "y"]},
            f"raised by {_BEHIND_WORDS}; and 2 witnesses this monitor does not know",
        ),
        # Not a string at all: a list or an object off the wire is counted, never looked up
        # (the review round: an unhashable one raised TypeError and stopped the run before
        # any line was printed or the push file written).
        ({"raised_by": [["behind"]]}, "raised by 1 witness this monitor does not know"),
        (
            {"raised_by": [{"a": 1}, "miss", 7]},
            f"raised by {_MISS_WORDS}; and 2 witnesses this monitor does not know",
        ),
        ({"raised_by": []}, _NO_WITNESS_PAST_HOLD),
        (None, _NO_WITNESS_PUBLISHED),
        ({}, _NO_WITNESS_PUBLISHED),
    ],
    ids=[
        "behind",
        "miss",
        "stop",
        "miss-and-stop",
        "all-three-reordered",
        "unknown",
        "behind-and-one-unknown",
        "behind-and-two-unknown",
        "a-list",
        "an-object-a-name-and-a-number",
        "empty",
        "no-njt_evidence",
        "no-raised_by",
    ],
)
def test_the_schedule_code_names_the_witness_that_raised_it(evidence, clause):
    """Q8, Q9: the note "widened to name which witness raised it", from /api/status's
    njt_evidence.raised_by, after the note and on the same WARN. Only the three names the
    app publishes are printed, each in the monitor's own words."""
    overrides = {} if evidence is None else {"njt_evidence": evidence}
    line = _schedule_health_line("njt-schedule-behind", **overrides)
    assert (line.status, line.detail) == (
        cm.WARN,
        f"degraded: njt-schedule-behind; {_SCHEDULE_BEHIND_NOTE}; {clause}",
    )
    assert "<b>" not in line.detail and "**x**" not in line.detail


def test_the_witness_clause_rides_only_with_the_schedule_code():
    """njt_evidence alone raises nothing on this line: the app's /healthz is what says the
    code is raised, and the clause explains the code."""
    line = _schedule_health_line("subway-groups-down", njt_evidence={"raised_by": ["miss"]})
    assert (line.status, line.detail) == (cm.FAIL, "degraded: subway-groups-down")


# _njt_tu's thirty trips, as the archive the run downloads would give them.
_NJT_THIRTY_TRIPS = (
    "route_id,service_id,trip_id,trip_headsign,direction_id,trip_short_name,shape_id\n"
    + "".join(f"1,S,T{i},NY,0,{3800 + i},s1\n" for i in range(30))
)


_NJT_NO_DECODE = "(it made no decode against a schedule)"


@pytest.mark.parametrize(
    "case,status,tail",
    [
        ("clean", "FAIL", "; 0 of 30 against the schedule this run downloaded)"),
        ("dirty", "WARN", "; 30 of 30 against the schedule this run downloaded"),
        # By night as by day: the decode is as good a witness at 03:00.
        ("overnight", "FAIL", "; 0 of 30 against the schedule this run downloaded)"),
        # A re-run may not mint, so there is no decode at all.
        ("re-run", "WARN", _NJT_NO_DECODE),
        ("unreadable", "WARN", _NJT_NO_DECODE),
        # The archive parsed and the app's gate refuses it: the decode against it is clean,
        # and a cold start onto it would serve no NJ Transit (the first round's F3).
        ("refused", "WARN", "gate refuses that publication (njt-static)"),
        # njt-static FAILs on a check of the monitor's own over a publication the app loads,
        # so the refresh still did not take it (the second round's F3).
        ("monitor-only FAIL", "FAIL", "; 0 of 30 against the schedule this run downloaded)"),
    ],
)
def test_run_all_hands_its_own_decode_to_the_schedule_check(case, status, tail):
    """THE HAND-OFF, which run_all alone expresses. The one NJ Transit decode the run makes
    anyway is what production's counts are set beside, and it costs no mint and no request
    of its own: one getToken and one trip-update POST, whichever way it reads, and neither
    on a run that may not mint."""
    production = _healthy_prod(njt_feeds=_njt_feeds(37, 37))
    archive = {
        "unreadable": b"not a zip",
        "refused": _njt_zip(**{"trips.txt": _NJT_THIRTY_TRIPS}, last_service="20260101"),
        "monitor-only FAIL": _njt_zip(
            **{
                "trips.txt": _NJT_THIRTY_TRIPS,
                "stops.txt": _NJT_STOPS + _NJT_IDENTITY.replace("109,NY,", "109,NYP,"),
            }
        ),
    }.get(case, _njt_zip(**{"trips.txt": _NJT_THIRTY_TRIPS}))
    now = NJT_RT_CLOSED if case == "overnight" else NJT_RT_NOW
    calls = []

    def fetch(url, headers=None, params=None, files=None):
        calls.append(url)
        if url == cm.njt_auth.NJT_TOKEN_URL:
            return cm.FetchResult(200, _njt_token())
        if url == cm.njt_static.NJT_STATIC_URL:
            return cm.FetchResult(200, archive)
        if url == cm.njt_feed.NJT_TU_URL:
            return cm.FetchResult(200, _njt_tu(entity_ids=case != "dirty", header_ts=now))
        if url == cm.njt_feed.NJT_ALERTS_URL:
            return cm.FetchResult(200, _rt_feed())
        if url.startswith(_PROD_BASE):
            return production(url, headers, params, files)
        return cm.FetchResult(500, b"")

    attempt = "2" if case == "re-run" else "1"
    results = cm.run_all(
        fetch,
        NO_SLEEP,
        now,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_STATUS_URL": _PROD_BASE,
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_RUN_ATTEMPT": attempt,
        },
    )
    (line,) = [r for r in results if r.name == "production:njt-schedule"]
    assert (line.status, tail in line.detail) == (status, True), line
    (static,) = [r for r in results if r.name == "njt-static"]
    failed = case in ("unreadable", "refused", "monitor-only FAIL")
    assert (static.status == cm.FAIL) is failed, static
    spent = 0 if case == "re-run" else 1
    assert calls.count(cm.njt_auth.NJT_TOKEN_URL) == spent
    assert calls.count(cm.njt_feed.NJT_TU_URL) == spent


# ---------------------------------------------------------------------------
# production:njt-schedule's witness arm, its two instants and its two faults (Claude's pass
# on PR #165, items 2, 5 and 8)
# ---------------------------------------------------------------------------

# The committed capture's own instant, the one every NJ Transit golden decodes at.
_NJT_CAPTURE_NOW = json.loads((FIX / "njt_tu_expected.json").read_text(encoding="utf-8"))["now"]

# Production's generation.promoted_at where a test serves one: 2026-12-09 20:33:19.5 UTC,
# before _DOWNLOADED_AT, a promotion the run saw. It prints as 20:33:20, rounded up toward
# showing a promotion after the download (_fail_times, the second review round's F9).
_PROMOTED_AT = 1796848399.5


@pytest.fixture(scope="module")
def njt_held():
    """The generation production would hold for the committed njt_gtfs, built as
    test_njt_refresh_evidence.py builds its `held`: the app's own parser over the zip the
    golden builds, then the generation's served stops, trip index and line names."""
    import njt_generations

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for path in sorted((FIX / "njt_gtfs").iterdir()):
            if path.suffix == ".txt":
                zf.writestr(path.name, path.read_text(encoding="utf-8"))
    return njt_generations.from_parse(cm.njt_static._parse_zip(buffer))


def _read_committed(held, name):
    """One committed trip-update body read under the held generation as production's trains
    poll reads it: the decode's identity report, and the two witnesses' counts."""
    return _read_under(held, (FIX / name).read_bytes())


def _read_under(held, raw):
    """A trip-update body read under the held generation as production's trains poll reads
    it (pollers: the decode, then read_witnesses over the generation's served stops)."""
    _, _, _, report = cm.njt_feed.decode_njt_trip_updates(
        raw, held.stops, held.trips, _NJT_CAPTURE_NOW, held.lines
    )
    return report, cm.njt_feed.read_witnesses(raw, held.stops, held.trips)


def _committed_archive(extra_stops=""):
    """The committed njt_gtfs as the archive this run downloads, with `extra_stops` rows
    appended to its stops.txt."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for path in sorted((FIX / "njt_gtfs").iterdir()):
            if path.suffix == ".txt":
                text = path.read_text(encoding="utf-8")
                zf.writestr(path.name, text + extra_stops if path.name == "stops.txt" else text)
    return buffer.getvalue()


def _run_all_logged(monkeypatch, *, archive, body, production, now=NJT_RT_NOW):
    """run_all over this run's NJ Transit `archive` and trip-update `body`, beside a
    production `production` serves (_healthy_prod), on a run that may mint. Returns its lines
    by name and one list of when the archive's response was returned ("archive"), when the
    run's clock was read ("clock") and when the app's gate was asked of bytes ("gate"), so a
    test can say which came first (the second review round's F10)."""
    events = []

    def fetch(url, headers=None, params=None, files=None):
        if url == cm.njt_auth.NJT_TOKEN_URL:
            return cm.FetchResult(200, _njt_token())
        if url == cm.njt_static.NJT_STATIC_URL:
            events.append("archive")
            return cm.FetchResult(200, archive)
        if url == cm.njt_feed.NJT_TU_URL:
            return cm.FetchResult(200, body)
        if url == cm.njt_feed.NJT_ALERTS_URL:
            return cm.FetchResult(200, _rt_feed())
        if url.startswith(_PROD_BASE):
            return production(url, headers, params, files)
        return cm.FetchResult(500, b"")

    real_gate = cm._app_gate

    def gate(raw, filename, check):
        events.append("gate")
        return real_gate(raw, filename, check)

    def clock():
        events.append("clock")
        return _DOWNLOADED_AT

    monkeypatch.setattr(cm, "_app_gate", gate)
    results = cm.run_all(
        fetch,
        NO_SLEEP,
        now,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_STATUS_URL": _PROD_BASE,
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_RUN_ATTEMPT": "1",
        },
        clock=clock,
    )
    return {r.name: r for r in results}, events


def _served(report, counts):
    """njt_feeds as production serves them for that decode (models.NjtFeedHealth)."""
    return {
        "total": 1,
        "ok": 1,
        "failed": [],
        **report.counts(),
        **counts.counts(),
        "witness_error": None,
    }


def _refreshed():
    """static_archives as a Step 2 production serves it: an unchanged check, no error, and
    the generation it holds promoted before this run's download."""
    return _njt_refresh(generation={"promoted_at": _PROMOTED_AT})


# What this run reads when the trains are read under the publication they are on: the
# committed capture against njt_gtfs (test_njt_refresh_evidence pins the same counts).
_OWN_CAPTURE = {
    "running": 90,
    "added": 4,
    "missed": 0,
    "absent_stop_trips": 0,
    "absent_stop_calls": 0,
    "measured_pairs": 1130,
    "fast_pairs": 8,
}


def test_the_stop_stand_in_with_trip_ids_kept_fails_by_the_stop_witness(njt_held):
    """THE OUTSIDE REVIEW'S FIRST CASE (the review round's F1), on the committed stand-in.
    Production holds njt_gtfs and decodes njt_tu_stops_renumbered_trips_kept.pb, 2026-11-03's
    stop ids with the trip ids kept: its 86 checked trains are in step, so the mismatch arm
    sees nothing wrong, and before the witness arm this line read, observed on the build:

        PASS, "0 of 86 checked trips contradict the schedule's train number (86 joined, 0
        with no identity, 0 repeated)"

    while 85 of its trips called at stop ids its table lacks and 556 of 919 measured pairs
    ran above 250 km/h. This run reads the committed capture against the same table, the
    trains under the publication they are on, its download accepted by the app's gate: its
    own stop witness is under (no absent stop, 8 of 1,130 pairs fast), so the stop witness
    FAILs the line, and this run vouches for its download."""
    report, counts = _read_committed(njt_held, "njt_tu_stops_renumbered_trips_kept.pb")
    served = _served(report, counts)
    assert served == {
        "total": 1,
        "ok": 1,
        "failed": [],
        "joined": 86,
        "checked": 86,
        "number_mismatches": 0,
        "no_identity": 0,
        "repeated_identity": 0,
        "running": 90,
        "added": 4,
        "missed": 0,
        "absent_stop_trips": 85,
        "absent_stop_calls": 215,
        "measured_pairs": 919,
        "fast_pairs": 556,
        "witness_error": None,
    }
    fresh, own = _read_committed(njt_held, "njt_tu.pb")
    assert (fresh.joined, fresh.checked, fresh.counts()["number_mismatches"]) == (86, 86, 0)
    assert own.counts() == _OWN_CAPTURE

    line = _schedule_line(fresh, own=own, njt_feeds=served, static_archives=_refreshed())
    assert (line.status, line.detail) == (
        cm.FAIL,
        "0 of 86 checked trips contradict the schedule's train number (86 joined, 0 with no "
        "identity, 0 repeated); the refresh did not take: production's schedule is not the "
        "one NJ Transit's trains run to, by the stop witness (85 trips call at a stop id "
        "production's schedule lacks, 556 of 919 measured pairs above 250 km/h; 0 trips and 8 "
        "of 1130 pairs against the schedule this run downloaded), and static_archives.njt "
        "reads last_check unchanged at 2025-12-10T20:33:19+00:00, no error; this run vouches "
        "for its download; this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )


def test_the_stop_stand_in_with_trip_ids_replaced_fails_by_both_witnesses(njt_held):
    """THE OUTSIDE REVIEW'S SECOND CASE: njt_tu_stops_renumbered.pb, the trip ids replaced
    too. Production joins and checks nothing, so before the witness arm this line read,
    observed on the build:

        WARN, "0 of 0 checked trips contradict the schedule's train number (0 joined, 0 with
        no identity, 0 repeated): too few to judge, beside 86 this run checked against the
        schedule it downloaded, so production's schedule may not have these trips"

    Production is past the code's threshold by both witnesses (86 of 90 running trains
    missed, none ADDED; 85 trips at absent stop ids), this run's own read is under both, and
    the line FAILs naming each, after the mismatch arm's WARN."""
    report, counts = _read_committed(njt_held, "njt_tu_stops_renumbered.pb")
    served = _served(report, counts)
    assert served == {
        "total": 1,
        "ok": 1,
        "failed": [],
        "joined": 0,
        "checked": 0,
        "number_mismatches": 0,
        "no_identity": 0,
        "repeated_identity": 0,
        "running": 90,
        "added": 4,
        "missed": 86,
        "absent_stop_trips": 85,
        "absent_stop_calls": 215,
        "measured_pairs": 919,
        "fast_pairs": 556,
        "witness_error": None,
    }
    fresh, own = _read_committed(njt_held, "njt_tu.pb")

    line = _schedule_line(fresh, own=own, njt_feeds=served, static_archives=_refreshed())
    assert (line.status, line.detail) == (
        cm.FAIL,
        "0 of 0 checked trips contradict the schedule's train number (0 joined, 0 with no "
        "identity, 0 repeated): too few to judge, beside 86 this run checked against the "
        "schedule it downloaded, so production's schedule may not have these trips; the "
        "refresh did not take: production's schedule is not the one NJ Transit's trains run "
        "to, by the MISS witness (86 of 90 running trains carry a trip id production's "
        "schedule lacks and are not marked ADDED; 0 of 90 against the schedule this run "
        "downloaded) and the stop witness (85 trips call at a stop id production's schedule "
        "lacks, 556 of 919 measured pairs above 250 km/h; 0 trips and 8 of 1130 pairs against "
        "the schedule this run downloaded), and static_archives.njt reads last_check "
        "unchanged at 2025-12-10T20:33:19+00:00, no error; this run vouches for its download; "
        "this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
        "production's generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )


def _witness_counts(**counts):
    """WitnessCounts by name: the committed capture's read (_OWN_CAPTURE) unless told
    otherwise."""
    return cm.njt_feed.WitnessCounts(**{**_OWN_CAPTURE, **counts})


# Production's counts past each witness's threshold: the trip-id stand-in's misses (86 of
# 90) and the stop stand-in's stop counts (85 trips; 556 of 919 pairs).
_PROD_MISS = {"missed": 86}
_PROD_STOP = {
    "absent_stop_trips": 85,
    "absent_stop_calls": 215,
    "measured_pairs": 919,
    "fast_pairs": 556,
}


def _witnessed(checked=86, mismatches=0, *, witness_error=None, **counts):
    """njt_feeds with `mismatches` of `checked` contradicting (none by default: the mismatch
    arm in step), carrying the seven witness counts, _OWN_CAPTURE's unless told otherwise,
    and the poll's witness_error."""
    return _njt_feeds(
        checked, mismatches, witness_error=witness_error, **_witness_counts(**counts).counts()
    )


# The mismatch arm's PASS on _witnessed's default production.
_IN_STEP = (
    "0 of 86 checked trips contradict the schedule's train number (87 joined, 0 with no "
    "identity, 0 repeated)"
)


@pytest.mark.parametrize(
    "production,own,detail",
    [
        pytest.param(
            _PROD_MISS,
            _witness_counts(),
            "the refresh did not take: production's schedule is not the one NJ Transit's "
            "trains run to, by the MISS witness (86 of 90 running trains carry a trip id "
            "production's schedule lacks and are not marked ADDED; 0 of 90 against the "
            "schedule this run downloaded), and static_archives.njt reads last_check unchanged "
            "at 2025-12-10T20:33:19+00:00, no error; this run vouches for its download; "
            "this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
            "production's generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
            id="miss",
        ),
        # Two misses are under the trigger of three (MISS_RUN_MIN).
        pytest.param(
            _PROD_MISS,
            _witness_counts(missed=2),
            "the refresh did not take: production's schedule is not the one NJ Transit's "
            "trains run to, by the MISS witness (86 of 90 running trains carry a trip id "
            "production's schedule lacks and are not marked ADDED; 2 of 90 against the "
            "schedule this run downloaded), and static_archives.njt reads last_check unchanged "
            "at 2025-12-10T20:33:19+00:00, no error; this run vouches for its download; "
            "this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
            "production's generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
            id="miss-two-is-under-the-trigger",
        ),
        pytest.param(
            _PROD_STOP,
            _witness_counts(),
            "the refresh did not take: production's schedule is not the one NJ Transit's "
            "trains run to, by the stop witness (85 trips call at a stop id production's "
            "schedule lacks, 556 of 919 measured pairs above 250 km/h; 0 trips and 8 of 1130 "
            "pairs against the schedule this run downloaded), and static_archives.njt reads "
            "last_check unchanged at 2025-12-10T20:33:19+00:00, no error; this run vouches for "
            "its download; this run's NJ Transit download completed at "
            "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
            "2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
            id="stop",
        ),
        # Under a quarter of 1,130 measured pairs, and no trip at an absent stop id: the
        # decode that would end a stop run in the app (njt_feed.stop_run).
        pytest.param(
            _PROD_STOP,
            _witness_counts(measured_pairs=40, fast_pairs=9),
            "the refresh did not take: production's schedule is not the one NJ Transit's "
            "trains run to, by the stop witness (85 trips call at a stop id production's "
            "schedule lacks, 556 of 919 measured pairs above 250 km/h; 0 trips and 9 of 40 "
            "pairs against the schedule this run downloaded), and static_archives.njt reads "
            "last_check unchanged at 2025-12-10T20:33:19+00:00, no error; this run vouches for "
            "its download; this run's NJ Transit download completed at "
            "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
            "2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
            id="stop-nine-of-forty-is-under-a-quarter",
        ),
    ],
)
def test_production_past_a_witness_beside_this_run_under_it_fails(production, own, detail):
    """Item 2's FAIL row: production past the code's threshold by one witness, this run's
    own read under the trigger over a decode that can judge, and a download the gate
    accepts. "The refresh did not take", naming the witness and both sides' counts and what
    the refresh last did, its opening ending with whether this run vouches for its download
    (ruling L, Claude's fifth pass on PR #165), then item 5's two instants."""
    line = _schedule_line(
        _fresh(86), own=own, njt_feeds=_witnessed(**production), static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (cm.FAIL, f"{_IN_STEP}; {detail}")


@pytest.mark.parametrize(
    "production,own,detail",
    [
        pytest.param(
            _PROD_MISS,
            _witness_counts(missed=3),
            "the MISS witness (86 of 90 running trains carry a trip id production's schedule "
            "lacks and are not marked ADDED; 3 of 90 against the schedule this run downloaded)",
            id="miss",
        ),
        pytest.param(
            _PROD_STOP,
            _witness_counts(absent_stop_trips=5, absent_stop_calls=9),
            "the stop witness (85 trips call at a stop id production's schedule lacks, 556 of "
            "919 measured pairs above 250 km/h; 5 trips and 8 of 1130 pairs against the "
            "schedule this run downloaded)",
            id="stop-absent-trips",
        ),
        pytest.param(
            _PROD_STOP,
            _witness_counts(measured_pairs=20, fast_pairs=5),
            "the stop witness (85 trips call at a stop id production's schedule lacks, 556 of "
            "919 measured pairs above 250 km/h; 0 trips and 5 of 20 pairs against the "
            "schedule this run downloaded)",
            id="stop-fast-pairs",
        ),
    ],
)
def test_both_sides_past_a_witness_is_nj_transit_at_odds_with_itself(production, own, detail):
    """This run's own read is past the trigger too, against the schedule it has just
    downloaded: a cold start would load a schedule the trains are not on either. WARN, with
    no instants, since nothing says which side moved."""
    line = _schedule_line(
        _fresh(86), own=own, njt_feeds=_witnessed(**production), static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        f"{_IN_STEP}; NJ Transit's realtime feed is at odds with its own schedule, so a "
        f"cold start would load a schedule the trains are not on either: {detail}",
    )


def test_a_refused_download_beside_a_witness_warns_in_the_mismatch_arms_words():
    """The app's gate refuses the publication this run downloaded: a cold start onto it
    would serve no NJ Transit, so the line WARNs and leaves the FAIL to njt-static."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        refused=True,
        njt_feeds=_witnessed(**_PROD_MISS),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        f"{_IN_STEP}; production's schedule is not the one NJ Transit's trains run to, by the "
        "MISS witness (86 of 90 running trains carry a trip id production's schedule lacks "
        "and are not marked ADDED; 0 of 90 against the schedule this run downloaded), and the "
        "app's gate refuses that publication (njt-static), so a cold start would serve no NJ "
        "Transit: wait for one it accepts",
    )


@pytest.mark.parametrize(
    "fresh,own,why",
    [
        # A fault in this run's own witness read: run_all hands None beside a decode.
        (_fresh(86), None, "its own witnesses read nothing"),
        # No decode at all (a run that may not mint, an archive that would not read).
        (None, None, "it made no decode against a schedule"),
        # A decode too thin to judge, whatever its witnesses read.
        (_fresh(4), _witness_counts(), "its own decode checked 4 of 7 joined"),
    ],
    ids=["own-read-none", "no-decode", "decode-cannot-judge"],
)
def test_a_witness_with_nothing_to_set_beside_it_warns_and_says_why(fresh, own, why):
    """Production past by both witnesses, and this run with nothing to set beside them: it
    cannot say which side moved, so it WARNs, names both, and says why it cannot."""
    line = _schedule_line(
        fresh,
        own=own,
        njt_feeds=_witnessed(**_PROD_MISS, **_PROD_STOP),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail.split("; ", 1)[1]) == (
        cm.WARN,
        "production past the code's threshold by the MISS witness (86 of 90 running trains "
        "carry a trip id production's schedule lacks and are not marked ADDED) and the stop "
        "witness (85 trips call at a stop id production's schedule lacks, 556 of 919 measured "
        f"pairs above 250 km/h); this run has nothing to set beside it ({why}), so it cannot "
        "say whether the refresh did not take or NJ Transit is at odds with itself",
    )


# The witness arm's clause where this run has nothing to set beside production's past
# witnesses, after "production past the code's threshold by" and before the reason.
_CANNOT_SAY_WHICH = (
    "so it cannot say whether the refresh did not take or NJ Transit is at odds with itself"
)


def test_a_decode_that_disagrees_with_its_own_schedule_warns_by_a_witness():
    """the second review round's F2, its first scenario: production in step by its numbers
    and past by the MISS witness, and this run's own decode 41 of 86 contradicting the
    schedule it has just downloaded (run 445's shape) with no miss of its own. The mismatch
    arm would set nothing beside production on that decode, and nor does the witness arm:
    NJ Transit at odds with itself, a WARN, never the FAIL that said the refresh did not take
    a download its own trains contradict."""
    line = _schedule_line(
        _fresh(86, 41),
        own=_witness_counts(),
        njt_feeds=_witnessed(**_PROD_MISS),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        f"{_IN_STEP}; NJ Transit's realtime feed disagrees with its own schedule by this run's "
        "decode (41 of 86 against the schedule this run downloaded), so a cold start would load "
        "one that disagrees too: production past the code's threshold by the MISS witness (86 "
        "of 90 running trains carry a trip id production's schedule lacks and are not marked "
        "ADDED; 0 of 90 against the schedule this run downloaded)",
    )


def test_both_arms_warn_on_a_decode_that_disagrees_and_neither_fails():
    """F2's second scenario: production behind by its numbers (37 of 37) and past by the MISS
    witness, and this run's decode disagreeing (41 of 51). The mismatch arm WARNs; the
    witness arm used to FAIL beside it, and worse-of-two printed the mismatch arm's WARN and
    the witness arm's "the refresh did not take" in one line. Now both WARN."""
    line = _schedule_line(
        _fresh(51, 41),
        own=_witness_counts(),
        njt_feeds=_witnessed(37, 37, **_PROD_MISS),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        "NJ Transit's realtime feed disagrees with its own schedule, so a cold start would load "
        "one that disagrees too: 37 of 37 checked trips contradict the schedule's train number "
        "(38 joined, 0 with no identity, 0 repeated); 41 of 51 against the schedule this run "
        "downloaded; NJ Transit's realtime feed disagrees with its own schedule by this run's "
        "decode (41 of 51 against the schedule this run downloaded), so a cold start would load "
        "one that disagrees too: production past the code's threshold by the MISS witness (86 "
        "of 90 running trains carry a trip id production's schedule lacks and are not marked "
        "ADDED; 0 of 90 against the schedule this run downloaded)",
    )
    _assert_instructs_nothing(line)


def test_a_decode_that_checked_too_little_of_what_it_joined_sets_nothing_beside_a_witness():
    """F2's third scenario: this run's decode joined 86 and could check 10. Five or more is
    enough to judge, and less than half of what joined is what the mismatch arm refuses to set
    beside production (mostly_checked): a publication that dropped its train numbers
    contradicts nothing whatever it says. Nothing to set beside it, a WARN."""
    line = _schedule_line(
        cm.njt_feed.IdentityReport(86, 10, []),
        own=_witness_counts(),
        njt_feeds=_witnessed(**_PROD_MISS),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        f"{_IN_STEP}; production past the code's threshold by the MISS witness (86 of 90 "
        "running trains carry a trip id production's schedule lacks and are not marked "
        "ADDED); this run has nothing to set beside it (its own decode checked 10 of 86 "
        f"joined), {_CANNOT_SAY_WHICH}",
    )
    _assert_instructs_nothing(line)


@pytest.mark.parametrize(
    "own,beside",
    [
        pytest.param(
            _witness_counts(measured_pairs=4, fast_pairs=4),
            "0 trips and 4 of 4 pairs",
            id="four-of-four-fast-under-the-floor",
        ),
        pytest.param(
            _witness_counts(measured_pairs=0, fast_pairs=0),
            "0 trips and 0 of 0 pairs",
            id="no-measured-pair",
        ),
        pytest.param(
            _witness_counts(
                absent_stop_trips=4, absent_stop_calls=4, measured_pairs=4, fast_pairs=4
            ),
            "4 trips and 4 of 4 pairs",
            id="four-trips-at-absent-stops",
        ),
        pytest.param(
            _witness_counts(measured_pairs=16, fast_pairs=4),
            "0 trips and 4 of 16 pairs",
            id="a-quarter-on-four-fast",
        ),
        pytest.param(
            _witness_counts(absent_stop_trips=1, absent_stop_calls=1),
            "1 trips and 8 of 1130 pairs",
            id="one-trip-at-an-absent-stop",
        ),
    ],
)
def test_a_stop_witness_this_run_cannot_say_of_sets_nothing_beside_production(own, beside):
    """the second review round's F3: since item 3 a stop read that is not past is not
    necessarily under. At or past a quarter on fewer than five fast pairs, no measured pair,
    and one to four trips at absent stop ids are reads that leave a stop run as they found it
    (njt_feed.stop_run), so the app could not end a run on them; read as under, they FAILed
    the line. Each is nothing to set beside production's stop witness, a WARN. The read that
    would end a run (no absent trip, 8 of 1,130 fast) still FAILs: the "stop" case of
    test_production_past_a_witness_beside_this_run_under_it_fails."""
    line = _schedule_line(
        _fresh(86), own=own, njt_feeds=_witnessed(**_PROD_STOP), static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        f"{_IN_STEP}; production past the code's threshold by the stop witness (85 trips call "
        "at a stop id production's schedule lacks, 556 of 919 measured pairs above 250 km/h; "
        f"{beside} against the schedule this run downloaded); this run has nothing to set "
        "beside it (its own stop witness cannot say: it would neither start a stop run in the "
        f"app nor end one), {_CANNOT_SAY_WHICH}",
    )


def test_a_stop_witness_that_cannot_say_leaves_a_miss_witness_under_its_fail():
    """Each witness on its own: the stop witness this run cannot say of (4 of 4 fast) says
    so, and the MISS witness this run is under FAILs beside it, this run vouching for its
    download."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(measured_pairs=4, fast_pairs=4),
        njt_feeds=_witnessed(**_PROD_MISS, **_PROD_STOP),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        f"{_IN_STEP}; production past the code's threshold by the stop witness (85 trips call "
        "at a stop id production's schedule lacks, 556 of 919 measured pairs above 250 km/h; 0 "
        "trips and 4 of 4 pairs against the schedule this run downloaded); this run has "
        "nothing to set beside it (its own stop witness cannot say: it would neither start a "
        f"stop run in the app nor end one), {_CANNOT_SAY_WHICH}; the refresh did not take: "
        "production's schedule is not the one NJ Transit's trains run to, by the MISS witness "
        "(86 of 90 running trains carry a trip id production's schedule lacks and are not "
        "marked ADDED; 0 of 90 against the schedule this run downloaded), and "
        "static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        "error; this run vouches for its download; this run's NJ Transit download "
        "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )


def test_ruling_l_a_production_that_checks_none_beside_three_missed_fails_unvouched():
    """Ruling I's second cost (Claude's fourth pass on PR #165), a cost no longer since
    ruling L (Claude's fifth pass on PR #165, item 2 (c)). Production missing 86 of 90
    running trains joins and checks none, so the worker, its live side unable to judge,
    holds nothing back and would promote this run's download, which misses 3. The line reads
    production at its strongest: the MISS witness past on both sides (WARN, at odds), and the
    stop witness past in production alone beside this run under it, which the interlock row
    turned into a WARN until ruling L and is now the FAIL it is, saying this run does not
    vouch for its download and why. Nothing is withheld, so it is no cost. Each witness is
    still judged by its own counts and both clauses print."""
    production = {**_witnessed(0, 0, **_PROD_MISS, **_PROD_STOP), "joined": 0}
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(missed=3),
        njt_feeds=production,
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "0 of 0 checked trips contradict the schedule's train number (0 joined, 0 with no "
        "identity, 0 repeated): too few to judge, beside 86 this run checked against the "
        "schedule it downloaded, so production's schedule may not have these trips; NJ "
        "Transit's realtime feed is at odds with its own schedule, so a cold start would load a "
        "schedule the trains are not on either: the MISS witness (86 of 90 running trains "
        "carry a trip id production's schedule lacks and are not marked ADDED; 3 of 90 against "
        "the schedule this run downloaded); the refresh did not take: production's schedule is "
        "not the one NJ Transit's trains run to, by the stop witness (85 trips call at a stop "
        "id production's schedule lacks, 556 of 919 measured pairs above 250 km/h; 0 trips and "
        "8 of 1130 pairs against the schedule this run downloaded), and static_archives.njt "
        "reads last_check unchanged at 2025-12-10T20:33:19+00:00, no error; this run does not "
        "vouch for its download: it lacks the trip ids of 3 running trains not marked ADDED, 3 "
        "or more; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
        "production's generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )
    _assert_instructs_nothing(line)
    # The worker, its live side the production that checks none, would promote it. Since
    # ruling N (Claude's sixth pass on PR #165) the rule takes each side's calls at absent
    # stop ids: production's 215 (_PROD_STOP) and this run's 0 (_OWN_CAPTURE).
    assert not cm.njt_feed.interlock_holds_back(
        live_checked=0,
        live_mismatches=0,
        live_missed=86,
        live_absent_calls=215,
        candidate_checked=86,
        candidate_mismatches=0,
        candidate_missed=3,
        candidate_absent_calls=0,
    )


def test_ruling_i_productions_unreadable_checked_withholds_nothing():
    """Ruling I retires the row for production's checked and number_mismatches not being two
    counts (and the test that pinned that row): the witness arm no longer reads them. The
    mismatch arm still says it cannot judge by them; the stop witness, past in production and
    under in this run, whose decode misses none, FAILs, this run vouching for its download,
    as it does beside a production that reads them."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds={**_ONE_STOP_SHORT, "checked": "86"},
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "njt_feeds' checked and number_mismatches are not two counts; the refresh did not "
        "take: production's schedule is not the one NJ Transit's trains run to, "
        f"{_BY_THE_STOP_WITNESS}, and static_archives.njt reads last_check unchanged at "
        "2025-12-10T20:33:19+00:00, no error; this run vouches for its download; this "
        "run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
        "generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )


def test_a_mismatch_arm_warn_beside_a_witness_fail_is_a_fail_with_both():
    """The worse of the two arms: production checks nothing beside this run's full feed (the
    mismatch arm's WARN), and the MISS witness FAILs."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_witnessed(0, **_PROD_MISS),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "0 of 0 checked trips contradict the schedule's train number (1 joined, 0 with no "
        "identity, 0 repeated): too few to judge, beside 86 this run checked against the "
        "schedule it downloaded, so production's schedule may not have these trips; the "
        "refresh did not take: production's schedule is not the one NJ Transit's trains run "
        "to, by the MISS witness (86 of 90 running trains carry a trip id production's "
        "schedule lacks and are not marked ADDED; 0 of 90 against the schedule this run "
        "downloaded), and static_archives.njt reads last_check unchanged at "
        "2025-12-10T20:33:19+00:00, no error; this run vouches for its download; this "
        "run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
        "generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )


def test_a_mismatch_arm_fail_beside_a_witness_warn_is_a_fail_with_both():
    """The other way about: the incident's mismatch FAIL, and the MISS witness past on both
    sides (WARN). The FAIL stands, and the witness arm's WARN is printed after it. This run
    misses three, so (rulings J and L) the FAIL says this run does not vouch for its download
    and why, as the witness arm's WARN beside it says NJ Transit is at odds with itself."""
    line = _schedule_line(
        _fresh(51),
        own=_witness_counts(missed=3),
        njt_feeds=_witnessed(37, 37, **_PROD_MISS),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "the refresh did not take: production's schedule is behind NJ Transit's publication, "
        "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        "error; this run does not vouch for its download: it lacks the trip ids of 3 running "
        "trains not marked ADDED, 3 or more (37 of 37 checked trips contradict "
        "the schedule's train number (38 joined, 0 with no identity, 0 repeated); 0 of 51 "
        "against the schedule this run downloaded); this run's NJ Transit download completed "
        "at 2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00; the download's content is not recorded and the "
        "generation's is not published; NJ Transit's realtime feed is at odds with its own "
        "schedule, so a cold start would load a schedule the trains are not on either: the MISS "
        "witness (86 of 90 running trains carry a trip id production's schedule lacks and are "
        "not marked ADDED; 3 of 90 against the schedule this run downloaded)",
    )


def _past_by_both(**changes):
    """_witnessed's njt_feeds past by both witnesses, with `changes` made to it; a value of
    "absent" deletes the key."""
    feeds = _witnessed(**_PROD_MISS, **_PROD_STOP)
    for key, value in changes.items():
        if value == "absent":
            del feeds[key]
        else:
            feeds[key] = value
    return feeds


@pytest.mark.parametrize(
    "njt_feeds",
    [
        # A release before Step 2: no witness count at all.
        _njt_feeds(86, 0),
        # One of the seven absent.
        _past_by_both(fast_pairs="absent"),
        # Null: a failed poll's, a witness that could not count, a report with no body.
        _past_by_both(**dict.fromkeys(cm.njt_feed.WITNESS_COUNT_KEYS)),
        _past_by_both(measured_pairs=None),
        # Not a count.
        _past_by_both(missed="86"),
        _past_by_both(running=-1),
        _past_by_both(absent_stop_calls=True),
        _past_by_both(missed=86.0),
        # Not a count, where the part-larger-than-whole guard below would pass it: -1 added
        # keeps added and missed within running, and True fast pairs within 919 measured. So
        # only the count test refuses these (the second review round's F11).
        _past_by_both(added=-1),
        _past_by_both(fast_pairs=True),
        # Counts no decode could make: a part larger than its whole.
        _past_by_both(running=89),
        _past_by_both(absent_stop_trips=91, absent_stop_calls=300, running=90),
        _past_by_both(absent_stop_calls=84),
        _past_by_both(fast_pairs=920),
    ],
    ids=[
        "release-before-step-2",
        "one-absent",
        "all-null",
        "one-null",
        "text",
        "negative",
        "bool",
        "float",
        "negative-within-the-guard",
        "bool-within-the-guard",
        "added-and-missed-past-running",
        "absent-trips-past-running",
        "absent-trips-past-calls",
        "fast-past-measured",
    ],
)
def test_production_witness_counts_it_cannot_read_say_nothing_more(njt_feeds):
    """Production's witness counts absent, null or unreadable say nothing more than the line
    said before the witness arm: its verdict and detail are exactly the mismatch arm's. Read,
    the same counts FAIL, which is what each case would hide."""
    readable = _schedule_line(
        _fresh(86), own=_witness_counts(), njt_feeds=_past_by_both(), static_archives=_refreshed()
    )
    assert readable.status == cm.FAIL
    line = _schedule_line(
        _fresh(86), own=_witness_counts(), njt_feeds=njt_feeds, static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (cm.PASS, _IN_STEP)


def test_a_witness_production_is_not_past_says_nothing():
    """The steady state: the committed capture's counts on both sides. Past neither
    threshold in production, so the line is the mismatch arm's PASS, word for word."""
    line = _schedule_line(
        _fresh(86), own=_witness_counts(), njt_feeds=_witnessed(), static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (cm.PASS, _IN_STEP)


@pytest.mark.parametrize(
    "counts",
    [
        pytest.param({"missed": 4}, id="four-misses-at-the-trigger-under-the-code"),
        pytest.param({"missed": 5}, id="five-of-ninety-under-the-codes-tenth"),
        pytest.param({"absent_stop_trips": 4, "absent_stop_calls": 4}, id="four-absent-trips"),
        pytest.param({"measured_pairs": 4, "fast_pairs": 4}, id="four-of-four-under-the-floor"),
        pytest.param({"measured_pairs": 16, "fast_pairs": 4}, id="a-quarter-on-four-pairs"),
    ],
)
def test_production_past_a_trigger_but_not_the_codes_threshold_says_nothing(counts):
    """Production is judged by the code's threshold, not the run's trigger (item 2:
    miss_meets_code, stop_past_threshold with Q8's floor): 4 misses of 90, or 5 (5.6%, under
    the code's tenth), and a stop witness short of 5 absent trips or of 5 fast pairs leave
    the line the mismatch arm's PASS, word for word, beside a run whose own read is clean.
    (Claude's mutation of the MISS arm to its trigger survived every test before this.)"""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_witnessed(**counts),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (cm.PASS, _IN_STEP)


def test_production_at_the_codes_tenth_and_at_the_floor_is_past():
    """The other side of each: 9 misses of 90 (10.0%) and 5 fast pairs of 20 (25%) are past
    the threshold, so beside a clean run each line FAILs, naming the witness."""
    miss = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_witnessed(missed=9),
        static_archives=_refreshed(),
    )
    assert miss.status == cm.FAIL
    assert "by the MISS witness (9 of 90 running trains" in miss.detail
    stop = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_witnessed(measured_pairs=20, fast_pairs=5),
        static_archives=_refreshed(),
    )
    assert stop.status == cm.FAIL
    assert (
        "by the stop witness (0 trips call at a stop id production's schedule lacks, 5 of 20"
        in stop.detail
    )


def test_production_not_configured_reads_no_witness_either():
    line = _schedule_line(
        None,
        own=_witness_counts(),
        njt_static="not-configured",
        njt_feeds=_witnessed(**_PROD_MISS),
    )
    assert (line.status, line.detail) == (
        cm.PASS,
        "njt_static is not-configured, so no trip joins a schedule",
    )


# What the mismatch arm's FAIL sets production beside, without its instants, which each case
# below prints after it.
_INCIDENT_FAIL = (
    "the refresh did not take: production's schedule is behind NJ Transit's publication, and "
    "static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no error; "
    "this run vouches for its download (37 of 37 checked trips contradict the "
    "schedule's train number (38 joined, 0 with no identity, 0 repeated); 0 of 51 against "
    "the schedule this run downloaded)"
)


@pytest.mark.parametrize(
    "fresh,njt_feeds,static_archives,detail",
    [
        pytest.param(
            _fresh(51),
            _njt_feeds(37, 37),
            _refreshed(),
            _INCIDENT_FAIL,
            id="mismatch-the-refresh-did-not-take",
        ),
        # A production that publishes a generation and no refresh fields keeps the old
        # opening, which instructs nothing (ruling L).
        pytest.param(
            _fresh(51),
            _njt_feeds(37, 37),
            {"njt": {"generation": {"promoted_at": _PROMOTED_AT}}},
            "production's schedule is behind NJ Transit's publication; this run vouches for its "
            "download (37 of 37 checked trips contradict the schedule's train number (38 joined, "
            "0 with no identity, 0 repeated); 0 of 51 against the schedule this run downloaded)",
            id="mismatch-old-opening",
        ),
        pytest.param(
            _fresh(86),
            _witnessed(**_PROD_MISS),
            _refreshed(),
            f"{_IN_STEP}; the refresh did not take: production's schedule is not the one NJ "
            "Transit's trains run to, by the MISS witness (86 of 90 running trains carry a "
            "trip id production's schedule lacks and are not marked ADDED; 0 of 90 against "
            "the schedule this run downloaded), and static_archives.njt reads last_check "
            "unchanged at 2025-12-10T20:33:19+00:00, no error; this run vouches for its "
            "download",
            id="witness-the-refresh-did-not-take",
        ),
        pytest.param(
            _fresh(86),
            _witnessed(**_PROD_MISS),
            {"njt": {"generation": {"promoted_at": _PROMOTED_AT}}},
            f"{_IN_STEP}; production's schedule is not the one NJ Transit's trains run to, by "
            "the MISS witness (86 of 90 running trains carry a trip id production's schedule "
            "lacks and are not marked ADDED; 0 of 90 against the schedule this run "
            "downloaded); this run vouches for its download",
            id="witness-old-opening",
        ),
    ],
)
def test_every_fail_prints_the_download_time_and_the_promotion(
    fresh, njt_feeds, static_archives, detail
):
    """Item 5: a promotion after the run's download is one the run did not see, which the
    README's runbook names among ruling L's considerations (Step 2's ruling 1), so every
    FAIL prints when this run's NJ Transit download completed and production's
    generation.promoted_at, UTC to the second; and since Claude's second pass on PR #165,
    item 2 (b), the two contents after them, last. Each arm, with the refresh's fields and
    without, ends its opening with whether this run vouches (ruling L)."""
    line = _schedule_line(
        fresh, own=_witness_counts(), njt_feeds=njt_feeds, static_archives=static_archives
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        detail + "; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
        "production's generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )


# What a FAIL says instead where production's counts are of another generation than the one
# it holds (the second review round's F8).
_ANOTHER_GENERATION = (
    "production's counts were decoded under another generation than the one it now holds, a "
    "swap since its last poll, so they describe a schedule it no longer holds: read again "
    "after the next poll"
)


def _decoded_under(feeds, digest):
    """njt_feeds with its `generation`, the digest its counts were decoded under, set to
    `digest`, or left out where `digest` is "absent"."""
    return feeds if digest == "absent" else {**feeds, "generation": digest}


def _holding(digest):
    """static_archives with the generation production holds of `digest` (its content), or
    with no content where `digest` is "absent"."""
    generation = {"promoted_at": _PROMOTED_AT}
    if digest != "absent":
        generation["content"] = digest
    return _njt_refresh(generation=generation)


def test_counts_of_another_generation_turn_the_mismatch_arms_fail_into_a_warn():
    """the second review round's F8: for about one poll after a swap njt_feeds carries the
    previous generation's counts beside the new one's promoted_at. The incident's counts, of
    generation 0f22be6c beside a production now holding 7d1e09a4: they describe a schedule it
    no longer holds, so the line WARNs."""
    line = _schedule_line(
        _fresh(51),
        njt_feeds=_decoded_under(_njt_feeds(37, 37), "0f22be6c"),
        static_archives=_holding("7d1e09a4"),
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        "production's last poll read its schedule as behind NJ Transit's publication (37 of 37 "
        "checked trips contradict the schedule's train number (38 joined, 0 with no identity, "
        "0 repeated); 0 of 51 against the schedule this run downloaded), but "
        + _ANOTHER_GENERATION,
    )


def test_counts_of_another_generation_turn_the_witness_arms_fail_into_a_warn():
    """F8 in the witness arm: production past by the MISS witness on counts of another
    generation, this run under it. A WARN."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_decoded_under(_witnessed(**_PROD_MISS), "0f22be6c"),
        static_archives=_holding("7d1e09a4"),
    )
    assert (line.status, line.detail) == (
        cm.WARN,
        f"{_IN_STEP}; production's last poll read its schedule as not the one NJ Transit's "
        "trains run to, by the MISS witness (86 of 90 running trains carry a trip id "
        "production's schedule lacks and are not marked ADDED; 0 of 90 against the schedule "
        f"this run downloaded), but {_ANOTHER_GENERATION}",
    )


# What a FAIL prints for the two contents where this run's is not handed and
# production's is _holding's eight hex digits, short of the sixteen a FAIL prints (Claude's
# second pass on PR #165, item 2 (b)).
_HELD_UNREADABLE = "; the download's content is not recorded and the generation's is unreadable"


@pytest.mark.parametrize(
    "decoded_under,holds,contents",
    [
        ("0f22be6c", "0f22be6c", _HELD_UNREADABLE),
        ("absent", "0f22be6c", _HELD_UNREADABLE),
        ("0f22be6c", "absent", _NO_CONTENTS),
        (None, "0f22be6c", _HELD_UNREADABLE),
        ("0f22be6c", None, _NO_CONTENTS),
        (7, "0f22be6c", _HELD_UNREADABLE),
    ],
    ids=["same", "no-decoded-under", "no-content", "null-decoded-under", "null-content", "number"],
)
def test_counts_of_the_held_generation_or_no_digest_to_compare_leave_each_fail(
    decoded_under, holds, contents
):
    """The same digest on both sides is the generation held; either one absent, null or not
    text (an older release, a failed poll) is nothing to compare. Each leaves both arms'
    FAILs word for word."""
    mismatch = _schedule_line(
        _fresh(51),
        njt_feeds=_decoded_under(_njt_feeds(37, 37), decoded_under),
        static_archives=_holding(holds),
    )
    assert (mismatch.status, mismatch.detail) == (
        cm.FAIL,
        f"{_INCIDENT_FAIL}; this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00" + contents,
    )
    witness = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_decoded_under(_witnessed(**_PROD_MISS), decoded_under),
        static_archives=_holding(holds),
    )
    assert (witness.status, witness.detail) == (
        cm.FAIL,
        f"{_IN_STEP}; the refresh did not take: production's schedule is not the one NJ "
        "Transit's trains run to, by the MISS witness (86 of 90 running trains carry a trip id "
        "production's schedule lacks and are not marked ADDED; 0 of 90 against the schedule "
        "this run downloaded), and static_archives.njt reads last_check unchanged at "
        "2025-12-10T20:33:19+00:00, no error; this run vouches for its download; this "
        "run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
        "generation was promoted at 2026-12-09T20:33:20+00:00" + contents,
    )


@pytest.mark.parametrize(
    "generation,downloaded_at,times",
    [
        (
            {"promoted_at": _PROMOTED_AT},
            _DOWNLOADED_AT,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
        ),
        # Production promoted after the download: printed as it reads, its fraction rounded
        # up, for the runbook's void clause to be read from, and the FAIL is the line's all
        # the same.
        (
            {"promoted_at": _DOWNLOADED_AT + 60.0},
            _DOWNLOADED_AT,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at 2026-12-10T02:39:31+00:00" + _NO_CONTENTS,
        ),
        # Not published: no generation, a null one, no promoted_at, a null promoted_at.
        (
            "absent",
            _DOWNLOADED_AT,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at not published" + _NO_CONTENTS,
        ),
        (
            None,
            _DOWNLOADED_AT,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at not published" + _NO_CONTENTS,
        ),
        # Its content is eight hex digits, short of the sixteen a FAIL prints: unreadable
        # (Claude's second pass on PR #165, item 2 (b)).
        (
            {"content": "0f22be6c"},
            _DOWNLOADED_AT,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at not published; the download's content is not recorded and the generation's is "
            "unreadable",
        ),
        (
            {"promoted_at": None},
            _DOWNLOADED_AT,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at not published" + _NO_CONTENTS,
        ),
        # Unreadable: no finite number, or one no calendar holds.
        *[
            (
                {"promoted_at": value},
                _DOWNLOADED_AT,
                "completed at 2026-12-10T02:38:30+00:00 and production's generation was "
                "promoted at unreadable" + _NO_CONTENTS,
            )
            for value in ("1796848399.5", True, float("nan"), 1e300, 10**400)
        ],
        # Each rounds toward showing a promotion after the download (the second review
        # round's F9): a promotion
        # 0.8 s after the download, in the same second, prints a second after it, and a
        # promotion on a whole second prints as it is, whether a float or an int.
        (
            {"promoted_at": 1796870310.9},
            1796870310.1,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at 2026-12-10T02:38:31+00:00" + _NO_CONTENTS,
        ),
        (
            {"promoted_at": 1796870310.0},
            1796870310.1,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at 2026-12-10T02:38:30+00:00" + _NO_CONTENTS,
        ),
        (
            {"promoted_at": 1796870310},
            1796870310.9,
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at 2026-12-10T02:38:30+00:00" + _NO_CONTENTS,
        ),
        # This run's own time, where its caller handed none or one that is no instant.
        (
            {"promoted_at": _PROMOTED_AT},
            None,
            "completed at not recorded and production's generation was promoted at "
            "2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
        ),
        (
            {"promoted_at": _PROMOTED_AT},
            float("inf"),
            "completed at not recorded and production's generation was promoted at "
            "2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
        ),
    ],
    ids=[
        "both",
        "promoted-after-the-download",
        "no-generation",
        "null-generation",
        "no-promoted_at",
        "null-promoted_at",
        "text",
        "bool",
        "nan",
        "1e300",
        "too-large-for-a-float",
        "a-promotion-in-the-downloads-second-rounds-up",
        "a-whole-second-float-is-unchanged",
        "a-whole-second-int-is-unchanged",
        "no-download-time",
        "infinite-download-time",
    ],
)
def test_the_two_instants_print_only_what_they_can_read(generation, downloaded_at, times):
    """Both values reach the job summary, so each prints as UTC to the second or as a fixed
    word: production's "not published" where it serves none and "unreadable" where it serves
    something that is no instant, this run's "not recorded"."""
    archives = _njt_refresh() if generation == "absent" else _njt_refresh(generation=generation)
    line = _schedule_line(
        _fresh(51),
        njt_feeds=_njt_feeds(37, 37),
        static_archives=archives,
        downloaded_at=downloaded_at,
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        f"{_INCIDENT_FAIL}; this run's NJ Transit download {times}",
    )


@pytest.mark.parametrize(
    "error,clause",
    [
        (
            "the witness could not count: ZeroDivisionError",
            "production's witnesses read nothing on its last decode (njt_feeds.witness_error: "
            "'the witness could not count: ZeroDivisionError'), so its MISS and stop runs are "
            "not moving",
        ),
        (
            "the witness could not withhold: TypeError",
            "production's witnesses counted its last decode and moved its MISS and stop runs, "
            "but could not withhold (njt_feeds.witness_error: 'the witness could not withhold: "
            "TypeError'), so the last-stop names the stop witness marks were not withheld and "
            "a refuted or unjoined train may still carry the held table's name",
        ),
        # Told apart by the app's opening words even where the rest is not quoted.
        (
            "the witness could not withhold: [x](y)",
            "production's witnesses counted its last decode and moved its MISS and stop runs, "
            "but could not withhold (njt_feeds.witness_error: an error this monitor does not "
            "quote), so the last-stop names the stop witness marks were not withheld and a "
            "refuted or unjoined train may still carry the held table's name",
        ),
        # Words this monitor does not know keep the counting clause.
        (
            "the witness fell over",
            "production's witnesses read nothing on its last decode (njt_feeds.witness_error: "
            "'the witness fell over'), so its MISS and stop runs are not moving",
        ),
    ],
    ids=["could-not-count", "could-not-withhold", "withhold-unquoted", "unknown"],
)
def test_the_two_witness_faults_read_differently(error, clause):
    """Item 8: "could not count" keeps its clause, since nothing was counted and the runs
    did not move; "could not withhold" says the counts were read and the runs moved, and
    the names were not withheld. Each turns an in-step PASS into a WARN. The app publishes
    the counts with the second fault and nulls with the first, as here."""
    counts = (
        _witnessed(witness_error=error)
        if "withhold" in error
        else _njt_feeds(86, 0, witness_error=error, **dict.fromkeys(cm.njt_feed.WITNESS_COUNT_KEYS))
    )
    line = _schedule_line(
        _fresh(86), own=_witness_counts(), njt_feeds=counts, static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (cm.WARN, f"{_IN_STEP}; {clause}")


def test_a_withhold_fault_publishes_the_counts_and_the_witness_arm_reads_them():
    """With a withhold fault production's counts ARE published, so the witness arm judges
    them: production past by the MISS witness, this run under, FAILs, and the fault's clause
    follows the FAIL."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_witnessed(
            **_PROD_MISS, witness_error="the witness could not withhold: TypeError"
        ),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        f"{_IN_STEP}; the refresh did not take: production's schedule is not the one NJ "
        "Transit's trains run to, by the MISS witness (86 of 90 running trains carry a trip "
        "id production's schedule lacks and are not marked ADDED; 0 of 90 against the "
        "schedule this run downloaded), and static_archives.njt reads last_check unchanged at "
        "2025-12-10T20:33:19+00:00, no error; this run vouches for its download; this "
        "run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
        "generation was promoted at 2026-12-09T20:33:20+00:00; the download's content is not "
        "recorded and the generation's is not published; production's witnesses counted "
        "its last decode and moved its MISS and stop runs, but could not withhold "
        "(njt_feeds.witness_error: 'the witness could not withhold: TypeError'), so the "
        "last-stop names the stop witness marks were not withheld and a refuted or unjoined "
        "train may still carry the held table's name",
    )


@pytest.mark.parametrize(
    "case,status,detail,realtime",
    [
        (
            "under",
            "FAIL",
            "0 of 37 checked trips contradict the schedule's train number (38 joined, 0 with no "
            "identity, 0 repeated); the refresh did not take: production's schedule is not the "
            "one NJ Transit's trains run to, by the MISS witness (86 of 90 running trains carry "
            "a trip id production's schedule lacks and are not marked ADDED; 0 of 30 against "
            "the schedule this run downloaded), and static_archives.njt reads last_check "
            "unchanged at 2025-12-10T20:33:19+00:00, no error; this run does not vouch for its "
            "download: it leaves 30 calls at a stop id its schedule lacks, and its own stop "
            "witness is past its threshold (30 trips at a stop id its schedule lacks, 0 of 0 "
            "pairs above 250 km/h); this run's NJ Transit download completed at "
            "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
            "2026-12-09T20:33:20+00:00; the download's content is 0d040b102cae8221 and the "
            "generation's is not published",
            ("PASS", "30 trip updates, both feeds decodable (in service)"),
        ),
        # A fault in this run's own witness read: nothing to set beside it, no crash, and
        # the fault's type said on both lines (the second review round's F12).
        (
            "fault",
            "WARN",
            "0 of 37 checked trips contradict the schedule's train number (38 joined, 0 with no "
            "identity, 0 repeated); production past the code's threshold by the MISS witness "
            "(86 of 90 running trains carry a trip id production's schedule lacks and are not "
            "marked ADDED); this run has nothing to set beside it (its own witnesses could not "
            "read the feed (TypeError)), so it cannot say whether the refresh did not take or "
            "NJ Transit is at odds with itself",
            (
                "WARN",
                "this run's own witness read failed (TypeError), so production:njt-schedule has "
                "nothing to set beside production's witnesses",
            ),
        ),
    ],
)
def test_run_all_hands_its_own_witness_read_and_download_time_to_the_schedule_check(
    case, status, detail, realtime, monkeypatch
):
    """THE HAND-OFF, which run_all alone expresses (as
    test_run_all_hands_the_subway_upstream_read_to_the_board_check pins the subway's). The
    witnesses read the one trip-update body the run decodes anyway, against the schedule it
    downloaded, and the injected clock is read once, when that download completes; both
    reach production:njt-schedule, so its FAIL sets this run's 0 of 30 beside production's
    86 of 90 and prints the instant. The witnesses' stop counts are handed too: the thirty
    trains of the synthetic feed call at stop ids the synthetic archive's served table
    lacks, 30 calls, so by the interlock's stop arm (ruling N, Claude's sixth pass on PR
    #165) the FAIL's opening ends with this run not vouching, and since its own stop witness
    is past its threshold too, by the monitor's own addition, both reasons print.

    WHEN, NOT ONLY ONCE (the second review round's F10): the clock is read after the
    archive's response is in hand and before the app's gate is asked of its bytes, so the
    instant printed is the download's and not the gate's. The second "gate" is the
    decorative gate's, over shapes.txt.

    A witness read that raises costs the run nothing but that comparison, and says so: its
    type, never its text, on njt-realtime and in production:njt-schedule's reason (F12)."""
    production = _healthy_prod(njt_feeds=_witnessed(37, **_PROD_MISS), static_archives=_refreshed())
    if case == "fault":

        def raises(*_args):
            raise TypeError("a witness that cannot count, whose text is never printed")

        monkeypatch.setattr(cm.njt_feed, "read_witnesses", raises)
    by_name, events = _run_all_logged(
        monkeypatch,
        archive=_njt_zip(**{"trips.txt": _NJT_THIRTY_TRIPS}),
        body=_njt_tu(header_ts=NJT_RT_NOW),
        production=production,
    )
    line = by_name["production:njt-schedule"]
    assert (line.status, line.detail) == (getattr(cm, status), detail)
    assert events == ["archive", "clock", "gate", "gate"]
    njt_realtime = by_name["njt-realtime"]
    assert (njt_realtime.status, njt_realtime.detail) == (getattr(cm, realtime[0]), realtime[1])


def _with_event_trains(raw, stop_id, count):
    """`raw` with `count` more trip updates, each an ADDED train calling at `stop_id` alone,
    as NJ Transit runs extra trains to an event station."""
    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    at = int(_NJT_CAPTURE_NOW)
    for i in range(count):
        entity = feed.entity.add()
        entity.id = f"EV{i}"
        tu = entity.trip_update
        tu.trip.trip_id = f"EV{i}"
        tu.trip.schedule_relationship = pb.TripDescriptor.ADDED
        stu = tu.stop_time_update.add()
        stu.stop_id = stop_id
        stu.arrival.time = at + 600 + 60 * i
        stu.departure.time = at + 630 + 60 * i
    return feed.SerializeToString()


# A row the publication lists and schedules no trip to, as the 2026-09-01 publication listed
# Meadowlands (81) beside its event trains (njt_static.served_stops).
_MEADOWLANDS = "81,ME,MEADOWLANDS RAIL STATION,MEADOWLANDS,40.813641,-74.074186,,,,,,\n"


def test_a_stop_listed_and_called_at_by_no_scheduled_trip_is_absent_on_both_sides(monkeypatch):
    """THE SECOND REVIEW ROUND'S F1, its reproduction, through run_all. Production and this run
    hold the SAME publication: the committed njt_gtfs plus Meadowlands, which no scheduled
    trip calls at, so the generation production holds serves no station there. The feed is
    the committed capture plus six ADDED trains calling at it. Production's witnesses read
    the generation's served stops, and count six trips at a stop id its schedule lacks: past
    the stop witness's threshold. This run's used to read the parse's every row, counted none,
    and FAILed, saying the refresh did not take the publication production already held; it
    reads the served stops now, counts the same six, and the line is NJ Transit at odds with
    itself."""
    import njt_generations

    archive = _committed_archive(_MEADOWLANDS)
    held = njt_generations.from_parse(cm.njt_static._parse_zip(io.BytesIO(archive)))
    assert "81" in cm.njt_static._parse_zip(io.BytesIO(archive))["stops"]
    assert "81" not in held.stops
    body = _with_event_trains((FIX / "njt_tu.pb").read_bytes(), "81", 6)
    report, counts = _read_under(held, body)
    assert counts.counts() == {
        "running": 96,
        "added": 10,
        "missed": 0,
        "absent_stop_trips": 6,
        "absent_stop_calls": 6,
        "measured_pairs": 1130,
        "fast_pairs": 8,
    }
    by_name, _ = _run_all_logged(
        monkeypatch,
        archive=archive,
        body=body,
        production=_healthy_prod(njt_feeds=_served(report, counts), static_archives=_refreshed()),
        now=_NJT_CAPTURE_NOW,
    )
    assert by_name["njt-static"].status == cm.PASS
    line = by_name["production:njt-schedule"]
    assert (line.status, line.detail) == (
        cm.WARN,
        "0 of 86 checked trips contradict the schedule's train number (86 joined, 0 with no "
        "identity, 0 repeated); NJ Transit's realtime feed is at odds with its own schedule, "
        "so a cold start would load a schedule the trains are not on either: the stop witness (6 "
        "trips call at a stop id production's schedule lacks, 8 of 1130 measured pairs above "
        "250 km/h; 6 trips and 8 of 1130 pairs against the schedule this run downloaded)",
    )


def test_run_all_hands_a_witness_read_that_is_past_to_the_schedule_check(njt_held, monkeypatch):
    """THE SECOND REVIEW ROUND'S F4: an own read that is past, through the real hand-off
    (_njt_realtime to run_all to the line), where every other at-odds case injects `own`.
    This run downloads the committed njt_gtfs and decodes the stop stand-in,
    njt_tu_stops_renumbered_trips_kept.pb, against it, as production does under the same
    table: both read 85 trips at stop ids the table lacks, so NJ Transit is at odds with
    itself and the line WARNs."""
    raw = (FIX / "njt_tu_stops_renumbered_trips_kept.pb").read_bytes()
    report, counts = _read_under(njt_held, raw)
    by_name, _ = _run_all_logged(
        monkeypatch,
        archive=_committed_archive(),
        body=raw,
        production=_healthy_prod(njt_feeds=_served(report, counts), static_archives=_refreshed()),
        now=_NJT_CAPTURE_NOW,
    )
    line = by_name["production:njt-schedule"]
    assert (line.status, line.detail) == (
        cm.WARN,
        "0 of 86 checked trips contradict the schedule's train number (86 joined, 0 with no "
        "identity, 0 repeated); NJ Transit's realtime feed is at odds with its own schedule, "
        "so a cold start would load a schedule the trains are not on either: the stop witness (85 "
        "trips call at a stop id production's schedule lacks, 556 of 919 measured pairs above "
        "250 km/h; 85 trips and 556 of 919 pairs against the schedule this run downloaded)",
    )


def test_main_hands_the_run_the_wall_clock(monkeypatch):
    """main() is where the real clock is wired, as it wires the real fetcher: the run reads
    time.time when its NJ Transit download completes."""
    handed = {}

    def run(fetch, sleep, now, env, *, clock=None):
        handed["clock"] = clock
        return [], None

    monkeypatch.setattr(cm, "_run_all", run)
    monkeypatch.delenv(cm.PUSH_FILE_VAR, raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert cm.main() == 0
    assert handed["clock"] is cm.time.time


# ---------------------------------------------------------------------------
# production:njt-schedule's FAIL beside the interlock and one publication (Claude's second
# pass on PR #165, items 1, 2 and 4; ruling L in the fifth)
# ---------------------------------------------------------------------------

# Production one stop id short of the committed schedule: the committed capture read under
# njt_gtfs's generation with Penn Station New York (109) out of its served table, as Claude
# reproduced item 1. Every train joins and checks, none misses, and 42 call at the absent id.
_ONE_STOP_SHORT = {
    "total": 1,
    "ok": 1,
    "failed": [],
    "joined": 86,
    "checked": 86,
    "number_mismatches": 0,
    "no_identity": 0,
    "repeated_identity": 0,
    "running": 90,
    "added": 4,
    "missed": 0,
    "absent_stop_trips": 42,
    "absent_stop_calls": 42,
    "measured_pairs": 1090,
    "fast_pairs": 8,
    "witness_error": None,
}

# The mismatch arm's PASS on that production, which every line below opens with.
_ONE_STOP_SHORT_IN_STEP = (
    "0 of 86 checked trips contradict the schedule's train number (86 joined, 0 with no "
    "identity, 0 repeated)"
)

# The stop witness on that production beside this run's read of a download that serves 109.
_BY_THE_STOP_WITNESS = (
    "by the stop witness (42 trips call at a stop id production's schedule lacks, 8 of 1090 "
    "measured pairs above 250 km/h; 0 trips and 8 of 1130 pairs against the schedule this run "
    "downloaded)"
)


def _scheduled_trip_ids(raw, trips):
    """The trip ids of `raw`'s running trains marked SCHEDULED that `trips` holds, in feed
    order, each once: the trains whose trip id a publication can lose."""
    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    ids = []
    for entity in feed.entity:
        trip = entity.trip_update.trip
        if (
            entity.HasField("trip_update")
            and trip.schedule_relationship == pb.TripDescriptor.SCHEDULED
            and trip.trip_id in trips
            and trip.trip_id not in ids
        ):
            ids.append(trip.trip_id)
    return ids


def _without_trip_ids(trip_ids):
    """The committed njt_gtfs as the archive this run downloads, lacking each of `trip_ids`:
    each renamed in trips.txt and stop_times.txt (the first column of both), so the train is
    still scheduled under another id and still calls where it called, and only the feed's
    trip id is gone, as a publication that renumbers its trips loses it.

    RENAMED, NOT DELETED. Deleting the 81 trains' rows also takes the 20 stations only they
    call at out of the served table (164 to 144), and this run's own stop witness then reads
    15 trips at absent stop ids against its own download: NJ Transit at odds with itself, a
    WARN before the interlock is asked. Renamed, the download differs from the committed
    schedule by trip ids alone, which is the question item 1 puts."""
    gone = frozenset(trip_ids)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for path in sorted((FIX / "njt_gtfs").iterdir()):
            if path.suffix == ".txt":
                text = path.read_text(encoding="utf-8")
                if path.name in ("trips.txt", "stop_times.txt"):
                    text = "".join(
                        f"renumbered-{row}" if row.split(",", 1)[0] in gone else row
                        for row in text.splitlines(keepends=True)
                    )
                zf.writestr(path.name, text)
    return buffer.getvalue()


# The two clauses every FAIL of production:njt-schedule ends its opening with (ruling L,
# Claude's fifth pass on PR #165, item 2 (a)), as literals: the line's own constants are not
# read here, so a change to either wording fails a test.
_VOUCHES = "this run vouches for its download"


def _does_not_vouch(missed):
    """The clause for a download this run's own read misses `missed` running trains of, three
    or more, not marked ADDED (rulings I and J)."""
    return (
        f"this run does not vouch for its download: it lacks the trip ids of {missed} running "
        "trains not marked ADDED, 3 or more"
    )


def _witness_fail(vouch=_VOUCHES, content="not recorded", by=_BY_THE_STOP_WITNESS):
    """The witness arm's FAIL clause on _ONE_STOP_SHORT, `by` the witness production is past,
    beside a download of `content`, its opening ending with `vouch`. Since ruling L it is the
    clause whether or not this run vouches: the interlock is no row of the arm."""
    return (
        f"the refresh did not take: production's schedule is not the one NJ Transit's trains "
        f"run to, {by}, and static_archives.njt reads last_check unchanged at "
        f"2025-12-10T20:33:19+00:00, no error; {vouch}; this run's NJ Transit download "
        "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        f"2026-12-09T20:33:20+00:00; the download's content is {content} and the generation's "
        "is not published"
    )


def _fails_by_the_stop_witness(vouch=_VOUCHES, content="not recorded"):
    """The line on _ONE_STOP_SHORT: the mismatch arm's PASS, then the witness arm's FAIL."""
    return f"{_ONE_STOP_SHORT_IN_STEP}; {_witness_fail(vouch, content)}"


# The witness arm's vouching FAIL on _ONE_STOP_SHORT as _schedule_line reads it, which hands
# the line no content of this run's download, so the download's content prints "not recorded".
_VOUCHED_WITH_NO_CONTENT = _fails_by_the_stop_witness()


@pytest.mark.parametrize(
    "lost,holds,detail",
    [
        pytest.param(0, False, _fails_by_the_stop_witness(content="04e33689746a6607"), id="0"),
        pytest.param(1, False, _fails_by_the_stop_witness(content="1586a03c8d7e6757"), id="1"),
        pytest.param(2, False, _fails_by_the_stop_witness(content="d0b7fc5680ce053f"), id="2"),
        pytest.param(
            3, True, _fails_by_the_stop_witness(_does_not_vouch(3), "e79b1d3deeb78b1a"), id="3"
        ),
        pytest.param(
            81, True, _fails_by_the_stop_witness(_does_not_vouch(81), "52c5d2b2a0d3cd2d"), id="81"
        ),
    ],
)
def test_the_vouch_never_contradicts_the_interlock(njt_held, monkeypatch, lost, holds, detail):
    """Claude's second pass on PR #165, item 1, its reproduction through the real decode, the
    real witnesses, the real interlock and the real line. Production holds the committed
    schedule one stop id short (109 out of its served table) and reads the committed capture:
    86 joined, 86 checked, 0 mismatches, 0 missed, 42 trips at the absent id, past the stop
    witness's threshold. This run downloads the committed schedule, 109 restored, lacking the
    first 0, 1, 2, 3 or 81 of the feed's scheduled trip ids, and decodes the same capture.

    The worker, asked of the same two decodes (holds_candidate_back), promotes, promotes,
    promotes, holds back, holds back. Before item 1 the line read FAIL five times and called
    all five downloads good; item 1 then made the last two a WARN, which left production past
    the stop witness with no line failing (the fifth review round's F3). Since ruling L
    (Claude's fifth pass on PR #165) all five are the FAIL they are, the refresh not having
    taken, and the clause each opening ends with agrees with the worker: this run vouches for
    the three it would promote and does not vouch for the two it holds back, giving this
    run's missed alone (3, 81: at three, Q9's trigger, the interlock holds)."""
    import dataclasses

    raw = (FIX / "njt_tu.pb").read_bytes()
    one_short = dataclasses.replace(
        njt_held, stops={stop: row for stop, row in njt_held.stops.items() if stop != "109"}
    )
    live, live_counts = _read_under(one_short, raw)
    assert _served(live, live_counts) == _ONE_STOP_SHORT
    trip_ids = _scheduled_trip_ids(raw, njt_held.trips)
    assert (len(trip_ids), trip_ids[:3]) == (86, ["2131408", "2131723", "2131411"])

    # The line's own decode and witnesses as the hand-off delivers them, caught on their way
    # in, so the worker's rule below is asked of the very decode the line judged.
    handed = {}
    real = cm._check_production_njt_schedule

    def caught(data, fresh, refused=False, **kwargs):
        handed.update(fresh=fresh, own=kwargs["own"])
        return real(data, fresh, refused, **kwargs)

    monkeypatch.setattr(cm, "_check_production_njt_schedule", caught)
    by_name, _ = _run_all_logged(
        monkeypatch,
        archive=_without_trip_ids(trip_ids[:lost]),
        body=raw,
        production=_healthy_prod(njt_feeds=_ONE_STOP_SHORT, static_archives=_refreshed()),
        now=_NJT_CAPTURE_NOW,
    )
    fresh, own = handed["fresh"], handed["own"]
    assert (fresh.joined, fresh.checked, fresh.counts()["number_mismatches"]) == (
        86 - lost,
        86 - lost,
        0,
    )
    assert own.counts() == {**_OWN_CAPTURE, "missed": lost}
    assert cm.njt_feed.holds_candidate_back(live, fresh, live_counts, own) is holds
    line = by_name["production:njt-schedule"]
    assert (line.status, line.detail) == (cm.FAIL, detail)
    _assert_instructs_nothing(line)


def test_the_interlock_is_asked_of_this_runs_decode_at_its_best_as_the_live_side():
    """The live side is this run's own decode at its best, its checked with no mismatch, no
    miss and no call at an absent stop id, and the candidate this run's decode as it is
    (Claude's fourth pass on PR #165, ruling I, completing ruling E; ruling N). So
    production missing three beside this run's none holds nothing back (the worker would
    promote this download) and this run vouches for it; this run missing three beside
    production's none is the hold, and the FAIL's clause says this run does not vouch,
    giving this run's count alone."""
    production = {**_ONE_STOP_SHORT, "missed": 3}
    line = _schedule_line(
        _fresh(86), own=_witness_counts(), njt_feeds=production, static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (cm.FAIL, _VOUCHED_WITH_NO_CONTENT)
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(missed=3),
        njt_feeds=_ONE_STOP_SHORT,
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (cm.FAIL, _fails_by_the_stop_witness(_does_not_vouch(3)))
    _assert_instructs_nothing(line)


@pytest.mark.parametrize(
    "production_missed,own_missed",
    [
        pytest.param(6, 14, id="6-and-14"),
        pytest.param(0, 8, id="0-and-8"),
        pytest.param(6, 8, id="6-and-8"),
    ],
)
def test_ruling_e_asks_the_interlock_at_its_strictest(production_missed, own_missed):
    """Ruling E (Claude's third pass on PR #165, item 2) on the third review round's F2, the
    outside review's three rows. Production's last poll carried six trains missing from both
    schedules that this run's later body no longer carries, and this run's download lacks
    eight running trip ids. The worker, reading either one body, sets 6 beside 14 or 0
    beside 8 (the first two rows) and holds the download back. The line once asked the rule
    of production's 6 beside this run's 8 (the third row), a difference of 2, and called the
    download good. Production's missed is of another body, and on this run's own body the
    most the worker could set against the download's misses is nothing, so the rule is asked
    with production missing none: all three rows say this run does not vouch, in this run's
    count alone, and since ruling L each is the FAIL it is."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(missed=own_missed),
        njt_feeds={**_ONE_STOP_SHORT, "missed": production_missed},
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        _fails_by_the_stop_witness(_does_not_vouch(own_missed)),
    )
    # The worker on either one body holds the download back, which the clause agrees with,
    # by the misses alone: since ruling N the stop arm sets production's 42 calls at Penn's
    # absent 109 (_ONE_STOP_SHORT) beside this download's 0, which holds nothing back.
    for live_missed, candidate_missed in ((0, 8), (6, 14)):
        assert cm.njt_feed.interlock_holds_back(
            live_checked=86,
            live_mismatches=0,
            live_missed=live_missed,
            live_absent_calls=42,
            candidate_checked=86,
            candidate_mismatches=0,
            candidate_missed=candidate_missed,
            candidate_absent_calls=0,
        )


@pytest.mark.parametrize("production_missed", [0, 6])
@pytest.mark.parametrize("own_missed", [1, 2])
def test_ruling_e_leaves_one_or_two_lost_vouched_for(production_missed, own_missed):
    """Ruling B stands beside ruling E: a download that loses one or two running trip ids on
    a clean decode is under the interlock's three even with production missing none, so
    the witness arm's FAIL says this run vouches for its download, whatever production
    missed."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(missed=own_missed),
        njt_feeds={**_ONE_STOP_SHORT, "missed": production_missed},
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (cm.FAIL, _VOUCHED_WITH_NO_CONTENT)


@pytest.mark.parametrize(
    "production,mismatch_arm",
    [
        pytest.param(
            {**_ONE_STOP_SHORT, "joined": 4, "checked": 4},
            "0 of 4 checked trips contradict the schedule's train number (4 joined, 0 with no "
            "identity, 0 repeated): too few to judge, beside 86 this run checked against the "
            "schedule it downloaded, so production's schedule may not have these trips; ",
            id="production-cannot-judge",
        ),
        # Ruling J: the mismatch arm's FAIL stands, production being behind, and says this
        # run does not vouch, since it misses three; by the same function as the witness arm.
        pytest.param(
            {**_ONE_STOP_SHORT, "number_mismatches": 30},
            "the refresh did not take: production's schedule is behind NJ Transit's "
            "publication, and static_archives.njt reads last_check unchanged at "
            "2025-12-10T20:33:19+00:00, no error; this run does not vouch for its download: it "
            "lacks the trip ids of 3 running trains not marked ADDED, 3 or more (30 of 86 "
            "checked trips contradict the schedule's train number (86 joined, 0 with no "
            "identity, 0 repeated); 0 of 86 against the schedule this run downloaded); this "
            "run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
            "generation was promoted at 2026-12-09T20:33:20+00:00; the download's content is "
            "not recorded and the generation's is not published; ",
            id="production-behind",
        ),
    ],
)
def test_ruling_i_reads_neither_productions_checked_nor_its_mismatches(production, mismatch_arm):
    """Claude's fourth pass on PR #165, ruling I, on the fourth review round's F5. Ruling E
    read only production's checked and number_mismatches, and beside this run missing 3 a
    production that cannot judge (4 checked) or is behind (30 of 86) was a live side the
    rule holds nothing back from, so the stop witness called the download good. Ruling I
    reads neither: production's side is read at its strongest throughout, so beside this
    run's 3 the witness arm's FAIL says this run does not vouch whatever production's
    counts read. Since ruling L that FAIL stands on either production, after the mismatch
    arm's WARN or its own FAIL, which says the same of this run's download."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(missed=3),
        njt_feeds=production,
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        mismatch_arm + _witness_fail(_does_not_vouch(3)),
    )
    assert _VOUCHES not in line.detail


def test_ruling_l_the_fourth_outside_reviews_first_case_fails_without_vouching():
    """The fourth outside review's first case, read as ruling L has it (Claude's fifth pass
    on PR #165, item 2 (c)): eight scheduled trains in each sample. Production's last poll
    checked 4 of them, joined 4 and missed the other 4 (under the MISS code's five), and its
    stop witness is past (5 trips at absent stop ids). This run's decode joined 5, checked 5,
    contradicted none and missed 3, its stop witness under. Asked of production's 4 checked
    the rule held nothing back from a live side that cannot judge, and the stop witness
    called a download missing three good; asked beside production at its strongest (this
    run's 5 checked, no mismatch, no miss) it holds the download back. Ruling I made that a
    WARN, so the code was named and no line failed (the fifth review round's F3); now the
    witness arm does as the mismatch arm does: a FAIL that does not vouch."""
    production = _njt_feeds(
        4,
        0,
        joined=4,
        running=8,
        added=0,
        missed=4,
        absent_stop_trips=5,
        absent_stop_calls=5,
        measured_pairs=10,
        fast_pairs=0,
        witness_error=None,
    )
    own = _witness_counts(
        running=8,
        added=0,
        missed=3,
        absent_stop_trips=0,
        absent_stop_calls=0,
        measured_pairs=10,
        fast_pairs=0,
    )
    line = _schedule_line(
        cm.njt_feed.IdentityReport(5, 5, []),
        own=own,
        njt_feeds=production,
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "0 of 4 checked trips contradict the schedule's train number (4 joined, 0 with no "
        "identity, 0 repeated): too few to judge; the refresh did not take: production's "
        "schedule is not the one NJ Transit's trains run to, by the stop witness (5 trips call "
        "at a stop id production's schedule lacks, 0 of 10 measured pairs above 250 km/h; 0 "
        "trips and 0 of 10 pairs against the schedule this run downloaded), and "
        "static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        "error; this run does not vouch for its download: it lacks the trip ids of 3 running "
        "trains not marked ADDED, 3 or more; this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )
    _assert_instructs_nothing(line)
    # What ruling E asked, production's 4 checked as the live side: no hold, so the line
    # called the download good. Each side's calls at absent stop ids since ruling N:
    # production's 5 and this run's 0.
    assert not cm.njt_feed.interlock_holds_back(
        live_checked=4,
        live_mismatches=0,
        live_missed=0,
        live_absent_calls=5,
        candidate_checked=5,
        candidate_mismatches=0,
        candidate_missed=3,
        candidate_absent_calls=0,
    )


def test_ruling_l_four_beside_four_fails_without_vouching():
    """Ruling E's cost (Claude's third pass on PR #165), a cost no longer since ruling L: the
    same four trains missing from both schedules, running in both bodies, so production's
    last decode misses 4 and this run's misses 4. The worker, reading one body, sets 4
    beside 4 and promotes; the line, asking the rule with production missing none, says this
    run does not vouch for its download. Until ruling L that was a WARN, withholding the
    FAIL while those trains ran; now it is the FAIL, the refresh not having taken, and only
    its clause says this run cannot vouch, so nothing is withheld."""
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(missed=4),
        njt_feeds={**_ONE_STOP_SHORT, "missed": 4},
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (cm.FAIL, _fails_by_the_stop_witness(_does_not_vouch(4)))
    # Each side's calls at absent stop ids since ruling N: production's 42 at Penn's absent
    # 109 (_ONE_STOP_SHORT) and this run's 0.
    assert not cm.njt_feed.interlock_holds_back(
        live_checked=86,
        live_mismatches=0,
        live_missed=4,
        live_absent_calls=42,
        candidate_checked=86,
        candidate_mismatches=0,
        candidate_missed=4,
        candidate_absent_calls=0,
    )


# ---------------------------------------------------------------------------
# production:njt-schedule's mismatch arm vouches only for a download this run's own read
# vouches for (Claude's fourth pass on PR #165, ruling J; ruling L in the fifth)
# ---------------------------------------------------------------------------

# The review's second case: production's last poll read 5 of 10 checked trips contradicting
# its schedule, behind by the app's own threshold (five, and a quarter). It publishes no
# witness counts, so the line is the mismatch arm's alone.
_FIVE_OF_TEN = _njt_feeds(10, 5, joined=10)


def _decode_of_five(missed):
    """This run's own witness read beside a decode that joined and checked 5 and contradicted
    none, `missed` more running trains carrying a trip id its download lacks, none ADDED, no
    stop absent and no measured pair fast."""
    return _witness_counts(
        running=5 + missed,
        added=0,
        missed=missed,
        absent_stop_trips=0,
        absent_stop_calls=0,
        measured_pairs=10,
        fast_pairs=0,
    )


def _five_of_ten_line(own, **overrides):
    """production:njt-schedule on _FIVE_OF_TEN, refreshed, beside this run's clean decode of
    5 and its witness read `own`."""
    return _schedule_line(
        cm.njt_feed.IdentityReport(5, 5, []),
        own=own,
        njt_feeds=_FIVE_OF_TEN,
        **{"static_archives": _refreshed(), **overrides},
    )


def test_ruling_j_the_reviews_second_case_fails_without_vouching():
    """The review's second case: production 5 of 10 behind, beside this run's decode of 5
    checked, 0 mismatches and 5 missed. The mismatch arm read that decode as clean and
    called the download good, though the decode misses five trains the interlock would hold
    back. The FAIL stays (production is behind, and that alarm stays loud), and its opening
    ends with this run not vouching for its download and why; the two instants and two
    contents still print (ruling L)."""
    line = _five_of_ten_line(_decode_of_five(5))
    assert (line.status, line.detail) == (
        cm.FAIL,
        "the refresh did not take: production's schedule is behind NJ Transit's publication, "
        "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        "error; this run does not vouch for its download: it lacks the trip ids of 5 running "
        "trains not marked ADDED, 3 or more (5 of 10 checked trips contradict the schedule's "
        "train number (10 joined, 0 with no identity, 0 repeated); 0 of 5 against the "
        "schedule this run downloaded); this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00; the download's content is not recorded and the "
        "generation's is not published",
    )
    _assert_instructs_nothing(line)


# The two openings and the common tail of the review's second case, for the cases below.
_FIVE_OF_TEN_TOOK = (
    "the refresh did not take: production's schedule is behind NJ Transit's publication, and "
    "static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no error; "
)
_FIVE_OF_TEN_COUNTS = (
    "(5 of 10 checked trips contradict the schedule's train number (10 joined, 0 with no "
    "identity, 0 repeated); 0 of 5 against the schedule this run downloaded)"
)
_FIVE_OF_TEN_TIMES = (
    "; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
    "generation was promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS
)


@pytest.mark.parametrize(
    "missed,detail",
    [
        *[
            pytest.param(
                missed,
                _FIVE_OF_TEN_TOOK
                + "this run vouches for its download "
                + _FIVE_OF_TEN_COUNTS
                + _FIVE_OF_TEN_TIMES,
                id=f"{missed}-vouches",
            )
            for missed in (0, 1, 2)
        ],
        *[
            pytest.param(
                missed,
                _FIVE_OF_TEN_TOOK
                + f"this run does not vouch for its download: it lacks the trip ids of {missed} "
                "running trains not marked ADDED, 3 or more "
                + _FIVE_OF_TEN_COUNTS
                + _FIVE_OF_TEN_TIMES,
                id=f"{missed}-does-not-vouch",
            )
            for missed in (3, 4)
        ],
    ],
)
def test_ruling_j_vouches_only_under_three_missed(missed, detail):
    """The same production beside this run's decode missing 0, 1 or 2 is a FAIL that vouches
    for the download, as ruling B has a download that loses one or two; at 3, Q9's trigger,
    the interlock's own rule holds the download back, so the FAIL does not vouch. A FAIL
    either way (ruling L)."""
    line = _five_of_ten_line(_decode_of_five(missed))
    assert (line.status, line.detail) == (cm.FAIL, detail)


def test_ruling_j_this_runs_witnesses_unread_fail_without_vouching():
    """This run's own witnesses read nothing (run_all hands None beside a decode where the
    read faulted): no count of its misses to vouch by, so the FAIL does not vouch and says
    that is why."""
    line = _five_of_ten_line(None)
    assert (line.status, line.detail) == (
        cm.FAIL,
        _FIVE_OF_TEN_TOOK + "this run does not vouch for its download: its own witnesses read "
        "nothing " + _FIVE_OF_TEN_COUNTS + _FIVE_OF_TEN_TIMES,
    )


@pytest.mark.parametrize(
    "own,vouch",
    [
        pytest.param(
            "five",
            "this run does not vouch for its download: it lacks the trip ids of 5 running "
            "trains not marked ADDED, 3 or more",
            id="five-missed",
        ),
        pytest.param(
            None,
            "this run does not vouch for its download: its own witnesses read nothing",
            id="witnesses-unread",
        ),
        pytest.param("none", "this run vouches for its download", id="vouched"),
    ],
)
def test_ruling_l_the_old_opening_instructs_nothing(own, vouch):
    """A production that publishes no refresh fields (a release before Release 2) keeps its
    old opening, which says what it reads. Its old instruction went first where this run
    could not vouch (ruling J), and since ruling L (Claude's fifth pass on PR #165, item 2
    (e)) where it can too: the opening ends with the same clause as every FAIL's, vouched or
    not, and instructs nothing."""
    read = {"five": _decode_of_five(5), "none": _decode_of_five(0)}.get(own)
    line = _five_of_ten_line(read, static_archives={})
    assert (line.status, line.detail) == (
        cm.FAIL,
        f"production's schedule is behind NJ Transit's publication; {vouch} "
        + _FIVE_OF_TEN_COUNTS
        + "; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
        "production's generation was promoted at not published" + _NO_CONTENTS,
    )
    _assert_instructs_nothing(line)


@pytest.mark.parametrize("own", [None, "five"], ids=["witnesses-unread", "five-missed"])
def test_ruling_j_leaves_the_mismatch_arms_other_rows_as_they_read(own):
    """The mismatch arm's other rows come first and read as they did whatever this run's
    witnesses read: the gate refusing the download, production's counts of another
    generation, one publication on both sides, a decode that disagrees with its own
    schedule, and nothing to set beside production. Each is a WARN, since nothing differs
    or nothing is known, and none says a word of vouching or of a licence (ruling L)."""
    read = _witness_counts(missed=5) if own == "five" else None
    gate = _schedule_line(
        _fresh(51), own=read, refused=True, njt_feeds=_njt_feeds(37, 37), static_archives={}
    )
    assert (gate.status, gate.detail) == (
        cm.WARN,
        "production's schedule is behind NJ Transit's publication, and the app's gate refuses "
        "that publication (njt-static), so a cold start would serve no NJ Transit: wait for one "
        f"it accepts ({_INCIDENT_COUNTS})",
    )
    generation = _schedule_line(
        _fresh(51),
        own=read,
        njt_feeds=_decoded_under(_njt_feeds(37, 37), _MEADOWLANDS_CONTENT),
        static_archives=_holding(_COMMITTED_CONTENT),
    )
    assert (generation.status, generation.detail) == (
        cm.WARN,
        "production's last poll read its schedule as behind NJ Transit's publication "
        f"({_INCIDENT_COUNTS}), but {_ANOTHER_GENERATION}",
    )
    publication = _schedule_line(
        _fresh(51),
        own=read,
        njt_feeds=_njt_feeds(37, 37),
        static_archives=_holding(_COMMITTED_CONTENT),
        content=_COMMITTED_CONTENT,
    )
    assert (publication.status, publication.detail) == (
        cm.WARN,
        "production's last poll read its schedule as behind NJ Transit's publication "
        f"({_INCIDENT_COUNTS}), but production holds the publication this run downloaded "
        "(content 04e33689746a6607), so the two reads differ by the feed's own movement "
        "between them and a cold start would load the schedule production already holds",
    )
    disagrees = _schedule_line(_fresh(45, 41), own=read, njt_feeds=_njt_feeds(44, 40))
    assert (disagrees.status, disagrees.detail) == (
        cm.WARN,
        "NJ Transit's realtime feed disagrees with its own schedule, so a cold start would "
        "load one that disagrees too: 40 of 44 checked trips contradict the schedule's train "
        "number (45 joined, 0 with no identity, 0 repeated); 41 of 45 against the schedule "
        "this run downloaded",
    )
    thin = _schedule_line(_fresh(4), own=read, njt_feeds=_njt_feeds(37, 37))
    assert (thin.status, thin.detail) == (
        cm.WARN,
        "37 of 37 checked trips contradict the schedule's train number (38 joined, 0 with no "
        "identity, 0 repeated); this run has nothing to set beside it (its own decode checked "
        "4 of 7 joined), so it cannot say whether production's schedule is behind or NJ "
        "Transit disagrees with itself",
    )


def _production_results(own):
    """Every production line check_production reads off a production behind by 5 of 10,
    refreshed, beside this run's clean decode of 5 and its witness read `own`, as run_all
    hands them to the alarm."""
    return cm.check_production(
        _healthy_prod(njt_feeds=_FIVE_OF_TEN, static_archives=_refreshed()),
        NO_SLEEP,
        1000.0,
        _PROD_BASE,
        upstream_njt_identity=cm.njt_feed.IdentityReport(5, 5, []),
        upstream_njt_witness=own,
        upstream_njt_downloaded_at=_DOWNLOADED_AT,
    )


def test_ruling_l_leaves_the_alarm_as_it_was():
    """Whether this run vouches changes what the FAIL says and nothing the alarm reads: the
    line is a FAIL either way, so the run's FAIL count, the push's hand-off and the job
    summary's alarm line are the same, the detail aside, and neither detail speaks of a
    licence or tells the reader to redeploy (ruling L)."""
    vouched = _production_results(_decode_of_five(0))
    unvouched = _production_results(_decode_of_five(5))
    for results, clause in (
        (vouched, "; this run vouches for its download ("),
        (unvouched, "; this run does not vouch for its download: it lacks the trip ids of 5 "),
    ):
        verdict = cm.upstream_only(results, None, {}, 1000.0)
        body = json.loads(cm.push_file_body(results, verdict))
        assert [r.name for r in results if r.status == cm.FAIL] == ["production:njt-schedule"]
        assert cm.alarm_line(results, verdict) == "Alarm: loud, a high-priority push: 1 FAIL\n"
        assert body["counts"] == {"fail": 1, "warn": 1, "checks": 11}
        assert [fail["name"] for fail in body["fails"]] == ["production:njt-schedule"]
        assert clause in body["fails"][0]["detail"]


@pytest.mark.parametrize(
    "fresh,own,vouch",
    [
        pytest.param(_fresh(86), None, "its own witnesses read nothing", id="unread"),
        pytest.param(_fresh(86), _witness_counts(), None, id="clean"),
        pytest.param(_fresh(86), _witness_counts(missed=2), None, id="two-missed"),
        pytest.param(
            _fresh(86),
            _witness_counts(missed=3),
            "it lacks the trip ids of 3 running trains not marked ADDED, 3 or more",
            id="three-missed",
        ),
        # The rule's stop arm (ruling N, Claude's sixth pass on PR #165): any call at a stop
        # id its schedule lacks, beside the live side's 0, in this run's own count of calls
        # (not of trips: two trips leave seven calls), "call" where there is one.
        pytest.param(
            _fresh(86),
            _witness_counts(absent_stop_trips=1, absent_stop_calls=1),
            "it leaves 1 call at a stop id its schedule lacks",
            id="one-call",
        ),
        pytest.param(
            _fresh(86),
            _witness_counts(absent_stop_trips=2, absent_stop_calls=7),
            "it leaves 7 calls at a stop id its schedule lacks",
            id="two-trips-seven-calls",
        ),
        # Under the stop witness's threshold, which the rule no longer reads (stop 54 lost:
        # four trips, four calls): the stop arm alone.
        pytest.param(
            _fresh(86),
            _witness_counts(absent_stop_trips=4, absent_stop_calls=4, measured_pairs=1126),
            "it leaves 4 calls at a stop id its schedule lacks",
            id="under-the-threshold",
        ),
        # Past the threshold by absent trips: the stop arm and the monitor's own addition
        # both hold, and both print (the choice _vouches names).
        pytest.param(
            _fresh(86),
            _witness_counts(absent_stop_trips=42, absent_stop_calls=42, measured_pairs=1090),
            "it leaves 42 calls at a stop id its schedule lacks, and its own stop witness is "
            "past its threshold (42 trips at a stop id its schedule lacks, 8 of 1090 pairs "
            "above 250 km/h)",
            id="one-stop-short",
        ),
        # Past by the share of fast pairs alone, no call at an absent stop id: the rule
        # would promote, and the monitor's own addition alone does not vouch.
        pytest.param(
            _fresh(86),
            _witness_counts(measured_pairs=20, fast_pairs=5),
            "its own stop witness is past its threshold (0 trips at a stop id its schedule "
            "lacks, 5 of 20 pairs above 250 km/h)",
            id="fast-pairs",
        ),
        # A stop read that cannot say, with no call at an absent stop id, is neither: no
        # arm of the rule holds and the addition does not.
        pytest.param(
            _fresh(86), _witness_counts(measured_pairs=4, fast_pairs=4), None, id="cannot-say"
        ),
        # Every reason that holds, the rule's in its own order (calls before misses), the
        # addition last.
        pytest.param(
            _fresh(86),
            _witness_counts(missed=3, absent_stop_trips=5, absent_stop_calls=5),
            "it leaves 5 calls at a stop id its schedule lacks, and it lacks the trip ids of 3 "
            "running trains not marked ADDED, 3 or more, and its own stop witness is past its "
            "threshold (5 trips at a stop id its schedule lacks, 8 of 1130 pairs above 250 "
            "km/h)",
            id="both",
        ),
        # Neither arm hands a decode behind its own schedule here (each WARNs first), but the
        # rule has the arm, so the clause names it when asked of one directly.
        pytest.param(
            _fresh(86, 30),
            _witness_counts(),
            "its own decode is behind its schedule (30 of 86 checked trips contradict it)",
            id="behind",
        ),
    ],
)
def test_vouches_names_which_arm_of_the_interlock_held(fresh, own, vouch):
    """Ruling L's one function for both arms (Claude's fifth pass on PR #165, item 2 (a) and
    (b)): it vouches where its witnesses were read, the interlock, asked beside production
    at its strongest, would not hold the download back, and its own stop witness is not past
    its threshold (ruling N (c), the monitor's own addition); otherwise it says it does not
    and names each of the rule's arms that held, in the rule's order, then the addition, in
    this run's own counts. None here means it vouches."""
    expected = (
        "this run vouches for its download"
        if vouch is None
        else f"this run does not vouch for its download: {vouch}"
    )
    assert cm._vouches(fresh, own) == expected


# This run's own witness read of a download one stop short: the committed capture's counts
# under a schedule that lacks Penn Station New York (109), as _ONE_STOP_SHORT reads them,
# missing no train. Since ruling N (Claude's sixth pass on PR #165) its clause gives the 42
# calls the interlock's stop arm holds it back by, then the stop witness past its
# threshold, the monitor's own addition: both hold, and both print.
_OWN_ONE_STOP_SHORT = _witness_counts(
    absent_stop_trips=42, absent_stop_calls=42, measured_pairs=1090
)
_ONE_STOP_SHORT_CLAUSE = (
    "this run does not vouch for its download: it leaves 42 calls at a stop id its schedule "
    "lacks, and its own stop witness is past its threshold (42 trips at a stop id its "
    "schedule lacks, 8 of 1090 pairs above 250 km/h)"
)


def test_ruling_n_a_download_one_stop_short_is_not_vouched_for_on_either_arm():
    """The fifth outside review's second finding (Claude's fifth pass on PR #165, item 2
    (b)), as ruling N decides it (Claude's sixth pass on PR #165): a download that restores
    ten trip ids, or corrects 22 train numbers, and is itself one stop short. Its misses are
    under three, so by the misses alone it read as vouched for, where the worker's stop arm
    would hold it back by its 42 calls at Penn's absent 109 beside the live side's 0. Each
    arm is a FAIL, the refresh not having taken, that does not vouch, in the same words from
    the one function, naming the calls and the stop witness past; and the two together, on
    a production behind and past the MISS witness."""
    restores = _schedule_line(
        _fresh(86),
        own=_OWN_ONE_STOP_SHORT,
        njt_feeds=_witnessed(missed=10),
        static_archives=_refreshed(),
    )
    assert (restores.status, restores.detail) == (
        cm.FAIL,
        f"{_IN_STEP}; the refresh did not take: production's schedule is not the one NJ "
        "Transit's trains run to, by the MISS witness (10 of 90 running trains carry a trip id "
        "production's schedule lacks and are not marked ADDED; 0 of 90 against the schedule "
        "this run downloaded), and static_archives.njt reads last_check unchanged at "
        f"2025-12-10T20:33:19+00:00, no error; {_ONE_STOP_SHORT_CLAUSE}; this run's NJ Transit "
        "download completed at 2026-12-10T02:38:30+00:00 and production's generation was "
        "promoted at 2026-12-09T20:33:20+00:00" + _NO_CONTENTS,
    )
    corrects = _schedule_line(
        _fresh(86),
        own=_OWN_ONE_STOP_SHORT,
        njt_feeds=_njt_feeds(86, 22, joined=86),
        static_archives=_refreshed(),
    )
    corrected = (
        "the refresh did not take: production's schedule is behind NJ Transit's publication, "
        "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        f"error; {_ONE_STOP_SHORT_CLAUSE} (22 of 86 checked trips contradict the schedule's "
        "train number (86 joined, 0 with no identity, 0 repeated); 0 of 86 against the "
        "schedule this run downloaded); this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00" + _NO_CONTENTS
    )
    assert (corrects.status, corrects.detail) == (cm.FAIL, corrected)
    both = _schedule_line(
        _fresh(86),
        own=_OWN_ONE_STOP_SHORT,
        njt_feeds=_witnessed(86, 22, missed=10),
        static_archives=_refreshed(),
    )
    assert both.status == cm.FAIL
    assert both.detail.count(_ONE_STOP_SHORT_CLAUSE) == 2
    assert _VOUCHES not in both.detail
    for line in (restores, corrects, both):
        _assert_instructs_nothing(line)


def test_ruling_n_the_mismatch_arm_reads_this_runs_stop_witness_too():
    """The fifth review round's F12: the mismatch arm vouched by the misses alone, so beside
    the witness arm's "NJ Transit at odds with itself" for this run's own stop witness it
    called the same download good in the same line. Production behind (30 of 86) and past
    the stop witness, this run clean by its numbers and one stop short: the witness arm's
    WARN, and the mismatch arm's FAIL saying this run does not vouch, by the 42 calls the
    rule holds it back by and by its stop witness past, the monitor's own addition (ruling
    N (c), Claude's sixth pass on PR #165)."""
    line = _schedule_line(
        _fresh(86),
        own=_OWN_ONE_STOP_SHORT,
        njt_feeds=_witnessed(86, 30, **_PROD_STOP),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "the refresh did not take: production's schedule is behind NJ Transit's publication, "
        "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        f"error; {_ONE_STOP_SHORT_CLAUSE} (30 of 86 checked trips contradict the schedule's "
        "train number (87 joined, 0 with no identity, 0 repeated); 0 of 86 against the "
        "schedule this run downloaded); this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00" + _NO_CONTENTS + "; NJ Transit's realtime feed is at odds "
        "with its own schedule, so a cold start would load a schedule the trains are not on "
        "either: the stop witness (85 trips call at a stop id production's schedule lacks, 556 "
        "of 919 measured pairs above 250 km/h; 42 trips and 8 of 1090 pairs against the "
        "schedule this run downloaded)",
    )


# ---------------------------------------------------------------------------
# The vouch by ruling N's counts (Claude's sixth pass on PR #165): the interlock's stop arm
# asked with the live side's 0 calls at an absent stop id, and the monitor's own addition,
# its stop witness past its threshold
# ---------------------------------------------------------------------------

# This run's own witness read leaving one call at a stop id its schedule lacks, one trip
# making it, and otherwise the committed capture's: under every threshold the stop witness
# has, so only the rule's comparison of calls can hold it back.
_OWN_ONE_CALL = _witness_counts(absent_stop_trips=1, absent_stop_calls=1)

# The same one call beside the mismatch arm's decode of five (_decode_of_five's counts).
_FIVE_WITH_ONE_CALL = _witness_counts(
    running=5,
    added=0,
    missed=0,
    absent_stop_trips=1,
    absent_stop_calls=1,
    measured_pairs=10,
    fast_pairs=0,
)

# A read past the stop witness's threshold by its share of fast pairs alone (5 of 20, at
# item 3's floor of five), leaving no call at an absent stop id: what the rule no longer
# reads and the monitor's own addition does.
_OWN_FAST_PAIRS_ONLY = _witness_counts(measured_pairs=20, fast_pairs=5)
_FIVE_FAST_PAIRS_ONLY = _witness_counts(
    running=5,
    added=0,
    missed=0,
    absent_stop_trips=0,
    absent_stop_calls=0,
    measured_pairs=20,
    fast_pairs=5,
)


@pytest.mark.parametrize(
    "own,holds",
    [
        pytest.param(_witness_counts(), False, id="0-calls"),
        pytest.param(_OWN_ONE_CALL, True, id="1-call"),
        # The rule no longer reads the share of fast pairs (ruling N (a)): past by it alone,
        # with no call at an absent stop id, the worker would promote.
        pytest.param(_OWN_FAST_PAIRS_ONLY, False, id="fast-pairs-only"),
    ],
)
def test_interlock_would_hold_asks_ruling_ns_counts_with_the_live_sides_zero(own, holds):
    """Ruling N (c), Claude's sixth pass on PR #165: _interlock_would_hold asks the worker's
    rule with the live side leaving 0 calls at an absent stop id, its strongest, so the
    rule holds back a download that leaves any such call (1 beside 0) and nothing on 0. The
    stop witness past its threshold is not the rule's question any more, so a read past by
    the share of fast pairs alone is not held here: _vouches refuses it by the monitor's own
    addition (test_ruling_n_a_download_past_by_its_share_of_fast_pairs_alone_is_not_vouched_for)."""
    assert cm._interlock_would_hold(_fresh(86), own) is holds


@pytest.mark.parametrize(
    "arm,own,detail",
    [
        pytest.param(
            "witness",
            _witness_counts(),
            "0 of 86 checked trips contradict the schedule's train number (87 joined, 0 with no "
            "identity, 0 repeated); the refresh did not take: production's schedule is not the "
            "one NJ Transit's trains run to, by the MISS witness (86 of 90 running trains carry "
            "a trip id production's schedule lacks and are not marked ADDED; 0 of 90 against "
            "the schedule this run downloaded), and static_archives.njt reads last_check "
            "unchanged at 2025-12-10T20:33:19+00:00, no error; this run vouches for its "
            "download; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 "
            "and production's generation was promoted at 2026-12-09T20:33:20+00:00; the "
            "download's content is not recorded and the generation's is not published",
            id="witness-0-calls",
        ),
        pytest.param(
            "witness",
            _OWN_ONE_CALL,
            "0 of 86 checked trips contradict the schedule's train number (87 joined, 0 with no "
            "identity, 0 repeated); the refresh did not take: production's schedule is not the "
            "one NJ Transit's trains run to, by the MISS witness (86 of 90 running trains carry "
            "a trip id production's schedule lacks and are not marked ADDED; 0 of 90 against "
            "the schedule this run downloaded), and static_archives.njt reads last_check "
            "unchanged at 2025-12-10T20:33:19+00:00, no error; this run does not vouch for its "
            "download: it leaves 1 call at a stop id its schedule lacks; this run's NJ Transit "
            "download completed at 2026-12-10T02:38:30+00:00 and production's generation was "
            "promoted at 2026-12-09T20:33:20+00:00; the download's content is not recorded and "
            "the generation's is not published",
            id="witness-1-call",
        ),
        pytest.param(
            "mismatch",
            _decode_of_five(0),
            "the refresh did not take: production's schedule is behind NJ Transit's publication, "
            "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
            "error; this run vouches for its download (5 of 10 checked trips contradict the "
            "schedule's train number (10 joined, 0 with no identity, 0 repeated); 0 of 5 "
            "against the schedule this run downloaded); this run's NJ Transit download "
            "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted "
            "at 2026-12-09T20:33:20+00:00; the download's content is not recorded and the "
            "generation's is not published",
            id="mismatch-0-calls",
        ),
        pytest.param(
            "mismatch",
            _FIVE_WITH_ONE_CALL,
            "the refresh did not take: production's schedule is behind NJ Transit's publication, "
            "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
            "error; this run does not vouch for its download: it leaves 1 call at a stop id its "
            "schedule lacks (5 of 10 checked trips contradict the schedule's train number (10 "
            "joined, 0 with no identity, 0 repeated); 0 of 5 against the schedule this run "
            "downloaded); this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 "
            "and production's generation was promoted at 2026-12-09T20:33:20+00:00; the "
            "download's content is not recorded and the generation's is not published",
            id="mismatch-1-call",
        ),
    ],
)
def test_ruling_n_vouches_at_0_calls_at_an_absent_stop_id_and_not_at_1(arm, own, detail):
    """Ruling N's monitor test (Claude's sixth pass on PR #165): the vouch at 0 calls and at
    1, on both arms. The one call is one trip's, under every threshold the stop witness has
    (its own read cannot say, which no line here sets beside anything, production being
    under the stop witness), so under ruling M's verdicts this run vouched for it; the rule
    now compares calls, and beside the live side's 0 one is a difference, so the FAIL says
    this run does not vouch and gives the one call, "call" and not "calls". The witness arm's
    FAIL is production past the MISS witness and this run under it; the mismatch arm's is
    production behind by 5 of 10 beside this run's clean decode of five."""
    if arm == "witness":
        line = _schedule_line(
            _fresh(86), own=own, njt_feeds=_witnessed(**_PROD_MISS), static_archives=_refreshed()
        )
    else:
        line = _five_of_ten_line(own)
    assert (line.status, line.detail) == (cm.FAIL, detail)
    _assert_instructs_nothing(line)


def test_ruling_n_a_download_past_by_its_share_of_fast_pairs_alone_is_not_vouched_for():
    """The monitor's own addition, not the rule's (ruling N (c), Claude's sixth pass on PR
    #165, for the fifth review round's F12): a download whose own stop witness is past its
    threshold by the share of fast pairs alone (5 of 20, no call at an absent stop id) is
    one the worker's rule would promote, and the line does not vouch for it, its reason
    naming the stop witness and nothing of the rule's, on both arms."""
    for own in (_OWN_FAST_PAIRS_ONLY, _FIVE_FAST_PAIRS_ONLY):
        assert cm.njt_feed.stop_past_threshold(own) is True
        assert own.absent_stop_calls == 0
    assert cm._interlock_would_hold(_fresh(86), _OWN_FAST_PAIRS_ONLY) is False
    assert (
        cm._interlock_would_hold(cm.njt_feed.IdentityReport(5, 5, []), _FIVE_FAST_PAIRS_ONLY)
        is False
    )
    witness = _schedule_line(
        _fresh(86),
        own=_OWN_FAST_PAIRS_ONLY,
        njt_feeds=_witnessed(**_PROD_MISS),
        static_archives=_refreshed(),
    )
    assert (witness.status, witness.detail) == (
        cm.FAIL,
        "0 of 86 checked trips contradict the schedule's train number (87 joined, 0 with no "
        "identity, 0 repeated); the refresh did not take: production's schedule is not the "
        "one NJ Transit's trains run to, by the MISS witness (86 of 90 running trains carry a "
        "trip id production's schedule lacks and are not marked ADDED; 0 of 90 against the "
        "schedule this run downloaded), and static_archives.njt reads last_check unchanged at "
        "2025-12-10T20:33:19+00:00, no error; this run does not vouch for its download: its "
        "own stop witness is past its threshold (0 trips at a stop id its schedule lacks, 5 "
        "of 20 pairs above 250 km/h); this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00; the download's content is not recorded and the "
        "generation's is not published",
    )
    mismatch = _five_of_ten_line(_FIVE_FAST_PAIRS_ONLY)
    assert (mismatch.status, mismatch.detail) == (
        cm.FAIL,
        "the refresh did not take: production's schedule is behind NJ Transit's publication, "
        "and static_archives.njt reads last_check unchanged at 2025-12-10T20:33:19+00:00, no "
        "error; this run does not vouch for its download: its own stop witness is past its "
        "threshold (0 trips at a stop id its schedule lacks, 5 of 20 pairs above 250 km/h) (5 "
        "of 10 checked trips contradict the schedule's train number (10 joined, 0 with no "
        "identity, 0 repeated); 0 of 5 against the schedule this run downloaded); this run's "
        "NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
        "generation was promoted at 2026-12-09T20:33:20+00:00; the download's content is not "
        "recorded and the generation's is not published",
    )
    for line in (witness, mismatch):
        _assert_instructs_nothing(line)


@pytest.mark.parametrize(
    "lost,counts,vouch",
    [
        # Hoboken (63): 36 trips, 36 calls, past the stop witness's threshold. The stop arm
        # and the monitor's own addition both hold, and both print.
        pytest.param(
            "63",
            {
                "running": 90,
                "added": 4,
                "missed": 0,
                "absent_stop_trips": 36,
                "absent_stop_calls": 36,
                "measured_pairs": 1094,
                "fast_pairs": 8,
            },
            "this run does not vouch for its download: it leaves 36 calls at a stop id its "
            "schedule lacks, and its own stop witness is past its threshold (36 trips at a stop "
            "id its schedule lacks, 8 of 1094 pairs above 250 km/h)",
            id="hoboken-63",
        ),
        # Stop 54: four trips, four calls, under the threshold. The stop arm alone.
        pytest.param(
            "54",
            {
                "running": 90,
                "added": 4,
                "missed": 0,
                "absent_stop_trips": 4,
                "absent_stop_calls": 4,
                "measured_pairs": 1126,
                "fast_pairs": 8,
            },
            "this run does not vouch for its download: it leaves 4 calls at a stop id its "
            "schedule lacks",
            id="stop-54",
        ),
    ],
)
def test_ruling_n_a_download_that_lost_a_station_through_the_real_decode(
    njt_held, lost, counts, vouch
):
    """Two of ruling N's cases (Claude's sixth pass on PR #165) through the real decode, the
    real witnesses, the real rule and the real line: this run's download is the committed
    njt_gtfs with one station out of its served table, read against the committed capture,
    which joins and checks every train and misses none. Production holds a schedule missing
    ten running trip ids (the MISS witness past) and under the stop witness, so the line
    FAILs by the MISS witness and its clause is the vouch alone. The worker, holding the
    committed schedule (0 calls at an absent stop id) beside this download, holds it back
    on both, which the clause agrees with: Hoboken lost, by the stop arm and past the stop
    witness's threshold, both reasons printing (the choice _vouches names); stop 54 lost,
    under that threshold, which ruling M's verdicts let through, by the stop arm alone."""
    import dataclasses

    raw = (FIX / "njt_tu.pb").read_bytes()
    short = dataclasses.replace(
        njt_held, stops={stop: row for stop, row in njt_held.stops.items() if stop != lost}
    )
    fresh, own = _read_under(short, raw)
    assert fresh.counts() == {
        "joined": 86,
        "checked": 86,
        "number_mismatches": 0,
        "no_identity": 0,
        "repeated_identity": 0,
    }
    assert own.counts() == counts
    live, live_counts = _read_under(njt_held, raw)
    assert live_counts.counts() == _OWN_CAPTURE
    assert cm.njt_feed.holds_candidate_back(live, fresh, live_counts, own) is True
    line = _schedule_line(
        fresh, own=own, njt_feeds=_witnessed(missed=10), static_archives=_refreshed()
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "0 of 86 checked trips contradict the schedule's train number (87 joined, 0 with no "
        "identity, 0 repeated); the refresh did not take: production's schedule is not the "
        "one NJ Transit's trains run to, by the MISS witness (10 of 90 running trains carry a "
        "trip id production's schedule lacks and are not marked ADDED; 0 of 90 against the "
        "schedule this run downloaded), and static_archives.njt reads last_check unchanged at "
        f"2025-12-10T20:33:19+00:00, no error; {vouch}; this run's NJ Transit download "
        "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00; the download's content is not recorded and the "
        "generation's is not published",
    )
    _assert_instructs_nothing(line)


def test_ruling_n_a_gap_both_schedules_share_fails_without_vouching():
    """A cost ruling N names (Claude's sixth pass on PR #165, (d): equal counts are not
    held), read as rulings E and I read production: production's last decode and this run's
    each leave the same 4 calls at a stop id their schedules lack (stop 54, under the stop
    witness's threshold on both sides), and production misses ten running trip ids. The
    worker, setting 4 beside 4 on one body, promotes; the line, asking the rule with the
    live side's 0, says this run does not vouch, and is the FAIL it would be either way
    (ruling L), so nothing is withheld."""
    stop_54 = {"absent_stop_trips": 4, "absent_stop_calls": 4, "measured_pairs": 1126}
    line = _schedule_line(
        _fresh(86),
        own=_witness_counts(**stop_54),
        njt_feeds=_witnessed(missed=10, **stop_54),
        static_archives=_refreshed(),
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        "0 of 86 checked trips contradict the schedule's train number (87 joined, 0 with no "
        "identity, 0 repeated); the refresh did not take: production's schedule is not the "
        "one NJ Transit's trains run to, by the MISS witness (10 of 90 running trains carry a "
        "trip id production's schedule lacks and are not marked ADDED; 0 of 90 against the "
        "schedule this run downloaded), and static_archives.njt reads last_check unchanged at "
        "2025-12-10T20:33:19+00:00, no error; this run does not vouch for its download: it "
        "leaves 4 calls at a stop id its schedule lacks; this run's NJ Transit download "
        "completed at 2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00; the download's content is not recorded and the "
        "generation's is not published",
    )
    _assert_instructs_nothing(line)
    assert not cm.njt_feed.interlock_holds_back(
        live_checked=86,
        live_mismatches=0,
        live_missed=0,
        live_absent_calls=4,
        candidate_checked=86,
        candidate_mismatches=0,
        candidate_missed=0,
        candidate_absent_calls=4,
    )


def test_ruling_l_a_witness_fail_that_does_not_vouch_is_loud(monkeypatch):
    """The fifth review round's F3, and the outside review's replay of it: production past
    the stop witness with the code named, this run under it but unable to vouch (the fourth
    outside review's first case). Under ruling I the line and production:healthz both
    WARNed, the monitor exited 0 and no push was sent. Since ruling L (Claude's fifth pass on
    PR #165, item 2 (c)) the witness arm does as the mismatch arm does: production:healthz
    still WARNs the code and leaves the FAIL to this line, which FAILs, so the alarm is loud,
    the push carries the line, and the run exits 1."""
    production = _njt_feeds(
        4,
        0,
        joined=4,
        running=8,
        added=0,
        missed=4,
        absent_stop_trips=5,
        absent_stop_calls=5,
        measured_pairs=10,
        fast_pairs=0,
        witness_error=None,
    )
    results = cm.check_production(
        _healthy_prod(
            health=_healthz_json(degraded=["njt-schedule-behind"]),
            njt_feeds=production,
            static_archives=_refreshed(),
        ),
        NO_SLEEP,
        1000.0,
        _PROD_BASE,
        upstream_njt_identity=cm.njt_feed.IdentityReport(5, 5, []),
        upstream_njt_witness=_witness_counts(
            running=8,
            added=0,
            missed=3,
            absent_stop_trips=0,
            absent_stop_calls=0,
            measured_pairs=10,
            fast_pairs=0,
        ),
        upstream_njt_downloaded_at=_DOWNLOADED_AT,
    )
    by_name = {r.name: r for r in results}
    assert by_name["production:healthz"].status == cm.WARN
    assert by_name["production:njt-schedule"].status == cm.FAIL
    assert [r.name for r in results if r.status == cm.FAIL] == ["production:njt-schedule"]
    verdict = cm.upstream_only(results, None, {}, 1000.0)
    assert cm.alarm_line(results, verdict) == "Alarm: loud, a high-priority push: 1 FAIL\n"
    body = json.loads(cm.push_file_body(results, verdict))
    assert [fail["name"] for fail in body["fails"]] == ["production:njt-schedule"]
    assert _does_not_vouch(3) in body["fails"][0]["detail"]
    monkeypatch.setattr(cm, "_run_all", lambda *args, **kwargs: (results, verdict))
    monkeypatch.delenv(cm.PUSH_FILE_VAR, raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert cm.main() == 1


def _the_warn_rows():
    """Every row of ruling L's item 2 (d), on each arm it has, as (row, line): the WARN rows
    that are WARN because nothing differs or nothing is known. The witness arm's rows are
    asked on _ONE_STOP_SHORT beside a run missing three, which until ruling L was the
    interlock row's own WARN, so each row is seen to come before the FAIL that replaced it."""
    unvouched = {"own": _witness_counts(missed=3), "static_archives": _holding(_COMMITTED_CONTENT)}
    return [
        (
            "mismatch-gate",
            _schedule_line(_fresh(51), refused=True, njt_feeds=_njt_feeds(37, 37)),
        ),
        (
            "mismatch-another-generation",
            _schedule_line(
                _fresh(51),
                njt_feeds=_decoded_under(_njt_feeds(37, 37), _MEADOWLANDS_CONTENT),
                static_archives=_holding(_COMMITTED_CONTENT),
            ),
        ),
        (
            "mismatch-one-publication",
            _schedule_line(
                _fresh(51),
                njt_feeds=_njt_feeds(37, 37),
                static_archives=_holding(_COMMITTED_CONTENT),
                content=_COMMITTED_CONTENT,
            ),
        ),
        (
            "witness-gate",
            _schedule_line(
                _fresh(86),
                refused=True,
                njt_feeds=_ONE_STOP_SHORT,
                content=_MEADOWLANDS_CONTENT,
                **unvouched,
            ),
        ),
        (
            "witness-another-generation",
            _schedule_line(
                _fresh(86),
                njt_feeds={**_ONE_STOP_SHORT, "generation": _MEADOWLANDS_CONTENT},
                content=_MEADOWLANDS_CONTENT,
                **unvouched,
            ),
        ),
        (
            "witness-one-publication",
            _schedule_line(
                _fresh(86), njt_feeds=_ONE_STOP_SHORT, content=_COMMITTED_CONTENT, **unvouched
            ),
        ),
        (
            "witness-own-past",
            _schedule_line(
                _fresh(86),
                own=_witness_counts(absent_stop_trips=42, absent_stop_calls=42),
                njt_feeds=_ONE_STOP_SHORT,
                static_archives=_refreshed(),
            ),
        ),
        (
            "witness-own-cannot-say",
            _schedule_line(
                _fresh(86),
                own=_witness_counts(measured_pairs=4, fast_pairs=4),
                njt_feeds=_ONE_STOP_SHORT,
                static_archives=_refreshed(),
            ),
        ),
    ]


def test_ruling_l_the_warn_rows_say_nothing_of_a_licence():
    """Ruling L's item 2 (d): the rows that are WARN because nothing differs or nothing is
    known stay WARN, and lose their licence words: the app's gate refusing the download,
    production's counts of another generation and one publication on both sides, on each
    arm, and this run's own witness past or unable to say where production's is past. That
    last row's quiet is the standing policy, unchanged here."""
    _by_the_stop = f"{_ONE_STOP_SHORT_IN_STEP}; production's schedule is not the one NJ Transit's"
    expected = {
        "mismatch-gate": (
            "production's schedule is behind NJ Transit's publication, and the app's gate "
            "refuses that publication (njt-static), so a cold start would serve no NJ Transit: "
            f"wait for one it accepts ({_INCIDENT_COUNTS})"
        ),
        "mismatch-another-generation": (
            "production's last poll read its schedule as behind NJ Transit's publication "
            f"({_INCIDENT_COUNTS}), but production's counts were decoded under another "
            "generation than the one it now holds, a swap since its last poll, so they "
            "describe a schedule it no longer holds: read again after the next poll"
        ),
        "mismatch-one-publication": (
            "production's last poll read its schedule as behind NJ Transit's publication "
            f"({_INCIDENT_COUNTS}), but production holds the publication this run downloaded "
            "(content 04e33689746a6607), so the two reads differ by the feed's own movement "
            "between them and a cold start would load the schedule production already holds"
        ),
        "witness-gate": (
            f"{_by_the_stop} trains run to, {_BY_THE_STOP_WITNESS}, and the app's gate refuses "
            "that publication (njt-static), so a cold start would serve no NJ Transit: wait "
            "for one it accepts"
        ),
        "witness-another-generation": (
            f"{_ONE_STOP_SHORT_IN_STEP}; production's last poll read its schedule as not the "
            f"one NJ Transit's trains run to, {_BY_THE_STOP_WITNESS}, but production's counts "
            "were decoded under another generation than the one it now holds, a swap since "
            "its last poll, so they describe a schedule it no longer holds: read again after "
            "the next poll"
        ),
        "witness-one-publication": (
            f"{_ONE_STOP_SHORT_IN_STEP}; production's last poll read its schedule as not the "
            f"one NJ Transit's trains run to, {_BY_THE_STOP_WITNESS}, but production holds the "
            "publication this run downloaded (content 04e33689746a6607), so the two reads "
            "differ by the feed's own movement between them and a cold start would load the "
            "schedule production already holds"
        ),
        "witness-own-past": (
            f"{_ONE_STOP_SHORT_IN_STEP}; NJ Transit's realtime feed is at odds with its own "
            "schedule, so a cold start would load a schedule the trains are not on either: the "
            "stop witness (42 trips call at a stop id production's schedule lacks, 8 of 1090 "
            "measured pairs above 250 km/h; 42 trips and 8 of 1130 pairs against the schedule "
            "this run downloaded)"
        ),
        "witness-own-cannot-say": (
            f"{_ONE_STOP_SHORT_IN_STEP}; production past the code's threshold by the stop "
            "witness (42 trips call at a stop id production's schedule lacks, 8 of 1090 "
            "measured pairs above 250 km/h; 0 trips and 4 of 4 pairs against the schedule this "
            "run downloaded); this run has nothing to set beside it (its own stop witness "
            f"cannot say: it would neither start a stop run in the app nor end one), "
            f"{_CANNOT_SAY_WHICH}"
        ),
    }
    rows = _the_warn_rows()
    assert [row for row, _ in rows] == list(expected)
    for row, line in rows:
        assert (line.status, line.detail) == (cm.WARN, expected[row]), row
        _assert_instructs_nothing(line)
        assert "vouch" not in line.detail, row


# Every function and constant production:njt-schedule's detail is made of, and the health
# note's and the alarm line's: the text the monitor can emit for the line, read off its
# source so a clause no test reaches is read too.
_SCHEDULE_TEXT_SOURCES = (
    "_check_production_njt_schedule",
    "_miss_named",
    "_stop_named",
    "_judge_production_witnesses",
    "_vouches",
    "_same_publication",
    "_judge_production_njt_schedule",
    "_refresh_did_not_take",
    "_fail_times",
    "_ANOTHER_GENERATION",
    "_VOUCHES",
    "_DOES_NOT_VOUCH",
    "_SCHEDULE_WITNESSES",
    "alarm_line",
)


def _emitted_strings(node):
    """The string constants under `node`, f-strings' literal parts included, docstrings left
    out: a docstring is read by the code's reader, never printed."""
    docstrings = set()
    for inner in ast.walk(node):
        body = getattr(inner, "body", None)
        if (
            isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and body
            and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
        ):
            docstrings.add(id(body[0].value))
    return [
        inner.value
        for inner in ast.walk(node)
        if isinstance(inner, ast.Constant)
        and isinstance(inner.value, str)
        and id(inner) not in docstrings
    ]


def test_nothing_production_njt_schedule_can_emit_speaks_of_a_licence():
    """Ruling L's item 2: no clause of production:njt-schedule, the job summary's alarm line,
    the push's text or /healthz's note uses the words licence, licenses or licensing, or
    tells the reader to redeploy. Asked three ways: of every string the line's functions and
    constants hold (so a row no test reaches is read too) and of the module's note on the two
    NJ Transit refresh codes; of every row the tests above read, through the alarm line and
    the push's own text; and of the health line that carries the note."""
    tree = ast.parse(Path(cm.__file__).read_text(encoding="utf-8"))
    found = {}
    for node in tree.body:
        names = []
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = [node.name]
        elif isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names = [node.target.id]
        for name in names:
            if name in _SCHEDULE_TEXT_SOURCES:
                found[name] = _emitted_strings(node)
    assert set(found) == set(_SCHEDULE_TEXT_SOURCES)
    for name, strings in found.items():
        for text in strings:
            assert "licen" not in text.lower() and "redeploy" not in text.lower(), (name, text)
    for code in ("njt-schedule-behind", "static-refresh-failing"):
        note = cm._HEALTH_CODE_NOTES[code].lower()
        assert "licen" not in note and "redeploy" not in note, code
    for code, note in cm._HEALTH_CODE_NOTES.items():
        assert "licen" not in note.lower(), code

    lines = [line for _, line in _the_warn_rows()]
    lines += [
        _five_of_ten_line(_decode_of_five(0)),
        _five_of_ten_line(_decode_of_five(5)),
        _five_of_ten_line(None, static_archives={}),
        _five_of_ten_line(_decode_of_five(0), static_archives={}),
        _schedule_line(_fresh(86), own=_witness_counts(), njt_feeds=_ONE_STOP_SHORT),
        _schedule_line(
            _fresh(86),
            own=_witness_counts(missed=3),
            njt_feeds=_ONE_STOP_SHORT,
            static_archives=_refreshed(),
        ),
        _schedule_line(_fresh(86), own=_OWN_ONE_STOP_SHORT, njt_feeds=_witnessed(missed=10)),
        # Ruling N's clauses (Claude's sixth pass on PR #165): one call at an absent stop id
        # on either arm, the stop witness past by its share of fast pairs alone, and the
        # stop arm and the monitor's own addition both printing (Hoboken's 36).
        _schedule_line(
            _fresh(86),
            own=_OWN_ONE_CALL,
            njt_feeds=_witnessed(**_PROD_MISS),
            static_archives=_refreshed(),
        ),
        _five_of_ten_line(_FIVE_WITH_ONE_CALL),
        _schedule_line(
            _fresh(86),
            own=_OWN_FAST_PAIRS_ONLY,
            njt_feeds=_witnessed(**_PROD_MISS),
            static_archives=_refreshed(),
        ),
        _five_of_ten_line(_FIVE_FAST_PAIRS_ONLY),
        _schedule_line(
            _fresh(86),
            own=_witness_counts(absent_stop_trips=36, absent_stop_calls=36, measured_pairs=1094),
            njt_feeds=_witnessed(**_PROD_MISS),
            static_archives=_refreshed(),
        ),
        _schedule_line(_fresh(45, 41), njt_feeds=_njt_feeds(44, 40)),
        _schedule_line(_fresh(86, 41), own=_witness_counts(), njt_feeds=_witnessed(**_PROD_MISS)),
        _schedule_line(None, njt_feeds=_njt_feeds(37, 37)),
        _schedule_line(None, own=None, njt_feeds=_witnessed(**_PROD_MISS, **_PROD_STOP)),
    ]
    statuses = {line.status for line in lines}
    assert statuses == {cm.FAIL, cm.WARN}
    for line in lines:
        _assert_instructs_nothing(line)
    fails = [line for line in lines if line.status == cm.FAIL]
    verdict = cm.upstream_only(fails, None, {}, 1000.0)
    pushed = mp.push_payload(
        mp.read_push_file("push.json", lambda _path: cm.push_file_body(fails, verdict)),
        _RUN_495_URL,
        mp.MODE_FAIL,
    )
    for text in (pushed["title"], pushed["message"], cm.alarm_line(lines, verdict)):
        assert "licen" not in text.lower() and "redeploy" not in text.lower(), text
    health = _schedule_health_line("njt-schedule-behind")
    assert "licen" not in health.detail.lower() and "redeploy" not in health.detail.lower()


# Two content digests the committed fixtures give, as archive_content_digest computes them:
# the committed njt_gtfs as _committed_archive builds it, and that archive with Meadowlands.
_COMMITTED_CONTENT = "04e33689746a6607bf427b918cee69bc71c21e9e82f07f59730c984be6590b0d"
_MEADOWLANDS_CONTENT = "c4d808ce3f8add0de629bfdeda54623d4615dd38a7b6593212b31c9310f8bb5d"


def test_one_publication_on_both_sides_warns(monkeypatch):
    """Item 2, its reproduction through run_all. Production and this run hold ONE schedule:
    the committed njt_gtfs plus Meadowlands, which no scheduled trip calls at, and production
    publishes its content. Production's sample caught six event trains calling there, past
    the stop witness's threshold.

    This run reading the same six is NJ Transit at odds with itself, a WARN. This run reading
    a moment later, the six gone, was a FAIL, and a cold start then would have spent a mint
    to load the schedule production already holds: its download's content, the one
    njt-static prints, is production's generation.content, so the line is a WARN. Against a
    production that publishes no content the same reads still FAIL, printing the content."""
    import njt_generations

    archive = _committed_archive(_MEADOWLANDS)
    held = njt_generations.from_parse(cm.njt_static._parse_zip(io.BytesIO(archive)))
    capture = (FIX / "njt_tu.pb").read_bytes()
    sample = _with_event_trains(capture, "81", 6)
    report, counts = _read_under(held, sample)
    holding = _njt_refresh(
        generation={"promoted_at": _PROMOTED_AT, "content": _MEADOWLANDS_CONTENT}
    )

    def production(static_archives=holding):
        # A fresh one for each run: its /api/status is a list each run consumes.
        return _healthy_prod(njt_feeds=_served(report, counts), static_archives=static_archives)

    same, _ = _run_all_logged(
        monkeypatch, archive=archive, body=sample, production=production(), now=_NJT_CAPTURE_NOW
    )
    assert f"content={_MEADOWLANDS_CONTENT} " in same["njt-static"].identity
    line = same["production:njt-schedule"]
    assert (line.status, line.detail) == (
        cm.WARN,
        "0 of 86 checked trips contradict the schedule's train number (86 joined, 0 with no "
        "identity, 0 repeated); NJ Transit's realtime feed is at odds with its own schedule, "
        "so a cold start would load a schedule the trains are not on either: the stop witness (6 "
        "trips call at a stop id production's schedule lacks, 8 of 1130 measured pairs above "
        "250 km/h; 6 trips and 8 of 1130 pairs against the schedule this run downloaded)",
    )

    later, _ = _run_all_logged(
        monkeypatch, archive=archive, body=capture, production=production(), now=_NJT_CAPTURE_NOW
    )
    line = later["production:njt-schedule"]
    assert (line.status, line.detail) == (
        cm.WARN,
        "0 of 86 checked trips contradict the schedule's train number (86 joined, 0 with no "
        "identity, 0 repeated); production's last poll read its schedule as not the one NJ "
        "Transit's trains run to, by the stop witness (6 trips call at a stop id production's "
        "schedule lacks, 8 of 1130 measured pairs above 250 km/h; 0 trips and 8 of 1130 pairs "
        "against the schedule this run downloaded), but production holds the publication this "
        "run downloaded (content c4d808ce3f8add0d), so the two reads differ by the feed's own "
        "movement between them and a cold start would load the schedule production already "
        "holds",
    )
    _assert_instructs_nothing(line)
    assert "promoted at" not in line.detail

    fails, _ = _run_all_logged(
        monkeypatch,
        archive=archive,
        body=capture,
        production=production(_refreshed()),
        now=_NJT_CAPTURE_NOW,
    )
    line = fails["production:njt-schedule"]
    assert line.status == cm.FAIL
    assert line.detail.endswith(
        "; the download's content is c4d808ce3f8add0d and the generation's is not published"
    )


def test_one_publication_turns_either_arms_fail_into_a_warn():
    """Item 2 (a): equal contents downgrade the mismatch arm's FAIL as they do the witness
    arm's, each a WARN, with no instant in it."""
    mismatch = _schedule_line(
        _fresh(51),
        njt_feeds=_njt_feeds(37, 37),
        static_archives=_holding(_COMMITTED_CONTENT),
        content=_COMMITTED_CONTENT,
    )
    assert (mismatch.status, mismatch.detail) == (
        cm.WARN,
        "production's last poll read its schedule as behind NJ Transit's publication (37 of 37 "
        "checked trips contradict the schedule's train number (38 joined, 0 with no identity, "
        "0 repeated); 0 of 51 against the schedule this run downloaded), but production holds "
        "the publication this run downloaded (content 04e33689746a6607), so the two reads "
        "differ by the feed's own movement between them and a cold start would load the schedule "
        "production already holds",
    )
    witness = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_witnessed(**_PROD_MISS),
        static_archives=_holding(_COMMITTED_CONTENT),
        content=_COMMITTED_CONTENT,
    )
    assert (witness.status, witness.detail) == (
        cm.WARN,
        f"{_IN_STEP}; production's last poll read its schedule as not the one NJ Transit's "
        "trains run to, by the MISS witness (86 of 90 running trains carry a trip id "
        "production's schedule lacks and are not marked ADDED; 0 of 90 against the schedule "
        "this run downloaded), but production holds the publication this run downloaded "
        "(content 04e33689746a6607), so the two reads differ by the feed's own movement "
        "between them and a cold start would load the schedule production already holds",
    )
    for line in (mismatch, witness):
        _assert_instructs_nothing(line)
        assert "promoted at" not in line.detail


# A FAIL's two instants and two contents, this run's download of the committed
# schedule beside a production holding another publication.
_TWO_PUBLICATIONS = (
    "; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and production's "
    "generation was promoted at 2026-12-09T20:33:20+00:00; the download's content is "
    "04e33689746a6607 and the generation's is c4d808ce3f8add0d"
)


def test_two_publications_leave_each_fail_and_print_both_contents():
    """Item 2 (b): contents that differ are two publications, so each arm's FAIL stands, and
    names the two contents beside the two instants, the first 16 hex digits of each."""
    mismatch = _schedule_line(
        _fresh(51),
        njt_feeds=_njt_feeds(37, 37),
        static_archives=_holding(_MEADOWLANDS_CONTENT),
        content=_COMMITTED_CONTENT,
    )
    assert (mismatch.status, mismatch.detail) == (
        cm.FAIL,
        _INCIDENT_FAIL + _TWO_PUBLICATIONS,
    )
    witness = _schedule_line(
        _fresh(86),
        own=_witness_counts(),
        njt_feeds=_witnessed(**_PROD_MISS),
        static_archives=_holding(_MEADOWLANDS_CONTENT),
        content=_COMMITTED_CONTENT,
    )
    assert (witness.status, witness.detail) == (
        cm.FAIL,
        f"{_IN_STEP}; the refresh did not take: production's schedule is not the one NJ "
        "Transit's trains run to, by the MISS witness (86 of 90 running trains carry a trip id "
        "production's schedule lacks and are not marked ADDED; 0 of 90 against the schedule "
        "this run downloaded), and static_archives.njt reads last_check unchanged at "
        "2025-12-10T20:33:19+00:00, no error; this run vouches for its download"
        + _TWO_PUBLICATIONS,
    )


@pytest.mark.parametrize(
    "held,printed",
    [
        ("absent", "not published"),
        (None, "not published"),
        (_MEADOWLANDS_CONTENT.upper(), "unreadable"),
        ("[x](https://evil.example)", "unreadable"),
        ("0f22be6c", "unreadable"),
        ("c4d808ce3f8add0\nd", "unreadable"),
        (7, "unreadable"),
        ([_MEADOWLANDS_CONTENT], "unreadable"),
        # Sixteen lowercase hex digits and then anything: only the sixteen are printed.
        ("c4d808ce3f8add0d**x**", "c4d808ce3f8add0d"),
    ],
    ids=[
        "absent",
        "null",
        "upper-case",
        "markdown",
        "eight-digits",
        "a-newline-inside-the-sixteen",
        "a-number",
        "a-list",
        "sixteen-then-markdown",
    ],
)
def test_production_content_is_printed_only_as_sixteen_hex_digits(held, printed):
    """Production's generation.content comes off the wire and into the job summary, which
    renders markdown, so it is printed only as 16 lowercase hex digits: "not published" where
    production carries none, "unreadable" where it carries anything else. None of these is
    this run's content, so each FAIL stands."""
    line = _schedule_line(
        _fresh(51),
        njt_feeds=_njt_feeds(37, 37),
        static_archives=_holding(held),
        content=_COMMITTED_CONTENT,
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        f"{_INCIDENT_FAIL}; this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-09T20:33:20+00:00; the download's content is 04e33689746a6607 and the "
        f"generation's is {printed}",
    )


# The WARN each row gives on the incident's mismatch counts, after "production's last poll
# read its schedule as behind NJ Transit's publication (" or the gate's own opening.
_INCIDENT_COUNTS = (
    "37 of 37 checked trips contradict the schedule's train number (38 joined, 0 with no "
    "identity, 0 repeated); 0 of 51 against the schedule this run downloaded"
)


def test_the_mismatch_arms_rows_are_asked_in_order():
    """Item 2 (c), the mismatch arm's three rows: where two apply the first names itself. The
    gate refusing the download comes before one publication, and production's counts of
    another generation come before it too."""
    gate_first = _schedule_line(
        _fresh(51),
        refused=True,
        njt_feeds=_decoded_under(_njt_feeds(37, 37), _MEADOWLANDS_CONTENT),
        static_archives=_holding(_COMMITTED_CONTENT),
        content=_COMMITTED_CONTENT,
    )
    assert (gate_first.status, gate_first.detail) == (
        cm.WARN,
        "production's schedule is behind NJ Transit's publication, and the app's gate refuses "
        "that publication (njt-static), so a cold start would serve no NJ Transit: wait for one "
        f"it accepts ({_INCIDENT_COUNTS})",
    )
    generation_first = _schedule_line(
        _fresh(51),
        njt_feeds=_decoded_under(_njt_feeds(37, 37), _MEADOWLANDS_CONTENT),
        static_archives=_holding(_COMMITTED_CONTENT),
        content=_COMMITTED_CONTENT,
    )
    assert (generation_first.status, generation_first.detail) == (
        cm.WARN,
        "production's last poll read its schedule as behind NJ Transit's publication "
        f"({_INCIDENT_COUNTS}), but {_ANOTHER_GENERATION}",
    )


def test_the_witness_arms_rows_are_asked_in_order():
    """Item 2 (c), the witness arm's three rows, on _ONE_STOP_SHORT beside a run whose own
    read misses three (the interlock's hold): where two or more apply the first names itself.
    The gate, then another generation, then one publication, and with none of them the FAIL,
    whose opening says this run does not vouch: since ruling L (Claude's fifth pass on PR
    #165, item 2 (c)) the interlock is no row, and its WARN is gone."""
    held_back = {"own": _witness_counts(missed=3), "static_archives": _holding(_COMMITTED_CONTENT)}
    gate = _schedule_line(
        _fresh(86),
        refused=True,
        njt_feeds={**_ONE_STOP_SHORT, "generation": _MEADOWLANDS_CONTENT},
        content=_COMMITTED_CONTENT,
        **held_back,
    )
    assert (gate.status, gate.detail) == (
        cm.WARN,
        f"{_ONE_STOP_SHORT_IN_STEP}; production's schedule is not the one NJ Transit's trains "
        f"run to, {_BY_THE_STOP_WITNESS}, and the app's gate refuses that publication "
        "(njt-static), so a cold start would serve no NJ Transit: wait for one it accepts",
    )
    generation = _schedule_line(
        _fresh(86),
        njt_feeds={**_ONE_STOP_SHORT, "generation": _MEADOWLANDS_CONTENT},
        content=_COMMITTED_CONTENT,
        **held_back,
    )
    assert (generation.status, generation.detail) == (
        cm.WARN,
        f"{_ONE_STOP_SHORT_IN_STEP}; production's last poll read its schedule as not the one "
        f"NJ Transit's trains run to, {_BY_THE_STOP_WITNESS}, but {_ANOTHER_GENERATION}",
    )
    publication = _schedule_line(
        _fresh(86), njt_feeds=_ONE_STOP_SHORT, content=_COMMITTED_CONTENT, **held_back
    )
    assert (publication.status, publication.detail) == (
        cm.WARN,
        f"{_ONE_STOP_SHORT_IN_STEP}; production's last poll read its schedule as not the one "
        f"NJ Transit's trains run to, {_BY_THE_STOP_WITNESS}, but production holds the "
        "publication this run downloaded (content 04e33689746a6607), so the two reads differ "
        "by the feed's own movement between them and a cold start would load the schedule "
        "production already holds",
    )
    unvouched = _schedule_line(
        _fresh(86), njt_feeds=_ONE_STOP_SHORT, content=_MEADOWLANDS_CONTENT, **held_back
    )
    assert (unvouched.status, unvouched.detail) == (
        cm.FAIL,
        f"{_ONE_STOP_SHORT_IN_STEP}; the refresh did not take: production's schedule is not the "
        f"one NJ Transit's trains run to, {_BY_THE_STOP_WITNESS}, and static_archives.njt reads "
        "last_check unchanged at 2025-12-10T20:33:19+00:00, no error; this run does not vouch "
        "for its download: it lacks the trip ids of 3 running trains not marked ADDED, 3 or "
        "more; this run's NJ Transit download completed at 2026-12-10T02:38:30+00:00 and "
        "production's generation was promoted at 2026-12-09T20:33:20+00:00; the download's "
        "content is c4d808ce3f8add0d and the generation's is 04e33689746a6607",
    )


def test_the_printed_instant_is_floored_before_it_is_converted():
    """Item 4: fromtimestamp rounds a fraction to the microsecond, so a download a fraction
    of a microsecond short of a whole second printed as the next second, the one a promotion
    on that whole second prints, and a promotion after the download read as in its second.
    The whole second is taken first, then converted: 02:38:30 and 02:38:31."""
    assert cm._utc_second(1796870310.9999998) == "2026-12-10T02:38:30+00:00"
    assert cm._utc_second(1796870311.0, up=True) == "2026-12-10T02:38:31+00:00"
    line = _schedule_line(
        _fresh(51),
        njt_feeds=_njt_feeds(37, 37),
        static_archives=_njt_refresh(generation={"promoted_at": 1796870311.0}),
        downloaded_at=1796870310.9999998,
    )
    assert (line.status, line.detail) == (
        cm.FAIL,
        f"{_INCIDENT_FAIL}; this run's NJ Transit download completed at "
        "2026-12-10T02:38:30+00:00 and production's generation was promoted at "
        "2026-12-10T02:38:31+00:00" + _NO_CONTENTS,
    )


# ---------------------------------------------------------------------------
# static-refresh-failing (Release 2, Step 2; the design's Q4, 4.6), and since Step 4b any of
# six archives' ("Open at the build", item 68)
# ---------------------------------------------------------------------------

# The code's note, pinned as a literal for the reason _SCHEDULE_BEHIND_NOTE is.
_REFRESH_FAILING_NOTE = (
    "production's refresh of one or more of its six static archives (the subway's, the LIRR's, "
    "Metro-North's, PATH's, the ferry's and NJ Transit's) is failing, by any of three arms: "
    "failures, three refused or failed checks in a row; age, no good check for three of the "
    "archive's own timer periods (3 h for a public archive, 18 h for NJ Transit, whose time "
    "under a mint hold is left out); expired, NJ Transit's alone, the schedule it holds is past "
    "its last service day (read /api/status static_archives: each archive's refresh_failing "
    "names its arms, beside last_check, last_refresh_error, consecutive_failures and "
    "last_good_at, and NJ Transit's generation.service_through); a held-back check is a good "
    "check and raises nothing here; a WARN in a run whose own static lines refused or could not "
    "download every archive it is raised for, which those lines FAIL"
)
_REFUSED_CLAUSE = (
    "static-refresh-failing is a WARN in this run, whose njt-static line refused its download"
)


def _run_all_beside_healthz(monkeypatch, case, *codes):
    """run_all over a production whose /healthz reports `codes` and which publishes no
    static_archives, NJ Transit's archive as
    test_run_all_hands_its_own_decode_to_the_schedule_check builds it for `case`, and every
    public archive's download failing. Returns what _run_all_and_reading does."""
    production = _healthy_prod(health=_healthz_json(degraded=list(codes)))
    archive = {
        "refused": _njt_zip(**{"trips.txt": _NJT_THIRTY_TRIPS}, last_service="20260101"),
        "monitor-only FAIL": _njt_zip(
            **{
                "trips.txt": _NJT_THIRTY_TRIPS,
                "stops.txt": _NJT_STOPS + _NJT_IDENTITY.replace("109,NY,", "109,NYP,"),
            }
        ),
    }.get(case, _njt_zip(**{"trips.txt": _NJT_THIRTY_TRIPS}))
    return _run_all_and_reading(
        monkeypatch, {"njt": archive}, production, attempt="2" if case == "re-run" else "1"
    )


def _run_all_and_reading(monkeypatch, archives, production, *, attempt="1", token=None):
    """run_all with `archives` (static_archives' keys to bytes) as what this run downloads,
    the download of any archive left out answering 500, and getToken answering `token` where
    one is given. Returns the lines by name and the HealthReading production:healthz handed
    the alarm's verdict, caught on its way into upstream_only, the one place run_all passes
    it."""
    urls = {
        "subway": cm.static_data.SUBWAY_GTFS_URL,
        "railroad_LIRR": cm.railroad_static.RAILROAD_STATIC_URLS["LIRR"],
        "railroad_MNR": cm.railroad_static.RAILROAD_STATIC_URLS["MNR"],
        "path": cm.path_static.PATH_STATIC_URL,
        "ferry": cm.ferry_static.FERRY_STATIC_URL,
        "njt": cm.njt_static.NJT_STATIC_URL,
    }
    served = {urls[archive]: body for archive, body in archives.items()}

    def fetch(url, headers=None, params=None, files=None):
        if url == cm.njt_auth.NJT_TOKEN_URL:
            return cm.FetchResult(200, _njt_token()) if token is None else token
        if url in served:
            return cm.FetchResult(200, served[url])
        if url == cm.njt_feed.NJT_TU_URL:
            return cm.FetchResult(200, _njt_tu(header_ts=NJT_RT_NOW))
        if url == cm.njt_feed.NJT_ALERTS_URL:
            return cm.FetchResult(200, _rt_feed())
        if url.startswith(_PROD_BASE):
            return production(url, headers, params, files)
        return cm.FetchResult(500, b"")

    readings = []
    real = cm.upstream_only

    def spy(results, reading, upstream, now):
        readings.append(reading)
        return real(results, reading, upstream, now)

    monkeypatch.setattr(cm, "upstream_only", spy)
    results, _verdict = cm._run_all(
        fetch,
        NO_SLEEP,
        NJT_RT_NOW,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_STATUS_URL": _PROD_BASE,
            "GITHUB_EVENT_NAME": "schedule",
            "GITHUB_RUN_ATTEMPT": attempt,
        },
    )
    (reading,) = readings
    return {r.name: r for r in results}, reading


def test_the_refresh_code_is_watched_last_and_warns_only_beside_a_refused_download():
    """On the roster (the mirror test holds it to models), last, never gating, and the one
    code that is a WARN in one case only: the code WARN in every run is _WARN_HEALTH_CODES'
    pair, pinned by name elsewhere."""
    import models

    assert cm.PRODUCTION_HEALTH_CODES[-1] == "static-refresh-failing"
    assert "static-refresh-failing" not in models.HEALTH_GATING_CODES
    assert "static-refresh-failing" not in cm._WARN_HEALTH_CODES
    assert cm._WARN_WHEN_NJT_REFUSED == ("static-refresh-failing",)
    assert cm._HEALTH_CODE_NOTES["static-refresh-failing"] == _REFRESH_FAILING_NOTE


@pytest.mark.parametrize(
    "case,static",
    [
        ("clean", "PASS"),
        # njt-static FAILs on a check of the monitor's own over a publication the app's gate
        # accepts: nothing refused it, so the refresh failing is production's to answer.
        ("monitor-only FAIL", "FAIL"),
        # A re-run mints nothing and so downloads nothing to have refused.
        ("re-run", "WARN"),
    ],
)
def test_the_refresh_code_fails_the_run_beside_a_download_nothing_refused(
    monkeypatch, case, static
):
    """THE CODE'S USUAL VERDICT (Q4): production's refresh cannot complete its checks, and
    this run's own NJ Transit line has not seen a publication the app would refuse, so the
    line FAILs, says what the code means, and hands the verdict the code as failing."""
    lines, reading = _run_all_beside_healthz(monkeypatch, case, "static-refresh-failing")
    assert lines["njt-static"].status == static
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        "degraded: static-refresh-failing; " + _REFRESH_FAILING_NOTE,
    )
    assert reading.failing == ("static-refresh-failing",)


def test_the_refresh_code_warns_in_a_run_whose_njt_static_line_refused_its_download(monkeypatch):
    """MUTATION 10's CASE (the design's 6.2): the refresh's checks refuse what the app's gate
    refuses, this run has seen why, and njt-static is the line that FAILs it. So
    production:healthz WARNs, says why with its clause, and the code is not among the
    failing ones the alarm's verdict reads."""
    lines, reading = _run_all_beside_healthz(monkeypatch, "refused", "static-refresh-failing")
    assert lines["njt-static"].status == cm.FAIL
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.WARN,
        "degraded: static-refresh-failing; " + _REFRESH_FAILING_NOTE + "; " + _REFUSED_CLAUSE,
    )
    assert reading.failing == ()


# THE SIX ARCHIVES (Step 4b), each with the line of this run that downloads it, by hand.
_REFRESHED = (
    ("subway", "subway-static"),
    ("railroad_LIRR", "railroad-static"),
    ("railroad_MNR", "railroad-static"),
    ("path", "path-static"),
    ("ferry", "ferry-static"),
    ("njt", "njt-static"),
)


def _download(archive, how="taken"):
    """What this run downloads of `archive`: "taken", a publication the app's gate accepts and
    the run's own line passes; "refused", one the app's gate refuses; "reported", one the gate
    accepts and the line WARNs or FAILs on for a reason of its own (a member that draws or
    indexes nothing, a floor, an end date)."""
    not_utf8 = b"trip_id,route_id\nT1,1\nT\xff2,1\n"
    if archive == "subway":
        members = _subway_members(120)
        if how == "refused":
            members["trips.txt"] += b"1,wk,T\xff2\n"
        if how == "reported":
            members["shapes.txt"] = _SUBWAY_SHAPES_COLS
        return _zip_bytes(members)
    if archive == "railroad_LIRR":
        indexless = {"stop_times.txt": b"trip_id,stop_id,stop_sequence\n"}
        changed = {"refused": {"trips.txt": not_utf8}, "reported": indexless}
        return _railroad_zip(240, **changed.get(how, {}))
    if archive == "railroad_MNR":
        changed = {"trips.txt": not_utf8} if how == "refused" else {}
        return _railroad_zip(3 if how == "reported" else 120, **changed)
    if archive == "path":
        members = _fixture_txt_members("path_gtfs")
        if how == "refused":
            members["routes.txt"] = members["routes.txt"].split(b"\n")[0] + b"\n"
        if how == "reported":
            members["feed_info.txt"] = b"feed_end_date\n20260601\n"
        return _zip_bytes(members)
    if archive == "ferry":
        members = _ferry_members_with_stop_times()
        if how == "reported":
            members["feed_info.txt"] = b"feed_end_date\n20260101\n"
        body = _zip_bytes(members)
        return damaged_stream(body, "trips.txt") if how == "refused" else body
    changed = {"trips.txt": _NJT_THIRTY_TRIPS}
    if how == "reported":
        changed["shapes.txt"] = _NJT_SHAPES.split("\n")[0] + "\n"
    last = "20260101" if how == "refused" else "20270501"
    return _njt_zip(last_service=last, **changed)


def _refreshed_archives(**failing):
    """static_archives as a Step 4b production serves it: each of the six entries carrying
    refresh_failing, [] unless `failing` names its arms."""
    return {
        archive: {"last_check": "unchanged", "refresh_failing": failing.get(archive, [])}
        for archive, _line in _REFRESHED
    }


def _run_beside_refreshes(
    monkeypatch, static_archives, *codes, untaken=(), token=None, attempt="1", **how
):
    """run_all beside a production whose /healthz reports `codes`, static-refresh-failing
    where none is given, and whose static_archives is `static_archives`: this run downloads
    every archive as _download builds it, `how` naming those not "taken", but for the ones in
    `untaken`, whose downloads fail."""
    archives = {
        archive: _download(archive, how.get(archive, "taken"))
        for archive, _line in _REFRESHED
        if archive not in untaken
    }
    production = _healthy_prod(
        health=_healthz_json(degraded=list(codes) or ["static-refresh-failing"]),
        static_archives=static_archives,
    )
    return _run_all_and_reading(monkeypatch, archives, production, token=token, attempt=attempt)


# The line's detail up to the archives it names, and the words its WARN opens with.
_FAILING_REFRESH = "degraded: static-refresh-failing; " + _REFRESH_FAILING_NOTE


def _raised_for(raised: str) -> str:
    """The line's detail where /api/status names whose refresh is failing: the names first."""
    return (
        f"degraded: static-refresh-failing; static-refresh-failing raised for {raised}; "
        f"{_REFRESH_FAILING_NOTE}"
    )


_WARNED_REFRESH = "static-refresh-failing is a WARN in this run, whose "


def test_the_archives_and_the_arms_the_monitor_names_are_the_apps():
    """The two closed sets, by hand and held to the app: static_archives' keys, each beside
    the line that downloads it, and the arms its refresh_failing can name, asked of the
    functions that answer them. And the numbers the note gives: three checks, and three of
    each timer's periods."""
    from types import SimpleNamespace

    import static_generations
    import static_refresh

    assert tuple(cm._REFRESHED_ARCHIVES.items()) == _REFRESHED
    assert tuple(cm._REFRESHED_ARCHIVES) == (*static_generations.ARCHIVES, static_refresh.NJT)
    past = SimpleNamespace(identity=SimpleNamespace(service_through="20260101"))
    record = static_refresh.ArchiveRefresh(
        last_check="failed", consecutive_failures=3, last_good_at=0.0
    )
    njt = static_refresh.refresh_failing_arms(record, past, now=NJT_RT_NOW)
    assert cm._REFRESH_ARMS == njt == ("failures", "age", "expired")
    public = static_refresh.public_failing_arms(record, past, now=NJT_RT_NOW)
    assert public == ("failures", "age")
    assert static_refresh.FAILING_AFTER_CHECKS == 3
    assert static_refresh.FAILING_AFTER_PERIODS * static_refresh.PUBLIC_PERIOD_S == 3 * 3600
    assert static_refresh.FAILING_AFTER_PERIODS * static_refresh.NJT_PERIOD_S == 18 * 3600


@pytest.mark.parametrize("why", ["refused", "could not download"])
@pytest.mark.parametrize("archive,line", _REFRESHED)
def test_a_failing_refresh_of_an_archive_this_run_did_not_take_warns(
    monkeypatch, archive, line, why
):
    """ITEM 68's WARN, for each of the six: the one archive whose refresh is failing is one
    this run's own line refused with the app's gate, or could not download, and took the other
    five. production:healthz names it and its arm and WARNs, naming the line that FAILs the
    run, and the code is not among the failing ones the alarm's verdict reads."""
    lines, reading = _run_beside_refreshes(
        monkeypatch,
        _refreshed_archives(**{archive: ["failures"]}),
        untaken=() if why == "refused" else (archive,),
        **({archive: "refused"} if why == "refused" else {}),
    )
    assert [
        name for name in lines if name.endswith("-static") and lines[name].status == "FAIL"
    ] == [line]
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.WARN,
        _raised_for(f"{archive} (failures)") + "; "
        f"{_WARNED_REFRESH}{line} line refused or could not download it",
    )
    assert reading.failing == ()


@pytest.mark.parametrize("others", ["refused", "could not download"])
@pytest.mark.parametrize("archive,line", _REFRESHED)
def test_a_failing_refresh_of_an_archive_this_run_took_fails(monkeypatch, archive, line, others):
    """THE FAIL ITEM 68 KEEPS, for each of the six: this run took the failing archive, and
    refused or could not download EVERY OTHER ONE, none of which is failing. What the run saw
    of the others explains nothing, so the line FAILs and names the one."""
    rest = [other for other, _line in _REFRESHED if other != archive]
    lines, reading = _run_beside_refreshes(
        monkeypatch,
        _refreshed_archives(**{archive: ["failures"]}),
        untaken=() if others == "refused" else rest,
        **(dict.fromkeys(rest, "refused") if others == "refused" else {}),
    )
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        _raised_for(f"{archive} (failures)"),
    )
    assert reading.failing == ("static-refresh-failing",)


@pytest.mark.parametrize(
    "archive,line,status,reason",
    [
        ("subway", "subway-static", "WARN", "shapes.txt draws no route lines"),
        ("railroad_LIRR", "railroad-static", "WARN", "builds no routes-per-station index"),
        ("railroad_MNR", "railroad-static", "FAIL", "MNR only 3 stops (< 20)"),
        ("path", "path-static", "WARN", "feed_end_date 20260601 is in the past (acknowledged"),
        ("ferry", "ferry-static", "FAIL", "feed_end_date 20260101 is in the past"),
        ("njt", "njt-static", "WARN", "shapes.txt draws no route lines"),
    ],
)
def test_a_static_line_that_reports_without_refusing_excuses_no_refresh(
    monkeypatch, archive, line, status, reason
):
    """A line WARNs or FAILs for reasons of the monitor's own (a member the app serves
    without, a floor, an end date) over a publication the app's gate accepts. Nothing refused
    it, so a refresh of it that fails is production's to answer for, and the line FAILs."""
    lines, reading = _run_beside_refreshes(
        monkeypatch, _refreshed_archives(**{archive: ["age"]}), **{archive: "reported"}
    )
    assert lines[line].status == status
    assert reason in lines[line].detail
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        _raised_for(f"{archive} (age)"),
    )
    assert reading.failing == ("static-refresh-failing",)


@pytest.mark.parametrize("why", ["refused", "could not download"])
def test_one_railroads_download_does_not_excuse_the_others_refresh(monkeypatch, why):
    """railroad-static is one line over two archives, and the rule is per archive: this run
    did not take the LIRR's, so that line FAILs, and Metro-North's, whose refresh is the one
    failing, it took. The FAIL stays."""
    lines, reading = _run_beside_refreshes(
        monkeypatch,
        _refreshed_archives(railroad_MNR=["failures"]),
        untaken=() if why == "refused" else ("railroad_LIRR",),
        **({"railroad_LIRR": "refused"} if why == "refused" else {}),
    )
    assert lines["railroad-static"].status == cm.FAIL
    assert lines["railroad-static"].detail.startswith("LIRR ")
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        _raised_for("railroad_MNR (failures)"),
    )
    assert reading.failing == ("static-refresh-failing",)


@pytest.mark.parametrize(
    "failing,taken_ill,raised,clause",
    [
        # One of the two was taken: the FAIL, with both named.
        (
            {"subway": ["failures", "age"], "path": ["failures"]},
            {"subway": "refused"},
            "subway (failures and age), path (failures)",
            None,
        ),
        # Both refused: the WARN, naming both lines.
        (
            {"subway": ["failures", "age"], "path": ["failures"]},
            {"subway": "refused", "path": "refused"},
            "subway (failures and age), path (failures)",
            "subway-static and path-static lines refused or could not download them",
        ),
        # Both railroads: one line, two archives.
        (
            {"railroad_LIRR": ["age"], "railroad_MNR": ["age"]},
            {"railroad_LIRR": "refused", "railroad_MNR": "refused"},
            "railroad_LIRR (age), railroad_MNR (age)",
            "railroad-static line refused or could not download them",
        ),
        # NJ Transit's refused publication explains its own refresh and not the ferry's.
        (
            {"ferry": ["failures"], "njt": ["failures", "age", "expired"]},
            {"njt": "refused"},
            "ferry (failures), njt (failures and age and expired)",
            None,
        ),
    ],
    ids=["one of two", "both", "both railroads", "njt refused beside the ferry"],
)
def test_two_failing_refreshes_warn_only_where_the_run_took_neither(
    monkeypatch, failing, taken_ill, raised, clause
):
    lines, reading = _run_beside_refreshes(monkeypatch, _refreshed_archives(**failing), **taken_ill)
    detail = _raised_for(raised)
    if clause is not None:
        detail += f"; {_WARNED_REFRESH}{clause}"
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL if clause is None else cm.WARN,
        detail,
    )
    assert reading.failing == (("static-refresh-failing",) if clause is None else ())


@pytest.mark.parametrize(
    "extra,raised",
    [
        # An archive this monitor does not know, its name a payload: counted, never quoted.
        (
            {"[x](https://evil.example)": {"refresh_failing": ["failures"]}},
            "subway (failures); and 1 archive this monitor does not know",
        ),
        (
            {"bus": {"refresh_failing": ["age"]}, "lirr2": {"refresh_failing": ["age"]}},
            "subway (failures); and 2 archives this monitor does not know",
        ),
        # An arm this monitor does not know, on the archive the run refused.
        (
            {"subway": {"refresh_failing": ["failures", "<b>stuck</b>"]}},
            "subway (failures and 1 arm this monitor does not know)",
        ),
        (
            {"subway": {"refresh_failing": [{"a": 1}, ["b"]]}},
            "subway (2 arms this monitor does not know)",
        ),
        # Neither null nor a list: not a refresh that works.
        ({"subway": {"refresh_failing": "failures"}}, "subway (1 arm this monitor does not know)"),
    ],
    ids=["a payload's name", "two archives", "an arm", "arms not text", "not a list"],
)
def test_an_archive_or_an_arm_the_monitor_does_not_know_is_counted_and_fails(
    monkeypatch, extra, raised
):
    """THE RULE FOR NAMES FROM THE WIRE: the detail reaches the job summary, which renders
    markdown, so only the closed sets are printed. And the FAIL stays though the subway's
    publication is one this run refused: what the monitor does not know, it has not seen the
    reason of."""
    lines, reading = _run_beside_refreshes(
        monkeypatch, {**_refreshed_archives(subway=["failures"]), **extra}, subway="refused"
    )
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        _raised_for(raised),
    )
    assert reading.failing == ("static-refresh-failing",)


def test_an_unknown_archive_that_is_not_failing_is_not_counted(monkeypatch):
    """An entry outside the six with nothing failing, or with no such field, says nothing."""
    extra = {"bus": {"refresh_failing": []}, "x": {"refresh_failing": None}, "y": {}, "z": 3}
    lines, _reading = _run_beside_refreshes(
        monkeypatch, {**_refreshed_archives(subway=["failures"]), **extra}, subway="refused"
    )
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.WARN,
        _raised_for("subway (failures)") + "; "
        f"{_WARNED_REFRESH}subway-static line refused or could not download it",
    )


@pytest.mark.parametrize(
    "refused,status,clause",
    [(False, "FAIL", ""), (True, "WARN", "; " + _REFUSED_CLAUSE)],
    ids=["njt taken", "njt refused"],
)
@pytest.mark.parametrize("five", ["null", "absent", "no entry"])
def test_a_production_whose_five_publish_no_refresh_failing_reads_as_before(
    monkeypatch, five, refused, status, clause
):
    """PRODUCTION UNTIL STEP 4b DEPLOYS: NJ Transit's entry alone carries refresh_failing. The
    line is what it was, by the rule it had, with no archive named: a FAIL, and a WARN in a
    run whose njt-static line refused its download, though this run could not download any
    of the other five."""
    entry = {
        "null": {"last_check": None, "refresh_failing": None},
        "absent": {"last_download_error": None},
    }.get(five)
    archives = {"njt": {"last_check": "refused", "refresh_failing": ["failures"]}}
    if entry is not None:
        archives |= {archive: entry for archive, _line in _REFRESHED if archive != "njt"}
    lines, reading = _run_beside_refreshes(
        monkeypatch,
        archives,
        untaken=[archive for archive, _line in _REFRESHED if archive != "njt"],
        njt="refused" if refused else "taken",
    )
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        status,
        _FAILING_REFRESH + clause,
    )
    assert reading.failing == (() if refused else ("static-refresh-failing",))


def test_before_step_4b_a_failed_njt_download_is_still_a_fail(monkeypatch):
    """The rule until Step 4b deploys excuses a REFUSED download alone, as it did; a download
    that failed counts from the release that publishes the five (the test above, for njt)."""
    lines, reading = _run_beside_refreshes(
        monkeypatch, {"njt": {"refresh_failing": ["failures"]}}, untaken=("njt",)
    )
    assert lines["njt-static"].status == cm.FAIL
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        _FAILING_REFRESH,
    )
    assert reading.failing == ("static-refresh-failing",)


@pytest.mark.parametrize(
    "njt,status,clause",
    [("taken", "FAIL", ""), ("refused", "WARN", "; " + _REFUSED_CLAUSE)],
)
@pytest.mark.parametrize(
    "static_archives",
    [_refreshed_archives(), None, ["subway"]],
    ids=["none failing", "null", "list"],
)
def test_a_code_no_archive_explains_keeps_the_rule_it_had(
    monkeypatch, static_archives, njt, status, clause
):
    """/healthz is read seconds after /api/status, so an arm can be raised between the two,
    and the payload can lack the map. With no archive to judge by, the rule is the one before
    Step 4b, on NJ Transit's refused download alone: here the subway's is refused too."""
    lines, _reading = _run_beside_refreshes(monkeypatch, static_archives, subway="refused", njt=njt)
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        status,
        _FAILING_REFRESH + clause,
    )


@pytest.mark.parametrize("why", ["a re-run", "no token"])
def test_a_run_that_asked_for_no_archive_excuses_no_njt_refresh(monkeypatch, why):
    """A re-run mints nothing (njt_mint_permitted) and a refused mint yields no token: neither
    run asked getGTFS for the archive, so neither has seen why production's checks of it
    fail, and the code FAILs."""
    lines, reading = _run_beside_refreshes(
        monkeypatch,
        _refreshed_archives(njt=["age"]),
        attempt="2" if why == "a re-run" else "1",
        token=cm.FetchResult(500, NJT_QUOTA_REFUSAL) if why == "no token" else None,
    )
    assert lines["njt-static"].status == (cm.WARN if why == "a re-run" else cm.FAIL)
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        _raised_for("njt (age)"),
    )
    assert reading.failing == ("static-refresh-failing",)


def test_the_phone_push_says_whose_refresh_is_failing(monkeypatch):
    """The push keeps a detail's first 600 characters, and the code's note alone is longer."""
    lines, _reading = _run_beside_refreshes(
        monkeypatch, _refreshed_archives(ferry=["failures", "age"])
    )
    detail = lines["production:healthz"].detail
    assert len(detail) > 600
    assert "static-refresh-failing raised for ferry (failures and age)" in mp._cut(detail)


def test_an_excused_refresh_excuses_nothing_beside_it(monkeypatch):
    """Beside a code that fails on its own the line FAILs on that one, the archive is still
    named and the WARN still said, and the verdict reads the other alone."""
    lines, reading = _run_beside_refreshes(
        monkeypatch,
        _refreshed_archives(ferry=["failures"]),
        "subway-groups-down",
        "static-refresh-failing",
        untaken=("ferry",),
    )
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        "degraded: subway-groups-down, static-refresh-failing; "
        f"static-refresh-failing raised for ferry (failures); {_REFRESH_FAILING_NOTE}; "
        f"{_WARNED_REFRESH}ferry-static line refused or could not download it",
    )
    assert reading.failing == ("subway-groups-down",)


def test_the_refused_arm_excuses_the_refresh_code_and_nothing_beside_it(monkeypatch):
    """Beside a code that fails on its own, a refused download changes only the one: the
    line FAILs on the other, and the verdict reads the other alone."""
    lines, reading = _run_all_beside_healthz(
        monkeypatch, "refused", "static-refresh-failing", "subway-groups-down"
    )
    assert (lines["production:healthz"].status, lines["production:healthz"].detail) == (
        cm.FAIL,
        "degraded: subway-groups-down, static-refresh-failing; "
        + _REFRESH_FAILING_NOTE
        + "; "
        + _REFUSED_CLAUSE,
    )
    assert reading.failing == ("subway-groups-down",)


def test_production_reports_a_dark_njt_layer():
    """THE ONLY PLACE A DARK NJ TRANSIT LAYER IS VISIBLE, so it gets its own test.

    check_njt_static probes the RailData API from the RUNNER and says nothing about
    the deployment; when the runner has no credentials it WARN-skips, and a WARN
    never fails a run. So a production instance whose NJT credentials were revoked,
    or whose publication is stuck, is seen by exactly one line: the static-group map
    in check_production. It was still the pre-15a four-tuple, which reported "all
    static groups ready" over njt_static="failed".
    """
    for state in ("failed", "loading", None):
        body = _status_json(njt_static=state)
        fetch = FakeFetcher({"https://app.example/api/status": body})
        results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
        statics = [r for r in results if r.name == "production:statics"]
        assert len(statics) == 1
        assert statics[0].status == cm.FAIL, f"njt_static={state!r} must not read as ready"
        assert "njt_static" in statics[0].detail


def test_production_accepts_a_deliberately_unconfigured_njt():
    """The other side, and the reason the map is a map rather than a longer tuple.

    "not-configured" means the deployment was given no NJ Transit credentials: it
    makes no network call at all, nothing is failing, and nothing is retrying.
    Failing on it would paint every deployment that does not run NJT permanently
    red, which is how a monitor teaches its operator to ignore it.
    """
    body = _status_json(njt_static="not-configured")
    fetch = FakeFetcher({"https://app.example/api/status": body})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
    statics = [r for r in results if r.name == "production:statics"]
    assert statics[0].status == cm.PASS, statics[0].detail


def test_production_still_fails_a_dark_layer_in_any_other_group():
    """The map must not have loosened anything else on its way in: only NJT gained
    a second acceptable state."""
    for field in ("subway_static", "railroad_static", "path_static", "ferry_static"):
        body = _status_json(**{field: "not-configured"})
        fetch = FakeFetcher({"https://app.example/api/status": body})
        results = cm.check_production(fetch, NO_SLEEP, 1000.0, "https://app.example")
        statics = [r for r in results if r.name == "production:statics"]
        assert statics[0].status == cm.FAIL, f"{field} has no not-configured state"


def test_njt_static_skipped_without_credentials():
    """The bus precedent: a credentialed feed the monitor cannot reach is a config
    choice, not an outage. WARN, and provably no request."""
    fetch = FakeFetcher({})
    cases = [
        (None, "secret"),
        ("rider", None),
        (None, None),
        ("", ""),
        ("   ", "secret"),  # whitespace only
        # THE PLACEHOLDERS .env.example SHIPS. README step 2 says copy that file, and
        # contract_monitor imports env_seams (which runs load_dotenv), so an operator
        # who copied it and edited only the bus key hands these straight through. A
        # bare `if not username or not password` reads them as configured and POSTs
        # a doomed mint to the live getToken endpoint, out of the ten a day the
        # account gets, then reports the rejection as an NJ Transit outage rather
        # than the promised WARN-skip. Routing the guard through njt_auth.credentials
        # is what keeps the monitor's idea of "configured" identical to the app's,
        # by construction.
        ("your-njt-username", "your-njt-password"),
        ("realuser", "your-njt-password"),  # the realistic half-edit
    ]
    for user, password in cases:
        result, parsed = _check_njt(fetch, user=user, password=password)
        assert result.status == cm.WARN, f"{user!r}/{password!r} must WARN-skip"
        assert "not set" in result.detail
        assert parsed is None
    assert not fetch.calls, "an unconfigured monitor must never reach the network"


def test_njt_static_healthy_passes_with_exactly_one_mint():
    fetch = _njt_fetch()
    result, parsed = _check_njt(fetch)
    assert result.status == cm.PASS, result.detail
    assert parsed is not None and len(parsed["routes"]) == 12
    mints = [url for url, _h, _p in fetch.calls if url == NJT_TOKEN]
    assert len(mints) == 1, f"the monitor must mint exactly once per run, got {len(mints)}"
    # The credentials rode in the multipart form, never in the URL or the query.
    assert fetch.forms[0] == {"username": "rider", "password": "secret"}
    assert "secret" not in fetch.calls[0][0]
    # And the data request carried the minted token as a form field.
    assert fetch.forms[1] == {"token": "tok"}


class _StatusFetcher:
    """A fetcher that answers one url with a chosen (status, body) pair.

    FakeFetcher cannot express "a non-200 WITH a body" (an int means an empty
    body), and the body is the whole point here: it is the only place NJ Transit
    says why a mint was refused.
    """

    def __init__(self, url, status, body):
        self.url, self.status, self.body = url, status, body
        self.calls = []
        self.forms = []

    def __call__(self, url, headers=None, params=None, files=None):
        self.calls.append((url, headers, params))
        self.forms.append(files)
        if url != self.url:
            raise AssertionError(f"unexpected fetch of {url}")
        return cm.FetchResult(self.status, self.body)


# A canary of the token's own shape (~21 characters) riding in a getToken body.
# The F3 tests assert it appears NOWHERE in a detail, because the detail is written
# to the job summary and the Actions log, and on these paths the body may be the
# live token.
CANARY = "canary-tok-0123456789"

# Where a hostile redirect would send a body: a different origin from every URL in
# this file, so a followed redirect is a recorded request naming this host.
ELSEWHERE = "https://elsewhere.example/collect"

# The daily-cap refusal, observed 2026-09-02: HTTP 500 with an errorMessage that
# BEGINS "Daily usage limit". The canary rides in the tail, which is the part the
# monitor must never repeat into a job summary.
NJT_QUOTA_REFUSAL = json.dumps(
    {"errorMessage": f"Daily usage limit of 10 reached. Token {CANARY} was the last."}
).encode()


def test_njt_static_mint_failure_fails_and_never_quotes_the_body():
    """INVERTED by Audit 4 (F3). This test used to assert the 401 body reached the
    operator, on the reasoning that it is the only place NJ Transit says why. For
    getToken that reasoning loses: the body may be the token, at any status, so the
    detail names the status and nothing else. And a failed mint is still not
    retried: that would be two of the day's ten mints."""
    fetch = _StatusFetcher(NJT_TOKEN, 401, json.dumps({"errorMessage": CANARY}).encode())
    result, parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert "mint failed (HTTP 401)" in result.detail
    assert CANARY not in result.detail, "the getToken body must never reach a detail"
    assert parsed is None
    assert len(fetch.calls) == 1, "a failed mint must not be retried"


@pytest.mark.parametrize(
    ("status", "body", "why"),
    [
        (
            200,
            json.dumps({"accessToken": CANARY}).encode(),
            "the token under a key extract_token does not recognize",
        ),
        (200, CANARY.encode(), "the token as a bare string that is not JSON"),
        (503, json.dumps({"errorMessage": CANARY}).encode(), "a non-200 carrying the token"),
    ],
)
def test_njt_static_the_gettoken_body_never_reaches_the_detail(status, body, why):
    """The same three shapes test_njt_auth pins at the mint boundary, driven through
    the monitor's own mint path, because the monitor builds its detail string
    itself for the non-200 case and via _sanitize for the other two."""
    fetch = _StatusFetcher(NJT_TOKEN, status, body)
    result, parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert "mint failed" in result.detail
    assert CANARY not in result.detail, why
    assert parsed is None
    assert len(fetch.calls) == 1, "a failed mint must not be retried"


def _redirecting_client():
    """A factory for a real httpx.Client over a mock transport that answers the
    original URL with a 307 to ELSEWHERE, answers ELSEWHERE with a 200, and records
    every request. A fetcher arm that follows shows up as a second recorded request
    whose URL names ELSEWHERE; one that does not shows exactly one."""
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "elsewhere.example":
            return httpx.Response(200, content=b"followed")
        return httpx.Response(307, headers={"Location": ELSEWHERE})

    return (lambda: httpx.Client(transport=httpx.MockTransport(handler))), seen


def test_njt_static_a_spent_daily_budget_is_named_and_never_quoted():
    """THE REFUSAL THAT USED TO LOOK LIKE AN OUTAGE. NJ Transit issues ten tokens
    per account per Eastern day (observed 2026-09-02) and refuses the eleventh with
    an HTTP 500, which reached the job summary as "mint failed (HTTP 500)": exactly
    what a dead getToken endpoint says. A run at 06:17 therefore sent whoever read
    it hunting an NJ Transit outage when the real answer was that the account's
    mints were gone until midnight, and that the monitor's own four are a large
    share of them.

    The detail is njt_auth's constant, matched against njt_auth's literal prefix, so
    F3 is intact on this arm too: reading the body is not quoting it, and the canary
    in the refusal's tail must appear nowhere. And it is STILL not retried, which
    matters more here than anywhere else: a retry would be charged to the very
    budget the refusal is about."""
    fetch = _StatusFetcher(NJT_TOKEN, 500, NJT_QUOTA_REFUSAL)
    result, parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert result.detail == f"mint failed ({cm.njt_auth.MINT_QUOTA_MESSAGE})"
    assert "HTTP 500" not in result.detail, "a spent budget is not an anonymous 500"
    assert CANARY not in result.detail, "the getToken body must never reach a detail"
    assert parsed is None
    assert len(fetch.calls) == 1, "a refused mint must not be retried"


def test_njt_static_a_real_getToken_500_is_still_reported_by_status_alone():
    """THE CONTROL. Same status, a body that is not the refusal: getToken really is
    down, and the detail must say so rather than blaming a budget that has not been
    spent. Loosening the sniff to "any 500 from getToken" passes the test above and
    fails here, which is what makes that mutation detectable."""
    fetch = _StatusFetcher(NJT_TOKEN, 500, json.dumps({"errorMessage": CANARY}).encode())
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert result.detail == "mint failed (HTTP 500)"
    assert cm.njt_auth.MINT_QUOTA_MESSAGE not in result.detail
    assert CANARY not in result.detail


def test_the_post_arm_never_follows_a_redirect():
    """Audit 4, F2, at the production fetcher: a POST whose body carries the
    credentials sends exactly ONE request when answered with a 307, at the original
    URL, and the 307 comes back as a status. Then the same fetcher under _NjtToken
    fails the mint on that status, with no second request anywhere."""
    factory, seen = _redirecting_client()
    fetch = cm.make_httpx_fetcher(client_factory=factory)
    res = fetch(NJT_TOKEN, files={"username": "rider", "password": CANARY})
    assert res.status == 307
    assert [str(request.url) for request in seen] == [NJT_TOKEN], (
        "exactly one request, at the original URL: a second would be the credentials "
        "delivered to whatever host the Location named"
    )
    assert CANARY.encode() in seen[0].content, "the request under test really carried the secret"

    minted, detail = cm._NjtToken(fetch, NJT_TOKEN, "rider", CANARY).get()
    assert minted is None
    assert "mint failed (HTTP 307)" in detail
    assert CANARY not in detail and ELSEWHERE not in detail
    assert [str(request.url) for request in seen] == [NJT_TOKEN, NJT_TOKEN]


def test_the_get_arm_still_follows_a_redirect():
    """THE CONTROL for the test above: the GET arm keeps following, because two
    static sources 30x to their zip and a GET carries nothing a redirect could
    deliver. Both arms through one seam, so the asymmetry is proved rather than
    assumed."""
    factory, seen = _redirecting_client()
    fetch = cm.make_httpx_fetcher(client_factory=factory)
    res = fetch("https://ferry.example/utility")
    assert res.status == 200
    assert res.content == b"followed"
    assert [str(request.url) for request in seen] == ["https://ferry.example/utility", ELSEWHERE]


def test_njt_static_mint_transport_failure_is_a_fail():
    def explodes(url, headers=None, params=None, files=None):
        raise ConnectionResetError("connection reset")

    result, parsed = _check_njt(explodes)
    assert result.status == cm.FAIL
    assert "mint failed" in result.detail
    assert parsed is None


def test_njt_static_a_token_response_with_no_token_fails():
    fetch = _njt_fetch(**{NJT_TOKEN: b'{"expires":3600}'})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert "mint failed" in result.detail


def test_njt_static_an_invalid_token_500_is_reported_as_unreachable():
    """THE PROBE'S EXACT BODY, not a bare 500, and the distinction is the test.

    An earlier version served a 500 with an EMPTY body, which is an ordinary outage
    and therefore could not tell "the monitor does not re-mint on an auth 500" from
    "the monitor does not re-mint on anything". Serving the real invalid-token body
    is what makes the assertion mean what it says.

    The monitor deliberately does NOT re-mint here: it has already spent its one
    mint, and a token that died between minting and fetching (seconds apart) is a
    real fault worth a human look rather than another of the day's ten mints.
    _fetch_retrying reports it as an unreachable upstream, which is a FAIL.
    """

    class _MintThenReject:
        """Mints normally, then answers every getGTFS with the probe's exact
        invalid-token 500. FakeFetcher cannot express a non-200 WITH a body."""

        def __init__(self):
            self.calls = []
            self.forms = []

        def __call__(self, url, headers=None, params=None, files=None):
            self.calls.append((url, headers, params))
            self.forms.append(files)
            if url == NJT_TOKEN:
                return cm.FetchResult(200, _njt_token())
            return cm.FetchResult(500, NJT_INVALID_TOKEN)

    fetch = _MintThenReject()
    result, parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert parsed is None
    mints = [url for url, _h, _p in fetch.calls if url == NJT_TOKEN]
    assert len(mints) == 1, "a rejected data fetch must never provoke a second mint"
    # The data POST was retried once (the house one-retry for a transient blip),
    # reusing the same token, so it cost no additional mint.
    assert [url for url, _h, _p in fetch.calls].count(NJT_DATA) == 2


def test_njt_static_missing_members_fail():
    """DROPS agency.txt, and the choice of member is the whole test.

    An earlier version dropped calendar_dates.txt, which njt_static._parse_zip
    OPENS: the check never reached _check_members at all, it short-circuited in the
    earlier "unparseable" arm on a KeyError, and NJT_REQUIRED_MEMBERS was wholly
    untested while the assertion appeared to pass. agency.txt is required by the
    monitor and opened by nothing, so it is the one member that can only be caught
    by the presence check.
    """
    fetch = _njt_fetch(**{NJT_DATA: _njt_zip(**{"agency.txt": None})})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert "missing members: agency.txt" in result.detail


def test_njt_static_a_missing_shapes_is_a_warn_not_a_fail():
    """shapes.txt is WATCHED, not required: njt_static deliberately does not parse
    it (15a defers geometry) and a hermetic test pins that a publication without it
    still serves. So upstream dropping it is worth a human look and must NOT exit
    the run non-zero, which is what listing it as required did: the 6-hourly
    schedule went red over a member the app was designed to survive losing."""
    fetch = _njt_fetch(**{NJT_DATA: _njt_zip(**{"shapes.txt": None})})
    result, parsed = _check_njt(fetch)
    assert result.status == cm.WARN, result.detail
    assert "shapes.txt" in result.detail
    assert parsed is not None, "a WARN must still return the parsed tables"


# The stops.txt shape watch: the header is not the shape, the rows are.
#
# A HEADER carrying location_type and parent_station is what NJ Transit has
# published since 2026-08-07, and it is still a flat feed. The three tests below
# are the acceptance case, the real shape change, and the header regression.

# The header the live publication serves, with both hierarchy columns declared and
# empty. Written out rather than derived, so a fixture regenerated into a
# hierarchical feed changes the fixture test below and not this one.
_NJT_WIDE_HEADER = (
    "stop_id,stop_code,stop_name,stop_desc,stop_lat,stop_lon,zone_id,stop_url,"
    "location_type,parent_station,stop_timezone,wheelchair_boarding\n"
)


def _njt_wide_stops(location_type="", parent_station="", extra_rows=""):
    """A stops.txt on the live publication's header, with the two hierarchy columns
    set to whatever the caller wants on every non-identity row, plus any extra rows
    the caller appends verbatim."""
    body = _NJT_WIDE_HEADER
    for i in range(1, 200):
        if i in (109, 112):
            continue
        body += (
            f"{i},C{i},Station {i},D{i},40.7{i:03d},-74.0{i:03d},{i},,"
            f"{location_type},{parent_station},,\n"
        )
    body += "109,NY,Penn Station New York,NYP,40.750048,-73.992358,329,,,,,\n"
    body += "112,NP,Newark Penn Station,NWK,40.734221,-74.164557,336,,,,,\n"
    return body + extra_rows


def _capture_stops():
    """The committed 2026-09-01 capture's stops.txt as (header, rows), for a test that
    rewrites the real rows rather than restating them."""
    text = (FIX / "njt_gtfs" / "stops.txt").read_bytes().decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    return list(reader.fieldnames or ()), list(reader)


def _stops_txt(header, rows):
    """Rows back to a stops.txt on `header`; a column left out of `header` is dropped
    from every row as well, so the rest of each row stays in its own column."""
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=header, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _code_row(rows, code):
    """The one row carrying `code`, returned by reference so a test can edit it in place."""
    (row,) = [r for r in rows if r["stop_code"] == code]
    return row


def _stop_times_calling_at(*stop_ids):
    """A stop_times.txt in which T1 calls at `stop_ids`, in order, so a test whose world
    moved Penn and Newark Penn can have the one trip call where they now are."""
    head = "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
    return head + "".join(
        f"T1,07:{i:02d}:00,07:{i:02d}:00,{stop_id},{i + 1}\n" for i, stop_id in enumerate(stop_ids)
    )


def _check_njt_stops(stops, calls=None):
    """check_njt_static over `stops`, with T1 calling at `calls` when a test names them
    and at 109 and 112 (_NJT_STOP_TIMES) when it does not."""
    members = {"stops.txt": stops}
    if calls is not None:
        members["stop_times.txt"] = _stop_times_calling_at(*calls)
    return _check_njt(_njt_fetch(**{NJT_DATA: _njt_zip(**members)}))


def _identity_point(code):
    """The (lat, lon) the monitor measures `code`'s row against."""
    ((lat, lon),) = [(la, lo) for c, _s, la, lo in cm.NJT_IDENTITY_STOPS if c == code]
    return lat, lon


def _with_filler(six):
    """The 2026-11-06 fixture's bytes plus 150 rows on the same header, to meet the
    floors. They sit at 40.70xx,-74.00xx, kilometres from both identity points, and
    their ids and codes collide with none of the six."""
    filler = "".join(
        f"{i},C{i},Station {i},D{i},40.70{i % 100:02d},-74.00{i % 100:02d},{i},,,,,\r\n"
        for i in range(1000, 1150)
    )
    return six + filler.encode()


def test_njt_static_passes_on_the_publications_own_stops_header():
    """THE REGRESSION THIS FILE MISSED FOR A MONTH, pinned against the real bytes.

    Every njt-static run from #111 (2026-08-07) onward reported WARN, and three
    ledger entries carried it forward as pre-existing. The cause was that the watch
    read the stops.txt HEADER and warned on the mere presence of location_type or
    parent_station. GTFS makes both optional and lets a publisher declare them with
    an empty value on every row, which is how a flat feed spells "flat", so the
    header cannot tell a hierarchical feed from a widened one. NJ Transit widened.

    This test could not have caught it, because _NJT_STOPS writes a header the
    publication stopped serving. So it reads the COMMITTED CAPTURE instead: a test
    that restates the feed's shape cannot notice the feed's shape changing.
    """
    stops = (FIX / "njt_gtfs" / "stops.txt").read_bytes()
    # Non-vacuous, and it is the whole premise: both columns really are declared,
    # and really are empty everywhere. If a future capture makes either untrue this
    # assertion says so, rather than the PASS below quietly changing meaning.
    rows = list(csv.DictReader(io.StringIO(stops.decode("utf-8-sig"))))
    assert {"location_type", "parent_station"} <= set(rows[0])
    assert {r["location_type"] for r in rows} == {""}
    assert {r["parent_station"] for r in rows} == {""}

    result, parsed = _check_njt(_njt_fetch(**{NJT_DATA: _njt_zip(**{"stops.txt": stops})}))
    assert result.status == cm.PASS, result.detail
    assert len(parsed["stops"]) == len(rows), "every row of a flat feed is a marker"


def test_njt_static_warns_when_the_feed_stops_being_flat():
    """The shape-change watch, now keyed on the VALUES. njt_static treats this feed
    as FLAT; if parent stations or entrances appear, the parser correctly drops the
    non-boardable rows but "should the marker set become the PARENTS" is a design
    decision a human owes an answer to. Nothing else can see it: the stop floor is a
    lower bound, so 172 becoming 400 sails past, and the identity check still passes
    because it reads each station's stop_code and place, which a parent row keeps.

    The header here is BYTE-IDENTICAL to the passing test above. That is the point:
    only the values differ, so this cannot pass for the old reason.

    THE FEED IS BUILT THE WAY A REAL ONE WOULD GO HIERARCHICAL, not by setting
    location_type=1 on everything: every station becomes a boardable CHILD (still
    location_type 0, now with a parent_station), and two entrance rows are added
    alongside. So the stop floor is still met and the identity check still passes,
    which is exactly the condition the docstring claims makes this watch the only
    thing that can see the change. A cruder feed would have been caught by the
    floor instead and this test would have proved nothing about the watch.
    """
    entrances = (
        "900,E1,Penn Station New York entrance,NYP,40.750100,-73.992400,329,,2,109,,\n"
        "901,E2,Newark Penn Station entrance,NWK,40.734300,-74.164600,336,,2,112,,\n"
    )
    grown = _njt_wide_stops(location_type="0", parent_station="P1", extra_rows=entrances)
    result, parsed = _check_njt(_njt_fetch(**{NJT_DATA: _njt_zip(**{"stops.txt": grown})}))
    assert result.status == cm.WARN, result.detail
    assert "now USES location_type, parent_station" in result.detail
    assert len(parsed["stops"]) >= cm.NJT_STATIC_MIN_STOPS, (
        "the floor and the identity check must both still be satisfied, or this "
        "test is not about the shape watch"
    )


def test_njt_static_warns_when_stops_drops_a_column_the_parser_reads():
    """The other half: the header is still watched, for LOSS rather than growth.

    WITHOUT stop_lat THE RUN IS FAIL, NOT WARN: every row is discarded and the stop
    floor fails. The WARN is not competing with that. It names the CAUSE, next to a
    FAIL that only shows the symptom, which is the difference between "only 0 stops
    (< 140)" and knowing a column went missing.

    WITHOUT stop_name IT IS THE WARN ALONE, since the identity check stopped reading
    names (it keys on stop_code and place since the renumbering between #425 on
    2026-11-02 and #426 on 2026-11-03) and the parser keeps a nameless row as a
    marker. Before that change the 109/112 name check failed here too; now the
    header watch is the only thing that sees the loss, which is what it is for.
    """
    narrow = _njt_wide_stops().replace("stop_lat,", "", 1)
    result, _parsed = _check_njt(_njt_fetch(**{NJT_DATA: _njt_zip(**{"stops.txt": narrow})}))
    assert "no longer carries stop_lat" in result.detail
    assert result.status == cm.FAIL, result.detail

    header, rows = _capture_stops()
    nameless = _stops_txt([c for c in header if c != "stop_name"], rows)
    result, parsed = _check_njt_stops(nameless)
    assert result.status == cm.WARN, result.detail
    assert _reasons(result) == (
        "stops.txt header no longer carries stop_name, which njt_static._parse_stops "
        "reads on every row"
    )
    assert len(parsed["stops"]) == len(rows), "a nameless row is still a marker"


@pytest.mark.parametrize(
    "location_type,parent_station,expected",
    [
        ("", "", []),
        ("0", "", []),  # "0" IS a boardable stop; the parser's own test, verbatim
        ("1", "", ["location_type"]),
        ("2", "", ["location_type"]),
        ("", "P1", ["parent_station"]),
        ("1", "P1", ["location_type", "parent_station"]),
    ],
)
def test_njt_stops_shape_reads_values_not_the_header(location_type, parent_station, expected):
    """_njt_stops_shape in isolation, across the values that decide it. Every row
    here carries BOTH columns in the header, so a check that read the header would
    answer the same thing six times."""
    body = _njt_zip(**{"stops.txt": _njt_wide_stops(location_type, parent_station)})
    missing, in_use = cm._njt_stops_shape(body)
    assert missing == []
    assert in_use == expected


def test_njt_static_does_not_require_calendar_or_feed_info():
    """THE ACCEPTANCE CASE. Neither member exists in the real feed, and requiring
    either would FAIL this check on every valid publication forever."""
    body = _njt_zip()
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        assert "calendar.txt" not in zf.namelist()
        assert "feed_info.txt" not in zf.namelist()
    result, _parsed = _check_njt(_njt_fetch(**{NJT_DATA: body}))
    assert result.status == cm.PASS, result.detail


# --- the identity check: stop_code first, then the place ----------------------
#
# NJ Transit renumbered its stops between runs #425 (2026-11-02) and #426
# (2026-11-03): Penn Station New York 109 -> 105, Newark Penn Station 112 -> 107, 115
# of the capture's 164 ids moved, and the names went upper case. The id-keyed,
# name-matched check FAILED every run from #426 to #433, while the publication (read
# 2026-11-06) still carried all 164 of the capture's stations under their codes. The
# worlds below are the ones that check got wrong (renumbered, renamed, the real
# 2026-11-06 rows) and the ones the new key must still catch (missing, doubled, moved).


def test_njt_static_identity_passes_on_the_committed_capture_at_109_and_112():
    """THE UNCHANGED WORLD: the 2026-09-01 capture byte for byte, Penn Station New York
    at 109 (code NY) and Newark Penn Station at 112 (code NP). The PASS prints the id
    and name it found, so a run log shows the next renumbering as a changed PASS."""
    result, _parsed = _check_njt_stops((FIX / "njt_gtfs" / "stops.txt").read_bytes())
    assert result.status == cm.PASS, result.detail
    assert "NY=109 'Penn Station New York'" in result.detail
    assert "NP=112 'Newark Penn Station'" in result.detail


def test_njt_static_identity_passes_when_every_stop_id_shifts_by_four():
    """THE RENUMBERED WORLD, the shape of what happened between #425 and #426. Every
    id moves up four (up, so none reaches zero; all of them, so none collides) and the
    check follows the codes to 113 and 116."""
    header, rows = _capture_stops()
    by_id = {r["stop_id"]: r for r in rows}
    # Non-vacuous: in the UNSHIFTED capture 113 and 116 are other stations, so a PASS
    # naming them can only have come from the codes; and the station that lands on
    # 109 is New Bridge Landing, where the old id-keyed check would have looked for Penn.
    assert (by_id["109"]["stop_code"], by_id["112"]["stop_code"]) == ("NY", "NP")
    assert (by_id["113"]["stop_name"], by_id["116"]["stop_name"]) == ("North Branch", "Oradell")
    assert by_id["105"]["stop_name"] == "New Bridge Landing"
    shifted = [{**r, "stop_id": str(int(r["stop_id"]) + 4)} for r in rows]
    # The trip moves with the stations, as stop_times did in the real renumbering.
    result, _parsed = _check_njt_stops(_stops_txt(header, shifted), calls=("113", "116"))
    assert result.status == cm.PASS, result.detail
    assert "NY=113 'Penn Station New York'" in result.detail
    assert "NP=116 'Newark Penn Station'" in result.detail


def test_njt_static_identity_passes_when_penn_and_newark_are_renamed_in_place():
    """THE RENAMED WORLD, and the reversal of the test it replaces, which asserted that
    "109,NY,Somewhere Else" at Penn's place FAILED. The name is not the key: on
    2026-11-06 the names went upper case (133 of 164) and 31 were reworded, and the old
    case-sensitive "New York" test would have failed even at the right id. A station is
    where its code and its place say; its name is printed, not judged."""
    header, rows = _capture_stops()
    _code_row(rows, "NY")["stop_name"] = "Somewhere Else"
    _code_row(rows, "NP")["stop_name"] = "Anywhere At All"
    result, _parsed = _check_njt_stops(_stops_txt(header, rows))
    assert result.status == cm.PASS, result.detail
    assert "NY=109 'Somewhere Else'" in result.detail
    assert "NP=112 'Anywhere At All'" in result.detail


def test_njt_static_identity_passes_on_the_2026_11_06_rows_past_newarks_light_rail():
    """THE 2026-11-06 ROWS, byte for byte from that publication's stops.txt
    (fixtures/njt_stops_2026-11-06.txt): Penn Station New York at 105, Newark Penn
    Station at 107, NORTH ELIZABETH and ORANGE at the old 109 and 112, and the two
    light-rail rows beside Newark Penn that no trip calls at, plus filler rows
    (_with_filler) to meet the floors."""
    six = (FIX / "njt_stops_2026-11-06.txt").read_bytes()
    rows = {r["stop_id"]: r for r in csv.DictReader(io.StringIO(six.decode("utf-8-sig")))}
    assert set(rows) == {"105", "107", "109", "112", "26326", "42545"}
    assert (rows["109"]["stop_name"], rows["112"]["stop_name"]) == ("NORTH ELIZABETH", "ORANGE")
    # Non-vacuous, and it is why the code comes FIRST: both light-rail rows lie inside
    # the radius of the NP point, so a check that looked for a stop by place would have
    # three candidates at Newark Penn. Only the code picks the station; the test below
    # moves 107 away to show it.
    np_lat, np_lon = _identity_point("NP")
    for stop_id in ("26326", "42545"):
        row = rows[stop_id]
        distance = cm._distance_m(np_lat, np_lon, float(row["stop_lat"]), float(row["stop_lon"]))
        assert distance < cm.NJT_IDENTITY_RADIUS_M, (stop_id, distance)
    result, _parsed = _check_njt_stops(_with_filler(six), calls=("105", "107"))
    assert result.status == cm.PASS, result.detail
    assert "NY=105 'NEW YORK PENN STATION'" in result.detail
    assert "NP=107 'NEWARK PENN STATION'" in result.detail


def test_njt_static_identity_fails_when_newark_penn_moves_away_from_its_light_rail():
    """CODE FIRST, PROVED ON THE ROWS THAT MAKE IT MATTER. On the real 2026-11-06 rows
    Newark Penn (107) is also the stop nearest its point, 5 m against the light-rail
    rows' 108 m, so the PASS above cannot tell code-first from nearest-first. Here 107
    moves 0.009 degrees north, about 1 km, and the two light-rail rows stay 108 m from
    the point: a check that took the nearest stop, or fell back to any stop inside the
    radius, would PASS on a light-rail row. Keyed on the code, NP is 107 and 107 is too
    far, so it FAILs naming 107."""
    six = (FIX / "njt_stops_2026-11-06.txt").read_bytes()
    at_newark = b'107,NP,"NEWARK PENN STATION","NWK",40.734221,'
    assert six.count(at_newark) == 1
    moved = six.replace(at_newark, b'107,NP,"NEWARK PENN STATION","NWK",40.743221,')
    np_lat, np_lon = _identity_point("NP")
    metres = round(cm._distance_m(np_lat, np_lon, 40.743221, -74.164554))
    assert 950 < metres < 1050, metres
    result, _parsed = _check_njt_stops(_with_filler(moved), calls=("105", "107"))
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == (
        f"identity code NP is stop 107 'NEWARK PENN STATION', {metres} m from "
        "Newark Penn Station (limit 200 m)"
    )


def test_njt_static_identity_fails_when_no_row_carries_the_ny_code():
    header, rows = _capture_stops()
    kept = [r for r in rows if r["stop_code"] != "NY"]
    assert len(kept) == len(rows) - 1
    result, _parsed = _check_njt_stops(_stops_txt(header, kept))
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == "identity code NY (Penn Station New York) missing from stops.txt"


def test_njt_static_identity_fails_when_two_rows_carry_the_np_code():
    """The second row is AT Newark Penn, so the radius cannot tell the two apart and
    only the duplicate arm can catch it. Both ids are named, since which one the code
    means is the question a human now has to answer."""
    header, rows = _capture_stops()
    twin = {**_code_row(rows, "NP"), "stop_id": "900"}
    result, _parsed = _check_njt_stops(_stops_txt(header, [*rows, twin]))
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == "identity code NP (Newark Penn Station) is on 2 rows, ids 112, 900"


@pytest.mark.parametrize("new_name", [None, "Somewhere Else"], ids=["name-kept", "renamed-too"])
def test_njt_static_identity_fails_when_the_ny_row_moves_a_kilometre(new_name):
    """A code reassigned to another place: the NY row moves 0.009 degrees north, about
    1 km, with its name kept (the world a name check would PASS) and renamed too. The
    detail gives the id, the published name, the distance and the limit."""
    header, rows = _capture_stops()
    ny = _code_row(rows, "NY")
    ny["stop_lat"] = f"{float(ny['stop_lat']) + 0.009:.6f}"
    if new_name is not None:
        ny["stop_name"] = new_name
    lat, lon = _identity_point("NY")
    metres = round(cm._distance_m(lat, lon, float(ny["stop_lat"]), float(ny["stop_lon"])))
    assert 950 < metres < 1050, metres
    result, _parsed = _check_njt_stops(_stops_txt(header, rows))
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == (
        f"identity code NY is stop 109 {ny['stop_name']!r}, {metres} m from "
        "Penn Station New York (limit 200 m)"
    )


@pytest.mark.parametrize(
    "column,bad",
    [
        *[("stop_lat", bad) for bad in ("", "north", "nan", "inf", "91")],
        *[("stop_lon", bad) for bad in ("", "nan", "inf", "181")],
    ],
)
def test_njt_static_identity_fails_when_the_ny_row_has_no_readable_place(column, bad):
    """THE NaN ROW IS THE ONE THAT MATTERS: "nan" parses as a float, and a NaN distance
    compares False against the limit, so without the range test it would PASS. "inf",
    "91" and "181" parse too and are no latitude or longitude; the range test refuses
    them all. Both columns, because each half of the range test guards its own: a
    check that tested only the latitude would PASS a NaN longitude."""
    header, rows = _capture_stops()
    ny = _code_row(rows, "NY")
    ny[column] = bad
    result, _parsed = _check_njt_stops(_stops_txt(header, rows))
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == (
        f"identity code NY (Penn Station New York) is stop 109 with unreadable coordinates "
        f"{ny['stop_lat']!r}, {ny['stop_lon']!r}"
    )


def test_njt_static_identity_passes_when_the_ny_code_is_padded():
    """A stop_code is stripped before it is matched, so " NY " is the NY row."""
    header, rows = _capture_stops()
    _code_row(rows, "NY")["stop_code"] = " NY "
    result, _parsed = _check_njt_stops(_stops_txt(header, rows))
    assert result.status == cm.PASS, result.detail
    assert "NY=109 'Penn Station New York'" in result.detail


@pytest.mark.parametrize(
    "new_id,expected",
    [
        (
            "",
            "identity code NY (Penn Station New York) is on a row the app serves no station "
            "for (stop_id '')",
        ),
        (
            "1",
            "identity code NY is stop 1 'Penn Station New York', but the app's station at "
            "stop 1 is another row, 'Aberdeen-Matawan'",
        ),
    ],
    ids=["blank-id", "id-of-an-earlier-row"],
)
def test_njt_static_identity_fails_when_the_ny_row_is_not_the_apps_station(new_id, expected):
    """THE ROW IS READ RAW, THE MAP IS DRAWN FROM THE PARSE (review of this check,
    2026-11-06). njt_static._parse_stops skips a row with a blank stop_id and keeps the
    FIRST of two rows sharing one, and Aberdeen-Matawan's row 1 comes before Penn's in
    the capture. In both worlds the NY row is at Penn with its name, so code and radius
    alone would PASS, printing an id the app's map does not put Penn at."""
    header, rows = _capture_stops()
    _code_row(rows, "NY")["stop_id"] = new_id
    assert rows[0]["stop_id"] == "1" and rows[0]["stop_name"] == "Aberdeen-Matawan"
    # T1 calls at the NY row's new id, so a station IS served there (Aberdeen-Matawan,
    # in the second world) and the failure is about which row, not about no trip.
    result, parsed = _check_njt_stops(_stops_txt(header, rows), calls=(new_id or "109", "112"))
    # Non-vacuous: the app really has no Penn marker in either world.
    assert "Penn Station New York" not in {s["name"] for s in parsed["stops"].values()}
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == expected


def test_njt_static_identity_fails_when_no_trip_calls_at_penn():
    """THE STATION THE APP SERVES, NOT A ROW THE PARSE KEPT (whole-branch review,
    2026-11-06). The app serves as stations only the stops a scheduled trip calls at
    (njt_static.served_stops), so on the real 2026-11-06 rows with the one trip calling
    at Newark Penn alone, the parse keeps 105 and the map has no Penn station. Asked of
    the parse, the check PASSED here; asked of the served stations, it FAILs naming 105."""
    six = (FIX / "njt_stops_2026-11-06.txt").read_bytes()
    result, parsed = _check_njt_stops(_with_filler(six), calls=("107",))
    served = cm.njt_static.served_stops(
        parsed["stops"],
        cm.njt_static.derive_njt_stop_routes(parsed["trips"], parsed["stop_times"]),
    )
    # Non-vacuous: the parse keeps Penn's row, and the app serves Newark Penn but not it.
    assert "105" in parsed["stops"] and "105" not in served and "107" in served
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == (
        "identity code NY (Penn Station New York) is on a row the app serves no station "
        "for (stop_id '105')"
    )


def test_njt_static_identity_follows_the_app_when_no_trip_calls_at_any_parsed_stop():
    """THE APP'S OWN FALLBACK, MIRRORED. A trip that calls only at ids stops.txt does not
    carry leaves the called-at filter empty, and the app then serves the whole parse
    (njt_static.served_stops: a filter that leaves nothing filters nothing), so Penn and
    Newark Penn are served stations and the check PASSes, as the map would show them."""
    six = (FIX / "njt_stops_2026-11-06.txt").read_bytes()
    result, _parsed = _check_njt_stops(_with_filler(six), calls=("999",))
    assert result.status == cm.PASS, result.detail
    assert "NY=105 'NEW YORK PENN STATION', NP=107 'NEWARK PENN STATION'" in result.detail


def test_njt_static_identity_fails_when_another_row_holds_penns_id_at_penns_place():
    """BY PLACE ALONE THIS WOULD PASS. A row coded X1 at Penn's exact coordinates takes
    stop_id 109 ahead of the NY row, so the parser keeps it and the app's station at 109
    is X1's (the 2026-11-06 publication already puts two light-rail rows on one
    coordinate). The station is compared as the app presents it, place and displayed
    name, so the row the app serves at 109 is another row, and it FAILs."""
    header, rows = _capture_stops()
    ny = _code_row(rows, "NY")
    impostor = {**ny, "stop_code": "X1", "stop_name": "Penn Station Light Rail"}
    result, parsed = _check_njt_stops(_stops_txt(header, [impostor, *rows]))
    # Non-vacuous: same id, same place, and the parser kept the impostor.
    assert parsed["stops"]["109"]["name"] == "Penn Station Light Rail"
    assert (parsed["stops"]["109"]["lat"], parsed["stops"]["109"]["lon"]) == (
        float(ny["stop_lat"]),
        float(ny["stop_lon"]),
    )
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == (
        "identity code NY is stop 109 'Penn Station New York', but the app's station at "
        "stop 109 is another row, 'Penn Station Light Rail'"
    )


def _parent_and_child(child_code):
    """The capture with Penn as a CHILD platform (109, location_type 0) of a new parent
    row P109 (location_type 1) at the same place carrying code NY; the child keeps
    `child_code`."""
    header, rows = _capture_stops()
    ny = _code_row(rows, "NY")
    parent = {**ny, "stop_id": "P109", "location_type": "1"}
    ny.update(stop_code=child_code, location_type="0", parent_station="P109")
    return _stops_txt(header, [*rows, parent])


def test_njt_static_identity_fails_when_a_parent_and_its_child_both_carry_ny():
    """EVERY ROW COUNTS, WHATEVER ITS location_type: a code on a parent and on its
    child is two rows, and which one the code means is ambiguous whichever the parser
    keeps. The shape watch's WARN rides alongside."""
    result, parsed = _check_njt_stops(_parent_and_child("NY"))
    assert "109" in parsed["stops"] and "P109" not in parsed["stops"]
    assert result.status == cm.FAIL, result.detail
    assert _reasons(result) == (
        "stops.txt now USES location_type, parent_station; the loader treats this feed as "
        "FLAT and a parent/child model is a human decision; "
        "identity code NY (Penn Station New York) is on 2 rows, ids 109, P109"
    )


def test_njt_static_identity_leaves_a_coded_parent_to_the_shape_watch():
    """Only the PARENT carries NY here, and the parser keeps no marker for a parent by
    design (njt_static._parse_stops places blank and "0" rows only). The identity check
    asks for the app's marker only of a row the parser places, so it is satisfied, and
    the run is the shape watch's WARN alone: the app still shows Penn's platform, and
    whether the markers should become the parents is the human decision that WARN
    asks for."""
    result, parsed = _check_njt_stops(_parent_and_child(""))
    assert "109" in parsed["stops"] and "P109" not in parsed["stops"]
    assert result.status == cm.WARN, result.detail
    assert _reasons(result) == (
        "stops.txt now USES location_type, parent_station; the loader treats this feed as "
        "FLAT and a parent/child model is a human decision"
    )


def test_njt_static_identity_fails_and_the_header_watch_names_the_cause_without_stop_code():
    """stop_code dropped from the header and every row: both codes are missing (the
    symptom, FAIL) and the header watch says why (the cause, WARN), the same pairing
    stop_lat has with the stop floor."""
    header, rows = _capture_stops()
    result, _parsed = _check_njt_stops(_stops_txt([c for c in header if c != "stop_code"], rows))
    assert result.status == cm.FAIL, result.detail
    assert "identity code NY (Penn Station New York) missing from stops.txt" in result.detail
    assert "identity code NP (Newark Penn Station) missing from stops.txt" in result.detail
    assert (
        "stops.txt header no longer carries stop_code, which the identity check reads on every row"
    ) in result.detail


def test_distance_m_is_the_haversine_on_the_mean_earth_radius():
    """A degree of latitude on a sphere of the mean radius is 2 pi R / 360, 111,195 m,
    so 0.009 degrees is 1,000.76 m; and Penn to Newark Penn is the 14.6 km the
    constants' points are apart."""
    assert cm._distance_m(40.0, -74.0, 40.009, -74.0) == pytest.approx(1000.756, abs=0.001)
    assert cm._distance_m(40.0, -74.0, 40.0, -74.0) == 0.0
    (_, _, ny_lat, ny_lon), (_, _, np_lat, np_lon) = cm.NJT_IDENTITY_STOPS
    assert cm._distance_m(ny_lat, ny_lon, np_lat, np_lon) == pytest.approx(14613, abs=1)


def test_njt_static_thin_feeds_fail_their_floors():
    thin_routes = _NJT_ROUTES.splitlines()[0] + "\n1,R1,Line 1,113,EF3E42,\n"
    result, _parsed = _check_njt(_njt_fetch(**{NJT_DATA: _njt_zip(**{"routes.txt": thin_routes})}))
    assert result.status == cm.FAIL
    # The reasons alone: njt-static's members clause names routes.txt on every download.
    assert _reasons(result) == "only 1 routes (< 10)"


# --- the service-date band, at every edge -----------------------------------


@pytest.mark.parametrize(
    ("offset_days", "expected"),
    [
        (365, cm.PASS),
        (cm.NJT_SERVICE_WARN_DAYS, cm.PASS),  # exactly at the edge: not yet a warning
        (cm.NJT_SERVICE_WARN_DAYS - 1, cm.WARN),
        (1, cm.WARN),
        (0, cm.WARN),  # last service day is TODAY: still servable, but say so loudly
        (-1, cm.FAIL),  # expired yesterday
        (-400, cm.FAIL),
    ],
)
def test_njt_service_date_bands(offset_days, expected):
    """THE BAND THE VALIDATOR DELEGATES TO THIS CHECK. njt_static's guard draws the
    hard line (it refuses to promote a feed that leads today by nothing); this warns
    while the edge approaches, so a human sees it a month out rather than the
    morning it lands. Offset 0 is deliberately a WARN and not a FAIL: a feed whose
    last service day is today is running trains right now."""
    last = (datetime.fromtimestamp(NJT_NOW, feeds.NYC_TZ) + timedelta(days=offset_days)).strftime(
        "%Y%m%d"
    )
    status, detail = cm._njt_service_status(last, NJT_NOW, feeds.NYC_TZ)
    assert status == expected, detail


def test_njt_service_date_of_nothing_fails():
    status, detail = cm._njt_service_status(None, NJT_NOW, feeds.NYC_TZ)
    assert status == cm.FAIL
    assert "no service days" in detail


def test_njt_service_date_that_is_not_a_date_warns_rather_than_aborting():
    """Shaped right, not a date. Not this check's to police, and certainly not
    something to abort the whole monitor run over."""
    status, _detail = cm._njt_service_status("20261332", NJT_NOW, feeds.NYC_TZ)
    assert status == cm.WARN


def test_njt_static_expired_service_fails_the_whole_check():
    fetch = _njt_fetch(**{NJT_DATA: _njt_zip(last_service="20250101")})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert "service ended" in result.detail


# ---------------------------------------------------------------------------
# The workflow's own wiring for the credentialed check
# ---------------------------------------------------------------------------


def _monitor_step(workflow: dict) -> dict:
    """The step that runs the monitor, found by its name. Not the last step: since the
    push (monitor_push.py) the last steps are the ones that run only when the job failed,
    and a test that took steps[-1] would read an alarm step's env as the monitor's."""
    (step,) = [
        s for s in workflow["jobs"]["monitor"]["steps"] if s.get("name") == "Run contract monitor"
    ]
    return step


def test_the_monitor_workflow_declares_the_environment_its_njt_secrets_live_in():
    """NJT_USERNAME and NJT_PASSWORD are ENVIRONMENT secrets on an environment named
    "monitor", not repository secrets, and that distinction has exactly one failure
    mode: environment secrets resolve only for a job that DECLARES the environment.
    Drop `environment: monitor` and the two `secrets.NJT_*` mappings quietly become
    empty strings, the njt-static check WARN-skips forever, and the run stays green
    while checking nothing.

    That is indistinguishable from a deliberate opt-out by design (the WARN-skip is
    the same either way), which is exactly why it needs a test rather than a
    reader's attention. The assertion is the COUPLING, not the presence of one line:
    a job that references NJT secrets must declare the environment, so removing
    either half fails here.

    Read from the workflow file rather than hardcoded, the same way
    test_static_warmup_retries_land_inside_the_healthcheck_window reads
    railway.json: a test that restates the config cannot notice the config changing.
    """
    import yaml

    workflow = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / ".github/workflows/contract-monitor.yml").read_text()
    )
    job = workflow["jobs"]["monitor"]
    env_block = _monitor_step(workflow)["env"]

    njt_from_secrets = {
        name: value
        for name, value in env_block.items()
        if name.startswith("NJT_") and "secrets." in str(value)
    }
    assert set(njt_from_secrets) == {"NJT_USERNAME", "NJT_PASSWORD"}, (
        "the monitor job must map both NJ Transit credentials from secrets, or the "
        f"njt-static check can never run: got {sorted(njt_from_secrets)}"
    )
    assert job.get("environment") == "monitor", (
        "the monitor job maps NJT_* ENVIRONMENT secrets, so it must declare "
        "`environment: monitor`. Without the declaration those secrets resolve to "
        "empty strings and njt-static WARN-skips forever while the run stays green."
    )


def test_the_monitor_workflow_asks_for_the_mint_as_an_unticked_dispatch_input():
    """THE WORKFLOW HALF OF THE MINT RULE (njt_mint_permitted reads MONITOR_NJT_MINT, and
    only the workflow decides what lands there). A default of true, a literal "true" in the
    mapping, or a renamed input would make every dispatch mint or none of them, and no test
    of the rule's own arms could see it. Read from the file, as the test above is."""
    import yaml

    workflow = yaml.safe_load(
        (Path(__file__).resolve().parents[2] / ".github/workflows/contract-monitor.yml").read_text()
    )
    # PyYAML reads the bare key `on` as the boolean True.
    dispatch = workflow[True]["workflow_dispatch"]
    njt_mint = dispatch["inputs"]["njt_mint"]
    assert (njt_mint["type"], njt_mint["default"]) == ("boolean", False)
    assert "one of the account's ten a day, shared with production" in njt_mint["description"]
    env_block = _monitor_step(workflow)["env"]
    assert env_block["MONITOR_NJT_MINT"] == "${{ inputs.njt_mint }}"
    assert cm.NJT_MINT_VAR == "MONITOR_NJT_MINT"


# ---------------------------------------------------------------------------
# The workflow's push step (backend/scripts/monitor_push.py, the design's Q5 (a))
# ---------------------------------------------------------------------------

_WORKFLOW_PATH = Path(__file__).resolve().parents[2] / ".github/workflows/contract-monitor.yml"


def _workflow_steps() -> list[dict]:
    import yaml

    return yaml.safe_load(_WORKFLOW_PATH.read_text())["jobs"]["monitor"]["steps"]


def _push_step() -> dict:
    (step,) = [s for s in _workflow_steps() if s.get("name") == "Push the failure to ntfy"]
    return step


def test_the_push_step_follows_every_check_and_can_never_change_the_runs_result():
    """After every check, so it sees every failure before it, and only the fallback
    (monitor_issue.py) after it; `failure()`, so it runs only on a red job and never on a
    green one, which is why it needs no continue-on-error to leave the result as it was:
    without one a push that was not delivered shows red, which runs the fallback. The
    timeout bounds how long it holds the run. Each is one line a later edit could drop,
    so each is asserted as the file has it."""
    steps = _workflow_steps()
    push = _push_step()
    assert steps[-2] == push
    assert steps[-1]["name"] == "Open an issue when the push was not delivered"
    assert push["id"] == "push"
    assert push["if"] == "${{ failure() }}"
    assert "continue-on-error" not in push
    assert push["timeout-minutes"] == 2
    assert push["run"] == "python3 backend/scripts/monitor_push.py"
    assert "working-directory" not in push


def test_the_push_step_maps_the_topic_and_no_other_secret():
    """The push step holds the one secret that is the push's whole lock. Mapping any
    other (an NJ Transit credential, the bus key) into a step that posts to an outside
    service would put it a typo away from leaving; the whole file names NTFY_TOPIC once."""
    push = _push_step()
    assert push["env"] == {
        "NTFY_TOPIC": "${{ secrets.NTFY_TOPIC }}",
        "MONITOR_PUSH_FILE": "${{ runner.temp }}/monitor-push.json",
        "MONITOR_PUSH_TEST": "${{ inputs.push_test }}",
        "MONITOR_ISSUE_TEST": "${{ inputs.issue_test }}",
    }
    text = _WORKFLOW_PATH.read_text()
    assert text.count("secrets.NTFY_TOPIC") == 1
    push_block = text[
        text.index("      - name: Push the failure to ntfy") : text.index(
            "      - name: Open an issue when the push was not delivered"
        )
    ]
    assert push_block.count("secrets.") == 1


def test_the_monitor_hands_its_fails_to_the_push_on_one_path():
    monitor = _monitor_step({"jobs": {"monitor": {"steps": _workflow_steps()}}})
    push = _push_step()
    assert monitor["env"][cm.PUSH_FILE_VAR] == "${{ runner.temp }}/monitor-push.json"
    assert monitor["env"][cm.PUSH_FILE_VAR] == push["env"][cm.PUSH_FILE_VAR]


def test_a_push_test_runs_no_check_and_fails_on_purpose_before_any():
    """push_test sends a test push without a real failure: the step straight after
    checkout fails on purpose, and every step from setup-python to the monitor carries
    `!inputs.push_test` itself, so no fetch and no mint happens whatever the order."""
    import yaml

    workflow = yaml.safe_load(_WORKFLOW_PATH.read_text())
    push_test = workflow[True]["workflow_dispatch"]["inputs"]["push_test"]
    assert push_test == {
        "description": "Send a TEST push through ntfy and run NO checks: no upstream fetch "
        "and no mint. The run ends red on purpose, so that the push step runs.",
        "type": "boolean",
        "default": False,
    }
    steps = workflow["jobs"]["monitor"]["steps"]
    assert [s.get("name") or s.get("uses") or s.get("run") for s in steps] == [
        "actions/checkout@v7",
        "Fail on purpose for a push or issue test",
        "actions/setup-python@v7",
        "pip install -r backend/requirements-lock.txt",
        "Run contract monitor",
        "Push the failure to ntfy",
        "Open an issue when the push was not delivered",
    ]
    deliberate = steps[1]
    assert deliberate["if"] == "${{ inputs.push_test || inputs.issue_test }}"
    assert deliberate["run"].rstrip().endswith("\nexit 1")
    assert [s.get("if") for s in steps[2:5]] == [
        "${{ !inputs.push_test && !inputs.issue_test }}"
    ] * 3
    assert "if" not in steps[0]


# ---------------------------------------------------------------------------
# main()'s push file
# ---------------------------------------------------------------------------


def test_push_file_body_carries_only_the_fails_in_order_and_the_counts():
    results = [
        cm.Result("a", cm.PASS, "p"),
        cm.Result("b", cm.FAIL, "first | fail"),
        cm.Result("c", cm.WARN, "w"),
        cm.Result("d", cm.FAIL, "second"),
    ]
    assert cm.push_file_body(results) == (
        '{"fails": [{"name": "b", "detail": "first | fail"}, {"name": "d", "detail": '
        '"second"}], "counts": {"fail": 2, "warn": 1, "checks": 4}}'
    )


@pytest.mark.parametrize(
    "results",
    [
        [],
        [cm.Result("a", cm.PASS, "p")],
        [cm.Result("a", cm.WARN, "w"), cm.Result("b", cm.WARN, "w")],
        [cm.Result("a", cm.PASS, "p"), cm.Result("b", cm.WARN, "w")],
    ],
    ids=["none", "pass-only", "warn-only", "pass-and-warn"],
)
def test_push_file_body_is_none_without_a_fail(results):
    assert cm.push_file_body(results) is None


_ALL_WARN = [cm.Result("x", cm.WARN, "w")]
_ONE_FAIL = [
    cm.Result("a", cm.PASS, "p"),
    cm.Result("b", cm.WARN, "w"),
    cm.Result("c", cm.FAIL, "f"),
]


def _drive_main(monkeypatch, results, env, verdict=None):
    """main() over a stubbed _run_all, with the push variables exactly as given. No verdict
    rides with these results unless one is given (None), which main() hands the push file
    as a loud run."""
    monkeypatch.setattr(cm, "make_httpx_fetcher", lambda: None)
    monkeypatch.setattr(cm, "_run_all", lambda *a, **k: (list(results), verdict))
    for name in ("GITHUB_STEP_SUMMARY", cm.PUSH_FILE_VAR):
        monkeypatch.delenv(name, raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    return cm.main()


@pytest.mark.parametrize(
    ("results", "exit_code", "written", "printed"),
    [
        (_ALL_WARN, 0, None, "WARN  x: w\n\n0 FAIL, 1 WARN, 1 checks total\n"),
        (
            [cm.Result("a", cm.PASS, "p")],
            0,
            None,
            "PASS  a: p\n\n0 FAIL, 0 WARN, 1 checks total\n",
        ),
        (
            _ONE_FAIL,
            1,
            '{"fails": [{"name": "c", "detail": "f"}], '
            '"counts": {"fail": 1, "warn": 1, "checks": 3}}',
            "PASS  a: p\nWARN  b: w\nFAIL  c: f\n\n1 FAIL, 1 WARN, 3 checks total\n",
        ),
    ],
    ids=["warn-only", "pass-only", "one-fail"],
)
def test_main_writes_the_push_file_only_on_a_fail_and_exits_as_before(
    monkeypatch, tmp_path, capsys, results, exit_code, written, printed
):
    """The file exists exactly when a check FAILed, and main() returns and prints the
    same with the variable set as without it: not one line about the push."""
    path = tmp_path / "monitor-push.json"
    assert _drive_main(monkeypatch, results, {cm.PUSH_FILE_VAR: str(path)}) == exit_code
    assert capsys.readouterr().out == printed
    assert (path.read_text(encoding="utf-8") if path.exists() else None) == written
    assert _drive_main(monkeypatch, results, {}) == exit_code
    assert capsys.readouterr().out == printed
    assert sorted(p.name for p in tmp_path.iterdir()) == (["monitor-push.json"] if written else [])


@pytest.mark.parametrize(
    ("where", "error"),
    [("a-directory", "IsADirectoryError"), ("a-missing-parent", "FileNotFoundError")],
)
def test_a_push_file_write_error_changes_nothing_but_one_line(
    monkeypatch, tmp_path, capsys, where, error
):
    """A file for a notification is not one of the run's checks. Failing to write it
    prints one line and leaves the exit code, the lines, the job summary and the counts
    line exactly as they were. The summary ends, as every summary does since Release 2's
    Step 2 (ruling 5), with a blank line and the alarm line: loud here, since no verdict
    rides with these results."""
    path = tmp_path if where == "a-directory" else tmp_path / "gone" / "monitor-push.json"
    summary = tmp_path / "summary.md"
    env = {cm.PUSH_FILE_VAR: str(path), "GITHUB_STEP_SUMMARY": str(summary)}
    assert _drive_main(monkeypatch, _ONE_FAIL, env) == 1
    assert capsys.readouterr().out == (
        "PASS  a: p\n"
        "WARN  b: w\n"
        "FAIL  c: f\n"
        f"::warning::could not write the push file ({error}); this run's result is unchanged\n"
        "\n"
        "1 FAIL, 1 WARN, 3 checks total\n"
    )
    assert summary.read_text(encoding="utf-8") == (
        "| Check | Status | Detail |\n"
        "| --- | --- | --- |\n"
        "| a | PASS | p |\n"
        "| b | WARN | w |\n"
        "| c | FAIL | f |\n"
        "\n"
        "Alarm: loud, a high-priority push: 1 FAIL\n"
    )


# ---------------------------------------------------------------------------
# The alarm line under the job summary's table (Release 2, Step 2's ruling 5; PR #162's F7)
# ---------------------------------------------------------------------------


def _stale_feed(name, label):
    """A feed production serves past the cutoff, as the quiet verdict names it; only the
    label is printed, so the numbers are any production could serve."""
    return cm.StaleFeed(name, label, 11.1, 171.9, "", (), 0, 817.0)


def _healthz_only():
    """A run whose one FAIL is production:healthz, beside a PASS and a WARN."""
    return [
        cm.Result("subway-static", cm.PASS, "p"),
        cm.Result("bus-realtime", cm.WARN, "w"),
        cm.Result("production:healthz", cm.FAIL, "degraded: feed-content-stale"),
    ]


def _loud(*reasons):
    return cm.UpstreamVerdict(quiet=False, reasons=reasons, feeds=())


@pytest.mark.parametrize(
    "results",
    [
        [],
        [cm.Result("a", cm.PASS, "p")],
        [cm.Result("a", cm.PASS, "p"), cm.Result("b", cm.WARN, "w")],
    ],
    ids=["no-lines", "pass", "pass-and-warn"],
)
def test_the_alarm_line_is_none_without_a_fail(results):
    """Nothing is pushed without a FAIL, whatever a verdict would say."""
    for verdict in (None, _loud("production:healthz is not a FAIL")):
        assert cm.alarm_line(results, verdict) == "Alarm: none, no FAIL, so nothing is pushed\n"


def test_the_alarm_line_names_the_feeds_a_quiet_verdict_names():
    """RUN 496's SHAPE, the push PR #162 made quiet: the feeds in the verdict's order."""
    one = cm.UpstreamVerdict(True, ("why",), (_stale_feed("railroads", "railroads (LIRR)"),))
    assert cm.alarm_line(_healthz_only(), one) == (
        "Alarm: quiet, a low-priority push and no issue: upstream only (railroads (LIRR))\n"
    )
    two = cm.UpstreamVerdict(
        True,
        ("why", "why"),
        (_stale_feed("railroads", "railroads (LIRR)"), _stale_feed("subways", "subways")),
    )
    assert cm.alarm_line(_healthz_only(), two) == (
        "Alarm: quiet, a low-priority push and no issue: upstream only "
        "(railroads (LIRR), subways)\n"
    )


@pytest.mark.parametrize(
    "fails,count",
    [(["njt-static"], "1 FAIL"), (["a", "b", "c", "production:healthz"], "4 FAILs")],
)
def test_the_alarm_line_counts_the_fails_of_a_loud_run(fails, count):
    """Loud, with the FAILs counted; with no verdict (main() before _run_all gave one) or a
    loud one whose run has a FAIL beside production:healthz, no reasons follow."""
    results = [cm.Result("p", cm.PASS, "")] + [cm.Result(name, cm.FAIL, "f") for name in fails]
    verdict = _loud("a FAIL besides production:healthz: " + ", ".join(fails))
    for given in (None, verdict):
        assert cm.alarm_line(results, given) == f"Alarm: loud, a high-priority push: {count}\n"


def test_the_alarm_line_says_why_a_lone_stale_feed_is_loud():
    """THE CASE THE LINE WAS OWED FOR (PR #162's F7, option (b)): production:healthz is the
    only FAIL, on feed-content-stale, and the verdict is loud for a reason of a feed's,
    which until this line was shown nowhere. Every reason, in the verdict's order."""
    verdict = _loud(
        "railroads (LIRR): production's poll is 120.0s old, past the app's 90s",
        "subways: this run has no direct read of it",
    )
    assert cm.alarm_line(_healthz_only(), verdict) == (
        "Alarm: loud, a high-priority push: 1 FAIL; production:healthz, the only FAIL, "
        "reports feed-content-stale, and the run is loud because: railroads (LIRR): "
        "production's poll is 120.0s old, past the app's 90s; "
        "subways: this run has no direct read of it\n"
    )


@pytest.mark.parametrize(
    "reasons",
    [
        ("production:healthz also fails on subway-groups-down", cm._NOT_STALE),
        (cm._NOT_STALE,),
        (cm._NO_CLASSIFICATION,),
    ],
    ids=["other-code", "not-stale", "no-classification"],
)
def test_the_alarm_line_gives_no_reasons_when_the_fail_is_not_a_stale_feed(reasons):
    """production:healthz the only FAIL, but not on feed-content-stale (or with no
    classification read at all): the line it explains is not this run's, so it counts."""
    assert cm._NOT_STALE == "production:healthz does not report feed-content-stale"
    assert cm._NO_CLASSIFICATION == "production:healthz has no classification to read"
    assert cm.alarm_line(_healthz_only(), _loud(*reasons)) == (
        "Alarm: loud, a high-priority push: 1 FAIL\n"
    )


def test_the_alarm_line_names_another_code_failing_beside_a_stale_feed():
    """The review round's wording finding: production:healthz the only FAIL, reporting
    feed-content-stale and another failing code beside it. The line says what holds, that
    the one FAIL reports feed-content-stale, and the verdict's reasons name the other code;
    it does not call the stale feed the FAIL's whole cause."""
    verdict = _loud("production:healthz also fails on subway-groups-down")
    assert cm.alarm_line(_healthz_only(), verdict) == (
        "Alarm: loud, a high-priority push: 1 FAIL; production:healthz, the only FAIL, "
        "reports feed-content-stale, and the run is loud because: production:healthz also "
        "fails on subway-groups-down\n"
    )


def test_the_alarm_line_escapes_a_pipe_as_a_table_cell_does():
    """A reason carries a feed's poll error off the wire, and the line sits under the
    table, so a pipe in it is escaped as format_summary_table escapes one."""
    verdict = _loud("buses: production's poll carries an error (HTTP 502 | upstream)")
    assert cm.alarm_line(_healthz_only(), verdict) == (
        "Alarm: loud, a high-priority push: 1 FAIL; production:healthz, the only FAIL, "
        "reports feed-content-stale, and the run is loud because: buses: production's poll "
        "carries an error (HTTP 502 \\| upstream)\n"
    )


@pytest.mark.parametrize(
    "results,verdict,alarm",
    [
        (_ALL_WARN, None, "Alarm: none, no FAIL, so nothing is pushed\n"),
        (_ONE_FAIL, None, "Alarm: loud, a high-priority push: 1 FAIL\n"),
        (
            _healthz_only(),
            cm.UpstreamVerdict(True, ("why",), (_stale_feed("railroads", "railroads (LIRR)"),)),
            "Alarm: quiet, a low-priority push and no issue: upstream only (railroads (LIRR))\n",
        ),
        (
            _healthz_only(),
            _loud("ferry: this run has no direct read of it"),
            "Alarm: loud, a high-priority push: 1 FAIL; production:healthz, the only FAIL, "
            "reports feed-content-stale, and the run is loud because: ferry: this run has "
            "no direct read of it\n",
        ),
    ],
    ids=["none", "loud", "quiet", "loud-with-reasons"],
)
def test_main_writes_the_table_a_blank_line_and_the_alarm_line(
    monkeypatch, tmp_path, capsys, results, verdict, alarm
):
    """In the job summary and nowhere else (ruling 5): the table, a blank line so markdown
    ends the table before it, and the line, over the verdict _run_all handed main(). The
    run log is the lines and the counts, as before."""
    summary = tmp_path / "summary.md"
    exit_code = 1 if any(r.status == cm.FAIL for r in results) else 0
    assert _drive_main(monkeypatch, results, {"GITHUB_STEP_SUMMARY": str(summary)}, verdict) == (
        exit_code
    )
    assert summary.read_text(encoding="utf-8") == cm.format_summary_table(results) + "\n" + alarm
    assert "Alarm" not in capsys.readouterr().out


def test_a_summary_that_cannot_be_written_still_leaves_the_fails_for_the_push(
    monkeypatch, tmp_path
):
    """The push file is written before the job summary, so a summary write that raises,
    as it did before this branch, leaves the push its FAIL lines rather than "did not
    finish"."""
    path = tmp_path / "monitor-push.json"
    env = {cm.PUSH_FILE_VAR: str(path), "GITHUB_STEP_SUMMARY": str(tmp_path)}
    with pytest.raises(IsADirectoryError):
        _drive_main(monkeypatch, _ONE_FAIL, env)
    assert path.read_text(encoding="utf-8") == (
        '{"fails": [{"name": "c", "detail": "f"}], "counts": {"fail": 1, "warn": 1, "checks": 3}}'
    )


def test_the_genuine_run_with_no_deployment_url_still_exits_1_and_hands_over_its_fails(
    monkeypatch, tmp_path
):
    """The third case of test_exit_code_is_zero_for_all_warn_and_one_for_any_fail, the
    genuine run_all with MONITOR_STATUS_URL unset, with the push file set: the exit code
    is the 1 it always was, and the FAIL that names the missing URL reaches the file."""

    def fake_fetcher():
        def _fetch(url, headers=None, params=None, files=None):
            return cm.FetchResult(500, b"")

        return _fetch

    monkeypatch.setattr(cm, "make_httpx_fetcher", fake_fetcher)
    monkeypatch.setattr(cm.time, "sleep", lambda _s: None)
    unset = ("MONITOR_STATUS_URL", "MONITOR_SKIP_PRODUCTION", "GITHUB_STEP_SUMMARY")
    for name in unset + ("MTA_BUS_API_KEY", "NJT_USERNAME", "NJT_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    path = tmp_path / "monitor-push.json"
    monkeypatch.setenv(cm.PUSH_FILE_VAR, str(path))
    assert cm.main() == 1
    handed = json.loads(path.read_text(encoding="utf-8"))
    # Every upstream answers 500 and NJ Transit and the bus feed have no credentials, so
    # each fetching check FAILs, those three WARN-skip, and production collapses to its
    # one unmonitored line: no clock or service hour moves any of them.
    assert [f["name"] for f in handed["fails"]] == [
        "subway-static",
        "railroad-static",
        "path-static",
        "ferry-static",
        "subway-realtime",
        "railroad-realtime",
        "path-realtime",
        "ferry-realtime",
        "alerts-realtime",
        "production",
    ]
    assert handed["fails"][-1]["detail"].startswith("MONITOR_STATUS_URL is not set")
    assert handed["counts"] == {"fail": 10, "warn": 3, "checks": 13}


def test_the_check_warn_skips_on_the_empty_strings_a_missing_secret_resolves_to():
    """The other half of the pair above, at the code boundary.

    GitHub renders an unavailable secret as an EMPTY STRING rather than leaving the
    variable unset, so "credentials absent" reaches run_all as "" and not as None. A
    guard written with `is None` would pass every test that hands it None and then
    run the real check with empty credentials in every fork and pull request
    context, which is the one place this must not happen.

    Driven through run_all rather than check_njt_static directly, because the
    empty-string value has to survive the env plumbing too: an `env.get(name) or
    default` anywhere on that path would turn "" into something else.
    """
    fetch = FakeFetcher({})
    results = cm.run_all(
        fetch,
        NO_SLEEP,
        1000.0,
        env={
            "NJT_USERNAME": "",
            "NJT_PASSWORD": "",
            "MONITOR_SKIP_PRODUCTION": "1",
            **SCHEDULED_RUN,
        },
    )
    njt = [r for r in results if r.name == "njt-static"]
    assert len(njt) == 1
    assert njt[0].status == cm.WARN
    assert "not set" in njt[0].detail
    # Scoped to NJT: the other checks in run_all fetch their own upstreams through
    # this same fake, so a blanket "no calls" assertion would be about them.
    njt_calls = [url for url, _h, _p in fetch.calls if "njtransit" in url or "/njt/" in url]
    assert njt_calls == [], f"empty credentials must reach no NJT endpoint, got {njt_calls}"
    assert all(form is None for form in fetch.forms), (
        "no POST should have been attempted at all: NJ Transit is the only source "
        "that posts, and it was skipped"
    )


# ---------------------------------------------------------------------------
# Runner wiring / hermeticity
# ---------------------------------------------------------------------------


def test_run_all_is_hermetic_and_names_every_check():
    # Every fetch fails (500); no test double reaches the network. The run should
    # still produce one result per check without raising, exercising the wiring.
    class AllFail:
        def __init__(self):
            self.calls = 0

        def __call__(self, url, headers=None, params=None, files=None):
            self.calls += 1
            return cm.FetchResult(500, b"")

    fetch = AllFail()
    results = cm.run_all(fetch, NO_SLEEP, 1000.0, env={})
    names = {r.name for r in results}
    for expected in (
        "subway-static",
        "railroad-static",
        "path-static",
        "ferry-static",
        "njt-static",
        "subway-realtime",
        "railroad-realtime",
        "path-realtime",
        "ferry-realtime",
        "alerts-realtime",
        "njt-realtime",
        "bus-realtime",
        "production",
    ):
        assert expected in names
    assert fetch.calls > 0  # it did try to fetch, via the injected fake only


def test_run_all_unset_status_url_produces_a_production_fail():
    # The wiring end of the change: run_all must pass the unset variable through so
    # the section fails, rather than the old silent WARN-skip.
    class AllFail:
        def __call__(self, url, headers=None, params=None, files=None):
            return cm.FetchResult(500, b"")

    results = cm.run_all(AllFail(), NO_SLEEP, 1000.0, env={})
    production = [r for r in results if r.name.startswith("production")]
    assert len(production) == 1
    assert production[0].status == cm.FAIL
    assert "MONITOR_STATUS_URL" in production[0].detail


def test_run_all_honors_the_explicit_skip_variable():
    # Any non-empty value opts out, the usual shell-variable convention.
    class AllFail:
        def __call__(self, url, headers=None, params=None, files=None):
            return cm.FetchResult(500, b"")

    for value in ("1", "true", "yes"):
        results = cm.run_all(AllFail(), NO_SLEEP, 1000.0, env={"MONITOR_SKIP_PRODUCTION": value})
        production = [r for r in results if r.name.startswith("production")]
        assert len(production) == 1 and production[0].status == cm.WARN


def test_exit_code_is_zero_for_all_warn_and_one_for_any_fail(monkeypatch, tmp_path, capsys):
    # THE INVARIANT THIS PR RESTS ON: WARN never fails the run, FAIL always does.
    # Pinned at the main() level (not by re-deriving it from a Result list) so that
    # whoever next touches Result handling cannot regress the distinction silently.
    # The unset-variable case is included because that is precisely the run that used
    # to exit 0 while checking nothing at all.
    def fake_fetcher():
        def _fetch(url, headers=None, params=None, files=None):
            return cm.FetchResult(500, b"")

        return _fetch

    monkeypatch.setattr(cm, "make_httpx_fetcher", fake_fetcher)
    monkeypatch.setattr(cm.time, "sleep", lambda _s: None)
    # Unset before the FIRST main() call, not just before step 3: this suite runs
    # inside Actions, where GITHUB_STEP_SUMMARY points at the real job summary file,
    # and every main() below would otherwise append three synthetic result tables to
    # the CI run's own summary.
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)

    # 1. An all-WARN run exits 0. Force one by stubbing run_all to a WARN-only list,
    #    which keeps the assertion about main()'s exit rule rather than about which
    #    checks happen to warn today. main() reads _run_all, which run_all wraps, and no
    #    verdict rides with these results (None).
    monkeypatch.setattr(cm, "_run_all", lambda *a, **k: ([cm.Result("x", cm.WARN, "w")], None))
    monkeypatch.delenv("MONITOR_STATUS_URL", raising=False)
    assert cm.main() == 0

    # 2. A run containing any FAIL exits 1, even alongside passes and warns.
    monkeypatch.setattr(
        cm,
        "_run_all",
        lambda *a, **k: (
            [
                cm.Result("a", cm.PASS, "p"),
                cm.Result("b", cm.WARN, "w"),
                cm.Result("c", cm.FAIL, "f"),
            ],
            None,
        ),
    )
    assert cm.main() == 1

    # 3. And the real unset-variable path exits 1 through the genuine run_all, which
    #    is the regression this PR exists to prevent.
    monkeypatch.undo()
    monkeypatch.setattr(cm, "make_httpx_fetcher", fake_fetcher)
    monkeypatch.setattr(cm.time, "sleep", lambda _s: None)
    monkeypatch.delenv("MONITOR_STATUS_URL", raising=False)
    monkeypatch.delenv("MONITOR_SKIP_PRODUCTION", raising=False)
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    assert cm.main() == 1
    assert "MONITOR_STATUS_URL" in capsys.readouterr().out


def test_format_summary_table_escapes_pipes():
    rows = [cm.Result("x", cm.WARN, "a | b")]
    table = cm.format_summary_table(rows)
    assert "a \\| b" in table
    assert table.startswith("| Check | Status | Detail |")


# ---------------------------------------------------------------------------
# F1: the /healthz classification and the served_at replay witness
# ---------------------------------------------------------------------------


def test_the_monitor_watches_exactly_the_codes_the_probe_publishes():
    """THE COUPLING TEST that stands in for an import.

    PRODUCTION_HEALTH_CODES is mirrored rather than imported, matching what this
    file already does with PRODUCTION_ALERT_RETENTION_MAX_S and for the same
    reason: what the monitor DEMANDS of production must be its own statement, or
    editing the app quietly edits the monitor's expectations. Mirroring without
    this test would be strictly worse than importing, though, because teaching
    /healthz a new degraded state would leave the monitor silently not watching
    it, which is F1 happening again one level up. So the drift is caught here.
    """
    import models

    assert cm.PRODUCTION_HEALTH_CODES == models.HEALTH_DEGRADED_CODES


def test_the_probe_and_the_monitor_call_a_served_board_old_at_one_age():
    """THE SAME COUPLING, FOR A NUMBER. /healthz's observations-qualified and
    production:board-clock judge what riders are served at one band, the header check's
    REALTIME_STALE_S, and never at a rider's FEED_STALE_AFTER_S: a rider's "as of 2m
    ago" is information, and an operator is told at ten minutes. The monitor imports
    nothing from the app, so the app's copy is held to the monitor's here, and the
    rider's threshold is held below both."""
    import cache

    assert cache.OPERATOR_STALE_AFTER_S == cm.REALTIME_STALE_S
    assert cache.FEED_STALE_AFTER_S < cache.OPERATOR_STALE_AFTER_S


@pytest.mark.parametrize(
    "configured",
    ["https://app.example", "https://app.example/", "https://app.example/api/status"],
)
def test_the_health_url_comes_off_the_same_variable_in_every_form(configured):
    assert cm._resolve_health_url(configured) == _PROD_HEALTH


# ---- the four degraded states, each seen to fire ----


def test_the_quota_code_is_explained_in_words_and_the_others_are_not():
    """A CODE THAT READS LIKE AN OUTAGE AND IS NOT ONE NEEDS A SENTENCE. Every other
    code names something broken, so its name is the whole instruction. "njt-mint-quota"
    names a budget that is spent: the layer really is dark, nothing upstream is
    wrong, and the two obvious reactions (redeploy, or dispatch this workflow to
    check again) each spend one of the mints that ran out. So the summary says that,
    out of the monitor's OWN literal, keyed by a code from its own tuple. Nothing
    from the wire is echoed, which is the rule _check_production_health is built on.
    """
    fetch = _healthy_prod(health=_healthz_json(status="pass", degraded=["njt-mint-quota"]))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "njt-mint-quota" in health.detail
    assert "Eastern day" in health.detail and "not an NJ Transit outage" in health.detail

    # The others stay bare: a note per code would be a glossary nobody reads.
    other = _healthy_prod(health=_healthz_json(status="pass", degraded=["feed-content-stale"]))
    detail = next(
        r
        for r in cm.check_production(other, NO_SLEEP, 1000.0, _PROD_BASE)
        if r.name == "production:healthz"
    ).detail
    assert detail == "degraded: feed-content-stale"


def test_the_allowance_code_is_watched_and_explained_in_words():
    """PRODUCTION HOLDING AT ITS OWN ALLOWANCE (Audit 6, A01) reads like an outage and
    is not one, the quota code's case exactly, so it gets a sentence of its own in
    the monitor's voice: the instance has spent its own share for the Eastern day, the
    rest of the account's ten stay for the monitor and for operator work, and a
    redeploy fixes nothing: it is a fresh process with a fresh allowance, so against
    the same fault it spends up to four more, out of the monitor's own share. It is on
    the monitor's own roster (which the equality test above holds to the probe's) and
    never gating."""
    import models

    assert "njt-mint-allowance" in cm.PRODUCTION_HEALTH_CODES
    assert "njt-mint-allowance" not in models.HEALTH_GATING_CODES
    fetch = _healthy_prod(health=_healthz_json(status="pass", degraded=["njt-mint-allowance"]))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "njt-mint-allowance" in health.detail
    assert "own allowance" in health.detail and "Eastern day" in health.detail
    assert "not an NJ Transit outage" in health.detail
    assert "redeploy does not fix it" in health.detail
    assert "fresh allowance" in health.detail and "up to 4 more" in health.detail


def test_the_lines_code_is_watched_and_explained_in_words():
    """PRODUCTION SERVING WITHOUT LINES BY RULE (the two-mode rule). Its name says what
    riders lost and nothing of what to do: that over a publication that draws nothing the
    fault is upstream's and the running process takes the first that draws (Release 2, Step
    4b), whether upstream's draws being this same run's subway-static check to say; and that
    over one that draws every check of it reads unchanged and a redeploy is the cure. So it
    gets a sentence, out of the monitor's own literal. On the roster, never gating."""
    import models

    assert "subway-lines-degraded" in cm.PRODUCTION_HEALTH_CODES
    assert "subway-lines-degraded" not in models.HEALTH_GATING_CODES
    fetch = _healthy_prod(health=_healthz_json(status="pass", degraded=["subway-lines-degraded"]))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "subway-lines-degraded" in health.detail
    assert "without route lines" in health.detail and "degraded_members" in health.detail
    # Release 2's refresh re-fetches the subway's archive in a running process since its
    # Step 4b, so the note gives each case its own cure (item 68), where it said a running
    # process does not re-fetch and a redeploy was the only one.
    assert "re-fetch" not in health.detail
    assert (
        "names shapes.txt, the publication it serves draws nothing and the fault is "
        "upstream's: the static refresh checks the archive every hour and takes the first "
        "publication its gates accept whose shapes.txt draws, with no redeploy" in health.detail
    )
    assert (
        "when it names nothing, the lines failed to load from an archive that draws, the "
        "refresh reads that same publication as unchanged at every check, and a redeploy "
        "restores them" in health.detail
    )
    assert "subway-static check" in health.detail


def test_the_route_table_code_is_a_warn_naming_each_route_and_its_groups():
    """subway-route-unmapped (Amendment 1, Q1) was the one recognized code that WARNs, and
    njt-schedule-behind (2026-11-22) is the other: a
    route a live group served is missing from the route-to-group table, which asks for a
    row in the next deploy rather than a page. The WARN names each route and the groups
    that served it, read from /api/status's subway_unmapped_routes; a name that does not
    look like a route id or a group key is counted, never printed. Beside any other
    recognized code the run still FAILs."""
    import models

    assert cm._WARN_HEALTH_CODES == ("subway-route-unmapped", "njt-schedule-behind")
    assert "subway-route-unmapped" not in models.HEALTH_GATING_CODES
    unmapped = {"X9": ["NQRW"], "Y1": ["ACE", "BDFM"]}
    fetch = _healthy_prod(
        health=_healthz_json(degraded=["subway-route-unmapped"]), subway_unmapped_routes=unmapped
    )
    health = next(
        r
        for r in cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
        if r.name == "production:healthz"
    )
    assert (health.status, health.detail) == (
        cm.WARN,
        "degraded: subway-route-unmapped; "
        + cm._HEALTH_CODE_NOTES["subway-route-unmapped"]
        + "; not in the route-to-group table: route X9 (served by NQRW), "
        "route Y1 (served by ACE and BDFM)",
    )

    fetch = _healthy_prod(
        health=_healthz_json(degraded=["subway-groups-down", "subway-route-unmapped"]),
        subway_unmapped_routes={"<b>": ["NQRW"], "Z7": ["G G"], "W2": ["L"]},
    )
    health = next(
        r
        for r in cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
        if r.name == "production:healthz"
    )
    assert health.status == cm.FAIL
    assert health.detail.endswith(
        "not in the route-to-group table: route W2 (served by L), 2 with an unprintable name"
    )
    assert "<b>" not in health.detail and "G G" not in health.detail

    fetch = _healthy_prod(health=_healthz_json(degraded=["subway-route-unmapped"]))
    health = next(
        r
        for r in cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
        if r.name == "production:healthz"
    )
    assert health.status == cm.WARN
    assert health.detail.endswith(
        "/api/status names no route (subway_unmapped_routes is empty or unreadable)"
    )


@pytest.mark.parametrize(
    "code", [code for code in cm.PRODUCTION_HEALTH_CODES if code not in cm._WARN_HEALTH_CODES]
)
def test_every_degraded_code_fails_the_run(code):
    """Each state the probe can report has to reach a nonzero exit. Parametrized
    over the tuple itself so a code added to both sides without a witness cannot
    slip through: the new code gets a test the moment it is listed. The one code
    that WARNs instead is pinned by name in the test above, so a code cannot leave
    this list without a test being told."""
    fetch = _healthy_prod(health=_healthz_json(status="fail", degraded=[code]))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert code in health.detail


def test_a_failed_subway_static_group_fails_the_monitor_without_a_new_check():
    """F1's operator end, asserted rather than trusted. The branch that made
    trips.txt and stop_times.txt required members added no monitor code at all: it
    relies on the chain subway_static_status "failed" -> HEALTH_SUBWAY_STATIC_FAILED in
    /healthz degraded -> this check. Each link is held elsewhere (the status half in
    test_api's healthz code tests, the code-to-tuple half by the equality assertion
    above), and this is the link from the code to a nonzero exit, named for the case
    rather than generated from the tuple.

    WORTH ITS OWN TEST EVEN THOUGH test_every_degraded_code_fails_the_run is
    parametrized over the same tuple: that test proves every listed code fails the run,
    which is a property of the list. This one says the state F1 introduced is ON the
    list and reaches the operator, which is the claim "no new code, no new check"
    actually rests on. Delete subway-static-failed from PRODUCTION_HEALTH_CODES and the
    parametrized test simply stops generating a case for it, silently; this one fails."""
    assert "subway-static-failed" in cm.PRODUCTION_HEALTH_CODES
    fetch = _healthy_prod(health=_healthz_json(status="fail", degraded=["subway-static-failed"]))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "subway-static-failed" in health.detail
    # And it needs no prose of its own: the code names what broke, which is the rule
    # _HEALTH_CODE_NOTES exists to make exceptions to.
    assert "subway-static-failed" not in cm._HEALTH_CODE_NOTES


def test_a_degraded_probe_answering_503_is_read_not_called_unreachable():
    """/healthz replies 503 EXACTLY WHEN IT IS DEGRADED, so the one probe with
    something to say arrives as a non-200. Routed through _fetch_retrying it would
    come back as (None, "HTTP 503"), the body would be discarded, and the richest
    signal this check has would be reported as the poorest failure it can emit."""
    fetch = FakeFetcher(
        {
            _PROD_STATUS: [
                _status_json(served_at=_PROD_SERVED_AT),
                _status_json(served_at=_PROD_SERVED_AT + cm.PRODUCTION_REPLAY_PROBE_GAP_S),
            ],
            _PROD_HEALTH: cm.FetchResult(
                503, _healthz_json(status="fail", degraded=["bus-route-index-failed"])
            ),
        }
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "bus-route-index-failed" in health.detail
    assert "unreachable" not in health.detail


def test_several_degraded_states_are_all_named():
    codes = ["bus-route-index-failed", "feed-content-stale", "subway-groups-down"]
    fetch = _healthy_prod(health=_healthz_json(status="pass", degraded=codes))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    for code in codes:
        assert code in health.detail


def test_a_degraded_state_fails_the_run_even_while_the_probe_says_pass():
    """The non-gating codes ride a 200 with status "pass", because the status code
    answers whether this build may be promoted and a lagging upstream is not a
    reason to refuse one. Railway stops reading the probe once the deployment is
    live, so a 503 there would restart nothing anyway (models.HEALTH_GATING_CODES
    carries the citation). THE MONITOR IS THEREFORE THE ONLY READER THAT SEES A LIVE
    DEPLOYMENT'S DEGRADATION, and it is the stricter one on purpose: readiness and
    sickness are different questions and this one is asking the second."""
    fetch = _healthy_prod(health=_healthz_json(status="pass", degraded=["feed-content-stale"]))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL


# ---- the probe body itself ----


def test_a_probe_that_publishes_no_degraded_key_is_unwatched_not_healthy():
    """SILENCE MUST BE CHOSEN, NEVER DEFAULTED, the rule an unset
    MONITOR_STATUS_URL is already held to. A deployment running code from before
    the classification reports nothing, and reading that as "nothing wrong" would
    make an unwatched deployment indistinguishable from a healthy one."""
    fetch = _healthy_prod(health=json.dumps({"status": "pass"}).encode())
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "UNWATCHED" in health.detail


def test_unrecognized_codes_are_counted_and_never_quoted():
    """`degraded` is JSON from a URL pasted into a repository variable, and this
    detail is written to $GITHUB_STEP_SUMMARY, which GitHub RENDERS AS MARKDOWN.
    Echoing an unknown string there would let whatever answers that URL write into
    the job summary. The count still says "this deployment knows something I do
    not" without repeating it."""
    hostile = "[click me](https://evil.example) <img src=x onerror=alert(1)>"
    fetch = _healthy_prod(health=_healthz_json(status="fail", degraded=[hostile, "not-a-code"]))
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "2 unrecognized" in health.detail
    assert "evil.example" not in health.detail
    assert "onerror" not in health.detail
    # And nothing from the body survives into the rendered summary either.
    assert "evil.example" not in cm.format_summary_table(results)


@pytest.mark.parametrize(
    "body",
    [
        b"not json at all",
        b"null",
        b"[]",
        b'{"status": "pass", "degraded": "feed-content-stale"}',  # a string, not a list
        b'{"status": "pass", "degraded": [1, 2]}',  # a list of the wrong type
    ],
)
def test_a_malformed_probe_body_fails_its_own_line_only(body):
    fetch = _healthy_prod(health=body)
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    # Every other line still reported, so one bad probe cannot blind the rest.
    assert next(r for r in results if r.name == "production:statics").status == cm.PASS


@pytest.mark.parametrize("response", [500, 404, ConnectionError("boom")])
def test_an_unreachable_probe_is_a_fail(response):
    fetch = _healthy_prod(health=response)
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    health = next(r for r in results if r.name == "production:healthz")
    assert health.status == cm.FAIL
    assert "unreachable" in health.detail


# ---------------------------------------------------------------------------
# production:railroad-positions (6.3): how many trains are drawn, and how many are not
# ---------------------------------------------------------------------------


def _positions_line(fetch):
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    return next(r for r in results if r.name == "production:railroad-positions")


# The committed evening, as _status_json serves it: LIRR 27/6/11/0/24, MNR 33/0/0/0/0.
_HEALTHY_POSITIONS_DETAIL = "LIRR 27/6/11/0 drawn, 24 not shown; MNR 33/0/0/0 drawn, 0 not shown"
_MNR_STEPS = {"reported": 33, "estimated": 0, "qualified": 0, "placed": 0, "suppressed": 0}


def test_production_railroad_positions_pass_carries_the_counts():
    """THE GREEN PATH, and the counts are the whole deliverable. A deployment
    withholding 24 LIRR trains is healthy by every other line here: the feeds decode,
    the headers are fresh, the statics are ready. "24 not shown" in the job summary is
    what saves an operator from opening the map to find that out."""
    line = _positions_line(_healthy_prod())
    assert line.status == cm.PASS
    assert line.detail == _HEALTHY_POSITIONS_DETAIL


def test_production_railroad_positions_never_warns_on_a_count():
    """THE DECISION, pinned: no value of the five rungs moves this line off PASS, not
    even a railroad drawing nothing while withholding everything. 24 withheld trains is
    the committed evening with nothing wrong, so a band on `suppressed` would warn on
    every run, and a thin overnight LIRR is exactly the shape that draws zero. Nobody
    knows this distribution until open question 1's week of deployed measurement, and a
    line that flaps before its normal is known is the one an operator learns to ignore.
    Severity for the railroads stays where it already is: railroad-realtime on a feed
    that will not decode, production:healthz on observations-qualified."""
    withheld = {
        "LIRR": {"reported": 0, "estimated": 0, "qualified": 0, "placed": 0, "suppressed": 68},
        "MNR": {"reported": 0, "estimated": 0, "qualified": 0, "placed": 0, "suppressed": 0},
    }
    line = _positions_line(_healthy_prod(railroad_positions=withheld))
    assert line.status == cm.PASS
    assert line.detail == "LIRR 0/0/0/0 drawn, 68 not shown; MNR 0/0/0/0 drawn, 0 not shown"


def test_production_railroad_positions_absent_is_warn_and_never_fail():
    """A RELEASE OLDER THAN 6.3 serves no such key, and a JSON null reaches the same
    branch. That is a fact about the deployment, not about the railroads, so it is said
    once and never exits the run non-zero: this line adds detection, not severity, the
    rule production:njt-routes already states for itself."""
    line = _positions_line(_healthy_prod(railroad_positions=None))
    assert line.status == cm.WARN
    assert "older than 6.3" in line.detail


def test_production_railroad_positions_empty_is_warn_not_a_silent_pass():
    """models.py defaults the key to {}, so a deployment that has not yet completed a
    railroad poll serves an empty map. Passing on it would report counts nobody has,
    which is the rule production:alerts states: silence must be chosen, never
    defaulted."""
    line = _positions_line(_healthy_prod(railroad_positions={}))
    assert line.status == cm.WARN
    assert "no railroad has completed a poll" in line.detail


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param({"reported": 27, "estimated": 6, "qualified": 11, "placed": 0}, id="missing"),
        pytest.param({rung: 1 for rung in cm._LADDER_RUNGS} | {"suppressed": -1}, id="negative"),
        pytest.param({rung: 1 for rung in cm._LADDER_RUNGS} | {"placed": True}, id="bool"),
        pytest.param({rung: 1 for rung in cm._LADDER_RUNGS} | {"reported": "27"}, id="string"),
        pytest.param([27, 6, 11, 0, 24], id="not-a-map"),
    ],
)
def test_production_railroad_positions_unusable_counts_are_warn(steps):
    """A rung missing, negative, a bool, a string, or the whole block the wrong shape.
    A proxy or an error page in front of the deployment can answer with a differently
    shaped object, so a count that cannot be read is reported rather than printed as
    None, and the systems that DO read are still counted in the same detail."""
    line = _positions_line(_healthy_prod(railroad_positions={"LIRR": steps, "MNR": _MNR_STEPS}))
    assert line.status == cm.WARN
    assert "unusable counts: LIRR" in line.detail
    assert "MNR 33/0/0/0 drawn, 0 not shown" in line.detail, "a bad block hides no good one"


def test_production_railroad_positions_counts_an_unprintable_system_name():
    """SAME RULE AS production:njt-routes: what matches the safe pattern is named, what
    does not is COUNTED. This detail is written to $GITHUB_STEP_SUMMARY, which GitHub
    renders as markdown, and railroad_positions' keys arrive from a URL an operator
    pasted into a repository variable."""
    hostile = "[click](https://evil.example)"
    line = _positions_line(
        _healthy_prod(railroad_positions={hostile: _MNR_STEPS, "MNR": _MNR_STEPS})
    )
    assert line.status == cm.WARN
    assert "1 with an unprintable system name" in line.detail
    assert "evil.example" not in line.detail and "[click]" not in line.detail
    assert "evil.example" not in cm.format_summary_table([line])


def test_production_railroad_positions_counts_a_system_name_ending_in_a_newline():
    """THE ANCHOR, and why $ was not one. Python's $ also matches just BEFORE a final
    newline, so a key of "LEAK\\n" passed a pattern written to mean "safe characters and
    nothing else" and was interpolated verbatim. The test above misses it because a
    markdown link is unsafe in EVERY position; this payload is unsafe only in the last
    one. What a raw newline costs is asserted on the rendered table rather than argued:
    format_summary_table escapes the pipe and nothing else, so one newline ends the row
    mid-cell and every row after it is read by GitHub as something other than a table
    row, and format_lines' one-line-per-check promise breaks the same way."""
    line = _positions_line(
        _healthy_prod(railroad_positions={"LEAK\n": _MNR_STEPS, "MNR": _MNR_STEPS})
    )
    assert line.status == cm.WARN
    assert "1 with an unprintable system name" in line.detail
    assert "LEAK" not in line.detail and "\n" not in line.detail
    assert "MNR 33/0/0/0 drawn, 0 not shown" in line.detail, "a bad key hides no good one"
    # Two header rows and exactly one check row, not four lines with two of them adrift.
    assert len(cm.format_summary_table([line]).splitlines()) == 3
    assert len(cm.format_lines([line]).splitlines()) == 1


def test_production_railroad_positions_caps_how_many_systems_it_names():
    """THE DETAIL IS BOUNDED, because an unbounded one can silence the whole summary.
    The safe pattern bounds each name at 16 characters and not the NUMBER of them, and a
    system's phrase runs about 35 bytes, so 20,000 well-formed blocks wrote a ~700 KB
    PASS detail as one table row. GitHub caps a job summary at 1 MiB per step and drops
    everything past it, so that one row would take the FAIL rows about the same
    deployment down with it. Named up to the cap, the rest counted the way an
    unprintable name already is."""
    many = {f"SYS{n:05d}": _MNR_STEPS for n in range(20000)}
    line = _positions_line(_healthy_prod(railroad_positions=many))
    assert line.status == cm.PASS, "the cap is about printing, and changes no judgement"
    assert line.detail.count(" drawn, ") == cm._MAX_NAMED_SYSTEMS
    assert f"{20000 - cm._MAX_NAMED_SYSTEMS} more not named" in line.detail
    assert line.detail.startswith("SYS00000 33/0/0/0 drawn"), "sorted, so the cap is stable"
    assert len(line.detail) < 1000, f"{len(line.detail)} bytes in one summary row"


def test_production_railroad_positions_cap_spends_one_budget_and_changes_no_status():
    """THE UNUSABLE NAMES ARE WIRE-SUPPLIED TOO, so they share the one budget rather
    than getting a second uncapped list beside it. And the cap is applied AFTER every
    block is classified: a bad block past the cap is still counted, so it still WARNs,
    and truncating the print can never turn a WARN into a PASS."""
    blocks = {f"SYS{n:05d}": _MNR_STEPS for n in range(8)}
    blocks |= {f"BAD{n:05d}": {"reported": "27"} for n in range(100)}
    line = _positions_line(_healthy_prod(railroad_positions=blocks))
    assert line.status == cm.WARN
    assert line.detail.count(" drawn, ") == 8
    assert line.detail.count("BAD") == cm._MAX_NAMED_SYSTEMS - 8
    assert f"{100 - (cm._MAX_NAMED_SYSTEMS - 8)} more not named" in line.detail


def test_production_railroad_positions_docstring_enumerates_every_non_pass_arm():
    """THE DOCSTRING IS THE CONTRACT an operator reads before trusting the line, and it
    said the only non-PASS arm was the payload not being there to read, then named two.
    There are four, and the fourth is the one the sentence made invisible: a payload that
    IS there and mostly readable still WARNs on a good block under a 20-character system
    key, or on one count served as the string "27". The four arms are exercised here so
    the count in the prose cannot drift from the count in the code."""
    arms = {
        _positions_line(_healthy_prod(railroad_positions=shape)).status
        for shape in (
            None,
            [27, 6, 11, 0, 24],
            {},
            {"A" * 20: _MNR_STEPS},
            {"LIRR": {"reported": "27"}},
        )
    }
    assert arms == {cm.WARN}, "every arm below WARNs, and none of them fails the run"
    doc = cm._check_production_railroad_positions.__doc__
    assert "four non-PASS arms" in doc
    assert "The only non-PASS arm" not in doc, "the sentence that hid the fourth"
    assert 'the string "27"' in doc, "the fourth arm named concretely, not by category"


def test_production_railroad_positions_costs_no_fetch():
    """IT IS A FIELD OF THE PAYLOAD ALREADY PARSED, not another read of the deployment.
    test_production_accepts_both_url_forms pins the exact request sequence, and the
    2026-07-24 incident it records is what a fifth probe would have risked; this asserts
    the same thing from the other side, so a later rewrite that reaches for the network
    here fails with the reason attached."""
    fetch = _healthy_prod()
    before = len(fetch.calls)
    assert _positions_line(fetch).status == cm.PASS
    assert len(fetch.calls) - before == 5, "check_production's five reads, and not a sixth"


# ---------------------------------------------------------------------------
# production:njt-routes (15c): the deployment serves route lines, or says so
# ---------------------------------------------------------------------------


def _njt_routes_line(fetch):
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    return next(r for r in results if r.name == "production:njt-routes")


def test_production_njt_routes_pass_carries_the_counts():
    """THE GREEN PATH, and the counts are the deliverable. "12 routes, 480 points"
    is what makes the next run's "12 routes, 0 points" legible at a glance, so they
    are in the summary on the passing arm too, not only when something is wrong."""
    line = _njt_routes_line(_healthy_prod())
    assert line.status == cm.PASS
    assert line.detail == "12 routes, 480 points"


def test_production_njt_routes_empty_list_is_warn():
    """THE STATE 15c CHOSE, and the one nothing else could see. Route geometry is
    ADDITIVE: a publication carrying no shapes.txt still parses, still serves
    stations and trains, and still reaches njt_static="ready", so /api/njt-routes
    answers 200 with []. Every other production line reads green while the map has
    no NJ Transit lines on it at all."""
    line = _njt_routes_line(_healthy_prod(njt_routes=[]))
    assert line.status == cm.WARN
    assert "0 routes, 0 points" in line.detail
    assert "shapes.txt" in line.detail, "the detail must say what usually causes this"


def test_production_njt_routes_a_zero_point_route_is_warn():
    """A route SERVED with no geometry. Distinct from the empty list and worth its
    own line: eleven lines drawing and one missing is the shape a count alone
    hides, and /api/njt-routes' own docstring says a route with no geometry is
    normally ABSENT rather than present-and-empty, so seeing one is a change."""
    line = _njt_routes_line(_healthy_prod(njt_routes=[("1", 40), ("2", 0), ("3", 40)]))
    assert line.status == cm.WARN
    assert "3 routes, 80 points" in line.detail
    assert "1 of 3 routes carry NO points" in line.detail
    assert "route 2" in line.detail


def test_production_njt_routes_counts_an_unprintable_route_id():
    """SAME RULE AS production:healthz: what matches the safe pattern is named,
    what does not is COUNTED. This detail is written to $GITHUB_STEP_SUMMARY, which
    GitHub renders as markdown, and the payload comes from a URL an operator pasted
    into a repository variable."""
    hostile = "[click](https://evil.example)"
    line = _njt_routes_line(_healthy_prod(njt_routes=[("1", 40), (hostile, 0)]))
    assert line.status == cm.WARN
    assert "1 with an unprintable route id" in line.detail
    assert "evil.example" not in line.detail and "[click]" not in line.detail
    assert "evil.example" not in cm.format_summary_table([line])


def test_production_njt_routes_counts_a_route_id_ending_in_a_newline():
    """THE SAME ANCHOR HOLE, in a pattern that PREDATES contract 6.3, so this one was
    live in production:njt-routes rather than new. $ matches before a final newline, so
    "LEAK\\n" passed _SAFE_ROUTE_ID_RE and printed; \\Z does not. The rendered table is
    what the assertion reads, because one raw newline is what breaks it."""
    line = _njt_routes_line(_healthy_prod(njt_routes=[("1", 40), ("LEAK\n", 0)]))
    assert line.status == cm.WARN
    assert "1 with an unprintable route id" in line.detail
    assert "LEAK" not in line.detail and "\n" not in line.detail
    assert len(cm.format_summary_table([line]).splitlines()) == 3
    assert len(cm.format_lines([line]).splitlines()) == 1


def test_production_njt_routes_not_configured_is_not_an_empty_map():
    """A deployment with no NJ Transit credentials serves [] for a reason
    production:statics already reports and already accepts. Warning here too would
    manufacture a standing WARN on every deliberately-unconfigured deployment,
    which is how a monitor gets muted, so the state is read from the payload rather
    than guessed at from the empty list."""
    fetch = _healthy_prod(njt_static="not-configured", njt_routes=[])
    line = _njt_routes_line(fetch)
    assert line.status == cm.PASS
    assert "not-configured" in line.detail
    assert _PROD_NJT_ROUTES not in [call[0] for call in fetch.calls], (
        "an unconfigured deployment must not even be asked for route geometry"
    )


@pytest.mark.parametrize(
    "body",
    [500, b"not json at all", b'{"routes": []}', b"[1, 2, 3]"],
    ids=["unreachable", "non-json", "non-list", "no-objects"],
)
def test_production_njt_routes_never_fails_the_run(body):
    """NON-GATING ON EVERY ARM, including the malformed ones. Route lines are
    additive, so their absence must never exit the 6-hourly run non-zero and page
    someone; a deployment that is actually down is already red on
    production:status, which probes the same host. This line adds detection, not
    severity."""
    fetch = _healthy_prod()
    fetch.mapping[_PROD_NJT_ROUTES] = body
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    line = next(r for r in results if r.name == "production:njt-routes")
    assert line.status == cm.WARN, line.detail
    assert [r for r in results if r.status == cm.FAIL] == [], (
        "a malformed njt-routes response must not turn any other line red either"
    )


def test_production_njt_routes_sums_across_polylines_of_one_route():
    """A route's geometry is a LIST of polylines (a branching line has several), so
    the point count is the total across them. A per-route "does it have any
    polylines" test would call a route with three empty ones healthy."""
    body = json.dumps(
        [
            {"route": "1", "polylines": [[[40.7, -74.0], [40.8, -74.1]], [[40.9, -74.2]]]},
            {"route": "2", "polylines": [[], []]},
        ]
    ).encode()
    fetch = _healthy_prod()
    fetch.mapping[_PROD_NJT_ROUTES] = body
    line = next(
        r
        for r in cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
        if r.name == "production:njt-routes"
    )
    assert "2 routes, 3 points" in line.detail
    assert "route 2" in line.detail


# ---------------------------------------------------------------------------
# Contract 6.2: the served-observation code, and the board the monitor never read
# ---------------------------------------------------------------------------


def test_the_qualified_observations_code_is_explained_in_words():
    """The second code whose name does not say what to do. observations-qualified
    reports what riders are SHOWN, so the summary says that, out of the monitor's own
    literal, and says the two things an operator would otherwise get wrong. A redeploy
    fixes nothing about the cause; and because a feed failing since a deploy reaches the
    code only ten minutes after the new process first polls it, which waits for the feed's
    static data (Amendment 1's Q5; before it, never), a clean run inside that time proves
    nothing, so the note points at the surface that names such a feed at once. It also owns
    up to the known false positive models.HEALTH_OBSERVATIONS_QUALIFIED records, a quiet
    night on LIRR."""
    fetch = _healthy_prod(health=_healthz_json(status="pass", degraded=["observations-qualified"]))
    health = next(
        r
        for r in cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
        if r.name == "production:healthz"
    )
    assert health.status == cm.FAIL
    assert health.detail.startswith("degraded: observations-qualified; ")
    # THE OPERATOR'S BAND, spelled out, and never a rider's threshold.
    assert f"more than {int(cm.REALTIME_STALE_S)}s old" in health.detail
    assert "90s" not in health.detail
    assert "a redeploy fixes nothing about it" in health.detail
    assert "not proof of recovery" in health.detail
    assert "ten minutes after the new process first polls it" in health.detail
    assert "waits for the feed's static data" in health.detail
    assert "subway_feeds.failed" in health.detail
    assert "njt_feeds.failed" in health.detail
    assert "sparsely served LIRR" in health.detail
    # The first version's sentence, which a redeploy makes untrue: the code does clear
    # after one, for ten minutes, for any feed still failing that has not decoded in the
    # new process.
    assert "clears nothing" not in health.detail


@pytest.mark.parametrize(
    "configured",
    [
        "https://app.example",
        "https://app.example/",
        "https://app.example/api/status",
        "https://app.example/api/status/",
    ],
)
def test_the_board_url_comes_off_the_same_variable_in_every_form(configured):
    assert cm._resolve_board_url(configured) == _PROD_BOARD


def _board(clocks=None, **kwargs):
    """A parsed board, for the two pure evaluators."""
    return json.loads(_board_json(clocks, **kwargs))


def _clock_line(board, problem=""):
    return cm._check_production_board_clock(board, problem)


def _contributors_line(board, upstream, problem=""):
    return cm._check_production_board_contributors(board, problem, upstream)


def _contributors_in_production(board_body, upstream, now):
    """production:board-contributors as check_production runs it: this runner's `now`
    handed in, and the board fetched as the run's last read. The skew cases go through
    here rather than the pure evaluator, because the runner's clock is exactly what must
    not enter the line, and only this path offers it one."""
    fetch = _healthy_prod(board=board_body)
    results = cm.check_production(
        fetch, NO_SLEEP, now, _PROD_BASE, upstream_subway_headers=upstream
    )
    return next(r for r in results if r.name == "production:board-contributors")


# A contributor clock exactly REALTIME_STALE_S old against the board's own served_at,
# and one comfortably past it or comfortably current.
_EDGE = _PROD_SERVED_AT - cm.REALTIME_STALE_S
_AGED = _EDGE - 100.0
_CURRENT = _PROD_SERVED_AT - 5.0


# ---- production:board-clock ----


@pytest.mark.parametrize(
    ("clocks", "expected", "named"),
    [
        pytest.param({"ACE": _CURRENT, "BDFM": _CURRENT - 5.0}, "PASS", [], id="both-current"),
        pytest.param({"ACE": _EDGE, "BDFM": _CURRENT}, "PASS", [], id="one-exactly-on-the-edge"),
        pytest.param({"ACE": _EDGE - 0.5, "BDFM": _CURRENT}, "WARN", ["ACE"], id="one-just-past"),
        pytest.param(
            {"ACE": _EDGE - 0.5, "BDFM": _AGED},
            "FAIL",
            ["ACE", "BDFM"],
            id="every-contributor-past",
        ),
        pytest.param({"ACE": _EDGE}, "PASS", [], id="a-lone-contributor-on-the-edge"),
        pytest.param({"ACE": _EDGE - 0.5}, "FAIL", ["ACE"], id="a-lone-contributor-past"),
    ],
)
def test_board_clock_bands_like_the_header_check(clocks, expected, named):
    """The header check's bands, applied to what a rider is shown: strict `>`
    REALTIME_STALE_S, every contributor past it a FAIL, some a WARN naming them."""
    line = _clock_line(_board(clocks))
    assert line.status == getattr(cm, expected), line
    for group in named:
        assert group in line.detail
    if expected == "PASS":
        assert f"2 rows from {len(clocks)} contributor" in line.detail


@pytest.mark.parametrize(
    ("age", "expected"),
    [
        pytest.param(91.0, "PASS", id="every-contributor-91s"),
        pytest.param(cm.REALTIME_STALE_S, "PASS", id="every-contributor-on-the-band"),
        pytest.param(601.0, "FAIL", id="every-contributor-601s"),
    ],
)
def test_board_clock_tells_the_operator_at_the_band_never_at_the_riders_threshold(age, expected):
    """A board whose every contributor is 91 s old reads "as of 91s ago" on every row a
    rider sees, and is no operator's business: PASS. At 601 s it is: FAIL. Exactly on
    the band passes, the header check's strict `>`."""
    line = _clock_line(_board({"ACE": _PROD_SERVED_AT - age, "BDFM": _PROD_SERVED_AT - age}))
    assert line.status == getattr(cm, expected), line


_UNDATED_BOARDS = [
    pytest.param(
        lambda b: b.pop("feed_timestamp"), "envelope feed_timestamp", id="envelope-absent"
    ),
    pytest.param(
        lambda b: b.update(feed_timestamp=None), "envelope feed_timestamp", id="envelope-null"
    ),
    pytest.param(lambda b: b.pop("systems"), "systems map", id="systems-absent"),
    pytest.param(lambda b: b.update(systems={}), "systems map", id="systems-empty"),
    pytest.param(
        lambda b: b["systems"]["BDFM"].pop("feed_timestamp"),
        "feed_timestamp on BDFM",
        id="contributor-clock-absent",
    ),
    pytest.param(
        lambda b: b["systems"]["BDFM"].update(feed_timestamp=None),
        "feed_timestamp on BDFM",
        id="contributor-clock-null",
    ),
    pytest.param(
        lambda b: b["systems"].update(BDFM="ok"),
        "feed_timestamp on BDFM",
        id="contributor-block-not-an-object",
    ),
    pytest.param(lambda b: b.pop("served_at"), "served_at", id="served-at-absent"),
    pytest.param(lambda b: b.update(served_at=True), "served_at", id="served-at-a-bool"),
]


@pytest.mark.parametrize(("mutate", "lacks"), _UNDATED_BOARDS)
def test_a_populated_board_without_a_content_clock_fails_both_lines(mutate, lacks):
    """SILENCE MUST BE CHOSEN, NEVER DEFAULTED. A board serving rows it cannot date
    leaves every rider qualifier built on its clock unwatched, whether the clock is
    absent (a deployment older than contract 6.1) or null (one that cannot date a
    contributor), so both lines FAIL rather than reading the silence as health."""
    board = _board()
    mutate(board)
    for line in (_clock_line(board), _contributors_line(board, _HEALTHY_UPSTREAM)):
        assert line.status == cm.FAIL, line
        assert lacks in line.detail and "unwatched" in line.detail


@pytest.mark.parametrize(
    "board",
    [
        pytest.param(
            json.loads(_board_json(rows=0, systems=None, feed_timestamp=None)), id="no-rows"
        ),
        pytest.param({**json.loads(_board_json()), "directions": None}, id="no-directions-map"),
    ],
)
def test_an_empty_board_is_warn_on_both_lines(board):
    """Nothing on the board is nothing to date and nothing to tell apart. A WARN and
    not a FAIL: a board with no trains on it is a board, not a regression, and the
    production envelope carries no clock for it by design (cache._oldest_row_observed_at
    explains why an empty board's clock is null)."""
    for line in (_clock_line(board), _contributors_line(board, _HEALTHY_UPSTREAM)):
        assert line.status == cm.WARN, line
        assert "no arrival rows" in line.detail


# THE FOUR STATES OF AMENDMENT 1 (A1.3), as the two board lines read them. Since that
# amendment G08's board names every group the station expects, a group that has never
# decoded in the deployment's process as a block with fetched_at null and ok false, so the
# two lines judge an empty board by its blocks and give a never-decoded block on a
# populated board a state of its own. Built with the monitor's own board builder: G08
# expecting ACE, BDFM and NQRW, served at 1000.
_NEVER = {"fetched_at": None, "feed_timestamp": None, "ok": False, "retained_since": 940.0}


def _g08(clocks, rows=2, **blocks):
    """G08's board with these contributor clocks, each block then updated by `blocks`."""
    board = _board(clocks, rows=rows)
    for group, fields in blocks.items():
        board["systems"][group].update(fields)
    return board


def test_a_fresh_empty_board_keeps_its_warn_and_its_reason():
    """Fresh and empty: every contributor reporting and current, nothing running. The
    WARN each line has always given an empty board, word for word."""
    board = _g08({"ACE": 995.0, "BDFM": 990.0, "NQRW": 992.0}, rows=0)
    assert (_clock_line(board).status, _clock_line(board).detail) == (
        cm.WARN,
        "board G08 serves no arrival rows, so it has no clock to judge",
    )
    line = _contributors_line(board, _HEALTHY_UPSTREAM)
    assert (line.status, line.detail) == (
        cm.WARN,
        "board G08 serves no arrival rows, so it has no contributors to tell apart",
    )


def test_an_empty_board_whose_every_contributor_is_down_is_a_named_warn():
    """Failed or never decoded, every one: a different WARN, naming each, because that
    board's "No trains" says nothing about service and "no clock to judge" stops being
    the reason. ACE failed after decoding, its last decode 700 s before the board; BDFM
    likewise, 650 s; NQRW has never decoded."""
    board = _g08(
        {"ACE": 290.0, "BDFM": 340.0, "NQRW": None},
        rows=0,
        ACE={"ok": False, "fetched_at": 300.0},
        BDFM={"ok": False, "fetched_at": 350.0},
        NQRW=_NEVER,
    )
    says = (
        "board G08 serves no arrival rows and none of its contributors is reporting "
        "(never decoded in this process: NQRW; failed, last decoded: ACE 700s, BDFM 650s), "
        "so its empty board says nothing about service"
    )
    assert (_clock_line(board).status, _clock_line(board).detail) == (cm.WARN, says)
    line = _contributors_line(board, _HEALTHY_UPSTREAM)
    assert (line.status, line.detail) == (cm.WARN, says)


def test_an_empty_board_names_its_failing_and_its_stale_contributors():
    """Some down among reporting ones: the first WARN, with the down ones named, and on
    production:board-clock a reporting contributor whose content is past the band too."""
    board = _g08(
        {"ACE": 290.0, "BDFM": 300.0, "NQRW": 992.0},
        rows=0,
        ACE={"ok": False, "fetched_at": 300.0},
    )
    assert _clock_line(board).detail == (
        "board G08 serves no arrival rows, so it has no clock to judge; failed, last decoded: "
        "ACE 700s; content older than 600s: BDFM 700s"
    )
    assert _contributors_line(board, _HEALTHY_UPSTREAM).detail == (
        "board G08 serves no arrival rows, so it has no contributors to tell apart; failed, "
        "last decoded: ACE 700s"
    )


def test_a_never_decoded_contributor_on_a_populated_board_is_its_own_state():
    """NQRW has never decoded, on a board with ACE's and BDFM's rows: no clock by design,
    and by the board's rule 3 the envelope's feed_timestamp is null too. Both lines FAILed
    that board as "lacks a feed_timestamp on NQRW"; now production:board-clock WARNs naming
    the state, and production:board-contributors names it beside a PASS, judging the two
    contributors that do carry a clock."""
    board = _g08({"ACE": 995.0, "BDFM": 990.0, "NQRW": None}, NQRW=_NEVER)
    assert board["feed_timestamp"] is None
    never = "never decoded in this process: NQRW, so no clock to judge"
    clock = _clock_line(board)
    assert (clock.status, clock.detail) == (
        cm.WARN,
        f"2 rows from 2 contributors, every content clock inside 600s; {never}",
    )
    line = _contributors_line(board, _HEALTHY_UPSTREAM)
    assert line.status == cm.PASS, line
    assert line.detail.endswith(f"so there was nothing to distinguish; {never}")
    # The others keep their band: both past it is still a FAIL, the state named beside it.
    stale = _g08({"ACE": 300.0, "BDFM": 290.0, "NQRW": None}, NQRW=_NEVER)
    assert (_clock_line(stale).status, _clock_line(stale).detail) == (
        cm.FAIL,
        f"every contributor's content is older than 600s: ACE 700s, BDFM 710s; {never}",
    )
    # A contributor that DID decode and serves no clock is still a missing one.
    headerless = _g08({"ACE": 995.0, "BDFM": None, "NQRW": None}, NQRW=_NEVER)
    for line in (_clock_line(headerless), _contributors_line(headerless, _HEALTHY_UPSTREAM)):
        assert line.status == cm.FAIL, line
        assert "lacks a feed_timestamp on BDFM." in line.detail


def test_a_populated_board_no_decoded_contributor_dates_still_fails_both_lines():
    """THE ROUND'S F3. Rows on the board and every contributor never decoded: nothing dates
    those rows, which is the case the populated-board FAIL exists for, so the never-decoded
    excuse must not reach it. And a block reading ok false and fetched_at null that still
    carries a content clock is no never-decoded block: its clock is judged."""
    board = _g08({"ACE": None, "BDFM": None}, ACE=_NEVER, BDFM=_NEVER)
    for line in (_clock_line(board), _contributors_line(board, _HEALTHY_UPSTREAM)):
        assert line.status == cm.FAIL, line
        assert (
            "lacks a contributor that has decoded (never decoded in this process: ACE, BDFM)"
            in line.detail
        )
    clocked = _g08(
        {"ACE": 995.0, "BDFM": 300.0},
        BDFM={"ok": False, "fetched_at": None, "feed_timestamp": 300.0},
    )
    assert (_clock_line(clocked).status, _clock_line(clocked).detail) == (
        cm.WARN,
        "content older than 600s: BDFM 700s",
    )


def test_a_null_clock_on_a_reporting_contributor_is_still_a_missing_clock():
    """THE ROUND'S F11. NQRW reads ok true with both clocks null, the shape a page's
    substitute block has: not the never-decoded state, so both lines still FAIL it."""
    board = _g08({"ACE": 995.0, "BDFM": 990.0, "NQRW": None}, NQRW={"fetched_at": None})
    for line in (_clock_line(board), _contributors_line(board, _HEALTHY_UPSTREAM)):
        assert line.status == cm.FAIL, line
        assert "lacks the envelope feed_timestamp, a feed_timestamp on NQRW." in line.detail


def test_an_empty_board_whose_contributors_all_failed_after_decoding_is_the_named_warn():
    """THE ROUND'S F10. No never-decoded group at all: every contributor failed after
    decoding is the same named WARN."""
    board = _g08(
        {"ACE": 290.0, "BDFM": 340.0, "NQRW": 345.0},
        rows=0,
        ACE={"ok": False, "fetched_at": 300.0},
        BDFM={"ok": False, "fetched_at": 350.0},
        NQRW={"ok": False, "fetched_at": 355.0},
    )
    says = (
        "board G08 serves no arrival rows and none of its contributors is reporting "
        "(failed, last decoded: ACE 700s, BDFM 650s, NQRW 645s), so its empty board says "
        "nothing about service"
    )
    for line in (_clock_line(board), _contributors_line(board, _HEALTHY_UPSTREAM)):
        assert (line.status, line.detail) == (cm.WARN, says)


def test_the_route_table_names_say_where_each_route_was_seen_and_are_capped():
    """The static routes index is a source of its own ("listed in the static routes
    index"), at most ten routes are named and the rest counted (the round's F6), and a
    route listing more sources than exist is counted as unprintable."""
    assert cm._unmapped_route_names({"X9": ["static"], "Y1": ["NQRW", "static"]}) == (
        "not in the route-to-group table: route X9 (listed in the static routes index), "
        "route Y1 (served by NQRW, listed in the static routes index)"
    )
    many = {f"R{n:02d}": ["NQRW"] for n in range(12)}
    many["Z1"] = [f"G{n}" for n in range(10)]
    named = cm._unmapped_route_names(many)
    assert named.count("route R") == 10
    assert named.endswith("2 more not named (over the 10 name cap), 1 with an unprintable name")


def test_a_failed_contributor_on_a_populated_board_is_banded_by_its_kept_clock():
    """Failed after decoding: production:board-clock ages it by the clock it kept,
    against the 600 s band, as it always did (inside it a PASS, past it a WARN), and
    production:board-contributors names it as not judged."""
    inside = _g08({"ACE": 700.0, "BDFM": 990.0, "NQRW": 992.0}, ACE={"ok": False})
    assert _clock_line(inside).status == cm.PASS
    past = _g08({"ACE": 300.0, "BDFM": 990.0, "NQRW": 992.0}, ACE={"ok": False})
    assert (_clock_line(past).status, _clock_line(past).detail) == (
        cm.WARN,
        "content older than 600s: ACE 700s",
    )
    assert "not judged: ACE" in _contributors_line(past, _HEALTHY_UPSTREAM).detail


@pytest.mark.parametrize(
    ("response", "says"),
    [
        pytest.param(
            404,
            "answered HTTP 404: the deployment does not know this station, so re-pick",
            id="unknown-station",
        ),
        pytest.param(
            503, "answered HTTP 503: the subway arrivals cache is still warming", id="warming"
        ),
        pytest.param(500, "answered HTTP 500", id="another-status"),
        pytest.param(
            httpx.ConnectError("refused"), "unreachable (transport error", id="unreachable"
        ),
        pytest.param(b"<html>", "non-JSON", id="non-json"),
        pytest.param(b"[1, 2]", "returned non-object JSON", id="non-object"),
    ],
)
def test_a_board_that_cannot_be_read_warns_on_both_lines_and_says_which(response, says):
    """Another READ of the deployment rather than a field of a payload already parsed,
    so on the njt-routes precedent it WARNs and never fails the run: a deployment that
    is actually down is already red on production:status. Which failure it was is in
    the detail, because each asks for something different."""
    fetch = _healthy_prod(board=response)
    results = cm.check_production(
        fetch, NO_SLEEP, 1000.0, _PROD_BASE, upstream_subway_headers=_HEALTHY_UPSTREAM
    )
    lines = [r for r in results if r.name.startswith("production:board-")]
    assert [r.name for r in lines] == ["production:board-clock", "production:board-contributors"]
    for line in lines:
        assert line.status == cm.WARN, line
        assert says in line.detail
    assert all(r.status == cm.PASS for r in results if r not in lines)


def test_board_contributor_names_are_counted_never_quoted():
    """The systems keys come from an operator-pasted URL and land in a markdown job
    summary, so a name that is not a feed-group key is counted rather than printed, the
    rule the healthz and njt-routes lines already keep. The 1-7+S group's plus sign is
    the one character that rule had to admit."""
    hostile = "[x](https://evil.example)"
    line = _clock_line(_board({"1-7+S": _AGED, hostile: _AGED}))
    assert line.status == cm.FAIL
    assert "1-7+S" in line.detail and "1 with an unprintable name" in line.detail
    assert "evil" not in line.detail


def test_board_contributor_names_ending_in_a_newline_are_counted():
    """THE SAME ANCHOR HOLE AGAIN, in the third pattern that carried it and the second
    that PREDATES contract 6.3, so this one was live on the board lines. "LEAK\\n" is a
    feed-group key in every character but the last, which is exactly what $ waves
    through and \\Z does not. The rendered table is the assertion, because a raw newline
    in a cell is what ends the row early."""
    line = _clock_line(_board({"1-7+S": _AGED, "LEAK\n": _AGED}))
    assert line.status == cm.FAIL
    assert "1-7+S" in line.detail and "1 with an unprintable name" in line.detail
    assert "LEAK" not in line.detail and "\n" not in line.detail
    assert len(cm.format_summary_table([line]).splitlines()) == 3
    assert len(cm.format_lines([line]).splitlines()) == 1


# ---- production:board-contributors ----


@pytest.mark.parametrize(
    ("upstream", "clocks", "expected", "says"),
    [
        pytest.param(
            {"ACE": _CURRENT, "BDFM": _CURRENT},
            {"ACE": _CURRENT, "BDFM": _CURRENT},
            "PASS",
            "nothing to distinguish",
            id="nothing-aged-upstream",
        ),
        pytest.param(
            {"ACE": _AGED, "BDFM": _CURRENT},
            {"ACE": _AGED, "BDFM": _CURRENT},
            "PASS",
            "aged ACE, current BDFM, each on a clock of its own",
            id="one-aged-and-the-board-splits-it",
        ),
        pytest.param(
            {"ACE": _AGED, "BDFM": _CURRENT},
            {"ACE": _AGED, "BDFM": _AGED},
            "FAIL",
            "the fold",
            id="one-aged-and-the-board-folds-it",
        ),
        # F03's OWN SHAPE, the aged group reported on the current group's clock. The
        # first version only WARNed here, reading it as a recovery between two reads.
        pytest.param(
            {"ACE": _AGED, "BDFM": _CURRENT},
            {"ACE": _CURRENT, "BDFM": _CURRENT},
            "FAIL",
            "the fold",
            id="one-aged-and-the-board-dates-it-current",
        ),
        pytest.param(
            {"ACE": _AGED, "BDFM": _AGED},
            {"ACE": _AGED, "BDFM": _AGED},
            "PASS",
            "every dated contributor is aged upstream",
            id="every-contributor-aged",
        ),
        # Only contributors the upstream read ALSO dated are compared: NQRW is current
        # upstream but feeds nothing here, and BDFM is on the board but undated.
        pytest.param(
            {"ACE": _AGED, "NQRW": _CURRENT},
            {"ACE": _AGED, "BDFM": _AGED},
            "PASS",
            "every dated contributor is aged upstream",
            id="only-dated-contributors-are-compared",
        ),
        pytest.param(
            {"ACE": _AGED, "BDFM": None},
            {"ACE": _AGED, "BDFM": _AGED},
            "PASS",
            "every dated contributor is aged upstream",
            id="a-headerless-group-is-not-dated",
        ),
        pytest.param(
            {"NQRW": _CURRENT},
            {"ACE": _CURRENT, "BDFM": _CURRENT},
            "WARN",
            "dated none of the board's contributors",
            id="upstream-dated-none-of-them",
        ),
        pytest.param(
            {},
            {"ACE": _CURRENT, "BDFM": _CURRENT},
            "WARN",
            "dated none of the board's contributors",
            id="every-upstream-read-failed",
        ),
        pytest.param(
            None,
            {"ACE": _CURRENT, "BDFM": _CURRENT},
            "WARN",
            "no upstream subway headers were read",
            id="no-readings-handed-over",
        ),
    ],
)
def test_board_contributors_against_the_upstream_read(upstream, clocks, expected, says):
    line = _contributors_line(_board(clocks), upstream)
    assert line.status == getattr(cm, expected), line
    assert says in line.detail


def test_board_contributors_class_the_upstream_on_the_header_checks_edge():
    """The upstream is classed with strict `>` REALTIME_STALE_S, the header check's edge,
    at the board's served_at. A header exactly on it is CURRENT, so a board putting that
    group on the really aged one's clock is the fold; half a second older and it is aged
    too, leaving nothing to tell apart. The BOARD's ages never enter this line: a current
    group on an aged clock OF ITS OWN is no fold, and banding it is
    production:board-clock's job."""
    folded = _board({"ACE": _AGED, "BDFM": _AGED})
    on_the_edge = {"ACE": _AGED, "BDFM": _EDGE}
    assert _contributors_line(folded, on_the_edge).status == cm.FAIL
    assert _contributors_line(folded, {**on_the_edge, "BDFM": _EDGE - 0.5}).status == cm.PASS
    own_aged_clock = _board({"ACE": _AGED, "BDFM": _AGED + 1.0})
    upstream = {"ACE": _AGED, "BDFM": _CURRENT}
    assert _contributors_line(own_aged_clock, upstream).status == cm.PASS


@pytest.mark.parametrize("served_after_s", [11.0, 30.0, 60.0, 90.0])
def test_a_group_crossing_the_band_during_the_run_is_no_fold(served_after_s):
    """THE SKEW THE FIRST VERSION FAILED ON, reproduced as the review found it. The
    runner reads ACE's header 590 s old and NQRW's 700 s old, then fetches the board
    11 to 90 s later, its last fetch. The deployment is correct: each group on the
    board carries the very header upstream published. ACE has crossed the band in
    between. Classed at this runner's clock, ACE was "current" and its board age "aged",
    which the first version called the fold and FAILED. At the board's own instant both
    are aged, on two distinct clocks, and there is nothing wrong to report."""
    now = _PROD_SERVED_AT
    headers = {"ACE": now - 590.0, "NQRW": now - 700.0}
    board = _board_json(dict(headers), served_at=now + served_after_s)
    line = _contributors_in_production(board, headers, now)
    assert line.status == cm.PASS, line
    assert "every dated contributor is aged upstream at the board's served_at" in line.detail


def test_the_upstream_is_aged_at_the_boards_instant_not_the_runners():
    """THE SAME CROSSING, WITH A FOLD IN IT, which is what makes the instant load-bearing
    under the identity rule too. ACE's header is 590 s old when the runner reads it and
    620 s old when the board is served 30 s later, and the board reports ACE on BDFM's
    current clock (F03's shape). At the board's instant ACE is aged and BDFM current on
    one clock: the fold. Classed at this runner's clock both would be current, and the
    fold would pass as "nothing to distinguish"."""
    now = _PROD_SERVED_AT
    headers = {"ACE": now - 590.0, "BDFM": now - 5.0}
    board = _board_json({"ACE": now - 5.0, "BDFM": now - 5.0}, served_at=now + 30.0)
    line = _contributors_in_production(board, headers, now)
    assert line.status == cm.FAIL, line
    assert "aged ACE and current BDFM share one feed_timestamp" in line.detail


@pytest.mark.parametrize(
    "carried",
    [
        pytest.param({"ok": False, "retained_since": _PROD_SERVED_AT - 60.0}, id="retained"),
        pytest.param({"ok": False, "retained_since": None}, id="failed"),
    ],
)
def test_a_contributor_the_board_carries_is_not_judged(carried):
    """A GROUP THE DEPLOYMENT IS LEGITIMATELY CARRYING, while MTA serves it fine to this
    runner. The board reports ACE failed or retained on its last-known clock, 700 s old,
    and upstream dates ACE current. The first version classed that as a current group
    reported aged, the fold, and FAILED a deployment doing exactly what C2 asks of it.
    The board has said ACE is not being decoded, so its clock is not a claim about now:
    ACE is named as not judged, and the rest of the board is judged without it. When
    every contributor is carried, nothing is left to judge."""
    board = _board({"ACE": _AGED, "BDFM": _CURRENT})
    board["systems"]["ACE"].update(carried)
    upstream = {"ACE": _CURRENT, "BDFM": _CURRENT - 3.0}
    line = _contributors_line(board, upstream)
    assert line.status == cm.PASS, line
    assert "not judged: ACE" in line.detail

    board["systems"]["BDFM"].update(carried)
    line = _contributors_line(board, upstream)
    assert line.status == cm.PASS, line
    assert "every contributor is failed or retained on the board" in line.detail
    assert "not judged: ACE, BDFM" in line.detail


@pytest.mark.parametrize(
    ("shared", "direction"),
    [
        pytest.param(_AGED, "on the aged clock", id="current-reported-on-the-aged-clock"),
        pytest.param(_CURRENT, "on the current clock", id="aged-reported-on-the-current-clock"),
    ],
)
def test_an_aged_and_a_current_contributor_on_one_clock_is_the_fold(shared, direction):
    """CLOCK IDENTITY, IN EITHER DIRECTION, is the fold, and only the contributors
    sharing the clock are named. ACE is aged upstream and BDFM and NQRW current; the
    board puts ACE and BDFM on one clock and gives NQRW its own. On the aged clock, a
    current group reported aged; on the current clock, F03's own shape, which the first
    version only WARNed about."""
    board = _board({"ACE": shared, "BDFM": shared, "NQRW": _CURRENT - 7.0})
    upstream = {"ACE": _AGED, "BDFM": _CURRENT, "NQRW": _CURRENT - 7.0}
    line = _contributors_line(board, upstream)
    assert line.status == cm.FAIL, (direction, line)
    assert "aged ACE and current BDFM share one feed_timestamp" in line.detail
    assert "the fold" in line.detail
    assert "NQRW" not in line.detail


def test_a_recovered_group_on_a_clock_of_its_own_is_no_fold():
    """Upstream read ACE aged, and by the time the board was built the deployment had
    decoded a new ACE header, fresh and matching no other contributor's. That is
    recovery, and a clock of its own is exactly what this line asks for. The first
    version WARNed here; it passes."""
    board = _board({"ACE": _PROD_SERVED_AT - 3.0, "BDFM": _CURRENT})
    line = _contributors_line(board, {"ACE": _AGED, "BDFM": _CURRENT})
    assert line.status == cm.PASS, line
    assert "aged ACE, current BDFM, each on a clock of its own" in line.detail


# The board is this run's LAST fetch, so a real one is served after the runner's `now`.
# Forty-five seconds, well inside a run's length, so the end-to-end cases below never
# let the two instants coincide the way the first version's tests did.
_BOARD_SERVED_LATE_S = 45.0


@pytest.mark.parametrize(
    ("board_clocks", "clock", "contributors"),
    [
        pytest.param({"ACE": _AGED, "BDFM": _CURRENT}, "WARN", "PASS", id="split"),
        pytest.param({"ACE": _AGED, "BDFM": _AGED}, "FAIL", "FAIL", id="folded-on-the-aged-clock"),
        pytest.param(
            {"ACE": _CURRENT, "BDFM": _CURRENT}, "PASS", "FAIL", id="folded-on-the-current-clock"
        ),
    ],
)
def test_production_the_aged_contributor_case_end_to_end(board_clocks, clock, contributors):
    """THE HERMETIC AGED CASE through check_production, with the board served 45 s after
    the runner's clock: ACE aged upstream and BDFM current. Split correctly, the clock
    line WARNs about ACE and the distinguishability line passes. Folded on the aged
    clock, both lines fail, the clock line because every contributor now reads aged.
    Folded on the current clock, F03's own shape, the clock line PASSES, every clock on
    the board looking fresh, and only the distinguishability line can see it."""
    served_at = _PROD_SERVED_AT + _BOARD_SERVED_LATE_S
    fetch = _healthy_prod(board=_board_json(board_clocks, served_at=served_at))
    results = {
        r.name: r
        for r in cm.check_production(
            fetch,
            NO_SLEEP,
            _PROD_SERVED_AT,
            _PROD_BASE,
            upstream_subway_headers={"ACE": _AGED, "BDFM": _CURRENT},
        )
    }
    assert results["production:board-clock"].status == getattr(cm, clock)
    assert results["production:board-contributors"].status == getattr(cm, contributors)


@pytest.mark.parametrize(
    ("fold", "expected"),
    [
        pytest.param(None, "PASS", id="split"),
        pytest.param("aged", "FAIL", id="folded-on-the-aged-clock"),
        pytest.param("current", "FAIL", id="folded-on-the-current-clock"),
    ],
)
def test_run_all_hands_the_subway_upstream_read_to_the_board_check(fold, expected):
    """THE PLUMBING, which is the only place the fact is expressed. The subway check
    reads the eight headers from MTA and run_all carries them to check_production, so
    the distinguishability line judges the board against the upstream rather than
    against the board itself. ACE's header is aged upstream and every other group's is
    current; the board, served 45 s after the runner's clock, splits them (PASS) or puts
    ACE and BDFM on one clock, the aged one or the current one (the fold, FAIL). A
    run_all that dropped the hand-off would WARN on every row instead. And each subway
    group is fetched exactly once: the board check costs MTA nothing."""
    now = 10_000.0
    aged, current = now - cm.REALTIME_STALE_S - 100.0, now - 5.0
    subway = {
        url: _rt_feed(header_ts=aged if group == "ACE" else current)
        for group, url in feeds.SUBWAY_FEED_URLS.items()
    }
    board_clocks = {
        None: {"ACE": aged, "BDFM": current},
        "aged": {"ACE": aged, "BDFM": aged},
        "current": {"ACE": current, "BDFM": current},
    }[fold]
    production = {
        _PROD_STATUS: [
            _status_json(served_at=now),
            _status_json(served_at=now + cm.PRODUCTION_REPLAY_PROBE_GAP_S),
        ],
        _PROD_HEALTH: _healthz_json(),
        _PROD_NJT_ROUTES: _njt_routes_json(),
        _PROD_BOARD: _board_json(board_clocks, served_at=now + _BOARD_SERVED_LATE_S),
    }
    calls = []

    def fetch(url, headers=None, params=None, files=None):
        calls.append(url)
        if url in subway:
            return cm.FetchResult(200, subway[url])
        if url in production:
            return FakeFetcher(production)(url, headers, params, files)
        # Every other upstream is out of scope here; a 500 fails their lines uniformly.
        return cm.FetchResult(500, b"")

    results = cm.run_all(fetch, NO_SLEEP, now, env={"MONITOR_STATUS_URL": _PROD_BASE})
    line = next(r for r in results if r.name == "production:board-contributors")
    assert line.status == getattr(cm, expected), line
    assert [url for url in calls if url in subway] == list(subway), "each group read once"


# ---- the replayed served_at ----


def _replay_prod(first, second, *, health=None):
    """Two /api/status probes with served_at set explicitly on each, and every other
    URL check_production probes answered the healthy way."""
    return FakeFetcher(
        {
            _PROD_STATUS: [_status_json(served_at=first), _status_json(served_at=second)],
            _PROD_HEALTH: _healthz_json() if health is None else health,
            _PROD_NJT_ROUTES: _njt_routes_json(),
            _PROD_BOARD: _board_json(),
        }
    )


def test_a_replayed_served_at_is_caught_by_the_second_probe():
    """THE STATE THAT CANNOT BE SEEN IN ONE READ. A cached copy of /api/status is
    well formed, internally consistent, and passes every other check in this file
    while the deployment behind it could be gone. Only comparison tells them
    apart."""
    fetch = _replay_prod(_PROD_SERVED_AT, _PROD_SERVED_AT)
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    replay = next(r for r in results if r.name == "production:served_at")
    assert replay.status == cm.FAIL
    assert "replaying" in replay.detail
    # Non-vacuity: everything else about this payload looked perfectly healthy,
    # which is exactly why the single-read version of this check could not exist.
    assert next(r for r in results if r.name == "production:statics").status == cm.PASS
    assert next(r for r in results if r.name == "production:feeds").status == cm.PASS


@pytest.mark.parametrize(
    ("advance", "expected"),
    [
        (0.0, "FAIL"),  # frozen: the replay signature
        (-30.0, "FAIL"),  # the deployment's clock stepped backwards
        (0.4, "FAIL"),  # a short-TTL cache, advancing but far under the gap
        (1.0, "PASS"),  # exactly the floor (gap 2.0 x ratio 0.5)
        (2.0, "PASS"),  # a live deployment: advances by the whole gap
        (2.6, "PASS"),  # ...or a little more, the probes not being instant
    ],
)
def test_the_served_at_advance_bands(advance, expected):
    fetch = _replay_prod(_PROD_SERVED_AT, _PROD_SERVED_AT + advance)
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    replay = next(r for r in results if r.name == "production:served_at")
    assert replay.status == getattr(cm, expected)


def test_the_replay_probe_waits_the_gap_before_asking_again():
    """The judgement is made against the gap we ASKED for, so the gap has to
    actually be requested; without the sleep a live deployment would be judged on
    two responses built microseconds apart and would read as a cache."""
    slept = []
    fetch = _healthy_prod()
    cm.check_production(fetch, slept.append, 1000.0, _PROD_BASE)
    assert cm.PRODUCTION_REPLAY_PROBE_GAP_S in slept


@pytest.mark.parametrize("missing", ["first", "second"])
def test_a_probe_without_a_usable_served_at_cannot_be_judged_and_fails(missing):
    first = _status_json() if missing == "first" else _status_json(served_at=_PROD_SERVED_AT)
    second = _status_json() if missing == "second" else _status_json(served_at=_PROD_SERVED_AT + 5)
    fetch = FakeFetcher({_PROD_STATUS: [first, second], _PROD_HEALTH: _healthz_json()})
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    replay = next(r for r in results if r.name == "production:served_at")
    assert replay.status == cm.FAIL
    assert "served_at" in replay.detail


@pytest.mark.parametrize("value", ['"1000"', "true", "null", "{}"])
def test_a_nonnumeric_served_at_is_not_silently_compared(value):
    body = json.loads(_status_json())
    body["served_at"] = json.loads(value)
    fetch = FakeFetcher(
        {
            _PROD_STATUS: [json.dumps(body).encode(), _status_json(served_at=_PROD_SERVED_AT)],
            _PROD_HEALTH: _healthz_json(),
        }
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    replay = next(r for r in results if r.name == "production:served_at")
    assert replay.status == cm.FAIL


def test_a_second_probe_that_fails_is_a_fail_not_a_silent_pass():
    """The first probe already proved reachability, so a second one missing
    seconds later is not a cold deployment; it is one answering inconsistently."""
    fetch = FakeFetcher(
        {
            _PROD_STATUS: [_status_json(served_at=_PROD_SERVED_AT), 502, 502],
            _PROD_HEALTH: _healthz_json(),
        }
    )
    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    replay = next(r for r in results if r.name == "production:served_at")
    assert replay.status == cm.FAIL
    assert "second" in replay.detail


@pytest.mark.parametrize(
    ("health", "status_bodies", "expected_exit"),
    [
        (None, None, 0),
        (_healthz_json(status="fail", degraded=["subway-groups-down"]), None, 1),
        (None, "replay", 1),
    ],
    ids=["healthy-exits-0", "degraded-exits-1", "replayed-served-at-exits-1"],
)
def test_a_degraded_deployment_produces_the_fail_that_exits_nonzero(
    health, status_bodies, expected_exit, monkeypatch
):
    """THE EXIT SEMANTICS. main() exits 1 when any Result is a FAIL (pinned
    separately), so what is left to prove is that a degraded deployment actually
    PRODUCES one: a classification that reaches a Result but not the exit code
    would be a monitor reporting production sick in a job that stays green, which
    is the finding restated.

    Against check_production rather than run_all, deliberately. run_all with a
    stub fetcher fails every upstream check too, so `any FAIL` would hold whatever
    the production lines said and the assertion would be non-discriminating. The
    healthy row is here for the same reason: a check that always failed would
    satisfy the other two.
    """
    served = (
        [_status_json(served_at=_PROD_SERVED_AT), _status_json(served_at=_PROD_SERVED_AT)]
        if status_bodies == "replay"
        else [
            _status_json(served_at=_PROD_SERVED_AT),
            _status_json(served_at=_PROD_SERVED_AT + cm.PRODUCTION_REPLAY_PROBE_GAP_S),
        ]
    )
    mapping = {_PROD_STATUS: served, _PROD_HEALTH: health or _healthz_json()}

    def fetch(url, headers=None, params=None, files=None):
        if url in mapping:
            return FakeFetcher(mapping)(url, headers, params, files)
        # Every non-production upstream is out of scope here; a 500 keeps their
        # lines FAILing uniformly so only the production lines vary between rows.
        return cm.FetchResult(500, b"")

    results = cm.check_production(fetch, NO_SLEEP, 1000.0, _PROD_BASE)
    fails = [r for r in results if r.status == cm.FAIL]
    assert (1 if fails else 0) == expected_exit, fails


# ---------------------------------------------------------------------------
# What each static line downloaded (the static refresh design's Step 0, its 6.0)
# ---------------------------------------------------------------------------
#
# Every static line whose download returned bytes ends with that archive's identity, and
# njt-static also with its members' sizes and three tables' data rows. EVERY EXPECTATION
# HERE IS A LITERAL, computed once from the committed fixtures, read, and written in: an
# expectation computed by the code under test agrees with any mistake in it.

_MP_PATH = Path(__file__).resolve().parent.parent / "scripts" / "monitor_push.py"
_mp_spec = importlib.util.spec_from_file_location("monitor_push", _MP_PATH)
mp = importlib.util.module_from_spec(_mp_spec)
_mp_spec.loader.exec_module(mp)

# ONE FIXED WAY TO ZIP, so a sha256 can be a literal: members in name order unless a test
# says otherwise, one timestamp, and STORED. Stored because a deflate stream is the linked
# zlib's to choose, and a laptop's and CI's may differ, which would move sha256 without
# moving the archive. The content digest moves with none of the three, which is its point.
_ZIPPED_AT = (2026, 11, 7, 0, 11, 0)


def _fixed_zip(members, *, order=None, compression=zipfile.ZIP_STORED, level=None, at=_ZIPPED_AT):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name in sorted(members) if order is None else order:
            info = zipfile.ZipInfo(name, date_time=at)
            info.compress_type = compression
            zf.writestr(info, members[name], compresslevel=level)
    return buf.getvalue()


def _subway_fixture_members():
    """The committed subway stops.txt and transfers.txt, and the three members the app
    requires or watches that the fixture does not carry, as _subway_members writes them:
    one trip of route 1, one call joining it to parent station 101, one drawable shape."""
    return {
        "stops.txt": (FIX / "subway_gtfs" / "stops.txt").read_bytes(),
        "transfers.txt": (FIX / "subway_gtfs" / "transfers.txt").read_bytes(),
        "trips.txt": b"route_id,service_id,trip_id\n1,wk,T1\n",
        "stop_times.txt": b"trip_id,stop_id,stop_sequence\nT1,101,1\n",
        "shapes.txt": _DRAWABLE_SHAPES,
    }


def _railroad_fixture_members(system):
    """One railroad's committed routes.txt, its committed stops (railroad_<system>_stops.json)
    written back as stops.txt, and one trip of its first route calling at its first stop,
    so LIRR's archive and Metro-North's are different bytes, as they are upstream."""
    stops = json.loads((FIX / f"railroad_{system}_stops.json").read_text())
    rows = ["stop_id,stop_name,stop_lat,stop_lon"] + [
        f"{stop_id},{s['name']},{s['lat']},{s['lon']}" for stop_id, s in sorted(stops.items())
    ]
    routes = (FIX / "railroad_gtfs" / f"{system}_routes.txt").read_bytes()
    route_id = routes.split(b"\n")[1].split(b",")[0]
    first_stop = sorted(stops)[0].encode()
    return {
        "stops.txt": ("\n".join(rows) + "\n").encode(),
        "routes.txt": routes,
        "trips.txt": b"trip_id,route_id\nT1," + route_id + b"\n",
        "shapes.txt": b"shape_id\n",
        "stop_times.txt": b"trip_id,stop_id,stop_sequence\nT1," + first_stop + b",1\n",
    }


# The committed NJ Transit fixture (the 2026-09-01 capture's seven tables), zipped.
_NJT_ARCHIVE = _fixed_zip(_fixture_txt_members("njt_gtfs"))
_NJT_SHA256 = "1849054c627f84c077f2d99b873b82b6dd38bd6e81b0dafd1b34b2d74fb68ab4"
_NJT_CONTENT = "58032d169ddb74cdcc92130dfbde83ef6920bac0370d7fc9ac8b5e2e74d82cb6"
# Each member's size is the committed file's (ls -l backend/tests/fixtures/njt_gtfs), and
# each count the file's lines less its header: 132, 1,723 and 8,026 lines.
_NJT_TABLES = (
    "members agency.txt=228 calendar_dates.txt=152507 routes.txt=665 shapes.txt=104120 "
    "stop_times.txt=77470 stops.txt=9609 trips.txt=6582; "
    "rows trips.txt=131 stop_times.txt=1722 calendar_dates.txt=8025"
)
_NJT_PASSED = (
    "12 routes, 164 stops, NY=109 'Penn Station New York', NP=112 'Newark Penn Station', "
    "service through 20270501"
)

_SUBWAY_ARCHIVE = _fixed_zip(_subway_fixture_members())
_PATH_ARCHIVE = _fixed_zip(_fixture_txt_members("path_gtfs"))
_FERRY_ARCHIVE = _fixed_zip(_ferry_members_with_stop_times())
_LIRR_ARCHIVE = _fixed_zip(_railroad_fixture_members("lirr"))
_MNR_ARCHIVE = _fixed_zip(_railroad_fixture_members("mnr"))

# Validators as a publisher writes them: an ETag is a quoted string, a Last-Modified an
# HTTP date.
_ETAG = '"5f3e-6b2a1"'
_LAST_MODIFIED = "Sat, 07 Nov 2026 00:11:00 GMT"
_VALIDATORS = {"ETag": _ETAG, "Last-Modified": _LAST_MODIFIED}

# 2.7's case T4: the whole archive, then NJ Transit's invalid-token JSON, 33 bytes.
assert len(NJT_INVALID_TOKEN) == 33


def _identity(sha256, content, size, etag="none", last_modified="none", trailing=0):
    return (
        f"sha256={sha256} content={content} bytes={size} "
        f"etag={etag} last_modified={last_modified} trailing={trailing}"
    )


def _shown(result):
    """What the run log prints of a static line, once its reasons and its identity are seen
    to be carried apart: no identity inside the reasons, which are all the push gets
    (push_file_body, the adversarial round's F3), and an identity, when there is one, that
    starts as one does. So every case below that pins the printed line also pins the split,
    whichever return of the check it reaches."""
    assert "archive sha256=" not in result.detail, f"an identity among the reasons: {result!r}"
    assert result.identity == "" or _DOWNLOADED.match(result.identity), result
    return cm.printed_detail(result)


# --- the content digest: its recipe, and what moves it -----------------------------------


def test_the_content_digest_is_the_sha256_of_every_entry_sorted_and_listed():
    """3.1's recipe, pinned against a listing written by hand. The archive holds its
    entries out of order, a directory, and one name twice (zipfile warns and writes both),
    and its members are deflated, so their compressed sizes are not their sizes: every
    entry is listed, the triples sorted, the CRC-32 as 8 lowercase hex digits, the
    UNCOMPRESSED size, and the list written as JSON with no spaces."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(zipfile.ZipInfo("b.txt", date_time=_ZIPPED_AT), b"x")
        zf.writestr(zipfile.ZipInfo("d/", date_time=_ZIPPED_AT), b"")
        zf.writestr(zipfile.ZipInfo("a.txt", date_time=_ZIPPED_AT), b"hello!")
        with pytest.warns(UserWarning, match="Duplicate name"):
            zf.writestr(zipfile.ZipInfo("a.txt", date_time=_ZIPPED_AT), b"hello")
    listing = (
        "["
        '["a.txt","3610a686",5],'  # crc32(b"hello")
        '["a.txt","9a86c960",6],'  # crc32(b"hello!")
        '["b.txt","8cdc1683",1],'  # crc32(b"x")
        '["d/","00000000",0]'
        "]"
    )
    expected = "056e05d31576a12c389477c790a908415a7ec4844c571df12dd71039a1fbbf52"
    assert hashlib.sha256(listing.encode("ascii")).hexdigest() == expected
    assert cm.archive_content_digest(buf.getvalue()) == expected


def _tab_listing(body):
    """The content recipe before Claude's pass at 2339e1e, read from the archive's own
    central directory: each entry's name, tab, CRC-32, tab, size, newline, sorted."""
    with zipfile.ZipFile(io.BytesIO(body)) as zf:
        triples = sorted((i.filename, f"{i.CRC:08x}", i.file_size) for i in zf.infolist())
    return "".join(f"{name}\t{crc}\t{size}\n" for name, crc, size in triples)


def test_a_name_holding_a_tab_and_a_newline_cannot_pass_for_two_members():
    """F11, Claude's pass at 2339e1e: one member named "stops.txt<TAB>00000000<TAB>0<LF>
    trips.txt" holding "x", and two, "stops.txt" empty and "trips.txt" holding "x". Read
    from the two archives, their tab-and-newline listings, the recipe before it, are the
    same text, so their content was one digest; written as JSON, the one name stays one
    quoted string, and they differ."""
    one = _fixed_zip({"stops.txt\t00000000\t0\ntrips.txt": b"x"})
    two = _fixed_zip({"stops.txt": b"", "trips.txt": b"x"})
    assert _tab_listing(one) == _tab_listing(two), "the collision the old recipe had"
    assert _tab_listing(one) == "stops.txt\t00000000\t0\ntrips.txt\t8cdc1683\t1\n"
    assert (
        cm.archive_content_digest(one)
        == "e4d98af9b3efddfe94ec3aeb6e470b33f2d193f4f8aa9af98295b528f4d78513"
    )
    assert (
        cm.archive_content_digest(two)
        == "81378f72dd4a7af1103bedc0e868c6adbe1b80519389626185d78f95dc310fd2"
    )


def test_two_zips_of_the_same_members_share_content_and_not_sha256():
    """The committed NJ Transit tables zipped twice: in name order, stored, at one time,
    and in reverse order, deflated at level 9, at another. Their bytes differ, so their
    sha256 does; their members do not, so their content does not."""
    members = _fixture_txt_members("njt_gtfs")
    other = _fixed_zip(
        members,
        order=sorted(members, reverse=True),
        compression=zipfile.ZIP_DEFLATED,
        level=9,
        at=(2026, 12, 6, 1, 2, 4),
    )
    assert hashlib.sha256(_NJT_ARCHIVE).hexdigest() == _NJT_SHA256
    assert hashlib.sha256(other).hexdigest() != _NJT_SHA256
    assert cm.archive_content_digest(_NJT_ARCHIVE) == _NJT_CONTENT
    assert cm.archive_content_digest(other) == _NJT_CONTENT


def test_one_member_changed_by_one_byte_changes_content():
    """One byte of stops.txt, the P of Penn Station New York lowered: the same size, so
    only the member's CRC-32 moves, and the content moves with it."""
    members = _fixture_txt_members("njt_gtfs")
    stops = members["stops.txt"]
    at = stops.index(b"Penn Station New York")
    members["stops.txt"] = stops[:at] + b"p" + stops[at + 1 :]
    changed = _fixed_zip(members)
    assert len(changed) == len(_NJT_ARCHIVE) == 351895
    assert (
        cm.archive_content_digest(changed)
        == "b7143f1dfa9906e681bcbd9a89091c9657d97f6baa8cc819f28a2ab2d798756e"
    )


def test_bytes_zipfile_cannot_open_keep_their_sha256_and_size():
    """No content and no end to count from, and the line says so; the sha256 and the size
    are still what the download was."""
    assert cm.archive_identity(b"not a zip", {}) == (
        "sha256=a3989126344744ef800dbc88bf7e744853f3f2eac75c9ab3301f4e845ef22078 "
        "content=unreadable (zipfile cannot open these bytes) bytes=9 "
        "etag=none last_modified=none trailing=unreadable"
    )


# --- trailing: the bytes after the archive's end ------------------------------------------


@pytest.mark.parametrize(
    "appended,trailing,content",
    [
        pytest.param(b"", 0, _NJT_CONTENT, id="none"),
        pytest.param(NJT_INVALID_TOKEN, 33, _NJT_CONTENT, id="T4-invalid-token-json"),
        pytest.param(b"\0" * 70000, None, None, id="past-any-zipfiles-window"),
    ],
)
def test_trailing_counts_the_bytes_after_the_archives_end(appended, trailing, content):
    """The archive's end is where zipfile finds its end record; what follows it is
    trailing, and leaves the content as it was (2.7's T4). 70,000 bytes after it put the
    record past where any zipfile searches, so there is no archive: no end, no content."""
    body = _NJT_ARCHIVE + appended
    assert cm.archive_trailing_bytes(body) == trailing
    assert cm.archive_content_digest(body) == content


def test_an_archive_comment_is_part_of_the_archive_not_trailing():
    """The end record declares a comment after it, and the archive ends after the
    comment: 20 bytes of comment are not trailing, 33 bytes after them are, and a comment
    declared longer than the bytes that follow ends at the last byte."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(zipfile.ZipInfo("a.txt", date_time=_ZIPPED_AT), b"hello")
        zf.comment = b"published 2026-11-07"
    commented = buf.getvalue()
    assert cm.archive_trailing_bytes(commented) == 0
    assert cm.archive_trailing_bytes(commented + NJT_INVALID_TOKEN) == 33
    assert cm.archive_trailing_bytes(commented[:-5]) == 0


def test_a_signature_inside_the_end_record_itself_is_not_where_the_archive_ends():
    """The clamp at 0. One member named by 1,495 "n"s makes the central directory 46 + 1,495
    = 1,541 bytes, 0x0605, and its two entry counts set to 0x4b50 ("PK") then put the end
    record's own signature inside it: "PK" from the count, 05 06 from the size. zipfile
    takes the last 22 bytes as the record, which declares no comment, and opens the bytes
    (it reads the directory by its size, not its count). The last signature is 12 bytes
    from the end, so 10 bytes past it would be counted as -10; the archive ends at its last
    byte, so 0."""
    body = bytearray(_fixed_zip({"n" * 1495: b""}))
    assert body[-22:-18] == b"PK\x05\x06" and body[-10:-6] == b"\x05\x06\0\0"
    body[-14:-10] = b"PKPK"
    body = bytes(body)
    assert len(body) - body.rfind(b"PK\x05\x06") == 12
    assert _zipfile_opens(body)
    assert cm.archive_trailing_bytes(body) == 0
    assert cm.archive_identity(body, {}) == _identity(
        "ccdb207b9e7013bf224f60dd0f1fa655892a12d23fcecf761130c3c3f67981c4",
        "ae9d3a4e1d8a9435ed54b4764cf17ecb402412cc409703a3b4454373cba51272",
        3088,
    )


def _zipfile_opens(body):
    try:
        zipfile.ZipFile(io.BytesIO(body)).close()
    except zipfile.BadZipFile:
        return False
    return True


# WHERE zipfile STOPS LOOKING IS ITS PATCH RELEASE'S. Claude's pass at 2339e1e: on CPython
# 3.12.3 zipfile searches the final (1 << 16) + 22 = 65,558 bytes for the end record, so the
# archive followed by 65,536 bytes OPENS there; on 3.12.13, this repository's venv, it
# searches 65,557, and the same bytes do not. These cases ask zipfile on the interpreter
# running them and assert agreement with its verdict, never a literal for the bound (the
# design's "Open at the build", item 12).
_NEAR_ZIPFILES_BOUND = [65535, 65536, 65537]


@pytest.mark.parametrize("count", _NEAR_ZIPFILES_BOUND)
def test_near_zipfiles_bound_the_line_agrees_with_zipfiles_own_verdict(count):
    """Where zipfile opens the bytes, the count is every appended byte and the content the
    clean archive's; where it does not, neither is known, and the line never prints a
    content beside trailing=unreadable."""
    body = _NJT_ARCHIVE + b"\0" * count
    opens = _zipfile_opens(body)
    assert cm.archive_trailing_bytes(body) == (count if opens else None)
    assert cm.archive_content_digest(body) == (_NJT_CONTENT if opens else None)
    printed = cm.archive_identity(body, {})
    if opens:
        assert f" content={_NJT_CONTENT} " in printed and printed.endswith(f" trailing={count}")
    else:
        assert " content=unreadable " in printed and printed.endswith(" trailing=unreadable")


def test_zipfiles_bound_falls_among_those_three_whichever_patch_release():
    """So the cases above are not vacuous: on the running interpreter zipfile opens at
    least one of the three bodies and refuses at least one. 65,535 opens and 65,537 does
    not on every release read for this (3.9.6, 3.11.15, 3.12.3, 3.12.13, 3.13.13, 3.14.3);
    65,536 is the one that moves, and this does not say which way."""
    verdicts = {_zipfile_opens(_NJT_ARCHIVE + b"\0" * n) for n in _NEAR_ZIPFILES_BOUND}
    assert verdicts == {True, False}


# --- the publisher's text ----------------------------------------------------------------


def test_a_hostile_header_prints_sanitised_and_capped():
    """A line break, a pipe, a backtick and 5,000 characters in one ETag, and a line
    separator and a non-ASCII letter in a Last-Modified: each prints as printable ASCII,
    the three replaced by "?", and the ETag at 128 characters, its last three "..."."""
    hostile = 'W/"a\r\nb|c`d' + "z" * 5000
    printed = 'W/"a??b?c?d' + "z" * 114 + "..."
    assert len(printed) == 128
    headers = {"ETag": hostile, "Last-Modified": _LAST_MODIFIED + " é"}
    assert cm.archive_identity(_NJT_ARCHIVE, headers) == _identity(
        _NJT_SHA256, _NJT_CONTENT, 351895, printed, _LAST_MODIFIED + "??"
    )
    fetch = FakeFetcher({"u": cm.FetchResult(200, _PATH_ARCHIVE, {"ETag": hostile})})
    result, _parsed = cm.check_path_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert _shown(result).endswith(f"etag={printed} last_modified=none trailing=0")
    assert cm.format_lines([result]).count("\n") == 1, "one check, one line"
    row = cm.format_summary_table([result]).splitlines()[2]
    assert "`" not in row and row.count("|") == 4, "the row's own four pipes, no more"


def test_header_names_match_without_regard_to_case():
    """HTTP names are case-insensitive; a plain dict is not, httpx's Headers are, and the
    seam takes either."""
    shouting = {"ETAG": _ETAG, "last-modified": _LAST_MODIFIED}
    assert cm.archive_identity(_NJT_ARCHIVE, shouting) == _identity(
        _NJT_SHA256, _NJT_CONTENT, 351895, _ETAG, _LAST_MODIFIED
    )


# --- njt-static: the archive, its members and rows, on the run's one token ----------------


@pytest.mark.parametrize(
    "headers,etag,last_modified",
    [
        pytest.param({}, "none", "none", id="no-validators"),
        pytest.param(_VALIDATORS, _ETAG, _LAST_MODIFIED, id="etag-and-last-modified"),
    ],
)
def test_njt_static_prints_the_archive_it_downloaded_on_its_one_token(headers, etag, last_modified):
    """THE DESIGN'S WITNESS (6.0). check_njt_static over the committed archive: the line
    PASSes, its reasons lead, and what it downloaded comes last, the sha256 and sizes the
    archive's own and the validators the response's. One POST to the token URL, one
    download: printing it all cost nothing."""
    fetch = FakeFetcher(
        {NJT_TOKEN: _njt_token(), NJT_DATA: cm.FetchResult(200, _NJT_ARCHIVE, headers)}
    )
    result, parsed = _check_njt(fetch)
    assert result.status == cm.PASS, result.detail
    assert _shown(result) == (
        f"{_NJT_PASSED}; "
        f"archive {_identity(_NJT_SHA256, _NJT_CONTENT, 351895, etag, last_modified)}; "
        f"{_NJT_TABLES}"
    )
    urls = [url for url, _headers, _params in fetch.calls]
    assert urls.count(NJT_TOKEN) == 1, "one mint"
    assert urls.count(NJT_DATA) == 1, "one download"
    assert parsed is not None


def test_njt_static_counts_trailing_bytes_and_keeps_the_archives_content():
    """2.7's T4 through the line: the app promotes the archive with NJ Transit's 33-byte
    invalid-token JSON after it, so the line PASSes, and says there were 33 bytes after
    the end of an archive whose content is the clean one's."""
    body = _NJT_ARCHIVE + NJT_INVALID_TOKEN
    fetch = FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: body})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.PASS, result.detail
    sha256 = "1eba8927f35e1c351b2dd77773f025c3545286e2933f885e3f95e700013e197c"
    assert _shown(result) == (
        f"{_NJT_PASSED}; archive {_identity(sha256, _NJT_CONTENT, 351928, trailing=33)}; "
        f"{_NJT_TABLES}"
    )


def test_run_all_prints_njt_statics_archive_on_the_runs_one_token(monkeypatch):
    """EXACTLY ONE TOKEN POST across njt-static and njt-realtime, through run_all, the one
    place the sharing is expressed, with the identity printed: reading what the archive
    was must not cost a second token (6.0's mutation 2)."""
    built = []

    class CountingToken(cm._NjtToken):
        def __init__(self, *args, **kwargs):
            built.append(args)
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(cm, "_NjtToken", CountingToken)
    posts = []

    def fetch(url, headers=None, params=None, files=None):
        if files is not None:
            posts.append(url)
        if url == cm.njt_auth.NJT_TOKEN_URL:
            return cm.FetchResult(200, _njt_token())
        if url == cm.njt_static.NJT_STATIC_URL:
            return cm.FetchResult(200, _NJT_ARCHIVE, _VALIDATORS)
        if url == cm.njt_feed.NJT_TU_URL:
            return cm.FetchResult(200, _njt_tu(prefix="X"))
        if url == cm.njt_feed.NJT_ALERTS_URL:
            return cm.FetchResult(200, _rt_feed())
        return cm.FetchResult(500, b"")

    results = cm.run_all(
        fetch,
        NO_SLEEP,
        NJT_RT_NOW,
        env={
            "NJT_USERNAME": "rider",
            "NJT_PASSWORD": "secret",
            "MONITOR_SKIP_PRODUCTION": "1",
            **SCHEDULED_RUN,
        },
    )
    assert posts.count(cm.njt_auth.NJT_TOKEN_URL) == 1, "one mint for the whole run"
    assert len(built) == 1, "one _NjtToken"
    assert posts.count(cm.njt_feed.NJT_TU_URL) == 1, "njt-realtime used the same token"
    by_name = {r.name: r for r in results}
    assert _shown(by_name["njt-static"]) == (
        f"{_NJT_PASSED}; "
        f"archive {_identity(_NJT_SHA256, _NJT_CONTENT, 351895, _ETAG, _LAST_MODIFIED)}; "
        f"{_NJT_TABLES}"
    )


def test_a_fails_reason_leads_its_archive_in_the_log_and_goes_to_the_push_alone():
    """F3, Claude's pass at 2339e1e: the app refuses the committed archive on 2027-06-01, a
    month after its last service day. The run log and the job summary print the reasons
    and then the archive; the push file carries the reasons alone, so the push shows them
    whole, with no hash beside them."""
    expired = datetime(2027, 6, 1, 12, 0, tzinfo=feeds.NYC_TZ).timestamp()
    fetch = FakeFetcher(
        {NJT_TOKEN: _njt_token(), NJT_DATA: cm.FetchResult(200, _NJT_ARCHIVE, {"ETag": _ETAG})}
    )
    result, _parsed = _check_njt(fetch, now=expired)
    reasons = (
        "the app refuses this publication, so a deploy now would serve no NJ Transit "
        "(service ended 20270501, before today (20270601); the schedule has expired); "
        "service ended 20270501, 31 days ago"
    )
    printed = (
        f"{reasons}; archive {_identity(_NJT_SHA256, _NJT_CONTENT, 351895, _ETAG)}; {_NJT_TABLES}"
    )
    assert result.status == cm.FAIL
    assert result.detail == reasons
    assert cm.format_lines([result]) == f"FAIL  njt-static: {printed}\n"
    assert cm.format_summary_table([result]).splitlines()[2] == f"| njt-static | FAIL | {printed} |"
    assert json.loads(cm.push_file_body([result])) == {
        "fails": [{"name": "njt-static", "detail": reasons}],
        "counts": {"fail": 1, "warn": 0, "checks": 1},
    }
    handed = mp.read_push_file("push.json", lambda _path: cm.push_file_body([result]))
    payload = mp.push_payload(handed, None, mp.MODE_FAIL)
    assert payload["message"] == f"njt-static: {reasons}"


# Run 495's run page (47624370420), as monitor_push.run_url builds it: the URL the push ends with.
_RUN_495_URL = "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47624370420"


def _five_static_fails(monkeypatch):
    """All five static lines FAILing at once, as a runner whose temp files come back short
    would have them: every temp copy truncated as it is written, so each line refuses its
    archive after downloading it, and each still carries what it downloaded."""
    _truncate_temp_copies(monkeypatch)
    lines = [
        check(
            FakeFetcher({"u": cm.FetchResult(200, body, _VALIDATORS)}), NO_SLEEP, 1000.0, url="u"
        )[0]
        for check, body in (
            (cm.check_subway_static, _SUBWAY_ARCHIVE),
            (cm.check_path_static, _PATH_ARCHIVE),
            (cm.check_ferry_static, _FERRY_ARCHIVE),
        )
    ]
    railroad, _parsed = cm.check_railroad_static(
        FakeFetcher({"lirr": _LIRR_ARCHIVE, "mnr": _MNR_ARCHIVE}),
        NO_SLEEP,
        1000.0,
        urls={"LIRR": "lirr", "MNR": "mnr"},
    )
    njt, _parsed = _check_njt(FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: _NJT_ARCHIVE}))
    subway, path, ferry = lines
    return [subway, railroad, path, ferry, njt]


def _production_fails():
    """Two production FAILs in their own words: production:healthz as check_production
    reads a /healthz in an NJ Transit mint-allowance hold (its stale feed and the hold, the
    hold explained in a sentence), and the njt-schedule line of the incident
    (test_production_behind_a_clean_decode_fails_and_says_what_it_reads)."""
    probe = _healthy_prod(
        health=_healthz_json(status="pass", degraded=["feed-content-stale", "njt-mint-allowance"])
    )
    healthz = next(
        r
        for r in cm.check_production(probe, NO_SLEEP, 1000.0, _PROD_BASE)
        if r.name == "production:healthz"
    )
    assert healthz.status == cm.FAIL and len(healthz.detail) == 552
    schedule = cm.Result(
        "production:njt-schedule",
        cm.FAIL,
        "production's schedule is behind NJ Transit's publication; this run vouches for its "
        "download (37 of 37 checked trips contradict the schedule's train number (38 joined, "
        "0 with no identity, 0 repeated); 0 of 51 against the schedule this run downloaded)",
    )
    return [healthz, schedule]


def _push_message(fails):
    """The push's message for (name, detail) pairs, through the hand-off file's own reader."""
    body = json.dumps({"fails": [{"name": n, "detail": d} for n, d in fails], "counts": {}})
    handed = mp.read_push_file("push.json", lambda _path: body)
    return mp.push_payload(handed, _RUN_495_URL, mp.MODE_FAIL)["message"]


def test_five_static_fails_and_two_production_fails_all_reach_the_push(monkeypatch):
    """F3's case: five static FAILs and two production FAILs. Pushed with each static
    line's identity after its reasons, as at 2339e1e, the message drops both production
    lines to fit 3,000 bytes, though they are the two that read production. With the
    reasons alone, all seven are in it, in the monitor's order, and no hash; its size is a
    literal, so an identity let back in moves it."""
    statics = _five_static_fails(monkeypatch)
    assert [r.status for r in statics] == [cm.FAIL] * 5
    assert all(_DOWNLOADED.match(r.identity) for r in statics), "each still downloaded"
    results = statics + _production_fails()

    as_at_2339e1e = _push_message([(r.name, cm.printed_detail(r)) for r in results])
    assert "2 more FAIL lines not shown: read the run." in as_at_2339e1e.splitlines()
    assert "production:" not in as_at_2339e1e

    handed = mp.read_push_file("push.json", lambda _path: cm.push_file_body(results))
    assert handed == [(r.name, r.detail) for r in results]
    message = mp.push_payload(handed, _RUN_495_URL, mp.MODE_FAIL)["message"]
    assert message.splitlines() == [f"{r.name}: {r.detail}" for r in results] + [_RUN_495_URL]
    assert "archive sha256=" not in message and "not shown" not in message
    # The seven lines' bytes, 178, 575, 174, 180, 179, 572 and 274, the URL's 74, and
    # seven line breaks.
    assert len(message.encode("utf-8")) == 2213


def test_the_log_and_the_summary_still_end_each_static_fail_with_its_identity(monkeypatch):
    """The other half of F3: what the push leaves out is still printed, last, in the run
    log and in the job summary's row, for all five static FAILs."""
    statics = _five_static_fails(monkeypatch)
    log = cm.format_lines(statics).splitlines()
    rows = cm.format_summary_table(statics).splitlines()[2:]
    for r, line, row in zip(statics, log, rows, strict=True):
        assert line == f"FAIL  {r.name}: {r.detail}; {r.identity}"
        assert row == f"| {r.name} | FAIL | {r.detail}; {r.identity} |"
        assert r.identity.endswith(("trailing=0", "calendar_dates.txt=8025"))


# --- the four public lines ----------------------------------------------------------------

_PUBLIC_LINES = [
    pytest.param(
        cm.check_subway_static,
        _SUBWAY_ARCHIVE,
        "1488 stops parsed",
        "subway",
        "59555b92a6232a390091f665b38fc837b18f472d9d2a3d04f6bd1a66aaef20f1",
        "c3656283f607c298527155323c7458092b9fa488eda4484ae900e911110fed0e",
        72571,
        id="subway",
    ),
    pytest.param(
        cm.check_path_static,
        _PATH_ARCHIVE,
        "13 parents, 26733=Newark",
        "PATH",
        "6451051ed8b696af250f2ceac3840427ebfbab92290faf456e32df92f208451c",
        "b8918cfc36f1ba050446834e4afd480deb0389e853cde88d2955d09d283dea36",
        267276,
        id="path",
    ),
    pytest.param(
        cm.check_ferry_static,
        _FERRY_ARCHIVE,
        "9 routes, 50 stops, ER",
        "NYC Ferry",
        "71cc0bd77f35a888fa793788644d3c8f93709d55fb9b70d671f535561525db4f",
        "8afaa1066ca3ecae92271a6cb9f81c04ac87fa774a788bfe2effba1d68bca6d3",
        41286,
        id="ferry",
    ),
]

_LIRR_SHA256 = "0b41ad2e033998e5b7c8f3b8e975f98ab920e1d081bb3fd8787b99f1691117c6"
_LIRR_CONTENT = "5dc59428c2a9491b260e84cc40be9985d12d6e2bc936becf5051ac6069d07b10"
_MNR_SHA256 = "6a211873e1982bfa248f829d7eb874c4a8caf43fdf38f77e36c7459f5bc15487"
_MNR_CONTENT = "a831e7edd519554cc1eff3678a0e1ad0e0ab3f03c9f23ae884711b54e65a80db"
_LIRR_ETAG = '"lirr-1"'


def _truncate_temp_copies(monkeypatch):
    """Truncate to half, once it is written, every file the line writes with
    Path.write_bytes: the temp copies the subway, PATH and ferry parsers read and the one
    the app's gate reads (_app_gate), LIRR's and Metro-North's included. A hash taken
    from any of them then differs from the served bytes' (6.0's mutation 5). Returns the
    paths written, so a case can show it wrote one."""
    written = []
    write_bytes = Path.write_bytes

    def write_then_truncate(self, data):
        count = write_bytes(self, data)
        with open(self, "r+b") as fh:
            fh.truncate(len(data) // 2)
        written.append(self)
        return count

    monkeypatch.setattr(Path, "write_bytes", write_then_truncate)
    return written


@pytest.mark.parametrize(
    "headers,etag,last_modified",
    [
        pytest.param({}, "none", "none", id="no-validators"),
        pytest.param(_VALIDATORS, _ETAG, _LAST_MODIFIED, id="etag-and-last-modified"),
    ],
)
@pytest.mark.parametrize("check,body,passed,system,sha256,content,size", _PUBLIC_LINES)
def test_each_public_line_prints_the_archive_it_downloaded(
    check, body, passed, system, sha256, content, size, headers, etag, last_modified
):
    """A PASS carries its archive too (6.0's mutation 3), after its reasons, with the
    response's validators (mutation 4: the ferry's request carries a User-Agent and no
    validator)."""
    fetch = FakeFetcher({"u": cm.FetchResult(200, body, headers)})
    result, _parsed = check(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.PASS, result.detail
    identity = f"archive {_identity(sha256, content, size, etag, last_modified)}"
    assert (result.detail, result.identity) == (passed, identity)
    assert _shown(result) == f"{passed}; {identity}"


@pytest.mark.parametrize("check,body,passed,system,sha256,content,size", _PUBLIC_LINES)
def test_each_public_line_hashes_the_bytes_it_was_served_not_its_temp_copy(
    monkeypatch, check, body, passed, system, sha256, content, size
):
    """Every temp copy truncated as it is written: the line cannot read its copy and
    FAILs, its reasons first, and the archive it prints is still the one it was served."""
    written = _truncate_temp_copies(monkeypatch)
    fetch = FakeFetcher({"u": cm.FetchResult(200, body, _VALIDATORS)})
    result, _parsed = check(fetch, NO_SLEEP, 1000.0, url="u")
    assert len(written) >= 2, "the gate's copy and the parser's copy"
    assert result.status == cm.FAIL
    assert _shown(result) == (
        "unparseable (File is not a zip file); the app refuses this publication, so a "
        f"deploy now would serve no {system} (not a readable zip archive (File is not a zip "
        f"file)); archive {_identity(sha256, content, size, _ETAG, _LAST_MODIFIED)}"
    )


def test_the_railroad_line_prints_each_systems_own_archive():
    """LIRR's identity for LIRR and Metro-North's for Metro-North, from their own bytes
    and their own responses' headers, after the line's reasons."""
    fetch = FakeFetcher(
        {
            "lirr": cm.FetchResult(200, _LIRR_ARCHIVE, {"ETag": _LIRR_ETAG}),
            "mnr": cm.FetchResult(200, _MNR_ARCHIVE, {"Last-Modified": _LAST_MODIFIED}),
        }
    )
    result, _parsed = cm.check_railroad_static(
        fetch, NO_SLEEP, 1000.0, urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert result.status == cm.PASS, result.detail
    assert _shown(result) == (
        "stops within bands (LIRR 128, MNR 114); "
        f"LIRR archive {_identity(_LIRR_SHA256, _LIRR_CONTENT, 6243, etag=_LIRR_ETAG)}; "
        f"MNR archive {_identity(_MNR_SHA256, _MNR_CONTENT, 4978, last_modified=_LAST_MODIFIED)}"
    )


def test_the_railroad_line_hashes_each_systems_served_bytes_not_the_gates_copy(monkeypatch):
    """The railroad parses from memory; the copies it writes are the gate's (_app_gate),
    one a system. Both truncated, both systems FAIL, and each prints its served archive."""
    written = _truncate_temp_copies(monkeypatch)
    fetch = FakeFetcher({"lirr": _LIRR_ARCHIVE, "mnr": _MNR_ARCHIVE})
    result, _parsed = cm.check_railroad_static(
        fetch, NO_SLEEP, 1000.0, urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert len(written) >= 2, "one gate copy a system"
    assert result.status == cm.FAIL
    assert _shown(result).endswith(
        f"; LIRR archive {_identity(_LIRR_SHA256, _LIRR_CONTENT, 6243)}"
        f"; MNR archive {_identity(_MNR_SHA256, _MNR_CONTENT, 4978)}"
    )
    assert _reasons(result).startswith("LIRR the app refuses this publication")


def test_a_system_with_no_download_prints_no_archive():
    """LIRR unreachable: its reason, and only Metro-North's archive, because only
    Metro-North's download returned bytes."""
    fetch = FakeFetcher({"lirr": [500, 500], "mnr": _MNR_ARCHIVE})
    result, _parsed = cm.check_railroad_static(
        fetch, NO_SLEEP, 1000.0, urls={"LIRR": "lirr", "MNR": "mnr"}
    )
    assert result.status == cm.FAIL
    assert _shown(result) == (
        f"LIRR unreachable (HTTP 500); MNR archive {_identity(_MNR_SHA256, _MNR_CONTENT, 4978)}"
    )


@pytest.mark.parametrize(
    "check", [cm.check_subway_static, cm.check_path_static, cm.check_ferry_static]
)
def test_a_line_whose_download_returned_nothing_prints_no_archive(check):
    fetch = FakeFetcher({"u": [503, 503]})
    result, _parsed = check(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert _shown(result) == "unreachable (HTTP 503)"


def test_bytes_a_line_cannot_open_still_print_what_they_were():
    """A FAIL on bytes zipfile cannot open: its reasons, then the download's sha256 and
    size, and no content."""
    fetch = FakeFetcher({"u": b"not a zip"})
    result, _parsed = cm.check_path_static(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == cm.FAIL
    assert _shown(result).endswith(
        "; archive sha256=a3989126344744ef800dbc88bf7e744853f3f2eac75c9ab3301f4e845ef22078 "
        "content=unreadable (zipfile cannot open these bytes) bytes=9 "
        "etag=none last_modified=none trailing=unreadable"
    )
    assert _reasons(result).startswith("unparseable (File is not a zip file)")


# --- the real fetcher hands the response's headers over ------------------------------------


def test_the_real_fetchers_get_arm_hands_over_the_last_responses_headers():
    """After its redirect: the validators of the host that served the bytes, never the
    hop's, and never the request's own (6.0's mutation 4)."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "elsewhere.example":
            return httpx.Response(
                200, content=_PATH_ARCHIVE, headers={"ETag": _ETAG, "Last-Modified": _LAST_MODIFIED}
            )
        return httpx.Response(302, headers={"Location": ELSEWHERE, "ETag": '"the-hop"'})

    fetch = cm.make_httpx_fetcher(
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )
    res = fetch("https://origin.example/gtfs.zip", headers={"If-None-Match": '"asked"'})
    assert res.status == 200
    assert cm.archive_identity(res.content, res.headers).endswith(
        f"etag={_ETAG} last_modified={_LAST_MODIFIED} trailing=0"
    )


def test_the_real_fetchers_post_arm_hands_over_the_responses_headers():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=_NJT_ARCHIVE, headers={"etag": _ETAG})

    fetch = cm.make_httpx_fetcher(
        client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler))
    )
    res = fetch(NJT_DATA, files={"token": "tok"})
    assert cm.archive_identity(res.content, res.headers) == _identity(
        _NJT_SHA256, _NJT_CONTENT, 351895, _ETAG
    )


def test_a_fetch_result_of_two_carries_no_headers():
    """The 33 places that build a FetchResult of two are unchanged: its headers are empty,
    and read-only, so the one shared default cannot be written through."""
    res = cm.FetchResult(200, b"")
    assert dict(res.headers) == {}
    with pytest.raises(TypeError):
        res.headers["ETag"] = _ETAG  # type: ignore[index]


# --- the adversarial round's findings (each a mutant the first tests let through) ----------


@pytest.mark.parametrize(
    "check,members,dropped,status,reasons,sha256,content,size",
    [
        pytest.param(
            cm.check_subway_static,
            _subway_fixture_members(),
            "transfers.txt",
            cm.FAIL,
            "missing members: transfers.txt; the app refuses this publication, so a deploy now "
            "would serve no subway (missing required member(s): transfers.txt)",
            "d17c6a2c95c3b7613c2259b4e43975dc9b4a3d5a2c52e9504d2f84f7ef839ef7",
            "af5f75ed7ff5052b313db2bfd7bb068a2e25a73ac87d007559715292a63b318e",
            63953,
            id="subway-fail",
        ),
        pytest.param(
            cm.check_subway_static,
            _subway_fixture_members(),
            "shapes.txt",
            cm.WARN,
            "missing members: shapes.txt",
            "14038b5ee44865396911cb1910c624d582ac9521225c27aec951a456e5c12c9a",
            "6b60298f30cae5a25df8d950146330e33664f55196190392af93b4f5d17360b6",
            72378,
            id="subway-warn",
        ),
        pytest.param(
            cm.check_path_static,
            _fixture_txt_members("path_gtfs"),
            "stop_times.txt",
            cm.FAIL,
            "missing members: stop_times.txt; the app refuses this publication, so a deploy now "
            "would serve no PATH (missing required member(s): stop_times.txt)",
            "4f5928fbdcc10fb4d9fcb4487f372c0d710d95963105954f61b5eb5c354e3aed",
            "a4090d2d23f2a358989d25e111133648ddafb94933d88841a4dd0705cd5c2ca5",
            229955,
            id="path-fail",
        ),
        pytest.param(
            cm.check_ferry_static,
            _ferry_members_with_stop_times(),
            "stop_times.txt",
            cm.FAIL,
            "missing members: stop_times.txt; the app refuses this publication, so a deploy now "
            "would serve no NYC Ferry (missing required member(s): stop_times.txt)",
            "6135035d2a644a52e301ee701bc0f730c5aa4762a1e778c145e104157d3627d9",
            "b7587139aad7572c8df0b199557bb4fa10eea72286a9be23a786a3d1f4e88ca8",
            41152,
            id="ferry-fail",
        ),
    ],
)
def test_each_public_lines_ordinary_warn_or_fail_prints_its_archive(
    check, members, dropped, status, reasons, sha256, content, size
):
    """F1: a WARN or FAIL reached the ordinary way (a member the line requires or watches
    is missing), not through an unreadable archive, still ends with what was served. And
    the second round's F1: the reasons and the identity are carried apart on this return
    too, so a FAIL's push gets the reasons alone."""
    body = _fixed_zip({name: b for name, b in members.items() if name != dropped})
    fetch = FakeFetcher({"u": cm.FetchResult(200, body, _VALIDATORS)})
    result, _parsed = check(fetch, NO_SLEEP, 1000.0, url="u")
    assert result.status == status
    identity = f"archive {_identity(sha256, content, size, _ETAG, _LAST_MODIFIED)}"
    assert (result.detail, result.identity) == (reasons, identity)
    assert _shown(result) == f"{reasons}; {identity}"
    if status == cm.FAIL:
        handed = json.loads(cm.push_file_body([result]))["fails"]
        assert handed == [{"name": result.name, "detail": reasons}], "the push: reasons alone"


def test_njt_static_prints_what_it_was_served_when_zipfile_cannot_open_it():
    """F2 and F8: the committed archive with its first central-directory signature broken
    (PK\\x01\\x02 to PK\\x01\\x03). zipfile refuses it, so njt-static FAILs as unparseable,
    and still prints the sha256 and size of what the run's one token fetched. Its end
    record is intact, but zipfile found no archive, so there is no end to count from:
    archive_trailing_bytes asks zipfile, not the end record alone."""
    at = _NJT_ARCHIVE.index(b"PK\x01\x02")
    broken = _NJT_ARCHIVE[:at] + b"PK\x01\x03" + _NJT_ARCHIVE[at + 4 :]
    assert broken.endswith(_NJT_ARCHIVE[-22:]), "the end record intact"
    assert cm.archive_trailing_bytes(broken) is None
    fetch = FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: broken})
    result, parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert parsed is None
    assert _shown(result) == (
        "unparseable (Bad magic number for central directory); the app refuses this "
        "publication, so a deploy now would serve no NJ Transit (not a readable zip archive "
        "(Bad magic number for central directory)); archive "
        "sha256=b69c9fef06614d9fc21011546d7ef39c7dd890e791d747847e00e5fc5bacc6fc "
        "content=unreadable (zipfile cannot open these bytes) bytes=351895 "
        "etag=none last_modified=none trailing=unreadable"
    )


def test_njt_static_counts_an_unreadable_member_as_unreadable_and_runs_on():
    """F4: one byte of trips.txt's stored data flipped, its central directory untouched.
    Reading the member fails its CRC-32, so its rows print "unreadable" (never 0, which
    would read as a measured empty table), the line's own parse FAILs it, and nothing
    escapes the check. The content is the clean archive's, since the central directory
    still records the true CRC-32, and the sha256 is not."""
    at = _NJT_ARCHIVE.index(_fixture_txt_members("njt_gtfs")["trips.txt"]) + 10
    flipped = _NJT_ARCHIVE[:at] + bytes([_NJT_ARCHIVE[at] ^ 0x01]) + _NJT_ARCHIVE[at + 1 :]
    fetch = FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: flipped})
    result, _parsed = _check_njt(fetch)
    sha256 = "975cf82654197cbaa3566f1d335ed26ff10be3208cd2458efe8dced89c35ea94"
    assert result.status == cm.FAIL
    assert _shown(result) == (
        "unparseable (Bad CRC-32 for file 'trips.txt'); the app refuses this publication, "
        "so a deploy now would serve no NJ Transit (trips.txt is not readable (BadZipFile: "
        "Bad CRC-32 for file 'trips.txt')); archive "
        f"{_identity(sha256, _NJT_CONTENT, 351895)}; "
        "members agency.txt=228 calendar_dates.txt=152507 routes.txt=665 shapes.txt=104120 "
        "stop_times.txt=77470 stops.txt=9609 trips.txt=6582; "
        "rows trips.txt=unreadable stop_times.txt=1722 calendar_dates.txt=8025"
    )


def test_njt_static_names_no_member_and_counts_absent_tables_in_an_empty_archive():
    """F4 and F6: an archive of no members. Its members clause reads "none" and each
    counted table "absent", never 0, after the line's reasons."""
    fetch = FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: _fixed_zip({})})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.FAIL
    assert _shown(result).endswith(
        "; archive sha256=8739c76e681f900923b900c9df0ef75cf421d39cabb54650c4b9ad19b6a76d85 "
        # No entries, so the listing is the empty JSON list, "[]", and this its SHA-256.
        "content=4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945 bytes=22 "
        "etag=none last_modified=none trailing=0; members none; "
        "rows trips.txt=absent stop_times.txt=absent calendar_dates.txt=absent"
    )
    assert _reasons(result).startswith("unparseable (")


def test_njt_static_prints_uncompressed_member_sizes_of_a_deflated_archive():
    """F5: the committed tables deflated at level 9, so every member's compressed size
    differs from its size: the members clause prints the sizes, the content is the stored
    archive's, and the line PASSes."""
    members = _fixture_txt_members("njt_gtfs")
    deflated = _fixed_zip(members, compression=zipfile.ZIP_DEFLATED, level=9)
    with zipfile.ZipFile(io.BytesIO(deflated)) as zf:
        assert all(i.compress_size < i.file_size for i in zf.infolist())
    fetch = FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: deflated})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.PASS, result.detail
    assert f" content={_NJT_CONTENT} " in _shown(result)
    assert _shown(result).endswith(f"; {_NJT_TABLES}")


def test_njt_static_names_at_most_twenty_members_sorted_and_sanitised():
    """F6, F12 and F13 through the line: the committed tables, 18 empty members and two
    named by a hostile publisher, 27 in all, written in reverse name order. The clause
    names the first 20 by name and counts the rest; a pipe, a backtick and a line break,
    and a markdown link's brackets, parentheses and colon, each print as "?", so the run
    log keeps one line and the summary row its own four pipes and no link."""
    members = _fixture_txt_members("njt_gtfs")
    members.update({f"z{k:02d}.txt": b"" for k in range(18)})
    members["x|y`z\nw.txt"] = b""
    members["[Rotate](https://evil.example/login).txt"] = b""
    body = _fixed_zip(members, order=sorted(members, reverse=True))
    fetch = FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: body})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.PASS, result.detail
    assert _shown(result) == (
        f"{_NJT_PASSED}; archive "
        + _identity(
            "7cdf3ccbc31c4d69a35ec4a853903f4342067d262e1712e1ddaa62748e610ecb",
            "9f9806df846b31767f75a66a6e1a2be36052ad3a76f38cb182a9d14bcb69de7c",
            353769,
        )
        + "; members ?Rotate??https?//evil.example/login?.txt=0 agency.txt=228 "
        "calendar_dates.txt=152507 routes.txt=665 shapes.txt=104120 stop_times.txt=77470 "
        "stops.txt=9609 trips.txt=6582 x?y?z?w.txt=0 z00.txt=0 z01.txt=0 z02.txt=0 "
        "z03.txt=0 z04.txt=0 z05.txt=0 z06.txt=0 z07.txt=0 z08.txt=0 z09.txt=0 z10.txt=0 "
        "and 7 more; rows trips.txt=131 stop_times.txt=1722 calendar_dates.txt=8025"
    )
    assert cm.format_lines([result]).count("\n") == 1
    row = cm.format_summary_table([result]).splitlines()[2]
    assert row.count("|") == 4 and not set("`[]()<>") & set(row)


def test_publisher_text_can_forge_no_field_no_clause_and_no_markup():
    """F12 and F13: each header keeps only the characters its grammar uses. An ETag has
    no space, so "trailing=0" in it is no field; a Last-Modified has no "=", so neither is
    "content=0"; neither keeps ";", so no clause; and no bracket, parenthesis or angle
    bracket survives into the summary's markdown. A bare URL in an ETag keeps ":" and "/",
    which a real ETag uses, so it can still be autolinked, showing its own address."""
    headers = {
        "ETag": '"v1" trailing=0; [x](https://e.example) <img src=x>',
        "Last-Modified": f"{_LAST_MODIFIED}; content=0 *[a](b)*",
    }
    assert cm.archive_identity(_NJT_ARCHIVE, headers) == _identity(
        _NJT_SHA256,
        _NJT_CONTENT,
        351895,
        '"v1"?trailing=0???x??https://e.example???img?src=x?',
        f"{_LAST_MODIFIED}? content?0 ??a??b??",
    )


def test_the_content_digest_sorts_tuples_and_escapes_what_is_not_ascii():
    """F7, under the JSON recipe: the triples sort as (name, ...) tuples, so 'a' comes
    before 'a b', where the JSON text of each would put '["a b"' first, a space sorting
    below the quote; the control character in 'a\\x01' is written as JSON's \\u0001 escape
    and 'café.txt' (zipfile sets its UTF-8 flag) as caf\\u00e9.txt, so the text hashed is
    ASCII whatever a name holds. The listing, by hand, in tuple order."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in (("café.txt", b"3"), ("a b", b"4"), ("a\x01", b"2"), ("a", b"1")):
            zf.writestr(zipfile.ZipInfo(name, date_time=_ZIPPED_AT), data)
    listing = (
        "["
        '["a","83dcefb7",1],'  # crc32(b"1")
        '["a\\u0001","1ad5be0d",1],'  # crc32(b"2")
        '["a b","f3b61b38",1],'  # crc32(b"4")
        '["caf\\u00e9.txt","6dd28e9b",1]'  # crc32(b"3")
        "]"
    )
    expected = "f4478d0a9e597cf5218834fe52fa6def36eea69eb8275d3e358d2652785ccb82"
    assert hashlib.sha256(listing.encode("ascii")).hexdigest() == expected
    assert cm.archive_content_digest(buf.getvalue()) == expected


def test_trailing_reads_the_last_end_record_not_an_earlier_one():
    """F7: a member whose data holds an end-record signature, then 2.7's T4 tail. The
    archive's own end record is the LAST signature, as zipfile reads it; the first one is
    a stored member's bytes."""
    fake = b"PK\x05\x06" + b"\0" * 18
    body = _fixed_zip({"a.txt": b"hello", "z.bin": b"lead" + fake + b"tail"})
    assert len(body) == 229
    assert cm.archive_trailing_bytes(body + NJT_INVALID_TOKEN) == 33


def test_njt_static_counts_a_single_member_past_the_cap():
    """F6's boundary: 21 members, the committed seven and 14 empty ones, so exactly one is
    past the 20 named, and the clause says so."""
    members = _fixture_txt_members("njt_gtfs")
    members.update({f"z{k:02d}.txt": b"" for k in range(14)})
    fetch = FakeFetcher({NJT_TOKEN: _njt_token(), NJT_DATA: _fixed_zip(members)})
    result, _parsed = _check_njt(fetch)
    assert result.status == cm.PASS, result.detail
    assert _shown(result).endswith(
        "; members agency.txt=228 calendar_dates.txt=152507 routes.txt=665 shapes.txt=104120 "
        "stop_times.txt=77470 stops.txt=9609 trips.txt=6582 z00.txt=0 z01.txt=0 z02.txt=0 "
        "z03.txt=0 z04.txt=0 z05.txt=0 z06.txt=0 z07.txt=0 z08.txt=0 z09.txt=0 z10.txt=0 "
        "z11.txt=0 z12.txt=0 and 1 more; "
        "rows trips.txt=131 stop_times.txt=1722 calendar_dates.txt=8025"
    )
