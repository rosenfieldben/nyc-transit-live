/* THE DE-FLAKE BRANCH: clock.js'S OWN SPEC.

   advance() and jump() replace every runFor and fastForward in this suite, so what they promise is
   pinned here, with literal numbers: the total is the request (a), no step reaches the fetch
   deadline while something is in flight (b), and between steps they wait on the page and not on
   the mock (c). See clock.js's header for why each of the three matters.

   K1d is the hazard itself, made deterministic: a poll whose response is HELD by a latch, so real
   time cannot rescue it, and one raw runFor across it. It reaches the deadline on every Playwright
   version, which is the point: the 1.65 row was never a property of 1.65, only the version on
   which the race stopped being won.

   WHERE THE HELPER STOPPED, NOT ONLY WHAT IT RETURNED. A helper that does not wait at all passes
   every read made after it returns, as long as the mock answers before the read: scratch copies with
   the settle between steps taken out, with the tracker ignored, with jump()'s settle after taken
   out, and with body reads uncounted each left the first version of K1a to K1f green, and the
   de-flake branch's adversarial round added the settle after advance()'s last step and the settles
   before either move. So K1c, K1e and K1g to K1j hold something in flight and wait for quiet()'s
   own record (clock.js) that the helper found the page busy at the instant that matters, on the
   thing held. A helper that moved on, or never looked, never makes that record, and the spec fails
   on the test's budget. K1l, K1m and K1n pin settleHolding(), the same reader for a spec that holds
   a fetch on purpose: what it refuses, and each arm of its "held" wait, fewer fetches out than it
   names and a held source not in flight (the fifth and sixth rounds found them unpinned).
   A count a spec WAITS on is the page's (the tracker's), never the mock's: a
   route handler runs when Playwright delivers the request, which nothing orders against a page-side
   wait. The mock's own counts (ctx.counts in K1a to K1c) are read only after a page-side wait has
   shown the response consumed, so its handler has run by then.

   K2a to K2h pin the boot order (tests/e2e/mock.js) the same way: by quiet()'s record of where its
   wait stopped and by what the page drew, never by the mock having answered alone: its counts (K2d,
   K2e) are read only after a page-side wait, as in K1, and only K2f and K2h, whose subject is the
   mock's own record, read that record (their own header, below). */
const { test, expect } = require("@playwright/test");
const { installMocks, json, latch, STATIC_ARCHIVES, SOURCE_KEYS } = require("./mock");
const fx = require("./fixtures/api");
const { advance, jump, settle, settleHolding, rawClock, freeze } = require("./clock");
const { expectState } = require("./state");

async function open(page, before) {
  const ctx = await installMocks(page);
  if (before) await before(ctx);
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await expectState(page, "every vehicle system loaded");
  await settle(page);
  return ctx;
}

const now = (page) => page.evaluate(() => Date.now());
const errors = (page) => page.evaluate(() => Object.values(sources).map((source) => source.error));
const tracker = (page) => page.evaluate(() => ({ ...window.__fetchTracker }));
/* WHERE THE HELPER STOPPED: wait until quiet()'s own record (clock.js) says a settle found the page
   busy with the clock at `at`, on `on` ("sources" for a flag, "fetches" for a tracked fetch, "held"
   for less out than a settleHolding() wants), with the clock still there and exactly `pending`
   fetches out. `afterSeq` asks for a record made after that many waits (so one left by the boot's
   settle at the same instant does not count), and
   `afterBodyRead` for one made after K1h's app began reading the held body. A function with
   arguments, not a string: Playwright evaluates a function predicate once, inside its own call, but
   re-evaluates a string with eval on every poll, which the app's CSP (no 'unsafe-eval') blocks. */
const helperStopped = (page, { at, on, pending, afterSeq = 0, afterBodyRead = false }) =>
  page.waitForFunction(
    (want) => {
      const tracker = window.__fetchTracker;
      const wait = tracker.lastWait;
      if (Date.now() !== want.at || tracker.pending !== want.pending) return false;
      if (wait === null || wait.at !== want.at || wait.on !== want.on || wait.seq <= want.afterSeq) return false;
      if (!want.afterBodyRead) return true;
      return window.__bodyGate.readingAfter !== undefined && wait.seq > window.__bodyGate.readingAfter;
    },
    { at, on, pending, afterSeq, afterBodyRead },
  );

