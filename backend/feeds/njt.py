"""NJ Transit Rail realtime (15b): the TripUpdates decode into placed trains and
a per-stop arrivals index.

Built on what 15a already put in place, by name: njt_auth.njt_post is the one
door (its token cache is process-wide and single-flight precisely so these
pollers share the static loader's token), and njt_static publishes
app.state.njt_trips (trip_id -> route_id, headsign, short_name) and
app.state.njt_stops (stop_id -> id, name, lat, lon). The 2026-08-05 probes
measured 100% trip_id persistence across 633 survivor observations and
entity.id == train number == trip_short_name at 745/745, so THIS DECODER IS A
JOIN, NOT A MATCHER. PATH synthesizes identity because its bridge churns ids;
NJ Transit does not, and inventing a matcher here would add a failure mode the
feed does not have.

THE JOIN IS CHECKED PER TRAIN, AND A TRAIN THAT CONTRADICTS IT IS BELIEVED. The trip
ids are stable from poll to poll and NOT from publication to publication: NJ Transit
numbers its trips 1..N afresh in each one, and this process keeps the publication it
loaded at start. From 2026-11-12 to 2026-11-22 production held one that NJ Transit had
replaced at least three times, and on the 22nd every joined train it served wore another
train's destination and number. So where entity.id and the schedule's train number
disagree, the row takes nothing from the schedule (see _identity).

THE DECODER LAW, written by the rush probe and treated as ground truth. Each
rule below exists because the probe watched it happen, and each has a hermetic
test with a killing mutation:

  1. READ schedule_relationship AT BOTH LEVELS. A trip-level CANCELED trip STAYS
     IN THE FEED, still joins the static, and marks every stop SKIPPED while
     KEEPING full arrival and departure times. 8% of peak Penn stop_time_updates
     were phantoms of this shape, including a PARTIAL cancellation (normal
     through Newark, then Secaucus and Penn dropped with a plausible delay still
     attached). A decoder that reads only the stop level, or only the trip level,
     serves a train that is not running to a rider standing on the platform.
     CANCELED drops the trip from arrivals AND placement, entirely.
  2. STOP-LEVEL SKIPPED HAS TWO OBSERVED VARIANTS: with times (238 seen) and bare
     without times (35 seen). Both drop the stop. The named victim is a train
     skipping Penn while headsigned FOR Penn, which is exactly the row a rider
     would act on.
  3. ADDED IS REAL, AND IT CARRIES AN EMPTY trip_id. Both 2026-08-05 probes saw
     none, and this rule used to say so; a later live capture carried 36 of them
     out of 164 trip_updates, every one with trip_id "". It joins no static, takes
     its destination from its own last stop (_destination), and MUST BE KEYED
     ON entity.id, because 36 extras sharing the empty string collapse into one
     train and extras run on exactly the disrupted nights a rider is watching the
     map. See _identity's fallback chain, and note what the chain cannot see by
     itself: two extras claiming ONE entity.id collapse just as completely and,
     unlike an extra with no identity at all, do it silently. The chain ends in a
     collision check for that reason.
  4. delay, absolute time AND scheduled_time are all present. ABSOLUTE TIME IS
     AUTHORITATIVE; delay is carried through for display and as a cross-check,
     never as the source of a time.
  5. stop_sequence IS SPARSE AND OPAQUE: an ordering key, never an index.
  6. EMPTY-SUCCESS IS REAL (a 13-byte valid header overnight). parse_feed rule 4
     accepts it, and zero trains is a state, not a failure.

VEHICLE POSITIONS ARE NOT FETCHED, NOT PARSED, AND NOT MODELLED. The reasoning
and its numbers live at the poller registry in pollers.py, where the next person
adding a feed will actually be standing; it is repeated nowhere so it cannot
drift into two versions.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import NamedTuple

import env_seams
import njt_auth
from feeds.shared import (
    _DROP_STOP_RELATIONSHIPS,
    _DROP_TRIP_RELATIONSHIPS,
    _STOP_SR,
    _TRIP_SR,
    ARRIVALS_PER_DIRECTION,
    MAX_FUTURE_FIRST_STOP_S,
    _header_timestamp,
    logger,
    parse_feed,
)

# njt_auth is imported at module level and njt_static deliberately is NOT. The
# asymmetry is a real import cycle rather than a preference: njt_static reads
# feeds.shared, and importing any feeds submodule runs feeds/__init__.py first,
# which imports this module, which would then re-enter a half-initialised
# njt_static. njt_auth imports only env_seams, so it is safe from here.

# The system tag every NJT entity carries. Its own citizen, never folded into
# "railroad": different upstream, different auth, different failure modes, and
# C2's whole lesson is that systems degrade independently.
SYSTEM = "njt"

# Verified 2026-08-05: POST multipart/form-data with the token as a form field,
# exactly like the static archive. Overridable (C6) and used whole, so the
# contract tier can point them at its simulator; the seam changes WIRING, never
# behavior, so the poller still mints and POSTs against the sim.
NJT_TU_URL = env_seams.url("NJT_TU_URL", "https://raildata.njtransit.com/api/GTFSRT/getTripUpdates")
NJT_ALERTS_URL = env_seams.url(
    "NJT_ALERTS_URL", "https://raildata.njtransit.com/api/GTFSRT/getAlerts"
)

# THE FRESHNESS BUDGET, DERIVED. These are the numbers behind every NJ Transit
# staleness threshold in the app and the monitor; the thresholds themselves live
# where they are applied (cache.FEED_STALE_AFTER_S for /api/status and /healthz,
# NJT_HEADER_LAG_* in scripts/contract_monitor.py for the njt-realtime check) and
# each points back here rather than re-deriving.
#
# WHAT THE 2026-08-05 PROBES MEASURED:
#
#   - GENERATION EVERY ~11.8s. The header timestamp advances on roughly that
#     period, so the feed itself is never more than about 12s behind its own
#     source of truth.
#   - HEADER LAG 9s TO 23s AT PEAK, measured as (our receive time - header
#     timestamp) across the rush window. 23s is the worst observed, not a
#     tail estimate.
#   - "THE OVERNIGHT NUMBERS ARE OPTIMISTIC BY ROUGHLY 2x" (the probe's own
#     phrase, quoted rather than paraphrased because it is the single most
#     load-bearing caveat here). Overnight the feed is small, the publisher is
#     idle, and lag collapses. ANY THRESHOLD DERIVED FROM AN OVERNIGHT SAMPLE
#     WOULD BE ABOUT HALF OF WHAT PEAK ACTUALLY NEEDS AND WOULD PAGE EVERY
#     WEEKDAY MORNING. Every band below is therefore derived from the PEAK
#     numbers, and a future re-probe that lands overnight must double its
#     figures before comparing them against these.
#
# WHAT THAT MAKES THE WORST HONEST AGE OF A SERVED NJT TRAIN. Two numbers, not
# one, because the poll gap is not the poll interval:
#
#   TYPICAL, and what an operator sees essentially always:
#
#       23s   worst observed peak header lag
#     + 22s   the poll gap on a healthy cycle (POLL_INTERVAL_S is 20s, and
#             _poll_feeds sleeps it AFTER its TaskGroup joins, so the real
#             fetch-to-fetch period is 20s plus however long the cycle took;
#             a healthy six-source cycle is low single-digit seconds)
#     -----
#       45s   against a 90s budget: 2x headroom
#
#   WORST CASE, which is a pathological cycle rather than a busy one:
#
#       23s   worst observed peak header lag
#     + 65s   20s interval plus a full REFRESH_DEADLINE_S (45s), the hard ceiling
#             _bounded_refresh puts on ONE wedged refresher before it gives up
#     -----
#       88s   against 90s: essentially no headroom left
#
# THE SECOND NUMBER IS NOT A BUG AND IS WORTH UNDERSTANDING BEFORE CHANGING
# ANYTHING. Crossing 90s does not serve a wrong train; it makes /api/status and
# /healthz report the NJT feed STALE, which during a cycle that took 45 seconds to
# finish is a true statement. The failure mode at this edge is a noisy staleness
# flag, never a ghost, so the right response to it firing is to look at why a
# refresh took 45 seconds rather than to raise the threshold.
#
# NJ Transit is the TIGHTEST-MARGIN system under that shared 90s budget (the MTA
# feeds regenerate every ~30s but publish with far less lag), so if 90 ever moves,
# this is the derivation that has to be re-checked first.
#
# THE POLL CADENCE IS THE SHARED ONE (pollers.POLL_INTERVAL_S, 20s) rather than a
# private NJT cadence, and NJT alerts likewise ride the shared 60s alert loop.
# Both are FASTER than the 15b plan's 30s/120s. Kept deliberately: a private
# cadence would be the only per-source interval in a cycle that has exactly one,
# and for the alert loop it is not merely clutter but unrepresentable, because
# merge_alert_generations knows exactly two states per system, fresh and failed.
# A feed skipped for cadence would have to be reported as one or the other, so
# throttling NJT alerts alone would either drop its alerts from the served index
# or mark it degraded on every skipped poll. At 20s/60s this is ~5,800 requests a
# day, comfortably inside the data cap, and 2 token mints from the 12h
# MAX_TOKEN_AGE_S ceiling, which is 2 of the 10 mints NJ Transit allows this account
# per Eastern day (observed 2026-09-02, see njt_auth.DAILY_MINT_LIMIT), beside the
# contract monitor's 4 out of the same 10. If that ever proves too warm,
# POLL_INTERVAL_S and
# ALERT_POLL_INTERVAL_S are already C6 seams and moving them is a config change,
# not a code one.

# Upcoming departures kept per stop. FLAT rather than bucketed by direction or
# route, unlike the subway (platform direction) and the ferry (route name): every
# row already carries its route and headsign, and a departure board reads
# chronologically. The cap is the shared one so a busy stop's index stays the same
# size as every other system's bucket; if the 15c boards need a deeper list, that
# is a one-line change with a reason rather than a silent difference.
ARRIVALS_PER_STOP = ARRIVALS_PER_DIRECTION

# How long after its last listed departure a trip stays placeable. The feed keeps
# a trip briefly past its terminal, and dropping it the instant the clock passes
# would make an arriving train blink out while it is still standing at the
# platform.
_TERMINAL_GRACE_S = 60

# A stop whose time has just passed is still the right answer for that stop (a
# train dwelling or just departed), the same grace every other decoder applies.
_JUST_PASSED_GRACE_S = 60


def _time_and_delay(event) -> tuple[float | None, int | None]:
    """(absolute POSIX time, delay seconds) from a StopTimeEvent, or (None, None).

    ABSOLUTE TIME IS AUTHORITATIVE (decoder law 4). The probe found delay,
    absolute time and scheduled_time all populated, so a decoder could derive the
    time from schedule+delay instead; it does not, because that would make our
    answer disagree with the upstream's own on any row where the three drift, and
    the upstream's absolute time is the one a rider's departure board shows.
    delay rides along for display and cross-checking only.
    """
    if event is None:
        return None, None
    when = float(event.time) if event.HasField("time") and event.time else None
    delay = int(event.delay) if event.HasField("delay") else None
    return when, delay


def _call(stu) -> dict:
    """One stop_time_update as {stop_id, arrival, departure, delay, seq}.

    Both times are kept SEPARATELY, unlike feeds.shared._stop_time which folds
    them to the latest. That helper answers "is this stop still upcoming", which
    is all the next-station decoders need; NJT placement needs the dwell WINDOW
    (arrival <= now < departure), so it needs both edges and cannot use it.
    """
    arrival, arr_delay = _time_and_delay(stu.arrival if stu.HasField("arrival") else None)
    departure, dep_delay = _time_and_delay(stu.departure if stu.HasField("departure") else None)
    return {
        "stop_id": stu.stop_id,
        "arrival": arrival,
        "departure": departure,
        # The departure delay is the one a waiting rider feels; fall back to the
        # arrival's when the feed gives only that.
        "delay": dep_delay if dep_delay is not None else arr_delay,
        "seq": stu.stop_sequence if stu.HasField("stop_sequence") else None,
    }


def _ordered_calls(tu, stops: dict[str, dict]) -> list[dict]:
    """The trip's resolvable, non-skipped calls in travel order.

    Filters, in this order:
      - a stop_id the static does not carry (it cannot be placed or named);
      - a SKIPPED or NO_DATA stop, which covers BOTH observed SKIPPED variants
        (decoder law 2) because the relationship is read before any time is,
        so the bare no-times form drops on exactly the same line as the
        with-times form. That is the whole reason the check sits first.

    ORDERING (decoder law 5): stop_sequence is used only when EVERY surviving
    call carries one, and never as an index into anything. The probe found it
    sparse and opaque, so a partial sort would interleave numbered and unnumbered
    calls arbitrarily; GTFS-RT requires stop_time_updates in stop order anyway, so
    feed order is the honest fallback rather than a guess.
    """
    calls: list[dict] = []
    for stu in tu.stop_time_update:
        if not stu.stop_id or stu.stop_id not in stops:
            continue
        if stu.schedule_relationship in _DROP_STOP_RELATIONSHIPS:
            continue  # SKIPPED (either variant) or NO_DATA: no real prediction
        calls.append(_call(stu))
    if calls and all(call["seq"] is not None for call in calls):
        calls.sort(key=lambda call: call["seq"])
    return calls


def _first_time(call: dict) -> float | None:
    """The EARLIEST time on a call, which is the one a "has the train got here yet"
    test has to use.

    The mirror of _still_upcoming, and both exist because the two questions want
    opposite ends of a dwell: "is this stop still ahead" reads the departure, and
    "has the train reached this stop" reads the arrival. Returns None only when the
    call carries neither, which _place treats as a gap in the walk.
    """
    times = [t for t in (call["arrival"], call["departure"]) if t is not None]
    return min(times) if times else None


def _still_upcoming(call: dict) -> float | None:
    """The LATEST time on a call, which is the one an "is this stop still ahead"
    test has to use.

    THE HOUSE RULE, and it is feeds.shared._stop_time's rule applied to this
    decoder's already-parsed calls rather than to a raw stop_time_update. That
    docstring names the exact hazard: "a train dwelling or held at a station has
    arrival in the past but departure in the future, and must not be treated as
    past that stop".

    Reading arrival first was wrong here for a sharper reason than "one station
    ahead". A train standing at Penn Station that arrived five minutes ago and
    leaves in ten has an arrival well past the just-passed grace, so it dropped
    off Penn's departure board entirely while _place simultaneously drew it
    standing at that platform. The map and the board disagreed about the one train
    a rider could actually catch, and stop 109 is the station the whole trap
    matrix is written about.

    Sorting uses this too (see _trim_njt_arrivals): among surviving rows a train
    that arrived thirty seconds ago and departs in eight minutes must not sort
    ahead of one departing in one minute.
    """
    times = [t for t in (call["arrival"], call["departure"]) if t is not None]
    return max(times) if times else None


def _interpolate(
    prev_stop: dict, next_stop: dict, departed_at: float, arrives_at: float, now: float
) -> tuple[float, float]:
    """A point on the straight segment between two stops, by time fraction.

    STRAIGHT, AND THAT IS THIS PHASE'S ACCEPTED LIMIT. Following the route shape
    needs shapes.txt, which 15a deliberately left unparsed (10 MB of the 11.1 MB
    payload) pending 15c's line-drawing decision; until then a straight segment is
    an honest approximation that no consumer can mistake for a GPS fix, because
    every NJT train is tagged as schedule-derived.

    WRITTEN HERE RATHER THAN IMPORTED, because there is nothing to import: the
    subway and railroad decoders place a train AT its next station and emit
    prev_*/next_time anchors for the BROWSER to animate between polls. NJT needs a
    position between stations on the server, since its dwell window is what
    distinguishes standing-at-a-platform from running, so the arithmetic lives
    here. The anchors are emitted too, so 15c can still glide between polls the
    way every other system does.

    A zero or inverted window (arrives_at <= departed_at) yields the previous
    stop rather than dividing by zero or extrapolating past the segment: a feed
    that says a train departs and arrives at the same instant has told us nothing
    about where it is, and the stop it just left is the last thing known true.
    """
    span = arrives_at - departed_at
    if span <= 0:
        return prev_stop["lat"], prev_stop["lon"]
    fraction = (now - departed_at) / span
    # Clamped so a clock skew of a few seconds cannot place a train beyond either
    # endpoint of the segment it is on.
    fraction = min(1.0, max(0.0, fraction))
    return (
        prev_stop["lat"] + (next_stop["lat"] - prev_stop["lat"]) * fraction,
        prev_stop["lon"] + (next_stop["lon"] - prev_stop["lon"]) * fraction,
    )


def _place(calls: list[dict], stops: dict[str, dict], now: float) -> dict | None:
    """Where this trip is right now, or None when it cannot be placed.

    The four cases, in the order they are tested:

      1. DWELLING: some call has arrival <= now < departure. The train is standing
         at that platform. Both times were natively present on 103 of 103 probed
         calls, so this is the common case rather than a corner.
      2. NOT YET AT ITS FIRST LISTED STOP: placed AT that stop, approaching. Capped
         by MAX_FUTURE_FIRST_STOP_S (the shared constant the subway uses for the
         same judgement) so a trip listed hours ahead is a phantom, not a train
         parked at its origin all afternoon.

         THE ONE ASSUMPTION IN THIS FUNCTION, recorded because it is load-bearing
         and the probes did not measure it directly: THIS FEED IS TAKEN TO RETAIN
         ALREADY-PASSED STOPS. The 15b decisions block assumes it too (it defines
         placement as interpolating "between previous departure and next arrival",
         which needs a previous stop to exist), and the probe's partial
         cancellation is consistent with it, listing the whole trip including the
         normally-served leg. Under that assumption a RUNNING train always has a
         passed call behind it and so lands in case 1 or 3, never here, which is
         what makes this cap safe: it can only ever see trips that genuinely have
         not departed.

         IF THAT ASSUMPTION IS WRONG and NJ Transit prunes passed stops the way
         the railroad feeds do, every running train would arrive here instead and
         this cap would drop nearly all of them. That failure is loud rather than
         subtle: the placed-train count collapses to near zero while arrivals stay
         full, which is exactly what the monitor's entity-sanity band watches for.
         The fix would then be the railroad's: drop the cap and place at the next
         station (see _decode_railroad_feed, which documents declining this same
         cap for that reason). Left as the assumption rather than hedged both ways,
         because a decoder that tried to satisfy both would place phantoms under
         one of them.
      3. BETWEEN TWO STOPS: interpolated along the segment from the last departure
         to the next arrival.
      4. PAST ITS LAST DEPARTURE: the trip is done. Dropped after a short grace so
         a train does not blink out while still standing at its terminal.

    A call missing one of its two times degrades rather than disqualifying the
    trip: the other time stands in, which keeps a partially-timed trip placeable
    instead of vanishing it.

    A call missing BOTH times is skipped for cases 2 to 4 rather than breaking the
    walk, and that is a correctness fix rather than tidiness. The bare SKIPPED
    variant already proves this producer emits timeless stop_time_updates (35 per
    peak poll), and a timeless call in a LIVE trip used to do two things, both
    wrong. A timeless FIRST call made case 2's first_time None, so the
    MAX_FUTURE_FIRST_STOP_S phantom cap was skipped entirely and the trip fell
    through to case 4, which placed it standing at its terminal up to an hour and a
    half before it got there. A timeless MIDDLE call broke case 3's consecutive
    pairing on both sides, with the same result: a train between Newark and Penn
    teleported to Penn's platform. Pairing over the TIMED calls interpolates across
    the gap instead, which is the straight-line approximation this function already
    makes between any two stops.
    """
    if not calls:
        return None

    # Case 1: dwelling. Checked first because it is both the commonest state and
    # the only one that can name a stop_id the rider is standing at.
    for call in calls:
        arrival, departure = call["arrival"], call["departure"]
        if arrival is not None and departure is not None and arrival <= now < departure:
            stop = stops[call["stop_id"]]
            return {
                "latitude": stop["lat"],
                "longitude": stop["lon"],
                "status": "at-station",
                # PROVENANCE IS NOT `status`. That one is a MOTION phase and all three
                # of its values sit on a position we derived; this says HOW. Dwelling
                # puts the train at a stop's own coordinates, so: placed.
                "provenance": "placed",
                "stop_id": call["stop_id"],
                "stop_name": stop["name"],
                "delay": call["delay"],
                "prev_lat": None,
                "prev_lon": None,
                "prev_time": None,
                "next_time": departure,
            }

    # Cases 2 to 4 walk only the calls that carry a time, for the reason the
    # docstring gives: a timeless call is not a position, and treating it as a gap
    # in the walk is what stops it becoming a phantom.
    timed = [call for call in calls if _first_time(call) is not None]
    if not timed:
        return None

    # Case 2: before the first TIMED call, and `timed[0]` rather than `calls[0]` is
    # load-bearing: a timeless leading call made first_time None, which skipped this
    # branch and its MAX_FUTURE_FIRST_STOP_S cap entirely. See case 4, which is the
    # other half of the pair that now catches that. `or` rather than an explicit
    # None check below: a first call with only a departure is still a time this can
    # be judged against.
    first = timed[0]
    first_time = _first_time(first)
    if first_time is not None and now < first_time:
        if first_time > now + MAX_FUTURE_FIRST_STOP_S:
            return None  # listed far ahead of its own origin: not a running train
        stop = stops[first["stop_id"]]
        return {
            "latitude": stop["lat"],
            "longitude": stop["lon"],
            "status": "approaching",
            "provenance": "placed",  # drawn at the first listed stop's coordinates
            "stop_id": first["stop_id"],
            "stop_name": stop["name"],
            "delay": first["delay"],
            "prev_lat": None,
            "prev_lon": None,
            "prev_time": None,
            "next_time": first_time,
        }

    # Case 3: between two calls. Walk pairs and take the first segment that
    # straddles `now`.
    for prev, nxt in zip(timed, timed[1:]):
        left = prev["departure"] if prev["departure"] is not None else prev["arrival"]
        right = nxt["arrival"] if nxt["arrival"] is not None else nxt["departure"]
        if left is None or right is None:
            continue
        if left <= now < right:
            prev_stop, next_stop = stops[prev["stop_id"]], stops[nxt["stop_id"]]
            lat, lon = _interpolate(prev_stop, next_stop, left, right, now)
            return {
                "latitude": lat,
                "longitude": lon,
                "status": "in-transit",
                # The one NJ Transit branch that is not `placed`: _interpolate put this
                # train BETWEEN two stops, so the coordinates are computed rather than
                # read off the static index.
                "provenance": "estimated",
                "stop_id": nxt["stop_id"],  # the stop it is heading for
                "stop_name": next_stop["name"],
                "delay": nxt["delay"],
                "prev_lat": prev_stop["lat"],
                "prev_lon": prev_stop["lon"],
                "prev_time": left,
                "next_time": right,
            }

    # Case 4: PAST the last call, within the terminal grace.
    #
    # `last_time <= now` is the half this branch used to be missing, and its
    # absence is how the phantom got out: case 4 was not "the trip is done" but an
    # unconditional fallthrough for everything cases 1 to 3 declined, so a trip
    # whose calls could not be walked was placed standing at its FINAL stop however
    # far ahead that stop was, at-station, with a next_time an hour out. That is
    # exactly what MAX_FUTURE_FIRST_STOP_S exists to refuse, arriving through the
    # one branch that never consulted it.
    #
    # IT IS ONE OF TWO GUARDS AGAINST THAT PHANTOM, AND EITHER ALONE SUFFICES. The
    # other is case 2 judging `timed[0]` rather than `calls[0]`, which is what
    # guarantees it always has a first_time and therefore always applies its cap.
    # Measured rather than assumed: with case 2's fix in place, an exhaustive
    # search over every one-, two- and three-call configuration of
    # {absent, -600s, -30s, now, +30s, +600s, +5400s} on both times found ZERO
    # configurations where this condition changes the answer; and removing this
    # condition alone, or case 2's alone, leaves the suite green while removing
    # BOTH resurrects the phantom and fails
    # test_a_timeless_first_call_does_not_park_a_train_at_a_terminal_it_has_not_reached.
    #
    # Recorded that way deliberately. This project's standard is that every guard
    # has a killing mutation, and a redundant pair cannot meet it individually; the
    # honest statement is that the PAIR is load-bearing and the double mutation is
    # the one that kills. Both stay: the phantom escaped through this branch once
    # already, and one line is a cheap second lock on it.
    last = timed[-1]
    last_time = last["departure"] if last["departure"] is not None else last["arrival"]
    if last_time is not None and last_time <= now < last_time + _TERMINAL_GRACE_S:
        stop = stops[last["stop_id"]]
        return {
            "latitude": stop["lat"],
            "longitude": stop["lon"],
            "status": "at-station",
            # THE FOURTH RETURN SITE, and the one 6.1 missed. A placement that omits
            # provenance does not fail: the model default fills `unknown`, so a train
            # in the terminal grace window would have claimed its own derivation was
            # undetermined. Nothing caught it because the committed capture has no
            # train in this window, which is exactly why the guard is now synthetic.
            "provenance": "placed",
            "stop_id": last["stop_id"],
            "stop_name": stop["name"],
            "delay": last["delay"],
            "prev_lat": None,
            "prev_lon": None,
            "prev_time": None,
            "next_time": last_time,
        }
    return None


# THE THREE KINDS OF IDENTITY WARNING, each its own count everywhere it is reported
# (/api/status njt_feeds, the poll's one log line, the contract monitor's WARN). They
# were one count until 2026-11-22, and it cost a diagnosis: contract monitor runs 452
# and 455 printed "3" and "1 entity.id/trip_short_name mismatches" for warnings that
# were none of them a number mismatch.
NUMBER_MISMATCH = "number-mismatch"
NO_IDENTITY = "no-identity"
REPEATED_IDENTITY = "repeated-identity"

# HOW A ROW'S IDENTITY WAS COME BY, when it was not a clean join. The row carries one
# of these under "identity"; a clean join carries no such key at all, so its row is the
# row it always was, byte for byte.
#
#   refuted    the trip joined and the train contradicts the join: entity.id is not the
#              train number the schedule gives that trip_id. Nothing is taken from the
#              schedule.
#   unjoined   the trip_id is not in the schedule, or the trip carries none (ADDED).
REFUTED = "refuted"
UNJOINED = "unjoined"


class IdentityWarning(NamedTuple):
    """One identity warning: its kind, the sentence the log prints, and, for a number
    mismatch, the pair and the trip it was found on (empty for the other two kinds)."""

    kind: str
    text: str
    entity_id: str = ""
    short_name: str = ""
    trip_id: str = ""


class TripUpdateBody(NamedTuple):
    """One trip-update body as a decode read it, and the wall-clock instant it was decoded
    at (the `now` handed to decode_njt_trip_updates).

    WHAT THE TRAINS POLL KEEPS FOR THE STATIC REFRESH (the design's 4.3 and Q21): the
    refresh's interlock decodes the latest body again, against a candidate generation and
    against the live one, and judges only on a body decoded within OBS_MAX_S of the moment
    it takes it (interlock_body_is_usable)."""

    raw: bytes
    decoded_at: float


@dataclass(frozen=True)
class IdentityReport:
    """What one decode found about its trains' identities.

    `joined` counts the running (not canceled) trip updates whose trip_id is in the
    schedule. `checked` counts those of them that could be checked at all, because the
    schedule gives a train number and the entity carries an id, and IT is the denominator
    a mismatch count means anything against: five mismatches of five checked is a schedule
    that is not this feed's, five of a thousand is not, and none of none is no evidence
    either way. The two are equal in every publication seen; a publication that dropped
    trip_short_name would join everything and check nothing (the branch's review, F1)."""

    joined: int
    checked: int
    warnings: list[IdentityWarning]
    # THE BODY RIDES THE REPORT, so the trains poll can keep it for the refresh's interlock
    # without widening the 4-tuple decode_njt_trip_updates and fetch_njt_trains return,
    # which the tests' stand-in fetches build. None from a report built by hand. Left out
    # of equality and repr: it is what was read, not what was found.
    body: TripUpdateBody | None = field(default=None, compare=False, repr=False)

    def of_kind(self, kind: str) -> list[IdentityWarning]:
        return [warning for warning in self.warnings if warning.kind == kind]

    def counts(self) -> dict[str, int]:
        """The counts as /api/status publishes them (models.NjtFeedHealth)."""
        return {
            "joined": self.joined,
            "checked": self.checked,
            "number_mismatches": len(self.of_kind(NUMBER_MISMATCH)),
            "no_identity": len(self.of_kind(NO_IDENTITY)),
            "repeated_identity": len(self.of_kind(REPEATED_IDENTITY)),
        }


# WHEN A COUNT OF NUMBER MISMATCHES MEANS THE SCHEDULE, and not one odd train: at least
# five of them, making up at least one in four of the trips that could be checked. Both
# arms are needed: the floor keeps a quiet night's one or two from being a share, and
# the share keeps a handful in a full feed from being a floor. In the 2026-11-22
# incident every joined train mismatched (37 of 37 in the one fetch generation counted
# in full, and 37 to 41 over the readings), and after the redeploy none did.
#
# WHOLE NUMBERS, because the monitor puts the rule to counts read off the wire, and an
# integer there can be too large to make a float of.
SCHEDULE_BEHIND_MIN_MISMATCHES = 5
SCHEDULE_BEHIND_ONE_IN = 4

# How long that must hold before /healthz says so. NJ Transit's realtime feed and its
# schedule endpoint do not move at one instant: contract monitor run 445 (2026-11-10)
# read 41 mismatches against a schedule it had just downloaded, and the next run's
# download agreed. Ten minutes is the band the operator's other codes use.
SCHEDULE_BEHIND_HOLD_S = 600.0


def can_judge_schedule(checked: int) -> bool:
    """Whether a decode checked enough trips to say anything about the schedule, for or
    against. Fewer than the mismatch floor could never reach it, so a feed of four is not
    in step: it is four trains, whatever they say."""
    return checked >= SCHEDULE_BEHIND_MIN_MISMATCHES


def mostly_checked(joined: int, checked: int) -> bool:
    """Whether at least half of what joined could be checked. A publication that dropped
    most of its train numbers joins everything and contradicts little, which reads as
    agreement to every other count."""
    return checked * 2 >= joined


def schedule_disagrees(number_mismatches: int, checked: int) -> bool:
    """The share alone: one in four or more of the checked trips contradict the schedule."""
    return number_mismatches * SCHEDULE_BEHIND_ONE_IN >= checked


def schedule_behind(number_mismatches: int, checked: int) -> bool:
    """Whether one decode's counts say the schedule is not the one the feed is keyed to.

    THE ONE STATEMENT OF THE RULE, read by the poller for njt-schedule-behind and by the
    contract monitor for production's counts, so the two cannot come to mean different
    things by the same words."""
    return number_mismatches >= SCHEDULE_BEHIND_MIN_MISMATCHES and schedule_disagrees(
        number_mismatches, checked
    )


class BehindRun(NamedTuple):
    """The first and the latest decode that schedule_behind held for with no decode in
    between that said otherwise, as the poller's clock read them. Failed polls and decodes
    that could not say may stand between the two."""

    since: float
    latest: float


def behind_run(run: BehindRun | None, report: IdentityReport, now: float) -> BehindRun | None:
    """The run after one more successful decode, or None when this decode ends it.

    A DECODE ENDS A RUN ONLY BY SAYING OTHERWISE, which takes trips enough to judge by and
    fewer than one in four of them contradicting the schedule. A failed poll calls nothing
    here, and a decode that cannot say (an empty overnight body, four trains at 02:00, four
    of five contradicting, which is drift too thin to raise and no evidence against it)
    returns the run as it found it, so neither ends one nor lengthens one. The hold is
    therefore measured between two decodes that both saw it, a feed that went dark after
    one bad decode never ages into the code by itself, and a raised code stays raised
    through a quiet night until a decode says otherwise."""
    mismatches = len(report.of_kind(NUMBER_MISMATCH))
    if schedule_behind(mismatches, report.checked):
        return BehindRun(run.since if run is not None else now, now)
    if can_judge_schedule(report.checked) and not schedule_disagrees(mismatches, report.checked):
        return None
    return run


def behind_past_hold(run: BehindRun | None) -> bool:
    """Whether a run has lasted long enough for /healthz to name it."""
    return run is not None and run.latest - run.since >= SCHEDULE_BEHIND_HOLD_S


# ---------------------------------------------------------------------------
# The static refresh's interlock (Release 2, Step 1; the design's Q21 and 3.2)
# ---------------------------------------------------------------------------


def interlock_body_is_usable(
    body: TripUpdateBody | None, taken_at: float, max_age_s: float
) -> bool:
    """Whether the interlock may judge on `body`, taken at `taken_at`: one the trains poll
    decoded no more than `max_age_s` (OBS_MAX_S, 600 s) before.

    THE TERMS A ROW'S AGE IS HELD TO (the design's "Open at the build", item 4). The age is
    the moment the interlock takes the body less the moment the poll decoded it, both on the
    wall clock, after the download and the build and not at the check's start; and a body
    is within the bound at exactly `max_age_s`, as a railroad row is within OBS_MAX_S at
    `clock - observed <= max_s` (feeds/railroad.py:248, :473), past it only beyond. The
    bound is passed in because this module cannot import cache at load (feeds/railroad.py
    reads it inside a function for the same cycle)."""
    return body is not None and taken_at - body.decoded_at <= max_age_s


def count_trip_updates(raw: bytes) -> int:
    """Every entity of a body that carries a trip update, CANCELED and DELETED included:
    interlock_counts' `trip_updates` (the design's third ruling's reading)."""
    return sum(1 for entity in parse_feed(raw).entity if entity.HasField("trip_update"))


def holds_candidate_back(
    live: IdentityReport,
    candidate: IdentityReport,
    live_witness: WitnessCounts,
    candidate_witness: WitnessCounts,
) -> bool:
    """Q21's interlock: keep the live generation, because the trains are in step under it
    and not under the candidate.

    THE LIVE SIDE, AS STEP 1 HAD IT: the live decode can judge (checked at least the floor,
    can_judge_schedule) and is not behind (schedule_behind does not hold for it). Its own
    misses do not take it off this side: they are the baseline the candidate is compared
    against. THE CANDIDATE IS HELD BACK when its decode is behind, or when its misses that are
    not ADDED exceed the live decode's by at least MISS_RUN_MIN (Q9's trigger, 3), so a
    candidate no worse than the live generation by that margin passes; and, from ruling N
    (Claude's sixth pass on PR #165, in place of ruling M's comparison of verdicts), when on
    the one body the candidate leaves more calls at stop ids it lacks than the live decode
    does, by more, from ruling P (Claude's seventh pass), than the trains it restores.
    `live_witness` and `candidate_witness` are each decode's whole WitnessCounts, read by the
    worker on that body.

    WHY A MARGIN AND NOT A LIMIT ON THE LIVE SIDE (Claude's pass on PR #165, item 1). Step 2
    first read the live side as "and its own misses are under Q9's trigger", so three trip
    ids the live schedule lacked let through a candidate that lacked every one: live 83
    joined, 3 missed; candidate 0 joined, 86 missed; promoted, where Step 1 held it. A
    train that misses both schedules counts on both sides and cancels in the difference.

    WHAT THIS REPLACED. Step 1 read the candidate's arm as "joins fewer of the body's trips
    than the live decode by at least the floor and one in four", because Q9's count did not
    exist yet (the design's 3.2: "Step 2 replaces 'joins fewer' with Q9's count of misses
    that are not ADDED"). A trip that joins neither decode is either ADDED, which misses
    both alike and counts here for neither, or a trip id one schedule lacks, which is a
    miss: so the new arm counts exactly the trains the old one inferred from a difference,
    without the ADDED ones in it. The margin is provisional, as Q9's numbers are.

    WHAT IT DOES NOT HOLD. A live decode that cannot judge (2026-11-03's shape, where the
    live schedule has none of the trains' trip ids) or one that is itself behind holds
    nothing back: the trains are not in step with what is serving. Neither decode able to
    judge is the other hold, bounded by one timer period, which the refresh owns
    (neither_can_judge)."""
    return interlock_holds_back(
        live_checked=live.checked,
        live_mismatches=len(live.of_kind(NUMBER_MISMATCH)),
        live_missed=live_witness.missed,
        live_absent_calls=live_witness.absent_stop_calls,
        candidate_checked=candidate.checked,
        candidate_mismatches=len(candidate.of_kind(NUMBER_MISMATCH)),
        candidate_missed=candidate_witness.missed,
        candidate_absent_calls=candidate_witness.absent_stop_calls,
    )


def interlock_holds_back(
    *,
    live_checked: int,
    live_mismatches: int,
    live_missed: int,
    live_absent_calls: int,
    candidate_checked: int,
    candidate_mismatches: int,
    candidate_missed: int,
    candidate_absent_calls: int,
) -> bool:
    """Q21's interlock over counts alone, the rule holds_candidate_back states over two
    decodes: the live side can judge and is not behind, and the candidate is behind, or
    leaves more calls at absent stop ids than the live side by more than the trains it
    restores, or misses at least MISS_RUN_MIN more that are not ADDED than the live side.

    ONE RULE, TWO READERS (Claude's second pass on PR #165, item 1). The worker asks it of
    its two decodes of one body (holds_candidate_back); the contract monitor asks it of each
    FAIL on production:njt-schedule, by either arm, to say whether the run vouches for its
    download, with the run's own decode of it as the candidate and the live side read at
    its strongest: the run's own checked, 0 mismatches, 0 missed, 0 calls at an absent stop
    id (rulings E, I, J and N, Claude's third to sixth passes on PR #165). Production's counts
    are of another trip-update body than the run's, so none of them is read there; the
    strongest live side is the one beside which the rule holds the most back, so the run
    vouches for nothing the worker would hold back, at the cost of not vouching for some
    downloads the worker would promote. It is still the strongest under ruling P: beside a
    live side missing none a candidate restores none, so any call holds it and the monitor's
    answer is as it was (ruling P (b)). What it vouches for licenses nothing: a Redeploy
    for NJ Transit's refresh is Ben's recorded decision (ruling L, his, Claude's fifth pass).
    Keyword arguments, so neither reader can hand a live count in a candidate's place.

    THE STOP ARM IS ONE COMPARISON OF COUNTS (ruling N, Claude's sixth pass on PR #165, on
    the sixth review round's F1 and the sixth outside review's first finding, in place of
    ruling M's comparison of verdicts). With the live side in step, the candidate is held
    back where, on the one body, it leaves more calls at stop ids it lacks than the live
    side does: candidate_absent_calls greater than live_absent_calls, which ruling P weighs
    against the trains the candidate restores (below). A threshold is for
    raising an alarm on one schedule (stop_past_threshold stays the stop run's, the code's
    and the monitor's own read); the interlock sets two schedules against each other on one
    body, where the same trip updates are read twice and any difference is the schedules',
    and under the committed schedule the committed capture reads 0 calls at an absent stop
    id, so one more is a difference and not noise. Ruling M's verdicts let through a
    candidate worse than a live side already short (Penn's 109 missing from both, Hoboken's
    63 from the candidate too: 42 calls beside 78), a station under the threshold (stop 54,
    4 calls), and a hold let go when a station's calls fell under five; and the share of
    fast pairs, which is no longer in the rule, kept a valid repair out for a day.

    THE STOP ARM WEIGHS WHAT THE CANDIDATE RESTORES (ruling P, Claude's seventh pass on PR
    #165, on the seventh review round's F2). The calls the candidate adds are held against
    the trains it restores: candidate_absent_calls less live_absent_calls greater than the
    larger of 0 and live_missed less candidate_missed. Under ruling N a candidate that
    restored 4 trains the live schedule misses and left 1 call at stop 46 was held, with no
    bound and nothing named, where `main` takes it; and one call the feed kept making at a
    stop id only the live schedule has would have held every later publication the same way.
    The larger of 0: a candidate that misses more restores none, and its calls are weighed
    against none. The MISS arm after it is unchanged. WHAT IT COUNTS AS A TRAIN RESTORED is
    `missed` alone, whether a running train's trip id is in the schedule: a trip id the
    candidate carries under another train's number counts as restored, and a refuted join it
    corrects does not; and a train restored reads on every board and the map as it did
    unjoined, where a call lost is a board row (the eighth review round's F1 to F3, pinned as
    built and left for a ruling).

    THE TRADES, named so each can be contested (ruling N (d)): equal counts are not held, so
    a gap both schedules share passes, and so does a candidate that leaves fewer calls at
    absent stop ids than the live side while losing another station (Penn restored, 42
    calls, Hoboken lost, 36); where no trip in the body calls at the lost station nothing is
    compared and the candidate passes; and stations whose ids are exchanged are not seen at
    all (owed to a branch of its own). Ruling P (c) names three more: a call and a train are
    weighed one for one; a candidate that restores no train is still held for one call for
    as long as the feed makes it, a judged hold having no bound (ruling O), since nothing
    measured says it is better and it is no worse for riders than the schedule held (a judged
    hold that lasts, named, is owed to the alarms branch); and the MISS arm still holds a
    candidate that misses three more trains whatever calls it restores, accepted.

    THE PRECEDENCE IS STEP 1'S, a trade named so it can be contested: a live side that
    cannot judge, or is behind by its numbers, is protected from nothing, so a candidate
    that cures a schedule behind is promoted even one stop short, and the stop run it opens
    keeps the code named and the evidence's rungs checking."""
    if not can_judge_schedule(live_checked) or schedule_behind(live_mismatches, live_checked):
        return False
    if schedule_behind(candidate_mismatches, candidate_checked):
        return True
    # Ruling P: the calls the candidate adds are weighed against the trains it restores, one
    # for one, and a candidate that restores none is weighed against none.
    if candidate_absent_calls - live_absent_calls > max(0, live_missed - candidate_missed):
        return True
    return candidate_missed - live_missed >= MISS_RUN_MIN


def neither_can_judge(live: IdentityReport, candidate: IdentityReport) -> bool:
    """Whether neither decode checked enough trips to judge by: the interlock's bounded hold
    (Q21), at most one timer period from the candidate's first hold in an unbroken run of
    holds no decode could judge (ruling O, Claude's sixth pass on PR #165; the seventh review
    round's F7: this said from the candidate's first hold of any kind, the rule ruling O
    replaced). A hold the interlock judged ends that run and has no bound."""
    return not can_judge_schedule(live.checked) and not can_judge_schedule(candidate.checked)


def interlock_counts(report: IdentityReport, witness: WitnessCounts) -> dict[str, int | bool]:
    """One decode's entry in static_archives.njt.interlock_counts: three of the five keys of
    IdentityReport.counts(), under the names njt_feeds publishes them by (the third ruling),
    and from Step 2 Q9's count, `missed`, by which the interlock now judges (the design's
    6.2: "so the counts the interlock serves stay the ones it judges by"); and from ruling M
    the stop witness's counts its threshold reads, `absent_stop_trips`, `measured_pairs` and
    `fast_pairs`, and whether it is past that threshold (`stop_past`), so a hold whose
    numbers and misses are equal says why, by either of the threshold's arms (the sixth
    review round's F6: with the absent stop ids alone, a hold by the share of fast pairs
    read as absent_stop_trips 0 beside stop_past true, and no count said what held it); and
    from ruling N the count the interlock now judges by, `absent_stop_calls`."""
    counts = report.counts()
    picked: dict[str, int | bool] = {
        key: counts[key] for key in ("joined", "checked", "number_mismatches")
    }
    return {
        **picked,
        "missed": witness.missed,
        "absent_stop_trips": witness.absent_stop_trips,
        "absent_stop_calls": witness.absent_stop_calls,
        "measured_pairs": witness.measured_pairs,
        "fast_pairs": witness.fast_pairs,
        "stop_past": stop_past_threshold(witness),
    }


# ---------------------------------------------------------------------------
# The two witnesses (Release 2, Step 2; the design's 3.8, Q8 and Q9)
# ---------------------------------------------------------------------------
#
# READ APART FROM THE DECODE. decode_njt_trip_updates is the rider's: its trains and
# arrivals are what the map and the boards show. These counts are the operator's and the
# refresh's, read by the trains poll in a step of their own (pollers._read_witnesses), so a
# fault in them costs no poll: the decode's products are then exactly what they were
# before Step 2, no run starts or ends, and the fault is published on njt_feeds
# (witness_error). Step 2's condition 6. They parse the body a second time to stay apart;
# a body is about a hundred trip updates.

# Q9 (provisional): 3 or more misses that are not ADDED in one decode start a MISS run,
# which triggers a check. 5 or more making 10% or more of the running trip updates, held
# 600 s, raise njt-schedule-behind. The counts are served so the numbers can be revisited.
MISS_RUN_MIN = 3
MISS_CODE_MIN = 5
MISS_CODE_ONE_IN = 10

# Q8 (provisional, on one snapshot, n = 1): 5 or more trips in one decode calling at a stop
# id the held table lacks, or 5 or more measured pairs above 250 km/h making 25% or more of
# its measured pairs, start a stop run, which triggers a check and, held 600 s, raises
# njt-schedule-behind. 250 km/h is also the per-trip mark that withholds a refuted or
# unjoined train's last-stop name. Measured for the design (2.6b) on the committed capture:
# 8 of 1,130 pairs above 250 km/h under the right table; 556 of 919 under 2026-11-03's
# renumbered one, with calls at absent ids dropped first, as this decoder drops them.
#
# THE FLOOR OF 5 FAST PAIRS (Claude's pass on PR #165, item 3, on the review round's F3).
# Without it one pair above 250 km/h on a quiet body, one of one or one of four, started a
# run and a check; the absent-stop arm and Q9's code each ask for 5, and so does this. The
# floor governs starting a run and meeting the threshold, never ending one: a decode at or
# past 25% on fewer than 5 fast pairs cannot say, and a run still ends only as Q8 has it.
STOP_RUN_MIN_TRIPS = 5
STOP_SPEED_KMH = 250.0
STOP_FAST_ONE_IN = 4
STOP_FAST_MIN = 5

# A train the schedule does not have by design: ADDED, which NJ Transit sends, and NEW, the
# relationship later GTFS-realtime versions give an extra trip in ADDED's place. Neither is a
# miss whatever trip id it carries; getattr, since older bindings have no NEW.
_EXTRA_TRIP_RELATIONSHIPS = frozenset({_TRIP_SR.ADDED, getattr(_TRIP_SR, "NEW", _TRIP_SR.ADDED)})

# The sphere 2.6b's measurement used (speed_witness.py), so the counts are its counts.
EARTH_RADIUS_M = 6371008.8


@dataclass(frozen=True)
class WitnessCounts:
    """What the two witnesses read off one trip-update body under one held generation.

    THE MISS (3.8, Q9). `running` counts the trip updates kept after CANCELED and DELETED
    are dropped, as the decode keeps them. `added` counts those marked ADDED (or NEW, its
    successor in later GTFS-realtime versions) by their own schedule_relationship.
    `missed` counts the rest whose trip id is PRESENT and absent from the held trips: a
    miss that is not ADDED. An ADDED trip is told by its relationship,
    not by its empty id, so one that carries a trip id is still `added`; and an update
    with an empty id that is not marked ADDED is no miss either, since there is no trip id
    for the schedule to lack (the empty id "checked beside" the relationship, 4.3).

    THE STOP WITNESS (3.8, Q8). `absent_stop_calls` counts the calls a running trip makes
    (SKIPPED and NO_DATA dropped, as the decode drops them, and a call that names no stop)
    whose stop id the held table lacks, which _ordered_calls drops before anything else
    sees it; `absent_stop_trips` the trips with at least one. `measured_pairs` counts the
    consecutive calls _ordered_calls keeps, in its order, that carry a time on each side
    (the first call's departure or arrival, the second's arrival or departure) a positive
    interval apart; `fast_pairs` those whose implied speed under the held table's places
    exceeds STOP_SPEED_KMH. That is 2.6b's decoder-order arm, `speed_witness.py`'s
    `pred_dep_arr` timing.

    `marked` is the keys (the rows' trip_id, _trip_key's) of the trips with a call at an
    absent stop id or a fast pair: the trips whose last-stop name withhold_names withholds
    where the row is refuted or unjoined (Q8: "on either of that trip's marks")."""

    running: int
    added: int
    missed: int
    absent_stop_trips: int
    absent_stop_calls: int
    measured_pairs: int
    fast_pairs: int
    marked: frozenset[str] = field(default=frozenset(), compare=False, repr=False)

    def counts(self) -> dict[str, int]:
        """The counts as /api/status publishes them on njt_feeds (models.NjtFeedHealth)."""
        return {
            "running": self.running,
            "added": self.added,
            "missed": self.missed,
            "absent_stop_trips": self.absent_stop_trips,
            "absent_stop_calls": self.absent_stop_calls,
            "measured_pairs": self.measured_pairs,
            "fast_pairs": self.fast_pairs,
        }


# The counts njt_feeds carries for the witnesses, null where no witness read the body (a
# failed poll, a report built by hand, a witness that raised).
WITNESS_COUNT_KEYS = (
    "running",
    "added",
    "missed",
    "absent_stop_trips",
    "absent_stop_calls",
    "measured_pairs",
    "fast_pairs",
)


def _distance_m(a: dict, b: dict) -> float | None:
    """The great-circle distance between two held stops, or None where their coordinates
    cannot be read as a place: the pair is then unmeasured.

    A VALUE NO PUBLISHER HAS SENT STOPS NOTHING. The gate accepts any float a stop row
    parses to, so a NaN or an infinite coordinate reaches here. An infinite one makes
    math.sin raise; a NaN carries through to h. EITHER IS UNMEASURED (Claude's pass on PR
    #165, item 7): a pair with no place is no evidence either way, so it must not count in
    measured_pairs, where it would thin the share and, as a decode's only pair, end a stop
    run (the clamp below used to turn a NaN h into 0 m, a slow measured pair). This is the
    backend's third finite check, pinned by file in audit F09's census, which stays open:
    it reads a place for the witness, never one the map draws. h is held to [0, 1] because
    rounding can carry it a hair past 1 near the antipode and a latitude past 90 can carry
    it below 0, where asin and sqrt raise."""
    try:
        lat1, lon1 = math.radians(a["lat"]), math.radians(a["lon"])
        lat2, lon2 = math.radians(b["lat"]), math.radians(b["lon"])
        h = (
            math.sin((lat2 - lat1) / 2) ** 2
            + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
        )
        if not math.isfinite(h):
            return None
        return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(min(1.0, max(0.0, h))))
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _pair_speeds(calls: list[dict], stops: dict[str, dict]) -> tuple[int, int]:
    """(measured pairs, pairs above STOP_SPEED_KMH) over one trip's ordered calls. A pair
    with no time on a side, no positive interval, or no place (_distance_m's None, a
    coordinate that is not a finite number among them) is left out of both."""
    measured = fast = 0
    for a, b in zip(calls, calls[1:], strict=False):
        start = a["departure"] if a["departure"] is not None else a["arrival"]
        end = b["arrival"] if b["arrival"] is not None else b["departure"]
        if start is None or end is None or not end > start:
            continue
        distance = _distance_m(stops[a["stop_id"]], stops[b["stop_id"]])
        if distance is None:
            continue
        measured += 1
        if distance / (end - start) * 3.6 > STOP_SPEED_KMH:
            fast += 1
    return measured, fast


def read_witnesses(raw: bytes, stops: dict[str, dict], trips: dict[str, dict]) -> WitnessCounts:
    """The MISS count and the stop witness for one body under one held generation's stops
    and trips (WitnessCounts says what each count is). Pure; raises what parse_feed raises
    on a body it cannot read, and the trains poll, which has already decoded the body,
    catches anything this raises (pollers._read_witnesses)."""
    running = added = missed = 0
    absent_trips = absent_calls = measured = fast = 0
    marked: set[str] = set()
    seen: set[str] = set()
    for position, entity in enumerate(parse_feed(raw).entity):
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        if tu.trip.schedule_relationship in _DROP_TRIP_RELATIONSHIPS:
            continue
        running += 1
        trip_id = tu.trip.trip_id or ""
        if tu.trip.schedule_relationship in _EXTRA_TRIP_RELATIONSHIPS:
            added += 1
        elif trip_id and trip_id not in trips:
            missed += 1
        key, _ = _trip_key(trip_id, entity.id, position, seen)
        absent = sum(
            1
            for stu in tu.stop_time_update
            if stu.schedule_relationship not in _DROP_STOP_RELATIONSHIPS
            and stu.stop_id
            and stu.stop_id not in stops
        )
        trip_measured, trip_fast = _pair_speeds(_ordered_calls(tu, stops), stops)
        absent_calls += absent
        absent_trips += 1 if absent else 0
        measured += trip_measured
        fast += trip_fast
        if absent or trip_fast:
            marked.add(key)
    return WitnessCounts(
        running, added, missed, absent_trips, absent_calls, measured, fast, frozenset(marked)
    )


def withhold_names(
    trains: list[dict],
    arrivals: dict[str, list[dict]],
    marked: frozenset[str],
    lines: dict[str, str],
) -> tuple[list[dict], dict[str, list[dict]]]:
    """The decode's products with the last-stop name withheld from every refuted or unjoined
    row whose trip the stop witness marks (Q8): such a row reads its line and number,
    _fallback_destination's name, the one a row reads where its last stop cannot be named.

    A clean join keeps its headsign: the mark withholds only what _destination named from
    the held table for a train the schedule cannot speak for. New lists of new rows, so a
    caller that catches a fault here still holds the decode's own, untouched."""
    if not marked:
        return trains, arrivals

    def named(row: dict) -> dict:
        if row.get("trip_id") in marked and row.get("identity") in (REFUTED, UNJOINED):
            return {
                **row,
                "headsign": _fallback_destination(lines, row.get("route_id"), row.get("train_num")),
            }
        return row

    return (
        [named(row) for row in trains],
        {stop: [named(row) for row in rows] for stop, rows in arrivals.items()},
    )


class MissRun(NamedTuple):
    """A MISS run (3.2, 3.8, Q9): the first and the latest decode whose misses that are not
    ADDED reached MISS_RUN_MIN, with no decode between that ended it; and, inside it, the
    first and the latest decode that also met the code's threshold (miss_meets_code), None
    until one has. Decodes that could not end it may stand between."""

    since: float
    latest: float
    code_since: float | None
    code_latest: float | None


def miss_meets_code(counts: WitnessCounts) -> bool:
    """Q9's code threshold: 5 or more misses that are not ADDED, making 10% or more of the
    running trip updates. Whole numbers, as schedule_disagrees compares them."""
    return counts.missed >= MISS_CODE_MIN and counts.missed * MISS_CODE_ONE_IN >= counts.running


def miss_run(
    run: MissRun | None, counts: WitnessCounts, checked: int, now: float
) -> MissRun | None:
    """The MISS run after one more decode the witness read, or None when this decode ends it.

    It STARTS at the first decode whose misses that are not ADDED reach Q9's trigger, and
    then HOLDS until a decode says otherwise (3.2), so a count moving about the trigger
    starts one run, not one per crossing. It ENDS only at a decode that can judge (`checked`,
    the decode's IdentityReport's, at least SCHEDULE_BEHIND_MIN_MISMATCHES) and counts no miss
    that is not ADDED. Any other decode returns the run as it found it, as behind_run does
    for a decode that cannot say.

    THE CODE'S OWN RUN, inside it, is held the way the behind run is (Q9: "held 600 s"): it
    starts at a decode that meets the code's threshold, lengthens at each that does, and
    ENDS at a decode that can judge and does not, as a decode that can judge and is under
    the behind rule's share ends a behind run; a decode that cannot judge leaves it. So the
    code needs 600 s of decodes that all met it or could not say (the review round's F2: it
    used to end only with the whole MISS run, so two decodes that met it three hours apart,
    with judged decodes under it between, raised it)."""
    if counts.missed >= MISS_RUN_MIN:
        meets = miss_meets_code(counts)
        code_since = run.code_since if run is not None else None
        code_latest = run.code_latest if run is not None else None
        if meets:
            code_since = code_since if code_since is not None else now
            code_latest = now
        elif can_judge_schedule(checked):
            code_since = code_latest = None
        return MissRun(run.since if run is not None else now, now, code_since, code_latest)
    if can_judge_schedule(checked) and counts.missed == 0:
        return None
    if run is not None and can_judge_schedule(checked):
        # One or two misses at a decode that can judge: under the trigger and the code, so
        # the code's run ends here while the MISS run holds (it ends only at none).
        return run._replace(code_since=None, code_latest=None)
    return run


def miss_past_hold(run: MissRun | None) -> bool:
    """Whether a MISS run's code threshold has held long enough for /healthz to name it."""
    return (
        run is not None
        and run.code_since is not None
        and run.code_latest is not None
        and run.code_latest - run.code_since >= SCHEDULE_BEHIND_HOLD_S
    )


class StopRun(NamedTuple):
    """A stop run (3.2, 3.8, Q8): the first and the latest decode past Q8's threshold
    (stop_past_threshold), with no decode between that ended it."""

    since: float
    latest: float


def stop_share_past(counts: WitnessCounts) -> bool:
    """Q8's share arm, for starting a run and meeting the threshold: STOP_FAST_MIN (5) or
    more measured pairs above STOP_SPEED_KMH, making 25% or more of the measured pairs. A
    decode that measured none has no share, and five fast pairs are five measured."""
    return (
        counts.fast_pairs >= STOP_FAST_MIN
        and counts.fast_pairs * STOP_FAST_ONE_IN >= counts.measured_pairs
    )


def stop_share_under(counts: WitnessCounts) -> bool:
    """Q8's share, for ending a run: under 25% of at least one measured pair above
    STOP_SPEED_KMH. NO FLOOR HERE: a decode at or past 25% on fewer than five fast pairs is
    neither past (stop_share_past) nor under, so it cannot say. NO SHARE OF NO PAIRS: a
    decode that measured none (an overnight body, a feed of trains with no times) is not
    under either."""
    return (
        counts.measured_pairs > 0 and counts.fast_pairs * STOP_FAST_ONE_IN < counts.measured_pairs
    )


def stop_past_threshold(counts: WitnessCounts) -> bool:
    """Q8's threshold for the check and the code: 5 or more trips calling at a stop id the
    held table lacks, or 5 or more measured pairs above STOP_SPEED_KMH making 25% or more of
    the measured pairs."""
    return counts.absent_stop_trips >= STOP_RUN_MIN_TRIPS or stop_share_past(counts)


def stop_run(run: StopRun | None, counts: WitnessCounts, now: float) -> StopRun | None:
    """The stop run after one more decode the witness read, or None when this decode ends it.

    It STARTS at the first decode past Q8's threshold and HOLDS until a decode says
    otherwise. It ENDS only at a decode in which no trip calls at a stop id the held table
    lacks and under 25% of its measured pairs exceed STOP_SPEED_KMH (Q8, stop_share_under),
    which takes a measured pair. Any other decode returns the run as it found it, as
    behind_run does for a decode that cannot judge: one that measured none, one with one to
    four trips at an absent stop id, and one at or past 25% on fewer than five fast pairs,
    which the floor keeps from starting a run and does not let end one (item 3)."""
    if stop_past_threshold(counts):
        return StopRun(run.since if run is not None else now, now)
    if counts.absent_stop_trips == 0 and stop_share_under(counts):
        return None
    return run


def stop_past_hold(run: StopRun | None) -> bool:
    """Whether a stop run has lasted long enough for /healthz to name it."""
    return run is not None and run.latest - run.since >= SCHEDULE_BEHIND_HOLD_S


def _own_last_stop(tu, stops: dict[str, dict]) -> dict | None:
    """The stop this trip update itself ends at, or None when it cannot be named.

    THE LAST STOP THE TRAIN IS STILL GOING TO, which takes two readings the feed forces:

      * A SKIPPED stop is not one it goes to. A partially canceled train drops its
        terminal and keeps its row, and the stop it now ends at is the last one left.
        NO_DATA is kept: it says no prediction exists, not that the train does not call.
      * FEED ORDER IS NOT TRAVEL ORDER. On the committed capture six live trips list a
        SKIPPED intermediate stop after their terminal, so the order is stop_sequence
        wherever every remaining stop carries one (decoder law 5's rule, the one
        _ordered_calls applies), and feed order otherwise.

    NONE RATHER THAN AN EARLIER STOP when the last one is not in the schedule's stops,
    or any call names no stop at all: the last stop the schedule HAPPENS to know is not where the
    train is going, and naming it would be exactly the kind of wrong this rule exists to
    end.

    THE NAME IS THE HELD SCHEDULE'S, and that is the one thing here still taken from it.
    Where NJ Transit renumbers its STOPS too, as it did on 2026-11-03, the held table's
    name for the last call can be another station's (on 62 of 90 trips of the design's
    stand-in, 2.6b). So a refuted or unjoined train that the stop witness marks, a call at
    a stop id the held table lacks or a pair above STOP_SPEED_KMH, does not keep it: the
    trains poll withholds it after the decode (withhold_names), and the row reads its line
    and number (_fallback_destination), Q8. Withheld there, not here, so a fault in the
    witness costs a rider nothing the decode would have shown (the design's 6.2, Step 2's
    condition 6)."""
    going_to = [stu for stu in tu.stop_time_update if stu.schedule_relationship != _STOP_SR.SKIPPED]
    # A call that names no stop leaves the update unable to say where it ends: nothing puts
    # that call before or after the others.
    if not going_to or not all(stu.stop_id for stu in going_to):
        return None
    if all(stu.HasField("stop_sequence") for stu in going_to):
        # A STABLE sort, so of two calls with one sequence the later listed is the later
        # call, as it is to _ordered_calls.
        going_to.sort(key=lambda stu: stu.stop_sequence)
    return stops.get(going_to[-1].stop_id)


def _destination(
    tu,
    stops: dict[str, dict],
    lines: dict[str, str],
    route_id: str | None,
    train_num: str | None,
) -> str | None:
    """Where a train the schedule cannot speak for is going.

    ITS OWN LAST STOP, BY NAME, because that is what NJ Transit's own headsign is.
    Measured against the publication in force on 2026-11-22 (njtransit.com's public
    rail_data.zip): the headsign is the name of the trip's last stop on 1441 of 1441
    rail trips, so on all 42 refuted and all 8 unjoined trips sampled from production
    that evening; on the boards themselves the last call a trip showed was its terminal
    on 39 of the 39 whose terminal row was visible. Re-joining the held schedule by
    train number was measured beside it and refused: one sampled number was ambiguous,
    one absent, and one answered with another destination.

    THE LINE AND THE TRAIN NUMBER when that stop cannot be named ("Main/Bergen County
    Line 1724"), and never a bare route id: "5 1724" was what riders read, and 5 is a
    key in NJ Transit's tables rather than a name."""
    last = _own_last_stop(tu, stops)
    if last is not None and last["name"]:
        return last["name"]
    return _fallback_destination(lines, route_id, train_num)


def _fallback_destination(
    lines: dict[str, str], route_id: str | None, train_num: str | None
) -> str | None:
    """A train's name where its own last stop is not named: the line and the number, the
    line alone, or "Train" and the number (_destination). Also what withhold_names gives a
    row whose last-stop name the stop witness withholds, so a withheld row reads exactly
    as a train whose last stop the held table could not name."""
    line = lines.get(route_id or "")
    if line and train_num:
        return f"{line} {train_num}"
    return line or (f"Train {train_num}" if train_num else None)


def _identity(
    tu,
    entity_id: str,
    trips: dict[str, dict],
    stops: dict[str, dict],
    lines: dict[str, str],
    position: int,
    seen: set[str],
) -> tuple[dict, list[IdentityWarning]]:
    """(identity fields, warnings) for one trip_update.

    THE JOIN, AND THE TRAIN'S OWN WORD ON IT. trip_id joins app.state.njt_trips for
    route_id, headsign and the train number; entity.id is the train number too, and the
    2026-08-05 probe found the two equal at 745 of 745 observations. This docstring used
    to conclude that a mismatch would never happen and to ask, if it did, which side had
    moved. It has happened, and we know. NJ Transit numbers its trips 1..N in each
    publication, so a republication hands a trip_id to another train; this process keeps
    the publication it loaded at start (A06), so after one the JOIN is what moved and
    entity.id still names the train in front of the rider. On 2026-11-22 production was
    still serving the joined answer from a schedule loaded on the 12th: 37 of 37 joined
    trains in one generation wore another train's destination and number, an NEC train to
    New York reading "Port Jervis".

    SO A REFUTED JOIN GIVES THE ROW NOTHING. Where the schedule's train number and
    entity.id disagree, the number is entity.id, the destination is _destination's, and
    the route is the realtime route_id alone: the schedule's route_id is the other
    train's as surely as its headsign is. The row is marked "refuted" so a board or a
    train can be told from a clean join. The mismatch is still warned about, as its own
    kind, because one or two of them is news and a feed full of them is a schedule that
    needs replacing (schedule_behind).

    AN UNJOINED TRIP TAKES THE SAME DESTINATION RULE, and is marked "unjoined". It is the
    documented shape for ADDED (decoder law 3), and it is also what a trip the held
    schedule has never heard of looks like, which after a republication can be a whole
    line. The join miss is NOT a warning: warning on ADDED would train the operator to
    ignore the signal that matters.

    WHAT NO RULE HERE CAN SEE. A trip whose id AND number both survive a republication
    under a changed destination: it is not refuted, and it shows the held schedule's
    (between an archived 2026-09 publication and the one in force on 2026-11-22 one rail
    trip kept both, and its destination with them). A trip there is nothing to check by,
    because the schedule gives no number or the entity no id: it shows the schedule's, as
    it always has, and is counted as joined and not as checked. And a republication that
    moves the stop ids too (_own_last_stop).

    A CLEAN JOIN IS THE ROW IT ALWAYS WAS, with one exception no publication has shown: a
    joined trip whose headsign is blank is named by its own last stop, unmarked, where it
    read the route id and the number.

    NJ TRANSIT'S ADDED TRIPS CARRY AN EMPTY trip_id. Measured on a live capture:
    164 trip_updates, 128 with a trip_id that joined, and the other 36 all ADDED
    with trip_id "". So the identity below CANNOT key on trip_id for these, and the
    consequence of getting it wrong is not cosmetic: 36 extras sharing one key
    collapse to a single train, which is 35 trains vanishing from the map on
    exactly the disrupted nights extras are running.

    THE FALLBACK CHAIN IS trip_id, THEN entity.id, THEN POSITION, and each step is
    there for a measured reason. entity.id is the train number, unique per train,
    and the probes found it equal to trip_short_name at 745 of 745 for scheduled
    trips, so it is the right identity for an ADDED one. Position is the last
    resort for an entity carrying NEITHER, which collapses everything into a single
    "njt:" key otherwise; it is not stable across polls, and that is correct,
    because a train the feed gives no identity at all cannot be tracked between
    polls and pretending otherwise would animate one train into another. That case
    also raises a warning, because a trip_update with no identity of any kind would
    be a new NJT fact.

    AND THE CHAIN IS CHECKED FOR COLLISIONS, because every step above reasons about
    ONE entity and none of them can see a second entity arriving at the same key.
    GTFS-RT requires FeedEntity.id to be unique within a message and NJT has honored
    that in every probe, so `seen` should never fire. But the empty trip_id this
    chain exists for was also unpredicted, and the two failure modes are not
    symmetric: an entity with NO identity warns loudly, while two entities sharing
    one identity would be silent, and silent is the shape that puts several running
    trains on a board as one. A repeat is separated by position and announced.
    """
    trip_id = tu.trip.trip_id or ""
    static = trips.get(trip_id) or {}
    scheduled_num = static.get("short_name")
    checked = bool(static and entity_id and scheduled_num)
    refuted = checked and entity_id != scheduled_num
    realtime_route = tu.trip.route_id or None

    route_id: str | None = realtime_route
    train_num: str | None = entity_id or None
    headsign: str | None = None
    if not refuted:
        # The realtime route_id is preferred when present: for an ADDED trip it is the
        # only route there is, and for a scheduled trip the probe found the two agree.
        route_id = realtime_route or static.get("route_id")
        train_num = scheduled_num or train_num
        headsign = static.get("headsign")
    if headsign is None:
        headsign = _destination(tu, stops, lines, route_id, train_num)

    warnings = []
    if refuted:
        warnings.append(
            IdentityWarning(
                NUMBER_MISMATCH,
                f"entity.id {entity_id!r} does not match trip_short_name {scheduled_num!r} "
                f"for trip {trip_id!r}",
                entity_id=entity_id,
                short_name=scheduled_num or "",
                trip_id=trip_id,
            )
        )
    elif not trip_id and not entity_id:
        warnings.append(
            IdentityWarning(
                NO_IDENTITY,
                f"trip_update at position {position} carries neither a trip_id nor an "
                "entity.id, so it has no identity that survives a poll; keyed by position",
            )
        )

    key, repeated = _trip_key(trip_id, entity_id, position, seen)
    if repeated:
        warnings.append(
            IdentityWarning(
                REPEATED_IDENTITY,
                f"trip_update at position {position} repeats the identity "
                f"{_asked_key(trip_id, entity_id, position)!r} of an "
                "earlier entity in this feed; keyed by position so the two do not "
                "collapse into one train",
            )
        )
    mark = REFUTED if refuted else (None if static else UNJOINED)
    fields = {
        "trip_id": key,
        "route_id": route_id,
        "headsign": headsign,
        "train_num": train_num,
        "joined": bool(static),
        "checked": checked,
        # Spread into the served rows as it is, so a clean join adds no key to one.
        "mark": {"identity": mark} if mark else {},
    }
    return fields, warnings


def _asked_key(trip_id: str, entity_id: str, position: int) -> str:
    """THE KEY a trip update asks for. Falls through trip_id, entity.id, position: see
    _identity's docstring for why each step exists and what each one costs."""
    if trip_id:
        return trip_id
    if entity_id:
        return f"{SYSTEM}:{entity_id}"
    return f"{SYSTEM}:position-{position}"


def _trip_key(trip_id: str, entity_id: str, position: int, seen: set[str]) -> tuple[str, bool]:
    """(the key handed out, whether the asked one was already taken) for one running trip
    update, and the key recorded in `seen`.

    ONE FUNCTION FOR THE DECODE AND THE WITNESS (read_witnesses), so the keys the stop
    witness marks are the keys the decode's rows carry, by construction and not by two
    walks kept in step by hand.

    THE COLLISION CHECK, which is about the only thing the chain cannot see. First one in
    keeps the clean key; a repeat is pushed onto a position-suffixed one. That suffix is not
    stable across polls, and neither is anything else here: two entities the feed made
    indistinguishable cannot be told apart between polls by any rule. Losing the animation
    is the small cost; losing the train is the one worth refusing. Separated with
    ":position-", matching the last resort and staying URL-safe, since these ids are what a
    future per-train route would be keyed on and "#" would be read as a fragment.

    Recording the key actually HANDED OUT, not the one asked for. The suffix already makes
    it unique (position is), so this is redundant for the shapes measured; it is what keeps
    the set meaning "keys in use" rather than "keys requested", which is the invariant a
    third duplicate would rely on."""
    key = _asked_key(trip_id, entity_id, position)
    repeated = key in seen
    if repeated:
        key = f"{key}:position-{position}"
    seen.add(key)
    return key, repeated


def decode_njt_trip_updates(
    raw: bytes,
    stops: dict[str, dict],
    trips: dict[str, dict],
    now: float,
    lines: dict[str, str] | None = None,
) -> tuple[list[dict], dict[str, list[dict]], float | None, IdentityReport]:
    """Decode the NJT TripUpdates feed into (trains, arrivals, feed_timestamp, identity).

    One parse, one walk, two products, matching every other decoder in this
    package. `identity` is the IdentityReport for the poll result: how many trips
    joined, and every identity warning by kind. It is deliberately not an error, and
    no warnings is the expected state.

    `lines` is the rider-facing name of each route (njt_static.build_njt_line_names),
    read only for a train whose own last stop cannot be named.

    CANCELED IS FILTERED ONCE, AT THE TOP OF THE WALK (decoder law 1), which is
    what makes the phantom impossible rather than merely unlikely: both products
    are built below that line, so no consumer can reconstruct a canceled trip from
    either of them. A partial cancellation is not this shape at all: it arrives as
    a live trip with SOME stops SKIPPED, so it flows through here and loses only
    the dropped stops, which is exactly right.
    """
    # parse_feed rejects an empty or malformed body (C3). A VALID feed with zero
    # entities decodes normally and yields zero trains, which is the overnight
    # state the probe recorded as a 13-byte body (decoder law 6).
    feed = parse_feed(raw)
    # Hoisted from the return: every row below is dated by it (see the train emit).
    feed_header = _header_timestamp(feed)

    trains: list[dict] = []
    arrivals: dict[str, list[dict]] = defaultdict(list)
    joined = checked = 0
    warnings: list[IdentityWarning] = []
    # The keys handed out so far in THIS decode, so _identity can refuse to hand the
    # same one to two entities. Scoped to the walk, never carried between polls: a
    # key repeating across polls is the same train, which is the whole point of a key.
    seen_keys: set[str] = set()

    for position, entity in enumerate(feed.entity):
        if not entity.HasField("trip_update"):
            continue
        tu = entity.trip_update
        if tu.trip.schedule_relationship in _DROP_TRIP_RELATIONSHIPS:
            # DECODER LAW 1. The probe's canceled trips keep full arrival and
            # departure times on every stop, so nothing downstream could tell them
            # from a running train; this line is the only thing between that trip
            # and a rider's departure board.
            continue

        identity, entity_warnings = _identity(
            tu, entity.id, trips, stops, lines or {}, position, seen_keys
        )
        joined += identity["joined"]
        checked += identity["checked"]
        warnings.extend(entity_warnings)

        calls = _ordered_calls(tu, stops)

        # ARRIVALS: every surviving call still ahead of now. Built from the SAME
        # filtered call list as placement, so a stop dropped for one is dropped for
        # both by construction rather than by two rules kept in step by hand.
        for call in calls:
            when = _still_upcoming(call)
            if when is None or when < now - _JUST_PASSED_GRACE_S:
                continue
            arrivals[call["stop_id"]].append(
                {
                    "train_num": identity["train_num"],
                    "route_id": identity["route_id"],
                    "headsign": identity["headsign"],
                    "arrival": call["arrival"],
                    "departure": call["departure"],
                    "delay": call["delay"],
                    "trip_id": identity["trip_id"],
                    "observed_at": feed_header,
                    "provenance": "reported",
                    **identity["mark"],
                }
            )

        placement = _place(calls, stops, now)
        if placement is None:
            continue
        trains.append(
            {
                "system": SYSTEM,
                "id": identity["trip_id"],
                "trip_id": identity["trip_id"],
                "route_id": identity["route_id"],
                "headsign": identity["headsign"],
                "train_num": identity["train_num"],
                # THE HEADER, BECAUSE NOTHING ELSE HERE IS DATED. NJ Transit publishes
                # no vehicle feed at all (the reasoning is at the poller registry) and
                # none of its 112 trip_updates on the committed capture carries a
                # timestamp, so the message's own generation time is the only clock
                # behind every position and every departure below. Unlike Metro-North's
                # it is a good one: generation every ~11.8s and 9s to 23s of lag at
                # peak, measured, which is why this row is age-gated and MNR's is not.
                # THE FRESHNESS BUDGET, DERIVED at the top of this file is the working.
                "observed_at": feed_header,
                **placement,
                **identity["mark"],
            }
        )

    report = IdentityReport(joined, checked, warnings, body=TripUpdateBody(raw, now))
    return trains, _trim_njt_arrivals(arrivals), feed_header, report


def _trim_njt_arrivals(arrivals: dict[str, list[dict]]) -> dict[str, list[dict]]:
    """Sort each stop's departures soonest-first and cap them.

    Its own trim rather than feeds.shared._trim_arrivals because the shape differs:
    that one takes {stop: {bucket: [...]}} and NJT's index is flat (see
    ARRIVALS_PER_STOP). Sorted on _still_upcoming, the SAME key the arrivals
    filter admitted the row on, then by train number so two departures sharing a
    minute order deterministically across polls rather than by dict insertion.
    Sharing the key is what keeps a dwelling train from sorting by an arrival five
    minutes past while a rider is reading a board ordered by departure.
    """
    trimmed: dict[str, list[dict]] = {}
    for stop_id, rows in arrivals.items():
        rows.sort(key=_arrival_sort_key)
        trimmed[stop_id] = rows[:ARRIVALS_PER_STOP]
    return trimmed


def _arrival_sort_key(row: dict) -> tuple[bool, float, bool, str]:
    """Soonest first, then by train number, with both unknowns sorted LAST.

    Two defensive halves, and the second is the one that bites. A timeless row
    cannot reach here, since the arrivals filter admits a call only after
    _still_upcoming returned a number, but a bare `_still_upcoming(row)` in the key
    would raise TypeError rather than misorder if that ever stopped being true, so
    the flag makes the key total instead of leaving a crash for a future caller.

    A row with NO train number can reach here: an entity carrying neither a trip_id
    nor an entity.id gets train_num None. Falling back to "" alone would sort it
    ahead of every named train, so on a stop where several departures share a
    minute the nameless rows would take the six slots and evict real trains from a
    rider's board. Unknown identity loses the tie-break instead of winning it.
    """
    when = _still_upcoming(row)
    train_num = row["train_num"]
    return (when is None, when if when is not None else 0.0, train_num is None, train_num or "")


async def fetch_njt_trains(
    stops: dict[str, dict],
    trips: dict[str, dict],
    lines: dict[str, str] | None = None,
    post=None,
) -> tuple[list[dict], dict[str, list[dict]], float | None, IdentityReport]:
    """Fetch and decode the NJT TripUpdates feed.

    THROUGH njt_post AND NOTHING ELSE. That is not a style preference: the token
    cache behind it is what makes three NJT callers (this poller, the alerts
    poller, the static loader) share one token and produce exactly one re-mint
    when it expires, out of ten a day per account (njt_auth.DAILY_MINT_LIMIT). A
    direct POST here would route around the single-flight lock and turn every
    concurrent expiry into N mints.

    `post` is injectable for tests; production uses njt_auth.njt_post. Nothing is
    caught here: an unconfigured deployment raises NjtNotConfigured and every
    other failure raises its own type, so the REFRESHER decides what each one
    means for the cache. A decoder that swallowed them would have to guess.
    """
    sender = post if post is not None else njt_auth.njt_post
    raw = await sender(NJT_TU_URL, {})
    return decode_njt_trip_updates(raw, stops, trips, time.time(), lines)


def log_cross_check(report: IdentityReport) -> None:
    """Log one decode's identity warnings, at most one line per poll.

    EACH KIND IS COUNTED BY ITSELF and the first warning is quoted whole. One line
    rather than one per train, because a schedule that has fallen behind mismatches the
    whole feed at once (37 to 41 trains a poll in the 2026-11-22 incident, every 20 s),
    and that many lines a poll would bury the signal the line exists to raise.
    """
    if not report.warnings:
        return
    counts = report.counts()
    logger.warning(
        "NJ Transit trip identity: %d number mismatch(es) of %d checked trip(s), "
        "%d with no identity, %d repeated; first: %s",
        counts["number_mismatches"],
        counts["checked"],
        counts["no_identity"],
        counts["repeated_identity"],
        report.warnings[0].text,
    )
