"""Endpoint tests against the FastAPI app without running the lifespan.

httpx's ASGITransport never sends lifespan events, so app.state is primed
manually per test and no real MTA endpoint is ever contacted.
"""

import asyncio
import copy
import hashlib
import io
import itertools
import json
import logging
import time
import types
import zipfile
from pathlib import Path

import held_generations
import httpx
import njt_generations
import pytest
from held_generations import held, hold

import bus_static
import feeds
import main as app_module
import models
import njt_auth
import pollers
import static_shared
import warmups
from conftest import configure_njt
from routes import status as status_routes
from tests import negatives

pytestmark = pytest.mark.anyio

# CONTRACT 6.1 added observed_at + provenance to every row model, so every literal
# here that is compared against a SERVED body carries them. They read `None` and
# `"unknown"` because these entries are seeded into the cache directly rather than
# produced by a decoder: the defaults are exactly what a row that never went through
# a decoder should say about itself.
_PAIR = {"observed_at": None, "provenance": "unknown"}
# The five arrivals envelopes gained served_at, systems and a content clock. The
# ferry and PATH endpoints serve a single feed with no per-system block anywhere, so
# their `systems` is null by construction and their content clock is read off the
# ROWS (the envelope's own is the VehiclePositions header, which dates boats and not
# dock predictions).
_ARRIVALS_ENVELOPE = {"systems": None}


def _served(rows):
    """The served form of a list of decoder-shaped arrival rows: the response model
    fills the contract defaults on the way out, so a fixture that stands for app
    STATE and the body that carries it differ by exactly the pair."""
    return [{**row, **_PAIR} for row in rows]


BUSES = [
    {
        "id": "MTA NYCT_1",
        "route_id": "M15",
        "latitude": 40.7,
        "longitude": -74.0,
        "bearing": 90.0,
        **_PAIR,
    }
]
TRAINS = [
    {
        "trip_id": "70000_1..N01R",
        "route_id": "1",
        "latitude": 40.7,
        "longitude": -74.0,
        "stop_id": "101N",
        "stop_name": "Alpha",
        "direction": "Northbound",
        "prev_lat": 40.69,
        "prev_lon": -74.01,
        "prev_time": 999.0,
        "next_time": 1002.0,
        **_PAIR,
    }
]
RAILROADS = [
    {
        "system": "MNR",
        "trip_id": "1797",
        "route_id": "4",
        "latitude": 41.0,
        "longitude": -73.5,
        "bearing": None,
        "train_num": "1797",
        "stop_id": None,
        "stop_name": None,
        "direction": None,
        "prev_lat": None,
        "prev_lon": None,
        "prev_time": None,
        "next_time": None,
        **_PAIR,
    }
]


@pytest.fixture
def cache():
    app_module.app.state.feed_cache = {
        "buses": app_module._fresh_entry(),
        "subways": app_module._fresh_entry(),
        "railroads": app_module._fresh_entry(),
        "path": app_module._fresh_entry(),
        "ferry": app_module._fresh_entry(),
        "njt": app_module._fresh_entry(),
    }
    app_module.app.state.subway_feed_health = None
    app_module.app.state.subway_unmapped_routes = {}
    app_module.app.state.railroad_feed_health = None
    app_module.app.state.path_feed_health = None
    app_module.app.state.ferry_feed_health = None
    app_module.app.state.njt_feed_health = None
    return app_module.app.state.feed_cache


