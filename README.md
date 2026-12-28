# NYC Transit Live

A live map of NYC subways, buses, commuter rail (LIRR + Metro-North), PATH,
and AirTrain JFK, built on the MTA's public real-time feeds plus the PANYNJ
static data and a community PATH bridge feed.
Buses report true GPS positions and move on the map, drawn from the City zoom in, which
is where the map opens (below it the Buses button still counts them); subways are placed at their
next station using real-time arrival data joined against the static schedule,
then glide between stations as time passes, following the actual route geometry.
Each train's previous and next station are projected onto the route shape, and
the marker walks the arc between the two offsets, parameterized by time; a train
that does not project cleanly onto its route shape falls back to a straight line
between the two stations. The feeds usually prune the just-departed stop, so the
backend carries each train's previous-poll station forward across polls as that
anchor, letting trains glide even when the feed omits where they came from.

## How it works

A small FastAPI backend polls the MTA's GTFS-Realtime feeds every ~20 seconds,
decodes the protobuf, and exposes clean JSON. A Leaflet frontend polls that JSON
and draws/moves markers. The backend does the polling once and serves many
browser clients, so the MTA endpoints aren't hit on every page refresh.

A visitor who lands during a backend cold start still gets a full map without
reloading: the static loaders (route lines, station dots, AirTrain) retry with
doubling backoff (1s up to 30s) until they populate, matching the backend's
warmup semantics (a warming group 503s; a failed group serves an empty payload
under no-cache while its server-side retry heals it, so an empty 200 that names no
publication means "ask again later", never success; one that names the publication it was
built from is that publication's answer, taken, and asked past in case a repaired copy of it
carries more). Each loader's retry stops once an answer carries something.
Each system's two tables are fetched again when a live answer names another publication of
its archive than theirs (see "The page's stamp" under Monitoring), so a publication the
server takes while it runs reaches an open page at its next poll, and so does a railroad
system that had not loaded when the page did. AirTrain's table is the exception: its file
changes only with a deploy, and an open page takes it when it is reloaded.

Clicking a subway station marker shows the upcoming trains in each direction
with live countdowns, and any active service alerts affecting that station in a
quiet block above the countdowns (the railroad station popups do the same). The
alerts come from the `/api/alerts` store; an alert applies to a station when it
selects that station's stop id, or a route currently arriving there, within the
same system (numeric ids collide across modes, so the join is system-scoped).
Clicking a bus, a subway train, a railroad train, or a ferry boat shows the alerts
for that vehicle's route the same way, and agency-wide alerts (which name no route
and no stop) appear in a dismissible banner over the map rather than in any one
popup.
Alerts are decorative: a failed or stale alerts fetch never blocks the arrivals.
Route-line severity styling is deferred: the MTA stamps `UNKNOWN_EFFECT` on live
alerts, so a real severity signal needs a future backend phase to decode the
Mercury extension.
The same subway poll that places trains also builds a per-station arrivals index
in memory (the stops a train placement discards are exactly those arrival times),
so a click is served from memory without hitting the MTA. The endpoints involved:

- `GET /api/subway-stops`: station markers `[{id, name, lat, lon}]`, from the
  publication the server holds, which its refresh replaces while it runs. The answer
  names that publication, and an open page follows it to the next one ("The page's
  stamp" under Monitoring), as with every system's stops and routes below.
- `GET /api/subway-arrivals/{station_id}` — `{fetched_at, station_id,
  station_name, directions: {Northbound, Southbound}}` from the in-memory index,
  refreshed each poll; the frontend ticks the countdowns down between polls.

The LIRR and Metro-North get the same treatment, built during the railroad poll
into a per-system in-memory index (each system's stops and its `railroad_arrivals`
are its own namespace, so the arrivals endpoint is keyed by system):

- `GET /api/railroad-stops`: station markers `[{system, id, name, lat, lon}]`,
  from the publications the server holds, each system's named by itself; a
  system whose static GTFS did not load contributes nothing until a later try
  loads it (empty list, not an error, when none loaded).
- `GET /api/railroad-arrivals/{system}/{stop_id}`: `{fetched_at, system,
  stop_id, stop_name, directions}` for `system` in `{LIRR, MNR}`. The direction
  buckets are asymmetric: LIRR reads `Outbound`/`Inbound` straight from the
  realtime `direction_id`. Metro-North omits `direction_id`, so its direction is
  INFERRED per trip from whether its stop sequence moves toward or away from an
  NYC anchor (Grand Central): a heuristic from stop progression, not feed data.
  `Trains` is the residual bucket for trips whose direction could be neither read
  nor inferred (a near-tie or a single-resolvable-stop stub). `directions` carries
  only the buckets that have upcoming trains, so a station shows some subset of
  those keys (an empty object means nothing upcoming). Unlike the marker layer,
  this index INCLUDES the GPS-tracked trains: a positioned train still stops at
  stations, so omitting it would hide exactly the best-tracked trains. Each
  railroad arrival also carries a `train_num` (the rider-facing train number, null
  when no vehicle entity joins), and `/api/railroad-routes` supplies each route's
  rider-facing name (e.g. "Babylon Branch") for the popups.

AirTrain JFK is the exception: the Port Authority publishes no real-time feed for
it, so this layer is scheduled reference data by design, not a degraded live mode.
It ships as one committed fixture and never shows train positions or a live
countdown.

- `GET /api/airtrain`: the whole static dataset `{stations, routes}` in one
  response; each route carries its ordered guideway `polyline`, the `stations` it
  serves, and non-overlapping scheduled `headways`. The frontend draws it as its
  own toggleable layer, and a station popup shows each serving branch's scheduled
  headway for the current New York time, labeled "(scheduled)".

PATH (Port Authority Trans-Hudson) is on the map as its own toggleable layer:
route polylines in each route's own color, clickable station dots with live
arrival popups, and trains that glide along the route geometry between
stations once the backend has observed an advance (a train not yet observed
moving sits placed at the station it is approaching). The
backend downloads and caches PATH's static GTFS in its own warmup group and
serves the 13 parent-station markers from `GET /api/path-stops`
(`[{id, name, lat, lon}]`) and the seven routes with their rider-facing names,
colors, and modal route geometry from `GET /api/path-routes`
(`[{id, name, color, text_color, shape}]`). Realtime trains come from a
community bridge feed (PATH publishes no official GTFS-RT feed):

- `GET /api/path`: `{fetched_at, feed_timestamp, trains}`, every train
  schedule-placed at its next station (the bridge carries no vehicle
  positions). Each train carries a stable synthetic `id` minted by the
  backend's identity matcher, and `prev_*` glide anchors populated after an
  observed advance to the next station (the same contract the subway v2
  payload feeds the glide); the bridge's own trip hash never reaches the
  payload.
- `GET /api/path-arrivals/{stop_id}`: `{fetched_at, stop_id, stop_name,
  directions}` with buckets `To New York` / `To New Jersey` plus a residual
  `Trains` bucket, only the non-empty ones (`{}` means nothing upcoming).

Two PATH-specific caveats. Bridge trip ids are UNSTABLE across upstream
refreshes, so nothing may key on them: the backend synthesizes cross-poll
identity instead, matching each generation on stable fields (same stop and
route/direction with a nearby arrival prediction, or a unique advance to the
next station in the static stop order) and resetting identity rather than
guessing when a match is ambiguous. The frontend keys its PATH markers on
those stable ids (the same diffing the other systems use), so markers and
open popups survive polls, and anchored trains glide between stations along
the drawn polylines under PATH's own slice tolerances; trip hashes are never
displayed. And PATH publishes no service alerts feed, so PATH is the one
system on the map whose popups carry no alerts block. PATH data is courtesy of PANYNJ, published via Trillium, and
subject to their license terms. PATH stop ids stay in their own namespace:
they are numeric and collide with MTA numeric ids across systems.

NYC Ferry serves both a static foundation and live boats. The backend downloads
and caches the ferry static GTFS in its own warmup group (modeled on the PATH
group) and polls the two realtime endpoints each cycle. The endpoints:

- `GET /api/ferry-stops`: `[{id, name, lat, lon, wheelchair}]`, one entry per
  landing. `wheelchair` reflects the GTFS `wheelchair_boarding` flag (true only
  when the feed marks the landing accessible).
- `GET /api/ferry-routes`: `[{id, name, color, text_color, shape}]`, the nine
  routes with their rider-facing names, colors verbatim from the feed, and the
  modal route geometry (same modal-shape-per-direction selection PATH uses).
- `GET /api/ferry`: `{fetched_at, feed_timestamp, boats}`, the live boats from
  the VehiclePositions feed. Each boat carries its real GPS position, hull label,
  trip_id, route_id, raw speed, and `status` (STOPPED_AT when docked, otherwise
  under way). Both realtime feeds carry an empty route_id, so a boat's route is
  recovered by joining its trip_id through the static trip-to-route map; a boat
  whose trip_id does not join keeps its position with a null route rather than
  being dropped, and a deadheading boat (empty trip_id) is dropped. `bearing` is
  omitted because the feed only ever reports 0.0.
- `GET /api/ferry-arrivals/{stop_id}`: `{fetched_at, stop_id, stop_name, routes}`,
  upcoming boats at a dock grouped by route name (the feed has no direction_id).
  Each row carries the arrival and departure times (docks report both as a dwell).

The map draws ferries as its own toggleable layer: route polylines, clickable
docks with live arrival popups, and moving GPS boat markers (a boat-hull shape,
distinct from every rail marker, that dims when the boat is STOPPED_AT a dock and
stays bright when under way). Boat popups show the hull label, route, and status
in plain words; a dock popup buckets its upcoming boats by route, counting down
to arrival, or to departure when a boat is dwelling at the dock, and surfaces the
dock's wheelchair-accessibility flag (the first accessibility display in the
app). Boats are keyed on their stable vehicle id and moved to their reported
position each poll (no schedule interpolation, unlike the subway/PATH glide).
Ferry service alerts are wired into the same `/api/alerts` pipeline as the MTA
systems: a dock popup prepends the union of alerts that name that dock's stop and
alerts that name any route serving that dock, and a boat popup prepends alerts that
name that boat's route (an agency-wide ferry alert joins the shared banner). The
"any route serving that dock" join comes from the routes-per-station index (H5),
derived from `stop_times` for every system, so a route-scoped alert reaches a
station even when no train or boat of that route is imminent there. A ferry
alert-feed failure marks only the ferry system degraded in `/api/status` (per-system
retention), it never breaks the poll. Boat speed is shown in knots for a boat that is
under way, converted client-side from the feed's meters-per-second reading (H4).

Ferries stop running overnight, so the realtime feeds return empty then; an empty
successful poll correctly clears the boats (they went home), while a failed poll
keeps the last-known set, the standard success-replaces / failure-retains split.
The frontend preserves that split rather than undoing it: an empty ferry poll
clears the boat markers immediately (a backend empty means the boats are gone,
because a transient problem is a failed poll instead), unlike the other feeds'
brief keep-last-known grace for a flickering upstream.

Ferry stop ids are short numerics that collide with MTA and PATH ids, so ferry
data stays in its own namespace. The static feed comes from NYC Ferry's
Connexionz endpoint, published on their Developer Tools page
(https://www.ferry.nyc/developer-tools/) and used under its Developer Terms:
NYC Ferry grants a non-exclusive, revocable right to integrate the GTFS into
sites and applications, and retains all rights and title in the data
(confirmed 2026-07-09). Attribution here is courtesy, not a stated
requirement. NYC Ferry's trademarks and logos stay reserved, so the map uses
its own markers; the route colors are fine because they are data in
routes.txt, not branding.

Service alerts are polled on their own slower loop and served from an in-memory
index (the map surfaces are the popup blocks and the agency-wide banner
described above):

- `GET /api/alerts`: `{fetched_at, alerts: [...]}`, one entry per alert active now
  across the keyless subway/bus/LIRR/MNR and NYC Ferry alert feeds: `{id, system, header,
  description, effect, cause, routes, stops, starts_at, ends_at}`. `routes`/`stops`
  are the deduped selectors from the alert's informed_entity list (subway stop
  selectors are parent-station ids, the same id space as `/api/subway-stops`);
  `ends_at` is null for an open-ended alert. Only alerts active NOW are included;
  not-yet-active planned work is held back and counted in `/api/status`.

```
nyc-transit-live/
├── backend/
│   ├── main.py              # FastAPI app + JSON endpoints, serves the frontend
│   ├── feeds.py             # fetch + decode GTFS-RT protobuf (buses + subways + railroads)
│   ├── static_data.py       # load stop coords / route shapes from static GTFS
│   ├── bus_static.py        # background-built on-disk index of bus route shapes
│   ├── airtrain_static.py   # load the committed AirTrain JFK fixture (no network)
│   ├── path_static.py       # download/parse the PATH static GTFS (PANYNJ via Trillium)
│   ├── ferry_static.py      # download/parse the NYC Ferry static GTFS (via Connexionz)
│   ├── static_shared.py     # stage/validate/promote pipeline shared by the four static loaders
│   ├── scripts/             # one-off generators (gen_airtrain_fixture.py, gen_path_fixture.py, gen_ferry_fixture.py)
│   ├── tests/               # pytest suite (run from backend/)
│   ├── requirements.txt     # lower-bound deps for local dev
│   ├── requirements-lock.txt # pinned deps installed by Railway and CI
│   └── requirements-dev.txt # the lock + test-only extras
├── frontend/
│   ├── index.html
│   ├── map.js               # Leaflet map, polls backend, draws markers
│   ├── stations.js          # the accessible station panel (search + arrivals as text)
│   ├── helpers.js           # pure helpers shared with map.js (node-testable)
│   ├── helpers.test.js      # node --test suite for the helpers
│   ├── style.css
│   └── vendor/leaflet/      # self-hosted Leaflet 1.9.4 (js, css, images, LICENSE)
├── tests/e2e/               # hermetic Playwright smoke suite (dev/test only)
│   ├── smoke.spec.js        # the scenarios; all network intercepted
│   ├── stations.spec.js     # the station panel, including a keyboard-only walk
│   ├── a11y.spec.js         # page-wide axe scan + the keyboard invariants
│   ├── mock.js              # /api/* fixtures + basemap-tile stub
│   ├── serve.js             # tiny static server for frontend/ (no backend)
│   ├── playwright.config.js # chromium only, starts the static server
│   └── fixtures/            # handcrafted payloads, plus one board the backend served
├── tests/statement.test.js  # ACCESSIBILITY.md cites real tests, checked
├── tests/nodetier.test.js   # the node unit tier loads with no node_modules, checked
├── docs/reviews/            # adversarial-review adjudication records, one per phase
├── data/
│   ├── airtrain_jfk.json    # committed AirTrain JFK fixture (geometry + scheduled headways)
│   ├── gtfs_static/         # downloaded static subway GTFS (gitignored)
│   └── cache/bus_routes/    # background-built bus route index (gitignored)
├── ACCESSIBILITY.md         # what is measured, what is excepted, what is unchecked
├── .github/workflows/ci.yml # backend pytest + frontend node tests + e2e smoke
├── package.json             # dev-only: @playwright/test + @axe-core/playwright (the app is buildless)
├── railway.json             # Railway start command + healthcheck
├── nixpacks.toml            # pins Python 3.12 for the Railway build
├── requirements.txt         # root pointer -> backend/requirements-lock.txt
└── .env                     # BUS_TIME_API_KEY (gitignored)
```

## Accessibility

A live map is a picture, and a picture is not arrival information. The station
panel is the same data as text: press **Stations** (or the skip link, which is the
first thing keyboard focus lands on) to search the stations each loader registers
as it draws them, across all six rail and ferry systems (Subway, LIRR, Metro-North,
PATH, Ferry, AirTrain), pick one, and read its next arrivals as sentences, grouped the way the popups
group them (by direction, or by route for ferries), each naming the route and
spelling the countdown out in words. AirTrain says plainly
that its numbers are scheduled headways rather than live tracking, because it
publishes no realtime feed. A stale feed says how old it is here in the same
wording the popups use. On a screen 1100px or wider the panel is docked open;
narrower, it opens over the map and starts closed. Selecting a station also pans
the map and opens that station's popup, so a sighted rider and a screen-reader
rider are looking at the same place. Arrivals refresh in the background, and the
live region announces only when the trains themselves change, or a service alert comes to the station
or clears, never a countdown, so it does not talk over you.

**The map itself.** Every vehicle marker now carries a name, so a screen reader on a
touch device announces "1 train, next stop Times Sq-42 St, Northbound" instead of an
unlabeled button. Those markers are deliberately **not** in the keyboard tab order:
there can be several hundred of them, and tabbing through every bus in Brooklyn to
reach a control is not a keyboard path anyone wants. The keyboard path is the Stations
panel, one Tab away via the skip link. The map container itself stays focusable, so
Leaflet's arrow-key panning still works. Where a vehicle is parked on top of a station,
its popup carries an "Also here" link to that station's arrivals, so the station stays
reachable even when the marker covers it.

**Motion.** If your system asks for reduced motion, the map stops animating: vehicles
jump to each new position when the data arrives instead of sliding there, and the
marker and panel transitions are off. Nothing is hidden and no data is held back, since
this changes only how a position updates, never what is shown. One limitation worth
knowing: the map library reads its own zoom and pan animation settings once when the
page loads, so if you change the setting while the page is open, everything else
responds immediately but those two take effect the next time you load the page.

