// The accessible station surface (A1): a searchable list of every station the app
// knows, and one station's live arrivals rendered as TEXT with real semantics.
//
// WHY THIS EXISTS AT ALL. The map is a canvas. A canvas has no accessible
// structure to annotate, so the fix is not ARIA on the map, it is an equivalent
// non-map surface that carries the same information in elements a screen reader
// and a keyboard already understand. Everything a rider can learn by clicking a
// station dot is reachable here without a pointer and without sight.
//
// WHAT IS DELIBERATELY NATIVE. Result rows are real <button> elements inside a
// <ul>. No role="listbox", no aria-activedescendant, no roving tabindex. Those
// patterns require reimplementing focus, selection, and typeahead correctly in
// every screen reader, and getting any of it slightly wrong is worse than the
// plain elements that already work everywhere.
//
// THIS FILE OWNS THE DOM. Its pure logic (search, arrivals shaping, the spoken
// sentence, the announcement guard) lives in helpers.js and is node-tested there.
// It runs after systems/*.js so the station registry exists to read, and before
// map.js, which wires the toggle and the refresh tick.
//
// Nothing here knows what a terminal is: the future terminal boards are meant to
// be a preset view of this same surface, so a special case for them here would be
// the wrong shape twice.

const stationsPanel = document.getElementById("stations-panel");
const stationsToggle = document.getElementById("stations-toggle");
const stationsSearch = document.getElementById("stations-search");
const stationsResults = document.getElementById("stations-results");
const stationsStatus = document.getElementById("stations-status");
const stationsDetail = document.getElementById("stations-detail");
const stationsAnnounce = document.getElementById("stations-announce");

// The station whose detail is showing, plus the machinery that keeps it live.
// This mirrors the popup lifecycle in systems/shared.js on purpose: one sequence
// counter invalidating superseded fetches, one interval repainting the countdowns,
// and a background refresh that keeps the last-known rows rather than blanking
// them. Two surfaces reading the same endpoints must not disagree about what a
// failed poll means.
let panelStation = null;
let panelBody = null;
let panelSeq = 0;
let panelTimer = null;
// The last SHAPED payload announced. The announcement guard compares payloads, never
// rendered text, and it advances only when the live region was actually written, but for
// one thing: a board spoken with its names out takes beside it the first board since whose
// names are in (`named`, helpers.js boardSpoken), which is what later rows are told apart
// from. See announcementWorthy in helpers.js and speakPanel below.
let panelAnnounced = null;
// The first-load failure for the SELECTED station, retained rather than left to the
// rendered DOM. Round 2 of the review caught why it has to be state: reopening the
// panel re-renders from scratch, and with the error living only in the DOM the
// re-render replaced a truthful "Arrivals cache is warming up" with a "Loading
// arrivals..." that never resolved while the backend stayed down. Cleared on a new
// selection and on any successful load; a failed BACKGROUND refresh deliberately
// leaves it alone, because that path keeps the last-known rows instead.
let panelError = null;
// The alert identities last ANNOUNCED for the selected station (helpers.js
// alertIdentities), or null before the first observation: those shown, and while the board is
// behind a swap those its rows had brought as well (item 106's fourth point). F11's live-region rule is a
// CHANGE guard rather than the tick guard the arrivals announcement uses, and this is
// what it compares; see stationAlertSpeech for why the two guards differ. Reset on
// a new selection, so selecting a station that already has alerts renders them without
// an interruption.
let panelAlertsAnnounced = null;
// What they were compared under (item 106; helpers.js stationAlertNews): AlertFeed's stamp, the
// identities it carried for the system, those of the announced that the board's rows brought, and
// whether the panel's board was of another stamp. Means nothing while panelAlertsAnnounced is null.
let panelAlertsUnder = null;
// The board a swap has asked for and not yet had (item 106's eighth point), or null: an object of
// that one fetch's own, set as the fetch starts and cleared as it settles, however it does. While it
// is there no render compares the station's alerts; see stationAlertSpeech.
let panelSwapBoard = null;

/* ---------------- open, close, and where focus goes ---------------- */

function stationsPanelOpen() {
  return stationsPanel != null && !stationsPanel.hidden;
}

/* A4: WHILE THE OVERLAY IS UP, THE PAGE BEHIND IT IS INERT.

   THE WART THIS CLOSES. Under 700px the panel covers the viewport, and A3 measured what
   that cost a keyboard rider: 14 of 17 tab stops sat behind an opaque overlay, reachable
   by Tab and invisible to the eye. A3 recorded it rather than fixing it, and A6n pinned
   it as a known wart, because the obvious fix is a focus trap and a trap with no reliable
   exit is exactly how the untappable overlay got created in the first place.

   `inert` is the platform primitive built for this and it is NOT a trap: it makes a
   subtree unfocusable AND removes it from the accessibility tree, so the controls behind
   the overlay stop being reachable and stop being announced, while Tab still cycles
   freely within the panel and Escape still leaves. Nothing has to be un-trapped on the
   way out; the attribute is simply removed.

   TWO EXEMPTIONS, and the second one is the sharp edge.

   #stations-panel itself, obviously: it is the thing that is on top.

   #page-announce, because inert removes a subtree from the accessibility tree and an
   inert live region is a SILENT live region. That region is where A4's vanishing-focus
   announcements are spoken, and the overlay is exactly the state a rider is most likely
   to be in when a marker they were reading disappears underneath it. Inerting it would
   have made this phase's other deliverable mute in this phase's own new state, silently,
   with every spec still green. It is visually hidden and holds nothing focusable, so
   exempting it costs nothing and hides nothing.

   #stations-skip is deliberately NOT exempt. It is a body child, so it goes inert with
   everything else, and that is correct: the link exists to get a rider INTO the panel and
   the panel is already open and holding focus. */
const INERT_EXEMPT = new Set(["stations-panel", "page-announce", "app-title"]);

/* WALKED, NOT FLATTENED, and A4 had to learn that the hard way inside its own phase.

   The first version of this iterated document.body.children, which was correct only while
   the panel happened to BE a body child. Deliverable 4 then wrapped the map and the panel
   in <main> for the landmark rules, and that one structural change turned this loop into a
   defect: <main> is a body child, it is not the panel, so it was inerted, and the panel
   inside it went inert with it. The overlay would have made itself unusable.

   So the sweep walks from the panel up to the body and inerts SIBLINGS at each level,
   which is the standard "everything except this subtree" shape and is indifferent to how
   deeply the panel is nested. #map is a sibling of the panel inside <main> and is inerted
   there; <main> itself is on the path and is left alone, which is also what keeps the
   document's one landmark reachable while the overlay is up.

   THE EXEMPTIONS, all three non-interactive and all three needed in the accessibility tree
   rather than out of it. #stations-panel is the overlay. #page-announce is where the
   vanishing-focus announcements are spoken, and an inert live region is a silent one.
   #app-title is the page's h1: inerting it removes the document's only level-one heading
   from the a11y tree, which axe reports as page-has-heading-one and which would leave a
   screen-reader rider in the overlay with no page title at all. */
function setBackgroundInert(on) {
  if (!stationsPanel || !document.body) return;
  let node = stationsPanel;
  while (node && node !== document.body && node.parentElement) {
    const parent = node.parentElement;
    for (const sibling of parent.children) {
      // Scripts are not rendered and cannot hold focus; skipping them keeps the attribute
      // off elements where it would only be noise in the DOM.
      if (sibling === node || sibling.tagName === "SCRIPT" || INERT_EXEMPT.has(sibling.id)) continue;
      sibling.inert = on;
    }
    node = parent;
  }
}

// The state this derives from is the same state the layout derives from: an overlay is
// an open panel at a width where the panel covers the page. Above the breakpoint the
// panel is a drawer beside the map, nothing is covered, and nothing is inerted.
function applyOverlayInertness() {
  setBackgroundInert(stationsPanelOpen() && narrowViewport());
}

