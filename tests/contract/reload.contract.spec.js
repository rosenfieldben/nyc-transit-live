// RELEASE 2, STEPS 3 AND 4c: A PAGE OPEN IN A REAL BROWSER FOLLOWS A SWAP OF NJ TRANSIT'S ARCHIVE (C7a),
// AND OF THE SUBWAY'S, EACH RAILROAD'S, PATH'S AND THE FERRY'S (C7b), through the real backend and the
// upstream simulator (the design's 6.3 and 6.4).
//
// C7a, NJ TRANSIT'S.
// The simulator republishes NJ Transit with Newark Penn's stop renumbered 112 -> 9112 and its trains
// calling at the new id; the backend's refresh worker, its timer compressed to 6 s for this tier
// (serve_contract.py), checks, the interlock finds the trains on the publication, and it promotes.
// The page, open since before the swap, then holds no marker for the gone id, opens the renumbered
// station's board under its new id, and has asked for no board without ?g= since its tables were
// stamped. The simulator's mint count does not rise for the refresh, which borrows the pollers' token.
//
// C7b, THE OTHER FIVE ARCHIVES': each republishes in turn with one station renamed, its timer compressed
// as NJ Transit's is. The page then draws the new name and no old one, its other archives' tables where
// they were, and an open board on another station of that archive goes on under the new stamp.
//
// ONE BACKEND FOR THE WHOLE TIER, so each spec restores the publication it changed and waits for the
// backend to promote it back, and for the page to follow, before it ends. That is also why no spec here
// has Metro-North absent at boot (the design's second world): the tier's one backend starts with every
// archive good. A06's witness has that world, and tests/e2e/reload.spec.js R3h.
const { test, expect } = require("@playwright/test");

const { APP_PORT, SIM_PORT } = require("./playwright.contract.config.js").metadata;
const { openMap, takeUnexpectedHosts, expectNoUnexpectedHosts } = require("./open_map.js");
const SIM = `http://127.0.0.1:${SIM_PORT}`;
const APP = `http://127.0.0.1:${APP_PORT}`;
const PAGE = "/?contract=1";
const SWAP_TIMEOUT_MS = 120_000;

async function control(request, body) {
  const response = await request.post(`${SIM}/__control`, { data: body });
  expect(response.ok()).toBeTruthy();
}
const simState = async (request) => (await request.get(`${SIM}/__control`)).json();
const njtContent = async (request) =>
  ((await (await request.get(`${APP}/api/status`)).json()).static_archives.njt || {}).generation?.content ?? null;
const pageStamp = (page) => page.evaluate(() => (staticTableStamps("njtStops") || {}).njt ?? null);

// The hosts the page reached for, asserted after the test's own restore (its finally).
test.afterEach(() => {
  expectNoUnexpectedHosts(takeUnexpectedHosts());
});

