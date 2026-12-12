"""The README's runbook for a deploy and a Redeploy (Release 2, docs/design/static-refresh.md
4.10, with Step 2's rulings of 2026-12-10), pinned where an operator reads it.

THE RUNBOOK IS A PROCEDURE, NOT PROSE. It is what an operator does before a merge Railway
deploys and before a hand Redeploy, and the rulings that shaped it were each a decision with a
reason (a cold start loads what the interlock holds back; a publisher refusing at a cold start
leaves its system dark until the next one; a Redeploy must be licensed by a FAIL that still
describes production, and since ruling F, Claude's third pass on PR #165, item 1, it waits
while a hold is on record or the refresh still reaches NJ Transit). So the sentences that
carry those decisions are pinned here, as literals,
and a change to one fails a test and has to be made on purpose. Whitespace is folded first,
because the README wraps its lines where an editor likes.

THE THRESHOLDS THE CODE IS RAISED ON are pinned the same way where the README's Monitoring
section states them, since the runbook's licence is a FAIL read against them and an operator
reads them there: the stop run's floor of five fast pairs (Claude's pass on PR #165, item 3),
which that section once stated without (the second review round's F13)."""

from __future__ import annotations

import re
from pathlib import Path

README = Path(__file__).resolve().parents[2] / "README.md"


def _runbook() -> str:
    """The runbook's section, from its heading to the next of its level, whitespace folded."""
    text = README.read_text(encoding="utf-8")
    start = text.index("### The runbook: the read before a deploy, and the Redeploy")
    end = text.index("\n### ", start + 1)
    return re.sub(r"\s+", " ", text[start:end])


def _monitoring() -> str:
    """The Monitoring section, from its heading to the next heading of any level, whitespace
    folded: where the README says what raises njt-schedule-behind and what ends each run."""
    text = README.read_text(encoding="utf-8")
    start = text.index("\n## Monitoring\n")
    end = text.index("\n#", start + 1)
    return re.sub(r"\s+", " ", text[start:end])


def _contract_monitor() -> str:
    """The contract monitor's section, from its heading to the next heading of any level,
    whitespace folded: where the README says what production:njt-schedule's second arm asks
    before its FAIL."""
    text = README.read_text(encoding="utf-8")
    start = text.index("### Live upstream contract monitor")
    end = text.index("\n#", start + 1)
    return re.sub(r"\s+", " ", text[start:end])


def test_the_read_before_a_deploy_has_five_conditions():
    """4.10's four conditions and Step 2's ruling 4's fifth, each as the operator reads it."""
    runbook = _runbook()
    assert (
        "before any merge Railway deploys, and before a hand Redeploy**, read `GET /api/status` "
        "and `GET /healthz` and go ahead only when all five hold:"
    ) in runbook
    for condition in (
        "1. `static_archives.njt.last_check` is `unchanged` or `promoted`;",
        "2. `static_archives.njt.held_back_since` is null (no hold in force, whatever the last "
        "check read: a cold start would load the publication the interlock is holding back);",
        "3. `static_archives.njt.last_checked_at` is no older than six hours, one of NJ "
        "Transit's timer periods;",
        "4. `/healthz`'s `degraded` names neither `njt-mint-quota` nor `njt-mint-allowance` (a "
        "cold start must mint);",
        "5. no publisher is refusing: `subway_feeds.failed`, `railroad_feeds.failed`, "
        "`path_feeds.failed`, `ferry_feeds.failed` and `njt_feeds.failed` are all empty, and the "
        "newest scheduled monitor run's static lines show no publisher unreachable",
    ):
        assert condition in runbook, condition
    assert "Step 4's per-component retry is where this condition is read again" in runbook
    assert (
        "Otherwise wait: for a check that reads so, and under a mint hold for its end, the next "
        "Eastern midnight plus 60 s."
    ) in runbook


def test_only_a_fail_that_still_describes_production_licenses_the_redeploy():
    """Ruling 1 ("Open at the build", item 9): the newest scheduled run's FAIL, read
    immediately before, and its run recorded. Since Claude's third pass on PR #165, item 1
    (ruling F), the FAIL is necessary and the read decides: four void clauses, and the read
    before a deploy's conditions 4 and 5 beside them."""
    runbook = _runbook()
    assert (
        "is licensed by one thing: the newest scheduled monitor run's `FAIL` on "
        "`production:njt-schedule`"
    ) in runbook
    assert (
        "Read `static_archives.njt` and `/healthz` immediately before the Redeploy. The "
        "licence is void where any of these four holds:"
    ) in runbook
    assert (
        "Conditions 4 and 5 of the read before a deploy still apply, where the four clauses "
        "above stand in for its first three: under a mint hold it waits for the hold's end "
        "unless Ben decides otherwise."
    ) in runbook


