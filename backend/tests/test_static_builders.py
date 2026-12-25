"""The five pure builders of Release 2, Step 4a (the design's 3.1; "Open at the build",
items 44 to 46): one generation per archive, made from the bytes of one read.

Every archive here is stored uncompressed under a fixed date, so its bytes are the same on
every machine, and every digest below is a literal computed OUTSIDE the code under test:
sha256 by sha256sum, size by stat, and content by hashing the recipe archive_content_digest
documents over the names, CRCs and sizes `unzip -v` prints.
"""

from __future__ import annotations

import asyncio
import io
import os
import socket
import struct
import subprocess
import sys
import threading
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass, fields
from pathlib import Path

import pytest

import ferry_static
import path_static
import railroad_static
import static_data
import static_shared

pytestmark = pytest.mark.anyio

BACKEND = Path(__file__).resolve().parent.parent


@pytest.fixture
def anyio_backend():
    return "asyncio"


# ---------------------------------------------------------------------------
# The archives: two publications of each, which name every station differently
# ---------------------------------------------------------------------------


def _table(header: str, *rows: str) -> str:
    return "\n".join((header, *rows)) + "\n"


def _zip(tables: Mapping[str, str | bytes]) -> bytes:
    """An archive whose bytes depend on nothing but `tables`."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        for name, text in tables.items():
            zf.writestr(zipfile.ZipInfo(f"{name}.txt", date_time=(2026, 12, 22, 0, 0, 0)), text)
    return buf.getvalue()


STOPS = "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station,wheelchair_boarding"
ROUTES = "route_id,route_short_name,route_long_name,route_color,route_text_color"
TRIPS = "route_id,service_id,trip_id,trip_headsign,direction_id,shape_id"
STOP_TIMES = "trip_id,stop_id,stop_sequence"
SHAPES = "shape_id,shape_pt_sequence,shape_pt_lat,shape_pt_lon"
TRANSFERS = "from_stop_id,to_stop_id,transfer_type"
CALENDAR = "service_id,monday,tuesday,wednesday,thursday,friday,saturday,sunday,start_date,end_date"
CALENDAR_DATES = "service_id,date,exception_type"


def subway(edition: str) -> dict[str, str]:
    return {
        "stops": _table(
            STOPS,
            f"101,Van Cortlandt {edition},40.88,-73.89,1,,",
            f"101N,Van Cortlandt {edition},40.88,-73.89,,101,",
            f"103,238 St {edition},40.87,-73.9,1,,",
            f"103N,238 St {edition},40.87,-73.9,,103,",
        ),
        "trips": _table(TRIPS, "1,wk,s1,,0,1..N03R"),
        "stop_times": _table(STOP_TIMES, "s1,103N,1", "s1,101N,2"),
        "shapes": _table(SHAPES, "1..N03R,1,40.87,-73.9", "1..N03R,2,40.88,-73.89"),
        "transfers": _table(TRANSFERS, "101,103,2"),
        "feed_info": _table("feed_version", f"subway-{edition}"),
        "calendar": _table(CALENDAR, "wk,1,1,1,1,1,0,0,20261101,20270131"),
    }


def railroad(edition: str) -> dict[str, str]:
    return {
        "stops": _table(
            STOPS, f"8,Hicksville {edition},40.7,-73.5,,,1", f"12,Jamaica {edition},40.6,-73.8,,,2"
        ),
        "routes": _table(ROUTES, "5,,Montauk Branch,00B2A9,121212"),
        "trips": _table(TRIPS, "5,wk,t1,Penn,1,L1"),
        "stop_times": _table(STOP_TIMES, "t1,8,1", "t1,12,2"),
        "shapes": _table(SHAPES, "L1,1,40.7,-73.5", "L1,2,40.6,-73.8"),
        "calendar_dates": _table(CALENDAR_DATES, "wk,20261224,1", "wk,20261201,1", "wk,20270301,2"),
    }


def path(edition: str) -> dict[str, str]:
    return {
        "stops": _table(
            STOPS,
            f"26733,Newark {edition},40.73,-74.16,1,,1",
            f"26729,Journal Sq {edition},40.72,-74.06,1,,",
            "781718,Newark Track 1,40.73,-74.16,,26733,",
            "781719,Journal Sq Track 2,40.72,-74.06,,26729,",
        ),
        "routes": _table(ROUTES, "862,,Newark - WTC,d93a30,ffffff"),
        "trips": _table(TRIPS, "862,wk,p1,WTC,1,P1"),
        "stop_times": _table(STOP_TIMES, "p1,781718,1", "p1,781719,2"),
        "shapes": _table(SHAPES, "P1,1,40.73,-74.16", "P1,2,40.72,-74.06"),
    }


def ferry(edition: str) -> dict[str, str]:
    return {
        "stops": _table(
            STOPS, f"18,Wall St {edition},40.703,-74.005,,,1", f"20,E 34 {edition},40.744,-73.97,,,"
        ),
        "routes": _table(ROUTES, "ER,ER,East River,00839C,FFFFFF"),
        "trips": _table(TRIPS, f"ER,wk,f1,E 34 {edition},0,F1"),
        "stop_times": _table(STOP_TIMES, "f1,18,1", "f1,20,2"),
        "shapes": _table(SHAPES, "F1,1,40.703,-74.005", "F1,2,40.744,-73.97"),
    }


def _build(archive: str, path: Path, **more):
    if archive.startswith("railroad_"):
        system = archive.removeprefix("railroad_")
        return railroad_static.build_railroad_generation(system, path, **more)
    return {
        "subway": static_data.build_subway_generation,
        "path": path_static.build_path_generation,
        "ferry": ferry_static.build_ferry_generation,
    }[archive](path, **more)


TABLES = {
    "subway": subway,
    "railroad_LIRR": railroad,
    "railroad_MNR": lambda edition: railroad(f"MNR {edition}"),
    "path": path,
    "ferry": ferry,
}
ARCHIVES = sorted(TABLES)


@dataclass(frozen=True)
class Known:
    """One archive's identity, measured outside the code under test."""

    sha256: str
    content: str
    size: int


