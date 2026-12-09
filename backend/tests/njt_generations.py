"""NJ Transit generations for tests that need one held without loading an archive.

Since Release 2, Step 1, NJ Transit's tables live in ONE frozen object,
app.state.static["njt"] (njt_static.NjtGeneration), which readers take once and which only
static_refresh.assign_njt assigns. A test that used to set app.state.njt_stops,
njt_trips and friends and "ready" sets a generation holding the same tables instead: the
status is derived from it (static_refresh.njt_static_status).
"""

from __future__ import annotations

import njt_static
from njt_static import NjtGeneration, ServiceCalendar
from static_shared import ArchiveIdentity


def identity(
    *,
    content: str = "test-generation",
    service_through: str | None = None,
    degraded_members: dict[str, str] | None = None,
    promoted_at: float | None = 1.0,
) -> ArchiveIdentity:
    """An identity for a generation built from tables rather than an archive."""
    return ArchiveIdentity(
        archive="njt",
        sha256="0" * 64,
        content=content,
        size=0,
        etag=None,
        last_modified=None,
        feed_version=None,
        service_from=None,
        service_through=service_through,
        degraded_members=dict(degraded_members or {}),
        trailing_bytes=0,
        built_at=0.0,
        promoted_at=promoted_at,
    )


def from_tables(
    *,
    stops: dict | None = None,
    station_routes: dict | None = None,
    routes: list | None = None,
    trips: dict | None = None,
    lines: dict | None = None,
    stop_schedule: dict | None = None,
    content: str = "test-generation",
    service_days: frozenset[str] = frozenset(),
) -> NjtGeneration:
    """A generation holding exactly these tables, as the warmup used to assign them."""
    return NjtGeneration(
        identity=identity(content=content),
        stops=stops or {},
        station_routes=station_routes or {},
        routes=routes or [],
        trips=trips or {},
        lines=lines or {},
        stop_schedule=stop_schedule or {},
        calendar=ServiceCalendar(added=service_days, weekly=()),
    )


def from_parse(data: dict, *, content: str = "test-generation") -> NjtGeneration:
    """The generation the real derivation builds from a parse dict, as a stand-in for
    njt_static.load_njt_static returns it (njt_static.generation_from_parse)."""
    days = frozenset(day for days in data.get("calendar_dates", {}).values() for day in days)
    return njt_static.generation_from_parse(
        data,
        identity=identity(
            content=content,
            service_through=njt_static.latest_service_date(data.get("calendar_dates", {})),
        ),
        calendar=ServiceCalendar(added=days, weekly=()),
    )


def install(state: object, generation: NjtGeneration | None) -> None:
    """Hold `generation` as the app does after an assignment (None holds none)."""
    static = getattr(state, "static", None)
    if static is None:
        static = {}
        state.static = static  # type: ignore[attr-defined]
    if generation is None:
        static.pop("njt", None)
    else:
        static["njt"] = generation