def test_the_void_clause_is_read_from_the_two_instants_the_fail_prints():
    """Claude's pass on PR #165, item 5: ruling 1 voids the licence where production promotes
    after the run's download, and the run printed no time for it. The FAIL now prints when
    the run's NJ Transit download completed and production's generation.promoted_at beside
    it (test_contract_monitor pins both), and the runbook names those two values as what the
    void clause, now the second of four, is read from."""
    runbook = _runbook()
    assert (
        "The `FAIL` prints the two values the second clause below is read from: when that "
        "run's NJ Transit download completed (UTC, to the second) and, beside it, production's "
        "`static_archives.njt.generation.promoted_at`."
    ) in runbook
    assert (
        "2. `static_archives.njt.generation.promoted_at` is later than the download time the "
        "`FAIL` prints: production promoted after that run's download completed (the refresh "
        "took a publication), whether the `FAIL` printed it or the read before the Redeploy "
        "finds it."
    ) in runbook


def test_the_fail_still_prints_its_two_contents():
    """Claude's second pass on PR #165, item 2 (b): the FAIL prints the two contents after
    the two instants (test_contract_monitor pins them). Ruling F keeps the FAIL's words, its
    two instants and its two contents as they are; the read decides."""
    runbook = _runbook()
    assert (
        "After the two instants the `FAIL` prints two contents: the first 16 hex digits of that "
        "run's download's content digest and of production's "
        "`static_archives.njt.generation.content`."
    ) in runbook


def test_ruling_f_says_why_the_redeploy_waits_while_the_refresh_reaches_nj_transit():
    """Claude's third pass on PR #165, item 1, ruling F (Ben's decision), its reason as the
    operator reads it: the worker judges what NJ Transit serves with one body and the
    interlock, which neither the monitor nor a cold start can."""
    runbook = _runbook()
    assert (
        "The `FAIL` is necessary and the read decides (Claude's third pass on PR #165, item 1, "
        "ruling F, Ben's decision). A cold start has no interlock, so it is never used while "
        "the interlock is working. The worker judges what NJ Transit serves with one body and "
        "the interlock, which neither the monitor nor a cold start can, so while the refresh "
        "reaches NJ Transit its next check is the cure and the Redeploy waits: the Redeploy is "
        "for a refresh that is failing, deferred or stopped."
    ) in runbook


def test_the_first_clause_voids_where_healthz_no_longer_names_the_code():
    """Ruling F's clause 1, as before: the FAIL no longer describes production."""
    assert (
        "1. `/healthz` no longer names `njt-schedule-behind`: the `FAIL` no longer describes "
        "production."
    ) in _runbook()


def test_the_third_clause_voids_on_any_hold_on_record():
    """Ruling F's clause 3: any hold on record, whatever its content and whenever it began,
    since the worker's next check judges it and a cold start cannot. It replaces the second
    pass's hold of the FAIL's own publication and the third review round's hold begun after
    the download, which together left a hold of another publication, begun before the
    download, licensing a cold start."""
    assert (
        "3. A hold is on record: `static_archives.njt.held_back_content` is not null, whatever "
        "its content and whenever it began. Two exceptions, each a case where the worker's own "
        "next check promotes what it holds:"
    ) in _runbook()


def test_the_third_clause_excepts_a_production_behind():
    """Clause 3's first exception: production's last decode behind, against which the
    interlock holds nothing back, so the worker's next check promotes what it holds."""
    assert (
        "production's last decode is behind (`njt_feeds.number_mismatches` 5 or more and a "
        "quarter or more of `njt_feeds.checked`);"
    ) in _runbook()


def test_the_third_clause_excepts_a_production_that_cannot_judge_past_a_period():
    """Clause 3's second exception: production cannot judge AND the hold began a period or
    more before the read, the interlock's bounded hold, which the worker's next check ends.
    The period is the timer's, named where the operator reads it, and read against the
    read's own instant. A null `checked`, a failed poll, is no reading (the fourth review
    round's F9: read as a number it is under 5 in jq, and lifted clause 3)."""
    assert (
        "or it cannot judge (`njt_feeds.checked` a number under 5; null, a failed poll, is no "
        "reading, and the exception does not apply) and the hold began a period or more "
        "before the read (`held_back_since` at least one timer period, `NJT_REFRESH_PERIOD_S`, "
        "6 h by default, before the read's own instant)."
    ) in _runbook()


def test_the_fourth_clause_voids_while_the_refresh_reaches_nj_transit():
    """Ruling F's clause 4: a refresh still reaching NJ Transit is its own cure, so the
    licence stands only where the refresh is failing, deferred or stopped; and a failure for
    NJ Transit's usage limit is condition 5's refusal, so the Redeploy waits for it too."""
    runbook = _runbook()
    assert (
        "4. The refresh is reaching NJ Transit: `last_check` reads `unchanged`, `promoted`, "
        "`held_back` or `refused`, and `next_check_at` is not more than ten minutes past, read "
        "against the read's own instant. Then the cure is that check, at most an hour away "
        "while the evidence holds, which judges what NJ Transit serves with one body and the "
        "interlock."
    ) in runbook
    assert (
        "The licence stands only where `last_check` reads `failed` or `deferred`, or "
        "`next_check_at` is more than ten minutes past with no check since (the worker has "
        "stopped)."
    ) in runbook
    assert (
        "A `last_check` of `failed` for NJ Transit's usage limit (`last_refresh_error` reads "
        '"NJ Transit getGTFS usage limit reached") is condition 5\'s refusal: the Redeploy '
        "waits."
    ) in runbook