// Opening moves focus INTO the panel, to the search input, because the reason
// someone opened it is to search. Announcing the panel and leaving focus behind
// on the toggle would make the next Tab land somewhere unrelated.
function openStationsPanel({ focusSearch = true } = {}) {
  if (!stationsPanel) return;
  stationsPanel.hidden = false;
  if (stationsToggle) stationsToggle.setAttribute("aria-expanded", "true");
  applyDockedLayout(); // the map gives up the column while the panel is using it
  applyOverlayInertness(); // and at overlay widths the page behind it stops being reachable
  if (focusSearch && stationsSearch) stationsSearch.focus();
  renderStationResults();
  resumePanelArrivals();
}

// REOPENING MUST NOT PRESENT THE OLD ARRIVALS AS CURRENT, and before this it did.
// Closing stops the tick but leaves the rendered detail sitting in the DOM, so a
// rider who closed the panel, did something else for ten minutes, and reopened it
// read "1 train in 2 minutes, 8:01 AM arrival" for a train that had left eight
// minutes earlier, with no staleness line anywhere, because the text was computed
// when it was true and nothing recomputed it. The countdown and the clock time even
// agreed with each other, so there was no way to tell from the text that it was old.
//
// Three parts, in order. The re-render recomputes everything against the current
// clock, which is what makes the "as of 10m ago" line appear and moves the departed
// train to "now", both from the helpers that already existed. The tick restarts so
// the text keeps moving. The refresh fetches live data instead of leaving the rider
// on retained rows until map.js next comes around, and it is a refresh rather than a
// first load so a failed poll keeps those rows (already marked old by the re-render)
// rather than replacing them with an error.
function resumePanelArrivals() {
  if (!panelStation) return;
  // No `error` argument: renderStationDetail defaults to the retained panelError, so
  // a station that failed to load reopens still saying why, rather than reverting to
  // a loading line for a fetch that already came back.
  renderStationDetail();
  if (!panelStation.arrivalsUrl) return;
  // Only rows that count down need a tick. Arming it with nothing to count would
  // repaint an error or a loading line once a second to no purpose.
  if (panelBody) startPanelTick();
  fetchPanelArrivals({ refresh: true });
}

// Closing returns focus to the toggle, which is the element that opened it and
// the one a rider expects to find themselves on.
//
// THE FOCUS-STRANDING GUARD is the `contains` check. Hiding a subtree that holds
// the focused element drops focus onto document.body, where the next Tab restarts
// from the top of the page and a screen reader announces nothing at all. So focus
// is moved out BEFORE the panel is hidden, and only when it was actually inside:
// closing a panel the rider was not in must not yank their focus somewhere else.
function closeStationsPanel() {
  if (!stationsPanel) return;
  // A4: UN-INERT BEFORE RESTORING FOCUS, and this order is the whole of the fix rather
  // than a tidiness preference. #stations-toggle is outside the panel, so while the
  // overlay is up it is inert, and .focus() on an element inside an inert subtree is a
  // no-op: the call succeeds, nothing moves, and the rider is left on the body with the
  // panel closing around them. Released unconditionally rather than through
  // applyOverlayInertness, because the panel is still open on this line and that helper
  // would correctly compute "still an overlay" and change nothing.
  setBackgroundInert(false);
  const focusWasInside = stationsPanel.contains(document.activeElement);
  if (focusWasInside && stationsToggle) stationsToggle.focus();
  stationsPanel.hidden = true;
  if (stationsToggle) stationsToggle.setAttribute("aria-expanded", "false");
  applyDockedLayout(); // and takes it back the moment the panel stops using it
  stopPanelArrivals();
}

function toggleStationsPanel() {
  if (stationsPanelOpen()) closeStationsPanel();
  else openStationsPanel();
}

// A3: the panel's own close button, which under 700px is the only pointer route out of
// a full-viewport overlay. Routed through closeStationsPanel so it shares the focus
// contract with Escape and the toggle: one door, and focus returns to the opener.
const stationsClose = document.getElementById("stations-close");
if (stationsClose) stationsClose.addEventListener("click", closeStationsPanel);

// Escape anywhere inside closes and returns focus. Bound on the panel rather than
// the document so it cannot swallow Escape from the rest of the page (the Leaflet
// popups use it too).
//
// TAB IS NOT TRAPPED, and A3 has to be honest about what that means now. Above the
// breakpoint the panel is a drawer beside the map and tabbing out of it reaches things
// the rider can see. Under 700px the panel COVERS the page, so tabbing past its last
// control reaches elements that are behind an opaque overlay: reachable by keyboard,
// invisible to the eye. That is a real wart and it is deliberately not solved by
// trapping focus, because a trap with no reliable exit is how the defect above was
// created in the first place.
//
// WHERE THE EXIT ACTUALLY IS, corrected after round 2 of the review caught this comment
// claiming the close button was "the last stop inside the panel". It is the FIRST.
//
// Round 3 then caught the correction: it named the wrong element AND described only one
// of the two states the panel is ever in. Twice wrong in the same paragraph is worth
// leaving on the record, because it is the argument for A6n existing at all. Measured at
// 375, both states:
//
//   focusable order   [#stations-close, #stations-search, one button per result row]
//   empty query       search -> #stations-toggle (outside, and covered by the overlay)
//   with result rows  search -> the first row (still inside), rows -> #stations-toggle
//
// So the first stop outside the panel is always #stations-toggle, which the overlay
// covers; #legend-toggle, which the earlier draft named, is the stop after it. And with
// rows rendered, which is the state a rider who has typed anything is in, forward-tab
// does not leave immediately at all. The keyboard exits are Escape, and one Shift+Tab
// from the search input the panel opens on. A6n pins all of that in both states rather
// than trusting this paragraph, since this paragraph is what keeps being wrong; A6i pins
// the pointer rider's exit.
//
// First was chosen for the screen reader, and it is kept: the exit is announced
// immediately after the region's name, and it stays in one place instead of moving down
// the panel as result rows appear.
// A4 MOVED THE ESCAPE HANDLING OUT OF THIS FILE. The panel used to bind its own Escape
// here, which meant the answer to "what does Escape close" depended on which file you
// read: this one closed the panel whenever focus was inside it, and Leaflet closed a popup
// whenever focus was the map container, so a rider with both open got different results
// from the same key depending on where they were standing. The ladder in map.js now owns
// the ordering in one place (popup, then panel, never the banner) and calls
// closeStationsPanel, so this file keeps the focus contract and gives up the key.

if (stationsToggle) stationsToggle.addEventListener("click", toggleStationsPanel);

/* A3: THE SKIP LINK HAS TO OPEN WHAT IT SKIPS TO.
   It was a bare <a href="#stations-panel"> with no script at all, which works only when
   the panel happens to be open already. At desktop widths A1 docks it open, so the link
   behaved correctly and nothing noticed; under the mobile breakpoint the panel starts
   closed, and the link then pointed at a hidden element.

   Measured at 375 before this: Tab reached the link, Enter did nothing observable, and
   the next Tab landed on #stations-toggle. So the first tab stop on a phone promised to
   skip TO the stations list and delivered the button that opens it, which is exactly
   where the rider would have arrived with one more Tab and no link at all. axe says the
   same thing in its own words, reporting skip-link as undecidable at this width with
   "Skip link target should become visible on activation"; that report is what put this
   under the light, and it is the reason the mobile scan was worth adding.

   preventDefault because the fragment navigation is now redundant and would fight the
   focus call. openStationsPanel already focuses the search box, so this reuses the
   panel's own opening path rather than reimplementing it: one door, as everywhere else
   in this codebase. When the panel is ALREADY open the anchor's native behaviour is
   correct and is left alone, which keeps the desktop path exactly as A1 shipped it. */
