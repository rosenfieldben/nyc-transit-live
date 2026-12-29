// NJ Transit Rail layer: route lines, station markers, placed train markers, and
// the per-poll apply. Shared global scope.
//
// ITS OWN FILE RATHER THAN A FOURTH BRANCH IN railroad.js. NJ Transit is a
// commuter railroad and the temptation to fold it into the LIRR/MNR file is real,
// but the two share almost nothing below the surface: NJT has its own endpoints,
// its own per-route colours served by the feed (the railroads publish none), a
// route id namespace that needs no system qualifier (LIRR and MNR ids collide with
// each other and NJT's do not collide with themselves), a FLAT arrivals payload
// where the railroad's is bucketed by direction, and no GPS trains at all. What it
// does share is the machinery, and that is reused wholesale from systems/shared.js
// and helpers.js rather than copied.

/* ---------------- NJ Transit Rail ---------------- */

// route_id -> css colour, rider-facing name, and glide geometry, all three built
// in ONE pass over ONE /api/njt-routes payload by njtRouteTables. Reassigned
// together rather than filled in place, which is what makes "the line that draws
// and the line that glides came from the same response" structural instead of a
// promise in a comment.
//
// EVERY READ GOES THROUGH njtBranch / njtRouteName, never through a bare
// .get(): both tables are empty until loadNjtRoutes resolves (several seconds
// after the first /api/njt-trains poll has already painted markers on a cold
// start), and route 17, the event-only Meadowlands Rail Line, has no trips in an
// ordinary publication and so never appears here at all. A missing route is the
// normal case on this layer, not an error state.
//
// RULING R1 MOVED THE COLOUR HALF OF THAT SENTENCE. `njtRouteColor` was the read for the tag, the
// popup head, the station board's badge and the panel's chip, and the tag and the head had already
// moved to the PUBLISHED pair through njtBranch (finding N6, "two answers for one judgment": the two
// resolvers disagree on a route the routes endpoint never carries, #6d6e71 against #4a4e69). R1
// moved the other two, so the colour read is njtBranch's everywhere except the route LINE below,
// which is the last residue of N6 on this layer and is recorded as such in the ledger. The
// cold-start and route-17 argument above applies unchanged: njtBranch's own
// `?? { color: null, textColor: null }` is the same empty-table guard njtRouteColor was.
let njtRouteColors = new Map();
let njtRouteNames = new Map();
let njtRouteIndex = new Map();
/* MR3's two, reassigned wholesale with the rest (see the comment above: every read goes
   through a helper that names the binding at call time, never a captured local).
   `njtRoutePaints` is the feed's RAW pair, hex with no "#" and null for a blank column,
   because railBranchPaint has to see what was published: njtRouteColors has already folded a
   missing colour into a css fallback. `njtRouteShortNames` is route_short_name, which is the
   code the tag prints for this agency and which the endpoint began serving on this branch. */
let njtRoutePaints = new Map();
let njtRouteShortNames = new Map();

// stop_id -> [lat, lon], from /api/njt-stops. It exists for the glide rather than
// for the markers: njtGlideTrain needs the coordinates of the stop a train is
// heading for, because this feed's payload carries the train's CURRENT position
// where every other system's carries its next station. See that helper for what
// went wrong before it did.
const njtStopCoords = new Map();

// NJT inter-station gaps are commuter-railroad gaps, not subway ones (Trenton to
// Princeton Junction is further than any LIRR hop), so the glide takes the
// railroad tolerances rather than the subway's. Same constants, same reason they
// were widened for the railroads in the first place.
const NJT_SLICE_OPTS = { maxSlice: RAILROAD_ROUTE_MAX_SLICE, acceptDist: RAILROAD_ROUTE_ACCEPT_DIST };

// THE TWO NJ TRANSIT TABLES' STAMPS (Release 2, Step 3), the archive their answers name.
// `g` is the stamped URL a live answer named; the boot retry asks the bare one.
defineStaticTable("njtRoutes", ["njt"], (g) => loadNjtRoutes(g), () => applyRowsAgain(njtTrainRecords, applyNjt));
defineStaticTable("njtStops", ["njt"], (g) => loadNjtStops(g));

// The line layers the routes table drew, replaced as a set at a reload (swapLayerSet).
const njtRouteLayers = [];

