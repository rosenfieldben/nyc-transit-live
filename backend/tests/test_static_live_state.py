"""The reader rule and the live-state rule for the subway, the railroads, PATH and the ferry
(Release 2, Step 4a; docs/design/static-refresh.md 3.1, "Open at the build" items 50 and 51,
and 70 and 76); and what their envelopes and boards name of it, and what a board asked under
another generation's stamp is answered (Step 4c, items 81, 82 and 94).

Two editions of each archive with the same ids and different names, coordinates, stop orders
and route names, the second assigned while a poll is held at its request or between two polls.
EVERY SWAP IS MADE BOTH WAYS: by hand, as Step 4a drove the rules before anything in the app
replaced one of these, and since Step 4b by the refresh worker's own check of a publisher that
has put edition two in the place of one. The real refreshers poll, through a client whose
transport answers bodies this module writes, and the boards are asked over HTTP.

Every place a row or a board could take from the wrong edition differs between the two: a
name ends in "one" or "two", a latitude begins 40 or 41, PATH's line runs the other way, and
the subway's and the ferry's trips are another route's.
"""

from __future__ import annotations

import asyncio
import threading
import types
from collections.abc import Callable
from dataclasses import replace

import httpx
import pytest
from test_static_answers_pin import NOW, _feed, _update, _vehicle
from test_static_builders import (
    ROUTES,
    STOP_TIMES,
    TABLES,
    TRIPS,
    _build,
    _table,
    _write,
    caches,  # noqa: F401
)
from test_static_stability import REFRESHERS, URLS, under_way
from test_static_stamp import (  # noqa: F401  (rows_world is a fixture)
    STAMP_A,
    STAMP_B,
    TU_NOW,
    _generation_b,
    rows_world,
)

import feeds
import main
import njt_auth
import pollers
import static_generations
import static_refresh
from feeds.subway import SUBWAY_FEED_URLS
from static_shared import Answer

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------------------
# Two editions
# ---------------------------------------------------------------------------

LIRR, MNR = "railroad_LIRR", "railroad_MNR"
FAMILY = {"subway": "subway", LIRR: "railroads", MNR: "railroads", "path": "path", "ferry": "ferry"}

# What edition two changes besides the names test_static_builders changes.
ALSO = {
    "subway": {"trips": _table(TRIPS, "A,wk,s1,,0,1..N03R")},
    "path": {"stop_times": _table(STOP_TIMES, "p1,781719,1", "p1,781718,2")},
    "ferry": {
        "routes": _table(ROUTES, "SB,SB,South Brooklyn,FFD100,000000"),
        "trips": _table(TRIPS, "SB,wk,f1,Bay Ridge,0,F1"),
    },
}


# The id one station of each archive has in editions one and two, and in the edition
# "renumbered", which is edition two but for it. The second of BOARDS' station, but PATH's and
# the ferry's, by the same length.
RENUMBERED = {
    "subway": ("101", "109"),
    LIRR: ("12", "13"),
    MNR: ("12", "13"),
    "path": ("26729", "26799"),
    "ferry": ("20", "21"),
}


def moved_north(stops: str) -> str:
    """A stops table one degree north: no coordinate of edition one is edition two's."""
    return stops.replace(",40.", ",41.")


@pytest.fixture
def editions(tmp_path):
    """write(archive, edition): that edition's archive, on disk."""

    def write(archive: str, edition: str):
        more = {}
        if edition != "one":
            stops = moved_north(TABLES[archive]("two")["stops"])
            more = {"stops": stops, **ALSO.get(archive, {})}
        if edition == "renumbered":
            old, new = RENUMBERED[archive]
            tables = {**TABLES[archive]("two"), **more}
            more = {
                name: text.replace(old, new)
                for name, text in tables.items()
                if name in ("stops", "stop_times", "transfers")
            } | {name: text for name, text in more.items() if name in ("trips", "routes")}
        return _write(
            tmp_path / f"{archive}-{edition}.zip",
            archive,
            "one" if edition == "one" else "two",
            **more,
        )

    return write


# ---------------------------------------------------------------------------
# The app, polled by hand
# ---------------------------------------------------------------------------


class Stage:
    """The real app with these systems' state fresh, the clock, and what the feeds answer."""

    def __init__(self, editions, clock: list[float], how: str) -> None:
        self.app = main.app
        self.state = main.app.state
        self.editions = editions
        self.how = how
        self.clock = clock
        self.bodies: dict[str, list] = {}
        self.refused: set[str] = set()
        self.during: Callable[[], None] | None = None

    def assign(self, edition: str, *archives: str) -> None:
        """Make this edition the one readers hold for these archives (all five by default). The
        first is a cold start's, assigned by hand; another is assigned as the test's
        parameter says."""
        if edition == "one" or self.how == "by hand":
            built = [
                _build(archive, self.editions(archive, edition)) for archive in archives or FAMILY
            ]
            static_generations.assign(self.app, *built, now=self.clock[0])
            return
        for archive in archives or FAMILY:
            self.refresh(archive, edition)

    def refresh(self, archive: str, edition: str) -> None:
        """One check of the refresh worker's, to its end, of a publisher serving `edition`.

        In a loop of its own while this one waits, so that a swap comes at the instant a test
        makes it, inside a request handler or between two lines, as one made by hand does."""
        body = self.editions(archive, edition).read_bytes()

        async def ask(url, held):
            return Answer(body)

        async def no_sleep(_seconds):
            raise AssertionError("the cold start has settled")

        io = static_refresh.RefreshIO(clock=lambda: self.clock[0], ask=ask, sleep=no_sleep)
        found: list = []

        def check() -> None:
            worker = static_refresh.RefreshWorker(self.app, io)
            found.append(asyncio.run(worker.check_public(archive, "timer")))

        thread = threading.Thread(target=check)
        thread.start()
        thread.join(30)
        assert found == ["promoted"]

    def live(self, archive: str):
        return self.state.static[archive]

    def rows(self, archive: str):
        """The generation this archive's live rows are recorded under."""
        return self.state.rows_generations.get(archive)

    async def answer(self, request: httpx.Request) -> httpx.Response:
        if self.during is not None:  # the poll is held at its request: now, once
            swap, self.during = self.during, None
            swap()
        name = {url: name for name, url in URLS.items()}.get(
            str(request.url.copy_with(query=None)), "a subway group this module leaves quiet"
        )
        if name in self.refused:
            return httpx.Response(500, request=request)
        body = _feed(*self.bodies.get(name, ()), header_age_s=int(NOW - self.clock[0]))
        return httpx.Response(200, content=body, request=request)

    async def poll(
        self,
        family: str,
        at: float = 0,
        *,
        failing: tuple[str, ...] = (),
        during: Callable[[], None] | None = None,
        at_once: bool = False,
        **bodies: list,
    ) -> list[dict]:
        """One poll `at` seconds after NOW; the rows its envelope then serves. `during` runs
        while its first request is out, or `at_once`, the first time it lets go of the loop."""
        self.clock[0] = NOW + at
        self.bodies.update(bodies)
        self.refused, self.during = set(failing), during
        async with httpx.AsyncClient(transport=httpx.MockTransport(self.answer)) as client:
            if at_once and during is not None:
                self.during = None
                asyncio.get_running_loop().call_soon(during)
            await REFRESHERS[family](self.app, client)
        assert self.during is None, "the poll sent no request, so nothing held it"
        return self.served(family)

    def served(self, family: str) -> list[dict]:
        name = {"subway": "subways"}.get(family, family)
        return self.state.feed_cache[name]["data"] or []


