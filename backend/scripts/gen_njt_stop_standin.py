"""Generate the stop stand-ins Release 2, Step 2's witness decodes (docs/design/static-refresh.md
6.2): the committed NJ Transit capture, backend/tests/fixtures/njt_tu.pb, carried into the stop
numbering NJ Transit published on 2026-11-03, as arm D1 of the design's 2.6b carries it.

WHY A STAND-IN. On 2026-11-03 NJ Transit renumbered its stops and its trips in one publication,
and no realtime capture with per-call times exists in the new numbering (2.6b). So the stop
witness is tested on the committed capture with its stop ids moved: the same trains at the same
times, calling at the ids NJ Transit gave the same stations after the renumbering, decoded under
the committed njt_gtfs, the old numbering. That is the shape production served from 2026-11-03 to
2026-11-07: a held stop table that names other stations, or none, for the ids the trains call at.

TWO FILES, because two mutations need two shapes:
  - njt_tu_stops_renumbered.pb: every stop id moved AND every trip id replaced by one njt_gtfs
    lacks, since 2026-11-03 moved both (2.6a). Decoded under njt_gtfs, every train is unjoined,
    85 of the 90 running trips call at a stop id the held table lacks (215 of 1,231 calls, 20
    distinct ids), and the held table names another station as the last stop of 62 of them
    (2.6b, `diag_last_stop.py`): the case the withholding exists for (mutation 4).
  - njt_tu_stops_renumbered_trips_kept.pb: every stop id moved and every trip id KEPT, as
    `speed_witness.py`'s `translate` moves stop ids only. Its trains join njt_gtfs as the
    committed pair's do (86 of 90, the other 4 ADDED) with no mismatch, so only the stop witness
    can trigger (mutation 7).

THE MAP is backend/tests/fixtures/njt_stop_renumbering_2026-11-27.json: for each stop id of
njt_gtfs, the id NJ Transit's public rail_data.zip gave the same station, by the design's
station join, with the copy it was read from named by its sha256 and Last-Modified. That copy
was fetched for the design on 2026-11-28 and is not committed; this script makes no request
of any kind, and reads only committed files.

WHAT `translate` DOES, as `speed_witness.py`'s does: each call's stop id goes through the map,
and an id the map lacks becomes "UNMAPPED:<id>", which no table carries. In the capture every
stop id the map is asked for is in it (rt_translated_unmapped_calls 0, 2.6b). Trip ids are
replaced in feed order by "1", "2" and up, the one-to-four-digit ids of the new numbering,
none of which njt_gtfs's seven-digit ids can equal; an ADDED trip's empty id stays empty.

Run from the repository root:
    python backend/scripts/gen_njt_stop_standin.py           # write both files
    python backend/scripts/gen_njt_stop_standin.py --check   # exit 1 if either differs
backend/tests/test_njt_refresh_evidence.py runs the check, so the committed bytes are the
generator's.
"""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

from google.transit import gtfs_realtime_pb2

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
CAPTURE = FIXTURES / "njt_tu.pb"
HELD_TRIPS = FIXTURES / "njt_gtfs" / "trips.txt"
MAP = FIXTURES / "njt_stop_renumbering_2026-11-27.json"
TRIPS_REPLACED = FIXTURES / "njt_tu_stops_renumbered.pb"
TRIPS_KEPT = FIXTURES / "njt_tu_stops_renumbered_trips_kept.pb"


def load_map(path: Path = MAP) -> dict[str, str]:
    """old stop id -> new stop id, as the committed map records them."""
    return dict(json.loads(path.read_text(encoding="utf-8"))["id_map"])


def held_trip_ids(path: Path = HELD_TRIPS) -> set[str]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return {row["trip_id"] for row in csv.DictReader(fh)}


def translate(
    capture: bytes, id_map: dict[str, str], *, replace_trips: bool, held: set[str]
) -> bytes:
    """The capture with every stop id through `id_map`, and with every trip id replaced by one
    `held` lacks when `replace_trips`. Deterministic, so the committed bytes can be checked."""
    message = gtfs_realtime_pb2.FeedMessage()
    message.ParseFromString(capture)
    renumbered: dict[str, str] = {}
    for entity in message.entity:
        if not entity.HasField("trip_update"):
            continue
        trip = entity.trip_update.trip
        if replace_trips and trip.trip_id:
            if trip.trip_id not in renumbered:
                renumbered[trip.trip_id] = str(len(renumbered) + 1)
            new_id = renumbered[trip.trip_id]
            if new_id in held:
                raise SystemExit(f"replacement trip id {new_id!r} is one njt_gtfs carries")
            trip.trip_id = new_id
        for update in entity.trip_update.stop_time_update:
            if update.stop_id:
                update.stop_id = id_map.get(update.stop_id, f"UNMAPPED:{update.stop_id}")
    return message.SerializeToString(deterministic=True)


def build() -> dict[Path, bytes]:
    """Both stand-ins, by path, from the committed capture, map and trips."""
    capture = CAPTURE.read_bytes()
    id_map = load_map()
    held = held_trip_ids()
    return {
        TRIPS_REPLACED: translate(capture, id_map, replace_trips=True, held=held),
        TRIPS_KEPT: translate(capture, id_map, replace_trips=False, held=held),
    }


def main(argv: list[str]) -> int:
    built = build()
    if argv[1:] == ["--check"]:
        stale = [path.name for path, raw in built.items() if path.read_bytes() != raw]
        if stale:
            sys.stdout.write(f"differs from the generator: {', '.join(stale)}\n")
            return 1
        sys.stdout.write("both stand-ins are the generator's bytes\n")
        return 0
    if argv[1:]:
        sys.stdout.write(__doc__ or "")
        return 2
    out = io.StringIO()
    for path, raw in built.items():
        path.write_bytes(raw)
        out.write(f"wrote {path.name}, {len(raw)} bytes\n")
    sys.stdout.write(out.getvalue())
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