/* THE CLOCK IS PUT JUST BEFORE THE TICK EACH SPEC IS ABOUT WITH jump(), which fires each due timer
   once and costs almost nothing, and only the stretch that matters is run frame by frame. Fake time
   run with runFor costs real time (every animation frame is a timer, and on 1.64.1 each one yields
   with a clamped setTimeout), and these specs add no budget of their own. */

test("K1a. advance() moves the clock by exactly the request, in steps below the deadline, its poll applied", async ({
  page,
}) => {
  let served = 0;
  const ctx = await open(page, (c) => {
    c.overrides.subways = (route, fixtures) => {
      served += 1;
      return json(route, fixtures.envelope(fixtures.subways().data, fixtures.FROZEN_S + served));
    };
  });
  const t0 = await now(page);
  const buses = ctx.counts.buses;
  const alerts = ctx.counts.alerts;
  const started = (await tracker(page)).started;

  const steps = await advance(page, 15_000);

  expect(steps, "fifteen one-second steps, none of them near the fifteen-second deadline").toEqual([
    1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000, 1_000,
  ]);
  expect((await now(page)) - t0, "the total is the request").toBe(15_000);
  expect(ctx.counts.buses - buses, "one poll, at +15 s").toBe(1);
  expect(ctx.counts.alerts - alerts, "no alerts poll before +60 s").toBe(0);
  expect((await tracker(page)).started - started, "the six sources' fetches, and nothing else").toBe(6);
  // ONE READ, NOT A POLL, and that is the claim: advance() returns after the poll it fired at
  // +15 s has been applied, so the page already holds the second response's fetched_at.
  expect(await page.evaluate(() => sources.subways.fetchedAt)).toBe(fx.FROZEN_S + 2);
  expect(await errors(page), "nothing reached its deadline").toEqual([null, null, null, null, null, null]);
});

test("K1b. jump() moves the clock by exactly the request and fires each due timer once, at its end", async ({ page }) => {
  const ctx = await open(page);
  const t0 = await now(page);
  const buses = ctx.counts.buses;
  const alerts = ctx.counts.alerts;
  const started = (await tracker(page)).started;

  await jump(page, 310_000);

  expect((await now(page)) - t0).toBe(310_000);
  expect(ctx.counts.buses - buses, "a jump fires the poll once, not twenty times").toBe(1);
  expect(ctx.counts.alerts - alerts, "and the alerts poll once").toBe(1);
  expect((await tracker(page)).started - started, "six sources and the alerts").toBe(7);
  expect((await tracker(page)).pending).toBe(0);
});

// A subways response that waits on the gate while one is set.
const heldSubways = (state) => (c) => {
  c.overrides.subways = async (route, fixtures) => {
    if (state.gate) await state.gate.held;
    return json(route, fixtures.subways());
  };
};

test("K1c. a poll held in flight stops advance() below its deadline, and the advance finishes once it lands", async ({
  page,
}) => {
  const held = { gate: null };
  const ctx = await open(page, heldSubways(held));
  await jump(page, 14_000);
  const subways = ctx.counts.subways;
  held.gate = latch();
  let finished = false;
  const moving = advance(page, 15_000).then(() => {
    finished = true;
  });

  // The +15 s poll fires at the end of the first step, and the clock stops there: the poll is
  // held at the instant it was made, its whole fifteen seconds still ahead of it.
  // Waited for as one state, not read in pieces: the other five sources of that poll land in real
  // time, and a one-shot read of the count while they are still out was this spec's own first race.
  // And the helper's own record that it stopped THERE, waiting on the flag: without it, a helper
  // that ran every step without settling passed this spec, because the clock passes +15 s on its
  // way to +29 s and the held poll's deadline (+30 s) is not reached either way.
  await helperStopped(page, { at: fx.FROZEN_MS + 15_000, on: "sources", pending: 1 });
  expect(await page.evaluate(() => sources.subways.inFlight), "the one fetch out is the held subways poll").toBe(true);
  expect(finished, "held at +15 s, the instant the poll fired; its deadline is +30 s").toBe(false);
  expect(await page.evaluate(() => sources.subways.error)).toBe(null);

  held.gate.release();
  await moving;
  expect(await now(page)).toBe(fx.FROZEN_MS + 29_000);
  expect(ctx.counts.subways - subways).toBe(1);
  expect(await errors(page), "the held poll landed rather than timing out").toEqual([null, null, null, null, null, null]);
});