const stationsSkip = document.getElementById("stations-skip");
if (stationsSkip) {
  stationsSkip.addEventListener("click", (event) => {
    if (!stationsPanel || !stationsPanel.hidden) return; // already open: the anchor is right
    event.preventDefault();
    openStationsPanel();
  });
}
if (stationsSearch) stationsSearch.addEventListener("input", renderStationResults);

/* ---------------- the result list ---------------- */

/* The chip background and text color for one route, from the SAME color authorities the map markers
   and popups use, switched by system because the systems genuinely differ: subway route colors come
   from a fixed table with a known set of light backgrounds needing dark text, and every other
   family's colours are served per route by the backend and validated before use.

   RULING R1 IS WHY THERE IS NO RAILROAD BRANCH HERE ANY MORE. This function had one, hashing the
   route id through helpers.js's `railroadColor` while the sentence above claimed to use the same
   authority as the map and the popups: once MR3 drew the branch lines and the tags from
   /api/railroad-routes and MR5 moved the popups, that claim was false of the one family whose chip
   still hashed. So the railroad joins the colorFor branch the way NJ Transit did, and the first
   clause of this comment is true again. The chips ARE the reason the registry carries `colorFor`. */
function stationChipStyle(entry, routeId) {
  /* EVERY SERVED-COLOUR FAMILY ON ONE BRANCH, and stations.js deliberately resolves none of them
     itself: a rail colour lives in systems/railroad.js's tables and a call into that file from here
     would be undefined in frontend/boards.test.js's vm, which loads this file without it. The
     registry's own closure is the seam, which is why NJ Transit was put on this branch and why the
     railroad is now. */
  if (entry.kind === "path" || entry.kind === "ferry" || entry.kind === "njt" || entry.kind === "railroad") {
    const colorFor = entry.colorFor || (() => null);
    const bg = colorFor(routeId) || "#546e7a";
    return { bg, fg: readableTextOn(bg) };
  }
  /* MR4 ROUND 1: THE SAME GRAY THE GUIDEWAY IS DRAWN IN, because the magenta this chip carried
     is a colour the map no longer paints anywhere. AirTrain's line became `--scheduled`
     (#6d6e71 light, #9a9a9a dark), which is the token the app already used for "scheduled, no
     live feed", and a chip keyed to a colour a rider cannot see on the map is a legend for
     nothing. Read LIVE rather than frozen, so the chip and the guideway agree in whichever
     theme is current; the panel re-renders on every poll, so a swap with it open heals on the
     next one. The other chips are feed colours and fixed palettes, which is why this is the one
     that can be a token at all. */
  if (entry.kind === "airtrain") {
    const bg = scheduledColor();
    return { bg, fg: readableTextOn(bg) };
  }
  const bg = lineColor(routeId);
  return { bg, fg: readableTextOn(bg) };
}

// The stamp each result row was drawn under (stationLinkStamp), by its button: what its press and its
// chips' colours are asked of (stationRowButton, recolorStationChips).
const rowStamps = new WeakMap();

// One result row: a real button carrying the station name, its system, its route
// chips, and the accessibility indicator where the data says so.
//
// THE INDICATOR IS NEVER THE ICON ALONE. The wheelchair glyph is decorative
// (aria-hidden) and a visually-hidden span carries the words, so the row reads as
// "Wall St, Ferry, wheelchair accessible" rather than announcing a symbol name or
// nothing at all. Route chips get the same treatment: the chip is visual, the
// route is spoken as part of the row's text.
function stationRowButton(entry) {
  const item = document.createElement("li");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "station-row";
  button.dataset.stationKey = entry.key;

  const name = document.createElement("span");
  name.className = "station-row-name";
  name.textContent = entry.name;
  button.appendChild(name);

  const system = document.createElement("span");
  system.className = "station-row-system";
  system.textContent = entry.systemLabel;
  button.appendChild(system);

  if (entry.routes && entry.routes.length) {
    const chips = document.createElement("span");
    chips.className = "station-row-chips";
    for (const routeId of entry.routes) {
      const { bg, fg } = stationChipStyle(entry, routeId);
      const chip = document.createElement("span");
      chip.className = "station-chip";
      chip.style.background = bg;
      chip.style.color = fg;
      chip.textContent = routeId;
      chips.appendChild(chip);
    }
    button.appendChild(chips);
  }

  if (entry.wheelchair) {
    const glyph = document.createElement("span");
    glyph.className = "station-row-access";
    glyph.setAttribute("aria-hidden", "true");
    glyph.textContent = "♿";
    button.appendChild(glyph);
    const label = document.createElement("span");
    label.className = "visually-hidden";
    label.textContent = " wheelchair accessible";
    button.appendChild(label);
  }

  // ITEM 33 (the sweep): A ROW IS A DRAWN LINK, so it carries the stamp of the table its key came
  // from and opens only while that table still holds it: a row left on screen across a swap (one
  // whose repaint failed) would otherwise open the station the new table gave its id.
  const drawn = stationLinkStamp(entry);
  rowStamps.set(button, drawn);
  button.addEventListener("click", () => {
    const now = findStationEntry(entry.key);
    if (now && stationLinkOpens(drawn, stationLinkStamp(now))) selectStation(entry.key);
  });
  item.appendChild(button);
  return item;
}

// ITEM 110 (Release 2, Step 4c): THE CHIPS TAKE THEIR COLOURS WHEN A ROUTES TABLE LANDS. A row's chips are
// painted as it is built, and one built before its system's routes table, at a first load or in a swap
// whose stations landed first, wears the fallback until something rebuilds the rows. So the chips on
// screen are painted again IN PLACE: no row is rebuilt, focus does not move and nothing is said.
//
// A COLOUR IS NEVER TAKEN OFF. A routes table can land before its own stations do, and joins none of the
// rows on screen until they follow (item 39): those keep what they were drawn with, and the stations'
// landing rebuilds them. NOR IS A ROW LEFT ON SCREEN BY A SWAP PAINTED WITH THE NEW TABLE'S (item 118): its
// key can be another station's now and its route ids other lines', so it keeps what it was drawn with,
// as it opens nothing (item 33).
function recolorStationChips() {
  if (!stationsResults) return;
  for (const row of stationsResults.querySelectorAll("[data-station-key]")) {
    const entry = findStationEntry(row.dataset.stationKey);
    const table = stationTableOf(entry);
    const routes = entry && Object.hasOwn(ROUTE_NAME_TABLES, entry.kind) ? ROUTE_NAME_TABLES[entry.kind] : null;
    if (!table || !routes || !tableSuppliedJoin(table.loader, [routes], table.archive)) continue;
    if (!stationLinkOpens(rowStamps.get(row), stationLinkStamp(entry))) continue;
    for (const chip of row.querySelectorAll(".station-chip")) {
      const { bg, fg } = stationChipStyle(entry, chip.textContent);
      chip.style.background = bg;
      chip.style.color = fg;
    }
  }
}

// Repaint the results from the current query. Reads the registry fresh every time
// rather than snapshotting it, because the loaders resolve asynchronously and a
// snapshot taken at load would permanently miss whichever system was still in
// flight.
//
// `quiet` is a reload's repaint (Release 2, Step 3; ruling 29): #stations-status is a status
// region, so it is written only where the count or the overflow line for the rider's current
// query differs under the new table, and a reload alone says nothing there.
function renderStationResults({ quiet = false } = {}) {
  if (!stationsResults || !stationsStatus) return;
  const query = stationsSearch ? stationsSearch.value : "";
  const result = searchStations(stationRegistry, query);
  stationsResults.replaceChildren();
  const status = (text) => {
    if (!quiet || stationsStatus.textContent !== text) stationsStatus.textContent = text;
  };

  if (result.prompt) {
    // An empty query is a question nobody asked. Nine hundred rows is a hostile
    // answer to it, especially to someone walking them one Tab at a time.
    status(stationRegistry.length ? "Type a station name to search." : "Loading stations…");
    return;
  }
  if (!result.total) {
    status("No stations match that search.");
    return;
  }
  for (const entry of result.rows) stationsResults.appendChild(stationRowButton(entry));
  // The count is stated for everyone, and the overflow line says what to DO about
  // it rather than silently truncating.
  const shown = `${result.rows.length} of ${result.total} ${result.total === 1 ? "station" : "stations"}`;
  const overflow = stationOverflowLine(result.hidden);
  status(overflow ? `${shown}. ${overflow}.` : shown);
}

