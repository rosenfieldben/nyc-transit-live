// A3: the bus route line follows the POPUP, not the click.
//
// The defect these specs close was recorded twice in earlier phases and had no owning
// surface until this one: the route-line draw was bound to the marker's `click` event,
// so it was triggered by a gesture rather than by the state that gesture produced. Any
// other way of opening the popup drew nothing, and a rider got a popup describing a
// route with no route on the map.
//
// Same hermetic harness as the rest of the suite.

const { test, expect } = require("@playwright/test");
const { installMocks, json, latch } = require("./mock");
const { expectPopupState } = require("./popup");
const { pressView } = require("./views");

/* FOLLOW-UP 1: A CLICK ON A BUS HAPPENS AT CITY, because below City zoom a bus is display:none,
   out of the accessibility tree and out of the click path, and the map opens at 12. A7c and A7f
   dispatch a click on the marker's element, which skips hit testing, so at the opening zoom they
   went on passing by clicking a bus no mouse could reach, after smoke 7 had already moved to City
   for exactly this reason; the review of that follow-up found the two readers of "click a bus"
   and only one of them had learned. So both go to City first, and the dispatch refuses an
   undrawn target rather than trusting the view. */
const clickBus = (page, id) =>
  page.evaluate((busId) => {
    const el = buses.get(busId).marker.getElement();
    if (getComputedStyle(el).display === "none") throw new Error(`bus ${busId} is not drawn at zoom ${map.getZoom()}`);
    el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window }));
  }, id);
const fx = require("./fixtures/api");
const { freeze, advance, settle } = require("./clock");
const { expectState } = require("./state");

async function open(page) {
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  /* THE VEHICLE REGISTRIES THEMSELVES, NOT A COUNT OF ICONS (the de-flake branch's second round).
     This counted vehicle icons past five, and every spec that calls it then reads ONE registry once
     (a bus, a subway train). MR3 round 4 had already narrowed the count to vehicles, after
     crosslink.spec.js A3a went red in CI over an empty `railroads`; but the stock fixture draws
     fifteen vehicles, so six of any kind met it with the registry a spec reads still empty, which is
     a11y A1y's race in this file. escape, markers and vanish already wait on state.js's witness;
     this does too, with the fifteen seconds the count had. */
  await expectState(page, "every vehicle system loaded", "opening the map", { timeout: 15_000 });
}

// How many polylines are currently in the bus route layer. Asked of Leaflet rather than
// of the DOM because the lines are canvas-rendered and have no elements to count.
// Read through routeState() below, the one reader of the layer (the sixth round found two).
const drawnLines = async (page) => (await routeState(page)).lines;

/* EVERYTHING A SUPERSEDED ROUTE COULD LEAVE ON SCREEN, read in one evaluate: the line, the claim on
   it, and the banner. A read made before any page time checks the same facts the samples after it
   do (the fifth round found those first reads checking the line alone). */
const routeState = (page) =>
  page.evaluate(() => {
    let lines = 0;
    busRouteLayer.eachLayer(() => { lines += 1; });
    return { lines, shown: shownBusRoute, bannerHidden: document.getElementById("route-banner").hidden };
  });

const firstBusId = (page) => page.evaluate(() => [...buses.keys()][0]);

test("A7a. a popup opened WITHOUT a click still draws the route", async ({ page }) => {
  // THE DEFECT, DIRECTLY. openPopup is what every non-mouse path uses: a keyboard
  // activation, the station panel's map sync, anything programmatic. Before this change
  // it opened the popup and drew nothing at all, because only the click handler drew.
  await installMocks(page);
  await open(page);

  expect(await drawnLines(page), "no line before anything is opened").toBe(0);

  const id = await firstBusId(page);
  await page.evaluate((busId) => buses.get(busId).marker.openPopup(), id);
  await expectPopupState(page, { registry: "buses", key: id }, true);

  await expect.poll(async () => drawnLines(page), { timeout: 5_000 }).toBeGreaterThan(0);
  // And the banner that names the route appears with it, since the two are one surface.
  await expect(page.locator("#route-banner")).toBeVisible();
  await expect(page.locator("#route-banner-label")).toContainText("Bus route");
});

test("A7b. closing the popup clears the line and the banner", async ({ page }) => {
  await installMocks(page);
  await open(page);

  const id = await firstBusId(page);
  await page.evaluate((busId) => buses.get(busId).marker.openPopup(), id);
  await expect.poll(async () => drawnLines(page)).toBeGreaterThan(0);

  await page.evaluate((busId) => buses.get(busId).marker.closePopup(), id);
  await expect.poll(async () => drawnLines(page)).toBe(0);
  await expect(page.locator("#route-banner")).toBeHidden();
});

