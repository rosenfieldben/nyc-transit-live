"""Release 2, Step 2's witnesses over the committed fixtures (docs/design/static-refresh.md 6.2).

WHAT THIS PINS. The decoder's two witnesses, feeds.njt.read_witnesses (Q9's count of misses
that are not ADDED, and Q8's stop witness), read on each shape the design names, beside the
decode's own identity counts, and which of the three runs (behind, MISS, stop) one decode
STARTS from no run. Every expectation is a literal measured on the build, and where the design
quotes a number (2.6a, 2.6b) it is that number, so a number in the record is a test here and
not a memory:

  * 2026-11-22's shape (njt_drift_2026-11-22.json): 42 of 50 refuted, 8 missed.
  * the committed pair (njt_tu.pb with njt_gtfs): steady state, 4 ADDED of 90, nothing starts.
  * 2026-11-03's shape (50 of 50 missed): joined 0, so only the MISS count can see it.
  * the stop stand-ins gen_njt_stop_standin.py writes: njt_tu.pb carried into 2026-11-03's stop
    numbering, with its trip ids replaced (arm D1) and with them kept.

THE HELD TABLES are the generation production builds from njt_gtfs (njt_generations.from_parse
over the same zip test_njt_rt_golden.py builds): served stops, the trip index, the line names.
Every decode runs at the capture's own instant (njt_tu_expected.json "now"), for the reason
the golden gives: every window in the decoder is relative to it.

HERMETIC: no network, no credentials, no wall clock. The runs take an injected instant.
"""

from __future__ import annotations

import csv
import importlib.util
import io
import json
import zipfile
from pathlib import Path

import njt_generations
import pytest
from google.transit import gtfs_realtime_pb2 as pb

import njt_static
from feeds import njt
from njt_static import NjtGeneration

FIXTURES = Path(__file__).parent / "fixtures"
NJT_GTFS = FIXTURES / "njt_gtfs"
CAPTURE = FIXTURES / "njt_tu.pb"
TRIPS_REPLACED = FIXTURES / "njt_tu_stops_renumbered.pb"
TRIPS_KEPT = FIXTURES / "njt_tu_stops_renumbered_trips_kept.pb"
RENUMBERING = FIXTURES / "njt_stop_renumbering_2026-11-27.json"
STOPS_2026_11_06 = FIXTURES / "njt_stops_2026-11-06.txt"
DRIFT = json.loads((FIXTURES / "njt_drift_2026-11-22.json").read_text(encoding="utf-8"))
DRIFT_TRIPS = DRIFT["before"]["trips"]

# The capture's own instant, the one every golden decodes at.
NOW = json.loads((FIXTURES / "njt_tu_expected.json").read_text(encoding="utf-8"))["now"]

# The generator, loaded from its file path as test_njt_rt_golden.py loads gen_njt_rt_fixture
# (scripts/ is not an importable package).
_GEN_PATH = Path(__file__).resolve().parent.parent / "scripts" / "gen_njt_stop_standin.py"
_spec = importlib.util.spec_from_file_location("gen_njt_stop_standin", _GEN_PATH)
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)

_TRIP_SR = pb.TripDescriptor.ScheduleRelationship
_STOP_SR = pb.TripUpdate.StopTimeUpdate.ScheduleRelationship

# Written here from the bindings rather than imported from feeds.shared, so the hand count
# below shares no code with the witness it checks.
_NOT_RUNNING = {_TRIP_SR.CANCELED, getattr(_TRIP_SR, "DELETED", -1)}
_NO_CALL = {_STOP_SR.SKIPPED, _STOP_SR.NO_DATA}

# A body that counts nothing. Each shape's literal below spells out only what differs from
# it, so a count a shape should not touch is still asserted, as zero.
QUIET = {
    "running": 0,
    "added": 0,
    "missed": 0,
    "absent_stop_trips": 0,
    "absent_stop_calls": 0,
    "measured_pairs": 0,
    "fast_pairs": 0,
}


@pytest.fixture(scope="module")
def parsed() -> dict:
    """njt_gtfs parsed by the app's own parser, from the zip the golden builds."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        for path in sorted(NJT_GTFS.iterdir()):
            if path.suffix == ".txt":
                zf.writestr(path.name, path.read_text(encoding="utf-8"))
    return njt_static._parse_zip(buffer)


@pytest.fixture(scope="module")
def held(parsed: dict) -> NjtGeneration:
    """The generation production would hold for njt_gtfs: its stops, trips and lines are the
    tables the trains poll hands the decode and the witness."""
    return njt_generations.from_parse(parsed)


def _feed(entities) -> bytes:
    """A FeedMessage of (entity id, trip id, route id, schedule relationship) trip updates
    with no calls, under the capture's header."""
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(NOW)
    for entity_id, trip_id, route_id, relationship in entities:
        entity = feed.entity.add()
        entity.id = entity_id
        trip = entity.trip_update.trip
        trip.trip_id = trip_id
        if route_id:
            trip.route_id = route_id
        if relationship is not None:
            trip.schedule_relationship = relationship
    return feed.SerializeToString()


