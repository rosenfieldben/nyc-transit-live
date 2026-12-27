// Network interception for the hermetic smoke suite. The app's own static files
// (including the self-hosted Leaflet under frontend/vendor/leaflet, H2) are served
// same-origin by the webServer and pass straight through the guard below; every
// /api/* endpoint is fulfilled from the fixtures (handcrafted, except the one board
// backend/tests/test_f03_boards.py writes, f03_board_219.json), and the basemap tiles
// are stubbed. Nothing leaves the machine, so CI needs no network at test time.
// (Before H2, Leaflet loaded from unpkg and was intercepted here from a vendored
// copy; self-hosting removed both the CDN dependency and that interception.)
//
// installMocks returns a mutable ctx: ctx.counts tracks how many times each
// endpoint was hit (so a test can assert "no new fetch"), and ctx.overrides lets
// a test swap in a per-endpoint handler between polls to simulate an empty feed, a
// 502, or a delayed response. Handlers read ctx.overrides at REQUEST time, so a
// test can mutate it after navigation and have the next poll pick it up; a source's
// first request in a document reads it when the boot order below releases it.
const fx = require("./fixtures/api");
const { instrument, settleSources } = require("./clock");

/* THE BOOT ORDER: A SOURCE'S FIRST ANSWER IN A DOCUMENT IS DELIVERED ONLY WHEN THE PAGE HAS NOTHING
   ELSE IN FLIGHT.

   WHY. A vehicle's look is joined to its system's static tables when its rows are applied (a route's
   name and colour on a tag, a diamond's fill, a boat's name), and the page fires the eleven static
   loaders (frontend/map.js, the retryUntil calls) and the alerts poll before refreshAll(), but nothing
   orders their ANSWERS. So a test that reads a vehicle's look after a boot that waits for the vehicles
   read the fallback whenever a vehicle's first answer won the race against its routes table: the flake
   list's routes-loader row (docs/reviews/map-redesign-rounds.md): four tests red in CI in seven days,
   pins P1h, families D4a, reload R3g and pins P6b, each recorded there.
   Here and not in each spec, because every helper that boots a page (twenty-five when this branch began),
   each its own way, comes through installMocks, which is why the fetch tracker is installed here too.

   WHAT. The six sources are the keys of the page's `sources` (frontend/map.js): SOURCE_KEYS. The
   first request of each in a document waits on ONE wait per document, settleSources()
   (tests/e2e/clock.js), which waits on the page through quiet(), settle()'s reader, until every tracked
   fetch out is a source's: every static table's first attempt and the first alerts poll answered and
   read by the code that started them. On the page, not on this mock, for clock.js's (c): a fulfilled
   route says nothing about whether the page has applied what it received. "Nothing else in flight" and
   not "the tables loaded", because a table that answers 503 (smoke 12, 15, 23 and 25; markers A2c and
   A2j; clock.spec.js K2d pins it) is applied too, its loader asleep on its retry, so those specs still get their rows, with the
   table out.

   ONE WAIT, SO THE FIRST ANSWERS GO TOGETHER. The six requests reach this mock one by one, and a first
   draft gave each its own wait: then a source released early could start a fetch in its apply (a
   stamped reload, as reload R2r's NJ Transit answer does, its table held on a gate) that the sources
   still waiting would wait on for ever (the branch's review round; clock.spec.js K2g forces it). So the
   first of them starts the document's wait, every first answer awaits it, and one that reaches the
   mock after it has ended goes at once. After a source's first answer this never waits on that source
   again in that document.

   A DOCUMENT IS A MAIN-FRAME NAVIGATION WITH A REQUEST (a reload, a second goto), which starts a new
   order. Playwright's framenavigated also fires for a same-document navigation, and the app makes one:
   its skip link, `<a href="#stations-panel">`, which stations A1a and mobile A6h press (the review round
   again). A same-document navigation sends no request, so a framenavigated with no main-frame
   navigation request since the last document is not a new one (clock.spec.js K2h).

   The alerts poll is not a source and is never held. Buses are held with the rest, though no table
   shapes a bus mark at boot, so the rule has no exception to remember.

   THE SWITCH. ctx.bootOrder = false, set before page.goto, leaves the order to the machine, as it was
   before this, for every system. Only for a spec whose subject is a non-source fetch held out at boot on
   purpose (a latch on a table or on the alerts): under the order its rows would wait on that fetch for
   ever. Every use carries a comment that says why (tests/clockdiscipline.test.js holds that). A spec
   that needs ONE table out while every other system keeps the order holds that table's request in a
   deck instead, a wrapper of window.fetch that keeps the request from the tracker until the spec releases
   it (rowsfirst.spec.js says why).

   A WAIT THAT NEVER ENDS IS FINDABLE. quiet() records it in the page, lastWait with the key of the
   source whose request started the wait in `order`; ctx.order records it here (`held`, each source's
   first answer waiting, from when); and a page that closes with one still held, which is how a test
   that failed or timed out on it ends (the runner closes its page with "Test ended." and the status
   "failed", or with the timeout's own words), writes to the test's stderr which answers it held and which
   requests this mock had not answered then. Not when the runner closes the page at the end of a test
   that PASSED ("Test ended.", the status "passed"): a passing test may end before its page's first rows
   land, and a report there would send a reader after a failure that is not there. */