# sha256sum, `unzip -v` through the documented recipe and sha256sum, and stat, over the
# files this module writes when it is run as a script (at the foot).
KNOWN = {
    ("subway", "one"): Known(
        "c3f36b24ba69de023bd1f89f22a2ef2d25028d28a9a51a1dce9dc45c2b3732ec",
        "bfb08709db9df5f393eedef2259ca89b808307f0219b1b16c0e8365cde1b8d7d",
        1371,
    ),
    ("subway", "two"): Known(
        "6b6d03477e4c37f3a6802159ea7c6d9aa4f5e99a94b7df9b7a76bc3c304b7105",
        "5da0f88a421e952a1601f8be61f184baa04e50b486623bc0d963d164bf4e9635",
        1371,
    ),
    ("railroad_LIRR", "one"): Known(
        "625c8dc01c7626e932e3940498067d129a60853c8fd1728a511762812ea182a1",
        "9129448a71a00627de5e691fb6b4de6bf87f77d0b169d91a1dd029349f4d2d34",
        1153,
    ),
    ("railroad_LIRR", "two"): Known(
        "6e0b020f52b3fac6224eb066c2f29032db2ef8c38d7cfa0d5b1ab5da5ea388c5",
        "194aefd1db40a4f8bd8cc596d17873cc1e4aca49e411c03db3d05d58f4c85ad2",
        1153,
    ),
    ("railroad_MNR", "one"): Known(
        "9c21f2ac052d8bec5c127bc0114f17965422c4679f4c1f476a38ae0fbcb799bf",
        "a769f6b9346a973375d848053b78eccdf3869159f6b896664a9c8b6844ea1e84",
        1161,
    ),
    ("railroad_MNR", "two"): Known(
        "785d5f56db2218a480cb3d7db24084ef687380608568225fa8ca5246971f30c9",
        "0c87f52049a27ef1033af70cf9270a2ce709a7eba6257279bafcf0a1de898ff3",
        1161,
    ),
    ("path", "one"): Known(
        "50023c8eea78139fc299be85cd1a5ffefbc9840f69f1fa312edd1c8b25553ec0",
        "7fe93d8c0a83bc01be02e9cfbce7ba5e920d8f56be70eaf9a18f126106fa932c",
        1083,
    ),
    ("path", "two"): Known(
        "3349653e4e24c70bce071ccffa004518257175329feefe074ce93cd1941ad71e",
        "7aade55dd3de1076c380a66c1510a2f3d9c3c73c0f35cc8c76c43d5730400835",
        1083,
    ),
    ("ferry", "one"): Known(
        "0103492cde49e3d69be364a2a858238e99c8392e608e7bab34d8225ef7466bc1",
        "696aa39bfcab31cfdc7cad2bdaaab79b88f4b5a61f1e235cf201d8087ab82c5c",
        981,
    ),
    ("ferry", "two"): Known(
        "6e1acbf6a9a0faec7aa14399685ba10f1ec06d13de60fc7961cd74493b3ebc29",
        "0c223d8c4c58d5af585243fdfd12880e1f2322cbb150b7781521686ecddd0cbc",
        981,
    ),
}

# Every table of edition "one", read off the rows above by hand.
_RAIL_ROUTES = [
    {
        "route": "5",
        "name": "Montauk Branch",
        "color": "00B2A9",
        "text_color": "121212",
        "polylines": [[[40.7, -73.5], [40.6, -73.8]]],
    }
]
ONE = {
    "subway": {
        "stops": {
            "101": {"name": "Van Cortlandt one", "lat": 40.88, "lon": -73.89},
            "101N": {"name": "Van Cortlandt one", "lat": 40.88, "lon": -73.89},
            "103": {"name": "238 St one", "lat": 40.87, "lon": -73.9},
            "103N": {"name": "238 St one", "lat": 40.87, "lon": -73.9},
        },
        "routes": [{"route": "1", "polylines": [[[40.87, -73.9], [40.88, -73.89]]]}],
        "stations": {
            "101": {"name": "Van Cortlandt one", "lat": 40.88, "lon": -73.89},
            "103": {"name": "238 St one", "lat": 40.87, "lon": -73.9},
        },
        "station_routes": {"101": ["1"], "103": ["1"]},
        "station_complexes": {"101": "101", "103": "101"},
    },
    "railroad_LIRR": {
        "stops": {
            "8": {"name": "Hicksville one", "lat": 40.7, "lon": -73.5},
            "12": {"name": "Jamaica one", "lat": 40.6, "lon": -73.8},
        },
        "routes": _RAIL_ROUTES,
        "station_routes": {"8": ["5"], "12": ["5"]},
    },
    "railroad_MNR": {
        "stops": {
            "8": {"name": "Hicksville MNR one", "lat": 40.7, "lon": -73.5},
            "12": {"name": "Jamaica MNR one", "lat": 40.6, "lon": -73.8},
        },
        "routes": _RAIL_ROUTES,
        "station_routes": {"8": ["5"], "12": ["5"]},
    },
    "path": {
        "stops": {
            "26733": {"id": "26733", "name": "Newark one", "lat": 40.73, "lon": -74.16},
            "26729": {"id": "26729", "name": "Journal Sq one", "lat": 40.72, "lon": -74.06},
        },
        "routes": [
            {
                "id": "862",
                "name": "Newark - WTC",
                "color": "d93a30",
                "text_color": "ffffff",
                "shape": [[[40.73, -74.16], [40.72, -74.06]]],
            }
        ],
        "station_order": {("862", "1"): ["26733", "26729"]},
        "station_routes": {"26733": ["862"], "26729": ["862"]},
    },
    "ferry": {
        "stops": {
            "18": {
                "id": "18",
                "name": "Wall St one",
                "lat": 40.703,
                "lon": -74.005,
                "wheelchair": True,
            },
            "20": {
                "id": "20",
                "name": "E 34 one",
                "lat": 40.744,
                "lon": -73.97,
                "wheelchair": False,
            },
        },
        "routes": [
            {
                "id": "ER",
                "name": "East River",
                "color": "00839C",
                "text_color": "FFFFFF",
                "shape": [[[40.703, -74.005], [40.744, -73.97]]],
            }
        ],
        "station_routes": {"18": ["ER"], "20": ["ER"]},
        "trips": {
            "f1": {"route_id": "ER", "direction_id": "0", "headsign": "E 34 one", "shape_id": "F1"}
        },
        "route_records": {
            "ER": {
                "short_name": "ER",
                "long_name": "East River",
                "color": "00839C",
                "text_color": "FFFFFF",
            }
        },
    },
}
# What each archive says of its own version and days.
FACTS = {
    # 2026-11-01, where the pattern's range starts, is a Sunday, and it runs on weekdays.
    "subway": ("subway-one", "20261102", "20270131"),
    "railroad_LIRR": (None, "20261201", "20261224"),
    "railroad_MNR": (None, "20261201", "20261224"),
    "path": (None, None, None),
    "ferry": (None, None, None),
}
CACHES = {
    "subway": lambda: static_data.SUBWAY_GTFS_ZIP,
    "railroad_LIRR": lambda: railroad_static.RAILROAD_STATIC_ZIPS["LIRR"],
    "railroad_MNR": lambda: railroad_static.RAILROAD_STATIC_ZIPS["MNR"],
    "path": lambda: path_static.PATH_STATIC_ZIP,
    "ferry": lambda: ferry_static.FERRY_STATIC_ZIP,
}