test("A7c. a mouse open draws the line exactly once, and does not draw then clear", async ({ page }) => {
  // THE DOUBLE-FIRE HUNT. Moving the draw to popupopen while leaving the old click
  // handler in place would have drawn twice for a mouse rider, and because a same-bus
  // re-click CLOSES the popup, the pair would have raced a draw against a clear on a
  // single gesture. Counting fetches is the sharp instrument: two draws for one open is
  // two requests for one rider action, whatever the map ends up looking like.
  const ctx = await installMocks(page);
  await open(page);

  await pressView(page, "view-city");
  const id = await firstBusId(page);
  const before = ctx.counts.busRoute ?? 0;

  // A click event on the marker element, at the zoom where a mouse could make it: Leaflet's own
  // click handling end to end, though not the hit test, which D7b and smoke 7 hold.
  await clickBus(page, id);
  await expectPopupState(page, { registry: "buses", key: id }, true);
  await expect.poll(async () => drawnLines(page), { timeout: 5_000 }).toBeGreaterThan(0);

  // Settle, then count. One open, one fetch. Settled on the page and moved 300 ms on the PAGE's clock:
  // the sleep that stood here was 300 ms of real time under a paused clock, so a second route fetch
  // the app deferred to a timer or a frame never went out inside it and the count read 1 (the second
  // round, with that duplicate added to a scratch copy of the app: it passed the sleep and fails here).
  await advance(page, 300);
  expect(
    (ctx.counts.busRoute ?? 0) - before,
    "one open must produce exactly one route fetch",
  ).toBe(1);

  // AND THE LINE IS STILL THERE. A draw-then-clear race leaves zero lines while the
  // popup is open, which is precisely the state the fetch count alone cannot see.
  expect(await drawnLines(page), "the line must survive the gesture that drew it").toBeGreaterThan(0);
  await expect(page.locator("#route-banner")).toBeVisible();
});

test("A7d. opening a different bus replaces the line rather than losing it", async ({ page }) => {
  // THE ORDERING TRAP. Leaflet closes the OLD popup before opening the new one, so the
  // close handler for bus A runs after bus B has begun. Without an ownership check, A's
  // close would wipe B's line and the rider would be left with a popup naming a route
  // and no route drawn: the original defect, reintroduced from the other end.
  await installMocks(page);
  await open(page);

  const ids = await page.evaluate(() => {
    const seen = [];
    for (const [id, record] of buses) {
      if (record.latest && record.latest.route_id) seen.push(id);
      if (seen.length === 2) break;
    }
    return seen;
  });
  expect(ids.length, "the fixture must have two buses with routes").toBe(2);

  await page.evaluate((busId) => buses.get(busId).marker.openPopup(), ids[0]);
  await expect.poll(async () => drawnLines(page)).toBeGreaterThan(0);
  const firstLabel = await page.locator("#route-banner-label").textContent();

  await page.evaluate((busId) => buses.get(busId).marker.openPopup(), ids[1]);
  // Through the harness helper, which is the only thing in this suite that knows a
  // closing popup lingers in the DOM. The first draft of this line hand-rolled the
  // workaround and the draft before that died on strict mode; see tests/e2e/popup.js.
  await expectPopupState(page, { registry: "buses", key: ids[1] }, true);
  // And the one it replaced is genuinely closed, which the document could not tell us.
  await expectPopupState(page, { registry: "buses", key: ids[0] }, false);

  // A line is still drawn, and the banner names the SECOND bus's route.
  await expect.poll(async () => drawnLines(page), { timeout: 5_000 }).toBeGreaterThan(0);
  await expect(page.locator("#route-banner")).toBeVisible();
  const secondLabel = await page.locator("#route-banner-label").textContent();
  expect(secondLabel, "the banner must name the newly opened bus's route").not.toBe(firstLabel);
});

