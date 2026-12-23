#!/usr/bin/env python
"""F02 (P1): "Canceled railroad services remain normal GPS markers."

Reproduction and regression check for the 2026-09-05 audit finding F02, recorded
in docs/reviews/audit-2026-09-05.md section 1.

THE AUDIT'S CLAIM, quoted verbatim from that section:

    "The captured LIRR TripUpdate `6004XX_2026-06-20_T` marks its trip
    `CANCELED`, while a separate GPS entity remains present. The application
    emits that trip as route 5, train 508. The canceled train is the first
    record in the expected golden output. Synthetic checks also reproduce the
    issue in the combined TripUpdate/VehiclePosition layout used by Metro-North.
    The existing cancellation filter correctly removes predictions and station
    placement, but runs after GPS records have already been accepted. Thus the
    station board and map can disagree about whether this is a passenger
    service."

RUN (from the repository root):

    .venv/bin/python docs/reviews/audit-2026-09-05/f02_canceled_railroad_gps.py

Exits 0 while the record matches the code, non-zero with a message naming the
changed measurement when it does not.

FIXED ON claude/release1-small-fixes, SO THIS IS NOW A REGRESSION CHECK ON THE FIX.
Every panel drives the same bytes, the same clocks and the same production functions
as before; what changed is the value each one is required to measure, and each check
that moved says the old value in its label so the before and the after read side by
side. In one line: cancellation is resolved BEFORE GPS emission, so the canceled trip
is one of 69 positioned vehicles on the wire and not one of the 68 the shared rule's
base accepts.

The panel that gained a row is the control table in Panel C. It now also drives a
TripUpdate that says SCHEDULED while the VehicleDescriptor says CANCELED, because the
capture's own canceled vehicle reports SCHEDULED on its own descriptor: a decoder that
read the vehicle instead of joining to the TripUpdate would pass every other row here
and still ship the defect.

F01'S AGE GATE (contract 6.3, claude/freshness-6-3-positions) MOVED FOUR COUNTS AND ONE
CONTROL, AND LEFT THIS FINDING'S FIX AS IT WAS. The GPS pass now serves only the vehicles
section 3.4's position ladder draws at their own position: 38 of the 68 the base rule
accepts on this capture, with 6 estimated by the placement pass and 24 withheld and
counted. So the GPS decode and its golden go 68 to 38, the placement pass 56 to 62, and
/api/railroads, at Panel D's clock, 157 to 137 (EXPECT["api_railroad_records"] says
how). Panel B's check of the positioned vehicles the GPS pass leaves out moves with the
first, from exactly the canceled one to 31: that one, plus the 30 the gate moves off
that surface. The capture's canceled vehicle is 50517 s old against its header, past
OBS_MAX_S, so on these bytes the gate would drop it too and its absence is
over-determined: removing the cancellation guard would change nothing Panel B can see.
So every control row in Panel C, and BOTH runs in Panel D, the CANCELED run as much as
the SCHEDULED control, stamp that one vehicle's fix 10 s behind the header, a fix the
gate draws (step 1), and cancellation is the only rule left that can drop it. Panel D
therefore labels neither of its runs "as captured": they are the capture with that one
fix rewritten. Without the rewrite the SCHEDULED control's GPS column read False, and
the table proved nothing about cancellation.

WHAT IS MEASURED, AND HOW

  Panel A  Fixture forensics. The committed capture backend/tests/fixtures/
           railroad_lirr.pb is parsed with the real gtfs_realtime_bindings and
           the CANCELED TripUpdate is matched against the positioned vehicle
           entities by trip_id. Establishes claim (a): the real trip id, the
           CANCELED schedule relationship, and the separate GPS entity.
           (The audit wrote "6004XX" as if the X characters were placeholders.
           They are not: the literal trip id in the capture is
           "6004XX_2026-06-20", TripUpdate entity "6004XX_2026-06-20_T",
           vehicle entity "6004XX_2026-06-20_V".)

  Panel B  Claim (b). Production feeds._decode_railroad_vehicles is run over the
           capture with `now` frozen to that capture's own header timestamp, and
           its output is compared to the committed golden
           backend/tests/fixtures/railroad_lirr_expected.json.

  Panel C  Claim (c) at the decoder. Production feeds._decode_railroad_feed (the
           placement plus arrivals pass) is run over the same bytes and the same
           committed stops, and every emitted arrival row and placed train is
           searched for the trip. A CONTROL then isolates the cause: the same
           capture is re-serialized with that one entity's
           trip.schedule_relationship changed (to SCHEDULED, to DELETED, and a
           variant where the VEHICLE descriptor rather than the TripUpdate is
           marked CANCELED), and the decode clock is frozen inside the capture's
           own world, just before the trip's two stop times, so the arrivals side
           is not vacuous. Injected: the schedule_relationship value, and in every
           row the witness vehicle's timestamp, 10 s behind the header, so that
           F01's age gate keeps it and cancellation alone decides (see above).

  Panel D  Claim (c) on the rider surfaces. The real FastAPI app is driven: the
           production poller main._refresh_railroads runs against an
           httpx.MockTransport that serves the two committed captures (no socket
           is opened, no NJ Transit host is ever named), then GET /api/railroads
           and GET /api/railroad-arrivals/LIRR/{83,198} are served through
           httpx.ASGITransport. The map endpoint and the station board are read
           from the same poll. The same two runs are made with the captured
           CANCELED bytes and with the SCHEDULED control bytes, the witness's fix
           made fresh in both, for Panel C's reason.

  Panel E  Claim (d). A synthetic feed in Metro-North's COMBINED
           TripUpdate + VehiclePosition entity layout, shaped after the real
           combined entity in railroad_mnr.pb, is built at SCHEDULED, CANCELED
           and DELETED and run through the same two production decoders with the
           committed MNR stops. Injected: the whole feed, which is why the
           SCHEDULED control is built too.

  Panel F  Claim (e). DELETED versus CANCELED on the GPS path, plus the enum
           value the installed binding resolves and the requirements pin that
           the repository added for it.

  Panel G  Whether the emitted GPS record carries ANY marking of cancellation.

PRODUCTION CODE EXERCISED (nothing here re-implements it):
  feeds._decode_railroad_vehicles, feeds._decode_railroad_feed,
  feeds._decode_railroad_placements, feeds.fetch_railroad_trains (through the
  poller), main._refresh_railroads, and the /api/railroads and
  /api/railroad-arrivals routes on main.app.

HERMETIC AND DETERMINISTIC: committed fixtures only, no live feed, no network
transport, no NJ Transit anything, and no dependence on today's date. Every
clock used by the decoders is a constant taken from inside the captures.
"""

