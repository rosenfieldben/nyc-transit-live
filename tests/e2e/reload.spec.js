/* RELEASE 2, STEP 3: THE PAGE'S STAMP AND RELOAD (the design's 3.7, 4.7 and 6.3; rulings 24 to 30).

   Every static answer names the publication it was built from (X-Static-Generations) and every live
   answer the publication its rows were decoded under (static_generations). When a live answer names
   a publication a loaded table does not hold, that loader alone refetches, at the stamped URL the
   answer named, and replaces its tables as a set, saying nothing.

   EVERY ARCHIVE'S RELOAD CAN FIRE IN PRODUCTION SINCE STEP 4c, where the server names all six (NJ
   Transit's alone until then). Each is driven here through fixtures that name a stamp and change it
   (mock.js's ctx.stamps, ctx.rows and ctx.tables), and against the real server, one swap each, by
   tests/contract/reload.contract.spec.js. */
const { test, expect } = require("@playwright/test");
const { installMocks, json, latch, STATIC_ARCHIVES: STATIC_ARCHIVES_OF } = require("./mock");
const fx = require("./fixtures/api");
const { advance, freeze, jump, rawClock, settle, settleHolding } = require("./clock");

const A = "a1a1a1a1a1a1a1a1";
const B = "b2b2b2b2b2b2b2b2";
const C = "c3c3c3c3c3c3c3c3";
const ARCHIVES = ["subway", "railroad_LIRR", "railroad_MNR", "path", "ferry", "njt", "airtrain"];
const STAMPED_A = Object.fromEntries(ARCHIVES.map((archive) => [archive, A]));
const POLL_MS = 15_000;

// Every [lat, lon] pair and every `lat` in a payload moved a little north (an odd fraction of a
// degree, so no moved point lands on another fixture point), so a drawn coordinate names its
// publication.
const NORTH = 0.0012345;
const moved = (value) =>
  Array.isArray(value) && value.length === 2 && value.every((x) => typeof x === "number")
    ? [value[0] + NORTH, value[1]]
    : Array.isArray(value)
      ? value.map(moved)
      : value && typeof value === "object"
        ? Object.fromEntries(Object.entries(value).map(([k, v]) => [k, k === "lat" ? v + NORTH : moved(v)]))
        : value;

// A publication's stations, renumbered: every id gains a suffix and every station moves north,
// one station (the last) is gone and one is new. Names are kept, as a renumbering keeps them.
const renumbered = (stations, keep = () => true) => [
  ...stations.filter((s, i) => !keep(s) || i < stations.length - 1).map((s) => (keep(s) ? { ...moved(s), id: `${s.id}9` } : s)),
  ...stations.filter(keep).slice(0, 1).map((s) => ({ ...moved(s), id: `${s.id}8`, name: `${s.name} Annex` })),
];

async function boot(page, { alerts = null } = {}) {
  const ctx = await installMocks(page);
  Object.assign(ctx.stamps, STAMPED_A);
  Object.assign(ctx.rows, STAMPED_A);
  if (alerts) {
    ctx.overrides.alerts = (route, fixtures) =>
      json(route, {
        ...fixtures.alerts(),
        alerts: alerts(),
        ...(Object.keys(ctx.alertStamps).length && { static_generations: { ...ctx.alertStamps } }),
      });
  }
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await expect
    .poll(async () => page.evaluate(() => [...staticTables.values()].filter((t) => t.loaded).length), { timeout: 15_000 })
    .toBe(11);
  await settle(page);
  return ctx;
}

// The system's drawn state, read from the page: its registry entries, its station markers, its
// lines, and what its tables' stamps are.
async function drawn(page, system) {
  return page.evaluate((sys) => {
    const GROUPS = {
      subway: { prefix: "subway|", stations: stationLayer, lines: [routeLinesLayer], tables: ["subwayStops", "subwayRoutes"] },
      LIRR: { prefix: "LIRR|", stations: lirrStationLayer, lines: [lirrRouteLinesLayer], tables: ["railroadStops", "railroadRoutes"] },
      MNR: { prefix: "MNR|", stations: mnrStationLayer, lines: [mnrRouteLinesLayer], tables: ["railroadStops", "railroadRoutes"] },
      PATH: { prefix: "PATH|", stations: pathStations, lines: [pathRouteLines], tables: ["pathStops", "pathRoutes"] },
      ferry: { prefix: "ferry|", stations: ferryDocks, lines: [ferryRouteLines], tables: ["ferryStops", "ferryRoutes"] },
      NJT: { prefix: "NJT|", stations: njtStations, lines: [njtRouteLines], tables: ["njtStops", "njtRoutes"] },
    };
    const g = GROUPS[sys];
    const point = (p) => [Math.round(p.lat * 1e6) / 1e6, Math.round(p.lng * 1e6) / 1e6];
    const entries = stationRegistry.filter((e) => e.key.startsWith(g.prefix));
    return {
      keys: entries.map((e) => e.key).sort(),
      urls: entries.map((e) => e.arrivalsUrl).sort(),
      registryMarkers: entries.every((e) => g.stations.hasLayer(e.marker)),
      markers: g.stations.getLayers().map((m) => point(m.getLatLng())).sort(),
      lines: g.lines.flatMap((group) => group.getLayers().flatMap((l) => l.getLatLngs().flat(Infinity).map(point))).sort(),
      stamps: g.tables.map((name) => JSON.stringify(staticTableStamps(name))),
    };
  }, system);
}

const round = ([lat, lon]) => [Math.round(lat * 1e6) / 1e6, Math.round(lon * 1e6) / 1e6];
const pointsOf = (payload) => {
  const out = [];
  const walk = (v) => {
    if (Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === "number")) out.push(round(v));
    else if (Array.isArray(v)) v.forEach(walk);
    else if (v && typeof v === "object") Object.values(v).forEach(walk);
  };
  walk(payload);
  return out;
};

/* ---------------- one swap per system with a live envelope ---------------- */

const SYSTEMS = [
  { name: "subway", archive: "subway", stops: "subwayStops", routes: "subwayRoutes", keep: () => true, line: (r) => true },
  { name: "LIRR", archive: "railroad_LIRR", stops: "railroadStops", routes: "railroadRoutes", keep: (s) => s.system === "LIRR", line: (r) => r.system === "LIRR" },
  { name: "MNR", archive: "railroad_MNR", stops: "railroadStops", routes: "railroadRoutes", keep: (s) => s.system === "MNR", line: (r) => r.system === "MNR" },
  { name: "PATH", archive: "path", stops: "pathStops", routes: "pathRoutes", keep: () => true, line: () => true },
  { name: "ferry", archive: "ferry", stops: "ferryStops", routes: "ferryRoutes", keep: () => true, line: () => true },
  { name: "NJT", archive: "njt", stops: "njtStops", routes: "njtRoutes", keep: () => true, line: () => true },
];

for (const sys of SYSTEMS) {
  test(`R1 ${sys.name}. a table swap leaves the new table's markers, entries, lines and URLs, and none of the old`, async ({ page }) => {
    const ctx = await boot(page);
    const before = await drawn(page, sys.name);
    expect(before.keys.length, "the fixture draws this system's stations").toBeGreaterThan(0);
    expect(before.stamps).toEqual(Array(2).fill(JSON.stringify(sys.name === "LIRR" || sys.name === "MNR" ? { railroad_LIRR: A, railroad_MNR: A } : { [sys.archive]: A })));
    expect(before.urls.every((url) => url.endsWith(`?g=${A}`)), "each board's URL carries its own archive's stamp, and no other's").toBe(true);

    // The server swaps this archive's publication, and its rows come with it.
    const stops = renumbered(fx[sys.stops](), sys.keep);
    const routes = fx[sys.routes]().map((r) => (sys.line(r) ? moved(r) : r));
    ctx.tables[sys.stops] = () => stops;
    ctx.tables[sys.routes] = () => routes;
    ctx.stamps[sys.archive] = B;
    ctx.rows[sys.archive] = B;
    const asked = Object.fromEntries(Object.entries(ctx.urls).map(([k, v]) => [k, v.length]));
    await advance(page, POLL_MS);
    await settle(page);

    const after = await drawn(page, sys.name);
    const want = stops.filter(sys.keep);
    const prefix = { subway: "subway|", LIRR: "LIRR|", MNR: "MNR|", PATH: "PATH|", ferry: "ferry|", NJT: "NJT|" }[sys.name];
    expect(after.keys).toEqual(want.map((s) => `${prefix}${s.id}`).sort());
    expect(after.registryMarkers, "every entry's marker is on its layer").toBe(true);
    expect(after.markers).toEqual(want.map((s) => round([s.lat, s.lon])).sort());
    const oldMarkers = new Set(before.markers.map(String));
    expect(after.markers.filter((p) => oldMarkers.has(String(p))), "no marker of the replaced table").toEqual([]);
    const newLines = pointsOf(routes.filter(sys.line).map((r) => r.polylines ?? r.shape));
    expect(after.lines.length, "every new line drawn (a casing and a line each, for the rail families)").toBeGreaterThanOrEqual(newLines.length);
    const oldLines = new Set(before.lines.map(String));
    expect(after.lines.filter((p) => oldLines.has(String(p))), "no line of the replaced payload drawn").toEqual([]);
    expect(new Set(after.lines.map(String))).toEqual(new Set(newLines.map(String)));
    const g = sys.name === "LIRR" ? `${B}-${A}` : sys.name === "MNR" ? `${A}-${B}` : B;
    expect(after.urls.every((url) => url.endsWith(`?g=${B}`)), "every arrivals URL carries the new table's stamp").toBe(true);
    expect(after.stamps.every((s) => s.includes(B))).toBe(true);

    // One request per loader of this archive, at the stamped URL; none for any other archive.
    const since = Object.fromEntries(Object.entries(ctx.urls).map(([k, v]) => [k, v.slice(asked[k] ?? 0)]));
    expect(since[sys.stops].map((u) => new URL(u).search)).toEqual([`?g=${g}`]);
    expect(since[sys.routes].map((u) => new URL(u).search)).toEqual([`?g=${g}`]);
    for (const other of ["subwayStops", "subwayRoutes", "railroadStops", "railroadRoutes", "pathStops", "pathRoutes", "ferryStops", "ferryRoutes", "njtStops", "njtRoutes", "airtrain"]) {
      if (other === sys.stops || other === sys.routes) continue;
      expect(since[other] ?? [], `${other} is not asked again`).toEqual([]);
    }

    // And it stays put: the next polls name B, which the tables hold, so nothing is asked again.
    await advance(page, 2 * POLL_MS);
    expect((ctx.urls[sys.stops] ?? []).length).toBe((asked[sys.stops] ?? 0) + 1);
  });
}

/* ---------------- NJ Transit's renumbering: an id handed to another station ---------------- */

// 2026-11-03's shape: New York Penn 109 -> 105, Newark Penn 112 -> 107, and 109 handed to North
// Elizabeth. Hoboken is gone from this publication.
const NJT_RENUMBERED = () => [
  { id: "105", name: "New York Penn Station", lat: 40.750568, lon: -73.993519, routes: ["9", "2"] },
  { id: "107", name: "Newark Penn Station", lat: 40.734924, lon: -74.164581, routes: ["9"] },
  { id: "109", name: "North Elizabeth", lat: 40.695, lon: -74.2155, routes: ["9"] },
];

function renumber(ctx) {
  ctx.tables.njtStops = () => NJT_RENUMBERED();
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
}

const registryOpen = (page, key) =>
  page.evaluate((k) => stationRegistry.find((e) => e.key === k).marker.openPopup(), key);
const popupText = (page) =>
  page.evaluate(() => {
    const [popup] = openPopupsOnMap();
    const el = popup && popup.getElement ? popup.getElement().querySelector(".leaflet-popup-content") : null;
    return el ? el.textContent.replace(/\s+/g, " ").trim() : null;
  });
const regions = (page) =>
  page.evaluate(() => ({
    stationsAnnounce: document.getElementById("stations-announce").textContent,
    pageAnnounce: document.getElementById("page-announce").textContent,
    stationsStatus: document.getElementById("stations-status").textContent,
  }));
// Count every write to the three live regions from now on (a MutationObserver per region), and keep
// what each write left there.
const watchRegions = (page) =>
  page.evaluate(() => {
    window.__regionWrites = { "stations-announce": 0, "page-announce": 0, "stations-status": 0 };
    window.__regionTexts = { "stations-announce": [], "page-announce": [], "stations-status": [] };
    for (const id of Object.keys(window.__regionWrites)) {
      const el = document.getElementById(id);
      new MutationObserver((records) => {
        window.__regionWrites[id] += records.length;
        window.__regionTexts[id].push(el.textContent);
      }).observe(el, { childList: true, characterData: true, subtree: true });
    }
  });
const regionWrites = (page) => page.evaluate(() => ({ ...window.__regionWrites }));
const regionTexts = (page) => page.evaluate(() => ({ ...window.__regionTexts }));
const panel = (page) =>
  page.evaluate(() => ({
    key: panelStation ? panelStation.key : null,
    url: panelStation ? panelStation.arrivalsUrl : null,
    detail: document.getElementById("stations-detail").textContent,
  }));

test("R2a. an open popup follows its station to its new id and URL, its board kept and focus kept", async ({ page }) => {
  const ctx = await boot(page);
  await registryOpen(page, "NJT|109");
  await settle(page);
  const board = await popupText(page);
  expect(board).toContain("New York Penn Station");
  await page.locator(".leaflet-popup-close-button").focus();
  await watchRegions(page);
  const before = (ctx.urls.njtArrivals ?? []).length;

  renumber(ctx);
  await advance(page, POLL_MS);
  await settle(page);
  // The poll that named B also refreshed the board in the same tick, with its table's stamp, A,
  // before the reload landed: the server answers that 409, never another station's board.
  const meanwhile = (ctx.urls.njtArrivals ?? []).slice(before).map((u) => new URL(u).pathname + new URL(u).search);
  expect(meanwhile.filter((u) => u.startsWith("/api/njt-arrivals/109")).every((u) => u === `/api/njt-arrivals/109?g=${A}`)).toBe(true);
  const asked = (ctx.urls.njtArrivals ?? []).length;

  const open = await page.evaluate(() => ({
    url: openStation && openStation.url,
    station: openStation && openStation.station.id,
    entry: stationRegistry.find((e) => e.marker === openStation.marker)?.key,
    isOpen: openStation.marker.isPopupOpen(),
    focusInPopup: !!popupContaining(document.activeElement),
    focused: document.activeElement.className,
  }));
  expect(open).toEqual({
    url: `/api/njt-arrivals/105?g=${B}`,
    station: "105",
    entry: "NJT|105",
    isOpen: true,
    focusInPopup: true,
    focused: "leaflet-popup-close-button",
  });
  // The last body stays on screen until the new answer lands: no loading line, no error.
  expect(await popupText(page)).toContain("New York Penn Station");
  expect(await popupText(page)).not.toMatch(/Loading|unavailable|409/);
  // It asked its new URL when it moved, and asks it on its cadence; the old id is never asked again.
  const moved = (ctx.urls.njtArrivals ?? []).slice(before).map((u) => new URL(u).pathname + new URL(u).search);
  expect(moved).toContain(`/api/njt-arrivals/105?g=${B}`);
  await advance(page, POLL_MS);
  const since = (ctx.urls.njtArrivals ?? []).slice(asked).map((u) => new URL(u).pathname + new URL(u).search);
  expect(since).toContain(`/api/njt-arrivals/105?g=${B}`);
  expect(since.filter((u) => u.includes("/109")), "no request for an id of the replaced table").toEqual([]);
  expect(await regionWrites(page)).toEqual({ "stations-announce": 0, "page-announce": 0, "stations-status": 0 });
});

test("R2b. the panel's open station follows it too, its last board on screen, nothing said", async ({ page }) => {
  const ctx = await boot(page);
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|109");
  });
  await settle(page);
  const before = await panel(page);
  expect(before.url).toBe(`/api/njt-arrivals/109?g=${A}`);
  const spoken = await regions(page);
  await watchRegions(page);

  renumber(ctx);
  await advance(page, POLL_MS);
  await settle(page);

  const after = await panel(page);
  expect(after.key).toBe("NJT|105");
  expect(after.url).toBe(`/api/njt-arrivals/105?g=${B}`);
  expect(after.detail).toContain("New York Penn Station (NJ Transit)");
  expect(after.detail).not.toMatch(/Loading|unavailable/);
  expect(await regions(page)).toEqual(spoken);
  expect((await regionWrites(page))["stations-announce"]).toBe(0);
  expect((await regionWrites(page))["page-announce"]).toBe(0);
});

test("R2c. focus on a result row moves to the same station's new row", async ({ page }) => {
  const ctx = await boot(page);
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
  });
  await page.locator("#stations-search").fill("Newark Penn");
  await page.locator('#stations-results [data-station-key="NJT|112"]').focus();
  const status = await page.locator("#stations-status").textContent();
  await watchRegions(page);

  renumber(ctx);
  await advance(page, POLL_MS);
  await settle(page);

  await expect(page.locator('#stations-results [data-station-key="NJT|107"]')).toBeFocused();
  await expect(page.locator('#stations-results [data-station-key="NJT|112"]')).toHaveCount(0);
  await expect(page.locator("#stations-status")).toHaveText(status);
  expect(await regionWrites(page)).toEqual({ "stations-announce": 0, "page-announce": 0, "stations-status": 0 });
});

test("R2d. focus on a row whose station is gone lands on the search box", async ({ page }) => {
  const ctx = await boot(page);
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
  });
  await page.locator("#stations-search").fill("Hoboken");
  const row = page.locator('#stations-results [data-station-key="NJT|12"]');
  await row.focus();
  await watchRegions(page);

  renumber(ctx);
  await advance(page, POLL_MS);
  await settle(page);

  await expect(page.locator("#stations-search")).toBeFocused();
  await expect(page.locator('#stations-results [data-station-key="NJT|12"]')).toHaveCount(0);
  await expect(page.locator("#stations-search")).toHaveValue("Hoboken");
  const writes = await regionWrites(page);
  expect(writes["stations-announce"]).toBe(0);
  expect(writes["page-announce"]).toBe(0);
});

test("R2e. focus in the search box stays there, and its count line is not rewritten", async ({ page }) => {
  const ctx = await boot(page);
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
  });
  await page.locator("#stations-search").fill("Penn");
  await page.locator("#stations-search").focus();
  const status = await page.locator("#stations-status").textContent();
  await watchRegions(page);

  renumber(ctx);
  await advance(page, POLL_MS);
  await settle(page);

  await expect(page.locator("#stations-search")).toBeFocused();
  await expect(page.locator("#stations-status")).toHaveText(status);
  expect(await regionWrites(page)).toEqual({ "stations-announce": 0, "page-announce": 0, "stations-status": 0 });
  // The rows are the new table's.
  await expect(page.locator('#stations-results [data-station-key="NJT|105"]')).toHaveCount(1);
  await expect(page.locator('#stations-results [data-station-key="NJT|109"]')).toHaveCount(0);
});

test("R2f. a board whose station is gone closes by the rider's own close, focus on the map, nothing said", async ({ page }) => {
  const ctx = await boot(page);
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|12");
  });
  await registryOpen(page, "NJT|12");
  await settle(page);
  await page.locator(".leaflet-popup-close-button").focus();
  await watchRegions(page);

  renumber(ctx);
  await advance(page, POLL_MS);
  await settle(page);

  const after = await page.evaluate(() => ({
    popups: openPopupsOnMap().length,
    openStation: openStation === null,
    focused: document.activeElement.id,
    panelStation: panelStation === null,
    detail: document.getElementById("stations-detail").textContent,
  }));
  expect(after).toEqual({ popups: 0, openStation: true, focused: "map", panelStation: true, detail: "" });
  const writes = await regionWrites(page);
  expect(writes["stations-announce"]).toBe(0);
  expect(writes["page-announce"]).toBe(0);
});

test("R2g. a 409 on an open board is never printed: the board keeps its state and asks again on its cadence", async ({ page }) => {
  const ctx = await boot(page);
  // The rows move to B while neither NJ Transit table can be refetched: every board asked under A
  // is stale, and the boards' rows stay joined to the tables they came with.
  ctx.overrides.njtStops = (route) => json(route, { detail: "warming" }, 503);
  ctx.overrides.njtRoutes = (route) => json(route, { detail: "warming" }, 503);
  await registryOpen(page, "NJT|109");
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|109");
  });
  await settle(page);
  const board = await popupText(page);
  const detail = (await panel(page)).detail;
  await watchRegions(page);

  ctx.rows.njt = B;
  ctx.stamps.njt = B;
  const asked = (ctx.urls.njtArrivals ?? []).length;
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, POLL_MS);

  const stale = (ctx.urls.njtArrivals ?? []).slice(asked).filter((u) => u.includes(`g=${A}`));
  expect(stale.length, "the boards asked again on their cadence, and were answered 409").toBeGreaterThanOrEqual(2);
  // The board keeps its state: the same rows and the same names (only the countdowns move on).
  const digitless = (text) => text.replace(/\d+/g, "#").replace(/minutes?/g, "min");
  expect(digitless(await popupText(page))).toBe(digitless(board));
  expect(digitless((await panel(page)).detail)).toBe(digitless(detail));
  for (const text of [await popupText(page), (await panel(page)).detail]) {
    expect(text).toContain("Northeast Corridor");
    expect(text).not.toMatch(/409|stale|no longer|unavailable|Loading/);
  }
  const writes = await regionWrites(page);
  expect(writes["stations-announce"]).toBe(0);
  expect(writes["page-announce"]).toBe(0);
});

test("R2h. the alerts leave a board while the stamps differ and return when they agree, unspoken", async ({ page }) => {
  const ctx = await boot(page, { alerts: () => fx.stationAlertList() });
  ctx.alertStamps.njt = A;
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|109");
  });
  await advance(page, 60_000); // the alerts poll names A
  await advance(page, 1_000); // and the panel's tick repaints with it
  await expect.poll(async () => (await panel(page)).detail).toContain("platforms closed");
  const spoken = await page.locator("#stations-announce").textContent();
  await watchRegions(page);

  // The server swaps NJ Transit's publication (the same stations, so the alert's stop still names
  // Penn) while the stations table cannot yet be refetched: AlertFeed names B, the page holds A.
  let release;
  const held = new Promise((resolve) => (release = resolve));
  ctx.overrides.njtStops = async (route, fixtures) => {
    await held;
    return json(route, fixtures.njtStops(), 200, { "X-Static-Generations": `njt=${B}` });
  };
  ctx.alertStamps.njt = B;
  await advance(page, 60_000);
  await advance(page, 1_000);
  await expect.poll(async () => (await panel(page)).detail).not.toContain("platforms closed");

  // Then the tables catch up and the alerts return.
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  release();
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, 1_000);
  await expect.poll(async () => (await panel(page)).detail).toContain("platforms closed");
  // NOTHING SAID ABOUT THE ALERTS LEAVING OR COMING BACK. The fixtures age across the two simulated
  // minutes this takes, and the panel and the page say so as they do on main (a board's qualifiers
  // change kind; the feeds read delayed); no write to either region names an alert.
  const texts = await regionTexts(page);
  expect(texts["stations-announce"].filter((text) => /alert/i.test(text))).toEqual([]);
  expect(texts["page-announce"].filter((text) => /alert/i.test(text))).toEqual([]);
  expect(spoken).toBeDefined();
});

test("R2i. while the tables trail the rows, a train is drawn where the server placed it and links no station", async ({ page }) => {
  const ctx = await boot(page);
  ctx.overrides.njtStops = (route) => json(route, { detail: "warming" }, 503);
  ctx.rows.njt = B;
  ctx.stamps.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  const trains = await page.evaluate(() =>
    [...njtTrainRecords.values()].map((r) => ({ glide: r.glide, at: r.marker.getLatLng(), served: [r.latest.latitude, r.latest.longitude] })),
  );
  expect(trains.length).toBeGreaterThan(0);
  for (const t of trains) {
    expect(t.glide, "no glide joined across stamps").toBeNull();
    expect([t.at.lat, t.at.lng]).toEqual(t.served);
  }
  // And no "Also here" crosslink names a station of the old table.
  const links = await page.evaluate(() =>
    [...njtTrainRecords.values()].map((r) => njtTrainPopup(r)).filter((html) => html.includes("Also here")).length,
  );
  expect(links).toBe(0);
});


