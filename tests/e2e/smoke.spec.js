// Hermetic frontend smoke suite. One chromium browser; the webServer serves the
// static frontend (including the self-hosted Leaflet under vendor/leaflet) and
// mock.js fulfills every /api/* from the fixtures (handcrafted, except C2i's board,
// which the real backend served) and stubs the basemap
// tiles, so nothing leaves the machine. A frozen clock (page.clock) makes the
// arrival countdowns and the empty-feed staleness window deterministic; no sleeps.
const { readFileSync } = require("node:fs");
const { join } = require("node:path");
const { test, expect } = require("@playwright/test");
const fx = require("./fixtures/api");
const { advance, jump, settle, settleHolding, rawClock, freeze } = require("./clock");
const { installMocks, json, emptyFeedAt, latch } = require("./mock");
// MR5: a mark is one token when this file pins a popup's markup (popup.js says why).
const { withoutMarks } = require("./popup");
const { pressView } = require("./views");

// Common setup: intercept everything, freeze the clock at FROZEN_MS, then load the
// app. Returns the mock ctx so a test can flip overrides / read hit counts.
async function boot(page, beforeGoto) {
  const ctx = await installMocks(page);
  // beforeGoto runs after the routes are installed but BEFORE navigation, so a test
  // can seed an override (e.g. a non-empty /api/alerts) that the page's very first
  // fetch picks up. Existing scenarios pass no hook and are unaffected.
  if (beforeGoto) beforeGoto(ctx);
  // Capture any Content-Security-Policy violation. serve.js emits the SAME security
  // headers as the production backend (H3), so the browser enforces the real CSP
  // here; a violation means the CSP would break the real app. Chromium logs each as
  // a console error ("Refused to apply inline style ...", etc.); afterEach fails the
  // test if any were seen. The fix for a violation is the CSP (with a comment naming
  // the feature that needed the relaxation), never loosening or skipping the check.
  page.__cspViolations = [];
  page.on("console", (msg) => {
    const t = msg.text();
    if (/content security policy|refused to (?:load|apply|execute|connect|run)/i.test(t)) {
      page.__cspViolations.push(t);
    }
  });
  // install() alone lets fake time keep flowing; pauseAt() freezes it at FROZEN so
  // the first poll, the clock-skew baseline, and the countdowns are all computed at
  // exactly FROZEN. Tests move time forward explicitly, with advance() and jump() (clock.js).
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  return ctx;
}

// Every scenario runs under the production security headers (serve.js mirrors them),
// so none may trip the CSP. A violation is a CSP bug to fix, not a test to relax.
test.afterEach(async ({ page }) => {
  expect(page.__cspViolations ?? []).toEqual([]);
});

// Buses, subway trains, and railroad trains are divIcon markers, so they show up
// in the DOM and are directly countable. Station dots and route lines are canvas
// (no per-feature DOM node), so those are asserted via map.hasLayer / getLayers in
// page.evaluate. map.js top-level consts (map, stationLayer, ...) live in the
// global lexical scope, which page.evaluate reaches by bare name.
const busMarkers = (page) => page.locator(".bus-marker");
const trainMarkers = (page) => page.locator(".train-marker");
// MR3 replaced the 16px square with railTag, which carries a per-family class so the two
// railroads can still be counted apart from NJ Transit (two feeds, two freshness states,
// and several specs below turn on exactly that difference).
const railroadMarkers = (page) => page.locator(".rail-lirr, .rail-mnr");

/* MR1: THE COUNTS MOVED FROM THE STATUS LINE TO THE FEED STRIP, one per feed instead of one
   line of six. Every "N buses" assertion below became this: the same number, read where a
   rider now reads it. The strip folds behind the Key below 700px, but every spec in this file
   runs at the config's 1280, where it does not. */
const feedCount = (page, key) => page.locator(`#toggle-${key} .feed-count`);
const pathMarkers = (page) => page.locator(".path-marker");
const ferryMarkers = (page) => page.locator(".ferry-marker");
const njtMarkers = (page) => page.locator(".rail-njt");
const popup = (page) => page.locator(".leaflet-popup-content");

// Wait until the first poll and the one-shot static loads (stations, route names)
// have all landed, so a test can open popups / toggle layers against a full map.
async function waitForReady(page) {
  await expect(busMarkers(page)).toHaveCount(2);
  await expect(trainMarkers(page)).toHaveCount(2);
  await expect(railroadMarkers(page)).toHaveCount(2);
  await expect(njtMarkers(page)).toHaveCount(4);
  await page.waitForFunction(
    () =>
      typeof stationLayer !== "undefined" &&
      stationLayer.getLayers().length === 2 &&
      lirrStationLayer.getLayers().length + mnrStationLayer.getLayers().length === 2 &&
      railroadRouteNames.size >= 1 &&
      routeIndex.size === 2 &&
      // NJT's static pair, so a spec that opens an NJT popup or reads a route
      // colour is never racing the loader that fills them.
      njtStations.getLayers().length === 3 &&
      njtRouteNames.size === 2,
  );
  // AND EVERY BOOT POLL LANDED, the PATH and ferry ones the counts above do not name included, with
  // the poll's tail run (the second round). That tail refreshes whatever station popup is open, so a
  // spec that opened one before it ran (smoke 4, 31 and 32) got a second arrivals fetch it never
  // asked for: smoke 4 counted two, smoke 31 sat on "Loading arrivals" and smoke 32 waited for ever
  // on two hung refreshes. settle() waits on the page for every flag and every tracked fetch.
  await settle(page);
}

test("1. map boot: every layer populates and the status line shows counts", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);

  // Fully hermetic: nothing escaped interception to a non-local host (basemap
  // tiles, Leaflet, and every /api/* were all served locally).
  expect(ctx.leaks).toEqual([]);

  // Route geometry and station/route-name lookups all built from the fixtures.
  const built = await page.evaluate(() => ({
    subwayStations: stationLayer.getLayers().length,
    railroadStations: lirrStationLayer.getLayers().length + mnrStationLayer.getLayers().length,
    subwayRoutes: routeIndex.size,
    mnrName: railroadRouteNames.get("MNR|1"),
    lirrName: railroadRouteNames.get("LIRR|1"),
    subwayLines: map.hasLayer(routeLinesLayer),
    railroadLines: map.hasLayer(lirrRouteLinesLayer) && map.hasLayer(mnrRouteLinesLayer),
  }));
  expect(built).toEqual({
    subwayStations: 2,
    railroadStations: 2,
    subwayRoutes: 2,
    mnrName: "Hudson",
    lirrName: "Babylon Branch",
    subwayLines: true,
    railroadLines: true,
  });

  // THE COUNTS, on the feed strip. The two railroads are counted apart now, which is the
  // thing the one "N railroad" number could never say.
  await expect(feedCount(page, "buses")).toHaveText("2");
  await expect(feedCount(page, "subway")).toHaveText("2");
  await expect(feedCount(page, "lirr")).toHaveText("1");
  await expect(feedCount(page, "mnr")).toHaveText("1");
  // AND THE NOTE SAYS NOTHING, which is what "updated" used to stand in for: the old line
  // ended with the clock and the word only when there was nothing wrong.
  const status = page.locator("#status");
  await expect(status).toHaveText("");
  await expect(status).not.toHaveClass(/error/);
  await expect(page.locator("#clock-time"), "and the clock is where the freshness stamp went").not.toHaveText("");
});

test("2. empty-feed grace: last-known kept, then cleared past the stale window", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);
  const status = page.locator("#status");

  // First empty poll of the run: within FEED_STALE_AFTER_S, so markers are kept
  // and the status says so. fetched_at drives the frontend's stale window, not the
  // page clock, so we advance the clock only to fire the 15s poll.
  for (const feed of ["buses", "subways", "railroads"]) ctx.overrides[feed] = emptyFeedAt(fx.FROZEN_S + 15);
  await advance(page, 15_000);
  await expect(status).toContainText("showing last known");
  await expect(busMarkers(page)).toHaveCount(2);
  await expect(trainMarkers(page)).toHaveCount(2);
  await expect(railroadMarkers(page)).toHaveCount(2);

  // Later empty poll, fetched_at now well past the run start + FEED_STALE_AFTER_S:
  // the empty set is applied, markers clear, counts read 0.
  for (const feed of ["buses", "subways", "railroads"]) ctx.overrides[feed] = emptyFeedAt(fx.FROZEN_S + 200);
  await advance(page, 15_000);
  await expect(busMarkers(page)).toHaveCount(0);
  await expect(trainMarkers(page)).toHaveCount(0);
  await expect(railroadMarkers(page)).toHaveCount(0);
  await expect(status).not.toContainText("showing last known");
  await expect(status).toContainText("feed empty");
  await expect(feedCount(page, "buses"), "and the strip counts the empty fleet").toHaveText("0");
});

test("3. failed poll: a 502 keeps last-known markers and surfaces the error", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);
  const status = page.locator("#status");

  ctx.overrides.buses = (route) => json(route, { detail: "Upstream MTA bus feed error (HTTP 502)" }, 502);
  await advance(page, 15_000);

  // The error is surfaced in the status line (error styling), and the last-known
  // bus markers stay on the map rather than vanishing on a transient failure. As the
  // source and the status, never the 502's detail, which is the upstream's text (H6's
  // residue, failedResponse; test 37 holds every vehicle envelope to it).
  await expect(status).toContainText("buses: feed unavailable (HTTP 502)");
  expect(await status.textContent()).not.toContain("Upstream MTA bus feed error");
  await expect(status).toHaveClass(/error/);
  await expect(busMarkers(page)).toHaveCount(2);
  // The feeds that still succeeded are unaffected.
  await expect(trainMarkers(page)).toHaveCount(2);
});

test("4. station popup: arrivals render and a countdown ticks without refetching", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);

  // Open the Times Sq station popup (first subway station in the fixture).
  await page.evaluate(() => stationLayer.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("Times Sq-42 St");
  await expect(popup(page)).toContainText("Northbound");
  await expect(popup(page)).toContainText("2 min"); // first arrival at +90s
  expect(ctx.counts.subwayArrivals).toBe(1);

  // Advance 1s: the 1s render timer repaints the countdown from the cached body
  // (+90s -> +89s crosses the 90s rounding boundary, 2 min -> 1 min). No new fetch.
  await advance(page, 1_000);
  await expect(popup(page)).toContainText("1 min");
  expect(ctx.counts.subwayArrivals).toBe(1);
});

test("5. popup supersession: a later railroad click wins the in-flight race", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);

  // HOLD the subway arrivals so the railroad click lands first. The handler bumps its hit
  // count immediately, then waits on a latch this spec releases: the order is the spec's, not
  // whichever answer 600 ms of real time let through first, which is what it used to be.
  const subway = latch();
  ctx.overrides.subwayArrivals = async (route, fixtures) => {
    await subway.held;
    return json(route, fixtures.subwayArrivals());
  };

  // Open the subway station and immediately the MNR station (index 1: LIRR, MNR).
  await page.evaluate(() => {
    stationLayer.getLayers()[0].openPopup(); // subway: its fetch is held
    // MR1 SPLIT THE RAILROAD STATION LAYER PER AGENCY, so "index 1 of the pair" is now
    // Metro-North's own group's only station. Same station, named rather than counted.
    mnrStationLayer.getLayers()[0].openPopup(); // railroad: supersedes it
  });

  // Opening the railroad popup closes the subway one, but Leaflet removes a faded
  // popup on a 200ms timer, which the frozen clock holds; move past it so only the
  // railroad popup remains in the DOM. Raw, because the subway fetch is held on
  // purpose: advance() settles before it moves, and with the fetch held on a latch that
  // settle would wait until the test's budget ran out.
  await rawClock(page, "5").runFor(250);
  await expect(page.locator(".leaflet-popup")).toHaveCount(1);

  // Only the railroad popup content renders (Grand Central, inferred buckets, a
  // train number that subway arrivals never carry).
  await expect(popup(page)).toContainText("Grand Central");
  await expect(popup(page)).toContainText("Inbound");
  await expect(popup(page)).toContainText("#795");
  // THE PREMISE, waited for on the page, and placed where it can only mean one fetch: the railroad
  // answer has been applied (its train number is on screen), so the one fetch still out is the
  // superseded subway fetch, held. Without the hold that fetch has landed too, nothing is out, and
  // the spec fails here rather than passing a first half that had nothing in flight (the review
  // rounds found a first cut of this spec, with a 600 ms delay that advance() waited out, doing
  // exactly that, and then this wait placed before the railroad answer, where either fetch met it).
  await settleHolding(page, { fetches: 1 });

  // Even after the superseded subway fetch resolves, no subway content bleeds in.
  // Released, then waited for on the page: settle() returns once the fetch is answered and
  // the continuation that would draw it has run (which, with the supersession guard in
  // place, returns before it reads the body at all).
  subway.release();
  await settle(page);
  // And the subway station's arrivals were asked for exactly once, read after the page consumed the
  // answer so the mock's handler has run: a second request would be a second fetch the premise did
  // not see.
  expect(ctx.counts.subwayArrivals, "the subway station's arrivals were asked for, once").toBe(1);
  await expect(popup(page)).not.toContainText("Times Sq");
  await expect(popup(page)).not.toContainText("Northbound");
  await expect(popup(page)).toContainText("Grand Central");
});

test("6. layer toggle: Railroads hides then restores markers, dots and lines", async ({ page }) => {
  /* MR1 SPLIT THIS CONTROL IN TWO, and the spec gained a claim rather than losing one. The
     design's feed strip has one button per FEED, and LIRR and Metro-North are two feeds
     inside one source: they poll together and fail apart, which is what the C6 dimming specs
     are about. So "Railroads hides then restores" is now asked of each agency, and the half
     that could not be asked before is asked here too: hiding one railroad must leave the
     other alone. The toggles are BUTTONS with aria-pressed now, not checkboxes, so this
     clicks and reads the attribute. */
  await boot(page);
  await waitForReady(page);
  const layerState = () =>
    page.evaluate(() => ({
      lirrStations: map.hasLayer(lirrStationLayer),
      lirrLines: map.hasLayer(lirrRouteLinesLayer),
      mnrStations: map.hasLayer(mnrStationLayer),
      mnrLines: map.hasLayer(mnrRouteLinesLayer),
    }));
  const lirr = page.locator("#toggle-lirr");
  const mnr = page.locator("#toggle-mnr");

  expect(await layerState()).toEqual({ lirrStations: true, lirrLines: true, mnrStations: true, mnrLines: true });
  await expect(lirr).toHaveAttribute("aria-pressed", "true");
  await expect(mnr).toHaveAttribute("aria-pressed", "true");

  // ONE RAILROAD OFF: its own marker, dots and lines go and its sibling's stay. The fixture
  // serves one train each, so the count drops to exactly the other agency's.
  await lirr.click();
  await expect(railroadMarkers(page)).toHaveCount(1);
  expect(await layerState()).toEqual({ lirrStations: false, lirrLines: false, mnrStations: true, mnrLines: true });
  await expect(lirr).toHaveAttribute("aria-pressed", "false");
  await expect(mnr).toHaveAttribute("aria-pressed", "true");

  await mnr.click();
  await expect(railroadMarkers(page)).toHaveCount(0);
  expect(await layerState()).toEqual({ lirrStations: false, lirrLines: false, mnrStations: false, mnrLines: false });
  // Other modes are untouched by either railroad toggle.
  await expect(busMarkers(page)).toHaveCount(2);
  await expect(trainMarkers(page)).toHaveCount(2);

  await lirr.click();
  await mnr.click();
  await expect(railroadMarkers(page)).toHaveCount(2);
  expect(await layerState()).toEqual({ lirrStations: true, lirrLines: true, mnrStations: true, mnrLines: true });
});

test("7. bus route: clicking a bus draws the line and banner, clear removes both", async ({ page }) => {
  await boot(page);
  await waitForReady(page);
  /* FOLLOW-UP 1: A BUS IS CLICKABLE FROM CITY ZOOM, because below it a bus is not drawn and takes
     no pointer (the map opens at 12). This spec clicks, which hit-tests, so it goes where a rider
     would have to go to do the same. buszoom.spec.js D7b is what says a click cannot land below. */
  await pressView(page, "view-city");

  await busMarkers(page).first().click();

  const banner = page.locator("#route-banner");
  await expect(banner).toBeVisible();
  await expect(page.locator("#route-banner-label")).toHaveText(/^Bus route \S+$/);
  await expect
    .poll(() => page.evaluate(() => busRouteLayer.getLayers().length))
    .toBe(1); // fixture has one direction

  await page.locator("#route-clear").click();
  await expect(banner).toBeHidden();
  expect(await page.evaluate(() => busRouteLayer.getLayers().length)).toBe(0);
});

test("8. AirTrain: static branches, scheduled popup (not live), toggle", async ({ page }) => {
  await boot(page);
  await waitForReady(page);
  // AirTrain loads independently of waitForReady, so wait for its own layers.
  await page.waitForFunction(
    () =>
      typeof airtrainStationLayer !== "undefined" &&
      airtrainStationLayer.getLayers().length === 3 &&
      airtrainRouteLinesLayer.getLayers().length === 2,
  );
  await expect(page.locator(".rail-airtrain-stn")).toHaveCount(3);

  // Open Federal Circle (fixture order A, B, C -> index 1), served by BOTH branches.
  // The frozen clock (12:00Z == 08:00 America/New_York in July) selects the 7-min band.
  await page.evaluate(() => airtrainStationLayer.getLayers()[1].openPopup());
  await expect(popup(page)).toContainText("Federal Circle");
  await expect(popup(page)).toContainText("no live tracking");
  // MR5: a branch is a label cell and its headway is a value cell, so the colon is the column.
  await expect(popup(page)).toContainText("Jamaica every ~7 min (scheduled)");
  await expect(popup(page)).toContainText("Howard Beach every ~7 min (scheduled)");
  await expect(popup(page)).toContainText("(scheduled)");

  // It is a PLAIN popup, not the live-arrivals component: the shared countdown
  // globals stay untouched and none of the live-arrivals markup is used.
  const probe = await page.evaluate(() => ({
    stationTimer,
    openStation,
    hasArrBadge: (document.querySelector(".leaflet-popup-content")?.innerHTML || "").includes("arr-badge"),
  }));
  expect(probe).toEqual({ stationTimer: null, openStation: null, hasArrBadge: false });

  // Toggle hides then restores the AirTrain layers (square markers + route lines).
  await page.locator("#toggle-airtrain").click();
  await expect(page.locator(".rail-airtrain-stn")).toHaveCount(0);
  expect(await page.evaluate(() => map.hasLayer(airtrainRouteLinesLayer))).toBe(false);
  await page.locator("#toggle-airtrain").click();
  await expect(page.locator(".rail-airtrain-stn")).toHaveCount(3);
  expect(await page.evaluate(() => map.hasLayer(airtrainRouteLinesLayer))).toBe(true);
});

test("9. alerts: a matching subway alert renders above arrivals; a colliding railroad alert does not leak", async ({ page }) => {
  // sub-1 matches Times Sq (stop "127") under system subway. lirr-collide shares
  // BOTH that stop id and a route id ("1") present in the arrivals, but is system
  // LIRR, so system scoping must keep it out of the subway popup.
  const alertsFixture = {
    fetched_at: fx.FROZEN_S,
    alerts: [
      { id: "sub-1", system: "subway", header: "[2] delays at Times Sq-42 St", description: null,
        effect: "UNKNOWN_EFFECT", cause: "UNKNOWN_CAUSE", routes: ["2"], stops: ["127"],
        starts_at: fx.FROZEN_S - 600, ends_at: null },
      { id: "lirr-collide", system: "LIRR", header: "LIRR alert must not leak into subway", description: null,
        effect: "UNKNOWN_EFFECT", cause: "UNKNOWN_CAUSE", routes: ["1"], stops: ["127"],
        starts_at: fx.FROZEN_S - 600, ends_at: null },
    ],
  };
  await boot(page, (ctx) => {
    ctx.overrides.alerts = (route) => json(route, alertsFixture);
  });
  await waitForReady(page);
  // Wait until the alert is actually indexed before opening (the block renders from
  // whatever the store holds at popup-render time).
  await page.waitForFunction(
    () => typeof alertsIndex !== "undefined" && alertsIndex.byStop.has("subway|127"),
  );

  await page.evaluate(() => stationLayer.getLayers()[0].openPopup()); // Times Sq (id 127)
  await expect(popup(page)).toContainText("[2] delays at Times Sq-42 St");
  await expect(popup(page)).not.toContainText("LIRR alert must not leak");

  // The alert block sits ABOVE the direction sections.
  const order = await page.evaluate(() => {
    const html = document.querySelector(".leaflet-popup-content").innerHTML;
    return { block: html.indexOf("alert-block"), dir: html.indexOf('class="dir"') };
  });
  expect(order.block).toBeGreaterThanOrEqual(0);
  expect(order.block).toBeLessThan(order.dir);
});

test("10. alerts: a bus alert shows in the bus popup and not on a subway train", async ({ page }) => {
  const alertsFixture = {
    fetched_at: fx.FROZEN_S,
    alerts: [
      { id: "bus-m15", system: "bus", header: "M15 detour via 2 Av", description: null,
        effect: "UNKNOWN_EFFECT", cause: "UNKNOWN_CAUSE", routes: ["M15"], stops: [],
        starts_at: fx.FROZEN_S - 600, ends_at: null },
    ],
  };
  await boot(page, (ctx) => {
    ctx.overrides.alerts = (route) => json(route, alertsFixture);
  });
  await waitForReady(page);
  await page.waitForFunction(
    () => typeof alertsIndex !== "undefined" && alertsIndex.byRoute.has("bus|M15"),
  );

  // Open the M15 bus popup (find its record by route_id, so we click the right bus).
  await page.evaluate(() => {
    [...buses.values()].find((r) => r.latest.route_id === "M15").marker.openPopup();
  });
  await expect(popup(page)).toContainText("M15 detour via 2 Av");
  await expect(popup(page)).toContainText("Bus MTA NYCT_101"); // it is the bus popup

  // A subway train popup (route "1") must NOT show the bus alert (system + route scoped).
  await page.evaluate(() => {
    [...trains.values()].find((r) => r.latest.route_id === "1").marker.openPopup();
  });
  await advance(page, 250); // flush Leaflet's faded-popup removal timer (frozen clock holds it)
  await expect(page.locator(".leaflet-popup")).toHaveCount(1);
  await expect(popup(page)).toContainText("1 train");
  await expect(popup(page)).not.toContainText("M15 detour");
});