def _tables(generation) -> dict:
    return {
        field.name: getattr(generation, field.name)
        for field in fields(generation)
        if field.name != "identity"
    }


def _write(path: Path, archive: str, edition: str = "one", **replaced: str | None) -> Path:
    """The archive at `path`, with any member replaced, or dropped by None."""
    tables = {**TABLES[archive](edition), **replaced}
    path.write_bytes(_zip({name: text for name, text in tables.items() if text is not None}))
    return path


@pytest.fixture
def no_socket(monkeypatch):
    """Fail on any connection or name resolution."""

    def refuse(*args, **kwargs):
        raise AssertionError(f"a builder reached for the network: {args!r}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


@pytest.mark.parametrize("archive", ARCHIVES)
def test_a_builder_makes_the_generation_of_the_file_it_is_given(archive, tmp_path, no_socket):
    """The tables, the digests and the facts are the given file's, and no other's: the path
    is not the module's cache, which must not come to exist either."""
    path = _write(tmp_path / "anywhere.zip", archive)
    assert path != CACHES[archive]()
    generation = _build(archive, path, clock=lambda: 1234.5)

    assert _tables(generation) == ONE[archive]
    identity = generation.identity
    known = KNOWN[archive, "one"]
    assert (identity.sha256, identity.content, identity.size) == (
        known.sha256,
        known.content,
        known.size,
    )
    assert identity.archive == archive
    assert (
        identity.feed_version,
        identity.service_from,
        identity.service_through,
    ) == FACTS[archive]
    # The build reads a file: which response its bytes came in is the loader's to say
    # (static_shared.arrived).
    assert (identity.etag, identity.last_modified) == (None, None)
    assert identity.degraded_members == {}
    assert identity.trailing_bytes == 0
    assert identity.built_at == 1234.5
    assert identity.promoted_at is None  # the assignment's to stamp


def test_the_builders_need_no_app_and_no_network(tmp_path):
    """In a process of its own that imports neither main nor FastAPI, under an audit hook
    that refuses every socket, all five build. A builder that wrote app.state would have to
    import the app to find it."""
    for archive in ARCHIVES:
        _write(tmp_path / f"{archive}.zip", archive)
    script = f"""
import sys
from pathlib import Path

def refuse(event, args):
    if event.startswith("socket."):
        raise RuntimeError(event)
sys.addaudithook(refuse)
import ferry_static, path_static, railroad_static, static_data
from functools import partial
builders = {{
    "ferry": ferry_static.build_ferry_generation,
    "path": path_static.build_path_generation,
    "railroad_LIRR": partial(railroad_static.build_railroad_generation, "LIRR"),
    "railroad_MNR": partial(railroad_static.build_railroad_generation, "MNR"),
    "subway": static_data.build_subway_generation,
}}
for archive in {ARCHIVES!r}:
    generation = builders[archive](Path({str(tmp_path)!r}) / f"{{archive}}.zip")
    print(archive, generation.identity.sha256)
assert not {{"main", "fastapi", "warmups", "pollers"}} & set(sys.modules)
"""
    done = subprocess.run(
        [sys.executable, "-c", script],
        cwd=BACKEND,
        env={**os.environ, "DATA_DIR": str(tmp_path / "data")},
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.split() == [
        word for archive in ARCHIVES for word in (archive, KNOWN[archive, "one"].sha256)
    ]


@pytest.mark.parametrize("archive", ARCHIVES)
def test_the_identity_and_the_tables_come_from_one_read(archive, tmp_path, monkeypatch):
    """The file is replaced the moment it is first opened, as a rename over the cache does:
    the open handle still reads the old publication, and any second read would find the new
    one. Every table and the identity are edition one's, and the file was opened once."""
    path = _write(tmp_path / "cache.zip", archive)
    newer = _write(tmp_path / "newer.zip", archive, "two")
    real_open = io.open
    opened = []

    def opening(file, *args, **kwargs):
        handle = real_open(file, *args, **kwargs)
        if isinstance(file, (str, os.PathLike)) and Path(file) == path:
            opened.append(file)
            if len(opened) == 1:
                newer.replace(path)
        return handle

    monkeypatch.setattr(io, "open", opening)
    generation = _build(archive, path)

    assert generation.identity.sha256 == KNOWN[archive, "one"].sha256
    assert generation.identity.content == KNOWN[archive, "one"].content
    assert _tables(generation) == ONE[archive]
    assert len(opened) == 1
    # And the premise: the path now holds the other publication.
    assert _build(archive, path).identity.sha256 == KNOWN[archive, "two"].sha256


@pytest.mark.parametrize(
    ("archive", "member"),
    [("subway", "shapes"), ("railroad_LIRR", "stop_times"), ("railroad_MNR", "stop_times")],
)
def test_the_degraded_members_are_of_the_same_file_as_the_tables(
    archive, member, tmp_path, monkeypatch
):
    """The decorative gate is asked after the tables are built, and by then the path may name
    another publication. It reads the file the build opened, so a build of the one without the
    layer says so though the newer one has it."""
    path = _write(tmp_path / "cache.zip", archive, **{member: None})
    newer = _write(tmp_path / "newer.zip", archive, "two")
    real_open = io.open

    def opening(file, *args, **kwargs):
        handle = real_open(file, *args, **kwargs)
        if isinstance(file, (str, os.PathLike)) and Path(file) == path and newer.exists():
            newer.replace(path)
        return handle

    monkeypatch.setattr(io, "open", opening)
    assert list(_build(archive, path).identity.degraded_members) == [f"{member}.txt"]
    assert not newer.exists()
    assert _build(archive, path).identity.degraded_members == {}


# ---------------------------------------------------------------------------
# What a builder keeps of the loaders' rules
# ---------------------------------------------------------------------------


async def _recorded(archive: str, path: Path, tmp_path: Path, monkeypatch) -> dict[str, str]:
    """The degraded members the archive's record carries once a cold start has downloaded and
    promoted the file at `path` (static_shared.archive_status)."""
    gates = {
        "subway": (static_data.validate_subway_archive, static_data.validate_subway_geometry),
        "railroad": (
            railroad_static.validate_railroad_archive,
            railroad_static.validate_railroad_stop_times,
        ),
    }[archive.split("_")[0]]
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})

    async def publish(url, dest, deadline_s):
        dest.write_bytes(path.read_bytes())

    await static_shared.staged_fetch(
        "https://invalid.example/a.zip",
        tmp_path / "cache.zip",
        gates[0],
        key=archive,
        label=archive,
        download=publish,
        validate_when_replacing=gates[1],
        cache_serves=False,
    )
    return static_shared.archive_status()[archive]["degraded_members"]