test("K1d. the hazard, held still: one raw runFor across a held poll reaches its deadline", async ({ page }) => {
  const held = { gate: null };
  await open(page, heldSubways(held));
  await jump(page, 14_000);
  held.gate = latch();
  await rawClock(page, "K1d").runFor(16_000);
  expect(
    await page.evaluate(() => [Date.now(), sources.subways.inFlight, sources.subways.error]),
    "a raw runFor from +14 s fires the +15 s poll and runs on to its +30 s deadline",
  ).toEqual([fx.FROZEN_MS + 30_000, false, "timed out"]);
  held.gate.release();
});

test("K1e. the alerts poll, which has no flag of its own, still holds advance() until it lands", async ({ page }) => {
  const held = { gate: null };
  let withAlert = false;
  await open(page, (c) => {
    c.overrides.alerts = async (route, fixtures) => {
      if (held.gate) await held.gate.held;
      const body = fixtures.alerts();
      if (withAlert) {
        body.fetched_at = fixtures.FROZEN_S + 60;
        body.alerts = [
          {
            id: "k-1", system: "subway", header: "Reduced service systemwide", description: null,
            effect: "REDUCED_SERVICE", cause: "OTHER_CAUSE", routes: [], stops: [],
            starts_at: fixtures.FROZEN_S - 600, ends_at: null,
          },
        ];
      }
      return json(route, body);
    };
  });
  // To +56 s in one jump: the feed poll fires once there (and next at +71 s), the alerts poll is
  // still due at +60 s.
  await jump(page, 56_000);
  const started = (await tracker(page)).started;
  held.gate = latch();
  withAlert = true;
  let finished = false;
  const moving = advance(page, 15_000).then(() => {
    finished = true;
  });

  // The +60 s alerts poll fires with no feed poll beside it (the jump moved that to +71 s), so every
  // source flag is down: a wait on sources[*].inFlight alone would take the next step.
  // The helper's record says it stopped at +60 s on a tracked fetch, which is the only thing busy.
  await helperStopped(page, { at: fx.FROZEN_MS + 60_000, on: "fetches", pending: 1 });
  expect(await page.evaluate(() => Object.values(sources).some((source) => source.inFlight))).toBe(false);
  expect(finished).toBe(false);
  expect((await tracker(page)).started - started, "the alerts poll fired once, at +60 s, and nothing else").toBe(1);

  held.gate.release();
  await moving;
  expect(await now(page)).toBe(fx.FROZEN_MS + 71_000);
  expect(await page.evaluate(() => alertsFetchedAt), "applied when advance() returns, read once").toBe(fx.FROZEN_S + 60);
  await expect(page.locator("#alert-banner")).toContainText("Reduced service systemwide");
});

test("K1g. jump() waits at its end for the poll it fired, and returns once that poll is applied", async ({ page }) => {
  let served = 0;
  const held = { gate: null };
  await open(page, (c) => {
    c.overrides.subways = async (route, fixtures) => {
      served += 1;
      if (held.gate) await held.gate.held;
      return json(route, fixtures.envelope(fixtures.subways().data, fixtures.FROZEN_S + served));
    };
  });
  held.gate = latch();
  let finished = false;
  const jumping = jump(page, 15_000).then(() => {
    finished = true;
  });

  // The jump fires the +15 s poll at its end and the subways response is held: jump() must be found
  // waiting there, on the flag, before it may return.
  await helperStopped(page, { at: fx.FROZEN_MS + 15_000, on: "sources", pending: 1 });
  expect(await page.evaluate(() => sources.subways.inFlight), "the one fetch out is the held subways poll").toBe(true);
  expect(finished, "held at +15 s, where the jump ended").toBe(false);

  held.gate.release();
  await jumping;
  expect(await page.evaluate(() => sources.subways.fetchedAt), "applied when jump() returns, read once").toBe(
    fx.FROZEN_S + 2,
  );
  expect(await errors(page)).toEqual([null, null, null, null, null, null]);
});

test("K1h. a response whose body the app is still reading holds advance(), on the alerts poll", async ({ page }) => {
  await open(page);
  await jump(page, 56_000);
  // The alerts BODY is held in the page: the response has arrived and loadAlerts's res.json() has
  // not settled. `readingAfter` is how many waits the helper had recorded when the app began to read.
  await page.evaluate(() => {
    const read = Response.prototype.json;
    const gate = {};
    gate.held = new Promise((resolve) => {
      gate.release = resolve;
    });
    window.__bodyGate = gate;
    Response.prototype.json = function json() {
      if (!this.url.endsWith("/api/alerts")) return read.call(this);
      gate.readingAfter = window.__fetchTracker.waits;
      return gate.held.then(() => read.call(this));
    };
  });
  const started = (await tracker(page)).started;
  let finished = false;
  const moving = advance(page, 15_000).then(() => {
    finished = true;
  });

  // A wait recorded after the app began reading, at +60 s, on a tracked fetch: the read itself.
  await helperStopped(page, { at: fx.FROZEN_MS + 60_000, on: "fetches", pending: 1, afterBodyRead: true });
  expect(finished, "held at +60 s while the body is read").toBe(false);
  expect((await tracker(page)).started - started, "the alerts poll fired once, at +60 s, and nothing else").toBe(1);

  await page.evaluate(() => window.__bodyGate.release());
  await moving;
  expect(await now(page)).toBe(fx.FROZEN_MS + 71_000);
});

