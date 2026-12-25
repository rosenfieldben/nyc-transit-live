"""Download and load the static GTFS for NJ Transit Rail (15a).

The 15a data foundation: NJ Transit's stops, routes, trips and stop_times loaded
into memory, fetched through the token door (njt_auth) so the credentialed path is
exercised from birth rather than landing untested with 15b's realtime work.
Modeled on ferry_static (flat stops, no parent/child split) rather than on
path_static, with the differences this feed forces spelled out below. main.py's
lifespan warms it in the background onto its own app.state fields (njt_static,
njt_stops, ...): NJT stop ids are small integers that collide with MTA, PATH and
ferry ids (84.9% of NJT stop ids already mean something else in one of our other
feeds, and stop_id 112 alone names four different places across them), so they are
never merged into any shared namespace.

WHAT THIS FEED DOES NOT SHIP, probed 2026-08-05 against GTFS_NJT_Rail.zip and
treated as ground truth by the validators below:

  * NO calendar.txt AND NO feed_info.txt. Neither is missing by accident and
    neither is coming: service is expressed as 8,697 ADDITIVE calendar_dates rows
    spanning 2026-07-28 to 2027-05-01. Requiring either member (every other loader
    in this app requires neither, but the contract monitor's staleness check reads
    feed_info everywhere it exists) would reject every valid NJT publication. The
    staleness question therefore has a different answer here; see
    validate_njt_archive's service-date guard.
  * NO wheelchair data anywhere. Not on stops, not on trips. The stop record
    deliberately carries no wheelchair field rather than a hardcoded False, which
    would read downstream as an affirmative "not accessible" that this feed never
    said. Ferry's marker has one because the ferry feed publishes one.
  * NO parent stations and NO location_type VALUES. Both columns are declared in
    the stops.txt header (they were not on 2026-08-05; they are as of the
    2026-09-01 capture) and both are empty on every row, so the feed is still
    172 flat stops with ids 1..176.

WHAT IT SHIPS THAT NOTHING ELSE HERE DOES:

  * route_type=113 on all 12 routes. That is the GTFS EXTENDED route type for
    "Rail Service", and any consumer switch-casing the classic 0-7 basic types
    falls straight through it. Tolerated explicitly in _parse_routes; the repo-wide
    sweep for 0-7 assumptions is recorded in the 15a PR body.
  * route_text_color EMPTY on all 12 routes, so a renderer must have its own
    contrast fallback rather than trusting the feed.
  * Port Jervis has NO route of its own. Its nine stations are served under the
    MAIN (route_id 6) and BERG (route_id 5) ids, with the Port Jervis identity
    living only in trip_headsign. Pascack Valley, by contrast, IS first class:
    route_id 13, PASC. Anything that later groups NJT service by line has to know
    that, which is why the fixture generator pins both cases.
  * route_id overlap with the LIRR is 75%, another reason nothing here shares a
    namespace with another system.

shapes.txt IS PARSED, AND ONLY THE PART THE MAP CAN DRAW (15c decision; 15a
deferred this and said the line-drawing decision would ask for geometry, which is
what happened). It is 10 MB of the 11.1 MB unzipped payload, so it is read under
two bounds rather than loaded whole:

  * ONLY REFERENCED shape_ids. The trips table is parsed first and its shape_ids
    become the filter; a row for any other shape is dropped AT THE ROW, before its
    coordinates are ever converted. Nothing on the map can draw a shape no trip
    references, so reading one would be work that no rider can see.
  * IT STAYS OUT OF _REQUIRED_MEMBERS. A publication that drops shapes.txt still
    serves stations and trains and still reports ready, with an empty routes list.
    Lines are ADDITIVE here: they degrade to nothing, never to a failure.

    THE TWO-MODE RULE REFINES THAT (claude/static-rule-siblings, D3), in the
    direction the subway's route lines took on claude/a02-publication-validation:
    never dark over decoration, and never worse than what riders already have. 15c
    promoted every publication whose geometry could not be drawn, so a damaged
    shapes.txt replaced lines that drew with none for the cache's life. Now the
    member has a gate of its own, validate_njt_geometry, handed to staged_fetch as
    `validate_when_replacing`: a publication whose shapes.txt draws nothing is refused
    when a cache whose own lines draw is there to keep, and otherwise (a cold start,
    which is every deploy, or a cache that is itself without lines) promoted with
    shapes.txt named under degraded_members on /api/status. The cache's verdict is
    asked of this same gate at the cached check, and recorded (the operator's ruling of
    2026-10-16). A publication WITHOUT the member takes the same rule since that ruling,
    the subway's behaviour: 15c called it legitimate, so D3 degraded it in both modes,
    and the rule 15c now refines to is that a publication is promotable when nothing is
    lost. One without shapes.txt over lines that draw loses them.

    THIS IS THIS FEED'S OWN RULE AND NOT AN INHERITED ONE, which is worth stating
    because the obvious citation is backwards. The ferry and PATH loaders both
    REQUIRE shapes.txt ("members the load READS and cannot degrade around"), and
    they are right to: their geometry is the product, and a ferry route with no
    line is a route nobody can see. NJ Transit is the opposite case. Its stations
    and its trains stand on their own, the member is 10 MB of an 11.1 MB payload,
    and rejecting a publication over decoration would trade a working map for a
    prettier one. The parse-time leniency those two loaders DO have (a missing
    routes.txt or stop_times.txt) is a different thing again, about the parser's own
    tests and hand-built zips (their cached checks refuse an archive missing either),
    and conflating the two would misread both.

The dedup that turns a route's shape variants into the polylines a rider sees is
route_geometry's, shared with the railroad builder rather than copied.

REALTIME, FOR THE PHASE THAT FOLLOWS (15b consumes this module, never re-parses
it): the 2026-08-05 probes measured 100% trip_id persistence across 633 survivor
observations and a 112/112 static join, with entity.id equal to the train number
equal to trip_short_name at 745/745. So NJT needs no identity matcher: trip_id is
the join key and trip_short_name is the second one. That is why the trips index
below carries short_name as a first-class field.
"""

from __future__ import annotations

import asyncio
import csv
import io
import logging
import re
import time
import zipfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import IO

import env_seams
import njt_auth
import route_geometry
import static_shared
from feeds.shared import NYC_TZ
from static_routes import fold_stop_routes
from static_shared import (
    DOWNLOAD_DEADLINE_S,
    UNREADABLE_AT_LOAD,
    ArchiveIdentity,
    StaticValidationError,
    cache_is_fresh,
    cached_archive_draws,
    cached_archive_is_usable,
    parse_member,
    read_or_refuse,
    require_decoration,
    require_members,
    require_parsed,
    staged_fetch,
    validate_archive,
)

logger = logging.getLogger(__name__)

DATA_DIR = env_seams.directory("DATA_DIR", "data")
_STATIC_DIR = DATA_DIR / "gtfs_static"

# Verified 2026-08-05: POST multipart/form-data with a token form field, 200,
# ~3.3 MB zipped / 11.1 MB unzipped, 7 tables. Answered in 428 ms overnight and
# 8.9 s at peak, which is why the transfer deadline stays generous. Overridable
# (C6), used whole: the seam changes WIRING, never behavior, so the loader still
# mints and POSTs against a simulator exactly as it does against NJ Transit.
NJT_STATIC_URL = env_seams.url(
    "NJT_STATIC_URL", "https://raildata.njtransit.com/api/GTFSRT/getGTFS"
)
NJT_STATIC_ZIP = _STATIC_DIR / "gtfs_njt.zip"

# Re-download when the cached copy is older than this, the same policy as PATH,
# the ferry and the railroads. NJ Transit republishes on schedule changes, and the
# service-date guard below is the thing that actually notices an expired feed;
# this is just the ordinary refresh cadence.
MAX_AGE_DAYS = 30

# Members the NJT load READS and cannot degrade around.
#
# calendar.txt and feed_info.txt are ABSENT BY DESIGN in this feed (see the module
# docstring) and requiring either would reject every valid publication. shapes.txt
# is present upstream and, since 15c, parsed, but it is STILL NOT REQUIRED: route
# lines are additive, so a publication that dropped it is promoted when nothing is
# lost (no cache, or a cache whose lines do not draw) and serves stations and trains
# with an empty routes list and shapes.txt named degraded; over a cache whose lines
# draw it is refused (the two-mode rule, which refines 15c). Note that the ferry and PATH loaders
# REQUIRE their shapes.txt and this one deliberately does not; the module docstring
# says why the two feeds differ rather than leaving the divergence to look like an
# oversight. Its gate is validate_njt_geometry, with the two-mode rule (D3).
_REQUIRED_MEMBERS = (
    "agency.txt",
    "routes.txt",
    "trips.txt",
    "stops.txt",
    "stop_times.txt",
    "calendar_dates.txt",
)

# GTFS calendar_dates exception_type for ADDED service. Only added rows extend the
# feed's service span: a removal row says a service does NOT run that day, so
# folding removals into the span could let a feed whose real service ended in
# March look current because someone published a cancellation for December.
_SERVICE_ADDED = "1"

# ACRONYMS THE PUBLICATION SPELLS IN CAPITALS, which display_name keeps upper. Each
# is a whole letter run in a real stop name or headsign of the 2026-11-06 capture:
# PORT IMPERIAL HBLR STATION, MLK DRIVE LIGHT RAIL STATION, MSU, MIDDLETOWN NJ,
# NJPAC/CENTRE STREET LIGHT RAIL STATION, MIDDLETOWN NY, 30TH ST. PHL. and WAYNE/ROUTE
# 23 TRANSIT CENTER [RR]. None is a guess: a token the feed never prints would be a
# rule no published name can test.
_DISPLAY_ACRONYMS = frozenset({"HBLR", "MLK", "MSU", "NJ", "NJPAC", "NY", "PHL", "RR"})
_LETTER_RUN = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*")


