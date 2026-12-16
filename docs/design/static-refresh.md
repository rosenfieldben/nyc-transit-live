# Schedules that follow their publishers: static refresh in a running process (F07 and A06 first)

**Status:** DESIGN, for review before anything is built. **Amended 2026-11-28: DECIDED.** Ben answered section 5's twenty-five questions on 2026-11-28, on Claude's rulings (named later in this paragraph, with the count), and the answers are recorded in the Decisions at the end; the questions and their recommendations are kept as posed. Nothing is built (**Amended 2026-12-09, `claude/release2-step1-close-out`:** Step 0 is built and merged, PR #159, `23aaff0`, 2026-12-06, no deploy, and Step 1 is built, merged and deployed, PR #163, `46c26cd`, 2026-12-09; 6.0 and 6.1 record their watches; **Amended 2026-12-13, `claude/release2-step2-close-out`:** Step 2 is built, merged and deployed, PR #165, `5f408e8`, 2026-12-12, and 6.2 records its watch). It is written on
`claude/design-static-refresh`, forked from `main` at `16d1c19` (PR #150's merge, committed
2026-11-28 08:12:41 UTC, 03:12:41 Eastern), and it is documents only: this file, then pointers
to it in `docs/reviews/audit-2026-10-12.md` as the branch's last commit, made after the
republication branch (`claude/njt-republication-2026-11-27`) merges, since that branch edits
the same file. **Amended 2026-11-29:** that branch merged through PR #153 as `5d55776` on 2026-11-29, `main` was merged into this branch, and the branch's last commit adds the ledger's pointers (A06's row to this design, and the alarm's note to the Decisions' Q5 row), A1z5's row on the flake list in `docs/reviews/map-redesign-rounds.md`, and the clauses marked "Amended 2026-11-29" where the merged record reads otherwise than `a0ed9f4` (the paragraph "Written against `16d1c19`", below). It changes no code, no test, no fixture, no golden and no witness script, and it
deploys nothing. Writing it spent no NJ Transit mint, dispatched no monitor run and re-ran none.
**It decides nothing.** **Amended 2026-11-28:** that was so as posed; Ben decided it on 2026-11-28, on Claude's rulings from the review pass at `11c2dee` and after `909f30a`. 17 answers match their recommendation as posed; 2 match it in what they decide and restate its reason (Q14, whose `njt_stop_schedule` arm is Ben's answer, and Q25); 5 carry an addition or a change (Q2, Q4, Q5, Q18 and Q21); and 1 reverses its recommendation (Q6): 17 plus 2 plus 5 plus 1 is 25. Of the proposals made without a question, 5.1's item 25 is reversed, and items 24 and 37 are amended by the answers. Every choice Ben owns is a numbered question in section 5, each with a
recommendation and the evidence that leads to it, and every proposal the body makes without
asking is listed there by name, so that a decision can reject it by name, as Amendment 1's A1.5
did for the freshness contract. **Amended 2026-11-28:** the answers reversed item 25 by name, and they are recorded in "Decisions, 2026-11-28", appended at the end in the form of the freshness contract's "Decisions, 2026-09-12"
(`docs/design/freshness-contract.md:1507`): an opening paragraph, a table of Q, Answer and Consequence, then "What changed in the body, and where". The body is amended in place where an answer changes it, each amended sentence marked "Amended 2026-11-28" at the sentence; each question of 5.2 is kept as it was posed, with its recommendation; and 5.1's items are amended where an answer changes them, marked. **Amended 2026-11-28 (second ruling):** Claude ruled a second time that day, on its look at `273b6e2`, and Ben accepted it the same day: a check Q21's interlock holds back is a good check, the outcome is named `held_back`, 4.10's runbook covers any deploying merge, and the other readings stand, Q21's margin marked provisional. It is recorded at the end of the Decisions, after their Readings, and each sentence it changes beyond the rename is marked "Amended 2026-11-28" with "second ruling" beside the date and its question where it has one. **Amended 2026-11-28 (third ruling):** Claude ruled a third time that day, on its look at `566f748`, and Ben accepted it the same day: a deploying merge goes ahead only when `static_archives.njt` reads `last_check` `unchanged` or `promoted`, `held_back_since` null and `last_checked_at` no older than one of NJ Transit's timer periods, 6 h at Q2's period, and otherwise waits for a check that reads so unless the deploy cannot wait, a publication newer than the last check being a limit no read can see; Q21's interlock serves the counts it judged by, as `static_archives.njt.interlock_counts`; and the second ruling's reading of Q21 is confirmed, its words "stands as posed" an overstatement that was the ruling's. It is recorded at the end of the Decisions, after the second ruling's record, and each sentence it changes is marked "Amended 2026-11-28" with "third ruling" beside the date and its question where it has one. **Amended 2026-11-28 (fourth ruling):** Claude ruled a fourth time that day, on its look at `3264d44`, and Ben accepted it the same day, the last ruling on this design: a `refused` check whose candidate's `content` is known and differs from `held_back_content` ends a hold, clearing `held_back_since` and `held_back_content`, since a changed publication is a new candidate; the read before a deploying merge gains a fourth condition, that `/healthz` names neither `njt-mint-quota` nor `njt-mint-allowance`, and records four values; the interlock judges only on a trip-update body the trains poll decoded within `OBS_MAX_S` (600 s, `backend/cache.py:91`), and with none, or an older one, neither decode can judge, `interlock_counts` then set with `trip_updates`, `live` and `candidate` null; the runbook's Redeploy for NJ Transit's refresh is licensed by a FAIL on `production:njt-schedule`, whatever `last_check` reads and whether or not a hold is in force, and its record goes in the day-one record that opens that deploy's close-out branch; and 3.5's verdict WARNs on a difference while a hold is in force, its FAIL arms for a `refused` or `failed` last check applying only with none. It is recorded at the end of the Decisions, after the third ruling's record, with what it leaves to the build listed after it under "Open at the build", and each sentence it changes is marked "Amended 2026-11-28" with "fourth ruling" beside the date and its question where it has one.

**Written against `16d1c19`.** Every citation is a repo-relative `path:line` at that commit, and
the application code cited is its code; a line at another commit is written
`commit:path:line`. **A "today" or a "currently" below is the world at `16d1c19`** unless a
sentence beside it says otherwise. "The ledger" is `docs/reviews/audit-2026-10-12.md` at
`16d1c19`, cited as `ledger:line`; its Section 1 is the 2026-10-12 report as delivered, so that
report's findings are cited there too. "The 2026-09-05 report" is
`docs/reviews/audit-2026-09-05.md` at `16d1c19`, cited as `audit-2026-09-05.md:line`. **Amended 2026-11-29:** the third
incident's record was written on `claude/njt-republication-2026-11-27`, another session's branch,
and merged to `main` through PR #153 as `5d55776` (2026-11-29 13:40:30 UTC, 08:40:30 Eastern, the pull request's `mergedAt`; parents `16d1c19` and `a9eb16e`). This design cites it as it stood at `a0ed9f4`, as **the republication record at `a0ed9f4`**
(`git show a0ed9f4:docs/reviews/audit-2026-10-12.md`, committed 2026-11-28 10:36:40 UTC,
05:36:40 Eastern), its lines as `record:line`. Until that commit it was `a236c11`; `a0ed9f4` adds day one at 20
checked trips and two timeline rows (record:663 and :664), so its line numbers after 662 are
`a236c11`'s plus two. **Amended 2026-11-29:** six commits followed `a0ed9f4` on that branch before it merged: `c92c6ac` (which account the alarm's notice goes to is not measured), `fe168e2` (the alarm's note reworded), `e2bab09` (the watch's first tick, run 482), `a0dd642` (the verification round's fixes, 16 lines of the record changed, by `git diff` from `e2bab09` to `a0dd642`), `e1a43d7` (the watch's second tick, run 483) and `a9eb16e` (Claude's pass, five edits). `a0ed9f4` is an ancestor of `main`, so its lines still answer, and the citations stay pinned to it. The merged record, `docs/reviews/audit-2026-10-12.md` at `5d55776`, is cited as `merged:line`; its lines after 664 are `a0ed9f4`'s plus two, run 482's and run 483's timeline rows being inserted there (merged:665 and :666). Every sentence and number this design takes from the record was read again against it on 2026-11-29. Of the 89 citations (61 `record:` tokens and 28 continuations such as `:649`), 6 cite words or numbers the merged record gives otherwise: 1.1.3's window, 1.2's run 479, 1.3's opening quotation and its "addressed to Ben", and 2.3's run 479 and riders' window. Each keeps `a0ed9f4`'s words, with a clause marked "Amended 2026-11-29" with "merged record" beside the date, which gives what the merged record says and the commit that changed it. One more, 1.1.3's quotation of the alarm's lag, gained only an Eastern clock inside its quotation marks ("from 20:13:00 UTC, 15:13:00 Eastern", merged:668, `a0dd642`) and is not counted. Clauses so marked that correct no citation: 1.1.3's, that the watch closed (merged:589, :665, :666); 1.3's, that a web notification would measure the lag too (merged:619); and, unlabeled, section 2's records and 5.3, which name the merged record as a source beside `a0ed9f4`. That incident is quoted from the record and was not measured again.

**Times** are UTC, with Eastern in parentheses for human events. Eastern is UTC minus 5 h at
every instant after 2026-11-01 06:00 UTC and UTC minus 4 h before it (2026-07-10 below). A monitor run is named by its number, with its databaseId and `created_at`
where it first matters. A publisher's change known only to lie between two runs is given as
that pair of runs, because the pair is what was measured.

**Every number below is measured, and each says where it came from:** a run's log line or
`created_at` (`gh run list` and `gh run view --log`, read for this design on 2026-11-28), a
deployment record's statuses (`gh api .../deployments/<id>/statuses`, the same day), a line of
a record at a commit, or a command over the code at `16d1c19`. A span between two instants is
arithmetic over the two literals beside it. A memory figure names its instrument
(tracemalloc, footprint or getsizeof) and its conditions (one archive alone or the warmups
together, a cached archive or a cold one), because the same structure measures differently
under each (2.1).

**What it answers.** Item 6 of the ledger's release order, "F06 and A05, F07 and A06, as
Release 2 design work" (ledger:923-929), in the order the ledger's amendment of 2026-11-22 set
(ledger:682-694): F07 and A06, the backend's half, first, with A09's off-the-loop rule in from
the start, and F06, A05, F09 and H2 riding where they touch the same warmups. In the 2026-09-05
report's terms it is Release 2, "continuous operation" (audit-2026-09-05.md:357), whose work is
F06 to F09 and F13, "snapshot refresh and per-provider recovery", and whose completion measure
reads "Cold-start partial failure heals; expired static data refreshes; stopped tasks are
detected."

**The auditors' words, verbatim**, copied from the files at `16d1c19`. The 2026-09-05 report's
headings carry a dash, so each is named here in prose and its body is quoted whole.

F07, "Static schedules do not refresh after successful warmup" (audit-2026-09-05.md:208), its
five paragraphs (:210-218):

> **Evidence:** [startup-only tasks](https://github.com/rosenfieldben/nyc-transit-live/blob/625861759bc6975dfe79323caaccf97f9ead3879/backend/main.py#L323), [successful warmup returns](https://github.com/rosenfieldben/nyc-transit-live/blob/625861759bc6975dfe79323caaccf97f9ead3879/backend/warmups.py#L184), and [NJT load-time age/validity checks](https://github.com/rosenfieldben/nyc-transit-live/blob/625861759bc6975dfe79323caaccf97f9ead3879/backend/njt_static.py#L968).
>
> Cache-age and service-calendar checks run when loaders execute. Successful warmup tasks return permanently. A long-lived process can cross an archive-age threshold or a schedule's validity boundary without reloading, revalidating or attempting a new publication.
>
> **Impact:** route geometry, trip joins, station service and NJT schedules can remain outdated despite healthy realtime HTTP traffic. Frequent deployments may incidentally conceal the problem; they are not a refresh policy.
>
> **Remedy:** periodically construct and atomically publish complete immutable snapshots, retaining the last usable one during failures. Use publication changes and service validity to select refresh times. Report snapshot version, loaded time, valid-through date and next refresh. Let clients detect changed static versions and update their registries safely.
>
> **Acceptance:** simulate a validity boundary and a changed publication in a running service; the new snapshot is adopted without restarting, while a bad replacement leaves the prior usable snapshot intact.

F06, "Partial static startup failures persist until restart" (audit-2026-09-05.md:196), its five
paragraphs (:198-206):

> **Evidence:** [railroad warmup](https://github.com/rosenfieldben/nyc-transit-live/blob/625861759bc6975dfe79323caaccf97f9ead3879/backend/warmups.py#L192), [bus index task](https://github.com/rosenfieldben/nyc-transit-live/blob/625861759bc6975dfe79323caaccf97f9ead3879/backend/bus_static.py#L301), and [startup scheduling](https://github.com/rosenfieldben/nyc-transit-live/blob/625861759bc6975dfe79323caaccf97f9ead3879/backend/main.py#L323).
>
> Railroad warmup retries when both systems fail. If one succeeds, it marks the aggregate `ready` and terminates. Injecting a first-call-only Metro-North failure left `MNR_stops=None`, aggregate status `ready`, and exactly one attempt per system, even after the shortened retry interval elapsed. Bus indexing likewise terminated after one injected failure although the second call was programmed to succeed. Partial bus builds also rely on a later startup for another build.
>
> **Impact:** a temporary startup failure can leave missing railroad stations, arrivals and geometry, or missing bus route geometry, for the entire process lifetime. Working GPS markers can make the partial railroad loss less obvious.
>
> **Remedy:** keep successful components available while independently retrying failed operators/boroughs. Publish per-component readiness and degradation. Coordinate frontend static-data reloading: a loader that stops permanently after the first partial nonempty response will otherwise miss repaired data.
>
> **Acceptance:** one provider fails at boot, recovers without a deployment, and its stations/routes appear in an already-open browser without a manual reload.

A06, graded Medium, "Static schedules never refresh after successful startup" (ledger:261), its
three paragraphs and its code-evidence line (:263-269):

> **Failure.** Static warmups return when ready and are started once. File-age policies are checked during loading, not periodically in a long-running process. New schedules, trip IDs, routes and service-calendar expiry can therefore outlive the data loaded into memory. Frontend static loaders also stop after their first usable result.
>
> **Impact.** New ferry trip IDs can lose route joins, schedule-dependent NJT behavior can retain an old service calendar, and route/station changes require a restart or reload. MTA states that railroad GTFS changes frequently and offers supplemented subway schedules updated hourly, so a startup-only strategy is materially different from current service coverage. This is another documented unresolved design limitation.
>
> **Repair.** Add jittered, per-source refresh with staged validation, generation/version identifiers and atomic snapshot swaps. Keep last-known-good data on failure and ensure browsers discover changed static generations. Coordinate NJT refresh with the authentication budget. Test a process crossing a service-day boundary and a changing upstream publication without a restart.
>
> Code evidence: [backend/main.py:330](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/main.py#L330) · [backend/warmups.py:193](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/warmups.py#L193) · [backend/warmups.py:269](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/warmups.py#L269) · [backend/warmups.py:462](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/warmups.py#L462)

A05, graded Medium, "Partial startup success prevents failed static systems from recovering"
(ledger:251), its three paragraphs and its code-evidence line (:253-259):

> **Failure.** Railroad warmup returns permanently once any system has usable stops. If LIRR loads and Metro-North fails, partial data is correctly served, but the missing system is never retried. Bus indexing has the same one-build limitation for failed boroughs.
>
> **Evidence.** A fake loader that would recover on its second call was invoked only once: warmup finished, status was ready, and Metro-North stops remained absent. This is an unresolved prior audit finding, not a newly introduced regression.
>
> **Repair.** Keep serving healthy components while scheduling independent retries for failed components. Expose ready/degraded status per system rather than letting a single ready flag imply completeness. Verify boot with one failed system, subsequent upstream recovery and no process restart.
>
> Code evidence: [backend/warmups.py:195](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/warmups.py#L195) · [backend/warmups.py:220](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/warmups.py#L220) · [backend/warmups.py:246](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/warmups.py#L246) · [backend/bus_static.py:302](https://github.com/rosenfieldben/nyc-transit-live/blob/1e3e73d11cedd1a12cbdb70c69b05901d66ba4b2/backend/bus_static.py#L302)

The ledger's amendment of 2026-11-22, whole (ledger:682-694):

> **Amended 2026-11-22: item 6's refresh goes first.** F07 and A06, the backend's half, are
> re-graded High by the second production incident of it (the live list's first row) and move
> to the top of this order, ahead of items 4 and 5; items 1 to 3 are built. Nothing else in
> item 6 moves with them unless the design needs it: A09's off-the-loop rule is in that design
> from the start, as item 6 says, and F06, A05, F09 and H2 ride it where they touch the same
> warmups. Two things the incident adds to its acceptance. **The fix is not a timer alone.**
> NJ Transit republished at least three times in ten days and its realtime feed can move
> before its schedule endpoint does (run 445), so a refresh that finds the schedule unchanged
> must try again soon, and `njt-schedule-behind`'s own count is the signal that says when it
> is wanted. **And the swap has to be whole:** stations, routes, trips and lines are read
> together by every poll, so a refresh that replaced one of them under a decode would be the
> incident over again for a poll. A refresh reuses the live token (item 6), so it costs no
> mint.

One clause of it is measured otherwise in 2.7. "A refresh reuses the live token (item 6), so it
costs no mint" holds while the live token stays good: a refresh attempt through the shipped
chain sent 0 getToken POSTs under the twelve-hour ceiling (`MAX_TOKEN_AGE_S`,
`backend/njt_auth.py:302`), 1 at it, and 2 in one attempt, the most the code allows, since the
download calls `get()` at `backend/njt_auth.py:1432` and once more at `:1455` (measured for this
design on 2026-11-28 against a local fake token server; 2.7 gives every case).

And item 6 itself (ledger:923-929):

> 6. **F06 and A05, F07 and A06, as Release 2 design work** (F07 and A06 first of all since
>    2026-11-22, as amended above), with A09's off-the-loop
>    rule designed in from the start, because a periodic refresh turns a startup stall
>    into a recurring one: whatever runs every few hours must not be able to stop the
>    serving loop for as long as a cold start can. NJ Transit's refresh reuses the
>    live token rather than minting, since a refresh that mints spends the budget item
>    1 exists to protect.

**The three witnesses.** Each is a process holding an NJ Transit schedule NJ Transit had
replaced, the republication record's count ("Three times in production within four weeks",
record:592, where the ledger at `16d1c19` still reads "Twice in production within three weeks", ledger:592), and
each is set out in 1.1:

1. **2026-11-03 to 2026-11-07, stop ids** (and trip ids, from seven digits to one to four):
   positions and boards joined to the wrong stations (1.1.1).
2. **2026-11-12 to 2026-11-22, trip ids**, numbered 1 to N afresh in a new publication: other
   trains' destinations and numbers (1.1.2).
3. **2026-11-27 to 2026-11-28, trip ids again**, with PR #145's rule carrying the rows: each
   refuted train shown its own number (1.1.3).

A possible fourth window, 2026-11-10 to 2026-11-12, is set out in 1.1.4 and posed for the ledger, not counted (Q15). **Amended 2026-11-28 (Q15):** answered yes: it goes on the ledger's live list as a possible window, with its bounds and the word "unmeasured", for the ledger to rule on, and stays out of the count of three. This document records the answer; the ledger's row is the ledger's to write.

**Out of scope, and said so.**

* **The age limit on a stalled feed's rows.** The third of the live-list notes the republication
  record adds on 2026-11-28, "a contributor whose content has stopped has no age limit on a
  board" (record:620), is a question the record itself sends to "a later amendment of the
  freshness contract" (the same line). It belongs to that contract: a refresh changes what a
  row is joined against, not how old a served row may be.
* **Multiworker operation.** The 2026-10-12 report says "Keep one worker until ingestion
  leadership, shared snapshots and credential coordination are implemented." (ledger:332), and
  the 2026-09-05 report heads the same point "Treat multiworker operation as a separate design
  change" (audit-2026-09-05.md:334), and the README requires a single uvicorn worker (`README.md:724`). This design is for one process with one worker, as today.
* **A09's ceilings, beyond what a refresh needs.** A09's arms 2 and 3, "no byte, member or
  expanded-size ceiling" (ledger:595), ride item 6 by the ledger's own note (ledger:931-935).
  This design takes up only what a refresh needs: the gates a cold start runs, so that a bad publication cannot replace a good one (3.3), one refresh at a time (3.10) and no memory ceiling (Amended 2026-11-28, Q6): in its place each check that builds records the process's resident memory before and after the build and its high-water mark, read on Linux and published on `/api/status` (3.5, 3.10), so the first production refreshes measure what 2.1 could not. The rest stays on A09's row.

---

## 1. The problem, with the numbers

A running process never fetches a static archive again. The five static warmups and the bus
route index are started once, as tasks, at startup (`backend/main.py:343-357`), and each warmup
returns once its group is ready: NJ Transit's at `backend/warmups.py:474-475`, after the parse
has filled `app.state.njt_static`, the routes per station, the stations, the route lines, the
trip index, the line names and the stop schedule (`:442-473`). So a process serves the publication it promoted at
its cold start until the next cold start. NJ Transit replaced its publication under a running
process three times in four weeks, and each time the process kept joining the trains of the new
publication against the tables of the old one.

### 1.1 The three incidents

#### 1.1.1 2026-11-03 to 2026-11-07: stop ids

**What riders read.** Production placed NJ Transit trains and built boards against stop ids NJ
Transit had reassigned: Penn Station New York became 105 and Newark Penn Station 107, while 109
became North Elizabeth and 112 Orange (ledger:653). At 2026-11-07 00:18:55 UTC (2026-11-06
19:18:55 Eastern) production's board for stop 112, titled "Newark Penn Station", listed six
trains, all "Morris & Essex Line", which never serves Newark Penn, and its board for 109, "Penn
Station New York", listed Northeast Corridor and North Jersey Coast trains (ledger:653). All 56
trains production served at 00:19 UTC matched the new `trips.txt` on trip_id, route_id and
train number, and its boards showed synthesized headsigns ("7 6359"), "because the new trip ids
are absent from its archive" (ledger:653): the trip ids had moved too, from seven digits to one
to four, with no overlap (ledger:611). None of the 56 was an ADDED trip, since the code of that
day served an ADDED train under the key `njt:<entity.id>` (`ef98328:backend/feeds/njt.py:595-600`,
`:624`), which no `trips.txt` row carries, so every one was a trip the held schedule lacked.

**The window.** The process held the archive it promoted at 2026-11-01 15:14:21 UTC
(10:14:21 Eastern), "before the change" (ledger:653), and no deploy replaced it until
2026-11-07: the three production deployment records between, 7526192539, 7536271414 and
7613800372, each went `in_progress` and then `inactive` 14 s later with no `success`, the shape
of a skipped deploy (their statuses). The publication changed between run 425 (41531218367,
created 2026-11-02 21:45:18 UTC), whose line was
`PASS  njt-static: 12 routes, 172 stops, 109/112, service through 20270501`,
and run 426 (41592974665, created 2026-11-03 06:55:47 UTC).
The realtime feed's move "is dated only by the read at 2026-11-07 00:18:55 UTC, most likely with
the static" (ledger:653). So riders were served wrongly for at least the 3 h 22 min 23 s from
that read to the repair's promotion, and for up to 4 d 5 h 56 min 0 s if the realtime feed
moved after run 425 was created; no record bounds the start earlier.

**What said so.** The monitor's `njt-static` identity check, in every scheduled run from 426
to 433 (8 runs, the last 42279999223, created 2026-11-06 19:29:00 UTC), on one line, first
stamped 2026-11-03 06:56:26 UTC (01:56:26 Eastern) in run 426's log:

```
FAIL  njt-static: stop 109 name is 'NORTH ELIZABETH', expected New York; stop 112 name is 'ORANGE', expected Newark
```

That line reads the upstream publication, not production. Production said nothing about itself:
`ef98328`'s `/api/status` served no NJ Transit count at all
(`git show ef98328:backend/routes/status.py | grep -c njt_feeds` prints 0), it had no
`njt-schedule-behind` code (the same count in `ef98328:backend/models.py`: 0), and its monitor
had no check of production's schedule (runs 425 to 435 print `22 checks total`).

**What ended it.** PR #137's merge (`b27dc6d`, merged 2026-11-07 03:39:32 UTC, 2026-11-06
22:39:32 Eastern), which keyed the identity check on `stop_code` and place and carried
application code, "so its merge deploys and that deploy's cold start is the repair"
(ledger:653). The cold start promoted NJ Transit's archive at 03:41:18 UTC (22:41:18 Eastern)
(ledger:653), 3 d 20 h 44 min 52 s after run 426's red line, through 8 red runs.

#### 1.1.2 2026-11-12 to 2026-11-22: trip ids

**What riders read.** "NJ Transit riders were served other trains' destinations and train
numbers" (ledger:589). The decoder joined a trip update to the schedule by `trip_id` and took
the destination and the number from the join, and NJ Transit numbers its trips 1..N afresh in
each publication (ledger:589). In read-only GETs of production on 2026-11-22 from 23:12 to
23:26 UTC (18:12 to 18:26 Eastern), of 50 distinct trips, 42 joined the held schedule and not
one carried its own number, two carried their own destination, each under a wrong number, and
the other eight missed the schedule and read `5 1724`, the route id and the number. All six
rows on New York Penn's board were trains ending there, served as Port Jervis, Hoboken, Dover
and Hackettstown, and all six on Newark Penn's were wrong (ledger:589). The line, every
station's id, name and place, and the times stayed right (ledger:589).

**The window.** Production promoted its NJ Transit archive at 2026-11-12 06:36:34 UTC (01:36:34
Eastern), the cold start of PR #143's deploy, and held it until 2026-11-22 23:48:52 UTC
(18:48:52 Eastern) (ledger:589). The API's service end moved at least three times after the
promotion, to 20270509 from run 449, 20270515 from run 462 and 20270516 from run 465, and
"Which of them moved the trip ids is not known": after run 448 (43174588356, created
2026-11-12 07:20:56 UTC), and very probably before run 466 (44811710331, created 2026-11-20
20:28:43 UTC), "the first in-service decode clean on the publication of the 22nd, which
production did not hold" (ledger:589). So riders were served wrongly for at most
10 d 17 h 12 min 18 s, from the promotion at 06:36:34, since the ledger's "after run 448"
rests on the API's download and the realtime feed can lead the API (2.3); or for at most
10 d 16 h 27 min 56 s if run 448 counts as a witness, whose decode passed on 8 trip updates
with the feed closed and did not print how many it checked, as run 444's did (their logs;
2.3). They were served wrongly very probably for more than two days, and certainly from the first
reading on record (23:04 UTC, its seconds not recorded) to the Redeploy's promotion, 43 min
53 s to 44 min 52 s.

**What said so.** "**What said so: nothing.**" (ledger:589). `/healthz` read
`{"status":"pass","degraded":[]}`; `/api/status` carried `cross_check_failures`, 41 at 23:04
UTC (18:04 Eastern), "read by Claude, whose status check this came from", and 37 to 40 over 30
polls, and nothing reads it; and all 23 scheduled monitor runs between, 448 to 470, ended with 0
`FAIL`, "their `njt-static` and `njt-realtime` reading the schedule each run downloads, which is
always new" (ledger:589). "Nobody read production's count between 2026-11-09 and 2026-11-22"
(ledger:589).

**What ended it.** "The repair of the day was a redeploy by Ben's hand" (ledger:589):
deployment record 7730268879, PR #143's, "which a redeploy of the same commit reuses", went
`in_progress` at 2026-11-22 23:47:21 UTC (18:47:21 Eastern) and `success` at 23:48:45, and
NJ Transit's archive was promoted at 23:48:52 (ledger:589); the record's statuses carry a second
`success` at 23:48:49, which the ledger does not quote. PR #145 followed (`758c0f6`, merged
2026-11-23 02:28:38 UTC, 2026-11-22 21:28:38 Eastern; NJ Transit promoted 02:29:20 UTC,
ledger:589), which "stops a train being called by another's words and makes the state visible;
it refreshes nothing" (ledger:592).

#### 1.1.3 2026-11-27 to 2026-11-28: trip ids again

**What riders read.** The first time under PR #145's rule: "a refuted train was shown its own
number, and the name the held stop table gives its own last stop, rather than another train's
words" (record:589). At Claude's read at 2026-11-27 20:24:02 UTC (15:24:02 Eastern)
`/api/njt-trains` served 34 trains, 25 with `identity` refuted, 3 unjoined and 6 with no
`identity` key; New York Penn's board (105) carried 6 rows, 5 refuted and 1 with no key, and
Newark Penn's (107) 6 rows, all refuted; and each of nine served numbers looked up was that
trip's `block_id` in the new file's `trips.txt` (record:589, :649).

**The window.** Riders' rows were carried by PR #145's rule for "at least 11 h 47 min 50 s and
at most 34 h 19 min 41 s", from some moment
after run 478's check, whose printed line is stamped 2026-11-26 21:41:09 UTC (16:41:09
Eastern), and no later than
2026-11-27 20:13:00 UTC (15:13:00 Eastern), to the Redeploy's NJ Transit promotion at
2026-11-28 08:00:50 UTC (03:00:50 Eastern) (record:666). The record counts from that printed
line, which follows the read. **Amended 2026-11-29 (merged record):** the merged record places run 478's read "between its monitor step's start at 2026-11-26 21:40:50 UTC (16:40:50 Eastern) and its lines' stamp at 21:41:09 UTC (16:41:09 Eastern)" and reads "at most about 34 h 20 min (34 h 19 min 41 s counted from the lines' stamp)" (merged:668, `a0dd642`), a bound counted, in that commit's message, "from the step's start", as below. Counted as 2.3 counts the realtime window, from run 478's step
opening at 2026-11-26 21:40:50.30 UTC (its log), the safe side of its read, to the
promotion's `last_promoted_at` of 08:00:50.670 UTC (`/api/status`, read for this design), the
upper bound is 34 h 20 min 0.37 s. One run narrows it, if it counts as a
witness: run 479 (45967989070, created 2026-11-27 08:44:18 UTC) read production at 0 of 2
checked, and its own decode passed on 6 trip updates with the feed closed (its log). Counted,
the move came after run 479's step opening at 08:44:33.63 UTC, and the upper bound falls to
23 h 16 min 17.04 s, to the promotion's `last_promoted_at` of 08:00:50.670 UTC (`/api/status`,
read for this design). Whether it counts is not measured: the log does not say how many of the
six joined or were checked. The API's archive moved between run 479 and run 480 (46070185338,
created 21:25:13 UTC) (record:589). The public `rail_data.zip` read Last-Modified 2026-11-27
20:33:53 UTC when fetched at 2026-11-28 08:35:10 UTC (record:651); a Last-Modified is the latest
change before the fetch, so whether the public file first changed before or after the realtime
feed moved is not measured.

**What said so.** First `/healthz`, its `njt-schedule-behind` "raised only once the rule has
held for `SCHEDULE_BEHIND_HOLD_S` (600 s, `backend/feeds/njt.py`)", seen at Claude's read at
20:23:00 UTC (15:23:00 Eastern) with `njt_feeds` at joined 59, checked 59 and
`number_mismatches` 45 (record:589, :648); the code is degraded and never gating
(`backend/models.py:1404-1408` lists the three gating codes, and it is not one). Then the
monitor: run 480's `FAIL  production:njt-schedule` at 21:25:44 UTC (16:25:44 Eastern), "at
least 1 h 12 min 44 s after the mismatches began (from 20:13:00 UTC) and 23 h 44 min 35 s after
the last check that saw production in step" (record:666), and run 481's at 2026-11-28 07:58:50
UTC (02:58:50 Eastern). "**What told Ben: nothing automatic.**" (record:589); 1.3 is that step.

**What ended it.** "The repair was a redeploy by Ben's hand again, Railway's Redeploy, not
Restart" (record:589): deployment record 7988955096, `758c0f6`'s, went `in_progress` at
2026-11-28 08:00:16 UTC (03:00:16 Eastern) and `success` at 08:00:51 and again at 08:00:54, and
all six archives were promoted from 08:00:44 to 08:00:57 UTC, NJ Transit's at 08:00:50
(record:589, :657, :658), 10 h 35 min 6 s after run 480's red line. Day one at 20 checked
trips, read at 10:34:26 UTC (05:34:26 Eastern): joined 20, checked 20, and
`number_mismatches`, `no_identity` and `repeated_identity` 0; no body carrying an `identity`
key; 8 trains and 12 board rows right against the new file; and between 08:40:08 and 10:34:25
UTC (03:40:08 to 05:34:25 Eastern) 114 reads 60 to 62 s apart, each with `/healthz` passing,
nothing degraded and 0 mismatches (record:589, :663, :664). **Amended 2026-11-29 (merged record):** the watch closed green. Its two ticks, run 482 (46185375766, created 2026-11-28 20:14:52 UTC, 15:14:52 Eastern) and run 483 (46238932979, created 2026-11-29 07:38:36 UTC, 02:38:36 Eastern), scheduled first attempts on `16d1c19`, each ended `0 FAIL, 2 WARN, 23 checks total` with `production:njt-schedule` passing, at 0 of 52 and 0 of 8 checked trips: "So the watch closed green on both ticks, scheduled first attempts, with no dispatch and no re-run" (merged:589, :665, :666; `e2bab09`, `e1a43d7`).

#### 1.1.4 A possible fourth window, 2026-11-10 to 2026-11-12

The same cause may have run a fourth time, between the first two the ledger counts, and nothing
measured it. Production ran `590054a` from that deploy's cold start (record 7639505039,
`success` 2026-11-08 17:48:48 UTC, 12:48:48 Eastern; NJ Transit's archive promoted by 17:48:54,
ledger:655) until `55065d0`'s process took over (7639505039 `inactive` at 2026-11-12 06:36:34
UTC, the instant of `55065d0`'s NJ Transit promotion, ledger:589). `4489202` merged between
them "with no deploy" (ledger:655): its record 7674420159 went `in_progress` at 2026-11-10
05:29:20 UTC and `inactive` at 05:29:27, with no `success`, and no production deployment record
was created after it until `55065d0`'s (the production environment's deployments, `gh api`).
Production's archives still read promoted 2026-11-08 17:48:40 to 17:48:54 UTC at 05:30:40 and at
07:29 UTC on 2026-11-10 (ledger:655). After that read, a restart that writes no deployment
record and reloads the publication production held is excluded by no source. One that loaded
the publication runs 446 to 448 downloaded is very probably excluded through run 447's read,
which lies between its step opening (2026-11-11 19:41:03.1060423 UTC) and its first printed
line (19:41:20.7611465): `production:njt-routes` read 13 routes and 1595 points on runs 445 to
447, and 14 and 1623 on runs 448 to 470, once `55065d0`'s cold start had loaded that publication
or one their `njt-static` line cannot tell from it (2.2; the runs' logs). The backend code
is the same at both (a `git diff` of `590054a` against `55065d0` over `backend/` lists only
`backend/scripts/contract_monitor.py` and two tests), and so is the check (a `git diff` of
`4489202` against `55065d0` over `backend/scripts/contract_monitor.py` is empty; runs 445 to 447 ran
`4489202`, run 448 `55065d0`). Between run 447's read and 2026-11-12 06:36:34 UTC, a restart
that writes no deployment record is excluded by no source.

Run 445 (42889072568, created 2026-11-10 19:49:15 UTC, 14:49:15 Eastern, on `4489202`) printed,
against the schedule it had downloaded in the same 19.1131031 s (2.3; its step opened at 19:49:29.134 and
its first line is stamped 19:49:48.247; the download runs before the realtime read,
`4489202:backend/scripts/contract_monitor.py:4006`, `:4032`):

```
WARN  njt-realtime: 41 entity.id/trip_short_name mismatches (probe: 0 of 745): 0421/6431 on trip 2152, 0423/6437 on trip 2153, 0426/0400 on trip 2069, 0428/0430 on trip 2070, 0877/6621 on trip 1974, 36 more not named
```

Its download printed 16 routes, 229 stops, service through 20270503, as runs 440, 441, 442 and 444 had (run 443's two attempts skipped
NJ Transit, 2.2),
and run 446 (42973821279, created 2026-11-11 06:38:14 UTC) downloaded 17 routes, 228 stops,
service through 20270507, and its realtime passed (the runs' logs). At `4489202` the 41 counts
every identity warning the decoder raised, of its three kinds
(`4489202:backend/scripts/contract_monitor.py:1481`; the kinds at
`4489202:backend/feeds/njt.py:582`, `:588`, `:611`), so the run shows at least 5 number
mismatches and at most 41.

If production's archive and run 445's download were one publication, which their printed fields
allow and do not show (the `njt-static` line prints no trip count and no hash,
`backend/scripts/contract_monitor.py:2484-2493`), production's own decodes met the same
contradiction from the realtime feed's move until 2026-11-12 06:36:34 UTC, or until a restart after
run 447's read, which no source excludes (above), under a decoder that
still took a train's destination and number from the join. The realtime feed moved after run
442's step opening (42712092087, created 2026-11-09 22:27:48 UTC; step opened 22:28:02.835),
whose in-service decode of 108 trip updates raised no identity warning, and before run 445's
first line; the API moved after run 445's step opening and before run 446's first line
(2026-11-11 06:38:51.309 UTC) (the runs' logs). Over those literals:

| Counted from | To 2026-11-12 06:36:34 UTC |
| --- | --- |
| The realtime feed's move, at its latest (run 445's first line, 2026-11-10 19:49:48.247) | at least 34 h 46 min 45.75 s |
| The realtime feed's move, at its earliest (run 442's step opening) | at most 56 h 8 min 31.17 s |
| The same, if run 444 (42775373334, created 2026-11-10 07:27:05 UTC; 7 trip updates, the feed closed, no warning) counts as a witness, from its step opening at 07:27:18.569 | at most 47 h 9 min 15.44 s |
| The API's move (run 445's step opening to run 446's first line) | at least 23 h 57 min 42.69 s, at most 34 h 47 min 4.87 s |

The first three rows start at the realtime feed's move and the last at the API's, and none is a
measured window of harm: what riders read on 2026-11-10 and 2026-11-11 is not measured. What
said so: run 445's `WARN`, and no `FAIL`, since `production:njt-schedule` did not exist (runs
445 to 447 print `22 checks total`); production's one NJ Transit count,
`njt_feeds.cross_check_failures` (`590054a:backend/models.py:863`), served and read by nothing
("Nobody read production's count between 2026-11-09 and 2026-11-22", ledger:589); and neither
run 445's production lines nor run 446's carry an NJ Transit count (their logs). What ended it
was no repair aimed at it: PR #143's merge (`55065d0`, merged 2026-11-12 06:35:01 UTC, 01:35:01
Eastern) deployed, and its cold start loaded the publication that 1.1.2 then held. The republication
record counts three (record:592), where the ledger at `16d1c19` still counts two (ledger:592). **This design poses the fourth for the ledger (Q15) and does not count it.** **Amended 2026-11-28 (Q15):** answered yes, so it goes on the ledger's live list as a possible window, with the bounds of the table above and the word "unmeasured", for the ledger to rule on; this document does not write the ledger's row.

### 1.2 The detection chain

Times in the table are UTC; each cell's source is beside it or in 1.1.

| | 2026-11-03: stop ids | 2026-11-12: trip ids | 2026-11-27: trip ids again | 2026-11-10: the possible fourth (1.1.4) |
| --- | --- | --- | --- | --- |
| **Process holding the replaced schedule** | `ef98328`, NJ Transit promoted 2026-11-01 15:14:21 (ledger:653) | `55065d0`, promoted 2026-11-12 06:36:34 (ledger:589) | `758c0f6`, promoted 2026-11-23 02:29:20 (ledger:589) | `590054a`, promoted by 2026-11-08 17:48:54 (ledger:655) |
| **Publisher moved** | Static between run 425 (created 2026-11-02 21:45:18) and run 426 (2026-11-03 06:55:47); realtime dated only by a read at 2026-11-07 00:18:55, "most likely with the static" (ledger:653) | Trip ids after run 448 (created 2026-11-12 07:20:56), very probably before run 466 (2026-11-20 20:28:43); which republication moved them is not known (ledger:589). That dates the API's download: the realtime feed's move is dated after run 448 only if its closed decode of 8 trip updates counts as a witness, so riders' wrong rows began no earlier than the promotion at 06:36:34 (1.1.2) | API between run 479 (created 2026-11-27 08:44:18) and run 480 (21:25:13); trains contradicting the held schedule from 20:13:00 at the latest (record:589, :647) | Realtime between run 442's step opening (2026-11-09 22:28:02.835) and run 445's first line (2026-11-10 19:49:48.247); API between run 445's step opening (19:49:29.134) and run 446's first line (2026-11-11 06:38:51.309) |
| **First signal, and what it read** | Run 426's `njt-static` identity `FAIL`, 2026-11-03 06:56:26 (01:56:26 Eastern): the upstream publication, not production; production served no NJ Transit count | A count that nothing read, `cross_check_failures` on `/api/status`; first reading on record 41 at 2026-11-22 23:04 (18:04 Eastern); `/healthz` pass (ledger:589) | `/healthz` `njt-schedule-behind` after its 600 s hold, seen at Claude's read at 20:23:00 (15:23:00 Eastern): joined 59, checked 59, mismatches 45 (record:589, :648) | Run 445's `njt-realtime` `WARN`, 41, against the run's own download; production's `cross_check_failures`, read by nothing (ledger:589) |
| **First red run** | Run 426 (41592974665), `1 FAIL, 2 WARN, 22 checks total`; runs 426 to 433 all red on that line (433: 42279999223, created 2026-11-06 19:29:00) | None: runs 448 to 470, 23 runs, all 0 `FAIL` (ledger:589) | Run 480 (46070185338, created 2026-11-27 21:25:13), its `FAIL` at 21:25:44 (16:25:44 Eastern), 44 of 58; run 481 (46123612408, created 2026-11-28 07:58:21), 7 of 8 (record:680, :691) | None: runs 445 to 447 end 0 `FAIL` on 22 checks |
| **When Ben knew, and from what** | Not on the record. The first repository record of the event is commit `e053bd9`, 2026-11-04 02:31:56 (2026-11-03 21:31:56 Eastern), 19 h 35 min 30 s after run 426's line; whether GitHub's email for run 426 reached Ben is not recorded | Not on the record: the count of 23:04 was "read by Claude, whose status check this came from" (ledger:589), and the minute Ben learned is not given | From Claude's messages, then the failing lines in the Actions tab, which he read himself; no GitHub email by about 08:30 (03:30 Eastern) on 2026-11-28 (record:589, :619), nor by 12:43:47 (07:43:47 Eastern) (1.3) | Not on the record: nobody read production's count from 2026-11-09 to 2026-11-22 (ledger:589) |
| **Repaired by** | PR #137's merge deploy (`b27dc6d`, merged 2026-11-07 03:39:32, 2026-11-06 22:39:32 Eastern), NJ Transit promoted 03:41:18 (ledger:653): 3 d 20 h 44 min 52 s and 8 red runs after the first red line | Ben's hand Redeploy, record 7730268879 `in_progress` 2026-11-22 23:47:21 (18:47:21 Eastern), NJ Transit promoted 23:48:52 (ledger:589) | Ben's hand Railway Redeploy, record 7988955096 `in_progress` 2026-11-28 08:00:16 (03:00:16 Eastern), NJ Transit promoted 08:00:50 (record:589, :657, :658): 10 h 35 min 6 s after run 480's line | Nothing aimed at it: PR #143's merge deploy (`55065d0`), NJ Transit promoted 2026-11-12 06:36:34 (ledger:589) |

**What could see production, at each.** At `ef98328` nothing could: the NJ Transit count was
written to `app.state.njt_feed_health` (`ef98328:backend/pollers.py:986-994`) and not served,
and there was no `njt-schedule-behind` and no `production:njt-schedule` (`grep -c` for
`njt_feeds`, `njt-schedule-behind` and `production:njt-schedule` over that commit's
`backend/routes/status.py`, `backend/models.py` and `backend/scripts/contract_monitor.py`
prints 0 each). From `590054a` to
`55065d0`, `/api/status` served one count, `njt_feeds.cross_check_failures`
(`590054a:backend/models.py:863`), all three warning kinds together, and nothing read it on a
schedule; `njt-schedule-behind` and `production:njt-schedule` still counted 0 at `55065d0`.
From `758c0f6` (and at `16d1c19`), `njt_feeds` serves five counts (`backend/models.py:884-902`),
a row that disagrees or does not join is marked `identity: refuted` or `unjoined`
(`backend/models.py:650-658`), `/healthz` raises `njt-schedule-behind`
(`backend/routes/status.py:826`, `:440-441`; the code at `backend/models.py:1356`), and the monitor's 23rd check, `production:njt-schedule`, sets
production's counts beside its own decode (runs 471 onward print `23 checks total`). **What
none of them sees is the MISS**, 2026-11-03's shape, in the code's own words
(`backend/models.py:1348-1351`):

```python
# WHAT IT CANNOT SEE is a schedule behind by misses alone. A trip id the schedule does
# not have is no mismatch, so a publication whose ids overlap the held one nowhere
# (2026-11-03's: seven digits before, one to four after) joins nothing and raises
# nothing here. The 2026-10-12 record's live list carries that as its own row.
```

**When a monitor run can FAIL.** `_check_production_njt_schedule`
(`backend/scripts/contract_monitor.py:3520-3652`) FAILs only when all six of these hold, tested
in this order; each that does not hold ends the check at the PASS or WARN named beside it:

1. Production serves NJ Transit, with two readable verdict counts: `njt_static` is not
   `not-configured` (else PASS, `:3570-3571`), and `njt_feeds` is served with `checked` and
   `number_mismatches`, not both null, both counts, and the mismatches no more than the checked
   (else WARN, `:3572-3585`).
2. Production's decode did not join 20 or more trips (`NJT_MIN_TRIPS_FOR_RATIO`, `:653`) while
   able to check fewer than half of them (else WARN, `:3595-3600`).
3. Production's counts pass the app's own rule, `schedule_behind`: at least 5 mismatches
   (`SCHEDULE_BEHIND_MIN_MISMATCHES`, `backend/feeds/njt.py:599`) and at least one in four of the
   checked (`SCHEDULE_BEHIND_ONE_IN`, `:600`; the rule at `:628-636`, tested at
   `contract_monitor.py:3601`). Since the mismatches cannot exceed the checked (`:3584`), this
   needs production's last decode to have checked at least five trips. Else PASS, in step or
   "too few to judge", or WARN (`:3601-3613`, below).
4. The run made its own decode against the schedule it downloaded, and that decode checked at
   least 5 trips and at least half of what it joined (`can_judge_schedule` and
   `mostly_checked`, `backend/feeds/njt.py:609-620`); else WARN, "this run has nothing to set
   beside it" (`contract_monitor.py:3614-3628`).
5. The run's own decode agrees with its own schedule, fewer than one in four of its checked
   trips contradicting it; else WARN, run 445's shape, because "a redeploy would load one that
   disagrees too" (`:3633-3639`).
6. The app's gate did not refuse the publication the run downloaded; else WARN, "wait for one
   it accepts" (`:3640-3647`).

The check has "NO HOLD OF ITS OWN" (`:3559-3561`): one reading decides, and what it reads is
production's last decode at the run's minute, from the `/api/status` the run fetched. Runs 480
and 481 met all six, and printed, verbatim (record:680, :691):

```
FAIL  production:njt-schedule: production's schedule is behind NJ Transit's publication: redeploy (44 of 58 checked trips contradict the schedule's train number (58 joined, 0 with no identity, 0 repeated); 0 of 61 against the schedule this run downloaded)
FAIL  production:njt-schedule: production's schedule is behind NJ Transit's publication: redeploy (7 of 8 checked trips contradict the schedule's train number (8 joined, 0 with no identity, 0 repeated); 0 of 8 against the schedule this run downloaded)
```

**`can_judge_schedule`, and the overnight run.** The floor in condition 3 is one function
(`backend/feeds/njt.py:609-613`):

```python
def can_judge_schedule(checked: int) -> bool:
    """Whether a decode checked enough trips to say anything about the schedule, for or
    against. Fewer than the mismatch floor could never reach it, so a feed of four is not
    in step: it is four trains, whatever they say."""
    return checked >= SCHEDULE_BEHIND_MIN_MISMATCHES
```

Under it, production's counts PASS "too few to judge" (`contract_monitor.py:3613`), or WARN when
the run's own decode checked 20 or more in the same minutes (`:3606-3612`), the arm whose
docstring names "a schedule without the trips, the 2026-11-03 shape" (`:3554-3555`); that WARN
has not been printed by any of runs 471 to 481 (their logs). Run 479, the overnight run before
the alarm, is the case, with its own download still the publication production held
(record:646; Amended 2026-11-29, merged record: the download "had the counts and service end of the publication production held (17 routes, 228 stops, service through 20270516), though nothing hashed either", merged:646, `a0dd642`), verbatim (record:672):

```
PASS  production:njt-schedule: 0 of 2 checked trips contradict the schedule's train number (2 joined, 0 with no identity, 0 repeated): too few to judge
```

The schedule is `cron: "17 */6 * * *"` (`.github/workflows/contract-monitor.yml:22`), but GitHub
created 58 scheduled runs from run 422 (41334042000, created 2026-11-01 17:56:53 UTC) to run 481
(2026-11-28 07:58:21 UTC): 2.182 a day counted by runs over that span, or 2.144 counted by its
57 gaps, which ran from 4 h 11 min 1 s to 16 h 9 min 49 s, median 11 h 5 min 56 s; 27 of the 58
were created between 06:00 and 10:59 UTC (01:00 to 05:59 Eastern), 29 between 17:00 and 23:59
UTC and 2 at 13 UTC (`gh run list`). In effect there is one overnight run and one evening run a
day, and the overnight one is often too thin: production's checked trips were 2, 40, 6, 0, 2 and
8 on the overnight runs 471, 473, 475, 477, 479 and 481, and 100, 103, 95, 43 and 58 on the
evening runs 472, 474, 476, 478 and 480 (their logs; record:671, :672, :680, :691). Run 481
judged on 8, three above the floor, and its own decode checked 8 too. The `/healthz` code has
no such limit through the night: a decode that cannot judge "returns the run as it found it, so
neither ends one nor lengthens one" (`backend/feeds/njt.py:651-658`), and run 481's
`production:healthz` still carried `njt-schedule-behind` (record:692). But "nothing reads
`/healthz` on a schedule except the monitor" (record:666).

### 1.3 The alarm's last step

"A scheduled monitor run that goes red reaches Ben only by GitHub's notification email, and its
delay has been hours" (record:619). **Amended 2026-11-29 (merged record):** the merged record reads "The only channels that could carry a red scheduled monitor run to a person are GitHub's own notifications, by email or on the web", says "Whether GitHub raised a web notification for either run, in Ben's inbox there or another account's, is not recorded", and gives run 481 as ended "about half an hour before" the check of about 08:30 UTC (merged:619; `fe168e2` reworded the clause, `a9eb16e` gave it these words). So email is not the only channel: GitHub also notifies on the web, and whether it did for run 480 or 481 is not recorded. And a delay of hours was, at that check, run 480's alone; the emails' lags below, as of Ben's answer, are this design's own and stand. Run 480 ended at 2026-11-27 21:25:47 UTC (16:25:47 Eastern)
and run 481 at 2026-11-28 07:58:53 UTC (02:58:53 Eastern) (record:619). As of about 08:30 UTC on
2026-11-28 (03:30 Eastern) no email had arrived for either, and Ben learned of both from
Claude's messages (record:589, :619, :661). The session writing this design asked him again at
2026-11-28 09:38:20 UTC (04:38:20 Eastern). His answer, recorded at 12:43:47 UTC (07:43:47
Eastern): **neither email has arrived.** So as of that answer the lag is at least 15 h 18 min
0 s for run 480 and at least 4 h 44 min 54 s for run 481. It is unknown and unbounded above. If
an email arrives before this design's pull request merges, its lag goes in this paragraph.

**What is on record about where the notice goes.** The runs API names `rosenfieldben` as actor
and triggering actor of runs 479, 480 and 481 (record:589, :619; run 481's read again for this
design on 2026-11-28, `gh api .../actions/runs/46123612408`). GitHub's documentation, read for
this design the same day, says: "Notifications for scheduled workflows are sent to the user who
last modified the cron syntax in the workflow file." The cron line
(`.github/workflows/contract-monitor.yml:22`) was last changed by `ea24561`
(`git blame -L 22,22 16d1c19 .github/workflows/contract-monitor.yml`), authored and committed as
`Claude <noreply@anthropic.com>` at 2026-07-10 18:23:30 UTC (14:23:30 Eastern), which GitHub's
commit API attributes to the login `claude` as author and committer (read for this design); it
reached `main` through PR #56, opened by `rosenfieldben` and merged 2026-07-10 20:36:41 UTC
(16:36:41 Eastern). The record paraphrases the documentation as "the user who created the
workflow or last changed its cron line" and concludes "the notice is addressed to Ben"
(record:589). **Amended 2026-11-29 (merged record):** corrected in `c92c6ac`: the merged record says Claude's first check "ran on a shallow copy of the repository, missed that commit, and concluded the notice was addressed to Ben", and that "Which account GitHub notifies is not measured, and neither is the lag" (merged:589), which is what this section concludes. **Which account GitHub treats as the user who last modified the cron syntax is not
measured**, and Ben adds that GitHub's failure emails sometimes reach his inbox long after the
run (record:589, :619). What would measure the lag needs no mint and no dispatch: each email's
arrival, with its Date and Received headers, if one comes, and the Actions entry of Ben's
GitHub notification settings. **Amended 2026-11-29 (merged record):** and, since GitHub also notifies on the web and whether it did for either run is not recorded (merged:619, `a9eb16e`), any web notification for runs 480 and 481 in Ben's GitHub inbox, with its time.

So on 2026-11-27 the alarm worked up to its last step and no further: production's own code was
up by 20:23:00 UTC at the latest, the monitor was red at 21:25:44, and what told Ben was Claude.
The 2026-10-12 report had said as much of the monitor's cadence: "The six-hour upstream contract
monitor is valuable for drift detection but is too coarse to be the only availability signal."
(ledger:328). How Ben is told was Q5. **Amended 2026-11-28 (Q5):** by two channels. (b) An outside poller of `/healthz`, set up by Ben outside the repository, alerts on named codes, not on any nonempty `degraded`: `njt-schedule-behind` now and `static-refresh-failing` once it exists, because `observations-qualified`'s known false positive on a sparsely served LIRR night (2.8.8) would teach its reader to ignore it. (a) A push from the monitor on FAIL through ntfy, Ben's choice, lands on its own small branch before Step 1 and is not one of section 6's steps; its topic is a repository secret, never written in the repository, a log, a pull request or a commit message, because on ntfy's public server a topic's name is its only protection (docs.ntfy.sh, read by Claude on 2026-11-28). **Amended 2026-12-06 (Q5):** (a) is built, on that branch, `claude/monitor-ntfy-push`, before Step 1: when the monitor's job fails, its last step pushes the run's FAIL lines to Ben's phone through ntfy (3.6). (a) alerts at the monitor's cadence, the median 11 h 5 min 56 s of 1.2, so (b) is what shortens the alarm and (a) is what makes its last step certain. (c) and (d) are not taken, for 3.6's reasons, and 3.6 records the poller's service, interval and codes once it exists.

### 1.4 Why a timer alone is not the fix

The ledger's amendment says "**The fix is not a timer alone.**" (ledger:687), and the runs say
why. Over runs 400 (40189913375, created 2026-10-25 11:41:24 UTC) to 481, 33 d 20 h 16 min 57 s,
NJ Transit's API archive, as `njt-static` prints it, changed visibly six times on dates a pair of runs brackets, with a seventh difference dated only to runs 425 to 434, and no two visible changes from 2026-11-10 on came less than 24.09 h apart (24 h 5 min 29.17 s from run 462's first printed line, 2026-11-18 20:39:23.01 UTC, to run 464's step opening, 2026-11-19 20:44:52.18 UTC; 24 h 5 min 55 s from creation to creation; the runs' logs, 2.2). Those are changes the line can see, not publications: the line prints routes, stops, the NY and NP rows and the last service day
(`backend/scripts/contract_monitor.py:2484-2493`) and never a trip id, and the trip ids are what
moved in the second and third incidents. And the instant a timer would be chasing is not the
publication's. Run 445's realtime feed contradicted a schedule the same run had downloaded
seconds before, at least 5 and at most 41 mismatches, and run 446's download agreed with the trains: the longest lead of the realtime feed over the API that the logs allow is under 32 h 10 min 48.48 s, and a lead of zero is not excluded (2.3). On 2026-11-27 no run landed between the two moves, and the bounds allow either to have gone first (2.3). So a refresh that runs because
the trains contradict the schedule can find the publication unchanged, and has to try again
soon; a timer alone does not know that it should, and a timer slow enough to be cheap leaves
the incident running until it fires. 2.2 gives each publisher's cadence and the cost of a check
that finds nothing, and 2.3 gives run 445's shape in full.

---

## 2. What the publishers and the process give us, measured

This section is the ground the design stands on, as section 2 of the freshness contract was
for that one: what a refresh costs the process, how often each publisher changes what it
serves and what we can see of it, and what run 445's shape looks like in the logs, the shape
the ledger cites when it says a refresh that finds the schedule unchanged must try again soon
(ledger:688-691). Section 3 builds on it, and section 5's
questions cite it.

**Where the numbers come from.** Three kinds of source, and each figure says which. *This
machine:* an Apple M2 with 8 CPUs and 8,589,934,592 bytes of memory (`sysctl hw.memsize`),
macOS 27.2.1, CPython 3.12.13, measured for this design on 2026-11-28 (each reading's UTC
time is given with it) by harnesses that import the application's own loaders, gates and
warmups at `16d1c19`, a fresh process per reading, with the NJ Transit and bus credentials
empty and every URL seam pointed at a local port (closed, or a fake server where a
measurement needed one), so that no measured process reached an upstream or minted; a second
harness, written independently, re-derived the load-bearing figures, and where the two differ
both are given. The machine is shared with other sessions (one-minute load average 1.88 to
4.59 at the start of the timing runs, `sysctl vm.loadavg`), and production runs Python 3.12
under Nixpacks
(`nixpacks.toml:6`) on Linux and on Railway's network, so no time or memory figure from this
machine is production's. *Records:* the contract monitor's run logs (`gh run view
<databaseId> --log`), GitHub's deployment statuses for the production environment (`gh api
repos/rosenfieldben/nyc-transit-live/deployments/<id>/statuses`), the ledger
(`docs/reviews/audit-2026-10-12.md` at `16d1c19`) and the republication record at
`a0ed9f4` (**Amended 2026-11-29:** and, in 2.3's clauses so marked, the merged record at `5d55776`, `merged:line`). *The wire:* read-only HEAD, GET and conditional GET requests to the public static
URLs, and read-only GETs of production, each stamped in UTC. No NJ Transit token was minted
or used, no monitor run was dispatched or re-run, and nothing was deployed. **The harnesses
are not committed**, as Amendment 1's drivers were not: each table states its method closely
enough to rebuild it, and the scripts are kept beside the reports they produced, on the
operator's machine, in `~/claude-scratch-archive/2026-11-28-static-refresh-design/` (a folder
per measurement, so a script named below by its file name alone, such as `miss_share.py`, is
there). MB is 1,000,000 bytes.

**Four instruments measure memory here, and they disagree, so every memory figure names its
instrument.** `tracemalloc` counts the interpreter's own allocations, in a process of its own
because it inflates both time and resident size. *Footprint* is macOS's physical footprint
(`proc_pid_rusage`, `ri_phys_footprint`). *Resident* is the resident set (`proc_pid_rusage`,
checked against `ps -o rss=`). *getsizeof* is a recursive `sys.getsizeof` walk of the
objects a field holds, each object counted once. All four are macOS's; none is Linux's
resident memory, and whether `tracemalloc`'s counts match the same load on Linux is not
measured.

### 2.1 The cost of a refresh, per archive

A refresh built on today's loaders pays, per archive, what a cold start pays per archive: a
transfer, the gates, the parse and the builders. Nothing below includes NJ Transit's token
POST, which was not attempted; NJ Transit's costs are measured on two stand-ins for the
archive production holds, described after the table.

**One archive, alone in a fresh process.** Medians of three fresh processes per archive (and
one more under `tracemalloc`), each over its own fresh data directory with the archive copied
to its cache path, through the calls each warmup makes (`backend/warmups.py`) preceded by the
gates `staged_fetch` runs on a new download (`backend/static_shared.py:645`, `:649`). "Gate"
is the always-gate plus the decorative gate where the loader has one; "load" is everything
after the gates. The downloads were three tries per archive with curl from this machine,
2026-11-28 09:42:41 to 09:43:51 UTC, and every try of an archive returned the same sha256.

| Archive | Bytes on the wire | Download, median of three tries, s | Gate, ms | Load, ms | Inline on the serving loop today, ms | In a worker thread today, ms | `tracemalloc` peak, gate and load, MB | `tracemalloc` retained after gc, bytes | Footprint added, holding the result after gc, MB |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Subway | 5,606,305 | 3.041 | 821.3 | 883.1 | 7.6 | 1,696.5 | 39.7 | 3,766,401 | 23.4 |
| LIRR | 1,692,161 | 0.809 | 236.1 | 241.3 | 241.3 | 236.1 | 27.3 | 17,459,689 | 31.5 |
| Metro-North | 3,979,272 | 1.720 | 740.6 | 677.3 | 677.3 | 740.6 | 46.9 | 45,558,075 | 54.9 |
| PATH | 1,214,919 | 0.534 | 371.2 | 391.8 | 391.8 | 371.2 | 31.9 | 22,879,434 | 32.5 |
| NYC Ferry | 31,699 | 0.600 | 6.1 | 5.8 | 5.8 | 6.1 | 0.7 | 599,558 | 0.9 |
| NJ Transit, public stand-in | 3,295,223 | 1.038 | 1,020.7 | 2,735.5 | 2,735.5 | 1,020.7 | 99.5 | 88,470,849 | 116.0 |
| NJ Transit, rail-only stand-in | 2,499,303 (constructed here, never on a wire) | none | 797.1 | 2,313.6 | 2,313.6 | 797.1 | 83.0 | 62,196,276 | 95.9 |
| Bus, six boroughs | 54,633,368 | 12.667 (the six medians summed) | no gate exists | 1,386.5 | 0.0 | 1,386.5 | 19.6 | 86,563 | 14.0 |
| AirTrain | 17,696 (a committed file, `data/airtrain_jfk.json`) | none | none | 0.1 | 0.1, once, in the lifespan | 0.0 | 0.1 | 45,704 | 0.1 |

The second harness's medians: gates 819.5 (subway), 237.6 (LIRR), 733.0 (Metro-North), 360.3
(PATH) and 999.6 ms (NJ Transit public), within 3.0% of the table; loads within 4.0%;
`tracemalloc` retained within 0.2% for every archive but the ferry (595,548 bytes against 599,558, 0.7%) and the bus (90,648 bytes against 86,563, 4.7%); and its `tracemalloc` peaks, in bytes, NJ Transit public 99,531,820, Metro-North 47,030,357, the subway 39,954,958, PATH 31,903,859, LIRR 27,340,207 and the bus 19,627,347. The footprint column is macOS's physical footprint after the load, less before it, in the first harness's plain runs. The eleven public archives the app downloads total 67,157,724 bytes on the wire, of
which the six bus archives are 54,633,368 (arithmetic over the table). The download column is
this machine's network, not Railway's, and production's own timings per archive are on no
record read here (the cold-start baseline below is the nearest).

**Where each step runs today** (code at `16d1c19`). The subway's two heavy loaders run in
worker threads (`backend/warmups.py:180`, `:186`). The railroads, PATH and the ferry parse on
the serving loop (`backend/railroad_static.py:546`, `backend/path_static.py:535`,
`backend/ferry_static.py:450`), and so do their builders. NJ Transit's parse
(`backend/njt_static.py:1301`) and all six of its builders (`backend/warmups.py:448` to
`:471`) run on the loop; the largest, `build_njt_route_shapes`, measured medians of 1,715.7,
1,721.1, 1,735.0 and 1,763.0 ms on the public stand-in in four separate measurements on this
machine, because it simplifies every shape in the table, wanted by a trip or not
(`backend/njt_static.py:1207-1210`). Every gate runs in a thread
(`backend/static_shared.py:645`, `:649` on a download; `:403`, `:381` on the cached check).
A download's chunk writes and its rename run on the loop (`backend/static_shared.py:542`,
`:683`), and NJ Transit's whole body is written on the loop
after the awaited POST (`backend/njt_static.py:773-774`). The bus index is built entirely in
a thread (`backend/bus_static.py:300`). A load that downloads over a usable cache pays the
gates twice in one attempt, once on the cache and once on the stage: for the subway that is
821.3 ms twice (`backend/static_data.py:395-403`, then `backend/static_shared.py:645`,
`:649`).

**The bus, and AirTrain.** The bus index reads two members per borough, `trips.txt` and
`shapes.txt` (`backend/bus_static.py:124`, `:145`), 41,750,793 expanded bytes of the six
archives' 530,729,611, and never opens `stop_times.txt` (487,825,465 of them). It has no
publication gate, and its freshness is its manifest's mtime alone
(`backend/bus_static.py:273`). One build wrote 345 route files of 5,462,783 bytes and a
2,260-byte `_manifest.json`, and holds 86,563 bytes in memory (`tracemalloc`): its geometry
lives on disk. AirTrain downloads nothing.

**NJ Transit's two stand-ins, and what they are not.** The app downloads NJ Transit's archive
from the token API (`backend/njt_static.py:144-146`), and that archive was not fetched. The
*public stand-in* is NJ Transit's public `rail_data.zip` (Last-Modified 2026-11-27 20:33:53
UTC, sha256 `11ba8a68e333eafa033663924cac1df1fa6a33b4750e01dfe684f0ff1a5a9869`), which the
app never fetches (2.2). The *rail-only stand-in* is the public file with the trips of its
three `route_type` 0 routes removed (1,914 of its 3,301 trips) and the `stop_times.txt` and
`shapes.txt` rows only those trips reference removed with them. Its route lines equal
production's `/api/njt-routes` value for value and its 164 served stops equal production's
`/api/njt-stops` (production read 2026-11-28 10:00:17 UTC; reproduced at 10:37:58 UTC and at
10:17:26 UTC by two other constructions of the same projection). That production's archive
lacks those trips is an inference from those served counts. **The real archive may be larger
than either stand-in.** The latest recorded size of a token pull is 4,369,879 bytes,
for the archive dated 2026-11-07 00:11 UTC (ledger:653; the code's
note of 2026-08-05 gives "~3.3 MB zipped / 11.1 MB unzipped", `backend/njt_static.py:139-140`),
which by arithmetic over the literals is 1.326 times the public stand-in's 3,295,223 bytes and
1.748 times the rail-only stand-in's 2,499,303; and the API's archive carried 8,697
`calendar_dates` rows on 2026-08-05 (`backend/njt_static.py:18-19`) where both stand-ins carry
1,617. So the NJ Transit rows above may understate what a refresh of the real archive costs.
By how much is not measured.

**One generation's memory, by instrument.** The same loads, in bytes, measured three ways:

| Archive | `tracemalloc`, whole load, retained after gc | getsizeof, every field the warmup sets, one walk | getsizeof, another walk |
| --- | --- | --- | --- |
| Subway | 3,766,401 | 3,720,366 | 3,721,381 (the five structures walked one by one and summed) |
| LIRR | 17,459,689 | 17,415,012 | 17,398,801 (`railroad_static["LIRR"]` alone) |
| Metro-North | 45,558,075 | 45,513,487 | 45,500,484 (`railroad_static["MNR"]` alone) |
| PATH | 22,879,434 | 22,834,355 | 22,828,178 (`path_static` alone) |
| NYC Ferry | 599,558 | 555,707 | 548,826 (`ferry_static` alone) |
| NJ Transit, public stand-in | 88,470,849 | 88,001,553 | not walked |
| NJ Transit, rail-only stand-in | 62,196,276 (the constructed zip); 62,339,219 (a projection, re-parsed); 62,082,558 (a projection, read as the bytes freed when its fields are deleted) | 61,940,922 | not walked |

The three rail-only `tracemalloc` figures come from three constructions of the same projection
and differ by up to 256,661 bytes (arithmetic over the literals).

**Two generations alive in one process.** One fresh process loaded every archive once, in
the order subway, LIRR, Metro-North, PATH, ferry, NJ Transit (the public stand-in), bus,
AirTrain, gates included, one after another rather than concurrently as a cold start runs
them; then, holding that first generation, it built a second complete one from the same
cached files (the bus into a second directory), with `gc.collect()` before every reading.
Two plain runs and one `tracemalloc` run, then the second harness's own plain and
`tracemalloc` runs:

| Reading, bytes | Footprint, run 1 | Footprint, run 2 | Footprint, second harness | `tracemalloc` | `tracemalloc`, second harness |
| --- | --- | --- | --- | --- | --- |
| Before any load | 28,312,008 | 28,312,008 | not reported | 0 | not reported |
| After generation 1 | 254,182,000 | 254,394,992 | not reported (generation 1 added 228,294,824) | 178,624,994 | 178,595,700 |
| After generation 2 | 456,704,768 | 456,590,080 | 456,917,808 | 357,120,853 | 357,066,038 |
| **Added by generation 2** | **202,522,768** | **202,195,088** | **201,212,072** | **178,495,859** | **178,470,338** |

Resident memory added by generation 2 read 201,392,128 and 182,681,600 bytes in the two plain
runs (`proc_pid_rusage`) and 187,219,968 in the second harness's (`ps -o rss=`); the peak
resident size at the end (`ru_maxrss`) was 466,862,080 and 425,394,176. Footprint
deltas repeat between the two plain runs, within 0.4 MB per archive (`m1_measure.py generations
plain`, twice); resident deltas do not, since resident size fell on several loads in run 2
while footprint did not, which on macOS is consistent with pages being compressed or purged
(not investigated). Neither repeats between generations, because memory freed after one load's
transient peak is reused by the next; `tracemalloc`'s per-archive deltas do, within 1.2%
between the generations for every archive but the bus. Substituting the rail-only
stand-in for the public one would lower the NJ Transit share by the difference of the two
retained sizes, 26,274,573 bytes (`tracemalloc`, arithmetic over the table above); that
substitution was not run in a two-generation process.

**Structures held but never read.** Four of the fields the warmups set are read by no
application code. A `git grep` at `16d1c19` for each name, outside `backend/tests/` and
`backend/scripts/`, finds only the initial value in the lifespan, the warmup's assignment,
the module re-export list (`backend/main.py:487-490`), docstrings, and
`backend/routes/status.py:176`, `:183`, `:195`, which read the `*_static_status` fields, not
these:

| Field | Set at | Read by | Size, with its instrument |
| --- | --- | --- | --- |
| `app.state.njt_static`, the whole parse, `shapes` included | `backend/warmups.py:442` (initially `backend/main.py:263`) | tests only (`backend/tests/test_api.py:5609`, `:5852`) | public stand-in, getsizeof: `shapes` 59,482,559, `stop_times` 13,435,859. Rail-only: `shapes` 50,427,455 (getsizeof), 50,176,714 (`tracemalloc`, its parse), 50,236,023 (`tracemalloc`, freed when deleted) |
| `app.state.njt_stop_schedule` | `backend/warmups.py:471` (initially `backend/main.py:273`) | tests only (`backend/tests/test_api.py:5615`; set, not read, at `:5841`) | public stand-in: 12,393,046 (getsizeof), 12,393,072 (`tracemalloc`). Rail-only, the shape production serves: 4,911,854 (getsizeof), 4,911,728 (`tracemalloc`, freed when deleted) |
| `app.state.railroad_static` | `backend/warmups.py:249` (initially `backend/main.py:223`) | nothing | 62,898,354 (getsizeof, walked as one dict), of which 56,535,728 is referenced by nothing else: 6,362,626 is shared with `railroad_stops` and with the route lines' point lists |
| `app.state.path_static` | `backend/warmups.py:308` (initially `backend/main.py:232`) | nothing | 22,828,178 (getsizeof), of which 22,651,175 is referenced by nothing else |

`app.state.ferry_static` is the one whole parse that is read after its warmup
(`backend/pollers.py:993`).

**The memory limit: 8 GB, read from Railway's dashboard.** Nothing in the repository states a
plan or a limit. `railway.json:1-23` sets the builder, watch patterns, start command,
`healthcheckPath` `/healthz`, `healthcheckTimeout` 300, `restartPolicyType` `ON_FAILURE` and
`restartPolicyMaxRetries` 10, and no memory, replica or plan field; `nixpacks.toml` names the
Python provider and pins its version (`nixpacks.toml:3`, `:6`), and nothing else. So the limit
was read from Railway's dashboard instead: Ben took two screenshots of it on 2026-11-28 at 17:57
and 17:58 UTC (12:57 and 12:58 Eastern), and Claude, reviewing this design, read the numbers off
the images. Every figure in this paragraph is that dashboard reading, the graph's values read
by pixel and good to about 5 MB; none is a measurement taken for this design.

* **Settings, Replica Limits:** memory 8 GB, against a plan limit of 8 GB; CPU 8 vCPU, against a
  plan limit of 8 vCPU. Both sliders sit at the plan's maximum, so no lower cap is set. One
  replica. The plan's name is not in the screenshots.
* **The memory graph**, its "Sum" series over the 24 hours ending 17:56 UTC (12:56 Eastern). The
  process the Redeploy replaced, from 2026-11-27 17:53 UTC (12:53 Eastern) to the Redeploy: 276
  to 290 MB, about 280 MB in its last two hours. The deployment since the Redeploy, holding one
  generation: about 298 MB until about 09:58 UTC (04:58 Eastern), a step to about 309 MB there,
  then a slow fall to about 297 MB by 17:56 UTC (12:56 Eastern). The step's cause was not
  investigated.
* **The day's highest sample**, about 574 MB, one sample, at the Redeploy (about 08:00 UTC,
  03:00 Eastern). It equals the old process plus the new one within the reading's error (about
  280 MB plus about 297 MB). The series is a sum, and with a healthcheck configured
  (`railway.json`'s `healthcheckPath`) Railway keeps the previous deployment running until the
  new one first answers 200, so Claude reads that sample as the two deployments overlapping, not
  as the cold start's own peak. That is an inference from the arithmetic, not a measurement. **Amended 2026-11-28 (a source added):** the overlap has a source, Railway's healthcheck documentation (https://docs.railway.com/reference/healthchecks, read by Claude on 2026-11-28): "Railway will query the endpoint until it receives a successful response (any 2xx status code). Only then will the new deployment be made active and the previous deployment inactive." So the previous deployment stays active while the new one starts and answers its healthcheck, on any 2xx code and not only 200; that is the documentation's. That the about 574 MB sample is that overlap stays an inference from the arithmetic (about 280 MB plus about 297 MB). The
  cold start's own peak is still unmeasured.

So production holds one generation in about 297 to 309 MB of an 8 GB limit. The two-generation
figures above are macOS's and these are Railway's, two instruments; Q6 sets them side by side. **Amended 2026-11-28 (Q6):** its answer takes no ceiling from them, since the smaller ceiling it weighed sits about 25 times production's highest one-generation reading (7,830 MB over 309 MB is 25.3, Q6's arithmetic); each check that builds records instead the process's resident memory before and after the build and its high-water mark, read on Linux (3.5, 3.10), and Step 1's watch reads them, so the first production refreshes give the Linux figures this section could not.

**What the serving loop waits through.** A 1 ms heartbeat task beside each warmup, the gap
between ticks recorded, over a cached archive so the gates ran as the cached check in threads
and nothing was downloaded. NJ Transit cannot enter its real warmup unconfigured
(`backend/warmups.py:405`), so it ran as a mirror of the warmup's calls, except in one
re-derivation that ran the real `load_njt_static` over a cached public stand-in. **"Alone" is
one warmup in its process; "together" is three warmups at once; neither is a cold start**,
which downloads, gates and parses with all five warmups and the bus build started at once
(`backend/main.py:343-357`).

| Warmup | Longest stall alone, ms (three runs; median) | Second harness, alone, ms | Together, ms (railroad, PATH and ferry warmups at once, three runs) |
| --- | --- | --- | --- |
| Subway, real warmup | 16.3, 18.3, 16.3; 16.3 | 17.8 | not run together |
| Railroad, both systems, real warmup | 716.1, 728.1, 668.1; 716.1 (each run also had a second stall over 100 ms: 455.3, 458.3, 448.8) | 727.3, 732.8, 720.7 (second 457.8 to 473.4) | the two parses as two stalls, 454.1, 470.7, 483.9 and 654.7, 670.3, 669.2; then the derives and assignments, 40.1, 39.5, 39.8 |
| PATH, real warmup | 377.4, 377.0, 384.7; 377.4 | 390.0 | 525.8, 594.5, 689.3 |
| Ferry, real warmup | 6.6, 6.6, 7.3; 6.6 | not re-run | 27.4, 26.6, 25.3 |
| NJ Transit, public stand-in | 2,683.3, 2,685.4, 2,683.9; 2,683.9 (the mirror) | 2,698.4, 2,727.4, 2,703.4 (a mirror); 2,813.1 (the real loader, whose whole warm took 3,881.1 ms) | not run together |
| NJ Transit, rail-only stand-in | 2,287.8, 2,322.8, 2,300.7; 2,300.7 (the mirror) | not re-run | not run together |
| Bus processing, in its thread | 13.5, 14.9, 14.9; 14.9 (a mirror) | not re-run | not run together |

Work in a thread still shares the interpreter with the loop: during the subway's warmup the
loop ticked 880 to 899 times in 1.781 to 1.789 s against a 1 ms sleep. NJ Transit's
threaded gates, timed alone the same way, left gaps of 36.0, 45.3 and 42.1 ms
(`validate_njt_geometry`, 871.1 to 879.6 ms in its thread) and 13.1, 6.7 and 9.9 ms
(`validate_njt_publication`), at the interpreter's switch interval of 0.005 s. PATH's stretch
run together is longer than its parse alone (355.8 ms in the second harness) while the
railroad gates run in threads beside it, so the alone figures are not cold-start stalls.
**Not measured:** a whole cold start's stalls with everything running at once; and NJ
Transit's download step on the loop, where the POST's body is buffered by `njt_auth.njt_post`
and then written inline (`backend/njt_static.py:773-774`). Both can be measured on this
machine with no mint, by pointing NJ Transit's token and archive URLs at a fake server on
127.0.0.1, as the token measurements of 2.7 were made. The rule the design inherits is the
ledger's: "a periodic refresh turns a startup stall into a recurring one: whatever runs every
few hours must not be able to stop the serving loop for as long as a cold start can"
(ledger:925-927),
and the 300 s attempt deadline (`backend/main.py:197`) cannot cut an inline parse short:
"Timeouts do not preempt synchronous CPU work" (ledger:291).

**The cold-start baseline: what a deploy or a hand Redeploy costs today.** Every cold start
between 2026-11-01 and 2026-11-28 that has a production deployment record, eight of them. The
four other records in that span (7526192539, 7536271414, 7613800372 and 7674420159, the last
`4489202`'s) each read `in_progress` and then `inactive` with no `success`, a skip; restarts
without a deploy are on no record read here. Statuses from the deployments API, read
2026-11-28 and re-read independently, matching to the second. Promotion times from the ledger (ledger:645 and :653 for `ef98328`; :653 for `b27dc6d`; :654 for `11e0dc5`; :655 for `590054a`; :664 and :589 for `55065d0`; :589 for the 2026-11-22 Redeploy and for `758c0f6`) and, for 2026-11-28, from production's `/api/status` `static_archives`, read at
10:03:08 UTC and again at 10:33:51 UTC with every `last_promoted_at` equal to the digit (and
agreeing with record:658). Spans are arithmetic over the
literals beside them, all UTC.

| Deploy | Record | `in_progress` | First `success` | First archive promoted | NJ Transit promoted | Last promoted | To first, s | To NJ Transit, s | To last, s | `success` before the last promotion, s |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| PR #130's merge, `ef98328` | 7474868063 | 2026-11-01 15:12:53 | 15:14:22 | 15:14:15 | 15:14:21 | 15:14:31 | 82 | 88 | 98 | 9 |
| PR #137's merge, `b27dc6d` | 7616080251 | 2026-11-07 03:39:38 | 03:41:18 | 03:41:11 | 03:41:18 | 03:41:27 | 93 | 100 | 109 | 9 |
| PR #138's merge, `11e0dc5` | 7627269401 | 2026-11-07 21:25:16 | 21:26:32 | 21:26:25 | 21:26:49 | 21:27:06 | 69 | 93 | 110 | 34 |
| PR #139's merge, `590054a` | 7639505039 | 2026-11-08 17:47:14 | 17:48:48 | 17:48:40 | 17:48:54 | 17:48:54 | 86 | 100 | 100 | 6 |
| PR #143's merge, `55065d0` | 7730268879 | 2026-11-12 06:35:07 | 06:36:30 | 06:36:26 | 06:36:34 | 06:36:43 | 79 | 87 | 96 | 13 |
| **Ben's hand Redeploy of `55065d0`** | 7730268879, reused | 2026-11-22 23:47:21 (18:47:21 Eastern) | 23:48:45, and again 23:48:49 | 23:48:39 | 23:48:52 | 23:49:09 | 78 | 91 | 108 | 24 |
| PR #145's merge, `758c0f6` | 7988955096 | 2026-11-23 02:28:43 | 02:29:18 | 02:29:11 | 02:29:20 | 02:29:30 | 28 | 37 | 47 | 12 |
| **Ben's hand Redeploy of `758c0f6`** | 7988955096, reused | 2026-11-28 08:00:16 (03:00:16 Eastern) | 08:00:51, and again 08:00:54 | 08:00:44.200 (ferry) | 08:00:50.670 | 08:00:57.278 (subway) | 28 | 34.7 | 41 | 6 |

On 2026-11-28 the six promotions ran ferry 08:00:44.200, LIRR 08:00:46.056, PATH 08:00:48.557,
NJ Transit 08:00:50.670, Metro-North 08:00:55.232 and subway 08:00:57.278, 13.077 s first to
last. What the records show, and what they do not:

- **Railway reports `success` before the last archive is promoted, on all eight**, by 6 to
  34 s, and the code allows it: the healthcheck is `/healthz` with a 300 s timeout
  (`railway.json:18-19`), `/healthz` answers 503 only for a gating code
  (`backend/routes/status.py:828`, `:853`), the gating codes are `no-feed-fresh`, `bus-route-index-failed` and `subway-static-failed` (`backend/models.py:1404-1408`), and "A
  still-LOADING static group or bus index is NOT degraded, so a cold-start deploy stays
  healthy through the warmup" (`backend/routes/status.py:776-777`).
- **From `in_progress` to the first promotion took 69 to 93 s on the six cold starts from
  2026-11-01 to 2026-11-22, and 28 s on both cold starts of `758c0f6`.** Why is on no record
  read here: what Railway did between `in_progress` and the new process's start is not in the
  statuses.
- **A promotion is not the moment the new schedule serves.** `last_promoted_at` is stamped
  when a download has passed its gate and been renamed over the cache
  (`backend/static_shared.py:483`, inside `_record` at `:693`, after the gate at `:645` and
  the rename at `:683`); the parse and the builders come after it (NJ Transit's at
  `backend/warmups.py:442-473`), then `ready` (`:474`). The instant of `ready` is not served on
  `/api/status`, so when a new process starts joining against its new schedule is on no
  record (2.4 measures the gap on this machine). One production datum bears on it: on
  2026-11-28 the subway's cached file has mtime 08:00:44.220 UTC
  (`static_subway_gtfs.mtime` 1795852844.2199597), 13.058 s before its `last_promoted_at`
  (08:00:57.278 UTC), read at 09:43:38 and again at 10:15:36 UTC; the same gap on this
  machine was 0.833 s, around a subway gate measured above at 821.3 ms. The cause of the
  difference is not measured.
- **When the old process stopped serving at either hand Redeploy is on no record.** A merge
  deploy's predecessor record goes `inactive` 3 to 4 s after the new `success` (for example
  7639505039 at 2026-11-12 06:36:34, 4 s after 06:36:30); a Redeploy reuses its record and
  writes no `inactive`. What the second `success` on each Redeploy record means is not known.
- **Every cold start downloads every archive**, because "the data directory does not
  persist" (`backend/static_shared.py:598-600`), and the bus index, which is not a
  `static_archives` key, is dated by no record read here.
- **What would date the rest, by a code read and not a reading.** Each warmup logs `"%s
  ready"` through the `main` logger (`backend/warmups.py:40`, `:72`), and the bus build logs
  `"bus route index %s: %d routes in %.0fs"` (`backend/bus_static.py:253-258`); both loggers
  are raised to INFO (`backend/main.py:108-109`), so Railway's deploy logs for 7730268879 and
  7988955096, if it still holds them, would date each group's `ready` and the bus build. The
  `"Downloading %s from %s"` and `"Promoted %s to %s"` lines (`backend/static_shared.py:631`,
  `:694`) go through the `static_shared` logger (`:47`), which that list does not raise from
  the root's WARNING (`backend/main.py:106-107`), so they would not appear. No log was read.

So today's only repair, a hand Redeploy, took 91 s on 2026-11-22 and 34.7 s on 2026-11-28
from its record's `in_progress` to NJ Transit's promotion, and 108 s and 41 s to the last
promotion; what happened before `in_progress`, and when the old process stopped serving, are
on no record. Its token cost is 2.7's.

### 2.2 How each publisher behaves

Two instruments see the publishers, and neither is a log of publications. The monitor's
lines say what changed in the fields each line prints, at the minutes the monitor happened to
run. The publishers' HTTP headers say when each file was last written, as of the minute they
were read.

**The monitor's minutes.** Runs 400 to 481: 82 runs, created 2026-10-25 11:41:24 UTC to
2026-11-28 07:58:21 UTC (33 d 20 h 16 min 57 s), 80 scheduled and 2 dispatched (439 and 443),
86 attempts with the re-runs, every attempt's log read (`gh run view --attempt <n> --log`).
The workflow says `cron: "17 */6 * * *"` (`.github/workflows/contract-monitor.yml:22`), but
the 81 gaps between runs ran from 1 h 56 min 12 s (443 to 444) to 16 h 9 min 49 s (471 to
472), median 10.65 h, and 24 of them exceeded 12 h. 84 of the 86 attempts read NJ Transit's
archive; the two that did not are run 443's (databaseId 42762598432, a dispatch without
`njt_mint`, then its re-run), which printed the skip reason of `_njt_mint_refused`
(`backend/scripts/contract_monitor.py:2247-2259`). A publication that came and went inside
one gap would not be seen.

**What each line printed, runs 400 to 481, set beside each file's Last-Modified on
2026-11-28.** Line texts from the 86 attempts' logs, compared whole; the bracket of a change is
the first new run's `created_at` less the last old run's. Last-Modified from a HEAD and GET of
each URL at 2026-11-28 09:41:50 to 09:42:41 UTC, unchanged at 10:18 UTC. "Then" is the
ledger's own reading of the publications served on 2026-10-15 at 14:37 UTC
(ledger:825, :832-837); "now" is this design's download of
2026-11-28 09:42:41 to 09:43:51 UTC.

| Archive | Line | Distinct texts | Changes the line showed | Last-Modified (UTC) | Then and now: bytes on the wire, `stop_times.txt` rows |
| --- | --- | --- | --- | --- | --- |
| Subway | `subway-static` | 2 | 1: run 410 (databaseId 40693489876, 2026-10-28 13:06:47) printed `WARN  subway-static: feed_end_date 20261031 is within 30 days`, run 411 (40781701629, 22:39:58) `PASS  subway-static: 1488 stops parsed`; bracket 9 h 33 min 11 s | 2026-10-28 16:39:52, inside that bracket; `feed_info` now 20261101 to 20270515 | not in that table |
| LIRR and Metro-North | `railroad-static` | 1, `PASS  railroad-static: stops within bands (LIRR 127, MNR 114)`, on all 86 | 0 | LIRR 2026-11-25 22:10:39; Metro-North 2026-11-26 17:30:32; both inside the window | LIRR 1,714,389 and 23,289, now 1,692,161 and 19,080; Metro-North 4,505,078 and 470,274, now 3,979,272 and 419,545 |
| PATH | `path-static` | 1, the acknowledged WARN on `feed_end_date 20260601`, on all 86 | 0 | 2025-06-06 17:54:51, before the window | 1,214,919 and 153,927, both times |
| NYC Ferry | `ferry-static` | 2 | 1: run 424 (41399145027, 2026-11-02 06:19:05) `7 routes, 51 stops, ER`, run 425 (41531218367, 21:45:18) `7 routes, 50 stops, ER`; bracket 15 h 26 min 13 s | 2026-11-27 06:25:01, after that change; `feed_version` now `20261127` | 35,842 and 3,386, now 31,699 and 2,919 |
| Bus, six archives | none: `bus-static` occurs 0 times in `backend/scripts/contract_monitor.py` at `1d17aa0`, `018e82d` and `16d1c19` | | | 2026-10-16 15:14:41 to 15:14:45, before the window | not in that table |
| AirTrain | none; a committed file | | | | |
| NJ Transit, the token API's archive | `njt-static` | 10: 7 PASS states, 1 FAIL, 2 skips | 6 dated changes, and 1 content difference dated only to a 104.38 h bracket, below | never read: not probed, and the app drops the response's headers (below) | 4,369,879 bytes on 2026-11-07 (2.1); rows unknown |

So **the line texts count changes the lines can see, not publications.** LIRR, Metro-North
and the ferry each served different bytes and different `stop_times.txt` rows on 2026-11-28
from those of 2026-10-15, with a Last-Modified inside the window, while `railroad-static`
printed one text for 812.28 h and `ferry-static` showed one change that predates the ferry's
current upload. How many uploads each made in the window, and which changed content, is not
measured.

**NJ Transit's archive, change by change.** The `njt-static` line names the route count, the
stop count, the id and name at `stop_code` NY and NP, and the last added service day of the
archive the run just downloaded from the API (`backend/scripts/contract_monitor.py:2484-2493`,
`:2071`).

| Change | Last run with the old text (databaseId, `created_at` UTC) | First with the new | Bracket | What changed |
| --- | --- | --- | --- | --- |
| C1 | 425 (41531218367, 2026-11-02 21:45:18) | 426 (41592974665, 2026-11-03 06:55:47) | 9 h 10 min 29 s | stops 109 and 112 now name `NORTH ELIZABETH` and `ORANGE`: the identity FAIL of the first incident |
| C2 | 425 | 434 (42345632878, 2026-11-07 06:07:57) | 104.38 h | 12 routes and 172 stops to 16 and 229, service end 20270501 to 20270503. The FAIL lines of runs 426 to 433 print neither counts nor service day, so this may be C1's own publication; the check's code also changed at `b27dc6d` |
| C3 | 445 (42889072568, 2026-11-10 19:49:15) | 446 (42973821279, 2026-11-11 06:38:14) | 10 h 48 min 59 s | 16 routes to 17, 229 stops to 228, 20270503 to 20270507 |
| C4 | 448 (43174588356, 2026-11-12 07:20:56) | 449 (43296282882, 2026-11-12 20:02:31) | 12 h 41 min 35 s | 20270507 to 20270509, counts unchanged |
| C5 | 461 (44260514018, 2026-11-18 07:38:52) | 462 (44393189160, 2026-11-18 20:38:43) | 12 h 59 min 51 s | 20270509 to 20270515, counts unchanged |
| C6 | 464 (44611764548, 2026-11-19 20:44:38) | 465 (44694946250, 2026-11-20 07:26:14) | 10 h 41 min 36 s | 20270515 to 20270516, counts unchanged |
| C7 | 479 (45967989070, 2026-11-27 08:44:18) | 480 (46070185338, 2026-11-27 21:25:13) | 12 h 40 min 55 s | 17 routes to 16, 228 stops to 227, 20270516 to 20270524 |

A run's reads happen after its monitor step opens and before its first printed line (2.3),
so `created_at` to `created_at` is not the strictest window: from the last old run's step
opening to the first new run's first printed line, C3 lies in under 10 h 49 min 22.18 s and C7
in under 12 h 41 min 10.89 s (the runs' logs). Over the four intervals between consecutive
changes from C3 on, where one line format and one check hold throughout, the lower bounds run
from 24.10 h to 169.30 h (median 78.16 h) and the upper bounds from 47.79 h to 192.68 h
(median 102.76 h), from creation to creation (`cadence.py`, which prints the shortest as
1 d 0 h 5 min 55 s, 24.10 h); from each change's first new run's first printed line to the next
change's last old run's step opening, the lower bounds run from 24.09 h to 169.30 h (median
78.15 h) (the runs' logs); the longest closed stretch with no visible change is runs 465 to 479,
169.30 h from creation to creation. These are intervals between changes the line can see.

**What each line cannot see.** Every line is `f"{r.status:4}  {r.name}: {r.detail}\n"`
(`backend/scripts/contract_monitor.py:4321-4323`), and on every static check a WARN or FAIL
detail is the list of problems only, which replaces the PASS text and its counts. An end date
is printed only within 30 days or past (`FEED_END_WARN_DAYS = 30`, `:265`;
`_feed_end_date_status`, `:1749-1795`). The check functions for the subway, railroads, PATH and
ferry, and their parsers, are unchanged across every head the runs executed, so every change in
those four lines is upstream.

| Line | Prints on PASS | Cannot see |
| --- | --- | --- |
| `subway-static` | the parsed stop count (`:1861`) | any republication that keeps 1,488 stops and an end date more than 30 days out or absent: trips, stop times, shapes, calendars, routes |
| `railroad-static` | each system's stop count (`:1927`) | any republication of either archive that keeps its stop count and a far or absent end date; the LIRR and Metro-North uploads above |
| `path-static` | parent count and `26733=Newark` (`:1983`); on all 86 attempts it printed the standing acknowledged WARN instead (`:1740`) | a republication that keeps end date 20260601, every required member, the app gate's acceptance, at least `PATH_STATIC_MIN_PARENTS` parents and stop 26733 named Newark (`:1966-1984`) |
| `ferry-static` | routes, stops, `ER` (`:2033`) | any republication keeping 7 routes, the stop count and a far or absent end date; the 2026-11-27 upload |
| `njt-static` | routes, stops, the two identity rows, the last service day | trips: no trip count, trip id, hash or archive date, so a republication that renumbers trip ids (the key of the second and third incidents) and keeps the rest is invisible; a skipped attempt; and the public `rail_data.zip`, which it does not read |
| `njt-realtime` | trip updates and feed state | production's held schedule: it decodes against the archive the run just downloaded, "which is always new" (`:3529-3530`) |
| `production:njt-schedule`, from run 471 | `M of N checked trips contradict the schedule's train number` | fewer than five checked, "too few to judge" (runs 471, 477, 479) |
| `production:njt-routes` | routes and points production serves | a republication that keeps the shapes; its value changed only after promotions (11 routes and 1609 points on runs 400 to 433, 13 and 1595 on 434 to 447, 14 and 1623 on 448 to 470, 14 and 1598 on 471 to 481) |
| `production:statics` | `all static groups ready`, on all 86 | which publication any group holds |

**Conditional GETs: every public publisher answers 304.** Each of the eleven public URLs the
app downloads (the subway, LIRR, Metro-North, PATH, the ferry and the six bus archives), and
NJ Transit's public `rail_data.zip`, was asked with HEAD, GET, `If-None-Match` carrying its
ETag and `If-Modified-Since` carrying its Last-Modified, through its redirects and at its
final URL, by curl 8.7.1 from this machine, 2026-11-28 09:41:50 to 09:42:41 UTC, and again
10:18:07 to 10:18:22 UTC with the same twelve answers and validators. HEAD and GET agreed on
ETag, Last-Modified, Content-Length, Content-Type and Server for all twelve.

| Archive | URL defined | Server | ETag, and what it is | Last-Modified (UTC) | `If-None-Match` | `If-Modified-Since` | The 304 carried |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Subway | `backend/static_data.py:38-40` | AmazonS3 | `"de495fc9e33cb8115581ae63807a25d8"`, the body's MD5 | 2026-10-28 16:39:52 | 304, no body | 304, no body | ETag, Last-Modified |
| LIRR | `backend/railroad_static.py:50-52` | AmazonS3 | `"3ccea7730b057624f72fc5a1fdd0c9eb"`, the body's MD5 | 2026-11-25 22:10:39 | 304 | 304 | ETag, Last-Modified |
| Metro-North | `backend/railroad_static.py:50`, `:53` | AmazonS3 | `"a1e0461a9e854026821605d6be858ee0"`, the body's MD5 | 2026-11-26 17:30:32 | 304 | 304 | ETag, Last-Modified |
| Bus, six archives | `backend/bus_static.py:56-63` | AmazonS3 | the body's MD5, six of six | 2026-10-16 15:14:41 to 15:14:45 | 304, six of six | 304, six of six | ETag, Last-Modified |
| PATH | `backend/path_static.py:65-67` | Apache/2.4.6 (CentOS) | `"1289c7-636eaed4871b8"`: hex of the size (1,214,919) and of the mtime in microseconds | 2025-06-06 17:54:51 | 304 | 304 | ETag; no Last-Modified |
| NYC Ferry | `backend/ferry_static.py:65-67`, a 302 to `/rtt/public/resource/gtfs.zip` | Microsoft-IIS/10.0 | `"eb81708387edd1:0"`, not decoded | 2026-11-27 06:25:01 | 304, through the 302 and at the final URL | 304, both ways | date and ETag only |
| NJ Transit public `rail_data.zip` (the app does not fetch it) | none in app code | cloudflare | `"6b09e931-3247f7"`: hex of the Last-Modified in seconds and of the Content-Length, on 11 of 11 observations | 2026-11-27 20:33:53 | 304, through two 301s, the first to another host | 304 | ETag, Last-Modified, `cache-control: max-age=300`, `expires`, `age` |
| NJ Transit token API, `getGTFS` | `backend/njt_static.py:144-146` | not probed | unknown | unknown | unknown | unknown | unknown |

The S3 ETag is the body's MD5 on all nine S3 objects, so it does not change for identical
bytes; the PATH and NJ Transit ETags encode a file time, so by inference (no re-upload was
observed) they change on any re-upload. The application's own client, httpx 0.28.1 as the
lock pins it (`backend/requirements-lock.txt:25`), built as the app builds it
(`follow_redirects=True`, `client.stream("GET", ...)`), carried `If-None-Match` across the
ferry's 302 and NJ Transit's two 301s, and both answered 304 (2026-11-28 10:22:57 and 10:22:58
UTC). How long Cloudflare's edge serves the previous `rail_data.zip` after NJ Transit replaces
it is not measured; the only number on the wire is `max-age=300`.

**What the app sends and keeps today: no validator.** Every public download is a plain GET
with no headers (`backend/static_shared.py:537-538`; the bus at `backend/bus_static.py:199`, on
the client of `:231`), and NJ Transit's POST returns `resp.status_code, resp.content`, dropping
the response's headers (`backend/njt_auth.py:715-716`). A `git grep` at `16d1c19` for ETag,
Last-Modified, the two conditional headers or a 304 in `backend/` outside the tests finds only
`backend/main.py:462-463`, the app's own static file serving, and no archive hash or header
capture. Each archive's record is four fields, `{last_promoted_at, last_download_error,
failed_downloads, degraded_members}` (`backend/static_shared.py:433-440`), and none names a
publication. Whether to download is the cache file's mtime against 30 days
(`backend/static_shared.py:425-426`, `MAX_AGE_DAYS = 30` in every loader). Inside the archives,
the identities on offer are: subway `feed_version`
`20261028-fall-2026-pick-with-long-term-supplements`; LIRR `GO203_26`; Metro-North no
`feed_info.txt`; PATH `UTC: 22-May-2025 18:06` (feed 20250522 to 20260601); ferry `20261127`
(20261127 to 20271231); the six bus archives `20261009` (five) and `20261012` (MTA Bus Co),
feed 20261012 to 20270102; NJ Transit's public file neither `feed_info.txt` nor
`calendar.txt`.

**NJ Transit's token-gated endpoint: what is not known.** Nothing was probed, by rule. What
the repository records, and what that leaves open:

- **Method.** "every RailData endpoint is POST multipart/form-data with the token as a form
  field, so a GET gets nothing" (`backend/njt_static.py:761-762`). Whether a HEAD exists is
  not recorded.
- **Validators.** The app drops the headers (`backend/njt_auth.py:715-716`), and no script,
  fixture, ledger line or pull request body read for this design records a header of a
  `getGTFS` response. Whether it sends an ETag or a Last-Modified, and whether it honours a
  conditional request on a POST, is unknown.
- **What a download costs NJ Transit's budget.** Recorded: ten getToken calls per account per
  Eastern day, every attempt counted (`backend/njt_auth.py:140-143`, `DAILY_MINT_LIMIT = 10`
  at `:183`), of which one process may spend 4 (`DAILY_MINT_ALLOWANCE`, `:219`), and a token
  held up to 12 h (`MAX_TOKEN_AGE_S`, `:302`). Whether a `getGTFS` call is itself counted or
  metered is not recorded, and the usage counter cannot be read with a GTFSRT token
  (`:145-146`). 2.7 measures what a refresh spends.
- **Size and dates.** The latest recorded size of a token pull, 4,369,879 bytes (2.1), and
  two recorded dates of it, "the archive is dated 19:11 EST, 2026-11-07 00:11 UTC" and "its
  members built 2026-11-06 14:25" (ledger:653), the first from a
  source the line does not name. No other archive date of the API's is on record.
- **Whether it and the public file are ever one publication**: below. No same-day pair of
  hashes exists, so byte identity on any day is unknown. The monitor's existing run downloads
  the API's archive on its one token every scheduled run
  (`backend/scripts/contract_monitor.py:2074-2097`), and prints none of its bytes, hash, trip
  count or member sizes.

**NJ Transit's public file: every known publication.** Nine from ten Wayback Machine captures
of the zip's final URL, listed by its CDX index (read 2026-11-28 09:43:42 to 09:43:50 UTC and
again 10:18:52 to 10:18:57 UTC), each capture's original headers read with one HEAD of its
`id_` URL and the four 2026 bodies downloaded and parsed (their SHA-1 equal to the CDX
digest); one known only from our records; and today's, measured. Service spans are the added
`calendar_dates` days.

| # | Last-Modified (UTC) | Bytes | ETag | Service span | Routes, stops, trips | Source |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | 2023-04-21 16:10:14 | 5,580,897 | `"6442b566-552861"` | not read | not read | capture 20230509111746, headers |
| 2 | 2023-08-17 17:13:21 | 5,279,515 | `"64de5531-508f1b"` | not read | not read | capture 20230820014310 |
| 3 | 2024-09-22 17:09:02 | 3,932,259 | `"66f04f2e-3c0063"` | not read | not read | capture 20240922171920 |
| 4 | 2025-03-26 17:59:26 | 2,808,730 | `"67e4407e-2adb9a"` | not read | not read | capture 20250406105506 |
| 5 | 2025-05-20 16:11:36 | 2,926,053 | `"682ca9b8-2ca5e5"` | not read | not read | capture 20250524001005 |
| 6 | 2026-03-16 18:33:54 | 3,092,416 | `"69b84d12-2f2fc0"` | 20260315 to 20260910, 580 rows, 180 dates | 16, 228, 3,233 | capture 20260325002641, body read |
| 7 | 2026-05-14 19:59:33 | 5,524,371 | `"6a0629a5-544b93"` | 20260513 to 20261108, 1,300 rows, 180 dates | 16, 230, 5,145 | capture 20260525025342, body read |
| 8 | 2026-07-31 00:10:10 | 3,080,193 | `"6a6be7e2-2f0001"` | 20260729 to 20270124, 619 rows, 180 dates | 17, 231, 3,469 | capture 20260801012305, body read |
| 9 | 2026-09-17 17:55:35 | 6,380,384 | `"6aac2997-615b60"` | 20260915 to 20270313, 1,816 rows, 180 dates | 17, 230, 6,197 | captures 20261018072718 and 20261022002243, the second's body read |
| 10 | 2026-11-20 21:31:55 | 3,316,038 | not recorded | 20261118 to 20270516 (the endpoints only; dates not counted) | 17, 228, 3,355 | `backend/tests/fixtures/njt_drift_2026-11-22.json:3-14`, read 2026-11-22; the same bytes fetched 2026-11-24 00:06 UTC (ledger:589); no copy held |
| 11 | 2026-11-27 20:33:53 | 3,295,223 | `"6b09e931-3247f7"` | 20261126 to 20270524, 1,617 rows, 180 dates | 16, 227, 3,301 | GET 2026-11-28 09:42:01 UTC; first read 08:35:10 UTC (record:589, :651) |

Each of the five 2026 publications whose body was read (rows 6 to 9 and 11) spans exactly 180
service dates, starting one day (rows 6, 7, 11) or two days (rows 8, 9) before its
Last-Modified date; row 10's endpoints also span 180 days, starting two days before. Trip ids
are exactly 1..N in every body read. The days between consecutive 2026 Last-Modified dates
are 59, 78, 48, 64 and 7. These are known publications only: Wayback captured no day between
2026-10-22 and 2026-11-28, and the captures are too sparse to rule out a publication between
any two rows. What they do bound: row 9 was the file at both 2026-10-18 07:27:18 and 2026-10-22
00:22:43 UTC (`x-archive-orig-date`), so it was not replaced in that interval, if
Last-Modified tracks each upload.

**The public file is not the API's archive, and was not a mirror of it before November.**

| When, or what | The public file | The API's archive | The same? |
| --- | --- | --- | --- |
| 2026-08 | row 8: 619 `calendar_dates` rows, 20260729 to 20270124; 17 routes, `route_type` 2 (14) and 0 (3); 231 stops, ids up to 43599 | the 2026-08-05 probe (`backend/njt_static.py:14-36`): 8,697 rows, 2026-07-28 to 2027-05-01; 12 routes, all `route_type` 113; 172 stops, ids 1..176 | no |
| 2026-10-22 | row 9: through 20270313 | runs 382 to 425 (to 2026-11-02 21:45:18 UTC): 12 routes, 172 stops, through 20270501 | no |
| Stop ids and codes | 105 New York Penn and 107 Newark Penn in rows 6 to 9 and 11, since 2026-03-16, with `stop_code` 95105 and 95107 | took 105 and 107 only at C1 (runs 425 to 426), with `stop_code` NY and NP (`njt-static`: `NY=105 'NEW YORK PENN STATION', NP=107 'NEWARK PENN STATION'`) | the ids from November; the codes never |
| 2026-11-20 | row 10: 17, 228, through 20270516 | runs 465 to 479: 17, 228, through 20270516 | by counts and service end only |
| 2026-11-27 | row 11: 16, 227, through 20270524 | runs 480 and 481: 16, 227, through 20270524 | by counts and service end only |
| `trip_short_name` | no such column in `trips.txt` | carried: the parser reads it (`backend/njt_static.py:385`), and a trip counts as checked only when the schedule gives it one (`backend/feeds/njt.py:812-814`), as 58 of 58 joined did in production at run 480 | no |
| Light-rail trips | 1,914 of 3,301, `route_type` 0 | inferred absent: removing them reproduces production's 164 stops and `/api/njt-routes` value for value (2.1) | inferred no |

**Last-Modified is a bound, not a publish time, so neither lag between the two is measured.**
A Last-Modified header gives the latest write before the fetch, not the first moment the file
carried that publication. Row 11's was first read at 2026-11-28 08:35:10 UTC; row 10's on
2026-11-22. Set beside the API: run 465's line, stamped 2026-11-20 07:26:48 UTC, already read
20270516, 14 h 5 min 7 s before row 10's Last-Modified (21:31:55 UTC), so either the two
channels publish at different times, or a later upload or a later publication with the same
counts and service end refreshed the header; nothing read here tells which. On 2026-11-27 the
trains contradicted production's schedule by 20:13:00 UTC at the latest (record:589, :647), 20 min 53 s before row 11's Last-Modified; whether the
public file first changed before or after the realtime feed moved is not measured. **The first
incident has no public-file record at all**: no capture or read exists between row 9 and row
10, and the public file's ids could not have shown it, since they were already 105 and 107.

### 2.3 Run 445's shape, and 2026-11-27's bounds

Run 445 is the one run in the record that named pairs: trips to which NJ Transit's realtime
feed gave a different train number from the one in the schedule that same run had just
downloaded. (Runs 434 and 441 printed counts of 7 and 1, of a kind their lines do not name,
and the counts of runs 452 and 455 held no mismatch, below.) Run 445 (databaseId
42889072568, scheduled, attempt 1, created 2026-11-10 19:49:15 UTC, on `4489202`), its two
NJ Transit lines verbatim from its log:

```
2026-11-10T19:49:48.2472094Z PASS  njt-static: 16 routes, 229 stops, NY=105 'NEW YORK PENN STATION', NP=107 'NEWARK PENN STATION', service through 20270503
2026-11-10T19:49:48.2475033Z WARN  njt-realtime: 41 entity.id/trip_short_name mismatches (probe: 0 of 745): 0421/6431 on trip 2152, 0423/6437 on trip 2153, 0426/0400 on trip 2069, 0428/0430 on trip 2070, 0877/6621 on trip 1974, 36 more not named
```

Its summary read `0 FAIL, 3 WARN, 22 checks total`, and its production lines carried no NJ
Transit count.

**Five pairs, and a count of 41 of three kinds.** Each pair is `entity.id/trip_short_name on
trip trip_id`: `0421/6431 on trip 2152` says the realtime feed calls trip 2152 train 0421 and
the schedule run 445 downloaded calls it train 6431. The five named trip ids include two
adjacent pairs (2152 and 2153, 2069 and 2070). The 41 is `len(warnings)`
(`4489202:backend/scripts/contract_monitor.py:1481`), every identity warning the decoder
raised, of all three kinds: a number mismatch, raised only where the trip joined
(`4489202:backend/feeds/njt.py:582`), a trip with no identity (`:588`) and a repeated identity
(`:611`). The five are the first warnings that parse as a mismatch, and "36 more not named" is
41 less 5, mismatches past the cap and warnings of the other kinds alike
(`4489202:backend/scripts/contract_monitor.py:1300-1319`). So run 445 shows at least 5 number
mismatches and at most 41. That a count of that code is not all mismatches is on record: the
monitor's own docstring says runs 452 and 455 printed `"3"` and `"1 entity.id/trip_short_name
mismatches"` "for warnings that were none of them a mismatch"
(`backend/scripts/contract_monitor.py:1319-1322`). No denominator was printed: how many trip
updates joined or could be checked is not in the log.
`(probe: 0 of 745)` is a literal of the format string, the 2026-08-05 baseline, not a count
from that run.

**When the two reads happened.** The log stamps neither. Every check line of run 445 was
written within 1.174 ms, from 19:49:48.2468682 to the summary, because the monitor takes `now`
once, runs every check inside `run_all`, and only then writes the lines
(`4489202:backend/scripts/contract_monitor.py:4074-4078`; the same at `16d1c19`,
`backend/scripts/contract_monitor.py:4337`, `:4339`, `:4341`). Inside `run_all` the schedule
download comes first and the realtime decode after it
(`4489202:backend/scripts/contract_monitor.py:4006`, `:4032`; at `16d1c19`, `:4261`, `:4293`).
The monitor step opened at 19:49:29.1337651, so both reads lie in 19.1131031 s, in that order, how
far apart not logged. A step's opening stamp precedes every read in it and its first printed
line follows every read, so each bound below lies on the safe side of the read it stands for.

| Bound on 2026-11-10 | UTC (Eastern) | From |
| --- | --- | --- |
| Realtime's ids moved, at the latest | before 19:49:48.2468682 (14:49:48) | run 445's realtime read, before its first printed line |
| Realtime's ids moved, at the earliest | after 2026-11-09 22:28:02.8353449 (17:28:02) | run 442 (databaseId 42712092087) at its step opening: 108 trip updates in service and no identity warning of any kind, which on `590054a` would have made the line a WARN |
| The same, if run 444 is a witness | after 2026-11-10 07:27:18.5692700 (02:27:18) | run 444 (42775373334) at its step opening: 7 trip updates, closed, no warning; how many could be checked was not printed |
| The API's schedule moved, at the earliest | after 19:49:29.1337651 (14:49:29) | run 445's step opening: its download still read 16, 229, 20270503 |
| The API's schedule moved, at the latest | before 2026-11-11 06:38:51.3086373 (01:38:51) | run 446's (42973821279) first printed line; its `njt-static` line, stamped 06:38:51.3092359, printed 17, 228, 20270507, and its realtime agreed |

From these, by arithmetic over the stamps: the API's change lies in a window under 10 h 49 min
22.18 s; the realtime move in one under 21 h 21 min 45.42 s, or under 12 h 22 min 29.68 s if run
444 counts; the longest lead of realtime over the API consistent with the logs is under 32 h 10
min 48.48 s, or under 23 h 11 min 32.74 s with run 444. **The shortest lead is not positive.**
Run 445 downloaded first and read realtime after, within 19.1131031 s, so had both moved together,
or the API less than 19.1131031 s before the feed, inside those seconds, run 445 would have printed
what it printed and run 446 what it printed. A lead of zero is not excluded. The ledger's
"most likely the realtime feed moved before the schedule endpoint did, so a fresh schedule can
be behind too, for some hours" (ledger:589) is an inference from one
run landing in the window, not a measurement. That run is also why `SCHEDULE_BEHIND_HOLD_S`
exists (`backend/feeds/njt.py:602-605`), and its 600 s is "the band the operator's other codes
use" (`:605-606`). From run 446 on the pairs are gone: every `njt-realtime`
from 446 to 450 is a PASS, run 447's on 76 trip updates in service. The download changed once
more in that stretch, C4 (run 448's step opening 2026-11-12 07:21:12.26 UTC to run 449's first
line 20:03:04.69 UTC, 20270507 to 20270509), and run 449, in service with 79 trip updates,
printed no pairs. What production held in those days, and what it implies, is 1.1.4's.

**2026-11-27: the two moves, with no run between them.**

| Run (databaseId, created UTC) | `njt-static` | `njt-realtime` | `production:njt-schedule` |
| --- | --- | --- | --- |
| 477 (45783913934, 2026-11-26 08:31:39) | 17 routes, 228 stops, through 20270516 | PASS, 21 trip updates, closed | PASS, 0 of 0 checked, too few to judge |
| 478 (45899743040, 2026-11-26 21:40:26) | 17, 228, 20270516 | PASS, 64, in service | PASS, 0 of 43 checked (43 joined) |
| 479 (45967989070, 2026-11-27 08:44:18) | 17, 228, 20270516 | PASS, 6, closed | PASS, 0 of 2 checked (2 joined), too few to judge |
| 480 (46070185338, 2026-11-27 21:25:13) | **16, 227, 20270524** | PASS, 66, in service | **FAIL**, 44 of 58 checked (58 joined); "0 of 61 against the schedule this run downloaded" |
| 481 (46123612408, 2026-11-28 07:58:21) | 16, 227, 20270524 | PASS, 12, closed | **FAIL**, 7 of 8 checked (8 joined); "0 of 8 against the schedule this run downloaded" |

All five are scheduled first attempts on `018e82d`, read from their logs; runs 480 and 481 match the republication record verbatim (record:680, :691). What they bound:

- **The realtime feed's trip ids** had moved by 2026-11-27 20:13:00 UTC (15:13:00 Eastern) at
  the latest, since `/healthz` raised `njt-schedule-behind` at Claude's read at 20:23:00 UTC
  (15:23:00 Eastern) and raises it only after the rule has held for 600 s (record:589, :647, :648). They had not moved at run 478's read
  (production 0 of 43 checked, its own decode clean), whose step opened 2026-11-26
  21:40:50.3029436 UTC: a window of 22 h 32 min 9.70 s.
- **The API's schedule** had moved by run 480's first printed line (21:25:44.52 UTC) and had not
  at run 479's step opening (08:44:33.63 UTC), whose download was still the publication
  production held (record:646; Amended 2026-11-29, merged record: it "had the counts and service end of the publication production held", "though nothing hashed either", merged:646, `a0dd642`): a window under 12 h 41 min
  10.89 s.
- **By run 480 the two agreed**: 0 of 61 trips contradicted the schedule that run downloaded,
  and 0 of 8 at run 481. No run landed between the two moves, so no run printed run 445's
  shape that day.
- **Which led is not known.** The bounds allow the API first by up to 11 h 28 min 26.37 s (run
  479's step opening to 20:13:00) or the realtime feed first by up to 23 h 44 min 54.22 s (run
  478's step opening to run 480's first line). A lead of zero is not excluded on this day
  either.
- **Run 479, a conditional witness.** Its production read checked 2 trips of 2 joined and
  found 0 contradicting the held schedule, and its own decode passed on 6 trip updates, closed.
  If those reads would have shown a move, the realtime feed moved after 08:44:33.63 UTC, the
  longest realtime lead shrinks to 12 h 41 min 10.89 s, and the API's possible lead is
  unchanged. Nothing measured here says whether 2 checked trips would have shown it, so the
  witness is stated, not counted.
- **The riders' window** is 1.1.3's: at most 34 h 20 min 0.37 s from run 478's step opening (21:40:50.30 UTC) to the promotion's `last_promoted_at` of 08:00:50.670 UTC (34 h 19 min 41 s by the record, counted from run 478's printed line, record:666; Amended 2026-11-29, merged record: "at most about 34 h 20 min (34 h 19 min 41 s counted from the lines' stamp)", merged:668, `a0dd642`, whose message counts it "from the step's start", as this bullet does), and 23 h 16 min 17.04 s if run 479 counts.
- **The public file** read Last-Modified 2026-11-27 20:33:53 UTC, 20 min 53 s after 20:13:00:
  a bound on its latest write before 2026-11-28 08:35:10 UTC, not its first (2.2).

**What the two days bound together**, from the logs above:

| | 2026-11-10 | 2026-11-27 |
| --- | --- | --- |
| The API's change lies in | a window under 10 h 49 min 22.18 s | a window under 12 h 41 min 10.89 s |
| The realtime move lies in | a window under 21 h 21 min 45.42 s (12 h 22 min 29.68 s with run 444) | a window of 22 h 32 min 9.70 s (11 h 28 min 26.37 s with run 479) |
| Longest realtime lead consistent with the logs | under 32 h 10 min 48.48 s (23 h 11 min 32.74 s with run 444) | 23 h 44 min 54.22 s (12 h 41 min 10.89 s with run 479) |
| Longest API lead consistent with the logs | under 19.12 s (run 445's step, 19.1131031 s) | 11 h 28 min 26.37 s |
| A lead of zero | not excluded | not excluded |
| A run that read realtime contradicting its own fresh download | run 445: at least 5 and at most 41 mismatches, no denominator | none |

### 2.4 What a swap must cover

A refresh replaces, in a running process, what a cold start builds once. This subsection lists
what that is, per archive: every structure built from it, the code that builds it, where it is
assigned, who reads it, and what each reader takes together. It was measured for this design on
2026-11-28 by three inventories (NJ Transit; the subway and the bus index; the railroads, PATH,
the ferry and AirTrain), each followed by a second pass that re-derived its numbers with scripts
of its own. The instruments: a whole-word grep of every `app.state` attribute across `backend/`
and `frontend/`, tests included; an AST pass listing every `await` and every `app.state` read per
function; and the real warmups run offline on this machine (CPython 3.12.13, macOS), with the
download replaced by a local copy of the public archive, a 1 ms heartbeat or an event-loop
iteration counter on the loop, and every `app.state` write stamped. Scripts are named below by
file name; they and their outputs are kept in the design's measurement archive
(`2026-11-28-static-refresh-design/`, one folder per item and one per verification), outside the
repository. Nothing here ran on production's hardware. Production was read only through
read-only GETs, and at every read on 2026-11-28 its static payloads equalled the payloads the
app's own code builds from that day's public archives: `/api/subway-stops` (496) and
`/api/subway-routes` (24) between 09:43:38 and 09:46:55 UTC and again at 10:15:36 to 10:15:37 UTC; `/api/railroad-stops` (241),
`/api/railroad-routes` (18), `/api/path-stops` (13), `/api/ferry-stops` (50) and
`/api/ferry-routes` (7) at 09:58:32 UTC, through the real route handlers and response models; and
`/api/njt-stops` (164) and `/api/njt-routes` (13 routes, 18 polylines, 1,595 points) at 09:47:02
and 10:17:26 UTC, against a rail-only projection of NJ Transit's public `rail_data.zip`
(`Last-Modified: Fri, 27 Nov 2026 20:33:53 GMT`, 3,295,223 bytes, sha256 `11ba8a68...9869`), its
1,914 light-rail trips on routes 4, 12 and 16 removed. That production's token archive lacks
those trips is an inference from served counts: the monitor prints no trip count, and runs 480
(databaseId 46070185338, created 2026-11-27 21:25:13 UTC) and 481 (46123612408, created
2026-11-28 07:58:21 UTC) printed `16 routes, 227 stops`, the public file's figures.

What each structure costs in memory, by which instrument, is 2.1's; this subsection names which
structures have no reader at all.

#### 2.4.1 NJ Transit (`data/gtfs_static/gtfs_njt.zip`, downloaded through the token)

Counts are the public archive's, then the rail-only projection's, which is production's served
form (`measure_njt_structures.py`, re-derived by `verify_m4a.py`).

| Structure | Built by | Assigned at | Read by | Read together with |
| --- | --- | --- | --- | --- |
| `njt_static`: the whole parse, 6 tables (227 stops, 16 routes, 3,301 / 1,387 trips, 1,476 / 1,387 shapes, stop_times, calendar_dates) | `_parse_zip` inline (`backend/njt_static.py:1301`) | `backend/warmups.py:442` (initial `{}` at `backend/main.py:263`) | **no production reader**: tests only (`backend/tests/test_api.py:5609`, `:5852`) | nothing |
| `njt_stops`: served stations, 227 / 164; its values are the same dict objects as `njt_static["stops"]` | `served_stops` (`backend/njt_static.py:869`) | `backend/warmups.py:455` | the poll (`backend/pollers.py:1122`); the decoder's call filter (`backend/feeds/njt.py:249`), placement, and the own last stop's name of a refuted or unjoined train (`:702`, `:727`); `/api/njt-stops` (`backend/routes/njt.py:79`); `/api/njt-arrivals` gate and `stop_name` (`:179` to `:181`, `:188`) | in the poll, `njt_trips` and `njt_lines`; in `/api/njt-stops`, `njt_station_routes` and the status |
| `njt_trips`: trip_id to route, headsign, number; 3,301 / 1,387 | `build_njt_trip_index` (`backend/njt_static.py:918`) | `backend/warmups.py:469` | the poll (`backend/pollers.py:1123`); the decoder's join (`backend/feeds/njt.py:812`), which yields `joined`, `checked` and `number_mismatches` | the poll's set |
| `njt_lines`: route_id to rider-facing name; 16 | `build_njt_line_names` (`backend/njt_static.py:1152`) | `backend/warmups.py:470` | the poll (`backend/pollers.py:1124`); the decoder's fallback headsign (`backend/feeds/njt.py:729`) | the poll's set |
| `njt_station_routes`: stop_id to route ids; 227 | `derive_njt_stop_routes` (`backend/njt_static.py:844`) | `backend/warmups.py:448` to `:449` | `/api/njt-stops` (`backend/routes/njt.py:80`) | `njt_stops` |
| `njt_routes`: 16 routes, 22 polylines / 13, 18, 1,595 points | `build_njt_route_shapes` (`backend/njt_static.py:1159`) | `backend/warmups.py:463` to `:465` | `/api/njt-routes` (`backend/routes/njt.py:124`) | the status |
| `njt_stop_schedule`: 227 stops, 44,102 / 17,461 calls | `build_njt_stop_schedule` (`backend/njt_static.py:945`) | `backend/warmups.py:471` to `:473` | **no production reader**: tests only | nothing |
| `njt_static_status` | `_set_static_status` | `ready` at `backend/warmups.py:474` | the poll gate, before its await (`backend/pollers.py:1095`); both static routes (`backend/routes/njt.py:76`, `:121`); `/api/status` (`backend/routes/status.py:195`); `/healthz` (`:739`) | each reader's own set |
| `static_shared._ARCHIVE_STATUS["njt"]`, a module global (`backend/static_shared.py:440`) | `_record` inside `staged_fetch` | at the promotion (`backend/static_shared.py:693`), several awaits before the block | `/api/status` `static_archives.njt` (`backend/routes/status.py:224`) | nothing |
| The archive file | `staged_fetch`'s rename (`backend/static_shared.py:683`) | on disk | the two cached checks in worker threads (`backend/njt_static.py:1269`, `:1274`), then the inline parse (`:1301`) | not app state |

The poll reads `njt_stops`, `njt_trips` and `njt_lines`, and no other static structure
(`backend/pollers.py:1122` to `:1124`). The ledger's "stations, routes, trips and lines are read
together by every poll" (ledger:691-692) names
one more than the poll reads: `njt_routes` and `njt_station_routes` are read only by the two
static endpoints. The decoder keeps no module-level cache: each decode builds its keys, trains
and arrivals afresh (`backend/feeds/njt.py:928` to `:935`). `njt_static_task` is read at shutdown
(`backend/main.py:374`, `:385`).

**The block assigns in one step on success.** `backend/warmups.py:442` to `:475` holds no
`await`. With a stand-in loader, all 8 assignments carried the same heartbeat count, 38; with the
real `load_njt_static` over a cached public archive, 0 of 395 ticks of a 1 ms watcher saw a mixed
set of the 8 fields, and the task ended done with result `None` and status `ready`
(`verify_m4a.py` part D). 2.4.9 gives the case where it is not atomic.

#### 2.4.2 Subway (`data/gtfs_static/gtfs_subway.zip`)

Counts from the cached arm of the real `warmups._warm_subway_static` over the publication of
2026-10-28 (`Last-Modified: Wed, 28 Oct 2026 16:39:52 GMT`, 5,606,305 bytes, `feed_version`
`20261028-fall-2026-pick-with-long-term-supplements`), by `runtime_measure.py`, re-derived by
`raw_counts.py` (no app code) and `verify_runtime.py`.

| Structure | Built by | Assigned at | Read by | Read together with |
| --- | --- | --- | --- | --- |
| `subway_stops`: 1,488 (496 parents, 992 platforms) | `load_subway_stops` (`backend/static_data.py:382-436`), on the loop; the promotion happens inside it | `backend/warmups.py:193` | the poll (`backend/pollers.py:586`, gate `:587`, passed at `:610`); the decoder's membership and lookups (`backend/feeds/subway.py:219`, `:254`, `:288`, `:297`), copied into each train's coordinates, `stop_name` and previous stop | alone: the poll reads no other static structure |
| `subway_routes`: 24 routes, 35 polylines, 22,458 points | `load_subway_route_shapes`, in a thread (`backend/warmups.py:180`) | `:194` | `/api/subway-routes` (`backend/routes/subway.py:45`); `/healthz`'s `subway-lines-degraded` (`backend/routes/status.py:823`) | the status |
| `subway_stations`: 496 | `load_subway_stations`, inline (`backend/warmups.py:181`) | `:195` | `/api/subway-stops` (`backend/routes/subway.py:57`); the arrivals gate (`:88`) | the two below and the status |
| `subway_station_routes`: 496, every one with a route | `load_subway_station_routes`, in a thread (`backend/warmups.py:186`) | `:196` | `/api/subway-stops` (`backend/routes/subway.py:58`); a board's expected groups (`:97`); `/api/status` and `/healthz` through `_unmapped_subway_routes` on every call (`backend/routes/status.py:469-472`) | as above |
| `subway_station_complexes`: 496 to 444 complexes, 35 of two or more | `load_subway_station_complexes`, inline (`backend/warmups.py:189`) | `:197` | `/api/subway-stops` (`backend/routes/subway.py:59`) | as above |
| `subway_static_status` | `_set_static_status` | `ready` at `backend/warmups.py:198` | routes, `/api/status`, `/healthz` (`subway-static-failed`, `backend/routes/status.py:813`) | |
| The file, by module path `static_data.SUBWAY_GTFS_ZIP` (`backend/static_data.py:33-34`) | `staged_fetch`'s rename | on disk | every loader, with no path parameter (`backend/static_data.py:378`, `:449`, `:513`, `:667`, `:771`); `/api/status` stats its mtime on every request (`backend/routes/status.py:131-135`) | not app state |
| `_ARCHIVE_STATUS["subway"]` | `_record` | `backend/static_shared.py:693` | `/api/status` | |

The builds are separated by awaits (`backend/warmups.py:173`, `:180`, `:186`), each reopening the
file at the module path, so the five structures agree only while that path is unchanged for the
attempt; the assignment is one step: all six writes ran in one event-loop iteration (iteration 12
cold, 23 cached, `verify_runtime.py` counting `BaseEventLoop._run_once`). The app reads no
calendar, no `feed_info`, no `routes.txt` and no `agency.txt` from this archive (a grep of
`backend/static_data.py`). Two loaders are lenient and are assigned under `ready` when they fail:
`load_subway_stations` returns `{}` (`backend/static_data.py:453-455`) and
`load_subway_route_shapes` returns `[]` (`:543-545`). An empty `subway_routes` raises
`subway-lines-degraded`; an empty `subway_stations` raises no code.

#### 2.4.3 The bus route index (six borough archives)

| Structure | Built by | Written | Read by |
| --- | --- | --- | --- |
| `bus_static._status`, a module global | `ensure_index` | inside it | `/api/bus-route` before its await (`backend/routes/buses.py:28`); `/api/status`; `/healthz` (`bus-route-index-failed`) |
| `bus_static._partial`, a module global | `_build_index_sync` | **from the worker thread** (`backend/bus_static.py:250-251`) | `/api/bus-route` after its await (`backend/routes/buses.py:41`); `/api/status` |
| One file per route, `DATA_DIR/cache/bus_routes/<route>.json`: 345 files of 5,462,783 bytes in one build, counted for this design on 2026-11-28 over the six public borough archives | `_process_zip`, in a thread (`backend/bus_static.py:300`) | **one file at a time**, each atomically (`backend/bus_static.py:169-176`) | one file per request, in a thread (`backend/routes/buses.py:39`) |
| `_manifest.json`, 2,260 bytes in that build | `_build_index_sync` | last | `ensure_index` at start only; no request reads it |

The module keeps nothing in memory but its two flags (`backend/bus_static.py:7-9`). A build
sweeps only `*.part` files (`backend/bus_static.py:225-226`) and no request consults the
manifest, so a route a newer publication drops keeps its old file until the disk is wiped, which
on Railway is each deploy (`backend/bus_static.py:41-42`). The 503 for a failed index reads
"restart the server to retry" (`backend/routes/buses.py:37`).

#### 2.4.4 LIRR and Metro-North, PATH, the ferry and AirTrain

Counts from `measure_structures.py` over the public archives downloaded for this design at 09:42:43
to 09:42:45 UTC
(LIRR `Last-Modified: Wed, 25 Nov 2026 22:10:39 GMT`; Metro-North `Thu, 26 Nov 2026 17:30:32 GMT`;
PATH `Fri, 06 Jun 2025 17:54:51 GMT`; ferry `Fri, 27 Nov 2026 06:25:01 GMT`), re-derived by
`verify_m4c.py` over fresh downloads with the same sha256.

| Archive | Structure | Built by | Assigned at | Read by |
| --- | --- | --- | --- | --- |
| LIRR and Metro-North (two archives, one warmup, one status) | `railroad_static`: system to the whole parse | `load_railroad_static`, both systems under one `gather` (`backend/railroad_static.py:593`) | `backend/warmups.py:249` | **no reader in app code** |
| | `railroad_stops`: LIRR 127, Metro-North 114; the same objects as `railroad_static[s]["stops"]` | the comprehension at `backend/warmups.py:252-254` | `:252` | the poll (`backend/pollers.py:727`), both passes of the decode (`backend/feeds/railroad.py:1320`, `:1352`); `/api/railroad-stops` (`backend/routes/railroad.py:107`); the arrivals gate and `stop_name` (`:151`) |
| | `railroad_routes`: LIRR 12, Metro-North 6 | `build_railroad_route_shapes`, between the assignments | `backend/warmups.py:255-262` | `/api/railroad-routes` (`backend/routes/railroad.py:81`) |
| | `railroad_station_routes` | `derive_railroad_stop_routes` | `backend/warmups.py:266-273` | `/api/railroad-stops` (`backend/routes/railroad.py:108`) |
| | `railroad_static_status`, one flag for both systems | `_set_static_status` | `backend/warmups.py:274` | the two static routes; `/api/status`; the monitor's `production:statics` |
| PATH | `path_static`: the whole parse | `load_path_static` | `backend/warmups.py:308` | **no reader in app code** |
| | `path_stops`: 13 parent stations; the same object as `path_static["stops"]` | the parse | `:309` | the poll's gate and argument (`backend/pollers.py:873-874`, `:889`), the decode (`backend/feeds/path.py:231`); `/api/path-stops` (`backend/routes/path.py:42`); the arrivals gate and name (`:114`) |
| | `path_routes`: 7 routes, 14 polylines | `build_path_route_shapes` | `:310-312` | `/api/path-routes` (`backend/routes/path.py:70`) |
| | `path_station_order`: 14 keys, lists of 2 to 9 stations | `build_path_station_order` | `:317-319` | the poll, **after** its await (`backend/pollers.py:933`), into the identity matcher |
| | `path_station_routes`, `path_static_status` | `derive_path_station_routes`; `_set_static_status` | `:323-325`; `:326` | `/api/path-stops` (`backend/routes/path.py:43`); routes, status, monitor |
| NYC Ferry | `ferry_static`: 50 stops, 485 trips, 7 routes | `load_ferry_static` | `backend/warmups.py:360` | the poll (`backend/pollers.py:993`): `trips` and `routes` taken at `backend/feeds/ferry.py:406-407` and joined per boat (`:179`) and per trip update (`:263`) on every poll |
| | `ferry_stops` (50; the same object as `ferry_static["stops"]`), `ferry_routes` (7), `ferry_station_routes` | the parse; `build_ferry_route_shapes`; `derive_ferry_stop_routes` | `:361`; `:362-364`; `:369-371` | `/api/ferry-stops` (`backend/routes/ferry.py:42`, `:43`); `/api/ferry-routes` (`:70`); the arrivals gate (`:109`) |
| | `ferry_static_status` | `_set_static_status` | `:372` | the poll gate (`backend/pollers.py:978`) |
| AirTrain | `airtrain`: 10 stations, 3 routes, from the committed `data/airtrain_jfk.json` | `airtrain_static.load_airtrain` | `backend/main.py:295`, synchronously in `lifespan`; no status, no task | `/api/airtrain` (`backend/routes/airtrain.py:23`); it changes only with a deploy |
| Every downloaded archive | `_ARCHIVE_STATUS["railroad_LIRR"]`, `["railroad_MNR"]`, `["path"]`, `["ferry"]` | `_record` | at each promotion, before the parse (`backend/static_shared.py:693`) | `/api/status` |

Each warmup's success path assigns in one step: every assignment of a group landed on one
event-loop tick (ferry tick 46, PATH tick 800, railroad tick 1617, `verify_m4c.py` with a ticker
coroutine). Only on the success path does no `await` fall between a load and its
assignments: `backend/warmups.py:242`, `:301` and `:353` each hold `attempt = await _fail_and_wait(...)` on the
empty-result branch, which continues before any assignment.

No railroad, PATH or ferry loader or decoder parses a calendar; AirTrain's fixture records its own
caveat, "GTFS calendar end_date 20211231; used as GEOMETRY and STATION + HEADWAY REFERENCE only"
(`data/airtrain_jfk.json`, its `_provenance` block, dropped at load).

**Tables in the source that were derived from an archive by hand.** A swap does not change them.

| Table | Where | What it states about an archive |
| --- | --- | --- |
| `SUBWAY_ROUTE_GROUPS`, 30 rows over 8 groups | `backend/feeds/subway.py:72-103` | which feed carries a route, written from a capture |
| `SUBWAY_ROUTES_ABSENT_FROM_ARCHIVE = frozenset({"SS"})` | `backend/feeds/subway.py:107` | a fact about `routes.txt`, which the app never reads |
| `_RAILROAD_DIRECTION = {0: "Outbound", 1: "Inbound"}` | `backend/feeds/railroad.py:747` | the agency's `direction_id` semantics; it keys the arrivals buckets |
| `_NYC_ANCHOR_LAT, _NYC_ANCHOR_LON = 40.752998, -73.977056` | `backend/feeds/railroad.py:755` | Metro-North stop 1's coordinates, equal today to the `stops.txt` row "Grand Central"; it drives direction inference |
| `_PATH_DIRECTION` | `backend/feeds/path.py:45-50` | "verified against static trips.txt across all 7 routes" |
| `RAIL_BRANCH_CODES`, 13 LIRR and 6 Metro-North names | `frontend/helpers.js:3043-3070` | keyed by the route NAMES `/api/railroad-routes` serves |
| The station id patterns | `backend/routes/railroad.py:29`, `backend/routes/path.py:27`, `backend/routes/ferry.py:28` | the id shape; 0 of 241, 0 of 13 and 0 of 50 of today's ids fail them |

#### 2.4.5 Readers that hold a reference across an await

Every static request handler reads its set in one synchronous stretch: no handler in
`backend/routes/subway.py`, `railroad.py`, `path.py`, `ferry.py`, `njt.py`, `airtrain.py` or
`status.py` contains an `await` (a grep counts 0 in each of those seven files at `16d1c19`; the AST
pass and both verifications agree). The pollers are where a swap would land mid-read. Each poll runs under `REFRESH_DEADLINE_S` = 45 s
(`backend/pollers.py:108`), one cycle every `POLL_INTERVAL_S` = 20 s (`:70`).

| Reader | Static taken before the await | The await | Used after it |
| --- | --- | --- | --- |
| NJ Transit poll, `_refresh_njt` | `njt_stops`, `njt_trips`, `njt_lines` as arguments (`backend/pollers.py:1122-1124`) | `await sender(NJT_TU_URL, {})` (`backend/feeds/njt.py:1067`), inside which `njt_post` awaits the token, the POST, and possibly a re-mint and a second POST (`backend/njt_auth.py:1432`, `:1455`) | the decode (`backend/feeds/njt.py:1068`); its products are written with no await between them: `njt_feed_health` (`backend/pollers.py:1191`), `njt_behind_run` (`:1203`), `feed_cache["njt"]` (`:1206`), `njt_arrivals` (`:1229`) |
| Subway poll, `_refresh_subways` | `subway_stops` (`backend/pollers.py:586`) | the only await of the poll, `:610`, reaching the `gather` (`backend/feeds/subway.py:481`) | the decode with the same reference (`backend/feeds/subway.py:494`, then `:219`, `:254`, `:288`, `:297`) |
| Railroad poll | `railroad_stops`, read once (`backend/pollers.py:727`) | the `gather` (`backend/feeds/railroad.py:1304`) | both passes (`:1320`, `:1352`): one generation per poll |
| PATH poll | `path_stops` (`backend/pollers.py:873`) | `client.get` (`backend/feeds/path.py:229`) | the decode with the held stops (`:231`); `path_station_order` is read **fresh** after the await (`backend/pollers.py:933`), so a swap during the fetch would decode against one generation and match against the next |
| Ferry poll | `ferry_static` (`backend/pollers.py:993`), its `trips` and `routes` (`backend/feeds/ferry.py:406-407`) | the `TaskGroup` (`:428-432`) | the decode (`:464-469`): one generation |
| `/api/bus-route/{id}` | `bus_static.status()` (`backend/routes/buses.py:28`) | the threaded file read (`:39`) | `bus_static.is_partial()` (`:41`): the two flags straddle the await |
| The subway warmup's own attempt | `stops` after `backend/warmups.py:173` | `:180`, `:186` | `stops` across both, `routes` and `stations` across `:186` |

#### 2.4.6 The mix, measured on the real poll

The real `pollers._refresh_njt` ran on an app warmed by the real warmup with generation A, the
committed `backend/tests/fixtures/njt_gtfs` (the 2026-09-01 trim: 164 served stations, 131
trips), and its capture `njt_tu.pb` decoded at its own clock 1788302206 (2026-09-01 22:36:46 UTC).
The poll was held where `fetch_njt_trains` awaits the network; a second real warmup assigned
generation B, the public `rail_data.zip` above (227 served stations); the poll was released.
Measured by `measure_njt_structures.py` part 3, re-derived count for count by `verify_m4a.py`
part E, which gated `njt_auth.njt_post` itself so the poll waited at
`backend/feeds/njt.py:1067`'s own await.

| Measure | Value |
| --- | --- |
| The poll's `stops`, `trips` and `lines` were generation A's objects | true, true, true |
| `app.state.njt_stops` after the poll | generation B's (227 stations) |
| `njt_arrivals` keys the poll wrote | 164, all generation A's ids |
| Of those, ids generation B also has | 144 |
| Of the 144, ids that name another station in generation B | **100** (44 name the same station in both); id 1, rows built for Aberdeen-Matawan, served beside B's "30th St. PHL."; id 8, Atco beside Asbury Park |
| `get_njt_arrivals` over the 164 keys | 144 answered with generation B's `stop_name` over generation A's rows; 20 refused 404, though their rows are in the index |
| Trains written to `feed_cache["njt"]` | 68; 60 carry a `stop_id` generation B has, and 50 of those a `stop_name` that is not B's name at that id |
| `njt_feed_health` published after the swap | joined 86, checked 86, `number_mismatches` 0: the decode's counts against A, published beside B |
| `njt_behind_run` | `None` |

The two generations are real publications 87 days apart, set together to make the mix visible;
they are not a production pair. The trains are consistent with A, whose realtime this is: the
mismatch is with the generation then served. The 2026-11-03 incident is the production shape of
the same mix (stop ids reassigned, Penn 109 to 105, `backend/routes/njt.py:161-164`).

#### 2.4.7 Live state keyed by static ids

Nothing resets any of this on an assignment of the static fields today; each lives until the next
successful poll writes it, or longer where the table says so. Writers re-read at `16d1c19` by the
verification: `njt_feed_health` only at `backend/pollers.py:1085`, `:1191` and the degrader's
`setattr` (`:217`); `njt_behind_run` only at `:1203`; `njt_arrivals` only at `:1229` and the prune
(`:452-473`).

| State | Keyed by, or carrying | What clears it today |
| --- | --- | --- |
| `njt_arrivals` | stop ids of the poll's held `njt_stops`; headsigns from the held trips or stop names | the next successful poll, whole; departed rows pruned in place (`backend/pollers.py:452-473`) |
| `feed_cache["njt"]` trains | `stop_id`, `stop_name`, coordinates from the held stops | the next successful poll; a failed poll keeps them |
| `njt_feed_health` | counts of the decode against the held `njt_trips` | the next decode |
| `njt_behind_run` | a `BehindRun`, "The first and the latest decode that schedule_behind held for with no decode in between that said otherwise" (`backend/feeds/njt.py:639-641`), the decodes run against the held `njt_trips` | ends only when a decode can judge (`checked` at least 5, `:609-613`) and fewer than one in four contradict; `/healthz` names it once a decode at least 600 s after the run's first still sees it, since a decode that cannot judge leaves `latest` where it was (`SCHEDULE_BEHIND_HOLD_S`, `:606`; `:659-664`, `:667-669`) |
| Subway trains, and a failed group's trains retained | coordinates and `stop_name` from `subway_stops` | the next decoding poll; a retained group up to `FEED_RETENTION_MAX_S` 600 s (`backend/cache.py:104`) |
| `subway_arrivals`, `subway_arrivals_by_system` | parent station ids filtered by `subway_stops` | replaced on success; retained per failed group up to 600 s |
| `subway_positions`, `railroad_positions` anchors | static stop ids and coordinates | **not the next poll**: `carry_forward_prev` keeps a train's anchor while its next stop is unchanged (`backend/feeds/shared.py:335`) and serves it as `prev_lat` and `prev_lon` (`:345-347`), so an older generation's coordinates survive successful polls until each train's next stop changes; how long that is was not measured |
| `subway_unmapped_routes` | route ids a decoding group served that `SUBWAY_ROUTE_GROUPS` lacks, the feed side (`backend/pollers.py:646-657`); no static table is read to build it | latched for the process; the static side is not stored: `_unmapped_subway_routes` re-derives it from `subway_station_routes` per call (`backend/routes/status.py:469-472`), under a docstring that reads "The index is fixed for the process" (`:462`) |
| `railroad_arrivals` | static stop ids; buckets by `direction_id` or by direction inferred from static coordinates | retained per failed system; departed rows pruned |
| `path_identity` | slots `(route_id, direction, stop_id)` (`backend/feeds/path.py:335-336`); the advance branch needs `path_station_order` | created once per process (`backend/main.py:247`) |
| `path_arrivals`, `path_feed_health["unresolved"]` | static station ids; entities whose stop ids `path_stops` lacks | the next poll |
| `ferry_arrivals` | buckets keyed by the static route's **long name** (`backend/feeds/ferry.py:263-266`), which the page sorts | the next poll |
| `_ARCHIVE_STATUS` | which archive was promoted, when, what it lacks | outlives the app (`backend/static_shared.py:451-453`) |

Not keyed by static: NJ Transit's alert selectors (raw `informed_entity` ids, joined only in the
browser), `TOKEN_CACHE`, and the bus vehicles (route from the realtime feed alone).

#### 2.4.8 The promotion is stamped before the generation is assigned

`last_promoted_at` is `time.time()` at the rename (`backend/static_shared.py:483`, from `:693`),
inside `staged_fetch`, before the load parses and before the warmup's block. Measured:

- **Subway: at least 894.6 ms.** Stamped at the promotion itself, one cold run on this machine
  gave 894.63 ms from the promotion to the first `app.state` write, with 4 event-loop iterations
  between (`verify_runtime.py`). `runtime_measure.py`'s 923.45 ms was measured from the end of
  `load_subway_stops`, and its cached arm promoted nothing. In production the subway file's mtime
  (2026-11-28 08:00:44.220 UTC) preceded its `last_promoted_at` (08:00:57.278 UTC) by 13.058 s,
  read at 09:43:38 and 10:15:36 UTC; the same gap was 0.833 s on this machine. What the 13 s
  were spent on is not measured.
- **LIRR: at least 9.176 s.** Production's stamps read LIRR 08:00:46.056 and Metro-North
  08:00:55.232 UTC (read at 09:58:32 and 10:25:32 UTC). Metro-North's stamp is written inside its
  own `_load_one`, before its parse, and the railroad warmup assigns both systems only after the
  `gather` returns (`backend/railroad_static.py:593`), so LIRR's structures went live no earlier
  than 9.176 s after LIRR's stamp.
- **Railway reads success before then.** Deployment record 7988955096 reads `success` at
  08:00:51 and 08:00:54 UTC (`gh api .../deployments/7988955096/statuses`; record:658), before Metro-North's stamp.
- **When a later step raises.** The subway's other loaders run after the promotion, so a raise
  there leaves the new file on disk and the old structures in memory. On the parse-class arm of
  `load_subway_station_routes` and `load_subway_station_complexes` (`backend/static_data.py:667`,
  `:771`, under `_discarding_an_unreadable_cache`, `:291-300`), the file is unlinked:
  `static_subway_gtfs` reads null, `last_promoted_at` stays, and the next attempt downloads again.
  That arm was read from the code, not reproduced. Whether a timed-out attempt's worker thread,
  still reading the module path, can overlap the next attempt's promotion was not reproduced
  either.

#### 2.4.9 The block is atomic only when every builder returns

NJ Transit's builders sit after the warmup's `try` (`backend/warmups.py:415-433` against
`:448-473`), between the assignments. Measured on a second warm over generation B after A, with
one builder made to raise (`measure_njt_structures.py` part 4; `verify_m4a.py` part F with the
real loader):

| Builder raising | Left new | Left old | Status, task |
| --- | --- | --- | --- |
| `build_njt_route_shapes` | `njt_static`, `njt_station_routes`, `njt_stops` | `njt_routes`, `njt_trips`, `njt_lines`, `njt_stop_schedule` | `ready`; task done with `ValueError` |
| `build_njt_trip_index` | `njt_static`, `njt_station_routes`, `njt_stops`, `njt_routes` | `njt_trips`, `njt_lines`, `njt_stop_schedule` | `ready` |

The other NJ Transit builders were not measured. On a cold start the same raise leaves the status
`loading` (F09, audit-2026-09-05.md:431). The railroad, PATH and ferry blocks
have the same shape by code, builders between assignments (`backend/warmups.py:249-273`,
`:308-325`, `:360-371`); no raise there was measured. Of the five warmups in `backend/warmups.py`,
only the subway's assigns values its `try` already built (`:193-198`).

#### 2.4.10 The browser's tables

Every page table is filled once, by the first usable answer of its loader (2.5.1), and never
rebuilt.

| System | Page-held tables | Filled from | Declared and filled at |
| --- | --- | --- | --- |
| NJ Transit | `njtStopCoords`, a `const` Map, never cleared | `/api/njt-stops` | `frontend/systems/njt.js:54`, set per station `:162` |
| NJ Transit | `njtRouteColors`, `njtRoutePaints`, `njtRouteShortNames`, `njtRouteNames`, `njtRouteIndex`, reassigned together from one payload | `/api/njt-routes` | `frontend/systems/njt.js:37-47`, `:82-86` |
| Subway | `routeIndex`; the complex index | `/api/subway-routes`; `/api/subway-stops` | `frontend/systems/subway.js:220`, `:246`; `:506` |
| Railroads | `railroadRouteIndex`, `railroadRouteNames`, `railroadRouteColors` | `/api/railroad-routes` | `frontend/systems/railroad.js:7`, `:10`, `:24`, set `:52` |
| PATH | `pathRouteColors`, `pathRouteNames`, `pathRouteIndex` | `/api/path-routes` | `frontend/systems/path.js:9`, `:10`, `:17` |
| Ferry | `ferryRouteColors`, `ferryRouteNames` | `/api/ferry-routes` | `frontend/systems/ferry.js:13`, `:14` |
| Every station system | `stationRegistry`, **append-only**; one arrivals URL per station, built once from its id | each `*-stops` payload | `frontend/systems/shared.js:2808`, push at `:2816`; `frontend/systems/njt.js:166` |

The live records (`njtTrainRecords`, `frontend/systems/njt.js:445`; `railroads`,
`frontend/systems/railroad.js:514`; `pathTrainRecords`, `frontend/systems/path.js:265`;
`ferryBoatRecords`, `frontend/systems/ferry.js:269`) are keyed by realtime ids and glide along the
page-held geometry and coordinates. One path reads past the HTTP cache: `fetchRoutesPayload`
(`frontend/systems/shared.js:2156`) reads a routes payload once more with `cache: "reload"` when
no entry carries the field the caller needs (`:2169`, `:2174`), and only inside the first load.
Its comment records the lack this design meets: "A FOLLOW-UP, NOT A FIX: a version stamp on the
static-derived endpoints would let the frontend ASK whether the payload predates the field"
(`:2147-2149`). No served static payload carries a generation or version key: the key sets of the
five railroad, PATH and ferry static payloads read at 09:58:32 UTC are exactly their models'
fields, and `backend/models.py` defines no such field for any static endpoint or live envelope.

### 2.5 The page's half

#### 2.5.1 What the page requests, and when

The page's scripts (`frontend/index.html:565-588`) hold 15 `fetch(` call sites and 24 distinct
`/api/` path literals (`inventory.sh`, a grep over the loaded scripts; 15 recounted per script by
the verification). They fall in four classes.

| Class | Endpoints | When | Stop rule |
| --- | --- | --- | --- |
| Static, at boot | 11: `/api/subway-routes`, `/api/subway-stops`, `/api/railroad-routes`, `/api/railroad-stops`, `/api/airtrain`, `/api/path-routes`, `/api/path-stops`, `/api/ferry-routes`, `/api/ferry-stops`, `/api/njt-routes`, `/api/njt-stops` | once each, started by `retryUntil` (`frontend/map.js:281-291`) | `retryUntil` (`frontend/helpers.js:5471-5484`) returns for good on the first truthy result (`:5480`); otherwise it doubles its wait from 1,000 ms to 30,000 ms (`frontend/map.js:16-17`, `frontend/helpers.js:5482`) with no attempt cap. Each fetch is bounded by `FETCH_DEADLINE_MS` 15,000 (`frontend/helpers.js:1702`) |
| Static, on a rider's action | `/api/bus-route/{route_id}` | each bus popup open (`frontend/systems/buses.js:279`) | not retried; a failure leaves a note for 60 s |
| Live, keyed by a page-held static id | the five `*-arrivals/{id}` | on a popup or panel open, then every 15 s while open | URL built once at load from the payload's id |
| Live, polled | `/api/buses`, `/api/subways`, `/api/railroads`, `/api/path`, `/api/ferry`, `/api/njt-trains`; `/api/alerts` | every 15 s (`POLL_INTERVAL_MS`, `frontend/map.js:7`); alerts every 60 s (`:11`) | none |

After the first usable answer nothing calls a static loader again: the page has no
`visibilitychange`, `pageshow`, `online`, service worker, `location.reload` or `history.go` path,
and `localStorage` holds only the theme (`inventory.sh`; re-read by the verification). The page
never fetches `/api/status`.

#### 2.5.2 Cache headers on the twelve static-derived endpoints

All twelve were read in production on 2026-11-28 by read-only GETs.

| Endpoint | `Cache-Control` | Read at (UTC) | Set by |
| --- | --- | --- | --- |
| `/api/njt-stops` | `public, max-age=3600` | 09:47:02 to 09:47:03; 09:59:41 to 09:59:42; 10:26:17 | `backend/cache.py:373`, from `backend/routes/njt.py:77` |
| `/api/njt-routes` | `public, max-age=3600` | 09:47:02 to 09:47:03; 09:59:41 to 09:59:42 | the same, from `backend/routes/njt.py:122` |
| `/api/subway-stops` | `public, max-age=3600` | 09:43:38 to 09:46:55; 09:59:41 to 09:59:42; 10:15:36 to 10:15:37 | from `backend/routes/subway.py:55` |
| `/api/subway-routes` | `public, max-age=3600` | 09:43:38 to 09:46:55; 10:15:36 to 10:15:37 | from `backend/routes/subway.py:43` |
| `/api/railroad-stops` | `public, max-age=3600` | 09:58:32 to 09:58:33; 10:25:32 | from `backend/routes/railroad.py:105` |
| `/api/railroad-routes` | `public, max-age=3600` | 09:58:32 to 09:58:33; 10:26:17 | from `backend/routes/railroad.py:79` |
| `/api/path-stops` | `public, max-age=3600` | 09:58:32 to 09:58:33 | from `backend/routes/path.py:40` |
| `/api/path-routes` | `public, max-age=3600` | 12:50:27 | from `backend/routes/path.py:68`; `no-cache` when a ready list is empty (`:71-72`) |
| `/api/ferry-stops` | `public, max-age=3600` | 09:58:32 to 09:58:33; 10:25:32 | from `backend/routes/ferry.py:40` |
| `/api/ferry-routes` | `public, max-age=3600` | 09:58:32 to 09:58:33 | from `backend/routes/ferry.py:68`; the same empty-list override (`:71-72`) |
| `/api/airtrain` | `public, max-age=3600` | 09:59:41 to 09:59:42 | `backend/routes/airtrain.py:22` |
| `/api/bus-route/M15` | **none** | 09:43:38 to 09:46:55; 09:59:41 to 09:59:42; 10:26:18 | none: `backend/routes/buses.py:24-48` sets no header |

Each time is the span of the batch of read-only GETs that made the read, by its own record. No
backend API code sets `ETag` or `Last-Modified` (a grep finds them only in the docstring at `backend/main.py:462-463`), and of the
seven endpoints whose reads recorded those headers (`/api/njt-stops`, `/api/njt-routes`,
`/api/subway-stops`, `/api/airtrain`, `/api/bus-route/M15`, `/api/railroad-routes`,
`/api/path-routes`), none carried either. For contrast, the live envelopes are `no-store`
(`backend/cache.py:300`), and the page's own scripts are `no-cache` with an ETag (`backend/main.py:469`), so a reload re-checks the code
while it may reuse the payloads. The code records the consequence for the subway:
"/api/subway-stops is served max-age=3600 while the scripts are revalidated, so a returning rider
runs this code on yesterday's payload" (`frontend/helpers.js:360-362`). Whether a given browser's
reload re-requests a fresh `max-age` payload that has no validator, and whether any browser stores
`/api/bus-route` heuristically, are not measured.

#### 2.5.3 Where the page joins live rows to its tables

No live row is joined on the page by trip id: trip ids key only the page's own marker records.
Destination, train number and next stop name are joined on the server and read straight off the
live row. The page joins three ways:

- **By route id**, in every system with a feed: geometry for the glide (`computeRouteSlice`),
  names, colours and branch codes. A miss draws a straight line, a fallback colour and the route
  id as its code (for example NJ Transit, `frontend/systems/njt.js:483`).
- **By NJ Transit stop id**, three ways: the glide toward `njtStopCoords`
  (`frontend/systems/njt.js:478`, lookup `frontend/helpers.js:4787-4788`; a miss means no glide);
  the "Also here" crosslink keyed `NJT|<id>` (`frontend/systems/njt.js:377`, lookup
  `frontend/systems/shared.js:2566`); and the station-alert join below. An NJ Transit board's
  title and route marks are the page-held `station.name` and `station.routes`
  (`frontend/helpers.js:5011-5012`); the body's own `stop_name` (`backend/routes/njt.py:188`) is
  not read.
- **The station-alert join**, keyed `system|stationId` (`matchStationAlerts`,
  `frontend/helpers.js:5229-5235`, the key at `:5231`; entry `stationAlerts`, `:5333`), for every
  board with an alerts feed: subway (`frontend/systems/subway.js:582`), LIRR and Metro-North
  (`frontend/systems/railroad.js:242`), ferry (`frontend/systems/ferry.js:116`) and NJ Transit
  (`frontend/systems/njt.js:199`). PATH and AirTrain have no alerts feed. So NJ Transit's live
  alerts land on whichever station the tab holds under the id they name.

The page reads no `stop_code` anywhere (a grep of its scripts).

#### 2.5.4 What an open tab shows across a republication

The tab keeps the tables of 2.4.10 for its life. The witness
`docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs`, run at `16d1c19` under Node v26.0.0 four times on 2026-11-28, exit 0 each (two of the outputs, compared by `diff` with the timing line excluded, were identical),
boots the production page in a `node:vm` and prints: all **11 of 11** static loaders retried through 3 refusals and took 1
usable answer each, then made **0** further static requests across 25 simulated hours, while the
backend restarted into a changed, announced publication at t = 360 s, the tab was hidden and came
back 13 times and the page polled `/api/subways` 6,001 times; **0** of the changed coordinates
reached the map. It never opens a bus popup.

What such a tab then shows, reasoned from the code of 2.5.3:

- An id the backend no longer serves keeps its marker and panel entry; opening its board gets the
  404 detail, for NJ Transit `Unknown NJ Transit stop {id}.` (`backend/routes/njt.py:181`).
- An id that now names another station opens that station's departures under the page-held name
  and route marks; an NJ Transit train heading for it glides toward the old coordinates; its
  crosslink names the old station; an alert naming it lands on the old station.
- An id the page lacks has no marker, no panel entry and no board, and an NJ Transit train heading
  for it does not glide.

The ledger counts this for 2026-11-03's renumbering: "Of the 172 ids production serves from the
2026-11-01 archive, 101 name another station in the 2026-11-06 publication and 22 are gone, and of
the 49 that still name their station one, Lyndhurst (75), sits 285 m from where the old table
puts it" (ledger:610; its two code citations are at an
older commit: at `16d1c19` the header is `backend/cache.py:373` and the NJ Transit loaders start at
`frontend/map.js:290-291`). For 2026-11-27's publication it is not measured whether any stop id a
tab held moved, beyond New York Penn at 105 and Newark Penn at 107 in both (record:589); the trip ids that moved are joined only on the server.

#### 2.5.5 Where a version stamp was owed

| Record | Line at `16d1c19` | Its words | What it owes the page |
| --- | --- | --- | --- |
| 2026-09-05, F06 remedy | audit-2026-09-05.md:204 | "Coordinate frontend static-data reloading: a loader that stops permanently after the first partial nonempty response will otherwise miss repaired data." | the reload, not a stamp |
| 2026-09-05, F06 acceptance | `:206` | "its stations/routes appear in an already-open browser without a manual reload" | discovery in an open tab |
| 2026-09-05, F07 remedy | `:216` | "Report snapshot version, loaded time, valid-through date and next refresh. Let clients detect changed static versions and update their registries safely." | a version clients can detect |
| 2026-10-12, A06 repair | ledger:267 | "generation/version identifiers and atomic snapshot swaps ... ensure browsers discover changed static generations" | identifiers, and discovery |
| 2026-10-12, release table, row 2 | `:375` | "generation-aware frontend reload" | a reload keyed by generation |
| MR3, the operator's ruling R-d | `docs/reviews/map-redesign-rounds.md:839-840` | "Record a version stamp on static-derived endpoints as a follow-up"; "so the frontend can ASK whether a payload predates a field instead of inferring it from absence" | a stamp, recorded as a follow-up; carried in the code at `frontend/systems/shared.js:2147-2149` |

F06's lines name no version, generation or stamp; F06 owes the reload. Today no static endpoint
and no live envelope carries a generation or version field (`backend/models.py` has none; the
static endpoints return bare lists, `backend/routes/njt.py:87`, `:124`). The nearest is each
archive's `last_promoted_at` under `static_archives` on `/api/status` (`backend/models.py:1005`,
inside `StaticArchiveStatus` at `:993`), which the page never fetches, and which 2.4.8 shows leads
the in-memory generation.

### 2.6 Two witnesses the feed gives

#### 2.6a The MISS share

PR #145's open note asks for this one: "A schedule behind by misses alone raises nothing on
`/healthz`; the monitor WARNs. On the live list." (PR #145's body, read with
`gh pr view 145 --json body` for this design on 2026-11-28.) A **miss** is a running trip update,
or a served train, whose trip id the held schedule lacks. A joined one has its trip id in the held
schedule; after a renumbering it is a **collision** when the held trip names another train, which
the decoder serves as `identity: "refuted"`. Counted for this design on
2026-11-28 by `miss_share.py`, and again with no app code by `recount.py`.

| Shape | What was compared | Misses | Joined (refuted: a collision) | ADDED among the misses | Source |
| --- | --- | --- | --- | --- | --- |
| 2026-11-03 (stop ids, and trip ids from 7 digits to 1 to 4), stand-in | the 50 sampled realtime trip ids of 2026-11-22 against the 131 seven-digit ids of `backend/tests/fixtures/njt_gtfs` | **50 of 50** | 0 of 50 | 0: every id non-empty | `miss_share.py`, `recount.py` |
| the same, the app's decode of those 50 | `decode_njt_trip_updates` | joined 0, checked 0 | mismatches 0; `behind_run(None, report)` returns `None` | | `miss_share.py` |
| the same, production | the trains on `/api/njt-trains` at 2026-11-07 00:19 UTC (19:19 Eastern on 11-06) on the new ids, the held archive on 7 digits | **56 of 56**, train level | 0 | **0**: an ADDED train is served under `njt:<entity.id>` (`backend/feeds/njt.py:853-858`; the same at `ef98328`, the code of that day), and all 56 matched the new `trips.txt` on trip_id | PR #137's body; the read's time at ledger:653 |
| 2026-11-22 (trip ids renumbered 1 to N) | 50 distinct trips sampled 23:12 to 23:26 UTC | **8 of 50 (16.0%)**, all route 5, every id non-empty | 42 of 50, every one refuted | 0 | `backend/tests/fixtures/njt_drift_2026-11-22.json`; ledger:589; asserted at `backend/tests/test_njt_drift_incident.py:29` |
| the same, per poll | `synthesized` of `trains` over 30 polls, 23:12:12 to 23:26:47 UTC | 5 of 37 (13.5%) to 6 of 36 (16.7%); pooled 174 of 1,116 (15.6%) | 30 to 34 placed joined trains a poll | not separable | that fixture's `before.series` |
| 2026-11-27 (trip ids again) | Claude's wire read at 20:24:02 UTC (15:24:02 Eastern) | **3 of 34 trains (8.8%)** | 31 of 34: 25 refuted, 6 not refuted (no `identity` key) | **cannot be told**: the record lists none of the 3 ids | record:589 |
| Steady state, the committed pair | `njt_tu.pb` (2026-09-01 22:36:46 UTC) against `njt_gtfs` | 4 of 90 running (4.4%) | 86 of 90 | **4 of 4**, each with an empty trip id | `miss_share.py`, `recount.py` |
| Steady state, a recorded live capture | 164 trip updates against the full live static; CANCELED is in this denominator | 36 of 164 (22.0%) | 128 | **36 of 36** | `backend/scripts/gen_njt_rt_fixture.py:168-172` |
| Steady state, production | trains carrying `identity: "unjoined"` | 0 of 29 (2026-11-22 23:51:29 UTC), 0 of 73 (2026-11-24 00:00:30 UTC), 0 of 2 (2026-11-28 08:13:57 UTC), 0 of 6 (10:02:33 UTC), 0 of 8 (10:29:01 UTC) | all | | ledger:589; record:589; GETs for this design |

The 0 of 29 ran `55065d0`'s code, which had no identity mark; it rests on "no synthesized name"
(ledger:589), since that code made a headsign only when the join gave
none.

**Non-ADDED misses against the process's own current schedule: 0 in every steady-state
measurement found.** The committed pair's 0 is a measurement, not an artifact of the trim: the
trim adds a capture's trip ids only when the full publication of the same run has them
(`backend/scripts/njt_fixture_trim.py:290`), so all 108 non-empty trip ids of the 2026-09-01
capture named a trip in the full live publication. One selection effect is real: the generator
refuses a capture whose scheduled and cancelled trips join under 0.95
(`MIN_LIVE_JOIN_RATE`, `backend/scripts/gen_njt_rt_fixture.py:177`), so no committed capture can
show a stale miss share of 5% or more.

**ADDED is told apart by the id.** Every ADDED trip seen carries an empty trip id (40 of 40: 4 in
the committed capture, 36 in the recorded one), and the decoder keys it `njt:<entity.id>`
(`backend/feeds/njt.py:853-858`), so a served ADDED train carries an `njt:` id and a stale miss a
numeric one. The code names one other legitimate miss: "a publication boundary crossed between the
two downloads would show as a handful of misses" (`backend/scripts/gen_njt_rt_fixture.py:174-175`).

**On the 2026-11-03 shape the mismatch rule has nothing to count.** A trip id of 1 to 4 digits
cannot equal one of 7, so no collision is possible while every held id has 7 digits; every one of
the 3,301 ids of the 2026-11-27 publication is absent from `njt_gtfs` (`miss_share.py`). The
decode joins 0 and checks 0, so `njt-schedule-behind` cannot rise.

**No miss count is served today.**

- The decode forms no running total: `joined = checked = 0` (`backend/feeds/njt.py:930`), each
  trip update adds its `joined` and `checked` (`:951-952`), and its `IdentityReport` holds only
  `joined`, `checked` and `warnings` (`:1004`).
- `njt_feeds` on `/api/status` carries `total`, which is "1: NJ Transit's trip updates are one
  feed" (`backend/models.py:885`), and `joined`, "running trip updates whose trip_id is in the
  schedule" (`:898`); there is no running count beside it. Production at 10:02:32 UTC served
  joined 11, checked 11, and nothing saying how many trip updates were running.
- The only trace is per row, `identity: "unjoined"` (`backend/feeds/njt.py:883`), on placed trains
  and board rows only.
- The log is silent: "The join miss is NOT a warning" (`backend/feeds/njt.py:769-770`), and
  `log_cross_check` returns when there are no warnings (`:1079`).
- `/healthz` is blind to it by its own comment: "WHAT IT CANNOT SEE is a schedule behind by
  misses alone" (`backend/models.py:1348-1351`).
- The monitor never FAILs on misses alone. With production checking fewer than 5,
  `production:njt-schedule` WARNs "too few to judge, beside N this run checked against the schedule
  it downloaded" only when the run's own decode checked at least 20 (`NJT_MIN_TRIPS_FOR_RATIO`,
  `backend/scripts/contract_monitor.py:653`, the WARN at `:3606-3612`), and otherwise reads "too
  few to judge" (`:3613`). A partial miss is not seen at all: with 5 or more checked and fewer than
  one in four contradicting, the line reads in step whatever share missed (`:3602`). Across the
  eleven scheduled runs 471 to 481 the WARN arm never printed, and "too few to judge" printed on
  run 471 (databaseId 45133919291, created 2026-11-23 07:49:36 UTC), run 477 (45783913934,
  2026-11-26 08:31:39 UTC) and run 479 (45967989070, 2026-11-27 08:44:18 UTC). Run 477's
  production joined 0 beside 21 trip updates in the run's own fetch; why is recorded nowhere.

Unmeasured: any realtime capture from 2026-11-03 to 2026-11-07 (the first row is a stand-in);
the trip-id sets of the schedules production held on 2026-11-12 and 2026-11-23, so the
trip-update-level miss share of the 2026-11-22 and 2026-11-27 shapes; the steady-state ADDED share
beyond the counts above, over days and disruptions.

#### 2.6b Implied speed under the held stop table

PR #145's open note names the other gap: "A republication that moves the STOP ids too
(2026-11-03's). The last stop is named through the held table, so a refuted or unjoined train
reads another station's name" (PR #145's body, line 134). The code says the same: "Where NJ
Transit renumbers its STOPS too, as it did on 2026-11-03, the name is another station's"
(`backend/feeds/njt.py:690-692`).

**The witness.** For each pair of consecutive calls in a trip update, the great-circle distance
between the two stops under the held table's coordinates, divided by the time between them
(predicted departure at the first, predicted arrival at the second), in km/h. It reads stop ids
and times only, and needs no route id and no trip join. A great circle is no longer than the
track, so every implied speed is a lower bound on the average speed between the calls. Measured
for this design on 2026-11-28 by `speed_witness.py`, re-derived to the printed precision with no
app code by `verify_speed.py`, `verify_express.py`, `verify_extra.py`, `verify_own_sched.py` and
`verify_kept_pairs.py`. The decoder's rules are mirrored (CANCELED and DELETED trips dropped,
SKIPPED and NO_DATA calls dropped, calls in `stop_sequence` order), with one difference on
purpose: the decoder drops a stop id the table lacks before ordering
(`backend/feeds/njt.py:249-250`), and the witness keeps it so that a pair touching it counts as
absent rather than bridged.

**The inputs.** Old numbering: `backend/tests/fixtures/njt_gtfs` (164 stops) and `njt_tu.pb`
(2026-09-01 22:36:46 UTC, 18:36:46 Eastern, a weekday rush: 90 trips kept, 1,231 calls). New
numbering: the public `rail_data.zip` of 2026-11-27, its 164 rail rows, which equal production's
`/api/njt-stops` read at 10:08:16 and 10:37:18 UTC by id, by place (0.0 m apart at most) and by
case-folded name. **No realtime on the new numbering with per-call times exists in the
repository**, so the two new-realtime arms are stand-ins: C1 and D1 replay the 2026-09-01
predictions with every stop id carried into the new numbering by a station join (nearest of the
164 new rail rows, ties at Secaucus's two levels broken by shared route names: 164 to 164, 159
within 1 m, 49 kept their id and 115 moved, the counts the 2026-11-06 pull gave: 164, 49 and 115
at ledger:653, and 159 within 1 m at `backend/scripts/contract_monitor.py:468-469`); C2 and D2 use the new publication's own scheduled
stop_times (1,387 rail trips). Capturing real new-numbering realtime takes a mint.

**Per snapshot, per pair.** Right means the realtime read under its own table; wrong means under
the other.

| Arm | Pairs with a speed | Median km/h | Over 160 km/h | Over 400 km/h | Calls absent from the table (distinct ids; trips touched) |
| --- | ---: | ---: | --- | --- | --- |
| A: old realtime, old table (right) | 1,130 | 54.9 | 14 (1.2%) | 4 (0.4%) | 0 |
| B: old realtime, new table (wrong) | 917 | 406.9 | 682 (74.4%) | 463 (50.5%) | 114 (20; 69 of 90) |
| C1: new-id stand-in, new table (right) | 1,130 | 54.4 | 14 (1.2%) | 4 (0.4%) | 0 |
| D1: new-id stand-in, old table (wrong; **2026-11-03's shape**) | 768 | 430.5 | 603 (78.5%) | 407 (53.0%) | 215 (20; 85 of 90) |
| C2: new schedule, new table (right) | 16,074 | 43.9 | 0 | 0 | 0 |
| D2: new schedule, old table (wrong) | 11,029 | 385.7 | 8,449 (76.6%) | 5,383 (48.8%) | 3,021 (20; 1,151 of 1,387) |

Each realtime arm is one snapshot: the gap is measured on one feed per arm, not on a distribution
of feeds.

**Per trip, no threshold separates the realtime arms without overlap.** Arm A has 9 of 90 trips
with a pair above 160 km/h and 3 above 400; its largest trip maximum, 4,343.7 km/h, is above the
wrong arms' smallest. Arm B has 3 of 90 trips at or under 160: the Princeton shuttle, trains 4168,
4169 and 4170, all at 110.3 km/h, because old ids 131 and 132 are Ridgewood and River Edge in the
new table, 9.2 km apart where the real stations are 4.13 km apart. In D1, the incident's shape,
all 86 measured trips are above 250 km/h (smallest maximum 256.1) and the other 4 have no
measurable pair, since their calls alternate between present and absent ids; with absent calls
dropped before pairing, as the decoder drops them, 2 of 90 D1 trips are at or under 160 (87.4 and
91.7 km/h). The overlap depends on the timing taken: arrival to arrival, arm A's maximum is 316.0
km/h, with 3 trips above 160 and none above 400. Under the static schedule's times the arms
separate: 0 of 1,387 right trips above 160 (C2's largest maximum 116.0 km/h) against 1,360 of 1,360
measured wrong trips above 200 (D2's smallest maximum 211.9). Under the trip updates' own
`scheduled_time`, 2 of 90 right trips (3267 and 3272) are above 400.

**The right arm's tail, named.** The 14 pairs of arm A above 160 km/h: 9 on five late Gladstone
Branch trains, where the predicted delay falls between consecutive stations faster than a train
can recover it (train 0435, Murray Hill departure 22:51:32 UTC with 302 s of delay to Berkeley
Heights arrival 22:51:35 UTC with 110 s, 3 s for 3,620 m, 4,343.7 km/h, against a scheduled 3 min
15 s); 2 on NJCL trains 3267 and 3272 at calls their own schedule does not list; and 3 on two
more late trains where the predicted delay falls between consecutive stations the same way: NJCL
train 3363 twice (Spring Lake departure with 2,701 s of delay to Manasquan arrival with 2,551 s,
45 s against a scheduled 3 min 15 s, 279.3 km/h; Hazlet with 3,192 s to Middletown with 3,031 s,
139 s against a scheduled 5 min, 178.8 km/h) and Bergen County Line train 1169 (Waldwick with
561 s to Allendale with 462 s, 36 s against a scheduled 2 min 15 s, 211.7 km/h), by
`dump_trips.py` on entities 3363 and 1169 (routes 10 and 5 of the fixture's `routes.txt`).

**Absent stop ids are the sharper signal.** Zero in every right arm (0 of 1,231 realtime calls,
0 of 17,461 and 0 of 1,722 schedule calls); 20 distinct absent ids in every wrong arm, on 69 of 90
(B), 85 of 90 (D1), 1,151 of 1,387 (D2) and 104 of 131 (the old schedule under the new table)
trips; and 71 to 150 absent calls under every small shift of the ids (below). Combined at trip
level: in D1, 90 of 90 trips show a pair above 160 km/h or an absent id; in B, 87 of 90, the
Princeton shuttle showing neither; in the right arms, 9 of 90 show a pair above 160 and none an
absent id. Today the decoder drops such a call without a count (`backend/feeds/njt.py:249-250`).

**Express trains.** Nothing marks an express by name: no headsign of the fixture's 131 trips or
the public file's 3,301, and no route row, contains "EXP" or "EXPRESS". By the network (a pair is
express when some rail trip of the current publication calls at both with a call between), 60 of
the 90 realtime trips are express, with 102 of their 1,130 pairs. Every right-arm pair above 160
km/h is on an express trip, but 12 of the 14 are local pairs on late trains and the other 2 are
express pairs at calls the trip's own schedule does not list. Trips with no express pair never
exceed 137.1 km/h (A) or 111.2 km/h (C2); the schedule arms' express pairs top out at 110.1 km/h
(C2) and 114.4 km/h (the old schedule). The 25 kept realtime calls on 7 joined trips that their
own stop_times do not list fall on NJCL 3267 (6), 3272 (5) and 3275 (1), NEC 3875 (1), Raritan
Valley 5435 (5) and Morris and Essex 6651 (6) and 6655 (1).

**Why ids are not neighbours.** NJ Transit numbers stations in alphabetical order: 157 of the 163
numerically adjacent old ids ascend by station name, and 146 of the 150 adjacent new rail ids
under 1000 do. Between the station at id n and the one at n plus k, for every k from minus 16 to
plus 16, the median distance is 36.5 to 45.4 km, and at most 8 of the 141 to 153 pairs per k are
under 5 km; the one 0 m pair is Secaucus's two levels, 144 and 145. So a shift of every id by k
reads like a renumbering: 80.8% to 91.9% of pairs above 160 km/h, and 0 to 3 trips at or under
160, over all 32 shifts. A moved id looked up in the old table names another station in 95 of 115
cases, 3.37 to 141.46 km from the right one (median 36.18 km, none under 2 km), and nothing in 20.

**What it does not read.** It reads the stop table, not the trip table: 2026-11-12's and
2026-11-27's incidents moved trip ids. The join reproduces the 2026-11-06 move counts class by
class between the 2026-09-01 capture and the 2026-11-27 file, which is consistent with no stop
renumbering since 2026-11-06; that is an inference from counts, since the held tables are not
public. Pairs between two kept ids read right under either table (67 of B's pairs, none above 160
km/h), and under the wrong table the last call names the right station on 23 of 90 trips and
another station on 63 (B) and 62 (D1). A short trip between two ids that become two nearby
stations reads below every threshold.

### 2.7 The token budget during a refresh

#### 2.7.1 One token for three callers

One `TokenCache` per process, `TOKEN_CACHE` (`backend/njt_auth.py:1348`), which `njt_post` uses
whenever no cache is passed (`:1417`). The three production callers pass none:

| Caller | Call | Cadence and deadline |
| --- | --- | --- |
| The trains poller | `njt_auth.njt_post(NJT_TU_URL, {})` (`backend/feeds/njt.py:1066-1067`) | every 20 s (`backend/pollers.py:70`), under 45 s (`:108`), only while `njt_static_status` is `ready` (`:1095`) |
| The alerts poller | `njt_auth.njt_post(url, {})` (`backend/feeds/alerts.py:537`) | every 60 s, under `ALERT_FEED_DEADLINE_S` 20 s (`:384`, applied at `:529`) |
| The static download | `njt_auth.njt_post(url, {})` (`backend/njt_static.py:773`) | once per warmup attempt that finds its cache not fresh (`backend/njt_static.py:1275-1276`), under `asyncio.timeout(deadline_s)` (`:772`), `DOWNLOAD_DEADLINE_S` 120 s (`backend/static_shared.py:523`); so once per process today when the first attempt succeeds, while a failed download with no usable cache returns `{}` (`backend/njt_static.py:1288-1291`) and the warmup posts again on its rungs (`backend/warmups.py:434-441`) |

A token is reused until `MAX_TOKEN_AGE_S` = 12 h (`backend/njt_auth.py:302`, checked lazily at
`:1031`). A process sends at most `DAILY_MINT_ALLOWANCE` = 4 getToken POSTs per Eastern day
(`:219`), against the account's 10 (`DAILY_MINT_LIMIT`, `:183`). `njt_post` calls `get()` at most
twice, with no loop (`:1432`, `:1455`), so one attempt sends at most 2. **While a hold runs,
`get()` serves the held token whatever its age** (`:1087-1098`, `:1252-1256`), so an over-age
token does not always mean a mint: during a ladder, allowance or quota hold the static download
posts the over-age token and sends nothing to getToken. On a cold start the NJ Transit alerts
fetch, started beside the warmup (`backend/main.py:354`), races the warmup's
download to `TokenCache.get`; its lock means one mint either way, and which caller sends it is not
measured.

**No refresh exists today, and the loader re-run is not one.** `load_njt_static` downloads only
when its cache is not fresh (`backend/njt_static.py:1275-1276`), so called again inside
`MAX_AGE_DAYS` it sent 0 getToken and 0 getGTFS POSTs (`m9_token_during_refresh.py`, case R0).

#### 2.7.2 What a refresh would send, by case

Measured for this design on 2026-11-28 by two witnesses against a local fake token server on
127.0.0.1, each running the real `njt_post`, `TokenCache`, `_httpx_post` over a real socket,
`_download_via_token`, `_download_zip` and `staged_fetch`: `m9_token_during_refresh.py`, over the
committed fixture directory zipped by the script (79,091 bytes), and `v9_witness.py`, through the
unwrapped shipped chain with the real 3,295,223-byte public archive as the payload. Cases named R,
T and E are `m9_token_during_refresh.py`'s; cases named V are `v9_witness.py`'s. Each world first warms the cache as a
process hours in has it: one cold mint, accepted by one poll. The fake is a model of a server,
not NJ Transit.

| Case | getToken POSTs the refresh sent | Outcome | Witness |
| --- | ---: | --- | --- |
| Token 6 h old | 0 | promoted on the live token | R1, V1 |
| Token at the ceiling minus 1 s | 0 | promoted | V2 |
| Token exactly at `MAX_TOKEN_AGE_S` | 1, the one the ceiling costs whoever meets it first | promoted | R2, V3 |
| The same, five polls launched together, getToken 0.3 s slow | 1 for all six callers | all six ok | R2b |
| An accepted token refused at request start (`500`, "Invalid token.") | 1 re-mint, then 200 | promoted | R3, V5 |
| The refresh mints, a poll confirms the new token, getGTFS then refuses it | **2**, the most the code allows | promoted on the re-mint | V6 |
| Every token refused | 1 re-mint, its token refused fresh | `NjtAuthError`, nothing promoted; a 600 s hold | R4 |
| A cooldown running, token over age | 0: the held token was posted | promoted | R5 |
| The day's allowance spent, token over age | 0 | promoted; the hold, which runs to the next Eastern midnight plus 60 s (`backend/njt_auth.py:1164-1165`, `:630-655`), read 23,972.5 s, a length set by the hour the run's clock read (`m9_token_during_refresh.py` starts its fake wall clock at the real `time.time()`, its line 247) | R5b |

**The refresh-specific +1.** The one path measured to add a POST was a deadline cancelling a
mint in flight: with the refresh's deadline cut to 1.0 s against a 2.0 s getToken, 3 POSTs where
the ceiling alone takes 2, the cancelled one counted against the allowance, and a 600 s hold through which the over-age
token kept serving (T6). At the shipped deadlines the refresh's 120 s is the longest of the three
callers' (45 s, 20 s), so a poller meets that case first. With the pollers' deadlines scaled by
1/100 and getToken taking 0.6 s: a poll whose 0.45 s deadline cancelled its mint had it counted
against the allowance and opened a 600 s hold, a refresh inside the hold sent 0 and promoted on the over-age token,
and the poll after 601 s minted again, 3 getToken in all with the warm mint (V7a); a refresh
meeting the ceiling first on its own 120 s completed its mint, 2 in all and no hold (V7b). By
code, not measured, the one refresh-specific path is a re-mint begun late in the 120 s window after a slow data POST. The ledger's "A refresh reuses the live token
(item 6), so it costs no mint" (ledger:693-694) holds
under the ceiling; at the ceiling, or on an expired token, the refresh may be the caller that
spends the mint the pollers would otherwise spend. How many attempts a refresh that keeps failing
would make in a day, on the warmup's rungs, is not measured; each attempt is bounded at 2 and the
process at 4 a day.

**The day.** A refresh's POSTs come out of the same per-process allowance as the pollers'. The
README commits 4 monitor mints and 2 production mints a day, 6 of the account's 10
(`README.md:497-499` at `16d1c19`); the scheduled monitor ran 2 times on every Eastern day from
2026-11-15 to 2026-11-27 (runs 455 to 480, every one `schedule`, attempt 1, by
`gh run list --workflow contract-monitor.yml`), and on 2026-11-23 the monitor's 2 and
production's 2 of 4 (ledger:589) are the 4 attributable mints.
Production's allowance read `{"day": "2026-11-28", "spent": 1, "limit": 4, "spent_out": false}`
at 10:14:54 and 10:38:58 UTC. A deploy is a fresh process with a fresh allowance
(`README.md:521-523`), so two processes on one Eastern day can spend more than 4 between them.

#### 2.7.3 A token that expires mid-download

The token rides once, as the form field `token` at request start (`backend/njt_auth.py:1471`). The
whole body is read before the status is judged (`resp.content`, `:716`), and once a 200 status
line has arrived the server can only end the stream or add bytes. Any exception inside the
transfer but a cancellation becomes `NjtUpstreamError`: `_post` catches `Exception`
(`backend/njt_auth.py:1470-1473`), which a cancellation is not, so the download deadline's
cancellation surfaces as `TimeoutError` (T7). Neither invalidates nor confirms the token.
`staged_fetch` unlinks the stage on any exception and records the failure
(`backend/static_shared.py:665-670`), and the loader keeps serving a usable cache. A 200 calls
`confirm(token)` before the body is validated (`backend/njt_auth.py:1434-1436`).

| Case | Server model | Outcome | Token, cache |
| --- | --- | --- | --- |
| T1 | 200, `Content-Length` full, connection closed at half (at a third with the public archive, V4) | `NjtUpstreamError` (`RemoteProtocolError`) | token kept, no hold, 0 getToken; no stage file, nothing promoted |
| T2 | 200, chunked, closed with no last chunk | `NjtUpstreamError` | the same |
| T3 | 200, close-delimited, cut (at a third with the public archive, V4) | httpx returned the part as a 200; staged, then refused: "not a readable zip archive" | the same; `confirm` already called |
| T4 | 200, the whole archive, then `{"errorMessage":"Invalid token."}` | **promoted**, 33 trailing bytes included | token kept |
| T5 | T1, T2 and T3 over a promoted cache | three failures, `failed_downloads` 3 | the cache byte-identical |
| T7 | 6,000 bytes trickled in 300-byte pieces 0.3 s apart, deadline 1.5 s | `TimeoutError` at 1.503 s | token kept; the next poll used it |
| E1 | half sent, the token killed, the connection cut, a poll every 0.15 s beside it | `NjtUpstreamError` | the poll after the kill met `500 Invalid token.` and re-minted once: 2 getToken in all |
| E2 | half sent, the token killed, the body finished, polls beside it | ok, promoted | the poller re-minted once: 2 in all |
| E3 | as E1 with no poller, then the next attempt | first fails with the token still cached; the next meets `500 Invalid token.`, re-mints once, gets 200 | 2 in all, promoted on the second attempt |

**A cut body is never promoted; a complete one with bytes appended is.** Every strict prefix of
the zipped fixture, 79,091 of 79,091, and 73,001 of 73,001 sampled prefixes of the public
archive (n = 0, 3,000 random lengths and every one of the last 70,000) were refused by the real
`validate_archive` with `validate_njt_publication` as "not a readable zip archive". A complete
archive followed by trailing bytes was accepted with up to **65,535** appended zero bytes and
refused with 65,536, on both archives (a binary search in `v9_witness.py`); the 33-byte
invalid-token JSON and 1 KiB of HTML were accepted.

#### 2.7.4 What bounds a transfer

`REQUEST_TIMEOUT_S` = 30 s (`backend/njt_auth.py:254`), passed as `httpx.AsyncClient(timeout=...)`
(`:712-713`), bounds each read, not the request: with `timeout_s=1.0`, a 3,000-byte body delivered
in 10 pieces 0.3 s apart completed in 2.725 s (`m9_token_during_refresh.py`) and 2.728 s
(`v9_witness.py`), on httpx 0.28.1; with `timeout_s=0.5`, 1.5 s of silence after the headers raised `ReadTimeout` at 0.507 s. The
module's comment calls it the "Whole-request ceiling for one NJT POST" (`:238`), and
`FRESH_TOKEN_S = 4 * REQUEST_TIMEOUT_S` (`:265`) rests on that reading. On the static path the
whole-transfer bound is the 120 s `asyncio.timeout` (`backend/njt_static.py:772`), inside the 300 s
attempt (`backend/main.py:197`). The body is buffered whole and written inline
(`backend/njt_static.py:774`), with no byte ceiling.

#### 2.7.5 What is not known

The token-gated endpoints were not contacted, so these are unknown: the token's lifetime ("the
vendor's own docs template carries a literal blank", `backend/njt_auth.py:9-12`); whether NJ
Transit checks the token only at request start (E2's model) or can end a transfer in flight (E1's);
whether a token expires at a fixed age; how `getGTFS` frames its body (`Content-Length`, chunked or
close-delimited), which decides whether a cut raises (T1, T2) or is staged and refused (T3);
whether a getToken POST the client abandoned is charged (the code assumes so); what NJ Transit
answers to bad credentials; and whether `getGTFS` serves the bytes of the public `rail_data.zip`.
On this side, one thing decides whether the trains poller keeps calling `get()` every 20 s through a refresh, and so keeps the token's age under the ceiling plus one poll gap outside a hold: whether `njt_static_status` stays `ready`. Today nothing refreshes, so it is untested; 3.1 derives the status from whether a generation is held, so under the design it stays `ready`.
The token-gated pull of the 2026-11-06 publication was 4,369,879 bytes
(ledger:653), against the public file's 3,295,223 bytes of 2026-11-27.

### 2.8 The machinery a refresh inherits

#### 2.8.1 `staged_fetch` and the two-mode rule

`staged_fetch` (`backend/static_shared.py:545-694`), in order:

| Step | What happens | Where |
| --- | --- | --- |
| Sweep | deletes this archive's `<stem>.*.part` files left by a hard kill | `backend/static_shared.py:625-627` |
| Stage | `mkstemp` in the cache's own directory, so the rename stays on one filesystem | `:628-630` |
| Transfer | the injected download, or a streamed GET under `asyncio.timeout(deadline_s)`, 120 s by default | `:523`, `:526-542`, `:634` |
| Always-gate | `validate_archive(stage, validate)` in a worker thread | `:645` |
| Decorative gate | when given, the same in a thread; the two-mode rule decides what its failure does | `:646-664` |
| Failure | any exception: the stage unlinked; unless it is a `CancelledError`, recorded; re-raised | `:665-681` |
| Promotion | `stage.replace(dest)`, an atomic rename over the cache | `:682-692` |
| Record | `_record(key, promoted=True, degraded=degraded)` | `:693` |

**The two-mode rule.** The always-gate refuses in every mode. The decorative gate refuses only when
`cache_serves`, the loader's own verdict that its cache is usable and draws; otherwise the
publication is promoted and the failure written as a degraded member. A cold start has no cache,
so there a decorative failure always degrades (`backend/static_shared.py:598-605`).

| Loader (record key) | Always-gate, also the cached check | Decorative gate |
| --- | --- | --- |
| Subway (`subway`) | `validate_subway_archive` | `validate_subway_geometry` (`shapes.txt`) |
| LIRR, Metro-North (`railroad_LIRR`, `railroad_MNR`) | `validate_railroad_publication` | `validate_railroad_stop_times` |
| PATH (`path`) | `validate_path_publication` | none |
| NYC Ferry (`ferry`) | `validate_ferry_publication` | none |
| NJ Transit (`njt`) | `validate_njt_publication`, with the service-date guard (2.8.4) | `validate_njt_geometry` (`shapes.txt`) |
| Bus index | not built on `staged_fetch` | none |

#### 2.8.2 What is recorded per archive

Four fields per archive in the module-level `_ARCHIVE_STATUS` (`backend/static_shared.py:440`,
`_entry` at `:456-465`): `last_promoted_at` (`time.time()` at the rename), `last_download_error`,
`failed_downloads` (reset by a promotion) and `degraded_members`. Served under `static_archives`
on `/api/status` (`backend/routes/status.py:224`; `StaticArchiveStatus`, `backend/models.py:993`).
A key appears once its archive is downloaded in this process, or once a loader's cached check
finds a usable cache failing its decorative gate: `cached_archive_draws` then writes that key's
`degraded_members` with no download (`backend/static_shared.py:375-377`, `:383`, `_entry` at
`:456-465`), for the subway, both railroads and NJ Transit (`backend/static_data.py:400-402`,
`backend/railroad_static.py:523-525`, `backend/njt_static.py:1274`), as
`backend/models.py:1168-1170` says. So a boot over a warm cache whose decorative gates all pass
publishes no entry (the F07 witness prints `archive record on /api/status  = {}`, its `njt`
entry, for its warm-cache NJ Transit boot,
`docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py:763`), and a boot over one whose
cached `shapes.txt` (subway, NJ Transit) or `stop_times.txt` (railroads) fails its gate publishes
an entry with `last_promoted_at` null and that member under `degraded_members`. **Not recorded anywhere in app code:** `Last-Modified`, `ETag`, any conditional
request, a sha256 or other hash, the byte size, the source URL, the `feed_info` version or the
service span (a grep over `backend/*.py`, `backend/routes/*.py`, `backend/feeds/*.py`); "No
production module parses feed_info today" (`backend/scripts/contract_monitor.py:1760`). **A
validation or transfer cut off by the 300 s attempt deadline never reaches the record**: the
attempt's `asyncio.timeout` arrives inside `staged_fetch` as a `CancelledError`, which skips
`_record` (`backend/static_shared.py:667-670`); measured with an outer `asyncio.timeout(0.05)`
around a 0.3 s validator, which raised `TimeoutError` and left no entry, no cache and no stage file,
while the transfer's own 0.05 s deadline was recorded as `last_download_error 'TimeoutError'`
(`v8_probe.py` part C).

Production at 10:13:37 and 10:34:31 UTC carried six entries, each `failed_downloads` 0,
`last_download_error` null and `degraded_members` `{}`, promoted after Ben's Railway Redeploy of
2026-11-28 08:00:16 UTC (03:00:16 Eastern; record:657): ferry
08:00:44.200785, LIRR 08:00:46.056070, PATH 08:00:48.557989, NJ Transit 08:00:50.670418,
Metro-North 08:00:55.232631, subway 08:00:57.278155 UTC, 13.077 s from first to last. The comment
listing the keys omits `njt` (`backend/models.py:1162-1163`), which the code writes.

#### 2.8.3 The 30-day rule

`MAX_AGE_DAYS = 30` in all six modules (`backend/static_data.py:44`,
`backend/railroad_static.py:62`, `backend/path_static.py:73`, `backend/ferry_static.py:73`,
`backend/njt_static.py:153`, `backend/bus_static.py:43`). `cache_is_fresh` calls a file fresh
when its age, `time.time()` at the call minus its mtime, is at least 0 and under `max_age_days`
times 86,400 s (`backend/static_shared.py:426`): measured with `time.time` pinned, 30 days minus 1 ms is fresh, exactly 30 days is stale, and an mtime 1 ms in the
future is stale (`v8_probe.py` part B). A stale cache is re-downloaded at the next load, and if
that fails the old cache is served "INCLUDING PAST MAX_AGE_DAYS". **In production the branch is
never reached.** Every deploy is a cold start: "the data directory does not persist, confirmed
against production's promotion stamps of 2026-10-13" (`backend/static_shared.py:598-600`); "On
Railway the disk is wiped every deploy" (`backend/bus_static.py:41-42`). A running process never
re-checks, since each loader's one production call site is its warmup (`backend/warmups.py:173`,
`:222`, `:296`, `:348`, `:423`; `backend/main.py:357`). **A restart is not a deploy:**
`railway.json` sets `restartPolicyType "ON_FAILURE"` with `restartPolicyMaxRetries 10`, and whether
a restart keeps `DATA_DIR` is not measured. If it does, a restart boots over a warm cache, which is
the only path to the 30-day branch and to the F07 witness's `{}` record. The docstring that says
lost NJ Transit lines return at "the age policy's re-fetch at MAX_AGE_DAYS"
(`backend/njt_static.py:1087-1088`) rests on that unreached branch.

#### 2.8.4 The calendar guard

Only NJ Transit's loader checks a calendar (a grep of the subway, railroad, PATH, ferry and bus
loaders finds none). `validate_njt_archive` (`backend/njt_static.py:669-679`) takes `service_span`,
the later of `calendar.txt`'s latest `end_date` and the latest added `calendar_dates.txt` day
(`:682`), and refuses when it is before today in New York (`:673`, `_today` at `:595`). It is part
of the always-gate, so it runs on every download and on each load's cached check. Measured through
the real `validate_njt_publication`: the fixture's two rows at an injected noon in New York and
the shifted fixture at the real clock by `m8_calendar_and_age.py`, and the one-day and removal
rows by `v8_probe.py` part A, at the instants their rows name and otherwise at noon in New York on
20261128:

| Publication and clock | Verdict |
| --- | --- |
| The fixture's span 20260818 to 20270501, on 20270501 | accepted |
| The same, on 20270502 | refused: "service ended 20270501, before today (20270502); the schedule has expired" |
| One added day, 20261231, at 2026-12-31 23:59 New York | accepted |
| The same, at 2027-01-01 00:01 New York | refused |
| **The fixture shifted 132 days (span 20261228 to 20270910), at the real date 20261128, 0 services today** | **accepted** |
| One added day, 20270127, on 20261128 | accepted |
| Removal rows only | refused: "calendar_dates.txt schedules no service days" |

So a publication not yet in service, one that schedules nothing today, passes; there is no
earliest-date or runs-today check (`backend/njt_static.py:665-679`). Past a feed's end the other
loaders do not look: run 481 (databaseId 46123612408, created 2026-11-28 07:58:21 UTC) logged
`WARN  path-static: feed_end_date 20260601 is in the past (acknowledged: ...)`, and production served `path_static`
`ready` at 10:13:37 UTC.

#### 2.8.5 The warmups' loops and returns

| Warmup | Loop | Returns | A partial result |
| --- | --- | --- | --- |
| Subway | `while True` | on success, after 5 fields and `ready` (`backend/warmups.py:199`) | all or nothing; `subway_routes` may be `[]` under `ready` |
| Railroad | `while True` around both systems' `gather` | when ANY system has stops (`backend/warmups.py:226`) | a `None` system stays `None` and is never retried in the process |
| PATH, ferry | `while True` | on nonempty stops (`:327`, `:373`) | empty is a failure, retried |
| NJ Transit | at once as `not-configured` without credentials, else `while True` | on nonempty stops (`:475`) | empty is a failure, retried |
| Bus index | none: one threaded build (`backend/bus_static.py:300`) | after one build, success or not | `failed` or `partial`, neither rebuilt in the process |

A failed attempt sleeps on the rungs `(15, 30, 60, STATIC_RETRY_S)` with `STATIC_RETRY_S` 300
(`backend/main.py:125`, `:163-165`). Each rung is capped at `STATIC_RETRY_S`
(`backend/warmups.py:121`) and then multiplied by `0.9 + 0.2 * rand()` (`:111`, `rand` defaulting
to `random.random`, `:96`), so the last rung sleeps 270 to 330 s; each attempt runs under `STATIC_ATTEMPT_DEADLINE_S` = 300 s
(`backend/main.py:197`), which cannot preempt an inline parse. All six tasks are created once in
`lifespan` (`backend/main.py:343-357`); the F06 witness counted 8 `create_task` calls in one
startup, 0 after the warmups finished, and no `add_done_callback` in the backend package. A failed
attempt leaves `app.state` as it was, since each block assigns only after a successful load. The
comment justifying the 300 s by a second download inside one attempt (`backend/main.py:179-187`)
no longer holds: each loader calls `_download_zip` once per attempt (`backend/path_static.py:524`,
`backend/railroad_static.py:533`).

#### 2.8.6 Where each step runs

Off the loop, in `asyncio.to_thread`: every validation, staged and cached
(`backend/static_shared.py:381`, `:403`, `:645`, `:649`); the subway's route shapes and routes
index (`backend/warmups.py:180`, `:186`); the bus build (`backend/bus_static.py:300`) and each bus
route read (`backend/routes/buses.py:39`). On the loop, as plain calls: the subway's `_parse_stops`
(`backend/static_data.py:427`), stations and complexes (`backend/warmups.py:181`, `:189`); the
railroad, PATH, ferry and NJ Transit parses (`backend/railroad_static.py:546`,
`backend/path_static.py:535`, `backend/ferry_static.py:450`, `backend/njt_static.py:1301`); every
builder in the warmups' blocks (`backend/warmups.py:252-273`, `:309-325`, `:362-371`, `:448-473`);
NJ Transit's whole-body buffer and its inline write (`backend/njt_auth.py:716`,
`backend/njt_static.py:774`); and the default transfer's per-chunk writes
(`backend/static_shared.py:540-542`). A threaded gate still stalls the loop a little: with a 1 ms
heartbeat, `validate_njt_geometry` in its thread left longest gaps of 36.0, 45.3 and 42.1 ms over 3
runs, and `validate_njt_publication` 13.1, 6.7 and 9.9 ms (`gate_thread_gaps.py`). How long each
inline stretch holds the loop is 2.1's.

#### 2.8.7 The witnesses that still reproduce at `16d1c19`

Each ran green at `16d1c19` on 2026-11-28, hermetically (credentials blanked, `-I -B`, a fresh
`TMPDIR`), once for the inventory and once for its verification.

| Witness | Exit, time | What it printed |
| --- | --- | --- |
| `docs/reviews/audit-2026-09-05/f06_partial_startup_no_recovery.py` (F06, and A05, which has no script of its own: "VERIFIED, restating F06", ledger:421) | 0, 5 s | a partial railroad warmup reaches `ready` with Metro-North `None` after exactly 1 attempt per system and makes no further attempt across 100 shortened retry intervals; the both-fail control retried 81 times (inventory) and 84 (verification), against the ledger's 92 at `1e3e73d`, a count that moves with the machine; a partial bus build leaves 5 of 8 routes until a new startup |
| `docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py` (F07, A06's backend half) | 0, 1 s | all 6 static tasks return; `load_njt_static` ran 1 time across 40 poll cycles; a 31-day-stale (2,678,400 s) archive whose calendar has ended still serves 164 stations at HTTP 200 with `public, max-age=3600`, `/healthz` `pass` with `degraded=[]` |
| `docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs` (A06's frontend half) | 0, 4 s | 2.5.4's numbers |
| `docs/reviews/audit-2026-10-12/a09_unbounded_upstream.py` (A09) | 0, 18 s | arms 2 and 3 still stand: the real transfer and subway validator promoted a 536,871,856-byte publication, an archive of 70,005 members, and one whose `stop_times.txt` declares 2,147,483,720 expanded bytes (985:1); no byte, member-count or expanded-size ceiling exists at or below those sizes |

#### 2.8.8 `/healthz`: eleven codes

`HEALTH_DEGRADED_CODES` holds 11 codes (`backend/models.py:1358-1370`) and `HEALTH_GATING_CODES`
3 of them (`:1404-1408`): `no-feed-fresh`, `bus-route-index-failed` and `subway-static-failed`;
the handler answers 503 only for those. The codes that concern static data:

| Code | Gating | Raised when |
| --- | --- | --- |
| `bus-route-index-failed` | yes | the bus index `failed` (`backend/routes/status.py:328-329`) |
| `subway-static-failed` | yes | `subway_static_status == "failed"` (`:334-335`) |
| `subway-lines-degraded` | no | the subway is `ready` and no served route line has two points (`:821-824`); "Cleared by the next start whose lines draw, which in production is the next deploy" (`backend/models.py:1313-1314`) |
| `subway-route-unmapped` | no | the static routes-per-station index names a route outside `SUBWAY_ROUTE_GROUPS`, re-read on every call (`backend/routes/status.py:469-472`), or a decoding group has served one in this process, latched (`backend/pollers.py:646-657`) |
| `njt-schedule-behind` | no | the held schedule contradicts the trains past the 600 s hold (`backend/routes/status.py:826`, `:440-441`); "WHAT CLEARS IT ... means a redeploy" (`backend/models.py:1343-1345`) |

**No code exists for** a railroad, PATH, ferry or NJ Transit group `failed` or `loading` (railroad
"intentionally omitted", `backend/routes/status.py:332-333`); any `static_archives` field; any
archive's age; or NJ Transit's calendar end in a running process (the F07 witness's
`degraded=[]`). Production read `{"status":"pass","degraded":[]}` at 10:13:38 and 10:34:32 UTC. **Amended 2026-11-28 (Q5):** one code outside this table carries a false positive its own comment states: `observations-qualified` (`HEALTH_OBSERVATIONS_QUALIFIED`, `backend/models.py:1283`), where "a sparsely served LIRR (a late night with few trips running) can have every trip's prediction more than 600 seconds old, and then this fires on a railroad behaving normally for that hour" (`backend/models.py:1255-1257`), and the monitor's note on the code says the same (`backend/scripts/contract_monitor.py:392-394`). It is why Q5's outside poller alerts on named codes, not on any nonempty `degraded` (3.6).

#### 2.8.9 The monitor: 23 checks and one "redeploy" verdict

Run 481 (databaseId 46123612408, scheduled, attempt 1, created 2026-11-28 07:58:21 UTC, on
`018e82d`, whose `contract_monitor.py` is `16d1c19`'s) ended "2 FAIL, 3 WARN, 23 checks total":
5 upstream static checks (`subway-static`, `railroad-static`, `path-static`, `ferry-static`,
`njt-static`), 7 upstream realtime and 11 production lines (`run_all`,
`backend/scripts/contract_monitor.py:4223`). The upstream static checks run each publication
through the app's own gates on the runner; **nothing in the monitor reads `static_archives`** (the
one occurrence of the record's names is prose at `:358`), and nothing compares production's held
generation of the subway, railroad, PATH or ferry archive with upstream's. Only NJ Transit's is
compared, and only through its trains.

`production:njt-schedule` is the one check whose FAIL sentence is itself the instruction:
"production's schedule is behind NJ Transit's publication: redeploy" (`:3651`). Other FAIL
texts carry the word too. `production:healthz` FAILs on every recognized code outside
`_WARN_HEALTH_CODES` (`:332`, `:2856-2857`) and appends each reported code's note (`:2850`). All
six notes say "redeploy" (`:355-411`); the two WARN codes' notes reach a FAIL line only beside a
code that FAILs. Of the four notes on codes that FAIL, only `subway-lines-degraded`'s rests on a
running process never re-fetching: "a redeploy restores the lines only once upstream's shapes.txt
draws again" (`:356-364`). Those of `njt-mint-allowance`, `njt-mint-quota` and
`observations-qualified` say a redeploy does not fix their state (`:370`, `:378`, `:386`). An
absent `degraded` key FAILs with "Redeploy from a revision that includes it." (`:2831-2836`).

---

## 3. The design (proposed; every choice Ben owns is a question in section 5, each answered in the Decisions, 2026-11-28)

This section proposes one mechanism for the six static archives and the bus route index, built NJ
Transit first (section 6). A generation holds everything one archive's readers need and is replaced
by one assignment (3.1). Triggers decide when to look upstream (3.2). A candidate passes the gates a
cold start passes before it can be assigned (3.3), and NJ Transit's is fetched on a borrowed token
that is never minted (3.4). The operator (3.5, 3.6) and an open page (3.7) learn when a generation
changes. 3.8 puts the two witnesses of 2.6 to work, 3.9 says what a cold start does, and 3.10 holds
refreshes to one at a time and records resident memory in place of a ceiling (Amended 2026-11-28, Q6). Each proposal names the measurement behind it. Where a choice is Ben's, the subsection ends
with its question in section 5; what the body proposes without a question is listed at the head of
section 5, so a decision can reject any of it by name. **Amended 2026-11-28:** Ben answered all twenty-five questions on 2026-11-28 (the Decisions, 2026-11-28, at the end). Each sentence below that an answer changes is amended in place and marked, and each subsection's closing line names the answers.

Code is cited at `16d1c19`. Every timing and size measured for this design was taken on 2026-11-28
on one machine (Apple M2, 8 CPUs, 8,589,934,592 bytes of RAM, CPython 3.12.13), not on Railway.
"Measured for this design" below means measured there, on that date, by the scripts and commands
section 2 names at the subsection given; the instrument is repeated beside each figure, because the
same structure measures differently under tracemalloc, macOS footprint and a recursive `getsizeof`.

### 3.1 State: one immutable generation per archive

**What a refresh would meet in today's state (2.4).** Each archive's derived structures are separate
`app.state` attributes, assigned by a warmup that runs once. On success the assignment is one loop
turn: no tick of a 1 ms watcher saw a mixed set of NJ Transit's eight fields (0 of 395 ticks,
measured for this design with a 1 ms watcher over the real loader and a cached copy of NJ Transit's
public file, 2.4), and the block from `backend/warmups.py:442` to `:475` holds no await. Nothing
mixes today only because nothing is assigned twice. A refresh that reused those fields would meet
four measured facts. Polls hold a static reference across an await (five sites, below). A builder
that raises leaves the set mixed: with `build_njt_route_shapes` raising on a second warm,
`njt_static`, `njt_station_routes` and `njt_stops` were new, the other four old, the status `ready`
and the task dead with `ValueError`; with `build_njt_trip_index` raising, four new and three old
(measured for this design by raising from one builder at a time on a second warm, 2.4). The
promotion record leads the tables (below). And live state keyed by static ids outlives the tables it
was keyed by. Measured for this design on the real `_refresh_njt`, held at its own await
(`backend/feeds/njt.py:1067`) while a second warmup assigned the 2026-11-27 public file over the
committed 2026-09-01 fixture, two real publications 87 days apart set together to make the mix
visible (2.4): of the 144 boards whose ids exist in both, 100 named another station; 20 of the 164
keys the poll wrote answered 404 though their rows were in the index; 50 of the 60 trains carrying a
stop id the new table has carried a `stop_name` that is not the new table's name at that id; and
`njt_feed_health` published joined 86, checked 86 against the old trips beside the new ones.

**The generation.** The design proposes one frozen object per archive, holding every derived
structure a reader reads and nothing else, plus its identity. The fields are today's attributes,
regrouped. Counts are production's current publications, measured for this design: NJ Transit's
served form by GETs at 2026-11-28 09:47:02 UTC, the others built by the app's own loaders from the
archives production holds and found equal to production's payloads (GETs at 09:43:38 UTC for the
subway, 09:58:32 to 09:58:33 UTC for the railroads, PATH and ferry); 2.4.

| Archive key | Generation fields (today's `app.state` name) | Measured | Readers that take it |
| --- | --- | --- | --- |
| `njt` | `stops` (`njt_stops`), `station_routes` (`njt_station_routes`), `routes` (`njt_routes`), `trips` (`njt_trips`, the decode's join index), `lines` (`njt_lines`), and `stop_schedule` (`njt_stop_schedule`), which no reader reads and which stays until the branch that reads it (Amended 2026-11-28, Q14) | 164 stations; 13 routes, 18 polylines, 1,595 points; 17,461 scheduled calls | the trains poll (`backend/pollers.py:1121-1125`); `/api/njt-stops` (`backend/routes/njt.py:79-80`), `/api/njt-routes` (`:124`), `/api/njt-arrivals/{stop_id}` (`:179-188`) |
| `subway` | `stops`, `routes`, `stations`, `station_routes`, `station_complexes` | 1,488 stops (496 parents, 992 platforms); 24 routes, 35 polylines, 22,458 points; 496 stations, all 496 indexed, 444 complexes | the subway poll (`backend/pollers.py:586`, `:610`); the three subway endpoints; `/api/status` and `/healthz` (`backend/routes/status.py:469-472`, `:823`) |
| `railroad_LIRR`, `railroad_MNR` | per system: `stops`, `routes`, `station_routes` | LIRR 127 stops, 12 routes, 126 indexed; Metro-North 114, 6, 113 | the railroad poll (`backend/pollers.py:727`); the three railroad endpoints |
| `path` | `stops`, `routes`, `station_order`, `station_routes` | 13 stations; 7 routes, 14 polylines, 1,302 points; 14 orders; 13 indexed | the PATH poll (`backend/pollers.py:873`, `:933`); the three PATH endpoints |
| `ferry` | `stops`, `routes` (`ferry_routes`), `station_routes`, and the `trips` and `routes` tables of `ferry_static` that the decode joins every boat against (`backend/feeds/ferry.py:406-407`) | 50 docks; 7 routes, 14 polylines, 712 points; 485 trips | the ferry poll (`backend/pollers.py:993`); the three ferry endpoints |
| `bus` | the route-file directory and its manifest | 345 route files of 5,462,783 bytes plus a 2,260-byte manifest, from six borough archives (one build for this design, counted on disk, 2.1) | `/api/bus-route/{route_id}` (`backend/routes/buses.py:28-41`) |

AirTrain is not an archive. `data/airtrain_jfk.json` (17,696 bytes) is committed, read once in the
lifespan (`backend/main.py:295`), and changes only with a deploy, so it stays outside the refresh;
its endpoint carries the file's sha256 as its stamp (3.7, 4.4).

**The identity** each generation carries, proposed:

```python
@dataclass(frozen=True)
class ArchiveIdentity:
    archive: str                 # "njt", "subway", "railroad_LIRR", "railroad_MNR", "path", "ferry", "bus"
    sha256: str                  # of the bytes as received; for "bus", of its boroughs' sha256 values in BUS_GTFS_URLS order, a borough it lacks as None
    content: str                 # digest of (member name, CRC-32, size) read from the zip's central directory; for "bus", of its boroughs' content in BUS_GTFS_URLS order, a borough it lacks as None
    size: int                    # bytes as received
    etag: str | None             # as the publisher sent it, else None; None for "bus", whose six are its boroughs'
    last_modified: str | None    # likewise
    boroughs: dict[str, "ArchiveIdentity | None"] | None  # "bus" only: each borough archive's own identity, keyed as BUS_GTFS_URLS is, None for a borough this generation lacks; else None
    feed_version: str | None     # feed_info.txt, where the archive has one
    service_from: str | None     # YYYYMMDD, the first scheduled day (for NJ Transit, of a service some trip uses: Amended 2026-12-07, 3.3; null means Q12 (a) refuses nothing for that generation, "Open at the build" item 16)
    service_through: str | None  # YYYYMMDD, the last scheduled day
    degraded_members: dict[str, str]  # decorative members this generation lacks (3.3)
    trailing_bytes: int          # bytes after the archive's end, 0 for none: a cold start promotes them and records the count, a refresh refuses them (Q13; Amended 2026-11-28)
    built_at: float              # the builder's injected clock when it returned
    promoted_at: float           # time.time() read on the loop at the assignment, a wall-clock instant as last_promoted_at is today (set by dataclasses.replace)
```

Two of these fields need saying. `content` stands beside `sha256` because whether two downloads of
one NJ Transit publication are byte-identical is unknown: the token endpoint's headers are discarded
(`backend/njt_auth.py:715-716`) and no record holds a same-publication pair of hashes (2.2). The
ledger's 2026-11-06 pull was "dated 19:11 EST, 2026-11-07 00:11 UTC; 4,369,879 bytes ... its members
built 2026-11-06 14:25" (ledger:653), which fits a stored file and does
not prove one. A digest of each member's CRC-32 and size is equal for two zips of the same members
whatever their zip-level bytes, so the design proposes that "unchanged" means equal `content`; Step 0 (6.0, Q17) measures whether `sha256` alone would do. **Amended 2026-12-06 (Step 0, Claude's ruling, made unambiguous in Claude's pass at `2339e1e`): the recipe for `content`,** which this section left to Step 0. Open the bytes as received with `zipfile` and take every entry of the central directory, directories and repeated names included; for each, its name, its CRC-32 as 8 lowercase hex digits and its uncompressed size as an integer; sort the triples as tuples; write the sorted list as JSON, `json.dumps(triples, ensure_ascii=True, separators=(",", ":"))`, each triple a list of the name and the CRC-32 as strings and the size as a number, as in `[["a.txt","3610a686",5],["b.txt","8cdc1683",1]]`; and take the SHA-256 of that ASCII text in hex. The ruling first wrote each triple as name, tab, CRC, tab, size, newline, in UTF-8, and a member name holding a tab and a newline could then write the same text as two members (the adversarial round's F11); JSON quotes each name and escapes every character that could end it, so two different lists never write the same text, and the pass made the change before any `content` was recorded in the repository. The values PR #159's field read printed are the first recipe's and are not comparable with later ones. Two zips of the same members then have equal `content` whatever their order, compression or timestamps, one byte changed in one member changes it, and bytes `zipfile` cannot open have none. Step 0 built it as `archive_content_digest` (`backend/scripts/contract_monitor.py:1768`), written to move into `backend/static_shared.py` unchanged at Step 1, its witness pinning it against listings written by hand. **Amended 2026-12-07 (Claude's pass on PR #163, change 1): equal `content` is not enough over a damaged live copy.** `content` is read from the central directory, each member's CRC-32 and size as the directory records them, not as the member's data holds them, so a copy whose `shapes.txt` data was damaged (one byte flipped in a stored zip of the fixture, which `zipfile` then refuses to read as "Bad CRC-32") has the healthy copy's `content`. A cold start promotes such a copy with `shapes.txt` degraded and no lines drawn, and compared by `content` alone every later healthy download of the same publication read `unchanged`, so the lines stayed missing until NJ Transit republished. So a check is `unchanged` only when the `content` is equal and either the live generation names no degraded member or the download's `sha256` equals the live identity's; otherwise it goes on to the gates and the build as a changed publication does (`static_refresh.reads_unchanged`). A live generation that names no degraded member had every member it serves from read whole, its CRC checked. Where a member is degraded by the publication itself rather than by damage, a download of the same publication in other bytes was then built and promoted again, the member still degraded. **Amended 2026-12-07 (Claude's confirmation at `f8d70e4`, the pass's F1): narrowed.** A download reads `unchanged` when its `content` equals the live identity's and one of these holds: (a) the live generation names no degraded member; (b) its `sha256` equals the live identity's; (c) the decorative gate, run alone on the download, fails on a member the live generation names degraded, so the download is no better than the copy serving (`njt_static.decorative_failure`). Otherwise it goes on to the gates and the build. (c) runs only where (a) and (b) both fail, off the loop, after Q25's settle, and it runs the decorative gate alone, not the always-gate and not the framing refusals, so trailing bytes after the publication the process serves still change nothing. Why: Q17 is unanswered, so nobody knows whether two downloads of one publication are the same bytes, and if they are not, a publication whose own `shapes.txt` draws nothing was built and swapped in again at every check, or held on the rungs at about 8 downloads a period, against an endpoint whose limits nobody has recorded. A healthy copy of a damaged one passes the gate, so it still goes on and is promoted. **Amended 2026-12-09 (`claude/release2-step1-close-out`): Q17's measurement is answered, `sha256` alone would not do** (Q17, 6.0): one NJ Transit publication, `content` `15e1dcd4...`, came down as three sets of bytes in four of the monitor's runs, so arm (b)'s equal `sha256` cannot be relied on across downloads, which is the reason arm (c) exists; a live copy degraded by its own publication, the case arm (c) covers, has not been seen, and `content` is the comparison that holds. The service span and `feed_version` are read
for identity, not as gates (3.3): the app parses no `feed_info.txt` today ("No production module
parses feed_info today", `backend/scripts/contract_monitor.py:1760`), NJ Transit's `service_span`
returns only the last day (`backend/njt_static.py:682`), and the archives differ in what they carry:
the subway's feed runs 20261101 to 20270515, PATH's 20250522 to 20260601, the ferry's 20261127 to
20271231, Metro-North has no `feed_info.txt`, and NJ Transit's public file has neither
`feed_info.txt` nor `calendar.txt` (each archive read for this design on 2026-11-28, 2.2).

**The builder.** A pure function, `build(archive, path, *, now)`, returning a `Generation`. It reads
only the file at `path` (the staged download), takes the clock as an argument (NJ Transit's guard
reads today in New York from it, `backend/njt_static.py:595-607`), writes no `app.state`, opens no
socket and reads no module-path constant. That last clause changes the subway: its five loaders open
`static_data.SUBWAY_GTFS_ZIP` by module path with no parameter (`backend/static_data.py:378`,
`:449`, `:513`, `:667`, `:771`), so today a subway generation can be built only after its archive is
renamed over the live cache, and the monitor builds one by reassigning the constant
(`backend/scripts/contract_monitor.py:1681-1682`).

The builder runs in a worker thread (`asyncio.to_thread`), as the gates already do
(`backend/static_shared.py:645`, `:649`) and as the subway's two heavy loaders do
(`backend/warmups.py:180`, `:186`). That is A09's rule, which item 6 carries: "whatever runs every
few hours must not be able to stop the serving loop for as long as a cold start can"
(ledger:925-927). Inline today (2.1), NJ Transit's warmup held the loop
for 2,813.1 ms in one stall (measured for this design with a 1 ms heartbeat, the real loader over a
cached public stand-in), the rail-only shape for 2,300.7 ms (median of three runs of a mirror of the
same calls, the same heartbeat), the railroads for 716.1 ms and PATH for 377.4 ms measured alone (medians of three, 2.1's table), and PATH for 525.8 to 689.3 ms when three warmups ran together on a warm cache. A thread does not
free the loop entirely: NJ Transit's geometry gate in a thread still left gaps of 36.0 to 45.3 ms
(the same heartbeat, switch interval 0.005 s), and the subway warmup, with its heavy steps threaded,
16.3 to 18.3 ms. The design also moves NJ Transit's `dest.write_bytes(body)`, inline today after the
POST (`backend/njt_static.py:774`), into the worker with the hashing; its cost is unmeasured.

A thread cannot be stopped ("The thread cannot be stopped and finishes on its own",
`backend/static_shared.py:640-644`). So the design proposes that the refresh worker awaits each
build to its end and starts no second build beside it (3.10), with a deadline on the transfer
(`DOWNLOAD_DEADLINE_S`, 120 s, `backend/static_shared.py:523`) and none on the build. A subprocess is the alternative if a hard CPU deadline is wanted (Q16). **Amended 2026-11-28 (Q16):** the builder runs in a thread; a subprocess, the one way to a hard CPU deadline, is not taken. Q16 as posed leaned on Q6's ceiling for a build's memory, and Q6 sets none, so nothing bounds a build's memory in its thread; 3.10's record of resident memory at each build is what watches it. What follows is the case weighed. The case for one is the archive a thread cannot
bound: the A09 witness at `16d1c19` still promotes a 536,871,856-byte publication, an archive of
70,005 members and one whose `stop_times.txt` declares 2,147,483,720 expanded bytes
(`docs/reviews/audit-2026-10-12/a09_unbounded_upstream.py`, run for this design, exit 0, 2.8). The
cost of returning a generation across a process boundary is unmeasured.

**The single assignment.** When the build returns, and for NJ Transit once Q21's interlock (3.2) lets the candidate through (Amended 2026-11-28, Q21), the worker assigns on the loop, in one statement:
`app.state.static[archive] = gen`, with `promoted_at` read from `time.time()` at that statement, a
wall-clock instant as `last_promoted_at` is today (`backend/static_shared.py:483`), not the loop's
monotonic `loop.time()`. Nothing is
assigned beside it. The `*_static_status` strings the monitor reads by name (`production:statics`,
`backend/scripts/contract_monitor.py:3061-3105`) become derived: `ready` once a generation is
assigned, `loading` before the first, `failed` while a cold start has none and its last attempt
failed. NJ Transit's fourth, `not-configured`, is not derived from a generation: the cold start sets
it when there are no credentials, as today (`backend/warmups.py:405-412`, `backend/main.py:274-277`),
and hands nothing to the refresh worker, so no refresh runs behind it (4.2). Status and tables then
cannot disagree, and a builder that raises assigns nothing, so the
mixed sets above cannot form. Today promotion and memory are two steps: `last_promoted_at` is
stamped at the rename (`backend/static_shared.py:483`, called at `:693`), before the parse. Stamped
at the promotion itself, the subway's tables were assigned 894.63 ms later, with 4 loop iterations
between (one cold run of the real warmup, measured for this design by counting event-loop
iterations, 2.4); LIRR's no earlier than 9.176 s after its stamp (production's `/api/status` stamps
of 2026-11-28, 08:00:46.056 and 08:00:55.232 UTC, 2.4); and production's subway file mtime preceded
its promotion stamp by 13.058 s (`/api/status` read at 10:15:36 UTC, 2.4). With the identity inside
the generation, what `/api/status` reports and what readers read are one object.

**The reader rule.** Every reader takes the reference once, per poll or per request, and reads only
that generation: `gen = app.state.static.get("njt")`. A poll that awaited across a swap finishes on
the generation it took, which today's NJ Transit poll already does with its three arguments (in the
measurement above they were the old publication's objects after the new one was assigned). The rule
changes the five sites that hold a reference across an await today (2.4):

| Poll | Read | Await | Under the rule |
| --- | --- | --- | --- |
| NJ Transit | `njt_stops`, `njt_trips`, `njt_lines` as arguments (`backend/pollers.py:1121-1125`) | the POST (`backend/feeds/njt.py:1067`) | one `gen`, its three tables |
| subway | `subway_stops` (`backend/pollers.py:586`) | `fetch_subway_trains` (`:610`) | one `gen` |
| railroads | `railroad_stops`, both systems (`backend/pollers.py:727`) | the `asyncio.gather` inside the fetch (`backend/feeds/railroad.py:1304`) | the two railroad generations, taken together before the fetch |
| PATH | `path_stops` before the fetch (`backend/pollers.py:873`), `path_station_order` after it (`:933`) | `fetch_path_trains` (`:889`) | both from the `gen` taken before the fetch |
| ferry | `ferry_static`'s `trips` and `routes` (`backend/feeds/ferry.py:406-407`) | the TaskGroup (`backend/feeds/ferry.py:428-432`) | one `gen` |

PATH's is the one that straddles: a swap during its fetch would decode against one generation and
match identities against the next (`backend/feeds/path.py:229-231` decodes against the stops the
poll took; `backend/pollers.py:933` reads the order after the await). The request handlers have no
await (an AST pass and a grep of the route modules for this design, 2.4), so for them the rule is
one `get` at the top. The exception is `/api/bus-route/{route_id}`, which reads the index's status
before an await and its partial flag after it (`backend/routes/buses.py:28`, `:39`, `:41`); it takes
both from one bus generation.

**The live-state rule.** Live state carries the generation it was decoded under, so a route never
serves rows decoded under one generation with names from another:

| Live state | What ties it to a generation today | Under the design |
| --- | --- | --- |
| `njt_arrivals`, `feed_cache["njt"]` trains (`backend/pollers.py:1229`, `:1206`) | keyed by held stop ids; headsigns, stop names and coordinates from the held tables | carry their generation; a route joins their rows only to that generation's names; replaced whole by the next poll |
| `njt_feed_health` (`backend/pollers.py:1191-1199`) | counts of the decode against the held `trips` | carries its generation, which `/api/status` names beside the counts |
| `njt_behind_run` (`backend/pollers.py:1203`) | a run of decodes in which the held schedule contradicts the trains (`BehindRun`, `backend/feeds/njt.py:639-642`), ended only by a decode that can judge (`:648-664`) | carries its generation; a decode under another starts from no run, so `/healthz` never names a schedule the process no longer holds |
| subway and railroad position anchors (`backend/feeds/shared.py:335`, `:345-347`) | an anchor keeps its coordinates until the train's next stop changes | anchors of another generation are dropped at the first poll under the new one |
| retained trains, up to `FEED_RETENTION_MAX_S` 600 s (`backend/cache.py:104`) | deep copies carrying old coordinates and names | carry their generation; never merged into another generation's envelope; a failed subway group's dropped at the swap (Amended 2026-11-28, Q22) |
| `path_identity` (`backend/main.py:247`, `backend/pollers.py:930`) | slots keyed by route, direction and stop id; an advance needs `station_order` | a new epoch at the first poll under the new generation |
| `ferry_arrivals` (`backend/feeds/ferry.py:263-266`) | buckets keyed by the route's long name from the held table | carries its generation |
| `subway_arrivals`, `subway_arrivals_by_system`, `railroad_arrivals`, `path_arrivals` (`backend/pollers.py:444-446`) | keyed by static station or stop ids; the boards name them from the table the request reads (`backend/routes/subway.py:120`, `backend/routes/railroad.py:171`, `backend/routes/path.py:127`) | carry their generation; a board names their rows only from that generation |
| `_ARCHIVE_STATUS` (`backend/static_shared.py:440`) | a module global written at the rename, several awaits before memory changes | replaced on `/api/status` by the identity of the generation readers hold (3.5) |

On a swap the design proposes that the poll loop's sleep ends early, so the next cycle starts at
once rather than after `POLL_INTERVAL_S` (20 s, `backend/pollers.py:70`). No poll of one family
exists to wake: `_poll_feeds` runs the six refreshers of `FEED_REFRESHERS`, the buses' included
(`backend/pollers.py:1268-1275`), as one `TaskGroup` cycle and sleeps after it (`:1330`, `:1362`),
and "A CYCLE ENDS ONLY WHEN EVERY CHILD HAS ENDED" (`:1288`). So the early cycle runs all six
refreshers, and a swap during a cycle starts no second NJ Transit
poll beside the one in flight, which holds the old generation and, ending last, would overwrite the
new poll's rows (`:1206`, `:1229`). Until the first poll under the new generation lands, the rows
decoded under the old one are served only under the old generation's names, which their envelope's
stamp says (3.7). While polls succeed, old rows are served for the rest of the cycle in flight and
one more poll, each bounded by `REFRESH_DEADLINE_S` (45 s, `backend/pollers.py:108`): at most 90 s
(arithmetic over that literal). A failed poll keeps the rows it does not replace ("Last-known data
keeps being served", `backend/cache.py:239`; `backend/pollers.py:1085-1093`, `:1226-1229`; 2.4.7):
NJ Transit's whole envelope for as long as its polls fail (`backend/pollers.py:379-380`), and one
failed system of an aggregate for up to `FEED_RETENTION_MAX_S`, 600 s (`backend/cache.py:104`). The
old generation stays alive while any live row carries it (3.10). An envelope carries one stamp per
archive (4.4), so a failed subway group's retained trains of the old generation are dropped at the swap and leave the map until that group decodes (Amended 2026-11-28, Q22): they lose at most 600 s (`FEED_RETENTION_MAX_S`, `backend/cache.py:104`) of trains already shown as stale, and the envelope keeps one stamp per archive. A railroad system is its own archive and is retained whole
(`backend/pollers.py:757-771`), so its retained rows keep its old generation's stamp and no
envelope names two for it. Every count of the measured mix above is zero
under the two rules by construction; Step 1's witness has to show it.

**What the generation leaves out.** The generation drops three structures no reader reads (Amended 2026-11-28, Q14): `njt_static` whole (assigned at `backend/warmups.py:442`; read only by tests, `backend/tests/test_api.py:5609`, `:5852`), `railroad_static` (`backend/warmups.py:249`) and `path_static` (`:308`), which no app code reads (a grep at `16d1c19` for this design, 2.1). A fourth, `njt_stop_schedule` (`backend/warmups.py:471`; read only by tests, `backend/tests/test_api.py:5615`, and set by one at `:5841`), is kept until the branch that reads it, because the lifespan reserves it "for the panel era" (`backend/main.py:273`) (Amended 2026-11-28, Q14, Ben's answer). `ferry_static`'s `trips` and `routes` stay, since the decode joins against them on every poll. Measured per generation (2.1): in production's NJ Transit shape (the rail-only projection), deleting `njt_static["shapes"]` freed 50,236,023 bytes and deleting `njt_stop_schedule` 4,911,728 bytes (tracemalloc deletion deltas); what `railroad_static` holds that nothing else references is 56,535,728 bytes and what `path_static` holds 22,651,175 bytes (recursive `getsizeof` over objects no served structure shares). The two instruments differ, so the figures are not summed here. **Amended 2026-11-28 (Q14):** after Q6 the reason for dropping the three is not memory: nothing reads them, and each would be built, gated and held twice across a swap. The figures stay as measurement.

**The bus index's generation** is a directory named by its identity, written whole by the build and
swapped by reference. Today route files are rewritten one at a time into the directory that requests
read, and a route a newer publication drops keeps its old file, because the build sweeps only
`*.part` (`backend/bus_static.py:169-176`, `:225-226`). After a swap the old directory is removed
once no request holds it.

Its identity is one over six archives, so a single `etag` and `last_modified` cannot hold the
validators that a conditional GET of each borough (3.2's table) and the monitor's per-borough
comparison (3.5, 6.5) need: the six carry six different ETags, and five different Last-Modified
values from 15:14:41 to 15:14:45 UTC on 2026-10-16, Brooklyn's and Queens' both 15:14:43
(`probe_headers.py`, 2.2). The design proposes `boroughs`, one identity per borough archive keyed
as `BUS_GTFS_URLS` is (`backend/bus_static.py:57-64`), None for a borough the generation lacks,
each with its own `sha256`, `content`, `size`, `etag` and `last_modified`, published with the rest of
the identity (4.5). **Amended 2026-11-28 (Q23):** any borough's change rebuilds all six into a new whole directory, since the six publish together (below). A borough
that failed at the cold start wrote no route files, so the live directory's files plus its own
make the whole set, since "each route is operated by one division" (`backend/bus_static.py:116-118`).
A borough whose publication changed is harder: the build keeps no borough archive
(`backend/bus_static.py:211`) and the manifest records no route's borough (`:246-249`), so a route
it drops can leave only by a rebuild from all six, 54,633,368 bytes at today's sizes (2.1), or by a
manifest that records which borough wrote each route. The six Last-Modified values fall within
four seconds of each other (the stamps above), so the one change read moved all six. And today a failed borough is
logged and skipped while the other five are kept (`backend/bus_static.py:239-242`). **Amended 2026-11-28 (Q23):** a bus refresh rebuilds all six, since they publish together, and a bus refresh in which any borough fails is `failed` and keeps the live directory whole.

**The archive file on disk becomes a cache of the bytes, not the state.** The worker renames the
validated stage over `data/gtfs_static/<archive>.zip` after the assignment, not before it, and
nothing in memory reads the file again. With no volume (3.9) no later start reads it either; it is
kept for a restart that keeps the data directory, if Railway's does (unmeasured, 2.8).

**Questions this left, answered (Amended 2026-11-28):** Q6 (no memory ceiling; resident memory recorded at each build instead, 3.10), Q14 (the three dropped; `njt_stop_schedule` kept until the branch that reads it), Q16 (a thread), Q22 (dropped at the swap) and Q23 (all six rebuilt; a failed borough fails the bus refresh, the live directory kept whole).

### 3.2 Triggers

A generation is replaced only when a check finds a publication that differs from it. When to check
is answered twice in the records: F07's remedy, "Use publication changes and service validity to
select refresh times" (audit-2026-09-05.md:216), and the ledger's, "a refresh that
finds the schedule unchanged must try again soon, and `njt-schedule-behind`'s own count is the
signal that says when it is wanted" (ledger:689-691).

**One worker, one state machine per archive.** The design proposes a single refresh worker with a
queue (3.10). Each archive waits until its `next_check_at` or an evidence trigger, is checked (a
conditional GET, or for NJ Transit a download on the borrowed token), and if the check finds a
change, is validated and built off the loop; for NJ Transit the built candidate is then decoded against the trains before it is assigned (Q21, below), and no build starts until the cold start's warmups have returned or ended their first attempt and the bus build has returned (Q25, 3.10) (Amended 2026-11-28, Q21 and Q25). Each check ends in one of six outcomes (Amended 2026-11-28, Q21: `held_back` added):

| Outcome | What the worker does | Next check |
| --- | --- | --- |
| `unchanged`: a 304, or a 200 whose `content` equals the live generation's and, where the live generation names a degraded member, whose `sha256` equals the live identity's too (Amended 2026-12-07, Claude's pass on PR #163, change 1; 3.1), or on which the decorative gate, run alone, fails on a member the live generation names degraded (Amended 2026-12-07, Claude's confirmation at `f8d70e4`, F1; 3.1) | records `last_checked_at`; builds nothing | the timer, or the next rung while evidence holds |
| `promoted` | assigns (3.1), ends the poll loop's sleep so the next cycle runs at once (3.1), renames the stage; for an NJ Transit refresh, records in `interlock_counts` what the interlock judged by, both decodes' counts and the body's trip updates (3.5), or, where it had no usable trip-update body (the interlock, below), the field with `trip_updates`, `live` and `candidate` null (Amended 2026-11-28, fourth ruling, Q21), and for a cold start's promotion, which has no interlock (3.9), records it null (Amended 2026-11-28, third ruling, Q21) | the timer |
| `refused`: a gate or the builder refused the candidate | keeps the live generation; records why (3.3) | the next rung while the evidence holds (Q3: 10, 20 and 40 min, then every 60 min); otherwise the next timer tick (Q3 for NJ Transit, Q20 for a public archive that holds a generation); for a component with no generation, the warmups' rungs, 15, 30, 60 and then 300 s jittered 0.9 to 1.1, until it holds one (Q20) (Amended 2026-11-28, Q3 and Q20) |
| `failed`: transport, deadline or upstream status, a `getGTFS` usage-limit refusal included (Amended 2026-11-28, Q2); and, for NJ Transit, a fault after the download that no gate names, such as a stage that cannot be written on a full or read-only volume or a fault in the check's own code, recorded as "the check could not finish: " and the exception's type (Amended 2026-12-07, Claude's pass on PR #163, decision (a)) | keeps; records the error | the next rung while the evidence holds (Q3: 10, 20 and 40 min, then every 60 min); otherwise the next timer tick (Q3 for NJ Transit, Q20 for a public archive that holds a generation); for a component with no generation, the warmups' rungs, 15, 30, 60 and then 300 s jittered 0.9 to 1.1, until it holds one (Q20) (Amended 2026-11-28, Q3 and Q20); a usage-limit refusal climbs no rungs, evidence or not, and waits for its timer (Amended 2026-11-28, Q2) |
| `deferred`: for NJ Transit only, no token to borrow, or a borrowed token refused (3.4); counted apart from `consecutive_failures` (Q18); no memory case (Amended 2026-11-28, Q6, Q18 and 5.1 item 25) | sends nothing, or for a refused token the one `getGTFS` POST, and that token is posted once (Amended 2026-11-28, Q18) | no token: after the trains poll's next decode; a refused token: once the pollers are served a token of a different mint (Amended 2026-11-28, Q18) |
| `held_back`: for NJ Transit, the trains are in step under the live generation and not under the candidate, or neither decode can judge (the interlock, below) (Amended 2026-11-28, Q21), as where it has no trip-update body the trains poll decoded within `OBS_MAX_S` of the check (Amended 2026-11-28, fourth ruling, Q21) | keeps the live generation; records "the trains are not on this publication yet"; a good check, as `unchanged` and `promoted` are: it resets `consecutive_failures` to 0, restarts Q4's age clock and sets `held_back_since` and `held_back_content` (3.5) (Amended 2026-11-28, second ruling, Q21); records in `interlock_counts` what the interlock judged by, both decodes' counts and the body's trip updates (3.5) (Amended 2026-11-28, third ruling, Q21), or with no usable body the field with `trip_updates`, `live` and `candidate` null (Amended 2026-11-28, fourth ruling, Q21) | the next of Q3's rungs, 10, 20 and 40 min and then every 60 min; while neither decode can judge, for at most one timer period from that candidate's first hold, after which it is promoted |

**The timer, and a conditional GET.** For every archive with a public URL the check is a GET
carrying the ETag (`If-None-Match`) and Last-Modified (`If-Modified-Since`) the live generation
holds for that URL, for a bus borough its entry in `boroughs` (3.1). Every
one of the 11 URLs the app fetches answered both with 304 and no body, as did NJ Transit's public
file (curl, measured for this design 2026-11-28 09:41:50 to 09:42:41 UTC and again 10:18:07 to
10:18:22 UTC, 2.2), and httpx 0.28.1, the version the lock pins, on a client built like the app's,
carried `If-None-Match` through the ferry's 302 and through the public file's two 301s to a 304
(10:22:57 and 10:22:58 UTC, 2.2). A check that finds nothing therefore costs headers, where an
unconditional one costs the bodies: 67,157,724 bytes for one download of all eleven, 54,633,368 of
them the six bus archives (curl's received bytes, measured for this design, 2.1). Today the app
sends no validator (`backend/static_shared.py:537-538`) and stores none (a grep at `16d1c19` finds
only `backend/main.py:462-463`, about the app's own static files). A 200 is not by itself a change:
S3's ETag is the body's MD5 (9 of 9 objects, each body hashed for this design, 2.2), but PATH's
encodes size and mtime and the ferry's was not decoded, so a re-upload of the same bytes can
answer with a full body. The worker compares `content` before it builds.

**NJ Transit's check.** NJ Transit's archive comes from a POST with the token as a form field
(`backend/njt_static.py:758-774`). Whether that endpoint answers HEAD or a conditional request, or
sends any validator, is unknown (2.2). So its check is the full download on the borrowed token
(3.4), compared by `content`: one getGTFS POST of 4,369,879 bytes at the last recorded size
(ledger:653), answered in 428 ms overnight and 8.9 s at peak when probed
on 2026-08-05 (`backend/njt_static.py:139-141`), and no getToken POST. Whether getGTFS calls are
themselves metered is not recorded; the repository records only that the usage counter cannot be
read with this token (`backend/njt_auth.py:145-146`). **Amended 2026-11-28 (Q2):** a check that getGTFS answers with a usage-limit refusal is `failed` with that reason and waits for its timer; it climbs no rungs, evidence or not. Step 1's budget witness carries the case (3.4, 6.1). NJ Transit's public `rail_data.zip` answers
conditional GETs, but the design does not propose it as a trigger. It was a different publication
before November (its capture of 2026-10-22 ran through 20270313 while the monitor read the API's
service through 20270501, 2.2), it carries 1,914 light-rail trips production does not serve (counted
for this design by `route_type`, 2.2), and its Last-Modified gives only the latest change before a
fetch, so neither lag read between it and the API measures which moved first (2.2). It is evidence
for Q1, not a mechanism.

**The evidence triggers, NJ Transit's.** Beside its timer, NJ Transit's check is triggered at once
by three signals the decode holds. Each arrives on a poll that used the live token seconds before,
so a triggered check finds a token to borrow (3.4), through a hold as well, since the refresh borrows the token the pollers are being served whatever its age (Amended 2026-11-28, 5.1 item 25).

1. **The start of a behind run**: the first decode for which `schedule_behind` holds
   (`backend/feeds/njt.py:628-636`, `:660-661`), not the 600 s hold after which `/healthz` names it
   (`:606`, `:667-669`). On 2026-11-27 production's trains contradicted its schedule from 20:13:00
   UTC at the latest (record:647).
2. **The start of a MISS run** (3.8): the first decode whose misses that are not ADDED reach Q9's
   trigger, 3 or more in one decode (Amended 2026-11-28, Q9; provisional, since it rests on one snapshot, and the counts are served from Step 2 so it can be revisited). The design proposes that a MISS run, like a behind run (`backend/feeds/njt.py:648-664`),
   then holds until a decode says otherwise, so a count moving about the trigger does not trigger a
   check at each crossing (2026-11-27's 3 of 34 trains unjoined, whose ADDED share is not recorded,
   3.8, would sit at Q9's 3 only if none was ADDED); one ends only at a decode that can judge (`checked` at least 5, `backend/feeds/njt.py:599`, `:609-613`) and counts no miss that is not ADDED (Amended 2026-11-28, Q9). The 2026-11-03 shape, held trip ids that overlap the new ones nowhere,
   gives the mismatch rule nothing: on a stand-in of 50 new ids against 131 held, the app's decode
   read joined 0, checked 0, and `behind_run` returned `None` (measured for this design, 2.6); the
   code says so of itself: "WHAT IT CANNOT SEE is a schedule behind by misses alone"
   (`backend/models.py:1348-1351`).
3. **The start of a stop run** (3.8): the first decode past Q8's trigger threshold, 5 or more trips
   in one decode calling at a stop id the held table lacks, or 25% or more of the decode's measured
   pairs above 250 km/h (Amended 2026-11-28, Q8; provisional). The design
   proposes that a stop run, like a MISS run, then holds until a decode says otherwise, so a count
   moving about the threshold does not trigger a check at each crossing; one ends only at a decode in which no trip calls at a stop id the held table lacks and under 25% of its measured pairs exceed 250 km/h (Amended 2026-11-28, Q8; provisional, on one snapshot, n = 1, 3.8).

A fourth trigger serves every archive with a span: **validity**. A check is triggered at once when
today in New York first comes within 30 days of a generation's `service_through` (Amended 2026-11-28, Q19), and again when
today first passes it; otherwise the archive stays on its timer, and the trigger is not evidence
that keeps rungs going. A generation promoted already past its span is checked on its timer: PATH's
runs 20250522 to 20260601 (3.1) and its publisher has not republished since 2025-06-06 (the table
below), so a trigger that fired at every check while a span was past would never stop for it. **Amended 2026-11-28 (Q19):** the band is 30 days, and the trigger fires once per generation at each of the two crossings, the timer otherwise. **Amended 2026-12-07 (Claude's pass on PR #163, change 4):** a crossing that cannot be computed is no crossing, and the other still fires. A `service_through` of 99991231, the ordinary GTFS way to write no end, has no midnight after it in Python's calendar, and the band's 29 days before a date in January of year 1 have none either; each raised `OverflowError` on every pass of the worker's loop and at the cold start's first record, so no timer check ran again for that generation. The F07
witness held a calendar-expired NJ Transit archive at HTTP 200 across 40 poll cycles with `/healthz`
passing (`docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py`, run for this design at
`16d1c19`, exit 0, 2.8); the monitor already bands NJ Transit's span at 30 days
(`NJT_SERVICE_WARN_DAYS`, `backend/scripts/contract_monitor.py:487`, `:2066-2070`).

**Backoff.** When a triggered check finds the publication unchanged, or promotes a new one and the
trains still contradict it, the worker retries on rungs. **Amended 2026-11-28 (Q2 and Q21):** so does a check Q21's interlock holds back, on Q3's rungs, whether or not the evidence holds; and a check that getGTFS answers with a usage-limit refusal climbs none and waits for its timer. A behind, MISS or stop run that starts under a
generation the worker has just promoted takes the next rung, not a check at once, since the check
that promoted it read the publication moments before (4.3). The realtime feed can lead the schedule
endpoint: run 445 (42889072568, created 2026-11-10 19:49:15 UTC) counted 41 identity warnings
against the schedule it had just downloaded, at least 5 and at most 41 of them number mismatches
(the monitor of `4489202` counted three kinds of warning, 2.3), and the next run's download agreed
(`backend/feeds/njt.py:602-605`). From the monitor's logs (2.3), the realtime lead on 2026-11-10 was
under 32 h 10 min 48.48 s (under 23 h 11 min 32.74 s if run 444, 42775373334, created 2026-11-10
07:27:05 UTC, counts as a witness) and greater than minus 19.12 s, so a lead of zero is not
excluded; on 2026-11-27 it lay between minus 11 h 28 min 26.37 s and plus 23 h 44 min 54.22 s (plus
12 h 41 min 10.89 s if run 479, 45967989070, created 2026-11-27 08:44:18 UTC, counts). The design
proposes rungs that rise from a first rung of minutes to a ceiling no longer than the archive's own
timer period, jittered as the warmups' are (0.9 to 1.1 of the rung, `backend/warmups.py:111`), and
kept going while any of the evidence holds: a behind run is open, a MISS run is open, or a stop
run is open. The archive returns to its timer only once none holds: the
behind run ended by a decode that can judge saying in step (`backend/feeds/njt.py:662-663`), or
never begun; the MISS run ended (Q9); and the stop run ended (Q8). **Amended 2026-11-28 (Q2, Q3 and Q20):** NJ Transit's rungs are 10, 20 and 40 minutes, then every
60 minutes, 60 minutes being the ceiling, while the evidence holds; a refused or failed NJ Transit
check climbs the same rungs while the evidence holds and otherwise waits for the next timer tick
(Q3). A public archive's refused or failed check, where it holds a generation, waits for its next
timer tick, and a component with no generation is checked on the warmups' rungs, 15, 30, 60 and
then 300 s (`backend/main.py:125`, `:163-165`), jittered 0.9 to 1.1, until it holds one, and then
joins its timer (Q20). A check that getGTFS answers with a usage-limit refusal climbs no rungs (Q2).

**The other direction.** The same bounds allow the API to have moved first: on 2026-11-27 by up to
11 h 28 min 26.37 s, on 2026-11-10 by under 19.12 s (2.3's table). A check in that window, by
timer or by validity, finds a publication the trains are not on yet. It passes every gate of 3.3,
since NJ Transit's checks members, rows and the calendar's end and nothing of the trains
(`backend/njt_static.py:665-679`), and with no interlock is promoted (Amended 2026-11-28, Q21: the interlock below holds it wherever the live decode can judge, and for at most one timer period where neither decode can). The trains then contradict the new generation,
a behind run starts, and its rungs find the same publication until the realtime moves, so the
window is bounded by the API's lead. Nothing in the process returns to the generation the trains
agree with; a redeploy in that window loads the same publication, and the monitor's own decode
disagrees too, so `production:njt-schedule` WARNs rather than FAILs
(`backend/scripts/contract_monitor.py:3633-3639`). Today's process in the same window serves the
old publication rightly and is then behind from the realtime's move until a redeploy; the design
without the interlock would move the wrong window earlier and bound it by the lead (Amended 2026-11-28, Q21). On 2026-11-03's shape the wrong table
would be the new one: arm B of 2.6b, old realtime under the new table, reads 682 of 917 pairs above
160 km/h and names another station as the last stop on 63 of 90 trips. Q8's withholding covers
those names, not the positions or the boards. Whether a refresh keeps the live generation while the
trains agree with it and contradict the candidate was Q21 (Amended 2026-11-28, Q21: yes, by the interlock below).

**Amended 2026-11-28 (Q21): the interlock, built in Step 1.** Before assigning a candidate NJ
Transit generation, the worker decodes the trains poll's latest trip-update body, which
`_refresh_njt` keeps for it (4.3), against the candidate and against the live generation, with the
pure decoder in the worker's thread, so it costs no request; its time is not measured. (Amended 2026-11-28, fourth ruling, Q21: it judges only on a body the trains poll decoded within `OBS_MAX_S`, 600 s (`backend/cache.py:91`), of the check, the body's age being the check's time less the time the trains poll decoded it, which 4.3 keeps with the body.) (**Amended 2026-12-06, Step 1's rulings, item 4:** the check's time in that age is the moment the interlock takes the body, after the download and the build, not the check's start. Both instants are read on the wall clock, `time.time()`: the decode time is the `now` the trains poll hands the decoder (`backend/feeds/njt.py:1068`), and the interlock reads `time.time()` when it takes the body. A body is within the bound when its age is at most `OBS_MAX_S`, so one exactly 600 s old is within. Those are the clock and the comparison the code already uses wherever a row's age is held against `OBS_MAX_S`: the wall clock, the feed header or `time.time()` (`backend/feeds/railroad.py:433`), and `<=` for within (`backend/feeds/railroad.py:248`, `:473`, `:475`), past it being `>` (`:611`). So a body is within the bound on the terms a row is.) It keeps the
live generation, the check `held_back` with the reason "the trains are not on this publication yet", a
good check and not a failure (3.5; Amended 2026-11-28, second ruling, Q21), when the live decode can judge (`checked` at least 5,
`can_judge_schedule`, `backend/feeds/njt.py:609-613`) and is in step (the behind rule,
`schedule_behind`, does not hold for it, `:628-636`), and the candidate's decode is behind (the
same rule holds for it) or joins fewer of the body's trips than the live decode by at least 5 and
by at least one in four of the live decode's joined. When neither decode can judge, as where no body is kept or the kept one was decoded more than `OBS_MAX_S` before the check (Amended 2026-11-28, fourth ruling, Q21), it holds too,
until one can, for at most one timer period from that candidate's first hold, and then promotes. (**Amended 2026-12-11, the second adversarial round on PR #165, F7:** a check that ends before that bound without clearing the hold, `failed` or a refusal of the same content, waits no later than the bound, with a run open or not, and so does the timer the evidence falls back to; one that ends at or after it keeps its own wait, so a transfer failing at the bound is not retried at once. One late failed transfer used to push the bounded promotion up to a period past it. **Amended 2026-12-11 (Claude's second pass on PR #165, item 3):** except a usage-limit refusal, which keeps Q2's whole period through the bound, since the bound's promotion needs a download getGTFS has just refused; the check after that wait is past the bound and promotes.) A **Amended 2026-12-12 (ruling O, Claude's sixth pass on PR #165, on the sixth review round's F2 and the sixth outside review's second finding):** the period is counted from the candidate's first hold in an unbroken run of holds no decode could judge (`held_unjudged_since`), not from its first hold of any kind; a judged hold of that candidate ends the run and the count, and a later hold no decode can judge starts a new one. Q21's bound exists so that not knowing cannot keep a publication out more than one period; a judged hold is not that, and one older than a period was promoted by one stale body or one thin one. A judged hold has no bound: it lasts while the trains judge against the candidate.
held-back check is retried on Q3's rungs (**Amended 2026-12-11, Claude's pass on PR #165, item 4:** the hold's rung index climbs at each hold of one content, begins again at another's, and returns to the first only where the hold is cleared, by `unchanged`, `promoted` or a refusal of another content; `failed`, `deferred` and a refusal of the same content leave it). Q21 as posed reads "in step" by Q9's trigger, which Step 2
builds; Step 1 reads it by the counts the decode already makes (`IdentityReport`'s `joined` and
`checked`, `:572-587`), and Step 2 replaces "joins fewer" with Q9's count of misses that are not
ADDED (6.2). **Amended 2026-12-11 (Claude's pass on PR #165, item 1):** Step 2 builds that arm as a margin over the live decode. The live side stays Step 1's, a decode that can judge and is not behind; the candidate is held back when its decode is behind, or when its misses that are not ADDED exceed the live decode's by at least 3, Q9's trigger (`MISS_RUN_MIN`), so a candidate no worse than the live generation by that margin passes, and a train that misses both schedules cancels in the difference. Step 2's first build also asked the live decode to miss fewer than 3, which took a live generation that missed 3 off the live side and let through a candidate that missed every train: Claude's reproduction, three trip ids changed in the committed capture, the live decode 83 joined, 83 checked, 0 mismatches and 3 missed, a candidate with none of the capture's trip ids 0 joined and 86 missed, promoted at `df2ec8b` and held on `main`. **Amended 2026-11-28 (third ruling, Q21):** at every check in which it judges, whichever way it goes, the interlock records what it judged by in `static_archives.njt.interlock_counts`: `trip_updates`, the number of trip updates in the body it decoded, and under `live` and under `candidate` that decode's `joined`, `checked` and `number_mismatches`, three of the five keys `IdentityReport.counts()` returns and `njt_feeds` publishes (`:579-587`; `joined` and `checked` as `IdentityReport` defines them, `:561-574`; `number_mismatches` the behind rule's count, `:628-636`). It is set by a check that ends `held_back` and by an NJ Transit refresh's `promoted`, the neither-can-judge hold and the promotion after its one timer period among them, where the counts show why, `checked` under 5 in both decodes (`:609-613`). (Amended 2026-11-28, fourth ruling, Q21: where it had no usable body, it is set with `trip_updates`, `live` and `candidate` null, the field present and its three members null, which is how a reader tells "no body" from "judged nothing", where the field itself is null.) It is null when the last check judged nothing, `unchanged`, `refused`, `failed` or `deferred`, and after a cold start's promotion, since a cold start has no interlock (3.9), and always on the other archives and the bus index, which have no interlock (3.5, 4.5). From Step 2 each decode's entry gains Q9's count, as `missed`, by which the interlock then judges (6.2).

**The margin, with its evidence.** **Amended 2026-11-28 (second ruling, Q21): provisional**, as Q8's and Q9's numbers are: it is the behind rule's floor and share carried over by the reasoning below, and no difference has been measured between the trips two decodes of one trip-update body join; Step 2 replaces its "joins fewer" arm with Q9's count of misses that are not ADDED, which is provisional in its own right (3.8). The margin is revisable as Q8's and Q9's numbers are, since its counts are served (Amended 2026-11-28, third ruling, Q21): from Step 1, `static_archives.njt.interlock_counts` carries both decodes' `joined`, `checked` and `number_mismatches` and the body's trip updates at every check in which the interlock judges (above; 3.5), its three members null where it had no usable body, which measures no margin (Amended 2026-11-28, fourth ruling, Q21), and Step 1's watch reads it at each check of a lead, the margin's first measurement (6.1). 5 and one in four are the behind rule's own floor and share
(`SCHEDULE_BEHIND_MIN_MISMATCHES = 5` and `SCHEDULE_BEHIND_ONE_IN = 4`, `:599-600`), whose comment
gives both arms their work: "the floor keeps a quiet night's one or two from being a share, and the
share keeps a handful in a full feed from being a floor" (`:591-593`). So a difference the behind
rule would call noise is noise here too. Against a current schedule there is no difference to
count: in every steady-state measurement the misses were ADDED trips and 0 were not (3.8's table,
2.6a), and an ADDED trip, keyed `njt:<entity.id>` (`:853-858`), misses both decodes alike. A
publication the trains are not on, with no trip id in common, joins none of them, as 50 of 50
missed on 2026-11-03's stand-in (2.6a); and joining none meets the margin whenever the live decode
can judge, since judging takes 5 checked trips and a decode checks only a trip it joined (`checked`
needs the join, `:814`; arithmetic over the two rules). A publication whose ids are numbered afresh
joins and contradicts, which is the behind arm (1.1.2, 1.1.3). A publication boundary crossed
between the realtime and static downloads shows as "a handful of misses"
(`backend/scripts/gen_njt_rt_fixture.py:174-176`), a count nothing here measures, and the share is
what keeps a handful from being a floor. The reason it is built in Step 1, not Step 2: as first
written, Step 1 alone could adopt NJ Transit's next schedule before the trains are on it and have no
way back, since a Redeploy would load the same file, and today's process, which never refreshes, is
right in that window.

**A component that failed at the cold start** has no generation, and its archive is checked on the
failure rungs, the warmups' rungs of 15, 30, 60 and then 300 s (`backend/main.py:125`, `:163-165`), jittered 0.9 to 1.1 (`backend/warmups.py:111`), until it holds one, and only then joins its timer (Amended 2026-11-28, Q20), so the process recovers it without a
deploy. That is F06's acceptance, "recovers
without a deployment" (audit-2026-09-05.md:206), and A05's. Today a railroad system
that failed is never retried once the other reached `ready` (`backend/warmups.py:226`; the F06
witness, `docs/reviews/audit-2026-09-05/f06_partial_startup_no_recovery.py`, run for this design at
`16d1c19`: 1 attempt per system across 100 shortened intervals, 2.8). Section 6 builds it in Step 4.
A whole archive that fails at the cold start keeps its warmup's own loop, 15, 30, 60 and then 300 s
(`backend/main.py:163-165`), since 4.2 hands an archive to the worker only where its warmup returns
after a success; the failure rungs are for what a warmup leaves behind, a railroad system or a bus
borough.

**The cadence each timer has to meet (2.2), for Q2.** The monitor sees a change only when a field it
prints changes (2.2), so "visible" below undercounts. **Amended 2026-11-28 (Q2): the timers.** Every
public archive is checked hourly, jittered 0.9 to 1.1 (`backend/warmups.py:111`), 264 conditional
GETs a day for the 11 URLs (24 times 11, arithmetic), each a 304 with no body while nothing changes;
NJ Transit every 6 hours, four full downloads a day, 17,479,516 bytes at the 2026-11-07 size (4
times 4,369,879 bytes, ledger:653; Q2's arithmetic). The table is the cadence they were weighed
against. **Amended 2026-12-06, Step 1's rulings, item 1 of "Open at the build": NJ Transit's timer runs from a check's end.** After a timer check, `next_check_at` is its `last_checked_at`, the instant that check ended (item 2), plus the period, 6 hours, not jittered (4.10); a held-back check's next is its end plus the rung, 10, 20 or 40 min and then 60, jittered 0.9 to 1.1 as the rungs above are; and the cold start's assignment, the archive's first `promoted` check (3.9), is the end the first period runs from. So a download and a build that take minutes move the next check back by as long, and `last_checked_at` reads older than one period only while a check that fell due is in flight.

| Archive | Changes visible to the monitor, runs 400 to 481 (812.28 h) | Last-Modified, read 2026-11-28 | A check costs |
| --- | --- | --- | --- |
| NJ Transit (the API) | 6 dated changes and 1 dated only to runs 425 to 434; from 2026-11-10 on, no two visible changes less than 24.09 h apart (2.2) | none sent | one getGTFS POST, no getToken |
| subway | 1, between run 410 (40693489876, created 2026-10-28 13:06:47 UTC) and run 411 (40781701629, 22:39:58 UTC) | 2026-10-28 16:39:52 UTC | a 304 |
| LIRR, Metro-North | 0 | 2026-11-25 22:10:39 and 2026-11-26 17:30:32 UTC, both inside the window | a 304 each |
| PATH | 0 | 2025-06-06 17:54:51 UTC | a 304 |
| ferry | 1, between run 424 (41399145027, created 2026-11-02 06:19:05 UTC) and run 425 (41531218367, 21:45:18 UTC) | 2026-11-27 06:25:01 UTC | a 304 |
| bus, six archives | no monitor line | 2026-10-16 15:14:41 to 15:14:45 UTC | six 304s |

The process the 2026-11-28 Redeploy replaced had held its archives since 2026-11-23 02:29 UTC
(deployment record 7988955096) through the LIRR, Metro-North and ferry uploads above; whether their bytes changed from what it held is unknown (GitHub's deployment statuses, read for this design, 2.1; the uploads, 2.2).

**Questions this left, answered (Amended 2026-11-28):** Q1 (both, the MISS share counted as
evidence), Q2 (public archives hourly, NJ Transit every 6 hours, a usage-limit refusal `failed` with
no rungs), Q3 (10, 20 and 40 minutes, then every 60), Q20 (the warmups' rungs for a component with
no generation; the timer for a public archive's refused or failed check), Q19 (30 days, once at each
crossing), Q21 (the interlock, built in Step 1, its check `held_back`; Amended 2026-11-28, second ruling, Q21: a good check, its margin provisional; Amended 2026-11-28, third ruling, Q21: its counts served in `interlock_counts`, so the margin is revisable by them; Amended 2026-11-28, fourth ruling, Q21: it judges only on a body decoded within `OBS_MAX_S`, no usable body being a case in which neither decode can judge, and a `refused` check of another `content` ends a hold); the evidence thresholds and the
ends of a stop or a MISS run were Q8's and Q9's, answered provisionally (3.8).

### 3.3 Validation

A refresh runs, on the staged bytes and before the builder, every gate a cold start runs: the
always-gate (`backend/static_shared.py:645`), the decorative gate where the archive has one (the
subway's and NJ Transit's `shapes.txt`, the railroads' `stop_times.txt`, handed to `staged_fetch` at
`backend/static_data.py:313`, `backend/njt_static.py:839` and `backend/railroad_static.py:195`; PATH
and the ferry pass none, `backend/path_static.py:137-145`, `backend/ferry_static.py:130-145`), and,
inside NJ Transit's always-gate, its service-date guard (`backend/njt_static.py:669-679`). A refresh
never promotes what a cold start would refuse.

**The decorative gate in replacing mode.** The two-mode rule decides by whether a cache that draws
is there to keep (`backend/static_shared.py:647-664`). If one is, a publication whose decorative
member fails is refused; if none is, the publication is promoted with the member recorded as
degraded, "since nothing is lost" (`:598-605`). For a refresh the thing to keep is the live
generation, so the design proposes that `cache_serves` means "the live generation's decorative
member draws" (its `degraded_members` does not name it). In the ordinary case that is replacing
mode, and a decorative failure refuses. When the live generation was itself promoted without its
lines, a publication no worse is promoted, as the rule promotes one over no cache today.

**A refused or failed refresh keeps the live generation untouched**, because nothing was assigned,
and records why on its archive (3.5). The worker writes that record itself, outside `staged_fetch`,
so an attempt cut off by a deadline is recorded too. Today a deadline that expires inside
`staged_fetch` arrives as a `CancelledError`, which skips `_record`
(`backend/static_shared.py:665-670`): with a 0.05 s outer deadline around a 0.3 s validator the
archive's record held no entry at all (measured for this design, 2.8). A builder that raises is a
refusal (3.1). Two subway loaders do not raise: `load_subway_stations` returns `{}` and
`load_subway_route_shapes` returns `[]` on any exception (`backend/static_data.py:453-455`,
`:543-545`; 2.4.2). Both read members the gate has just read with the same parsers
(`backend/static_data.py:164-168`, `:254`), so, where the gate passed, only a transient fault reaches them; reused in a
builder, such a fault would promote, over a live generation of 496 stations and 35 polylines
(3.1's table), one with no station markers or no lines, the second the replacement F08 names
("Bad subway geometry can replace known-good geometry", audit-2026-09-05.md:220), with
`degraded_members` empty because the gate passed. Its `content` would equal the publication's, so
every later check would read `unchanged` and build nothing until the MTA republished (once in runs
400 to 481, 3.2's table). The design proposes that in a refresh a lenient loader's empty result
is a refusal, `load_subway_route_shapes`' only for a `shapes.txt` the gate passed, since by design
an archive whose `shapes.txt` fails the geometry gate can be promoted with that loader returning
`[]` (`backend/static_data.py:503-509`). The subway's unreadable-cache arm, which unlinks the live cache on a parse error at
load (`backend/static_data.py:291-300`), has nothing to unlink under the design: the builder reads
the stage.

**Two gaps the measurement found, posed and not fixed as first written, are closed in a refresh by Q12 (a) and Q13 (Amended 2026-11-28).**

1. **A publication not yet in service is accepted.** NJ Transit's guard refuses a calendar that has
   ended and has no earliest-date or runs-today check (`backend/njt_static.py:669-679`). With the
   committed fixture shifted 132 days (span 20261228 to 20270910, 0 services scheduled today), the
   real `validate_njt_publication` accepted it at the real clock (measured for this design, 2.8); a
   calendar whose only added day was 20270127, with today 20261128, was accepted too (the same). A
   refresh that promoted such a publication would hold a schedule with no service on the day it was
   promoted. **Amended 2026-11-28 (Q12 (a)):** a refresh refuses a candidate that schedules no
   service on today's Eastern date while the live generation does; the cold start's rule is
   unchanged. **Amended 2026-12-07 (Claude's pass on PR #163, changes 2 and 3):** on both sides a day counts only when some trip references a service active on it. The calendar the build kept was the union of every `service_id`'s days, so one `calendar_dates.txt` row for today under a `service_id` no trip references made a candidate with no train today read as one with service. `service_from` moves with it, since it is the first day that calendar answers yes for (6.1's choice); `service_through` does not, since it is the gate's own span (4.1), the one a cold start's calendar guard judges over every service. And the date is read again at the assignment: the gates judge on the Eastern date at their own instant, the build and the interlock come between them and the assignment, and where the Eastern date at the assignment differs, Q12 (a) is judged again on the new date before assigning, on the candidate's calendar as built. A candidate with no service on it while the live generation has is `refused`. **Amended 2026-12-07 (the pass's second review, F2 and F5):** the second look judges both rules that read the date, first the always-gate's service-date guard on the candidate's own span, then Q12 (a), each by the one function the gate itself calls (`njt_static.schedule_expired`, `no_service_today`), since this section's first rule is that a refresh never promotes what a cold start would refuse: without it, a candidate whose last service day was the gates' date was promoted after midnight wherever the live generation runs no train on the new day, and a cold start at that instant refuses it as expired. Such a refusal comes after the interlock judged the candidate, so it publishes the counts it judged by, as the third ruling has `interlock_counts` record them at every check in which it judges. On both sides a trips.txt row counts whether or not stop_times.txt gives it a call, as the rule reads ("some trip references"), and a trip with no `service_id` references none (the second review's F3 and F4, accepted as built in Claude's confirmation at `f8d70e4`: "Open at the build", items 15 and 16). Where no trip names a readable `service_id`, the generation's `service_from` reads null, and Q12 (a) refuses nothing for that generation.
2. **A complete archive with trailing bytes is accepted.** Through the real `validate_archive` with
   `validate_njt_publication`, 65,535 trailing zero bytes were accepted and 65,536 refused, on the
   public stand-in and on the zipped fixture alike, and the 33-byte `{"errorMessage":"Invalid
   token."}` was accepted (a binary search for this design, 2.7). A cut body never is: every strict
   prefix checked was refused, 73,001 of 73,001 of the public stand-in and 79,091 of 79,091 of the
   zipped fixture (2.7). Under `content` (3.1) trailing bytes do not change an archive's identity.
   **Amended 2026-11-28 (Q13):** a refresh, where a generation is held, refuses a download with
   bytes after the archive's end; a cold start keeps promoting it and records the count in the identity's
   `trailing_bytes` (3.1), since refusing it there serves no NJ Transit. **Amended 2026-12-06, Step 1's rulings, items 5 and 12:** a check reaches no `content` exactly when `zipfile` on the running interpreter cannot open the bytes, so where that bound lies is the interpreter's, and no test pins it ("Open at the build", items 5 and 12). A candidate `zipfile` opens has a `content`, and with bytes after its end it is refused under Q13 with that `content` known.

**Amended 2026-12-06, Step 1's rulings, items 13 and 14: two more refusals in a refresh, found by Step 0's second review (F2, F3) rather than by this design's measurement.** Both are judged with the cold start's gates, after `unchanged` is ruled out.

3. **Bytes before the archive's start (Amended 2026-12-06, Step 1's rulings, item 13).** In a refresh, a candidate whose first member does not start at byte 0 is `refused`, "bytes before the archive's start", its `content` known; a cold start promotes it as today. ("Open at the build", item 13, says how it is detected.)
4. **A member named twice (Amended 2026-12-06, Step 1's rulings, item 14).** In a refresh, a candidate whose central directory names a member twice is `refused`, "a member name appears twice", its `content` known; a cold start promotes it as today. The digest keeps its recipe (3.1). **Amended 2026-12-07 (Claude's pass on PR #163, change 5):** whether `zipfile` reads a repeated name depends on its shape and on the interpreter. Two whole entries, each with its own local header and data, read on CPython 3.12.3 and 3.12.13 alike, so this rule decides them everywhere. Two central-directory entries pointing at one local header read on 3.12.13; on 3.12.3 `zipfile` refuses to read the member, "Overlapped entries: 'stops.txt' (possible zip bomb)", so the cold start's own gate refuses it first, in a refresh and at a cold start alike, as "invalid archive: stops.txt is not readable (BadZipFile: Overlapped entries: 'stops.txt' (possible zip bomb))".

**A held generation past its own span.** What the process serves when its generation's service has
ended and no accepted replacement exists is not changed by this design. Today it serves it: the F07
witness's expired archive answered `/api/njt-stops` with 164 stations at HTTP 200 under `public,
max-age=3600` while `/healthz` passed (2.8), where a cold start would refuse it. **Amended 2026-11-28 (Q12 (b) and Q4):** the
process keeps serving the live generation under Q4's code, `static-refresh-failing` (3.5), with the
service end on `/api/status` (`generation.service_through`), because an empty NJ Transit names no
station at all.

**Questions this left, answered (Amended 2026-11-28):** Q12 ((a) yes, in a refresh only; (b) yes, under Q4's code), Q13 (yes, in a refresh) and Q4 (`static-refresh-failing`, 3.5).

### 3.4 Budget: borrow, never mint

**The rule as recorded, and what the code does.** The ledger states it twice: "A refresh reuses the
live token (item 6), so it costs no mint" (ledger:693-694), and "NJ
Transit's refresh reuses the live token rather than minting, since a refresh that mints spends the
budget item 1 exists to protect" (`:927-929`). Today's path does not keep it (2.7). The static
download goes through `njt_post` (`backend/njt_static.py:773`) on the process-wide `TOKEN_CACHE`
(`backend/njt_auth.py:1348`, chosen at `:1417`), whose `get` mints when the token is absent or past
`MAX_TOKEN_AGE_S` (12 h, `:302`), and whose one re-mint branch follows a refusal of a token that is
not fresh (`:1451-1456`). Through the unwrapped shipped chain on a local fake token server (measured
for this design with a witness script whose every request went to 127.0.0.1, 2.7), a refresh sent 0
getToken POSTs on a token 6 h old and 1 s under the ceiling, 1 at the ceiling, 1 on an accepted
token refused, and 2 in one attempt, the most the code allows (`get` at `:1432` and `:1455` only). A
mint cancelled by its caller's deadline stays counted against the allowance, which is spent before the POST (`:1274`), and opens a 600 s hold (`:1281-1296`); the code's comment says the POST "had most likely gone out and been charged" (`:1284-1285`), and whether NJ Transit charges it is unknown (below). On the
fake, 3 getToken POSTs where the ceiling alone takes 2 (2.7). At today's deadlines (120 s for the
transfer, 45 s for the trains poll, 20 s for an alerts fetch) a poller meets that case first, and
the path left to a refresh alone is a re-mint begun late in its 120 s window (2.7).

**The proposal.** The refresh never calls `get(_mint)`. It borrows (Amended 2026-11-28, 5.1 item 25
and Q18): it reads the token the pollers are being served, the one `_live_token` would return
(`backend/njt_auth.py:1022-1033`) outside a hold, and while a hold runs the one `get()` serves
whatever its age (`_serve_through_cooldown`, `:1087-1098`, reached at `:1252-1256`), and posts with
it once. If there is none, or the post is refused, the check ends `deferred` (3.2), and a token
getGTFS has refused is posted once only: the next post waits for a token of a different mint. A
check that getGTFS answers with a usage-limit refusal is `failed` with that reason, waits for its
timer and climbs no rungs (Amended 2026-11-28, Q2). Nothing else happens: no mint, no
`invalidate`, no `confirm`. The trains poll calls `get` itself
every `POLL_INTERVAL_S` (20 s) while NJ Transit is ready (`backend/feeds/njt.py:1066-1067`;
`backend/pollers.py:1095`); it spends the mint it would spend anyway, or meets the same refusal and
re-mints once as it does today, and the refresh borrows the new token after that poll. Not
confirming matters as much as not minting: `confirm` runs on any 200 before the body is validated
(`backend/njt_auth.py:1434-1436`), so today a truncated close-delimited 200 counts as the token's
acceptance (2.7); a borrowed post leaves the token's state as the pollers left it. The refresh's
getToken count is then zero by construction, not by timing, and the refresh-specific +1 of 2.7
cannot happen, because a refresh never holds a mint in flight for its deadline to cancel.
**Amended 2026-11-28 (Q18):** if only getGTFS refuses a token the trains poll keeps using, the
refresh does not re-post it after each decode; it waits for a token of a different mint. Without
that rule it would re-post once a poll cycle until the token aged out, about 2,160 posts in 12 h at
20 s (`MAX_TOKEN_AGE_S`, 12 h or 43,200 s, `backend/njt_auth.py:302`, over
`POLL_INTERVAL_S`, 20 s, `backend/pollers.py:70`; arithmetic), to an endpoint whose limits are recorded nowhere.

**Amended 2026-11-28 (5.1 item 25, reversed): one variant was proposed against, and is taken.**
While a hold runs the cache serves its token whatever its age
(`backend/njt_auth.py:1087-1098`, `:1252-1256`), and a refresh on that over-age token sent 0
getToken POSTs (2.7). As first written the rule above did not borrow through a hold, so a refresh
deferred until the hold ended, which for an allowance or quota hold is the next Eastern midnight
plus 60 s (`backend/njt_auth.py:1107-1112`, `:1164-1165`); in the allowance case measured,
23,972.5 s of the hold remained, a length set by the hour that run's clock read
(`m9_token_during_refresh.py` starts its fake wall clock at the real `time.time()`, its line 247).
The refresh now borrows it: the pollers use that same token throughout a hold, borrowing it mints
nothing, and sitting the hold out only delays a schedule the trains may already be on. Q18's
posted-once rule keeps the refresh from re-posting a token the download endpoint refuses.

**What a download can meet mid-transfer**, measured for this design on the local fake (2.7; the
`Content-Length` and close-delimited cuts were repeated, cut at a third, with the real 3,295,223-byte public stand-in as the body, `v9_witness.py` case V4; the chunked cut ran on the 79,091-byte zipped fixture only, and the trailing invalid-token JSON was checked against the public archive by the validator alone):

| Case | Outcome | Token after | Promoted |
| --- | --- | --- | --- |
| 200 with `Content-Length`, connection cut part way | `NjtUpstreamError` (`RemoteProtocolError`) | kept, no hold, 0 getToken | no; stage removed |
| 200 chunked, cut with no last chunk | the same | kept | no |
| 200 close-delimited, cut | staged as a 200, then refused: "not a readable zip archive" | kept, and today `confirm` has already run | no |
| 200, the whole archive, then the invalid-token JSON | accepted | kept | yes, with 33 trailing bytes (3.3), today; **Amended 2026-11-28 (Q13):** a refresh refuses it, and a cold start promotes it and records the bytes |
| the token killed after half the body, the connection cut, a poll beside it (E1) | `NjtUpstreamError` at 0.407 s | the poll re-minted once | no |
| the same with the body finished (E2) | ok at 1.048 s | the poll re-minted once | yes |
| 6,000 bytes in 300-byte pieces 0.3 s apart under a 1.5 s deadline (T7) | `TimeoutError` at 1.503 s | kept | no |

Over a promoted cache the three cuts left it byte-identical (2.7). `REQUEST_TIMEOUT_S` (30 s,
`backend/njt_auth.py:254`) bounds each read, not the request: 3,000 bytes in ten pieces 0.3 s apart
passed a 1.0 s timeout in 2.728 s (2.7). The bound on the whole transfer is the
`asyncio.timeout(deadline_s)` around the POST (`backend/njt_static.py:772`), 120 s by default.

**The proof.** Step 1 is accepted only with a witness that counts getToken POSTs on a local fake
token server through the shipped chain, in the pattern of the witness 2.7 used: every request to
127.0.0.1 behind a host guard, the credentials asserted empty before fakes are set in-process. It
prints the count per case, and must show:

- 0 getToken POSTs from the refresh on a token under the ceiling;
- at the ceiling outside a hold, the refresh deferring and the next poll sending the 1 POST it sends today (Amended 2026-11-28, 5.1 item 25: "outside a hold");
- an over-age token served through an allowance hold: the refresh borrows it and sends 0 getToken POSTs, the shape of `m9_token_during_refresh.py`'s case R5b (Amended 2026-11-28, 5.1 item 25);
- a token refused on getGTFS: the refresh sends nothing more, and the poll re-mints once;
- two decodes on one token refused on getGTFS: one getGTFS POST, the next post only on a token of a different mint (Amended 2026-11-28, Q18);
- a token killed mid-download under `Content-Length`, chunked and close-delimited framing: each
  check refused or failed, the live generation byte-identical, and 0 POSTs from the refresh;
- the trailing-bytes case refused in a refresh, the live generation byte-identical (Amended 2026-11-28, Q13);
- a refresh whose transfer deadline expires, with no mint of its own in flight to cancel;
- getGTFS answering a usage-limit refusal: the check `failed` with that reason, waiting for its timer and climbing no rungs while evidence holds, and 0 getToken POSTs (Amended 2026-11-28, Q2).

Its named mutations, each a one-line change the witness must catch: a refresh that calls
`get(_mint)`, one that calls `invalidate` on a refusal, one that calls `confirm` on its 200, and one that re-posts a token getGTFS refused after the trains poll's next decode (Amended 2026-11-28, Q18). `confirm` changes nothing on a token a poll has already seen accepted (`backend/njt_auth.py:1227-1231`), so the witness catches that mutation only if the close-delimited cut also runs on a borrowed token no poll has yet seen accepted. 6.1 carries the nine cases, that run and the four mutations (Amended 2026-11-28, Q2, Q18 and 5.1 item 25).

**What remains unknown about NJ Transit's server** (2.2, 2.7; none of it probed, by rule): the
token's lifetime; whether an expiry is checked only at request start (E2) or can end a transfer in
flight (E1); how getGTFS frames its body, which decides whether a cut raises or is staged; whether
an abandoned getToken POST is charged; whether getGTFS answers HEAD, sends a validator or is
metered, and what it answers at a usage limit (Amended 2026-11-28, Q2: the witness models it on getToken's "Daily usage limit" refusal, `backend/njt_auth.py:140-143`); and whether two downloads of one publication are byte-identical (Amended 2026-12-09: not always, Q17's answer in 6.0; and getGTFS sent neither `ETag` nor `Last-Modified` on any of runs 496 and 498 to 501, the runs from 496 on that downloaded it).

**Questions this left, answered (Amended 2026-11-28):** none of its own. Q2's NJ Transit period is 6 hours, weighed against the metering unknown, with a usage-limit refusal `failed`; the borrow through a hold is taken (5.1 item 25, reversed); and a deferral is counted apart from `consecutive_failures`, a refused token posted once (Q18).

### 3.5 What the operator sees

F07's remedy asks the process to "Report snapshot version, loaded time, valid-through date and next
refresh" (audit-2026-09-05.md:216). Today `/api/status` serves `static_archives`
(`backend/routes/status.py:224`) with four fields per archive (`backend/static_shared.py:456-465`;
`StaticArchiveStatus`, `backend/models.py:993-1017`), and none names a publication: there is no
ETag, Last-Modified, hash, `feed_version` or span anywhere in the app's record (a grep at `16d1c19`
for this design, 2.8). A key appears once its archive has been downloaded in this process, or once a cached check found the cache without its decorative member
(`backend/models.py:1168-1170`; `backend/static_shared.py:468-471`), so a boot over a warm cache whose members all draw publishes `{}` (the F07 witness, 2.8),
and the bus index has no key at all.

**`/api/status`.** The design proposes, per archive and for the bus index, from the cold start's
first assignment on:

| Field of `static_archives.<archive>` | Today | Proposed |
| --- | --- | --- |
| `last_promoted_at` | the rename (`backend/static_shared.py:483`, at `:693`), before the parse | the assignment: equal to `generation.promoted_at` |
| `last_download_error`, `failed_downloads` | the last download, and failures since a promotion | kept as they are |
| `degraded_members` | the module record's, written by a promotion or a cached check | the held generation's own |
| `generation` | none | the identity of 3.1 for the generation readers hold: F07's version (`content`, `sha256`), loaded time (`promoted_at`) and valid-through date (`service_through`) |
| `last_checked_at` | none | when the last check ended |
| `last_check` | none | `unchanged`, `promoted`, `refused`, `failed`, `deferred` or `held_back` (3.2; Q18, Q21); `deferred` is NJ Transit's only, no token to borrow or a borrowed token refused, with no memory case (Amended 2026-11-28, Q6, Q18 and Q21) |
| `held_back_since` | none | for NJ Transit, when Q21's interlock first held back the candidate `held_back_content` names: kept while later checks hold back the same `content`, and taken from the new check when one holds back a different `content`, since a changed publication is a new candidate judged afresh; the neither-can-judge bound's one timer period runs from it (3.2); null when no hold is current, a hold ending at an `unchanged` or `promoted` check and at a `refused` check whose candidate's `content` is known and differs from `held_back_content` (the next row; Amended 2026-11-28, fourth ruling, Q21), and so always for the other archives and the bus index, which have no interlock (Amended 2026-11-28, second ruling, Q21) **Amended 2026-12-12 (ruling O):** the bound now runs from `held_unjudged_since`, not from this field, which stays the candidate's first hold of any kind, served as before. |
| `held_back_content` | none | for NJ Transit, that candidate's `content` (3.1); a check that ends `held_back` sets it with `held_back_since`, one that ends `unchanged` or `promoted` clears both to null, and so does a `refused` check whose candidate's `content` is known and differs from `held_back_content`, since a changed publication is a new candidate, the state after it `refused` with no hold (4.10) (Amended 2026-11-28, fourth ruling, Q21); a check that cannot tell, `failed`, `deferred`, a `refused` check that reached no `content` and a `refused` check of the same `content`, Q12 (a)'s refusal of the held-back candidate on a later date among them (Amended 2026-11-28, fourth ruling, Q21), in which the interlock judges no candidate, leaves both as they were (Amended 2026-11-28, second ruling, Q21) |
| `held_unjudged_since` | none | for NJ Transit, when the current run of holds no decode could judge began: the candidate's first hold in an unbroken run of such holds, from which the neither-can-judge bound's one timer period runs (3.2); null where the hold on record was judged or there is none, so the read shows which kind of hold stands and when its bound falls; cleared with the hold and by a judged hold (Amended 2026-12-12, ruling O, Claude's sixth pass on PR #165) |
| `interlock_counts` | none | for NJ Transit, what Q21's interlock judged by at the last check: `trip_updates`, the number of trip updates in the body it decoded (the trains poll's latest trip-update body, 3.2, and only one it decoded within `OBS_MAX_S`, 600 s, `backend/cache.py:91`, of the check, 4.3; Amended 2026-11-28, fourth ruling, Q21), and under `live` and under `candidate` that decode's `joined`, `checked` and `number_mismatches`, three of the five keys of `IdentityReport.counts()` (`backend/feeds/njt.py:579-587`) under the names `njt_feeds` publishes (`backend/models.py:898-900`); set at every check in which the interlock judges, whichever way it goes, a check that ends `held_back` and an NJ Transit refresh's `promoted`, the neither-can-judge hold and the promotion after its one timer period included, where the counts show why, `checked` under 5 in both decodes (`can_judge_schedule`, `backend/feeds/njt.py:609-613`); where it had no such body, none or one decoded more than `OBS_MAX_S` before the check, neither decode can judge, the bounded hold applies as 3.2 has it, and the field is set with `trip_updates`, `live` and `candidate` null, which is how a reader tells "no body" from "judged nothing", where the field itself is null (Amended 2026-11-28, fourth ruling, Q21); null when the last check judged nothing, `unchanged`, `refused`, `failed`, `deferred` or a cold start's promotion, since a cold start has no interlock (3.9); always null for the other archives and the bus index, which have no interlock; from Step 2 each decode's entry gains Q9's count, as `missed`, by which the interlock then judges (6.2) (Amended 2026-11-28, third ruling, Q21) |
| `last_check_trigger` | none | `cold-start`, `timer`, `behind`, `miss`, `stop` or `validity` |
| `last_refresh_error` | none | the reason, sanitized as `describe_failure` sanitizes today (`backend/static_shared.py:498-510`) |
| `consecutive_failures` | none | refused and failed checks since the last good check, `unchanged`, `promoted` or `held_back`, so a check Q21's interlock holds back resets it to 0; a deferral does not count (Q18) and does not reset it (Amended 2026-11-28, second ruling, Q21) |
| `next_check_at` | none | the timer or the rung: F07's next refresh |
| `last_build_memory` | none | for the last check that built, the process's resident memory before and after the build and its high-water mark before and after, read on Linux from `/proc/self/status` (`VmRSS` and `VmHWM`, in kB as that file prints them), null where the file is absent (Amended 2026-11-28, Q6; 3.10) |

`njt_feeds` gains the generation its counts were decoded under (3.1) and the counts of 3.8.

**Amended 2026-12-06, Step 1's rulings, item 12:** `/api/status` gains one field beside `static_archives`, the interpreter's version (`sys.version`), so the day-one read records production's patch release, which decides where its `zipfile` stops looking for an archive's end record ("Open at the build", item 12).

**`/healthz`.** One new code, degraded and never gating, raised when an archive's checks have been
refused or have failed past a band, and when NJ Transit's held generation has passed its own
`service_through` with no accepted replacement (3.3). **Amended 2026-11-28 (Q4 and Q18):** the code
is `static-refresh-failing`, raised once an archive's `consecutive_failures` reaches 3 or its last
good check, `unchanged`, `promoted` or `held_back` (Amended 2026-11-28, second ruling, Q21), is older than three of its timer periods: 3 h for a public
archive at Q2's hour and 18 h for NJ Transit at 6 h (arithmetic). The age arm leaves out only time
under a hold that `njt-mint-allowance` or `njt-mint-quota` already names; time deferred outside
such a hold counts, for no token or a refused one, so a getGTFS that refused every new token raises
the code at three timer periods instead of deferring unseen. **Amended 2026-11-28 (second ruling, Q21):** a check Q21's interlock holds back, `held_back`, is a good check, as `unchanged` and `promoted` are: it restarts the age arm's clock and resets `consecutive_failures` to 0, one definition for both arms, so a lead raises no code by either arm, as Q21's recommendation has it. The code says the refresh cannot complete its checks, and a held-back check completed them: it downloaded, passed the gates, built and judged, so counting its time would raise the code, the one Q5's poller watches (3.6), on a refresh doing its job. Four things bound the interlock's hold instead. The trains: once they move, the live decode is behind or the candidate no longer joins fewer, and the next check promotes. The publisher: a changed publication is a new candidate, judged afresh. (Amended 2026-11-28, fourth ruling, Q21: where a gate or the builder refuses it once its `content` is known (3.1), its `refused` check ends the hold all the same, clearing `held_back_since` and `held_back_content`, the table above.) The neither-can-judge bound: one timer period from that candidate's first hold, which `held_back_since` records (3.2). And the live generation's own `service_through`, this code's arm for NJ Transit's generation past its span (Q12 (b), 3.3), which the second ruling leaves as it was. The interlock's hold shows on `/api/status` as `held_back_since` and `held_back_content` (the table above), with what each check that ends `held_back` judged by in `interlock_counts` (Amended 2026-11-28, third ruling, Q21), and in the monitor's WARN (below); the hold itself raises no code and FAILs no line.
Today no code reads any `static_archives`
field or any archive's age (2.8). There are 11 codes, 3 of them gating
(`backend/models.py:1358-1370`, `:1404-1408`), and only a gating code turns the probe's 200 into a
503 (`backend/routes/status.py:828`, `:853`). The case for never gating is the one the code already
makes for every NJ Transit code: Railway reads the probe while a build is promoted, and "gating
would refuse the very build that fixes it" (`backend/models.py:1353-1355`). **Amended 2026-11-28 (Q4):** the name and the
band are those above, and `production:healthz` WARNs rather than FAILs on the code in a run whose own upstream static line refuses the same archive (4.6).

**The words that say "redeploy".** A redeploy stops being the fix, so the texts that prescribe it
change. `njt-schedule-behind`'s comment says "WHAT CLEARS IT ... means a redeploy"
(`backend/models.py:1343-1345`). The monitor's `production:njt-schedule` FAILs with "production's
schedule is behind NJ Transit's publication: redeploy" (`backend/scripts/contract_monitor.py:3651`),
its two WARNs reason from what "a redeploy would" do (`:3637-3638`, `:3644-3646`), and its note on
the code says "production:njt-schedule says whether a redeploy fixes it" (`:404-410`). The design
proposes that the FAIL reads "the refresh did not take" and names production's
`static_archives.njt.last_check`, `last_checked_at` and `last_refresh_error`, so a red run says what
the process tried; against a production that publishes no refresh fields (a revision before the
build) it keeps today's words. **Amended 2026-11-28 (fourth ruling, Q21):** that FAIL, in either words, is what licenses the runbook's Redeploy for NJ Transit's refresh, and nothing else does (4.10). **Superseded 2026-12-12 by ruling L (Ben's decision, Claude's fifth pass on PR #165): nothing licenses a Redeploy for NJ Transit's refresh; it is Ben's recorded decision (4.10's amendment of that date, 6.2's record of the fifth pass).**

**A new monitor check: production's held generation against upstream, for every archive.** Today the
only comparison of production with upstream is NJ Transit's trains against its schedule. For the
other archives the monitor parses upstream with the app's own parsers and compares nothing with what
production holds: its production section reads only `/api/status`, `/healthz`, `/api/njt-routes` and
one subway board (`backend/scripts/contract_monitor.py:2714`, `:2719`, `:2725`, `:2731`), and
nothing in the monitor reads `static_archives`: its one mention is prose
(`backend/scripts/contract_monitor.py:358`). Each run already downloads six of the archives on its
five static lines, NJ Transit's on its one token (`_NjtToken`, `:2074-2097`), so computing each
one's `content` costs no request and no mint. The bus archives, which the monitor does not download,
are S3 objects whose ETag is the body's MD5, so a conditional GET of each with the ETag production holds for that borough (`generation.boroughs`, 3.1) compares them, answering 304 with no body while they match. The design proposes the verdict: PASS when production's `generation.content` equals the run's; FAIL when they differ and production checked that archive after the run's download yet holds a generation promoted before it ("the refresh did not take", with `last_check`), or its last check was `refused` or `failed` with no hold in force (`held_back_since` null; Amended 2026-11-28, fourth ruling, Q21), or it has not checked for more than one of its periods, taken at the jitter's longest: 66 min for a public archive (Q2's hour jittered 0.9 to 1.1; 60 times 1.1, arithmetic) and 6 h for NJ Transit (Amended 2026-11-28, Q2); otherwise WARN, either when production's generation was promoted after the run's download ("upstream moved during the run"; the runner's clock is set against Railway's here, and their skew is not measured) or when production's last check, within its period, came before the run's download ("production has not checked since"). **Amended 2026-11-28 (Q21):** the first FAIL arm leaves out an NJ Transit check production last recorded as `held_back`, and with it any NJ Transit difference while a hold is in force, `held_back_since` not null, whatever `last_check` reads, unless the arm for a check overdue by more than one period is met, whose verdict then is left open below (Amended 2026-11-28, fourth ruling, Q21): that difference WARNs, with "the trains are not on this publication yet", since Q21's interlock is keeping out a publication the trains are not on and a Redeploy is not its case unless `production:njt-schedule` FAILs (4.10; Amended 2026-11-28, fourth ruling, Q21). **Amended 2026-11-28 (second ruling, Q21):** the WARN prints since when, production's `static_archives.njt.held_back_since`, and `last_check` (Amended 2026-11-28, fourth ruling, Q21), and stays a WARN however long the hold has lasted: a held-back check is a good check (above), so the hold raises no code and FAILs no line, `production:healthz` included. The FAIL arms for a `refused` or `failed` last check, and the first FAIL arm, apply only with no hold in force, so that the deploy read, the runbook and the verdict say one thing, and what needs a hand is still caught twice: `production:njt-schedule` FAILs once the trains are on a publication production lacks, and `production:healthz` FAILs on `static-refresh-failing` at three failures (Q4's 3 `consecutive_failures`, which the `refused` and `failed` checks under a hold count and only a good check resets, the table above, so that those checks and not the hold raise the code), or, as Q4 decided, WARNs in a run whose `njt-static` line refuses the same publication, a line that then FAILs the run itself (4.6; `backend/scripts/contract_monitor.py:2378-2379`) (Amended 2026-11-28, fourth ruling, Q21). Whether the arm for a check overdue by more than one period, which reads `last_checked_at` and not `last_check`, FAILs while a hold is in force is left open at the build (Amended 2026-11-28, fourth ruling, Q21). Step 0's line (6.0), the run printing the identity of what it downloaded, is the first half of this check.

**Questions this left, answered (Amended 2026-11-28):** Q4 (`static-refresh-failing`, degraded and never gating, its age arm narrowed by Q18's backstop) and Q17 (yes, Step 0 first). **Amended 2026-11-28 (second ruling, Q21):** Q4's good check includes a check Q21's interlock holds back, for both arms, and `held_back_since` and `held_back_content` show the hold. **Amended 2026-11-28 (third ruling, Q21):** `interlock_counts` shows what the interlock judged by, at every check in which it judges. **Amended 2026-11-28 (fourth ruling, Q21):** a `refused` check of another `content` ends a hold; a check with no trip-update body the trains poll decoded within `OBS_MAX_S` is one neither decode can judge, `interlock_counts` set with its three members null; and while a hold is in force a difference WARNs whatever `last_check` reads, printing `held_back_since` and `last_check`, whether the arm for a check overdue by more than one period FAILs then being open at the build.

### 3.6 How the operator is told

A red run alone is not enough, by 1.3: when Ben answered at 2026-11-28 12:43:47 UTC (07:43:47 Eastern), neither GitHub email had arrived, at least 15 h 18 min 0 s after run 480 ended and at least 4 h 44 min 54 s after run 481 ended, and which account GitHub notifies for a scheduled workflow is not measured. Nothing on the platform reads `/healthz` once a deploy is
live (`backend/models.py:1376-1383`), and "nothing reads `/healthz` on a schedule except the
monitor" (record:666). On 2026-11-27 the probe carried
`njt-schedule-behind` by 20:23:00 UTC (15:23:00 Eastern; record:648), 1 h 2 min 44 s before run 480's FAIL line at 21:25:44 UTC (record:652), and still carried it on run 481's read (record:692), because a
thin night's decode neither ends nor lengthens a behind run (`backend/feeds/njt.py:651-658`). And the monitor runs 2.182 times a day, not the four its cron asks for, its scheduled runs a median 11 h 5 min 56 s apart and at most 16 h 9 min 49 s (1.2).

| Option | What it would have caught on 2026-11-27 | Its delay is bounded by | What it needs | What it cannot see |
| --- | --- | --- | --- | --- |
| (a) a push from the monitor on any FAIL | run 480's FAIL at 21:25:44 UTC | the run cadence: median gap 11 h 5 min 56 s, longest 16 h 9 min 49 s | a workflow step and a secret for a push service; **Amended 2026-11-28 (Q5):** the service is ntfy, Ben's choice, and the secret is its topic | anything between runs |
| (b) an external poller of `/healthz` that alerts on a nonempty `degraded`; **Amended 2026-11-28 (Q5):** on named codes, `njt-schedule-behind` now and `static-refresh-failing` once it exists | the code by 20:23:00 UTC, which was `njt-schedule-behind` | its own period | an outside service that reads the body: a degraded code rides a 200 (`backend/routes/status.py:853`) | what only the monitor compares, production against upstream (3.5) |
| (c) a GitHub issue opened on FAIL | run 480's FAIL | the run cadence | `issues: write`, where the workflow grants only `contents: read` and says "There is deliberately no issue-creation or other automation here" (`.github/workflows/contract-monitor.yml:14-15`, `:38-39`) | anything between runs; its notice rides GitHub's notifications, the path 1.3 could not measure |
| (d) Railway's own alerts | nothing: Railway reads the probe only while promoting and restarts only on a process exit (`backend/models.py:1376-1383`) | none applies | the plan's alert features, unread (the Railway CLI is logged out) | a degraded code in a live process |

The recommendation Q5 carries is (b) first, set up by Ben outside the repository, and then (a). On the one incident where both signals existed, the probe said so an hour before the monitor's run and held the code through the night; (a) carries what the probe cannot, the monitor's comparisons with upstream, including 3.5's new check, and a push to a channel Ben chooses avoids GitHub's routing question entirely, where (c) rides it. (a) is recommended as its own small branch, before Step 1: the alarm's gap exists whether
or not anything refreshes, and the record's note already says "For its own branch; no fix here" (record:619).

**Amended 2026-11-28 (Q5): the decision.** (b) An outside poller of `/healthz`, set up by Ben
outside the repository, alerting on named codes, not on any nonempty `degraded`:
`njt-schedule-behind` now and `static-refresh-failing` once it exists, because
`observations-qualified`'s known false positive on a sparsely served LIRR night (2.8.8) would teach
its reader to ignore it. (a) A push from the monitor on FAIL, on its own small branch before Step 1
and not one of section 6's six steps, through ntfy, Ben's choice; its topic is held as a repository
secret and never written in the repository, a log, a pull request or a commit message, because on
ntfy's public server a topic's name is its only protection (docs.ntfy.sh, read by Claude on
2026-11-28). The message, the test and what a failed push does belong to that branch's own prompt.
Its limit, plainly: (a) alerts at the monitor's cadence, the median 11 h 5 min 56 s of 1.2, so (b)
is what shortens the alarm and (a) is what makes its last step certain. (c) and (d) are not taken,
for this table's reasons.

**Amended 2026-12-06 (Q5): (a) is built**, on its own small branch before Step 1 as decided,
`claude/monitor-ntfy-push`. When the monitor's job fails, its last step (`if: failure()`,
`continue-on-error`, a two-minute timeout) runs `backend/scripts/monitor_push.py`, which imports
only the standard library, on `python3`, and posts one message to ntfy.sh: the run's FAIL lines as
`name: detail` in the monitor's order, each detail cut at 600 characters, the whole within 3,000
bytes of UTF-8 with whole lines dropped from the end and counted, and the run's URL last and as the
click target; titled `nyc-transit-live monitor: N FAIL`, priority 4, tag `warning`. A job that
failed after checkout and before the monitor wrote its FAILs pushes `nyc-transit-live monitor: did
not finish`, a failed checkout pushes nothing (the script is not on the runner yet), nor does a job
that fails before any step runs, and a WARN is never pushed. The topic
is the repository secret `NTFY_TOPIC`, which Ben sets by hand, and it travels only inside the JSON
body posted to `https://ntfy.sh/`. A push that cannot be sent changes and hides nothing about the
run, and holds it open at most the step's two minutes: at most two attempts, the second only after
no response, a 429 or a 5xx. A dispatch with `push_test`
ticked runs no check and ends red on purpose, so that the push is seen working in the real job
without a real failure. What ntfy's documentation says of it (docs.ntfy.sh/publish), read on this branch on 2026-12-06, where it agrees with Claude's read of the same day: to publish as JSON "you must PUT/POST to the ntfy root URL, not to the topic URL", with `topic` the one required field; priority 4 is `high`; "Each message can be up to 4,096 bytes long. Longer messages are treated as attachments"; "On ntfy.sh, the daily message limit is 250"; messages are cached 12 hours by default; a title is limited to 1 KB and all tags to 512 bytes, past which the request is rejected with HTTP 400; and a topic name is up to 64 of `[-_A-Za-z0-9]`. Not yet seen working: Ben's first push-test run after the merge, and the
first real FAIL after it, are recorded in the ledger by the docs commit that follows them. **Amended 2026-12-06 (`claude/lock-closure`):** seen working, in runs 493 and 494, two dispatches on `63efc47` with `push_test` ticked, each of which printed `monitor push: sent 'nyc-transit-live monitor: TEST push' (HTTP 200)`, and Ben's phone alerted both times by his report; the first real FAIL after the merge is still to come (the ledger's alarm note). (Amended 2026-12-09: it was run 495, refused, the paragraph below; the first delivered was run 496's, in the paragraph "seen working, as far as the runs go" below.) Its
limit is the one above: it alerts at the monitor's cadence, so (b) remains what shortens the alarm.

**Amended 2026-12-06 (`claude/monitor-alarm-fallback`): the push's limit, measured, and a second route.** The first real FAIL after (a)'s merge, run 495 (id 47624370420, scheduled, attempt 1, on `63efc47`, created 07:44:55 UTC), failed on `FAIL  production:healthz: degraded: feed-content-stale`, and its push step logged `##[warning]monitor push: nothing sent: HTTP 429, then HTTP 429` and `##[error]Process completed with exit code 1.`, yet read `success`, because of `continue-on-error` (its log, read on this branch). The cause, from ntfy's documentation and Claude's reads of the same day as Claude's brief for this branch records them: ntfy.sh identifies an anonymous sender by IP address and allows each address 250 messages a day, and GitHub's hosted runners send from addresses shared with other projects. At 13:51 UTC a publish from Claude's own shared address was refused the same way, HTTP 429 with `Retry-After` 32646 and the messages allowance at 0 of 250; at 15:20 UTC, from a different address, the same publish got HTTP 200 with `ratelimit: "requests";r=59;t=5`, `ratelimit: "messages";r=218;t=81666`, `ratelimit-policy: "requests";q=60;w=300` and `ratelimit-policy: "messages";q=250;w=86400`. So whether a push goes depends on which address the runner drew, and a retry five seconds later cannot help when the wait is hours; runs 493 and 494 drew addresses with allowance left. Ben chose a GitHub issue as the push's fallback on 2026-12-06, as that brief records; a paid ntfy plan was the alternative. Built on this branch: the push step has no `continue-on-error`, so a push not delivered shows red; a refusal's line names `Retry-After`, `RateLimit` and `RateLimit-Policy`, each through a strict character allowlist, scrubbed of the topic and cut at 100 characters; the one retry waits out a `Retry-After` of 30 s or less, is skipped past 30 s, and keeps the 5 s wait when there is none; and a push with no topic set now fails as well, Ben's answer to this branch's question on 2026-12-06, so that a deleted secret cannot silence both routes. When the push step failed, `backend/scripts/monitor_issue.py` (standard library only) opens an issue assigned to the repository's owner (`GITHUB_REPOSITORY_OWNER`) whose body mentions them, links the run and gives the FAIL lines inside a code fence longer than any backtick run in them; while an alarm issue it opened is still open it comments there instead, finding it by its author and a hidden first line rather than a label; the owner closes it when the failure is dealt with. The job gains `issues: write` beside `contents: read`, the step gets the job's `GITHUB_TOKEN` and no other secret, and a dispatch with `issue_test` ticked runs no check, sends no push and opens a TEST issue that is never taken for the alarm issue. This is (c) of the table above, built as (a)'s fallback rather than as a channel of its own, and its notice rides GitHub's notifications, the path 1.3 could not measure, here through GitHub Mobile, whose settings list "Direct mentions" and "Assignments to issues or pull requests" among the events it can push (docs.github.com, read on this branch on 2026-12-06). Not yet seen working: Ben's `issue_test` dispatch after the merge. (Amended 2026-12-09: it was run 497, in the paragraph "seen working, as far as the runs go" below.)

**Amended 2026-12-06 (`claude/monitor-upstream-quiet`): an upstream-only failure is quiet.** Since about 05:54 UTC on 2026-12-06 the LIRR's public feed has published in snapshots about ten minutes apart, with no vehicle records. Production polls it correctly and raised `feed-content-stale`, so every scheduled run was red on `production:healthz` and pushed (a) at high priority for something no deploy can fix, and the line named no feed. Run 496 (id 47699033744, scheduled, on `23aaff0`, created 20:39:56 UTC; its log, read on this branch) printed `PASS  railroad-realtime: 2 feeds decoded, direction inference ran; LIRR header 208s old, newest entity clock 208s old` beside `FAIL  production:healthz: degraded: feed-content-stale`, and its push went: `monitor push: sent 'nyc-transit-live monitor: 1 FAIL' (HTTP 200)`. Claude's read at 01:53 UTC on 2026-12-07, as Claude's brief for this branch records it: three fetches 8 s apart byte-identical, the header and the newest trip-update clock both 01:51:06 UTC, 107 trip updates and 0 vehicles; production's `feeds.railroads` at `age_s` 11.1 and `feed_age_s` 171.9; `/api/railroads` LIRR positions all 0, Metro-North 27 reported. A run is UPSTREAM-ONLY when all of these hold: `production:healthz` is its only FAIL; that line's failing codes are exactly `feed-content-stale`, with no unrecognized code; for every feed `/api/status` serves with content past the app's own cutoff (`cache.FEED_STALE_AFTER_S`, 90 s, imported, so the monitor holds no threshold of its own), production's poll is fresh and carries no error (the feed's `last_error` and its family block's `failed`); and the monitor's own read of that upstream in the same run also finds its content past that cutoff, while production holds content no older than that read (its content clock, `fetched_at` less `feed_age_s`, not before the header the monitor read; the adversarial round's F1, so that a production stuck behind a stale upstream stays loud). Where the monitor has no such read of a stale feed, the run is not upstream-only: only the subway's eight group headers and the LIRR's header are read that way today, so a stale PATH, ferry, NJ Transit or bus feed stays loud. One pure function, `upstream_only` in `backend/scripts/contract_monitor.py`, decides it and returns its reasons. Ben chose quiet for it, as that brief records: the run stays red and its lines are unchanged; the push file gains the verdict and the feeds it names, and only for such a run, so a loud run's file and push are byte for byte what they were; (a) sends it at ntfy's priority 2, `low`, titled `nyc-transit-live monitor: upstream only: ` and the feeds (`railroads (LIRR)` for run 496's shape); and (c), the issue fallback, makes no request for it, prints one line and exits 0, so such a run whose push is not delivered, a deleted `NTFY_TOPIC` included, reaches neither route, and its red push step is what shows it. So that the verdict can be read on its face, `production:healthz` now names, whenever it reports `feed-content-stale`, each feed past the cutoff with its poll age and its content age, and for the railroads the system, read off `/api/railroads` only then; a name outside the app's closed sets is counted, never quoted. The workflow is unchanged, so the issue step still runs only when the push step failed. Not yet seen working: the first scheduled run on the merged revision while the LIRR's feed stays as it is. (Amended 2026-12-09: it was run 498, the next paragraph.)

**Amended 2026-12-09 (`claude/release2-step1-close-out`): seen working, as far as the runs go.** (a) delivered on its own on runs 496 ([47699033744](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47699033744), `monitor push: sent 'nyc-transit-live monitor: 1 FAIL' (HTTP 200)`) and 501 ([48293274513](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/48293274513), the same line), and by Ben's report each reached his phone (about 3:40 p.m. Eastern on 2026-12-06 and 6:38 a.m. on 2026-12-09). The fallback, (c): Ben's `issue_test` dispatch after its merge was run 497 ([47726982560](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47726982560), 2026-12-07 01:08:07 UTC, 2026-12-06 20:08:07 Eastern, on `e96e4cc`), which printed `monitor issue: opened #161 'TEST nyc-transit-live monitor: a test run, nothing failed', assigned to rosenfieldben`; issue #161 was assigned to him, mentioned him, and was closed by him at 01:16:14 UTC (20:16:14 Eastern on 2026-12-06), and GitHub's notification reached his phone, by his report. The quiet push: the first scheduled run on the merged revision, run 498 ([47780650381](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47780650381), created 2026-12-07 08:28:20 UTC, 03:28:20 Eastern, on `80e68a7`), printed `FAIL  production:healthz: degraded: feed-content-stale; content past the app's 90s cutoff: railroads (LIRR) polled 14.6s ago with content 120.6s old` and `monitor push: sent 'nyc-transit-live monitor: upstream only: railroads (LIRR)' (HTTP 200)`, the title (a) gives only its priority-2 push, and the issue step was skipped; by Ben's report an ntfy notification reached him at 3:28 a.m. Eastern. Not yet seen: a real refusal followed by a real issue. The LIRR's snapshots without vehicle records ended between runs 498 and 499: production drew no LIRR position on run 498 and reported 26 on run 499 (`production:railroad-positions`; the ledger's record under its live list), and run 499 was green.

**The poller's record.** When (b) exists, this subsection records its service, its interval and the
codes it watches. Not yet recorded (Amended 2026-11-28, Q5).

**Questions this left, answered (Amended 2026-11-28):** Q5 ((b) on named codes, outside the repository; (a) on ntfy, the topic a secret, on its own branch before Step 1; (c) and (d) not taken).

### 3.7 The page

**Every static-derived endpoint and every live envelope carries the stamp of the generation or
generations it was built from**: a prefix of each generation's `content`, per archive. This is the
stamp the records owe the page: F07's remedy, "Let clients detect changed static versions and update
their registries safely" (audit-2026-09-05.md:216); A06's repair, "generation/version
identifiers ... ensure browsers discover changed static generations"
(ledger:267); the release table's "generation-aware frontend reload"
(`:375`); and Stage MR3's follow-up, which the code carries as "A FOLLOW-UP, NOT A FIX: a version
stamp on the static-derived endpoints" (`frontend/systems/shared.js:2147-2149`), though the question that follow-up asks, whether a payload predates a field, is the build's, and a stamp of the publication does not answer it (4.7). F06 owes the reload
rather than the stamp: stations and routes that "appear in an already-open browser without a manual
reload" (audit-2026-09-05.md:206). A live envelope's stamp is the generation its rows
were decoded under (3.1), not the newest one, so a page first sees a new stamp on the poll whose
rows are new, and its tables and the rows change together. The stamp rides a response header on the
static endpoints, so their bodies keep the bare-list shape clients read (`backend/routes/njt.py:87`,
`:124`), and a body field on the envelopes and boards.

**Stamped URLs keep `max-age=3600` safe.** Today 11 of the 12 static-derived endpoints are served
`public, max-age=3600` with no validator, and `/api/bus-route/{route_id}` with no Cache-Control at
all (read from production for this design on 2026-11-28, the last, `/api/path-routes`, at 12:50:27
UTC, 2.5; `backend/cache.py:373`, `backend/routes/airtrain.py:22`). So a reload within the hour can
take an old table from the HTTP cache, which the code records in its own words: a returning rider
"runs this code on yesterday's payload" (`frontend/helpers.js:360-362`). The design proposes two
URLs per static endpoint. The bare one is served `no-cache` with an ETag that covers the body as well as the publication, the stamp joined to a hash of the serialized payload, so a reload
revalidates for a bodiless 304, as the page's own scripts already do (`backend/main.py:456-470`), and a deploy that changes what an endpoint builds from the same archive changes the ETag, as a deployed change to a script changes the ETag StaticFiles sets for it (`backend/main.py:462-464`). An ETag of the stamp alone would answer 304 to a body built by older code until the publisher next changed the archive, where today `max-age=3600` bounds that at an hour, and deploys have changed static payloads over an unchanged archive: `e22f8bf` left NJ Transit's routeless stops out of `/api/njt-stops`, `fc65a74` gave NJ Transit's routes payload a `short_name`, and `92636bc` gave `/api/subway-stops` its `complex_id` (`git show` of each). The
stamped one (`?g=<stamp>`) is served `public, max-age=3600` as today, which stays safe across publications because a new generation is a new URL. It names the publication and not the build, so after a deploy that changes a payload it can serve the older body for up to an hour, as every static URL can today. A stamped request naming a generation the process no longer holds is answered with the live generation under `no-cache`, its stamp beside it. The page boots on the bare URLs, since it holds no stamp yet, and fetches
every later table at the stamped URL a live envelope names.

**The reload.** When a poll's stamp for an archive differs from the stamp of the page's tables for
that archive, the page refetches the archive's static endpoints and replaces its registries in one
assignment, as the backend does, and silently, saying nothing on any surface (Amended 2026-11-28, Q7). A stamp for an archive the page's tables did not carry counts as a
change, which is F06's case: a page that booted while Metro-North was failing holds railroad
tables without it. Today the page refetches no static endpoint once it has loaded it (2.5). The eleven loaders run once each through
`retryUntil`, which returns for good on its first usable answer (`frontend/map.js:281-291`,
`frontend/helpers.js:5480`). `njtStopCoords` is a `const` Map filled per station and never cleared
(`frontend/systems/njt.js:54`, `:162`). The station registry only grows
(`frontend/systems/shared.js:2808`, `:2816`). Each arrivals URL is built once from a static id
(`frontend/systems/njt.js:166`, `frontend/systems/subway.js:575`,
`frontend/systems/railroad.js:231-233`, `frontend/systems/path.js:106`,
`frontend/systems/ferry.js:94`). And the one fetch that bypasses the HTTP cache,
`fetchRoutesPayload`'s `cache: "reload"` (`frontend/systems/shared.js:2174`), fires only when a
field is missing from every entry, so a changed publication with the same fields never triggers it.
The A06 frontend witness measured the whole: 11 of 11 loaders made 0 requests in 25 simulated hours
while the backend restarted into a changed publication, and 0 of the changed coordinates reached the
map (`docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs`, run for this design at `16d1c19`,
exit 0, 2.5). The design's acceptance is that witness reversed.

**Joins only within one generation.** The page joins a live row to a table only when their stamps
agree: the NJ Transit glide (`frontend/systems/njt.js:478`), the "Also here" crosslink keyed `NJT|<id>` (`frontend/systems/njt.js:377`), and each system's route index, names and
colours (2.5). The station-alert join keyed `system|stationId`
(`frontend/helpers.js:5229-5235`), through which NJ Transit's live alerts land on the page's held
stop ids (2.5), compares a stamp too (Amended 2026-11-28, Q24): `AlertFeed` carries, per system, the stamp of the generation the server holds (4.4), though an alert's stops are the publisher's raw `informed_entity` ids (`backend/feeds/alerts.py:349-354`), which no generation resolves (2.4.7). The page joins a system's alerts to its stations only while its own stamp for that system matches (Amended 2026-12-16, item 38: a stamped table joins no `AlertFeed` that names no stamp for its archive, and an `AlertFeed` naming none joins only a table that names none); while the stamps differ it leaves that system's alerts off its stations until the reload lands, since an alert on another station misleads where one left off only omits. So an NJ Transit alert naming a renumbered stop no longer lands on the station the old table held under that id (2.5.3): it is left off until the reload lands. The limit Q24 states stays: while the server itself holds a schedule behind the publisher, the stamps agree and the join is as exposed as today. An envelope whose stamp the page does not hold is drawn where the server placed it,
as a glide miss is today (`frontend/helpers.js:4787-4788`), until the reload lands. And each live
request that names a static id carries the stamp of the table the id came from
(`/api/njt-arrivals/{stop_id}?g=<stamp>`); the design proposes that the server answers a stamp other
than its rows' generation as stale rather than joining the id. A tab then never opens a board for an
id that now names another station: of the 172 ids production served from the 2026-11-01 archive, 101
named another station in the 2026-11-06 publication and 22 were gone
(ledger:610).

**Questions this left, answered (Amended 2026-11-28):** Q7 (silently: no words on any surface) and
Q24 (yes: `AlertFeed` stamped per system, a system's alerts joined only while the stamps match).

**Amended 2026-12-13 (Step 3's rulings, Open at the build items 17 to 31).** "A prefix of each
generation's `content`" is its first 16 hexadecimal digits, lowercase, and AirTrain's stamp the same
of the sha256 of `data/airtrain_jfk.json`'s bytes as read at startup, one function making both
(`static_shared.stamp`, item 17). "A response header" is `X-Static-Generations`, `archive=stamp`
pairs joined by a comma and a space, and "a body field" is `static_generations`, keyed by archive on
`AlertFeed` too (item 18). `g` is an endpoint's stamps joined by a hyphen; any `g` other than the
live one, malformed ones included, is answered with the live generation under `no-cache`, and `g` is
never reflected (item 19). The bare URL's ETag is the stamp and 16 hexadecimal digits of the body's
sha256, compared weakly, a match answered 304 with no body, the bytes and the ETag made once per
generation (item 20). "Answers ... as stale" is HTTP 409 under `no-store`, after the never-filled 503
and before the 404, and a board asked with no `g` is answered as before (item 23). The reload is per
loader: each table takes the stamp its own answer named, and a join reading two tables needs both
(item 24); a loader not yet loaded is not behind, and an archive no envelope names is unchanged
(item 25); one request per loader per envelope stamp, an answer naming another stamp being the
server's word (item 26); "replaces its registries in one assignment" is built, then swapped, an
empty or unusable answer replacing nothing (item 27); an open board moves to the same station,
matched by system and name and never by id alone, and one whose station is gone closes by the
rider's own close (item 28); "saying nothing" is measured on the three live regions (item 29); and a
fault in the stamp costs riders nothing (item 30). Q24's window is longer than "until the reload
lands" where NJ Transit's trains poll fails after a swap: the page's tables follow the rows, not the
server, so its alerts stay off its stations for as long as the rows trail (6.3, Known gaps at merge).

### 3.8 The two witnesses as guards and triggers

Both are NJ Transit's, read off the trains poll's own decode; neither needs a request.

**The MISS: a trip update whose trip id is present and absent from the held trips.** Today it is
counted nowhere that is served. The decode forms `joined` and `checked` and never the number running
(`backend/feeds/njt.py:930`, `:951-952`, `:1004`); `njt_feeds` has no miss or running count
(`backend/models.py:884-902`); and the miss is deliberately not a warning: "warning on ADDED would
train the operator to ignore the signal that matters" (`backend/feeds/njt.py:769-770`). An ADDED
trip carries an empty trip id and is keyed `njt:<entity.id>` (`backend/feeds/njt.py:853-858`; 40 of
40 ADDED trip updates in the committed capture and a recorded one, 2.6), so in every update measured the id alone told a stale miss from an
ADDED train. The id is not the relationship, though: an ADDED trip that carried a trip id would read as a miss. Measured for this design (2.6):

| Shape | Non-ADDED misses |
| --- | --- |
| 2026-11-03, a stand-in: 50 realtime ids of 1 to 4 digits against 131 held ids of 7 | 50 of 50; the decode joined 0 and checked 0, and no behind run began |
| 2026-11-03, production's trains at 2026-11-07 00:19 UTC (PR #137's body) | 56 of 56, none of them ADDED: every one matched the new `trips.txt` on its trip id, which an ADDED train's `njt:` key cannot |
| 2026-11-22, 50 sampled trips (`backend/tests/fixtures/njt_drift_2026-11-22.json`) | 8 of 50 (16.0%); per poll, at train level, 5 of 37 (13.5%) to 6 of 36 (16.7%) |
| 2026-11-27, production's wire at 20:24:02 UTC (record:649) | 3 of 34 trains unjoined (8.8%), whether ADDED not recorded |
| steady state: the committed pair, a recorded 164-update live capture, five production reads | 0 in every one; the 4 of 90 running trip updates and the 36 of 164 trip updates (CANCELED included) that missed were all ADDED, and 0 of 29, 73, 2, 6 and 8 placed trains were unjoined |

The design proposes that the decode counts `running` (trip updates kept after CANCELED and DELETED
are dropped, `backend/feeds/njt.py:941`), `missed` (non-ADDED) and `added`, served on `njt_feeds`, telling an ADDED trip by the `schedule_relationship` that same line reads, with the empty id checked beside it.
Past a threshold on `missed`, a MISS run starts, which triggers a check at once (3.2). Past a threshold on `missed` and on `missed` over `running`, it also
raises a code (Q9 poses the first as a count in one decode, the second as a count and a share), and the code is `njt-schedule-behind` itself (Amended 2026-11-28, Q9), its run given
a second arm, so one code says "the held schedule is not the feed's" for both shapes and the monitor
applies the same rule to production's counts. One legitimate non-ADDED miss is known: a publication
boundary crossed between the realtime and static downloads, which the fixture generator allows as "a
handful of misses" (`backend/scripts/gen_njt_rt_fixture.py:174-176`). It is the very moment a check
is wanted. The thresholds, for the trigger and for the code, were Q9's to set: the steady state measured 0,
and the smallest incident share measured 8.8% of trains. **Amended 2026-11-28 (Q9; provisional):**
3 or more misses that are not ADDED in one decode start a MISS run; it ends only at a decode that
can judge (`checked` at least 5) and counts no miss that is not ADDED; and 5 or more making 10% or
more of `running`, held 600 s, raise the code. 2026-11-27's 8.8% stays below the code because its
mismatches already raised it. The numbers rest on one snapshot, and the counts are served from
Step 2 so they can be revisited.

**The stop witness: stop ids the held table lacks, and implied speeds under its coordinates.** Today
`_ordered_calls` drops a call whose stop id the table lacks before anything counts it
(`backend/feeds/njt.py:249-250`). Measured on the one realtime snapshot with per-call times
(2026-09-01 22:36:46 UTC) under the old and new tables, measured for this design (2.6):

- **Absent ids.** 0 calls in every right arm; in the 2026-11-03 shape (old table held, realtime on
  new ids, a stand-in), 215 of 1,231 calls, 20 distinct ids, on 85 of 90 trips.
- **Pairs above 160 km/h.** 14 of 1,130 (1.2%) in the right arm; 603 of 768 (78.5%) in that wrong
  one.
- **Per trip.** No threshold separates without overlap on realtime times: 9 of 90 right trips have a
  pair above 160 km/h, and with absent calls dropped first, as the decoder drops them, 2 of 90 wrong
  trips stay at or under it (87.4 and 91.7 km/h). The two signals together mark 90 of 90 wrong trips
  and 9 of 90 right ones.
- **The rider's cost.** Under the wrong table the last-stop rule names another station for 62 of 90
  trips.

One snapshot is n = 1: how the right table's tail varies across days is unmeasured. The 2026-11-12
and 2026-11-27 incidents moved trip ids, not stop ids, and by the counts the stop witness would have
read both as right (an inference from the stop ids' move counts, 2.6).

The design proposes that the decode counts calls naming an absent stop id before dropping them, and
pairs above a speed, and serves both on `njt_feeds`. Past Q8's trigger threshold for a decode, 5 or more trips calling at a stop id the held table lacks or 25% or more of its measured pairs above 250 km/h (Amended 2026-11-28, Q8; provisional; **Amended 2026-12-11, Claude's pass on PR #165, item 3:** the share arm only at 5 or more such pairs, a floor that governs starting a run and meeting the threshold and never ending one), a stop run starts, which triggers a check at once (3.2); and a refuted or unjoined train that either mark names, a call at an absent stop id or a pair above Q8's speed for the mark, 250 km/h (Amended 2026-11-28, Q8), takes the fallback `_destination` already has, the line name and train number
(`backend/feeds/njt.py:723-730`), rather than the held table's last-stop name. That answers PR #145's open note, "The last stop is named through the held table,
so a refuted or unjoined train reads another station's name", which the code states of itself: "THE
NAME IS THE HELD SCHEDULE'S" (`backend/feeds/njt.py:690-692`). **Amended 2026-11-28 (Q8; provisional, on
one snapshot, n = 1, as above):** the witness also raises a code, at the same thresholds as its
check, held 600 s as `njt-schedule-behind` is, and the code is `njt-schedule-behind` itself, its
note widened to name which witness raised it; a stop run ends only at a decode in which no trip
calls at a stop id the held table lacks and under 25% of its measured pairs exceed 250 km/h; and the
name is withheld per trip, on either of that trip's marks.

**Questions this left, answered (Amended 2026-11-28):** Q8 (5 trips at an absent stop id or 25% of pairs above 250 km/h, for the check and the code; the mark at 250 km/h) and Q9
(3 to trigger; 5 and 10%, held 600 s, for the code), both provisional.

### 3.9 Cold starts and a volume

**The design needs no volume.** Every deploy is a cold start: "the data directory does not persist,
confirmed against production's promotion stamps of 2026-10-13" (`backend/static_shared.py:598-600`),
and "On Railway the disk is wiped every deploy" (`backend/bus_static.py:41-42`). A cold start
downloads every archive as today, runs the same gates in their cold mode (no live generation, so a
decorative failure degrades, 3.3), builds each generation off the loop and assigns it. That
assignment is the archive's first `promoted` check, and its timer starts from it.
**Amended 2026-11-28 (Q10):** a start that serves an archive from a cache instead runs that archive's first
check at once, not one timer period later. **Amended 2026-11-28 (second ruling, Q21):** a cold start has no interlock, so a deploy while NJ Transit's last check is `held_back` loads the publication the interlock is holding back; 4.10 says what a deploying merge does then, and that before any deploying merge `static_archives.njt`'s `last_check`, `held_back_since` and `last_checked_at` are read, and `/healthz` (Amended 2026-11-28, fourth ruling, Q21), the merge going ahead only when `last_check` is `unchanged` or `promoted`, `held_back_since` is null, `last_checked_at` is no older than one of NJ Transit's timer periods and `/healthz` names neither `njt-mint-quota` nor `njt-mint-allowance` (Amended 2026-11-28, fourth ruling, Q21), unless the deploy cannot wait (Amended 2026-11-28, third ruling, Q21), and that NJ Transit's own Redeploy goes ahead only on a FAIL on `production:njt-schedule` (Amended 2026-11-28, fourth ruling, Q21).

**The cold-start baseline (2.1).** The eight cold starts from 2026-11-01 to 2026-11-28 took 69 to 93 s from `in_progress` to the first promotion on the six before 2026-11-23 and 28 s on both of `758c0f6`'s, 34.7 to 100 s to NJ Transit's promotion, and 13 to 41 s from the first promotion to the last, and Railway recorded `success` 6 to 34 s before the last archive was promoted, since a loading group is not degraded (`backend/routes/status.py:776-777`). With the builds off the loop the probe
answers through the warmup without the stalls of 3.1.

**The hand Redeploy stays documented as the fallback**, with its measured cost. On 2026-11-28,
`in_progress` at 08:00:16 UTC (03:00:16 Eastern) to NJ Transit's promotion at 08:00:50.670 UTC was
34.7 s (record 7988955096; record:657, :658); on 2026-11-22,
`in_progress` at 23:47:21 UTC (18:47:21 Eastern) to 23:48:52 UTC was 91 s (record 7730268879's
statuses; ledger:589). The new process mints at its start (the allowance
read 1 of 4 at 08:33:51 UTC, record:662), every open tab keeps its tables (3.7), and every
live state starts over.

**What a volume would change** was Ben's call. **Amended 2026-11-28 (Q11):** no volume; revisit it if a deploy meets an upstream outage, or (Amended 2026-11-28, third ruling, Q11) if a deploy starts cold on a publication newer than NJ Transit's last check, 4.10's limit, since a kept last-good generation is what would give a cold start something to judge against. What follows stays as the case weighed. A cold start could serve the last good generation
from disk while its first check runs, which needs the identity of 3.1 written beside the bytes. A
deploy during an upstream outage would keep a schedule: today a cold start whose download fails
returns `{}` for NJ Transit, PATH and the ferry, `None` for a railroad system, and raises for the
subway, then retries (`backend/njt_static.py:1289-1291`, `backend/path_static.py:526-528`,
`backend/ferry_static.py:439-441`, `backend/railroad_static.py:535-537`,
`backend/static_data.py:412-415`). And the 30-day rule would be reachable again. That rule is
`MAX_AGE_DAYS = 30` in six modules, tested only inside the loaders (2.8), and in production it
changes nothing: a cold start always downloads and a running process never re-checks (2.8). Under
the design the timer does its work in a running process, so the rule would matter only to a start
over a warm disk. **Amended 2026-11-28 (Q10):** the rule is removed with Step 4, and a start that
serves an archive from a cache runs that archive's first check at once. Whether a Railway restart after a process exit keeps the data directory
(`restartPolicyType` `ON_FAILURE`, `restartPolicyMaxRetries` 10, `railway.json`) is unmeasured, and
it is the only path today to a warm-disk start (2.8).

**Questions this left, answered (Amended 2026-11-28):** Q10 (no; the 30-day rule removed with Step
4, a start served from a cache checking at once) and Q11 (no volume, as written).

### 3.10 Memory

The design proposes one refresh at a time, serialized across the archives and the bus index by the
one worker of 3.2, with each build awaited to its end (3.1). Once the cold start's loads have ended, the peak is then the live set plus one
archive's new generation, which overlaps its old one until no live row carries the old one: the
first successful poll under it, later while that family's polls fail (3.1). The one worker may start
the next archive's build in that time, so while a family's polls fail its old generation adds to
that peak. During the cold start that bound is not shown. The lifespan starts the five warmups and the bus build together (`backend/main.py:343-357`), each warmup retries until it succeeds (`backend/warmups.py:164`, `:215`, `:288`, `:341`, `:414`), and each hands its archive to the worker where it returns (4.2), so a check that NJ Transit's first decodes trigger (3.2) can build beside the others' loads. That adds a build whose stand-in peaked at 99.5 MB under tracemalloc (below) to a cold start whose peak with everything loading at once was not measured, since 2.1 loaded the sets one archive after another. **Amended 2026-11-28 (Q25):** the worker starts no build until each cold-start warmup has returned or ended its first attempt, a failed first attempt counting as ended, and the bus build has returned, so the bound above holds from the first refresh; a later retry of an archive that failed can still build beside a refresh. After Q6 the reason is not memory: the wait is short, the last archive having been promoted 13 to 41 s after the first on 2.1's eight cold starts (3.9), and it keeps a build from running beside the cold start's loads, the one combination no harness measured.

**What was measured (2.1).** Two whole sets in one process, loaded one archive after another with NJ Transit's public stand-in over cached files, on this machine: the second set added 178,495,859 bytes under tracemalloc (178,470,338 in the second harness) and 201,212,072 to 202,522,768 bytes of macOS footprint over three runs. One archive alone in a fresh process, retained after gc (tracemalloc): NJ Transit's public stand-in 88,470,849 bytes, its rail-only shape 62,196,276, Metro-North 45,558,075, PATH 22,879,434, LIRR 17,459,689, the subway 3,766,401, the ferry 599,558 and the bus index 86,563 (its geometry is on disk). The tracemalloc peak during gate and load was largest for NJ Transit's stand-in, 99.5 MB, then Metro-North's 46.9 MB and the subway's 39.7 MB (99,531,820, 47,030,357 and 39,954,958 bytes in the second harness). So with one refresh at a time the addition one build makes is bounded by NJ Transit's, and the structures 3.1 drops shrink it; each old generation that a failing family's polls keep alive (above) adds its retained size beside that build, NJ Transit's stand-in's 88,470,849 bytes the largest, a sum no harness measured in one process. None of these is Linux resident memory, and the API archive may cost more than its stand-in: its last recorded download was 4,369,879 bytes (ledger:653) against the stand-in's 3,295,223, and its own parse and build were never measured, since reading it takes a mint (2.1).

**The deployment's memory limit is 8 GB**, with no lower cap set and one replica, by Railway's dashboard as Ben's screenshots of 2026-11-28 17:57 and 17:58 UTC (12:57 and 12:58 Eastern) show it (2.1). By the same reading, read by pixel and good to about 5 MB, production holding one generation ran at about 297 to 309 MB since the Redeploy, and the day's one sample of about 574 MB, at the Redeploy, reads as the old and the new deployment overlapping (an inference, 2.1). The cold start's own peak, and a refresh's on Linux, are not measured. Q6 sets the limit beside the figures above.

**Amended 2026-11-28 (Q6): no memory ceiling, and no memory case of `deferred`.** Three reasons, in
this order. The ceiling cannot be reached at today's size: the smaller ceiling Q6 weighed, 7,830
MB, sits about 25 times production's highest one-generation reading, 309 MB (7,830 over 309 is
25.3, 5.2's arithmetic). A process near the limit would be leaking, and its remedy is a restart,
which is a cold start and loads current archives, so holding refreshes back to spare that process
protects the wrong thing. And a guard nothing can trip is code and tests with no witness. What stays
is one refresh at a time (above). What replaces the guard is measurement: each check that builds
records the process's resident memory before and after the build and its high-water mark before
and after, read on Linux from `/proc/self/status` (`VmRSS` and `VmHWM`), as `last_build_memory` on
`/api/status` (3.5). It goes on that surface, not in the check's log line, because Step 1's watch
reads production by read-only GETs and Railway's logs are not read from here (the Railway CLI is
logged out, 3.6). The high-water mark is read on both sides so that a build which set a new peak
for the process shows it. The watch reads those fields, so the first production refreshes give the
Linux figures 2.1 could not. Q6 reopens if the limit, the plan or the archives' sizes change.

**Questions this left, answered (Amended 2026-11-28):** Q6 (no ceiling; resident memory recorded at
each build instead) and Q25 (yes; a failed first attempt counts as ended).

---

## 4. What changes where

Every subsection ends with the line PR #108's section 4 ended every subsection with: **what is
asserted today that this design makes false.** A design that lists only its additions hides the
places where something correct today stops being correct. Code is cited at `16d1c19`. The names
this section writes that the code lacks are this design's proposals, each listed in 5.1 or posed in 5.2 and decided on 2026-11-28 (Amended 2026-11-28, the Decisions):
`app.state.static[archive]` (3.1; 5.1 item 7), the identity of 3.1 and its fields, such as
`service_through` and `promoted_at` (5.1 item 2), the `/api/status` fields of 4.5's table (3.5;
5.1 item 27), the envelopes' `static_generations` (3.7; 5.1 item 30), the stamped URL's `?g=`
(3.7; 5.1 item 31) and Q4's code, `static-refresh-failing` (4.6; Q4). Every other name is the code's, or HTTP's for a header.

### 4.1 The loaders and builders

| File | Change |
| --- | --- |
| `backend/njt_static.py`, the build | A pure builder over today's parse (`_parse_zip`, `:1001`, called inline at `:1301`) and the six builders the warmup runs inline after it (`backend/warmups.py:448-473`). It takes the archive's bytes or a path and an injected clock, writes no `app.state`, opens no socket, and returns one frozen generation: the served stops, the station routes, the route lines, the trip index, the line names and the stop schedule, with the identity of 3.1, whose `service_through` is read by the gate's own `service_span` (`backend/njt_static.py:682-715`), so the valid-through date the operator reads and the one the gate judged cannot differ. The whole parse, `app.state.njt_static` today, is not kept (3.1; Q14), and the stop schedule is kept until the branch that reads it (Amended 2026-11-28, Q14). |
| `backend/njt_static.py`, the transfer | `_download_via_token` posts through `njt_auth.njt_post(url, {})` (`:773`), which mints on its own (below), and writes the buffered body on the serving loop (`:774`). The refresh's transfer takes the borrow-only path below and hands the body to the builder's worker thread; the file it writes there is a cache of the bytes, not the state (3.1). |
| `backend/njt_auth.py` | A borrow-only read of `TOKEN_CACHE` (`:1348`): the token the pollers are being served, through a hold as well and whatever its age, that is the live token when `_live_token` (`:1022`) finds one under `MAX_TOKEN_AGE_S` (`:302`), or while a hold runs the token the cache serves (`:1087-1098`, `:1252-1256`), and nothing otherwise; it never mints (Amended 2026-11-28, 5.1 item 25). And an `njt_post` mode that never calls `get(_mint)`, never calls `confirm` on a 200 as `:1434-1436` do today, and on `is_auth_error` (`:529-584`) neither invalidates nor re-mints, as `:1451-1456` do today, but raises a deferral (3.4); a token `getGTFS` has refused is posted once, the next post waiting for a token of a different mint (Amended 2026-11-28, Q18); and a `getGTFS` usage-limit refusal raises a failure with that reason, not a deferral, so the check is `failed`, waits for its timer and climbs no rungs (Amended 2026-11-28, Q2). The repository's sniff for a usage-limit body is `is_mint_quota_error` (`:587-627`), written for getToken; getGTFS's form of it is not probed. |
| `backend/static_data.py` | The five subway loaders read `SUBWAY_GTFS_ZIP` (`:34`) by module path (`:378`, `:449`, `:513`, `:667`, `:771`), so a subway generation can be built today only from the promoted file. The builder takes the path, so it reads the stage before anything is promoted, and the monitor stops reassigning the module constant to parse a download (`backend/scripts/contract_monitor.py:1681-1682`). In a refresh the subway builder refuses the candidate, rather than building a generation, when `load_subway_stations` returns `{}` (`:453-455`) or, for a `shapes.txt` the gate passed, `load_subway_route_shapes` returns `[]` (`:543-545`) (3.3; 5.1 item 39). |
| `backend/railroad_static.py`, `backend/path_static.py`, `backend/ferry_static.py` | Builders over today's inline parses (`railroad_static.py:546`, `path_static.py:535`, `ferry_static.py:450`) and the warmups' inline derives (`backend/warmups.py:252-273`, `:309-325`, `:360-371`). One generation per railroad system, so LIRR and Metro-North swap and retry apart (Step 4). `railroad_static` and `path_static` are not kept (3.1; Q14). The ferry generation keeps its trips and routes tables, because the ferry decoder joins them on every poll (`backend/feeds/ferry.py:111`, `:406-407`). |
| `backend/static_shared.py` | `_stream_to_file` (`:526`) sends no conditional header (`:537-538`). The refresh's transfer sends `If-None-Match` and `If-Modified-Since` from the live generation's identity, reports `unchanged` on a 304, and on a 200 compares the body's `content` with the live generation's before anything is built (3.2). A changed body runs `staged_fetch`'s gates as a cold start does (`:645`, `:649`), and, in a refresh, where a generation is held, two refusals a cold start does not make: bytes after the archive's end (Q13), and for NJ Transit a candidate that schedules no service on today's Eastern date while the live generation does (Q12 (a)), for which today's guard has no check (`backend/njt_static.py:669-679`) (Amended 2026-11-28, Q12 and Q13), with `cache_serves` meaning what 3.3 proposes, that the live generation's decorative member draws: replacing mode (`:647-664`) in the ordinary case, and the cold-start rule (`:598-605`) when the live generation was itself promoted without its lines or there is none, as for a component that failed at the cold start (3.2; 5.1 item 22). |
| `backend/bus_static.py` | Route files are replaced one at a time inside the directory requests read (`:169-176`, `:312-325`), and a route a newer publication drops keeps its old file, since the build sweeps only `*.part` (`:225-226`). One directory per generation instead, written whole and then named by the reference (3.1). One borough's change rebuilds all six into a new whole directory, and a bus refresh in which any borough fails is `failed`, the live directory kept whole (3.1; Amended 2026-11-28, Q23). |

**Why, measured.** The builders move into a thread because today's inline stretches hold the serving loop, NJ Transit's for 2,813.1 ms at its longest (2.1); each is one unit because a builder that raises inside today's block leaves a mixed set under `ready` (2.4.9); and what is not kept, and what that saves by instrument, is 3.1's.

**Unchanged, and said so.** The tables in code that state facts about an archive stay code, so
no refresh updates them: `SUBWAY_ROUTE_GROUPS` (`backend/feeds/subway.py:72-103`),
`_PATH_DIRECTION` (`backend/feeds/path.py:45-50`), `_RAILROAD_DIRECTION` and the Grand Central
anchor (`backend/feeds/railroad.py:747`, `:755`), and `RAIL_BRANCH_CODES` (`frontend/helpers.js:3043-3070`). `subway-route-unmapped` remains the one that reads its own
drift.

**Asserted today that this makes false:** `backend/njt_static.py:1086-1088`, "the lines stay
gone until a later promotion whose geometry draws, which in production is the next deploy or
the age policy's re-fetch at MAX_AGE_DAYS", and `backend/railroad_static.py:504-505`, "a
partial result reaches ready and the missing system is never retried (F06, A05), so one EMFILE
would drop a system until the next deploy".

### 4.2 `warmups.py` and `main.py`'s lifespan

- **The initial values become one map.** The per-field initial values of every group
  (`backend/main.py:209-278`) give way to `app.state.static = {}`; until an archive's first
  generation is assigned a reader finds no entry and answers as `loading` does today.
- **The warmups become each archive's first check.** The five warmups
  (`backend/warmups.py:157-475`) build and assign the first generation as they load today,
  set `ready`, and then, where each `return`s now (`:199`, `:275`, `:327`, `:373`, `:475`),
  hand the archive to the refresh worker of 3.2, its next check at its timer (Q2: hourly, jittered 0.9 to 1.1, for a public archive; every 6 hours for NJ Transit), at once where the warmup served the archive from a cache (Q10, with Step 4), or, for NJ Transit, at the evidence (Step 2) (Amended 2026-11-28, Q2 and Q10). The four status strings keep their meanings (`:43-74`, `backend/main.py:274-278`). Three are now derived from whether a generation is held (3.1), and `not-configured` stays the cold start's terminal state, set at `:405-412` where the warmup returns without handing the archive on; a refresh never moves a `ready` group back to `loading` or
  `failed`, because a refused or failed refresh leaves the live generation serving (3.3).
- **One refresh at a time.** The refresh worker is one task with one queue for every archive and the bus index, and it awaits each build to its end before it starts another (3.2, 3.10). The cold start keeps its five warmups and the bus build
  running together (`backend/main.py:343-357`), since it builds the first set; the worker
  starts no build until each warmup has returned or ended its first attempt and the bus build has
  returned, so no build runs beside the cold start's loads; a later retry of an archive whose first
  attempt failed can still build beside a refresh (3.10; Amended 2026-11-28, Q25).
- **Deadlines, and what a cut records.** The cold start's warmups keep `STATIC_ATTEMPT_DEADLINE_S`, 300 s (`backend/main.py:197`). A refresh check does not put it around its build, since a thread cannot be stopped (3.1): its transfer keeps `DOWNLOAD_DEADLINE_S`, 120 s (`backend/static_shared.py:523`). Today a deadline that expires inside `staged_fetch` arrives as `CancelledError`, which skips `_record` (`backend/static_shared.py:665-670`); an outer 0.05 s deadline left no entry at all (`v8_probe.py` part C, run for this design on 2026-11-28). The worker records each check's outcome itself, so a cut transfer is a `failed` with its reason, as 3.3 requires of every failure.
- **Per-component retry (Step 4).** The railroad warmup reaches `ready` when any system has
  stops (`backend/warmups.py:226`) and never retries a `None` system; the bus index builds
  once (`backend/main.py:357`, `backend/bus_static.py:262-309`). Each railroad system and each bus borough becomes its own entry in the refresh worker's queue, checked on the failure rungs, 15, 30, 60 and then 300 s, jittered 0.9 to 1.1, until it holds a generation, and then on its timer (3.2; Amended 2026-11-28, Q20), so a failed component retries while the others serve (F06's remedy, audit-2026-09-05.md:204).
- **Shutdown.** `backend/main.py:359-388` cancels and awaits the refresh worker as it does the warmups now.

**Asserted today that this makes false:** `backend/models.py:1334-1335`, "this process loads
one at start and never again", and the census the F07 witness prints of exactly one production
call site per loader (`backend/warmups.py:173`, `:222`, `:296`, `:348`, `:423`,
`backend/main.py:357`), which the witness printed again when run for this design on 2026-11-28.

### 4.3 The pollers and decoders

Every poll takes its archive's generation once, before its fetch, and decodes against that
generation only (3.1). Today:

| Poll | What it reads, and where | What changes |
| --- | --- | --- |
| `_refresh_njt` | `njt_stops`, `njt_trips`, `njt_lines` as arguments (`backend/pollers.py:1121-1125`), held across the POST (`backend/feeds/njt.py:1067`) | `app.state.static["njt"]` taken once; its writes (`pollers.py:1191`, `:1203`, `:1206`, `:1229`) carry the generation's id |
| `_refresh_subways` | `subway_stops` (`pollers.py:586`), held across `:610` | the same, for `subway` |
| `_refresh_railroads` | `railroad_stops` (`pollers.py:727`), both systems, held across the gather (`backend/feeds/railroad.py:1304`) | the two systems' generations, each taken once |
| `_refresh_path` | `path_stops` before the fetch (`pollers.py:873`) and `path_station_order` after it (`:933`) | one generation for both, so the decode and the matcher can no longer read two (the straddle, read from the code, not reproduced) |
| `_refresh_ferry` | `ferry_static_status` and `ferry_static` (`pollers.py:978`, `:993`), its tables taken at `backend/feeds/ferry.py:406-407` | the ferry generation, taken once |

**Live state carries the generation it was decoded under.** A swap held at the NJ Transit
poll's await today left 100 of 144 boards naming another station and 50 of 60 trains carrying a
name that was not the new generation's at their stop, measured for this design on 2026-11-28 by
`measure_njt_structures.py` part 3 and identically by `verify_m4a.py` part E (the real
`_refresh_njt` held at its await while a second real warmup assigned another publication). So
each of the products a poll writes carries the id of the generation it took: `njt_arrivals`,
the NJ Transit trains in `feed_cache`, `njt_feed_health` and `njt_behind_run`; the subway and
railroad trains with their retained copies (up to `FEED_RETENTION_MAX_S`, 600 s,
`backend/cache.py:104`), their positions (`pollers.py:706`, `:823`) and their arrivals,
`subway_arrivals`, `subway_arrivals_by_system` and `railroad_arrivals` (`pollers.py:444-445`); PATH's trains,
`path_identity` (`pollers.py:930`) and arrivals; the ferry's boats and `ferry_arrivals`, whose
buckets are keyed by the route's long name (`backend/feeds/ferry.py:266`). On a swap the
poll loop's next cycle runs at once (3.1), and until it replaces them the older rows are served only
with the names of the generation they carry, never the newest's (3.1). A failed subway group's
retained copies at the swap are dropped (Q22); and `_refresh_njt` keeps its latest trip-update body, with the time the trains poll decoded it (Amended 2026-11-28, fourth ruling, Q21),
for the worker's decode of a candidate, from Step 1 (Q21; 3.2, 6.1) (Amended 2026-11-28, Q21 and
Q22). The interlock judges on that body only where the check's time less that decode time is within `OBS_MAX_S`, 600 s (`backend/cache.py:91`), the age at which the subway and railroad trains' retained copies above are dropped, whose number `OBS_MAX_S` carries as its own literal (`backend/cache.py:79-83`); with no body, or an older one, neither decode can judge, and the hold is bounded as 3.2 has it (Amended 2026-11-28, fourth ruling, Q21). Step 1's interlock runs on what the decode already counts, `IdentityReport`'s `joined` and
`checked` (`backend/feeds/njt.py:572-587`), `can_judge_schedule` (`:609-613`) and the behind rule
(`:628-636`); Step 2 replaces "joins fewer" with Q9's count of misses that are not ADDED. A position anchor that
`carry_forward_prev` would keep (`backend/feeds/shared.py:335`, written into `prev_lat` at
`:345`) is rebuilt instead of carried when its generation differs; how long such an anchor
survives today is read from the code and not measured. An `njt_behind_run` held under one
generation says nothing about the next: the swap ends it, and the next decode under the new
generation starts one if the trains still contradict it, which is what Q3's rungs follow. One
consequence, stated so it is not mistaken for an accident: after a refresh that did not take,
`/healthz` names `njt-schedule-behind` 600 s after the new generation's first contradicting
decode, not before (`SCHEDULE_BEHIND_HOLD_S`, `backend/feeds/njt.py:606`).

**The decoder gains the two witnesses (Step 2).** `IdentityReport`
(`backend/feeds/njt.py:572-587`) gains the running count and the misses that are not ADDED,
told apart by the trip's `schedule_relationship` (`:941`), with the empty id of the `njt:` key an ADDED train is served under (`:853-858`) checked beside it; today no variable
holds the running count (`:930`, `:1004`). The decode also counts the stop ids the held table
lacks, which `_ordered_calls` drops silently before ordering today (`:249`), and the
consecutive-call pairs whose implied speed under the held table passes 250 km/h, Q8's speed for the mark (Amended 2026-11-28, Q8).
`_own_last_stop` (`:702`) and `_destination` (`:727`) withhold the last-stop name of a refuted
or unjoined trip that one of those marks (3.8).

**Asserted today that this makes false:** `backend/feeds/njt.py:690-692`, "THE NAME IS THE HELD
SCHEDULE'S ... Where NJ Transit renumbers its STOPS too, as it did on 2026-11-03, the name is
another station's, like every station name and place this process is serving."

### 4.4 The routes and models

- **The twelve static-derived endpoints carry their stamp.** They answer bare lists or
  objects today (for NJ Transit `backend/routes/njt.py:87`, `:124`), eleven under `public,
  max-age=3600` and `/api/bus-route/{id}` under no `Cache-Control` at all (all twelve read by
  read-only GETs of production for this design on 2026-11-28, from 09:43:38 to 10:26:18 UTC,
  and `/api/path-routes` at 12:50:27 UTC). Each gains the stamp of every generation it was built from as a response header (3.7): one for each of ten of them, and LIRR's and Metro-North's both for `/api/railroad-routes` and `/api/railroad-stops`, which serve the two systems in one list (`backend/routes/railroad.py:91`, `:120`). So no list changes shape and no golden moves. The bare URL is served `no-cache` with an ETag of the stamp and a hash of the serialized body, so a deploy that changes the body changes the ETag (3.7); a request whose `g` query names the live generation is served as today, `public, max-age=3600`; a request naming any other is served
  the live generation under `no-cache`, its stamp beside it (3.7: the URL names the
  generation, so an hour of caching is an hour of one generation). For the two railroad
  endpoints the ETag and `g` name both systems' stamps, so a change to either system is a new
  URL: a `g` naming one alone would let the stamped URL serve the other system's old table for
  as long as its `max-age=3600` holds (`backend/cache.py:373`).
  `cache._static_endpoint_ready` (`backend/cache.py:354-376`, its `ready` arm `:373`) carries
  the rule for the ten GTFS endpoints that call it (`backend/routes/subway.py:43`, `:55`;
  `railroad.py:79`, `:105`; `path.py:40`, `:68`; `ferry.py:40`, `:68`; `njt.py:77`, `:122`;
  a `git grep -n _static_endpoint_ready` at `16d1c19`). `/api/airtrain` sets its own header
  (`backend/routes/airtrain.py:22`) and `/api/bus-route/{route_id}` sets none
  (`backend/routes/buses.py:24-48`), so each of the two takes the rule in its own handler.
- **The stamp.** A prefix of the generation's `content` digest (3.1, 3.7): the archive's for one archive, the six borough archives' together for the bus index, and the committed file's sha256 for AirTrain (`data/airtrain_jfk.json`, read once at `backend/main.py:295`, which changes only
  with a deploy, since the file is in the repository).
- **Every live envelope carries the stamps of the archives its rows were built from.**
  `SubwayFeed`, `RailroadFeed`, `PathFeed`, `FerryFeed`, `NjtFeed` and the five arrivals
  envelopes gain a `static_generations` map (`AlertFeed` too, per system, by Q24, 3.7), archive to stamp, the subway's entry always naming
  one generation, since Q22 drops a failed group's retained trains at a swap (Amended 2026-11-28, Q22 and Q24), optional with a
  default, the convention `SubwayFeed.systems` already follows (`backend/models.py:264`). The
  field-set locks are updated, not relaxed: `test_arrivals_envelope_field_set_is_locked` and
  `test_every_arrivals_envelope_is_locked` over `ARRIVALS_ENVELOPES`
  (`backend/tests/test_models.py:307`, `:321`, `:325`).
- **The arrivals handlers name rows by the rows' generation.** `/api/njt-arrivals` reads
  `stop_name` from the served stops this request reads (`backend/routes/njt.py:179`, `:188`),
  which need not be the stops the poll that built the rows held; under the design the handler and its four siblings read names from the generation the rows carry (4.3), and a request whose `g` names a generation other than its rows' is answered as stale rather than joined (3.7).
- **`StaticArchiveStatus`** (`backend/models.py:993-1017`) gains 3.5's fields (4.5).
- **The bus route's 503** says "restart the server to retry" (`backend/routes/buses.py:37`);
  after Step 4's retry it says the index is retrying.

**Asserted today that this makes false:** `backend/models.py:1168-1170`, "A key appears once
its archive has been downloaded in this process, or once a cached check found the cache without
its decorative member (its degraded_members say which), so on a boot with a warm cache the map
holds only those", since every held generation publishes its identity; and
`backend/routes/buses.py:37`, "restart the server to retry".

**Amended 2026-12-13 (Step 3's rulings, items 17 to 23 and 30).** Built for `/api/njt-stops`,
`/api/njt-routes` and `/api/airtrain`, `NjtFeed`, `NjtStationArrivals` and `AlertFeed`; the other
nine endpoints and envelopes are Step 4's. `cache._static_endpoint_ready` keeps its rule for all ten
callers: the two NJ Transit endpoints call it as before while not ready, and serve their ready arm
through `cache.serve_stamped_static`, which serializes the body by the route's own response field,
so its bytes are the ones FastAPI sent before (pinned byte for byte against `fa45da7`), once per
generation. `static_generations` is optional with a null default and a null is left off the wire
(item 18), so the field-set locks gain it and no golden moves. `NjtFeed` and `NjtStationArrivals`
name `app.state.njt_rows_generation`, `AlertFeed` the generation held (item 22). AirTrain's stamp
is read with the file (`airtrain_static.read_airtrain`), and used only while the payload served is
the one read with it.

### 4.5 `routes/status.py`: `/api/status` and `/healthz`

`/api/status` serves `static_archives` from the module record (`backend/routes/status.py:224`,
`static_shared.archive_status` at `backend/static_shared.py:443`). Each archive's entry gains
3.5's fields beside the four it has, an additive change as `degraded_members`' own docstring
rules for that field (`backend/models.py:1015-1016`):

| Field | What it says | Nearest thing today |
| --- | --- | --- |
| `generation` | the identity of 3.1: archive, sha256, `content`, size, `etag` and `last_modified` when the publisher sent them, `feed_version`, the service span, `degraded_members`, `trailing_bytes` (Amended 2026-11-28, Q13), `built_at` and `promoted_at`, and for the bus index `boroughs`, each borough's own identity | nothing: no hash, header, size or span is recorded anywhere in app code (a `grep -i` of `backend/*.py`, `backend/routes/*.py` and `backend/feeds/*.py` for validators, hashes and `feed_info`, run for this design on 2026-11-28) |
| `last_promoted_at`, redefined | the instant of the reference assignment, equal to `generation.promoted_at` | the instant of the rename (`backend/static_shared.py:483`, called at `:693`), at least 894.6 ms ahead of the subway's assignment in one cold run on this machine (`verify_runtime.py`, stamped at the promotion itself) and at least 9.176 s ahead of LIRR's in production (its stamp 08:00:46.056 against Metro-North's 08:00:55.232 UTC on 2026-11-28, both read from `/api/status`; the railroad warmup assigns both systems only after both promote) |
| `last_checked_at`, `next_check_at` | when the last check ended, and when the timer or the rung next falls due, as 3.5 has it, a validity crossing able to start a check before it (Amended 2026-12-06, Step 1's rulings, item 2: the instant the check ended, as 3.5 has it; Amended 2026-12-07, Claude's pass on PR #163, decision (b): this row read "when the next will") | nothing |
| `last_check` | `unchanged`, `promoted`, `refused`, `failed`, `deferred` or `held_back` (3.2; Q18, Q21); `deferred` has two cases only, both NJ Transit's, no token to borrow and a borrowed token refused, and `held_back` is a check Q21's interlock held back, "the trains are not on this publication yet" (Amended 2026-11-28, Q6, Q18 and Q21) | nothing |
| `held_back_since` | for NJ Transit, when Q21's interlock first held back the candidate `held_back_content` names, kept across holds of that `content` and taken anew for another; cleared with `held_back_content` by a `refused` check of another `content` (Amended 2026-11-28, fourth ruling, Q21); null when no hold is current, as on every other archive (3.5; Amended 2026-11-28, second ruling, Q21) | nothing |
| `held_back_content` | that candidate's `content`, set with `held_back_since` by a check that ends `held_back`; both cleared to null by `unchanged` or `promoted`, and by a `refused` check whose candidate's `content` is known and differs from `held_back_content`, and left as they were by `failed`, `deferred`, a `refused` check that reached no `content` and a `refused` check of the same `content` (Amended 2026-11-28, fourth ruling, Q21) (3.5; Amended 2026-11-28, second ruling, Q21) | nothing |
| `held_unjudged_since` | for NJ Transit, the candidate's first hold in an unbroken run of holds no decode could judge, from which the neither-can-judge bound runs; null where the hold on record was judged or there is none (3.2, 3.5; Amended 2026-12-12, ruling O, Claude's sixth pass on PR #165) | nothing |
| `interlock_counts` | for NJ Transit, what Q21's interlock judged by at the last check: `trip_updates`, the number of trip updates in the body it decoded, a trip-update body the trains poll decoded within `OBS_MAX_S`, 600 s (`backend/cache.py:91`), of the check (Amended 2026-11-28, fourth ruling, Q21), and under `live` and `candidate` that decode's `joined`, `checked` and `number_mismatches`; set by a check that ends `held_back` and by an NJ Transit refresh's `promoted`, the promotion after the neither-can-judge hold's one timer period included; set with `trip_updates`, `live` and `candidate` null at a check that had no such body, none or one decoded more than `OBS_MAX_S` before it, which neither decode can judge (Amended 2026-11-28, fourth ruling, Q21); null after `unchanged`, `refused`, `failed`, `deferred` and a cold start's promotion, and always on every other archive and the bus index; from Step 2 each decode's entry gains Q9's count, as `missed` (3.5, 6.2; Amended 2026-11-28, third ruling, Q21) | `njt_feeds`' `joined`, `checked` and `number_mismatches`, the trains poll's own decode under the held generation only (`backend/models.py:898-900`, filled from `IdentityReport.counts()` at `backend/pollers.py:1198`) |
| `last_check_trigger` | `cold-start`, `timer`, `behind`, `miss`, `stop` or `validity` (3.2) | nothing |
| `last_refresh_error` | why the last check did not promote, sanitized as `describe_failure` sanitizes (`backend/static_shared.py:498`) | `last_download_error` |
| `consecutive_failures` | refused and failed checks since the last good check, `unchanged`, `promoted` or `held_back`, so a check held back by Q21's interlock resets it to 0; a deferral does not count and does not reset it (Q18, Q21; Amended 2026-11-28, second ruling, Q21) | `failed_downloads`, reset by a promotion (`:488`) and counted per failure (`:495`) |
| `last_build_memory` | for the last check that built, the process's resident memory before and after the build and its high-water mark before and after, read on Linux from `/proc/self/status` (`VmRSS`, `VmHWM`), null where that file is absent (3.5, 3.10; Amended 2026-11-28, Q6) | nothing |

`degraded_members` becomes the held generation's own. The bus index gains an entry; today it has only `bus_route_index` `{status, partial}`
(`backend/routes/status.py:170-173`). `static_subway_gtfs` (`:130-135`) stays what it is, the
cache file's mtime, documented as the file's rather than the generation's.
`_unmapped_subway_routes` (`:450-473`) reads the station routes of the subway generation the
call takes.

`/healthz` gains Q4's code, `static-refresh-failing`, degraded and never gating, so the gating set
stays the three it is (`backend/models.py:1404-1408`). Q8 and Q9 add no code of their own: they
widen `njt-schedule-behind`, which a MISS run or a stop run past its code threshold also raises,
its note naming the witness that raised it. Ben's outside poller (3.6) alerts on these named codes,
`njt-schedule-behind` now and `static-refresh-failing` once it exists, not on any nonempty
`degraded` (Amended 2026-11-28, Q4, Q5, Q8 and Q9). A degraded code rides the
200 (`backend/routes/status.py:828`, `:853`). `njt-schedule-behind` stays a code (`:440`,
`:826`); its model note changes (below).

**Asserted today that this makes false:** `backend/routes/status.py:462`, "The index is fixed
for the process, so it is read here rather than latched", and `backend/models.py:1343-1345`,
"WHAT CLEARS IT is a decode with trains enough to judge by that does not see it, which means a
process holding the current publication, which means a redeploy"; and
`backend/models.py:1313-1314`, "Cleared by the next start whose lines draw, which in production
is the next deploy: a running process neither re-fetches a promoted archive nor reloads its
lines", which Step 4's subway refresh makes false; and, since Q8 and Q9 make the MISS and stop
codes `njt-schedule-behind` itself, `backend/models.py:1348-1351`, "WHAT IT CANNOT SEE is a
schedule behind by misses alone", which Step 2's MISS run makes false (Amended 2026-11-28, Q8 and
Q9).

### 4.6 The monitor

- **Step 0's line.** `check_njt_static` (`backend/scripts/contract_monitor.py:2262`)
  downloads the API archive on the run's single token (`_NjtToken`, `:2074-2097`; the fetch at
  `:2345`) and reads it whole (`:2355`); its PASS prints routes, stops, the two identity rows
  and the service end and nothing else (`:2485-2491`). It gains the archive's sha256, `content` digest (3.1) and bytes, its member sizes, its trips, `stop_times` and `calendar_dates` rows, and any `ETag` or
  `Last-Modified` the response carried, on that same token, so it costs no mint. The four public static lines gain the sha256, `content`, `ETag` and `Last-Modified` of what they downloaded, which Step 5 compares. **Amended 2026-12-06 (Step 0 built):** built as 6.0's amendment records, with `trailing` (Q13) added to the list and printed by all five static lines, `bytes` by the public four as well. The line numbers this section and 6.0 cite for `backend/scripts/contract_monitor.py` are `16d1c19`'s and held at `63efc47`, whose lines 1 to 3,700 are identical to `16d1c19`'s; at this step they move: `check_subway_static` to `:2064`, `check_railroad_static` to `:2126` (its parse from memory to `:2160`), `check_path_static` to `:2199`, `check_ferry_static` to `:2261`, `_NjtToken` to `:2355`, `check_njt_static` to `:2543` and its fetch to `:2626`, and the temp copies to `:1681` (PATH and the ferry), `:1703` (the subway) and `:1726` (the gate's).
- **3.5's words.** `production:njt-schedule`'s FAIL reads "production's schedule is behind NJ
  Transit's publication: redeploy" (`:3651`); it moves to "the refresh did not take", followed
  by `static_archives.njt`'s `last_check`, `last_refresh_error` and `last_checked_at`. Its
  refused arm stays (`:3640-3647`). The `_HEALTH_CODE_NOTES` that rest on a running process
  never re-fetching move with it: `subway-lines-degraded` (`:356-364`) and
  `njt-schedule-behind` (`:404-410`), which Step 2 also widens to name the witness that raised the code, the behind run, the MISS run or the stop run (Amended 2026-11-28, Q8 and Q9); `subway-route-unmapped` (`:396-403`) keeps its
  "redeploy", because its table is code. **Amended 2026-12-10 (Step 2's rulings, ruling 3):** the note on `njt-schedule-behind` names the witness that raised the code and keeps one clause on the cure: `production:njt-schedule` says whether the refresh has taken the publication, and its FAIL is what licenses a Redeploy. It no longer says a redeploy is what loads the schedule ("Open at the build", item 11). **Amended 2026-12-11 (Claude's pass on PR #165, items 2, 5 and 8):** `production:njt-schedule` reads the two witnesses as it reads the mismatch count, row for row (3.8: "the monitor applies the same rule to production's counts"; the review round's F1: in 2026-11-03's shapes the mismatch count alone PASSes or WARNs and never FAILs, so ruling 1's licence could not be issued). Production past the code's threshold (`miss_meets_code`, or `stop_past_threshold` with Q8's floor) beside this run's own witness read, over its own decode and a download the app's gate accepts, under the trigger is FAIL, "the refresh did not take", naming the witness and what the refresh last did, and it licenses the Redeploy as the mismatch arm's FAIL does; both sides past is WARN, NJ Transit at odds with itself; a refused download is WARN; nothing to set beside it, a fault in the run's own read among those cases, is WARN; production's counts absent, null or unreadable say nothing more than before. The line's verdict is the worse of the two arms', and it holds no reading of its own: ruling 1's void clause covers a FAIL read in the minute before production's own check lands. Every licensing FAIL prints when the run's NJ Transit download completed and production's `generation.promoted_at`, UTC to the second, the two values the void clause is read from (4.10). A witness fault reads as what it cost: "could not count" as before, no count made and the runs not moving; "could not withhold" as the counts read and the runs moved, the last-stop names the stop witness marks not withheld, so a refuted or unjoined train may still carry the held table's name. (Amended by the second review round on PR #165, F1, F2, F3, F8, F9 and F12: this run's read is against the served stops; only a clean own decode is set beside production; a stop read that cannot say sets nothing beside it; counts of another generation license nothing; `promoted_at` prints rounded up; a fault in this run's own read is named. The closing note of 6.2 has each.) **Amended 2026-12-12 (rulings L, Ben's decision, and M; Claude's fifth pass on PR #165):** the line licenses nothing and tells no reader to redeploy: a Redeploy for NJ Transit's refresh is Ben's recorded decision. Every FAIL ends its opening with one clause from one function for both arms: this run vouches for its download, or it does not and why. It vouches where its decode is clean, its witnesses were read, and the interlock, asked beside production at its strongest (in step, missing none, its stop witness not past), would not hold its download back: fewer than three missed that are not ADDED, and its own stop witness not past its threshold (ruling M's arm; the fifth round's F12). Production past a witness's threshold beside this run's own read under it, on a clean decode, is FAIL whether or not the run vouches (the fifth round's F3), so the alarm is never quiet where production is past and this run is not. The rows that are WARN because nothing differs or nothing is known stay WARN with no licence words: the gate refusing; production's counts of another generation; one publication on both sides; this run's own witness past or unable to say. The FAIL still prints its two instants and two contents. **Amended 2026-12-12 (ruling N, Claude's sixth pass on PR #165):** the interlock is asked beside production with 0 calls at an absent stop id, so the run vouches for no download that leaves any call at a stop id its own schedule lacks; and, the monitor's own addition and not the rule's (for the fifth round's F12), for none whose own stop witness is past its threshold, its share of fast pairs included. **Amended 2026-12-12 (ruling P, Claude's seventh pass on PR #165):** the question is unchanged: the worker now weighs a download's calls against the trains it restores, and beside a live side missing none a download restores none, so the run still vouches for no download that leaves any call at a stop id its own schedule lacks. **Amended 2026-12-12 (ruling R, Claude's eighth pass on PR #165):** ruling P is withdrawn, and the worker compares the calls alone again, whatever trains a download restores or corrects; the question is as it was at ruling N.
- **The alarm's line (Amended 2026-12-10, Step 2's rulings, ruling 5).** One line under the job summary's table says which alarm the run sends, and why: loud with its count of FAILs, quiet with the feeds `upstream_only` names, or none; and where a run that fails only `production:healthz` on `feed-content-stale` is loud, the verdict's reasons. A pure function over the results and the verdict, escaped as the table's cells are, printed where the table is. Nothing in the verdict itself changes: by Ben's ruling of 2026-12-10 (the ledger's live list) a publisher's whole host refusing stays loud. It is option (b) of PR #162's F7, which Claude's pass on that branch put on the next branch that touches the monitor.
- **Step 5's check.** A new production line compares the generation production holds, per
  archive, with the publication the run downloaded; today nothing in the monitor reads
  `static_archives` but one prose string (`:358`; a `grep -n` of the monitor for
  `static_archives` and its four fields).
- **Q4's code.** `static-refresh-failing` joins the monitor's mirrored `PRODUCTION_HEALTH_CODES`
  (`backend/scripts/contract_monitor.py:303-315`), and like every recognized code outside
  `_WARN_HEALTH_CODES` it FAILs `production:healthz` (`:332`, `:2856-2857`). As Q4 decided, it
  WARNs instead in a run whose own static line for that archive refused its download (Amended 2026-11-28, Q4), as
  `production:njt-schedule`'s refused arm does (`:3640-3647`).
- **The channel.** **Amended 2026-11-28 (Q5):** not built in these steps. Q5's (a), a push from the
  monitor on FAIL through ntfy, Ben's choice, lands on its own small branch before Step 1, its topic
  a repository secret never written in the repository, a log, a pull request or a commit message,
  because on ntfy's public server a topic's name is its only protection (docs.ntfy.sh, read by
  Claude on 2026-11-28). That branch changes the workflow's own sentence
  (`.github/workflows/contract-monitor.yml:11-15`), "There is deliberately no issue-creation or
  other automation here" (`:14-15`) included; its message, its test and what a failed push does
  belong to its own prompt. **Amended 2026-12-06 (Q5):** built there, on
  `claude/monitor-ntfy-push`, which rewrote that sentence to say the run status and a push are
  the alert and the push the only automation; what it pushes, and when, is 3.6's. Q5's (b), the outside poller of `/healthz`, is set up outside the
  repository and changes nothing here.

**Asserted today that this makes false:** `backend/scripts/contract_monitor.py:3525`, "A
process loads NJ Transit's schedule once"; `:359-360`, "a running process never re-fetches
it"; and, as Q4 decided (Amended 2026-11-28, Q4), `:317`, "THE TWO RECOGNIZED CODES THAT ARE A WARN, NOT A FAIL", and
`:2807`, "EVERY RECOGNIZED CODE FAILS THE RUN BUT TWO".

### 4.7 The frontend

| Surface | Change |
| --- | --- |
| The loaders | `retryUntil` returns for good at the first truthy result (`frontend/helpers.js:5480`), and the eleven loaders start once each (`frontend/map.js:281-291`). Each poll's envelope now names its archives' stamps; when one differs from the stamp the page's tables came from, the page refetches that archive's static endpoints under `?g=` with the new stamp, and only that archive's (3.7). A stamp for an archive the page's tables did not carry counts as a change. |
| The NJ Transit tables | `njtStopCoords` is a `const` Map filled per station and never cleared (`frontend/systems/njt.js:54`, `:162`); it is cleared and refilled from the new payload. The route tables are already reassigned together from one payload (`:82-86`). |
| The station registry | `stationRegistry` only grows (`frontend/systems/shared.js:2808`, push at `:2816`); a system's entries are replaced as a set, markers removed and added with them, and each station's arrivals URL, built once at load today (`frontend/systems/subway.js:575`, `railroad.js:231`, `path.js:106`, `ferry.js:94`, `njt.js:166`), is rebuilt with its entry. |
| The other tables | the subway's `routeIndex` (`frontend/systems/subway.js:220`, set at `:246`) and complexes, the railroad, PATH and ferry route maps (`frontend/systems/railroad.js:7`, `:10`, `:24`; `path.js:9`, `:10`, `:17`; `ferry.js:13`, `:14`): replaced from their new payloads. |
| The drawn lines | every route loader adds polylines to a layer group that nothing clears: the subway's `routeLinesLayer`, with the `subwayRibbons` registry route focus restyles (`frontend/systems/subway.js:280`, `:302-303`); `lirrRouteLinesLayer`, `mnrRouteLinesLayer` and `njtRouteLines` through `railDrawRibbons` (`frontend/systems/railroad.js:132-151`, called at `:68` and `njt.js:106`); `pathRouteLines` (`path.js:63`) and `ferryRouteLines` (`ferry.js:54`). The groups are declared at `frontend/systems/shared.js:1072`, `:1087`, `:1090`, `:1105`, `:1110` and `:1116`, and the only `clearLayers` call in the page's own scripts is on the bus route's group (`frontend/systems/buses.js:183`; a `git grep -n clearLayers` at `16d1c19`). Each group the refetched payload draws into is cleared before the new payload draws, `subwayRibbons` emptied with the subway's group, and the subway's ribbon tags and key are refreshed from the new list by `refreshSubwayKey` (`frontend/systems/shared.js:654-664`, retagging at `:658`), which the route list's resolution and the poll tail already call (`:652`). |
| The joins | the NJ Transit glide (`frontend/systems/njt.js:478`), the "Also here" crosslink (`:377`) and each system's route index, names and colours join a live row only when the envelope's `static_generations` entry equals the stamp of the page's tables; otherwise the row is treated as a miss is today (2.5.3), drawn where the server placed it, until the reload lands (3.7). |
| The arrivals URLs | each carries `?g=<stamp>` of the table its id came from, and is rebuilt with its registry entry (3.7, 4.4). |
| The alerts join | `matchStationAlerts` keys a station's alerts by system and station id (`frontend/helpers.js:5229-5231`) over the page-held station list, for every system with an alerts feed, NJ Transit's included (its callers at `frontend/systems/subway.js:582`, `railroad.js:242`, `ferry.js:116`, `njt.js:199`); it reads the replaced registry. By Q24 `AlertFeed` carries each system's stamp, so the page joins a system's alerts to its stations only while its own stamp for that system matches, and leaves them off while the stamps differ (3.7; Amended 2026-11-28, Q24). |
| The one re-read | `fetchRoutesPayload`'s `cache: "reload"` re-read for an absent field stays (`frontend/systems/shared.js:2156-2180`), because the stamp names the publication and not the build, so it does not answer the comment's question, whether the payload predates a field (`:2147-2148`). |
| What a rider is told | nothing: the page replaces its tables silently (Amended 2026-11-28, Q7). |

**Asserted today that this makes false:** `frontend/map.js:277-278`, "each loader stops for
good after its first successful populate". Not made false: `frontend/systems/shared.js:2147-2149`, "A
FOLLOW-UP, NOT A FIX: a version stamp on the static-derived endpoints would let the frontend
ASK whether the payload predates the field instead of inferring it from absence." The stamp names the publication and not the build, so that follow-up stays open (the re-read row above).

**Amended 2026-12-13 (Step 3's rulings, items 24 to 30).** Built as: the stamps and the pure rules
in `frontend/helpers.js` (each loader's table of stamps, the per-loader decision of items 25 and 26,
the join checks of item 24, the same-station rule of item 28); the refetch, the build and the swap
in `frontend/systems/shared.js` (`reloadStaticIfBehind`, `swapStatic`, `replaceStations`); and
each system's loader split into a load and a build. `retryUntil` is unchanged: each loader still
boots through it, and a reload is one `retryUntil` per envelope stamp, abandoned when the stamp
moves on. The surfaces the table names are replaced as it says, built off the map and swapped in one
synchronous block whose every step records its undo (item 27). `frontend/map.js:277-278` is
rewritten. AirTrain keeps its stamp and has no reload: no live answer names it, and it changes only
with a deploy (6.3's choices).

### 4.8 The tests and goldens

**Tests that pin today's one-shot shape, updated rather than relaxed:**

- `test_status_static_archives_is_empty_before_any_download`
  (`backend/tests/test_static_shared.py:1482-1489`) asserts `static_archives == {}` after a
  boot with a warm cache. Under 3.5 every held generation publishes an entry.
- `test_njt_static_warmup_loading_to_ready` (`backend/tests/test_api.py:5595`) asserts
  `app.state.njt_static["calendar_dates"]` (`:5609`) beside the comment "The full tables stay
  on app.state for 15b to consume without re-parsing" (`:5607-5608`), and the light-rail test
  asserts `app.state.njt_static["stops"]` (`:5852`). Under 3.1 the generation keeps no whole
  parse (Q14); the light-rail rule's "THE PARSE IS WHOLE" half moves to an assertion on the
  builder's parse.
- `BEHIND` (`backend/tests/test_contract_monitor.py:3219`) and
  `test_production_behind_a_clean_decode_fails_and_says_redeploy` (`:3258`) pin the word
  "redeploy" that 3.5 replaces.
- `test_the_schedule_code_is_a_warn_on_the_health_line_with_its_note`
  (`backend/tests/test_contract_monitor.py:3464-3486`) pins the `njt-schedule-behind` note
  verbatim, "production:njt-schedule says whether a redeploy fixes it" included, and
  `test_the_lines_code_is_watched_and_explained_in_words` (`:4841-4857`) asserts "never
  re-fetches" in the `subway-lines-degraded` note: the two notes 4.6 moves.

One mirror test moves with the status model rather than with the one-shot shape:
`test_the_counts_this_reads_are_the_counts_the_app_publishes` (`:3446-3453`) holds the
monitor's mirrored counts equal to `NjtFeedHealth`'s fields less `total`, `ok` and `failed`
(`:3453`), so the generation and 3.8's counts that `njt_feeds` gains (3.5) land in the
monitor's mirror or in that exclusion set in the same change.

**The goldens.** No golden should move. The stamp rides an envelope or a header and the
generation's id rides internal live state, so no decoded row gains a field, and the decoder
goldens compare rows. One exception was posed rather than predicted, and Q8 decides it (Amended 2026-11-28, Q8): Q8
withholds a refuted or unjoined trip's last-stop name on either of that trip's marks, a call at a
stop id the held table lacks or a pair above 250 km/h, so
`backend/tests/fixtures/njt_tu_expected.json` (68 trains, 3
of them unjoined; 648 rows, 14 unjoined; counted from the golden's `identity` keys for this
design on 2026-11-28) moves for any unjoined trip either mark names. On that capture's right
table, 6 of 90 trips have a pair above 250 km/h (arm A of `speed_witness.py`, re-derived by
`verify_speed.py`); whether any of them is one of the unjoined is not measured. A count that
moves is explained in the commit that regenerates it, never absorbed (PR #108's 4.6).

**New tests**, each named by what it pins: the builders are pure (no `app.state` write and no
socket, under the hermetic guard the audit scripts use); the swap is one reference (a builder made
to raise on a second build assigns nothing, the instrument of `verify_m4a.py` part F; a 1 ms
watcher cannot tell, since the block it would watch holds no await, 2.4.1); a poll that awaited
across a swap serves no row under the other generation's names; the PATH poll reads one
generation; one refresh at a time (two checks due at once build in turn, 3.10); and the refresh's NJ Transit path sends no getToken POST in each case of 2.7's tables that no test drives today (a static download on a token another caller minted, a real socket cut after a 200, a close-delimited cut, the trailing bytes, a token killed mid-download, a refresh beside polls at the ceiling), with the contract tier gaining a refresh beside both pollers and the simulator's mint count asserted (`tests/contract/test_contract_api.py:1215` and `:1871` pin today's static mint counts). **Amended 2026-11-28:** and the cases the answers add: a refresh during an allowance hold borrowing the over-age token with 0 getToken POSTs, the shape of `m9_token_during_refresh.py`'s R5b (5.1 item 25); one refused token posted once across two decodes, one getGTFS POST (Q18); a getGTFS usage-limit refusal reading `failed` with its reason and waiting for its timer (Q2); the interlock keeping the live generation while the trains are in step under it and the candidate's decode is behind or joins fewer (Q21); no build started before every warmup's first return or attempt and the bus build's return (Q25); a refresh refusing an NJ Transit candidate that schedules no service on today's Eastern date while the live generation does, the same archive promoted at a cold start (Q12 (a)); and each build's memory record present (Q6). **Amended 2026-11-28 (second ruling, Q21):** and the second ruling's: a check the interlock holds back resetting `consecutive_failures` to 0 and restarting the age arm's clock, so a hold kept past three timer periods raises no `static-refresh-failing`; and `held_back_since` and `held_back_content` set by a hold, kept across holds of one `content`, taken anew for another, cleared to null by `unchanged` or `promoted` and by a `refused` check of another `content`, and left as they were by `failed`, `deferred`, a `refused` check that reached no `content` and a `refused` check of the same `content` (Amended 2026-11-28, fourth ruling, Q21). **Amended 2026-11-28 (third ruling, Q21):** and the third ruling's: `static_archives.njt.interlock_counts` set by a check that ends `held_back` and by an NJ Transit refresh's `promoted`, the promotion after the neither-can-judge hold's one timer period included, each publishing both decodes' `joined`, `checked` and `number_mismatches` and the body's `trip_updates`, equal to the decodes the test drives; and null after an `unchanged`, `refused`, `failed` or `deferred` check and after a cold start's promotion. **Amended 2026-11-28 (fourth ruling, Q21):** and the fourth ruling's: a hold ended by a `refused` check of another `content`, both fields null after it, where a `refused` check of the same `content` and one that reached no `content` leave them; and a check with no trip-update body kept, and one whose kept body the trains poll decoded more than `OBS_MAX_S`, 600 s, before it, each held back as neither decode can judge, with `interlock_counts` set and `trip_updates`, `live` and `candidate` null, and promoted one timer period after `held_back_since`.

**Asserted today that this makes false:** `backend/tests/test_static_shared.py:1483-1484`, "A
cold boot with a warm cache downloads nothing, so the map is empty".

### 4.9 The audit reproductions

Under both directories' own rule, a fixed finding's script is rewritten in the change that
fixes it to pin the repair ("As fixes land, rows move to FIXED and their scripts are rewritten to pin the repair", `docs/reviews/audit-2026-10-12/README.md:34-35`; `docs/reviews/audit-2026-09-05/README.md:23-24`). Each carries its before beside its after. All
four that still reproduce exited 0 at `16d1c19` when run for this design on 2026-11-28 by
`run_witnesses.sh` (hermetic: credentials blanked, `-I -B`, a fresh `TMPDIR`), and again when
re-run by its verifier:

| Script | Reproduces today (its DISPOSITION) | Flips at |
| --- | --- | --- |
| `docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py` | "all 6 static tasks return permanently, each loader runs exactly once, and a 30-day-stale, calendar-expired NJT snapshot keeps serving as ready with max-age while nothing reloads or revalidates" (its measured age is 2,678,400 s, 31 days) | Step 1 for its NJ Transit arm, Step 4 for the other five |
| `docs/reviews/audit-2026-09-05/f06_partial_startup_no_recovery.py` | one injected Metro-North failure leaves `ready` with Metro-North stops `None` after exactly 1 attempt per system across 100 shortened retry intervals, and `ensure_index` builds once | Step 4 |
| `docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs` | "All 11 frontend static loaders retried through 3 refusals, took 1 usable answer each, then made 0 requests in 25 simulated hours ... 0 of the changed coordinates reached the map" | Step 3 |
| `docs/reviews/audit-2026-10-12/a09_unbounded_upstream.py` | arms 2 and 3 stand: 536,871,856 bytes, 70,005 members and 2,147,483,720 declared bytes promoted; arms 1 and 1d pin their repairs | does not flip: its ceilings are out of scope (the list before section 1; 5.3). Its arm 1 drives the real subway warmup under a 10 ms attempt deadline, so the restructured warmup must keep it green, and its arm 1d's rule, the shortest of three attempts' longest heartbeat gaps under a quarter of the loader timed alone (89 ms against 1,170 ms when the arm was written, ledger:425), is the form Step 1's stall check takes |

The A06 frontend witness's kill record already names the repair's shape twice: among its
second fixes, each exit 1, re-reads on "a new static generation (in a body key or a header)";
and in its adversarial round, each exit 0 before the script was hardened and exit 1 after, "one
keyed on a `static_generation` body key no fixture carried"; the hardened script "gives every
live body seven announced keys" (`docs/reviews/audit-2026-10-12/README.md:117`). The rewrite serves the stamp in its fixtures,
so what it measures is the page's repair and not a fixture that happens to carry a key.

**Asserted today that this makes false:** each of the first three exits 0 because its defect
holds, so each green run is a report that a process or a tab is holding an old publication;
they are the files whose passing this build is meant to break.

### 4.10 README and the runbook

The README states the cure as a deploy: "a running process does not re-fetch an archive it has
promoted, so a corrected upstream publication is picked up by redeploying, not by waiting"
(`README.md:790-791`), and of `njt-schedule-behind`, "a redeploy is what loads the current
schedule" (`README.md:962-963`). Both are rewritten to the refresh. The README has no runbook
for the hand Redeploy, though it ended two of the three incidents (record:592). One is added, for when the refresh did not take: read
`static_archives.<archive>`'s `last_check` and `last_refresh_error`; if the publication is good
and the process will not take it, Railway's Redeploy, not Restart (the record's own words,
record:589), whose cost is measured: 28 s from `in_progress` to the first promotion
and 34.7 s to NJ Transit's on 2026-11-28, 69 to 93 s to the first on the six cold starts of
2026-11-01 to 2026-11-22 (each deployment record's statuses, read with `gh api`, set beside the
recorded promotion times by `durations.py` and again by `rederive.py`), and one cold mint
(`backend/njt_auth.py:172-173`); the Redeploy is a deploy like any other under the read before a deploy, below, and for NJ Transit's own refresh it goes ahead only as that read's exception (Amended 2026-11-28, third ruling, Q21), licensed by a FAIL on `production:njt-schedule`, below, and not by `last_check` or by the operator's judgment alone (Amended 2026-11-28, fourth ruling, Q21). **Superseded 2026-12-12 by ruling L (Ben's decision, Claude's fifth pass on PR #165): nothing licenses a Redeploy for NJ Transit's refresh; it is Ben's recorded decision (4.10's amendment of that date, 6.2's record of the fifth pass).** Whether a Restart keeps the data directory is not measured
(`railway.json` sets `restartPolicyType` `ON_FAILURE` and says nothing of the disk), which is
why the runbook names Redeploy. **Amended 2026-11-28 (Q21):** a check held back by Q21's interlock,
"the trains are not on this publication yet", is not the runbook's case without a FAIL on `production:njt-schedule` (Amended 2026-11-28, fourth ruling, Q21): a Redeploy would load the
publication the trains are not on, which the interlock exists to keep out and which nothing then
returns from, so for a held-back check, and while a hold is in force whatever the last check's outcome (`held_back_since` not null; Amended 2026-11-28, third ruling, Q21), the runbook says to wait for the trains, or for the hold's one
timer period where neither decode can judge, no trip-update body the trains poll decoded within `OBS_MAX_S` among those cases (3.2; Amended 2026-11-28, fourth ruling, Q21). On a FAIL on `production:njt-schedule` the Redeploy goes ahead instead, whether or not a hold is in force, below (Amended 2026-11-28, fourth ruling, Q21). **Superseded 2026-12-12 by ruling L (Ben's decision, Claude's fifth pass on PR #165): nothing licenses a Redeploy for NJ Transit's refresh; it is Ben's recorded decision (4.10's amendment of that date, 6.2's record of the fifth pass).** A `refused` check of another `content` ends the hold (3.5), and with it this wait: the state is then `refused` with no hold, which the read below does not pass, and a Redeploy for NJ Transit's refresh goes ahead only on that same line (Amended 2026-11-28, fourth ruling, Q21). **Amended 2026-11-28 (second ruling, Q21):** the Redeploy is one case of any deploy. A merge that Railway deploys while NJ Transit's last check is `held_back` is a cold start (3.9), and it loads the publication the interlock is holding back, with nothing to return from: a cold start has no interlock, and this design does not give it one. So the runbook says, for any deploying merge (Amended 2026-11-28, third ruling, Q21): before it, read `static_archives.njt`'s `last_check`, `held_back_since` and `last_checked_at`, and `/healthz`'s `degraded` (Amended 2026-11-28, fourth ruling, Q21), and go ahead only when `last_check` is `unchanged` or `promoted`, `held_back_since` is null, `last_checked_at` is no older than one of NJ Transit's timer periods, 6 h at Q2's period (every 6 hours and not jittered, 3.2, 4.2), and `/healthz` names neither `njt-mint-quota` nor `njt-mint-allowance` (Amended 2026-11-28, fourth ruling, Q21); otherwise wait for a check that reads so, and under a mint hold for its end, the next Eastern midnight plus 60 s for either hold (3.4) (Amended 2026-11-28, fourth ruling, Q21), unless the deploy cannot wait, and record the four values read (Amended 2026-11-28, fourth ruling, Q21) and the choice in that merge's pull request. This follows from Q21's own reason, that a Redeploy would load the same file. **Amended 2026-11-28 (third ruling, Q21):** the read is of the state, and it passes only on a good one. The question before a deploy is whether a cold start would load what production already serves, and with no volume (Q11) the running process is the only place the good generation lives, which a deploy discards. Each other state leaves the question open or answers it no: a hold in force, whatever the last check's outcome, since the cold start loads the held-back publication; `refused`, since NJ Transit serves a publication the refresh's gates turned away, and Q12 (a)'s and Q13's refusals are a refresh's only (3.3), so a cold start can promote it, while where a gate both share refuses it the cold start holds no NJ Transit generation at all; `failed` or `deferred`, since the refresh could not compare, and a cold start depends on the same API; and a last check older than a period, since its outcome is stale. A mint hold, which `/healthz` names and no read of `static_archives.njt` sees, answers it no as well, since a cold start must mint (`backend/njt_auth.py:172-173`): under the quota it cannot until Eastern midnight, so the deploy leaves NJ Transit dark where the running process is serving it, and under the allowance the process has already minted four times that day (`DAILY_MINT_ALLOWANCE`, 4 by default, `backend/njt_auth.py:219`) for a cause not yet known, and a new process could spend the account's remaining mints the same way (Amended 2026-11-28, fourth ruling, Q21). So the Redeploy for NJ Transit's refresh is licensed by a FAIL on `production:njt-schedule`, in whichever words 4.6 gives it, and not by `last_check` or by the operator's judgment alone (Amended 2026-11-28, fourth ruling, Q21). That line shows three things no read of `static_archives.njt` can: the run's own download succeeded, the app's gate accepted it, and the trains decode clean against it, since, where production's decode is behind (1.2's conditions 1 to 3), it FAILs only where the run made its own decode against the schedule it downloaded and that decode can judge and agrees with that schedule, and the app's gate did not refuse the download, and WARNs otherwise (1.2's conditions 4 to 6; `backend/scripts/contract_monitor.py:3614-3647`, the FAIL at `:3648-3652`); so a cold start would load a publication the trains are on (Amended 2026-11-28, fourth ruling, Q21). On that line the Redeploy goes ahead as the read's exception whatever `last_check` reads, `deferred` included, and whether or not a hold is in force, the line being a later and independent judgment of the trains than the hold's; the read's fourth condition still applies, so under a mint hold it waits for that hold's end, the next Eastern midnight plus 60 s (3.4), unless Ben decides otherwise, and the choice is recorded (Amended 2026-11-28, fourth ruling, Q21). Without that line there is no Redeploy for NJ Transit's refresh, and for another archive the runbook stays as written above (Amended 2026-11-28, fourth ruling, Q21). A Redeploy is not a merge and has no pull request, so for NJ Transit's refresh the four values, the monitor's line and the choice go in the day-one record that opens that deploy's close-out branch, in the ledger, the house's practice since the Redeploy of 2026-11-28, whose first instance is `5df5707` (Amended 2026-11-28, fourth ruling, Q21). What no read can see is recorded as a limit and not closed: a publication newer than the last check, for up to one timer period, 6 h at Q2's period. A deploy in that window starts cold on a publication no interlock judged, and it corrects itself only when the trains move. It is a second case in which Q11's volume would be revisited (Amended 2026-11-28, third ruling, Q11; What this order leaves for later), since a kept last-good generation is what would give a cold start something to judge against.

**Amended 2026-12-10 (Step 2's rulings, ruling 4): the read before a deploy gains a fifth condition, no publisher refusing.** A cold start downloads all six archives and holds nothing from before, so a publisher whose host refuses at that moment leaves its system with no schedule until the next cold start. On 2026-12-10 NYC Ferry's whole host answered HTTP 503 for hours (run 503 and Claude's reads, in the ledger's record "PR #158's deploy to Step 1's"); a deploy then would have dropped the ferry. So the read also asks that `/api/status` name no failing feed (`subway_feeds.failed`, `railroad_feeds.failed`, `path_feeds.failed`, `ferry_feeds.failed` and `njt_feeds.failed` all empty) and that the newest scheduled monitor run's static lines show no publisher unreachable; otherwise wait. A Redeploy under ruling 1's licence is not exempt. Step 4's per-component retry, which lets a running process recover a component it could not load (Q20), is the point at which this condition is read again: until then a cold start is the only recovery for a publisher that refused it.

**Amended 2026-12-10 (Step 2's rulings, rulings 1 and 2): which FAIL licenses the Redeploy, and where another archive's is recorded.** The newest scheduled run's FAIL on `production:njt-schedule` licenses NJ Transit's Redeploy, and only while it still describes production: a check production completes after that run's download that reads `promoted` voids the licence, since the refresh took the publication, and so does `/healthz` no longer naming `njt-schedule-behind`. The operator reads `static_archives.njt` and `/healthz` immediately before the Redeploy and records the licensing run (number, databaseId, `created_at`) beside the read's values. **Amended 2026-12-11 (Claude's pass on PR #165, item 5):** the void clause is read from two values the FAIL prints, when that run's NJ Transit download completed (UTC, to the second) and production's `static_archives.njt.generation.promoted_at` beside it: a `promoted_at` later than the download time voids the licence, whether the FAIL printed it or the read before the Redeploy finds it. **Amended 2026-12-12 (Claude's fourth pass on PR #165; rulings F, Ben's decision, and G to K):** the licence is the newest scheduled run's FAIL on `production:njt-schedule` that carries "this FAIL licenses the README's Redeploy", which either arm writes only for a download this run vouches for (rulings I, J); the read before the Redeploy is four clauses with no exception and no count, any of which voids it: the code no longer named, a promotion after the download, a hold on record, the refresh working; outside the licence a Redeploy is Ben's recorded decision (ruling K). The record of the fourth pass in 6.2 has each. **Superseded 2026-12-12 by ruling L (Ben's decision):** the licence is withdrawn, rulings F, G, H and K with it. The README's rule: the Redeploy for NJ Transit's refresh is Ben's recorded decision and nothing licenses it; the default is to wait while the refresh is working, its next check the cure; the question arises only where the refresh is not curing itself (`static-refresh-failing` named, a deferral that stays, or a stopped refresh); the read, taken twice a minute apart and again after `last_checked_at` moves, is recorded with what weighs against a Redeploy, each named with the review that found it, as considerations and not clauses; conditions 4 and 5 of the read before a deploy stay rules. A Redeploy for another archive's refresh is recorded where NJ Transit's is: a day-one record in the ledger that opens a docs-only close-out branch, with the read's values and the choice; "that merge's pull request" is a deploying merge's place only ("Open at the build", items 9 and 10).

**Asserted today that this makes false:** `README.md:790-791` and `README.md:962-963`, as
quoted, and `README.md:1298-1299`, which quotes the monitor's FAIL text "production's schedule
is behind NJ Transit's publication: redeploy" (`backend/scripts/contract_monitor.py:3651`), the
words 4.6 rewrites.

---

## 5. What this does not decide, and the open questions

### 5.1 Proposed in the body, not asked

Each is named here so a decision can reject it by name rather than find it in passing, as
Amendment 1's A1.5 did. Where a question in 5.2 settles part of one, it is named beside it.
**Amended 2026-11-28:** the Decisions accept every item as proposed except item 25, which is
reversed, and item 24, which is amended with it; item 37 is amended by Q6's reversal and Q25. Items
2, 15, 26 and 27 gain what Q13, Q14, Q21, Q18, Q2 and Q6 add, and each item that named a question
as open now states the decided rule, marked.

1. The scope set before section 1: the age limit on a stalled feed's rows left to the freshness
   contract, one process with one worker, and A09's ceilings taken up only as far as a refresh
   needs (the list before section 1; 5.3).
2. One immutable generation per archive (`njt`, `subway`, `railroad_LIRR`, `railroad_MNR`,
   `path`, `ferry`) and one for the bus index, holding only what readers read, `njt_stop_schedule` aside (item 14; by Q14 the whole NJ Transit parse, `railroad_static` and `path_static` go), with the identity
   of 3.1: archive, sha256, `content`, size, `etag`, `last_modified`, `feed_version`, service
   span, `degraded_members`, `trailing_bytes` (Q13), `built_at` and `promoted_at` (3.1; Amended 2026-11-28, Q13 and Q14).
3. The `content` digest beside the sha256 (each member's name, CRC-32 and size from the zip's
   central directory), with "unchanged" meaning equal `content` and the page's stamp a prefix
   of it (3.1, 3.7); whether the sha256 alone would do is what Step 0 measures (Q17). (Amended 2026-12-09: it would not; Q17's answer, 6.0.)
4. `feed_info.txt` and the service span read for identity only, not as new gates (3.1, 3.3).
5. A pure builder per archive, `build(archive, path, *, now)`: no `app.state` write, no socket,
   no module-path constant, run in a worker thread, with NJ Transit's body write and the hashing
   moved into it (3.1, 4.1; Amended 2026-11-28, Q16: a thread).
6. The worker awaits each build to its end, with a deadline on the transfer and none on the
   build (3.1, 4.2).
7. The swap as one assignment, `app.state.static[archive] = gen`, with three of the four
   `*_static_status` strings derived from whether a generation is held and NJ Transit's
   `not-configured` kept as the cold start's terminal state (3.1, 4.2).
8. `promoted_at` as the instant of that assignment, and `/api/status`'s `last_promoted_at`
   redefined to it; the stage renamed over the cache after the assignment, so the file on disk
   is a cache of the bytes, not the state (3.1, 3.5, 4.5).
9. The reader rule: each reader takes the reference once per poll or per request, the PATH
   poll's two reads and `/api/bus-route`'s two flags included (3.1, 4.3, 4.4).
10. The live-state rule: live rows, `njt_feed_health` and `njt_behind_run` carry their
    generation, and an NJ Transit behind run ends at the swap; anchors of another generation
    are dropped; retained trains are never merged across generations; `path_identity` starts a
    new epoch; ferry buckets carry their generation; `_ARCHIVE_STATUS` is replaced by the held
    identity (3.1, 4.3).
11. On a swap the poll loop's sleep ends early, so the next cycle, all six refreshers of
    `FEED_REFRESHERS` (`backend/pollers.py:1268-1275`), the buses' included, starts at once; a cycle in flight is neither cut short nor joined by a second poll; until the first
    poll under the new generation lands, the older rows are served only under their own
    generation's names, and the old generation lives while any live row carries it (3.1, 4.3;
    Amended 2026-11-28, Q22: a failed subway group's retained rows are dropped at the swap).
12. The bus index's generation as a directory named by its identity, swapped by reference, the
    old one removed once no request holds it, its identity carrying one identity per borough
    archive, `boroughs`, from which each borough is checked and compared (3.1, 3.2, 3.5, 4.1;
    Amended 2026-11-28, Q23: one borough's change rebuilds all six into a new directory, and a
    bus refresh with a failed borough is `failed`).
13. AirTrain outside the refresh, its stamp the committed file's sha256 (3.1, 4.4).
14. `njt_stop_schedule` kept in NJ Transit's generation until the branch that reads it (3.1, 4.1;
    Amended 2026-11-28, Q14, Ben's answer).
15. One refresh worker with one queue, and six outcomes for a check: `unchanged`, `promoted`,
    `refused`, `failed`, `deferred` and `held_back` (3.2, 4.2; Amended 2026-11-28, Q18 and Q21: a
    deferral, NJ Transit's only, for no token to borrow or a borrowed token refused, is counted
    apart from `consecutive_failures`, as a held-back check no longer is (Amended 2026-11-28,
    second ruling, Q21: it is a good check, below); a refused token is posted once; and Q4's age
    arm leaves out only time under a hold that `njt-mint-allowance` or `njt-mint-quota` already
    names).
    **Amended 2026-11-28 (second ruling, Q21):** a check Q21's
    interlock holds back is a good check, as `unchanged` and `promoted` are: it resets
    `consecutive_failures` to 0 and restarts Q4's age clock, one definition for both arms, and
    `held_back_since` and `held_back_content` show the interlock's hold (3.5).
16. A conditional GET with the held ETag and Last-Modified for every public URL, and after a 200
    the `content` compared before anything is built (3.2, 4.1).
17. NJ Transit's check as a full `getGTFS` download on the borrowed token, compared by
    `content`, and NJ Transit's public `rail_data.zip` not used as a trigger (3.2).
18. The behind-run trigger at the start of a behind run, not at the 600 s hold (3.2).
19. A validity trigger for every archive with a service span, fired when a generation enters its
    band and when its span ends (3.2; Amended 2026-11-28, Q19: the band is 30 days, and the trigger
    fires once per generation at each of the two crossings, the timer otherwise).
20. The backoff's shape: rising rungs jittered 0.9 to 1.1, a ceiling no longer than the
    archive's own timer period, continued while any of the evidence holds and ended only when none
    does, a run that starts just after a promotion taking the next rung rather than a check at
    once (3.2; Amended 2026-11-28, Q2, Q3 and Q20: 10, 20 and 40 minutes and then every 60, the
    ceiling, while the evidence holds; a refused or failed NJ Transit check climbs the same rungs
    while the evidence holds and otherwise waits for the next timer tick; a public archive's
    refused or failed check waits for its timer; a getGTFS usage-limit refusal is `failed` and
    climbs no rungs, evidence or not).
21. A component that failed at the cold start, a railroad system or a bus borough, retried as its own entry on the failure rungs without a deploy (3.2, 4.2; Amended 2026-11-28, Q20: the rungs are 15, 30, 60 and then 300 s, jittered 0.9 to 1.1, until it holds a generation, and then its timer), which is F06's and A05's recovery.
22. A refresh runs a cold start's gates, with `cache_serves` meaning "the live generation's
    decorative member draws": replacing mode in the ordinary case, the cold-start rule when the
    live generation is itself degraded or there is none, as for a component that failed at the
    cold start (3.2, 3.3, 4.1; Amended 2026-11-28, Q12, Q13 and Q21: a refresh also keeps out three
    candidates a cold start would take, refusing one that schedules no service on today's Eastern date
    while the live generation does (Q12 (a)) and one with bytes after the archive's end (Q13), and,
    from Step 1, holding back one the trains are not on yet (Q21); Amended 2026-11-28, second ruling,
    Q21: only the last is `held_back`, the other two `refused`).
23. A refused or failed refresh keeps the live generation, and the worker records each check's
    outcome itself, outside `staged_fetch`, so a check cut by a deadline is recorded (3.3,
    4.2); Q4's code also names an NJ Transit generation held past its `service_through` with no
    accepted replacement (3.3, 3.5; Amended 2026-11-28, Q4 and Q12: Q12 (b) keeps that generation serving under Q4's
    code, its service end on `/api/status`).
24. Borrow, never mint: the refresh borrows whatever token the pollers are being served, through a
    hold as well and whatever its age (item 25), and never calls `get(_mint)`, `invalidate` or
    `confirm`; it defers when there is no token or the post is refused; a token getGTFS has
    refused is posted once, the next post waiting for a token of a different mint (Q18); and a
    getGTFS usage-limit refusal is `failed` with that reason, not a deferral (Q2) (3.4, 4.1;
    Amended 2026-11-28, item 25, Q2 and Q18).
25. The refresh does not borrow an over-age token through a hold. This is reversible: borrowing
    it would mint nothing either (3.4). **Amended 2026-11-28: reversed.** The refresh borrows the
    token the pollers are served through a hold, whatever its age, and still never mints,
    invalidates or confirms (3.4). The pollers use that same token throughout a hold, borrowing it
    mints nothing, and an allowance or quota hold can last to the next Eastern midnight plus 60 s
    (`backend/njt_auth.py:1107-1112`, `:1164-1165`), so sitting it out only delays a schedule the
    trains may already be on. Q18's posted-once rule keeps the refresh from re-posting a token the
    download endpoint refuses.
26. The proof witness's nine cases and its four named mutations (3.4, 6.1; Amended 2026-11-28, Q2,
    Q18 and item 25: a token borrowed through a hold, a refused token posted once and a
    usage-limit refusal added to the six cases, and the mutation that re-posts a refused token to
    the three).
27. The `/api/status` fields of 3.5 for every archive and the bus index, each present from the
    cold start's first assignment, among them `last_build_memory`, each build's resident memory
    before and after and the process's high-water mark, read on Linux (Q6), and `last_check`'s
    value `held_back` (Q21) (Amended 2026-11-28, Q6 and Q21), and `held_back_since` and `held_back_content`, when the current hold began and the held-back candidate's `content`, null when there is none (Amended 2026-11-28, second ruling, Q21), and `interlock_counts`, what Q21's interlock judged by, the body's `trip_updates` and under `live` and `candidate` each decode's `joined`, `checked` and `number_mismatches`, set at every check in which the interlock judges and null when the last check judged nothing (Amended 2026-11-28, third ruling, Q21), its three members null where the interlock had no usable trip-update body, none or one the trains poll decoded more than `OBS_MAX_S`, 600 s (`backend/cache.py:91`), before the check (Amended 2026-11-28, fourth ruling, Q21), and `njt_feeds` gaining its generation and 3.8's counts (3.5,
    4.5).
28. `production:njt-schedule`'s FAIL reading "the refresh did not take" with the refresh fields
    beside it, today's words kept against an older revision, and the other notes that prescribe
    a redeploy rewritten (3.5, 4.5, 4.6, 4.10); that FAIL, in either words, licenses the runbook's Redeploy for NJ Transit's refresh, and nothing else does (Amended 2026-11-28, fourth ruling, Q21). **Superseded 2026-12-12 by ruling L (Ben's decision, Claude's fifth pass on PR #165): nothing licenses a Redeploy for NJ Transit's refresh; it is Ben's recorded decision (4.10's amendment of that date, 6.2's record of the fifth pass).**
29. A monitor check of the held generation against upstream for every archive, the bus archives
    through their S3 ETags, with 3.5's verdict rule (3.5, 4.6, 6.5).
30. The page's stamp: a response header on the static endpoints and a `static_generations` body
    field on the envelopes and boards, an envelope's stamp being the generation its rows were
    decoded under (3.7, 4.4; Amended 2026-11-28, Q24: `AlertFeed` carries one per system).
31. Two URLs per static endpoint: the bare one `no-cache` with an ETag of the stamp and the body's hash, the stamped
    `?g=` one `public, max-age=3600`, and any other stamp answered with the live generation under
    `no-cache`; for an endpoint built from two generations, the ETag and `g` naming both (3.7, 4.4).
32. On a stamp change the page refetches only that archive's endpoints and replaces its
    registries in one assignment, the route lines drawn from the old payload cleared before the new ones draw; it joins rows to tables only within one stamp, the station-alert join included, since `AlertFeed` carries each system's stamp and a system's alerts are left off its stations while the stamps differ (Amended 2026-11-28, Q24), and draws an
    envelope whose stamp it lacks where the server placed it (3.7, 4.7).
33. A live request naming a static id carries its table's stamp, and the server answers a
    mismatch as stale (3.7, 4.4).
34. The decode counting `running`, `missed` (not ADDED) and `added`, ADDED told by `schedule_relationship` with the empty id checked beside it, served on `njt_feeds`; the
    MISS trigger at the start of a MISS run, which holds until a decode says otherwise; and the
    MISS code being `njt-schedule-behind` itself, its run given a second
    arm (3.8, 4.3; Amended 2026-11-28, Q9, provisional: 3 or more misses that are not ADDED in one
    decode start a MISS run, which ends only at a decode that can judge and counts none; 5 or more
    making 10% or more of the running trip updates, held 600 s, raise the code).
35. The decode counting calls at stop ids the held table lacks and pairs above a speed, served
    on `njt_feeds`; past Q8's decode threshold a stop run starts, which triggers a check and holds
    until a decode says otherwise, and a refuted or unjoined train that either mark names takes
    `_destination`'s fallback (3.8, 4.3; Amended 2026-11-28, Q8, provisional: 5 or more trips in one decode
    calling at a stop id the held table lacks, or 25% or more of its measured pairs above 250
    km/h, start a stop run, trigger a check and raise `njt-schedule-behind`, held 600 s; a stop run
    ends at a decode in which no trip calls at a stop id the held table lacks and under 25% of its
    measured pairs exceed 250 km/h; the mark's speed is 250 km/h).
36. The hand Redeploy kept and documented as the fallback, with its measured cost (3.9, 4.10;
    Amended 2026-11-28, Q11: no volume, revisited if a deploy meets an upstream outage; Amended 2026-11-28, third ruling, Q11: or if a deploy starts cold on a publication newer than NJ Transit's last check, which no read before a deploy sees).
    **Amended 2026-11-28 (second ruling, Q21):** the runbook covers any deploying merge, not only
    the Redeploy, since a cold start has no interlock (4.10); before one (Amended 2026-11-28, third ruling, Q21), `static_archives.njt` and `/healthz` are read (Amended 2026-11-28, fourth ruling, Q21), and the merge goes ahead only when `last_check` is `unchanged` or `promoted`, `held_back_since` is null, `last_checked_at` is no older than one of NJ Transit's timer periods, 6 h at Q2's period, and `/healthz` names neither `njt-mint-quota` nor `njt-mint-allowance` (Amended 2026-11-28, fourth ruling, Q21); otherwise it waits for a check that reads so, and under a mint hold for its end (Amended 2026-11-28, fourth ruling, Q21), unless the deploy cannot wait, and its pull request records the four values read (Amended 2026-11-28, fourth ruling, Q21) and the choice.
    **Amended 2026-11-28 (third ruling, Q21):** the Redeploy for NJ Transit's refresh that did not take goes ahead only on a FAIL on `production:njt-schedule`, as the read's exception whatever `last_check` reads, `deferred` included, and whether or not a hold is in force, under a mint hold only after that hold's end, the next Eastern midnight plus 60 s (3.4), unless Ben decides otherwise; without that line there is none, and its four values, the monitor's line and the choice go in the day-one record that opens that deploy's close-out branch, in the ledger, the house's practice since the Redeploy of 2026-11-28, first instance `5df5707` (Amended 2026-11-28, fourth ruling, Q21); and a publication newer than the last check is a limit no read sees (4.10).
37. One refresh at a time across the archives and the bus index (3.10, 4.2). **Amended 2026-11-28
    (Q6 and Q25):** Q6 sets no memory ceiling and no memory case of `deferred`; in its place each
    check that builds records the process's resident memory before and after the build and its
    high-water mark, read on Linux (3.5, 3.10), Step 1's watch reads them, and Q6 reopens if the
    limit, the plan or the archives' sizes change. By Q25 the worker starts no build until each
    cold-start warmup has returned or ended its first attempt and the bus build has returned. One
    refresh at a time stays.
38. The tests and witness rewrites of 4.8 and 4.9, and the order of section 6, NJ Transit first,
    with its witnesses, mutations and watches.
39. In a refresh, an empty result from a lenient subway loader, `load_subway_stations`' `{}` or, for a `shapes.txt` the gate passed, `load_subway_route_shapes`' `[]`, is a refusal, not a promotion (3.3, 4.1, 6.4).
40. F09 and H2 taken up only where a builder raises (section 6, its last paragraph). NJ Transit's geometry builder raising on a nonfinite coordinate, as F09's witness found it does ("the real geometry builder raises", audit-2026-09-05.md:431), is a refusal that keeps the live generation (3.3); the finite and range checks H2 asks of the parsers (ledger:545-547) are not built here. A refresh, running a cold start's gates (3.3), would then promote a subway publication with a nonfinite stop coordinate and serve it as `"lat":null`, as a cold start does today (audit-2026-09-05.md:431).

### 5.2 The open questions

Each is phrased so a yes, a no or a number settles it, save the words and the surface Q7 asks for
if its answer is no, with the recommendation stated and the
evidence beside it, in PR #108's section 5 form. The questions are to be kept as posed when
they are answered, because a question rewritten after its answer stops being evidence of what
was asked. **Amended 2026-11-28: all twenty-five were answered on this date, and the answers are
recorded below in Decisions, 2026-11-28.** The questions and their recommendations below are kept
exactly as posed; sections 3, 4 and 6 and the items of 5.1 state the decided rule, so the body is
the thing to build from.

**Q1. Should NJ Transit's check be triggered both by a timer and by the evidence, the evidence
being `njt-schedule-behind`'s run, the MISS share and the stop witness?** The evidence alone misses a
republication that renumbers nothing; the timer alone finds the same bytes while the trains
already contradict them. On 2026-11-03's shape the mismatch rule sees nothing: with the old
seven-digit ids held and the realtime on the new ones, a stand-in decode of 50 realtime ids
against the 131 held ones joined 0 and checked 0, and `behind_run` returned `None`
(`miss_share.py`, re-derived by `recount.py`); production on 2026-11-07 at 00:19 UTC
(2026-11-06 19:19 Eastern) placed 56 of 56 trains on ids its archive lacked (PR #137's body),
none of them ADDED, since all 56 matched the new `trips.txt` on trip id and an ADDED train is
served under its `njt:` key instead (`backend/feeds/njt.py:853-858`); and the code says so of
itself: "WHAT IT CANNOT SEE is a schedule behind by misses alone" (`backend/models.py:1348`).
The monitor, on misses alone, WARNs at most and only when its own decode checked 20 or more
(`backend/scripts/contract_monitor.py:3606`, `NJT_MIN_TRIPS_FOR_RATIO` at `:653`). Against a
timer alone: NJ Transit's realtime can move before its schedule endpoint. Run 445 (databaseId
42889072568, created 2026-11-10 19:49:15 UTC, 14:49:15 Eastern) counted 41 identity warnings of
three kinds, five pairs named, against a schedule it had just downloaded, and run 446's
download agreed with the trains; the realtime's lead over the API was under 32 h 10 min 48.48 s
and more than minus 19.12 s (`m3_lines_and_bounds.py` and `v3_bounds.py` over the two runs'
logs), so a lead of zero is not excluded. The bounds of 2026-11-27 also allow the API first by up
to 11 h 28 min 26.37 s (2.3), a window a timer check would promote into (3.2;
Q21). *Recommendation: both, with the MISS share counted as
evidence, because 2026-11-03's shape gives the mismatch rule nothing to count.*

**Q2. What should each archive's timer be?** A check that finds nothing costs headers only on
every public URL: all 11 the app fetches, and NJ Transit's public `rail_data.zip`, answered
both `If-None-Match` and `If-Modified-Since` with 304 and no body (`probe_headers.py` at
2026-11-28 09:41:50 to 09:42:41 UTC, and 12 of 12 again by `v_wire.py` at 10:18:07 to 10:18:22
UTC), and the app sends no validator today (`backend/static_shared.py:537-538`). NJ Transit's
token endpoint has no known validator (its response headers are discarded,
`backend/njt_auth.py:716`), so its check is a full download, 4,369,879 bytes for the pull of
the 2026-11-06 publication (ledger:653), and whether `getGTFS`
calls are metered is recorded nowhere (`backend/njt_auth.py:140-146` records only getToken's
ten, and that the usage counter cannot be read). How often each publisher moved in runs 400 to
481 (2026-10-25 to 2026-11-28): NJ Transit's API archive six dated times, with intervals
between visible changes, from creation to creation, from 24.10 h (1 d 0 h 5 min 55 s) to 169.30 h at least and 47.79 h to 192.68 h at most, and at least 24.09 h (24 h 5 min 29.17 s, the runs' logs, 2.2) from run 462's first printed line to run 464's step opening
(`cadence.py` over the `njt-static` lines of 86 attempts, re-derived by `vwindows.py`; a
seventh difference is dated only to runs 425 to 434); the subway once (its `Last-Modified`
2026-10-28 16:39:52 UTC); LIRR and Metro-North at least once each (`Last-Modified` 2026-11-25 22:10:39 and 2026-11-26 17:30:32 UTC, against the 2026-10-14 and 2026-10-15 the ledger read on 2026-10-15, ledger:825, :834-835, with other bytes and other `stop_times.txt` row counts now, 2.2); the ferry at least twice (runs 424 to 425, and
`Last-Modified` 2026-11-27 06:25:01 UTC); PATH (2025-06-06) and the six bus archives
(2026-10-16) not at all (each `Last-Modified` as read by `download.sh` and `probe_headers.py`
on 2026-11-28, and the monitor's lines). A06's repair asks for "jittered, per-source refresh"
(ledger:267), and the warmups already jitter by 0.9 to 1.1 times
(`backend/warmups.py:111`). *Recommendation: every public archive hourly with that jitter,
which is 264 conditional GETs a day for the 11 URLs, each a 304 with no body while nothing
changes; NJ Transit every 6 hours, four full downloads a day, 17,479,516 bytes at the
2026-11-07 size (arithmetic over that literal), leaving the fast cases to Q1's evidence and
Q3's rungs.*

**Q3. When an NJ Transit check finds the publication unchanged, or a new one the trains still
contradict, while the evidence holds, should it retry at 10, 20 and 40 minutes and then every
60 minutes, 60 minutes being the ceiling, for as long as the evidence holds; and should a check
that is refused or fails outright retry on the same rungs while the evidence holds, and otherwise at the next
timer tick?** The lead to cover is run 445's: under 32 h 10 min 48.48 s on 2026-11-10 (23 h 11
min 32.74 s counting run 444 as a conditional witness), and under 23 h 44 min 54.22 s on
2026-11-27 (12 h 41 min 10.89 s counting run 479) (`v3_bounds.py`). Each rung is a full
download on the live token and no mint (3.4). By arithmetic over those rungs, the longest
lead the logs allow costs 35 checks (the one at once, the three short rungs and 31 at the ceiling),
152,945,765 bytes at the 2026-11-07 size; a 120-minute ceiling would cost 19 checks and
83,027,701 bytes and leave a publication unadopted for up to two hours. Where trains are refuted, in the trip-id shapes (1.1.2, 1.1.3), riders are carried
through that time by PR #145's rule, which shows each refuted train its own number (record:589).
In 2026-11-03's shape no train is refuted (joined 0, checked 0, 2.6a): each unjoined train shows
its own number (`backend/feeds/njt.py:819`, `:825`), but it is placed on boards by the held stop
table, as when board 112, titled "Newark Penn Station", listed Morris & Essex trains (ledger:653,
1.1.1), and named by the held table's name for its last stop (`:828`), another station on 62 of
90 stand-in trips (3.8), until Q8's withholding removes that name. Nothing in this design
withholds a board row, so in that shape the time a publication waits unadopted is time riders
read boards built on the held stop table. The warmup's own rungs, 15, 30, 60 and 300 s
(`backend/main.py:163-165`), are for a process that holds nothing; a refresh holds a
generation, so a failed check need not be retried that fast. *Recommendation: yes to both, with
the 60-minute ceiling.*

**Q4. Should a refresh that is refused or keeps failing raise `static-refresh-failing` on
`/healthz`, degraded and never gating, once an archive's `consecutive_failures` reaches 3 or
its last good check is older than three of its timer periods, not counting time its checks
spent deferred (Q18); and should `production:healthz` WARN rather than FAIL on it in a run whose
own upstream static line refuses the same archive?** Never gating, for the reason
every non-gating code gives: the status code is read once, while a build is promoted
(`backend/models.py:1376-1383`), so gating would refuse every build for a fault in the world,
the build that fixes it included (`:1353-1355`); the gating set is three codes (`:1404-1408`).
The monitor already FAILs on any recognized code but the two it WARNs on
(`backend/scripts/contract_monitor.py:332`, `:2856-2857`), so the code reaches a red run
without a new check. Where the same run's upstream check refuses the same publication, the
monitor has a precedent for saying "wait for one it accepts" instead of failing:
`production:njt-schedule`'s refused arm (`:3640-3647`). Three failures is three timer periods
for a public archive at Q2's hour, and three 6-hourly NJ Transit checks or three rungs while
the evidence holds. *Recommendation: yes, that name, that band, degraded and never gating, and
`production:healthz` WARNing rather than FAILing on it in a run whose own upstream check
refuses the same archive.*

**Q5. Should Ben be told that a refresh did not take by (b), an outside poller of `/healthz`
that he sets up outside the repository, and in the repository by (a), a push from the monitor
on FAIL, built on its own small branch before Step 1 rather than in Step 0?** The channel today is the run status: "GitHub's own
scheduled-workflow-failure notifications reach the repo admins"
(`.github/workflows/contract-monitor.yml:11-13`). Runs 480 (databaseId 46070185338) and 481 (46123612408) both ended `failure`, and when Ben answered at 2026-11-28 12:43:47 UTC (07:43:47 Eastern) neither email had arrived, at least 15 h 18 min 0 s and 4 h 44 min 54 s after the two runs ended; which account GitHub notifies for a scheduled workflow is not measured (1.3). The monitor is also slow by cadence: its scheduled runs came a median 11 h 5 min 56 s apart (1.2). On 2026-11-27 `/healthz` carried `njt-schedule-behind` 1 h 2 min 44 s before run 480's FAIL, and nothing reads `/healthz` on a schedule except the monitor (record:666; 3.6). The four options, with what each needs and cannot see, are 3.6's table: (a) a push from the monitor on FAIL, which needs a secret and an outside service and alerts at the monitor's cadence; (b) an outside poller of `/healthz` alerting when `degraded` is not empty, which alerts within its own interval but must read the body, since `/healthz` answers 200 for every degraded code (`backend/routes/status.py:828`, `:853`), and needs an account outside the repository; (c) a GitHub issue opened on FAIL, which needs `issues: write` where the workflow grants only `contents: read` (`.github/workflows/contract-monitor.yml:38-39`), and whose notice rides GitHub's notifications, the path 1.3 could not measure; (d) Railway's own alerts, which read the healthcheck only at promotion (`backend/models.py:1376-1383`) and so cannot see a degraded code. *Recommendation: yes, (b) first, set up by Ben outside the repository; and in the repository (a), on its own small branch before Step 1, since it touches only the workflow and the monitor, deploys nothing, and does not ride GitHub's notifications.*

**Q6. Above what resident memory should a refresh not be attempted, and is it deferred to the
next check when it is not?** The limit is 8 GB: no plan or memory field is in the repository
(`railway.json`, `nixpacks.toml`, and a `git grep` for a plan or a limit), so it was read from
Railway's dashboard, in Ben's two screenshots of 2026-11-28 17:57 and 17:58 UTC (12:57 and 12:58
Eastern), the numbers read off the images by Claude (2.1): memory 8 GB at the plan's maximum,
no lower cap, one replica. By the same reading, read by pixel and good to about 5 MB,
production holding one generation since the Redeploy ran at about 297 to 309 MB, and the day's
highest sample, about 574 MB at the Redeploy, reads as two deployments overlapping, an inference
and not a measurement (2.1). **The arithmetic the recommendation names, with L = 8 GB:** L less
170 MB is 7,830 MB if the dashboard's GB is 10^9 bytes (this document's MB is 10^6), and 8,419.9
MB if it is 2^30 bytes (8,589.9 MB less 170); the screenshot does not say which. Against
production's highest one-generation reading, 309 MB, the smaller of the two ceilings sits 7,521
MB above it (7,830 less 309), about 25 times that reading (7,830 over 309 is 25.3), and 309 MB is
3.9% of 8,000 MB. Even with a whole second set's 202,522,768 bytes of macOS footprint (below)
added to it, production would read about 512 MB, 6.4% of 8,000 MB, and the overlap sample's
574 MB sits 7,256 MB under the smaller ceiling (7,830 less 574). So the ceiling and production
are about 7.5 GB apart: at today's size no refresh would be deferred by it. Every figure below is
macOS, this machine, not Linux. A whole second set added
202,522,768 and 202,195,088 bytes of footprint in two runs of `m1_measure.py generations plain`
and 201,212,072 in one of `v_cost.py gens plain` (`proc_pid_rusage` `ri_phys_footprint`, all
archives in sequence, gates included, cached), and 178,495,859 bytes under tracemalloc
(`m1_measure.py generations trace`). One build at a time is what 3.10 holds the addition to, beside any old generation a failing
family's polls keep alive; the largest build is NJ Transit's: on the public stand-in, alone, cached, 88,470,849 bytes retained
(tracemalloc), a footprint delta of 116.0 MB and a tracemalloc peak of 99.5 MB for gate and load; on the rail-only projection, 62,196,276 bytes retained and 95.9 MB of footprint (`m1_measure.py plain` and `trace`, each archive alone in a fresh process; 2.1's table). The API archive's
last measured size, 4,369,879 bytes, is 1.326 times the public stand-in's 3,295,223 and 1.748 times the rail-only projection's
2,499,303, the shape production serves (2.1; arithmetic over the literals), so its costs may
exceed either stand-in's. *Recommendation: once the limit L is
read, do not start a refresh while resident memory exceeds L less 170 MB (the larger of 116.0 MB scaled by 1.326, 153.8 MB, and 95.9 MB scaled by 4,369,879 / 2,499,303, 167.7 MB, rounded up), record the check as deferred (Q18), and try again at the next check; until
L is read, no ceiling, since none can be grounded.*

**Q7. Should the page replace its tables silently when a generation changes, and if it should say so, in which words and on which surface?** Today an open
tab never replaces them: the A06 witness's page took one usable answer per loader and made 0
static requests in 25 simulated hours while the backend restarted into a changed publication,
and 0 of the changed coordinates reached the map (run for this design four times on 2026-11-28 under Node v26.0.0, 2.5.4). The ledger measured what that costs on NJ Transit's
stop table: of the 172 ids served from the 2026-11-01 archive, 101 named another station in the
2026-11-06 publication and 22 were gone (ledger:610). The page
already changes what it shows every poll without a word: the live envelopes are `no-store`
(`backend/cache.py:300`), and train numbers, destinations and next stops are joined on the
server and read off the row (`frontend/helpers.js:4885`, `:4888`, `:4889`). The page never
fetches `/api/status` (`frontend/helpers.js:1859`), and the status line has no clause for a
schedule's generation. *Recommendation: yes, silently; a sentence about a schedule change gives
a rider nothing to act on, and the tables it replaces only make the map agree with the rows it
already shows.*

**Q8. Should the stop witness, beyond withholding a name, trigger a check and raise a code, at what
threshold for each and for the decode that ends a stop run, and should the name be withheld per trip, on either of that trip's own marks, a call at a stop id the held table lacks or a pair above what speed?** It was measured for this design on 2026-11-28 by `speed_witness.py`, re-derived by
`verify_speed.py`, on four arms, two right and two wrong, every new-numbering arm a stand-in
(no realtime capture with per-call times exists on the new numbering). Stop ids the held table
lacks: none in any right arm, and 20 distinct ids in every wrong arm, on 69 of 90 trips (old
realtime under the new table), 85 of 90 (2026-11-03's shape) and 1,151 of 1,387 (the new
schedule under the old table). Pairs above 250 km/h under the held table: 8 of 1,130 (0.7%) on
the right arm, and on 2026-11-03's shape 516 of 768 (67.2%) as measured and 556 of 919 (60.5%)
with absent calls dropped before pairing, as the decoder drops them (`speed_witness.py`'s
decoder-order arm, re-derived by `verify_extra.py`); per trip, 6 of 90 right trips have one,
and of 2026-11-03's shape 86 of 90 trips do under either pairing, the slowest of them at 256.1
km/h, while the other 4 (trains 3953, 3957, 3961 and 3963), which the first pairing cannot
measure, each call at 3 or 4 stop ids the held table lacks (`verify_extra.py`,
`r5_d1_trips.py`). All 14 right pairs above 160 km/h lie on express trips, of which 12
are local pairs on late trains whose predicted delay falls between two calls faster than a train
can recover it and 2 are express pairs at calls the trip's own schedule does not list
(`dump_trips.py`, `verify_express.py`). *Recommendation: yes to a check and a code, both at 5 or
more trips in one decode calling at a stop id the held table lacks, or 25% or more of a
decode's measured pairs above 250 km/h, the code held 600 s as `njt-schedule-behind` is; and the code be
`njt-schedule-behind` itself, its note widened to name which witness raised it, since the cause
is the same held schedule. A stop run ends only at a decode in which no trip calls at a stop id
the held table lacks, as no call did in any right arm (3.8), and under 25% of its measured pairs
exceed 250 km/h. Withhold a refuted or unjoined trip's last-stop name on either mark of that trip,
a call at a stop id the held table lacks or a pair above 250 km/h (6 of 90 right trips have such a
pair; of 2026-11-03's shape, 86 of 90 trips do, the smallest trip maximum 256.1 km/h, and the other
4 each call at 3 or 4 stop ids the held table lacks).*

**Q9. What should the MISS thresholds be: 3 or more misses that are not ADDED in one decode to
start a MISS run that triggers a check, the run ending only at a decode that can judge (`checked`
at least 5, `backend/feeds/njt.py:599`, `:609-613`) and counts no miss that is not ADDED, the steady
state's measured count; and 5 or more making 10% or more of the running trip updates, held 600 s, for
a code?** In every steady-state measurement, misses that were not ADDED were 0: all 108 non-empty trip ids of the committed capture named a trip in the full live publication of its run (the trim
keeps a capture trip only when that publication has it,
`backend/scripts/njt_fixture_trim.py:290`), and production in step read no unjoined train in
reads of 29, 73, 2, 6 and 8 trains (ledger:589, record:589, and two reads for this design on 2026-11-28; 2.6a). ADDED trains are
told apart by their `schedule_relationship` (`backend/feeds/njt.py:941`), the empty id of their `njt:` key (`:853`) checked beside it (3.8). The generator allows "a handful"
of misses at a publication boundary crossed between its two downloads
(`backend/scripts/gen_njt_rt_fixture.py:174-176`). On the three shapes, at train level:
2026-11-03's 56 of 56, 2026-11-22's 8 of 50 sampled trips (16.0%) and 13.5% to 16.7% per poll
over 30 polls, and 2026-11-27's 3 of 34 trains (8.8%), whose ADDED share is not recorded (PR
#137's body; `miss_share.py` over `backend/tests/fixtures/njt_drift_2026-11-22.json`; record:589, :649). A trigger costs one NJ Transit download
and no mint; a code is read by the monitor as a FAIL (Q4's evidence). *Recommendation: yes to
both numbers and to that end of a run, so a count moving about the trigger starts one run and
not one per crossing; the code again `njt-schedule-behind`, so one cause reads as one code;
2026-11-27's 8.8% stays below the code because its mismatches already raised it.*

**Q10. Should the 30-day cold-start rule survive?** `MAX_AGE_DAYS = 30` sits in six modules and
is read only inside a load, at six `cache_is_fresh` call sites from
`backend/static_data.py:403` to `backend/bus_static.py:273`. In production it is never reached:
every deploy is a cold start, since the data directory does not persist
(`backend/static_shared.py:598-600`; `backend/bus_static.py:41-42`), and a cold start always
downloads. The one path that could reach it is a restart that keeps the data directory
(`railway.json`: `restartPolicyType` `ON_FAILURE`, 10 retries), and whether a restart keeps it
is not measured. Under the design a running process checks every archive on its timer, which
does what the age rule did, more often. *Recommendation: no; remove it with Step 4, and have a
start that serves an archive from a cache run that archive's first check at once rather than
one timer period later.*

**Q11. Should there be no volume, as the design is written?** A volume would let a cold start
serve the last good generation while it checks, survive an upstream outage at deploy (today a
failed cold download leaves the subway raising, NJ Transit, PATH and the ferry empty and a
railroad system `None`, each retrying: `backend/static_data.py:412-415`,
`backend/njt_static.py:1289-1291`, `backend/path_static.py:526-528`,
`backend/ferry_static.py:439-441`, `backend/railroad_static.py:535-537`), and make the 30-day
branch live again (Q10). What a cold start costs without one is 3.9's baseline (2.1): 28 to 93 s from `in_progress` to the first promotion and 34.7 to 100 s to NJ Transit's, plus one cold mint per deploy (`backend/njt_auth.py:172-173`). No deploy on record met an upstream outage.
*Recommendation: yes, no volume; revisit it if a deploy meets one.*

**Q12. In a refresh, should NJ Transit's calendar guard (a) refuse a candidate that schedules
no service on today's Eastern date while the live generation does, and (b) keep serving a live
generation whose service has ended when no candidate passes?** (a) The guard refuses only a
span that has ended or is empty (`backend/njt_static.py:669-679`); a publication shifted 132
days into the future, scheduling 0 service ids today, was accepted (`m8_calendar_and_age.py`,
the real gate at an injected noon New York), and so was a single ADDED day of 2027-01-27 judged
on 2026-11-28 (`v8_probe.py` part A). NJ Transit's public publications each start 1 or 2 days
before their `Last-Modified` date (five read by `parse_gtfs.py` and `v_gtfs.py`, and the
2026-11-20 one by the drift fixture's recorded endpoints), so a future-only one would be
unusual; adopting one would leave today's trains joining a schedule that does not run today, by
the decoder's join rather than by measurement. (b) At a cold start an expired cache is refused
and, with no download, NJ Transit is served empty (`backend/njt_static.py:1289-1291`); the F07
witness shows today's running process keeping an expired one as `ready` with `/healthz` passing
(its run for this design on 2026-11-28). Under the design a refused candidate keeps the live
generation (3.3) and Q4's code names it. *Recommendation: (a) yes, for a refresh only, the cold
start's rule unchanged; (b) yes, under Q4's code, with the service end on `/api/status`,
because an empty NJ Transit names no station at all.*

**Q13. Should a refresh refuse a download with bytes after the archive's end?** A complete
archive followed by up to 65,535 bytes was accepted by the real gate and would be promoted, and
one byte more was refused, on both the public archive and the zipped fixture; the 33-byte
invalid-token message was accepted (`v9_witness.py`'s sweep through the real `validate_archive`
and `validate_njt_publication`). Every strict prefix checked was refused (73,001 of 73,001 on
the 3,295,223-byte public archive, the same sweep). A `getGTFS` answer with anything appended is not the publication as NJ Transit built it. Its sha256 differs from the publication's while its `content` (3.1) does not, so 3.1's comparison is not misled by the bytes, but nothing else catches them either: a new publication with bytes appended would be promoted with them, as today. *Recommendation: yes, in a refresh, where a generation is held; a cold start keeps
promoting it and records the trailing bytes, since refusing it there serves no NJ Transit.*

**Q14. Should the generation drop the structures no reader reads: the whole NJ Transit parse,
`railroad_static` and `path_static`; and should `njt_stop_schedule` stay until a branch reads it?**
No production code reads any of the four (2.1, a `git grep` at `16d1c19`; 3.1). The savings
are 50,236,023 bytes for `njt_static`'s shapes table alone (tracemalloc deletion delta,
rail-only projection, `verify_m4a.py` part C), 56,535,728 bytes for `railroad_static` and
22,651,175 for `path_static` (recursive `sys.getsizeof` walk, `verify_m4c.py`), each held once
per generation and twice during a swap. A fourth structure is held and unread,
`njt_stop_schedule`, 4,911,728 bytes on the rail-only projection (tracemalloc deletion delta,
`verify_m4a.py` part C); 3.1 keeps it, because `backend/main.py:273` reserves it "for the panel
era". *Recommendation: yes for the three; `njt_stop_schedule` stays until the branch that reads
it, or drops with the three if that branch is not planned.*

**Q15. Should the possible fourth window, 2026-11-10 to 2026-11-12, go on the ledger's live
list as unmeasured, and not into the count of three?** Production ran `590054a` from the cold start that
promoted its archives on 2026-11-08 at 17:48:40 to 17:48:54 UTC until the 2026-11-12 06:36:34 UTC
promotion (ledger:589, :655), very probably on the publication that cold start loaded through run 447's read (1.1.4), while the API's archive changed between runs 445 and 446 and run 445's realtime contradicted the schedule it had just downloaded (1.1.4). If production's held archive and run 445's download were one publication, which their printed fields allow and do not show, production's own decodes met run 445's contradiction very probably for at least 23 h 51 min 14.85 s, from run 445's first line to run 447's step opening (arithmetic over 1.1.4's stamps), and for at least 34 h 46 min 45.75 s before that promotion if no restart came after run 447's read, which no source excludes (1.1.4), and the API's move came 23 h 57 min 42.69 s to 34 h 47 min 4.87 s before that promotion (1.1.4's table, over the runs' step and line stamps). What riders read is not measured: nobody read production's count then
(ledger:589), run 446's production lines carry none (`gh run view
42973821279 --log`), and the republication record counts three (record:592).
*Recommendation: yes, as a possible window with its bounds and the word "unmeasured", for the
ledger to rule on.*

**Q16. Should the builder run in a thread rather than a subprocess?** A thread is what A09's
rule and the subway already use (`backend/warmups.py:180`, `:186`): through the real subway
warmup, with its heavy work in threads, the loop's longest gap was 16.3 to 18.3 ms
(`m1_measure.py warmup`, three runs) and 17.44 ms (`runtime_measure.py`, its cold arm). A thread cannot be cancelled (`backend/main.py:188-190`), so only a subprocess gives a hard CPU
deadline; its cost, a second interpreter and the generation copied back, is not measured. The
longest gap a gate in a thread left was 45.3 ms (`gate_thread_gaps.py`), against a 45 s poll
deadline (`backend/pollers.py:108`) and the page's 15 s fetch deadline
(`frontend/helpers.js:1702`). With one worker
(3.2), every other archive's check, NJ Transit's evidence-triggered ones included, waits for the
build in progress. A CPU-bound build ends on its own ("a CPU-bound parse finishes on its own",
`backend/main.py:192-193`), so the wait is the build's own length: the A09 witness's run, whose
arms 2 and 3 promoted its 536,871,856-byte, 70,005-member and 2,147,483,720-declared-byte archives
through the real gates, took 18 s in all (2.8), and a build over those archives is unmeasured.
What a thread cannot bound is the build's memory, since the subway's routes-per-station loader
reads `stop_times.txt` whole ("inflates it whole",
`docs/reviews/audit-2026-10-12/a09_unbounded_upstream.py:115`); Q6's ceiling addresses that, and a
subprocess would keep that memory out of the serving process. *Recommendation: a thread.*

**Q17. Should Step 0, the monitor printing the API archive's identity on the mint it already
spends, come first?** The API archive's size has not been read since 4,369,879 bytes on
2026-11-07 (ledger:653); whether `getGTFS` sends a validator is
unknown, because the app drops its headers (`backend/njt_auth.py:716`); and whether two downloads of one publication are byte-identical, which decides whether 3.1's `sha256` would do where it proposes `content`, is not measured. Each scheduled run already downloads it on its one token
(`backend/scripts/contract_monitor.py:2074-2097`, `:2345`), and a change to `backend/scripts/`
deploys nothing (`railway.json`'s watch patterns exclude `/backend/scripts/**`).
*Recommendation: yes; its first two runs say whether NJ Transit's check could compare by `sha256` alone.*
**Measured (Amended 2026-12-09, `claude/release2-step1-close-out`): the point its recommendation names is answered no, `sha256` alone would not do.** Two downloads of one NJ Transit publication are not always the same bytes, so NJ Transit's check could not compare by `sha256` alone, and `content` is the comparison that holds; 6.0's Watch records the runs, and F1's third arm on PR #163 (3.1's arm (c)) was needed.

**Q18. Should a check that defers (no live token, a borrowed token refused on `getGTFS`, or memory
over Q6's ceiling) record `last_check: deferred`, counted apart from `consecutive_failures`?** 3.2 and 3.5 add a fifth outcome, `deferred`, for 3.4's two cases and, if Q6 sets a ceiling, for Q6's. A deferral can be long: while a hold runs, `get()` serves the held token whatever
its age (`backend/njt_auth.py:1087-1098`), and an allowance or quota hold lasts to the next
Eastern midnight plus 60 s (`:1107-1112`, `:1164-1165`); measured on a local fake by
`m9_token_during_refresh.py` (its case R5b), an over-age token served a refresh 23,972.5 s
before its allowance hold ended, a length set by the hour that run's clock read. Counted as failures, a deferral would raise Q4's code during a
budget hold that `njt-mint-allowance` or `njt-mint-quota` already names. A refused post is named by
no code unless the trains poll meets the same refusal and re-mints, which 3.4 assumes and nothing
has measured: `is_auth_error` matches only HTTP 500 with "Invalid token."
(`backend/njt_auth.py:529-584`). If only `getGTFS` refused a token the trains poll kept using, each
check would re-post it after the trains poll's next decode (3.2's table), once a poll cycle
(`POLL_INTERVAL_S`, 20 s between cycles, `backend/pollers.py:70`), until the token reached
`MAX_TOKEN_AGE_S` (12 h, `backend/njt_auth.py:302`). Counted apart from failures, those re-posts
could reach Q4's code only by its age arm, which 12 h does not reach at three of Q2's recommended
6-hour periods (18 h, arithmetic); if that arm leaves deferred time out, as Q4 poses it, they reach
it by neither arm, and a `getGTFS` that refused each new token as well would defer with no code at
all. A deferral, uncounted as this question asks, would still raise Q4's code through an age arm
that counted deferred time, in an allowance or quota hold that ends more than three timer periods
after the last good check, 18 h at Q2's recommended 6 h; every allowance or quota hold begun before
06:00 Eastern ends that late, since it runs to the next Eastern midnight plus 60 s
(`backend/njt_auth.py:1107-1112`, `:1164-1165`; arithmetic over those literals). Q4 therefore
asks whether that arm leaves deferred time out. *Recommendation: yes.*

**Q19. Should the validity trigger fire when today in New York comes within 30 days of a generation's `service_through`, and once more when today passes it, once per generation at each of the two crossings rather than at every check while a span is past?** No other question asks for the band, and 3.2 gives it no number. The monitor already bands NJ Transit's span at 30 days, "deliberately the same 30 days as FEED_END_WARN_DAYS" (`NJT_SERVICE_WARN_DAYS`, `backend/scripts/contract_monitor.py:485-487`). PATH's held archive runs 20250522 to 20260601 and its publisher has not republished since 2025-06-06 (3.1, 3.2), and on all 86 attempts of runs 400 to 481 the monitor printed the acknowledged `path-static` WARN on `feed_end_date 20260601` (2.2), so a trigger read as a state rather than a crossing would fire at every PATH check from the first. The F07 witness held a calendar-expired NJ Transit archive at HTTP 200 across 40 poll cycles with `/healthz` passing (`docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py`, run for this design at `16d1c19`, 2.8). *Recommendation: yes, 30 days, once at each crossing, the timer otherwise.*

**Q20. Should a component that holds no generation after the cold start, a railroad system or a bus borough, be checked on the warmups' rungs, 15, 30, 60 and then 300 s, jittered 0.9 to 1.1, until it holds one, and only then join its timer; and should a refused or failed check of a public archive that holds a generation wait for its next timer tick?** Q3 asks only for NJ Transit's rungs, and the failure rungs of 3.2, 4.2 and Step 4 carry no number. The warmups' rungs are `STATIC_RETRY_SCHEDULE_S`, 15, 30, 60 and `STATIC_RETRY_S`, which is 300 (`backend/main.py:125`, `:163-165`), jittered by 0.9 to 1.1 (`backend/warmups.py:111`). Today a railroad system that failed is tried once in 100 shortened intervals (the F06 witness, `docs/reviews/audit-2026-09-05/f06_partial_startup_no_recovery.py`, run for this design at `16d1c19`, 2.8), and the bus index builds once (`backend/main.py:357`); a whole archive that fails keeps its warmup's own loop (3.2, 4.2). Q4 reads "Three failures is three timer periods for a public archive at Q2's hour", which assumes a public archive's refused or failed check waits for its timer; 3.2's outcome table and its backoff leave that wait to this question. *Recommendation: yes to both.*

**Q21. Before assigning a new NJ Transit generation, should the worker decode the trains poll's latest trip-update body against the candidate and against the live generation, and keep the live generation, recording the reason "the trains are not on this publication yet", when the trains are in step under the live generation (a decode that can judge, its misses under Q9's trigger) and not under the candidate (behind, or its misses past that trigger), retrying on Q3's rungs?** On 2026-11-27 the bounds allow the API first by up to 11 h 28 min 26.37 s, and on 2026-11-10 by under 19.12 s (2.3's table); a check in that window passes every gate of 3.3 and is promoted, and nothing then returns to the generation the trains agree with (3.2). On 2026-11-03's shape the new table under the old realtime reads 682 of 917 pairs above 160 km/h and names another station as the last stop on 63 of 90 trips (2.6b, arm B). A live decode that cannot judge (`checked` under 5, `backend/feeds/njt.py:599`, `:609-613`), as at night, would not hold the candidate back. The decode is the pure decoder's, run in the worker's thread on a body the trains poll already fetched, so it costs no request; its time is not measured. Counted as `refused`, three such checks would reach Q4's code during a lead the trains close by themselves. *Recommendation: yes, with the held check counted apart from `consecutive_failures`, as Q18 counts a deferral, so a lead raises no code.*

**Q22. At a swap of the subway's generation, should a failed feed group's retained trains, decoded under the old generation, be dropped, rather than served in an envelope that names both generations?** An envelope carries one stamp per archive (`static_generations`, archive to stamp, 4.4), and 3.1's live-state rule never merges retained trains into another generation's envelope. Today a failed group's trains are carried forward for up to `FEED_RETENTION_MAX_S`, 600 s (`backend/cache.py:104`; 2.4.7), as "honest context a rider can use" (`backend/cache.py:96-97`). Dropped, that group's trains leave the map from the swap until it decodes; kept, the envelope must name two generations for one archive, and the old one stays alive while they are served (3.1, 3.10). NJ Transit is one system, and each railroad system is its own archive (`railroad_LIRR`, `railroad_MNR`, 3.1) retained per system (`backend/pollers.py:757-771`; 2.4.7), so a failed poll keeps that archive's rows under the one generation they were decoded under and the question does not arise for them (`backend/pollers.py:379-380`). How often a swap meets a failed group is not measured; the subway changed once in runs 400 to 481 (3.2's table). *Recommendation: yes, dropped: what they lose is at most 600 s of trains already shown as stale, and the envelope keeps one stamp per archive.*

**Q23. When one bus borough's publication changes, should the build download all six and write a whole new directory, rather than keep a record of which borough wrote each route and rebuild only that borough's routes; and should a bus refresh in which any borough fails be `failed`, keeping the live directory whole?** The build keeps no borough archive (`backend/bus_static.py:211`), takes a route from the first borough that has it (`:128`), and records in its manifest only `routes`, `failed` and `built_at` (`:246-249`), so a route a changed borough drops can leave only by a rebuild from all six or by a new record (3.1). A rebuild downloads 54,633,368 bytes at today's sizes (2.1). The six archives' Last-Modified values fall within four seconds of each other (2026-10-16 15:14:41 to 15:14:45 UTC, `probe_headers.py`, 2.2), so the one change read moved all six. A borough that failed at the cold start wrote nothing, so its recovery adds its routes to the live directory's under either answer (3.1). Today a failed borough is logged and skipped and the other five are kept (`backend/bus_static.py:239-242`). *Recommendation: yes to both: rebuild all six, since they publish together, and keep the live directory over a partial one.*

**Q24. Should `AlertFeed` carry, per system, the stamp of the generation the server holds, and the page join a system's alerts to its stations only while its own stamp for that system matches?** Alerts carry no generation today: `AlertFeed` has no such field (`backend/models.py:956-968`), each alert's stops are the publisher's own `informed_entity` ids, kept as they arrive (`backend/feeds/alerts.py:349-354`), and 4.4's list of envelopes that gain `static_generations` names it only if this question says so. The page joins alerts by `system|stationId` (`frontend/helpers.js:5229-5235`) for the subway, LIRR, Metro-North, the ferry and NJ Transit (2.5.3), so NJ Transit's alerts land on whichever station the tab holds under the id they name. That id follows the publisher's current numbering, which a held table can lag: of the 172 ids production served from the 2026-11-01 archive, 101 named another station in the 2026-11-06 publication and 22 were gone (ledger:610). A stamp would tell the page that its table and the server's disagree, not that the alert's ids match either, since no generation decodes them: while the server itself holds a schedule behind the publisher, the stamps agree and the join is as exposed as today. *Recommendation: yes; while the stamps differ the page leaves that system's alerts off its stations, since an alert on another station misleads where one left off only omits, and the window lasts only until the reload lands (3.7).*

**Q25. Should the refresh worker start no build until each cold-start warmup has returned or ended its first attempt, and the bus build has returned?** The lifespan starts the five warmups and the bus build as concurrent tasks (`backend/main.py:343-357`); each warmup loops until it succeeds, on rungs of 15, 30, 60 and then 300 s (`backend/warmups.py:164`, `:215`, `:288`, `:341`, `:414`; `backend/main.py:125`, `:163-165`), and the bus index builds once (`backend/main.py:357`, `backend/bus_static.py:262-309`). Under 4.2 each warmup hands its archive to the worker where it returns, and NJ Transit's first decodes can trigger a check at once (3.2), so after a Redeploy that loads a still-behind archive the worker can build a second NJ Transit generation while the other archives still load. What that costs is not measured: 2.1 measured memory with the sets loaded one archive after another, and NJ Transit's public stand-in alone peaked at 99.5 MB under tracemalloc during gate and load (2.1, 3.10). On the eight cold starts of 2.1 the last archive was promoted 13 to 41 s after the first (3.9), and the bus build's end is dated by no record read (2.1). A failing warmup never returns, so a wait on every return alone would hold NJ Transit's checks back for as long as another archive's upstream is down. *Recommendation: yes, so 3.10's bound holds from the first refresh, with a first attempt that fails counted as ended, so an archive that is down holds no check back; a later retry of that archive can still build beside a refresh, which this leaves open.*

### 5.3 Out of scope

**It does not decide what the list before section 1 puts out of scope**: the age limit on a stalled feed's rows, which the record sends to "a later amendment of the freshness contract" (record:620); more than one worker (ledger:332; `README.md:724`), since a generation in one process's memory is this design's state and a second worker would hold its own; and A09's byte, member and expanded-size ceilings beyond what a refresh needs, whose arms 2 and 3 stay on the live list (ledger:595).

**It does not change the mint budget.** `DAILY_MINT_LIMIT` 10 and `DAILY_MINT_ALLOWANCE` 4
(`backend/njt_auth.py:183`, `:219`) are borrowed as they stand; the design's claim is only that
a refresh adds nothing to them (3.4).

**It does not re-measure the third incident.** Its numbers are the republication record's at
`a0ed9f4`. **Amended 2026-11-29:** and, in the clauses so marked, the merged record's at `5d55776` (`merged:line`), the watch's runs 482 and 483 among them (the paragraph "Written against `16d1c19`").

**It does not probe NJ Transit's token-gated server.** Its token lifetime, whether it can end a
transfer when a token expires, how it frames a body, whether an abandoned getToken is
charged, and what getGTFS answers at a usage limit (Amended 2026-11-28, Q2) are unknown, since none of them was probed, and stay so; the witness of 3.4 models both
server behaviours on a local fake.

---

## 6. The order of the build

Six steps, **NJ Transit first**, one branch each. Each states its acceptance in the auditors'
terms, because those are the sentences the work will be judged against, and paraphrasing them
loses the clause that is usually the hard one (PR #108's section 6). Steps 1 to 4 deploy. Steps
0 and 5 touch only `backend/scripts/`, `backend/tests/` and `.github/`, which `railway.json`'s
watch patterns exclude or never name, so their merges leave the skip shape on the production
deployment record: `in_progress` then `inactive`, with no `success` (the three records of
2026-11-03 to 2026-11-07 and 7674420159 for `4489202`, each read with `gh api
.../deployments/<id>/statuses`).

**The watch, for every step**, as the contract monitor's watches have been kept: two scheduled
monitor runs after the merge, first attempts only, named by run number with databaseId and
`created_at`; no `workflow_dispatch` and no re-run to fill a gap, and no mint but each run's
own. Cron slots are not run times: 58 scheduled runs came from run 422 to run 481 over 26.5844
days, 2.182 a day (`durations.py` and `rederive.py` over `gh run list`), so two runs take 22.0
h at that rate (arithmetic over the rate). A deploying step's watch also reads its deployment
record to `success` and, by read-only GETs of production, `static_archives` and `/healthz` on
its day one, with `njt_mint_allowance` beside them. **Amended 2026-11-28 (second ruling, Q21):** before each deploying step's merge from Step 2 on, `static_archives.njt` and `/healthz` are read (Amended 2026-11-28, fourth ruling, Q21) as 4.10's runbook says (Amended 2026-11-28, third ruling, Q21): the merge goes ahead when `last_check` is `unchanged` or `promoted`, `held_back_since` is null, `last_checked_at` is no older than one of NJ Transit's timer periods, 6 h at Q2's period, and `/healthz` names neither `njt-mint-quota` nor `njt-mint-allowance` (Amended 2026-11-28, fourth ruling, Q21), and otherwise waits for a check that reads so, and under a mint hold for its end (Amended 2026-11-28, fourth ruling, Q21), unless the deploy cannot wait, its pull request recording the four values read (Amended 2026-11-28, fourth ruling, Q21) and the choice, since production runs Q21's interlock from Step 1's deploy and a cold start has none, and a cold start must mint (Amended 2026-11-28, fourth ruling, Q21).

### 6.0 Step 0: the monitor's identity line (no deploy)

**What it builds.** 4.6's first item: `njt-static` prints the API archive's sha256, `content` digest, bytes, member sizes, trips, `stop_times` and `calendar_dates` rows and any `ETag` or `Last-Modified`
the response carried, on the run's one token; the four public static lines print the sha256, `content`, `ETag` and `Last-Modified` of what they downloaded. **Amended 2026-11-28 (Q5):** the channel is not
built here. Q5's (a), a push from the monitor on FAIL through ntfy, Ben's choice, lands on its own
small branch before Step 1 (3.6) and is not one of these six steps; its topic is a repository
secret, never written in the repository, a log, a pull request or a commit message, and its
message, its test and what a failed push does belong to that branch's own prompt. **Amended
2026-12-06 (Q5):** that branch is `claude/monitor-ntfy-push`, built before Step 1 as decided
(3.6). It alerts at the monitor's cadence, the median 11 h 5 min 56 s of 1.2, so (b), Ben's outside poller of `/healthz` on
named codes, is what shortens the alarm, and (a) is what makes its last step certain.

**Amended 2026-12-06 (Step 0 built):** built on `claude/release2-step0-identity-line`, which deploys nothing (it changes `backend/scripts/`, `backend/tests/`, `docs/` and `README.md`). Every static line whose download returned bytes ends, on every verdict and after its reasons, with `archive sha256=... content=... bytes=... etag=... last_modified=... trailing=...` in the run log and the job summary, carried beside the reasons and not in them, so the push carries each FAIL's reasons alone (Claude's pass at `2339e1e`, the adversarial round's F3: with the identities in, five static FAILs pushed both production lines out of the push's 3,000 bytes), the railroad line once per system (`LIRR archive ...`, `MNR archive ...`), each from its own bytes and its own response's headers, the headers and member names keeping only the characters each uses. `njt-static` follows its identity with `members`, each member's uncompressed size from the central directory (at most 20 named), and `rows`, the data rows of `trips.txt`, `stop_times.txt` and `calendar_dates.txt` read as `njt_static` reads them, all from the archive its one token fetched. `trailing` is Claude's addition to this step's list, for Q13: the bytes after the archive's end, found by asking `zipfile` on the interpreter running the monitor: no count, printed `unreadable`, when it cannot open the bytes; else the archive ends after the last end-record signature, its 22-byte record and the comment `zipfile` read with it, and a count below 0 is 0, which a signature inside the very record `zipfile` took from the last 22 bytes would otherwise give. This sentence first named the final 65,557 bytes as where the record is sought, which is 3.12.13's window and not 3.12.3's (Claude's pass at `2339e1e`; item 12 of "Open at the build"), so the step keeps no window of its own. Measured 0 and 33 on the zipped fixture (2.7's T4), `unreadable` at 70,000 appended bytes, and at 65,535, 65,536 and 65,537 whatever the running `zipfile` says. Beside the five mutations below, the witness catches seven more from Claude's brief (the triples unsorted, the compressed size for the uncompressed, the identity dropped from a FAIL or put before its reason, a header unsanitised, Metro-North given LIRR's identity, `trailing` off by one) and the adversarial round's: 50 mutants in all, each caught. After Claude's pass at `2339e1e` the set was written again on the new code and grew to 60 with the pass's own (the recipe's JSON, the push's reasons alone, `trailing` asking `zipfile`) and its review round's: each is caught on 3.12.13 but one, a search window of the step's own before the signature, which there is the same as `zipfile`'s window and is caught on 3.12.3. The first field read, one run from the branch with an empty environment (2026-12-06, 07:51:04 to 07:51:11 UTC, no credentials and so no mint), found an `ETag` and a `Last-Modified` on all four public archives and no trailing bytes; NJ Transit's are the watch's to read.

**Deploys:** no.

**Acceptance.** No auditor's sentence is this step's: like PR #108's bus probe, it is a
measurement nobody has taken rather than a decision nobody has made. Its own: every scheduled
run prints the API archive's identity, and the NJ Transit mint count per run stays one.

**Witness.** `backend/tests/test_contract_monitor.py`, new cases driving `check_njt_static`
through a fake fetcher that serves a committed archive with and without `ETag` and
`Last-Modified` and counts POSTs to the token URL; they assert the printed sha256 and sizes
against the archive's own, and exactly one token POST per run across `njt-static` and
`njt-realtime`. The same file gains one case each through `check_subway_static`,
`check_railroad_static`, `check_path_static` and `check_ferry_static`
(`backend/scripts/contract_monitor.py:1809`, `:1865`, `:1931`, `:1987`) over their committed
fixtures zipped, with and without `ETag` and `Last-Modified`, asserting the printed sha256 and
`content` against the bytes the fake fetcher served; each case truncates, once it is written, the
temp copy its line reads (`:1656-1659` for PATH and the ferry, `:1678-1682` for the subway, and for
LIRR and Metro-North, which parse from memory at `:1892`, the gate's copy at `:1701-1703`), so a
hash taken from that copy differs from the served bytes'. The field witness is the run log itself.

**Mutations, each one line the witness must catch:**

1. The sha256 taken over the first 64 KiB of the body rather than the whole: the printed hash
   differs from the archive's.
2. A second `_NjtToken` built for the identity read: two token POSTs in one run.
3. The identity printed only on a non-PASS line: the PASS line carries none.
4. The `ETag` read from the request's headers rather than the response's: the case with an
   `ETag` prints none.
5. The public lines hashing the bytes after `zipfile` re-reads them from a temp file the test
   truncates: the printed hash is the truncated file's.

**Watch.** Two scheduled runs, first attempts, each printing the identity line and one mint.
Their two sha256 values for an unchanged publication settle the point Q17's recommendation names: equal, and NJ Transit's check could compare by sha256 alone; different with equal `content`, and it must compare `content`, as 3.1 proposes.

**Amended 2026-12-09 (`claude/release2-step1-close-out`): the watch, and Q17's measurement answered: `sha256` alone would not do.** Step 0 merged at 2026-12-06 16:38:12 UTC (11:38:12 Eastern) as `23aaff0` ([PR #159](https://github.com/rosenfieldben/nyc-transit-live/pull/159)) and deployed nothing (Railway's record 8329097132 `in_progress` at 16:38:17 UTC and `inactive` at 16:38:24, 11:38:17 and 11:38:24 Eastern, never `success`). Its watch, scheduled first attempts with no dispatch and no re-run: runs 496 ([47699033744](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47699033744), created 2026-12-06 20:39:56 UTC, 15:39:56 Eastern, on `23aaff0`), 498 ([47780650381](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47780650381), created 2026-12-07 08:28:20 UTC, 03:28:20 Eastern) and 499 ([47969087155](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47969087155), created 2026-12-08 02:13:47 UTC, 2026-12-07 21:13:47 Eastern), both on `80e68a7`, each printed the identity line for all six archives, each with `trailing=0`, NJ Transit's with `etag=none last_modified=none`; the logs print no mint count, so the one mint a run 6.0 asks for is not read here. One NJ Transit publication, `content=15e1dcd4897a41aef10ffe347bda24985db610799a21db4e403d861ed173d328`, 3,205,868 bytes each time, came down three ways in four runs: `sha256=a237f415ef3f4c0a35d0739af6d7defacf4dfc9fc8b801bfaea06aa4f1dbb5f6` on runs 496 and 499, `sha256=4872df82054ffb0f099648756e244c68809e0b55fa75048d66df4a55b8b719c9` on run 498, and `sha256=cff9dcc1192bd60abffb7f9b3633386d67983f8873d81cc930a107b377c423f5` on run 500 ([48133254577](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/48133254577), created 2026-12-08 18:41:39 UTC, 13:41:39 Eastern), each with the same member sizes and data rows. The next, `content=f51241505f84c38058c6292df0e1a8909f335f3efbdd2466a5546ff29580a30e`, 3,236,707 bytes, came down as `sha256=d5960afc31c58cdf31dc9b8f8089dcfa4b4c1c2ca2aa08d04e88eae3c1530e61` on run 501 ([48293274513](https://github.com/rosenfieldben/nyc-transit-live/actions/runs/48293274513), created 2026-12-09 11:37:32 UTC, 06:37:32 Eastern) and as `e8289ba4e6c5c3844b83aeb9ad7c175c75b99494726c4ed2a3386f46aeccc287` at production's cold start at 14:33:09 UTC (09:33:09 Eastern; Claude's read of `/api/status`), 2 h 55 min 37 s after run 501 was created (arithmetic). So, by this section's rule, "different with equal `content`": two downloads of one publication are not always the same bytes, NJ Transit's check must compare `content`, and F1's third arm on PR #163 was needed. This records that the bytes vary and how often they were seen to, and claims no cause. The subway's, PATH's and the ferry's bytes held across runs 496, 498 and 499, and on to 501; the LIRR's and Metro-North's moved with their publishers (the ledger, `docs/reviews/audit-2026-10-12.md`, under its live list).

### 6.1 Step 1: NJ Transit's generation, swap and refresh on a timer, no mint

**What it builds.** For NJ Transit only: the generation and its pure builder in a thread (4.1);
`app.state.static["njt"]` and the readers that take it once (`_refresh_njt`, `/api/njt-stops`,
`/api/njt-routes`, `/api/njt-arrivals`, `/healthz`'s NJ Transit block); live state stamped with
its generation (4.3); the refresh worker on Q2's timer, every 6 hours, comparing by `content`, under a cold start's gates and, in a refresh, Q12 (a)'s refusal of a candidate that schedules no service on today's Eastern date while the live generation does and Q13's refusal of bytes after the archive's end (3.3), one refresh at a time; the validity trigger of 3.2 (Q19); the borrow-only token path (4.1), borrowing through a hold as well and whatever the token's age (5.1 item 25), posting a token getGTFS has refused once and waiting for a token of a different mint (Q18), and recording a getGTFS usage-limit refusal as `failed` with that reason, waiting for its timer and climbing no rungs (Q2) (Amended 2026-11-28, Q2, Q12, Q13, Q18 and 5.1 item 25); and
`static_archives.njt`'s fields of 3.5 (4.5), so the watch can see a check happen, `held_back_since` and `held_back_content` among them: a check that holds back a candidate sets both, keeping `held_back_since` while later checks hold back the same `content` and taking the new check's time for a different one, an `unchanged` or `promoted` check clears both to null, and so does a `refused` check whose candidate's `content` is known and differs from `held_back_content`, since a changed publication is a new candidate (Amended 2026-11-28, fourth ruling, Q21), and `failed`, `deferred`, a `refused` check that reached no `content` and a `refused` check of the same `content` (Amended 2026-11-28, fourth ruling, Q21) leave both as they were (Amended 2026-11-28, second ruling, Q21). The `content` digest moves from
`backend/scripts/contract_monitor.py`, where Step 0 writes it, into `backend/static_shared.py`,
which the monitor already imports (`backend/scripts/contract_monitor.py:81`), so one function
computes both sides of Step 5's comparison; Step 0 cannot put it there, since `railway.json`
watches `/backend/**` outside `backend/tests/` and `backend/scripts/` (`railway.json:6-8`). The whole
parse is dropped (Q14), and `njt_stop_schedule` is kept until the branch that reads it. By Q25 the
worker starts no build until each cold-start
warmup has returned or ended its first attempt and the bus build has returned (3.10, 4.2). Q21's
interlock is built here, not in Step 2: before assigning a candidate the worker decodes
`_refresh_njt`'s latest trip-update body against the candidate and against the live generation (a body the trains poll decoded within `OBS_MAX_S`, 600 s, `backend/cache.py:91`, of the check, kept with its decode time, 4.3; with none, or an older one, neither decode can judge; Amended 2026-11-28, fourth ruling, Q21),
keeps the live one, the check `held_back`, a good check that resets `consecutive_failures` to 0 and
restarts the clock Q4's age arm reads once Step 2 builds it (Amended 2026-11-28, second ruling, Q21), when the live decode can
judge and is in step and the candidate's decode is behind or joins fewer of the body's trips by
3.2's margin, provisional (Amended 2026-11-28, second ruling, Q21), holds while neither decode can judge, for at most one timer period, then promotes,
and retries a held-back check on Q3's rungs (3.2, 4.3). And each check that builds records
`last_build_memory`, the process's resident memory before and after the build and its high-water
mark, read on Linux (3.5, 3.10) (Amended 2026-11-28, Q6, Q14, Q21 and Q25). **Amended 2026-11-28 (third ruling, Q21):** at every check in which the interlock judges, a check that ends `held_back` and an NJ Transit refresh's `promoted`, the neither-can-judge hold and the promotion after its one timer period among them, `static_archives.njt.interlock_counts` records what it judged by: `trip_updates`, the number of trip updates in the body it decoded, and under `live` and under `candidate` that decode's `joined`, `checked` and `number_mismatches`, three of the five keys of `IdentityReport.counts()` (`backend/feeds/njt.py:579-587`), under the names `njt_feeds` publishes (`backend/models.py:898-900`); where the interlock had no usable body, none or one the trains poll decoded more than `OBS_MAX_S` before the check, it is set with `trip_updates`, `live` and `candidate` null, the field itself null only when the last check judged nothing (Amended 2026-11-28, fourth ruling, Q21); it is null after an `unchanged`, `refused`, `failed` or `deferred` check and after a cold start's promotion, since a cold start has no interlock (3.9), and always null on the other archives and the bus index (3.5, 4.5).

**What it leaves to Step 3.** Until Step 3 the page does not follow a swap: an open tab keeps
the tables it loaded (2.5.4), and a reload within the hour can take `/api/njt-stops` from the
HTTP cache (`backend/cache.py:373`). After a swap of a publication that renumbers its stops, as
2026-11-03's did, such a tab opens boards by old ids; in that renumbering 101 of the 172 ids
production served named another station (ledger:610). That is the state a hand Redeploy leaves
today (3.9), and the state every tab and production's own board were in before production loaded
that renumbering: at 2026-11-07 00:18:55 UTC (2026-11-06 19:18:55 Eastern) its board at 112, titled Newark Penn Station,
listed Morris & Essex trains (ledger:653). The order is the ledger's (ledger:682-694) and 5.1's item 38.

**Deploys:** yes.

**Acceptance, in the auditors' terms.** F07's: *"simulate a validity boundary and a changed
publication in a running service; the new snapshot is adopted without restarting, while a bad
replacement leaves the prior usable snapshot intact"* (audit-2026-09-05.md:218).
A06's: *"Coordinate NJT refresh with the authentication budget. Test a process crossing a
service-day boundary and a changing upstream publication without a restart"*
(ledger:267). Concretely, in one running app over a local fake
token server and a fake `getGTFS`: publication B replaces A at a timer tick and
`static_archives.njt.generation` reads B's identity, with no restart; a bad replacement C, refused by the
gate, leaves B serving with `last_check: refused` and the gate's reason; the clock crosses B's
last service day and a check runs at once with `last_check_trigger: validity`, before the timer's
next tick, and adopts D; a swap held at the poll's await serves 0 boards
under the other generation's names, where today it served 100 of 144 (`verify_m4a.py` part E);
and the refresh sends 0 getToken POSTs in every case, where today's chain sent up to 2 in one
attempt (`v9_witness.py`, its case V6). **Amended 2026-11-28 (Q2, Q18 and Q21):** the scenario
carries a fake TripUpdates feed whose trains are on B when B is offered and on D when D is, since
otherwise the interlock holds them; a candidate E whose trip ids the fake feed's trains do not
carry, while they join B in step, is held back with "the trains are not on this publication yet" and B
keeps serving until the feed moves to E's ids; a candidate offered while neither decode can judge
is held back, then promoted after one timer period; one refused token is posted to getGTFS once across
two decodes; and a usage-limit refusal reads `failed`. **Amended 2026-11-28 (second ruling, Q21):**
at each check at which E is held back `consecutive_failures` reads 0, `held_back_content` reads
E's `content` and `held_back_since` the time of the first such check, and both read null once E
is promoted.

**Witness.** Two scripts and one test file:

- `docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py`, its NJ Transit arm rewritten:
  the real lifespan and pollers with A, B, C and D served from 127.0.0.1, beside them a TripUpdates body whose trains are on B and on D when each is offered, and a candidate E whose trip ids those trains do not carry, held back until the body moves to E's ids, as the acceptance has it (Amended 2026-11-28, Q21). It prints, per tick,
  the check's outcome, `held_back_since` and `held_back_content` (Amended 2026-11-28, second ruling, Q21), `interlock_counts` (Amended 2026-11-28, third ruling, Q21), the held sha256 before and after, how many times the NJ Transit loader
  ran (once in 40 polls when the witness ran for this design on 2026-11-28), and the BEFORE
  line its old record printed.
- `docs/reviews/audit-2026-10-12/a06_njt_refresh_budget.py`, new, in the pattern of
  `m9_token_during_refresh.py` and `v9_witness.py`: the real `njt_post`, `TokenCache` and
  `_httpx_post` over a real socket to a local fake, refusing any other host. Its cases are
  theirs: a token 6 h old, one at `MAX_TOKEN_AGE_S` outside a hold, an over-age token served
  through an allowance hold and borrowed with 0 getToken POSTs from the refresh
  (`m9_token_during_refresh.py`'s R5b shape; 5.1 item 25), one refused at
  request start, the same refused token met by two decodes with one getGTFS POST and the next post
  only on a token of a different mint (Q18), getGTFS answering a usage-limit refusal, modelled on
  getToken's "Daily usage limit" body (`backend/njt_auth.py:140-143`) since getGTFS's is not
  probed, which reads `failed` with that reason, waits for its timer and climbs no rungs, evidence
  or not (Q2) (Amended 2026-11-28), one killed mid-download in both server models, bodies cut under
  `Content-Length`, chunked and close-delimited, and a complete archive with trailing bytes, which in a refresh reads `refused` with the bytes after the archive's end as its reason, the live generation byte-identical and 0 getToken POSTs from the refresh, where a cold start still promotes it and records `trailing_bytes` (Amended 2026-11-28, Q13); and two more of 3.4's: a transfer cut by its deadline (T7's shape, 2.7), which must show 0 getToken POSTs from the refresh, a `failed` record with its reason and the live generation byte-identical, and the close-delimited cut again on a borrowed token no poll has yet seen accepted. It
  prints, per case, getToken POSTs from the refresh and in the world, getGTFS POSTs from the
  refresh (Amended 2026-11-28, Q18), the outcome, the cache's
  bytes unchanged or not, and the token state after.
- `backend/tests/test_static_generation.py`, new: the builder writes no `app.state` and opens no
  socket; a builder made to raise on a second build assigns nothing, so `app.state.static["njt"]` is
  the same object after it, the status is unchanged and the check reads `refused` (3.1, 3.3; the
  instrument of `verify_m4a.py` part F, 2.4.9); the shortest of three builds' longest heartbeat
  gaps is under a quarter of the same build timed alone, the rule A09's arm 1d asserts
  (`docs/reviews/audit-2026-10-12/a09_unbounded_upstream.py:92-96`, `max_gap_ms < s_ms / 4` at
  `:1089`), whose quarter leaves room for a garbage collection on the worker thread (89 ms
  against 1,170 ms when the arm was written, ledger:425), where today's inline stretch was 2,813.1 ms
  (`verify_m4a.py` part D); and a poll held at its await across a swap serves 0 boards under the other generation's names (the instrument of `verify_m4a.py` part E), which catches mutation 2; and, in the same test with the real poll loop running, a swap made while that poll is held starts no second NJ Transit poll: the count of `_refresh_njt` calls (`backend/pollers.py:1032`) in flight at once is asserted never to exceed one, and once the rows carry the new generation no later write carries the old one, which catches mutation 8. A check that falls due while another archive's warmup is in its first attempt, or before the bus build has returned, starts no build until that attempt has ended and the bus build has returned, the test asserting that each build began after every warmup's first return or failed attempt and after the bus build's return (Amended 2026-11-28, Q25). **Amended 2026-11-28 (Q21 and Q6):** with the real decoder over a committed body, `njt_tu.pb`, a candidate built from `njt_gtfs` with every trip id replaced by one the body's trains do not carry, while they join the live generation (`njt_gtfs`) in step, is held back: `app.state.static["njt"]` is the same object after the check and the check carries "the trains are not on this publication yet", the case mutation 11 needs; with the body cut to fewer than 5 checked trips, so that neither decode can judge, the candidate is held back until one timer period has passed and then promoted; and each check that builds publishes `last_build_memory`, numbers where `/proc/self/status` exists and null where it does not. **Amended 2026-11-28 (second ruling, Q21):** a failed check followed by a check that holds back a candidate reads `consecutive_failures` 0, the case mutation 13 needs; a second check that holds back the same `content` keeps `held_back_since`, the case mutation 14 needs, and one that holds back another `content` takes its own; a `failed` or `deferred` check between holds leaves both fields as they were, and so do a `refused` check of the held-back `content`, as Q12 (a)'s refusal of that candidate on a later injected Eastern date gives, and a `refused` check that reached no `content`, as an archive cut short gives, refused as "not a readable zip archive" (3.4's table), while a `refused` check of another `content` clears both to null, the case mutation 16 needs (Amended 2026-11-28, fourth ruling, Q21); and the promotion after the neither-can-judge period clears both to null, as an `unchanged` check does. **Amended 2026-11-28 (third ruling, Q21):** the check that holds back the candidate publishes `interlock_counts`, its `trip_updates` the body's trip updates and its `live` and `candidate` entries the `joined`, `checked` and `number_mismatches` of the two decodes the test makes of `njt_tu.pb`, equal to what `IdentityReport.counts()` returns for each; the promotion after the neither-can-judge period publishes both decodes' counts too, `checked` under 5 in each (`can_judge_schedule`'s floor, `backend/feeds/njt.py:609-613`), the case mutation 15 needs; a refresh that promotes, with no hold before it, a candidate whose `content` differs from the live generation's and whose trips the body's trains join in step publishes its own two decodes' counts too, where no hold's counts could stand in for them; and an `unchanged`, `refused`, `failed` or `deferred` check, the `refused`, `failed` and `deferred` checks between holds above among them, and a cold start's promotion as in the Q12 (a) case below, read `interlock_counts` null. **Amended 2026-11-28 (fourth ruling, Q21):** the cases above that decode `njt_tu.pb` keep it with a decode time within `OBS_MAX_S` of each check, so that the interlock judges on it; with no trip-update body kept for the interlock, as before the trains poll's first decode, and again with `njt_tu.pb` kept with a decode time more than `OBS_MAX_S`, 600 s (`backend/cache.py:91`), before the check, a candidate is held back, neither decode able to judge, and promoted one timer period after `held_back_since`; each of those checks publishes `interlock_counts` with `trip_updates`, `live` and `candidate` null, and the second case is the one mutation 17 needs. **Amended 2026-11-28 (Q12 (a)):** in a refresh, a candidate that schedules no service on the injected Eastern date while the live generation does, in Q12's two measured shapes (the fixture shifted 132 days, `m8_calendar_and_age.py`; a calendar whose only added day is 20270127, judged on 20261128, `v8_probe.py` part A), reads `refused` with `app.state.static["njt"]` the same object, and the same archive at a cold start is promoted, as today. **Amended 2026-12-07 (Claude's pass on PR #163, change 2; the second review's F6):** judged on 20261130, a Monday, not 20261128: the fixture's 131 trips run on no weekend day, and since a day counts only where a trip's service runs (3.3), the live fixture runs no train on the Saturday the design measured on, so Q12 (a) refuses nothing there and both shapes are promoted on 20261128. The measurements of 2.8 and 3.3 were of the public archive, whose trips run on Saturdays, and stand.

**Mutations:**

1. The generation's fields built and assigned one at a time, as `backend/warmups.py:442-473`
   does: with one builder made to raise on the second build, `app.state` holds new fields beside
   old ones (3 new and 4 old when `build_njt_route_shapes` raised, `verify_m4a.py` part F), where
   the test asserts that nothing changed. A 1 ms watcher on the loop cannot see this mutation:
   the block holds no await, and 0 of 395 ticks saw a mixed set (2.4.1).
2. The poll reading `app.state.static["njt"]` again after its await: the held swap serves a row
   under the other generation's names.
3. The refresh calling plain `njt_auth.njt_post(url, {})`, as `backend/njt_static.py:773` does:
   the `MAX_TOKEN_AGE_S` case counts 1 getToken POST from the refresh, as
   `m9_token_during_refresh.py` measured today's chain doing (its case R2).
4. `asyncio.to_thread` removed around the build: the shortest heartbeat gap passes a quarter of
   the build timed alone.
5. The decorative gate run in cold-start mode (`cache_serves` false): bad geometry C is promoted
   over B with a degraded member instead of refused.
6. A refused candidate clearing the live generation: `/api/njt-stops` serves `[]` after C.
7. The validity trigger removed: D is adopted only at the next timer tick, and `last_check_trigger`
   reads `timer`.
8. A second NJ Transit poll started at the swap beside the one in flight: the in-flight poll,
   holding the old generation, ends last and overwrites the new poll's rows.
9. The refresh calling `invalidate` on a refusal: in the refused case the cache holds no token after the refresh, before any poll has met the refusal itself (`backend/njt_auth.py:1040-1045`).
10. The refresh calling `confirm` on its 200: on the borrowed token no poll had seen accepted, the cut close-delimited 200 leaves it read as accepted and no longer fresh (`backend/njt_auth.py:1227-1231`).
11. The interlock removed, the candidate assigned without the two decodes: a candidate whose trip ids the trains do not carry is promoted while the trains join the live generation in step (Amended 2026-11-28, Q21).
12. A refused token re-posted after the trains poll's next decode: two getGTFS POSTs on one refused token (Amended 2026-11-28, Q18).
13. A held-back check counted apart from `consecutive_failures` as a deferral is, neither counting nor resetting it: after a failed check and a held-back one the count reads 1, where the answer is 0 (Amended 2026-11-28, second ruling, Q21).
14. `held_back_since` taken from every check that holds back: a second hold of the same `content` reads its own time, where the answer is the first hold's (Amended 2026-11-28, second ruling, Q21).
15. `interlock_counts` recorded only on a hold: a promoted refresh check reads `interlock_counts` null, where the answer is its two decodes' counts (Amended 2026-11-28, third ruling, Q21).
16. A hold kept through a `refused` check of another `content`: after a hold and a `refused` check of a different `content`, `held_back_since` still reads the hold's time, where the answer is null (Amended 2026-11-28, fourth ruling, Q21).
17. A trip-update body older than `OBS_MAX_S` judged as if it were fresh: with `njt_tu.pb` kept with a decode time more than 600 s before the check, the check publishes the two decodes' counts, where the answer is `interlock_counts` with `trip_updates`, `live` and `candidate` null (Amended 2026-11-28, fourth ruling, Q21).

**Watch.** Its deployment record to `success`, and `static_archives.njt.promoted_at` set by the
new process; then two scheduled runs, each `production:njt-schedule` PASS or a FAIL naming what
production held. Between them, read-only reads of `static_archives.njt` show `last_checked_at`
advancing by Q2's period, 6 hours, and `last_build_memory` for any check that built, so the first
production refreshes give the Linux figures 2.1 could not (Amended 2026-11-28, Q2 and Q6), and `njt_mint_allowance` spending no more than the cold mint and the
twelve-hour ceiling's (`backend/njt_auth.py:302`). **Amended 2026-12-06, Step 1's rulings, item 3:** each read of `last_checked_at` is set beside `last_check` and `last_check_trigger`, and 6 h is the step only from one timer check to the next. If NJ Transit republishes inside the watch,
its promotion is read; if not, the acceptance rests on the witnesses, and the watch says which. **Amended 2026-11-28 (third ruling, Q21):** at each lead the watch reads `static_archives.njt.interlock_counts`, the margin's first measurement (3.2), after each check that sets it and matched by its `last_checked_at`, since the field holds the last check's counts only: a check that ends `held_back`, and an NJ Transit refresh's `promoted`, among them the promotion that ends a lead and one the margin lets through at a lead's first check, which only its counts show to be a lead; if no check inside the watch sets the field, it says so; a field set with `trip_updates`, `live` and `candidate` null is a check with no usable body, which measures no margin, and the watch says so too (Amended 2026-11-28, fourth ruling, Q21).

**Amended 2026-12-09 (`claude/release2-step1-close-out`): the watch so far.** Step 1 merged at 14:32:07 UTC on 2026-12-09 (09:32:07 Eastern; the pull request reads 14:32:08) as `46c26cd` ([PR #163](https://github.com/rosenfieldben/nyc-transit-live/pull/163)). Its deployment record, 8412504780, went `in_progress` at 14:32:15 and `success` at 14:32:51 UTC (09:32:15 and 09:32:51 Eastern), and the new process promoted NJ Transit's archive at 14:33:09 UTC (09:33:09 Eastern; `static_archives.njt`, Claude's read), the last of the six loads from 14:32:44 UTC (09:32:44 Eastern). Every production value here is Claude's read, as the ledger records it. **Day one** (14:38:26 and 14:38:58 UTC, 09:38:26 and 09:38:58 Eastern): `last_check` `promoted`, `last_check_trigger` `cold-start`, `last_checked_at` 14:33:09.272 UTC (09:33:09.272 Eastern) and `next_check_at` 20:33:09.272 UTC (15:33:09.272 Eastern), 21,600.0 s after it (arithmetic); `interlock_counts` null; `njt_feeds` 70, 70 and 0, its `generation` run 501's `content`; `njt_mint_allowance` 1 of 4; `/healthz` pass, nothing degraded; `last_build_memory` `vm_rss_kb` 66048 before and 260160 after, `vm_hwm_kb` 66048 and 260160, with the other schedules loading beside it; `python_version` `3.12.7 (main, Oct  1 2024, 02:05:46) [GCC 13.3.0]` ("Open at the build", item 12). **The first timer check met a real republication** (Claude's read at 20:40:49 UTC, 15:40:49 Eastern): `last_check` `promoted`, `last_check_trigger` `timer`, `last_checked_at` 20:33:18.468 UTC (15:33:18.468 Eastern), 9.2 s after the check came due (arithmetic), `next_check_at` 02:33:18.468 UTC on 2026-12-10 (21:33:18.468 Eastern on 2026-12-09), 21,600.0 s after it (arithmetic); the new generation's `content` `0f22be6c...`, `service_from` 20261208, `service_through` 20270605. So `last_checked_at` advanced by the period plus the check's own 9.2 s (arithmetic: 20:33:18.468 less 14:33:09.272 is 6 h 0 min 9.196 s), from the cold start's check to the first timer check; the 6 h step of the rulings' item 3, from one timer check to the next, is the next timer check's to show (due 02:33:18.468 UTC on 2026-12-10, 21:33:18.468 Eastern on 2026-12-09). Its `interlock_counts`, the margin's first measurement: 70 trip updates, live 67 joined, 67 checked, 0 mismatches, candidate 67, 67 and 0, a promotion at the timer with both decodes in step, so no lead and no hold. Its `last_build_memory`, the first Linux figures of a refresh alone that 2.1 could not give: `vm_rss_kb` 256164 before and 281132 after, `vm_hwm_kb` 278152 and 288740. `njt_mint_allowance` still 1 of 4 for 2026-12-09, the cold mint alone: the check minted nothing. So NJ Transit republished inside the watch and its promotion is read: A06's "a changing upstream publication without a restart", seen in production for the first time; one publication, in step on both sides, so the interlock's hold has not been seen there. The two scheduled runs are the first two created after 14:32:51 UTC (09:32:51 Eastern); the ledger records each as it lands, and Claude reads the later timer checks.

**Amended 2026-12-11 (`claude/release2-step1-close-out`): the watch closed.** By Claude's ruling, on runs 502 and 503, each `production:njt-schedule` PASS, 0 of 49 and 0 of 102; run 503 was red, every one of its four `FAIL`s the ferry publisher's outage (its whole host answering HTTP 503, Claude's reads of 2026-12-11), which no deploy caused or cures, as PR #158's watch closed on runs 496 and 499 with run 496 red on the LIRR's feed alone. The 6 h step from one timer check to the next, read at its fourth step (Claude's read at 01:46:31 UTC on 2026-12-11, 20:46:31 Eastern on 2026-12-10): `last_checked_at` 20:33:19.286 UTC on 2026-12-10 (15:33:19.286 Eastern) beside `last_check` `unchanged` and `last_check_trigger` `timer`, 86,400.818 s after the first timer check's (arithmetic), four periods and 0.818 s; the first `unchanged` read in production, the generation still the first timer check's, `njt_mint_allowance` 1 of 4 for 2026-12-10 and `interlock_counts` null. The second, third and fourth timer checks were not read, so what they set, and the second's minute beside the process's 12 h mint, are not recorded. NJ Transit republished inside the watch and its promotion is read (the first timer check, above), so the acceptance rests on that promotion: one publication, in step on both sides, and the interlock's hold not seen in production. The ledger's record of the watch has every read.

**Amended 2026-12-06 (Step 1 built):** built on `claude/release2-step1-njt-refresh`, which deploys on its merge (a cold start and one mint). Where each piece is:
- **The generation** is `njt_static.NjtGeneration` (stops, station_routes, routes, trips, lines, stop_schedule, and the `ServiceCalendar` Q12 (a) asks of the live one), its identity `static_shared.ArchiveIdentity`, its pure builder `njt_static.build_njt_generation`, run by `asyncio.to_thread` in the cold start's `load_njt_static` and in a refresh. **The one assignment** is `static_refresh.assign_njt`, which also ends the poll loop's sleep (`pollers._sleep_between_cycles`), and the group state is derived from what is held (`static_refresh.njt_static_status`).
- **The readers take it once:** `pollers._refresh_njt` before its await, stamping its rows with `app.state.njt_rows_generation` and keeping its body as `app.state.njt_trip_update_body` (`feeds.njt.TripUpdateBody`, carried on `IdentityReport.body`); `routes/njt.py`, whose boards name rows from the generation they were decoded under; `/healthz`'s NJ Transit block, which names a behind run only under the generation held.
- **The worker** is `static_refresh.RefreshWorker`, one task started by the lifespan; one check is `static_refresh.check_njt`, written into its record by `static_refresh.finish`. **The borrow-only path** is `njt_auth.TokenCache.borrow` and `njt_auth.njt_post_borrowed` through `njt_static.fetch_borrowed`. **The validity trigger** is `static_refresh.validity_crossings`, at the monitor's own band edges (`NJT_SERVICE_WARN_DAYS`). **The interlock** is `feeds.njt.holds_candidate_back`, `neither_can_judge` and `interlock_body_is_usable`. **The refresh's refusals** are `njt_static.refresh_gates` and `static_shared.refuse_in_a_refresh`. **The fields** are `models.StaticArchiveStatus` through `static_refresh.njt_archive_entry`; `/api/status` carries `python_version`, and `njt_feeds` its `generation`.
- **The timer** is the strict env seam `NJT_REFRESH_PERIOD_S` (`env_seams.positive_seconds`), six hours unset, which the contract tier compresses to see a refresh beside both pollers.

Choices made where the design is silent, each named here so a later step can reject it by name: `next_check_at` is null while a check is `deferred`, which waits for an event, not a time; a held-back check's rung, and a deferred check's re-run, carry the trigger of the check they retry; `held_back_since` is the end of the first holding check; while neither decode can judge, the next check is no later than one period after `held_back_since`, so the bound promotes at the period and not up to a rung after it; the rung index restarts at a new candidate and after any check that is not a hold; a check deferred on a refused token records nothing until a token of another mint is borrowed; crossings already behind a generation when it is assigned are spent, so one promoted inside its band fires only at its past crossing; when a crossing and the timer are both due the check is `validity`; the always-gate runs before the refusals only a refresh makes, so a candidate a cold start would refuse is refused for the cold start's reason; `service_from` is the first day any service is scheduled (since Claude's pass, the first day a service some trip uses is scheduled: 3.3, Amended 2026-12-07); a cold start's `last_build_memory` brackets its whole first attempt, the download included; `etag` and `last_modified` are null for NJ Transit, whose getGTFS sends neither (Step 0's run 496) and whose transfer keeps no headers. From the review round: a fault after the download that no gate names (the stage's write on a full or read-only volume, a bug in the interlock's decode) ends the check `failed`, "the check could not finish: " and the exception's type, counted, its next check at the timer, its stage unlinked, since 3.2's `failed` row (transport, deadline or upstream status) is the outcome that keeps the generation and records the error; a fault the check does not record is slept out for 60 s that no decode cuts short; a deferred check re-run after a crossing came during its wait is that crossing's check, `validity`, so one download answers both; and while a refused token is waited out the worker reads the cache again each minute as well as at each decode, since the pollers can be served a token of another mint while the trains poll decodes nothing.

The harness tallies at the build: `15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED` (F07 PARTLY, its NJ Transit arm fixed, its other five archives and the bus index open until Step 4; F09 still PARTLY, its NJ Transit warmup arm fixed here as section 6's last paragraph has it) and `12 passed: 6 VERIFIED, 0 PARTLY, 0 REFUTED, 6 FIXED` (`a06_njt_refresh_budget.py`, labelled A06b, FIXED). **Beyond 4.8's and 4.9's lists:** about twenty-five existing unit tests changed their setup from the separate `app.state.njt_*` fields, or the loader's parse, to a held generation (`backend/tests/njt_generations.py`), and two contract scenarios read the generation where they read `last_promoted_at`, since 3.5 redefines it; five witnesses outside 4.9's table were adapted to the generation with their words kept (f05, a01 and a02b FIXED, f09 PARTLY, a13 VERIFIED, its census naming the new strict seam); no golden moved.

**Amended 2026-12-07 (Claude's pass on PR #163 at `5b78123`).** Claude's pass held the merge for seven changes, made as new commits on this branch; an outside review Ben commissioned found the first four, and Claude reproduced 1, 2 and 4 against the code and confirmed 3 by reading it. (1) `unchanged` needs the live copy whole: over a live generation that names a degraded member, equal `content` reads `unchanged` only with equal `sha256` (3.1, 3.2's table). (2) Q12 (a) counts a day only where a service some trip references runs; `service_from` moves with it and `service_through` does not (3.3). (3) Q12 (a) is judged again at the assignment when the Eastern date moved since the gates (3.3). (4) A validity crossing that cannot be computed is no crossing (3.2). (5) The repeated-name test builds two whole entries, which every interpreter reads, and the shared-header shape follows `zipfile`'s own verdict (3.3's item 4, "Open at the build" item 14). (6) The stall test's build is at least 1.2 s alone, sized on the machine running it, and its two failures at `5b78123` are on the flake list (`docs/reviews/map-redesign-rounds.md`). (7) `main` merged in at `80e68a7` (PR #162). Of this note's choices, Claude accepted a fault after the download as `failed`, now named in 3.2's `failed` row, and `next_check_at` as the timer or the rung, 4.5's row now in 3.5's words; F09's ledger row waits for the close-out branch. The pass's own adversarial round over changes 1 to 4 (four finders and two batched verifiers over `370d67f..23ae3fb`) confirmed ten findings and refuted none. Fixed: the second look judges the service-date guard as well as Q12 (a) (F2, 3.3); its refusal publishes the counts the interlock judged by (F5, the third ruling); this section's Q12 (a) witness date (F6); and tests for the refusal's record and content (F10), for `first_day`'s ends (F8, F9) and for the calendar.txt half of change 2 (F7). Beside change 4, `ServiceCalendar.first_day` walked a calendar.txt pattern one day at a time and raised `OverflowError` past 99991231 for a pattern on no weekday, failing every build: it now skips such a pattern and walks by ordinal. Left for Claude: F1, the cost of change 1 as ruled, where over a live generation degraded by its own publication (not by damage) the same members in other bytes are built and promoted again, held back with no usable trains body, or refused for trailing bytes, where before they read `unchanged`; and F3 and F4, where a trips.txt row with no calls still counts as a trip referencing its service, and a trips.txt whose `service_id` cannot be read leaves the live calendar empty, so Q12 (a) refuses nothing for that generation. **Amended 2026-12-07 (Claude's confirmation at `f8d70e4`).** Claude confirmed the seven changes on its gate (CPython 3.12.3, Linux, two cores: pytest 2968 passed in four full runs, three under load; the stall and repeated-name tests 12 of 12 under that load), and ruled one short round: F1 narrowed by a third arm (3.1), F3 and F4 accepted as built and recorded ("Open at the build", items 15 and 16), and a test for the one of Claude's 19 mutations of changes 1 to 4 that survived, `no_service_today` with its live side cut away, which the gates hid by checking the live side before they call it: across the same midnight, a candidate with no service on 20261201 and a span past it, over a live generation with none that day, is promoted. F2, F5, the `first_day` overflow and the `strftime` padding were accepted without change.

### 6.2 Step 2: the evidence triggers, the witnesses, and the operator surfaces

**What it builds.** The MISS count and the stop witness in the decoder (4.3); a check at once
on `njt-schedule-behind`'s run, at the start of a MISS run (Q9) and at the start of a stop run (Q8), and Q3's
rungs while the evidence
holds; the last-stop name withheld by Q8's marks; Q4's code, its two arms reading one good check, `unchanged`, `promoted` or `held_back` (Amended 2026-11-28, second ruling, Q21), its age arm leaving out only time under a
hold that `njt-mint-allowance` or `njt-mint-quota` already names (Q4, Q18), with
`production:healthz`'s WARN on it beside a refused upstream line (4.6); the widened
`njt-schedule-behind`, raised also by a MISS run or a stop run past its code threshold, its note
naming the witness (Q8, Q9); the monitor's "the refresh did not take" (4.6) and the model and
README notes (4.5, 4.10); and, in Step 1's interlock (6.1), Q9's count of misses that are not ADDED
in place of "joins fewer" (Q9, Q21) (Amended 2026-11-28, Q4, Q8, Q9, Q18 and Q21), as a margin over the live decode's own count (Amended 2026-12-11, Claude's pass on PR #165, item 1; 3.2). **Amended 2026-11-28 (third ruling, Q21):** each decode's entry in `static_archives.njt.interlock_counts` gains that count, as `missed`, the name `njt_feeds` serves it under (3.8), so the counts the interlock serves stay the ones it judges by (3.5, 6.1).

**Deploys:** yes.

**Acceptance, in the auditors' terms.** A06's again, *"a changing upstream publication without
a restart"*, now in each of the three incidents' shapes, and F07's remedy for the operator:
*"Report snapshot version, loaded time, valid-through date and next refresh"*
(audit-2026-09-05.md:216). Concretely: on 2026-11-03's shape (joined 0, checked
0) the MISS trigger starts a check and the new publication is adopted, the mismatch rule having
seen nothing; on 2026-11-22's (42 of 50 joined trips refuted, 8 missed) the behind run starts
one; on run 445's (the publication unchanged while the trains contradict it) the rungs retry
until the fake publishes and stop when the evidence ends; on 2026-11-22's, with the misses thinned
under Q9's trigger while the trains are still refuted, the rungs continue while the behind run is
open; and in steady state (the committed
pair's 4 ADDED misses of 90, 0 stale) nothing triggers. With three successive candidates refused
by the gate, Q4's code is raised on the refusal that reaches Q4's band, the third, as Q4 decided,
while `/healthz` answers 200; and a getGTFS that refuses every new token outside a hold raises
`static-refresh-failing` at three timer periods (18 h at Q2's 6 h, arithmetic), where during an
allowance or quota hold the deferred time is left out and raises nothing (Amended 2026-11-28, Q4
and Q18). **Amended 2026-11-28 (second ruling, Q21):** a candidate the interlock holds back at every
check for more than three timer periods (more than 18 h at Q2's 6 h, arithmetic), the fake feed's
trains staying in step on the live generation and that generation's `service_through` beyond the
hold's end, raises no code by either arm, `consecutive_failures` reading 0 and `held_back_since`
the first hold's time throughout.

**Amended 2026-12-10 (Step 2's conditions of acceptance, 6 and 7, beyond the above).** (6) A fault in the witnesses never costs a rider a poll: the MISS count and the stop witness run inside the trains poll, every 20 s, for every rider, so a test shows that when the witness code raises, the poll's products (the envelope, the boards, `njt_feeds`' existing fields) are what they are without it, that no trigger starts on a faulted count, and that the fault is somewhere the operator reads; a new count must not become a new way for the decode to fail. (7) A bound on downloads, since getGTFS's limits are unrecorded: the most downloads the rungs can make in one timer period and in 24 hours are stated, with a hold's rungs beside Q3's, the witness prints the count each shape makes, and a test shows that triggers falling together (the timer, a hold's rung, a behind run, a MISS run and a stop run in one poll) start one check, and that evidence arriving while a check is in flight, during Q25's settle, or during a mint hold starts no second one.

**Witness.**

- `backend/tests/test_njt_refresh_evidence.py`, new, over the committed fixtures:
  `njt_drift_2026-11-22.json` (8 of 50 missed, 42 refuted, as `test_njt_drift_incident.py:29`
  asserts), `njt_tu.pb` with `njt_gtfs` (4 ADDED of 90, 0 stale; 0 calls absent and 14 of 1,130 pairs
  above 160 km/h, 2.6b's arm A), 2026-11-03's stand-in (50 of 50), a stop stand-in committed
  with its generator: `njt_tu.pb` with every stop id carried into the new numbering by 2.6b's
  station join, as arm D1 carries it, and every trip id replaced by one `njt_gtfs` lacks, since
  2026-11-03 moved both (2.6a), decoded under `njt_gtfs` (arm D1: 215 of 1,231 calls absent, 20
  distinct ids, on 85 of 90 trips, 2.6b); and the same stand-in with its trip ids kept, as arm D1
  keeps them (2.6b reads the stop table, not the trip table; `speed_witness.py`'s `translate` moves
  stop ids only), so its trains join `njt_gtfs` as the committed pair's do (86 of 90 joined and the
  other 4 ADDED, 2.6a; 0 mismatches, 2.4.6) and only the stop witness can trigger, the case
  mutation 7 needs. It asserts each shape's MISS share, mismatch count and stop-witness counts,
  which trigger fires, that a trip update marked ADDED but given a trip id counts as added, and,
  on the stop stand-in whose trip ids are replaced, that every unjoined train a mark names reads
  its line and number
  (`backend/feeds/njt.py:729-732`), not the held table's name for its last stop (`:726-728`), the
  case mutation 4 needs.
- `docs/reviews/audit-2026-10-12/a06_njt_refresh_evidence.py`, new: the real app with a fake
  TripUpdates feed and a fake `getGTFS` driven through the three shapes, 2026-11-22's again with
  its misses thinned under Q9's trigger, a run of decodes whose misses that are not ADDED move
  between 2 and 3, about Q9's 3, a run of decodes whose trips calling at a stop id the
  held table lacks move between 4 and 5, about Q8's 5, run 445's lead, three
  successive candidates the gate refuses, and a fake getGTFS refusing every new token, outside a
  hold and inside an allowance hold, with the instant `static-refresh-failing` is raised,
  and a fake getGTFS answering a usage-limit refusal while a behind run is open, whose check reads
  `failed` and takes no rung before its timer (Amended 2026-11-28, Q2, Q8, Q9 and Q18). It
  prints, per shape, the instant each trigger fired, every check with its outcome, the instant of
  adoption, the codes `/healthz` raised and when, and `production:njt-schedule`'s line as the
  monitor would print it over that `/api/status`. It also drives the API first, as 6.1's witness
  does, now judged by Q9's count of misses that are not ADDED in place of "joins fewer"
  (Amended 2026-11-28, Q21):
  the fake `getGTFS` serves a candidate whose trip ids the fake feed's trains do not carry while
  those trains join the live generation in step, and it prints the candidate held back with "the
  trains are not on this publication yet", no promotion, and the promotion once the fake feed
  moves to the candidate's ids. **Amended 2026-11-28 (second ruling, Q21):** the feed stays on the
  live generation for more than three timer periods before it moves, and the witness prints no
  `static-refresh-failing` raised and one `held_back_since` from the first hold to the promotion.
- `backend/tests/test_contract_monitor.py`, new cases over a fake `/healthz` carrying
  `static-refresh-failing`: `production:healthz` FAILs beside an `njt-static` line that passed
  and WARNs beside one that refused the same publication (Amended 2026-11-28, Q4), the case mutation 10
  needs (`backend/scripts/contract_monitor.py:2856-2857`).

**Mutations:**

1. ADDED trains counted as misses (neither `schedule_relationship` nor the `njt:` key read): steady state triggers on every
   poll. With the `njt:` key read alone, the trip update marked ADDED but given a trip id counts as a miss.
2. The MISS trigger gated on `can_judge_schedule` (`backend/feeds/njt.py:609-613`): 2026-11-03's
   shape never triggers.
3. The evidence condition dropped from the rungs: checks continue after the evidence ends.
4. The withholding reverted: on the stop stand-in whose trip ids are replaced, an unjoined train is named by the held
   table's name for its last stop, where withheld it reads its line and number
   (`backend/feeds/njt.py:726-732`); under the old table the last call names another station on
   62 of arm D1's 90 trips (`diag_last_stop.py`, 2.6b).
5. `production:njt-schedule`'s FAIL text back to "redeploy": its test fails.
6. Q4's code added to `HEALTH_GATING_CODES`: `/healthz` answers 503 from the refusal that reaches Q4's band, the
   third of the witness's refused candidates, as Q4 decided (Amended 2026-11-28, Q4).
7. The stop trigger dropped: the stop stand-in with its trip ids kept, whose trains join the held
   trips but whose calls name 2026-11-03's new stop ids, never triggers a check.
8. The rungs ended on one signal alone: on 2026-11-22's shape, with the misses thinned under the
   trigger while the trains are still refuted, the rungs stop and the archive waits for its timer.
9. The MISS trigger fired on every decode past its threshold rather than at a MISS run's start: a
   count moving between 2 and 3 checks at each crossing.
10. That arm dropped (Amended 2026-11-28, Q4): `production:healthz` FAILs on
   `static-refresh-failing` in a run whose `njt-static` line refused the same publication.
11. The stop trigger fired on every decode past Q8's trigger threshold rather than at a stop run's start:
   a count moving between 4 and 5 checks at each crossing.
12. Held-back time counted in Q4's age arm, its clock restarted only by `unchanged` or `promoted`:
   the hold kept past three timer periods raises `static-refresh-failing`, where the answer is no
   code (Amended 2026-11-28, second ruling, Q21).

**Watch.** Its deployment record to `success`; two scheduled runs, first attempts, by run
number, each with `production:njt-schedule` and `production:healthz` as printed; and, between
them, `static_archives.njt.last_check` read to see whether the evidence triggered any check in
production.

**Amended 2026-12-13 (`claude/release2-step2-close-out`): merged, in production, and the watch closed.** Step 2 merged at 18:54:34 UTC on 2026-12-12 (13:54:34 Eastern; the pull request reads 18:54:35) as `5f408e8` ([PR #165](https://github.com/rosenfieldben/nyc-transit-live/pull/165)), its tree the tip's, after the read before a deploy (4.10, its five conditions) found every condition holding at 18:51:50 UTC (13:51:50 Eastern; Claude's read). Its deployment record, 8500383259, went `in_progress` at 18:54:42 and `success` at 18:55:17 UTC (13:54:42 and 13:55:17 Eastern), and the cold start promoted NJ Transit's archive at 18:55:36.512 UTC (13:55:36.512 Eastern; `static_archives.njt`, Claude's read), the generation production already held by its `content`. Every production value here is Claude's read, as the ledger records it. **Day one** (19:06:10 UTC, 14:06:10 Eastern) read as PR #165's day-one table expects in every field Claude gave, Step 2's witness counts served in production for the first time: `running` 50, `added` 0, `missed` 0, `absent_stop_trips` 0, `absent_stop_calls` 0, `fast_pairs` 1 of 498 measured, `witness_error` null, and `njt_evidence` raising nothing. **The watch is closed** on runs 507 and 508, the first two scheduled runs created after the merge, first attempts, 9 h 41 min 48 s and 26 h 57 min 33 s after it (arithmetic): each `production:njt-schedule` PASS, 0 of 35 and 0 of 61, and `production:healthz` passing; between them `last_check` read `unchanged` on the timer at every read and no evidence was raised. So no check that evidence started has been seen in production yet, and the acceptance rests on its witness, A06c. Run 506, a dispatch by hand between the merge and run 507, is not one of the two (section 6's watch for every step: no `workflow_dispatch` to fill a gap). Before the merge, the seventh republication, 2026-12-11, was the first a running process ended itself, by Step 1's timer check, with no deploy and no hand, minting nothing itself (its check borrows the pollers' token): under Step 1 its relief waited for the timer, and under Step 2 a behind run starts a check at once and then on its rungs ("What it builds", above); how long it would have lasted under Step 2 is not claimed, since nothing measured it. Known gaps at merge, below, stands as written; each of its rows is carried to the ledger's live list as a row of its own with its owed branch, and its row "Step 2's gap: alarms (the sixth outside review's three P2 B)" there gains the watch's spacing of scheduled runs. Every value and its source are in the ledger's record "The seventh republication, PR #165's merge and Release 2's Step 2 in production" (`docs/reviews/audit-2026-10-12.md`, under its live list).

**Amended 2026-12-10 (Step 2 built):** built on `claude/release2-step2-evidence-triggers`, which deploys on its merge (a cold start and one mint). Where each piece is:
- **The two witnesses** are `feeds.njt.read_witnesses` (`WitnessCounts`: `running`, `added`, `missed`, `absent_stop_trips`, `absent_stop_calls`, `measured_pairs`, `fast_pairs`, and the trips each mark names), read by the trains poll APART from the decode (`pollers._read_witnesses`), so the decode's products are byte for byte Step 1's and a fault in the witnesses costs no poll (condition 6). The withholding (Q8) is `feeds.njt.withhold_names`, applied to the decode's rows after it: a refuted or unjoined row whose trip a mark names reads `_fallback_destination`'s line and number. 4.3 placed it in `_own_last_stop` and `_destination`; it is built after them, with the same products, so that a fault in it leaves the rows as the decode made them.
- **The runs** are `feeds.njt.miss_run` (`MissRun`, with the code's own hold inside it) and `stop_run` (`StopRun`), beside Step 1's `behind_run`, all three moved only by a decode, held in `app.state` under the generation the rows carry, and ended by a swap. `/healthz` raises `njt-schedule-behind` when any of them is past its hold (`static_refresh.Evidence.raised_by`), and `/api/status` serves them as `njt_evidence`, with `raised_by` naming the witness.
- **The triggers and the rungs** are `static_refresh.respond_to_evidence`, read at the moment the worker looks (`read_evidence`), and `finish`, which reads the evidence at the check's end. `last_check_trigger` gains `behind`, `miss` and `stop`.
- **The interlock** judges by Q9's count: `feeds.njt.holds_candidate_back(live, candidate, live_missed, candidate_missed)`, the live decode in step when it can judge and is not behind, as Step 1 had it, the candidate not in step when it is behind or misses at least 3 more than the live decode (**Amended 2026-12-11, Claude's pass on PR #165, item 1**: the first build read the live side as also missing fewer than 3, and so promoted a candidate far worse than a live generation that missed 3; 3.2). `interlock_counts` gains `missed` in each decode's entry.
- **Q4's code** is `models.HEALTH_STATIC_REFRESH_FAILING`, raised from `static_refresh.refresh_failing_arms` (`failures`, `age`, `expired`), its age arm leaving out the spans `njt_auth.TokenCache.mint_hold_spans` records for each quota and allowance hold. Degraded, never gating.
- **The monitor**: `static-refresh-failing` in `PRODUCTION_HEALTH_CODES`, a `WARN` in a run whose `njt-static` line refused (`_WARN_WHEN_NJT_REFUSED`); the note on `njt-schedule-behind` (ruling 3) with the witness named from `njt_evidence.raised_by` (`_schedule_witness_clause`); `production:njt-schedule`'s FAIL as "the refresh did not take" (`_refresh_did_not_take`), its old words kept for a production that publishes no refresh fields; and the alarm's line (ruling 5, `alarm_line`). **Amended 2026-12-11 (Claude's pass on PR #165, items 2, 5 and 8):** the witness arm (`_judge_production_witnesses`, production's counts read by `_production_witness_counts`, this run's own by `read_witnesses` beside `_njt_realtime`'s decode, a fault there None); the two instants on every licensing FAIL (`_licence_times`, the download's completion read on a clock `_run_all` hands `_njt_static`, `main` passing `time.time`); and the two witness faults told apart by `witness_error`'s prefix.
- **The stop stand-ins** are `backend/tests/fixtures/njt_tu_stops_renumbered.pb` and `njt_tu_stops_renumbered_trips_kept.pb`, written by `backend/scripts/gen_njt_stop_standin.py` from `njt_tu.pb` and `njt_stop_renumbering_2026-11-27.json`, the station join of 2.6b over the public `rail_data.zip` the design held (sha256 `11ba8a68...`, Last-Modified 2026-11-27 20:33:53 GMT; no request made). Arm D1 reproduces through the app's own witness: 215 of 1,231 calls absent, 20 distinct ids, on 85 of 90 trips, and 556 of 919 measured pairs above 250 km/h.

Choices made where the design is silent, each named here so a later step can reject it by name:
- **NEW counts with ADDED**: a trip update marked NEW, the relationship later GTFS-realtime versions give an extra trip in ADDED's place, is `added` and no miss whatever trip id it carries. NJ Transit sends ADDED.
- **A coordinate the gate let through and arithmetic cannot use measures nothing it should not**: a pair touching an infinite or a NaN coordinate is unmeasured, so neither makes a pair fast, thins the share or ends a stop run (**Amended 2026-12-11, Claude's pass on PR #165, item 7**: a NaN was first measured at no distance, a slow pair of one that ended an open run). `_distance_m`'s check is the backend's third finite check, pinned by file in F09's census beside `env_seams.positive_seconds` and the monitor's `_finite`, with a note in that harness's README; F09 stays open, since rows with a NaN or infinite place are still loaded and served.
- **A stop run needs a measured pair to end, and the share arm a measured pair to start**: a decode that measured none has no share, so it cannot say, and returns the run as it found it, as a decode too thin to judge does for a behind run. **Amended 2026-12-11 (Claude's pass on PR #165, item 3):** the share arm starts a run only at 5 or more fast pairs (`STOP_FAST_MIN`), and a decode at or past 25% on fewer cannot say either.
- **The MISS code's 600 s are measured inside the MISS run**, between two decodes that both met the code's threshold, and its run ends with the MISS run; a decode with misses between the trigger and the code's threshold neither ends nor lengthens it.
- **The rung index of the evidence climbs through an episode** and returns to the first rung only after a timer, validity or cold-start check that ends with no evidence, a held-back one included. Every check the evidence asked for, or that ends while a run holds, spends a rung whatever its outcome, a hold and a check whose run ended while it was in flight included, except a usage-limit refusal, which climbs no rungs (Q2), and a promotion, after which a run under the new generation takes the next rung from the promotion's end (3.2). So a run that starts while the index has climbed takes that rung from the last check's end, not a check at once: 3.2's "a run that starts under a generation the worker has just promoted takes the next rung", carried to any run in an episode already under way. Without it, evidence that ends and starts again would start a check at each start (condition 7; the review of the worker's tests found that a held-back check spent no rung, so a run ending and starting again through a hold made 15 getGTFS POSTs in 1,050 s).
- **One check answers everything due with it**, and is labelled by the evidence when a run's start asked for it; a run that starts while a check is in flight is answered by that check, read at its end. While a check is deferred its re-run is the check, and after a usage-limit refusal no evidence starts one before the timer (Q2).
- **The MISS code's 600 s are held as the behind run's are**: a decode that can judge and does not meet the code's threshold ends the code's hold while the MISS run holds, and one that cannot judge leaves it (the review round's F2: the hold first ended only with the whole MISS run, so two decodes that met it three hours apart raised the code).
- **What the operator reads of static-refresh-failing and of the evidence** (the review round's F5, F6, F7): `static_archives.njt` gains `refresh_failing`, the arms that hold at the read, and `last_good_at`, where the age arm runs from; `next_check_at` includes a check the evidence asked for at a rung, where that comes first; and `production:njt-schedule` carries `njt_feeds.witness_error`, a PASS made a WARN, since a fault in the witnesses raises no code and turns off the MISS and stop triggers while it lasts.
- **`njt_evidence` on `/api/status`**, which no section names: the note on `njt-schedule-behind` names "the witness that raised the code" (ruling 3), and only a served field can say which.
- **The age arm's mint holds are recorded as wall-clock spans** when each starts (`mint_hold_spans`), each running to the next Eastern midnight plus 60 s, which is when the code that names it clears. **Amended 2026-12-11 (Claude's pass on PR #165, item 6), accepted as built:** the token cache keeps the newest 16 (`MINT_HOLD_SPANS_KEPT`), so past them the oldest hold's time counts toward the age arm again, and a 17th daily hold with no good check since before the first can raise it: a refresh that has completed no good check through 16 daily holds is worth the code.
- **`production:njt-schedule` quotes `last_refresh_error` only in words and safe punctuation**, under the monitor's rule that nothing from the wire reaches the job summary unless it renders as itself; otherwise it says an error is there.
- **The three sentences on the subway** that 4.5 and 4.6 list as made false (the static routes index fixed for the process, `subway-lines-degraded` cleared by the next start, the monitor's note that a running process never re-fetches the subway's archive) are Step 4's to make false, so they are rewritten to say so and stay true now.

**The bound on downloads (condition 7). Amended 2026-12-11 (Claude's second pass on PR #165, item 5, and ruling A; restated by Claude's third pass, item 4 and ruling D):** 10 checks in any 6 h and 30 in any 24 h where nothing fails, no hold stands, nothing is promoted and no validity crossing falls in the window (the fourth review round's F4: a crossing in it reads 11 and 31 with the run held throughout, its own check, and 12 and 32 where a run ends just before it and another starts just after, since the crossing's check, ending with no run open, returns the evidence's ladder to its first rung and the new run's start is a check at once again; each pinned, `test_nothing_failed_no_hold_nothing_promoted_beside_a_validity_crossing`); every other figure below, 41 and 161 among them, is the count of a tested sequence, a planning estimate and no maximum. **The worker enforces no spacing between checks**: a bounded hold's promotion can begin 288 s after the check before it (at the jitter 0.96), a check pulled to that bound 5 s after a failed one, and a validity crossing's check 58 s after a stop run's (`test_a_validity_crossings_check_begins_58_s_after_the_check_before_it`). **The one rule about requests the code enforces is the usage-limit wait**: after a usage-limit refusal nothing comes for a period (Q2), a validity crossing that comes during the wait included, its check answering every crossing that has come at the wait's end (the third pass's item 3). No hard cap is added (ruling A), and no floor (ruling D). The property over every sequence of eight outcomes up to 5 long (74,888 runs; up to 6 long measured once, 599,176, beside Claude's 599,184), no check within 540 s of the one before it but the one at once, so 41 and 161, stays as the figure of its lattice, the shortest jitter with each check ending at its own start, and no guarantee of the code. **Observed, not maxima:** the third outside review's stress case, an unchanged timer check at 23:59, a stop check 2 s later, the validity check at midnight, then two rejected archives held back in turn at the shortest wait with one-second downloads, reaches 42 checks in 6 h and 162 in 24 h, its 162nd at 23 h 54 min 39 s past the first, replayed through the worker's own scheduler and `finish` (`test_the_outside_reviews_stress_case_through_the_scheduler`). Measured on `finish` and `respond_to_evidence` at the shortest jitter (each rung 0.9 of itself): with the evidence held throughout, at most 10 checks in any 6 h window (a timer check, a check at once, then 9, 27, 63, 117, 171, 225, 279 and 333 min) and 30 in any 24 h; with the evidence ending after every check and starting again at once, 9 and 29, since the ladder does not begin again, and the same when each run ends while its check is in flight; through a hold of one candidate with the evidence ending and starting again, 10 and 30. **Amended 2026-12-11 (Claude's pass on PR #165, item 4):** `held_back` and `failed` checks of one candidate alternating under an open run reached 15 in 6 h and 49 in 24 h on this measure (the outside review measured 14 and 48 on its own shape), because a failure returned the hold's rung to the first; the hold's rung now goes only with the hold, and the same alternation reaches 11 and 31. The worst any sequence of `held_back`, `failed` and same-content `refused` checks of one candidate reaches, searched over every sequence of the first nine with the evidence held or ending and starting again, is three failures and then holds, 12 and 32: the evidence's ladder climbs through the failures, and the first hold starts the hold's own ladder at its first rung. Both are above Q3's 10 and 30. **Amended 2026-12-11 (item 5 (a)):** the 24 h figure of one candidate is 33, not 32, by the outside review's sequence (three failures, a hold, six failures, a hold while neither can judge, a failure, then holds, under a stop run), its 33rd check at 23 h 51 min 1 s, recorded as observed and not as a maximum; 12 in 6 h stands. **Amended 2026-12-12 (ruling O, Claude's sixth pass on PR #165):** 32, its 32nd check at 23 h 42 min 1 s: the bound now runs from the hold no decode could judge (at 6 h 36 min 1 s), not from the candidate's first hold (at 1 h 3 min 1 s), so the failure at 6 h 54 min 1 s is no longer pulled back to a bound at 7 h 3 min 1 s, the one check fewer (`test_the_outside_reviews_sequence_reaches_its_32nd_check_at_23_h_42_min_1_s`); 12 in 6 h stands. They are pinned in `test_static_refresh_evidence.py` and were left for a ruling, now ruled (ruling A), since holding them to Q3's would take a hold's rung from the evidence's index, which the ruling on sharing it declined. **Amended 2026-12-11 (the second adversarial round on PR #165, F6), pinned and left for a ruling:** a hold of one candidate cleared between its checks, by `unchanged` (getGTFS serving the live publication in turn) or by a refusal of another content, begins its rungs again at each hold, as "returns to the first only where the hold is cleared" has it, and under an open run reads 15 in 6 h and 49 in 24 h: the pace of a publisher serving two publications in turn, of a piece with the last row below. **Amended 2026-12-11 (item 5 (a)):** two publications served in turn reach 16 in 6 h (held back, held back, unchanged, cycled) and 57 in 24 h (held back, unchanged, held back, cycled), not 15 and 49, which are the plain alternation's; Claude's search covered every sequence of `held_back`, `failed`, same-content `refused`, `unchanged` and another content's `refused` up to 8 long (976,560 runs), and of `held_back` and `unchanged` up to 12. All measured, all within the ceiling. A validity crossing adds one, or two where a run ends just before it and another starts just after (amended by the fourth review round's F4, above), and a refused token one getGTFS POST per new mint, at most 4 a day. Q2's timer alone is 4 a day. **A hold's rungs are Q3's for one candidate, and begin again at a new one** (Step 1's rule, which stands: Claude's pass on PR #165, item 4), so a hold whose candidate is a different held-back publication at every check, its precondition, which would need NJ Transit to republish every 9 minutes, reaches 41 in 6 h and 161 in 24 h: the one case where the rungs are bounded by the publisher's pace and not by Q3. NJ Transit published three times in 26 hours from run 500's download (the ledger). Whether a hold's rungs should share the episode's index was left for a ruling, and is ruled no (2026-12-11, item 4).

The harness tallies at the build: 2026-09-05 `15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED`, unchanged; 2026-10-12 `13 passed: 6 VERIFIED, 0 PARTLY, 0 REFUTED, 7 FIXED`, `a06_njt_refresh_evidence.py` (A06c) joining it FIXED.

**Amended 2026-12-11 (Claude's pass on PR #165 at `df2ec8b`): HOLD, for ten items, made as new commits on the branch.** An outside review Ben commissioned found items 1, 4, 5, 6, 7 and 8 and confirmed the review round's F1 (item 2); Claude reproduced item 1 and confirmed the rest by reading. Claude's gate at `df2ec8b` (CPython 3.12.3, Linux, two cores): ruff, format and mypy clean; pytest 3142 passed in three full runs; node 446; the 2026-09-05 tally as the branch reported it; the 2026-10-12 tally `13 passed: 6 VERIFIED, 0 PARTLY, 0 REFUTED, 7 FIXED` in one of two runs (item 10 has the other); 28 of Claude's 31 mutations caught (item 9); on the committed capture `read_witnesses` takes 4.7 ms beside the decode's 4.7 ms and reads 90 running, 4 added, 0 missed, 1,130 measured pairs, 8 fast. The ten: (1) the interlock as a margin over the live decode's misses (3.2; the build note's interlock bullet); (2) `production:njt-schedule`'s witness arm (4.6); (3) Q8's floor of 5 fast pairs (3.8, the Decisions' Q8 row); (4) the hold's rung kept with the hold (3.2; the bound, above); (5) the two instants on every licensing FAIL (4.6, 4.10); (6) the 16 holds accepted as built, the limit written at `MINT_HOLD_SPANS_KEPT` and in the build note; (7) a NaN place unmeasured, its finite check pinned in F09's census (the build note); (8) the two witness faults told apart on the monitor (4.6); (9) tests for the three of Claude's mutants that survived: a run on the rungs or with an ask pending asks nothing more, a promotion at a climbed rung leaves the ladder there, a nested hold span is counted once; (10) A09's heartbeat checks on the flake list (`docs/reviews/map-redesign-rounds.md`) with Claude's numbers, their repair, sizing the loaders as Step 1's stall test sizes its build, for the test-only branch. Accepted without change: the withholding as a pass after the decode; the three subway sentences reworded until Step 4; `last_checked_at` moving on a deferred check, with `refresh_failing` and `last_good_at` beside it; the caveat on when the tallies were predicted, recorded as it happened. Ruled: a hold's rungs do not share the evidence's index (Step 1's rule stands).

Choices made where the pass is silent, each named so it can be rejected by name:
- **"Nothing to set beside it" for the witness arm** is no decode against a schedule, a decode that cannot judge (`checked` under 5) or does not check most of what it joined (`mostly_checked`), or this run's own witness read faulted; and a decode that disagrees with its own schedule (`schedule_disagrees`) is NJ Transit at odds with itself for every witness, so the line FAILs only where this run's own decode is clean, as the mismatch arm asks (**amended by the second review round's F2**: first built without `mostly_checked` and `schedule_disagrees`, the witness arm's FAIL overrode the mismatch arm's WARNs and licensed a Redeploy onto a download whose own decode disagreed with its schedule).
- **Production's witness counts with a part larger than its whole** (`added` and `missed` together over `running`, absent-stop trips over `running` or over absent-stop calls, fast pairs over measured pairs) are unreadable, and the arm says nothing, as the mismatch arm refuses more mismatches than trips checked.
- **One rule per witness**: a line can read one witness at odds and the other under, and then prints both clauses, the worse verdict winning.
- **This run's own read is against the served stops** (`_njt_served_stops`: `served_stops` over `derive_njt_stop_routes`, the table the app builds a generation's `stops` from), the table production reads (**amended by the second review round's F1**: first built against every stop the archive parses, it counted a call at a listed stop no trip calls at, an event station such as Meadowlands, present where production counted it absent, and on the same publication the line FAILed and licensed a Redeploy that changes nothing).
- **The two instants print only on a FAIL that licenses the Redeploy**; the WARNs license nothing. The download's is floored to the second and production's `promoted_at` rounded up, each toward voiding the licence (**the second review round's F9**: both floored, a promotion 0.8 s after the download printed as the same second). Handed no clock, the download's instant is the run's `now`, at or before the real one, so it can only lean toward voiding the licence; `main` hands `time.time`.
- **Item 7's README note** is on F09's row of that harness's README (`docs/reviews/audit-2026-09-05/README.md`): PR #162 added none to copy, its F09 commit `3317e76` touching only the F09 script.

**The second review round** (items 1 to 4, at `98a4316`; the repository's `adversarial-review` workflow, its finders and verifiers each in a worktree of its own at that commit): 13 findings confirmed (F8 and F9 PLAUSIBLE), none refuted. Fixed, each with a test and a mutant the test kills: F1 and F2 (above); F3's stop half, this run's own stop witness under only where it would end a stop run in the app (`_own_stop_read` asks `stop_run` itself), past where it is past, and otherwise cannot say, which is nothing to set beside it; F4, F5, F10 and F11, tests the line lacked (an own read past through the real hand-off, production's share arm deciding a verdict, the download instant read after the response and before the gate, two counts the part-larger-than-whole guard does not catch); F7, a check that keeps the interlock's bounded hold waiting no later than its bound (3.2); F8, a licensing FAIL from either arm read as a WARN when production's counts were decoded under another generation than the one it holds (`njt_feeds.generation` beside `static_archives.njt.generation.content`, a swap since its last poll); F9 (above); F12, a fault in this run's own witness read named by its type on `njt-realtime` and in the schedule line's reason; F13, the README's stop run sentences given Q8's floor. Pinned and left for a ruling: F6 (the bound, above) and F3's MISS half, where this run's one or two misses under the trigger read as under, as item 2's words have it, though they would not end a MISS run in the app. Both ruled at Claude's second pass (rulings A and B, below).

Left for a ruling at `c209892`, and ruled at Claude's second pass (below): the bound on downloads with a hold (ruling A); F3's MISS half (ruling B); the place of item 7's note (ruling C).

**Amended 2026-12-11 (Claude's second pass on PR #165 at `c209892`): HOLD, for seven items and three rulings, made as new commits on the branch.** Claude's gate at `c209892` (CPython 3.12.3, Linux, two cores): ruff, format and mypy clean; pytest 3245 passed in three full runs, two of them side by side; node 446; the 2026-09-05 tally `15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED`; the 2026-10-12 tally `13 passed: 6 VERIFIED, 0 PARTLY, 0 REFUTED, 7 FIXED`; CI green on the tip; 23 of Claude's 23 mutations caught; item 1's reproduction of the first pass reading `holds_candidate_back` True. Items 1 to 10 of the first pass confirmed as built. A second outside review Ben commissioned at `c209892` found five things, Claude reproduced all five through the real code and found a sixth (item 5's second row). The seven:
1. **The licence never contradicts the interlock** (on the same counts: amended below by the third review round's F2). The interlock's rule over counts is one pure function, `feeds.njt.interlock_holds_back` (the live side's checked, mismatches and missed; the candidate's the same three), and `holds_candidate_back` computes through it. The witness arm asks it before any FAIL, production's last decode as the live side and this run's own as the candidate, and where it holds the download back the line is WARN, licensing nothing, with both sides' missed. The mismatch arm asks nothing new: its FAIL needs production behind, and the rule holds nothing back from a live generation that is behind. Production with stop 109 out of its served table (86 joined, 86 checked, 0 mismatches, 0 missed, 42 trips at an absent stop id) beside a download that restores the stop and lacks 0, 1, 2, 3 or 81 of the feed's trip ids reads FAIL, FAIL, FAIL, WARN, WARN, as the worker's own `holds_candidate_back` reads promote, promote, promote, hold back, hold back over the same two decodes.
2. **One publication on both sides licenses nothing.** The run hands the verdict the content digest of its download (`archive_content_digest`, the function `archive_identity` computes `content` with, the digest production publishes as `generation.content`); where it and production's `static_archives.njt.generation.content` are both text and equal, a FAIL from either arm is WARN: the two reads differ by the feed's own movement between them. Every licensing FAIL names both contents, their first 16 hex digits, beside the two instants. The rows that turn a FAIL into a WARN, first that applies: the app's gate refuses the download; production's counts are of another generation (F8); one publication on both sides; the interlock would hold the download back (the witness arm only). The runbook's third void clause: `static_archives.njt.held_back_content` beginning with the 16 hex digits the FAIL names voids the licence; a hold of another publication does not stop the Redeploy.
3. **A usage-limit refusal keeps its full wait through a bounded hold** (3.2's F7 amendment).
4. **The printed instant is taken to the whole second before it is converted**, so `fromtimestamp`'s own rounding cannot carry a floored value up: 1796870310.9999998 prints 02:38:30, 1796870311.0 rounded up 02:38:31.
5. **The bound restated as what it is** (Q3's row and the bound, above; ruling A).
6. **F3's MISS half written down as ruled** (ruling B).
7. One adversarial round on the new commits, below.

**Rulings.** **A, the bound:** the figures are planning estimates by shape; the guarantees are the ceiling of item 5 (no check sooner than 540 s after the one before it, the one check at once apart: at most 41 in any 6 h and 161 in any 24 h) and the usage-limit rule. (**The ceiling withdrawn by ruling D at Claude's third pass:** it was the harness's lattice, checked there and called the code's; the usage-limit rule stands, completed by the third pass's item 3.) No hard cap is added: a cap is a new gate on whether the refresh runs at all, and a mistake in it stops the cure, which costs more than a rare day of 57 downloads of 3 MB from a publisher whose own refusal the worker already obeys. Ben may overrule this; if he does, the cap is a branch of its own after Step 2. **B, F3's MISS half: kept.** One or two misses on a clean decode is a measurement, where each of the stop witness's cannot-say cases is no measurement or a sign against the download itself; a process started on that download starts no MISS run and cannot meet the code; and production at 5 or more against this run's 2 or fewer is the interlock's own margin of 3 in the download's favour, which item 1 now asks outright. So this run at 3 or more is NJ Transit at odds with itself (WARN); at 2 or fewer, with production past the code, it can license; and item 1's rule withholds the licence wherever this run misses 3 more than production. **C, item 7's note:** F09's row of that harness's README, beside the census that pins the site by file, is the right place; accepted as built.

Choices made where the second pass is silent, each named so it can be rejected by name:
- **Item 1's lost trip ids are renamed, not deleted**, in the test's download (`renumbered-<id>` in trips.txt and stop_times.txt): deleting 81 trips takes 20 stations out of the download's served table, and the run's own stop witness then reads 15 trips at absent ids, so the line WARNs at odds before the interlock is asked. Renamed, the download differs from the committed schedule in trip ids alone, which is the review's case.
- **Production's checked and mismatches unreadable** beside a witness the run is under: WARN, licensing nothing, since the interlock cannot be asked; between the one-publication row and the interlock's.
- **Production's content is printed only as 16 lowercase hex digits at its start**, else "unreadable" (it is the wire's text, and the job summary renders markdown); this run's prints "not recorded" where it has none. The content is still computed for a download that would not parse, where `zipfile` opens its bytes.
- **The witness arm's WARN rows say "licensing nothing"** and print no instants or contents but the one shared content of the one-publication row.
- **Item 5's harness** runs a stop run open throughout, a hold of one content and another content's refusal of a second, and a run under the new generation from its first decode after a promotion; the property covers lengths up to 5 in the suite (74,888 runs, about 6 s), and up to 6 measured once on this branch (599,176 runs, each length-one sequence counted once where Claude's count of 599,184 counts it twice), the same 540 s, 41 and 161.

**The third review round** (the new commits, at `4b7f07b`; the `adversarial-review` workflow, each finder and verifier in a worktree of its own at that commit): 6 confirmed (F5 PLAUSIBLE), none refuted, 8 dropped in triage as duplicates. Each has a test and a mutant the test kills (R3-F1a to R3-F6).
- **F1 (high), fixed in the runbook.** A hold of another publication begun after the FAIL's download is, almost surely, a publication NJ Transit serves now, which a Redeploy (a cold start, no interlock) would load though the worker is holding it back. A fourth void clause: a hold begun after that run's download completed (`held_back_since` later than the download time the FAIL prints) voids the licence, whatever its content; and "a hold of another publication does not stop it" reads "begun before that run's download".
- **F2 (medium), the claims corrected, pinned and left for a ruling.** The line asks the interlock's rule of two trip-update bodies, production's last poll and this run's own, where the worker asks it of one, so a train missing from both schedules that runs in one and not the other moves the line's difference and not the worker's: production's body with six such trains (missed 6) beside a download lacking eight trip ids (missed 8) FAILs, where the worker on either body would hold. "Never contradicts" now reads "on the same counts" in the code, the README and item 1; the runbook's third void clause, the worker's own judgment of the same publication, is the backstop. The run cannot read production's body.
- **F3 (medium), pinned and left for a ruling** (Q3's row and the bound, above).
- **F4 (medium), fixed in the runbook.** The third void clause does not apply where production's last decode cannot judge or is behind (`njt_feeds.checked` under 5, or `number_mismatches` 5 or more and a quarter or more of `checked`): its interlock then holds nothing back, the hold is the record of an earlier check, and the worker's next check would promote the publication. Without it a mismatch-arm FAIL beside a leftover hold, its next check deferred for a token, voided the cure with no stated end.
- **F5 (low, PLAUSIBLE), a test:** more mismatches than trips checked is no live side the interlock can be asked of.
- **F6 (low), a test:** the usage-limit test's step that could not fail now asks that a run starting after the refusal asks nothing before its wait.

**Amended 2026-12-11 (Claude's third pass on PR #165 at `4b28c96`): HOLD, for five items and three rulings, made as new commits on the branch.** Claude's gate at `4b28c96` (CPython 3.12.3, Linux, two cores): history clean (`c209892` and `main` both ancestors, five commits, nine files, nothing under `frontend/` or `tests/`, no dashes, lock files unchanged); ruff, format and mypy clean; pytest 3286 passed in three full runs, two of them side by side; node 446; the 2026-09-05 tally `15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED`; CI green on the tip (runs 48896925007 and 48896935385); 20 of Claude's 20 mutations of the new code caught; the second outside review's five cases all reading as corrected. Items 1 to 7 of the second pass confirmed as built, and its four choices where silent accepted. The 2026-10-12 harness printed `1 failed: A09` in three of three runs there, check 1d.1, the flake already on the list (its row now carries those runs). A third outside review Ben commissioned at `4b28c96` found five things; Claude reproduced three through the real code. The five:
1. **A cold start has no interlock, so it is never used while the interlock is working** (ruling F). The runbook's read before the Redeploy is four clauses, each read from `static_archives.njt` and `/healthz` immediately before it, the licence void where any holds: (1) `/healthz` no longer names `njt-schedule-behind`; (2) `generation.promoted_at` is later than the download time the FAIL prints; (3) a hold is on record, `held_back_content` not null, whatever its content and whenever it began, except where production's last decode is behind (`number_mismatches` 5 or more and a quarter or more of `checked`), or cannot judge (`checked` under 5) and the hold began a period or more before the read, each a case where the worker's own next check promotes what it holds; (4) the refresh is reaching NJ Transit, `last_check` reading `unchanged`, `promoted`, `held_back` or `refused` and `next_check_at` not more than ten minutes past: the licence stands only where `last_check` reads `failed` or `deferred`, or `next_check_at` is more than ten minutes past with no check since (the worker has stopped), and a `failed` for NJ Transit's usage limit is condition 5's refusal, so the Redeploy waits. Conditions 4 and 5 of the read before a deploy still apply. The second pass's third and fourth clauses and "a hold of another publication" are gone; the FAIL's words, its two instants and two contents stay (the FAIL is necessary, the read decides). Reproduced, P1: the worker holds B at 11 and 1 minutes before the run's download and 19 minutes after it, `held_back_since` the first hold's, the FAIL naming A, no clause of the second pass voiding, and a cold start then loading B (`test_a_working_worker_keeps_out_what_a_cold_start_would_load`, through the real worker and the real cold start).
2. **The line asks the interlock at its strictest** (ruling E). `_interlock_would_hold` hands the rule `live_missed=0`: production's missed is of another body, and on this run's own body the most the worker could set against the download's misses is nothing. So, production in step, this run missing three or more that are not ADDED is WARN, licensing nothing, with this run's count alone. (6, 14), (0, 8) and (6, 8) WARN; 1 and 2 lost still FAIL (ruling B); and the cost, pinned as one: the same four trains missing from both schedules in both bodies, 4 beside 4, WARN where the worker would promote.
3. **A usage-limit wait defers every trigger** (Q2): while the last check was usage-limited and its wait has not ended, no validity crossing starts a check, due or to come; the check at the wait's end answers every crossing that has come, labelled `validity`, and marks it answered (`RefreshWorker.next_action`). Reproduced: a stop check refused for the usage limit 60 s before a crossing used to be followed by a validity check at the crossing, a second getGTFS POST, at both crossings of a schedule ending 2027-05-01.
4. **Every figure for requests is the result of a tested sequence** (ruling D): Q3's row and the bound restated (above); the third outside review's stress case, 42 in 6 h and 162 in 24 h, its 162nd at 23 h 54 min 39 s, replayed through the worker's own scheduler and `finish` in a few milliseconds and pinned, with its mechanism, a validity crossing's check 58 s after a stop run's; the lattice's property stays as the lattice's figure.
5. One adversarial round on the new commits, below.

**Rulings.** **D, F3, the spacing of checks:** no floor is added to the worker, and ruling A's "ceiling the code enforces" is withdrawn: Claude checked it on the harness's lattice and called it the code's. A floor would delay the bounded hold's promotion and the check at once to save one request per hold, and ruling A's reason against a cap holds for it too. Ruling A's other half stands: the figures are planning estimates and no cap is added. **E, F2, two bodies:** not accepted as pinned; item 2. **F, the Redeploy for NJ Transit's refresh:** item 1. Three reviews in a row found a hole in a clause written to close the last one, and each hole was a way for a cold start to load what a working worker was keeping out. The worker judges what NJ Transit serves with one body and the interlock; the monitor and a cold start cannot. So while the refresh reaches NJ Transit, its next check is the cure and the Redeploy waits; the Redeploy is for a refresh that is failing, deferred or stopped. This narrows ruling 1 of the Step 2 prompt (Step 2's rulings, ruling 1). **Ben's decision, 2026-12-11: ruling F stands as written.** That the line itself should say which case it sees is owed to a later branch.

Choices made where the third pass is silent, each named so it can be rejected by name:
- **The runbook's four clauses "stand in for" the first three conditions of the read before a deploy**, conditions 4 and 5 still applying, since clause 4 contradicts condition 1 as written; clause 4's usage-limit case is recognised by `last_refresh_error` reading "NJ Transit getGTFS usage limit reached"; "a period" is named as `NJT_REFRESH_PERIOD_S`, 6 h by default, and "ten minutes past" is read against the read's own instant.
- **Ruling E moves one more existing case to WARN**: production past the MISS witness (86 of 90) beside a run missing 3 used to FAIL by its stop witness; at the strictest, this run's 3 is the hold (`test_both_witnesses_judged_each_on_its_own_both_printed`).
- **The interlock row's WARN** gives this run's count and the threshold from `MISS_RUN_MIN` ("3 or more"), and production's missed is no longer printed in it.
- **The stress case is pinned through `RefreshWorker.next_action` and `finish`, not through `check`**: each check's outcome is handed to `finish` as the review's sequence has it, one second after it begins, the crossing marked answered as `check` marks it, with no download and no build, so the replay takes milliseconds. The P1 sequence is through the real `check`, builds included.

**The fourth review round** (the third pass's commits, at `5080c03`; the `adversarial-review` workflow, each finder and verifier in a worktree of its own at that commit): 9 confirmed (F9, F10 and F11 PLAUSIBLE), 2 refuted (a single transient `failed` letting the licence stand, which is ruling F's own wording; a usage-limit wait with no end, which the read before a deploy's "goes ahead as a choice" answers), 9 dropped in triage as duplicates. Fixed, each with a test and a mutant the test kills:
- **F4:** Q3's 10 and 30 need no validity crossing in the window as well; with one, 11 and 31 with the run held, 12 and 32 with a run ending just before it and another starting just after (Q3's row, the bound), all three pinned through the scheduler; and "a validity crossing adds at most one" reads one, or two.
- **F5:** ruling E reads production's `checked` and `number_mismatches` alone, and no test varied them: a production that cannot judge (4 checked) or is behind (30 of 86), beside this run missing 3, holds nothing back and the stop witness FAILs, now pinned; and a fixture that checked 86 beside 86 of 90 missed, a production no decode makes, is made one that checks none, which reads FAIL as it did before ruling E.
- **F6:** ruling E's cost is a licence withheld while those trains run, not a Redeploy waited for: the licence is for a refresh that is failing, deferred or stopped (ruling F), so no promotion of the worker's comes in its place (the README, the docstring, the cost's test).
- **F7:** the interlock row's WARN said a redeploy "would load a publication the app keeps out", false in ruling E's own cost case; it now says this run cannot vouch that the app would take the download.
- **F9:** clause 3's exception "`checked` under 5" read a null, a failed poll, as under 5 in jq; a null is no reading, and the exception does not apply.
- **F10:** the usage-limit wait's label for a crossing still to come is asserted.
- **F11:** the replay marked crossings with its own copy of `check`'s rule; the rule is now `answer_crossings`, which `check` and the replay both call.

Left for a ruling, since each is ruling F's wording as Ben's decision stands it: **F2**, a hold on record voids the licence (clause 3) even where the worker then fails, defers or stops, so production in step keeps no licence until a deploying merge or the worker recovers (the read before a deploy's "goes ahead as a choice" is the only way through, and it is no licence); and **F3**, clause 4 counts `refused` as reaching NJ Transit, but a refusal by a gate only the refresh asks (`refuse_in_a_refresh`: trailing bytes, leading bytes, repeated names) repeats at every check while a cold start and the monitor accept the same bytes, so `static-refresh-failing` can be raised and clause 4 still void. And F5's second half: a production too thin to judge on its own poll is read as such, where at the strictest the worker on this run's body might judge; ruling E names only the missed count. All three ruled at Claude's fourth pass (rulings G, H and I, below).

**Amended 2026-12-12 (Claude's fourth pass on PR #165 at `5ac0911`): HOLD, for five rulings, made as new commits on the branch.** Claude's gate at `5ac0911` (CPython 3.12.3, Linux, two cores): history clean (`4b28c96` and `main` both ancestors, four commits, nine files, nothing under `frontend/` or `tests/`, no dashes, lock files unchanged); ruff, format and mypy clean; pytest 3311 passed in three full runs, two of them side by side; node 446; both tallies as predicted (`15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED`; `13 passed: 6 VERIFIED, 0 PARTLY, 0 REFUTED, 7 FIXED`, A09 passing); CI green on the tip (runs 48910317005 and 48910322256); 16 of Claude's 16 mutations of the new code and clauses caught; the second and third outside reviews' cases all reading as corrected. The third pass's items confirmed as built, its round's fixes and its five choices accepted. Dependabot's PR #166 against `main` (2026-12-12, 01:12 UTC) is left unmerged by Ben until Step 2 merges.

**The fourth outside review** Ben commissioned at `5ac0911` found two blocking cases, which Claude reproduced through the real code, and two smaller ones. (1) *Four checked:* production's poll at 4 checked with its stop witness past, this run's decode 5 joined, 5 checked, 0 mismatches, 3 missed: the line read FAIL and carried the licence, where the worker holds the download back on either body (4 beside 1 checked, neither can judge; 8 of 8 beside 5 of 8, the rule); the third pass's F5 test pinned that FAIL. (2) *The alarm outlasts its trigger:* production at 5 of 10 mismatches, the download renaming those five trip ids (this run 5 checked, 0 mismatches, 5 missed): the mismatch arm read FAIL with the licence, and thirty seconds later production at 4 of 10 keeps its behind run and the code, while the interlock's answer has gone from promote to hold; no clause voided, and a cold start loads a schedule that matches 5 of 10. The smaller: clause 3's exceptions waived a hold on `njt_feeds` counts that can be stale (a stalled poll left 86 mismatches served for 30 minutes, where the worker ignores a body older than 600 s); and clause 4's "at most an hour away" is nominal (a 3,600 s rung reaches 65 min 24 s).

**Rulings, G, H and K refining ruling F (Ben's decision of 2026-12-11).**
- **G, clause 3 (on the fourth round's F2 and the stale counts):** the protection is kept and the two exceptions go: a hold is on record, `held_back_content` not null, whatever its content, whenever it began, whatever production's last poll reads. A failed check cannot say whether NJ Transit still serves the publication the worker held back, and a cold start loads whatever is served; the exceptions read production's counts at the read, which can be stale, and with them gone no clause reads a count.
- **H, clause 4 (on F3, the round's first refuted finding, which this confirms, and the review's P3):** a refusal never licenses, and failing means three in a row. The refresh is working, and its next check is the cure, where `last_check` reads `unchanged`, `promoted`, `held_back` or `refused`, or reads `failed` with `refresh_failing` not naming `failures`: wait for the check at `next_check_at`. The licence stands only where the refresh is failing (`failed`, `failures` named), deferred, or stopped (`next_check_at` more than ten minutes past, no check since); the usage-limit sentence stays; the clause promises no hour.
- **I, the witness arm (on F5's second half and the review's first case):** production's side is read at its strongest, in step and missing none, so the witness arm never licenses a download whose own decode misses three or more that are not ADDED, whatever production's counts read (ruling B's rule for the MISS witness is the stop witness's too): `_interlock_would_hold` asks the one rule with the live side as this run's own decode has it at its best (its own checked, 0 mismatches, 0 missed). Production's checked and mismatches are no longer read there.
- **J, the mismatch arm (on the review's second case):** it licenses only a download this run vouches for, its decode clean and missing fewer than three that are not ADDED, by ruling I's question. Where it does not vouch, the line stays FAIL (production is behind; that alarm stays loud), but its last clause says the FAIL licenses nothing and why, and that a Redeploy would be Ben's recorded decision. The licence is the sentence "this FAIL licenses the README's Redeploy". A clean download missing fewer than three is one the interlock holds back from no live generation, so whatever production reads when the Redeploy is sent, the vouched download is one the worker would take, and the read stays free of counts.
- **K, outside the licence:** where a clause voids the licence and the refresh is not curing itself (`static-refresh-failing` named, or the refresh deferred or stopped), a Redeploy is Ben's recorded decision, never a session's and never read off the runbook; the two shapes found so far are a hold on record under a refresh that cannot check, and a refusal repeating at every check (a framing refusal a cold start would accept among them); the ledger's day-one record holds the run and whether its FAIL carried the licence, the values of the read, and the choice; conditions 4 and 5 of the read before a deploy apply.

So the read before the Redeploy is four clauses with no exception and no count: (1) `/healthz` no longer names `njt-schedule-behind`; (2) `generation.promoted_at` later than the download time the FAIL prints; (3) a hold on record; (4) the refresh working. The P1 sequence through the real worker now asserts, after its third hold, that clauses 3 and 4 both void; and clause 4's reading over the worker's records is pinned (one failed working, three failing, deferred, stopped).

**Owed to a later branch, not this one:** the read before a Redeploy as a pure function over `/api/status` and `/healthz`, tested on records and run by the operator, with `production:njt-schedule` saying which case it sees. **Restated 2026-12-12 by Claude's fifth pass: three things, in its record below.**

Choices made where the fourth pass is silent, each named so it can be rejected by name:
- **The FAIL that licenses nothing keeps its two instants and two contents**: Ben's recorded decision reads clauses 1 and 2 as a licensed Redeploy does, and his record names the run and its values. Its clause sits where the licence sentence was: "this FAIL licenses nothing: <why>, so by the README's runbook a Redeploy would be Ben's recorded decision", the why this run's count, or "this run's own witnesses read nothing" (the fault's type is named on `njt-realtime` and in the witness arm, not here).
- **The old-words FAIL** (a production publishing no refresh fields) loses ": redeploy" where this run cannot vouch, taking the same clause; where it vouches, it keeps them.
- **One sentence beyond ruling K's text** opens the runbook's rule: a FAIL that does not carry the licence sentence licenses nothing and says why, and a Redeploy then is Ben's recorded decision; K's own paragraph follows the "conditions 4 and 5" paragraph, and "Not by `last_check`" stays.
- **Ruling F's paragraph keeps its words** ("while the refresh reaches NJ Transit"), though clause 4 now says "working".
- **The interlock row's WARN loses one word**: "would hold such a download back even beside a production in step" read as if a production missing none were the hardest case to hold against, when it is the easiest; it now reads "beside a production in step that misses none". The README's "would not hold that download back even beside a production in step that misses none" keeps its "even", which points the right way there.
- **The test helper `_schedule_line` hands a clean witness read by default** beside a decode, so the tests of refresh fields, instants and contents keep testing those and not ruling J; a test of an absent read passes `own=None`.
- **A06c's printed line is given the run's own witness read** (`monitor_own`, against the served stops), as the monitor reads it beside its decode; without it the witness's line said "licenses nothing" where the real run would license.
- **Retired by ruling, each mapped to what replaces it:** the tests `test_an_interlock_that_cannot_be_asked_licenses_nothing` (both cases) and `test_the_mismatch_arm_asks_no_interlock_since_its_fail_needs_production_behind` (ruling I and J), and the runbook pins `test_the_third_clause_excepts_a_production_behind`, `test_the_third_clause_excepts_a_production_that_cannot_judge_past_a_period` (ruling G) and `test_the_fourth_clause_voids_while_the_refresh_reaches_nj_transit`, the hour's (ruling H); the mutants S2-1b-none, R3-F5, R4-F5 and S3-2a (ruling I: S4-I-checked, S4-I-mismatches, S4-I-missed), S3-1d, S3-1e and R4-F9 (ruling G: S4-G-behind, S4-G-period, S4-G-null) and S3-1j (ruling H: S4-H-refused).

**The fifth review round** (the fourth pass's commits, at `6ac0461`; the `adversarial-review` workflow, each finder and verifier in a worktree of its own): 11 confirmed (F10 PLAUSIBLE), 1 refuted (a stale FAIL licensing a later publication, the licence design's own limit, which ruling G concedes), 8 dropped in triage as duplicates. Fixed, each with a test and a mutant the test kills (RV-F2 to RV-F9, and RV-F1 for F1's pin; RV, since the second round's mutants already carry R5):
- **F2:** clause 4 dropped its "next_check_at not more than ten minutes past" conjunct, so read as written a stopped worker whose last_check read a working word voided the licence while its last sentence let it stand; it now says a refresh whose `next_check_at` is more than ten minutes past the read's own instant, with no check since, has stopped whatever `last_check` reads.
- **F4:** A06c's check of the monitor's line asked only "the refresh did not take", which a FAIL licensing nothing opens with too; it asks the licence sentence as well, so the run's own witness read (`monitor_own`) cannot go missing unseen.
- **F5:** clause 4 was pinned as four separate substrings, so a sentence slipped between them passed; it is pinned whole, through the sentence after it.
- **F6:** the clause 4 reading over the worker's records ignored the usage-limit sentence (three usage-limited failures name `failures`); it now waits on that error, and the case is pinned.
- **F7:** the health note on `njt-schedule-behind` (ruling 3's clause) and the README's copy said production:njt-schedule's FAIL licenses a Redeploy; since ruling J only the FAIL carrying the licence sentence does, and both now say so.
- **F8:** the old words a production with no refresh fields gets license as the sentence does where this run vouches; the README said only the sentence licenses.
- **F9:** clause 4 calls a failed refresh working unless `failures` is named, while ruling K calls a refresh with `static-refresh-failing` named not curing itself; clause 4 now says a named `age` or `expired` arm still voids it and is ruling K's too.

Left for a ruling, each against a ruling's own words:
- **F1 (high):** clause 4 reads failing off `refresh_failing`'s `failures` arm, which counts a refusal as it counts a failure (`finish`, Q4's "three refused or failed in a row"). So two refusals by a gate only the refresh asks, then one transient failure, read as failing and let the licence stand, against ruling H's "a refusal never licenses"; one more refusal voids it again. Ruling H names the arm. Pinned as built (`test_refusals_count_toward_failing_as_ruling_h_reads_it`); the fourth pass's own test had pinned refused, failed, failed as failing, and now pins three failed checks. A fix needs a served count of failures alone, or another reading.
- **F3 (medium):** ruling I's interlock row turns the witness arm's FAIL into a WARN where this run misses three or more, so where production is past a witness's threshold (the code named) and this run cannot vouch, no line FAILs and the alarm is quiet (production:healthz WARNs the code and leaves the FAIL to this line); ruling J keeps the mismatch arm loud in the same case. Ruling I asks the review's first case to read WARN.
- **F10 (low, PLAUSIBLE):** a deferral the next decode re-runs, or a check in flight, reads deferred or failing until `finish` writes, so the licence stands while the worker's own interlock check is seconds away. Ruling H's words let a deferral stand.
- **F12 (low):** the mismatch arm vouches by the misses alone, so its licence can sit in one line beside the witness arm's "NJ Transit at odds with itself" clause for this run's own stop witness. Ruling J's question is the misses'.


**Amended 2026-12-12 (Claude's fifth pass on PR #165 at `420cb4f`): HOLD, for two rulings, made as new commits on the branch.**

**Ruling L (Ben's decision, 2026-12-11): the licence is withdrawn.** Nothing licenses a Redeploy for NJ Transit's refresh: no monitor line, no clause of the runbook, no session. It is Ben's recorded decision, every time. Why: five review rounds and five outside reviews each found a way for the licence, as last restated, to send a cold start onto a publication a working worker was keeping out, or to stand on a reading that did not mean what the clause took it to mean. The worker judges what NJ Transit serves with one body and the interlock, and heals by itself (the seventh episode, 2026-12-11); the Redeploy is the rare last resort for a refresh that is not curing itself, sent by Ben's hand alone, and a person reading production once is a better judge of that state than clauses that have to foresee it. Ruling L supersedes rulings F, G, H and K (and Step 2's ruling 1, item 9's ruling above). Rulings B, E, I and J stand as what the line says of its own download, which licenses nothing.
- **The README's rule** replaces the licence, its sentence and the four void clauses, in this order: (a) the Redeploy is Ben's recorded decision and nothing licenses it; (b) the default is to wait, and while the refresh is working its next check is the cure, where a cold start has no interlock and loads whatever NJ Transit serves at that moment; (c) the question arises only where the refresh is not curing itself; (d) the read, taken twice a minute apart and again after `last_checked_at` moves, and what it records; (e) what weighs against a Redeploy, each named with the review that found it, as considerations and not clauses; (f) conditions 4 and 5 of the read before a deploy stay rules, and the ledger records the reads, the run, the decision either way and the day-one read after a Redeploy.
- **The line** (4.6's amendment of this date): no clause of production:njt-schedule, the job summary's alarm line, the push's text or `/healthz`'s note licenses or tells the reader to redeploy; every FAIL says whether this run vouches for its download, and why not.
- **Tests:** the runbook's pins follow the rule; the P1 sequence through the real worker and a real cold start stays as the demonstration under (b); the fifth round's F1 stays as a fact about the failures arm (`test_the_failures_arm_counts_refusals_as_it_counts_failures`); the helpers that read the void clauses (`_clause_3_voids`, `_clause_4_voids`) and the clause 4 test go.

**Ruling M: the interlock's stop arm** (on the fifth outside review's first finding, Q21's and Q8's amendments of this date). The review measured a replacement schedule with Hoboken renumbered 63 to 9063 against the committed capture: the working schedule reads 86 joined, 86 checked, 0 mismatches, 0 missed, 0 absent; the replacement 86, 86, 0, 0, and 36 trips at an absent stop id. Promoted, it took Hoboken's arrivals from 6 to 0 and placed trains from 68 to 64. With the live side in step the rule now also holds back a candidate whose stop witness is past its threshold on the one body where the live side's is not. One rule still: `interlock_holds_back` takes each side's `stop_past` by keyword beside the missed counts, and `holds_candidate_back` hands it each side's from the two witness reads the worker already makes and now keeps whole (`_Judged.live_witness`, `_Judged.candidate_witness`). The precedence is unchanged and pinned: a live side that cannot judge or is behind by its numbers is protected from nothing, so a candidate that cures it is promoted even one stop short (`test_a_live_generation_behind_does_not_hold_back_a_candidate_one_stop_short`, through the real check: the live generation's 86 checked trains all contradicted, the candidate's 36 trips at an absent stop id, promoted). It is an ordinary hold, the same reason's words and rungs; `interlock_counts` carries each side's `absent_stop_trips` and `stop_past` (`InterlockDecode` gains both, optional, so a record from before reads as before). The monitor asks the same rule with the live side's stop witness not past. Pinned through the real code by `test_a_publication_one_stop_short_is_held_and_hobokens_board_keeps_its_trains` (`backend/tests/test_static_generation.py`): the real poll over the committed capture, then the real `check_njt` over a copy of the committed schedule with 63 renumbered 9063 in `stops.txt` and `stop_times.txt`, ends `held_back` where it promoted before, `static_archives.njt`'s record says why (the candidate 36 trips at an absent stop, `stop_past` true), and the real `/api/njt-arrivals/63` serves Hoboken's 6 arrivals before the check and after the next poll; a body calling at 9063 promotes at the next check. Both sides past is not held (`test_a_live_generation_one_stop_short_too_does_not_hold_a_candidate_back`); the rule's table, the precedence among it, is `test_the_stop_arm_holds_a_candidate_one_stop_short_beside_a_live_side_in_step` and the one-rule table `test_the_interlocks_rule_over_counts_is_the_one_the_worker_reads` (`backend/tests/test_static_refresh_evidence.py`).

**The fifth round's findings and the fifth outside review's, closed by the two rulings:** F1 (a refusal counted toward failing) and F10 (a deferral or a check in flight read as not working) were faults in clauses ruling L withdraws; F1 stays as a fact the runbook asks the reader to see, F10 as the read taken again after `last_checked_at` moves. F3 (the witness arm quiet where production is past and this run cannot vouch): the arm is FAIL there, whether or not the run vouches. F12 (the mismatch arm vouching by the misses alone): the one vouching function asks ruling M's stop arm too, on both arms. The outside review's first finding is ruling M; its second (a download that restores ten trip ids, or corrects 22 train numbers, and is itself one stop short, vouched for) is F12's.

**Owed to a later branch, not this one** (restating the fourth pass's line): (1) the read of the README's rule (d) as a function over `/api/status` and `/healthz` that prints the values and the considerations of (e) that hold, for Ben; (2) a served count of consecutive failed checks alone, reset by a refusal; (3) a served flag for a check in flight.


Choices made where the fifth pass is silent, each named so it can be rejected by name:
- **"A cold start" where the line said "a redeploy"**, in the WARN rows and the monitor's comments and docstrings, each reason kept: the WARN says what a cold start would load, and instructs nothing.
- **`_vouches` names every arm of the rule that holds**, in the rule's order and this run's own counts, joined by ", and"; it has a clause for a decode behind its own schedule, which no line reaches (both arms WARN on a decode that disagrees), since the rule has the arm.
- **The mismatch arm's FAIL reads** "{opening}; {vouch} ({summary}; {beside}); {times}", so a stop-witness reason's closing parenthesis meets the counts' opening one.
- **`_licence_times` is renamed `_fail_times`** (its text unchanged) and `_cannot_vouch` is gone into `_vouches`.
- **The rule's wording beyond ruling L's text:** its heading keeps "Railway's Redeploy, not Restart" and names the rulings L supersedes; (a) keeps ruling L's own ": no monitor line, no clause of this runbook, no session"; (e) is a list, and its last item, "a held-back check alone is never the case", is cited to Q21, since no review found it; (f) says the read before a deploy's first three conditions are read, recorded and weighed, not applied, so (f) does not contradict that read's "go ahead only when all five hold"; the record goes on a docs-only close-out branch, a decision not to Redeploy having no deploy of its own.
- **Two README sentences newly pinned** (the FAIL's two contents; ruling B's rule being the stop witness's too), so two mutants whose text moved could be retargeted.
- **The station board is reached by a test of the suite's kind**, `test_a_publication_one_stop_short_is_held_and_hobokens_board_keeps_its_trains` in `backend/tests/test_static_generation.py`: the real `/api/njt-arrivals/63` over the real poll, before the held check and after the next poll.
- **The precedence pinned through the real check too**, beyond the rule's table.
- **A06c's failure detail names each side's stop witness** (absent stop trips, measured and fast pairs, stop past), so a FAIL on a stop-arm hold says what held it.
- **`test_monitor_push.py` and `test_monitor_upstream_quiet.py` keep their pre-ruling-L fixture strings** (": redeploy", "whether a redeploy fixes it"): they are hand-written details handed to the push and the alarm line to test their framing and byte budgets, not text the monitor now emits, and rewriting them changes byte-count literals for nothing.
- **Retired by ruling L, each mapped to what replaced it:** 47 mutants of the earlier passes whose text was the licence sentence, a void clause, the "licenses nothing" clause or the interlock row's WARN (R1, P5r, S3-1b to S5-1e-promotion; RV-F7a to S5-2-note; S2-1b-row, S3-2b, S4-I-row, S2-2c-w-pub-lock to S5-2c-row; S3-2c to S5-2b-count; S3-2g to S5-2a-licence and S5-2c-row; R4-F7 to S5-2c-row and S5-2d-atodds; S4-J-ben to S5-2a-ben; S4-J-readme, S4-J-readme-none, S4-K-decision to S5-1a; S4-J-readme-vouch to S5-1d-vouch, S5-1e-vouch and S5-2-readme-vouch; R4-F6 to S5-2c-readme-costs; S3-1a to S5-1d-healthz and S5-1e-alarm; S3-1c, S3-1n, S4-G-behind, S4-G-period, S4-G-null, S4-G-poll to S5-1e-hold; S3-1f, S4-H-hour, S4-H-stopped to S5-1c-stopped; S3-1h to S5-1f-usage; S3-1i, S4-H-refused to S5-1b-refused; S3-1k to S5-1b-coldstart; S3-1l, S4-K-summary to S5-1e-clause; S3-1m, S4-K-conditions to S5-1f-conditions; S4-H-under-three, S4-H-failures to S5-1e-failures; S4-H-wait to S5-1b-default; S4-H-deferred to S5-1c-deferred; S4-K-session to S5-1a-session; S4-K-shapes to S5-1e-refused; S4-K-record, S4-K-record-who to S5-1f-record; RV-F2 to S5-1b-next and S5-1c-stopped; RV-F7b to S5-2-readme-note; RV-F8 to S5-2e-readme-old; RV-F9 to S5-1c-failing); 30 whose text only moved retargeted; and the tests and pins the licence's text needed, each named in the PR.

**The sixth review round** (the fifth pass's commits, at `b493855`; the `adversarial-review` workflow, each finder and verifier in a worktree of its own): 9 confirmed, 1 refuted (the push's 600-character cut can drop the vouch clause from a long witness FAIL: the cut is the push's deliberate limit, and ruling L asks the clause of the line, which the job summary prints whole), 5 merged in triage as duplicates or out of scope. Fixed, each with a test and a mutant the test kills (R6-F3 to R6-F10b):
- **F3:** the runbook's (d) asked the record of "whether that run vouches for its download", which only a FAIL says; it now says so, and that a PASS or WARN says nothing of the run's own download and the record says that. The read that computes it for any line is the later branch's (1).
- **F4:** no case of the rule's tables read the stop witness's share arm, so the worker could judge by absent stop ids alone with every test green; the tables and `interlock_counts`' test now read a stop witness past by 5 fast of 20 measured pairs, and one at 4 of 16, under the floor.
- **F5:** nothing read the new fields as `/api/status` serves them, and its response model drops a key it does not declare; the Hoboken test reads the hold's `interlock_counts` from `/api/status`.
- **F6:** `interlock_counts` published the absent stop trips and the verdict but not the pairs, so a hold by the share read as 0 absent beside `stop_past` true; it now publishes `measured_pairs` and `fast_pairs` too, the counts the stop arm judges by, as the design's 6.2 asks of the interlock's counts (beyond ruling M's (c), which named two).
- **F7:** the rule had dropped the Redeploy's cost (half a minute to two minutes to the first promotion, and one cold mint); (b) states it again.
- **F8:** the heading's "not Restart, " sat between two pins; the heading is pinned on to the rule, contiguous.
- **F10:** 4.6, 4.10's opening and item 28 still stated the licence unmarked, and so did the fourth ruling's point 4; each carries the superseded mark at the sentence, pinned.

Left for a ruling, each against a ruling's own words, pinned as built through the real check:
- **F1 (high), against ruling M's "and the live side's is not":** the stop arm compares the two sides' verdicts and no count, so a live generation already past its stop threshold protects nothing. A live schedule lacking New York Penn's 109 (42 trips at it) beside a candidate lacking 109 and Hoboken's 63 (78 trips) is promoted, and Hoboken's board then answers 404 (`test_a_live_generation_past_by_other_stops_does_not_hold_a_worse_one_as_built`). Five Meadowlands event trips at a stop the served table drops would put a live side past the same way. The option: a margin on `absent_stop_trips` as the MISS arm keeps one (5, Q8's run minimum), which holds this case (78 against 42) and still promotes the same stop missing on both sides, the case ruling M named; or a comparison of the two absent stop sets.
- **F2 (high, predating ruling M), against Q21's "for at most one timer period from that candidate's first hold":** the bound for a check where neither decode can judge counts its period from `held_back_since`, which a judged hold sets too, so a stop-arm hold is promoted by the first check a period or more later whose trip-update body is older than `OBS_MAX_S` (`test_a_stop_arm_hold_ends_at_the_bound_on_a_check_that_cannot_judge_as_built`: held a second short of the period, promoted at it). It held a MISS-arm hold the same way before ruling M. The options: count the period from the first hold no decode could judge, or never bound a candidate a judged hold has held.


**Amended 2026-12-12 (Claude's sixth pass on PR #165 at `b2b4222`): HOLD, for two rulings, a correction to the README and the standard this PR merges on, made as new commits on the branch.** Claude's gate at `b2b4222` (CPython 3.12.3, Linux, two cores): history clean (`420cb4f` and `main` both ancestors, four commits, eleven files, nothing under `frontend/` or `tests/`, no dashes, lock files unchanged); ruff, format and mypy clean; pytest 3345 passed in three full runs, two of them side by side; node 446; both tallies as predicted; CI green on the tip (runs 48939736374 and 48939740264, twelve jobs); 13 of 13 of Claude's mutations on the stop arm, `interlock_counts`, the vouch and the README's rule caught. Rulings L and M confirmed as built; the sixth round's seven fixes, its refuted finding and the fifth pass's thirteen choices accepted. A sixth outside review Ben commissioned found three things in the automatic refresh, two of them the sixth round's F1 and F2; Claude reproduced all three at `b2b4222` through the real parse, decode, witness read and `holds_candidate_back` on the committed schedule and capture (the working schedule: 86 joined, 86 checked, 0 mismatches, 0 missed, 0 calls at an absent stop id, 8 fast pairs of 1,130): Hoboken's 63 renumbered in the replacement, 36 calls, held; Penn's 109 renumbered in the working schedule (42 calls) and 109 and 63 in the replacement (78), promoted; stop 54 renumbered in the replacement, 4 calls, under the threshold, promoted; 63 and 109 exchanged in the replacement, no call at an absent stop id and 8 fast pairs of 1,130 on both sides, id 63 named Penn Station New York, promoted, by `main` too. The review also replayed a Hoboken hold let go at the ten-minute rung when the calls at 63 fell to four, and a hold by the share of fast pairs alone that kept a valid repair out past 24 hours (five trains, 60-second gaps, 8 of 9 pairs fast beside 4 of 5).

**Ruling N, the stop arm as one comparison of counts** (on the sixth round's F1 and the review's first finding; Q8 and Q21's amendments of this date). With the live side in step, the rule holds a candidate back where, on the one body, it leaves more calls at absent stop ids than the live side does. Ruling M's comparison of verdicts leaves the rule, both halves of it: a threshold is for raising an alarm on one schedule, and the interlock sets two schedules against each other on one body, where the same trip updates are read twice and any difference is the schedules'. `interlock_holds_back` takes `live_absent_calls` and `candidate_absent_calls` by keyword in place of the two verdicts; `holds_candidate_back` hands it each side's `absent_stop_calls`; `interlock_counts` and `InterlockDecode` carry `absent_stop_calls`. The monitor asks with the live side's 0, and, as its own addition and not the rule's (for the fifth round's F12), vouches for no download whose own stop witness is past its threshold. Pinned through the real check over the committed schedule and capture, each with both sides' counts literal: Hoboken lost, 0 beside 36, held, its board keeping its 6 trains through the real poll and `/api/njt-arrivals/63` (`test_a_publication_one_stop_short_is_held_and_hobokens_board_keeps_its_trains`); Penn already short and Hoboken lost too, 42 beside 78, held, the board keeping its 6 (`test_a_candidate_short_by_more_calls_than_a_live_side_already_short_is_held`); stop 54, 0 beside 4, held (`test_a_station_under_the_stop_threshold_is_held_by_its_four_calls`); a Hoboken hold kept when the calls at 63 thin to four and to one (`test_a_stop_arm_hold_is_kept_when_the_calls_at_the_lost_stop_thin_to_four_and_one`); a second station lost on the same trains, Secaucus beside Penn, 42 trips both and 73 calls beside 42, held, the case that tells calls from trips (`test_a_second_station_lost_on_the_same_trains_is_held_by_its_calls`); equal gaps, 36 beside 36, promoted (`test_a_live_generation_one_stop_short_too_does_not_hold_a_candidate_back`); Penn restored and Hoboken lost, promoted (`test_penn_restored_and_hoboken_lost_is_promoted_as_ruling_ns_named_trade`); the review's repair past by its share of fast pairs alone, 8 of 9 beside 4 of 5, promoted (`test_a_repair_past_by_its_share_of_fast_pairs_alone_is_promoted`); the exchange, promoted, as owed (`test_stations_whose_ids_are_exchanged_are_promoted_as_owed`); the precedence (`test_a_live_generation_behind_does_not_hold_back_a_candidate_one_stop_short`); the rule's own table (`test_the_stop_arm_compares_the_calls_each_side_leaves_at_absent_stop_ids`); the monitor's vouch at 0 calls and at 1 on both arms (`test_ruling_n_vouches_at_0_calls_at_an_absent_stop_id_and_not_at_1`) and by its share alone (`test_ruling_n_a_download_past_by_its_share_of_fast_pairs_alone_is_not_vouched_for`). **Its four trades, named so each can be contested:** (1) equal counts are not held, so a gap both schedules share passes, and so does a candidate that leaves fewer calls at absent stop ids than the live side while losing another station (Penn restored with 42 calls, Hoboken lost with 36); (2) where no trip in the body calls at the lost station, nothing is compared and the candidate passes; (3) one call at a stop id only the live schedule has holds a candidate back for as long as the feed makes it, since ruling O gives a judged hold no bound (`interlock_counts` says so, and the read before a Redeploy is where it is weighed) (**Amended 2026-12-12 by ruling P, Claude's seventh pass on PR #165:** only where the candidate restores no train; one that restores as many trains as the calls it adds is promoted, the seventh review round's F2) (**Amended again by ruling R, Claude's eighth pass on PR #165, which withdrew ruling P:** the trade stands as first written, whatever trains the candidate restores or corrects, the seventh review round's F2 and the eighth's F1 among its cases); (4) stations whose ids are exchanged are not seen at all (owed, below).

**Ruling O, the bound counts not knowing** (on the sixth round's F2 and the review's second finding; 3.2, 3.5 and Q21's amendments of this date). The period is counted from the candidate's first hold in an unbroken run of holds no decode could judge; a judged hold of that candidate ends the run and the count, and a later hold that cannot be judged starts a new one. The record's `held_unjudged_since` holds that instant, cleared wherever the hold is cleared and by a judged hold; the check's `bounded`, `finish`'s pull-back of a hold that could not be judged and `_held_bound` read it; `held_back_since` stays the candidate's first hold of any kind, served as before; `held_neither` is gone, `held_unjudged_since` not null saying the same. `static_archives.njt` serves `held_unjudged_since`, null where the hold on record was judged or there is none, and the README's read records it. Pinned through the real check: the sixth round's as-built pin reversed, a stop-arm hold a period old kept by a check on a body too old to judge and by one on a fresh body of four trains, and promoted at a full period from the first check that could not judge and not a second before, `static_archives.njt` read from `/api/status` at each step (`test_a_stop_arm_hold_a_period_old_is_kept_by_a_check_that_cannot_judge`); a judged hold between two such runs starts the count again (`test_a_judged_hold_between_two_runs_no_decode_could_judge_starts_the_count_again`); MISS-arm and behind-arm holds kept the same way (`test_holds_judged_by_the_miss_arm_and_behind_are_kept_a_period_on`); another candidate's run its own (`test_another_candidates_hold_no_decode_could_judge_starts_its_own_run`); Q21's own tests unchanged (`test_neither_decode_can_judge_holds_for_one_period_then_promotes`, `test_with_no_usable_body_the_hold_publishes_null_counts`, `test_a_new_candidate_takes_its_own_bounded_hold`); and over `finish` and `_held_bound` in `test_static_refresh_evidence.py`, the pull-back and the usage-limit wait reading the new instant and otherwise as they were. One measured row moves: the outside review's sequence of 24 h reaches 32 checks, not 33 (condition 7's amendment of this date). Why here: it is Step 1's and production runs it; ruling M's holds are the ones it would undo after six hours, and a MISS-arm or behind-arm hold the same.

**The README (the review's P3):** a deferral re-runs only when a token can be borrowed, so after a refused token it waits for a new mint (looked for at each decode and every 60 s) and not for the next decode; and `static_archives.njt` shows the last check only, so two refusals and a failure read there as three failures do, and the checks before the last are read in the worker's log, where each check logs its trigger, outcome and error (`test_two_refusals_and_a_failure_read_as_three_failures_and_the_log_tells_them_apart`).

**The sixth round's F1 and F2, and the sixth outside review's findings:** F1 and the review's first finding are closed by ruling N, F2 and its second by ruling O; its third (an exchange of ids) and its three P2 B alarms are owed (Known gaps at merge, below); its P3 is the README's correction above.

**The standard this PR merges on (Ben's decision, 2026-12-12).** PR #165 merges when all four hold on the final commit:
1. Claude's pass is clean: every gate and CI pass, its mutations are caught, every earlier finding it can reproduce reads as fixed or as ruled, and it finds nothing new.
2. Nothing makes riders worse off than `main` at `01b0be9` does. No finding from any source shows Step 2 doing for riders something worse than what production runs. One exception is accepted and disclosed: a publication that neither version can tell is bad may be taken up to one period sooner, since Step 2 checks when the trains contradict the schedule and `main` waits for its timer.
3. What Step 2 was designed to do works: a check starts when the trains contradict the schedule; the interlock holds back a candidate that is worse by its train numbers, by its missing trips or by its calls at absent stop ids; the alarm is loud when production is out of step and a better publication exists; the usage-limit wait is kept.
4. Every known gap is written down, with the branch that owes it and the case that is its first test (Known gaps at merge, below).

What still holds the merge: a failing gate or a new finding of the pass; Step 2 doing wrong what `main` does right (promoting what `main` would hold, a refresh that stops, data riders have today lost, NJ Transit asked too often); a designed thing of item 3 not working; an alarm silent where `main`'s is loud. What does not: a gap `main` has too, once recorded under item 4; a finding about an alarm's words, the runbook's words or a test's reach; an outside review's verdict alone. Claude sorts each new finding under these and says why. Ben decides the merge and may hold for any reason. **Amended 2026-12-12 (Claude's seventh pass on PR #165):** the seventh review round's F2 was sorted under item 2, Step 2 doing wrong what `main` does right, and fixed by ruling P, not accepted. The eighth review round's F1 and F2, on ruling P's own terms, are sorted under item 2 as holding the merge and left for a ruling (6.2's record of that round).

**The standard read with its item 3 (Ben's decision, 2026-12-12, on Claude's eighth pass on PR #165; ruling R (b)).** A hold the interlock makes because the candidate measures worse than the live schedule by its train numbers, by its missing trips or by its calls at absent stop ids is item 3 working, whatever another measure says for the candidate and though `main` would take it. Each such case is recorded under item 4, and none holds the merge. **The seventh pass's sorting of the seventh review round's F2 under item 2, above, was Claude's error.** It was made without measuring what a train restored changes for riders. Measured through the real trains poll and its endpoints on the committed capture, a train restored or corrected adds no row and removes none (4 trains unjoined or refuted: every one of the 68 map rows and 648 board rows served as before but for the `identity` mark, which the page does not read), and a call lost is a board row (stop 46 renumbered: 647). So a hold for a call beside a candidate that restores or corrects trains keeps riders a row `main` would drop (the ninth review round's F4 and F5 name where the measurement reaches no further, 6.2). Under the standard so read, the seventh round's F2 and the eighth's F1 are ruling N's third trade, recorded under item 4, and the eighth's F2 is closed by ruling P's withdrawal (6.2's record of the eighth pass).

#### Known gaps at merge

Every gap known at merge, in one place, each with the branch that owes it and the case that is its first test, so the pass can check it here (the standard's item 4).

| Gap | Owed by | First test |
| --- | --- | --- |
| **The interlock's stop identity**: stations whose ids are exchanged are not seen at all (ruling N's fourth trade); nor is whether each trip's calls are stops that trip is scheduled to make | a branch of its own, with a design of its own | the sixth outside review's third finding: 63 and 109 exchanged in the replacement, no call at an absent stop id, promoted (`test_stations_whose_ids_are_exchanged_are_promoted_as_owed`, which also measures it from the served boards: 11 of 12 rows at a stop their trip is not scheduled to make, beside 0 before the promotion) |
| **What keeps a candidate out through hours when no train calls at the station in question** (ruling N's second trade: nothing is compared, and the candidate passes; the eighth review round's F4 is this trade, as ruling R (c) sorts it, a body with any call at the lost station holding the candidate) | the stop identity's branch | a body with no trip calling at Hoboken beside a candidate that renumbered 63: promoted |
| **Equal counts not held** (ruling N's first trade): a gap both schedules share passes, and so does a candidate that leaves fewer calls at absent stop ids while losing another station | the stop identity's branch (a comparison of the absent stop sets) | Penn restored with 42 calls and Hoboken lost with 36: promoted (`test_penn_restored_and_hoboken_lost_is_promoted_as_ruling_ns_named_trade`) |
| **One call at a stop id only the live schedule has holds a candidate back for as long as the feed makes it, whatever trains the candidate restores or corrects** (ruling N's third trade, as ruling R (c) has it; a judged hold has no bound, ruling O, as `main`'s own judged holds have none). Under the code's threshold of misses nothing names it, a held-back check being the refresh working by the runbook's (b); where the live side's misses reach the code (five, and a tenth of those running) `njt-schedule-behind` is named and `production:njt-schedule` FAILs without vouching on every run while the trains make the call, which the operator cannot clear (the runbook's (e)). Either way the hold is published as every hold is, "the trains are not on this publication yet", and nothing names the stop id (the ninth review round's F6). What riders go without meanwhile is the restored trains' destination words on some rows and, where a trip update names no route, their line (the ninth review round's F4) | the alarms branch: a judged hold that lasts, named, with its arm and its stop id; `interlock_counts` shows it meanwhile | the seventh review round's F2: the live side missing 4 trains the candidate restores, 1 call at stop 46, held (`test_a_candidate_that_restores_trains_and_leaves_one_call_is_held`); the eighth round's F1: the live side refuting 4 the candidate corrects, 1 call at stop 46, held (`test_a_candidate_correcting_trains_the_live_side_refutes_is_held_for_a_call`); past the code, 9 restored beside 1 call, held as trains not on it, production's MISS witness meeting the code (`test_a_candidate_restoring_trains_past_the_code_is_held_as_trains_not_on_it`); a restored train whose trip update names no route, its line back on 3 rows (`test_a_train_restored_whose_trip_update_names_no_route_takes_its_line_back`) |
| **The MISS arm holds a candidate that misses three more trains whatever calls it restores** (ruling R (d), named so it can be contested; the fourth outside review's first case): riders could go without rows at a stop only the candidate has | accepted (ruling R) | the live schedule lacking Hoboken's 63 (36 calls), the candidate restoring it and missing 3 trains: held (`test_a_candidate_that_restores_hoboken_and_misses_three_more_is_held`) |
| **The stop and MISS arms judge only beside a live side that checks train numbers**: where neither schedule carries train numbers, a candidate one station short, or one the trains are not on, is a hold no decode could judge, promoted a period later; `main` the same (the seventh review round's F4) | a later branch: the stop and MISS arms judged on joined trips | both schedules' `trip_short_name` and `block_id` blank, Hoboken renumbered in the candidate: held as unjudged, promoted at one period |
| **A candidate with no train numbers is never behind**: trip ids moved to other trains promote at once where the candidate carries none; `main` the same (the seventh review round's F5) | the same later branch: a candidate that cannot judge is not taken as in step | the committed schedule with each trip id moved to its neighbour's and `trip_short_name` and `block_id` blank: promoted at once |
| **Alarms (the sixth outside review's three P2 B):** a mismatch alarm silenced by low coverage; a restored stop the monitor can say nothing of without measured pairs; one line foretelling both a refusal and a load at a cold start | an alarms branch | 11 of 20 train numbers blank and 5 of the other 9 wrong: no FAIL; a candidate restoring a stop on a body with no measured pairs; a run whose line says the gate refuses and that a cold start would load the download |
| **The read before a Redeploy as a function** over `/api/status` and `/healthz` that prints the values and the considerations of the README's (e) that hold, for Ben | a later branch (owed since the fourth pass) | the third outside review's P1 sequence (`test_a_working_worker_keeps_out_what_a_cold_start_would_load`): the function names the hold on record |
| **A served count of consecutive failed checks alone**, reset by a refusal | a later branch | the fifth round's F1: refused, refused, failed reads `consecutive_failures` 3 and names `failures` (`test_the_failures_arm_counts_refusals_as_it_counts_failures`) |
| **A served flag for a check in flight** | a later branch | the fifth round's F10: a deferral that re-runs, or a check in flight, read as deferred or failing seconds before the worker's own interlock check |
| **Ruling M's precedence, kept by ruling N**: a live side behind by its numbers, or unable to judge, is protected from nothing | accepted (Step 1's rule) | a live generation behind by its numbers beside a candidate one stop short: promoted (`test_a_live_generation_behind_does_not_hold_back_a_candidate_one_stop_short`) |
| **The request figures are estimates with no cap and no spacing** (rulings A and D): the one rule enforced is the usage-limit wait | accepted (rulings A and D) | the third outside review's stress case, 42 in 6 h and 162 in 24 h, the 162nd at 23 h 54 min 39 s (`test_the_outside_reviews_stress_case_through_the_scheduler`) |
| **The monitor and production read two bodies**: production's counts are of its last poll, the run's of its own download, so the line reads production at its strongest and can say what production no longer is | accepted (rulings E and I), weighed in the read before a Redeploy | the fourth outside review's second case: production 5 of 10 behind, then 4 of 10 thirty seconds later, the alarm outlasting its trigger |
| **The quiet WARN where NJ Transit is at odds with itself**: this run's own witness past, or unable to say, beside production's past it, is a WARN and no FAIL | accepted (the standing policy, ruling L 2 (d)) | the witness arm's at-odds row (`test_both_sides_past_a_witness_is_nj_transit_at_odds_with_itself`) |
| **A cold start has no interlock**: it loads whatever NJ Transit serves at that moment | accepted (ruling L: a Redeploy is Ben's recorded decision, the read before it weighed) | the third outside review's P1 sequence through the real worker and a real cold start (`test_a_working_worker_keeps_out_what_a_cold_start_would_load`) |
| **The accepted exception of the standard's item 2**: a publication neither version can tell is bad may be taken up to one period sooner than `main` takes it | accepted (Ben's decision, 2026-12-12) | an evidence check promoting a publication the interlock cannot fault, at once where `main` waits for its timer (A06c's shapes (1) and (2): promoted at +06:05:00 where the timer was due at +12:00:00) |

Choices made where the sixth pass is silent, each named so it can be rejected by name:
- **The vouch's reasons in the rule's own order** (behind, calls at absent stop ids, misses), the monitor's own addition last; where the stop arm and the addition both hold (Hoboken, 36 calls and a witness past), both print, so the line tells a lost station from one under the threshold (calls alone) and from a share of fast pairs (the addition alone); the addition's reason keeps its words. The README's monitor section follows that order, and its second arm's strongest live side leaves no call at an absent stop id either.
- **A second station lost on the same trains** (Secaucus beside Penn) tells calls from trips through the real check, since no trip in the committed capture calls twice at one stop.
- **The review's repair rebuilt on the committed capture:** five scheduled trains cut to their last calls (3, 3, 3, 3 and 2) a minute apart, the live schedule lacking Penn: 8 of 9 pairs fast beside 4 of 5, reached exactly.
- **The exchange's owed measure read from the served boards** (rows at a stop their trip is not scheduled to make), an unjoined row counted among the 12 and not as off.
- **`held_neither` removed**, `held_unjudged_since` not null its one source; `bounded` keeps its check that the hold on record is this content's.
- **`njt_world` resets the MISS and stop runs too**, since a poll in one test left a stop run standing that another test's check read.
- **The README's corrections in its own words** (the deferral "looked for at each decode and every 60 s"; the log's line named), and `held_unjudged_since` described in the Monitoring section's list too, with its bound.
- **The usage-limit test starts from a judged hold then an unjudged one**, so its last assertion reads the new instant.
- **Stop 54 cited as one of the four cases Claude reproduced**, not to a numbered finding of the review.


**The seventh review round** (the sixth pass's commits, at `9ae93e1`; the `adversarial-review` workflow, each finder and verifier in a worktree of its own): 8 confirmed (F3 PLAUSIBLE), none refuted, 5 merged in triage. Each sorted under the standard this PR merges on, and none holds it (**Amended 2026-12-12, Claude's seventh pass on PR #165:** F2 held it, under item 2, and ruling P fixed it; below) (**Amended 2026-12-12, ruling R:** that sorting was Claude's error, and under the standard as ruling R (b) reads it F2 is ruling N's third trade, recorded under item 4: none holds it):
- **F1 (medium), the runbook's words, fixed:** the README's (e) read the checks before the last in the worker's log, but `main` opted only `main`, `feeds`, `bus_static` and `static_data` into INFO, so production never wrote the worker's one INFO line a check; `static_refresh` joins them (one line a check), pinned (`test_production_writes_the_workers_check_lines`).
- **F2 (medium), ruling N's third trade, recorded and left to Claude to sort under item 2:** a judged hold has no bound, so one call at a stop id only the live schedule has holds a candidate as long as the feed makes it, and the runbook's (b) calls a held-back check the refresh working, so its read does not reach it. Its claim that no alarm surfaces it does not hold where the live side's misses reach the code: in its own case (10 missed) the code is named and the witness arm FAILs without vouching, the push sent (`test_ruling_n_vouches_at_0_calls_at_an_absent_stop_id_and_not_at_1`, `test_ruling_l_a_witness_fail_that_does_not_vouch_is_loud`). Under the code (3 or 4 missed) nothing is named, and a candidate better by those misses but one call short stays held, where `main`, with no stop arm, would take it at its timer: neither is clearly better for riders (the trains joined, or the station's calls kept). Pinned as built (`test_a_candidate_better_by_its_misses_but_one_call_short_is_held_as_built`); Known gaps at merge has both rows, the trade's owner corrected. **Closed by ruling P (Claude's seventh pass on PR #165): sorted under item 2 and fixed, not accepted.** The as-built pin is reversed (`test_the_stop_arm_weighs_the_calls_against_the_trains_the_candidate_restores`), and the two rows give way to ruling P's three named points. **Amended 2026-12-12 (ruling R, Claude's eighth pass on PR #165): the sorting under item 2 was Claude's error,** made without measuring what the trains restored change for riders: through the real trains poll and its endpoints, 4 trains restored change no row but for the `identity` mark, which the page does not read, and the call lost at stop 46 is a board row (648 rows, 647). Ruling P is withdrawn, and the case is held again as ruling N's third trade (`test_a_candidate_that_restores_trains_and_leaves_one_call_is_held`); Known gaps at merge has the trade as one row again.
- **F3 (low), a test's reach, fixed:** no live side had calls apart from trips; a live side lacking Penn and Secaucus (42 trips, 73 calls) beside a candidate lacking Secaucus and Hoboken (67) is promoted, and would be held were the live side read by its trips (`test_a_live_side_short_by_more_calls_than_trips_is_read_by_its_calls`).
- **F4 and F5 (low), gaps `main` has too, recorded:** the stop and MISS arms judge only beside a live side that checks train numbers, and a candidate with none is never behind; publications without train numbers are hypothetical for what getGTFS serves, which carries them. Known gaps at merge has each, with its branch and first test.
- **F6 (low), a test's reach, fixed:** nothing pinned that `neither` needs both decodes unable to judge, which ruling O hangs `held_unjudged_since` on; a live side that checks 3 beside a candidate that checks 6 is promoted at once, no hold (`test_a_live_side_that_cannot_judge_beside_a_candidate_that_can_is_no_bounded_hold`).
- **F7 (low), the words, fixed:** `neither_can_judge`'s docstring still counted the bound from the first hold of any kind; it states ruling O's, pinned.
- **F8 (low), a test's reach, fixed:** `njt_world` removed the worker slot with `monkeypatch.delattr`, which records nothing for an absent attribute, so a worker a test assigned stayed on the real `app.state`; the slot is set to None and undone (`_no_refresh_worker`, `test_njt_worlds_worker_slot_is_undone_even_where_it_was_absent`), and the one test that patched it a second time assigns instead.
Each fix has a test and a mutant the test kills (R7-F1 to R7-F8, with R7-F2 reporting the as-built pin).


**Amended 2026-12-12 (Claude's seventh pass on PR #165 at `a9bbba4`): HOLD, on one thing, the seventh review round's F2 sorted under the standard's item 2; one ruling, P, made as new commits on the branch.** Claude's gate at `a9bbba4` (CPython 3.12.3, Linux, two cores): history clean (`b2b4222` and `main` both ancestors, four commits, twelve files, nothing under `frontend/` or `tests/`, no dashes, lock files unchanged); ruff, format and mypy clean; pytest 3395 passed in three full runs, two of them side by side; node 446; both tallies as predicted; CI green on the tip (runs 48950885538 and 48950890411, twelve jobs); 17 of 17 of Claude's mutations on rulings N and O, the vouch, `interlock_counts`, the served instant and the log's opt-in caught. Through the real parse, decode, witnesses and `holds_candidate_back`, rulings N and O confirmed as built: Hoboken renumbered, held; Penn missing from both and Hoboken from the replacement (42 beside 78), held; stop 54 renumbered (0 beside 4), held; Penn restored and Hoboken lost (42 beside 36), promoted, the named trade; 63 and 109 exchanged, promoted, owed. Ruling O replayed through `finish`: a judged hold is not promoted by a check a period later that cannot judge; the period runs from the first such check; a judged hold ends the count; a candidate never judged is promoted at one period, as before. The seventh round's fixes and the sixth pass's fifteen choices accepted, the log's opt-in among them (its one INFO line a check carries the trigger, the outcome and `last_refresh_error`, which `/api/status` already serves: type and shape, and no upstream text). Known gaps at merge read as what the standard's item 4 asks.

The seventh round's F2, reproduced by Claude through the same path: the working schedule with four of the capture's trip ids renamed misses 4 trains and leaves 0 calls at an absent stop id; the replacement misses none and leaves 1 call (stop 46, called at by one trip), and the interlock held it back. The misses start a MISS run and do not meet the code (five, and a tenth of those running); with eight renamed it is the same, 8 of 90 being under the tenth. So a replacement that restores up to 8 of 90 trains was held for one call, with no bound (ruling O) and nothing named, where `main` takes it; and one call the feed kept making at a stop id only the live schedule has would hold every later publication the same way. That is Step 2 doing wrong what `main` does right, so the standard's item 2 held the merge on it. (**Amended 2026-12-12, ruling R: this sorting was Claude's error;** 6.2's record of the eighth pass has the measurement it was made without.)

**Ruling P, the stop arm weighs what the candidate restores** (on the seventh round's F2; Q8 and Q21's amendments of this date). **Withdrawn by ruling R (Claude's eighth pass on PR #165), and kept here as the record.** Why: it weighed a call riders see against trains they do not. A train restored or corrected adds no row and removes none, and a call lost is a board row, so under ruling P Step 2 could take, up to a period sooner than `main`, a publication that costs riders a departure for nothing they see (the eighth review round's F2); its credit counted trip ids alone, so a candidate correcting trains the live side refutes stayed held (F1) and one carrying trip ids under the wrong numbers was credited (F3); and the sorting it answered was Claude's error. Its tests are turned or renamed under ruling R, and its mutants retired (6.2's record of the eighth pass). With the live side in step, as before, the rule holds a candidate back for its calls only where they outnumber the trains it restores, on the one body: the candidate's `absent_stop_calls` less the live side's is greater than the larger of 0 and the live side's `missed` less the candidate's. (a) One rule still, and one expression changed: `interlock_holds_back` has the four counts already, and `holds_candidate_back` hands what it handed; the arms in their order as before (the live side in step; a candidate behind is held; then this arm; then the MISS margin, unchanged). (b) The monitor's answer does not change: beside the strongest live side (0 missed, 0 calls) nothing is restored, so any call is still a download it does not vouch for. (c) Named, so each can be contested: a call and a train are weighed one for one; a candidate that restores no train is still held for one call for as long as the feed makes it, a judged hold having no bound (nothing measured says it is better, and it is no worse for riders than the schedule held; owed to the alarms branch, a judged hold that lasts, named); the MISS arm still holds a candidate that misses three more trains whatever calls it restores (the fourth outside review's first case), accepted. Pinned with literal expectations, through the real check over the committed schedule and capture where the case is a check, each with both sides' counts: the seventh round's F2 promoted where it was held, 4 restored beside 1 call, and so with 8 and with 1 (`test_a_candidate_that_restores_a_train_for_each_call_it_adds_is_promoted`); none restored beside 1 call, held (`test_a_candidate_that_restores_no_train_is_held_by_its_one_call`), and the hold kept as Hoboken's calls thin to one, unchanged; Hoboken lost (36 calls) beside 4 restored, held, 35, held, and 36, promoted (`test_hobokens_36_calls_are_weighed_against_the_trains_the_candidate_restores`); a candidate that misses 2 more and leaves 1 call, held (`test_a_candidate_that_misses_two_more_and_leaves_one_call_is_held`); the trains restored net of the candidate's own misses, the live side missing 4 and the candidate 2 others and stop 54's 4 calls, held (`test_the_trains_restored_are_net_of_the_candidates_own_misses`); Hoboken restored with 3 trains missed, held by the MISS arm (`test_a_candidate_that_restores_hoboken_and_misses_three_more_is_held`); ruling N's cases unchanged (Hoboken, 42 beside 78, stop 54, the trade, the exchange), each missing alike on both sides; the rule's own table (`test_the_stop_arm_weighs_the_calls_against_the_trains_the_candidate_restores`, the seventh round's as-built pin reversed in it; ruling N's table unchanged); one rule, two readers, with ruling P's rows (`test_the_interlocks_rule_over_counts_is_the_one_the_worker_reads`); the monitor's vouch at 0 calls and at 1, unchanged (`test_ruling_n_vouches_at_0_calls_at_an_absent_stop_id_and_not_at_1`), and its question asked beside a live side missing none whatever this run misses (`test_ruling_p_leaves_the_monitors_question_as_it_was`). The README's monitor section says that the worker weighs and why the line's answer is the same (pinned). Known gaps at merge: the two rows the seventh round's F2 added give way to ruling P's three named points, each with its branch and first test.

Mutations, each in its own scratch copy of the tree: 20 on ruling P, all killed. Twelve new (P-revert-N, P-drop-max, P-min, P-restored-swapped, P-gross-restored, P-gross-calls, P-floor-one, P-double, P-half, P-plus-one, P-monitor-restore, P-readme); one for the trains restored net of the candidate's own misses through the real check (P-gross-restored-real), written after the mutation round found that half pinned at the counts alone; and seven of ruling N's, whose line ruling P replaced, retargeted to its line with their intent (S6-N-ge, S6-N-lt, S6-N-drop, S6-N-zero, S6-N-floor, S6-N-margin, S6-N-precedence). One retired: R7-F2, the seventh round's report of the as-built pin, which mutated ruling N toward what ruling P now does, mapped to P-revert-N. The eight of the earlier set that feed the interlock's counts (S2-1b-swap, S6-mon-02, S6-mon-08, S6-N-trips, S6-N-trips-cand, S6-N-verdicts, S6-N-swap, R7-F3) were run again under ruling P and are still killed.

Choices made where the seventh pass is silent, each named so it can be rejected by name:
- **Stop 46 for the one call:** the one stop of the committed capture that a single running trip calls at (2131345), as in Claude's reproduction.
- **The trains a live schedule misses** are the first of the capture's running trip updates, in its order, not ADDED and on the committed schedule (`_first_running`, 86 of them), each renamed in `trips.txt` and `stop_times.txt` (`_trips_renamed`); the F2 family at 1, 4 and 8 and Hoboken at 4, 35 and 36 are parametrized, each asserting whether the live generation was kept.
- **The rule's table carries rows the block did not list:** restored net of the candidate's own misses (4 beside 2: 3 calls held, 2 promoted); calls net of the live side's (42 calls and 4 missed beside 78: held; with 36 missed: promoted); equal calls and 2 more missed, and no call and 2 more missed, each promoted (the larger of 0); Hoboken restored and 3 more missed, held; the precedence, unchanged.
- **The trains restored net of the candidate's own misses, through the real check** (both schedules missing trains, the candidate losing stop 54), a case the block did not list, added for the mutation round's thin spot.
- **Ruling P (c)'s third point through the real check** as Hoboken restored with 3 trains missed; the ruling names it by the fourth outside review's first case, which was the monitor's.
- **The monitor gains a test of ruling P (b)**; its vouch test at 0 and 1 calls is unchanged.
- **The README gains one sentence** in the monitor section's second arm, pinned.
- **Known gaps' owners for ruling P's points:** the first, accepted and revisited with Q8's and Q9's provisional numbers on the served counts; the second, the alarms branch; the third, accepted.
- **Ruling N's record kept in its words**, its third trade and the seventh round's "none holds it" each marked amended at the place; the docstring's trades restated, ruling N's third moved into ruling P's named points.


**The eighth review round** (the seventh pass's commits, at `5190996`; the `adversarial-review` workflow, each finder and verifier in a worktree of its own): 5 confirmed (F5 PLAUSIBLE), none refuted, 3 merged or dropped in triage. All five are on ruling P's one line, and each is sorted under the standard this PR merges on. **Two hold the merge, F1 and F2, each by item 2, and each needs a change to ruling P's own terms, so each is pinned as built through the real check and left for a ruling.** The other three do not hold it by themselves. **Amended 2026-12-12 (ruling R (c), Claude's eighth pass on PR #165): sorted again under the standard as ruling R (b) reads it, none holds the merge.** F1 is ruling N's third trade, owed to the alarms branch (a judged hold that lasts, named); F2 is closed by ruling P's withdrawal; F3 and F5 go with the weighing; F4 is ruling N's second trade as it stood before ruling P widened it. Each finding below is marked with its sorting.
- **F1 (high), holds the merge (item 2), left for a ruling:** the seventh round's F2 with the live side's trains refuted rather than missed. A live schedule that carries the capture's first trip ids under other train numbers refutes them, under the behind rule's share up to 21 of 86; a candidate that corrects them and leaves 1 call (stop 46) is held, since ruling P credits only trip ids the candidate stops missing: a judged hold with no bound and nothing named, where `main`, whose candidate joins as many, takes it. At 22 the live side is behind and the candidate is promoted. It is the sorting the seventh round's F2 received; ruling P's second named point accepts holding a candidate "that restores no train" because "nothing measured says it is better", and here the live side's `number_mismatches` say it (`test_a_candidate_correcting_trains_the_live_side_refutes_is_held_for_a_call_as_built`). **Ruling R (c):** ruling N's third trade, held whatever trains the candidate corrects: at 4 and 21 held, at 22 promoted (`test_a_candidate_correcting_trains_the_live_side_refutes_is_held_for_a_call`).
- **F2 (medium), holds the merge by the standard's words (item 2), left for a ruling:** a train restored is one riders cannot see. Decoded under the committed schedule and under one lacking the capture's first 4 trip ids, the 68 trains and 648 board rows are the same row for row but for the `identity` mark, which the page never reads: an unjoined train takes its own last stop's name (the headsign on 1441 of 1441 trips), the feed's number and route. The call lost is a row: 647 under stop 46 renumbered (`test_a_train_restored_reads_on_every_board_and_the_map_as_it_did_unjoined`). So in the seventh round's F2 case Step 2, on the check the live side's misses start at once, takes up to a period sooner than `main` a publication it can see costs riders a departure, for nothing riders see; with Hoboken and 36 restored, Hoboken's 6 departures. The standard's exception covers taking a publication sooner only where neither version can tell it is bad, and Step 2 counts the call. It is the cost of ruling P's first named point, a call and a train weighed one for one. **Ruling R (c):** closed by ruling P's withdrawal. Its measurement, widened through the real trains poll and endpoints, unjoined and refuted, at 4 trains and at every running train, and beside the page, is the pin of what ruling R rests on (6.2's record of the eighth pass).
- **F3 (medium), does not hold it by itself; the words fixed, the rest with F1's ruling:** `missed` asks only whether the trip id is there, so a candidate carrying the live side's 4 missing trip ids under other trains' numbers is credited with 4 trains restored, which pay for 4 calls at Hackettstown's 54: promoted where ruling N held it (`test_a_refuted_rejoin_counts_as_a_train_restored_as_built`). `main` promotes it too; its timing is F2's. The docstring now says what counts as a train restored (`test_the_rule_says_what_it_counts_as_a_train_restored`). **Ruling R (c):** it goes with the weighing; the case is held again by its 4 calls (`test_the_cases_ruling_p_promoted_are_held_by_one_call_more`), and the words, ruling P's, go with it.
- **F4 (medium), does not hold it by itself; recorded:** the weighing is of the body the check takes, and a promotion is not undone. Hoboken renumbered beside a live side missing 4 is held on the committed capture and promoted on a body whose calls at 63 thin to 4 (`test_a_quiet_body_promotes_what_a_busy_one_holds_as_built`). `main` promotes whatever the hour; ruling N's second trade named only the body with no call, and ruling P widens it unnamed. Known gaps at merge has it. **Ruling R (c):** ruling N's second trade as it stood before ruling P widened it: the body with 4 calls at Hoboken is held again (`test_the_cases_ruling_p_promoted_are_held_by_one_call_more`), and only a body with no call at the lost station passes (Known gaps at merge, that trade's row).
- **F5 (low, PLAUSIBLE), does not hold it by itself; recorded:** one train is counted on both sides. The live schedule lacking 2131345's trip id, the one train calling at 46, beside a candidate that carries it and lacks 46: 1 beside 1, promoted where ruling N held it (`test_the_train_restored_can_be_the_one_whose_call_is_lost_as_built`). Its second half, read against `served_stops` (a generation serves only the stops a scheduled trip calls at): a stop only a dropped trip serves is absent from the live generation, so the live side's calls there are departures the candidate restores, a credit riders see, and the train is credited again, F2's question. Known gaps at merge has it. **Ruling R (c):** it goes with the weighing; the case is held again by its 1 call (`test_the_cases_ruling_p_promoted_are_held_by_one_call_more`).
- **Dropped in triage, its words fixed anyway:** `test_a_candidate_that_misses_two_more_and_leaves_one_call_is_held` credited its hold to the larger of 0, which it holds without; its docstring says so, and the rule's table pins the larger of 0.

**The options for the ruling, measured where they could be.** (a) Count a train restored by correct joins, `missed` and `number_mismatches` together (the larger of 0 and the live side's misses and mismatches less the candidate's), `interlock_holds_back` already having the four counts: it closes F1 and F3, and over `test_static_generation.py`, `test_static_refresh_evidence.py`, `test_contract_monitor.py` and `test_njt_refresh_evidence.py` it changes only F1's and F3's as-built pins (3 of 1,080 tests), the monitor's answer unchanged; but it widens the credit F2 finds riders do not see. (b) Keep ruling P's first point, F2's measured cost and its timing outside the exception accepted and named. (c) Weigh what riders see: the stop arm back to calls alone (ruling N), and a hold it decides beside a candidate that restores or corrects trains bounded by one period from its first such hold, as ruling O bounds a hold no decode could judge, so that Step 2 keeps the departure for at most a period and then takes what `main` takes; a candidate that restores nothing stays held for its calls, as ruling P's second point has it. Mutants, each reported by its pin: R8-F1F3 (option (a)), R8-F2 (an unjoined train not named by its own last stop), R8-F3-words, R8-F4F5 (ruling N's comparison): 4 of 4 killed. **Ruling R withdrew ruling P,** the stop arm ruling N's comparison again and a judged hold without a bound, as option (b)'s first point and option (c)'s bound are not; 6.2's record of the eighth pass.


**Amended 2026-12-12 (Claude's eighth pass on PR #165 at `bc1095f`): HOLD, on one thing, ruling P; one ruling, R, which withdraws it, made as new commits on the branch.** Claude's gate at `bc1095f` (CPython 3.12.3, Linux, two cores): history clean (`a9bbba4` and `main` both ancestors, four commits, eight files, nothing under `frontend/` or `tests/`, no dashes, lock files unchanged); ruff, format and mypy clean; pytest 3414 passed in three full runs; node 446; both tallies as predicted; CI green on the tip (runs 48963717286 and 48963722111, twelve jobs); the PR open and mergeable. Ruling P built as ruled; Claude ran no mutations of its own on its line, since the line is withdrawn.

The eighth round's F1 and F2, reproduced by Claude through the real parse, decode, witnesses and rule, the replacement in each row joining all, missing none and leaving 1 call at stop 46: the live side missing 4, or 8, `bc1095f` promotes, ruling N's comparison holds, `main` promotes; the live side refuting 4, or 21, of 86, `bc1095f` holds, ruling N's holds, `main` promotes; refuting 22 (behind), all three promote; the live side in step, missing none, `bc1095f` holds, ruling N's holds, `main` promotes. What the trains poll would serve (the decode, `read_witnesses`, `withhold_names`), set beside the committed schedule's 68 trains and 648 board rows: 4 trains unjoined, or 4 refuted, no row gone or new and none changed but for the `identity` mark (21 rows carry it); every running train unjoined (86), no row gone or new, and 72 rows of 7 trains changed in headsign alone, the 6 the stop witness marks reading their line and number ("Gladstone" reads "Gladstone Branch 0435") and one its own last stop ("Raritan" reads "High Bridge"); stop 46 renumbered, 647 rows. So a train restored or corrected adds no row and removes none, and a call lost is a board row. The eighth round's F2 is right, and it reaches further than ruling P: the seventh pass sorted the seventh round's F2 under item 2 without that measurement, and the sorting was wrong. A hold for a call, beside a candidate that restores or corrects trains, keeps riders a row `main` would drop.

**Ruling R: ruling P is withdrawn, and the stop arm is ruling N's comparison again** (on the eighth round's F1 and F2; Q8, Q21 and 4.6's amendments of this date). (a) `interlock_holds_back`: with the live side in step, the candidate is held where `candidate_absent_calls` is greater than `live_absent_calls`; the order of the arms, the MISS margin, `interlock_counts` and the monitor's question are as they were at `a9bbba4`. (b) The standard, read with its item 3 (Ben's decision, 2026-12-12, recorded beside the standard): a hold the interlock makes because the candidate measures worse than the live schedule by its train numbers, by its missing trips or by its calls at absent stop ids is item 3 working, whatever another measure says for the candidate and though `main` would take it; each such case is recorded under item 4, and none holds the merge. (c) Sorted under it: the seventh round's F2 and the eighth's F1 are ruling N's third trade (one call at a stop id only the live schedule has holds a candidate back for as long as the feed makes it, whatever trains the candidate restores or corrects; a judged hold has no bound, as `main`'s own judged holds have none), owed to the alarms branch (a judged hold that lasts, named); the eighth's F2 is closed by the withdrawal; F3 and F5 go with the weighing; F4 is ruling N's second trade as it stood before ruling P widened it. (d) Named, so each can be contested: the rule holds on any one measure and weighs none against another; the MISS arm holds a candidate that misses three more trains whatever calls it restores (the fourth outside review's first case), where riders could go without rows at a stop only the candidate has; and what a train restored or corrected changes for a rider is the destination's words on some rows (72 of 648 with every train unjoined), and no row.

As built: `interlock_holds_back`'s code is `a9bbba4`'s, line for line; its docstring and `holds_candidate_back`'s lose ruling P's weighing and name ruling R's trades and the measurement it rests on; the monitor's two docstrings, the README's sentence, `test_runbook`'s pin of it and `test_contract_monitor.py` are `a9bbba4`'s again. Pinned with literal expectations, through the real check over the committed schedule and capture where the case is a check, each with both sides' counts: the seventh round's F2 family, 1, 4 and 8 restored beside 1 call, held (`test_a_candidate_that_restores_trains_and_leaves_one_call_is_held`); the eighth's F1 family, 4 and 21 refuted and corrected beside 1 call, held, and 22 promoted (`test_a_candidate_correcting_trains_the_live_side_refutes_is_held_for_a_call`); Hoboken lost beside 4, 35 and 36 restored, held each (`test_hobokens_36_calls_hold_a_candidate_whatever_trains_it_restores`); none restored beside 1 call, held (`test_a_candidate_that_restores_no_train_is_held_by_its_one_call`); Hoboken restored and 3 more missed, held (`test_a_candidate_that_restores_hoboken_and_misses_three_more_is_held`); a candidate that misses 2 more and leaves 1 call, held (`test_a_candidate_that_misses_two_more_and_leaves_one_call_is_held`); the cases ruling P promoted, held again: the eighth round's F3, F4 and F5 (`test_the_cases_ruling_p_promoted_are_held_by_one_call_more`); ruling N's cases unchanged (Hoboken, 42 beside 78, stop 54, the trade, the exchange); the rule's table at ruling N's comparison, with ruling R's rows (`test_the_stop_arm_holds_one_call_more_whatever_trains_the_candidate_restores_or_corrects`; ruling N's own table, `test_the_stop_arm_compares_the_calls_each_side_leaves_at_absent_stop_ids`, as at `a9bbba4`); one rule, two readers, with ruling R's rows (`test_the_interlocks_rule_over_counts_is_the_one_the_worker_reads`); the docstring's trade and measurement (`test_the_rule_says_a_call_holds_whatever_trains_the_candidate_restores_or_corrects`); the monitor's vouch at 0 calls and at 1, unchanged (`test_ruling_n_vouches_at_0_calls_at_an_absent_stop_id_and_not_at_1`). The records above keep the test names they were written with; under ruling R, `test_a_candidate_that_restores_a_train_for_each_call_it_adds_is_promoted` and the seventh round's `test_a_candidate_better_by_its_misses_but_one_call_short_is_held_as_built` are `test_a_candidate_that_restores_trains_and_leaves_one_call_is_held`; `test_hobokens_36_calls_are_weighed_against_the_trains_the_candidate_restores` is `test_hobokens_36_calls_hold_a_candidate_whatever_trains_it_restores`; `test_the_stop_arm_weighs_the_calls_against_the_trains_the_candidate_restores` is `test_the_stop_arm_holds_one_call_more_whatever_trains_the_candidate_restores_or_corrects`; `test_a_candidate_correcting_trains_the_live_side_refutes_is_held_for_a_call_as_built` is `test_a_candidate_correcting_trains_the_live_side_refutes_is_held_for_a_call`; `test_the_rule_says_what_it_counts_as_a_train_restored` is `test_the_rule_says_a_call_holds_whatever_trains_the_candidate_restores_or_corrects`; `test_a_refuted_rejoin_counts_as_a_train_restored_as_built`, `test_a_quiet_body_promotes_what_a_busy_one_holds_as_built` and `test_the_train_restored_can_be_the_one_whose_call_is_lost_as_built` are cases of `test_the_cases_ruling_p_promoted_are_held_by_one_call_more`; `test_the_trains_restored_are_net_of_the_candidates_own_misses` is gone, ruling P having held its case too (the ninth review round's F3), and ruling N's stop 54 case is its pin; `test_a_train_restored_reads_on_every_board_and_the_map_as_it_did_unjoined` is widened into the four tests below; and `test_ruling_p_leaves_the_monitors_question_as_it_was` is gone with ruling P.

**The measurement, widened, as the pin of what ruling R rests on,** measured again by Claude's eighth pass and not copied. Through the real trains poll (`pollers._refresh_njt`: the decode, `read_witnesses`, `withhold_names`) and the real endpoints (`/api/njt-trains`, and `/api/njt-arrivals` for every board the poll wrote rows for), under the committed schedule riders are served 68 trains and 648 rows on 164 boards, the capture's 3 ADDED trains marked unjoined (3 map rows, 14 board rows). 4 trains unjoined, or refuted, leave every row as it was, in its place, but for the mark, which the 4 carry on 4 map rows and 21 board rows (`test_four_trains_restored_or_corrected_change_no_row_riders_see`). Every running train the schedule carries (86) unjoined, or refuted, leaves no row gone, new or moved, and changes 7 trains in headsign alone, on 7 map rows and 72 board rows: the 6 the stop witness marks, which make the capture's 8 fast pairs, read their line and number, and 2134083 reads "High Bridge" for "Raritan" (`test_every_train_unjoined_or_refuted_changes_seven_headsigns_and_no_row`). Stop 46 renumbered serves 647 rows on 163 boards, the one row at 46 (2131345's call) gone and every other row and the map as before (`test_a_call_lost_is_a_board_row`). And no source the page loads names the mark, and no line of its code holds the word `identity` but the two that name an alert's identity (`test_the_page_reads_no_rows_identity_mark`, each ordinary read of a field found by `test_every_ordinary_read_of_the_mark_is_found_wherever_the_page_sits`, as the ninth review round's F1 and F2 widened it), so a page that showed a train restored as unconfirmed fails the measurement.

Mutations, each in its own scratch copy of the tree: **282 of 282 live mutants killed** at `8d634e9` (commit 40), of 369 written; 87 retired, 14 by rulings E to I, 47 by ruling L, 10 by ruling N and 16 by ruling R. Ruling R retires ruling P's thirteen (P-revert-N, P-drop-max, P-min, P-restored-swapped, P-gross-restored, P-gross-calls, P-floor-one, P-double, P-half, P-plus-one, P-monitor-restore, P-readme, P-gross-restored-real) and the eighth round's R8-F1F3, R8-F3-words and R8-F4F5, each on ruling P's line or words, which are gone. Ruling N's seven are back on its line as the sixth pass wrote them (S6-N-ge, S6-N-lt, S6-N-drop, S6-N-zero, S6-N-floor, S6-N-margin, S6-N-precedence), each killed by `test_static_refresh_evidence.py` and `test_static_generation.py`, and all but the precedence by `test_contract_monitor.py` too. R7-F2 is back from retirement (a candidate better by its misses passes the stop arm, the seventh round's own mutant), and two more report the weighing by another road: R-restore-P (ruling P's expression on ruling N's line) and R-credit-corrections (the eighth round's option (a)), each killed by the rule's table and the F2 family. For the widened measurement, each killed by the one test named for it: R-unjoined (every unjoined row reads its line and number, marked or not: the four trains' test, unjoined), R-refuted (the same for every refuted row: the four trains' test, refuted), R-every (no name withheld: the test at every running train), R-api (the endpoints add " (unconfirmed)" to a marked row's headsign: the four trains' test), R-page (the page labels a marked row unconfirmed, reading `r.identity`) and R-page-values (the page destructures the mark and names "refuted"), both by the page's test; and R8-F2, retargeted (an unjoined train not named by its own last stop: the four trains' test and the test at every running train).

Choices made where the eighth pass is silent, each named so it can be rejected by name:
- **The measurement goes through the real poll and the real endpoints,** a step past the functions the ruling names (`pollers._refresh_njt` and `/api/njt-trains`, `/api/njt-arrivals`), so a change at the endpoints that showed a marked row more fails it too; the figures are the same at each layer.
- **The page half of the measurement reads the page's sources**, and does not run the page: as the ninth review round's F1 and F2 left it, every line of the page's code holding the word `identity` must be one of the two that name an alert's identity, and the page's 12 known sources must be among those scanned, so a moved page fails loudly.
- **Ruling P's tests turned, not deleted, where ruling R lists the case** (the F2 family, Hoboken at 4, 35 and 36, the F1 family), renamed for what they now pin; the eighth round's F3, F4 and F5 pins become one parametrized test that each is held again, rather than going (the trains restored net of the candidate's own misses went at the ninth review round's F3, ruling P having held it too).
- **Ruling P's word pin goes, and ruling R's words are pinned** in its place (the trade's sentence and the measurement's figures in `interlock_holds_back`'s docstring), since Known gaps at merge repeats the trade's words.
- **The rule's table keeps rows the block did not list,** each read at ruling N's comparison: restored net of the candidate's misses (2 calls beside 4 restored and 2 missed, held), Penn short with 36 missed beside 78 calls (held), equal calls and 2 more missed (promoted), no call and 2 more missed (promoted), and the live side unable to judge (promoted).
- **`test_contract_monitor.py` is `a9bbba4`'s again,** ruling P (b)'s test going with ruling P, since the monitor's question never changed; its vouch test at 0 and 1 calls is the pin.
- **The docstring's code line is `a9bbba4`'s with no comment on it;** the why is in the docstring.
- **Known gaps at merge has no row for ruling R (d)'s first and third points** (the rule weighs no measure against another; a train restored changes some rows' words and no row): the first is ruling N's third trade's row, and the third is the measurement, pinned. The F4 row gives way to a clause in ruling N's second trade's row.
- **R7-F2 brought back from retirement,** its edit as the seventh round wrote it on ruling N's line, since ruling R's tests are the ones it reports.


**The ninth review round** (the eighth pass's commits 40 and 41, at `e07df48`; the `adversarial-review` workflow, five finders and two verifiers, each agent in a worktree of its own): 6 confirmed (F5 PLAUSIBLE, and reproduced), none refuted, 10 merged into them in triage. Each is sorted under the standard as ruling R (b) reads it, and **none holds the merge**: three are a test's reach or words, two the reach of the words ruling R rests on, and one a gap Known gaps at merge left out. Each was fixed or recorded in commit 42, each fix with a test and a mutant the test kills (R9-*).
- **F1 (medium), a test's reach, fixed:** the page check caught a mark read as a property, by its bracketed quoted name, destructured where `=` or `)` followed, or by its values. It missed every presence test (`"identity" in row`, `Object.hasOwn`, `hasOwnProperty`), and a presence test is all a page needs, since a clean join carries no mark. It also missed a binding destructured in a for-of, among parameters, nested or in an array, and a key held in a constant. Now every line of the page's code, comments aside, that holds the word `identity` must be one of the two in `describeIdentity` that name an alert's identity; the mark's key quoted anywhere, read as a property, or its values quoted, is a read too. Fifteen forms are each found, the word in a comment is not a read, and a vendored library or a test under the page is left out (`test_every_ordinary_read_of_the_mark_is_found_wherever_the_page_sits`; R9-F1-in, R9-F1-hasown, R9-F1-forof, R9-F1-param, each a read added to `njtRowLabel`). What it still cannot see: a page that renders every field of a row whatever its name, or builds the key from pieces; and no test runs the page.
- **F2 (low), a test's reach, fixed:** the scan left out vendored libraries by the absolute path, so a checkout inside a directory named vendor scanned nothing; it read no module scripts; and it counted the sources exactly, so an untracked file under the page failed it on one machine and not on CI. It now leaves out by the place under the page, reads `.mjs` and `.cjs`, and asks only that the page's 12 known sources be among those scanned (R9-F2-vendor, R9-F2-mjs).
- **F3 (low), a test's words, fixed:** the fourth case of `test_the_cases_ruling_p_promoted_are_held_by_one_call_more`, the trains restored net of the candidate's own misses, was held by ruling P too (4 calls beside 2 restored), so it could not tell ruling R from ruling P, and the eighth pass's record said it could. It goes, ruling N's stop 54 case being its pin; each of the three left fails under ruling P's expression (R9-F3, run against each case). The eighth pass's record is corrected in place, its sentence and its choice.
- **F4 (low), the reach of ruling R's words, pinned as built and recorded under item 4:** a clean join takes the schedule's route where its trip update names none, and an unjoined or refuted one has only the trip update's (`_identity`). On the committed capture every scheduled trip update names its route, so the measurement could not show this. With 2131408's route cleared (route 6, the Main Line, to Port Jervis), a schedule lacking its trip id serves its map row and its 2 board rows (at 118 and 130) with no route, where the committed schedule serves "6", the headsigns alike (`test_a_train_restored_whose_trip_update_names_no_route_takes_its_line_back`; R9-F4). A candidate that restores such a train and leaves a call is held all the same, so riders keep those rows without their line where `main` would draw it. By ruling R (b) that is item 3 working and is recorded under item 4, in ruling N's third trade's row; the docstring says it.
- **F5 (low, PLAUSIBLE, reproduced), the reach of ruling R's words, pinned:** a generation serves only the stops some scheduled trip calls at (`njt_static.served_stops`), so a live schedule lacking all 4 trips that call at Hackettstown's 54 serves riders no board there and cannot place 2133226: 67 trains and 645 rows on 163 boards. A candidate restoring the 4 trains brings the board, its rows and the train back. There a train restored is rows riders gain, but their calls at 54 are the live side's calls at a stop id it lacks (4 beside 0), so the arm counts them and promotes the candidate (`test_a_stop_only_trains_the_live_side_lacks_serve_comes_back_with_them`; R9-F5). The words only: the docstring, Q21's amendment and the standard's record of ruling R (b) name it.
- **F6 (medium), a gap Known gaps at merge left out, recorded under item 4:** ruling N's third trade's row said only the quiet case. Where the live side's misses reach the code (five, and a tenth of those running), the hold is loud: `njt-schedule-behind` is named, and `production:njt-schedule` FAILs without vouching on every run while the trains make the call, which the operator cannot clear (the runbook's (e)). Every hold is published as "the trains are not on this publication yet", here though the candidate carries 9 trains more, and nothing names the stop id. The row has the loud case again, as it stood at `a9bbba4`, with the published words and the unnamed stop id, owed to the alarms branch (a judged hold that lasts, named, with its arm and its stop id); its first test is 9 restored beside 1 call, held (`test_a_candidate_restoring_trains_past_the_code_is_held_as_trains_not_on_it`; R9-F6). It does not hold the merge: the hold is item 3 working, by ruling R (b), and the rest is an alarm's words.

Mutations, the full set again at `3d624ab` (commit 42), each in its own scratch copy of the tree: **293 of 293 live mutants killed**, of 380 written; 87 retired, as above. The eleven new are the round's (R9-F1-in, R9-F1-hasown, R9-F1-forof, R9-F1-param, R9-F2-vendor, R9-F2-mjs, R9-F3, R9-F4, R9-F5, R9-F6, and R9-words for the docstring's sentence on the two places the measurement reaches no further).

Choices made where the round is silent, each named so it can be rejected by name:
- **The page check pins the word in code to two lines,** rather than listing the ways a read can look: any new line of code holding `identity` fails it, an alert's included, which is its cost; a comment does not.
- **F4 recorded in ruling N's third trade's row,** as what riders go without while the hold lasts, rather than in a row of its own.
- **F5 recorded in words alone,** with no row in Known gaps at merge, since the rule promotes the case.
- **F6's published words left as built,** "the trains are not on this publication yet" for every hold: naming the arm and the stop id is the alarms branch's, with the row's other half.
- **The eighth pass's record corrected in place for F3,** its sentence on the cases ruling P promoted and its choice, since both were written in this pass; this record says so.

### 6.3 Step 3: the page's stamp and reload

**What it builds.** 4.4's stamps where a generation or a committed file stands behind them,
which before Step 4 are `/api/njt-stops`, `/api/njt-routes` and `/api/airtrain`, the NJ Transit
envelope and its arrivals board; for those three endpoints the `?g=` rule, and for the arrivals
board 4.4's answer to a `g` other than its rows' generation, stale rather than joined (3.7; 5.1
item 33); and 4.7's page: refetch on a changed stamp, registries replaced, joins made only within
one stamp, arrivals requests carrying their table's stamp, silently (Q7); and NJ Transit's stamp on
`AlertFeed` (Q24) (Amended 2026-11-28, Q7 and Q24), its alerts joined to stations only while the page's stamp
matches (4.4, 4.7), the other systems' in Step 4.

**What waits for Step 4.** The other nine static endpoints (`/api/subway-stops`,
`/api/subway-routes`, `/api/railroad-stops`, `/api/railroad-routes`, `/api/path-stops`,
`/api/path-routes`, `/api/ferry-stops`, `/api/ferry-routes` and `/api/bus-route/{route_id}`) and
the subway, railroad, PATH and ferry envelopes and boards gain their stamps in Step 4, with the
generations whose `content` they carry (6.1 builds NJ Transit's alone). Until then 4.7's page,
built here for every archive, treats an archive its envelope names no stamp for as unchanged.

**Deploys:** yes (`/frontend/**` and `/backend/**` are watched).

**Acceptance, in the auditors' terms.** A06's
*"ensure browsers discover changed static generations"*
(ledger:267); and F07's *"Let clients detect changed static
versions and update their registries safely"* (audit-2026-09-05.md:216), here for NJ Transit's,
the one generation a refresh swaps at this step. F06's last clause, *"its stations/routes appear in an
already-open browser without a manual reload"* (audit-2026-09-05.md:206), needs a component
that recovers without a deployment, which Step 4 builds, so it is accepted there (6.4).
Concretely, in the A06 witness's world: after the backend swaps NJ Transit's generation, the
open page makes one request per NJ Transit static loader and none for the others, draws every
changed coordinate where today it draws 0, leaves no line of the replaced payload drawn, and
holds no entry for an id the new generation lacks.

**Witness.** `docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs`, rewritten to pin the
repair: the production page in `node:vm` as today, the fixtures carrying the stamp, the backend
swapping one archive's generation at 20 minutes and again at 13 h 30 min of its 25 simulated
hours (2.5.4; Amended 2026-12-14, Claude's pass on PR #168: the timeline as built, 6.3's
choice 8, where this sentence first said "at t = 360 s", the old record's restart into a
changed publication, which the rewritten witness keeps between 60 and 360 s), the open page kept through both swaps, a second page loaded once within the hour of the
open page's boot and after the first swap, its requests and what it draws before its first poll
printed apart from the open page's, and an HTTP cache both pages share, modelled by URL under each
response's `Cache-Control` and `ETag`. It prints, per loader, the static requests after the swap, the v2
coordinates drawn, the v1 coordinates still drawn after the swap, the stale `njtStopCoords` entries, the duplicate registry entries, the trains glided under an envelope whose stamp the page did not yet hold, the arrivals requests sent without `?g=`, the NJ Transit alerts joined to a station while the page's stamp for NJ Transit differed from `AlertFeed`'s (Amended 2026-11-28, Q24), and its
old record's BEFORE line. `frontend/helpers.test.js` gains the stamp comparison as a pure
function.

**Mutations:**

1. The page ignoring the envelope's stamp: the open page draws 0 v2 coordinates, today's finding.
2. The bare URL served `public, max-age=3600` as today (`backend/cache.py:373` left as it is):
   the second page draws the old generation's coordinates from the modelled cache until its
   first poll names the new stamp, where under `no-cache` it revalidates and draws the new at once.
3. `njtStopCoords` refilled without being cleared: a gone id keeps its coordinates.
4. The registry appended to, as `frontend/systems/shared.js:2816` does: duplicate stations.
5. Every archive refetched on any change: requests for archives whose stamp did not change.
6. The comparison made only until the first refetch: the open page never sees the second swap.
7. The glide joining across stamps: a train under an envelope whose stamp the page does not yet hold glides toward a coordinate of the old generation.
8. Arrivals URLs built without `?g=`: the witness counts them, and an id the new generation gave another station is answered under that station's names, not as stale.
9. A route layer not cleared before the redraw: v1 coordinates stay drawn after the swap, where the answer is 0.
10. NJ Transit's alerts joined whatever the stamps: the witness counts alerts joined to a station while the page's stamp for NJ Transit differs from `AlertFeed`'s, where the answer is 0 (Amended 2026-11-28, Q24).

**Watch.** Its deployment record to `success`; two scheduled runs, first attempts, by run
number; and read-only GETs of `/api/njt-stops`, `/api/njt-routes` and `/api/airtrain`, whose
stamp headers match the prefix of `static_archives.njt.generation.content` and the committed
AirTrain file's sha256 (`data/airtrain_jfk.json`, 4.4).

**Amended 2026-12-13 (`claude/release2-step3-page-stamp-reload`, deploys on its merge): built, as Open at the build items 17 to 31 rule it.** Forked from `main` at `fa45da7`. The record, in 6.2's form.

#### What was built

**The backend.**

- `backend/static_shared.py`: `stamp`, the one function that makes a stamp (item 17).
- `backend/cache.py`: `serve_stamped_static`, the two URLs' rule for the stamped endpoints (items 19, 20 and 30). It serializes the body once per generation through the route's own response field, so the bytes are the ones FastAPI sent before. It also makes the strong ETag, compares `If-None-Match` weakly (`etag_matches`) and answers a bodiless 304. `generation_stamp` and `log_stamp_fault_once` hold the fault rule. `_static_endpoint_ready` is unchanged for its ten callers.
- `backend/routes/njt.py`: `/api/njt-stops` and `/api/njt-routes` are stamped. `/api/njt-trains` and `/api/njt-arrivals/{stop_id}` carry `static_generations`. The board answers its stale `g` (item 23) with a fixed sentence: "This board's stop id is from an NJ Transit schedule other than the one the server's departures were decoded under." (First built as "... the server no longer serves its departures under.", which is false where the page's tables are newer than the rows; the review round's F11.)
- `backend/routes/airtrain.py`, `backend/airtrain_static.py`, `backend/main.py`: AirTrain's stamp, the sha256 of the bytes read at startup.
- `backend/routes/status.py`: `AlertFeed`'s `static_generations` (item 22).
- `backend/models.py`: the field on `NjtFeed`, `NjtStationArrivals` and `AlertFeed`. A null is left off the wire.

**The page.**

- `frontend/helpers.js`: the header's parse, each loader's table of stamps, the decision of items 25 and 26, the join checks of item 24 and the same-station rule of item 28.
- `frontend/systems/shared.js`: the refetch (`reloadStaticIfBehind`), the undo-logged swap (`swapStatic`) and the station replacement (`replaceStations`). The replacement moves an open popup or closes it by its own close. A 409 on a popup's board keeps the board as it was.
- `frontend/systems/njt.js`, `railroad.js`, `subway.js`, `path.js`, `ferry.js`: each loader is split into a load and a build, and every join reads through the check.
- `frontend/systems/airtrain.js`: keeps its stamp.
- `frontend/map.js`: notes each envelope's stamps.
- `frontend/stations.js`: moves the panel's station and rebuilds its rows under focus. It gates NJ Transit's station alerts while the stamps differ, and says nothing.

**The tests.**

- `backend/tests/test_static_stamp.py`: 95 tests, its literals captured at `fa45da7`.
- Updates to `test_api.py`, `test_airtrain.py` and `test_models.py`, the field-set locks updated rather than relaxed.
- `frontend/helpers.test.js`: 8 tests.
- `tests/e2e/reload.spec.js`: R1 for each of the six systems with a live envelope, and R2a to R2m.
- `tests/e2e/a11y.spec.js` A1r, with `tests/e2e/mock.js` naming stamps.
- `tests/contract/reload.contract.spec.js` C7a, with the simulator's `renumbered` publication and the browser tier's refresh timer compressed to 6 s.
- The A06 frontend witness, rewritten.

**At the review round (the review fixes commit).** Each fix with its test and the mutant it kills (below).

- `frontend/systems/njt.js`: the glide joins the stops table alone, and its slice along the track joins both NJ Transit tables (F2; choice 13). `reload.spec.js` R2o.
- `frontend/systems/shared.js`: an attempt abandoned before the tables took any answer leaves its stamp to be asked again (F3; choice 14). `reload.spec.js` R2p. And R2q, a step of a swap that throws, undone (F9).
- `backend/routes/njt.py`: the 409's sentence, true whichever side is newer (F11).
- `frontend/systems/subway.js`: the loader-contract comment no longer says a loader is never called again (F10).
- Tests for reaches the round found short: `reload.spec.js` R2n, a fresh open's 409 on either surface (F4); `test_the_stamped_answer_validates_against_the_routes_model_as_fastapi_does` (F6); the lifespan smoke test asking `/api/airtrain` (F7); two same-station cases in `helpers.test.js` (F8).

#### The gates, at the fork point and on each commit

Every tier was run locally under `CI=1`, each port killed by port first.

| Gate | `fa45da7` | `6442471` (backend) | `3d29625` (page) | `3c455a0` (contract) | `2a15b44` (documents) | the review fixes commit |
| --- | --- | --- | --- | --- | --- | --- |
| ruff, ruff format, contract lint, mypy (31 files) | clean | clean | clean | clean | clean | clean |
| pytest | 3434 passed, 1 skipped | 3531 passed, 1 skipped | 3531 passed, 1 skipped | 3531 passed, 1 skipped | 3531 passed, 1 skipped | 3532 passed, 1 skipped |
| node | 446 | 446 | 454 | 454 | 454 | 454 |
| 2026-09-05 harness | `15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED` | the same | the same | the same | the same | the same |
| 2026-10-12 harness | `13 passed: 6 VERIFIED, 0 PARTLY, 0 REFUTED, 7 FIXED` | the same | `13 passed: 5 VERIFIED, 1 PARTLY, 0 REFUTED, 7 FIXED` | the same as `3d29625` | the same as `3d29625` | the same as `3d29625` |
| A06 frontend witness alone | exit 0, VERIFIED | exit 0, VERIFIED | exit 0, PARTLY | exit 0, PARTLY | exit 0, PARTLY | exit 0, PARTLY |
| e2e | 385 passed | 385 passed | 405 passed | 405 passed | 405 passed | 409 passed (R2n to R2q added) |
| contract API | 45 passed, 2 failed | 45 passed, 2 failed | 46 passed, 1 failed | 46 passed, 1 failed | 45 passed, 2 failed | 45 passed, 2 failed |
| contract e2e | 5 passed | 5 passed | 5 passed | 6 passed (C7a added) | 6 passed | 6 passed, on its second run (below) |

The contract API tier's failures are the known local ones, which fail at `fa45da7` too and vary from run to run:

- `test_njt_publication_without_shapes_is_promoted_cold_and_refused_over_lines`, on every run.
- `test_most_subway_groups_down_reaches_healthz`, at the fork and on the documents commit.
- `test_damaged_njt_geometry_degrades_on_a_cold_start_and_is_refused_over_lines`, at `6442471`, `3c455a0` and the review fixes commit.

Commit `3d29625`'s gate ran with 401 e2e tests. R2j to R2m were then added and the whole e2e tier was run again on the committed tree: 405 passed.

On the review fixes commit the contract browser tier's first run failed C7a, and not in the reload: the page's first load took 120.2 s of the test's 150 s, its load event held by map tiles from `tile.openstreetmap.org` that hung for 60 to 120 s each (the trace's network log), and the time ran out while the spec restored the publication; the swap took 7.9 s and the page followed in 7.0 s. The tiles answered in 0.07 s a minute later, and the tier was run again on the same tree: 6 passed.

#### The witness's two runs

- **Red.** The rewritten script, as committed, run over `fa45da7`'s application code in a scratch copy, the probe reading `fa45da7`'s backend: exit 1, 28 checks failed and 15 passed. Every failure is one the step moves:
  - one request per NJ Transit loader at each swap;
  - each page's v2 and v3 drawn, and nothing of a replaced table still drawn;
  - no `njtStopCoords` entry or registry entry for an id the generation lacks (measured `["112","12"]`);
  - the panel's station following New York Penn to its new id (measured `NJT|109`);
  - trains glided across stamps (measured 14604) and alerts joined across stamps (measured 14752);
  - boards asked without `?g=` (650 of 650) and boards answered under another station's name (484);
  - the second page drawing the cached v1 (0 v2 and 3 v1 station latitudes);
  - the second page asking nothing while the rows trailed its tables.

  Every check of the world held: the scripts ran, no error, every request classified, the backend's policy read from the real app, each loader retrying through three refusals, v1 reaching the map, and the nine other loaders unchanged.
- **Green.** The same script at `3d29625`: exit 0, 43 of 43, "DISPOSITION: PARTLY  NJ Transit's 2 loaders followed both swaps of its generation in an open page, 1 request each per stamp at the stamped URL, drawing every changed coordinate and none of a replaced table; a page loaded within the hour revalidated and drew the new table; nothing joined across stamps. The other 9 loaders: no stamp named, unchanged by rule until Step 4. Page 1 polled /api/subways 6001 times and came back 13 times." Its BEFORE line is its old record's, verbatim. In the tip's run, 653 boards were asked, 35 of them answered 409 and none printed.

#### The mutations

Each mutant was run at `3c455a0` in a scratch worktree of its own, never in the live tree. The runner was kept outside the repository and outside any directory a review agent is given. Every one of the 24 is killed. A pytest killer runs with `-x`, so the test named is the first to fail.

| # | Mutant | Killed by |
| --- | --- | --- |
| 1 | The page ignoring the envelope's stamp (`map.js`'s `noteLiveStamps` removed) | the witness (trains glided across stamps; no request at either swap); `reload.spec.js` R1 for all six systems, R2c, R2d, R2e, R2i, R2j, R2k. C7a survives it: the open board's 409 names the new stamp and starts the same reload (item 25) |
| 2 | The bare URL served `public, max-age=3600` as today | `test_the_twelve_static_endpoints_answer_as_listed`; the witness (the second page draws the cached v1 before its first poll) |
| 3 | `njtStopCoords` refilled without being cleared | the witness (an entry for an id the generation lacks, at both swaps). `reload.spec.js` survives: it reads what is drawn, not the map |
| 4 | The registry appended to | the witness (duplicate entries, and entries for gone ids); R1 for all six, R2a, R2c, R2d, R2e, R2j, R2k |
| 5 | Every archive refetched on any change: any named stamp differing from any table's | `helpers.test.js` (items 25 and 26, and the railroad's two archives); R1 for all six. The witness survives: no other archive is named in its world. A first, weaker spelling (the "current" check removed, so a loader asks once more for the stamp it holds) is killed by `helpers.test.js` alone |
| 6 | The comparison made only until the first refetch | the witness (no request at the second swap; v3 not drawn) |
| 7 | The glide joining across stamps | the witness (trains glided across stamps); R2i |
| 8 | Arrivals URLs built without `?g=` | `helpers.test.js` (the railroad's two archives); the witness; R1 for all six, R2a, R2b, R2g; C7a |
| 9 | A route layer not cleared before the redraw | the witness (a replaced table's coordinates still drawn); R1 for all six |
| 10 | NJ Transit's alerts joined whatever the stamps | `helpers.test.js` (Q24); the witness (alerts joined across stamps); R2h, R2l, R2m |
| 11 | The envelope's stamp read from the newest generation, not the rows' | `test_an_id_the_new_table_gave_another_station_is_stale_never_that_stations_board` |
| 12 | `_static_endpoint_ready` changed for all ten callers | `test_the_twelve_static_endpoints_answer_as_listed` |
| 13 | The `ETag` made of the stamp alone | `test_the_twelve_static_endpoints_answer_as_listed` |
| 14 | `If-None-Match` ignored | `test_a_conditional_request_for_the_bare_url_is_a_bodiless_304`. The witness survives: a full 200 draws what a 304 does |
| 15 | A `g` naming another generation served `public, max-age=3600` | `test_each_g_is_answered_with_the_live_generation_under_its_cache_rule` (the generation no longer held) |
| 16 | The arrivals `g` check dropped | `test_the_board_answers_g`; the witness (boards answered under another station's name) |
| 17 | Item 26 dropped: a refetch on every poll while the envelope trails the tables | `helpers.test.js` (item 26). The witness runs out of heap on the unbounded refetch chain and exits non-zero with no verdict, so it is not counted as a kill |
| 18 | The old set cleared before the new one is built, with the refetch then failing | R2a to R2g, R2j, R2k |
| 19 | An empty answer taken as a table | R2j |
| 20 | The open board matched by id alone across a renumbering | `helpers.test.js` (item 28); R2a, R2b, R2c |
| 21 | Focus left on the body after a reload | R2c, R2d |
| 22 | A live region's text changed by a reload ("Station list updated." written to `#stations-announce`) | R2a to R2f |
| 23 | Alerts spoken again when they return (the memo cleared while the stamps differ) | R2h |
| 24 | Item 30's guard removed | `test_a_generation_with_no_readable_content_is_served_unstamped` |

The review round's fixes added thirteen more, each run the same way on the review fixes commit's code (its tree before these documents' cells were filled; the code is the same). Every one is killed. Mutant 7r is mutant 7 on the code as fixed, since its line moved.

| # | Mutant | Killed by |
| --- | --- | --- |
| 7r | The glide joining across stamps, on the code as fixed (its stops gate removed) | the witness (trains glided across stamps); R2i |
| 25 | The glide gated on both NJ Transit tables again (F2) | R2o (no glide while the routes table is unloaded) |
| 26 | The slice along the track joined across stamps (F2) | R2o (a slice along a routes table of another stamp). The witness survives: its world swaps both tables together |
| 27 | An abandoned attempt's stamp kept as asked (F3) | R2p |
| 28 | The popup's 409 branch removed (F4) | R2n (the sentence printed in the popup) |
| 29 | The panel's 409 branch removed (F4) | R2n (the sentence printed and spoken in the panel) |
| 30 | The stamped path's validation skipped (F6) | `test_the_stamped_answer_validates_against_the_routes_model_as_fastapi_does` |
| 31 | The lifespan's digest paired with another payload (F7) | `test_lifespan_starts_polls_and_shuts_down_cleanly` (served unstamped) |
| 32 | The old table's count of a name not checked (F8) | `helpers.test.js` (item 28) |
| 33 | `swapStatic`'s undo loop removed (F9) | R2q |
| 34 | The 409's sentence as first built (F11) | `test_the_board_answers_g` |
| 35 | Every join refused, `staticJoin` always false (F5) | `helpers.test.js` (Q24); R2g, R2o. The witness survives (F5) |
| 36 | Every station-alert join refused (F5) | `helpers.test.js` (Q24); R2h, R2l, R2m. The witness survives (F5) |

#### The review round

The `adversarial-review` workflow ran on `2a15b44` over `fa45da7...2a15b44` (5,276 changed lines): five finders (silent failure, removed behaviour, boundary and type, test vacuity, operator reality), a triage, one verifier of its own and three batched, each agent in a worktree of its own at that commit. It found 18 candidates; triage merged 6 as duplicates of others, and of the 12 it judged, 11 were confirmed and 1 refuted. Each is sorted under the standard this step merges on (the brief's section 9). The verifier of F1 ran a scratch Playwright spec on the e2e port, which its brief forbade; no gate of this branch was running then.

| # | The finding | Sorted | Why | Done |
| --- | --- | --- | --- | --- |
| F1 | High. A page whose NJ Transit tables are newer than the server's rows gets a 409 on every board, and a board opened fresh, in the popup or the panel, shows "Loading arrivals…" for as long as the rows trail; the glide and the route names are off as long | **Holds the merge**: the page showing fewer boards than `main` | `main` answers the same board 200 with that station's kept rows, less those departed, and the feed's line. The state needs a promotion while the trains poll has decoded nothing usable for one timer period (Q21's bound, 6 h, `static_refresh.py`'s `held_unjudged_since`), and lasts one poll at most for a page that loads between a swap and the next decode (ruling 26's case). Under a renumbering `main`'s board in that state is another station's | Not fixed. Rulings 26 and 28 build it as written (a fresh open's prior state is its loading line), and each fix changes a ruling: 28 (a fresh open's 409 shown as a failed open), 19 (a `g` naming the rows' generation answered with that generation, which the server still holds while the rows trail), or the standard (an exception disclosed as Q24's is). Recorded under Known gaps, owed by this branch before its merge, for Claude's ruling. **Amended 2026-12-14: ruled (the second way) and fixed, item 32 (Correction round 1, below)** |
| F2 | Medium. The glide was gated on both NJ Transit tables, so a publication with no shapes.txt, whose routes table never loads, left every train unglided for its life, and every boot left them so until the routes table landed | **Holds the merge**: riders worse off than `main`, which glides on the stops alone | The glide's target is a stop; only its slice along the track reads the routes | Fixed (choice 13). R2o; mutants 25 and 26 |
| F3 | Medium. An attempt abandoned because a late answer moved the envelope's stamp back kept that stamp as asked, so the tables could stay behind the rows until the next publication | **Holds the merge**: riders worse off than `main` (boards 409, no glide, alerts off), in a rare race | Ruling 26 counts an answer, and an abandoned attempt took none | Fixed (choice 14). R2p; mutant 27 |
| F4 | Low, plausible. Nothing pinned the 409 branches on a fresh open: R2g's 409s land on boards with a body, which `main`'s failed-refresh path keeps too | Does not hold: a test's reach | | Fixed, since its mutants survived every tier: R2n; mutants 28 and 29 |
| F5 | Low. The A06 witness has no positive control for its two across-stamps counts: a page whose joins always refuse passes both | Does not hold: a test's reach | Its mutants are killed elsewhere: every join refused by R2o, every station-alert join refused by R2h (mutants 35 and 36) | The witness's own control recorded under Known gaps, owed to Step 4, which rewrites the witness |
| F6 | Low. No test reached the stamped path's validation, the step that strips a key the model does not name | Does not hold: a test's reach | AirTrain's loader drops the file's `_provenance`, so no served body changed | Fixed: `test_the_stamped_answer_validates_against_the_routes_model_as_fastapi_does`; mutant 30 |
| F7 | Low. No test pinned the lifespan's pairing of AirTrain's payload with its digest | Does not hold: a test's reach | | Fixed: the lifespan smoke test asks `/api/airtrain`; mutant 31 |
| F8 | Low. The same-station rule's count of a name in the old table was untested | Does not hold: a test's reach | | Fixed: two cases in `helpers.test.js`; mutant 32 |
| F9 | Low. No test ran `swapStatic`'s undo: R2k's table throws in its build, before any step | Does not hold: a test's reach | | Fixed: R2q; mutant 33 |
| F10 | Low. `subway.js`'s loader-contract comment said a loader that returned true is never called again | Does not hold: a comment's words | | Fixed: the comment. Words, so no mutant |
| F11 | Low. The 409's sentence, "no longer serves", is false where the page's tables are newer than the rows | Does not hold: words the page never prints | | Fixed: the sentence, its literal pinned by `test_the_board_answers_g`; mutant 34 |
| F12 | Refuted. The README says a reload revalidates `/api/njt-stops`, and for up to an hour after the deploy a browser can answer a reload from `fa45da7`'s `max-age=3600` copy | Does not hold: the README's words | The page names no stamp until its first trains answer, which starts the refetch (choice 5) | A sentence in the README, and an item on the day-one list |

#### Choices made where the prompt is silent

1. **A null stamp is left off the wire.** `static_generations` is omitted rather than served null. Why: the served golden `q10_first_poll_boards.json`, whose NJ Transit board has no decoded rows, would otherwise gain a null key and move. The page reads an absent field and a null one alike.
2. **No `g` is judged where no decoded rows are held.** On a never-decoded board there is no generation for a `g` to be stale against, so it is answered as on `main`.
3. **The panel's open station, when gone from the new table, is unselected, and the panel stays open.** The panel has no per-station close, and closing the whole panel would take away the search the rider is using. The detail holds no focusable control, so focus cannot be stranded there. A focused result row moves to the same station's row, or to the search box (item 28). The popup closes by its own close path.
4. **A moved board asks its new URL at once**, as a background refresh, rather than at its next tick. The last rows stay on screen until the answer lands, and an unchanged board says nothing.
5. **A static answer with no stamp header is the server's word.** The table holds no stamp, and an envelope that names one counts as a change (item 25).
6. **AirTrain has no reload path.** No live answer names AirTrain's stamp, and it changes only with a deploy.
7. **The ETag is `"<g>.<body>"`**, the stamps as in `g` and 16 hexadecimal digits of the body's sha256, joined by a full stop.
8. **The witness swaps NJ Transit's generation at 20 minutes, not at 360 s.** It keeps its old record's restart into a changed publication between 60 and 360 s. The swaps come at 20 minutes, rows at 40, and at 13 h 30 min, rows at 13 h 32 min. Why: each loader has taken its first answer before the first swap, and a second page can load at 30 minutes, after the swap and before the rows (item 26's case), inside the hour.
9. **The witness reads the backend's policy from the real app.** A contained Python probe (`-I -B`, hermetic) reads the backend's cache headers, stamps and stale answer, rather than restating them.
10. **A board's joins are made under its own envelope's stamp.** Between a board's answer and the table's reload, a route can read as its code where `main` names it, for at most one poll. (Amended at the review round, F1: one poll where the tables trail the rows. Where they are newer than the rows it lasts as long as the rows trail, which is F1's state, held for Claude's ruling. Amended 2026-12-14, correction round 1: ruled and fixed by item 32, under which such a page takes the rows' tables on its first request per loader.)
11. **The browser contract tier runs with `NJT_REFRESH_PERIOD_S=6` for every spec.** The other specs leave the publication as it is, so their checks read `unchanged` on the pollers' token.
12. **The moved popup's axe scan is held to its scan before the swap** (Known gaps at merge). The panel's moved station takes the full gate, with `incomplete` findings included.
13. **Each join on the tables it reads (ruling 24, at the review round's F2).** The glide's target is a stop, so the glide needs the stops table's stamp to equal the rows'. Its slice along the track reads the routes as well and needs both. Without the slice a train glides in a straight line from stop to stop, as on `main` wherever the routes table is not loaded.
14. **An abandoned refetch leaves its stamp unasked (ruling 26, at the review round's F3).** Ruling 26 counts an answer: an attempt abandoned before the tables took any answer leaves its stamp to be asked again if the envelopes name it again.
15. **The 409's sentence (item 23, at the review round's F11)** is "This board's stop id is from an NJ Transit schedule other than the one the server's departures were decoded under.", true whichever side is newer. The page never prints it.

#### Correction round 1: Claude's pass and the outside review on `5b51769`

**Amended 2026-12-14 (the correction round, commits `796fe10` and the documents commit after it).** Claude's pass on a fresh fetch of `5b51769` (Python 3.12 under `CI=true`, on Linux) found every gate green, the twelve endpoints' literals re-derived by `fa45da7`'s own code, 35 mutations of its own caught and the fences held, and ruled F1 (item 32). An outside review of the same tip found four defects beyond F1, which Claude reproduced in scratch specs against this branch's mock (items 33 to 35) or confirmed by reading (item 36). Six things held the merge: F1, the contract spec's open, and items 33 to 36. All fifteen choices and everything not named were accepted as built, among them the reading of the brief's section 12 line on body bytes, A1r's comparison of the moved popup's scan with its scan before the swap (a recorded gap `main` has too), and commit `3d29625`'s message with the PR body's correction as the record. The outside review's remedy for F1, a status line after a bounded wait, was not taken: item 32 removes the state instead.

**What was built.** Items 32 to 36 as "Open at the build" rules them:

- Item 32: `backend/cache.py`'s `serve_stamped_static` answers the rows' generation (`RowsGeneration`) for its own `g`; `backend/routes/njt.py` hands it `app.state.njt_rows_generation` on both endpoints; `tests/e2e/mock.js` answers the same way (`ctx.rowsTables`, and `ctx.holdsRows` for a server that does not).
- Item 33: `frontend/helpers.js`'s `rowsStamps` (per source, `noteRowsStamps`), which every vehicle-row join reads (`joinStamps`), with `liveStamps` the reload trigger alone; `frontend/map.js`'s `applyRows`; the link's `data-table-stamp` and `openStationFromCrossLink`'s check (`stationLinkStamp`, `stationLinkOpens`).
- Item 34: `staticLoaderDecision`'s `forget`, and `reloadStaticIfBehind`'s clearing of `askedFor`.
- Item 35: `takeStaticTable`'s stamp before the commit, restored when it throws; `staticReloading` through the commit.
- Item 36: `backend/pollers.py`'s `_note_alert_generations`; `backend/routes/status.py`'s `_fetched_generations`.
- The contract spec's open: `tests/contract/open_map.js` holds `openMap`, its blocked-host set and the `EXPECTED_EXTERNAL_HOSTS` assertion, which `staleness.contract.spec.js` and `reload.contract.spec.js` both import; C7a opens through it, under the default-deny rule, at `domcontentloaded`.
- Tests: in `test_static_stamp.py`, three for item 32 (the rows' `g` while the rows trail and after the next decode, with the bare URL, the live `g` and a board in that world; one stamp held twice; six alternating requests making two bodies per endpoint) and two for item 36 in place of item 22's alerts test; the contract API case for item 32; `helpers.test.js`, items 33 and 34; `reload.spec.js` R2r (F1's first test, now fixed), R2s (item 33), R2t (item 34) and R2u (item 35).
- The A06 witness. Its probe reads item 32 (the rows' `g` answered with the rows' generation) and item 36 (AlertFeed naming the generation held at the fetch) from the real app, and its modelled server answers by them, the server's alerts fetched every minute at 30 s past it. Its world moves the rows 5 s past the minute (40 min 5 s and 13 h 32 min 5 s, between two of each page's trains polls), dwells one injected train at New York Penn (109 under v1, which v2 hands to North Elizabeth, and 105 from v2), and has each open panel ask its board as the rows move, so a 409 moves the tables ahead of the trains on screen until the next trains poll. It prints item 33's two counts at every step at which the table's stamp differs from that of the envelope supplying the trains on screen, and a control counting links and glides while the two agree. Its count of trains glided across stamps is replaced by the glides joined to a table of another stamp than their rows' (a glide's target latitude names its table's version): the first counted a glide made within one stamp and kept through a 409-led swap, the state item 33 makes correct.

**The gates.** Every tier run locally under `CI=1`, each port killed by port first.

| Gate | `5b51769` | `796fe10` (correction round 1, the code) |
| --- | --- | --- |
| ruff, ruff format, contract lint, mypy (31 files) | clean | clean |
| pytest | 3532 passed, 1 skipped | 3538 passed, 1 skipped |
| node | 454 | 456 |
| 2026-09-05 harness | `15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED` | the same |
| 2026-10-12 harness | `13 passed: 5 VERIFIED, 1 PARTLY, 0 REFUTED, 7 FIXED` | the same |
| A06 frontend witness alone | exit 0, PARTLY, 43 checks | exit 0, PARTLY, 45 checks |
| e2e | 409 passed | 413 passed (R2r to R2u added) |
| contract API | 45 passed, 2 failed | 46 passed, 2 failed (48 in all, item 32's case added) |
| contract e2e | 6 passed, on its second run | 6 passed |

The contract API tier's two failures at `796fe10` are known local ones (`test_damaged_njt_geometry_degrades_on_a_cold_start_and_is_refused_over_lines`, `test_most_subway_groups_down_reaches_healthz`); Claude's gate on Linux passes all 47 at `5b51769`. The code's first gate run, before a ruff fix to `test_static_stamp.py` (an import's order and one comment line's length), read the same on every other tier, with contract API 47 passed and 1 failed (`test_njt_publication_without_shapes_is_promoted_cold_and_refused_over_lines`). The documents commit's own gate is in its commit message and the PR body.

**The witness.** Exit 0, 45 of 45 checks, its DISPOSITION line unchanged: "DISPOSITION: PARTLY  NJ Transit's 2 loaders followed both swaps of its generation in an open page, 1 request each per stamp at the stamped URL, drawing every changed coordinate and none of a replaced table; a page loaded within the hour revalidated and drew the new table; nothing joined across stamps. The other 9 loaders: no stamp named, unchanged by rule until Step 4. Page 1 polled /api/subways 6001 times and came back 13 times." 658 NJ Transit boards were asked and 4 answered 409, none printed: the four are each page's panel asking its board as the rows moved. The review fixes commit's 35 were page 2's boards while its tables were newer than the rows, the state item 32 ends: page 2 now takes the rows' tables on its first request per loader. Item 33's two counts: at the 4 steps at which the page's table's stamp differed from that of the envelope supplying the trains on screen, 0 links drawn and 0 glides joined to a table of another stamp than their rows'; while the two agreed, 29,706 links and 14,851 glides (the control).

**The mutations.** Each in a scratch worktree of its own at `796fe10`, never in the live tree, the runner kept outside the repository and outside any directory a review agent is given. Every one of the 17 is killed.

| # | Mutant | Killed by |
| --- | --- | --- |
| 37 | Item 32: the rows' answer served `public, max-age=3600` | `test_the_rows_g_is_the_rows_generation_while_the_rows_trail` (its `Cache-Control`) |
| 38 | Item 32: the rows' `g` answered with the live generation | the same (its stamp); the contract API's `test_njt_rows_generation_is_answered_for_its_own_g_while_the_rows_trail` |
| 39 | Item 32: the rows' answer naming the live stamp | the same (its header) |
| 40 | Item 32: the rows' answer carrying the live `ETag` | the same (its `ETag`) |
| 41 | Item 32: the bare URL answered with the rows' generation | the same (the bare URL's stamp while the rows trail) |
| 42 | Item 32: the old `g` answered with the old tables after the rows moved on (every made answer kept, and answered for its own `g`) | the same (A's `g` after the next decode) |
| 43 | Item 32: the body remade on each alternation (one answer held per endpoint) | `test_alternating_requests_make_two_bodies_per_endpoint` |
| 44 | Item 33: a vehicle row joined under the newest stamp any answer named (`joinStamps` reading `liveStamps`) | `helpers.test.js` (item 33); the witness (links drawn at item 33's steps); R2s (a link built from the 409 on) |
| 45 | Item 33: a 409 moving the rows' stamp | the witness (links drawn); R2s (the trains on screen read as B's) |
| 46 | Item 33: a link opening without its table's stamp | R2s (the link drawn before the swap, pressed, opens a station) |
| 47 | Item 34: the asked memory never cleared | R2t (no new request for A once the server is restored) |
| 48 | Item 34: the asked memory cleared during a continuous mismatch | R2t (more than one request while the mismatch lasts) |
| 49 | Item 35: the stamp assigned after the commit, as first built | R2u (the panel's first render after the swap shows the alert); R2s (the open popup's repaint at the swap links across stamps) |
| 50 | Item 35: the stamp not restored when the commit throws | R2u (the stamp after the throw); R2q (the tables' stamps after the throw) |
| 51 | Item 36: the stamp read at the answer | `test_alerts_name_the_generation_held_at_their_last_successful_fetch` (B between the swap and the next fetch) |
| 52 | Item 36: the stamp moved by a failed poll (the failed check dropped) | the same (B after the poll in which NJ Transit alone failed) |
| 53 | Item 36: the stamp moved by another system's fetch (moved unless every system failed) | the same |

**The contract e2e tier, three runs at the new tip.** On this commit's tree, its code `796fe10`'s, before this sentence recorded them, each port killed by port first and under `CI=1`: 6 passed in 188 s, 6 passed in 186 s and 6 passed in 187 s, C7a first in each and opened through `openMap`. The tier's run in the documents commit's own gate is a fourth (its commit message).

**CI on `97d9275`, and R2u's wait (Amended 2026-12-15, the commit after it).** Run 826 (pull_request) passed every job. Run 825 (push) failed one test of 413 in `frontend-e2e`, R2u: after the page was told B, its wait for exactly two fetches out ended while the two tables' own refetches were those two, before the stations' swap, and it read the stamp still A. The wait now polls for the stations' stamp first and then waits for the two moved boards alone. Reproduced in a scratch worktree by delaying the stations' answer 400 ms: the wait as committed failed 10 runs of 10, and the wait as fixed passed 10 of 10. Mutants 49 and 50 were run again on the fixed test and are still killed by it. Nothing was re-run in CI; the next push runs the tiers again.

**Choices made where the prompt is silent, this round.**

16. **A fault making the rows' generation's answer serves the live one**, as any other `g` is, logged once per generation under its own key (`<endpoint> (the rows' generation)`): the page then takes the live tables, as before item 32.
17. **AlertFeed's stamp is read where a successful poll's alerts are written**, after the fetch's await, in the same synchronous block: the generation held when the fetch landed, as the trains' rows name the generation they were decoded under in the block that writes them (item 22). A system that did not decode this poll, or is not polled at all, keeps what it had. (Amended 2026-12-16, item 37: the fetch's await is a gather of every feed, each for up to 20 s, so that read was the generation held when the slowest feed landed, not when NJ Transit's did; the stamp is now read where that system's own response arrives, choice 24.)
18. **A link carries its table's stamp for its own key's archive**, not the table's whole `g`: the railroad's stations table names two archives, and an MNR station's link is unchanged by an LIRR swap.
19. **The rows' stamps are kept per source and read per archive.** Each archive's vehicle rows come from one source; a source whose envelope names no stamp joins its own rows as before Step 3 (item 24), where as first built an envelope naming none left the last named stamp in force.
20. **The stamp's undo wraps the commit** (`takeStaticTable`'s catch) rather than being a step inside each loader's own `swapStatic`: no render runs between the two, and the eleven commits stay as they were.
21. **The witness's world**, as above: the rows 5 s past the minute, the injected train and panel asks, and its glide count replaced. The DISPOSITION line is unchanged.
22. **The contract API case's interlock is left with nothing to judge by** through one decode of the 13-byte header-only feed (the simulator's `empty` mode) before the feed fails, which is how a long outage leaves it in production compressed: there the kept body ages past `OBS_MAX_S`, 600 s.
23. **R2s presses the link drawn before the swap from a holder of its own**, its markup as drawn: the open popup repaints at the swap (`afterStationsReplaced`), so the drawn button is gone from it, and the cross-link's handler is the document's, in the capture phase. Its board is forced by the panel's own refresh, since selecting a station closes the map's popups.


#### Claude's confirmation pass on `027a787`

**Amended 2026-12-16 (recorded by correction round 2, from its brief's section 1).** Claude's pass on a fresh fetch of `027a787`, Python 3.12 under `CI=true`, on Linux, 2026-12-15 Eastern:

- Gates: ruff, ruff format, the contract lint and mypy clean; pytest 3539 passed (the branch's one local skip runs on Linux); node 456; e2e 413; contract API 48; contract e2e 6 passed on each of three runs. Both tallies as round 1 reported them. The witness: exit 0, 45 of 45, its DISPOSITION line, 4 of 658 boards answered 409, item 33's counts 0 and 0 at 4 steps beside 29,706 links and 14,851 glides.
- CI, read on GitHub's Actions page: runs 827 and 828 completed successfully.
- Three commits on `5b51769`, no rebase. The fences held. No dash on an added line or in a commit message. R2r to R2u repeated 12 times each: 48 of 48.
- 20 mutations of Claude's own: 16 caught, four caught by no tier and none a defect in the code (they are the section 7 items and the owed-to-Step-4 rows of correction round 2, below).
- Items 32 to 36, the contract spec's open and choices 16 to 23 were accepted as built, choice 17 aside (item 37). Three of round 1's four notes on its prompt were right and were Claude's errors: the glide assertion that cannot fail between the 409 and the next trains poll, the witness's world that never held item 33's state, and the fence that should have said "Step 2's refresh witnesses". Choice 22 was accepted.

An outside review of `027a787` then found three defects, and Claude reproduced all three on that tip (items 37 to 39); Claude's pass had missed them, one of them read and wrongly called negligible (the alerts stamp taken after the fetch's await). Verdict: not yet, three items holding the merge, the pass's small items riding the same round.

#### Correction round 2: the second outside review on `027a787`, with the small items from Claude's confirmation pass

**Amended 2026-12-16 (correction round 2, commits `bf3e518` and the documents commit after it).** The outside review's three findings, as Claude reproduced them on `027a787` (items 37 to 39 carry each in full):

1. **Item 37.** With the real `fetch_service_alerts` and the real `_refresh_alerts`, NJ Transit's alerts arriving while A was held, B promoted while the ferry's feed was pending, and the ferry's feed landing: `/api/alerts` named `b2b2b2b2b2b2b2b2` over an alert on stop 105, all six systems ok, and the page's gate passed it to B's tables.
2. **Item 38.** The first alerts poll landing while no NJ Transit generation is held takes no stamp; ten failed NJ Transit alert polls keep the alert, retained, with none; a promotion moves nothing. The page joined that unnamed feed to its stamped tables, and with B trading 109 and 112 the panel on Newark Penn showed "New York Penn Station platforms closed".
3. **Item 39.** B exchanging route ids 9 and 2, Newark Penn's popup open, the stops answer landing with the routes answer and the board held: the popup's next one-second render tagged it MNBTN, Montclair-Boonton, where only the Northeast Corridor calls.

Every one is the rule of the brief's section 2 broken in a new place: an id is joined to a table only under the stamp of whatever supplied that id, a vehicle envelope (item 33), a board's envelope (item 24), `AlertFeed` (items 36 to 38) or a static table (item 39).

**What was built.**

- Item 37: `backend/feeds/alerts.py`'s `fetch_service_alerts` takes `stamp_readers`, calls each in the step its own system's response returns, and returns the readings of the systems that decoded in `AlertsFetch.stamps`; `backend/pollers.py` hands it NJ Transit's reader (`_alert_stamp_readers`) and writes what came back (`_note_alert_generations`). The 13 test stubs of the fetch take the keyword.
- Item 38: `frontend/helpers.js`'s `stationAlertsJoin` on `sameStamp`; the board's half (`alertsBoard`) at every caller (`systems/shared.js`'s `stationAlertsBlock`, `stations.js`'s `stationsReplaced`, `renderStationAlerts` and `stationAlertSpeech`); the vehicle popup's route alerts (`routeAlertsJoin`, in `routeAlertsBlock`).
- Item 39: `frontend/helpers.js`'s `tableSuppliedJoin`, and the station gate in `njt.js`, `railroad.js`, `path.js` and `ferry.js` for the kicker's tags and names and the panel's chips; `subway.js`'s `drawRibbons` tags a reload's ribbons from its own answer; `railroad.js`'s `railroadTakenStamps` keeps the stamp of a system a one-system answer does not carry.
- Item 33, the sweep's rows: the subway's, the railroad's and PATH's cached slices reused only while the row and the routes table still join; a PATH train re-iconed when the rows' stamp moves, not on its route id alone (a routes reload already re-icons, nulling `record.routeId`; a table's first load after a fallback colour is the 2026-10-12 audit's A12, recorded as it stands, choice 33); the subway key's and the ribbons' train route ids only under the join (`subwayTrainRoutes`, `subwayKnownRoutes`); a result row a drawn link, opening only while its table holds its stamp (`stations.js`); an apply that throws part way joining none of its rows until an apply succeeds (`map.js`'s `applyRows`, `helpers.js`'s `noteRowsOfTwoEnvelopes`), and PATH's re-icon made beside the row it is resolved for, before anything in that train's apply can throw. Item 35, the sweep's re-walk: what runs after a commit's transaction (the subway key's repaint, `buildStationSet`'s `after`) is guarded as `afterStationsReplaced`'s steps are, so `takeStaticTable` never undoes the stamp while the new tables stand. Item 39, the sweep's critic: the marker an open popup keeps across a swap takes the new entry's ring, icon and label (`adoptStationLook`).
- Section 7: `backend/models.py`'s comment on `AlertFeed.static_generations` and `backend/cache.py`'s "TWO URLS" paragraph as the brief gives it; R2s's press of the link drawn before the swap once B's rows are applied; `test_alternating_requests_make_two_bodies_per_endpoint`'s names.
- The A06 witness's probe: its stub of the alerts fetch reads the poller's stamp readers where its response arrives, as the real fetch does. Its world and its check count do not move (item 38: in its world `AlertFeed` names a held generation's stamp at every sample).
- Tests: in `test_static_stamp.py`, item 36's alerts world rebuilt on the real fetch and the real poll (its two tests' expectations kept), item 37's three and item 38's cold start; `helpers.test.js`, items 38 and 39, and Q24's line that item 38 reverses; `reload.spec.js` R2v (item 38), R2w for five families (item 39), R2x to R2z and R3a to R3g (the sweep's rows), each watched where its defect showed at a re-render; `tests/e2e/clock.js`'s four raw moves for them, with their reasons; `pins.spec.js`'s four stations tables' names, never printed.

**The sweep (the brief's section 3).** The evidence for the claim that no join of this class remains, and where it does not hold, the rows that remain.

- **At `027a787`.** Seven readers, one per group of files (NJ Transit, the railroads, the subway, PATH with the ferry, AirTrain and the buses, `shared.js` with `map.js`, the panel, and the server), took every join from round 0's inventory of 37 at `fa45da7` and every join added since; an adversarial verifier per group tried to refute each mark, and a critic searched the page for joins no table held: 138 page rows, 15 server lines and 10 more rows. Beside the three known defects (items 37 to 39), it found the rows fixed this round under items 33, 38 and 39 ("What was built").
- **At the code.** Seven readers re-walked every row at a base whose code differs from `bf3e518` only in two later fixes, merging rows that name one join, each mark again refuted by a verifier: 159 page rows and 22 server lines (21 rows below, two of them merged). That pass found three more rows of the class (the commit tails, PATH's gate order, and the kept marker's look, found by the first critic), fixed before the commit (choices 34 and 35); two more readers then re-checked those rows at `bf3e518` itself: all 17 read the supplier's stamp there, or are ruling 28's identity matches. The tables below are at `bf3e518`, line for line.
- **What remains.** Of the 159 page rows, 132 read the supplier's stamp (75 of them changed by this round's fixes), 24 are not of this class, 2 are judged not of this class and asked, and 1 is owed to Step 4. Every row marked "not of this class" is an identity match by ruling 28 (an old entry carried into a new table by id and served name), a constant palette or alias table (the subway's line colours, the bullets' route ids, a bus route's hash), or a comparison of two answers that joins no table (the announcer). One row remains another's, a railroad board's `g` (owed to Step 4, dormant), and two the verifier marked another's are judged not of this class here (the subway's route focus, the rider's choice of a printed route id); both are asked. The server's lines name their own generation, read with no await of the poll between, but for item 30's stamp fault and item 23's board with no rows held (each the ruled fallback), the design's two proxies (Q24, F07), and item 37's residual inside the token door; each is asked. (Amended 2026-12-16, Claude's pass on `6217141`: Claude ruled every asked row, in "Claude's rulings on the sweep's asked rows, 2026-12-16" below, and each such row's mark in the two tables now carries its ruling.)

**The page's joins**, at `bf3e518`:

| # | Site | Join | Id joined | Supplied by | Joined to | Stamp compared | Mark |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `helpers.js:6311 (with backend/routes/njt.py:243-247 and 287)` | every NJ Transit vehicle-row and board-row join in njt.js when the supplying envelope names no njt stamp: the glide (600), the slice (602), the tag … | train.stop_id and train.route_id (vehicle rows) | vehicle envelope and board envelope | njtStops (njtStopCoords, stationRegistry) and njtRoutes (names, short … | No stamp is named by the supplier. tablesJoin reads envelope.njt as undefined (helpers.js:6320-6321), and stampJoins returns true at helpers.js:6311. | the supplier's stamp |
| 2 | `stations.js:390 (click at stations.js:391-394)` | a panel result row's station key, built from the registry entry (njt.js:336), looked up in the registry again when the row is clicked … | entry.key = NJT\|station.id | njtStops | stationRegistry (njtStops) | stationLinkOpens(drawn, stationLinkStamp(now)) at stations.js:393, with drawn = stationLinkStamp(entry) at stations.js:390 (helpers.js:6568-6572, 6577-6579) | the supplier's stamp (fixed: item 33) |
| 3 | `stations.js:836` | panel station alerts, board half: panelBody rows' route ids added to the registry entry's route set and matched against AlertFeed's route selectors … | panelBody.arrivals[].route_id / alert.routes | board envelope and AlertFeed | alertsIndex.byRoute | alertsBoard(system, panelBody) at stations.js:836 / 921 / 470 -> helpers.js:6618-6619 (panelBody's envelope njt stamp against alertStamps.njt), inside stationAlertsJoin(system) at stations.js:835 / … | the supplier's stamp (fixed: item 38) |
| 4 | `systems/njt.js:133` | route line colour: each route of the routes answer looked up in the colours built from that same answer (njtRouteColor helpers.js:4726-4728 | route.route | njtRoutes | tables.colors, built from the same /api/njt-routes answer … | none needed: one answer supplies both the ids and the table (the block-local njtRouteColors at njt.js:131 shadows the module table) | the supplier's stamp |
| 5 | `systems/njt.js:167 (called at njt.js:159 and 257)` | reload correction: forgetNjtGlides runs inside the njtRoutes and njtStops swaps while staticReloading holds, and nulls record._segId and record.skin … | train.route_id and train.stop_id (re-joined on the next apply) | vehicle envelope | njtRouteIndex, njtStopCoords, njtRoutePaints / njtRouteShortNames / … | staticJoin(["njtStops"], "njt") at njt.js:600, staticJoin(["njtStops", "njtRoutes"], "njt") at njt.js:602 and njtRoutesJoined() in njtSkinKey at njt.js:440, all against rowsStamps at the next apply | the supplier's stamp |
| 6 | `systems/njt.js:255` | the open popup's and the panel's station carried across an njtStops swap: the outgoing entry matched among the incoming entries (replaceStations … | old entry.id and entry.name (station.name ?? station.id, njt.js:341) | njtStops | njtStops: the incoming answer's entries | none: sameStationEntry (helpers.js:6415-6428) requires id AND served name to match (6419-6421), or else a served name unique to one station in each table (6423-6427) | not of this class (Claude's ruling 3; two nameless entries a Known gap) |
| 7 | `systems/njt.js:270` | the station's board request: station.id sent to the server's arrivals index with ?g= (stampedUrl helpers.js:6375-6377), which the server answers or … | station.id | njtStops | the server's NJ Transit arrivals index (njt_arrivals under … | g = tableG(["njt"], answer.stamps) at njt.js:226 (helpers.js:6381-6385): the stamps of the answer that built this station, which takeStaticTable records as the table's at shared.js:2315. | the supplier's stamp |
| 8 | `systems/njt.js:303` | station alerts, station half: the station's id matched against AlertFeed's stop selectors and its static routes against AlertFeed's route selectors … | station.id and station.routes / alert.stops and alert.routes | njtStops and AlertFeed | alertsIndex.byStop / byRoute (indexAlerts helpers.js:5187-5200) … | stationAlertsJoin("njt") at shared.js:3509 -> sameStamp(tableStamp("njtStops", "njt"), alertStamps.njt) at helpers.js:6600. | the supplier's stamp (fixed: item 38) |
| 9 | `systems/njt.js:303` | station alerts, board half: the board rows' route ids, added to the station's route set (stationAlertRouteIds helpers.js:5318-5320) and matched … | body.arrivals[].route_id / alert.routes | board envelope and AlertFeed | alertsIndex.byRoute | alertsBoard("njt", body) at shared.js:3509 -> sameStamp(envelopeStamps(body.static_generations).njt, alertStamps.njt) at helpers.js:6618-6619. | the supplier's stamp (fixed: item 38) |
| 10 | `systems/njt.js:309` | station board badge colour for each arrivals row (njtArrivalsHtml colorFor, helpers.js:5020), through njtBranch -> njtRoutePaints | row.route_id of body.arrivals | board envelope | njtRoutes (njtRoutePaints) | njtBranch's default joined = njtRoutesJoined() (njt.js:405, 74-76) -> staticJoin(["njtRoutes"], "njt"), with joinStamps() = joinStampsOverride = envelopeStamps(body.static_generations), set by … | the supplier's stamp |
| 11 | `systems/njt.js:310` | station board row label: the route name, used only when the row has no headsign (njtRowLabel helpers.js:5028 -> 5071-5076) | row.route_id of body.arrivals | board envelope | njtRoutes (njtRouteNames) | njtRouteNamesJoined() (njt.js:85-87), with its default njtRoutesJoined() (njt.js:74-76) -> joinStamps() = joinStampsOverride from withJoinStamps(body.static_generations) at shared.js:3239 | the supplier's stamp |
| 12 | `systems/njt.js:317` | station popup kicker: the body-only route tags and visually-hidden names for the station's own routes (popupRouteMarksHtml(station.routes, markFor) … | station.routes: the descriptor's station (njt.js:281), or after a … | njtStops | njtRoutes (njtRouteNames, njtRouteShortNames, njtRoutePaints) | njtStationRoutesJoined() at njt.js:318 = tableSuppliedJoin("njtStops", ["njtRoutes"], "njt") (njt.js:82-84) -> sameStamp(tableStamp("njtRoutes","njt"), tableStamp("njtStops","njt")) at … | the supplier's stamp (fixed: item 39) |
| 13 | `systems/njt.js:355` | registry entry nameFor: the route name for each row on the panel's board (shapeStationArrivals helpers.js:5633) | panelBody.arrivals[].route_id | board envelope | njtRoutes (njtRouteNames) | njtRouteNamesJoined() (njt.js:85-87) -> njtRoutesJoined() (njt.js:74-76) -> joinStamps() = joinStampsOverride = envelopeStamps(panelBody.static_generations), set by withJoinStamps at stations.js:756 | the supplier's stamp |
| 14 | `systems/njt.js:358` | registry entry colorFor: the colour of each route chip in the panel's result rows (stationRowButton stations.js:363-364 -> stationChipStyle … | entry.routes (station.routes, njt.js:348) | njtStops | njtRoutes (njtRoutePaints) | njtStationRoutesJoined() at njt.js:358 = tableSuppliedJoin("njtStops", ["njtRoutes"], "njt") -> sameStamp of the two tables' njt stamps at helpers.js:6561-6564 | the supplier's stamp (fixed: item 39) |
| 15 | `systems/njt.js:458` | train popup head: the route name (njt.js:458) and the head colour railBranchColor(njtBranch(t.route_id).color) (njt.js:469), passed into the pure … | t.route_id (record.latest) | vehicle envelope | njtRoutes (njtRouteNames, njtRoutePaints) | njtRouteNamesJoined() (njt.js:85-87) and njtBranch's njtRoutesJoined() (njt.js:405) -> staticJoin(["njtRoutes"], "njt") against rowsStamps (map.js:91, 97) | the supplier's stamp (fixed: item 33) |
| 16 | `systems/njt.js:491` | "Also here" button: the train's stop_id, as registry key NJT\|stop_id, resolved to a station entry whose name the button prints (crossLinkHtml … | t.stop_id (record.latest.stop_id) | vehicle envelope | stationRegistry entries built from njtStops (njt.js:332-359) | staticJoin(["njtStops"], "njt") at shared.js:2950 = tablesJoin([staticTableStamps("njtStops")], "njt", joinStamps()) at helpers.js:6537-6538. joinStamps() = rowsStamps (helpers.js:6514-6516). | the supplier's stamp (fixed: item 33) |
| 17 | `systems/njt.js:491 (opened by systems/shared.js:2999, 3002-3005)` | the drawn link's data-station-key looked up in the registry again on click, and that entry's popup opened | data-station-key = entry.key (NJT\|t.stop_id) | vehicle envelope (through the drawn link, which carries the … | stationRegistry (njtStops) | stationLinkOpens(data-table-stamp, stationLinkStamp(entry)) at shared.js:3017 (helpers.js:6577-6579, 6568-6572). | the supplier's stamp |
| 18 | `systems/njt.js:511` | train accessible name: njtTrainName with the route name (helpers.js:4952-4963), written by the stale sweep (njt.js:543) and by applyNjt (njt.js:617, … | train.route_id (record.latest in the sweep) | vehicle envelope | njtRoutes (njtRouteNames) | njtRouteNamesJoined() (njt.js:85-87) -> njtRoutesJoined() -> staticJoin(["njtRoutes"], "njt") against rowsStamps (map.js:91; ROWS_OF_TWO_ENVELOPES at map.js:97) | the supplier's stamp (fixed: item 33) |
| 19 | `systems/njt.js:600` | glide target: the train's next stop_id resolved to that stop's coordinates (njtGlideTrain helpers.js:4782-4790, stopCoords.get at 4787) | train.stop_id | vehicle envelope | njtStopCoords (njtStops) | staticJoin(["njtStops"], "njt") at njt.js:600 -> helpers.js:6537-6538, against joinStamps() = rowsStamps (helpers.js:6514-6516). | the supplier's stamp (fixed: item 33) |
| 20 | `systems/njt.js:602` | slice along the track: the train's route_id resolved to njtRouteIndex geometry (njt.js:606), with the stops-derived glide projected onto it … | train.route_id (and train.stop_id, through the glide) | vehicle envelope | njtRoutes (njtRouteIndex) and njtStops (njtStopCoords) | staticJoin(["njtStops", "njtRoutes"], "njt") at njt.js:602 -> tablesJoin over both tables' stamps, against rowsStamps (map.js:91; ROWS_OF_TWO_ENVELOPES at map.js:97 on a throw) | the supplier's stamp (fixed: item 33) |
| 21 | `systems/njt.js:638` | train re-skin gate and tag: njtSkinKey (njt.js:439-450) and njtIcon (njt.js:422-432) resolve code, colour and ink through njtBranch. | train.route_id | vehicle envelope | njtRoutes (njtRouteNames, njtRouteShortNames, njtRoutePaints) | njtBranch's default njtRoutesJoined() (njt.js:405, 74-76) -> staticJoin(["njtRoutes"], "njt") against rowsStamps (map.js:91; ROWS_OF_TWO_ENVELOPES at map.js:97 on a throw) | the supplier's stamp (fixed: item 33) |
| 22 | `systems/railroad.js:116` | LIRR and Metro-North branch lines: each route's railBranchColor(route.color), drawn by railDrawRibbons from the same route object and swapped per … | none: the colour and the polylines are two fields of one route object | railroadRoutes | none read: railDrawRibbons (railroad.js:223-243) paints … | none: railBranchColor(route.color) at railroad.js:116 and route.polylines at railroad.js:119 are read off one object, not looked up by id | not of this class |
| 23 | `systems/railroad.js:149` | the reload correction: forgetRailroadGlides nulls record._segId and record.skin for the carried systems on a railroadRoutes reload (called at … | train.route_id (vehicle rows on screen) | vehicle envelope | railroadRoutes (railroadRouteIndex, railroadRouteColors, … | the next apply's railroadRoutesJoined(train.system) under rowsStamps (railroad.js:38-40, 677, 681, 718; map.js:91) | the supplier's stamp |
| 24 | `systems/railroad.js:307` | the open station popup carried across a railroadStops swap to the same station's new entry (replaceStations -> sameStationEntry) | the open entry's id and served name (oldEntry.id, oldEntry.name) | railroadStops (old answer) and railroadStops (new answer) | the staged railroadStops entries of the systems the answer carries … | none: sameStationEntry matches system and id-and-name, or a unique served name (helpers.js:6415-6428), at shared.js:2441; adoptStationLook copies style, icon and label (shared.js:2492-2524) | not of this class (Claude's ruling 3; two nameless entries a Known gap) |
| 25 | `systems/railroad.js:348` | station arrivals URL: the station id goes to the server with the table's g, and the server joins the id to its own stops (the popup and the panel use … | station.id (raw stop from the railroadStops answer) | railroadStops | the server's railroad stops behind … | g = tableG(["railroad_LIRR","railroad_MNR"], stamps) (railroad.js:290; helpers.js:6381-6385) via stampedUrl (railroad.js:348-352; helpers.js:6375-6377) | another's (owed to Step 4, Claude's ruling 1) |
| 26 | `systems/railroad.js:361` | station popup alerts, the station's own ids: s.id to AlertFeed's stop selectors and s.routes to its route selectors (stationAlertsBlock -> … | s.id and s.routes (openStation.station, the raw stop the current … | railroadStops (s.id, s.routes) and AlertFeed (alert.stops, … | alertsIndex.byStop / byRoute (helpers.js:5187-5200, 5229-5235) | stationAlertsJoin(s.system) = sameStamp(tableStamp("railroadStops", railroad_LIRR\|railroad_MNR), alertStamps[archive]) (helpers.js:6597-6601), gate at shared.js:3509 | the supplier's stamp (fixed: item 38) |
| 27 | `systems/railroad.js:361` | station popup alerts, the board half: the board's row route ids folded into the alert route set and matched to AlertFeed's route selectors | b's row route_id (stationAlertRouteIds via stationArrivalsRows(body), … | board envelope (row route_id) and AlertFeed (alert.routes) | alertsIndex.byRoute (helpers.js:5197, 5231-5233) | alertsBoard(s.system, b) = sameStamp(envelopeStamps(b.static_generations)[archive], alertStamps[archive]) (helpers.js:6615-6620), at shared.js:3509 inside stationAlertsJoin's gate | the supplier's stamp (fixed: item 38) |
| 28 | `systems/railroad.js:367` | station board row badge fill and ink: paintFor(a.route_id) -> railroadBranchPaint -> railroadBranch -> railroadRouteColors (plus railroadRouteName … | a.route_id of each board arrival row (helpers.js:4321-4323) | board envelope | railroadRoutes: railroadRouteColors, railroadRouteNames | default joined = railroadRoutesJoined(s.system) = staticJoin(["railroadRoutes"], archive) (railroad.js:276, 38-40 | the supplier's stamp |
| 29 | `systems/railroad.js:368` | station board row label: nameFor(a.route_id) -> railroadRouteName -> railroadRouteNames | a.route_id of each board arrival row (helpers.js:4334) | board envelope | railroadRoutes: railroadRouteNames | default joined = railroadRoutesJoined(s.system) (railroad.js:59-61, 38-40) under joinStampsOverride = envelopeStamps(body.static_generations) (shared.js:3239, helpers.js:6514-6516, 6521-6529) | the supplier's stamp |
| 30 | `systems/railroad.js:377` | station popup kicker tags and visually-hidden names: markFor(routeId) over s.routes -> railroadBranch (code, colour) and railroadRouteName (spoken … | s.routes (the station's own route ids, via … | railroadStops | railroadRoutes: railroadRouteColors, railroadRouteNames … | railroadStationRoutesJoined(s.system) = tableSuppliedJoin("railroadStops", ["railroadRoutes"], archive) (railroad.js:43-45; helpers.js:6561-6564), i.e. | the supplier's stamp (fixed: item 39) |
| 31 | `systems/railroad.js:411` | registry entry.nameFor(routeId) -> railroadRouteName -> railroadRouteNames, for the station panel's board sentences | board row route_id only: shapeStationArrivals calls … | board envelope | railroadRoutes: railroadRouteNames | default joined = railroadRoutesJoined(station.system) (railroad.js:59-61, 38-40) under joinStampsOverride = envelopeStamps(panelBody.static_generations) (stations.js:756-757, helpers.js:6521-6529) | the supplier's stamp |
| 32 | `systems/railroad.js:420` | registry entry.colorFor(routeId) -> railroadBranchPaint(..., joined).fill -> railroadRouteColors, for the panel result rows' route chips | entry.routes (the station's own route ids: stationRowButton loops … | railroadStops | railroadRoutes: railroadRouteColors (plus railroadRouteNames for the … | railroadStationRoutesJoined(station.system) = tableSuppliedJoin("railroadStops", ["railroadRoutes"], archive) (railroad.js:420, 43-45; helpers.js:6561-6564) | the supplier's stamp (fixed: item 39) |
| 33 | `systems/railroad.js:467` | vehicle tag icon: railroadIcon -> railroadBranch (code, colour, ink) (called at railroad.js:720, 744) | train.route_id (vehicle row) | vehicle envelope | railroadRoutes: railroadRouteColors, railroadRouteNames | default joined = railroadRoutesJoined(train.system) (railroad.js:468, 250, 38-40) -> rowsStamps (map.js:91) | the supplier's stamp |
| 34 | `systems/railroad.js:50` | a one-system railroad answer: the stamp the kept system's station entries and route tables are judged under (railroadTakenStamps, applied at … | for the kept system: t.stop_id (crossLinkHtml), s.id / s.routes … | the earlier railroadStops / railroadRoutes answer that … | railroadStops registry entries and railroadRouteIndex / … | railroadTakenStamps(name, answer.stamps, carried systems) (railroad.js:50-58): a carried system takes the answer's stamp, the other keeps staticTableStamps(name)[archive], written by takeStaticTable … | the supplier's stamp (fixed: item 39) |
| 35 | `systems/railroad.js:525` | vehicle marker accessible name: railroadMarkerName -> railroadRouteName(train.system, train.route_id) | train.route_id (vehicle row) | vehicle envelope | railroadRoutes: railroadRouteNames | default joined = railroadRoutesJoined(train.system) (railroad.js:59-61, 38-40) -> rowsStamps; callers railroad.js:692, 745 (apply) and the stale sweep railroad.js:622, run by applyStaleTreatment from … | the supplier's stamp (fixed: item 33) |
| 36 | `systems/railroad.js:540` | vehicle popup title: railroadRouteName(t.system, t.route_id) -> railroadHeadParts (the raw 'route {id}' when unjoined) | t.route_id (vehicle row) | vehicle envelope | railroadRoutes: railroadRouteNames (railroad.js:59-61) | default joined = railroadRoutesJoined(t.system) (railroad.js:38-40) -> joinStamps() = rowsStamps (helpers.js:6514-6516) | the supplier's stamp (fixed: item 33) |
| 37 | `systems/railroad.js:544` | vehicle popup route alerts: routeAlertsBlock(t.system, t.route_id) -> matchRouteAlerts byRoute | t.route_id (vehicle row) | vehicle envelope (t.route_id) and AlertFeed (alert.routes) | alertsIndex.byRoute (helpers.js:5242-5246) | routeAlertsJoin(t.system) = sameStamp(rowsStamps[archive], alertStamps[archive]) (helpers.js:6625-6629), gate at shared.js:3522 | the supplier's stamp (fixed: item 38) |
| 38 | `systems/railroad.js:565` | vehicle popup title mark: popupMarkHtml(markerMarkHtml(record.marker)), the tag icon the train currently wears | train.route_id (vehicle row), through the icon railroadIcon drew | vehicle envelope | railroadRoutes: railroadRouteColors, railroadRouteNames (via the icon) | no join at render: it copies the icon drawn at railroad.js:720 / 744 under railroadRoutesJoined(train.system) against the rowsStamps of the apply that drew it (railroad.js:468, 38-40; map.js:91) | the supplier's stamp |
| 39 | `systems/railroad.js:570` | vehicle popup title ink: railroadBranch(t.system, t.route_id).color | t.route_id (vehicle row) | vehicle envelope | railroadRoutes: railroadRouteColors (railroad.js:255-256) | default joined = railroadRoutesJoined(t.system) (railroad.js:250, 38-40) -> rowsStamps | the supplier's stamp (fixed: item 33) |
| 40 | `systems/railroad.js:600` | vehicle popup 'Also here' link: crossLinkHtml(`${t.system}\|${t.stop_id}`) looks the train's stop up in the station registry | t.stop_id (vehicle row) | vehicle envelope | stationRegistry entries from railroadStops | staticJoin([table.loader], table.archive) with table = stationTableOf(entry) = railroadStops / railroad_LIRR\|railroad_MNR (shared.js:2949-2950) under joinStamps() = rowsStamps (helpers.js:6514-6516, … | the supplier's stamp (fixed: item 33) |
| 41 | `systems/railroad.js:677` | glide slice, cached: record.latest._route reused when record._segId === segId and the row still joins the routes table | train.route_id (vehicle row; segId = route_id\|prev_time\|stop_id, … | vehicle envelope | railroadRoutes: railroadRouteIndex (via the slice computed from it on … | record._segId === segId && record.latest._route && railroadRoutesJoined(train.system) (railroad.js:677) = staticJoin(["railroadRoutes"], archive) under rowsStamps (helpers.js:6537-6539; map.js:91) | the supplier's stamp (fixed: item 33) |
| 42 | `systems/railroad.js:681` | glide slice, fresh: computeRouteSlice(train, railroadRouteGeometry(train.system, train.route_id)) (also the new-record path at railroad.js:728-732) | train.route_id (vehicle row) | vehicle envelope | railroadRoutes: railroadRouteIndex (railroad.js:62-64) | railroadRoutesJoined(train.system) (railroad.js:38-40) -> joinStamps() = rowsStamps, set by noteRowsStamps(key, body.static_generations) at map.js:91 immediately before source.apply (map.js:93) | the supplier's stamp |
| 43 | `systems/railroad.js:716` | tag chevron bearing: railTrainBearing(train) reads the served bearing, else train._route s0->s1 (also railroad.js:737, 475; helpers.js:3945-3965) | train.route_id (vehicle row), via the slice attached at … | vehicle envelope | railroadRoutes: railroadRouteIndex (through the slice) | inherits the slice's gate: railroadRoutesJoined(train.system) under rowsStamps on a fresh cut (railroad.js:681) and on a reuse (railroad.js:677) | the supplier's stamp (fixed: item 33) |
| 44 | `systems/railroad.js:718` | re-skin gate: record.skin = railroadSkinKey(train, state, bearing) -> railroadBranch (code, colour, ink) (skin key railroad.js:490-501 | train.route_id (vehicle row) | vehicle envelope | railroadRoutes: railroadRouteColors, railroadRouteNames | default joined = railroadRoutesJoined(train.system) (railroad.js:250, 38-40) -> joinStamps() = rowsStamps (map.js:91, helpers.js:6514-6516) | the supplier's stamp |
| 45 | `systems/shared.js:664` | The subway key: subwayKeyModel(subwayRouteList(), subwayTrainRoutes()), reached from subway.js:298 and :743. | Train route_ids (subwayTrainRoutes, shared.js:538-542) against … | vehicle envelope \| subwayRoutes | routeIndex's drawn set (bulletDrawsSomething helpers.js:257-268, … | staticJoin(['subwayRoutes'], 'subway') at shared.js:540 in subwayTrainRoutes (538-542), with subwayRouteList at 544-547, both consumed by subwayKeyModel at 664 (helpers.js:285 | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 46 | `systems/subway.js:155` | subwayGroupsFor: a train's route_id looked up in the inverted route coverage of the subways envelope's systems block (noteSubwaySystems, … | train.route_id | vehicle envelope \| vehicle envelope (the systems block of … | subwayGroupsByRoute (feed group keys by route id, from … | none (no generation table) | the supplier's stamp |
| 47 | `systems/subway.js:246` | subwayGeometry: a vehicle row's route_id looked up in routeIndex for the glide slice (callers at 688 and 709) | train.route_id | vehicle envelope | routeIndex (subwayRoutes) | staticJoin(['subwayRoutes'], 'subway') at subway.js:246 = tablesJoin([staticTableStamps('subwayRoutes')], 'subway', joinStamps()) (helpers.js:6537-6539). | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 48 | `systems/subway.js:26` | The train's plate colour (also subwayPlateSvg at :30, the popup title's mark from the marker's own icon at :58 and the title's ink at :60) | train.route_id | vehicle envelope | LINE_COLORS (helpers.js:29-46, a code constant) | none (no generation table) | the supplier's stamp |
| 49 | `systems/subway.js:346` | A routes build tags its new ribbons with ribbonRouteSet(routeId, routes, known), where known is the answer's own route ids (337) | route.route of the answer being built | subwayRoutes (the answer being built) | The same answer's drawn set (ribbonRouteSet, helpers.js:216-221) and … | none needed (one answer) | the supplier's stamp (fixed: item 39) |
| 50 | `systems/subway.js:361` | The routes answer's ids to their own polylines (byRoute at 325, read at 340), their draw order (trunkDrawOrder at 326) and their line colour (354) | route.route | subwayRoutes | The same answer's byRoute map, and LINE_COLORS (a code constant) | none needed (one answer) | the supplier's stamp |
| 51 | `systems/subway.js:434` | Route focus on a ribbon: applySubwayFocus sets each ribbon's opacity from focusOpacity(focusedRoutes, ribbon.routes, part) | focusedRoutes (the pressed bullet's ids) against ribbon.routes | the subway key at the press (shared.js:736 | subwayRibbons' route sets (ribbonRouteSet over routeIndex) | none | not of this class (Claude's ruling 2) |
| 52 | `systems/subway.js:472` | retagSubwayRibbons (through refreshSubwayKey at 294 and 743) tags each ribbon with ribbonRouteSet(ribbon.route, routes, known), where routes is … | record.latest.route_id | vehicle envelope | routeIndex's drawn set (subwayRoutes), through ribbonRouteSet and … | staticJoin(['subwayRoutes'], 'subway') at subway.js:457 in subwayKnownRoutes, which adds the train ids at 458. | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 53 | `systems/subway.js:480` | Route focus on a train: subwayFocusBase(train) and paintSubwayFocusReach (385) test train.route_id for membership in focusedRoutes, the pressed … | train.route_id | vehicle envelope \| subwayRoutes (the key universe the … | focusedRoutes / subwayKeyFocusSets (subwayKeyModel over routeIndex) | none | not of this class (Claude's ruling 2) |
| 54 | `systems/subway.js:492` | boardFreshness('subway', body, now, station.routes) feeds board.stationRoutes | station.routes | subwayStops | SUBWAY_ROUTE_GROUPS (helpers.js:2479-2489, a code constant), against … | none (no generation table: the ids reach only a code constant and feed-group keys) | the supplier's stamp |
| 55 | `systems/subway.js:493` | boardLine(board, stationArrivalsRows(body)): contributorHasRows decides whether a dark or aged contributor has a row at this station from the rows' … | body.directions[*][*].route_id | board envelope | SUBWAY_ROUTE_GROUPS (helpers.js:2479-2489, a code constant) and the … | none (a code constant and the same envelope's own blocks) | the supplier's stamp |
| 56 | `systems/subway.js:51` | trainPopup's route alerts: routeAlertsBlock('subway', t.route_id) | t.route_id | vehicle envelope \| AlertFeed | alertsIndex.byRoute (matchRouteAlerts helpers.js:5242-5247, via … | routeAlertsJoin('subway') at shared.js:3522, i.e. sameStamp(rowsStamps.subway, alertStamps.subway) at helpers.js:6628 | the supplier's stamp (fixed: item 38) |
| 57 | `systems/subway.js:513` | Kicker plates (popupRouteMarksHtml markFor, plate svg at 507, accessible name at 510) and popup title (514), all drawn from the station entry and its … | stationKickerRoutes(station.routes, complex), station.name | subwayStops | LINE_COLORS through lineColor (helpers.js:29-46, a code constant) and … | none (no generation table is read) | the supplier's stamp |
| 58 | `systems/subway.js:532` | A board row's route badge: its colour (lineColor) and its text (529) | a.route_id | board envelope | LINE_COLORS (helpers.js:29-46, a code constant) | none (no generation table) | the supplier's stamp |
| 59 | `systems/subway.js:586` | Station id to its complex (subwayComplexIndex at 557), then the ring (580-582), the self-naming label and hub class (605, 609), the theme repaint … | station.id, station.complex_id, station.routes | subwayStops | The complex index built from the same payload (helpers.js:398-412), … | none needed (one answer) | the supplier's stamp (fixed: item 39) |
| 60 | `systems/subway.js:63` | The train popup's 'Next stop' row (t.stop_name ?? t.stop_id) and the marker's accessible name built from the same field (subwayMarkerName at 167, … | t.stop_id | vehicle envelope | none on the page: stop_name is set on the row by the server … | none (no page join) | not of this class |
| 61 | `systems/subway.js:633` | The station's arrivals URL (also the registry's arrivalsUrl at 650): its id goes to the server's arrivals index with the stations table's stamp | station.id | subwayStops | The server's subway station and arrivals index … | g = tableG(['subway'], answer.stamps) at subway.js:552 (helpers.js:6381-6385), passed to stampedUrl at subway.js:633 (helpers.js:6375-6377) | the supplier's stamp |
| 62 | `systems/subway.js:640` | Station popup's station alerts: the station's id (byStop) and its own routes (byRoute) matched against AlertFeed's index, via … | s.id, s.routes | subwayStops \| AlertFeed | alertsIndex.byStop / byRoute (shared.js:3360, rebuilt at 3434 with … | stationAlertsJoin('subway') at shared.js:3509 = sameStamp(tableStamp('subwayStops','subway'), alertStamps.subway) (helpers.js:6597-6601, sameStamp 6551-6553). | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 63 | `systems/subway.js:640` | The open board's row route_ids folded into the station's alert route set (stationAlertRouteIds) and matched against AlertFeed's byRoute index | body.directions[*][*].route_id | board envelope \| AlertFeed | alertsIndex.byRoute (fold helpers.js:5316-5322, match 5232-5234) | alertsBoard('subway', body) at shared.js:3509, i.e. sameStamp(envelopeStamps(body.static_generations).subway, alertStamps.subway) at helpers.js:6618-6619, inside the stationAlertsJoin gate | the supplier's stamp (fixed: item 38) |
| 64 | `systems/subway.js:684` | trains.get(train.trip_id): a new row takes the record (marker, glide state, routeId, _segId, latest) that the same trip id made on an earlier poll | train.trip_id | vehicle envelope | trains (a Map of the previous subways envelopes' records, not a … | none | not of this class |
| 65 | `systems/subway.js:693` | A cached glide slice (polyline geometry cut from routeIndex) reused for a new row in the same segment | train.route_id, train.stop_id (segId is route_id\|prev_time\|stop_id, … | vehicle envelope | routeIndex (subwayRoutes) geometry, held in record.latest._route | record._segId === segId && record.latest._route && staticJoin(['subwayRoutes'], 'subway') at subway.js:693 (helpers.js:6537-6539, under rowsStamps) | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 66 | `stations.js:835` | Station panel ferry alerts, station half: the panel entry's own id and route ids matched against AlertFeed (renderStationAlerts stations.js:835-836, … | entry.id and entry.routes (stop.id, stop.routes from ferry.js:182, … | ferryStops and AlertFeed | AlertFeed alertsIndex byStop/byRoute ("ferry\|<id>") | stationAlertsJoin("ferry") (helpers.js:6597-6601) = sameStamp(tableStamp("ferryStops","ferry"), alertStamps.ferry), strict | the supplier's stamp (fixed: item 38) |
| 67 | `stations.js:836` | Station panel ferry alerts, board half: panelBody's row route ids folded into the matched route set (stationAlertRouteIds, helpers.js:5316-5320), at … | row.route_id of each row in panelBody.routes | board envelope and AlertFeed | AlertFeed alertsIndex byRoute ("ferry\|<route>") | alertsBoard("ferry", panelBody) (helpers.js:6615-6620) = sameStamp(envelopeStamps(panelBody.static_generations).ferry, alertStamps.ferry), otherwise null; also gated by stationAlertsJoin | the supplier's stamp (fixed: item 38) |
| 68 | `systems/airtrain.js:107` | AirTrain station popup: the station's id matched against each route's station list to pick the serving branches and their headway bands … | station.id vs routes[].stations | airtrain | airtrain (routes[].stations and headways of the same /api/airtrain … | none, and none needed: station and routes come from one body (airtrain.js:67, 79, 95), captured together in the popup closure. | the supplier's stamp |
| 69 | `systems/airtrain.js:112` | Station panel row link for an AirTrain station: the registry key the drawn row carries, looked up in the registry at click (stations.js:390-393) | entry.key = `airtrain\|${station.id}` | airtrain | stationRegistry (the AirTrain entries) | stationLinkOpens(drawn, stationLinkStamp(now)) with both null: stationTableOf returns null for kind airtrain (helpers.js:6397-6409) | the supplier's stamp |
| 70 | `systems/airtrain.js:124` | AirTrain registry entry's routes: the station's id matched against each route's station list to derive the entry's route ids (shown as text on the … | station.id vs routes[].stations | airtrain | airtrain (routes of the same answer) | none, and none needed: same answer as the station (airtrain.js:79, 95) | the supplier's stamp |
| 71 | `systems/airtrain.js:132` | Station panel scheduled detail: the entry's id matched against entry.airtrainRoutes[].stations for the headway rows (renderScheduledDetail, … | entry.id vs entry.airtrainRoutes[].stations | airtrain | airtrain (routes carried on the same registry entry) | none, and none needed: entry.id and entry.airtrainRoutes are set from the same answer in one registerStation call (airtrain.js:111-135) | the supplier's stamp |
| 72 | `systems/buses.js:27` | Bus colours: the bus row's route_id hashed to the mark colour (busMarkColor, buses.js:27), the route line and its repaint (busMarkColorAt, … | bus.route_id | vehicle envelope | none: a pure hash of the id string, and a client map filled from … | none | not of this class |
| 73 | `systems/buses.js:279` | On-demand bus route line: the bus row's route_id fetched from the server's bus route geometry index, with the drawn line kept while that id is … | bus.route_id (newRecord.latest at popupopen, buses.js:450) | vehicle envelope | server bus route index (backend/bus_static.py per-route cache behind … | none: bare /api/bus-route/{route_id} with no ?g= (buses.js:279), and the kept line is compared only by shownBusRoute.routeId === bus.route_id (buses.js:266) | the supplier's stamp |
| 74 | `systems/buses.js:52` | Bus popup route alerts: the bus row's route_id matched against AlertFeed's route selectors (routeAlertsBlock -> matchRouteAlerts, … | record.latest.route_id | vehicle envelope and AlertFeed | AlertFeed alertsIndex byRoute ("bus\|<route>") | routeAlertsJoin("bus") (shared.js:3522; helpers.js:6625-6629) returns true: alertSystemArchive("bus") is null, since ALERT_SYSTEM_ARCHIVES (helpers.js:6278) names no bus archive | the supplier's stamp |
| 75 | `systems/ferry.js:133` | The ferry dock's id sent to the server's arrivals index as /api/ferry-arrivals/{id}?g=<stamp>, by the popup (descriptor url) and the panel … | stop.id | ferryStops | server ferry arrivals index behind /api/ferry-arrivals | tableG(["ferry"], answer.stamps) (ferry.js:102; helpers.js:6381-6385), the stamps of the ferryStops answer that built this dock, carried as ?g= by stampedUrl (helpers.js:6375-6377). | the supplier's stamp |
| 76 | `systems/ferry.js:155` | Dock popup station alerts, station half: the dock's own id and route ids matched against AlertFeed's stop and route selectors (stationAlertsBlock -> … | s.id and s.routes (the stop object of the current ferryStops table) | ferryStops and AlertFeed | AlertFeed alertsIndex byStop/byRoute ("ferry\|<id>") | stationAlertsJoin("ferry") (shared.js:3509; helpers.js:6597-6601) = sameStamp(tableStamp("ferryStops","ferry"), alertStamps.ferry), strict | the supplier's stamp (fixed: item 38) |
| 77 | `systems/ferry.js:155` | Dock popup station alerts, board half: the board rows' route ids folded into the route set matched against AlertFeed's route selectors … | row.route_id of each row in body.routes (the board body) | board envelope and AlertFeed | AlertFeed alertsIndex byRoute ("ferry\|<route>") | alertsBoard("ferry", b) (shared.js:3509; helpers.js:6615-6620) = sameStamp(envelopeStamps(b.static_generations).ferry, alertStamps.ferry), otherwise the board is dropped and the stop's own ids are … | the supplier's stamp (fixed: item 38) |
| 78 | `systems/ferry.js:160` | Dock popup route headings: the first board row's route_id resolved to the heading ink (ferryArrivalsHtml colorFor, helpers.js:4660) | rows[0].route_id of each bucket in body.routes | board envelope | ferryRoutes (ferryRouteColors) | ferryColorFor(routeId) (ferry.js:160, 18-20) -> ferryColorsJoined(ferryRoutesJoined()) -> staticJoin(["ferryRoutes"], "ferry") (ferry.js:31-33) with joinStamps() = joinStampsOverride = … | the supplier's stamp |
| 79 | `systems/ferry.js:169` | R3 kicker marks on the dock popup: each of the dock's own route ids resolved to a hull colour (ferry.js:171) and a spoken name (ferry.js:172) … | station.routes (stop.routes of the descriptor's stop, ferry.js:135) | ferryStops | ferryRoutes (ferryRouteColors, ferryRouteNames) | ferryStationRoutesJoined() (ferry.js:36-38, 169) = tableSuppliedJoin("ferryStops", ["ferryRoutes"], "ferry") (helpers.js:6561-6564), passed to ferryColorFor(routeId, joined) and … | the supplier's stamp (fixed: item 39) |
| 80 | `systems/ferry.js:178` | Station panel row link for a ferry dock: the registry key the drawn row carries, looked up in the registry at click (stationRowButton, … | entry.key = `ferry\|${stop.id}` | ferryStops | stationRegistry (the current ferryStops entries) | stationLinkOpens(drawn, stationLinkStamp(now)) (stations.js:393; helpers.js:6568-6579), with drawn = stationLinkStamp(entry) taken at draw (stations.js:390) = the ferryStops table's ferry stamp via … | the supplier's stamp (fixed: item 33) |
| 81 | `systems/ferry.js:186` | Station panel route chips for a ferry dock: the entry's own route ids shown as chips (stationChipStyle, stations.js:315-316, from stationRowButton … | entry.routes (stop.routes) | ferryStops | none: the ferry registry entry carries no colorFor (ferry.js:177-196) | none: with colorFor absent, stationChipStyle takes the fixed #546e7a (stations.js:315-316), and the chip text is the id itself (stations.js:369) | not of this class |
| 82 | `systems/ferry.js:195` | Station panel board sentences: each panel arrival row's route_id resolved to a name through the ferry registry entry's nameFor (shapeStationArrivals, … | row.route_id of each row in panelBody.routes | board envelope | ferryRoutes (ferryRouteNames) | ferryNamesJoined() (ferry.js:42-44, 195) -> staticJoin(["ferryRoutes"], "ferry") (ferry.js:32) with joinStamps() = joinStampsOverride = envelopeStamps(panelBody.static_generations) (stations.js:756) | the supplier's stamp |
| 83 | `systems/ferry.js:251` | Boat popup route alerts: the boat row's route_id matched against AlertFeed's route selectors (routeAlertsBlock -> matchRouteAlerts, … | record.latest.route_id | vehicle envelope and AlertFeed | AlertFeed alertsIndex byRoute ("ferry\|<route>") | routeAlertsJoin("ferry") (shared.js:3522; helpers.js:6625-6629) = sameStamp(rowsStamps.ferry, alertStamps.ferry) | the supplier's stamp (fixed: item 38) |
| 84 | `systems/ferry.js:256` | Boat popup: the boat row's route_id resolved to the head name (ferry.js:256) and title ink colour (ferry.js:257) in ferryBoatPopupHtml … | record.latest.route_id | vehicle envelope | ferryRoutes (ferryRouteNames, ferryRouteColors) | ferryNamesJoined()/ferryColorFor (ferry.js:18-20, 39-44) -> staticJoin(["ferryRoutes"], "ferry") (ferry.js:32) with joinStamps() = rowsStamps.ferry (helpers.js:6514-6516; noteRowsStamps at map.js:91) | the supplier's stamp |
| 85 | `systems/ferry.js:261` | Boat popup title mark: markerMarkHtml(record.marker) re-reads the hull the marker carries, beside the name and ink resolved now | boat.route_id as of the apply that last re-iconed the marker | vehicle envelope | ferryRoutes (ferryRouteColors), through the drawn icon | none when read: the hull was last resolved by ferryColorFor under rowsStamps.ferry at the gate (ferry.js:332-337) or at creation (ferry.js:350-357) | the supplier's stamp |
| 86 | `systems/ferry.js:280` | Boat accessible name: the boat row's route_id resolved to the route name (ferryMarkerName -> ferryBoatName, called at ferry.js:299, 343, 364) | boat.route_id (record.latest.route_id in the stale sweep) | vehicle envelope | ferryRoutes (ferryRouteNames) | ferryNamesJoined() (ferry.js:42-44) -> staticJoin(["ferryRoutes"], "ferry") (ferry.js:32) with joinStamps() = rowsStamps.ferry (helpers.js:6514-6516) | the supplier's stamp |
| 87 | `systems/ferry.js:332` | Boat hull colour: the boat row's route_id resolved to a colour (ferryColorFor, here for a kept boat and at ferry.js:350 for a new one) | boat.route_id | vehicle envelope | ferryRoutes (ferryRouteColors) | ferryColorFor(boat.route_id) (ferry.js:18-20) -> staticJoin(["ferryRoutes"], "ferry") (ferry.js:31-33) with joinStamps() = rowsStamps.ferry, set by noteRowsStamps in applyRows (map.js:91) just before … | the supplier's stamp |
| 88 | `systems/ferry.js:333` | The ferry re-icon gate: a boat is re-iconed when its resolved colour or icon state differs from the record's | resolved colour of boat.route_id vs record.color (and … | vehicle envelope | ferryRoutes (ferryRouteColors), through the colour just resolved | record.color !== color \|\| record.iconState !== iconState (ferry.js:333), color = ferryColorFor(boat.route_id) (ferry.js:332) under rowsStamps.ferry (map.js:91) | the supplier's stamp |
| 89 | `systems/ferry.js:64` | Ferry route lines: each route in the routes answer is drawn dashed in pathColor(route.color, FERRY_FALLBACK_COLOR) from the same route object … | route.id | ferryRoutes | ferryRouteColors, ferryRouteNames (built from the same answer) | none, and none needed: one answer, one swap | the supplier's stamp |
| 90 | `systems/path.js:105` | Reload correction: on a pathRoutes reload, record.routeId and record._segId are nulled inside the swap (path.js:105-115), so the next applyPath … | train.route_id (joined again at the next apply) | vehicle envelope | pathRouteColors, pathRouteIndex | pathRoutesJoined() = staticJoin(["pathRoutes"], "path") under rowsStamps.path at the next apply (path.js:342, 368) | the supplier's stamp |
| 91 | `systems/path.js:160` | The PATH station's id sent to the server's arrivals index as /api/path-arrivals/{id}?g=<stamp>, by the popup (descriptor url) and the panel … | station.id | pathStops | server PATH arrivals index behind /api/path-arrivals | tableG(["path"], answer.stamps) (path.js:126; helpers.js:6381-6385), the stamps of the pathStops answer that built this station, carried as ?g= by stampedUrl (helpers.js:6375-6377). | the supplier's stamp |
| 92 | `systems/path.js:175` | PATH station popup board rows: each arrival row's route_id resolved to its badge colour (path.js:175, read at helpers.js:4487) and its route name … | a.route_id of each row in body.directions | board envelope | pathRoutes (pathRouteColors, pathRouteNames) | pathColorsJoined()/pathNamesJoined() (path.js:42-47), whose default pathRoutesJoined() = staticJoin(["pathRoutes"], "path") (path.js:34-36 | the supplier's stamp |
| 93 | `systems/path.js:183` | R3 kicker marks on the PATH station popup: each of the station's own route ids resolved to a diamond colour and a spoken name (markFor at … | station.routes (the descriptor's station, path.js:162) | pathStops | pathRoutes (pathRouteColors, pathRouteNames) | pathStationRoutesJoined() (path.js:39-41, 183) = tableSuppliedJoin("pathStops", ["pathRoutes"], "path") (helpers.js:6561-6564): sameStamp(tableStamp("pathRoutes","path"), … | the supplier's stamp (fixed: item 39) |
| 94 | `systems/path.js:192` | Station panel row link for a PATH station: the registry key the drawn row carries, looked up in the registry at click (stationRowButton, … | entry.key = `PATH\|${station.id}` | pathStops | stationRegistry (the current pathStops entries) | stationLinkOpens(drawn, stationLinkStamp(now)) (stations.js:393; helpers.js:6568-6579), with drawn = stationLinkStamp(entry) taken at draw (stations.js:390) = the pathStops table's path stamp via … | the supplier's stamp (fixed: item 33) |
| 95 | `systems/path.js:207` | Station panel board sentences: each panel arrival row's route_id resolved to a name through the PATH registry entry's nameFor (shapeStationArrivals, … | row.route_id of each row in panelBody.directions | board envelope | pathRoutes (pathRouteNames) | pathNamesJoined() (path.js:45-47, 207) -> staticJoin(["pathRoutes"], "path") (path.js:35) with joinStamps() = joinStampsOverride = envelopeStamps(panelBody.static_generations), set by withJoinStamps … | the supplier's stamp |
| 96 | `systems/path.js:209` | Station panel route chips: each of a PATH registry entry's own route ids painted through the entry's colorFor (stationChipStyle, stations.js:315-316, … | entry.routes (station.routes ?? [], path.js:200) | pathStops | pathRoutes (pathRouteColors) | pathColorsJoined(pathStationRoutesJoined()) (path.js:209, 39-41) = tableSuppliedJoin("pathStops", ["pathRoutes"], "path") (helpers.js:6561-6564); rowsStamps and the board override are not read | the supplier's stamp (fixed: item 39) |
| 97 | `systems/path.js:245` | a PATH train's diamond: the vehicle row's route_id resolved to its colour (pathIcon, path.js:245), drawn at creation and at the re-icon | train.route_id | vehicle envelope | pathRoutes (pathRouteColors) | pathColorsJoined() (path.js:42-44) -> staticJoin(["pathRoutes"], "path") against joinStamps() = rowsStamps (helpers.js:6537-6539), the stamp of the envelope whose row is applied | the supplier's stamp |
| 98 | `systems/path.js:257` | PATH train popup: the vehicle row's route_id resolved to the head name (path.js:257) and title ink colour (path.js:258) in pathTrainPopupHtml … | record.latest.route_id | vehicle envelope | pathRoutes (pathRouteNames, pathRouteColors) | pathNamesJoined()/pathColorsJoined() (path.js:42-47) -> staticJoin(["pathRoutes"], "path") (path.js:35) with joinStamps() = rowsStamps.path (helpers.js:6514-6516; noteRowsStamps at map.js:91) | the supplier's stamp |
| 99 | `systems/path.js:264` | PATH train popup title mark: markerMarkHtml(record.marker) re-reads the diamond the marker carries, beside the title name and ink resolved now | train.route_id as of the apply that last re-iconed the marker | vehicle envelope | pathRoutes (pathRouteColors), through the drawn icon | none when read: markerMarkHtml(record.marker) (shared.js:2751-2755) re-reads the diamond pathIcon last resolved under rowsStamps.path, either at the gate (path.js:356-361) or at creation … | the supplier's stamp (fixed: item 33 (the re-walk)) |
| 100 | `systems/path.js:301` | PATH train accessible name: the vehicle row's route_id resolved to the route name (pathMarkerName -> pathTrainName, called at path.js:311, 359, 386) | train.route_id (record.latest.route_id in the stale sweep) | vehicle envelope | pathRoutes (pathRouteNames) | pathNamesJoined() (path.js:45-47) -> staticJoin(["pathRoutes"], "path") (path.js:35) with joinStamps() = rowsStamps.path (helpers.js:6514-6516) | the supplier's stamp |
| 101 | `systems/path.js:344` | PATH slice cache: record.latest._route is reused for a new row when its segment string matches and the row and routes table still join | `${train.route_id}\|${train.prev_time}\|${train.stop_id}` vs … | vehicle envelope | pathRoutes (pathRouteIndex), through the cached slice | record._segId === segId && record.latest._route && joined (path.js:344), joined = pathRoutesJoined() under rowsStamps.path (path.js:342) | the supplier's stamp (fixed: item 33) |
| 102 | `systems/path.js:346` | PATH glide slice: the vehicle row's route_id looked up in the glide index (computePathRouteSlice, here and at path.js:378 for a new record) | train.route_id | vehicle envelope | pathRoutes (pathRouteIndex) | (joined ? pathRouteIndex : PATH_NO_ROUTES) with joined = pathRoutesJoined() = staticJoin(["pathRoutes"], "path") (path.js:342, 34-36, 378) and joinStamps() = rowsStamps.path from noteRowsStamps … | the supplier's stamp |
| 103 | `systems/path.js:357` | the PATH re-icon gate: a train's diamond, resolved under the rows' stamp of the poll that drew it, is re-resolved when its route_id or the rows' … | train.route_id, and the rows' stamp the diamond was resolved under … | vehicle envelope | pathRoutes (pathRouteColors), through the icon already drawn | record.routeId !== train.route_id \|\| record.rowsStamp !== stamp, with stamp = rowsStamps.path ?? null (path.js:356-357), right after record.latest = train (path.js:348) with only comments between. | the supplier's stamp (fixed: item 33 (the re-walk)) |
| 104 | `systems/path.js:69` | PATH route lines: each route in the routes answer is drawn in pathColor(route.color) from the same route object (buildPathRoutes, path.js:62-97), … | route.id | pathRoutes | pathRouteColors, pathRouteNames, pathRouteIndex (built from the same … | none, and none needed: the id and its colour, name and geometry come from one response, swapped with the tables in one transaction | the supplier's stamp |
| 105 | `systems/shared.js:2455` | A PATH station dot or ferry dock kept by an open popup across a pathStops/ferryStops swap takes the built marker's style and label (adoptStationLook, … | none: the kept marker is matched to the new entry by sameStationEntry … | pathStops / ferryStops | the new answer's built marker: stationMarkStyle([]) for PATH … | none | not of this class (Claude's ruling 3; two nameless entries a Known gap) |
| 106 | `helpers.js:2735` | contributorWords (subway board line, rendered inside the board's withJoinStamps): the station's own route ids are mapped to feed groups and compared … | board.stationRoutes (station.routes passed to boardFreshness, … | subwayStops | SUBWAY_ROUTE_GROUPS, a frozen constant (helpers.js:2479) | none (none needed) | not of this class |
| 107 | `helpers.js:5316` | stationAlertRouteIds as the stations.js callers reach it: the panel board's rows' route ids are merged into the alert route set and looked up in … | each panelBody row's route_id | board envelope | alertsIndex.byRoute (AlertFeed's ids) | alertsBoard(system, panelBody) at every caller (shared.js:3509; stations.js:470, 836, 921): the board's own envelopeStamps(body.static_generations)[archive] against alertStamps[archive] by sameStamp … | the supplier's stamp (fixed: item 38) |
| 108 | `helpers.js:5333` | stationAlerts / stationAlertRouteIds (5316) as the stations.js callers reach it: the station's own id and routes are looked up in alertsIndex … | station.id and station.routes (panelStation / the moved entry) | stations table … | alertsIndex (AlertFeed's ids) | None inside the helper. Every caller gates it with stationAlertsJoin (shared.js:3509; stations.js:468, 835, 916), which compares the stations table's stamp with alertStamps by sameStamp … | the supplier's stamp (fixed: item 38) |
| 109 | `helpers.js:6310` | stampJoins as reached from staticJoin (crossLinkHtml shared.js:2950, the NJT glide njt.js:600-606) and from withJoinStamps (renderStation … | NJ Transit vehicle rows' stop and route ids | vehicle envelope \| board envelope | njtStops, njtRoutes | stampJoins(tableStamp, envelopeStamp) returns true when envelopeStamp is null (helpers.js:6310-6313): rowsStamps without njt after an envelope that names none (noteRowsStamps 6481-6485), or … | the supplier's stamp |
| 110 | `helpers.js:6433` | reloadedRowFocus: where panel focus goes when rows are rebuilt at a reload (sameStationEntry by key) | the focused row's key from the old entries, against the new entries … | the old stations-table answer | the new stations-table answer's entries | none, on purpose (ruling 28) | not of this class (Claude's ruling 3; two nameless entries a Known gap) |
| 111 | `helpers.js:6561` | tableSuppliedJoin: the table-to-table gate for a station's own route ids (kicker tags and names, registry colorFor chips) against the routes table | station.routes of a stations-table entry (callers … | the stations table (njtStops / railroadStops / pathStops / … | the routes table (njtRoutes / railroadRoutes / pathRoutes / … | sameStamp(tableStamp(supplier, archive), tableStamp(name, archive)) for every name (helpers.js:6561-6564); no envelope is read | the supplier's stamp (fixed: item 39) |
| 112 | `map.js:91` | applyRows: every vehicle row a source applies is joined, in source.apply and in later renders, under the stamp its envelope named | every vehicle row's route and stop ids | vehicle envelope | every static table the apply paths and vehicle popups read | rowsStamps, set by noteRowsStamps(key, body.static_generations) at map.js:91 before source.apply(rows) at 93 | the supplier's stamp (fixed: item 33) |
| 113 | `systems/shared.js:2315` | takeStaticTable: every entry and table built from one answer is later joined under the stamps that answer named | every id the answer supplies (stations' ids and routes, route ids and … | the loader's own table (njtStops, njtRoutes, subwayStops, … | staticTables.get(name).stamps, read by staticTableStamps / tableStamp … | answer.stamps, from the response's own X-Static-Generations header (staticAnswerStamps shared.js:2201-2205), is set at 2314-2315 before staged.commit() at 2317 and restored in the catch at 2319-2320. | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 114 | `systems/shared.js:2315` | takeStaticTable on a railroad answer that carries only one system: the other system's stations and lines stay (replaceStations inScope … | the kept system's station ids and routes, and its route keys | railroadStops / railroadRoutes (the earlier answer that … | railroadStops / railroadRoutes | table.stamps = the stamps railroadTakenStamps makes (railroad.js:50-58, called at 83 and 289, passed at 84 and 291): the answer's stamp for each system it carries, the kept table's stamp for the … | the supplier's stamp (fixed: item 39) |
| 115 | `systems/shared.js:2441` | replaceStations finds the open popup's old entry in the new stations table to keep the popup open on the same station (sameStationEntry … | the open entry's id and served name from the old table, against each … | the old stations-table answer | the new stations-table answer's entries | none, on purpose: an identity match across generations on id plus name, or a name unique in both tables | not of this class (Claude's ruling 3; two nameless entries a Known gap) |
| 116 | `systems/shared.js:2455` | replaceStations gives the moved popup's old marker to the new entry (same.marker = kept, 2435) | the marker's look (ring or dot, permanent name tooltip, hub class), … | subwayStops (likewise every stations loader): answer B, … | answer B's built marker (stationMarkStyle / ferryDockStyle keys, … | none needed: the kept marker takes the style, icon and label of the marker answer B built for entry B, undone with the swap | the supplier's stamp (fixed: item 39) |
| 117 | `systems/shared.js:2543` | afterStationsReplaced step 2: open vehicle popups re-rendered against the swapped stations table ('Also here' and every other vehicle-popup join) | each open popup's record.latest stop and route ids | vehicle envelope | the swapped stations table (njtStops / railroadStops) and the other … | rowsStamps through staticJoin (helpers.js:6537-6538), with the new table's stamp already set (takeStaticTable shared.js:2315, before staged.commit() at 2314) | the supplier's stamp (fixed: item 33) |
| 118 | `systems/shared.js:2950` | crossLinkHtml ('Also here'): a vehicle's stop id is looked up in the station registry (2933), gated (2938), and the entry's name drawn (2964) | the train row's stop_id (record.latest), as `NJT\|${t.stop_id}` … | vehicle envelope | stationRegistry (njtStops; railroadStops for LIRR/MNR) | staticJoin([table.loader], table.archive) at shared.js:2950, i.e. tablesJoin(staticTableStamps(loader), archive, joinStamps()) (helpers.js:6537-6538) | the supplier's stamp (fixed: item 33) |
| 119 | `systems/shared.js:3017` | Clicking an 'Also here' link: its data-station-key is found in the registry (3003) and that station's popup opens | data-station-key (entry.key, written at 2962) together with … | njtStops / railroadStops (the stations table whose entry … | stationRegistry | stationLinkOpens(drawn, stationLinkStamp(entry)) at shared.js:3017 (helpers.js:6568-6579): the stamp the key's table held when the link was drawn against the stamp that table holds now, for the … | the supplier's stamp |
| 120 | `systems/shared.js:3239` | renderStation: the board's rows rendered against the routes table through openStation.render(station, body) | body rows' route_id: for NJ Transit colorFor via njtBranch(routeId) … | board envelope | njtRoutes (njtRoutePaints/Names/ShortNames via njtBranch … | withJoinStamps(body.static_generations, ...) at shared.js:3239 sets joinStampsOverride to envelopeStamps (helpers.js:6521-6529) | the supplier's stamp |
| 121 | `systems/shared.js:3239` | renderStation: the open station's own route ids rendered against the routes table inside the same withJoinStamps (kicker tags and their accessible … | station.routes through popupRouteMarksHtml(station.routes, markFor) … | njtStops (likewise railroadStops / pathStops / ferryStops) | njtRoutes (railroadRoutes / pathRoutes / ferryRoutes) | tableSuppliedJoin(stations, [routes], archive) through njtStationRoutesJoined (njt.js:82-84), railroadStationRoutesJoined (railroad.js:43-45), pathStationRoutesJoined (path.js:39-41), … | the supplier's stamp (fixed: item 39) |
| 122 | `systems/shared.js:3292` | openStationArrivals: the open station's id is sent in openStation.url, and the server joins it to its arrivals rows | station.id inside openStation.url, built by stampedUrl (njt.js:270 | njtStops (the stations-table answer that built the entry) | the server's arrivals index for its rows' generation … | the URL's `g`, tableG(['njt'], answer.stamps) (helpers.js:6381-6385), which the server compares with its rows' stamp (backend/routes/njt.py:286-297) | the supplier's stamp |
| 123 | `systems/shared.js:3446` | loadAlerts builds the alert index: AlertFeed's stop and route ids, indexed for every station-alert and route-alert join | alert.stops / alert.routes per system (indexAlerts … | AlertFeed | alertsIndex, joined later to the stations tables, the board rows and … | alertStamps, set from the same answer by noteAlertStamps(body.static_generations) at shared.js:3449 (helpers.js:6632-6635), read strictly by stationAlertsJoin, alertsBoard and routeAlertsJoin … | the supplier's stamp (fixed: item 38) |
| 124 | `systems/shared.js:3509` | stationAlertsBlock, station side: the open station's own id is matched to AlertFeed stop selectors, and its own routes to AlertFeed route selectors | station.id (matchStationAlerts helpers.js:5231) and station.routes … | njtStops (or subwayStops / railroadStops / ferryStops) | alertsIndex.byStop / byRoute, keyed `${system}\|${id}` (indexAlerts … | stationAlertsJoin(system) at shared.js:3509: sameStamp(tableStamp(ALERT_SYSTEM_STATIONS[system], archive), alertStamps[archive]) (helpers.js:6597-6601, 6543-6553), strict | the supplier's stamp (fixed: item 38) |
| 125 | `systems/shared.js:3509` | stationAlertsBlock, board side: the route ids of the board's rows are added to the station's alert route set and matched to AlertFeed route selectors | row.route_id of every row in body (stationArrivalsRows … | board envelope | alertsIndex.byRoute (`${system}\|${route_id}`), AlertFeed's ids | alertsBoard(system, body) at shared.js:3509: sameStamp(envelopeStamps(body.static_generations)[archive], alertStamps[archive]) (helpers.js:6615-6620), else body is null and only the station's own ids … | the supplier's stamp (fixed: item 38) |
| 126 | `systems/shared.js:3522` | routeAlertsBlock: a vehicle popup's route id is matched against AlertFeed route selectors | route_id of the vehicle row (callers subway.js:51, buses.js:52, … | vehicle envelope | alertsIndex.byRoute (matchRouteAlerts helpers.js:5242-5247), … | routeAlertsJoin(system) at shared.js:3522: sameStamp(rowsStamps[archive], alertStamps[archive]) (helpers.js:6625-6628); the bus has no archive and joins as before Step 3 | the supplier's stamp (fixed: item 38) |
| 127 | `systems/shared.js:3732` | animateTrains, subway (3720), railroad (3733) and PATH (3755): each glides along record.latest._route, a slice reused from poll to poll by segId | the new row's segId `${route_id}\|${prev_time}\|${stop_id}` against … | vehicle envelope | subwayRoutes / railroadRoutes / pathRoutes geometry (the cached slice) | reuse now also requires staticJoin(['subwayRoutes'],'subway') (subway.js:693), railroadRoutesJoined(system) (railroad.js:677), pathRoutesJoined() (path.js:342), under rowsStamps | the supplier's stamp (fixed: item 33) |
| 128 | `systems/shared.js:3758` | animateTrains, NJ Transit: njtPointFor(record, now) glides along record.glide, made at apply time; no join at tick time | made at apply time: train.stop_id into njtStopCoords, train.route_id … | vehicle envelope | njtStops (njtStopCoords), njtRoutes (njtRouteIndex) | staticJoin(['njtStops'],'njt') and staticJoin(['njtStops','njtRoutes'],'njt') at njt.js:600-606 under rowsStamps | the supplier's stamp |
| 129 | `systems/shared.js:664` | refreshSubwayKey: subway trains' route ids checked against the routes table's geometry for each bullet's enabled state, its title and focus set, and … | record.latest.route_id of every subway train (subwayTrainRoutes … | vehicle envelope | subwayRoutes routeIndex (subwayRouteList 544-547), through … | staticJoin(['subwayRoutes'], 'subway') at shared.js:540 and subway.js:457, under rowsStamps (with the two-envelopes mark) | the supplier's stamp (fixed: item 33) |
| 130 | `systems/shared.js:736` | toggleRouteFocus: the pressed bullet's focus set, matched later against the ribbons' tags and the trains' route ids (applySubwayFocus … | focusedRoutes = subwayKeyFocusSets.get(id), which is … | the rider's selection of a bullet the key offered | subwayRibbons' tags and trains' route ids | none (none needed) | not of this class |
| 131 | `systems/shared.js:823` | paintZoomBand: the subway registry entries' own complex or routes (823) count hubs for data-label-band, and their routes lists set the Names toggle's … | none: entry.complex / entry.routes, the station's own fields, read … | subwayStops | stationRegistry (subway entries) and constants | none (none needed: entries and complexes come from one answer, replaced as a set) | not of this class |
| 132 | `helpers.js:2720-2722` | contributorHasRows, reached from shapeStationArrivals' boardLine (helpers.js:5621): row.route_id against SUBWAY_ROUTE_GROUPS and against … | row.route_id | board envelope (the rows and contributor.routes both come … | SUBWAY_ROUTE_GROUPS (constant) and the same body's systems block | none | not of this class |
| 133 | `helpers.js:5316-5322` | stationAlertRouteIds adds every board row's route_id to the station's route set before the byRoute match (5318-5320) | row.route_id of the body passed in | board envelope | alertsIndex.byRoute (AlertFeed) | none in the helper. Every caller passes alertsBoard(system, body) (stations.js:470, 836, 921; shared.js:3509 | the supplier's stamp (fixed: item 38) |
| 134 | `helpers.js:5333-5336` | stationAlerts and matchStationAlerts for NJ Transit, LIRR, Metro-North and ferry stations: the station's id against byStop and its routes against … | station.id and station.routes | the stations table: njtStops, railroadStops (per system), … | alertsIndex (AlertFeed) | none inside the helper. Every caller gates it with stationAlertsJoin(system) (stations.js:468, 835, 916 | the supplier's stamp |
| 135 | `helpers.js:5333-5336` | stationAlerts and matchStationAlerts for a subway station (callers stations.js:835 and 916, and the popup's shared.js:3509) | station.id and station.routes of a subwayStops entry | subwayStops (the B answer) | alertsIndex (AlertFeed) | none in the helper (stationAlerts 5333-5336, matchStationAlerts 5229-5236). Every caller gates it with stationAlertsJoin('subway') = sameStamp(tableStamp('subwayStops','subway'), alertStamps.subway): … | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 136 | `stations.js:1022` | The announcer: announcementWorthy(panelAnnounced, shaped) compares each bucket's sorted `${routeId}\|${trainNum}` set from the last announced board … | routeId (row.route_id) of the new board's rows | board envelope (the new body) and board envelope (the body … | panelAnnounced, the last announced shaped board | none | not of this class (Claude's ruling 7; a Known gap) |
| 137 | `stations.js:1130` | selectStation (stations.js:527) calls syncMapToStation(entry), which opens entry.marker's popup | none: the entry's own marker field, not an id lookup | the stations table answer that built the entry | none | none | not of this class |
| 138 | `stations.js:315-316` | Result-row chip colour for a ferry dock. The ferry registry entry has no colorFor (ferry.js:177-196), so colorFor = () => null and every ferry chip … | none (entry.routes[i] is printed as chip text only) | ferryStops | none | none (no join is made) | not of this class |
| 139 | `stations.js:316` | Result-row route chip colour: stationChipStyle calls entry.colorFor(routeId) for each of the station's own routes (stationRowButton, … | entry.routes[i]: the station's own route ids, station.routes from … | the station's stations table: njtStops, railroadStops (per … | njtRoutes (njtRoutePaints via njtBranch, njt.js:405-419) | tableSuppliedJoin(stops, [routes], archive) (helpers.js:6561-6564) = sameStamp(tableStamp(routes, archive), tableStamp(stops, archive)) (helpers.js:6543-6553), reached through njtStationRoutesJoined … | the supplier's stamp (fixed: item 39) |
| 140 | `stations.js:327-330` | AirTrain chip colour: scheduledColor(), a theme token (shared.js:414) | none | airtrain | none (CSS token --scheduled) | none | not of this class |
| 141 | `stations.js:331` | Subway chip colour: lineColor(routeId) (helpers.js:43-46) reads the constant LINE_COLORS (helpers.js:29) | entry.routes[i]: subway service ids from /api/subway-stops … | subwayStops | LINE_COLORS (a code constant, not a static-generation table) | none | not of this class |
| 142 | `stations.js:390-393` | Result-row click (NJ Transit, LIRR, Metro-North, PATH, ferry, AirTrain): findStationEntry(entry.key) (stations.js:502-504) looks the row's key up in … | entry.key captured in the row's closure (NJT\|id njt.js:336, … | the stations table answer that built the row: njtStops, … | stationRegistry (the stations tables on the page at click time) | stationLinkOpens(drawn, stationLinkStamp(now)) (stations.js:393; helpers.js:6568-6579). drawn = stationLinkStamp(entry), taken when the row was built (stations.js:390), is the row's own table's stamp … | the supplier's stamp (fixed: item 33) |
| 143 | `stations.js:390-393` | Result-row click for a subway row: findStationEntry(entry.key), then selectStation(entry.key), gated by stationLinkOpens | entry.key = subway\|id (subway.js:636) | the subwayStops answer that built the row (generation B … | stationRegistry | stationLinkOpens(stationLinkStamp(entry), stationLinkStamp(now)) at stations.js:390 and 393 (helpers.js:6568-6572, 6577-6579): the stamp subwayStops held when the row was drawn, compared with the … | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 144 | `stations.js:464` | sameStationEntry(panelStation, before, after) (helpers.js:6415-6427) carries the open station into the new table: system plus id and served name both … | panelStation.id (with .name) of the old entry | the old stations table answer that built panelStation … | the new stations table's entries (generation B) | none | not of this class (Claude's ruling 3; two nameless entries a Known gap) |
| 145 | `stations.js:468-471` | stationsReplaced re-takes the alert memo from the new entry: alertIdentities(shownAlerts(stationAlerts(alertsIndex, system, same, ...))) | same.id and same.routes (the new entry) | the stations table (the new answer) | alertsIndex (AlertFeed) | stationAlertsJoin(stationAlertSystem(same)) (stations.js:468; helpers.js:6597-6601), which compares the reloaded stations table's stamp, already the new answer's (takeStaticTable, … | the supplier's stamp (fixed: item 38) |
| 146 | `stations.js:470` | stationsReplaced memo re-take: the KEPT body's row route ids folded into the match (helpers.js:5318-5320) | row.route_id of the old panelBody | board envelope (the kept A body) | alertsIndex.byRoute (AlertFeed) | alertsBoard(stationAlertSystem(same), panelBody) (stations.js:470; helpers.js:6615-6620): the kept body's static_generations against alertStamps by sameStamp | the supplier's stamp (fixed: item 38) |
| 147 | `stations.js:495` | reloadedRowFocus(focusedKey, before, after, rowKeys) (helpers.js:6433-6439): the focused row's key is looked up in the old entries, then mapped … | focusedKey (data-station-key of a row built from the old table) | the stations table that built the row | the old entries, then the new entries and row keys | none | not of this class (Claude's ruling 3; two nameless entries a Known gap) |
| 148 | `stations.js:572` | fetchPanelArrivals asks entry.arrivalsUrl. The server joins the station id to its rows and answers 409 for a `g` other than the rows' generation … | station.id inside entry.arrivalsUrl (njt.js:270, railroad.js:348, … | the stations table that built the entry | the server's arrivals rows (their static generation) | `?g=` = tableG(archives, stamps) of the same stations answer (njt.js:226, railroad.js:290, path.js:126, ferry.js:102, subway.js:552), judged server-side by asked != [generations[_NJT_SYSTEM]] … | the supplier's stamp |
| 149 | `stations.js:658-660` | renderScheduledDetail: entry.airtrainRoutes filtered to the routes whose stations include entry.id | entry.id (the AirTrain station id) | airtrain | airtrain (entry.airtrainRoutes, the routes array of the same … | none needed: the id and the routes list are fields of one answer, captured in one registerStation call | the supplier's stamp |
| 150 | `stations.js:703-710` | Detail heading and accessible name from the selected entry's own fields (entry.name, systemLabel, wheelchair). | none: these are panelStation's own fields | the stations table that built panelStation | none | none | not of this class |
| 151 | `stations.js:756-757` | Board row route name: shapeStationArrivals calls nameFor(row.route_id) (helpers.js:5633) = entry.nameFor. | row.route_id of panelBody's rows (arrivals for NJ Transit, directions … | board envelope (panelBody.static_generations) | njtRoutes (njtRouteNames), railroadRoutes (railroadRouteNames), … | staticJoin([routes], archive) (helpers.js:6537-6539), reached through njtRoutesJoined (njt.js:74-76), railroadRoutesJoined(system) (railroad.js:38-40), pathRoutesJoined (path.js:34-36) and … | the supplier's stamp |
| 152 | `stations.js:760` | routes: entry.routes passed to boardFreshness as stationRoutes (helpers.js:5620, 2544-2563). | entry.routes (the station's own routes) | subwayStops (read only on subway boards | SUBWAY_ROUTE_GROUPS (a mirrored code constant, helpers.js:2479-2489) | none | not of this class |
| 153 | `stations.js:835-836` | renderStationAlerts (NJ Transit, LIRR, Metro-North, ferry): stationAlerts(alertsIndex, system, entry, ...) matches the station's own id against … | entry.id and entry.routes (panelStation) | the station's stations table: njtStops, railroadStops (per … | alertsIndex byStop and byRoute (AlertFeed, written in the same block … | stationAlertsJoin(system) (stations.js:835; helpers.js:6597-6601) = sameStamp(tableStamp(ALERT_SYSTEM_STATIONS[system], archive), alertStamps[archive]) | the supplier's stamp (fixed: item 38, 39) |
| 154 | `stations.js:835-836` | renderStationAlerts for a subway station: stationAlerts(alertsIndex, 'subway', entry, ...) matches the station's own id and routes against … | entry.id and entry.routes (panelStation, a subwayStops entry) | subwayStops (the B answer that built panelStation after a … | alertsIndex byStop and byRoute (AlertFeed) | stationAlertsJoin('subway') at stations.js:835 (helpers.js:6597-6601) = sameStamp(tableStamp('subwayStops','subway'), alertStamps.subway), with the board folded in only by alertsBoard … | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 155 | `stations.js:836` | renderStationAlerts: stationAlertRouteIds folds the board's row route ids into the route set matched against AlertFeed's route selectors … | row.route_id of panelBody's rows | board envelope | alertsIndex.byRoute (AlertFeed) | alertsBoard(system, panelBody) (stations.js:836; helpers.js:6615-6620) = sameStamp(envelopeStamps(panelBody.static_generations)[archive], alertStamps[archive]). | the supplier's stamp (fixed: item 38) |
| 156 | `stations.js:916-922` | stationAlertSpeech (NJ Transit, LIRR, Metro-North, ferry): the same stationAlerts match, for the change announcement and the memo … | panelStation.id and panelStation.routes | the station's stations table: njtStops, railroadStops (per … | alertsIndex (AlertFeed) | stationAlertsJoin(system) (stations.js:916; helpers.js:6597-6601): the stations table's stamp against alertStamps by sameStamp | the supplier's stamp (fixed: item 38, 39) |
| 157 | `stations.js:916-922` | stationAlertSpeech for a subway station: the stationAlerts match whose identities are announced and memoised | panelStation.id and panelStation.routes (a subwayStops entry) | subwayStops (the B answer that built panelStation) | alertsIndex (AlertFeed) | stationAlertsJoin('subway') at stations.js:916, then stationAlerts over panelStation at 920-922. tableStamp reads the stamp of the answer that built panelStation, and shared.js:2320 restores the old … | the supplier's stamp (fixed: item 35 (the re-walk)) |
| 158 | `stations.js:921` | stationAlertSpeech: the board's row route ids folded into the alert match whose identities are announced (helpers.js:5318-5320) | row.route_id of panelBody's rows | board envelope | alertsIndex.byRoute (AlertFeed) | alertsBoard(system, panelBody) (stations.js:921; helpers.js:6615-6620): the board's own envelope's stamp against alertStamps by sameStamp | the supplier's stamp (fixed: item 38) |
| 159 | `stations.js:923` | stationAlertSpeech: stationAlertAnnouncement(panelAlertsAnnounced, identities) (helpers.js:6138) compares the memo's alert identities with the new … | none: AlertFeed's own alert ids | AlertFeed (the memo's answer and the current one) | panelAlertsAnnounced, the last announced alert set | none | not of this class |

**The server's answers that name a stamp**, at `bf3e518`:

| # | Answer that names a stamp | Stamp read at | Data obtained at | An await between | It names the generation the data was obtained under |
| --- | --- | --- | --- | --- | --- |
| 1 | `/api/njt-stops`, the bare URL or the live `g`: `X-Static-Generations` and the `ETag`'s stamp, on the 200 and the 304 | `routes/njt.py:102`, sliced at `cache.py:498` | `routes/njt.py:85`, the generation taken once; the body from that object (`_stations_of`, made at `cache.py:591`) | no | yes |
| 2 | `/api/njt-stops`, the rows' `g` while the rows trail (item 32) | `routes/njt.py:144-145`, compared at `cache.py:643-648` | `routes/njt.py:139`, `njt_rows_generation` read once; its body made at `cache.py:653` | no | yes |
| 3 | `/api/njt-routes`, the bare URL or the live `g` | `routes/njt.py:191`, `cache.py:498` | `routes/njt.py:179`; `_routes_of` (`routes/njt.py:126-129`) | no | yes |
| 4 | `/api/njt-routes`, the rows' `g` while the rows trail (item 32) | `routes/njt.py:144-145`, `cache.py:643-648` | `routes/njt.py:139`; made at `cache.py:653` | no | yes |
| 5 | `/api/airtrain`, either URL | `routes/airtrain.py:35-38`, `cache.py:498` | `routes/airtrain.py:34`, the bytes and the payload one read at startup (`airtrain_static.py:35-36`) | no | yes |
| 6 | `/api/njt-stops` and `/api/njt-routes`, any other `g` (stale, malformed, repeated, or the rows' while they and the live one share a stamp) | as rows 1 and 3, the live generation's | as rows 1 and 3 | no | yes, the live generation's, under `no-cache` |
| 7 | `/api/njt-trains`, `static_generations` | `routes/njt.py:228` (`njt_rows_generation` through `_rows_generations`) | `routes/njt.py:221`, written with `njt_rows_generation` in one block at `pollers.py:1231-1259` | no | yes |
| 8 | `/api/njt-arrivals/{stop_id}`, rows held, its `g` the rows' stamp or none: `static_generations` | `routes/njt.py:276` | `routes/njt.py:275`, the rows' generation: `stop_name` (313) and the arrivals (314, written beside it at `pollers.py:1254`) | no | yes; a request with no `g` is answered as before Step 3 (item 23) |
| 9 | `/api/njt-arrivals/{stop_id}`, a stale `g`: the 409's header | `routes/njt.py:276`, compared at 287 | `routes/njt.py:275` | no | yes |
| 10 | `/api/alerts`, `AlertFeed.static_generations.njt` (item 37) | `feeds/alerts.py:577`, `read_stamp`, the reader handed in at `pollers.py:1812-1820` | the body, `njt_auth.py:764`, returned through `njt_post` to `feeds/alerts.py:571` | no await of the poll or of another feed (item 37); inside the token door, the per-request client's close (`_httpx_post`'s `async with`) yields after the body arrives and before `njt_post` returns | yes at the fetch's level; the door's close is a residual of a few event-loop turns, accepted (Claude's ruling 8; a Known gap) |
| 11 | `/api/alerts`, the handler's copy | `routes/status.py:112` | `routes/status.py:90`, the same entry, written in one block by the poller | no | yes |
| 12 | `/api/alerts`, naming none because no generation was held when NJ Transit's response arrived (a cold start) | `feeds/alerts.py:577` (None) | as row 10 | as row 10 | no generation was held, and none is named; item 38 joins it to no stamped table |
| 13 | `/api/alerts`, naming none because the held generation's stamp cannot be made (item 30) | `cache.py:668-672`, the fault arm | as row 10 | as row 10 | none is named, by item 30; that generation's stations answer names none too; stands as ruled (Claude's ruling 4) |
| 14 | `/api/njt-stops`, `/api/njt-routes`, `/api/airtrain` when a stamp, an `ETag` or a body cannot be made (item 30) | none named (`cache.py:590-595`) | the live generation | no | none named, by item 30; stands as ruled (Claude's ruling 4) |
| 15 | `/api/njt-trains` while the rows' generation's stamp cannot be made (item 30) | none named (`cache.py:668-672`) | `routes/njt.py:221` | no | none named, by item 30; stands as ruled (Claude's ruling 4) |
| 16 | `/api/njt-arrivals/{stop_id}` with a `g`, rows held, the rows' generation's stamp unmakeable (item 30) | none (`cache.py:668-672`), so the 409's check is skipped | `routes/njt.py:275, 303-305` | no | no: a `g` there comes from another generation's table and is not refused; item 30's fallback, stands as ruled (Claude's ruling 4) |
| 17 | `/api/njt-arrivals/{stop_id}` while no decoded rows are held | none (no rows generation) | `routes/njt.py:303`, the live generation's stops: the 404's test and `stop_name`, and no rows | no | no generation to name; item 23's ruled case: no rows are served and the page prints no board `stop_name`; stands as ruled (Claude's ruling 5) |
| 18 | `/api/njt-trains` and the boards: what the stamp claims about the realtime ids | `routes/njt.py:228, 276` | `feeds/njt.py:1673`; the publisher's ids pass a membership test against the held generation | no | the generation decoded under, as a proxy for the publisher's live ids (F07's watch); the design's premise, not a defect of this class (Claude's ruling 6) |
| 19 | `/api/alerts`: what the stamp claims about the alerts' ids | `feeds/alerts.py:577` | `feeds/alerts.py:350-354`, the raw `informed_entity` ids | no | the generation held at the response, as a proxy (Q24 states the limit); the design's premise, not a defect of this class (Claude's ruling 6) |
| 20 | `/api/status`: `njt_feeds.generation`, `static_archives.njt.generation` | `pollers.py:1222`; `static_refresh.py:1299, 1317` | `pollers.py:1131-1133`; `static_refresh.py:1299` | no | yes (digests, not stamps) |
| 21 | Every other answer | none named: the subway, railroad, PATH, ferry and bus envelopes and boards, and the other nine static endpoints, name no stamp until Step 4 | | | |

**The gates.** Every tier run locally under `CI=1`, each port killed by port first, on the code commit's tree, fingerprinted before and after (the diff from `027a787` and the status, unchanged across the run and equal to the commit's).

| Gate | `027a787` | `bf3e518` (correction round 2, the code) |
| --- | --- | --- |
| ruff, ruff format, contract lint, mypy (31 files) | clean | clean |
| pytest | 3538 passed, 1 skipped | 3542 passed, 1 skipped |
| node | 456 | 458 |
| 2026-09-05 harness | `15 passed: 4 VERIFIED, 2 PARTLY, 0 REFUTED, 8 FIXED, 1 MEASURED` | the same |
| 2026-10-12 harness | `13 passed: 5 VERIFIED, 1 PARTLY, 0 REFUTED, 7 FIXED` | the same |
| A06 frontend witness alone | exit 0, PARTLY, 45 checks | the same, its 45 check lines and its DISPOSITION line word for word |
| e2e | 413 passed | 431 passed (R2v, R2w for five families, R2x, R2y, R2z for three, R3a to R3g) |
| contract API | 48 passed | 47 passed, 1 failed (below) |
| contract e2e | 6 passed | 6 passed |

The contract API figure is the tier's run alone on that tree. Its one failure, `test_damaged_njt_geometry_degrades_on_a_cold_start_and_is_refused_over_lines`, is the first of this machine's known local pair (round 1's gates): run alone it then failed 2 of 3 runs at `027a787`'s code and passed 3 of 3 at `bf3e518`, and its subject, a damaged geometry's cold start, is not this round's. The gate script's own run of the tier failed three, that pair (`test_most_subway_groups_down_reaches_healthz` the other) and `test_njt_publication_without_shapes_is_promoted_cold_and_refused_over_lines` (a mint cooldown, as in round 1's first gate run); the other two passed in the tier's run alone. The script's contract e2e run was torn down mid-run, 4 passed and 2 refused a connection, when the tier's run alone started beside it and killed its ports: an error of the run, not of the code; the tier was then run alone, 6 passed. Two earlier gate runs of this round's code are not the commit's: the first failed the 2026-10-12 harness's A12, before PATH's gate was narrowed (choice 33), and the second was stopped when the re-walk found the commit tails (choice 34). The documents commit's own gate is in its message.

**The witness.** Exit 0, 45 of 45 checks, its 45 check lines and its DISPOSITION line word for word as at `027a787`. 658 NJ Transit boards asked and 4 answered 409, none printed; item 33's counts 0 and 0 at its 4 steps, beside 29,706 links and 14,851 glides while the stamps agreed. Item 38 does not move its world: in it, `AlertFeed` names a held generation's stamp at every sample. Its probe's stub of the alerts fetch takes the stamp readers and reads them where its response arrives, so the probe still reads the policy from the real poller.

**The mutations, this round.** Each in a scratch worktree of its own at `bf3e518`, never in the live tree, the runner kept outside the repository and outside any directory a review agent is given; each red after (killed) and green before (the commit's own gates, above). All 25 are killed, each by the test named; a pytest killer runs with `-x`, so the test named is the first to fail. The first 21 were also run, with the same results, at a base of the working tree before the last fixes, and 75 and 76 at a second.

| # | Mutant | Killed by |
| --- | --- | --- |
| 54 | Item 37: the stamp read after the gather, as built at `027a787` | `test_alerts_name_the_generation_held_when_njts_own_response_arrived` (B, not A) |
| 55 | Item 37: the stamp read before the fetch begins | `test_alerts_name_the_generation_held_when_a_held_njt_response_arrives` (A, not B) |
| 56 | Item 37: an undecodable NJ Transit response moving the stamp | `test_an_undecodable_njt_response_leaves_the_stamp_as_it_was` |
| 57 | Item 38: an `AlertFeed` naming none joined to a stamped table, as built | `helpers.test.js` (Q24's line and item 38); R2v (the closure on its station before any swap) |
| 58 | Item 38: the banner gated with the stations | R2v (the agency-wide alert gone from the banner) |
| 59 | Item 39: a station's route ids judged under the board's envelope, as built | `helpers.test.js` (item 39); R2w, all five families (the tag at the one-second render) |
| 60 | Item 39: a station's route ids judged under the rows' stamp | `helpers.test.js` (item 39); R2w, all five; R2g |
| 61 | Item 39: two unstamped tables read as differing | `helpers.test.js` (item 39, the unstamped pair); the existing `pins.spec.js` P3a, P3c, P5a and P5f and `stations.spec.js` A1t (the full e2e suite: 426 of 431 passing) |
| 62 | Section 7: the link opened by the join check alone | R2s (the press once B's rows are applied) |
| 63 | Section 7: the rows' stamp over the live generation's tables | `test_alternating_requests_make_two_bodies_per_endpoint` (stop 105's name) |
| 64 | The sweep: a board's route ids folded into the alert join under the table's stamp, as built | R2x |
| 65 | The sweep: a vehicle row's route alerts joined whatever the stamps, as built | R2y |
| 66 | The sweep: the subway's cached slice reused across stamps, as built | R2z subway |
| 67 | The sweep: the railroad's cached slice reused across stamps, as built | R2z LIRR |
| 68 | The sweep: PATH's cached slice reused across stamps, as built | R2z PATH |
| 69 | The sweep: a PATH train re-iconed on its route id alone, as built | R2z PATH (the colour A's table gave its route id); R3g |
| 70 | The sweep: the subway key joining the trains' route ids across stamps, as built | R2z subway (the key's routes) |
| 71 | The sweep: the ribbons' tags joining the trains' route ids across stamps, as built | R2z subway (the 1 ribbon counting the 2 train) |
| 72 | The sweep: a reload's build tagging its ribbons from the old table's route ids, as built | R3b |
| 73 | The sweep: a one-system railroad answer's stamps taken whole, as built | R3a |
| 74 | The sweep: a result row opening whatever its key names now, as built | R3c |
| 75 | The sweep: an apply that throws part way leaving its rows joined under the new envelope's stamp, as built | R3d |
| 76 | The sweep (its critic): the marker kept across a swap keeping the replaced table's look, as built | R3e |
| 77 | The sweep's re-walk: a commit's tail unguarded, the stamp undone while the new tables stand, as built | R3f |
| 78 | The sweep's re-walk: PATH's re-icon gate after the calls that can throw, as first built this round | R3g |

**Owed to Step 4 (Amended 2026-12-16, correction round 2), each with its first test.**

- **The rows' stamp at an empty poll that keeps the last rows.** `applyRows` moves the stamp only where rows are applied, which is right, and nothing pins it: moving `noteRowsStamps` up beside `noteLiveStamps` passes the node tests, the witness and every e2e test. NJ Transit clears on an empty poll, so the two are the same at this step. First test: `reload.spec.js`, a stamped family's empty poll naming a new stamp, the kept rows read under the stamp they came with.
- **A first load whose commit throws.** `takeStaticTable` restores `loaded` with the stamp, which is right, and nothing pins the first-load half: leaving `loaded` true passes the node tests, the witness and every e2e test. First test: `reload.spec.js`, a first load whose commit throws once, its retry drawing the table.
- **The witness prints item 32's and item 36's policy and turns red on neither.** With the rows' `g` answered live, or `AlertFeed`'s stamp read at the answer, it exits 0 at 45 of 45. Step 4's rewrite of the witness judges both, and item 37's.
- **`AlertFeed` must name every archive whose tables Step 4 stamps, in the same step.** Under item 38 a stamped table with an unnamed feed shows no station alerts.
- **A railroad board's `g` when an answer names one system's stamp alone** (the sweep): `tableG` makes no `g` unless the answer names both railroad archives, so a first answer naming one leaves every railroad board's URL bare. A reload no longer drops the other system's stamp (`railroadTakenStamps`, item 39), so only a first answer can. Dormant: no server names a railroad stamp, and the railroad's board takes no `g`, until Step 4 settles both. First test: `reload.spec.js`, a first railroad answer naming the LIRR's stamp alone, its boards' URLs and the server's answer to them.

Five more, from Claude's pass on `6217141` (Amended 2026-12-16): things the code does right that no test pins. Each of Claude's mutants below passes all 45 tests of `reload.spec.js`, and the first of them passes `test_static_stamp.py` and `test_api.py`'s alert tests too.

- **A reader that raises costs its system the stamp, never its alerts** (choice 24): removing the guard in `read_stamp` passes. First test: `test_static_stamp.py`, a reader that raises, the alerts kept and no stamp named.
- **A board whose envelope names no stamp is not folded into a named feed's alerts** (choice 25's symmetry in `alertsBoard`): folding it passes. First test: `helpers.test.js`.
- **The rows of two envelopes mark every archive either envelope named** (choice 32): marking only the new envelope's passes. First test: `reload.spec.js`, an apply that throws under an envelope naming no stamp, the kept rows joined to nothing.
- **The announcer's alert identities take the board's half of item 38** (`stationAlertSpeech`): handing it the kept board passes, since the announcer speaks no header for R2x's watch to forbid. First test: R2x, the announcer silent on alerts while the kept board is out.
- **A vehicle's route alerts are judged under the rows' stamp, not the table's** (`routeAlertsJoin`): judging them by `stationAlertsJoin` passes R2y, where the two stamps move together. First test: R2y with the tables moved by a board's 409 and the rows not yet.

One line, no test owed: a first load read as a reload while its commit runs passes every e2e test; it drops each record's cached slice and skin for the next poll to remake, and Claude found no difference a rider sees.

**Choices made where the prompt is silent, this round.**

24. **Item 37's reader is handed in as `stamp_readers`**, a keyword mapping an alert system to a reader of no arguments, so `feeds/alerts.py` reads no app state; its readings come back in `AlertsFetch.stamps` for the systems that decoded, defaulted like `headers` so a construction that predates it names none. A reader that raises costs its system the stamp for that poll (logged, the stamp left off), never its alerts. Item 36's alerts world in `test_static_stamp.py` was rebuilt on the real fetch and the real poll, its two tests' expectations unchanged, and the 13 stubs of the fetch in `test_api.py` and `test_pollers_concurrency.py` take the keyword.
25. **Item 38's fourth case, the feed alone named, joins nothing**: the table names no stamp, so nothing identifies its generation, as a table with no stamp never joined an envelope naming one. The prompt listed the case without its answer.
26. **R2v's banner is an agency-wide NJ Transit alert beside the stop's closure**: the banner carries only alerts that name no route and no stop (`bannerAlerts`), so one alert cannot be both off its station and in the banner, as the prompt's test has it. The README's and Known gaps' cost says the banner carries NJ Transit's agency-wide alerts throughout.
27. **Item 39 judges a station's route ids under its stations table's current stamp**, as the ruling words it, not under a stamp captured on each entry: a station surface always renders an entry of the table on the page (the swap hands the open popup and the panel their new entries inside the transaction), and the one surface that could hold an entry past a swap, a result row whose repaint failed, now opens nothing (the sweep's row, item 33).
28. **The sweep's rows were fixed under the item each fits**: the board's half of the station alert join and the vehicle popup's route alerts under item 38 (with item 33 for the latter, a vehicle row's join); the cached slices, PATH's colour, the subway key and ribbons, the result row and the apply that throws under item 33; the ribbon build and the one-system railroad answer under item 39, as ids one static table supplies to another.
29. **Rows the sweep found that fit no item were recorded and not changed** (the sweep's tables mark each; owed to Claude's ruling or to Step 4): ruling 28's same-station match by id and served name across tables, its case of two nameless stations included; item 30's unstamped answer read as unchanged; the stamp as a proxy for the publisher's live ids (Q24 for alerts, F07's watch for trains and boards); the NJ Transit board answered while no decoded rows are held (item 23's ruled case: it carries no rows, and the page prints no `stop_name`); the panel's announcer re-reading a board whose route ids a renumbering changed (ruling 29's question, not a join); and a railroad board's `g` when an answer names one system alone (owed to Step 4). (Amended 2026-12-16: Claude ruled each, below, and found this the right call.)
30. **R2w's three raw clock moves and R2x's one are allowlisted in `tests/e2e/clock.js`**, each with its reason: the one-second renders run while the answers are held, which `advance()` cannot do, since it settles on the held fetches first.
31. **The watch judges each popup element by the station its title names**, the panel while it holds that station, that station's result row, and both announcers for every station; a chip by its painted colour against the other line's, normalised by the browser.
32. **The rows of two envelopes are marked with a sentinel no table can hold** (`ROWS_OF_TWO_ENVELOPES`) for every archive either envelope named, and an archive neither named is left unnamed, as before Step 3.
33. **PATH's re-icon gate fires when the rows' stamp moves**, not on any change of the resolved colour, as first built this round: that first form also repainted the diamonds a table's first load leaves in the fallback colour, which is the 2026-10-12 audit's A12 finding, and turned its witness from VERIFIED to "not as recorded", moving the tally the brief holds. A12's case is a missing table's fallback kept, never a colour of another stamp, so it stays recorded as it stands; a routes table's reload re-icons already (it nulls `record.routeId`).
34. **A commit's tail is guarded where it runs** (the subway key's repaint, `buildStationSet`'s `after`), as `afterStationsReplaced`'s steps already were, rather than `takeStaticTable` telling an undone transaction from a finished one: a commit then throws only from its transaction, which undoes itself, and the stamp's undo is right by construction.
35. **The rows the sweep's re-walk and its critic found after the code was first committed to a base** (the commit tails, PATH's gate order, the kept marker's look) were fixed and their rows re-verified at the code commit by a second, smaller pass (below), not by re-running the whole sweep.

#### Claude's pass on `6217141`

**Amended 2026-12-16 (recorded from the brief after correction round 2, its section 1).** Claude's pass on a fresh fetch of `62171416cfa8879088bee3b60497e1b63507bdd4`, Python 3.12 under `CI=true`, on Linux, 2026-12-16:

- Gates: ruff, ruff format, the contract lint and mypy clean; pytest 3543 passed (the branch's one local skip runs on Linux); node 458; e2e 431; contract API 48 (round 2's two local failures do not occur there); contract e2e 6 passed on each of three runs. Both tallies as round 2 reported them. The witness: exit 0, 45 of 45, its DISPOSITION line, 4 of 658 boards answered 409.
- CI, read on GitHub's Actions page: run 829 (push, `6217141`) and run 830 (pull_request) completed successfully.
- Two commits on `027a787`, a fast-forward. The fences held. No dash on an added line or in a commit message.
- The outside review's three findings, re-run with Claude's own reproductions from before the fix: all three gone. With the ferry's feed or the subway's held across the promotion, `/api/alerts` names A, and with NJ Transit's own response held it names B (item 37). An `AlertFeed` naming no stamp puts no closure on Newark Penn after B trades the Penns' ids (item 38). With the stops on B and the routes and the board held, Newark Penn's tag reads its fallback and never MNBTN, then NEC (item 39). Claude's three probes from the confirmation pass still pass.
- R2v to R2z and R3a to R3g repeated 6 times each: 108 of 108.
- The sweep's fixes read against `main`'s behaviour for the families no server stamps yet: each new gate reads two unnamed stamps as agreeing, so the subway, the railroads, PATH, the ferry and the buses run as before. Two of Claude's mutants that break that (a vehicle's route alerts, and the board's fold, needing a named pair) are caught by tests that predate the branch (smoke 26, stations A1x).
- 16 mutations of Claude's own: 11 caught. Five are caught by nothing Claude ran, and none is a defect in the code; they are the last five of "Owed to Step 4" above.

**Verdict: the code at `6217141` passes.** Items 37 to 39, the sweep's fixes and choices 24 to 35 are accepted as built. Recording the rows that fit no item and asking, without changing them, was the right call (choice 29).

The last prompt's six errors were Claude's, as round 2's report named them: the banner (it carries agency-wide alerts only, choice 26), "no await" (true at the fetch, not inside the token door), `nameFor` (a board row's), `subway.js:246` (vehicle rows only), item 38's case of the feed alone named, left without its answer (choice 25), and R2w red at `027a787` for all five families, not NJ Transit's alone.

#### Claude's rulings on the sweep's asked rows, 2026-12-16

Each row the sweep left unchanged and asked (choice 29) is ruled here, and every row a ruling names carries that ruling in its mark in the sweep's two tables above.

1. **A railroad board's `g` when an answer names one system alone** (page row 25): owed to Step 4, as marked. Step 4 rules `g` for endpoints built from two archives (item 32's last line), and this is that question.
2. **The subway's route focus, on trains and on ribbons** (page rows 51 and 53): not of this class, as judged. The focus is a bullet the rider pressed, a subway route id is the name printed on that bullet, and a rebuild of the key already clears a focus whose bullet is gone (`refreshSubwayKey`).
3. **Ruling 28's match of two entries that both have no name** (ruling 28's matches, page rows 6, 24, 105, 110, 115, 144 and 147): stands as built. No publication has served a station with no name, and where one did, the right answer is that a nameless entry is the same station as nothing. A Known gaps row, owed by Step 4, which carries ruling 28 to the families it stamps. First test: `helpers.test.js`, two nameless entries sharing an id across tables are not the same station.
4. **Item 30's fallback**, an unstamped answer read as unchanged and the board's check skipped (server row 16; rows 13 to 15 name none by the same item): stands as ruled. A stamp that cannot be made leaves every answer as `main` serves it, the board's included. That is the rule's purpose, and the fault is logged once.
5. **Item 23's board while no rows are held** (server row 17): stands as ruled. It serves no rows and the page prints no `stop_name` from it.
6. **The stamp as a proxy for the publisher's live ids** (server rows 18 and 19: Q24 for alerts, F07 for trains and boards): the design's premise, not a defect of this class. Between NJ Transit's publication and the server's promotion the live ids are the new publication's under the old stamp, on `main` as here. The interlock and the triggers of Steps 1 and 2 bound it, and the stop identity's branch owns what they do not see.
7. **The panel's announcer after a route renumbering** (page row 136): a known gap, not a join. A Known gaps row, owed by Step 4. First test: `reload.spec.js`, a swap that renumbers a route id under the same departures, the announcer silent.
8. **Item 37's residual inside the token door** (server row 10): accepted. The window is the per-request client's close, a few turns of the event loop, where before item 37 it was the slowest other feed's wait of up to 20 s, and closing it means changing a transport the trains poll and the static loader share. A Known gaps row, owed by whichever branch next changes that transport. First test: `test_static_stamp.py`, a swap placed between the body's arrival and `njt_post`'s return.

#### Known gaps at merge

Every gap known at merge, each with the branch that owes it and the case that is its first test (the standard's item 4).

| Gap | Owed by | First test |
| --- | --- | --- |
| **FIXED in this branch's correction round, by item 32. A page whose NJ Transit tables are newer than the server's rows showed "Loading arrivals…" on a board opened fresh, in the popup or the panel, for as long as the rows trailed** (the review round's F1). Every board was answered 409, and the glide and route names were off as long; on `main` the same board shows that station's kept rows and the feed's line. Item 32 answers the rows' `g` with the rows' generation, so such a page takes the rows' tables on its first request per loader | fixed (item 32) | `reload.spec.js` R2r: the server's tables on B and its rows on A, a page loaded then, `NJT|105` opened by its marker and by `selectStation`; after three polls neither surface shows the loading line, then the rows move and the page follows |
| **Every reload path but NJ Transit's is pinned against fixtures only**, until a server names those archives' stamps | Step 4 | `reload.spec.js` R1 for the subway, LIRR, Metro-North, PATH and the ferry. The witness's nine loaders then flip from "no stamp named, unchanged by rule" |
| **While NJ Transit's trains poll fails after a swap, its alerts stay off its stations for as long as the outage lasts.** The page's tables follow the rows' generation and `AlertFeed` names the newer one. While the stamps differ, a stop's or a route's alert is shown on no NJ Transit station, and the banner carries agency-wide alerts only (Amended 2026-12-16, Claude's pass on `6217141`: "the banner still carries the alerts" was true of those alone, choice 26). This is Q24's window, longer than "until the reload lands". A page loaded during the outage is in the same state (Amended 2026-12-14, correction round 1), since its tables now follow the rows (item 32). Pinned as built, not fixed here (the brief) | a later branch that re-rules Q24's join | `reload.spec.js` R2l: five minutes of the outage, the alerts off and the tables on A, then back with the rows |
| **After a swap, NJ Transit's alerts stay off its stations until the server's next successful NJ Transit alerts fetch and the page's next alerts poll after it** (Amended 2026-12-14, correction round 1: item 36 names the generation held at the fetch). While the stamps differ, a stop's or a route's alert is shown on no NJ Transit station, and the banner carries agency-wide alerts only (Amended 2026-12-16, Claude's pass on `6217141`) | the same later branch | `reload.spec.js` R2m |
| **A tab running the page from before the deploy follows no swap until it is reloaded**, as on `main` | accepted: no change can reach a page already running. Its boards, asked with no `g`, are answered as on `main` | `test_the_board_answers_g`, the no-`g` case |
| **The stamp names the publication and not the build**, so the stamped URL can serve an older build's body for up to an hour after a deploy (3.7) | accepted (3.7) | `test_two_builds_of_one_archive_whose_bodies_differ_have_two_etags_and_one_stamp` |
| **An NJ Transit station popup has axe `incomplete` findings on `main`**: colour contrast axe cannot decide on its kicker's rail route tags. So the moved popup is held to "no violation, and no incomplete finding beyond its scan before the swap" rather than to none | a branch for the popup kicker's contrast | `a11y.spec.js` A1r's scan before the swap |
| **What Railway's edge does to the validator is unmeasured** until day one | this step's watch | a conditional GET through the edge, answered 304 or recorded as it is |
| **The A06 witness has no positive control for its two across-stamps counts**: a page whose joins always refuse passes both (the review round's F5). Its two mutants are killed by `reload.spec.js` R2o and R2h | Step 4, which rewrites the witness's other loaders | the witness's own check that NJ Transit's trains glide and its alerts join while the stamps agree |
| **At a reload onto a publication with no `shapes.txt`, the routes loader's empty answer replaces nothing**, so the replaced publication's lines stay drawn and that loader keeps asking (from Claude's pass on PR #168; pinned as built, not fixed here) | Step 4 | `reload.spec.js`: a swap from shapes to none, reading the lines drawn |
| **FIXED in correction round 2, by item 38. A board kept through a failing refresh lent its route ids to the alerts match**, so where a publication reassigns a route id, a route alert could show on a station the route no longer serves; `main` has it too (from the outside review on `5b51769`). Item 38 re-rules Q24's join, and a board's row route ids are folded into it only while `AlertFeed` names the board's own envelope's stamp (`alertsBoard`) | fixed | `reload.spec.js` R2x: a kept board of A's with B's alerts and tables, watched on the panel and the popup through the swap's one-second renders |
| **After a server's cold start, NJ Transit's alerts stay off its stations** until the server's first NJ Transit alerts response that arrives with the schedule loaded (normally the second alerts poll) and the page's next alerts poll after it, and longer while NJ Transit's alerts feed is failing (Amended 2026-12-16, item 38: a stamped table joins no `AlertFeed` that names none). While the stamps differ (here `AlertFeed` names none and the tables name one), a stop's or a route's alert is shown on no NJ Transit station, and the banner carries agency-wide alerts only: the banner is not a join and is unchanged (Amended 2026-12-16, Claude's pass on `6217141`). Pinned as built, not fixed here | the branch that re-rules Q24's join | `reload.spec.js` R2v; `test_a_cold_starts_alerts_name_no_stamp_through_retention_and_a_promotion` |
| **For up to an hour after this deploy a browser can still hold `main`'s unstamped tables** (`public, max-age=3600`), as after any deploy of `main`. The page asks for them again at the stamped URL on its first trains poll. While that request fails, a table that names no stamp joins no envelope that names one (`stampJoins`), where `main` joins: with `main`'s stops table, trains are drawn where the server placed them and link no station, and NJ Transit's alerts stay off its stations (`stationAlertsJoin`); with `main`'s routes table, the trains' and the boards' route names read as codes. The boards of `main`'s stations are still asked with no `g` and answered as on `main`. Where only one of the two tables is `main`'s, a station's tags also read as codes and its chips take the fallback colour (item 39). Each lasts until `main`'s table is answered at the stamped URL (Amended 2026-12-16, Claude's pass on `6217141`: "while that request fails it joins as `main` does" was wrong, and item 39's case added) | nothing owed | day one: the bare URL's headers |
| **One strong `ETag` is sent for the compressed and the uncompressed body, and the 304 lacks the 200's `Vary: Accept-Encoding`**. Claude measured it: one validator over 2,301 and 20,961 bytes; no rider effect (from the outside review on `5b51769`; pinned as built, not fixed here) | Step 4, which settles the validator for all twelve | day one's conditional request through Railway's edge |
| **Two entries that both have no name and share an id across tables are matched as the same station** (ruling 28's match: every family names a nameless station by its id, so the id-and-name test reads the two as one). No publication has served a station with no name; where one did, a nameless entry is the same station as nothing (Claude's ruling 3, 2026-12-16). Stands as built here | Step 4, which carries ruling 28 to the families it stamps | `helpers.test.js`: two nameless entries sharing an id across tables are not the same station |
| **A swap that renumbers a route id under the same departures has the panel's announcer speak the board again**: `announcementWorthy` compares each bucket's route ids and train numbers with the last board announced, and ruling 29 has a reload alone say nothing. A known gap, not a join (Claude's ruling 7, 2026-12-16) | Step 4 | `reload.spec.js`: a swap that renumbers a route id under the same departures, the announcer silent |
| **`AlertFeed`'s NJ Transit stamp is read a few turns of the event loop after the body arrives**: inside the token door, the per-request client's close (`njt_auth._httpx_post`'s `async with`) yields after the body arrives and before `njt_post` returns, so a promotion in those turns names the newer generation over alerts fetched under the older. Accepted (Claude's ruling 8, 2026-12-16): before item 37 the window was the slowest other feed's wait, up to 20 s, and closing it changes a transport the trains poll and the static loader share | whichever branch next changes that transport | `test_static_stamp.py`: a swap placed between the body's arrival and `njt_post`'s return |

### 6.4 Step 4: the other five archives and the bus index, with F06/A05's per-component retry

**What it builds.** 4.1's generations for the subway, LIRR, Metro-North, PATH and the ferry,
and the bus index's directory per generation; their conditional-GET timers (Q2) and, for each
archive with a span, the validity trigger of 3.2; the
per-component retry (4.2); one generation per poll for PATH (4.3); the live-state rule of 3.1 and
4.3 for the five archives (5.1 item 10: anchors of another generation dropped, retained trains
never merged across generations, `path_identity`'s new epoch, ferry buckets and the subway,
railroad, PATH and ferry arrivals carrying their generation); 4.4's stamps and `?g=` rule on the
other nine static endpoints and on the subway, railroad, PATH and ferry envelopes and boards; the subway builders taking a
path and refusing a lenient loader's empty result (3.3; 5.1 item 39); the 30-day rule removed, a start that
serves an archive from a cache checking it at once (Q10); a failed subway group's retained trains
dropped at a swap (Q22); one borough's change rebuilding all six into a new directory, and a bus
refresh with a failed borough `failed`, the live directory kept (Q23); `AlertFeed`'s other stamps
(Q24); and `railroad_static` and `path_static` dropped (Q14) (Amended 2026-11-28, Q10, Q14, Q22,
Q23 and Q24).

**Deploys:** yes.

**Acceptance, in the auditors' terms.** F06's whole: *"one provider fails at boot, recovers
without a deployment, and its stations/routes appear in an already-open browser without a
manual reload"* (audit-2026-09-05.md:206). A05's: *"Verify boot with one failed
system, subsequent upstream recovery and no process restart"*
(ledger:257). F07's again, for each of the five
(audit-2026-09-05.md:218). Concretely: Metro-North failing at boot is retried on
Q20's rungs and served when it recovers, LIRR serving throughout, where today it is tried once in
100 shortened intervals (the F06 witness, run for this design on 2026-11-28); a failed bus
borough is rebuilt; and an unchanged public archive's check downloads 0 body bytes.

**Witness.**

- `docs/reviews/audit-2026-09-05/f06_partial_startup_no_recovery.py`, rewritten: the real
  railroad warmup, `ensure_index` and lifespan with one injected Metro-North failure and one
  failed borough. It prints attempts per system and per borough, when each recovered, and its old
  record's 1 attempt per system beside them.
- `docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py`, its remaining five arms: per
  archive, checks made, 304s, body bytes downloaded, promotions and refusals.
- `backend/tests/test_static_generation.py`, extended to the five archives and the bus index
  with 4.8's tests: each builder, given an archive outside `data/gtfs_static`
  (`backend/static_data.py:34`), reads that archive; a subway, railroad, PATH and ferry poll held
  at its fetch across a swap serves 0 rows under the other generation's names; the PATH poll's
  decode and matcher read one generation; a bus-route request made during a build reads one
  directory's route set; a subway refresh with a fault injected inside `load_subway_stations`, so
  that it returns `{}`, reads `refused` and leaves the live generation's stations serving; a
  subway feed group failing across a swap has its retained trains dropped at the swap (Q22); and a
  bus refresh after one borough's publication drops a route leaves no file for that route, and a
  bus refresh with a failed borough reads `failed` with the live directory whole (Q23)
  (Amended 2026-11-28, Q22 and Q23).
- `docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs`, a second world: Metro-North
  absent at boot from `/api/railroad-stops`, `/api/railroad-routes` and the railroad envelope,
  and its generation assigned at t = 360 s. It prints the Metro-North stations and routes the
  open page holds after the next poll, and the railroad alerts it joined to a
  station while its stamp for that system differed from `AlertFeed`'s (Amended 2026-11-28, Q24); today the railroad loaders stop at their first truthy
  answer (`frontend/helpers.js:5480`, `frontend/map.js:282`, `:284`), so an answer without
  Metro-North is the last they take.
- `docs/reviews/audit-2026-10-12/a09_unbounded_upstream.py`, kept green: its arms 1c and 1d drive the
  real subway warmup, which this step restructures (`a09_unbounded_upstream.py:136-137`), and its
  arms 1d, 2 and 3 call `static_data.load_subway_route_shapes()` and
  `static_data.load_subway_stops()` with no path (`:1063`, `:1130`, `:1179`). Either those
  loaders keep their signatures beside the builder that takes a path, and the script is
  unchanged, or this step passes the path in the script, with arms 2 and 3 still reproducing.
- `backend/tests/test_static_generation.py`, a serialization case: two archives' checks fall due at once, each builder stubbed to record its entry and exit. It asserts the second builder enters after the first returns, and prints the most builds in flight at once, which one refresh at a time (3.10) holds to one.

**Mutations:**

1. The railroad warmup returning once any system has stops (`backend/warmups.py:226`):
   Metro-North is never retried.
2. The conditional headers dropped: each unchanged subway check downloads the served archive's
   whole body where it should download 0 bytes (in production 5,606,305 bytes, its
   `Content-Length`, read by `download.sh` on 2026-11-28).
3. `_refresh_path` reading `path_station_order` from `app.state` after its await
   (`backend/pollers.py:933`): the matcher reads another generation than the decode.
4. The bus build writing into the live directory, as `backend/bus_static.py:169-176` does: a
   request during a build reads a mixed route set.
5. A second refresh worker started: two archives build at once, and the serialization case counts 2 builds in flight.
6. A subway builder reading `static_data.SUBWAY_GTFS_ZIP` rather than its argument: the builder
   test, given a path elsewhere, reads the wrong archive.
7. A stamp for an archive the page's tables never carried ignored: the second world's open page
   never draws Metro-North's stations.
8. A lenient loader's empty result promoted: with a fault injected inside `load_subway_stations`
   on the second build, the refresh promotes a subway generation with 0 stations where the check
   should read `refused`.
9. A failed subway group's retained trains kept across a swap: the test finds trains of the old
   generation in an envelope stamped with the new one, where the answer is 0 (Amended 2026-11-28,
   Q22).
10. A bus refresh with a failed borough promoted: the new directory lacks that borough's routes,
   where the check should read `failed` and the live directory stay whole (Amended 2026-11-28,
   Q23).

**Watch.** Its deployment record to `success`; two scheduled runs, first attempts, by run
number; `static_archives` read for all six archives and the bus index, each `last_check`
a good check at its period, `unchanged` or `promoted`, or for NJ Transit `held_back` (Amended 2026-11-28, second ruling, Q21); and read-only GETs of the nine static endpoints that
gain their stamps here, whose stamp headers match `static_archives`' identities.

### 6.5 Step 5: the monitor's held-versus-upstream check for every archive

**What it builds.** 4.6's third item: one production line comparing, per archive, the identity
production holds with what the run downloaded: the `content` digest for NJ Transit and for the public archives the run already downloads, and for the bus index a conditional GET of each borough
with the `ETag` production publishes for that borough (`static_archives.bus.generation.boroughs`, 3.1), which answers 304 with no body while they match (`probe_headers.py`,
2026-11-28). Its verdict is 3.5's rule: PASS when they match; FAIL when they differ and production checked that archive after the run's download yet holds a generation promoted before it, for NJ Transit with no hold in force, its `held_back_since` null (Amended 2026-11-28, fourth ruling, Q21), or its last check was refused or failed, for NJ Transit with no hold in force (Amended 2026-11-28, fourth ruling, Q21), or it has not checked for more than one period, whether this arm FAILs while an NJ Transit hold is in force being open at the build (Amended 2026-11-28, fourth ruling, Q21); WARN otherwise, production's generation promoted after the run's download, its check of it not yet due, or, for NJ Transit, a hold in force, `held_back_since` not null, whatever `last_check` reads (Amended 2026-11-28, fourth ruling, Q21), its check held back by Q21's interlock among them (Amended 2026-11-28, Q21), a WARN however long the hold has lasted, printing since when from `held_back_since` (Amended 2026-11-28, second ruling, Q21) and `last_check` (Amended 2026-11-28, fourth ruling, Q21).

**Deploys:** no.

**Acceptance.** No auditor's sentence names the monitor. Its own: every archive production
holds is compared with upstream on every scheduled run, where today only NJ Transit's trains
are (`production:njt-schedule`), and the monitor reads nothing of production but `/api/status`,
`/healthz`, `/api/njt-routes` and one subway board
(`backend/scripts/contract_monitor.py:2709-2751`).

**Witness.** `backend/tests/test_contract_monitor.py`, new cases over a fake `/api/status` and
fake upstreams: the same identity PASSes; a newer upstream that production has not checked since the download, within its period, WARNs; a newer upstream that production checked after the download FAILs, in two forms, one renumbering its trip ids under the same `service_through` and one of the held archive's byte size; a newer upstream unchecked past its period FAILs; a refused check FAILs with no hold in force, `held_back_since` null (Amended 2026-11-28, fourth ruling, Q21); a newer NJ Transit upstream that production checked after the download and last recorded as `held_back` WARNs (Amended 2026-11-28, Q21), printing its `held_back_since` and `last_check` (Amended 2026-11-28, fourth ruling, Q21), and still WARNs with `held_back_since` more than three timer periods before the run, the case mutation 7 needs (Amended 2026-11-28, second ruling, Q21); a newer NJ Transit upstream with a hold in force behind a `refused` check, `held_back_since` set and `last_check` `refused`, as a `refused` check of the held-back `content` or one that reached no `content` leaves it (3.5), WARNs, printing `held_back_since` and `last_check`, the case mutation 8 needs, and so does one behind a `failed` check, as a getGTFS usage-limit refusal after a hold leaves it (Amended 2026-11-28, fourth ruling, Q21); a production generation promoted after the download, not the run's, WARNs; a fake `/api/status` carrying the identity the app's own `content` function computed over the bytes the fake upstream serves PASSes; and the bus comparison
downloads no body.

**Mutations:**

1. NJ Transit compared by its last service day rather than `content`: a republication that
   renumbers its trips and keeps its last service day passes.
2. Archives compared by size: a same-size republication passes.
3. `railroad_LIRR` and `railroad_MNR` read crosswise: both lines report the other's archive.
4. The bus boroughs downloaded rather than conditionally fetched: the test counts the six fake
   bodies where it should count none (in production 54,633,368 bytes for today's six, their
   `Content-Length`s, read by `download.sh` on 2026-11-28).
5. FAIL on any difference whatever `last_checked_at` says: a refresh not yet due fails the run.
6. The held-back arm dropped: an NJ Transit check production last recorded as `held_back` FAILs the line, where 3.5's verdict is a WARN (Amended 2026-11-28, Q21).
7. The held-back WARN turned to a FAIL once `held_back_since` is more than three timer periods old: the long-hold case FAILs, where 3.5's verdict is a WARN (Amended 2026-11-28, second ruling, Q21).
8. The hold read from `last_check` alone: a hold in force behind a `refused` check FAILs the line, where 3.5's verdict is a WARN (Amended 2026-11-28, fourth ruling, Q21).

**Watch.** No deploy; two scheduled runs, first attempts, by run number, each printing the new
line, PASS or a finding.

### What this order leaves for later

The stalled feed's age limit, the second worker and A09's ceilings stay out (5.3). There is no
volume (Amended 2026-11-28, Q11), revisited if a deploy meets an upstream outage and in a second case, below (Amended 2026-11-28, third ruling, Q11), and the memory
ceiling Q6 declined reopens if the limit, the plan or the archives' sizes change
(Amended 2026-11-28, Q6). The second case is 4.10's limit (Amended 2026-11-28, third ruling, Q11): a publication newer than NJ Transit's last check, for up to one timer period, 6 h at Q2's period, which no read before a deploy can see; a deploy in that window starts cold on a publication no interlock judged and corrects itself only when the trains move, and a kept last-good generation is what would give a cold start something to judge against. AirTrain's fixture changes only with a deploy and gets its stamp in Step 3 and
nothing else. F09 and H2, which the ledger's item 6 puts with this work where they touch the
same warmups (ledger:686), ride Step 1 for NJ Transit's builder and
Step 4 for the rest, each only if the builder it touches is the one that raises.

---

## Decisions, 2026-11-28

Ben decided this design on 2026-11-28, on Claude's rulings from the review pass at `11c2dee` and
after `909f30a`, and accepted every line of them, the reversed Q6 and the new sentence under Q18
included. All twenty-five questions of 5.2 are answered. **17 match the recommendation as posed**:
Q1, Q3, Q7, Q8, Q9, Q10, Q11, Q12, Q13, Q15, Q16, Q17, Q19, Q20, Q22, Q23 and Q24. **2 match it in
what they decide and restate its reason**, which after Q6 is no longer memory: Q14, whose
`njt_stop_schedule` arm is Ben's answer, the first of the two its recommendation offered, and Q25.
**5 carry an addition or a change**: Q2, Q4, Q5, Q18 and Q21. **1 reverses its recommendation**:
Q6, on the reading this document records at `909f30a`. 17 plus 2 plus 5 plus 1 is 25. Of the forty
proposals 5.1 lists as made without a question, **item 25 is reversed**; item 24 is amended with
it, and item 37 by Q6 and Q25. Q8's and Q9's numbers rest on one snapshot and are marked
provisional below: the counts are served from Step 2 so they can be revisited. Nothing is built,
and the build starts at Step 0 (Q17), with Q5's channel on its own small branch before Step 1.
**Amended 2026-12-06 (Q5):** that channel, Q5's (a), is built, on `claude/monitor-ntfy-push`
(3.6).
**Amended 2026-12-09 (`claude/release2-step1-close-out`):** Step 0 merged on 2026-12-06 (PR #159, no deploy) and Step 1 on 2026-12-09 (PR #163, deployed); 6.0 and 6.1 record their watches. **Amended 2026-12-13 (`claude/release2-step2-close-out`):** Step 2 merged on 2026-12-12 (PR #165, deployed); 6.2 records its watch.
**Amended 2026-11-28 (second ruling):** a second ruling of the same day, Claude's on its look at
`273b6e2` and accepted by Ben that day, is recorded after the Readings at the end of these
Decisions: it makes a check Q21's interlock holds back a good check, renames the outcome
`held_back`, widens 4.10 to any deploying merge and marks Q21's margin provisional, as Q8's and
Q9's numbers are. **Amended 2026-11-28 (third ruling):** a third ruling of the same day, Claude's on its look at `566f748` and accepted by Ben that day, is recorded after the second ruling's record at the end of these Decisions: it makes the read before a deploying merge one of NJ Transit's state that passes only on a good one, serves the interlock's counts as `static_archives.njt.interlock_counts`, and confirms the second ruling's readings, its words on Q21's recommendation an overstatement that was the ruling's. **Amended 2026-11-28 (fourth ruling):** a fourth ruling of the same day, Claude's on its look at `3264d44` and accepted by Ben that day, the last on this design, is recorded after the third ruling's record at the end of these Decisions, with "Open at the build" after it: a `refused` check of another `content` ends a hold; the read before a deploying merge gains a fourth condition, no mint hold; no usable trip-update body is a case in which neither decode can judge; the runbook's Redeploy for NJ Transit's refresh is licensed by a FAIL on `production:njt-schedule`; and 3.5's verdict reads the hold.

| Q | Answer | Consequence |
| --- | --- | --- |
| Q1 | **Both** | NJ Transit's check runs on a timer and on the evidence, the evidence being `njt-schedule-behind`'s run, the MISS share and the stop witness, because 2026-11-03's shape gives the mismatch rule nothing to count: a stand-in decode of 50 realtime ids against 131 held ones joined 0 and checked 0 (3.2, 3.8). |
| Q2 | **Yes**, with an addition | Every public archive hourly, jittered 0.9 to 1.1: 264 conditional GETs a day for the 11 URLs, each a 304 with no body while nothing changes. NJ Transit every 6 hours: four full downloads a day, 17,479,516 bytes at the 2026-11-07 size. **Added:** a check that getGTFS answers with a usage-limit refusal is `failed` with that reason and waits for its timer; it climbs no rungs, evidence or not, and Step 1's budget witness carries the case (3.2, 3.4, 4.1, 6.1). |
| Q3 | **Yes to both**, 60-minute ceiling | While the evidence holds, an NJ Transit check retries at 10, 20 and 40 minutes and then every 60; a refused or failed one climbs the same rungs while the evidence holds and otherwise waits for the next timer tick. The longest lead the logs allow costs 35 checks, 152,945,765 bytes at the 2026-11-07 size, and no mint (Q3's arithmetic; 3.2). **Amended 2026-12-11 (Claude's second pass on PR #165, item 5 and ruling A):** 10 checks in any 6 h and 30 in any 24 h hold where nothing fails, no hold stands, nothing is promoted and no validity crossing falls in the window (the fourth review round's F4: a crossing in it reads 11 and 31 with the run held throughout, its own check, and 12 and 32 where a run ends just before it and another starts just after, since the crossing's check, ending with no run open, returns the evidence's ladder to its first rung and the new run's start is a check at once again; each pinned, `test_nothing_failed_no_hold_nothing_promoted_beside_a_validity_crossing`) (amended by the third pass and its review round); every other figure, 41 and 161 among them, is the count of a tested sequence and no maximum (6.2's bound); the worker enforces no spacing between checks, and the one rule about requests the code enforces is the usage-limit wait: after a usage-limit refusal nothing comes for a period (Q2), a validity crossing included (Claude's third pass, item 3), the publisher's own limit honoured. No hard cap is added. (Amended 2026-12-11 by Claude's third pass on PR #165, item 4 and ruling D: the second pass's "the guarantees are the ceiling the code enforces, no check sooner than 540 s after the one before it" is withdrawn; it was the harness's lattice, checked there and called the code's.) **Amended 2026-12-11 (the third review round on PR #165, F3; ruling D):** the 540 s ceiling holds on the harness's lattice (the shortest jitter, each check ending at its start) and is not enforced by the worker: at the jitter 0.96 a bounded hold's promotion begins 288 s after the check before it, and a failed check ending 5 s before that bound is followed by the bound's check 5 s later. And 10 and 30 hold where nothing fails, no hold stands and nothing is promoted: promotions in turn reach 12 and 32 with an unchanged check between, 41 and 161 with none. |
| Q4 | **Yes**, with one narrowing | `static-refresh-failing`, degraded and never gating, raised at 3 `consecutive_failures` or a last good check older than three timer periods (3 h for a public archive, 18 h for NJ Transit), and when NJ Transit's generation is held past its `service_through` with no accepted replacement. **Narrowed:** the age arm leaves out only the time Q18 leaves out, time under a hold that `njt-mint-allowance` or `njt-mint-quota` already names. `production:healthz` WARNs rather than FAILs on it in a run whose own upstream static line refuses the same archive (3.5, 4.5, 4.6, 6.2). **Amended 2026-11-28: a good check is `unchanged`, `promoted` or `held_back`**, by the second ruling of that day: one definition for both arms, so a check Q21's interlock holds back resets `consecutive_failures` to 0 and restarts the age arm's clock, a lead raises no code by either arm, and the hold FAILs no monitor line; the arm for a generation past its `service_through` is untouched (3.2, 3.5, 4.5, 6.1, 6.2, 6.5). |
| Q5 | **Yes**, with a change and Ben's channel | **(b)** An outside poller of `/healthz`, set up by Ben outside the repository, alerting on named codes, not on any nonempty `degraded`: `njt-schedule-behind` now and `static-refresh-failing` once it exists, because `observations-qualified`'s known false positive on a sparsely served LIRR night (2.8.8) would teach its reader to ignore it. When it exists, 3.6 records its service, its interval and the codes it watches; until then 3.6 says it is not yet recorded. **(a)** A push from the monitor on FAIL, on its own small branch before Step 1 and not one of the six steps, through ntfy, Ben's choice; its topic is held as a repository secret and never written in the repository, a log, a pull request or a commit message, because on ntfy's public server a topic's name is its only protection (docs.ntfy.sh, read by Claude on 2026-11-28). The message, the test and what a failed push does belong to that branch's own prompt. Its limit: it alerts at the monitor's cadence, the median 11 h 5 min 56 s of 1.2, so (b) is what shortens the alarm and (a) is what makes its last step certain. **(c) and (d)** are not taken, for 3.6's reasons (1.3, 3.6, 4.6, 6.0). **Amended 2026-12-06 (Q5):** (a) is built, on `claude/monitor-ntfy-push`, before Step 1 (3.6). **Amended 2026-12-06 (`claude/monitor-alarm-fallback`, Q5 (a)):** (a)'s push is refused for hours when the runner's shared address has spent ntfy.sh's 250 messages a day, as run 495's was; Ben chose on 2026-12-06 a GitHub issue as its fallback, (c) built as (a)'s second route, with a paid ntfy plan the alternative (3.6). |
| Q6 | **No**: reversed | No memory ceiling, and no memory case of `deferred`, on the reading `909f30a` records. The reasons, in order: the ceiling cannot be reached at today's size, since the smaller of its two values, 7,830 MB, is about 25 times production's highest one-generation reading, 309 MB (7,830 over 309 is 25.3, Q6's arithmetic); a process near the limit would be leaking, and its remedy is a restart, which is a cold start and loads current archives, so holding refreshes back to spare that process protects the wrong thing; and a guard nothing can ever trip is code and tests with no witness. What stays: 3.10's one refresh at a time. What replaces the guard: each check that builds records the process's resident memory before and after the build and the process's high-water mark, read on Linux, as `last_build_memory` on `/api/status`, and Step 1's watch reads it, so the first production refreshes give the Linux figures 2.1 could not. Q6 reopens if the limit, the plan or the archives' sizes change (2.1, 3.5, 3.10, 6.1). |
| Q7 | **Yes**, silently | The page replaces its tables when a stamp changes and says nothing on any surface: a sentence about a schedule change gives a rider nothing to act on, and the tables it replaces only make the map agree with the rows it already shows (3.7, 4.7, 6.3). |
| Q8 | **Yes**, provisional | A check and a code, both at 5 or more trips in one decode calling at a stop id the held table lacks, or 25% or more of its measured pairs above 250 km/h (**Amended 2026-12-11, Claude's pass on PR #165, item 3:** and at least 5 such pairs, the floor the absent-stop arm and Q9's code each have; without it one pair above 250 km/h of one started a run and a check); the code is `njt-schedule-behind` itself, held 600 s, its note widened to name which witness raised it. A stop run ends only at a decode in which no trip calls at a stop id the held table lacks and under 25% of its measured pairs exceed 250 km/h; the floor of 5 governs starting a run and meeting the threshold, never ending one, so a decode at or past 25% on fewer than 5 such pairs cannot say and leaves a run as it found it (Amended 2026-12-11, item 3). A refuted or unjoined trip's last-stop name is withheld on either of its own marks, a call at a stop id the held table lacks or a pair above 250 km/h. **Provisional:** the numbers rest on one snapshot, n = 1, and the counts are served from Step 2 so they can be revisited (3.2, 3.8, 4.3, 4.8, 6.2). **Amended 2026-12-12 (ruling M):** Q8's threshold is also the interlock's stop arm (Q21). **Amended 2026-12-12 (ruling N):** the interlock's stop arm no longer reads Q8's threshold; it compares the calls each side leaves at absent stop ids on the one body (Q21). Q8's threshold stays the stop run's, the code's and the monitor's own read. **Amended 2026-12-12 (ruling P):** the interlock weighs those calls against the trains the candidate restores (Q21). **Amended 2026-12-12 (ruling R):** ruling P is withdrawn; the interlock compares those calls alone again, whatever trains the candidate restores or corrects (Q21). |
| Q9 | **Yes**, provisional | 3 or more misses that are not ADDED in one decode start a MISS run, which triggers a check and ends only at a decode that can judge (`checked` at least 5) and counts no miss that is not ADDED; 5 or more making 10% or more of the running trip updates, held 600 s, raise `njt-schedule-behind`, so one cause reads as one code. 2026-11-27's 8.8% stays below the code because its mismatches already raised it. **Provisional:** the numbers rest on one snapshot, and the counts are served from Step 2 so they can be revisited (3.2, 3.8, 6.2). |
| Q10 | **No**, removed with Step 4 | `MAX_AGE_DAYS = 30` leaves its six modules with Step 4, since a running process now checks every archive on its timer; a start that serves an archive from a cache runs that archive's first check at once rather than one timer period later (3.9, 4.2, 6.4). |
| Q11 | **Yes**, no volume | Every deploy stays a cold start, at 28 to 93 s to the first promotion and one cold mint (3.9's baseline); revisited if a deploy meets an upstream outage, which none on record has (3.9), or if a deploy starts cold on a publication newer than NJ Transit's last check, which no read before a deploy sees (Amended 2026-11-28, third ruling, Q11; 4.10). |
| Q12 | **(a) Yes**, for a refresh only; **(b) yes**, under Q4's code | A refresh refuses an NJ Transit candidate that schedules no service on today's Eastern date while the live generation does, and the cold start's rule is unchanged. A live generation past its service end with no candidate passing keeps serving under `static-refresh-failing`, its service end on `/api/status`, because an empty NJ Transit names no station at all (3.3, 3.5, 4.1, 6.1). |
| Q13 | **Yes**, in a refresh | A refresh, where a generation is held, refuses a download with bytes after the archive's end; a cold start keeps promoting it and records the count in the identity's `trailing_bytes`, since refusing it there serves no NJ Transit (3.1, 3.3, 3.4, 6.1). |
| Q14 | **Yes** for the three; `njt_stop_schedule` stays until the branch that reads it (Ben's answer) | The whole NJ Transit parse, `railroad_static` and `path_static` leave the generation, and `njt_stop_schedule` stays in it until the branch that reads it. **The reason, restated:** after Q6 it is not memory; nothing reads the three, and each would be built, gated and held twice across a swap. 3.1's byte figures stay as measurement (3.1, 4.1, 5.1, 6.1, 6.4). |
| Q15 | **Yes** | The possible fourth window, 2026-11-10 to 2026-11-12, goes on the ledger's live list as a possible window, with its bounds and the word "unmeasured", for the ledger to rule on, and stays out of the count of three (the opening, 1.1.4). This document writes no ledger row. |
| Q16 | **A thread** | The builder runs in a worker thread, as A09's rule and the subway's heavy loaders already do; no subprocess, so no hard CPU deadline. After Q6 nothing bounds a build's memory in its thread; 3.10's record of resident memory at each build watches it (3.1, 5.1). |
| Q17 | **Yes** | Step 0 lands first, and its first two runs say whether NJ Transit's check could compare by `sha256` alone (6.0). **Amended 2026-12-09:** they say no: one publication came down in other bytes with equal `content`, so `content` is the comparison (6.0's Watch). |
| Q18 | **Yes**, with a backstop and one new sentence | A deferral records `last_check: deferred`, counted apart from `consecutive_failures`, and `deferred` has two cases only, both NJ Transit's: no token to borrow, and a borrowed token refused. **Backstop:** Q4's age arm leaves out only time under a hold that `njt-mint-allowance` or `njt-mint-quota` already names; time deferred outside such a hold counts, whether for no token or for a refused one, so a getGTFS that refused every new token raises `static-refresh-failing` at three timer periods instead of deferring unseen. **New:** a token getGTFS has refused is posted once, and the next post waits for a token of a different mint, not for the trains poll's next decode; otherwise the check would re-post it once a poll cycle until the token aged out, about 2,160 posts in 12 h at 20 s (arithmetic), to an endpoint whose limits are recorded nowhere. Step 1's proof witness gains the case: two decodes on one refused token, one getGTFS POST (3.2, 3.4, 3.5, 4.1, 6.1, 6.2). |
| Q19 | **Yes**, 30 days, once at each crossing | The validity trigger fires when today in New York comes within 30 days of a generation's `service_through` and again when it passes it, once per generation at each of the two crossings, the timer otherwise, so a span already past, as PATH's is, fires no check at every tick (3.2). |
| Q20 | **Yes to both** | A railroad system or a bus borough with no generation after the cold start is checked on the warmups' rungs, 15, 30, 60 and then 300 s, jittered 0.9 to 1.1, until it holds one, and only then joins its timer; a public archive's refused or failed check, where it holds a generation, waits for its next timer tick (3.2, 4.2, 6.4). |
| Q21 | **Yes**, and built in Step 1, not Step 2 | Before assigning a candidate NJ Transit generation, the worker decodes the trains poll's latest trip-update body against the candidate and against the live generation, and keeps the live one, the outcome `held_back` ("the trains are not on this publication yet") and counted apart from failures (Amended 2026-11-28, second ruling, Q21: as a good check, which resets `consecutive_failures` to 0, below), when the live decode can judge and is in step and the candidate's decode is behind or joins fewer of the body's trips, by at least 5 and by at least one in four of the live decode's joined, the behind rule's own floor and share (`backend/feeds/njt.py:599-600`; the evidence in 3.2). When neither decode can judge, it holds too, until one can, for at most one timer period, then promotes. A held-back check retries on Q3's rungs. Step 2 replaces "joins fewer" with Q9's count, and Step 1 gains a witness case and a named mutation for it. **The reason:** as first written, Step 1 alone could adopt NJ Transit's next schedule before the trains are on it and have no way back, since a Redeploy would load the same file; today's process, which never refreshes, is right in that window (3.2, 3.5, 4.3, 4.10, 6.1, 6.2, 6.5). **Amended 2026-11-28: a good check, the margin provisional, and any deploy**, by the second ruling of that day: a held-back check is not a failure but a good check, as `unchanged` and `promoted` are, so it resets `consecutive_failures` to 0 and restarts Q4's age clock, and a lead raises no code by either arm, as the recommendation has it; the margin is provisional, as Q8's and Q9's numbers are (Amended 2026-11-28, third ruling, Q21: its counts served from Step 1 as `static_archives.njt.interlock_counts`, read by Step 1's watch at each lead); and since a cold start has no interlock, which this design does not give it, 4.10's wait covers any deploying merge while the last check is `held_back` (Amended 2026-11-28, third ruling, Q21: the read is now of NJ Transit's state and passes only on a good one, below) (3.2, 3.5, 4.5, 4.10, 6.1, 6.2, 6.5). **Amended 2026-12-12 (ruling M, Claude's fifth pass on PR #165, on the fifth outside review's first finding):** with the live side in step (it can judge and is not behind by its numbers), the interlock also holds back a candidate whose stop witness is past its threshold on the one body where the live side's is not (`stop_past_threshold` of each side's own `read_witnesses`, Q8's): Hoboken renumbered 63 to 9063 joins, checks and misses as the live schedule does, and promoted it took Hoboken's arrivals from 6 to 0. One rule still (`interlock_holds_back` takes each side's reading by keyword); the precedence is Step 1's, a trade named so it can be contested (a live side behind or unable to judge is protected from nothing, so a candidate that cures it is promoted even one stop short, the stop run it opens keeping the code named); an ordinary hold, judged again on the body of each check; `interlock_counts` carries each side's `absent_stop_trips` and `stop_past`. **Amended 2026-12-12 (ruling N, Claude's sixth pass on PR #165, on the sixth review round's F1 and the sixth outside review's first finding, in place of ruling M's comparison of verdicts):** the stop arm is one comparison of counts: with the live side in step, the candidate is held back where, on the one body, it leaves more calls at absent stop ids than the live side does (`absent_stop_calls`, candidate greater than live). A threshold is for raising an alarm on one schedule; the interlock sets two schedules against each other on one body, where any difference is the schedules', and the committed capture reads 0 calls at an absent stop id under the committed schedule, so one more is a difference and not noise. It closes a live side already short (Penn's 109: 42 calls beside 78, held), a station under the threshold (stop 54: 0 beside 4, held), a hold let go when the calls fell under five (still held), and the share of fast pairs keeping a repair out, which is no longer in the rule. `stop_past_threshold` stays the stop run's, the code's and the monitor's own read. One rule still: `interlock_holds_back` takes the two counts by keyword; the monitor asks with the live side's 0, and adds, as its own and not the rule's, that it vouches for no download whose own stop witness is past its threshold. `interlock_counts` carries `absent_stop_calls`. Its four trades, named so each can be contested, are in 6.2's record of the sixth pass and in Known gaps at merge (6.2). **Amended 2026-12-12 (ruling O):** the neither-can-judge bound counts from the first hold in an unbroken run of holds no decode could judge (3.2). **Amended 2026-12-12 (ruling P, Claude's seventh pass on PR #165, on the seventh review round's F2):** the stop arm weighs what the candidate restores: with the live side in step, the candidate is held back for its calls only where, on the one body, they outnumber the trains it restores, a call and a train weighed one for one (the candidate's `absent_stop_calls` less the live side's, greater than the larger of 0 and the live side's `missed` less the candidate's). Under ruling N a replacement that restored 4 trains the live schedule missed and left 1 call (stop 46) was held, with no bound and nothing named, where `main` takes it, and one call the feed kept making at a stop id only the live schedule has would have held every later publication the same way. One rule still, one expression changed; the arms in their order as before; the MISS margin unchanged; the monitor's answer unchanged, since beside a live side missing none a candidate restores none. Its three named points are in 6.2's record of the seventh pass and in Known gaps at merge (6.2). **Amended 2026-12-12 (ruling R, Claude's eighth pass on PR #165, on the eighth review round's F1 and F2):** ruling P is withdrawn, and the stop arm is ruling N's comparison again: with the live side in step, the candidate is held where its `absent_stop_calls` is greater than the live side's, whatever trains it restores or corrects. The order of the arms, the MISS margin, `interlock_counts` and the monitor's question are as they were at `a9bbba4`. Why: a train restored or corrected adds no row riders are served and removes none, and a call lost is a board row, so the weighing traded a departure riders see for trains they do not (6.2's record of the eighth pass has the measurement, on the committed capture; the ninth review round's F4 and F5 name the two places it reaches no further: a trip update naming no route, whose line a restored train gets back, and a stop the live schedule serves by none of its trips, whose calls the arm counts). The rule holds on any one measure and weighs none against another; its trades, named so each can be contested, are in 6.2's record of the eighth pass and in Known gaps at merge (6.2). |
| Q22 | **Yes**, dropped | A failed subway group's retained trains of the old generation are dropped at the swap and leave the map until that group decodes: they lose at most 600 s of trains already shown as stale, and the envelope keeps one stamp per archive (3.1, 4.3, 4.4, 6.4). |
| Q23 | **Yes to both** | Any borough's change rebuilds all six into a new whole directory, since they publish together, and a bus refresh in which any borough fails is `failed`, the live directory kept whole over a partial one (3.1, 4.1, 6.4). |
| Q24 | **Yes** | `AlertFeed` carries, per system, the stamp of the generation the server holds, and the page joins a system's alerts to its stations only while its own stamp for that system matches; while the stamps differ it leaves them off until the reload lands, since an alert on another station misleads where one left off only omits. While the server itself holds a schedule behind the publisher, the stamps agree and the join is as exposed as today (3.7, 4.4, 4.7, 6.3, 6.4). |
| Q25 | **Yes** | The worker starts no build until each cold-start warmup has returned or ended its first attempt, a first attempt that fails counted as ended, and the bus build has returned; a later retry of an archive that failed can still build beside a refresh. **The reason, restated:** after Q6 it is not memory; the wait is short (the last archive was promoted 13 to 41 s after the first on 2.1's eight cold starts), and it keeps a build from running beside the cold start's loads, the one combination no harness measured (3.10, 4.2, 6.1). |
| 5.1 item 25 | **Reversed** | The refresh borrows whatever token the pollers are being served, through a hold as well and whatever its age, and still never mints, invalidates or confirms. **The reason:** the pollers use that same token throughout a hold, borrowing it mints nothing, and a hold can last to the next Eastern midnight, so sitting it out only delays a schedule the trains may already be on. Q18's new sentence is what keeps this from re-posting a token the download endpoint refuses. Item 24 is amended with it (3.2, 3.4, 4.1, 5.1, 6.1). |

**The other proposals of 5.1 are accepted as proposed**, item 24 as amended with item 25 and item 37
as amended by Q6 and Q25. Where an item named a question as open it now states the decided rule,
and items 2, 15, 26 and 27 carry what Q13, Q14, Q21, Q18, Q2 and Q6 add (5.1).

**What changed in the body, and where.** Every changed sentence is marked at the sentence,
`Amended 2026-11-28`: as a bold lead before a sentence or a paragraph that replaces or follows one,
or in parentheses after a changed clause, in a table cell or a list item as elsewhere. Two headings
changed and carry no mark, following the freshness contract's precedent: section 3's, which adds
that each question is answered, and 6.0's, which no longer names the channel. The
twenty-five questions and their recommendations in 5.2, and the six verbatim quotations before
section 1, are unchanged byte for byte. Each place, by section:

- **The Status paragraph** says DECIDED, by Ben on 2026-11-28 on Claude's rulings, nothing built,
  the questions and recommendations kept as posed; "It decides nothing" is kept and followed by the
  count of the answers and the 5.1 items they reverse or amend; the sentence that said where the
  answers were to go says that they reversed item 25 by name, where they are and how the body is
  marked.
- **The opening's lists**: the possible fourth window gains what Q15 decided, and A09's bullet trades
  "a memory ceiling (Q6)" for no ceiling and the memory record.
- **1.1.4**: its closing sentence on the fourth window gains what Q15 decided.
- **1.3**: its sentence on how Ben is told goes past tense and gains Q5's two channels, the reason
  for named codes and (a)'s limit.
- **2.1**: the overlap sentence gains its source, Railway's healthcheck documentation
  (https://docs.railway.com/reference/healthchecks, read by Claude on 2026-11-28), which words the
  condition as any 2xx code; the overlap is the documentation's, and that the about 574 MB sample is
  that overlap stays an inference. The sentence that sets the two instruments side by side gains
  what Q6 decided.
- **2.8.8** gains `observations-qualified`'s known false positive on a sparsely served LIRR night
  (`backend/models.py:1255-1257`; `backend/scripts/contract_monitor.py:392-394`), the reason Q5's
  poller watches named codes.
- **Section 3's introduction**: 3.10 holds refreshes to one at a time and records resident memory
  in place of a ceiling (Q6), and a sentence says all twenty-five are answered.
- **3.1**: the `njt` row's `njt_stop_schedule` (Q14); the identity gains `trailing_bytes` (Q13);
  the thread decided, with the note that after Q6 nothing bounds a build's memory in its thread
  (Q16); the single assignment after Q21's interlock; the live-state table's retained trains and
  the swap paragraph (Q22); what the generation leaves out, decided, with its reason restated
  (Q14); the bus directory, both halves (Q23); the closing line.
- **3.2**: the worker's sequence gains the interlock and the cold-start wait (Q21, Q25); five
  outcomes become six; the `refused` and `failed` rows' next checks (Q3, Q20) and the usage-limit
  case (Q2); the `deferred` row loses the memory case and gains "posted once" and its two next
  checks (Q6, Q18, 5.1 item 25); a `held_back` row (Q21); NJ Transit's check gains the usage-limit case
  (Q2); the evidence triggers find a token through a hold (item 25), and the MISS and stop runs
  gain their numbers and ends (Q9, Q8, provisional); the validity band and its crossings (Q19); the
  backoff gains the held-back and usage-limit cases (Q21, Q2) and its numbers (Q2, Q3, Q20); "the other
  direction" says its promotion and its wrong window are the design without the interlock, where
  the interlock holds its candidate and that Q21 answered its last sentence, and a new paragraph
  states the interlock and its margin with the evidence (Q21); a component that failed
  at the cold start, its rungs (Q20); the timers (Q2); the closing line.
- **3.3**: the two gaps' heading, now closed in a refresh, and each gap's rule (Q12 (a), Q13); the
  held generation past its span, under `static-refresh-failing` (Q12 (b), Q4); the closing line.
- **3.4**: the borrow, through a hold and whatever the token's age, posted once, and the
  usage-limit case (5.1 item 25, Q18, Q2); the posted-once reason with its 2,160 posts (Q18); the
  variant proposed against becomes the variant taken (item 25); the measured table's trailing-bytes
  row (Q13); the proof's cases go from six to nine (the ceiling outside a hold, the borrow through a
  hold, posted once, trailing bytes refused, the usage limit) and its mutations from three to four;
  the unknowns gain getGTFS's usage-limit answer; the closing line.
- **3.5**: `last_check` gains `held_back` and `deferred`'s two cases; `consecutive_failures` leaves out
  a held-back check; a `last_build_memory` row (Q6); `/healthz`'s code named, with its band and Q18's
  narrowing of the age arm (Q4, Q18), held-back time counted in it and the lead that can then reach the
  code (Q21), the exclusion from `consecutive_failures` and the counted time both reversed by the
  second ruling (below), under which a held-back check resets the count to 0 and restarts the age
  arm's clock (Amended 2026-11-28, second ruling, Q21); the monitor's WARN beside a refusal (Q4);
  the verdict's periods at the jitter's longest (Q2) and its held-back case (Q21); the closing line.
- **3.6**: rows (a), ntfy and its topic, and (b), named codes; the decision after the recommendation
  paragraph; the poller's record, not yet recorded; the closing line.
- **3.7**: the reload is silent (Q7); the station-alert join is stamped per system and left off
  while the stamps differ (Q24); the closing line.
- **3.8**: the MISS code is `njt-schedule-behind`, with its thresholds (Q9); the stop witness's
  thresholds, mark, code and end (Q8); both provisional; the closing line.
- **3.9**: a start from a cache checks at once (Q10); no volume (Q11); the 30-day rule removed
  (Q10); the closing line.
- **3.10**: the worker waits for the cold start (Q25); no ceiling, its three reasons and the
  measurement in its place (Q6); the closing line.
- **Section 4's introduction**: the proposed names are decided.
- **4.1**: the stop schedule kept (Q14); the borrow-only read, posted once and the usage-limit
  failure (5.1 item 25, Q18, Q2); the two refresh-only refusals (Q12, Q13); the bus directory (Q23).
- **4.2**: the next check's periods and a cached archive's check at once (Q2, Q10); the worker
  waits (Q25); the failure rungs (Q20).
- **4.3**: the retained copies dropped, and the trip-update body kept from Step 1 with what the
  interlock runs on (Q22, Q21); the mark's speed (Q8).
- **4.4**: `static_generations` names `AlertFeed` and one subway generation (Q24, Q22).
- **4.5**: `generation` gains `trailing_bytes` (Q13); `last_check`, `consecutive_failures` and a
  `last_build_memory` row (Q6, Q18, Q21); the `/healthz` paragraph (Q4, Q5, Q8, Q9); "asserted
  today" gains `backend/models.py:1348-1351` (Q8, Q9).
- **4.6**: the `njt-schedule-behind` note widened (Q8, Q9); the WARN beside a refusal (Q4); the
  channel (Q5); "asserted today" (Q4).
- **4.7**: the alerts join (Q24); what a rider is told (Q7).
- **4.8**: the golden's exception decided (Q8); the new tests gain the answers' cases (item 25,
  Q18, Q2, Q21, Q25, Q12 (a), Q6).
- **4.10**: a held-back check is not the runbook's case (Q21).
- **5.1**: its introduction; items 2, 5, 11, 12, 14, 15, 19 to 27, 30, 32 and 34 to 37.
- **5.2**: its introduction says the questions are answered; the questions and recommendations are
  unchanged.
- **5.3**: the unknowns gain getGTFS's usage-limit answer (Q2).
- **6.0**: the heading, and the channel on its own branch (Q5).
- **6.1**: what it builds (Q2, Q6, Q12, Q13, Q14, Q18, Q21, Q25, item 25); the acceptance's fake
  TripUpdates feed and held-back candidate (Q21, Q18, Q2), carried by the F07 witness's NJ Transit arm
  (Q21); the budget witness's cases and its getGTFS count (item 25, Q18, Q2) and its trailing-bytes
  outcome (Q13); the generation test's wait (Q25), interlock case, memory record and refusal of a
  candidate with no service today (Q21, Q6, Q12 (a)); mutations 11 and 12 (Q21, Q18); the watch
  (Q2, Q6).
- **6.2**: what it builds, no longer the interlock but Q9's count in it (Q4, Q8, Q9, Q18, Q21); the
  acceptance (Q4, Q18); the witness's shapes, its usage-limit case under a behind run and its
  API-first case (Q2, Q8, Q9, Q18, Q21); the monitor case and mutations 6 and 10 (Q4).
- **6.3**: what it builds and the witness's printout (Q7, Q24); mutation 10 added (Q24).
- **6.4**: what it builds (Q10, Q14, Q22, Q23, Q24); the generation test and the second world (Q22,
  Q23, Q24); mutations 9 and 10 added (Q22, Q23).
- **6.5**: the verdict, a held-back NJ Transit check a WARN, its witness case and mutation 6 (Q21).
- **What this order leaves for later**: no volume, and the ceiling Q6 declined (Q11, Q6).

**Readings, two placements, two citations and the added cases, made while amending and recorded
so they are not mistaken for decisions.** **Amended 2026-11-28 (second ruling):** the second
ruling of that day made the first reading below a decision, reversing what it read of Q4's age
arm, widened 4.10's to any deploying merge and confirmed the others as written, Q21's margin now
marked provisional (below).

- **`held_back`.** **Amended 2026-11-28 (second ruling, Q21):** the outcome of a check Q21's
  interlock holds back was this amendment's reading, under another name, and is now the second
  ruling's decision (below), in its name and in its effect. Q21 keeps it out of the failures
  and Q18 leaves `deferred` its two token cases, so neither `deferred` nor `refused` could
  carry it. It climbs
  Q3's rungs, as Q21 poses it, and its neither-can-judge hold is counted from that candidate's
  first hold. It is a good check, which resets `consecutive_failures` to 0 and restarts Q4's age
  clock, so a lead raises no code by either arm. What this item first read, that the age arm
  counted the time and so a long lead could raise the code, and its arithmetic are kept in the
  second ruling's record as the reason that ruling was needed.
- **Q21's margin** is this amendment's, as the rulings asked: at least 5 and at least one in four
  of the live decode's joined, the behind rule's own floor and share, with 3.2's evidence. Step 1
  reads "in step" by the behind rule and the counts the decode already makes, where Q21 as posed
  reads it by Q9's trigger, which Step 2 builds. The second ruling confirms it and marks it
  provisional, as Q8's and Q9's numbers are: no difference has been measured between the trips
  two decodes of one trip-update body join, and Step 2 replaces its "joins fewer" arm with Q9's
  count (3.2)
  (Amended 2026-11-28, second ruling, Q21).
- **Q6's record** is placed on `/api/status`, as `static_archives.<archive>.last_build_memory`, read
  from `/proc/self/status` (`VmRSS` and `VmHWM`), not in the check's log line, because Step 1's
  watch reads production by read-only GETs and Railway's logs are not read from here. The
  high-water mark is read before the build as well as after, so a build that set a new peak for the
  process shows it.
- **Q13's cold-start record** is placed in the identity, as `trailing_bytes`, so it is published
  with `generation`.
- **Q5's reason** cites "2.8's known false positive on a sparse LIRR night", and 2.8 held none at
  `909f30a`. The false positive is `observations-qualified`'s (`backend/models.py:1255-1257`;
  `backend/scripts/contract_monitor.py:392-394`; `backend/` is unchanged from `16d1c19` to
  `909f30a`), and 2.8.8 now carries it, so the citation resolves.
  **Amended 2026-11-28 (second ruling, Q5):** the error was the ruling's: Claude's ruling cited 2.8
  for a fact 2.8 did not carry at `909f30a`. The two code citations above say it, and Claude read
  both at `16d1c19`; 2.8.8 carrying it is the right repair.
- **The added cases and mutations.** The proof witness's case of an over-age token borrowed through
  an allowance hold, 6.1's case of a refresh refusing a candidate with no service today (Q12 (a)),
  6.2's acceptance and witness case of a getGTFS refusing every new token outside a hold and inside
  an allowance hold, 6.2's witness case of a usage-limit refusal while a behind run is open (Q2),
  6.5's witness case of a held-back NJ Transit check (Q21), 6.1's mutation 12, 6.3's mutation 10, 6.4's
  mutations 9 and 10 and 6.5's mutation 6 follow from the answers; of the mutations, only 6.1's
  mutation 11, Q21's, is named by the rulings.
- **4.10's held-back check** follows from Q21's own reason, that a Redeploy would load the same file; the
  rulings do not name the runbook. The second ruling does, and widens it from the Redeploy to any
  deploying merge (below) (Amended 2026-11-28, second ruling, Q21).
- **Railway's documentation** words the condition as "any 2xx status code" where 2.1 had written
  200, so 2.1 now says both.

**A second ruling, 2026-11-28, on `273b6e2`: a check Q21's interlock holds back is a good check,
its outcome is `held_back`, 4.10 covers any deploy, and the other readings stand.** Claude ruled it
on its look at `273b6e2`, the commit that appended these Decisions, and Ben accepted it the same
day. It is a second ruling of that day, not an erratum. Its four points:

1. **A check the interlock holds back is a good check.** A good check is `unchanged`, `promoted` or
   `held_back`. It restarts Q4's age clock and resets `consecutive_failures` to 0, and one
   definition serves both arms, so Q21's recommendation stands as posed (Amended 2026-11-28, third ruling: in its conclusion only, an overstatement that was the ruling's, below): a lead raises no code, by
   either arm. **The reason:** the code says the refresh cannot complete its checks, and a
   held-back check completed: it downloaded, passed the gates, built and judged. Counting its time
   would raise `static-refresh-failing` on a refresh doing its job, on the code Q5's poller is to
   watch, which is the false alarm Q5's own reason rules out. **What bounds a hold instead**, stated
   now in 3.5 where the age arm was stated for it: the trains, since once they move the live decode
   is behind or the candidate no longer joins fewer, and the next check promotes; the publisher,
   since a changed publication is a new candidate, judged afresh; the neither-can-judge bound, one
   timer period from that candidate's first hold (**Amended 2026-12-12, ruling O:** from its first hold in an unbroken run of holds no decode could judge); and the live generation's own `service_through`,
   Q12 (b)'s arm of the code, which this ruling does not touch. **What shows a hold:**
   `static_archives.njt.held_back_since` and `held_back_content`, when the current hold began and
   the held-back candidate's `content`, null when there is none (3.5, 4.5), and 3.5's verdict,
   which keeps its WARN and prints since when. A hold FAILs no line and raises no code.
2. **The outcome's name is `held_back`, not `held`.** The document already uses "held" for the
   generation production holds (Step 5 is the held-versus-upstream check), "hold" for a mint hold
   and "held 600 s" for a code, and a fourth sense in an API value would be misread, by Ben on
   `/api/status` first. The outcome is renamed wherever it is a value or names the interlock's
   outcome, and every other "held" is left alone.
3. **4.10 gains any deploy, not only the runbook's Redeploy.** A merge that Railway deploys while
   NJ Transit's last check is `held_back` is a cold start, and it loads the publication the
   interlock is holding back, with nothing to return from. So before a deploying merge
   `static_archives.njt.last_check` is read; if it is `held_back`, the merge waits for the hold to
   end unless the deploy cannot wait, and the choice is recorded (Amended 2026-11-28, third ruling, Q21: the read is now of NJ Transit's state and passes only on a good one, below). **The reason** is Q21's own, that
   a Redeploy would load the same file, which is true of every deploy: a cold start has no
   interlock, and this design does not give it one.
4. **The other readings are confirmed as written**: Q21's margin, now marked provisional as Q8's
   and Q9's numbers are; `last_build_memory` on `/api/status` from `VmRSS` and `VmHWM`, null where
   the file is absent; `trailing_bytes` in the identity; the added cases and mutations; and
   "any 2xx". On Q5's reason, the citation of 2.8 was Claude's error, since 2.8 carried no such
   fact at `909f30a`; the two code citations say it (Claude read both at `16d1c19`), and 2.8.8
   carrying it is the right repair. The Readings now say that the error was the ruling's.

**Why the ruling was needed: the first reading's arithmetic, kept here as the record and not as
the rule.** At `273b6e2` the outcome was named `held`, and the Readings' first item and 3.5 read
Q4's age arm as counting the time a check spent in it, since Q18's backstop leaves out only the two
named mint holds. A lead the trains close by themselves could then raise `static-refresh-failing`
once three of Q2's 6 h periods, 18 h, had passed since the last `unchanged` or `promoted` check.
The time from that check to the promotion adds three spans: the part of a 6 h period that ran
before the API moved, under 6 h; the lead; and the wait from the trains' move to the check that
promotes, which in Step 1 is up to one of Q3's 60 min rungs, 66 min at the jitter's longest (60
times 1.1), and from Step 2 is short, since the move starts a run of the evidence and with it a
check at once (3.2). So in Step 1 a lead longer than 10 h 54 min could raise the code (18 h less
6 h less 66 min), and from Step 2 one longer than about 12 h (18 h less 6 h; arithmetic). The
bounds on record allow the API a lead of up to 11 h 28 min 26.37 s on 2026-11-27 and under 19.12 s
on 2026-11-10 (2.3's table), and the first is longer than 10 h 54 min: in Step 1, under that
reading, the recommendation's "so a lead raises no code" was true of the count arm alone. Step 1
builds no `/healthz` code, since Q4's `static-refresh-failing` is built in Step 2 (6.2), so the
10 h 54 min figure, as the first reading gave it, reads Step 1's rungs against a code that only
Step 2 brings; from Step 2, where the evidence shortens the wait, the threshold is the one of
about 12 h above. The body no longer carries this arithmetic.

**The second ruling's readings, made while writing it into the body and recorded so they are not
mistaken for its points.**

- **The name's forms.** `held_back` is code-formatted wherever it is a value. In prose that names
  the interlock's outcome the verb is "held back" ("the candidate is held back", "a check the
  interlock holds back") and the adjective is "held-back" ("a held-back check", "the held-back
  arm", "the held-back case", "a held-back candidate"). Every other "held" is left alone. 5.2 is
  not touched at all, so Q21's recommendation keeps "the held check", the outcome now named
  `held_back`. The noun "hold" for the interlock's hold is the ruling's own ("wait for the hold
  to end") and is kept, as is "holds" for what the interlock does to a candidate; where "holds"
  names a check by its outcome, as 3.2's backoff had it, it becomes "holds back".
- **The two fields.** `static_archives.njt.held_back_since` is when the interlock first held back
  the candidate `held_back_content` names, and `held_back_content` is that candidate's `content`;
  both are null when there is no current hold. A check that holds back a candidate sets them,
  keeping `held_back_since` while later checks hold back the same `content` and taking the new
  check's time when one holds back a different `content`, since a changed publication is a new
  candidate judged afresh; a check that ends `unchanged` or `promoted` clears both to null; and
  `refused`, `failed` and `deferred`, in which the interlock judges no candidate, leave both as
  they were (Amended 2026-11-28, fourth ruling, Q21: a `refused` check whose candidate's `content`
  is known and differs from `held_back_content` now clears both, by the fourth ruling's point 1,
  below). Two more
  follow and are read here, not ruled: the neither-can-judge bound's one timer period runs from
  `held_back_since` (3.2, 3.5); and since `StaticArchiveStatus` is one model for every archive
  (`backend/models.py:993-1017`), the two fields are on every archive's entry and the bus index's,
  null outside NJ Transit, which alone has an interlock (3.5, 4.5).
- **What of Q21's recommendation stands.** The recommendation, kept in 5.2, has "the held check
  counted apart from `consecutive_failures`, as Q18 counts a deferral", and a deferral neither
  counts nor resets the count (3.5, 4.5), where the ruling's good check resets it to 0. What stands
  as posed is the recommendation's conclusion, that a lead raises no code, now by either arm:
  that is the sense in which point 1 says it stands. Its counting rule does not stand, and that
  rule applied to a held-back check is 6.1's mutation 13. The two rules differ only where a
  refused or failed check comes before a held-back one with no `unchanged` or `promoted` check
  between them, which is 6.1's case for that mutation.
- **The margin's basis.** The ruling marks Q21's margin provisional, as Q8's and Q9's numbers
  are, and gives no basis for it. The basis 3.2 and the Readings now state is read here, not
  ruled: the margin is the behind rule's floor and share carried over by reasoning, and no
  difference has been measured between the trips two decodes of one trip-update body join. 2.6b
  did read one realtime snapshot under two stop tables, for implied speeds and absent stop ids,
  not for joins.
- **The marks.** A sentence the second ruling changes beyond the rename is marked as the first
  ruling's are, with its source named: a bold lead "Amended 2026-11-28 (second ruling, Q21)" or a
  parenthetical "(Amended 2026-11-28, second ruling, Q21)", with Q5 for the Readings' citation,
  and with no question where the change is the ruling as a whole (the Status sentence, the
  Decisions' pointer and the Readings' lead). A
  sentence changed only by the rename keeps its "Amended 2026-11-28" mark and gains none: every
  renamed occurrence in the body is in text the first ruling added and marked that day, and every
  one in these Decisions is under their dated heading.
- **The record's place.** Here, after the Readings at the end of the Decisions, in the form of the
  freshness contract's ruling of 2026-11-08 (`docs/design/freshness-contract.md:2903`), with a
  pointer in the opening paragraph of these Decisions and a sentence in the Status paragraph, both
  marked. Q4's and Q21's Consequence cells are amended in place, as that contract's Q9 cell is
  (`docs/design/freshness-contract.md:2857`), and their Answer column is unchanged.
- **Where 4.10's choice is recorded**, in that merge's pull request: the ruling says to record the
  choice and does not say where.
- **What the read before a deploy does not see.** **Amended 2026-11-28 (third ruling, Q21):** the
  third ruling closed this gap by reading the state, `held_back_since` and `last_checked_at` beside
  `last_check`, and recorded what no read can see as a limit (below).
- **Item 22's words.** 5.1's item 22 said a refresh "holds back" three candidates; two of them are
  `refused`, so it now names each one's outcome, and only Q21's is held back. The item had no
  "held"; it changes for the rename's reason.
- **The watches.** Section 6's watch reads `static_archives.njt.last_check` before each deploying
  merge from Step 2 on (Amended 2026-11-28, third ruling, Q21: it now reads the state, below), since production runs the interlock from Step 1's deploy, and 6.4's watch
  takes NJ Transit's `held_back` as a good check at its period.
- **The added cases and mutations**, none named by the ruling, each following from it: 6.1's
  acceptance reading `consecutive_failures` and the two fields at each check at which E is
  held back, and the F07
  witness printing the fields; 6.1's generation test, a failed check followed by a held-back one
  (mutation 13) and `held_back_since` across holds of one `content` and of another (mutation 14),
  with the fields left by `refused`, `failed` and `deferred` and cleared by a promotion or an
  `unchanged` check; 6.2's acceptance case of a hold kept past three timer periods with no code,
  and its witness's API-first case driven past them (mutation 12); 6.5's witness case printing
  `held_back_since` and still a WARN for a hold more than three timer periods old (mutation 7);
  and 4.8's list of new tests, which gains them.

**The rename and its scope.** At `273b6e2` the word "held" occurs 208 times as a whole word,
counted for this ruling with a regular expression (`grep -o -i -w held` prints 207, since on Q8's
row of the table above it stops after "withheld" and misses the row's last one), and 21 of them are
the code-formatted value `held` (`grep -o`). Read one by one, 45 named the interlock's outcome: 1
already as "held back" (6.2's witness), 1 in 5.2 and 43 outside it. Of the 43, 41 are renamed, to
`held_back` as a value, "held back" as a verb or "held-back" as an adjective, and 2 went with the
sentences this ruling removed, 3.5's on the time a check spent in the outcome and the Readings'
first item's on the age arm. The one in 5.2, "the held check" of Q21's recommendation,
is kept, since 5.2 is not touched. The rename runs through these Decisions as through the body;
outside 5.2, the old name stands only in this record.

**What the second ruling changed in the body, and where.** Each place, by section:

- **The Status paragraph**: a sentence names the second ruling, what it decided and where it is
  recorded.
- **3.2**: the outcome sentence and the outcome's row renamed, and the backoff's "a check Q21's
  interlock holds" now "holds back"; the row's `held_back` a good check,
  which resets `consecutive_failures` to 0, restarts Q4's age clock and sets the two fields; the
  interlock paragraph's check renamed and made a good check, not a failure; the margin marked
  provisional, with what it rests on and what replaces its "joins fewer" arm; the closing line.
- **3.5**: `last_check`'s value renamed; two new rows, `held_back_since` and `held_back_content`;
  `consecutive_failures` counted since the last good check, `held_back` included, a deferral
  neither counting nor resetting it; the code's band naming the three good checks; the first
  ruling's sentence counting the time a check spent in the outcome, and the lead arithmetic after
  it, replaced by the definition, its reason, the four bounds and what shows a hold; the verdict's
  WARN printing since when, in place of the sentence on a hold kept past three timer periods that
  raised the code and FAILed `production:healthz`; the closing line.
- **3.9**: a cold start has no interlock, with a pointer to 4.10.
- **4.5**: `last_check`'s value renamed; the two new rows; `consecutive_failures` as in 3.5.
- **4.6** is unchanged: it does not repeat the FAIL, since its Q4 bullet FAILs `production:healthz`
  on the code, which a hold no longer raises.
- **4.8**: the new tests gain the second ruling's cases.
- **4.10**: the rename; any deploying merge, the Redeploy one case of it, with the read of
  `last_check`, the wait and the record of the choice (Amended 2026-11-28, third ruling, Q21: the read now of the state, below).
- **5.1**: items 15 (a good check, only the deferral counted apart), 22 (each candidate named by
  its outcome), 27 (the two fields) and 36 (any deploying merge; Amended 2026-11-28, third ruling, Q21: its read now of the state, below).
- **Section 6's introduction**: the watch reads `last_check` before each deploying merge from
  Step 2 on (Amended 2026-11-28, third ruling, Q21: it now reads the state, below).
- **6.1**: what it builds names the two fields and their rule, the check `held_back` a good check,
  and the margin provisional; the acceptance's renames, and the count and the fields at each
  check at which E is held back; the F07
  witness's rename and printout; the generation test's renames and its cases for the count and the
  fields; mutations 13 and 14.
- **6.2**: what it builds reads one good check for both arms; the acceptance's hold kept past three
  timer periods with no code; the API-first case driven past three timer periods; mutation 12.
- **6.4**: the watch takes NJ Transit's `held_back` as a good check at its period.
- **6.5**: the verdict's renames and its since-when WARN; the witness's rename, its printout and its
  long hold; mutation 6 renamed; mutation 7.
- **The Decisions**: the opening paragraph's pointer; Q4's and Q21's Consequence cells amended in
  place, Q21's also beside its words "counted apart from failures"; the rename in the first
  ruling's list of changes, in its 3.2, 3.5, 4.10, 6.1 and 6.5 bullets, each changed by the rename
  only but for a marked pointer in the 3.5 bullet to the two rules this ruling reverses; the
  Readings' lead, its first item now a pointer to this ruling, the margin, Q5 and 4.10
  items, and the rename in the added-cases item; and this record.

**A third ruling, 2026-11-28, on `566f748`: the read before a deploy is of NJ Transit's state and
passes only on a good one, the interlock's own counts are served, and the second ruling's reading of
Q21 is confirmed.** Claude ruled it on its look at `566f748`, the commit that recorded the second
ruling, and Ben accepted it the same day. It is a third ruling of that day, not an erratum. Its two
points and one confirmation:

1. **The read before a deploy is of the state, and it passes only on a good one.** (Amended
   2026-11-28, fourth ruling, Q21: the fourth ruling's point 2 adds a fourth condition, no mint
   hold, and a fourth value, and its point 1 has a `refused` check of another `content` end a hold,
   below.) A deploying merge
   goes ahead when all three hold for `static_archives.njt`: `last_check` is `unchanged` or
   `promoted`; `held_back_since` is null; and `last_checked_at` is no older than one of NJ Transit's
   timer periods (6 h at Q2's period, a reading below). Otherwise the merge waits for a check that
   reads so, unless the deploy cannot wait, and that merge's pull request records the three values
   read and the choice. **The reason:** the question before a deploy is whether a cold start would
   load what production already serves. With no volume (Q11) the running process is the only place
   the good generation lives, and a deploy discards it. Each other state leaves the question open or
   answers it no: a hold in force, whatever the last check's outcome, since the cold start loads the
   held-back publication; `refused`, since NJ Transit serves a publication the refresh's gates
   turned away, and Q12 (a)'s and Q13's refusals are a refresh's only, so a cold start can promote
   it, and where a gate both share refuses it, the cold start holds no NJ Transit generation at all;
   `failed` or `deferred`, since the refresh could not compare, and a cold start depends on the same
   API; and a last check older than a period, since its outcome is stale. It replaces the second
   ruling's point 3 wherever the body stated that point's read of `last_check` alone as the rule in
   force: 4.10, 3.9's pointer, 5.1 item 36 and section 6's watch, and 6.4's watch if it repeats the
   read, which it does not (a reading below); and in the second ruling's record, "What the read
   before a deploy does not see" becomes a pointer to this ruling. It also closes the gap the second
   ruling's readings recorded as a limit of that read: a `refused`, `failed` or `deferred` check
   leaves `held_back_since` and `held_back_content` as they were, so a hold can be current while
   `last_check` names another outcome, as after a getGTFS usage-limit refusal that follows a hold,
   and a read of `last_check` alone then passed.
2. **The interlock's own counts are served.** **The reason:** the second ruling marked Q21's margin
   provisional, as Q8's and Q9's numbers are, and those are revisable because their counts are
   served (from Step 2; 3.8). The interlock's were not: nothing in 3.5, 4.5 or 6.1 recorded what it
   judged by. So at every check in which the interlock judges, whichever way it goes,
   `static_archives.njt` records both decodes' counts, `joined`, `checked` and the mismatch count
   under the live generation and under the candidate, and the number of trip updates in the body;
   the record is null when the last check judged nothing. 3.5 and 4.5 name the field, 6.1's build
   and its generation test carry it, the F07 witness prints it, and Step 1's watch reads it at each
   lead, which is the margin's first measurement.
3. **The second ruling's reading of Q21 is confirmed, and the wording was Claude's.** The second
   ruling's point 1 said "Q21's recommendation stands as posed", and that overstated it. The
   overstatement was the ruling's, Claude's, and not the reading's: the recommendation's conclusion
   stands, that a lead raises no code, and its counting rule does not, as the second ruling's
   reading "What of Q21's recommendation stands" records. That reading is left as written, and a
   marked pointer follows "stands as posed" in the second ruling's point 1. The second ruling's
   other readings are confirmed as written: the name's forms, the two fields' rule, the fields on
   every archive's entry, the margin's basis, the marks, the record's place, the pull request as the
   place for 4.10's choice, item 22's words, the watches, and the added cases and mutations.

**The limit, recorded and not closed.** What no read can see: a publication newer than the last
check, for up to one timer period (6 h at Q2's period, a reading below). A deploy in that window
starts cold on a publication no interlock judged, and it corrects itself only when the trains move.
4.10 says so, and "What this order leaves for later" records it as a second case in which Q11's
volume would be revisited, since a kept last-good generation is what would give a cold start
something to judge against.

**The third ruling's readings, made while writing it into the body and recorded so they are not
mistaken for its points.**

- **The period.** "One of NJ Transit's timer periods" is 6 h at Q2's period: NJ Transit's timer is
  every 6 hours and is not jittered, the jitter of 0.9 to 1.1 being the public archives' hour's and
  the rungs' (3.2, 4.2, Q2's cell), so the read's 6 h agrees with the NJ Transit arm of 3.5's
  verdict. The age is read from `last_checked_at`, which 3.5 defines as when the last check ended;
  4.5 words it as when the last check ran, and 3.5's definition is the one read. A check ends after
  its timer fires, the getGTFS download alone answering in 428 ms overnight and 8.9 s at peak when
  it was verified (`backend/njt_static.py:139-141`), so `last_checked_at` can be older than 6 h
  while a check is in flight, and the read then waits for that check, as the rule has it.
- **A good state is not a good check.** The ruling's "good one", in its point 1's words and in
  4.10's, is a state that meets all three conditions (Amended 2026-11-28, fourth ruling, Q21: four,
  by the fourth ruling's point 2, below). The second ruling's good check, `unchanged`,
  `promoted` or `held_back`, is Q4's (3.5), and a `held_back` check fails the read.
- **The second condition.** Under 3.5's rule for the two fields, a check that ends `unchanged` or
  `promoted` clears `held_back_since` to null, so the second condition follows from the first. It is
  read anyway, as the ruling has it, so the read does not rest on that rule.
- **A cold start's promotion.** After a deploy, `last_check` is the cold start's `promoted` (3.9),
  `held_back_since` is null and `last_checked_at` is fresh, so a deploying merge within 6 h of it
  passes the read (Amended 2026-11-28, fourth ruling, Q21: and only where `/healthz` names no mint
  hold, by the fourth ruling's point 2, below): the next cold start would load what the last one
  loaded, unless NJ Transit has
  published since, which is the limit. `interlock_counts` null and `last_check_trigger` `cold-start`
  show that no interlock judged that promotion.
- **A mint quota.** **Amended 2026-11-28 (fourth ruling):** settled by the fourth ruling's point 2,
  below. The read does not see `njt-mint-quota`, the `/healthz` code for NJ Transit
  refusing the account's eleventh getToken of an Eastern day, the NJ Transit layer then dark until
  Eastern midnight (`backend/models.py:1284-1292`). Under it the refresh still borrows the token the
  pollers are served (4.1, 5.1 item 25), so a check can end `unchanged` and the read pass, while a
  cold start mints on its first NJ Transit request (`backend/njt_auth.py:172-173`), which NJ Transit
  then refuses, so a deploy in that state does not load what production serves. The ruling does not
  name the state; it is recorded here as a second thing no read of `static_archives.njt` sees,
  beside the limit, and is not decided.
- **3.5's verdict beside a hold.** **Amended 2026-11-28 (fourth ruling):** settled by the fourth
  ruling's point 5, below. The verdict's held-back arm, in 3.5 and 6.5, reads `last_check`
  alone, so with a hold in force behind a `refused` or `failed` check the line FAILs on its arm for
  a `refused` or `failed` last check, the case the runbook's Redeploy is for, and the design does
  not have it print `held_back_since`, while 4.10 says to wait while the hold is in force. The
  ruling changes the read before a deploy, not the verdict, which is left as it was; this is
  recorded so that FAIL is read beside `held_back_since`.
- **6.4's watch.** It reads each archive's `last_check` after Step 4's deploy, where NJ Transit's
  `held_back` is a good check at its period, and does not repeat the read before a deploy, so it is
  unchanged. The ruling names it only "if it repeats the read".
- **The Redeploy.** **Amended 2026-11-28 (fourth ruling):** settled by the fourth ruling's points 4
  and 1, below. The second ruling made the runbook's Redeploy one case of any deploy, so the
  read governs it too. The Redeploy for NJ Transit's refresh that did not take is by its nature
  taken on a state the read does not pass, a `refused` or `failed` check of a publication the
  operator judges good, so it goes ahead only as the read's exception, a deploy that cannot wait,
  with the three values read and the choice recorded; while a hold is in force, the runbook still
  says to wait for the trains, or for the hold's one timer period. 4.10 keeps its sentences, each
  amended with a mark where it changes: the runbook's first sentence gains that the Redeploy is a
  deploy like any other under the read, and for NJ Transit's own refresh, taken on a state the read
  does not pass, goes ahead only as that exception, and the first ruling's sentence on a held-back
  check is widened in place to a hold in force whatever the last check's outcome, read as
  `held_back_since` not null. "By its nature" is read as true of NJ Transit's own refresh: a
  Redeploy for another archive's refresh that did not take is a deploy like any other, governed by
  the same read of `static_archives.njt`, and it goes ahead when NJ Transit's state meets the read's
  three conditions; where NJ Transit's own refresh did not take on a state that still meets them,
  the Redeploy is such a deploy too, and needs no exception. A `deferred` NJ Transit check also
  fails the read. The ruling does not name the Redeploy; this reading names `refused` and `failed`
  for it, and the body names those two; whether the runbook's Redeploy is also for a `deferred`
  check is left open here, not decided.
- **A hold on a publication NJ Transit has replaced.** **Amended 2026-11-28 (fourth ruling):**
  settled by the fourth ruling's point 1, below. A check of another `content` that a gate
  refuses leaves `held_back_since` and `held_back_content` as they were (3.5), so a hold can name a
  publication NJ Transit no longer serves. The trains cannot end that hold, and the
  neither-can-judge period ends a hold only at a check of its own candidate (3.2); only an
  `unchanged` or `promoted` check clears it, and a gate that keeps refusing the new publication
  gives neither. The runbook's wait while a hold is in force then has no end, and it bars the
  Redeploy the `refused` check would otherwise allow as the read's exception; that Redeploy's cold
  start would load the refused publication, or none where a gate both share refused it, as point 1
  has it for `refused`, and not the held-back one. The ruling does not settle this; it is recorded
  here as open, not decided.
- **Where the Redeploy's record goes.** **Amended 2026-11-28 (fourth ruling):** settled by the
  fourth ruling's point 4, below. A Redeploy is not a merge and has no pull request, and the
  ruling names only a merge's pull request as the place of the record. This design names no other
  place: 4.10 says it names none, and the place is left open here, not invented.
- **Q11's second case.** Wherever the document stated Q11's revisit condition as its only case, a
  short marked clause names the second, so no sentence states one case as the only one: 3.9's "What
  a volume would change", 5.1 item 36's Q11 clause, Q11's Consequence cell, and "What this order
  leaves for later", where the ruling puts it. These are marked Q11, since the change is the
  volume's; 4.10's limit is marked Q21 and its sentence on the volume Q11. 5.2's Q11 is not touched.
- **The field's name and shape.** The ruling names no field; it is
  `static_archives.njt.interlock_counts`. Its keys are `trip_updates`, the number of trip updates in
  the body the interlock decoded, which is the trains poll's latest trip-update body (3.2), and
  `live` and `candidate`, each holding that decode's `joined`, `checked` and `number_mismatches`.
  Those are three of the five keys `IdentityReport.counts()` returns
  (`backend/feeds/njt.py:579-587`): `joined` and `checked` as `IdentityReport` defines them
  (`:561-574`), and `number_mismatches`, the behind rule's count (`:628-636`), read here as the
  ruling's "mismatch count". They carry the names `njt_feeds` publishes
  (`backend/models.py:898-900`, filled from `counts()` at `backend/pollers.py:1191-1199`).
  `no_identity` and `repeated_identity` judge nothing in the interlock and are left out.
  `trip_updates` is read as every entity of the body that carries a trip update, CANCELED and
  DELETED included, as 2.6a's table counts its 164 with CANCELED in the denominator, since the
  decode walks those before it drops canceled trips (`backend/feeds/njt.py:937-946`) and `joined`
  already counts the running ones. It is one number for both decodes, since both read one body.
- **When it is set and when null.** (Amended 2026-11-28, fourth ruling, Q21: a `refused` check of
  another `content` now clears the two fields, by the fourth ruling's point 1, and with no usable
  body the field is set with its three members null, by its point 3, below.) It is set at every
  check in which the interlock judges,
  whichever way it goes: a check that ends `held_back`, and an NJ Transit refresh's `promoted`, the
  neither-can-judge hold and the promotion after its one timer period included, where the counts
  show why, `checked` under 5 in both decodes (`can_judge_schedule`'s floor,
  `backend/feeds/njt.py:609-613`). It is null when the last check judged nothing: `unchanged`,
  `refused`, `failed`, `deferred`, and a cold start's promotion, since a cold start has no interlock
  (3.9). It is the last check's, where `held_back_since` and `held_back_content` are the current
  hold's, so a `refused`, `failed` or `deferred` check after a hold leaves the two fields set and
  reads `interlock_counts` null; 3.5's sentence on what shows a hold names the counts of "each check
  that ends `held_back`" for that reason.
- **No body to decode.** **Amended 2026-11-28 (fourth ruling):** settled by the fourth ruling's
  point 3, below. The design does not say what the interlock does when `_refresh_njt` has
  kept no trip-update body for it (4.3), as before the trains poll's first successful decode, and so
  not what `trip_updates` and the two decodes' counts then read. The ruling does not settle it; it
  is left open here, not decided.
- **The field on every archive's entry.** `StaticArchiveStatus` is one model
  (`backend/models.py:993-1017`), as the second ruling's reading of the two fields has it, so
  `interlock_counts` is on every archive's entry and the bus index's, always null outside NJ
  Transit, which alone has an interlock (3.5, 4.5).
- **Step 2's count.** From Step 2, where Q9's count of misses that are not ADDED replaces "joins
  fewer" (3.2, 6.2), the interlock judges by that count too, so each decode's entry gains it in Step
  2's build, written and marked in 6.2. Its key is `missed`, the name `njt_feeds` serves Q9's count
  under (3.8; 5.1 item 34); the ruling names none. 3.2's interlock paragraph and the rows of 3.5 and
  4.5 say so beside the field.
- **The watch at each lead.** The field holds the last check's counts only, and a lead shows in more
  than its held-back checks: a lead the interlock catches ends `held_back` until the promotion that
  ends it, which the interlock judges too, and a lead the margin lets through ends `promoted` at its
  first check, which only its counts show to be a lead. So the ruling's "at each lead" is read as
  after each check that sets the field, a `held_back` and an NJ Transit refresh's `promoted`,
  matched by its `last_checked_at`, which reads every lead without first knowing it is one; a check
  the watch does not read after is not seen. If no check inside the watch sets the field, it says
  so, as it says whether NJ Transit republished.
- **Places beyond the ruling's list.** The ruling names 3.5, 4.5, 6.1's build, its generation test,
  the F07 witness and Step 1's watch for the field. It is also written where the body lists what the
  interlock records, what `/api/status` serves or what is tested: 3.2's `promoted` and `held_back`
  rows, its interlock paragraph and its closing line; 3.5's sentence on what shows a hold and its
  closing line; 4.8's new tests; 5.1 item 27; and 6.2's build. 3.2's margin paragraph and Q21's
  Consequence cell say the margin is revisable by these counts. 6.1's acceptance is unchanged: the
  F07 witness prints the field through its scenario, and the generation test asserts it.
- **The pointers in the records.** Records stay records. Where the second ruling's record or the
  Decisions table stated the read of `last_check` alone as the rule, a short marked pointer names
  this ruling, one per item at most: the second ruling's point 3, Q21's Consequence cell, the
  reading "The watches", and the 4.10, 5.1 and section 6 bullets of what the second ruling changed.
  The 5.1 bullet names only "36 (any deploying merge)", and gains its pointer since item 36 read
  `last_check` alone. "What the read before a deploy does not see" keeps its bold name, its body now
  a marked pointer, and its substance is carried in point 1 above. "The watches" is confirmed as a
  reading of the second ruling, and its pointer says the read it describes is now of the state; its
  6.4 half stands. The Status paragraph's second-ruling sentence, the Decisions' opening pointer to
  the second ruling and the first ruling's list and Readings do not state that read, and are not
  touched.
- **The marks.** As the second ruling's: a bold lead "Amended 2026-11-28 (third ruling, Q21)" or a
  parenthetical "(Amended 2026-11-28, third ruling, Q21)", with Q11 where the change is the
  volume's, and with no question where the change is the ruling as a whole (the Status sentence, the
  Decisions' pointer, and point 1's pointer in the second ruling's record). Where a sentence the
  second ruling wrote is amended, as 4.10's any-deploy sentence, 5.1 item 36 and section 6's watch
  are, its second-ruling mark stays and the third ruling's mark sits beside the words it changes.
  Where the third ruling's text falls inside a paragraph that continues with older sentences (3.2's
  margin, "What this order leaves for later"), its mark is a parenthetical, so no bold lead seems to
  cover those sentences.
- **The record's place.** Here, after the second ruling's record at the end of the Decisions, in its
  form, with a pointer in the opening paragraph of these Decisions and a sentence in the Status
  paragraph, both marked. Q11's and Q21's Consequence cells are amended in place, and their Answer
  column is unchanged.
- **The added cases and mutations.** The ruling names the generation test and the F07 witness's
  printout; the cases follow from it: 6.1's generation test, the check that holds back publishing
  both decodes' counts and the body's trip updates, equal to what the two decodes it makes of
  `njt_tu.pb` count, the promotion after the neither-can-judge period publishing them too (the case
  mutation 15 needs), a refresh that promotes with no hold before it publishing its own two decodes'
  counts, since after the neither-can-judge hold the same body's counts would read the same if kept
  from the hold, and an `unchanged`, `refused`, `failed` or `deferred` check, those between holds
  among them, and a cold start's promotion reading null; the F07 witness printing `interlock_counts`
  per tick; 6.1's mutation 15, the counts recorded only on a hold, so that a promoted refresh check
  reads null where the answer is its two decodes' counts; and 4.8's list of new tests, which gains
  them.

**What the third ruling changed in the body, and where.** Each place, by section:

- **The Status paragraph**: a sentence names the third ruling, what it decided and where it is
  recorded.
- **3.2**: the `promoted` row records `interlock_counts` for an NJ Transit refresh and null for a
  cold start's promotion, and the `held_back` row records it; the interlock paragraph names the
  field, its shape, when it is set and when null, and Step 2's added count; the margin revisable as
  Q8's and Q9's numbers are, by its counts served from Step 1 and read by Step 1's watch at each
  lead; the closing line.
- **3.5**: a new row, `interlock_counts`; what shows a hold gains it; the closing line.
- **3.9**: the pointer to 4.10 names the read's three conditions and its exception; "What a volume
  would change" gains Q11's second case.
- **4.5**: a new row, `interlock_counts`, its nearest thing today `njt_feeds`' counts of the trains
  poll's own decode.
- **4.8**: the new tests gain the third ruling's cases.
- **4.10**: the runbook's Redeploy, a deploy like any other under the read, and for NJ Transit's own
  refresh only as its exception; its wait widened from a held-back check to a hold in force whatever
  the last check's outcome; the any-deploy sentence reads the state, its three conditions, and the
  three values recorded in the pull request; the reason and each other state's; the Redeploy as the
  exception, and its record's place, which the design does not name; the limit, and Q11's second
  case.
- **5.1**: items 27 (`interlock_counts`) and 36 (Q11's second case; the read of the state, the
  Redeploy its exception, and the limit).
- **Section 6's introduction**: the watch reads the state before each deploying merge from Step 2
  on, with the three conditions.
- **6.1**: what it builds names `interlock_counts` and its rule; the F07 witness's printout; the
  generation test's cases, an ordinary promotion's and the null between holds among them; mutation
  15; the watch reads the field at each lead, after each check that sets it.
- **6.2**: what it builds gives each decode's entry in `interlock_counts` Q9's count, as `missed`.
- **6.4** is unchanged: its watch reads each archive's `last_check` after the deploy, where NJ
  Transit's `held_back` is a good check, and does not repeat the read before a deploy.
- **What this order leaves for later**: the volume's second case, 4.10's limit.
- **The Decisions**: the opening paragraph's pointer; Q11's and Q21's Consequence cells amended in
  place, Q21's at its margin and at its wait, their Answer columns unchanged; the second ruling's
  record: point 1's pointer after "stands as posed", point 3's pointer, "What the read before a
  deploy does not see" now a pointer, the pointer in "The watches", and the pointers in its 4.10,
  5.1 and section 6 bullets; and this record.

**A fourth ruling, 2026-11-28, on `3264d44`: a hold belongs to its candidate, the read before a
deploy has a fourth condition, no usable body is a case in which neither decode can judge, the
runbook's Redeploy for NJ Transit is licensed by the monitor's line, and the verdict reads the
state; it is the last ruling on this design.** Claude ruled it on its look at `3264d44`, the commit
that recorded the third ruling, and Ben accepted it the same day. It is a fourth ruling of that day,
not an erratum, and the last ruling on this design. Its six points:

1. **A hold belongs to its candidate, and ends when the publisher no longer serves it.**
   `held_back_since` and `held_back_content` are also cleared by a `refused` check whose candidate's
   `content` is known and differs from `held_back_content`. **The reason:** the second ruling's own,
   that a changed publication is a new candidate. A check that cannot tell leaves them: `failed`,
   `deferred`, a `refused` check that reached no `content`, and a `refused` check of the same
   `content` (Q12 (a) on a later date is one). After it the state is `refused` with no hold: the
   read still does not pass, the runbook's wait for the trains no longer applies, and point 4 says
   when a Redeploy does. This revises the two fields' rule, which the third ruling's point 3
   confirmed as written, and settles the third ruling's reading "A hold on a publication NJ Transit
   has replaced".
2. **The read has a fourth condition: no mint hold.** `/healthz` names neither `njt-mint-quota` nor
   `njt-mint-allowance`. **The reason:** a cold start must mint (`backend/njt_auth.py:172-173`).
   Under the quota it cannot until Eastern midnight, so the deploy leaves NJ Transit dark where the
   running process is serving it. Under the allowance the process has already minted four times that
   day (`DAILY_MINT_ALLOWANCE`, 4 by default, `backend/njt_auth.py:219`) for a cause not yet known,
   and a new process could spend the account's remaining mints the same way. The pull request, or
   the record of point 4, records four values. This settles the third ruling's reading "A mint
   quota".
3. **No usable body is "neither can judge".** The interlock judges only on a trip-update body the
   trains poll decoded within `OBS_MAX_S` (600 s, `backend/cache.py:91`), the age at which the
   trains' own retained rows are dropped (a reading below). With no body, or an older one, neither
   decode can judge, and the bounded hold applies as written: held back for at most one timer period
   from `held_back_since`, then promoted. `interlock_counts` is then set, with `trip_updates`,
   `live` and `candidate` null, which is how a reader tells "no body" from "judged nothing". Step
   1's generation test gains both cases. This settles the third ruling's reading "No body to
   decode".
4. **The runbook's Redeploy for NJ Transit is licensed by the monitor's line.** **Superseded 2026-12-12 by ruling L (Ben's decision, Claude's fifth pass on PR #165): nothing licenses a Redeploy for NJ Transit's refresh; it is Ben's recorded decision (4.10's amendment of that date, 6.2's record of the fifth pass).** Not by `last_check`,
   and not by the operator's judgment alone. The licence is a FAIL on `production:njt-schedule`, in
   whichever words 4.6 gives it. **The reason:** that line shows three things no read of
   `static_archives.njt` can: the run's own download succeeded, the app's gate accepted it, and the
   trains decode clean against it. So a cold start would load a publication the trains are on. On
   that line the Redeploy goes ahead as the read's exception whatever `last_check` reads, `deferred`
   included. It goes ahead whether or not a hold is in force, the line being a later and independent
   judgment of the trains than the hold's. Point 2 still applies: under a mint hold it waits for
   Eastern midnight unless Ben decides otherwise, and the choice is recorded. Without that line
   there is no Redeploy for NJ Transit's refresh; for another archive the runbook stays as written.
   **Its record:** a Redeploy has no pull request, so the four values, the monitor's line and the
   choice go in the day-one record that opens that deploy's close-out branch, in the ledger. That is
   the house's practice since the Redeploy of 2026-11-28, whose first instance is `5df5707`, cited
   here by hash; this commit does not touch the ledger. This settles the third ruling's readings
   "The Redeploy", with point 1 for its wait, and "Where the Redeploy's record goes".
5. **The verdict reads the state too.** While a hold is in force (`held_back_since` not null), a
   difference between production and upstream WARNs whatever `last_check` reads, and the line prints
   `held_back_since` and `last_check`. The FAIL arms for a `refused` or `failed` last check apply
   only with no hold in force. **The reason:** the deploy read, the runbook and the verdict then say
   one thing. What needs a hand is still caught twice: `production:njt-schedule` FAILs once the
   trains are on a publication production lacks, and `production:healthz` FAILs on
   `static-refresh-failing` at three failures. 3.5, 6.5's witness and its mutations follow. This
   settles the third ruling's reading "3.5's verdict beside a hold".
6. **This is the last ruling on this design.** The third ruling's other readings are confirmed as
   written. Whatever else surfaced while this ruling was written in is not brought back as a
   decision unless it contradicts one of Ben's answers; it is recorded under one heading at the end
   of the Decisions, "Open at the build", each item with the step that must settle it and the test
   that would. Step 1's prompt takes that list as its first input.

**The fourth ruling's readings, made while writing it into the body and recorded so they are not
mistaken for its points.**

- **When `content` is known.** A candidate's `content` is a digest of each member's name, CRC-32 and
  size read from the zip's central directory (3.1), and on a 200 the worker compares it with the
  live generation's before anything is built and before the gates run (3.2; 4.1's
  `backend/static_shared.py` row): `unchanged` is a 200 whose `content` equals the live
  generation's, and only a changed body runs the gates. So each refusal of an archive whose central
  directory can be read comes after `content` is known: the always-gate's members and calendar, the
  decorative gate in replacing mode, Q12 (a), Q13, a builder that raises and a lenient loader's
  empty result (3.3). A refused check reaches no `content` only where the bytes' central directory
  cannot be read, which the always-gate refuses as "not a readable zip archive"
  (`backend/static_shared.py:315`, `:319-323`), as on the close-delimited cut (3.4's table) and on
  every strict prefix measured (3.3, 2.7). A CRC error raised as a gate reads a member comes after
  the central directory was read, so its `content` is known. By the same order, a held-back
  candidate served again with trailing bytes is a `refused` check of the same `content` (Q13), which
  leaves the hold, while the live publication served again with them reads `unchanged`, as Q13 as
  posed has it ("3.1's comparison is not misled by the bytes"). No gate is added. Whether a body
  followed by 65,536 or more bytes reaches a `content` is open at the build.
- **The fields' rule, where the body states it.** Point 1 is written wherever the body states the
  two fields' rule: 3.5's two rows and its bound "The publisher", limited to a refusal made once
  `content` is known, 4.5's two rows, 4.8's new tests, 6.1's build and its generation test, and
  4.10's wait, which a `refused` check of another `content` ends; 3.2's and 3.5's closing lines, the
  Status paragraph and the Decisions' opening pointer name it. 3.2's outcomes table states the
  fields only for `held_back`, which sets them, and is not changed for point 1. "Another `content`"
  is the body's short form of a `content` that is known and differs from `held_back_content`.
- **The bound's number and its reason.** The ruling names `OBS_MAX_S` (600 s, `backend/cache.py:91`)
  and gives as its reason "the age at which the trains' own retained rows are dropped". At `16d1c19`
  `OBS_MAX_S` is read only by the railroad position ladder (`backend/feeds/railroad.py:252-266`),
  and its comment calls it "THE RETENTION CAP'S NUMBER AND NOT ITS SEAM" (`backend/cache.py:79`),
  the cap being `FEED_RETENTION_MAX_S`, 600 s where its seam is unset (`:104`), past which one
  failed system's rows inside an aggregate envelope are dropped (3.1), while NJ Transit's own
  envelope is kept for as long as its polls fail (3.1; `backend/pollers.py:379-380`). So the reason
  is read as the number `OBS_MAX_S` shares with the cap, the age past which a failed system's
  retained trains are dropped (3.1) and past which the position ladder no longer draws a train from
  its own fix (`backend/cache.py:79-83`), and not as a claim that NJ Transit's own rows are dropped
  at 600 s; 4.3 says it so. The bound is `OBS_MAX_S` itself, as ruled, which stays 600 s where the
  contract tier compresses the cap to 20 s (`backend/cache.py:84-86`). The age is read from the
  trains poll's decode time, as point 3 has it, not from the feed's header, so a feed that serves a
  stopped body again is the stalled feed's limit, which stays out of scope (5.3).
- **The age and the decode time.** Point 3 bounds the body's age by `OBS_MAX_S` without naming the
  instant it is measured to. The age is read as the check's time less the time the trains poll
  decoded the body, so 4.3's kept body is kept with its decode time. Which instant "the check's
  time" names, and on which clock the decode time is stamped, is open at the build.
- **Where no usable body is written.** Point 3 is written where the body states what the interlock
  judges on or what `interlock_counts` holds: 3.2's `promoted` and `held_back` rows, its interlock
  paragraph, its margin and its closing line; 3.5's and 4.5's `interlock_counts` rows and 3.5's
  closing line; 4.3; 4.8's new tests; 5.1 item 27; and 6.1's build, its generation test, mutation 17
  and its watch, where a field with its three members null measures no margin. The hold's bound, one
  timer period from `held_back_since`, is unchanged, as point 3 has it, so 6.1's "holds while
  neither decode can judge, for at most one timer period, then promotes" and Q21's Consequence cell
  stand. Three members null is `trip_updates`, `live` and `candidate` each null in a field that is
  present; the field itself null still means the last check judged nothing.
- **"In whichever words 4.6 gives it."** The licence is the FAIL in today's words, "production's
  schedule is behind NJ Transit's publication: redeploy"
  (`backend/scripts/contract_monitor.py:3651`), until Step 2 builds 4.6's "the refresh did not take"
  (6.2), and again against a revision that publishes no refresh fields, where the FAIL keeps today's
  words (3.5). Step 5's line also FAILs with "the refresh did not take" (3.5's verdict, 6.5), and
  that FAIL is not the licence: the ruling names `production:njt-schedule`, and only that line
  decodes the trains against the run's download.
- **The three things the line shows.** 1.2's "When a monitor run can FAIL" sets out the six
  conditions under which `production:njt-schedule` FAILs, and its conditions 4 to 6 are the ruling's
  three: the run made its own decode against the schedule it downloaded, and that decode can judge
  (`backend/scripts/contract_monitor.py:3614-3628`); that decode is clean, fewer than one in four of
  its checked trips contradicting it (`:3633-3639`); and the app's gate did not refuse the download
  (`:3640-3647`), where the line otherwise WARNs "wait for one it accepts". The FAIL is at
  `:3648-3652`. The gate condition 6 reads is the app's cold-start gate, not Q12 (a)'s or Q13's,
  which are a refresh's only (3.3), so the FAIL says a cold start would promote that download. 4.10
  cites them, with production's decode behind (1.2's conditions 1 to 3) before them, since the line
  ends at a PASS or a WARN before it reaches the three where those do not hold, and 1.2 needs no
  change.
- **For another archive, "as written".** Read as the runbook at `3264d44`: a Redeploy for another
  archive's refresh that did not take is a deploy like any other under the read of
  `static_archives.njt`, as the third ruling's reading "The Redeploy" has it, now with four
  conditions. The ruling's "Its record" is NJ Transit's Redeploy's; where the record of another
  archive's Redeploy goes, which has no pull request either, is left open at the build, not
  invented.
- **The mint holds' end.** Point 4's "waits for Eastern midnight" is read as either hold's end: the
  base already says an allowance or quota hold lasts to the next Eastern midnight plus 60 s (3.4;
  5.1 item 25; `backend/njt_auth.py:1107-1112`, `:1164-1165`), and `backend/models.py:1293-1299`
  says the allowance's instance sends "no getToken POST until the next Eastern midnight". So the
  body's waits under a mint hold, 4.10's two, 5.1 item 36's two and section 6's watch's, are for
  that end, which 4.10 and item 36 name as the next Eastern midnight plus 60 s, and point 2's reason
  keeps the ruling's words. "Four times" is `DAILY_MINT_ALLOWANCE`, 4 by default
  (`backend/njt_auth.py:219`), and `/api/status`'s `njt_mint_allowance` carries a deployment's own
  figure. The fourth value is read from `/healthz`'s `degraded`. Point 2's reason agrees with the
  monitor's own notes, which say a redeploy does not fix either hold (2.8.9;
  `backend/scripts/contract_monitor.py:365-378`).
- **The verdict's arms.** The first FAIL arm's held-back exception is the first Decisions' (Q21),
  and the WARN's `held_back_since` the second ruling's; the marks follow the base. That exception
  now reads `held_back_since`, so the first arm, like the arms for a `refused` or `failed` last
  check, applies only with no hold in force: point 5's first sentence has a difference WARN while a
  hold is in force whatever `last_check` reads, and its second names only those two arms. The arm
  for a check overdue by more than one period is keyed on `last_checked_at`, not `last_check`, and
  point 5's second sentence does not name it, though its first reads on its face as covering it; it
  is left as written, 3.5's verdict, its closing line and 6.5's verdict line set it aside, and
  whether it FAILs while a hold is in force is open at the build. A hold is NJ Transit's alone
  (3.5), so the verdict for the other archives is unchanged, and 6.5's verdict line says the hold's
  conditions are NJ Transit's. Point 5's second catch is written with Q4's arm beside it:
  `production:healthz` WARNs rather than FAILs on the code in a run whose `njt-static` line refuses
  the same publication (Q4; 4.6), and that line FAILs the run
  (`backend/scripts/contract_monitor.py:2378-2379`), so what needs a hand is still caught; and with
  the count that raises the code, `consecutive_failures`, which the `refused` and `failed` checks
  under a hold count and only a good check resets (3.5's table), so that those checks and not the
  hold raise it, and the second ruling's "the hold raises no code" stands. 6.5's mutations 6 and 7
  still read true: a `held_back` last check always has `held_back_since` set, so with the hold's arm
  dropped its case FAILs, and the long hold's case is unchanged; mutation 8 differs from 6 in that
  its `held_back` case still WARNs.
- **Places beyond the ruling's list.** Beside the places the ruling names (3.5, 6.5's witness and
  mutations, and Step 1's generation test), each point is written where the body states its rule:
  3.5's "The words that say 'redeploy'" says the FAIL is the licence, as 5.1 item 28 does; 3.9's
  pointer to 4.10 names the fourth condition and the licence; 4.10's wait for the trains gives way
  to the line and ends at a `refused` check of another `content`; and section 6's watch gains the
  fourth condition, the wait for a mint hold's end and its reason. 3.3, 4.6 and 1.2 are unchanged:
  3.3's gates and their order are what the reading on `content` reads; 4.6's refused arm stays a
  WARN that says to wait, which point 4 keeps, and no sentence of 4.6 sends an NJ Transit state to a
  Redeploy; and 1.2 already sets out the line's conditions. The Decisions table is unchanged: Q4's
  cell says the hold FAILs no monitor line, which point 5 keeps; Q18's says nothing of the fields or
  the read; and Q21's says the read "passes only on a good one", which holds with four conditions,
  and gives the neither-can-judge hold as point 3 keeps it.
- **The pointers in the records.** Records stay records. The six readings of the third ruling that
  this ruling settles each gain, after their bold name, "settled by the fourth ruling's point" and
  its number, their text otherwise kept and only the line on which each first ran rewrapped. Where
  another record sentence stated a rule this ruling replaces as the rule in force, one short marked
  pointer names it: the third ruling's point 1, with its three conditions, three values and the
  fields a `refused` check left; the second ruling's reading "The two fields"; and the third
  ruling's readings "When it is set and when null", "A good state is not a good check" and "A cold
  start's promotion", the last two confirmed by point 6 and pointed to because each states the read
  of three conditions as the read. The second ruling's "Where 4.10's choice is recorded" stays true
  of a merge, and its "The added cases and mutations" records what that ruling added; neither is
  touched.
- **The marks.** As the third ruling's: a bold lead "Amended 2026-11-28 (fourth ruling, Q21)" or a
  parenthetical "(Amended 2026-11-28, fourth ruling, Q21)", Q21 for every point, since the fields,
  the interlock's body, the read, the runbook and the verdict's hold are all Q21's; and no question
  for the Status sentence, the Decisions' pointer, the six settled readings' pointers and the
  sentence under "Open at the build". Where a sentence an earlier ruling wrote is amended, its mark
  stays and the fourth ruling's sits beside the words it changes; where the text falls inside a
  paragraph that continues with older sentences, its mark is a parenthetical.
- **The record's place.** Here, after the third ruling's record at the end of the Decisions, in its
  form, with a pointer in the opening paragraph of these Decisions and a sentence in the Status
  paragraph, both marked, and "Open at the build" after it, the last heading of the file, as point 6
  puts it.
- **The added cases and mutations.** The ruling names Step 1's generation test's two cases for point
  3 and 6.5's witness and mutations for point 5; the rest follow from the points: 6.1's generation
  test, a `refused` check of another `content` clearing both fields (mutation 16), and one of the
  same `content`, as Q12 (a) on a later injected date, and one that reached no `content`, as a cut
  body, leaving them; its earlier cases that decode `njt_tu.pb` keeping it with a decode time within
  `OBS_MAX_S` of each check, so that the interlock judges on it; its two no-body cases, one with no
  body kept and one whose body was decoded more than `OBS_MAX_S` before the check (mutation 17),
  each held back, `interlock_counts` set with three members null, and promoted after one timer
  period; 6.1's mutations 16 and 17; 6.5's witness, the `refused` FAIL case read with no hold in
  force, a hold in force behind a `refused` check WARNing with `held_back_since` and `last_check`
  printed (mutation 8), and one behind a `failed` check; 6.5's mutation 8; and 4.8's list of new
  tests, which gains point 1's and point 3's cases.

**What the fourth ruling changed in the body, and where.** Each place, by section:

- **The Status paragraph**: a sentence names the fourth ruling, what it decided, and where it and
  "Open at the build" are recorded.
- **3.2**: the `promoted` and `held_back` rows record `interlock_counts` with three members null
  where no usable body was kept, and the `held_back` row names that case as one in which neither
  decode can judge; the interlock paragraph judges only on a body decoded within `OBS_MAX_S`, names
  that case, and gives the field's no-body shape; the margin's counts; the closing line.
- **3.3** is unchanged: its gates come after `content` is known, as the reading has it.
- **3.5**: the `held_back_since` and `held_back_content` rows end a hold at a `refused` check of
  another `content`; the `interlock_counts` row judges only on a body decoded within `OBS_MAX_S` and
  gives the no-body shape; the bound "The publisher", for a refusal made once `content` is known;
  the words that say "redeploy" name the FAIL as the licence; the verdict's FAIL arms apply only
  with no hold in force, a difference under a hold WARNs printing `held_back_since` and
  `last_check`, a Redeploy is its case on a FAIL on `production:njt-schedule`, the reason and the
  two catches with Q4's arm and the count that raises the code, and the overdue arm is set aside and
  left open; the closing line, with the overdue arm left open there too.
- **3.9**: the pointer to 4.10 reads `/healthz`, names the fourth condition, and names the licence
  of NJ Transit's Redeploy.
- **4.3**: the kept body kept with its decode time, and the interlock judging on it only within
  `OBS_MAX_S`.
- **4.5**: the `held_back_since` and `held_back_content` rows as in 3.5; the `interlock_counts` row
  as in 3.5.
- **4.6** is unchanged: its refused arm stays a WARN that says to wait, and no sentence in it sends
  an NJ Transit state to a Redeploy.
- **4.8**: the second ruling's cases read the new rule for the two fields; the fourth ruling's
  cases.
- **4.10**: the runbook's first sentence licenses NJ Transit's Redeploy by a FAIL on
  `production:njt-schedule`; the held-back case is the runbook's on that line, and the wait names no
  usable body, gives way to the line and ends at a `refused` check of another `content`; the read
  before any deploying merge reads `/healthz`, gains its fourth condition, the wait for a mint
  hold's end and four values; the reason gains a mint hold; the Redeploy's licence, what the line
  shows where production's decode is behind, its going ahead whatever `last_check` reads and under a
  hold, and its wait under a mint hold for that hold's end; its record's place, the day-one record,
  `5df5707` the first.
- **5.1**: items 27 (`interlock_counts` with three members null), 28 (the FAIL the licence) and 36
  (the read's fourth condition, the wait for a mint hold's end and four values; the Redeploy's
  licence, its wait for that end, and its record).
- **Section 6's introduction**: the watch reads `/healthz` with the state, the fourth condition, the
  wait for a mint hold's end and four values, and its reason, a cold start must mint.
- **6.1**: what it builds gives the fields' rule with a `refused` check of another `content`, the
  body the interlock judges on, and the field's no-body shape; the generation test's cases for point
  1, the decode time within `OBS_MAX_S` its earlier interlock cases keep, and its two no-body cases;
  mutations 16 and 17; the watch reads a field with three members null as no margin.
- **6.5**: the verdict's FAIL arms, for NJ Transit, with no hold in force, whether the overdue arm
  FAILs under a hold left open, and its WARN on an NJ Transit hold, printing `last_check`; the
  witness's `refused` case with no hold, its printout, and the cases behind a `refused` and a
  `failed` check; mutation 8.
- **The Decisions**: the opening paragraph's pointer; the table unchanged; the second ruling's
  reading "The two fields" and the third ruling's point 1 and its readings "A good state is not a
  good check", "A cold start's promotion" and "When it is set and when null" each gain a pointer;
  the six settled readings each gain "settled by the fourth ruling's point"; and this record, with
  "Open at the build" after it.

### Open at the build

**Amended 2026-12-10 (Step 2's rulings):** items 9, 10 and 11 are Step 2's, and Claude ruled them on 2026-12-10 (Eastern), each recorded under its item; two more rulings of the same day, the read's fifth condition and the alarm's line, are written into 4.10 and 4.6. Items 12 to 16 are settled or recorded and stand.

**Amended 2026-12-16 (correction round 2):** items 37 to 39 are the second outside review's findings on PR #168 at `027a787`, as Claude ruled them; items 22, 24 and 36 and 6.3's choice 17 carry the sentences they change, and Q24's gate in 3.7 the one item 38 changes, each marked with the date.

**Amended 2026-12-13 (Step 3's rulings):** items 17 to 31 are Step 3's, each the question the design left open for the page's stamp and reload, the test that settles it, and Claude's ruling of 2026-12-13 (Eastern), which `claude/release2-step3-page-stamp-reload` built. 3.7, 4.4 and 4.7 carry the sentences they change, each marked with the date.

This list is what surfaced while the rulings were written in and was not brought back as a decision,
as the fourth ruling's point 6 has it, each item with the step that must settle it and the test that
would; Step 1's prompt takes it as its first input (Amended 2026-11-28, fourth ruling).

1. **The timer's start.** Whether NJ Transit's 6 h timer runs from a check's start or from its end:
   3.2 and 4.2 give "every 6 hours" and "the timer", 3.9 starts the first from the cold start's
   assignment, and the third ruling's reading "The period" does not settle it. It decides how long
   `last_checked_at` can read older than 6 h while the next check is in flight, and so how long the
   read's third condition waits. Settled in: Step 1. The test:
   `backend/tests/test_static_generation.py`, an NJ Transit check whose download and build are held
   for a set time on an injected clock, asserting `next_check_at` against that check's start and
   against its end.
   **Ruled (Amended 2026-12-06, Step 1's rulings):** the timer runs from a check's END. After a timer check, `next_check_at` is its `last_checked_at` plus the period. A held-back check's next is its end plus the rung (3.2's timers paragraph).
2. **`last_checked_at`'s instant.** 3.5's table defines it as when the last check ended and 4.5's as
   when it ran, and 3.2's `unchanged` row records it without saying which; the third ruling's
   reading "The period", which the fourth ruling's point 6 confirms, reads 3.5's, so the instant is
   3.5's and only 4.5's words are left to match it. Settled in: Step 1, which writes 4.5's model.
   The test: `backend/tests/test_static_generation.py`, the same held check, asserting
   `last_checked_at` equal to the injected clock at the check's end.
   **Ruled (Amended 2026-12-06, Step 1's rulings):** `last_checked_at` is the instant the check ended, as 3.5 has it; 4.5's words are changed to match.
3. **The watch's step.** 6.1's Watch reads `last_checked_at` "advancing by Q2's period, 6 hours",
   but a held-back check retries on Q3's rungs, 10, 20 and 40 min and then every 60 (3.2's
   `held_back` row), and the validity trigger checks at once (3.2), so 6 h is the step only from one
   timer check to the next. Settled in: Step 1. The test: Step 1's watch, each read of
   `last_checked_at` set beside `last_check` and `last_check_trigger`, a shorter step read as a rung
   or a trigger; and the F07 witness, `docs/reviews/audit-2026-09-05/f07_static_never_refreshes.py`,
   its per-tick printout through E's hold.
   **Ruled (Amended 2026-12-06, Step 1's rulings):** 6.1's Watch gains one sentence: each read of `last_checked_at` is set beside `last_check` and `last_check_trigger`, and 6 h is the step only from one timer check to the next.
4. **The body's age: its instant, its clock and its bound.** The age is read as the check's time
   less the time the trains poll decoded the kept body (3.2's interlock paragraph; 4.3). Which
   instant "the check's time" is, the check's start or the moment the interlock takes the body after
   a download of up to 120 s (`DOWNLOAD_DEADLINE_S`, `backend/static_shared.py:523`) and a build,
   which clock the decode time is stamped on, and whether a body exactly 600 s old is within the
   bound, are not said. Settled in: Step 1. The test: `backend/tests/test_static_generation.py`, on
   an injected clock, a kept body 590 s old when the check starts and 610 s old when the interlock
   takes it after a build held 20 s, and bodies 599 s and 601 s old at the interlock, asserting the
   outcome and `interlock_counts` Step 1 names for each.
   **Ruled (Amended 2026-12-06, Step 1's rulings):** the body's age is taken at the moment the interlock takes the body, after the download and the build, not at the check's start. Its clock and its comparison at exactly 600 s are the ones the code already uses wherever a row's age is held against `OBS_MAX_S`, so a body is within the bound on the terms a row is: the wall clock (`time.time()`, the decode's `now` at `backend/feeds/njt.py:1068` and the interlock's own read; a row's clock is the feed header or `time.time()`, `backend/feeds/railroad.py:433`), and `<=` for within (`backend/feeds/railroad.py:248`, `:473`, `:475`), past being `>` (`:611`). A body 600 s old is within. So the body 590 s old at the check's start and 610 s old when the interlock takes it is past the bound, neither decode can judge, and `interlock_counts` is set with `trip_updates`, `live` and `candidate` null; the body 599 s old is judged, its two decodes' counts published; the body 601 s old is past, as the 610 s one.
5. **Which downloads reach no `content`.** By the reading "When `content` is known", a `refused`
   check reaches no `content` only where the bytes' central directory cannot be read, as for a cut
   body (3.4's table). Whether a body followed by 65,536 or more bytes is one depends on how Step
   1's digest, moved into `backend/static_shared.py` (6.1), finds the directory: `validate_archive`
   opens the staged file with `zipfile.ZipFile` (`backend/static_shared.py:315`) and refused such a
   download at that bound (3.3, 2.7); where it reaches none, such a candidate of another publication
   leaves a hold that point 1 would otherwise end. Settled in: Step 1. The test:
   `backend/tests/test_static_generation.py`, during a hold, a candidate of another publication
   followed by 65,536 trailing bytes, asserting `refused` and whether `held_back_since` and
   `held_back_content` were left or cleared, beside a cut body, which leaves both, and a
   gate-refused candidate of another `content`, which clears both.
   **Ruled (Amended 2026-12-06, Step 1's rulings):** a check reaches no `content` exactly when `zipfile` on the running interpreter cannot open the bytes. Step 0's digest returns None then, and it moves to `backend/static_shared.py` unchanged. Such a check is `refused` and leaves a hold as it was. A candidate `zipfile` opens has a `content`: with bytes after its end it is `refused` under Q13 with that `content` known, so it clears a hold on another `content` and leaves a hold on its own.
6. **The three fields off NJ Transit.** 3.5's and 4.5's rows say `held_back_since`,
   `held_back_content` and `interlock_counts` are always null on the other archives and the bus
   index, as the second and third rulings' readings "The two fields" and "The field on every
   archive's entry" have it (`backend/models.py:993-1017`), and no test the design names asserts it:
   6.1's tests are NJ Transit's, and 6.4's extension of the generation test names none of the three.
   Settled in: Step 4, which builds those archives' refreshes. The test:
   `backend/tests/test_static_generation.py` as 6.4 extends it to the five archives and the bus
   index, each entry read after a promotion, a refusal and an `unchanged` check, the three fields
   null.
7. **What the held-back WARN prints and says.** Point 5 has the line print `held_back_since` and
   `last_check`; whether it also prints `interlock_counts`, and `held_back_content` beside the run's
   `content`, and whether its reason, "the trains are not on this publication yet", stands where the
   last check is `refused`, `failed` or `deferred`, the run's publication perhaps not the held-back
   one, or in a run whose `production:njt-schedule` FAILs, which says the trains decode clean
   against the run's download (4.10), is not said (3.5's verdict; 6.5). `held_back_content` is what
   tells a hold on the run's publication from one on a publication NJ Transit has since replaced,
   which a `failed` or `deferred` check leaves in force. Settled in: Step 5. The test:
   `backend/tests/test_contract_monitor.py`, 6.5's case of a hold in force behind a `failed` check,
   its upstream `content` differing from `held_back_content`, asserting every field the line prints
   and the reason it gives, and the same case in a run whose `production:njt-schedule` FAILs.
8. **The overdue arm while a hold is in force.** 3.5's verdict also FAILs when production has not
   checked an archive for more than one of its periods, 6 h for NJ Transit (3.5; 6.5's verdict).
   Whether that arm, which reads `last_checked_at` and not `last_check`, FAILs while a hold is in
   force is open: point 5's second sentence names only the arms for a `refused` or `failed` last
   check, though its first, that a difference WARNs while a hold is in force whatever `last_check`
   reads, reads on its face as covering it; the second ruling's point 1, "A hold FAILs no line", and
   Q4's Consequence cell, "the hold FAILs no monitor line", bear on it; and a `refused` check that
   leaves a hold waits, outside the evidence, for the next timer tick (3.2's `refused` row), so the
   arm can be met while a hold is in force. Settled in: Step 5. The test:
   `backend/tests/test_contract_monitor.py`, a fake `/api/status` with `held_back_since` set and
   `last_checked_at` more than 6 h before the run's download, NJ Transit's upstream `content`
   differing, asserting the line's verdict.
9. **Which run's FAIL licenses the Redeploy.** Point 4 licenses NJ Transit's Redeploy by a FAIL on
   `production:njt-schedule`, and point 2 has it wait for Eastern midnight under a mint hold;
   scheduled runs are a median 11 h 5 min 56 s apart (1.2), so production can check, or promote,
   between the FAIL and the Redeploy. Whether only the latest run's FAIL licenses it, and whether a
   check production makes after that run's download voids it, is not said. Settled in: Step 2, which
   writes the README's runbook (6.2's build; 4.10). The test: a watch, the first NJ Transit Redeploy
   taken under the runbook, its day-one record naming the licensing run by number, databaseId and
   `created_at` beside the four values.
   **Ruled (Amended 2026-12-10, Step 2's rulings, ruling 1):** the newest scheduled run's FAIL on `production:njt-schedule` licenses it, and only while that FAIL still describes production. A check that production completes after that run's download and that reads `promoted` voids the licence, since the refresh took the publication; so does `/healthz` no longer naming `njt-schedule-behind`. The operator reads `static_archives.njt` and `/healthz` immediately before the Redeploy, and records the licensing run (its number, databaseId and `created_at`) beside the read's values (4.10). **Superseded 2026-12-12 by ruling L (Ben's decision, Claude's fifth pass on PR #165): the licence is withdrawn. Nothing licenses a Redeploy for NJ Transit's refresh; it is Ben's recorded decision, every time (the README's rule; 6.2's record of the fifth pass).**
10. **Where another archive's Redeploy is recorded.** Point 4's record, the day-one record that
    opens the deploy's close-out branch, is NJ Transit's Redeploy's. A Redeploy for another
    archive's refresh is a deploy under the read (the reading "For another archive, 'as written'"),
    whose four values and choice the runbook records in "that merge's pull request", which a
    Redeploy does not have, and no other place is named. Settled in: Step 2, which writes the
    runbook (6.2's build; 4.10). The test: a watch, the first Redeploy for another archive's refresh
    taken under the runbook, where its four values and choice were recorded read from its close-out
    branch.
    **Ruled (Amended 2026-12-10, Step 2's rulings, ruling 2):** where NJ Transit's is: a day-one record in the ledger that opens a docs-only close-out branch, with the read's values and the choice. "That merge's pull request" is a deploying merge's place only (4.10).
11. **The note on `njt-schedule-behind`.** 4.6 moves the monitor's note on the code,
    "production:njt-schedule says whether a redeploy fixes it"
    (`backend/scripts/contract_monitor.py:404-410`), with the FAIL's words, and has Step 2 widen it
    to name the witness that raised the code (Q8, Q9), but gives its clause on a redeploy no new
    words. Under point 4 that line's FAIL licenses NJ Transit's Redeploy, so the clause stays true
    as it stands, and whether the rewritten note keeps it is open. Settled in: Step 2, which builds
    4.6's words (6.2). The test: `backend/tests/test_contract_monitor.py`,
    `test_the_schedule_code_is_a_warn_on_the_health_line_with_its_note` (`:3464`), which pins the
    note's text.
    **Ruled (Amended 2026-12-10, Step 2's rulings, ruling 3):** the note names the witness that raised the code and keeps one clause on the cure, in 4.6's new words: `production:njt-schedule` says whether the refresh has taken the publication, and its FAIL is what licenses a Redeploy. It no longer says a redeploy is what loads the schedule. The test named above pins the text.
12. **Where `zipfile` stops looking for the end record (Amended 2026-12-06, Claude's pass at
    `2339e1e`).** 2.7's bound, an archive followed by 65,535 bytes accepted and by 65,536 refused,
    is the newer `zipfile`'s: CPython 3.12.3 searches the final (1 << 16) + 22 = 65,558 bytes, so
    there 65,536 are accepted and 65,537 refused, where 3.12.13 and 3.14.3 search the final 65,557.
    Step 0 read the three bodies on six interpreters (3.9.6, 3.11.15 and 3.12.3 accept 65,536;
    3.12.13, 3.13.13 and 3.14.3 refuse it; all accept 65,535 and refuse 65,537). Production's patch
    release is unrecorded: `nixpacks.toml` pins `NIXPACKS_PYTHON_VERSION = "3.12"` and no more,
    while the monitor's runner set up CPython 3.12.16 for run 495 (its `actions/setup-python`
    step). Point 5's candidate followed by 65,536 trailing bytes sits on the bound itself. Settled
    in: Step 1, which must not pin the exact bound and records production's interpreter version.
    The test: `backend/tests/test_static_generation.py`, the archive followed by 65,535, 65,536
    and 65,537 bytes, each refresh's outcome asserted to agree with whether `zipfile` on the
    running interpreter opens the bytes, as Step 0's
    `test_near_zipfiles_bound_the_line_agrees_with_zipfiles_own_verdict` does for the monitor;
    and production's `sys.version` in Step 1's record.
    **Ruled (Amended 2026-12-06, Step 1's rulings):** no test pins the bound. At 65,535, 65,536 and 65,537 trailing bytes each refresh's outcome is asserted to agree with `zipfile`'s own verdict on the running interpreter. `/api/status` gains one field, the interpreter's version, so the day-one read records production's (3.5).
    **Answered (Amended 2026-12-09, `claude/release2-step1-close-out`):** production runs CPython 3.12.7. Day one's `python_version`, Claude's read at 14:38 UTC (09:38 Eastern) on 2026-12-09, was `3.12.7 (main, Oct  1 2024, 02:05:46) [GCC 13.3.0]`, beside CI's 3.12.16 (what `actions/setup-python` resolves "3.12" to: the backend job on `46c26cd` and the monitor's runs 495, 496 and 498 to 501; run 497 set up none), the Step 1 session's 3.12.13 and Claude's gate at 3.12.3, the interpreter this close-out's gates ran on as well. Which window 3.12.7's `zipfile` searches is not measured here; no test pins the bound, so none depends on it.
13. **Bytes before the archive's start (Amended 2026-12-06, Step 1's rulings, from Step 0's second review, F2).** In a refresh, a candidate whose first member does not start at byte 0 is `refused`, "bytes before the archive's start", its `content` known; a cold start promotes it as today. Judged with the cold start's gates, after `unchanged` is ruled out. HOW IT IS DETECTED: `zipfile` reads each member's local-header offset from the central directory and adds to it the count of bytes it found in front of the archive (the end record's position less the directory's size and recorded offset), so the smallest `ZipInfo.header_offset` over the central directory is where the first member starts in the bytes as received; anything but 0 is refused. Settled in: Step 1. The test: `backend/tests/test_static_generation.py`, the fixture with bytes put in front, refused in a refresh with the live generation the same object and 0 getToken POSTs, and promoted at a cold start.
14. **A member named twice (Amended 2026-12-06, Step 1's rulings, from Step 0's second review, F3).** In a refresh, a candidate whose central directory names a member twice is `refused`, "a member name appears twice", its `content` known; a cold start promotes it as today. Judged with the cold start's gates, after `unchanged` is ruled out. The digest keeps its recipe: it takes every entry, repeated names included (3.1). Detected by counting the names of `zipfile`'s `infolist()`, which keeps every entry of the central directory where `namelist()`'s lookup keeps the last. Settled in: Step 1. The test: the same file, an archive whose `stops.txt` appears twice, refused in a refresh with the live generation the same object and 0 getToken POSTs, and promoted at a cold start. **Amended 2026-12-07 (Claude's pass on PR #163, change 5): what 3.12.3 does.** On Claude's gate, CPython 3.12.3 on Linux, the test as first built failed: its archive wrote `stops.txt` twice from one `ZipInfo`, so both central-directory entries pointed at one local header, and 3.12.3's `zipfile` refuses to read that member ("Overlapped entries: 'stops.txt' (possible zip bomb)"), so the always-gate refused it before this rule. The test now builds the repeated name as two whole entries, each with its own local header and data, which 3.12.3 reads (measured on this branch with 3.12.3 and 3.12.13): a cold start promotes it and a refresh refuses it as "a member name appears twice" on every interpreter. The shared-header shape is kept as a case of its own whose expectations follow `zipfile`'s own verdict on the running interpreter: where it reads, this rule; where it does not, the always-gate's refusal naming `stops.txt`, and no cold start.
15. **A trip with no call counts (Amended 2026-12-07, Claude's confirmation of PR #163 at `f8d70e4`, the pass's F3, accepted as built).** For Q12 (a), a day counts where a service some trips.txt row references runs, whether or not stop_times.txt gives that trip a call, so one trips.txt row with no calls under a service otherwise unused makes its days count. The gate runs before the build, and would have to read stop_times.txt to say otherwise, and the trains post their own calls in real time. In NJ Transit's public `rail_data.zip` (Claude's read) all 3,385 trips have a call.
16. **No readable `service_id` (Amended 2026-12-07, Claude's confirmation of PR #163 at `f8d70e4`, the pass's F4, accepted as built).** A trips.txt whose `service_id` column cannot be read gives a generation an empty calendar: its `service_from` reads null, and Q12 (a) refuses nothing for that generation. On the candidate side the same leaves a candidate that runs no day, which is refused wherever the live generation runs today, the safe side, so only a cold start can bring such a generation in. In NJ Transit's public `rail_data.zip` (Claude's read) all 3,385 trips carry a `service_id`, 25 in all, each with rows in `calendar_dates.txt`.

17. **The stamp.** 3.7 and 4.4 say "a prefix of each generation's `content`" and do not say how long a prefix, in which case, or which function makes it; AirTrain has no generation, and 4.4 names "the committed file's sha256" without saying of which bytes. Settled in: Step 3. The test: `backend/tests/test_static_stamp.py`, the stamp of the committed publication's `content` and of the committed AirTrain file's sha256, each a literal, and every non-digest refused.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** the first 16 hexadecimal digits of a generation's `content`, lowercase. For AirTrain, the first 16 of the sha256 of `data/airtrain_jfk.json`'s bytes as the process read them at startup. One pure function in `backend/static_shared.py` makes a stamp (`stamp`), and nothing else slices a digest. Built: `static_shared.stamp` raises on anything that does not begin with 16 hexadecimal digits, so a generation whose `content` cannot be read has no stamp (item 30); the ETag's body half is the same function's stamp of the body's sha256; `airtrain_static.read_airtrain` reads the file's bytes once and hands back the payload and their sha256 together.
18. **The header and the body field.** 3.7 puts the stamp "in a response header" on the static endpoints and "a body field" on the envelopes and boards, and names neither, nor the vocabulary of archive names, nor whether `AlertFeed` keys its stamps by alert system or by archive. Settled in: Step 3. The test: the twelve endpoints' headers pinned in one test, and the envelope field-set locks in `backend/tests/test_models.py`.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** static endpoints answer with `X-Static-Generations`, whose value is `archive=stamp` pairs joined by a comma and a space, in a fixed order per endpoint. Live envelopes carry `static_generations`, a map of archive to stamp, optional with a null default. The archive names are `static_archives`' keys, plus `airtrain`. `AlertFeed` uses the same keys, not alert-system names, so there is one vocabulary and the page maps an alert system to its archive. Built: a null `static_generations` is left off the wire (the convention `identity` keeps on NJ Transit's rows), so the served golden `q10_first_poll_boards.json`, whose NJ Transit board has no decoded rows behind it, does not move; the page reads an absent field and a null one alike (6.3's choices).
19. **`g`.** 3.7 and 4.4 give the stamped URL "`?g=<stamp>`" and the answer to "a stamped request naming a generation the process no longer holds", and leave open how an endpoint built from two generations forms its `g`, what a malformed one gets, and whether a `g` is ever echoed. Settled in: Step 3. The test: `test_each_g_is_answered_with_the_live_generation_under_its_cache_rule`, the live `g`, one no longer held, and malformed ones (wrong length, upper case, not hexadecimal, empty, repeated), each with its Cache-Control.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** `g` is the endpoint's stamps in the header's order, joined by a hyphen. A `g` equal to the live generation's is served as today, `public, max-age=3600`. Any other value, malformed ones included, is answered with the live generation under `no-cache`, its stamp in the header (Amended 2026-12-14, item 32: on `/api/njt-stops` and `/api/njt-routes`, but the `g` of the generation the rows were decoded under, while that is not the live generation, which is answered with that generation under `no-cache`, its own stamp and `ETag`). `g` is never reflected into a header or a body.
20. **The bare URL.** 3.7 serves the bare URL `no-cache` "with an ETag that covers the body as well as the publication", and does not say how the ETag is formed, how `If-None-Match` is compared, what a 304 carries, how often the body is made, or what the app's compression does to the validator. Settled in: Step 3. The test: a 200 then a bodiless 304, with and without gzip, with a `W/` validator and with a list; two builds of one archive whose bodies differ; one build per generation.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** `Cache-Control: no-cache` and a strong `ETag` made of the stamp and the first 16 hexadecimal digits of the sha256 of the body bytes as sent before compression. `If-None-Match` is compared weakly (a `W/` prefix and a list are both accepted), and a match answers 304 with no body and the same `ETag`, `Cache-Control` and stamp header. The body bytes and the `ETag` are made once per generation per endpoint, not once per request. The stamped URL carries the same `ETag`. **Measured** through the real ASGI app with `Accept-Encoding: gzip` (`test_gzip_leaves_the_strong_validator_as_it_is`): Starlette's `GZipMiddleware` compresses the 200's body, adds `Vary: Accept-Encoding` and leaves the strong `ETag` exactly as the route set it, neither weakened nor removed; a 304, having no body, is not compressed. What Railway's edge does to the validator is day one's measurement (6.3's watch).
21. **States other than `ready`.** 3.7 and 4.4 describe the stamped answer of a ready endpoint and say nothing of a loading, failed or not-configured one. Settled in: Step 3. The test: `test_a_load_that_is_not_ready_is_unstamped_and_unvalidated`, `test_loading_is_still_a_503`.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** they do not change. Loading is still a 503. A failed or not-configured load is still `[]` under `no-cache`, with no stamp and no validator.
22. **What each envelope's stamp is.** 3.7 says an envelope's stamp is "the generation its rows were decoded under", and Q24 that `AlertFeed` carries "the stamp of the generation the server holds"; where the stamp is read from, and what an envelope with no decoded rows names, are open. Settled in: Step 3. The test: a swap held at the trains poll's await (`test_a_swap_held_at_the_trains_polls_await_pairs_no_rows_with_the_others_stamp`), `AlertFeed` across a swap.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** `NjtFeed` and `NjtStationArrivals` carry the stamp of the generation their rows were decoded under (`app.state.njt_rows_generation`), written in the same block as the rows with no await between, and null when no decoded rows are held. `AlertFeed` carries the stamp of the generation the server holds when it answers, and null when it holds none (Amended 2026-12-14, item 36: of the generation the server held when that system's alerts were last fetched successfully, and left off where no such fetch has landed or none was held at it; the generation held as it answers relabels alerts fetched before a swap. Amended 2026-12-16, item 37: of the generation held when that system's own response arrived, read in the step that received it; item 38: a stamped table joins no `AlertFeed` that names none). Built: each handler reads the rows and `njt_rows_generation` in one synchronous block, which the trains poll writes together; a stamp that cannot be made is null (item 30).
23. **The stale answer.** 3.7 has "the server answers a stamp other than its rows' generation as stale rather than joining the id", and names neither the status, nor its headers, nor the order of the board's checks, nor what a request with no `g` gets. Settled in: Step 3. The test: `test_the_board_answers_g`, `test_an_id_the_new_table_gave_another_station_is_stale_never_that_stations_board`, `test_an_id_gone_from_the_new_table`, `test_the_never_filled_503_comes_before_g`.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** `/api/njt-arrivals/{stop_id}?g=` with a `g` other than its rows' stamp answers HTTP 409, `Cache-Control: no-store`, `X-Static-Generations` naming the rows' generation, and a fixed detail sentence with no upstream text. Order of the checks: the never-filled 503 first, then `g`, then the 404 for an id the rows' generation lacks. A request with no `g` is answered exactly as today, so a tab still running the page from before the deploy behaves as it does on `main`. Built: where no decoded rows are held (a never-decoded board, the 200 that carries only its never-decoded block) there is no generation for a `g` to be stale against, and the board answers as on `main` (6.3's choices).
24. **The page's stamps are per loader.** 4.7 has the page compare "the stamp of the page's tables" to an envelope's, and the page has eleven loaders, two to an archive, whose answers land apart. Settled in: Step 3. The test: `frontend/helpers.test.js`, the stamp comparison and a join that reads two tables.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** each table takes the stamp its own response named in the header, never the stamp the URL asked for. A join that reads two tables (the glide reads stops and routes) needs both to equal the envelope's (Amended 2026-12-14, item 33: the envelope that supplied the row, whose stamp moves only where its rows are applied; a board's envelope and a 409 move the reload trigger and nothing else. Amended 2026-12-16, item 39: the envelope that supplied the id; a board's envelope governs the board's own rows and nothing else, and a route id a station's own entry supplies is joined under its stations table's stamp, never an envelope's).
25. **What starts a reload.** 3.7 says a poll's stamp that differs from the tables' starts one, and Q24 that `AlertFeed` carries one too; whether an arrivals envelope or a 409 starts one, whether `AlertFeed`'s does, and what a loader still booting does, are open. Settled in: Step 3. The test: `frontend/helpers.test.js`, ruling 25's rows.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** a vehicle envelope's stamp, an arrivals envelope's stamp or a 409's stamp that differs from a loaded table's, and a table with no stamp where the envelope names one. `AlertFeed`'s stamp gates the alerts join and starts no reload, so tables and rows change together (3.7). A loader that has not yet taken its first answer is not behind: its boot retry is the request in flight. An archive whose envelope names no stamp is unchanged, and its joins are made as today.
26. **One request per loader per envelope stamp.** Nothing bounds how often a loader whose tables differ from the envelope's asks again, and a page that boots between a swap and the next decode holds newer tables than the rows. Settled in: Step 3. The test: `frontend/helpers.test.js`, ruling 26's rows, and the A06 witness's second page while the rows trail its tables.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** a refetch in flight is not started twice. An answer whose stamp is not the one asked for is the server's word on what it holds: the tables take it if it differs from theirs, and that envelope stamp is not asked for again (Amended 2026-12-14, item 34: while the mismatch it was asked under lasts; once the tables and the live stamps agree, the memory is cleared). A failed refetch retries on `retryUntil`'s own backoff and is abandoned when the envelope's stamp moves on. Why: a page that boots between a swap and the next decode holds newer tables than the rows, and without this rule it would refetch on every 15 s poll for as long as the trains poll stayed down.
27. **Build, then swap.** 4.7 says a system's entries are "replaced as a set" and each line group "cleared before the new payload draws", and not in which order, nor what an empty or unusable answer does. Settled in: Step 3. The test: `tests/e2e/reload.spec.js` R1 for each system, R2j (an empty answer) and R2k (a table that cannot be built).
    **Ruled (Amended 2026-12-13, Step 3's rulings):** the new set (markers, registry entries, coordinates, route tables, lines, arrivals URLs) is built from a usable payload before the old set is removed, and the removal and the draw are one synchronous block, so no frame shows an empty layer (Amended 2026-12-14, item 35: the table's stamp is set inside that block's transaction, before any render the swap causes, and undone with it). An empty or unusable answer replaces nothing.
28. **A rider's open board.** 4.7 replaces the registry and rebuilds each arrivals URL, and says nothing of the popup or the panel station a rider has open, nor of focus. Settled in: Step 3. The test: `frontend/helpers.test.js`, the same-station rule; `tests/e2e/reload.spec.js` R2a to R2g.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** two entries are the same station when the system matches and either the id and the served name both match, or exactly one station in each table has that served name. An open popup and the panel's open station move to the same station's new entry (its new id and arrivals URL), the last body stays on screen until the new answer lands, and focus stays where it was. Where the new table has no such station, the board closes by the path the rider's own close takes, focus landing where that path puts it. A 409 is never printed: the board keeps its prior state and asks again on its ordinary cadence. The panel's result rows are rebuilt at a reload even under focus, because a row kept from the old table can name one station and open another, and focus on a row moves to the same station's new row, or to the search box where there is none. Why not the id alone: in 2026-11-03's renumbering 101 of 172 ids named another station, so an id carried across tables is the incident.
29. **Nothing is said (Q7, made testable).** Q7 rules the reload silent, "no words on any surface", and nothing measures it. Settled in: Step 3. The test: `tests/e2e/reload.spec.js`, every write to `#stations-announce`, `#page-announce` and `#stations-status` counted across each swap, and R2h's alerts.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** a reload alone changes the text of neither `#stations-announce` nor `#page-announce`, and adds no word to the status line, the banner or the feed strip. `#stations-status` changes only where the count or overflow line for the rider's current query differs under the new table. Alerts that leave a board while the stamps differ and return when they agree are not spoken again.
30. **A fault in the stamp costs no rider anything.** What an endpoint does when its stamp, its ETag or its body cannot be made, and what the page does when a reload throws, are not said. Settled in: Step 3. The test: `test_a_generation_with_no_readable_content_is_served_unstamped`, `test_a_fault_making_the_stamp_or_the_body_is_a_200_unstamped`; `tests/e2e/reload.spec.js` R2k.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** if making a stamp, an `ETag` or the serialized body raises, the endpoint answers its body as today's failed arm would, under `no-cache` with no stamp and no validator, never a 500, and the fault is logged at ERROR once per generation. On the page, a reload that throws anywhere leaves the old tables standing whole. Built: the body is the one the route returned before Step 3, through FastAPI's own response path, under the failed arm's headers (6.3's choices); on the page every new object is built off the map before the swap, and each step of the swap records its undo.
31. **A06's row after this step.** 6.3 has the A06 witness "rewritten to pin the repair", and the page's repair at this step is pinned for one archive of six. Settled in: Step 3. The test: `docs/reviews/audit-2026-10-12/a06_frontend_static_once.mjs`, its DISPOSITION, and the harness's tally.
    **Ruled (Amended 2026-12-13, Step 3's rulings):** the rewritten frontend witness prints `DISPOSITION: PARTLY`, as F07's did after Step 1: the page's repair is pinned for NJ Transit, the one generation a server names and swaps at this step, and the other nine loaders are printed as "no stamp named, unchanged by rule" until Step 4 (Amended 2026-12-14, Claude's pass on PR #168: "ten" corrected to "nine"; NJ Transit has two of the eleven loaders). The 2026-10-12 tally becomes `13 passed: 5 VERIFIED, 1 PARTLY, 0 REFUTED, 7 FIXED`. The 2026-09-05 tally does not move. Built: NJ Transit has two of the eleven loaders, so the others are nine, and the witness prints nine.

**Amended 2026-12-14 (Claude's pass on PR #168, correction round 1):** items 32 to 36 are Step 3's too, ruled by Claude on 2026-12-14 (Eastern) on `5b51769`, from the review round's F1 and four defects an outside review of that tip found, which Claude reproduced or confirmed by reading. Each amends the earlier item named in it, at the sentence it changes, and `claude/release2-step3-page-stamp-reload` built them (6.3's record, "Correction round 1").

32. **A `g` naming the rows' generation (Amended 2026-12-14, Claude's pass on PR #168, from the review round's F1).** A page whose NJ Transit tables are newer than the rows, loaded between a swap and the next decode or after a promotion under Q21's bound while the trains poll decoded nothing usable, was answered 409 on every board for as long as the rows trailed, and a board opened fresh showed its loading line, where `main` shows that board. F1 is a gap in rulings 19, 26 and 28 as written, not a defect in the build: 3.7 answers with the live generation a stamped request "naming a generation the process no longer holds", and the process still holds the generation its rows were decoded under. Settled in: Step 3. The test: `test_the_rows_g_is_the_rows_generation_while_the_rows_trail`, `test_one_stamp_held_twice_is_the_live_ones` and `test_alternating_requests_make_two_bodies_per_endpoint` in `backend/tests/test_static_stamp.py`; the contract API's `test_njt_rows_generation_is_answered_for_its_own_g_while_the_rows_trail`; `tests/e2e/reload.spec.js` R2r.
    **Ruled (Amended 2026-12-14, Claude's pass on PR #168; the review round's option (b)):** on `/api/njt-stops` and `/api/njt-routes`: no `g`, the live generation, `no-cache`, its validator, unchanged; a `g` equal to the live generation's, the live generation, `public, max-age=3600`, unchanged; a `g` equal to the stamp of the generation the rows were decoded under (`app.state.njt_rows_generation`), where that is not the live generation, that generation's tables, its own stamp in the header, its own `ETag`, under `no-cache`, so that only the live generation's stamped URL keeps the hour; any other `g`, the live generation under `no-cache`, unchanged, which is also what the old generation's `g` gets once the rows have moved on. Where the two generations carry one stamp, the request is the live one's. The body and `ETag` are still made once per generation per endpoint with both in play: alternating requests remake neither, and an answer made for a generation no longer held is dropped. `/api/airtrain` and the arrivals board do not change; Step 4 rules this for endpoints built from two archives. Amends item 19. The page needs no change of its own: Claude ran the unmodified page against a mock that answers this way, its tables on A after one request per loader and both surfaces showing the board. Built: `cache.serve_stamped_static` takes the rows' generation and answers its `g` (`_rows_answer`), a fault making its answer serving the live one, as any other `g` is.
33. **A vehicle row is joined under its own envelope's stamp (Amended 2026-12-14, Claude's pass on PR #168, from the outside review).** One shared `liveStamps` was both the reload trigger and the stamp every vehicle-row join read, so a board's 409 naming a newer stamp moved the joins of trains still on screen from the older rows. Where B exchanges stop ids 12 and 112 and train 6633 dwells at 12, Hoboken, under A, a rider opening New York Penn's board before the next trains poll reloaded the tables to B and left the train's popup drawing "Also here: Newark Penn Station", its press asking `/api/njt-arrivals/12?g=B`; the glide and the route names took the same join. `main` is right in that window. Settled in: Step 3. The test: `tests/e2e/reload.spec.js` R2s, the board forced first, from the 409 until the next trains poll and then with that poll failing; `frontend/helpers.test.js`, item 33; the A06 witness's two counts.
    **Ruled (Amended 2026-12-14, Claude's pass on PR #168):** a vehicle row is joined to a table only under the stamp of the vehicle envelope that supplied that row. That stamp moves only when a vehicle envelope's rows are applied, in the same block as the rows. A board's envelope and a 409 move the reload trigger and nothing else. A row kept through a failed poll keeps its stamp. A drawn link carries the stamp of the stations table its key came from, and it opens only while that table still holds that stamp. This holds for every family, as 4.7 is built for every archive. Amends item 24. Built: `rowsStamps` beside `liveStamps` in `frontend/helpers.js`, kept per source (`noteRowsStamps`) and moved by `map.js`'s `applyRows` with the rows; the link's `data-table-stamp`, its table's stamp for its key's archive.
34. **The asked memory ends when the stamps agree (Amended 2026-12-14, Claude's pass on PR #168, from the outside review).** Item 26 kept a stamp asked for and answered with another as asked for the life of the page: tables B and rows A, the page asks for A and is answered B; the rows move to B and all agree; the server is restored to exactly A, and the page keeps B, asks nothing over three polls, and a board opened then stays on its loading line, while a fresh tab works. Item 32 changes that path's first step, but the memory is wrong for any ask answered with another stamp. Settled in: Step 3. The test: `frontend/helpers.test.js`, item 34; `tests/e2e/reload.spec.js` R2t.
    **Ruled (Amended 2026-12-14, Claude's pass on PR #168):** an envelope stamp is not asked for again while the mismatch it was asked under lasts. Once the tables and the live stamps agree, the memory is cleared. Amends item 26. Built: `staticLoaderDecision` answers `forget` where they agree, and `reloadStaticIfBehind` clears `askedFor` on it.
35. **The table's stamp is part of the swap (Amended 2026-12-14, Claude's pass on PR #168, from the outside review).** `takeStaticTable` ran `build().commit()` and assigned the table's stamps after it, so the commit's own renders (`afterStationsReplaced`, `stationsReplaced`) saw the new registry under the old stamp: with B exchanging 109 and 112, an alert on stop 109 and the new board held, the panel on Newark Penn showed "New York Penn Station platforms closed" until the board landed, and `panelAlertsAnnounced` was taken from that join. Settled in: Step 3. The test: `tests/e2e/reload.spec.js` R2u.
    **Ruled (Amended 2026-12-14, Claude's pass on PR #168):** a table's stamp is set inside the swap's transaction, before any render the swap causes, and undone with it. `staticReloading` still reads a first load as a first load. Amends item 27. Built: `takeStaticTable` sets the stamp before the commit and restores it with the tables when the commit throws; while a swap commits, `staticReloading` reads whether the table was loaded before it.
36. **AlertFeed's stamp is the fetch's, not the answer's (Amended 2026-12-14, Claude's pass on PR #168, from the outside review).** `/api/alerts` named the generation held as it answered, so alerts fetched before a swap, and alerts kept through failed polls, were relabelled with the new stamp and joined to the new tables: where a swap renumbers stops, an open tab showed one station's closure on another for as long as the kept alerts lived, which `main`'s open tab does not. That is the misleading join Q24 was decided to prevent, and the fault is item 22 as written. Settled in: Step 3. The test: `test_alerts_name_the_generation_held_at_their_last_successful_fetch` and `test_alerts_name_no_stamp_before_a_fetch_or_where_none_was_held` in `backend/tests/test_static_stamp.py`; the A06 witness's probe.
    **Ruled (Amended 2026-12-14, Claude's pass on PR #168):** for an alert system whose stations come from a stamped archive (NJ Transit alone until Step 4), `static_generations` names the stamp of the generation the server held when that system's alerts were last fetched successfully (Amended 2026-12-16, item 37: when that system's own response arrived, in the poll that last decoded it, read in the step that received it, before any other feed is awaited). A failed poll, a retained system and the retention cap leave it as it was (Amended 2026-12-16, item 37: an undecodable response too, whatever was read at its arrival). It is left off where no such fetch has landed or none was held at it. The wire shape and the page's gate do not change (Amended 2026-12-16, item 38: the page's gate changes; a stamped table joins no `AlertFeed` that names none). Amends item 22. Built: `pollers._note_alert_generations`, in the block that writes a successful poll's alerts, for each system that decoded this poll; `/api/alerts` names what it recorded.
37. **AlertFeed's stamp is taken where that system's response arrives (Amended 2026-12-16, the second outside review on PR #168, reproduced by Claude on `027a787`).** `_note_alert_generations` read the generation after `fetch_service_alerts`' gather, and the gather waits for every feed, each for up to `ALERT_FEED_DEADLINE_S`, 20 s. With the real fetch and the real poll: NJ Transit's alerts arrive while A is held (an alert on stop 105); B is promoted while the ferry's feed is still pending; the ferry's feed lands. `/api/alerts` then named `b2b2b2b2b2b2b2b2` over that alert, all six systems ok, and the page's gate passed it to B's tables. Choice 17 called that the generation held when the fetch landed; it was the generation held when the slowest feed landed. Settled in: Step 3. The test: `test_alerts_name_the_generation_held_when_njts_own_response_arrived`, `test_alerts_name_the_generation_held_when_a_held_njt_response_arrives` and `test_an_undecodable_njt_response_leaves_the_stamp_as_it_was` in `backend/tests/test_static_stamp.py`, each through the real fetch and the real poll; item 36's two tests, through them too since this round, their expectations kept.
    **Ruled (Amended 2026-12-16, correction round 2):** for an alert system whose stations come from a stamped archive, `static_generations` names the generation the server held when that system's own response arrived, in the poll that last decoded it. It is read in the same step that receives the response, with no await between, before any other feed is awaited, and not where the poll's results are written. A system that fails the poll, an undecodable response included, leaves the stamp as it was, whatever was read at its arrival. Everything else in item 36 stands. Amends item 36 and choice 17. Built: `fetch_service_alerts(client, *, stamp_readers=...)` (`backend/feeds/alerts.py`) calls each system's reader in the step its own response returns, and returns the readings of the systems that decoded in `AlertsFetch.stamps`; the poller hands it NJ Transit's reader (`pollers._alert_stamp_readers`), so the feeds module reads no app state, and writes what came back (`_note_alert_generations`). Choice 24.
38. **A stamped table joins only alerts whose feed names its stamp (Amended 2026-12-16, the second outside review on PR #168, reproduced by Claude on `027a787`).** On the server: the first alerts poll lands while no NJ Transit generation is held (`main.py` starts the alerts poll with the app, so on a cold start it can land before the schedule has loaded), and no stamp is taken; ten NJ Transit alert polls fail and keep the alert, `retained`, still with none; B is promoted; `/api/alerts` still names none. On the page: `stationAlertsJoin` joined an `AlertFeed` that names no stamp to any table, "as before Step 3", and with B trading ids 109 and 112 the panel on Newark Penn showed "New York Penn Station platforms closed". Settled in: Step 3. The test: `frontend/helpers.test.js`, item 38's five cases; `tests/e2e/reload.spec.js` R2v, watched through the swap; `test_a_cold_starts_alerts_name_no_stamp_through_retention_and_a_promotion`, the server's half pinned as built.
    **Ruled (Amended 2026-12-16, correction round 2):** where the page's stations table for a system's archive holds a stamp, that system's alerts are joined to its stations only while `AlertFeed` names the same stamp for that archive. An `AlertFeed` that names none is joined only to a table that names none, as before Step 3. The banner is not a join and does not change. The server's half stays as built: the stamp is left off where no response has arrived under a held generation. Amends item 22 and Q24's gate. What it costs (6.3's Known gaps): after a cold start, NJ Transit's alerts stay off its stations until the server's first NJ Transit alerts response that arrives with the schedule loaded (normally the second alerts poll) and the page's next alerts poll after it, and longer while NJ Transit's alerts feed is failing. Built: `stationAlertsJoin` (`frontend/helpers.js`) compares the stations table's stamp with `AlertFeed`'s by `sameStamp`, neither named agreeing. The sweep (6.3's record) ruled the join's other two suppliers under this item: a board's row route ids are folded into a station's alert match only while `AlertFeed` names the board's own envelope's stamp (`alertsBoard`), which fixes the Known gap of the kept board's route ids; and a vehicle row's route id joins `AlertFeed`'s route alerts only while `AlertFeed` names the stamp of the envelope that supplied the row (`routeAlertsJoin`, with item 33).
39. **An id a static table supplies is joined under that table's stamp (Amended 2026-12-16, the second outside review on PR #168, reproduced by Claude on `027a787`).** B exchanges route ids 9 and 2. With Newark Penn's popup open, the stops answer lands (B) and the routes answer and the board are held. At the popup's next one-second render its tag read MNBTN, Montclair-Boonton, where only the Northeast Corridor calls; it read NEC once both arrived. `main` is right throughout, since it never reloads either table. `njt.js` looked up a station's own route ids (the popup's tags and names, the panel's chip colours) through `njtRoutesJoined()`, which compares the routes table against whatever envelope is in force, there the kept board's; but the board did not supply those ids, the stations table did. `railroad.js:39`, `subway.js:246`, `path.js:35` and `ferry.js:32` were the same single gate for both kinds of id. (Amended 2026-12-16, Claude's pass on `6217141`: `subway.js:246` is a vehicle row's gate alone, `subwayGeometry`; the subway's station marks join no routes table, as the ruling below says.) Settled in: Step 3. The test: `frontend/helpers.test.js`, item 39; `tests/e2e/reload.spec.js` R2w for NJ Transit, the LIRR, Metro-North, PATH and the ferry, watched through the swap and its one-second renders, in both orders.
    **Ruled (Amended 2026-12-16, correction round 2):** a route id read from a station's own entry is joined to the routes table, for a tag, a chip, a colour, a line name or an accessible name, only while the stations table that supplied it and the routes table hold the same stamp for that archive. Two tables that name no stamp agree, as before Step 3. The envelope in force, a board's or the rows', is not consulted for such an id: a board's envelope governs the board's own rows and nothing else. While the two tables differ the id is drawn as a route the table lacks is drawn today. This holds for every family, and for any other id one static table supplies to another that the sweep finds. Amends item 24. Built: `tableSuppliedJoin` (`frontend/helpers.js`), and each family's station gate (`njtStationRoutesJoined`, `railroadStationRoutesJoined`, `pathStationRoutesJoined`, `ferryStationRoutesJoined`) for the kicker's tags and names and the panel's chips; the subway's station marks join no routes table (their colours are a constant palette, `lineColor`). The sweep ruled two more under this item: a subway routes reload's build tags its new ribbons from its own answer's route ids, never the old table's (`drawRibbons`), and a one-system railroad answer takes stamps only for the system it carries, the other's kept with the stations and lines it keeps (`railroadTakenStamps`).