def _drift_feed() -> bytes:
    """2026-11-22's 50 sampled trains as the realtime feed carried them: the train number as
    entity.id, NJ Transit's trip id and route. No calls: the sample recorded none, and the
    shape is about identity, not stops."""
    return _feed((t["number"], t["trip_id"], t["route_id"], None) for t in DRIFT_TRIPS)


def _judge(raw: bytes, held: NjtGeneration, trips: dict[str, dict] | None = None):
    """(the decode's three identity counts, the witness's counts, the runs one decode starts
    from no run) for one body under the held stops and `trips` (the held trips by default)."""
    trips = held.trips if trips is None else trips
    _, _, _, report = njt.decode_njt_trip_updates(raw, held.stops, trips, NOW, held.lines)
    counts = njt.read_witnesses(raw, held.stops, trips)
    decode = {key: report.counts()[key] for key in ("joined", "checked", "number_mismatches")}
    starts = {
        "behind": njt.behind_run(None, report, NOW),
        "miss": njt.miss_run(None, counts, report.checked, NOW),
        "stop": njt.stop_run(None, counts, NOW),
    }
    return decode, counts, starts, report


def test_the_held_tables_are_the_generation_production_builds(parsed, held):
    """164 stops whichever way the served stops are built, and 131 trips: the counts every
    literal below was measured under. A trim of njt_gtfs moves them all, and this says so
    first rather than through every other test here failing at once."""
    station_routes = njt_static.derive_njt_stop_routes(parsed["trips"], parsed["stop_times"])
    assert held.stops == njt_static.served_stops(parsed["stops"], station_routes)
    assert held.trips == njt_static.build_njt_trip_index(parsed["trips"])
    assert (len(parsed["stops"]), len(held.stops), len(held.trips)) == (164, 164, 131)


def test_2026_11_22_the_refuted_trains_start_the_behind_run_and_the_misses_a_miss_run(held):
    """2026-11-22's shape: 42 of 50 sampled trains joined a schedule that numbered them as
    other trains (every one refuted), and 8 (route 5's) carried ids it lacked.

    THE HELD TABLE IS RECONSTRUCTED from the fixture, because the schedule production held
    that evening (loaded 2026-11-12) is not public: the fixture's stale_publication is a
    stand-in for it and says so. Each joined trip's id maps to what production served for it
    (its route, served_destination as the headsign, served_number as the train number); the
    8 unjoined ids are absent, as they were from the schedule held.

    Both counts see it: 42 mismatches of 42 checked start the behind run, and 8 misses of 50
    running (16%) start a MISS run already past its code threshold (5 or more, one in ten).
    No call means no stop run."""
    assert "not public" in DRIFT["stale_publication"]["note"]
    joined = [t for t in DRIFT_TRIPS if t["joined"]]
    table = {
        t["trip_id"]: {
            "route_id": t["route_id"],
            "headsign": t["served_destination"],
            "short_name": t["served_number"],
        }
        for t in joined
    }
    assert (len(DRIFT_TRIPS), len(table)) == (50, 42)
    # Every joined train was served under another's number, so each is a mismatch.
    assert [t["trip_id"] for t in joined if t["served_number"] == t["number"]] == []

    decode, counts, starts, report = _judge(_drift_feed(), held, table)

    assert decode == {"joined": 42, "checked": 42, "number_mismatches": 42}
    # The mismatches are the fixture's own pairs: entity.id the train, short_name the served.
    assert {(w.entity_id, w.short_name) for w in report.of_kind(njt.NUMBER_MISMATCH)} == {
        (t["number"], t["served_number"]) for t in joined
    }
    assert counts.counts() == {**QUIET, "running": 50, "missed": 8}
    assert counts.missed * 100 == 16 * counts.running
    assert njt.miss_meets_code(counts) is True
    assert counts.marked == frozenset()
    assert starts == {
        "behind": njt.BehindRun(NOW, NOW),
        "miss": njt.MissRun(NOW, NOW, NOW, NOW),
        "stop": None,
    }


def test_the_committed_pair_is_steady_state_and_starts_nothing(held):
    """The committed pair: 86 joined in step, 4 ADDED with no trip id, no stop id the table
    lacks, 8 of 1,130 measured pairs above 250 km/h (6 trips). Steady state, so NO run
    starts: an ADDED train is no miss, and 8 fast pairs is under one in four."""
    decode, counts, starts, _ = _judge(CAPTURE.read_bytes(), held)

    assert decode == {"joined": 86, "checked": 86, "number_mismatches": 0}
    assert counts.counts() == {
        **QUIET,
        "running": 90,
        "added": 4,
        "measured_pairs": 1130,
        "fast_pairs": 8,
    }
    assert sorted(counts.marked) == [
        "2131698",
        "2131923",
        "2132007",
        "2132029",
        "2132094",
        "2132098",
    ]
    assert njt.miss_meets_code(counts) is False
    assert starts == {"behind": None, "miss": None, "stop": None}


