# Reproductions for the 2026-10-12 audit

Every number in section 2 of [../audit-2026-10-12.md](../audit-2026-10-12.md) comes
from one of the scripts here, or, for the four rows that restate a row of the
2026-09-05 record, from that record's own witness. They exist for the reason the
[2026-09-05 scripts](../audit-2026-09-05/README.md) exist: a claim in a review
document that nobody can re-run is a claim with a shelf life.

```
bash docs/reviews/audit-2026-10-12/run_all.sh      # from the repository root
PY=backend/.venv/bin/python bash docs/reviews/audit-2026-10-12/run_all.sh   # a local venv
```

Thirteen scripts, about a minute and a half (forty seconds as filed; A09's validation now
reads its 2 GiB member whole, and its arms 1c and 1d run three attempts each; 97 s on
2026-10-15). Each one exits 0 while its
row holds (the finding still behaving the way the table records it, or for a FIXED row the
repair still in place) and non-zero the moment the code stops matching, so these are
regression checks on the audit record rather than one-off prints. A script measures what
the code DOES and never where it lives: none asserts a line number, a symbol name or the
text of a comment, so a behavior-preserving refactor cannot turn a row red, and a fix
will. One class of refactor is the exception, and it fails closed rather than open: A02,
A02b and A13 observe the static warmup's backoff through `asyncio.sleep`, so a backoff
rewritten to wait some other way turns those three rows red, never green. Run one on its
own with `backend/.venv/bin/python <script>` or `node <script>`.

**Read the tally, not the count.** `run_all.sh` ends with a line like
`13 passed: 4 VERIFIED, 0 PARTLY, 0 REFUTED, 9 FIXED`. Every script here but A01's,
A02's, A02b's, A03's, A06's three, A10's and A12's records an open defect, so a green run means
those defects are all still there; those nine pin their repairs, and A09's pins the repairs of its first
arm and of that arm's route-shapes follow-on (1d) while its other two still record the
defect. The audit makes the point about the
2026-09-05 job ("a green audit-record job is not a clean bill of health"), and it is
right: the count says the record is current, the tally says what the record is. As
fixes land, rows move to FIXED and their scripts are rewritten to pin the repair, the
way the 2026-09-05 scripts were.

CI runs this harness in the `audit-records` job, beside the 2026-09-05 one and under the
same `PY`, and runs it even when the 2026-09-05 step has gone red, so one harness's red
row cannot hide the other's.

## What they need, and what they cannot do

- A Python environment with `backend/requirements-dev.txt` installed. `run_all.sh`
  defaults to `.venv/bin/python`; override with `PY=/path/to/python`.
- Node 20 or newer for the `.mjs` scripts.
- No network, no credential, no live upstream, no running server. Every script drives
  production code over committed fixtures, archives it builds on disk, or an
  explicitly injected fault.
- **No NJ Transit mint can be spent here.** A01 measures a mint storm without making
  one, the way F05 did: its upstream is an in-process fake that refuses any real
  NJ Transit host.

## The rules, by reference