def display_name(value: str | None) -> str | None:
    """A stop name or trip headsign as a rider should see it: the publisher's words
    in the publisher's order, with an all-caps string given ordinary case.

    THE PUBLICATION UPPER-CASED EVERY NAME between contract monitor runs #425 and
    #426 (2026-11-02/03). All 229 stop names and all 38 trip headsigns of the
    2026-11-06 capture are capitals, while every other system on the map is mixed
    case. Of the 164 stations of the committed 2026-09-01 fixture, joined by
    stop_code, 133 differ only by case and 31 were reworded. THE RULE IS CASE ONLY:
    rewording is the publisher's call, so "PRINCETON JCT." becomes "Princeton Jct."
    and never "Princeton Junction". Restoring an old wording would be inventing a
    name the feed no longer publishes.

    WHY CASE MATTERS: these strings reach riders unchanged, on map labels, popups,
    boards, station search, aria-labels and the arrivals spoken through
    #stations-announce, and no stylesheet transforms them. All-caps labels shout
    beside every other system, and a screen reader may spell a short all-caps token
    letter by letter. That is exactly why the real acronyms (_DISPLAY_ACRONYMS) stay
    upper: MSU and NJ are meant to be read as letters, and JCT and CTR are not.

    THE RULE, per word: an acronym stays upper; a word directly after a digit is an
    ordinal suffix and goes lower ("30TH" is "30th", "2ND" is "2nd"); every other
    word is Capitalised. A word is a maximal run of letters, an accented capital
    counting like any other, with any apostrophe inside it kept in the word, so an
    upper-cased "NEWARK INT'L AIRPORT" would be "Newark Int'l Airport" and never
    "Int'L" (the 2026-11-06 publication has no apostrophe; the 2026-09-01 capture
    spelled that station "Newark Int'l Airport"). Digits, spaces and other
    punctuation are untouched, so "WAYNE/ROUTE 23 TRANSIT CENTER [RR]" is
    "Wayne/Route 23 Transit Center [RR]" and "SALISBURY MILLS-CORNWALL" is
    "Salisbury Mills-Cornwall".

    A STRING WITH ANY LOWERCASE LETTER IS RETURNED UNCHANGED. A publication that
    already chose its case is left alone byte for byte: every name and headsign of the
    2026-09-01 fixture passes through as committed, so the goldens built on it hold,
    and a case the publisher chose (the small l of the fixture's "Newark Int'l
    Airport", or an inner capital such as a hypothetical "MetroPark") is never
    flattened by a rule written for capitals. A return to mixed case needs no change
    here.

    IT RUNS INSIDE THE SHARED PARSER (_parse_stops, _parse_trips), so the contract
    monitor, which parses through this same code, sees the names the map does. That
    cannot hide drift: what #426 caught was a different station under the id
    (NORTH ELIZABETH at 109), and no case rule turns one station into another.

    Blank or None is None, which is what both parsers returned for a blank field
    before this existed.
    """
    text = (value or "").strip()
    if not text:
        return None
    if any(ch.islower() for ch in text):
        return text

    def recase(match: re.Match[str]) -> str:
        word = match.group(0)
        if word in _DISPLAY_ACRONYMS:
            return word
        before = text[match.start() - 1] if match.start() else ""
        if before.isascii() and before.isdigit():
            return word.lower()
        return word.capitalize()

    return _LETTER_RUN.sub(recase, text)


def _parse_stops(raw: IO[bytes]) -> dict[str, dict]:
    """stops.txt -> stop_id -> {id, name, lat, lon}.

    FLAT, like the ferry and unlike PATH: this feed declares location_type and
    parent_station in its stops.txt header and leaves both EMPTY on every row (164 of
    164 in the trimmed 2026-09-01 capture, the publication's own 172 of 172; the
    columns were absent altogether in the 2026-08-05 probe), so every row with a
    usable id and coordinate is a marker.
    Rows with a blank stop_id or a missing/malformed coordinate are skipped;
    first-writer-wins on a duplicate stop_id. The name goes through display_name, so
    the all-caps names published since #426 (2026-11-03) reach riders in ordinary
    case and a mixed-case name is kept exactly as published.

    THE ONE THING NOT ASSUMED, because the cost of being wrong is visible to riders:
    a row whose location_type is anything but blank or "0" is NOT a boardable stop.
    location_type 1 is a parent station, 2 an entrance, 3 a generic node, 4 a
    boarding area, and none of them is a place a train calls at. This feed publishes
    none of them today, so the filter is inert; if it ever does, the alternative is
    that /api/njt-stops sprouts a station pin and a street-entrance pin a few metres
    from the platform that actually carries the routes, which is precisely the
    silently-wrong map this codebase keeps removing. Skipping them is right whatever
    the feed does, and it costs one comparison.

    What the filter deliberately does NOT do is invent a parent/child fold. If
    parent stations ever appear, the marker set should probably become the parents
    (the subway and PATH shape) and that is a design decision for a human, not
    something to infer at parse time. The contract monitor watches for exactly that
    shape change so the decision is prompted rather than discovered.

    NO WHEELCHAIR FIELD, deliberately. The ferry marker carries one because the
    ferry feed publishes wheelchair_boarding; NJ Transit's carries no accessibility
    data at all, and a hardcoded False would be indistinguishable downstream from
    an affirmative "this station is not accessible", which the feed never says.
    Absence is the honest answer, so the key is absent.
    """
    stops: dict[str, dict] = {}
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        stop_id = (row.get("stop_id") or "").strip()
        if not stop_id or stop_id in stops:
            continue
        if (row.get("location_type") or "").strip() not in ("", "0"):
            continue  # not a boardable stop; see the docstring
        try:
            lat = float(row.get("stop_lat") or "")
            lon = float(row.get("stop_lon") or "")
        except ValueError:
            continue
        stops[stop_id] = {
            "id": stop_id,
            "name": display_name(row.get("stop_name")),
            "lat": lat,
            "lon": lon,
        }
    return stops


def _parse_routes(raw: IO[bytes]) -> dict[str, dict]:
    """routes.txt -> route_id -> {long_name, short_name, color, text_color, type}.

    ROUTE_TYPE 113 IS TOLERATED EXPLICITLY and passed through as a string. All 12
    NJT routes carry it: it is the GTFS EXTENDED type for "Rail Service", not one
    of the classic 0-7 basic types, so anything that switch-cases 0-7 falls through
    it. This parser deliberately does not validate, map, or normalize the value; it
    carries it so a later consumer can see what the feed actually said rather than
    inferring rail from a value it never checked. Rows with no route_id are
    skipped; first-writer-wins on a duplicate.

    text_color is read like PATH's and the ferry's, and is EMPTY on all 12 NJT
    routes as of the 2026-08-05 probe. It stays None rather than being defaulted to
    a contrast colour here: picking the readable foreground is a rendering
    decision, and inventing one in the parser would hide that the feed said
    nothing.
    """
    routes: dict[str, dict] = {}
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        route_id = (row.get("route_id") or "").strip()
        if not route_id or route_id in routes:
            continue
        routes[route_id] = {
            "long_name": (row.get("route_long_name") or "").strip() or None,
            "short_name": (row.get("route_short_name") or "").strip() or None,
            "color": (row.get("route_color") or "").strip() or None,
            "text_color": (row.get("route_text_color") or "").strip() or None,
            "type": (row.get("route_type") or "").strip() or None,
        }
    return routes


def _parse_trips(raw: IO[bytes]) -> dict[str, dict]:
    """trips.txt -> trip_id -> {route_id, direction_id, service_id, headsign,
    short_name, shape_id}, each a stripped string or None when blank. Rows with no
    trip_id are skipped; first-writer-wins on a duplicate trip_id. The headsign goes
    through display_name, like a stop name, because riders read and hear it too and
    all 38 in the 2026-11-06 capture are capitals.

    shape_id IS THE ONLY LINK BETWEEN A ROUTE AND ITS GEOMETRY in this feed (15c).
    NJT shape_ids are opaque integers that encode no route, so the route a shape
    belongs to can only be learned from the trips that reference it, and this field
    is also the filter that bounds the 10 MB shapes.txt parse to the shapes some
    trip actually uses. Carried as published, including blank, which
    route_geometry.shape_ids_by_route treats as "this trip contributes no shape".

    short_name IS THE TRAIN NUMBER, and it is 15b's second join key. The
    2026-08-05 probes measured entity.id == the train number == trip_short_name at
    745 of 745 observations, alongside 100% trip_id persistence across 633 survivor
    observations. So NJT needs no identity matcher (unlike PATH, whose bridge feed
    churns every id): a realtime entity joins here by trip_id, and short_name
    confirms it. Both are carried rather than derived.

    headsign matters more here than in any other feed we load, and not for display:
    PORT JERVIS HAS NO ROUTE OF ITS OWN. Its nine stations are served under the
    MAIN (6) and BERG (5) route ids, and the only place the Port Jervis identity
    appears anywhere in this feed is trip_headsign. Anything that later groups NJT
    service by line has to read it from here.
    """
    trips: dict[str, dict] = {}
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        trip_id = (row.get("trip_id") or "").strip()
        if not trip_id or trip_id in trips:
            continue
        trips[trip_id] = {
            "route_id": (row.get("route_id") or "").strip() or None,
            "direction_id": (row.get("direction_id") or "").strip() or None,
            "service_id": (row.get("service_id") or "").strip() or None,
            "headsign": display_name(row.get("trip_headsign")),
            "short_name": (row.get("trip_short_name") or "").strip() or None,
            "shape_id": (row.get("shape_id") or "").strip() or None,
        }
    return trips


def _parse_shapes(raw: IO[bytes], wanted: set[str]) -> dict[str, list]:
    """shapes.txt -> shape_id -> [[lat, lon], ...] ordered by shape_pt_sequence,
    for the shape_ids in `wanted` and NO OTHERS.

    THE FILTER IS THE POINT, not an optimisation detail. This member is 10 MB of
    the 11.1 MB unzipped payload and the map can only draw a shape some trip
    references, so `wanted` (the shape_ids the already-parsed trips carry) bounds
    the parse to what a rider can see. The test is made FIRST, on the raw
    shape_id string, so a row for an unwanted shape costs one dict lookup and is
    dropped before its three coordinates are ever converted to numbers.

    An EMPTY `wanted` therefore reads every row and keeps nothing, which is the
    honest answer for a publication whose trips carry no shape_ids at all: there
    is no geometry to draw, and the caller emits an empty routes list.

    Coordinates are rounded to route_geometry.COORD_PRECISION decimals (~1 m),
    matching the subway, bus and railroad shape rounding, so the frontend's glide
    index sees one precision across every system. The constant is shared with the
    fixture trim rather than spelled here, because the two rounding the same points
    differently is a defect that hides until a golden compares them.

    Rows with a blank shape_id or a malformed point are skipped: this member is
    optional, and one bad row must not cost the whole publication its lines.
    """
    raw_points: dict[str, list] = defaultdict(list)
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        shape_id = (row.get("shape_id") or "").strip()
        if not shape_id or shape_id not in wanted:
            continue
        try:
            # Build the point first; a malformed row must not create an empty
            # shape entry via the defaultdict before the append. Same ordering
            # rule (and the same reason) as railroad_static._parse_shapes.
            point = (
                int(row["shape_pt_sequence"]),
                round(float(row["shape_pt_lat"]), route_geometry.COORD_PRECISION),
                round(float(row["shape_pt_lon"]), route_geometry.COORD_PRECISION),
            )
        except (KeyError, ValueError, TypeError):
            continue  # malformed point row
        raw_points[shape_id].append(point)
    shapes: dict[str, list] = {}
    for shape_id, points in raw_points.items():
        points.sort()  # by shape_pt_sequence
        shapes[shape_id] = [[lat, lon] for (_seq, lat, lon) in points]
    return shapes


