/* RELEASE 2, STEP 3: THE PAGE'S STAMP AND RELOAD (the design's 3.7, 4.7 and 6.3; rulings 24 to 30).

   Every static answer names the publication it was built from (X-Static-Generations) and every live
   answer the publication its rows were decoded under (static_generations). When a live answer names
   a publication a loaded table does not hold, that loader alone refetches, at the stamped URL the
   answer named, and replaces its tables as a set, saying nothing.

   ONLY NJ TRANSIT'S RELOAD CAN FIRE IN PRODUCTION UNTIL STEP 4: no server names the other archives'
   stamps yet. A guard nobody has seen fire is indistinguishable from one that cannot, so each of the
   others is driven here through fixtures that name a stamp and change it (mock.js's ctx.stamps,
   ctx.rows and ctx.tables). */
const { test, expect } = require("@playwright/test");
const { installMocks, json } = require("./mock");
const fx = require("./fixtures/api");
const { advance, freeze, settle } = require("./clock");

const A = "a1a1a1a1a1a1a1a1";
const B = "b2b2b2b2b2b2b2b2";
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
    expect(before.urls.every((url) => url.endsWith(`?g=${sys.name === "LIRR" || sys.name === "MNR" ? `${A}-${A}` : A}`))).toBe(true);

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
    expect(after.urls.every((url) => url.endsWith(`?g=${g}`)), "every arrivals URL carries the new table's stamp").toBe(true);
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
  // The server names B, and its stations endpoint answers B's stamp over an empty list.
  ctx.overrides.njtStops = (route) => json(route, [], 200, { "X-Static-Generations": `njt=${B}` });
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
  // The review round's F2. /api/njt-routes answers a ready [] for a publication with no shapes.txt,
  // which its loader never takes, so the routes table never loads. The glide's target is a stop:
  // it joins the stops table alone, and only its slice along the track needs the routes table.
  const ctx = await installMocks(page);
  Object.assign(ctx.stamps, STAMPED_A);
  Object.assign(ctx.rows, STAMPED_A);
  ctx.overrides.njtRoutes = (route) => json(route, [], 200, { "X-Static-Generations": `njt=${A}` });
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