test("R2j. an empty answer replaces nothing: the old table stands until a usable one lands", async ({ page }) => {
  const ctx = await boot(page);
  const before = await drawn(page, "NJT");
  // The live answers name B, and the stations endpoint answers an empty list that names no stamp: a load that
  // failed and is being retried. (One that names B's is B's answer, and is taken: ruling 87, R3i.)
  ctx.overrides.njtStops = (route) => json(route, []);
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  const during = await drawn(page, "NJT");
  expect(during.keys).toEqual(before.keys);
  expect(during.markers).toEqual(before.markers);
  expect(during.stamps[0], "the stations table still holds A").toBe(JSON.stringify({ njt: A }));
  // It asks again on retryUntil's backoff, and takes the first usable answer.
  delete ctx.overrides.njtStops;
  renumber(ctx);
  await advance(page, 4 * POLL_MS);
  await settle(page);
  expect((await drawn(page, "NJT")).keys).toEqual(["NJT|105", "NJT|107", "NJT|109"]);
});

test("R2k. a table that cannot be built replaces nothing: the old one stands whole, and the page asks again", async ({ page }) => {
  const ctx = await boot(page);
  const before = await drawn(page, "NJT");
  // A coordinate Leaflet refuses (a latitude that is not a number) in the new table: its build throws.
  ctx.tables.njtStops = () => [...NJT_RENUMBERED(), { id: "999", name: "Nowhere", lat: "north", lon: -74.1, routes: [] }];
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  const during = await drawn(page, "NJT");
  expect(during.keys).toEqual(before.keys);
  expect(during.markers).toEqual(before.markers);
  expect(await page.evaluate(() => [...njtStopCoords.keys()].sort())).toEqual(["109", "112", "12"]);
  ctx.tables.njtStops = () => NJT_RENUMBERED();
  await advance(page, 4 * POLL_MS);
  await settle(page);
  expect((await drawn(page, "NJT")).keys).toEqual(["NJT|105", "NJT|107", "NJT|109"]);
});

/* ---------------- the review round's findings, each pinned (6.3's record) ---------------- */

test("R2n. a 409 on a board opened fresh is never printed either, on either surface, and it asks again", async ({ page }) => {
  // The review round's F4: R2g's 409s all land on a board that already has a body, where main's
  // own failed-refresh path keeps it too. A board opened fresh has none, and there the 409 branch
  // is all that stands between the rider and the 409's sentence.
  const ctx = await boot(page);
  ctx.overrides.njtStops = (route) => json(route, { detail: "warming" }, 503);
  ctx.overrides.njtRoutes = (route) => json(route, { detail: "warming" }, 503);
  ctx.rows.njt = B;
  ctx.stamps.njt = B;
  await advance(page, POLL_MS); // the trains poll names B, and the tables cannot follow
  await settle(page);
  await watchRegions(page);
  const asked = (ctx.urls.njtArrivals ?? []).length;
  await registryOpen(page, "NJT|112");
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|112");
  });
  await settle(page);
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, POLL_MS);
  await settle(page);
  const stale = (ctx.urls.njtArrivals ?? []).slice(asked).filter((u) => u.includes(`/112?g=${A}`));
  expect(stale.length, "both surfaces asked when opened and again on their cadence").toBeGreaterThanOrEqual(4);
  for (const text of [await popupText(page), (await panel(page)).detail]) {
    expect(text).toContain("Newark Penn Station");
    expect(text).not.toMatch(/409|schedule|decoded|no longer|stale|unavailable/);
  }
  const texts = await regionTexts(page);
  for (const id of Object.keys(texts)) {
    expect(texts[id].filter((text) => /409|schedule|decoded|no longer/.test(text)), `nothing of the 409 in #${id}`).toEqual([]);
  }
});

test("R2o. a publication with no shapes: NJ Transit's trains glide on the stops table alone, as on main", async ({ page }) => {
  // The review round's F2: a routes table that never loads, which a publication with no shapes.txt's
  // did until its answer, naming its stamp, was taken for what it is (ruling 87; R3i reads its trains).
  // Here the table is out for the other reason, a load that failed, answered [] with no stamp and retried.
  // The glide's target is a stop: it joins the stops table alone, and only its slice along the track needs
  // the routes table.
  const ctx = await installMocks(page);
  Object.assign(ctx.stamps, STAMPED_A);
  Object.assign(ctx.rows, STAMPED_A);
  ctx.overrides.njtRoutes = (route) => json(route, []);
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await expect
    .poll(async () => page.evaluate(() => [...staticTables.values()].filter((t) => t.loaded).length), { timeout: 15_000 })
    .toBe(10);
  await settle(page);
  await advance(page, POLL_MS);
  await settle(page);
  const train = () =>
    page.evaluate(() => {
      const record = njtTrainRecords.get("NJ_3800");
      return {
        routesLoaded: staticTables.get("njtRoutes").loaded,
        glides: !!record.glide,
        slice: record.glide ? !!record.glide._route : null,
      };
    });
  expect(await train()).toEqual({ routesLoaded: false, glides: true, slice: false });

  // The routes table lands (a later publication with shapes, the same stamp here): the train
  // glides along the track, the slice's own join made.
  delete ctx.overrides.njtRoutes;
  await advance(page, 60_000);
  await settle(page);
  await advance(page, POLL_MS);
  await settle(page);
  expect(await train()).toEqual({ routesLoaded: true, glides: true, slice: true });

  // The server moves to B (the same stations, so the train's stop is the same place). The stops
  // table follows and the routes table cannot: the train glides on the stops, which join, and
  // never along a route table of another stamp, which does not.
  ctx.overrides.njtRoutes = (route) => json(route, { detail: "warming" }, 503);
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, POLL_MS);
  await settle(page);
  expect(await page.evaluate(() => [staticTableStamps("njtStops"), staticTableStamps("njtRoutes")])).toEqual([{ njt: B }, { njt: A }]);
  expect(await train()).toEqual({ routesLoaded: true, glides: true, slice: false });
});

test("R2p. a refetch abandoned before any answer is asked again when the envelopes name its stamp again", async ({ page }) => {
  // The review round's F3: an attempt abandoned because a late answer moved the envelope's stamp
  // back for a moment took no answer, so its stamp is not "asked" (ruling 26 counts answers).
  const ctx = await boot(page);
  let refused = 0;
  ctx.overrides.njtStops = (route, fixtures) => {
    if (refused === 0 && route.request().url().includes(`g=${B}`)) {
      refused++;
      return json(route, { detail: "warming" }, 503);
    }
    const body = ctx.tables.njtStops ? ctx.tables.njtStops() : fixtures.njtStops();
    return json(route, body, 200, { "X-Static-Generations": `njt=${ctx.stamps.njt}` });
  };
  renumber(ctx); // the server decodes B
  await advance(page, POLL_MS); // the trains poll names B: the stations' refetch is refused once
  await settle(page);
  const stations = () => page.evaluate(() => JSON.stringify(staticTableStamps("njtStops")));
  expect(refused).toBe(1);
  expect(await stations(), "still A, its retry backing off").toBe(JSON.stringify({ njt: A }));
  // A late answer the server gave before its decode lands now and names A: the retry finds the
  // stamp moved on and asks nothing.
  await page.evaluate((stamp) => noteLiveStamps({ njt: stamp }), A);
  await advance(page, 2_000);
  await settle(page);
  expect((ctx.urls.njtStops ?? []).filter((u) => u.includes(`g=${B}`)).length, "abandoned, not asked again yet").toBe(1);
  // The next poll names B again. B was never answered, so it is asked again and the table follows.
  await advance(page, POLL_MS);
  await settle(page);
  expect(await stations()).toBe(JSON.stringify({ njt: B }));
  expect((await drawn(page, "NJT")).keys).toEqual(["NJT|105", "NJT|107", "NJT|109"]);
});

test("R2q. a step of a swap that throws undoes every step before it: the old tables stand whole, then the retry lands", async ({ page }) => {
  // The review round's F9, ruling 30's other half: R2k's table throws in its build, before any
  // step runs. Here each NJ Transit swap's last step throws once, after the coordinates, the
  // registry, the route tables and the lines have each been swapped.
  const ctx = await boot(page);
  const before = await drawn(page, "NJT");
  const tablesNow = () =>
    page.evaluate(() =>
      JSON.stringify({
        coords: [...njtStopCoords].sort(),
        index: [...njtRouteIndex.keys()].sort(),
        names: [...njtRouteNames].sort(),
        ids: stationRegistry.filter((e) => e.key.startsWith("NJT|")).map((e) => [e.key, e.arrivalsUrl]).sort(),
      }),
    );
  const tablesBefore = await tablesNow();
  await page.evaluate(() => {
    const real = forgetNjtGlides;
    const thrown = new Set();
    window.forgetNjtGlides = (table, undo) => {
      if (!thrown.has(table)) {
        thrown.add(table);
        throw new Error(`a step of ${table}'s swap failed`);
      }
      return real(table, undo);
    };
  });
  renumber(ctx);
  ctx.tables.njtRoutes = () => fx.njtRoutes().map((r) => ({ ...moved(r), name: `${r.name} (renamed)` }));
  await advance(page, POLL_MS);
  await settle(page);
  const during = await drawn(page, "NJT");
  expect(during).toEqual(before);
  expect(await tablesNow()).toBe(tablesBefore);
  // The loader's retry asks again, and the swap that does not throw lands whole.
  await advance(page, 4 * POLL_MS);
  await settle(page);
  const after = await drawn(page, "NJT");
  expect(after.keys).toEqual(["NJT|105", "NJT|107", "NJT|109"]);
  expect(after.stamps).toEqual([JSON.stringify({ njt: B }), JSON.stringify({ njt: B })]);
  expect(await page.evaluate(() => [...njtRouteNames.values()].every((name) => name.endsWith("(renamed)")))).toBe(true);
});

/* ---------------- the correction round's items, each pinned (6.3's record) ---------------- */

// A page booted onto a server whose NJ Transit tables and rows are on different stamps: `setup` runs
// on the mock's context before the page loads, after every archive is stamped A. `held` is the
// number of fetches the setup holds out once the page has booted (settleHolding).
async function bootInto(page, setup, { held = 0 } = {}) {
  const ctx = await installMocks(page);
  Object.assign(ctx.stamps, STAMPED_A);
  Object.assign(ctx.rows, STAMPED_A);
  setup(ctx);
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await expect
    .poll(async () => page.evaluate(() => [...staticTables.values()].filter((t) => t.loaded).length), { timeout: 15_000 })
    .toBe(11);
  if (held) await settleHolding(page, { fetches: held });
  else await settle(page);
  return ctx;
}

const LOADING = /Loading arrivals/;
const njtStamps = (page) => page.evaluate(() => [staticTableStamps("njtStops"), staticTableStamps("njtRoutes")]);

test("R2r. item 32 (F1): a page whose tables are newer than the rows takes the rows' tables, and both surfaces show the board", async ({ page }) => {
  // F1's first test (6.3's Known gaps, now fixed): the server's tables on B, its rows on A, a page
  // loaded then. The mock answers by item 32: A's `g` is answered with A's tables. The stations'
  // answer for A's `g` is held until the rider has opened New York Penn under the table the page
  // loaded, B's, so the boards are asked under B first (and answered 409, as in F1).
  const gate = latch();
  const ctx = await bootInto(
    page,
    (c) => {
      c.tables.njtStops = () => NJT_RENUMBERED();
      c.stamps.njt = B;
      c.rowsTables.njtStops = async (route, fixtures) => {
        await gate.held;
        return fixtures.njtStops();
      };
    },
    { held: 1 },
  );
  expect((await njtStamps(page))[0]).toEqual({ njt: B });
  // New York Penn, by its marker and by selectStation, opened under the table the page loaded.
  await page.evaluate(() => {
    stationRegistry.find((e) => e.key === "NJT|105").marker.openPopup();
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|105");
  });
  await settleHolding(page, { fetches: 1 });
  expect((ctx.urls.njtArrivals ?? []).filter((u) => u.includes(`/105?g=${B}`)).length, "both boards asked under B").toBe(2);
  gate.release();
  await settle(page);
  for (let poll = 0; poll < 3; poll++) {
    await advance(page, POLL_MS);
    await settle(page);
  }
  expect(await njtStamps(page)).toEqual([{ njt: A }, { njt: A }]);
  expect((ctx.urls.njtStops ?? []).filter((u) => u.includes(`g=${A}`)).length, "one request for the rows' stamp").toBe(1);
  for (const text of [await popupText(page), (await panel(page)).detail]) {
    expect(text).toContain("New York Penn Station");
    expect(text).toContain("Northeast Corridor");
    expect(text).not.toMatch(LOADING);
  }
  expect((await panel(page)).key).toBe("NJT|109");

  // The rows move to B: the page follows, and both surfaces with it.
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, POLL_MS);
  await settle(page);
  expect(await njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);
  expect((await drawn(page, "NJT")).keys).toEqual(["NJT|105", "NJT|107", "NJT|109"]);
  expect((await panel(page)).key).toBe("NJT|105");
  for (const text of [await popupText(page), (await panel(page)).detail]) {
    expect(text).toContain("New York Penn Station");
    expect(text).toContain("Northeast Corridor");
    expect(text).not.toMatch(LOADING);
  }
});

// ITEM 33's world: B exchanges stop ids 12 and 112 and moves every station north, so a key carried
// across tables names the other station and a coordinate names its table.
const NJT_EXCHANGED = () =>
  fx.njtStops().map((s) => ({ ...moved(s), id: s.id === "12" ? "112" : s.id === "112" ? "12" : s.id }));

test("R2s. item 33: a board's 409 moves the tables and not the trains' joins: no link, no glide and no press across stamps", async ({ page }) => {
  const ctx = await boot(page);
  // New York Penn's board in the panel, then train 6633's popup (selecting a station closes the
  // map's popups, so in this order): it dwells at stop 12, Hoboken under A, and its open popup
  // links Hoboken, stamped A.
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|109");
  });
  await settle(page);
  await page.evaluate(() => njtTrainRecords.get("NJ_6633").marker.openPopup());
  await settle(page);
  const drawnLink = await page.evaluate(() => {
    const [popup] = openPopupsOnMap();
    const link = popup.getElement().querySelector(".xlink");
    return link ? link.outerHTML : null;
  });
  expect(drawnLink).toContain("Also here: Hoboken");
  expect(drawnLink).toContain(`data-table-stamp="${A}"`);
  const bCoords = NJT_EXCHANGED().map((s) => round([s.lat, s.lon]));

  // The server moves to B, and before the next trains poll New York Penn's board is asked (the
  // panel's own refresh): its 409 names B, and the tables follow.
  ctx.tables.njtStops = NJT_EXCHANGED;
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await page.evaluate(() => fetchPanelArrivals({ refresh: true }));
  await settle(page);
  expect((ctx.urls.njtArrivals ?? []).some((u) => u.includes(`/109?g=${A}`)), "the board was forced first").toBe(true);
  expect(await njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);

  const acrossStamps = async (label) => {
    const state = await page.evaluate(() => {
      const record = njtTrainRecords.get("NJ_6633");
      const [popup] = openPopupsOnMap();
      return {
        rows: { ...rowsStamps },
        built: njtTrainPopup(record).includes("Also here"),
        shown: popup && popup._source === record.marker ? !!popup.getElement().querySelector(".xlink") : null,
        glides: [...njtTrainRecords.values()].filter((r) => r.glide).map((r) => [r.glide.latitude, r.glide.longitude]),
      };
    });
    expect(state.rows.njt, `${label}: the trains on screen are A's`).toBe(A);
    expect(state.built, `${label}: no link built`).toBe(false);
    expect(state.shown, `${label}: no link in the open popup`).toBe(false);
    for (const at of state.glides) expect(bCoords, `${label}: no glide toward a B coordinate`).not.toContainEqual(round(at));
    await pressDrawnLink(label);
  };
  // A link drawn before the swap, pressed: it opens nothing (and asks for no board). Pressed from a
  // holder of its own, removed after, as a popup not yet repainted would hold it: the cross-link's
  // handler is the document's, in the capture phase.
  const pressDrawnLink = async (label) => {
    const asked = (ctx.urls.njtArrivals ?? []).length;
    const opened = await page.evaluate((html) => {
      const holder = document.createElement("div");
      document.body.appendChild(holder);
      holder.innerHTML = html;
      holder.querySelector(".xlink").click();
      holder.remove();
      return stationRegistry.filter((e) => e.key.startsWith("NJT|")).filter((e) => e.marker.isPopupOpen()).map((e) => e.key);
    }, drawnLink);
    await settle(page);
    expect(opened, `${label}: pressing a link drawn before the swap opens nothing`).toEqual([]);
    expect((ctx.urls.njtArrivals ?? []).slice(asked).filter((u) => /\/(12|112)\?/.test(u))).toEqual([]);
  };
  await acrossStamps("from the 409");

  // Then the same with the next trains poll failing: the kept rows keep their stamp.
  ctx.overrides.njt = (route) => json(route, { detail: "upstream unavailable" }, 502);
  await advance(page, POLL_MS);
  await settle(page);
  await acrossStamps("the next trains poll failed");

  // And B's rows, applied, join B's table: the link is back, stamped B, naming what 12 is under B.
  delete ctx.overrides.njt;
  await advance(page, POLL_MS);
  await settle(page);
  const back = await page.evaluate(() => [rowsStamps.njt, njtTrainPopup(njtTrainRecords.get("NJ_6633"))]);
  expect(back[0]).toBe(B);
  expect(back[1]).toContain("Also here: Newark Penn Station");
  expect(back[1]).toContain(`data-table-stamp="${B}"`);
  // THE ONE STATE IN WHICH THE LINK'S OWN STAMP IS THE ONLY GUARD (the confirmation pass): the
  // trains' rows and the tables agree on B, so a join check passes, and the link drawn before the
  // swap (key NJT|12, Hoboken under A, Newark Penn under B) carries A. It opens nothing.
  await pressDrawnLink("B's rows applied, the link back stamped B");
});

test("R2t. item 34: a stamp answered with another is asked again once the stamps have agreed, and the open board recovers", async ({ page }) => {
  // A server that does not hold the stamp asked for (the rows' generation not answered for its
  // own `g`): tables B, rows A.
  const ctx = await bootInto(page, (c) => {
    c.holdsRows = false;
    c.tables.njtStops = () => NJT_RENUMBERED();
    c.stamps.njt = B;
  });
  await page.evaluate(() => (window.__notReloaded = true));
  const askedA = () => (ctx.urls.njtStops ?? []).filter((u) => u.includes(`g=${A}`)).length;
  for (let poll = 0; poll < 3; poll++) {
    await advance(page, POLL_MS);
    await settle(page);
  }
  expect(askedA(), "a continuous mismatch asks once").toBe(1);
  expect(await njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);

  // The rows move to B, and the stamps agree.
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  // The server is restored to exactly A, tables and rows; a rider opens New York Penn's board.
  delete ctx.tables.njtStops;
  ctx.stamps.njt = A;
  ctx.rows.njt = A;
  await registryOpen(page, "NJT|105");
  await settle(page);
  for (let poll = 0; poll < 3; poll++) {
    await advance(page, POLL_MS);
    await settle(page);
  }
  expect(askedA(), "one new request for A").toBe(2);
  expect(await njtStamps(page)).toEqual([{ njt: A }, { njt: A }]);
  const board = await popupText(page);
  expect(board).toContain("New York Penn Station");
  expect(board).toContain("Northeast Corridor");
  expect(board).not.toMatch(LOADING);
  expect(await page.evaluate(() => window.__notReloaded), "no page reload").toBe(true);
});

// ITEM 35's world: B exchanges 109 and 112 (New York Penn and Newark Penn trade ids), so an alert on
// stop 109, fetched under A, names New York Penn and would name Newark Penn joined to B's table.
const NJT_PENNS_EXCHANGED = () =>
  fx.njtStops().map((s) => ({ ...s, id: s.id === "109" ? "112" : s.id === "112" ? "109" : s.id }));

test("R2u. item 35: the table's stamp is part of the swap: no render of it joins the new table under the old stamp", async ({ page }) => {
  const ctx = await boot(page, { alerts: () => fx.stationAlertList() });
  ctx.alertStamps.njt = A;
  await advance(page, 60_000); // the alerts poll names A
  await settle(page);
  // Newark Penn (112 under A) open in the panel and in a popup.
  await registryOpen(page, "NJT|112");
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|112");
  });
  await settle(page);
  await advance(page, 1_000);
  await settle(page);
  const pennAlert = "New York Penn Station platforms closed";
  expect((await panel(page)).detail).toContain("Newark Penn Station");
  expect((await panel(page)).detail).not.toContain(pennAlert);
  const memoBefore = await page.evaluate(() => JSON.stringify(panelAlertsAnnounced));

  // The server moves to B, whose ids trade New York Penn's and Newark Penn's, and AlertFeed still names
  // A (its alerts were fetched under A). The boards' answers are held, so what is on screen after the
  // swap is the swap's own render, with no clock moved.
  const gate = latch();
  ctx.overrides.njtArrivals = async (route, fixtures) => {
    await gate.held;
    return json(route, { ...fixtures.njtArrivals(), static_generations: { njt: B } });
  };
  ctx.tables.njtStops = NJT_PENNS_EXCHANGED;
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await page.evaluate((stamp) => noteLiveStamps({ njt: stamp }), B);
  // The stations' swap first, then exactly the two moved boards held out. A wait on the count
  // alone can end before the swap: the two tables' refetches are two fetches out as well (CI run
  // 825 read the stamp there, still A).
  await expect.poll(() => page.evaluate(() => staticTableStamps("njtStops"))).toEqual({ njt: B });
  await settleHolding(page, { fetches: 2 }); // the moved popup's board and the moved panel's
  expect(await page.evaluate(() => staticTableStamps("njtStops"))).toEqual({ njt: B });
  const moved = await panel(page);
  expect(moved.key).toBe("NJT|109");
  expect(moved.detail).toContain("Newark Penn Station");
  expect(moved.detail, "the panel's first render after the swap shows no alert across stamps").not.toContain(pennAlert);
  expect(await popupText(page)).not.toContain(pennAlert);
  const memo = await page.evaluate(() => JSON.stringify(panelAlertsAnnounced));
  expect(memo, "the memo took nothing across stamps").toBe(memoBefore);
  expect(memo).not.toContain("njt-stop");
  gate.release();
  await settle(page);
  await advance(page, 1_000);
  await settle(page);
  expect((await panel(page)).detail).not.toContain(pennAlert);
  expect(await popupText(page)).not.toContain(pennAlert);

  // A commit that throws restores the stamp with the tables: the server moves to C, the stations'
  // swap throws once after its steps, and the page holds B's tables under B's stamp until the retry.
  delete ctx.overrides.njtArrivals;
  await page.evaluate(() => {
    const real = forgetNjtGlides;
    let thrown = false;
    window.forgetNjtGlides = (table, undo) => {
      if (table === "njtStops" && !thrown) {
        thrown = true;
        throw new Error("a step of the stations' swap failed");
      }
      return real(table, undo);
    };
  });
  const C = "c3c3c3c3c3c3c3c3";
  ctx.tables.njtStops = () => NJT_RENUMBERED();
  ctx.stamps.njt = C;
  ctx.rows.njt = C;
  await page.evaluate((stamp) => noteLiveStamps({ njt: stamp }), C);
  await settle(page);
  expect(await page.evaluate(() => staticTableStamps("njtStops")), "the stamp restored with the tables").toEqual({ njt: B });
  expect((await drawn(page, "NJT")).keys).toEqual(["NJT|109", "NJT|112", "NJT|12"]);
  expect(await page.evaluate(() => stationRegistry.find((e) => e.key === "NJT|109").name)).toBe("Newark Penn Station");
  await advance(page, 2_000);
  await settle(page);
  expect(await page.evaluate(() => staticTableStamps("njtStops"))).toEqual({ njt: C });
  expect((await drawn(page, "NJT")).keys).toEqual(["NJT|105", "NJT|107", "NJT|109"]);
});

/* ---------------- Items 38 and 39: watched, not sampled ---------------- */