def gtfs_seconds(value: str) -> int | None:
    """ "HH:MM:SS" after service-day midnight, as seconds, or None when unusable.

    HOURS MAY EXCEED 24 and routinely do: a train departing 00:40 on the day after
    its service day is published as "24:40:00", which is why this returns seconds
    since service-day midnight rather than a time of day. Converting to a wall
    clock needs the service date, which lives in calendar_dates, so that join stays
    the caller's business and this stays a pure lexical parse.
    """
    parts = (value or "").strip().split(":")
    if len(parts) != 3:
        return None
    try:
        hours, minutes, seconds = (int(part) for part in parts)
    except ValueError:
        return None
    if minutes < 0 or seconds < 0 or hours < 0:
        return None
    return hours * 3600 + minutes * 60 + seconds


def _parse_stop_times(raw: IO[bytes]) -> dict[str, list[dict]]:
    """stop_times.txt -> trip_id -> [{stop_id, seq, arrival, departure}] ordered by
    stop_sequence.

    RICHER THAN THE OTHER LOADERS' stop_times parsers, which keep only the stop
    ids, because 15a owes the panel era a scheduled arrivals index and that needs
    times. arrival and departure are seconds after service-day midnight (see
    gtfs_seconds) or None when the feed leaves them blank, which it does at some
    intermediate stops.

    Rows with a blank trip_id/stop_id or a non-integer stop_sequence are skipped;
    a duplicate (trip, sequence) keeps the first row seen, matching the
    first-writer-wins discipline of every other parser here.
    """
    raw_seqs: dict[str, dict[int, dict]] = defaultdict(dict)
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        trip_id = (row.get("trip_id") or "").strip()
        stop_id = (row.get("stop_id") or "").strip()
        if not trip_id or not stop_id:
            continue
        try:
            seq = int((row.get("stop_sequence") or "").strip())
        except ValueError:
            continue
        raw_seqs[trip_id].setdefault(
            seq,
            {
                "stop_id": stop_id,
                "seq": seq,
                "arrival": gtfs_seconds(row.get("arrival_time") or ""),
                "departure": gtfs_seconds(row.get("departure_time") or ""),
            },
        )
    return {
        trip_id: [call for _seq, call in sorted(seqs.items())] for trip_id, seqs in raw_seqs.items()
    }


def _service_day(value: str) -> str | None:
    """A GTFS YYYYMMDD date, or None when the value is not one.

    EIGHT DIGITS IS NOT A DATE, and the difference decides whether this feed's only
    staleness check works. The guard below compares dates as zero-padded strings,
    which is exact for real dates and meaningless for impossible ones: "20261301"
    (month 13) sorts above every real date in 2026, so a single such row anywhere in
    an 8,697-row table would make a fully expired schedule look like one running
    into next year. The monitor cannot cover for it either, because it downgrades an
    unparseable date to WARN and a WARN never fails a run.

    So the date is really parsed, and a value that is not a calendar day is dropped
    exactly like a malformed coordinate is dropped in _parse_stops: the row simply
    does not contribute a service day, the max falls back to a real date (or to
    None, which already raises), and the guard keeps meaning what it says.
    """
    text = (value or "").strip()
    if len(text) != 8 or not text.isdigit():
        return None
    try:
        datetime.strptime(text, "%Y%m%d")
    except ValueError:
        return None
    return text


def _parse_calendar(raw: IO[bytes]) -> str | None:
    """calendar.txt -> the latest end_date over all services, or None.

    THIS FEED SHIPS NO calendar.txt (probed 2026-08-05), which is why
    calendar_dates.txt is the whole schedule and why the service-date guard reads
    it. This parser exists for the publication that stops being true.

    WITHOUT IT, a feed that adopted the ordinary GTFS shape would be MISDIAGNOSED
    rather than merely unsupported, and that is the reason to write it now rather
    than when it happens. Three measured variants, all against a calendar.txt
    running to 2027-12-31: a calendar_dates holding only removals is rejected as
    "schedules no service days"; a conventional exception-style calendar_dates
    whose few additive rows are all in the past is rejected as "the schedule has
    expired"; and one with a single near-future addition is ACCEPTED while
    publishing that addition as the feed's end date, so /api/status, the warmup log
    and the monitor's band all report a number 15 months early and the guard starts
    rejecting a perfectly good feed on that day. Every one of those is a wrong
    answer with a confident message, which is worse than an unsupported feed.

    Folding end_date into the span fixes all three at once and asks nothing of a
    feed that never grows the member. A row with no usable end_date contributes
    nothing; a table of them leaves the span exactly where calendar_dates put it.
    """
    latest: str | None = None
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        end = _service_day(row.get("end_date") or "")
        if end is not None and (latest is None or end > latest):
            latest = end
    return latest


def _parse_calendar_dates(raw: IO[bytes]) -> dict[str, set[str]]:
    """calendar_dates.txt -> service_id -> {YYYYMMDD} of ADDED service days.

    THIS FEED HAS NO calendar.txt, so this table is not the exception list it is in
    a normal GTFS feed: it is the WHOLE schedule. 8,697 additive rows spanning
    2026-07-28 to 2027-05-01 as of the 2026-08-05 probe.

    Only exception_type=1 (added) rows are kept, and that is a correctness choice
    rather than tidiness: a removal row says a service does NOT run on a day, so
    counting one toward the feed's service span would let a feed whose real service
    ended in March pass the staleness guard on the strength of a cancellation
    published for December. Rows with a blank service_id or a date that is not a
    real calendar day are skipped (see _service_day), so neither a malformed row nor
    an impossible one can become a fake service day.
    """
    dates: dict[str, set[str]] = defaultdict(set)
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        service_id = (row.get("service_id") or "").strip()
        exception = (row.get("exception_type") or "").strip()
        if not service_id or exception != _SERVICE_ADDED:
            continue
        date = _service_day(row.get("date") or "")
        if date is None:
            continue
        dates[service_id].add(date)
    return dict(dates)


def latest_service_date(calendar_dates: dict[str, set[str]]) -> str | None:
    """The last day this publication schedules any service, as YYYYMMDD, or None
    when it schedules none at all. Pure, so the validator, the warmup log and the
    contract monitor all read the same number from the same code."""
    latest = max((max(days) for days in calendar_dates.values() if days), default=None)
    return latest


_SERVICE_REMOVED = "2"
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _parse_calendar_removals(raw: IO[bytes]) -> dict[str, set[str]]:
    """calendar_dates.txt -> service_id -> {YYYYMMDD} of REMOVED service days, the rows
    _parse_calendar_dates leaves out. Read only to say whether a calendar.txt service runs on
    a day (ServiceCalendar), which a removal can cancel; the service span never reads them."""
    dates: dict[str, set[str]] = defaultdict(set)
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        service_id = (row.get("service_id") or "").strip()
        exception = (row.get("exception_type") or "").strip()
        if not service_id or exception != _SERVICE_REMOVED:
            continue
        date = _service_day(row.get("date") or "")
        if date is not None:
            dates[service_id].add(date)
    return dict(dates)


def _parse_calendar_weeks(raw: IO[bytes]) -> dict[str, tuple[str, str, tuple[bool, ...]]]:
    """calendar.txt -> service_id -> (start_date, end_date, Monday to Sunday). A row with a
    start or end that is not a real calendar day contributes nothing, as _parse_calendar's
    end dates do not (_service_day)."""
    weeks: dict[str, tuple[str, str, tuple[bool, ...]]] = {}
    reader = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    for row in reader:
        service_id = (row.get("service_id") or "").strip()
        start = _service_day(row.get("start_date") or "")
        end = _service_day(row.get("end_date") or "")
        if not service_id or start is None or end is None:
            continue
        weeks[service_id] = (
            start,
            end,
            tuple((row.get(day) or "").strip() == "1" for day in _WEEKDAYS),
        )
    return weeks