from __future__ import annotations

import asyncio
import json
import sys
import types
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
# CONTAINMENT, INSTALLED BEFORE THE FIRST BACKEND IMPORT. env_seams calls load_dotenv
# when it is imported, so a credential scrub that runs before that import is undone by
# it; the addresses set here are what make this process unable to reach NJ Transit at
# all. See _hermetic for the leak this closes and the measurement behind it.
sys.path.insert(0, str(Path(__file__).resolve().parent))
import _hermetic  # noqa: E402

_hermetic.contain()

sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "backend" / "tests"))

import httpx  # noqa: E402
from google.transit import gtfs_realtime_pb2 as pb  # noqa: E402

import cache  # noqa: E402
import feeds  # noqa: E402
import feeds.railroad as railroad_mod  # noqa: E402
import held_generations  # noqa: E402  (the shared setup helper: Release 2, Step 4a)
import main  # noqa: E402
import models  # noqa: E402
from feeds.shared import _DROP_TRIP_RELATIONSHIPS, NYC_TZ  # noqa: E402

# CONTAINMENT, ASSERTED NOW THAT THE BACKEND HAS BEEN IMPORTED. env_seams ran
# load_dotenv during those imports, so this is where the credentials it may have
# refilled are dropped again and where the addresses are checked against the real
# NJ Transit host. Raises rather than warns: a script that cannot prove it is
# contained must not run at all.
_hermetic.verify()


FIX = ROOT / "backend" / "tests" / "fixtures"
SR = pb.TripDescriptor.ScheduleRelationship

# The trip under test, read out of the committed capture (Panel A re-derives it).
TRIP_ID = "6004XX_2026-06-20"
TU_ENTITY_ID = "6004XX_2026-06-20_T"
VEHICLE_ENTITY_ID = "6004XX_2026-06-20_V"

# Recorded expectations. Each is asserted below; a changed number fails the run
# with a message rather than silently rewriting the audit record.
EXPECT = {
    "lirr_header": 1782006915,
    "lirr_entities": 201,
    "canceled_trip_updates": 8,
    "positioned_trip_ids": 69,
    # 38, not the 69 positioned vehicles on the wire. The fix drops the canceled one
    # before emission, which left 68 until contract 6.3; F01's age gate then serves only
    # the 38 of those 68 that section 3.4's ladder draws at their own position (6 more
    # are estimated by the placement pass and 24 withheld and counted). The wire count
    # stays 69 above, which is what makes the difference measurable.
    "gps_trains": 38,
    "golden_records": 38,
    # The 56 trips with no vehicle, placed as they always were, plus the gate's 6.
    "placed_at_header_now": 62,
    # The positioned vehicles, other than the canceled one, that the gate moves off the
    # GPS surface: the 6 estimated and the 24 withheld.
    "gated_off_the_gps_surface": 30,
    # The witness's own fix against the header: past OBS_MAX_S, so on the captured bytes
    # the age gate would drop it as well (see the docstring).
    "witness_fix_age_s": 50517,
    "arrival_stations_at_header_now": 117,
    "arrival_rows_at_header_now": 765,
    "control_rows_canceled": 1005,
    "control_rows_scheduled": 1007,
    "control_own_rows_scheduled": 2,
    # 137, and 157 before F01's age gate, at CONTROL_NOW (51915 s before the header, the
    # clock Panel D freezes). The gate reads every age against the header and asks
    # placeability at that clock: LIRR serves 38 of its 68 as GPS where it served all 68,
    # and places 66 where it placed 56, the 6 estimates plus 4 of the 24 whose fresh
    # predictions (27 to 529 s old) still have stops at CONTROL_NOW, 3 of them estimated
    # and 1 placed; the other 20 are withheld. Metro-North's 33 markers are unchanged.
    "api_railroad_records": 137,
    "api_stop83_rows_captured": 6,
    "api_stop83_rows_control": 7,
    "api_stop198_rows_captured": 6,
    "api_stop198_rows_control": 7,
    "mnr_synth_arrival_rows_scheduled": 3,
    "deleted_enum": 7,
}

# The capture's canceled trip has stop times about 14 hours BEFORE its own feed
# header, so at header time it has no upcoming stop at all and its absence from
# the arrivals board would be over-determined. CONTROL_NOW is a clock taken from
# inside the capture, 622 seconds before that trip's first stop time, so the
# arrivals comparison is about the cancellation filter and nothing else. It is
# never today's wall clock.
CONTROL_NOW = 1781955000.0

failures: list[str] = []


def check(label: str, got, want) -> None:
    """Record one assertion. Everything is checked, then the run fails once."""
    if got != want:
        failures.append(f"{label}: measured {got!r}, audit record says {want!r}")


def banner(title: str) -> None:
    print()
    print("=" * 78)
    print(title)
    print("=" * 78)


def arrival_rows(arrivals: dict) -> list[tuple[str, str, dict]]:
    """Flatten {stop_id: {bucket: [row]}} to (stop_id, bucket, row) triples."""
    return [
        (stop_id, bucket, row)
        for stop_id, buckets in arrivals.items()
        for bucket, rows in buckets.items()
        for row in rows
    ]


# ---------------------------------------------------------------- fixtures ---

LIRR_RAW = (FIX / "railroad_lirr.pb").read_bytes()
MNR_RAW = (FIX / "railroad_mnr.pb").read_bytes()
LIRR_STOPS = json.loads((FIX / "railroad_lirr_stops.json").read_text())
MNR_STOPS = json.loads((FIX / "railroad_mnr_stops.json").read_text())
GOLDEN = json.loads((FIX / "railroad_lirr_expected.json").read_text())