// Called by registerStation as each loader resolves. Repaints the list so a panel
// that rendered before the stations arrived stops saying "Loading stations...".
//
// IT REFUSES TO REPAINT UNDER A FOCUSED ROW. Rebuilding the list replaces the
// button elements, and replacing the element that currently has focus drops focus
// to the body, which is the same stranding this phase spends a spec on. A rider
// tabbing through results while a slow loader resolves would be thrown out of the
// list. So the repaint is skipped whenever focus is inside the results, and the
// next keystroke in the search box picks the new stations up.
function stationsRegistryChanged() {
  if (!stationsPanelOpen() || !stationsResults) return;
  if (stationsResults.contains(document.activeElement)) return;
  renderStationResults();
}

/* RELEASE 2, STEP 3: ONE LOADER'S STATIONS WERE REPLACED (ruling 28), and the panel follows.

   THE OPEN STATION MOVES TO THE SAME STATION'S NEW ENTRY (helpers.js's sameStationEntry: the
   system and either the id and the served name, or a served name one station carries in each
   table), its new id and arrivals URL with it. The last body stays on screen until the new
   answer lands on the ordinary cadence. THE ALERT MEMO IS LEFT AS IT WAS (item 106): the announcer
   knows a swap when it compares, so a standing alert says nothing of it (ruling 29), and one that
   came with the swap is said. As first built the memo was re-taken here from what the new entry
   shows, and an alert AlertFeed had brought before the table landed was never spoken. WHERE THE NEW TABLE
   HAS NO SUCH STATION the board closes: the selection is let go and the detail is emptied,
   which is the panel's state before any selection, with the panel itself left open.

   THE ROWS ARE REBUILT EVEN UNDER FOCUS, unlike stationsRegistryChanged's guard, because a row
   kept from the old table can name one station and open another. Focus on a row moves to the
   same station's new row, or to the search box where there is none. */
function stationsReplaced(before, after) {
  if (panelStation && before.includes(panelStation)) {
    const same = sameStationEntry(panelStation, before, after);
    panelSeq++; // an answer in flight for the old URL may not land on the new entry
    if (same) {
      panelStation = same;
      // It asks its new URL now, as a background refresh: the last rows stay until the answer
      // lands, a failure or a 409 keeps them, and an unchanged board says nothing. THE STATION'S
      // ALERTS WAIT FOR IT (item 106's eighth point), from before this render: a sentence said
      // here was written over by the whole board as it landed. THE ASK COMES FIRST (item 117),
      // and is what sets the wait: a repaint that throws cannot leave one for a board that
      // nothing asked for, which no poll would then have asked for either.
      panelSwapBoard = null;
      if (same.arrivalsUrl && stationsPanelOpen()) fetchPanelArrivals({ refresh: true, swap: true });
      renderStationDetail({ tick: true });
    } else {
      panelSwapBoard = null;
      panelStation = null;
      panelBody = null;
      panelError = null;
      panelAnnounced = null;
      panelAlertsAnnounced = null;
      stopPanelTick();
      renderStationDetail({ tick: true });
    }
  }
  if (!stationsPanelOpen() || !stationsResults) return;
  const active = document.activeElement;
  const onRow = !!(active && stationsResults.contains(active));
  const row = onRow && active.closest ? active.closest("[data-station-key]") : null;
  const focusedKey = row ? row.dataset.stationKey : null;
  renderStationResults({ quiet: true });
  if (!onRow) return;
  const rows = [...stationsResults.querySelectorAll("[data-station-key]")];
  const target = reloadedRowFocus(focusedKey, before, after, rows.map((el) => el.dataset.stationKey));
  const landing = rows.find((el) => el.dataset.stationKey === target) || stationsSearch;
  if (landing) landing.focus();
}

/* ---------------- one station's arrivals, as text ---------------- */

function findStationEntry(key) {
  return stationRegistry.find((entry) => entry.key === key) || null;
}

// Selecting a station: render its detail, start its live updates, and sync the
// map. The map sync exists so a sighted keyboard user sees one application rather
// than two, and it must never take focus (see syncMapToStation).
function selectStation(key) {
  const entry = findStationEntry(key);
  if (!entry) return;
  panelStation = entry;
  panelBody = null;
  panelAnnounced = null;
  panelAlertsAnnounced = null;
  panelError = null;
  panelSwapBoard = null; // the station a swap's board was asked for is not this one
  panelSeq++;
  // STOP THE OLD STATION'S TICK HERE, not in the fetch. Round 2 of the review found
  // that leaving it to fetchPanelArrivals leaks the interval whenever the new station
  // has no feed to fetch: selecting AirTrain after a subway station left the subway's
  // one-second timer running against the AirTrain detail, repainting it forever and
  // driving the live region across a scheduled-headway band boundary. A station
  // switch stops the clock unconditionally; whoever has something to count restarts it.
  stopPanelTick();
  renderStationDetail();
  if (entry.arrivalsUrl) fetchPanelArrivals();
  syncMapToStation(entry);
}

// The countdown clock, stopped and started in exactly one place each so there is one
// answer to "is a tick running" rather than one per caller.
function stopPanelTick() {
  clearInterval(panelTimer);
  panelTimer = null;
}

function stopPanelArrivals() {
  panelSeq++; // invalidate any fetch in flight for the station we are leaving
  panelSwapBoard = null; // and what waited for it: a reopened panel compares at once, as ever
  stopPanelTick();
}