test("A7e. Leaflet closes the old popup BEFORE opening the new one", async ({ page }) => {
  // THE ASSUMPTION THE OWNERSHIP CHECK RESTS ON, pinned because the check itself cannot
  // be reached today. Mutation testing said so plainly: removing busRouteOwnedBy leaves
  // all four specs above green, because this ordering means bus A's clear always lands
  // before bus B's draw and an unconditional clear is therefore harmless.
  //
  // Rather than delete a guard that encodes a real invariant, or keep one while claiming
  // it catches something it cannot, the invariant is asserted directly. If a future
  // Leaflet fires popupopen before popupclose, this fails, and on that day the ownership
  // check stops being belt and starts being the only thing standing between a rider and
  // a popup that names a route with no route drawn.
  await installMocks(page);
  await open(page);

  const ids = await page.evaluate(() => {
    const seen = [];
    for (const [id, record] of buses) {
      if (record.latest && record.latest.route_id) seen.push(id);
      if (seen.length === 2) break;
    }
    return seen;
  });

  const order = await page.evaluate(async ([a, b]) => {
    const events = [];
    const first = buses.get(a).marker;
    const second = buses.get(b).marker;
    first.on("popupclose", () => events.push("close:first"));
    second.on("popupopen", () => events.push("open:second"));
    first.openPopup();
    events.length = 0; // ignore the first open; only the transition is under test
    second.openPopup();
    return events;
  }, ids);

  expect(order, "the close must be recorded before the open").toEqual(["close:first", "open:second"]);
});

test("A7f. hiding the Buses layer preserves the route line, and showing it brings it back", async ({ page }) => {
  // THE REGRESSION THE popupopen MOVE INTRODUCED, found by review. Unchecking Buses
  // removes every bus marker, and Leaflet closes any popup on a removed layer, so the
  // close handler read a layer toggle as a rider dismissing the popup and destroyed the
  // line. Re-checking could not bring it back: the geometry was gone and only a fresh
  // fetch would restore it. On the pre-A3 tree the line survived both ways.
  await installMocks(page);
  await open(page);
  await pressView(page, "view-city");

  const id = await firstBusId(page);
  await clickBus(page, id);
  await expect.poll(async () => drawnLines(page), { timeout: 5_000 }).toBeGreaterThan(0);
  const drawn = await drawnLines(page);

  // Hide the layer the way a rider does.
  await page.locator("#toggle-buses").click();
  expect(await drawnLines(page), "hiding the layer must not DESTROY the line").toBe(drawn);
  // The banner is honest about the line being off screen while the layer is hidden.
  await expect(page.locator("#route-banner")).toBeHidden();

  // And show it again.
  await page.locator("#toggle-buses").click();
  expect(await drawnLines(page), "showing the layer brings the same line back").toBe(drawn);
  await expect(page.locator("#route-banner")).toBeVisible();

  // No refetch was needed: the geometry was preserved, not re-requested.
  const shown = await page.evaluate(() => (shownBusRoute ? shownBusRoute.routeId : null));
  expect(shown, "the route is still the one the rider chose").not.toBeNull();
});

/* A ROUTE RESPONSE HELD UNTIL THE SPEC LETS IT GO. A7g and A7h each need the route fetch still in
   flight at a moment they choose, and both used to get that window from a 600 ms delay in the mock.
   A delay is real time racing the spec: under load the spec takes longer than 600 ms to reach the
   assertion that the fetch is in flight, the response has landed, and that premise fails (the flake
   list's A7g row, "found it already drawn"). A latch has no clock to lose to. */
function holdRoutes(ctx) {
  const { held, release } = latch();
  ctx.overrides.busRoute = async (route, fixtures) => {
    await held;
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split("/").pop());
    return json(route, { ...fixtures.busRoute(), route: id });
  };
  return release;
}