@pytest.fixture
async def client(cache):
    transport = httpx.ASGITransport(app=app_module.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


# ---------------- /api/buses and /api/subways cache states ----------------


@pytest.mark.parametrize("path", ["/api/buses", "/api/subways"])
async def test_empty_cache_returns_warming_up_503(client, path):
    res = await client.get(path)
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_successful_refresh_serves_envelope(client, cache):
    cache["buses"].update(data=BUSES, fetched_at=1000.0, feed_timestamp=995.0, error=None)
    cache["subways"].update(data=TRAINS, fetched_at=1001.0, feed_timestamp=996.0, error=None)
    res = await client.get("/api/buses")
    assert res.status_code == 200
    # served_at (R1) is stamped at response build, so it is present and at/after
    # the poll time; the rest of the envelope is exact. A live feed is no-store.
    body = res.json()
    assert body.pop("served_at") >= 1000.0
    # Buses are a SINGLE upstream, so their envelope gains no systems block: the
    # top-level fetched_at already means what a per-system one would (C2 opt-in).
    assert body == {"fetched_at": 1000.0, "feed_timestamp": 995.0, "data": BUSES}
    assert res.headers.get("cache-control") == "no-store"
    res = await client.get("/api/subways")
    body = res.json()
    assert body.pop("served_at") >= 1001.0
    # The subway envelope DOES carry one (8 feed groups). It is null here because
    # this entry was seeded directly rather than by a poll.
    assert body == {
        "fetched_at": 1001.0,
        "feed_timestamp": 996.0,
        "data": TRAINS,
        "systems": None,
    }
    assert res.headers.get("cache-control") == "no-store"


async def test_served_at_advances_while_fetched_at_holds(client, cache, monkeypatch):
    # The core served_at invariant (R1): served_at moves on every response even
    # though the cache entry (data + fetched_at) is frozen. This is precisely the
    # signature of a stuck poller serving frozen last-known data, which the old
    # model was blind to. Drive it with an advancing clock so two fast sequential
    # requests get strictly increasing served_at while fetched_at stays put.
    cache["buses"].update(data=BUSES, fetched_at=1000.0, feed_timestamp=995.0, error=None)
    # A monotonic clock: every time.time() call returns a strictly larger value
    # (unbounded because the request path calls it more than once). served_at is
    # whichever tick the handler grabbed, so assert it STRICTLY INCREASES across
    # the two requests rather than pinning exact values.
    clock = itertools.count(2000.0, 0.001)
    monkeypatch.setattr(app_module.time, "time", lambda: next(clock))
    first = (await client.get("/api/buses")).json()
    second = (await client.get("/api/buses")).json()
    assert first["fetched_at"] == second["fetched_at"] == 1000.0  # poll time frozen
    assert second["served_at"] > first["served_at"] > 1000.0  # response time advances
    assert second["served_at"] > second["fetched_at"]  # the stuck-poller gap widens


async def test_stale_data_beats_subsequent_error(client, cache):
    # A successful refresh followed by a failed one: last-known data is
    # served, with the old fetched_at/feed_timestamp exposing the staleness.
    cache["buses"].update(data=BUSES, fetched_at=1000.0, feed_timestamp=995.0, error=None)
    app_module._note_failure(cache["buses"], 502, "Upstream MTA feed error: boom")
    res = await client.get("/api/buses")
    assert res.status_code == 200
    body = res.json()
    # served_at keeps advancing even though the poll is now failing (fetched_at
    # frozen): that widening served_at - fetched_at gap is exactly the stuck-poller
    # staleness the frontend now reads.
    assert body.pop("served_at") >= 1000.0
    assert body == {"fetched_at": 1000.0, "feed_timestamp": 995.0, "data": BUSES}


async def test_never_filled_cache_serves_recorded_503(client, cache):
    app_module._note_failure(cache["buses"], 503, "BUS_TIME_API_KEY is not set.")
    res = await client.get("/api/buses")
    assert res.status_code == 503
    # Exact match on purpose: the contract under test is that the endpoint
    # serves the recorded detail verbatim, and the test primed that string.
    assert res.json()["detail"] == "BUS_TIME_API_KEY is not set."


async def test_never_filled_cache_serves_recorded_502(client, cache):
    app_module._note_failure(cache["subways"], 502, "All subway feeds failed: timeout")
    res = await client.get("/api/subways")
    assert res.status_code == 502
    # Exact match on purpose: verbatim pass-through of the recorded detail.
    assert res.json()["detail"] == "All subway feeds failed: timeout"


# ---------------- /api/railroads cache states + feed health ----------------


async def test_railroads_warming_up_503(client):
    res = await client.get("/api/railroads")
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_railroads_successful_envelope(client, cache):
    cache["railroads"].update(data=RAILROADS, fetched_at=1001.0, feed_timestamp=None, error=None)
    res = await client.get("/api/railroads")
    assert res.status_code == 200
    body = res.json()
    assert body.pop("served_at") >= 1001.0
    # systems is null on a directly-seeded entry (no poll wrote it); the railroad
    # envelope carries the key because it aggregates LIRR + MNR.
    assert body == {
        "fetched_at": 1001.0,
        "feed_timestamp": None,
        "data": RAILROADS,
        "systems": None,
    }
    assert res.headers.get("cache-control") == "no-store"


async def test_railroads_stale_data_beats_subsequent_error(client, cache):
    cache["railroads"].update(data=RAILROADS, fetched_at=1001.0, feed_timestamp=None, error=None)
    app_module._note_failure(cache["railroads"], 502, "Upstream MTA feed error: boom")
    res = await client.get("/api/railroads")
    assert res.status_code == 200
    assert res.json()["data"] == RAILROADS  # last-known data still served


async def test_railroad_refresh_records_partial_feed_health(client, cache, monkeypatch):
    # One system fails, one returns data: the entry error stays clear, but the
    # partial outage is recorded for /api/status (parallel to the subway case).
    #
    # C2 MADE THIS FAKE'S OLD FORM SELF-CONTRADICTORY: it declared MNR failed while
    # returning MNR trains, which the real fetch_railroad_trains cannot do (it only
    # ever returns trains from systems that decoded). The pre-C2 poller published
    # whatever came back, so the contradiction was invisible; now a failed system's
    # data comes from retention, not from the fetch, so a fake that lies about which
    # system decoded gets a different (and correct) answer. The fake is honest now:
    # LIRR decodes, MNR does not.
    lirr_train = {**RAILROADS[0], "system": "LIRR", "trip_id": "lirr-1"}

    # The sixth element is the position ladder's counts per decoded system (contract
    # 6.3). Empty in the fakes that are not about them, so each block's `positions`
    # stays last-known (null); tests/test_f01_positions.py serves the real ones.
    async def partial(client_arg, stops_arg):
        return [lirr_train], {}, 996.0, ["MNR"], {"LIRR": 996.0}, {}

    monkeypatch.setattr(app_module, "fetch_railroad_trains", partial)
    await app_module._refresh_railroads(app_module.app, client=None)
    assert cache["railroads"]["error"] is None
    # The surviving system is published; MNR contributes nothing because there is no
    # previous generation to retain (this is the first poll).
    assert cache["railroads"]["data"] == [lirr_train]
    assert cache["railroads"]["feed_timestamp"] == 996.0  # threaded through from the fetch
    # And the per-system block tells the truth about which one is behind.
    systems = cache["railroads"]["systems"]
    assert systems["LIRR"]["ok"] is True and systems["LIRR"]["fetched_at"] is not None
    assert systems["MNR"]["ok"] is False and systems["MNR"]["fetched_at"] is None
    total = len(feeds.RAILROAD_FEED_URLS)
    assert app_module.app.state.railroad_feed_health == {
        "total": total,
        "ok": total - 1,
        "failed": ["MNR"],
    }


async def test_railroad_refresh_total_failure_marks_all_feeds_failed(client, cache, monkeypatch):
    async def boom(client_arg, stops_arg):
        raise RuntimeError("All railroad feeds failed: every system timed out")

    monkeypatch.setattr(app_module, "fetch_railroad_trains", boom)
    await app_module._refresh_railroads(app_module.app, client=None)
    total = len(feeds.RAILROAD_FEED_URLS)
    health = app_module.app.state.railroad_feed_health
    assert health["total"] == total and health["ok"] == 0
    assert len(health["failed"]) == total
    assert cache["railroads"]["error"]["status"] == 502


async def test_railroad_refresh_replaces_only_decoded_systems_arrivals(client, cache, monkeypatch):
    # Decision 3: a poll where only LIRR decoded refreshes LIRR's arrivals while
    # leaving MNR's last-known arrivals intact (per-system leniency).
    app_module.app.state.railroad_arrivals = {
        "LIRR": {"12": {"Outbound": [{"route_id": "5", "trip_id": "old", "arrival": 1.0}]}},
        # FUTURE arrival times: C2 prunes a RETAINED system's already-departed rows
        # (an expired row sorts ahead of every live one and would fill the cap), so a
        # fixture using epoch-ish times would be deleted by that rule rather than by
        # the retention this test is about.
        "MNR": {"1": {"Trains": [{"route_id": "1", "trip_id": "keep", "arrival": 1e12}]}},
    }
    new_lirr = {"12": {"Inbound": [{"route_id": "5", "trip_id": "new", "arrival": 1e12}]}}

    async def only_lirr(client_arg, stops_arg):
        return RAILROADS, {"LIRR": new_lirr}, 996.0, ["MNR"], {"LIRR": 996.0}, {}

    monkeypatch.setattr(app_module, "fetch_railroad_trains", only_lirr)
    await app_module._refresh_railroads(app_module.app, client=None)
    arrivals = app_module.app.state.railroad_arrivals
    assert arrivals["LIRR"] == new_lirr  # LIRR fully replaced (old dropped)
    assert arrivals["MNR"]["1"]["Trains"][0]["trip_id"] == "keep"  # MNR preserved


# ---------------- /api/bus-route/{id} index states ----------------


@pytest.fixture
def bus_index(tmp_path, monkeypatch):
    """Point the route cache at tmp and give tests status/partial knobs."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    monkeypatch.setattr(bus_static, "BUS_CACHE_DIR", cache_dir)

    def set_state(status, partial=False):
        monkeypatch.setattr(bus_static, "_status", status)
        monkeypatch.setattr(bus_static, "_partial", partial)

    return cache_dir, set_state


@pytest.mark.parametrize("status", ["missing", "building"])
async def test_bus_route_503_while_indexing(client, bus_index, status):
    _, set_state = bus_index
    set_state(status)
    res = await client.get("/api/bus-route/M15")
    assert res.status_code == 503
    assert "indexing" in res.json()["detail"]


async def test_bus_route_503_when_build_failed(client, bus_index):
    _, set_state = bus_index
    set_state("failed")
    res = await client.get("/api/bus-route/M15")
    assert res.status_code == 503
    assert "could not be built" in res.json()["detail"]


async def test_bus_route_404_mentions_incomplete_index_when_partial(client, bus_index):
    _, set_state = bus_index
    set_state("ready", partial=True)
    res = await client.get("/api/bus-route/M15")
    assert res.status_code == 404
    assert "incomplete" in res.json()["detail"]


async def test_bus_route_plain_404_when_index_complete(client, bus_index):
    _, set_state = bus_index
    set_state("ready", partial=False)
    res = await client.get("/api/bus-route/M15")
    assert res.status_code == 404
    assert "incomplete" not in res.json()["detail"]


async def test_bus_route_serves_cached_file(client, bus_index):
    cache_dir, set_state = bus_index
    set_state("ready")
    geometry = {"route": "M15", "directions": [[[40.7, -74.0], [40.71, -74.01]]]}
    (cache_dir / "M15.json").write_text(json.dumps(geometry))
    res = await client.get("/api/bus-route/M15")
    assert res.status_code == 200
    assert res.json() == geometry


async def test_bus_route_traversal_never_reads_outside_cache(client, bus_index, tmp_path):
    cache_dir, set_state = bus_index
    set_state("ready")
    # Plant a file OUTSIDE the cache dir that a "../" traversal would reach.
    secret = {"route": "evil", "directions": []}
    (tmp_path / "evil.json").write_text(json.dumps(secret))
    res = await client.get("/api/bus-route/..%2Fevil")
    assert res.status_code == 404
    assert res.json() != secret
    # The geometry reader itself must also reject the id outright.
    assert bus_static.get_route_geometry("../evil") is None


# ---------------- /api/status ----------------


@pytest.fixture
def status_env(bus_index, tmp_path, monkeypatch):
    """No static GTFS on disk by default; index state via bus_index knobs."""
    import static_data

    monkeypatch.setattr(static_data, "SUBWAY_GTFS_ZIP", tmp_path / "absent.zip")
    return bus_index


async def test_status_warming_state(client, status_env):
    _, set_state = status_env
    set_state("building")
    res = await client.get("/api/status")
    assert res.status_code == 200
    body = res.json()
    assert body["feeds"]["buses"] == {
        "fetched_at": None,
        "age_s": None,
        "feed_age_s": None,
        "last_error": None,
    }
    assert body["bus_route_index"] == {"status": "building", "partial": False}
    assert body["static_subway_gtfs"] is None
    # R1: status carries a top-level served_at (this snapshot's build time) and is
    # no-store, since it is a live operational read like the feeds.
    assert isinstance(body["served_at"], float)
    assert res.headers.get("cache-control") == "no-store"


async def test_status_reports_ages_errors_and_gtfs_mtime(
    client, cache, status_env, tmp_path, monkeypatch
):
    import time as time_mod

    import static_data

    _, set_state = status_env
    set_state("ready", partial=True)
    gtfs = tmp_path / "gtfs_subway.zip"
    gtfs.write_bytes(b"zip")
    monkeypatch.setattr(static_data, "SUBWAY_GTFS_ZIP", gtfs)

    fetched = time_mod.time() - 30
    cache["buses"].update(data=BUSES, fetched_at=fetched, feed_timestamp=fetched - 5, error=None)
    app_module._note_failure(cache["subways"], 502, "All subway feeds failed: timeout")

    res = await client.get("/api/status")
    body = res.json()
    assert 29 <= body["feeds"]["buses"]["age_s"] <= 40
    assert body["feeds"]["buses"]["feed_age_s"] == 5.0  # fetched_at - feed_timestamp
    assert body["feeds"]["buses"]["last_error"] is None
    assert body["feeds"]["subways"]["feed_age_s"] is None  # never filled
    assert body["feeds"]["subways"]["last_error"] == {
        "status": 502,
        "detail": "All subway feeds failed: timeout",
    }
    assert body["bus_route_index"] == {"status": "ready", "partial": True}
    assert body["static_subway_gtfs"]["age_s"] >= 0
    # No secrets or filesystem paths in the payload.
    text = res.text
    assert "BUS_TIME_API_KEY=" not in text
    assert str(tmp_path) not in text and "/Users/" not in text and "/app/" not in text


async def test_status_reports_subway_feed_health(client, status_env):
    app_module.app.state.subway_feed_health = {"total": 8, "ok": 7, "failed": ["BDFM"]}
    res = await client.get("/api/status")
    assert res.status_code == 200
    assert res.json()["subway_feeds"] == {"total": 8, "ok": 7, "failed": ["BDFM"]}


async def test_status_reports_railroad_feed_health(client, status_env):
    app_module.app.state.railroad_feed_health = {"total": 2, "ok": 1, "failed": ["MNR"]}
    res = await client.get("/api/status")
    assert res.status_code == 200
    assert res.json()["railroad_feeds"] == {"total": 2, "ok": 1, "failed": ["MNR"]}


async def test_status_reports_path_feed_health_and_cache_entry(client, cache, status_env):
    # The PATH bridge is a polled feed like the others: its cache entry rides
    # the feeds map automatically and its single-feed health is reported
    # alongside subway_feeds/railroad_feeds.
    app_module.app.state.path_feed_health = {"total": 1, "ok": 0, "failed": ["PATH"]}
    res = await client.get("/api/status")
    assert res.status_code == 200
    body = res.json()
    # The failure-branch health dict carries no unresolved count (no decode
    # ran); the model default fills 0 at the boundary.
    assert body["path_feeds"] == {"total": 1, "ok": 0, "failed": ["PATH"], "unresolved": 0}
    assert "path" in body["feeds"]  # the cache entry surfaces with the other feeds


async def test_status_reports_path_static(client, status_env):
    # PATH can loop in "failed" indefinitely (single system, so an empty load is a
    # total failure), so its warmup state must be visible in the operational
    # snapshot alongside subway_static and railroad_static. Railroad joins it there
    # only when EVERY system came back empty (R3); a partial load still reaches ready.
    hold(
        app_module.app.state,
        path_static_status="failed",
    )
    res = await client.get("/api/status")
    assert res.status_code == 200
    assert res.json()["path_static"] == "failed"


async def test_status_reports_ferry_static(client, status_env):
    # NYC Ferry is a single-system static group like PATH, so its warmup state
    # is likewise reported in the snapshot.
    hold(
        app_module.app.state,
        ferry_static_status="ready",
    )
    res = await client.get("/api/status")
    assert res.status_code == 200
    assert res.json()["ferry_static"] == "ready"


async def test_status_reports_ferry_feed_health_and_cache_entry(client, cache, status_env):
    # The ferry realtime feed rides the feeds map like the others, and its
    # single-feed health surfaces alongside subway_feeds/railroad_feeds/path_feeds.
    app_module.app.state.ferry_feed_health = {"total": 1, "ok": 1, "failed": []}
    res = await client.get("/api/status")
    assert res.status_code == 200
    body = res.json()
    assert body["ferry_feeds"] == {"total": 1, "ok": 1, "failed": []}
    assert "ferry" in body["feeds"]  # the cache entry surfaces with the other feeds


# ---------------- upstream error sanitization (no key/URL leakage) ----------------


async def test_bus_refresh_error_never_records_url_or_key(client, cache, monkeypatch):
    # httpx error text embeds the request URL. For the bus feed that URL
    # carries the API key, and recorded details are served to clients.
    async def boom(client_arg):
        raise httpx.ConnectError(
            "Connect failed for url "
            "'https://gtfsrt.prod.obanyc.com/vehiclePositions?key=SECRETVALUE123'"
        )

    monkeypatch.setattr(app_module, "fetch_vehicle_positions", boom)
    await app_module._refresh_buses(app_module.app, client=None)

    detail = cache["buses"]["error"]["detail"]
    assert cache["buses"]["error"]["status"] == 502
    assert "SECRETVALUE123" not in detail
    assert "https://" not in detail and "obanyc.com" not in detail

    # End to end: neither surface that serves the detail leaks it.
    for path in ("/api/buses", "/api/status"):
        res = await client.get(path)
        assert "SECRETVALUE123" not in res.text
        assert "obanyc.com" not in res.text


async def test_subway_refresh_error_never_records_url(client, cache, monkeypatch):
    async def boom(stops, client_arg):
        raise RuntimeError(
            "All subway feeds failed: ACE: timeout at https://api-endpoint.mta.info/x"
        )

    monkeypatch.setattr(app_module, "fetch_subway_trains", boom)
    hold(
        app_module.app.state,
        subway_stops={"101N": {}},
    )
    await app_module._refresh_subways(app_module.app, client=None)

    detail = cache["subways"]["error"]["detail"]
    assert "https://" not in detail and "mta.info" not in detail
    assert "All subway feeds failed" in detail  # the useful part survives


async def test_subway_refresh_records_partial_feed_health(client, cache, monkeypatch):
    # A poll where some feed groups failed still returns data; the entry error
    # stays clear, but the partial outage must be recorded for /api/status.
    async def partial(stops, client_arg):
        return TRAINS, {}, 996.0, ["BDFM"], {"ACE": TRAINS}, {"ACE": {}}, {"ACE": 996.0}

    monkeypatch.setattr(app_module, "fetch_subway_trains", partial)
    hold(
        app_module.app.state,
        subway_stops={"101N": {}},
    )
    await app_module._refresh_subways(app_module.app, client=None)

    assert cache["subways"]["error"] is None
    assert cache["subways"]["data"] == TRAINS
    total = len(feeds.SUBWAY_FEED_URLS)
    assert app_module.app.state.subway_feed_health == {
        "total": total,
        "ok": total - 1,
        "failed": ["BDFM"],
    }


async def test_subway_refresh_records_full_feed_health(client, cache, monkeypatch):
    async def full(stops, client_arg):
        return TRAINS, {}, 996.0, [], {"ACE": TRAINS}, {"ACE": {}}, {"ACE": 996.0}

    monkeypatch.setattr(app_module, "fetch_subway_trains", full)
    hold(
        app_module.app.state,
        subway_stops={"101N": {}},
    )
    await app_module._refresh_subways(app_module.app, client=None)

    total = len(feeds.SUBWAY_FEED_URLS)
    assert app_module.app.state.subway_feed_health == {
        "total": total,
        "ok": total,
        "failed": [],
    }


async def test_subway_refresh_total_failure_marks_all_feeds_failed(client, cache, monkeypatch):
    async def boom(stops, client_arg):
        raise RuntimeError("All subway feeds failed: every group timed out")

    monkeypatch.setattr(app_module, "fetch_subway_trains", boom)
    hold(
        app_module.app.state,
        subway_stops={"101N": {}},
    )
    await app_module._refresh_subways(app_module.app, client=None)

    total = len(feeds.SUBWAY_FEED_URLS)
    health = app_module.app.state.subway_feed_health
    assert health["total"] == total and health["ok"] == 0
    assert len(health["failed"]) == total
    assert cache["subways"]["error"]["status"] == 502


# ---------------- /api/subway-stops and /api/subway-arrivals ----------------


@pytest.fixture
def subway_state(cache):
    """Prime the station list and arrivals index without running the lifespan.
    The static group is marked ready (the warmup task would have set it)."""
    hold(
        app_module.app.state,
        subway_static_status="ready",
        subway_stations={
            "A01": {"name": "Alpha", "lat": 40.7, "lon": -74.0},
        },
        subway_station_routes={"A01": ["1", "2"]},  # H5
        subway_station_complexes={"A01": "A01"},  # a complex of one
    )
    app_module.app.state.subway_arrivals = {
        "A01": {"Northbound": [{"route_id": "1", "trip_id": "t1", "arrival": 1000.0}]}
    }
    return cache


async def assert_the_hour_is_the_stamped_urls(client, path: str, bare) -> None:
    """RELEASE 2, STEP 4c ("Open at the build" item 78): the bare URL is revalidated, by a
    validator beside the stamps of what it was built from, and only the URL that names those
    keeps the hour the bare one used to, for the same bytes."""
    assert bare.headers["cache-control"] == "no-cache"
    named = bare.headers["x-static-generations"].split(", ")
    g = "-".join(pair.split("=")[1] for pair in named)
    assert bare.headers["etag"].startswith(f'"{g}.')
    stamped = await client.get(f"{path}?g={g}")
    assert stamped.headers["cache-control"] == "public, max-age=3600"
    assert stamped.content == bare.content


async def test_subway_stops_lists_stations(client, subway_state):
    res = await client.get("/api/subway-stops")
    assert res.status_code == 200
    # routes serving the station ride along (H5), and so does its complex.
    assert res.json() == [
        {
            "id": "A01",
            "name": "Alpha",
            "lat": 40.7,
            "lon": -74.0,
            "routes": ["1", "2"],
            "complex_id": "A01",
        }
    ]
    await assert_the_hour_is_the_stamped_urls(client, "/api/subway-stops", res)


async def test_subway_stops_routes_default_empty_when_index_absent(client, subway_state):
    # A ready static group whose routes-per-station index failed to build still
    # serves markers; the routes field just comes back empty, never missing.
    hold(
        app_module.app.state,
        subway_station_routes={},
    )
    res = await client.get("/api/subway-stops")
    assert res.json() == [
        {"id": "A01", "name": "Alpha", "lat": 40.7, "lon": -74.0, "routes": [], "complex_id": "A01"}
    ]


async def test_subway_stops_complex_id_is_none_when_no_index_is_loaded(client, subway_state):
    """None, not the stop's own id, when no complex index is loaded: "a complex of one"
    is a claim about the network, and before the warmup has read transfers.txt nothing
    has made it. The frontend keeps the two apart as well (a complex of one takes the
    complex rule, a missing complex_id takes F9's per-stop answer), which is why the wire
    must, and an operator reading the payload can tell which it is."""
    hold(
        app_module.app.state,
        subway_station_complexes={},
    )
    res = await client.get("/api/subway-stops")
    assert [row["complex_id"] for row in res.json()] == [None]


async def test_subway_stops_serves_every_stop_of_a_complex_under_one_id(client, subway_state):
    """Times Square's shape at the endpoint: five stops, one complex id on each, which is
    what lets the frontend union their trunks. The station order is the stations dict's,
    untouched by the join."""
    ids = ["127", "725", "902", "A27", "R16"]
    hold(
        app_module.app.state,
        subway_stations={
            sid: {"name": "Times Sq-42 St", "lat": 40.755, "lon": -73.987} for sid in ids
        },
        subway_station_complexes={sid: "127" for sid in ids},
    )
    res = await client.get("/api/subway-stops")
    assert [(row["id"], row["complex_id"]) for row in res.json()] == [(sid, "127") for sid in ids]


async def test_subway_arrivals_warming_up_503(client, subway_state):
    # No successful subway poll yet (the cache fixture leaves data=None).
    res = await client.get("/api/subway-arrivals/A01")
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_subway_arrivals_known_station(client, subway_state, cache):
    cache["subways"].update(data=[], fetched_at=1234.0, error=None)  # a poll succeeded
    res = await client.get("/api/subway-arrivals/A01")
    assert res.status_code == 200
    body = res.json()
    assert body["station_id"] == "A01"
    assert body["station_name"] == "Alpha"
    assert body["fetched_at"] == 1234.0
    assert body["directions"]["Northbound"][0] == {
        "route_id": "1",
        "trip_id": "t1",
        "arrival": 1000.0,
        **_PAIR,
    }
    assert body["directions"]["Southbound"] == []  # both keys always present


async def test_subway_arrivals_known_station_without_upcoming_trains(client, subway_state, cache):
    cache["subways"].update(data=[], fetched_at=1.0, error=None)
    app_module.app.state.subway_arrivals = {}  # valid station, nothing upcoming
    res = await client.get("/api/subway-arrivals/A01")
    assert res.status_code == 200
    assert res.json()["directions"] == {"Northbound": [], "Southbound": []}


async def test_subway_arrivals_unknown_station_404(client, subway_state, cache):
    cache["subways"].update(data=[], fetched_at=1.0, error=None)
    res = await client.get("/api/subway-arrivals/ZZ9")
    assert res.status_code == 404


async def test_subway_arrivals_rejects_malformed_station_id(client, subway_state, cache):
    cache["subways"].update(data=[], fetched_at=1.0, error=None)
    res = await client.get("/api/subway-arrivals/..%2Fevil")
    assert res.status_code == 404


# ---------------- /api/railroad-stops and /api/railroad-arrivals ----------------


@pytest.fixture
def railroad_state(cache):
    """Prime the per-system station lists and arrivals index without the lifespan.
    The static group is marked ready (the warmup task would have set it)."""
    hold(
        app_module.app.state,
        railroad_static_status="ready",
        railroad_stops={
            "LIRR": {"12": {"name": "Jamaica", "lat": 40.7, "lon": -73.8}},
            "MNR": {"1": {"name": "Grand Central", "lat": 40.75, "lon": -73.97}},
        },
        # Routes-per-station index per system (H5), scoped so LIRR/MNR ids never mix.
        railroad_station_routes={
            "LIRR": {"12": ["5", "8"]},
            "MNR": {"1": ["1"]},
        },
    )
    app_module.app.state.railroad_arrivals = {
        "LIRR": {
            "12": {
                "Outbound": [
                    {"route_id": "5", "trip_id": "t1", "arrival": 1000.0, "train_num": "704"}
                ]
            }
        },
        "MNR": {
            "1": {
                "Trains": [
                    {"route_id": "1", "trip_id": "m1", "arrival": 1000.0, "train_num": "8765"}
                ]
            }
        },
    }
    return cache


async def test_railroad_stops_lists_stations_per_system(client, railroad_state):
    res = await client.get("/api/railroad-stops")
    assert res.status_code == 200
    assert res.json() == [
        {
            "system": "LIRR",
            "id": "12",
            "name": "Jamaica",
            "lat": 40.7,
            "lon": -73.8,
            "routes": ["5", "8"],
        },
        {
            "system": "MNR",
            "id": "1",
            "name": "Grand Central",
            "lat": 40.75,
            "lon": -73.97,
            "routes": ["1"],
        },
    ]
    await assert_the_hour_is_the_stamped_urls(client, "/api/railroad-stops", res)


async def test_railroad_stops_skips_systems_without_static(client, cache):
    # A system whose static failed to load (None) contributes nothing; no crash.
    hold(
        app_module.app.state,
        railroad_static_status="ready",
        railroad_stops={
            "LIRR": {"12": {"name": "Jamaica", "lat": 40.7, "lon": -73.8}},
            "MNR": None,
        },
    )
    res = await client.get("/api/railroad-stops")
    assert res.status_code == 200
    assert [s["system"] for s in res.json()] == ["LIRR"]


async def test_railroad_arrivals_warming_up_503(client, railroad_state):
    # No successful railroad poll yet (the cache fixture leaves data=None).
    res = await client.get("/api/railroad-arrivals/LIRR/12")
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_railroad_arrivals_unknown_system_404(client, railroad_state, cache):
    cache["railroads"].update(data=[], fetched_at=1.0, error=None)
    res = await client.get("/api/railroad-arrivals/NJT/1")
    assert res.status_code == 404


async def test_railroad_arrivals_unknown_stop_404(client, railroad_state, cache):
    cache["railroads"].update(data=[], fetched_at=1.0, error=None)
    res = await client.get("/api/railroad-arrivals/LIRR/999")  # valid format, not a station
    assert res.status_code == 404


async def test_railroad_arrivals_rejects_malformed_stop_id(client, railroad_state, cache):
    cache["railroads"].update(data=[], fetched_at=1.0, error=None)
    res = await client.get("/api/railroad-arrivals/LIRR/abc")  # non-numeric, fails the regex
    assert res.status_code == 404


async def test_railroad_arrivals_lirr_known_station(client, railroad_state, cache):
    cache["railroads"].update(data=[], fetched_at=1234.0, error=None)  # a poll succeeded
    res = await client.get("/api/railroad-arrivals/LIRR/12")
    assert res.status_code == 200
    body = res.json()
    assert body["system"] == "LIRR"
    assert body["stop_id"] == "12"
    assert body["stop_name"] == "Jamaica"
    assert body["fetched_at"] == 1234.0
    assert body["directions"] == {
        "Outbound": [
            {"route_id": "5", "trip_id": "t1", "arrival": 1000.0, "train_num": "704", **_PAIR}
        ]
    }


async def test_railroad_arrivals_mnr_single_trains_bucket(client, railroad_state, cache):
    cache["railroads"].update(data=[], fetched_at=1234.0, error=None)
    res = await client.get("/api/railroad-arrivals/MNR/1")
    assert res.status_code == 200
    body = res.json()
    assert body["system"] == "MNR" and body["stop_name"] == "Grand Central"
    # MNR uses only the "Trains" bucket; no empty Outbound/Inbound emitted.
    assert set(body["directions"]) == {"Trains"}
    assert body["directions"]["Trains"][0]["train_num"] == "8765"


async def test_railroad_arrivals_empty_when_nothing_upcoming(client, railroad_state, cache):
    cache["railroads"].update(data=[], fetched_at=1.0, error=None)
    # Valid station, nothing upcoming.
    app_module.app.state.railroad_arrivals = {"LIRR": {}, "MNR": {}}
    res = await client.get("/api/railroad-arrivals/LIRR/12")
    assert res.status_code == 200
    assert res.json()["directions"] == {}  # no buckets fabricated for symmetry


# ---------------- /healthz readiness probe ----------------


# THE ARRIVALS INDEXES EVERY /healthz TEST STARTS FROM, which is always empty. The
# observations-qualified rule reads all five, and the `cache` fixture resets the feed
# cache but not these, so fixtures earlier in the run (railroad_state, path_rt_state,
# the C2 refreshes) leave rows behind, some of them without the contract pair, which
# the rule counts as qualified. Reset HERE rather than in `cache`, because a test that
# lists its own seeding fixture ahead of `client` sets that fixture up first and a
# reset in `cache` would then wipe what it seeded; healthz_env is requested only by
# probe tests, and none of them seeds an index through another fixture. monkeypatch
# restores the previous values afterwards, so no other test sees a difference.
_ARRIVALS_INDEXES = (
    "subway_arrivals_by_system",
    "railroad_arrivals",
    "path_arrivals",
    "ferry_arrivals",
    "njt_arrivals",
)


@pytest.fixture
def healthz_env(cache, monkeypatch):
    # Bus index "ready" by default so it doesn't add a degraded reason; tests
    # that care about the index override it.
    monkeypatch.setattr(bus_static, "_status", "ready")
    for index in _ARRIVALS_INDEXES:
        monkeypatch.setattr(app_module.app.state, index, {}, raising=False)
    # /healthz reads the subway's served lines (subway-lines-degraded), and tests here
    # assign the group's status directly, so both are put back after each test (the lines
    # with every generation, by _no_njt_generation).
    monkeypatch.setattr(app_module.app.state, "subway_static_status", "loading", raising=False)
    static_shared.reset_archive_status()
    yield cache
    static_shared.reset_archive_status()


# What a subway world that polls holds beside its stops, so /healthz has nothing to say of
# its lines: a group holding stops is `ready` (Release 2, Step 4a), where these worlds used to
# set the stops and leave the group's status `loading`.
A_DRAWN_LINE = [{"route": "1", "polylines": [[[40.7, -74.0], [40.71, -74.01]]]}]


def _fresh(entry, age=5.0):
    # Polled just now; content was `age` seconds old at that poll.
    now = time.time()
    entry.update(data=[1], fetched_at=now, feed_timestamp=now - age, error=None)


def _stale(entry, age=300.0):
    # Recent poll, but upstream content `age` seconds old (upstream staleness).
    now = time.time()
    entry.update(data=[1], fetched_at=now, feed_timestamp=now - age, error=None)


async def test_healthz_warming_is_degraded(client, healthz_env):
    # No feed filled yet (cold start, before first poll).
    res = await client.get("/healthz")
    assert res.status_code == 503
    assert res.json()["status"] == "fail"
    assert any("fresh" in r for r in res.json()["reasons"])


async def test_healthz_passes_with_one_fresh_feed(client, healthz_env):
    _fresh(healthz_env["buses"])
    res = await client.get("/healthz")
    assert res.status_code == 200
    assert res.json() == {"status": "pass", "degraded": []}


async def test_healthz_lenient_one_fresh_other_stale(client, healthz_env):
    _fresh(healthz_env["buses"])  # fresh
    _stale(healthz_env["subways"])  # 300s stale
    res = await client.get("/healthz")
    assert res.status_code == 200  # >= 1 fresh feed -> healthy
    # LENIENT IS NOT SILENT (F1). The status code is still 200 on purpose, because
    # the code answers "may this build go live" and nothing else: Railway reads this
    # probe only while a deployment is being promoted and never restarts a live
    # container on it (models.HEALTH_GATING_CODES carries the citation). A lagging
    # upstream is not a reason to refuse a build. The stale feed is still a fact
    # something has to be able to watch, and before F1 this response carried no
    # trace of it at all.
    assert res.json()["degraded"] == [models.HEALTH_FEED_CONTENT_STALE]


async def test_healthz_degraded_when_all_feeds_stale(client, healthz_env):
    _stale(healthz_env["buses"])
    _stale(healthz_env["subways"])
    res = await client.get("/healthz")
    assert res.status_code == 503
    assert any("fresh" in r for r in res.json()["reasons"])


async def test_healthz_degraded_when_bus_index_failed(client, healthz_env, monkeypatch):
    _fresh(healthz_env["buses"])  # feed is fresh...
    monkeypatch.setattr(bus_static, "_status", "failed")  # ...but the index failed
    res = await client.get("/healthz")
    assert res.status_code == 503
    assert any("index" in r for r in res.json()["reasons"])


async def test_healthz_building_index_stays_healthy(client, healthz_env, monkeypatch):
    _fresh(healthz_env["buses"])
    monkeypatch.setattr(bus_static, "_status", "building")  # cold-start build in progress
    res = await client.get("/healthz")
    assert res.status_code == 200  # building != failed -> no flap during warmup


async def test_healthz_degraded_at_exactly_the_threshold(client, healthz_env):
    # age == FEED_STALE_AFTER_S is stale on both sides (< boundary, matching the
    # frontend's >= warn), so a feed exactly at the threshold is not fresh.
    _stale(healthz_env["buses"], age=float(app_module.FEED_STALE_AFTER_S))
    _stale(healthz_env["subways"], age=float(app_module.FEED_STALE_AFTER_S))
    res = await client.get("/healthz")
    assert res.status_code == 503


async def test_healthz_fresh_with_unknown_feed_timestamp(client, healthz_env):
    # A feed can have data but no feed_timestamp (the feed omitted its header
    # time); unknown upstream age is tolerated as long as the poll is current.
    healthz_env["buses"].update(data=[1], fetched_at=time.time(), feed_timestamp=None, error=None)
    res = await client.get("/healthz")
    assert res.status_code == 200
    assert res.json() == {"status": "pass", "degraded": []}


async def test_healthz_degraded_when_poll_loop_stalled(client, healthz_env):
    # Upstream content was fresh at the last poll, but that poll was long ago
    # (a stuck poller serving frozen data), so the poll-age term must catch it.
    old = time.time() - 600
    healthz_env["buses"].update(data=[1], fetched_at=old, feed_timestamp=old - 5, error=None)
    res = await client.get("/healthz")
    assert res.status_code == 503


# ---- the F1 codes: classification without a change of readiness ----


async def test_healthz_gating_reasons_all_appear_as_codes(client, healthz_env, monkeypatch):
    """The three pre-F1 reasons must each carry a code, or the monitor watches a
    strictly smaller set of states than the probe already knew about."""
    _stale(healthz_env["buses"])
    _stale(healthz_env["subways"])
    monkeypatch.setattr(bus_static, "_status", "failed")
    # Assigned, not patched: healthz_env has already patched this name. From pytest 9.2.0
    # MonkeyPatch.setattr takes the old value from the target's __dict__, and app.state keeps
    # nothing there (Starlette's State holds it in _state), so both patches would record the
    # name as absent and each undo would delete it, the second raising KeyError.
    hold(
        app_module.app.state,
        subway_static_status="failed",
    )
    res = await client.get("/healthz")
    assert res.status_code == 503
    assert res.json()["degraded"] == [
        models.HEALTH_NO_FEED_FRESH,
        models.HEALTH_BUS_INDEX_FAILED,
        models.HEALTH_SUBWAY_STATIC_FAILED,
        # Every feed being stale is also, separately, stale CONTENT. Two facts
        # about one cause, and collapsing them would lose the distinction between
        # "the poller stalled" and "the upstream froze".
        models.HEALTH_FEED_CONTENT_STALE,
    ]
    assert len(res.json()["reasons"]) == 3, "the non-gating code must not reach reasons"


async def test_healthz_publishes_a_spent_njt_mint_budget_without_gating_on_it(
    client, healthz_env, monkeypatch
):
    """THE ONE DEGRADED CODE THAT IS NOT A SICKNESS. NJ Transit issues ten tokens
    per account per Eastern day (observed 2026-09-02, njt_auth.DAILY_MINT_LIMIT) and
    this deployment shares that account with the contract monitor. When the budget
    is spent the NJ Transit layer goes dark while NJ Transit itself is perfectly
    healthy, and every other signal the app publishes says what a real outage says.

    NEVER 503, and the reason is sharper than for the other non-gating codes
    because gating has a price rather than merely no benefit. A 503 refuses the
    promotion, a refused promotion is retried, and each fresh process mints on its
    first NJ Transit request, spending another of the ten that already ran out. It
    is not that a restart fails to help; the probe would consume the budget it is
    reporting."""
    _fresh(healthz_env["buses"])
    monkeypatch.setattr(njt_auth.TOKEN_CACHE, "mint_quota_refused", True)
    res = await client.get("/healthz")
    assert res.status_code == 200, "a spent budget must never refuse a deploy"
    assert res.json()["status"] == "pass"
    assert models.HEALTH_NJT_MINT_QUOTA in res.json()["degraded"]
    assert "reasons" not in res.json(), "the non-gating code must not reach reasons"


async def test_status_names_a_running_njt_mint_cooldown_and_its_seconds(client, monkeypatch):
    """WHAT AN OPERATOR READS DURING A COOLDOWN (Audit 5, F05).

    A cooldown is a state the app can sit in for half an hour with no request going
    out at all, and before this block the only signal was the last poll's error,
    which says "NJ Transit is failing" about a window in which nothing was asked of
    NJ Transit. Worse, during a cold start the feed poller is gated off behind a
    static group that is still loading, so a cooldown holding the warmup back had
    no surface whatsoever.

    NO HEALTHZ CODE, DELIBERATELY, and the quota case is why the distinction holds:
    `njt-mint-quota` already says the budget is spent, which is a fact about the
    whole Eastern day that a fresh process inherits. A backoff cooldown is neither
    a sickness nor something a restart fixes; publishing it as degraded would put a
    monitor on a five-minute NJ Transit blip.
    """
    cache = njt_auth.TokenCache()
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", cache)

    res = await client.get("/api/status")
    assert res.json()["njt_mint_cooldown"] is None, "null while a mint may be attempted"

    async def failing_mint():
        raise njt_auth.NjtMintQuotaError(njt_auth.MINT_QUOTA_MESSAGE)

    with pytest.raises(njt_auth.NjtMintQuotaError):
        await cache.get(failing_mint)

    block = (await client.get("/api/status")).json()["njt_mint_cooldown"]
    assert block is not None, "and populated the moment one is held off"
    assert block["seconds_remaining"] > 0
    assert "cooldown" in block["detail"], block["detail"]
    assert njt_auth.MINT_QUOTA_MESSAGE in block["detail"], (
        "the surface still says a spent budget is a budget, not a credential problem"
    )
    assert f"{int(block['seconds_remaining'])}s" in block["detail"] or (
        f"{int(block['seconds_remaining']) + 1}s" in block["detail"]
    ), block["detail"]
    # The healthz classification is untouched by the cooldown itself: the quota flag
    # this refusal also set is what publishes a code, and there is no code for backoff.
    assert models.HEALTH_NJT_MINT_QUOTA in (await client.get("/healthz")).json()["degraded"]


async def test_status_publishes_the_njt_mint_allowance_and_healthz_carries_its_hold(
    client, healthz_env, monkeypatch
):
    """THE ALLOWANCE ON THE OPERATOR'S SURFACES (Audit 6, A01).

    /api/status carries the block always: the Eastern day the count belongs to, the
    getToken POSTs sent on it, the limit, and whether the hold is running. /healthz
    carries njt-mint-allowance for exactly as long as the hold runs, and answers 200
    while it does, for the reason njt-mint-quota never gates: a refused promotion is
    retried and every fresh process mints, so a probe that refused the build would
    spend the budget the code is there to protect."""
    _fresh(healthz_env["buses"])
    cache = njt_auth.TokenCache(daily_allowance=1)
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", cache)

    block = (await client.get("/api/status")).json()["njt_mint_allowance"]
    assert block == {"day": None, "spent": 0, "limit": 1, "spent_out": False}
    assert (await client.get("/healthz")).json() == {"status": "pass", "degraded": []}

    async def mint():
        return "only"

    await cache.get(mint)
    cache.invalidate(None)
    with pytest.raises(njt_auth.NjtMintAllowanceError):
        await cache.get(mint)

    status = (await client.get("/api/status")).json()
    block = status["njt_mint_allowance"]
    assert (block["spent"], block["limit"], block["spent_out"]) == (1, 1, True)
    assert block["day"] is not None and len(block["day"]) == len("2026-10-13")
    assert njt_auth.MINT_ALLOWANCE_MESSAGE in status["njt_mint_cooldown"]["detail"]
    res = await client.get("/healthz")
    assert res.status_code == 200, "a spent allowance must never refuse a deploy"
    assert res.json()["status"] == "pass"
    assert res.json()["degraded"] == [models.HEALTH_NJT_MINT_ALLOWANCE]
    assert "reasons" not in res.json()
    assert models.HEALTH_NJT_MINT_ALLOWANCE not in models.HEALTH_GATING_CODES


async def test_healthz_carries_subway_lines_degraded_while_no_served_line_draws(
    client, healthz_env
):
    """THE TWO-MODE RULE'S SIGNAL (claude/a02-publication-validation). A cold start
    promotes a publication whose shapes.txt draws nothing, so the subway group is ready
    with every station and no line, and nothing a watcher reads said so:
    subway-static-failed cannot fire, since nothing failed. /healthz carries
    subway-lines-degraded while the group is ready and no route line it serves has two
    points, and answers 200 while it does (the fault is upstream's,
    models.HEALTH_SUBWAY_LINES_DEGRADED). Read off what is served, so a degraded member
    recorded under lines that draw raises nothing, and lines lost with nothing recorded
    do; a group still loading raises nothing either."""
    state = app_module.app.state
    _fresh(healthz_env["buses"])
    assert (await client.get("/healthz")).json() == {"status": "pass", "degraded": []}

    hold(
        state,
        subway_static_status="ready",
    )
    res = await client.get("/healthz")
    assert res.status_code == 200, "upstream's broken geometry must never refuse a deploy"
    assert res.json() == {"status": "pass", "degraded": [models.HEALTH_SUBWAY_LINES_DEGRADED]}
    assert models.HEALTH_SUBWAY_LINES_DEGRADED not in models.HEALTH_GATING_CODES

    hold(
        state,
        subway_routes=[{"route": "1", "polylines": [[[40.7, -74.0]]]}],
    )
    assert (await client.get("/healthz")).json()["degraded"] == [
        models.HEALTH_SUBWAY_LINES_DEGRADED
    ], "a one-point polyline draws nothing"

    static_shared._record("subway", promoted=True, degraded={"shapes.txt": "an EMFILE"})
    hold(
        state,
        subway_routes=[{"route": "1", "polylines": [[[40.7, -74.0], [40.71, -74.01]]]}],
    )
    assert (await client.get("/healthz")).json() == {"status": "pass", "degraded": []}


async def test_healthz_is_quiet_about_njt_when_no_mint_has_been_refused(client, healthz_env):
    """The other side, and it is what makes the test above mean anything: the code
    is absent by default, including on a deployment with no NJ Transit credentials
    at all, which never mints and so can never be refused."""
    _fresh(healthz_env["buses"])
    assert njt_auth.TOKEN_CACHE.mint_quota_refused is False
    res = await client.get("/healthz")
    assert res.json() == {"status": "pass", "degraded": []}


@pytest.mark.parametrize(
    ("total", "ok", "expected"),
    [
        (8, 8, False),  # all healthy
        (8, 5, False),  # 3 of 8 down, below a majority
        (8, 4, False),  # exactly half down is NOT a majority, the > is strict
        (8, 3, True),  # 5 of 8 down
        (8, 0, True),  # everything down
        (0, 0, False),  # nothing polled yet; not an outage
    ],
)
async def test_healthz_subway_groups_down_is_a_strict_majority(
    client, healthz_env, monkeypatch, total, ok, expected
):
    _fresh(healthz_env["buses"])
    monkeypatch.setattr(
        app_module.app.state,
        "subway_feed_health",
        {"total": total, "ok": ok, "failed": [f"G{i}" for i in range(total - ok)]},
        raising=False,
    )
    res = await client.get("/healthz")
    # Never gating, whichever side of the boundary: the subway being mostly dark is
    # upstream's problem, and the status code decides whether this build may be
    # promoted rather than whether a running container should be restarted (which
    # this probe never causes; see models.HEALTH_GATING_CODES).
    assert res.status_code == 200
    assert (models.HEALTH_SUBWAY_GROUPS_DOWN in res.json()["degraded"]) is expected


@pytest.mark.parametrize(
    "health",
    [None, {}, {"total": 8}, {"total": None, "ok": 0}, {"total": "8", "ok": 0}, {"total": True}],
)
async def test_healthz_unreadable_subway_health_is_not_an_outage(
    client, healthz_env, monkeypatch, health
):
    """ "I cannot read this" and "most of the subway is down" are different answers,
    and only one of them should wake somebody up. app.state is None before the
    first poll and could be half-built during one."""
    _fresh(healthz_env["buses"])
    monkeypatch.setattr(app_module.app.state, "subway_feed_health", health, raising=False)
    res = await client.get("/healthz")
    assert res.status_code == 200
    assert models.HEALTH_SUBWAY_GROUPS_DOWN not in res.json()["degraded"]


# ---- contract 6.2: what riders are served, as a code of its own ----


def _arrival(now, *, age=5.0, provenance="reported", route="A", trip="a-1", ahead=300.0):
    """One served subway arrival row carrying the contract pair, `age` seconds old and
    due `ahead` seconds after `now`."""
    return {
        "route_id": route,
        "trip_id": trip,
        "arrival": now + ahead,
        "observed_at": now - age,
        "provenance": provenance,
    }


def _decoding_subways(clock, groups, failed, *, ahead=300.0):
    """A stand-in for main.fetch_subway_trains in its real seven-part shape.

    Every group in `groups` decodes one train and one Times Sq arrival, four seconds old
    and due `ahead` seconds out, stamped off `clock` when the poll runs; `failed` is
    reported failed, as the real fetch reports a group whose fetch or decode raised.
    """

    async def fetch(stops_arg, client_arg):
        now = clock["now"]
        trains = {group: [_train(group, f"{group}-1")] for group in groups}
        arrivals = {
            group: {
                "127": {
                    "Northbound": [
                        _arrival(now, age=4.0, route=group[0], trip=f"{group}-1", ahead=ahead)
                    ]
                }
            }
            for group in groups
        }
        flat = [train for group_trains in trains.values() for train in group_trains]
        headers = dict.fromkeys(groups, now - 4.0)
        combined = feeds.combine_group_arrivals(arrivals)
        return flat, combined, now - 4.0, failed, trains, arrivals, headers

    return fetch


async def test_healthz_publishes_qualified_observations_without_gating_on_them(client, healthz_env):
    """NEVER 503. A group whose carried-forward rows are all past the operator band is a
    fact about an upstream, and the status code decides only whether this build may be
    promoted (models.HEALTH_GATING_CODES), so the code reaches `degraded` on a 200 and
    never `reasons`. The bus feed is fresh so no-feed-fresh cannot fire and blur the
    answer. Moving the code into HEALTH_GATING_CODES fails this test, which is its job."""
    _fresh(healthz_env["buses"])
    now = time.time()
    past_the_band = status_routes.OPERATOR_STALE_AFTER_S + 60.0
    app_module.app.state.subway_arrivals_by_system = {
        "ACE": {"A27": {"Northbound": [_arrival(now, age=past_the_band, provenance="retained")]}}
    }
    res = await client.get("/healthz")
    assert res.status_code == 200, "rows past the operator band must never refuse a deploy"
    assert res.json()["status"] == "pass"
    assert res.json()["degraded"] == [models.HEALTH_OBSERVATIONS_QUALIFIED]
    assert "reasons" not in res.json(), "the non-gating code must not reach reasons"


async def test_healthz_tells_the_operator_at_the_band_never_at_the_riders_threshold(
    client, healthz_env
):
    """TWO AUDIENCES, through the probe. ACE's riders are shown rows 91 s old, each
    reading "as of 91s ago" on their boards, and the operator is told nothing; at 601 s
    the operator is told. models.HEALTH_OBSERVATIONS_QUALIFIED says why the two
    thresholds differ. The bus feed is fresh, so no other code can answer instead."""
    _fresh(healthz_env["buses"])
    now = time.time()
    for age, degraded in ((91.0, []), (601.0, [models.HEALTH_OBSERVATIONS_QUALIFIED])):
        rows = [_arrival(now, age=age), _arrival(now, age=age, trip="a-2")]
        app_module.app.state.subway_arrivals_by_system = {"ACE": {"A27": {"Northbound": rows}}}
        res = await client.get("/healthz")
        assert res.status_code == 200, (age, res.json())
        assert res.json()["degraded"] == degraded, (age, res.json())


async def test_healthz_qualified_observations_are_not_stale_content(
    client, healthz_env, monkeypatch
):
    """INDEPENDENCE, ONE WAY: the new code without feed-content-stale, through the real
    refresh path, and the operator band from below on the way.

    ACE decodes once and then fails, so the production merge carries its rows forward
    stamped `retained` while NQRW keeps decoding. Seconds in, ACE's riders are told
    "showing last known" and the operator nothing. Kept failing, its carried rows pass
    the band while still inside the cap. The endpoint's content header is a min() over
    the groups that DECODED, so it stays four seconds old and feed-content-stale has
    nothing to say, and one group of eight is far below subway-groups-down's majority.
    The only statement about ACE's riders is the new code, which is the case for it
    being a code of its own."""
    clock = {"now": 1_000_000.0}
    monkeypatch.setattr(app_module.time, "time", lambda: clock["now"])
    hold(
        app_module.app.state,
        subway_stops={"127N": {"name": "Times Sq", "lat": 40.75, "lon": -73.98}},
        subway_routes=A_DRAWN_LINE,
    )

    # Every row is due long after the walk, so none expires inside it.
    ahead = 3_600.0
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _decoding_subways(clock, ["ACE", "NQRW"], [], ahead=ahead),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    # Non-vacuity: the rows this fetch builds are current on their own, so whatever
    # fires below is the retention and not the fixture.
    assert (await client.get("/healthz")).json()["degraded"] == []

    clock["now"] += 20.0
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _decoding_subways(clock, ["NQRW"], ["ACE"], ahead=ahead),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    retained_at = clock["now"]
    assert healthz_env["subways"]["systems"]["ACE"]["retained_since"] == retained_at
    assert clock["now"] - healthz_env["subways"]["feed_timestamp"] == 4.0
    # ACE's riders read "showing last known" now; its carried rows are 24 s old, and
    # that is no operator's business.
    assert (await client.get("/healthz")).json()["degraded"] == []

    # Still failing 590 s later, inside the cap, so the rows are still carried, and now
    # 614 s old: past the band. NQRW keeps decoding, so the header stays four seconds old.
    clock["now"] = retained_at + 590.0
    await app_module._refresh_subways(app_module.app, client=None)
    assert healthz_env["subways"]["systems"]["ACE"]["retained_since"] == retained_at
    assert app_module.app.state.subway_arrivals_by_system.get("ACE")
    assert clock["now"] - healthz_env["subways"]["feed_timestamp"] == 4.0

    res = await client.get("/healthz")
    assert res.status_code == 200 and res.json()["status"] == "pass"
    assert res.json()["degraded"] == [models.HEALTH_OBSERVATIONS_QUALIFIED]


async def test_healthz_names_a_dropped_group_on_every_poll_of_its_outage(
    client, healthz_env, monkeypatch
):
    """THE DROPPED RUNG HOLDS FOR THE WHOLE OUTAGE, through the real refresher.

    ACE fails on every poll for 45 minutes at a 22 s cadence while NQRW decodes, the
    world the review measured. For the first FEED_RETENTION_MAX_S the merge carries
    ACE's rows forward stamped `retained`, and those rows reach the operator once they
    are past the band, not before. The poll that passes the cap drops them. On the next
    one pollers._merge_feed_systems carries no clock forward for ACE (it carries only a
    SET retained_since), so the merge opens a new window with nothing left to carry. The
    first version of _was_dropped read that window as quiet and published the code on 3
    of the 94 polls after the first cap poll. Here the code must be off on both healthy
    polls and on every outage poll whose carried rows are still inside the band, then on
    from the first poll past it to the end of the outage, through the cap and every
    reopened window; the retained, dropped and reopened states are each seen to occur,
    so no phase of the walk is assumed.

    ACE's rows are due long after the outage ends, so none expires inside a window:
    feeds.drop_expired_arrivals would otherwise empty the group's entry early, which is
    a different state and not this test's.
    """
    cap = float(status_routes.FEED_RETENTION_MAX_S)
    # ONE VALUE: the rule ages the outage against the very cap the merge enforces.
    assert cap == pollers.FEED_RETENTION_MAX_S
    poll_s = 22.0
    outage_s = 45 * 60.0
    # Every poll whose clock falls inside the 45 minutes, the first at the failure itself.
    outage_polls = int(outage_s // poll_s) + 1
    clock = {"now": 3_000_000.0}
    monkeypatch.setattr(app_module.time, "time", lambda: clock["now"])
    hold(
        app_module.app.state,
        subway_stops={"127N": {"name": "Times Sq", "lat": 40.75, "lon": -73.98}},
        subway_routes=A_DRAWN_LINE,
    )

    async def poll(groups, failed):
        fetch = _decoding_subways(clock, groups, failed, ahead=outage_s + 3_600.0)
        monkeypatch.setattr(app_module, "fetch_subway_trains", fetch)
        await pollers._refresh_subways(app_module.app, client=None)
        res = await client.get("/healthz")
        assert res.status_code == 200 and res.json()["status"] == "pass", res.json()
        clock["now"] += poll_s
        return res.json()["degraded"]

    for _ in range(2):
        assert await poll(["ACE", "NQRW"], []) == [], "the code must be quiet before the failure"

    walk = []
    for _ in range(outage_polls):
        degraded = await poll(["NQRW"], ["ACE"])
        carried = app_module.app.state.subway_arrivals_by_system.get("ACE")
        retention_clock = healthz_env["subways"]["systems"]["ACE"]["retained_since"]
        if carried:
            state = "retained"
        elif retention_clock is None:
            state = "dropped"
        else:
            state = "reopened"
        walk.append((state, degraded))

    states = [state for state, _ in walk]
    first_cap = states.index("dropped")
    # The walk re-derived from the two constants and the merge's own `>=`: under the
    # default 600 s cap, 28 retained polls, the cap on the 29th, and 94 polls after it.
    assert first_cap == next(k for k in range(outage_polls) if k * poll_s >= cap)
    assert set(states[:first_cap]) == {"retained"}
    assert len(states) - first_cap - 1 >= 3, "the outage must run three polls past the cap"
    # THE STATE THE FIRST VERSION READ AS QUIET does occur: failing, emptied, and a
    # retention clock set on the block again.
    assert "reopened" in states[first_cap + 1 :]
    # THE OPERATOR BAND, from below. ACE's carried rows were observed 4 s before its last
    # decode, the healthy poll just before the outage, so on outage poll k they are
    # 4 + poll_s * (k + 1) s old. The code waits for them to pass the band, which they do
    # one poll before the cap would take them.
    band = status_routes.OPERATOR_STALE_AFTER_S
    first_past = next(k for k in range(outage_polls) if 4.0 + poll_s * (k + 1) > band)
    assert first_past < first_cap, "the carried rows must pass the band before the cap"
    expected = [
        [] if k < first_past else [models.HEALTH_OBSERVATIONS_QUALIFIED] for k in range(len(walk))
    ]
    wrong = [
        (k, states[k], degraded)
        for k, ((_, degraded), want) in enumerate(zip(walk, expected))
        if degraded != want
    ]
    assert wrong == [], (
        f"observations-qualified disagreed with the band on {len(wrong)} of {len(walk)} "
        f"outage polls (past the band from poll {first_past}, the cap on {first_cap}): "
        f"{wrong}"
    )


async def test_healthz_stale_content_is_not_qualified_observations(client, healthz_env):
    """INDEPENDENCE, THE OTHER WAY: feed-content-stale without the new code. The bus
    header lags, and buses serve no arrival row at all, so nothing a rider is shown can
    be qualified; a fresh subway feed keeps the probe ready."""
    _fresh(healthz_env["subways"])
    _stale(healthz_env["buses"])
    res = await client.get("/healthz")
    assert res.status_code == 200
    assert res.json()["degraded"] == [models.HEALTH_FEED_CONTENT_STALE]


async def test_healthz_reports_the_f03_world_as_qualified_observations(
    client, healthz_env, monkeypatch
):
    """The acceptance world, read by the probe instead of by a board, on both sides of
    the operator band.

    ACE serves the committed capture ten minutes behind the poll clock through the real
    decoder and refresh path, and the other seven serve it five seconds behind. Every
    row ACE's riders are shown is dated by its group header, so every one reads "as of
    10m ago" to a rider. At the poll the rows sit exactly on the band and the operator
    is not told; one second later they are past it and the rule names ACE alone.
    feed-content-stale fires throughout, and that does not contradict the independence
    the two tests above pin: here the lagging header and the old rows are one fact, seen
    once from the feed and once from the rider."""
    now = 5_000_000.0
    clock = {"now": now}
    monkeypatch.setattr(app_module.time, "time", lambda: clock["now"])
    stops = json.loads((_FIXTURES / "subway_1_7_s_stops.json").read_text())
    hold(app_module.app.state, subway_stops=stops, subway_routes=A_DRAWN_LINE)
    raw = (_FIXTURES / "subway_1_7_s.pb").read_bytes()
    stale_bytes = _shift_capture(raw, now, _STALE_LAG_S)
    fresh_bytes = _shift_capture(raw, now, 5.0)

    async def fetch(stops_arg, client_arg):
        trains, arrivals, headers = {}, {}, {}
        for group in feeds.SUBWAY_FEED_URLS:
            body = stale_bytes if group == "ACE" else fresh_bytes
            trains[group], arrivals[group], headers[group] = feeds._decode_feed(
                body, stops_arg, group, now
            )
        flat = [train for group_trains in trains.values() for train in group_trains]
        combined = feeds.combine_group_arrivals(arrivals)
        return flat, combined, min(headers.values()), [], trains, arrivals, headers

    monkeypatch.setattr(app_module, "fetch_subway_trains", fetch)
    await app_module._refresh_subways(app_module.app, client=None)
    # The subway endpoint is content-stale now, so something else has to be fresh or
    # no-feed-fresh would turn this into a question about readiness.
    _fresh(healthz_env["buses"])

    # AT THE POLL, ACE's rows are exactly _STALE_LAG_S old: the endpoint's lagging header
    # is feed-content-stale, and the rows sit ON the operator band, which is strict `>`.
    assert status_routes.OPERATOR_STALE_AFTER_S == _STALE_LAG_S
    res = await client.get("/healthz")
    assert res.status_code == 200 and res.json()["status"] == "pass"
    assert res.json()["degraded"] == [models.HEALTH_FEED_CONTENT_STALE]

    # ONE SECOND LATER, with no poll between: the rows are past the band.
    clock["now"] = now + 1.0
    res = await client.get("/healthz")
    assert res.status_code == 200 and res.json()["status"] == "pass"
    assert res.json()["degraded"] == [
        models.HEALTH_FEED_CONTENT_STALE,
        models.HEALTH_OBSERVATIONS_QUALIFIED,
    ]
    systems = status_routes._served_arrival_systems(app_module.app.state)
    assert status_routes._systems_serving_nothing_current(systems, clock["now"]) == ["subway:ACE"]


async def test_healthz_never_leaks_error_details(client, healthz_env):
    app_module._note_failure(healthz_env["buses"], 502, "boom at https://feed/x?key=SECRET")
    res = await client.get("/healthz")
    assert "SECRET" not in res.text and "https://" not in res.text


# ---------------- static frontend assets (no-cache for deploys) ----------------


@pytest.mark.parametrize("path", ["/", "/index.html", "/helpers.js", "/map.js", "/style.css"])
async def test_static_assets_sent_with_no_cache(client, path):
    # Unhashed assets under stable names: a deploy must be picked up immediately,
    # so they carry Cache-Control: no-cache (browser revalidates via the ETag).
    res = await client.get(path)
    assert res.status_code == 200
    assert res.headers["cache-control"] == "no-cache"
    assert res.headers.get("etag")  # the ETag that makes revalidation a cheap 304


async def test_static_revalidation_is_a_cheap_304(client):
    # no-cache means revalidate, not refetch: a matching ETag returns an empty
    # 304 that still carries the directive, so an unchanged asset costs no body.
    first = await client.get("/helpers.js")
    res = await client.get("/helpers.js", headers={"If-None-Match": first.headers["etag"]})
    assert res.status_code == 304
    assert res.headers["cache-control"] == "no-cache"
    assert res.content == b""


# ---------------- /api/railroad-routes ----------------


async def test_railroad_routes_endpoint_flattens_and_caches(client):
    hold(
        app_module.app.state,
        railroad_static_status="ready",
        railroad_routes={
            "LIRR": [
                {
                    "route": "5",
                    "name": "Montauk Branch",
                    "color": "00B2A9",
                    "text_color": "121212",
                    "polylines": [[[40.7, -74.0], [40.71, -74.01]]],
                }
            ],
            "MNR": [
                {
                    "route": "9",
                    "name": None,
                    "color": None,
                    "text_color": None,
                    "polylines": [[[41.0, -73.0], [41.1, -73.1]]],
                }
            ],
        },
    )
    res = await client.get("/api/railroad-routes")
    assert res.status_code == 200
    assert res.json() == [
        {
            "system": "LIRR",
            "route": "5",
            "name": "Montauk Branch",  # rider-facing name carried through
            "color": "00B2A9",  # the feed's own hex, verbatim, no leading "#"
            "text_color": "121212",
            "polylines": [[[40.7, -74.0], [40.71, -74.01]]],
        },
        {
            "system": "MNR",
            "route": "9",
            "name": None,  # a route with no routes.txt name is still served
            "color": None,  # and a route whose feed left the columns blank
            "text_color": None,
            "polylines": [[[41.0, -73.0], [41.1, -73.1]]],
        },
    ]
    await assert_the_hour_is_the_stamped_urls(client, "/api/railroad-routes", res)


async def test_railroad_routes_endpoint_serves_both_colours_per_system_and_route(client):
    # The two colours are served PER (system, route), which is the key this endpoint
    # exists to preserve: LIRR and MNR both have a route "1" and they are different
    # lines with different colours. A flattening that dropped `system`, or one that
    # looked a colour up by route_id alone, would answer one of these twice.
    hold(
        app_module.app.state,
        railroad_static_status="ready",
        railroad_routes={
            "LIRR": [
                {
                    "route": "1",
                    "name": "Babylon Branch",
                    "color": "00985F",  # LIRR 1 is green
                    "text_color": "FFFFFF",
                    "polylines": [[[40.7, -74.0], [40.71, -74.01]]],
                },
                {
                    "route": "11",
                    "name": "Belmont Park",
                    "color": None,  # a blank column stays null, never a fallback colour
                    "text_color": "FFFFFF",
                    "polylines": [[[40.72, -74.02], [40.73, -74.03]]],
                },
            ],
            "MNR": [
                {
                    "route": "1",
                    "name": "Hudson",
                    "color": "009B3A",  # MNR 1 is a DIFFERENT green, same route id
                    "text_color": "FFFFFF",
                    "polylines": [[[41.0, -73.0], [41.1, -73.1]]],
                },
                {
                    "route": "4",
                    "name": "New Canaan",
                    "color": "EE0034",  # the shared New Haven red
                    "text_color": "FFFFFF",
                    "polylines": [[[41.2, -73.2], [41.3, -73.3]]],
                },
            ],
        },
    )
    res = await client.get("/api/railroad-routes")
    assert res.status_code == 200
    served = {(e["system"], e["route"]): (e["color"], e["text_color"]) for e in res.json()}
    assert served == {
        ("LIRR", "1"): ("00985F", "FFFFFF"),
        ("LIRR", "11"): (None, "FFFFFF"),
        ("MNR", "1"): ("009B3A", "FFFFFF"),
        ("MNR", "4"): ("EE0034", "FFFFFF"),
    }
    # The colliding route id really did keep two colours apart.
    assert served[("LIRR", "1")] != served[("MNR", "1")]


# ---------------- /api/path-stops and /api/path-routes ----------------

PATH_STOPS = {
    "26733": {"id": "26733", "name": "Newark", "lat": 40.73454, "lon": -74.16375},
    "26734": {"id": "26734", "name": "World Trade Center", "lat": 40.71271, "lon": -74.01193},
}
PATH_ROUTES = [
    {
        "id": "862",
        "name": "Newark - World Trade Center",
        "color": "d93a30",
        "text_color": "ffffff",
        "shape": [[[40.73454, -74.16375], [40.71271, -74.01193]]],
    }
]

# One load_path_static() return shape (parent station, child platform, one
# route), shared by the lifespan smoke test and the warmup state-machine tests
# so a change to the loaded table shape is edited in exactly one place.
PATH_STATIC_DATA = {
    "stops": {
        "26733": {"id": "26733", "name": "Newark", "lat": 40.7, "lon": -74.2},
        "26734": {"id": "26734", "name": "World Trade Center", "lat": 40.71, "lon": -74.01},
    },
    "child_to_parent": {"781718": "26733", "781750": "26734"},
    "trips": {"p1": {"route_id": "862", "direction_id": "0", "shape_id": "s1"}},
    "shapes": {"s1": [[40.7, -74.2], [40.71, -74.1]]},
    "routes": {
        "862": {
            "long_name": "Newark - World Trade Center",
            "short_name": None,
            "color": "d93a30",
            "text_color": "ffffff",
        }
    },
    # Child platform ids, as the real stop_times.txt lists them; the warmup
    # must resolve them to parents when it builds the station order.
    "stop_times": {"p1": ["781750", "781718"]},
}


async def test_path_stops_503_while_loading(client):
    hold(
        app_module.app.state,
        path_static_status="loading",
    )
    res = await client.get("/api/path-stops")
    assert res.status_code == 503
    assert "loading" in res.json()["detail"].lower()


async def test_path_stops_served_with_max_age_when_ready(client):
    hold(
        app_module.app.state,
        path_static_status="ready",
        path_stops=PATH_STOPS,
        # Routes-per-station index (H5): Newark serves 862 + the Harrison shuttle.
        path_station_routes={"26733": ["74320", "862"], "26734": ["862"]},
    )
    res = await client.get("/api/path-stops")
    assert res.status_code == 200
    assert res.json() == [
        {**PATH_STOPS["26733"], "routes": ["74320", "862"]},
        {**PATH_STOPS["26734"], "routes": ["862"]},
    ]
    await assert_the_hour_is_the_stamped_urls(client, "/api/path-stops", res)


async def test_path_stops_routes_default_empty_when_index_absent(client):
    hold(
        app_module.app.state,
        path_static_status="ready",
        path_stops=PATH_STOPS,
        path_station_routes={},
    )
    res = await client.get("/api/path-stops")
    assert res.json() == [{**s, "routes": []} for s in PATH_STOPS.values()]


async def test_path_stops_no_cache_empty_when_failed(client):
    # A failed (retrying) load serves [] under no-cache even if stale state is
    # present, so an empty 200 always means "ask again later", never success.
    hold(
        app_module.app.state,
        path_static_status="failed",
        path_stops=PATH_STOPS,
    )
    res = await client.get("/api/path-stops")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


async def test_path_routes_503_while_loading(client):
    hold(
        app_module.app.state,
        path_static_status="loading",
    )
    res = await client.get("/api/path-routes")
    assert res.status_code == 503
    assert "loading" in res.json()["detail"].lower()


async def test_path_routes_served_with_branding_when_ready(client):
    hold(
        app_module.app.state,
        path_static_status="ready",
        path_routes=PATH_ROUTES,
    )
    res = await client.get("/api/path-routes")
    assert res.status_code == 200
    assert res.json() == PATH_ROUTES  # id/name/color/text_color/shape verbatim
    await assert_the_hour_is_the_stamped_urls(client, "/api/path-routes", res)


async def test_path_routes_no_cache_empty_when_failed(client):
    hold(
        app_module.app.state,
        path_static_status="failed",
        path_routes=PATH_ROUTES,
    )
    res = await client.get("/api/path-routes")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


async def test_path_routes_ready_but_empty_is_no_cache(client):
    # The warmup gates "ready" on parent stops, not on built geometry, so a
    # degraded feed (stops parse, shapes do not) can reach ready with empty
    # routes. Distinct from the failed case above: here the group really is
    # ready, there is just nothing drawable this load, and the answer names the
    # publication it is of. SINCE RELEASE 2, STEP 4c every ready table is under
    # no-cache at this URL and not the empty one alone, so what keeps a browser
    # from pinning empty geometry is that the page asks past an empty answer HERE:
    # the URL that names the publication keeps its hour, an empty list included.
    hold(
        app_module.app.state,
        path_static_status="ready",
        path_routes=[],
    )
    res = await client.get("/api/path-routes")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"
    await _the_stamped_url_keeps_the_empty_list(client, "path", res)


async def _the_stamped_url_keeps_the_empty_list(client, archive, bare):
    named = bare.headers["x-static-generations"].removeprefix(f"{archive}=")
    kept = await client.get(f"/api/{archive}-routes?g={named}")
    assert kept.json() == []
    assert kept.headers["cache-control"] == "public, max-age=3600"
    assert kept.headers["etag"] == bare.headers["etag"]


# ---------------- /api/ferry-stops and /api/ferry-routes (14a) ----------------

FERRY_STOPS = {
    "18": {
        "id": "18",
        "name": "Wall St/Pier 11",
        "lat": 40.70355,
        "lon": -74.00512,
        "wheelchair": True,
    },
    "2": {
        "id": "2",
        "name": "South Williamsburg",
        "lat": 40.70951,
        "lon": -73.96769,
        "wheelchair": False,
    },
}
FERRY_ROUTES = [
    {
        "id": "ER",
        "name": "East River",
        "color": "00839C",
        "text_color": "FFFFFF",
        "shape": [[[40.70951, -73.96769], [40.70355, -74.00512]]],
    }
]

# One load_ferry_static() return shape (flat stops, one route + shape + trip),
# shared by the lifespan smoke test and the warmup tests.
FERRY_STATIC_DATA = {
    "stops": {
        "18": {
            "id": "18",
            "name": "Wall St/Pier 11",
            "lat": 40.70355,
            "lon": -74.00512,
            "wheelchair": True,
        },
    },
    "trips": {"f1": {"route_id": "ER", "direction_id": "0", "shape_id": "s1", "headsign": None}},
    "shapes": {"s1": [[40.70951, -73.96769], [40.70355, -74.00512]]},
    "routes": {
        "ER": {
            "long_name": "East River",
            "short_name": None,
            "color": "00839C",
            "text_color": "FFFFFF",
        }
    },
}


async def test_ferry_stops_503_while_loading(client):
    hold(
        app_module.app.state,
        ferry_static_status="loading",
    )
    res = await client.get("/api/ferry-stops")
    assert res.status_code == 503
    assert "loading" in res.json()["detail"].lower()


async def test_ferry_stops_served_with_max_age_when_ready(client):
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_stops=FERRY_STOPS,
        # Routes-per-station index (H5): dock 18 is served by ER + SB, dock 2 by ER.
        ferry_station_routes={"18": ["ER", "SB"], "2": ["ER"]},
    )
    res = await client.get("/api/ferry-stops")
    assert res.status_code == 200
    # Each dock carries its wheelchair flag AND the routes serving it (H5).
    assert res.json() == [
        {**FERRY_STOPS["18"], "routes": ["ER", "SB"]},
        {**FERRY_STOPS["2"], "routes": ["ER"]},
    ]
    await assert_the_hour_is_the_stamped_urls(client, "/api/ferry-stops", res)


async def test_ferry_stops_routes_default_empty_when_index_absent(client):
    # The committed trim carries no stop_times.txt, so the derive comes up empty;
    # the dock still serves with an empty routes list, never a missing field.
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_stops=FERRY_STOPS,
        ferry_station_routes={},
    )
    res = await client.get("/api/ferry-stops")
    assert res.json() == [{**s, "routes": []} for s in FERRY_STOPS.values()]


async def test_ferry_stops_no_cache_empty_when_failed(client):
    hold(
        app_module.app.state,
        ferry_static_status="failed",
        ferry_stops=FERRY_STOPS,
    )
    res = await client.get("/api/ferry-stops")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


async def test_ferry_routes_served_with_branding_when_ready(client):
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_routes=FERRY_ROUTES,
    )
    res = await client.get("/api/ferry-routes")
    assert res.status_code == 200
    assert res.json() == FERRY_ROUTES
    await assert_the_hour_is_the_stamped_urls(client, "/api/ferry-routes", res)


async def test_ferry_routes_no_cache_empty_when_failed(client):
    hold(
        app_module.app.state,
        ferry_static_status="failed",
        ferry_routes=FERRY_ROUTES,
    )
    res = await client.get("/api/ferry-routes")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


async def test_ferry_routes_ready_but_empty_is_no_cache(client):
    # Same as /api/path-routes: ready is gated on stops, so a degraded feed can be
    # ready with empty geometry, which this URL serves no-cache and the stamped one keeps.
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_routes=[],
    )
    res = await client.get("/api/ferry-routes")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"
    await _the_stamped_url_keeps_the_empty_list(client, "ferry", res)


# ---------------- /api/ferry and /api/ferry-arrivals (14b realtime) ----------------

FERRY_BOATS = [
    {
        "id": "H1",
        "label": "H201",
        "trip_id": "T-ER-1",
        "route_id": "ER",
        "latitude": 40.703,
        "longitude": -74.011,
        "speed": 6.5,
        "status": "IN_TRANSIT_TO",
        "updated_at": 1000.0,
        **_PAIR,
    }
]
FERRY_ARRIVALS_INDEX = {
    "18": {
        "East River": [
            {
                "route_id": "ER",
                "trip_id": "T-ER-1",
                "arrival": 1500.0,
                "departure": 1560.0,
                **_PAIR,
            }
        ]
    }
}


async def test_ferry_feed_warming_up_503(client):
    res = await client.get("/api/ferry")
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_ferry_feed_serves_boats_envelope(client, cache):
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1001.0, feed_timestamp=996.0, error=None)
    res = await client.get("/api/ferry")
    assert res.status_code == 200
    # The envelope key is `boats` (not the MTA feeds' `data`); bearing is absent.
    body = res.json()
    assert body.pop("served_at") >= 1001.0
    assert body == {"fetched_at": 1001.0, "feed_timestamp": 996.0, "boats": FERRY_BOATS}
    assert "bearing" not in body["boats"][0]
    assert res.headers.get("cache-control") == "no-store"


async def test_ferry_feed_empty_boats_is_served_not_503(client, cache):
    # Overnight the boats go home: an empty list is a VALID served state once the
    # cache has filled, not a warming 503.
    cache["ferry"].update(data=[], fetched_at=1001.0, feed_timestamp=996.0, error=None)
    res = await client.get("/api/ferry")
    assert res.status_code == 200
    assert res.json()["boats"] == []


async def test_ferry_arrivals_503_while_cache_never_filled(client):
    res = await client.get("/api/ferry-arrivals/18")
    assert res.status_code == 503


async def test_ferry_arrivals_404_unknown_stop(client, cache):
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1001.0, feed_timestamp=996.0, error=None)
    hold(
        app_module.app.state,
        ferry_stops=FERRY_STOPS,
    )
    res = await client.get("/api/ferry-arrivals/999")  # well-formed but not a stop
    assert res.status_code == 404


async def test_ferry_arrivals_404_malformed_stop(client, cache):
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1001.0, feed_timestamp=996.0, error=None)
    hold(
        app_module.app.state,
        ferry_stops=FERRY_STOPS,
    )
    res = await client.get("/api/ferry-arrivals/not-a-number")
    assert res.status_code == 404


async def test_ferry_arrivals_served_for_known_stop(client, cache):
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1001.0, feed_timestamp=996.0, error=None)
    hold(
        app_module.app.state,
        ferry_stops=FERRY_STOPS,
    )
    app_module.app.state.ferry_arrivals = FERRY_ARRIVALS_INDEX
    res = await client.get("/api/ferry-arrivals/18")
    assert res.status_code == 200
    assert res.json() == {
        "fetched_at": 1001.0,
        "stop_id": "18",
        "stop_name": "Wall St/Pier 11",
        "routes": {k: _served(v) for k, v in FERRY_ARRIVALS_INDEX["18"].items()},
        # From the rows, which stand for decoder output and carry no clock in this
        # fixture, so the honest answer is null rather than a borrowed number.
        "feed_timestamp": None,
        "served_at": pytest.approx(time.time(), abs=5),
        **_ARRIVALS_ENVELOPE,
    }


async def test_ferry_arrivals_empty_when_nothing_upcoming(client, cache):
    # A known dock with no rows in the index returns an empty routes dict, not 404.
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1001.0, feed_timestamp=996.0, error=None)
    hold(
        app_module.app.state,
        ferry_stops=FERRY_STOPS,
    )
    app_module.app.state.ferry_arrivals = {}
    res = await client.get("/api/ferry-arrivals/18")
    assert res.status_code == 200
    assert res.json()["routes"] == {}


async def test_ferry_refresh_empty_success_replaces_boats(client, cache, monkeypatch):
    # THE reviewer-flagged divergence: an empty successful poll REPLACES the
    # boats (they went home), unlike a failed poll which retains last-known.
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1.0, feed_timestamp=1.0, error=None)

    async def empty(client_arg, static_arg):
        return [], {}, 997.0

    monkeypatch.setattr(app_module, "fetch_ferry_data", empty)
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_static=FERRY_STATIC_DATA,
    )
    await app_module._refresh_ferry(app_module.app, client=None)
    assert cache["ferry"]["data"] == []  # replaced, not retained
    assert cache["ferry"]["error"] is None
    assert cache["ferry"]["feed_timestamp"] == 997.0
    assert app_module.app.state.ferry_feed_health == {"total": 1, "ok": 1, "failed": []}


async def test_ferry_refresh_failure_retains_last_known(client, cache, monkeypatch):
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1.0, feed_timestamp=1.0, error=None)
    app_module.app.state.ferry_arrivals = FERRY_ARRIVALS_INDEX
    # The world's own clock, before the kept row is due (1500): a failed poll prunes a
    # kept row whose time has passed (Amendment 1, Q9), and on the wall clock this one
    # departed in 1970.
    monkeypatch.setattr(app_module.time, "time", lambda: 1001.0)

    async def boom(client_arg, static_arg):
        raise httpx.ConnectError("ferry host down")

    monkeypatch.setattr(app_module, "fetch_ferry_data", boom)
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_static=FERRY_STATIC_DATA,
    )
    await app_module._refresh_ferry(app_module.app, client=None)
    assert cache["ferry"]["data"] == FERRY_BOATS  # last-known kept on failure
    assert cache["ferry"]["error"]["status"] == 502
    assert app_module.app.state.ferry_arrivals == FERRY_ARRIVALS_INDEX  # index untouched
    assert app_module.app.state.ferry_feed_health == {"total": 1, "ok": 0, "failed": ["ferry"]}


async def test_ferry_refresh_replaces_arrivals_on_success(client, cache, monkeypatch):
    app_module.app.state.ferry_arrivals = {"18": {"East River": [{"trip_id": "old"}]}}

    async def ok(client_arg, static_arg):
        return FERRY_BOATS, FERRY_ARRIVALS_INDEX, 996.0

    monkeypatch.setattr(app_module, "fetch_ferry_data", ok)
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_static=FERRY_STATIC_DATA,
    )
    await app_module._refresh_ferry(app_module.app, client=None)
    assert cache["ferry"]["data"] == FERRY_BOATS
    assert app_module.app.state.ferry_arrivals == FERRY_ARRIVALS_INDEX  # fully replaced


async def test_ferry_refresh_warming_while_static_not_ready(client, cache, monkeypatch):
    called = False

    async def fake(client_arg, static_arg):
        nonlocal called
        called = True
        return [], {}, 1.0

    monkeypatch.setattr(app_module, "fetch_ferry_data", fake)
    hold(
        app_module.app.state,
        ferry_static_status="loading",
    )
    await app_module._refresh_ferry(app_module.app, client=None)
    assert not called  # the trip -> route join needs the static, so no fetch yet
    assert cache["ferry"]["error"]["status"] == 503


async def test_ferry_refresh_undecodable_body_records_502(client, cache, monkeypatch):
    from google.protobuf.message import DecodeError

    async def undecodable(client_arg, static_arg):
        raise DecodeError("not a protobuf")

    monkeypatch.setattr(app_module, "fetch_ferry_data", undecodable)
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_static=FERRY_STATIC_DATA,
    )
    await app_module._refresh_ferry(app_module.app, client=None)
    assert cache["ferry"]["error"]["status"] == 502
    assert app_module.app.state.ferry_feed_health == {"total": 1, "ok": 0, "failed": ["ferry"]}


# ---------------- /api/path and /api/path-arrivals (13b realtime) ----------------

PATH_TRAINS = [
    {
        "trip_id": "5c0e8a4d-uuid",  # bridge ids are unstable; carried, never keyed on
        "route_id": "862",
        "latitude": 40.73454,
        "longitude": -74.16375,
        "stop_id": "26733",
        "stop_name": "Newark",
        "direction": "To New Jersey",
        "prev_lat": None,  # 13b: no carry-forward, prev is null on every train
        "prev_lon": None,
        "prev_time": None,
        "next_time": 1500.0,
        "observed_at": 996.0,  # the entity's own TripUpdate.timestamp
        "provenance": "placed",
    }
]
PATH_ARRIVALS = {
    "26733": {
        "To New Jersey": [
            {"route_id": "862", "arrival": 1500.0, "observed_at": 996.0, "provenance": "reported"}
        ]
    }
}
# The SERVED shape (13d): what _refresh_path stores after the identity
# matcher, i.e. what /api/path actually returns. A stable minted `id`, no
# bridge trip hash.
PATH_SERVED_TRAINS = [{**{k: v for k, v in PATH_TRAINS[0].items() if k != "trip_id"}, "id": "t-1"}]


async def test_path_feed_warming_up_503(client):
    res = await client.get("/api/path")
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_path_feed_envelope_uses_trains_key(client, cache):
    cache["path"].update(
        data=PATH_SERVED_TRAINS, fetched_at=1001.0, feed_timestamp=996.0, error=None
    )
    res = await client.get("/api/path")
    assert res.status_code == 200
    # The envelope key is `trains` (not the MTA feeds' `data`), and the served
    # trains carry the stable synthetic id, never the bridge hash.
    body = res.json()
    assert body.pop("served_at") >= 1001.0
    assert body == {
        "fetched_at": 1001.0,
        "feed_timestamp": 996.0,
        "trains": PATH_SERVED_TRAINS,
    }
    assert res.headers.get("cache-control") == "no-store"


async def test_path_feed_stale_data_beats_subsequent_error(client, cache):
    cache["path"].update(
        data=PATH_SERVED_TRAINS, fetched_at=1001.0, feed_timestamp=996.0, error=None
    )
    app_module._note_failure(cache["path"], 502, "Upstream PATH bridge feed error: boom")
    res = await client.get("/api/path")
    assert res.status_code == 200
    assert res.json()["trains"] == PATH_SERVED_TRAINS  # last-known data still served


async def test_path_feed_never_filled_serves_recorded_error(client, cache):
    app_module._note_failure(cache["path"], 502, "Upstream PATH bridge feed error: boom")
    res = await client.get("/api/path")
    assert res.status_code == 502
    assert res.json()["detail"] == "Upstream PATH bridge feed error: boom"


@pytest.fixture
def path_rt_state(cache):
    """Prime the PATH static stops + arrivals index + 13d identity state
    without running the lifespan (which is what normally seeds them)."""
    hold(
        app_module.app.state,
        path_stops={
            "26733": {"id": "26733", "name": "Newark", "lat": 40.73454, "lon": -74.16375},
            "26734": {
                "id": "26734",
                "name": "World Trade Center",
                "lat": 40.71271,
                "lon": -74.01193,
            },
        },
    )
    app_module.app.state.path_arrivals = PATH_ARRIVALS
    app_module.app.state.path_identity = app_module.new_path_identity_state("t")
    hold(
        app_module.app.state,
        path_station_order={},
    )
    return cache


async def test_path_arrivals_warming_up_503(client, path_rt_state):
    # No successful PATH poll yet (the cache fixture leaves data=None).
    res = await client.get("/api/path-arrivals/26733")
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_path_arrivals_known_station(client, path_rt_state, cache):
    cache["path"].update(data=[], fetched_at=1234.0, error=None)  # a poll succeeded
    res = await client.get("/api/path-arrivals/26733")
    assert res.status_code == 200
    body = res.json()
    assert body["stop_id"] == "26733"
    assert body["stop_name"] == "Newark"
    assert body["fetched_at"] == 1234.0
    # Rows are {route_id, arrival} only: the bridge hash reaches no payload.
    assert body["directions"] == PATH_ARRIVALS["26733"]


async def test_path_arrivals_empty_when_nothing_upcoming(client, path_rt_state, cache):
    cache["path"].update(data=[], fetched_at=1.0, error=None)
    app_module.app.state.path_arrivals = {}  # valid station, nothing upcoming
    res = await client.get("/api/path-arrivals/26734")
    assert res.status_code == 200
    assert res.json()["directions"] == {}  # no buckets fabricated


async def test_path_arrivals_unknown_stop_404(client, path_rt_state, cache):
    cache["path"].update(data=[], fetched_at=1.0, error=None)
    res = await client.get("/api/path-arrivals/99999")  # valid format, not a station
    assert res.status_code == 404


async def test_path_arrivals_rejects_malformed_stop_id(client, path_rt_state, cache):
    cache["path"].update(data=[], fetched_at=1.0, error=None)
    res = await client.get("/api/path-arrivals/..%2Fevil")
    assert res.status_code == 404


# ---------------- _refresh_path: warming, success, failure ----------------


async def test_path_refresh_warming_while_static_loading(client, cache, caplog):
    # The 13a static group is not ready: the refresher notes a quiet 503 (the
    # transition log belongs to _set_static_status, not the 20s poll loop) and
    # never calls the fetch.
    hold(
        app_module.app.state,
        path_stops={},
    )
    with caplog.at_level(logging.WARNING, logger=app_module.logger.name):
        await app_module._refresh_path(app_module.app, client=None)
    err = cache["path"]["error"]
    assert err["status"] == 503
    assert "loading" in err["detail"].lower()
    assert not [r for r in caplog.records if "feed poll failed" in r.getMessage()]


async def test_path_refresh_success_fills_cache_arrivals_and_health(client, path_rt_state, cache):
    async def ok(client_arg, stops_arg):
        return PATH_TRAINS, PATH_ARRIVALS, 996.0, 0

    orig = app_module.fetch_path_trains
    app_module.fetch_path_trains = ok
    try:
        await app_module._refresh_path(app_module.app, client=None)
    finally:
        app_module.fetch_path_trains = orig
    # The cache holds the SERVED shape: the matcher's stable id in place of
    # the bridge trip hash, everything else straight from the decode.
    served = cache["path"]["data"]
    assert [{k: v for k, v in t.items() if k != "id"} for t in served] == [
        {k: v for k, v in t.items() if k != "trip_id"} for t in PATH_TRAINS
    ]
    assert all(t["id"] and "trip_id" not in t for t in served)
    assert cache["path"]["feed_timestamp"] == 996.0
    assert cache["path"]["error"] is None
    assert app_module.app.state.path_arrivals == PATH_ARRIVALS
    assert app_module.app.state.path_feed_health == {
        "total": 1,
        "ok": 1,
        "failed": [],
        "unresolved": 0,
    }


async def test_path_refresh_carries_identity_across_churned_polls(client, path_rt_state, cache):
    # The point of 13d: two polls whose bridge hashes are fully disjoint but
    # whose content is the same physical train must serve the SAME stable id,
    # because _refresh_path threads the matcher state across polls.
    hashes = iter(["hash-gen-1", "hash-gen-2"])

    async def churning(client_arg, stops_arg):
        train = dict(PATH_TRAINS[0], trip_id=next(hashes))
        return [train], PATH_ARRIVALS, 996.0, 0

    orig = app_module.fetch_path_trains
    app_module.fetch_path_trains = churning
    try:
        await app_module._refresh_path(app_module.app, client=None)
        first_id = cache["path"]["data"][0]["id"]
        await app_module._refresh_path(app_module.app, client=None)
        second_id = cache["path"]["data"][0]["id"]
    finally:
        app_module.fetch_path_trains = orig
    assert first_id == second_id
    assert first_id.startswith("t-")  # the fixture's epoch, not a bridge hash


async def test_path_refresh_unresolved_drift_logs_on_transition_only(
    client, path_rt_state, cache, monkeypatch, caplog
):
    # A static-vs-bridge station-id drift (unresolved > 0) must be
    # operator-visible without per-poll spam: one warning when it appears,
    # silence while it persists, one info when it clears. The count rides
    # path_feed_health so /api/status shows it in between.
    counts = iter([3, 3, 0])

    async def drifting(client_arg, stops_arg):
        return PATH_TRAINS, PATH_ARRIVALS, 996.0, next(counts)

    monkeypatch.setattr(app_module, "fetch_path_trains", drifting)

    def drift_logs():
        return [
            r for r in caplog.records if "missing" in r.getMessage() and "PATH" in r.getMessage()
        ]

    with caplog.at_level(logging.INFO, logger=app_module.logger.name):
        await app_module._refresh_path(app_module.app, client=None)  # 0 -> 3: warn
        assert len(drift_logs()) == 1
        assert app_module.app.state.path_feed_health["unresolved"] == 3
        await app_module._refresh_path(app_module.app, client=None)  # 3 -> 3: silent
        assert len(drift_logs()) == 1
        await app_module._refresh_path(app_module.app, client=None)  # 3 -> 0: cleared info
        assert app_module.app.state.path_feed_health["unresolved"] == 0
        cleared = [r for r in caplog.records if "cleared" in r.getMessage()]
        assert len(cleared) == 1


async def test_path_refresh_failure_keeps_last_known(client, path_rt_state, cache, monkeypatch):
    # A poll that fails after a success keeps the last-known trains AND
    # arrivals (consistent with the other systems) while recording the error.
    cache["path"].update(data=PATH_TRAINS, fetched_at=1001.0, feed_timestamp=996.0, error=None)
    app_module.app.state.path_arrivals = PATH_ARRIVALS
    # The world's own clock, one poll on and before the kept row is due (1500): a failed
    # poll prunes a kept row whose time has passed (Amendment 1, Q9), and on the wall clock
    # this one departed in 1970.
    monkeypatch.setattr(app_module.time, "time", lambda: 1021.0)

    async def boom(client_arg, stops_arg):
        raise httpx.ConnectError("bridge down at https://path.transitdata.nyc/gtfsrt")

    monkeypatch.setattr(app_module, "fetch_path_trains", boom)
    await app_module._refresh_path(app_module.app, client=None)
    assert cache["path"]["data"] == PATH_TRAINS  # kept
    assert app_module.app.state.path_arrivals == PATH_ARRIVALS  # kept
    assert app_module.app.state.path_feed_health == {"total": 1, "ok": 0, "failed": ["PATH"]}
    detail = cache["path"]["error"]["detail"]
    assert cache["path"]["error"]["status"] == 502
    assert "https://" not in detail  # sanitized, no bridge URL leaked


async def test_path_refresh_undecodable_body_records_502(client, path_rt_state, cache, monkeypatch):
    from google.protobuf.message import DecodeError

    async def bad(client_arg, stops_arg):
        raise DecodeError("truncated")

    monkeypatch.setattr(app_module, "fetch_path_trains", bad)
    await app_module._refresh_path(app_module.app, client=None)
    assert cache["path"]["error"]["status"] == 502
    assert "undecodable" in cache["path"]["error"]["detail"]
    assert app_module.app.state.path_feed_health == {"total": 1, "ok": 0, "failed": ["PATH"]}


# ---------------- lifespan startup/shutdown smoke ----------------


async def test_lifespan_starts_polls_and_shuts_down_cleanly(monkeypatch):
    # ASGITransport never runs lifespan, so drive the contextmanager directly
    # (no extra dependency). Fake the static loaders and the upstream fetchers
    # so startup needs no network and the poll fills the cache instantly.
    async def fake_stops():
        return {"101N": {"name": "Alpha", "lat": 40.7, "lon": -74.0}}

    async def fake_fetch_buses(client):
        return BUSES, 1000.0

    async def fake_fetch_subways(stops, client):
        return TRAINS, {}, 1001.0, [], {"ACE": TRAINS}, {"ACE": {}}, {"ACE": 1001.0}

    async def fake_fetch_railroads(client, stops):
        return RAILROADS, {}, 1002.0, [], {"LIRR": 1002.0, "MNR": None}, {}

    async def fake_fetch_path(client, stops):
        return PATH_TRAINS, PATH_ARRIVALS, 1003.0, 0

    async def fake_fetch_ferry(client, ferry_static):
        # Stubbed like every other fetcher: ferry static warms to "ready" below,
        # so without this the poll loop would call the real fetch_ferry_data and
        # hit the network, breaking this test's no-network contract.
        return [], {}, 1004.0

    async def fake_fetch_alerts(client, **_):
        # The alerts poll starts with the app too, and asked five real feeds from here at
        # every run until 2026-12-25: no assertion below reads it, so nothing said so.
        return feeds.AlertsFetch([], 0, {}, [])

    async def fake_conditional_get(url, held, **_):
        # And the refresh worker, whose check of the canned subway archive is due at once (it
        # reads as a start over a cache): its publisher's 304.
        return static_shared.Answer(None)

    async def fake_load_railroad_static():
        # No network. LIRR carries stops/trips/shapes/routes; MNR failed (None).
        return {
            "LIRR": {
                "stops": {"1": {"name": "Aville", "lat": 40.7, "lon": -74.0}},
                "trips": {"t1": {"route_id": "5", "shape_id": "s1"}},
                "shapes": {"s1": [[40.7, -74.0], [40.71, -74.01]]},
                "routes": {
                    "5": {
                        "long_name": "Montauk Branch",
                        "short_name": None,
                        "color": "00B2A9",
                        "text_color": "121212",
                    }
                },
            },
            "MNR": None,
        }

    async def fake_load_path_static():
        return PATH_STATIC_DATA  # no network; shared module-level fixture shape

    async def fake_load_ferry_static():
        return FERRY_STATIC_DATA  # no network; shared module-level fixture shape

    async def fake_ensure_index():
        return None

    held_generations.fake_subway_stops(monkeypatch, fake_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: {})
    # Patched so the lifespan warmup stays hermetic (the real loader parses the
    # committed 36 MB subway zip); the routes-per-station wiring is unit-tested above.
    monkeypatch.setattr(app_module, "load_subway_station_routes", lambda _archive: {})
    monkeypatch.setattr(app_module, "load_subway_station_complexes", lambda _archive: {})
    monkeypatch.setattr(app_module, "fetch_vehicle_positions", fake_fetch_buses)
    monkeypatch.setattr(app_module, "fetch_subway_trains", fake_fetch_subways)
    monkeypatch.setattr(app_module, "fetch_railroad_trains", fake_fetch_railroads)
    monkeypatch.setattr(app_module, "fetch_path_trains", fake_fetch_path)
    monkeypatch.setattr(app_module, "fetch_ferry_data", fake_fetch_ferry)
    monkeypatch.setattr(app_module, "fetch_service_alerts", fake_fetch_alerts)
    monkeypatch.setattr(static_shared, "conditional_get", fake_conditional_get)
    held_generations.fake_load(monkeypatch, app_module.railroad_static, fake_load_railroad_static)
    held_generations.fake_load(monkeypatch, app_module.path_static, fake_load_path_static)
    held_generations.fake_load(monkeypatch, app_module.ferry_static, fake_load_ferry_static)
    monkeypatch.setattr(bus_static, "ensure_index", fake_ensure_index)

    app = app_module.app
    async with app_module.lifespan(app):
        # Immediately after entering (no await yet), the warmup tasks are created
        # but have not run: static state is still the "loading" initial values,
        # and the carry-forward memory is empty (the poll would fill it).
        assert app.state.subway_static_status == "loading"
        assert app.state.railroad_static_status == "loading"
        assert app.state.path_static_status == "loading"
        assert app.state.ferry_static_status == "loading"
        assert held(app.state).subway_stops is None
        assert held(app.state).path_stops == {}
        assert app.state.railroad_positions == {}
        assert app.state.subway_positions == {}
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            # The static loads run in the background now; wait for both to be ready.
            for _ in range(200):
                if (
                    app.state.subway_static_status == "ready"
                    and app.state.railroad_static_status == "ready"
                    and app.state.path_static_status == "ready"
                    and app.state.ferry_static_status == "ready"
                ):
                    break
                await asyncio.sleep(0.01)
            assert app.state.subway_static_status == "ready"
            assert app.state.railroad_static_status == "ready"
            assert app.state.path_static_status == "ready"
            assert app.state.ferry_static_status == "ready"
            assert held(app.state).ferry_stops == FERRY_STATIC_DATA["stops"]
            # The warmup filled the same fields the old synchronous load did.
            assert held(app.state).subway_stops == {
                "101N": {"name": "Alpha", "lat": 40.7, "lon": -74.0}
            }
            assert held(app.state).railroad_static["LIRR"]["trips"] == {
                "t1": {"route_id": "5", "shape_id": "s1"}
            }
            assert held(app.state).railroad_stops["LIRR"] == {
                "1": {"name": "Aville", "lat": 40.7, "lon": -74.0}
            }
            assert held(app.state).railroad_stops["MNR"] is None  # failed system -> None, GPS-only
            # Route geometry built from the kept trips/shapes with the routes.txt
            # name; the failed MNR system gets an empty list, not a crash.
            assert held(app.state).railroad_routes["LIRR"] == [
                {
                    "route": "5",
                    "name": "Montauk Branch",
                    # The feed's own two colours, carried from routes.txt through
                    # the builder without the warmup re-parsing anything.
                    "color": "00B2A9",
                    "text_color": "121212",
                    "polylines": [[[40.7, -74.0], [40.71, -74.01]]],
                }
            ]
            assert held(app.state).railroad_routes["MNR"] == []
            # PATH warmup filled its own namespaced fields (never merged into
            # the MTA stop tables), built the modal route geometry, and built
            # the 13d station order (child platform ids resolved to parents).
            assert held(app.state).path_stops == PATH_STATIC_DATA["stops"]
            assert held(app.state).path_static["child_to_parent"] == {
                "781718": "26733",
                "781750": "26734",
            }
            assert held(app.state).path_station_order == {("862", "0"): ["26734", "26733"]}
            assert held(app.state).path_routes == [
                {
                    "id": "862",
                    "name": "Newark - World Trade Center",
                    "color": "d93a30",
                    "text_color": "ffffff",
                    "shape": [[[40.7, -74.2], [40.71, -74.1]]],
                }
            ]
            # Wait for the background poll task's first cycle to fill the caches
            # (PATH included: its refresher needs the path static warmup done,
            # which the ready-wait above guaranteed).
            for _ in range(200):
                if (
                    app.state.feed_cache["buses"]["data"] is not None
                    and app.state.feed_cache["path"]["data"] is not None
                ):
                    break
                await asyncio.sleep(0.01)
            assert app.state.feed_cache["buses"]["data"] == BUSES
            assert app.state.feed_cache["buses"]["feed_timestamp"] == 1000.0
            # The same poll cycle refreshed PATH: cache filled, arrivals index
            # replaced, single-feed health recorded (the PATH static warmup
            # already populated path_stops above, so the refresher was not on
            # its warming path).
            served = app.state.feed_cache["path"]["data"]
            assert [{k: v for k, v in t.items() if k != "id"} for t in served] == [
                {k: v for k, v in t.items() if k != "trip_id"} for t in PATH_TRAINS
            ]
            assert all(t["id"] for t in served)
            assert app.state.feed_cache["path"]["feed_timestamp"] == 1003.0
            assert app.state.path_arrivals == PATH_ARRIVALS
            assert app.state.path_feed_health == {
                "total": 1,
                "ok": 1,
                "failed": [],
                "unresolved": 0,
            }
            # The same poll cycle refreshed the ferry realtime feed via the
            # stubbed fetch (no network): it returned no boats, a valid empty
            # poll, so the cache filled with [] and health recorded ok.
            assert app.state.feed_cache["ferry"]["data"] == []
            assert app.state.feed_cache["ferry"]["feed_timestamp"] == 1004.0
            assert app.state.ferry_feed_health == {"total": 1, "ok": 1, "failed": []}
            res = await c.get("/api/status")
            assert res.status_code == 200
            assert res.json()["feeds"]["buses"]["fetched_at"] is not None
            # The static group states are reported.
            assert res.json()["subway_static"] == "ready"
            assert res.json()["railroad_static"] == "ready"
            assert res.json()["path_static"] == "ready"
            assert res.json()["ferry_static"] == "ready"
            # AIRTRAIN'S PAYLOAD IS PAIRED AT STARTUP WITH THE DIGEST OF THE BYTES IT WAS PARSED
            # FROM (Release 2, Step 3; the review round's F7), so the lifespan's /api/airtrain is
            # the stamped answer, its stamp the committed file's. Mutation 31 (the digest paired
            # with another payload) serves it unstamped.
            airtrain_file = Path(__file__).resolve().parents[2] / "data" / "airtrain_jfk.json"
            stamp = static_shared.stamp(hashlib.sha256(airtrain_file.read_bytes()).hexdigest())
            airtrain = await c.get("/api/airtrain")
            assert airtrain.status_code == 200
            assert airtrain.headers["x-static-generations"] == f"airtrain={stamp}"
            assert airtrain.headers["cache-control"] == "no-cache"
            assert airtrain.headers["etag"].startswith(f'"{stamp}.')
        tasks = (
            app.state.feed_poll_task,
            app.state.bus_index_task,
            app.state.subway_static_task,
            app.state.railroad_static_task,
            app.state.path_static_task,
        )

    # Shutdown cancelled/awaited every background task (poll, bus index, both
    # static warmups).
    for task in tasks:
        assert task.done()


# ---------------- whole-request deadlines (R2) ----------------


async def test_poll_cycle_deadline_bounds_a_wedged_refresh(monkeypatch, cache):
    # R2: a single upstream that never completes must not freeze the whole cycle.
    # httpx's per-read timeout can't stop a trickle, so each refresh runs under its
    # own REFRESH_DEADLINE_S inside the gather. Wedge the bus feed (it fills once,
    # then blocks forever) and assert: the healthy systems keep advancing across
    # cycles, and the wedged one records a sanitized 504 while KEEPING its last-known
    # data. Shrink the deadline + cadence so this resolves in well under a second.
    import pollers

    monkeypatch.setattr(pollers, "REFRESH_DEADLINE_S", 0.2)
    monkeypatch.setattr(pollers, "POLL_INTERVAL_S", 0.01)

    app = app_module.app
    hold(
        app.state,
        subway_stops={"101N": {"name": "Alpha", "lat": 40.7, "lon": -74.0}},
        path_stops={},  # PATH takes its warming shortcut (no path_identity needed)
        ferry_static_status="loading",  # ferry takes its warming shortcut too
    )

    hang = asyncio.Event()  # never set: the bus fetch blocks on it forever
    calls = {"bus": 0}

    async def bus_fetch(client):
        calls["bus"] += 1
        if calls["bus"] == 1:
            return BUSES, 1000.0  # first cycle fills the cache (the last-known data)
        await hang.wait()  # every later cycle wedges past the deadline

    async def sub_fetch(stops, client):
        return TRAINS, {}, 1001.0, [], {"ACE": TRAINS}, {"ACE": {}}, {"ACE": 1001.0}

    async def rr_fetch(client, stops):
        return RAILROADS, {}, 1002.0, [], {"LIRR": 1002.0, "MNR": None}, {}

    monkeypatch.setattr(app_module, "fetch_vehicle_positions", bus_fetch)
    monkeypatch.setattr(app_module, "fetch_subway_trains", sub_fetch)
    monkeypatch.setattr(app_module, "fetch_railroad_trains", rr_fetch)

    task = asyncio.create_task(pollers._poll_feeds(app))
    try:
        for _ in range(300):  # wait for cycle 1 to fill the bus cache
            if cache["buses"]["data"] is not None:
                break
            await asyncio.sleep(0.005)
        assert cache["buses"]["data"] == BUSES
        assert cache["subways"]["data"] == TRAINS
        bus_fetched_at = cache["buses"]["fetched_at"]
        subways_fetched_at = cache["subways"]["fetched_at"]

        for _ in range(300):  # wait for a later cycle to time the bus refresh out
            if cache["buses"]["error"] and cache["subways"]["fetched_at"] > subways_fetched_at:
                break
            await asyncio.sleep(0.005)

        # The wedged system: a sanitized 504, last-known data kept, poll time held.
        assert cache["buses"]["error"]["status"] == 504
        assert "deadline" in cache["buses"]["error"]["detail"]
        assert "http" not in cache["buses"]["error"]["detail"].lower()  # no URL leak
        assert cache["buses"]["data"] == BUSES  # last-known kept
        assert cache["buses"]["fetched_at"] == bus_fetched_at  # a failed poll never advances it
        # The healthy systems finished their cycles and kept advancing (the whole
        # cycle was NOT frozen by the wedged bus feed).
        assert cache["subways"]["data"] == TRAINS
        assert cache["subways"]["fetched_at"] > subways_fetched_at
        assert cache["railroads"]["data"] == RAILROADS
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_alerts_loop_deadline_bounds_a_wedged_refresh(monkeypatch):
    # R2: the alerts loop gets the same whole-task deadline (REFRESH_DEADLINE_S is
    # under the 60s alerts cadence). Wedge the alerts fetch after it fills once and
    # assert the loop records a sanitized 504 while keeping the last-known index.
    import pollers

    monkeypatch.setattr(pollers, "REFRESH_DEADLINE_S", 0.2)
    monkeypatch.setattr(pollers, "ALERT_POLL_INTERVAL_S", 0.01)

    app = app_module.app
    app.state.alerts_cache = app_module._fresh_alerts_entry()

    hang = asyncio.Event()
    calls = {"n": 0}

    async def alerts_fetch(client, **_kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            return feeds.AlertsFetch([], 0, {}, [])  # a successful empty poll fills the index
        await hang.wait()  # every later poll wedges past the deadline

    monkeypatch.setattr(app_module, "fetch_service_alerts", alerts_fetch)

    task = asyncio.create_task(pollers._poll_alerts(app))
    try:
        for _ in range(300):  # wait for the first poll to fill the index
            if app.state.alerts_cache["fetched_at"] is not None:
                break
            await asyncio.sleep(0.005)
        assert app.state.alerts_cache["alerts"] == []
        fetched_at = app.state.alerts_cache["fetched_at"]

        for _ in range(300):  # wait for a later poll to time out
            if app.state.alerts_cache["error"]:
                break
            await asyncio.sleep(0.005)

        assert app.state.alerts_cache["error"]["status"] == 504
        assert "deadline" in app.state.alerts_cache["error"]["detail"]
        assert app.state.alerts_cache["alerts"] == []  # last-known index kept
        assert app.state.alerts_cache["fetched_at"] == fetched_at  # not advanced by the failed poll
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# ---------------- background static warmup state machine ----------------

SUBWAY_STOPS = {"101N": {"name": "Alpha", "lat": 40.7, "lon": -74.0}}


def _fake_app(**state):
    return types.SimpleNamespace(state=types.SimpleNamespace(**state))


async def test_subway_static_warmup_loading_to_ready(monkeypatch):
    async def fake_stops():
        return SUBWAY_STOPS

    routes = [{"route": "1", "polylines": []}]
    held_generations.fake_subway_stops(monkeypatch, fake_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: routes)
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: SUBWAY_STOPS)
    # Patched to stay hermetic: the real loader parses the committed 36 MB zip.
    monkeypatch.setattr(app_module, "load_subway_station_routes", lambda _archive: {"101": ["1"]})
    monkeypatch.setattr(
        app_module, "load_subway_station_complexes", lambda _archive: {"101": "101"}
    )
    app = _fake_app(subway_static_status="loading")
    await app_module._warm_subway_static(app)
    assert app.state.subway_static_status == "ready"
    assert held(app.state).subway_stops == SUBWAY_STOPS
    assert held(app.state).subway_routes == [{"route": "1", "polylines": []}]
    assert held(app.state).subway_stations == SUBWAY_STOPS
    assert held(app.state).subway_station_routes == {"101": ["1"]}  # routes-per-station wired (H5)
    assert held(app.state).subway_station_complexes == {"101": "101"}  # complexes wired


async def test_the_subway_route_shapes_parse_runs_off_the_serving_loop(monkeypatch):
    """D5 (claude/static-rule-siblings), A09's route-shapes arm: load_subway_route_shapes
    runs in a worker thread, as the station-route index does, so every coroutine sharing
    the loop (the pollers, /healthz) keeps running while it parses. Measured the way
    A09's arm and backend/scripts/measure_subway_validation.py measure it, with a
    heartbeat on the loop: the stand-in loader holds its thread for 0.3 s, and the
    heartbeat's longest gap across the whole attempt stays far under that. Inline, the
    gap is the whole block."""
    block_s = 0.3
    routes = [{"route": "1", "polylines": []}]

    async def fake_stops():
        return SUBWAY_STOPS

    def slow_shapes(_archive):
        time.sleep(block_s)  # the parse, as a coroutine waiting on the loop would feel it
        return routes

    held_generations.fake_subway_stops(monkeypatch, fake_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", slow_shapes)
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: SUBWAY_STOPS)
    monkeypatch.setattr(app_module, "load_subway_station_routes", lambda _archive: {"101": ["1"]})
    monkeypatch.setattr(
        app_module, "load_subway_station_complexes", lambda _archive: {"101": "101"}
    )
    stamps: list[float] = []
    done = asyncio.Event()

    async def heartbeat():
        # Stamp on EVERY wake, the last included, as test_static_data's heartbeat does:
        # an inline block that runs up to the attempt's return is closed by the wake
        # after it, and a ticker that checked `done` first exited on that wake without
        # recording it, so the block went uncounted (the inline mutant passed).
        while True:
            stamps.append(time.perf_counter())
            if done.is_set():
                return
            await asyncio.sleep(0.005)

    ticker = asyncio.create_task(heartbeat())
    await asyncio.sleep(0.02)
    app = _fake_app(subway_static_status="loading")
    started = time.perf_counter()
    try:
        await app_module._warm_subway_static(app)
    finally:
        elapsed = time.perf_counter() - started
        done.set()
        await ticker

    assert app.state.subway_static_status == "ready"
    assert held(app.state).subway_routes == routes
    assert elapsed >= block_s, "the stand-in loader ran"
    longest = max(b - a for a, b in zip(stamps, stamps[1:], strict=False))
    assert longest < block_s / 2, f"the loop stalled {longest * 1000:.0f} ms during the attempt"


async def test_subway_static_failed_reload_keeps_the_previous_station_routes(monkeypatch):
    """F1's third part: the last-known-good rule applied to the routes-per-station
    index. Now that a parse problem in stop_times.txt is a FAILED load rather than an
    empty index, the thing that must not happen is the failure emptying what the
    handlers already serve. A reduced archive being rejected is only an improvement if
    the previous index survives the rejection.

    STRUCTURAL, and that is why it is worth pinning: _warm_subway_static assigns
    app.state only after the whole attempt succeeds, so a failure cannot half-write. A
    future refactor that assigned each loader's result as it arrived would still pass
    every status test above and would wipe the index on the first bad publication."""
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 3600)  # park after the first failure
    previous = {"101": ["1", "2"], "103": ["1"]}

    async def fake_stops():
        return SUBWAY_STOPS

    def routes_raise(_archive):
        raise RuntimeError("stop_times.txt: Bad CRC-32")

    held_generations.fake_subway_stops(monkeypatch, fake_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: SUBWAY_STOPS)
    monkeypatch.setattr(app_module, "load_subway_station_routes", routes_raise)
    monkeypatch.setattr(app_module, "load_subway_station_complexes", lambda _archive: {})

    # A process that has already served riders: the group is ready and every field the
    # handlers read is populated.
    app = _fake_app()
    hold(
        app.state,
        subway_static_status="ready",
        subway_stops=SUBWAY_STOPS,
        subway_routes=[{"route": "1", "polylines": []}],
        subway_stations=SUBWAY_STOPS,
        subway_station_routes=previous,
    )
    task = asyncio.create_task(app_module._warm_subway_static(app))
    try:
        for _ in range(200):
            if app.state.subway_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.subway_static_status == "failed"
        # THE CLAIM. The index a rider's transfer rings, hub labels and station alerts
        # are drawn from is exactly what it was.
        assert held(app.state).subway_station_routes == previous
        # And the same for its siblings, which is the rule this one is an instance of.
        assert held(app.state).subway_stops == SUBWAY_STOPS
        assert held(app.state).subway_stations == SUBWAY_STOPS
        assert held(app.state).subway_routes == [{"route": "1", "polylines": []}]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_subway_static_failed_complex_load_fails_and_keeps_the_previous_index(monkeypatch):
    """transfers.txt is a required member for the reason stop_times.txt is, so the
    complex loader gets F1's two guarantees: its raise drives the group to "failed"
    rather than "ready" with every stop a complex of one, and the failure leaves the
    complexes (and the routes beside them) that the rings, the hub labels and the
    kicker are already drawn from exactly as they were."""
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 3600)
    previous_routes = {"127": ["1", "2", "3"], "725": ["7"]}
    previous_complexes = {"127": "127", "725": "127"}

    async def fake_stops():
        return SUBWAY_STOPS

    def complexes_raise(_archive):
        raise KeyError("There is no item named 'transfers.txt' in the archive")

    held_generations.fake_subway_stops(monkeypatch, fake_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: SUBWAY_STOPS)
    monkeypatch.setattr(app_module, "load_subway_station_routes", lambda _archive: {"101": ["1"]})
    monkeypatch.setattr(app_module, "load_subway_station_complexes", complexes_raise)
    app = _fake_app()
    hold(
        app.state,
        subway_static_status="ready",
        subway_stops=SUBWAY_STOPS,
        subway_routes=[],
        subway_stations=SUBWAY_STOPS,
        subway_station_routes=previous_routes,
        subway_station_complexes=previous_complexes,
    )
    task = asyncio.create_task(app_module._warm_subway_static(app))
    try:
        for _ in range(200):
            if app.state.subway_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.subway_static_status == "failed"
        assert held(app.state).subway_station_complexes == previous_complexes
        # The routes loader SUCCEEDED in this attempt and its answer is still not
        # promoted, which is the whole-attempt rule: nothing half-writes.
        assert held(app.state).subway_station_routes == previous_routes
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_subway_static_warmup_fails_when_station_routes_raise(monkeypatch):
    """The wiring F1 depends on, asserted rather than assumed: a raise from
    load_subway_station_routes reaches the warmup's `except Exception` and drives the
    group to "failed". Everything else in this branch (the /healthz code, the monitor's
    check) hangs off that status, so it is worth one test of its own."""
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 3600)

    async def fake_stops():
        return SUBWAY_STOPS

    def routes_raise(_archive):
        raise RuntimeError("stop_times.txt: Bad CRC-32")

    held_generations.fake_subway_stops(monkeypatch, fake_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: SUBWAY_STOPS)
    monkeypatch.setattr(app_module, "load_subway_station_routes", routes_raise)
    monkeypatch.setattr(app_module, "load_subway_station_complexes", lambda _archive: {})
    app = _fake_app(subway_static_status="loading")
    task = asyncio.create_task(app_module._warm_subway_static(app))
    try:
        for _ in range(200):
            if app.state.subway_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.subway_static_status == "failed"
        # It never reached ready, so nothing was promoted from the reduced archive.
        assert getattr(held(app.state), "subway_station_routes", None) is None
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_subway_static_warmup_retries_after_failure(monkeypatch):
    # loading -> failed -> retry -> ready, driven with the retry interval shortened.
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)
    gate = {"ok": False}

    async def gated_stops():
        if not gate["ok"]:
            raise RuntimeError("network blip")
        return SUBWAY_STOPS

    held_generations.fake_subway_stops(monkeypatch, gated_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: {})
    monkeypatch.setattr(app_module, "load_subway_station_routes", lambda _archive: {})  # hermetic
    monkeypatch.setattr(
        app_module, "load_subway_station_complexes", lambda _archive: {}
    )  # hermetic
    app = _fake_app(subway_static_status="loading")
    task = asyncio.create_task(app_module._warm_subway_static(app))
    try:
        for _ in range(200):  # wait until the first attempt has failed
            if app.state.subway_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.subway_static_status == "failed"
        gate["ok"] = True  # let the next retry succeed
        for _ in range(200):
            if app.state.subway_static_status == "ready":
                break
            await asyncio.sleep(0.005)
        assert app.state.subway_static_status == "ready"
        assert held(app.state).subway_stops == SUBWAY_STOPS
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_subway_static_warmup_cancels_cleanly_during_retry_sleep(monkeypatch):
    # Parked in the retry sleep (loader always fails, ceiling set huge): a cancel
    # must complete promptly rather than wait the delay out (the clean-shutdown-
    # during-retry invariant). With the backoff schedule the first rung is 15s,
    # well above the 5s assertion timeout below, so the test still fails if a
    # cancel during the sleep stopped working; the huge STATIC_RETRY_S keeps every
    # LATER rung long too, so this holds no matter which rung it parks on.
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 3600)

    async def always_fails():
        raise RuntimeError("down")

    held_generations.fake_subway_stops(monkeypatch, always_fails)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: {})
    app = _fake_app(subway_static_status="loading")
    task = asyncio.create_task(app_module._warm_subway_static(app))
    for _ in range(200):  # wait until it parks in the retry sleep
        if app.state.subway_static_status == "failed":
            break
        await asyncio.sleep(0.005)
    assert app.state.subway_static_status == "failed"
    task.cancel()
    # Finishes well within the parked delay (15s at minimum); wait_for raises if it hung.
    await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), timeout=5)
    assert task.cancelled()


async def test_subway_static_warmup_attempt_deadline_then_recovers(monkeypatch):
    # R2: a warmup attempt that never completes must not stall the retry loop
    # forever. The load runs under STATIC_ATTEMPT_DEADLINE_S; a timeout raises
    # TimeoutError, which the existing `except Exception` catches and drives down the
    # same failed -> retry path as any other load failure. Shrink the attempt
    # deadline (and the retry interval) so the first attempt times out fast, then let
    # the retry succeed. Mirrors test_subway_static_warmup_retries_after_failure but
    # the failure is a DEADLINE, not a raised error.
    monkeypatch.setattr(app_module, "STATIC_ATTEMPT_DEADLINE_S", 0.05)
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)
    gate = {"ok": False}
    hang = asyncio.Event()  # never set: the first attempt blocks past the deadline

    async def gated_stops():
        if not gate["ok"]:
            await hang.wait()  # exceeds STATIC_ATTEMPT_DEADLINE_S -> TimeoutError
        return SUBWAY_STOPS

    held_generations.fake_subway_stops(monkeypatch, gated_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: {})
    monkeypatch.setattr(app_module, "load_subway_station_routes", lambda _archive: {})  # hermetic
    monkeypatch.setattr(
        app_module, "load_subway_station_complexes", lambda _archive: {}
    )  # hermetic
    app = _fake_app(subway_static_status="loading")
    task = asyncio.create_task(app_module._warm_subway_static(app))
    try:
        for _ in range(200):  # wait until the first attempt has TIMED OUT into failed
            if app.state.subway_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.subway_static_status == "failed"
        gate["ok"] = True  # let the next retry complete within the deadline
        for _ in range(200):
            if app.state.subway_static_status == "ready":
                break
            await asyncio.sleep(0.005)
        assert app.state.subway_static_status == "ready"
        assert held(app.state).subway_stops == SUBWAY_STOPS
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_subway_refresh_warming_does_not_log_per_poll(client, cache, caplog):
    # The stops-absent warming path sets the cache 503 but must NOT log a warning:
    # it recurs every poll, so the only log is the single _set_static_status
    # transition, not per-poll spam.
    hold(
        app_module.app.state,
        subway_stops=None,
    )
    with caplog.at_level(logging.WARNING, logger=app_module.logger.name):
        await app_module._refresh_subways(app_module.app, client=None)
    assert cache["subways"]["error"]["status"] == 503
    assert not [r for r in caplog.records if "feed poll failed" in r.getMessage()]


async def test_railroad_static_warmup_loading_to_ready(monkeypatch):
    async def fake_load():
        return {
            "LIRR": {
                "stops": {"1": {"name": "Aville", "lat": 40.7, "lon": -74.0}},
                "trips": {"t1": {"route_id": "5", "shape_id": "s1"}},
                "shapes": {"s1": [[40.7, -74.0], [40.71, -74.01]]},
                "routes": {
                    "5": {
                        "long_name": "Montauk Branch",
                        "short_name": None,
                        "color": "00B2A9",
                        "text_color": "121212",
                    }
                },
            },
            "MNR": None,  # failed system -> None, GPS-only
        }

    held_generations.fake_load(monkeypatch, app_module.railroad_static, fake_load)
    app = _fake_app(railroad_static_status="loading")
    await app_module._warm_railroad_static(app)
    # A PARTIAL result still reaches ready, and R3 deliberately did not change that:
    # one system down is a real degraded state worth serving, because the surviving
    # system's stops still place its trains. Only the ALL-systems-None case became a
    # failed attempt (see the test below); this pins the boundary between them.
    assert app.state.railroad_static_status == "ready"  # ready even with a None system
    assert held(app.state).railroad_stops["LIRR"] == {
        "1": {"name": "Aville", "lat": 40.7, "lon": -74.0}
    }
    assert held(app.state).railroad_stops["MNR"] is None
    assert held(app.state).railroad_routes["LIRR"][0]["name"] == "Montauk Branch"
    assert held(app.state).railroad_routes["MNR"] == []


async def test_railroad_static_warmup_all_systems_none_is_failed_then_recovers(monkeypatch, caplog):
    # R3: a load where EVERY system came back None used to be marked ready and never
    # retried, so a boot-time outage that cleared a minute later stayed broken until
    # the next deploy. It is now a failed attempt that retries like any other.
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)  # caps every schedule rung
    gate = {"ok": False}
    healthy = {
        "LIRR": {
            "stops": {"1": {"name": "Aville", "lat": 40.7, "lon": -74.0}},
            "trips": {"t1": {"route_id": "5", "shape_id": "s1"}},
            "shapes": {"s1": [[40.7, -74.0], [40.71, -74.01]]},
            "routes": {
                "5": {
                    "long_name": "Montauk Branch",
                    "short_name": None,
                    "color": "00B2A9",
                    "text_color": "121212",
                }
            },
        },
        "MNR": None,
    }

    async def gated_load():
        return healthy if gate["ok"] else {"LIRR": None, "MNR": None}

    held_generations.fake_load(monkeypatch, app_module.railroad_static, gated_load)
    app = _fake_app(railroad_static_status="loading")
    with caplog.at_level(logging.WARNING, logger=app_module.logger.name):
        task = asyncio.create_task(app_module._warm_railroad_static(app))
        try:
            for _ in range(200):  # wait until the all-None attempt is marked failed
                if app.state.railroad_static_status == "failed":
                    break
                await asyncio.sleep(0.005)
            assert app.state.railroad_static_status == "failed"
            # A total failure must not publish empty state: nothing was assigned, so
            # the handlers keep reporting the failed group rather than serving blanks.
            assert getattr(held(app.state), "railroad_static", None) is None
            gate["ok"] = True  # the next retry loads
            for _ in range(200):
                if app.state.railroad_static_status == "ready":
                    break
                await asyncio.sleep(0.005)
            assert app.state.railroad_static_status == "ready"
            assert held(app.state).railroad_stops["LIRR"] == {
                "1": {"name": "Aville", "lat": 40.7, "lon": -74.0}
            }
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    # NO DOUBLE-LOGGING: many attempts failed while gated, but the transition-only
    # guard in _set_static_status (which every failure path reaches through the one
    # shared _fail_and_wait) logged the failure exactly once.
    failures = [r for r in caplog.records if "railroad_static_status failed" in r.getMessage()]
    assert len(failures) == 1


async def test_railroad_static_warmup_all_systems_parsed_but_empty_is_also_failed(monkeypatch):
    # The aggregate test is EMPTINESS, not None-ness, matching the PATH and ferry
    # empty-result paths. A system that downloaded and parsed but yielded ZERO stops
    # places no trains and would serve [] under a one-hour cache header, so it must
    # not be the thing that rescues the group from retrying just by being non-None.
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)

    async def parsed_but_empty():
        return {
            "LIRR": {"stops": {}, "trips": {}, "shapes": {}, "routes": {}},
            "MNR": None,
        }

    held_generations.fake_load(monkeypatch, app_module.railroad_static, parsed_but_empty)
    app = _fake_app(railroad_static_status="loading")
    task = asyncio.create_task(app_module._warm_railroad_static(app))
    try:
        for _ in range(200):
            if app.state.railroad_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.railroad_static_status == "failed"  # never settles as ready
        assert getattr(held(app.state), "railroad_static", None) is None
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# ---------------- warmup retry backoff schedule (R3) ----------------


def test_retry_delay_walks_the_schedule_then_holds_at_the_last_rung():
    # rand fixed at the midpoint, so jitter contributes exactly 1.0 and the rungs
    # themselves are what is asserted.
    def mid():
        return 0.5

    rungs = [warmups._retry_delay(attempt, rand=mid) for attempt in range(6)]
    assert rungs[:4] == list(app_module.STATIC_RETRY_SCHEDULE_S)
    assert rungs[0] == 15  # the first retry is 15s, not the old flat 300s
    # Past the end of the schedule it holds at the steady-state rung forever rather
    # than growing without bound.
    assert rungs[4] == rungs[5] == app_module.STATIC_RETRY_S


def test_retry_delay_jitter_stays_within_ten_percent():
    # The bounds are exact at the extremes of the injected source, so a stampede
    # across the four warmup tasks is broken up without the delay drifting far.
    assert warmups._retry_delay(0, rand=lambda: 0.0) == 15 * 0.9
    assert warmups._retry_delay(0, rand=lambda: 1.0) == pytest.approx(15 * 1.1)
    for attempt in range(6):
        nominal = min(
            app_module.STATIC_RETRY_SCHEDULE_S[min(attempt, 3)], app_module.STATIC_RETRY_S
        )
        sampled = warmups._retry_delay(attempt)  # the real random source
        assert 0.9 * nominal <= sampled <= 1.1 * nominal


def test_retry_delay_caps_every_rung_at_static_retry_s(monkeypatch):
    # STATIC_RETRY_S stays the single ceiling knob AND the documented monkeypatch
    # surface: shrinking it shrinks every rung, which is exactly what lets the
    # warmup state-machine tests above drive retries instantly.
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)
    for attempt in range(6):
        assert warmups._retry_delay(attempt, rand=lambda: 0.5) == 0.01


async def test_fail_and_wait_sleeps_the_delay_it_reported(monkeypatch):
    # _fail_and_wait must actually WAIT the delay it computed, and hand that same
    # delay to the status log: a version that recorded the failure but skipped (or
    # shortened) the sleep would turn a backoff into a hot loop against a dead
    # upstream, and one that logged a different number than it slept would be a
    # quieter lie. Capture both sides and assert they agree.
    slept = []
    reported = {}

    async def fake_sleep(seconds):
        slept.append(seconds)

    def fake_status(app, field, status, exc=None, retry_in_s=None):
        reported["status"] = status
        reported["retry_in_s"] = retry_in_s
        setattr(app.state, field, status)

    monkeypatch.setattr(warmups.asyncio, "sleep", fake_sleep)
    monkeypatch.setattr(warmups, "_set_static_status", fake_status)
    app = _fake_app(subway_static_status="loading")

    nxt = await warmups._fail_and_wait(app, "subway_static_status", RuntimeError("down"), 0)

    assert nxt == 1  # the attempt index advances, or the schedule never progresses
    assert len(slept) == 1
    assert reported["status"] == "failed"
    assert slept[0] == reported["retry_in_s"]  # slept exactly what it announced
    assert 0.9 * 15 <= slept[0] <= 1.1 * 15  # and that is the first rung


@pytest.mark.parametrize(
    ("warm", "field", "patch"),
    [
        ("_warm_subway_static", "subway_static_status", "subway_raise"),
        ("_warm_railroad_static", "railroad_static_status", "railroad_raise"),
        ("_warm_railroad_static", "railroad_static_status", "railroad_empty"),
        ("_warm_path_static", "path_static_status", "path_raise"),
        ("_warm_path_static", "path_static_status", "path_empty"),
        ("_warm_ferry_static", "ferry_static_status", "ferry_raise"),
        ("_warm_ferry_static", "ferry_static_status", "ferry_empty"),
        ("_warm_njt_static", "njt_static_status", "njt_raise"),
        ("_warm_njt_static", "njt_static_status", "njt_empty"),
    ],
)
async def test_every_warmup_failure_path_advances_the_schedule(monkeypatch, warm, field, patch):
    # EVERY failure path must thread the attempt counter through _fail_and_wait, or
    # that path silently pins itself to the first rung and retries every 15s forever
    # against a dead upstream. This covers all nine: each of the five groups' raise
    # path, plus the empty-result path that PATH, ferry, NJT, and (since R3) railroad
    # each add. A path that forgot to reassign `attempt` shows up here as a repeated
    # first rung instead of a rising one.
    attempts = []
    real_delay = warmups._retry_delay

    def recording(attempt, rand=None):
        attempts.append(attempt)
        return 0.0 if len(attempts) < 4 else real_delay(attempt, rand=lambda: 0.5)

    monkeypatch.setattr(warmups, "_retry_delay", recording)

    async def raiser():
        raise RuntimeError("down")

    async def empty_dict():
        return {}

    async def railroad_empty():
        return {"LIRR": None, "MNR": None}

    async def njt_none():
        # NJ Transit's loader returns its generation, or None for a failed load (Release 2,
        # Step 1), where the other single-system loaders return an empty dict.
        return None

    if patch == "subway_raise":
        held_generations.fake_subway_stops(monkeypatch, raiser)
    elif patch == "railroad_raise":
        held_generations.fake_load(monkeypatch, app_module.railroad_static, raiser)
    elif patch == "railroad_empty":
        held_generations.fake_load(monkeypatch, app_module.railroad_static, railroad_empty)
    elif patch == "path_raise":
        held_generations.fake_load(monkeypatch, app_module.path_static, raiser)
    elif patch == "path_empty":
        held_generations.fake_load(monkeypatch, app_module.path_static, empty_dict)
    elif patch == "ferry_raise":
        held_generations.fake_load(monkeypatch, app_module.ferry_static, raiser)
    elif patch == "ferry_empty":
        held_generations.fake_load(monkeypatch, app_module.ferry_static, empty_dict)
    elif patch.startswith("njt_"):
        # Credentials first, or the warmup takes its not-configured short circuit
        # and never reaches the retry loop this test is about. configure_njt is the
        # opt-in to conftest's session-wide credential scrub.
        configure_njt(monkeypatch)
        monkeypatch.setattr(
            app_module.njt_static,
            "load_njt_static",
            raiser if patch == "njt_raise" else njt_none,
        )

    app = _fake_app(**{field: "loading"})
    task = asyncio.create_task(getattr(app_module, warm)(app))
    try:
        for _ in range(400):  # let it fail several times over
            if len(attempts) >= 4:
                break
            await asyncio.sleep(0.005)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    # Strictly increasing from zero: this path walks the schedule rather than
    # resetting to (or sticking on) the first rung.
    assert attempts[:4] == [0, 1, 2, 3]


async def test_escalating_to_a_longer_rung_logs_once_per_step(monkeypatch, caplog):
    # The transition-only status log fires once, naming the FIRST rung, so without
    # this the log would claim a 15s cadence for an outage that has settled onto the
    # 300s one. Each escalation logs exactly once (bounded by the schedule length),
    # and jitter alone never logs.
    # Sleep is stubbed out rather than the delay, so _retry_delay and _rung both run
    # for real and the NUMBER each line reports is exercised, not just how many lines
    # there are. Jitter is dropped (delay == the exact rung) so the reported cadence
    # can be asserted verbatim: a version that interpolated the previous rung, or the
    # uncapped schedule entry, would still emit the right COUNT of lines and only a
    # text assertion catches it. monkeypatch undoes both at teardown.
    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(warmups.asyncio, "sleep", _no_sleep)
    monkeypatch.setattr(warmups, "_retry_delay", lambda attempt, rand=None: warmups._rung(attempt))
    app = _fake_app(subway_static_status="loading")
    with caplog.at_level(logging.WARNING, logger=app_module.logger.name):
        for attempt in range(6):
            await warmups._fail_and_wait(app, "subway_static_status", RuntimeError("down"), attempt)

    transitions = [r for r in caplog.records if "failed to load" in r.getMessage()]
    escalations = [r for r in caplog.records if "backing off" in r.getMessage()]
    assert len(transitions) == 1  # still exactly one transition line, as before
    # The transition names the FIRST rung, which is the whole reason the escalations
    # have to exist.
    first_rung = app_module.STATIC_RETRY_SCHEDULE_S[0]
    assert f"retrying in {first_rung:.0f}s" in transitions[0].getMessage()
    # One escalation per step up, each naming the rung it just moved TO; attempts 4
    # and 5 sit on the same final rung and stay silent, so this cannot become spam.
    assert [r.getMessage() for r in escalations] == [
        f"subway_static_status still failing (down); backing off, next retry in {rung:.0f}s"
        for rung in app_module.STATIC_RETRY_SCHEDULE_S[1:]
    ]


def test_failure_log_never_reports_an_empty_reason():
    # str(TimeoutError()) is "", and the R2 attempt deadline raises exactly that, so
    # a naive "%s" would log "failed to load ()" and name no cause for the single
    # most interesting failure. Every exception must describe itself.
    assert warmups._describe(TimeoutError()) == "TimeoutError"
    assert warmups._describe(RuntimeError("boom")) == "boom"
    assert warmups._describe(None) == "unknown"


async def test_static_warmup_retries_land_inside_the_healthcheck_window(monkeypatch):
    # THE COLD-START COLLISION THIS PINS: railway.json sets healthcheckTimeout, and
    # the retry interval used to be a FLAT STATIC_RETRY_S equal to it. A transient
    # first-attempt failure therefore got its next attempt only at the very edge of
    # the deployment window, i.e. no real second chance inside it. The schedule's
    # early rungs must fit two more attempts comfortably inside that window.
    #
    # The window is READ FROM railway.json rather than hardcoded, so this guards the
    # coupling in BOTH directions the README documents: lengthening the early rungs
    # fails here, and so does lowering healthcheckTimeout underneath them.
    railway = json.loads((Path(__file__).resolve().parents[2] / "railway.json").read_text())
    HEALTHCHECK_TIMEOUT_S = railway["deploy"]["healthcheckTimeout"]
    real_delay = warmups._retry_delay
    delays = []

    def recording(attempt, rand=None):
        # Compute the REAL scheduled delay (jitter pinned mid-range so the assertion
        # is exact), record it, then return 0 so the wait is simulated, not slept.
        delay = real_delay(attempt, rand=lambda: 0.5)
        delays.append(delay)
        return 0.0

    monkeypatch.setattr(warmups, "_retry_delay", recording)
    calls = {"n": 0}

    async def flaky_stops():
        calls["n"] += 1
        if calls["n"] <= 2:  # two transient cold-start failures, then healthy
            raise RuntimeError("cold-start blip")
        return SUBWAY_STOPS

    held_generations.fake_subway_stops(monkeypatch, flaky_stops)
    monkeypatch.setattr(app_module, "load_subway_route_shapes", lambda _archive: [])
    monkeypatch.setattr(app_module, "load_subway_stations", lambda _archive: {})
    monkeypatch.setattr(app_module, "load_subway_station_routes", lambda _archive: {})  # hermetic
    monkeypatch.setattr(
        app_module, "load_subway_station_complexes", lambda _archive: {}
    )  # hermetic
    app = _fake_app(subway_static_status="loading")
    await app_module._warm_subway_static(app)  # terminates: the third attempt loads

    assert app.state.subway_static_status == "ready"
    assert delays == [15, 30]  # the first two rungs, not two flat 300s waits
    # Both retries started, and the group reached ready, well inside the window the
    # old flat interval only just reached with its FIRST retry.
    assert sum(delays) <= HEALTHCHECK_TIMEOUT_S / 2


async def test_path_static_warmup_loading_to_ready(monkeypatch):
    async def fake_load():
        return PATH_STATIC_DATA

    held_generations.fake_load(monkeypatch, app_module.path_static, fake_load)
    app = _fake_app(path_static_status="loading")
    await app_module._warm_path_static(app)
    assert app.state.path_static_status == "ready"
    assert held(app.state).path_stops == PATH_STATIC_DATA["stops"]
    assert held(app.state).path_static["child_to_parent"] == {"781718": "26733", "781750": "26734"}
    assert held(app.state).path_routes[0]["id"] == "862"
    assert held(app.state).path_routes[0]["color"] == "d93a30"
    # The 13d successor relation, built from stop_times with the child ids
    # resolved to the parent stations the realtime bridge uses.
    assert held(app.state).path_station_order == {("862", "0"): ["26734", "26733"]}


async def test_path_static_warmup_empty_result_is_failed_then_recovers(monkeypatch):
    # load_path_static is lenient ({} on failure, no exception), and PATH is a
    # single system: an empty result must drive the FAILED state (unlike the
    # railroad group, which reaches ready with a None system) so the endpoints
    # keep serving the no-cache empty until a retry brings real data.
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)
    gate = {"ok": False}

    async def gated_load():
        return PATH_STATIC_DATA if gate["ok"] else {}

    held_generations.fake_load(monkeypatch, app_module.path_static, gated_load)
    app = _fake_app(path_static_status="loading")
    task = asyncio.create_task(app_module._warm_path_static(app))
    try:
        for _ in range(200):  # wait until the empty attempt has failed
            if app.state.path_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.path_static_status == "failed"
        gate["ok"] = True  # let the next retry succeed
        for _ in range(200):
            if app.state.path_static_status == "ready":
                break
            await asyncio.sleep(0.005)
        assert app.state.path_static_status == "ready"
        assert held(app.state).path_stops == PATH_STATIC_DATA["stops"]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_ferry_static_warmup_loading_to_ready(monkeypatch):
    async def fake_load():
        return FERRY_STATIC_DATA

    held_generations.fake_load(monkeypatch, app_module.ferry_static, fake_load)
    app = _fake_app(ferry_static_status="loading")
    await app_module._warm_ferry_static(app)
    assert app.state.ferry_static_status == "ready"
    assert held(app.state).ferry_stops == FERRY_STATIC_DATA["stops"]
    # The full tables (including the trip -> route map 14b joins against) stay
    # on app.state for the later phase to consume without re-parsing.
    assert held(app.state).ferry_static["trips"]["f1"]["route_id"] == "ER"
    assert held(app.state).ferry_routes[0]["id"] == "ER"
    assert held(app.state).ferry_routes[0]["color"] == "00839C"


async def test_ferry_static_warmup_empty_result_is_failed_then_recovers(monkeypatch):
    # Single-system, same as PATH: an empty load drives FAILED (endpoints serve
    # no-cache []), and a later retry with data recovers to READY.
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)
    gate = {"ok": False}

    async def gated_load():
        return FERRY_STATIC_DATA if gate["ok"] else {}

    held_generations.fake_load(monkeypatch, app_module.ferry_static, gated_load)
    app = _fake_app(ferry_static_status="loading")
    task = asyncio.create_task(app_module._warm_ferry_static(app))
    try:
        for _ in range(200):
            if app.state.ferry_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.ferry_static_status == "failed"
        gate["ok"] = True
        for _ in range(200):
            if app.state.ferry_static_status == "ready":
                break
            await asyncio.sleep(0.005)
        assert app.state.ferry_static_status == "ready"
        assert held(app.state).ferry_stops == FERRY_STATIC_DATA["stops"]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


def test_set_static_status_logs_once_per_transition(caplog):
    app = _fake_app(subway_static_status="loading")
    with caplog.at_level(logging.INFO, logger=app_module.logger.name):
        app_module._set_static_status(app, "subway_static_status", "ready")
        app_module._set_static_status(app, "subway_static_status", "ready")  # no transition
    assert app.state.subway_static_status == "ready"
    ready_logs = [r for r in caplog.records if "ready" in r.getMessage()]
    assert len(ready_logs) == 1  # logged on the transition only, not the repeat


# ---------------- static endpoints while warming ----------------


async def test_subway_stops_503_while_loading(client):
    hold(
        app_module.app.state,
        subway_static_status="loading",
    )
    res = await client.get("/api/subway-stops")
    assert res.status_code == 503
    assert "loading" in res.json()["detail"].lower()


async def test_subway_stops_no_cache_empty_when_failed(client):
    # A failed load serves [] but with no-cache, so a browser does not pin the
    # empty for an hour and a later retry success is picked up.
    hold(
        app_module.app.state,
        subway_static_status="failed",
        subway_stations={"A01": {"name": "Alpha", "lat": 40.7, "lon": -74.0}},
    )
    res = await client.get("/api/subway-stops")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


async def test_railroad_routes_503_while_loading(client):
    hold(
        app_module.app.state,
        railroad_static_status="loading",
    )
    res = await client.get("/api/railroad-routes")
    assert res.status_code == 503
    assert "loading" in res.json()["detail"].lower()


async def test_railroad_routes_no_cache_empty_when_failed(client):
    hold(
        app_module.app.state,
        railroad_static_status="failed",
        railroad_routes={},
    )
    res = await client.get("/api/railroad-routes")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


# ---------------- poller warming detail + healthz while warming ----------------


async def test_subway_refresh_notes_warming_503_while_static_loading(client, cache):
    # Static not ready: the poller notes a 503 whose detail no longer claims a
    # restart is needed (the warmup retries automatically).
    hold(
        app_module.app.state,
        subway_stops=None,
    )
    await app_module._refresh_subways(app_module.app, client=None)
    err = cache["subways"]["error"]
    assert err["status"] == 503
    assert "loading" in err["detail"].lower()
    assert "restart" not in err["detail"].lower()


async def test_healthz_not_degraded_while_static_loading(client, healthz_env):
    _fresh(healthz_env["buses"])  # a fresh feed keeps it up
    hold(
        app_module.app.state,
        subway_static_status="loading",  # cold-start warmup
    )
    res = await client.get("/healthz")
    assert res.status_code == 200  # loading is not a degraded reason


async def test_healthz_degraded_on_failed_subway_static_and_recovers(client, healthz_env):
    _fresh(healthz_env["buses"])
    hold(
        app_module.app.state,
        subway_static_status="failed",
    )
    res = await client.get("/healthz")
    assert res.status_code == 503
    assert any("subway static" in r for r in res.json()["reasons"])
    # A retry succeeding clears the reason.
    hold(
        app_module.app.state,
        subway_static_status="ready",
    )
    res = await client.get("/healthz")
    assert res.status_code == 200


async def test_healthz_lenient_on_failed_railroad_static(client, healthz_env):
    # Railroad static failure degrades to GPS-only, NOT a healthz reason.
    _fresh(healthz_env["buses"])
    hold(
        app_module.app.state,
        railroad_static_status="failed",
    )
    res = await client.get("/healthz")
    assert res.status_code == 200


async def test_healthz_ignores_failed_alerts(client, healthz_env):
    # The alerts feed is decorative: a failed alert poll must NOT fail the probe.
    _fresh(healthz_env["buses"])
    app_module.app.state.alerts_cache = app_module._fresh_alerts_entry()
    app_module._note_failure(app_module.app.state.alerts_cache, 502, "all alert feeds down")
    res = await client.get("/healthz")
    assert res.status_code == 200


# ---------------- /api/alerts ----------------

ALERT = {
    "id": "lmm:alert:1",
    "system": "MNR",
    "header": "Delays on the Harlem Line",
    "description": None,
    "effect": "SIGNIFICANT_DELAYS",
    "cause": "MAINTENANCE",
    "routes": ["1"],
    "stops": ["16"],
    "starts_at": 1000.0,
    "ends_at": None,
    **_PAIR,
}
# THE SAME ALERT AFTER A FAILED POLL CARRIED IT FORWARD. An alert is never derived, so
# `retained` is the only provenance it can take other than `reported`. The retention
# merge stamps it on a COPY, so the cached row a previous response already serialized
# is never relabelled underneath whoever is holding it.
RETAINED_ALERT = {**ALERT, "provenance": "retained"}


@pytest.fixture
def alerts_cache():
    app_module.app.state.alerts_cache = app_module._fresh_alerts_entry()
    return app_module.app.state.alerts_cache


async def test_unconfigured_njt_is_absent_from_the_alert_health_map(client, alerts_cache):
    """The direct statement of what the two envelope tests below merely reflect.

    An unconfigured NJ Transit is NOT SEEDED at all, rather than seeded and left
    permanently unfresh. Seeded-but-never-fresh is what makes degraded_systems
    dishonest: "njt" would sit in it forever on every deployment that does not run
    NJ Transit, and the monitor's production:alerts check reads exactly that list.
    An unconfigured system is not a degraded one.
    """
    assert "njt" in feeds.ALERT_FEED_URLS, "the feed exists in the table"
    assert "njt" not in alerts_cache["health"], "but this process does not poll it"
    alerts_cache.update(alerts=[], fetched_at=1000.0)  # past the warming 503
    res = await client.get("/api/alerts")
    assert "njt" not in res.json()["systems"], "and it never reaches a rider-facing block"


async def test_alerts_served_from_seeded_index(client, alerts_cache):
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1, suppressed=2)
    res = await client.get("/api/alerts")
    assert res.status_code == 200
    body = res.json()
    assert body.pop("served_at") >= 1000.0  # R1: stamped at response build
    # Every alert system is present from the seeded health map, even before a poll.
    assert body == {
        "fetched_at": 1000.0,
        "feed_timestamp": None,
        "alerts": [ALERT],
        "systems": {
            # routes is null on the alerts blocks: route coverage is the SUBWAY's
            # join key (its trains name no system), and an alert already names its own.
            s: {
                "fetched_at": None,
                # 6.1: the per-system content clock, null here for the same reason
                # fetched_at is, because nothing has polled.
                "feed_timestamp": None,
                "ok": True,
                "retained_since": None,
                "routes": None,
                # 6.3: no position ladder on an alert feed, so no counts.
                "positions": None,
            }
            # THE ACTIVE SET, not the full table: this test environment has no NJ
            # Transit credentials, so "njt" is never seeded and never appears here.
            # test_unconfigured_njt_is_absent_from_the_alert_health_map is the
            # direct statement of that; this is the envelope shape that follows.
            for s in feeds.active_alert_feeds()
        },
    }
    assert res.headers.get("cache-control") == "no-store"


async def test_alerts_empty_index_is_empty_list_not_error(client, alerts_cache):
    # A poll that decoded zero active alerts serves an empty list, not a 503/500.
    alerts_cache.update(alerts=[], fetched_at=1000.0, active=0, suppressed=0)
    res = await client.get("/api/alerts")
    assert res.status_code == 200
    body = res.json()
    assert body.pop("served_at") >= 1000.0
    assert body == {
        "fetched_at": 1000.0,
        "feed_timestamp": None,
        "alerts": [],
        "systems": {
            # routes is null on the alerts blocks: route coverage is the SUBWAY's
            # join key (its trains name no system), and an alert already names its own.
            s: {
                "fetched_at": None,
                # 6.1: the per-system content clock, null here for the same reason
                # fetched_at is, because nothing has polled.
                "feed_timestamp": None,
                "ok": True,
                "retained_since": None,
                "routes": None,
                # 6.3: no position ladder on an alert feed, so no counts.
                "positions": None,
            }
            # THE ACTIVE SET, not the full table: this test environment has no NJ
            # Transit credentials, so "njt" is never seeded and never appears here.
            # test_unconfigured_njt_is_absent_from_the_alert_health_map is the
            # direct statement of that; this is the envelope shape that follows.
            for s in feeds.active_alert_feeds()
        },
    }


async def test_alerts_warming_before_first_poll_returns_503(client, alerts_cache):
    res = await client.get("/api/alerts")  # index None, no error yet
    assert res.status_code == 503
    assert "warming up" in res.json()["detail"]


async def test_alerts_failed_poll_keeps_last_known(client, alerts_cache, monkeypatch):
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1, suppressed=2)

    async def boom(client_arg, **_kwargs):
        raise RuntimeError("All alert feeds failed: every feed timed out")

    monkeypatch.setattr(app_module, "fetch_service_alerts", boom)
    await app_module._refresh_alerts(app_module.app, client=None)
    # Last-known index and fetched_at kept; the error is recorded but not served
    # while the index is filled.
    assert alerts_cache["alerts"] == [RETAINED_ALERT]
    assert alerts_cache["fetched_at"] == 1000.0
    assert alerts_cache["error"]["status"] == 502
    res = await client.get("/api/alerts")
    assert res.status_code == 200
    assert res.json()["alerts"] == [RETAINED_ALERT]


async def test_alerts_successful_poll_replaces_index(client, alerts_cache, monkeypatch):
    async def ok(client_arg, **_kwargs):
        # decoded alerts, suppressed count, one failed feed and why, none served empty
        return feeds.AlertsFetch([ALERT], 3, {"bus": "connect error"}, [])

    monkeypatch.setattr(app_module, "fetch_service_alerts", ok)
    await app_module._refresh_alerts(app_module.app, client=None)
    assert alerts_cache["alerts"] == [ALERT]
    assert alerts_cache["active"] == 1
    assert alerts_cache["suppressed"] == 3
    assert alerts_cache["error"] is None  # a partial failure is still a successful poll
    assert alerts_cache["fetched_at"] is not None


async def test_status_reports_alerts(client, status_env, alerts_cache):
    alerts_cache.update(alerts=[ALERT], fetched_at=time.time() - 10, active=1, suppressed=4)
    res = await client.get("/api/status")
    assert res.status_code == 200
    alerts_status = res.json()["alerts"]
    assert alerts_status["active"] == 1
    assert alerts_status["suppressed_planned"] == 4
    assert alerts_status["last_error"] is None
    assert 9 <= alerts_status["age_s"] <= 20


# ---------------- alert retention across a partial feed outage ----------------

SUBWAY_ALERT = {**ALERT, "id": "subway:1", "system": "subway"}


async def test_alerts_partial_failure_retains_down_system(client, alerts_cache, monkeypatch):
    # Prior poll carried a subway and an MNR alert, both systems fresh.
    alerts_cache.update(alerts=[SUBWAY_ALERT, ALERT], fetched_at=1000.0, active=2, suppressed=0)
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    fresh_subway = {**SUBWAY_ALERT, "id": "subway:2"}

    async def partial(client_arg, **_kwargs):
        # subway decoded, MNR down this poll
        return feeds.AlertsFetch([fresh_subway], 0, {"MNR": "HTTP 502"}, [])

    monkeypatch.setattr(app_module, "fetch_service_alerts", partial)
    await app_module._refresh_alerts(app_module.app, client=None)

    # The served index keeps the down system's alert (retained) alongside the fresh
    # subway one, instead of silently dropping MNR the way the old wholesale replace did.
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:2", ALERT["id"]}
    assert alerts_cache["active"] == 2
    assert alerts_cache["error"] is None  # a partial failure is still a successful poll
    assert alerts_cache["health"]["MNR"]["retained_since"] is not None
    assert alerts_cache["health"]["MNR"]["last_error"]["status"] == 502
    assert alerts_cache["health"]["subway"]["retained_since"] is None
    assert alerts_cache["health"]["subway"]["last_error"] is None

    res = await client.get("/api/status")
    alerts_status = res.json()["alerts"]
    assert alerts_status["degraded_systems"] == ["MNR"]
    assert alerts_status["systems"]["MNR"]["retained_since"] is not None
    assert alerts_status["systems"]["subway"]["last_error"] is None


async def test_alerts_ferry_feed_failure_marks_ferry_degraded(client, alerts_cache, monkeypatch):
    # The PR 51 per-system retention machinery, exercised with the FIFTH key: a ferry
    # alert-feed failure retains ferry's alert and marks ferry degraded, while the MTA
    # systems (here subway) stay fresh. Adding "ferry" to ALERT_FEED_URLS needed no
    # retention change; this proves the generic machinery extends to it, and is the
    # safety net named in the design (a ferry decode/fetch failure surfaces in
    # degraded_systems rather than breaking the poll).
    ferry_alert = {**ALERT, "id": "ferry:1", "system": "ferry"}
    alerts_cache.update(
        alerts=[SUBWAY_ALERT, ferry_alert], fetched_at=1000.0, active=2, suppressed=0
    )
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    fresh_subway = {**SUBWAY_ALERT, "id": "subway:2"}

    async def partial(client_arg, **_kwargs):
        # MTA decoded, ferry down this poll
        return feeds.AlertsFetch([fresh_subway], 0, {"ferry": "connect error"}, [])

    monkeypatch.setattr(app_module, "fetch_service_alerts", partial)
    await app_module._refresh_alerts(app_module.app, client=None)

    # Ferry's alert is carried forward (not silently dropped); the MTA system is fresh.
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:2", "ferry:1"}
    assert alerts_cache["error"] is None  # a partial failure is still a successful poll
    assert alerts_cache["health"]["ferry"]["retained_since"] is not None
    assert alerts_cache["health"]["ferry"]["last_error"]["status"] == 502
    assert alerts_cache["health"]["subway"]["retained_since"] is None
    assert alerts_cache["health"]["subway"]["last_error"] is None

    res = await client.get("/api/status")
    alerts_status = res.json()["alerts"]
    assert alerts_status["degraded_systems"] == ["ferry"]
    assert alerts_status["systems"]["ferry"]["retained_since"] is not None


async def test_alerts_recovery_clears_retention(client, alerts_cache, monkeypatch):
    # MNR is currently retained from a prior outage.
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1, suppressed=0)
    alerts_cache["health"]["MNR"]["retained_since"] = 900.0
    alerts_cache["health"]["MNR"]["last_error"] = {"status": 502, "detail": "was down"}

    fresh_mnr = {**ALERT, "id": "lmm:alert:2"}

    async def recovered(client_arg, **_kwargs):
        return feeds.AlertsFetch([fresh_mnr], 0, {}, [])  # every feed decoded this poll

    monkeypatch.setattr(app_module, "fetch_service_alerts", recovered)
    await app_module._refresh_alerts(app_module.app, client=None)
    # Fresh MNR replaces the retained one, and the retention/error state clears.
    assert {a["id"] for a in alerts_cache["alerts"]} == {"lmm:alert:2"}
    assert alerts_cache["health"]["MNR"]["retained_since"] is None
    assert alerts_cache["health"]["MNR"]["last_error"] is None
    res = await client.get("/api/status")
    assert res.json()["alerts"]["degraded_systems"] == []


async def test_alerts_all_failed_keeps_a_live_alert_and_its_last_decode_time(
    client, alerts_cache, monkeypatch
):
    # C1 REWROTE THIS TEST. It used to assert the all-failed path left per-system
    # health UNTOUCHED, which was the finding: the frozen map kept reporting the last
    # happy value while every feed was down. Health is now rewritten. What must still
    # hold is the rest of the cache contract: a live (open-ended) alert survives, and
    # fresh_at keeps the LAST DECODE time rather than advancing, so an operator can
    # see how long the system has actually been dark.
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1, suppressed=7)
    alerts_cache["health"]["subway"]["fresh_at"] = 500.0

    async def boom(client_arg, **_kwargs):
        raise RuntimeError("All alert feeds failed: every feed timed out")

    monkeypatch.setattr(app_module, "fetch_service_alerts", boom)
    await app_module._refresh_alerts(app_module.app, client=None)
    assert alerts_cache["alerts"] == [RETAINED_ALERT]  # open-ended: nothing to expire
    assert alerts_cache["error"]["status"] == 502
    assert alerts_cache["health"]["subway"]["fresh_at"] == 500.0  # NOT advanced
    assert alerts_cache["fetched_at"] == 1000.0  # last poll that decoded
    assert alerts_cache["suppressed"] == 7  # describes that same last decode


# ---------------- C1: a total outage no longer freezes the index ----------------
# The finding, verified end to end: the all-failed path used to return before any
# merge, so the index was BYTE-FROZEN. Alerts that expired mid-outage stayed visible,
# the retention cap never fired, and per-system health kept its last happy value while
# /api/alerts served all of it as a 200 with a fresh served_at. These pin each half.

# MNR ends at 2000; subway is open-ended. Both are live at now=1500, and only the MNR
# one has expired by now=2500.
MNR_ENDING_ALERT = {**ALERT, "id": "mnr:ending", "system": "MNR", "ends_at": 2000.0}
SUBWAY_OPEN_ALERT = {**ALERT, "id": "subway:open", "system": "subway", "ends_at": None}


async def _total_outage_poll(monkeypatch, now):
    async def boom(client_arg, **_kwargs):
        raise RuntimeError("All alert feeds failed: every feed timed out")

    monkeypatch.setattr(app_module, "fetch_service_alerts", boom)
    monkeypatch.setattr(app_module.time, "time", lambda: now)
    await app_module._refresh_alerts(app_module.app, client=None)


async def test_alerts_expiring_during_a_total_outage_drops_from_the_index(
    client, alerts_cache, monkeypatch
):
    alerts_cache.update(
        alerts=[MNR_ENDING_ALERT, SUBWAY_OPEN_ALERT], fetched_at=1000.0, active=2, suppressed=0
    )
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    # Mid-outage but before the MNR alert's ends_at: both still served.
    await _total_outage_poll(monkeypatch, 1500.0)
    assert {a["id"] for a in alerts_cache["alerts"]} == {"mnr:ending", "subway:open"}

    # The outage PERSISTS across the alert's own end time. The expired one drops even
    # though no feed has decoded since; the open-ended one stays.
    await _total_outage_poll(monkeypatch, 2500.0)
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:open"}
    assert alerts_cache["active"] == 1
    # Still a failed poll throughout: the index shrank, it was not refreshed.
    assert alerts_cache["error"]["status"] == 502
    assert alerts_cache["fetched_at"] == 1000.0
    # And the rider-facing endpoint serves the SHRUNKEN index, not the frozen one.
    res = await client.get("/api/alerts")
    assert res.status_code == 200
    assert [a["id"] for a in res.json()["alerts"]] == ["subway:open"]


async def test_alerts_retention_cap_fires_during_a_total_outage(alerts_cache, monkeypatch):
    # The cap is the ONLY thing that can ever clear an open-ended alert, and it could
    # not fire at all while the all-failed path returned early: a systemwide alert
    # would have been served forever behind a permanently dead feed.
    cap = float(app_module.ALERT_RETENTION_MAX_S)
    alerts_cache.update(alerts=[SUBWAY_OPEN_ALERT], fetched_at=1000.0, active=1, suppressed=0)
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    await _total_outage_poll(monkeypatch, 1000.0)  # outage begins: retention starts
    assert alerts_cache["health"]["subway"]["retained_since"] == 1000.0
    await _total_outage_poll(monkeypatch, 1000.0 + cap - 1)  # just under: still served
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:open"}
    await _total_outage_poll(monkeypatch, 1000.0 + cap)  # at the cap: dropped
    assert alerts_cache["alerts"] == []
    assert alerts_cache["health"]["subway"]["retained_since"] is None
    assert alerts_cache["health"]["subway"]["last_error"]["status"] == 502  # still degraded


async def test_alerts_total_outage_reports_every_system_degraded(
    client, status_env, alerts_cache, monkeypatch
):
    # THE BLIND SPOT R4 HAD TO WORK AROUND, closed at the source. Cross-reference:
    # test_contract_monitor.test_production_total_alerts_outage_is_fail_not_pass
    # exists because this map used to read fully healthy during a total outage, which
    # forced the monitor to consult the POLL age first to notice anything was wrong.
    # The monitor keeps that check (defence in depth, and it catches a frozen poller
    # too), but degraded_systems is now truthful here on its own.
    alerts_cache.update(alerts=[SUBWAY_OPEN_ALERT], fetched_at=1000.0, active=1, suppressed=0)
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    await _total_outage_poll(monkeypatch, 1200.0)
    systems = set(alerts_cache["health"])
    assert {s for s, h in alerts_cache["health"].items() if h["retained_since"] == 1200.0} == {
        "subway"  # only the system with alerts to carry records a retention clock
    }
    res = await client.get("/api/status")
    alerts_status = res.json()["alerts"]
    assert set(alerts_status["degraded_systems"]) == systems  # every feed, not none
    assert alerts_status["last_error"]["status"] == 502


async def test_alerts_deadline_timeout_takes_the_same_outage_path_as_an_all_failed_poll(
    client, status_env, alerts_cache, monkeypatch
):
    # REVIEW FIX. A trickling feed that outruns REFRESH_DEADLINE_S is the shape that
    # deadline exists to catch, and it used to be handled OUTSIDE _refresh_alerts by
    # _bounded_refresh, which can only record the error. So the most likely total
    # outage in production skipped every bit of machinery above: the index stayed
    # byte-frozen, expired alerts kept being served, the retention cap never fired,
    # and degraded_systems still read empty. A timeout must be indistinguishable from
    # an all-feeds-failed poll to everything downstream.
    import pollers

    monkeypatch.setattr(pollers, "REFRESH_DEADLINE_S", 0.05)
    alerts_cache.update(
        alerts=[MNR_ENDING_ALERT, SUBWAY_OPEN_ALERT], fetched_at=1000.0, active=2, suppressed=0
    )
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    async def trickle(client_arg, **_kwargs):
        await asyncio.sleep(10)  # never lands inside the deadline

    monkeypatch.setattr(app_module, "fetch_service_alerts", trickle)
    # Past the MNR alert's ends_at (2000), so the re-filter has something to drop.
    monkeypatch.setattr(app_module.time, "time", lambda: 2500.0)
    await app_module._refresh_alerts(app_module.app, client=None)

    assert alerts_cache["error"]["status"] == 504  # still reported as a deadline
    assert "deadline" in alerts_cache["error"]["detail"]
    assert alerts_cache["fetched_at"] == 1000.0  # last poll that decoded
    # ...and now the outage machinery actually ran:
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:open"}  # expired dropped
    assert alerts_cache["active"] == 1
    res = await client.get("/api/status")
    assert set(res.json()["alerts"]["degraded_systems"]) == set(alerts_cache["health"])


async def test_one_slow_alert_feed_does_not_fail_the_other_four(monkeypatch):
    # REVIEW FIX, and this was a REGRESSION the first review round introduced. Bounding
    # the whole fetch meant one trickling feed cancelled the four responses that had
    # already landed, so the caller saw only a timeout and marked every system failed:
    # four healthy feeds' alerts went into retention and were deleted half an hour
    # later, and /api/status blamed five phantom upstream outages instead of the one
    # slow feed. The deadline is now PER FEED, so a slow feed is an ordinary per-feed
    # failure and the rest of the poll succeeds. Exercises the real
    # fetch_service_alerts, not a stub, since the defect lived in its gather.
    from google.transit import gtfs_realtime_pb2 as pb

    monkeypatch.setattr(feeds.alerts, "ALERT_FEED_DEADLINE_S", 0.05)

    empty_feed = pb.FeedMessage()
    empty_feed.header.gtfs_realtime_version = "2.0"
    body = empty_feed.SerializeToString()

    class _Resp:
        content = body

        def raise_for_status(self):
            return None

    class SlowSubwayClient:
        async def get(self, url, **kwargs):
            if "subway" in url:
                await asyncio.sleep(10)  # never lands inside the per-feed deadline
            return _Resp()

    fetched = await feeds.fetch_service_alerts(SlowSubwayClient())
    # The four healthy feeds decoded; ONLY the slow one is reported failed, and it
    # carries the deadline as its reason rather than a shared marker.
    assert list(fetched.failed) == ["subway"]
    assert "no response within" in fetched.failed["subway"]
    assert fetched.suppressed == 0
    assert fetched.alerts == []


async def test_a_timed_out_alert_feed_records_a_readable_reason(monkeypatch):
    # str(TimeoutError()) is the EMPTY STRING, so without an explicit description a
    # timed-out feed would be logged and recorded with no cause at all (the same trap
    # R3 hit on the warmup path).
    detail = feeds.alerts._describe_feed_error(TimeoutError())
    assert detail and "no response within" in detail
    # A CLASSIFIED upstream failure publishes its message, and one with an empty
    # str() still names its type rather than recording nothing at all.
    assert feeds.alerts._describe_feed_error(httpx.ConnectError("boom")) == "boom"
    assert feeds.alerts._describe_feed_error(httpx.ConnectError("")) == "ConnectError"
    # An UNCLASSIFIED one names its type and nothing else. It used to publish
    # str(exc), which was harmless while this string was only logged and replaced by
    # a fixed marker on /api/status, and stopped being harmless when the poller
    # began recording it per system on that public response.
    assert feeds.alerts._describe_feed_error(RuntimeError()) == (
        "internal error fetching this feed (RuntimeError)"
    )
    assert feeds.alerts._describe_feed_error(RuntimeError("boom")) == (
        "internal error fetching this feed (RuntimeError)"
    )


async def test_alerts_never_filled_outage_still_reports_every_system_degraded(
    client, status_env, alerts_cache, monkeypatch
):
    # REVIEW FIX. The never-filled guard skipped the health write along with the index
    # write, so a process that STARTED while every feed was down reported five
    # perfectly healthy systems: degraded_systems [] and every last_error null, for as
    # long as the outage lasted. That is the same "looks healthy while nothing works"
    # this change exists to remove, just at boot instead of mid-life.
    assert alerts_cache["alerts"] is None

    await _total_outage_poll(monkeypatch, 1000.0)

    assert alerts_cache["alerts"] is None  # index still unfilled, as before
    res = await client.get("/api/status")
    alerts_status = res.json()["alerts"]
    assert set(alerts_status["degraded_systems"]) == set(alerts_cache["health"])
    # fresh_at stays null: nothing has ever decoded, and claiming otherwise would be
    # the opposite lie.
    assert all(h["fresh_at"] is None for h in alerts_cache["health"].values())


async def test_alerts_total_outage_before_the_first_success_stays_warming(
    client, alerts_cache, monkeypatch
):
    # The index has NEVER filled, so there is nothing to re-filter. Writing the
    # merge's empty result would flip /api/alerts from its warming 503 to a 200
    # serving "no active alerts", which is the same false-green this change removes.
    assert alerts_cache["alerts"] is None

    await _total_outage_poll(monkeypatch, 1000.0)
    assert alerts_cache["alerts"] is None  # still unfilled, NOT []
    assert alerts_cache["error"]["status"] == 502
    # The endpoint keeps its existing never-filled behavior: the recorded error
    # surfaces (502), and specifically NOT a 200 carrying an empty alerts list, which
    # is what writing the merge result here would have produced.
    res = await client.get("/api/alerts")
    assert res.status_code == 502
    assert res.status_code != 200


async def test_alerts_retention_clock_survives_consecutive_total_outages(alerts_cache, monkeypatch):
    # Aimed at the review concern: retained_since must be threaded, not restamped,
    # or every failing poll would restart the clock and the cap could never fire.
    alerts_cache.update(alerts=[SUBWAY_OPEN_ALERT], fetched_at=1000.0, active=1, suppressed=0)
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    for now in (1000.0, 1060.0, 1120.0, 1180.0):
        await _total_outage_poll(monkeypatch, now)
        assert alerts_cache["health"]["subway"]["retained_since"] == 1000.0  # never bumped


async def test_alerts_partial_failure_after_a_total_one_does_not_double_charge_retention(
    alerts_cache, monkeypatch
):
    # The other half of the review concern. The total-outage path now WRITES a merged
    # index, so a later partial failure re-runs the merge over already-shrunk content.
    # Both the expiry re-filter (absolute ends_at) and the cap (measured from the
    # retention START) are idempotent, so the second pass must reach the same answer
    # rather than compounding: subway recovers and is replaced by fresh data, while
    # MNR's clock still reads the original outage start.
    # The MNR alert is OPEN-ENDED on purpose. REVIEW FIX: this test used to carry the
    # ends_at=2000 alert, and its closing assertion at cap+1 (t=2801) was therefore
    # VACUOUS: the expiry re-filter drops that alert on its own ends_at at any t>2000,
    # so the assertion held no matter where the retention clock started. Only an alert
    # that can never self-expire makes the cap the sole possible explanation.
    cap = float(app_module.ALERT_RETENTION_MAX_S)
    mnr_open = {**ALERT, "id": "mnr:open", "system": "MNR", "ends_at": None}
    alerts_cache.update(
        alerts=[mnr_open, SUBWAY_OPEN_ALERT], fetched_at=1000.0, active=2, suppressed=0
    )
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 1000.0

    await _total_outage_poll(monkeypatch, 1000.0)
    assert alerts_cache["health"]["MNR"]["retained_since"] == 1000.0

    fresh_subway = {**SUBWAY_OPEN_ALERT, "id": "subway:fresh"}

    async def only_mnr_down(client_arg, **_kwargs):
        return feeds.AlertsFetch([fresh_subway], 0, {"MNR": "connect error"}, [])

    monkeypatch.setattr(app_module, "fetch_service_alerts", only_mnr_down)
    monkeypatch.setattr(app_module.time, "time", lambda: 1500.0)
    await app_module._refresh_alerts(app_module.app, client=None)

    # MNR still carried, and its retention clock still points at the ORIGINAL
    # total-outage start rather than being restamped to 1500.
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:fresh", "mnr:open"}
    assert alerts_cache["health"]["MNR"]["retained_since"] == 1000.0
    assert alerts_cache["health"]["subway"]["retained_since"] is None  # recovered
    assert alerts_cache["error"] is None  # a partial failure is a successful poll

    # The cap still measures from 1000.0, not from 1500.0. Both edges are asserted, so
    # a clock that HAD restarted at 1500 would fail the first of them: at 1000+cap-1
    # the alert is still carried, and at 1000+cap exactly it drops. A restarted clock
    # would still be 499s short of its cap at that second and keep the alert.
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0 + cap - 1)
    await app_module._refresh_alerts(app_module.app, client=None)
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:fresh", "mnr:open"}
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0 + cap)
    await app_module._refresh_alerts(app_module.app, client=None)
    assert {a["id"] for a in alerts_cache["alerts"]} == {"subway:fresh"}
    assert alerts_cache["health"]["MNR"]["retained_since"] is None


async def test_status_reports_alert_system_health(client, status_env, alerts_cache):
    # All systems fresh: the health map is exposed and nothing is degraded.
    now = time.time()
    alerts_cache.update(alerts=[ALERT], fetched_at=now - 5, active=1, suppressed=0)
    for health in alerts_cache["health"].values():
        health["fresh_at"] = now - 5
    res = await client.get("/api/status")
    alerts_status = res.json()["alerts"]
    assert set(alerts_status["systems"]) == {"subway", "bus", "LIRR", "MNR", "ferry"}
    assert alerts_status["degraded_systems"] == []
    assert alerts_status["systems"]["subway"]["retained_since"] is None
    assert alerts_status["systems"]["subway"]["last_error"] is None
    assert alerts_status["systems"]["subway"]["served_empty"] is None


# ---------------- the served-empty NJ Transit alerts feed (2026-09-07) ----------------
#
# NJ Transit answers its alerts endpoint HTTP 200 with a ZERO-BYTE BODY when it has
# no active rail alerts. feeds.njt_alerts_served_empty decides that at the decode and
# test_feeds_alerts pins it there; these are the poller's half, which is where the
# state becomes visible: it must be a SUCCESS (fresh_at advances, retention releases,
# nothing degraded) that nevertheless SAYS SO, because "no alerts" and "no feed" are
# otherwise the same empty list on every surface an operator has.


async def _poll_alerts_with(monkeypatch, fetched, now=None):
    """Run one real _refresh_alerts over a stubbed fetch result."""

    async def stub(client_arg, **_kwargs):
        if isinstance(fetched, BaseException):
            raise fetched
        return fetched

    monkeypatch.setattr(app_module, "fetch_service_alerts", stub)
    if now is not None:
        monkeypatch.setattr(app_module.time, "time", lambda: now)
    await app_module._refresh_alerts(app_module.app, client=None)


NJT_ALERT = {**ALERT, "id": "njt:alert:1", "system": "njt", "ends_at": None}


async def test_a_served_empty_njt_feed_is_named_on_status_and_is_not_degraded(
    client, status_env, alerts_cache, monkeypatch
):
    """THE SURFACE THE WHOLE CHANGE EXISTS FOR. Zero NJ Transit alerts with the feed
    healthy and zero with the feed dark are the same empty list, so the health block
    has to carry the difference in words. It is a success, so it must not appear in
    degraded_systems: doing so would put a permanent warning on every quiet night,
    and a warning that is always on is one nobody reads."""
    configure_njt(monkeypatch)
    await _poll_alerts_with(monkeypatch, feeds.AlertsFetch([], 0, {}, ["njt"]), now=5000.0)

    njt = alerts_cache["health"]["njt"]
    assert njt["served_empty"] == feeds.NJT_ALERTS_SERVED_EMPTY_DETAIL
    assert njt["last_error"] is None, "a served-empty body decoded; it is not a failure"
    assert njt["fresh_at"] == 5000.0, "and fresh_at advances, which is what stops it aging out"
    assert njt["retained_since"] is None

    res = await client.get("/api/status")
    alerts_status = res.json()["alerts"]
    assert alerts_status["degraded_systems"] == []
    assert alerts_status["systems"]["njt"]["served_empty"] == (
        "served empty body: no active NJ Transit alerts"
    ), "the exact sentence, because an operator reads this one rather than parses it"
    assert alerts_status["systems"]["subway"]["served_empty"] is None, "one system, not all"


async def test_a_served_empty_poll_releases_the_retained_njt_alerts(
    client, alerts_cache, monkeypatch
):
    """The consequence that makes this a DECODE rather than a cosmetic label.

    While the feed was being called undecodable, NJ Transit's last-known alerts were
    carried forward for the whole retention window and then dropped by the cap. A
    served-empty body is upstream saying those alerts are over, so they must be
    released on this poll exactly as they would be by any other successful decode.
    A rule that only wrote a sentence would leave a finished suspension on riders'
    screens for another half hour.
    """
    configure_njt(monkeypatch)
    alerts_cache["health"]["njt"] = {
        "fresh_at": 1000.0,
        "retained_since": 2000.0,
        "last_error": {"status": 502, "detail": "undecodable protobuf (empty body)"},
        "served_empty": None,
    }
    alerts_cache.update(alerts=[NJT_ALERT, SUBWAY_OPEN_ALERT], fetched_at=2000.0, active=2)

    await _poll_alerts_with(
        monkeypatch, feeds.AlertsFetch([SUBWAY_OPEN_ALERT], 0, {}, ["njt"]), now=3000.0
    )

    assert {a["id"] for a in alerts_cache["alerts"]} == {SUBWAY_OPEN_ALERT["id"]}, (
        "the retained NJ Transit alert is released, not carried for another window"
    )
    assert alerts_cache["active"] == 1
    assert alerts_cache["health"]["njt"]["retained_since"] is None
    assert alerts_cache["health"]["njt"]["last_error"] is None
    body = (await client.get("/api/alerts")).json()
    assert body["systems"]["njt"]["ok"] is True
    assert "served_empty" not in body["systems"]["njt"], (
        "the sentence is an OPERATOR surface: /api/status carries it, the rider-facing "
        "envelope stays the ok/age pair it has always been"
    )


async def test_the_served_empty_sentence_does_not_outlive_the_state(
    client, status_env, alerts_cache, monkeypatch
):
    """A stale sentence would be worse than none: it would report "no active alerts"
    over a feed that is now down, or over one that is now publishing. Both directions
    are checked, because the clear lives on two different branches of the health
    rewrite."""
    configure_njt(monkeypatch)
    await _poll_alerts_with(monkeypatch, feeds.AlertsFetch([], 0, {}, ["njt"]), now=5000.0)
    assert alerts_cache["health"]["njt"]["served_empty"] is not None

    # It publishes an alert again: an ordinary decode, no sentence.
    await _poll_alerts_with(monkeypatch, feeds.AlertsFetch([NJT_ALERT], 0, {}, []), now=5100.0)
    assert alerts_cache["health"]["njt"]["served_empty"] is None
    assert alerts_cache["health"]["njt"]["last_error"] is None

    # Back to served-empty, then the feed actually breaks: a failure clears it too.
    await _poll_alerts_with(monkeypatch, feeds.AlertsFetch([], 0, {}, ["njt"]), now=5200.0)
    assert alerts_cache["health"]["njt"]["served_empty"] is not None
    await _poll_alerts_with(
        monkeypatch, feeds.AlertsFetch([], 0, {"njt": "connect error"}, []), now=5300.0
    )
    assert alerts_cache["health"]["njt"]["served_empty"] is None
    assert alerts_cache["health"]["njt"]["last_error"]["detail"] == "connect error"
    assert (await client.get("/api/status")).json()["alerts"]["degraded_systems"] == ["njt"]


# ---------------- a failed alert system reports its OWN reason ----------------
#
# Every alerts failure used to reach /api/status as one fixed sentence, "alert feed
# unavailable this poll", because the fetch returned only the failed feed KEYS. The
# actual cause went to the log and nowhere else, so diagnosing a partial alerts
# outage started with a log search. These pin the reason reaching the surface an
# operator is already looking at.


async def test_each_failed_alert_system_reports_its_own_reason_on_status(
    client, status_env, alerts_cache, monkeypatch
):
    await _poll_alerts_with(
        monkeypatch,
        feeds.AlertsFetch(
            [],
            0,
            {
                "MNR": "undecodable protobuf (malformed protobuf)",
                "bus": "Server error '502 Bad Gateway'",
            },
            [],
        ),
        now=6000.0,
    )
    systems = (await client.get("/api/status")).json()["alerts"]["systems"]
    assert systems["MNR"]["last_error"]["detail"] == "undecodable protobuf (malformed protobuf)"
    assert systems["bus"]["last_error"]["detail"] == "Server error '502 Bad Gateway'"
    assert systems["MNR"]["last_error"]["status"] == 502, "the status code is unchanged"
    assert systems["subway"]["last_error"] is None


async def test_a_failed_alert_feeds_reason_is_url_scrubbed_before_it_is_published(
    client, status_env, alerts_cache, monkeypatch
):
    """The reason now comes from an httpx error string, which embeds the request URL,
    and the alert feeds are one query parameter away from the shape that leaked a key.
    It is scrubbed at the recording boundary by the same regex every other detail goes
    through, so nothing changes about what may reach /api/status."""
    await _poll_alerts_with(
        monkeypatch,
        feeds.AlertsFetch(
            [], 0, {"bus": "Client error for url https://api.example/feed?key=SECRET"}, []
        ),
        now=6100.0,
    )
    detail = (await client.get("/api/status")).json()["alerts"]["systems"]["bus"]["last_error"][
        "detail"
    ]
    assert "SECRET" not in detail and "https://" not in detail
    assert "<feed url>" in detail


async def test_a_total_alert_outage_reports_each_feeds_own_reason(
    client, status_env, alerts_cache, monkeypatch
):
    """The total-outage path, where the reasons used to die with the exception
    message. AllAlertFeedsFailed carries them, so an operator can see that four feeds
    refused the connection and one served garbage rather than five identical lines."""
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1)
    errors = dict.fromkeys(alerts_cache["health"], "connect error")
    errors["ferry"] = "undecodable protobuf (malformed protobuf)"
    await _poll_alerts_with(monkeypatch, feeds.AllAlertFeedsFailed(errors), now=6200.0)

    alerts_status = (await client.get("/api/status")).json()["alerts"]
    assert sorted(alerts_status["degraded_systems"]) == sorted(errors)
    assert alerts_status["systems"]["ferry"]["last_error"]["detail"] == (
        "undecodable protobuf (malformed protobuf)"
    )
    assert alerts_status["systems"]["subway"]["last_error"]["detail"] == "connect error"
    assert alerts_cache["fetched_at"] == 1000.0, "a total outage still does not advance it"


async def test_a_plain_runtime_error_still_gets_the_generic_marker(
    client, status_env, alerts_cache, monkeypatch
):
    """The fallback, and why it is kept rather than deleted: a RuntimeError that is
    not AllAlertFeedsFailed carries no per-feed reasons, and a health block with no
    detail at all would be worse than a vague one."""
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1)
    await _poll_alerts_with(monkeypatch, RuntimeError("All alert feeds failed: who knows"), 6300.0)
    detail = (await client.get("/api/status")).json()["alerts"]["systems"]["MNR"]["last_error"][
        "detail"
    ]
    assert detail == pollers.ALERT_FEED_UNAVAILABLE_DETAIL


async def test_a_tripped_refresh_deadline_names_the_deadline_per_system(
    client, status_env, alerts_cache, monkeypatch
):
    """A deadline cancels the gather before any feed is classified, so there is
    nothing per-feed to report; what it CAN say is that no poll completed, which is a
    different fact from any feed's own failure and used to be indistinguishable
    from it."""
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1)
    await _poll_alerts_with(monkeypatch, TimeoutError(), now=6400.0)
    systems = (await client.get("/api/status")).json()["alerts"]["systems"]
    assert systems["MNR"]["last_error"]["detail"] == (
        f"no alerts poll completed within {pollers.REFRESH_DEADLINE_S}s"
    )
    assert (await client.get("/api/status")).json()["alerts"]["last_error"]["status"] == 504


# The pure merge's cap is unit-tested in test_feeds_alerts; these prove the
# main-level glue actually THREADS the prior retention clock (health's
# retained_since) into it, so the cap measures from the ORIGINAL down time rather
# than resetting every poll. Regression target: a `prev_retained_since = {}` or an
# is-not-None-to-truthiness slip would keep an open-ended (ends_at None) alert
# forever and still ship green without these. The clock is pinned so the boundary
# is exact; MNR fails while the other three decode (a partial, still-successful poll).
MNR_OPEN_ALERT = {**ALERT, "id": "mnr:open", "ends_at": None}


def _seed_retained_mnr(alerts_cache, retained_since):
    alerts_cache.update(alerts=[MNR_OPEN_ALERT], fetched_at=0.0, active=1, suppressed=0)
    for health in alerts_cache["health"].values():
        health["fresh_at"] = 0.0
    alerts_cache["health"]["MNR"]["retained_since"] = retained_since
    alerts_cache["health"]["MNR"]["last_error"] = {"status": 502, "detail": "down"}


async def _poll_mnr_still_down(monkeypatch, now):
    async def mnr_down(client_arg, **_kwargs):
        # the other three decoded zero, MNR still failing
        return feeds.AlertsFetch([], 0, {"MNR": "connect error"}, [])

    monkeypatch.setattr(app_module, "fetch_service_alerts", mnr_down)
    monkeypatch.setattr(app_module.time, "time", lambda: now)
    await app_module._refresh_alerts(app_module.app, client=None)


async def test_alerts_retention_cap_drops_open_ended_alert_from_original_start(
    alerts_cache, monkeypatch
):
    now = 100_000.0
    cap = app_module.ALERT_RETENTION_MAX_S
    # Down since one second PAST the cap: threading the original start means this
    # poll caps and drops. Resetting the clock to `now` each poll would keep it.
    _seed_retained_mnr(alerts_cache, retained_since=now - cap - 1)
    await _poll_mnr_still_down(monkeypatch, now)
    assert alerts_cache["alerts"] == []  # open-ended alert dropped by the cap
    assert alerts_cache["active"] == 0
    assert alerts_cache["health"]["MNR"]["retained_since"] is None
    assert alerts_cache["health"]["MNR"]["last_error"]["status"] == 502  # still degraded
    assert alerts_cache["error"] is None  # a partial failure is still a successful poll


async def test_alerts_retention_just_under_cap_keeps_alert(alerts_cache, monkeypatch):
    now = 100_000.0
    cap = app_module.ALERT_RETENTION_MAX_S
    # Down since just under the cap: still retained, and the original start is
    # carried forward unchanged (not bumped to now).
    started = now - cap + 120
    _seed_retained_mnr(alerts_cache, retained_since=started)
    await _poll_mnr_still_down(monkeypatch, now)
    assert {a["id"] for a in alerts_cache["alerts"]} == {"mnr:open"}
    assert alerts_cache["health"]["MNR"]["retained_since"] == started


async def test_alerts_retention_epoch_zero_start_is_not_reset(alerts_cache, monkeypatch):
    # A 0.0 (epoch) start must be threaded through as-is: at now == cap it drops.
    # A truthiness slip (`started or now`) would treat 0.0 as now and never cap.
    cap = float(app_module.ALERT_RETENTION_MAX_S)
    _seed_retained_mnr(alerts_cache, retained_since=0.0)
    await _poll_mnr_still_down(monkeypatch, cap)
    assert alerts_cache["alerts"] == []
    assert alerts_cache["health"]["MNR"]["retained_since"] is None


# ---------------- security headers (H3) ----------------

_EXPECTED_CSP = (
    "default-src 'self'; "
    "img-src 'self' data: https://tile.openstreetmap.org; "
    "connect-src 'self'; "
    "style-src 'self' 'unsafe-inline'"
)


async def test_security_headers_on_frontend_document(client):
    # The HTML/static surface carries the full security-header suite. Pins the exact
    # CSP string (the e2e serve.js mirrors it; the Playwright suite is the proof it
    # does not break the app). style-src 'unsafe-inline' is required for the popup
    # inline styles; script-src stays strict via default-src 'self'.
    res = await client.get("/")
    assert res.status_code == 200
    assert res.headers["content-security-policy"] == _EXPECTED_CSP
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert res.headers["permissions-policy"] == "geolocation=(), camera=(), microphone=()"
    # No HSTS: Railway terminates TLS, so the app does not assert transport policy.
    assert "strict-transport-security" not in res.headers


async def test_security_headers_scoped_off_non_frontend(client):
    # A document CSP is meaningless on JSON/docs responses and would break the
    # CDN-backed Swagger UI, so the middleware skips /api, /healthz, and the docs
    # paths. openapi.json is a stable, state-independent non-frontend path.
    res = await client.get("/openapi.json")
    assert res.status_code == 200
    assert "content-security-policy" not in res.headers
    assert "permissions-policy" not in res.headers


# ---------------- C2: per-system freshness and retention ----------------
# The central contract defect: an aggregate endpoint treated partial failure as
# success, published survivors only, and advanced ONE fetched_at, so a failed
# subway group's trains silently vanished and retained railroad arrivals wore the
# aggregate's fresh clock. These pin each half of the fix.

C2_GROUPS = ("ACE", "NQRW")


# PR1 shipped the retention flag OFF, so these tests used to switch it on through an
# autouse fixture. PR2 ships it ON (paired with the client-side stale rendering), so
# they now run against the SHIPPED default and the fixture is gone: the one test that
# needs the other setting turns it off itself, by name.


@pytest.fixture(autouse=True)
def _c2_subway_stops(request, _no_njt_generation):
    """The subway refresher early-returns a 503 without static stops, so every C2
    subway test needs them seeded before it can reach the fetch at all. After the fixture
    below, which empties the map of generations this one adds to."""
    if request.node.name.startswith("test_c2_"):
        hold(
            app_module.app.state,
            subway_stops={"127N": {"name": "Times Sq", "lat": 40.75, "lon": -73.98}},
            subway_stations={"127": {"name": "Times Sq", "lat": 40.75, "lon": -73.98}},
        )
    yield


def _subway_fetch(trains_by_group, failed, feed_ts=996.0):
    """A fake fetch_subway_trains honest about which groups decoded: only decoding
    groups appear in the by-group maps, which is what the real decoder does."""

    async def fetch(stops_arg, client_arg):
        arrivals_by_group = {
            group: {
                "127": {
                    "Northbound": [
                        {
                            "route_id": g_trains[0]["route_id"],
                            "trip_id": g_trains[0]["trip_id"],
                            "arrival": 1200.0,
                        }
                    ]
                }
            }
            for group, g_trains in trains_by_group.items()
            if g_trains
        }
        flat = [t for g in trains_by_group.values() for t in g]
        # Contract 6.1: the per-group content clock the real aggregator now keeps.
        # Only decoding groups appear, exactly as with the two maps above.
        feed_ts_by_group = dict.fromkeys(trains_by_group, feed_ts)
        return flat, {}, feed_ts, failed, trains_by_group, arrivals_by_group, feed_ts_by_group

    return fetch


def _train(group, trip):
    return {**TRAINS[0], "trip_id": trip, "route_id": group[0]}


async def test_c2_partial_subway_outage_retains_the_failed_group_with_a_frozen_stamp(
    client, cache, monkeypatch
):
    # A healthy poll for both groups, then ACE fails. ACE's trains must SURVIVE in
    # the aggregate (pre-C2 they vanished with no explanation), stamped with ACE's
    # own frozen fetched_at while NQRW's advances.
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-1")], "NQRW": [_train("NQRW", "nqrw-1")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    assert {t["trip_id"] for t in cache["subways"]["data"]} == {"ace-1", "nqrw-1"}
    assert cache["subways"]["systems"]["ACE"] == {
        "fetched_at": 1000.0,
        "feed_timestamp": 996.0,  # ACE's OWN content time (6.1)
        "ok": True,
        "retained_since": None,
        "routes": ["A"],  # the coverage the client inverts into route -> group
    }

    # ACE goes down; NQRW keeps decoding with a NEW train.
    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"NQRW": [_train("NQRW", "nqrw-2")]}, ["ACE"]),
    )
    await app_module._refresh_subways(app_module.app, client=None)

    # ACE's train is still served, NQRW's has been replaced.
    assert {t["trip_id"] for t in cache["subways"]["data"]} == {"ace-1", "nqrw-2"}
    systems = cache["subways"]["systems"]
    # routes is the per-system coverage the client inverts into route -> group, so it
    # can point this block at the markers it describes. ACE keeps listing its route
    # while its train is retained; NQRW lists its own.
    assert systems["ACE"] == {
        "fetched_at": 1000.0,
        "feed_timestamp": 996.0,  # frozen with its fetched_at, not blanked
        "ok": False,
        "retained_since": 1060.0,
        "routes": ["A"],
    }
    assert systems["NQRW"] == {
        "fetched_at": 1060.0,
        "feed_timestamp": 996.0,
        "ok": True,
        "retained_since": None,
        "routes": ["N"],
    }
    # The AGGREGATE advanced (the poll ran), which is exactly why the per-system
    # block has to exist: on its own the envelope timestamp says nothing is wrong.
    assert cache["subways"]["fetched_at"] == 1060.0
    res = await client.get("/api/subways")
    assert res.json()["systems"]["ACE"]["ok"] is False


async def test_c2_retention_cap_ages_the_data_out_while_freshness_keeps_reporting(
    client, cache, monkeypatch
):
    # Past FEED_RETENTION_MAX_S the retained data goes, because a ten-minute-old
    # position rendered as current is a ghost. The system's block must STILL report
    # the outage: absence plus an explanation, never silent absence.
    import cache as cache_module

    cap = float(cache_module.FEED_RETENTION_MAX_S)
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-1")], "NQRW": [_train("NQRW", "nqrw-1")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)

    # ACE first FAILS at 1060, so that is when its retention clock starts: the cap
    # measures from the outage, not from the last healthy poll.
    ace_down = _subway_fetch({"NQRW": [_train("NQRW", "nqrw-2")]}, ["ACE"])
    monkeypatch.setattr(app_module, "fetch_subway_trains", ace_down)
    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0)
    await app_module._refresh_subways(app_module.app, client=None)
    assert cache["subways"]["systems"]["ACE"]["retained_since"] == 1060.0

    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0 + cap - 1)
    await app_module._refresh_subways(app_module.app, client=None)
    assert "ace-1" in {t["trip_id"] for t in cache["subways"]["data"]}  # just inside

    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0 + cap)
    await app_module._refresh_subways(app_module.app, client=None)
    data = {t["trip_id"] for t in cache["subways"]["data"]}
    assert "ace-1" not in data  # aged out
    assert data == {"nqrw-2"}
    systems = cache["subways"]["systems"]
    assert systems["ACE"]["ok"] is False  # still reporting
    assert systems["ACE"]["retained_since"] is None  # nothing left to retain
    assert systems["ACE"]["fetched_at"] == 1000.0  # and still dated honestly


async def test_c2_a_healthy_but_EMPTY_group_replaces_rather_than_retains(
    client, cache, monkeypatch
):
    # THE INVARIANT THE HANDOFF ASKED FOR. The decoders classify a feed as failed
    # only at the exception boundary, so an HTTP 200 with zero entities is a
    # SUCCESS: a group with nothing running (ordinary overnight) reports an empty
    # list and must REPLACE its previous trains. Retaining on emptiness would
    # resurrect last night's trains every night; the ferry precedent is the same
    # rule with the opposite default, which is why this needs pinning.
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-1")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    assert {t["trip_id"] for t in cache["subways"]["data"]} == {"ace-1"}

    # ACE decodes cleanly and reports NOTHING RUNNING: no failure, empty list.
    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0)
    monkeypatch.setattr(app_module, "fetch_subway_trains", _subway_fetch({"ACE": []}, []))
    await app_module._refresh_subways(app_module.app, client=None)
    assert cache["subways"]["data"] == []  # replaced, NOT retained
    assert cache["subways"]["systems"]["ACE"] == {
        "fetched_at": 1060.0,  # it decoded, so it is fresh
        "feed_timestamp": 996.0,  # the content time it just decoded (6.1)
        "ok": True,
        "retained_since": None,
        # It covers no routes because it is genuinely running nothing, which is how a
        # rider sees absence rather than retained-stale markers.
        "routes": [],
    }


async def test_c2_recovery_replaces_retained_data_and_clears_retained_since(
    client, cache, monkeypatch
):
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-1")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0)
    monkeypatch.setattr(app_module, "fetch_subway_trains", _subway_fetch({}, ["ACE"]))
    await app_module._refresh_subways(app_module.app, client=None)
    assert cache["subways"]["systems"]["ACE"]["retained_since"] == 1060.0

    # ACE comes back with fresh data.
    monkeypatch.setattr(app_module.time, "time", lambda: 1120.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-9")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    assert {t["trip_id"] for t in cache["subways"]["data"]} == {"ace-9"}
    assert cache["subways"]["systems"]["ACE"] == {
        "fetched_at": 1120.0,
        "feed_timestamp": 996.0,  # the group's own content time (6.1)
        "ok": True,
        "retained_since": None,
        "routes": ["A"],
    }


async def test_c2_total_subway_failure_keeps_data_and_reports_every_system_down(
    client, cache, monkeypatch
):
    # C2 changed the DATA handling of the partial path only: a total failure still
    # keeps last-known everything and records the poll error, exactly as before. The
    # one thing it does change is the per-system block, which used to keep saying
    # ok: True for every system while not one of them had decoded.
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-1")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    # DEEP copy. The blocks below are mutated in place on the failure path, so a
    # shallow dict() would alias them and every assertion would pass vacuously.
    before = copy.deepcopy(cache["subways"])

    async def boom(stops_arg, client_arg):
        raise RuntimeError("All subway feeds failed: everything is down")

    monkeypatch.setattr(app_module, "fetch_subway_trains", boom)
    monkeypatch.setattr(app_module.time, "time", lambda: 2000.0)
    await app_module._refresh_subways(app_module.app, client=None)
    assert cache["subways"]["data"] == before["data"]  # last-known kept
    assert cache["subways"]["fetched_at"] == before["fetched_at"]  # NOT advanced
    assert cache["subways"]["error"]["status"] == 502
    systems = cache["subways"]["systems"]
    assert all(block["ok"] is False for block in systems.values())
    # Each system's own fetched_at is untouched: a total outage does not change
    # when that system's data was last fetched, and the retention clock, which no
    # merge advanced on this path, must not restart either.
    for system, block in systems.items():
        assert block["fetched_at"] == before["systems"][system]["fetched_at"]
        assert block["retained_since"] == before["systems"][system]["retained_since"]


async def test_c2_total_railroad_failure_also_reports_every_system_down(client, cache, monkeypatch):
    # The same correction has to be wired into the OTHER refresher: the helper is
    # shared, the four early returns that call it are not, and missing one leaves
    # that feed claiming every system is fine during a total outage.
    hold(
        app_module.app.state,
        railroad_stops={"MNR": {"1": {"name": "G", "lat": 40.7, "lon": -73.9}}},
    )
    mnr = {**RAILROADS[0], "system": "MNR", "trip_id": "m1"}

    async def healthy(client_arg, stops_arg):
        return [mnr], {"MNR": {"1": {"Trains": []}}}, 990.0, [], {"LIRR": 990.0, "MNR": None}, {}

    monkeypatch.setattr(app_module, "fetch_railroad_trains", healthy)
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    await app_module._refresh_railroads(app_module.app, client=None)
    assert cache["railroads"]["systems"]["MNR"]["ok"] is True

    async def boom(client_arg, stops_arg):
        raise RuntimeError("All railroad feeds failed: every system timed out")

    monkeypatch.setattr(app_module, "fetch_railroad_trains", boom)
    monkeypatch.setattr(app_module.time, "time", lambda: 2000.0)
    await app_module._refresh_railroads(app_module.app, client=None)
    systems = cache["railroads"]["systems"]
    assert all(block["ok"] is False for block in systems.values())
    assert systems["MNR"]["fetched_at"] == 1000.0  # still honestly dated


async def test_c2_railroad_arrivals_carry_their_own_systems_frozen_timestamp(
    client, cache, monkeypatch
):
    # THE AUDIT'S SHARPEST SUB-CLAIM: a retained MNR arrival used to be stamped
    # with the aggregate fetched_at, which a healthy LIRR keeps advancing, so the
    # popup presented frozen countdowns as current.
    hold(
        app_module.app.state,
        railroad_stops={
            "MNR": {"1": {"name": "Grand Central", "lat": 40.75, "lon": -73.97}},
            "LIRR": {"2": {"name": "Jamaica", "lat": 40.70, "lon": -73.80}},
        },
    )
    mnr = {**RAILROADS[0], "system": "MNR", "trip_id": "mnr-1"}
    lirr = {**RAILROADS[0], "system": "LIRR", "trip_id": "lirr-1"}

    async def both(client_arg, stops_arg):
        return (
            [mnr, lirr],
            {"MNR": {"1": {"Trains": []}}, "LIRR": {"2": {"Trains": []}}},
            990.0,
            [],
            {"LIRR": 990.0, "MNR": None},
            {},
        )

    monkeypatch.setattr(app_module, "fetch_railroad_trains", both)
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    await app_module._refresh_railroads(app_module.app, client=None)

    async def lirr_only(client_arg, stops_arg):
        return [lirr], {"LIRR": {"2": {"Trains": []}}}, 990.0, ["MNR"], {"LIRR": 990.0}, {}

    monkeypatch.setattr(app_module, "fetch_railroad_trains", lirr_only)
    monkeypatch.setattr(app_module.time, "time", lambda: 1300.0)
    await app_module._refresh_railroads(app_module.app, client=None)

    # The aggregate advanced to 1300; MNR's own clock is still 1000.
    assert cache["railroads"]["fetched_at"] == 1300.0
    mnr_res = await client.get("/api/railroad-arrivals/MNR/1")
    assert mnr_res.json()["fetched_at"] == 1000.0  # frozen, and honest about it
    lirr_res = await client.get("/api/railroad-arrivals/LIRR/2")
    assert lirr_res.json()["fetched_at"] == 1300.0  # fresh
    # And MNR's train is retained rather than vanishing.
    assert {t["trip_id"] for t in cache["railroads"]["data"]} == {"mnr-1", "lirr-1"}


# ---------------- Q7: when the railroad envelope keeps its last clock (A10) ----------------
#
# Both arms of pollers._refresh_railroads' keep-last-known branch, which nothing pinned
# before Amendment 1 (A1.4: 441 of 441 tests across every file that drives the refresh
# passed with the branch deleted outright). They drive the REAL fetcher over a fake
# client, so the producer's map, the envelope and the served bodies are production's.


def _rail_generation(header_ts):
    """A railroad generation that decodes with nothing running, its header dated by
    header_ts or, given None, carrying no time; one trip_update dated 990 and calling at
    no stop, so an undated generation still carries a clock of its own that a repair
    could have reached for and must not."""
    from google.transit import gtfs_realtime_pb2 as pb

    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    if header_ts is not None:
        feed.header.timestamp = int(header_ts)
    entity = feed.entity.add(id="own-clock")
    entity.trip_update.trip.trip_id = "own-clock"
    entity.trip_update.timestamp = 990
    return feed.SerializeToString()


class _RailUpstream:
    """Stands in for the poller's httpx client: per system, bytes served as a 200 or an
    int served as that status, which raise_for_status turns into a failed system."""

    def __init__(self, lirr, mnr):
        self._by_url = {
            feeds.RAILROAD_FEED_URLS["LIRR"]: lirr,
            feeds.RAILROAD_FEED_URLS["MNR"]: mnr,
        }

    async def get(self, url):
        body = self._by_url[url]
        request = httpx.Request("GET", url)
        if isinstance(body, int):
            return httpx.Response(body, request=request)
        return httpx.Response(200, content=body, request=request)


@pytest.fixture
def railroad_poll(client, healthz_env, monkeypatch):
    """One real railroad refresh at a pinned clock, then what the app serves: the
    envelope's poll clock and content clock, /api/status's feed_age_s and railroad_feeds,
    and /healthz. A bus entry is kept fresh at every clock, so /healthz always has one
    fresh feed and no-feed-fresh never fires: the railroad's content clock is then the one
    railroad reading that can degrade it (feed-content-stale), and its poll clock is read
    off the envelope's fetched_at instead, which each case asserts."""
    clock = [0.0]
    monkeypatch.setattr(app_module.time, "time", lambda: clock[0])
    # railroad_arrivals is NOT patched here: healthz_env already patched it to {}, and a
    # second patch of one app.state name on one MonkeyPatch raises at the undo under
    # pytest 9.2 (PR #130).
    hold(app_module.app.state, railroad_stops={})
    monkeypatch.setattr(app_module.app.state, "railroad_positions", {}, raising=False)

    async def poll(at, lirr, mnr):
        clock[0] = at
        healthz_env["buses"].update(data=[1], fetched_at=at, feed_timestamp=at - 5, error=None)
        await app_module._refresh_railroads(app_module.app, _RailUpstream(lirr, mnr))
        envelope = (await client.get("/api/railroads")).json()
        status = (await client.get("/api/status")).json()
        return (
            envelope["fetched_at"],
            envelope["feed_timestamp"],
            status["feeds"]["railroads"]["feed_age_s"],
            status["railroad_feeds"],
            (await client.get("/healthz")).json()["degraded"],
        )

    return poll


_BOTH_UP = {"total": 2, "ok": 2, "failed": []}
_LIRR_DOWN = {"total": 2, "ok": 1, "failed": ["LIRR"]}


async def test_q7_a_headerless_lirr_success_publishes_no_envelope_clock(railroad_poll):
    """THE SUCCESS ARM. A dated poll at 900, then five headerless polls 20 s apart, each
    decoding and each advancing the envelope's poll clock: the envelope reads null and
    feed_age_s unknown on every one of them, and /healthz stays clean. Before Q7 the branch
    kept 900 on each, so feed_age_s read 100.0 at 1000 and /healthz read
    feed-content-stale on a feed that decoded every poll."""
    dated = await railroad_poll(900.0, _rail_generation(900), _rail_generation(880))
    assert dated == (900.0, 900.0, 0.0, _BOTH_UP, [])
    served = [
        await railroad_poll(at, _rail_generation(None), _rail_generation(880))
        for at in (1000.0, 1020.0, 1040.0, 1060.0, 1080.0)
    ]
    assert served == [
        (at, None, None, _BOTH_UP, []) for at in (1000.0, 1020.0, 1040.0, 1060.0, 1080.0)
    ]


async def test_q7_lirr_failed_beside_a_decoding_metro_north_keeps_its_last_clock(railroad_poll):
    """THE FAILURE ARM. LIRR answers 503 while Metro-North decodes: the envelope keeps 900,
    so its age grows with each poll and /healthz reads feed-content-stale once it is 90 s
    old (60 s at 960 is inside the band; 100 s at 1000 is past it). Deleting the branch
    outright, which the producer's fix alone might suggest, publishes null here and leaves
    /healthz clean through the outage. The first decoding LIRR after it, headerless at
    1100, drops the kept clock, as a success does."""
    dated = await railroad_poll(900.0, _rail_generation(900), _rail_generation(880))
    assert dated == (900.0, 900.0, 0.0, _BOTH_UP, [])
    assert await railroad_poll(960.0, 503, _rail_generation(880)) == (
        960.0,
        900.0,
        60.0,
        _LIRR_DOWN,
        [],
    )
    assert await railroad_poll(1000.0, 503, _rail_generation(880)) == (
        1000.0,
        900.0,
        100.0,
        _LIRR_DOWN,
        [models.HEALTH_FEED_CONTENT_STALE],
    )
    recovered = await railroad_poll(1100.0, _rail_generation(None), _rail_generation(880))
    assert recovered == (1100.0, None, None, _BOTH_UP, [])


async def test_q7_a_metro_north_failure_beside_a_headerless_lirr_keeps_nothing(railroad_poll):
    """THE "EXACTLY". The branch keys on LIRR being in the failed list, not on some system
    failing while the fold is None: here Metro-North fails beside a LIRR that decodes a
    generation with no header time, and the envelope publishes null with feed_age_s
    unknown. A rule that kept the last clock whenever any system failed and the fold came
    back None would serve 900 here, 100 s old and feed-content-stale, which is the A10
    defect back on the envelope (the adversarial round's F2)."""
    dated = await railroad_poll(900.0, _rail_generation(900), _rail_generation(880))
    assert dated == (900.0, 900.0, 0.0, _BOTH_UP, [])
    assert await railroad_poll(1000.0, _rail_generation(None), 503) == (
        1000.0,
        None,
        None,
        {"total": 2, "ok": 1, "failed": ["MNR"]},
        [],
    )


async def test_q7_lirr_down_after_a_headerless_success_has_no_clock_to_keep(railroad_poll):
    """WHAT Q7 KEEPS IS THE ENVELOPE'S LAST CLOCK, and after a headerless LIRR success that
    is null. So an LIRR outage that follows one, Metro-North decoding, ages nothing:
    feed_age_s stays unknown and /healthz never reads feed-content-stale (PR #138's
    adversarial round, its F1, measured on the committed capture). Before Q7 the same
    sequence kept 900 and read feed-content-stale, but only because it kept 900 through
    the headerless success as well, which is the A10 defect.

    RULED 2026-11-07 (accept, to close with Amendment 1's Q5) AND CLOSED BY Q5: the outage
    is named by observations-qualified at the 600 s band from LIRR's last decode (1000),
    quiet at 1580 and named from 1600 on. TWO ROADS REACH IT THERE, measured: LIRR's
    generation runs no train, so LIRR has no entry in the index, and the dropped rung
    (_was_dropped, `>=` the cap) names a failing system with no entry from 1600, as it did
    before Q5, which is the "600 s in" the ruling cited; Q5's failed arm
    (_dark_past_the_operator_band, `>` the band) names it from 1620 off the block's `ok`.
    Removing either alone leaves this world named; the arm Q5 alone carries is pinned
    where the dropped rung cannot reach, test_q9_departed_rows' PATH outage after its last
    kept row departs."""
    dated = await railroad_poll(900.0, _rail_generation(900), _rail_generation(880))
    assert dated == (900.0, 900.0, 0.0, _BOTH_UP, [])
    headerless = await railroad_poll(1000.0, _rail_generation(None), _rail_generation(880))
    assert headerless == (1000.0, None, None, _BOTH_UP, [])
    outage = [
        await railroad_poll(at, 503, _rail_generation(880))
        for at in (1100.0, 1300.0, 1580.0, 1600.0, 1620.0, 1700.0)
    ]
    assert outage == [
        (1100.0, None, None, _LIRR_DOWN, []),
        (1300.0, None, None, _LIRR_DOWN, []),
        (1580.0, None, None, _LIRR_DOWN, []),
        (1600.0, None, None, _LIRR_DOWN, ["observations-qualified"]),
        (1620.0, None, None, _LIRR_DOWN, ["observations-qualified"]),
        (1700.0, None, None, _LIRR_DOWN, ["observations-qualified"]),
    ]


async def test_c2_alerts_envelope_mirrors_the_health_map(client, alerts_cache):
    # The client never fetches /api/status, so the per-system block has to ride on
    # /api/alerts. It is a projection of the health map C1 made truthful.
    alerts_cache.update(alerts=[ALERT], fetched_at=1000.0, active=1, suppressed=0)
    for system, health in alerts_cache["health"].items():
        health["fresh_at"] = 1000.0
    alerts_cache["health"]["MNR"].update(
        fresh_at=900.0, retained_since=950.0, last_error={"status": 502, "detail": "down"}
    )
    body = (await client.get("/api/alerts")).json()
    assert body["systems"]["subway"] == {
        "fetched_at": 1000.0,
        "feed_timestamp": None,  # 6.1: not filled until the endpoints commit
        "ok": True,
        "retained_since": None,
        "routes": None,  # alerts name their own system; no route join needed
        "positions": None,  # 6.3: no position ladder on an alert feed
    }
    assert body["systems"]["MNR"] == {
        "fetched_at": 900.0,  # fresh_at maps to fetched_at
        "feed_timestamp": None,
        "ok": False,  # derived from last_error
        "retained_since": 950.0,
        "routes": None,
        "positions": None,
    }
    # No error TEXT leaks into the public envelope; detail stays on /api/status.
    assert "detail" not in str(body["systems"]["MNR"])


async def test_c2_gate_off_publishes_survivors_only(client, cache, monkeypatch):
    # PR2 SHIPS THE RETENTION ON, paired with the client-side stale rendering in the
    # same commit (see the flag's comment in cache.py). This test keeps the OFF path
    # honest: the gate still exists, and with it off the data behaves exactly as it
    # did before C2, a failed group's trains simply absent. Without this the gate
    # would rot into a constant nothing reads.
    import pollers

    assert pollers.FEED_RETENTION_ENABLED is True  # the shipped default as of PR2
    monkeypatch.setattr(pollers, "FEED_RETENTION_ENABLED", False)
    hold(
        app_module.app.state,
        subway_stops={"127N": {"name": "T", "lat": 40.7, "lon": -73.9}},
    )
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-1")], "NQRW": [_train("NQRW", "nqrw-1")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)

    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"NQRW": [_train("NQRW", "nqrw-2")]}, ["ACE"]),
    )
    await app_module._refresh_subways(app_module.app, client=None)

    # Survivors only, exactly as before C2.
    assert {t["trip_id"] for t in cache["subways"]["data"]} == {"nqrw-2"}
    # But the freshness block still tells the operator the truth.
    assert cache["subways"]["systems"]["ACE"]["ok"] is False
    assert cache["subways"]["systems"]["ACE"]["fetched_at"] == 1000.0