// Fetch this station's arrivals. The same shape as openStationArrivals in
// systems/shared.js, and deliberately so: a whole-fetch deadline bounds it, the
// sequence guard discards a response superseded by another selection or a close,
// and a failed BACKGROUND refresh keeps the last-known rows ticking instead of
// blanking good data. A first load surfaces its error, because there is nothing
// to keep.
//
// ONE SEQUENCE CHECK, AFTER EVERY AWAIT THIS FUNCTION MAKES, and the shape below is
// the fix rather than a tidy-up (F12). The check used to sit after the headers and
// again after the SUCCESS body, and nowhere after the error body: a 503's detail line
// is a second await, so station A's error body could land after the rider had already
// selected station B, and the branch below wrote panelError and re-rendered for a
// request two selections stale. Measured on the real code: B's 12 arrival rows dropped
// to 0 behind A's warming message, B stayed selected and its payload stayed in
// panelBody, and the live region spoke A's error under B's name. A production tick
// repainted the same state a second later, so it was not a flicker.
//
// Both awaits now feed ONE variable each and nothing else, so the gap cannot reopen by
// someone adding a third await to a branch that has its own guard: there is exactly one
// guard, it sits between the last await and the first write to shared state, and any
// await added inside the try is covered by it automatically.
//
// `swap` is true of the fetch that a stations table's landing starts, which the station's alerts wait
// for (panelSwapBoard) from here until it settles.
async function fetchPanelArrivals({ refresh = false, swap = false } = {}) {
  const entry = panelStation;
  if (!entry || !entry.arrivalsUrl) return;
  const seq = ++panelSeq;
  const awaited = swap ? (panelSwapBoard = {}) : null;
  if (!refresh) stopPanelTick();
  let body;
  let failure = null;
  let stale = false;
  try {
    const res = await fetch(entry.arrivalsUrl, { signal: AbortSignal.timeout(FETCH_DEADLINE_MS) });
    if (res.status === 409) {
      // A 409 IS NEVER PRINTED (Release 2, Step 3; ruling 28): this board's id is of a table the
      // server's rows are no longer of. Its header names their stamp, which starts the reload
      // (systems/shared.js, absent where the panel is driven alone), and the board keeps its
      // prior state and asks again on its ordinary cadence.
      stale = true;
      if (typeof noteLiveStamps === "function") noteLiveStamps(staticAnswerStamps(res));
    } else if (!res.ok) {
      // A warming backend answers 503 with a detail line; show it rather than an
      // invented message, the same honesty the popups earned. Recorded in panelError
      // rather than only drawn, so closing and reopening the panel cannot lose it.
      const err = await res.json().catch(() => null);
      failure = err && err.detail ? err.detail : `Arrivals unavailable (HTTP ${res.status})`;
    } else {
      body = await res.json();
    }
  } catch {
    failure = "Arrivals unavailable (network error)";
  }
  // The swap's board has settled: it landed, failed, was refused or ran out of time. The first
  // render from here compares the station's alerts, this one's own where it makes one.
  if (awaited && panelSwapBoard === awaited) panelSwapBoard = null;
  // THE GUARD. Superseded by another selection or a close: this response describes a
  // station the rider is no longer looking at, so it may not touch the panel at all.
  if (seq !== panelSeq) return;
  if (stale) return;
  // The rows' stamp, which can start a reload as a vehicle envelope's can (ruling 25).
  if (body && typeof noteLiveStamps === "function") noteLiveStamps(body.static_generations);
  if (failure !== null) {
    // A failed BACKGROUND refresh keeps the last-known rows ticking instead of blanking
    // good data; a first load surfaces its error, because there is nothing to keep.
    if (!refresh) {
      panelError = failure;
      renderStationDetail();
    } else if (panelBody && !panelError) {
      // AND IT REPAINTS ONCE, NOT AS A TICK (6.2). While no refresh lands, the rows'
      // ages keep counting on the client clock (servedAge), so their qualifiers appear
      // on screen exactly when the board has gone stale for the reason riders cannot
      // see. Only a non-tick render may speak (speakPanel), and before this a failed
      // refresh rendered nothing, so a listening rider never heard it. The announcement
      // guard still decides: an unchanged board says nothing, and the failure itself is
      // not announced. Not on a board that never loaded, whose error would be re-spoken
      // on every refresh.
      renderStationDetail();
    }
    return;
  }
  panelBody = body;
  panelError = null; // data arrived; whatever went wrong before is over
  renderStationDetail();
  startPanelTick();
}

// One tick a second repaints the countdowns. It repaints TEXT only; whether the live
// region speaks is decided by the payload comparison in renderStationDetail, never by
// this timer firing. Cleared first so two callers cannot leave two intervals running.
function startPanelTick() {
  stopPanelTick();
  panelTimer = setInterval(() => renderStationDetail({ tick: true }), 1000);
}

// The background refresh, called from map.js on the same cadence that refreshes an
// open popup, so the two surfaces never show data of different ages.
function refreshPanelArrivals() {
  // Not while a swap's own ask is out: it is for the same board, and one that took its place would
  // end what waits for it (panelSwapBoard) and then land over what was said.
  if (panelSwapBoard) return;
  if (panelStation && panelStation.arrivalsUrl && stationsPanelOpen()) {
    fetchPanelArrivals({ refresh: true });
  }
}

function panelClockNow() {
  return Date.now() / 1000 - (minClockOffset ?? 0);
}

// AirTrain's detail view: the SCHEDULED headway bands, labeled as scheduled.
// AirTrain publishes no realtime feed, so a countdown here would fabricate
// precision the data does not have. This is the branch any feedless system takes.
// RETURNS THE SPOKEN TEXT RATHER THAN SPEAKING IT. Round 2 of the review found the
// previous shape breaking this phase's one hard rule: this function called the live
// region directly and ignored `tick`, so a leaked countdown timer wrote the region as
// the scheduled text crossed a headway band. Announcing is the caller's job now, and
// every caller reaches the region through speakPanel, the single place where the
// tick guard is applied.
function renderScheduledDetail(entry, heading) {
  const note = "Scheduled service. AirTrain JFK publishes no live tracking.";
  const noteEl = document.createElement("p");
  noteEl.className = "station-detail-note";
  noteEl.textContent = note;
  stationsDetail.append(heading, noteEl);
  const serving = (entry.airtrainRoutes || []).filter((route) =>
    (route.stations || []).includes(entry.id),
  );
  if (!serving.length) {
    const none = document.createElement("p");
    none.textContent = "No AirTrain branch serves this station.";
    stationsDetail.appendChild(none);
    return `${entry.name}, ${entry.systemLabel}. ${note} No AirTrain branch serves this station.`;
  }
  const list = document.createElement("ul");
  list.className = "station-arrivals";
  const spoken = [];
  for (const route of serving) {
    const band = selectHeadwayBand(route.headways, nyMinutesSinceMidnight());
    const text = band
      ? `${route.name || route.id}: a train about every ${band.headway_min} minutes, scheduled`
      : `${route.name || route.id}: schedule unavailable`;
    const row = document.createElement("li");
    row.textContent = text;
    list.appendChild(row);
    spoken.push(text);
  }
  stationsDetail.appendChild(list);
  return `${entry.name}, ${entry.systemLabel}. ${note} ${spoken.join(". ")}`;
}

