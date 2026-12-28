/* ROWS FIRST: WHAT A RIDER SEES WHEN A SYSTEM'S FIRST ROWS ARE APPLIED BEFORE ITS ROUTES TABLE.

   REPAIRED BY RELEASE 2'S STEP 4c (docs/design/static-refresh.md, "Open at the build" items 88 and 95; Ben's
   ruling of 2026-12-18): a routes table's first load redraws its system's marks then, name, tag and fill. Until
   that step these tests were pinned AS BUILT: a mark drawn before its table wore the fallback until its
   system's next poll, a railroad's name healing before its tag (B1e), and a PATH diamond's fill never healed at
   all (B1b, the 2026-10-12 audit's A12).

   The boot order (tests/e2e/mock.js) keeps every spec that does not hold a table out from booting into
   this world (clock.spec.js K2c's switch and the specs whose table answers 503 boot into it on purpose): a
   source's first answer waits until the page has nothing else in flight, the routes tables included. The world is real all
   the same (a production page has no such order: its rows and its tables race), so it is pinned here, with
   one routes table's request held in a DECK until the rows are drawn, and released then.

   A DECK, NOT THE ORDER'S SWITCH, and the measurement is why. These tests were first written with
   ctx.bootOrder = false and the routes answer on a latch; with every railroad routes answer held back
   1000 ms, four of the six failed, because the switch leaves EVERY system's first rows to the machine, so
   in that page the railroad's rows beat their table too, and the railroad's marks differed from the
   default boot's in B1b, B1c, B1d and B1f. That is the class this branch removes, inside its own tests. A
   deck is a wrapper of window.fetch that holds a call unanswered until the spec releases it and then hands
   it to the tracked fetch (stations.spec.js A1u's and busroute.spec.js A7i's decks answer theirs
   themselves), so the fetch tracker does not see it while it is held, and the order, which waits for every
   TRACKED fetch out to be a source's, delivers every system's first rows after every other table and the
   alerts, as in the default boot, and the one held table's system ahead of it. Nothing here moves the clock
   while the deck holds its call, so no deadline is near it (clock.js's header).

   B1a TO B1d AND B1f READ THE MARKS AT SIX MOMENTS and hold them to a default boot's at the same moments,
   booted in a context of its own with the order in place, so "differs" and "the same" are measured against
   the page and not against a literal: rows drawn with the table still out; the table loaded, the clock not
   moved; one second later; after one poll; after two; after three. B1e reads the railroad tags at its own
   moments, against run 840's Received markup, a literal on purpose. And B1a to B1d each pin the fallback look
   itself at the first moment (the route's id, or the ferry's "Unassigned route", where the name goes, and the
   fallback colour), so two pages that are equally wrong cannot pass.

   WHAT IS ALREADY PINNED ELSEWHERE, from a 503 rather than a held answer, and not pinned twice here:
   markers.spec.js A2c, that a PATH train's NAME moves to the table's on a poll after the table lands
   (the label is recomputed every poll); A2j, that an NJ Transit train's name, branch fill and code move to
   the table's on a poll after it lands; and smoke.spec.js 25, that a ferry boat's FILL moves to its route's
   colour on the first ferry poll after its routes land. What none of them pins, and these do: that every part
   of a mark is redrawn WHEN its table first loads and not at a poll (the second moment, the clock not moved),
   for the railroad, PATH, the ferry and NJ Transit alike.

   B1f, the subway, was never a gap and has no redraw: nothing on its marks comes from its routes table at draw
   time, and it says so at every moment. */
const { test, expect } = require("@playwright/test");
const { installMocks, json, latch } = require("./mock");
const fx = require("./fixtures/api");
const { advance, freeze, settle, settleHolding } = require("./clock");

const POLL_MS = 15_000;
const MOMENTS = [
  "rows drawn, table out",
  "table loaded, clock not moved",
  "one second later",
  "after one poll",
  "after two polls",
  "after three polls",
];