@pytest.fixture(params=["by hand", "by the refresh"])
def stage(request, editions, caches, monkeypatch):  # noqa: F811
    clock = [NOW]
    for name, value in {
        "static": {},
        "rows_generations": {},
        **dict.fromkeys(static_generations.GROUPS, "loading"),
        "njt_static_status": "not-configured",
        "poll_wake": None,
        "bus_index_task": None,
        "path_identity": feeds.new_path_identity_state("t"),
        "feed_cache": {
            name: main._fresh_entry()
            for name in ("buses", "subways", "railroads", "path", "ferry", "njt")
        },
        **{
            name: {}
            for name in (
                "subway_arrivals",
                "subway_arrivals_by_system",
                "subway_positions",
                "railroad_arrivals",
                "railroad_positions",
                "path_arrivals",
                "ferry_arrivals",
            )
        },
        **{f"{name}_feed_health": None for name in ("subway", "railroad", "path", "ferry")},
        "subway_unmapped_routes": None,
    }.items():
        monkeypatch.setattr(main.app.state, name, value, raising=False)
    monkeypatch.setattr(main.time, "time", lambda: clock[0])
    assert SUBWAY_FEED_URLS["ACE"] == URLS["ACE"]
    return Stage(editions, clock, request.param)


async def get(path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://swap") as http:
        return await http.get(path)


# One station of each archive, by the path of its board, and what each edition calls it.
BOARDS = {
    "subway": ("/api/subway-arrivals/101", "Van Cortlandt {}"),
    LIRR: ("/api/railroad-arrivals/LIRR/12", "Jamaica {}"),
    MNR: ("/api/railroad-arrivals/MNR/12", "Jamaica MNR {}"),
    "path": ("/api/path-arrivals/26729", "Journal Sq {}"),
    "ferry": ("/api/ferry-arrivals/20", "E 34 {}"),
}


async def board(archive: str) -> tuple[str, dict[str, list[float]]]:
    """(the station's name, {bucket: seconds after NOW of each row}) as its board serves it."""
    answer = await get(BOARDS[archive][0])
    assert answer.status_code == 200, answer.text
    body = answer.json()
    name = body["station_name"] if archive == "subway" else body["stop_name"]
    buckets = body["routes"] if archive == "ferry" else body["directions"]
    return name, {
        bucket: [row["arrival"] - NOW for row in rows] for bucket, rows in buckets.items() if rows
    }


def named(archive: str, edition: str) -> str:
    return BOARDS[archive][1].format(edition)


def two_calls(first: int, second: int) -> dict[str, list]:
    """Every feed's one trip, still to call at its archive's first stop, then its second."""
    return {
        "1-7+S": [under_way("s1", "1", ("103N", first), ("101N", second))],
        "LIRR": [_update("t1", "5", ("8", first), ("12", second), direction=1)],
        "MNR": [_update("t1", "5", ("8", first), ("12", second), direction=1)],
        "PATH": [_update("h1", "862", ("26733", first), direction=1)],
        "boats": [_vehicle("f1", "", 40.71, -73.99)],
        "docks": [_update("f1", "", ("18", first), ("20", second))],
    }


def one_call(second: int) -> dict[str, list]:
    """The same trips once each has left its first stop, which the feed no longer lists."""
    return {
        "1-7+S": [under_way("s1", "1", ("101N", second))],
        "LIRR": [_update("t1", "5", ("12", second), direction=1)],
        "MNR": [_update("t1", "5", ("12", second), direction=1)],
        "PATH": [_update("h2", "862", ("26729", second), direction=1)],
        "boats": [_vehicle("f1", "", 40.72, -73.98)],
        "docks": [_update("f1", "", ("20", second))],
    }


def of(system: str, rows: list[dict]) -> list[dict]:
    return [row for row in rows if row["system"] == system]


def drawn(train: dict) -> tuple:
    """Everything of a drawn train that a static table gave it."""
    return train["stop_name"], train["latitude"], train["prev_lat"]


# ---------------------------------------------------------------------------
# The reader rule: a poll held at its request across a swap
# ---------------------------------------------------------------------------


async def test_a_subway_poll_held_across_a_swap_finishes_under_the_generation_it_took(stage):
    stage.assign("one")
    one = stage.live("subway")
    trains = await stage.poll(
        "subway", during=lambda: stage.assign("two", "subway"), **two_calls(-30, 900)
    )
    # Its position, its anchor and its rows are all edition one's, though two is live.
    assert [drawn(train) for train in trains] == [("238 St one", 40.87, None)]
    assert stage.live("subway") is not one and stage.rows("subway") is one
    assert await board("subway") == ("Van Cortlandt one", {"Northbound": [900.0]})
    # The next poll takes edition two, and its rows and its board are that one's.
    trains = await stage.poll("subway", 20)
    assert [drawn(train)[:2] for train in trains] == [("238 St two", 41.87)]
    assert stage.rows("subway") is stage.live("subway")
    assert await board("subway") == ("Van Cortlandt two", {"Northbound": [900.0]})


@pytest.mark.parametrize("at_once", [False, True], ids=["at its request", "at its first await"])
async def test_a_railroad_poll_takes_both_systems_generations_before_its_fetch(stage, at_once):
    """Both are replaced while the first request is out, or the first time the poll lets go of
    the loop. One that took either after that would draw its trains one degree north."""
    stage.assign("one")
    held = {archive: stage.live(archive) for archive in (LIRR, MNR)}
    trains = await stage.poll(
        "railroads",
        during=lambda: stage.assign("two", LIRR, MNR),
        at_once=at_once,
        **two_calls(30, 900),
    )
    assert {train["system"]: drawn(train) for train in trains} == {
        "LIRR": ("Hicksville one", 40.7, None),
        "MNR": ("Hicksville MNR one", 40.7, None),
    }
    assert {archive: stage.rows(archive) for archive in held} == held
    for archive in held:
        assert stage.live(archive) is not held[archive]
        name, rows = await board(archive)
        assert name == named(archive, "one") and sum(rows.values(), []) == [900.0]
    trains = await stage.poll("railroads", 20)
    assert {train["system"]: train["latitude"] for train in trains} == {"LIRR": 41.7, "MNR": 41.7}


async def test_paths_matcher_reads_the_station_order_the_decode_read(stage):
    """Edition two's line runs the other way, so by its order the train at Journal Sq is not
    the one that was at Newark, one stop back. The poll that decoded under edition one matches
    under edition one: the same identity, moved one station on, anchored at Newark."""
    stage.assign("one")
    (train,) = await stage.poll("path", **two_calls(30, 900))
    assert (train["id"], *drawn(train)) == ("t-1", "Newark one", 40.73, None)

    (train,) = await stage.poll(
        "path", 40, during=lambda: stage.assign("two", "path"), **one_call(400)
    )
    assert (train["id"], *drawn(train)) == ("t-1", "Journal Sq one", 40.72, 40.73)
    assert stage.rows("path") is not stage.live("path")
    assert (await board("path"))[0] == "Journal Sq one"


async def test_a_ferry_poll_joins_its_trips_and_routes_from_the_generation_it_took(stage):
    """The trip is the East River's in edition one and South Brooklyn's in two. The boats and
    the docks are decoded from two bodies, and both name it as edition one does."""
    stage.assign("one")
    (boat,) = await stage.poll(
        "ferry", during=lambda: stage.assign("two", "ferry"), **two_calls(30, 900)
    )
    assert boat["route_id"] == "ER"
    assert await board("ferry") == ("E 34 one", {"East River": [900.0]})
    (boat,) = await stage.poll("ferry", 20)
    assert boat["route_id"] == "SB"
    assert await board("ferry") == ("E 34 two", {"South Brooklyn": [900.0]})


async def test_a_subway_poll_judges_a_swap_by_the_generation_it_took(stage):
    """Rows are held under edition one, a poll is out, and edition two is assigned while it
    waits. The poll decoded under the generation its rows were decoded under, so for it nothing
    has been swapped: its train keeps its anchor and the failing group its retained trains.
    The next poll is the first under another, and drops both."""
    ace = {"ACE": [under_way("a1", "A", ("103N", 50), ("101N", 700))]}
    stage.assign("one")
    await stage.poll("subway", **two_calls(30, 900), **ace)
    trains = await stage.poll(
        "subway",
        40,
        failing=("ACE",),
        during=lambda: stage.assign("two", "subway"),
        **one_call(900),
    )
    assert {train["trip_id"]: drawn(train) for train in trains} == {
        "s1": ("Van Cortlandt one", 40.88, 40.87),
        "a1": ("238 St one", 40.87, None),
    }
    assert await board("subway") == ("Van Cortlandt one", {"Northbound": [700.0, 900.0]})
    (train,) = await stage.poll("subway", 60, failing=("ACE",))
    assert (train["trip_id"], *drawn(train)) == ("s1", "Van Cortlandt two", 41.88, None)


async def test_a_railroad_poll_judges_a_swap_by_the_generations_it_took(stage):
    stage.assign("one")
    await stage.poll("railroads", **two_calls(30, 900))
    trains = await stage.poll(
        "railroads", 40, during=lambda: stage.assign("two", LIRR, MNR), **one_call(900)
    )
    assert {train["system"]: drawn(train) for train in trains} == {
        "LIRR": ("Jamaica one", 40.6, 40.7),
        "MNR": ("Jamaica MNR one", 40.6, 40.7),
    }
    trains = await stage.poll("railroads", 60)
    assert {train["system"]: drawn(train) for train in trains} == {
        "LIRR": ("Jamaica two", 41.6, None),
        "MNR": ("Jamaica MNR two", 41.6, None),
    }


# ---------------------------------------------------------------------------
# The live-state rule: a board between a swap and the next poll
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("archive", FAMILY)
async def test_a_board_names_its_rows_from_the_rows_generation(stage, archive):
    """Between a swap and the next decoded poll the static endpoint serves the new edition and
    the board still names the rows it holds as the edition they were decoded under does."""
    stage.assign("one")
    await stage.poll(FAMILY[archive], **one_call(900))
    before = await board(archive)
    assert before[0] == named(archive, "one") and sum(before[1].values(), []) == [900.0]

    stage.assign("two", archive)
    assert await board(archive) == before
    assert stage.rows(archive) is not stage.live(archive)

    await stage.poll(FAMILY[archive], 20)
    after = await board(archive)
    assert after[0] == named(archive, "two") and sum(after[1].values(), []) == [900.0]


async def test_a_subway_board_asks_the_rows_generation_which_feeds_it_expects(stage):
    """A board names every feed group its station's routes belong to and is only as fresh as
    the oldest. By edition one 101 is the 1's; by edition two it is the A's, whose group has
    not decoded since. Until a poll decodes under two, the rows held are the 1's alone."""
    path = BOARDS["subway"][0]

    async def expected() -> tuple[list[str], float]:
        body = (await get(path)).json()
        return sorted(body["systems"]), body["fetched_at"] - NOW

    stage.assign("one")
    await stage.poll("subway", **one_call(900))
    await stage.poll("subway", 20, failing=("ACE",))
    assert await expected() == (["1-7+S"], 20)
    stage.assign("two", "subway")
    assert await expected() == (["1-7+S"], 20)
    await stage.poll("subway", 40, failing=("ACE",))
    assert await expected() == (["1-7+S", "ACE"], 0)


@pytest.mark.parametrize("archive", FAMILY)
async def test_status_names_the_generation_held_and_not_the_rows(stage, archive):
    """The rows' generation names boards and nothing else: from the instant of the swap
    /api/status publishes the one the static endpoints serve."""
    stage.assign("one")
    await stage.poll(FAMILY[archive], **one_call(900))
    stage.clock[0] = NOW + 30
    stage.assign("two", archive)
    entry = (await get("/api/status")).json()["static_archives"][archive]
    assert entry["generation"]["sha256"] == stage.live(archive).identity.sha256
    assert entry["generation"]["sha256"] != stage.rows(archive).identity.sha256
    assert entry["last_promoted_at"] == entry["generation"]["promoted_at"] == NOW + 30


@pytest.mark.parametrize("archive", FAMILY)
async def test_rows_kept_through_a_failed_poll_keep_their_generation(stage, archive):
    """The first poll after the swap fails whole. It decoded nothing, so the rows it keeps are
    still edition one's and are named so; only a decode moves them."""
    stage.assign("one")
    await stage.poll(FAMILY[archive], **one_call(900))
    one = stage.rows(archive)
    stage.assign("two", archive)
    await stage.poll(
        FAMILY[archive], 20, failing=(*URLS, "a subway group this module leaves quiet")
    )
    assert stage.rows(archive) is one
    name, rows = await board(archive)
    assert name == named(archive, "one") and sum(rows.values(), []) == [900.0]


@pytest.mark.parametrize("archive", FAMILY)
async def test_a_board_with_no_rows_held_names_its_station_from_the_live_generation(stage, archive):
    """As at the fork point, where there was only the one."""
    stage.assign("one")
    name = {"subway": "subways"}.get(FAMILY[archive], FAMILY[archive])
    stage.state.feed_cache[name]["data"] = []  # filled, with nothing recorded beside it
    assert await board(archive) == (named(archive, "one"), {})
    stage.assign("two", archive)
    assert await board(archive) == (named(archive, "two"), {})


# ---------------------------------------------------------------------------
# The live-state rule: the first poll under another generation
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("second", ["one", "two"])
async def test_the_subways_anchors_are_dropped_at_the_first_poll_under_another(stage, second):
    """Under one generation the train that left 238 St glides from it. Under another it starts
    without an anchor: 238 St's old coordinates are no place on the new map. Another is another
    OBJECT, so the same publication built and assigned again is one too."""
    stage.assign("one")
    await stage.poll("subway", **two_calls(30, 900))
    (kept,) = await stage.poll("subway", 40, **one_call(900))
    assert drawn(kept) == ("Van Cortlandt one", 40.88, 40.87)

    stage.assign(second, "subway")
    (train,) = await stage.poll("subway", 60)
    latitude = {"one": 40.88, "two": 41.88}[second]
    assert drawn(train) == (f"Van Cortlandt {second}", latitude, None)
    # The memory the next poll reads holds this poll's stop and nothing of the old one's.
    (memory,) = stage.state.subway_positions.values()
    assert memory["lat"] == latitude and memory["anchor"] is None
    (train,) = await stage.poll("subway", 80)
    assert drawn(train) == (f"Van Cortlandt {second}", latitude, None)


async def test_one_railroads_anchors_are_dropped_and_the_others_kept(stage):
    stage.assign("one")
    await stage.poll("railroads", **two_calls(30, 900))
    await stage.poll("railroads", 40, **one_call(900))
    stage.assign("two", LIRR)
    trains = await stage.poll("railroads", 60)
    assert {train["system"]: drawn(train) for train in trains} == {
        "LIRR": ("Jamaica two", 41.6, None),
        "MNR": ("Jamaica MNR one", 40.6, 40.7),
    }


async def test_paths_identities_start_a_new_epoch(stage, monkeypatch):
    """No train of the new generation wears an identity of the old one's, whose stop ids are
    the old tables': not the old number, and not the old epoch, even where the draw repeats it."""
    stage.assign("one")
    (train,) = await stage.poll("path", **two_calls(30, 900))
    assert train["id"] == "t-1"
    draws = iter(["t", "u"])
    monkeypatch.setattr(pollers.secrets, "token_hex", lambda _n=None: next(draws))

    stage.assign("two", "path")
    (train,) = await stage.poll("path", 40, **one_call(400))
    assert (train["id"], *drawn(train)) == ("u-1", "Journal Sq two", 41.72, None)
    # One new epoch for one swap: the next poll keeps it, and the train its identity.
    (train,) = await stage.poll("path", 60)
    assert train["id"] == "u-1"
    assert list(draws) == []


@pytest.mark.parametrize("draws,epoch", [(["t", "t", "u"], "u"), (["t"] * 1000, "tx")])
def test_a_new_epoch_is_never_the_old_one_and_always_comes(draws, epoch, monkeypatch):
    """Drawn again where the draw repeats it, and not for ever: a source that only repeats used
    to hang the poll, and with it the pin under a fault that swaps at every poll."""
    left = iter(draws)
    monkeypatch.setattr(pollers.secrets, "token_hex", lambda _n=None: next(left))
    assert pollers._new_path_epoch("t") == epoch


async def test_a_failed_subway_groups_trains_do_not_cross_a_swap(stage):
    """Q22. A group that fails is retained for ten minutes under one generation. At the first
    decoded poll under another its trains and its rows are the old publication's, so none is
    merged into the new envelope or onto a board, and the group returns when it decodes."""
    feeds_ = two_calls(30, 900)
    ace = {"ACE": [under_way("a1", "A", ("103N", 50), ("101N", 700))]}
    stage.assign("one")
    await stage.poll("subway", **feeds_, **ace)
    trains = await stage.poll("subway", 20, failing=("ACE",))
    assert sorted(train["trip_id"] for train in trains) == ["a1", "s1"]  # retained
    assert await board("subway") == ("Van Cortlandt one", {"Northbound": [700.0, 900.0]})

    stage.assign("two", "subway")
    trains = await stage.poll("subway", 40, failing=("ACE",))
    assert [train["trip_id"] for train in trains if train["route_id"] == "A"] == []
    assert [drawn(train)[1] for train in trains] == [41.87]
    assert await board("subway") == ("Van Cortlandt two", {"Northbound": [900.0]})
    # Nothing is held for it anywhere the next poll would merge from.
    entry = stage.state.feed_cache["subways"]
    assert not entry["trains_by_system"].get("ACE")
    assert not stage.state.subway_arrivals_by_system.get("ACE")
    # The group still reads as failing, for as long as it has been.
    assert entry["systems"]["ACE"]["ok"] is False
    assert entry["systems"]["ACE"]["retained_since"] == NOW + 20

    trains = await stage.poll("subway", 60)
    assert {train["trip_id"]: drawn(train)[1:] for train in trains} == {
        "s1": (41.87, None),
        "a1": (41.87, None),
    }


async def test_a_failed_railroads_kept_rows_stay_under_their_own_generation(stage):
    """Both archives are replaced and Metro-North's feed is failing. Its trains and its rows
    were decoded under edition one and stay so, beside the LIRR's under two, until it answers."""
    stage.assign("one")
    await stage.poll("railroads", **two_calls(30, 900))
    await stage.poll("railroads", 40, **one_call(900))
    one = stage.rows(MNR)
    stage.assign("two", LIRR, MNR)

    trains = await stage.poll("railroads", 60, failing=("MNR",))
    assert {train["system"]: drawn(train) for train in trains} == {
        "LIRR": ("Jamaica two", 41.6, None),
        "MNR": ("Jamaica MNR one", 40.6, 40.7),
    }
    assert stage.rows(MNR) is one and stage.rows(LIRR) is stage.live(LIRR)
    assert (await board(MNR))[0] == "Jamaica MNR one"
    assert (await board(LIRR))[0] == "Jamaica two"

    # It answers: its first decode under edition two is what drops its anchor.
    (train,) = of("MNR", await stage.poll("railroads", 80))
    assert drawn(train) == ("Jamaica MNR two", 41.6, None)
    assert await board(MNR) == ("Jamaica MNR two", (await board(MNR))[1])


async def test_a_railroad_whose_rows_the_cap_took_is_named_from_the_live_generation(stage):
    """Ten minutes on, the failed system's rows are dropped. With none left to name, its board
    reads the generation the static endpoint serves, as a system never polled does."""
    stage.assign("one")
    await stage.poll("railroads", **two_calls(30, 3000))
    stage.assign("two", LIRR, MNR)
    await stage.poll("railroads", 20, failing=("MNR",))
    assert (await board(MNR))[0] == "Jamaica MNR one"
    trains = await stage.poll("railroads", 20 + 601, failing=("MNR",))
    assert of("MNR", trains) == []
    assert stage.rows(MNR) is None
    assert await board(MNR) == ("Jamaica MNR two", {})


# ---------------------------------------------------------------------------
# A board for a station the rows' generation does not name (items 70 and 76)
# ---------------------------------------------------------------------------


def board_of(archive: str, station: str) -> str:
    """The path of another station's board."""
    return BOARDS[archive][0].rsplit("/", 1)[0] + f"/{station}"


@pytest.mark.parametrize("archive", FAMILY)
async def test_a_station_only_the_live_generation_names_is_answered_from_it(stage, archive):
    """A feed fails whole until every arrival it kept has departed, and a swap gives one station
    a new id before it answers. The page draws the live table, so the new id is what a rider
    opens: its board is the live generation's, with no arrivals, where it was a 404 for as long
    as the outage lasted."""
    old, new = RENUMBERED[archive]
    failing = tuple(URLS)
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(30, 60))
    # Within a railroad system's retention, past every arrival kept.
    await stage.poll(FAMILY[archive], 120, failing=failing)
    assert (await get(board_of(archive, new))).status_code == 404

    stage.assign("renumbered", archive)
    assert stage.rows(archive) is not stage.live(archive)
    answer = await get(board_of(archive, new))
    assert answer.status_code == 200
    body = answer.json()
    name = body["station_name"] if archive == "subway" else body["stop_name"]
    assert name == named(archive, "two")
    rows = body["routes"] if archive == "ferry" else body["directions"]
    assert [row for bucket in rows.values() for row in bucket] == []
    # The old id, which the live one does not name, is still the rows'.
    assert (await board(archive))[0] == named(archive, "one")
    # And an id neither names is no station.
    assert (await get(board_of(archive, "99"))).status_code == 404

    # The feed answers, and the rows' generation is the live one: the old id is gone.
    await stage.poll(FAMILY[archive], 140)
    assert (await get(board_of(archive, new))).status_code == 200
    assert (await get(board_of(archive, old))).status_code == 404