test("K1i. advance() and jump() each wait for what is already in flight before they move the clock", async ({ page }) => {
  const held = { gate: null };
  await open(page, (c) => {
    c.overrides.alerts = async (route, fixtures) => {
      if (held.gate) await held.gate.held;
      return json(route, fixtures.alerts());
    };
  });
  const moves = [
    ["advance", (p) => advance(p, 1_000), 1_000],
    ["jump", (p) => jump(p, 310_000), 310_000],
  ];
  for (const [name, move, by] of moves) {
    const t0 = await now(page);
    const seq = (await tracker(page)).waits;
    held.gate = latch();
    // A flagless fetch out before the move is asked for: loadAlerts() calls fetch before its first
    // await, so it is in flight when this evaluate returns.
    await page.evaluate(() => {
      loadAlerts();
    });
    let finished = false;
    const moving = move(page).then(() => {
      finished = true;
    });
    // Found waiting with the clock where it was: a move that ran first would make its record later.
    await helperStopped(page, { at: t0, on: "fetches", pending: 1, afterSeq: seq });
    expect(finished, `${name}() has not moved the clock while the alerts fetch is out`).toBe(false);
    held.gate.release();
    await moving;
    expect((await now(page)) - t0, `${name}() then moves by exactly the request`).toBe(by);
  }
});

test("K1j. advance() waits after its last step for the poll that step fired", async ({ page }) => {
  let served = 0;
  const held = { gate: null };
  await open(page, (c) => {
    c.overrides.subways = async (route, fixtures) => {
      served += 1;
      if (held.gate) await held.gate.held;
      return json(route, fixtures.envelope(fixtures.subways().data, fixtures.FROZEN_S + served));
    };
  });
  await jump(page, 14_000);
  held.gate = latch();
  let finished = false;
  // One step, from +14 s to +15 s: the poll fires at the end of the last step there is.
  const moving = advance(page, 1_000).then(() => {
    finished = true;
  });
  await helperStopped(page, { at: fx.FROZEN_MS + 15_000, on: "sources", pending: 1 });
  expect(finished, "held at +15 s, after the last step").toBe(false);

  held.gate.release();
  await moving;
  expect(await page.evaluate(() => sources.subways.fetchedAt), "applied when advance() returns, read once").toBe(
    fx.FROZEN_S + 2,
  );
});

test("K1k. a body read through bytes() or through a clone holds the tracker as json()'s does", async ({ page }) => {
  // The app reads every body with json() today, and the node tier fails if its source starts reading
  // one any way it can recognise that BODY_READS does not cover; this pins that the two readers the
  // second round found uncounted, bytes() and a clone's, are counted now: pending while the read is
  // out, released when it lands.
  await open(page);
  const seen = await page.evaluate(async () => {
    const tracker = window.__fetchTracker;
    const a = await fetch("/api/alerts");
    const viaBytes = a.bytes();
    const bytes = tracker.pending;
    await viaBytes;
    const bytesDone = tracker.pending;
    const b = await fetch("/api/alerts");
    const viaClone = b.clone().json();
    const clone = tracker.pending;
    await viaClone;
    return { bytes, bytesDone, clone, cloneDone: tracker.pending };
  });
  expect(seen).toEqual({ bytes: 1, bytesDone: 0, clone: 1, cloneDone: 0 });
});

test("K1l. settleHolding() refuses, at once and by name, a held state it could never see", async ({ page }) => {
  // A misspelt source is never in flight, so a wait for it could only end on the test's budget (the
  // fourth round's refusal); and two held sources are two fetches out at least (the third round's).
  await open(page);
  await expect(settleHolding(page, { sources: ["bus"], fetches: 1 })).rejects.toThrow(/"bus" is not a source/);
  await expect(settleHolding(page, { sources: ["buses", "subways"], fetches: 1 })).rejects.toThrow(
    /can never be reached/,
  );
});