async def test_c2_retained_arrivals_never_evict_fresh_ones(client, cache, monkeypatch):
    # REVIEW FIX (high). A retained group's arrivals keep their ORIGINAL absolute
    # times, and _trim_arrivals sorts soonest-first before capping, so an expired
    # row is the smallest number in its bucket and filled the cap AHEAD of every
    # live one. Reproduced by the reviewer: one failed group served six departures
    # that had already happened and zero of the ones that had not.
    import pollers

    monkeypatch.setattr(pollers, "FEED_RETENTION_ENABLED", True)
    hold(
        app_module.app.state,
        subway_stops={"127N": {"name": "T", "lat": 40.7, "lon": -73.9}},
    )
    now1, now2 = 1000.0, 1400.0

    async def poll1(stops_arg, client_arg):
        by_group = {
            "ACE": {
                "127": {"Northbound": [{"route_id": "A", "trip_id": "ace-0", "arrival": 1060.0}]}
            },
            "NQRW": {
                "127": {"Northbound": [{"route_id": "N", "trip_id": "nq-0", "arrival": 1080.0}]}
            },
        }
        return [], {}, 990.0, [], {"ACE": [], "NQRW": []}, by_group, {"ACE": 990.0, "NQRW": 990.0}

    monkeypatch.setattr(app_module, "fetch_subway_trains", poll1)
    monkeypatch.setattr(app_module.time, "time", lambda: now1)
    await app_module._refresh_subways(app_module.app, client=None)

    async def poll2(stops_arg, client_arg):
        # ACE is down; NQRW serves FRESH arrivals, all still in the future.
        by_group = {
            "NQRW": {
                "127": {"Northbound": [{"route_id": "N", "trip_id": "nq-1", "arrival": 1460.0}]}
            }
        }
        return [], {}, 1390.0, ["ACE"], {"NQRW": []}, by_group, {"NQRW": 1390.0}

    monkeypatch.setattr(app_module, "fetch_subway_trains", poll2)
    monkeypatch.setattr(app_module.time, "time", lambda: now2)
    await app_module._refresh_subways(app_module.app, client=None)

    served = app_module.app.state.subway_arrivals["127"]["Northbound"]
    ids = [a["trip_id"] for a in served]
    assert "nq-1" in ids  # the LIVE arrival survived
    assert "ace-0" not in ids  # the retained one had already departed, so it went
    assert all(a["arrival"] >= now2 for a in served)  # nothing in the past is served


