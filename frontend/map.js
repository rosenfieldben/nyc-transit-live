// Entry point for the ordered-script frontend, loaded LAST (after helpers.js,
// systems/shared.js and every systems/<mode>.js), so every marker/layer/apply
// function it wires below is already defined in the shared global scope. Holds
// the poll cadence constants, the feed poll loop, and the startup kickoff (static
// loaders, first poll, intervals, and the animation frame).

const POLL_INTERVAL_MS = 15000;
// Service alerts change far slower than positions, so they poll on their own loop
// at the backend cadence (60s). Alerts are decorative: a failed fetch keeps the
// last-known set silently and never blocks or delays the arrivals popups.
const ALERT_POLL_INTERVAL_MS = 60000;
// Static loaders (route lines, station dots, AirTrain) retry with doubling backoff
// until they populate, so a visitor who lands during a backend cold start gets a
// map that fills in by itself once the static GTFS warms (see the retryUntil calls
// at the bottom). 1s catches a fast warmup quickly; 30s is the idle hum ceiling.
const STATIC_RETRY_BASE_MS = 1000;
const STATIC_RETRY_CAP_MS = 30000;


/* ---------------- Polling ---------------- */

// emptyRunStart: fetched_at of the first empty poll in the current empty run
// (null when the last poll carried data); drives emptyFeedDecision's time bound.
// path's dataKey: its envelope carries `trains` where the MTA feeds carry `data`
// (the backend keeps the shared warming contract under a different key).
// servedAt: the response's build time (R1), fed to noteClockOffset for a clean
// skew baseline and to staleness() for the server cache-age term. Distinct from
// fetchedAt (the backend's last poll) precisely so a stuck poller shows up.
// inFlight (R2): true while this source's own refresh is running, so refreshAll
// skips a source already in flight instead of stacking a second fetch. It replaces
// the old whole-cycle `refreshing` lock: each source is now gated independently, so
// one slow source (bounded by AbortSignal.timeout) cannot freeze the others.
// systems (C2): the per-system freshness blocks ingested from the payload, or a
// synthesized single system for the single-feed sources (see ingestSystems). This is
// the ONE place a payload's block is read, so every surface that judges freshness
// (status line, marker dimming, popup age lines, glide freeze) reads the same map.
// systemNoun is the word that makes a system name read naturally in the status line:
// the subway's systems are feed GROUPS ("ACE group as of 4m ago"), while a railroad
// system is just itself ("MNR as of 6m ago"), so only the subway sets it.
// onSystems is an optional per-source hook run when a block lands, used by the subway
// to invert the payload's route coverage into its route -> group lookup once per poll
// rather than once per marker.
const sources = {
  buses: { url: "/api/buses", apply: applyBuses, label: "buses", count: 0, error: null, fetchedAt: null, feedTimestamp: null, servedAt: null, systems: null, emptyRunStart: null, inFlight: false },
  subways: { url: "/api/subways", apply: applyTrains, label: "trains", systemNoun: "group", onSystems: noteSubwaySystems, count: 0, error: null, fetchedAt: null, feedTimestamp: null, servedAt: null, systems: null, emptyRunStart: null, inFlight: false },
  railroads: { url: "/api/railroads", apply: applyRailroads, label: "railroad", count: 0, error: null, fetchedAt: null, feedTimestamp: null, servedAt: null, systems: null, emptyRunStart: null, inFlight: false },
  path: { url: "/api/path", apply: applyPath, label: "PATH", dataKey: "trains", count: 0, error: null, fetchedAt: null, feedTimestamp: null, servedAt: null, systems: null, emptyRunStart: null, inFlight: false },
  // Ferry boats carry the `boats` envelope key, and clearOnEmpty flips the empty
  // handling: a successful empty poll REPLACES the boats immediately (see the
  // refreshSource branch) rather than riding out the transient-blip grace the
  // other feeds use, preserving 14b's empty-replaces / failure-retains split.
  ferry: { url: "/api/ferry", apply: applyFerryBoats, label: "ferries", dataKey: "boats", clearOnEmpty: true, count: 0, error: null, fetchedAt: null, feedTimestamp: null, servedAt: null, systems: null, emptyRunStart: null, inFlight: false },
  // NJ Transit carries the `trains` envelope key (models.NjtFeed) and a real
  // single-entry `systems` block keyed "njt", so it flows through ingestSystems as a
  // per-system source rather than a synthesized one.
  //
  // clearOnEmpty, THE FERRY'S ARM, and the first draft of this row got it backwards
  // with a comment that argued the opposite. pollers._refresh_njt says it in as many
  // words: "an EMPTY successful poll REPLACES the trains ... retaining the evening's
  // trains through the night would be a map full of ghosts. Only a FAILED poll keeps
  // the last-known trains." So there is no transient blip to ride out here, exactly
  // as with the ferry: an upstream problem is a FAILED poll, and an empty 200 means
  // the feed really decoded zero trains, which at 03:00 is the right answer (the
  // overnight probe caught a 13-byte valid-but-empty feed). Taking the shared grace
  // instead left four trains gliding at full opacity for 90 seconds after the
  // backend had already replaced them, and then put "NJ Transit: feed empty" in the
  // error class for the rest of the lull.
  //
  // quiet: THE ONE DEPLOYMENT-SHAPED 503 THAT IS NOT AN ERROR. A deployment with no
  // NJT credentials is a first-class supported state (main.py publishes
  // "not-configured" as its own status, and 15a's F1 decided explicitly that such a
  // deployment must not be painted red), and its /api/njt-trains answers 503 with
  // that reason forever. Without this the status line carried an operator-facing
  // configuration sentence, in the error class, permanently, on the surface a RIDER
  // reads. Matching on the served detail rather than on the status, because a 503 is
  // also what a warming cache answers and that one IS worth surfacing.
  njt: { url: "/api/njt-trains", apply: applyNjt, label: "NJ Transit", dataKey: "trains", clearOnEmpty: true, quiet: isNotConfigured, count: 0, error: null, fetchedAt: null, feedTimestamp: null, servedAt: null, systems: null, emptyRunStart: null, inFlight: false },
};