@dataclass(frozen=True)
class ServiceCalendar:
    """Which days a publication's trips run on, kept with its generation so a later refresh
    can ask it of the live one (the design's Q12 (a): a refresh refuses a candidate that
    schedules no service on today's Eastern date while the live generation does).

    ONLY SERVICES SOME TRIP REFERENCES (Claude's pass on PR #163, change 2). A service_id
    whose days no trip runs on schedules no train, and counted, one calendar_dates row for
    today under a service_id no trip uses made a candidate with no train today look like
    one with service. service_calendar() is given the trips' services and keeps only
    theirs, so `added` and `weekly` hold nothing else, on the live side as on the
    candidate's. A trips.txt row counts whether or not stop_times.txt gives it a call, as
    the rule reads ("some trip references"), and a trip with no service_id references none.

    BOTH GTFS SHAPES, for service_span's reason. NJ Transit ships no calendar.txt, so today
    `added` is the whole answer; a publication that adopted the ordinary shape would
    otherwise run on no day this could name, and every such candidate would be refused.
    Kept compact rather than as the parse: the day set and each weekly pattern with its own
    removals, not the 8,000-row table (Q14 drops the parse).
    """

    added: frozenset[str]
    weekly: tuple[tuple[str, str, tuple[bool, ...], frozenset[str]], ...]

    def runs_on(self, day: str) -> bool:
        """Whether any service runs on `day`, a YYYYMMDD date."""
        if day in self.added:
            return True
        if not self.weekly:
            return False
        weekday = datetime.strptime(day, "%Y%m%d").weekday()
        return any(
            start <= day <= end and days[weekday] and day not in removed
            for start, end, days, removed in self.weekly
        )

    def first_day(self) -> str | None:
        """The first day a trip's service is scheduled: the generation's `service_from`, the
        first day runs_on() answers yes for. For a weekly pattern that is the first day of
        its range on one of its weekdays and not among its removals, not its start_date."""
        days = list(self.added)
        for start, end, flags, removed in self.weekly:
            if not any(flags):
                # A PATTERN ON NO WEEKDAY RUNS ON NO DAY, the ordinary shape of a
                # calendar.txt row whose days are all in calendar_dates: walked, a range to
                # 99991231 took about 7 s and then raised OverflowError past the calendar's
                # last day, failing every build of the publication (found beside change 4
                # of Claude's pass on PR #163).
                continue
            # By ordinal, which ends at the range's last day and never steps past it. With a
            # weekday flagged, the walk ends within a week of each removed day.
            for ordinal in range(
                datetime.strptime(start, "%Y%m%d").toordinal(),
                datetime.strptime(end, "%Y%m%d").toordinal() + 1,
            ):
                day = datetime.fromordinal(ordinal)
                # Written out, not strftime: glibc's %Y does not pad a year below 1000, so on
                # Linux year 1 read "10107" where the feed writes "00010107" (CI, 37818a4).
                stamp = f"{day.year:04d}{day.month:02d}{day.day:02d}"
                if flags[day.weekday()] and stamp not in removed:
                    days.append(stamp)
                    break
        return min(days, default=None)


def decorative_failure(raw: bytes) -> str | None:
    """The member the decorative gate, validate_njt_geometry, fails on when it runs ALONE on
    `raw`, the bytes in memory, or None when it passes: "archive" for a failure that names
    none, as refresh_gates keys degraded members. The always-gate and the framing refusals
    do not run, so bytes after the archive's end change nothing here (Claude's confirmation
    of PR #163: F1's arm (c), static_refresh.reads_unchanged)."""
    try:
        validate_archive(io.BytesIO(raw), validate_njt_geometry)
    except StaticValidationError as exc:
        return exc.member or "archive"
    return None


def trip_services(trips: dict[str, dict]) -> frozenset[str]:
    """The service_ids the trips reference (`trips` as _parse_trips returns it, so a
    repeated trip_id counts with its first row, as the generation holds it)."""
    return frozenset(trip["service_id"] for trip in trips.values() if trip.get("service_id"))


def service_calendar(zf: zipfile.ZipFile, services: frozenset[str]) -> ServiceCalendar:
    """The archive's ServiceCalendar over `services`, the service_ids some trip references
    (trip_services), through read_or_refuse as service_span reads the same members, so a
    member that cannot be read is refused under its own name."""
    added = read_or_refuse(
        lambda: parse_member(zf, "calendar_dates.txt", _parse_calendar_dates),
        "calendar_dates.txt",
    )
    removed = read_or_refuse(
        lambda: parse_member(zf, "calendar_dates.txt", _parse_calendar_removals),
        "calendar_dates.txt",
    )
    weeks: dict[str, tuple[str, str, tuple[bool, ...]]] = {}
    if "calendar.txt" in zf.namelist():
        weeks = read_or_refuse(
            lambda: parse_member(zf, "calendar.txt", _parse_calendar_weeks), "calendar.txt"
        )
    return ServiceCalendar(
        added=frozenset(
            day for service_id, days in added.items() if service_id in services for day in days
        ),
        weekly=tuple(
            (start, end, days, frozenset(removed.get(service_id, ())))
            for service_id, (start, end, days) in sorted(weeks.items())
            if service_id in services
        ),
    )


def no_service_today(live: ServiceCalendar, candidate: ServiceCalendar, today: str) -> str | None:
    """Q12 (a)'s refusal, or None: a candidate that runs no train on `today`, a YYYYMMDD
    Eastern date, while the live generation does. Pure, so the gates and the assignment's
    second look (static_refresh.check_njt) judge by one rule."""
    if live.runs_on(today) and not candidate.runs_on(today):
        return f"schedules no service today ({today}), where the schedule serving does"
    return None


def _today(now: float | None = None) -> str:
    """Today in New York, as YYYYMMDD.

    NEW YORK, NOT UTC, and the difference is a real off-by-one rather than
    pedantry. A GTFS service date is a local calendar day at the agency, and for
    five hours every evening (four under EDT) the UTC date is already tomorrow. A
    guard reading UTC would declare a feed whose last service day is today expired
    at 20:00 local, on the last evening it is actually serving trains. The clock is
    injectable so the boundary case (max == today, exactly) is testable without
    waiting for midnight.
    """
    stamp = time.time() if now is None else now
    return datetime.fromtimestamp(stamp, NYC_TZ).strftime("%Y%m%d")


def service_day(now: float) -> str:
    """The Eastern date at `now`, as YYYYMMDD: the day Q12 (a) is judged on (_today's
    rule, with the instant always given)."""
    return _today(now)


def validate_njt_archive(zf: zipfile.ZipFile, *, now: float | None = None) -> None:
    """The first stage of validate_njt_publication. Raises StaticValidationError.

    It used to be the cached check on its own (the "light" validator); since
    claude/static-rule-siblings (D2) the cached check runs the whole publication gate,
    and this is its first half: three gates, in the order a failure is most useful to
    read.

    1. REQUIRED MEMBERS. Presence only, and the LIST is the interesting part:
       calendar.txt and feed_info.txt are not on it, because this feed ships
       neither and requiring either would reject every valid publication (see the
       module docstring). shapes.txt is not on it either, and since 15c that is no
       longer because nothing parses it: it IS parsed, and it stays off this list
       because route lines are additive and a publication without them is still
       fully servable. Rejecting one here would take the stations and the trains
       down with the geometry. Its own gate, validate_njt_geometry, refuses only
       when lines that draw are there to keep (the two-mode rule, D3).

    2. NONEMPTY THROUGH THE LOADER'S OWN PARSERS, the finding-4 rule this loader
       gets from birth rather than growing later like the other four did. A
       headers-only stops.txt is structurally perfect and parses cleanly to
       nothing; promoting that reaches "ready" with an empty map and nothing
       retrying. Three tables are gated here rather than only stops: a feed with
       stops and no trips places markers that can never carry a train, which is the
       same silent lie one table over.

       stop_times.txt IS GATED IN THE SECOND HALF, validate_njt_publication, which
       parses it in full. That split used to be the point: this half alone was the
       cached check, run on every load, and the expensive table was paid for once per
       download. It is why a cache that rotted in stop_times.txt was "usable" and then
       failed every load, the case the ledger's live list carried until D2 made the
       cached check the whole gate. (An earlier draft gated all four tables here,
       which quietly made the two validators equivalent: the publication gate's extra
       parse became unreachable, and the test that claimed to pin it could not fail.)

    3. THE SERVICE-DATE GUARD, this feed's staleness truth. Every other loader in
       this app can defer staleness to the contract monitor's feed_info reader;
       there is NO feed_info.txt here, so there is no feed_end_date to check and the
       question has to be answered from the schedule itself. The span is the later
       of calendar.txt's end_date (absent today, folded in for the publication that
       changes that; see _parse_calendar) and the latest ADDED calendar_dates day.
       The rule: that span must reach today or later, in New York local time. A
       publication whose service has entirely expired schedules nothing for today or
       any day after, so it cannot be served from, and accepting one would replace a
       working archive with a dead calendar.

       THE VALIDATOR DRAWS THE HARD LINE, THE MONITOR BANDS THE APPROACH. This
       raises only when the feed leads today by NOTHING; the contract monitor
       WARNs while the lead is under 30 days, so a human sees the edge coming long
       before this gate fires. Splitting it that way is deliberate: a validator
       that rejected an almost-expired feed would drop a system that is still
       serving correct trains today, which is a worse outcome than the warning.

    `now` is injected so the boundary (latest == today, which PASSES) is testable.
    """
    require_members(zf, _REQUIRED_MEMBERS)
    require_parsed(lambda: parse_member(zf, "stops.txt", _parse_stops), "stops.txt", "stops")
    require_parsed(lambda: parse_member(zf, "routes.txt", _parse_routes), "routes.txt", "routes")
    require_parsed(lambda: parse_member(zf, "trips.txt", _parse_trips), "trips.txt", "trips")
    latest = service_span(zf)
    if latest is None:
        raise StaticValidationError("calendar_dates.txt schedules no service days")
    expired = schedule_expired(latest, _today(now))
    if expired is not None:
        raise StaticValidationError(expired)


def schedule_expired(latest: str, today: str) -> str | None:
    """The service-date guard's refusal, or None: a publication whose last service day,
    `latest`, is before `today`, both YYYYMMDD. Pure, so the always-gate and a refresh's
    second look at the assignment (static_refresh.check_njt) judge by one rule.

    String comparison is exact for zero-padded YYYYMMDD and needs no date arithmetic, and
    _service_day has already dropped anything that is not a real calendar day, so an
    impossible value cannot sort its way past this."""
    if latest < today:
        return f"service ended {latest}, before today ({today}); the schedule has expired"
    return None


def service_span(zf: zipfile.ZipFile) -> str | None:
    """The last day this archive schedules any service, as YYYYMMDD, or None.

    The later of calendar.txt's end_date and the latest added calendar_dates day.
    calendar.txt is absent from this feed today, so in practice this is the
    calendar_dates answer; reading both is what keeps a publication that adopts the
    ordinary GTFS shape from being confidently misdiagnosed rather than merely
    unsupported (see _parse_calendar for the three measured variants).

    PUBLIC because the contract monitor bands this same span (check_njt_static): a
    span of its own, read from calendar_dates alone, would FAIL a publication that
    adopts calendar.txt while the app served it (the review of
    claude/static-rule-siblings).
    """
    # Through read_or_refuse rather than require_parsed: emptiness is not the question
    # here (the guard below needs the parsed value), but a read that fails is refused
    # with the same classes, under the member's own name. It used to catch the decode
    # and CSV errors only, as "the service calendar is not readable as CSV", and leave
    # a damaged stream to validate_archive's broad catch, which names no member.
    calendar_dates = read_or_refuse(
        lambda: parse_member(zf, "calendar_dates.txt", _parse_calendar_dates),
        "calendar_dates.txt",
    )
    # Present-or-absent rather than required: this feed ships no calendar.txt, and
    # _REQUIRED_MEMBERS deliberately does not ask for one.
    calendar_end = None
    if "calendar.txt" in zf.namelist():
        calendar_end = read_or_refuse(
            lambda: parse_member(zf, "calendar.txt", _parse_calendar), "calendar.txt"
        )
    latest = latest_service_date(calendar_dates)
    if calendar_end is not None and (latest is None or calendar_end > latest):
        return calendar_end
    return latest