// WATCH, DO NOT SAMPLE (the second review's lesson: the wrong line appeared at the popup's one-second
// render, not at the swap's own, and a test that read only the swap's render passed on the defect).
// Every write to the panel (its results and its detail), the popup pane and the two announcers from
// now on is judged as it lands, each popup element on its own, by the station its title names (Leaflet
// holds a closing popup in the pane while the next opens). `rules`: [{ station, forbid, forbidBg }]. A
// write that shows a forbidden text on that station's popup, the panel while it holds that station,
// or that station's result row, or a forbidden text in either announcer, or a chip of that station's
// row painted a forbidden colour, is kept as a violation with what it showed.
const watchSurfaces = (page, rules) =>
  page.evaluate((given) => {
    const paint = (color) => {
      const probe = document.createElement("span");
      probe.style.background = color;
      return probe.style.backgroundColor;
    };
    const rulesIn = given.map((rule) => ({ ...rule, forbidBg: (rule.forbidBg ?? []).map(paint) }));
    const textOf = (el) => (el ? el.textContent.replace(/\s+/g, " ").trim() : "");
    window.__watch = { judged: 0, violations: [] };
    const judge = () => {
      window.__watch.judged += 1;
      const popups = [...document.querySelectorAll(".leaflet-popup-pane .leaflet-popup")];
      for (const rule of rulesIn) {
        const surfaces = [];
        for (const popup of popups) {
          if (textOf(popup.querySelector(".pt")).includes(rule.station)) surfaces.push(["popup", popup]);
        }
        if (panelStation && panelStation.name === rule.station) surfaces.push(["panel", document.getElementById("stations-detail")]);
        for (const row of document.querySelectorAll("#stations-results [data-station-key]")) {
          if (textOf(row.querySelector(".station-row-name")) === rule.station) surfaces.push(["row", row]);
        }
        for (const id of ["stations-announce", "page-announce"]) surfaces.push([id, document.getElementById(id)]);
        for (const [where, el] of surfaces) {
          const text = textOf(el);
          for (const bad of rule.forbid) {
            if (text.includes(bad)) window.__watch.violations.push({ station: rule.station, where, bad, text: text.slice(0, 240) });
          }
          for (const chip of el.querySelectorAll(".station-chip")) {
            if (rule.forbidBg.includes(chip.style.backgroundColor)) {
              window.__watch.violations.push({ station: rule.station, where, bad: chip.style.backgroundColor, text: `chip ${chip.textContent}` });
            }
          }
        }
      }
    };
    const observer = new MutationObserver(judge);
    for (const el of [
      document.querySelector(".leaflet-popup-pane"),
      document.getElementById("stations-results"),
      document.getElementById("stations-detail"),
      document.getElementById("stations-announce"),
      document.getElementById("page-announce"),
    ]) {
      observer.observe(el, { childList: true, subtree: true, characterData: true, attributes: true });
    }
    window.__watch.stop = () => observer.disconnect();
    judge();
  }, rules);
const watched = (page) => page.evaluate(() => ({ judged: window.__watch.judged, violations: window.__watch.violations }));
const stopWatching = (page) => page.evaluate(() => window.__watch.stop());
const bannerText = (page) => page.evaluate(() => document.getElementById("alert-banner").textContent.replace(/\s+/g, " ").trim());

// The agency-wide NJ Transit alert the banner carries (it names no route and no stop, so it is no join).
const NJT_AGENCY_ALERT = {
  id: "njt-agency", system: "njt", header: "NJ Transit is running a holiday schedule today", description: null,
  effect: "MODIFIED_SERVICE", cause: "HOLIDAY", routes: [], stops: [], starts_at: null, ends_at: null,
};

test("R2v. item 38: a stamped table joins no alert whose feed names no stamp: the closure is never on the other station", async ({ page }) => {
  // A cold start's shape: AlertFeed names no stamp (its first poll landed before the schedule had
  // loaded, and NJ Transit's alerts feed has failed since), and the page's tables are stamped A.
  const closure = "New York Penn Station platforms closed";
  const penn = fx.stationAlertList().find((a) => a.id === "njt-stop");
  let alerts = [penn, NJT_AGENCY_ALERT];
  const ctx = await boot(page, { alerts: () => alerts });
  expect(ctx.alertStamps).toEqual({});
  // New York Penn (109 under A) in the panel, then Newark Penn (112 under A) in a popup.
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|109");
  });
  await settle(page);
  await registryOpen(page, "NJT|112");
  await settle(page);
  await advance(page, 60_000); // an alerts poll, naming no stamp
  await advance(page, 1_000);
  // Before any swap: the closure is off its station, on both surfaces, and the agency-wide alert is in
  // the banner (a stop's alert is never the banner's: bannerAlerts carries the selector-less ones).
  expect((await panel(page)).detail).toContain("New York Penn Station");
  expect((await panel(page)).detail, "off its station while AlertFeed names no stamp").not.toContain(closure);
  expect(await popupText(page)).toContain("Newark Penn Station");
  expect(await popupText(page)).not.toContain(closure);
  expect(await bannerText(page)).toContain(NJT_AGENCY_ALERT.header);
  await watchSurfaces(page, [
    { station: "New York Penn Station", forbid: [closure] },
    { station: "Newark Penn Station", forbid: [closure] },
  ]);

  // B trades the two Penns' ids; the page follows; AlertFeed still names none, through two more polls.
  ctx.tables.njtStops = NJT_PENNS_EXCHANGED;
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, 1_000);
  for (let minute = 0; minute < 2; minute++) {
    await advance(page, 60_000);
    await advance(page, 1_000);
  }
  expect(await njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);
  expect((await panel(page)).key, "the panel followed New York Penn to its id under B").toBe("NJT|112");
  expect(await popupText(page), "the popup followed Newark Penn to 109").toContain("Newark Penn Station");
  const seen = await watched(page);
  expect(seen.judged, "the watch saw the swap's writes").toBeGreaterThan(5);
  expect(seen.violations, "the closure was never on either Penn, on any surface, at any write").toEqual([]);
  expect(await bannerText(page), "the banner is not a join").toContain(NJT_AGENCY_ALERT.header);
  await stopWatching(page);

  // The control: the server's next NJ Transit alerts response arrives with B's schedule loaded, so
  // AlertFeed names B, and its closure is on B's id for New York Penn, 112. It is on New York Penn,
  // and on Newark Penn (109 under B) it is not.
  alerts = [{ ...penn, stops: ["112"] }, NJT_AGENCY_ALERT];
  ctx.alertStamps.njt = B;
  await advance(page, 60_000);
  await advance(page, 1_000);
  await expect.poll(async () => (await panel(page)).detail).toContain(closure);
  expect(await popupText(page)).toContain("Newark Penn Station");
  expect(await popupText(page)).not.toContain(closure);
});

// ITEM 39'S WORLD, per family: B exchanges two route ids (in the routes table, in the stations' own
// route lists and on the boards), so a station's route id read under the other table's stamp names the
// other line. A railroad fixture carries one route per system, so each gains a second.
const exchange = (ids) => (id) => (id === ids[0] ? ids[1] : id === ids[1] ? ids[0] : id);
const ROUTE_EXCHANGES = [
  {
    name: "NJT", archive: "njt", stops: "njtStops", routes: "njtRoutes", arrivals: "njtArrivals",
    key: "NJT|112", station: "Newark Penn Station", idField: "route", ids: ["9", "2"], inSystem: () => true,
    board: (routeId) => ({
      ...fx.njtArrivals(), stop_id: "112", stop_name: "Newark Penn Station",
      arrivals: [{ ...fx.njtArrivals().arrivals[0], route_id: routeId }],
    }),
  },
  {
    name: "LIRR", archive: "railroad_LIRR", stops: "railroadStops", routes: "railroadRoutes", arrivals: "railroadArrivals",
    key: "LIRR|12", station: "Jamaica", idField: "route", ids: ["1", "2"], inSystem: (x) => x.system === "LIRR",
    extra: { system: "LIRR", route: "2", name: "Hempstead Branch", color: "CE8E00", text_color: "FFFFFF", polylines: [[[40.7, -73.8], [40.71, -73.62]]] },
    board: (routeId) => {
      const body = fx.railroadArrivalsLirr();
      return { ...body, directions: { Inbound: [{ ...body.directions.Inbound[0], route_id: routeId }] } };
    },
  },
  {
    name: "MNR", archive: "railroad_MNR", stops: "railroadStops", routes: "railroadRoutes", arrivals: "railroadArrivals",
    key: "MNR|1", station: "Grand Central", idField: "route", ids: ["1", "2"], inSystem: (x) => x.system === "MNR",
    extra: { system: "MNR", route: "2", name: "Harlem", color: "0039A6", text_color: "FFFFFF", polylines: [[[40.9, -73.78], [41.1, -73.7]]] },
    board: (routeId) => {
      const body = fx.railroadArrivals();
      return { ...body, directions: { Inbound: [{ ...body.directions.Inbound[0], route_id: routeId }] } };
    },
  },
  {
    name: "PATH", archive: "path", stops: "pathStops", routes: "pathRoutes", arrivals: "pathArrivals",
    key: "PATH|26733", station: "Newark", idField: "id", ids: ["862", "859"], inSystem: () => true,
    board: (routeId) => {
      const body = fx.pathArrivals();
      return { ...body, stop_id: "26733", stop_name: "Newark", directions: { "To New York": [{ ...body.directions["To New Jersey"][0], route_id: routeId }] } };
    },
  },
  {
    name: "ferry", archive: "ferry", stops: "ferryStops", routes: "ferryRoutes", arrivals: "ferryArrivals",
    key: "ferry|2", station: "South Williamsburg", idField: "id", ids: ["ER", "SB"], inSystem: () => true,
    board: (routeId) => {
      const body = fx.ferryArrivals();
      return { ...body, stop_id: "2", stop_name: "South Williamsburg", routes: { "East River": [{ ...body.routes["East River"][0], route_id: routeId }] } };
    },
  },
];

for (const sys of ROUTE_EXCHANGES) {
  test(`R2w ${sys.name}. item 39: a station's own route ids join the routes table under its stations table's stamp, never a board's`, async ({ page }) => {
    const C = "c3c3c3c3c3c3c3c3";
    const archives = STATIC_ARCHIVES_OF[sys.stops];
    const routesA = () => [...fx[sys.routes](), ...(sys.extra ? [sys.extra] : [])];
    const routesB = () => routesA().map((r) => (sys.inSystem(r) ? { ...r, [sys.idField]: exchange(sys.ids)(r[sys.idField]) } : r));
    const stopsB = () => fx[sys.stops]().map((s) => (sys.inSystem(s) ? { ...s, routes: (s.routes ?? []).map(exchange(sys.ids)) } : s));
    const header = (ctx) => ({ "X-Static-Generations": archives.map((a) => `${a}=${ctx.stamps[a]}`).join(", ") });
    const named = (ctx) => Object.fromEntries(archives.map((a) => [a, ctx.rows[a]]));
    // The station's board answers its own line alone, by the id the rows' generation gives it, so
    // another line's name anywhere on its surfaces is a join of the station's own route ids.
    let boardRoute = sys.ids[0];
    let boardGate = null;
    const ctx = await bootInto(page, (c) => {
      c.tables[sys.routes] = routesA;
      c.overrides[sys.arrivals] = async (route) => {
        if (boardGate) await boardGate.held;
        return json(route, { ...sys.board(boardRoute), static_generations: named(c) });
      };
    });
    await page.evaluate((station) => {
      if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
      document.getElementById("stations-search").value = station;
      renderStationResults();
    }, sys.station);
    await page.evaluate((key) => selectStation(key), sys.key);
    await settle(page);
    await registryOpen(page, sys.key);
    await settle(page);
    await advance(page, 1_000);

    // What the right line and the other line read as, and paint, under A's tables.
    const lines = await page.evaluate(({ key, ids, name }) => {
      const entry = stationRegistry.find((e) => e.key === key);
      const words = (id) => {
        if (name === "NJT") return [njtRouteNames.get(id), njtBranch(id).code];
        if (name === "LIRR" || name === "MNR") return [railroadRouteName(name, id), railroadBranch(name, id).code];
        if (name === "PATH") return [pathRouteNames.get(id)];
        return [ferryRouteNames.get(id)];
      };
      return {
        right: words(ids[0]),
        wrong: words(ids[1]),
        rightBg: entry.colorFor ? stationChipStyle(entry, ids[0]).bg : null,
        wrongBg: entry.colorFor ? stationChipStyle(entry, ids[1]).bg : null,
      };
    }, { key: sys.key, ids: sys.ids, name: sys.name });
    expect(lines.right.every(Boolean) && lines.wrong.every(Boolean), "the fixture names both lines").toBe(true);
    if (lines.rightBg) expect(lines.wrongBg).not.toBe(lines.rightBg);
    const kicker = () =>
      page.evaluate((station) => {
        const popup = [...document.querySelectorAll(".leaflet-popup-pane .leaflet-popup")].find((p) =>
          (p.querySelector(".pt")?.textContent ?? "").includes(station),
        );
        const hidden = popup ? popup.querySelector(".pk .visually-hidden") : null;
        return hidden ? hidden.textContent.trim() : null;
      }, sys.station);
    // The positive control: before any swap the station's tag names its own line.
    expect(await kicker()).toBe(lines.right[0]);
    await watchSurfaces(page, [{ station: sys.station, forbid: lines.wrong, forbidBg: lines.wrongBg ? [lines.wrongBg] : [] }]);
    // The tag under the tables the page holds: its own line's name, or the fallback, the route id or
    // the code a route the table lacks is drawn with.
    const rightOrFallback = async (label, fallbacks) => {
      const text = await kicker();
      expect([lines.right[0], ...fallbacks], `${label}: the tag names the right line or the fallback (it read ${text})`).toContain(text);
    };

    // B: the stations' answer lands; the routes' answer and the boards are held.
    const routesGate = latch();
    boardGate = latch();
    boardRoute = sys.ids[1];
    ctx.overrides[sys.routes] = async (route) => {
      await routesGate.held;
      return json(route, routesB(), 200, header(ctx));
    };
    ctx.tables[sys.stops] = stopsB;
    ctx.stamps[sys.archive] = B;
    ctx.rows[sys.archive] = B;
    await page.evaluate(([archive, stamp]) => noteLiveStamps({ [archive]: stamp }), [sys.archive, B]);
    await expect.poll(() => page.evaluate(([n, a]) => (staticTableStamps(n) ?? {})[a], [sys.stops, sys.archive])).toBe(B);
    await settleHolding(page, { fetches: 3 }); // the routes' answer, the moved popup's board and the moved panel's
    expect(await page.evaluate(([n, a]) => staticTableStamps(n)[a], [sys.routes, sys.archive])).toBe(A);
    await rightOrFallback("the swap's own render", [sys.ids[1]]);
    // Three of the popup's and the panel's one-second renders, the answers held; each write judged.
    await rawClock(page, "R2w-b").runFor(3_000);
    await settleHolding(page, { fetches: 3 });
    await rightOrFallback("the popup's renders 1 to 3 s after the swap, the answers held", [sys.ids[1]]);
    expect((await watched(page)).violations, "B's stations under A's routes: no other line, at any write").toEqual([]);

    // The routes' answer lands: the two tables agree on B, and the tag names the line B gives the id.
    routesGate.release();
    await expect.poll(() => page.evaluate(([n, a]) => (staticTableStamps(n) ?? {})[a], [sys.routes, sys.archive])).toBe(B);
    await settleHolding(page, { fetches: 2 });
    await rawClock(page, "R2w-bb").runFor(1_000);
    await settleHolding(page, { fetches: 2 });
    expect(await kicker()).toBe(lines.right[0]);
    boardGate.release();
    boardGate = null;
    await settle(page);
    await advance(page, 1_000);
    expect(await kicker()).toBe(lines.right[0]);

    // THE MIRROR: C exchanges them back. The routes' answer lands and the stations' answer is held, with
    // the boards: B's stations under C's routes.
    const stopsGate = latch();
    boardGate = latch();
    boardRoute = sys.ids[0];
    delete ctx.overrides[sys.routes];
    ctx.tables[sys.routes] = routesA;
    ctx.overrides[sys.stops] = async (route) => {
      await stopsGate.held;
      return json(route, fx[sys.stops](), 200, header(ctx));
    };
    ctx.stamps[sys.archive] = C;
    ctx.rows[sys.archive] = C;
    await page.evaluate(([archive, stamp]) => noteLiveStamps({ [archive]: stamp }), [sys.archive, C]);
    await expect.poll(() => page.evaluate(([n, a]) => (staticTableStamps(n) ?? {})[a], [sys.routes, sys.archive])).toBe(C);
    await settleHolding(page, { fetches: 1 }); // the stations' answer
    await rightOrFallback("the routes' swap", [sys.ids[1]]);
    await rawClock(page, "R2w-c").runFor(3_000);
    await settleHolding(page, { fetches: 1 });
    await rightOrFallback("1 to 3 s after the routes' swap, the stations' answer held", [sys.ids[1]]);
    stopsGate.release();
    await expect.poll(() => page.evaluate(([n, a]) => (staticTableStamps(n) ?? {})[a], [sys.stops, sys.archive])).toBe(C);
    boardGate.release();
    boardGate = null;
    await settle(page);
    await advance(page, 1_000);
    expect(await kicker()).toBe(lines.right[0]);
    const seen = await watched(page);
    expect(seen.judged, "the watch saw both swaps' writes").toBeGreaterThan(10);
    expect(seen.violations, "no write showed the other line on this station, in either order").toEqual([]);
  });
}

/* ---------------- The sweep's rows (6.3, correction round 2), each red at 027a787 ---------------- */

const alertOf = (fields) => ({ description: null, effect: "NO_SERVICE", cause: "MAINTENANCE", routes: [], stops: [], starts_at: null, ends_at: null, ...fields });

test("R2x. item 38, the board's half: a kept board's route ids join no alert of another stamp", async ({ page }) => {
  // B exchanges route ids 9 and 2 (the routes table, the stations' own lists and the boards). Hoboken
  // serves 2, Montclair-Boonton, under A, and 9 under B; the Northeast Corridor is 9 under A and 2 under B.
  const suspended = "Northeast Corridor suspended";
  const swap = exchange(["9", "2"]);
  let alerts = [];
  let boardRoute = "2";
  let gate = null;
  const ctx = await boot(page, { alerts: () => alerts });
  ctx.overrides.njtArrivals = async (route) => {
    if (gate) await gate.held;
    const body = fx.njtArrivals();
    return json(route, { ...body, stop_id: "12", stop_name: "Hoboken", arrivals: [{ ...body.arrivals[1], route_id: boardRoute }], static_generations: { njt: ctx.rows.njt } });
  };
  ctx.alertStamps.njt = A;
  // Hoboken in the panel and in a popup; its board's one train is on route 2 (Montclair-Boonton under A).
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|12");
  });
  await settle(page);
  await registryOpen(page, "NJT|12");
  await settle(page);
  // AlertFeed moves to B first (its poll lands after the server's swap), the Northeast Corridor's
  // suspension on route 2, B's id for it. The page's tables are A's: no NJ Transit alert is joined.
  alerts = [alertOf({ id: "njt-nec", system: "njt", header: `[2] ${suspended}`, routes: ["2"] })];
  ctx.alertStamps.njt = B;
  await advance(page, 60_000);
  await advance(page, 1_000);
  expect((await panel(page)).detail).not.toContain(suspended);
  await watchSurfaces(page, [{ station: "Hoboken", forbid: [suspended] }]);
  // The tables follow, with both boards held: the popup and the panel keep A's board, whose train is on
  // route 2, the Northeast Corridor's id under B. Hoboken's own routes under B are 9 and 17.
  gate = latch();
  boardRoute = "9";
  ctx.tables.njtStops = () => fx.njtStops().map((station) => ({ ...station, routes: station.routes.map(swap) }));
  ctx.tables.njtRoutes = () => fx.njtRoutes().map((r) => ({ ...r, route: swap(r.route) }));
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await page.evaluate((stamp) => noteLiveStamps({ njt: stamp }), B);
  await expect.poll(() => njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);
  await settleHolding(page, { fetches: 2 }); // the moved popup's board and the moved panel's
  await watchRegions(page);
  await rawClock(page, "R2x").runFor(3_000);
  await settleHolding(page, { fetches: 2 });
  gate.release();
  gate = null;
  await settle(page);
  await advance(page, 1_000);
  // The announcer takes the board's half too (owed to Step 4 by 6.3, a mutant of Claude's): with the kept
  // board's route folded into its identities it would say a new alert for Hoboken, at the first render that may
  // speak, though no surface ever showed one.
  await advance(page, POLL_MS);
  expect((await regionTexts(page))["stations-announce"].filter((text) => /alert/i.test(text)), "and none was said").toEqual([]);
  const seen = await watched(page);
  expect(seen.judged).toBeGreaterThan(5);
  expect(seen.violations, "the Northeast Corridor's suspension was never on Hoboken, at any write").toEqual([]);
  await stopWatching(page);
  // The control: Newark Penn serves route 2 under B, and its popup carries the suspension.
  await registryOpen(page, "NJT|112");
  await settle(page);
  await expect.poll(() => popupText(page)).toContain(suspended);
});

test("R2y. items 33 and 38: a train's route id joins AlertFeed's route alerts only under its own envelope's stamp", async ({ page }) => {
  // AlertFeed names the LIRR's B while the LIRR trains on screen are A's: B's route 1 is another branch.
  const header = "[1] Hempstead Branch: buses replace trains";
  let alerts = [];
  const ctx = await boot(page, { alerts: () => alerts });
  await page.evaluate(() => [...railroads.values()].find((r) => r.latest.system === "LIRR").marker.openPopup());
  await settle(page);
  alerts = [alertOf({ id: "lirr-r1", system: "LIRR", header, routes: ["1"] })];
  ctx.alertStamps.railroad_LIRR = B;
  await advance(page, 60_000); // the alerts poll, and four trains polls that re-render the open popup
  await advance(page, POLL_MS);
  expect(await page.evaluate(() => rowsStamps.railroad_LIRR)).toBe(A);
  expect(await popupText(page), "an A train's popup carries no B route alert").not.toContain(header);
  // Nor when the tables alone move to B, as a board's 409 moves them, ahead of the rows (owed to Step 4 by 6.3, a
  // mutant of Claude's): the tables and AlertFeed then agree, and the train's route id is still A's.
  ctx.stamps.railroad_LIRR = B;
  await page.evaluate((stamp) => noteLiveStamps({ railroad_LIRR: stamp }), B);
  await expect.poll(() => page.evaluate(() => staticTableStamps("railroadRoutes").railroad_LIRR)).toBe(B);
  await settle(page);
  const ahead = await page.evaluate(() => {
    const record = [...railroads.values()].find((r) => r.latest.system === "LIRR");
    return { rows: rowsStamps.railroad_LIRR, popup: railroadPopup(record) };
  });
  expect(ahead.rows, "the rows have not moved").toBe(A);
  expect(ahead.popup, "tables and alerts of B's, a row of A's").not.toContain("Hempstead Branch: buses");
  // The trains follow to B: their route 1 is B's, and the alert is theirs.
  ctx.stamps.railroad_LIRR = B;
  ctx.rows.railroad_LIRR = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await page.evaluate(() => rowsStamps.railroad_LIRR)).toBe(B);
  await expect.poll(() => popupText(page)).toContain(header);
});

// Each family's trains, anchored so they glide on a slice of their route's line.
const anchoredLirr = () => {
  const body = fx.railroads();
  return { ...body, data: body.data.map((t) => (t.system === "LIRR"
    ? { ...t, latitude: 40.69, longitude: -73.6, prev_lat: 40.7, prev_lon: -73.8, prev_time: fx.FROZEN_S - 60, next_time: fx.FROZEN_S + 60 }
    : t)) };
};
// The subway's trains with one more on route 2, which has no line of its own and shares the 1's
// trunk, so the 1 ribbon counts it only where the trains and the routes table agree.
const subwaysWithA2 = () => {
  const body = fx.subways();
  const one = body.data.find((t) => t.route_id === "1");
  return { ...body, data: [...body.data, { ...one, trip_id: "sub-2-line", route_id: "2", prev_time: one.prev_time + 1 }] };
};
const GLIDING = [
  { name: "subway", archive: "subway", routes: "subwayRoutes", records: "trains", feed: "subways", body: subwaysWithA2 },
  { name: "LIRR", archive: "railroad_LIRR", routes: "railroadRoutes", records: "railroads", feed: "railroads", body: anchoredLirr },
  { name: "PATH", archive: "path", routes: "pathRoutes", records: "pathTrainRecords", feed: "path", body: () => fx.pathAdvanced() },
];

