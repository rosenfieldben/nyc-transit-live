"""Generations of the subway, the railroads, PATH and the ferry for tests and witnesses that
need one held without loading an archive (njt_generations.py's sibling for the other five).

Since Release 2, Step 4a, those five archives' tables live in frozen objects in
app.state.static and each group's status is derived from what is held. Until then each table
was a field of its own on app.state (subway_stops, path_routes and sixteen more), and the
tests that set or read one were written in that vocabulary. This module keeps it:

  hold(state, subway_stops=..., ...)   what assigning those fields was
  held(state).subway_stops             what reading one was
  fake_load / fake_subway_stops        what replacing a loader with a canned one was

so a test's setup says what it always said and its assertions keep their words. Nothing here
is used by the app.
"""

from __future__ import annotations

import csv
import hashlib
import io
import itertools
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import replace

import ferry_static
import main
import path_static
import railroad_static
import static_data
import static_generations
from static_shared import ArchiveIdentity

_BUILT = itertools.count(1)
# The parse each fake load's generation was built from, by the generation's sha256: the whole
# parse was a field too (railroad_static, path_static), until Q14 dropped it. SO WHAT held()
# ANSWERS UNDER THOSE TWO NAMES IS THE TEST'S OWN PARSE, which says that the generation held
# was built from it and nothing of what the app keeps: the app keeps no trips table for a
# railroad and no child_to_parent for PATH. ferry_static is read off the generation, which
# holds the two tables of it the poll joins through.
_PARSES: dict[str, dict] = {}


def identity(archive: str, *, content: str | None = None, **known: object) -> ArchiveIdentity:
    """An identity for a generation built from tables rather than an archive, each one's
    sha256 its own. Its `content` is a digest, since these systems' answers are stamped by it
    (Step 4c) and one that is no digest is a fault, and the archive's same one however often a
    world is built again, as a publication's is; a test that holds two publications names them."""
    return replace(
        ArchiveIdentity(
            archive=archive,
            sha256=f"{next(_BUILT):064x}",
            content=content
            if content is not None
            else hashlib.sha256(archive.encode()).hexdigest(),
            size=0,
            etag=None,
            last_modified=None,
            feed_version=None,
            service_from=None,
            service_through=None,
            degraded_members={},
            trailing_bytes=0,
            built_at=0.0,
            promoted_at=1.0,
        ),
        **known,
    )


def _empty(archive: str):
    """A generation of `archive` whose every table is empty."""
    kind = {
        "subway": static_data.SubwayGeneration,
        "railroad_LIRR": railroad_static.RailroadGeneration,
        "railroad_MNR": railroad_static.RailroadGeneration,
        "path": path_static.PathGeneration,
        "ferry": ferry_static.FerryGeneration,
    }[archive]
    tables = {
        name: [] if name == "routes" else {}
        for name in kind.__dataclass_fields__
        if name != "identity"
    }
    return kind(identity=identity(archive), **tables)


# ---------------------------------------------------------------------------
# The fields that were, and where each table is now
# ---------------------------------------------------------------------------

# One archive's: the old name, and (archive, table).
_TABLES = {
    "subway_stops": ("subway", "stops"),
    "subway_routes": ("subway", "routes"),
    "subway_stations": ("subway", "stations"),
    "subway_station_routes": ("subway", "station_routes"),
    "subway_station_complexes": ("subway", "station_complexes"),
    "path_stops": ("path", "stops"),
    "path_routes": ("path", "routes"),
    "path_station_routes": ("path", "station_routes"),
    "path_station_order": ("path", "station_order"),
    "ferry_stops": ("ferry", "stops"),
    "ferry_routes": ("ferry", "routes"),
    "ferry_station_routes": ("ferry", "station_routes"),
}
# The railroads', each {system: table}.
_BY_SYSTEM = {
    "railroad_stops": "stops",
    "railroad_routes": "routes",
    "railroad_station_routes": "station_routes",
}
_EMPTY = {"path_stops": {}, "path_routes": [], "ferry_stops": {}, "ferry_routes": []}


def hold(state: object, *, contents: dict[str, str] | None = None, **fields: object) -> None:
    """Hold generations carrying these tables, named as the app.state fields they were.

    A table goes onto the generation held for its archive, or onto an empty one. A group's
    status decides whether anything is held for it at all: "ready" holds a generation, an
    empty one where no table is given, and "loading" or "failed" holds none, whatever tables
    are given beside it, as those statuses always outranked them. None for a table the app
    read as "not loaded" (subway_stops, a railroad system's stops) holds none either.

    What is held is the tables' own world, so no rows are of an earlier one: each archive
    named here forgets which generation its live rows were decoded under, and a board names
    them from the tables just given, as it named them from the fields.

    A test that isolates its state patches `static` (and any status) first, as it patches
    the rest, and what this sets goes when that patch is undone.

    `contents` names an archive's `content` digest, which its stamp is the first 16 digits of.
    """
    static = dict(getattr(state, "static", None) or {})
    before = dict(static)

    def put(archive: str, **tables: object) -> None:
        static[archive] = replace(static.get(archive) or _empty(archive), **tables)

    for name, value in fields.items():
        if name in static_generations.GROUPS:
            continue
        if name in _TABLES:
            archive, table = _TABLES[name]
            if value is None:
                static.pop(archive, None)
            else:
                put(archive, **{table: value})
        elif name in _BY_SYSTEM:
            for system, archive in static_generations.RAILROADS.items():
                table = value.get(system)
                if table is not None:
                    put(archive, **{_BY_SYSTEM[name]: table})
                elif name == "railroad_stops":
                    static.pop(archive, None)
        elif name == "ferry_static":
            put("ferry", trips=value.get("trips", {}), route_records=value.get("routes", {}))
        else:
            raise TypeError(f"{name} was never one of these systems' static fields")
    for group, archives in static_generations.GROUPS.items():
        if group not in fields:
            continue
        setattr(state, group, fields[group])
        if fields[group] != "ready":
            for archive in archives:
                static.pop(archive, None)
        elif not any(archive in static for archive in archives):
            for archive in archives:
                put(archive)
    for archive, content in (contents or {}).items():
        put(archive, identity=replace(static[archive].identity, content=content))
    state.static = static
    state.rows_generations = {
        archive: generation
        for archive, generation in (getattr(state, "rows_generations", None) or {}).items()
        if static.get(archive) is before.get(archive)
    }