def validate_njt_publication(zf: zipfile.ZipFile, *, now: float | None = None) -> None:
    """THE GATE: a new archive must pass it before it may replace the cached one, and
    the cached one must pass it to be served (claude/static-rule-siblings, D2).

    This runs the REAL parse of every table the load reads and requires, so an archive
    that would fail the load can never be promoted over a working one, and a cache that
    rotted where the load reads is treated as absent and re-downloaded rather than
    failing every load until MAX_AGE_DAYS. A publication with clean stops, routes and
    trips but an undecodable byte in stop_times.txt (which the first stage does not
    open at all) would otherwise pass, be renamed over the last-known-good, and then be
    discarded by the residual arm in the loader: one bad publication, both archives
    gone. Until D2 the cached check ran the first stage alone, and a cache whose
    stop_times.txt rotted, or held a bzip2 or lzma stream its decompressor refuses
    (a plain OSError, an LZMAError: classes outside the residual arm), was "usable"
    and then raised at every load for the cache's life.

    stop_times.txt IS THE DIFFERENCE, and it is the whole difference: one table, one
    added gate. Between the two stages every required table the load reads is parsed
    for real. What it costs, measured by backend/scripts/measure_static_gates.py on
    the COMMITTED FIXTURE (the publication is behind a token, and a token is a mint):
    68 ms (median of five) against 56 ms for the first stage alone, whose
    calendar_dates.txt parse is most of both. The fixture is a trim of 1,722 stop_times
    rows; the publication's table is larger in proportion to its 172 stations. It runs
    off the serving loop (static_shared.cached_archive_is_usable), at each process
    start and when the cache is re-checked.

    DELIBERATELY NOT a blanket `_parse_open(zf)` on top. That is what this used to
    be, and it made the two validators equivalent: every table _parse_open touches
    was already gated above, so the extra call could be deleted without failing a
    single test, and the strength split the docstring promised did not exist. One
    named gate for the one uncovered table is both cheaper and actually falsifiable.
    """
    validate_njt_archive(zf, now=now)
    require_parsed(
        lambda: parse_member(zf, "stop_times.txt", _parse_stop_times),
        "stop_times.txt",
        "stop times",
    )


async def _download_via_token(url: str, dest: Path, deadline_s: float) -> None:
    """The transfer staged_fetch injects for NJT: one POST through the token door.

    NOT the shared _stream_to_file, and it cannot be: every RailData endpoint is
    POST multipart/form-data with the token as a form field, so a GET gets nothing.
    Going through njt_auth.njt_post rather than posting here is what makes the
    invalid-token dance (HTTP 500 + {"errorMessage":"Invalid token."}, one re-mint,
    one retry) apply to the static download too, and what exercises that path from
    birth instead of leaving it for 15b's realtime work to discover.

    The body is buffered whole rather than streamed. At ~3.3 MB that is a
    non-issue, and the alternative would mean reimplementing the auth retry around
    a streaming response whose first bytes arrive before the status can be judged.
    """
    async with asyncio.timeout(deadline_s):
        body = await njt_auth.njt_post(url, {})
    dest.write_bytes(body)


def validate_njt_geometry(zf: zipfile.ZipFile) -> None:
    """Can route lines be drawn from this archive? Raises StaticValidationError if not.
    DECORATIVE (claude/static-rule-siblings, D3), so handed to staged_fetch as
    `validate_when_replacing`: the subway's two-mode rule for its route lines, refining
    15c's "a publication without usable geometry is still promoted".

      - Drawing nothing, or absent: refused when a cache whose own lines draw is there
        to keep, so a damaged or missing shapes.txt no longer replaces lines that draw
        with none for the cache's life (A02b's publication did exactly that under 15c),
        and otherwise (a cold start, which is every deploy, or a cache that is itself
        without lines) promoted with shapes.txt named under degraded_members on
        /api/status, every station and train served without lines.
      - The cache's verdict is this same gate's, asked at the cached check
        (static_shared.cached_archive_draws) and recorded there, so a start over a cache
        without lines says so, and such a cache is no cache to keep (the operator's
        ruling of 2026-10-16). Absence was degraded in both modes under D3, on 15c's
        word that a publication without the member is legitimate; promotable when
        nothing is lost is the rule now.

    Read through the load's own reader, bounded the way the load bounds it
    (_parse_shapes over the trips' shape_ids), and asked what the line builder asks:
    one shape of at least two points referenced by a trip that names a route
    (route_geometry.route_polylines, which build_njt_route_shapes draws from). A shape
    no trip references, or one point per shape, draws nothing and fails as an empty
    table does, which is the lesson the subway's gate learned from one point per shape.

    It runs at a download and, since the ruling, at the cached check of a usable cache:
    11 ms on the committed fixture (measure_static_gates.py, median of five), in a
    worker thread either way. A deploy starts cold, with no cache to check.
    """
    require_decoration(zf, "shapes.txt")
    trips = read_or_refuse(lambda: parse_member(zf, "trips.txt", _parse_trips), "trips.txt")
    require_parsed(
        lambda: _drawable_routes(zf, trips),
        "shapes.txt",
        "route lines (a shape of two points that a trip naming a route references)",
    )


def _drawable_routes(zf: zipfile.ZipFile, trips: dict[str, dict]) -> int:
    """How many routes the line builder could draw from this archive's shapes.txt: the
    load's own bounded read, then route_geometry's own grouping and its two-point rule."""
    wanted = _wanted_shapes(trips)
    shapes = parse_member(zf, "shapes.txt", lambda raw: _parse_shapes(raw, wanted))
    return len(route_geometry.route_polylines(trips, shapes))


async def _download_zip(*, now: float | None = None, cache_serves: bool | None = None) -> None:
    """Stage, validate, then promote the NJ Transit archive (see static_shared). The route
    lines take the two-mode rule (validate_njt_geometry), whose mode is `cache_serves`:
    the loader's own verdict on the cache, so the two cannot disagree."""

    def validate(zf: zipfile.ZipFile) -> None:
        validate_njt_publication(zf, now=now)

    await staged_fetch(
        NJT_STATIC_URL,
        NJT_STATIC_ZIP,
        validate,
        key="njt",
        label="NJ Transit static GTFS",
        download=_download_via_token,
        validate_when_replacing=validate_njt_geometry,
        cache_serves=cache_serves,
    )


def derive_njt_stop_routes(
    trips: dict[str, dict], stop_times: dict[str, list[dict]]
) -> dict[str, list[str]]:
    """Pure: stop_id -> sorted [route_id] serving it (the H5 pattern).

    NJT stops are flat (no parent/child fold), so the stop_times ids join straight
    to the markers. Delegates the join to static_routes.fold_stop_routes after
    projecting each trip's route_id and each call's stop_id, so the fold itself
    stays one implementation across all five systems. No zip read, so the warmup
    builds it from app.state without re-parsing.

    WHAT THIS INDEX WILL AND WILL NOT SAY ABOUT PORT JERVIS: its nine stations come
    back carrying MAIN (6) and BERG (5), because those are the route ids their
    trips run under. There is no Port Jervis route id to return, and inventing one
    here would be a fiction the feed never published; the identity lives in
    trip_headsign and belongs to whatever surfaces it. The fixture goldens pin this
    exact behavior so a later phase cannot quietly "fix" it into a lie.
    """
    trip_routes = {trip_id: trip.get("route_id") for trip_id, trip in trips.items()}
    trip_stops = {
        trip_id: [call["stop_id"] for call in calls] for trip_id, calls in stop_times.items()
    }
    return fold_stop_routes(trip_routes, trip_stops)


def served_stops(stops: dict[str, dict], station_routes: dict[str, list[str]]) -> dict[str, dict]:
    """The NJ Transit stops served as stations: the parsed stops the routes-per-station
    index gives at least one route, which are the stops some scheduled trip calls at (on
    the measured publication exactly those: no trip is orphaned or routeless).

    WHY A FILTER AT ALL. The 2026-11-06 publication (the renumbering monitor run #426
    first saw, measured that day with the app's own parser) holds 229 stops, and
    65 of them have no route. Every one of the 65 is a light-rail row (Hudson-Bergen,
    Newark Light Rail and the River LINE: routes 4, 12 and 16, which carry zero trips
    in this rail feed), and stop_times.txt calls at none of them. Served, each would be
    a regional-rail square on the map with an upper-case label, a station-search row
    and a board that can only ever read "No trains"; two of them (26326 and 42545, the
    Newark light-rail platforms) share one coordinate about 104 m from Newark Penn. The
    publication before it (172 stops) carried 8 rows with no route: six Amtrak-only
    stations (BWI, Baltimore, New Carrollton, North Philadelphia, Washington,
    Wilmington) and NJ Transit's event and seasonal stops Meadowlands (81) and Monmouth
    Park (88), all of which production served. On that publication this rule removes
    those 8; an event station is served only while its publication schedules a trip
    there. The renumbered one carries none of the 8, so on it this removes exactly the
    65.

    WHY BESIDE THE PARSER AND NOT IN IT. The parse is shared with the contract
    monitor, which must keep seeing the publication as published, and
    app.state.njt_static keeps that full parse too, so the app's copy stays the
    publication as published. The warmup applies this where it sets
    app.state.njt_stops, which makes every consumer of that agree at once:
    /api/njt-stops, /api/njt-arrivals (membership is its gate, so a filtered id is
    "Unknown NJ Transit stop" like any other), and the realtime decoder, whose
    _ordered_calls drops a call at a stop it was not handed exactly as it drops an
    unknown one. And the contract monitor's identity check applies it too, so the
    station it confirms at Penn and at Newark Penn is the one the app serves, not
    merely a row the parse kept: a pure function here, rather than a warmup
    private, is what lets the two ask the same question.

    A FILTER THAT LEAVES NOTHING FILTERS NOTHING. Two publications the gate lets through
    would leave it empty. One is load_njt_static's backstop for a stop_times.txt with no
    usable rows: the index is empty, and that backstop promises the group still places
    markers. The other is a half-renumbered publication whose stop_times.txt still calls
    at ids its stops.txt no longer carries (stops 105 and 107, calls at 112 and 109:
    validate_njt_publication accepted it on 2026-11-06, because it does not join the
    two): the index is not empty, but it names no parsed stop. Either way an empty
    result says nothing about which stops are called at. Served, it would be a ready
    group with no stations, every /api/njt-arrivals id a 404 and every realtime call
    dropped, so the parse is served whole, as it was before this rule.
    """
    served = {stop_id: stop for stop_id, stop in stops.items() if station_routes.get(stop_id)}
    return served or stops