// NJ Transit's route tables as live rows may join them: the real ones while the routes table's
// stamp equals the rows' (Release 2, Step 3), and none otherwise, so a row under a stamp the
// page does not hold reads as a route the table lacks, which is the normal case on this layer.
const NJT_NO_ROUTES = new Map();
function njtRoutesJoined() {
  return staticJoin(["njtRoutes"], "njt");
}
// ITEM 39: A STATION'S OWN ROUTE IDS come from the stations table, so they are joined to the
// routes table only while the two tables hold one stamp, and never under an envelope's: the
// board kept on a moved popup names the old stamp, and under it the new table's route ids read
// the old routes table (route 2, Montclair-Boonton under A, on a Newark Penn that B's table
// says only the Northeast Corridor calls at).
function njtStationRoutesJoined() {
  return tableSuppliedJoin("njtStops", ["njtRoutes"], "njt");
}
function njtRouteNamesJoined(joined = njtRoutesJoined()) {
  return joined ? njtRouteNames : NJT_NO_ROUTES;
}

async function loadNjtRoutes(g = null) {
  /* THROUGH fetchRoutesPayload FOR short_name (R-d, shared.js carries the whole argument). It is
     the field this stage's tag PRINTS for this agency, and it began being served on this branch,
     so a response cached from before the backend rolled would make all twelve tags read "9",
     "10", "11" instead of NEC, NJCL, RARV. One re-read past the HTTP cache, then the route id,
     which is what railBranchCode falls back to for a route it cannot name. Since Release 2,
     Step 3 through fetchStaticAnswer, the same read with the stamps its answer named. */
  const answer = await fetchStaticAnswer("/api/njt-routes", { g, field: "short_name" });
  // AN EMPTY PAYLOAD WAS AMBIGUOUS HERE, and the stamp settles it (ruling 87,
  // staticListTaken). /api/njt-routes serves [] for three states: a failed (and
  // retrying) load and a deployment with no NJT credentials, which name no stamp and
  // are asked again; and a READY load whose publication carried no shapes.txt, a
  // legitimate steady state, which names its publication and is taken, so a map that
  // drew another publication's lines lets them go. All three are asked past, as they
  // always were, the last by shared.js's askWhileEmpty: a damaged copy's build and its
  // repaired one carry one stamp, and only asking finds the lines. The stations and the
  // trains do not wait on this: they are separate loaders and a separate poll, so an
  // NJT with no geometry still draws its whole railroad minus the lines, which is
  // decision (a) of this phase.
  const routes = staticListTaken(answer);
  if (!routes) return false; // warming 503, a network error, or an unnamed []: retry
  return takeStaticTable("njtRoutes", answer, () => buildNjtRoutes(routes));
}

// THE NEW SET, BUILT BEFORE THE OLD ONE IS TOUCHED (ruling 27): the tables from one payload and
// the lines drawn off the map, then one synchronous swap that assigns the tables and moves the
// lines, so no frame shows an empty layer and a build that throws replaces nothing.
function buildNjtRoutes(routes) {
  const tables = njtRouteTables(routes, polylineCumLengths);
  /* MR3, round 4: THROUGH railroad.js's railDrawRibbons rather than a pair of polylines here.
     The argument and the measurement are in the comment on that function; what matters at this
     call site is that NJ Transit's casings and the LIRR's lines used to reach ONE canvas, where
     insertion order decided which survived, and the two route endpoints land in a race. The
     shared function puts every rail casing on railroadCasingPane at 394 and every rail line on
     railroadLinePane at 395, so NJT can no longer erase an LIRR line at Penn in any arrival
     order. It also gets paperColor() for free, which is the other half of the defect:
     "var(--paper)" is a silent no-op on a canvas context. */
  const ribbons = [];
  {
    // The new answer's colours under the table's own name, in this block alone, so the route
    // line's one call below (railtag.test.js MR5 N6 pins its text) resolves against the payload
    // being built, while the commit below assigns the module's table.
    const njtRouteColors = tables.colors;
    for (const route of routes) {
      const color = njtRouteColor(route.route, njtRouteColors);
      // Every kept variant draws (the backend's dedup already collapsed the
      // reverse-direction and shared-track duplicates, and what survives is the
      // branches: North Jersey Coast to Long Branch AND to Bay Head).
      // Non-interactive like every other route line, so clicks fall through to the
      // station squares and the train markers above them.
      for (const points of route.polylines || []) ribbons.push({ points, branch: color });
    }
  }
  // One group for the whole layer, so the resolver ignores the (absent) system key.
  const layers = stagedLayers((staged) => railDrawRibbons(ribbons, () => staged));
  return {
    commit() {
      swapStatic([
        (undo) => {
          const was = [njtRouteColors, njtRoutePaints, njtRouteShortNames, njtRouteNames, njtRouteIndex];
          njtRouteColors = tables.colors;
          njtRoutePaints = tables.paints;
          njtRouteShortNames = tables.shortNames;
          njtRouteNames = tables.names;
          njtRouteIndex = tables.index;
          undo.push(() => {
            [njtRouteColors, njtRoutePaints, njtRouteShortNames, njtRouteNames, njtRouteIndex] = was;
          });
        },
        (undo) => swapLayerSet(njtRouteLines, njtRouteLayers, layers, undo),
        (undo) => forgetNjtGlides("njtRoutes", undo),
      ]);
    },
  };
}