for (const sys of GLIDING) {
  test(`R2z ${sys.name}. item 33: a cached slice is not reused for rows of another stamp, nor anything resolved under it`, async ({ page }) => {
    const ctx = await bootInto(page, (c) => {
      if (sys.feed) c.overrides[sys.feed] = (route) => json(route, { ...sys.body(), static_generations: Object.fromEntries(STATIC_ARCHIVES_OF[sys.routes].map((a) => [a, c.rows[a]])) });
    });
    await advance(page, POLL_MS); // a second poll, so a record with an unchanged segment reuses its slice
    const read = () =>
      page.evaluate((s) => {
        const maps = { trains, railroads, pathTrainRecords };
        const records = [...maps[s.records].values()].filter((r) => s.name !== "LIRR" || r.latest.system === "LIRR");
        return {
          sliced: records.filter((r) => r.latest._route).length,
          // The diamond each PATH train wears, against the fallback's (the colour a route the table lacks).
          icons: s.name === "PATH" ? records.map((r) => r.marker.options.icon.options.html === pathTrainIcon(PATH_FALLBACK_COLOR).options.html) : null,
          keyRoutes: s.name === "subway" ? subwayTrainRoutes() : null,
          oneRibbon: s.name === "subway" ? (subwayRibbons.find((r) => r.route === "1" && r.part === "line") ?? {}).routes : null,
        };
      }, { name: sys.name, records: sys.records });
    const before = await read();
    expect(before.sliced, "the fixture's trains glide on slices under A").toBeGreaterThan(0);
    if (sys.name === "subway") expect(before.keyRoutes.length).toBeGreaterThan(0);
    if (sys.name === "subway") expect(before.oneRibbon, "under one stamp the 1 ribbon counts the 2 train").toEqual(["1", "2"]);
    if (sys.name === "PATH") expect(before.icons, "each PATH train wears its route's colour under A").toEqual(before.icons.map(() => false));
    // The server moves to B: the trains' envelope names B, and the routes table cannot follow (its
    // answer fails), so the rows are B's and the routes table A's.
    ctx.overrides[sys.routes] = (route) => json(route, { detail: "warming" }, 503);
    ctx.stamps[sys.archive] = B;
    ctx.rows[sys.archive] = B;
    await advance(page, POLL_MS);
    await settle(page);
    expect(await page.evaluate(([n, a]) => staticTableStamps(n)[a], [sys.routes, sys.archive])).toBe(A);
    expect(await page.evaluate((a) => rowsStamps[a], sys.archive)).toBe(B);
    const across = await read();
    expect(across.sliced, "no B row glides on a slice cut under A").toBe(0);
    if (sys.name === "subway") expect(across.keyRoutes, "the key joins no B train to A's routes").toEqual([]);
    if (sys.name === "subway") expect(across.oneRibbon, "no ribbon of A's counts a B train").toEqual(["1"]);
    if (sys.name === "PATH") expect(across.icons, "no B train keeps the colour A's table gave its route id").toEqual(across.icons.map(() => true));
    // The routes table follows: the slices, the colours and the key come back.
    delete ctx.overrides[sys.routes];
    await advance(page, 30_000);
    await settle(page);
    expect(await page.evaluate(([n, a]) => staticTableStamps(n)[a], [sys.routes, sys.archive])).toBe(B);
    const after = await read();
    expect(after.sliced).toBeGreaterThan(0);
    if (sys.name === "subway") expect(after.keyRoutes.length).toBeGreaterThan(0);
    if (sys.name === "subway") expect(after.oneRibbon).toEqual(["1", "2"]);
    if (sys.name === "PATH") expect(after.icons).toEqual(after.icons.map(() => false));
  });
}

test("R3a. item 39: a one-system railroad answer keeps the other system's stamp with the stations and lines it keeps", async ({ page }) => {
  const ctx = await boot(page);
  // The server moves the LIRR to B, and its railroad answers carry the LIRR alone (the lenient warmup's
  // settled partial), naming the LIRR's stamp alone.
  const lirrOnly = (rows) => rows.filter((row) => row.system === "LIRR");
  ctx.overrides.railroadStops = (route) => json(route, lirrOnly(fx.railroadStops()), 200, { "X-Static-Generations": `railroad_LIRR=${B}` });
  ctx.overrides.railroadRoutes = (route) => json(route, lirrOnly(fx.railroadRoutes()), 200, { "X-Static-Generations": `railroad_LIRR=${B}` });
  ctx.stamps.railroad_LIRR = B;
  ctx.rows.railroad_LIRR = B;
  await advance(page, POLL_MS);
  await settle(page);
  const want = { railroad_LIRR: B, railroad_MNR: A };
  expect(await page.evaluate(() => staticTableStamps("railroadStops"))).toEqual(want);
  expect(await page.evaluate(() => staticTableStamps("railroadRoutes"))).toEqual(want);
  // Metro-North's stations and lines stay under A, and its A trains still join them. Each board carries its
  // own system's stamp alone (item 86): the LIRR's new boards the new one, Metro-North's kept boards the stamp
  // of the answer their ids came from.
  expect((await drawn(page, "MNR")).keys).toEqual(["MNR|1"]);
  expect(await page.evaluate(() => staticJoin(["railroadRoutes", "railroadStops"], "railroad_MNR"))).toBe(true);
  expect((await drawn(page, "LIRR")).urls).toEqual([`/api/railroad-arrivals/LIRR/12?g=${B}`]);
  expect((await drawn(page, "MNR")).urls.every((url) => url.endsWith(`?g=${A}`))).toBe(true);
});

test("R3h. item 86: a first railroad answer naming one system stamps that system's boards, and each board carries its own archive's stamp alone", async ({ page }) => {
  // Metro-North held no schedule when the page booted: both answers carry the LIRR alone and name it alone, and
  // so does the envelope. Before Step 4c a table that named one archive made no `g`, and every board was bare.
  const only = (rows) => rows.filter((row) => row.system === "LIRR");
  const ctx = await bootInto(page, (c) => {
    delete c.stamps.railroad_MNR;
    delete c.rows.railroad_MNR;
    c.overrides.railroadStops = (route) => json(route, only(fx.railroadStops()), 200, { "X-Static-Generations": `railroad_LIRR=${A}` });
    c.overrides.railroadRoutes = (route) => json(route, only(fx.railroadRoutes()), 200, { "X-Static-Generations": `railroad_LIRR=${A}` });
  });
  expect((await drawn(page, "LIRR")).urls).toEqual([`/api/railroad-arrivals/LIRR/12?g=${A}`]);
  await registryOpen(page, "LIRR|12");
  await settle(page);
  expect(await popupText(page), "the server answers it").not.toMatch(LOADING);
  expect((ctx.urls.railroadArrivals ?? []).map((u) => new URL(u).search)).toEqual([`?g=${A}`]);

  // Metro-North loads, under a stamp of its own: the LIRR's boards are unmoved, and Metro-North's carry its own.
  delete ctx.overrides.railroadStops;
  delete ctx.overrides.railroadRoutes;
  ctx.stamps.railroad_MNR = B;
  ctx.rows.railroad_MNR = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect((await drawn(page, "LIRR")).urls).toEqual([`/api/railroad-arrivals/LIRR/12?g=${A}`]);
  expect((await drawn(page, "MNR")).urls).toEqual([`/api/railroad-arrivals/MNR/1?g=${B}`]);
  await registryOpen(page, "MNR|1");
  await settle(page);
  expect(await popupText(page)).not.toMatch(LOADING);
});

/* ---------------- ruling 87: an answer that names a stamp is taken, whatever it carries ---------------- */

for (const sys of SYSTEMS) {
  test(`R3i. ${sys.name}: ruling 87: a swap to a publication that draws no line lets the replaced one's lines go`, async ({ page }) => {
    // The design's owed case (6.3, Known gaps: "a swap from shapes to none, reading the lines drawn"). As first
    // built the empty answer replaced nothing: the old publication's lines stayed drawn.
    const ctx = await boot(page);
    const before = await drawn(page, sys.name);
    expect(before.lines.length, "lines are drawn before the swap").toBeGreaterThan(0);
    const other = { LIRR: "MNR", MNR: "LIRR" }[sys.name];
    const beside = other && (await drawn(page, other));
    ctx.tables[sys.routes] = () => fx[sys.routes]().filter((r) => !sys.line(r));
    ctx.stamps[sys.archive] = B;
    ctx.rows[sys.archive] = B;
    const asked = ctx.urls[sys.routes].length;
    await advance(page, POLL_MS);
    await settle(page);

    const after = await drawn(page, sys.name);
    expect(after.lines, "no line of the replaced publication").toEqual([]);
    expect(after.stamps.every((s) => s.includes(B)), "both tables are the new publication's").toBe(true);
    expect(after.keys, "its stations are drawn as they were").toEqual(before.keys);
    if (other) expect((await drawn(page, other)).lines, `${other}'s lines stand`).toEqual(beside.lines);
    if (sys.name === "NJT") {
      // Its trains go on gliding from stop to stop, in a straight line where there is no track to follow (F2).
      await advance(page, POLL_MS);
      expect(await page.evaluate(() => {
        const { glide } = njtTrainRecords.get("NJ_3800");
        return { glides: !!glide, slice: !!(glide && glide._route) };
      })).toEqual({ glides: true, slice: false });
    }
    // A wholly empty answer never settles its loader (item 96): it is asked past at every poll, at the bare URL.
    // One system's empty half of a railroad answer that carries the other's does settle, as on main (a known gap).
    await advance(page, 4 * POLL_MS);
    const since = ctx.urls[sys.routes].slice(asked).map((url) => new URL(url).search);
    if (other) expect(since.length, "one request, whose answer was taken").toBe(1);
    else {
      expect(since[0]).toBe(`?g=${B}`);
      expect(since.slice(1).every((search) => search === ""), "asked past at the bare URL alone").toBe(true);
      await advance(page, 2 * POLL_MS);
      expect(ctx.urls[sys.routes].length - asked - since.length, "once a poll, its own waits by now the longer").toBe(2);
    }
    expect((await drawn(page, sys.name)).lines).toEqual([]);
  });
}

test("R3j. ruling 87: a first load of publications that draw no line is taken at its first answer, and an unnamed empty one is taken as nothing", async ({ page }) => {
  const NAMES = ["subwayRoutes", "railroadRoutes", "pathRoutes", "njtRoutes"];
  let empties = 0;
  const ctx = await installMocks(page);
  Object.assign(ctx.stamps, STAMPED_A);
  Object.assign(ctx.rows, STAMPED_A);
  for (const name of NAMES) ctx.tables[name] = () => [];
  // The ferry's load failed and is being retried: [] with no stamp twice, then its table.
  ctx.overrides.ferryRoutes = (route, fixtures) =>
    empties++ < 2 ? json(route, []) : json(route, fixtures.ferryRoutes(), 200, { "X-Static-Generations": `ferry=${A}` });
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await settle(page);
  const loaded = () => page.evaluate(() => [...staticTables.values()].filter((t) => !t.loaded).map((t) => t.name));
  expect(await loaded(), "all but the ferry's are taken").toEqual(["ferryRoutes"]);
  await advance(page, 4 * POLL_MS);
  expect(await loaded()).toEqual([]);
  expect(ctx.urls.ferryRoutes.length, "the ferry's was asked again until it named a schedule, and no more").toBe(3);
  expect((await drawn(page, "ferry")).lines.length).toBeGreaterThan(0);
});

/* ---------------- item 96: an empty answer under a stamp is taken, and asked for again ---------------- */

for (const { name, routes, live } of [
  { name: "NJT", routes: "njtRoutes", live: "njt" },
  { name: "subway", routes: "subwayRoutes", live: "subways" },
]) {
  test(`R3q. ${name}: item 96: lines that come under the stamp an empty answer named are drawn at the system's next poll`, async ({ page }) => {
    // Two builds of one publication carry one stamp and can differ in body (item 31): the server started on a
    // damaged copy, whose build draws no line, and repairs it later under the stamp it named all along. No
    // stamp will ever move, so a loader that settled on the first answer would never draw a line.
    const ctx = await bootInto(page, (c) => {
      c.tables[routes] = () => [];
    });
    const asks = () => ctx.urls[routes].map((url) => new URL(url).search);
    await advance(page, 4 * POLL_MS + 1_000);
    expect((await drawn(page, name)).lines, "nothing to draw yet").toEqual([]);
    expect(asks().every((search) => search === ""), "at the bare URL, which the server revalidates").toBe(true);

    // Repaired a second after a poll: nothing until the next one, which draws them, well inside the thirty
    // seconds main's own backoff has reached by now.
    delete ctx.tables[routes];
    await advance(page, POLL_MS - 2_000);
    expect((await drawn(page, name)).lines).toEqual([]);
    await advance(page, 1_000);
    await settle(page);
    const lines = (await drawn(page, name)).lines;
    expect(lines.length, "drawn at the next poll").toBeGreaterThan(0);
    expect((await drawn(page, name)).stamps[1], "under the stamp the empty answer named").toContain(A);

    // And settled: an answer that carried something ends the asking.
    const asked = asks().length;
    await advance(page, 6 * POLL_MS);
    expect(asks().length).toBe(asked);
    expect((await drawn(page, name)).lines).toEqual(lines);

    // The next schedule starts damaged too, and so does the one after it, which is repaired under its own stamp:
    // the asking begins again, and once.
    const archive = { NJT: "njt", subway: "subway" }[name];
    ctx.tables[routes] = () => [];
    for (const stamp of [B, C]) {
      ctx.stamps[archive] = stamp;
      ctx.rows[archive] = stamp;
      await advance(page, 3 * POLL_MS);
      expect((await drawn(page, name)).lines, "the replaced schedule's lines go").toEqual([]);
    }
    const second = asks().length;
    await advance(page, 4 * POLL_MS);
    expect(asks().length - second, "one loop to a table: once a poll").toBe(4);
    delete ctx.tables[routes];
    await advance(page, POLL_MS);
    await settle(page);
    expect((await drawn(page, name)).lines).toEqual(lines);
    expect((await drawn(page, name)).stamps[1]).toContain(C);
  });

  test(`R3r. ${name}: item 96: with its feed failing no poll names a stamp, and the lines come on the loader's own backoff, as on main`, async ({ page }) => {
    const ctx = await bootInto(page, (c) => {
      c.tables[routes] = () => [];
    });
    ctx.overrides[live] = (route) => json(route, { detail: "upstream" }, 502);
    await advance(page, 8 * POLL_MS);
    expect((await drawn(page, name)).lines).toEqual([]);
    // Every other system goes on polling and naming its own schedule, which wakes none but its own tables.
    const asked = ctx.urls[routes].length;
    await advance(page, 4 * POLL_MS);
    expect(ctx.urls[routes].length - asked, "asked every thirty seconds, and at no other system's poll").toBe(2);
    delete ctx.tables[routes];
    await advance(page, 30_000); // map.js's STATIC_RETRY_CAP_MS, the longest wait
    await settle(page);
    expect((await drawn(page, name)).lines.length).toBeGreaterThan(0);
  });
}

test("R3s. item 96: lines of a newer publication than the rows' are kept while the rows' own publication draws none", async ({ page }) => {
  // The rows trail: they were decoded under A, which draws no line, and the server's newest is B, which draws
  // some. The page follows its rows to A's nothing, asks past it and is given B's lines, which it keeps: were
  // the envelopes' A asked for again, the lines would come and go at every poll for as long as the rows trail.
  const ctx = await bootInto(page, (c) => {
    c.stamps.njt = B;
    c.rowsTables.njtRoutes = () => [];
  });
  await advance(page, POLL_MS);
  await settle(page);
  const seen = await page.evaluate(() => {
    window.__lineCounts = [];
    for (const name of ["addLayer", "removeLayer"]) {
      const was = njtRouteLines[name].bind(njtRouteLines);
      njtRouteLines[name] = (layer) => {
        const result = was(layer);
        window.__lineCounts.push(njtRouteLines.getLayers().length);
        return result;
      };
    }
    return njtRouteLines.getLayers().length;
  });
  expect(seen, "the newest publication's lines").toBeGreaterThan(0);
  expect((await njtStamps(page))[1]).toEqual({ njt: B });
  const asked = ctx.urls.njtRoutes.length;
  await advance(page, 4 * POLL_MS);
  expect(await page.evaluate(() => window.__lineCounts), "no line taken off or put on").toEqual([]);
  expect(ctx.urls.njtRoutes.length, "and nothing asked").toBe(asked);
});

test("R3x. item 96: an answer asked past an empty one before a swap never lands on the swap's tables", async ({ page }) => {
  // The page holds A's nothing and is asking past it when the server moves to B, which draws lines. The two asks
  // are never out together: the answer the first is waiting for was made before the swap, and taken after B's it
  // would take B's lines off again until the next poll.
  const gate = latch();
  const ctx = await bootInto(page, (c) => {
    c.tables.njtRoutes = () => [];
  });
  await advance(page, 4 * POLL_MS);
  let held = 0;
  ctx.overrides.njtRoutes = async (route, fixtures) => {
    if (new URL(route.request().url()).searchParams.has("g")) {
      return json(route, fixtures.njtRoutes(), 200, { "X-Static-Generations": `njt=${B}` });
    }
    held += 1;
    await gate.held;
    return json(route, [], 200, { "X-Static-Generations": `njt=${A}` });
  };
  await page.evaluate(() => void refreshAll());
  // The count is this side's, kept by the route handler, which runs after the page has the fetch out: so it is waited
  // for, and not read (item 109: read, it was 0 in 3 runs of 30).
  await expect.poll(() => held, "asking past A's nothing").toBe(1);
  await settleHolding(page, { fetches: 1 });
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await page.evaluate(() => void refreshAll());
  await settleHolding(page, { fetches: 1 });
  expect((await njtStamps(page))[1], "B's is not asked for beside it").toEqual({ njt: A });
  gate.release();
  await settle(page);
  expect((await njtStamps(page))[1], "and is, the moment it is answered").toEqual({ njt: B });
  expect((await drawn(page, "NJT")).lines.length).toBeGreaterThan(0);
  expect(held).toBe(1);
});

test("R4b. item 96: a poll that names a swap asks for its table alone, and not past the nothing it replaces as well", async ({ page }) => {
  // R3x's other order, and the usual one: the loop is waiting when the poll comes, and the one call both starts
  // the refetch and would end the wait.
  const ctx = await bootInto(page, (c) => {
    c.tables.njtRoutes = () => [];
  });
  await advance(page, 4 * POLL_MS);
  const gate = latch();
  const asked = ctx.urls.njtRoutes.length;
  ctx.overrides.njtRoutes = async (route, fixtures) => {
    await gate.held;
    return json(route, fixtures.njtRoutes(), 200, { "X-Static-Generations": `njt=${B}` });
  };
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await page.evaluate(() => void refreshAll());
  await expect.poll(() => ctx.urls.njtRoutes.length, "the held ask is in the mock's list (item 109)").toBeGreaterThan(asked);
  await settleHolding(page, { fetches: 1 });
  expect(ctx.urls.njtRoutes.slice(asked).map((url) => new URL(url).search)).toEqual([`?g=${B}`]);
  gate.release();
  await settle(page);
  expect((await drawn(page, "NJT")).lines.length).toBeGreaterThan(0);
  expect(ctx.urls.njtRoutes.length).toBe(asked + 1);
});

test("R4c. item 96: where the newest schedule draws no line and the rows' own does, the rows' is asked for, whichever came first, and its lines stay", async ({ page }) => {
  // The rows are A's and trail; the server's newest is B, which draws nothing. A table that first loads after its
  // system's rows is behind them with nothing yet having said so, and the loop, asking past B's nothing, once
  // noted A as asked for when it never had been.
  const gate = latch();
  const ctx = await bootInto(page, (c) => {
    // NJ Transit's routes are held at boot on purpose, until its rows are on the page: the rows first.
    c.bootOrder = false;
    c.stamps.njt = B;
    c.overrides.njtRoutes = async (route, fixtures) => {
      if (new URL(route.request().url()).searchParams.get("g") === A) {
        return json(route, fixtures.njtRoutes(), 200, { "X-Static-Generations": `njt=${A}` });
      }
      if (c.counts.njtRoutes === 1) await gate.held;
      return json(route, [], 200, { "X-Static-Generations": `njt=${B}` });
    };
    void page.waitForFunction(() => typeof njtTrainRecords !== "undefined" && njtTrainRecords.size > 0).then(gate.release);
  });
  await advance(page, 2 * POLL_MS);
  await settle(page);
  const asks = () => ctx.urls.njtRoutes.map((url) => new URL(url).search);
  expect(asks()).toEqual(["", `?g=${A}`]);
  expect((await njtStamps(page))[1]).toEqual({ njt: A });
  const lines = (await drawn(page, "NJT")).lines;
  expect(lines.length).toBeGreaterThan(0);
  // The loop's own next turn finds a table that holds something, and asks nothing that would take it off.
  await advance(page, 6 * POLL_MS);
  expect((await drawn(page, "NJT")).lines).toEqual(lines);
  expect(asks()).toEqual(["", `?g=${A}`]);
});

test("R4d. item 96: lines whose swap throws are asked for again: the table still holds nothing", async ({ page }) => {
  const ctx = await bootInto(page, (c) => {
    c.tables.njtRoutes = () => [];
  });
  await advance(page, 4 * POLL_MS);
  await page.evaluate(() => {
    const add = njtRouteLines.addLayer.bind(njtRouteLines);
    window.__threw = 0;
    njtRouteLines.addLayer = (layer) => {
      if (window.__threw++ === 0) throw new Error("a swap that throws");
      return add(layer);
    };
  });
  delete ctx.tables.njtRoutes;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await page.evaluate(() => window.__threw), "the swap threw").toBe(1);
  expect((await drawn(page, "NJT")).lines).toEqual([]);
  await advance(page, 2 * POLL_MS);
  await settle(page);
  expect((await drawn(page, "NJT")).lines.length).toBeGreaterThan(0);
});

/* ---------------- item 97: a loader asks with the stamps it has ---------------- */

for (const lone of [
  { system: "LIRR", archive: "railroad_LIRR", other: "railroad_MNR", station: "LIRR|12", board: fx.railroadArrivalsLirr, says: /8412|Babylon/ },
  { system: "MNR", archive: "railroad_MNR", other: "railroad_LIRR", station: "MNR|1", board: fx.railroadArrivals, says: /795|Hudson/ },
]) {
  test(`R3t. ${lone.system}: item 97: with one railroad held and its rows trailing its swap, the page asks for the rows' tables by the one stamp it has, and a board shows its rows`, async ({ page }) => {
    // The other railroad holds no schedule and is named by nothing. This one's archive was swapped to B while
    // its feed was held, so its rows are A's, and the page opened then loads B's tables. It asked for the rows'
    // by a `g` of both archives' stamps or by none, so it could only ask for B's again, and every board, asked
    // under B, was refused and said it was loading for as long as the rows trailed.
    const only = (rows) => rows.filter((row) => row.system === lone.system);
    const ctx = await bootInto(page, (c) => {
      delete c.stamps[lone.other];
      delete c.rows[lone.other];
      c.stamps[lone.archive] = B;
      for (const key of ["railroadStops", "railroadRoutes"]) {
        c.overrides[key] = (route) => {
          // The server's rule (items 32 and 80), with one railroad held: its `g` is one stamp.
          const rows = new URL(route.request().url()).searchParams.get("g") === A;
          return json(route, only(fx[key]()), 200, { "X-Static-Generations": `${lone.archive}=${rows ? A : B}` });
        };
      }
    });
    await advance(page, POLL_MS);
    await settle(page);
    for (const key of ["railroadStops", "railroadRoutes"]) {
      expect(ctx.urls[key].map((url) => new URL(url).search), `${key}: the newest, then the rows'`).toEqual(["", `?g=${A}`]);
      expect(await page.evaluate((name) => staticTableStamps(name), key)).toEqual({ [lone.archive]: A });
    }
    await registryOpen(page, lone.station);
    await settle(page);
    const text = await popupText(page);
    expect(text).not.toMatch(LOADING);
    expect(text).toMatch(lone.says);
    expect(ctx.urls.railroadArrivals.map((url) => new URL(url).search)).toEqual([`?g=${A}`]);
  });
}