@pytest.mark.parametrize("archive", FAMILY)
async def test_a_station_both_generations_name_is_answered_from_the_rows(stage, archive):
    """Whatever has departed: the same id can be another station in the newer table."""
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(30, 60))
    await stage.poll(FAMILY[archive], 120, failing=tuple(URLS))
    stage.assign("two", archive)
    assert await board(archive) == (named(archive, "one"), {})


# The two stations each trip below calls at: the first of BOARDS' archive, which every edition
# names alike, and the second by its new id.
FIRST_STATION = {"subway": "103", LIRR: "8", MNR: "8", "path": "26733", "ferry": "18"}


def calls_at_the_new_id(first: int, second: int) -> dict[str, list]:
    """Every feed's one trip, calling at its archive's first station and then at the id only the
    renumbered edition names: a feed that moved to the new ids before the schedule here did."""
    return {
        "1-7+S": [under_way("s1", "1", ("103N", first), ("109N", second))],
        "LIRR": [_update("t1", "5", ("8", first), ("13", second), direction=1)],
        "MNR": [_update("t1", "5", ("8", first), ("13", second), direction=1)],
        "PATH": [
            _update("h1", "862", ("26733", first), direction=1),
            _update("h2", "862", ("26799", second), direction=1),
        ],
        "boats": [_vehicle("f1", "", 40.71, -73.99)],
        "docks": [_update("f1", "", ("18", first), ("21", second))],
    }