// A reload's new tables reach the trains on the next poll: each record's cached slice, made
// from the old geometry, is dropped so the next apply makes it again, and its skin with it.
function forgetNjtGlides(table, undo) {
  if (!staticReloading(table)) return;
  for (const record of njtTrainRecords.values()) {
    const was = { segId: record._segId, skin: record.skin };
    record._segId = null;
    record.skin = null;
    undo.push(() => {
      record._segId = was.segId;
      record.skin = was.skin;
    });
  }
}

// Station squares, FILLED slate under a white ring, and both halves of that are
// decisions rather than defaults.
//
// SQUARE, because NJ Transit shares platforms with the modes whose station markers
// are round: PATH's inverted dot at Hoboken and Newark Penn, and a Long Island Rail
// Road circle at New York Penn Station. Shape survives at a glance where a colour
// difference between two 8px dots does not, which is the same call path.js made
// about its diamonds and airtrain.js about its squares.
//
// FILLED, because the TRAIN markers on this layer are hollow squares: every NJT
// position is schedule-derived, so every train takes the railroad's placed variant
// (see njtIcon), and a hollow station square underneath a hollow train square would
// be two of the same shape in the same style at the same pixel. Filled also reads
// correctly on its own terms: a station is a fixed, certain thing and a scheduled
// train position is an estimate.
//
// The slate is the railroad station stroke inverted (white ring on #334155 rather
// than #334155 ring on white), which keeps NJT inside the commuter-rail family a
// rider already reads while making it its own member of it.
//
/* MR3 REPLACED IT WITH THE FAMILY'S ONE SQUARE, and the reason the paragraph above gives for
   filling it is exactly what went away. It read: "FILLED, because the TRAIN markers on this
   layer are hollow squares ... a hollow station square underneath a hollow train square would
   be two of the same shape in the same style at the same pixel." That was true while a train
   was a square. A train is a TAG now, lifted above the track, so nothing on this layer is a
   square except the station, and making NJ Transit's station its own member of the family no
   longer buys a rider anything.

   What it cost is the claim this stage exists for: "a square always means regional rail" is
   only worth saying if it is ONE square. LIRR, Metro-North and NJ Transit all draw
   railStationIcon now and a test counts all three, which a 12px filled slate beside a 10px
   paper outline could never have passed.

   NJT_STATION_COLOR WENT WITH IT. It had exactly one reader, this function, and a constant
   nothing reads is the kind of thing that gets re-adopted later by something it was never
   measured for. The paragraph above is kept because it is the record of a decision being
   reversed, which is worth more than the eight characters. */
function njtStationIcon() {
  return railStationIcon("NJT");
}

async function loadNjtStops(g = null) {
  const answer = await fetchStaticAnswer("/api/njt-stops", { g });
  const stations = staticListTaken(answer);
  if (!stations) return false; // warming, a transient error, or a failed warmup's unnamed []: retry
  return takeStaticTable("njtStops", answer, () => buildNjtStops(stations, tableG(["njt"], answer.stamps)));
}

// THE NEW SET (ruling 27): the coordinates, the markers and the registry entries built off the
// map from one payload, then one swap. `g` is the stamp of the table these ids come from, which
// every arrivals URL carries (3.7): the server answers a board of a table it no longer holds the
// rows of as stale, never as another station's departures.
function buildNjtStops(stations, g) {
  const coords = new Map();
  const entries = stageStations(() => {
    for (const station of stations) {
      buildNjtStation(station, g, coords);
    }
  });
  return {
    commit() {
      let replaced = null;
      swapStatic([
        (undo) => {
          // CLEARED AND REFILLED, never merged: a gone id keeps no coordinates (4.7).
          const was = [...njtStopCoords];
          njtStopCoords.clear();
          for (const [id, point] of coords) njtStopCoords.set(id, point);
          undo.push(() => {
            njtStopCoords.clear();
            for (const [id, point] of was) njtStopCoords.set(id, point);
          });
        },
        (undo) => {
          replaced = replaceStations("njtStops", entries, undo);
        },
        (undo) => forgetNjtGlides("njtStops", undo),
      ]);
      afterStationsReplaced(replaced);
    },
  };
}

