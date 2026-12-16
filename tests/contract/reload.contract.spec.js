// RELEASE 2, STEP 3: A PAGE OPEN IN A REAL BROWSER FOLLOWS NJ TRANSIT'S SWAP, through the real
// backend and the upstream simulator (the design's 6.3; the brief's section 6).
//
// The simulator republishes NJ Transit with Newark Penn's stop renumbered 112 -> 9112 and its trains
// calling at the new id; the backend's refresh worker, its timer compressed to 6 s for this tier
// (serve_contract.py), checks, the interlock finds the trains on the publication, and it promotes.
// The page, open since before the swap, then holds no marker for the gone id, opens the renumbered
// station's board under its new id, and has asked for no board without ?g= since its tables were
// stamped. The simulator's mint count does not rise for the refresh, which borrows the pollers' token.
//
// ONE BACKEND FOR THE WHOLE TIER, so this spec restores the publication it changed and waits for the
// backend to promote it back, and for the page to follow, before it ends.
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