@pytest.mark.parametrize(
    ("archive", "replaced", "reason"),
    [
        ("subway", {"shapes": None}, "missing required member(s): shapes.txt"),
        (
            "subway",
            {"shapes": _table(SHAPES)},
            "shapes.txt yielded no usable drawable route shapes "
            "(two points of one shape whose id names a route)",
        ),
        (
            "railroad_LIRR",
            {"stop_times": _table(STOP_TIMES)},
            "stop_times.txt yielded no usable stop times",
        ),
        ("railroad_MNR", {"stop_times": None}, "stop_times.txt is absent from the publication"),
    ],
)
async def test_a_degraded_member_is_named_as_the_download_names_it(
    archive, replaced, reason, tmp_path, monkeypatch
):
    """The decorative members keep their rule: the build goes on without the layer, and the
    identity names the member in the words the archive's record carries for the same bytes,
    which are the words the staged download wrote (static_shared.archive_status)."""
    path = _write(tmp_path / "degraded.zip", archive, **replaced)
    generation = _build(archive, path)
    member = f"{next(iter(replaced))}.txt"
    assert generation.identity.degraded_members == {member: reason}
    if archive == "subway":
        assert generation.routes == []
        assert generation.stops == ONE[archive]["stops"]
    else:
        assert generation.station_routes == {}
        assert generation.stops == ONE[archive]["stops"]
    assert await _recorded(archive, path, tmp_path, monkeypatch) == {member: reason}


async def test_lines_of_one_point_each_draw_nothing_and_are_named_so(tmp_path, monkeypatch):
    """The loader keeps a line of a single point, so `routes` is not empty and still there is
    nothing to draw: the member is degraded, as the download's gate has it."""
    path = _write(tmp_path / "points.zip", "subway", shapes=_table(SHAPES, "1..N03R,1,40.87,-73.9"))
    generation = _build("subway", path)
    assert [route["polylines"] for route in generation.routes] == [[[[40.87, -73.9]]]]
    named = {
        "shapes.txt": "shapes.txt yielded no usable drawable route shapes "
        "(two points of one shape whose id names a route)"
    }
    assert generation.identity.degraded_members == named
    assert await _recorded("subway", path, tmp_path, monkeypatch) == named


def _misplaced(raw: bytes, member: str, offset: int) -> bytes:
    """`raw` with its central directory placing `member` at `offset`, in a zip64 field."""
    name = member.encode()
    at = raw.rfind(name)  # the central directory's own copy of the name, the last in the file
    entry = at - 46
    assert raw[entry : entry + 4] == b"PK\x01\x02" and raw[entry + 30 : entry + 34] == bytes(4)
    field = struct.pack("<HHQ", 1, 8, offset)
    out = bytearray(raw)
    out[entry + 30 : entry + 32] = struct.pack("<H", len(field))
    out[entry + 42 : entry + 46] = b"\xff" * 4
    out[at + len(name) : at + len(name)] = field
    end = out.rfind(b"PK\x05\x06")
    size = int.from_bytes(out[end + 12 : end + 16], "little") + len(field)
    out[end + 12 : end + 16] = struct.pack("<I", size)
    return bytes(out)


@pytest.mark.parametrize(
    ("offset", "error"),
    [(2**63 + 5, "ValueError"), (2**62, None)],
    ids=["past what a seek takes", "past what a file system holds"],
)
@pytest.mark.parametrize(
    ("archive", "member"), [("subway", "shapes.txt"), ("railroad_LIRR", "stop_times.txt")]
)
async def test_a_fault_named_by_its_type_is_named_as_the_download_names_it(
    archive, member, offset, error, tmp_path, monkeypatch
):
    """A file and a BytesIO raise different types past a damaged header offset, and the gate's
    message carries the type. The second offset's is the file system's own to choose, so there
    only the two answers are compared."""
    path = tmp_path / "misplaced.zip"
    path.write_bytes(_misplaced(_zip(TABLES[archive]("one")), member, offset))
    held = _build(archive, path).identity.degraded_members
    assert list(held) == [member]
    if error is not None:
        assert held[member] == f"{member} is not readable ({error})"
    assert held == await _recorded(archive, path, tmp_path, monkeypatch)


def test_the_lenient_subway_loaders_empty_result_is_built_and_the_strict_ones_raise(tmp_path):
    """Lines and markers that cannot be read are none (a cold start promotes them so); the
    routes and complex indexes raise, and so does a table with no usable stop."""
    lines = _write(tmp_path / "lines.zip", "subway", shapes="shape_id\n\x00")
    assert static_data.build_subway_generation(lines).routes == []

    for member in ("trips", "stop_times", "transfers"):
        broken = _write(tmp_path / f"{member}.zip", "subway", **{member: None})
        with pytest.raises(KeyError):
            static_data.build_subway_generation(broken)

    stationless = _write(tmp_path / "stops.zip", "subway", stops=_table(STOPS))
    with pytest.raises(static_shared.StaticValidationError, match="no usable stops"):
        static_data.build_subway_generation(stationless)


@pytest.mark.parametrize("archive", ARCHIVES)
def test_a_builder_never_unlinks_the_file_it_cannot_read(archive, tmp_path):
    """What to do with an unreadable cache is the loader's to decide (the residual arm)."""
    path = tmp_path / "torn.zip"
    path.write_bytes(_zip(TABLES[archive]("one"))[:-40])
    with pytest.raises(zipfile.BadZipFile):
        _build(archive, path)
    assert path.exists()


@pytest.mark.parametrize("archive", ARCHIVES)
def test_a_missing_file_is_the_environments_fault_and_raises(archive, tmp_path):
    with pytest.raises(FileNotFoundError):
        _build(archive, tmp_path / "absent.zip")


DERIVATIONS = {
    "subway": (static_data, "derive_subway_station_complexes"),
    "railroad_LIRR": (railroad_static, "build_railroad_route_shapes"),
    "railroad_MNR": (railroad_static, "derive_railroad_stop_routes"),
    "path": (path_static, "build_path_station_order"),
    "ferry": (ferry_static, "build_ferry_route_shapes"),
}
# And every other one, each with a guard of its own to lose.
EVERY_DERIVATION = [
    *((archive, *named) for archive, named in DERIVATIONS.items()),
    ("subway", static_data, "derive_subway_station_routes"),
    ("railroad_LIRR", railroad_static, "derive_railroad_stop_routes"),
    ("railroad_MNR", railroad_static, "build_railroad_route_shapes"),
    ("path", path_static, "build_path_route_shapes"),
    ("path", path_static, "derive_path_station_routes"),
    ("ferry", ferry_static, "derive_ferry_stop_routes"),
]