// Which key in `sources` a descriptor is, for the "<sourceKey>|<system>" freshness
// index. Derived once rather than duplicated as a field on every row.
const sourceKeys = new Map(Object.entries(sources).map(([key, source]) => [source, key]));

// ONE SOURCE'S ROWS AND THEIR STAMP, IN ONE BLOCK (Release 2, Step 3; item 33): a vehicle row is
// joined to a table only under the stamp of the envelope that supplied it, so that stamp moves
// here, with the rows, and nowhere else. A failed poll, and an empty one that keeps the last
// rows, apply nothing and leave the stamp the kept rows came with.
function applyRows(source, rows, body) {
  const key = sourceKeys.get(source);
  const kept = rowsStampsOf(key);
  noteRowsStamps(key, body.static_generations);
  try {
    source.apply(rows);
  } catch (err) {
    // ITEM 33 (the sweep): thrown part way, the rows on screen are of two envelopes, and none of
    // them is joined until an apply succeeds (helpers.js, noteRowsOfTwoEnvelopes).
    noteRowsOfTwoEnvelopes(key, kept);
    throw err;
  }
}

async function refreshSource(source) {
  source.inFlight = true;
  try {
    // AbortSignal.timeout bounds the WHOLE fetch (the browser fetch has no built-in
    // whole-request timeout, so a trickling upstream would otherwise hang forever).
    // A timeout aborts the request and rejects into the catch below like any other
    // failed poll: last-known markers stay, the R1 staleness surfaces do the rest.
    const res = await fetch(source.url, { signal: AbortSignal.timeout(FETCH_DEADLINE_MS) });
    // ONE READ OF THE BODY, whatever the status. A body that is not JSON reads as null rather than
    // throwing its SyntaxError, whose message quotes the body's first bytes (a proxy's or a portal's
    // page) onto the status line; a timeout or a dropped connection mid-body still throws, and the
    // catch below words it as it always has.
    const body = await res.json().catch((err) => {
      if (err && err.name === "SyntaxError") return null;
      throw err;
    });
    if (!res.ok || body == null) {
      // THE RIDER'S WORDS AND WHAT `quiet` MAY READ, APART (H6's residue, failedResponse): the
      // error's message is what the status line prints, never a 502's detail nor an unreadable
      // body, and `detail` is the served detail only where those words ARE it, for source.quiet
      // alone, which matches NJ Transit's not-configured 503 on its words.
      const failed = failedResponse(res.status, body);
      const failure = new Error(failed.words);
      failure.detail = failed.detail;
      throw failure;
    }
    // fetchedAt, feedTimestamp (the server-side staleness signal), servedAt (this
    // response's build time, R1) and the per-system freshness blocks (C2), or one
    // synthesized system for a single-feed source, so everything downstream reads one
    // shape. Through ingestEnvelope, THE SAME DOOR the arrivals boards enter by (6.2),
    // so a board and the map cannot read one envelope's clocks two ways. Ingested BEFORE
    // apply() below, because the apply paths dim and freeze from these ages and a
    // marker created this poll has to be dim on its first frame.
    Object.assign(source, ingestEnvelope(body, sourceKeys.get(source)));
    // THE ROWS' STAMPS START THE RELOAD (Release 2, Step 3; ruling 25): a table behind them
    // starts its refetch. The rows are joined under their stamps where they are applied below
    // (applyRows, item 33), and not before: an empty poll that keeps the last rows keeps theirs.
    noteLiveStamps(body.static_generations);
    if (source.onSystems) source.onSystems(source.systems);
    // Rebuild the age index NOW, before apply() runs: the apply paths read it to dim
    // and to freeze the glide, and a marker created from retained data has to be dim
    // on the very first frame it exists. The sweep over EXISTING markers is left to
    // the caller's tail / the animation tick, which is where a change in the stale
    // set is detected.
    refreshSystemFreshness();
    // Calibrate the skew baseline off served_at, NOT fetched_at: served_at is the
    // instant the response left the server, so (clientNow - served_at) is skew plus
    // latency only. Using fetched_at folded in the server cache age, which cancelled
    // the staleness signal and shifted every countdown (the audit finding).
    noteClockOffset(source.servedAt);
    const data = body[source.dataKey ?? "data"] ?? [];
    if (data.length === 0 && source.clearOnEmpty) {
      // Ferry: the backend serves an empty 200 ONLY when it successfully decoded
      // zero boats (overnight, the boats went home); a transient upstream problem
      // is a FAILED poll instead, which the catch below keeps last-known. So there
      // is no blip to ride out and no ghost-boats risk: apply the empty set
      // immediately (applyFerryBoats' sweep clears the markers). This is the one
      // deliberate divergence from the other feeds' transient grace, mirroring the
      // server-side empty-replaces / failure-retains split 14b implements. An empty
      // ferry poll is a NORMAL nightly state, so it records no error.
      applyRows(source, [], body);
      source.count = 0;
      source.error = null;
      source.emptyRunStart = null;
      return;
    }
    if (data.length === 0) {
      // Empty successful poll. Keep last-known markers only while the empty run is
      // TRANSIENT (a blip); once it has lasted FEED_STALE_AFTER_S by server
      // fetched_at, apply the empty set so the unseen-marker sweeps clear the layer
      // rather than leaving ghost markers frozen at stale positions forever.
      const decision = emptyFeedDecision(source.emptyRunStart, source.fetchedAt);
      source.emptyRunStart = decision.emptyRunStart;
      source.error = decision.error;
      if (decision.applyEmpty) {
        applyRows(source, [], body); // seen-set sweep removes every marker
        source.count = 0;
      }
      return;
    }
    applyRows(source, data, body);
    source.count = data.length;
    source.error = null;
    source.emptyRunStart = null; // a non-empty poll ends the empty run
  } catch (err) {
    // Keep last known markers on screen; just surface the problem. A failed poll
    // neither starts nor advances the empty run (emptyRunStart is left as is). An
    // AbortSignal.timeout rejection (we cut off a wedged fetch at FETCH_DEADLINE_MS)
    // arrives here like any other failure; map its engine-specific DOMException
    // wording ("signal timed out" in Chromium) to a stable, plain "timed out" so the
    // status line reads the same across browsers. No new error state: a timed-out
    // fetch is just a failed poll.
    const message = err.name === "TimeoutError" ? "timed out" : err.message;
    // A source may declare one failure that is a DEPLOYMENT FACT rather than a
    // fault (see the njt row). It still counts zero and still draws nothing; what
    // it does not do is turn the rider's status line red and quote a sentence
    // written for an operator.
    // `quiet` reads the served detail failedResponse vouches for and nothing else: never a 502's,
    // which an upstream chose, and none at all for a timeout or a refused connection.
    source.error = source.quiet && source.quiet(err.detail) ? null : message;
  } finally {
    // Cleared here (not per-return) because the success path and both empty
    // branches return early out of the try: finally is the one place that always
    // runs, so the source is reliably freed for the next tick's shouldRefresh check.
    source.inFlight = false;
  }
}