test("A7g. a reassignment landing mid-fetch does not draw the route the bus just left", async ({ page }) => {
  // THE OTHER HALF OF THE REASSIGNMENT GUARD. applyBuses already cleared the line when a
  // poll moved the DRAWN bus to a different route, but between the popup opening and the
  // geometry landing there is a fetch in flight and nothing drawn yet. A reassignment
  // arriving in that window passed the old check untouched, the fetch completed, and the
  // rider got the previous route's line under a banner naming it, for a bus that was no
  // longer on it. Measured before the fix: {lines: 1, label: "Bus route M15"}.
  //
  // The hold is what makes the window exist at all. Without it the fetch resolves before
  // any poll could land and this spec would pass on a race it never entered.
  const ctx = await installMocks(page);
  const releaseRoute = holdRoutes(ctx);
  await open(page);

  const id = await firstBusId(page);
  const wasOn = await page.evaluate((busId) => buses.get(busId).latest.route_id, id);
  await page.evaluate((busId) => buses.get(busId).marker.openPopup(), id);
  await expectPopupState(page, { registry: "buses", key: id }, true);

  // The window is real: claimed by this bus, with nothing drawn yet. Asserted rather
  // than assumed, because if the fetch had already landed the rest of this spec would be
  // testing the drawn case that was never broken.
  const inFlight = await page.evaluate(() => ({ pending: pendingBusId, shown: shownBusRoute }));
  expect(inFlight, `the route fetch for ${wasOn} must still be in flight`).toEqual({
    pending: id,
    shown: null,
  });

  // The poll lands, moving this bus to another route.
  await page.evaluate((busId) => {
    applyBuses([{ ...buses.get(busId).latest, route_id: "REASSIGNED" }]);
  }, id);
  // And only now does the old route's geometry come back.
  releaseRoute();

  // And the superseded geometry never reaches the map.
  //
  // WAITED FOR AND THEN SAMPLED, NOT POLLED, and the first draft of this spec got it
  // wrong in a way worth recording: expect.poll(...).toBe(0) passed on its very first
  // read, before the response existed, so it stayed green with the fix reverted.
  // The wait is what makes the response part of the test, and it is on the PAGE: the fetch
  // tracker (clock.js) counts the route fetch and its body read until showBusRoute's
  // continuation, the guard and the draw it decides, has run. It used to be a wait on the
  // response reaching the network layer, which says nothing about the page having read it.
  // advance() settles first, which waits for the route fetch and its body read and the continuation
  // that decides the draw, and then moves the page's clock 100 ms, so a draw the app deferred to a
  // frame or a timer has run too: under the paused clock the ten samples alone run none of those
  // (the second round). Under the reverted guard the line appears at the first sample.
  // Read once the continuation has run and before any page time passes, so a superseded draw the app
  // would remove again on a later frame or timer is still seen; then the 100 ms, after which a draw it
  // deferred to a frame or a timer is seen (the third round kept both). A draw made and removed inside
  // the 100 ms is out of reach of both reads. The first read checks the claim and the banner too.
  await settle(page);
  expect(await routeState(page), "the superseded geometry must never reach the map (before any page time)").toEqual({
    lines: 0,
    shown: null,
    bannerHidden: true,
  });
  await advance(page, 100);
  // The route fetch was made, once: read after the page consumed it, so the mock's handler has run.
  // waitForResponse used to say that much, implicitly (the third round). That it was held until
  // releaseRoute() is the in-flight premise's job, above.
  expect(ctx.counts.busRoute, "the popup asked for the old route's geometry, once").toBe(1);
  for (let i = 0; i < 10; i++) {
    expect(await drawnLines(page), `the superseded geometry must never reach the map (sample ${i})`).toBe(0);
  }
  expect(await page.evaluate(() => shownBusRoute), "nothing may claim the line").toBe(null);
  await expect(page.locator("#route-banner"), "and no banner names the route it left").toBeHidden();
});