// Render the detail area for the selected station.
//
// `tick` marks a repaint driven by the one-second timer rather than by new data.
// It changes nothing about what is drawn; it exists so the announcement decision
// can be skipped outright on a tick, which makes the live-region rule impossible
// to violate by accident rather than merely unlikely.
function renderStationDetail({ error = panelError, tick = false } = {}) {
  if (!stationsDetail) return;
  const entry = panelStation;
  stationsDetail.replaceChildren();
  if (!entry) return;

  // COMPUTED ONCE, BEFORE THE BRANCHES, because it advances the alert memo and every
  // branch below owes the rider the same answer about it. A station whose arrivals
  // failed, or whose board is still loading, has exactly as much of a suspension as
  // one whose countdowns arrived. It is null for a station whose mode publishes no
  // alerts feed, and null whenever nothing changed, which is almost every render.
  const alertSpeech = stationAlertSpeech();

  const heading = document.createElement("h3");
  heading.textContent = `${entry.name} (${entry.systemLabel})`;
  if (entry.wheelchair) {
    const label = document.createElement("span");
    label.className = "visually-hidden";
    label.textContent = ", wheelchair accessible";
    heading.appendChild(label);
  }

  if (!entry.arrivalsUrl) {
    const spoken = renderScheduledDetail(entry, heading);
    announceState(spoken, tick, alertSpeech);
    return;
  }

  stationsDetail.appendChild(heading);

  // THE ALERTS, ABOVE THE BOARD AND BEFORE EVERY OTHER BRANCH (F11). A station
  // suspension is the single most consequential thing this panel can say, so it is
  // rendered before the arrivals, before an arrivals error, and before the loading
  // note: those three are about whether the COUNTDOWNS arrived, and an alert is about
  // whether the trains are running at all. A rider whose arrivals fetch failed is
  // exactly the rider who most needs to be told the station is closed.
  //
  // IT DOES NOT NEED panelBody, which is what makes that ordering possible. The
  // matcher's route set falls back to the station's own routes list when there is no
  // arrivals body to read, and that static list is the complete set; the body only
  // ever ADDS routes with a train inbound right now. So the block is correct while
  // the first fetch is still in the air and stays correct when it fails.
  renderStationAlerts(entry);

  if (error) {
    const problem = document.createElement("p");
    problem.className = "station-detail-note";
    problem.textContent = error;
    stationsDetail.appendChild(problem);
    announceState(`${entry.name}, ${entry.systemLabel}. ${error}`, tick, alertSpeech);
    return;
  }
  if (!panelBody) {
    const loading = document.createElement("p");
    loading.className = "station-detail-note";
    loading.textContent = "Loading arrivals…";
    stationsDetail.appendChild(loading);
    // Still silent about the LOADING itself, which has nothing to say that the rider
    // did not just ask for. An alert change is a different matter and is spoken here
    // rather than held until the board arrives.
    announceState(null, tick, alertSpeech);
    return;
  }

  const now = panelClockNow();
  // Its joins made within the board's own stamp (Release 2, Step 3): the rows' generation.
  const shaped = withJoinStamps(panelBody.static_generations, () => shapeStationArrivals(entry.kind, panelBody, now, {
    nameFor: entry.nameFor || (() => null),
    // The station's own routes name a dark subway group on the board, and its noun picks
    // "No boats" over "No trains" for the empty slot (boardLine, Amendment 1's Q3).
    routes: entry.routes,
    noun: entry.noun,
    // What tells this board's rows from the last one's, for the announcer (rowsKnownBy).
    stamp: boardStamp(entry, panelBody),
    namesOut: boardNamesOut(entry),
  }));

  // THE BOARD'S SYSTEM LINE, the one line a board says about its system rather than a
  // row, computed by the same helper the popup uses (boardSystemLine), so a board reads
  // identically on both surfaces. It used to be now - fetched_at, the age of our POLL,
  // which stayed silent while a provider served old content to polls that kept
  // succeeding (F03). Each row now carries its own qualifier in its sentence
  // (arrivalQualifier, through arrivalSentence), and this line speaks only for what
  // rows cannot: an empty board, and rows whose provider dates nothing (6.2).
  let staleLine = null;
  if (shaped.systemLine) {
    staleLine = shaped.systemLine;
    const stale = document.createElement("p");
    stale.className = "station-detail-stale";
    stale.textContent = staleLine;
    stationsDetail.appendChild(stale);
  }

  if (!shaped.buckets.length) {
    const none = document.createElement("p");
    // "No trains.", or the dark contributors' "not reporting" when every one is dark (Q3).
    none.textContent = `${shaped.slot}.`;
    stationsDetail.appendChild(none);
  }

  for (const bucket of shaped.buckets) {
    const bucketHeading = document.createElement("h4");
    bucketHeading.textContent = bucket.name;
    stationsDetail.appendChild(bucketHeading);
    const list = document.createElement("ul");
    list.className = "station-arrivals";
    for (const row of bucket.rows) {
      const item = document.createElement("li");
      item.textContent = arrivalSentence(row, entry.noun);
      list.appendChild(item);
    }
    stationsDetail.appendChild(list);
  }

  announceArrivals(shaped, staleLine, tick, alertSpeech);
}

/* ---------------- the station's service alerts (F11) ---------------- */

// The alerts for the selected station, rendered into the detail area as ELEMENTS.
//
// THE SAME MATCHER THE POPUP USES, not a second copy: helpers.js stationAlerts is the
// one place that decides which alerts apply at a station, and systems/shared.js
// stationAlertsBlock renders the identical list as HTML for the popup. F11 is a
// finding about two surfaces disagreeing, so a second matcher here would be the
// defect rather than the fix.
//
// ELEMENTS RATHER THAN innerHTML, unlike the popup, and that is not just house style.
// Alert headers are upstream text that this panel never escapes anywhere else;
// building nodes and assigning textContent means there is no escaping step to forget.
// The popup reaches alertsBlockHtml, which escapes, because a Leaflet popup takes a
// string.
//
// Returns nothing. The announcement is a separate decision with a separate guard, and
// stationAlertSpeech owns it.
function renderStationAlerts(entry) {
  const system = stationAlertSystem(entry);
  // A MODE WITH NO ALERTS FEED DOES NO LOOKUP AT ALL, rather than looking one up and
  // discarding the empty answer. PATH and AirTrain have no entry in ALERT_FEED_URLS,
  // so there is nothing for them to find; returning here also means this file touches
  // the alert store ONLY for a station that has one, which keeps the panel drivable
  // without systems/shared.js loaded (f04's node:vm harness drives exactly that).
  if (!system) return;
  // shownAlerts is what alertsBlockHtml renders for the popup, so both surfaces draw
  // the same rows: an alert with no header to read is dropped by both rather than
  // becoming a blank bullet on one of them. Q24 (Release 2, Step 3): none while the page's
  // stamp for this system's stations and AlertFeed's differ.
  // Item 38: the board's rows are folded in only while AlertFeed names the board's own stamp.
  const alerts = stationAlertsJoin(system)
    ? shownAlerts(stationAlerts(alertsIndex, system, entry, alertsBoard(system, panelBody)))
    : [];
  const note = alertSourceNote(
    alertsSystems,
    system,
    alertsFetchedAt,
    alertsClockNow(),
    alertsFirstAttemptAt,
  );
  // Nothing to say and nothing to hedge: render no container at all, the same
  // contract alertsBlockHtml keeps for the popup. An empty bordered box under every
  // station would read as a surface that is broken rather than one that is quiet.
  if (!alerts.length && !note) return;

  // THE HEADING IS THE LIST'S, NOT THE HEDGE'S, which is why it is inside this branch.
  // Printing "Service alerts" above a lone freshness line would say there are alerts
  // here and they are old, when what is true is that nothing matched and the source
  // cannot be trusted to have told us so. The hedge stands on its own below.
  if (alerts.length) {
    const label = document.createElement("h4");
    label.textContent = alerts.length === 1 ? "Service alert" : "Service alerts";
    stationsDetail.appendChild(label);
    const list = document.createElement("ul");
    list.className = "station-alerts";
    for (const alert of alerts) {
      const item = document.createElement("li");
      item.textContent = alert.header;
      list.appendChild(item);
    }
    stationsDetail.appendChild(list);
  }

  // THE HEDGE SHOWS EVEN WITH NO ALERTS MATCHED, which is why the early return above
  // tests both. An empty alert set from a feed that has stopped decoding looks exactly
  // like an empty alert set from a healthy one, and only this line tells them apart.
  // It is the same reason staleAlertsMarker rides on an empty popup block (R1).
  if (note) {
    const age = document.createElement("p");
    // ITS OWN CLASS, NOT .station-detail-stale, and the reason is that they are two
    // different claims about two different feeds. "as of 10m ago" is about the
    // ARRIVALS payload on screen; this is about the ALERT SOURCE that produced (or
    // failed to produce) the block above. They are styled identically on purpose,
    // because both are the same kind of hedge to a rider, and a rider who wants to
    // know which one is speaking has the words. A shared class made the two
    // indistinguishable to anything selecting on them, which A1m found the moment its
    // ten-minute clock walk aged the alert source too.
    age.className = "station-alerts-stale";
    age.textContent = note;
    stationsDetail.appendChild(age);
  }
}