// The stock fixtures' counts (pins.spec.js's boot): every system's first rows applied.
const stockCounts = (page) =>
  page.waitForFunction(
    () =>
      trains.size === 2 &&
      buses.size === 2 &&
      railroads.size === 2 &&
      pathTrainRecords.size === 2 &&
      ferryBoatRecords.size === 3 &&
      njtTrainRecords.size === 4,
  );

/* EVERY MARK THAT IS NOT A BUS (P6b's set), each with an identity that does not depend on its look: a
   vehicle by its system and registry key, anything else (a station, AirTrain) by its name. */
const snapshot = (page) =>
  page.evaluate(() => {
    const registries = { subway: trains, railroad: railroads, path: pathTrainRecords, ferry: ferryBoatRecords, njt: njtTrainRecords };
    const ids = new Map();
    for (const [system, registry] of Object.entries(registries)) {
      for (const [key, record] of registry) ids.set(record.marker.getElement(), `${system}:${key}`);
    }
    return [...document.querySelectorAll(".leaflet-marker-icon:not(.bus-marker)")]
      .map((el) => ({ id: ids.get(el) || `other:${el.getAttribute("aria-label")}`, name: el.getAttribute("aria-label"), html: el.innerHTML }))
      .sort((a, b) => a.id.localeCompare(b.id));
  });

// The ids whose name or markup differ between two reads of the same moment, sorted.
function differing(reference, read) {
  const byId = new Map(reference.map((mark) => [mark.id, mark]));
  const ids = new Set([...reference.map((m) => m.id), ...read.map((m) => m.id)]);
  return [...ids]
    .filter((id) => {
      const a = byId.get(id);
      const b = read.find((m) => m.id === id);
      return !a || !b || a.name !== b.name || a.html !== b.html;
    })
    .sort();
}

/* THE SIX MOMENTS. `held` is the routes table and its deck's release on the rows-first page, null on the
   default boot, whose second read is its first again (nothing moves). */
async function sixMoments(page, held) {
  const reads = [await snapshot(page)];
  if (held) {
    await held.release();
    await page.waitForFunction((name) => staticTables.get(name).loaded, held.table);
  }
  await settle(page);
  reads.push(await snapshot(page));
  for (const ms of [1_000, POLL_MS - 1_000, POLL_MS, POLL_MS]) {
    await advance(page, ms);
    reads.push(await snapshot(page));
  }
  for (const [i, read] of reads.entries()) expect(read.length, `${MOMENTS[i]}: every mark that is not a bus`).toBe(21);
  return reads;
}

// The default boot, in a context of its own (its own clock, its own mock), read at the six moments.
async function defaultBoot(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await installMocks(page);
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await stockCounts(page);
  await settle(page);
  const reads = await sixMoments(page, null);
  await context.close();
  return reads;
}

/* THE DECK: the page's calls to one path held, unanswered and unseen by the fetch tracker, until the spec
   releases them; then each goes on to the tracked fetch, and so to mock.js. Registered after installMocks,
   so it wraps the tracker's own window.fetch: Chromium runs init scripts in the order they were added,
   though Playwright leaves the order undefined, so the deck records whether the window.fetch it wraps is
   already a wrapper rather than the browser's own (`afterTracker`; only clock.js reads the tracker itself),
   and rowsFirst() asserts it, so a flipped order fails at once instead of hanging. */
const ROUTES_PATH = {
  subwayRoutes: "/api/subway-routes",
  railroadRoutes: "/api/railroad-routes",
  pathRoutes: "/api/path-routes",
  ferryRoutes: "/api/ferry-routes",
  njtRoutes: "/api/njt-routes",
};
async function installRoutesDeck(page, path) {
  await page.addInitScript((held) => {
    const tracked = window.fetch;
    let open;
    const native = /\[native code\]/.test(Function.prototype.toString.call(tracked));
    const deck = { calls: 0, afterTracker: !native, opened: new Promise((resolve) => (open = resolve)) };
    deck.release = () => open();
    window.__routesDeck = deck;
    window.fetch = function fetch(input, init) {
      const url = String(input && input.url ? input.url : input);
      if (new URL(url, location.href).pathname !== held) return tracked.call(window, input, init);
      deck.calls += 1;
      return deck.opened.then(() => tracked.call(window, input, init));
    };
  }, path);
}