class held:
    """The tables `state` holds, read under the names they had as fields. With no generation
    held each reads as the lifespan or a bare test app left it: nothing."""

    def __init__(self, state: object) -> None:
        self._static = getattr(state, "static", None) or {}

    def __getattr__(self, name: str) -> object:
        if name in _TABLES:
            archive, table = _TABLES[name]
            generation = self._static.get(archive)
            return getattr(generation, table) if generation is not None else _EMPTY.get(name)
        if name in _BY_SYSTEM:
            missing = {"railroad_stops": None, "railroad_routes": []}.get(name, {})
            return {
                system: getattr(self._static[archive], _BY_SYSTEM[name])
                if archive in self._static
                else missing
                for system, archive in static_generations.RAILROADS.items()
            }
        if name == "railroad_static":
            return {
                system: self._parse(archive)
                for system, archive in static_generations.RAILROADS.items()
                if archive in self._static
            } or None
        if name == "path_static":
            return self._parse("path") if "path" in self._static else None
        if name == "ferry_static":
            ferry = self._static.get("ferry")
            if ferry is None:
                return None
            return {"stops": ferry.stops, "trips": ferry.trips, "routes": ferry.route_records}
        raise AttributeError(name)

    def _parse(self, archive: str) -> dict:
        generation = self._static[archive]
        return _PARSES.get(generation.identity.sha256) or {"stops": generation.stops}


# ---------------------------------------------------------------------------
# Canned loaders
# ---------------------------------------------------------------------------


def _build(module: object, archive: str, parse: dict):
    """The generation the real derivation builds from a parse dict."""
    built = identity(archive)
    _PARSES[built.sha256] = parse
    return module.generation_from_parse(parse, identity=built)


def canned_load(module: object, fake: Callable[[], Awaitable[dict]]) -> Callable:
    """`fake`, which returns the parse the railroads', PATH's or the ferry's loader returned,
    as that loader is called now: handed a builder and returning generations. The builder is
    not called, there being no archive; the module's own derivation runs on the parse instead.
    A system the parse has nothing for (None, or an empty dict) builds none."""

    async def load(build: object = None):
        parse = await fake()
        if module is railroad_static:
            return {
                system: _build(module, static_generations.RAILROADS[system], found)
                if found
                else None
                for system, found in parse.items()
            }
        archive = {path_static: "path", ferry_static: "ferry"}[module]
        return _build(module, archive, parse) if parse else None

    return load


_LOADERS = {
    railroad_static: "load_railroad_static",
    path_static: "load_path_static",
    ferry_static: "load_ferry_static",
}


def fake_load(patch: object, module: object, fake: Callable[[], Awaitable[dict]]) -> None:
    """Replace `module`'s loader with canned_load(module, fake)."""
    patch.setattr(module, _LOADERS[module], canned_load(module, fake))


class SubwayArchive:
    """The subway's cache path (static_data.SUBWAY_GTFS_ZIP) holding an archive of these stops
    in memory: what the build reads after a canned main.load_subway_stops. It has no file, so
    /api/status says of it what it says of a path with none."""

    def __init__(self, stops: dict[str, dict]) -> None:
        table = io.StringIO()
        rows = csv.writer(table)
        rows.writerow(["stop_id", "stop_name", "stop_lat", "stop_lon"])
        rows.writerows([sid, s["name"], s["lat"], s["lon"]] for sid, s in stops.items())
        body = io.BytesIO()
        with zipfile.ZipFile(body, "w") as archive:
            archive.writestr("stops.txt", table.getvalue())
        self._raw = body.getvalue()

    def open(self, mode: str = "r") -> io.BytesIO:
        assert mode == "rb", mode
        return io.BytesIO(self._raw)

    def exists(self) -> bool:
        return True

    def stat(self) -> object:
        raise FileNotFoundError("held in memory")

    def unlink(self, missing_ok: bool = False) -> None:
        raise AssertionError("a canned subway archive was discarded as unreadable")


def fake_subway_stops(patch: object, fake: Callable[[], Awaitable[dict[str, dict]]]) -> None:
    """Replace main.load_subway_stops with `fake`, which returns the stops the loader
    returned, and leave what the real one leaves: an archive on the cache path that holds
    them, from which the real build then reads them. The build's other four tables come from
    whatever main's loaders are, canned or not."""

    async def load() -> dict[str, dict]:
        stops = await fake()
        patch.setattr(static_data, "SUBWAY_GTFS_ZIP", SubwayArchive(stops))
        return stops

    patch.setattr(main, "load_subway_stops", load)