async def test_c2_retention_clock_is_not_reset_by_the_systems_write(client, cache, monkeypatch):
    # REVIEW FIX (high). _refresh_railroads wrote entry["systems"] BETWEEN the two
    # merges, so the arrivals merge read the just-reset retained_since=None,
    # restarted its clock at `now` every poll, and the cap never fired: reproduced
    # still serving t=1000 arrivals after 3.3 hours, 20x the cap.
    import pollers

    monkeypatch.setattr(pollers, "FEED_RETENTION_ENABLED", True)
    hold(
        app_module.app.state,
        railroad_stops={"MNR": {"1": {"name": "GCT", "lat": 40.7, "lon": -73.9}}},
    )
    cap = float(pollers.FEED_RETENTION_MAX_S)
    mnr = {**RAILROADS[0], "system": "MNR", "trip_id": "m1"}

    async def healthy(client_arg, stops_arg):
        return (
            [mnr],
            {"MNR": {"1": {"Trains": [{"trip_id": "m1", "arrival": 1e12}]}}},
            990.0,
            [],
            {"LIRR": 990.0, "MNR": None},
            {},
        )

    monkeypatch.setattr(app_module, "fetch_railroad_trains", healthy)
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    await app_module._refresh_railroads(app_module.app, client=None)

    async def mnr_down(client_arg, stops_arg):
        return [], {}, 990.0, ["MNR"], {"LIRR": 990.0}, {}

    monkeypatch.setattr(app_module, "fetch_railroad_trains", mnr_down)
    for t in (1020.0, 1600.0):
        monkeypatch.setattr(app_module.time, "time", lambda t=t: t)
        await app_module._refresh_railroads(app_module.app, client=None)
    assert "MNR" in app_module.app.state.railroad_arrivals  # still inside the cap

    # Past the cap measured from the FIRST failure (1020), not from the last poll.
    monkeypatch.setattr(app_module.time, "time", lambda: 1020.0 + cap)
    await app_module._refresh_railroads(app_module.app, client=None)
    assert app_module.app.state.railroad_arrivals.get("MNR") in (None, {})
    assert cache["railroads"]["systems"]["MNR"]["retained_since"] is None
    assert cache["railroads"]["systems"]["MNR"]["ok"] is False  # still reported