test("11. alerts: agency-wide banner shows, dismisses per id, reopens only for a new id", async ({ page }) => {
  const wide = (id, header) => ({
    id, system: "subway", header, description: null, effect: "UNKNOWN_EFFECT", cause: "UNKNOWN_CAUSE",
    routes: [], stops: [], starts_at: fx.FROZEN_S - 600, ends_at: null,
  });
  const ctx = await boot(page, (c) => {
    c.overrides.alerts = (route) =>
      json(route, { fetched_at: fx.FROZEN_S, alerts: [wide("wide-1", "Systemwide: reduced service")] });
  });
  await waitForReady(page);

  const banner = page.locator("#alert-banner");
  await expect(banner).toContainText("Systemwide: reduced service");

  // Dismiss hides it (empties the banner element).
  await banner.locator("#alert-banner-dismiss").click();
  await expect(banner).toBeEmpty();

  // A later poll re-showing the SAME id must not reopen it (loadAlerts() is what the
  // 60s interval calls; invoking it directly avoids a long fake-clock advance).
  await page.evaluate(() => loadAlerts());
  await expect(banner).toBeEmpty();

  // A poll carrying a NEW id reopens the banner with the new header only; the
  // dismissed id stays hidden.
  ctx.overrides.alerts = (route) =>
    json(route, {
      fetched_at: fx.FROZEN_S,
      alerts: [wide("wide-1", "Systemwide: reduced service"), wide("wide-2", "Systemwide: new incident")],
    });
  await page.evaluate(() => loadAlerts());
  await expect(banner).toContainText("Systemwide: new incident");
  await expect(banner).not.toContainText("reduced service");
});

test("12. cold start: station markers appear without a reload once 503s heal", async ({ page }) => {
  // First two /api/subway-stops requests return the backend's warming 503; the
  // third serves the normal fixture, simulating a static-GTFS warmup finishing
  // after page load. The frozen clock makes the retry backoff deterministic:
  // retryUntil schedules via setTimeout, which only fires on clock.runFor.
  let stopRequests = 0;
  await boot(page, (ctx) => {
    ctx.overrides.subwayStops = (route) => {
      stopRequests += 1;
      if (stopRequests <= 2) return json(route, { detail: "Static subway GTFS is still loading." }, 503);
      return json(route, fx.subwayStops());
    };
  });

  // Live-data markers arrive normally; the subway station dots do not (attempt 1 hit a 503).
  await expect(busMarkers(page)).toHaveCount(2);
  await expect
    .poll(() => page.evaluate(() => stationLayer.getLayers().length))
    .toBe(0);

  // Read the retry base from the app so this test tracks the constant instead of
  // hardcoding the backoff. Attempt 2 fires after baseMs (503 again), attempt 3
  // after 2x baseMs (200): the dots appear with NO reload.
  const baseMs = await page.evaluate(() => STATIC_RETRY_BASE_MS);
  await advance(page, baseMs); // attempt 2: still 503
  await expect
    .poll(() => page.evaluate(() => stationLayer.getLayers().length))
    .toBe(0);
  await advance(page, baseMs * 2); // attempt 3: fixture lands
  await expect
    .poll(() => page.evaluate(() => stationLayer.getLayers().length))
    .toBe(2);
  expect(stopRequests).toBe(3); // exactly one request per attempt, then the loader stopped
});

// Wait until the PATH static loaders (stations, route lines + name/color
// tables) and the first /api/path poll have all landed. PATH loads
// independently of waitForReady's layers, so PATH tests wait on its own state.
async function waitForPathReady(page) {
  await expect(pathMarkers(page)).toHaveCount(2);
  await page.waitForFunction(
    () =>
      typeof pathStations !== "undefined" &&
      pathStations.getLayers().length === 2 &&
      pathRouteLines.getLayers().length === 4 && // 2 routes x 2 direction polylines
      pathRouteNames.size === 2,
  );
  // And every boot poll landed, the tail that refreshes an open station popup included, as
  // waitForReady ends: smoke 14 counts its PATH station's arrivals fetches after this.
  await settle(page);
}

test("13. PATH boot: lines, stations and trains render; the toggle hides all three layers", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);
  await waitForPathReady(page);
  expect(ctx.leaks).toEqual([]); // the four PATH endpoints are all mocked locally

  const status = page.locator("#status");
  await expect(feedCount(page, "path")).toHaveText("2");
  await expect(status).not.toHaveClass(/error/);

  const layerState = () =>
    page.evaluate(() => ({
      lines: map.hasLayer(pathRouteLines),
      stations: map.hasLayer(pathStations),
      trains: map.hasLayer(pathTrains),
    }));
  expect(await layerState()).toEqual({ lines: true, stations: true, trains: true });

  await page.locator("#toggle-path").click();
  await expect(pathMarkers(page)).toHaveCount(0);
  expect(await layerState()).toEqual({ lines: false, stations: false, trains: false });
  // Other modes are untouched by the PATH toggle.
  await expect(trainMarkers(page)).toHaveCount(2);
  await expect(railroadMarkers(page)).toHaveCount(2);

  await page.locator("#toggle-path").click();
  await expect(pathMarkers(page)).toHaveCount(2);
  expect(await layerState()).toEqual({ lines: true, stations: true, trains: true });
});

test("14. PATH station popup: bucketed arrivals in order, ticking without refetching", async ({ page }) => {
  // Seed alerts whose selectors would match this station if PATH ever joined
  // the alerts store: one under a hypothetical PATH system tag, and one whose
  // subway stop id collides with the PATH station's numeric id. Without seeded
  // matching data the no-alert-block assertion below would be vacuous (an
  // empty alerts index can never render a block regardless of the render).
  const alertsFixture = {
    fetched_at: fx.FROZEN_S,
    alerts: [
      { id: "path-1", system: "PATH", header: "PATH alert must never render", description: null,
        effect: "UNKNOWN_EFFECT", cause: "UNKNOWN_CAUSE", routes: ["862", "859"], stops: ["26734"],
        starts_at: fx.FROZEN_S - 600, ends_at: null },
      { id: "sub-collide", system: "subway", header: "Colliding subway stop id must not leak", description: null,
        effect: "UNKNOWN_EFFECT", cause: "UNKNOWN_CAUSE", routes: ["859"], stops: ["26734"],
        starts_at: fx.FROZEN_S - 600, ends_at: null },
    ],
  };
  const ctx = await boot(page, (c) => {
    c.overrides.alerts = (route) => json(route, alertsFixture);
  });
  await waitForPathReady(page);
  // The alerts must be indexed BEFORE the popup renders, or the absence
  // assertions pass trivially against a not-yet-loaded store.
  await page.waitForFunction(
    () => typeof alertsIndex !== "undefined" && alertsIndex.byStop.has("PATH|26734"),
  );

  // Open World Trade Center (first PATH station in the fixture).
  await page.evaluate(() => pathStations.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("World Trade Center");
  await expect(popup(page)).toContainText("To New York");
  await expect(popup(page)).toContainText("To New Jersey");
  await expect(popup(page)).toContainText("2 min"); // the +90s To New York arrival
  await expect(popup(page)).toContainText("5 min"); // the +300s To New Jersey arrival
  expect(ctx.counts.pathArrivals).toBe(1);

  // Buckets render in the fixed order regardless of the fixture's key order
  // (the fixture lists To New Jersey first), with the rider-facing route name.
  const html = await popup(page).innerHTML();
  expect(html.indexOf("To New York")).toBeGreaterThanOrEqual(0);
  expect(html.indexOf("To New York")).toBeLessThan(html.indexOf("To New Jersey"));
  await expect(popup(page)).toContainText("Hoboken - 33rd");
  // PATH has no alerts feed, so no alert block may prepend even though the
  // store now holds alerts that WOULD match this station under a PATH system
  // tag or a colliding subway stop id. This fails if a PATH render ever grows
  // a stationAlertsBlock join.
  expect(html).not.toContain("alert-block");
  expect(html).not.toContain("PATH alert must never render");
  expect(html).not.toContain("Colliding subway stop id must not leak");

  // The shared 1s tick repaints from the cached body: +90s -> +89s crosses the
  // rounding boundary (2 min -> 1 min) with no new fetch.
  await advance(page, 1_000);
  await expect(popup(page)).toContainText("1 min");
  expect(ctx.counts.pathArrivals).toBe(1);
});

test("15. PATH cold start: dots and lines appear without a reload once 503s heal", async ({ page }) => {
  // Mirror of the subway-stops warming spec for BOTH PATH static loaders: the
  // first two requests to each return the backend's warming 503, the third
  // serves the fixture. retryUntil's setTimeout backoff fires on clock.runFor.
  const warmed = { pathStops: 0, pathRoutes: 0 };
  const warming = (key, healed) => (route) => {
    warmed[key] += 1;
    if (warmed[key] <= 2) return json(route, { detail: "Static PATH GTFS is still loading." }, 503);
    return json(route, healed());
  };
  await boot(page, (ctx) => {
    ctx.overrides.pathStops = warming("pathStops", () => fx.pathStops());
    ctx.overrides.pathRoutes = warming("pathRoutes", () => fx.pathRoutes());
  });

  // Live PATH trains arrive normally; the static dots and lines do not (503s).
  await expect(pathMarkers(page)).toHaveCount(2);
  const layerCounts = () =>
    page.evaluate(() => ({
      stations: pathStations.getLayers().length,
      lines: pathRouteLines.getLayers().length,
    }));
  await expect.poll(layerCounts).toEqual({ stations: 0, lines: 0 });

  const baseMs = await page.evaluate(() => STATIC_RETRY_BASE_MS);
  await advance(page, baseMs); // attempt 2: still 503
  await expect.poll(layerCounts).toEqual({ stations: 0, lines: 0 });
  await advance(page, baseMs * 2); // attempt 3: fixtures land
  await expect.poll(layerCounts).toEqual({ stations: 2, lines: 4 });
  expect(warmed).toEqual({ pathStops: 3, pathRoutes: 3 }); // one request per attempt, then stopped
});

test("16. PATH identity: markers persist across polls, an advance glides, popups survive", async ({ page }) => {
  // 13c rebuilt this layer wholesale every poll because only unstable bridge
  // hashes existed; 13d's backend serves a stable `id`, so this test pins the
  // INVERSION: the same DOM nodes survive the next poll, an anchored advance
  // GLIDES along the route polyline instead of teleporting or churning, an
  // open popup lives through the poll, and the anchorless train stays placed.
  const pageErrors = [];
  const ctx = await boot(page);
  page.on("pageerror", (err) => pageErrors.push(String(err)));
  await waitForPathReady(page);

  // Tag the current marker DOM nodes so reuse (not rebuild) is observable.
  await page.evaluate(() => {
    for (const el of document.querySelectorAll(".path-marker")) el.dataset.original = "1";
  });
  // Open the anchorless WTC train's popup; it must survive the next poll.
  await page.evaluate(() => {
    pathTrainRecords.get("p-1").marker.openPopup();
  });
  await expect(popup(page)).toContainText("scheduled position (no GPS)");

  // Next poll: p-2 advanced Newark -> WTC with the matcher's anchor pair;
  // p-1 unchanged (still anchorless).
  ctx.overrides.path = (route, fixtures) => json(route, fixtures.pathAdvanced());
  await advance(page, 15_000);

  // No add/remove churn: same count, every original DOM node still present.
  await expect(pathMarkers(page)).toHaveCount(2);
  expect(
    await page.evaluate(() => document.querySelectorAll('.path-marker[data-original="1"]').length),
  ).toBe(2);
  // The popup survived the poll (in 13c popups died every poll by design).
  expect(await page.evaluate(() => pathTrainRecords.get("p-1").marker.isPopupOpen())).toBe(true);

  const latLng = (id) =>
    page.evaluate((trainId) => {
      const pos = pathTrainRecords.get(trainId).marker.getLatLng();
      return [pos.lat, pos.lng];
    }, id);

  // The anchored train sits strictly between Newark and WTC right after the
  // poll (f = 0.25 of its 60s segment)...
  const between = ([lat, lng]) =>
    lat > 40.71271 && lat < 40.73454 && lng > -74.16375 && lng < -74.01193;
  const before = await latLng("p-2");
  expect(between(before)).toBe(true);

  // ...and keeps moving as the fake clock advances (animateTrains runs on
  // rAF, which page.clock drives). At the glide midpoint (+30s, f = 0.5) the
  // 862 POLYLINE position is still on the long western segment (lat ~40.734),
  // while the straight chord's midpoint would be at lat ~40.723: asserting
  // lat stays high proves the marker follows the route geometry admitted by
  // the PATH slice cap, not the chord.
  await advance(page, 15_000);
  const mid = await latLng("p-2");
  expect(between(mid)).toBe(true);
  expect(mid[1]).toBeGreaterThan(before[1]); // progressing east toward WTC
  expect(mid[0]).toBeGreaterThan(40.73); // on the polyline, not the chord

  // The anchorless train never moved: placed exactly at its station.
  expect(await latLng("p-1")).toEqual([40.71271, -74.01193]);
  expect(pageErrors).toEqual([]);
});


test("17. PATH click targets: the station dot opens arrivals, the diamond above it opens the train", async ({ page }) => {
  // Regression pin for the occlusion bug: every PATH train is placed at
  // exactly its station's coordinates, so before the pin-style icon offset a
  // real click on an occupied station hit the train diamond (marker pane sits
  // above the station pane) and the arrivals popup was unreachable. This test
  // clicks with the MOUSE, not openPopup(), because programmatic opening is
  // exactly what masked the bug in test 14.
  await boot(page);
  await waitForPathReady(page);

  // WTC has a train placed on it in the fixtures (p-1 shares its coords).
  // Zoom in so neighboring fixture markers cannot straddle the click point.
  // UNANIMATED, which is what this spec always relied on and never said. From where the map
  // used to open (zoom 12) the animated zoom had not finished either when the first click was
  // made, and nothing at 12 was under the click; from the City preset the map now lands on
  // (follow-up 1's ruling) the unfinished zoom put the click beside the station. The view is
  // this spec's premise, and a premise should arrive whole.
  await page.evaluate(() => {
    map.setView([40.71271, -74.01193], 14, { animate: false });
  });
  // Container-point lookups are recomputed before EACH click: opening a popup
  // auto-pans the map, so a point captured earlier goes stale and a click at
  // it lands on empty canvas.
  const stationPoint = () =>
    page.evaluate(() => {
      const p = map.latLngToContainerPoint([40.71271, -74.01193]);
      return { x: p.x, y: p.y };
    });
  const box = await page.locator("#map").boundingBox();

  // A click AT the station point lands on the dot: bucketed arrivals open.
  const first = await stationPoint();
  await page.mouse.click(box.x + first.x, box.y + first.y);
  await expect(popup(page)).toContainText("World Trade Center");
  await expect(popup(page)).toContainText("To New York");
  await expect(popup(page)).not.toContainText("scheduled position (no GPS)");

  // Close the arrivals popup first: its box opens upward over the diamond, so
  // the second click would land on the popup instead of the marker beneath.
  await page.evaluate(() => {
    map.closePopup();
  });
  await advance(page, 250); // flush Leaflet's faded-popup removal + autoPan animation

  // A click on the diamond hovering above the dot (icon box spans 4..20px
  // above the anchor) opens the train popup instead.
  const second = await stationPoint();
  await page.mouse.click(box.x + second.x, box.y + second.y - 12);
  await expect(page.locator(".leaflet-popup")).toHaveCount(1);
  await expect(popup(page)).toContainText("scheduled position (no GPS)");
  await expect(popup(page)).toContainText("To New York"); // the train's direction line
});

// Wait until the ferry static loaders (docks, route lines + name/color tables)
// and the first /api/ferry poll have all landed. Ferry loads independently of
// waitForReady's layers, so ferry tests wait on its own state.
async function waitForFerryReady(page) {
  await expect(ferryMarkers(page)).toHaveCount(3);
  await page.waitForFunction(
    () =>
      typeof ferryDocks !== "undefined" &&
      ferryDocks.getLayers().length === 2 &&
      ferryRouteLines.getLayers().length === 2 && // 2 routes x 1 modal polyline
      ferryRouteNames.size === 2,
  );
  // As waitForPathReady: smoke 19 counts its ferry dock's arrivals fetches after this.
  await settle(page);
}

test("18. Ferry boot: lines, docks and boats render; the toggle hides all three layers", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);
  await waitForFerryReady(page);
  expect(ctx.leaks).toEqual([]); // the four ferry endpoints are all mocked locally

  const status = page.locator("#status");
  await expect(feedCount(page, "ferry")).toHaveText("3");
  await expect(status).not.toHaveClass(/error/);

  const layerState = () =>
    page.evaluate(() => ({
      lines: map.hasLayer(ferryRouteLines),
      docks: map.hasLayer(ferryDocks),
      boats: map.hasLayer(ferryBoats),
    }));
  expect(await layerState()).toEqual({ lines: true, docks: true, boats: true });

  await page.locator("#toggle-ferry").click();
  await expect(ferryMarkers(page)).toHaveCount(0);
  expect(await layerState()).toEqual({ lines: false, docks: false, boats: false });
  // Other modes are untouched by the ferry toggle.
  await expect(busMarkers(page)).toHaveCount(2);

  await page.locator("#toggle-ferry").click();
  await expect(ferryMarkers(page)).toHaveCount(3);
  expect(await layerState()).toEqual({ lines: true, docks: true, boats: true });
});