const SOURCE_KEYS = ["buses", "subways", "railroads", "path", "ferry", "njt"];

// A 1x1 transparent PNG. The basemap tile layer would otherwise reach out to
// tile.openstreetmap.org; the tiles are decorative and never asserted on, so we
// answer every tile with this stub to keep the suite fully offline (no console
// noise from aborted image loads either).
const TILE_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
  "base64",
);

// Fulfill a route with a JSON body (default 200). Exported so tests can build
// override handlers (empty feeds, error statuses) without repeating the boilerplate.
const json = (route, obj, status = 200, headers = undefined) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(obj), headers });

/* RELEASE 2, STEP 3: THE STAMPS. Which archives each endpoint's answer names, in the order the
   backend's header names them (static_archives' keys, plus airtrain). With no stamp set the mock
   serves exactly what it served before Step 3: no header, no static_generations field, no 409, which is
   what a page still meets where a stamp cannot be made. reload.spec.js sets them to drive every archive's
   reload through fixtures; since Step 4c the server names all of them. */
const STATIC_ARCHIVES = {
  subwayRoutes: ["subway"], subwayStops: ["subway"],
  railroadRoutes: ["railroad_LIRR", "railroad_MNR"], railroadStops: ["railroad_LIRR", "railroad_MNR"],
  pathRoutes: ["path"], pathStops: ["path"], ferryRoutes: ["ferry"], ferryStops: ["ferry"],
  njtRoutes: ["njt"], njtStops: ["njt"], airtrain: ["airtrain"],
};
const LIVE_ARCHIVES = {
  subways: ["subway"], subwayArrivals: ["subway"],
  railroads: ["railroad_LIRR", "railroad_MNR"], railroadArrivals: ["railroad_LIRR", "railroad_MNR"], // a board: its own system's
  path: ["path"], pathArrivals: ["path"], ferry: ["ferry"], ferryArrivals: ["ferry"],
  njt: ["njt"], njtArrivals: ["njt"],
};

// The stamps of the archives a static answer was built from, as `X-Static-Generations` writes them, or null
// where none is held: the railroads' name one system where the other holds nothing (Step 4c, item 79).
const stampHeader = (archives, stamps) =>
  archives.filter((a) => stamps[a]).map((a) => `${a}=${stamps[a]}`).join(", ") || null;
// A live body's static_generations: the archives it serves that the rows' map names.
const rowStamps = (archives, stamps) => {
  const named = Object.fromEntries(archives.filter((a) => stamps[a]).map((a) => [a, stamps[a]]));
  return Object.keys(named).length ? named : null;
};