test("A7h. hiding the Buses layer mid-fetch discards the route rather than banner-ing it", async ({ page }) => {
  // ROUND 2 CAUGHT THIS IN A7f's OWN FIX. Ownership is two states, not one: drawn, and a
  // fetch in flight with nothing drawn yet. A7f's guard preserved both, and preserving
  // the pending one also skipped the sequence bump that supersedes the fetch, so hiding
  // the layer mid-fetch let the response run to completion against a layer no longer on
  // the map. Measured on that tree: {lines: 1, bannerHidden: false, label: "Bus route
  // M15", busesChecked: false}, a banner naming a route for a popup the rider cannot see.
  //
  // A7f (the drawn case) and this spec (the pending case) are the two halves and must
  // both hold: the first says the geometry SURVIVES a layer toggle, this one says a fetch
  // that was still in the air does NOT come back to life behind it.
  const ctx = await installMocks(page);
  const releaseRoute = holdRoutes(ctx);
  await open(page);

  const id = await firstBusId(page);
  await page.evaluate((busId) => buses.get(busId).marker.openPopup(), id);
  await expectPopupState(page, { registry: "buses", key: id }, true);

  // The window is real: claimed, with nothing drawn. Without this the spec could run
  // entirely after the fetch and would be testing A7f again rather than its blind spot.
  expect(
    await page.evaluate(() => ({ pending: pendingBusId, shown: shownBusRoute })),
    "the route fetch must still be in flight",
  ).toEqual({ pending: id, shown: null });

  // The rider hides the layer while the fetch is in the air. This is the real control,
  // not a direct call: the defect ran through Leaflet's own `remove: this.closePopup`.
  await page.locator("#toggle-buses").click();

  releaseRoute();
  // On the page, as A7g's: the route fetch and its body read settled, the continuation and anything
  // it deferred to a frame or a timer run.
  await settle(page);
  expect(await routeState(page), "a superseded fetch must not draw or announce (before any page time)").toEqual({
    lines: 0,
    shown: null,
    bannerHidden: true,
  });
  await advance(page, 100);
  expect(ctx.counts.busRoute, "the popup asked for the route's geometry, once").toBe(1);
  for (let i = 0; i < 10; i++) {
    expect(await routeState(page), `a superseded fetch must not draw or announce (sample ${i})`).toEqual({
      lines: 0,
      shown: null,
      bannerHidden: true,
    });
  }

  // And showing the layer again brings back a map with no phantom route on it.
  await page.locator("#toggle-buses").click();
  // Read once the page has applied whatever showing the layer starts, before any page time and again
  // after 100 ms of it, as above: a phantom left standing is seen by the first read, one a frame or a
  // timer draws within the 100 ms by the second; one drawn and removed inside the 100 ms by neither.
  await settle(page);
  expect(await routeState(page), "nothing reappears when the layer comes back (before any page time)").toEqual({
    lines: 0,
    shown: null,
    bannerHidden: true,
  });
  await advance(page, 100);
  expect(await drawnLines(page), "nothing reappears when the layer comes back").toBe(0);
  await expect(page.locator("#route-banner")).toBeHidden();
});

/* ---- N3: a superseded route fetch's error body may not disown the live one ----
   The bus half of F12, recorded as N3 in the audit ledger and fixed on
   claude/release1-small-fixes. showBusRoute's error branch read its detail line, a
   SECOND await, and cleared pendingBusId with no sequence re-check between them, so
   a 503 belonging to a route the rider had already left answered busRouteOwnedBy
   FALSE for a request that was still in flight. That is exactly the ownership
   question applyBuses asks before clearing a line whose bus was reassigned, and the
   comment there records the hole as closed.

   Headers and body are delivered separately for the reason A1u states at length: a
   whole late response is caught by the guard that already existed, so a spec built
   on route.fulfill would pass with the fix reverted.
------------------------------------------------------------------------------- */

// The 503 a still-indexing backend really sends, from backend/routes/buses.py.
const INDEXING_DETAIL = "Bus route shapes are still indexing; try again in a minute.";

async function installRouteDeck(page) {
  await page.addInitScript(() => {
    const real = window.fetch.bind(window);
    const deck = { pattern: "/api/bus-route/", holdNext: false, calls: [] };
    window.__deck = deck;
    window.fetch = (input, init) => {
      const url = String(input && input.url ? input.url : input);
      if (!deck.holdNext || !url.includes(deck.pattern)) return real(input, init);
      deck.holdNext = false;
      let sendHeaders;
      let sendBody;
      const headers = new Promise((resolve) => {
        sendHeaders = resolve;
      });
      const body = new Promise((resolve) => {
        sendBody = resolve;
      });
      // `read` and `delivered` say the app asked for this body and the spec handed it over, which is
      // what a read made right after routeBody() relies on (the fifth round): see A7i.
      const call = { url, read: false, delivered: false };
      call.headers = (ok, status) =>
        sendHeaders({
          ok,
          status,
          json: () => {
            call.read = true;
            return body;
          },
        });
      call.body = (payload) => {
        call.delivered = true;
        sendBody(payload);
      };
      deck.calls.push(call);
      return headers;
    };
  });
}

const deckCalls = (page) => page.evaluate(() => window.__deck.calls.length);
const deckState = (page, i) =>
  page.evaluate((n) => ({ read: window.__deck.calls[n].read, delivered: window.__deck.calls[n].delivered }), i);
const holdNextRoute = (page) => page.evaluate(() => {
  window.__deck.holdNext = true;
});
const routeHeaders = (page, i, ok, status) =>
  page.evaluate(([n, o, s]) => window.__deck.calls[n].headers(o, s), [i, ok, status]);
const routeBody = (page, i, payload) =>
  page.evaluate(([n, p]) => window.__deck.calls[n].body(p), [i, payload]);