def test_the_clauses_ruling_f_replaced_are_gone():
    """The second pass's third clause (a hold of the FAIL's own publication), the third
    review round's fourth (a hold begun after the download), and the sentence that let a
    hold of another publication, or the Redeploy whatever last_check read, go ahead: ruling
    F voids the licence on any hold on record and reads last_check, so none of them stands."""
    # Folded to lower case: a sentence that comes back opening one of these phrases is the
    # same rule back, whatever its capital.
    runbook = _runbook().lower()
    for gone in (
        "a hold of another publication",
        "A fourth clause voids it too",
        "whether or not a hold is in force",
        "beginning with the 16 hex digits the `FAIL` names",
        "goes ahead whatever `last_check` reads",
    ):
        assert gone.lower() not in runbook, gone


def test_the_licence_says_what_turns_it_into_a_warn():
    """Items 1 and 2 of Claude's second pass on PR #165, as the runbook's reader meets them:
    the FAIL is never issued onto a publication production already holds, nor, by the second
    arm, onto a download the app's interlock would hold back, which since Claude's third pass
    on PR #165, item 2 (ruling E) is asked at its strictest."""
    runbook = _runbook()
    assert (
        "It shows too that production does not hold the publication the run downloaded and, "
        "by the second arm, that the app's interlock would not hold that download back: either "
        "is a `WARN` instead."
    ) in runbook
    assert (
        "The second is the worker's rule asked at its strictest, of this run's decode beside a "
        "production that misses no train, since production's misses are counted on another "
        "trip-update body than this run's (Claude's third pass on PR #165, item 2, ruling E)."
    ) in runbook


def test_the_monitor_section_says_the_interlock_is_asked_at_its_strictest():
    """Ruling E (Claude's third pass on PR #165, item 2) where the README describes the
    second arm, since the runbook's licence is that arm's FAIL: the interlock is asked with
    production missing none, its WARN gives this run's missed alone, and its cost is
    stated as one (test_contract_monitor pins the line's own words and the cost's row)."""
    monitor = _contract_monitor()
    assert (
        "So, production in step, this run missing three or more running trains that are not "
        "ADDED is a `WARN` that licenses nothing and gives this run's `missed` alone, whatever "
        "production's reads. That has a cost, pinned as one: the same four trains missing from "
        "both schedules and running in both bodies (4 beside 4) is a `WARN` where the worker, "
        "reading one body, would promote; a `WARN` licenses nothing, so the cost is a licence "
        "withheld while those trains run, and since the licence is for a refresh that is "
        "failing, deferred or stopped, no promotion of the worker's comes in its place either."
    ) in monitor
    assert "gives both sides' `missed`" not in monitor
    assert "the cost is a Redeploy waited for" not in monitor


def test_every_redeploy_is_recorded_in_a_day_one_record_of_the_ledger():
    """Ruling 2 ("Open at the build", item 10): NJ Transit's Redeploy and another archive's
    alike go in a day-one record that opens a docs-only close-out branch; "that merge's pull
    request" is a deploying merge's place only."""
    runbook = _runbook()
    assert (
        "**Record it** in a day-one record in the ledger (`docs/reviews/audit-2026-10-12.md`) "
        "that opens the deploy's docs-only close-out branch: the licensing run (its number, "
        "databaseId and `created_at`), the values read, and the choice."
    ) in runbook
    assert (
        "A Redeploy has no pull request; \"that merge's pull request\" is a deploying merge's "
        "place only."
    ) in runbook
    assert (
        "and it is recorded where NJ Transit's is: a day-one record that opens a docs-only "
        "close-out branch, with the read's values and the choice."
    ) in runbook


def test_the_stop_runs_share_arm_takes_five_fast_pairs():
    """Item 3's floor as the README states it: the stop run's share arm starts a run only at
    five or more measured pairs above 250 km/h making a quarter or more, and a decode at or
    past a quarter on fewer cannot say, so it ends no run either (njt_feed.stop_run)."""
    monitoring = _monitoring()
    assert (
        "and the stop run, five or more trips calling at a stop id the held table lacks, or five "
        "or more measured pairs of calls faster than 250 km/h under its places making a quarter "
        "or more of the measured pairs."
    ) in monitoring
    assert (
        "for the stop run any decode that measures no pair, calls at an absent stop, or is at or "
        "past a quarter on fewer than five fast pairs)"
    ) in monitoring