/* ---------------- ruling 89: a station with no served name, and a route the next schedule renumbers ---------------- */

for (const sys of SYSTEMS) {
  test(`R3l. ${sys.name}: ruling 89: a station with no served name is carried across a swap to no other, whichever surface has it open`, async ({ page }) => {
    // Two publications that each serve a station with no name under one id, at two different places. As first
    // built both entries were named by the id, so each read as the other and the board went along.
    const NAMELESS = "990";
    const prefix = { subway: "subway", PATH: "PATH", ferry: "ferry" }[sys.name] ?? sys.name;
    const withNameless = (lat) => () => {
      const stations = fx[sys.stops]();
      return [...stations, { ...stations.find(sys.keep), id: NAMELESS, name: null, lat, lon: -73.9 }];
    };
    const ctx = await bootInto(page, (c) => {
      c.tables[sys.stops] = withNameless(40.61);
    });
    await registryOpen(page, `${prefix}|${NAMELESS}`);
    await page.evaluate((key) => {
      if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
      selectStation(key);
    }, `${prefix}|${NAMELESS}`);
    await settle(page);
    expect((await panel(page)).detail, "shown by its id").toContain(NAMELESS);
    expect(await page.evaluate(() => openPopupsOnMap().length)).toBe(1);

    ctx.tables[sys.stops] = withNameless(40.71);
    ctx.stamps[sys.archive] = B;
    ctx.rows[sys.archive] = B;
    await advance(page, POLL_MS);
    await settle(page);
    const moved = await page.evaluate((key) => stationRegistry.find((entry) => entry.key === key).lat, `${prefix}|${NAMELESS}`);
    expect(moved, "the new publication's own is in the registry").toBe(40.71);
    expect(await panel(page), "the panel let the replaced one go").toEqual({ key: null, url: null, detail: "" });
    expect(await page.evaluate(() => openPopupsOnMap().length), "and so did its popup").toBe(0);
  });
}

for (const sys of ROUTE_EXCHANGES) {
  test(`R3m. ${sys.name}: ruling 89: the announcer says nothing of a route renumbered under the same departures, and says a renamed one once`, async ({ page }) => {
    const [C, OLD] = ["c3c3c3c3c3c3c3c3", sys.ids[0]];
    const NEW = `${OLD}77`;
    const renumbering = (id) => (id === OLD ? NEW : id);
    const routes = (rename = (name) => name) => () =>
      fx[sys.routes]().map((r) => (sys.inSystem(r) && r[sys.idField] === OLD ? { ...r, [sys.idField]: NEW, name: rename(r.name) } : r));
    let boardRoute = OLD;
    // The rows are dated as the clock moves, so that no row's age becomes news of its own on the way.
    let elapsed = 0;
    const move = async (ms) => {
      await advance(page, ms);
      elapsed += ms / 1_000;
    };
    const dated = (body) => JSON.parse(JSON.stringify(body), (key, value) => (key === "observed_at" && value != null ? value + elapsed : value));
    const ctx = await bootInto(page, (c) => {
      c.overrides[sys.arrivals] = (route) =>
        json(route, { ...dated(sys.board(boardRoute)), static_generations: { [sys.archive]: c.rows[sys.archive] } });
    });
    await page.evaluate((key) => {
      if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
      selectStation(key);
    }, sys.key);
    await settle(page);
    const name = fx[sys.routes]().find((r) => sys.inSystem(r) && r[sys.idField] === OLD).name;
    const firstRow = () => page.evaluate(() => document.querySelector("#stations-detail ul.station-arrivals li").textContent);
    expect((await regions(page)).stationsAnnounce, "the board was spoken when it was opened").toContain(name);
    await watchRegions(page);

    // B renumbers the route. Its routes table answers 503 at first, so the board of B's schedule is on screen
    // with the name out, shown by the id.
    ctx.overrides[sys.routes] = (route) => json(route, { detail: "warming" }, 503);
    ctx.tables[sys.routes] = routes();
    ctx.tables[sys.stops] = () => fx[sys.stops]().map((s) => (sys.inSystem(s) ? { ...s, routes: (s.routes ?? []).map(renumbering) } : s));
    boardRoute = NEW;
    ctx.stamps[sys.archive] = B;
    ctx.rows[sys.archive] = B;
    await move(POLL_MS);
    expect(await firstRow(), "the name is out while the routes table is").toContain(NEW);
    expect(await firstRow()).not.toContain(name);
    expect((await regionTexts(page))["stations-announce"], "a name fallen back to its id is no news").toEqual([]);
    delete ctx.overrides[sys.routes];
    await move(2 * POLL_MS);
    expect(await page.evaluate(([n, a]) => staticTableStamps(n)[a], [sys.routes, sys.archive]), "the routes table followed").toBe(B);
    expect(await firstRow(), "the name is back").toContain(name);
    expect((await regionTexts(page))["stations-announce"], "and neither is its return, nor the id's own change").toEqual([]);

    // C names the same route otherwise: what the announcer would say has changed.
    ctx.tables[sys.routes] = routes((was) => `${was} Express`);
    ctx.stamps[sys.archive] = C;
    ctx.rows[sys.archive] = C;
    await move(POLL_MS);
    await move(POLL_MS);
    const said = (await regionTexts(page))["stations-announce"].filter(Boolean);
    expect(said, "spoken once").toEqual([expect.stringContaining(`${name} Express`)]);
  });
}

/* ---------------- ruling 95: a reload's marks, between its landing and the next poll ---------------- */

const vehicleMarks = (page) =>
  page.evaluate(() => {
    const registries = { LIRR: railroads, PATH: pathTrainRecords, ferry: ferryBoatRecords, NJT: njtTrainRecords };
    const firsts = { LIRR: "LIRR|lirr-placed-1", PATH: "p-1", ferry: "H1", NJT: "NJ_3800" };
    return Object.fromEntries(
      Object.entries(firsts).map(([system, key]) => {
        const el = registries[system].get(key).marker.getElement();
        const [fill] = [...el.innerHTML.matchAll(/fill(?:="|: )(#[0-9a-fA-F]{3,6})/g)].map((m) => m[1]);
        return [system, `${el.getAttribute("aria-label").split(", ")[0]} ${fill}`];
      }),
    );
  });

const MARK_TABLES = ["railroadRoutes", "pathRoutes", "ferryRoutes", "njtRoutes"];

test("R3k. item 99: a reloaded routes table redraws its system's marks when it lands, not at that system's next poll", async ({ page }) => {
  // The rows come first: the poll that names B draws its rows while the tables are A's, so nothing joins, and
  // only then are B's tables asked for. As found, and on main for NJ Transit, a reload redrew no mark: each wore
  // its route's id on the neutral colour, a boat no route at all, for the whole of the next poll interval.
  const ctx = await boot(page);
  const NAMED = {
    LIRR: "LIRR Babylon Branch #00985F",
    PATH: "Newark - World Trade Center #d93a30",
    ferry: "East River #00839c",
    NJT: "Northeast Corridor #DD3439",
  };
  const FALLBACK = { LIRR: "LIRR route 1 #6d6e71", PATH: "PATH route 862 #546e7a", ferry: "Unassigned route #78909c", NJT: "NJ Transit route 9 #6d6e71" };
  expect(await vehicleMarks(page)).toEqual(NAMED);
  // The four tables' answers are held, so the moment between the rows and the tables can be read.
  const gate = latch();
  for (const key of MARK_TABLES) {
    const header = STATIC_ARCHIVES_OF[key].map((archive) => `${archive}=${B}`).join(", ");
    ctx.overrides[key] = async (route) => {
      await gate.held;
      return json(route, fx[key](), 200, { "X-Static-Generations": header });
    };
  }
  Object.assign(ctx.stamps, Object.fromEntries(Object.keys(STAMPED_A).map((archive) => [archive, B])));
  Object.assign(ctx.rows, ctx.stamps);
  // The next poll, with no clock moved: a clock move waits for every fetch, and four are held.
  await page.evaluate(() => void refreshAll());
  await settleHolding(page, { fetches: MARK_TABLES.length });
  const stamps = () => page.evaluate((names) => names.map((name) => Object.values(staticTableStamps(name))), MARK_TABLES);
  expect(await stamps(), "the rows are B's and the tables are not yet").toEqual([[A, A], [A], [A], [A]]);
  expect(await vehicleMarks(page), "nothing is joined across the two").toEqual(FALLBACK);
  const polls = () => ["railroads", "path", "ferry", "njt"].map((key) => ctx.counts[key]);
  const before = polls();
  gate.release();
  await settle(page);
  expect(await stamps(), "every table has landed").toEqual([[B, B], [B], [B], [B]]);
  expect(await vehicleMarks(page), "named by it, the clock not moved").toEqual(NAMED);
  expect(polls(), "and no poll made").toEqual(before);
});

test("R3u. item 99: a reload's redraw is guarded as a first load's: one that throws leaves the new table standing, and the next poll draws the marks", async ({ page }) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(String(error)));
  const ctx = await boot(page);
  await page.evaluate(() => {
    const { redraw } = staticTables.get("njtRoutes");
    staticTables.get("njtRoutes").redraw = () => {
      window.__redraws = (window.__redraws ?? 0) + 1;
      if (window.__redraws > 1) return redraw();
      throw new Error("a redraw that throws");
    };
  });
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await page.evaluate(() => window.__redraws)).toBe(1);
  expect((await njtStamps(page))[1], "the table stands, under its own stamp").toEqual({ njt: B });
  expect((await vehicleMarks(page)).NJT, "the redraw could not run").toBe("NJ Transit route 9 #6d6e71");
  const asked = ctx.urls.njtRoutes.length;
  await advance(page, POLL_MS);
  await settle(page);
  expect((await vehicleMarks(page)).NJT).toBe("Northeast Corridor #DD3439");
  expect(ctx.urls.njtRoutes.length, "a loader that took its answer asks no more").toBe(asked);
  expect(errors).toEqual([]);
});

test("R3v. item 99: a popup open on a train across a swap is named by the new table when it lands, focus kept and nothing said", async ({ page }) => {
  const ctx = await boot(page);
  await page.evaluate(() => railroads.get("LIRR|lirr-placed-1").marker.openPopup());
  await page.locator(".leaflet-popup-close-button").focus();
  await settle(page);
  expect(await popupText(page)).toContain("Babylon Branch");
  await watchRegions(page);
  ctx.tables.railroadRoutes = () => fx.railroadRoutes().map((r) => (r.name === "Babylon Branch" ? { ...r, name: "Babylon Line" } : r));
  ctx.stamps.railroad_LIRR = B;
  ctx.rows.railroad_LIRR = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await popupText(page)).toContain("Babylon Line");
  expect(await page.evaluate(() => document.activeElement.className)).toBe("leaflet-popup-close-button");
  expect(Object.values(await regionTexts(page)).flat(), "nothing said").toEqual([]);
});

test("R3w. item 99: rows of another stamp than the reloaded table's keep the marks they were drawn with: neither its names nor the fallback", async ({ page }) => {
  // A 409's header moves the tables to B while the trains on screen are A's (item 33). Applied again they would
  // join nothing and lose the names A's table gave them, so they are left as drawn until a poll brings B's.
  const ctx = await boot(page);
  ctx.tables.njtRoutes = () => fx.njtRoutes().map((r) => ({ ...r, name: `Another ${r.name}` }));
  ctx.stamps.njt = B;
  await page.evaluate((stamp) => noteLiveStamps({ njt: stamp }), B);
  await settle(page);
  expect((await njtStamps(page))[1]).toEqual({ njt: B });
  expect((await vehicleMarks(page)).NJT).toBe("Northeast Corridor #DD3439");
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect((await vehicleMarks(page)).NJT).toBe("Another Northeast Corridor #DD3439");
});

test("R3b. item 39: a subway routes reload tags its new ribbons from its own answer, never the old table's route ids", async ({ page }) => {
  // A's routes table draws 1, 2 and A; B's answer draws 1 and A. 2 shares the 1's trunk, and no train
  // runs it, so B's 1 ribbon carries 1 alone.
  await bootInto(page, (c) => {
    c.tables.subwayRoutes = () => [...fx.subwayRoutes(), { route: "2", polylines: [[[40.75, -73.99], [40.77, -73.98]]] }];
  });
  // The build of B's answer, run as a reload's build runs, beside A's table and off the map.
  const sets = await page.evaluate((routes) => {
    const collector = { addLayer: () => collector };
    const ribbons = [];
    drawRibbons(routes, collector, ribbons);
    return Object.fromEntries(ribbons.filter((r) => r.part === "line").map((r) => [r.route, r.routes]));
  }, fx.subwayRoutes());
  expect(await page.evaluate(() => [...routeIndex.keys()].sort())).toEqual(["1", "2", "A"]);
  expect(sets["1"], "B's 1 ribbon counts no route only A's table drew").toEqual(["1"]);
  expect(sets.A).toEqual(["A"]);
});

test("R3c. item 33: a result row is a drawn link: left on screen across a swap, it opens nothing", async ({ page }) => {
  const ctx = await boot(page);
  // Hoboken open in the panel, and "Penn" in the search box: two rows, New York Penn (109 under A) and
  // Newark Penn (112).
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|12");
    document.getElementById("stations-search").value = "Penn";
    renderStationResults();
  });
  await settle(page);
  const rowKeys = () => page.evaluate(() => [...document.querySelectorAll("#stations-results [data-station-key]")].map((b) => b.dataset.stationKey));
  expect(await rowKeys()).toEqual(expect.arrayContaining(["NJT|109", "NJT|112"]));
  // B trades the two Penns' ids, and the panel's repaint at the swap throws once, before the rows are
  // rebuilt, so A's rows stay on screen.
  await page.evaluate(() => {
    const real = renderStationDetail;
    let thrown = false;
    window.renderStationDetail = (...args) => {
      if (!thrown) {
        thrown = true;
        throw new Error("the panel's repaint failed");
      }
      return real(...args);
    };
  });
  ctx.tables.njtStops = NJT_PENNS_EXCHANGED;
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await page.evaluate((stamp) => noteLiveStamps({ njt: stamp }), B);
  await expect.poll(() => njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);
  await settle(page);
  const stale = await page.evaluate(() => {
    const row = [...document.querySelectorAll("#stations-results [data-station-key]")].find((b) => b.textContent.includes("New York Penn"));
    return row ? row.dataset.stationKey : null;
  });
  expect(stale, "A's New York Penn row is still on screen, keyed 109").toBe("NJT|109");
  // Pressed: 109 is Newark Penn under B. The row opens nothing; the panel stays on Hoboken.
  await page.evaluate(() => {
    [...document.querySelectorAll("#stations-results [data-station-key]")].find((b) => b.textContent.includes("New York Penn")).click();
  });
  await settle(page);
  expect((await panel(page)).key, "a row drawn before the swap opens nothing").toBe("NJT|12");
  // A row drawn now opens its station.
  await page.evaluate(() => renderStationResults());
  await page.evaluate(() => {
    [...document.querySelectorAll("#stations-results [data-station-key]")].find((b) => b.textContent.includes("New York Penn")).click();
  });
  await settle(page);
  expect((await panel(page)).key).toBe("NJT|112");
  expect((await panel(page)).detail).toContain("New York Penn Station");
});

test("R3d. item 33: rows of two envelopes, left by an apply that threw part way, join nothing until an apply succeeds", async ({ page }) => {
  const ctx = await boot(page);
  // Train 6633 dwells at 12, Hoboken under A; B exchanges stop ids 12 and 112 (Newark Penn's under A).
  await page.evaluate(() => njtTrainRecords.get("NJ_6633").marker.openPopup());
  await settle(page);
  // The server moves to B. The trains poll that names B throws part way through its apply, on the
  // first train, so 6633 keeps its A row (at 12, Hoboken) while the tables follow to B.
  await page.evaluate(() => {
    const real = njtMarkerName;
    let thrown = false;
    window.njtMarkerName = (train, ...rest) => {
      if (!thrown && train.id === "NJ_3800") {
        thrown = true;
        throw new Error("the trains' apply failed part way");
      }
      return real(train, ...rest);
    };
  });
  ctx.tables.njtStops = NJT_EXCHANGED;
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);
  const across = await page.evaluate(() => {
    const record = njtTrainRecords.get("NJ_6633");
    return { stop: record.latest.stop_id, rows: rowsStamps.njt, popup: njtTrainPopup(record) };
  });
  expect(across.stop, "6633's row is A's, kept past the throw").toBe("12");
  expect(across.popup, "an A row joins no B table: no link to the station B gave 12").not.toContain("Also here");
  expect(across.rows, "the rows on screen are of two envelopes").not.toBe(B);
  // The next apply succeeds: the rows are B's, and B's 12 is Newark Penn.
  await advance(page, POLL_MS);
  await settle(page);
  const back = await page.evaluate(() => [rowsStamps.njt, njtTrainPopup(njtTrainRecords.get("NJ_6633"))]);
  expect(back[0]).toBe(B);
  expect(back[1]).toContain("Also here: Newark Penn Station");
});

test("R3n. item 33: an empty poll that keeps the last rows keeps the stamp they came with", async ({ page }) => {
  // Owed to Step 4 (6.3). A railroads poll answers no train under B's stamp: the reload starts, the last trains
  // stay on screen for the grace, and they are still A's. B gives the LIRR's route 1 to another branch.
  const ctx = await bootInto(page, (c) => {
    c.tables.railroadRoutes = () => [...fx.railroadRoutes(), { ...fx.railroadRoutes().find((r) => r.system === "LIRR"), route: "2", name: "Hempstead Branch" }];
  });
  const name = () => page.evaluate(() => railroads.get("LIRR|lirr-placed-1").marker.getElement().getAttribute("aria-label"));
  expect(await name()).toContain("Babylon Branch");
  const both = ctx.tables.railroadRoutes;
  ctx.tables.railroadRoutes = () => both().map((r) => (r.system === "LIRR" ? { ...r, route: exchange(["1", "2"])(r.route) } : r));
  ctx.stamps.railroad_LIRR = B;
  ctx.overrides.railroads = (route, fixtures) =>
    json(route, { ...fixtures.railroads(), data: [], static_generations: { railroad_LIRR: B, railroad_MNR: A } });
  await advance(page, POLL_MS);
  await advance(page, 1_000);
  expect(await page.evaluate(() => [staticTableStamps("railroadRoutes").railroad_LIRR, rowsStamps.railroad_LIRR])).toEqual([B, A]);
  expect(await page.evaluate(() => railroads.size), "the last trains are kept").toBe(2);
  // Drawn as it was, and whatever words it anew (its popup, a second's render) joins A's route 1 to no table of B's.
  expect(await name()).toContain("Babylon Branch");
  const popup = await page.evaluate(() => railroadPopup(railroads.get("LIRR|lirr-placed-1")));
  expect(popup, "A's route 1 is not B's").not.toContain("Hempstead Branch");
  // The control: rows of B's, and its route 1 is the Hempstead Branch.
  delete ctx.overrides.railroads;
  ctx.rows.railroad_LIRR = B;
  await advance(page, POLL_MS);
  expect(await name()).toContain("Hempstead Branch");
});

test("R3o. item 35: a first load whose commit throws is a first load still: nothing of it stands, and its retry draws the table", async ({ page }) => {
  // Owed to Step 4 (6.3). The transaction undoes the steps made; `loaded` goes back with the stamp.
  const gate = latch();
  const ctx = await installMocks(page);
  // PATH's routes are held at boot on purpose, until the page can be made to throw at them.
  ctx.bootOrder = false;
  Object.assign(ctx.stamps, STAMPED_A);
  Object.assign(ctx.rows, STAMPED_A);
  ctx.overrides.pathRoutes = async (route, fixtures) => {
    await gate.held;
    return json(route, fixtures.pathRoutes(), 200, { "X-Static-Generations": `path=${A}` });
  };
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await settleHolding(page, { fetches: 1 });
  await page.evaluate(() => {
    const real = swapLayerSet;
    window.__threw = 0;
    window.swapLayerSet = (...args) => {
      const out = real(...args);
      if (window.__threw++ === 0) throw new Error("the first load's commit failed");
      return out;
    };
  });
  gate.release();
  await expect.poll(() => page.evaluate(() => window.__threw)).toBe(1);
  await settle(page);
  const now = () =>
    page.evaluate(() => {
      const table = staticTables.get("pathRoutes");
      const diamond = pathTrainRecords.get("p-1").marker.getElement();
      return { loaded: table.loaded, stamps: table.stamps, names: pathRouteNames.size, lines: pathRouteLines.getLayers().length > 0, red: diamond.innerHTML.includes("#d93a30") };
    });
  expect(await now()).toEqual({ loaded: false, stamps: null, names: 0, lines: false, red: false });
  await advance(page, 5_000);
  expect(ctx.urls.pathRoutes.length, "asked once more").toBe(2);
  const after = await now();
  expect(after).toMatchObject({ loaded: true, stamps: { path: A }, lines: true, red: true });
  expect(after.names).toBeGreaterThan(0);
});

test("R3p. item 33: an apply that throws under an envelope naming no stamp leaves the kept rows joined to nothing", async ({ page }) => {
  // Owed to Step 4 (6.3, choice 32): the rows of two envelopes mark every archive either of them named, and here
  // only the kept rows' did.
  const ctx = await boot(page);
  const crosslinks = () => page.evaluate(() => njtTrainPopup(njtTrainRecords.get("NJ_6633")).includes("Also here"));
  expect(await crosslinks(), "a train at Hoboken links the station").toBe(true);
  await page.evaluate(() => {
    const real = njtMarkerName;
    let thrown = false;
    window.njtMarkerName = (train, ...rest) => {
      if (!thrown && train.id === "NJ_3800") {
        thrown = true;
        throw new Error("the trains' apply failed part way");
      }
      return real(train, ...rest);
    };
  });
  delete ctx.rows.njt;
  await advance(page, POLL_MS);
  expect(await page.evaluate(() => rowsStamps.njt), "marked, though the envelope that threw named nothing").toBe(await page.evaluate(() => ROWS_OF_TWO_ENVELOPES));
  expect(await crosslinks()).toBe(false);
  // An apply that succeeds under no stamp joins as before the stamps (item 19).
  await advance(page, POLL_MS);
  expect(await page.evaluate(() => rowsStamps.njt ?? null)).toBe(null);
  expect(await crosslinks()).toBe(true);
});

test("R3e. item 39: the marker an open popup keeps across a swap takes the new entry's ring and label, never the old table's", async ({ page }) => {
  const ctx = await boot(page);
  // Times Sq's popup open. Under A the stop's routes are one trunk's (1, 2, 3), a dot; under B it gains
  // the A, another trunk, and is a transfer station, a ring with a hub's label.
  await registryOpen(page, "subway|127");
  await settle(page);
  const look = () =>
    page.evaluate(() => {
      const marker = stationRegistry.find((e) => e.key === "subway|127").marker;
      const tooltip = marker.getTooltip();
      return { radius: marker.options.radius, ring: marker.options.stroke, label: tooltip ? tooltip.options.className : null, open: marker.isPopupOpen() };
    });
  const before = await look();
  const local = await page.evaluate(() => [STATION_LOCAL_RADIUS, STATION_TRANSFER_RADIUS]);
  expect(before.radius, "a dot under A").toBe(local[0]);
  ctx.tables.subwayStops = () => fx.subwayStops().map((s) => (s.id === "127" ? { ...s, routes: [...s.routes, "A"] } : s));
  ctx.stamps.subway = B;
  ctx.rows.subway = B;
  await advance(page, POLL_MS);
  await settle(page);
  const after = await look();
  expect(after.open, "the popup kept its marker").toBe(true);
  const built = await page.evaluate(() => stationLabelClass(["1", "2", "3", "A"]));
  expect(after, "the kept marker wears B's look").toEqual({ radius: local[1], ring: true, label: built, open: true });
});