# Every request of a poll refused, the subway's six quiet groups' too: nothing decodes, so the
# rows held and the generation they are recorded under stay.
WHOLE = (*URLS, "a subway group this module leaves quiet")


async def served_at(archive: str, station: str) -> tuple[str, dict[str, list[float]], dict]:
    """(name, {bucket: seconds after NOW of each row}, the whole answer) of a station's board."""
    answer = await get(board_of(archive, station))
    assert answer.status_code == 200, answer.text
    body = answer.json()
    name = body["station_name"] if archive == "subway" else body["stop_name"]
    buckets = body["routes"] if archive == "ferry" else body["directions"]
    rows = {b: [row["arrival"] - NOW for row in held] for b, held in buckets.items() if held}
    return name, rows, body


@pytest.mark.parametrize("archive", FAMILY)
async def test_a_new_ids_board_serves_no_row_decoded_under_the_old_schedule(stage, archive):
    """Item 76, for a feed that names the new id before the schedule here does. The ferry's
    decoder keeps such a call, under the route the OLD schedule gives its boat, so the new dock
    was served with the East River's boat until a poll decoded under the new schedule, which
    says the boat is South Brooklyn's: through every failed poll, for as long as they lasted."""
    _, new = RENUMBERED[archive]
    stage.assign("one")
    await stage.poll(FAMILY[archive], **calls_at_the_new_id(300, 600))
    one = stage.rows(archive)
    assert (await get(board_of(archive, new))).status_code == 404

    stage.assign("renumbered", archive)
    for at in (None, 20):
        if at is not None:
            await stage.poll(FAMILY[archive], at, failing=WHOLE)
        assert stage.rows(archive) is one and stage.live(archive) is not one
        name, rows, body = await served_at(archive, new)
        assert (name, rows) == (named(archive, "two"), {})
        if archive in ("path", "ferry"):
            assert body["feed_timestamp"] is None, "the clock of rows it does not serve"

    await stage.poll(FAMILY[archive], 40)
    assert stage.rows(archive) is stage.live(archive)
    name, rows, _ = await served_at(archive, new)
    assert name == named(archive, "two") and sum(rows.values(), []) == [600.0]
    if archive == "ferry":
        assert list(rows) == ["South Brooklyn"]