async function refreshAll() {
  // No global lock (R2): the old `refreshing` flag gated the whole cycle, so a
  // single wedged fetch that never resolved kept it true forever and every later
  // tick early-returned, freezing the map. Now each source is gated on its own
  // inFlight flag (shouldRefresh): fire a refresh for every source NOT already in
  // flight, and leave the ones still running to be picked up on a later tick once
  // they settle or hit their AbortSignal.timeout. We await only the sources fired
  // THIS tick so the status tail below observes their settled state; this await
  // gates just this invocation's tail, never the next tick (a separate call gated
  // per-source), so an overlapping slow tick can no longer starve the loop.
  const fired = Object.values(sources).filter(shouldRefresh);
  // If EVERY source is still in flight (fired is empty, e.g. a backend-wide slowdown
  // has all five fetches trickling toward their deadline at once), there is no new
  // poll result this tick, so skip the whole tail: repainting would either paint a
  // false-green "updated <now>" over a hung map (no error is recorded until the
  // in-flight fetches actually abort) or fire a duplicate popup refresh. The in-flight
  // fetches hit their AbortSignal.timeout, record their errors, and a later tick whose
  // fired set is non-empty (once they free up) repaints the honest state.
  if (!fired.length) return;
  // 6.3: THIS RENDER'S ANNOUNCEMENTS ARE HELD from here to its end and spoken as one write
  // (memo D11; why every caller's write is held, and the measured cost, are at announcePage
  // in systems/shared.js). A vehicle an apply removes under the rider's focus, a status
  // change the animation tick notices while responses are still landing, and the status
  // transition below all reach the region in this poll's one write, in that order.
  holdPageAnnouncements();
  try {
    await Promise.all(fired.map((source) => refreshSource(source)));
    // Re-dim every marker from the ages this tick's responses produced (C2). Runs
    // unconditionally rather than only when the stale set changed, because a poll can
    // also have ADDED markers to an already-stale system through a path that did not
    // create them (a route relabel moving a train between groups).
    refreshSystemFreshness();
    applyStaleTreatment();
    // A2: the page's live region, from the same index the dimming just used. Judged on
    // degraded-set membership in helpers.js, so a poll that only makes an already-stale
    // system older says nothing, and neither does anything the position ladder counts:
    // a suppressed count moving from 23 to 24 changes the status line and no membership.
    announceStatusTransition(systemFreshnessIndex);
  } finally {
    // In a `finally`, so a throw above cannot leave the region held for every poll after.
    releasePageAnnouncements();
  }
  const problems = Object.values(sources)
    .filter((s) => s.error)
    .map((s) => `${s.label}: ${s.error}`)
    // Wrap in an arrow so staleness gets its default now = Date.now()/1000: a bare
    // .map(staleness) would pass the array INDEX as the `now` argument (the
    // .map(parseInt) footgun), leaving the client-elapsed term and the served_at-
    // absent fallback branch reading a nonsense clock.
    .concat(Object.values(sources).map((s) => staleness(s)).filter(Boolean));
  /* MR1: THE STATUS LINE IS NOW THE FEED STRIP, in three places instead of one.
     Its counts are the per-feed counts on the strip's eight buttons, its clock is the
     header's own, and its PROBLEMS are the strip's trailing note, which is still #status
     and still carries the error class. So this hands setStatus the note rather than the
     composed line.

     statusNoteText IS THE SAME JOIN statusLineText USES, extracted rather than rewritten
     here, so the note and the composition cannot word the same trouble two ways; the node
     test asserts the composed line's tail IS this string. What matters more is what this
     does NOT do: `problems` arrives already composed by staleness() (plus any hard upstream
     error above), and it is rendered verbatim. Re-deriving it from the freshness index is
     mutation M4, and the two clauses that would go missing first are the withheld count and
     Metro-North's undated clause, because both RIDE a raised line rather than raising one.

     A3's rules survive the move: nothing is truncated (statusNoteText joins whole clauses
     and the note wraps rather than clipping), and the compact arm is gone because the one
     thing it shed was the clock's seconds and the clock is no longer in this element. */
  setStatus(statusNoteText(problems), problems.length > 0);
  // The counts and the freshness dots, from the same registries and the same index this
  // poll just refreshed.
  refreshFeedStrip();

  // Refresh whichever station popup is open (subway or railroad) so the train
  // list (not just the countdowns) stays current on the same ~15s cadence as the
  // markers. openStationArrivals reads the open descriptor, so it is kind-agnostic.
  if (openStation) openStationArrivals({ refresh: true });
  // The station panel refreshes on the SAME cadence, so the popup and the panel
  // never show arrivals of different ages for the same station (A1).
  refreshPanelArrivals();

  // Re-render the alert banner so its "may be out of date" marker (R1) appears or
  // clears as the alerts feed crosses ALERTS_STALE_AFTER_S even while its own 60s
  // poll is failing (loadAlerts re-renders only on success). A no-op until the
  // stale flag flips, via the banner's dedup key.
  tickAlertBanner();
}