def test_the_committed_pairs_measured_pairs_are_2_6b_arm_a(held, monkeypatch):
    """2.6b's arm A counted 14 of 1,130 pairs above 160 km/h on this pair. The witness's own
    pair walk at that speed finds the same 14 of the same 1,130, so its pairs are the ones
    the design measured, and only the threshold (250 km/h, 8 pairs) differs."""
    monkeypatch.setattr(njt, "STOP_SPEED_KMH", 160.0)
    counts = njt.read_witnesses(CAPTURE.read_bytes(), held.stops, held.trips)
    assert (counts.measured_pairs, counts.fast_pairs) == (1130, 14)


def test_2026_11_03_the_miss_run_starts_where_the_mismatch_rule_sees_nothing(held):
    """2026-11-03's shape: NJ Transit renumbered every trip, so the feed's ids (1 to 4
    digits) are none of the held schedule's (7 digits). Nothing joins, so nothing is checked
    and the behind rule cannot start a run (mutation 2's case: a MISS trigger gated on
    can_judge_schedule never fires here). The MISS count is 50 of 50 and starts one."""
    assert all(1 <= len(t["trip_id"]) <= 4 for t in DRIFT_TRIPS)
    assert {len(trip_id) for trip_id in held.trips} == {7}

    decode, counts, starts, _ = _judge(_drift_feed(), held)

    assert decode == {"joined": 0, "checked": 0, "number_mismatches": 0}
    assert counts.counts() == {**QUIET, "running": 50, "missed": 50}
    assert njt.miss_meets_code(counts) is True
    assert starts == {"behind": None, "miss": njt.MissRun(NOW, NOW, NOW, NOW), "stop": None}


def test_the_stop_stand_in_with_trip_ids_replaced_starts_the_miss_and_stop_runs(held):
    """Arm D1 of 2.6b: the capture's stop ids carried into 2026-11-03's numbering and its
    trip ids replaced, decoded under njt_gtfs. Nothing joins (86 misses, the 4 ADDED apart);
    85 of 90 trips call at 215 stop ids the table lacks; 556 of 919 measured pairs run above
    250 km/h between stations the old table puts in other places. Every trip is marked. The
    MISS run and the stop run start; the behind rule, with nothing checked, cannot."""
    decode, counts, starts, _ = _judge(TRIPS_REPLACED.read_bytes(), held)

    assert decode == {"joined": 0, "checked": 0, "number_mismatches": 0}
    assert counts.counts() == {
        "running": 90,
        "added": 4,
        "missed": 86,
        "absent_stop_trips": 85,
        "absent_stop_calls": 215,
        "measured_pairs": 919,
        "fast_pairs": 556,
    }
    assert len(counts.marked) == 90
    # Both of Q8's arms are past the threshold on their own.
    assert counts.absent_stop_trips >= njt.STOP_RUN_MIN_TRIPS
    assert njt.stop_share_past(counts) is True
    assert starts == {
        "behind": None,
        "miss": njt.MissRun(NOW, NOW, NOW, NOW),
        "stop": njt.StopRun(NOW, NOW),
    }


def test_the_stop_stand_in_with_trip_ids_kept_starts_only_the_stop_run(held):
    """The same stop ids with the trip ids kept: the trains join njt_gtfs in step, as the
    committed pair's do, so no miss and no mismatch, and the stop counts are arm D1's. Only
    the stop witness can see this shape (mutation 7's case: with the stop trigger dropped it
    starts nothing at all)."""
    decode, counts, starts, _ = _judge(TRIPS_KEPT.read_bytes(), held)

    assert decode == {"joined": 86, "checked": 86, "number_mismatches": 0}
    assert counts.counts() == {
        "running": 90,
        "added": 4,
        "missed": 0,
        "absent_stop_trips": 85,
        "absent_stop_calls": 215,
        "measured_pairs": 919,
        "fast_pairs": 556,
    }
    assert starts == {"behind": None, "miss": None, "stop": njt.StopRun(NOW, NOW)}