test("19. Ferry dock popup: route buckets, a dwelling boat shown departing, wheelchair marker, ticking", async ({ page }) => {
  const ctx = await boot(page);
  await waitForFerryReady(page);

  // Open Wall St/Pier 11 (first dock in the fixture, accessible, two route buckets).
  await page.evaluate(() => ferryDocks.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("Wall St/Pier 11");
  await expect(popup(page)).toContainText("NYC Ferry");
  await expect(popup(page)).toContainText("East River");
  await expect(popup(page)).toContainText("South Brooklyn");
  // East River boat arrives in +90s ("2 min"); the South Brooklyn boat is dwelling
  // (arrival 30s past, departure +90s ahead), so its row reads "departs 2 min".
  await expect(popup(page)).toContainText("departs 2 min");
  expect(ctx.counts.ferryArrivals).toBe(1);

  const html = await popup(page).innerHTML();
  // Buckets are alphabetical and the accessible dock shows the marker. Ferry alert
  // rendering (dock stop-scoped, boat route-scoped) has its own test below.
  expect(html.indexOf("East River")).toBeLessThan(html.indexOf("South Brooklyn"));
  expect(html).toContain("popup-access");

  // The shared 1s tick repaints from the cached body with no new fetch: the
  // arriving row crosses +90s -> +89s (2 min -> 1 min).
  await advance(page, 1_000);
  await expect(popup(page)).toContainText("1 min");
  expect(ctx.counts.ferryArrivals).toBe(1);
});

test("20. Ferry boats: STOPPED_AT renders docked, a null-route boat reads Unassigned and shows knots under way", async ({ page }) => {
  await boot(page);
  await waitForFerryReady(page);

  // Status-aware rendering: H2 is STOPPED_AT -> ferry-docked (dimmed); H1 is under
  // way -> ferry-active. This is the current_status field earning its passage.
  const classes = await page.evaluate(() => ({
    h2: ferryBoatRecords.get("H2").marker.getElement().className,
    h1: ferryBoatRecords.get("H1").marker.getElement().className,
  }));
  expect(classes.h2).toContain("ferry-docked");
  expect(classes.h1).toContain("ferry-active");
  // The dimming itself, pinned numerically. C2 moved it off the css class onto the
  // marker opacity (an inline opacity written for staleness would have overridden a
  // class rule and un-dimmed every docked boat), so the class alone no longer proves
  // a docked boat looks docked.
  const opacity = await page.evaluate(() => ({
    h2: ferryBoatRecords.get("H2").marker.options.opacity,
    h1: ferryBoatRecords.get("H1").marker.options.opacity,
  }));
  expect(opacity.h2).toBeCloseTo(0.55);
  expect(opacity.h1).toBe(1);

  // The null-route boat (H3) is kept on the map (14b deliberately) and reads
  // "Unassigned"; under way at 4.0 m/s it shows its speed in knots (H4): 7.8 kn.
  await page.evaluate(() => ferryBoatRecords.get("H3").marker.openPopup());
  await expect(popup(page)).toContainText("Unassigned");
  await expect(popup(page)).toContainText("Boat H099");
  await expect(popup(page)).toContainText("Under way");
  await expect(popup(page)).toContainText("7.8 kn");
  const h3Html = await popup(page).innerHTML();
  expect(h3Html).not.toContain("4.0"); // the raw m/s value is never surfaced

  // The docked boat (H2, STOPPED_AT) shows no speed: dock jitter is noise, not
  // motion. Read H2's own popup element directly rather than the shared
  // .leaflet-popup-content locator: opening a second popup under the frozen clock
  // leaves the first one's fade-out node briefly in the DOM.
  const h2Html = await page.evaluate(() => {
    const rec = ferryBoatRecords.get("H2");
    rec.marker.openPopup();
    return rec.marker.getPopup().getElement().querySelector(".leaflet-popup-content").innerHTML;
  });
  expect(h2Html).toContain("At dock");
  expect(h2Html).not.toContain("kn");
});

test("21. Ferry boats: a boat moves between polls without remove/add churn (id-keyed)", async ({ page }) => {
  const ctx = await boot(page);
  await waitForFerryReady(page);

  // Tag the current boat DOM nodes so reuse (not rebuild) is observable.
  await page.evaluate(() => {
    for (const el of document.querySelectorAll(".ferry-marker")) el.dataset.original = "1";
  });
  const before = await page.evaluate(() => {
    const p = ferryBoatRecords.get("H1").marker.getLatLng();
    return [p.lat, p.lng];
  });

  // Next poll: H1 moved to a new GPS position; H2/H3 unchanged.
  ctx.overrides.ferry = (route, fixtures) => json(route, fixtures.ferryMoved());
  await advance(page, 15_000);

  // H1's SAME marker moved to the reported position (railroad GPS precedent). WAITED FOR, then
  // read, and first: the read was once straight after the clock call, and the clock call returned
  // before the poll it fired was applied (the flake list's smoke 21 row, C2c2's shape). First,
  // because the reuse count below reads 3 whether or not the poll has landed, so it only means
  // something once the move has been seen.
  const h1 = () =>
    page.evaluate(() => {
      const p = ferryBoatRecords.get("H1").marker.getLatLng();
      return [p.lat, p.lng];
    });
  await expect.poll(h1).toEqual([40.708, -73.985]);
  // No add/remove churn: same count, every original DOM node still present.
  await expect(ferryMarkers(page)).toHaveCount(3);
  expect(
    await page.evaluate(() => document.querySelectorAll('.ferry-marker[data-original="1"]').length),
  ).toBe(3);
  const after = await h1();
  expect(after).toEqual([40.708, -73.985]);
  expect(after[0]).not.toEqual(before[0]);
});

test("22. Ferry poll split: an empty 200 clears boats, a 502 keeps last-known", async ({ page }) => {
  const ctx = await boot(page);
  await waitForFerryReady(page);
  const status = page.locator("#status");

  // A 502 (transient failure) keeps the last-known boats and surfaces the error,
  // exactly like the other feeds.
  ctx.overrides.ferry = (route) =>
    json(route, { detail: "Upstream NYC Ferry feed error (HTTP 502)" }, 502);
  await advance(page, 15_000);
  await expect(ferryMarkers(page)).toHaveCount(3); // failure retains last-known
  // The source and the status, never the 502's detail (H6's residue; test 37).
  await expect(status).toContainText("ferries: feed unavailable (HTTP 502)");
  await expect(status).toHaveClass(/error/);

  // A successful EMPTY poll (the boats went home) clears them IMMEDIATELY: the one
  // deliberate divergence from the other feeds' transient-blip grace, mirroring
  // 14b's server-side empty-replaces / failure-retains split. No stale window walk.
  ctx.overrides.ferry = (route, fixtures) => json(route, fixtures.ferryEnvelope([], fx.FROZEN_S + 60));
  await advance(page, 15_000);
  await expect(ferryMarkers(page)).toHaveCount(0); // empty-success replaces
  await expect(feedCount(page, "ferry")).toHaveText("0");
});

test("23. Ferry cold start: docks and lines appear without a reload once 503s heal", async ({ page }) => {
  // Mirror of the PATH cold-start spec for BOTH ferry static loaders: the first
  // two requests to each return the backend's warming 503, the third serves the
  // fixture. retryUntil's setTimeout backoff fires on clock.runFor.
  const warmed = { ferryStops: 0, ferryRoutes: 0 };
  const warming = (key, healed) => (route) => {
    warmed[key] += 1;
    if (warmed[key] <= 2) return json(route, { detail: "Static NYC Ferry GTFS is still loading." }, 503);
    return json(route, healed());
  };
  await boot(page, (ctx) => {
    ctx.overrides.ferryStops = warming("ferryStops", () => fx.ferryStops());
    ctx.overrides.ferryRoutes = warming("ferryRoutes", () => fx.ferryRoutes());
  });

  // Live boats arrive normally; the static docks and lines do not (503s).
  await expect(ferryMarkers(page)).toHaveCount(3);
  const layerCounts = () =>
    page.evaluate(() => ({
      docks: ferryDocks.getLayers().length,
      lines: ferryRouteLines.getLayers().length,
    }));
  await expect.poll(layerCounts).toEqual({ docks: 0, lines: 0 });

  const baseMs = await page.evaluate(() => STATIC_RETRY_BASE_MS);
  await advance(page, baseMs); // attempt 2: still 503
  await expect.poll(layerCounts).toEqual({ docks: 0, lines: 0 });
  await advance(page, baseMs * 2); // attempt 3: fixtures land
  await expect.poll(layerCounts).toEqual({ docks: 2, lines: 2 });
  expect(warmed).toEqual({ ferryStops: 3, ferryRoutes: 3 }); // one request per attempt, then stopped
});

test("24. Ferry boat that docks mid-session re-icons and refreshes its held-open popup", async ({ page }) => {
  // The cross-poll update path: a boat that changes status between polls must
  // re-icon (ferry-active -> ferry-docked), and a popup a rider left open must
  // re-render from the boat's newest status. Neither is exercised by the move-only
  // fixture pair (ferry -> ferryMoved hold every status constant), so a regression
  // dropping the setIcon or getPopup().update() call would otherwise pass green.
  const ctx = await boot(page);
  await waitForFerryReady(page);

  // H1 is under way; open its popup and confirm the live status text and active icon.
  await page.evaluate(() => ferryBoatRecords.get("H1").marker.openPopup());
  await expect(popup(page)).toContainText("Under way");
  const classOf = (id) =>
    page.evaluate((bid) => ferryBoatRecords.get(bid).marker.getElement().className, id);
  expect(await classOf("H1")).toContain("ferry-active");

  // Next poll: H1 has docked (IN_TRANSIT_TO -> STOPPED_AT), H2/H3 unchanged.
  ctx.overrides.ferry = (route, fixtures) => json(route, fixtures.ferryDocked());
  await advance(page, 15_000);

  // The SAME marker re-iconed to the docked state...
  await page.waitForFunction(() =>
    ferryBoatRecords.get("H1").marker.getElement().className.includes("ferry-docked"),
  );
  // ...and the popup the rider left open re-rendered to the new status with no reopen
  // (ferryBoatPopup reads record.latest, refreshed via getPopup().update()).
  await expect(popup(page)).toContainText("At dock");
});

test("25. Ferry boat color self-heals once routes load after the boat is first seen", async ({ page }) => {
  // The cold-load color race: the small live-boats payload can resolve before
  // /api/ferry-routes (a backend cold start, or just losing the race), so a boat is
  // first seen while ferryRouteColors is still empty and is created with the neutral
  // fallback. It must recolor itself on the first poll after the routes land, NOT
  // stay gray forever. The re-icon guard keys on the RESOLVED color precisely for
  // this: the boat's route_id never changes across these polls, only the color the
  // now-loaded routes table resolves it to. Serve ferry-routes a warming 503 twice,
  // then heal, while live boats poll normally throughout.
  let routeCalls = 0;
  const ctx = await boot(page, (c) => {
    c.overrides.ferryRoutes = (route) => {
      routeCalls += 1;
      if (routeCalls <= 2) return json(route, { detail: "Static NYC Ferry GTFS is still loading." }, 503);
      return json(route, fx.ferryRoutes());
    };
  });

  // Boats render before the routes: H1 (route ER) wears the neutral fallback color.
  await expect(ferryMarkers(page)).toHaveCount(3);
  /* THE DRAWN FILL, NOT THE MARKUP, and MR4 is why. The boat used to be a <rect fill="...">
     and is now a hull <path style="fill: ...; stroke: var(--paper)">, so this reads the
     COMPUTED fill: a value the browser rejected is still in the markup for a markup read to
     find, and this spec is about the colour the boat is DRAWN in healing itself once the routes
     land. Computed style answers what the rider sees. The hexes are in the comments;
     getComputedStyle serves rgb. */
  const fillOf = (id) =>
    page.evaluate(
      (bid) =>
        getComputedStyle(
          ferryBoatRecords.get(bid).marker.getElement().querySelector("path"),
        ).fill,
      id,
    );
  await expect.poll(() => fillOf("H1")).toBe("rgb(120, 144, 156)"); // #78909c, routes not loaded

  // Let the ferry-routes retry backoff heal exactly as the cold-start spec (test 23)
  // does: attempt 2 at +base (still 503), attempt 3 at +2*base serves the fixture.
  // Separate advance calls, each settled on the page (clock.js), so each attempt's 503 has been
  // handled, and the next attempt armed, before the clock moves on.
  const baseMs = await page.evaluate(() => STATIC_RETRY_BASE_MS);
  await advance(page, baseMs); // attempt 2: still 503
  await advance(page, baseMs * 2); // attempt 3: routes fixture lands
  await page.waitForFunction(() => ferryRouteColors.has("ER"));
  await advance(page, 15_000); // next ferry poll re-icons H1 with the now-known color

  // Same boat, same route_id "ER" the whole time, but it recolored to the real ER
  // color: the guard keyed on the resolved color, not the unchanged id.
  await expect.poll(() => fillOf("H1")).toBe("rgb(0, 131, 156)"); // #00839c ER, self-healed
  expect(routeCalls).toBe(3); // two 503s then one healed load, then the loader stopped
});

test("26. Ferry alerts: a dock joins stop AND its served-route alerts; a boat joins by route", async ({ page }) => {
  // /api/alerts carries a STOP-scoped ferry alert (dock 18) and a ROUTE-scoped one
  // (route ER). Ferries join the shared alert pipeline: a dock renders the UNION of
  // its stop-scoped alerts and the route-scoped alerts for every route serving it
  // (H5, from the routes-per-station index on the stop); a boat renders its own
  // route's alerts.
  const ctx = await boot(page, (c) => {
    c.overrides.alerts = (route, fixtures) => json(route, fixtures.ferryAlerts());
  });
  await waitForFerryReady(page);
  // Index the alerts before opening popups, or the assertions race a not-yet-loaded
  // store (the popups render from alertsIndex as of open time).
  await page.waitForFunction(
    () =>
      typeof alertsIndex !== "undefined" &&
      alertsIndex.byStop.has("ferry|18") &&
      alertsIndex.byRoute.has("ferry|ER") &&
      alertsIndex.byRoute.has("ferry|SV"),
  );

  // Dock 18 (Wall St/Pier 11) is served by ER, SB, and SV (its routes-per-station
  // list), so BOTH the stop-scoped alert AND the route-scoped alerts for its routes
  // render here (H5, the acceptance test: this used to be a deliberate scope limit).
  // The SV alert is the load-bearing one: SV has no boat or arrival in the fixtures,
  // so it can reach the dock ONLY through the static routes-per-station index, which
  // proves the join is NOT reading the arrivals' route ids.
  await page.evaluate(() => ferryDocks.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("Wall St/Pier 11 landing closed");
  await expect(popup(page)).toContainText("East River route reroute");
  await expect(popup(page)).toContainText("Soundview route suspended"); // static-only route
  const dockHtml = await popup(page).innerHTML();
  expect(dockHtml).toContain("alert-block");

  // Close the dock popup before opening a boat popup. A real boat-marker click fires
  // the map's closePopupOnClick; the programmatic openPopup below does not, so without
  // this both popups stay open and the popup locator would match two elements. The
  // clock flush clears Leaflet's fade-out removal so the closed popup leaves the DOM.
  await page.evaluate(() => map.closePopup());
  await advance(page, 250);

  // Boat H1 is on route ER: its popup renders the ROUTE-scoped alert...
  await page.evaluate(() => ferryBoatRecords.get("H1").marker.openPopup());
  await expect(page.locator(".leaflet-popup")).toHaveCount(1);
  await expect(popup(page)).toContainText("East River route reroute");
  const boatHtml = await popup(page).innerHTML();
  expect(boatHtml).toContain("alert-block");
  // ...and neither the stop-scoped dock alert nor a different route's alert (SV)
  // leaks onto the boat: a boat joins by its own route only.
  expect(boatHtml).not.toContain("Wall St/Pier 11 landing closed");
  expect(boatHtml).not.toContain("Soundview route suspended");

  // A null-route boat (H3) matches no route alert, so no block at all.
  await page.evaluate(() => map.closePopup());
  await advance(page, 250);
  await page.evaluate(() => ferryBoatRecords.get("H3").marker.openPopup());
  await expect(page.locator(".leaflet-popup")).toHaveCount(1);
  const nullBoatHtml = await popup(page).innerHTML();
  expect(nullBoatHtml).not.toContain("alert-block");
});

test("27. alerts: a route-scoped alert reaches a station it serves with no imminent train (H5)", async ({ page }) => {
  // Times Sq (127) serves routes 1/2/3 (its routes-per-station list), but the
  // arrivals fixture only has imminent 1 and 2 trains. A route-scoped alert on
  // route "3" must still surface: this is the case the static routes-per-station
  // join closes (before H5, a route with no imminent train dropped out). A route
  // "Z" alert that does NOT serve the station must NOT appear.
  const alertsFixture = {
    fetched_at: fx.FROZEN_S,
    alerts: [
      { id: "route-3", system: "subway", header: "[3] suspended overnight", description: null,
        effect: "NO_SERVICE", cause: "MAINTENANCE", routes: ["3"], stops: [],
        starts_at: fx.FROZEN_S - 600, ends_at: null },
      { id: "route-Z", system: "subway", header: "[Z] alert not serving Times Sq", description: null,
        effect: "DETOUR", cause: "CONSTRUCTION", routes: ["Z"], stops: [],
        starts_at: fx.FROZEN_S - 600, ends_at: null },
    ],
  };
  await boot(page, (ctx) => {
    ctx.overrides.alerts = (route) => json(route, alertsFixture);
  });
  await waitForReady(page);
  await page.waitForFunction(
    () => typeof alertsIndex !== "undefined" && alertsIndex.byRoute.has("subway|3"),
  );

  await page.evaluate(() => stationLayer.getLayers()[0].openPopup()); // Times Sq (id 127)
  // Route 3 serves the station (static index) even with no imminent 3 train: shown.
  await expect(popup(page)).toContainText("[3] suspended overnight");
  // Route Z does not serve this station: absent.
  await expect(popup(page)).not.toContainText("[Z] alert not serving Times Sq");
});

test("28. honest freshness: a backend cache 200s old on first load reads stale, countdowns unshifted (R1)", async ({ page }) => {
  // THE AUDIT SCENARIO end-to-end. The first poll hits a backend whose cache is
  // already 200s old: served_at is FROZEN_S (the response was just built) but
  // fetched_at is FROZEN_S - 200 (the last successful upstream poll). Before R1 the
  // frontend calibrated its clock off fetched_at, which (a) made the poll-age term
  // read ~zero so stale looked fresh, and (b) shifted every countdown by 200s.
  //
  // ALL FIVE vehicle feeds are served stale, not just buses: minClockOffset is the
  // MINIMUM offset across the feeds, so a single fresh feed would pin it to ~0 and
  // make the countdown assertion pass regardless of which timestamp calibration used.
  // With every feed 200s stale, the old fetched_at calibration would drive
  // minClockOffset to 200 and shift the asserted subway countdown to "5 min"; only
  // the served_at calibration keeps it "2 min".
  const stale = (data, key) => ({
    fetched_at: fx.FROZEN_S - 200, feed_timestamp: fx.FROZEN_S - 205, served_at: fx.FROZEN_S, [key]: data,
  });
  await boot(page, (c) => {
    c.overrides.buses = (route) => json(route, stale(fx.buses().data, "data"));
    c.overrides.subways = (route) => json(route, stale(fx.subways().data, "data"));
    c.overrides.railroads = (route) => json(route, stale(fx.railroads().data, "data"));
    c.overrides.path = (route) => json(route, stale(fx.path().trains, "trains"));
    c.overrides.ferry = (route) => json(route, stale(fx.ferry().boats, "boats"));
  });
  await waitForReady(page);

  const status = page.locator("#status");
  // (a) fixed: the 200s server cache age (served_at - fetched_at) is surfaced
  // immediately on the first load and takes the error styling ("trains" is the
  // subway source's status-line label).
  await expect(status).toContainText("trains: as of 3m ago");
  await expect(status).toHaveClass(/error/);

  // (b) fixed: calibrating off served_at keeps minClockOffset ~0, so the subway
  // countdown is UNSHIFTED. Times Sq's first Northbound arrival is at +90s, which
  // must still read "2 min" (the old 200s clock shift would have made it "5 min").
  await page.evaluate(() => stationLayer.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("Times Sq-42 St");
  await expect(popup(page)).toContainText("2 min");
});

test("29. honest freshness: /api/alerts keeps 200ing a FROZEN fetched_at and the banner marker appears (C1)", async ({ page }) => {
  // C1 REPLACED THIS SPEC, WHICH TESTED THE WRONG SHAPE. It used to stub /api/alerts
  // returning 502, but that response is essentially unreachable in production: the
  // backend swallows alert-poll failures and keeps serving its last-known index, so
  // once the index has ever filled the endpoint answers 200 forever (a 502 surfaces
  // only while the index has NEVER filled). The old spec therefore proved the marker
  // fires for a case riders do not hit, and passed while the real outage went
  // undisclosed.
  //
  // The TRUE shape, and the audit finding: the feeds are down, the backend keeps
  // 200ing, each response carries a NEW served_at (stamped at response build) and the
  // SAME fetched_at (the last poll that decoded). Under R1 the marker keyed on
  // served_at, which advanced every poll, so it could never fire. It now keys on
  // fetched_at.
  const polledAt = fx.FROZEN_S; // the last poll that decoded; frozen from here on
  const ctx = await boot(page, (c) => {
    c.overrides.alerts = (route) =>
      json(route, { fetched_at: polledAt, served_at: polledAt, alerts: [] });
  });
  await waitForReady(page);
  // Drive the first alerts poll and wait for its fetched_at to register (the boot
  // poll is fire-and-forget), so the outage has a baseline.
  await page.evaluate(() => loadAlerts());
  await page.waitForFunction(
    () => typeof alertsFetchedAt !== "undefined" && alertsFetchedAt !== null,
  );

  const banner = page.locator("#alert-banner");
  await expect(banner).toBeEmpty(); // fresh, no alerts, no marker

  // The alert feeds go down. The endpoint still answers 200 and still says the index
  // is fine; only fetched_at gives it away by not moving. served_at ADVANCES with the
  // clock here, which is what defeated the old signal.
  await jump(page, 310_000);
  ctx.overrides.alerts = (route) =>
    json(route, { fetched_at: polledAt, served_at: polledAt + 310, alerts: [] });
  await page.evaluate(() => loadAlerts()); // a SUCCESSFUL 200 carrying stale data
  await page.evaluate(() => tickAlertBanner());
  await expect(banner).toContainText("alerts may be out of date");
});

test("29a. a FAILING alerts poll is swallowed and tickAlertBanner still paints the marker (C1)", async ({ page }) => {
  // REVIEW FIX. Replacing the old spec 29 removed the only end-to-end coverage of two
  // things it happened to exercise: loadAlerts' `if (!res.ok) return` swallow, and
  // tickAlertBanner painting the marker while polls are FAILING (loadAlerts re-renders
  // only on success, so on a dead feed the 15s tick is the only thing that can paint).
  // The new spec 29 covers the honest 200-with-frozen-fetched_at shape and needed to,
  // but a non-200 is still reachable: it is exactly what /api/alerts serves while the
  // index has NEVER filled, which the backend's never-filled guard preserves. So both
  // shapes need a spec, not one or the other.
  const polledAt = fx.FROZEN_S;
  const ctx = await boot(page, (c) => {
    c.overrides.alerts = (route) =>
      json(route, { fetched_at: polledAt, served_at: polledAt, alerts: [] });
  });
  await waitForReady(page);
  await page.evaluate(() => loadAlerts());
  await page.waitForFunction(
    () => typeof alertsFetchedAt !== "undefined" && alertsFetchedAt !== null,
  );

  const banner = page.locator("#alert-banner");
  await expect(banner).toBeEmpty();

  // Now the endpoint fails outright rather than serving a stale 200.
  ctx.overrides.alerts = (route) =>
    json(route, { detail: "Alerts upstream error (HTTP 502)" }, 502);
  await jump(page, 310_000);
  await page.evaluate(() => loadAlerts()); // swallowed: keeps the last-known timestamp
  // The swallow must not have reset the timestamp forward, and must not have thrown:
  // the recorded fetched_at is still the last SUCCESSFUL poll's.
  expect(await page.evaluate(() => alertsFetchedAt)).toBe(polledAt);
  // loadAlerts did not re-render (it returned early), so only the tick can paint here.
  await page.evaluate(() => tickAlertBanner());
  await expect(banner).toContainText("alerts may be out of date");
});

test("29b. an agency-wide alert reworded under the same id updates the banner text (C1)", async ({ page }) => {
  // The banner skips rebuilding when its dedup key is unchanged, and the key used to
  // be the shown ids alone. The MTA revises an ongoing incident's wording in place
  // rather than issuing a new id, so the banner kept showing superseded text forever.
  // The key now folds in a hash of the header, so a revision re-renders.
  const wide = (header) => ({
    id: "wide-1", // the SAME id throughout: that is the whole point
    system: "subway",
    header,
    description: null,
    effect: "SIGNIFICANT_DELAYS",
    cause: "MAINTENANCE",
    routes: [],
    stops: [],
    starts_at: fx.FROZEN_S - 600,
    ends_at: null,
  });
  // fetched_at is a parameter, not a constant. REVIEW FIX: both responses used to
  // carry the identical frozen fetched_at and the spec never advanced the clock, so
  // the alert age was 0 at BOTH renders and the "marker must not appear" assertion
  // below could not have failed for any implementation. The second response now
  // advances fetched_at along with the clock, which is what a healthy poll during a
  // rewording actually looks like, so the assertion has something to rule out.
  const respond = (header, polledAt) => (route) =>
    json(route, {
      fetched_at: polledAt,
      served_at: polledAt,
      alerts: [wide(header)],
    });

  const ctx = await boot(page, (c) => {
    c.overrides.alerts = respond("Systemwide: reduced service", fx.FROZEN_S);
  });
  await waitForReady(page);
  await page.evaluate(() => loadAlerts());

  const banner = page.locator("#alert-banner");
  await expect(banner).toContainText("Systemwide: reduced service");

  // Upstream revises the text under the same id, 310s later. The clock advances PAST
  // ALERTS_STALE_AFTER_S and fetched_at advances with it, because this is a healthy
  // poll and not an outage: the text must change and the marker must NOT appear. With
  // a frozen fetched_at the same elapsed time would trip the marker (spec 29), so the
  // negative assertion is now discriminating rather than decorative.
  await jump(page, 310_000);
  ctx.overrides.alerts = respond("Systemwide: reduced service on 4 lines", fx.FROZEN_S + 310);
  await page.evaluate(() => loadAlerts());
  await expect(banner).toContainText("Systemwide: reduced service on 4 lines");
  await expect(banner).not.toContainText("alerts may be out of date");
});

test("29c. a dismissed agency-wide alert REAPPEARS when its wording escalates (C1)", async ({ page }) => {
  // REVIEW FIX, and the rider-facing half of the rewording problem. The render key
  // learned to notice a reworded alert, but the DISMISSAL set still keyed on
  // system|id alone, so once a rider cleared "Delays on the 4 line" the same id later
  // reading "All subway service suspended" stayed suppressed for the rest of the
  // session. Agency-wide alerts carry no route or stop selectors, so the banner is
  // their ONLY surface: there is no popup that would have shown it instead.
  const wide = (header) => ({
    id: "wide-1",
    system: "subway",
    header,
    description: null,
    effect: "SIGNIFICANT_DELAYS",
    cause: "MAINTENANCE",
    routes: [],
    stops: [],
    starts_at: fx.FROZEN_S - 600,
    ends_at: null,
  });
  const respond = (header) => (route) =>
    json(route, { fetched_at: fx.FROZEN_S, served_at: fx.FROZEN_S, alerts: [wide(header)] });

  const ctx = await boot(page, (c) => {
    c.overrides.alerts = respond("Delays on the 4 line");
  });
  await waitForReady(page);
  await page.evaluate(() => loadAlerts());

  const banner = page.locator("#alert-banner");
  await expect(banner).toContainText("Delays on the 4 line");
  await banner.locator("#alert-banner-dismiss").click();
  await expect(banner).toBeEmpty();

  // The SAME alert re-served unchanged stays dismissed: clearing a standing incident
  // must not be undone by the next poll.
  await page.evaluate(() => loadAlerts());
  await expect(banner).toBeEmpty();

  // Now the MTA escalates the wording in place, under the same id. It must come back.
  ctx.overrides.alerts = respond("All subway service suspended");
  await page.evaluate(() => loadAlerts());
  await expect(banner).toContainText("All subway service suspended");
});

test("30. a wedged feed no longer freezes the loop: healthy feeds keep polling, the hung one times out (R2)", async ({ page }) => {
  // Wedge /api/buses so its fetch never lands. Under the OLD whole-cycle `refreshing`
  // lock this kept `refreshing === true` forever, so every later 15s tick early-
  // returned and the WHOLE map froze. With per-source inFlight only the bus feed is
  // affected; the others keep polling, and the wedged fetch is cut off by its own
  // AbortSignal.timeout (FETCH_DEADLINE_MS) instead of hanging indefinitely.
  const ctx = await boot(page);
  await waitForReady(page);
  const status = page.locator("#status");

  ctx.overrides.buses = () => new Promise(() => {}); // never fulfills -> hangs forever

  // Tick 1: buses hangs; the subway feed drops to a single train (a visible change).
  ctx.overrides.subways = (route, fixtures) =>
    json(route, fixtures.envelope(fixtures.subways().data.slice(0, 1), fx.FROZEN_S + 15));
  await rawClock(page, "30a").runFor(15_000);
  // The healthy subway feed updated (2 -> 1) even though buses is wedged: the loop
  // did NOT freeze. The bus markers stay last-known (their fetch never resolved).
  await expect(trainMarkers(page)).toHaveCount(1);
  await expect(busMarkers(page)).toHaveCount(2);
  const subwayPolls = ctx.counts.subways;

  // Tick 2: buses still wedged; subways back to two trains. The bus fetch started at
  // tick 1 now hits FETCH_DEADLINE_MS (15s) and aborts, surfacing the hung feed's
  // error (its R1 error state) in the status line while last-known markers stay put.
  ctx.overrides.subways = (route, fixtures) => json(route, fixtures.subways());
  // Every healthy +15 s poll landed before the clock moves on, waited for on the page: a healthy
  // feed still out when 30b starts would reach its own +30 s deadline inside it, and its
  // "timed out" would satisfy the assertion below on the wrong feed's behalf.
  await settleHolding(page, { sources: ["buses"], fetches: 1 });
  await rawClock(page, "30b").runFor(15_000);
  await expect(trainMarkers(page)).toHaveCount(2); // a later tick still polled the healthy feed
  await expect(status).toContainText("buses: timed out"); // the wedged feed timed out and surfaced it
  await expect(status).toHaveClass(/error/);
  await expect(busMarkers(page)).toHaveCount(2); // last-known kept, never blanked
  expect(ctx.counts.subways).toBeGreaterThan(subwayPolls); // the healthy feed kept being polled
});

test("31. a station popup whose endpoint is wedged bounds the fetch instead of hanging on Loading (R2)", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);

  // Wedge the arrivals endpoint BEFORE opening the popup so its very first fetch never
  // lands. Without a fetch deadline the popup would sit on "Loading arrivals…" forever;
  // the AbortSignal.timeout aborts the fetch at FETCH_DEADLINE_MS so the popup resolves
  // to an error. This is the NON-VACUOUS timeout assertion: revert the signal from
  // openStationArrivals and this test hangs on Loading, so it genuinely exercises the
  // R2 deadline rather than pre-existing behavior.
  ctx.overrides.subwayArrivals = () => new Promise(() => {}); // never fulfills

  await page.evaluate(() => stationLayer.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("Loading arrivals"); // pending: the fresh-open loading state

  await rawClock(page, "31").runFor(15_000); // the AbortSignal.timeout fires
  await expect(popup(page)).toContainText("Arrivals unavailable"); // bounded to an error, not wedged
  await expect(popup(page)).not.toContainText("Loading arrivals");
});

test("32. a hung BACKGROUND popup refresh is swallowed and keeps the last-known arrivals (R2)", async ({ page }) => {
  const ctx = await boot(page);
  await waitForReady(page);

  // Open the popup successfully so it holds arrivals data (a +90s Northbound train).
  await page.evaluate(() => stationLayer.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("Times Sq-42 St");
  await expect(popup(page)).toContainText("Northbound");

  // Wedge the endpoint. The 15s tick fires a BACKGROUND refresh (refresh:true) whose
  // fetch times out at FETCH_DEADLINE_MS. A background timeout is swallowed on the
  // refresh path, so the popup KEEPS its last-known arrivals rather than blanking,
  // reverting to Loading, or showing an error. (If the refresh catch dropped its
  // `if (!refresh)` guard and surfaced the timeout, the "unavailable" assertion fails.)
  ctx.overrides.subwayArrivals = () => new Promise(() => {}); // never fulfills
  await rawClock(page, "32a").runFor(15_000); // fire the +15 s poll, whose tail starts the background refresh
  // THE REFRESH STARTS WHEN THE +15 s POLLS HAVE LANDED, in real time: refreshAll's tail runs after
  // all six. So wait on the page until it is the one fetch out, started at +15 s, its deadline +30 s.
  // Without this the polls could land while 32b was already moving the clock, the refresh would
  // start late, its deadline would fall after +30 s, and the swallow below would never be reached.
  await settleHolding(page, { fetches: 1 });
  // AND THE +30 s POLL IS HELD, so its tail (another refresh, a newer request) cannot run before the
  // abort is handled: if it did, the aborted refresh would return as superseded before the
  // `if (!refresh)` guard this spec exists for.
  const nextPoll = latch();
  ctx.overrides.buses = async (route, fixtures) => {
    await nextPoll.held;
    return json(route, fixtures.buses());
  };
  await rawClock(page, "32b").runFor(15_000); // its fetch hits the deadline and aborts
  // The abort answered and handled, on the page: the held bus poll is the one fetch left.
  await settleHolding(page, { sources: ["buses"], fetches: 1 });

  await expect(popup(page)).toContainText("Times Sq-42 St"); // still the same station
  await expect(popup(page)).toContainText("Northbound"); // arrivals kept, not blanked
  await expect(popup(page)).not.toContainText("Loading"); // never reverted to the loading state
  await expect(popup(page)).not.toContainText("unavailable"); // a timed-out background refresh stays quiet
  nextPoll.release();
});

/* ---- C2 partial-outage contract specs ----------------------------------------
   Named "C2a" through "C2e" so the C6 contract suite can grow around them rather
   than renumber them. Each one drives a PARTIAL outage: a poll that SUCCEEDS while
   one subsystem is down, which is the case every whole-source freshness signal in
   the app was blind to before C2. The map still carries the down system's data
   (retention, FEED_RETENTION_ENABLED), so each spec's real question is whether that
   data is rendered as what it is.
------------------------------------------------------------------------------- */

// Marker opacity is the dimming signal (Leaflet writes it inline on the marker
// element via setOpacity). Reading it back per marker id keeps the assertions about
// WHICH markers dimmed, not just how many.
const markerOpacities = (page, selector) =>
  page.$$eval(selector, (els) => els.map((el) => el.style.opacity || "1"));

test("C2a. railroad partial outage: MNR dims and ages while LIRR stays live (C2)", async ({ page }) => {
  // MNR's feed goes down and stays down; LIRR keeps decoding. The ENVELOPE's
  // fetched_at advances the whole time (the poll succeeds), so before C2 nothing on
  // the client could tell: both systems' markers stayed full-opacity and the status
  // line stayed silent while MNR's trains froze in place.
  const ctx = await boot(page);
  await waitForReady(page);
  const status = page.locator("#status");

  // First the healthy baseline, so the dimming below is a CHANGE rather than the
  // state the page happened to load in.
  // The LIRR placed train is served with the anchors the poller carries forward from a
  // train's second poll on (the stock fixture's is a first poll, drawn ON its station),
  // so there is a glide to watch.
  const gliding = (fixtures) =>
    fixtures.railroads().data.map((t) =>
      t.system === "LIRR"
        ? { ...t, prev_lat: 40.69, prev_lon: -73.79, prev_time: fx.FROZEN_S - 120, next_time: fx.FROZEN_S + 180 }
        : t,
    );
  ctx.overrides.railroads = (route, fixtures) => json(route, fixtures.railroadsWithSystems({ data: gliding(fixtures) }));
  await advance(page, 15_000);
  expect(await markerOpacities(page, ".rail-lirr, .rail-mnr")).toEqual(["1", "1"]);
  await expect(status).not.toHaveClass(/error/);
  // The healthy system's PLACED train still glides on the live clock, so the freeze
  // machinery cannot have been wired in a way that pins a fresh system too, nor, since
  // 6.3, a train whose own prediction is fresh. (It pins the ANIMATION path, which is
  // the authority for a visible layer: the apply path re-places the same markers and
  // the next tick overwrites it, so a wrong clock there is only observable through a
  // hidden layer.)
  const lirrAt = () => page.evaluate(() => railroads.get("LIRR|lirr-placed-1").marker.getLatLng().lat);
  const lirrStart = await lirrAt();
  await advance(page, 30_000);
  expect(await lirrAt()).not.toBe(lirrStart);

  // MNR goes down. Its block freezes at FROZEN_S while the envelope advances 400s.
  ctx.overrides.railroads = (route, fixtures) =>
    json(route, fixtures.railroadsWithSystems({
      fetchedAt: fx.FROZEN_S + 400,
      mnrAt: fx.FROZEN_S,
      mnrOk: false,
      mnrRetainedSince: fx.FROZEN_S + 15,
    }));
  await jump(page, 400_000);
  // Asserted by train identity, not by DOM order: which marker is which matters here,
  // and marker order is Leaflet's business.
  await expect
    .poll(async () =>
      page.evaluate(() =>
        Object.fromEntries(
          [...railroads.entries()].map(([key, r]) => [key, r.marker.options.opacity ?? 1]),
        ),
      ),
    )
    .toEqual({ "MNR|mnr-gps-1": 0.45, "LIRR|lirr-placed-1": 1 });
  // A GPS train is dimmed exactly like a placed one: both are drawn from the same
  // feed, so a stale MNR dims its live-GPS trains too.
  expect((await markerOpacities(page, ".rail-lirr, .rail-mnr")).sort()).toEqual(["0.45", "1"]);

  // The status line NAMES MNR and leaves LIRR out of it. The age is MNR's own: the
  // response was served 400s after MNR last decoded and the client has been sitting
  // on it for the 15s since, so 415s, which rounds to 7m.
  await expect(status).toContainText("railroad: MNR as of 7m ago");
  await expect(status).toHaveClass(/error/);
  expect(await status.textContent()).not.toContain("LIRR");

  /* The MNR train's popup says how old its data is; the LIRR one says nothing.
     MR5 (ruling Q2) MOVED THIS INTO THE FOOTER and the claim is unchanged. vehicleStaleLine's
     `<div class="popup-stale">as of 7m ago</div>` is now popupFreshHtml's `.fresh` footer, whose
     words are the feed strip's own ("As of 7m ago", capitalised because the strip says it that
     way and the footer says it the strip's way by ruling). The CSS uppercases them; the TEXT
     node is what toContainText reads, so this is the string and not the rendering. */
  await page.evaluate(() => railroads.get("MNR|mnr-gps-1").marker.openPopup());
  await expect(popup(page)).toContainText("As of 7m ago");
  /* THE HEALTHY SYSTEM'S POPUP CARRIES NO AGE AN EYE CAN READ, which is the same claim in the
     footer's terms rather than the line's. Both popups now have a footer, because the square is
     present in all three states: a rider cannot tell "this feed is live" from "this popup forgot
     to say" unless the mark is always there. What differs is the WORDS, so that is what is
     asserted, on both sides. Asserted on the rendered markup rather than by opening a second
     popup, which would race the first one's teardown in the DOM. */
  const lirrHtml = await page.evaluate(() => railroadPopup(railroads.get("LIRR|lirr-placed-1")));
  expect(lirrHtml, "a healthy feed still draws its square").toContain('data-state="live"');
  expect(lirrHtml, "and says no age at all").not.toContain("As of");
  const mnrHtml = await page.evaluate(() => railroadPopup(railroads.get("MNR|mnr-gps-1")));
  expect(mnrHtml, "a stale feed's square says so").toContain('data-state="stale"');
  expect(mnrHtml, "and its age is shown, not hidden").toMatch(/aria-hidden="true"><\/span>As of 7m ago/);

  // Past the backend's retention cap the MNR data GOES (the backend stops serving
  // it), and the status line must keep naming the outage so the disappearance is
  // explained for as long as it lasts.
  ctx.overrides.railroads = (route, fixtures) =>
    json(route, fixtures.railroadsWithSystems({
      data: fixtures.railroads().data.filter((t) => t.system === "LIRR"),
      fetchedAt: fx.FROZEN_S + 1000,
      mnrAt: fx.FROZEN_S,
      mnrOk: false,
      mnrRetainedSince: null, // the cap fired: nothing retained any more
    }));
  await jump(page, 600_000);
  await expect(railroadMarkers(page)).toHaveCount(1); // MNR's marker is gone
  // Still explained, and since Amendment 1's Q11 in the word a board gives the same state:
  // nothing of MNR is drawn, so "as of {age} ago" would date nothing on the map.
  await expect(status).toContainText("railroad: MNR not reporting");

  // A payload with NO systems block at all (an older backend, or a rollback under a
  // browser holding this frontend) must still dim. REVIEW FIX: ingestSystems
  // synthesizes one system named after the SOURCE, while every railroad consumer
  // looks its system up by train.system, so the lookup missed and no railroad marker
  // ever dimmed while the status line called the whole source stale. The fail-safe
  // resolves an unknown system to the source's worst.
  ctx.overrides.railroads = (route, fixtures) =>
    json(route, {
      fetched_at: fx.FROZEN_S,
      feed_timestamp: fx.FROZEN_S - 5,
      served_at: fx.FROZEN_S + 1000,
      data: fixtures.railroads().data,
    });
  await jump(page, 15_000);
  await expect.poll(() => markerOpacities(page, ".rail-lirr, .rail-mnr")).toEqual(["0.45", "0.45"]);
  await expect(status).toContainText("railroad: as of"); // whole-source wording
});

test("C2b. retention pairing: retained data is ALREADY dimmed on its first frame (C2)", async ({ page }) => {
  // THE SPEC THAT PINS THE GATE. FEED_RETENTION_ENABLED and this rendering ship in
  // one commit: if retention were on with the dimming missing, a failed group's
  // trains would sit on the map looking exactly as live as the healthy ones. Here the
  // page's VERY FIRST poll already carries retained ACE data, so there is no earlier
  // frame in which the marker existed undimmed; if the dimming ran only in a later
  // sweep, this fails.
  await boot(page, (c) => {
    c.overrides.subways = (route, fixtures) =>
      json(route, fixtures.subwaysWithSystems({
        fetchedAt: fx.FROZEN_S,
        aceAt: fx.FROZEN_S - 300, // ACE decoded 5 minutes ago and is being retained
        aceOk: false,
        aceRetainedSince: fx.FROZEN_S - 285,
      }));
  });
  await waitForReady(page);

  // Both trains are on the map (retention kept the ACE one), and the ACE train is dim
  // from the moment it is created, while the 1-7+S train is not.
  const opacities = await page.evaluate(() =>
    [...trains.entries()].map(([id, r]) => [id, r.marker.options.opacity ?? 1]),
  );
  expect(new Map(opacities).get("sub-2")).toBeCloseTo(0.45); // route A -> ACE group
  expect(new Map(opacities).get("sub-1")).toBe(1); // route 1 -> 1-7+S group
  // The inline style is what a rider actually sees, so assert the rendered DOM too.
  const inline = await page.$$eval(".train-marker", (els) =>
    els.map((el) => el.style.opacity || "1").sort(),
  );
  expect(inline).toEqual(["0.45", "1"]);

  // AND THE DIMMING IS DONE BY THE CONSTRUCTOR, not by the sweep that follows it.
  // REVIEW FIX: everything above is also true if the marker is created bright and
  // dimmed a moment later by applyStaleTreatment, because refreshAll always runs the
  // sweep after the poll it awaited, so no observable frame sits between them. This
  // drives applyTrains DIRECTLY with a new trip in the same stale group and reads the
  // marker before any sweep can run, which is the only way to see that first frame.
  const born = await page.evaluate(() => {
    const seed = trains.get("sub-2").latest;
    applyTrains([seed, { ...seed, trip_id: "sub-2b" }]);
    return trains.get("sub-2b").marker.options.opacity;
  });
  expect(born).toBeCloseTo(0.45);
});

test("C2c. subway group outage: the failed group's routes flag, the others stay live (C2)", async ({ page }) => {
  // The subway's systems are FEED GROUPS, and a train names no group: the client
  // joins through the per-system route coverage the payload carries. Route "A" rides
  // ACE, route "1" rides 1-7+S, so a down ACE must dim exactly the A train.
  // sub-2's segment is stretched to an hour, FROM THE FIRST POLL, so the glide
  // assertion below can tell a frozen marker from a running one. REVIEW FIX, twice
  // over: with the fixture's stock 120s segment both the frozen and the unfrozen
  // interpolation fraction are past 1.0 and trainLatLng clamps there, so the marker
  // could not move either way; and seeding the long segment only at the outage poll
  // is not enough, because trainLatLng's monotonic-f ratchet keys on
  // (prev_time, stop_id) and would still be holding the 1.0 it reached under the
  // short one.
  const longSegment = (over = {}) => {
    const body = fx.subwaysWithSystems(over);
    return {
      ...body,
      data: body.data.map((t) =>
        t.trip_id === "sub-2" ? { ...t, next_time: fx.FROZEN_S + 3600 } : t,
      ),
    };
  };
  const outage = () =>
    longSegment({
      fetchedAt: fx.FROZEN_S + 240,
      aceAt: fx.FROZEN_S,
      aceOk: false,
      aceRetainedSince: fx.FROZEN_S + 15,
    });
  const ctx = await boot(page, (c) => {
    c.overrides.subways = (route) => json(route, longSegment());
  });
  await waitForReady(page);
  const status = page.locator("#status");

  ctx.overrides.subways = (route) => json(route, outage());
  await jump(page, 240_000);

  await expect
    .poll(async () =>
      page.evaluate(() =>
        Object.fromEntries([...trains.entries()].map(([id, r]) => [id, r.marker.options.opacity ?? 1])),
      ),
    )
    .toEqual({ "sub-1": 1, "sub-2": 0.45 });

  // The status line names the GROUP, with the noun that makes it read right, and does
  // not name the healthy one.
  await expect(status).toContainText("trains: ACE group as of 4m ago");
  expect(await status.textContent()).not.toContain("1-7+S");

  // The route -> group inversion is what made that possible.
  expect(await page.evaluate(() => [...subwayGroupsByRoute.entries()])).toEqual([
    ["1", ["1-7+S"]],
    ["A", ["ACE"]],
  ]);

  // A stale group's train also FREEZES rather than gliding on. Two assertions,
  // because either one alone is passable by accident: the position must not advance
  // over a further 30s, AND it must differ from where the LIVE clock would have put
  // it, which is what fails if the freeze is deleted.
  const before = await page.evaluate(() => trains.get("sub-2").marker.getLatLng().lat);
  await jump(page, 30_000);
  const after = await page.evaluate(() => trains.get("sub-2").marker.getLatLng().lat);
  expect(after).toBe(before);
  const live = await page.evaluate(
    () => trainLatLng(trains.get("sub-2").latest, Date.now() / 1000 - (minClockOffset ?? 0), {})[0],
  );
  expect(live).not.toBe(after);

  // A route the coverage lists under TWO groups resolves to the worst of them, not to
  // whichever was inverted last. REVIEW FIX: no fixture exercised the accumulating
  // branch of the inversion, so overwriting would have passed.
  ctx.overrides.subways = (route) => {
    const body = outage();
    return json(route, {
      ...body,
      systems: {
        ...body.systems,
        BDFM: fx.systemBlock(fx.FROZEN_S - 600, { ok: false, routes: ["A", "B"] }),
      },
    });
  };
  await jump(page, 15_000);
  await expect
    .poll(() => page.evaluate(() => subwayGroupsByRoute.get("A")))
    .toEqual(["ACE", "BDFM"]);
  // The train on route A resolves to the WORSE of its two groups, not to whichever
  // was written last. Asserted on the numbers rather than the rounded status text.
  const ages = await page.evaluate(() => ({
    train: subwaySystemAge(trains.get("sub-2").latest),
    ace: systemAgeOf("subways", "ACE"),
    bdfm: systemAgeOf("subways", "BDFM"),
  }));
  expect(ages.bdfm).toBeGreaterThan(ages.ace);
  expect(ages.train).toBe(ages.bdfm);
  await expect(status).toContainText("ACE group, BDFM group as of");

  // A payload with systems but NO route coverage at all (an older backend) must
  // over-dim rather than under-dim: with no way to say WHICH group is stale, every
  // train reads as possibly old. REVIEW FIX: nothing combined the no-coverage shape
  // with a stale source, so the fail-safe was indistinguishable from returning null.
  ctx.overrides.subways = (route) => {
    const body = outage();
    const bare = Object.fromEntries(
      Object.entries(body.systems).map(([name, block]) => [name, { ...block, routes: null }]),
    );
    return json(route, { ...body, systems: bare });
  };
  await jump(page, 15_000);
  await expect
    .poll(async () =>
      page.evaluate(() =>
        Object.fromEntries([...trains.entries()].map(([id, r]) => [id, r.marker.options.opacity ?? 1])),
      ),
    )
    .toEqual({ "sub-1": 0.45, "sub-2": 0.45 });
  expect(await page.evaluate(() => subwayRouteCoverage)).toBe(false);
});

test("C2c2. a healthy group covering NO routes still counts as coverage (C2)", async ({ page }) => {
  // The empty-success rule, on the client. A subway group that decoded and is
  // running nothing publishes routes: [], which is coverage that happens to be
  // empty, NOT missing coverage. Treating the two alike would flip the whole source
  // onto the over-dim fail-safe and dim every healthy train on the map.
  const ctx = await boot(page);
  await waitForReady(page);

  ctx.overrides.subways = (route, fixtures) =>
    json(route, {
      ...fixtures.subwaysWithSystems({ fetchedAt: fx.FROZEN_S + 15 }),
      systems: {
        "1-7+S": fixtures.systemBlock(fx.FROZEN_S + 15, { routes: ["1"] }),
        ACE: fixtures.systemBlock(fx.FROZEN_S + 15, { routes: ["A"] }),
        // Decoded, nothing running: absence, not retained-stale.
        G: fixtures.systemBlock(fx.FROZEN_S + 15, { routes: [] }),
      },
    });
  await jump(page, 15_000);

  // A WAIT, NOT A READ, and since the de-flake branch a second guard. A raw fastForward
  // returned when the clock had moved, not when the poll it fired had been answered and
  // applied, and until then the page still held the first poll's coverage, which had no
  // route list at all (false). Read once, this raced the mocked response: about one run in
  // ten under two workers since the A4 freeze, and once in CI on Playwright 1.65.0, whose
  // clock gives the response less real time to land. jump() now returns only after that
  // poll has been applied, and the poll stays as a wait on the page.
  await expect.poll(() => page.evaluate(() => subwayRouteCoverage)).toBe(true);
  expect(await page.evaluate(() => subwayGroupsByRoute.has("G"))).toBe(false);
  await expect
    .poll(() => page.$$eval(".train-marker", (els) => els.map((e) => e.style.opacity || "1")))
    .toEqual(["1", "1"]); // nothing dimmed: an empty healthy group is just empty
  await expect(page.locator("#status")).not.toHaveClass(/error/);
});

test("C2d. alerts partial outage: one frozen system trips the marker at threshold (C2)", async ({ page }) => {
  // THE F1 FIX. Four alert systems keep decoding and one is down. That is a
  // SUCCESSFUL poll, so the envelope's fetched_at advances every minute and the C1
  // marker (which keyed on it) could never fire, even after the backend's retention
  // cap had dropped the down system's alerts entirely. The basis is now the OLDEST
  // system's fetched_at.
  const ctx = await boot(page, (c) => {
    c.overrides.alerts = (route, fixtures) => json(route, fixtures.alertsWithSystems({}));
  });
  await waitForReady(page);
  await page.evaluate(() => loadAlerts());
  await page.waitForFunction(() => typeof alertsFetchedAt !== "undefined" && alertsFetchedAt !== null);

  const banner = page.locator("#alert-banner");
  await expect(banner).toBeEmpty(); // all five fresh: no marker

  // The ferry alert feed goes down. Everything else keeps polling, so both the
  // envelope's fetched_at AND served_at advance; only ferry's block stands still.
  const frozenAt = fx.FROZEN_S;
  ctx.overrides.alerts = (route, fixtures) =>
    json(route, fixtures.alertsWithSystems({
      fetchedAt: frozenAt + 310,
      servedAt: frozenAt + 310,
      frozen: "ferry",
      frozenAt,
    }));
  await jump(page, 310_000);
  await page.evaluate(() => loadAlerts());
  await page.evaluate(() => tickAlertBanner());
  await expect(banner).toContainText("alerts may be out of date");

  // And the banner otherwise renders normally: an agency-wide alert still shows, with
  // the marker alongside it rather than replacing it.
  ctx.overrides.alerts = (route, fixtures) =>
    json(route, fixtures.alertsWithSystems({
      alerts: [{
        id: "sys-1", system: "subway", header: "Reduced service systemwide", description: null,
        effect: "REDUCED_SERVICE", cause: "MAINTENANCE", routes: [], stops: [],
        starts_at: frozenAt - 600, ends_at: null,
      }],
      fetchedAt: frozenAt + 320,
      servedAt: frozenAt + 320,
      frozen: "ferry",
      frozenAt,
    }));
  await page.evaluate(() => loadAlerts());
  await expect(banner).toContainText("Reduced service systemwide");
  await expect(banner).toContainText("alerts may be out of date");
});

test("C2e. PATH staleness: gliding halts and markers dim, then recovery resumes (C2)", async ({ page }) => {
  // PATH is a SINGLE-FEED source: it carries no systems block, so it flows through the
  // synthesized-system path of ingestSystems. The point of this spec is that the
  // synthesis does not accidentally exempt it from the rules the aggregates follow.
  const ctx = await boot(page);
  await waitForReady(page);

  // Give p-2 the glide anchors, so it is a train that WOULD move if the clock ran.
  // The segment is stretched to an hour: with the fixture's stock 60s one, the
  // interpolation fraction is past 1.0 (and clamped by trainLatLng) both frozen and
  // running by the time the assertions below fire, so a deleted freeze would have
  // been undetectable. REVIEW FIX.
  const longGlide = () => {
    const body = fx.pathAdvanced();
    return {
      ...body,
      trains: body.trains.map((t) =>
        t.id === "p-2" ? { ...t, next_time: fx.FROZEN_S + 3600 } : t,
      ),
    };
  };
  ctx.overrides.path = (route) => json(route, longGlide());
  await advance(page, 15_000);
  await page.waitForFunction(() => pathTrainRecords.get("p-2")?.latest.prev_lat != null);
  await advance(page, 1_000); // let the animation tick place it mid-glide
  const gliding = await page.evaluate(() => pathTrainRecords.get("p-2").marker.getLatLng().lat);

  // The feed wedges: the backend keeps serving, but its fetched_at stops moving.
  // served_at advances with each response, which is exactly the shape that used to
  // hide a dead feed (R1's finding) and now cannot.
  ctx.overrides.path = (route) => json(route, { ...longGlide(), served_at: fx.FROZEN_S + 200 });
  await jump(page, 200_000);

  // Dimmed, and the glide is FROZEN: no dead reckoning on a dead feed. Two further
  // seconds of animation ticks must not move it at all.
  // BOTH PATH trains dim, and that is the correct answer rather than a coarse one:
  // PATH has exactly one system, so every PATH marker shares its freshness.
  await expect.poll(() => markerOpacities(page, ".path-marker")).toEqual(["0.45", "0.45"]);
  const frozen = await page.evaluate(() => pathTrainRecords.get("p-2").marker.getLatLng().lat);
  await jump(page, 2_000);
  expect(await page.evaluate(() => pathTrainRecords.get("p-2").marker.getLatLng().lat)).toBe(frozen);
  expect(frozen).not.toBe(gliding); // it did keep gliding while the feed was healthy
  // Where the LIVE clock would have put it, which is what a deleted freeze produces.
  const live = await page.evaluate(
    () =>
      trainLatLng(pathTrainRecords.get("p-2").latest, Date.now() / 1000 - (minClockOffset ?? 0), {})[0],
  );
  expect(live).not.toBe(frozen);

  // The popup discloses the age, and the status line names the source (a single-feed
  // source words it exactly as it did pre-C2: no system name, because its one system
  // IS the source).
  await page.evaluate(() => pathTrainRecords.get("p-2").marker.openPopup());
  /* THE AGE IS DISCLOSED ONCE, BY THE POSITION ROW, and ruling R2 is why this assertion changed.
     MR5's Q2 moved the age into the footer and this line read "As of 3m ago", the footer's
     capitalisation. R2 then ruled that a footer whose Position row has already stated an age at
     least as old as the feed's says its words in NEITHER channel, and this popup is exactly that
     case: PATH's position is placed from its trip update and states the same 3m, so the footer is
     the square alone. `toContainText` reads visually-hidden text, which is why this passed while
     the words were merely hidden from an eye and fails now that they are gone from the tree too.

     So the assertion is the rider's: the age is on screen once, in the Position row's own words,
     and the footer's capitalised form of it is NOT beside it. Both halves, because "the age is
     disclosed" and "it is disclosed once" are different claims and R2 is about the second. */
  await expect(popup(page)).toContainText("scheduled position (no GPS), as of 3m ago");
  await expect(popup(page)).not.toContainText("As of 3m ago");
  await expect(page.locator(".leaflet-popup-content .fresh-dot")).toHaveAttribute("data-state", "stale");
  await expect(page.locator("#status")).toContainText("PATH: as of 3m ago");

  // Recovery: a fresh poll un-dims and the glide resumes. Its trains are dated by that
  // poll's own trip updates (6.3): a recovered feed that re-served the wedged poll's
  // clocks would be old observations in a healthy system, which is C2k's state, not
  // this one.
  ctx.overrides.path = (route) => {
    const body = longGlide();
    const at = fx.FROZEN_S + 215;
    return json(route, {
      ...body,
      fetched_at: at,
      feed_timestamp: at - 5,
      served_at: at,
      trains: body.trains.map((t) =>
        t.id === "p-2"
          ? { ...t, prev_time: at - 30, next_time: at + 3600, observed_at: at - 5 }
          : { ...t, observed_at: at - 5 },
      ),
    });
  };
  await jump(page, 15_000);
  await expect.poll(() => markerOpacities(page, ".path-marker")).toEqual(["1", "1"]);
  await advance(page, 1_000);
  expect(await page.evaluate(() => pathTrainRecords.get("p-2").marker.getLatLng().lat)).not.toBe(frozen);
});

/* ---- 15c: NJ Transit Rail ---------------------------------------------------
   Two specs. The first is the layer existing and being right about the two things
   about it that are easy to get wrong (the marker key, and a route with no line);
   the second is the C2a counterpart, which is the one the phase brief names.
--------------------------------------------------------------------------- */

test("33. NJ Transit: lines, station squares, and two ADDED trips that share an empty trip_id", async ({
  page,
}) => {
  const ctx = await boot(page);
  await waitForReady(page);
  expect(ctx.leaks).toEqual([]);

  // THE MARKER KEY, ASSERTED AS A COUNT. The fixture's two ADDED trips both carry
  // trip_id "" and distinct backend ids, which is what NJ Transit publishes. Four
  // trains in the payload must be four markers on the map; a trip_id key would draw
  // three, and the count is the whole difference between the two.
  expect(await page.evaluate(() => njtTrainRecords.size)).toBe(4);
  expect(await page.evaluate(() => [...njtTrainRecords.keys()].sort())).toEqual([
    "NJ_3800",
    "NJ_6633",
    "njt:9001",
    "njt:9002",
  ]);
  expect(
    await page.evaluate(() => [...njtTrainRecords.values()].filter((r) => r.latest.trip_id === "").length),
  ).toBe(2);

  // The static pair: three station squares, and both drawable routes in the glide
  // index with route 2 keeping BOTH of its variants (the branch case the backend's
  // dedup exists to preserve).
  // Counted through the class the stylesheet sizes, not only through the layer, so
  // .rail-njt-stn is read by a spec rather than merely declared.
  await expect(page.locator(".rail-njt-stn")).toHaveCount(3);
  // AND EVERY ONE OF THEM IS NAMED, which the A2d shape already asserts for AirTrain
  // and which nothing asserted here: applyMarkerName early-returns on a falsy name, so
  // a station square with no name gets no role, no aria-label and no aria-hidden on its
  // svg, and axe does not flag a bare div. A review round blanked njtStationName's
  // argument and all 187 node and 174 e2e tests stayed green. This is the surface it
  // matters most on: at New York Penn Station an LIRR circle sits on the same pixel.
  const stationNames = await page.$$eval(".rail-njt-stn", (els) =>
    els.map((el) => ({ aria: el.getAttribute("aria-label"), role: el.getAttribute("role") })),
  );
  expect(stationNames).toHaveLength(3);
  for (const named of stationNames) {
    expect(named.aria).toMatch(/, NJ Transit, station$/);
    expect(named.role).toBe("img");
  }
  expect(stationNames.map((n) => n.aria)).toContain("New York Penn Station, NJ Transit, station");
  const built = await page.evaluate(() => ({
    stations: njtStations.getLayers().length,
    lines: njtRouteLines.getLayers().length,
    indexed: [...njtRouteIndex.keys()].sort(),
    variantsOn2: njtRouteIndex.get("2").length,
    colorOf9: njtRouteColors.get("9"),
    nameOf9: njtRouteNames.get("9"),
    // AMENDMENT A, on the live page: route 17 has trains and a station listing it,
    // and no entry in any of the three tables.
    color17: njtRouteColors.get("17"),
    name17: njtRouteNames.get("17"),
    index17: njtRouteIndex.get("17"),
  }));
  expect(built).toEqual({
    stations: 3,
    /* SIX LAYERS FOR THREE BRANCH VARIANTS, and the doubling is MR3: every branch is now a
       CASING plus a LINE (README: "casing paper weight 5 opacity .9 plus line weight 2.5
       opacity 1"), added back to back so a branch's own casing can never land after its own
       line on the shared canvas and erase it. One polyline for route 9 and two for route 2,
       times two. Asserted as the doubled number rather than divided back down, because the
       casing is a real layer a rider sees and a count that hid it would not notice its loss. */
    lines: 6,
    indexed: ["2", "9"],
    variantsOn2: 2,
    colorOf9: "#DD3439",
    nameOf9: "Northeast Corridor",
    color17: undefined,
    name17: undefined,
    index17: undefined,
  });

  // AND THE LINELESS ROUTE STILL DRAWS A MARKER AND OPENS A POPUP. This is the
  // failure amendment a is about: not a wrong colour, a blank or a crash.
  await page.evaluate(() => njtTrainRecords.get("njt:9001").marker.openPopup());
  await expect(popup(page)).toContainText("NJ Transit route 17");
  await expect(popup(page)).toContainText("To Meadowlands");
  await expect(popup(page)).toContainText("scheduled position (no GPS)");
  expect(await popup(page).textContent()).not.toContain("undefined");
  /* ITS MARKER CARRIES THE NEUTRAL, rather than a blank or a missing attribute, which is what
     amendment (a) is about. WHERE the neutral lives moved in MR3: the 16x16 square carried the
     route colour as its `stroke`, and the tag carries it as the FILL of the branch block, or,
     on an outlined body, of the 2.5px stripe along that block's bottom. Every NJ Transit train
     has an outlined body (this feed has no vehicle positions at all, so none can earn the
     solid one), so the stripe is where to read it, and it is the LAST rect in the svg.

     AND THE VALUE MOVED TOO, from #4a4e69 to #6d6e71, which is the README's stated neutral for
     an unknown route. TWO NEUTRALS WERE ON SCREEN FOR ROUTE 17 UNTIL MR5, which is finding N6: the
     tag and the line took the design's #6d6e71 while the popup head took njtColor's older #4a4e69.
     MR5 round 1 moved the head and ruling R1 moved the last two readers a rider can see, the station
     board's badge and the panel's chip, so this value is now every NJ Transit surface's answer for a
     route the routes endpoint does not carry. This spec opens route 17's popup, so it is also where
     that convergence is visible: the head above and the stripe below are one colour. */
  expect(
    await page.evaluate(() => {
      const rects = njtTrainRecords.get("njt:9001").marker.getElement().querySelectorAll("rect");
      return rects[rects.length - 1].getAttribute("fill");
    }),
  ).toBe("#6d6e71");
  // Closed on the marker rather than with Escape: at 1280 the station panel is
  // docked open, so focus is inside the PANEL and the Escape ladder takes the panel
  // rung, leaving this popup up and the next assertion reading two at once.
  //
  // AND THE CLOCK HAS TO MOVE FOR IT TO LEAVE THE DOM. Leaflet fades a closing
  // popup out and removes the element from a setTimeout, which page.clock has
  // faked; under a paused clock the closed popup lingers forever and the next
  // assertion still sees two.
  await page.evaluate(() => njtTrainRecords.get("njt:9001").marker.closePopup());
  await advance(page, 300);
  await expect(popup(page)).toHaveCount(0);

  // A train dwelling at a station covers the station square it is drawn on, so its
  // popup carries the cross-link that makes the departures reachable at that pixel.
  await page.evaluate(() => njtTrainRecords.get("NJ_6633").marker.openPopup());
  await expect(popup(page)).toContainText("Montclair-Boonton Line");
  // HOBOKEN, NOT JAMAICA. The NJT fixture gives Hoboken the id "12", which LIRR
  // Jamaica also uses, because that is what these two id spaces really do. The
  // railroad stations register first, so a registry key that was not
  // system-qualified would send a rider standing in New Jersey to Queens.
  await expect(popup(page)).toContainText("Also here: Hoboken");
  expect(await popup(page).textContent()).not.toContain("Jamaica");
  await page.evaluate(() => njtTrainRecords.get("NJ_6633").marker.closePopup());
  await advance(page, 300);

  // AND AN IN-TRANSIT TRAIN DOES NOT GET ONE, which is the other half and the half a
  // review round found missing. models.NjtTrain's stop_id is "where it is, OR the
  // stop it is heading for", so gating the cross-link on stop_id alone put "Also
  // here: New York Penn Station" on a train drawn 8.7 km short of it, one line under
  // its Next stop row. (MR5: that row's label and value are two cells, so the colon the
  // sentence used to carry is the column between them.)
  await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.openPopup());
  await expect(popup(page)).toContainText("Next stop New York Penn Station");
  expect(await popup(page).textContent()).not.toContain("Also here");
  await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.closePopup());
  await advance(page, 300);

  /* THE IN-TRANSIT TRAIN IS DRAWN WHERE THE SERVER PUT IT, which is the assertion
     the f-squared defect needed and the old fixture could not make. This feed serves
     the train's CURRENT interpolated position in latitude/longitude, where the glide
     helpers expect its NEXT STATION; handing the payload straight to trainLatLng
     walks prev -> current-position by f a second time. Measured on this very
     fixture: correct is [40.74041, -74.09603], a few metres off the served
     [40.741182, -74.096156] because the route polyline bends between the two stops;
     the defect drew [40.73712, -74.13717], about 3.5 km back down the line, AT THE
     POLL INSTANT rather than between polls. The tolerance is 0.002 degrees, which
     admits the polyline bend and excludes the defect by a factor of twenty. */
  const drawn = await page.evaluate(() => {
    const ll = njtTrainRecords.get("NJ_3800").marker.getLatLng();
    return { lat: ll.lat, lon: ll.lng, servedLat: njtTrainRecords.get("NJ_3800").latest.latitude,
      servedLon: njtTrainRecords.get("NJ_3800").latest.longitude };
  });
  expect(Math.abs(drawn.lat - drawn.servedLat)).toBeLessThan(0.002);
  expect(Math.abs(drawn.lon - drawn.servedLon)).toBeLessThan(0.002);
  // And the reconciliation really happened: the object the glide interpolates
  // toward carries station 109's coordinates, not the served position.
  expect(await page.evaluate(() => njtTrainRecords.get("NJ_3800").glide.latitude)).toBe(40.750568);
  // A train drawn AT its stop is not glided at all, so it has no reconciled copy.
  expect(await page.evaluate(() => njtTrainRecords.get("NJ_6633").glide)).toBeNull();

  // THE DEPARTURE BOARD A RIDER CLICKS, rendered in a browser at least once: every
  // other assertion about njtArrivalsHtml is a node test, and a station popup that
  // no spec ever opens is a surface nothing has seen assembled.
  await page.evaluate(() => njtStations.getLayers()[0].openPopup());
  await expect(popup(page)).toContainText("New York Penn Station");
  await expect(popup(page)).toContainText("Trenton");
  // The route-less row keeps its destination and its countdown behind a "?" badge.
  await expect(popup(page)).toContainText("Bay Head");
  // A countdown is rendered, without pinning the minute: the popups opened and closed
  // above have each advanced the fake clock, and the exact value is pinned by the
  // node tests, which control the clock exactly.
  expect(await popup(page).textContent()).toMatch(/\d+ min/);
  expect(await popup(page).textContent()).not.toContain("null");
  await page.evaluate(() => njtStations.getLayers()[0].closePopup());
  await advance(page, 300);

  // The status line counts NJ Transit alongside everything else.
  await expect(feedCount(page, "njt")).toHaveText("4");

  // The toggle takes all three layers together, which is the whole system.
  await page.locator("#toggle-njt").click();
  expect(
    await page.evaluate(() => [map.hasLayer(njtRouteLines), map.hasLayer(njtStations), map.hasLayer(njtTrains)]),
  ).toEqual([false, false, false]);
  await page.locator("#toggle-njt").click();
  expect(
    await page.evaluate(() => [map.hasLayer(njtRouteLines), map.hasLayer(njtStations), map.hasLayer(njtTrains)]),
  ).toEqual([true, true, true]);
});

test("C2f. NJ Transit dims and ages on its own while the railroads stay live (C2)", async ({ page }) => {
  // THE HERMETIC COUNTERPART of tests/contract/staleness.contract.spec.js "C6e4",
  // and the same claim C2a makes for MNR against LIRR: NJ Transit goes dim WHILE
  // the railroads stay bright. A frontend that dimmed everything on any trouble
  // would satisfy the first half and fail the second, which is the regression the
  // per-system sweep registrations exist to prevent.
  //
  // NOT A HYPOTHETICAL OUTAGE. NJ Transit caps getToken at ten mints per account
  // per Eastern day (learned 2026-09-02) and production shares that budget with
  // every developer running the generator or the monitor, so an NJT that has gone
  // dark while every other feed keeps decoding is a recurring production state.
  // NJ_3800's segment is stretched to an hour, for the reason C2e states: with the
  // fixture's stock five-minute one the interpolation fraction is clamped at 1.0
  // both frozen and running by the time the assertions fire, so a deleted freeze
  // would be undetectable and this spec would pass without testing it.
  const longGlide = (over = {}) => {
    const body = fx.njtWithSystems(over);
    return {
      ...body,
      trains: body.trains.map((t) => (t.id === "NJ_3800" ? { ...t, next_time: fx.FROZEN_S + 3600 } : t)),
    };
  };

  // SEEDED BEFORE NAVIGATION, not swapped in after the first poll, and the
  // difference is the whole spec. trainLatLng clamps its interpolation fraction
  // MONOTONICALLY within a segment (segKey is prev_time plus stop_id, neither of
  // which this override changes), so one poll served with the stock five-minute
  // segment pins lastF at 0.45 before the stretched segment ever arrives, and the
  // stretched one can never lower it again. Every later reading then comes back
  // byte-identical for a reason that has nothing to do with the freeze under test:
  // measured, both the gliding and the frozen reading were 40.741096.
  const ctx = await boot(page, (c) => {
    c.overrides.njt = (route) => json(route, longGlide());
  });
  await waitForReady(page);
  const status = page.locator("#status");
  const njtOpacities = () =>
    page.evaluate(() => [...njtTrainRecords.values()].map((r) => r.marker.options.opacity ?? 1));
  const railroadOpacities = () =>
    page.evaluate(() => [...railroads.values()].map((r) => r.marker.options.opacity ?? 1));

  // The healthy baseline first, so the dimming below is a CHANGE rather than the
  // state the page happened to load in.
  expect((await njtOpacities()).every((o) => o === 1)).toBe(true);
  await expect(status).not.toHaveClass(/error/);
  await advance(page, 1_000); // let the animation tick place it mid-glide
  const gliding = await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.getLatLng().lat);

  // NJ Transit goes dark: its own block freezes at FROZEN_S while the envelope's
  // fetched_at keeps advancing, which is exactly the partial outage every
  // whole-source freshness signal was blind to before C2. THE RAILROADS ARE HELD
  // FRESH DELIBERATELY: their stock fixture stamps a fixed fetched_at, so without
  // this override they would age with the clock and the contrast this spec is about
  // would be two stale systems rather than one.
  const OUTAGE_AT = fx.FROZEN_S + 400;
  ctx.overrides.njt = (route) => json(route, longGlide({ fetchedAt: OUTAGE_AT, at: fx.FROZEN_S, ok: false }));
  ctx.overrides.railroads = (route, fixtures) =>
    json(route, fixtures.railroadsWithSystems({ fetchedAt: OUTAGE_AT }));
  await jump(page, 400_000);
  await advance(page, 15_000); // one more poll, so the railroads' fresh stamp has landed

  // The length check is load-bearing: [].every(...) is true, so without it this
  // would pass the moment the layer emptied.
  await expect
    .poll(async () => {
      const seen = await njtOpacities();
      return seen.length > 0 && seen.every((o) => o < 1);
    })
    .toBe(true);
  const railroad = await railroadOpacities();
  expect(railroad.length).toBeGreaterThan(0);
  expect(railroad.every((o) => o === 1)).toBe(true);

  // The status line NAMES NJ Transit and leaves the railroads out of it.
  await expect(status).toContainText("NJ Transit: as of");
  await expect(status).toHaveClass(/error/);
  expect(await status.textContent()).not.toContain("railroad: ");

  // The glide is FROZEN, not merely dimmed. Asserted against where the LIVE clock
  // would have put it, which is what a deleted freeze produces; equality with the
  // previous reading alone would also be satisfied by a train that had simply run
  // out of segment.
  const frozen = await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.getLatLng().lat);
  await jump(page, 2_000);
  expect(await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.getLatLng().lat)).toBe(frozen);
  expect(frozen).not.toBe(gliding); // it did keep gliding while the feed was healthy
  const live = await page.evaluate(
    () => trainLatLng(njtTrainRecords.get("NJ_3800").glide, Date.now() / 1000 - (minClockOffset ?? 0), {})[0],
  );
  expect(live).not.toBe(frozen);

  /* And the popup says how old the data is, in its footer. MR5 (ruling Q2) moved that from
     vehicleStaleLine into popupFreshHtml, which says it in the feed strip's own words, so the
     capital is the strip's and not a typo. The age is asserted whole rather than as a bare "as of":
     this was the third site in this file to assert the old form, and the other two named the age, so
     a substring that matched either capitalisation would have hidden which one shipped. */
  await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.openPopup());
  await expect(popup(page)).toContainText("As of 7m ago");
});

