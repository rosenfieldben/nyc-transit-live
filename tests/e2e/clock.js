/* THE DE-FLAKE BRANCH: ONE PLACE THAT MOVES THE PAGE'S CLOCK.
   ==========================================================================

   WHAT BROKE, measured on Playwright 1.65.1 (the flake list in
   docs/reviews/map-redesign-rounds.md, "Playwright 1.65's clock against the page's fifteen-second
   fetch deadline"). Every poll the app makes is bounded by AbortSignal.timeout(FETCH_DEADLINE_MS),
   fifteen seconds, and the page's clock fakes that timer like any other. A single long
   page.clock.runFor fires a poll and keeps going, so it reaches that poll's deadline inside the same
   call. Whether the mocked response has landed by then is a race against REAL time: 1.64.1 yields
   between timers with a clamped setTimeout and usually loses nothing, 1.65.1 yields with postTask
   and runs thirty fake seconds in a fraction of one real second, so the deadline wins and the page
   reads "buses: timed out; trains: timed out". The shape was never 1.65's: a long runFor under
   enough load is the same race on 1.64.1.

   SO NO SPEC MOVES THE CLOCK ITSELF. advance() is runFor and jump() is fastForward, with three
   properties the raw calls do not have, each pinned by clock.spec.js:

     (a) THE TOTAL IS THE REQUEST, EXACTLY. advance(page, 31_000) moves Date.now by 31000 and fires
         every timer a runFor(31_000) would have fired.
     (b) IT NEVER ADVANCES FETCH_DEADLINE_MS OR MORE WHILE A FETCH IS IN FLIGHT. It settles before
         it starts, and advances in steps of STEP_MS, far below the deadline (the coupling test
         in tests/clockdiscipline.test.js holds the two apart), settling between steps. A fetch
         started inside a step therefore ends that step with its deadline still ahead of it, and is
         settled before the next step begins.
     (c) BETWEEN STEPS IT WAITS ON THE PAGE, NEVER ON THE MOCK. "The mock has answered" is what
         smoke 21 and C2c2 raced: a fulfilled route says nothing about whether the page has applied
         what it received. settle() waits for two things in the page.
           - sources[*].inFlight, the app's own flag (frontend/map.js). refreshSource sets it in
             the timer callback that fires the poll, before its first await, and clears it in a
             `finally` after apply(); refreshAll's tail runs in the same microtask checkpoint as the
             last source's finally. So a page task that reads every flag false runs after every
             fired poll has been applied and the tail has painted.
           - THE ALERTS POLL'S OWN ANSWER, because loadAlerts has no flag and the app may not
             change. It runs on its own sixty-second interval and swallows failure, so nothing in
             the app distinguishes "in flight" from "failed" from "never fired". The tracker below
             gives it one, and gives the same to every other fetch the page makes (the arrivals
             boards that refreshAll's tail starts, a bus route, a static loader's retry), because
             each of those has the same fifteen-second deadline and none of them has a flag either.

   THE TRACKER is an init script that wraps window.fetch. A fetch is pending from the call until its
   promise settles, and, when the code that awaited it starts reading the body (json, text, ...) in
   its continuation, until that read settles too. Both of the tracker's handlers are registered on a
   promise BEFORE the app's own await is, so they run first in the same microtask checkpoint, and the
   app's continuation (its apply, its `return false` into retryUntil's next sleep) runs before any
   page task can observe the count. So `pending === 0` means: every fetch the page started through
   window.fetch has been answered, and its body read by any of BODY_READS (a clone's too), by the code
   that started it. tests/clockdiscipline.test.js fails if the app's source reads a body any other
   way it can recognise (a stream's getReader, a reader called through .call, a Response the app
   builds itself; the test names what a source scan cannot see), because then this count would say
   "consumed" too early. It is not the mock's view of anything.

   A FETCH A TEST HOLDS ON PURPOSE is either a latch (tests/e2e/mock.js), which the tracker counts,
   so settle() would wait on it for ever; or a deck, a spec's own wrapper of window.fetch that answers
   a call without passing it on (stations.spec.js A1u's, busroute.spec.js A7i's), which the tracker
   never sees, so settle() would return over it and advance() would move the clock past it. Only A7i
   moves the clock while its deck holds a call (100 ms), which the call survives: a deck ignores the
   abort signal, and no deadline is that near. A test that NEEDS a fetch to stay in flight across a
   clock move, or to reach its deadline, is exactly the case this helper exists to forbid by default.
   Those calls use rawClock(page, id), and RAW_CLOCK below is the allowlist: one entry per id, each with
   the reason the call must bypass the helper. tests/clockdiscipline.test.js fails on any other
   runFor or fastForward in tests/e2e, and on any entry nothing uses.

   NO REQUIRES. tests/clockdiscipline.test.js loads this file into the node tier, which may ask for
   nothing but node builtins (tests/nodetier.test.js). */

