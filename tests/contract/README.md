# The contract tier

The real backend, the real page, and upstreams a test controls.

```
pytest tests/contract                                              # api scenarios, no browser
npx playwright test --config tests/contract/playwright.contract.config.js   # browser specs
```

Both from the repo root. `cd backend && pytest` still collects only `backend/tests`,
so the hermetic tiers are untouched by anything here.

## Why it exists

Every other suite tests one layer against a stub of its neighbour: pytest injects
an httpx client, Playwright serves `mock.js`. Both are fast, both are hermetic,
and neither can catch the failure the third audit's closing diagnosis named, where
the backend, the envelopes and the frontend are each locally correct and the
composite a rider sees still lies. Catching that needs the real app polling a real
socket with the thing on the other end under a test's control. That is this tier.

It is the SLOW tier by construction and it stays small on purpose. A claim that a
hermetic test can pin belongs in a hermetic test; what lands here is a claim about
the seam BETWEEN layers, or about a poll loop's behavior over time.

## The three files that do the work

- `upstream_sim.py` — one HTTP server standing in for every upstream, one path per
  feed. Bodies are built from the committed golden captures (only time is
  rewritten); archives come from the committed stops fixtures, and for PATH and the
  ferry from the committed GTFS fixtures (the ferry's plus a synthesized
  `stop_times.txt`, see below), so entity ids, stop ids and route ids agree across
  the two halves the way they do in production. Feeds carry a MODE
  (`live` / `frozen` / `empty` / `error` / `stale` / `zero-bytes` / `one-byte`);
  archives carry a PUBLICATION (`good` / `headers-only-stops` / `missing-member` /
  `corrupt-zip` / `no-shapes` / `unreadable-trips` / `damaged-shapes` /
  `damaged-stop-times`). Both are validated on
  the way in: an unknown name is a 400 from the control endpoint, not a mystery
  failure the app reports as a bad upstream. The last two modes are a matched pair
  for NJ Transit's alerts feed, whose 200 with a zero-byte body means "no active
  rail alerts": `zero-bytes` serves exactly that, and `one-byte` is the control that
  keeps the rule from widening from "no bytes" to "not enough bytes". Note `empty`
  means something different on the two NJT POST routes (a 13-byte header-only feed,
  the shape the overnight probe recorded) than on the GET feeds, which is why
  `zero-bytes` had to exist as its own name. NJ Transit adds a third axis and two
  POST routes, because it is the one credentialed upstream: `getToken` hands out a
  numbered token, and `getGTFS` serves the archive behind a TOKEN MODE (`ok` /
  `reject-first` / `server-error` / `redirect` / `quota`), validated the same way.
  `reject-first` reproduces the probe's most dangerous fact, an expired token
  answered with HTTP 500 and `{"errorMessage":"Invalid token."}`; `server-error` is
  the same-class control, a genuine 500 with a different body that must not
  provoke a mint. `redirect` answers every mint with a 307 to a route on the
  simulator that counts credentialed arrivals: a loader that followed it with its
  body would be counted, and the fixed one leaves the counter at zero.

  The five archives with a public URL that the app refreshes (the subway, the LIRR,
  Metro-North, PATH and the ferry; Release 2, Step 4b) are served with an ETag and a
  Last-Modified, both derived from the body, and answer a request that carries either
  with a 304 and no body, as the real publishers do. `sim.republish(key, change)`
  replaces an archive, by the tables that change or by the whole body, and moves the
  body and both validators together; `set_publication` after it serves the damaged forms
  of the new publication, which is how a republication is refused.
  `sim.archive_counts(key)` reads the requests, the 304s and the body bytes sent, and
  `sim.set_validators` is for a publisher that sends one header of the two, or a weak
  tag. `test_smoke.py` pins the simulator's own answers, since a simulator that got them
  wrong would read as an app that did. The six bus archives send neither header.
- `conftest.py` — launches the real backend as a subprocess with PR 1's env seams
  pointed at the simulator and PR 1's timing knobs compressed, against a fresh
  temp `DATA_DIR`.
- `serve_contract.py` — the same pair as one command, because Playwright's
  `webServer` takes one command and the browser tier needs both processes.

## Hermeticity is asserted, not assumed — in three layers

Not decoration. A source that escapes the simulator reaches the real internet, and
every scenario still passes: flakily, at the mercy of a third party's uptime, with
real data mixed into a tier whose whole premise is that a test owns every byte.
`test_smoke.py` closes it three ways, because no one of them is sufficient.

1. **Every upstream the simulator serves is actually fetched** — feeds and archives
   both. A zero count means a seam that did not take effect, or a source that
   stopped polling.