@pytest.mark.parametrize("archive", FAMILY)
async def test_an_id_both_generations_name_keeps_its_name_and_its_row(stage, archive):
    """Beside it, across the same swap and the same failed poll: the row still ahead is served
    under the name the schedule it was decoded by gives the station, as before."""
    station = FIRST_STATION[archive]
    stage.assign("one")
    await stage.poll(FAMILY[archive], **calls_at_the_new_id(300, 600))
    before = await served_at(archive, station)
    assert before[0].endswith("one") and sum(before[1].values(), []) == [300.0]

    stage.assign("renumbered", archive)
    assert await served_at(archive, station) == before
    await stage.poll(FAMILY[archive], 20, failing=WHOLE)
    assert (await served_at(archive, station))[:2] == before[:2]

    await stage.poll(FAMILY[archive], 40)
    name, rows, _ = await served_at(archive, station)
    assert name.endswith("two") and sum(rows.values(), []) == [300.0]


# A row at a station, in each system's own index of live rows, as its board reads one.
INDEXES = {
    "subway": ("subway_arrivals", lambda station, row: {station: {"Northbound": [row]}}),
    LIRR: ("railroad_arrivals", lambda station, row: {"LIRR": {station: {"Outbound": [row]}}}),
    MNR: ("railroad_arrivals", lambda station, row: {"MNR": {station: {"Outbound": [row]}}}),
    "path": ("path_arrivals", lambda station, row: {station: {"To New York": [row]}}),
    "ferry": ("ferry_arrivals", lambda station, row: {station: {"East River": [row]}}),
}