@pytest.mark.parametrize(("archive", "module", "name"), EVERY_DERIVATION)
def test_a_derivation_that_raises_never_reads_as_an_unreadable_archive(
    archive, module, name, tmp_path, monkeypatch
):
    """A KeyError is one of the classes every loader takes for a file it cannot parse, and
    discards the cache for; the railroads' would then serve the other system and never retry
    this one. From a derivation it is raised as what it is."""

    def raises(*args, **kwargs):
        raise KeyError("a derivation's own fault")

    monkeypatch.setattr(module, name, raises)
    with pytest.raises(static_shared.GenerationBuildError, match="a derivation's own fault"):
        _build(archive, _write(tmp_path / "good.zip", archive))
    assert not issubclass(static_shared.GenerationBuildError, static_shared.UNREADABLE_AT_LOAD)

    def nonfinite(*args, **kwargs):
        raise ValueError("cannot convert float NaN to integer")

    # F09's shape, which no loader takes for a fault of the file, is named the same.
    monkeypatch.setattr(module, name, nonfinite)
    with pytest.raises(
        static_shared.GenerationBuildError, match=r"^[^:]+: ValueError: cannot convert float NaN"
    ):
        _build(archive, _write(tmp_path / "good.zip", archive))

    def exhausted(*args, **kwargs):
        raise StopIteration

    # And the one class contextlib treats apart, which would leave the build's thread unheard.
    monkeypatch.setattr(module, name, exhausted)
    with pytest.raises(static_shared.GenerationBuildError, match="StopIteration"):
        _build(archive, _write(tmp_path / "good.zip", archive))


# ---------------------------------------------------------------------------
# The facts, which are never a gate
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("replaced", "expected"),
    [
        # Neither calendar member, no feed_info: nothing named, the build goes on.
        ({"calendar": None, "feed_info": None}, (None, None, None)),
        # A blank version names none.
        ({"feed_info": _table("feed_version,feed_lang", ",en")}, (None, "20261102", "20270131")),
        # Both members: from the earliest day either names to the latest.
        (
            {"calendar_dates": _table(CALENDAR_DATES, "wk,20261031,1", "wk,20270202,1")},
            ("subway-one", "20261031", "20270202"),
        ),
        # The ordinary shape: a day added inside the pattern's range moves neither end.
        (
            {"calendar_dates": _table(CALENDAR_DATES, "hol,20261225,1")},
            ("subway-one", "20261102", "20270131"),
        ),
        # A service of one day, which is both ends of its range.
        (
            {"calendar": _table(CALENDAR, "wk,1,0,0,0,0,0,0,20261102,20261102")},
            ("subway-one", "20261102", "20261102"),
        ),
        # A pattern whose every day is taken out has no last day either, beside one that runs.
        (
            {
                "calendar": _table(
                    CALENDAR,
                    "wk,1,0,0,0,0,0,0,20261102,20261130",
                    "never,0,0,0,0,0,0,1,20271107,20271107",
                ),
                "calendar_dates": _table(CALENDAR_DATES, "never,20271107,2"),
            },
            ("subway-one", "20261102", "20261130"),
        ),
        # A row that names no service says nothing, in either member.
        (
            {
                "calendar": _table(
                    CALENDAR,
                    "wk,1,0,0,0,0,0,0,20261102,20261130",
                    ",1,1,1,1,1,1,1,20200101,20300101",
                ),
                "calendar_dates": _table(CALENDAR_DATES, ",20250101,1", " ,20310101,1"),
            },
            ("subway-one", None, None),
        ),
        (
            {
                "calendar": _table(
                    CALENDAR,
                    "wk,1,0,0,0,0,0,0,20261102,20261130",
                    ",1,1,1,1,1,1,1,20200101,20300101",
                ),
                "calendar_dates": _table(
                    CALENDAR_DATES, ",20250101,1", "wk,20261110,1", "wk,20261109,2"
                ),
            },
            ("subway-one", "20261102", "20261130"),
        ),
        # One bad date among the rows of a kind costs that row alone.
        (
            {
                "calendar_dates": _table(
                    CALENDAR_DATES,
                    "wk,20261102,2",
                    "wk,2026-12-25,2",
                    "wk,20270206,1",
                    "wk,2027-02-13,1",
                )
            },
            ("subway-one", "20261103", "20270206"),
        ),
        # A removed day (exception_type 2) names no day of service.
        (
            {"calendar_dates": _table(CALENDAR_DATES, "wk,20250101,2")},
            ("subway-one", "20261102", "20270131"),
        ),
        # A row that runs on no weekday bounds nothing, and neither does one without two real
        # dates, whose one good end would otherwise be the first day or the last.
        (
            {
                "calendar": _table(
                    CALENDAR,
                    "none,0,0,0,0,0,0,0,20200101,20300101",
                    "bad,1,1,1,1,1,1,1,20261399,tomorrow",
                    "late,1,1,1,1,1,1,1,,20280101",
                    "early,1,1,1,1,1,1,1,20200101,2028-01-01",
                    "wk,1,0,0,0,0,0,0,20261102,20261130",
                )
            },
            ("subway-one", "20261102", "20261130"),
        ),
        # THE FIRST DAY SERVICE RUNS, not the start of the range: 2026-11-01 is a Sunday and
        # the pattern is Mondays, whose first is a holiday taken out for this service (and one
        # taken out for another service is not).
        (
            {
                "calendar": _table(CALENDAR, "wk,1,0,0,0,0,0,0,20261101,20270131"),
                "calendar_dates": _table(CALENDAR_DATES, "wk,20261102,2", "sat,20261109,2"),
            },
            ("subway-one", "20261109", "20270131"),
        ),
        # A pattern whose every day is taken out, or whose range is backwards, runs on none.
        (
            {
                "calendar": _table(
                    CALENDAR,
                    "wk,1,0,0,0,0,0,0,20261102,20261108",
                    "back,1,1,1,1,1,1,1,20270131,20261101",
                ),
                "calendar_dates": _table(CALENDAR_DATES, "wk,20261102,2"),
            },
            ("subway-one", None, None),
        ),
        # A year below 1000 is written as the feed writes it, and a range to the calendar's
        # last day is not walked past it.
        (
            {"calendar": _table(CALENDAR, "wk,1,1,1,1,1,1,1,00010101,99991231")},
            ("subway-one", "00010101", "99991231"),
        ),
        # A member that is there and cannot be read leaves NO span, not half of one: bytes
        # that decode to nothing, a column renamed or spaced, and not one row with its dates.
        (
            {"calendar_dates": CALENDAR_DATES + "\nwk,20261224,1\n\udcff"},
            ("subway-one", None, None),
        ),
        (
            {"calendar": CALENDAR + "\nwk,1,1,1,1,1,0,0,20261101,20270131\n\udcff"},
            ("subway-one", None, None),
        ),
        *(
            (
                {
                    "calendar": calendar,
                    "calendar_dates": _table(CALENDAR_DATES, "wk,20261224,1"),
                },
                ("subway-one", None, None),
            )
            for calendar in (
                _table(CALENDAR.replace("end_date", "until"), "wk,1,1,1,1,1,0,0,20261101,20270131"),
                _table(CALENDAR.replace(",", ", "), "wk,1,1,1,1,1,0,0,20261101,20270131"),
                _table(CALENDAR, "wk,1,1,1,1,1,0,0,20261101,2027-01-31"),
                _table(CALENDAR, "wk,1,1,1,1,1,0,0,,20270131"),
                "",
            )
        ),
        (
            {"calendar_dates": _table("service_id,day,exception_type", "wk,20261224,1")},
            ("subway-one", None, None),
        ),
        *(
            ({"calendar_dates": _table(CALENDAR_DATES, row)}, ("subway-one", None, None))
            # The second takes out the first Monday, which the span would then name.
            for row in ("wk,2026-12-24,1", "wk,2026-11-02,2")
        ),
        # Nor does one kind's readable row stand in for the other's: the added days run past
        # the pattern, and the day taken out is its first.
        *(
            ({"calendar_dates": _table(CALENDAR_DATES, *rows)}, ("subway-one", None, None))
            for rows in (
                ("wk,2027-02-06,1", "wk,2027-02-13,1", "wk,20261225,2"),
                ("wk,2026-11-02,2", "wk,20261225,1"),
            )
        ),
        ({"feed_info": "feed_version\n\udcff"}, (None, "20261102", "20270131")),
    ],
)
def test_the_facts_are_read_leniently_and_never_stop_a_build(replaced, expected, tmp_path):
    tables = {**TABLES["subway"]("one"), **replaced}
    raw = _zip(
        {
            name: text.encode("utf-8", "surrogateescape")
            for name, text in tables.items()
            if text is not None
        }
    )
    path = tmp_path / "facts.zip"
    path.write_bytes(raw)
    generation = static_data.build_subway_generation(path)
    identity = generation.identity
    assert (identity.feed_version, identity.service_from, identity.service_through) == expected
    assert _tables(generation) == ONE["subway"]