2. **Every path the app asks for resolves, and every declared seam is pointed
   here.** Two halves, because a name comparison alone proves only that a seam
   exists and was handed over — nothing about whether the simulator can answer what
   the app BUILDS from it. So the simulator records every unmatched path and a smoke
   test asserts there were none (that is what catches a base seam with no route
   behind it, or a filename that drifted), and a second test compares
   `env_seams.SEAM_NAMES` against the env handed over (that is what catches a seam
   nobody pointed here at all). Layer 1 sees neither, since it iterates the
   simulator's own roster. The URL/non-URL split is an explicit inventory rather than
   a name suffix, because nothing enforces a naming convention and a future
   `AMTRAK_RT_ENDPOINT` would have slipped past one.
3. **No backend module hardcodes an upstream URL.** Both layers above start from a
   declaration, so a URL written literally at its use site is invisible to both.
   This one parses the backend's own AST: every URL-shaped literal must flow into
   an `env_seams.url()` call (or an `os.getenv` naming a declared seam), or sit in a
   short allowlist with a reason. A new `AMTRAK_RT_URL = "https://..."` fails here
   with its file and line.

The browser half is default-deny: `openMap` routes `**/*`, aborts anything that is
not the app's own origin, and `afterEach` asserts the blocked set contains nothing
but the basemap CDN. An allow-list of one URL glob would have stopped meaning
anything the moment a font, a CDN script, or a different tile provider appeared.
`openMap`, its blocked-host set and that assertion live in `open_map.js`, which
every spec imports (Release 2, Step 3's correction round: C7a first opened with a
bare `page.goto`, fetched real tiles, and waited on a `load` event that was
theirs).

## The determinism rules

**1. Every wait is a poll-until-predicate on an observable, with a hard deadline.**
Three primitives: `sim.await_polls(key, n)` waits until the app has fetched an
upstream `n` more times, `app.await_status(pred)` and `app.await_railroads(pred)`
wait until a live endpoint satisfies a predicate. All three fail with a message
naming what they were waiting for and dumping the last response, because a bare
timeout in a tier like this is nearly useless. A test that needs "two polls after
I broke MNR" says exactly that, so it stays correct whatever `POLL_INTERVAL_S` is.