function buildNjtStation(station, g, coords) {
  {
    coords.set(station.id, [station.lat, station.lon]);
    // Rendered on stationPane (z-index 450) like every other station marker, so the
    // squares sit above the route lines and below the train markers, which is the
    // station-below-vehicles layering the whole map keeps.
    const arrivalsUrl = stampedUrl(`/api/njt-arrivals/${encodeURIComponent(station.id)}`, g);
    const marker = labeledMarker(
      [station.lat, station.lon],
      { icon: njtStationIcon(), pane: "stationPane" },
      njtStationName(station),
    );
    // MR3: the name, on the label pane, from zoom 11, gated by the same Names toggle. One
    // helper for all three rail families so the six tooltip defaults that rule takes back off
    // are written once (shared.js says which and what each one cost).
    bindRailStationLabel(marker, station.name ?? station.id);
    bindStationPopup(marker, (m) => ({
      station,
      marker: m,
      body: null,
      url: arrivalsUrl,
      // THE ALERTS PREPEND, deferred through two phases and wired by F11. NJ
      // Transit's alerts are polled, stamped with their own system ("njt", the
      // ALERT_FEED_URLS key), and their selectors are in NJT's own id space, so the
      // join is scoped like every other one and a bare-id collision with Metro-North
      // is not available to make: indexAlerts keys on `${system}|${id}`.
      //
      // WHAT WAS ACTUALLY IN THE WAY, now that it has been measured rather than
      // reasoned about. 15c deferred this saying stationAlertsBlock unions route ids
      // out of `body.directions`, which a flat NJT board has none of. That is true of
      // the body and false of the consequence: the helper seeds its route set from
      // station.routes FIRST and only ADDS to it from the body, so calling it here
      // would have worked on day one and the deferral cost NJ Transit riders an
      // alerts block for nothing (frontend/stationalerts.test.js pins that answer).
      // What the flat shape really cost was the union's SECOND source, the routes
      // with a train inbound right now, which is what covers a station whose static
      // routes list is empty or behind. F11 taught the helper all three body shapes,
      // so this station gets the whole union rather than half of it.
      render: (s, b) =>
        stationAlertsBlock("njt", s, b) + // includes the R1 freshness marker
        njtArrivalsHtml(
          s,
          b,
          Date.now() / 1000 - (minClockOffset ?? 0),
          // R1: the badge's fill is the published colour the tag and the head already draw with.
          (routeId) => railBranchColor(njtBranch(routeId).color),
          (routeId) => njtRouteName(routeId, njtRouteNamesJoined()),
          // MR5: the paper square this station is drawn as, at the title's size.
          popupMarkHtml(markerMarkHtml(m)),
          // R3: and the lines calling here, as body-only tags, through njtBranch, which R1 re-keyed
          // by route id for exactly this. NJ Transit's tags are the widest of the five families,
          // which is what set the shared count at three. The station's own route ids, so joined
          // under its stations table's stamp (item 39), not the board's.
          (routeId) => {
            const joined = njtStationRoutesJoined();
            const branch = njtBranch(routeId, joined);
            return {
              svg: railRouteTagSvg({
                system: "NJT",
                code: branch.code,
                color: branch.color,
                textColor: branch.textColor,
              }),
              name: njtRouteName(routeId, njtRouteNamesJoined(joined)) || branch.code,
            };
          },
        ),
    }));
    registerStation({
      // Qualified by the system like every other registry key. NJT ids are bare
      // integers 1..176 and collide freely with the railroad and ferry id spaces,
      // which the contract tier has already measured happening.
      key: `NJT|${station.id}`,
      kind: "njt",
      systemLabel: "NJ Transit",
      noun: "train",
      id: station.id,
      name: station.name ?? station.id,
      nameless: station.name == null || undefined, // sameStationEntry
      lat: station.lat,
      lon: station.lon,
      // The routes-per-station index the endpoint derives from trips (H5). A route
      // in this list need not have a LINE: it is derived from trips and the line is
      // derived from shapes, so the panel's chips go through the same two fallbacks
      // the popups use rather than assuming the two tables agree.
      routes: station.routes ?? [],
      wheelchair: false, // NJ Transit's GTFS publishes no accessibility data at all
      arrivalsUrl,
      marker,
      layer: njtStations,
      // A board row's route id, resolved inside the board's withJoinStamps (stations.js), so
      // under the stamp of the envelope that supplied it.
      nameFor: (routeId) => njtRouteName(routeId, njtRouteNamesJoined()),
      // R1: and the panel's chip, the second of the two board resolvers that ruling moved. A chip
      // is the station's own route id, joined under its stations table's stamp (item 39).
      colorFor: (routeId) => railBranchColor(njtBranch(routeId, njtStationRoutesJoined()).color),
    });
  }
}

