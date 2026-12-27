"""Pydantic response models: make API shape drift fail loudly.

These document the JSON each endpoint returns and validate it at the response
boundary, so a decode/cache change that drops or mistypes a field surfaces as
a loud 500 (and a test failure) instead of silently reshaping the API. They
are intentionally permissive about EXTRA keys at runtime (an added field is
dropped, not a 500), so production stays resilient; the tests assert the field
sets match the decode output exactly, catching additions in CI instead.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, SerializerFunctionWrapHandler, model_serializer

# THE PROVENANCE ENUMERATION (the freshness and provenance contract, section 3.1 of
# docs/design/freshness-contract.md). How a served observation came to exist, for
# every kind of observation this application serves: a GPS position, a placed
# position, an arrival prediction, an alert.
#
#   reported   the provider sent this as observed. A coordinate it reported, a
#              prediction it published, an alert it raised. NOT "live-gps": the
#              value is read by code over all three kinds and a position word
#              would be false of two of them (Q8). The rider-facing string on a
#              fresh reported POSITION is still "live GPS", unchanged; the code
#              value and the rider word answer different questions.
#   estimated  computed by interpolating a prediction between two known points.
#   placed     a stop's own coordinates, from a prediction or the timetable.
#   retained   carried forward from an earlier poll, not in the latest decode.
#              THE ODD MEMBER, deliberately: the other four say how an observation
#              was DERIVED and this says when it was SERVED. It wins the field when
#              both apply, because "not in the current decode" is the fact that
#              changes what a rider should believe (Q3), and SystemFreshness
#              .retained_since carries the timing for anyone who needs it.
#   unknown    provenance could not be determined. The DEFAULT, and the reason the
#              default is not `reported`: an observation reaching a surface through
#              a path that predates this contract must not claim to be reported. It
#              is not a value a decoder should ever reach for on purpose.
#
# THE FIRST CLOSED SET IN THIS FILE EXPRESSED AS A TYPE, AND THE ONLY ONE THAT CAN
# BE. HEALTH_DEGRADED_CODES below is closed too, but as a tuple of str constants a
# reader has to obey rather than a type a checker enforces.
# NjtTrain.status, FerryBoat.status, Alert.effect and Alert.cause all ship as bare
# `str` and that is not an oversight: they are GTFS-RT pass-throughs, so a new enum
# member added upstream would turn a typed field into a 500 on a feed we do not
# control. Provenance is OURS. Every value is written by a decoder in this
# repository, nothing upstream can widen it, and a value outside the set is a bug
# here rather than a surprise from a provider. So it is typed rather than merely
# documented, and mypy catches the typo the comment could not.
#
# NOT TO BE CONFUSED WITH NjtTrain.status, which is a MOTION phase (at-station /
# approaching / in-transit) and says nothing about derivation: all three of those
# are placed positions. A new field named `status` on these models would collide
# with it, which is why this one is named for what it answers.
Provenance = Literal["reported", "estimated", "placed", "retained", "unknown"]


class Vehicle(BaseModel):
    id: str
    route_id: str | None
    latitude: float
    longitude: float
    bearing: float | None
    # THE CONTRACT PAIR, added to every observation-carrying model by 6.1 and
    # explained once here because the shape is identical on all twelve.
    #
    # OPTIONAL-WITH-A-DEFAULT ON THE WIRE, the same convention SubwayFeed.systems
    # states and for the same reason: a client that predates these fields is not
    # broken by them, and a payload built before they existed still validates. The
    # optionality is a COMPAT affordance and not a licence for a decoder to skip
    # them; every decoder fills both, and the field-set locks in test_models.py
    # fail if one stops.
    #
    # observed_at is NULLABLE and that is load-bearing. Metro-North sends no
    # per-observation clock at all (its vehicle.timestamp is a copy of a header
    # that lags two to four minutes), so null is the only honest answer there.
    # Filling it with something computed here would be a rider-facing qualifier
    # rendered from a number no provider sent, which is the failure the whole
    # contract exists to prevent. Which systems get null is DATA, not code: the
    # per-provider policy table is section 3.3 of the design.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class Train(BaseModel):
    trip_id: str
    route_id: str | None
    latitude: float  # next/current station, the static-fallback position
    longitude: float
    stop_id: str
    stop_name: str | None
    direction: str | None
    # Interpolation anchors (v2: route-polyline slice, straight-line fallback).
    prev_lat: float | None
    prev_lon: float | None
    prev_time: float | None  # _stop_time at the previous station (epoch)
    next_time: float | None  # expected time at the next station (epoch)
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class RailroadTrain(BaseModel):
    system: str  # "LIRR" or "MNR"
    trip_id: str
    route_id: str | None
    latitude: float  # a GPS fix or a station placement; `provenance` says which
    longitude: float
    bearing: float | None
    train_num: str | None  # vehicle label/id, the rider-facing train number
    # Placement fields. stop_id/stop_name are the next/current station (null for a
    # GPS train); the rest are filled for placed trains, with the anchors carried
    # forward across polls. The model mirrors models.Train.
    stop_id: str | None
    stop_name: str | None
    direction: str | None
    prev_lat: float | None
    prev_lon: float | None
    prev_time: float | None
    next_time: float | None
    # BOTH RAILROAD ANSWERS LIVE ON THIS ONE MODEL, which is why the policy is a
    # table rather than a branch. An LIRR row carries a real observed_at: its feed
    # dates every vehicle independently and dates its predictions too. A
    # Metro-North row carries null, because MNR copies its header onto every
    # vehicle.timestamp and sends no trip-update timestamp at all, so there is
    # nothing to report and inventing one would mark a live fleet stale.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class BusFeed(BaseModel):
    # The three freshness timestamps; see THE THREE TIMESTAMPS in cache.py for the
    # canonical contract. feed_timestamp = upstream generation, fetched_at = our
    # last successful poll, served_at = this response's build time (moves while
    # fetched_at holds, so a stuck poller is visible).
    fetched_at: float | None  # this server's poll time
    feed_timestamp: float | None  # the feed's content time (MTA's clock)
    served_at: float  # this response's build time (see cache.py)
    data: list[Vehicle]


class PositionSteps(BaseModel):
    """What the position ladder did with one railroad system's vehicles on its last decode
    (contract 6.3; section 3.4 of docs/design/freshness-contract.md).

    ONE COUNT PER TRIP, after the live path's (system, trip_id) dedupe, over the
    positioned, non-canceled vehicles that reach a surface or are withheld for age: the
    first four sum to the markers vehicle entities produce, and `suppressed` is the rest.
    One vehicle is in no count, and on purpose: a coordinate the railroad box rejects,
    whose trip nothing can place, and whose own fix is within OBS_MAX_S (or undated on a
    gated row). It is no marker, and it was not withheld for age, so `suppressed`'s words
    ("last seen over 10m ago") would be false of it; the same vehicle with its fix past
    OBS_MAX_S is counted `suppressed`. On the committed captures at their headers, LIRR is
    27, 6, 11, 0 and 24 and Metro-North 33, 0, 0, 0 and 0 (its position row is not
    age-gated). feeds.railroad._position_steps computes it and says why.

    THE FIFTH COUNT IS THE ONLY TRACE OF A TRAIN THE MAP NO LONGER DRAWS, and it is a count
    rather than a list on purpose: design Q7 puts it on the status line and nowhere on the
    map, because a per-marker ghost would reintroduce the falsehood the gate removed.
    """

    reported: int  # step 1: drawn at its own position, its fix within OBS_FRESH_S
    estimated: int  # step 2: placed from a prediction within OBS_FRESH_S
    qualified: int  # step 3: its own position within OBS_MAX_S, or undated on a gated row
    placed: int  # step 4, plus a vehicle the box rejected whose trip N2 placed
    # step 5: nothing honest left to draw (design Q7's count), plus a vehicle the box
    # rejected that nothing placed, whose own fix is past OBS_MAX_S
    suppressed: int


class SystemFreshness(BaseModel):
    """One subsystem's own freshness inside an aggregate envelope (C2).

    THE ONE PER-SYSTEM CONTRACT, defined here and consumed everywhere. An
    aggregate endpoint fans out over several upstream systems (subway: 8 feed
    groups; railroad: LIRR + MNR; alerts: 5 systems) and a partial failure is
    still a SUCCESSFUL poll, so the envelope's top-level fetched_at only means
    "this poll ran". It says nothing about whether any particular system's data
    was refreshed. This block is what does: each system reports the age of ITS
    OWN data, and the two timestamps diverge exactly when something is wrong.

    NO ERROR TEXT LIVES HERE, deliberately. `ok` plus the age carry the whole
    rider-facing signal, and sanitized failure detail stays in /api/status, which
    keeps the leak surface exactly where it already was rather than widening it
    to every live envelope.
    """

    # This system's last poll that DECODED. Frozen while the system is failing,
    # which is the entire point: compare it with the envelope's fetched_at to see
    # how far behind this system has fallen.
    fetched_at: float | None
    # THIS SYSTEM'S OWN CONTENT TIME, mirroring the envelope field it is the
    # per-system version of, exactly as fetched_at above mirrors the envelope's.
    #
    # WITHOUT IT THE OTHER FOUR FIELDS CANNOT EXPRESS AN OLD-BUT-SUCCESSFUL FEED,
    # which is the defect F03 named. Every one of them describes OUR RELATIONSHIP
    # WITH THE PROVIDER: when we last decoded it, whether it is failing, whether we
    # are carrying it forward, which routes it covers. None is about the age of
    # what the provider SENT, so a system can report ok=True, fetched_at one second
    # ago and retained_since None while serving ten-minute-old content, and the
    # reproduction measures exactly that. fetched_at minus this is _feed_age
    # applied per system instead of per envelope.
    #
    # NULL IS A REAL ANSWER AND NOT A HOLE. A system whose header is not a usable
    # freshness signal reports None here rather than a number that would mislead:
    # Metro-North is the standing case (feeds.RAILROAD_FRESHNESS_SYSTEMS states the
    # exclusion once and this block inherits it rather than restating it), and so is
    # any system that has not yet decoded anything.
    feed_timestamp: float | None = None
    # False while the system failed its most recent poll. NOTE the deliberate
    # difference from *FeedHealth.ok in this module, which is an integer COUNT of
    # healthy feeds; this is a per-system boolean. They are different models with
    # different audiences: those are operator counts on /api/status, this is the
    # rider-facing per-system flag on the live envelopes.
    ok: bool
    # The instant this system began failing, while it is inside the retention window:
    # feeds.merge_system_generations records it WHETHER OR NOT anything was carried. Null
    # when the system is fresh. IT DOES NOT MEAN "SOMETHING IS HELD", and nothing may read
    # it so (Amendment 1, A1.4 and Q2): it is set for a system that has never decoded and
    # so holds nothing, and once the retention cap has dropped a system's data it reads
    # null for the one poll the cap fires on and is set again on the next, because the
    # capped branch records no clock and the next poll starts one (H4 on the 2026-10-12
    # record's live list), so a long outage cycles every FEED_RETENTION_MAX_S while
    # carrying nothing. Whether a system has ever decoded is fetched_at (null: never);
    # what is held is the rows, each marked `retained`. Retention itself is unchanged.
    retained_since: float | None
    # WHICH ROUTES THIS SYSTEM'S CURRENT DATA COVERS. Populated by the SUBWAY only,
    # and it is not a freshness field: it is the join key the client needs to point
    # this block at the markers it describes. A subway train carries a route_id and
    # nothing that names its feed group, so without this the client could know that
    # the ACE group is stale and still have no way to tell which trains were its.
    # The alternative was duplicating the backend's group table in JavaScript, which
    # would then drift from SUBWAY_FEED_URLS silently.
    #
    # Derived per poll from the by-group partition (the routes actually present in
    # this system's served data), so it needs no hand-maintained table and stays
    # true for retained data: a carried-forward group still lists its routes, and a
    # group the retention cap has emptied lists none, which is correct because it has
    # no markers left to describe. Null on the railroad and alerts blocks, whose
    # entities already carry their own system name. The route-to-group table Amendment 1
    # added (feeds.SUBWAY_ROUTE_GROUPS) answers another question, which groups a station
    # expects, and this field does not read it: it stays what the feed actually served.
    routes: list[str] | None = None
    # WHAT THE POSITION LADDER DID WITH THIS SYSTEM'S VEHICLES (contract 6.3), populated
    # on the railroad blocks only. It rides here, on the envelope the rider's client
    # already reads, because the suppression count has to reach the status line and the
    # client never fetches /api/status, which carries the same counts for the monitor as a
    # sibling key of its own (railroad_positions). The same last-known rule as fetched_at
    # and feed_timestamp: a failed system keeps the counts of its last decode. Null on
    # every system without a ladder (the subway groups, the alert feeds) and on a railroad
    # block before its first decode. A railroad station board's block is its system's
    # block verbatim, so it carries the same counts, which nothing renders there.
    positions: PositionSteps | None = None


def _without_unnamed_generations(body: dict) -> dict:
    """A served envelope with no null `static_generations` key (Release 2, Step 3): the field
    is on the wire only when it names a stamp, the convention `identity` keeps on NJ Transit's
    rows. The page reads an absent field and a null one alike, as an envelope that names no
    stamp, so nothing it does changes; and the goldens that capture a served envelope with no
    decoded rows behind it (q10_first_poll_boards.json's boards) stay byte for byte what they
    were."""
    if body.get("static_generations") is None:
        body.pop("static_generations", None)
    return body


class _NamesItsGenerations(BaseModel):
    """What an envelope or a board that carries `static_generations` is served through. THE FIELD
    IS EACH MODEL'S OWN AND ITS LAST, never this base's: a base's fields come first on the wire,
    and the bytes before the new member are the ones a client was already sent (the design's
    "Open at the build", items 81 and 91)."""

    @model_serializer(mode="wrap")
    def _unnamed_generations_are_unsaid(self, handler: SerializerFunctionWrapHandler):
        return _without_unnamed_generations(handler(self))


class SubwayFeed(_NamesItsGenerations):
    fetched_at: float | None
    feed_timestamp: float | None  # oldest content time across subway feeds
    served_at: float  # this response's build time (see cache.py)
    data: list[Train]
    # Keyed by feed group ("ACE", "BDFM", ...). Optional so the field can be
    # added without breaking a client that predates it; absent only on an
    # envelope built before the first poll recorded any group.
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 4c ("Open at the build" item 81): archive ("subway") to the stamp of the
    # generation the trains in THIS answer were decoded under, the first 16 hexadecimal digits of
    # its content digest, never the newest one's. One, whatever the groups: at a swap a failed
    # group's retained trains are dropped, not carried across. The page replaces its subway
    # tables when this differs from theirs, and joins trains to them only while the two agree.
    # Null when no decoded rows are held, and then left off the wire.
    static_generations: dict[str, str] | None = None


class RailroadFeed(_NamesItsGenerations):
    fetched_at: float | None
    # LIRR's feed-generation time; MNR's header is a lagging shared clock that
    # does not track publish time, so it is not used as a freshness signal (see
    # feeds.RAILROAD_FRESHNESS_SYSTEMS).
    feed_timestamp: float | None
    served_at: float  # this response's build time (see cache.py)
    data: list[RailroadTrain]
    systems: dict[str, SystemFreshness] | None = None  # keyed "LIRR" / "MNR"
    # Release 2, Step 4c (item 81): archive to stamp, as SubwayFeed's, EACH SYSTEM BY ITSELF:
    # "railroad_LIRR" and "railroad_MNR" are two archives, swapped apart. A system whose rows were
    # decoded under no schedule (GPS alone, its own not loaded) is left out.
    static_generations: dict[str, str] | None = None


class RouteGeometry(BaseModel):
    route: str
    directions: list[list[list[float]]]


class SubwayRoute(BaseModel):
    route: str
    polylines: list[list[list[float]]]


class RailroadRoute(BaseModel):
    system: str  # "LIRR" or "MNR" (route ids collide across systems)
    route: str
    name: str | None  # rider-facing route name from routes.txt, null when absent
    # THE FEED'S OWN COLOURS, carried exactly as routes.txt publishes them: hex
    # digits with no leading "#", case untouched, None when the column is blank or
    # absent. Both feeds fill both columns on every route (the numbers are on
    # railroad_static._parse_routes, which reads them).
    #
    # BOTH DEFAULT TO None, which the other fields deliberately do not, so the wire
    # shape is ADDITIVE: a payload built before these existed still validates. That
    # matters because the endpoint's answer is client-cached for an hour (at the URL
    # that names its publication, since Step 4c), so a client holding yesterday's
    # payload must not start failing on a field the server has only just begun to
    # send. The defaults are not an invitation for
    # the builder to omit them; test_models' field-set lock requires every builder
    # entry to carry both.
    color: str | None = None
    text_color: str | None = None
    polylines: list[list[list[float]]]


class SubwayStop(BaseModel):
    id: str
    name: str | None
    lat: float
    lon: float
    # Route ids serving this station (H5), derived from stop_times -> trips; the
    # station popup joins route-scoped alerts for these. Defaults to [] so an
    # older client and a pre-index warmup both stay valid.
    routes: list[str] = []
    # The station COMPLEX this stop belongs to (claude/subway-hub-definition): the
    # smallest station id among the stops transfers.txt joins it to, or the stop's own
    # id when no row names it. The frontend's hub predicate reads the trunks served
    # across the whole complex, which is what puts a ring on Times Square and takes it
    # off a shared-track local. None when no complex index is loaded, which is not the
    # same claim as "a complex of one", so the two are kept apart on the wire.
    # ADDITIVE, for the reason RailroadRoute.color gives: the payload is client-cached,
    # and a client holding yesterday's must not fail on a field the server has only
    # just begun to send.
    complex_id: str | None = None


class RailroadStop(BaseModel):
    system: str  # "LIRR" or "MNR" (stop_id namespaces are independent)
    id: str
    name: str | None
    lat: float
    lon: float
    routes: list[str] = []  # route ids serving this stop (H5)


class Arrival(BaseModel):
    route_id: str | None
    trip_id: str
    arrival: float  # absolute epoch seconds
    # A PREDICTION IS AN OBSERVATION, which is the whole reason these rows carry
    # the pair: the countdown a rider reads is arithmetic on `arrival`, so it is
    # only as current as the prediction behind it, and nothing in this payload used
    # to say when that was. No subway trip update carries a timestamp of its own
    # (0 of 160 on the committed capture), so observed_at here is the header of the
    # FEED GROUP that produced the row.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class RailroadArrival(BaseModel):
    route_id: str | None
    trip_id: str
    arrival: float  # absolute epoch seconds
    train_num: str | None  # rider-facing train number, null when no vehicle joins
    # LIRR rows carry the trip update's own timestamp (127 of 132 on the committed
    # capture carry one); Metro-North rows carry null, for the same reason its
    # trains do.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class StationArrivals(_NamesItsGenerations):
    fetched_at: float | None
    station_id: str
    station_name: str | None
    # Keyed by "Northbound" / "Southbound"; both keys always present.
    directions: dict[str, list[Arrival]]
    # THE CLOCKS THE FIVE ARRIVALS ENVELOPES NEVER HAD (contract 4.1). Every vehicle
    # envelope in this module carries the full feed_timestamp / fetched_at /
    # served_at triple and a systems map; all five of these carried fetched_at
    # alone, which is one design error committed five times rather than one system's
    # bug.
    #
    # feed_timestamp is THE CONTENT CLOCK F03 NAMED, and this is the ONE envelope the
    # contributor rule is written for: a subway station is served by several feed
    # groups at once. The worst contributor answers, a group not expected at this
    # station, with no rows here, does not participate, and one contributor that
    # cannot be dated makes the answer None rather than letting the others speak for it.
    #
    # served_at exists so a stuck poller is visible (it keeps moving while fetched_at
    # holds; THE THREE TIMESTAMPS in cache.py), and the systems map is what lets a
    # board say WHICH contributor is behind rather than only that one is. All three
    # are optional-with-a-default for the wire reason, and the handlers always set
    # served_at: test_every_arrivals_endpoint_stamps_served_at pins that a served
    # response never carries None for it, on every one of the five.
    #
    # THE systems MAP KEEPS ITS TYPE AND CHANGED ITS MEANING (Amendment 1, Q1 and Q2). It
    # names the groups this station EXPECTS, read from its static routes through the
    # route-to-group table (feeds.SUBWAY_ROUTE_GROUPS), united with any group that has
    # rows indexed here, and a group that has never decoded in this process is among them
    # as a block reading fetched_at null and ok false. It used to name only the groups
    # with rows indexed here, so a failed group whose last row had expired or been capped
    # left it, and the board read exactly as fresh empty service's while /api/status
    # listed the group failed (A03). Null only where nothing takes part, which on the live
    # index is no station (cache._contributing_systems).
    feed_timestamp: float | None = None
    served_at: float | None = None
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 4c (item 82): the ONE generation this board is answered from, and what a
    # request's `g` is judged by: the one its trains were decoded under, or, for a station only
    # the newest schedule names, the newest, whose board carries none of those trains. Null, and
    # left off the wire, where no generation is recorded for the trains held.
    static_generations: dict[str, str] | None = None


class RailroadStationArrivals(_NamesItsGenerations):
    fetched_at: float | None
    system: str
    stop_id: str
    stop_name: str | None
    # Bucket keys are asymmetric and only present when they have trains: LIRR uses
    # "Outbound"/"Inbound" (from direction_id), MNR and direction-less LIRR trips
    # use "Trains". An empty dict means nothing upcoming.
    directions: dict[str, list[RailroadArrival]]
    # THE CLOCKS THE FIVE ARRIVALS ENVELOPES NEVER HAD (contract 4.1). Every vehicle
    # envelope in this module carries the full feed_timestamp / fetched_at /
    # served_at triple and a systems map; all five of these carried fetched_at
    # alone, which is one design error committed five times rather than one system's
    # bug.
    #
    # feed_timestamp is THE CONTENT CLOCK F03 NAMED. A railroad station belongs to
    # exactly ONE system, so there is no union to take: this is that system's own
    # content time, and it is None for Metro-North, whose header is not a usable
    # freshness signal at all (feeds.RAILROAD_FRESHNESS_SYSTEMS).
    #
    # served_at exists so a stuck poller is visible (it keeps moving while fetched_at
    # holds; THE THREE TIMESTAMPS in cache.py), and the systems map is what lets a
    # board say WHICH contributor is behind rather than only that one is. All three
    # are optional-with-a-default for the wire reason, and the handlers always set
    # served_at: test_every_arrivals_endpoint_stamps_served_at pins that a served
    # response never carries None for it, on every one of the five.
    feed_timestamp: float | None = None
    served_at: float | None = None
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 4c (item 82): the ONE generation this board is answered from, its own
    # system's, as on StationArrivals, and what a request's `g` is judged by: that one stamp, or
    # the pair of both systems' the page asked by before Step 4c, by its own system's half
    # (item 94).
    static_generations: dict[str, str] | None = None


# PATH realtime (13b placement + 13d identity): trains placed at their next
# station from the community bridge feed, plus a per-station arrivals index.
# PATH ids stay in their own namespace (numeric PATH stop ids collide with MTA
# numeric ids across systems). The bridge's own trip ids are UNSTABLE across
# upstream refreshes and display-poor (see path_static's module docstring), so
# 13d dropped them from this payload entirely: `id` is the backend-minted
# synthetic identity (feeds.match_path_identities), stable across polls, which
# the frontend keys its markers on. prev_* is populated only after an observed
# advance (the matcher's branch 2) and drives the same glide contract the
# subway v2 payload feeds trainLatLng; a freshly-minted identity carries null
# anchors and renders placed at its station.
class PathTrain(BaseModel):
    id: str
    route_id: str | None
    latitude: float  # next/current station, the static placement (no GPS in this feed)
    longitude: float
    stop_id: str
    stop_name: str | None
    direction: str | None  # "To New York" / "To New Jersey", null when the feed omits it
    prev_lat: float | None
    prev_lon: float | None
    prev_time: float | None
    next_time: float | None
    # observed_at is the bridge entity's OWN TripUpdate.timestamp, not the
    # envelope's feed_timestamp. The envelope carries the bridge's write time,
    # which advances every regeneration whether or not anything upstream moved
    # (see PathFeed below), so an age computed from it can never fire. The
    # per-entity stamp can, and does: 12 of 55 entities on the committed rush
    # capture are already more than 90 seconds old.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class PathFeed(_NamesItsGenerations):
    fetched_at: float | None
    # The bridge's WRITE time: it advances every regeneration (~15s) even when
    # the entity content is unchanged, so it signals "bridge alive", not
    # "upstream refreshed". Unchanged content across polls is normal for PATH.
    feed_timestamp: float | None
    served_at: float  # this response's build time (see cache.py)
    trains: list[PathTrain]
    # Release 2, Step 4c (item 81): "path" to the stamp of the generation these rows were decoded
    # under, as SubwayFeed's.
    static_generations: dict[str, str] | None = None


class PathArrival(BaseModel):
    # Deliberately NO trip id, unlike RailroadArrival: the bridge's hashes are
    # unstable across upstream refreshes and display-poor, and since the 13d
    # cleanup they appear in no served payload anywhere.
    route_id: str | None
    arrival: float  # absolute epoch seconds
    # The producing entity's own TripUpdate.timestamp, as for PathTrain.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class PathStationArrivals(_NamesItsGenerations):
    fetched_at: float | None
    stop_id: str
    stop_name: str | None
    # Keys are "To New York" / "To New Jersey" (from direction_id) with
    # "Trains" as the direction-less residual, present only when populated
    # (the railroad bucket discipline); {} means nothing upcoming.
    directions: dict[str, list[PathArrival]]
    # THE CLOCKS THE FIVE ARRIVALS ENVELOPES NEVER HAD (contract 4.1). Every vehicle
    # envelope in this module carries the full feed_timestamp / fetched_at /
    # served_at triple and a systems map; all five of these carried fetched_at
    # alone, which is one design error committed five times rather than one system's
    # bug.
    #
    # feed_timestamp is THE CONTENT CLOCK F03 NAMED, taken from the ROWS rather than
    # from this envelope's siblings: PATH is one feed, its one block carries no content
    # clock, and the cache entry's own clock is the bridge's WRITE time, which advances
    # every regeneration whether or not anything upstream moved (see
    # _oldest_row_observed_at).
    #
    # served_at exists so a stuck poller is visible (it keeps moving while fetched_at
    # holds; THE THREE TIMESTAMPS in cache.py), and the systems map is what lets a
    # board say WHICH contributor is behind rather than only that one is. All three
    # are optional-with-a-default for the wire reason, and the handlers always set
    # served_at: test_every_arrivals_endpoint_stamps_served_at pins that a served
    # response never carries None for it, on every one of the five.
    feed_timestamp: float | None = None
    served_at: float | None = None
    # THE systems MAP NAMES PATH'S ONE SYSTEM ON EVERY ANSWER since Amendment 1's Q10,
    # where it was always null: `ok` is then a field of the board, fetched_at null and ok
    # false meaning the feed has never decoded in this process, the 200 a failed first
    # poll now answers in place of a 502 carrying the upstream's error text.
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 4c (item 82): the ONE generation this board is answered from, and what a
    # request's `g` is judged by, as on StationArrivals.
    static_generations: dict[str, str] | None = None


class PathFeedHealth(BaseModel):
    total: int  # 1: PATH is a single bridge feed
    ok: int
    failed: list[str]  # ["PATH"] when the last poll failed, else []
    # Entities the last successful poll dropped because NO stop id resolved to
    # a known parent station: nonzero means the bridge and the static stops
    # table disagree (a station renumber or a lagging 13a snapshot) and those
    # trains are silently missing from the map. Defaulted because the
    # failure-branch health dicts carry no count (no decode ran).
    unresolved: int = 0


# PATH static (13a): station markers and route geometry.
class PathStop(BaseModel):
    id: str
    name: str | None
    lat: float
    lon: float
    routes: list[str] = []  # route ids serving this station (H5)


class PathRoute(BaseModel):
    id: str
    name: str | None  # rider-facing route name from routes.txt, null when absent
    color: str | None  # route_color hex (no '#') verbatim from routes.txt
    text_color: str | None  # route_text_color hex, same treatment
    # The modal polyline(s) for the route: one per direction that survives the
    # reverse-direction dedup (usually one), as [[lat, lon], ...] lists.
    shape: list[list[list[float]]]


# NYC Ferry static (14a): station markers and route geometry. Flatter than
# PATH (no parent/child split), and the marker carries a wheelchair flag that
# is display-relevant to a later phase. Ferry stop ids are short numerics that
# collide with MTA and PATH ids, so ferry data stays in its own namespace.
class FerryStop(BaseModel):
    id: str
    name: str | None
    lat: float
    lon: float
    wheelchair: bool  # GTFS wheelchair_boarding == 1 (accessible), else False
    routes: list[str] = []  # route ids serving this dock (H5)


class FerryRoute(BaseModel):
    id: str
    name: str | None  # route_long_name from routes.txt, null when absent
    color: str | None  # route_color hex (no '#') verbatim from routes.txt
    text_color: str | None  # route_text_color hex, same treatment
    # The modal polyline(s) for the route: one per direction that survives the
    # reverse-direction dedup, as [[lat, lon], ...] lists.
    shape: list[list[list[float]]]


# NJ Transit Rail static (15a): station markers from the credentialed RailData
# GTFS. NJT stop ids are small integers (1..176) that collide heavily with MTA,
# PATH and ferry ids (stop_id 112 names four different places across our feeds), so
# NJT data stays in its own namespace like every other system's.
class NjtStop(BaseModel):
    id: str
    name: str | None
    lat: float
    lon: float
    routes: list[str] = []  # route ids serving this station (H5)
    # NO wheelchair FIELD, unlike FerryStop, and the absence is deliberate: NJ
    # Transit's GTFS carries no accessibility data anywhere, and a hardcoded False
    # would read as an affirmative "not accessible" the feed never published.


class NjtRoute(BaseModel):
    """One NJ Transit rail line's drawable geometry (15c).

    Mirrors RailroadRoute, including the two colour fields. There is no `system`
    field: NJ Transit is one system whose route ids are its own namespace, so
    nothing here needs the (system, route) key the railroad model carries.

    THIS DOCSTRING USED TO SAY the colour fields were here "because unlike the LIRR
    and Metro-North feeds this one publishes route_color". THAT WAS WRONG, and is
    corrected on claude/railroad-route-colors. Both MTA railroad feeds publish
    route_color on every route, and route_text_color too; what was actually true is
    only that this project had chosen not to read theirs. The two feeds are now
    read the same way, and RailroadRoute carries the same two fields.

    WHERE NJ TRANSIT REALLY DOES DIFFER is route_text_color, and in the opposite
    direction from what the old sentence implied: it is empty on all twelve NJT
    routes, while LIRR and Metro-North fill it on every route. So a renderer should
    PREFER a railroad text_color and must compute its own for NJ Transit.

    MEASURED 2026-09-19, AND "TRUST" WAS TOO STRONG (map redesign stage MR3, finding N1):
    of the 19 (route_color, route_text_color) pairs the two railroad feeds publish, only
    ELEVEN carry 4.5:1. Four are a readable fill under an unreadable ink (Babylon 3.71,
    Oyster Bay 2.92, Long Beach 2.98, Hudson 3.65, all white on a mid-tone) and four are
    the New Haven family's shared EE0034, which NO ink clears (white 4.48, dark 3.88).
    So a renderer should PREFER the agency's ink and verify it, which is what the map's
    railBranchPaint does: it keeps the published ink where it clears, recomputes one where
    the fill is readable and the ink is not, and moves the FILL one percent only where
    neither ink can work.
    """

    route: str
    name: str | None  # long_name, else short_name, else null (from routes.txt)
    # THE FEED'S OWN route_short_name, carried verbatim, null when the column is blank.
    # Added on claude/mr3-rail, which is the stage that needed it: the map's commuter rail
    # tag prints a short branch code, the brief's section 6 says NJ Transit's comes from this
    # column rather than from a hand-written table ("the app already serves the real ids and
    # names ... Build from these; do not hand-table"), and the parser has read it since 15c
    # while the builder dropped it. Without it the tag falls back to the route id, so a
    # Northeast Corridor train reads "9" instead of "NEC".
    #
    # SEPARATE FROM `name`, which is long_name-else-short_name and therefore cannot answer
    # this: on all twelve routes the long name is present, so `name` is never the short one.
    # Optional with a None default, so the wire shape is additive exactly as the two colour
    # fields are.
    short_name: str | None = None
    # THE FEED'S OWN COLOURS, carried exactly as published. route_color is set on
    # all twelve routes; route_text_color is EMPTY on all twelve (probed
    # 2026-08-05), so text_color is null in practice and a renderer must compute a
    # readable ink itself rather than trusting the feed to supply one. Both stay
    # None-able so a publication that starts filling text_color needs no change
    # here, and neither is defaulted: inventing a colour the feed never published
    # would hide that it said nothing.
    color: str | None
    text_color: str | None
    polylines: list[list[list[float]]]


# HOW AN NJ TRANSIT ROW'S IDENTITY WAS COME BY, when it was not a clean join of its
# trip_id to the schedule (feeds.njt._identity). ABSENT ON A CLEAN JOIN, on the wire as
# in the decode, so a row the schedule speaks for is served byte for byte as it was
# before the mark existed.
#
#   refuted    the trip joined and the train contradicts the join, so its number is
#              entity.id and its destination its own last stop
#   unjoined   the trip is not in the schedule, or names none (every ADDED trip)
NjtIdentity = Literal["refuted", "unjoined"]


def _without_unmarked_identity(row: dict) -> dict:
    """A served row with no null `identity` key: the one way both row models leave a
    clean join unmarked rather than marked with nothing."""
    if row.get("identity") is None:
        row.pop("identity", None)
    return row


# NJ Transit Rail realtime (15b). SCHEDULE-DERIVED, never GPS: every position
# below is computed from the TripUpdates feed's own times against 15a's stop
# coordinates, because NJ Transit's vehicle positions feed is deliberately not
# fetched (the reasoning and its numbers are at the poller registry in
# pollers.py). A consumer must treat these as derived, which is what `status`
# makes checkable rather than implicit.
class NjtTrain(BaseModel):
    # The trip_id where there is one (measured stable at 100% across polls), and
    # "njt:<entity.id>" where there is not, which is every ADDED trip. Never empty:
    # the decoder's fallback chain is what a consumer keying a map by this relies on.
    id: str
    trip_id: str
    route_id: str | None
    # Static headsign when the trip joins 15a's index and the train does not contradict
    # the join; otherwise (a refuted join, a trip the schedule does not have, which is
    # every ADDED one, or a joined one whose headsign is blank, which none seen is) the
    # name of the stop the train's own update ends at (feeds.njt._destination).
    # `identity` below names the first two.
    headsign: str | None
    train_num: str | None  # entity.id, and the schedule's trip_short_name where they agree
    latitude: float
    longitude: float
    # "at-station" while inside the dwell window (arrival <= now < departure),
    # "approaching" before the first listed stop, "in-transit" on the straight
    # segment between two stops. The straight segment is this phase's accepted
    # limit; shape-following is 15c's line-drawing decision.
    status: str
    stop_id: str | None  # where it is, or the stop it is heading for
    stop_name: str | None
    delay: int | None  # seconds, from the feed; absolute times remain authoritative
    # Interpolation anchors, so 15c can glide between polls exactly as it does for
    # every other system. Null while dwelling (there is nothing to glide along).
    prev_lat: float | None
    prev_lon: float | None
    prev_time: float | None
    next_time: float | None
    # observed_at is the TripUpdates HEADER, because NJ Transit dates nothing else:
    # it sends no vehicle feed at all and none of its trip updates carries a
    # timestamp. The header is a good clock (generation every ~11.8s, lag 9s to 23s
    # at peak; THE FRESHNESS BUDGET, DERIVED in feeds/njt.py is the working), which
    # is why this row is age-gated on it while Metro-North's is not gated at all.
    # provenance is `placed` while dwelling and `estimated` on the interpolated
    # segment, which is a DIFFERENT question from `status` above: that is motion,
    # this is derivation, and all three motion states are one or the other of
    # these two.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"
    identity: NjtIdentity | None = None

    @model_serializer(mode="wrap")
    def _clean_join_is_unmarked(self, handler: SerializerFunctionWrapHandler):
        return _without_unmarked_identity(handler(self))


class NjtFeed(_NamesItsGenerations):
    fetched_at: float | None
    feed_timestamp: float | None  # the TripUpdates header time
    served_at: float  # this response's build time (see cache.py)
    trains: list[NjtTrain]
    # Keyed "njt", a single-entry block. A degenerate map for one system is
    # deliberate rather than a scalar: C2's contract is that a client reads the
    # same per-system shape from every envelope, and NJ Transit being one system
    # today is not a reason to make its client code special.
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 3 (the design's 3.7 and 4.4, "Open at the build" items 18 and 22): the
    # stamp of the generation these rows were decoded under, by archive ("njt"), the first 16
    # hexadecimal digits of its content digest. Null when no decoded rows are held. The page
    # replaces its NJ Transit tables when this differs from theirs, and joins rows to them
    # only while the two agree. Optional with a null default, as `systems` is, and left off
    # the wire when null (_without_unnamed_generations).
    static_generations: dict[str, str] | None = None


class NjtArrival(BaseModel):
    train_num: str | None
    route_id: str | None
    headsign: str | None
    # Both times, because a departure board shows both and the dwell window that
    # places the train is derived from the pair. Either may be null at an origin
    # or a terminal; a row where both are null is never emitted.
    arrival: float | None
    departure: float | None
    delay: int | None
    trip_id: str
    # The TripUpdates header, as for NjtTrain: nothing else in this feed is dated.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"
    identity: NjtIdentity | None = None

    @model_serializer(mode="wrap")
    def _clean_join_is_unmarked(self, handler: SerializerFunctionWrapHandler):
        return _without_unmarked_identity(handler(self))


class NjtStationArrivals(_NamesItsGenerations):
    fetched_at: float | None
    stop_id: str
    stop_name: str | None
    # FLAT and chronological, not bucketed by direction or route: every row
    # carries its own route and headsign, and a board reads by time. CANCELED
    # trips and SKIPPED stops are already excluded upstream in the decoder, so no
    # consumer can reconstruct a phantom from this list.
    arrivals: list[NjtArrival]
    # THE CLOCKS THE FIVE ARRIVALS ENVELOPES NEVER HAD (contract 4.1). Every vehicle
    # envelope in this module carries the full feed_timestamp / fetched_at /
    # served_at triple and a systems map; all five of these carried fetched_at
    # alone, which is one design error committed five times rather than one system's
    # bug.
    #
    # feed_timestamp is THE CONTENT CLOCK F03 NAMED. NJ Transit is one system, so this
    # is its own header, which is the only clock behind every row here and a good one
    # (9s to 23s of lag at peak, measured).
    #
    # served_at exists so a stuck poller is visible (it keeps moving while fetched_at
    # holds; THE THREE TIMESTAMPS in cache.py), and the systems map is what lets a
    # board say WHICH contributor is behind rather than only that one is. All three
    # are optional-with-a-default for the wire reason, and the handlers always set
    # served_at: test_every_arrivals_endpoint_stamps_served_at pins that a served
    # response never carries None for it, on every one of the five.
    feed_timestamp: float | None = None
    served_at: float | None = None
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 3 ("Open at the build" items 22 and 23): the stamp of the generation this
    # board is answered from, and the one a `g` is judged by: the one its rows were decoded
    # under, as on NjtFeed, or, since Step 4c, for a stop only the newest schedule names, the
    # newest (item 83).
    static_generations: dict[str, str] | None = None


# NYC Ferry realtime (14b): live GPS boats from the VehiclePositions feed and a
# per-dock arrivals index from the TripUpdates feed. Both feeds carry an empty
# route_id, so route_id is recovered by joining trip_id through 14a's static
# trip -> route map; a boat whose trip_id does not join keeps its position with
# route_id null (never dropped over a metadata miss). Ferry ids stay in their own
# namespace (short numerics collide with MTA and PATH ids).
class FerryBoat(BaseModel):
    id: str  # vehicle descriptor id, stable across polls
    label: str | None  # hull name (e.g. "H201"), null when absent
    trip_id: str  # a real, stable schedule id (unlike PATH's unstable hashes)
    route_id: str | None  # from the static trip -> route join, null on a miss
    latitude: float  # real GPS position (not a station projection)
    longitude: float
    # Raw feed speed, unit undocumented (0-13 observed, plausibly m/s): passed
    # through without conversion rather than served in a guessed unit. Null when
    # the feed omits it.
    speed: float | None
    # VehicleStopStatus enum name (STOPPED_AT when docked, IN_TRANSIT_TO /
    # INCOMING_AT under way), null when the feed omits it. bearing is deliberately
    # absent: the feed always reports 0.0, so serving it would be a lie.
    status: str | None
    # Q1'S RENAME, AND BOTH KEYS SHIP FOR ONE RELEASE. `updated_at` is the field
    # this contract turned out to have already built, correctly, on exactly one
    # system: the ferry decoder has read vehicle.timestamp and served it under this
    # name since 14b, and no frontend surface has ever read it. 6.1 gives it the
    # contract's name and keeps the old one beside it so a client holding the
    # previous payload shape is not broken by the rename. They carry the SAME
    # VALUE, pinned by a test, and `updated_at` is dropped a release from now.
    updated_at: float | None  # per-vehicle content time; == observed_at (Q1)
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class FerryFeed(_NamesItsGenerations):
    fetched_at: float | None  # this server's poll time
    feed_timestamp: float | None  # the VehiclePositions feed header time
    served_at: float  # this response's build time (see cache.py)
    boats: list[FerryBoat]
    # Release 2, Step 4c (item 81): "ferry" to the stamp of the generation these rows were decoded
    # under, as SubwayFeed's.
    static_generations: dict[str, str] | None = None


class FerryArrival(BaseModel):
    route_id: str | None  # from the static trip -> route join, null on a miss
    trip_id: str  # real schedule id, exposed (unlike PathArrival)
    # Docks report BOTH times (a dwell): arrival is when the boat reaches the
    # dock, departure when it leaves. Either may be null (an origin dock has no
    # arrival, a terminal no departure), but never both on a kept row.
    arrival: float | None
    departure: float | None
    # THE TRIPUPDATES HEADER, NOT THE BOAT CLOCK, and the distinction is the one the
    # audit's F03 remedy named. The two ferry feeds are separate with separate
    # clocks: VehiclePositions dates every boat, TripUpdates dates nothing (0 of 50
    # on the committed capture), and the envelope's feed_timestamp is the
    # VehiclePositions header. A dock row aged against the boat clock would be aged
    # against a feed it did not come from.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class FerryStationArrivals(_NamesItsGenerations):
    fetched_at: float | None
    stop_id: str
    stop_name: str | None
    # Bucketed BY ROUTE NAME (the feed carries no direction_id, and route reads
    # better at a multi-route dock), present only when populated; an empty dict
    # means nothing upcoming. A join-missed trip lands in a "Ferry" residual bucket.
    routes: dict[str, list[FerryArrival]]
    # THE CLOCKS THE FIVE ARRIVALS ENVELOPES NEVER HAD (contract 4.1). Every vehicle
    # envelope in this module carries the full feed_timestamp / fetched_at /
    # served_at triple and a systems map; all five of these carried fetched_at
    # alone, which is one design error committed five times rather than one system's
    # bug.
    #
    # feed_timestamp is THE CONTENT CLOCK F03 NAMED, taken from the ROWS: the ferry is
    # one all-or-nothing feed pair whose one block carries no content clock, and this
    # envelope's own clock is the VehiclePositions header, which dates the BOATS rather
    # than the dock predictions these rows came from (see _oldest_row_observed_at).
    #
    # served_at exists so a stuck poller is visible (it keeps moving while fetched_at
    # holds; THE THREE TIMESTAMPS in cache.py), and the systems map is what lets a
    # board say WHICH contributor is behind rather than only that one is. All three
    # are optional-with-a-default for the wire reason, and the handlers always set
    # served_at: test_every_arrivals_endpoint_stamps_served_at pins that a served
    # response never carries None for it, on every one of the five.
    feed_timestamp: float | None = None
    served_at: float | None = None
    # THE systems MAP NAMES THE FERRY'S ONE SYSTEM ON EVERY ANSWER since Amendment 1's Q10,
    # where it was always null: `ok` is then a field of the board, fetched_at null and ok
    # false meaning the pair has never decoded in this process, the 200 a failed first
    # poll now answers in place of a 502 carrying the upstream's error text.
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 4c (item 82): the ONE generation this board is answered from, and what a
    # request's `g` is judged by, as on StationArrivals.
    static_generations: dict[str, str] | None = None


class FerryFeedHealth(BaseModel):
    total: int  # 1: the two ferry endpoints are polled as one all-or-nothing feed
    ok: int
    failed: list[str]  # ["ferry"] when the last poll failed, else []


class NjtFeedHealth(BaseModel):
    total: int  # 1: NJ Transit's trip updates are one feed
    ok: int
    failed: list[str]  # ["njt"] when the last poll failed, else []
    # What the last successful decode found about its trains' identities
    # (feeds.njt.IdentityReport), NULL on a failed poll: no decode ran, so there is no
    # count, and a 0 there would read as "no disagreements" to an operator sampling it for
    # drift (the adversarial round of Amendment 1's Step 3, its F14). Unlike PathFeedHealth's
    # `unresolved`, which defaults to 0 for the same failure dicts and predates this.
    #
    # FIVE NUMBERS WHERE THERE WAS ONE (`cross_check_failures`), because the one added
    # three kinds together and could not say which: 41 wrong train numbers and 41 entities
    # with no identity are different faults with different fixes, and a count of either
    # means nothing without how many trips could be checked at all.
    joined: int | None = None  # running trip updates whose trip_id is in the schedule
    checked: int | None = None  # of those, both sides carry a train number to compare
    number_mismatches: int | None = None  # of those, the train contradicts the join
    no_identity: int | None = None  # neither a trip_id nor an entity.id
    repeated_identity: int | None = None  # an identity an earlier entity already has
    # THE GENERATION THESE COUNTS WERE DECODED UNDER (Release 2, Step 1; the design's 3.5),
    # by its content digest (static_archives.njt.generation.content). Null on a failed
    # poll, which decoded nothing. Beside the counts because a swap changes what they
    # measure: the same trains counted against another publication.
    generation: str | None = None
    # THE TWO WITNESSES' COUNTS (Release 2, Step 2; the design's 3.8, feeds.njt.
    # WitnessCounts), served so Q8's and Q9's provisional numbers can be revisited. Null on
    # a failed poll, and where no witness read the body (witness_error says when one
    # raised). The MISS: trip updates kept after CANCELED and DELETED, those marked ADDED,
    # and those whose trip id is present and the held schedule lacks.
    running: int | None = None
    added: int | None = None
    missed: int | None = None
    # The stop witness: trips with a call at a stop id the held table lacks, those calls,
    # the consecutive calls measured for speed and those above 250 km/h under the held
    # table's places.
    absent_stop_trips: int | None = None
    absent_stop_calls: int | None = None
    measured_pairs: int | None = None
    fast_pairs: int | None = None
    # Why the witnesses read nothing on a poll that decoded: what failed and the
    # exception's type, never its text. Null when they read, or had no body to read. A
    # fault there costs the poll nothing (pollers._read_witnesses).
    witness_error: str | None = None


class NjtEvidenceRun(BaseModel):
    """One evidence run as the trains poll holds it: the first and the latest decode that
    kept it open (feeds.njt.BehindRun, StopRun), on the poll's wall clock."""

    since: float
    latest: float


class NjtMissRun(NjtEvidenceRun):
    """A MISS run (feeds.njt.MissRun), with the first and the latest decode inside it that
    met the code's threshold, null until one has."""

    code_since: float | None = None
    code_latest: float | None = None


class NjtEvidence(BaseModel):
    """The evidence the static refresh triggers on (Release 2, Step 2; the design's 3.2):
    the three runs under the generation readers hold, each null when not open, and which of
    them have held past their hold and so raise njt-schedule-behind ("behind", "miss",
    "stop"), the witness the code's note names (Q8, Q9)."""

    behind: NjtEvidenceRun | None = None
    miss: NjtMissRun | None = None
    stop: NjtEvidenceRun | None = None
    raised_by: list[str] = []


# AirTrain JFK: a static-only mode (no realtime feed exists). The whole dataset
# ships as one committed fixture, so a single /api/airtrain endpoint returns
# AirTrainData. Headways are SCHEDULED reference bands, never live countdowns.
class AirTrainHeadwayBand(BaseModel):
    start: str  # "HH:MM" service-day local (America/New_York), band start inclusive
    end: str  # "HH:MM", band end exclusive ("24:00" == end of service day)
    headway_min: int  # scheduled minutes between trains in this band (reference, not live)


class AirTrainStation(BaseModel):
    id: str
    name: str
    lat: float
    lon: float


class AirTrainRoute(BaseModel):
    id: str
    name: str
    polyline: list[list[float]]  # ordered [[lat, lon], ...] guideway geometry
    stations: list[str]  # ordered station ids this branch serves
    headways: list[AirTrainHeadwayBand]  # non-overlapping bands covering the service day


class AirTrainData(BaseModel):
    stations: list[AirTrainStation]
    routes: list[AirTrainRoute]


# Service alerts. One polled feed per system (subway/bus/LIRR/MNR/ferry); the
# decode keeps only alerts active now and tags each with its system. Text is verbatim
# from the feed (route tokens like [Q] included); 12b owns rendering.
class Alert(BaseModel):
    id: str
    system: str  # feed this came from: subway | bus | LIRR | MNR | ferry
    header: str | None
    description: str | None
    effect: str  # GTFS-RT Effect enum name (e.g. NO_SERVICE, DETOUR)
    cause: str  # GTFS-RT Cause enum name (e.g. MAINTENANCE)
    routes: list[str]  # deduped route selectors from the informed_entity list
    stops: list[str]  # deduped stop selectors (subway: parent-station ids)
    starts_at: float | None  # covering period start, null when open on the left
    ends_at: float | None  # covering period end, null when open-ended
    # A GTFS-RT alert carries no time of its own, so observed_at is the alert feed's
    # clock. starts_at / ends_at are NOT it: those are facts about the world (when
    # the disruption applies), not about when we were told. provenance is only ever
    # `reported` or `retained` here, because an alert is never derived.
    observed_at: float | None = None  # contract 6.1: when the PROVIDER observed this
    provenance: Provenance = "unknown"


class AlertFeed(_NamesItsGenerations):
    fetched_at: float | None
    # The alert feeds' content time, which this envelope had never carried: before
    # 6.1 it was the ONLY vehicle-shaped envelope without one, and the FIVE arrivals
    # envelopes defined above had none either.
    feed_timestamp: float | None = None
    served_at: float  # this response's build time (see cache.py)
    alerts: list[Alert]
    # Keyed by alert system ("subway", "bus", "LIRR", "MNR", "ferry"), projected
    # from the health map C1 made truthful. Carried HERE rather than left on
    # /api/status because the client never fetches /api/status: without this, a
    # partial alerts outage was invisible to the rider-facing freshness marker.
    systems: dict[str, SystemFreshness] | None = None
    # Release 2, Step 3 (the design's Q24, "Open at the build" items 18, 22 and 36 to 38): per
    # ARCHIVE (static_archives' keys, not the alert systems above, so there is one vocabulary and
    # the page maps an alert system to its archive), the stamp of the generation the server held
    # when that system's own alerts response arrived, in the poll that last decoded it. Never the
    # generation held when /api/alerts answers, and never the one held when the poll's other
    # feeds landed: either relabels alerts fetched before a swap with the new generation's stamp,
    # and the page would join them to the new tables, one station's closure on another where a
    # swap renumbers stops. A poll in which the system failed, an undecodable response included,
    # leaves it as it was. An alert's stops are the publisher's own ids, which no generation
    # decodes, so this cannot say they match a table; it names the generation they were fetched
    # under, and the page joins a system's alerts to its stations only while its stations table
    # holds that same stamp: a stamped table never joins alerts whose feed names none (item 38).
    # Every alert system whose stations come from a stamped archive is named here
    # (static_generations.STAMPED_ALERT_ARCHIVES, item 84). Left off where no response has arrived
    # under a held generation: null, and then left off the wire (_without_unnamed_generations).
    static_generations: dict[str, str] | None = None


class FeedError(BaseModel):
    status: int
    detail: str


class FeedStatus(BaseModel):
    fetched_at: float | None
    age_s: float | None  # seconds since this server last polled
    feed_age_s: float | None  # how stale the feed CONTENT was at poll time
    last_error: FeedError | None


class BusIndexStatus(BaseModel):
    status: str
    partial: bool


class StaticGtfsStatus(BaseModel):
    mtime: float
    age_s: float


class ArchiveIdentityStatus(BaseModel):
    """Which publication a generation was built from (static_shared.ArchiveIdentity, the
    design's 3.1), as static_archives.<archive>.generation publishes it."""

    archive: str
    sha256: str
    content: str | None  # the comparison: a digest of each member's name, CRC-32 and size
    size: int
    etag: str | None
    last_modified: str | None
    feed_version: str | None
    service_from: str | None  # YYYYMMDD, the first scheduled day
    service_through: str | None  # YYYYMMDD, the last; the gate's own span
    degraded_members: dict[str, str]
    trailing_bytes: int  # bytes after the archive's end a cold start promoted (Q13)
    built_at: float
    promoted_at: float | None
    boroughs: dict[str, ArchiveIdentityStatus | None] | None = None  # the bus index's, Step 4


class InterlockDecode(BaseModel):
    """One of the interlock's two decodes: three of IdentityReport.counts()' five keys, and
    from Release 2, Step 2 Q9's count of misses that are not ADDED, by which it judges."""

    joined: int
    checked: int
    number_mismatches: int
    missed: int | None = None
    # Ruling M (Claude's fifth pass on PR #165): the stop witness the interlock also judges by,
    # its three counts and its verdict, so a hold whose numbers and misses are equal says why
    # by either arm of the threshold (the sixth review round's F6), and from ruling N
    # (Claude's sixth pass) the calls at absent stop ids it judges by. Null on a record from
    # before.
    absent_stop_trips: int | None = None
    absent_stop_calls: int | None = None
    measured_pairs: int | None = None
    fast_pairs: int | None = None
    stop_past: bool | None = None


class InterlockCounts(BaseModel):
    """What the refresh's interlock judged by (the design's Q21, its third and fourth
    rulings): the body's trip updates and each decode's counts, all three null where it had
    no trip-update body the trains poll decoded within OBS_MAX_S."""

    trip_updates: int | None
    live: InterlockDecode | None
    candidate: InterlockDecode | None


class BuildMemory(BaseModel):
    """The process's resident memory and its high-water mark before and after one build,
    in kB as /proc/self/status prints them (the design's Q6); null off Linux."""

    vm_rss_kb_before: int | None
    vm_rss_kb_after: int | None
    vm_hwm_kb_before: int | None
    vm_hwm_kb_after: int | None


class StaticArchiveStatus(BaseModel):
    """One GTFS static archive's honesty: the schedule held from it, and its downloads (C5).

    Answers "is what I am serving current, and if not why". generation names the
    publication readers hold and last_promoted_at is when it was assigned, both null
    while none is held; it may come from a cache older than this process.
    failed_downloads counts the downloads that have failed or been refused since one
    last replaced the cache (since the process started, where none has), and
    last_download_error is the last one's reason. It is sanitized at
    the source (static_shared.describe_failure): a validation failure names the
    file shape we rejected, anything else is a type name only, never raw upstream
    text that could carry a URL or a key.
    """

    last_promoted_at: float | None
    last_download_error: str | None
    failed_downloads: int
    # The members of the archive now serving that failed a DECORATIVE gate, by name,
    # each with the parser's own reason (static_shared.staged_fetch's two-mode rule).
    # Written when a publication is promoted over no cache that draws (the archive
    # serves, and this says what it serves without), and by the cached check of a cache
    # that fails its decorative gate (static_shared.cached_archive_draws), so a start
    # over a volume that persisted names it with no promotion. Replaced at every
    # promotion and emptied by a cached check that draws; a refused download leaves it
    # describing the archive still serving. ADDITIVE, so a client of the older shape
    # reads it as absent.
    degraded_members: dict[str, str] = {}
    # ------------------------------------------------------------------------------
    # THE GENERATION AND THE REFRESH'S FIELDS (Release 2, Step 1; the design's 3.5 and 4.5).
    # ADDITIVE, as degraded_members is. For NJ Transit since Step 1, and for the subway,
    # each railroad, PATH and the ferry since Step 4a, `generation` is published from the
    # cold start's first assignment on, last_promoted_at is REDEFINED as the instant the
    # generation readers hold was assigned (generation.promoted_at), and degraded_members is
    # that generation's own. The rest describe the process's checks of a generation it holds:
    # NJ Transit's since Step 1, the other five's since Step 4b, null while an archive holds
    # none. The four that are NJ Transit's interlock's (held_back_since, held_back_content,
    # held_unjudged_since, interlock_counts) are null on every other archive always.
    # The identity of the generation readers hold: F07's version (content, sha256), loaded
    # time (promoted_at) and valid-through date (service_through).
    generation: ArchiveIdentityStatus | None = None
    last_checked_at: float | None = None  # when the last check ENDED (the rulings' item 2)
    # unchanged | promoted | refused | failed, and on NJ Transit's entry alone deferred |
    # held_back
    last_check: str | None = None
    # cold-start | timer | validity, and on NJ Transit's entry alone behind | miss | stop
    # (Step 2's evidence); a held-back check's rung and a deferred check's re-run carry the trigger
    # they retry, and an evidence rung the first run then open
    last_check_trigger: str | None = None
    # Why the last check did not promote, sanitized as last_download_error is
    # (static_shared.describe_failure); null after unchanged and promoted.
    last_refresh_error: str | None = None
    # Refused and failed checks since the last good one (unchanged, promoted, held_back);
    # a deferral neither counts nor resets it. Null where the archive has no refresh.
    consecutive_failures: int | None = None
    # The timer (from the last check's end, 6 h for NJ Transit and an hour jittered 0.9 to 1.1
    # for the others) or a held-back check's rung: F07's "next refresh". Null while a deferred
    # check waits for an event rather than a time.
    next_check_at: float | None = None
    # When the interlock first held back the candidate held_back_content names, and that
    # candidate's content; both null when no hold is current (the design's second ruling).
    held_back_since: float | None = None
    held_back_content: str | None = None
    # The first of the unbroken run of holds of that candidate no decode could judge, from
    # which Q21's bound counts: it promotes at this instant plus the timer period (ruling O,
    # Claude's sixth pass on PR #165). Null where the hold on record was judged, which no
    # bound ends, or where there is none, so the read shows which kind of hold stands and
    # when its bound falls. ADDITIVE.
    held_unjudged_since: float | None = None
    # What the interlock judged by at the last check (the third ruling); its three members
    # null when it had no usable trip-update body (the fourth); null itself when the last
    # check judged nothing.
    interlock_counts: InterlockCounts | None = None
    # The process's resident memory around the last check that built (Q6): VmRSS and VmHWM
    # before and after, in kB, each null where /proc/self/status is absent.
    last_build_memory: BuildMemory | None = None
    # When the last good check (unchanged, promoted, held_back) ended: where
    # static-refresh-failing's age arm runs from (Release 2, Step 2; Q4).
    last_good_at: float | None = None
    # Which of static-refresh-failing's arms hold at this read ("failures", "age", and on NJ
    # Transit's entry alone "expired"), [] when none; null where the archive has no refresh to
    # judge (Step 2).
    refresh_failing: list[str] | None = None
    # The body bytes the last check's transfer received (Release 2, Step 4b): 0 at a 304,
    # which is what an unchanged archive's hourly check costs, and the body's length at a 200.
    # Null before the first check, after a transfer that failed, after a cold start's
    # assignment, and on NJ Transit's entry, whose check is a full download. ADDITIVE.
    last_check_body_bytes: int | None = None


class SubwayFeedHealth(BaseModel):
    total: int  # number of subway feed groups polled
    ok: int  # how many returned usable data on the last poll
    failed: list[str]  # feed-group keys that failed the last poll (e.g. ["BDFM"])


class RailroadFeedHealth(BaseModel):
    total: int  # number of railroad feeds polled (LIRR + MNR)
    ok: int  # how many returned usable data on the last poll
    failed: list[str]  # systems that failed the last poll (e.g. ["MNR"])


class AlertSystemHealth(BaseModel):
    # Per-alert-feed freshness, so a partial outage (one of the alert feeds down)
    # is visible even though the poll as a whole still succeeds.
    fresh_at: float | None  # last poll this system decoded (null before its first)
    # Set while a down system's alerts are being carried forward from its last good
    # poll; null when the system is fresh or once the retention cap has dropped them.
    retained_since: float | None
    # This system's failure this poll, null when fresh. The detail is the FETCH'S OWN
    # reason (a connect error, an HTTP status, a per-feed deadline, an undecodable
    # body), sanitized at the recording boundary, rather than one fixed marker for
    # every way an alert feed can fail.
    last_error: FeedError | None
    # THE ONE SUCCESS WORTH A SENTENCE, and the reason it is a string rather than a
    # bool: an operator looking at zero NJ Transit alerts needs to tell "upstream
    # says there are none" from "upstream said nothing", and only words do that.
    # Null on an ordinary decode and null on a failure, so it is never ambiguous
    # with last_error. Today only NJ Transit's alerts feed can set it: it answers
    # HTTP 200 with a zero-byte body when it has no active rail alerts (observed
    # 2026-09-07; feeds.njt_alerts_served_empty carries the rule and its ambiguity).
    # Defaulted so pre-existing /api/status fixtures validate unchanged.
    served_empty: str | None = None


class AlertStatus(BaseModel):
    fetched_at: float | None
    age_s: float | None  # seconds since the alert poll last succeeded
    last_error: FeedError | None
    active: int  # active alerts currently in the index
    suppressed_planned: int  # not-yet-active planned alerts held back this poll
    # Per-system alert-feed health and the systems failing right now. Defaulted so
    # pre-retention /api/status fixtures validate unchanged; the live handler always
    # populates them once the alerts cache exists.
    systems: dict[str, AlertSystemHealth] | None = None
    degraded_systems: list[str] = []


class NjtMintCooldown(BaseModel):
    """Why the app is not asking NJ Transit for a token right now, and for how long.

    TWO FIELDS BECAUSE TWO READERS. `seconds_remaining` is for anything that does
    arithmetic (a monitor deciding whether a window outlasts its own cadence);
    `detail` is the sentence an operator reads, and it names the failure that
    started the window as well as the time left, so "NJ Transit is down" and "we
    are deliberately not asking" stop looking alike on this surface.

    NO getToken BODY CAN REACH EITHER (Audit 4, F3): the detail is built from the
    failing mint's message, which njt_auth composes from a status code, an
    exception type name or one of its own constants, never from the response.
    """

    seconds_remaining: float
    detail: str


class NjtMintAllowance(BaseModel):
    """This process's daily NJ Transit mint allowance (Audit 6, A01).

    `day` is the America/New_York date the count belongs to (null before the first
    attempt), `spent` the getToken POSTs sent that day, `limit` the allowance, and
    `spent_out` whether the hold is running. A day that has ended shows its own
    count until the next attempt opens the new one, so `day` is what to read
    `spent` against.
    """

    day: str | None
    spent: int
    limit: int
    spent_out: bool


class StatusResponse(BaseModel):
    served_at: float  # this snapshot's build time (see cache.py)
    feeds: dict[str, FeedStatus]
    bus_route_index: BusIndexStatus
    static_subway_gtfs: StaticGtfsStatus | None
    # Background static-GTFS warmup state per group: "loading" | "ready" |
    # "failed" (None only before the lifespan sets it, e.g. a bare test app).
    subway_static: str | None
    railroad_static: str | None
    path_static: str | None
    # Defaulted so pre-14a /api/status fixtures validate unchanged; the live
    # handler always populates it.
    ferry_static: str | None = None
    # NJ Transit (15a). FOUR states here, not three: "loading" | "ready" |
    # "failed" | "not-configured". The fourth is what makes an unconfigured
    # deployment legible: no NJT credentials means no network attempt of any kind,
    # which is a deliberate configuration choice and must never look like a broken
    # upstream. Defaulted so pre-15a fixtures validate unchanged.
    njt_static: str | None = None
    # THE MINT COOLDOWN (Audit 5, F05), and it is a sibling of njt_static rather
    # than a fifth state of it for the reason static_archives is a sibling of the
    # *_static strings: the group state says whether NJ Transit can be SERVED, this
    # says whether a token can currently be ASKED FOR, and the two are independent.
    # A running cooldown with an over-age token in hand leaves njt_static "ready"
    # and this populated, which is the state the fix exists to make possible.
    # Null whenever a mint may be attempted, and defaulted so every pre-F05
    # /api/status fixture validates unchanged.
    njt_mint_cooldown: NjtMintCooldown | None = None
    # THE DAILY ALLOWANCE (Audit 6, A01), beside the cooldown and for the same
    # reason: the cooldown says why no token is being asked for right now, this says
    # how much of the day's budget this process has spent and whether it is holding
    # for the rest of the Eastern day. Always published once the app is up; defaulted
    # so every earlier /api/status fixture validates unchanged.
    njt_mint_allowance: NjtMintAllowance | None = None
    subway_feeds: SubwayFeedHealth | None
    # Every subway route outside the route-to-group table (Amendment 1, Q1;
    # feeds.SUBWAY_ROUTE_GROUPS), route id to where it was seen, sorted: the feed groups
    # that served it in this process and "static" when the static routes-per-station index
    # names it; {} when every one is placed. Beside subway_feeds rather than inside it,
    # because that dict is replaced every poll and this is held for the process
    # (HEALTH_SUBWAY_ROUTE_UNMAPPED says why).
    subway_unmapped_routes: dict[str, list[str]] = {}
    railroad_feeds: RailroadFeedHealth | None
    # THE POSITION LADDER'S COUNTS PER RAILROAD SYSTEM (contract 6.3), a SIBLING of
    # railroad_feeds rather than keys inside it: that dict is {total, ok, failed}, pinned
    # exactly (tests/test_api.py), and it answers whether a feed decoded, where these
    # answer what its decode drew. Read off the same per-system blocks /api/railroads
    # serves, so the two surfaces cannot disagree, and a failing system keeps its last
    # decode's counts. Empty before the first railroad decode, and defaulted so every
    # pre-6.3 /api/status fixture validates unchanged.
    railroad_positions: dict[str, PositionSteps] = {}
    path_feeds: PathFeedHealth | None
    # Defaulted so pre-14b /api/status fixtures validate unchanged; the live
    # handler always populates it once the first ferry poll runs.
    ferry_feeds: FerryFeedHealth | None = None
    # NJ Transit's single-feed health (Amendment 1's Q5, closing the 2026-10-12 record's
    # H5). Defaulted, as ferry_feeds is, so earlier /api/status fixtures validate
    # unchanged; null before the first NJ Transit poll, and on a deployment where NJ
    # Transit is not configured, which never polls.
    njt_feeds: NjtFeedHealth | None = None
    # THE EVIDENCE THE NJ TRANSIT REFRESH TRIGGERS ON (Release 2, Step 2): the behind, MISS
    # and stop runs under the generation held, and which raise njt-schedule-behind.
    # Defaulted, so earlier /api/status fixtures validate unchanged; every run null before
    # the first decode.
    njt_evidence: NjtEvidence = NjtEvidence()
    # Per-ARCHIVE download honesty (C5), keyed "subway" / "railroad_LIRR" /
    # "railroad_MNR" / "path" / "ferry". Deliberately a SIBLING of the
    # *_static warmup strings above rather than an expansion of them: those are
    # plain strings the contract monitor reads by name, and a group is not an
    # archive anyway (the railroad group covers two). Read together they answer
    # "ready, serving an archive from Tuesday, three failed publications since".
    # A key appears whenever a generation of its archive is held (NJ Transit's, "njt",
    # since Release 2, Step 1, and the five above since Step 4a), so a boot with a warm
    # cache has them all and has downloaded none. With none held it appears once its
    # archive has been downloaded in this process, or once a cached check found the cache
    # without its decorative member (its degraded_members say which).
    static_archives: dict[str, StaticArchiveStatus] = {}
    # The interpreter serving this (sys.version), so the day-one read records production's
    # patch release, which decides how far zipfile looks for an archive's end (the design's
    # "Open at the build", item 12). Defaulted so earlier fixtures validate unchanged.
    python_version: str | None = None
    # Alert feed health (None only before the lifespan sets it, e.g. a bare test app).
    # Defaulted so pre-alerts /api/status callers and fixtures validate unchanged;
    # the live handler always populates it.
    alerts: AlertStatus | None = None


# ---------------------------------------------------------------------------
# Readiness probe (/healthz)
# ---------------------------------------------------------------------------

# THE DEGRADED CODES, defined here beside the model that carries them because
# they ARE the contract. The contract monitor imports this tuple and matches the
# probe's response against it, so a code renamed on one side without the other
# fails at import rather than going quietly unwatched in production, which is the
# exact class of blindness the F1 audit finding was about.
#
# Stable strings rather than an enum: they cross a JSON boundary to a monitor
# that may be running a different revision than the deployment it probes, so the
# wire value has to be the identity.
HEALTH_NO_FEED_FRESH = "no-feed-fresh"
HEALTH_BUS_INDEX_FAILED = "bus-route-index-failed"
HEALTH_SUBWAY_STATIC_FAILED = "subway-static-failed"
HEALTH_FEED_CONTENT_STALE = "feed-content-stale"
HEALTH_SUBWAY_GROUPS_DOWN = "subway-groups-down"
# WHAT RIDERS ARE SERVED, NOT WHAT A FEED SENT (contract 6.2; section 4.5 of
# docs/design/freshness-contract.md). Fires when some system has served riders nothing
# current for as long as an operator tolerates: every arrival row it serves is more than
# cache.OPERATOR_STALE_AFTER_S (600 s) old, or carries no clock where its provider dates
# rows, or carries no provenance a prediction can have; or it has been failing for
# longer than the retention cap, which has DROPPED its rows, so it serves nothing at
# all; or it serves no row and has been failing, or has never decoded, for longer than
# the same 600 s band (Amendment 1's Q5, THE FOUR STATES below). The dropped half is
# judged by the age of the system's last decode, so it holds on every poll of the outage
# rather than only on the one the cap fires on (routes/status.py's _was_dropped says why
# the system's retention clock cannot answer it). The rule is routes/status.py's
# _systems_serving_nothing_current; this is why it has its shape.
#
# TWO THRESHOLDS, BECAUSE TWO AUDIENCES. A rider's board qualifies a row at
# cache.FEED_STALE_AFTER_S (90 s, the design's OBS_FRESH_S), and every carried-forward
# row at once: "as of 2m ago" beside a countdown is information a rider can use, and
# not an incident. An operator is told at the contract monitor's own header band
# (scripts/contract_monitor.py REALTIME_STALE_S, 600 s, strict `>`), the band
# production:board-clock applies to the same served board, so the probe and the monitor
# call one board old at one age. The design draws the line between the two surfaces in
# section 3.3, facing the other way: an unknown upstream age is tolerated by /healthz
# and SAYABLE to a rider, and "anyone implementing this who copies the operator rule
# into the rendering will reproduce F01 with a new field". The converse holds. This
# code's first version copied the rider's rule, and so fired on the first failed poll
# of any group and on every system whose rows were all a minute and a half old: a code
# an operator learns to ignore, which then says nothing on the day it matters.
#
# FEED-CONTENT-STALE IS NOT THIS, and the two are not one condition seen twice. That
# code is about a FEED HEADER lagging, per ENDPOINT, measured at the poll; this one is
# about the ROWS a rider is shown, per system, measured now. They occur independently,
# which is the design's test of whether a code deserves to exist: a subway group that
# keeps failing serves carried-forward rows and then nothing while the endpoint's
# header, a min() over the groups that decoded, stays fresh; and the bus feed can lag
# with no arrival row anywhere to qualify. Both directions are pinned through the probe
# by test_healthz_qualified_observations_are_not_stale_content and its sibling in
# backend/tests/test_api.py.
#
# NEVER GATING, for the reason set out at HEALTH_GATING_CODES: old upstream data is a
# property of the world rather than of the build, so refusing a promotion over it would
# block a good deploy for something no deploy can fix.
#
# THE WHOLE SYSTEM, NOT ANY ROW, and that threshold was measured rather than chosen. On
# the committed healthy LIRR capture (backend/tests/fixtures/
# railroad_lirr_arrivals_expected.json, aged against its own `now`), 468 of the 765
# served arrival rows are more than 600 seconds old (526 are past a rider's 90), because
# LIRR dates each prediction by its trip_update.timestamp and most of those are old on
# an ordinary evening. An any-row rule would therefore be on permanently, and the
# contract monitor fails its run on any recognized code but two (subway-route-unmapped
# and njt-schedule-behind, its WARNs), so a code that is always on is a monitor nobody
# reads. The whole-system rule is quiet on that capture (45 of its 97 trips carry a
# prediction inside the band) and fires in every case the code exists for: a subway group
# serving content older than the band while polled fresh (the F03
# world, once past its ten minutes), a carried-forward system whose rows have aged past
# the band, a total outage whose rows age past it, PATH's bridge serving fresh write
# times over trip clocks older than it, and a dropped system. The last is the fallback
# ladder's final rung (design 3.4, step 5: nothing is left to show), which is why one
# code covers both halves. tests/test_health_observations.py re-derives these numbers
# from the capture.
#
# THE KNOWN FALSE POSITIVE, stated so nobody meets it as a surprise: a sparsely served
# LIRR (a late night with few trips running) can have every trip's prediction more than
# 600 seconds old, and then this fires on a railroad behaving normally for that hour.
# On the capture 45 of 97 trips carry a prediction inside the band, so five trips all
# past it come about one time in twenty-three and ten about one in five hundred, if
# trips were independent, which they are not quite. Whether LIRR's predictions need a
# threshold of their own is open question 1 in docs/reviews/audit-2026-09-05.md.
#
# THE FOUR STATES (Amendment 1's Q5), which closed the two KNOWN BLIND SPOTS this
# comment used to state. A system serving no row is FRESH AND EMPTY when its block is ok,
# and says nothing: an empty feed is an ordinary overnight state for NJ Transit and the
# ferry. STALE is the row rule above, which needs a row. FAILED and NEVER DECODED are read
# off the block's `ok` and named once the system has been dark for more than the 600 s
# band: from its last decode, or, never decoded, from this process's first attempt at
# its family's poll (pollers._note_first_attempt), a clock set once and never reset, since
# a block's retained_since starts over after the cap (the 2026-10-12 record's H4). So a
# group already failing when a new deploy comes up is named ten minutes after the
# process first tried it, where it used to be invisible for as long as it kept failing
# (the first blind spot); and NJ Transit, the ferry and PATH failing with nothing to
# show, or once their last kept row has departed (Q9), are named ten minutes after their
# last decode, as is a total railroad outage in the same case (the second). THE COST,
# accepted by Q5: the contract monitor fails a run on a group dark since a deploy from
# ten minutes after the process first polls it (a family's first poll waits for its static
# data, so that is later than the deploy's tenth minute by however long the static load
# took). A family that is not configured (NJ Transit with no credentials)
# never polls and is never named. test_health_observations.py pins each state, and
# /api/status names the failing feeds beside it: subway_feeds, railroad_feeds,
# path_feeds, ferry_feeds and, since Q5, njt_feeds.
HEALTH_OBSERVATIONS_QUALIFIED = "observations-qualified"
# THE ONE CODE THAT IS NOT ABOUT AN UPSTREAM BEING UNWELL. NJ Transit allows ten
# getToken calls per account per Eastern day (observed 2026-09-02; the budget and
# what spends it are set out at njt_auth.DAILY_MINT_LIMIT) and refuses the
# eleventh. When that happens the NJ Transit layer is dark until Eastern midnight
# and there is nothing wrong with NJ Transit at all, so reporting it as an ordinary
# failure would send whoever is on call hunting an outage that does not exist. It
# gets its own code so the answer reads "the budget is spent", not "something
# broke", and so the fix reads "wait, or stop spending mints" rather than "restart".
HEALTH_NJT_MINT_QUOTA = "njt-mint-quota"
# OURS, WHERE njt-mint-quota IS NJ TRANSIT'S (Audit 6, A01), and degraded rather than
# gating for the reason that one is. This instance has spent its own daily allowance
# (njt_auth.DAILY_MINT_ALLOWANCE) and is sending no getToken POST until the next
# Eastern midnight, so the account's other mints stay for the contract monitor and
# for operator work. Nothing is broken by it: a held token keeps serving, and without
# one the NJ Transit layer is dark until the reset, which is the price of a ceiling
# that the fault it stops cannot reach past.
HEALTH_NJT_MINT_ALLOWANCE = "njt-mint-allowance"
# THE SUBWAY SERVING WITHOUT ITS ROUTE LINES, BY RULE (claude/a02-publication-validation).
# On a cold start, which is every deploy, a publication whose shapes.txt draws nothing is
# promoted rather than refused (static_shared.staged_fetch, the two-mode rule): every
# station serves and the lines are empty. Before that ruling the same publication was
# refused and the group failed, which subway-static-failed reported; promoted, nothing
# else would, and riders lose every line under a 200 that says nothing. READ OFF WHAT
# RIDERS ARE SERVED: the group is ready and no route line it serves has two points.
# Not off the archive record (static_archives.subway.degraded_members, which says why),
# because the branch's review found the record and the map disagreeing both ways: the
# route-shapes loader swallows its errors, so a transient fault there leaves an archive
# promoted clean serving no lines with nothing recorded, while an environment fault on
# the stage's own read is recorded as a degraded member under lines that then draw.
# Cleared in the running process, since Release 2's Step 4b, by the first hourly check that
# finds a publication whose lines draw. Not where the record names no degraded member: the
# archive then draws and only this process's read of it failed, so each check of the same
# publication reads `unchanged`, and the next start's read, or upstream's next publication,
# is what brings the lines back.
# Degraded rather than gating for the reason at HEALTH_GATING_CODES: the fault is in
# upstream's publication, not in the code being promoted, so gating would refuse every
# deploy, a fix included, for as long as upstream's geometry stayed bad.
HEALTH_SUBWAY_LINES_DEGRADED = "subway-lines-degraded"
# A ROUTE THE ROUTE-TO-GROUP TABLE DOES NOT KNOW (Amendment 1 to the freshness contract,
# Q1). A subway station's board names the groups it EXPECTS, read from the static
# routes-per-station index through feeds.SUBWAY_ROUTE_GROUPS, so a route the index names and
# the table lacks is a station whose expected groups miss one: a group that has never
# decoded, or whose rows have expired, would drop out of that board unnamed, which is the
# defect A03 measured. Raised while the index of the generation held names such a route,
# which a refresh can begin or end (Release 2, Step 4b), or once any group that decoded has
# served one in this process, and then held for the life of the process, because the table
# is code and only a deploy can add the row (routes/status.py, _unmapped_subway_routes).
# ROUTE IN TABLE, NOT ROUTE UNDER THIS GROUP: a D trip on the NQRW feed does not raise it, D
# having a row. /api/status's subway_unmapped_routes names each route and where it was seen,
# and the contract monitor prints them in a WARN. Degraded rather than gating: the table's
# drift is not a reason to refuse a build, the build that fixes it included.
HEALTH_SUBWAY_ROUTE_UNMAPPED = "subway-route-unmapped"
# THE SCHEDULE THIS PROCESS HOLDS IS NOT THE ONE NJ TRANSIT'S TRAINS ARE RUNNING. NJ
# Transit numbers its trips afresh in each publication, so after a republication the
# schedule held joins its trip ids to other trains until the static refresh adopts the
# new one (Release 2, Steps 1 and 2; A06 and F07 of the 2026-10-12 record). ONE CODE,
# THREE WITNESSES, each held ten minutes between two decodes that both saw it (Q8, Q9;
# /api/status njt_evidence.raised_by names which):
#   - "behind": at least five number mismatches making up at least a quarter of the trips
#     that could be checked (feeds.njt.schedule_behind, behind_run). On 2026-11-22 that
#     was the state of production, every joined train of it, from a schedule loaded on
#     the 12th and under a /healthz that said pass.
#   - "miss": five or more trip updates, not ADDED, whose trip id the schedule lacks, ten
#     percent or more of those running (miss_run, miss_meets_code). 2026-11-03's shape:
#     ids that overlap the held ones nowhere join nothing and mismatch nothing.
#   - "stop": five or more trips calling at a stop id the held table lacks, or a quarter or
#     more of the measured pairs of calls above 250 km/h under its places (stop_run).
#
# WHAT IT COSTS A RIDER NOW is the schedule's own words, not the truth: a refuted row
# takes its number and destination from the train (feeds.njt._identity), and a refuted or
# unjoined row the stop witness marks reads its line and number (withhold_names). WHAT
# CLEARS IT is a decode that ends each run it was raised by: for the behind run, trains
# enough to judge by and fewer than a quarter refuted; for the MISS run, trains enough to
# judge by and no miss that is not ADDED; for the stop run, no call at an absent stop id
# and under a quarter of a measured share fast. The refresh brings that about: each run's
# start triggers a check, Q3's rungs follow while any holds, and a swap ends the runs of
# the generation replaced. A Redeploy is not what clears it, and nothing licenses one: it
# is Ben's recorded decision, with the read before it (ruling L, the README's runbook). Neither a
# failed poll nor a night too quiet to judge clears it, so a code that went away was a
# schedule that did.
#
# Degraded rather than gating, as every njt code is and for their reason: the probe is
# read while a build is being promoted, the fresh process that answers it has just loaded
# the current schedule, and gating would refuse the very build that fixes it.
HEALTH_NJT_SCHEDULE_BEHIND = "njt-schedule-behind"
# THE STATIC REFRESH CANNOT COMPLETE ITS CHECKS (Release 2, Step 2; the design's Q4, Q12 (b)
# and Q18), for ANY of the six archives since Step 4b, static_archives.<archive>'s
# refresh_failing naming which. Raised for NJ Transit when its refused and failed checks
# reach three in a row, when its last good check (unchanged, promoted, or held back by the
# interlock, which is a check that completed) is older than three timer periods (18 h at
# 6 h), leaving out only time under a hold njt-mint-allowance or njt-mint-quota names, and
# when the schedule it holds has passed its own last service day
# (static_refresh.refresh_failing_arms). A held-back check is a good check, so a lead of the
# realtime over the schedule endpoint raises nothing here. Raised for each of the other five
# on the first two alone, three hours at its own period, an hour
# (static_refresh.public_failing_arms).
#
# Degraded rather than gating for the reason every njt code is: the probe is read while a
# build is promoted, and gating would refuse every build for a fault in the world, the
# build that fixes it included. The contract monitor FAILs on it, and WARNs in a run
# whose own static lines refused or could not download every archive it is raised for (Q4;
# "Open at the build", item 68).
HEALTH_STATIC_REFRESH_FAILING = "static-refresh-failing"

HEALTH_DEGRADED_CODES = (
    HEALTH_NO_FEED_FRESH,
    HEALTH_BUS_INDEX_FAILED,
    HEALTH_SUBWAY_STATIC_FAILED,
    HEALTH_FEED_CONTENT_STALE,
    HEALTH_SUBWAY_GROUPS_DOWN,
    HEALTH_NJT_MINT_QUOTA,
    HEALTH_OBSERVATIONS_QUALIFIED,
    HEALTH_NJT_MINT_ALLOWANCE,
    HEALTH_SUBWAY_LINES_DEGRADED,
    HEALTH_SUBWAY_ROUTE_UNMAPPED,
    HEALTH_NJT_SCHEDULE_BEHIND,
    HEALTH_STATIC_REFRESH_FAILING,
)

# The subset that makes the probe answer 503. READINESS AND SICKNESS ARE TWO
# DIFFERENT QUESTIONS and this tuple is the seam between them.
#
# WHAT THE STATUS CODE ACTUALLY DOES, stated once here because every non-gating
# decision below and in routes/status.py rests on it. Railway calls /healthz while
# a deployment is being PROMOTED and, under a heading for exactly this question,
# its documentation says it "does not monitor the healthcheck endpoint after the
# deployment has gone live"; a container restart is a separate mechanism on the
# restart-policy page and triggers on a process exit, not on a probe. So the status
# code has one consumer and one moment: it decides whether this build is allowed to
# become the live deployment. Once it is live, nothing on the platform reads it
# again, and `degraded` riding a 200 is the only thing that reaches a watcher.
#
# (This comment used to justify the split by saying the platform reboots a container
# whose healthcheck fails. It does not do that after promotion, and the audit
# ledger's N1 records the correction with the citation. The DECISIONS were right and
# are unchanged; what follows is the reason they are right.)
#
# So the question a non-gating code has to answer is not "would a restart help" but
# "is this a reason to refuse this build". A lagging upstream, a dark subway group
# and a spent mint budget are all properties of the WORLD rather than of the code
# being promoted: gating on them would block a good deploy for something no deploy
# can fix, and would keep blocking for as long as the world stayed that way. They
# must still reach a human, which is what the non-gating classification is for. The
# gating set is therefore exactly the three reasons the probe already had before F1,
# and the non-gating codes are new information rather than new behavior.
#
# HEALTH_NJT_MINT_QUOTA IS THE SHARPEST CASE FOR THE SPLIT YET, because gating on it
# has a price and not merely no benefit. A refused promotion is retried, and each
# fresh process mints on its first NJ Transit request, spending another of the ten
# the account has already run out of: the probe would consume the budget it exists
# to report.
HEALTH_GATING_CODES = (
    HEALTH_NO_FEED_FRESH,
    HEALTH_BUS_INDEX_FAILED,
    HEALTH_SUBWAY_STATIC_FAILED,
)


class HealthzResponse(BaseModel):
    """The readiness probe's body.

    `status` and `reasons` are unchanged from before F1: prose for a human
    reading a deploy log, and the thing that decides the status code. `degraded`
    is the machine-readable classification the contract monitor reads, and it is
    a SUPERSET of what drove the status code, because the status code is read only
    while a deployment is being promoted (see HEALTH_GATING_CODES above; a running
    instance's 503 restarts nothing and is polled by nothing). A state that is
    deliberately not a reason to refuse the build therefore has nowhere else to be
    seen, and `degraded` on a 200 is where something watching a LIVE deployment
    finds it.

    ALWAYS PRESENT, EVEN EMPTY, unlike `reasons`. An absent list and an empty one
    have to be distinguishable: empty means this deployment classified itself and
    found nothing wrong, absent means it is running code that predates the
    classification and is therefore unwatched. The monitor treats those
    differently and cannot do so if a healthy deployment omits the key.
    """

    status: str  # "pass" | "fail"
    # Omitted when empty, matching the pre-F1 body exactly.
    reasons: list[str] = []
    degraded: list[str] = []