test("C2g. NJ Transit dims with no poll landing at all, which is the sweep's own job", async ({
  page,
}) => {
  /* WRITTEN BECAUSE A MUTATION SURVIVED. 15c mutation M4 deleted njt.js's
     staleTreatments registration outright and BOTH dimming specs stayed green,
     hermetic C2f and contract C6e4 alike. The reason is structural rather than
     lucky: in each of them the backend keeps SERVING (retained data behind a dead
     upstream), so a poll lands every 15s, applyNjt runs, and its own per-marker
     dimMarker call re-dims everything the sweep would have. The sweep was doing no
     work either spec could see.

     The state that needs it is the one where NO poll lands: /api/njt-trains itself
     unreachable, so applyNjt is never entered again while the clock walks past the
     staleness threshold. Then the only thing left that can dim a marker is the
     sweep, from refreshAll's tail and from the animation tick. It is not an exotic
     state either: a backend restart, a deploy, or a wedged worker produces it, and
     what a rider must not see is a map that stays confident because nobody told it
     anything.

     WHAT THE OTHER TWO STILL EARN, so nobody deletes them for redundancy: C2f is
     the contrast (NJT dim WHILE the railroads stay bright) and the glide freeze,
     C6e4 is the same claim against a real backend and a real socket. Neither of
     those claims is made here. */
  const ctx = await boot(page);
  await waitForReady(page);
  const njtOpacities = () =>
    page.evaluate(() => [...njtTrainRecords.values()].map((r) => r.marker.options.opacity ?? 1));
  expect((await njtOpacities()).every((o) => o === 1)).toBe(true);

  // Every poll from here is a FAILED poll. Counted, so "applyNjt never ran again"
  // is a measured fact rather than an inference from the override's existence.
  const markersBefore = await page.evaluate(() => njtTrainRecords.size);
  let failed = 0;
  ctx.overrides.njt = (route) => {
    failed++;
    return json(route, { detail: "upstream unavailable" }, 502);
  };
  await jump(page, 200_000);

  await expect
    .poll(async () => {
      const seen = await njtOpacities();
      return seen.length > 0 && seen.every((o) => o < 1);
    })
    .toBe(true);
  expect(failed).toBeGreaterThan(0);
  // The markers are the SAME ones, still on the map: a failed poll keeps last-known
  // data (that is the whole retention contract), so this is dimming rather than a
  // layer that emptied and refilled.
  expect(await page.evaluate(() => njtTrainRecords.size)).toBe(markersBefore);
  // And the status line says so, from the same index the dimming used. THE
  // DISCRIMINATING FORM: "N NJ Transit" is in the counts at all times, healthy or
  // not, so `toContainText("NJ Transit")` alone would hold before anything went
  // down. The problems clause and the error class are what only a degraded NJT
  // produces.
  await expect(page.locator("#status")).toContainText("NJ Transit: as of");
  await expect(page.locator("#status")).toHaveClass(/error/);
});