// Hollow squares in the route's own colour. HOLLOW UNCONDITIONALLY, with no
// GPS/placed branch to switch on: NJ Transit's vehicle positions feed is
// deliberately never fetched (the numbers are at the poller registry in
// pollers.py), so every position on this layer is computed from the TripUpdates
// times against 15a's stop coordinates. The railroad's hollow variant is exactly
// the "this is a schedule estimate" signal a rider has already learned on the
// LIRR and Metro-North markers, so NJT borrows it rather than inventing a second
// vocabulary for the same fact. Both provenances this feed serves, `placed` and
// `estimated`, wear that glyph on the railroad too (railroadHollow), so 6.3 adds no
// branch here: the popup and the name say which of the two a train is.
/* MR3: THE SAME TAG THE RAILROADS WEAR, from the same builder.

   WHAT THIS LAYER HAD WAS NOT A DECISION, IT WAS THE ABSENCE OF ONE. njtIcon took one
   argument and never read provenance, so both provenances this feed serves wore one glyph:
   a `placed` train dwelling at a platform and an `estimated` one interpolated between two
   stops were drawn identically, and the hollow rect was a byte-for-byte copy of
   railroad.js's with no shared helper between them, so changing one did not change the
   other. Three families drawing one grammar is this stage's claim and it is only true if
   they call one function.

   SO NJ TRANSIT GAINS THE BODY SPLIT IT NEVER HAD: `estimated` draws an outlined body with a
   FILLED chevron (the position is inferred, the heading is real) and `placed` an outlined
   body with an outlined head. Both stay outlined, which is correct and is not a
   simplification: this feed has no vehicle positions at all, so no NJ Transit train can ever
   earn the solid body, and the brief's row 1 is unreachable here by construction rather than
   by omission. */
function njtTagState(train, now = correctedNow()) {
  // `now` THREADED, not dropped (round 4). It used to reach only the age term, so with the age
  // term gone the parameter would have gone unread while the stale sweep passed a pinned clock
  // and got the live one back. njtPosition's words and the tag's body have to be one answer
  // about one instant; railroad.js's railroadPosition(train, now) has always been threaded.
  const position = njtPosition(train, now);
  // No `before`: this layer keeps no drawnFrom, because retention cannot change a body that
  // is outlined for every provenance the feed serves. And no age: the tag's opacity is
  // markerOpacity's, applied to the marker (round 4; the comment in railroad.js says why).
  return railTagState(train, null, position.kind);
}

/* KEYED BY ROUTE ID AND NOT BY A TRAIN, which is ruling R1's doing: the station board's badge and
   the panel's chip resolve a colour for a route with no train in hand, and giving them their own
   `.get()` would be finding N6 reproduced inside its own fix. One lookup, the way
   systems/railroad.js's railroadBranch has always been keyed. */
function njtBranch(routeId, joined = njtRoutesJoined()) {
  // Joined within one stamp (Release 2, Step 3): under a stamp the routes table does not hold,
  // a route reads as one the table lacks, the fallback below. `joined` is the gate of whatever
  // supplied the id: a live row's envelope by default, the stations table for a station's own
  // route ids (item 39).
  const names = joined ? njtRouteNames : NJT_NO_ROUTES;
  const shortNames = joined ? njtRouteShortNames : NJT_NO_ROUTES;
  const paints = joined ? njtRoutePaints : NJT_NO_ROUTES;
  return {
    // route_short_name where the feed publishes one, which is all twelve routes, and the route
    // id otherwise: route 17, the event-only Meadowlands line, never reaches /api/njt-routes
    // at all, so a code from its id is the normal fallback on this layer and not an error.
    code: railBranchCode("NJT", routeId, names.get(routeId) ?? null, shortNames.get(routeId) ?? null),
    ...(paints.get(routeId) ?? { color: null, textColor: null }),
  };
}