# The witness vehicle's fix in every control: this many seconds behind the header.
FRESH_WITNESS_S = 10


def flipped(raw: bytes, *, trip_sr=None, vehicle_sr=None) -> bytes:
    """The captured LIRR feed with the schedule_relationship of the trip under test
    changed as asked, and the witness vehicle's fix stamped FRESH_WITNESS_S behind the
    header. Every other byte of the capture is left alone.

    WHY THE FIX IS MADE FRESH IN EVERY CONTROL (F01's age gate, contract 6.3). As
    captured, the witness's fix is 50517 s old, past OBS_MAX_S, so the gate withholds it
    whatever its TripUpdate says, and a SCHEDULED control would read absent exactly like
    the CANCELED original: the table would stop being about cancellation. At 10 s the
    gate draws it at its own position (step 1), so the schedule_relationship is the only
    thing left that decides."""
    feed = pb.FeedMessage()
    feed.ParseFromString(raw)
    header = int(feed.header.timestamp)
    for entity in feed.entity:
        if trip_sr is not None and entity.HasField("trip_update"):
            if entity.trip_update.trip.trip_id == TRIP_ID:
                entity.trip_update.trip.schedule_relationship = trip_sr
        if entity.HasField("vehicle") and entity.vehicle.trip.trip_id == TRIP_ID:
            if vehicle_sr is not None:
                entity.vehicle.trip.schedule_relationship = vehicle_sr
            entity.vehicle.timestamp = header - FRESH_WITNESS_S
    return feed.SerializeToString()


# ------------------------------------------------- Panel A: the capture -------

banner("PANEL A: what the committed LIRR capture actually contains (claim a)")

lirr_feed = pb.FeedMessage()
lirr_feed.ParseFromString(LIRR_RAW)
HEADER_NOW = float(lirr_feed.header.timestamp)

canceled_ids = {
    e.trip_update.trip.trip_id
    for e in lirr_feed.entity
    if e.HasField("trip_update")
    and e.trip_update.trip.schedule_relationship in _DROP_TRIP_RELATIONSHIPS
}
positioned_ids = {
    e.vehicle.trip.trip_id
    for e in lirr_feed.entity
    if e.HasField("vehicle") and e.vehicle.HasField("position")
}
both = sorted(canceled_ids & positioned_ids)

tu_entity = next(e for e in lirr_feed.entity if e.id == TU_ENTITY_ID)
veh_entity = next(e for e in lirr_feed.entity if e.id == VEHICLE_ENTITY_ID)

print("fixture                    backend/tests/fixtures/railroad_lirr.pb")
print(f"feed header timestamp      {int(HEADER_NOW)}")
print(f"entities in the capture    {len(lirr_feed.entity)}")
print(f"TripUpdates dropped by the cancellation filter   {len(canceled_ids)}")
print(f"distinct positioned vehicle trip_ids             {len(positioned_ids)}")
print(f"trip_ids that are BOTH canceled and positioned   {both}")
print()
print(f"TripUpdate entity  id={tu_entity.id!r}")
print(f"    trip_id                {tu_entity.trip_update.trip.trip_id!r}")
print(f"    route_id               {tu_entity.trip_update.trip.route_id!r}")
print(
    f"    schedule_relationship  {tu_entity.trip_update.trip.schedule_relationship}"
    f" ({SR.Name(tu_entity.trip_update.trip.schedule_relationship)})"
)
print(f"    carries a vehicle?     {tu_entity.HasField('vehicle')}")
print(f"    stop_time_updates      {len(tu_entity.trip_update.stop_time_update)}")
for stu in tu_entity.trip_update.stop_time_update:
    when = stu.arrival.time or stu.departure.time
    name = LIRR_STOPS.get(stu.stop_id, {}).get("name")
    print(
        f"        stop {stu.stop_id:>4} {name:<14} t={when}"
        f"  ({when - int(HEADER_NOW):+d} s from this capture's header)"
    )
print()
print(f"SEPARATE vehicle entity  id={veh_entity.id!r}")
print(f"    vehicle.trip.trip_id   {veh_entity.vehicle.trip.trip_id!r}")
print(
    f"    vehicle.trip.schedule_relationship  "
    f"{veh_entity.vehicle.trip.schedule_relationship}"
    f" ({SR.Name(veh_entity.vehicle.trip.schedule_relationship)})"
)
print(
    f"    position               "
    f"lat={veh_entity.vehicle.position.latitude} lon={veh_entity.vehicle.position.longitude}"
)
print(f"    vehicle label / id     {veh_entity.vehicle.vehicle.label!r} / {veh_entity.vehicle.vehicle.id!r}")
print(f"    vehicle.timestamp      {veh_entity.vehicle.timestamp}")

check("LIRR capture header timestamp", int(HEADER_NOW), EXPECT["lirr_header"])
check("LIRR capture entity count", len(lirr_feed.entity), EXPECT["lirr_entities"])
check("canceled/deleted TripUpdates", len(canceled_ids), EXPECT["canceled_trip_updates"])
check("positioned vehicle trip_ids", len(positioned_ids), EXPECT["positioned_trip_ids"])
check("canceled AND positioned trip_ids", both, [TRIP_ID])
check(
    "TripUpdate schedule_relationship",
    SR.Name(tu_entity.trip_update.trip.schedule_relationship),
    "CANCELED",
)
check("TripUpdate route_id", tu_entity.trip_update.trip.route_id, "5")
check("TripUpdate entity carries no vehicle", tu_entity.HasField("vehicle"), False)
check("vehicle entity has a position", veh_entity.vehicle.HasField("position"), True)
check("vehicle label", veh_entity.vehicle.vehicle.label, "508")

# ------------------------------------ Panel B: GPS emission and the golden ----

banner("PANEL B: the production GPS decode and the committed golden (claim b)")