test("34. an NJT train leaving the feed leaves the map, and no lines is a served answer", async ({
  page,
}) => {
  /* TWO CLAIMS A REVIEW ROUND FOUND UNTESTED, both of them the client half of
     something the backend tier already proves.

     THE SWEEP. applyNjt's unseen-marker loop is the only thing that removes an NJT
     marker when the backend stops serving a train, and deleting it left the entire
     suite green: no spec at any tier ever shrank the NJT payload, because every
     override served all four fixture trains or a 502.

     DECISION (a). /api/njt-routes serves [] when the publication carried no
     shapes.txt, and the contract tier proves the backend reaches that state
     (test_njt_publication_without_shapes_reaches_ready_with_no_routes). What had no
     test was the CLIENT'S answer to it, which is the half a rider sees: stations and
     trains draw, the lines simply are not there, and the popups still name their
     routes. Route lines are additive and degrade to nothing, never to a failure. */
  const ctx = await boot(page, (c) => {
    c.overrides.njtRoutes = (route) => json(route, []);
  });
  await expect(njtMarkers(page)).toHaveCount(4);
  await page.waitForFunction(() => njtStations.getLayers().length === 3);

  // Decision (a): the whole railroad minus the lines.
  expect(
    await page.evaluate(() => ({
      lines: njtRouteLines.getLayers().length,
      indexed: njtRouteIndex.size,
      named: njtRouteNames.size,
    })),
  ).toEqual({ lines: 0, indexed: 0, named: 0 });
  await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.openPopup());
  await expect(popup(page)).toContainText("NJ Transit route 9");
  expect(await popup(page).textContent()).not.toContain("undefined");
  await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.closePopup());
  await advance(page, 300);

  // AND THE LOADER KEEPS ASKING, which is the guard rather than the rendering.
  // /api/njt-routes serves [] for three different states (a failed load, an
  // unconfigured deployment, and a ready load whose publication carried no
  // shapes.txt), so accepting it as final would leave a map permanently lineless the
  // first time a cold start served one. Without this the `if (!routes.length) return
  // false` line could be deleted outright with every tier still green: the rendering
  // above is identical either way.
  const asked = ctx.counts.njtRoutes;
  // 40s of faked clock, which is past the retry's 30s cap and so guarantees at least
  // one more attempt without walking the page through two minutes of animation
  // frames (which times the spec out on this runner).
  await advance(page, 40_000);
  expect(ctx.counts.njtRoutes).toBeGreaterThan(asked);

  // The sweep: one train stops being served and its marker goes with it, while the
  // other three stay. Asserted by identity, not only by count: a layer that emptied
  // and refilled would satisfy a count.
  ctx.overrides.njt = (route, fixtures) => {
    const body = fixtures.njt();
    return json(route, { ...body, trains: body.trains.filter((t) => t.id !== "njt:9002") });
  };
  await advance(page, 15_000);
  await expect
    .poll(async () => page.evaluate(() => [...njtTrainRecords.keys()].sort()))
    .toEqual(["NJ_3800", "NJ_6633", "njt:9001"]);
  await expect(njtMarkers(page)).toHaveCount(3);
  // And the layer really lost it, rather than the record map alone.
  expect(await page.evaluate(() => njtTrains.getLayers().length)).toBe(3);
});