test("K1m. settleHolding() waits, by the tracker alone, for the fetch it is told is held", async ({ page }) => {
  // Smoke 5's premise is settleHolding(page, { fetches: 1 }) with no source held, so only the
  // tracker's count can make that wait, and quiet() records it as "held". With nothing out it must
  // not return; once one tracked fetch is out (held on a latch, so real time cannot end it) it must.
  const held = { gate: null };
  await open(page, heldSubways(held));
  const at = await now(page);
  const before = (await tracker(page)).waits;
  held.gate = latch();
  let done = false;
  const waiting = settleHolding(page, { fetches: 1 }).then(() => {
    done = true;
  });
  await helperStopped(page, { at, on: "held", pending: 0, afterSeq: before });
  expect(done, "nothing is out yet, so the wait has not ended").toBe(false);

  await page.evaluate(() => {
    window.__k1m = fetch("/api/subways").then((res) => res.json());
  });
  await waiting;
  expect((await tracker(page)).pending, "it ended with exactly the one fetch out").toBe(1);
  held.gate.release();
  await page.evaluate(() => window.__k1m);
  await settle(page);
});

test("K1n. settleHolding() waits for a held source to be in flight, whatever the count says", async ({ page }) => {
  // The other arm of "held": a source named as held that is not in flight. With one tracked fetch
  // out under no source's flag (a page fetch held on a latch), the count alone says quiet, so only
  // this arm keeps the wait going; once that fetch is over and the app's own subway poll is out
  // (held too), it must end.
  const held = { gate: null };
  const ctx = await open(page, heldSubways(held));
  held.gate = latch();
  const alerts = latch();
  ctx.overrides.alerts = async (route, fixtures) => {
    await alerts.held;
    return json(route, fixtures.alerts());
  };
  await page.evaluate(() => {
    window.__k1n = fetch("/api/alerts").then((res) => res.json());
  });
  const at = await now(page);
  const before = (await tracker(page)).waits;
  let done = false;
  const waiting = settleHolding(page, { sources: ["subways"], fetches: 1 }).then(() => {
    done = true;
  });
  await helperStopped(page, { at, on: "held", pending: 1, afterSeq: before });
  expect(done, "one fetch is out, but not the held source's, so the wait has not ended").toBe(false);

  alerts.release();
  await page.evaluate(() => window.__k1n);
  await page.evaluate(() => {
    refreshSource(sources.subways);
  });
  await waiting;
  expect(await page.evaluate(() => sources.subways.inFlight), "it ended with the held source in flight").toBe(true);
  expect((await tracker(page)).pending, "and its fetch the one out").toBe(1);
  held.gate.release();
  await settle(page);
});

test("K1f. settle() refuses a page the tracker was never installed on, rather than waiting on nothing", async ({ page }) => {
  const blank = await page.context().newPage();
  await expect(settle(blank)).rejects.toThrow(/the fetch tracker is not installed on this page/);
  await blank.close();
});

/* THE BOOT ORDER (tests/e2e/mock.js): A SOURCE'S FIRST ANSWER IN A DOCUMENT IS DELIVERED ONLY WHEN THE
   PAGE HAS NOTHING ELSE IN FLIGHT, through settleSources() (clock.js), quiet()'s third want. Pinned as
   advance() and settleHolding() are, by where it waited and by what the page drew, never by the mock
   having answered.

   Each spec that says "the order held" first waits for quiet()'s own record of a boot-order wait that
   found the page busy on a tracked fetch, with every source in flight: a mock that never waited makes
   no such record, and one that released early has sources out of flight. The marks are compared with
   a default boot's, drawn in a context of its own, so "the same" is measured against the page and not
   against a literal; and so that two pages that are equally wrong cannot pass, the default boot's PATH
   trains are held to their route's colour, K2e holds a PATH train drawn after its table to it too, and
   K2c and K2d pin the fallback itself. */

const STATIC_KEYS = Object.keys(STATIC_ARCHIVES);
// Every vehicle registry, the six "every vehicle system loaded" asks (tests/e2e/state.js).
const drawnVehicles = (page) =>
  page.evaluate(() =>
    [buses, trains, railroads, pathTrainRecords, ferryBoatRecords, njtTrainRecords].reduce((n, registry) => n + registry.size, 0),
  );