async def test_c2_retention_clock_survives_an_empty_carried_list(client, cache, monkeypatch):
    # REVIEW FIX (high). retained_since was recorded only when something was
    # actually carried, so a system that went down holding an EMPTY list recorded no
    # clock, and every later poll restarted it from `now`: the cap could never fire
    # for the other kind of data merged under the same system.
    import pollers

    monkeypatch.setattr(pollers, "FEED_RETENTION_ENABLED", True)
    hold(
        app_module.app.state,
        subway_stops={"127N": {"name": "T", "lat": 40.7, "lon": -73.9}},
    )

    async def poll1(stops_arg, client_arg):
        # ACE decodes with NO trains but a populated arrivals index, which the
        # decoders really do produce (placement skips not-yet-started trips while
        # arrivals keep every upcoming stop).
        return (
            [],
            {},
            990.0,
            [],
            {"ACE": []},
            {"ACE": {"127": {"Northbound": [{"trip_id": "a", "arrival": 1e12}]}}},
            {"ACE": 990.0},
        )

    monkeypatch.setattr(app_module, "fetch_subway_trains", poll1)
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    await app_module._refresh_subways(app_module.app, client=None)

    async def ace_down(stops_arg, client_arg):
        return [], {}, 990.0, ["ACE"], {}, {}, {}

    monkeypatch.setattr(app_module, "fetch_subway_trains", ace_down)
    monkeypatch.setattr(app_module.time, "time", lambda: 1020.0)
    await app_module._refresh_subways(app_module.app, client=None)
    # The clock is recorded even though nothing was carried for TRAINS.
    assert cache["subways"]["systems"]["ACE"]["retained_since"] == 1020.0


