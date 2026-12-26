"""The five archives with a public URL, as a refresh reads them: the subway's, each railroad's,
PATH's and the ferry's (Release 2, Step 4b; the design's 3.2 and 3.3).

ONE ENTRY AN ARCHIVE, AND NO RULE OF ITS OWN HERE. The gates, the builder, the cache path and
the URL are each loader's, looked up on its module when they are used; the refresh's rules are
the design's 3.3 as "Open at the build", items 62 and 75, have them, one function for all five.
What a COLD START does with these archives is the loaders' and the warmups' and does not pass
through this module, so nothing here changes what one promotes.

static_refresh.check_public runs a check over an entry; NJ Transit's archive is not here, since
its transfer, its gates and its interlock are its own (static_refresh.check_njt).
"""

from __future__ import annotations

import io
import zipfile
from collections import Counter
from collections.abc import Callable, Collection
from dataclasses import dataclass, fields
from pathlib import Path

import ferry_static
import path_static
import railroad_static
import static_data
import static_shared
from feeds.subway import _platform_direction
from ferry_static import FerryGeneration
from path_static import PathGeneration
from static_data import SubwayGeneration
from static_generations import ARCHIVES, FERRY, PATH, RAILROADS, SUBWAY, Generation
from static_shared import StaticValidationError

Gate = Callable[[zipfile.ZipFile], None]


@dataclass(frozen=True)
class Decoration:
    """An archive's decorative member (the two-mode rule's): the subway's shapes.txt, a
    railroad's stop_times.txt."""

    member: str
    gate: Gate
    layer: Callable[[Generation], object]  # what the build makes of the member; empty is none


@dataclass(frozen=True)
class PublicArchive:
    """What a check of one archive asks for, and what it runs on the answer."""

    key: str  # app.state.static's, static_archives' and static_shared's records'
    label: str  # as the loader's own log lines name it
    url: Callable[[], str]
    cache: Callable[[], Path]
    gate: Gate  # the always-gate: the one its cold start runs on a download
    build: Callable[..., Generation]  # Step 4a's builder, on a path, with a `clock`
    lines: str  # where an entry of its routes endpoint keeps the lines it draws
    stations: str = "stops"  # the table its stops endpoint serves
    decoration: Decoration | None = None  # PATH and the ferry have none


def _railroad(system: str) -> PublicArchive:
    return PublicArchive(
        key=RAILROADS[system],
        label=f"{system} static GTFS",
        url=lambda: railroad_static.RAILROAD_STATIC_URLS[system],
        cache=lambda: railroad_static.RAILROAD_STATIC_ZIPS[system],
        gate=lambda zf: railroad_static.validate_railroad_publication(zf),
        build=lambda path, **more: railroad_static.build_railroad_generation(system, path, **more),
        lines="polylines",
        decoration=Decoration(
            "stop_times.txt",
            gate=lambda zf: railroad_static.validate_railroad_stop_times(zf),
            layer=lambda generation: generation.station_routes,
        ),
    )


_ENTRIES = (
    PublicArchive(
        key=SUBWAY,
        label="static subway GTFS",
        url=lambda: static_data.SUBWAY_GTFS_URL,
        cache=lambda: static_data.SUBWAY_GTFS_ZIP,
        gate=lambda zf: static_data.validate_subway_archive(zf),
        build=lambda path, **more: static_data.build_subway_generation(path, **more),
        lines="polylines",
        stations="stations",
        decoration=Decoration(
            "shapes.txt",
            gate=lambda zf: static_data.validate_subway_geometry(zf),
            layer=lambda generation: generation.routes,
        ),
    ),
    *(_railroad(system) for system in RAILROADS),
    PublicArchive(
        key=PATH,
        label="PATH static GTFS",
        url=lambda: path_static.PATH_STATIC_URL,
        cache=lambda: path_static.PATH_STATIC_ZIP,
        gate=lambda zf: path_static.validate_path_publication(zf),
        build=lambda path, **more: path_static.build_path_generation(path, **more),
        lines="shape",
    ),
    PublicArchive(
        key=FERRY,
        label="NYC Ferry static GTFS",
        url=lambda: ferry_static.FERRY_STATIC_URL,
        cache=lambda: ferry_static.FERRY_STATIC_ZIP,
        gate=lambda zf: ferry_static.validate_ferry_publication(zf),
        build=lambda path, **more: ferry_static.build_ferry_generation(path, **more),
        lines="shape",
    ),
)
# In static_generations.ARCHIVES' order, which is the order checks due together run in.
PUBLIC: dict[str, PublicArchive] = {entry.key: entry for entry in _ENTRIES}
assert tuple(PUBLIC) == ARCHIVES