**Containment** is the 2026-09-05 rule, stated once in
[that README](../audit-2026-09-05/README.md#the-containment-rule-and-why-a-scrub-is-not-one)
and not restated here: every script that imports a backend module calls
`_hermetic.contain()` before the import and `_hermetic.verify()` after it. The
scripts import `_hermetic` from `../audit-2026-09-05/` by putting that directory on
`sys.path`. They do not copy it, because two copies drift and
`_hermetic_selftest.py` covers one.

A01 is the one script here that must look CONFIGURED for NJ Transit, because the
consumers it drives check that before they try. `verify(expect_configured=True)`
accepts a fabricated username only with the prefix of one of the two 2026-09-05
scripts that needed this (F05 and F07), so A01 fabricates an `f05-` pair rather than
widen that allow-list from a branch that does not edit the 2026-09-05 harness. The
address wall is what keeps it safe either way.

**Scan scope.** Any tree scan is scoped away from `docs/reviews/`, for the reason the
2026-09-05 README gives under F13: these files quote the text they look for, and an
unscoped scan matches itself the moment it is committed.

## Every script has been seen to fire

A guard nobody has seen fire is indistinguishable from one that cannot. So every
script here was run against a scratch copy of the tree (never the live tree) with a
plausible fix for its finding applied, and it went red. The **killed by** column
records that fix and the exit observed. The fixes are descriptions of a mechanism,
not patches to carry anywhere: the branch that repairs each finding writes its own.
Beyond its own fix, each script was put to an independent reviewer whose job was to
find a second, different fix the script would NOT notice; where one was found, the
script was tightened until it did, and the row says so. Then the whole branch went
through the repository's adversarial review (`.claude/workflows/adversarial-review.js`),
which found six more such escapes in five scripts (A01, A02, A03, A06, A09); each was
closed the same way, every earlier fix was re-run against the tightened script, and
the cells mark them **Adversarial round**. What a script still cannot see is stated in
its docstring and, where it matters, in its cell as a **known limit**.

## Harness repairs

A repair to how a script runs, never to what it measures, recorded here so a script's
history tells the two apart (the 2026-09-05 directory's precedent, PR #117).

- **A01, A02b and A13, on `claude/release2-step1-njt-refresh`, 2026-12-06.** Release 2, Step 1 holds NJ Transit's
  tables in one generation, `app.state.static["njt"]`, derives the group state from it, and
  has `load_njt_static` return the generation (or None) where it returned the parse.
  A01's arms 2, 3 and 5 seeded `njt_stops` and "ready", and arm 4's stand-in returned the
  parse; they now seed and return a generation, and **no check or number changed** (42
  checks, FIXED). A02b's world now starts with no generation held and reads stations and
  route lines from the one held; its two checks that nothing was promoted by a download
  read the module record (`static_shared.archive_status()`), because `/api/status`'s
  `last_promoted_at` is now the held generation's assignment (the design's 3.5), the claim
  unchanged and printed beside it (21 checks, FIXED). A13's census of the seams read
  through a strict parser names the new `NJT_REFRESH_PERIOD_S` beside the cooldown base,
  as its amendment on `claude/a01-mint-allowance` did for those two; the four timing seams
  read through `seconds()` are the same four (VERIFIED).

- **A02, A02b, A06's evidence script and A13, on `claude/release2-step4b-refresh`, 2026-12-24.**
  Release 2, Step 4b refreshes the other five archives in the running process, serves a usable
  cache at a start whatever its age, and adds a strict seam. **Every `DISPOSITION` word and the
  tally stand**; what moved is where a publication meets something to keep:
  - A02 aged a cache a month so that a restart downloaded over it. A restart now serves it and
    its first check, due at once, downloads: the bad publication refused with every layer
    serving, the healthy one promoted (A5.2 and A5.3, their BEFORE lines verbatim; A5.4 is
    new, the same with no restart). And it reads `last_download_error`, `failed_downloads` and
    `degraded_members` off `/api/status` and only `last_promoted_at` off the module record, as
    A02b does (the design's "Open at the build", item 71): a fault in what `/api/status`
    publishes for either of the first two fails it.
  - A02b's restart 30 days on serves the cache with no download, and the refresh's check on the
    token the trains poll left brings the healthy copy and its 11 route lines. Its section 6
    asks for the staged download by name. Three checks are new, a damaged copy, a damaged
    successor and one over a generation without lines, each through the refresh.
  - A06's evidence script steps NJ Transit's checks through hours of a virtual clock, and
    `static-refresh-failing` now reads all six archives, so the other five read hours without a
    check. They are checked in its world as production's worker checks them, each answered 304.
    **No recorded number of NJ Transit's moved**; one check is new, that the five were checked.
  - A13's census names the new `PUBLIC_REFRESH_PERIOD_S` beside `NJT_REFRESH_PERIOD_S`; the four
    timing seams read through `seconds()` are the same four.

- **A03, on `claude/pytest-9-2-restore`, 2026-11-01.** pytest 9.2.0 (published
  2026-10-27) stopped the script at `KeyError: 'subway_station_routes'` before it measured
  anything, in the undo of its `MonkeyPatch`. `run_world` patched
  `main.app.state.subway_station_routes` on the same `MonkeyPatch` that `f03_world` had
  already patched it on, and from 9.2.0 `MonkeyPatch.setattr` takes the old value from the
  target's `__dict__`, where Starlette's `State` keeps nothing (it holds its attributes in
  `_state`), so both patches recorded the name as absent and the second undo deleted it
  again. The script now assigns the value after the world's patch, and the world's own undo
  clears it. **No check changed**: the same 27 checks with the same labels, and the
  repaired script's output under pytest 9.2.0 is byte-identical to the original's under
  9.1.1, `DISPOSITION` line included.

- **A02, A03, A06's evidence script, A09, A10 and A11, on `claude/release2-step4a-generations`, 2026-12-22.**
  Release 2, Step 4a holds the subway's, each railroad's, PATH's and the ferry's tables in
  one generation per archive, derives each group's state from what is held, and gives the
  subway's loaders the archive to read. What these scripts set or read under the fields it
  dropped goes through `backend/tests/held_generations.py`, as the 2026-09-05 directory's
  entry of the same date says, and **no check, count or `DISPOSITION` line changed**:
  - A03, A10 and A11 seeded stops or a routes index; they hold the same tables (FIXED,
    FIXED and VERIFIED).
  - A06's evidence script stands in for the five systems' loaders as F07 does: an archive of
    its stops at the subway's cache path, the argument the subway's other loaders take, and
    the other three's tables put through their modules' own derivations (FIXED, its arm).
  - A09 counts the lines served off the generation held, and times the route-shapes loader
    over the cache it names. Arm 1 closed, arms 2 and 3 standing, as before.
  - A02 resets the subway by holding nothing, and names the cache to the loader it calls.
    Three readings moved to the module record (`static_shared.archive_status()`), which says
    what a DOWNLOAD did: `last_promoted_at`, as A02b's did in Step 1, because `/api/status`'s
    is now the held generation's assignment (the design's "Open at the build", item 42), null
    while nothing is held; and with it `last_download_error` and `failed_downloads`, which
    `/api/status` still takes from that record, where A02b reads them. The claims are
    unchanged, and the printed label names the new source (FIXED). Claude confirmed the
    change by ruling (that list's item 55): fork point against tip, the script's output
    differs in that label, on seven lines, and otherwise only in one clock reading.
    `degraded_members` is read from `/api/status`, because check M5g says what `/api/status`
    names. **Amended 2026-12-23:** the first repair had moved it to the record with the other
    three, so M5g passed whatever degraded members `/api/status` named. Claude's pass on
    `bad194d` found it; no check's text, condition or count changed.

## The scripts

| Script | Finding | What it drives | Killed by (change made in a scratch copy, exit observed) |
| --- | --- | --- | --- |
| `a01_njt_fresh_token_rejected.py` | A01 (**FIXED**, `claude/a01-mint-allowance`) | Five arms, every request going out through njt_auth's own `_httpx_post` and transport and answered at httpx's socket layer beneath them. Arm 1: the real `TokenCache` and `njt_post` against an in-process fake RailData that mints every time and refuses every token, the ladder across a refused fresh token, and the allowance under sustained rejection from a cold cache. Arm 2: the real `_refresh_njt` and `_refresh_alerts` at the production cadences on a hand-cranked clock from noon Eastern across the next midnight, alone and in flight together. Arm 3: F05's failed-mint cooldown, the control. Arm 4: in a fresh interpreter, the real `main.lifespan` and poll loops over the `TOKEN_CACHE` the module builds at import. Arm 5: an over-age token, then a revoked one, through the allowance hold. | **Now a regression check on the repair**, each kill in a scratch copy, each **exit 1**: reverting `reject_fresh` in `njt_post` turns arm 1 red at 1 getToken and 10 data POSTs (not the record's 11 and 20: a refused fresh token buys no re-mint, so without `reject_fresh` the dead token stays cached and is re-posted by every call, with no hold) and arms 2 and 4 red with it, arm 2's first date spent by 6 min; lifting the allowance (its default raised to 100000) turns arm 2 red at 11 getToken POSTs on its first date, the account's ten gone at 3.5 h and NJ Transit's refusal drawn at 4.0 h, and arms 1 and 5 red; and the named mutations each go red as the ledger row records, M1 to M8 and M10 here, and M9, M11 and M12 (the freshness rule's three edges) in unit tests. **As the record of an open defect** it was killed by the spec fix and six second fixes, and an adversarial round moved its fake down to httpx's socket layer; that history is this cell at `d5f6d70`. |
| `a02_unreadable_trips_promoted.py` | A02 (**FIXED**, `claude/a02-publication-validation`), and F08 | The real staged download, validate and promote path and the real subway warmup over archives built on disk, the socket layer faked under httpx, on a virtual clock that moves by each backoff the warmup asks for; since Release 2's Step 4b its arm 5 through the refresh worker too. | **Now a regression check on the repair**, each kill in a scratch copy of the final tree, each **exit 1**: the `trips.txt` drain removed from `validate_subway_archive` (four checks red: the join still refuses the byte, under `stop_times.txt`'s name, so the mechanism's naming, arm 1's refusals by member and arm 5's error text go red); the join floor removed (five: the mechanism's sixth row through M2 to M6); the join floor accepting a call whose trip has no route (five, the same); the geometry gate's parse removed (three, among them M5g, the cold start's degraded member); the geometry gate not handed to `staged_fetch` (one, M5g); a geometry failure on a cold start refusing instead of degrading (one, M5g); the residual arm removed (A1.7 and A1b.7: with validation bypassed, the index loader's raise no longer discards the cache); and D2 reverted whole, the drains, the join and the geometry gate removed with `shapes.txt` required by presence again (fifteen; with the residual arm removed as well, twenty-three). **Exit 0, by design:** the `stop_times.txt` drain removed, because the join decodes the whole of this script's one-chunk `stop_times.txt` and refuses the byte with the same words (`test_static_data.py`'s byte past the join's first hit fails instead); the drain's floor of one row dropped, which a script about unreadable bytes does not reach (F08 and `test_static_data.py`'s floor tests fail instead); the join floor judging only the first call or accepting a parent that is no station (`test_static_data.py`'s walking and parent tests fail instead); `/healthz` never computing `subway-lines-degraded` (`test_api.py` and the contract scenario fail instead); and the loader's trip consumer reading the CSV itself, behavior unchanged, which `test_static_data.py`'s generator test fails. **As the record of an open defect** it was killed by the spec fix and seven second fixes, and an adversarial round moved `datetime` onto its virtual clock; that history is this cell at `d5f6d70`. |
| `a02b_njt_shapes_zlib_error.py` | A02b (**FIXED**, `claude/a02-publication-validation`; refined on `claude/static-rule-siblings`) | The real `validate_njt_publication` and `validate_njt_geometry`, staged path, `load_njt_static` and NJ Transit static warmup over the committed `njt_gtfs` fixture with one byte of `shapes.txt`'s DEFLATE stream damaged, on a virtual clock past the cache's old 30-day life, which since Release 2's Step 4b the refresh's check ends and no start does; since `claude/static-rule-siblings` also over caches that serve (section 6) and a cache whose `stop_times.txt` carries the damage (section 7). | **Since `claude/static-rule-siblings`, each in a scratch copy of its tree, each exit 1:** NJ Transit's cached check put back on `validate_njt_archive` (M3: section 7 red, attempt 1 returns nothing and attempt 2 downloads); that with the three siblings' residual arms back on their old four classes (R1: section 7, the same); the two-mode rule refusing in every mode, a cold start and a cache without lines alike (eight checks red, sections 4, 5 and 6 and the control among them: 34 attempts, 34 downloads, never ready, nothing named; refusing on a cold start alone turns seven red, section 6 not among them); the rule never refusing (section 6's first check: over a cache that draws, the lines go); and, since the operator's ruling of 2026-10-16, the mode keyed on the always-gate alone (M8, at NJ Transit's site or all three: section 6's second check, the cache without lines kept and the newer publication refused). Section 5's start 29 days on also names `shapes.txt`, the cached check's own record. **Exit 0 since the branch's review:** `zlib.error` dropped from the shared tuple (M1), five checks red before it; the shapes arms now degrade on any `Exception` and the gate names any class by member, so the script no longer reaches a tuple, and the loaders' unit tests kill M1 instead. **Recorded on `claude/a02-publication-validation`, each in a scratch copy, each exit 1:** `zlib.error` removed from both NJ Transit tuples (five checks red: no ready on attempt 1, 0 of 164 stations, the 29-day restart, and both residual-arm checks), and from the residual arm's tuple alone (the two residual-arm checks: the attempt raises `zlib.error` and the damaged cache is kept). **Known limit, exit 0:** the shapes arm's catch at the OPEN removed (a damaged local header, an unsupported compression method or an encrypted member raise before any byte is read; the branch's review found it): this script damages DEFLATE data, which fails on the read, so `test_njt_static.py`'s three open-failure tests are what fail. **As the record of an open defect** it was killed by the spec fix and thirteen second fixes, and an adversarial round made a `.env` override of either retry seam stop the run; that history is this cell at `d5f6d70`. |
| `a03_empty_board_hides_failed_feed.py` | A03 | The acceptance world of `backend/tests/test_f03_boards.py` through the real refresh path and the ASGI app, then the whole page (every script `index.html` loads) booted in a `node:vm` over the bodies the app served. | **Spec, backend:** station coverage carried per group independently of indexed arrivals: **exit 1**, backend checks red and frontend checks green. **Spec, frontend:** the board line warns on content age or an unavailable contributor for an empty board: **exit 1**, frontend checks red and backend checks green. **Ten second fixes, each exit 1:** keep an expired station's key; name the failing groups on an empty board; a new board field for expected systems; the two renderers rewording their own empty line; a caveat joined from the vehicle feed's groups; a caveat in the fetch layer; popup-only and panel-only repairs; a coverage field on `/api/subways` read by the page; a 503 for an unservable board. **Controls, exit 0:** sixteen renames across the tree. **Adversarial round, each exit 1:** a per-station `/api/subway-station-health/{station_id}` endpoint the popup and panel read for an empty board; the same coverage behind a query string on the board's own URL; the same coverage in a header on the board response, read by the page; the same coverage asked for by POST, which the harness cannot put to the app and so fails a request check that names the URL. The page's templated and query-string requests are now answered by the app, and any request the harness cannot answer is a checked quantity that must be 0. The driver now honours `NODE`. **Controls, exit 0:** a cache-busting query string on the board URL; `run_all.sh` with node off `PATH` and `NODE` set. **Known limit, exit 0:** a repair that speaks only through a synthesized service alert, because this world has no alert index and the app answers `/api/alerts` with an error. **Since `claude/a03-expected-contributors` (Step 2 of the freshness contract's Amendment 1, the backend half), PARTLY:** nine checks moved, the seven `[backend]` checks that recorded the board after expiry, at the cap, and in the stale-content and never-decoded worlds as identical to fresh empty service's, and the two `[rider]` checks after expiry and at the cap; each is now a regression check printing its BEFORE beside what it measures, and the stale-content and never-decoded ones also name their field, because fresh empty service's board now names 219's expected group too. The `[frontend]` checks for A and B and the `[rider]` checks for the stale-content and never-decoded boards still record the defect, Step 3's. **Kills of the repair, each in a scratch copy of the branch's tree, each exit 1:** `11e0dc5`'s application code, exactly the nine, each "the finding is back"; the route-to-group table emptied, the same nine; the never-decoded block omitted from the board, the never-decoded check. **Exit 0, by design:** expected groups without the union (219 expects the very group that fails, so this world cannot see it; the backend suite's 6.2 and 6.1 acceptance tests fail instead, and the f03 golden's board loses ACE from its `systems`), the Q9 prune removed, the 502 kept on a failed first poll, PATH's and the ferry's blocks left null, the monitor's board lines unchanged and the route check disabled, none of them on this world's path, each failing named backend tests. **Since `claude/a03-renderers-operator` (Step 3 of the freshness contract's Amendment 1, the frontend half), FIXED:** the four checks Step 2 left recording the defect, the `[frontend]` checks for A and B and the `[rider]` checks for the stale-content and never-decoded boards, are regression checks printing their BEFORE ("No trains" and nothing else) beside what they measure ("as of 10m ago" on A; "2 and 5 trains not reporting" on B), and one check is added: B and C differ in the served field (`fetched_at` null against a decode 200 s old) and share the rider's word. The two `[rider]` checks after expiry and at the cap, which Step 2's page read as "as of 3m ago" and "as of 10m ago", now read "2 and 5 trains not reporting" (Q11) and hold. **Kills of the repair, each in a scratch copy of `97e9fec` (Step 3's operator commit) under this script, each exit 1:** Step 2's frontend (`18f2f75`) under this branch's backend, 5 red, the four turned checks each "the finding is back" and the one that tells B from C; `contributorState` ignoring `feedTimestamp` (Step 3's M1), A's two checks, each "back"; the empty slot's replacement disabled (M2), 6 red, B's two and the two after expiry and at the cap each "back", B against C, and the control. **Exit 0, by design:** the 90 s grace removed (M3: C is 200 s past its decode), the status line's past-cap clause removed (M4), `.compact` left in (M7), the kind rule removed from `announcementWorthy` (M8), and every mutation of the operator's code and the subway's 200 board (M5, M5b, M6, M6b, M9), none on this world's path, each failing named tests in the node, browser or backend tier (Step 3's pull request tabulates them). |
| `a04_clock_offset_minimum.mjs` | A04 | The production page booted in a `node:vm` with an injected device clock and a fake event loop on monotonic time, so `map.js`'s own timers drive the polls for two hours after the correction. | **Spec:** reset the stored minimum when a sample exceeds it by more than 60 s: **exit 1**. **Thirteen second fixes, each exit 1:** a jump detector on the poll path; the minimum of the last 8 samples; the audit's monotonic anchor; four step detectors (a heartbeat timer, every frame, frames up to 2 s apart, a timer chain); 600 s and 3600 s windows; 10 and 30 minute re-baselines; the latest sample; trusting `performance.timeOrigin`. **Controls, exit 0:** renames of the offset, the train registry and the source table. |
| `a06_njt_refresh_budget.py` | A06 (NJ Transit's backend half, its token budget: **FIXED**, `claude/release2-step1-njt-refresh`; label A06b) | The real `njt_auth.njt_post_borrowed`, `TokenCache.borrow` and `_httpx_post` over a real socket to a fake getToken, getGTFS and getTripUpdates on 127.0.0.1, behind a host guard, through the refresh's own check (`static_refresh.check_njt`), the trains poll's door and, for one case, the real cold start's load: the design's 3.4 cases (R1, R2, R5b, R3, Q18, Q2, E1, E2, T1 to T4 and T7), printing per case the getToken POSTs from the refresh and in the world, getGTFS POSTs from the refresh, the outcome, the cache and the live generation unchanged or not, and the token after. 0 getToken POSTs from the refresh in every case. BEFORE (the design's measurements through `njt_post`): 1 at `MAX_TOKEN_AGE_S`, 2 in one attempt. | **Now a regression check on the repair**, each kill in a scratch copy, each **exit 1**: the refresh calling plain `njt_post` (mint and confirm included, the design's mutation 3); `invalidate` on a refusal (9); `confirm` on its 200 (10); a refused token posted again after the next decode (12). **Exit 0, by design:** the build as committed. |
| `a06_njt_refresh_evidence.py` | A06 (NJ Transit's backend half, its evidence triggers: **FIXED**, `claude/release2-step2-evidence-triggers`; label A06c) | The real `main.lifespan`, trains poll and refresh worker over a real socket to a fake getToken, getGTFS and getTripUpdates on 127.0.0.1, behind a host guard, the clock moved by the script and held still between its moves, the worker's jitter pinned at 0.5. Eleven shapes, each from a fresh world: 2026-11-03's (trip ids the held schedule lacks: the MISS run's check at once adopts the publication, the mismatch rule having joined and checked 0), 2026-11-22's (the behind run's), run 445's (the rungs read `unchanged` at 10, 20, 40 and 60 minutes, take the publication at the rung after it appears, and stop with the evidence), 2026-11-22's with its misses thinned to 0 (the rungs go on while the behind run holds), counts moving about Q9's 3 and Q8's 5 (one check each), three refused candidates (`static-refresh-failing` on the third, `/healthz` 200), getGTFS refusing every token outside and inside an allowance hold (the age arm at three periods plus one second, and the hold's time left out), a usage-limit refusal during a behind run (no rung before the timer), the API first (held back for more than three periods with one `held_back_since` and no code), and steady state (nothing). Per shape it prints each check's trigger, instant and outcome, the adoption, `/healthz`'s codes and when, `production:njt-schedule` as the monitor prints it over that `/api/status`, and the getGTFS POSTs it made (condition 7). | **A regression check on the repair from its first commit**, each kill in a scratch copy, each **exit 1**: the design's mutations 1 (ADDED counted as misses), 2 (the MISS trigger gated on `can_judge_schedule`), 3 (the evidence condition dropped from the rungs), 5 (the FAIL text back to "redeploy"), 6 (the code made gating), 7 (the stop trigger dropped), 8 (the rungs on the MISS run alone, and on the behind run alone), 9 and 11 (a run restarting at each decode past its trigger), and 12 (held-back time counted in the age arm); and a usage-limit failure taking a rung, evidence starting a check after one, the mint holds not left out of the age arm, the failures arm at 2, the age arm at `>=`, and an evidence check waiting for a rung where it should run at once. **Exit 0, by design:** mutations 4 (the withholding) and 10 (`production:healthz`'s WARN beside a refused `njt-static`), which this script does not drive; `test_njt_refresh_evidence.py`, `test_njt_witness_poll.py` and `test_contract_monitor.py` kill them. |
| `a06_frontend_static_once.mjs` | A06 (frontend half: **FIXED**, `claude/release2-step4c-stamps`; PARTLY from `claude/release2-step3-page-stamp-reload` until it) | The production page booted in a `node:vm`, three pages in their own contexts, over a modelled server that answers by the policy a contained Python probe reads from the real backend, and a modelled HTTP cache (each answer reused or revalidated by its own Cache-Control and ETag). **Since Release 2, Step 4c, rewritten for all eleven loaders.** Each of the six archives a live answer names is swapped twice in the running process, a minute apart, its stations renumbered and its rows trailing its tables, across 25 simulated hours, a backend restart, a hidden tab and its returns: ten loaders ask once per stamp at the stamped URL, their tables replaced whole. Nothing joins across stamps (vehicles' names and tracks, NJ Transit's links and glides, every system's stop alerts, every board), each count beside a control that the same reading sees joins while the stamps agree, for the four systems as for NJ Transit (the review round's F5 on PR #168). AirTrain's is said for what it is: stamped, revalidated at a page load, named by no live answer, changed only by a deploy. A second world (the design's 6.4): Metro-North absent at boot from both railroad endpoints and from the railroads' envelope, assigned at t = 360 s, drawn in the open page after the next poll that names it. It is red on items 32's, 36's and 37's policy, which it only printed until then. 94 checks. It prints its two old records' lines as BEFORE. **Its red run, the rewritten script over `6224bd2`'s code, exit 1:** 56 of the 94, every one of them about the four systems' archives, and none of NJ Transit's own. **Its mutations:** Step 4c's, in the design's 6.4 record. The next cell is its kill record as the record of an open defect, as it stood at `fa45da7`. **Step 3's version of this row,** its red run over `fa45da7` and its two correction rounds, is this cell at `6224bd2`. | **Spec:** an hourly re-read of the PATH routes after success: **exit 1**. **Twenty-four second fixes, each exit 1**, among them a refreshing `retryUntil`, re-reads on visibility, focus, page show, coming back online, a new static generation (in a body key or a header), a missing route, a server-day rollover, a backend restart or an expired `Cache-Control`; a scheduled or generation-driven page reload, a meta refresh and `history.go(0)`; property handlers in place of listeners. **Controls, exit 0:** renames, the kickoff split into its own file, `defer` on every script tag, window-qualified globals. **Adversarial round, each exit 0 before and exit 1 after:** an hourly re-read of all eleven loaders deferred through `window.requestIdleCallback`, `self.requestIdleCallback` or `window.queueMicrotask`, and one keyed on a `static_generation` body key no fixture carried; and twenty-one more of the same kind, among them `scheduler.postTask`, the `top`, `globalThis` and `document.defaultView` spellings, an API the script does not model, a `MessageChannel`, `navigator.locks`, Leaflet's `L.Util.requestAnimFrame` and `L.DomEvent.on`, four other generation keys, a header parsed as a number, extra `setInterval` arguments, a message the page posts itself, and a reload timed from `performance.timeOrigin`. The script now runs `requestIdleCallback`, `queueMicrotask`, `scheduler` and `postMessage` on its clock, gives every live body seven announced keys, and fails a setup check when a function is handed to a `window`, `self`, `navigator`, `L.Util` or `L.DomEvent` member it does not model. **One more control, exit 0:** modelled globals reached through `self`, `top`, `globalThis` and `window`. **Known limit, exit 0:** an API reached only after a `typeof` test on a bare name the page's context lacks. **Amended 2026-12-14 (Step 3's correction round 1, PR #168):** its probe also reads from the real backend what `/api/njt-stops` answers the `g` of the generation the rows were decoded under while a newer one is live (item 32) and which generation `/api/alerts` names after a successful fetch and a swap (item 36); its world moves the rows 5 s past the minute, adds one injected train dwelling at New York Penn, and has each open panel ask its board as the rows move, so a 409 moves the tables ahead of the trains on screen until the next trains poll (item 33's window); it prints item 33's two counts at every such step, the links drawn and the glides joined to a table of another stamp than their rows', both 0, beside a control counting both while the stamps agree; its count of trains glided across stamps is replaced by the second of those. 45 checks, still PARTLY. |
| `a09_unbounded_upstream.py` | A09 (arm 1 closed, `claude/a02-publication-validation`; its route-shapes arm 1d closed, `claude/static-rule-siblings`) | The real `staged_fetch`, default transfer, subway validator and subway warmup, the socket layer faked under httpx; the large bodies generated as they are served; for 1d, the warmup over a publication with 150,002 `shapes.txt` points. | **Arm 1d pins the route-shapes move since `claude/static-rule-siblings`, exit 1:** the loader put back inline in `_warm_subway_static` (M7: 1d.1 red; run on the tree before the move, 1,063 ms against 980 ms alone). **Arm 1 pins the repair since `claude/a02-publication-validation`; each exit 1:** `staged_fetch` validating inline again (all eight of arm 1's checks red: no `TimeoutError`, the stage promoted, the loop held); the same with a bare `sleep(0)` after validation, this cell's control while arm 1 recorded the finding and still not a fix (the same eight). **Known limit, exit 0:** the subway's cached-archive check put back inline with `staged_fetch` left off the loop; arm 1 starts from a cold cache and never runs that check, so `test_a_slow_validation_does_not_hold_the_serving_loop` in `backend/tests/test_static_data.py` pins it instead, and fails. **Arms 2 and 3, still the finding. Spec, each exit 1:** arm 2, a byte ceiling in the transfer; arm 3, a member ceiling at validation. **Seven second fixes, each exit 1:** size gates after the transfer at 48 MiB and 128 MiB, and a declared-length check at 128 MiB; member ceilings at 64 and 65,535 (the 65,535 one re-run on the branch, exit 1); expanded-size limits at 48 MiB and 1 GiB. **Controls, exit 0:** two private renames. **Adversarial round, each exit 1:** a 256 MiB or 200:1 ceiling on each required member, in `validate_subway_archive` and in `require_members`, and each half alone; a 1,000:1 ratio ceiling; a 256 MiB ceiling on every member. The reviewer's version had left the script green while arm 3's 2 GiB sat on an extra member nothing reads, so the expansion moved to `stop_times.txt`, a member the validator requires and the routes loader inflates whole. **A known limit no longer, exit 1 since the branch:** a 256 MiB ceiling in `parse_member` alone. While validation parsed only `stops.txt` and `transfers.txt` it bounded what validation read and left `stop_times.txt` promoted at 2 GiB (exit 0); validation now parses `stop_times.txt` through `parse_member`, so the ceiling refuses arm 3's archive (3.3 and 3.4 red). **Arm 1's kills at `d5f6d70`, each exit 1:** its spec, `staged_fetch` suspending once after validation, and three second fixes, the validator, the whole publication or the warmup moved off the loop. |
| `a10_headerless_lirr_clock.py` | A10 (**FIXED**, `claude/a10-headerless-generation`) | The real railroad and subway decoders and the real refresh and block-building path through the ASGI app, over generations built from the committed captures with headers stamped and stripped. | **Now a regression check on the repair**, rewritten with the BEFORE of each of the twelve checks the repair moved beside its AFTER, and one check added: the railroad's failure-only control, whose envelope keeps 900 and whose `feed_age_s` reads 100.0, the one clause of Amendment 1's Step 1 acceptance the record never checked (33 checks, from 32). Each kill in a scratch copy of the branch's tree, each **exit 1**: the application code at `b27dc6d` under the rewritten script (12 red, each printing "the finding is back"); the producer recording only dated, admitted systems again (9: section B's five and section D's four); the envelope branch as it was, firing on a headerless success (3: the envelope and both `feed_age_s` checks); the branch deleted outright (1, the added check: the failure-only control's envelope reads null); and contract 6.1's reader reverted to the value read `c3e3091` replaced (12: B's five, C's three, D's four). **Exit 0, by design:** Metro-North left absent from the map rather than `None`, since its block reads null either way; `backend/tests/test_feeds_railroad.py`'s membership tests fail instead (4). **The reader's witnesses:** this script was its only one, the reverted reader leaving the backend suite green (1763 at `1e3e73d`, 2178 at `b27dc6d`); since the repair `test_feeds_railroad.py`'s timestamped, headerless, failed transition test is a second (1 of 2185 failed at the branch's second commit, 1 of 2193 at its sixth). **As the record of an open defect** it was killed by the spec fix and nine second fixes, with the reader's value read as a control exit 1 on purpose; that history is this cell at `b27dc6d`. |
| `a11_estimated_lirr_train_numbers.py` | A11 | The committed LIRR capture through the real decoders, `fetch_railroad_trains`, and the ASGI `/api/railroads` and arrivals routes. | **Spec:** the existing trip-to-label join applied to placement rows: **exit 1**. **Two second fixes, each exit 1:** the train number passed into the placement builder; an identity memory across polls in the poller. **Control, exit 0:** renames and an extracted helper. |
| `a12_path_fallback_color.mjs` | A12 (**FIXED**, `claude/release2-step4c-stamps`) | `index.html`'s scripts in a `node:vm` with a stub DOM that computes an SVG shape's fill the way CSS does (cascade, `var()`, `currentColor`), around PATH trains drawn before the route table lands. | **Now a regression check on the repair** (Release 2's Step 4c, ruling 88: a routes table's first load draws its system's marks again): the two checks that recorded the finding now ask for the route's red from the moment the table lands, before any later poll, by one re-render each, and the other eight are as they were. **Its red run, the rewritten script over `6224bd2`'s page, exit 1:** those two and no other. **As the record of an open defect:** **Spec:** the re-icon gate keyed on route and resolved colour: **exit 1**. **Twenty-six second fixes, each exit 1**, among them re-icons at table load, in the stale sweep and after the loader resolves; in-place repaints through `style.fill`, `cssText`, `setAttribute`, `!important`, a presentation attribute, `innerHTML` and `outerHTML`; custom properties on the root, the map container and the marker; a class with a page stylesheet or an adopted one; remove and re-add. **Controls, exit 0:** renames, `currentColor` markup, the fill moved to a stylesheet, a file split, changed timings, and two non-fixes the cascade outranks. |
| `a13_env_seams_accepts_nonpositive.py` | A13 | The real `env_seams.seconds`, every call `import main` makes to it replayed as made, then `main.app` started through the ASGI lifespan protocol, as `uvicorn main:app` starts it, under each value. | **Spec:** `seconds()` raises on a nonfinite or nonpositive value: **exit 1**. **Ten second fixes, each exit 1, four of them run again from the verifier's own patches:** fall back to the default with a warning; refuse at startup in `main.lifespan`, in an app wrapper, in a router's lifespan or at import; a per-seam keyword; a new parser at the call sites; clamps at the poll sleep, the retry rung and the retention cap. **Controls, exit 0:** renames of every private helper it drives. |

Four rows of section 2 have no script here because they restate a row of the
2026-09-05 record that is still VERIFIED, and that record's witness is theirs: A05 is
`f06_partial_startup_no_recovery.py`, A06's backend half is
`f07_static_never_refreshes.py` (PARTLY since Release 2, Step 1: its NJ Transit arm fixed,
the token budget of which A06b here pins), A07 is `f04_airtrain_historical_reference.py`, and A08
is `f14_accessibility_gaps.py`. The 2026-09-05 `run_all.sh` re-derives each of them on
every commit, so their rows lean on it rather than re-proving it.

Two scripts carry a choice their rows should not hide.

- **A06 exists, so this harness runs eleven scripts, not ten**, and A06b, its NJ Transit
  budget on Release 2's Step 1, makes twelve, and A06c, its evidence triggers on Step 2,
  thirteen. The rule for adding it
  was that the production loaders could be driven in a `node:vm` in under a hundred
  lines of harness, the way F14 drives rider actions. They can: the driving core was
  98 lines (counted as code lines, not blank and not comments, over the preamble and
  the harness sections). But that core stayed green under genuine repairs (a page
  reload on a new static generation, a handler set as a property, a re-read deferred
  through an idle callback), and closing them, first in the script's own tightening and
  then in the adversarial round, took a modelled environment (a restart, the tab's
  lifecycle, navigation, the browser's deferral APIs) and more harness: counted the
  same way, the harness as committed is 187 lines. If the rule is read as a ceiling on
  the whole harness, delete the script and its `run_all.sh` line, and A06's frontend
  half becomes UNMEASURED with this paragraph as the reason.
- **A09's arm 2 streams 512 MiB**, past the "tens of megabytes" first planned for it.
  At 64 MiB the bound sat at under twice the roughly 40 MB live publication the
  repository describes, so a ceiling with ordinary headroom (128 MiB) left the script
  green under a genuine fix. The body is generated as it is served and the stage file
  is removed, so a run costs about 140 MB of memory, 0.5 GB of transient disk and
  about eight seconds. The row states 512 MiB as the bound measured, as it states
  70,005 members and 2 GiB expanded in `stop_times.txt` for arm 3.