**Keeping your place.** This page rewrites itself under you every fifteen seconds, and
a keyboard rider parked on a control has to survive that. When a popup you are reading
refreshes, or the alert banner is rebuilt because the MTA reworded an incident, the
control you were on gets focus back rather than dropping you at the top of the document.
When the thing you were holding is genuinely gone, because the vehicle left the feed or
the last alert cleared, focus moves to the map and the page says so once: "The 1 train
you were following left the feed. Focus moved to the map."

**Escape** closes the topmost thing you are in, one surface per press: the popup first
if you are in a popup, the panel first if you are in the panel. On a phone the station
panel opens over the map and the page behind it goes `inert`, so nothing behind it is
reachable, and Tab still runs off the end of the panel rather than looping. No keyboard
trap has been found in any state the tests walk; "no trap anywhere" is a stronger claim
than three walked states support, and ACCESSIBILITY.md says which three.

**What is measured, and what is not.** CI enforces a page-wide axe-core scan at two
widths across six states, plus keyboard invariants driven by a real Tab walk
(`tests/e2e/a11y.spec.js`). The scan's five remaining undecidables each have a test
that answers them by measurement instead. What is honestly *not* covered: no screen
reader and no disabled rider has ever tested this page, it is checked in one browser
engine, the map itself is still a picture, and buses are not in the panel because their
stops are not stations. The full statement, with the test that proves every claim and
the complete list of what is unchecked, is in
[ACCESSIBILITY.md](ACCESSIBILITY.md).

## Setup

1. **Get a Bus Time API key.** Register (free) at the MTA developer site for an
   MTA Bus Time key. The subway feeds do *not* require a key; the bus feed does.
2. **Add your key.** Copy `.env.example` to `.env` and paste your key in.
3. **Install backend deps.**
   ```bash
   cd backend
   python -m venv .venv && source .venv/bin/activate
   pip install -r requirements.txt
   ```
   Deploys (Railway, via the root `requirements.txt`) install the pinned
   `backend/requirements-lock.txt` instead; regeneration instructions are in the
   lock file's header. After regenerating, reinstall `requirements-dev.txt` and run
   `backend/tests/test_requirements_lock.py`: it fails while the lock pins any package
   but exactly those that `requirements.txt`'s roots reach, or pins one at a version
   other than the one installed. Dependabot moves the lock's pins and never adds one that
   a bumped package newly requires, and this test is what catches a lock left short.
4. **Run it.**
   ```bash
   uvicorn main:app --reload
   ```
   Then open http://localhost:8000.
5. **Run the tests** (optional).
   ```bash
   pip install -r requirements-dev.txt   # from backend/
   pytest
   node --test "frontend/*.test.js"      # from the repo root
   ```

The backend serves the frontend document and its static assets with a strict set
of security headers: a `Content-Security-Policy` that keeps scripts, styles, and
connections same-origin (allowing only the OSM basemap tile origin as an image
source), plus `X-Content-Type-Options: nosniff`, `Referrer-Policy:
strict-origin-when-cross-origin`, and a `Permissions-Policy` disabling geolocation,
camera, and microphone. The strict CSP is feasible because the frontend has no build
step and no CDN dependency (Leaflet is self-hosted). `style-src` allows
`'unsafe-inline'` because the popup and marker HTML use inline `style` attributes for
route colors; `script-src` stays strict. There is no HSTS (Railway terminates TLS),
and the JSON APIs and `/docs` are exempt. The Playwright e2e mirrors these headers so
a CSP that would break the app fails the suite.

### End-to-end smoke suite (Playwright)

A small hermetic Playwright suite exercises the real frontend in chromium: map
boot, the empty-feed grace behavior, a failed poll, the station arrivals popup,
the click-supersession race, layer toggles, and the bus route line. Run it from
the repo root:

```bash
npm ci                          # dev-only deps (the app itself has no build step)
npx playwright install chromium # one-time browser download
npx playwright test --config tests/e2e/playwright.config.js
```

It is **hermetic by design**: the config starts a tiny static server for
`frontend/` (the Python backend is never launched), and every request is
intercepted in the browser. All `/api/*` calls are answered from the fixtures in
`tests/e2e/fixtures/`, which are handcrafted except `f03_board_219.json`: that one is
the body the real backend served for F03's world, written by
`backend/tests/test_f03_boards.py` and held equal to it there, so regenerate it
through that test (`F03_BOARD_REGENERATE=1`) rather than by hand; Leaflet is self-hosted under
`frontend/vendor/leaflet/` and served by that static server exactly as production
serves it (there is no CDN URL left to intercept), and the basemap tiles are
stubbed. Nothing leaves the machine, so CI needs no network at test time. Time is frozen with Playwright's clock control, so the
arrival countdowns and the staleness window are deterministic (no sleeps).

#### Writing a spec: assert the state before asserting about it

If a test's title says "with X open", "from inside Y" or "while Z is showing",
call `expectState` from `tests/e2e/state.js` for that state **before** its own
assertions:

```js
const { expectState } = require("./state");
await expectState(page, ["one popup open", "focus inside the popup"], "A9j");
```

This is not ceremony. Four specs across three adversarial rounds claimed a state
they never reached and passed anyway: a spec titled "closing a popup the rider
was not in" that never closed a popup, one titled "the popup that owns the
button" that only ever had one popup live, a keyboard walk that required station
rows to be reachable in a state with no rows on screen, and an axe state named
"popup with a cross-link" that scanned a popup with no cross-link. Every one of
them was green. Reaching a state and asserting about a state are different acts,
and only the second was ever being written down.

Each witness is the smallest fact that is true in its state and false outside it,
and it fails with a sentence naming what is absent rather than with a confusing
mismatch twenty lines later. If the witness you need is not in `state.js`, add it
there rather than inline: a witness written inline is one the next spec cannot
reuse and the next reviewer cannot audit. The header of that file lists the four
failures that paid for it.

The sibling convention is `expectPopupState` in `tests/e2e/popup.js`, for the
narrower question of whether a specific marker's popup is open. Leaflet leaves a
closed popup in the DOM while it fades and never clears `map._popup`, so two of
the three obvious ways to ask that question answer wrongly. Ask through the
helper. In app code the same question is answered by `openPopupsOnMap()`, a
register the map keeps itself; `map._popup` means "most recently opened", which
is not the same thing and is never cleared on close.

## Data sources

- **Buses** — MTA Bus Time `VehiclePositions` feed (requires key). Real lat/lon.
- **Subways** — MTA keyless GTFS-RT feeds, grouped by line (ACE, BDFM, numbered
  lines, etc.). These carry trip/arrival updates, not GPS, so trains are shown
  at their next station.
- **Commuter rail** — MTA keyless GTFS-RT feeds for the LIRR and Metro-North.
  These do report real GPS, so trains with a vehicle position render at their
  true lat/lon; trains without one are placed at their next station from the
  trip updates and glide between stations (hollow markers, so the two are
  visually distinct). An LIRR fix is drawn at its own position only while it is
  fresh enough to stand (contract 6.3): past 90 s a fresh prediction stands in for
  it as a hollow marker reading "estimated from a prediction", a fix between 90 s
  and 10 minutes old with no fresh prediction is drawn faded and says its age, and a
  train whose own fix is past 10 minutes and whose trip has no prediction within 10
  minutes that can still place it is not drawn, and the status line counts it (24 on
  the committed capture: 20 whose trip has no prediction that recent, and 4 whose
  recent prediction names no stop still ahead). Metro-North dates no fix, so its
  trains are never aged.
- **PATH**: the community GTFS-RT bridge feed (jamespfennell's
  path-train-gtfs-realtime, sourced from the PANYNJ API; no official feed
  exists), decoded into placed trains with backend-synthesized identity, plus
  PANYNJ static GTFS via Trillium for stations, geometry, and the station
  order. Subject to PANYNJ license terms.
- **NJ Transit**: the RailData GTFS for NJ Transit Rail, behind a free account.
  Static stations and schedule only in 15a; realtime follows. **The only
  credentialed upstream here, and the only one that is not a GET.** Leaving
  `NJT_USERNAME` / `NJT_PASSWORD` unset is a supported configuration: the layer
  reports `not-configured` and makes no network call at all.
- **Static GTFS** — stop coordinates and route shapes, downloaded into
  `data/gtfs_static/` and loaded into memory by background warmup tasks (subway,
  railroad, PATH, ferry, and NJ Transit, each an independent group), off the startup
  critical path. A group's load retries automatically on failure, on a backoff schedule that
  starts at 15s and settles at 5 minutes, so a degraded network at boot self-heals
  rather than stranding the map until the next deploy. A running process then takes
  each publisher's next publication itself: it checks the subway's, LIRR's,
  Metro-North's, PATH's and the ferry's archives every hour and NJ Transit's every six
  (Release 2; "Static archives cannot destroy their own last-known-good", below).
- **AirTrain JFK**: 511NY open-data static GTFS, with no real-time feed. Committed
  once as `data/airtrain_jfk.json` and never fetched at runtime, so this layer is
  scheduled reference data, not a live mode. See the regeneration note below.

All feeds are free to use. Data is GTFS-Realtime (protobuf), decoded server-side.

### AirTrain JFK (scheduled reference data, no live feed)

The Port Authority publishes no GTFS-Realtime for AirTrain JFK, so this layer is
scheduled reference data by design, not a degraded live mode. It ships as one
committed fixture and the UI never fakes a countdown: station popups show the
scheduled headway for the current New York time, labeled "(scheduled)".

Regenerate only if 511NY refreshes the source feed. Its `calendar.txt` expired
2021-12-31, so the feed is stale as a schedule authority and the geometry and
headways rarely change; regeneration matters only when 511NY publishes a new zip.
To regenerate:

```bash
python backend/scripts/gen_airtrain_fixture.py   # downloads the 511NY zip, writes data/airtrain_jfk.json
```

The script prints a per-route headway table. Eyeball it against the Port
Authority's published AirTrain frequencies before committing, and do not silently
adjust a mismatch. A backend test asserts the committed fixture has exactly 10
stations and 3 routes, so a regeneration that drifts those counts fails loudly in
CI. Overlapping frequency bands (an all-day base under narrower daytime bands) are
reconciled as base-plus-override, where the most frequent covering band wins rather
than being summed as concurrent patterns; see the `reconcile_bands` comment in
`backend/scripts/gen_airtrain_fixture.py`.

### NJ Transit (credentialed, and unlike every other upstream here)

Register for free RailData API access at the NJ Transit developer portal, then put
the account's own username and password in `.env` as `NJT_USERNAME` and
`NJT_PASSWORD`. There is no long-lived API key: the app exchanges those for a
short-lived token at runtime.

Three facts from the 2026-08-05 probes shape everything in `backend/njt_auth.py`,
and each is a way a conventional poller gets this wrong:

1. **Every endpoint is `POST multipart/form-data`, and the token rides as a form
   field**, not an `Authorization` header and not a query parameter. A GET returns
   nothing usable.