def keep_a_row_at(stage: Stage, archive: str, station: str) -> None:
    """What a decoder that keeps a call at an id its schedule does not name would leave. Only
    the ferry's does today."""
    index, holding = INDEXES[archive]
    row = {
        "route_id": "A",
        "trip_id": "kept",
        "train_num": None,
        "arrival": NOW + 900,
        "departure": None,
        "observed_at": NOW - 5,
        "provenance": "reported",
    }
    setattr(stage.state, index, holding(station, row))
    if archive == "subway":
        # And whose it is, by which a board says who took part: a group no route of the
        # station's expects there, so its row is all that could name it.
        stage.state.subway_arrivals_by_system = {"BDFM": holding(station, row)}


@pytest.mark.parametrize("archive", FAMILY)
async def test_whatever_a_decoder_kept_at_a_new_id_its_board_reads_as_none(stage, archive):
    """One rule for all five, and not a fact about today's decoders: with a row planted at the
    new id the board is, field for field, the one served with none."""
    _, new = RENUMBERED[archive]
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(300, 600))
    stage.assign("renumbered", archive)
    *_, empty = await served_at(archive, new)
    keep_a_row_at(stage, archive, new)
    assert await served_at(archive, new) == (named(archive, "two"), {}, empty)


@pytest.mark.parametrize("archive", FAMILY)
async def test_with_no_rows_generation_recorded_a_board_serves_what_is_held(stage, archive):
    """Nothing says which generation the rows are of, so nothing says they are not this one's:
    the live generation's board, with whatever is held."""
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(300, 600))
    stage.state.rows_generations = {}
    stage.assign("renumbered", archive)
    _, new = RENUMBERED[archive]
    keep_a_row_at(stage, archive, new)
    name, rows, _ = await served_at(archive, new)
    assert name == named(archive, "two") and sum(rows.values(), []) == [900.0]


def test_no_rows_held_is_not_another_generation():
    """The first poll of a process, and of a system whose rows were dropped: nothing to drop."""
    state = types.SimpleNamespace(rows_generations={})
    assert not static_generations.rows_are_of_another(state, "subway", object())
    assert not static_generations.rows_are_of_another(types.SimpleNamespace(), "path", object())


# ---------------------------------------------------------------------------
# What an envelope and a board name (Release 2, Step 4c; items 81, 82 and 94)
# ---------------------------------------------------------------------------

# Each archive's envelope.
ENVELOPES = {
    "subway": "/api/subways",
    LIRR: "/api/railroads",
    MNR: "/api/railroads",
    "path": "/api/path",
    "ferry": "/api/ferry",
}
OTHER = {LIRR: MNR, MNR: LIRR}
SENTENCE = (
    "This board's station id is from a schedule other than the one this board is answered from."
)
# A stamp of no edition's, and in no other way wrong.
NOBODYS = "0123456789abcdef"


def stamp(generation) -> str:
    """The first 16 digits of a generation's content digest, sliced here and not by the app."""
    return generation.identity.content[:16]


async def named_by(archive: str) -> dict[str, str] | None:
    return (await get(ENVELOPES[archive])).json().get("static_generations")


async def asked(archive: str, station: str, g: str | None = None) -> httpx.Response:
    """A station's board, asked with this `g` (a query's text, so it can repeat itself)."""
    return await get(board_of(archive, station) + (f"?g={g}" if g is not None else ""))


def refused(answer: httpx.Response, archive: str, generation) -> None:
    """The 409, whole: under no-store, naming the generation the board would have been answered
    from and no other, with the fixed sentence and nothing else."""
    assert answer.status_code == 409
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-static-generations"] == f"{archive}={stamp(generation)}"
    assert answer.json() == {"detail": SENTENCE}


def served(answer: httpx.Response, archive: str, generation) -> dict:
    assert answer.status_code == 200, answer.text
    body = answer.json()
    assert body["static_generations"] == {archive: stamp(generation)}
    return body


@pytest.mark.parametrize("archive", FAMILY)
async def test_an_envelope_names_the_generation_its_rows_were_decoded_under(stage, archive):
    """Item 81. A swap held at the poll's fetch: the poll finishes under the generation it took,
    and the envelope names that one, before the swap, after it and once the poll has landed; the
    next poll's rows and stamp are the new one's together. Mutant: the live one's named."""
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(300, 600))
    one = stage.live(archive)
    others = {k: v for k, v in (await named_by(archive)).items() if k != archive}
    assert await named_by(archive) == {**others, archive: stamp(one)}
    await stage.poll(FAMILY[archive], during=lambda: stage.assign("two", archive))
    two = stage.live(archive)
    assert two is not one and stage.rows(archive) is one
    assert await named_by(archive) == {**others, archive: stamp(one)}
    await stage.poll(FAMILY[archive], 20, failing=WHOLE)
    assert await named_by(archive) == {**others, archive: stamp(one)}, "kept with the rows"
    await stage.poll(FAMILY[archive], 40)
    assert await named_by(archive) == {**others, archive: stamp(two)}


@pytest.mark.parametrize("archive", FAMILY)
async def test_an_envelope_with_no_rows_generation_names_none(stage, archive):
    """The field is off the wire, not null; and so where the stamp cannot be made, which costs
    the envelope nothing else (item 30)."""
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(300, 600))
    body = (await get(ENVELOPES[archive])).json()
    held = dict(stage.state.rows_generations)
    stage.state.rows_generations = {}
    assert "static_generations" not in (await get(ENVELOPES[archive])).json()
    broken = replace(held[archive], identity=replace(held[archive].identity, content="no digest"))
    stage.state.rows_generations = {**held, archive: broken}
    faulted = (await get(ENVELOPES[archive])).json()
    left = {k: v for k, v in body.pop("static_generations").items() if k != archive}
    assert faulted.pop("static_generations", {}) == left
    assert faulted == body