@pytest.mark.parametrize("path", [TRIPS_REPLACED, TRIPS_KEPT], ids=lambda p: p.stem)
def test_each_stop_stand_in_carries_arm_d1s_calls_counted_by_hand(held, path):
    """Arm D1's numbers (2.6b: 215 of 1,231 calls absent, 20 distinct ids, on 85 of 90
    trips), counted by a plain loop over the protobuf and not by the witness, so the
    witness's 215 and 85 above are checked against a count that shares no code with it."""
    message = pb.FeedMessage()
    message.ParseFromString(path.read_bytes())
    running = kept = absent = trips_at_absent = 0
    absent_ids: set[str] = set()
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        update = entity.trip_update
        if update.trip.schedule_relationship in _NOT_RUNNING:
            continue
        running += 1
        calls = [
            call.stop_id
            for call in update.stop_time_update
            if call.schedule_relationship not in _NO_CALL and call.stop_id
        ]
        missing = [stop_id for stop_id in calls if stop_id not in held.stops]
        kept += len(calls)
        absent += len(missing)
        absent_ids.update(missing)
        trips_at_absent += 1 if missing else 0
    assert (running, kept, absent, len(absent_ids), trips_at_absent) == (90, 1231, 215, 20, 85)
    # The map carried every id the capture calls at: none fell through to "UNMAPPED:".
    assert not [stop_id for stop_id in absent_ids if stop_id.startswith("UNMAPPED:")]


def test_a_trip_update_marked_added_is_added_even_with_a_trip_id():
    """An ADDED trip is told by its own schedule_relationship, not by an empty id (4.3), so
    one NJ Transit gives a trip id the schedule lacks is still added and no miss. And an
    empty id not marked ADDED is no miss either: there is no id for the schedule to lack.
    One of four is a miss (mutation 1: with neither the relationship nor the njt: key read,
    or with the key alone, the ADDED train with an id counts as missed)."""
    raw = _feed(
        [
            ("7001", "T-EXTRA", "9", _TRIP_SR.ADDED),  # ADDED, given an id the table lacks
            ("7002", "", "9", _TRIP_SR.ADDED),  # ADDED as NJ Transit sends it: empty id
            ("7003", "", "9", None),  # not ADDED, empty id
            ("7004", "T-GONE", "9", None),  # not ADDED, an id the table lacks: the miss
        ]
    )
    trips = {"T-HELD": {"route_id": "9", "headsign": "New York", "short_name": "7005"}}
    counts = njt.read_witnesses(raw, {}, trips)
    assert counts.counts() == {**QUIET, "running": 4, "added": 2, "missed": 1}


def test_a_trip_update_marked_new_is_added_too():
    """NEW is what later GTFS-realtime versions call an extra trip in ADDED's place, and a
    train the schedule does not have by design is no miss under either name (the review of
    this test file's first version: with ADDED alone, a NEW train given an id the table
    lacks counted as missed). The installed bindings carry NEW."""
    assert _TRIP_SR.NEW == 8
    raw = _feed(
        [
            ("7101", "T-NEW", "9", _TRIP_SR.NEW),  # NEW, given an id the table lacks
            ("7102", "T-GONE", "9", None),  # not marked, an id the table lacks: the miss
        ]
    )
    counts = njt.read_witnesses(raw, {}, {})
    assert counts.counts() == {**QUIET, "running": 2, "added": 1, "missed": 1}


def _fallback(lines: dict[str, str], row: dict) -> str:
    """What a withheld row reads: its line and number where its route has a line, else
    "Train" and the number (every row here carries a number)."""
    line = lines.get(row["route_id"] or "")
    return f"{line} {row['train_num']}" if line else f"Train {row['train_num']}"