/* THE ROWS-FIRST BOOT: `table`'s request held in the deck, the boot order in place for everything else,
   and the page settled, every system's first rows applied and nothing tracked out. */
async function rowsFirst(page, table, setup = () => {}) {
  setup(await installMocks(page));
  await installRoutesDeck(page, ROUTES_PATH[table]);
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  expect(await page.evaluate(() => window.__routesDeck.afterTracker), "the deck wraps the fetch tracker's window.fetch").toBe(true);
  await stockCounts(page);
  await settle(page);
  expect(await page.evaluate(() => window.__routesDeck.calls), `the page asked for ${table}, and the deck holds it`).toBe(1);
  expect(await page.evaluate((name) => staticTables.get(name).loaded, table), `${table} is still out`).toBe(false);
  return { release: () => page.evaluate(() => window.__routesDeck.release()), table };
}

// Which marks differ at each moment, as one object, so a failure shows the whole table.
const differences = (reference, reads) => Object.fromEntries(MOMENTS.map((moment, i) => [moment, differing(reference[i], reads[i])]));

// A mark's look, as a rider reads it off the page: its name, each text in its svg, and each fill.
const look = (read, id) => {
  const mark = read.find((m) => m.id === id);
  return {
    name: mark.name,
    texts: [...mark.html.matchAll(/<text[^>]*>([^<]*)<\/text>/g)].map((m) => m[1]),
    fills: [...mark.html.matchAll(/fill(?:="|: )(#[0-9a-fA-F]{3,6})/g)].map((m) => m[1]),
  };
};

/* WHICH MARKS DIFFER AT EACH MOMENT: `ids` at the first `moments` moments, and none after. */
const differAt = (ids, moments) => Object.fromEntries(MOMENTS.map((moment, i) => [moment, i < moments ? [...ids].sort() : []]));

test("B1a. a railroad train drawn before its routes table is redrawn when the table loads, not at its next poll", async ({
  page,
  browser,
}) => {
  const reference = await defaultBoot(browser);
  const reads = await sixMoments(page, await rowsFirst(page, "railroadRoutes"));
  const [lirr, mnr] = ["railroad:LIRR|lirr-placed-1", "railroad:MNR|mnr-gps-1"];
  // The table's first load redraws both: from then on each is the default boot's.
  expect(differences(reference, reads)).toEqual(differAt([lirr, mnr], 1));
  // The fallback: the route's id where its code and name go, on the README's neutral.
  expect(look(reads[0], lirr)).toEqual({
    name: "LIRR route 1, train 521, next stop Jamaica, Outbound, scheduled position, no GPS",
    texts: ["L", "1"],
    fills: ["#6d6e71"],
  });
  expect(look(reads[0], mnr)).toEqual({ name: "Metro-North route 1, train 1797, live GPS", texts: ["M", "1"], fills: ["#6d6e71", "#ffffff"] });
  // And the default boot's, which the page wears from the table's first load on.
  expect(look(reference[0], lirr)).toEqual({
    name: "LIRR Babylon Branch, train 521, next stop Jamaica, Outbound, scheduled position, no GPS",
    texts: ["L", "BAB"],
    fills: ["#00985F"],
  });
  expect(look(reference[0], mnr)).toEqual({ name: "Metro-North Hudson, train 1797, live GPS", texts: ["M", "HUD"], fills: ["#009B3A", "#1a1a1a"] });
});

test("B1b. a PATH diamond drawn before its routes table is redrawn when the table loads (the ledger's A12)", async ({
  page,
  browser,
}) => {
  const reference = await defaultBoot(browser);
  const reads = await sixMoments(page, await rowsFirst(page, "pathRoutes"));
  const trains = ["path:p-1", "path:p-2"];
  // applyPath re-icons a train only when its route id or its rows' stamp moves (frontend/systems/path.js),
  // and a table's landing moves neither: as built, the FILL stayed the fallback's at all six moments.
  expect(differences(reference, reads)).toEqual(differAt(trains, 1));
  expect(look(reads[0], "path:p-1")).toEqual({
    name: "PATH route 862, PATH, next stop World Trade Center, To New York, scheduled position, no GPS",
    texts: [],
    fills: ["#546e7a"],
  });
  for (const [i, read] of reads.entries()) {
    for (const id of trains) {
      const [mine, theirs] = [look(read, id), look(reference[i], id)];
      expect(mine.fills, `${MOMENTS[i]}: ${id} in PATH_FALLBACK_COLOR only while the table is out`).toEqual([i ? "#d93a30" : "#546e7a"]);
      expect(theirs.fills, `${MOMENTS[i]}: the default boot's ${id} in its route's colour`).toEqual(["#d93a30"]);
      expect(mine.name === theirs.name, `${MOMENTS[i]}: ${id}'s name is the table's from its first load on`).toBe(i >= 1);
    }
  }
});

test("B1c. a ferry boat drawn before its routes table is redrawn when the table loads, not at its next poll", async ({
  page,
  browser,
}) => {
  const reference = await defaultBoot(browser);
  const reads = await sixMoments(page, await rowsFirst(page, "ferryRoutes"));
  // H1 and H2 have routes; H3 has none and is the fallback on both pages, so it never differs.
  expect(differences(reference, reads)).toEqual(differAt(["ferry:H1", "ferry:H2"], 1));
  expect(look(reads[0], "ferry:H1")).toEqual({ name: "Unassigned route, NYC Ferry, boat H201, under way", texts: [], fills: ["#78909c"] });
  expect(look(reads[0], "ferry:H2")).toEqual({ name: "Unassigned route, NYC Ferry, boat H202, at dock", texts: [], fills: ["#78909c"] });
  expect(look(reference[0], "ferry:H1").name).toBe("East River, NYC Ferry, boat H201, under way");
  expect(look(reference[0], "ferry:H1").fills).not.toEqual(["#78909c"]);
});

test("B1d. an NJ Transit train drawn before its routes table is redrawn when the table loads, not at its next poll", async ({
  page,
  browser,
}) => {
  const reference = await defaultBoot(browser);
  const reads = await sixMoments(page, await rowsFirst(page, "njtRoutes"));
  // NJ_3800 and NJ_6633 are on routes 9 and 2; njt:9001 and njt:9002 are on route 17, which is on no
  // routes table, so they are the fallback on both pages (markers.spec.js A2j pins route 17's tag).
  expect(differences(reference, reads)).toEqual(differAt(["njt:NJ_3800", "njt:NJ_6633"], 1));
  expect(look(reads[0], "njt:NJ_3800")).toEqual({
    name: "NJ Transit route 9, NJ Transit, train 3800, to New York, next stop New York Penn Station, 4 min late, estimated from a prediction",
    texts: ["NJ", "9"],
    fills: ["#6d6e71"],
  });
  expect(look(reads[0], "njt:NJ_6633")).toEqual({
    name: "NJ Transit route 2, NJ Transit, train 6633, to Hackettstown, next stop Hoboken, scheduled position, no GPS",
    texts: ["NJ", "2"],
    fills: ["#6d6e71"],
  });
  expect(look(reference[0], "njt:NJ_3800").texts).toEqual(["NJ", "NEC"]);
  expect(look(reference[0], "njt:NJ_6633").texts).toEqual(["NJ", "MNBTN"]);
});

/* RUN 840'S P6b, PRODUCED EXACTLY. CI's push run 840 (50078004549) on main at fd4742c, attempt 1, job
   frontend-e2e (154390766705): pins.spec.js P6b failed with "busZoom/othersMarkup moved", both railroad tags
   received in the fallback (its log's lines 729 and 740, copied here byte for byte) while their names were
   already the table's. Attempt 2 re-ran that job and passed. The order that gives it: the railroads' rows,
   then their routes table, then ANOTHER system's first answer (the ferry's here, held on a latch),
   then pins.spec.js's boot's advance(page, 1000) and P6b's read. The page re-derives a railroad marker's
   name in the stale sweep at the end of a poll round (refreshAll's tail, frontend/map.js), which runs once
   every source that round fired has answered (here the ferry, the boot round's last), and re-skinned its
   tag only when the railroads' own rows were applied again, so the name healed a poll before the tag did.
   Since Step 4c both are redrawn when the table lands, before the ferry has answered, and what run 840
   received is what this page never shows. */
const RUN_840_RECEIVED = [
  {
    cls: "leaflet-interactive leaflet-marker-icon rail-lirr rail-tag-marker rail-tag-outlined",
    name: "LIRR Babylon Branch, train 521, next stop Jamaica, Outbound, scheduled position, no GPS",
    html: "<svg viewBox=\"0 0 24 30\" width=\"24\" height=\"30\" class=\"rail-tag rail-tag-outlined rail-head-outlined\" aria-hidden=\"true\" focusable=\"false\"><rect x=\"0.6\" y=\"0.6\" width=\"22.8\" height=\"11.8\" style=\"fill: var(--paper); stroke: var(--ink)\" stroke-width=\"1.2\"></rect><line x1=\"11\" y1=\"0.6\" x2=\"11\" y2=\"12.4\" style=\"stroke: var(--ink)\" stroke-width=\"1.2\"></line><rect x=\"11.6\" y=\"9.9\" width=\"11.8\" height=\"2.5\" fill=\"#6d6e71\"></rect><text x=\"5.5\" y=\"8.9\" text-anchor=\"middle\" font-family=\"Archivo, system-ui, sans-serif\" font-size=\"8\" font-weight=\"800\" letter-spacing=\"0.01\" style=\"fill: var(--ink)\">L</text><text x=\"17.5\" y=\"8.9\" text-anchor=\"middle\" font-family=\"Archivo, system-ui, sans-serif\" font-size=\"8\" font-weight=\"800\" letter-spacing=\"0.01\" style=\"fill: var(--ink)\">1</text><line x1=\"12\" y1=\"13\" x2=\"12\" y2=\"16.5\" style=\"stroke: var(--ink)\" stroke-width=\"1\"></line><circle cx=\"12\" cy=\"21\" r=\"3\" style=\"fill: var(--paper); stroke: var(--ink)\" stroke-width=\"1.4\"></circle></svg>",
  },
  {
    cls: "leaflet-interactive leaflet-marker-icon rail-mnr rail-tag-marker rail-tag-solid",
    name: "Metro-North Hudson, train 1797, live GPS",
    html: "<svg viewBox=\"0 0 24 30\" width=\"24\" height=\"30\" class=\"rail-tag rail-tag-solid rail-head-filled\" aria-hidden=\"true\" focusable=\"false\"><rect x=\"-0.5\" y=\"-0.5\" width=\"25\" height=\"14\" style=\"fill: var(--paper)\" opacity=\"0.9\"></rect><rect x=\"0\" y=\"0\" width=\"11\" height=\"13\" style=\"fill: var(--ink)\"></rect><rect x=\"11\" y=\"0\" width=\"13\" height=\"13\" fill=\"#6d6e71\"></rect><text x=\"5.5\" y=\"8.9\" text-anchor=\"middle\" font-family=\"Archivo, system-ui, sans-serif\" font-size=\"8\" font-weight=\"800\" letter-spacing=\"0.01\" style=\"fill: var(--paper)\">M</text><text x=\"17.5\" y=\"8.9\" text-anchor=\"middle\" font-family=\"Archivo, system-ui, sans-serif\" font-size=\"8\" font-weight=\"800\" letter-spacing=\"0.01\" fill=\"#ffffff\">1</text><line x1=\"12\" y1=\"13\" x2=\"12\" y2=\"16.5\" style=\"stroke: var(--ink)\" stroke-width=\"1\"></line><path d=\"M 12 15.5 L 17 24.5 L 12 22 L 7 24.5 Z\" style=\"fill: var(--ink); stroke: var(--paper)\" stroke-width=\"1\" transform=\"rotate(210 12 21)\"></path></svg>",
  },
];
// The two railroad tags as P6b reads a marker: classes, name and markup.
const railroadTags = (page) =>
  page.evaluate(() =>
    ["LIRR|lirr-placed-1", "MNR|mnr-gps-1"].map((key) => {
      const el = railroads.get(key).marker.getElement();
      return {
        cls: [...el.classList].filter((c) => c !== "leaflet-zoom-animated").sort().join(" "),
        name: el.getAttribute("aria-label"),
        html: el.innerHTML,
      };
    }),
  );

test("B1e. a railroad's name and its tag are redrawn together when its table loads, whatever else its poll round waits for (run 840's P6b)", async ({
  page,
}) => {
  // The railroad routes' request in the deck, and the ferry's first answer on a latch, which the order
  // releases to its override with the other five and the override holds: so the railroads' rows, then
  // their table, then the ferry's first answer, run 840's order.
  const ferry = latch();
  const ctx = await installMocks(page);
  await installRoutesDeck(page, ROUTES_PATH.railroadRoutes);
  ctx.overrides.ferry = async (route, fixtures) => {
    await ferry.held;
    return json(route, fixtures.ferry());
  };
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  expect(await page.evaluate(() => window.__routesDeck.afterTracker), "the deck wraps the fetch tracker's window.fetch").toBe(true);
  await page.waitForFunction(() => railroads.size === 2);
  await settleHolding(page, { sources: ["ferry"], fetches: 1 });
  const rowsOnly = await railroadTags(page);
  expect(rowsOnly.map((tag) => tag.name), "the rows, the table out: the route's id in each name").toEqual([
    "LIRR route 1, train 521, next stop Jamaica, Outbound, scheduled position, no GPS",
    "Metro-North route 1, train 1797, live GPS",
  ]);
  await page.evaluate(() => window.__routesDeck.release());
  await page.waitForFunction(() => staticTables.get("railroadRoutes").loaded);
  await settleHolding(page, { sources: ["ferry"], fetches: 1 });
  const healed = await railroadTags(page);
  expect(healed.map((tag) => tag.name), "the table loaded, the clock not moved: the table's names").toEqual(RUN_840_RECEIVED.map((tag) => tag.name));
  expect(healed.map((tag) => look([{ id: "t", ...tag }], "t").texts), "and its codes").toEqual([["L", "BAB"], ["M", "HUD"]]);
  ferry.release();
  await stockCounts(page);
  await advance(page, 1_000); // pins.spec.js's boot's last step, before P6b reads
  const read = await railroadTags(page);
  expect(read, "what P6b reads").toEqual(healed);
  for (const [i, tag] of read.entries()) expect(tag.html, "never run 840's Received markup").not.toBe(RUN_840_RECEIVED[i].html);
  // The railroads' next poll, at +15 s, has nothing left to redraw.
  await advance(page, POLL_MS - 1_000);
  expect(await railroadTags(page)).toEqual(healed);
});

test("B1f. the subway's first rows ahead of its routes table draw the same marks at every moment", async ({ page, browser }) => {
  // No gap: a subway train's mark takes nothing from /api/subway-routes when it is drawn. Pinned so that a
  // mark that came to depend on it would show here as a difference, at the moment it began to.
  const reference = await defaultBoot(browser);
  const reads = await sixMoments(page, await rowsFirst(page, "subwayRoutes"));
  expect(differences(reference, reads)).toEqual(differAt([], 0));
});

test("B1j. and its trains take their track when the table loads, not at their next poll (item 102)", async ({ page }) => {
  // The one thing they do take from the table: until it loads, each cuts straight from stop to stop.
  const held = await rowsFirst(page, "subwayRoutes");
  const onTrack = () => page.evaluate(() => [...trains.values()].map((record) => !!record.latest._route));
  const before = await onTrack();
  expect(before.length).toBeGreaterThan(0);
  expect(before).toEqual(before.map(() => false));
  await held.release();
  await page.waitForFunction(() => staticTables.get("subwayRoutes").loaded);
  await settle(page);
  expect(await onTrack(), "the clock not moved").toEqual(before.map(() => true));
});

/* ---------------- the redraw's own edges (ruling 88) ---------------- */

test("B1g. a redraw that throws leaves the table loaded and its loader settled, and the next poll draws the marks", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const held = await rowsFirst(page, "pathRoutes");
  await page.evaluate(() => {
    window.__applyPath = applyPath;
    applyPath = () => {
      throw new Error("a redraw that throws");
    };
  });
  await held.release();
  await page.waitForFunction(() => staticTables.get("pathRoutes").loaded);
  await settle(page);
  expect(look(await snapshot(page), "path:p-1").fills, "the redraw could not run").toEqual(["#546e7a"]);
  expect(await page.evaluate(() => pathRouteLines.getLayers().length), "the table's lines stand").toBeGreaterThan(0);
  await page.evaluate(() => {
    applyPath = window.__applyPath;
  });
  await advance(page, POLL_MS);
  expect(look(await snapshot(page), "path:p-1").fills, "the next poll drew it").toEqual(["#d93a30"]);
  await advance(page, POLL_MS);
  expect(await page.evaluate(() => window.__routesDeck.calls), "a loader that settled asks no more").toBe(1);
  expect(errors).toEqual([]);
});

test("B1h. a popup open on a train drawn before its routes table says the table's name when it loads, focus kept", async ({ page }) => {
  const held = await rowsFirst(page, "railroadRoutes");
  await page.evaluate(() => railroads.get("LIRR|lirr-placed-1").marker.openPopup());
  await page.locator(".leaflet-popup-close-button").focus();
  const popup = () => page.locator(".leaflet-popup-content").textContent();
  expect(await popup()).not.toContain("Babylon Branch");
  await held.release();
  await page.waitForFunction(() => staticTables.get("railroadRoutes").loaded);
  await settle(page);
  expect(await popup()).toContain("Babylon Branch");
  expect(await page.evaluate(() => document.activeElement.className)).toBe("leaflet-popup-close-button");
});

test("B1i. rows of another stamp than the table that loads are not named by it: the redraw joins as every poll does", async ({ page }) => {
  // The table's first answer is a newer publication's than the rows on screen were decoded under. The redraw
  // runs, and joins nothing: the marks keep the fallback until rows and table name one stamp (item 33).
  const [OLD, NEW] = ["a1a1a1a1a1a1a1a1", "b2b2b2b2b2b2b2b2"];
  let ctx;
  const held = await rowsFirst(page, "njtRoutes", (mocks) => {
    ctx = mocks;
    ctx.stamps.njt = NEW;
    ctx.rows.njt = OLD;
  });
  ctx.overrides.njtRoutes = (route, fixtures) => json(route, fixtures.njtRoutes(), 200, { "X-Static-Generations": `njt=${NEW}` });
  await held.release();
  await page.waitForFunction(() => staticTables.get("njtRoutes").loaded);
  await settle(page);
  const fallback = { texts: ["NJ", "9"], fills: ["#6d6e71"] };
  expect(look(await snapshot(page), "njt:NJ_3800")).toMatchObject(fallback);
  ctx.rows.njt = NEW;
  await advance(page, 2 * POLL_MS);
  await settle(page);
  expect(look(await snapshot(page), "njt:NJ_3800")).toMatchObject({ texts: ["NJ", "NEC"], fills: ["#DD3439"] });
});