def build_njt_trip_index(trips: dict[str, dict]) -> dict[str, dict]:
    """Pure: trip_id -> {route_id, headsign, short_name}, 15b's join target.

    A NARROWED PROJECTION of the parsed trips table rather than the table itself,
    and the narrowing is the point: these three fields are what a realtime entity
    needs to become a rider-facing train (which line, where it is going, which
    train number), and publishing exactly them says so. direction_id and service_id
    stay in the full parsed table for anything that needs them.

    trip_id is the primary join key and short_name the second, both measured at
    100% on 2026-08-05 (633 survivor observations for trip_id persistence, 745/745
    for entity.id == train number == trip_short_name). No matcher is needed or
    wanted here; PATH's synthesized identity exists because its bridge feed churns
    ids, and NJ Transit's does not from poll to poll. ACROSS PUBLICATIONS IT DOES: each
    one numbers its trips 1..N afresh, so this index is the feed's only until NJ Transit
    republishes, and short_name is what shows when it is not (feeds.njt._identity).
    """
    return {
        trip_id: {
            "route_id": trip.get("route_id"),
            "headsign": trip.get("headsign"),
            "short_name": trip.get("short_name"),
        }
        for trip_id, trip in trips.items()
    }


def build_njt_stop_schedule(
    trips: dict[str, dict], stop_times: dict[str, list[dict]]
) -> dict[str, list[dict]]:
    """Pure: stop_id -> scheduled calls at that stop, soonest-first within a service
    day, for the panel era.

    Each call is {trip_id, route_id, headsign, train, arrival, departure, seq}
    where arrival/departure are seconds after service-day midnight (they can exceed
    86400; see gtfs_seconds) and `train` is trip_short_name, the number a rider
    reads off a departure board.

    SCHEDULED, NOT PREDICTED, and the naming keeps that visible: this index says
    what the timetable claims, with no realtime input of any kind, and a consumer
    that shows it must label it as scheduled the way the AirTrain layer does. It is
    also service-day scoped rather than wall-clock scoped: turning a call into an
    instant needs the trip's service_id joined through calendar_dates, which is the
    caller's join and deliberately not baked in here.

    Sorted by arrival, falling back to departure for a call that publishes only
    one, and finally by (trip_id, seq) so the order is deterministic across
    regenerations rather than dependent on dict insertion. A call with neither time
    sorts last rather than being dropped: it is still a real stop on a real trip.
    """
    by_stop: dict[str, list[dict]] = defaultdict(list)
    for trip_id, calls in stop_times.items():
        trip = trips.get(trip_id) or {}
        for call in calls:
            by_stop[call["stop_id"]].append(
                {
                    "trip_id": trip_id,
                    "route_id": trip.get("route_id"),
                    "headsign": trip.get("headsign"),
                    "train": trip.get("short_name"),
                    "arrival": call["arrival"],
                    "departure": call["departure"],
                    "seq": call["seq"],
                }
            )
    ordered: dict[str, list[dict]] = {}
    for stop_id, calls in by_stop.items():
        calls.sort(key=_schedule_sort_key)
        ordered[stop_id] = calls
    return ordered


# Sorts a scheduled call: by its best available time, then deterministically.
# float("inf") for a call with neither time puts it last without a branch, and
# without pretending it happens at midnight (0 would sort it first, ahead of every
# real departure, which is the wrong end of the list to be wrong at).
def _schedule_sort_key(call: dict) -> tuple[float, str, int]:
    when = call["arrival"]
    if when is None:
        when = call["departure"]
    return (float("inf") if when is None else float(when), call["trip_id"], call["seq"])


def _parse_zip(zip_path: Path) -> dict:
    """Parse the NJ Transit GTFS zip into {stops, routes, trips, stop_times,
    calendar_dates} in a single open."""
    with zipfile.ZipFile(zip_path) as zf:
        return _parse_open(zf)


def _parse_open(zf: zipfile.ZipFile) -> dict:
    """The parse itself, over an already-open archive, so validate_njt_publication
    can run the REAL load against a staged file that has no cache path yet.

    Every REQUIRED member read here is required, so unlike the PATH and ferry
    parsers there is no per-member leniency for those: PATH and the ferry tolerate a
    missing routes.txt or stop_times.txt at parse time for their own tests and
    hand-built zips (their cached checks refuse a cache missing either), and this
    loader keeps no such leniency.

    shapes.txt IS THE ONE OPTIONAL MEMBER (15c), and it takes exactly the ferry's
    try/except KeyError shape, deliberately: an archive without it parses to empty
    geometry and the load carries on, because route lines are additive and a
    publication that dropped them still has stations to place and trains to draw.
    It is parsed AFTER trips because the trips' shape_ids are what bound the parse.
    A publication whose shapes.txt cannot be drawn reaches the cache on a cold start
    (validate_njt_geometry's second mode), so the load reads around any failure of it.
    """
    with zf.open("stops.txt") as raw:
        stops = _parse_stops(raw)
    with zf.open("routes.txt") as raw:
        routes = _parse_routes(raw)
    with zf.open("trips.txt") as raw:
        trips = _parse_trips(raw)
    shapes = _parse_shapes_member(zf, trips)
    with zf.open("stop_times.txt") as raw:
        stop_times = _parse_stop_times(raw)
    with zf.open("calendar_dates.txt") as raw:
        calendar_dates = _parse_calendar_dates(raw)
    return {
        "stops": stops,
        "routes": routes,
        "trips": trips,
        "shapes": shapes,
        "stop_times": stop_times,
        "calendar_dates": calendar_dates,
    }


def _parse_shapes_member(zf: zipfile.ZipFile, trips: dict[str, dict]) -> dict[str, list]:
    """shapes.txt if the archive carries one, bounded by the trips' shape_ids.

    ABSENT IS SERVED, not an error, once such a publication is promoted (on a cold start,
    or over a cache that is itself without lines): {} here means the routes list ends
    up empty and every other layer is untouched. The KeyError arm is the ferry
    loader's idiom for the same situation.

    AND SO IS AN UNREADABLE ONE, which is the arm that makes "additive" true in
    code rather than only in a docstring. Every other member here is required, so a
    csv.Error or a bad encoding in one of those correctly fails the whole
    publication and load_njt_static discards the archive. Letting shapes.txt do the
    same would mean a corrupt 10 MB of geometry could take down the stations and
    the trains, which is precisely the trade _REQUIRED_MEMBERS refuses. It degrades
    to no lines, loudly, and the rest of the load carries on.

    A DAMAGED DEFLATE STREAM IS UNREADABLE TOO (audit 2026-10-12, A02b). Inflate
    rejecting the member's compressed data raises zlib.error, not BadZipFile (that is
    what a CRC mismatch raises) and not OSError, and it was missing from the tuple
    this arm named: the error escaped load_njt_static and took every station down for
    the cache's 30-day life, the exact trade this arm exists to refuse. So was lzma's
    LZMAError, and so is a zip64 header offset past 2**63 (ValueError on the seek), so
    since claude/static-rule-siblings both arms degrade on any Exception, as broad as the
    gate (validate_archive) that promotes the member degraded.

    AND SO IS ONE THAT CANNOT EVEN BE OPENED, which a read's arm does not see
    because ZipFile.open raises before any byte is read: BadZipFile for a damaged
    local header, NotImplementedError for a compression method this Python cannot
    inflate, RuntimeError for a member flagged encrypted. Caught at the open with the
    same consequence (found by the review of claude/a02-publication-validation: a
    promoted publication whose shapes.txt could not be opened either took the whole
    cache down through the residual arm or escaped it entirely). EOFError is the read's
    truncated-member case.

    WHERE A DAMAGED shapes.txt COMES FROM, since the two-mode rule (D3). The member's
    gate, validate_njt_geometry, runs on a download: over a cache whose lines draw it
    refuses a publication whose lines cannot be drawn, and otherwise it promotes one,
    naming shapes.txt as a degraded member. That promoted archive is read here, and so
    is a cache whose shapes.txt rotted after it was promoted, which the cached check
    names degraded (it asks the same gate of the cache). Either way the lines stay gone
    until a later promotion whose geometry draws, which in production is the next
    deploy or the age policy's re-fetch at MAX_AGE_DAYS.

    THE ONE TIMED PARSE IN THIS APP. Not because the bound is known to be a large
    saving (that depends on how much of a publication's geometry its trips
    actually reference, which nobody here has measured), but because this is the
    biggest member the app reads and a cost nobody records is a cost nobody can
    check later. The first real number arrives with the fixture refresh. It logs at
    INFO like every other static load line, once per load.
    """
    wanted = _wanted_shapes(trips)
    try:
        member = zf.open("shapes.txt")
    except KeyError:
        logger.info("NJ Transit publication carries no shapes.txt; route lines will be empty")
        return {}
    except Exception as exc:
        # ANY EXCEPTION at the open and the read below, not a list: the gate that promoted
        # this member degraded (validate_njt_geometry, through validate_archive) catches
        # any, so a class these arms missed would raise out of the load on every attempt
        # for the cache's life (a zip64 header offset past 2**63 raises ValueError on the
        # seek; the review of claude/static-rule-siblings).
        logger.warning(
            "NJ Transit shapes.txt cannot be opened (%s); serving without route lines",
            type(exc).__name__ if isinstance(exc, OSError) else exc,
        )
        return {}
    started = time.monotonic()
    try:
        with member as raw:
            shapes = _parse_shapes(raw, wanted)
    except Exception as exc:
        # The list this arm named lacked LZMAError, so a damaged lzma shapes.txt raised
        # out of the load on every attempt for the cache's life, the A02b failure by
        # another decompressor, and no list is complete (see the open's arm above).
        # Nothing is discarded here, so the environment's faults may degrade it too.
        logger.warning(
            "NJ Transit shapes.txt is unreadable (%s); serving without route lines",
            type(exc).__name__ if isinstance(exc, OSError) else exc,
        )
        return {}
    logger.info(
        "Parsed NJ Transit shapes.txt in %.2fs: %d of %d referenced shapes, %d points",
        time.monotonic() - started,
        len(shapes),
        len(wanted),
        sum(len(points) for points in shapes.values()),
    )
    return shapes