function njtIcon(train, now = correctedNow()) {
  const branch = njtBranch(train.route_id);
  return railTagIcon({
    system: "NJT",
    code: branch.code,
    color: branch.color,
    textColor: branch.textColor,
    state: njtTagState(train, now),
    bearing: railTrainBearing(train),
  });
}

/* THE RE-SKIN GATE, widened from the resolved colour to the whole mark, for the reason
   railroad.js's twin gives plus one this layer has on its own: /api/njt-trains answers on the
   first poll while /api/njt-routes is still retrying, so on THIS layer a train drawn in the
   neutral before its colour arrives is the likely case rather than the corner, and the old
   gate was right about that one thing and blind to the other five. */
function njtSkinKey(train, state, bearing) {
  const branch = njtBranch(train.route_id);
  return [
    train.route_id,
    branch.code,
    branch.color,
    branch.textColor,
    state.body,
    state.head,
    state.headingTrusted && bearing != null ? Math.round(bearing) : "dot",
  ].join("|");
}

function njtTrainPopup(record) {
  const t = record.latest;
  const position = njtPosition(t);
  return (
    njtTrainPopupHtml(
      t,
      njtRouteName(t.route_id, njtRouteNamesJoined()),
      /* MR5, finding N6 paid: THE HEAD TAKES THE SAME RESOLVER THE TAG AND THE LINE DO, not
         the same value by coincidence. MR3 left two neutrals on screen for one unknown route:
         the tag reaches railBranchColor and draws the design's #6d6e71, while this head reached
         njtRouteColor and drew phase 15c's older #4a4e69. Route 17, the event-only Meadowlands
         line, never appears on /api/njt-routes at all, so it is the live example and it wore
         both at once. MR3 named it and left it because P1k pinned this popup byte for byte and
         that pin had to hold; MR5 is the stage that owns the popup, so it converges here.
         STRUCTURALLY, through njtBranch: the head now reads the same published paint the tag
         reads and falls back through the same function, so the two cannot drift again. Two
         constants agreeing would have been a coincidence waiting to be broken. */
      railBranchColor(njtBranch(t.route_id).color),
      position,
      // MR5: the surface the popup actually prints on, so readableInk walks the head's colour
      // against it rather than against the white a Leaflet popup used to be.
      popupSurfaceColor(),
      // And the tag this train is drawn with, off its own marker: the branch code it resolved
      // to, the body its provenance earned and the head at the bearing it is drawn at.
      popupMarkHtml(markerMarkHtml(record.marker)),
    ) +
    // A2: the station this train is drawn on, reachable. A train drawn at its stop
    // covers the station square entirely, so without this the departures a rider
    // came for are unreachable at that pixel.
    //
    // GATED ON njtAtItsStation, NOT ON stop_id ALONE, which is what the first draft
    // did and what a review round caught. models.NjtTrain documents stop_id as
    // "where it is, OR the stop it is heading for", so an in-transit train carries
    // the stop it is running toward: measured, NJ_3800 was drawn 0.079 degrees
    // (about 8.7 km) from New York Penn while its popup said "Also here: New York
    // Penn Station", one line under "Next stop: New York Penn Station". That is
    // exactly what the principle comment at crossLinkHtml forbids, a link naming a
    // station the vehicle is not at. "At" is still read from the payload rather
    // than from distance.
    (njtAtItsStation(t) ? crossLinkHtml(`NJT|${t.stop_id}`) : "") +
    // C2 restyled as MR5's footer (ruling Q2): how old this train's data is when NJ Transit has
    // gone dark, with the words withheld where the position's own already stated an age that old.
    popupFreshLine(njtSystemAge(), position)
  );
}

// The words one NJ Transit train carries about its position (6.3), from its served
// provenance: `placed` at or approaching a stop, `estimated` when feeds/njt.py case 3
// interpolated it between two, dated by the feed header (section 3.3), and read against
// NJ Transit's one system. Before 6.3 every NJT popup said "scheduled position (no GPS)"
// whatever the backend served; the 60 in-transit trains of the committed capture are
// served `estimated`, and now say so.
function njtPosition(train, now = correctedNow()) {
  return vehiclePosition("njt", ["njt"], train, now);
}

