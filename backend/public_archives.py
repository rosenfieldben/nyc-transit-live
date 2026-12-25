"""The five archives with a public URL, as a refresh reads them: the subway's, each railroad's,
PATH's and the ferry's (Release 2, Step 4b; the design's 3.2 and 3.3).

ONE ENTRY AN ARCHIVE, AND NO RULE OF ITS OWN HERE. The gates, the builder, the cache path and
the URL are each loader's, looked up on its module when they are used; the refresh's rules are
the design's 3.3 as "Open at the build", item 62, has them, one function for all five. What a
COLD START does with these archives is the loaders' and the warmups' and does not pass through
this module, so nothing here changes what one promotes.

static_refresh.check_public runs a check over an entry; NJ Transit's archive is not here, since
its transfer, its gates and its interlock are its own (static_refresh.check_njt).
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import ferry_static
import path_static
import railroad_static
import static_data
import static_shared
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
    decoration: Decoration | None = None  # PATH and the ferry have none


def _railroad(system: str) -> PublicArchive:
    return PublicArchive(
        key=RAILROADS[system],
        label=f"{system} static GTFS",
        url=lambda: railroad_static.RAILROAD_STATIC_URLS[system],
        cache=lambda: railroad_static.RAILROAD_STATIC_ZIPS[system],
        gate=lambda zf: railroad_static.validate_railroad_publication(zf),
        build=lambda path, **more: railroad_static.build_railroad_generation(system, path, **more),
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
    ),
    PublicArchive(
        key=FERRY,
        label="NYC Ferry static GTFS",
        url=lambda: ferry_static.FERRY_STATIC_URL,
        cache=lambda: ferry_static.FERRY_STATIC_ZIP,
        gate=lambda zf: ferry_static.validate_ferry_publication(zf),
        build=lambda path, **more: ferry_static.build_ferry_generation(path, **more),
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


def refuse_the_build(archive: PublicArchive, candidate: Generation, failed: frozenset[str]) -> None:
    """The refusals a refresh makes of what the builder returned (item 62), as
    StaticValidationError: a candidate that serves no station, and 5.1's item 39, a lenient
    loader's empty table. `failed` is refuse_the_stage's.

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