# With the committed stops, as the live path and the golden's recipe decode it: since
# contract 6.3 the GPS pass asks the placement pass whether a stale vehicle's trip can be
# estimated instead (backend/tests/test_feeds_railroad.py carries the recipe).
gps_trains, feed_ts = feeds._decode_railroad_vehicles(LIRR_RAW, "LIRR", HEADER_NOW, LIRR_STOPS)
gps_hits = [t for t in gps_trains if t["trip_id"] == TRIP_ID]
first = gps_trains[0]
witness_age = int(HEADER_NOW) - veh_entity.vehicle.timestamp
gated_off = len(positioned_ids) - 1 - len(gps_trains)

print(f"feeds._decode_railroad_vehicles(capture, 'LIRR', now=header, stops) -> {len(gps_trains)} GPS trains")
print(f"feed_timestamp returned                                        {feed_ts}")
print(f"records for the canceled trip                                  {len(gps_hits)}")
print(f"positioned vehicles on the wire                                {len(positioned_ids)}")
print(f"not on the GPS surface                                         "
      f"{len(positioned_ids) - len(gps_trains)}: the canceled one (F02) and {gated_off}")
print("    moved off it by F01's age gate (6 estimated by the placement pass, 24 withheld)")
print(f"the canceled vehicle's own fix, against the header             {witness_age} s,"
      f" past OBS_MAX_S ({cache.OBS_MAX_S:.0f} s):")
print("    the gate would drop it too, so on these bytes its absence is over-determined,")
print("    and Panel C's control is where cancellation is shown alone")
print()
print("BEFORE THE FIX this trip was emitted, and it was the FIRST of 69 records; the")
print("committed golden listed it first too, matching byte for byte, which is how it")
print("survived. The first record now is a running train:")
for key, value in first.items():
    print(f"    {key:<11} {value!r}")
print()
print(f"golden railroad_lirr_expected.json: now={GOLDEN['now']} records={len(GOLDEN['trains'])}")
print(f"golden record [0] trip_id/route_id/train_num  "
      f"{GOLDEN['trains'][0]['trip_id']!r} / {GOLDEN['trains'][0]['route_id']!r}"
      f" / {GOLDEN['trains'][0]['train_num']!r}")
print(f"canceled trip anywhere in the golden          "
      f"{any(t['trip_id'] == TRIP_ID for t in GOLDEN['trains'])}")
print(f"decoder output equals the golden list exactly  {gps_trains == GOLDEN['trains']}")

check("GPS trains decoded (68 before F01's age gate)", len(gps_trains), EXPECT["gps_trains"])
check("canceled trip emitted as GPS (was 1)", len(gps_hits), 0)
check(
    "positioned vehicles off the GPS surface: the canceled one, plus F01's gate (was 1)",
    len(positioned_ids) - len(gps_trains),
    1 + EXPECT["gated_off_the_gps_surface"],
)
check(
    "the canceled vehicle's fix is past OBS_MAX_S, so the age gate alone would drop it",
    (witness_age, witness_age > cache.OBS_MAX_S),
    (EXPECT["witness_fix_age_s"], True),
)
check("first emitted record is not the canceled trip", first["trip_id"] != TRIP_ID, True)
check("golden record count (68 before F01's age gate)", len(GOLDEN["trains"]), EXPECT["golden_records"])
check("canceled trip absent from the golden (was record 0)",
      any(t["trip_id"] == TRIP_ID for t in GOLDEN["trains"]), False)
check("decoder output matches the golden", gps_trains == GOLDEN["trains"], True)

# ------------------------- Panel C: both sides, at the production decoders ----

banner("PANEL C: map side versus board side, in the same decode (claim c)")

placed, arrivals = feeds._decode_railroad_feed(LIRR_RAW, "LIRR", LIRR_STOPS, HEADER_NOW)
rows = arrival_rows(arrivals)
placed_hits = [t for t in placed if t["trip_id"] == TRIP_ID]
row_hits = [r for r in rows if r[2]["trip_id"] == TRIP_ID]

print("at now = the capture's own header timestamp. The two passes AGREE now; before")
print("the fix the GPS row below read True while both others read False, which is the")
print("disagreement F02 named:")
print(f"    GPS pass       _decode_railroad_vehicles  {len(gps_trains)} trains,"
      f" canceled trip present: {bool(gps_hits)}")
print(f"    placement pass _decode_railroad_feed      {len(placed)} placed trains,"
      f" canceled trip present: {bool(placed_hits)}")
print(f"    arrivals pass  _decode_railroad_feed      {len(arrivals)} stations,"
      f" {len(rows)} rows, canceled trip rows: {len(row_hits)}")

check("placed trains at header now (56 before F01's gate added its 6 estimates)",
      len(placed), EXPECT["placed_at_header_now"])
check("arrival stations at header now", len(arrivals), EXPECT["arrival_stations_at_header_now"])
check("arrival rows at header now", len(rows), EXPECT["arrival_rows_at_header_now"])
check("canceled trip placed", len(placed_hits), 0)
check("canceled trip in arrivals", len(row_hits), 0)
check("canceled trip in GPS, the pass that used to disagree", len(gps_hits), 0)

print()
print("CONTROL. Same capture, same stops, decode clock frozen at"
      f" {CONTROL_NOW:.0f} (inside the capture, 622 s before the trip's first stop")
print("time), with that one entity's schedule_relationship changed, and in EVERY row")
print(f"the witness's fix stamped {FRESH_WITNESS_S} s behind the header, so F01's age gate")
print("keeps it and cancellation alone decides (flipped() says why):")
print()
print(f"    {'variant':<34}{'GPS':>5}{'trip in GPS':>13}{'placed':>8}"
      f"{'rows':>7}{'trip rows':>11}")