def test_a_fact_that_cannot_be_read_is_logged_and_one_not_there_is_not(tmp_path, caplog):
    """Both are null on /api/status, so the log is what tells them apart."""

    def warned() -> list[str]:
        return [record.getMessage() for record in caplog.records if record.levelname == "WARNING"]

    for n, feed_info in enumerate((None, _table("feed_lang", "en"))):
        names = {"feed_info": feed_info, "calendar": None}
        _build("subway", _write(tmp_path / f"without_{n}.zip", "subway", **names))
    assert warned() == []
    names = {
        "feed_info": "feed_version\n" + "x" * 131073,
        "calendar": _table(CALENDAR.replace("end_date", "until"), "wk,1,1,1,1,1,0,0,20261101,x"),
    }
    _build("subway", _write(tmp_path / "unread.zip", "subway", **names))
    assert warned() == [
        "subway static GTFS: its version cannot be read "
        "(Error: field larger than field limit (131072)); published as null",
        "subway static GTFS: its service span cannot be read "
        "(ValueError: a calendar member has no column end_date); published as null",
    ]


# ---------------------------------------------------------------------------
# The loaders, handed a builder
# ---------------------------------------------------------------------------


@pytest.fixture
def caches(tmp_path, monkeypatch):
    """The four modules' caches in tmp_path, each holding edition one, and no download."""
    monkeypatch.setattr(static_data, "SUBWAY_GTFS_ZIP", tmp_path / "subway.zip")
    monkeypatch.setattr(
        railroad_static,
        "RAILROAD_STATIC_ZIPS",
        {system: tmp_path / f"railroad_{system}.zip" for system in ("LIRR", "MNR")},
    )
    monkeypatch.setattr(path_static, "PATH_STATIC_ZIP", tmp_path / "path.zip")
    monkeypatch.setattr(ferry_static, "FERRY_STATIC_ZIP", tmp_path / "ferry.zip")
    monkeypatch.setattr(static_shared, "_ARCHIVE_STATUS", {})

    async def offline(url, dest, deadline_s):
        raise ConnectionError(f"no download in this test: {url}")

    monkeypatch.setattr(static_shared, "_stream_to_file", offline)
    for archive in ARCHIVES:
        _write(CACHES[archive](), archive)


async def _load(archive: str, build=None):
    """The warmup's call for `archive`, with `build` standing in for its builder."""
    if archive == "subway":
        await static_data.load_subway_stops()
        return await static_data.load_subway_generation()
    if archive == "path":
        return await path_static.load_path_static(build or path_static.build_path_generation)
    if archive == "ferry":
        return await ferry_static.load_ferry_static(build or ferry_static.build_ferry_generation)
    loaded = await railroad_static.load_railroad_static(
        build or railroad_static.build_railroad_generation
    )
    return loaded[archive.removeprefix("railroad_")]


@pytest.mark.parametrize("archive", ARCHIVES)
async def test_a_loader_builds_the_cached_archive_off_the_serving_loop(archive, caches):
    seen = []
    real = static_shared.build_generation

    def building(*args, **kwargs):
        seen.append(threading.current_thread() is threading.main_thread())
        return real(*args, **kwargs)

    modules = {"subway": static_data, "path": path_static, "ferry": ferry_static}
    module = modules.get(archive, railroad_static)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(module, "build_generation", building)
        generation = await _load(archive)
    assert _tables(generation) == ONE[archive]
    assert generation.identity.sha256 == KNOWN[archive, "one"].sha256
    assert seen and not any(seen)