// An NJ Transit train's accessible name at `now`, the one composition the apply path and
// the stale sweep both write (railroadMarkerName in railroad.js says why the sweep does).
function njtMarkerName(train, now = correctedNow()) {
  return njtTrainName(train, njtRouteName(train.route_id, njtRouteNamesJoined()), njtPosition(train, now));
}

// NJ Transit's one system. The envelope carries a single-entry `systems` block
// keyed "njt" (models.NjtFeed says so and says why a degenerate map beats a
// scalar), so this is a real per-system read and not the synthesized fallback PATH
// takes. Wrapped in functions so the key pair is written in one place and read from
// four: the popup's age line, the dimming sweep, the create path, and njtPointFor,
// which is also what animateTrains glides through.
function njtSystemAge() {
  return systemAgeOf("njt", "njt");
}

function njtSystemStaleAt() {
  return systemStaleAtOf("njt", "njt");
}

// Re-dim every NJT marker from its own system's age (C2). ITS OWN REGISTRATION,
// which is the point: a dark NJ Transit dims NJ Transit and leaves the railroads,
// PATH, the ferries and the subway at full opacity. This is not hypothetical
// housekeeping. NJ Transit caps getToken at ten mints per account per Eastern day
// (learned 2026-09-02) and production shares that budget with every developer
// running the generator or the monitor, so an NJT that has gone dark while every
// other feed keeps decoding is a recurring production state rather than an
// outage scenario.
//
// 6.3: and from each train's own observation, whichever is older (vehicleMarkerAge).
staleTreatments.push(() => {
  const age = njtSystemAge();
  const now = correctedNow();
  for (const record of njtTrainRecords.values()) {
    dimMarker(record.marker, vehicleMarkerAge("njt", age, record.latest, now));
    setMarkerName(record.marker, njtMarkerName(record.latest, now));
  }
});

// train.id -> { marker, color, latest, glide, fState, _segId }.
//
// `color` is the resolved route colour the icon was last drawn with (the re-skin
// gate); `glide` is the reconciled train object njtGlideTrain returns, or null for a
// train that must not be interpolated at all. There is deliberately NO routeId
// field: the first draft carried one and nothing read it, because the re-skin gates
// on the colour and the re-projection gates on _segId, which embeds the route id
// itself.
//
// KEYED BY `id`, NOT trip_id, and njtKey is where that decision is written down:
// NJ Transit emits ADDED trips with an EMPTY trip_id, so a trip_id key would
// collapse every added train in the system onto one marker.
const njtTrainRecords = new Map();

// Where one record's marker belongs at `now`. Reads the record rather than a train
// so the poll path, the creation path and animateTrains cannot drift about which
// object they interpolate, which is the drift that produced the f-squared defect in
// the first place. A record with no glide sits at the position the server served.
// The freeze is the earlier of NJ Transit's deadline and this train's own observation's
// (glideDeadline, 6.3), read off the served row: the reconciled glide copy moves only its
// coordinates, so its clock is the row's.
function njtPointFor(record, now) {
  return record.glide
    ? trainLatLng(record.glide, glideClock(now, glideDeadline(njtSystemStaleAt(), record.latest)), record.fState)
    : [record.latest.latitude, record.latest.longitude];
}