test("C7a. a page open since before NJ Transit's swap follows it: no gone id, the renumbered board by its new id, every board stamped", async ({
  page,
  request,
}) => {
  // Every NJ Transit board request the page makes, from the start.
  const boards = [];
  page.on("request", (req) => {
    const url = new URL(req.url());
    if (url.pathname.startsWith("/api/njt-arrivals/")) boards.push({ url: url.pathname + url.search, at: Date.now() });
  });
  const before = await njtContent(request);
  expect(before, "NJ Transit is held before the spec begins").not.toBeNull();
  const stampBefore = before.slice(0, 16);

  try {
    // Through openMap, as every spec of the tier opens: its default-deny rule aborts the tiles, and
    // domcontentloaded waits on none of them (open_map.js).
    await openMap(page, PAGE);
    await expect.poll(() => pageStamp(page), { timeout: 60_000 }).toBe(stampBefore);
    const stampedAt = Date.now();
    // A rider's board on Newark Penn, by the id the page's table holds (112), asked on its cadence.
    await page.evaluate(() => {
      if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
      selectStation("NJT|112");
    });
    await expect.poll(() => boards.filter((b) => b.url.startsWith("/api/njt-arrivals/112")).length, { timeout: 30_000 }).toBeGreaterThan(0);
    const mintsBefore = (await simState(request)).njt.mint_requests;

    // NJ Transit republishes, its trains on the new publication; the worker promotes it.
    await control(request, { key: "njt", publication: "renumbered" });
    await expect.poll(() => njtContent(request), { timeout: SWAP_TIMEOUT_MS }).not.toBe(before);
    const after = await njtContent(request);
    await expect.poll(() => pageStamp(page), { timeout: SWAP_TIMEOUT_MS }).toBe(after.slice(0, 16));

    // No marker and no entry for the gone id; the renumbered station under its new id.
    const held = await page.evaluate(() => ({
      keys: stationRegistry.filter((e) => e.kind === "njt").map((e) => e.key).sort(),
      onLayer: stationRegistry.filter((e) => e.kind === "njt").every((e) => njtStations.hasLayer(e.marker)),
      markers: njtStations.getLayers().length,
      coords: [...njtStopCoords.keys()].sort(),
      panel: panelStation ? panelStation.key : null,
    }));
    expect(held.keys).toEqual(["NJT|109", "NJT|38", "NJT|9112"]);
    expect(held.onLayer).toBe(true);
    expect(held.markers).toBe(3);
    expect(held.coords).toEqual(["109", "38", "9112"]);
    expect(held.panel, "the panel's station followed Newark Penn to its new id").toBe("NJT|9112");

    // The renumbered station's board opens under its new id, at the new table's stamp, and is
    // answered as that station.
    const board = page.waitForResponse((r) => new URL(r.url()).pathname === "/api/njt-arrivals/9112" && r.status() === 200);
    await page.evaluate(() => {
      map.closePopup();
      stationRegistry.find((e) => e.key === "NJT|9112").marker.openPopup();
    });
    const answered = await board;
    expect(new URL(answered.url()).search).toBe(`?g=${after.slice(0, 16)}`);
    expect((await answered.json()).stop_name).toBe("Newark Penn Station");

    // Every board the page asked for since its tables were stamped carried ?g=.
    const unstamped = boards.filter((b) => b.at >= stampedAt && !b.url.includes("?g="));
    expect(unstamped, "no board asked without the stamp of the table its id came from").toEqual([]);
    expect(boards.filter((b) => b.at >= stampedAt && b.url.startsWith("/api/njt-arrivals/112")).every((b) => b.url.includes(`g=${stampBefore}`))).toBe(true);
    // The refresh borrowed the pollers' token: no getToken POST for it.
    expect((await simState(request)).njt.mint_requests, "the refresh spends no mint").toBe(mintsBefore);
  } finally {
    // Restore the publication, and wait for the backend and the page to take it back, so the next
    // spec measures the backend it expects.
    await control(request, { key: "njt", publication: "good" });
    await expect.poll(() => njtContent(request), { timeout: SWAP_TIMEOUT_MS }).toBe(before);
    if (!page.isClosed()) {
      await expect.poll(() => pageStamp(page), { timeout: SWAP_TIMEOUT_MS }).toBe(stampBefore);
    }
  }
});

// Each public archive: the simulator's key and /api/status's, the page's two loaders, the station its "renamed"
// publication renames (upstream_sim.py's renamed_station) and the registry key it keeps.
const PUBLIC = [
  { key: "subway", archive: "subway", loaders: ["subwayStops", "subwayRoutes"], prefix: "subway|", renamed: "238 St", id: "103", api: "/api/subway-arrivals/" },
  { key: "lirr", archive: "railroad_LIRR", loaders: ["railroadStops", "railroadRoutes"], prefix: "LIRR|", renamed: "Albertson", id: "1", api: "/api/railroad-arrivals/LIRR/" },
  { key: "mnr", archive: "railroad_MNR", loaders: ["railroadStops", "railroadRoutes"], prefix: "MNR|", renamed: "Grand Central", id: "1", api: "/api/railroad-arrivals/MNR/" },
  { key: "path", archive: "path", loaders: ["pathStops", "pathRoutes"], prefix: "PATH|", renamed: "14th Street", id: "26722", api: "/api/path-arrivals/" },
  { key: "ferry", archive: "ferry", loaders: ["ferryStops", "ferryRoutes"], prefix: "ferry|", renamed: "Hunters Point South", id: "4", api: "/api/ferry-arrivals/" },
];
const contents = async (request) => {
  const archives = (await (await request.get(`${APP}/api/status`)).json()).static_archives;
  return Object.fromEntries(Object.entries(archives).map(([name, entry]) => [name, entry.generation?.content.slice(0, 16) ?? null]));
};
// Every archive's stamp in the page's tables, as { loader: { archive: stamp } }, less AirTrain's, which no swap moves.
const pageStamps = (page) =>
  page.evaluate(() => Object.fromEntries([...staticTables.values()].filter((t) => t.name !== "airtrain").map((t) => [t.name, t.loaded ? t.stamps : null])));