@pytest.mark.parametrize("archive", [a for a in ARCHIVES if a != "subway"])
async def test_an_archive_that_tears_after_its_gate_is_discarded_and_yields_none(archive, caches):
    """The residual arm, unchanged by the builder: bytes that passed the gate and fail the
    parse are discarded, and the system has no generation. One railroad's leaves the
    other's whole."""

    def torn(*args):
        path = args[-1]
        if path == CACHES[archive]():
            raise zipfile.BadZipFile("Bad CRC-32 for file 'stops.txt'")
        return railroad_static.build_railroad_generation(*args)

    assert await _load(archive, torn) is None
    assert not CACHES[archive]().exists()
    if archive.startswith("railroad_"):
        other = "railroad_MNR" if archive == "railroad_LIRR" else "railroad_LIRR"
        _write(CACHES[archive](), archive)
        assert _tables(await _load(other, torn)) == ONE[other]


async def test_a_torn_subway_archive_is_discarded_and_fails_the_attempt(caches, monkeypatch):
    def torn(archive):
        raise zipfile.BadZipFile("Bad CRC-32 for file 'stop_times.txt'")

    monkeypatch.setattr(static_data, "load_subway_station_routes", torn)
    with pytest.raises(zipfile.BadZipFile):
        await _load("subway")
    assert not static_data.SUBWAY_GTFS_ZIP.exists()


@pytest.mark.parametrize(
    ("archive", "module", "name"),
    # Not the subway's routes index: its publication gate derives that index too, so a fault
    # there is met at the cached check, one step before the build.
    [named for named in EVERY_DERIVATION if named[2] != "derive_subway_station_routes"],
)
async def test_a_derivation_that_raises_keeps_the_file_and_fails_the_whole_load(
    archive, module, name, caches, monkeypatch
):
    """For the railroads the load fails for BOTH systems, so the warmup's rungs retry it
    (item 49), where a None would serve one system without the other until the refresh
    worker's retry (item 64)."""

    def raises(*args, **kwargs):
        raise KeyError("a derivation's own fault")

    monkeypatch.setattr(module, name, raises)
    with pytest.raises(static_shared.GenerationBuildError):
        await _load(archive)
    assert CACHES[archive]().exists()


class Held:
    """Metro-North's build, held in its worker thread until `release`, beside an LIRR build
    that does `lirr` instead. Every build in progress is counted."""

    def __init__(self, lirr) -> None:
        self.lirr = lirr
        self.entered, self.release = threading.Event(), threading.Event()
        self.running = self.ended = 0

    def __call__(self, system: str, path: Path):
        if system == "LIRR":
            return self.lirr(system, path)
        self.running += 1
        try:
            self.entered.set()
            assert self.release.wait(30)
            return railroad_static.build_railroad_generation(system, path)
        finally:
            self.running -= 1
            self.ended += 1


def _raising(error: BaseException):
    def build(system: str, path: Path):
        raise error

    return build


@pytest.fixture
def load_ends(monkeypatch) -> dict[str, asyncio.Event]:
    """Each system's load, set as it ends, however it ends. A test of what the joint load does
    next waits on it, so a slow machine cannot reach the assertion before the fault."""
    ends = {system: asyncio.Event() for system in ("LIRR", "MNR")}
    real = railroad_static._load_one

    async def load_one(system, build=None):
        try:
            return await real(system, build)
        finally:
            ends[system].set()

    monkeypatch.setattr(railroad_static, "_load_one", load_one)
    return ends


async def _still_running(task: asyncio.Task) -> bool:
    """Whether `task` is unfinished once whatever was ready to run has run. Turns of the loop
    and not a delay: each step from a load's end to the joint load's is one of them."""
    for _ in range(50):
        await asyncio.sleep(0)
    return not task.done()


async def test_a_railroads_failed_build_is_raised_once_the_others_load_has_ended(
    caches, load_ends, caplog
):
    """The derivations ran after both loads until Step 4a. Raised while Metro-North's build
    still ran, the attempt would end and its retry build the same archive beside it."""
    held = Held(_raising(static_shared.GenerationBuildError("the LIRR's own")))
    load = asyncio.create_task(railroad_static.load_railroad_static(held))
    try:
        await asyncio.to_thread(held.entered.wait, 30)
        await asyncio.wait_for(load_ends["LIRR"].wait(), 30)
        assert await _still_running(load)
        held.release.set()
        with pytest.raises(static_shared.GenerationBuildError, match="the LIRR's own"):
            await asyncio.wait_for(load, 30)
    finally:
        held.release.set()
    assert (held.running, held.ended) == (0, 1)
    assert "failed too" not in caplog.text


async def test_a_derivations_fault_of_any_class_waits_for_the_others_load(
    caches, load_ends, monkeypatch
):
    """F09's ValueError, from the real builder's real derivation: it is a derivation's by its
    name and not by its class."""

    def nonfinite(*args, **kwargs):
        raise ValueError("cannot convert float NaN to integer")

    def lirr(system, path):
        with monkeypatch.context() as patched:
            patched.setattr(railroad_static, "derive_railroad_stop_routes", nonfinite)
            return railroad_static.build_railroad_generation(system, path)

    held = Held(lirr)
    load = asyncio.create_task(railroad_static.load_railroad_static(held))
    try:
        await asyncio.to_thread(held.entered.wait, 30)
        await asyncio.wait_for(load_ends["LIRR"].wait(), 30)
        assert await _still_running(load)
        held.release.set()
        with pytest.raises(static_shared.GenerationBuildError, match="ValueError: cannot convert"):
            await asyncio.wait_for(load, 30)
    finally:
        held.release.set()


async def test_the_second_railroads_fault_is_logged(caches, load_ends, caplog):
    """The attempt raises the first. The other's is said in the log and nowhere else, by its
    type too: this one has no message."""
    release = threading.Event()

    def build(system, path):
        if system == "LIRR":
            raise static_shared.GenerationBuildError("the LIRR's own")
        assert release.wait(30)
        raise MemoryError

    load = asyncio.create_task(railroad_static.load_railroad_static(build))
    try:
        await asyncio.wait_for(load_ends["LIRR"].wait(), 30)
        assert await _still_running(load)
        release.set()
        with pytest.raises(static_shared.GenerationBuildError, match="the LIRR's own"):
            await asyncio.wait_for(load, 30)
    finally:
        release.set()
    logged = [record.getMessage() for record in caplog.records]
    assert "MNR static GTFS load failed too (MemoryError: )" in logged


async def test_a_deadline_over_both_railroads_waits_for_the_one_that_is_building(
    caches, load_ends, monkeypatch
):
    """The LIRR's download ends at the cancellation and Metro-North's build cannot, so the
    attempt ends with the build, and the next one starts with neither running."""
    CACHES["railroad_LIRR"]().unlink()
    downloading = asyncio.Event()

    async def hangs(url, dest, deadline_s):
        downloading.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(static_shared, "_stream_to_file", hangs)
    held = Held(_raising(AssertionError("no archive to build the LIRR's from")))
    load = asyncio.create_task(railroad_static.load_railroad_static(held))
    try:
        await asyncio.wait_for(downloading.wait(), 30)
        await asyncio.to_thread(held.entered.wait, 30)
        load.cancel()
        await asyncio.wait_for(load_ends["LIRR"].wait(), 30)
        assert await _still_running(load)
        held.release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(load, 30)
    finally:
        held.release.set()
    assert (held.running, held.ended) == (0, 1)


