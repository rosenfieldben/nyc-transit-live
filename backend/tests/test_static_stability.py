"""Under ONE static generation, live state behaves exactly as it did before generations
existed (Release 2, Step 4a; "Open at the build", item 51's last sentence).

The live-state rule drops things at a swap: anchors, retained trains, PATH's identities. A
judgement of "another generation" that read true between two polls of one would drop them on
every poll, and riders would lose the glide and every train of a failed feed. So this module
runs one script of eight polls with feeds failing on some of them and compares everything
the rule could touch with LITERALS TAKEN FROM THE SAME SCRIPT ON THE FORK POINT'S CODE
(cb1b8d8, which had no generations), where this file runs unchanged beside the pin's.

It is written against nothing the branch added: the real warmups load the pin's archives
through its fake sockets, the real refreshers poll, and what is read is the live state both
trees keep under the same names. To take the literals again on another tree, run
`python tests/test_static_stability.py` there (from backend/): it prints them.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys
import time
import types
from pathlib import Path

if __name__ == "__main__":  # run as a script on another tree: its backend, then its tests
    sys.path[:0] = [str(Path(__file__).resolve().parent.parent), str(Path(__file__).parent)]

import httpx
import pytest
import test_static_answers_pin as pin
from test_static_answers_pin import NOW, _feed, _update, _vehicle, world  # noqa: F401 (fixture)

import feeds
import main
import pollers
import warmups
from feeds import path as path_feed
from feeds.ferry import FERRY_RT_BASE
from feeds.railroad import RAILROAD_FEED_URLS
from feeds.subway import SUBWAY_FEED_URLS

pytestmark = pytest.mark.anyio

URLS = {
    "1-7+S": SUBWAY_FEED_URLS["1-7+S"],
    "ACE": SUBWAY_FEED_URLS["ACE"],
    "LIRR": RAILROAD_FEED_URLS["LIRR"],
    "MNR": RAILROAD_FEED_URLS["MNR"],
    "PATH": path_feed.PATH_RT_URL,
    "boats": f"{FERRY_RT_BASE}/vehicleposition",
    "docks": f"{FERRY_RT_BASE}/tripupdate",
}


@pytest.fixture
def anyio_backend():
    return "asyncio"


def seeds() -> dict:
    """The state the lifespan makes and these polls read, before any warmup."""
    return {
        "static": {},
        "subway_static_status": "loading",
        "railroad_static_status": "loading",
        "path_static_status": "loading",
        "ferry_static_status": "loading",
        "path_identity": feeds.new_path_identity_state("t"),
        "feed_cache": {
            name: main._fresh_entry()
            for name in ("buses", "subways", "railroads", "path", "ferry", "njt")
        },
    }


async def warm(app) -> None:
    """The four groups' real warmups, over whatever archives the world serves."""
    await asyncio.gather(
        warmups._warm_subway_static(app),
        warmups._warm_railroad_static(app),
        warmups._warm_path_static(app),
        warmups._warm_ferry_static(app),
    )


REFRESHERS = {
    "subway": pollers._refresh_subways,
    "railroads": pollers._refresh_railroads,
    "path": pollers._refresh_path,
    "ferry": pollers._refresh_ferry,
}


async def poll(app, *families: str) -> None:
    """One poll of each family (all four by default), through the real fetch and decode."""
    async with httpx.AsyncClient() as client:
        for family in families or REFRESHERS:
            await REFRESHERS[family](app, client)


# ---------------------------------------------------------------------------
# The script
# ---------------------------------------------------------------------------


def calls(trip: str, route: str, *stops: tuple[str, int], **more):
    return _update(trip, route, *stops, **more)


def under_way(trip: str, route: str, *stops: tuple[str, int]):
    """A subway trip that says it began an hour before NOW. Without a start the decode takes
    a first listed stop far ahead for a train that has not left yet, and draws nothing."""
    entity = _update(trip, route, *stops)
    entity.trip_update.trip.start_date = "20261222"  # NOW is noon Eastern on this day
    entity.trip_update.trip.start_time = "11:00:00"
    return entity