// Every marker icon on the map, as a rider's page carries it: class, accessible name and markup.
const marks = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll(".leaflet-marker-icon")]
      .map((el) => ({
        cls: [...el.classList].filter((c) => c !== "leaflet-zoom-animated").sort().join(" "),
        name: el.getAttribute("aria-label"),
        html: el.innerHTML,
      }))
      .sort((a, b) => `${a.cls}|${a.name}|${a.html}`.localeCompare(`${b.cls}|${b.name}|${b.html}`)),
  );
// The default boot's marks, in a browser context of its own (its own clock, its own mock).
async function defaultMarks(browser) {
  const context = await browser.newContext();
  const page = await context.newPage();
  await open(page);
  const read = await marks(page);
  const fills = await pathFills(page);
  await context.close();
  expect(read.length, "the default boot drew too few markers for anything below to be compared").toBeGreaterThan(10);
  expect(fills.length > 0 && fills.every((fill) => fill !== PATH_FALLBACK), "the default boot draws PATH in its route's colour").toBe(true);
  return read;
}
// Every static table's answer waits on `gate` (the fixtures name each table as the mock's keys do).
const holdStatics = (ctx, gate) => {
  for (const key of STATIC_KEYS) {
    ctx.overrides[key] = async (route, fixtures) => {
      await gate.held;
      return json(route, fixtures[key]());
    };
  }
};
// quiet()'s record of a boot-order wait finding the page busy on a tracked fetch, every source out.
const orderFoundBusy = (page, afterSeq = 0) =>
  page.waitForFunction(
    (seq) => {
      const wait = window.__fetchTracker.lastWait;
      return (
        typeof sources !== "undefined" &&
        Object.values(sources).every((source) => source.inFlight) &&
        wait !== null && typeof wait.order === "string" && wait.on === "fetches" && wait.seq > seq
      );
    },
    afterSeq,
  );
const PATH_FALLBACK = "rgb(84, 110, 122)"; // #546e7a, PATH_FALLBACK_COLOR (frontend/systems/path.js)
// Each PATH diamond's drawn fill, computed, as families.spec.js D4a reads it.
const pathFills = (page) =>
  page.evaluate(() =>
    [...pathTrainRecords.values()].map((record) => getComputedStyle(record.marker.getElement().querySelector("svg path")).fill),
  );

// A boot whose tables wait on `gate`: open()'s three steps, with no wait for the vehicles, which the
// order keeps out while the tables are.
async function bootHeld(page, gate, before) {
  const ctx = await installMocks(page);
  holdStatics(ctx, gate);
  if (before) await before(ctx);
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  return ctx;
}
// The order holding: its record, and nothing drawn. Then the tables land, and the page draws what the
// default boot drew. Nothing here reads the mock's own record (ctx.counts, ctx.order): which requests have
// reached its handlers by a page-side moment is not ordered against the page (the de-flake rule), and a
// first draft that read ctx.counts here failed whenever a table's handler was slow to start.
async function heldThenReleased(page, gate, reference, afterSeq) {
  await orderFoundBusy(page, afterSeq);
  expect(await drawnVehicles(page), "no vehicle is drawn while the tables are out").toBe(0);
  gate.release();
  await expectState(page, "every vehicle system loaded");
  await settle(page);
  expect(await marks(page), "every mark is the default boot's").toEqual(reference);
}

test("K2a. with every table held, no vehicle is drawn until they land, and then every mark is the default boot's", async ({
  page,
  browser,
}) => {
  const reference = await defaultMarks(browser);
  const gate = latch();
  await bootHeld(page, gate);
  await heldThenReleased(page, gate, reference, 0);
});

test("K2b. a reload starts a new order: the same, in the reloaded document", async ({ page, browser }) => {
  const reference = await defaultMarks(browser);
  const ctx = await open(page);
  expect(await marks(page), "the first document, unheld").toEqual(reference);
  const gate = latch();
  holdStatics(ctx, gate);
  await page.reload();
  // The reloaded document's tracker is a new one, so any boot-order record it holds is this document's.
  await heldThenReleased(page, gate, reference, 0);
});

test("K2c. with the switch set, a held routes table leaves that system drawn in the fallback while it is out", async ({
  page,
}) => {
  const gate = latch();
  const ctx = await installMocks(page);
  // THE SWITCH, which is this spec's subject: PATH's routes are held out at boot on purpose, and under
  // the order the PATH rows would wait on them for ever.
  ctx.bootOrder = false;
  ctx.overrides.pathRoutes = async (route, fixtures) => {
    await gate.held;
    return json(route, fixtures.pathRoutes());
  };
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await expectState(page, "every vehicle system loaded");
  expect(await page.evaluate(() => staticTables.get("pathRoutes").loaded), "the PATH table is still out").toBe(false);
  const fills = await pathFills(page);
  expect(fills.length, "PATH trains drawn").toBeGreaterThan(0);
  expect(fills, "each in the fallback, its table out").toEqual(fills.map(() => PATH_FALLBACK));
  gate.release();
  await settle(page);
});