async def test_a_deadline_ends_the_wait_a_failed_build_is_making(
    caches, load_ends, monkeypatch, caplog
):
    """The LIRR's build has raised and Metro-North's download never answers. The attempt's
    deadline still ends it, and the download with it. What the attempt then raises is the
    deadline's, so the build's own fault is in the log already."""
    CACHES["railroad_MNR"]().unlink()
    downloading, ended = asyncio.Event(), []

    async def hangs(url, dest, deadline_s):
        downloading.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.append(url)

    monkeypatch.setattr(static_shared, "_stream_to_file", hangs)
    raising = _raising(static_shared.GenerationBuildError("the LIRR's own"))
    load = asyncio.create_task(railroad_static.load_railroad_static(raising))
    await asyncio.wait_for(downloading.wait(), 30)
    await asyncio.wait_for(load_ends["LIRR"].wait(), 30)
    assert await _still_running(load)
    load.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(load, 30)
    assert ended == [railroad_static.RAILROAD_STATIC_URLS["MNR"]]
    logged = [record.getMessage() for record in caplog.records]
    assert "Railroad static build failed (the LIRR's own); the attempt fails with it" in logged


@pytest.mark.parametrize("turns", range(8))
async def test_a_deadline_met_as_a_build_fails_still_ends_the_others_download(
    turns, caches, monkeypatch
):
    """The cancellation, so many turns of the loop after the LIRR's load ends. On one of them
    the gather is over and the joint load has not yet woken, and a cancellation that only the
    gather passes on would leave the attempt waiting for the whole of Metro-North's download."""
    CACHES["railroad_MNR"]().unlink()
    downloading, failed, ended = asyncio.Event(), asyncio.Event(), []

    async def hangs(url, dest, deadline_s):
        downloading.set()
        try:
            await asyncio.Event().wait()
        finally:
            ended.append(url)

    real = railroad_static._load_one

    async def load_one(system, build=None):
        if system == "MNR":
            return await real(system, build)
        await downloading.wait()
        failed.set()
        raise static_shared.GenerationBuildError("the LIRR's own")

    monkeypatch.setattr(static_shared, "_stream_to_file", hangs)
    monkeypatch.setattr(railroad_static, "_load_one", load_one)
    load = asyncio.create_task(
        railroad_static.load_railroad_static(railroad_static.build_railroad_generation)
    )
    await asyncio.wait_for(failed.wait(), 30)
    for _ in range(turns):
        await asyncio.sleep(0)
    load.cancel()
    try:
        assert not await _still_running(load)
        assert ended == [railroad_static.RAILROAD_STATIC_URLS["MNR"]]
        if turns == 0:
            # Met before the gather has heard of the failure: asyncio's own rule, as at the
            # fork point, is that the failure wins.
            assert str(load.exception()) == "the LIRR's own"
        else:
            assert load.cancelled()  # a shutdown's cancellation is never swallowed
    finally:
        load.cancel()
        await asyncio.wait({load}, timeout=30)


@pytest.mark.parametrize(
    "fault",
    [
        OSError(24, "Too many open files"),
        MemoryError("no memory for the parse"),
        RuntimeError("can't start new thread"),
    ],
    ids=lambda fault: type(fault).__name__,
)
async def test_a_fault_outside_a_derivation_waits_for_the_other_railroads_load(
    fault, caches, load_ends, monkeypatch, caplog
):
    """The attempt fails with it once the other system's load has ended, and not before
    ("Open at the build", item 64): until Release 2's Step 4b that load ran on beside the
    retry's of the same archive. Metro-North is DOWNLOADING here, and its download is let
    finish: what the fault says is about neither archive."""
    CACHES["railroad_MNR"]().unlink()
    downloading, answered, download = asyncio.Event(), asyncio.Event(), []
    fails = threading.Event()

    async def slow(url, dest, deadline_s):
        downloading.set()
        try:
            await answered.wait()
        except asyncio.CancelledError:
            download.append("cancelled")
            raise
        _write(dest, "railroad_MNR")
        download.append("answered")

    def build(system, path):
        if system == "LIRR":
            assert fails.wait(30)
            raise fault
        return railroad_static.build_railroad_generation(system, path)

    monkeypatch.setattr(static_shared, "_stream_to_file", slow)
    load = asyncio.create_task(railroad_static.load_railroad_static(build))
    try:
        await asyncio.wait_for(downloading.wait(), 30)
        fails.set()
        await asyncio.wait_for(load_ends["LIRR"].wait(), 30)
        assert await _still_running(load)
        assert not load_ends["MNR"].is_set()
        answered.set()
        with pytest.raises(type(fault), match=str(fault.args[-1])):
            await asyncio.wait_for(load, 30)
        assert load_ends["MNR"].is_set()
    finally:
        fails.set()
        answered.set()
        await asyncio.wait_for(load_ends["MNR"].wait(), 30)
    assert download == ["answered"]
    assert CACHES["railroad_MNR"]().exists()
    assert "Railroad static load failed" in caplog.text


@pytest.mark.parametrize("archive", [a for a in ARCHIVES if a != "subway"])
async def test_without_a_builder_a_loader_still_returns_its_parse(archive, caches):
    """The contract the tests, the witnesses and the fixture tooling use."""
    if archive == "path":
        data = await path_static.load_path_static()
    elif archive == "ferry":
        data = await ferry_static.load_ferry_static()
    else:
        data = (await railroad_static.load_railroad_static())[archive.removeprefix("railroad_")]
    assert isinstance(data, dict)
    assert data["stops"] == ONE[archive]["stops"]


def test_the_subway_loaders_have_no_path_to_fall_back_to(caches):
    """Item 52: with the cache there and readable, each of the five still refuses a call
    that names no archive."""
    for name in (
        "_parse_stops",
        "load_subway_stations",
        "load_subway_route_shapes",
        "load_subway_station_routes",
        "load_subway_station_complexes",
    ):
        with pytest.raises(TypeError, match="archive"):
            getattr(static_data, name)()


if __name__ == "__main__":  # writes the archives, so their digests can be taken outside
    for name in ARCHIVES:
        for edition in ("one", "two"):
            Path(sys.argv[1], f"{name}-{edition}.zip").write_bytes(_zip(TABLES[name](edition)))