test("35. two NJT states with nothing to draw: an empty feed clears, an absent one is not an error", async ({
  page,
}) => {
  /* TWO DEPLOYMENT-SHAPED STATES, both of which a review round found the njt source
     row getting wrong, and both of which are the ordinary state of a real machine
     rather than a failure to simulate.

     AN EMPTY 200 REPLACES. pollers._refresh_njt says it outright: "an EMPTY
     successful poll REPLACES the trains ... retaining the evening's trains through
     the night would be a map full of ghosts. Only a FAILED poll keeps the
     last-known trains." The row's first draft omitted clearOnEmpty and argued for
     the shared transient grace instead, which left four trains gliding at full
     opacity for ninety seconds after the backend had already replaced them.

     A NOT-CONFIGURED 503 IS NOT RED. A deployment with no NJT credentials is a
     first-class state (15a's F1 decided that a deployment which does not run NJT
     must not be painted red), and its /api/njt-trains answers 503 with an
     operator-facing sentence forever. That sentence was reaching the rider's status
     line, in the error class, permanently. */
  const ctx = await boot(page);
  await waitForReady(page);
  const status = page.locator("#status");

  // The empty feed, stamped as a SUCCESSFUL poll (systems ok, fetched_at advancing),
  // which is what an overnight NJ Transit really serves.
  ctx.overrides.njt = (route, fixtures) =>
    json(route, fixtures.njtWithSystems({ trains: [], fetchedAt: fx.FROZEN_S + 15 }));
  await advance(page, 15_000);
  await expect(njtMarkers(page)).toHaveCount(0);
  expect(await page.evaluate(() => njtTrainRecords.size)).toBe(0);
  // IMMEDIATELY, not after the stale window: no clock advance beyond the one poll.
  // And an empty NJT night is not an error, exactly as an empty ferry night is not.
  await expect(feedCount(page, "njt")).toHaveText("0");
  await expect(status).not.toHaveClass(/error/);
  expect(await status.textContent()).not.toContain("NJ Transit:");
  // The stations and the lines are untouched: they are static and have nothing to
  // do with whether trains are running.
  expect(await page.evaluate(() => njtStations.getLayers().length)).toBe(3);

  // The unconfigured deployment: the backend's own detail, forever.
  ctx.overrides.njt = (route) =>
    json(
      route,
      {
        detail:
          "NJ Transit is not configured (NJT_USERNAME/NJT_PASSWORD are unset, blank or still the .env.example placeholder); " +
          "no realtime poll is attempted.",
      },
      503,
    );
  await advance(page, 15_000);
  await advance(page, 15_000);
  await expect(feedCount(page, "njt")).toHaveText("0");
  await expect(status).not.toHaveClass(/error/);
  expect(await status.textContent()).not.toContain("NJT_USERNAME");
  // BUT ONLY THE APP'S OWN 503 IS QUIET. A 502 whose detail says "is not configured" carries an
  // upstream's words (here NJ Transit's body, quoted by the poller), and an upstream's words must
  // not decide the rider's line: it reads the source and the status (failedResponse, H6's residue;
  // the adversarial round of claude/rider-text-residue, its F1).
  ctx.overrides.njt = (route) =>
    json(
      route,
      { detail: "Upstream NJ Transit feed error: NJ Transit returned HTTP 503: Endpoint is not configured" },
      502,
    );
  await advance(page, 15_000);
  await expect(status).toHaveClass(/error/);
  await expect(status).toContainText("NJ Transit: feed unavailable (HTTP 502)");
  expect(await status.textContent()).not.toContain("is not configured");
  // A warming 503 is a different thing and MUST still surface, which is why the
  // quiet arm matches the words rather than the status.
  ctx.overrides.njt = (route) =>
    json(route, { detail: "Feed cache is warming up; try again in a few seconds." }, 503);
  await advance(page, 15_000);
  await expect(status).toHaveClass(/error/);
  await expect(status).toContainText("NJ Transit: Feed cache is warming up");
});

test("36. an NJT marker born from retained data is dim on its first frame, and an open popup keeps up", async ({
  page,
}) => {
  /* THE C2b TREATMENT, for NJ Transit. C2b pins "retained data must never render
     live, not even for one frame" for the subway and drives applyTrains DIRECTLY to
     do it, because refreshAll always runs the stale sweep after the poll it awaited
     and no observable frame sits between them. njt.js carries the same claim in a
     comment on its creation path and had nothing behind it: a review round replaced
     `opacity: markerOpacity(age)` with `opacity: 1` and every tier stayed green.

     THE SECOND HALF is the update path's other unobserved branch: no NJT spec held a
     popup open across a poll, so `if (record.marker.isPopupOpen())
     updatePopupKeepingFocus(...)` never fired, and a rider watching a train's delay
     would have kept reading the first value forever. */
  const ctx = await boot(page, (c) => {
    c.overrides.njt = (route, fixtures) =>
      json(route, fixtures.njtWithSystems({ fetchedAt: fx.FROZEN_S, at: fx.FROZEN_S - 300, ok: false }));
  });
  await waitForReady(page);

  // Every marker is already dim, retention and all, and the rendered inline style is
  // what a rider sees.
  expect(await page.$$eval(".rail-njt", (els) => [...new Set(els.map((el) => el.style.opacity || "1"))]))
    .toEqual(["0.45"]);

  // AND THE DIMMING IS DONE BY THE CONSTRUCTOR, not by the sweep behind it. Drives
  // applyNjt directly with a new train in the same stale system and reads the marker
  // before any sweep can run, which is the only way to see that first frame.
  const born = await page.evaluate(() => {
    const seed = njtTrainRecords.get("NJ_3800").latest;
    applyNjt([...[...njtTrainRecords.values()].map((r) => r.latest), { ...seed, id: "njt:born" }]);
    return njtTrainRecords.get("njt:born").marker.options.opacity;
  });
  expect(born).toBeCloseTo(0.45);

  // The open popup tracks the data. The delay is the field that moves poll to poll
  // while nothing else about the train does, so it is the one to watch.
  ctx.overrides.njt = (route, fixtures) => {
    const body = fixtures.njtWithSystems({ fetchedAt: fx.FROZEN_S + 15 });
    return json(route, {
      ...body,
      trains: body.trains.map((t) => (t.id === "NJ_3800" ? { ...t, delay: -180 } : t)),
    });
  };
  await page.evaluate(() => njtTrainRecords.get("NJ_3800").marker.openPopup());
  await expect(popup(page)).toContainText("4 min late");
  await advance(page, 15_000);
  await expect(popup(page)).toContainText("3 min early");
  expect(await popup(page).textContent()).not.toContain("late");
});

/* 37. H6's RESIDUE, THE RIDER HALF, RENDERED (the 2026-10-12 record's live list; ruled 2026-11-08 by
   Claude, "fix on the page, the status line giving the source and the status, never the detail").
   Each of the five vehicle envelopes answers the page's first poll with the 502 the backend serves
   after a failed first poll, status and detail as backend/tests/test_q10_first_poll_boards.py
   recorded them from H6's stub (one marker in the upstream's reason phrase, one in its body) to
   fixtures/h6_envelope_502s.json. refreshSource printed that detail as the source's error, so the
   line read "trains: All subway feeds failed: 1-7+S: Server error '503 Q10-REASON-PHRASE-MARKER'
   ..." to a rider. Now it reads each source's label, the state and the status (failedResponse), and
   neither marker is anywhere in the document: not in its text, not in an attribute, and not in any
   write the page's live region received during the test, which an observer installed before the
   page loads records (it may record none: the region speaks degraded-set changes, and a source
   that never decoded is in no set; it is there so a future write that carries one fails here).

   THE CONTROL IS THAT THE PAGE RECEIVED THEM: every one of the five responses is read as the page
   got it and carries its marker, so their absence from the document is the page's doing and not a
   harness that served nothing. And A 200 WHOSE BODY IS NOT JSON, a proxy's or a portal's page,
   takes the same words: its parse error quoted the body's first bytes onto the line (the
   adversarial round of claude/rider-text-residue, its F6). NJ Transit's not-configured 503, whose
   words source.quiet still reads, and a 502 whose upstream body says "is not configured", which
   it must not, are test 35's. */