def decorative_failure(archive: PublicArchive, raw: bytes) -> str | None:
    """The member the archive's decorative gate, run ALONE on the bytes in memory, fails on, or
    None when it passes or there is none: what reads_unchanged's arm (c) asks, as
    njt_static.decorative_failure answers it for NJ Transit's."""
    gate = archive.decoration.gate if archive.decoration is not None else None
    return next(iter(static_shared.degraded_members_of(io.BytesIO(raw), gate)), None)


def refuse_the_stage(
    archive: PublicArchive, stage: Path, raw: bytes, live: Generation
) -> frozenset[str]:
    """Every gate a refresh runs on a staged download, in order; StaticValidationError where one
    refuses it (3.3; "Open at the build", item 62). Returns the members it lets through failed.

    1. The refusals every archive's refresh makes on the framing alone, which a cold start does
       not: bytes after the archive's end (Q13), bytes before its start and a member named twice
       (items 13 and 14).
    2. The always-gate, the one its cold start runs.
    3. The decorative gate, whose failure refuses while the live generation has the member: the
       thing to keep is what is serving. Where the live one's degraded_members name it, nothing
       is lost by a publication no better, and the builder records the member as a cold start
       does (static_shared.build_generation)."""
    static_shared.refuse_in_a_refresh(raw)
    static_shared.validate_archive(stage, archive.gate)
    if archive.decoration is None:
        return frozenset()
    try:
        static_shared.validate_archive(stage, archive.decoration.gate)
    except StaticValidationError as exc:
        member = exc.member or "archive"
        if member not in live.identity.degraded_members:
            raise
        return frozenset({member})
    return frozenset()


def _holds_something(value: object) -> bool:
    """Whether a value gives a reader anything: not None, an empty string, list or mapping, a
    number that is not finite, which no map places and which is served as null, or a flag that is
    not set. 0 is something. (Finite by comparison, which nan fails as inf does, and not by a
    call of math's: 2026-09-05's F09 counts those, for a check this is not. A row whose
    coordinate is nan is still loaded and served.)

    A FLAG COUNTS WHERE IT IS SET. The ferry's `wheelchair` is the only one these generations hold,
    and its loader reads a column that is not there as False, which hid the loss of every mark.
    What that costs: a table that later gains a flag whose SET state is the exception (a dock
    closed, say) would have its clearing everywhere refused, which is good news and no loss."""
    if isinstance(value, (bool, str, list, dict)):
        return bool(value)
    if isinstance(value, float):
        return abs(value) < float("inf")
    return value is not None


def _entries(table: dict | list) -> Collection:
    return table.values() if isinstance(table, dict) else table


def _draws(line: list) -> bool:
    return len(line) >= 2 and all(_holds_something(at) for point in line for at in point)


def _placed(record: dict) -> bool:
    """Whether a map can put it anywhere: both coordinates, on the one record."""
    return all(_holds_something(record.get(at)) for at in ("lat", "lon"))