/* ONE SECOND, WHICH IS FAR BELOW THE DEADLINE, AND THE REASON IS (c) MORE THAN (b).

   Any step under the app's FETCH_DEADLINE_MS (15000, frontend/helpers.js; the coupling test asserts
   both literals and the inequality) gives (b). What the size decides is WHEN a poll is applied. The
   page applies a response whenever it lands, and on a step that ends at a settle a response still out
   at the step's end is applied there: with fourteen-second steps, a poll fired a second into a step
   could be applied thirteen fake seconds after it fired, which is not the page the specs were written
   against (on 1.64.1 the clock yields real time between frames, so a mocked response usually lands a
   short fake interval after its poll). The app's timers all run on whole seconds from its boot (the
   fifteen-second poll, the sixty-second alerts poll, the one-second ticks), so a one-second step that
   starts on a whole second, as nearly every advance in the suite does, ends exactly where each of them
   fires: the clock stops at the instant a poll fires, the response lands, and only then does time move
   on. Such a poll is applied at the moment it was made, on either Playwright version; one fired inside
   a step that started off the grid is applied within the second. The cost is one cheap page check
   per fake second. */
const STEP_MS = 1_000;

/* The body readers a Response offers that the tracker counts. One list, handed to the page as the init
   script's argument, so the page and the node pin read the same names. */
const BODY_READS = ["json", "text", "arrayBuffer", "blob", "formData", "bytes"];

/* Installed by installMocks (tests/e2e/mock.js), which every hermetic page in the suite goes
   through before its first navigation. Idempotent, so a second installMocks cannot double-count. */
function trackFetches(READS) {
  if (window.__fetchTracker) return;
  // waits and lastWait are quiet()'s, below: how many times a settle found the page busy, and the
  // last such time, so clock.spec.js can see WHERE the helper waited and not only that it returned.
  const tracker = { pending: 0, started: 0, waits: 0, lastWait: null };
  Object.defineProperty(window, "__fetchTracker", { value: tracker });
  const nativeFetch = window.fetch;
  const done = () => {
    tracker.pending -= 1;
  };
  // A body read is pending from the call until it settles, on this response and on any clone of it.
  const track = (response) => {
    for (const name of READS) {
      const read = response[name];
      if (typeof read !== "function") continue;
      response[name] = function () {
        const body = read.call(response);
        tracker.pending += 1;
        body.then(done, done);
        return body;
      };
    }
    const clone = response.clone;
    if (typeof clone === "function") response.clone = () => track(clone.call(response));
    return response;
  };
  window.fetch = function fetch(input, init) {
    const answer = nativeFetch.call(window, input, init);
    tracker.started += 1;
    tracker.pending += 1;
    answer.then((response) => {
      // Wrapped on THIS response, here, because this handler runs before the continuation that will
      // read it.
      track(response);
      done();
    }, done);
    return answer;
  };
}

async function instrument(page) {
  await page.addInitScript(trackFetches, BODY_READS);
}

/* Evaluated in the page. Throws (and so fails the wait with this message) on a page the tracker
   was never installed on, rather than waiting on a count that cannot move.
   EACH "NOT YET" IS RECORDED, with the page's time and which of the three it waited on: "sources"
   (a source's flag up that is not held), "fetches" (more tracked fetches out than wanted), or "held"
   (less out than a settleHolding() wants: a held source not in flight, or fewer fetches out than it
   names). Recorded because a helper that never waits passes every check made after it returns:
   scratch copies that took out a settle (before, between or after the steps, or after a jump), the
   tracker, or the body-read count each left the first K1a to K1f green, until K1c, K1e and K1g to
   K1j asked where the helper had stopped; K1m and K1n ask the same of settleHolding()'s "held"
   wait, one arm each (the fifth and sixth rounds found them unpinned). The record is the helper's, not the app's, and nothing in the app
   reads it. */