async def test_c2_route_coverage_is_derived_from_the_served_by_group_data(
    client, cache, monkeypatch
):
    # PR2's one permitted backend addition. The client needs route -> feed group to
    # know which markers a stale group's block describes (a subway train names no
    # group), and deriving it from the served by-group data means there is no
    # hand-maintained table to drift from SUBWAY_FEED_URLS.
    import pollers

    assert pollers._routes_by_system(
        {
            "ACE": [
                {"route_id": "C", "trip_id": "c1"},
                {"route_id": "A", "trip_id": "a1"},
                {"route_id": "A", "trip_id": "a2"},  # deduped
                {"trip_id": "no-route"},  # contributes nothing
            ],
            "G": [],  # decoded, nothing running: covers no routes
        }
        # Sorted, so the payload is stable poll to poll and a diff is meaningful.
    ) == {"ACE": ["A", "C"], "G": []}

    # End to end: a group serving TWO routes lists both, and the block a failed group
    # publishes still lists the routes of the trains it is retaining, which is what
    # makes those markers dimmable rather than silently un-attributable.
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    two_routes = [_train("ACE", "ace-1"), {**TRAINS[0], "trip_id": "ace-2", "route_id": "E"}]
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": two_routes, "NQRW": [_train("NQRW", "nqrw-1")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    assert cache["subways"]["systems"]["ACE"]["routes"] == ["A", "E"]

    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"NQRW": [_train("NQRW", "nqrw-2")]}, ["ACE"]),
    )
    await app_module._refresh_subways(app_module.app, client=None)
    body = (await client.get("/api/subways")).json()
    assert body["systems"]["ACE"] == {
        "fetched_at": 1000.0,
        # A failed group keeps the content time it last reported, the same
        # last-known rule fetched_at follows above it.
        "feed_timestamp": 996.0,
        "ok": False,
        "retained_since": 1060.0,
        "routes": ["A", "E"],  # still named, because those trains are still served
        "positions": None,  # 6.3: the position ladder's counts are the railroad's alone
    }
    # And the railroad envelope publishes null coverage: its trains carry `system`,
    # so there is nothing for the client to join on.
    hold(
        app_module.app.state,
        railroad_stops={"MNR": {"1": {"name": "G", "lat": 40.7, "lon": -73.9}}},
    )

    async def railroads(client_arg, stops_arg):
        return (
            [{**RAILROADS[0], "system": "MNR", "trip_id": "m1"}],
            {},
            990.0,
            [],
            {"LIRR": 990.0, "MNR": None},
            {},
        )

    monkeypatch.setattr(app_module, "fetch_railroad_trains", railroads)
    await app_module._refresh_railroads(app_module.app, client=None)
    assert cache["railroads"]["systems"]["MNR"]["routes"] is None


