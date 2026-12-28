"""The generations readers hold for the subway, each railroad, PATH and the ferry: where
they are read, where they are assigned, and the statuses derived from them (Release 2, Step
4a; the design's 3.1).

app.state.static maps an archive's key, the one static_archives and static_shared's records
use, to ONE frozen object built from one publication: "subway", "railroad_LIRR",
"railroad_MNR", "path" and "ferry" here, beside NJ Transit's "njt", whose reader, status and
assignment are static_refresh's. Nothing else on app.state holds a table of theirs.

THE READER RULE: a poll takes its generation once, before its first await, and a request
once, at its top; each then reads only that object. Whoever awaits across a swap therefore
finishes on the publication they started with.

THE LIVE-STATE RULE: the rows a poll writes carry the generation it decoded them under
(app.state.rows_generations, by archive, as njt_rows_generation is NJ Transit's), and a
board names them from that one, never from the newest; only a station that one does not
name is the newest's to answer for, and then with none of those rows (answered_from). At its first
decoded poll under another generation a system's older live state is not carried in (pollers'
refreshers say what each drops).

THE STATUSES ARE DERIVED, so none can read `ready` beside tables that are not there. The
strings the warmups store beside them (app.state.<group>_static_status) are the warmups'
own record of their last attempt: the transition log reads them, and here only a stored
"failed" is read, for a group that holds nothing.

WHAT AN ANSWER NAMES (Step 4c): a static table the generations it was built from
(serve_tables), a live envelope the ones its rows were decoded under (rows_stamps), and a board
the one it is answered from (board_stamps), so an open page can tell that a table it holds has
been replaced, and joins nothing across the two.

Nothing in this module checks or downloads an archive. The cold start's warmups and Step 4b's
refresh (static_refresh.check_public) do, and each assigns through `assign`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from typing import Any, Generic, NamedTuple, TypeVar

from fastapi import FastAPI, Request, Response

from cache import RowsGeneration, generation_stamp, serve_stamped_static
from ferry_static import FerryGeneration
from path_static import PathGeneration
from railroad_static import RailroadGeneration
from static_data import SubwayGeneration

Generation = SubwayGeneration | RailroadGeneration | PathGeneration | FerryGeneration

SUBWAY = "subway"
PATH = "path"
FERRY = "ferry"
# Each railroad system's archive, in the order the two are served in.
RAILROADS = {"LIRR": "railroad_LIRR", "MNR": "railroad_MNR"}
ARCHIVES = (SUBWAY, *RAILROADS.values(), PATH, FERRY)

# THE ALERT SYSTEMS WHOSE STATIONS COME FROM A STAMPED ARCHIVE, each with that archive (the
# design's "Open at the build" items 36 and 37). /api/alerts names, for each, the generation held
# where that system's own response arrived, and an assignment of any of them ends the alerts
# poll's sleep (wake_the_alerts). NJ Transit's is static_refresh's NJT and feeds' NJT_ALERT_SYSTEM,
# which are one word. HERE, not beside the poller's readers, because the assignment below reads it
# and this module imports no poller. IN STEP WITH THE TABLES: under item 38 a stamped table joins
# no alerts whose feed names none, and a feed that names a stamp is joined by no table that names
# none, so a system is here exactly when its two static endpoints name a stamp.
STAMPED_ALERT_ARCHIVES = {"subway": SUBWAY, **RAILROADS, "ferry": FERRY, "njt": "njt"}

# Each warmup group: its stored string's name on app.state, and the archives whose
# generations make it ready. The railroads are one group of two archives, ready when either
# system's is held, since one system down is a degraded state worth serving.
GROUPS = {
    "subway_static_status": (SUBWAY,),
    "railroad_static_status": tuple(RAILROADS.values()),
    "path_static_status": (PATH,),
    "ferry_static_status": (FERRY,),
}


# ---------------------------------------------------------------------------
# Reading
# ---------------------------------------------------------------------------


def _held(state: object) -> Mapping[str, Any]:
    """app.state.static, empty where a state has none (a test's bare namespace)."""
    return getattr(state, "static", None) or {}


def generation(state: object, archive: str) -> Generation | None:
    """The generation held for `archive`, by its key, or None."""
    return _held(state).get(archive)


def subway(state: object) -> SubwayGeneration | None:
    """The subway's generation, or None before the first is assigned."""
    return _held(state).get(SUBWAY)


def railroads(state: object) -> dict[str, RailroadGeneration]:
    """Each railroad system's generation, by system, for the systems that hold one: BOTH
    TAKEN IN THIS ONE CALL, so a poll or a request that reads the two reads one moment."""
    held = _held(state)
    return {
        system: held[archive]
        for system, archive in RAILROADS.items()
        if held.get(archive) is not None
    }


def path(state: object) -> PathGeneration | None:
    """PATH's generation, or None before the first is assigned."""
    return _held(state).get(PATH)


def ferry(state: object) -> FerryGeneration | None:
    """The ferry's generation, or None before the first is assigned."""
    return _held(state).get(FERRY)


# ---------------------------------------------------------------------------
# The live rows' generations
# ---------------------------------------------------------------------------


def _rows(state: object) -> Mapping[str, Any]:
    """app.state.rows_generations, empty where a state has none."""
    return getattr(state, "rows_generations", None) or {}


def rows_are_of_another(state: object, archive: str, generation: Generation | None) -> bool:
    """Whether the live rows of `archive` were decoded under a generation other than
    `generation`, the one a poll has just decoded under: by the assigned OBJECT, as
    _refresh_njt judges NJ Transit's, so one publication built twice is two. No rows held is
    not another generation, so nothing is dropped where no swap happened."""
    rows = _rows(state).get(archive)
    return rows is not None and rows is not generation


def note_rows(app: FastAPI, archive: str, generation: Generation | None) -> None:
    """Record the generation `archive`'s live rows were decoded under, None where it now
    holds none. Called in the block that writes the rows and the arrivals, with no await
    between, so no request can find the two apart."""
    rows = dict(_rows(app.state))
    if generation is None:
        rows.pop(archive, None)
    else:
        rows[archive] = generation
    app.state.rows_generations = rows


_Held = TypeVar("_Held")


class Board(NamedTuple, Generic[_Held]):
    """What one station's board is answered from: a generation of its archive's type, None while
    none is held, and whether the live rows held are its to serve (answered_from)."""

    generation: _Held | None
    serves_the_rows: bool

    def of(self, held: dict[str, Any] | None) -> dict[str, Any]:
        """What this board may read of `held`, one of app.state's indexes of live rows: all of
        it, or nothing."""
        return (held or {}) if self.serves_the_rows else {}


def answered_from(
    rows: _Held | None, live: _Held | None, station: str, table: str = "stops"
) -> Board[_Held]:
    """What the board of `station` is answered from, `table` its generation's stations (items
    70, 76 and 83 of "Open at the build"): `rows`, the generation its archive's live rows were
    decoded under, or `live`, the one held now, while no rows' is recorded.

    AND THE LIVE ONE FOR A STATION THE ROWS' DOES NOT NAME AND IT DOES. A feed that fails keeps
    its rows, so across a swap that brings a station a new id the rows' generation can go on
    for as long as the outage, and the page, which draws the live table, would open a 404
    there. Answered from the live one the board names the station, AND SERVES NONE OF THE ROWS
    HELD, even one kept for that very id: the ferry's decoder keeps a departure at any id the
    feed names, joined to the route the older schedule gives its boat, and one answer is of one
    generation. The first poll decoded under the live one fills it. An id both name is the
    rows' always: the same id can be another station in the newer table."""
    if rows is None:
        return Board(live, True)
    if live is not None and station in getattr(live, table) and station not in getattr(rows, table):
        return Board(live, False)
    return Board(rows, True)


def _board(state: object, archive: str, station: str, table: str = "stops") -> Board[Any]:
    """answered_from, for one of this module's archives."""
    return answered_from(_rows(state).get(archive), _held(state).get(archive), station, table)


def subway_board(state: object, station_id: str) -> Board[SubwayGeneration]:
    """What the subway's board of this station is answered from (_board)."""
    return _board(state, SUBWAY, station_id, "stations")


def railroad_board(state: object, system: str, stop_id: str) -> Board[RailroadGeneration]:
    """The same for a station of one railroad system."""
    return _board(state, RAILROADS[system], stop_id)


def path_board(state: object, stop_id: str) -> Board[PathGeneration]:
    """The same for a PATH station."""
    return _board(state, PATH, stop_id)


def ferry_board(state: object, stop_id: str) -> Board[FerryGeneration]:
    """The same for a ferry dock, whose rows' buckets are keyed by the routes' long names."""
    return _board(state, FERRY, stop_id)


# ---------------------------------------------------------------------------
# What the answers name (Step 4c; the design's 4.4, "Open at the build" items 78 to 82)
# ---------------------------------------------------------------------------


def _digests(generations: Mapping[str, Any]) -> tuple[tuple[str, str | None], ...]:
    """(archive, content digest) for each of `generations`, in their order, which is the
    header's. Read defensively: one whose `content` cannot be read has no stamp, and its answer
    is served unstamped (cache.serve_stamped_static, item 30)."""
    return tuple(
        (archive, getattr(getattr(generation, "identity", None), "content", None))
        for archive, generation in generations.items()
    )


def serve_tables(
    request: Request,
    response: Response,
    *,
    endpoint: str,
    live: Mapping[str, Any],
    tables: Callable[[Mapping[str, Any]], list[dict]],
) -> Response | list[dict]:
    """A static endpoint's ready answer, stamped (items 78 to 80). `live` is the generation held
    for each archive the endpoint serves, by archive, in the header's order and only those held;
    `tables` builds its payload from such a mapping.

    The rows' `g` beside it is made archive by archive: the generation that archive's live rows
    were decoded under where one is recorded, and the live one where none is."""
    decoded = _rows(request.app.state)
    rows = {
        archive: held if decoded.get(archive) is None else decoded[archive]
        for archive, held in live.items()
    }
    return serve_stamped_static(
        request,
        response,
        endpoint=endpoint,
        source=tuple(live.values()),
        digests=_digests(live),
        content=lambda: tables(live),
        rows=RowsGeneration(
            source=tuple(rows.values()), digests=_digests(rows), content=lambda: tables(rows)
        ),
    )


def rows_stamps(state: object, where: str, *archives: str) -> dict[str, str] | None:
    """`static_generations` for the envelope `where` serves: for each of `archives`, the stamp
    of the generation the rows in that answer were decoded under (item 81), never the newest, so
    a page first sees a new stamp on the poll whose rows are new. An archive with no rows'
    generation recorded, or whose stamp cannot be made, is left out; None where all are, and the
    field is then left off the wire. READ WITH THE ROWS, in one step of the loop: a poll writes
    the two together (note_rows)."""
    rows = _rows(state)
    named = {}
    for archive in archives:
        # Named apart where the envelope serves several, so a fault is logged once for each.
        of = where if len(archives) == 1 else f"{where} ({archive})"
        value = generation_stamp(of, rows.get(archive))
        if value is not None:
            named[archive] = value
    return named or None


def board_stamps(
    state: object, where: str, archive: str, board: Board[Any]
) -> dict[str, str] | None:
    """`static_generations` for one station's board (item 82), and what a `g` is judged against
    (cache.refuse_a_stale_board): the stamp of the ONE generation the board is answered from,
    the rows' own or, for a station only the live one names, the live one. None where no rows'
    generation is recorded for the archive: a board that serves what is held under no generation
    has none for a `g` to be stale against."""
    if _rows(state).get(archive) is None:
        return None
    value = generation_stamp(where, board.generation)
    return {archive: value} if value is not None else None


# ---------------------------------------------------------------------------
# The derived statuses
# ---------------------------------------------------------------------------


def static_status(state: object, group: str) -> str:
    """A warmup group's state, by its stored string's name (GROUPS): `ready` exactly when a
    generation of the group is held, else `failed` where the cold start's last attempt
    failed, else `loading`."""
    held = _held(state)
    if any(held.get(archive) is not None for archive in GROUPS[group]):
        return "ready"
    return "failed" if getattr(state, group, None) == "failed" else "loading"


# ---------------------------------------------------------------------------
# The one assignment
# ---------------------------------------------------------------------------


def assign(app: FastAPI, *generations: Generation, now: float) -> tuple[Generation, ...]:
    """Make each of `generations` the one readers hold for its archive: ONE statement, with
    promoted_at the wall-clock instant of it and nothing assigned beside it. The two
    railroads of one load are handed in together, so no reader can find one without the
    other. Returns them as assigned, for the refresh worker's record of the assignment.

    A REPLACEMENT ENDS THE POLL LOOP'S SLEEP (3.1), so the next cycle decodes under the new
    generation at once. A FIRST ASSIGNMENT DOES NOT: these systems' first rows arrive on the
    next cycle, as they always have (NJ Transit's first ends it, static_refresh.assign_njt).
    THE ALERTS POLL'S SLEEP ENDS AT EITHER (wake_the_alerts), where the archive is one whose
    alerts wait for the new stamp."""
    static = getattr(app.state, "static", None)
    if static is None:
        static = {}
        app.state.static = static
    promoted = {
        generation.identity.archive: replace(
            generation, identity=replace(generation.identity, promoted_at=now)
        )
        for generation in generations
    }
    replaces = any(static.get(archive) is not None for archive in promoted)
    static.update(promoted)
    wake = getattr(app.state, "poll_wake", None)
    if replaces and wake is not None:
        wake.set()
    wake_the_alerts(app.state, promoted)
    return tuple(promoted.values())


def wake_the_alerts(state: object, assigned: Iterable[str]) -> None:
    """End the alerts poll's sleep where one of the `assigned` archives is an alert system's
    (STAMPED_ALERT_ARCHIVES), its first assignment as well as a replacement (the design's "Open at
    the build" item 85). From a system's swap or cold start until /api/alerts names the generation
    its tables are on, the page leaves its alerts off its stations (Q24), and /api/alerts names it
    at the next alerts response, which the poll's own cadence can put a minute away. PATH has no
    alerts feed, so its assignment wakes nothing.

    IT SETS A FLAG AND STARTS NOTHING: the poll's one loop reads it where it sleeps
    (pollers._poll_alerts), so no fetch runs beside another. NOR DOES IT MINT: the fetch it starts
    asks NJ Transit with a borrowed token or not at all, never through njt_auth.TokenCache.get
    (item 105), and the scheduled fetches stay at their own seconds (item 111), unless the fetch
    outlasts its feeds' deadline and the margin (item 119)."""
    wake = getattr(state, "alerts_wake", None)
    if wake is not None and not set(STAMPED_ALERT_ARCHIVES.values()).isdisjoint(assigned):
        wake.set()


# ---------------------------------------------------------------------------
# What /api/status says of them
# ---------------------------------------------------------------------------


def archive_entries(state: object, recorded: Mapping[str, dict]) -> dict[str, dict]:
    """static_archives with these five as /api/status serves them: the download fields
    static_shared recorded, with the generation readers hold (3.5, as NJ Transit's entry has
    since Step 1). `generation` is that generation's identity, `last_promoted_at` the instant
    of its assignment, not of the file's rename, and `degraded_members` its own; both of the
    first two are null while none is held. An archive held from a warm cache has an entry
    though nothing was downloaded (4.8), and one neither held nor downloaded has none.

    The refresh's fields are the worker's to add (static_refresh.archive_entries)."""
    entries = dict(recorded)
    for archive in ARCHIVES:
        generation: Generation | None = _held(state).get(archive)
        record = recorded.get(archive)
        if generation is None and record is None:
            continue
        entry = dict(record or {"last_download_error": None, "failed_downloads": 0})
        entry["last_promoted_at"] = generation.identity.promoted_at if generation else None
        entry["generation"] = generation.identity.published() if generation else None
        if generation is not None:
            entry["degraded_members"] = dict(generation.identity.degraded_members)
        entries[archive] = entry
    return entries