function quiet(held) {
  // `held` names what a spec holds on purpose (settleHolding, below): sources that must be in flight
  // and a number of tracked fetches that must be out. Quiet is then "exactly that is out, and
  // nothing else". settle() passes nothing, which is everything idle and no fetch out.
  // settleSources() (below, mock.js's boot order) passes { order: "<source key>" }: any source may be
  // out, none must be, and every tracked fetch out is a source's. The key does not change the
  // condition: it is checked as a source and written into the record.
  const want = held || { sources: [], fetches: 0 };
  const tracker = window.__fetchTracker;
  if (!tracker) {
    throw new Error(
      "the fetch tracker is not installed on this page: boot it through installMocks " +
        "(tests/e2e/mock.js) before page.goto, or clock.js cannot see what is in flight",
    );
  }
  if (typeof sources === "undefined") return false;
  // A held name that is no source's could never be out, so the wait could never end: refused here,
  // which fails the wait at once with this message (a misspelt "bus", the fourth round).
  const order = typeof want.order === "string";
  for (const name of order ? [want.order] : want.sources) {
    if (!Object.prototype.hasOwnProperty.call(sources, name)) {
      throw new Error(`clock.js: ${order ? "settleSources" : "settleHolding"}: "${name}" is not a source (${Object.keys(sources).join(", ")})`);
    }
  }
  const out = Object.keys(sources).filter((name) => sources[name].inFlight);
  // The boot order's want, in the same terms: every source allowed out, none required, and as many
  // fetches out as there are sources out, which is every fetch out being a source's (an in-flight
  // source is exactly one tracked fetch out, its request or its body's read, at any task boundary).
  const allowed = order ? Object.keys(sources) : want.sources;
  const required = order ? [] : want.sources;
  const fetches = order ? out.length : want.fetches;
  // "sources" and "fetches" are more out than wanted; "held" is less out than a settleHolding wants
  // (a held fetch not started yet, or already over). Each is recorded in the page's
  // window.__fetchTracker.lastWait, where clock.spec.js reads all three (K1c, K1e, K1g to K1j, K1m, K1n)
  // and anyone debugging a wait that never ends can; the test's own timeout message does not carry it.
  // A boot-order wait's record names the source whose first answer it holds (`order`), K2e's read.
  const busy = out.some((name) => !allowed.includes(name))
    ? "sources"
    : tracker.pending > fetches
      ? "fetches"
      : required.some((name) => !out.includes(name)) || (!order && tracker.pending < fetches)
        ? "held"
        : null;
  if (busy) {
    tracker.waits += 1;
    tracker.lastWait = { at: Date.now(), on: busy, seq: tracker.waits };
    if (order) tracker.lastWait.order = want.order;
  }
  return busy === null;
}

// Wait until the page has nothing in flight. No timeout of its own: it is bounded by the test's.
async function settle(page) {
  await page.waitForFunction(quiet);
}

/* WAIT UNTIL EXACTLY WHAT A SPEC HOLDS IS OUT, AND NOTHING ELSE. For the specs whose subject is a
   fetch held in flight (a wedged feed, a hung refresh, a latched poll): `sources` are the source keys
   that must be in flight, `fetches` the number of tracked fetches that must be out. The same reader
   as settle(), so the two cannot disagree about what "out" means (the branch's first draft wrote it
   by hand in four specs, each a copy of quiet()'s condition that nothing tied to it). A held source
   is a tracked fetch out as well, so `fetches` is at least the number of sources, and a wait that
   asks for fewer could never end: it is refused here instead. */
async function settleHolding(page, held) {
  const want = { sources: held.sources || [], fetches: held.fetches || 0 };
  for (const name of want.sources) {
    if (typeof name !== "string") throw new Error(`clock.js: settleHolding: a held source is a source key, got ${name}`);
  }
  if (want.fetches < want.sources.length) {
    throw new Error(
      `clock.js: settleHolding: ${want.sources.length} held source(s) are ${want.sources.length} fetch(es) out at ` +
        `least, so { fetches: ${want.fetches} } can never be reached`,
    );
  }
  await page.waitForFunction(quiet, want);
}

/* THE BOOT ORDER'S WAIT, AND ONLY tests/e2e/mock.js CALLS IT (tests/clockdiscipline.test.js holds
   that). mock.js starts one per document and answers the sources' first requests in that document
   together once it returns: when every tracked fetch the page has out is a source's, so the static tables the boot started (and the
   alerts poll) have each been answered and read by the code that started them, and applied, as
   settle() means it. It waits on the page and not on the mock for (c)'s reason: a fulfilled static
   route says nothing about whether the page has applied the table. A table that answered 503 is
   applied too (its loader is asleep on its retry's timer, which a paused clock does not fire), so
   the rows land with the table out, the world the cold-start specs are about.

   `source` is the key of the source whose first request started the wait; it is checked as a source
   (a misspelt one fails the wait at once) and written into lastWait's record, so a wait that never
   ends says whose it was. No timeout of its own: like settle(), it is bounded by the test's. */
