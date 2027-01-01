"""Write glide_lines.json: the lines NJ Transit's and PATH's trains glide along, and every pair of
stops a trip calls at one after the other, out of the two committed GTFS fixtures that carry both.

The lines are made by the APP'S OWN builders (njt_static.build_njt_route_shapes and
path_static.build_path_route_shapes), so frontend/helpers.test.js asks the slice rule about the
polylines the page is served and not about a second idea of them. Each pair is once a line and once
a direction. Nothing is downloaded. Run from the repository root, when either fixture or either
builder changes:

    backend/.venv/bin/python tests/e2e/fixtures/gen_glide_lines.py

The file carries its sources' sha256 and its own (taken with its own left empty), and
helpers.test.js refuses it when a source has moved or the file was edited by hand. It cannot see a
builder move: that is this docstring's to say.
"""

import csv
import hashlib
import io
import json
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

import njt_static  # noqa: E402
import path_static  # noqa: E402

FIXTURES = ROOT / "backend" / "tests" / "fixtures"
MEMBERS = ("routes.txt", "shapes.txt", "stop_times.txt", "stops.txt", "trips.txt")


def archive(name: str) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for member in sorted((FIXTURES / name).glob("*.txt")):
            zf.write(member, member.name)
    return zipfile.ZipFile(buf)


def glide(zf: zipfile.ZipFile, trips: dict, lines: dict, stops: dict, station) -> dict:
    """`station` maps a stop_times id to the one the train's row carries (PATH's platforms to
    their parents)."""
    calls = defaultdict(list)
    with zf.open("stop_times.txt") as raw:
        for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
            calls[row["trip_id"]].append((int(row["stop_sequence"]), station(row["stop_id"])))
    pairs = set()
    for trip_id, seq in calls.items():
        trip = trips[trip_id]
        ids = [stop for _, stop in sorted(seq)]
        pairs |= {(trip["route_id"], trip["direction_id"], a, b) for a, b in zip(ids, ids[1:])}
    called = {stop for pair in pairs for stop in pair[2:]}
    return {
        "lines": lines,
        "stops": {s: [stops[s]["name"], stops[s]["lat"], stops[s]["lon"]] for s in sorted(called)},
        "pairs": sorted(pairs),
    }


def main() -> None:
    njt_zip, path_zip = archive("njt_gtfs"), archive("path_gtfs")
    njt = njt_static._parse_open(njt_zip)
    path = path_static._parse_open(path_zip)
    with path_zip.open("stops.txt") as raw:
        parents, child_to_parent = path_static._parse_stops(raw)
    njt_lines = njt_static.build_njt_route_shapes(njt["trips"], njt["shapes"], njt["routes"])
    path_lines = path_static.build_path_route_shapes(path["trips"], path["shapes"], path["routes"])
    sources = [FIXTURES / name / member for name in ("njt_gtfs", "path_gtfs") for member in MEMBERS]
    out = {
        "made_by": "tests/e2e/fixtures/gen_glide_lines.py",
        "sources": {
            str(source.relative_to(ROOT)): hashlib.sha256(source.read_bytes()).hexdigest()
            for source in sources
        },
        "sha256": "",
        "njt": glide(
            njt_zip,
            njt["trips"],
            {r["route"]: r["polylines"] for r in njt_lines},
            njt["stops"],
            lambda stop: stop,
        ),
        "path": glide(
            path_zip,
            path["trips"],
            {r["id"]: r["shape"] for r in path_lines},
            parents,
            lambda stop: child_to_parent.get(stop, stop),
        ),
    }
    text = json.dumps(out, separators=(",", ":"), ensure_ascii=False) + "\n"
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
    dest = Path(__file__).with_name("glide_lines.json")
    dest.write_text(text.replace('"sha256":""', f'"sha256":"{digest}"', 1), encoding="utf-8")


if __name__ == "__main__":
    main()