test("K2d. a table that answers 503 at boot does not hold the rows: they land with it out", async ({ page }) => {
  const ctx = await installMocks(page);
  ctx.overrides.pathRoutes = (route) => json(route, { detail: "warming" }, 503);
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await expectState(page, "every vehicle system loaded");
  await settle(page);
  expect(ctx.counts.pathRoutes, "one attempt, its retry asleep under the paused clock").toBe(1);
  expect(await page.evaluate(() => staticTables.get("pathRoutes").loaded), "the PATH table is out").toBe(false);
  const fills = await pathFills(page);
  expect(fills.length, "PATH trains drawn").toBeGreaterThan(0);
  expect(fills, "in the fallback, the table out").toEqual(fills.map(() => PATH_FALLBACK));
});

test("K2e. the order waits for the page to read a table, not for the mock to answer it", async ({ page }) => {
  // The PATH routes' answer is fulfilled at once and its BODY held in the page, as K1h holds the
  // alerts': a wait on the mock's fulfilment would let the rows go here.
  const ctx = await installMocks(page);
  await page.addInitScript(() => {
    const read = Response.prototype.json;
    const gate = {};
    gate.held = new Promise((resolve) => {
      gate.release = resolve;
    });
    window.__bodyGate = gate;
    Response.prototype.json = function json() {
      if (!new URL(this.url).pathname.endsWith("/api/path-routes")) return read.call(this);
      gate.readingAfter = window.__fetchTracker.waits;
      return gate.held.then(() => read.call(this));
    };
  });
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  // A boot-order record made after the app began reading the held body.
  await page.waitForFunction(() => window.__bodyGate.readingAfter !== undefined);
  await orderFoundBusy(page, await page.evaluate(() => window.__bodyGate.readingAfter));
  expect(ctx.counts.pathRoutes, "the mock has answered the table").toBe(1);
  expect(await drawnVehicles(page), "and no vehicle is drawn while the page reads it").toBe(0);
  await page.evaluate(() => window.__bodyGate.release());
  await expectState(page, "every vehicle system loaded");
  await settle(page);
  const fills = await pathFills(page);
  expect(fills.length).toBeGreaterThan(0);
  expect(fills.filter((fill) => fill === PATH_FALLBACK), "PATH drawn after its table: no fallback").toEqual([]);
});

/* A PAGE CLOSED WITH THE ORDER HOLDING: the railroad routes' answer on a latch, so every source's first
   answer waits, and the page's context closed (with `reason`, as the runner closes it) with the wait still
   out. Returns what mock.js wrote to stderr then, and the source whose request started the wait. */
async function closedWithTheOrderHolding(browser, reason) {
  const context = await browser.newContext();
  const page = await context.newPage();
  const gate = latch();
  const ctx = await installMocks(page);
  ctx.overrides.railroadRoutes = async (route, fixtures) => {
    await gate.held;
    return json(route, fixtures.railroadRoutes());
  };
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await orderFoundBusy(page);
  // The held table's request has reached its handler: the mock's own record, which is what the report
  // reads, and so what this waits on (the page's record cannot say it).
  await expect.poll(() => ctx.order.unanswered.railroadRoutes, { message: "the held table's request reached the mock" }).toBe(1);
  const waited = await page.evaluate(() => window.__fetchTracker.lastWait.order);
  const written = [];
  const write = process.stderr.write;
  process.stderr.write = function capture(chunk, ...rest) {
    if (String(chunk).startsWith("mock.js:")) {
      written.push(String(chunk));
      return true;
    }
    return write.call(this, chunk, ...rest);
  };
  try {
    await context.close(reason === undefined ? undefined : { reason });
    // Every source's handler has returned, so the wait has rejected and its catch has run.
    await expect.poll(() => SOURCE_KEYS.filter((key) => ctx.order.unanswered[key])).toEqual([]);
  } finally {
    process.stderr.write = write;
  }
  gate.release();
  return { written, waited };
}

