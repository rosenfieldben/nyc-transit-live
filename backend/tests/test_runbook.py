"""The README's runbook for a deploy and a Redeploy (Release 2, docs/design/static-refresh.md
4.10, with Step 2's rulings of 2026-12-10), pinned where an operator reads it.

THE RUNBOOK IS A PROCEDURE, NOT PROSE. It is what an operator does before a merge Railway
deploys and before a hand Redeploy, and the rulings that shaped it were each a decision with a
reason (a cold start loads what the interlock holds back; a publisher refusing at a cold start
leaves its system dark until the next one; a Redeploy must be licensed by a FAIL that still
describes production). So the sentences that carry those decisions are pinned here, as literals,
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
    """Ruling 1 ("Open at the build", item 9): the newest scheduled run's FAIL, voided by a
    later promoted check or by /healthz no longer naming the code, read immediately before,
    and its run recorded."""
    runbook = _runbook()
    assert (
        "is licensed by one thing: the newest scheduled monitor run's `FAIL` on "
        "`production:njt-schedule`"
    ) in runbook
    assert (
        "The licence holds only while that `FAIL` still describes production: a check "
        "production completes after that run's download and that reads `promoted` voids it "
        "(the refresh took the publication), and so does `/healthz` no longer naming "
        "`njt-schedule-behind`."
    ) in runbook
    assert "Read `static_archives.njt` and `/healthz` immediately before the Redeploy." in runbook
    assert (
        "but conditions 4 and 5 still apply: under a mint hold it waits for the hold's end "
        "unless Ben decides otherwise"
    ) in runbook


def test_the_void_clause_is_read_from_the_two_instants_the_fail_prints():
    """Claude's pass on PR #165, item 5: ruling 1 voids the licence where production promotes
    after the run's download, and the run printed no time for it. The FAIL now prints when
    the run's NJ Transit download completed and production's generation.promoted_at beside
    it (test_contract_monitor pins both), and the runbook names those two values as what the
    void clause is read from."""
    runbook = _runbook()
    assert (
        "The `FAIL` prints the two values the first of these is read from: when that run's NJ "
        "Transit download completed (UTC, to the second) and, beside it, production's "
        "`static_archives.njt.generation.promoted_at`."
    ) in runbook
    assert (
        "Production promoting after that run's download completed (a "
        "`generation.promoted_at` later than the download time the `FAIL` prints) voids the "
        "licence, whether the `FAIL` printed it or the read before the Redeploy finds it."
    ) in runbook


def test_a_hold_of_the_publication_the_fail_names_voids_the_licence():
    """Claude's second pass on PR #165, item 2 (d): a third void clause, read immediately
    before the Redeploy. Production's interlock holding back the very publication that run
    downloaded means a cold start would load what the worker is keeping out, so
    held_back_content beginning with the 16 hex digits the FAIL names voids the licence
    (the field is the whole digest, the FAIL its first 16); the FAIL prints
    that content after the two instants (test_contract_monitor pins it). And the sentence
    that let the Redeploy go ahead "whether or not a hold is in force" now says only a hold of
    another publication does not stop it."""
    runbook = _runbook()
    assert (
        "After the two instants the `FAIL` prints two contents: the first 16 hex digits of that "
        "run's download's content digest and of production's "
        "`static_archives.njt.generation.content`."
    ) in runbook
    assert (
        "A third clause voids the licence, read immediately before the Redeploy: "
        "`static_archives.njt.held_back_content` beginning with the 16 hex digits the `FAIL` "
        "names for that run's download voids it (production's interlock is holding that very "
        "publication back; wait for the hold's next check), unless production's last decode "
        "cannot judge or is behind (`njt_feeds.checked` under 5, or `number_mismatches` 5 or "
        "more and a quarter or more of `checked`): then its interlock holds nothing back, the "
        "hold is the record of an earlier check, and the worker's next check would promote it."
    ) in runbook
    # The third review round's F1: a hold begun after the download, of any content, is a
    # publication NJ Transit serves now, which a Redeploy (a cold start, no interlock) loads.
    assert (
        "A fourth clause voids it too: a hold begun after that run's download completed "
        "(`held_back_since` later than the download time the `FAIL` prints), whatever its "
        "content, since NJ Transit serves that publication now and a Redeploy, a cold start "
        "with no interlock, would load it."
    ) in runbook
    assert (
        "On the licence the Redeploy goes ahead whatever `last_check` reads, and a hold of "
        "another publication begun before that run's download does not stop it, but "
        "conditions 4 and 5 still apply"
    ) in runbook
    assert "whether or not a hold is in force" not in runbook


def test_the_licence_says_what_turns_it_into_a_warn():
    """Items 1 and 2 of Claude's second pass on PR #165, as the runbook's reader meets them:
    the FAIL is never issued onto a publication production already holds, nor, by the second
    arm, onto a download the app's interlock would hold back."""
    runbook = _runbook()
    assert (
        "It shows too that production does not hold the publication the run downloaded and, "
        "by the second arm, that the app's interlock would not hold that download back: either "
        "is a `WARN` instead."
    ) in runbook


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