test("37. H6's residue: a vehicle envelope's 502 reaches the status line as its source and status, never its text", async ({
  page,
}) => {
  const served = JSON.parse(readFileSync(join(__dirname, "fixtures", "h6_envelope_502s.json"), "utf8"));
  const KEYS = {
    "/api/subways": "subways",
    "/api/railroads": "railroads",
    "/api/path": "path",
    "/api/ferry": "ferry",
    "/api/njt-trains": "njt",
  };
  const MARKERS = ["Q10-REASON-PHRASE-MARKER", "Q10-RESPONSE-BODY-MARKER", "Q10-RESPON"];
  const DETAIL_WORDS = ["All subway feeds failed", "Upstream", "Server error", "<feed url>", "Unexpected token"];
  expect(Object.keys(served).sort()).toEqual(Object.keys(KEYS).sort());
  await page.addInitScript(() => {
    window.__announced = [];
    new MutationObserver(() => {
      const region = document.getElementById("page-announce");
      const said = region ? region.textContent : "";
      if (said && window.__announced[window.__announced.length - 1] !== said) window.__announced.push(said);
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  const received = Object.keys(KEYS).map((url) =>
    page.waitForResponse((response) => new URL(response.url()).pathname === url),
  );
  const ctx = await boot(page, (c) => {
    for (const [url, key] of Object.entries(KEYS)) {
      c.overrides[key] = (route) => json(route, { detail: served[url].detail }, served[url].status);
    }
  });
  for (const response of await Promise.all(received)) {
    expect(response.status()).toBe(502);
    const { detail } = await response.json();
    expect(MARKERS.some((m) => detail.includes(m)), `${response.url()}: the page received a marker`).toBe(true);
  }
  const status = page.locator("#status");
  const LINE =
    "trains: feed unavailable (HTTP 502); railroad: feed unavailable (HTTP 502); PATH: feed unavailable (HTTP 502); " +
    "ferries: feed unavailable (HTTP 502); NJ Transit: feed unavailable (HTTP 502)";
  await expect(status).toHaveClass(/error/);
  await expect(status).toHaveText(LINE);
  // And on the next poll, the same: the line is the source and the status every time it is built.
  await advance(page, 15_000);
  await expect(status).toHaveText(LINE);

  // A 200 whose body is not JSON, its first bytes a marker: the same words, with its status.
  ctx.overrides.subways = (route) =>
    route.fulfill({ status: 200, contentType: "text/html", body: "Q10-RESPONSE-BODY-MARKER <html>portal</html>" });
  await advance(page, 15_000);
  await expect(status).toHaveText(LINE.replace("trains: feed unavailable (HTTP 502)", "trains: feed unavailable (HTTP 200)"));

  const everywhere = await page.evaluate(() => ({
    html: document.documentElement.outerHTML,
    text: document.documentElement.textContent,
    announced: window.__announced,
  }));
  for (const marker of MARKERS) {
    expect(everywhere.html, `${marker} reached the document's markup`).not.toContain(marker);
  }
  for (const word of [...MARKERS, ...DETAIL_WORDS]) {
    expect(everywhere.text, `the response's own words reached the document's text: ${word}`).not.toContain(word);
    for (const said of everywhere.announced) {
      expect(said, `the response's own words reached the live region: ${word}`).not.toContain(word);
    }
  }
});

test("C2h. subway content ten minutes old behind a fresh poll: ACE alone dims and is named (6.2)", async ({
  page,
}) => {
  // F03'S STATE ON THE MAP. Every group's poll succeeds, so every fetched_at is current,
  // and ACE's provider has been serving the same ten minute old content all along.
  // Before 6.2 the only content clock the client aged by was the ENVELOPE's, which is
  // the oldest header among the groups that decoded: ACE's lag was handed to every
  // group, so both trains dimmed and the line said "trains: as of 10m ago" while the
  // 1-7+S feed was current. Now each group answers for its own clock.
  const ctx = await boot(page);
  await waitForReady(page);
  const status = page.locator("#status");
  await expect(status).not.toHaveClass(/error/);
  // Each body is stamped for the poll that lands it (every 15s), so every POLL age stays
  // near zero and only the content can be what is old.
  let pollAt = fx.FROZEN_S;
  const polled = (over = {}) => fx.subwaysWithSystems({ fetchedAt: pollAt, ...over });
  ctx.overrides.subways = (route) => {
    pollAt += 15;
    return json(route, polled({ aceContentAt: pollAt - 600 }));
  };
  await advance(page, 15_000);

  await expect
    .poll(async () =>
      page.evaluate(() =>
        Object.fromEntries([...trains.entries()].map(([id, r]) => [id, r.marker.options.opacity ?? 1])),
      ),
    )
    .toEqual({ "sub-1": 1, "sub-2": 0.45 });
  // THE THIRD POPULATION, named alone, with its content age, and the current group left
  // out of it.
  await expect(status).toContainText("trains: ACE group as of 10m ago");
  await expect(status).toHaveClass(/error/);
  expect(await status.textContent()).not.toContain("1-7+S");

  // A SECOND GROUP STALE THE OTHER WAY: BDFM's poll stopped five minutes ago. Two
  // populations, two clauses, each carrying its own age. One merged clause would have
  // announced BDFM's five minutes as ACE's ten, or the reverse.
  ctx.overrides.subways = (route) => {
    pollAt += 15;
    const body = polled({ aceContentAt: pollAt - 600 });
    body.systems.BDFM = fx.systemBlock(pollAt - 300, {
      ok: false,
      retainedSince: pollAt - 285,
      routes: ["B"],
    });
    return json(route, body);
  };
  await advance(page, 15_000);
  await expect(status).toContainText("trains: BDFM group as of 5m ago; ACE group as of 10m ago");
});

test("C2i. F03's acceptance, board half: at Prospect Av a lagging group's rows say how old they are, a current group's say nothing (6.2)", async ({
  page,
}) => {
  // THE AUDITOR'S SENTENCE, in a browser: "repeatedly returning an old, valid HTTP-200
  // feed makes its countdowns visibly qualified as stale; other healthy contributors
  // remain distinguishable."
  //
  // THE BOARD IS NOT HAND-WRITTEN. It is the body the real backend served for
  // /api/subway-arrivals/219 in backend/tests/test_f03_boards.py's world: the committed
  // subway capture re-stamped 600 s behind the poll clock on the 1-7+S feed, a copy
  // stamped current on ACE (its trips renamed "h-" so the cross-group dedup keeps
  // both), through the real fetch path, refresh path and ASGI app, at FROZEN_S. It is
  // committed as fixtures/f03_board_219.json and that test fails the moment the backend
  // stops serving it, so the two halves of the acceptance cannot drift apart. Each
  // direction's six rows are three from each group, interleaved.
  const board = require("./fixtures/f03_board_219.json");
  const prospect = { id: "219", name: "Prospect Av", lat: 40.8196, lon: -73.9015, routes: ["2", "5"] };
  // REPEATEDLY is the sentence's other half: from the moment this flips, /219 answers with
  // the backend's NEXT successful poll of the same old bytes, 15 s on (nextF03Poll).
  let repolled = false;
  const ctx = await boot(page, (c) => {
    c.overrides.subwayStops = (route, fixtures) => json(route, [...fixtures.subwayStops(), prospect]);
    c.overrides.subwayArrivals = (route, fixtures) => {
      if (!route.request().url().endsWith("/219")) return json(route, fixtures.subwayArrivals());
      return json(route, repolled ? nextF03Poll(board, 15) : board);
    };
  });
  await page.waitForFunction(
    () => typeof stationRegistry !== "undefined" && stationRegistry.some((row) => row.key === "subway|219"),
  );

  // Selected through the panel, which is docked open at this width; the panel's map
  // sync opens the same station's popup, so one selection puts both surfaces up.
  await page.locator("#stations-search").fill("prospect");
  await page.locator("#stations-results button.station-row").first().click();

  // THE PANEL. Every row from the lagging group carries its age beside its countdown,
  // and every row from the current group carries nothing. A board qualified per
  // ENVELOPE could only mark all twelve or none.
  const rows = page.locator("#stations-detail ul.station-arrivals li");
  const expected = [
    "5 train in 2 minutes, 8:02 AM arrival, as of 10m ago",
    "2 train in 3 minutes, 8:02 AM arrival, as of 10m ago",
    "5 train in 3 minutes, 8:02 AM arrival",
    "2 train in 5 minutes, 8:05 AM arrival",
    "5 train in 10 minutes, 8:09 AM arrival, as of 10m ago",
    "5 train in 12 minutes, 8:11 AM arrival",
    "2 train now, 7:59 AM arrival, as of 10m ago",
    "5 train in 3 minutes, 8:02 AM arrival, as of 10m ago",
    "5 train in 3 minutes, 8:03 AM arrival",
    "2 train in 9 minutes, 8:09 AM arrival",
    "2 train in 9 minutes, 8:09 AM arrival, as of 10m ago",
    "5 train in 12 minutes, 8:12 AM arrival",
  ];
  await expect(rows).toHaveText(expected);
  // The first row is the audit's own "prediction two minutes ahead" from a header ten
  // minutes old: the countdown still counts to it, and the words sit beside it.
  // Each row speaks for itself, so the board's own line has nothing to add.
  await expect(page.locator(".station-detail-stale")).toHaveCount(0);
  // And the spoken board carries the same words on the same rows.
  await expect(page.locator("#stations-announce")).toContainText(
    "Northbound: 5 train in 2 minutes, 8:02 AM arrival, as of 10m ago. " +
      "2 train in 3 minutes, 8:02 AM arrival, as of 10m ago. 5 train in 3 minutes, 8:02 AM arrival.",
  );

  // THE POPUP, the same board through the same helper, rendered as spans beside the
  // countdowns. Asserted as the popup's actual markup, not as a call to the renderer.
  /* MR5: SECTION 5's GRID. The qualifier rides the row's middle cell and the countdown its own, so
     each arrival is three cells; the bucket heading is `.dir`; and the kicker above the title
     carries this station's route marks, normalised by `withoutMarks` (popup.js) because a plate is
     four hundred characters of SVG. The words, the order and the six qualified rows are exactly what
     they were.

     THE MARK TOKEN CARRIES THE PLATE'S OWN ARGUMENTS, which is a reviewer's correction to that
     normaliser: the route it draws, the size the kicker drew it at (17, the design's small mark) and
     the fills it declares. The last two are this board's own colours, the same pair the row badges
     below carry, so a kicker drawing a green 2 or a red 5 fails here rather than reading as
     [mark 2][mark 5] either way; the first is the plate's own backing, which entered the token when
     ruling R3 taught the normaliser to read a fill declared in a `style` attribute.

     AND THE ROUTES ARE SPOKEN (R3): the marks are aria-hidden, so the kicker carries the words in
     A1's visually-hidden class for a rider who cannot see them. Prospect Av serves two routes, which
     is under the cap, so no count is drawn here. */
  const q = ' <span class="arr-qualifier">as of 10m ago</span>';
  // The countdown cell's class is spelled by the CALLER here, not derived from the word, so the
  // accent on a row reading "now" is pinned rather than reproduced: section 5 asks for it and
  // popupArrRowsHtml adds it from formatCountdown's own answer.
  const row = (mark, middle, n, cls = "n") => `<span>${mark}</span>\n<span>${middle}</span>\n<span class="${cls}">${n}</span>`;
  const five = (middle, n, cls) => row('<span class="arr-badge" style="background:#1e8449;color:#ffffff">5</span>', middle, n, cls);
  const two = (middle, n, cls) => row('<span class="arr-badge" style="background:#c0392b;color:#ffffff">2</span>', middle, n, cls);
  await expect(popup(page)).toContainText("Prospect Av");
  await expect(page.locator(".leaflet-popup-content .arr-qualifier")).toHaveCount(6);
  expect(withoutMarks(await popup(page).innerHTML())).toBe(
    '<div class="pk"><span>Subway</span>\n' +
      '<span>[mark 2 17x17 var(--paper),#c0392b,#ffffff][mark 5 17x17 var(--paper),#1e8449,#ffffff]' +
      '<span class="visually-hidden">2, 5</span></span></div>\n' +
      '<div class="pt"><span>Prospect Av</span></div>\n' +
      '<div class="dir">Northbound</div>\n' +
      '<div class="arr">' +
      [five(q, "2 min"), two(q, "3 min"), five("", "3 min"), two("", "5 min"), five(q, "10 min"), five("", "12 min")].join("\n") +
      "</div>\n" +
      '<div class="dir">Southbound</div>\n' +
      '<div class="arr">' +
      [two(q, "now", "n now"), five(q, "3 min"), five("", "3 min"), two("", "9 min"), two(q, "9 min"), five("", "12 min")].join("\n") +
      "</div>\n",
  );

  // REPEATEDLY: the next background refresh is a second successful poll returning the
  // same old, valid 200. The lagging group's rows stay qualified, now from the payload's
  // own clocks (615 s between served_at and observed_at still rounds to 10m), and the
  // current group's rows stay silent, row for row, on both surfaces.
  repolled = true;
  const polled = ctx.counts.subwayArrivals;
  await advance(page, 16_000);
  // advance() returns once the page has consumed every response its move asked for, so the mock's
  // count is final here, and read once rather than polled (a wait on the mock, the third round).
  expect(ctx.counts.subwayArrivals, "the board was polled again").toBeGreaterThan(polled);
  await expect(rows).toHaveText(
    expected.map((line) => (line.endsWith(", as of 10m ago") ? /, as of 10m ago$/ : /arrival$/)),
  );
  await expect(page.locator(".leaflet-popup-content .arr-qualifier")).toHaveCount(6);
});

// The backend's next successful poll of F03's world, `dt` seconds on, as
// test_f03_boards.py's second poll serves it: every poll clock advances, and so does
// every clock the current group dates, while the aged group's header, and so its rows,
// keep the stamp they had. Which clocks are current is read off the served bytes (inside
// 90 s of served_at), so this knows nothing about the groups the board does not say.
function nextF03Poll(board, dt) {
  const next = JSON.parse(JSON.stringify(board));
  const current = (t) => typeof t === "number" && board.served_at - t < 90;
  next.served_at += dt;
  next.fetched_at += dt;
  if (current(next.feed_timestamp)) next.feed_timestamp += dt;
  for (const block of Object.values(next.systems)) {
    if (typeof block.fetched_at === "number") block.fetched_at += dt;
    if (current(block.feed_timestamp)) block.feed_timestamp += dt;
  }
  for (const rows of Object.values(next.directions)) {
    for (const row of rows) if (current(row.observed_at)) row.observed_at += dt;
  }
  return next;
}

/* ---- 6.3: F01, the old GPS observations ------------------------------------------
   C2j is the auditor's acceptance on the map. It renders the /api/railroads body the
   real backend served in backend/tests/test_f01_positions.py's world, committed as
   fixtures/f01_railroads.json, which that test fails the moment the backend stops
   serving, so the two halves of the acceptance cannot drift apart. C2k and C2l are the
   two behaviours one frame cannot show: the per-observation glide freeze (memo D13,
   mutation 5) and the animation tick re-dimming a fix that crosses between polls.
------------------------------------------------------------------------------------ */

const F01_BODY = () => require("./fixtures/f01_railroads.json");

// The design's trip ids (section 3.4, measured in scratch map63 and pinned backend-side
// by test_position_ladder.py): the six the ladder estimates, the eleven it qualifies and
// the twenty-four it draws nothing for.
const F01_ESTIMATED = [
  "6029_2026-06-20", "GO201_26_6187_1", "GO201_26_6188", "GO201_26_6468_2932_METS", "GO201_26_6665",
  "GO201_26_8768",
];
const F01_QUALIFIED = [
  "6017_2026-06-20", "6027_2026-06-20", "GO201_26_6040", "GO201_26_6186_1", "GO201_26_6369_2932_METS",
  "GO201_26_6570", "GO201_26_7766", "GO201_26_7987", "GO201_26_7990_2", "GO201_26_8960", "GO201_26_8971",
];
const F01_ABSENT = [
  "6006_2026-06-20", "GO201_26_6183", "GO201_26_6184", "GO201_26_6269", "GO201_26_6367_2932_METS",
  "GO201_26_6393_2932_METS", "GO201_26_6567", "GO201_26_6664", "GO201_26_6767", "GO201_26_6768",
  "GO201_26_6877", "GO201_26_7583_1", "GO201_26_7585_1", "GO201_26_7713", "GO201_26_7767", "GO201_26_7768",
  "GO201_26_7984", "GO201_26_7985", "GO201_26_8945", "GO201_26_8956", "GO201_26_8957", "GO201_26_8958",
  "GO201_26_8961", "GO201_26_8766",
];

// Boot with the F01 world as /api/railroads, and wait for every one of its markers. The
// other feeds are the stock fixtures, fresh at FROZEN, so the railroad is the only thing
// on the page with anything to say.
async function bootF01(page, serve = (route) => json(route, F01_BODY())) {
  const ctx = await boot(page, (c) => {
    c.overrides.railroads = serve;
  });
  await expect(railroadMarkers(page)).toHaveCount(F01_BODY().data.length);
  return ctx;
}

// Every railroad marker in one pass: its served row's provenance, the age of its own
// observation on the page's clock (computed here from the served values, not by the
// helper under test), its opacity, its glyph, its accessible name and its popup as the
// app renders it.
const f01Markers = (page) =>
  page.evaluate(() => {
    const now = Date.now() / 1000 - (minClockOffset ?? 0);
    const servedAt = sources.railroads.servedAt;
    return [...railroads.values()].map((record) => {
      const t = record.latest;
      return {
        key: `${t.system}|${t.trip_id}`,
        trip: t.trip_id,
        system: t.system,
        provenance: t.provenance,
        age: typeof t.observed_at === "number" ? servedAt - t.observed_at + Math.max(now - servedAt, 0) : null,
        opacity: record.marker.options.opacity ?? 1,
        /* THE BODY AND THE HEAD, READ AS THE DECISIONS THEY ARE. This was
           `querySelector('rect[fill="#fff"]')`, a sniff at a paint value, which MR3's tag
           broke twice over: its outlined body paints with `style="fill: var(--paper)"` so
           there is no #fff to find, and the body is now only one of the three things the mark
           says. railTagSvg writes the state's own words onto the svg's class, so this reads
           the answer rather than an incidental fill, and gains the head for free. `hollow` is
           kept as the old field's name for the assertions below: an outlined body is exactly
           what it used to mean. */
        body: record.marker.getElement().querySelector("svg.rail-tag")?.classList.contains("rail-tag-outlined")
          ? "outlined"
          : "solid",
        head: record.marker.getElement().querySelector("svg.rail-tag")?.classList.contains("rail-head-filled")
          ? "filled"
          : "outlined",
        hollow: !!record.marker.getElement().querySelector("svg.rail-tag-outlined"),
        name: record.marker._a11yName,
        popup: railroadPopup(record),
      };
    });
  });

// The backend's next successful poll of the F01 world, `dt` seconds on, with the
// provider's own stamps (every row's observed_at) left exactly where they were: the
// railroad stays healthy by every system clock while its rows' observations age, which
// is the state F01 is about.
function nextF01Poll(body, dt) {
  const next = JSON.parse(JSON.stringify(body));
  next.served_at += dt;
  next.fetched_at += dt;
  if (typeof next.feed_timestamp === "number") next.feed_timestamp += dt;
  for (const block of Object.values(next.systems)) {
    block.fetched_at += dt;
    if (typeof block.feed_timestamp === "number") block.feed_timestamp += dt;
  }
  return next;
}

test("C2j. F01's acceptance, map half: no old fix reads as live, a fresh prediction reads as an estimate, and the 24 absent trains are a count on the status line (6.3)", async ({
  page,
}) => {
  // THE AUDITOR'S SENTENCE, on the map: "a fresh header containing an old vehicle
  // observation never produces an unqualified live-GPS marker; a usable prediction can
  // produce a clearly labeled estimated marker instead." And N2's beside it: "a
  // positioned vehicle the GPS pass rejects is considered by the placement pass, and
  // appears on some surface or on none for a stated reason."
  //
  // THE BODY IS NOT HAND-WRITTEN: it is the committed LIRR and Metro-North captures,
  // served by the real backend in this suite's frozen time, the LIRR header on the poll
  // clock. A HEALTHY railroad: both feeds decoded, nothing retained, so no system clock
  // on the page can tell an old fix apart. Only each row's own observed_at can.
  await bootF01(page);
  const body = F01_BODY();
  const markers = await f01Markers(page);
  const lirr = markers.filter((m) => m.system === "LIRR");
  const mnr = markers.filter((m) => m.system === "MNR");
  const tally = (list) => list.reduce((acc, m) => ({ ...acc, [m.provenance]: (acc[m.provenance] ?? 0) + 1 }), {});
  // One marker per served row: LIRR's 38 fixes, 6 estimates and 56 placements, and
  // Metro-North's 33 fixes and 3 placements.
  expect(markers).toHaveLength(body.data.length);
  expect(tally(lirr)).toEqual({ reported: 38, estimated: 6, placed: 56 });
  expect(tally(mnr)).toEqual({ reported: 33, placed: 3 });

  /* (a) NO OLD FIX READS AS A LIVE ONE. The acceptance as its own conjunction: no marker whose own
     observation is over 90 s is at full opacity while its popup says nothing about its position...

     MR5 (ruling Q1) CHANGED WHAT A FRESH FIX SAYS, so it changed what "reads as live" looks like.
     This popup used to print `position.compact` from a line of its own and was the app's only
     surface that named a CURRENT fix out loud: a fresh one said "live GPS". It now says nothing,
     because silence means current (memo D9) and every other surface already obeyed that. So the
     tell for "this reads as live" is no longer a bare "live GPS" in the popup, it is the ABSENCE of
     a position line, which is what a fresh one now has. An AGED fix still speaks, and the loop below
     is unchanged. The marker's accessible NAME still says "live GPS" either way, because
     positionClause renders `.spoken` and that is a different surface with a different rule: a name
     has no silence to mean anything with. */
  /* MR5 (the vocabulary): the position is a ROW of section 5's grid now, so the tell is the
     Position row rather than a muted span. Matched on the label AND its value cell, because a row
     is only a row when it has both: `<div class="k">Position</div>\n<div class="v">...` . */
  const POSITION_ROW = /<div class="k">Position<\/div>\n<div class="v">(live GPS|estimated|scheduled|showing|age unknown)/;
  const silent = (m) => !POSITION_ROW.test(m.popup);
  const old = lirr.filter((m) => m.age > 90);
  expect(old.filter((m) => m.opacity === 1 && silent(m))).toEqual([]);
  // ...and each half on its own, because either one missing is F01 back on one surface.
  // EVERY marker over 90 s is dimmed (the 11 qualified fixes and the 53 placements riding
  // a prediction that old), and every one under it, in this healthy railroad, is not.
  expect(old).toHaveLength(64);
  expect(old.filter((m) => m.opacity !== 0.45).map((m) => m.key)).toEqual([]);
  expect(lirr.filter((m) => m.age <= 90).every((m) => m.opacity === 1)).toBe(true);
  expect(mnr.every((m) => m.opacity === 1), "Metro-North dates nothing, and is healthy").toBe(true);
  // EVERY old fix says its age, in its popup and its name, in the same words.
  const qualified = old.filter((m) => m.provenance === "reported");
  expect(qualified.map((m) => m.trip).sort()).toEqual(F01_QUALIFIED);
  for (const m of qualified) {
    const said = m.popup.match(/<div class="k">Position<\/div>\n<div class="v">(live GPS, as of [^<]+ ago)<\/div>/);
    expect(said, `${m.key} popup`).not.toBeNull();
    expect(m.name.endsWith(`, ${said[1]}`), `${m.key}: ${m.name}`).toBe(true);
    expect(m.hollow, `${m.key} is still its own reported position`).toBe(false);
  }
  // The oldest fix on the map is 593 s, "10m": the fifteen-hour one is not drawn at all.
  expect(Math.max(...lirr.filter((m) => m.provenance === "reported").map((m) => m.age))).toBe(593);

  /* AND THE BODY AND THE HEAD, ACROSS ALL 136 MARKERS, which is what MR3 made readable and is
     the point of the brief's 3.1 table. An `estimated` train is an OUTLINED body with a FILLED
     head ("we know where it is going but not exactly where it is"), a `placed` one is outlined
     and outlined, and a `reported` one is solid and filled. BEFORE MR3 THE FIRST TWO WERE THE
     SAME MARK, so this world, which is the acceptance world for exactly that distinction,
     could not see it at all; now it can. */
  const byProvenance = (p) => markers.filter((m) => m.provenance === p);
  for (const m of byProvenance("reported")) {
    expect([m.body, m.head], `${m.key} reported`).toEqual(["solid", "filled"]);
  }
  for (const m of byProvenance("estimated")) {
    expect([m.body, m.head], `${m.key} estimated`).toEqual(["outlined", "filled"]);
  }
  for (const m of byProvenance("placed")) {
    expect([m.body, m.head], `${m.key} placed`).toEqual(["outlined", "outlined"]);
  }
  // A PREMISE, because three empty loops would assert nothing: the capture's own populations,
  // which sum to the 136 the ladder drew.
  expect(byProvenance("reported").length).toBe(71);
  expect(byProvenance("estimated").length).toBe(6);
  expect(byProvenance("placed").length).toBe(59);
  expect(71 + 6 + 59).toBe(markers.length);
  /* And the 27 fresh fixes: filled, bright, SILENT in the popup and "live GPS" in the name.
     MR5 (ruling Q1) is the difference. This read "exactly what they always were: filled, bright,
     'live GPS'", and the popup half of that is what the ruling retires: this was the one surface in
     the app that named a current fix, and it now says nothing at all about position. The NAME still
     says it, because a marker's accessible name renders `.spoken` and silence on a name would say
     nothing rather than mean something.
     ASSERTED AS AN ABSENCE AND A PRESENCE TOGETHER, so this cannot pass on a popup that lost its
     whole position vocabulary: the aged loop above requires the words on every old fix, and this
     requires their absence on every fresh one. Neither half holds alone. */
  const fresh = lirr.filter((m) => m.provenance === "reported" && m.age <= 90);
  expect(fresh).toHaveLength(27);
  expect(fresh.filter((m) => !(silent(m) && !m.hollow && m.name.endsWith(", live GPS")))).toEqual([]);
  // AND THE POPUP REALLY IS A POPUP, not an empty string that is trivially silent. This is the
  // check that separates "says nothing about its position" from "says nothing at all".
  /* MR5: the same EITHER-OR, by the rows' label cells ("Next stop:" lost its colon to the grid's
     column). And either really is the claim: a GPS fix names no stop, so 29 of these fresh trains
     have a Train row and no Next stop row at all. Turning this into an AND while porting it to the
     new grammar failed on exactly those 29, which is the check doing its job on the check. */
  expect(fresh.filter((m) => !/>Train</.test(m.popup) && !/>Next stop</.test(m.popup)).map((m) => m.key)).toEqual([]);

  // (b) A USABLE PREDICTION, A CLEARLY LABELED ESTIMATE INSTEAD: the design's six, hollow,
  // bright (their predictions are 4 or 5 s old), and saying so in the popup and the name.
  const estimates = lirr.filter((m) => m.provenance === "estimated");
  expect(estimates.map((m) => m.trip).sort()).toEqual(F01_ESTIMATED);
  for (const m of estimates) {
    expect(m.popup, m.key).toContain('<div class="k">Position</div>\n<div class="v">estimated from a prediction</div>');
    expect(m.name.endsWith(", estimated from a prediction"), `${m.key}: ${m.name}`).toBe(true);
    expect(m.hollow, m.key).toBe(true);
    expect(m.opacity, m.key).toBe(1);
  }

  // (c) AND THE STATUS LINE SAYS NOTHING, because nothing is wrong. Withholding is
  // LIRR's steady state, not a fault: this world is the committed capture, healthy, with
  // 24 of 68 withheld, so a clause that could RAISE the line would raise it on every poll
  // and map.js would paint the page's status bar in the error class every poll. Design
  // 3.2's rule ("a status line that always says something is a status line nobody
  // reads") is what the withheld clause now obeys, and it rides a raised line instead.
  // REVIEW FIX: this asserted the raised line and its red until the whole-branch review
  // measured what that meant on an ordinary day. frontend/positions.test.js pins the
  // riding, clause by clause; here the acceptance world pins the quiet.
  const status = page.locator("#status");
  await expect(status).not.toHaveClass(/error/);
  await expect(status).not.toContainText("railroad:");

  // (d) AND NOWHERE ELSE (design 4.4 and Q7): the count reaches no marker, no popup and
  // no name, and none of the 24 has a marker, ghost or otherwise.
  for (const m of markers) {
    for (const text of [m.name, m.popup]) {
      expect(text, m.key).not.toMatch(/not shown|last seen|trains? not|position age unavailable/);
    }
  }
  const drawn = new Set(markers.map((m) => m.trip));
  expect(F01_ABSENT.filter((trip) => drawn.has(trip))).toEqual([]);
});

test("C2k. an estimate stops gliding when its own prediction passes 90 s, in a railroad that stays healthy (6.3)", async ({
  page,
}) => {
  // THE DEAD-RECKONING TEST (memo D13, mutation 5). Before 6.3 a glide froze only when a
  // SYSTEM went stale, so a train drawn from an old prediction in a healthy feed slid on
  // along its route for as long as the page stayed open. Here the railroad stays healthy
  // throughout: every poll re-serves the F01 world with its system clocks moved to that
  // poll and every row's own stamp left where it was, so only the observations age.
  //
  // THE LONG STRETCH IS JUMPED (fastForward), not run frame by frame: 136 railroad
  // markers gliding at ten ticks a second make two minutes of runFor longer than a
  // test's budget, and what is under test is where the tick puts the marker once the
  // crossing is behind it, which a jump followed by a second of ticks shows exactly.
  const TRIP = "LIRR|GO201_26_8768"; // estimated: 265 s out of its last stop, 423 s to Jamaica, prediction 4 s old
  let polls = 0;
  await bootF01(page, (route) => json(route, nextF01Poll(F01_BODY(), 15 * polls++)));
  const lat = () => page.evaluate((key) => railroads.get(key).marker.getLatLng().lat, TRIP);
  const start = await lat();
  await advance(page, 20_000);
  const gliding = await lat();
  expect(gliding, "it glides while its prediction is fresh").not.toBe(start);
  // Its prediction was taken 4 s before FROZEN, so it crosses 90 s at FROZEN + 86. Jump
  // past that (the poll that lands on the way still dates the railroad well inside its
  // 90 s), let the tick run, and it must hold still from then on.
  await jump(page, 75_000);
  await advance(page, 1_000);
  const frozen = await lat();
  await advance(page, 10_000);
  expect(await lat(), "and holds still once it is not").toBe(frozen);
  // Where the SYSTEM's deadline alone would put it, which is the dead reckoning.
  const reckoned = await page.evaluate((key) => {
    const t = railroads.get(key).latest;
    const now = Date.now() / 1000 - (minClockOffset ?? 0);
    return trainLatLng(t, glideClock(now, systemStaleAtOf("railroads", t.system)), {})[0];
  }, TRIP);
  expect(reckoned).not.toBe(frozen);
  // The railroad really is healthy, and says so by saying nothing: no age, and no
  // withheld clause either, since that one rides a raised line and never raises one.
  const line = await page.locator("#status").textContent();
  expect(line).not.toMatch(/railroad:/);
  // And the estimate says how old its prediction is now, dimmed like any old observation.
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), TRIP);
  await expect(popup(page)).toContainText(/estimated from a prediction, as of \d+s ago/);
  expect(await page.evaluate((key) => railroads.get(key).marker.options.opacity, TRIP)).toBe(0.45);
});

test("C2l. a fix that crosses 90 s between polls is dimmed by the animation tick, and nothing is said (6.3)", async ({
  page,
}) => {
  // A marker's own observation goes stale by TIME PASSING, exactly as a system does. The
  // tick used to wake the sweeps only when the stale set of SYSTEMS changed, and one fix
  // crossing in a healthy feed changes no system, so it stayed bright until the next
  // poll, up to fifteen seconds late. And it is no membership change either, so the
  // page's live region must say nothing about it.
  await bootF01(page);
  await page.evaluate(() => {
    window.__pageRecords = [];
    new MutationObserver((records) => window.__pageRecords.push(records.length)).observe(
      document.getElementById("page-announce"),
      { childList: true, characterData: true, subtree: true },
    );
  });
  // The oldest LIRR fix still under 90 s at boot: 86 s old, so it crosses 4 s in.
  const edge = await page.evaluate(() => {
    const servedAt = sources.railroads.servedAt;
    let found = null;
    for (const [key, record] of railroads) {
      const t = record.latest;
      if (t.provenance !== "reported" || typeof t.observed_at !== "number") continue;
      const age = servedAt - t.observed_at;
      if (age < 90 && (!found || age > found.age)) found = { key, age };
    }
    return found;
  });
  expect(edge.age).toBe(86);
  const opacity = () => page.evaluate((key) => railroads.get(key).marker.options.opacity ?? 1, edge.key);
  expect(await opacity()).toBe(1);
  const polls = await page.evaluate(() => sources.railroads.fetchedAt);
  await advance(page, 6_000); // past its crossing, and nine seconds before the next poll
  expect(await page.evaluate(() => sources.railroads.fetchedAt), "no poll landed").toBe(polls);
  expect(await opacity(), "dimmed on the tick, not at the next poll").toBe(0.45);
  // AND ITS NAME SAYS WHY ON THE SAME TICK: the sweep that dimmed it re-derived its
  // accessible name, which until then kept the bare "live GPS" of the last poll, so a
  // rider who cannot see the fade heard nothing change until the next poll landed.
  const named = await page.evaluate((key) => {
    const marker = railroads.get(key).marker;
    return { name: marker._a11yName, label: marker.getElement().getAttribute("aria-label") };
  }, edge.key);
  expect(named.name).toMatch(/, live GPS, as of \d+s ago$/);
  expect(named.label, "and it is on the element a screen reader reads").toBe(named.name);
  // Its popup, rendered now, says what the dimming means.
  await page.evaluate((key) => railroads.get(key).marker.openPopup(), edge.key);
  await expect(popup(page)).toContainText("live GPS, as of 92s ago");
  expect(await page.evaluate(() => window.__pageRecords), "one fix aging is not news").toEqual([]);
});

test("C2m. every other system dims, words and freezes one old observation in a healthy feed, not only the railroad (6.3)", async ({
  page,
}) => {
  // MEMO D8: the subway's, buses', PATH's, NJ Transit's and the ferry's positions are
  // QUALIFIED PER OBSERVATION (dimmed, an age in words, the glide frozen), and C2j to C2l
  // serve only the railroad. Here every feed is healthy, each envelope fresh at FROZEN,
  // and in each system one vehicle's OWN observation is 120 s old beside a sibling whose
  // observation is fresh. No system clock can dim, word or freeze that vehicle; only its
  // row's observed_at can. Each system has its own call sites for all three
  // (vehicleMarkerAge at every opacity site; subwayGlideAt, pathGlideAt and njtPointFor for
  // the freeze), and a site that read its system alone passes every spec above this one.
  const OLD = fx.FROZEN_S - 120;
  const old = (row) => ({ ...row, observed_at: OLD });
  // PATH's stock trains carry no anchors, so here both glide Newark to World Trade Center
  // over an hour (pathAdvanced's segment, stretched as C2e stretches it), p-2 from a trip
  // update 120 s old.
  const pathBody = () => {
    const body = fx.path();
    const glide = {
      latitude: 40.71271, longitude: -74.01193, stop_id: "26734", stop_name: "World Trade Center",
      prev_lat: 40.73454, prev_lon: -74.16375, prev_time: fx.FROZEN_S - 60, next_time: fx.FROZEN_S + 3600,
    };
    return { ...body, trains: body.trains.map((t) => ({ ...t, ...glide, ...(t.id === "p-2" ? { observed_at: OLD } : {}) })) };
  };
  await boot(page, (c) => {
    c.overrides.buses = (route, f) => {
      const body = f.buses();
      return json(route, { ...body, data: body.data.map((b) => (b.id === "MTA NYCT_101" ? old(b) : b)) });
    };
    c.overrides.subways = (route, f) => {
      const body = f.subways();
      return json(route, { ...body, data: body.data.map((t) => (t.trip_id === "sub-1" ? old(t) : t)) });
    };
    c.overrides.path = (route) => json(route, pathBody());
    c.overrides.njt = (route, f) => {
      const body = f.njt();
      return json(route, { ...body, trains: body.trains.map((t) => (t.id === "NJ_3800" ? old(t) : t)) });
    };
    c.overrides.ferry = (route, f) => {
      const body = f.ferry();
      return json(route, { ...body, boats: body.boats.map((b) => (b.id === "H1" ? { ...old(b), updated_at: OLD } : b)) });
    };
  });
  await waitForReady(page);
  const read = () =>
    page.evaluate(() => {
      const one = (records, key, popupOf) => {
        const record = records.get(key);
        const at = record.marker.getLatLng();
        return {
          opacity: record.marker.options.opacity ?? 1,
          name: record.marker._a11yName,
          at: [at.lat, at.lng],
          popup: popupOf(record),
        };
      };
      return {
        bus: one(buses, "MTA NYCT_101", busPopup),
        busFresh: one(buses, "MTA NYCT_102", busPopup),
        subway: one(trains, "sub-1", trainPopup),
        subwayFresh: one(trains, "sub-2", trainPopup),
        path: one(pathTrainRecords, "p-2", pathTrainPopup),
        pathFresh: one(pathTrainRecords, "p-1", pathTrainPopup),
        njt: one(njtTrainRecords, "NJ_3800", njtTrainPopup),
        ferry: one(ferryBoatRecords, "H1", ferryBoatPopup),
        ferryFresh: one(ferryBoatRecords, "H3", ferryBoatPopup),
      };
    });
  const AGED = ["bus", "subway", "path", "njt", "ferry"];
  const before = await read();

  // (a) DIMMED, each by its own observation, beside a sibling that is not.
  for (const key of AGED) expect(before[key].opacity, key).toBe(0.45);
  for (const key of ["busFresh", "subwayFresh", "pathFresh", "ferryFresh"]) expect(before[key].opacity, key).toBe(1);

  // (b) ITS AGE IN WORDS, in its popup and at the end of its name, the same answer: the
  // popup's words and the name's spoken form differ only in a placement's parentheses.
  const words = {
    bus: "live GPS",
    subway: "scheduled position (no GPS)",
    path: "scheduled position (no GPS)",
    njt: "estimated from a prediction",
    ferry: "live GPS",
  };
  const spoken = { ...words, subway: "scheduled position, no GPS", path: "scheduled position, no GPS" };
  for (const key of AGED) {
    expect(before[key].popup, key).toContain(`${words[key]}, as of 2m ago`);
    expect(before[key].name.endsWith(`, ${spoken[key]}, as of 2m ago`), `${key}: ${before[key].name}`).toBe(true);
  }
  // ...and on neither a fresh sibling nor the status line: no SYSTEM here is old.
  for (const key of ["busFresh", "subwayFresh", "pathFresh", "ferryFresh"]) {
    expect(before[key].name, key).not.toContain("as of");
  }
  expect(await page.locator("#status").textContent()).not.toContain("as of");

  // (c) THE GLIDE FROZEN AT THE OBSERVATION'S DEADLINE: ten seconds of animation ticks,
  // and the gliding systems' old vehicles have not moved while their fresh siblings have...
  await advance(page, 10_000);
  const after = await read();
  for (const key of ["subway", "path", "njt"]) expect(after[key].at, `${key} holds still`).toEqual(before[key].at);
  for (const key of ["subwayFresh", "pathFresh"]) expect(after[key].at, `${key} glides`).not.toEqual(before[key].at);
  // ...and each old one is not where its system's deadline alone would put it now, which is
  // the dead reckoning a per-system freeze would draw.
  const reckoned = await page.evaluate(() => {
    const now = Date.now() / 1000 - (minClockOffset ?? 0);
    const at = (t, staleAt) => trainLatLng(t, glideClock(now, staleAt), {});
    const sub = trains.get("sub-1").latest;
    return {
      subway: at(sub, subwaySystemStaleAt(sub)),
      path: at(pathTrainRecords.get("p-2").latest, pathSystemStaleAt()),
      njt: at(njtTrainRecords.get("NJ_3800").glide, njtSystemStaleAt()),
    };
  });
  for (const key of ["subway", "path", "njt"]) expect(reckoned[key], key).not.toEqual(after[key].at);
});

test("C2n. a retained train is drawn as it was before: an LIRR placement stays hollow, holds still and links no station (6.3)", async ({
  page,
}) => {
  // RETENTION FREEZES A TRAIN WHERE IT WAS (C2), AND STAMPS OVER HOW IT WAS DRAWN: every
  // carried row arrives `retained` (feeds/shared.py _stamp_retained), whatever it was
  // served as before. The first cut of 6.3 read `retained` as a fix, so in any LIRR or
  // Metro-North outage every placed or estimated train with anchors snapped to its NEXT
  // stop (the coordinates its row carries), re-skinned to the filled glyph that says GPS
  // and offered "Also here" for a station it had not reached, for the whole retention
  // window: the dead reckoning C2 exists to prevent. Each record now remembers the
  // provenance its train was served with, and a retained train is drawn from that.
  const KEY = "LIRR|lirr-placed-1";
  const JAMAICA = [40.7005, -73.8095]; // its next stop, and its row's latitude/longitude
  // The LIRR placement with the anchors the poller carries forward from a second poll on.
  const gliding = (fixtures) =>
    fixtures.railroads().data.map((t) =>
      t.system === "LIRR"
        ? { ...t, prev_lat: 40.69, prev_lon: -73.79, prev_time: fx.FROZEN_S - 120, next_time: fx.FROZEN_S + 180 }
        : t,
    );
  const ctx = await boot(page, (c) => {
    c.overrides.railroads = (route, fixtures) => json(route, fixtures.railroadsWithSystems({ data: gliding(fixtures) }));
  });
  await waitForReady(page);
  const read = () =>
    page.evaluate((key) => {
      const record = railroads.get(key);
      const at = record.marker.getLatLng();
      return {
        at: [at.lat, at.lng],
        /* THE BODY AND THE HEAD, READ AS THE DECISIONS THEY ARE. This was
           `querySelector('rect[fill="#fff"]')`, a sniff at a paint value, which MR3's tag
           broke twice over: its outlined body paints with `style="fill: var(--paper)"` so
           there is no #fff to find, and the body is now only one of the three things the mark
           says. railTagSvg writes the state's own words onto the svg's class, so this reads
           the answer rather than an incidental fill, and gains the head for free. `hollow` is
           kept as the old field's name for the assertions below: an outlined body is exactly
           what it used to mean. */
        body: record.marker.getElement().querySelector("svg.rail-tag")?.classList.contains("rail-tag-outlined")
          ? "outlined"
          : "solid",
        head: record.marker.getElement().querySelector("svg.rail-tag")?.classList.contains("rail-head-filled")
          ? "filled"
          : "outlined",
        hollow: !!record.marker.getElement().querySelector("svg.rail-tag-outlined"),
        provenance: record.latest.provenance,
        popup: railroadPopup(record),
        name: record.marker._a11yName,
      };
    }, KEY);
  await advance(page, 5_000);
  const healthy = await read();
  expect(healthy.provenance).toBe("placed");
  expect(healthy.hollow).toBe(true);
  expect(healthy.popup, "gliding toward Jamaica, not on it").not.toContain("Also here");

  // LIRR fails from the next poll: its block freezes at its last decode, retention began
  // at FROZEN + 15, and the backend re-serves its last rows stamped `retained`, each keeping
  // the clock it was observed at.
  ctx.overrides.railroads = (route, fixtures) => {
    const body = fixtures.railroadsWithSystems({
      data: gliding(fixtures),
      fetchedAt: fx.FROZEN_S + 15,
      lirrAt: fx.FROZEN_S,
      lirrOk: false,
      lirrRetainedSince: fx.FROZEN_S + 15,
    });
    body.data = body.data.map((t) =>
      t.system === "LIRR" ? { ...t, observed_at: fx.FROZEN_S - 5, provenance: "retained" } : t,
    );
    return json(route, body);
  };
  await advance(page, 11_000);
  await expect.poll(async () => (await read()).provenance).toBe("retained");
  const held = await read();
  expect(held.hollow, "still the glyph that says no GPS").toBe(true);
  // AND STILL AN OUTLINED HEAD, which is the half the old fill sniff could not see: a retained
  // PLACEMENT never had a trusted heading, so retention must not hand it one.
  expect([held.body, held.head], "a retained placement is drawn as the placement it was").toEqual([
    "outlined",
    "outlined",
  ]);
  expect(held.at, "not jumped to its next stop").not.toEqual(JAMAICA);
  expect(held.popup, "no link to a station it has not reached").not.toContain("Also here");
  expect(held.popup).toContain("showing last known");
  expect(held.name).toMatch(/, showing last known, as of \d+s ago$/);
  // And it holds still from there: its system's freeze is retained_since.
  await advance(page, 10_000);
  const later = await read();
  expect(later.at, "frozen where retention found it").toEqual(held.at);
  expect(later.hollow).toBe(true);
});