# ---------------- C3: the strict parse boundary at the single-feed sources ----------------
#
# These drive the REAL fetch functions over a fake HTTP client, so the bytes go
# through parse_feed exactly as they do in production. Monkeypatching the fetch
# would prove only that the poller routes an exception it was handed; the point
# here is that an empty 200 BECOMES that exception.


class _BytesResp:
    def __init__(self, content):
        self.content = content

    def raise_for_status(self):
        pass


class _BytesClient:
    """Serves fixed bytes for every URL, or per-endpoint bytes when given a map."""

    def __init__(self, content=None, by_endpoint=None):
        self._content = content
        self._by_endpoint = by_endpoint or {}

    async def get(self, url, **kwargs):
        for endpoint, content in self._by_endpoint.items():
            if endpoint in url:
                return _BytesResp(content)
        return _BytesResp(self._content)


def _header_only_feed(timestamp=None):
    """A VALID feed with a header and no entities: the quiet-feed shape."""
    return negatives.header_only(timestamp=timestamp)


async def test_c3_bus_empty_200_records_the_error_and_keeps_last_known(client, cache, monkeypatch):
    # THE AUDIT'S COMPLAINT, end to end. An empty body used to decode as a
    # successful poll with zero buses, which CLEARED the standing error and
    # replaced every marker with nothing. The error must survive, and so must the
    # data.
    monkeypatch.setenv("BUS_TIME_API_KEY", "test-key")
    cache["buses"].update(data=BUSES, fetched_at=500.0, feed_timestamp=499.0)
    # A DIFFERENT prior error (503, config), so the assertions below can tell "this
    # poll recorded its own failure" from "nothing happened and the old error was
    # still sitting there". REVIEW FIX: seeding an identical 502 made both readings
    # pass.
    app_module._note_failure(cache["buses"], 503, "an earlier configuration failure")

    await app_module._refresh_buses(app_module.app, client=_BytesClient(b""))

    assert cache["buses"]["data"] == BUSES  # last-known kept
    assert cache["buses"]["fetched_at"] == 500.0  # NOT advanced
    assert cache["buses"]["error"]["status"] == 502  # THIS poll's failure, recorded
    assert "undecodable" in cache["buses"]["error"]["detail"]


async def test_c3_bus_valid_empty_200_is_a_successful_quiet_poll(client, cache, monkeypatch):
    # The other side: a real feed with a header and no vehicles is a SUCCESS. It
    # clears the error and advances fetched_at, exactly as before C3, because a
    # quiet feed is data. (The empty-run grace that decides what the CLIENT does
    # with an empty list is a separate mechanism and is untouched here.)
    monkeypatch.setenv("BUS_TIME_API_KEY", "test-key")
    app_module._note_failure(cache["buses"], 502, "an earlier failure")

    await app_module._refresh_buses(
        app_module.app, client=_BytesClient(_header_only_feed(timestamp=1000))
    )

    assert cache["buses"]["data"] == []  # decoded, nothing running
    assert cache["buses"]["error"] is None  # a success clears the error
    assert cache["buses"]["feed_timestamp"] == 1000.0


async def test_c3_path_empty_200_records_the_error_and_keeps_last_known(client, cache):
    hold(
        app_module.app.state,
        path_stops={"26734": {"name": "WTC", "lat": 40.7, "lon": -74.0}},
        path_static_status="ready",
    )
    cache["path"].update(data=PATH_TRAINS, fetched_at=500.0, feed_timestamp=499.0, error=None)

    await app_module._refresh_path(app_module.app, client=_BytesClient(b""))

    assert cache["path"]["data"] == PATH_TRAINS  # last-known kept
    assert cache["path"]["fetched_at"] == 500.0
    assert cache["path"]["error"]["status"] == 502
    assert app_module.app.state.path_feed_health == {"total": 1, "ok": 0, "failed": ["PATH"]}


async def test_c3_ferry_empty_BODY_fails_while_valid_empty_still_replaces(client, cache):
    # THE FERRY PAIR, and the heart of this PR. These two used to be the same
    # thing: both produced zero boats, so a silent upstream failure emptied the
    # harbour at noon exactly as a real night does. They are now opposites, and
    # the distinction is byte-exact.
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_static=FERRY_STATIC_DATA,
    )

    # 1. VALID EMPTY (header, no entities): the boats went home. Still a success,
    #    still REPLACES, exactly as 14b specified and C2 PR2 renders.
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1.0, feed_timestamp=1.0, error=None)
    await app_module._refresh_ferry(
        app_module.app, client=_BytesClient(_header_only_feed(timestamp=997))
    )
    assert cache["ferry"]["data"] == []  # replaced, not retained
    assert cache["ferry"]["error"] is None
    assert app_module.app.state.ferry_feed_health == {"total": 1, "ok": 1, "failed": []}

    # 2. EMPTY BODY: a failure. Last-known kept, error recorded, health degraded.
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1.0, feed_timestamp=1.0, error=None)
    await app_module._refresh_ferry(app_module.app, client=_BytesClient(b""))
    assert cache["ferry"]["data"] == FERRY_BOATS  # retained, NOT replaced
    assert cache["ferry"]["error"]["status"] == 502
    assert app_module.app.state.ferry_feed_health == {"total": 1, "ok": 0, "failed": ["ferry"]}


async def test_c3_ferry_empty_body_on_the_VEHICLE_endpoint_alone_fails_the_poll(client, cache):
    # REVIEW FIX (high). Every other ferry test here poisons the tripupdate leg or
    # both, so the ARRIVALS decoder's strict parse satisfied them all and the
    # VEHICLE decoder's was never pinned: reverting it to ParseFromString left the
    # whole suite green while an empty 200 on .../vehicleposition replaced the
    # boats with nothing and recorded no error, which is the audited bug exactly.
    # fetch_ferry_data decodes vehicles FIRST, so this is the leg that must raise.
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_static=FERRY_STATIC_DATA,
    )
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1.0, feed_timestamp=1.0, error=None)

    from feeds.ferry import FERRY_VEHICLE_ENDPOINT

    poisoned = _BytesClient(
        content=_header_only_feed(timestamp=997),  # a VALID tripupdate leg
        by_endpoint={FERRY_VEHICLE_ENDPOINT: b""},
    )
    await app_module._refresh_ferry(app_module.app, client=poisoned)
    assert cache["ferry"]["data"] == FERRY_BOATS  # kept, NOT replaced by nothing
    assert cache["ferry"]["error"]["status"] == 502
    assert app_module.app.state.ferry_feed_health == {"total": 1, "ok": 0, "failed": ["ferry"]}


async def test_c3_ferry_one_poisoned_endpoint_fails_the_whole_poll(client, cache):
    # Ferry is all-or-nothing by contract (both endpoints feed one payload), so an
    # empty body on EITHER leg fails the poll rather than serving half a picture:
    # boats with no arrivals, or arrivals with no boats, would both be a quieter
    # lie than an honest failed poll.
    hold(
        app_module.app.state,
        ferry_static_status="ready",
        ferry_static=FERRY_STATIC_DATA,
    )
    cache["ferry"].update(data=FERRY_BOATS, fetched_at=1.0, feed_timestamp=1.0, error=None)

    from feeds.ferry import FERRY_TRIPUPDATE_ENDPOINT

    poisoned = _BytesClient(
        content=_header_only_feed(timestamp=997),
        by_endpoint={FERRY_TRIPUPDATE_ENDPOINT: b""},
    )
    await app_module._refresh_ferry(app_module.app, client=poisoned)
    assert cache["ferry"]["data"] == FERRY_BOATS  # kept
    assert cache["ferry"]["error"]["status"] == 502


# ---------------- /api/njt-stops and the NJT warmup (15a) ----------------
#
# The only static group with FOUR states. Everything about loading / ready /
# failed is the ferry pattern and is covered as such; what is new here, and what
# these tests are actually for, is "not-configured": a deployment without NJ
# Transit credentials must reach a distinct state, make no network call, and leave
# the rest of the app untouched.

NJT_STOPS = {
    "109": {"id": "109", "name": "New York Penn Station", "lat": 40.750568, "lon": -73.993519},
    "112": {"id": "112", "name": "Newark Penn Station", "lat": 40.734924, "lon": -74.164581},
}

NJT_STATIC_DATA = {
    "stops": NJT_STOPS,
    "routes": {
        "1": {
            "long_name": "Northeast Corridor",
            "short_name": "NEC",
            "color": "EF3E42",
            "text_color": None,
            "type": "113",
        }
    },
    "trips": {
        "T1": {
            "route_id": "1",
            "direction_id": "0",
            "service_id": "SVC1",
            "headsign": "New York",
            "short_name": "3800",
        }
    },
    "stop_times": {
        "T1": [
            {"stop_id": "112", "seq": 1, "arrival": 25200, "departure": 25200},
            {"stop_id": "109", "seq": 2, "arrival": 26400, "departure": 26400},
        ]
    },
    "calendar_dates": {"SVC1": {"20270501"}},
}


def _njt_configured(monkeypatch):
    # conftest.configure_njt is the opt-in to the session-wide credential scrub;
    # this wrapper keeps the local name the tests below already read by.
    configure_njt(monkeypatch)


def _njt_unconfigured(monkeypatch):
    # Already the session default (conftest.scrub_developer_credentials), and kept
    # explicit: these tests are ABOUT the unconfigured branch, so they should say so
    # at the point of use rather than inherit it silently.
    monkeypatch.delenv("NJT_USERNAME", raising=False)
    monkeypatch.delenv("NJT_PASSWORD", raising=False)


@pytest.fixture(autouse=True)
def _no_njt_generation(monkeypatch):
    """THE SHARED APP HOLDS NO NJ TRANSIT GENERATION unless a test installs one. Since
    Release 2, Step 1 its status is derived from the generation, so one a test left on
    app_module.app would read "ready" in every test after it; monkeypatch restores this
    map, and a generation a test installs through it, when each test ends."""
    monkeypatch.setattr(app_module.app.state, "static", {}, raising=False)
    monkeypatch.setattr(app_module.app.state, "njt_rows_generation", None, raising=False)


async def test_njt_stops_503_while_loading(client):
    app_module.app.state.njt_static_status = "loading"
    res = await client.get("/api/njt-stops")
    assert res.status_code == 503
    assert "loading" in res.json()["detail"].lower()


async def test_njt_stops_served_revalidated_bare_and_cached_stamped_when_ready(client):
    # Port Jervis stations report MAIN/BERG, which is what the feed says: Port
    # Jervis has no route id of its own (see njt_static.derive_njt_stop_routes).
    njt_generations.install(
        app_module.app.state,
        njt_generations.from_tables(
            stops=NJT_STOPS,
            station_routes={"109": ["1"], "112": ["1", "13"]},
            content="5eed" * 16,
        ),
    )
    res = await client.get("/api/njt-stops")
    assert res.status_code == 200
    assert res.json() == [
        {**NJT_STOPS["109"], "routes": ["1"]},
        {**NJT_STOPS["112"], "routes": ["1", "13"]},
    ]
    # RELEASE 2, STEP 3: the bare URL is revalidated (no-cache, a validator, the stamp), and
    # only the URL that names the generation keeps the hour. Before Step 3 the bare URL was
    # max-age=3600, so a reload within the hour could take the old table from the cache.
    assert res.headers["cache-control"] == "no-cache"
    assert res.headers["x-static-generations"] == "njt=5eed5eed5eed5eed"
    assert res.headers["etag"].startswith('"5eed5eed5eed5eed.')
    stamped = await client.get("/api/njt-stops?g=5eed5eed5eed5eed")
    assert stamped.headers["cache-control"] == "public, max-age=3600"
    assert stamped.content == res.content
    # NO wheelchair KEY. NJ Transit publishes no accessibility data, so the marker
    # must not carry a False a client would read as "not accessible".
    assert "wheelchair" not in res.json()[0]


async def test_njt_stops_failed_serves_empty_under_no_cache(client):
    app_module.app.state.njt_static_status = "failed"
    app_module.app.state.njt_stops = {}
    res = await client.get("/api/njt-stops")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


async def test_njt_stops_not_configured_serves_empty_under_no_cache(client):
    # NOT a 503: nothing is coming, so promising data would lie. And not a cached
    # empty either: a process restart with credentials must be picked up.
    app_module.app.state.njt_static_status = "not-configured"
    app_module.app.state.njt_stops = {}
    res = await client.get("/api/njt-stops")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


# ---------------- /api/njt-routes (15c) ----------------

NJT_ROUTES = [
    {
        "route": "1",
        "name": "Northeast Corridor",
        # THE SHORT NAME arrived on claude/mr3-rail: the map's commuter rail tag prints a
        # short branch code and the brief says NJ Transit's comes from this column, not from a
        # hand-written table. Updated here rather than relaxed, which is what these exact-dict
        # guards are for.
        "short_name": "NEC",
        "color": "EF3E42",
        "text_color": None,
        "polylines": [[[40.7, -74.0], [40.71, -74.01]]],
    },
    {
        "route": "10",
        "name": "North Jersey Coast Line",
        "short_name": "NJCL",
        "color": "03A3DF",
        # Two polylines: the Long Branch and Bay Head legs, which the dedup keeps
        # apart. A client draws both or the line stops short of a real terminus.
        "text_color": None,
        "polylines": [[[40.3, -74.0], [40.2, -74.0]], [[40.3, -74.0], [40.1, -74.1]]],
    },
]


async def test_njt_routes_503_while_loading(client):
    app_module.app.state.njt_static_status = "loading"
    res = await client.get("/api/njt-routes")
    assert res.status_code == 503
    assert "loading" in res.json()["detail"].lower()


async def test_njt_routes_served_revalidated_bare_and_cached_stamped_when_ready(client):
    njt_generations.install(
        app_module.app.state, njt_generations.from_tables(routes=NJT_ROUTES, content="5eed" * 16)
    )
    res = await client.get("/api/njt-routes")
    assert res.status_code == 200
    assert res.json() == NJT_ROUTES
    # Release 2, Step 3: the bare URL revalidates; the stamped URL keeps the hour.
    assert res.headers["cache-control"] == "no-cache"
    assert res.headers["x-static-generations"] == "njt=5eed5eed5eed5eed"
    stamped = await client.get("/api/njt-routes?g=5eed5eed5eed5eed")
    assert stamped.headers["cache-control"] == "public, max-age=3600"
    # NO system KEY, unlike /api/railroad-routes: LIRR and MNR route ids collide
    # with each other and NJ Transit's do not collide with themselves.
    assert "system" not in res.json()[0]
    # THE SHORT NAME IS SERVED AND IS ADDITIVE. A payload built before the field existed still
    # validates and reads None, which matters because this answer is client-cached for an hour
    # (at the URL that names its publication):
    # a browser holding yesterday's copy must not start failing on a field just added.
    assert [row["short_name"] for row in res.json()] == ["NEC", "NJCL"]
    before = {k: v for k, v in NJT_ROUTES[0].items() if k != "short_name"}
    assert models.NjtRoute.model_validate(before).short_name is None
    # text_color survives as null rather than being filled in on the way out: this
    # feed publishes it empty on every route and the client computes its own ink.
    assert res.json()[0]["text_color"] is None


async def test_njt_routes_serve_an_empty_list_when_the_publication_had_no_shapes(client):
    """A 200 with [], not a 503 and not an error: shapes.txt is optional, so a
    publication without it is a ready group with nothing to draw."""
    njt_generations.install(
        app_module.app.state, njt_generations.from_tables(routes=[], content="5eed" * 16)
    )
    res = await client.get("/api/njt-routes")
    assert res.status_code == 200
    assert res.json() == []
    # A READY empty list, so it is stamped like any ready answer (Release 2, Step 3), and the
    # stamped URL keeps the hour, as the bare URL did before Step 3.
    assert res.headers["x-static-generations"] == "njt=5eed5eed5eed5eed"
    stamped = await client.get("/api/njt-routes?g=5eed5eed5eed5eed")
    assert stamped.headers["cache-control"] == "public, max-age=3600"


async def test_njt_routes_failed_serves_empty_under_no_cache(client):
    app_module.app.state.njt_static_status = "failed"
    app_module.app.state.njt_routes = []
    res = await client.get("/api/njt-routes")
    assert res.status_code == 200
    assert res.json() == []
    # THE DISTINCTION THE TEST ABOVE MAKES REAL: both serve [], and only the
    # header says whether a browser may keep it. A failed load that cached its
    # empty answer for an hour would mask the retry that fixes it.
    assert res.headers.get("cache-control") == "no-cache"