// Static loaders retry until they populate, so a visitor who lands during a
// backend cold start (warming 503s, or a failed warmup serving [] no-cache) gets
// a map that fills in on its own once the backend heals. Each boot retry stops at the
// first answer its table takes, and from then on a loader runs again only when a live
// answer names a publication its table does not hold (Release 2, Step 3: systems/
// shared.js's noteLiveStamps), at the stamped URL that answer named, and only that
// loader, or while the answer its table took carried nothing (Step 4c: shared.js's
// askWhileEmpty). Live-data polling (refreshAll, loadAlerts) is untouched: it already
// self-heals on its own intervals.
const staticRetryOpts = { baseMs: STATIC_RETRY_BASE_MS, capMs: STATIC_RETRY_CAP_MS };
retryUntil(loadRouteLines, staticRetryOpts);
retryUntil(loadRailroadRoutes, staticRetryOpts);
retryUntil(loadStations, staticRetryOpts);
retryUntil(loadRailroadStations, staticRetryOpts);
retryUntil(loadAirtrain, staticRetryOpts);
retryUntil(loadPathRoutes, staticRetryOpts);
retryUntil(loadPathStops, staticRetryOpts);
retryUntil(loadFerryRoutes, staticRetryOpts);
retryUntil(loadFerryStops, staticRetryOpts);
retryUntil(loadNjtRoutes, staticRetryOpts);
retryUntil(loadNjtStops, staticRetryOpts);