def test_every_marked_unjoined_train_reads_its_line_and_number_not_a_station(held):
    """THE WITHHOLDING (Q8), on the stand-in whose trip ids are replaced: every train is
    unjoined and every trip marked, so every placed train and every board row reads its
    line and number. Without it the decode names a station on 62 of 65 placed trains, 45 of
    them another station than the train's own last stop: train 6666 runs to Penn Station New
    York, whose new id 105 the held table gives New Bridge Landing (mutation 4's case)."""
    raw = TRIPS_REPLACED.read_bytes()
    stations = {stop["name"] for stop in held.stops.values()}
    trains, arrivals, _, _ = njt.decode_njt_trip_updates(
        raw, held.stops, held.trips, NOW, held.lines
    )
    marked = njt.read_witnesses(raw, held.stops, held.trips).marked
    rows = [row for board in arrivals.values() for row in board]
    assert (len(trains), len(rows)) == (65, 556)
    assert {row.get("identity") for row in [*trains, *rows]} == {njt.UNJOINED}
    assert {row["trip_id"] for row in [*trains, *rows]} <= marked

    # WITHOUT the withholding: the held table's name for each train's last call. The truth
    # is the same trains in the old numbering (the committed capture) under the same table.
    truth_trains, _, _, _ = njt.decode_njt_trip_updates(
        CAPTURE.read_bytes(), held.stops, {}, NOW, held.lines
    )
    truth = {train["train_num"]: train["headsign"] for train in truth_trains}
    named = [train for train in trains if train["headsign"] in stations]
    assert len(named) == 62
    assert len([t for t in named if t["headsign"] != truth[t["train_num"]]]) == 45
    by_trip = {train["trip_id"]: train for train in trains}
    assert (by_trip["104"]["train_num"], by_trip["104"]["headsign"]) == (
        "6666",
        "New Bridge Landing",
    )
    assert truth["6666"] == "Penn Station New York"

    held_trains, held_arrivals = njt.withhold_names(trains, arrivals, marked, held.lines)

    withheld_rows = [row for board in held_arrivals.values() for row in board]
    assert (len(held_trains), len(withheld_rows)) == (65, 556)
    # Line and number everywhere but one ADDED train that names no route (1 train, 4 rows).
    assert [
        len([row for row in group if row["route_id"] not in held.lines]) for group in (trains, rows)
    ] == [1, 4]
    for before, after in zip([*trains, *rows], [*held_trains, *withheld_rows], strict=True):
        assert after["headsign"] == _fallback(held.lines, before)
        assert after["headsign"] not in stations
        # Only the name moves: the row is otherwise the decode's.
        assert after == {**before, "headsign": after["headsign"]}
    withheld = {train["trip_id"]: train["headsign"] for train in held_trains}
    assert withheld["104"] == "Morris & Essex Line 6666"
    assert withheld["njt:3598"] == "North Jersey Coast Line 3598"  # ADDED, was New Bridge Landing
    assert withheld["njt:3127"] == "Train 3127"  # ADDED with no route: no line to name
    # The mark decides, not whether the held name happened to be right: train 0858 does run
    # to Hoboken, whose id the renumbering kept, and is withheld all the same.
    assert (by_trip["17"]["headsign"], truth["0858"]) == ("Hoboken", "Hoboken")
    assert withheld["17"] == "Morris & Essex Line 0858"
    # The board at 105, New York Penn's new id, which the held table calls New Bridge Landing.
    assert [row["headsign"] for row in held_arrivals["105"]] == [
        "Northeast Corridor 3961",
        "Montclair-Boonton Line 6283",
        "Morris & Essex Line 6655",
        "North Jersey Coast Line 3598",
        "Northeast Corridor 3875",
        "Morris & Essex Line 6359",
    ]
    # New lists: the decode's own rows still read what the decode named them.
    assert by_trip["104"]["headsign"] == "New Bridge Landing"


def test_the_withholding_never_touches_a_clean_join(held):
    """The committed pair's 6 marked trips (fast pairs, no absent stop) are all clean joins:
    the schedule speaks for them, so the mark withholds nothing and every row is the
    decode's. Non-vacuous: all 6 are placed, with the schedule's headsigns."""
    raw = CAPTURE.read_bytes()
    trains, arrivals, _, _ = njt.decode_njt_trip_updates(
        raw, held.stops, held.trips, NOW, held.lines
    )
    marked = njt.read_witnesses(raw, held.stops, held.trips).marked
    assert {t["trip_id"]: t["headsign"] for t in trains if t["trip_id"] in marked} == {
        "2131698": "Gladstone",
        "2131923": "Gladstone",
        "2132007": "Gladstone",
        "2132029": "Long Branch",
        "2132094": "Bay Head",
        "2132098": "Gladstone",
    }
    assert not [t for t in trains if t["trip_id"] in marked and "identity" in t]

    held_trains, held_arrivals = njt.withhold_names(trains, arrivals, marked, held.lines)

    assert held_trains == trains
    assert held_arrivals == arrivals


def test_the_committed_stand_ins_are_the_generators_bytes(capsys):
    """The stand-ins are what gen_njt_stop_standin.py builds from committed files alone, so
    a hand edit to either .pb, the map or the capture is caught here."""
    built = {path.name: raw for path, raw in gen.build().items()}
    assert sorted(built) == sorted([TRIPS_REPLACED.name, TRIPS_KEPT.name])
    assert built[TRIPS_REPLACED.name] == TRIPS_REPLACED.read_bytes()
    assert built[TRIPS_KEPT.name] == TRIPS_KEPT.read_bytes()
    assert gen.main(["gen_njt_stop_standin.py", "--check"]) == 0
    assert capsys.readouterr().out == "both stand-ins are the generator's bytes\n"