control_gps: dict[str, list[dict]] = {}
control_rows: dict[str, int] = {}
control_own: dict[str, int] = {}
variants = (
    ("as captured (TripUpdate CANCELED)", {}),
    ("TripUpdate flipped to SCHEDULED", {"trip_sr": SR.SCHEDULED}),
    ("TripUpdate flipped to DELETED", {"trip_sr": SR.DELETED}),
    ("VehicleDescriptor set CANCELED", {"vehicle_sr": SR.CANCELED}),
    # THE VARIANT THAT SEPARATES THE JOIN FROM THE VEHICLE'S OWN WORD, added with the
    # fix. The TripUpdate says the trip is running and the vehicle says it is
    # canceled; the vehicle is not the signal, so the train is emitted. A decoder
    # that read the vehicle's schedule_relationship instead of joining would drop it
    # here and would still pass every other row of this table.
    ("TripUpdate SCHEDULED, VehicleDescriptor CANCELED",
     {"trip_sr": SR.SCHEDULED, "vehicle_sr": SR.CANCELED}),
)
for label, kwargs in variants:
    raw = flipped(LIRR_RAW, **kwargs)
    v_gps, _ = feeds._decode_railroad_vehicles(raw, "LIRR", CONTROL_NOW, LIRR_STOPS)
    v_placed, v_arrivals = feeds._decode_railroad_feed(raw, "LIRR", LIRR_STOPS, CONTROL_NOW)
    v_rows = arrival_rows(v_arrivals)
    v_own = [r for r in v_rows if r[2]["trip_id"] == TRIP_ID]
    control_gps[label] = v_gps
    control_rows[label] = len(v_rows)
    control_own[label] = len(v_own)
    in_gps = any(t["trip_id"] == TRIP_ID for t in v_gps)
    print(f"    {label:<34}{len(v_gps):>5}{str(in_gps):>13}{len(v_placed):>8}"
          f"{len(v_rows):>7}{len(v_own):>11}")
    for stop_id, bucket, row in v_own:
        name = LIRR_STOPS[stop_id]["name"]
        print(f"        board row: stop {stop_id} {name}, bucket {bucket},"
              f" train {row['train_num']}, arrival {row['arrival']:.0f}")

captured_label = variants[0][0]
scheduled_label = variants[1][0]
deleted_label = variants[2][0]
vehicle_label = variants[3][0]
split_label = variants[4][0]

in_gps_by_label = {
    label: any(t["trip_id"] == TRIP_ID for t in control_gps[label]) for label, _ in variants
}
print()
print("BEFORE THE FIX the GPS output was identical across every variant, because the")
print("pass read no schedule_relationship at all: a canceled trip, a deleted trip and")
print("a running trip were the same feed from the map's point of view. Now the GPS")
print("column tracks the TRIP UPDATE and nothing else:")
for label, _ in variants:
    print(f"    {label:<48} trip in GPS: {in_gps_by_label[label]}")

check("control: canceled arrival rows", control_rows[captured_label], EXPECT["control_rows_canceled"])
check("control: canceled trip rows when CANCELED", control_own[captured_label], 0)
check("control: scheduled arrival rows", control_rows[scheduled_label], EXPECT["control_rows_scheduled"])
check(
    "control: canceled trip rows when SCHEDULED",
    control_own[scheduled_label],
    EXPECT["control_own_rows_scheduled"],
)
check("control: DELETED behaves like CANCELED", control_own[deleted_label], 0)
check(
    "control: vehicle-descriptor CANCELED does not reach the board",
    control_own[vehicle_label],
    0,
)
# The GPS column, which is what the fix changed. Each row states the trip's presence
# rather than comparing whole lists, so a failure names the variant that went wrong.
check("control GPS: absent when the TripUpdate says CANCELED", in_gps_by_label[captured_label], False)
check("control GPS: present when the TripUpdate says SCHEDULED", in_gps_by_label[scheduled_label], True)
check("control GPS: absent when the TripUpdate says DELETED", in_gps_by_label[deleted_label], False)
check(
    "control GPS: still absent when the VEHICLE also says CANCELED",
    in_gps_by_label[vehicle_label],
    False,
)
check(
    "control GPS: PRESENT when only the VEHICLE says CANCELED, because the join is the signal",
    in_gps_by_label[split_label],
    True,
)

# ------------------------------- Panel D: the same disagreement over HTTP ----

banner("PANEL D: the rider surfaces, through the real ASGI app (claim c)")


def mock_transport(lirr_bytes: bytes) -> httpx.MockTransport:
    """Serves the two committed captures for the two railroad feed URLs. Any
    other host is a bug in this script and raises rather than opening a socket."""

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url == feeds.RAILROAD_FEED_URLS["LIRR"]:
            return httpx.Response(200, content=lirr_bytes)
        if url == feeds.RAILROAD_FEED_URLS["MNR"]:
            return httpx.Response(200, content=MNR_RAW)
        raise AssertionError(f"unexpected upstream request: {url}")

    return httpx.MockTransport(handler)


async def poll_and_serve(lirr_bytes: bytes) -> tuple[dict, dict, dict]:
    """One production railroad poll over the given LIRR bytes, then the map
    endpoint and two station boards read from that same poll."""
    app = main.app
    app.state.feed_cache = {
        name: main._fresh_entry()
        for name in ("buses", "subways", "railroads", "path", "ferry", "njt")
    }
    app.state.railroad_feed_health = None
    held_generations.hold(app.state, railroad_stops={"LIRR": LIRR_STOPS, "MNR": MNR_STOPS})
    app.state.railroad_arrivals = {}
    app.state.railroad_positions = {}
    async with httpx.AsyncClient(transport=mock_transport(lirr_bytes)) as upstream:
        await main._refresh_railroads(app, upstream)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://f02.local") as api:
        feed = (await api.get("/api/railroads")).json()
        board83 = (await api.get("/api/railroad-arrivals/LIRR/83")).json()
        board198 = (await api.get("/api/railroad-arrivals/LIRR/198")).json()
    return feed, board83, board198


async def run_panel_d() -> dict:
    out = {}
    # The witness's fix is made fresh in BOTH runs (flipped always does), so the runs
    # differ in the one schedule_relationship, and F01's age gate would keep the witness
    # in either: as captured it is 50517 s old, and the gate alone would drop it.
    for label, lirr_bytes in (
        ("CANCELED, witness fix made fresh", flipped(LIRR_RAW)),
        ("SCHEDULED control, witness fix made fresh", flipped(LIRR_RAW, trip_sr=SR.SCHEDULED)),
    ):
        out[label] = await poll_and_serve(lirr_bytes)
    return out