def served(archive: PublicArchive, generation: Generation) -> dict[str, int]:
    """What `generation` gives a reader, counted (item 75), by the name a refusal says it by.

    EVERY TABLE OF ITS TYPE, read from the type, so that one added later is counted too: the
    entries that hold something. EVERY ATTRIBUTE OF ITS RECORDS, read from the records for the
    same reason, as `stops.name`: the entries that have one, since a publication can keep every
    station and lose each one's name.

    AND WHAT TWO TABLES GIVE TOGETHER, or one that an entry's being there does not say. The
    stations served that have a route, looked up as the stops endpoint looks them up: an index
    whose every key is some other id gives a rider what an empty one does. The entries of the
    routes endpoint that draw a line, two points or more and every coordinate a number. The
    stations served that can be placed: a latitude at one and a longitude at another place
    neither. The ferry's trips whose route is on record, the join feeds.ferry makes for every
    boat and every departure. The subway's stations that share a transfer complex: every station
    has one, its own where it shares none. The subway's platforms, told from the stations beside
    them in `stops` by the decoder's own reader, where the platform and its station can both be
    placed: every train is drawn at one, and every call the feed names is at one, so that where
    their coordinates are blank, and the loader drops their rows, every board is empty too, with
    every station still on the map. PATH's orders that name a direction, which is what the
    matcher looks one up by (feeds.path): under none it cannot tell that a train come to its
    next station is the train that left the one before, and none glides.

    NINE MEASURES, AND CLOSED WITH THEM. A loss they do not see is a row in the design with an
    owner and a first test, and not a tenth."""
    tables = {
        field.name: getattr(generation, field.name)
        for field in fields(generation)
        if field.name != "identity"
    }
    counts = {name: sum(map(_holds_something, _entries(t))) for name, t in tables.items()}
    for name, table in tables.items():
        held = Counter(
            key
            for record in _entries(table)
            if isinstance(record, dict)
            for key, value in record.items()
            if _holds_something(value)
        )
        counts.update({f"{name}.{key}": count for key, count in held.items()})
    stations = tables[archive.stations]
    counts["stations with a route"] = sum(
        bool(generation.station_routes.get(station)) for station in stations
    )
    counts["lines drawn"] = sum(
        any(map(_draws, route.get(archive.lines) or ())) for route in generation.routes
    )
    counts["stations that can be placed"] = sum(map(_placed, stations.values()))
    if isinstance(generation, FerryGeneration):
        counts["trips with a route on record"] = sum(
            trip.get("route_id") in generation.route_records for trip in generation.trips.values()
        )
    if isinstance(generation, SubwayGeneration):
        complexes = [generation.station_complexes.get(station) for station in stations]
        sizes = Counter(complexes)
        counts["stations sharing a complex"] = sum(
            of is not None and sizes[of] > 1 for of in complexes
        )
        read = ((platform, *_platform_direction(at)) for at, platform in generation.stops.items())
        counts["platforms that can be placed"] = sum(
            direction is not None and _placed(platform) and _placed(stations.get(station, {}))
            for platform, direction, station in read
        )
    if isinstance(generation, PathGeneration):
        counts["orders that name a direction"] = sum(
            _holds_something(direction) for _route, direction in generation.station_order
        )
    return counts


def refuse_a_loss(archive: PublicArchive, candidate: Generation, live: Generation) -> None:
    """NOTHING `served` COUNTS GOES FROM SOMETHING TO NOTHING in a refresh (item 75): where the
    live generation has some of it and the candidate none, the candidate is refused, by the
    names of what would go. (A table that would go is named without its attributes.)

    Assigned, it would take that away within the hour, where a start alone could before Step
    4b, and every later check would read it `unchanged`. WHERE THE LIVE ONE HAS NONE EITHER
    nothing is lost, so a publication no better is taken for whatever else it changed: the
    two-mode rule, read off what is served.

    ABOUT LOSS, AND NEVER ABOUT WHETHER WHAT IS THERE IS RIGHT: every station at 0, 0 is taken,
    and names exchanged between stations, and a table cut to half. No count of those goes to
    zero, and nothing held here can say which of two publications is right."""
    left = served(archive, candidate)
    gone = [what for what, count in served(archive, live).items() if count and not left.get(what)]
    if gone:
        named = [what for what in gone if "." not in what or what.partition(".")[0] not in gone]
        raise StaticValidationError(
            f"the build has none of these, and the schedule serving has: {', '.join(named)}"
        )


def refuse_the_build(
    archive: PublicArchive, candidate: Generation, failed: frozenset[str], live: Generation
) -> None:
    """The refusals a refresh makes of what the builder returned (items 62 and 75), as
    StaticValidationError: a candidate that serves no station; 5.1's item 39, a lenient
    loader's empty table; and one that would take from riders all of something the live
    generation serves (refuse_a_loss), whatever `failed`, refuse_the_stage's, let through.

    Some loaders answer a fault with an empty table and a log line: the subway's stations and
    its lines, and a railroad's read of stop_times.txt. Behind the gates that is right at a
    cold start, where the alternative is no system at all, and wrong over a generation whose
    stations, lines and index serve: assigned, it would take them away, and with the
    publication's own `content` it would read `unchanged` until the publisher published again.
    A member its gate failed is let through empty by rule, and only that one."""
    if not candidate.stops:
        raise StaticValidationError("the build serves no station")
    if isinstance(candidate, SubwayGeneration) and not candidate.stations:
        raise StaticValidationError("the build serves no station")
    if archive.decoration is not None and archive.decoration.member not in failed:
        if not archive.decoration.layer(candidate):
            raise StaticValidationError(
                f"the build made nothing of a {archive.decoration.member} its gate passed",
                member=archive.decoration.member,
            )
    refuse_a_loss(archive, candidate, live)