test("R3f. item 35: a commit's tail that throws after its transaction leaves the new tables under their own stamp", async ({ page }) => {
  const ctx = await boot(page);
  // The subway routes commit's repaint of the key, after its transaction, throws once; so does the
  // subway stations commit's `after` (the zoom band's repaint).
  // Each throws only inside its table's commit (while the table is committing), never on the
  // trains' own repaint.
  await page.evaluate(() => {
    for (const [name, table] of [["refreshSubwayKey", "subwayRoutes"], ["paintZoomBand", "subwayStops"]]) {
      const real = window[name];
      let thrown = false;
      window[name] = (...args) => {
        if (!thrown && staticTables.get(table).committing) {
          thrown = true;
          window.__tailsThrown = (window.__tailsThrown ?? 0) + 1;
          throw new Error(`${name} failed after the transaction`);
        }
        return real(...args);
      };
    }
  });
  ctx.tables.subwayRoutes = () => fx.subwayRoutes().map((r) => moved(r));
  ctx.tables.subwayStops = () => renumbered(fx.subwayStops());
  ctx.stamps.subway = B;
  ctx.rows.subway = B;
  await advance(page, POLL_MS);
  await settle(page);
  const after = await drawn(page, "subway");
  // The tables were swapped whole, and they carry B's stamp: the trains' B rows join them.
  expect(after.stamps, "each swapped table under the stamp of the answer it took").toEqual([JSON.stringify({ subway: B }), JSON.stringify({ subway: B })]);
  expect(after.keys).toEqual(renumbered(fx.subwayStops()).map((s) => `subway|${s.id}`).sort());
  expect(await page.evaluate(() => staticJoin(["subwayRoutes", "subwayStops"], "subway"))).toBe(true);
  expect(await page.evaluate(() => window.__tailsThrown), "both tails threw, inside their commits").toBe(2);
});

test("R3g. item 33: a PATH train's diamond changes with its row, so an apply that throws later leaves no row under another's icon", async ({ page }) => {
  const ctx = await bootInto(page, (c) => {
    c.overrides.path = (route) => json(route, { ...fx.pathAdvanced(), static_generations: { path: c.rows.path } });
  });
  await advance(page, POLL_MS);
  const fallbackIcon = () => page.evaluate(() => pathTrainIcon(PATH_FALLBACK_COLOR).options.html);
  const iconOf = (id) => page.evaluate((key) => pathTrainRecords.get(key).marker.options.icon.options.html, id);
  expect(await iconOf("p-2"), "under A, p-2 wears its route's colour").not.toBe(await fallbackIcon());
  // The trains' envelope moves to B while the routes table cannot follow (its answer fails), and the
  // apply throws on p-2's name, after its row is taken.
  await page.evaluate(() => {
    const real = pathMarkerName;
    let thrown = false;
    window.pathMarkerName = (train, ...rest) => {
      if (!thrown && train.id === "p-2") {
        thrown = true;
        throw new Error("the PATH apply failed part way");
      }
      return real(train, ...rest);
    };
  });
  ctx.overrides.pathRoutes = (route) => json(route, { detail: "warming" }, 503);
  ctx.stamps.path = B;
  ctx.rows.path = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await page.evaluate(() => rowsStamps.path), "the rows on screen are of two envelopes").not.toBe(A);
  expect(await iconOf("p-2"), "its diamond is the one B's row resolves to against A's table: the fallback").toBe(await fallbackIcon());
});

/* ---------------- Known gaps at merge, pinned as built ---------------- */

test("R2l. AS BUILT (a known gap): while NJ Transit's trains poll fails after a swap, its alerts stay off its stations", async ({ page }) => {
  // Q24's window, longer than "until the reload lands": the server holds B and AlertFeed names B,
  // but the rows the trains poll keeps serving are A's, so the page keeps A's tables, and its
  // stations' alerts stay off for as long as the trains poll fails. Recorded in the design's 6.3
  // Known gaps at merge, owed to a later branch that re-rules Q24's join.
  const ctx = await boot(page, { alerts: () => fx.stationAlertList() });
  ctx.alertStamps.njt = A;
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|109");
  });
  await advance(page, 60_000);
  await advance(page, 1_000);
  await expect.poll(async () => (await panel(page)).detail).toContain("platforms closed");
  ctx.stamps.njt = B;
  ctx.alertStamps.njt = B; // the server swapped; its rows did not (the trains poll fails)
  for (let minute = 0; minute < 5; minute++) {
    await advance(page, 60_000);
    await advance(page, 1_000);
    expect((await panel(page)).detail, `minute ${minute + 1} of the outage`).not.toContain("platforms closed");
    expect(await page.evaluate(() => JSON.stringify(staticTableStamps("njtStops")))).toBe(JSON.stringify({ njt: A }));
  }
  // The trains poll recovers under B: the tables follow, and the alerts return.
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, 1_000);
  await expect.poll(async () => (await panel(page)).detail).toContain("platforms closed");
});

test("R2m. AS BUILT (a known gap): after a swap, the alerts stay off until the next alerts poll names the new stamp", async ({ page }) => {
  const ctx = await boot(page, { alerts: () => fx.stationAlertList() });
  ctx.alertStamps.njt = A;
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|109");
  });
  await advance(page, 60_000);
  await advance(page, 1_000);
  await expect.poll(async () => (await panel(page)).detail).toContain("platforms closed");
  // The tables reload to B on the next vehicle poll; AlertFeed still names A until its own poll.
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await advance(page, POLL_MS);
  await settle(page);
  await advance(page, 1_000);
  expect(await page.evaluate(() => JSON.stringify(staticTableStamps("njtStops")))).toBe(JSON.stringify({ njt: B }));
  expect((await panel(page)).detail, "off until AlertFeed names B").not.toContain("platforms closed");
  ctx.alertStamps.njt = B;
  await advance(page, 60_000);
  await advance(page, 1_000);
  await expect.poll(async () => (await panel(page)).detail).toContain("platforms closed");
});

/* ---------------- items 101 and 102: the subway's key and its trains' track, across a swap ---------------- */

// The subway's routes endpoint answering B's table, held until released.
function heldSubwayRoutes(ctx, body = fx.subwayRoutes) {
  const gate = latch();
  ctx.overrides.subwayRoutes = async (route) => {
    await gate.held;
    return json(route, body(), 200, { "X-Static-Generations": `subway=${ctx.stamps.subway}` });
  };
  return gate;
}
const subwayMoves = (ctx, stamp) => {
  ctx.stamps.subway = stamp;
  ctx.rows.subway = stamp;
};

// The page with route 2 pressed and keyboard focus on it: a route only a train names, on the 1's trunk, so pressing
// it lights the 1's line. `trains.body` is what the subway's poll carries.
async function bootPressing2(page) {
  const trains = { body: subwaysWithA2 };
  const ctx = await bootInto(page, (c) => {
    c.overrides.subways = (route) => json(route, { ...trains.body(), static_generations: { subway: c.rows.subway } });
  });
  await advance(page, POLL_MS);
  await page.evaluate(() => {
    window.__two = subwayKeyBullets.get("2");
    window.__two.focus();
    window.__two.click();
  });
  await settle(page);
  return { ctx, trains };
}
const press2 = (page) => page.evaluate(() => subwayKeyBullets.get("2").click());
const keyAndLines = (page) =>
  page.evaluate(() => ({
    key: [...subwayKeyBullets.keys()],
    pressed: [...document.querySelectorAll("#subway-key [aria-pressed='true']")].map((el) => el.textContent),
    focus: document.activeElement.closest("#subway-key") ? document.activeElement.textContent : document.activeElement.tagName,
    sameButton: subwayKeyBullets.get("2") === window.__two,
    // The routes whose lines are lit, each once.
    lit: [...new Set(subwayRibbons.filter((r) => r.part === "line" && r.layer.options.opacity === focusOpacity([], r.routes, "line")).map((r) => r.route))].sort(),
  }));

test("R4e. item 101: the subway's key keeps the pressed route and keyboard focus across a swap, and says nothing", async ({ page }) => {
  // Route 2 is one only a train names: no line of its own, on the 1's trunk. While the trains are B's and the
  // table A's nothing joins (item 33), so the key's model was the table's alone: 2 left the key, the rider's
  // choice was cleared and said to be, and keyboard focus fell to the page.
  const { ctx, trains } = await bootPressing2(page);
  const look = () => keyAndLines(page);
  const before = await look();
  expect(before).toMatchObject({ pressed: ["2"], focus: "2", sameButton: true });
  expect(before.key).toContain("2");
  expect(before.lit, "2 lights the 1's line, and no other").toEqual(["1"]);
  await watchRegions(page);

  subwayMoves(ctx, B);
  const gate = heldSubwayRoutes(ctx);
  await page.evaluate(() => void refreshAll());
  await settleHolding(page, { fetches: 1 });
  expect(await page.evaluate(() => [rowsStamps.subway, staticTableStamps("subwayRoutes").subway])).toEqual([B, A]);
  expect(await look(), "the poll that names B, its table not landed").toEqual(before);
  gate.release();
  await settle(page);
  expect(await page.evaluate(() => staticTableStamps("subwayRoutes").subway)).toBe(B);
  expect(await look(), "and landed: the new ribbons lit as the old were").toEqual(before);

  // A schedule that adds a route rebuilds the key: the choice is on the new key's 2, and keyboard focus on the
  // bullet that had it, which need not be the pressed one.
  await page.evaluate(() => subwayKeyBullets.get("A").focus());
  delete ctx.overrides.subwayRoutes;
  ctx.tables.subwayRoutes = () => [...fx.subwayRoutes(), { ...moved(fx.subwayRoutes()[0]), route: "7" }];
  subwayMoves(ctx, A);
  await advance(page, POLL_MS);
  await settle(page);
  const rebuilt = await look();
  expect(rebuilt.key).toContain("7");
  expect(rebuilt).toMatchObject({ pressed: ["2"], focus: "A", sameButton: false, lit: before.lit });
  // And one that takes it away again, with the rider elsewhere: a rebuild fetches nobody back to the key.
  await page.evaluate(() => document.getElementById("stations-toggle").focus());
  delete ctx.tables.subwayRoutes;
  subwayMoves(ctx, B);
  await advance(page, POLL_MS);
  await settle(page);
  expect((await look()).key).not.toContain("7");
  expect(await page.evaluate(() => document.activeElement.id)).toBe("stations-toggle");
  expect((await look()).pressed).toEqual(["2"]);
  expect(await regionTexts(page), "nothing said").toMatchObject({ "page-announce": [], "stations-announce": [] });

  // The control: the last 2 train leaves, which is a change, and is said.
  trains.body = fx.subways;
  await advance(page, POLL_MS);
  await settle(page);
  expect((await look()).pressed).toEqual([]);
  expect((await regionTexts(page))["page-announce"]).toEqual(["Route focus cleared."]);
});

test("R4l. item 101: a routes table that lands ahead of the trains leaves the pressed route its lines, then and after", async ({ page }) => {
  // R4e's other order: a station board is first to name B, so B's table lands while the trains on screen are A's. The
  // new ribbons then know no route that only a train names, and no poll after repainted them: the key said 2 and
  // every line on the map was dim until the rider pressed something.
  const { ctx } = await bootPressing2(page);
  expect((await keyAndLines(page)).lit).toEqual(["1"]);
  ctx.stamps.subway = B;
  await page.evaluate((stamp) => noteLiveStamps({ subway: stamp }), B);
  await settle(page);
  expect(await page.evaluate(() => [rowsStamps.subway, staticTableStamps("subwayRoutes").subway])).toEqual([A, B]);
  expect(await keyAndLines(page), "landed, the trains still A's").toMatchObject({ pressed: ["2"], focus: "2", sameButton: true, lit: ["1"] });
  // A press in that window lights what it always did.
  await press2(page);
  expect((await keyAndLines(page)).lit).toEqual(["1", "A"]);
  await press2(page);
  expect(await keyAndLines(page)).toMatchObject({ pressed: ["2"], lit: ["1"] });
  ctx.rows.subway = B;
  await advance(page, 2 * POLL_MS);
  await settle(page);
  expect(await keyAndLines(page), "and with B's trains").toMatchObject({ pressed: ["2"], focus: "2", sameButton: true, lit: ["1"] });

  // C draws the 2 a line of its own, in the same order: the key's routes are the same ones, and what 2 lights is not.
  ctx.tables.subwayRoutes = () => [...fx.subwayRoutes(), { ...moved(fx.subwayRoutes()[0]), route: "2" }];
  ctx.stamps.subway = C;
  await page.evaluate((stamp) => noteLiveStamps({ subway: stamp }), C);
  await settle(page);
  ctx.rows.subway = C;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await keyAndLines(page)).toMatchObject({ pressed: ["2"], sameButton: true, lit: ["2"] });
});

test("R4m. item 101: a tab whose trains come before a routes table of another schedule draws that table's key all the same", async ({ page }) => {
  // There is nothing drawn to keep yet. The rows' own table cannot be had, so the two go on differing.
  const gate = latch();
  const ctx = await bootInto(page, (c) => {
    // The subway's routes are held at boot on purpose, until its trains are on the page: a key drawn before them
    // would be one to keep.
    c.bootOrder = false;
    c.stamps.subway = B;
    c.overrides.subwayRoutes = async (route, fixtures) => {
      if (new URL(route.request().url()).searchParams.has("g")) return json(route, { detail: "warming" }, 503);
      await gate.held;
      return json(route, fixtures.subwayRoutes(), 200, { "X-Static-Generations": `subway=${B}` });
    };
    void page.waitForFunction(() => typeof trains !== "undefined" && trains.size > 0).then(async () => {
      expect((await keyAndLines(page)).key, "no key before the table").toEqual([]);
      gate.release();
    });
  });
  await advance(page, POLL_MS);
  expect(await page.evaluate(() => [rowsStamps.subway, staticTableStamps("subwayRoutes").subway])).toEqual([A, B]);
  expect((await keyAndLines(page)).key).toEqual(expect.arrayContaining(["1", "A"]));
  expect(ctx.leaks).toEqual([]);
});

test("R4f. item 102: the subway's trains keep to their track when a reloaded routes table lands, not from the next poll", async ({ page }) => {
  const ctx = await bootInto(page, () => {});
  await advance(page, POLL_MS);
  // The latitudes of the track each train is gliding along, or null where it cuts straight from stop to stop.
  const tracks = () => page.evaluate(() => [...trains.values()].map((r) => (r.latest._route ? r.latest._route.points.map(([lat]) => lat) : null)));
  const of = (payload) => new Set(payload.flatMap((r) => r.polylines.flat().map(([lat]) => lat)));
  const before = await tracks();
  expect(before.length).toBeGreaterThan(0);
  expect(before.every(Boolean), "on A's track").toBe(true);

  const gate = heldSubwayRoutes(ctx, () => moved(fx.subwayRoutes()));
  subwayMoves(ctx, B);
  await page.evaluate(() => void refreshAll());
  await settleHolding(page, { fetches: 1 });
  expect((await tracks()).every((track) => track === null), "no B train on A's track").toBe(true);
  const polls = ctx.counts.subways;
  gate.release();
  await settle(page);
  const after = await tracks();
  expect(after.every(Boolean), "on B's track, the clock not moved").toBe(true);
  expect(after.flat().some((lat) => of(moved(fx.subwayRoutes())).has(lat)), "and it is B's").toBe(true);
  expect(ctx.counts.subways, "and no poll made").toBe(polls);
});

test("R4g. item 102: trains whose rows are not of the landed table's stamp stay on the track they had", async ({ page }) => {
  // A 409 moves the subway's tables to B while the trains on screen are A's. Worked out again they would join
  // nothing and leave the track; as drawn, they glide on along A's.
  const ctx = await bootInto(page, () => {});
  await advance(page, POLL_MS);
  const onTrack = () => page.evaluate(() => [...trains.values()].map((r) => !!r.latest._route));
  const before = await onTrack();
  expect(before.every(Boolean) && before.length > 0).toBe(true);
  ctx.stamps.subway = B;
  await page.evaluate((stamp) => noteLiveStamps({ subway: stamp }), B);
  await settle(page);
  expect(await page.evaluate(() => [rowsStamps.subway, staticTableStamps("subwayRoutes").subway])).toEqual([A, B]);
  expect(await onTrack()).toEqual(before);
});

/* ---------------- item 98: Q24's window where something else is failing ----------------

   The three lengths past a minute that Step 4c's record accepts, each pinned as built and owed to the branch
   that re-rules Q24's join. One stop alert a system, each on the station it means while everything agrees; and
   an agency-wide one a system, which the banner carries throughout, since the banner joins nothing to a table. */
const ALERT_STATIONS = { subway: "subway|127", LIRR: "LIRR|12", MNR: "MNR|1", ferry: "ferry|18", njt: "NJT|109" };
const ALERT_ARCHIVES = { subway: "subway", LIRR: "railroad_LIRR", MNR: "railroad_MNR", ferry: "ferry", njt: "njt" };
const AGENCY_ALERTS = Object.keys(ALERT_STATIONS).map((system) => ({ ...NJT_AGENCY_ALERT, id: `${system}-agency`, system, header: `${system} runs a holiday schedule today` }));
const oneAlertASystem = () => [
  ...AGENCY_ALERTS,
  ...Object.entries(ALERT_STATIONS).map(([system, key]) => ({
    id: `${system}-stop`, system, header: `${system} platforms closed`, description: null, effect: "NO_SERVICE",
    cause: "MAINTENANCE", routes: [], stops: [key.split("|")[1]], starts_at: fx.FROZEN_S - 600, ends_at: null,
  })),
];
// The systems whose alert is on its station's popup, each station opened in turn.
async function alertedSystems(page) {
  const on = [];
  for (const [system, key] of Object.entries(ALERT_STATIONS)) {
    await registryOpen(page, key);
    await settle(page);
    if ((await popupText(page)).includes(`${system} platforms closed`)) on.push(system);
  }
  return on;
}
// The same, asked of the one function the popups and the panel both draw a station's alerts by: every minute of an
// outage is read this way, and the popups themselves at its first and last.
const alertBlocks = (page) =>
  page.evaluate((stations) => Object.entries(stations)
    .filter(([system, key]) => stationAlertsBlock(system, stationRegistry.find((e) => e.key === key), null).includes(`${system} platforms closed`))
    .map(([system]) => system), ALERT_STATIONS);
async function bootAlerted(page) {
  const ctx = await boot(page, { alerts: oneAlertASystem });
  for (const archive of Object.values(ALERT_ARCHIVES)) ctx.alertStamps[archive] = A;
  await advance(page, 61_000); // an alerts poll that names them
  expect(await alertedSystems(page)).toEqual(Object.keys(ALERT_STATIONS));
  return ctx;
}
// A minute of an outage is one jump of the clock, here and in the tests below that last as long: each timer fires
// once at its end, a poll and an alerts poll, where every tick of ten minutes with a popup open costs a busy machine
// most of a test's thirty seconds.
async function expectAlertsOffFor(page, minutes, off) {
  const on = Object.keys(ALERT_STATIONS).filter((system) => !off.includes(system));
  for (let minute = 1; minute <= minutes; minute++) {
    await jump(page, 60_000);
    expect(await alertBlocks(page), `minute ${minute}`).toEqual(on);
    if (minute === 1 || minute === minutes) expect(await alertedSystems(page), `the popups, minute ${minute}`).toEqual(on);
    const banner = await bannerText(page);
    for (const { header } of AGENCY_ALERTS) expect(banner, "the banner is not a join").toContain(header);
  }
}

test("R3y. AS BUILT (a known gap): a server restarted while a system's publisher is down leaves that system's alerts off an open tab's stations until its schedule loads", async ({ page }) => {
  // The new process holds no Metro-North schedule, so /api/alerts serves Metro-North's alerts and names no
  // schedule for them, while the tab's stations are of the one it was given before. A stamped table joins no feed
  // that names none (item 38): the feed's ids cannot be told to be that table's.
  const ctx = await bootAlerted(page);
  const lirr = (rows) => rows.filter((row) => row.system === "LIRR");
  for (const named of [ctx.stamps, ctx.rows, ctx.alertStamps]) delete named.railroad_MNR;
  ctx.tables.railroadStops = () => lirr(fx.railroadStops());
  ctx.tables.railroadRoutes = () => lirr(fx.railroadRoutes());
  await expectAlertsOffFor(page, 10, ["MNR"]);
  expect((await drawn(page, "MNR")).stamps[0], "the tab keeps the stations it was given").toContain(A);
  // The publisher answers: the schedule loads, and the next alerts fetch and the page's next alerts poll name it.
  for (const named of [ctx.stamps, ctx.rows, ctx.alertStamps]) named.railroad_MNR = A;
  delete ctx.tables.railroadStops;
  delete ctx.tables.railroadRoutes;
  await advance(page, 60_000);
  expect(await alertedSystems(page)).toEqual(Object.keys(ALERT_STATIONS));
});

test("R3z. AS BUILT (a known gap): while a system's train or boat feed fails after a swap of its archive, its alerts stay off its stations", async ({ page }) => {
  // R2l for the four systems this step stamps. The envelopes go on serving, and naming, the rows decoded under A,
  // so the page keeps A's tables; the alerts were fetched under B, and /api/alerts says so.
  const FOUR = ["subway", "LIRR", "MNR", "ferry"];
  const ctx = await bootAlerted(page);
  for (const system of FOUR) {
    ctx.stamps[ALERT_ARCHIVES[system]] = B;
    ctx.alertStamps[ALERT_ARCHIVES[system]] = B;
  }
  await expectAlertsOffFor(page, 10, FOUR);
  for (const system of FOUR) expect((await drawn(page, system)).stamps[0], "the tables follow the rows").toContain(A);
  // The feeds are back: the tables follow the rows to B at the next poll, and the alerts, B's already, return with them.
  for (const system of FOUR) ctx.rows[ALERT_ARCHIVES[system]] = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await alertedSystems(page)).toEqual(Object.keys(ALERT_STATIONS));
});

test("R4a. AS BUILT (a known gap): after a rollback to a server that names NJ Transit's schedule alone, the other systems' alerts are off a tab's stations until it is reloaded", async ({ page }) => {
  // main at 6224bd2 names no schedule but NJ Transit's, on any answer. The tab's tables keep the stamps Step 4c's
  // server gave them (an envelope that names nothing starts no reload), and join no feed that names none, for ever.
  const FOUR = ["subway", "LIRR", "MNR", "ferry"];
  const ctx = await bootAlerted(page);
  for (const named of [ctx.stamps, ctx.rows, ctx.alertStamps]) {
    for (const archive of Object.keys(named)) if (archive !== "njt") delete named[archive];
  }
  await expectAlertsOffFor(page, 10, FOUR);
  await page.reload();
  await expect.poll(async () => page.evaluate(() => [...staticTables.values()].filter((t) => t.loaded).length), { timeout: 15_000 }).toBe(11);
  await settle(page);
  await advance(page, 61_000);
  expect(await alertedSystems(page), "reloading the tab ends it").toEqual(Object.keys(ALERT_STATIONS));
});

/* ---------------- item 103: three more cases in which this page does worse than main's, as found ----------------

   Each needs something besides a swap to go wrong, or lasts one poll. Recorded by Claude's ruling on the
   third stop, and owed to a later page branch. */

test("R4h. AS BUILT (a known gap): one railroad's lines are gone while its rows are of a damaged build that draws none and a good schedule has replaced it", async ({ page }) => {
  // The LIRR's rows are A's, a build that draws no line; its newest is B, which draws them; its feed is down, so
  // the rows trail. The page follows its rows to A's tables, which carry Metro-North's lines and none of the
  // LIRR's: not an empty answer, so nothing asks past it (item 96). main's page follows no railroad rows, and keeps
  // the newest schedule's lines.
  const ctx = await bootInto(page, (c) => {
    c.stamps.railroad_LIRR = B;
    for (const key of ["railroadStops", "railroadRoutes"]) {
      c.overrides[key] = (route) => {
        const rows = c.rows.railroad_LIRR === A && new URL(route.request().url()).searchParams.get("g") === `${A}-${A}`;
        const body = rows && key === "railroadRoutes" ? fx[key]().filter((r) => r.system !== "LIRR") : fx[key]();
        return json(route, body, 200, { "X-Static-Generations": `railroad_LIRR=${rows ? A : B}, railroad_MNR=${A}` });
      };
    }
  });
  for (let minute = 1; minute <= 10; minute++) {
    await jump(page, 60_000);
    expect((await drawn(page, "LIRR")).lines, `minute ${minute}`).toEqual([]);
    expect((await drawn(page, "MNR")).lines.length).toBeGreaterThan(0);
  }
  // The feed is back: the rows are B's, and the lines come with their tables.
  ctx.rows.railroad_LIRR = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect((await drawn(page, "LIRR")).lines.length).toBeGreaterThan(0);
});