@pytest.mark.parametrize("archive", FAMILY)
async def test_a_board_names_what_it_is_answered_from_and_refuses_any_other_g(stage, archive):
    """Item 82, in both directions across a swap. While the rows are one's the board is one's and
    two's `g` is refused; once a poll decodes under two it is two's and one's is. So is a `g`
    that is no stamp, that is repeated, and that is a pair, but for the pair of a railroad's
    (below). With no `g` a board is answered whatever is held. Mutants: a board judged against
    the live generation; one asked with no `g` refused."""
    station = FIRST_STATION[archive]
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(300, 600))
    one = stage.live(archive)
    stage.assign("two", archive)
    two = stage.live(archive)
    for at, now, other in ((None, one, two), (40, two, one)):
        if at is not None:
            await stage.poll(FAMILY[archive], at)
        own = stamp(now)
        body = served(await asked(archive, station, own), archive, now)
        bare = served(await asked(archive, station), archive, now)
        assert body == bare
        for g in (
            stamp(other),
            NOBODYS,
            "",
            own.upper(),
            own[:-1],
            f"{own}0",
            f"{own}&g={own}",
            f"{own}-{own}-{own}",
            f"{own}-",
            f"-{own}",
            *([f"{own}-{own}"] if archive not in OTHER else []),
        ):
            refused(await asked(archive, station, g), archive, now)
        reflected = await asked(archive, station, "REFLECTED")
        refused(reflected, archive, now)
        assert "REFLECTED" not in reflected.text + str(dict(reflected.headers))


@pytest.mark.parametrize("archive", FAMILY)
async def test_a_new_ids_board_names_the_live_generation_and_is_judged_by_it(stage, archive):
    """Item 82 in item 76's case: the station only the live generation names is answered from it
    with none of the rows, so it names THAT one, and the rows' `g` is the one refused. The board
    beside it, for a station both name, goes on naming the rows'. Mutant: the rows' stamp named."""
    _, new = RENUMBERED[archive]
    stage.assign("one")
    await stage.poll(FAMILY[archive], **two_calls(300, 600))
    one = stage.live(archive)
    # Under one's schedule the id is no station: the 409 comes first, then the 404.
    refused(await asked(archive, new, NOBODYS), archive, one)
    assert (await asked(archive, new, stamp(one))).status_code == 404

    stage.assign("renumbered", archive)
    live = stage.live(archive)
    body = served(await asked(archive, new, stamp(live)), archive, live)
    assert body == served(await asked(archive, new), archive, live)
    refused(await asked(archive, new, stamp(one)), archive, live)
    served(await asked(archive, FIRST_STATION[archive], stamp(one)), archive, one)
    refused(await asked(archive, FIRST_STATION[archive], stamp(live)), archive, one)
    # An id neither names is judged by the rows', then is no station.
    refused(await asked(archive, "99", stamp(live)), archive, one)
    assert (await asked(archive, "99", stamp(one))).status_code == 404


@pytest.mark.parametrize("archive", FAMILY)
async def test_what_answers_before_a_filled_cache_is_known_comes_before_the_g(stage, archive):
    """The never-filled 503 first, whatever is asked; and with no rows' generation recorded there
    is nothing for a `g` to be stale against: no 409, and no stamp named."""
    stage.assign("one")
    station = FIRST_STATION[archive]
    never = await asked(archive, station, NOBODYS)
    assert never.status_code == 503 and "x-static-generations" not in never.headers
    await stage.poll(FAMILY[archive], **two_calls(300, 600))
    refused(await asked(archive, station, NOBODYS), archive, stage.live(archive))
    stage.state.rows_generations = {}
    answer = await asked(archive, station, NOBODYS)
    assert answer.status_code == 200 and "static_generations" not in answer.json()
    # Nor where the generation's stamp cannot be made (item 30).
    live = stage.live(archive)
    broken = replace(live, identity=replace(live.identity, content="no digest"))
    stage.state.rows_generations = {archive: broken}
    answer = await asked(archive, station, NOBODYS)
    assert answer.status_code == 200 and "static_generations" not in answer.json()


@pytest.mark.parametrize("archive", OTHER)
async def test_an_unknown_railroad_is_no_system_whatever_is_asked(stage, archive):
    """The railroads' 404 for a system that is not one, before the 503 and before the `g`."""
    assert (await get(f"/api/railroad-arrivals/NJT/8?g={NOBODYS}")).status_code == 404
    stage.assign("one")
    await stage.poll("railroads", **two_calls(300, 600))
    assert (await get(f"/api/railroad-arrivals/NJT/8?g={NOBODYS}")).status_code == 404


async def test_the_railroads_envelope_names_each_system_by_itself(stage):
    """Item 81: one system on a new schedule beside the other's old rows, and a system whose
    trains were decoded under no schedule left out."""
    stage.assign("one", *(archive for archive in FAMILY if archive != MNR))
    await stage.poll("railroads", **two_calls(300, 600))
    lirr = stage.live(LIRR)
    assert await named_by(LIRR) == {LIRR: stamp(lirr)}
    stage.assign("one", MNR)
    assert await named_by(LIRR) == {LIRR: stamp(lirr)}, "assigned, and no row decoded under it"
    await stage.poll("railroads", 20)
    mnr = stage.live(MNR)
    assert await named_by(LIRR) == {LIRR: stamp(lirr), MNR: stamp(mnr)}
    stage.assign("two", LIRR, MNR)
    await stage.poll("railroads", 40, failing=("MNR",))
    assert await named_by(LIRR) == {LIRR: stamp(stage.live(LIRR)), MNR: stamp(mnr)}


def pair(archive: str, own: str, other: str) -> str:
    """The pair the page before Step 4c asks a railroad board by, the LIRR's stamp first."""
    return f"{own}-{other}" if archive == LIRR else f"{other}-{own}"


@pytest.mark.parametrize("archive", OTHER)
async def test_a_railroad_board_takes_the_pair_an_open_tab_from_before_the_deploy_asks_by(
    stage, archive
):
    """Item 94. That page puts both systems' stamps on every railroad board, and a tab goes on
    running it until it is reloaded, so the pair passes where the half in the board's own
    system's place is the stamp it is answered from: across a swap of its own archive, in both
    directions, and whatever well-formed stamp the other half is. Everything else is 409.
    Mutants: the pair refused; accepted whatever its halves; judged by the other's half."""
    other, station = OTHER[archive], FIRST_STATION[archive]
    stage.assign("one")
    await stage.poll("railroads", **two_calls(300, 600))
    one, beside = stage.live(archive), stamp(stage.live(other))
    stage.assign("two", archive)
    two = stage.live(archive)
    assert len({stamp(one), stamp(two), beside}) == 3
    for at, now, was in ((None, one, two), (40, two, one)):
        if at is not None:
            await stage.poll("railroads", at)
        own = stamp(now)
        alone = served(await asked(archive, station, own), archive, now)
        for half in (beside, NOBODYS, own, stamp(was)):
            answer = await asked(archive, station, pair(archive, own, half))
            assert served(answer, archive, now) == alone
        for g in (
            pair(archive, stamp(was), beside),  # its own half another's, the other's right
            pair(archive, NOBODYS, own),
            pair(archive, beside, own),  # exchanged
            beside,  # the other system's alone
            f"{pair(archive, own, beside)}-{beside}",
            f"{pair(archive, own, beside)}-",
            pair(archive, own, ""),
            pair(archive, own, beside.upper()),
            pair(archive, own, beside[:-1]),
            pair(archive, own, "g" * 16),
            pair(archive, own.upper(), beside),
            f"{pair(archive, own, beside)}&g={pair(archive, own, beside)}",
        ):
            refused(await asked(archive, station, g), archive, now)