def _wanted_shapes(trips: dict[str, dict]) -> set[str]:
    """The shape_ids the trips reference: the bound on the shapes.txt read, shared by the
    load and the geometry gate so the two read the same rows."""
    return {shape_id for trip in trips.values() if (shape_id := trip.get("shape_id"))}


def line_name(route: dict | None) -> str | None:
    """A route's rider-facing name: its long name, else its short one. The rule
    /api/njt-routes serves `name` by, and the one a train that can be told by nothing
    else is named with (feeds.njt._destination)."""
    route = route or {}
    return route.get("long_name") or route.get("short_name")


def build_njt_line_names(routes: dict[str, dict]) -> dict[str, str]:
    """Pure: route_id -> its rider-facing name, for every route that has one. Every route
    in routes.txt, not only the ones with geometry: a train on a line that draws nothing
    still has a name."""
    return {route_id: name for route_id, info in routes.items() if (name := line_name(info))}


def build_njt_route_shapes(
    trips: dict[str, dict], shapes: dict[str, list], routes: dict[str, dict] | None = None
) -> list[dict]:
    """Per-route representative polylines for NJ Transit Rail (15c).

    Returns [{"route", "name", "short_name", "color", "text_color", "polylines"}, ...] sorted
    by route_id, mirroring build_railroad_route_shapes' keys and adding the two colour fields
    this feed publishes plus its route_short_name, which the railroads' feeds do not publish
    at all (the LIRR's routes.txt has no such COLUMN). A pure transform over the
    already-parsed tables (no zip read, no network), so the warmup builds it from what
    load_njt_static already parsed rather than re-reading the archive.

    TWO STEPS, IN THIS ORDER, AND THE ORDER IS LOAD-BEARING.

    1. EVERY SHAPE IS SIMPLIFIED FIRST, at route_geometry.NJT_SIMPLIFY_EPS. This
       feed publishes about a point every 10 m, which is detail no map draws and
       payload every page load pays for. Simplifying first is also what makes step 2
       affordable: its test is point-to-segment distance against the polylines
       already kept, which is quadratic in points and hopeless at 10,000 points a
       shape.
    2. THEN THE DISTANCE DEDUP, route_geometry.keep_distinct_variants, not the
       exact-point rule the railroads use. Two reasons, and the first is a defect
       the real feed exposed: route 2's Hoboken leg is ~5 km of a ~97 km line, at or
       under the 5% threshold, so the exact rule DISCARDED a branch that reaches a
       different terminus and the map drew a Montclair-Boonton line that never got
       to Hoboken. Route 7 published the same pattern. The second is a consequence
       of step 1: after simplification two shapes tracing one corridor retain
       different points, so exact coincidence stops recognising the duplicates it
       used to catch, while distance still does.

    What the pair buys on this feed: North Jersey Coast keeps both the Long Branch
    and the Bay Head legs, Montclair-Boonton keeps both Hoboken and New York Penn,
    and each line's reverse-direction shape still collapses into one polyline.

    A ROUTE WITH NO GEOMETRY IS ABSENT, exactly as the railroad builder drops one,
    and NJ Transit has a standing example rather than a hypothetical: routes.txt
    carries twelve routes and the Meadowlands Rail Line (route_id 17) runs only for
    events, so a publication with no Meadowlands trips references no Meadowlands
    shape and the line has nothing to draw. Its name is lost with it, which costs
    nothing: a route with no line and no trains is invisible either way. The
    endpoint documents that.

    `color` is the feed's route_color and is present on all twelve routes;
    `text_color` is route_text_color and is EMPTY on all twelve (probed 2026-08-05),
    so it is carried as None and the renderer is expected to have its own contrast
    fallback. Inventing a readable foreground here would hide that the feed said
    nothing, which is the same reasoning _parse_routes gives for not defaulting it.
    """
    simplified = {
        shape_id: route_geometry.simplify_polyline(points, route_geometry.NJT_SIMPLIFY_EPS)
        for shape_id, points in shapes.items()
    }
    built: list[dict] = []
    for route_id, kept in route_geometry.route_polylines(
        trips, simplified, select=route_geometry.keep_distinct_variants
    ).items():
        info = (routes or {}).get(route_id) or {}
        built.append(
            {
                "route": route_id,
                "name": line_name(info),
                # The short name ON ITS OWN, which `name` above cannot carry: that field is
                # long-name-else-short-name and the long name is present on all twelve routes,
                # so it is never the short one. The map's branch code is this.
                "short_name": info.get("short_name"),
                "color": info.get("color"),
                "text_color": info.get("text_color"),
                "polylines": kept,
            }
        )
    return built


# ---------------------------------------------------------------------------
# The generation (Release 2, Step 1; the design's 3.1 and 4.1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NjtGeneration:
    """Everything NJ Transit's readers read, built from one publication and assigned in ONE
    statement, `app.state.static["njt"] = gen` (static_refresh.assign_njt).

    WHY ONE OBJECT. Until Step 1 the warmup assigned seven app.state fields one at a time
    with builders between them, which was safe only because nothing ever assigned them
    twice: a builder that raised on a second build left new fields beside old ones (3 new
    and 4 old when build_njt_route_shapes raised, the design's 2.4.9), and a poll held at
    its await read one publication's stops beside another's trips. A generation is built
    whole off the loop, so a builder that raises assigns nothing, and a reader that takes
    the reference once reads one publication however long it awaits.

    FROZEN BY CONVENTION BELOW THE TOP. The dataclass is frozen; the tables in it are the
    builders' plain dicts and lists, which readers serve and decode against and nothing
    writes into. `stop_schedule` is kept until the branch that reads it (Q14, Ben's answer);
    the whole parse is not kept (Q14). `calendar` is what Q12 (a) asks of the live
    generation at a later refresh.
    """

    identity: ArchiveIdentity
    stops: dict[str, dict]
    station_routes: dict[str, list[str]]
    routes: list[dict]
    trips: dict[str, dict]
    lines: dict[str, str]
    stop_schedule: dict[str, list[dict]]
    calendar: ServiceCalendar


def _feed_version(zf: zipfile.ZipFile) -> str | None:
    """feed_info.txt's feed_version where the archive has one, for identity only. NJ
    Transit's publication ships no feed_info.txt (2.2), and an unreadable one says nothing
    a gate needs, so any failure reads as none."""
    if "feed_info.txt" not in zf.namelist():
        return None
    try:
        with zf.open("feed_info.txt") as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
                version = (row.get("feed_version") or "").strip()
                return version or None
    except Exception:  # noqa: BLE001 - identity only: an unreadable member names no version
        return None
    return None


def generation_from_parse(
    data: dict, *, identity: ArchiveIdentity, calendar: ServiceCalendar
) -> NjtGeneration:
    """The six derived structures the warmup used to build inline after the parse
    (backend/warmups.py:448-473 at e96e4cc), built in the same order from the same tables
    and returned as one generation. Pure."""
    # Routes-per-station index (H5): what /api/njt-stops merges onto each marker.
    station_routes = derive_njt_stop_routes(data["trips"], data["stop_times"])
    return NjtGeneration(
        identity=identity,
        station_routes=station_routes,
        # ONLY A CALLED-AT STOP IS A STATION (2026-11-06, the publication behind #426); see
        # served_stops for why a filter that leaves nothing filters nothing.
        stops=served_stops(data["stops"], station_routes),
        # Route lines (15c). .get("shapes"): an archive without shapes.txt parses to no
        # geometry and the routes list comes up empty rather than the build failing.
        routes=build_njt_route_shapes(data["trips"], data.get("shapes") or {}, data["routes"]),
        trips=build_njt_trip_index(data["trips"]),
        lines=build_njt_line_names(data["routes"]),
        stop_schedule=build_njt_stop_schedule(data["trips"], data["stop_times"]),
        calendar=calendar,
    )


def build_njt_generation(
    path: Path,
    *,
    degraded_members: dict[str, str] | None = None,
    clock: Callable[[], float] = time.time,
) -> NjtGeneration:
    """THE PURE BUILDER (the design's 3.1 and 4.1): one NJ Transit generation from the
    archive at `path`, the staged download or the cache a cold start serves.

    It reads only the file at `path`, once; writes no app.state; opens no socket; reads no
    module-path constant; and takes the clock it stamps `built_at` with. It runs in a worker
    thread (asyncio.to_thread), so the serving loop keeps running through a parse that held
    it for 2,813.1 ms inline (the design's 2.1). It raises whatever the parse or a builder
    raises (UNREADABLE_AT_LOAD for bytes that changed after their gate, ValueError from the
    geometry builder on a nonfinite coordinate, F09): at a cold start that is a failed
    attempt the warmup retries, and in a refresh it is a refusal that keeps the live
    generation (3.1, 3.3).

    `degraded_members` are the gate's, which the builder cannot see: the decorative gate's
    verdict on this archive (static_shared.staged_fetch's two-mode rule, or a refresh's).
    """
    raw = path.read_bytes()
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        data = _parse_open(zf)
        # The gate's own span, so the valid-through date the operator reads and the one the
        # gate judged cannot differ (the design's 4.1).
        through = service_span(zf)
        calendar = service_calendar(zf, trip_services(data["trips"]))
        feed_version = _feed_version(zf)
    identity = static_shared.archive_identity(
        "njt",
        raw,
        built_at=0.0,
        degraded_members=degraded_members,
        feed_version=feed_version,
        service_from=calendar.first_day(),
        service_through=through,
    )
    generation = generation_from_parse(data, identity=identity, calendar=calendar)
    return replace(generation, identity=replace(identity, built_at=clock()))