// Every mark's accessible name up to its first comma, for one mark of each system whose sweep words its route.
const routeNames = (page) =>
  page.evaluate(() => {
    const firsts = { LIRR: [railroads, "LIRR|lirr-placed-1"], MNR: [railroads, "MNR|mnr-gps-1"], PATH: [pathTrainRecords, "p-1"], ferry: [ferryBoatRecords, "H1"] };
    return Object.fromEntries(Object.entries(firsts).map(([s, [records, key]]) => [s, records.get(key)?.marker.getElement().getAttribute("aria-label").split(",")[0] ?? null]));
  });
const NAMED_ROUTES = { LIRR: "LIRR Babylon Branch", MNR: "Metro-North Hudson", PATH: "Newark - World Trade Center", ferry: "East River" };
const UNNAMED_ROUTES = { LIRR: "LIRR route 1", MNR: "Metro-North route 1", PATH: "PATH route 862", ferry: "Unassigned route" };

test("R4i. AS BUILT (a known gap): while the tables are ahead of the rows on screen, the age check takes the route's name from a mark's accessible name", async ({ page }) => {
  // A 409 moves the tables to B; the marks stay as drawn (item 99's third guard, R3w). The sweep that words each
  // mark's age (applyStaleTreatment: a prediction crossing 90 s, or a poll round's end) words its name whole, from
  // tables its row does not join. What the map shows of it, its colour and its code, does not move.
  const ctx = await boot(page);
  expect(await routeNames(page)).toEqual(NAMED_ROUTES);
  const archives = ["railroad_LIRR", "railroad_MNR", "path", "ferry"];
  for (const archive of archives) ctx.stamps[archive] = B;
  await page.evaluate((stamps) => noteLiveStamps(stamps), Object.fromEntries(archives.map((archive) => [archive, B])));
  await settle(page);
  expect(await routeNames(page), "as drawn").toEqual(NAMED_ROUTES);
  const tags = () => page.evaluate(() => [railroads.get("LIRR|lirr-placed-1"), pathTrainRecords.get("p-1"), ferryBoatRecords.get("H1")].map((r) => r.marker.getElement().innerHTML));
  const shown = await tags();
  await page.evaluate(() => applyStaleTreatment());
  expect(await routeNames(page)).toEqual(UNNAMED_ROUTES);
  expect(await tags(), "and nothing a sighted rider sees").toEqual(shown);
  // The next poll brings B's rows, and the names with them.
  for (const archive of archives) ctx.rows[archive] = B;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await routeNames(page)).toEqual(NAMED_ROUTES);
});

test("R4j. AS BUILT (a known gap): and where the polls come back empty, until the empty run ends and the marks leave the map", async ({ page }) => {
  // The railroads' answer names B and carries no train, so the last ones stay on screen, A's, for the grace an empty
  // run is given, 90 s. The first round's end words them before B's tables land; every later round's, after.
  const ctx = await boot(page);
  let elapsed = 0;
  const poll = async () => {
    elapsed += POLL_MS / 1_000;
    await advance(page, POLL_MS);
    await settle(page);
    return (await routeNames(page)).LIRR;
  };
  ctx.stamps.railroad_LIRR = B;
  ctx.overrides.railroads = (route, fixtures) =>
    json(route, { ...fixtures.railroads(), data: [], fetched_at: fx.FROZEN_S + elapsed, served_at: fx.FROZEN_S + elapsed, static_generations: { railroad_LIRR: B, railroad_MNR: A } });
  const heard = [];
  for (let n = 0; n < 8; n++) heard.push(await poll());
  expect(heard).toEqual([NAMED_ROUTES.LIRR, ...Array(5).fill(UNNAMED_ROUTES.LIRR), null, null]);
});

test("R4k. AS BUILT (a known gap): a tab asleep across a restart that left one railroad unloaded cannot ask for the other's rows' tables, and its boards stay on their loading line", async ({ page }) => {
  // The tab holds both railroads under A. The server restarts while Metro-North's publisher is down and holds the
  // LIRR alone, decodes its rows under B, and swaps it to C as its feed fails. The tab wakes: its g is the LIRR's
  // live stamp and the stamp Metro-North's table still has, which names nothing this server holds, so it is given
  // C's tables, and every board asked under C is refused. main asks its railroad boards with no g.
  const only = (rows) => rows.filter((row) => row.system === "LIRR");
  const ctx = await boot(page);
  delete ctx.stamps.railroad_MNR;
  delete ctx.rows.railroad_MNR;
  ctx.stamps.railroad_LIRR = C;
  ctx.rows.railroad_LIRR = B;
  for (const key of ["railroadStops", "railroadRoutes"]) {
    ctx.overrides[key] = (route) => {
      const rows = ctx.rows.railroad_LIRR === B && new URL(route.request().url()).searchParams.get("g") === B;
      return json(route, only(fx[key]()), 200, { "X-Static-Generations": `railroad_LIRR=${rows ? B : C}` });
    };
  }
  const asked = ctx.urls.railroadStops.length;
  await advance(page, POLL_MS);
  await settle(page);
  expect(ctx.urls.railroadStops.slice(asked).map((url) => new URL(url).search)).toEqual([`?g=${B}-${A}`]);
  await registryOpen(page, "LIRR|12");
  await settle(page);
  for (let minute = 1; minute <= 10; minute++) {
    await jump(page, 60_000);
    expect(await popupText(page), `minute ${minute}`).toMatch(LOADING);
  }
  // The feed is back: the rows are C's, as the tables are.
  ctx.rows.railroad_LIRR = C;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await popupText(page)).not.toMatch(LOADING);
});

test("R4n. AS BUILT (a known gap, item 104): while the subway's routes endpoint fails after a swap, its key goes on as drawn: a pressed route stays pressed when its last train leaves, and a new one has no bullet", async ({ page }) => {
  // The trains are B's and the table stays A's, so the key cannot say what the map now draws. main's key follows
  // its trains at every poll, a swap or none.
  const { ctx, trains } = await bootPressing2(page);
  ctx.overrides.subwayRoutes = (route) => json(route, { detail: "warming" }, 503);
  subwayMoves(ctx, B);
  await advance(page, POLL_MS);
  await settle(page);
  expect((await keyAndLines(page)).lit, "what 2 lights is unmoved").toEqual(["1"]);
  // The last 2 train leaves, and a first 5 arrives.
  trains.body = () => ({ ...fx.subways(), data: fx.subways().data.map((train, n) => (n === 0 ? { ...train, trip_id: "sub-5", route_id: "5" } : train)) });
  for (let minute = 1; minute <= 5; minute++) {
    await jump(page, 60_000);
    const now = await keyAndLines(page);
    expect(now.pressed, `minute ${minute}`).toEqual(["2"]);
    expect(now.key).not.toContain("5");
  }
  // The endpoint answers: the key is the trains' and the table's again.
  delete ctx.overrides.subwayRoutes;
  await advance(page, 31_000);
  await settle(page);
  const after = await keyAndLines(page);
  expect(after.pressed).toEqual([]);
  expect(after.key).toContain("5");
  expect(after.key).not.toContain("2");
});

test("R4o. AS BUILT (a known gap, item 104): a page behind on one railroad, the other's stamp in its table swapped away with no train of its own to say so, cannot ask for the rows' tables", async ({ page }) => {
  // No poll has decoded a Metro-North train since its schedule loaded, so the railroads' answer names the LIRR
  // alone. Metro-North's archive has been swapped to B since this tab's last poll, and the LIRR's to B, decoded, and
  // then to C as its feed fails. The rows' tables are the LIRR's B and Metro-North's live B; the page asks by the
  // LIRR's B and the A its table has for Metro-North, and is given the newest. main asks its boards with no g.
  const ctx = await bootInto(page, (c) => {
    delete c.rows.railroad_MNR;
  });
  Object.assign(ctx.stamps, { railroad_LIRR: C, railroad_MNR: B });
  ctx.rows.railroad_LIRR = B;
  for (const key of ["railroadStops", "railroadRoutes"]) {
    ctx.overrides[key] = (route) => {
      const rows = ctx.rows.railroad_LIRR === B && new URL(route.request().url()).searchParams.get("g") === `${B}-${B}`;
      return json(route, fx[key](), 200, { "X-Static-Generations": `railroad_LIRR=${rows ? B : C}, railroad_MNR=${B}` });
    };
  }
  const asked = ctx.urls.railroadStops.length;
  await advance(page, POLL_MS);
  await settle(page);
  expect(ctx.urls.railroadStops.slice(asked).map((url) => new URL(url).search)).toEqual([`?g=${B}-${A}`]);
  await registryOpen(page, "LIRR|12");
  await settle(page);
  for (let minute = 1; minute <= 5; minute++) {
    await jump(page, 60_000);
    expect(await popupText(page), `minute ${minute}`).toMatch(LOADING);
  }
  ctx.rows.railroad_LIRR = C;
  await advance(page, POLL_MS);
  await settle(page);
  expect(await popupText(page)).not.toMatch(LOADING);
});

/* ---------------- items 106 and 107: what the panel's two announcers say of a swap ---------------- */

const ALERTED = [
  { name: "subway", system: "subway", archive: "subway", key: "subway|127", stops: "subwayStops", routes: "subwayRoutes", board: "subwayArrivals", viaBoard: "7", standingRoute: "1",
    body: () => fx.subwayArrivals(), withRoute: (body, id) => ({ ...body, directions: { ...body.directions, Southbound: [{ ...body.directions.Southbound[0], route_id: id }] } }) },
  { name: "NJT", system: "njt", archive: "njt", key: "NJT|109", stops: "njtStops", routes: "njtRoutes", board: "njtArrivals", viaBoard: "17", standingRoute: "9",
    body: () => fx.njtArrivals(), withRoute: (body, id) => ({ ...body, arrivals: [...body.arrivals, { ...body.arrivals[0], route_id: id, train_num: "1717" }] }) },
];
const STOP_ONLY = [
  { name: "LIRR", system: "LIRR", archive: "railroad_LIRR", key: "LIRR|12", routes: "railroadRoutes", board: "railroadArrivals", body: () => fx.railroadArrivalsLirr() },
  { name: "Metro-North", system: "MNR", archive: "railroad_MNR", key: "MNR|1", routes: "railroadRoutes", board: "railroadArrivals", body: () => fx.railroadArrivals() },
  { name: "ferry", system: "ferry", archive: "ferry", key: "ferry|18", routes: "ferryRoutes", board: "ferryArrivals", body: () => fx.ferryArrivals() },
];
const stopAlert = (sys, id) => alertOf({ id, system: sys.system, header: `${id} at this station`, stops: [sys.key.split("|")[1]] });
const D = "d4d4d4d4d4d4d4d4";
const alertWords = async (page) => (await regionTexts(page))["stations-announce"].flatMap((text) => text.match(/[^.]*service alerts? [^.]*\./gi) ?? []).map((s) => s.trim());

/* One station in the panel, and a swap of its system whose three answers land in the order a test asks for: the
   stations and routes tables together (`table`), AlertFeed's (`feed`) and the open station's board (`board`), which is
   asked for as its table lands and is held until its turn. `refused` ends that one ask with a 409, and `failed` with a
   503, so that the board on the panel is the replaced schedule's until `board` asks again, as the next poll would. */
async function openForSwaps(page, sys, standing) {
  const world = { alerts: standing, board: sys.body, gate: null };
  const ctx = await boot(page, { alerts: () => world.alerts });
  for (const archive of Object.values(ALERT_ARCHIVES)) ctx.alertStamps[archive] = A;
  ctx.overrides[sys.board] = async (route) => {
    const gate = world.gate;
    if (gate) await gate.held;
    if (gate && gate.status === "abort") return route.abort();
    if (gate && gate.status) return json(route, { detail: "not this one" }, gate.status, { "X-Static-Generations": `${sys.archive}=${ctx.rows[sys.archive]}` });
    return json(route, { ...world.board(), static_generations: { [sys.archive]: ctx.rows[sys.archive] } });
  };
  await page.evaluate((key) => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation(key);
  }, sys.key);
  await advance(page, 61_000); // an alerts poll that names A, and a render that takes it in
  await watchRegions(page);
  world.ctx = ctx;
  world.stamp = (stamp) => [ctx.stamps, ctx.rows, ctx.alertStamps].forEach((named) => (named[sys.archive] = stamp));
  const render = () => page.evaluate(() => renderStationDetail({ tick: true }));
  const turnedAway = async (status) => {
    world.gate.status = status;
    world.gate.release();
    world.gate = null;
    await settle(page);
    expect(await page.evaluate((archive) => panelBody.static_generations[archive], sys.archive), "the board is behind").not.toBe(ctx.rows[sys.archive]);
  };
  world.swap = async (stamp, order, { alerts = world.alerts, between = async () => {} } = {}) => {
    const moves = {
      table: async () => {
        ctx.stamps[sys.archive] = stamp;
        ctx.rows[sys.archive] = stamp;
        world.gate = latch();
        await page.evaluate((named) => noteLiveStamps(named), { [sys.archive]: stamp });
        await expect.poll(() => page.evaluate(([name, archive]) => staticTableStamps(name)[archive], [sys.routes, sys.archive])).toBe(stamp);
        await settleHolding(page, { fetches: 2 }); // the board, held: the panel's, and the popup's the selection opened
      },
      feed: async () => {
        world.alerts = alerts;
        ctx.alertStamps[sys.archive] = stamp;
        await page.evaluate(() => void loadAlerts());
        await settleHolding(page, { fetches: world.gate ? 2 : 0 });
      },
      board: async () => {
        if (world.gate) world.gate.release();
        else await page.evaluate(() => refreshPanelArrivals());
        world.gate = null;
        await settle(page);
      },
      refused: () => turnedAway(409),
      failed: () => turnedAway(503),
    };
    for (const step of order) {
      await moves[step]();
      await render();
      await between(step);
    }
  };
  return { ctx, world };
}

const LANDINGS = [["table", "board", "feed"], ["table", "feed", "board"], ["feed", "table", "board"]];
// And with the board that the table's landing asks for not given, so that the alerts are compared while it is behind.
const BEHIND = [["table", "feed", "refused", "board"], ["feed", "table", "failed", "board"]];
for (const sys of ALERTED) {
  for (const order of [...LANDINGS, ...BEHIND]) {
    test(`R5a. ${sys.name}, ${order.join(" then ")}: item 106: across a swap an alert new to the feed is spoken once, a standing one never, and one that has left is cleared once`, async ({ page }) => {
      // `standing` is on the station for its stop, and `through` through a route only its board's rows carry, so it
      // leaves the station while the board is behind and comes back with it, unchanged.
      const standing = stopAlert(sys, "standing");
      const through = alertOf({ id: "through", system: sys.system, header: "through the board", routes: [sys.viaBoard] });
      const arrives = stopAlert(sys, "arrives");
      const { ctx, world } = await openForSwaps(page, sys, [standing]);
      world.board = () => sys.withRoute(sys.body(), sys.viaBoard);
      world.alerts = [standing, through];
      await advance(page, 61_000);
      expect((await panel(page)).detail).toContain("through the board");
      expect(await alertWords(page), "and it was said when it came").toEqual(["New service alert for this station."]);
      const since = async () => (await alertWords(page)).slice(1);

      await world.swap(B, order, { alerts: [standing, through, arrives] });
      expect((await panel(page)).detail).toContain("arrives at this station");
      expect(await since(), "the one that came with the swap").toEqual(["New service alert for this station."]);
      await advance(page, 61_000);
      expect((await since()).length, "and once").toBe(1);

      await world.swap(C, order);
      await advance(page, 61_000);
      expect((await panel(page)).detail).toContain("through the board");
      expect((await since()).slice(1), "a swap that changes no alert").toEqual([]);

      await world.swap(D, order, { alerts: [standing, through] });
      await advance(page, 61_000);
      expect((await panel(page)).detail).not.toContain("arrives at this station");
      expect((await since()).slice(1), "the one that left, the others standing").toEqual(["A service alert for this station has cleared."]);
      expect(ctx.leaks).toEqual([]);
    });
  }
}

for (const sys of STOP_ONLY) {
  test(`R5b. ${sys.name}: item 106: an alert AlertFeed brings before the swap's stations land is spoken once they have`, async ({ page }) => {
    const { world } = await openForSwaps(page, sys, []);
    await world.swap(B, ["feed", "table", "board"], { alerts: [stopAlert(sys, "arrives")] });
    expect((await panel(page)).detail).toContain("arrives at this station");
    await advance(page, 61_000);
    expect(await alertWords(page)).toEqual(["New service alert for this station."]);
  });
}

for (const sys of ALERTED) {
  test(`R5c. ${sys.name}: item 106: with no stamp moving, a board row that brings a standing alert to the station is news, and so is its leaving`, async ({ page }) => {
    const through = alertOf({ id: "through", system: sys.system, header: "through the board", routes: [sys.viaBoard] });
    const { world } = await openForSwaps(page, sys, [through]);
    expect((await panel(page)).detail).not.toContain("through the board");
    world.board = () => sys.withRoute(sys.body(), sys.viaBoard);
    await advance(page, POLL_MS);
    expect((await panel(page)).detail).toContain("through the board");
    expect(await alertWords(page)).toEqual(["New service alert for this station."]);
    world.board = sys.body;
    await advance(page, POLL_MS);
    expect(await alertWords(page)).toEqual(["New service alert for this station.", "Service alerts for this station have cleared."]);
  });

  for (const first of ["AlertFeed", "the stations table"]) {
    test(`R5d. ${sys.name}, ${first} first: item 106: an alert that comes with a swap while the panel is closed is spoken when it is opened`, async ({ page }) => {
      const { ctx, world } = await openForSwaps(page, sys, []);
      await page.evaluate(() => closeStationsPanel());
      // A closed panel asks for no board, so its table and AlertFeed are all that land. With AlertFeed first the
      // landing table renders the closed panel with the alert on it (stationsReplaced), and that render uses up nothing.
      world.alerts = [stopAlert(sys, "arrives")];
      world.stamp(B);
      if (first === "AlertFeed") {
        await page.evaluate(() => void loadAlerts());
        await settle(page);
        expect(await page.evaluate((name) => alertStamps[name], sys.archive), "AlertFeed is ahead").toBe(B);
        expect(await page.evaluate(([name, archive]) => staticTableStamps(name)[archive], [sys.stops, sys.archive])).toBe(A);
        await advance(page, POLL_MS);
        expect((await panel(page)).detail, "drawn while closed").toContain("arrives at this station");
      } else {
        await advance(page, 61_000);
      }
      expect(await page.evaluate(([name, archive]) => staticTableStamps(name)[archive], [sys.stops, sys.archive])).toBe(B);
      expect(await alertWords(page), "a region nobody can hear is not written").toEqual([]);
      expect(await page.evaluate(() => panelTimer), "and no board was asked for, whose landing would start the panel's seconds").toBe(null);
      await page.evaluate(() => openStationsPanel({ focusSearch: false }));
      await settle(page);
      expect(await alertWords(page)).toEqual(["New service alert for this station."]);
      await advance(page, 61_000);
      expect((await alertWords(page)).length, "once").toBe(1);
      expect(ctx.leaks).toEqual([]);
    });
  }

  for (const order of [...LANDINGS, ...BEHIND]) {
    test(`R5g. ${sys.name}, ${order.join(" then ")}: item 106: a standing alert the new table brings or takes says nothing, and a clearance beside it is true of the panel`, async ({ page }) => {
      // An alert on a route the station is not on, standing throughout. The new schedule puts the station on the route.
      const NEW = "New service alert for this station.";
      const elsewhere = alertOf({ id: "elsewhere", system: sys.system, header: "standing elsewhere", routes: [sys.viaBoard] });
      const { ctx, world } = await openForSwaps(page, sys, [elsewhere]);
      const onTheRoute = (on) => {
        ctx.tables[sys.stops] = () => fx[sys.stops]().map((s) => (on && s.id === sys.key.split("|")[1] ? { ...s, routes: [...s.routes, sys.viaBoard] } : s));
      };
      const shown = async () => (await panel(page)).detail.includes("standing elsewhere");
      let heard = 0;
      const since = async () => {
        const words = await alertWords(page);
        return words.slice(heard, (heard = words.length));
      };
      expect(await shown()).toBe(false);
      onTheRoute(true);
      await world.swap(B, order);
      expect(await shown(), "the new table brought it").toBe(true);
      expect(await since()).toEqual([]);
      onTheRoute(false);
      await world.swap(C, order);
      expect(await shown(), "and the next took it").toBe(false);
      expect(await since()).toEqual([]);

      // Point 7. One alert leaves AlertFeed with a swap that brings the standing one: that is not all of them.
      world.alerts = [elsewhere, stopAlert(sys, "leaves")];
      await advance(page, 61_000);
      expect(await since()).toEqual([NEW]);
      onTheRoute(true);
      await world.swap(D, order, { alerts: [elsewhere] });
      expect(await shown()).toBe(true);
      expect(await since()).toEqual(["A service alert for this station has cleared."]);
      // And with a swap that takes the standing one too, nothing is left on the panel.
      world.alerts = [elsewhere, stopAlert(sys, "leaves as well")];
      await advance(page, 61_000);
      expect(await since()).toEqual([NEW]);
      onTheRoute(false);
      await world.swap("e5e5e5e5e5e5e5e5", order, { alerts: [elsewhere] });
      expect(await shown()).toBe(false);
      expect(await since()).toEqual(["Service alerts for this station have cleared."]);
      await advance(page, 61_000);
      expect(await since()).toEqual([]);
      expect(ctx.leaks).toEqual([]);
    });
  }
}