@pytest.mark.parametrize("archive", OTHER)
async def test_the_pair_is_unmoved_by_the_other_systems_swap(stage, archive):
    """Its other half names a table the board's id did not come from: a tab whose tables trail
    the OTHER railroad's swap keeps this one's boards."""
    other, station = OTHER[archive], FIRST_STATION[archive]
    stage.assign("one")
    await stage.poll("railroads", **two_calls(300, 600))
    own, before = stage.live(archive), stamp(stage.live(other))
    stage.assign("two", other)
    for at in (None, 40):
        if at is not None:
            await stage.poll("railroads", at)
        for half in (before, stamp(stage.live(other))):
            served(await asked(archive, station, pair(archive, stamp(own), half)), archive, own)


@pytest.mark.parametrize("archive", OTHER)
async def test_the_pair_at_a_new_ids_board_is_judged_by_the_live_generation(stage, archive):
    """Item 76's case asked with the pair: the live generation's stamp in its own place passes,
    and the rows' does not."""
    other = OTHER[archive]
    _, new = RENUMBERED[archive]
    stage.assign("one")
    await stage.poll("railroads", **two_calls(300, 600))
    one, beside = stage.live(archive), stamp(stage.live(other))
    stage.assign("renumbered", archive)
    live = stage.live(archive)
    served(await asked(archive, new, pair(archive, stamp(live), beside)), archive, live)
    refused(await asked(archive, new, pair(archive, stamp(one), beside)), archive, live)


# ---------------------------------------------------------------------------
# NJ Transit's board beside them (item 83)
# ---------------------------------------------------------------------------

NJT_SENTENCE = (
    "This board's stop id is from an NJ Transit schedule other than the one the server's "
    "departures were decoded under."
)
# New York Penn's id in the committed publication, and the one a renumbering gives it here.
PENN, NEW_PENN = "105", "905"


async def njt_board(stop: str, g: str | None = None) -> httpx.Response:
    return await get(f"/api/njt-arrivals/{stop}" + (f"?g={g}" if g is not None else ""))


def njt_refused(answer: httpx.Response, stamped: str, sentence: str) -> None:
    assert answer.status_code == 409
    assert answer.headers["cache-control"] == "no-store"
    assert answer.headers["x-static-generations"] == f"njt={stamped}"
    assert answer.json() == {"detail": sentence}


async def test_njts_board_for_a_stop_only_the_live_schedule_names_is_answered_from_it(
    rows_world,  # noqa: F811
):
    """Items 70 and 76 for NJ Transit. Penn's trains decoded under A, and B, which gives it a new
    id, promoted while the trains poll fails: the new id's board was a 404 for as long as that
    lasted, on a page that draws B's table. It is B's now: its name, no departure (even one kept
    at that id), B's stamp, which is what a `g` is judged by. What it reads off the feed and not
    off the rows, fetched_at, feed_timestamp and systems, is every board's. Mutants: the 404
    kept; the rows held served."""
    a = rows_world
    await pollers._refresh_njt(main.app, None)
    b = _generation_b(a)
    b = replace(b, stops={(NEW_PENN if k == PENN else k): v for k, v in b.stops.items()})
    assert (await njt_board(NEW_PENN)).status_code == 404
    b = static_refresh.assign_njt(main.app, b, now=TU_NOW)
    main.app.state.njt_arrivals[NEW_PENN] = main.app.state.njt_arrivals[PENN]
    assert main.app.state.njt_rows_generation is a

    async def fails(*_args, **_kwargs):
        raise njt_auth.NjtUpstreamError("upstream 502")

    for failing in (False, True):
        if failing:
            with pytest.MonkeyPatch.context() as patch:
                patch.setattr(njt_auth, "njt_post", fails)
                await pollers._refresh_njt(main.app, None)
            assert main.app.state.njt_rows_generation is a
        beside = (await njt_board(PENN)).json()
        assert beside["stop_name"] == a.stops[PENN]["name"] and beside["arrivals"]
        assert beside["static_generations"] == {"njt": STAMP_A}
        for g in (None, STAMP_B):
            answer = await njt_board(NEW_PENN, g)
            assert answer.status_code == 200, answer.text
            assert answer.json() == {
                **beside,
                "stop_id": NEW_PENN,
                "stop_name": b.stops[NEW_PENN]["name"],
                "arrivals": [],
                "static_generations": {"njt": STAMP_B},
            }
        for g in (STAMP_A, NOBODYS, "", f"{STAMP_B}-{STAMP_B}", f"{STAMP_B}&g={STAMP_B}"):
            njt_refused(await njt_board(NEW_PENN, g), STAMP_B, SENTENCE)
        # The old id, which B does not name, and one both name are the rows', judged by A's.
        for stop in (PENN, "38"):
            assert (await njt_board(stop, STAMP_A)).json()["stop_name"] == a.stops[stop]["name"]
            for g in (STAMP_B, f"{STAMP_A}-{STAMP_A}", f"{STAMP_A}-{STAMP_B}"):
                njt_refused(await njt_board(stop, g), STAMP_A, NJT_SENTENCE)
        # One neither names is judged by the rows', then is no stop.
        njt_refused(await njt_board("99999", STAMP_B), STAMP_A, NJT_SENTENCE)
        assert (await njt_board("99999", STAMP_A)).status_code == 404

    # The next poll decodes under B, and both ids are B's to answer for.
    del main.app.state.njt_arrivals[NEW_PENN]
    await pollers._refresh_njt(main.app, None)
    assert main.app.state.njt_rows_generation is b
    answer = await njt_board(NEW_PENN, STAMP_B)
    assert answer.status_code == 200 and answer.json()["static_generations"] == {"njt": STAMP_B}
    njt_refused(await njt_board(PENN, STAMP_A), STAMP_B, NJT_SENTENCE)
    assert (await njt_board(PENN)).status_code == 404


async def test_njts_board_with_no_rows_generation_is_the_live_ones_as_before(
    rows_world,  # noqa: F811
):
    """Item 23's case, unchanged by the rule: nothing says which schedule the rows are of, so no
    `g` is refused and no stamp is named."""
    await pollers._refresh_njt(main.app, None)
    main.app.state.njt_rows_generation = None
    answer = await njt_board(PENN, NOBODYS)
    assert answer.status_code == 200 and answer.json()["arrivals"]
    assert "static_generations" not in answer.json()