def refresh_gates(stage: Path, raw: bytes, live: NjtGeneration, *, now: float) -> dict[str, str]:
    """Every gate a refresh runs on a candidate, in order; the degraded members it promotes
    with, or StaticValidationError (the design's 3.3).

    1. The always-gate a cold start runs, validate_njt_publication, its calendar guard at
       `now` included.
    2. The decorative gate, validate_njt_geometry, in REPLACING mode while the live
       generation's lines draw (its degraded_members do not name shapes.txt): a candidate
       whose lines draw nothing is refused and the live lines keep serving (F08's rule).
       Where the live generation was itself promoted without its lines, a candidate no
       worse is promoted with the member named degraded, as a cold start promotes one.
    3. Q12 (a), a refresh's alone: a candidate that schedules no service on today's Eastern
       date while the live generation does is refused, each side's day counted only where a
       trip's service runs on it (ServiceCalendar). The cold start's rule is unchanged.
    4. The framing refusals, a refresh's alone: bytes after the archive's end (Q13), bytes
       before its start and a member named twice (the design's items 13 and 14).
    The always-gate goes first, so a candidate a cold start would refuse is refused for the
    cold start's reason; bytes zipfile cannot open are refused there, as "not a readable
    zip archive", the one refusal that reaches no content.
    """
    validate_archive(stage, lambda zf: validate_njt_publication(zf, now=now))
    degraded: dict[str, str] = {}
    try:
        validate_archive(stage, validate_njt_geometry)
    except StaticValidationError as exc:
        if "shapes.txt" not in live.identity.degraded_members:
            raise
        degraded[exc.member or "archive"] = str(exc)
    today = service_day(now)
    if live.calendar.runs_on(today):
        with zipfile.ZipFile(stage) as zf:
            trips = read_or_refuse(lambda: parse_member(zf, "trips.txt", _parse_trips), "trips.txt")
            candidate = service_calendar(zf, trip_services(trips))
        refusal = no_service_today(live.calendar, candidate, today)
        if refusal is not None:
            raise StaticValidationError(refusal)
    static_shared.refuse_in_a_refresh(raw)
    return degraded


async def fetch_borrowed(
    borrowed: njt_auth.BorrowedToken, *, deadline_s: float = DOWNLOAD_DEADLINE_S
) -> bytes:
    """THE REFRESH'S TRANSFER: one getGTFS POST on a borrowed token, under the whole-transfer
    deadline (the design's 3.4).

    NOT _download_via_token, whose njt_post mints when the token is absent or over-age,
    confirms on any 200 and re-mints once on a refusal (njt_auth.py:1432-1461). This posts
    once on the token the pollers are being served and does none of those: a refresh spends
    no mint of its own, and leaves the token's state as the pollers left it. The body is
    returned, not written: the refresh hashes it and writes its stage off the loop.
    """
    async with asyncio.timeout(deadline_s):
        return await njt_auth.njt_post_borrowed(NJT_STATIC_URL, {}, borrowed)


async def load_njt_static(*, now: float | None = None) -> NjtGeneration | None:
    """Ensure/refresh the NJ Transit GTFS zip and build its generation: the cold start's
    load, which the warmup assigns (warmups._warm_njt_static).

    Returns the NjtGeneration on success, or None on a download or read failure. Lenient by
    design, matching load_path_static and load_ferry_static: a download failure logs and
    yields None rather than raising, because the warmup owns retrying, and NJ Transit is a
    single system so the caller reads None as the whole group failing. A builder that
    RAISES (the geometry builder on a nonfinite coordinate, F09) raises out of here, and
    the warmup's own catch reads it as a failed attempt and retries; until Step 1 that
    builder ran outside the catch and its raise ended the warmup with the group "loading".

    THE PARSE AND THE BUILD RUN IN A WORKER THREAD (build_njt_generation), where they held
    the serving loop for 2,813.1 ms inline (the design's 2.1).

    ONE EXCEPTION TO THE LENIENCY, AND IT IS THE POINT OF THE 15a CREDENTIALS
    DECISION: absent credentials raise NjtNotConfigured, before the cache is
    consulted and before any network call. Not-configured is a DIFFERENT STATE from
    failed, not a quieter shade of it, and collapsing it into the empty-dict return
    would put an unconfigured deployment into a retry loop that can never succeed
    and would hammer a mint endpoint that would reject it anyway. The warmup catches
    the type, publishes the state, and stops.

    The disk cache is deliberately not consulted either. A process with no
    credentials is not an NJT deployment, even if a previous one left a valid
    archive on the volume; serving that would make /api/njt-stops answer while the
    status honestly said "not configured", which is exactly the kind of composite
    lie this codebase keeps removing.
    """
    if not njt_auth.is_configured():
        raise njt_auth.NjtNotConfigured(
            f"{njt_auth.NOT_CONFIGURED_WHY}; NJ Transit is not configured"
        )
    zip_path = NJT_STATIC_ZIP

    def validate(zf: zipfile.ZipFile) -> None:
        validate_njt_publication(zf, now=now)

    # FRESH MEANS VALID AND RECENT (C5), and for this feed "valid" carries the
    # service-date guard, so a cached archive whose schedule expired overnight is
    # rejected here and re-downloaded rather than served for another 30 days. THE CHECK
    # IS THE PUBLICATION GATE (D2), so "usable" also means the load will read every
    # required member it opens.
    usable = await cached_archive_is_usable(zip_path, validate)
    # AND ITS LINES, against the gate that decides the two-mode rule's mode (the
    # operator's ruling of 2026-10-16): a usable cache whose shapes.txt draws nothing
    # (or is absent) is recorded degraded here, and is no cache to keep against a
    # publication that is no worse.
    draws = usable and await cached_archive_draws(zip_path, validate_njt_geometry, key="njt")
    fresh = cache_is_fresh(zip_path, usable=usable, max_age_days=MAX_AGE_DAYS)
    if not fresh:
        try:
            # THE VERDICT THIS ATTEMPT ACTS ON, handed to the two-mode rule: a cache whose
            # lines draw keeps them through a shapes.txt that draws nothing, and one whose
            # lines do not (or no usable cache at all) is no cache to keep.
            await _download_zip(now=now, cache_serves=draws)
        except njt_auth.NjtNotConfigured:
            # Cannot happen behind the guard above, and re-raised rather than
            # swallowed if it somehow does: turning it into an empty result here
            # would convert the distinct not-configured state into an ordinary
            # failure two frames from where the distinction was made.
            raise
        except Exception as exc:
            if not usable:
                logger.warning("NJ Transit static GTFS download failed (%s); no cached copy", exc)
                return None
            # Serving old while new is bad, INCLUDING past MAX_AGE_DAYS: the age
            # policy exists to pick up upstream's corrections, so it yields to
            # validity rather than dropping a working system. The cached archive
            # already passed the service-date guard above, so this cannot serve an
            # expired schedule. staged_fetch recorded the reason for /api/status.
            logger.warning(
                "NJ Transit static GTFS re-download failed (%s); using the cached copy", exc
            )
    # The decorative verdict on the archive being loaded: what staged_fetch recorded when
    # it promoted a download, or what the cached check recorded of the cache it serves
    # (static_shared._record and _record_degraded). The builder cannot see it.
    degraded = static_shared.archive_status().get("njt", {}).get("degraded_members", {})
    try:
        generation = await asyncio.to_thread(
            build_njt_generation, zip_path, degraded_members=degraded
        )
    except UNREADABLE_AT_LOAD as exc:
        # The residual below the CACHED-archive validator. Reaching here means the
        # bytes on disk were fully parseable when they were promoted and are not now
        # (rot, a truncated write), or no file was ever written because the first
        # download failed. Unlink is right in exactly that case: this file IS the
        # cache, nothing better sits behind it, and keeping it would wedge every
        # retry on the same bytes. zlib.error is a damaged deflate stream inside a
        # member (A02b), as BadZipFile is a damaged CRC, and EOFError is a member cut
        # short. The classes are the ones every loader shares since
        # claude/static-rule-siblings (static_shared.UNREADABLE_AT_LOAD, which also says
        # why OSError is not one: the environment's faults fail the attempt and keep
        # the cache, as the operator ruled on the A02 branch's review).
        #
        # NOT QUITE EVERY ARCHIVE ERROR: a member compressed with bzip2 whose stream is
        # damaged raises a plain OSError, lzma's raises LZMAError, and a bit-rotted
        # central-directory offset raises OSError(EINVAL) on every member read, errno
        # and all, so no errno test separates them from the environment. The ruling
        # named this tuple, so it was not widened; the closing move was the subway's,
        # a cached check that opens what the load reads (D2 on
        # claude/static-rule-siblings): such a cache is refused at the check by
        # member and re-downloaded, and never reaches this arm.
        #
        # WHAT THE GATE COVERS, AND WHAT IT DOES NOT. validate_njt_publication parses
        # every REQUIRED member, at the cached check and before any promotion, so this
        # arm sees a required member only from a cache that changed after it was
        # checked. shapes.txt, the one optional member, is not the publication gate's:
        # its own gate (validate_njt_geometry) runs on a download and at the cached
        # check of a usable cache, where a failure is named degraded and nothing is
        # discarded, and any open or read failure at load is caught in
        # _parse_shapes_member and degrades to no route lines.
        logger.warning("Cached NJ Transit static GTFS is unparseable (%s); discarding", exc)
        zip_path.unlink(missing_ok=True)
        return None
    if not generation.stop_schedule:
        # stop_times.txt is required (so it is present) and the gate, at the cached check
        # as at a promotion, requires it to parse to something, so this is a backstop for
        # a cache that changed after its check. The group stays ready because stops still
        # place markers; what degrades is the routes-per-station index and the scheduled
        # stop schedule, both empty. Worth one line so an operator can tell a degraded
        # index from a code bug. Same treatment as load_path_static's stop_times warning.
        logger.warning(
            "NJ Transit stop_times.txt has no usable rows; "
            "routes-per-station and the scheduled stop schedule will be empty"
        )
    generation = static_shared.arrived(generation)
    logger.info(
        "Loaded NJ Transit static GTFS: %d stations, %d route lines, %d trips, "
        "service %s to %s, content %s",
        len(generation.stops),
        len(generation.routes),
        len(generation.trips),
        generation.identity.service_from or "(none)",
        generation.identity.service_through or "(none)",
        (generation.identity.content or "(none)")[:12],
    )
    return generation