async function settleSources(page, source) {
  if (typeof source !== "string") throw new Error(`clock.js: settleSources: a source key, got ${source}`);
  await page.waitForFunction(quiet, { order: source });
}

function checkMs(ms) {
  if (!Number.isInteger(ms) || ms < 0) throw new Error(`clock.js: a clock move must be a whole number of ms >= 0, got ${ms}`);
}

// runFor, in steps below the fetch deadline, settled before, between and after. Returns the steps
// it took, for clock.spec.js to pin.
async function advance(page, ms) {
  checkMs(ms);
  await settle(page);
  const steps = [];
  let left = ms;
  do {
    const step = Math.min(left, STEP_MS);
    await page.clock.runFor(step);
    steps.push(step);
    left -= step;
    await settle(page);
  } while (left > 0);
  return steps;
}

/* fastForward, settled before and after. One call, not steps, because it is a different clock
   move: every timer due inside the jump fires ONCE, at its end, which is what a spec skipping five
   minutes of polls means. (b) holds without steps: nothing is in flight when it starts, and a fetch
   one of the end's timers starts has its whole deadline ahead of it. */
async function jump(page, ms) {
  checkMs(ms);
  await settle(page);
  await page.clock.fastForward(ms);
  await settle(page);
}

/* THE FROZEN-CLOCK BOOT, AND IT IS THE ONLY ONE.

   Every spec that pins ages boots with the clock installed and then paused at a frozen instant. It
   used to install AT that instant and pause at it. An installed clock runs, but it catches up
   with real time only when the page reads it or its own real-time timer fires (a real timer armed
   at most 100 ms ahead); nothing reads it before page.goto, and pauseAt does not catch up first,
   so when that timer fired between the two calls the pause was a step backwards and Playwright's
   pauseAt threw "Cannot fast-forward to the past" before page.goto, so no app code had run when
   the spec failed (on 1.64.1, with 50 ms between the calls, the old boot threw in 0 of 20 repeats
   at ordinary load and 2 of 20 at load averages of 16 to 19). It followed load and not code (the flake list's frozen-clock row: 6 of 42 in a
   families.spec.js repeat at load averages near 50). So the clock is installed early, which is
   what Playwright's documentation for pauseAt says to do (install at a time slightly before the
   test time; its own example installs two hours before the pause), and then paused at the frozen
   time.

   AN HOUR EARLY, NOT A SECOND (the de-flake PR's ruling). The margin is longer than any test's
   budget, so a gap between the two calls long enough to step the pause backwards has already ended
   the test on its own budget; with one second, 1300 ms of real time between the calls failed every
   run (the PR has the witness). It costs the page nothing: the page has not navigated yet, and the
   pause that reaches a loaded page is replayed as a set-time (playwright-core 1.65.1,
   lib/coreBundle.js, _replayLogOnce: a pauseAt entry calls _innerSetTime), so the page starts at
   the frozen time whatever the margin.

   ONE FUNCTION, so the next boot cannot be written the old way: tests/clockdiscipline.test.js fails
   on any page.clock call outside this file. `at` is epoch milliseconds (the fixtures' FROZEN_MS). */
const FREEZE_MARGIN_MS = 3_600_000;
async function freeze(page, at) {
  await page.clock.install({ time: new Date(at - FREEZE_MARGIN_MS) });
  await page.clock.pauseAt(new Date(at));
}

/* THE ONE BOOT THAT IS FIXED AND NOT PAUSED, a11y.spec.js's, and its comment there says why: axe
   drives its own rule queue through setTimeout, so under a paused clock analyze() never resolves.
   setFixedTime pins Date and leaves the timers running in real time; nothing advances this clock. */
async function fixTime(page, at) {
  await page.clock.setFixedTime(new Date(at));
}

/* THE ALLOWLIST. A raw clock call is written rawClock(page, "<id>").runFor(...), and the id must be
   a key here. The reason is the sentence a reviewer needs: why this call must run the clock while
   something is in flight, or let a deadline arrive. */