async function installMocks(page) {
  // stamps: archive -> what a static endpoint names (the server's held generation). rows: archive
  // -> what a live envelope, a board and a 409 name (the rows' generation). alertStamps: what
  // /api/alerts names. tables: a static key -> the payload it serves in place of the fixture.
  // rowsTables: NJ Transit's static keys -> the rows' generation's payload, where it is not the
  // fixture (item 32). holdsRows: whether NJ Transit's two endpoints answer the rows' `g` with the
  // rows' generation (item 32), as the backend does; false models a server that does not hold the
  // generation a page asks for. urls: every URL each key was asked by, query included.
  const ctx = {
    counts: {}, overrides: {}, leaks: [], stamps: {}, rows: {}, alertStamps: {}, tables: {}, rowsTables: {},
    holdsRows: true, urls: {},
    // The boot order (above): the switch, and its record. `document` counts the page's documents;
    // `asked` is the sources whose first request in this document has arrived; `release` is this
    // document's one wait, started by the first of them; `held` maps a source to the real time its first
    // answer began to wait; `unanswered` counts, per key, requests this mock has received and not yet
    // answered, for the report a page that closes mid-wait writes.
    bootOrder: true,
    order: { document: 0, asked: new Set(), release: null, held: new Map(), unanswered: {} },
  };
  // A new document: a main-frame navigation REQUEST, then its commit. A same-document navigation (the
  // skip link's fragment) commits with no request, so it is not one, and a navigation request that fails
  // commits no document of the app's. Each event arrives in the order the browser sent it, so a request of
  // the old document reaches its route handler before the commit, unless a route registered after
  // installMocks defers it past a navigation (K2g's defers one, and navigates nowhere).
  let navigating = false;
  page.on("request", (request) => {
    if (!request.isNavigationRequest()) return;
    let frame = null;
    try {
      frame = request.frame(); // throws for a service worker's request, which has no frame
    } catch {
      return;
    }
    if (frame === page.mainFrame()) navigating = true;
  });
  page.on("requestfailed", (request) => {
    if (request.isNavigationRequest()) navigating = false;
  });
  page.on("framenavigated", (frame) => {
    if (frame !== page.mainFrame() || !navigating) return;
    navigating = false;
    ctx.order.document += 1;
    ctx.order.asked.clear();
    ctx.order.release = null;
  });
  // The fetch tracker clock.js settles on (see its header). Here because every hermetic page in
  // the suite comes through here before its first navigation, and an init script registered
  // after page.goto would not see the boot's own fetches.
  await instrument(page);
  const bump = (key) => {
    ctx.counts[key] = (ctx.counts[key] || 0) + 1;
  };

  // Hermeticity guard. Registered FIRST so Playwright consults it LAST: only a
  // request that no specific route below handled reaches here. Same-origin
  // requests (the static frontend served by webServer) pass through; anything
  // else is an un-mocked escape to the network, which we record and abort so a
  // forgotten endpoint fails a test loudly instead of quietly hitting the wire.
  await page.route("**/*", (route) => {
    const url = route.request().url();
    if (url.startsWith("http://127.0.0.1:") || url.startsWith("http://localhost:")) {
      return route.continue();
    }
    ctx.leaks.push(url);
    return route.abort();
  });

  // No Leaflet interception: H2 self-hosted Leaflet under frontend/vendor/leaflet,
  // so index.html loads it same-origin from the webServer and the guard above passes
  // it through, exactly as production serves it. Before H2 it loaded from unpkg and
  // was fulfilled here from a vendored copy; both are gone with the CDN.

  // Basemap tiles: stub so nothing reaches the network (see TILE_PNG). The app
  // uses the subdomain-less tile.openstreetmap.org host.
  await page.route("**tile.openstreetmap.org/**", (route) =>
    route.fulfill({ contentType: "image/png", body: TILE_PNG }),
  );

  // The page closed with a first answer still held: say which, and what this mock had not answered.
  const reportHeld = () => {
    if (ctx.order.reported) return;
    ctx.order.reported = true;
    const held = [...ctx.order.held.keys()].join(", ");
    const out = Object.entries(ctx.order.unanswered).filter(([k, n]) => n > 0 && !SOURCE_KEYS.includes(k));
    process.stderr.write(
      `mock.js: the page closed with the first answer of ${held} still held by the boot order (tests/e2e/mock.js), ` +
        `which waits for every fetch the page has out to be a source's. Requests this mock had not answered then: ` +
        `${out.length ? out.map(([k, n]) => `${k} (${n})`).join(", ") : "none of its own (a body the page had not read, or a fetch no route here serves)"}. ` +
        `A spec that holds a table or the alerts out at boot on purpose sets ctx.bootOrder = false before page.goto, with a comment saying why.\n`,
    );
  };
  // The runner closing the page at the end of a test that passed (the header: no report then).
  const endedPassing = (err) => {
    if (!/Test ended\.$/.test(String(err && err.message))) return false;
    try {
      return require("@playwright/test").test.info().status === "passed";
    } catch {
      return false;
    }
  };
  // The boot order's wait (the header): this document's one wait, which the first source to ask starts.
  // True once the answer may go; false where it may not: its page closed (the test is over), or the
  // wait, which survives a navigation, ended on another document, whose navigation took the held
  // request with it.
  const ordered = async (key) => {
    const document = ctx.order.document;
    ctx.order.held.set(key, Date.now());
    try {
      await (ctx.order.release ??= settleSources(page, key));
    } catch (err) {
      if (!page.isClosed() && !/has been closed/.test(String(err && err.message))) throw err;
      if (!endedPassing(err)) reportHeld();
      return false;
    }
    ctx.order.held.delete(key);
    return document === ctx.order.document;
  };

  // Register one /api endpoint: count the hit, defer to a test override if present,
  // else serve the default fixture. makeDefault gets the route so bus-route can
  // read the requested id out of the URL. A source's first request in a document waits for the
  // boot order first (the header), and reads the override when it is released.
  const endpoint = (glob, key, makeDefault) =>
    page.route(glob, (route) => {
      const { unanswered } = ctx.order;
      unanswered[key] = (unanswered[key] || 0) + 1;
      return serve(route, key, makeDefault).finally(() => {
        unanswered[key] -= 1;
      });
    });
  const serve = async (route, key, makeDefault) => {
    bump(key);
    (ctx.urls[key] ??= []).push(route.request().url());
    if (SOURCE_KEYS.includes(key) && !ctx.order.asked.has(key)) {
      ctx.order.asked.add(key);
      if (ctx.bootOrder && !(await ordered(key))) return;
    }
    const override = ctx.overrides[key];
    if (override) return override(route, fx);
    const trailing = rowsGeneration(route, key);
    if (trailing) {
      return Promise.resolve(ctx.rowsTables[key] ? ctx.rowsTables[key](route, fx) : makeDefault(route)).then((body) =>
        json(route, body, 200, trailing),
      );
    }
    return answer(route, key, ctx.tables[key] ? ctx.tables[key](route, fx) : makeDefault(route));
  };

  // ITEM 32 (Release 2, Step 3): NJ Transit's two static endpoints answer the `g` of the rows'
  // generation, where that is not the live one, with the rows' generation's table, its own stamp in
  // the header, under no-cache. The headers that answer carries, or null where the request is not
  // that one (the live `g`, the bare URL, any other `g`, or the rows and the tables on one stamp).
  const ROWS_GENERATION = { njtStops: "njt", njtRoutes: "njt" };
  const rowsGeneration = (route, key) => {
    const archive = ROWS_GENERATION[key];
    const rows = archive && ctx.rows[archive];
    if (!ctx.holdsRows || !rows || rows === ctx.stamps[archive]) return null;
    const g = new URL(route.request().url()).searchParams.getAll("g");
    if (g.length !== 1 || g[0] !== rows) return null;
    return { "X-Static-Generations": `${archive}=${rows}`, "Cache-Control": "no-cache" };
  };

  // The one archive a station's board is answered from (Step 4c, item 82), a railroad's by the system its
  // URL names, or null for what is not a board.
  const boardArchive = (route, key) =>
    !/Arrivals$/.test(key) ? null
      : key === "railroadArrivals" ? `railroad_${new URL(route.request().url()).pathname.split("/")[3]}`
        : (LIVE_ARCHIVES[key] ?? [null])[0];
  const STALE_BOARD = {
    njt: "This board's stop id is from an NJ Transit schedule other than the one the server's departures were decoded under.",
    any: "This board's station id is from a schedule other than the one this board is answered from.",
  };

  // The answer the backend gives: a static table's stamp in its header, the rows' stamp in a live
  // body, and a board answering a `g` other than its rows' stamp 409.
  const answer = (route, key, body) => {
    if (STATIC_ARCHIVES[key]) {
      const header = stampHeader(STATIC_ARCHIVES[key], ctx.stamps);
      return json(route, body, 200, header ? { "X-Static-Generations": header } : undefined);
    }
    const board = boardArchive(route, key);
    if (board && ctx.rows[board]) {
      const own = ctx.rows[board];
      const g = new URL(route.request().url()).searchParams.getAll("g");
      // A railroad board also passes the pair the page before Step 4c asked by, on its own system's half.
      const half = g.length === 1 && /^railroad_/.test(board) && /^[0-9a-f]{16}-[0-9a-f]{16}$/.test(g[0])
        ? g[0].split("-")[board === "railroad_LIRR" ? 0 : 1] : null;
      if (g.length && half !== own && (g.length !== 1 || g[0] !== own)) {
        return json(route, { detail: STALE_BOARD[board] ?? STALE_BOARD.any }, 409,
          { "X-Static-Generations": `${board}=${own}`, "Cache-Control": "no-store" });
      }
    }
    const archives = board ? [board] : LIVE_ARCHIVES[key] ?? (key === "alerts" ? Object.keys(ctx.alertStamps) : null);
    const named = archives && rowStamps(archives, key === "alerts" ? ctx.alertStamps : ctx.rows);
    if (named && body && typeof body === "object" && !Array.isArray(body)) body = { ...body, static_generations: named };
    return json(route, body);
  };
  // A static endpoint, matched with or without the `?g=` a reload asks it by.
  const staticPath = (path) => new RegExp(`/api/${path}(\\?.*)?$`);

  await endpoint("**/api/buses", "buses", () => fx.buses());
  await endpoint("**/api/subways", "subways", () => fx.subways());
  await endpoint("**/api/railroads", "railroads", () => fx.railroads());
  await endpoint(staticPath("subway-stops"), "subwayStops", () => fx.subwayStops());
  await endpoint(staticPath("subway-routes"), "subwayRoutes", () => fx.subwayRoutes());
  await endpoint(staticPath("railroad-stops"), "railroadStops", () => fx.railroadStops());
  await endpoint(staticPath("railroad-routes"), "railroadRoutes", () => fx.railroadRoutes());
  await endpoint(staticPath("airtrain"), "airtrain", () => fx.airtrain());
  // "**/api/path" is end-anchored, so it cannot swallow path-stops/path-routes.
  await endpoint("**/api/path", "path", () => fx.path());
  await endpoint(staticPath("path-stops"), "pathStops", () => fx.pathStops());
  await endpoint(staticPath("path-routes"), "pathRoutes", () => fx.pathRoutes());
  await endpoint(new RegExp("/api/path-arrivals/[^?]+(\\?.*)?$"), "pathArrivals", () => fx.pathArrivals());
  // "**/api/ferry" is end-anchored, so it cannot swallow ferry-stops/-routes/-arrivals.
  await endpoint("**/api/ferry", "ferry", () => fx.ferry());
  await endpoint(staticPath("ferry-stops"), "ferryStops", () => fx.ferryStops());
  await endpoint(staticPath("ferry-routes"), "ferryRoutes", () => fx.ferryRoutes());
  await endpoint(new RegExp("/api/ferry-arrivals/[^?]+(\\?.*)?$"), "ferryArrivals", () => fx.ferryArrivals());
  // NJ Transit (15c). "**/api/njt-trains" is its own path, so unlike "**/api/path"
  // and "**/api/ferry" there is no bare prefix here that could swallow the others.
  await endpoint("**/api/njt-trains", "njt", () => fx.njt());
  await endpoint(staticPath("njt-stops"), "njtStops", () => fx.njtStops());
  await endpoint(staticPath("njt-routes"), "njtRoutes", () => fx.njtRoutes());
  await endpoint(new RegExp("/api/njt-arrivals/[^?]+(\\?.*)?$"), "njtArrivals", () => fx.njtArrivals());
  await endpoint("**/api/alerts", "alerts", () => fx.alerts());
  await endpoint(new RegExp("/api/subway-arrivals/[^?]+(\\?.*)?$"), "subwayArrivals", () => fx.subwayArrivals());
  // BY SYSTEM, because the URL names it (/api/railroad-arrivals/{system}/{stop}) and
  // the two railroads' boards now differ in more than their rows: LIRR dates every
  // prediction and Metro-North dates none, so an LIRR board handed the MNR body would
  // be an age-gated board full of undated rows, a world the backend never serves.
  await endpoint(new RegExp("/api/railroad-arrivals/[^?]+(\\?.*)?$"), "railroadArrivals", (route) =>
    new URL(route.request().url()).pathname.split("/")[3] === "LIRR"
      ? fx.railroadArrivalsLirr()
      : fx.railroadArrivals(),
  );
  await endpoint("**/api/bus-route/**", "busRoute", (route) => {
    // Echo the requested route id so the banner label and the drawn line agree
    // with whichever bus was clicked (the geometry itself is the same stub).
    const id = decodeURIComponent(new URL(route.request().url()).pathname.split("/").pop());
    return { ...fx.busRoute(), route: id };
  });

  return ctx;
}

// An override that returns an empty feed envelope stamped with a chosen fetched_at,
// used by the empty-feed grace test to walk the clock past FEED_STALE_AFTER_S.
const emptyFeedAt = (fetchedAt) => (route, fixtures) => json(route, fixtures.envelope([], fetchedAt));

/* A RESPONSE HELD UNTIL THE SPEC LETS IT GO. A spec that needs a fetch still in flight at a moment it
   chooses awaits `held` in its override and calls `release()` there; a real delay in the mock is real
   time racing the spec, which under load loses (the flake list's A7g row). One implementation, for
   every spec that holds a route response (announce A2l's gate and stations A1z2's were each written
   by hand before it). */
function latch() {
  let release;
  const held = new Promise((resolve) => {
    release = resolve;
  });
  return { held, release };
}

module.exports = { installMocks, json, emptyFeedAt, latch, STATIC_ARCHIVES, LIVE_ARCHIVES, SOURCE_KEYS };
