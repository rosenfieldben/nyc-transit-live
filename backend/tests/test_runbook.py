"""The README's runbook for a deploy and a Redeploy (Release 2, docs/design/static-refresh.md
4.10, with Step 2's rulings of 2026-12-10), pinned where an operator reads it.

THE RUNBOOK IS A PROCEDURE, NOT PROSE. It is what an operator does before a merge Railway
deploys and before a hand Redeploy, and the rulings that shaped it were each a decision with a
reason (a cold start loads what the interlock holds back; a publisher refusing at a cold start
leaves its system dark until the next one; a Redeploy must be licensed by a FAIL that still
describes production, and since ruling F, Claude's third pass on PR #165, item 1, it waits
while a hold is on record or, as Claude's fourth pass on PR #165 words it (rulings G and H),
the refresh is working; where nothing licenses it, a Redeploy is Ben's recorded decision,
ruling K). So the sentences that carry those decisions are pinned here, as literals,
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


def _readme() -> str:
    """The whole README, whitespace folded: for a sentence that lives outside the runbook."""
    return re.sub(r"\s+", " ", README.read_text(encoding="utf-8"))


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
    before a deploy's conditions 4 and 5 beside them. Since Claude's fourth pass on PR #165,
    ruling J, the licence is the FAIL that carries the sentence that licenses, as the first
    line of the rule says: a FAIL without it licenses nothing."""
    runbook = _runbook()
    assert (
        "is licensed by one thing: the newest scheduled monitor run's `FAIL` on "
        '`production:njt-schedule` that carries "this FAIL licenses the README\'s Redeploy". '
        "A `FAIL` that does not carry it licenses nothing and says why, and a Redeploy then is "
        "Ben's recorded decision."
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
    """Ruling F's clause 3 as Claude's fourth pass on PR #165, ruling G, words it: any hold on
    record, whatever its content, whenever it began, whatever production's last poll reads.
    The worker's next check judges the hold and a cold start cannot, and the two exceptions
    the third pass read off production's counts (behind; unable to judge past a period) are
    gone with production's counts from the licence (ruling I)."""
    runbook = _runbook()
    assert (
        "3. A hold is on record: `static_archives.njt.held_back_content` is not null. Whatever "
        "its content, whenever it began, whatever production's last poll reads. 4. "
    ) in runbook


def test_the_fourth_clause_voids_while_the_refresh_is_working():
    """Clause 4 as Claude's fourth pass on PR #165, ruling H, words it: a refresh that is
    working is its own cure, a failed check under three in a row included, since its own
    retry comes first; the operator waits for the check at next_check_at, and no hour is
    promised. The licence stands only where the refresh is failing, deferred or stopped,
    each named by what reads so; a stopped refresh is stopped whatever last_check reads, read
    against the read's own instant (the fifth review round's F2); a failure for NJ Transit's
    usage limit is condition 5's refusal, so the Redeploy waits for it too; and a named age
    or expired arm voids the clause and is ruling K's too (F9). PINNED WHOLE, from "4. " to
    the sentence after it, so a sentence slipped in anywhere fails (F5)."""
    assert (
        "4. The refresh is working, and its next check is the cure: `last_check` reads "
        "`unchanged`, `promoted`, `held_back` or `refused`; or it reads `failed` and "
        "`refresh_failing` does not name `failures` (fewer than three in a row: its own retry "
        "comes first). Wait for the check at `next_check_at`. The licence stands only where "
        "the refresh is failing (`last_check` reads `failed` and `refresh_failing` names "
        "`failures`), deferred (`last_check` reads `deferred`), or stopped (`next_check_at` "
        "more than ten minutes past with no check since). A refresh whose `next_check_at` is "
        "more than ten minutes past the read's own instant with no check since has stopped, "
        "whatever `last_check` reads. A `last_check` of `failed` for NJ Transit's usage limit "
        '(`last_refresh_error` reads "NJ Transit getGTFS usage limit reached") is condition '
        "5's refusal: the Redeploy waits. Where `refresh_failing` names `age` or `expired` the "
        "clause still voids, and the refresh is not curing itself either (ruling K, below). "
        "So the read before the Redeploy is four clauses"
    ) in _runbook()


def test_only_the_licence_sentence_or_the_old_words_where_vouched_license():
    """The fifth review round's F7 and F8: the README's copy of the health note says the
    FAIL carrying the licence sentence licenses, not any FAIL (ruling J); and the old words a
    production with no refresh fields gets license as the sentence does where this run
    vouches, the one other way a FAIL licenses."""
    readme = _readme()
    assert (
        "monitor's `production:njt-schedule` `FAIL` carrying the licence sentence is what "
        "licenses one (the runbook below)."
    ) in readme
    assert (
        "\"production's schedule is behind NJ Transit's publication: redeploy\", which license "
        "the Redeploy as the sentence does where this run vouches, and where it cannot vouch "
        'drops the "redeploy" for the same clause.'
    ) in readme


def test_the_read_before_the_redeploy_has_no_exception_and_no_count():
    """Ruling K's summary of rulings G and H: the four clauses read no count of
    production's and except nothing."""
    assert (
        "So the read before the Redeploy is four clauses with no exception and no count."
    ) in _runbook()


def test_ruling_k_makes_an_unlicensed_redeploy_bens_recorded_decision():
    """Claude's fourth pass on PR #165, ruling K, in place of "not by judgment alone": where
    a clause voids the licence and the refresh is not curing itself, a Redeploy is Ben's
    recorded decision, never a session's and never read off the runbook; the two shapes
    found so far are named; conditions 4 and 5 apply to it; and the day-one record says
    whether the run's FAIL carried the licence."""
    runbook = _runbook()
    for sentence in (
        "Where a clause voids the licence and the refresh is not curing itself "
        "(`static-refresh-failing` is named, or the refresh is deferred or stopped), a "
        "Redeploy is Ben's recorded decision: never a session's, and never read off the "
        "runbook (Claude's fourth pass on PR #165, ruling K).",
        "Two shapes have been found so far: a hold on record under a refresh that cannot "
        "check; and a refusal repeating at every check, a framing refusal a cold start would "
        "accept among them.",
        "Conditions 4 and 5 of the read before a deploy apply to it too.",
    ):
        assert sentence in runbook, sentence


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


def test_the_text_rulings_g_h_and_k_replaced_is_gone():
    """Claude's fourth pass on PR #165: clause 3's two exceptions and the null reading
    (ruling G), the hour clause 4 promised (ruling H, with the test that quoted it,
    test_the_fourth_clause_voids_while_the_refresh_reaches_nj_transit), and "not by judgment
    alone" (ruling K) are gone, and none comes back by another capital."""
    runbook = _runbook().lower()
    for gone in (
        "Two exceptions",
        "the exception does not apply",
        "null, a failed poll, is no reading",
        "production's last decode is behind",
        "the hold began a period or more before",
        "at most an hour away",
        "The refresh is reaching NJ Transit",
        "not by judgment alone",
    ):
        assert gone.lower() not in runbook, gone


def test_the_licence_says_what_turns_it_into_a_warn():
    """Items 1 and 2 of Claude's second pass on PR #165, as the runbook's reader meets them:
    the FAIL is never issued onto a publication production already holds, nor onto a
    download this run cannot vouch for, which since Claude's fourth pass on PR #165, rulings
    I and J, is asked of both arms with production read at its strongest: the second arm's
    line is then a WARN, and the first arm's a FAIL that licenses nothing."""
    runbook = _runbook()
    for sentence in (
        "It shows too that production does not hold the publication the run downloaded, and "
        "that the run vouches for its download: its own decode misses fewer than three running "
        "trains that are not ADDED, so the app's interlock would not hold that download back "
        "even beside a production in step that misses none.",
        "Production is read at its strongest there, whatever its counts read, since they are "
        "of another trip-update body than this run's (Claude's fourth pass on PR #165, rulings "
        "I and J, completing ruling E).",
        "Where production holds that publication, or the second arm's run cannot vouch, the "
        "line is a `WARN`; where the first arm's run cannot vouch, the line stays a `FAIL`, "
        'production being behind, and says "this FAIL licenses nothing".',
    ):
        assert sentence in runbook, sentence


def test_the_monitor_section_says_production_is_read_at_its_strongest():
    """Rulings E and I (Claude's third and fourth passes on PR #165) where the README
    describes the second arm, since the runbook's licence is that arm's FAIL or the first's:
    the interlock is asked of this run's decode at its best as the live side, its WARN gives
    this run's missed alone whatever production's counts read, its two costs are stated as
    such, and the first arm asks the same question before its licence (ruling J).
    test_contract_monitor pins the line's own words and both costs' rows."""
    monitor = _contract_monitor()
    for sentence in (
        "the live side is this run's own decode at its best, its `checked` with no mismatch and "
        "no train missed, and the candidate is this run's decode as it is.",
        "So this run missing three or more running trains that are not ADDED is a `WARN` that "
        "licenses nothing and gives this run's `missed` alone, whatever production's counts "
        "read: ruling B's rule for the MISS witness is the stop witness's too.",
        "That has two costs, each pinned as one, each a `WARN` where the worker, reading one "
        "body, would promote: the same four trains missing from both schedules and running in "
        "both bodies (4 beside 4), and a production that checks none (86 of 90 missed) beside "
        "this run's 3. A `WARN` licenses nothing, so each cost is a licence withheld, and since "
        "the licence is for a refresh that is failing, deferred or stopped, no promotion of the "
        "worker's comes in its place either.",
        "The first arm asks the same question before its licence (ruling J): its `FAIL` needs "
        "production behind and stays a `FAIL`, but licenses only a download this run vouches "
        "for.",
        "Where this run cannot vouch the line is still a `FAIL`, since production is behind and "
        'that alarm stays loud, but in place of the licence it says "this FAIL licenses '
        "nothing\", why (this run's count, or witnesses that read nothing), and that a Redeploy "
        "would be Ben's recorded decision; the two instants and two contents still print.",
    ):
        assert sentence in monitor, sentence
    for gone in (
        "gives both sides' `missed`",
        "the cost is a Redeploy waited for",
        "production's last decode as the live side",
        "So, production in step,",
        "The first arm need not ask it",
    ):
        assert gone not in monitor, gone


def test_every_redeploy_is_recorded_in_a_day_one_record_of_the_ledger():
    """Ruling 2 ("Open at the build", item 10): NJ Transit's Redeploy and another archive's
    alike go in a day-one record that opens a docs-only close-out branch; "that merge's pull
    request" is a deploying merge's place only. Since Claude's fourth pass on PR #165, ruling
    K, a Redeploy that is Ben's decision is recorded there too, with whether the run's FAIL
    carried the licence."""
    runbook = _runbook()
    assert (
        "**Record it**, a licensed Redeploy or Ben's decision, in a day-one record in the "
        "ledger (`docs/reviews/audit-2026-10-12.md`) that opens the deploy's docs-only close-out "
        "branch: the run (its number, databaseId and `created_at`) and whether its `FAIL` "
        "carried the licence, the values read, and the choice."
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