// What this render owes the rider about the selected station's alert set: a summary
// sentence, or null when nothing changed. Advances the memo as a side effect and does
// NOT write the live region, because the write is the caller's to compose.
//
// THE MEMO ADVANCES WHETHER OR NOT ANYTHING IS SAID, so the next change is measured
// against what is on screen now rather than against the last thing spoken. Across a swap,
// and while the board is behind one, it is measured against what AlertFeed carries as well,
// and an alert that waits on the board is kept (item 106; stationAlertNews).
//
// THIS IS THE ONE THING A TICK DOES NOT SUPPRESS, and the reason is worth stating
// because the tick rule is otherwise absolute in this file. The tick guard exists to
// stop UNCHANGED text being re-spoken every second, which is what a countdown is. An
// alert set changing is not that: alertIdentities is a CHANGE guard, which is the
// strictly stronger condition, and it fires at most once per change no matter how many
// repaints carry it. Suppressing it on a tick would mean never announcing at all,
// because the alerts poll lands between arrivals fetches and the very next repaint
// carrying a new alert is a countdown tick.
//
// WHAT IT SAYS CARRIES NO COUNTDOWN. That is the other half of the rule holding: the
// text is a summary sentence with no arrival time in it, so nothing a tick could
// re-speak can leak through this door. See stationAlertAnnouncement in helpers.js for
// why a clear is announced here and not on the banner.
function stationAlertSpeech() {
  if (!panelStation) return null;
  const system = stationAlertSystem(panelStation);
  if (!system) return null; // see renderStationAlerts: nothing to join, nothing to read
  // Q24 (Release 2, Step 3): WHILE THE STAMPS DIFFER THE ALERTS ARE LEFT OFF AND NOTHING IS
  // SAID, AND THE MEMO HOLDS. They leave the board for a reason that is not theirs, so their
  // leaving is not news, and when the stamps agree again and they return they are the set the
  // memo still holds, so their return is not news either (ruling 29).
  if (!stationAlertsJoin(system)) {
    seedAlertsApart(system);
    return null;
  }
  // A CLOSED PANEL IS HEARD BY NOBODY, and a swap renders one that has a station selected
  // (stationsReplaced): the memo holds, and the change is said when the panel is opened.
  if (!stationsPanelOpen()) return null;
  // THE BOARD A SWAP ASKED FOR COMES FIRST (item 106's eighth point): the memo holds until that
  // fetch has settled, so what the swap brought or took is said in the board's own write, before it.
  // Where the board does not come it is said alone, by the next render of any kind. A later refresh
  // of the board can still replace a sentence said alone, as with no swap (item 114).
  if (panelSwapBoard) return null;
  // THE SET THAT IS SHOWN, not the set that matched, so the announcement cannot name a
  // change a rider has no way to see. A headerless alert arriving would otherwise have
  // said "new service alert for this station" over an unchanged list.
  const board = alertsBoard(system, panelBody);
  // What a station matches for its stop and its table's routes together with the board's rows, and
  // what the rows match by themselves, whether or not the table does too.
  const shownAt = (station, rows) => alertIdentities(shownAlerts(stationAlerts(alertsIndex, system, station, rows)));
  const last = panelAlertsAnnounced === null ? null : { ...panelAlertsUnder, shown: panelAlertsAnnounced };
  const { speech, memo } = stationAlertNews(last, {
    stamp: alertStampOf(system),
    behind: !!panelBody && !board,
    shown: shownAt(panelStation, board),
    viaBoard: board ? shownAt({ routes: [] }, board) : [],
    carried: alertsCarried(alertsIndex, system),
  });
  const { shown, ...under } = memo;
  panelAlertsAnnounced = shown;
  panelAlertsUnder = under;
  return speech;
}

// AlertFeed's stamp for one alert system, or null where it names none or the system has no archive.
function alertStampOf(system) {
  const archive = alertSystemArchive(system);
  return (archive && alertStamps[archive]) || null;
}

// A STATION PICKED WHILE THE STAMPS DIFFER, which after a swap is up to about a minute, has no memo to
// hold, and its first comparison would be a first look, which is silent: an alert that came with
// AlertFeed's next answer was drawn and never said. So what AlertFeed carries is taken note of now, with
// nothing shown and as a board that is behind would leave it, which has the first comparison ask of each
// alert whether AlertFeed carried it already (item 106's second point).
//
// BEFORE ALERTFEED HAS ANSWERED THIS PAGE ONCE IT IS THE SAME (item 116): nothing is shown and nothing is
// carried, so the alerts that its first answer brings to a station picked by then are spoken, as those
// of a later answer are. One on the page when its station is picked is not: where the stamps agree that
// pick is a first look and never comes here, and where they differ AlertFeed carries it already.
function seedAlertsApart(system) {
  if (panelAlertsAnnounced !== null || !stationsPanelOpen()) return;
  panelAlertsAnnounced = [];
  panelAlertsUnder = { stamp: alertStampOf(system), behind: true, viaBoard: [], carried: alertsCarried(alertsIndex, system) };
}

// The arrivals announcement's WORDS, split out from the decision to speak them so one
// render can compose both halves into a single write. See speakPanel.
function arrivalsSpeech(shaped, staleLine) {
  const lines = [`${panelStation.name}, ${panelStation.systemLabel}`];
  // THE STALENESS TRAVELS WITH THE SPOKEN TEXT, not just the visible text. The
  // countdowns are read aloud whether or not the feed behind them is current, so a
  // rider listening to a stale payload would otherwise hear confident times with the
  // one caveat that qualifies them left on screen where they cannot see it.
  if (staleLine) lines.push(staleLine);
  for (const bucket of shaped.buckets) {
    const sentences = bucket.rows.map((row) => arrivalSentence(row, panelStation.noun));
    lines.push(`${bucket.name}: ${sentences.join(". ")}`);
  }
  if (!shaped.buckets.length) {
    lines.push(`${shaped.slot}.`);
  }
  return lines.join(". ");
}

// ONE RENDER, ONE WRITE, and F11 is what made that a rule rather than an accident.
//
// Until the alert announcement existed, every render had at most one thing to say, so
// each caller could write the region itself. Two writes in one render is not two
// announcements: a live region is read from its final value, so the second write
// SILENTLY REPLACES the first and the rider hears only the later half. That is not a
// hypothetical. It is what the first draft of this did, and the browser spec that
// counts writes is what caught it: the alert sentence went in and the arrivals
// sentence landed on top of it in the same task.
//
// So the two halves are composed here, each behind its own guard. `alertSpeech` is
// change-guarded and survives a tick; `arrivals` is tick-guarded, because a countdown
// re-read every second is the chattiness the whole rule exists to prevent. Returns
// whether it spoke, so callers keep their bookkeeping in step with what the rider
// actually heard rather than with what was merely rendered.
function speakPanel(alertSpeech, tick, arrivals) {
  const parts = [];
  if (alertSpeech) parts.push(alertSpeech);
  if (!tick && arrivals) parts.push(arrivals);
  return parts.length ? writeLiveRegion(parts.join(" ")) : false;
}

// THE ONE DOOR TO THE LIVE REGION. Every write in this file goes through here, and
// the phase's one hard rule lives in this single line: a tick renders text and says
// nothing. Round 2 of the review earned this shape. The rule had been copied to each
// call site, one copy was missing, and a leaked timer walked straight through the gap;
// with one door, a fourth writer added later cannot forget the guard, because there is
// no other way to reach the region.
//
// Returns whether it spoke, so callers can keep their bookkeeping in step with what
// the rider actually heard rather than with what was merely rendered.
// THE SINGLE ASSIGNMENT, and it is still the only statement in this file that writes
// the live region. What F11 changed is only WHICH guard stands in front of it: the
// tick guard used to be baked into this function and did two jobs at once, and it is
// now one of two guards that speakPanel applies per half. A fifth writer added later
// still cannot invent a second way to reach the region.
function writeLiveRegion(text) {
  if (!text || !stationsAnnounce) return false;
  stationsAnnounce.textContent = text;
  return true;
}

