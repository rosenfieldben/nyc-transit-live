# Reproductions for the 2026-09-05 audit

Every number in section 2 of [../audit-2026-09-05.md](../audit-2026-09-05.md) comes
from one of the scripts here. They exist so the dispositions are re-derivable rather
than asserted: a claim in a review document that nobody can re-run is a claim with a
shelf life.

```
bash docs/reviews/audit-2026-09-05/run_all.sh      # from the repository root
```

Fifteen scripts, about ten seconds. Each one exits 0 while the finding still
behaves the way the table records it, and non-zero the moment the code stops
matching. So these are regression checks on the audit record, not one-off prints: a
red run means the table is stale, which is the only failure mode that matters once
the fixes start landing. A script therefore measures what the code DOES and never
where it lives, so a behavior-preserving refactor cannot turn a row red. Run one on
its own with `.venv/bin/python <script>` or `node <script>`.

They run in CI, as the `audit-records` job in `.github/workflows/ci.yml`, since PR
#117 made them one: three records had sat red on `main` for a whole stage because
nothing ran them. That a record goes red when its defect is fixed does not make it a
bad gate, because the branch that fixes a finding rewrites its script in the same
change to pin the repair, which is how every FIXED row here landed; a red job means a
record no branch updated. The same job runs the 2026-10-12 harness, and both end with
a tally of the passing rows by disposition, since a green run of open records is not
good news.

**Fourteen of the fifteen are reproductions; the fifteenth is a PROBE and the
difference is worth keeping straight.** `probe_bus_observation_clock.py` re-derives
the buses row of the age policy in section 3.3 of
[../../design/freshness-contract.md](../../design/freshness-contract.md), which that
design could not write because no bus feed had ever been captured here. It has no
before and no after, it pins no defect, and nothing is expected to make it go red
when a fix lands. It goes red only if its committed capture stops supporting the row
that cites it, which is the same contract every other script here has and the reason
it lives beside them rather than in a directory of its own.

**If you add a script here, scope every tree scan away from this directory.** These
files are tracked, they quote the symbols and the comment text they are scanning
for, and an unscoped `git grep` or `git ls-files` walk therefore matches itself. The
failure is silent in the worst way: it passes while the script is untracked and
starts failing the moment it is committed, which is exactly how F13's supervisor
count went from 0 to 7. `f13_healthcheck_recovery_gap.py` states the rule once in
`SCAN_SKIP_PREFIXES` and `SCAN_PATHSPEC`, uses it for both of its scans, and asserts
that the scan cannot see itself. Every other script scans only `backend/` or
`frontend/` subtrees, or excludes `docs/reviews` by name.

## What they need, and what they cannot do

- A Python environment with `backend/requirements-dev.txt` installed. `run_all.sh`
  defaults to `.venv/bin/python`; override with `PY=/path/to/python`.
- Node 20 or newer for the two `.mjs` scripts (F11 and F12).
- No network, no credential, no live upstream, no running server. Every reproduction
  drives production code over committed fixtures or an explicitly injected fault, and
  the one probe measures a committed capture with `gtfs_realtime_pb2` alone. The
  capture behind the probe was fetched once, by hand, and its request and response
  instants are recorded in that script's header so nothing has to fetch it again.
- **No NJ Transit mint can be spent here.** The account is capped at ten mints a day
  and six are already committed (see the NJ Transit section of the README), so the
  NJT reproductions use fake transports and fake mint callbacks, point every NJT
  env seam at a dead local port before importing the backend, and refuse to run if a
  real credential survives. F05 measures a mint storm without making one. The rule
  and its enforcement are below; this paragraph described them for a while before
  they were true.

## THE CONTAINMENT RULE, and why a scrub is not one

**Every script that imports a backend module must call `_hermetic.contain()` before
that import and `_hermetic.verify()` after it.** Two lines, and they are not
ceremony: the four scripts that hand-rolled the same intention were all reaching the
real NJ Transit API on a developer checkout, and none of them could tell.

Here is the thing to understand, because it defeats the obvious fix and the obvious
workaround in turn:

```python
for var in ("NJT_USERNAME", "NJT_PASSWORD"):
    os.environ.pop(var, None)     # looks like a scrub
import njt_auth                   # the credentials come back HERE
```

`load_dotenv` fills environment keys that are **absent** and leaves keys that are
**set**. Popping makes a key absent, so a pop before a backend import is not a scrub,
it is an invitation, and this backend loads the `.env` in **two** places
(`backend/env_seams.py:46` and `backend/feeds/shared.py:35`). A script that dropped
the credentials after the first import had them back after the second, which happens
hundreds of lines later if the script imports the app inside a function.

Blanking in the parent shell does not save you either: `NJT_USERNAME= script.py` sets
an empty value that `load_dotenv` will not overwrite, and then the script's own `pop`
deletes it and the next import refills it from the `.env`.

So the rule is two walls, and the first one is the load-bearing one (and, since Release 2's
Step 4b, a third for every other publisher, below):

1. **The address.** Every NJ Transit URL seam is pointed at `127.0.0.1:9` before any
   backend import. `env_seams` reads these once at import and `load_dotenv` never
   overrides a key that is already set, so this cannot be undone. A process contained
   this way cannot reach NJ Transit while holding perfect credentials, which is what
   makes it the wall that also covers F05 and F07, both of which must look
   *configured* because that is the finding.
2. **The credentials.** Set **empty**, never deleted, so no `load_dotenv` anywhere,
   now or later, can refill them. Every consumer reads them through a helper that
   treats empty as missing.
3. **The socket** (`claude/release2-step4b-refresh`, 2026-12-24). The first two are about
   NJ Transit, whose mints are counted. Since Release 2's Step 4b a running app also asks
   the subway's, the railroads', PATH's and the ferry's publishers by itself, at once after a
   start over a cache, so a script that boots the app and does not know it asks the real
   ones, and passes. Three did, the first times these scripts ran on that code: F07 and F13
   once each a run, and A06c several hundred times a run (347 attempts counted under this
   wall), all of them read-only GETs. `contain()` now refuses, at the socket, every name and
   every address that is not this machine's, as a publisher that is down refuses. **Since
   2026-12-25 a refusal fails the script**: the app takes it for an upstream that is down and
   goes on, so F13 had gone on trying once a run behind this wall and passed. A process that
   was refused anything exits 1 and names the host, whatever its own verdict, and `run_all.sh`
   counts it failed. **And a proxy does not open it**: a client given a proxy on this machine
   connects to that, which is loopback, so `contain()` blanks the proxy variables and the
   client connects for itself. `backend/tests/test_walls.py` tests both, for these scripts and
   for the backend suite, whose own wall is `backend/tests/conftest.py`.