for (const sys of ALERTED) {
  for (const outcome of ["lands", "lands with news of its own", "fails", "is refused", "breaks off"]) {
    test(`R5h. ${sys.name}, the board ${outcome}: item 106: what a swap brought or took is said once the board it asked for has settled, and is not written over`, async ({ page }) => {
      const arrives = stopAlert(sys, "arrives");
      const { ctx, world } = await openForSwaps(page, sys, []);
      const region = () => page.locator("#stations-announce").textContent();
      const written = async () => (await regionTexts(page))["stations-announce"].filter(Boolean);
      // A fetch that breaks off rejects, as one does that has run into its deadline (FETCH_DEADLINE_MS).
      const status = { fails: 503, "is refused": 409, "breaks off": "abort" }[outcome];
      const news = outcome === "lands with news of its own";
      const name = await page.evaluate((key) => stationRegistry.find((entry) => entry.key === key).name, sys.key);
      let extra = false;
      // One swap, AlertFeed's answer first and the table after it, the board held for three of the panel's repaints.
      const swap = async (stamp, alerts, sentence) => {
        const before = (await written()).length;
        const since = async () => (await written()).slice(before);
        world.alerts = alerts;
        ctx.alertStamps[sys.archive] = stamp;
        await page.evaluate(() => void loadAlerts());
        await settle(page);
        expect(await since(), "the stamps differ").toEqual([]);
        world.gate = latch();
        world.gate.status = status;
        if (news) {
          extra = !extra;
          const [row, body] = [extra ? sys.viaBoard : sys.standingRoute, sys.body];
          world.board = () => sys.withRoute(body(), row);
        }
        ctx.stamps[sys.archive] = stamp;
        ctx.rows[sys.archive] = stamp;
        await page.evaluate((named) => noteLiveStamps(named), { [sys.archive]: stamp });
        await expect.poll(() => page.evaluate(([name, archive]) => staticTableStamps(name)[archive], [sys.stops, sys.archive])).toBe(stamp);
        await settleHolding(page, { fetches: 2 });
        for (let second = 0; second < 3; second++) await page.evaluate(() => renderStationDetail({ tick: true })); // the panel's own
        expect((await panel(page)).detail.includes("arrives at this station"), "drawn at once").toBe(alerts.length > 0);
        expect(await since(), "and not yet said").toEqual([]);
        world.gate.release();
        world.gate = null;
        await settle(page);
        // A refusal draws nothing, so the panel's own second says it.
        if (outcome === "is refused") await advance(page, 1_000);
        const texts = await since();
        expect(texts.length, "one write").toBe(1);
        if (news) expect(texts[0].startsWith(`${sentence} ${name}`), `the alert first and the board after it: ${texts[0].slice(0, 90)}`).toBe(true);
        else expect(texts[0]).toBe(sentence);
        expect(await region(), "and it is what the region holds").toBe(texts[0]);
        await advance(page, 1_000);
        expect((await since()).length, "once").toBe(1);
      };
      await swap(B, [arrives], "New service alert for this station.");
      await advance(page, 2 * POLL_MS); // the board is owed again after an alert, on its own cadence, as ever
      await swap(C, [], "Service alerts for this station have cleared.");
      expect(ctx.leaks).toEqual([]);
    });
  }

  test(`R5l. ${sys.name}: item 106: an alert the station's table and its board both brought is not counted cleared while the board is behind`, async ({ page }) => {
    const both = alertOf({ id: "both", system: sys.system, header: "on both halves", routes: [sys.viaBoard] });
    const { ctx, world } = await openForSwaps(page, sys, []);
    const onTheRoute = (on) => {
      ctx.tables[sys.stops] = () => fx[sys.stops]().map((s) => (on && s.id === sys.key.split("|")[1] ? { ...s, routes: [...s.routes, sys.viaBoard] } : s));
    };
    world.board = () => sys.withRoute(sys.body(), sys.viaBoard);
    onTheRoute(true);
    await world.swap(B, LANDINGS[0], { alerts: [both, stopAlert(sys, "leaves")] });
    expect(await alertWords(page)).toEqual(["2 new service alerts for this station."]);
    // The next schedule's table leaves the route out and its board does not. The board is refused once, and the other
    // alert is gone.
    onTheRoute(false);
    await world.swap(C, ["feed", "table", "refused"], { alerts: [both] });
    expect((await panel(page)).detail).not.toContain("on both halves");
    expect((await alertWords(page)).slice(1), "not all of them").toEqual(["A service alert for this station has cleared."]);
    await page.evaluate(() => refreshPanelArrivals());
    await settle(page);
    expect((await panel(page)).detail, "back with the board").toContain("on both halves");
    await advance(page, 1_000);
    expect((await alertWords(page)).length, "unsaid, since it had not cleared").toBe(2);
  });

  test(`R5m. ${sys.name}: item 106: what waits for a swap's board waits for that one, and nothing else is held to it`, async ({ page }) => {
    const NEW = "New service alert for this station.";
    const { ctx, world } = await openForSwaps(page, sys, []);
    const tick = () => page.evaluate(() => renderStationDetail({ tick: true }));
    let said = 0;
    const since = async () => {
      const words = await alertWords(page);
      return words.slice(said, (said = words.length));
    };
    const land = async (stamp, alerts, out) => {
      world.alerts = alerts;
      world.stamp(stamp);
      await page.evaluate(() => void loadAlerts());
      await settleHolding(page, { fetches: out });
      const gate = (world.gate = latch());
      await page.evaluate((named) => noteLiveStamps(named), { [sys.archive]: stamp });
      await expect.poll(() => page.evaluate(([name, archive]) => staticTableStamps(name)[archive], [sys.stops, sys.archive])).toBe(stamp);
      await settleHolding(page, { fetches: out + 2 });
      return gate;
    };
    // The same poll's refresh finds the swap's ask out, and makes none of its own to take its place: the page has the two
    // held fetches out, the panel's and the popup's, and a third would keep this wait from ending. (Not the route handler's
    // count, which would itself have to be waited for: item 109.)
    const first = await land(B, [stopAlert(sys, "one")], 0);
    await page.evaluate(() => refreshPanelArrivals());
    await settleHolding(page, { fetches: 2 });
    await tick();
    expect(await since()).toEqual([]);

    // A second swap lands with the first one's board still out. The first board's end is not the second's.
    const second = await land(C, [stopAlert(sys, "one"), stopAlert(sys, "two")], 2);
    first.release();
    await settleHolding(page, { fetches: 2 });
    await tick();
    expect(await since(), "the second swap's board is out").toEqual([]);
    second.release();
    world.gate = null;
    await settle(page);
    expect(await since(), "both, in the write its board makes").toEqual(["2 new service alerts for this station."]);

    // Closed and opened again with the board out, the panel compares at once.
    const third = await land(D, [stopAlert(sys, "one"), stopAlert(sys, "two"), stopAlert(sys, "three")], 0);
    await page.evaluate(() => {
      closeStationsPanel();
      openStationsPanel({ focusSearch: false });
    });
    expect(await since()).toEqual([NEW]);
    third.release();
    world.gate = null;
    await settle(page);

    // And another station picked with the board out is not held to it: an alert on it is said as it comes.
    await advance(page, 1_000);
    await since();
    const fourth = await land("e5e5e5e5e5e5e5e5", world.alerts, 0);
    const other = await page.evaluate(([key, system]) => stationRegistry.find((entry) => entry.key !== key && stationAlertSystem(entry) === system).key, [sys.key, sys.system]);
    await page.evaluate((key) => selectStation(key), other);
    world.alerts = [...world.alerts, alertOf({ id: "elsewhere", system: sys.system, header: "at the other", stops: [other.split("|")[1]] })];
    await page.evaluate(() => void loadAlerts());
    await expect.poll(async () => (await tick(), (await panel(page)).detail)).toContain("at the other");
    expect(await since()).toEqual([NEW]);
    fourth.release();
    world.gate = null;
    await settle(page);
    expect(ctx.leaks).toEqual([]);
  });

  test(`R5i. ${sys.name}: AS BUILT (item 114, a known gap, main's too): a sentence said on a tick is written over by a board refresh that lands just after it`, async ({ page }) => {
    // No swap. An alerts poll brings an alert while a board refresh is out; a second of the panel's says it, and the
    // refresh lands. The board is owed again after an alert, so its whole text takes the sentence's place.
    const { world } = await openForSwaps(page, sys, []);
    world.gate = latch();
    await page.evaluate(() => refreshPanelArrivals());
    await settleHolding(page, { fetches: 1 });
    world.alerts = [stopAlert(sys, "arrives")];
    await page.evaluate(() => void loadAlerts());
    await settleHolding(page, { fetches: 1 });
    await page.evaluate(() => renderStationDetail({ tick: true })); // a second of the panel's, the refresh out
    const region = () => page.locator("#stations-announce").textContent();
    expect(await region()).toBe("New service alert for this station.");
    world.gate.release();
    world.gate = null;
    await settle(page);
    expect(await region(), "the board, and not the alert").not.toContain("service alert");
    expect((await alertWords(page)).length, "which was said once").toBe(1);
  });

  test(`R5k. ${sys.name}: item 106: with no swap, a station's first board that brings a standing alert says so`, async ({ page }) => {
    const through = alertOf({ id: "through", system: sys.system, header: "through the board", routes: [sys.viaBoard] });
    const { world } = await openForSwaps(page, sys, [through]);
    world.board = () => sys.withRoute(sys.body(), sys.viaBoard);
    await page.evaluate((key) => selectStation(key), sys.key);
    await settle(page);
    expect((await panel(page)).detail).toContain("through the board");
    expect(await alertWords(page)).toEqual(["New service alert for this station."]);
  });
}

for (const sys of [...ALERTED, ...STOP_ONLY]) {
  test(`R5n. ${sys.name}: item 106: at a station picked while the stamps differ, an alert that comes with AlertFeed's answer is spoken and a standing one is not`, async ({ page }) => {
    // The new stations are in and AlertFeed's answer that names them is not, which after a swap is up to about a minute.
    const { ctx, world } = await openForSwaps(page, sys, [stopAlert(sys, "standing")]);
    const table = async (stamp) => {
      ctx.stamps[sys.archive] = stamp;
      ctx.rows[sys.archive] = stamp;
      await page.evaluate((named) => noteLiveStamps(named), { [sys.archive]: stamp });
      await settle(page);
    };
    const feed = async (stamp, alerts) => {
      world.alerts = alerts;
      ctx.alertStamps[sys.archive] = stamp;
      await page.evaluate(() => void loadAlerts());
      await settle(page);
    };
    const pick = async () => {
      await page.evaluate((key) => selectStation(key), sys.key);
      await settle(page);
      expect((await panel(page)).detail, "no alert across the two").not.toContain("at this station");
    };
    const [standing, arrives, later] = ["standing", "arrives", "later"].map((id) => stopAlert(sys, id));
    await page.evaluate(() => {
      closeStationsPanel();
      openStationsPanel({ focusSearch: false });
    });
    await table(B);
    await pick();
    await feed(B, [standing, arrives]);
    await advance(page, 1_000);
    for (const text of ["standing at this station", "arrives at this station"]) expect((await panel(page)).detail).toContain(text);
    expect(await alertWords(page), "the one that is new").toEqual(["New service alert for this station."]);

    // And picked with AlertFeed ahead of the stations: all it carries then stood when the rider came.
    await feed(C, [standing, arrives]);
    await pick();
    await table(C);
    await advance(page, 1_000);
    for (const text of ["standing at this station", "arrives at this station"]) expect((await panel(page)).detail).toContain(text);
    expect((await alertWords(page)).slice(1)).toEqual([]);
    await feed(C, [standing, arrives, later]);
    await advance(page, 1_000);
    expect((await alertWords(page)).slice(1), "and what comes after is news").toEqual(["New service alert for this station."]);
  });
}

for (const sys of [ALERTED[0], ...STOP_ONLY]) {
  test(`R5j. ${sys.name}: AS BUILT (item 114, an exception): an alert the feed carried already, edited to name the station in the poll that carries a swap, is shown and not spoken`, async ({ page }) => {
    // Identities are not told apart by the stops an alert names, since a swap can renumber those of every alert.
    const elsewhere = alertOf({ id: "edited", system: sys.system, header: "an edited alert", stops: ["no stop of this page's"] });
    const { world } = await openForSwaps(page, sys, [elsewhere]);
    await world.swap(B, ["table", "board", "feed"], { alerts: [{ ...elsewhere, stops: [sys.key.split("|")[1]] }] });
    expect((await panel(page)).detail).toContain("an edited alert");
    await advance(page, 61_000);
    expect(await alertWords(page), "and it is not spoken later").toEqual([]);
  });
}

for (const sys of ROUTE_EXCHANGES.filter((s) => ["PATH", "NJT"].includes(s.name))) {
  test(`R5e. ${sys.name}: item 107: a board first spoken with its names out is compared by what is said once they are in, so a departure's change of route after a swap is told`, async ({ page }) => {
    // The routes table is out when the board is spoken, and lands; the schedule swaps, and the new board settles.
    // Nothing in that is news. Then the same departure is on another route: PATH's rows carry no train number, and
    // compared by that alone the change was never said.
    const [was, now] = sys.ids;
    let boardRoute = was;
    let elapsed = 0;
    const move = async (ms) => {
      await advance(page, ms);
      elapsed += ms / 1_000;
    };
    const dated = (body) => JSON.parse(JSON.stringify(body), (key, value) => (key === "observed_at" && value != null ? value + elapsed : value));
    const ctx = await installMocks(page);
    Object.assign(ctx.stamps, STAMPED_A);
    Object.assign(ctx.rows, STAMPED_A);
    ctx.overrides[sys.arrivals] = (route) => json(route, { ...dated(sys.board(boardRoute)), static_generations: { [sys.archive]: ctx.rows[sys.archive] } });
    ctx.overrides[sys.routes] = (route) => json(route, { detail: "warming" }, 503);
    await freeze(page, fx.FROZEN_MS);
    await page.goto("/");
    await settle(page);
    await page.evaluate((key) => {
      if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
      selectStation(key);
    }, sys.key);
    await settle(page);
    const nameOf = (id) => fx[sys.routes]().find((r) => sys.inSystem(r) && r[sys.idField] === id).name;
    expect((await regions(page)).stationsAnnounce, "spoken with the name out").not.toContain(nameOf(was));
    await watchRegions(page);
    const said = async () => (await regionTexts(page))["stations-announce"].filter(Boolean);

    delete ctx.overrides[sys.routes];
    await move(3 * POLL_MS);
    expect((await panel(page)).detail, "the names are in").toContain(nameOf(was));
    ctx.stamps[sys.archive] = B;
    ctx.rows[sys.archive] = B;
    await move(2 * POLL_MS);
    expect(await said(), "the names' return, and the swap").toEqual([]);

    boardRoute = now;
    await move(POLL_MS);
    expect(await said()).toEqual([expect.stringContaining(nameOf(now))]);
    await move(2 * POLL_MS);
    expect((await said()).length, "once").toBe(1);
  });
}

/* ---------------- items 116 and 117: before AlertFeed has answered, and after a repaint that throws ---------------- */

const REPAINT_THROWS_ONCE = () => {
  const real = renderStationDetail;
  let thrown = false;
  window.renderStationDetail = (...args) => {
    if (!thrown) {
      thrown = window.__repaintThrew = true;
      throw new Error("the panel's repaint failed");
    }
    return real(...args);
  };
};

for (const sys of [...ALERTED, ...STOP_ONLY]) {
  /* The page, its first /api/alerts answer `first`: held until `answer` is released, a failure, or in before the station
     is picked. `board` holds the station's own answers as well, until `rows` is released. */
  const openedBeforeAlerts = async (page, first, alerts, { board = false } = {}) => {
    const [answer, rows] = [latch(), latch()];
    const held = first === "is held" ? 1 : 0;
    let asked = 0;
    const ctx = await bootInto(
      page,
      (c) => {
        if (held) {
          // The alerts are held at boot on purpose: a station picked before their first answer is what is tested.
          c.bootOrder = false;
        }
        for (const archive of Object.values(ALERT_ARCHIVES)) c.alertStamps[archive] = A;
        c.overrides.alerts = async (route, fixtures) => {
          asked += 1;
          if (asked === 1 && first === "fails") return json(route, { detail: "warming" }, 503);
          if (asked === 1 && held) await answer.held;
          return json(route, { ...fixtures.alerts(), alerts, static_generations: { ...c.alertStamps } });
        };
        if (board) {
          c.overrides[sys.board] = async (route) => {
            await rows.held;
            return json(route, { ...sys.body(), static_generations: { [sys.archive]: A } });
          };
        }
      },
      { held },
    );
    await watchRegions(page);
    await page.evaluate((key) => {
      if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
      selectStation(key);
    }, sys.key);
    await settleHolding(page, { fetches: held + (board ? 2 : 0) }); // the panel's board and the popup's
    expect(await page.evaluate(() => panelBody !== null), "its board is drawn").toBe(!board);
    return { ctx, answer, rows };
  };
  const tick = (page) => page.evaluate(() => renderStationDetail({ tick: true }));

  for (const first of ["is held", "fails"]) {
    test(`R5o. ${sys.name}, whose first alerts answer ${first}: item 116: a station picked before it speaks what it brings, once`, async ({ page }) => {
      const { ctx, answer } = await openedBeforeAlerts(page, first, [stopAlert(sys, "closed"), stopAlert(sys, "and more")]);
      for (let second = 0; second < 3; second++) await tick(page);
      expect((await panel(page)).detail).not.toContain("at this station");
      expect(await alertWords(page)).toEqual([]);
      if (first === "is held") {
        answer.release();
        await settle(page);
        await tick(page);
      } else {
        await advance(page, 61_000); // the next alerts poll
      }
      expect((await panel(page)).detail).toContain("closed at this station");
      expect(await alertWords(page)).toEqual(["2 new service alerts for this station."]);
      await advance(page, 61_000);
      expect((await alertWords(page)).length, "and not again").toBe(1);
      expect(ctx.leaks).toEqual([]);
    });
  }

  test(`R5o. ${sys.name}, whose first alerts answer comes before its board: item 116: the board's own first write says them`, async ({ page }) => {
    const { answer, rows } = await openedBeforeAlerts(page, "is held", [stopAlert(sys, "closed")], { board: true });
    answer.release();
    await settleHolding(page, { fetches: 2 });
    rows.release();
    await settle(page);
    expect((await panel(page)).detail).toContain("closed at this station");
    const written = (await regionTexts(page))["stations-announce"].filter(Boolean);
    expect(written.filter((text) => text.includes("service alert"))).toEqual([expect.stringMatching(/^New service alert for this station\. ./)]);
    await advance(page, 61_000);
    expect((await alertWords(page)).length, "once").toBe(1);
  });

  test(`R5o. ${sys.name}, whose alerts were answered first: item 116: a station picked then speaks none of them`, async ({ page }) => {
    await openedBeforeAlerts(page, "is answered", [stopAlert(sys, "closed")]);
    expect((await panel(page)).detail).toContain("closed at this station");
    await advance(page, 61_000);
    expect(await alertWords(page)).toEqual([]);
  });
}

for (const sys of ALERTED) {
  test(`R5p. ${sys.name}: item 117: a repaint that throws at a swap leaves nothing waiting: the panel's board is the new schedule's, and what came with it is said`, async ({ page }) => {
    const { ctx, world } = await openForSwaps(page, sys, []);
    await page.evaluate(REPAINT_THROWS_ONCE);
    world.alerts = [stopAlert(sys, "arrives")];
    world.stamp(B);
    await page.evaluate(() => void loadAlerts());
    await settle(page);
    const asked = ctx.urls[sys.board].length;
    await page.evaluate((named) => noteLiveStamps(named), { [sys.archive]: B });
    await expect.poll(() => page.evaluate(([name, archive]) => staticTableStamps(name)[archive], [sys.stops, sys.archive])).toBe(B);
    await settle(page);
    expect(await page.evaluate(() => window.__repaintThrew), "the repaint threw").toBe(true);
    expect(await page.evaluate(() => panelSwapBoard), "no wait outlives its fetch").toBe(null);
    await advance(page, POLL_MS);
    const rows = await page.evaluate((archive) => panelBody.static_generations[archive], sys.archive);
    expect(rows, "the board's rows are B's").toBe(B);
    // The panel and the popup each, at the swap and at the poll after it.
    expect(ctx.urls[sys.board].slice(asked).map((url) => new URL(url).search)).toEqual(Array(4).fill(`?g=${B}`));
    expect((await panel(page)).detail).toContain("arrives at this station");
    await advance(page, 61_000);
    expect(await alertWords(page)).toEqual(["New service alert for this station."]);
    expect(ctx.leaks).toEqual([]);
  });
}

/* ---------------- item 110: the search rows' route chips ---------------- */

// Not the ferry's: its entries name no colour for a route (no `colorFor`), so its chips are the fallback always, as on
// main.
for (const sys of [
  { name: "LIRR", archive: "railroad_LIRR", stops: "railroadStops", routes: "railroadRoutes", query: "Jamaica", key: "LIRR|12" },
  { name: "Metro-North", archive: "railroad_MNR", stops: "railroadStops", routes: "railroadRoutes", query: "Grand Central", key: "MNR|1" },
  { name: "PATH", archive: "path", stops: "pathStops", routes: "pathRoutes", query: "World Trade", key: "PATH|26734", two: true, fallback: "rgb(84, 110, 122)" },
  { name: "NJT", archive: "njt", stops: "njtStops", routes: "njtRoutes", query: "New York", key: "NJT|109", two: true },
]) {
  test(`R5f. ${sys.name}: item 110: a search row's route chips take their colours when the routes table lands, the row and focus left where they were`, async ({ page }) => {
    const ctx = await installMocks(page);
    Object.assign(ctx.stamps, STAMPED_A);
    Object.assign(ctx.rows, STAMPED_A);
    ctx.overrides[sys.routes] = (route) => json(route, { detail: "warming" }, 503);
    await freeze(page, fx.FROZEN_MS);
    await page.goto("/");
    await settle(page);
    await page.evaluate((query) => {
      if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
      stationsSearch.value = query;
      renderStationResults();
    }, sys.query);
    const chips = () =>
      page.evaluate((key) => [...document.querySelectorAll(`[data-station-key="${key}"] .station-chip`)].map((el) => `${el.style.background} on ${el.style.color}`), sys.key);
    const before = await chips();
    expect(before.length, "the row has chips").toBeGreaterThan(sys.two ? 1 : 0);
    expect(new Set(before), "and they all wear the fallback").toEqual(new Set([`${sys.fallback ?? "rgb(109, 110, 113)"} on rgb(255, 255, 255)`]));
    await page.evaluate((key) => {
      window.__row = document.querySelector(`[data-station-key="${key}"]`);
      window.__row.focus();
    }, sys.key);
    await watchRegions(page);
    const kept = () => page.evaluate((key) => [window.__row === document.querySelector(`[data-station-key="${key}"]`), document.activeElement === window.__row], sys.key);

    delete ctx.overrides[sys.routes];
    await page.waitForFunction((name) => typeof staticTables !== "undefined" && staticTables.has(name), sys.routes);
    await advance(page, POLL_MS);
    const landed = await chips();
    expect(landed.filter((chip, i) => chip === before[i]), "every one coloured").toEqual([]);
    expect(new Set(landed).size, "each in its own route's").toBe(landed.length);
    expect(await kept(), "the same row, and focus on it").toEqual([true, true]);
    expect((await regionTexts(page))["stations-status"], "nothing said of it").toEqual([]);
    // What a row built now would wear.
    await page.evaluate(() => {
      document.activeElement.blur();
      renderStationResults();
    });
    expect(await chips()).toEqual(landed);

    // A swap, in each order its two tables can land. The routes first: they join no row until the stations follow,
    // and a chip is not made to forget its colour. The stations first: their rows are built with the fallback.
    for (const [stamp, first, second] of [[B, "routes", "stops"], [C, "stops", "routes"]]) {
      const gate = latch();
      const header = STATIC_ARCHIVES_OF[sys.routes].map((archive) => `${archive}=${archive === sys.archive ? stamp : ctx.stamps[archive]}`).join(", ");
      ctx.overrides[sys[second]] = async (route) => {
        await gate.held;
        return json(route, fx[sys[second]](), 200, { "X-Static-Generations": header });
      };
      ctx.stamps[sys.archive] = stamp;
      ctx.rows[sys.archive] = stamp;
      await page.evaluate((named) => noteLiveStamps(named), { [sys.archive]: stamp });
      await expect.poll(() => page.evaluate(([name, archive]) => staticTableStamps(name)[archive], [sys[first], sys.archive])).toBe(stamp);
      await settleHolding(page, { fetches: 1 });
      if (first === "routes") expect(await chips(), "the routes table alone").toEqual(landed);
      gate.release();
      await settle(page);
      expect(await chips(), `${first} then ${second}`).toEqual(landed);
      delete ctx.overrides[sys[second]];
    }
  });
}

test("R5q. item 118: a search row that a swap left on screen keeps the colours it was drawn with when the new routes table lands", async ({ page }) => {
  // B trades route ids 9 and 2, the Northeast Corridor's and Montclair-Boonton's, as it trades the two Penns' own. The
  // panel's repaint throws once, so A's rows are not rebuilt: a chip that says 9 is the Northeast Corridor's there.
  const ctx = await boot(page);
  await page.evaluate(() => {
    if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
    selectStation("NJT|12");
    stationsSearch.value = "Penn";
    renderStationResults();
  });
  await settle(page);
  const chips = () =>
    page.evaluate(() => {
      const row = [...document.querySelectorAll("#stations-results [data-station-key]")].find((b) => b.textContent.includes("New York Penn"));
      return Object.fromEntries([...row.querySelectorAll(".station-chip")].map((el) => [el.textContent, el.style.background]));
    });
  const drawnUnderA = await chips();
  expect(Object.keys(drawnUnderA).sort()).toEqual(["2", "9"]);
  expect(drawnUnderA["2"]).not.toBe(drawnUnderA["9"]);
  await page.evaluate(REPAINT_THROWS_ONCE);
  const gate = latch();
  const swap = exchange(["9", "2"]);
  ctx.tables.njtStops = NJT_PENNS_EXCHANGED;
  ctx.overrides.njtRoutes = async (route) => {
    await gate.held;
    return json(route, fx.njtRoutes().map((r) => ({ ...r, route: swap(r.route) })), 200, { "X-Static-Generations": `njt=${B}` });
  };
  ctx.stamps.njt = B;
  ctx.rows.njt = B;
  await page.evaluate((stamp) => noteLiveStamps({ njt: stamp }), B);
  await expect.poll(() => njtStamps(page)).toEqual([{ njt: B }, { njt: A }]);
  expect(await page.evaluate(() => window.__repaintThrew), "the repaint threw").toBe(true);
  gate.release();
  await settle(page);
  expect(await njtStamps(page)).toEqual([{ njt: B }, { njt: B }]);
  expect(await chips(), "A's row, in A's colours").toEqual(drawnUnderA);
  await page.evaluate(() => renderStationResults());
  expect(await chips(), "a row drawn now, in B's").toEqual({ 2: drawnUnderA["9"], 9: drawnUnderA["2"] });
});