// The two states with NO arrivals payload to compare: a first-load failure, and the
// feedless scheduled view. Both render visible text, and both used to render it in
// total silence, which meant the only station kinds that spoke were the ones with a
// working feed. That is backwards: a rider who cannot see the panel is the one who
// most needs to be told that the arrivals did not arrive, or that this system
// publishes a schedule instead of live times.
//
// NO TEXT-EQUALITY DEDUP. There was one, comparing the region's own textContent
// against the new text, and it was removed on review: reading state back out of the
// DOM to decide whether to write to the DOM hides whatever work it is really doing.
// The paths that reach here are a station selection, a first-load failure, and a panel
// reopen, all of them one-shot or rider-initiated, so there is nothing to suppress.
// Re-announcing on a reopen is correct rather than duplicate: the region was gone from
// the accessibility tree while the panel was closed. The repeat that WOULD matter, a
// background refresh carrying unchanged data, never reaches this function at all; it
// goes through announceArrivals, where announcementWorthy is the guard, and A1r pins
// that it stays silent across two full refresh cycles.
function announceState(text, tick, alertSpeech = null) {
  if (!speakPanel(alertSpeech, tick, text)) return;
  // Whatever payload lands next counts as news: recovering from an error, or moving
  // from a schedule to live times, IS something to say. It is also what an alert
  // announcement leaves behind: a rider who just heard that this station is suspended
  // should hear the board again rather than have it deduped away as unchanged.
  panelAnnounced = null;
}

// The arrivals announcement. The detail area repaints every second; this fires only
// when the ARRIVALS changed in a way a rider would care about. announcementWorthy is
// the guard and helpers.js documents its four clauses. panelAnnounced advances only
// when the door actually opened, so a tick can neither speak nor quietly consume the
// change that the next real render owes the rider. (What a board spoken with its names out
// is compared by moves on a render that may speak and finds no news: boardSpoken, ruling 107.)
function announceArrivals(shaped, staleLine, tick, alertSpeech = null) {
  if (!panelStation) return;
  const worthy = announcementWorthy(panelAnnounced, shaped);
  // Compared where it may be spoken, and no news: its names, if they are in, are what the next
  // board's rows are told apart from (ruling 107). Not on a tick, which uses up no change.
  if (!worthy && !tick) panelAnnounced = boardSpoken(panelAnnounced, shaped);
  const arrivals = worthy ? arrivalsSpeech(shaped, staleLine) : null;
  if (!speakPanel(alertSpeech, tick, arrivals)) return;
  // THE TWO HALVES KEEP SEPARATE BOOKKEEPING, because the rider may have heard one
  // and not the other. panelAnnounced advances only when the ARRIVALS half actually
  // reached them; when only an alert was spoken it is cleared instead, so the board
  // is re-announced on the next render that is allowed to speak it.
  if (!tick && arrivals) panelAnnounced = shaped;
  else panelAnnounced = null;
}

/* ---------------- the docked layout ---------------- */

// Wide viewports get the panel DOCKED and already open, per the placement
// decision: there is room for the list and the map at once, so hiding the list
// behind a button would be hiding it for no reason. Narrow viewports load closed,
// with the map greeting the rider and the panel one tap (or one skip link) away.
//
// OPENED WITHOUT MOVING FOCUS. openStationsPanel normally focuses the search
// input, which is right when a rider asked for the panel and wrong when the
// layout merely has room for it: stealing focus on page load is disorienting for
// a screen reader user and breaks the skip link's whole purpose.
const STATIONS_DOCK_QUERY = "(min-width: 1100px)";

// A3 review: THE CLASS MEANS "the panel is docked AND OPEN", not "the viewport is wide",
// and the difference was a defect. body.stations-docked drives two rules that reserve
// the panel's column: #map is offset and narrowed by 360px, and the alert banner is
// pushed clear of it. Both were keyed on the media query alone, so closing the panel at
// a wide width left the column reserved for something that was no longer there.
// Measured at 1280 before this change: with the panel closed, #map still reported
// {left: 360, width: 920} and elementFromPoint at (180, 400) returned BODY, a 360px
// strip of nothing beside a map squeezed out of it, with the banner still indented to
// 414px. Riders who close the panel are exactly the ones who wanted the map bigger.
//
// One function owns the class so the two callers cannot disagree about what it means:
// the breakpoint handler below and the panel's own open and close.
function applyDockedLayout() {
  const docked = typeof matchMedia === "function" && matchMedia(STATIONS_DOCK_QUERY).matches;
  const reserve = docked && stationsPanelOpen();
  if (document.body.classList.contains("stations-docked") === reserve) return;
  document.body.classList.toggle("stations-docked", reserve);
  // THE MAP MUST LEARN ITS NEW WIDTH. Docking narrows #map, and Leaflet caches its
  // container size, so without this the map stays sized for a viewport it no
  // longer has: tiles short of the right edge, and clicks landing on the wrong
  // coordinates. invalidateSize is Leaflet's sanctioned API for exactly this, and the
  // early return above is what keeps it to the moments that need it: the class actually
  // changing, which is a breakpoint crossing or the panel opening or closing at a wide
  // width. Never on a resize frame, never on the one-second tick. The phase's "no map
  // layout changes" constraint is about not restyling the map, which this does not do.
  if (typeof map !== "undefined" && map) map.invalidateSize();
}

function applyStationsDocking() {
  if (!stationsPanel || typeof matchMedia !== "function") return;
  // Opening comes first: it calls applyDockedLayout itself, so the class lands with the
  // panel rather than a frame before it. The call below then covers the other
  // direction, where the viewport left the docked range and the class has to come off.
  if (matchMedia(STATIONS_DOCK_QUERY).matches && !stationsPanelOpen()) {
    openStationsPanel({ focusSearch: false });
  }
  applyDockedLayout();
  applyOverlayInertness();
}

// A4: the overlay threshold is 700, not the 1100 dock threshold, so it needs its own
// listener. The path that matters is the unprompted one A6j already covers: a tablet
// docked at 1280 with the panel open, narrowed to a phone, becomes an overlay without
// the rider touching anything, and the page behind it has to go inert on the way down
// and come back on the way up.
if (typeof matchMedia === "function" && typeof MOBILE_QUERY === "string") {
  const overlayQuery = matchMedia(MOBILE_QUERY);
  if (typeof overlayQuery.addEventListener === "function") {
    overlayQuery.addEventListener("change", applyOverlayInertness);
  }
}

applyStationsDocking();
if (typeof matchMedia === "function") {
  const dockQuery = matchMedia(STATIONS_DOCK_QUERY);
  // addEventListener rather than the deprecated addListener, and only re-docking
  // on a real breakpoint crossing rather than on every resize frame.
  if (typeof dockQuery.addEventListener === "function") {
    dockQuery.addEventListener("change", applyStationsDocking);
  }
}

/* ---------------- map sync ---------------- */

// Pan the map to the selected station and open its popup, so a sighted keyboard
// user sees one application rather than two. Everything the panel offers works
// with this doing nothing at all: it is a convenience for a specific audience,
// not part of the accessible path.
//
// IT MUST NOT TAKE FOCUS. This is the only interaction with two focus
// authorities: Leaflet moves focus to a popup when it opens it, which would drag
// the rider out of the panel mid-search and leave Tab resuming from the map. So
// the focused element is captured before the transition and restored after, and
// the popup is opened without Leaflet's own autopan focus behavior.
function syncMapToStation(entry) {
  if (!entry.marker || typeof map === "undefined" || !map) return;
  const focused = document.activeElement;
  if (entry.layer && !map.hasLayer(entry.layer)) {
    // The rider hid this system's markers. Panning to an invisible dot and opening
    // nothing would be a silent no-op, so pan and skip the popup rather than
    // re-enabling a layer they deliberately turned off.
    map.panTo([entry.lat, entry.lon]);
  } else {
    map.panTo([entry.lat, entry.lon]);
    entry.marker.openPopup();
  }
  // Restore focus unconditionally rather than only when Leaflet moved it: cheaper
  // than detecting the several paths that can move it, and a no-op when it did not.
  if (focused && typeof focused.focus === "function" && document.activeElement !== focused) {
    focused.focus();
  }
}