def _stops_by_name(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {row["stop_name"]: row for row in csv.DictReader(fh)}


def _stops_by_id(path: Path) -> dict[str, dict]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {row["stop_id"]: row for row in csv.DictReader(fh)}


def test_the_map_carries_penn_and_newark_penn_to_their_2026_11_06_ids():
    """Spot-checked against the 2026-11-06 publication's committed stops: the old ids of New
    York Penn and Newark Penn (found in njt_gtfs by name) map to 105 and 107, the ids that
    publication gives them, with their stop codes held. And the old ids 109 and 112 went to
    North Elizabeth and Orange, so a held table read with the new ids names other stations."""
    id_map = json.loads(RENUMBERING.read_text(encoding="utf-8"))["id_map"]
    old = _stops_by_name(NJT_GTFS / "stops.txt")
    new = _stops_by_id(STOPS_2026_11_06)
    assert set(id_map) == set(_stops_by_id(NJT_GTFS / "stops.txt"))

    penn, newark = old["Penn Station New York"], old["Newark Penn Station"]
    assert (penn["stop_id"], newark["stop_id"]) == ("109", "112")
    assert (id_map["109"], id_map["112"]) == ("105", "107")
    assert (new["105"]["stop_name"], new["105"]["stop_code"]) == ("NEW YORK PENN STATION", "NY")
    assert (new["107"]["stop_name"], new["107"]["stop_code"]) == ("NEWARK PENN STATION", "NP")
    assert (penn["stop_code"], newark["stop_code"]) == ("NY", "NP")

    elizabeth, orange = old["North Elizabeth"], old["Orange"]
    assert (id_map[elizabeth["stop_id"]], id_map[orange["stop_id"]]) == ("109", "112")
    assert (new["109"]["stop_name"], new["112"]["stop_name"]) == ("NORTH ELIZABETH", "ORANGE")


def _calls_feed(trips) -> bytes:
    """A FeedMessage of (entity id, [(stop id, arrival, departure)]) trips with empty trip
    ids and no relationship, so only the stop witness has anything to say."""
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(NOW)
    for entity_id, calls in trips:
        entity = feed.entity.add()
        entity.id = entity_id
        entity.trip_update.trip.trip_id = ""
        for stop_id, arrival, departure in calls:
            call = entity.trip_update.stop_time_update.add()
            call.stop_id = stop_id
            if arrival is not None:
                call.arrival.time = int(arrival)
            if departure is not None:
                call.departure.time = int(departure)
    return feed.SerializeToString()


# 9999-12-31T23:59:59Z, the last second a four-digit year can name.
YEAR_9999 = 253402300799


def test_extreme_values_stop_no_witness(held):
    """Values no publisher has sent stop nothing: each reads to counts and raises nothing.

    The overnight body (a valid header and no entity, 13 bytes as the probe recorded it)
    counts nothing. A call in year 9999 is a time like any other. A stop whose coordinates
    parse to infinity or to NaN leaves its pairs unmeasured (_distance_m; item 7 on PR #165:
    a NaN used to be measured at no distance). An empty stop table makes every call absent
    and measures nothing; an empty trip table makes every trip id a miss."""
    overnight = _calls_feed([])
    assert len(overnight) == 13
    assert njt.read_witnesses(overnight, held.stops, held.trips).counts() == QUIET

    stops = {
        "A": {"id": "A", "name": "Alpha", "lat": 40.750048, "lon": -73.992358},
        "B": {"id": "B", "name": "Beta", "lat": 40.734221, "lon": -74.164557},
        # What a stops.txt "inf" and "nan" parse to: the parser's float() accepts both.
        "INF": {"id": "INF", "name": "Inf", "lat": float("inf"), "lon": float("-inf")},
        "NAN": {"id": "NAN", "name": "NaN", "lat": float("nan"), "lon": float("nan")},
    }
    raw = _calls_feed(
        [
            # 14.6 km in 799 s, both ends in year 9999: measured, about 66 km/h.
            ("1", [("A", None, YEAR_9999 - 799), ("B", YEAR_9999, None)]),
            # Year 9999 to now runs backwards: no positive interval, unmeasured.
            ("2", [("A", None, YEAR_9999), ("B", NOW, None)]),
            ("3", [("INF", None, NOW), ("A", NOW + 60, None)]),
            ("4", [("A", None, NOW), ("INF", NOW + 60, None)]),
            ("5", [("NAN", None, NOW), ("A", NOW + 60, None)]),
        ]
    )
    counts = njt.read_witnesses(raw, stops, {})
    assert counts.counts() == {**QUIET, "running": 5, "measured_pairs": 1}
    assert counts.marked == frozenset()

    capture = CAPTURE.read_bytes()
    assert njt.read_witnesses(capture, {}, held.trips).counts() == {
        **QUIET,
        "running": 90,
        "added": 4,
        "absent_stop_trips": 90,
        "absent_stop_calls": 1231,
    }
    assert njt.read_witnesses(capture, held.stops, {}).counts() == {
        **QUIET,
        "running": 90,
        "added": 4,
        "missed": 86,
        "measured_pairs": 1130,
        "fast_pairs": 8,
    }
    assert njt.read_witnesses(capture, {}, {}).counts() == {
        **QUIET,
        "running": 90,
        "added": 4,
        "missed": 86,
        "absent_stop_trips": 90,
        "absent_stop_calls": 1231,
    }


def test_a_decode_whose_only_pair_has_a_nan_place_leaves_an_open_stop_run_standing():
    """Item 7 on PR #165: a pair with a NaN place is unmeasured, so a decode whose only pair
    has one measured nothing and cannot say. Measured at no distance, it was one slow pair of
    one, a share under 25% with no absent stop, and it ended the run."""
    stops = {
        "A": {"id": "A", "name": "Alpha", "lat": 40.750048, "lon": -73.992358},
        "NAN": {"id": "NAN", "name": "NaN", "lat": float("nan"), "lon": -74.164557},
    }
    raw = _calls_feed([("1", [("A", None, NOW), ("NAN", NOW + 60, None)])])
    counts = njt.read_witnesses(raw, stops, {})
    assert counts.counts() == {**QUIET, "running": 1}
    open_stop = njt.StopRun(1.0, 2.0)
    assert njt.stop_run(open_stop, counts, NOW) == open_stop
    assert njt._distance_m(stops["A"], stops["NAN"]) is None


def test_a_count_of_zero_moves_the_runs_as_specified():
    """A decode that counts nothing starts nothing, and ends a run only where it can say
    so: a MISS run at a decode that checked at least five trips and missed none, a stop run
    at a decode with a measured pair and no absent stop. An overnight body (nothing checked,
    nothing measured) returns each run as it found it, and no share is taken of no pairs."""
    zero = njt.WitnessCounts(0, 0, 0, 0, 0, 0, 0)
    two_missed = njt.WitnessCounts(90, 0, 2, 0, 0, 0, 0)
    one_slow_pair = njt.WitnessCounts(1, 0, 0, 0, 0, 1, 0)
    open_miss = njt.MissRun(1.0, 2.0, None, None)
    open_stop = njt.StopRun(1.0, 2.0)

    assert njt.miss_meets_code(zero) is False
    assert njt.miss_run(None, zero, 0, NOW) is None
    assert njt.miss_run(open_miss, zero, 0, NOW) == open_miss
    assert njt.miss_run(open_miss, zero, 4, NOW) == open_miss
    assert njt.miss_run(open_miss, zero, 5, NOW) is None
    assert njt.miss_run(open_miss, two_missed, 86, NOW) == open_miss
    assert njt.miss_past_hold(None) is False

    assert njt.stop_share_past(zero) is False
    assert njt.stop_past_threshold(zero) is False
    assert njt.stop_run(None, zero, NOW) is None
    assert njt.stop_run(open_stop, zero, NOW) == open_stop
    assert njt.stop_run(open_stop, one_slow_pair, NOW) is None
    assert njt.stop_past_hold(None) is False


# ---------------------------------------------------------------------------
# The review round's findings on the runs and the counts (F2, F8, F9, F12)
# ---------------------------------------------------------------------------


def _w(running: int, missed: int, *, absent: int = 0, measured: int = 0, fast: int = 0):
    """WitnessCounts with only the counts a run reads."""
    return njt.WitnessCounts(running, 0, missed, absent, absent, measured, fast)


def test_the_miss_codes_share_arm_is_ten_percent_of_the_running_trains():
    """Q9's code: 5 or more misses that are not ADDED AND 10% or more of those running. 5 of
    90 (5.6%) is under the share; 9 of 90 (10.0%) meets it; 5 of 50 meets it too (the review
    round's F9: no test reached the share arm, so dropping it went unseen)."""
    assert not njt.miss_meets_code(_w(90, 5))
    assert njt.miss_meets_code(_w(90, 9))
    assert njt.miss_meets_code(_w(50, 5))
    assert not njt.miss_meets_code(_w(40, 4))


def test_the_miss_codes_hold_is_its_own_inside_the_miss_run():
    """The code's run starts at the first decode that meets the code, not the MISS run's,
    and its 600 s are measured from there (F9: every fixture met the code from the run's
    first decode, so a hold read off the run's own fields passed too)."""
    run = njt.miss_run(None, _w(90, 3), 40, 0.0)
    assert run == njt.MissRun(0.0, 0.0, None, None)
    run = njt.miss_run(run, _w(90, 9), 40, 500.0)
    assert run == njt.MissRun(0.0, 500.0, 500.0, 500.0)
    run = njt.miss_run(run, _w(90, 9), 40, 1000.0)
    assert not njt.miss_past_hold(run), "600 s of the run, 500 of the code"
    run = njt.miss_run(run, _w(90, 9), 40, 1100.0)
    assert njt.miss_past_hold(run)


def test_a_judged_decode_under_the_code_ends_the_codes_hold():
    """THE REVIEW ROUND'S F2. The code's hold used to end only with the whole MISS run, which
    ends only at no miss, so a decode that met the code, three hours of judged decodes with
    two misses, and one more that met it raised njt-schedule-behind on that one decode. Now
    a decode that can judge and does not meet the code ends the code's hold (as a judged
    decode under the share ends a behind run), while the MISS run holds; and a decode that
    cannot judge leaves it, as it leaves a behind run."""
    run = njt.miss_run(None, _w(40, 5), 40, 0.0)
    assert run == njt.MissRun(0.0, 0.0, 0.0, 0.0)
    for k in range(1, 541):
        run = njt.miss_run(run, _w(40, 2), 40, 20.0 * k)
    assert run == njt.MissRun(0.0, 0.0, None, None), "the MISS run holds, its code's hold ends"
    run = njt.miss_run(run, _w(40, 5), 40, 10800.0)
    assert run == njt.MissRun(0.0, 10800.0, 10800.0, 10800.0)
    assert not njt.miss_past_hold(run)
    # Three misses, under the code, at a decode that can judge: the code's hold ends too.
    run = njt.miss_run(run, _w(40, 3), 40, 10820.0)
    assert run == njt.MissRun(0.0, 10820.0, None, None)
    # A decode that cannot judge (4 checked) leaves the code's hold as it found it.
    run = njt.miss_run(run, _w(40, 5), 40, 10840.0)
    run = njt.miss_run(run, _w(40, 3), 4, 10860.0)
    assert run == njt.MissRun(0.0, 10860.0, 10840.0, 10840.0)
    run = njt.miss_run(run, _w(40, 2), 4, 10880.0)
    assert run == njt.MissRun(0.0, 10860.0, 10840.0, 10840.0)
    run = njt.miss_run(run, _w(40, 5), 40, 11440.0)
    assert njt.miss_past_hold(run)


def test_a_few_trips_at_an_absent_stop_keep_an_open_stop_run_open():
    """Q8's end of a stop run needs NO trip at an absent stop id and a measured share under
    25%: one to four trips at an absent id under the share neither end it nor lengthen it
    (the review round's F8: no test held the absent arm of the end)."""
    run = njt.stop_run(None, _w(90, 0, absent=5, measured=1130, fast=8), 0.0)
    assert run == njt.StopRun(0.0, 0.0)
    for absent in (1, 4):
        assert njt.stop_run(run, _w(90, 0, absent=absent, measured=1130, fast=8), 20.0) is run
    assert njt.stop_run(run, _w(90, 0, absent=0, measured=1130, fast=8), 40.0) is None


def test_the_share_arm_starts_a_run_only_at_five_fast_pairs():
    """Item 3 on PR #165 (the review round's F3): Q8's share arm is past only at 5 or more
    fast pairs making 25% or more of the measured pairs. One fast pair of one, and four of
    four, start no run; five of twenty (25%) do; five of twenty-one (23.8%) do not."""
    for measured, fast in ((1, 1), (4, 4), (16, 4), (21, 5)):
        counts = _w(90, 0, measured=measured, fast=fast)
        assert njt.stop_past_threshold(counts) is False, (measured, fast)
        assert njt.stop_run(None, counts, 0.0) is None, (measured, fast)
    counts = _w(90, 0, measured=20, fast=5)
    assert njt.stop_past_threshold(counts) is True
    assert njt.stop_run(None, counts, 0.0) == njt.StopRun(0.0, 0.0)


def test_the_floor_does_not_let_a_few_fast_pairs_end_a_run():
    """The floor governs starting a run, never ending one: a decode at or past 25% on fewer
    than five fast pairs cannot say, and an open run stands, neither ended nor lengthened.
    It ends at a decode under 25% with no trip at an absent stop id, as Q8 has it."""
    run = njt.stop_run(None, _w(90, 0, measured=919, fast=556), 0.0)
    assert run == njt.StopRun(0.0, 0.0)
    for measured, fast in ((1, 1), (4, 4), (16, 4), (8, 2)):
        assert njt.stop_run(run, _w(90, 0, measured=measured, fast=fast), 20.0) is run
    assert njt.stop_run(run, _w(90, 0, measured=17, fast=4), 40.0) is None, "4 of 17, 23.5%"
    assert njt.stop_run(run, _w(90, 0, measured=1130, fast=8), 40.0) is None


def test_a_call_that_names_no_stop_is_not_counted_absent():
    """A stop_time_update with no stop_id names no stop for the table to lack: GTFS-realtime
    allows one with a stop_sequence alone, and counting it absent would make five such trips
    a stop run (the review round's F12: no fixture call had an empty id)."""
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(NOW)
    for k in range(6):
        entity = feed.entity.add()
        entity.id = f"90{k}"
        entity.trip_update.trip.trip_id = ""
        call = entity.trip_update.stop_time_update.add()
        call.stop_sequence = 1
        call.arrival.time = int(NOW) + 60
    counts = njt.read_witnesses(feed.SerializeToString(), {}, {})
    assert counts.counts() == {**QUIET, "running": 6}
    assert counts.marked == frozenset()