**2. No fixed sleeps as synchronization.** The only sleeps are the 50ms poll
granularity inside those primitives, and the deliberate waits a scenario is ABOUT
(a retention window elapsing, an alert's active period closing) — waits on a
compressed clock the test itself configured, not guesses about the app.

**3. Zero retries in CI.** A flaky contract test is a bug to fix, not to paper
over: this tier's entire value is that a failure means the composite lies, and a
retry converts exactly that signal into noise. `retries: 0` in the Playwright
config says so in the file, not by inheritance.

**4. One backend process per scenario, in the api tier.** The `contract_app`
fixture is function-scoped. A shared process would let scenario A's failed feed or
promoted archive change what scenario B observes, and that order dependence is the
classic way an integration suite becomes untrustworthy. It costs a few seconds of
startup per scenario and buys isolation that cannot be reasoned away.

The browser tier cannot afford that — `webServer` is per-RUN, not per-spec — so it
pays for the shared process with an explicit `test.afterEach` that restores every
feed it touched. That is a weaker guarantee, and it is the reason the browser tier
carries only the three claims that genuinely need a browser.

**5. A browser spec establishes its healthy baseline before breaking anything.**
Not ceremony. The page re-polls every 15 seconds and re-dims as ages cross the
threshold, so a staleness threshold set below that interval leaves every marker on
the page dim for most of every cycle, healthy or not — and "the down system's
markers are dim" becomes true before anything goes down. The specs use 25 seconds
for that reason, and each asserts BRIGHT first so a dim assertion can only mean the
transition happened. The same trap has a second mouth: `[].every(...)` is `true`,
so every "all markers dim" check also asserts the marker set is non-empty.

## Budget

Both halves are separate CI jobs, and were meant to finish well under four minutes
each: 22 api scenarios in about 3m10s and 3 browser specs in about 1m35s, as first
committed. The api half has outgrown that: 53 tests as Release 2, Step 4b leaves it, in
6m04s one after another on the Mac they were written on. What keeps it to minutes is
PR 1's timing knobs, compressed in `CONTRACT_TIMING`: a
scenario that has to outlive the retention window waits 20 seconds instead of ten
minutes, a static retry walks 1s/2s/3s instead of 15s/30s/60s/300s, and the page
dims after 25 seconds instead of 90. `POLL_INTERVAL_S` is 2 rather than lower on
purpose — below about a second the poll loop and the assertions start racing, and
rule 3 says a flake is a bug.

One more thing was load-bearing for the browser budget: the default-deny route
above also aborts the basemap tiles, and the specs open the page with
`domcontentloaded`. Leaflet appends its tiles during initial script execution, so
they belong to the load event, and waiting them out cost a full minute per spec on a
runner that cannot reach the tile CDN.

The browser tier overrides one of those back UP: `serve_contract.py` raises
`FEED_RETENTION_MAX_S` past the length of the run. The api tier's 20s cap exists so
a pytest scenario can watch a window expire; the browser tier's claims are about
markers that are still on the map AND dimmed, and a 20s cap would drop them before
the 25s threshold could dim them. Nothing in the browser tier asserts the cap.

And it compresses one more (Release 2, Step 3): `NJT_REFRESH_PERIOD_S` is 6, so
NJ Transit's refresh worker checks the simulator's publication every six seconds.
`reload.contract.spec.js` "C7a" republishes NJ Transit with Newark Penn renumbered
(the simulator's `renumbered` publication, which only NJ Transit serves, its trips
calling at the new id), and a page open since before the swap must follow it: no
marker for the gone id, the panel's station moved to the new one, and every board
asked with `?g=`. It opens through `openMap`, as every spec does. Every other spec
leaves the publication as it is, so each of
those checks reads `unchanged` on the pollers' token and mints nothing; C7a puts
the publication back and waits for the backend and the page to take it back.

`PUBLIC_REFRESH_PERIOD_S` is 6 here too since Step 4c, for "C7b": the subway's, each
railroad's, PATH's and the ferry's archive republishes in turn with one station renamed
(the simulator's `renamed` publication, which the five public archives serve), and a page
open since before each swap must draw the new name and no old one, keep every other
archive's tables, and go on with an open board under the new stamp. Every other check of
those five is a 304. The tier's one backend starts with every archive good, so a railroad
absent at boot is not a scenario of the browser half: the api half has it
(`test_metro_north_refused_at_boot_recovers_with_no_restart`), and the page's side is
`tests/e2e/reload.spec.js` R3h and A06's frontend witness.

## Deliberately NOT here

- **C4's orphan and overlap invariants.** They are properties of a static dataset,
  fully decided by the archive bytes. A real socket adds nothing, and they already
  run in milliseconds in `backend/tests`.
- **The contract monitor.** `backend/scripts/contract_monitor.py` watches the same
  publications from the UPSTREAM side; pointing it at the simulator would make the
  two vantage points share a fiction, which is the opposite of why it exists.
- **`mock.js` and the existing `tests/e2e` specs.** Not migrated, not deprecated.
  They pin rendering against stubbed payloads in seconds, and this tier names its
  hermetic counterpart in every spec precisely so a failure localizes: hermetic red
  means the rendering logic broke, hermetic green means the composite did.
- **NJ Transit realtime, and any NJT id-keyed claim.** 15a is static plus the token
  plumbing, so there is no NJT realtime to fail. That absence is also why the NJT
  archive is SYNTHESIZED here rather than derived from a committed fixture the way
  PATH's and the ferry's are: with no realtime joining to it, a synthesized id space
  cannot produce the wrong-but-plausible join those two exist to prevent, and the
  fixture itself needs credentials no CI job has. The four NJT scenarios are about
  the auth dance and the validation pipeline; nothing here reads an NJT stop name.
- **The bus route index and AirTrain.** Neither has a partial-outage story yet.
  See the standing note below. The bus REALTIME feed is exercised (and asserted
  non-empty in `test_smoke.py`), but it borrows the ferry vehicle capture, whose
  route ids are blank — so nothing route-keyed about buses is covered here.
- **Alert-to-route joins.** One Metro-North capture is served as all five alert
  feeds, and its route ids (1-6) collide with subway route ids. Which system is
  degraded is real and asserted, because a feed's system comes from which feed it
  was; anything joining an alert to a ROUTE would be measuring the coincidence.
  Needs one capture per system.
- **Ferry routes-per-station.** The committed ferry GTFS trim has no
  `stop_times.txt` and the loader requires one, so the simulator synthesizes it: one
  trip per route calling at every dock. That makes every realtime stop id resolve to
  a real dock, which is the point, but it also gives all 50 docks all 9 routes. Any
  routes-per-dock claim would be measuring the synthesis.
- **Per-group subway DATA claims.** All eight group feeds serve one capture, and
  the subway decoder dedupes by trip id across groups, so exactly one group ever
  contributes a row: `/api/subways` serves 148 trains, not eight times that. Which
  group FAILS and which keep advancing is real and asserted (the per-system blocks
  are genuinely per-group); "the failed group's retained arrivals are still served"
  cannot be written correctly here and would pass on another group's data. It needs
  eight distinct captures.
- **The not-yet-departed trip gate.** `_restamp` shifts every timestamp by one delta
  but leaves `trip.start_date`/`start_time` at capture values, so the
  `TRIP_START_GRACE_S` filter never fires in this tier — deleting it would fail
  nothing here. It cannot be fixed by shifting: the schedule start is derived from a
  prefix of the TRIP ID, so making the gate live would mean rewriting the ids every
  matcher keys on. `upstream_sim._restamp` carries the full reasoning; the gate stays
  a hermetic-tier claim.
- **The alerts staleness marker, in the browser.** The composite half (a real
  one-feed alerts outage produces a per-system degraded block) is asserted in
  `test_one_alert_feed_down_is_visible_per_system`; the rendering half is asserted
  hermetically in `tests/e2e/smoke.spec.js` "C2d". Joining them in a browser would
  cost more than a minute of wall clock: the page polls alerts every 60 seconds, so
  `alertsStaleAfterS` has to sit above that to mean anything, and the marker cannot
  appear before it. Two cheap tiers beat one expensive one here.
- **A stuck upstream, as a rider-facing claim.** `feeds/path.py` states the
  decision: the bridge re-serves identical generations routinely, so content
  sameness is never treated as staleness "here or anywhere downstream". A frozen
  upstream therefore keeps every liveness signal green and the page keeps its
  markers bright. That is pinned as a DECISION in
  `test_a_frozen_upstream_leaves_every_liveness_signal_green`. The one signal that
  does move is asserted BY MAGNITUDE -- the gap between `feed_age_s` and `age_s`
  must have grown by roughly the polls waited, measured against a baseline sampled
  before the freeze -- because the sign alone is true of a healthy feed too (a live
  poll shows about 0.7s against 0.0s). That gap is the evidence any future
  content-staleness heuristic would key on.

## Two ways an archive meets another publication

**In the running process.** The refresh worker asks each archive again on a timer
(Release 2, Steps 1 and 4b): every six hours for NJ Transit's, every hour for the other
five. The harness pins both periods at those values, so no timer comes round in a
scenario that is not about one, and a scenario that is passes `launch()` a period of
seconds, `PUBLIC_REFRESH_PERIOD_S` or `NJT_REFRESH_PERIOD_S`. No such scenario asserts
that `static-refresh-failing` is absent: its age arm is three periods, so at two seconds
a machine that stalls the worker for six raises it, rightly.

**At a start over a cache.** Run the app once so a real archive lands in `DATA_DIR`,
then run it again while upstream serves something else. The second start serves the cache
whatever its age ("Open at the build", item 65 of `docs/design/static-refresh.md`)
and downloads nothing itself; the worker's first check, due at once, meets what upstream
serves now and promotes or refuses it for real. `age_archives()` backdates the files in
between, so a loader that went back to asking their age would fail these scenarios by
downloading them itself. NJ Transit's first check waits for the trains poll's first
decode, and its interlock for one timer period more: the simulator runs too few trains
for it to judge by.

**A promotion is read from the generation.** `static_archives.<archive>.last_promoted_at`
is the instant the generation held was assigned, set at a start over a cache before
anything is downloaded. A scenario that says a download was promoted holds
`generation.sha256` against the bytes the simulator served, and one that says it was
refused reads `last_check`, the refusal's reason and the generation that stayed.

**The damaged copy of what is already serving is not a republication.** Damage inside a
member's data leaves the names, CRC-32s and sizes in the zip's central directory as they
were, and those are what a check compares, so it reads as unchanged. A scenario that wants
a refusal republishes first and damages that.

## What the seams cannot reach

The browser tier's staleness thresholds come from PR 1's flag-gated query seam
(`?contract=1&feedStaleAfterS=25`, and 25 rather than something smaller for the
reason rule 5 gives), which can only ever LOWER them — the bound is in
`frontend/helpers.js` and the inertness proof pins it.

## Standing note for future systems

Every system phase that adds an upstream (Amtrak, NJ Transit, whatever follows)
must add its partial-outage scenario here, and its seam to `env_seams.py`. The
three hermeticity layers above will fail loudly if the seam is missing, if the
simulator has no route for it (the 404 check, not the name check — the name check
alone would not have noticed), or if its URL is written literally in a module — so
the wiring is enforced. Nothing enforces the SCENARIO, which is why this note
exists: a new system with no outage scenario is silently untested at this tier.