function applyNjt(data) {
  // Skew-corrected now, the same basis as every other apply path. A train inside
  // its dwell window carries null anchors and sits placed at its station
  // (trainLatLng's own fallback); one between stops interpolates prev -> next.
  const now = Date.now() / 1000 - (minClockOffset ?? 0);
  const seen = new Set();
  for (const train of data) {
    const key = njtKey(train);
    seen.add(key);
    const record = njtTrainRecords.get(key);
    // Same slice caching as the railroad and subway paths: recompute the projection
    // only when the (route, anchor, next stop) segment changes. A mid-trip route
    // relabel changes segId and re-projects onto the new route's geometry.
    const segId = `${train.route_id}|${train.prev_time}|${train.stop_id}`;
    // THE GLIDE RUNS ON A RECONCILED COPY, never on the payload itself: this feed
    // serves the train's current position where the glide helpers expect its next
    // station. njtGlideTrain says what that costs when it is skipped; null means
    // this train is drawn where the server put it and does not interpolate.
    // JOINED WITHIN ONE STAMP (Release 2, Step 3; ruling 24), EACH JOIN ON THE TABLES IT READS.
    // The glide's target is a stop, so the glide needs the stops table's stamp to equal the
    // rows'; otherwise the train is drawn where the server placed it, as a glide miss is, until
    // the reload lands. The slice along the track reads the stops and the routes, so it needs
    // both; without it the train glides in a straight line from stop to stop, as it does on
    // main wherever the routes table is not loaded. Gating the whole glide on both (as first
    // built) left every train unglided for the life of a publication with no shapes.txt, whose
    // routes table never loaded (the review round's F2; since ruling 87 its empty answer is taken,
    // and the slice finds no line in it).
    const glide = staticJoin(["njtStops"], "njt") ? njtGlideTrain(train, njtStopCoords) : null;
    if (glide) {
      glide._route = !staticJoin(["njtStops", "njtRoutes"], "njt")
        ? null
        : record && record._segId === segId && record.glide && record.glide._route
          ? record.glide._route
          : computeRouteSlice(glide, njtRouteIndex.get(train.route_id), NJT_SLICE_OPTS);
    }
    if (record) {
      record._segId = segId;
      record.glide = glide;
      record.latest = train;
      // THE LABEL TRACKS THE DATA and is not gated on route_id changing, for the
      // reason path.js states at length: a name gated that way strands the fallback
      // wording ("NJ Transit route 7") permanently once the real route table lands,
      // because route_id never changed. It also carries the delay, which moves poll
      // to poll while nothing else about the train does.
      setMarkerName(record.marker, njtMarkerName(train, now));
      // Frozen glide clock while the feed is stale, so a retained train stops
      // advancing along its route instead of dead-reckoning on a dead feed (C2), and
      // since 6.3 while its own observation is past OBS_FRESH_S (njtPointFor).
      record.marker.setLatLng(njtPointFor(record, now));
      dimMarker(record.marker, vehicleMarkerAge("njt", njtSystemAge(), train, now));
      /* RE-SKINNED ON THE WHOLE MARK, NOT ON THE ROUTE ID, and the reason this layer already
         diverged from path.js and railroad.js is the reason the wider gate matters most here.
         Both of those gated the re-icon on route_id changing, and the step-1 inventory
         recorded what it costs: a marker created before the static route table lands keeps
         the fallback colour PERMANENTLY, because route_id never changes afterwards. On this
         layer that is the LIKELIER case rather than the corner, since /api/njt-trains answers
         on the first poll while /api/njt-routes is still retrying its way through a cold
         start, so every NJT train on screen would be neutral grey until it left the feed.

         MR3 WIDENED IT because the colour is now one of six things the mark says: the branch
         code and its ink arrive on the same late fetch as the colour, and the body, the head
         and the heading move with the data every poll. Gating on colour alone would have
         left a train that crossed from `placed` to `estimated` wearing the wrong head, which
         is the distinction this stage exists to draw. njtSkinKey is the one string. */
      const bearing = railTrainBearing(train);
      const skin = njtSkinKey(train, njtTagState(train, now), bearing);
      if (record.skin !== skin) {
        record.marker.setIcon(njtIcon(train, now));
        record.skin = skin;
      }
      if (record.marker.isPopupOpen()) updatePopupKeepingFocus(record.marker);
    } else {
      const newRecord = {
        // The whole mark the icon was drawn with, so the re-skin above compares like with
        // like rather than re-iconing every poll. Seeded from the same two calls the gate
        // uses, so a train's first poll and its second cannot disagree about what it wears.
        skin: njtSkinKey(train, njtTagState(train, now), railTrainBearing(train)),
        latest: train,
        glide,
        fState: {},
        _segId: segId,
      };
      const age = vehicleMarkerAge("njt", njtSystemAge(), train, now);
      newRecord.marker = labeledMarker(
        njtPointFor(newRecord, now),
        // Dimmed at creation, like every other system: retained data, and since 6.3 an
        // old observation, must never render live, not even for one frame (the C2b spec).
        { icon: njtIcon(train, now), opacity: markerOpacity(age) },
        njtMarkerName(train, now),
      )
        .bindPopup(() => njtTrainPopup(newRecord), POPUP_OPTIONS)
        .addTo(njtTrains);
      njtTrainRecords.set(key, newRecord);
    }
  }
  // Trains the backend stopped serving (terminal arrivals, and the end of an ADDED
  // trip's life) leave the map.
  for (const [key, record] of njtTrainRecords) {
    if (!seen.has(key)) {
      njtTrains.removeLayer(record.marker);
      njtTrainRecords.delete(key);
    }
  }
}