# The decoders take `now` from feeds.railroad's module clock. Freeze it to the
# same in-capture constant Panel C used, so the poll is deterministic and does
# not depend on the day this script runs. Restored immediately afterwards.
real_time_module = railroad_mod.time
railroad_mod.time = types.SimpleNamespace(time=lambda: CONTROL_NOW)
try:
    panel_d = asyncio.run(run_panel_d())
finally:
    railroad_mod.time = real_time_module

for label, (feed, board83, board198) in panel_d.items():
    marker = [t for t in feed["data"] if t["trip_id"] == TRIP_ID]
    print(f"{label}")
    print(f"    GET /api/railroads                    {len(feed['data'])} markers,"
          f" canceled trip present: {bool(marker)}")
    if marker:
        print(f"        {json.dumps(marker[0], sort_keys=True)}")
    for stop_id, board in (("83", board83), ("198", board198)):
        board_rows = [row for rows in board["directions"].values() for row in rows]
        hits = [row for row in board_rows if row["trip_id"] == TRIP_ID]
        print(f"    GET /api/railroad-arrivals/LIRR/{stop_id:<4}"
              f"({board['stop_name']}): {len(board_rows)} rows,"
              f" train 508 present: {bool(hits)}")
    print()

cap_feed, cap_83, cap_198 = panel_d["CANCELED, witness fix made fresh"]
ctl_feed, ctl_83, ctl_198 = panel_d["SCHEDULED control, witness fix made fresh"]


def board_hits(board: dict) -> int:
    return sum(1 for rows in board["directions"].values() for row in rows if row["trip_id"] == TRIP_ID)


def board_total(board: dict) -> int:
    return sum(len(rows) for rows in board["directions"].values())


print("BEFORE THE FIX the map endpoint served the canceled train in BOTH runs, with a")
print("byte-identical record, while the station board served it only in the control:")
print("map and board disagreed about the same trip in the same response cycle. Now")
print("the map serves it only in the control too, and one marker separates the runs")
print(f"(both runs stamp the witness's fix {FRESH_WITNESS_S} s behind the header; as captured it"
      f" is {witness_age} s old and F01's age gate alone would drop it):")
print(f"    TripUpdate CANCELED,  witness fix made fresh  {len(cap_feed['data'])} markers,"
      f" train 508 present: {any(t['trip_id'] == TRIP_ID for t in cap_feed['data'])}")
print(f"    TripUpdate SCHEDULED, witness fix made fresh  {len(ctl_feed['data'])} markers, train 508 present: "
      f"{any(t['trip_id'] == TRIP_ID for t in ctl_feed['data'])}")

check("api: marker count (CANCELED, witness fix made fresh)", len(cap_feed["data"]), EXPECT["api_railroad_records"])
check("api: marker count (control)", len(ctl_feed["data"]), EXPECT["api_railroad_records"] + 1)
check("api: canceled trip on the map (CANCELED, witness fix made fresh; was 1)",
      sum(1 for t in cap_feed["data"] if t["trip_id"] == TRIP_ID), 0)
check("api: canceled trip on the map (control)",
      sum(1 for t in ctl_feed["data"] if t["trip_id"] == TRIP_ID), 1)
check("api: stop 83 rows (CANCELED, witness fix made fresh)", board_total(cap_83), EXPECT["api_stop83_rows_captured"])
check("api: stop 83 rows (control)", board_total(ctl_83), EXPECT["api_stop83_rows_control"])
check("api: stop 83 canceled-trip rows (CANCELED, witness fix made fresh)", board_hits(cap_83), 0)
check("api: stop 83 canceled-trip rows (control)", board_hits(ctl_83), 1)
check("api: stop 198 rows (CANCELED, witness fix made fresh)", board_total(cap_198), EXPECT["api_stop198_rows_captured"])
check("api: stop 198 rows (control)", board_total(ctl_198), EXPECT["api_stop198_rows_control"])
check("api: stop 198 canceled-trip rows (CANCELED, witness fix made fresh)", board_hits(cap_198), 0)
check("api: stop 198 canceled-trip rows (control)", board_hits(ctl_198), 1)

# ------------------------------ Panel E: the combined entity layout (MNR) ----

banner("PANEL E: the combined TripUpdate + VehiclePosition layout (claim d)")

SYNTH_NOW = 1782006692.0  # the committed MNR capture's own header timestamp
SYNTH_TRIP = "3114306C"
SYNTH_VEHICLE = "1797C"

real_combined = sum(
    1
    for e in pb.FeedMessage.FromString(MNR_RAW).entity
    if e.HasField("trip_update") and e.HasField("vehicle") and e.vehicle.HasField("position")
)
real_canceled_mnr = sum(
    1
    for e in pb.FeedMessage.FromString(MNR_RAW).entity
    if e.HasField("trip_update")
    and e.trip_update.trip.schedule_relationship in _DROP_TRIP_RELATIONSHIPS
)
print(f"committed railroad_mnr.pb: {real_combined} combined positioned entities,"
      f" {real_canceled_mnr} canceled TripUpdates")
print("The capture has no canceled combined entity, so the layout is built"
      " synthetically,")
print("shaped after a real combined entity from that same capture. A SCHEDULED")
print("control is built alongside it so the comparison is not an artifact of the")
print("synthetic feed.")
print()