const agree = (tables, held) => Object.values(tables).every((stamps) => stamps && Object.entries(stamps).every(([archive, stamp]) => held[archive] === stamp));

for (const sys of PUBLIC) {
  test(`C7b ${sys.key}. a page open since before the swap of this archive follows it: the new name drawn, no old one, every other archive's tables kept`, async ({
    page,
    request,
  }) => {
    const boards = [];
    page.on("request", (req) => {
      const url = new URL(req.url());
      if (url.pathname.startsWith(sys.api)) boards.push(url.pathname + url.search);
    });
    const before = await contents(request);
    try {
      await openMap(page, PAGE);
      await expect.poll(async () => agree(await pageStamps(page), before), { timeout: 60_000 }).toBe(true);
      const names = () =>
        page.evaluate((prefix) => stationRegistry.filter((e) => e.key.startsWith(prefix)).map((e) => [e.key, e.name, e.arrivalsUrl]), sys.prefix);
      const old = await names();
      expect(old.find(([key]) => key === `${sys.prefix}${sys.id}`)?.[1]).toBe(sys.renamed);
      // A rider's board on another station of the same archive.
      const [kept] = old.find(([key]) => key !== `${sys.prefix}${sys.id}`);
      await page.evaluate((key) => {
        if (!stationsPanelOpen()) openStationsPanel({ focusSearch: false });
        selectStation(key);
      }, kept);
      const others = (tables) =>
        Object.fromEntries(Object.entries(tables).map(([name, stamps]) => [name, Object.fromEntries(Object.entries(stamps).filter(([a]) => a !== sys.archive))]));
      const beside = others(await pageStamps(page));

      await control(request, { key: sys.key, publication: "renamed" });
      await expect.poll(async () => (await contents(request))[sys.archive], { timeout: SWAP_TIMEOUT_MS }).not.toBe(before[sys.archive]);
      const after = await contents(request);
      const stamp = after[sys.archive];
      await expect
        .poll(async () => { const t = await pageStamps(page); return sys.loaders.map((name) => t[name][sys.archive]); }, { timeout: SWAP_TIMEOUT_MS })
        .toEqual([stamp, stamp]);

      // The new table whole: the renamed station under its new name, the others as they were, each board's URL
      // carrying this archive's stamp and no other's.
      const now = await names();
      const renaming = ([key, name]) => [key, key === `${sys.prefix}${sys.id}` ? `${name} (renamed)` : name];
      expect(now.map(([key, name]) => [key, name]).sort()).toEqual(old.map(renaming).sort());
      expect(now.every(([, , url]) => url.endsWith(`?g=${stamp}`))).toBe(true);
      expect(others(await pageStamps(page)), "every other archive's tables are the ones it held").toEqual(beside);
      // The vehicles are of the new schedule too, so they join it.
      await expect.poll(() => page.evaluate((archive) => rowsStamps[archive], sys.archive), { timeout: 30_000 }).toBe(stamp);
      // The open board went on, at the new stamp, and the renamed station's opens under it.
      expect(await page.evaluate(() => panelStation && panelStation.key)).toBe(kept);
      await expect.poll(() => boards.at(-1), { timeout: 30_000 }).toMatch(new RegExp(`\\?g=${stamp}$`));
      const board = page.waitForResponse((r) => new URL(r.url()).pathname === `${sys.api}${sys.id}` && r.status() === 200);
      await page.evaluate((key) => stationRegistry.find((e) => e.key === key).marker.openPopup(), `${sys.prefix}${sys.id}`);
      const answered = await board;
      expect(new URL(answered.url()).search).toBe(`?g=${stamp}`);
      expect((await answered.json()).static_generations).toEqual({ [sys.archive]: stamp });
      expect(boards.every((url) => /\?g=[0-9a-f]{16}$/.test(url)), "no board asked bare, or with a pair").toBe(true);
    } finally {
      await control(request, { key: sys.key, publication: "good" });
      await expect.poll(async () => (await contents(request))[sys.archive], { timeout: SWAP_TIMEOUT_MS }).toBe(before[sys.archive]);
      if (!page.isClosed()) {
        await expect.poll(async () => agree(await pageStamps(page), before), { timeout: SWAP_TIMEOUT_MS }).toBe(true);
      }
    }
  });
}