/* A4: THE ESCAPE LADDER, and it is the page's ONLY Escape handler.

   WHAT REPLACED WHAT. Before this, Escape was a focus-location switch rather than a
   ladder, and the two behaviours lived in different files: stations.js bound a handler on
   the panel (focus inside the panel closed the PANEL and left an open popup alone), while
   Leaflet's own Map.Keyboard handler closed the POPUP but only while document.activeElement
   was the #map container itself, so focus in a popup, on the toggle or on the banner did
   nothing at all. Measured across 22 presses at 375 and 1280, identical at both widths.
   Which surface closed depended on where the rider happened to be standing, which is not
   a rule anyone can learn.

   THE RULE: THE RIDER'S OWN SURFACE FIRST, then the topmost transient.

     focus inside a transient  ->  that transient closes
     focus anywhere else       ->  open popup first, then the panel

   The banner is on neither branch: it is ambient status rather than a dialog, and its
   dismiss button stays the deliberate act, per the phase decision.

   WHY NOT LITERAL POPUP-FIRST FROM EVERYWHERE, which is what the phase decision said
   before this was measured. Selecting a station in the PANEL opens that station's popup on
   the map: A1's syncMapToStation does it on purpose, so a sighted keyboard rider sees one
   application rather than two. That means a rider using the panel always has a popup open,
   and a literal popup-first rung would close that popup while they are looking at the
   list. Measured: it broke A1a, A1b, A1m and A1q, all of which assert that one Escape
   closes the panel and returns focus to the toggle. At 375 it is worse than a test
   failure, because the popup is behind the opaque overlay, so the rider's first Escape
   closes something they cannot see and appears to do nothing at all.

   So the rung is judged relative to the rider. It is still one rule in one place, it is
   still learnable ("Escape closes what you are in"), and it leaves the A1 contract exactly
   as A1 shipped it rather than silently editing it from another deliverable.

   CAPTURE PHASE, for a smaller reason than the first draft of this comment claimed.
   Leaflet has its own Escape-closes-popup handler that acts only while the map container
   holds focus, so the worry was a race: if Leaflet ran first it would close the popup, and
   a bubble-phase ladder would then find no popup and take the next rung, closing the panel
   too. One Escape, two surfaces.

   MEASURED, THAT DOES NOT HAPPEN. With the ladder moved to the bubble phase, a popup open
   and focus on #map, the event propagates untouched through the container and on to the
   document (instrumented: doc-capture, container-bubble and a late doc-bubble listener all
   fire), the ladder closes the popup itself, and the panel stays open. Leaflet's handler
   did not act at all in that state. So capture is not what prevents a double close, and
   saying otherwise would leave a future reader defending an invariant nothing depends on.

   What capture actually buys is that the ladder's decision is not CONTINGENT on another
   handler's behaviour: it decides first, always, and stops the event once it has acted.
   That is worth keeping as a deliberate property rather than relying on Leaflet continuing
   to decline. frontend/keyboard.test.js pins the flag, because it is a one-word edit.

   AND WHEN THERE IS NOTHING TRANSIENT OPEN, this handler does nothing at all: no
   preventDefault, no stopPropagation. The event proceeds exactly as it did before this
   phase, reaching Leaflet's handler, which finds no popup and returns without touching
   the event. That is what keeps the native path intact rather than swallowed. */