def synthetic_mnr(schedule_relationship: int) -> bytes:
    """One Metro-North style COMBINED entity: trip_update and vehicle (with a
    position) on the SAME entity. Everything here is injected."""
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    feed.header.timestamp = int(SYNTH_NOW - 30)
    entity = feed.entity.add()
    entity.id = SYNTH_VEHICLE
    tu = entity.trip_update
    tu.trip.trip_id = SYNTH_TRIP
    tu.trip.route_id = "4"
    started = datetime.fromtimestamp(SYNTH_NOW - 600, NYC_TZ)
    tu.trip.start_date = started.strftime("%Y%m%d")
    tu.trip.start_time = started.strftime("%H:%M:%S")
    tu.trip.schedule_relationship = schedule_relationship
    for index, stop_id in enumerate(("157", "155", "154")):
        stu = tu.stop_time_update.add()
        stu.stop_id = stop_id
        stu.arrival.time = int(SYNTH_NOW + 300 * (index + 1))
        stu.departure.time = int(SYNTH_NOW + 300 * (index + 1))
    vehicle = entity.vehicle
    vehicle.trip.trip_id = SYNTH_VEHICLE  # MNR's vehicle carries the train number
    vehicle.position.latitude = 41.0475349
    vehicle.position.longitude = -73.54013
    vehicle.vehicle.id = SYNTH_VEHICLE
    vehicle.vehicle.label = SYNTH_VEHICLE
    vehicle.timestamp = int(SYNTH_NOW - 20)
    return feed.SerializeToString()


print(f"    {'trip.schedule_relationship':<28}{'GPS':>5}{'placed':>8}{'board rows':>12}")
synth_gps: dict[str, list[dict]] = {}
synth_rows: dict[str, int] = {}
for name in ("SCHEDULED", "CANCELED", "DELETED"):
    raw = synthetic_mnr(SR.Value(name))
    s_gps, _ = feeds._decode_railroad_vehicles(raw, "MNR", SYNTH_NOW)
    s_placed, s_arrivals = feeds._decode_railroad_feed(raw, "MNR", MNR_STOPS, SYNTH_NOW)
    s_rows = arrival_rows(s_arrivals)
    synth_gps[name] = s_gps
    synth_rows[name] = len(s_rows)
    print(f"    {name:<28}{len(s_gps):>5}{len(s_placed):>8}{len(s_rows):>12}")
    for stop_id, bucket, row in s_rows:
        print(f"        board row: stop {stop_id} {MNR_STOPS[stop_id]['name']},"
              f" bucket {bucket}, train {row['train_num']}, arrival {row['arrival']:.0f}")
print()
print("BEFORE THE FIX all three rows read 1 in the GPS column and the record was")
print("identical across them. The combined layout is the arm the trip_id join cannot")
print("reach, because MNR's vehicle.trip.trip_id is the TRAIN NUMBER rather than the")
print("trip_update's internal id, so it is read off the entity itself.")
print(f"the emitted GPS record when SCHEDULED: {json.dumps(synth_gps['SCHEDULED'][0], sort_keys=True)}")

check("synthetic MNR: GPS emitted when SCHEDULED", len(synth_gps["SCHEDULED"]), 1)
check("synthetic MNR: GPS emitted when CANCELED (was 1)", len(synth_gps["CANCELED"]), 0)
check("synthetic MNR: GPS emitted when DELETED (was 1)", len(synth_gps["DELETED"]), 0)
check("synthetic MNR: board rows when SCHEDULED",
      synth_rows["SCHEDULED"], EXPECT["mnr_synth_arrival_rows_scheduled"])
check("synthetic MNR: board rows when CANCELED", synth_rows["CANCELED"], 0)
check("synthetic MNR: board rows when DELETED", synth_rows["DELETED"], 0)

# ---------------------------------- Panel F: DELETED versus CANCELED ---------

banner("PANEL F: how DELETED is handled on each path (claim e)")

deleted_value = SR.Value("DELETED")
pin_line = next(
    line.strip()
    for line in (ROOT / "backend" / "requirements.txt").read_text().splitlines()
    if line.startswith("gtfs-realtime-bindings")
)
lock_line = next(
    line.strip()
    for line in (ROOT / "backend" / "requirements-lock.txt").read_text().splitlines()
    if line.startswith("gtfs-realtime-bindings")
)
gps_source = railroad_mod._decode_railroad_vehicles.__doc__ or ""
# THE SLICE IS THE WHOLE GPS PATH, not just the emitting loop, and it widened when N2
# moved the acceptance rule into shared helpers. The functions between
# _vehicle_is_canceled and _infer_railroad_direction are exactly what the GPS pass runs
# (_vehicle_is_canceled, _canceled_trip_ids, _accepted_as_gps, _decode_railroad_vehicles);
# the placement pass begins after that at _decode_railroad_feed, so widening this slice
# cannot make the check pass on the board's filter instead of the map's. Reading only
# _decode_railroad_vehicles reported False after N2 while the behaviour below was
# unchanged, which is a probe measuring where code lives rather than what it does.
gps_reads_sr = "schedule_relationship" in (
    (ROOT / "backend" / "feeds" / "railroad.py")
    .read_text()
    .split("def _vehicle_is_canceled")[1]
    .split("def _infer_railroad_direction")[0]
)

print(f"requirements pin                 {pin_line}")
print(f"lock                             {lock_line}")
print(f"TripDescriptor DELETED resolves  {deleted_value}")
print(f"_DROP_TRIP_RELATIONSHIPS         {sorted(_DROP_TRIP_RELATIONSHIPS)}"
      f"  (CANCELED={SR.Value('CANCELED')}, DELETED={deleted_value})")
print("placement/arrivals filter drops both, and so does the GPS pass now")
print(f"the GPS path mentions schedule_relationship anywhere: {gps_reads_sr}")
print()
print("BEFORE THE FIX that last line read False: the pin bought a working DELETED")
print("filter for the board only, and on the GPS path DELETED was treated exactly like")
print("CANCELED and exactly like SCHEDULED. Both paths now read the same drop set, so")
print("the enum the pin activated governs the map as well (Panels C and E measure it).")

check("DELETED enum value", deleted_value, EXPECT["deleted_enum"])
check("DELETED is in the drop set", deleted_value in _DROP_TRIP_RELATIONSHIPS, True)
check("CANCELED is in the drop set", SR.Value("CANCELED") in _DROP_TRIP_RELATIONSHIPS, True)
check("GPS decoder now reads schedule_relationship (was False)", gps_reads_sr, True)