# (seconds after NOW, the feeds that answer 500, what the others carry). A feed not named
# answers what it answered last.
SCRIPT = [
    (
        0,
        (),
        {
            "1-7+S": [under_way("1-a", "1", ("103N", 90), ("101N", 900))],
            "ACE": [under_way("A-a", "A", ("A27N", 30), ("A02N", 1000))],
            "LIRR": [calls("GO5_2", "5", ("8", 30), ("12", 1000), direction=1)],
            "MNR": [calls("1544", "2", ("56", 30), ("4", 1000))],
            "PATH": [
                calls("h1", "862", ("26733", 30), direction=1),
                calls("h2", "862", ("26734", 200), direction=0),
            ],
            "boats": [_vehicle("f1", "", 40.715, -73.975)],
            "docks": [calls("f1", "", ("4", 50), ("20", 1000)), calls("f3", "", ("20", 500))],
        },
    ),
    (
        40,  # each of the first trains leaves its first stop: every anchor is made here
        (),
        {
            "ACE": [under_way("A-a", "A", ("A02N", 1000))],
            "LIRR": [calls("GO5_2", "5", ("12", 1000), direction=1)],
            "MNR": [calls("1544", "2", ("4", 1000))],
            "PATH": [
                calls("h3", "862", ("26729", 400), direction=1),
                calls("h4", "862", ("26734", 200), direction=0),
            ],
        },
    ),
    (
        60,
        ("ACE", "MNR", "docks"),
        {"PATH": [calls("h5", "862", ("26729", 410), direction=1)]},
    ),
    (
        120,  # 1-a leaves 103N; the failing three are retained for a second poll
        ("ACE", "MNR", "PATH"),
        {
            "1-7+S": [under_way("1-a", "1", ("101N", 900))],
            "docks": [calls("f1", "", ("20", 1010))],
        },
    ),
    (
        140,  # they answer again, and each train still has the anchor it had
        (),
        {
            "ACE": [
                under_way("A-a", "A", ("A02N", 1005)),
                under_way("A-b", "A", ("A27S", 700)),
            ],
            "MNR": [calls("1544", "2", ("4", 1005))],
            "PATH": [calls("h6", "862", ("26729", 420), direction=1)],
        },
    ),
    (160, ("ACE", "LIRR", "docks"), {}),
    (
        780,  # 620 s on: past the cap, so ACE's and LIRR's rows are dropped
        ("ACE", "LIRR"),
        {
            "PATH": [calls("h7", "862", ("26734", 900), direction=1)],
            "boats": [],
            "docks": [calls("f1", "", ("20", 1020))],
        },
    ),
    (800, (), {}),
]


def _at(when: float | None) -> str:
    return "-" if when is None else f"{when - NOW:g}"


def _train(row: dict, *more: str) -> str:
    """One train as the live-state rule could change it."""
    place = f"{row['latitude']:g},{row['longitude']:g}"
    anchor = "none"
    if row.get("prev_lat") is not None:
        anchor = f"{row['prev_lat']:g},{row['prev_lon']:g}@{_at(row['prev_time'])}"
    name = row.get("id") or row["trip_id"]
    where = f"{name} {row.get('stop_name')} {place}"
    return " ".join((where, f"from {anchor}", row["provenance"], *more))


def _rows(what: str, index: dict | None) -> list[str]:
    """An arrivals index: every stop's buckets, and in each the rows' times and provenance."""
    return [
        f"{what} rows {stop} {bucket}: "
        + ", ".join(f"{_at(row['arrival'])} {row['provenance']}" for row in buckets[bucket])
        for stop, buckets in sorted((index or {}).items())
        for bucket in sorted(buckets)
        if buckets[bucket]
    ]


def _retained(entry: dict) -> str:
    return ", ".join(
        f"{name} {'ok' if block['ok'] else 'failing'} since {_at(block['retained_since'])}"
        for name, block in sorted((entry["systems"] or {}).items())
        if name in URLS and not block["ok"]
    )