test("K2f. a page that closes with the order holding says which answers it held and what was not answered", async ({
  browser,
}) => {
  // How a spec that holds a table out at boot WITHOUT the switch fails: its boot's wait fails (a witness's
  // own timeout, so the test FAILS) or runs to the test's budget (it TIMES OUT), and the closing page writes
  // this to the test's stderr. Four closes: with no reason (Playwright's own "has been closed"); with the
  // runner's reason for a test that timed out (its own words; the page reads closed by then, the arm that
  // keeps the report); with the runner's reason for a test that ended, "Test ended.", in a test whose status
  // is "failed", which reports; and the same in a test whose status is still "passed", which writes
  // nothing, so a green run carries no report of a failure that is not there.
  for (const reason of [undefined, "Test timeout of 30000ms exceeded."]) {
    const { written, waited } = await closedWithTheOrderHolding(browser, reason);
    expect(written.length, `one report (${reason || "no reason"})`).toBe(1);
    expect(SOURCE_KEYS, "the record names a source").toContain(waited);
    expect(written[0], "names the answer whose wait the page recorded").toMatch(new RegExp(`the first answer of [^.]*\\b${waited}\\b[^.]* still held by the boot order`));
    // Among what it had not answered: any other request still out at the close is listed too (a held
    // measurement's table in its delay was, the first time this ran under one).
    expect(written[0], "names the request it waited on").toMatch(/Requests this mock had not answered then: [^.]*\brailroadRoutes \(1\)/);
    expect(written[0]).toContain("ctx.bootOrder = false");
  }
  // A FAILED test's end, the common case (a witness gives up after its own five seconds): the runner's
  // status is set here for the one close and put back, so an expect below still fails this test.
  const info = test.info();
  info.status = "failed";
  let failed;
  try {
    failed = await closedWithTheOrderHolding(browser, "Test ended.");
  } finally {
    info.status = "passed";
  }
  expect(failed.written.length, "the end of a failed test reports").toBe(1);
  expect(failed.written[0]).toMatch(/Requests this mock had not answered then: [^.]*\brailroadRoutes \(1\)/);
  const passed = await closedWithTheOrderHolding(browser, "Test ended.");
  expect(passed.written, "the end of a passing test writes no report").toEqual([]);
});

test("K2g. the boot's first answers go together: one whose apply starts a held fetch does not hold the rest", async ({
  page,
}) => {
  // Reload R2r's boot: every archive stamped A, NJ Transit's tables on B and its rows on A, so NJ
  // Transit's first answer starts a reload of its stops at A's `g`, held here. The buses' first request
  // is kept short of the mock (a route registered after installMocks runs first, and hands the request
  // on with fallback()) until that reload is out. One wait per document has already ended by then, so
  // the buses' first answer goes at once; a wait of its own would wait on the held reload for ever.
  const reload = latch();
  const busGate = latch();
  const ctx = await installMocks(page);
  for (const archive of new Set(Object.values(STATIC_ARCHIVES).flat())) {
    ctx.stamps[archive] = "a1a1a1a1a1a1a1a1";
    ctx.rows[archive] = "a1a1a1a1a1a1a1a1";
  }
  ctx.stamps.njt = "b2b2b2b2b2b2b2b2";
  ctx.rowsTables.njtStops = async (route, fixtures) => {
    await reload.held;
    return fixtures.njtStops();
  };
  await page.route("**/api/buses", async (route) => {
    await busGate.held;
    return route.fallback();
  });
  await freeze(page, fx.FROZEN_MS);
  await page.goto("/");
  await page.waitForFunction(() => njtTrainRecords.size > 0);
  // NJ Transit applied, its reload out, and the buses' request the one source still out.
  await settleHolding(page, { sources: ["buses"], fetches: 2 });
  busGate.release();
  await page.waitForFunction(() => buses.size > 0);
  reload.release();
  await settle(page);
  await expectState(page, "every vehicle system loaded");
});

test("K2h. a same-document navigation (the skip link) starts no new order, and a reload does", async ({ page }) => {
  // The app's one same-document navigation is its skip link's fragment (stations A1a and mobile A6h press
  // it). It commits with no request, and Playwright reports it as a framenavigated all the same; counted
  // as a new document, it would hold the next poll's answers as first answers. The mock's own record is
  // this test's subject, read after the page's URL shows the navigation landed.
  const ctx = await open(page);
  const first = ctx.order.document;
  await page.locator('a[href="#stations-panel"]').press("Enter");
  await page.waitForURL(/#stations-panel$/);
  expect(ctx.order.document, "a fragment is the same document").toBe(first);
  await page.reload();
  await expectState(page, "every vehicle system loaded");
  expect(ctx.order.document, "a reload is a new one").toBe(first + 1);
});