`verify()` then asserts, on the far side of the imports, that `is_configured()` is
false (or that the credentials are the script's own fabricated pair) and that no
seam and no resolved `njt_auth` URL names `raildata.njtransit.com`. It raises
`SystemExit`, so a script that cannot prove it is contained does not run at all.
Remove `contain()` from any script and it exits 1 with a breach message rather than
quietly reaching the vendor.

**Prove it, do not assume it.** `_hermetic_selftest.py` measures the containment
against a fake in six subprocesses: it reproduces the leak, refutes the shell
workaround, contains the unconfigured path, drives a real `njt_auth.mint()` on
the configured path to show it lands on the discard port, and asks for a real
archive twice: on purpose, and not, with a proxy in the environment. Run it after touching
`_hermetic.py`:

```
./backend/.venv/bin/python docs/reviews/audit-2026-09-05/_hermetic_selftest.py
```

To watch the whole suite at the socket level, put `_tracer/` on `PYTHONPATH`. It
installs an audit hook in every interpreter and logs one line per process plus every
resolution and connection:

```
NJT_SOCKET_TRACE=/tmp/sockets.log \
  PYTHONPATH=$PWD/docs/reviews/audit-2026-09-05/_tracer \
  PY=backend/.venv/bin/python bash docs/reviews/audit-2026-09-05/run_all.sh
```

Measured on 2026-09-12, on a checkout whose `.env` holds real RailData credentials
and a real Bus Time key, with nothing blanked in the shell: fifteen passed, thirteen
interpreters instrumented, **zero** hostname resolutions and **zero** socket
connections of any kind. The thirteen are the Python scripts; the two `.mjs` ones run
under node, which this hook does not instrument. The count moved from twelve because
the bus probe is the thirteenth Python script, and it is the one script here whose
FIXTURE came off the network, which is exactly why it was worth re-running this.

## Harness repairs

A repair to how a script runs or to the proxy a check reads, never to the fact a record
states, recorded here so a script's history tells the two apart (the form of the
2026-10-12 directory's section of the same name).

- **F05, on `claude/release2-step1-njt-refresh`, 2026-12-06.** The fact F05 records is unchanged. Release 2, Step 1
  holds NJ Transit's tables in one generation, `app.state.static["njt"]`, and derives the
  group state from it, so the script's seeding, which wrote `njt_stops`, `njt_trips` and
  "ready" on `app.state`, left the trains poll reading "still loading". The seeding now
  holds a generation with the same tables, and C4's stand-in for `load_njt_static` returns
  one. **No number changed**; the C2 gate check now also asserts the gate it drove read back
  as `failed`, `loading` and `not-configured`, which tightens it. FIXED as before.
- **F02, on `claude/a03-renderers-operator`, 2026-11-08.** The fact F02 records is
  unchanged. Its check that the deployed binding is the pinned one reads the lock's
  `gtfs-realtime-bindings` line, and the lock was renamed from `backend/requirements.lock`
  to `backend/requirements-lock.txt`, a name Dependabot's pip updater fetches (the lock's
  header says why). The script reads the new path; **no check changed**, and the
  disposition and every number it prints are what they were.
- **F10, on `claude/a03-expected-contributors`, 2026-11-07.** The fact F10 records is
  unchanged: a tripped subway refresh deadline records 504, flips all eight envelope blocks
  to `ok: false` and reaches `/healthz` as `subway-groups-down`. Its world gave each group's
  one train the group key's first character for a route id, and SIR's is `S`, which no feed
  carries (the SIR feed carries `SI` and `SS`). Step 2 of the freshness contract's Amendment
  1 added the route-to-group table (Q1) and a non-gating `/healthz` code,
  `subway-route-unmapped`, raised once a live group serves a route the table lacks, so the
  world raised it beside the one code its two `/healthz` checks pin
  (`degraded == ['subway-groups-down']`), and both turned red with nothing about the
  deadline changed. Each train now takes the first of its group's routes in the table (`1`,
  `A`, `B`, `G`, `J`, `N`, `L`, `SI`), so only SIR's moves, and `seed_state` starts the
  table's latch empty, as a fresh process does. **No other check changed**: 12 of 12 pass,
  FIXED as before. The original world over this branch's tree exits 1 at exactly those two
  checks (`degraded = ['subway-groups-down', 'subway-route-unmapped']`); the repaired one
  exits 0.