def snapshot(state) -> list[str]:
    cache = state.feed_cache
    lines = [f"subway {_train(row)}" for row in cache["subways"]["data"] or []]
    lines += _rows("subway", state.subway_arrivals)
    lines.append(f"subway kept {_retained(cache['subways'])}")
    lines += [f"railroad {_train(row)}" for row in cache["railroads"]["data"] or []]
    for system, index in sorted(state.railroad_arrivals.items()):
        lines += _rows(system, index)
    lines.append(f"railroad kept {_retained(cache['railroads'])}")
    # The anchor memory itself, which the next poll reads.
    for memory in ("subway_positions", "railroad_positions"):
        held = getattr(state, memory)
        lines.append(f"{memory} " + ", ".join(sorted(str(key) for key in held)))
    lines += [f"path {_train(row)}" for row in cache["path"]["data"] or []]
    lines += _rows("path", state.path_arrivals)
    identity = state.path_identity
    known = " ".join(sorted(identity["identities"]))
    lines.append(f"path identities {identity['epoch']} {identity['seq']}: {known}")
    lines += [f"ferry {row['trip_id']} {row['route_id']}" for row in cache["ferry"]["data"] or []]
    lines += _rows("ferry", state.ferry_arrivals)
    return lines


async def run_script(held_world, clock: list[float], feed_bodies: dict) -> list[list[str]]:
    app = types.SimpleNamespace(state=types.SimpleNamespace(**seeds()))
    await warm(app)
    taken = []
    for after, failing, bodies in SCRIPT:
        clock[0] = NOW + after
        for name, entities in bodies.items():
            feed_bodies[URLS[name]] = _feed(*entities, header_age_s=-after)
        held_world.refused = {URLS[name] for name in failing}
        await poll(app)
        taken.append(snapshot(app.state))
    return taken


@pytest.fixture
def stage(world, monkeypatch):  # noqa: F811
    """The pin's world with a clock and feed bodies this module moves."""
    clock = [NOW]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    bodies = {}
    monkeypatch.setattr(pin, "FEEDS", bodies)
    return types.SimpleNamespace(world=world, clock=clock, bodies=bodies)


# ---------------------------------------------------------------------------
# The fork point's answers
# ---------------------------------------------------------------------------