2. **Minting is rate-limited below the data cap, at ten a day per account.** The
   day is an Eastern one, every attempt counts whether or not it yields a token, and
   the eleventh comes back `HTTP 500` with a JSON body whose `errorMessage` begins
   `Daily usage limit` (observed 2026-09-02). Tokens are product-scoped, so a GTFSRT
   token is rejected by the Usage API and we cannot read our own counter either: the
   cap is a known number, our position against it is not.

   **Six of the ten are committed on a quiet day**, and the deployment and the
   contract monitor share one account:

   | Consumer | Mints/day | Why |
   | --- | --- | --- |
   | Contract monitor | 4 | 6-hourly, one mint per run shared across `njt-static` and `njt-realtime` |
   | Production | 2 | `njt_auth.MAX_TOKEN_AGE_S` is a twelve-hour ceiling on holding an unproven token |
   | **Committed** | **6** | leaving four |
   | Production, at most | 4 | `njt_auth.DAILY_MINT_ALLOWANCE`, a ceiling per process per Eastern day: with the monitor's 4 it leaves 2 for an operator |
   | Contract monitor, a delayed run | +1 | GitHub starts a scheduled run late, sometimes by hours (runs 356 and 357 started at 05:00 and 12:01 UTC against the `17 */6 * * *` slots), so the 20:17 Eastern run can land after midnight and give the next Eastern day five monitor mints: with production's 4, nine of ten, leaving 1 |
   | Contract monitor, a dispatch | 0, or +1 with `njt_mint` ticked | A dispatch's first attempt mints only when its `njt_mint` input is ticked (`njt_mint_permitted`), and never with `push_test` or `issue_test` ticked (the two test rows). Unticked, both NJ Transit checks skip, naming why, and every other check runs |
   | Contract monitor, a re-run | 0 | By code since `claude/monitor-mint-guard`: a re-run never mints, whatever its event or input, and both NJ Transit checks skip, naming why. Before that, a re-run spent a mint exactly as a dispatch does: on the Eastern day 2026-11-08 run 439, a dispatch, ran three times and run 438 was re-run once, so the monitor minted seven times and production twice, nine of ten |
   | Cron drift, measured | 0 | The delay is the rule, not the exception: on 2026-11-01 and 2026-11-02 the scheduled monitor runs started 231 to 362 minutes after their slots, some slots were skipped, and the Step 0 route-group probe's first scheduled run started 4h54m after its merge. A slot is not a run time, so a run is read by its run number, and a missing one is never filled by a dispatch, which would spend a mint with `njt_mint` ticked and read no NJ Transit without it |
   | Contract monitor, a deploy day | 0 | On a deploy day the monitor runs on its schedule only: no dispatch but a push test or an issue test (the rows below), and no re-run. The deploy's cold start already spends a production mint, and the watch after it reads the scheduled runs by number |
   | Contract monitor, a push test | 0 | A dispatch with `push_test` ticked runs no check: the step after checkout fails on purpose, and setup-python, the lock install and the monitor are skipped, so it mints nothing and fetches nothing upstream whatever `njt_mint` says. Allowed on a deploy day, as an issue test is: it mints nothing and checks nothing |
   | Contract monitor, an issue test | 0 | A dispatch with `issue_test` ticked runs no check, as a push test does: the step after checkout fails on purpose, setup-python, the lock install and the monitor are skipped, and the push step sends nothing, so the issue step opens a TEST issue. It mints nothing and fetches nothing upstream whatever `njt_mint` says. Allowed on a deploy day: it mints nothing and checks nothing |

   A deploy (cold token cache), a `workflow_dispatch` of the monitor with `njt_mint` ticked, a
   fixture pull (`gen_njt_fixture.py` and `gen_njt_rt_fixture.py`, one each), or a
   genuine token expiry each spend one of the remaining four. So mints are conserved
   structurally rather than by convention: a single-flight cache turns concurrent
   callers into one mint, a token NJ Transit rejects after accepting it buys exactly
   one re-mint per attempt (a fresh one, never accepted and minted moments ago, buys
   none), and
   **a failed mint, or a fresh token NJ Transit refuses, puts the next one on a
   cooldown that every caller shares.**

   Production's own failures cannot spend past its last row: since Audit 6 (A01) a
   process stops at `njt_auth.DAILY_MINT_ALLOWANCE` (4) getToken POSTs per Eastern
   day, counted as sent whether or not they yield a token, and holds until the next
   Eastern midnight. `NJT_DAILY_MINT_ALLOWANCE` overrides it; anything but a positive
   whole number refuses to start. The count lives in memory, and that is its limit: a
   deploy is a fresh process with a fresh count and its cold mint is its own first,
   so the allowance bounds what one process spends, not what a run of deploys does.
   And it has a price: once it is spent with no token held, NJ Transit is dark until
   that midnight however soon the fault clears. That price is why the ladder's base
   is ten minutes: four failed mints fall at 0, 600, 1800 and 3600 seconds, so a
   getToken outage at deploy time that ends inside the hour heals at the next probe,
   and only one that outlasts the hour loses NJ Transit for the rest of the Eastern
   day. A process that has already minted that day has fewer probes: with one mint
   spent its last is at 1800 seconds, with two (the twelve-hour ceiling's second) at
   600. A held token keeps serving through it.

   That last clause used to promise that nothing anywhere retried a failed mint,
   which was true of `njt_auth` and false of the repository (Audit 5, F05). The
   module never retried; its three callers all had schedules of their own, so a mint
   that failed at `t=0` was attempted again at `t=20` by somebody else. Measured: **4 getToken
   POSTs in the first minute and 240 in the first hour**, which took the four spare
   mints at 40 seconds and the whole ten at two minutes. What the cooldown replaced
   it with:

   | | before | after |
   | --- | --- | --- |
   | N concurrent callers, mint failing | N attempts | **1** |
   | first minute of unbroken failure | 4 | **1** |
   | first hour | 240 | **3** |
   | a full day | 5760 | **8** |
   | a *known* daily-cap refusal | 240/hour until midnight | **1, then nothing until midnight** |

   The policy is two-armed, chosen by which failure arrived. A quota refusal holds
   until the next Eastern midnight, because that is when the answer changes.
   Everything else (transport, a non-200, an unrecognised body, and whatever bad
   credentials turn out to look like, which has never been probed) backs off from
   `njt_auth.MINT_COOLDOWN_BASE_S` (600s since Audit 6, A01, where F05 set 60s: with
   the allowance above, a short base spent the day's four in seven minutes) doubling
   to `MINT_COOLDOWN_CAP_S` (1800s, short enough that a real outage heals inside the
   hour it ends, while the allowance above lasts), and the first token NJ Transit
   accepts resets the ladder, not a mint that merely returns one. A fresh token NJ
   Transit refuses takes the same ladder from the same base (Audit 6, A01), and a
   fresh token (one NJ Transit has never accepted, minted within the two minutes one
   call can last, `njt_auth.FRESH_TOKEN_S`) buys no re-mint when it is refused, so
   each probe of that fault is one getToken POST. The ladder spaces attempts but cannot bound them
   (alone it still costs 49 a day, more than the account's ten), which is what the
   allowance above is for. The day in the table runs noon to noon and so
   spans two Eastern dates: eight is two dates' allowance, and NJ Transit's own
   refusal is never drawn.

   During a cooldown, `get()` raises `NjtMintCooldownError` **without calling
   getToken**, and an over-age token keeps serving: `MAX_TOKEN_AGE_S` is a budget
   ceiling on holding an unproven token, not an expiry, so a failed *proactive*
   re-mint must not take the layer dark. Only a *rejected* token (there is nothing
   left to serve) or a cooldown that began with no token at all does that.
   `/api/status` publishes `njt_mint_cooldown` with the seconds remaining and the
   failure that started the window. The allowance hold serves the same way, raising
   `NjtMintAllowanceError` when there is no token left: `/api/status` publishes
   `njt_mint_allowance` (`day`, `spent`, `limit`, `spent_out`), and `/healthz`
   carries `njt-mint-allowance` while it holds, degraded and never gating, for the
   reason `njt-mint-quota` is not.

   When the cap itself is hit, `njt_auth` raises the fixed string `NJ Transit daily
   mint limit reached`, `/healthz` publishes `njt-mint-quota`, `/api/status` records
   that string alone (not the "rejected our credentials" wording a refused *token*
   gets, because the credentials are fine), and the monitor's summary says the budget
   is spent rather than reporting an NJ Transit outage. There is deliberately **no**
   `/healthz` code for the backoff arm: a cooldown is not a state a restart could
   fix, and a restart would spend another mint discovering that. The full arithmetic
   lives at `njt_auth.DAILY_MINT_LIMIT` and `njt_auth.MINT_COOLDOWN_BASE_S`.
3. **An expired token is `HTTP 500` with `{"errorMessage":"Invalid token."}`, not
   401 or 403.** This is the dangerous one. A poller that classifies 500 as a server
   error backs off forever while the fix is a single re-mint; one that treats *all*
   500s as auth failures spends a mint on every real NJ Transit outage.
   `njt_auth.is_auth_error` matches that exact shape and nothing else, and the
   contract tier carries a same-class control (a genuine 500 with a different body)
   that must neither mint nor heal.

The feed itself is unusual too, and the validators are built around it rather than
around the GTFS norm: there is **no `calendar.txt` and no `feed_info.txt`**, so
service is 8,697 additive `calendar_dates` rows and staleness is answered by a
**service-date guard** (the latest scheduled service day must be today or later, in
New York local time) instead of a `feed_end_date`. The loader draws that hard line;
the contract monitor WARNs while the remaining runway is under 30 days. All 12
routes carry `route_type=113`, the GTFS *extended* Rail Service type that anything
switch-casing the classic 0-7 falls through. `shapes.txt` is present and
deliberately unparsed: it is 10 MB of the 11.1 MB payload and nothing reads it yet.

**NJ Transit's trip ids are not stable across publications either, and a train that
contradicts its join is believed.** NJ Transit numbers its trips 1 to N afresh in each
publication, and until Release 2's Step 1 a process kept the one it loaded at start (A06 on
the 2026-10-12 record). From 2026-11-12 to 2026-11-22 production held one that had been
replaced at least three times, and on the 22nd every joined train it served wore another
train's destination and number. A realtime entity's id is the train number, so where it
disagrees with the
number the schedule gives its `trip_id` the join is **refuted**: the row's number is the
entity's, its destination is the name of the stop its own update ends at, and its route is
the realtime one alone. A trip the schedule does not have takes the same destination.
Either row carries `identity` (`refuted` or `unjoined`) on `/api/njt-trains` and
`/api/njt-arrivals`; a clean join carries no such key and is served byte for byte as it
was (with one exception no publication has shown: a joined trip whose headsign is blank
is named by its own last stop too). The stop is named through the schedule held, so where
NJ Transit moves its stop ids as well the name is another station's, as every station name
then served is. The destination rule was measured rather than chosen: in the publication in force on
2026-11-22 the headsign is the name of the last stop on 1,441 of 1,441 rail trips
(`backend/tests/test_njt_drift_incident.py` holds the sampled rows). Where that stop
cannot be named the row reads the line's name and the train number, and never a bare route
id.

**NJ Transit's stop ids are not stable across publications; its `stop_code`s have
been.** Between contract monitor runs #425 (2026-11-02 21:45 UTC) and #426
(2026-11-03 06:55 UTC) NJ Transit republished with its stop ids reassigned. Joined
by `stop_code`, all 164 rail stations of the committed fixture (the 2026-09-01
capture, `0a5f251`) are in the 2026-11-06 publication: 49 kept their id and 115
moved, 99 of them by +1 to -16, 13 to five-digit ids, and three further (New Bridge
Landing 105 to 110, Roselle Park 141 to 31, Philadelphia 30th St. 126 to 1), so 95
of the capture's ids now name a different station and 20 name none. Penn Station New York went from 109 to 105 and Newark Penn
Station from 112 to 107; 109 is now North Elizabeth and 112 is Orange. The code
held on 164 of 164, across the two publications seen, which is a record and not a
promise. **Penn Station New York is `NY` and Newark Penn Station is `NP`**, and the
monitor's `njt-static` identity check keys on exactly that: the row coded `NY` must
lie within 200 m of 40.7500,-73.9924 and the row coded `NP` within 200 m of
40.7342,-74.1646, each must be the station the app serves at its id, and the PASS
line prints the id and name each carries today. Nothing the app runs holds an NJ
Transit stop id from one archive to the next, since every join is within the archive
it loaded (three fixture scripts under `backend/scripts` still name the old ids; on
the live list). Since Release 2, Step 3 an open browser tab does not either: every NJ
Transit trains answer names the stamp of the publication its rows were decoded under, a
tab whose stop table is of another publication refetches the table and replaces it, and a
reload revalidates `/api/njt-stops` (`no-cache` with an `ETag`) instead of reusing an
hour-old copy (see "The page's stamp" under Monitoring). A tab still running the page from
before that deploy holds its ids until it is reloaded, as before. The same
publication also upper-cased every stop name and trip headsign (133 of the 164
stations by case alone, 31 reworded), which the app shows in mixed case by case
alone (`njt_static.display_name`: "PRINCETON JCT." is "Princeton Jct."); added 65
light-rail rows that no trip in this feed calls at, which the app does not serve as
stations; and rewrote `routes.txt` (16 routes, Port Jervis now its own route 6,
"Port Jervis Line"). The figures in the paragraph above are the 2026-08-05 probe's
(its `shapes.txt` sentence also predates 15c, which parses the member), and the
2026-11-06 publication differs (2,063 `calendar_dates` rows, 16 routes, a 25 MB
`shapes.txt`); the fixture refresh that re-probes them is on the live list.
To compare any two captures without spending a mint:

```bash
python backend/scripts/diff_njt_stops.py OLD NEW   # each a stops.txt or a GTFS zip
```

It joins on `stop_code` and ends `VERDICT: RENUMBERED`, `RENAMED` or `UNCHANGED`.

The committed test fixture under `backend/tests/fixtures/njt_gtfs/` is generated
from the live archive, which needs credentials; nothing in CI touches the live API.

```bash
python backend/scripts/gen_njt_fixture.py   # mints once, downloads, trims, verifies
```

**This is the one feed in the repo that cannot be captured without an account,**
so its fixtures are generated by hand and committed. Until they are, the golden
tests that read them skip locally and **fail in CI** (see
`conftest.golden_fixture_guard`, which fails rather than skips under `CI=true`
precisely so dormant goldens cannot merge unnoticed). The generator fails loudly on
any drift from the probed facts, including a feed that starts shipping
`calendar.txt` or `feed_info.txt`. Eyeball the printed tables before committing,
per house rules.

The **realtime** capture (15b) is the same handoff and needs the static one first,
because the golden decodes against it:

```bash
python backend/scripts/gen_njt_rt_fixture.py   # one mint, both realtime feeds
```

**Run it at rush hour.** The probe's own words are that "the overnight numbers are
optimistic by roughly 2x", and the shapes these goldens exist to preserve only
appear under load: a trip-level CANCELED trip keeping full times on the stops it
marks SKIPPED (8% of peak Penn `stop_time_update`s), and both SKIPPED variants (238
with times, 35 without). An overnight capture is a valid feed with almost nothing in
it, and the generator refuses to write one: it checks the trap-shape counts, the
745-of-745 `entity.id`/`trip_short_name` agreement, and the header lag against the
peak numbers, and it refuses a capture that joins nothing (which is what a realtime
capture taken after the static one's schedule rolled over looks like).

The realtime run also **re-trims the static fixture** around the trips its capture
contains, so the committed pair always joins; the goldens assert a measured floor
under that. The trim itself lives in `backend/scripts/njt_fixture_trim.py` and is
shared by both generators, so the two cannot select differently.

**The Port Jervis mandate is satisfied by coverage, not by trip id order.** The
line has no route of its own (its identity lives only in `trip_headsign`), and the
trim must carry all nine west-of-Hudson stations: Suffern, Sloatsburg, Tuxedo,
Harriman Station, Salisbury Mills, Campbell Hall, Middletown NY, Otisville and Port
Jervis. Trips are chosen by what they cover, a trip that names the line is always
kept, and both route ids the line runs under stay represented. Two golden tests
assert those nine BY NAME against the committed fixture, so a fixture that violates
the mandate fails in CI regardless of how it was generated.

**NJ Transit's ADDED trips carry an empty `trip_id`.** A live capture measured 164
`trip_updates`, 128 joining the schedule, and 36 ADDED with `trip_id` `""` (164
minus 128 is 36 exactly). Two consequences the code is built around: the join
floor's denominator is trips that CLAIM to be scheduled (SCHEDULED and CANCELED),
since ADDED trips are definitionally unjoinable; and train identity falls through
`trip_id`, then `entity.id`, then position, because dozens of extras sharing the
empty string would otherwise collapse into one train on exactly the disrupted
nights extras are running. An extra is named by its own last stop, as any trip the
schedule does not have is.

`getVehiclePositions` is deliberately never fetched, parsed, modelled or captured;
the numbers behind that are at the poller registry in `backend/pollers.py`.

## Scaling

The deploy must run a **single uvicorn worker** (the default; no `--workers`
flag). `bus_static` keeps its index status and partial flag as per-process
state: with multiple workers, each would download and build the bus route
index independently, and a worker whose build partially failed would 404
routes that another worker indexed fine. Route geometry itself is read from
the shared on-disk cache, so data wouldn't corrupt — but going multi-worker
would need a file lock around the index build (so one worker builds while
the others wait) and workers re-reading the manifest instead of trusting
their own build result. The static-GTFS warmups (subway, railroad) keep their
loaded tables and their loading/ready/failed status in per-process memory too,
so the same single-worker assumption applies; the on-disk zips are shared and
downloaded last-writer-wins.

### Upstream and timing overrides

Every upstream endpoint, five cadence constants, the static refresh's two periods
(`NJT_REFRESH_PERIOD_S`, six hours, NJ Transit's; `PUBLIC_REFRESH_PERIOD_S`, one hour, the
subway's, each railroad's, PATH's and the ferry's), and the on-disk data root can be
overridden by an environment variable, and each override defaults to the literal
it replaced, so setting nothing changes nothing. The app refuses to start on a refresh
period that is not a positive number. `SEAM_NAMES` in `backend/env_seams.py` is the
complete list, and `backend/tests/test_env_seams.py` pins every default by value.

Deliberately NOT overridable, so the list is not mistaken for "every constant":
the per-refresh and per-attempt deadlines, the backend's own staleness threshold,
the alert retention cap and feed deadline, the download deadline, and the bus route
index's max age (no static archive has one since Release 2, Step 4b). None is needed by a
contract scenario, and an unused knob is still a supported surface.

Two of these are ordinary operational levers that predate the rest (`PATH_RT_URL`,
`FERRY_RT_BASE`): pointing a feed at a mirror is a legitimate thing to want. The
rest exist so the C6 contract tier can run the real backend process against a
controlled upstream simulator with every cadence compressed, which is the only way
to test the composite the three layers form rather than each layer alone.

### Static archives cannot destroy their own last-known-good

Every static GTFS download stages, validates, then promotes. The download lands
in a temp file beside the cached archive, that staged file is validated with the
loader's own parsers, and only a passing archive is renamed over the cache. A bad
upstream publication (a truncated zip, an HTML error page saved as `.zip`, a
`stops.txt` with headers and no rows, a damaged deflate stream) is deleted at the
stage file and the cached archive keeps serving, byte-untouched.

**One rule in every loader** (the subway's since `claude/a02-publication-validation`,
the other four's since `claude/static-rule-siblings`). The validator is the loader's
own parser: each member the load reads is read at validation through the reader the
load uses, so "valid" means "the load will read it", in the parser's own words when it
will not. The cached check is the publication gate: the archive already on disk passes
the same gate a new publication must, at every load, off the serving loop, and a cache
that fails it is treated as absent and re-downloaded rather than served or parsed. A
decorative member, one whose only reader degrades without it, takes the two-mode rule
instead of the gate: the subway's `shapes.txt` and NJ Transit's `shapes.txt` (the
route lines) and the railroads' `stop_times.txt` (the routes-per-station index). The
residual arm, which discards a cache the load cannot read, is the backstop for bytes
that changed after their check, never the first line. A usable cache is served whatever
its age, and the process checks an archive that came from one at once (Release 2, Step 4b);
the 30-day limit is the bus route index's alone, until the design's Step 4d gives it a
refresh.

**The two-mode rule.** A publication whose decorative member does not draw (or index),
or is absent, is refused when a schedule whose own member draws is there to keep, which is
the one a running process serves while its refresh judges the next; otherwise (a cold start,
which is every deploy, since the data directory does not persist, and which downloads only
where no cache is usable; or a refresh of a schedule that is itself without the layer) it is
promoted, since nothing is lost: every station serves without what that member gave, and the
archive's `static_archives` entry names the member under `degraded_members` with the
parser's reason (for the subway `/healthz` also carries `subway-lines-degraded`). The cached
check asks the decorative gate of the cache too and records its failure there, so a
later start over such a cache still says what it serves without. The state stays until
a later promotion whose member reads. For NJ Transit that is the running process's own
refresh (Release 2, Steps 1 and 2, `docs/design/static-refresh.md` 6.1 and 6.2): it checks
its publication every six hours, again when its schedule comes within 30 days of its last
service day and when it passes it, and at once when its own trains say the schedule is not
theirs (a behind run of trains whose numbers contradict their trip ids', a MISS run of trip
ids the schedule lacks, a stop run of stop ids it lacks or of speeds no train makes, each
read off the trains poll's own decode), then 10, 20 and 40 minutes later and every hour for
as long as any of them holds; and it takes a new one itself under the same two-mode rule: a
damaged decorative member is refused while the lines now serving draw. A publication the
trains are not on yet waits for them. So a corrected NJ Transit publication is picked up
within six hours with no deploy, and one the trains are already on within the hour.

**The subway's, LIRR's, Metro-North's, PATH's and the ferry's are checked every hour**
(Release 2, Step 4b), by the same worker, which makes all six archives' checks one at a
time. The hour runs from the last check's end, jittered 0.9 to 1.1 so the five do not stay in
step (`PUBLIC_REFRESH_PERIOD_S`), and a check also falls due when a schedule comes within 30
days of its last service day and when it passes it. A check is one conditional GET, carrying
the `ETag` and `Last-Modified` the publisher last sent with the publication held, so while
nothing has changed it costs headers and no body. A changed publication goes through the
cold start's own gates and the refusals only a refresh makes (bytes after the archive's end
or before its start, a member named twice, a decorative member that does not draw over one
that does, a build that serves no station or makes nothing of a decorative member its gate
passed, and a build that would leave riders none of something they are being served), is built
off the serving loop, and is swapped in by one assignment, with no restart. **What is serving
is never replaced by nothing:** a table with no entry left; an attribute no entry of it has any
more, such as every station's name, every line's colour or the mark on every accessible dock; no
station with a route; no station that can be placed, a latitude and a longitude both; no line
that can be drawn; no two subway stations joined by a transfer; no subway platform that can be
placed, which is where every train is drawn; no order of PATH's stations under a direction,
which is what its trains glide by; or for the ferry no trip whose route is on record. Those
nine are counted and no more, and it is about loss alone. A table cut to half is taken, and so
is a value that is there and wrong; and where the schedule serving has none of it either,
nothing is lost and the publication is taken too. A check that is refused or fails leaves the
schedule serving and the cache file untouched, and the next comes an hour later. So a corrected
publication of theirs is picked up within about an hour with no deploy. A railroad system whose
archive failed at the cold start, the other's loaded, is tried again alone on the warmups'
backoff schedule until it loads. The bus route index is still built only when a process starts,
until the design's Step 4d.

The cached check is the loader's own verdict on the cache at the start of that attempt,
read once with each gate. That verdict does not tell a bad archive from a bad machine:
`validate_archive` turns every exception raised while it reads an archive, `OSError`
included, into a validation failure, so a disk or filesystem fault during the check reads as
"the cache does not draw" at the decorative gate and as "no cache" at the always-gate
(`cached_archive_draws`, `backend/static_shared.py`). Today that costs nothing, because
there is no cache across a deploy to lose. **A note for the branch that gives the data
directory a persistent volume:** there the cache is the thing worth keeping, and a transient
fault at the check would force a download over a good cache (at the always-gate), promoted
though its decorative member does not draw, or name NJ Transit's lines degraded while they
draw (at the decorative gate), so that its refresh no longer keeps them over a publication
without them. That branch has to tell the archive's own errors from the environment's at the
check before it trusts the mode. Every other table (stations, trips, calls, transfers,
routes, the service calendar) refuses in every mode when the load cannot read it, and the
floors past that differ by loader: the subway also refuses an empty calls table and one that
does not join (one call of a routed trip at a stop that folds to a station), NJ Transit an
empty one, and PATH and the ferry only ask that theirs read, so a start promotes a calls table
that reads and joins nothing there, with an empty routes-per-station index, and a refresh
refuses it over a schedule whose index serves.

That makes one state deliberate and worth recognizing: a group can be `ready`
while its schedule is behind its publisher's. That lasts until the next check, at most about
an hour for the five checked hourly and six for NJ Transit, and past it only while the
checks are refused or fail, or NJ Transit's are deferred or held back; `static_archives` in
`/api/status` is where the reason shows. The converse is equally deliberate: with no valid
cached archive, a failing download is `failed`-and-retrying and never `ready`. Ready always
means "serving validated data".

## Monitoring

`GET /api/status` returns an always-200 operational snapshot: per-feed cache
freshness — both `age_s` (since this server last polled) and `feed_age_s` (how
stale the feed's own content was at poll time) — the last recorded poll error
if any, the bus route index state, the static subway GTFS age, and each static
group's warmup state (`subway_static` / `railroad_static` / `path_static` /
`ferry_static` / `njt_static`: loading, ready, or failed-and-retrying). `njt_static`
has a **fourth** state, `not-configured`, which is what a deployment without NJ
Transit credentials reports: no credentials means no network attempt of any kind, so
nothing is failing and nothing is retrying, and an operator reading `failed` would
otherwise go looking for a broken upstream that does not exist. Beside those,
`static_archives` reports each ARCHIVE held or downloaded in this process (`subway`,
`railroad_LIRR`, `railroad_MNR`, `path`, `ferry`, `njt`), and any whose cache the cached
check found without its decorative member: why the last download was rejected, how many
have been rejected since, and which decorative members the archive now serving lacks. An
entry is there whenever a schedule is held, downloaded in this process or not (NJ
Transit's since Release 2, Step 1, the other five's since Step 4a): `last_promoted_at` is
the instant the schedule now serving was swapped in, and `generation` names that schedule
(its `sha256`, its `content` digest, its `service_through`). The entry of a schedule held
also carries its refresh's fields (NJ Transit's since Step 1, the other five's since Step
4b), which say what the last check did and when the next is due (`last_checked_at`,
`last_check`, `last_check_trigger`, `last_refresh_error`, `consecutive_failures`,
`next_check_at`, `held_back_since`, `held_back_content`, `interlock_counts`,
`last_build_memory`, and since Step 2 `last_good_at`, `refresh_failing` and
`held_unjudged_since`, the end of the first of an unbroken run of holds no decode could
judge (Q21's bound promotes one timer period after it; null where the hold on record was
judged or there is none: ruling O, Claude's sixth pass on PR #165)); an archive that holds
no schedule carries those fields null. The four that are the interlock's (`held_back_since`,
`held_back_content`, `held_unjudged_since`, `interlock_counts`) are NJ Transit's alone, null
on the other five always, and `last_check_body_bytes` is the other five's alone: the body
bytes the last check received, 0 where the publisher answered that nothing had changed, and
null after a transfer that failed and after a cold start's assignment. Beside
`static_archives`, `python_version` is the interpreter serving
(`degraded_members`: the
subway's `shapes.txt`, each railroad's `stop_times.txt`, NJ Transit's `shapes.txt`,
named at the promotion that took them degraded and at the cached check of a cache that
fails its decorative gate; PATH and the ferry have none and report it empty).
A group state answers "can I serve this system"; these answer "which schedule am I
serving it from, since when, and, where a download was tried and failed, why no newer
one", which together make the deliberate
ready-but-stale state legible. The `alerts` entry reports the alert poll's `age_s`, its
last error if any, the `active` alert count in the index, and `suppressed_planned`
(not-yet-active planned work the last poll held back), so upcoming service work is
visible even though it is excluded from `/api/alerts`. It also carries per-system
health under `systems` (each alert feed's last-decode time, whether its alerts are
currently `retained` from a down feed, and any current error) plus a
`degraded_systems` list: one of the alert feeds going down is a successful
poll overall, so its alerts are carried forward (bounded by an activity re-filter
and a retention cap) rather than silently deleted, and this is where that partial
outage shows. A system's error names **what actually failed** (a connect error, an
HTTP status, a per-feed deadline, an undecodable body), sanitized the same way every
other recorded detail is, so a partial alerts outage is diagnosed here rather than in
a log search. It is the upstream's own words only for failures classified as the
upstream's: anything unexpected inside the alerts gather publishes its exception
TYPE and sends its traceback to the log, the same split `/healthz`'s unclassified
refresh failures already make, because an arbitrary exception's text is arbitrary
and this response is public. One entry can also carry `served_empty`, the single SUCCESS worth a
sentence: NJ Transit's zero-byte 200 meaning no active rail alerts (see **The strict
parse boundary**). It is null on an ordinary decode and null on a failure, and a
served-empty system is never in `degraded_systems`, because it decoded.

`railroad_positions` carries, per railroad system, what the position ladder did with
its vehicles on the last decode (contract 6.3, section 3.4 of
`docs/design/freshness-contract.md`): `reported` (drawn at its own GPS position, the fix
within 90 s), `estimated` (placed from a prediction within 90 s because its own fix is
older), `qualified` (its own position, older than 90 s and within 600 s, or undated),
`placed` (from a prediction within 600 s, plus a vehicle whose own coordinate the
railroad box rejected, which N2's fallback places from its trip update whatever that
prediction's age) and `suppressed` (nothing honest left to draw, so no marker at all:
its own fix is past 600 s and no prediction within 600 s can place its trip, and that
includes a box-rejected vehicle whose fix is past 600 s and whose trip nothing can
place). One vehicle is in no count: a box-rejected coordinate whose trip nothing can
place and whose fix is within 600 s, which is no marker and was not withheld for its
age. It is a sibling of `railroad_feeds` rather than part of it, read
off the same per-system blocks `/api/railroads` serves, and a failing system keeps the
counts of its last decode. On the committed captures LIRR is 27, 6, 11, 0 and 24, and
Metro-North, whose positions are not age-gated, 33 reported. The contract monitor reads
this key and prints it per system (`production:railroad-positions`, described under the
monitor below), so a day with trains withheld is legible without opening the map.

`GET /healthz` is the readiness probe (Railway's healthcheck points here). It
returns 503 when the app can't serve fresh data: no feed is fresh, the bus route
index build has failed, or the subway static load has failed (and is retrying).
It stays healthy as long as **at least one** feed is fresh, so a misconfigured
key (which only stops the bus feed) doesn't take down an otherwise-working subway
map. A still-**loading** static group or bus index during cold start does not
flap it (the load runs in the background, off the healthcheck critical path);
only the failed states, which retry, degrade it until a retry succeeds. Railroad
static failure is deliberately lenient (a system that fails degrades to GPS-only)
rather than a healthz reason. That leniency is per system, not absolute: a load
where *every* railroad system came back empty is treated as a failed attempt and
retried as a group that is not ready. One system down beside the other is `ready`, and
the system that is down is tried again alone, on the same schedule, until it loads
(Release 2, Step 4b).

Beside `status` and `reasons`, the body always carries `degraded`: the
machine-readable classification the contract monitor reads, and a **superset** of
what drove the status code. **The status code has exactly one platform reader, and
it stops reading once the deployment is live.** Railway calls `/healthz` while a
deployment is being promoted and, in its own words, "does not monitor the
healthcheck endpoint after the deployment has gone live"; it restarts a container
on a process exit, under the separate restart policy, not on a probe. So a 503
answered by a running instance blocks nothing and is seen by nothing on the
platform side, and `degraded` riding a 200 is the only channel that reaches
anything watching a live deployment. That is what the superset is for. One of its
codes is not a sickness at all: `njt-mint-quota` says this instance spent NJ
Transit's ten mints for the Eastern day, so that layer is dark until midnight with
nothing broken upstream. It never gates the 503, because the only thing a 503 could
do is fail a promotion, and a promotion that fails is retried into a fresh process
that mints again and spends one more of the ten it is reporting. It clears itself
on the next mint that succeeds.

Another code reads what riders are shown rather than what a feed did, and tells an
operator at an operator's threshold rather than a rider's. `observations-qualified`
says some system has served riders nothing current for ten minutes: every arrival row
it serves is more than 600 seconds old (the contract monitor's own header band, where a
rider's board has said "as of" since 90 seconds), undated where its provider dates
rows, or of no known provenance; or it has been failing for longer than the retention
cap, which has dropped its rows. That second half is aged from the system's last
successful decode, so it holds on every poll of the outage, not only the one the cap
fires on. And a system serving no row at all is named from its block: quiet while it
is healthy (an empty feed overnight is ordinary), named once it has been failing for
more than the same 600 seconds since its last decode, or, never decoded, since the
process first tried it (Amendment 1's Q5). A deployment where NJ Transit is not
configured never polls it and is never named for it. It is not
`feed-content-stale`, which is about one endpoint's feed header lagging, and the two
occur independently. It never gates either: old upstream data is a property of the
world, not of the build. Two limits are known. A feed already failing when a new
process comes up reaches the code only ten minutes after the process first polls it,
which for every family but the railroads waits for that family's static data to load,
so a quiet probe inside that time is not proof of recovery (`/api/status`'s
`subway_feeds`, `railroad_feeds`, `path_feeds`, `ferry_feeds` and `njt_feeds` name a
failing feed at once), and a sparsely served LIRR late at night can trip the code with
nothing wrong.

One more is read off the subway lines being served. `subway-lines-degraded` says the
subway group is `ready` and no route line it serves draws (none has two points). The
usual cause is a cold start promoting a publication whose `shapes.txt` draws nothing,
which it does rather than leave no subway at all, and then
`static_archives.subway.degraded_members` names the member and the parser's reason: the
process takes a publication whose lines draw at its first hourly check after upstream
serves one, with no deploy (Release 2, Step 4b). When that is empty, the lines failed to
load from an archive that draws, which every check then reads as `unchanged`, and a redeploy
restores them, or upstream's next publication does. It never gates, because the usual fault
is in upstream's publication rather than in the build, and the monitor's `subway-static`
check `WARN`s on that publication from upstream's side, through the app's own geometry gate,
so whoever reads the run knows whether upstream serves lines that draw yet.

And one is read off the subway's route-to-group table. A station board names the feed
groups the station expects, read from its static routes through that table
(`SUBWAY_ROUTE_GROUPS` in `backend/feeds/subway.py`, one row per route, written from a
committed capture of which feed carries which route), so a route the table lacks is a
station that may not name a dark group on its board. `subway-route-unmapped` says the
static routes index lists such a route, or a live subway group has served one since the
process started. `/api/status`'s `subway_unmapped_routes` names each route and where it
was seen (the feed groups that served it, and `static` for the index), and the contract
monitor prints them in a `WARN`, one of the two recognized codes that warn rather than
fail, because what it asks for is a table row in the next deploy. Only a deploy can add the
row, so a route a live group has served holds the code for the life of the process; one that
the index alone lists holds it while the publication held lists it, which a refresh can
change (Release 2, Step 4b). It never gates.

The other is read off the NJ Transit trains themselves. `njt-schedule-behind` says the
schedule the process holds is not the one its trains run to, by one of three witnesses
(Release 2, Step 2; the design's 3.8), each held for decodes at least ten minutes apart with
none between that said otherwise: the behind run, at least five trains and at least a
quarter of those that could be checked carrying a number other than the one the schedule
gives their trip; the MISS run, five or more trip updates not marked ADDED whose trip id the
schedule lacks, ten percent or more of those running (2026-11-03's shape, when the ids
overlapped the held ones nowhere and nothing mismatched); and the stop run, five or more
trips calling at a stop id the held table lacks, or five or more measured pairs of calls
faster than 250 km/h under its places making a quarter or more of the measured pairs.
`/api/status`'s `njt_evidence` names which (`raised_by`) and when each run began. Riders are
shown the trains' own words meanwhile, and a train the schedule cannot speak for that the
stop witness marks reads its line and number rather than a station the held table names.
The refresh is what loads the current schedule: the start of each run triggers a check at
once, and the rungs follow while any holds. A Redeploy is not the cure, and whether to send
one is Ben's recorded decision (the runbook below). It
never gates: the probe that could refuse a
build is answered by the process that has just loaded it. A failed poll neither starts,
lengthens nor clears a run, and nor does a decode too thin to say (for the behind run fewer
than five trips to check, or fewer than five contradictions making up a quarter or more;
for the MISS run any decode that checks fewer than five or counts a miss; for the stop run
any decode that measures no pair, calls at an absent stop, or is at or past a quarter on
fewer than five fast pairs), so the code stands through an
outage and a quiet night until a decode says otherwise. `/api/status`'s `njt_feeds` carries
the counts behind it for the last decode, each kind its own: `joined`, `checked` (joined,
with a train number on both sides to compare), `number_mismatches`, `no_identity` and
`repeated_identity` (they were one number, `cross_check_failures`, until 2026-11-22); and
since Step 2 the witnesses' `running`, `added`, `missed`, `absent_stop_trips`,
`absent_stop_calls`, `measured_pairs` and `fast_pairs`, with `witness_error` naming any fault
that kept them from counting, which costs the poll nothing: the rows are the decode's. The
thresholds are provisional, on one snapshot, which is why the counts are served. The
contract monitor warns on the code, names the witness, and lets `production:njt-schedule`
decide what it means.

And one says the refresh cannot do its job. `static-refresh-failing` (Release 2, Step 2; the
design's Q4) is one code for any of the six archives (Step 4b). It is raised for NJ Transit
when three checks in a row have been refused or have failed, when no check has completed for
more than three timer periods (18 hours at six, leaving out time under a hold
`njt-mint-allowance` or `njt-mint-quota` names, and counting time deferred outside one), or
when the schedule held has passed its own last service day. A check the interlock holds back
is a check that completed, so a lead of the realtime over the schedule endpoint raises
nothing here. For each of the other five it is raised on the first two alone, at their own
period, so the second is three hours; a schedule past its last service day raises nothing
for them, since PATH has served one since 2026-06-01. It never gates.
`static_archives.<archive>` names the arms that hold (`refresh_failing`: `failures`, `age`,
`expired`), and so whose refresh the code is about, beside what the last check did
(`last_check`, `last_refresh_error`, `consecutive_failures`, `last_checked_at`) and when the
last good check ended (`last_good_at`, where the age arm runs from). The contract monitor
fails on it and names those archives, and warns in a run whose own static lines refused or
could not download every one of them, which those lines then fail.

**Deployment invariant: the first retry rungs must fit well inside the healthcheck
window.** A failed static warmup retries on a backoff schedule
(`STATIC_RETRY_SCHEDULE_S` in `backend/main.py`, currently 15s, 30s, 60s, then 300s
steady, each with ±10% jitter), while `railway.json` sets `healthcheckTimeout` to
300s. The schedule as a whole is unbounded on purpose (it keeps retrying a genuinely
down upstream forever, at the 300s steady rung); what has to fit in the window is the
*early* part, so that a transient first-attempt failure gets more attempts before the
deploy is judged. Concretely, the first two retries are scheduled 15s and then 30s
after the attempt before them fails, so with attempts that fail fast (a refused
connection, a DNS miss, the cold-start case these rungs exist for) both land inside
300s. The retry interval used to be a flat 300s, which matched the window exactly and
so gave a cold-start blip no real second chance at all. Note the *sleeps* are what
this schedule governs: a slow attempt can still consume the window on its own, which
is `STATIC_ATTEMPT_DEADLINE_S`'s job to bound, not this one's.

The coupling runs both ways: lengthening the early rungs requires raising
`healthcheckTimeout`, and lowering `healthcheckTimeout` requires shortening them.
`backend/tests/test_api.py::test_static_warmup_retries_land_inside_the_healthcheck_window`
reads the timeout straight out of `railway.json` and fails on either mistake.
`railway.json` is JSON and cannot carry a comment, so this is the note of record.
(Distinct from `STATIC_ATTEMPT_DEADLINE_S`, which bounds how long a single attempt may
run rather than how long to wait between attempts.)

While a static group is still loading, its decorative endpoints
(`/api/subway-stops`, `/api/subway-routes`, `/api/railroad-stops`,
`/api/railroad-routes`) return 503 rather than an empty list, so a browser never
takes an empty payload for an answer during a cold start; a failed group serves `[]`
with `no-cache` and no stamp, so a later retry is picked up.

**The page's stamp (Release 2, Steps 3 and 4c).** A static answer names the publication it was
built from, and a live answer the publication its rows were decoded under, so an open page
can tell when its tables are behind. The stamp is the first 16 hexadecimal digits of a
generation's `content` digest (`static_archives.<archive>.generation.content` in
`/api/status`), and for AirTrain of the sha256 of `data/airtrain_jfk.json` as the process
read it at startup; one function makes it (`static_shared.stamp`). The stops and routes
endpoints of the subway, the railroads, PATH, the ferry and NJ Transit, and
`/api/airtrain`, name it in an `X-Static-Generations` header (`njt=0123456789abcdef`). The
railroads' two are built from two archives and name each one held, the LIRR's first
(`railroad_LIRR=..., railroad_MNR=...`), or the one alone while the other has not loaded.
NJ Transit's and AirTrain's have done so since Step 3, the rest since Step 4c;
`/api/bus-route/{route_id}` names none until the design's Step 4d. Each of the eleven has
two URLs:

- **the bare URL**, served `Cache-Control: no-cache` with a strong `ETag` made of the stamp
  and a hash of the body as sent, so a reload revalidates (a conditional request answers
  304 with no body) instead of reusing an hour-old table, and a deploy that changes the body
  of an unchanged publication changes the `ETag`. For up to an hour after the deploy that
  brings this in for a system, a browser that fetched the bare URL in the hour before can
  still answer a reload from that copy, served `max-age=3600` and unstamped; the page then
  refetches on that system's first live answer, which names a stamp the copy does not;
- **the stamped URL**, `?g=<stamp>` (the stamps in the header's order, joined by a hyphen),
  served `public, max-age=3600`, since it names one publication for its whole life (the
  railroads', one of each). On the ten a live answer can name, a `g` naming the publication
  the system's rows were decoded under, while a newer one is live, is answered with that
  publication's table (for the railroads, system by system), its
  own stamp in the header and its own `ETag`, under `no-cache` (a conditional request for it
  answers 304): the server still holds it, and a page whose tables are newer than the rows
  (one loaded between a swap and the next decode, or after a promotion while the trains poll
  decoded nothing) takes the rows' tables and opens their boards. Only the live publication's
  stamped URL keeps the hour. A `g` naming any other publication, or malformed, is answered
  with the live one under `no-cache`, its stamp in the header, and once the rows move on the
  old publication's `g` is one of these; `g` is never echoed. The stamp names the
  publication and not the build, so for up to an hour after a deploy that changes a payload,
  a stamped URL can serve the older body, as every static URL could before.

A loading endpoint is still a 503 and a failed or unconfigured one still `[]` under
`no-cache`, neither stamped. Each system's vehicles answer carries `static_generations`
(`{"njt": "<stamp>"}`; `/api/railroads` names each system by itself), the stamp of the
publication its rows were decoded under, and each station's board the stamp of the one
publication it is answered from: its rows', or the live one for a station only the live one
names, whose board then has the station's name and no departure until a poll decodes under it.
`/api/alerts` carries, for each system with an alerts feed and a stamped archive (the bus has
none until Step 4d), the stamp of the publication the server held when
that system's own alerts response arrived, in the poll that last decoded it (read as that
response arrives, never once the poll's slower feeds have landed), so alerts fetched before
a swap keep the stamp they were fetched under, through failed polls too, an undecodable
response included, and are never joined to the new tables; a stamp that is not there (no
response yet under a held publication) is left off. An assignment of an archive that alerts
wait on, a first one or a replacement, has the alerts poll fetch at once where
its next scheduled fetch is 25 s away or more, time enough for the slowest feed and a margin, and moves
no scheduled one unless it outlasts both, so `/api/alerts` names the new publication ordinarily within a second or two of it, and
where nothing fails within 65 s, but for NJ Transit's as follows. Such a fetch never mints: it asks NJ Transit with the token the trains
poll is using, and where there is none to use, which a token past its twelve hours is with nothing
failing, or it is refused, NJ Transit's name comes with the next scheduled fetch, 100 s at the outside. A board asked with a `g`
other than the stamp it is answered from answers **409** (`no-store`, that stamp in its header,
a fixed sentence), never the departures of whichever station the id names now. A railroad
board's `g` is its own system's stamp; it also takes both systems' joined by a hyphen, judged by
its own system's half, which is what the page from before Step 4c asks by and a tab open since
then goes on asking. A board asked with no `g` is answered as before, so a tab still running the
page from before Step 3 behaves as it did. If a stamp, a
validator or a body cannot be made, the endpoint answers its body unstamped under
`no-cache`, logged once per publication.

What an open tab does at a swap, of any of the six archives: when a live answer names a stamp
its tables do not hold, the page refetches that system's two tables at the stamped URL, once each
per stamp, builds the new stations, coordinates, lines and arrivals URLs, and swaps them in at
once, saying nothing of the swap (at the station open in the panel, an alert that came or cleared with
it is said once, after the station's new board has answered or failed). An open board moves to the same station's new entry (matched by name
and system, never by id alone, since a renumbering hands ids to other stations), and one
whose station is gone closes as the rider's own close does. The page joins nothing across two
publications. For NJ Transit: while its stops table and a trains answer name different stamps,
a train is drawn where the server placed it and links no station, it follows the track only where its
routes table names the trains' stamp too (otherwise it glides in a straight line from stop to
stop, as it always has without route geometry), and while its tables and `/api/alerts` name
different stamps, or `/api/alerts` names none while its tables name one, NJ Transit's alerts are
left off its stations. The banner is not a join and is unchanged; it carries the alerts that
name no route and no stop. So after the server's cold start, NJ Transit's alerts stay off its
stations until the server's first NJ Transit alerts response that arrives with the schedule
loaded (normally that of the fetch the schedule's loading starts) and the page's next alerts poll after it, and longer
while NJ Transit's alerts feed is failing; the banner carries NJ Transit's agency-wide alerts
throughout. A station's own route ids (its tags, its chips and their names) join the routes
table only while the stations table and the routes table name the same stamp, never under a
board's or a train's: while one of the two has reloaded and the other has not, those lines are
drawn as a route the table lacks is drawn (a chip on a search row already on screen keeps its colour
where the routes table is the one that has landed).

The other four systems follow the same rules, and one thing a rider can see comes with them. From
a swap or a cold start until `/api/alerts` names the new publication and the page has read it, that
system's stop and route alerts are off its stations, as NJ Transit's are above. Where nothing else is
failing that is ordinarily about the page's own minute, and at most that and 65 s on
the server before it, whose alerts fetch waits for its slowest feed, 20 s at the outside, and can have to
wait for one already under way and then for the next scheduled one. For NJ Transit the server's part is up to 100 s where the
server has no token it can use without asking for a new one, which is the longest it has been since Step
3. It is longer in three cases. **A server that starts
with no copy of a system's schedule, as each deploy and Redeploy does, while its publisher is down**
has no schedule to name: in a tab already open, that system's station alerts are off for the whole
outage. **While a system's own train or boat feed fails after
its archive was swapped,** the page's tables stay with the rows it is still served and the alerts name
the newer schedule: off until the feed is back. **After a rollback to a release from before Step 4c,**
`/api/alerts` names no schedule but NJ Transit's: in every tab that was open while Step 4c's server
answered, the other systems' station alerts are off until the tab is reloaded, and reloading it ends
it. The banner is unchanged in all three. (The rarer cases, each needing more than a swap to go wrong or
lasting one poll, are in the design's 6.4, "Step 4c: known gaps at merge".)

A routes table's landing redraws its system's trains and boats, so between the poll that names a new
stamp and that system's tables, which it asks for at once, they are drawn for a moment as ones the
table does not know (a route's id for its name and code, on the neutral colour), and a subway train cuts
straight to its next stop instead of following its track. The subway key stands as drawn for that moment,
with the route the rider pressed, the lines it lights and keyboard focus where they were. A tab open across
Step 4c's deploy, which goes on running the page from before it, draws them so for one poll, about
15 s, at its first poll after the deploy, with no swap.

A static answer that names its publication and is empty is taken: a publication that draws no line
lets the replaced one's lines go. And it is asked past, at the bare URL, at that system's every poll
until an answer carries something, because a server that started on a damaged copy names the same
stamp once the copy is repaired. A loader asks with whichever stamps it has, so a page opened while
one railroad alone has loaded can still ask for the tables that railroad's rows were decoded under.

The feed envelopes (`/api/buses`, `/api/subways`, `/api/railroads`) carry
`fetched_at` (this server's poll time) and `feed_timestamp` (the feed's own
content time: oldest across the subway feeds for `/api/subways`). For
`/api/railroads`, `feed_timestamp` reflects LIRR's feed-generation time; MNR
publishes a lagging shared header clock that does not track publish time (it is
copied onto every vehicle too, while the GPS positions are live), so it is not
used as a freshness signal. The frontend judges staleness from the difference of
those two server-side values, so the browser clock never causes false "stale"
warnings.

#### The strict parse boundary

Every realtime decoder in the app goes through one parser, `feeds.parse_feed`. It exists
because `FeedMessage.ParseFromString(b"")` SUCCEEDS: it returns an uninitialized
message with no header and zero entities and raises nothing, so an HTTP 200
carrying an empty body used to decode as a healthy feed that happened to be quiet.
That cleared the standing error and replaced live data with an empty generation, in
every decoder, making a silent upstream failure indistinguishable from a real lull.

`parse_feed` rejects an empty body, a malformed one, a body truncated mid-message,
and one that parses without a feed header, raising `FeedDecodeError` (a subclass of
protobuf's `DecodeError`, so every caller's existing routing carries it). It does
NOT reject a feed that is validly empty: a header with zero entities is real data,
and what that means stays each decoder's business. The ferry feed genuinely empties
overnight, and that empty still replaces its boats, while an empty BODY is now a
failed poll that keeps last-known.

**The one exemption, and it is one feed's alone.** NJ Transit's *alerts* endpoint
answers HTTP 200 with a zero-byte body when it has no active rail alerts (observed
2026-09-07 across a full day, corroborated against njtransit.com's own Travel
Alerts page and against the contract monitor's independent fetch). So for that feed
only, a zero-byte 200 is classified *before* the parse, as a served state meaning
zero alerts: it decodes, its retained alerts are released, its `fresh_at` advances,
and `/api/status` says so in words rather than leaving "no alerts" and "no feed"
looking alike. A dead endpoint could send those same bytes, and this rule cannot
tell the two apart; the price is accepted because the alternative fails the alerts
poller and the six-hourly monitor on every quiet night, and a permanently red
monitor is a muted one. Nothing else moves: a zero-byte body from any other alert
feed is still a failure, and **one byte of garbage from NJ Transit is still a
failure**. `feeds.njt_alerts_served_empty` carries the rule, and it keys on the feed
and on emptiness precisely so it cannot widen in either direction. Note it is a
different shape from the same producer's *TripUpdates* feed overnight, which is a
13-byte header-only message that `parse_feed` accepts unchanged.

Failures route at each source's own granularity: one poisoned subway group, alert
feed or railroad system degrades only itself (and surfaces through the per-system
block below), while the single-feed sources record a failed poll and keep last-known.

Per-ENTITY junk is deliberately not this boundary's business: a feed whose header is
valid but which carries one unusable entity is still served, and the decoders skip
that entity as they always have. The parser judges the body.

KNOWN GAP: the contract monitor has its own parse for the checks that only count
entities, so the bus and ferry realtime checks (which invoke no production decoder)
still read an empty 200 as a healthy quiet feed. The subway, railroad, PATH and
alerts checks run the production decoders and so inherit the strict parse, and the
`njt-realtime` check (which is where NJ Transit's alerts feed is read, since it
answers only a POST) inherits the exemption above along with it: a zero-byte alerts
body passes there and is named in the check's summary, so a quiet night and a busy
one do not produce the same line.

#### Per-system freshness

An envelope's own `fetched_at` means "this poll ran". It says nothing about any
one upstream system, because a partial failure (one subway feed group down, four
of five alert feeds decoding) is still a SUCCESSFUL poll that advances it. The
aggregate endpoints therefore also carry a `systems` block, one entry per
subsystem (`/api/subways`: the 8 feed-group keys, `/api/railroads`: LIRR and MNR,
`/api/alerts`: the 5 alert systems), each reporting that system's own last decode,
whether its last poll succeeded, and since when its data has been carried forward.
The two timestamps diverge exactly when something is wrong, and that divergence is
the signal. The subway blocks also list the routes each system's served data
covers, because a subway train names no feed group and the client needs the join
to know which markers a stale block describes. The railroad blocks also carry
`positions`, the counts `/api/status` publishes as `railroad_positions`, because the
rider's status line has to say how many trains the map is no longer drawing and the
client never fetches `/api/status`; every other block serves it null.

A failed system's data is carried forward for up to `FEED_RETENTION_MAX_S` (600s)
rather than vanishing, and the client renders it as what it is: dimmed markers, an
"as of Xm ago" line in the popup, a status line that names the degraded system
("railroad: MNR as of 6m ago" while LIRR stays quiet), and a glide that FREEZES
instead of dead-reckoning a marker forward on a dead feed. Past the cap the data
goes and only the block remains, still reporting the outage, so the disappearance
stays explained. Retention and that rendering are deliberately coupled: see
`FEED_RETENTION_ENABLED` in `backend/cache.py` for why the flag must never move
without them.

Since contract 6.3 every vehicle marker is also judged by its OWN observation, the
`observed_at` its row carries, and not only by its system's age. A marker whose own
fix or prediction is more than 90 s old is dimmed, and its popup and accessible name
say how old ("live GPS, as of 5m ago", "scheduled position (no GPS), as of 15m ago"),
even inside a feed that is decoding normally; a train drawn from a prediction stops
gliding at that point rather than dead-reckoning from it. A marker's accessible name
is re-derived whenever its dimming is, so it gains that age on the same animation tick
that dims it. Every popup and name also says how its position was obtained, from the
served `provenance`, except a fresh bus or ferry fix, which adds nothing (silence means
current there, as it always has): "live GPS" on the
railroad, "estimated from a prediction" for a train placed between two stops from a
fresh prediction (LIRR's estimates, and NJ Transit's in-transit trains), and
"scheduled position (no GPS)" for one placed at a stop (subway, PATH, NJ Transit and
the railroad's placements). A railroad
train the position ladder drew nothing for appears nowhere on the map and is counted
instead. That count rides the status line rather than raising it: whenever the railroad
line is already rendering for some other reason it gains a clause of its own
("LIRR 24 trains not shown, last seen over 10m ago"), and on a healthy railroad it says
nothing. Withholding is LIRR's steady state rather than a fault, since the committed
evening withholds 24 of 68 with nothing wrong, so a clause that could raise the line
would raise it on every poll and paint the status bar in the error class every day, which
is the devaluation section 3.2 of the contract exists to prevent. The count is still
published on every railroad block, on `/api/status` and in the contract monitor's summary,
which is where a count nobody has a threshold for belongs. The same rule and the same
reason keep "MNR position age unavailable" riding the line and never raising it, because
Metro-North dates none of its positions on any day. While a failed railroad's rows are retained, each train
keeps the glyph and the glide it had before: a placement stays hollow and holds still
where its glide stopped, rather than wearing the GPS glyph at its next stop.

The single-feed sources (buses, PATH, ferry) carry no `systems` block. The client
synthesizes a one-system block from their envelope `fetched_at` and
`feed_timestamp`, so they go through the same staleness, dimming and freeze rules
rather than being exempt for having one feed. Every block also carries its own
content clock (`feed_timestamp`, contract 6.1), and the client ages each system by
its own: one subway group whose provider is ten minutes behind dims and is named
alone, rather than handing its lag to the seven current groups through the
envelope's one number.

The station boards (the arrivals popups and the station panel) qualify each ROW by
its own age rather than the board by the age of our poll. Every served prediction
carries `observed_at`, the provider's clock for it, and the board ages it as
`served_at - observed_at` plus the time since: past 90 seconds the row reads "as of
{age} ago" beside its countdown, a carried-forward row reads "showing last known",
and a row whose provider normally dates it but did not reads "age unknown".
Metro-North dates no prediction at all, so its current rows say nothing about age
(a carried-forward row still reads "showing last known", aged by its system's last
poll) and its board says "Metro-North prediction age unavailable" only on the line
that already reports a stale poll. On a board served by several subway groups, a lagging group's rows
are qualified and a current group's are not. The rules and their vocabulary are
section 3.2 of `docs/design/freshness-contract.md`.

### The runbook: the read before a deploy, and the Redeploy

Release 2's design, 4.10, with Step 2's rulings of 2026-12-10 and Step 4b's ("Open at the
build", items 69 and 74). A deploy is a cold start: it downloads all six archives again and keeps
nothing it held, and it has no interlock to judge an NJ Transit publication by the trains.
So **before any merge Railway deploys, and before a hand Redeploy**, read `GET /api/status`
and `GET /healthz` and go ahead only when all six hold:

1. `static_archives.njt.last_check` is `unchanged` or `promoted`;
2. `static_archives.njt.held_back_since` is null (no hold in force, whatever the last check
   read: a cold start would load the publication the interlock is holding back);
3. `static_archives.njt.last_checked_at` is no older than six hours, one of NJ Transit's timer
   periods;
4. `/healthz`'s `degraded` names neither `njt-mint-quota` nor `njt-mint-allowance` (a cold
   start must mint);
5. no publisher is refusing: `subway_feeds.failed`, `railroad_feeds.failed`,
   `path_feeds.failed`, `ferry_feeds.failed` and `njt_feeds.failed` are all empty, and the
   newest scheduled monitor run's static lines show no publisher unreachable, which that run's
   conclusion answers when it is `success` and the run is a first attempt (a static line that
   finds its publisher unreachable is a `FAIL`, and a run with any `FAIL` ends in failure; a
   re-run never mints, so it can conclude `success` having asked NJ Transit nothing). It answers
   for NJ Transit only while the monitor's two NJ Transit secrets are set, and a run that
   concluded in failure answers nothing by its conclusion, so its log is read (the running
   process holds a good generation of every archive and keeps serving it through a
   publisher's outage, where a cold start into that outage serves nothing of that system
   until the publisher answers: on 2026-12-10 NYC Ferry's whole host answered 503 for hours);
6. each of `static_archives.subway`, `.railroad_LIRR`, `.railroad_MNR`, `.path` and `.ferry`
   that holds a generation reads `last_check` `unchanged` or `promoted`, and `/healthz`'s
   `degraded` does not name `static-refresh-failing` (a refused check means the publisher is
   serving something a refresh keeps out, which a cold start would load whole, load with less
   than is serving now, or not load at all; a failed one means the publisher is not answering
   this process). This one holds from Step 4b's own merge on, so the read before that merge
   is the first five.

Otherwise wait: for a check that reads so, and under a mint hold for its end, the next
Eastern midnight plus 60 s. If the deploy cannot wait, it goes ahead as a choice, and the
values read and the choice are recorded in that merge's pull request.

**The read is the merge's own**, or the Redeploy's. It is taken in the minutes before it, and
taken again if any archive's `next_check_at`, as the read gave it, has passed before the merge
or the Redeploy: a check the read did not see can have started a hold, promoted a publication
that the read's values do not show, or been refused. From Step 4b's merge on that is six
clocks, `static_archives.njt`'s and the other five's, which come round every hour.

**The Redeploy for NJ Transit's refresh** (Railway's Redeploy, not Restart, whose keeping of
the data directory is not measured), by ruling L (Ben's decision, 2026-12-11; Claude's fifth
pass on PR #165), which supersedes rulings F, G, H and K.

The Redeploy for NJ Transit's refresh is Ben's recorded decision. Nothing licenses it: no
monitor line, no clause of this runbook, no session.

The default is to wait. While the refresh is working (`last_check` reads `unchanged`,
`promoted`, `held_back` or `refused`, and `next_check_at` is not more than ten minutes past),
its next check is the cure: it judges what NJ Transit serves with one body and the interlock.
A cold start has no interlock and loads whatever NJ Transit serves at that moment, which no
read can see in advance. And a Redeploy costs about half a minute to two minutes to the first
promotion, and one cold mint.

The question arises only where the refresh is not curing itself: `/healthz` names
`static-refresh-failing`, or `last_check` reads `deferred` and stays so, or the refresh has
stopped (`next_check_at` more than ten minutes past with no check since).

The read, taken twice a minute apart, and again after `last_checked_at` moves where a check
may be in flight (a deferral re-runs only once a token can be borrowed, so after a refused
token it waits for a new mint, looked for at each decode and every 60 s, and not for the next
decode: the fifth review round's F10, the outside review's replay of it, and the sixth outside
review's P3), and recorded: `/healthz`'s codes; `static_archives.njt`'s
`last_check`, `last_check_trigger`, `last_checked_at`, `next_check_at`, `last_refresh_error`,
`consecutive_failures`, `refresh_failing`, `held_back_content`, `held_back_since`,
`held_unjudged_since`, `last_good_at`, `interlock_counts`, and `generation`'s `content` and
`promoted_at`;
`njt_feeds`' counts; and the newest scheduled run's `production:njt-schedule` line, with
whether that run vouches for its download where the line is a `FAIL`, the only verdict that
says (a `PASS` or `WARN` says nothing of the run's own download, and the record says so).

What weighs against a Redeploy, each named with the review that found it, as considerations
for the decision and not as clauses:

- a hold on record (`held_back_content` not null), whatever its content (the third outside
  review's P1, and the fourth review round's F2);
- a promotion since the run's download (`generation.promoted_at` later than the download time
  the line prints; Step 2's ruling 1);
- a run that does not vouch for its download (the fourth outside review's two cases, rulings
  I and J);
- a `last_check` of `refused` (the fourth review round's F3): a cold start may refuse the same
  bytes and leave NJ Transit with no schedule, where a framing refusal, bytes after the end,
  bytes before the start or a member named twice, is one a cold start accepts, and then loads
  a file the worker still refuses;
- `consecutive_failures` that refusals helped reach (the fifth review round's F1: the
  `failures` arm counts both, so read which the last checks were): `static_archives.njt`
  shows the last check only, so two refusals and a failure read there as three failures do,
  and the checks before the last are read in the worker's log, where each logs
  `NJ Transit static check (<trigger>): <outcome>` with its error (the sixth outside
  review's P3);
- an alarm that has outlasted its trigger: `njt_feeds` no longer reading behind while the code
  is still named (the fourth outside review's second case);
- counts served by a poll that has stalled (the fourth outside review's smaller finding);
- and a held-back check alone ("the trains are not on this publication yet") is never the
  case: a Redeploy would load the very publication the interlock is keeping out (Q21).

Two rules stay rules. Conditions 4, 5 and 6 of the read before a deploy apply to it (its first
three are read, recorded and weighed above, not applied): under a mint hold it waits for the
hold's end; while a publisher refuses, NJ Transit's usage limit included
(`last_refresh_error` reads "NJ Transit getGTFS usage limit reached"), it waits; and while one
of the other five archives reads `refused` or `failed`, or its `refresh_failing` names an arm,
it waits. `static-refresh-failing` named for NJ Transit's refresh alone, each of the five's
`refresh_failing` empty, is the question this Redeploy answers and does not stop it. And
what is recorded, in a day-one record in the ledger (`docs/reviews/audit-2026-10-12.md`) on a
docs-only close-out branch: the values of the reads, the run (its number, databaseId and
`created_at`), the decision either way, and the day-one read after a Redeploy. A Redeploy has
no pull request; "that merge's pull request" is a deploying merge's place only.

**For another archive** (the subway, the railroads, PATH, the ferry, whose publications a
running process checks every hour and takes itself since Step 4b; and the bus index, which
it does not refresh until the design's Step 4d): if its publication is good and the process
will not take it, the Redeploy is the cure, under the same read before a deploy, its sixth
condition read so:

- **for the archive being cured** the sixth is read, recorded and weighed, not applied, as NJ
  Transit's first three are at NJ Transit's Redeploy: its `last_check`, `last_refresh_error`,
  `consecutive_failures` and `refresh_failing`;
- **for every other archive** it applies. `static-refresh-failing` on `/healthz` is one code
  for six archives, so read each archive's `refresh_failing` before saying whose it is: the
  code stops the Redeploy only where another archive's names an arm;
- **the publication is checked independently first**: the newest scheduled monitor run's static
  line for that archive downloaded it and passed the app's gate;
- **what is weighed is `last_refresh_error`**, because a cold start has only its own gates. A
  publication a refresh refused for its framing (bytes after the archive's end or before its
  start, a member named twice) a cold start loads whole; the framing is judged first, so that
  refusal says nothing of what else is wrong with it. One refused for a decorative member
  that does not draw, or for having none of something the schedule serving has ("the build has
  none of these, and the schedule serving has:" and their names), a cold start loads with less
  than is serving now, so the Redeploy is a loss there and not a cure, though the monitor's
  static line may pass it; where the publisher dropped the thing on purpose and the publication
  is right, that Redeploy is how it is taken, as Ben's recorded choice. Where it names the
  ferry's accessibility marks (`stops.wheelchair`), the docks go on being served as the old
  publication marked them, so the marks are checked against the operator before the Redeploy
  takes the publication or they are left standing. One the always-gate refuses a cold start does
  not load at all;
- **a `failed` check is not a publication the process will not take.** It means the publisher is
  not answering this process, and a cold start that meets the same answer serves nothing of
  that system. There the Redeploy waits for a check that reads `unchanged` or `promoted`, or
  goes ahead as Ben's recorded choice.

It is recorded where NJ Transit's is: a day-one record that opens a docs-only close-out
branch, with the read's values and the choice.

### Live upstream contract monitor

The test suite is hermetic: golden fixtures pin every decoder against captured
bytes, so a green pipeline proves the code still parses yesterday's data but says
nothing about whether the live feeds still look like those captures. A moved feed
URL, an upstream schema change, a dead community bridge, or an expired static feed
would all pass CI and only surface as a broken map in production.

`backend/scripts/contract_monitor.py` closes that gap. On a schedule
(`.github/workflows/contract-monitor.yml`, every 6 hours plus manual dispatch) it
fetches every upstream source and the production deployment (`/api/status`,
`/healthz`, `/api/njt-routes`, one subway arrivals board, and `/api/railroads` when
`production:healthz` names the railroads past the app's content cutoff), and decodes each
upstream with the **same** production functions the app runs (`feeds._decode_feed`,
`_decode_railroad_feed`, `_decode_path_feed`, `_decode_alerts`, the
`path_static` / `ferry_static` / `railroad_static` / `static_data` parsers), so a
pass means the real code paths still work against today's data. Each static check
also runs its loader's own publication gate over the archive it fetched and `FAIL`s
on a refusal, in the gate's words: that is a publication the next deploy's cold start
would not serve, so the mode would be off the map until upstream republishes. Each check reports
`PASS`, `WARN`, or `FAIL`: `FAIL` means a human should look today, `WARN` is
notable but expected in some conditions. Judgements are banded, not exact, and
know which emptiness is normal (railroads run thin overnight, the ferry is closed
at night, zero active alerts is good news), so the monitor does not flap. It fetches
each source once with a single retry before declaring a failure, and sends the
community-hosted PATH bridge and NYC Ferry feeds the app's courteous User-Agent.

**Under the job summary's table, one line says which alarm the run sends, and why**
(Release 2, Step 2, owed since PR #162): `Alarm: none` for a run with no `FAIL`; `Alarm:
quiet` with the feeds the upstream-only verdict names; or `Alarm: loud` with its count of
`FAIL`s, and, where `production:healthz` on `feed-content-stale` is the run's only `FAIL` and
the run is loud all the same, the verdict's reasons, which no other surface shows. It reads
the verdict and changes nothing in it.

**Every static line ends with the archive it downloaded** (Step 0 of
`docs/design/static-refresh.md`), on every verdict and after its reasons, in the run log
and the job summary:

```
archive sha256=<hex> content=<hex> bytes=<n> etag=<text> last_modified=<text> trailing=<n>
```

- `sha256`: of the bytes as received, never of a copy of them.
- `content`: the SHA-256 of the archive's members as its central directory lists them:
  each member's name, CRC-32 (8 lowercase hex digits) and uncompressed size, the triples
  sorted and written as compact ASCII JSON, so no member's name can pass for two members.
  The exact recipe is the design's 3.1. Two zips of the same members have equal `content`
  however they were written, so a new `sha256` with the same `content` is the same
  publication packed again. `unreadable` when `zipfile` cannot open the bytes.
- `bytes`: the size of the download.
- `etag`, `last_modified`: the response's `ETag` and `Last-Modified`, `none` when it sent
  none. Each keeps only the characters its kind of header uses, anything else printed as
  `?`, and at most 128 of them, so a header cannot break the job summary's table, forge a
  field or flood the line.
- `trailing`: how many bytes follow the archive's end, found by asking `zipfile` on the
  interpreter running the monitor, `0` for none (`unreadable` when `content` is, which is
  exactly when `zipfile` cannot open the bytes).

The railroad line prints one for each system, `LIRR archive ...` and `MNR archive ...`.
`njt-static` adds `members` (each member's uncompressed size, at most 20 named, with how
many more) and `rows` (the data rows of `trips.txt`, `stop_times.txt` and
`calendar_dates.txt`). All of it is read from the download the line already made, so it
costs no request and, for NJ Transit, no mint: the archive comes once, on the run's one
token. A line with no download (unreachable, a failed mint, a skip) prints none. The push
carries each `FAIL`'s reasons alone: the hashes would fill most of its 3,000 bytes and
crowd the production lines out.

The workflow is separate from CI and is triggered only by its schedule and manual
dispatch, never on push or pull request, so it can never gate a merge. A `FAIL`
exits non-zero, which fails the run; `WARN`s surface in the logs and the job
summary without failing it.

**A failed run reaches the operator's phone by one of two routes.** GitHub's own
scheduled-failure notifications are one channel, and in the NJ Transit republications of
2026-11-27, 2026-12-02 and 2026-12-04 they did not once reach the operator in time (the
alarm's note in `docs/reviews/audit-2026-10-12.md`). So two steps at the end of the job run
only when it has failed. First, **the push** posts one message through
[ntfy](https://ntfy.sh) (`backend/scripts/monitor_push.py`; Q5 (a) of
`docs/design/static-refresh.md`):

- **After a `FAIL`:** titled `nyc-transit-live monitor: N FAIL`, one line per `FAIL`
  in the monitor's order as `name: detail`, each detail cut at 600 characters, the
  whole within 3,000 bytes (whole lines drop from the end, and a line says how many),
  and the run's link last. The monitor hands its `FAIL`s to the push in a file under
  `runner.temp`, named by `MONITOR_PUSH_FILE`.
- **After a failure that left no `FAIL` lines** (setup-python or the lock install
  failed, or the monitor stopped or could not write them): titled `nyc-transit-live monitor:
  did not finish`, with the run's link.
- **Never after a `WARN` alone,** and never after a green run.

Every push is ntfy's priority 4, `high`, but an upstream-only one (below), and opens the run
when tapped. The step has a
two-minute timeout and makes two attempts at most. The second comes only after no
response, a 429 or a 5xx: after the response's `Retry-After` when that is 30 seconds or
less, never when it is longer, and after five seconds when there is none. A refusal's
warning line names the limits ntfy sent with it (`Retry-After`, `RateLimit`,
`RateLimit-Policy`, each through a strict character allowlist and cut at 100 characters),
so the log says which allowance ran out and for how long. The step has no
`continue-on-error`: the run is red already when it starts, and a push that was not
delivered, for any reason, marks the step red too.

**Amended 2026-12-06 (`claude/monitor-upstream-quiet`): an upstream-only failure is quiet.**
A run is upstream-only when all of these hold: `production:healthz` is its only `FAIL`; that
line's failing codes are exactly `feed-content-stale`, with no unrecognized code; for every
feed `/api/status` serves with content past the app's own cutoff (`cache.FEED_STALE_AFTER_S`,
90 s, imported rather than copied, so it is the probe's own edge), production's poll is fresh
and carries no error (the feed's `last_error` and its family block's `failed`); and the
monitor's own read of that upstream in the same run also finds its content past that cutoff,
while production holds content no older than that read (its content clock, `fetched_at` less
`feed_age_s`, is not before the header the monitor read: a production stuck behind a stale
upstream is loud). Only the subway (the eight group headers `subway-realtime` reads, the oldest standing for the
feed as production's own fold takes it) and the railroads (the LIRR header `railroad-realtime`
prints, for the system `/api/railroads` names) have such a read, so a stale PATH, ferry, NJ
Transit or bus feed is never upstream-only. One pure function, `upstream_only`, decides it and
gives its reasons. Ben chose quiet for it, as Claude's brief for this branch records: the run
stays red and its lines are unchanged; the push goes at ntfy's priority 2, `low` ("No vibration
or sound. Notification will not visibly show up until notification drawer is pulled down.",
docs.ntfy.sh, read 2026-12-06), titled `nyc-transit-live monitor: upstream only: ` and the
feeds (`railroads (LIRR)`), its message the `FAIL` lines and then the verdict's reasons; and
when that push is not delivered, the issue step makes no request at all, prints one line and
exits 0, so that run reaches neither route and its red push step is what shows it. A verdict in
the push file not exactly as the monitor writes it, or beside any `FAIL` but
`production:healthz`, is read as none, so the push is loud. Every other failure is exactly as loud as before, its push file and payload
byte for byte. So that the verdict can be read on its face, `production:healthz` now names,
whenever it reports `feed-content-stale`, each feed past the cutoff with its poll age and its
content age at that poll, and for the railroads the system, as production serves them:
`degraded: feed-content-stale; content past the app's 90s cutoff: railroads (LIRR) polled
11.1s ago with content 171.9s old`. A name outside the app's closed sets (the six feeds, the two
railroads) is counted, never quoted. The case: since about 05:54 UTC on 2026-12-06 the LIRR's
public feed has published in snapshots about ten minutes apart with no vehicle records, and
production, polling it correctly, raised `feed-content-stale`, so every scheduled run went red
on `production:healthz` and pushed at high priority for something no deploy can fix. Run 496
(id 47699033744, scheduled, on `23aaff0`) printed `PASS  railroad-realtime: 2 feeds decoded,
direction inference ran; LIRR header 208s old, newest entity clock 208s old` beside `FAIL
production:healthz: degraded: feed-content-stale`, and pushed `1 FAIL` at high priority. Claude's
read at 01:53 UTC on 2026-12-07, as the brief records it: three fetches 8 s apart
byte-identical, the header and the newest trip-update clock both 01:51:06 UTC, 107 trip
updates and 0 vehicles; production's `feeds.railroads` at `age_s` 11.1 and `feed_age_s`
171.9; `/api/railroads` LIRR positions all 0, Metro-North 27 reported.

**Why a push can be refused for hours.** ntfy.sh counts an anonymous sender's messages by
IP address, 250 a day, and GitHub's hosted runners send from addresses other projects
share, so whether a push goes depends on which address the runner drew. Run 495
(2026-12-06 07:44:55 UTC), the first real `FAIL` after the push was built, sent nothing:
`monitor push: nothing sent: HTTP 429, then HTTP 429`. The measurements are in the design's
3.6.

Then, when the push was not delivered, **the issue** (`backend/scripts/monitor_issue.py`),
except for an upstream-only run (above), for which it makes no request.
The second step runs only when the push step failed, and opens a GitHub issue assigned to
the repository's owner (`GITHUB_REPOSITORY_OWNER`, read at run time), its body mentioning
them. GitHub's phone app pushes both, with its notification settings for "Assignments to
issues or pull requests" and "Direct mentions" turned on. The issue:

- **is titled** `nyc-transit-live monitor: N FAIL, and the push did not reach the phone`
  (or `nyc-transit-live monitor: did not finish, and the push did not reach the phone`);
- **starts with the mention**, says the push was not delivered, links the run, and gives
  the `FAIL` lines inside a code fence longer than any backtick run in them, so upstream
  text cannot mention anyone, draw a link or load an image in a public issue (each detail
  cut at 2,000 characters, the body within 60,000 bytes);
- **is closed by the operator when the failure is dealt with.** Until then, a later failure
  whose push is not delivered comments on it, mentioning the owner again, instead of
  opening another. It is found by its author, `github-actions[bot]`, and a hidden first
  line, so no label has to exist.

When GitHub refuses the assignee, the issue is opened without it and the mention still
notifies. A red issue step means nothing reached the phone by either route, and its warning
names GitHub's status and message.

Both scripts import only the standard library, so they still run when the lock install is
what failed. Three cases reach neither route: a failed checkout, since neither script is on
the runner yet; a job that fails before its first step runs (at "Set up job", or with no
runner); and a cancelled run, which is not a failed one.

Config:

- `MONITOR_STATUS_URL` (a repository **variable**) is **required**. Set it under
  Settings -> Secrets and variables -> Actions -> Variables. Either form works: the
  deployment's base URL (`https://your-app.up.railway.app`) or the full status URL
  (`https://your-app.up.railway.app/api/status`), with or without a trailing slash.
  Leaving it unset is a `FAIL`, not a skip: an unmonitored deployment must not be
  able to look the same as a healthy one.
- `MONITOR_SKIP_PRODUCTION` (a repository **variable**, any non-empty value) is the
  deliberate way to run without a deployment, for a fork or a local
  `workflow_dispatch`. It yields a `WARN` that says the skip was explicit. The
  principle: silence must be chosen, never defaulted.
- **Which runs may mint**, decided by `njt_mint_permitted` from the run's own
  `GITHUB_EVENT_NAME`, `GITHUB_RUN_ATTEMPT` and `MONITOR_NJT_MINT`, before any token is
  built. A scheduled run's first attempt mints. A dispatch costs **0** unless its
  `njt_mint` input is ticked (Actions, Contract monitor, Run workflow, or
  `gh workflow run contract-monitor.yml -f njt_mint=true`), and **0** with `push_test` or
  `issue_test` ticked, whatever `njt_mint` says, since neither test runs a check. A re-run costs **0** by
  code, whatever its event or input: a second read is a new dispatch, never a re-run. A
  run by hand (`python scripts/contract_monitor.py` from `backend/`, with the
  credentials in the environment) mints only with `MONITOR_NJT_MINT=true`. A run that
  may not mint reports both NJ Transit checks as a `WARN` that names the reason and the
  budget, and every other check runs as usual. So a re-run never re-checks NJ Transit: a
  run that went red only on NJ Transit turns green on its re-run, both lines skipped, while
  the first attempt's `FAIL` and its notification stand. One exception since Release 2, Step
  2: where production's `/healthz` names `static-refresh-failing` and the first attempt's
  `njt-static` refused the publication, that attempt graded the code a `WARN`, and a re-run,
  with no download of its own to say the gate refuses it, `FAIL`s `production:healthz` on it.
  To read NJ Transit again, dispatch with `njt_mint` ticked.
- `MTA_BUS_API_KEY` (a repository **secret**): when set, the monitor also checks
  the keyed bus feed. The key rides as a query parameter and every error string is
  scrubbed, so it never reaches the logs. When unset, the bus check is skipped
  with a `WARN`.
- `NJT_USERNAME` / `NJT_PASSWORD` (**environment** secrets, on an environment named
  `monitor`): when set, the monitor also checks NJ Transit's credentialed RailData
  static feed. **Environment secrets, not repository secrets**, which means the job
  must declare `environment: monitor` for them to resolve at all; the declaration is
  in `contract-monitor.yml` with the reasoning beside it. The environment is
  deployment-branch-restricted to `main`, so a context with no access to it gets no
  credentials and the `njt-static` check WARN-skips naming the two missing variables.
  That degradation is the design, not an accident: a fork or a pull request context
  reports NJT as skipped rather than failing or silently checking nothing. The
  scheduled runs always fire on the default branch, so they are always on the
  permitted side of that restriction.

  When they *are* set the monitor **mints exactly one token per run** that may mint
  (four a day at the 6-hourly cadence). NJ Transit's mint rate limit sits below its data cap at
  **ten a day per account** (observed 2026-09-02), and the monitor shares that
  account with production, which spends two more from its own twelve-hour token
  ceiling. Four plus two is six of the ten before any deploy, dispatch or fixture
  pull, so `check_njt_static` mints once with no retry and reuses that token for the
  archive fetch, rather than leaving conservation to the shared retry helper. A run
  that meets the cap reports `mint failed (NJ Transit daily mint limit reached)` on
  both NJ Transit checks instead of an anonymous `HTTP 500`.
- `NTFY_TOPIC` (a repository **secret**, set by hand under Settings -> Secrets and
  variables -> Actions -> Secrets): the ntfy topic the push goes to, the one the ntfy
  app on the operator's phone subscribes to. **On ntfy.sh every topic is public and its
  name is its only protection**, so its value is never written in this repository, a
  log, a pull request or a commit message. The push carries it only inside the JSON body
  it posts to `https://ntfy.sh/`, never in a URL, prints nothing built from it, and its
  step maps it and no other secret. Surrounding whitespace is stripped, and then only
  ntfy's topic alphabet is accepted, `[-_A-Za-z0-9]` up to 64 characters. Unset or blank,
  the push step prints a warning, sends nothing and is marked failed, so the issue still
  opens: a deleted secret must not silence both routes. The one exception is an
  upstream-only run (above), which opens no issue, so its red push step and that warning
  are all that show it. ntfy.sh allows 250 messages a day
  per sending address, which on a hosted runner other projects share (above), and caches a
  message 12 hours for a phone that was not connected.
- `GITHUB_TOKEN`: nothing to set. The issue step uses the job's own token, for which the
  job is granted `issues: write` beside `contents: read`; the step maps it and no other
  secret, and the checkout keeps no copy of it on disk. Its allowance is "1,000 requests per
  hour per repository" (GitHub's REST documentation), so it shares nothing with other
  projects on the runner's address.
- **A push test**: dispatch the workflow with `push_test` ticked (Actions, Contract
  monitor, Run workflow, or `gh workflow run contract-monitor.yml -f push_test=true`).
  It runs **no check**: a step straight after checkout fails on purpose, and
  setup-python, the lock install and the monitor each carry
  `!inputs.push_test && !inputs.issue_test`, so nothing upstream is fetched and nothing is
  minted. The run ends red at that step, and
  the push step sends `nyc-transit-live monitor: TEST push`, which is how the push is
  seen working in the real job without a real failure. If that TEST push is not
  delivered, the issue step opens a TEST issue instead. It costs no mint and is allowed
  on a deploy day (the mint table).
- **An issue test**: dispatch the workflow with `issue_test` ticked (Actions, Contract
  monitor, Run workflow, or `gh workflow run contract-monitor.yml -f issue_test=true`).
  Like a push test it runs **no check**, fetches nothing upstream and mints nothing. The
  push step sends nothing and is marked failed on purpose, so the issue step runs exactly
  as it does after a refused push, and opens an issue titled `TEST nyc-transit-live
  monitor: a test run, nothing failed`, assigned to the owner and mentioning them. A TEST
  issue is never the alarm issue a later failure comments on: close it once it has been
  seen. It costs no mint and is allowed on a deploy day (the mint table).

The production section's bands are deliberately two-tiered so the red light stays
meaningful. A static group in any state but `ready` is a `FAIL`, because a mode
that is not ready is dark for riders. A feed's poll age is a `PASS` under 10
minutes, a `WARN` from 10 to 30 (upstream blips at that scale recover on their
own), and a `FAIL` past 30.

Two things are a `FAIL` immediately rather than aging into a threshold, because
they are deploy regressions rather than upstream moods: no feeds reported at all,
and an age that is present but unusable (a non-number, or a negative value, which
means the deployment's clock stepped). A feed reporting a **null** age has simply
never had a successful poll, which is not the same thing and is only a `WARN`: a
deployment with no bus API key serves `buses.age_s = null` forever by design, and
failing on it would paint a healthy map red on every run. When **every** feed is
null, though, nothing has ever polled, the cache never populated, and that is the
broken startup, so it fails.

The production section also reads one surface a rider sees: the subway arrivals
board at Forest Hills-71 Av (`G08`, served by the ACE, BDFM and NQRW groups, with the
E and F stopping there around the clock). `production:board-clock` requires the
board's content clock and ages each contributing group as `served_at` minus that
group's own `feed_timestamp`, on the same 10-minute edge as the upstream header
check: every contributor past it is a `FAIL`, some is a `WARN`.
`production:board-contributors` holds the board against the monitor's own upstream
read of the eight subway headers, each aged at the board's own `served_at` so both
sides of the comparison share one instant: when one contributing group is really aged
and another is current, the board must give them different clocks, and an aged and a
current contributor carrying the same `feed_timestamp`, in either direction, is the
fold and a `FAIL`. Distinct clocks pass whatever their ages (a group that recovered
between the two reads carries its own new clock), and a contributor the board itself
reports failed or retained is named as not judged, since it carries its last-known
clock by design. A board that serves rows with no content clock is a `FAIL` on both
lines, because every rider qualifier built on that clock would be unwatched; a
contributor the board names as never decoded in the deployment's process (`fetched_at`
null and `ok` false, which also leaves the board's own content clock null) is not a
missing clock but a state of its own, named on both lines and a `WARN` on
`production:board-clock`. An empty board is judged by its blocks, in the freshness
contract's four states, and is always a `WARN`: fresh and empty, every contributor
reporting, says there is nothing to judge; a board whose every contributor is failed or
never decoded is a different `WARN` naming each, because its "No trains" says nothing
about service; and failing contributors among reporting ones, and on
`production:board-clock` stale ones, are named beside the first. A board that could not
be fetched is a `WARN` too, since `production:status` already fails a deployment that is
down.

`production:railroad-positions` reads the ladder's counts (`railroad_positions`, the
sibling key described above) and prints them per railroad on every arm, as
`LIRR 27/6/11/0 drawn, 24 not shown`: the four numbers are section 3.4's steps in order,
reported, estimated, qualified and placed, and the last is how many trains the deployment
withheld because nothing honest was left to draw. That last number is the point of the
line. A deployment that stops drawing a quarter of a railroad is healthy by every other
check here, since the feeds decode, the headers are fresh and the statics are ready, so
without this an operator would have to open the map to find out.

**No count moves this line off `PASS`,** including a railroad drawing nothing at all, and
that is a decision rather than an omission. Twenty-four withheld LIRR trains is what the
committed evening looks like with nothing wrong, so a band on the withheld count would
`WARN` on every run, and a monitor that flaps is one an operator learns to ignore. The
honest band is the one open question 1 of `docs/reviews/audit-2026-09-05.md` asks a week
of deployed measurement for, and it is not guessed at here. Severity for the railroads
stays where it already is: `railroad-realtime` fails a feed that will not decode, and
`production:healthz` carries `observations-qualified`. The only `WARN`s are about the
payload rather than the railroads: a release older than contract 6.3 serves no such key, a
deployment that has not yet completed a railroad poll serves an empty map, and a block
whose counts cannot be read is reported while the systems that can be read still print.

`production:njt-schedule` asks whether the NJ Transit schedule the deployment holds is the
one its trains run to, which nothing here could before 2026-11-22: `njt-static` and
`njt-realtime` read the schedule the run downloads, which is always new. It puts the app's
own threshold (five, and a quarter of the checked trips) to production's counts and then
asks whether this run's own decode of the same feed, which it already made, so it costs no
request and no mint, is clean: fewer than one in four of its checked trips contradicted.
Production over it and this run clean is a `FAIL`, "the refresh did not take: production's
schedule is behind NJ Transit's publication", naming what production's refresh last did
(`static_archives.njt`'s `last_check`, `last_checked_at` and `last_refresh_error`). The line
says what it read and instructs nothing (ruling L, Claude's fifth pass on PR #165): every
`FAIL` of either arm ends its opening with one of two clauses, decided by one function for
both, "this run vouches for its download" or "this run does not vouch for its download" and
why. This run vouches where its decode is clean, its own witnesses were read, and the app's
interlock, asked beside production at its strongest (the second arm's question, below),
would not hold its download back: it misses fewer than three running trains that are not
ADDED (Claude's fourth pass on PR #165, rulings I and J), and it leaves no call at a stop id
its schedule lacks (ruling N, Claude's sixth pass on PR #165); and, the monitor's own
addition, its own stop witness is not past its threshold, its share of fast pairs included.
Otherwise the clause gives this run's own counts, the rule's in the rule's order and then the
addition's: its calls at a stop id its schedule lacks, its misses, its stop witness's trips at
such a stop id and its fast pairs, or that its witnesses read nothing. Either way
the line is a `FAIL`, production being behind, and that alarm stays loud; the two instants
and two contents print. Against a production that publishes no refresh fields, a release
before Release 2, it opens with what it reads, "production's schedule is behind NJ Transit's
publication", and the same clause. This run not clean either is a `WARN`: NJ Transit's
realtime feed and its own schedule endpoint disagree, as run 445 caught them doing on
2026-11-10, and a cold start would load a schedule that disagrees too. Production over it on
a run with nothing to set beside it is a `WARN` that says so. So is production over it when
the app's own gate refuses the publication the run downloaded (`njt-static` `FAIL`s on
that, and a cold start onto it would serve no NJ Transit). A production decode too thin to
judge is a `PASS` that says so, and a `WARN` beside twenty or more trips this run checked,
which is a schedule without them; one that joined twenty or more and could check less than
half of them is a `WARN`. Counts the verdict needs and cannot read are a `WARN`, and an
unreadable other count turns a `PASS` into one. Every arm that has counts prints them.

A second arm reads production's two witnesses as the first reads its mismatch count, row for
row (Claude's pass on PR #165, item 2): the MISS witness past the app's threshold (five or more
trip updates not marked ADDED whose trip id the schedule lacks, a tenth or more of those
running), or the stop witness past it (five or more trips calling at a stop id the held table
lacks, or five or more measured pairs faster than 250 km/h making a quarter or more), each set
beside this run's own read of the same feed against the schedule it downloaded, read against
the stops a generation of that schedule serves (the ones a scheduled trip calls at), the table
production's witnesses read. It first asks of this run's decode what the first arm asks: one
that checked too few trips, or less than half of what it joined, is nothing to set beside
production, and one that disagrees with its own schedule is NJ Transit at odds with itself,
each a `WARN` for every witness production is past; only beside a clean decode is a witness
read. This run under it (fewer than three such misses, kept as ruled: one or two misses on a
clean decode is a measurement, and a process started on that download starts no MISS run; for
the stop witness, a read that would end a stop run in the app: no trip at an absent stop id,
and under a quarter of at least one measured pair fast) is a `FAIL`, "the refresh did not
take", naming the witness, both sides' counts and what the refresh last did, its opening
ending with the same clause as the first arm's, whether or not this run vouches (ruling L, on
the fifth review round's F3: until then a download the interlock would hold back made this
arm a `WARN`, so with the code named no line failed and no push was sent). The clause asks
the worker's rule itself, with production read at its strongest throughout (Claude's third
pass on PR #165, item 2, ruling E, and Claude's fourth pass on PR #165, ruling I): the live
side is this run's own decode at its best, its `checked` with no mismatch, no train missed
and no call at a stop id its schedule lacks (ruling N), and the candidate is this run's decode
as it is. Production's counts, its `missed`, `checked` and `number_mismatches` alike, are of
another trip-update body, its last poll, and on this run's own body the strongest live side
the worker could hold is one in step that misses none and leaves no call at an absent stop
id. So this run missing three or more running trains that are not ADDED, or leaving any call
at a stop id its schedule lacks, does not vouch, and the clause gives this run's own counts
alone, whatever production's counts read: ruling B's rule for the MISS witness is the stop
witness's too. The
fourth outside review's first case (production 4 checked, this run 5 of 8 with 3 missed) is a
`FAIL` that does not vouch, and so are the two that were costs while the arm withheld its
`FAIL`: the same four trains missing from both schedules and running in both bodies (4 beside
4), and a production that checks none (86 of 90 missed) beside this run's 3. Nothing is
withheld from them now, so they are costs no longer. The two decodes are still of two bodies,
so the worker on its own may hold back a download this run's body passes, which is why
whether this run vouches is something the line says and not something it decides. Both sides
past is a `WARN` (NJ Transit at odds with itself), and so
are a download the app's gate refuses and a run with nothing to set beside it, which includes a
stop witness of this run's that cannot say (a trip at an absent stop id, no measured pair, or a
quarter or more on fewer than five fast pairs) and witnesses of this run's that could not read
the feed, whose fault's type `njt-realtime` names in a `WARN` too. It is what sees 2026-11-03's
shapes, trip ids or stop ids the held schedule lacks, which the mismatch count alone passes or
warns on and never fails. Witness counts that are absent, null or unreadable (a release before
Step 2, a failed poll, a witness fault) change nothing, and the arm holds no reading of its
own: a `FAIL` read in the minute before production's own check promotes prints the two
instants that show it. The line's verdict is the worse of the two arms'. Every `FAIL` ends with
when this run's NJ Transit download completed and production's `generation.promoted_at`, the
two values a promotion since the download is read from, the first with its fraction
dropped and the second rounded up to the next second, each to a whole second before it is
converted to a time, so a promotion after the download never prints at or before it; and then
with the two contents, the first 16 hex digits of this run's download's content digest and of
production's `generation.content` ("not published" where production carries none, "unreadable"
where it carries anything else). Either arm's `FAIL` is instead a `WARN`
where production's counts were decoded under another generation than the one it now holds
(`njt_feeds.generation` beside `static_archives.njt.generation.content`, a swap since its last
poll): read again after the next poll. So is either where production holds the very publication
this run downloaded (this run's content digest, computed as `njt-static` prints it, equal to
`generation.content`; item 2): the two reads then differ by the feed's own movement between
them, six event trains in production's sample and gone a moment later, and a cold start would
spend a mint to load the schedule production already holds. The rows that turn a `FAIL` into a
`WARN` are asked in one order, the first that applies naming itself: the app's gate refuses the
download, production's counts are of another generation, one publication on both sides. A
fault in production's
witnesses (`njt_feeds.witness_error`) turns a `PASS` into a `WARN` and says what it cost:
"could not count" means no count was made and the MISS and stop runs are not moving; "could not
withhold" means the counts were made and the runs moved, and the last-stop names the stop
witness marks were not withheld, so a refuted or unjoined train may still carry the held
table's name.

A degraded alert system stays a `WARN` while the backend is still carrying its
alerts forward, and becomes a `FAIL` once that retention horizon has passed and
riders are genuinely seeing nothing for it. The alerts poll's own age is checked
first and on the same band. That ordering originally existed because a total
outage froze the per-system health map at its last healthy values, so the
per-system data alone would have read green; the backend no longer freezes it, and
`degraded_systems` is truthful during a total outage. The ordering stays for two
reasons that outlive the fix: the poll age dates every per-system field below it,
and it is the one signal that still moves when the poller has stopped running
altogether, which is a shape the per-system fields cannot show. A never-polled
index is a `WARN` (a warming deployment), except when every system is
simultaneously degraded, which means the deployment has never once reached an
alert feed and cannot heal on its own: that is a `FAIL`.

## Build phases

- [x] **1. Backend proves data flows** — `/api/buses` returns live JSON.
- [x] **2. Minimal map** — Leaflet map plots buses, polling every 15s.
- [x] **3. Readable markers** — bearing rotation, route colors, popups, failure handling.
- [x] **4. Subways** — `/api/subways`, trains placed at next station via static GTFS.
- [x] **5. Route lines** — draw `shapes.txt` route geometry under the markers.
- [x] **6. Train motion (v1)** — trains glide between stations via straight-line
  interpolation, animated client-side between polls; the previous-station anchor
  is carried forward across polls so trains glide even when the feed prunes the
  just-departed stop.
- [x] **7. Train motion (v2)**: trains follow the actual route geometry between
  stations. Each train's previous and next station are projected onto the route
  shape and the marker walks the arc between the two offsets, parameterized by
  time, with a monotonic clamp so a dwelling train cannot slide backward. A train
  that does not project cleanly onto its route shape (off-shape stations, an
  implausibly long slice, or an unindexed route) falls back to the v1 straight
  line.
- [x] **8. Commuter rail (GPS)**: `/api/railroads` serves the LIRR and
  Metro-North trains that report a vehicle position, drawn as a toggleable layer
  of square markers at their real lat/lon. Since contract 6.3 an LIRR fix is served
  at its own position only while it is fresh enough to stand (section 3.4 of the
  freshness contract): past 90 s a fresh prediction stands in for it as an
  `estimated` placement, and a train whose own fix is past 600 s and whose trip has no
  prediction within 600 s that can still place it is not drawn and is counted instead.
  Metro-North dates no fix, so its positions are not age-gated.
- [x] **9. Commuter rail (station placement)**: the position-less railroad trains
  the GPS slice omits are placed at their next station from the trip updates (the
  way subways are placed), joining the static railroad GTFS for coordinates and
  taking direction from the realtime direction_id, or, for a trip that omits it
  (MNR), from the same stop-progression inference the arrivals use (a heuristic,
  null when neither applies). They render as hollow squares (a scheduled estimate)
  vs the filled GPS squares. Static placement only; the time anchors (next_time /
  prev_*) are filled but motion is the next increment.
- [x] **10. Commuter rail (gliding)**: the schedule-placed LIRR + Metro-North
  trains glide between stations along the route shape, the way subway v2 does.
  Route geometry is built per route from the static trips/shapes and associated
  to a train by route_id plus coordinate projection, never the realtime trip_id
  (which MNR does not join to its static schedule), so one approach serves both
  systems. GPS trains keep moving by their reported position; only the placed
  trains glide.
- [x] **11. Commuter rail (station arrivals)**: clickable LIRR + Metro-North
  station markers with live countdowns, the way subway stations work. The
  railroad poll builds a per-system in-memory arrivals index (`/api/railroad-stops`
  and `/api/railroad-arrivals/{system}/{stop_id}`); the popup renders whichever
  direction buckets a station carries, labeled with the rider-facing route name
  (e.g. "Babylon Branch") from routes.txt. LIRR reads Inbound/Outbound from the
  realtime direction_id; Metro-North omits it, so its direction is inferred per
  trip from the stop progression toward an NYC anchor, with a residual Trains
  bucket for the ambiguous cases. GPS-tracked trains are included in arrivals even
  though the marker layer draws them from their live position.
- [x] **12. AirTrain JFK (static layer)**: a scheduled-reference-only layer for
  AirTrain JFK (no realtime feed exists), served from a committed fixture via
  `/api/airtrain` and drawn as its own toggleable layer with scheduled headways.
  See the AirTrain JFK section above.
- [x] **12a. Service alerts (backend)**: the backend polls the keyless
  subway/bus/LIRR/MNR GTFS-RT alert feeds on a slower 60s loop, keeps an in-memory
  index of alerts active now (not-yet-active planned work is held back and counted
  for `/api/status`), and serves them from `/api/alerts`. `/api/status` reports the
  alert feed's health; `/healthz` ignores it (decorative). Map surfaces are 12b/12c.
- [x] **12b. Service alerts in station popups (frontend)**: the frontend polls
  `/api/alerts` on its own 60s loop and shows the alerts affecting a clicked station
  in a quiet block above the arrival countdowns, in both the subway and railroad
  popups. An alert applies when it selects the station's stop id, or a route in its
  current arrivals, within the same system (the match is system-scoped because
  numeric route/stop ids collide across modes). Header text only; alerts are
  decorative, so a failed fetch keeps the last-known set silently and never blocks
  arrivals. Map banner and systemwide/bus alerts are 12c.
- [x] **12c. Service alerts on vehicles + systemwide banner (frontend)**: the same
  alerts store now feeds the bus, subway-train, and railroad-train popups (matched
  by the vehicle's route, system-scoped), and agency-wide alerts (no route and no
  stop selectors) surface in a dismissible banner over the map. Dismissal is per
  alert id for the session, so clearing a standing incident does not suppress the
  next, distinct one. Route-line severity styling stays deferred until a backend
  phase decodes the MTA Mercury extension (live alerts all report `UNKNOWN_EFFECT`).
- [x] **12d. Static loaders retry until they populate (frontend)**: the five static
  loaders (subway routes/stations, railroad routes/stations, AirTrain) retry with
  doubling backoff (1s capped at 30s) until they have populated their layer, so a
  visitor who lands during a backend cold start gets a map that fills in on its
  own once the static GTFS warms. An empty 200 counts as failure, matching the
  backend's failed-warmup no-cache semantics; a non-empty railroad payload counts
  as success even if one system is missing, because the backend's lenient
  per-system warmup serves one system without the other. (Since Release 2, Step 4b the
  backend goes on trying the missing one until it loads, and since Step 4c a page
  already open draws it from the first railroad poll that names its schedule. And since
  Step 4c an empty 200 that names its schedule is taken, so a replaced schedule's lines
  go, and is asked past until an answer carries something: "The page's stamp".)
  (R3 narrowed that leniency: a railroad load where *every* system came back empty
  is a failed attempt the backend retries, so the payload the frontend sees stays
  empty and its own retry loop keeps asking until the backend heals.)
  Live-data polling already self-healed and is untouched.
- [x] **13a. PATH (static foundation)**: the PATH static GTFS (stops, routes,
  shapes, trips) is downloaded, cached, and served from its own warmup group via
  `/api/path-stops` (13 parent-station markers) and `/api/path-routes` (route
  names, colors, and modal route geometry). Static only: realtime PATH trains
  come in a later phase via a community bridge feed (whose trip ids were
  verified UNSTABLE across refreshes, so nothing keys on PATH trip ids), and
  PATH has no service alerts feed initially. Data courtesy of PANYNJ via
  Trillium, subject to their license terms.
- [x] **13b. PATH (realtime backend)**: the community GTFS-RT bridge feed is
  polled and decoded into trains placed at their next station (the bridge
  carries no vehicle positions) and a per-station arrivals index, served from
  `/api/path` and `/api/path-arrivals/{stop_id}`. No cross-poll identity and
  null glide anchors by design: bridge trip ids churn 100% when the upstream
  refreshes, so every poll decodes independently (gliding is 13d).
- [x] **13c. PATH (frontend layer)**: PATH joins the map as its own toggleable
  layer group trio: route polylines in each route's color, clickable station
  dots reusing the shared live-arrivals popup machinery (buckets ordered
  To New York, To New Jersey, Trains), and trains drawn at their placed
  stations. The train layer is rebuilt wholesale each poll rather than diffed
  on trip_id (unstable, see 13b), a failed poll keeps last-known markers, and
  PATH popups carry no alerts block because PATH has no alerts feed.
- [x] **13d-1. PATH synthetic identity (backend)**: /api/path trains carry a
  stable backend-minted `id` and prev glide anchors. A pure, clock-free
  matcher joins each decoded generation to the last by same-stop
  nearest-arrival within 60s (bilateral-unique, ties reset identity) or by a
  unique advance to the immediate successor in the static station order
  (built from stop_times.txt with child platform ids resolved to the parent
  stations the bridge uses). Identities expire after 3 absent generations;
  duplicate re-served generations carry everything unchanged. The bridge's
  unstable trip hash is dropped from the payload. Frontend gliding over
  these ids is 13d-2.
- [x] **13d-2. PATH gliding (frontend)**: applyPath moves from the 13c
  wholesale rebuild to keyed diffing on the backend's stable ids, so markers
  and open popups survive polls. Anchored trains join the shared animateTrains
  glide path, interpolating along the same polylines the layer draws (a PATH
  entry in the subway-style interpolation index) under PATH's own slice cap
  (Journal Square to Harrison outgrows the subway cap; railroad-scale slack
  would surrender misprojection protection for nothing). Anchorless trains sit
  placed, as before.
- [x] **14a. NYC Ferry (static foundation)**: the NYC Ferry static GTFS (stops,
  routes, shapes, trips) is downloaded, cached, and served from its own warmup
  group (modeled on the PATH group) via `/api/ferry-stops` (landing markers with
  a `wheelchair` accessibility flag) and `/api/ferry-routes` (the nine routes
  with names, colors, and modal route geometry). Static only: realtime ferry
  placement is a later phase. The trips table carries the trip to route map that
  join needs. Data comes via NYC Ferry's Connexionz endpoint under the Developer
  Terms on ferry.nyc/developer-tools/ (a revocable right to integrate the GTFS
  into sites and applications; NYC Ferry retains all rights).
- [x] **14b. NYC Ferry (realtime decoder + arrivals)**: the two ferry realtime
  feeds (VehiclePositions + TripUpdates) are polled each cycle and decoded into
  live GPS boats (`/api/ferry`) and a per-dock arrivals index grouped by route
  (`/api/ferry-arrivals/{stop_id}`). Both feeds carry an empty route_id, so route
  is recovered by joining trip_id through 14a's static trip-to-route map; a
  positioned boat that does not join keeps a null route (never dropped), while a
  deadheading boat (empty trip_id) is dropped. `bearing` is omitted (always 0.0);
  `status` and raw `speed` are passed through. An empty overnight poll clears the
  boats (success-replaces), unlike a failed poll (retains last-known). Endpoints
  land dark until the frontend layer (14c). No ferry alerts yet (added in 14d).
- [x] **14c. NYC Ferry (frontend layer)**: a toggleable ferry layer draws the
  route polylines, clickable docks with live arrival popups (bucketed by route,
  counting down to arrival or to departure when a boat is dwelling, and surfacing
  the dock's wheelchair-accessibility flag, the first accessibility display in
  the app), and moving GPS boat markers keyed on their stable vehicle id (a
  boat-hull shape that dims when STOPPED_AT a dock). An empty poll clears the
  boats immediately, preserving 14b's server-side empty-replaces / failure-retains
  split on the client. No speed shown (unit uncertain, a queued follow-up); ferry
  alerts follow in 14d.
- [x] **14d. NYC Ferry service alerts**: ferries join the same `/api/alerts`
  pipeline as the MTA systems. The backend adds NYC Ferry's keyless Connexionz
  GTFS-RT alert feed to `ALERT_FEED_URLS`; the generic gather, per-system
  retention, health map, and `degraded_systems` all extend with no other change,
  and the pure GTFS-RT decode needs none. On the map, a dock popup prepends alerts
  that name that dock's stop and a boat popup prepends alerts that name that boat's
  route. Docks show stop-scoped alerts only for now (no dock-to-routes mapping yet,
  a shared follow-up); a route-scoped ferry alert still reaches riders on every boat
  of that route.
- [x] **15a. NJ Transit (static foundation + the token door)**: NJ Transit's rail
  GTFS, and the first credentialed upstream in this app. Every RailData endpoint is
  `POST multipart/form-data` with a short-lived token as a **form field**, minted by
  exchanging a username and password, so `backend/njt_auth.py` is the one door every
  NJT request goes through: a single-flight token cache (N concurrent callers, one
  mint), and exactly one re-mint per attempt, enforced by there being no loop. The
  static loader rides the same staged download pipeline as every other archive, so
  the token path is exercised from birth. `/api/njt-stops` serves the station
  markers; realtime is 15b and the frontend 15c, so nothing here draws anything.
  See **NJ Transit** under Data sources for the three facts that shape all of it.

## Notes

- The MTA's logos, official map, and route symbols require a license. Use your
  own colors and markers rather than official MTA branding. A color an agency
  publishes as `route_color` in its own GTFS is feed data, and is read and drawn as
  such (the same reasoning the NYC Ferry note gives above): that is why
  `/api/railroad-routes` and `/api/njt-routes` both carry the feed's `color` and
  `text_color`, while the logos, the official map and the route symbols stay
  off-limits. The subway is the exception and stays one: its bullet keeps the app's
  own palette and its own rounded-rectangle shape rather than the authority's, which
  the map redesign ledger ruled deliberately (R1).
- Cache the static GTFS in memory on startup — it's large; don't reload per request.
- Phase 4 (subways) is the hard part: joining realtime `trip_id`s to physical
  stations involves fiddly matching against the static schedule, and the subway
  feeds use NYC-specific protobuf extensions. Expect to iterate.
- **Adding a system (Amtrak, NJ Transit, a second ferry operator) means using two
  seams, not copying a neighbouring file.** Build every marker with `labeledMarker`
  in `frontend/systems/shared.js`: it owns `keyboard: false` and the `role="img"`
  plus `aria-label` that replace what that option strips, and a marker made any other
  way rejoins the tab order as an unnamed button. `frontend/markers.test.js` fails
  the build if a system calls `L.marker` directly, if it names markers with none of
  the `helpers.js` name builders, or if it reuses markers across polls without
  calling `setMarkerName` to keep the label with the data. Register the system's
  stations with `registerStation` in the same file, using a **system-qualified** key:
  station ids collide across systems, and the contract tier measured 21 of 24 ferry
  dock ids colliding with Metro-North station ids.

## Contributing

Issues are welcome, and larger changes are best discussed in an issue first; to
report a security problem, see [SECURITY.md](SECURITY.md) instead of opening a
public issue. Contributions are accepted under the terms of the Apache-2.0
license, per its Section 5.

## License

The code in this repository is licensed under the Apache License, Version 2.0;
see [LICENSE](LICENSE).

Vendored third-party assets carry their own licenses in their own directories.
Leaflet (the map library) is self-hosted under `frontend/vendor/leaflet/` and
stays under its BSD-2-Clause license; see `frontend/vendor/leaflet/LICENSE`.
Apache-2.0 covers this project's own code, not those vendored files.

The transit DATA served through this code is a separate matter that no code
license changes: it remains governed by each provider's own terms, including the
MTA's terms and conditions, PANYNJ's terms for the PATH data (published via
Trillium), NYC Ferry's Developer Terms, and 511NY / NYSDOT's open-data terms for
the AirTrain JFK schedule. Apache-2.0 covers this project's own source, not the
underlying agency data.