/* ROUND 3 TOOK map._popup AWAY FROM THIS FILE TOO. The rung used to read Leaflet's own
   most-recent-popup field, which is the exact question round 2 removed from the close button
   in systems/shared.js: it answers RECENCY when the ladder is asking IDENTITY. With two
   popups open and the rider standing in the first, Escape closed the other one. Fixing that
   per-file would have left the class alive, so the read is gone from the app entirely and
   both callers use the register systems/shared.js keeps. */
function openPopupOnMap() {
  // The topmost open popup, which is the one a rider standing outside every surface means.
  const open = openPopupsOnMap();
  return open.length ? open[open.length - 1] : null;
}

// Which surface, if any, the rider is standing in. Asked of the DOM rather than remembered,
// so there is no third copy of either surface's state to drift out of date.
function transientHoldingFocus() {
  const active = document.activeElement;
  if (!active) return null;
  if (popupContaining(active)) return "popup";
  const panel = document.getElementById("stations-panel");
  if (panel && !panel.hidden && panel.contains(active)) return "panel";
  return null;
}

function closeStationsPanelIfOpen() {
  if (typeof stationsPanelOpen !== "function" || !stationsPanelOpen()) return false;
  closeStationsPanel(); // owns the A1 focus return and the A4 inertness release
  return true;
}

/* MR2: THE LAST RUNG, and it is deliberately last. Route focus is not a transient the
   rider is standing in; it is a map-wide state, so it cannot be "the surface you are in"
   and it must not pre-empt one. Escape closes what you are in, and when there is nothing to
   close it clears the focused route. That also keeps this file the page's ONLY keydown
   handler, which frontend/keyboard.test.js enforces and which a second listener bound
   elsewhere could not have worked around anyway: this one captures and stops the event. */
function clearRouteFocusIfAny() {
  return typeof clearRouteFocus === "function" ? clearRouteFocus() : false;
}

function closeOpenPopup() {
  // THE POPUP THE RIDER IS IN, when they are in one: closing "the topmost" would be the
  // recency answer again, one level up from the field this file stopped reading.
  const popup = popupContaining(document.activeElement) || openPopupOnMap();
  if (!popup) return false;
  // Through the shared helper rather than map.closePopup, so the rung that closes the popup
  // the rider is standing in also puts them somewhere. See closePopupReturningFocus.
  return closePopupReturningFocus(popup);
}

document.addEventListener(
  "keydown",
  (event) => {
    if (event.key !== "Escape") return;
    const inside = transientHoldingFocus();
    const closed =
      inside === "panel"
        ? closeStationsPanelIfOpen()
        : inside === "popup"
          ? closeOpenPopup()
          : closeOpenPopup() || closeStationsPanelIfOpen() || clearRouteFocusIfAny();
    if (!closed) return; // nothing transient: leave the event entirely alone
    event.preventDefault();
    event.stopPropagation();
  },
  true,
);


loadAlerts();
refreshAll();
setInterval(refreshAll, POLL_INTERVAL_MS);
setInterval(loadAlerts, ALERT_POLL_INTERVAL_MS);
requestAnimationFrame(animateTrains); // glide trains between polls