# ------------------------------------- Panel G: is the marker marked at all --

banner("PANEL G: does the emitted GPS record carry ANY cancellation marking")

model_fields = sorted(models.RailroadTrain.model_fields)
served_records = [t for t in cap_feed["data"] if t["trip_id"] == TRIP_ID]
control_served = [t for t in ctl_feed["data"] if t["trip_id"] == TRIP_ID][0]
suspicious = [
    field
    for field in model_fields
    if any(word in field for word in ("cancel", "delete", "status", "state", "relationship", "service"))
]
print(f"models.RailroadTrain fields ({len(model_fields)}): {model_fields}")
print(f"records served for the canceled trip: {len(served_records)}")
print(f"fields that could carry a cancellation marking: {suspicious or 'none'}")
print(f"the CONTROL run's record (same trip, TripUpdate flipped to SCHEDULED): "
      f"{ {k: v for k, v in control_served.items() if v is not None} }")
print()
print("THE QUESTION THIS PANEL ASKED IS NOW MOOT, AND THAT IS THE ANSWER. There is no")
print("marking to look for because there is no record: the model still has no field")
print("that could carry a cancellation, so 'emit it and mark it' was never available")
print("without a schema change, and not emitting it is what the boards already do.")
print("The control record above is what a RUNNING train of the same trip serves.")

check("no cancellation-bearing field on the model", suspicious, [])
check("canceled trip serves no record at all (was 1, unmarked)", len(served_records), 0)
check("the running control still serves the model's fields", sorted(control_served), model_fields)

# ------------------------------------------------------------- disposition ---

banner("MEASURED SUMMARY")
print(f"""
capture                     backend/tests/fixtures/railroad_lirr.pb, header {int(HEADER_NOW)}
canceled trip                {TRIP_ID}  (TripUpdate entity {TU_ENTITY_ID},
                            schedule_relationship CANCELED, no vehicle on that entity)
separate GPS entity          {VEHICLE_ENTITY_ID}, position
                            ({veh_entity.vehicle.position.latitude}, {veh_entity.vehicle.position.longitude}),
                            label 508, vehicle.timestamp {veh_entity.vehicle.timestamp}
it is the ONLY one of the {len(canceled_ids)} canceled LIRR TripUpdates that also has a position

GPS pass    {len(gps_trains)} trains from {len(positioned_ids)} positioned vehicles: the canceled trip is
            dropped before emission (it used to be emitted FIRST, route 5, train 508),
            and F01's age gate moves {gated_off} of the other 68 off this surface; the canceled
            vehicle's own fix is {witness_age} s old, so the gate would drop it too.
            Identical to the {len(GOLDEN['trains'])}-record golden railroad_lirr_expected.json
board pass  {len(placed)} placed trains and {len(rows)} arrival rows over {len(arrivals)} stations,
            zero of them the canceled trip. The two passes now agree.

control at now={CONTROL_NOW:.0f} (inside the capture), the witness's fix made fresh so the
    age gate keeps it: flipping that entity's schedule_relationship changes the board from
    {control_own[captured_label]} to
    {control_own[scheduled_label]} rows for the trip
    ({control_rows[captured_label]} -> {control_rows[scheduled_label]} rows overall),
    and now moves the GPS output with it: trip in GPS is
    {in_gps_by_label[captured_label]} as captured, {in_gps_by_label[scheduled_label]} at SCHEDULED,
    {in_gps_by_label[deleted_label]} at DELETED, and {in_gps_by_label[split_label]} when only the
    VEHICLE says CANCELED, which is what pins the join as the signal

over HTTP   both runs with the witness's fix made fresh (as captured it is {witness_age} s old,
            and F01's age gate alone would drop it): with its TripUpdate CANCELED,
            /api/railroads served {len(cap_feed['data'])} markers, none of them the canceled train,
            against {len(ctl_feed['data'])} in the SCHEDULED control which does serve it;
            /api/railroad-arrivals/LIRR/83 (Hampton Bays) served
            {board_total(cap_83)} rows without train 508, and {board_total(ctl_83)} rows WITH it in the control;
            /api/railroad-arrivals/LIRR/198 (Speonk) the same, {board_total(cap_198)} versus {board_total(ctl_198)}

combined layout (synthetic MNR entity): GPS {len(synth_gps['SCHEDULED'])} record SCHEDULED,
    {len(synth_gps['CANCELED'])} CANCELED, {len(synth_gps['DELETED'])} DELETED; board {synth_rows['SCHEDULED']} rows SCHEDULED,
    {synth_rows['CANCELED']} CANCELED, {synth_rows['DELETED']} DELETED

DELETED     enum {deleted_value} under {lock_line}; in the drop set both passes read

marking     nothing to mark: {len(served_records)} records are served for the canceled trip, and the
            model still carries no status, cancellation or service-relationship field
""")

if failures:
    print("MEASUREMENT DISAGREES WITH THE AUDIT RECORD:")
    for line in failures:
        print(f"  - {line}")
    print()
    print("DISPOSITION: CHANGED, this script no longer matches the recorded finding.")
    sys.exit(1)

print("DISPOSITION: FIXED (claude/release1-small-fixes)")
print(
    "Canceled LIRR trip 6004XX_2026-06-20 USED TO BE served as an unmarked route 5 /"
    " train 508 GPS marker, the first of 69 golden records, present at /api/railroads"
    " while absent from both of its station boards. Cancellation is now resolved"
    " BEFORE emission, so it is one of 69 positioned vehicles and not one of the 68 the"
    " shared rule's base accepts: absent from the GPS pass, the golden, and"
    " /api/railroads, the last in a run whose witness fix is made fresh so that F01's age"
    " gate (contract 6.3) cannot be what drops it, while the SCHEDULED control, its fix"
    " made fresh the same way, still serves it. The combined MNR layout and DELETED"
    " move with it, and"
    " a vehicle whose own descriptor says CANCELED while its TripUpdate says SCHEDULED"
    " is still emitted, because the join is the signal and the vehicle's word is not."
)