# Taken by running this file as a script on cb1b8d8, under three hash seeds. NOT TO BE
# REGENERATED on a tree whose polls changed: a line that moves is a rider's row that moved.
FORK_POINT: list[list[str]] = [
    [
        "subway 1-a 238 St 40.8847,-73.9009 from none placed",
        "subway A-a 42 St-Port Authority Bus Terminal 40.7573,-73.9897 from none placed",
        "subway rows 101 Northbound: 900 reported",
        "subway rows 103 Northbound: 90 reported",
        "subway rows A02 Northbound: 1000 reported",
        "subway rows A27 Northbound: 30 reported",
        "subway kept ",
        "railroad GO5_2 Hicksville 40.7672,-73.5285 from none placed",
        "railroad 1544 Fordham 40.8615,-73.8906 from none placed",
        "LIRR rows 12 Inbound: 1000 reported",
        "LIRR rows 8 Inbound: 30 reported",
        "MNR rows 4 Inbound: 1000 reported",
        "MNR rows 56 Inbound: 30 reported",
        "railroad kept ",
        "subway_positions 1-a, A-a",
        "railroad_positions ('LIRR', 'GO5_2'), ('MNR', '1544')",
        "path t-1 Newark 40.7345,-74.1637 from none placed",
        "path t-2 World Trade Center 40.7127,-74.0119 from none placed",
        "path rows 26733 To New York: 30 reported",
        "path rows 26734 To New Jersey: 200 reported",
        "path identities t 2: t-1 t-2",
        "ferry f1 ER",
        "ferry rows 20 East River: 1000 reported",
        "ferry rows 20 South Brooklyn: 500 reported",
        "ferry rows 4 East River: 50 reported",
    ],
    [
        "subway 1-a 238 St 40.8847,-73.9009 from none placed",
        "subway A-a Inwood-207 St 40.8681,-73.9199 from 40.7573,-73.9897@30 placed",
        "subway rows 101 Northbound: 900 reported",
        "subway rows 103 Northbound: 90 reported",
        "subway rows A02 Northbound: 1000 reported",
        "subway kept ",
        "railroad GO5_2 Jamaica 40.6996,-73.8086 from 40.7672,-73.5285@30 placed",
        "railroad 1544 Harlem-125 St 40.8052,-73.9391 from 40.8615,-73.8906@30 placed",
        "LIRR rows 12 Inbound: 1000 reported",
        "MNR rows 4 Trains: 1000 reported",
        "railroad kept ",
        "subway_positions 1-a, A-a",
        "railroad_positions ('LIRR', 'GO5_2'), ('MNR', '1544')",
        "path t-1 Journal Square 40.733,-74.0629 from 40.7345,-74.1637@30 placed",
        "path t-2 World Trade Center 40.7127,-74.0119 from none placed",
        "path rows 26729 To New York: 400 reported",
        "path rows 26734 To New Jersey: 200 reported",
        "path identities t 2: t-1 t-2",
        "ferry f1 ER",
        "ferry rows 20 East River: 1000 reported",
        "ferry rows 20 South Brooklyn: 500 reported",
        "ferry rows 4 East River: 50 reported",
    ],
    [
        "subway 1-a 238 St 40.8847,-73.9009 from none placed",
        "subway A-a Inwood-207 St 40.8681,-73.9199 from 40.7573,-73.9897@30 retained",
        "subway rows 101 Northbound: 900 reported",
        "subway rows 103 Northbound: 90 reported",
        "subway rows A02 Northbound: 1000 retained",
        "subway kept ACE failing since 60",
        "railroad GO5_2 Jamaica 40.6996,-73.8086 from 40.7672,-73.5285@30 placed",
        "railroad 1544 Harlem-125 St 40.8052,-73.9391 from 40.8615,-73.8906@30 retained",
        "LIRR rows 12 Inbound: 1000 reported",
        "MNR rows 4 Trains: 1000 retained",
        "railroad kept MNR failing since 60",
        "subway_positions 1-a, A-a",
        "railroad_positions ('LIRR', 'GO5_2'), ('MNR', '1544')",
        "path t-1 Journal Square 40.733,-74.0629 from 40.7345,-74.1637@30 placed",
        "path rows 26729 To New York: 410 reported",
        "path identities t 2: t-1 t-2",
        "ferry f1 ER",
        "ferry rows 20 East River: 1000 reported",
        "ferry rows 20 South Brooklyn: 500 reported",
    ],
    [
        "subway 1-a Van Cortlandt Park-242 St 40.8892,-73.8986 from 40.8847,-73.9009@90 placed",
        "subway A-a Inwood-207 St 40.8681,-73.9199 from 40.7573,-73.9897@30 retained",
        "subway rows 101 Northbound: 900 reported",
        "subway rows A02 Northbound: 1000 retained",
        "subway kept ACE failing since 60",
        "railroad GO5_2 Jamaica 40.6996,-73.8086 from 40.7672,-73.5285@30 placed",
        "railroad 1544 Harlem-125 St 40.8052,-73.9391 from 40.8615,-73.8906@30 retained",
        "LIRR rows 12 Inbound: 1000 reported",
        "MNR rows 4 Trains: 1000 retained",
        "railroad kept MNR failing since 60",
        "subway_positions 1-a, A-a",
        "railroad_positions ('LIRR', 'GO5_2'), ('MNR', '1544')",
        "path t-1 Journal Square 40.733,-74.0629 from 40.7345,-74.1637@30 placed",
        "path rows 26729 To New York: 410 reported",
        "path identities t 2: t-1 t-2",
        "ferry f1 ER",
        "ferry rows 20 East River: 1010 reported",
    ],
    [
        "subway 1-a Van Cortlandt Park-242 St 40.8892,-73.8986 from 40.8847,-73.9009@90 placed",
        "subway A-a Inwood-207 St 40.8681,-73.9199 from 40.7573,-73.9897@30 placed",
        "subway A-b 42 St-Port Authority Bus Terminal 40.7573,-73.9897 from none placed",
        "subway rows 101 Northbound: 900 reported",
        "subway rows A02 Northbound: 1005 reported",
        "subway rows A27 Southbound: 700 reported",
        "subway kept ",
        "railroad GO5_2 Jamaica 40.6996,-73.8086 from 40.7672,-73.5285@30 placed",
        "railroad 1544 Harlem-125 St 40.8052,-73.9391 from 40.8615,-73.8906@30 placed",
        "LIRR rows 12 Inbound: 1000 reported",
        "MNR rows 4 Trains: 1005 reported",
        "railroad kept ",
        "subway_positions 1-a, A-a, A-b",
        "railroad_positions ('LIRR', 'GO5_2'), ('MNR', '1544')",
        "path t-1 Journal Square 40.733,-74.0629 from 40.7345,-74.1637@30 placed",
        "path rows 26729 To New York: 420 reported",
        "path identities t 2: t-1 t-2",
        "ferry f1 ER",
        "ferry rows 20 East River: 1010 reported",
    ],
    [
        "subway 1-a Van Cortlandt Park-242 St 40.8892,-73.8986 from 40.8847,-73.9009@90 placed",
        "subway A-a Inwood-207 St 40.8681,-73.9199 from 40.7573,-73.9897@30 retained",
        "subway A-b 42 St-Port Authority Bus Terminal 40.7573,-73.9897 from none retained",
        "subway rows 101 Northbound: 900 reported",
        "subway rows A02 Northbound: 1005 retained",
        "subway rows A27 Southbound: 700 retained",
        "subway kept ACE failing since 160",
        "railroad 1544 Harlem-125 St 40.8052,-73.9391 from 40.8615,-73.8906@30 placed",
        "railroad GO5_2 Jamaica 40.6996,-73.8086 from 40.7672,-73.5285@30 retained",
        "LIRR rows 12 Inbound: 1000 retained",
        "MNR rows 4 Trains: 1005 reported",
        "railroad kept LIRR failing since 160",
        "subway_positions 1-a, A-a, A-b",
        "railroad_positions ('LIRR', 'GO5_2'), ('MNR', '1544')",
        "path t-1 Journal Square 40.733,-74.0629 from 40.7345,-74.1637@30 placed",
        "path rows 26729 To New York: 420 reported",
        "path identities t 2: t-1",
        "ferry f1 ER",
        "ferry rows 20 East River: 1010 reported",
    ],
    [
        "subway 1-a Van Cortlandt Park-242 St 40.8892,-73.8986 from 40.8847,-73.9009@90 placed",
        "subway rows 101 Northbound: 900 reported",
        "subway kept ACE failing since -",
        "railroad 1544 Harlem-125 St 40.8052,-73.9391 from 40.8615,-73.8906@30 placed",
        "MNR rows 4 Trains: 1005 reported",
        "railroad kept LIRR failing since -",
        "subway_positions 1-a",
        "railroad_positions ('MNR', '1544')",
        "path t-1 World Trade Center 40.7127,-74.0119 from 40.733,-74.0629@420 placed",
        "path rows 26734 To New York: 900 reported",
        "path identities t 2: t-1",
        "ferry rows 20 East River: 1020 reported",
    ],
    [
        "subway 1-a Van Cortlandt Park-242 St 40.8892,-73.8986 from 40.8847,-73.9009@90 placed",
        "subway A-a Inwood-207 St 40.8681,-73.9199 from none placed",
        "subway rows 101 Northbound: 900 reported",
        "subway rows A02 Northbound: 1005 reported",
        "subway kept ",
        "railroad GO5_2 Jamaica 40.6996,-73.8086 from none placed",
        "railroad 1544 Harlem-125 St 40.8052,-73.9391 from 40.8615,-73.8906@30 placed",
        "LIRR rows 12 Inbound: 1000 reported",
        "MNR rows 4 Trains: 1005 reported",
        "railroad kept ",
        "subway_positions 1-a, A-a",
        "railroad_positions ('LIRR', 'GO5_2'), ('MNR', '1544')",
        "path t-1 World Trade Center 40.7127,-74.0119 from 40.733,-74.0629@420 placed",
        "path rows 26734 To New York: 900 reported",
        "path identities t 2: t-1",
        "ferry rows 20 East River: 1020 reported",
    ],
]


async def test_eight_polls_under_one_generation_keep_what_the_fork_point_kept(stage):
    taken = await run_script(stage.world, stage.clock, stage.bodies)
    assert len(taken) == 8
    for number, (found, expected) in enumerate(zip(taken, FORK_POINT, strict=True)):
        assert found == expected, f"poll {number}"


if __name__ == "__main__":
    import json
    import tempfile

    patch = pytest.MonkeyPatch()
    with tempfile.TemporaryDirectory() as scratch, contextlib.closing(asyncio.new_event_loop()):
        fixture = world.__wrapped__ if hasattr(world, "__wrapped__") else world
        held = fixture(Path(scratch), patch)
        ticking, answers = [NOW], {}
        patch.setattr(time, "time", lambda: ticking[0])
        patch.setattr(pin, "FEEDS", answers)
        print(json.dumps(asyncio.run(run_script(held, ticking, answers)), indent=4))
        patch.undo()