const RAW_CLOCK = {
  "30a":
    "smoke 30 wedges /api/buses so its fetch never lands, and this call fires that poll: advance() would " +
    "settle after it and wait on the wedged fetch for ever.",
  "30b":
    "smoke 30's subject is the wedged bus fetch reaching its fifteen-second deadline while the healthy " +
    "feeds keep polling; this is the call that carries it there, once the spec has seen every healthy " +
    "+15 s poll land, so the only deadline inside it is the wedged one.",
  "31":
    "smoke 31 wedges a station's arrivals fetch on open and needs it to reach FETCH_DEADLINE_MS, so the " +
    "popup resolves to an error instead of sitting on Loading.",
  "32a":
    "smoke 32 wedges the arrivals endpoint behind an open popup, and this call fires the +15 s poll whose " +
    "tail starts the background refresh that hangs: advance() would wait on it for ever. The spec then " +
    "waits on the page until that refresh is the one fetch out.",
  "32b":
    "smoke 32's subject is the hung background refresh reaching its +30 s deadline and being swallowed; " +
    "this call carries it there, with the +30 s bus poll held on a latch so that poll's tail cannot " +
    "supersede the refresh before its abort is handled.",
  5:
    "smoke 5 holds the superseded subway arrivals on a latch and moves Leaflet's 200 ms popup fade with " +
    "them out: its first half asserts the railroad popup while that fetch is still in flight, and " +
    "advance() would settle on the held fetch first and wait for ever. 250 ms is nowhere near the " +
    "fetch's deadline.",
  A2l:
    "announce A2l holds the subway response behind a gate the spec releases, and runs the animation tick " +
    "while it is out: the held poll is the state the spec is about, so the clock must move with it in flight.",
  K1d:
    "clock.spec.js's demonstration of the hazard itself: a poll held by a latch and one raw runFor(16_000) " +
    "across it from +14 s, which must reach the held fetch's deadline for the spec to show what advance() prevents.",
  "R2w-b":
    "reload R2w (item 39) holds the routes' answer and both boards on latches after the stations' swap, and " +
    "runs the popup's and the panel's one-second renders while they are out: those renders, with the kept " +
    "board, are where the defect showed, and advance() would settle on the held fetches first and wait for ever.",
  "R2w-bb":
    "reload R2w (item 39), the routes' answer landed and both boards still held: one more one-second render " +
    "with the kept boards out, for the same reason as R2w-b.",
  "R2x":
    "reload R2x (item 38) holds both moved boards on a latch after the stations' swap and runs the popup's " +
    "and the panel's one-second renders with the kept boards out, for the same reason as R2w-b.",
  "R2w-c":
    "reload R2w (item 39), the mirror: the stations' answer and both boards held after the routes' swap, and " +
    "the one-second renders run while they are out, for the same reason as R2w-b.",
};

/* ONE MOVE PER ENTRY, AND NOTHING BUT A MOVE. The node scan counts call sites in the text, and a call
   site inside a loop or a shared helper is one site and many moves, so an id runs once per page's
   clock (its browser context's, which every page of that context shares); and
   the handle has runFor and fastForward only, each good for one call, so an allowlisted id cannot
   install, pause or set the clock, or move it twice. Each entry's reason is for one move. */
const rawUsed = new WeakMap();
function rawClock(page, id) {
  if (!Object.prototype.hasOwnProperty.call(RAW_CLOCK, id)) {
    throw new Error(`clock.js: "${id}" is not in RAW_CLOCK; a raw clock call needs an allowlisted reason`);
  }
  // Keyed by the page's BROWSER CONTEXT, not the page: page.clock is the context's clock, so a
  // second page of the same context (page.context().newPage()) moves the same clock, and keying by
  // page would let one allowlisted line move it once per page (the second round's finding).
  const owner = typeof page.context === "function" ? page.context() : page;
  const used = rawUsed.get(owner) || new Set();
  if (used.has(id)) {
    throw new Error(`clock.js: rawClock(page, "${id}") already ran on this page's clock; each allowlisted call is one clock move`);
  }
  used.add(id);
  rawUsed.set(owner, used);
  let moved = false;
  const once = (name) => (ms) => {
    if (moved) throw new Error(`clock.js: rawClock(page, "${id}") has already moved the clock`);
    moved = true;
    return page.clock[name](ms);
  };
  return { runFor: once("runFor"), fastForward: once("fastForward") };
}

// quiet() is not exported: settle(), settleHolding() and settleSources() are its only callers, so a spec
// cannot wait on it with a want of its own (a second boot order, the branch's review round).
module.exports = { STEP_MS, RAW_CLOCK, BODY_READS, instrument, settle, settleHolding, settleSources, advance, jump, rawClock, freeze, fixTime, trackFetches };