test("A7i. a superseded route's error body never disowns the fetch still in flight (N3)", async ({
  page,
}) => {
  await installMocks(page);
  await installRouteDeck(page);
  await open(page);

  const [busA, busB] = await page.evaluate(() => [...buses.keys()].slice(0, 2));
  expect(busB, "the fixture must carry a second bus for this to be a race at all").toBeTruthy();

  // Bus A's popup opens and its route fetch is held mid-flight.
  await holdNextRoute(page);
  await page.evaluate((id) => buses.get(id).marker.openPopup(), busA);
  await expect.poll(() => deckCalls(page), { timeout: 10_000 }).toBe(1);
  // A answers 503 HEADERS. Its detail line stays in the air.
  await routeHeaders(page, 0, false, 503);

  // The rider moves to bus B. clearBusRoute bumps the sequence past A's request, and
  // B's own fetch takes the claim.
  await holdNextRoute(page);
  await page.evaluate((id) => buses.get(id).marker.openPopup(), busB);
  await expect.poll(() => deckCalls(page), { timeout: 10_000 }).toBe(2);
  expect(
    await page.evaluate((id) => ({ pending: pendingBusId, owned: busRouteOwnedBy(id) }), busB),
    "B's fetch must be in flight and claimed, or there is no ownership to lose",
  ).toEqual({ pending: busB, owned: true });

  // AND NOW A's DELAYED 503 BODY LANDS, while B's fetch is still in the air.
  await routeBody(page, 0, { detail: INDEXING_DETAIL });

  // READ ONCE BEFORE ANY PAGE TIME, THEN SAMPLED AFTER 100 ms OF IT. settle() cannot see a deck call,
  // so it is not what makes the first read a read of the page after A's continuation. This is: the app
  // asked for A's body and routeBody() delivered it inside its own evaluate (checked here), and the
  // continuation after `await res.json()` is microtasks only, which drain before that evaluate returns
  // (the fifth round). The first read checks every fact the end of the spec checks, so a write the
  // app would undo on a later frame or timer is seen there; the samples after the 100 ms see one it
  // deferred to a frame or a timer; one made and undone inside the 100 ms is out of reach of both.
  // B's call is still held by the deck, which the tracker never sees and which ignores the abort
  // signal, so the 100 ms move does not reach it.
  expect(await deckState(page, 0), "the app read A's body, and the deck delivered it").toEqual({
    read: true,
    delivered: true,
  });
  await settle(page);
  expect(
    await page.evaluate((id) => ({ pending: pendingBusId, owned: busRouteOwnedBy(id), notes: busRouteNotes.size }), busB),
    "B's in-flight request must keep its claim, and A's failure leave no note (before any page time)",
  ).toEqual({ pending: busB, owned: true, notes: 0 });
  await advance(page, 100);
  for (let i = 0; i < 10; i++) {
    expect(
      await page.evaluate((id) => ({ pending: pendingBusId, owned: busRouteOwnedBy(id) }), busB),
      `B's in-flight request must keep its claim (sample ${i})`,
    ).toEqual({ pending: busB, owned: true });
  }
  // And A's failure note never reached the shared map either.
  expect(await page.evaluate(() => busRouteNotes.size), "a stale failure may leave no note").toBe(0);

  // THE CONSEQUENCE, not just the flag: with ownership intact, a reassignment landing
  // now still clears the line B asked for. That is the check applyBuses makes and the
  // one the stale body used to defeat.
  await page.evaluate((id) => {
    applyBuses([{ ...buses.get(id).latest, route_id: "REASSIGNED" }]);
  }, busB);
  expect(
    await page.evaluate(() => ({ pending: pendingBusId, shown: shownBusRoute })),
    "the reassignment must supersede B's fetch rather than pass through it",
  ).toEqual({ pending: null, shown: null });

  // B's geometry lands last of all, and must not draw for a bus that left the route.
  await routeHeaders(page, 1, true, 200);
  await routeBody(page, 1, fx.busRoute());
  // Read with no page time passed, then after 100 ms of it, as above, once the deck has delivered.
  expect(await deckState(page, 1), "the app read B's body, and the deck delivered it").toEqual({
    read: true,
    delivered: true,
  });
  await settle(page);
  expect(await routeState(page), "the superseded geometry must never draw (before any page time)").toEqual({
    lines: 0,
    shown: null,
    bannerHidden: true,
  });
  await advance(page, 100);
  for (let i = 0; i < 10; i++) {
    expect(await drawnLines(page), `the superseded geometry must never draw (sample ${i})`).toBe(0);
  }
  await expect(page.locator("#route-banner")).toBeHidden();
});