async def test_njt_routes_not_configured_serves_empty_under_no_cache(client):
    app_module.app.state.njt_static_status = "not-configured"
    app_module.app.state.njt_routes = []
    res = await client.get("/api/njt-routes")
    assert res.status_code == 200
    assert res.json() == []
    assert res.headers.get("cache-control") == "no-cache"


async def test_status_publishes_the_njt_group_state(client):
    app_module.app.state.njt_static_status = "not-configured"
    res = await client.get("/api/status")
    assert res.status_code == 200
    # Published DISTINCTLY from failed, which is the whole point: an operator
    # reading "failed" would go looking for a broken upstream.
    assert res.json()["njt_static"] == "not-configured"


async def test_njt_static_warmup_publishes_its_memory_reading(monkeypatch):
    """Q6 at the cold start: the archive's first last_build_memory is the warmup's own two
    readings, before its attempt and after it (Release 2, Step 1)."""
    import static_refresh

    _njt_configured(monkeypatch)
    loaded = njt_generations.from_parse(NJT_STATIC_DATA)

    async def fake_load():
        return loaded

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", fake_load)
    readings = iter([{"vm_rss_kb": 100, "vm_hwm_kb": 110}, {"vm_rss_kb": 200, "vm_hwm_kb": 250}])
    monkeypatch.setattr(static_refresh, "read_memory", lambda *_args: next(readings))
    app = _fake_app(njt_static_status="loading")
    app.state.static_refresh = static_refresh.RefreshWorker(app)
    await app_module._warm_njt_static(app)
    assert app.state.static_refresh.njt.last_build_memory == {
        "vm_rss_kb_before": 100,
        "vm_rss_kb_after": 200,
        "vm_hwm_kb_before": 110,
        "vm_hwm_kb_after": 250,
    }


async def test_njt_static_warmup_loading_to_ready(monkeypatch):
    _njt_configured(monkeypatch)
    loaded = njt_generations.from_parse(NJT_STATIC_DATA)

    async def fake_load():
        return loaded

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", fake_load)
    app = _fake_app(njt_static_status="loading")
    await app_module._warm_njt_static(app)

    assert app.state.njt_static_status == "ready"
    # ONE GENERATION, ASSIGNED WHOLE (Release 2, Step 1): the loader's own object, its
    # promoted_at stamped at the assignment, and NO WHOLE PARSE beside it (Q14), where
    # this test used to assert app.state.njt_static["calendar_dates"] for 15b. 15b joins
    # against the trip index below, which is all the parse it ever read.
    held = app.state.static["njt"]
    assert held.identity.content == loaded.identity.content
    assert held.identity.promoted_at is not None
    assert not hasattr(app.state, "njt_static")
    assert held.stops == NJT_STATIC_DATA["stops"]
    # And the derived indexes 15b and the panel era read.
    assert held.station_routes == {"112": ["1"], "109": ["1"]}
    assert held.trips["T1"]["short_name"] == "3800"
    # The names a train with no stop to name is told by (feeds.njt._destination).
    assert held.lines == {"1": "Northeast Corridor"}
    assert [call["trip_id"] for call in held.stop_schedule["112"]] == ["T1"]
    # 15c's route lines are built with the rest, from the same already-parsed tables.
    # NJT_STATIC_DATA carries no shapes at all, which is a real publication shape
    # (shapes.txt is optional) and the one that proves the warmup still reaches
    # ready: an empty routes list, never a failed group.
    assert held.routes == []


async def test_njt_static_warmup_builds_route_lines_when_the_publication_has_shapes(monkeypatch):
    """The other half of the warmup's geometry wiring: given shapes, app.state
    carries drawable lines, so /api/njt-routes has something to serve. Asserted at
    the warmup rather than only at the builder, because a builder nobody calls
    draws nothing."""
    _njt_configured(monkeypatch)

    async def fake_load():
        return njt_generations.from_parse(
            {
                **NJT_STATIC_DATA,
                "trips": {"T1": {**NJT_STATIC_DATA["trips"]["T1"], "shape_id": "s1"}},
                # A REAL BEND, not three collinear points: the builder simplifies before
                # it draws, and a midpoint on the straight line between its neighbours
                # is exactly what simplification is for. Bending it keeps this test
                # about the wiring rather than about the tolerance.
                "shapes": {"s1": [[40.7, -74.0], [40.71, -74.05], [40.72, -74.02]]},
            }
        )

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", fake_load)
    app = _fake_app(njt_static_status="loading")
    await app_module._warm_njt_static(app)

    assert app.state.njt_static_status == "ready"
    assert app.state.static["njt"].routes == [
        {
            "route": "1",
            "name": "Northeast Corridor",
            # The builder carries route_short_name on its own, because `name` above is
            # long-name-else-short-name and can never be the short one while a long name
            # exists (it does on all twelve routes).
            "short_name": "NEC",
            "color": "EF3E42",
            "text_color": None,
            "polylines": [[[40.7, -74.0], [40.71, -74.05], [40.72, -74.02]]],
        }
    ]


async def test_njt_warmup_without_credentials_is_terminal_and_touches_nothing(monkeypatch):
    """THE 15a CREDENTIALS DECISION, at the warmup boundary.

    The loader must not even be CALLED: the check runs before the retry loop, so an
    unconfigured deployment never enters one, never mints, and never fetches. A
    loader that raised would be caught and retried; one that is never invoked
    cannot be. And the coroutine RETURNS rather than sleeping, because credentials
    are read from the environment at boot and cannot appear mid-process.
    """
    _njt_unconfigured(monkeypatch)

    async def must_not_run():
        raise AssertionError("the loader must not be called without credentials")

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", must_not_run)
    app = _fake_app(njt_static_status="loading")

    # await, not create_task: reaching this line at all proves it returned rather
    # than entering the retry loop, and asyncio.wait_for would hide that.
    await asyncio.wait_for(app_module._warm_njt_static(app), timeout=5)
    assert app.state.njt_static_status == "not-configured"


async def test_njt_warmup_treats_a_late_not_configured_as_terminal_too(monkeypatch):
    """Belt and braces. If the loader raises NjtNotConfigured from somewhere the
    pre-check could not see, the answer must still be the terminal state rather
    than a failure that retries forever against an endpoint that would reject it."""
    _njt_configured(monkeypatch)

    async def raise_not_configured():
        raise app_module.njt_static.njt_auth.NjtNotConfigured("gone")

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", raise_not_configured)
    app = _fake_app(njt_static_status="loading")
    await asyncio.wait_for(app_module._warm_njt_static(app), timeout=5)
    assert app.state.njt_static_status == "not-configured"


async def test_njt_static_warmup_empty_result_is_failed_then_recovers(monkeypatch):
    # Single system, same as PATH and the ferry: an empty load drives FAILED (the
    # endpoint serves no-cache []), and a later retry with data recovers to READY.
    _njt_configured(monkeypatch)
    monkeypatch.setattr(app_module, "STATIC_RETRY_S", 0.01)
    gate = {"ok": False}

    async def gated_load():
        return njt_generations.from_parse(NJT_STATIC_DATA) if gate["ok"] else None

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", gated_load)
    app = _fake_app(njt_static_status="loading")
    task = asyncio.create_task(app_module._warm_njt_static(app))
    try:
        for _ in range(200):
            if app.state.njt_static_status == "failed":
                break
            await asyncio.sleep(0.005)
        assert app.state.njt_static_status == "failed"
        gate["ok"] = True
        for _ in range(200):
            if app.state.njt_static_status == "ready":
                break
            await asyncio.sleep(0.005)
        assert app.state.njt_static_status == "ready"
        assert app.state.static["njt"].stops == NJT_STATIC_DATA["stops"]
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


# ---------------- NJ Transit stops no trip calls at (2026-11-06) ----------------
#
# THE RENUMBERED PUBLICATION BEHIND #426 parses to 229 stops, and 65 of them are
# light-rail rows (routes 4, 12 and 16, which run zero trips in this rail feed) that
# no trip calls at. The warmup serves only called-at stops as stations
# (njt_static.served_stops) and leaves the parse whole.

# VERBATIM FROM THE 2026-11-06 stops.txt, header and CRLF included: the two Penn
# stations the trip below calls at, and the two Newark light-rail platforms that no
# trip calls at, sharing one coordinate about 104 m from Newark Penn.
_RENUMBERED_STOPS = (
    "\r\n".join(
        [
            "stop_id,stop_code,stop_name,stop_desc,stop_lat,stop_lon,zone_id,stop_url,"
            "location_type,parent_station,stop_timezone,wheelchair_boarding",
            '105,NY,"NEW YORK PENN STATION","NYP",40.750046,-73.992358,329,,,,,',
            '107,NP,"NEWARK PENN STATION","NWK",40.734221,-74.164554,336,,,,,',
            '26326,30771,"PENN STATION LIGHT RAIL DEPARTURE","30771",40.73481,-74.163603,336,,,,,',
            '42545,31061,"PENN STATION LIGHT RAIL ARRIVAL","31061",40.73481,-74.163603,0,,,,,',
        ]
    )
    + "\r\n"
)


def _renumbered_publication(now: float) -> bytes:
    """A whole NJ Transit archive around _RENUMBERED_STOPS: one Northeast Corridor
    trip (route 9, its id since the renumbering) from Newark Penn to New York Penn, and
    route 12, Newark Light Rail, published with no trips, as the real one is.

    THE SERVICE DATES ARE RELATIVE TO `now` because the warmup's loader reads the wall
    clock, and its service-date guard refuses a publication whose schedule has expired.
    The shape draws (two points, referenced by the trip), so the cached check records
    nothing degraded and the archive is the ordinary healthy case in every way but the
    one under test."""
    dates = [time.strftime("%Y%m%d", time.localtime(now + days * 86400)) for days in (0, 1, 30)]
    members = {
        "agency.txt": (
            "agency_id,agency_name,agency_url,agency_timezone\r\n"
            "NJT,NJ TRANSIT,https://www.njtransit.com,America/New_York\r\n"
        ),
        "routes.txt": (
            "route_id,route_short_name,route_long_name,route_type,route_color,route_text_color\r\n"
            "9,NEC,Northeast Corridor,113,DD3439,\r\n"
            "12,NLR,Newark Light Rail,113,009AD1,\r\n"
        ),
        "stops.txt": _RENUMBERED_STOPS,
        "trips.txt": (
            "route_id,service_id,trip_id,trip_headsign,direction_id,trip_short_name,shape_id\r\n"
            "9,SVC1,T1,NEW YORK PENN STATION,0,3800,s9\r\n"
        ),
        "stop_times.txt": (
            "trip_id,arrival_time,departure_time,stop_id,stop_sequence\r\n"
            "T1,07:00:00,07:00:00,107,1\r\n"
            "T1,07:20:00,07:20:00,105,2\r\n"
        ),
        "calendar_dates.txt": (
            "service_id,date,exception_type\r\n" + "".join(f"SVC1,{d},1\r\n" for d in dates)
        ),
        "shapes.txt": (
            "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon\r\n"
            "s9,1,40.734221,-74.164554\r\n"
            "s9,2,40.750046,-73.992358\r\n"
        ),
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, body in members.items():
            zf.writestr(name, body)
    return buf.getvalue()


async def test_njt_light_rail_rows_no_trip_calls_at_stay_in_the_parse_and_are_not_stations(
    client, cache, monkeypatch, tmp_path
):
    """THE RULE, END TO END. A stop no scheduled trip calls at is absent from
    /api/njt-stops and is "Unknown NJ Transit stop" on /api/njt-arrivals, while the two
    Penn stations the trip calls at are served with their route. AND THE PARSE IS WHOLE:
    the parse the builder reads (njt_static._parse_open) still carries both light-rail
    rows, because the contract monitor shares that parser and has to see the publication
    as published. Since Release 2, Step 1 no whole parse is kept on app.state (Q14), so
    that half is asserted on the builder's parse of the same archive.

    Through the REAL loader from a cached archive that is fresh and valid, so nothing is
    downloaded and no request is allowed. That is what makes the whole-parse assertion
    about njt_static's own parse rather than about a dict a fake loader handed over: a
    filter moved into the parser turns it red, where a faked load could not see one."""
    configure_njt(monkeypatch)
    monkeypatch.setattr(njt_auth, "TOKEN_CACHE", njt_auth.TokenCache())
    # RECORDED AS WELL AS RAISED: load_njt_static's download arm catches any exception
    # and falls back to the cached copy, so a raise alone would be swallowed and a
    # request this test forbids would pass unseen. The list is what is asserted.
    sent: list[str] = []

    async def no_network(url, form, timeout_s):
        sent.append(url)
        raise AssertionError(f"no NJ Transit request is allowed here, but {url!r} was sent")

    monkeypatch.setattr(njt_auth, "_httpx_post", no_network)
    zip_path = tmp_path / "gtfs_njt.zip"
    zip_path.write_bytes(_renumbered_publication(time.time()))
    monkeypatch.setattr(app_module.njt_static, "NJT_STATIC_ZIP", zip_path)
    # The cached check records into module state that outlives the app; a fresh map
    # keeps this test's record out of every other test.
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})
    app = app_module.app
    for name, value in (
        ("njt_static_status", "loading"),
        ("njt_arrivals", {}),
    ):
        monkeypatch.setattr(app.state, name, value, raising=False)

    await asyncio.wait_for(app_module._warm_njt_static(app), timeout=5)

    assert sent == []
    assert app.state.njt_static_status == "ready"
    # NOT VACUOUS: both light-rail rows really are in the parsed archive, and no trip
    # calls at either of them, which is the world the rule is about.
    with zipfile.ZipFile(zip_path) as zf:
        assert set(app_module.njt_static._parse_open(zf)["stops"]) == {
            "105",
            "107",
            "26326",
            "42545",
        }
    assert set(app.state.static["njt"].station_routes) == {"105", "107"}

    res = await client.get("/api/njt-stops")
    assert res.status_code == 200
    assert {stop["id"]: stop["routes"] for stop in res.json()} == {"105": ["9"], "107": ["9"]}

    cache["njt"].update(data=[], fetched_at=time.time(), error=None)
    for stop_id in ("26326", "42545"):
        res = await client.get(f"/api/njt-arrivals/{stop_id}")
        assert res.status_code == 404
        assert res.json()["detail"] == f"Unknown NJ Transit stop {stop_id}."
    res = await client.get("/api/njt-arrivals/107")
    assert res.status_code == 200
    # The publication's "NEWARK PENN STATION", as njt_static.display_name presents it.
    assert res.json()["stop_name"] == "Newark Penn Station"


async def test_an_njt_load_whose_stop_times_came_up_empty_still_serves_every_parsed_stop(
    monkeypatch,
):
    """A FILTER THAT LEAVES NOTHING FILTERS NOTHING, the empty-index way. load_njt_static
    keeps a group whose stop_times.txt parsed to no rows ready, on the promise that its
    stops still place markers; an index with nothing in it says nothing about which
    stops are called at, and the called-at rule applied to it would serve a ready group
    with no stations at all and hand the realtime decoder no stop to place a train at."""
    _njt_configured(monkeypatch)

    async def fake_load():
        return njt_generations.from_parse({**NJT_STATIC_DATA, "stop_times": {}})

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", fake_load)
    app = _fake_app(njt_static_status="loading")
    await app_module._warm_njt_static(app)

    assert app.state.njt_static_status == "ready"
    assert app.state.static["njt"].station_routes == {}
    assert app.state.static["njt"].stops == NJT_STATIC_DATA["stops"]


async def test_an_njt_load_whose_trips_call_at_no_parsed_stop_still_serves_every_parsed_stop(
    monkeypatch,
):
    """A FILTER THAT LEAVES NOTHING FILTERS NOTHING, the non-empty-index way. A
    publication renumbered in stops.txt (Penn Stations 105 and 107, verbatim names) whose
    stop_times.txt still calls at the old ids (112 then 109) yields an index that is NOT
    empty and names no parsed stop. validate_njt_publication accepted exactly this on
    2026-11-06, because it does not join stops.txt to stop_times.txt. Filtered, the group
    would reach ready with no stations, every arrivals id a 404 and every realtime call
    dropped; before the rule it served both stations and placed trains, and so it must
    still."""
    _njt_configured(monkeypatch)
    renumbered = {
        "105": {"id": "105", "name": "NEW YORK PENN STATION", "lat": 40.750046, "lon": -73.992358},
        "107": {"id": "107", "name": "NEWARK PENN STATION", "lat": 40.734221, "lon": -74.164554},
    }

    async def fake_load():
        return njt_generations.from_parse({**NJT_STATIC_DATA, "stops": renumbered})

    monkeypatch.setattr(app_module.njt_static, "load_njt_static", fake_load)
    app = _fake_app(njt_static_status="loading")
    await app_module._warm_njt_static(app)

    assert app.state.njt_static_status == "ready"
    held = app.state.static["njt"]
    # NOT VACUOUS: the index is not empty (so this is not the empty-index case above),
    # and it names no parsed stop, so the called-at rule alone would serve nothing.
    assert held.station_routes == {"112": ["1"], "109": ["1"]}
    assert not set(held.station_routes) & set(renumbered)
    assert held.stops == renumbered


# ---------------------------------------------------------------------------
# THE ACCEPTANCE CASE, IN THE AUDITOR'S TERMS (contract 6.1)
#
#   "other healthy contributors remain distinguishable"
#
# The clause is the reason SystemFreshness needed a content clock at all, and the
# point of asserting it here is that it must be A FACT ABOUT A FIELD rather than an
# inference a reader draws. The world is built the way F03's reproduction builds
# its own: the committed subway capture, shifted whole so its header sits exactly
# ten minutes behind the poll clock, driven through the real refresh path and served
# through the real ASGI app. Nothing is stubbed but the socket.
# ---------------------------------------------------------------------------

_STALE_LAG_S = 600.0
_FIXTURES = Path(__file__).parent / "fixtures"


def _shift_capture(raw: bytes, base_now: float, lag_s: float) -> bytes:
    """The committed capture with every timestamp moved so its header sits exactly
    `lag_s` before `base_now`. One constant delta, so the feed stays internally
    consistent and only its AGE changes: this is a feed that is old, not a feed that
    is wrong."""
    from google.transit import gtfs_realtime_pb2 as pb

    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    delta = int(round(base_now - lag_s)) - int(feed.header.timestamp)
    feed.header.timestamp = int(feed.header.timestamp) + delta
    for entity in feed.entity:
        if entity.HasField("trip_update"):
            tu = entity.trip_update
            if tu.timestamp:
                tu.timestamp += delta
            for stu in tu.stop_time_update:
                for field in ("arrival", "departure"):
                    if stu.HasField(field):
                        event = getattr(stu, field)
                        if event.HasField("time") and event.time:
                            event.time += delta
        if entity.HasField("vehicle") and entity.vehicle.timestamp:
            entity.vehicle.timestamp += delta
    return feed.SerializeToString()


async def test_acceptance_other_healthy_contributors_remain_distinguishable(
    client, cache, monkeypatch
):
    """One contributor serving ten-minute-old content while the others are current.

    THE OLD FEED IS VALID AND ITS FETCH SUCCEEDS, which is the whole difficulty: the
    per-system machinery before 6.1 could only express a FAILED poll, so a feed that
    kept returning the same old bytes successfully was indistinguishable from a fresh
    one. `ok` is true for every group here and every fetched_at is stamped now; the
    only thing that separates the stale contributor from the healthy ones is the
    field this contract added.
    """
    now = 5_000_000.0
    monkeypatch.setattr(app_module.time, "time", lambda: now)
    stops = json.loads((_FIXTURES / "subway_1_7_s_stops.json").read_text())
    hold(
        app_module.app.state,
        subway_stops=stops,
        subway_static_status="ready",
    )
    raw = (_FIXTURES / "subway_1_7_s.pb").read_bytes()
    stale_bytes = _shift_capture(raw, now, _STALE_LAG_S)
    fresh_bytes = _shift_capture(raw, now, 5.0)

    # EACH GROUP GETS ITS OWN STATIONS, and that is what makes the contributor rule
    # DISTINGUISHABLE FROM THE ENVELOPE AGGREGATE. The first version of this test fed
    # identical bytes to all eight, so every group contributed at every station, the
    # contributing minimum equalled the aggregate everywhere, and a handler that
    # ignored the contributor rule entirely and served entry["feed_timestamp"] passed
    # it. That was measured: replacing _oldest_contributing_content_at with
    # `entry.get("feed_timestamp")` left the whole suite green. Splitting the stations
    # between the stale group and the fresh ones is the smallest world in which the
    # two answers differ, so the rule is now pinned rather than assumed.
    # Split on the ARRIVALS station ids, which are parent-station ids derived from the
    # platform suffix and are not the static stops table's keys.
    _probe_arrivals = feeds._decode_feed(fresh_bytes, stops, "ACE", now)[1]
    _served_stations = sorted(_probe_arrivals)
    assert len(_served_stations) > 3, "the capture must serve several stations"
    ace_only = set(_served_stations[: len(_served_stations) // 2])

    def _restrict(arrivals, keep):
        return {sid: buckets for sid, buckets in arrivals.items() if (sid in ace_only) == keep}

    async def fetch(stops_arg, client_arg):
        by_group, arrivals_by_group, ts_by_group = {}, {}, {}
        for group in feeds.SUBWAY_FEED_URLS:
            stale = group == "ACE"
            body = stale_bytes if stale else fresh_bytes
            trains, arrivals, feed_ts = feeds._decode_feed(body, stops_arg, group, now)
            by_group[group] = trains
            # ACE serves only the first half of the stations; the seven healthy groups
            # serve only the second. No station has both, so a board is dated by the
            # group that actually feeds it or the rule is broken.
            arrivals_by_group[group] = _restrict(arrivals, keep=stale)
            ts_by_group[group] = feed_ts
        flat = [t for g in by_group.values() for t in g]
        return (
            flat,
            feeds.combine_group_arrivals(arrivals_by_group),
            min(ts_by_group.values()),
            [],
            by_group,
            arrivals_by_group,
            ts_by_group,
        )

    monkeypatch.setattr(app_module, "fetch_subway_trains", fetch)
    await app_module._refresh_subways(app_module.app, client=None)

    body = (await client.get("/api/subways")).json()
    systems = body["systems"]

    # (a) EVERY CONTRIBUTOR LOOKS HEALTHY BY EVERY PRE-6.1 MEASURE. This is the trap
    # the acceptance clause is about, so it is asserted rather than assumed.
    assert all(block["ok"] for block in systems.values())
    assert all(block["fetched_at"] == now for block in systems.values())
    assert all(block["retained_since"] is None for block in systems.values())

    # (b) AND THE STALE ONE IS DISTINGUISHABLE, in a field, by name.
    assert systems["ACE"]["feed_timestamp"] == now - _STALE_LAG_S
    healthy = {g: b["feed_timestamp"] for g, b in systems.items() if g != "ACE"}
    assert set(healthy.values()) == {now - 5.0}, healthy
    assert systems["ACE"]["feed_timestamp"] < min(healthy.values())
    # Ten minutes apart, which no other field on this block can express.
    assert min(healthy.values()) - systems["ACE"]["feed_timestamp"] == _STALE_LAG_S - 5.0

    # (c) /api/status AND THE ENVELOPE AGREE ABOUT WHICH ONE IT IS. The operator
    # surface and the rider-facing envelope disagreeing about a lagging feed is the
    # shape of F10, and this is the same claim made one level down.
    status = (await client.get("/api/status")).json()
    assert status["feeds"]["subways"]["feed_age_s"] == pytest.approx(_STALE_LAG_S, abs=1.0)
    assert body["feed_timestamp"] == systems["ACE"]["feed_timestamp"]

    # (d) TWO BOARDS, AND THEY DISAGREE. This is the clause that reaches a rider, and
    # the only one that can tell the contributor rule from the envelope aggregate: one
    # station is fed by ACE alone and the other by the seven healthy groups, so a
    # handler serving entry["feed_timestamp"] would give both the same number and a
    # handler applying the rule gives them numbers ten minutes apart.
    by_system = app_module.app.state.subway_arrivals_by_system
    ace_rows = by_system.get("ACE") or {}
    healthy_rows = by_system.get("NQRW") or {}
    assert ace_rows and healthy_rows, "the split produced no contributors"
    ace_station = sorted(ace_rows)[0]
    healthy_station = sorted(healthy_rows)[0]
    assert ace_station not in healthy_rows, "the split leaked: no station may have both"
    hold(
        app_module.app.state,
        subway_stations={
            sid: {"name": "Under test", "lat": 40.7, "lon": -74.0}
            for sid in (ace_station, healthy_station)
        },
    )

    stale_board = (await client.get(f"/api/subway-arrivals/{ace_station}")).json()
    fresh_board = (await client.get(f"/api/subway-arrivals/{healthy_station}")).json()

    assert sorted(stale_board["systems"]) == ["ACE"]
    assert "ACE" not in fresh_board["systems"]
    assert stale_board["feed_timestamp"] == now - _STALE_LAG_S
    assert fresh_board["feed_timestamp"] == now - 5.0
    # THE WHOLE CLAUSE IN ONE LINE: the two boards differ by the injected lag, and the
    # envelope's own number is the stale one, so a handler that reached for it would
    # have made the healthy board lie.
    assert fresh_board["feed_timestamp"] - stale_board["feed_timestamp"] == _STALE_LAG_S - 5.0
    assert body["feed_timestamp"] != fresh_board["feed_timestamp"]
    assert stale_board["served_at"] == now and fresh_board["served_at"] == now

    # Every row each board serves is dated, and neither envelope claims to be fresher
    # than the rows it carries. An envelope may be OLDER than all of them, which is
    # deliberate: a contributor with rows at a station participates in the clock even
    # when its own rows lose the per-station trim, because the alternative is letting
    # the survivors vouch for a group still behind them. The union rule cannot
    # overstate freshness, which is the only direction that is safe.
    for board in (stale_board, fresh_board):
        rows = [r for bucket in board["directions"].values() for r in bucket]
        assert rows, "a board under test served no arrivals"
        assert all(r["observed_at"] is not None for r in rows)
        assert board["feed_timestamp"] <= min(r["observed_at"] for r in rows)


async def test_railroad_arrivals_take_their_own_system_content_clock(
    client, railroad_state, cache, monkeypatch
):
    """THE SINGLE-SYSTEM HALF OF THE SAME CLAUSE, which nothing pinned.

    routes/railroad.py says the aggregate's clock "would let a healthy LIRR speak for a
    frozen MNR", and until this test nothing checked it: the four single-system arrivals
    endpoints could have served the envelope's number and the suite would have stayed
    green. A frozen Metro-North beside a current LIRR is the world where the two answers
    differ, and Metro-North is also where the answer must be NULL rather than a number,
    because its header is not a usable freshness signal at all.
    """
    entry = cache["railroads"]
    entry.update(data=[], fetched_at=2000.0, feed_timestamp=1995.0, error=None)
    entry["systems"] = {
        "LIRR": {
            "fetched_at": 2000.0,
            "feed_timestamp": 1995.0,
            "ok": True,
            "retained_since": None,
            "routes": None,
        },
        "MNR": {
            "fetched_at": 1400.0,
            "feed_timestamp": None,  # excluded from the freshness systems by measurement
            "ok": False,
            "retained_since": 1400.0,
            "routes": None,
        },
    }

    lirr = (await client.get("/api/railroad-arrivals/LIRR/12")).json()
    mnr = (await client.get("/api/railroad-arrivals/MNR/1")).json()

    assert lirr["feed_timestamp"] == 1995.0
    # NOT the aggregate's 1995.0, which is exactly the substitution the comment warns
    # about: a healthy LIRR vouching for a system that cannot be dated at all.
    assert mnr["feed_timestamp"] is None
    assert lirr["fetched_at"] == 2000.0 and mnr["fetched_at"] == 1400.0
    assert sorted(lirr["systems"]) == ["LIRR"] and sorted(mnr["systems"]) == ["MNR"]
    assert mnr["systems"]["MNR"]["retained_since"] == 1400.0
    # served_at is stamped on every arrivals response, which three of the five
    # endpoints had no test for.
    for board in (lirr, mnr):
        assert board["served_at"] is not None and board["served_at"] > 0


async def test_every_arrivals_endpoint_stamps_served_at(
    client, subway_state, railroad_state, path_rt_state, cache
):
    """models.py claims "a test pins that a served response never carries None for it".
    It was true of two of the five endpoints. This makes it true of all five."""
    cache["subways"].update(data=[], fetched_at=1234.0, error=None)
    cache["railroads"].update(data=[], fetched_at=1234.0, error=None)
    cache["path"].update(data=[], fetched_at=1234.0, error=None)
    paths = (
        "/api/subway-arrivals/A01",
        "/api/railroad-arrivals/LIRR/12",
        "/api/path-arrivals/26733",
    )
    for path in paths:
        body = (await client.get(path)).json()
        assert body["served_at"] is not None, path
        assert body["served_at"] > 0, path


async def test_retained_rows_are_stamped_retained_and_flip_back_on_the_next_decode(
    client, cache, monkeypatch
):
    """Q3, end to end: `retained` wins the provenance field, and only while it is true.

    The audit's retention contract says a carried-forward row must be drawn AS stale,
    and the freshness contract says the same thing in the payload: "not in the current
    decode" is the fact that changes what a rider should believe, so it overrides
    whatever the row was when it was decoded. Before this, only alerts were stamped and
    a carried GPS train still claimed `reported` a poll after its feed went down.

    THE FLIP BACK IS THE HALF WORTH TESTING. A stamp that never clears would be a
    different bug wearing the same label: a system that recovers must stop calling its
    fresh rows retained on the very next poll that decodes.
    """
    monkeypatch.setattr(app_module.time, "time", lambda: 1000.0)
    hold(
        app_module.app.state,
        subway_stops={"127": {"name": "Times Sq", "lat": 40.7, "lon": -74.0}},
        subway_static_status="ready",
    )
    healthy = _subway_fetch({"ACE": [_train("ACE", "ace-1")], "NQRW": [_train("NQRW", "n-1")]}, [])
    monkeypatch.setattr(app_module, "fetch_subway_trains", healthy)
    await app_module._refresh_subways(app_module.app, client=None)

    body = (await client.get("/api/subways")).json()
    # These rows are SEEDED rather than decoded, so their provenance is the model
    # default; what matters is that it is not `retained` and that it comes back.
    decoded_provenance = {t["provenance"] for t in body["data"]}
    assert decoded_provenance == {"unknown"}
    assert "retained" not in decoded_provenance, "a fresh poll is not retained"

    # ACE goes down. Its trains are carried forward, and they must now say so.
    monkeypatch.setattr(app_module.time, "time", lambda: 1060.0)
    monkeypatch.setattr(
        app_module, "fetch_subway_trains", _subway_fetch({"NQRW": [_train("NQRW", "n-2")]}, ["ACE"])
    )
    await app_module._refresh_subways(app_module.app, client=None)

    body = (await client.get("/api/subways")).json()
    by_trip = {t["trip_id"]: t for t in body["data"]}
    assert by_trip["ace-1"]["provenance"] == "retained", "a carried row still claimed its decode"
    assert by_trip["n-2"]["provenance"] != "retained", "a healthy group is untouched by the stamp"
    assert cache["subways"]["systems"]["ACE"]["retained_since"] == 1060.0
    # The arrivals index is carried by the same merge and takes the same stamp.
    ace_arrivals = app_module.app.state.subway_arrivals_by_system.get("ACE") or {}
    rows = [r for station in ace_arrivals.values() for b in station.values() for r in b]
    assert rows and all(r["provenance"] == "retained" for r in rows)

    # ACE recovers. The stamp clears on the poll that decodes, not a poll later.
    monkeypatch.setattr(app_module.time, "time", lambda: 1120.0)
    monkeypatch.setattr(
        app_module,
        "fetch_subway_trains",
        _subway_fetch({"ACE": [_train("ACE", "ace-2")], "NQRW": [_train("NQRW", "n-3")]}, []),
    )
    await app_module._refresh_subways(app_module.app, client=None)

    body = (await client.get("/api/subways")).json()
    assert {t["provenance"] for t in body["data"]} == decoded_provenance, (
        "the stamp outlived the outage it describes"
    )
    assert cache["subways"]["systems"]["ACE"]["retained_since"] is None


async def test_alerts_envelope_content_clock_equals_the_alerts_observed_at(
    client, alerts_cache, monkeypatch
):
    """AlertFeed.feed_timestamp is the clock the alerts decoder already reads.

    6.1 declared this field and left it with no writer, so /api/alerts served null
    forever while its own comment called it "the alert feeds' content time". That was
    not merely an unfilled field: feeds/alerts.py justifies returning no clock for NJ
    Transit's served-empty body by saying the fact "belongs to the envelope's
    feed_timestamp", and an envelope field nothing fills satisfies nothing.

    THE CLOCK AND THE ROWS MUST AGREE, which is what makes this checkable rather than
    decorative: every alert carries observed_at from its feed's header, so the
    envelope's content time is the oldest of exactly those numbers.
    """
    header = 1000.0
    alert = {**ALERT, "observed_at": header, "provenance": "reported"}
    alerts_cache.update(alerts=[alert], fetched_at=1200.0, active=1, suppressed=0)
    alerts_cache["health"]["MNR"]["content_at"] = header
    alerts_cache["health"]["MNR"]["fresh_at"] = 1200.0

    body = (await client.get("/api/alerts")).json()
    served = body["alerts"]
    assert served, "the envelope served no alerts"
    assert body["feed_timestamp"] == min(a["observed_at"] for a in served)
    assert body["feed_timestamp"] == header
    # And the per-system block carries the same number for the system that produced it.
    assert body["systems"]["MNR"]["feed_timestamp"] == header
    # The content clock is NOT the poll clock: 200 seconds of lag are expressible on
    # this envelope now, which is the whole point of the field.
    assert body["fetched_at"] - body["feed_timestamp"] == 200.0


async def test_a_served_empty_alerts_feed_reports_no_content_clock(
    client, alerts_cache, monkeypatch
):
    """N4's state, and the one case where None is the answer rather than a gap.

    A zero-byte 200 from NJ Transit's alerts endpoint means zero alerts, and it
    carries no header to read, so the decoder returns None for the clock. The entry
    still dates the SERVE through fetched_at; what it cannot report is a generation
    time nobody sent. Asserting that keeps the honest null distinguishable from the
    unfilled null 6.1 shipped.
    """
    assert feeds._decode_alerts(b"", "njt", 1000.0) == ([], 0, None)
    alerts_cache.update(alerts=[], fetched_at=1200.0, active=0, suppressed=0)
    body = (await client.get("/api/alerts")).json()
    assert body["alerts"] == []
    assert body["feed_timestamp"] is None, "no alert, no row, nothing to date"
    assert body["fetched_at"] == 1200.0, "but the serve is still dated"