- **F13, on `claude/step0-subway-group-probe`, 2026-11-03.** The fact F13 records is
  unchanged: nothing in this repository checks the deployment between two runs of the
  contract monitor, because Railway polls `/healthz` only while a deployment is being
  promoted. The check that stood for it read a proxy, "it is the only scheduled workflow
  in the repository", by counting `- cron:` lines under `.github/workflows`, and Step 0 of
  the freshness contract's Amendment 1 made the proxy false without touching the fact: its
  temporary `probe-subway-groups.yml` is a second schedule, and it samples the MTA's
  keyless feeds and never reads the deployment. The proxy is now "it is the only scheduled
  workflow that reads the deployment": of the workflows with a cron line, the ones naming
  any of `DEPLOYMENT_MARKERS` (`MONITOR_STATUS_URL`, `contract_monitor.py`, `/healthz`,
  `/api/status`, and `railway.app`, so a production URL written in by hand counts) must be
  `contract-monitor.yml` alone. The cron-line count and each scheduled workflow's verdict
  still print. **No other check changed**: the disposition and every number the script
  prints match `main` at `93f09fe`, the comment inventory included (27 candidates; class A
  0, D 15, B 10, C 2). The guards, each on a scratch worktree, never the live tree:
  - the original witness (`93f09fe`'s script) over this branch's tree: exit 1, REFUTED at
    `it is the only scheduled workflow in the repository: 2 cron line(s) tracked`;
  - the narrowed witness over the probe mutated to `curl -fsS "$MONITOR_STATUS_URL/healthz"`:
    exit 1, REFUTED, naming both workflows (`scheduled workflows reading it:
    ['.github/workflows/contract-monitor.yml', '.github/workflows/probe-subway-groups.yml']`);
  - the narrowed witness over the probe mutated to `curl` a hardcoded
    `https://example.up.railway.app/api/subways` (an invented host), which names no
    other marker: exit 1, REFUTED, naming both workflows. The same mutation under the markers
    without `railway.app` exits 0, VERIFIED, which is the escape that marker closes;
  - the narrowed witness over this branch's tree: exit 0, VERIFIED.

- **F06, F07 and F08, on `claude/release2-step4b-refresh`, 2026-12-24.** Release 2,
  Step 4b refreshes the subway's, LIRR's, Metro-North's, PATH's and the ferry's archives in the
  running process, retries a railroad system the cold start left without a generation, and
  removes the 30-day rule from every loader but the bus index's. Two records change with the
  behaviour, and one drive:
  - F06's railroad half is rewritten to pin its repair, **PARTLY**: the real railroad warmup and
    the real worker, Metro-North's publisher refusing from boot, on the script's clock.
    Metro-North is asked at 0, 15, 45, 105 and 405 s and recovers at the last with no restart,
    LIRR serving one generation throughout. BEFORE, printed beside it: one attempt per system
    across 100 shortened intervals. The old arm is kept as a control, the warmup with no worker
    behind it, and still measures that. Its bus half is as it was, and reproduces (Step 4d).
  - F07's five arms are rewritten to pin theirs, **PARTLY** as before for the bus index alone
    (Step 4d): a Part D of its own, each archive checked five times through the real worker
    (two answered 304 with no body, one publication promoted at a timer tick, a bad one
    refused with it serving, the next taken at the crossing of its last service day). BEFORE:
    loaded once, checked never. Killed, exit 1, by the worker choosing no public check and by
    a refresh with no gates.
  - F08 aged its cache 40 days so that the loader would download over it, which none does now.
    It drives the refresh, where a publication meets lines that draw since Step 4b, and
    `staged_fetch` by name beside it; its claims and its FIXED stand.
- **F07, on `claude/release2-step4b-refresh`, 2026-12-25.** One wait in its Part C. Each tick
  waited for a trains body decoded after the clock moved, and a poll already in flight when the
  trains moved onto E's ids decodes the old body after it: the check then held E back, and the
  two checks that read its promotion failed (once in seven runs of the harness on Claude's
  machine; at every run with the fake's answer held 0.2 s, and none so with the wait mended). It
  waits now for the body then being served, with the clock held. **No check, count or
  `DISPOSITION` line changed** (PARTLY).
- **F13, and a note in F09, on `claude/release2-step4b-refresh`, 2026-12-25.** F13's world
  answers the refresh's transfer with a 304 and refuses the cold start's download, as A06c's
  does. Its canned subway archive is on the cache path and no download of its process put it
  there, so it reads as a start over a cache and the worker checks it at once: the script had
  tried the MTA's archive host once a run since Step 4b, for real until the containment refused
  it, and passed. **No check, count or `DISPOSITION` line changed** (VERIFIED). F09's note says
  what the refresh's own finite check is and why its count does not see it; one check's label
  says "no call of math's finite checks" where it said "no finite check", and nothing else
  moved (PARTLY, as before).
- **F01, F02, F03, F06, F07, F08, F09, F10 and F13, on `claude/release2-step4a-generations`, 2026-12-22.** The
  facts these record are unchanged. Release 2, Step 4a holds the subway's, each railroad's,
  PATH's and the ferry's tables in one generation per archive, `app.state.static[...]`,
  derives each group's state from what is held, and drops the eighteen fields the warmups
  assigned. What each script set or read under an old name it now sets or reads through one
  helper (`backend/tests/held_generations.py`: `hold` makes a generation of the same tables,
  `held` reads them back), and **no check, count or `DISPOSITION` line changed** in any:
  - F01, F02, F03 and F10 seeded a world's stops, stations or lines and "ready"; they hold
    the same tables (FIXED, each).
  - F06 reads Metro-North's empty tables and its missing index off what is held, and its
    counter over `_load_one` passes on the argument the loader gained (VERIFIED: one failed
    railroad download at boot still leaves that system out for the process's life).
  - F07's and F13's stand-ins for the subway's download leave an archive of their stops at
    the cache path, because the build reads the file the download left and not the download's
    return; their stand-ins for the other subway loaders take the archive each is now
    handed; and F07's for the railroads, PATH and the ferry put their tables through each
    module's own derivation. F13's for those three take the builder the loaders are now
    given, and the last two return None, which is what a real load of nothing returns, where
    they returned an empty dict. F07 is PARTLY as before, its five other arms reproducing,
    and F13 VERIFIED.
  - F08 passes the subway's two decorative loaders the cache it means (ruling 52: a loader
    has no path of its own to fall back on) (FIXED).
  - F09 holds its hostile stations the same way, and holds the subway again before (b3)'s
    refresh, whose settle (Q25) now reads what is held: (b1) had emptied the whole map while
    the stored "ready" stayed, and the check waited for a cold start with no warmup behind
    it (PARTLY, as before).

## The scripts

| Script | Finding | What it drives |
| --- | --- | --- |
| `f01_lirr_gps_observation_age.py` | F01 | The acceptance world of `backend/tests/test_f01_positions.py` (both committed railroad captures re-stamped onto one frozen clock) through the real `_position_ladder`, `_decode_railroad_vehicles`, `_decode_railroad_placements`, `fetch_railroad_trains`, `_refresh_railroads` and the ASGI `GET /api/railroads` and `GET /api/status`. |
| `f02_canceled_railroad_gps.py` | F02 | The real railroad decoders and routes over the committed capture, plus a synthetic combined-entity feed in the Metro-North layout. |
| `f03_arrivals_content_freshness.py` | F03 | The acceptance world of `backend/tests/test_f03_boards.py` (the committed subway capture re-stamped 600s behind the poll clock on one feed group, a current copy on another) through the real fetch path, `_refresh_subways` and the ASGI app, then the real popup and panel in a `node:vm` over the served board. |
| `f04_airtrain_historical_reference.py` | F04 | The real `load_airtrain` and `/api/airtrain`, then the shipped `stations.js` and `helpers.js` renderers in a `node:vm` against six injected New York instants. |
| `f05_njt_failed_mint_storm.py` | F05 | The real `TokenCache`, `njt_auth.mint`, `_refresh_njt`, `_refresh_alerts` and `_warm_njt_static` against an in-process fake RailData. |
| `f06_partial_startup_no_recovery.py` | F06 (railroad half **FIXED**, `claude/release2-step4b-refresh`; the bus index open until the design's Step 4d, so it reads **PARTLY**) | The real `_warm_railroad_static` and refresh worker with Metro-North's publisher refusing from boot, on the script's clock: attempts per system, when each recovered, and the old record's one attempt beside them; the real `bus_static.ensure_index` and `main.lifespan` with one injected borough failure, as before. Killed by the warmup handing nothing to the worker (exit 1). |
| `f07_static_never_refreshes.py` | F07 (NJ Transit arm **FIXED**, `claude/release2-step1-njt-refresh`; the other five archives' arms **FIXED**, `claude/release2-step4b-refresh`; the bus index open until the design's Step 4d, so it reads **PARTLY**) | Parts A and B: the real `main.lifespan` across forty poll cycles, its tasks and every loader's call sites; the bus index's task still returns after one load, and nothing runs it again. Part D, the five archives' (the entry of 2026-12-24 above): per archive, checks made, 304s, body bytes downloaded, promotions and refusals. Part C, rewritten to pin the repair: the real lifespan, NJ Transit warmup, trains poll and refresh worker over a real socket to a fake getToken, getGTFS and getTripUpdates on 127.0.0.1, through publications A to E (B taken at a timer tick, a bad C refused with B serving, D taken at the crossing of B's last service day, E held back until the trains move onto it), the clock moved by the script, printing each tick. BEFORE (its record at `e96e4cc`): a backdated, calendar-expired NJT archive served as ready with `max-age` across forty poll cycles while nothing reloaded. Killed by the design's mutations 5, 6, 7 and 11 and by two of the review round's, a refused check keeping the last counts and a refresh promotion spending no crossing (both C's row), each exit 1. Its getToken count is the world's, one: the script's clock never ages the token, so the refresh's own budget is A06b's. |
| `f08_bad_geometry_replaces_good.py` | F08 (**FIXED**, `claude/a02-publication-validation`) | The refresh's check over a generation whose lines draw, and the real staged download, validate and promote path over archives built on disk, with only the socket transfer faked, in both arms of the two-mode rule: four bad geometries refused over lines that draw, and promoted on a cold start with `shapes.txt` named a degraded member. Since the repair it pins it, each kill in a scratch copy of the final tree, each exit 1: the geometry gate's parse removed, presence kept (twenty-two checks: three bad archives accepted by the gate and promoted over the good cache, geometry down to 0 routes, no refusal recorded, and the cold arm's degraded member gone); the geometry gate not handed to `staged_fetch` (twenty-one); a geometry failure on a cold start refusing instead of degrading (seventeen: every cold variant leaves no subway at all, and phase B2 finds no degraded archive to replace); the drawable-shapes floor accepting an empty parse (fifteen: the header-only and format-drift archives promoted over the good cache); and D2 reverted whole (twenty-five). **Exit 0, by design:** a re-check that counts an environment fault as no cache, or asks only whether the cache opens, and a floor that counts points per route rather than per shape (`test_static_shared.py`'s and `test_static_data.py`'s two-mode and geometry tests fail instead). |
| `f09_nonfinite_coordinates.py` | F09 (its NJ Transit warmup arm **FIXED**, `claude/release2-step1-njt-refresh`; still **PARTLY**) | The real static parsers, the ASGI app, the real geometry builder, the real NJT warmup, and the vendored Leaflet 1.9.4 in a `node:vm`. Since Release 2, Step 1 its (b2) arm pins the warmup's repair, BEFORE beside AFTER (the builder's `ValueError` now a failed attempt the warmup retries, nothing published, the status `failed`), and a new (b3) arm has a refresh refuse the same publication keeping the live generation (the design's 5.1 item 40). The subway half and the parsers' acceptance of `nan` and `inf` still reproduce. Its census of finite checks pins three sites by file, none of which keeps a coordinate out of what is served: `env_seams.positive_seconds` (A01), the contract monitor's `_finite` (PR #162) and, from Release 2, Step 2, the stop witness's `_distance_m` in `backend/feeds/njt.py`, which leaves a pair with a NaN or infinite place out of `measured_pairs` (Claude's pass on PR #165, item 7). A finite check anywhere else, the fix this finding asks for included, still turns the record red. |
| `f10_deadline_health_disagreement.py` | F10 | The real nested refresh composition and the real status route, served through the app. |
| `f11_station_panel_hides_alerts.mjs` | F11 | `helpers.js`, `systems/shared.js`, `systems/subway.js` and `stations.js` in a `node:vm` over a DOM parsed from `index.html`. |
| `f12_stale_error_body_overwrites.mjs` | F12 | The production `fetchPanelArrivals` in a `node:vm`, with response headers and body delivered separately. |
| `f13_healthcheck_recovery_gap.py` | F13 | A mechanical comment inventory over tracked files, and the real app lifespan with the poll task killed underneath it. |
| `f14_accessibility_gaps.py` | F14 | The real frontend in a `node:vm`, driven through twenty-eight rider actions via the page's own handlers. |
| `probe_bus_observation_clock.py` | 6.0 | The committed OneBusAway capture, measured with `gtfs_realtime_pb2` alone, against the Metro-North capture as the copied-header control. |

The Railway healthcheck citation behind F13 is recorded in that script's header
comment rather than fetched at runtime, so the script stays offline. Re-read the
cited pages by hand when re-checking that finding.
