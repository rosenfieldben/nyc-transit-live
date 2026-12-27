"""The README's runbook for a deploy and a Redeploy (Release 2, docs/design/static-refresh.md
4.10, with Step 2's rulings of 2026-12-10 and Step 4b's, "Open at the build", items 69 and
74), pinned where an operator reads it.

THE RUNBOOK IS A PROCEDURE, NOT PROSE. It is what an operator does before a merge Railway
deploys and before a hand Redeploy, and the rulings that shaped it were each a decision with a
reason (a cold start loads what the interlock holds back; a cold start into a publisher's
outage serves nothing of that system until the publisher answers). Since ruling L (Ben's
decision, 2026-12-11; Claude's fifth pass on PR #165) the Redeploy for NJ Transit's refresh is
Ben's recorded decision and nothing licenses it: the licence, its sentence and the four clauses
that voided it are withdrawn, and rulings F, G, H and K with them. So the sentences that carry
those decisions are pinned here, as literals, and a change to one fails a test and has to be
made on purpose. Whitespace is folded first, because the README wraps its lines where an editor
likes.

PINNED CONTIGUOUS where a sentence slipped in between two could change what they mean (the
fifth review round's F5): each part of ruling L's rule is pinned whole, through the opening of
the part after it, so nothing can be added between them unseen. Claude's sixth pass on PR #165
changed three of its parts' words, each pinned on its own too: the read records ruling O's
held_unjudged_since, and the sixth outside review's P3 corrected what a deferral waits for and
where the checks before the last are read.

THE THRESHOLDS THE CODE IS RAISED ON are pinned the same way where the README's Monitoring
section states them, since the read records production:njt-schedule's line, which is read
against them, and an operator reads them there: the stop run's floor of five fast pairs
(Claude's pass on PR #165, item 3), which that section once stated without (the second review
round's F13)."""

from __future__ import annotations

import re
from pathlib import Path

import public_archives
import static_refresh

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
    whitespace folded: where the README says what production:njt-schedule says."""
    text = README.read_text(encoding="utf-8")
    start = text.index("### Live upstream contract monitor")
    end = text.index("\n#", start + 1)
    return re.sub(r"\s+", " ", text[start:end])


def test_the_read_before_a_deploy_has_six_conditions():
    """4.10's four conditions, Step 2's ruling 4's fifth with the reason Step 4b's rulings
    restate for it and how its second half is read (Step 4c's ruling 93: by the run's
    conclusion, with its three limits), and Step 4b's own sixth ("Open at the build", item 69,
    its reason as item 74 restates it), each as the operator reads it. The last two are pinned
    whole, on to the sentence after them, their reasons being what a reader weighs them by; and
    the fifth's old reason, a cold start as the only recovery, is gone, and the sixth's first
    one."""
    runbook = _runbook()
    assert (
        "before any merge Railway deploys, and before a hand Redeploy**, read `GET /api/status` "
        "and `GET /healthz` and go ahead only when all six hold:"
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
        "newest scheduled monitor run's static lines show no publisher unreachable, which that "
        "run's conclusion answers when it is `success` and the run is a first attempt (a static "
        "line that finds its publisher unreachable is a `FAIL`, and a run with any `FAIL` ends in "
        "failure; a re-run never mints, so it can conclude `success` having asked NJ Transit "
        "nothing). It answers for NJ Transit only while the monitor's two NJ Transit secrets are "
        "set, and a run that concluded in failure answers nothing by its conclusion, so its log "
        "is read (the running process holds a good generation of every archive and keeps "
        "serving it through a "
        "publisher's outage, where a cold start into that outage serves nothing of that system "
        "until the publisher answers: on 2026-12-10 NYC Ferry's whole host answered 503 for "
        "hours); 6. ",
        "6. each of `static_archives.subway`, `.railroad_LIRR`, `.railroad_MNR`, `.path` and "
        "`.ferry` that holds a generation reads `last_check` `unchanged` or `promoted`, and "
        "`/healthz`'s `degraded` does not name `static-refresh-failing` (a refused check means "
        "the publisher is serving something a refresh keeps out, which a cold start would load "
        "whole, load with less than is serving now, or not load at all; a failed one means the "
        "publisher is not answering this process). This one holds from Step 4b's own merge on, "
        "so the read before that merge is the first five. Otherwise wait: ",
    ):
        assert condition in runbook, condition
    assert (
        "Otherwise wait: for a check that reads so, and under a mint hold for its end, the next "
        "Eastern midnight plus 60 s."
    ) in runbook
    for gone in (
        "all five hold",
        "until the next cold start",
        "per-component retry",
        # The sixth's reason before item 74: a framing refusal is one a cold start loads whole.
        "something the gates keep out",
        "without the member a refresh refuses it for",
    ):
        assert gone not in runbook, gone


def test_the_read_is_the_merges_own_and_watches_six_clocks():
    """Item 74: the read is taken again if ANY archive's next check has come due since, and not
    NJ Transit's alone: a check the read did not see can have been refused. Pinned whole, from
    the sentence before it to the heading after it."""
    assert (
        "and the values read and the choice are recorded in that merge's pull request. "
        "**The read is the merge's own**, or the Redeploy's. It is taken in the minutes before "
        "it, and taken again if any archive's `next_check_at`, as the read gave it, has passed "
        "before the merge or the Redeploy: a check the read did not see can have started a hold, "
        "promoted a publication that the read's values do not show, or been refused. From Step "
        "4b's merge on that is six clocks, `static_archives.njt`'s and the other five's, which "
        "come round every hour. " + _HEADING
    ) in _runbook()


# Ruling L's rule, part by part, as the runbook states it (Claude's fifth pass on PR #165,
# item 1 (a) to (f)), each through the opening of the part after it.
# The heading through the words that name Railway's Redeploy, pinned on to the rule so
# nothing can be slipped inside its parenthesis (the sixth review round's F8).
_HEADING = "**The Redeploy for NJ Transit's refresh** (Railway's Redeploy, not Restart, "
_RULING_L = (
    "whose keeping of the data directory is not measured), by ruling L (Ben's decision, "
    "2026-12-11; Claude's fifth pass on PR #165), which supersedes rulings F, G, H and K. "
)
_A = (
    "The Redeploy for NJ Transit's refresh is Ben's recorded decision. Nothing licenses it: no "
    "monitor line, no clause of this runbook, no session. "
)
_B = (
    "The default is to wait. While the refresh is working (`last_check` reads `unchanged`, "
    "`promoted`, `held_back` or `refused`, and `next_check_at` is not more than ten minutes "
    "past), its next check is the cure: it judges what NJ Transit serves with one body and the "
    "interlock. A cold start has no interlock and loads whatever NJ Transit serves at that "
    "moment, which no read can see in advance. And a Redeploy costs about half a minute to two "
    "minutes to the first promotion, and one cold mint. "
)
_C = (
    "The question arises only where the refresh is not curing itself: `/healthz` names "
    "`static-refresh-failing`, or `last_check` reads `deferred` and stays so, or the refresh "
    "has stopped (`next_check_at` more than ten minutes past with no check since). "
)
# The deferral's parenthetical as the sixth outside review's P3 corrected it: a deferral
# re-runs when a token can be borrowed (RefreshWorker.next_action), so after a refused token
# it waits for a new mint, not for the next decode.
_D_DEFERRAL = (
    "(a deferral re-runs only once a token can be borrowed, so after a refused token it waits "
    "for a new mint, looked for at each decode and every 60 s, and not for the next decode: the "
    "fifth review round's F10, the outside review's replay of it, and the sixth outside "
    "review's P3)"
)
# Ruling O (c): the read records which kind of hold stands, beside the hold's own instant.
_D_HOLD_FIELDS = "`held_back_content`, `held_back_since`, `held_unjudged_since`, `last_good_at`, "
_D = (
    "The read, taken twice a minute apart, and again after `last_checked_at` moves where a "
    "check may be in flight " + _D_DEFERRAL + ", and recorded: `/healthz`'s codes; "
    "`static_archives.njt`'s `last_check`, `last_check_trigger`, `last_checked_at`, "
    "`next_check_at`, `last_refresh_error`, `consecutive_failures`, `refresh_failing`, "
    + _D_HOLD_FIELDS
    + "`interlock_counts`, and "
    "`generation`'s `content` and `promoted_at`; `njt_feeds`' counts; and the newest scheduled "
    "run's `production:njt-schedule` line, with whether that run vouches for its download "
    "where the line is a `FAIL`, the only verdict that says (a `PASS` or `WARN` says nothing of "
    "the run's own download, and the record says so). "
)
# The consideration on consecutive_failures, with the sixth outside review's P3: the served
# record shows the last check only, so the checks before it are read in the worker's log.
_E_FAILURES = (
    "- `consecutive_failures` that refusals helped reach (the fifth review round's F1: the "
    "`failures` arm counts both, so read which the last checks were): `static_archives.njt` "
    "shows the last check only, so two refusals and a failure read there as three failures do, "
    "and the checks before the last are read in the worker's log, where each logs `NJ Transit "
    "static check (<trigger>): <outcome>` with its error (the sixth outside review's P3); "
)
_E = (
    "What weighs against a Redeploy, each named with the review that found it, as "
    "considerations for the decision and not as clauses: "
    "- a hold on record (`held_back_content` not null), whatever its content (the third "
    "outside review's P1, and the fourth review round's F2); "
    "- a promotion since the run's download (`generation.promoted_at` later than the download "
    "time the line prints; Step 2's ruling 1); "
    "- a run that does not vouch for its download (the fourth outside review's two cases, "
    "rulings I and J); "
    "- a `last_check` of `refused` (the fourth review round's F3): a cold start may refuse the "
    "same bytes and leave NJ Transit with no schedule, where a framing refusal, bytes after the "
    "end, bytes before the start or a member named twice, is one a cold start accepts, and then "
    "loads a file the worker still refuses; "
    + _E_FAILURES
    + "- an alarm that has outlasted its trigger: `njt_feeds` no longer reading behind while the "
    "code is still named (the fourth outside review's second case); "
    "- counts served by a poll that has stalled (the fourth outside review's smaller finding); "
    '- and a held-back check alone ("the trains are not on this publication yet") is never the '
    "case: a Redeploy would load the very publication the interlock is keeping out (Q21). "
)
_F = (
    "Two rules stay rules. Conditions 4, 5 and 6 of the read before a deploy apply to it (its "
    "first three are read, recorded and weighed above, not applied): under a mint hold it waits "
    "for the hold's end; while a publisher refuses, NJ Transit's usage limit included "
    '(`last_refresh_error` reads "NJ Transit getGTFS usage limit reached"), it waits; and while '
    "one of the other five archives reads `refused` or `failed`, or its `refresh_failing` names "
    "an arm, it waits. `static-refresh-failing` named for NJ Transit's refresh alone, each of "
    "the five's `refresh_failing` empty, is the question this Redeploy answers and does not stop "
    "it. And what "
    "is recorded, in a day-one record in the ledger (`docs/reviews/audit-2026-10-12.md`) on a "
    "docs-only close-out branch: the values of the reads, the run (its number, databaseId and "
    "`created_at`), the decision either way, and the day-one read after a Redeploy. A Redeploy "
    "has no pull request; \"that merge's pull request\" is a deploying merge's place only. "
)
_AFTER = "**For another archive**"
# Item 74: how the same read applies where the Redeploy is itself the answer to the sixth.
_ANOTHER = (
    _AFTER + " (the subway, the railroads, PATH, the ferry, whose publications a running "
    "process checks every hour and takes itself since Step 4b; and the bus index, which it "
    "does not refresh until the design's Step 4d): if its publication is good and the "
    "process will not take it, the Redeploy is the cure, under the same read before a "
    "deploy, its sixth condition read so: "
    "- **for the archive being cured** the sixth is read, recorded and weighed, not applied, as "
    "NJ Transit's first three are at NJ Transit's Redeploy: its `last_check`, "
    "`last_refresh_error`, `consecutive_failures` and `refresh_failing`; "
    "- **for every other archive** it applies. `static-refresh-failing` on `/healthz` is one "
    "code for six archives, so read each archive's `refresh_failing` before saying whose it is: "
    "the code stops the Redeploy only where another archive's names an arm; "
    "- **the publication is checked independently first**: the newest scheduled monitor run's "
    "static line for that archive downloaded it and passed the app's gate; "
    "- **what is weighed is `last_refresh_error`**, because a cold start has only its own gates. "
    "A publication a refresh refused for its framing (bytes after the archive's end or before "
    "its start, a member named twice) a cold start loads whole; the framing is judged first, so "
    "that refusal says nothing of what else is wrong with it. One refused for a decorative "
    "member that does not draw, or for having none of something the schedule serving has "
    '("the build has none of these, and the schedule serving has:" and their names), a cold '
    "start loads with less than is serving now, so the Redeploy is a loss there and not a cure, "
    "though the monitor's static line may pass it; where the publisher dropped the thing on "
    "purpose and the publication is right, that Redeploy is how it is taken, as Ben's recorded "
    "choice. Where it names the ferry's accessibility marks (`stops.wheelchair`), the docks go on "
    "being served as the old publication marked them, so the marks are checked against the "
    "operator before the Redeploy takes the publication or they are left standing. One the "
    "always-gate refuses a cold start does not load at all; "
    "- **a `failed` check is not a publication the process will not take.** It means the "
    "publisher is not answering this process, and a cold start that meets the same answer serves "
    "nothing of that system. There the Redeploy waits for a check that reads `unchanged` or "
    "`promoted`, or goes ahead as Ben's recorded choice. "
    "It is recorded where NJ Transit's is: a day-one record that opens a docs-only close-out "
    "branch, with the read's values and the choice."
)


def test_ruling_l_heads_the_redeploy_for_nj_transits_refresh():
    """Ruling L names itself where the licence's sentence stood, and what it supersedes,
    after the words that name Railway's Redeploy, which stay as they were."""
    assert _HEADING + _RULING_L + _A in _runbook()


def test_ruling_l_a_the_redeploy_is_bens_recorded_decision_and_nothing_licenses_it():
    """Item 1 (a): first, and short. Nothing licenses it, no line of the monitor, no clause
    of the runbook and no session, and the default that follows is pinned on with it."""
    assert _A + _B[: _B.index(". ") + 2] in _runbook()


def test_ruling_l_b_the_default_is_to_wait_while_the_refresh_works():
    """Item 1 (b): the refresh working is its own cure, read as ruling L words it, and why a
    cold start is not: it has no interlock and loads whatever is served, which no read sees in
    advance. Pinned whole, through the opening of (c)."""
    assert _B + _C[: _C.index(": ") + 2] in _runbook()


def test_ruling_l_c_the_question_arises_only_where_the_refresh_is_not_curing_itself():
    """Item 1 (c): static-refresh-failing named, a deferral that stays, or a stopped refresh.
    Pinned whole, through the opening of (d)."""
    assert _C + _D[: _D.index(", ") + 2] in _runbook()


def test_ruling_l_d_the_read_is_taken_twice_and_recorded():
    """Item 1 (d): the read, twice a minute apart and again where a check may be in flight
    (the fifth review round's F10), and every value it records, the line's vouch among them.
    Pinned whole, through the opening of (e)."""
    assert _D + _E[: _E.index(", ") + 2] in _runbook()


def test_ruling_l_d_a_deferral_after_a_refused_token_waits_for_a_new_mint():
    """The sixth outside review's P3, its first correction: (d) said a deferral re-runs at the
    next decode, which after a refused token it does not. RefreshWorker.next_action re-runs a
    deferred check only when io.borrow() returns a token, and after a refused token only one
    other than it, a new mint, looked for at each decode and every MINT_RECHECK_S, whose 60 s
    the README states."""
    runbook = _runbook()
    assert "check may be in flight " + _D_DEFERRAL + ", and recorded:" in runbook
    assert "a deferral re-runs at the next decode" not in runbook
    assert static_refresh.MINT_RECHECK_S == 60.0


def test_ruling_l_d_records_which_kind_of_hold_stands():
    """Ruling O (c), Claude's sixth pass on PR #165: the read records held_unjudged_since
    beside held_back_since, null where the hold on record was judged, so the read shows which
    kind of hold stands and when its bound falls."""
    assert "`refresh_failing`, " + _D_HOLD_FIELDS + "`interlock_counts`, and" in _runbook()


def test_ruling_l_e_the_served_record_shows_the_last_check_and_the_log_the_rest():
    """The sixth outside review's P3, its second correction: static_archives.njt shows the
    last check only, so two refusals and a failure read there as three failures do, and
    the checks before it are in the worker's log. Pinned between its neighbours, so the
    correction stays on the consideration it corrects (test_static_refresh_evidence pins the
    log lines themselves)."""
    runbook = _runbook()
    assert (
        "loads a file the worker still refuses; "
        + _E_FAILURES
        + "- an alarm that has outlasted its trigger"
    ) in runbook


def test_the_monitoring_section_names_held_unjudged_since_and_its_bound():
    """Ruling O (c) where the README lists the refresh's served fields: held_unjudged_since,
    what it is, when its bound promotes, and when it is null, which on the five archives no
    interlock judges is always (Step 4b's item 67)."""
    assert (
        "and since Step 2 `last_good_at`, `refresh_failing` and `held_unjudged_since`, the end "
        "of the first of an unbroken run of holds no decode could judge (Q21's bound promotes "
        "one timer period after it; null where the hold on record was judged or there is none: "
        "ruling O, Claude's sixth pass on PR #165)); an archive that holds no schedule carries "
        "those fields null. The four that are the interlock's (`held_back_since`, "
        "`held_back_content`, `held_unjudged_since`, `interlock_counts`) are NJ Transit's alone, "
        "null on the other five always,"
    ) in _monitoring()


def test_ruling_l_e_the_considerations_each_named_with_the_review_that_found_it():
    """Item 1 (e): what weighs against a Redeploy, as considerations and not as clauses, each
    with the review that found it (as the design's records name them), "a held-back check
    alone is never the case" kept among them. Pinned whole, through the opening of (f), so
    no consideration can be added or turned back into a clause unseen."""
    assert _E + _F[: _F.index(". ") + 2] in _runbook()


def test_ruling_l_f_two_rules_stay_rules_and_what_is_recorded():
    """Item 1 (f): conditions 4 and 5 of the read before a deploy (a mint hold; no publisher
    refusing, NJ Transit's usage limit included), with the sixth since Step 4b's item 74 (one of
    the other five refusing or failing, the code of NJ Transit's own refresh being the question
    and no bar), and the ledger's record: the reads' values,
    the run, the decision either way, and the day-one read after a Redeploy. Pinned whole,
    through the paragraph after it."""
    assert _F + _AFTER in _runbook()


def test_ruling_l_is_stated_in_its_order():
    """Item 1: short, and in this order, (a) to (f), contiguous from the heading on."""
    assert _HEADING + _RULING_L + _A + _B + _C + _D + _E + _F + _AFTER in _runbook()


def test_the_licence_and_its_void_clauses_are_gone():
    """Ruling L withdraws the licence: its sentence, the clause on a FAIL that did not carry
    it, the four void clauses and the sentences around them, "not by judgment alone" (it is
    by Ben's judgment, recorded), and ruling K's paragraph on Ben's decision as a fallback
    where a clause voided the licence, which (a) now states for every case. None comes back
    by another capital."""
    runbook = _runbook().lower()
    for gone in (
        # The licence's sentence and its FAIL (rulings 1, J).
        "is licensed by one thing",
        "this FAIL licenses the README's Redeploy",
        "A `FAIL` that does not carry it licenses nothing",
        "The licensing `FAIL` shows",
        "this FAIL licenses nothing",
        # Ruling F's framing and the four void clauses (rulings F, G, H).
        "The `FAIL` is necessary and the read decides",
        "The licence is void where any of these four holds",
        "1. `/healthz` no longer names `njt-schedule-behind`",
        "2. `static_archives.njt.generation.promoted_at` is later than the download time",
        "3. A hold is on record",
        "4. The refresh is working, and its next check is the cure",
        "The licence stands only where",
        "So the read before the Redeploy is four clauses",
        "The `FAIL` prints the two values the second clause below is read from",
        "After the two instants the `FAIL` prints two contents",
        "where the four clauses above stand in for its first three",
        # Ruling K's fallback paragraph and its record.
        "Where a clause voids the licence and the refresh is not curing itself",
        "never read off the runbook",
        "Two shapes have been found so far",
        "a licensed Redeploy or Ben's decision",
        "whether its `FAIL` carried the licence",
        # Ruling K's own predecessor, and the earlier rulings' text.
        "not by judgment alone",
        "a hold of another publication",
        "A fourth clause voids it too",
        "whether or not a hold is in force",
        "beginning with the 16 hex digits the `FAIL` names",
        "goes ahead whatever `last_check` reads",
        "Two exceptions",
        "the exception does not apply",
        "null, a failed poll, is no reading",
        "production's last decode is behind",
        "the hold began a period or more before",
        "at most an hour away",
        "The refresh is reaching NJ Transit",
    ):
        assert gone.lower() not in runbook, gone


def test_the_only_licence_word_in_the_runbook_is_the_one_that_says_nothing_licenses():
    """Every "licen" in the runbook is gone but (a)'s own, and "Ben's recorded decision"
    stands once, as (a), not again as a fallback (ruling K's paragraph)."""
    runbook = _runbook()
    assert re.findall(r"(?i)licen\w*", runbook) == ["licenses"]
    assert "Nothing licenses it" in runbook
    assert runbook.count("Ben's recorded decision") == 1


def test_the_monitor_sections_speak_of_no_licence():
    """Ruling L's item 2 where the README describes the monitor: the Monitoring section's
    sentence on the Redeploy says whose decision it is, and the contract monitor's section
    says what production:njt-schedule reads, with no licence and no word telling the reader
    to redeploy."""
    monitoring = _monitoring()
    assert (
        "A Redeploy is not the cure, and whether to send one is Ben's recorded decision (the "
        "runbook below)."
    ) in monitoring
    assert "licen" not in monitoring.lower()
    monitor = _contract_monitor()
    assert "licen" not in monitor.lower()
    assert "redeploy" not in monitor.lower()


def test_the_monitor_section_says_what_the_line_says_of_its_download():
    """Ruling L's item 2 (a) to (c) as the README's reader meets them: every FAIL of either
    arm ends its opening with whether this run vouches, from one function; what vouching
    asks, ruling N's stop arm among it (Claude's sixth pass on PR #165: no call at a stop id
    the run's schedule lacks) and the monitor's own addition after it, the run's own stop
    witness not past its threshold; the live side at its strongest leaving no such call
    either; the witness arm FAILs whether or not it vouches
    (the fifth review round's F3), so the fourth outside review's first case and the two
    former costs are FAILs that do not vouch; and the old opening instructs nothing.
    test_contract_monitor pins the line's own words."""
    monitor = _contract_monitor()
    for sentence in (
        "The line says what it read and instructs nothing (ruling L, Claude's fifth pass on PR "
        "#165): every `FAIL` of either arm ends its opening with one of two clauses, decided by "
        'one function for both, "this run vouches for its download" or "this run does not '
        'vouch for its download" and why.',
        "This run vouches where its decode is clean, its own witnesses were read, and the app's "
        "interlock, asked beside production at its strongest (the second arm's question, "
        "below), would not hold its download back: it misses fewer than three running trains "
        "that are not ADDED (Claude's fourth pass on PR #165, rulings I and J), and it leaves no "
        "call at a stop id its schedule lacks (ruling N, Claude's sixth pass on PR #165); and, "
        "the monitor's own addition, its own stop witness is not past its threshold, its share "
        "of fast pairs included. Otherwise the clause gives this run's own counts, the rule's in "
        "the rule's order and then the addition's: its calls at a stop id its schedule lacks, "
        "its misses, its stop witness's trips at such a stop id and its fast pairs, or that its "
        "witnesses read nothing.",
        "Either way the line is a `FAIL`, production being behind, and that alarm stays loud; "
        "the two instants and two contents print.",
        "Against a production that publishes no refresh fields, a release before Release 2, it "
        "opens with what it reads, \"production's schedule is behind NJ Transit's "
        'publication", and the same clause.',
        "its opening ending with the same clause as the first arm's, whether or not this run "
        "vouches (ruling L, on the fifth review round's F3: until then a download the interlock "
        "would hold back made this arm a `WARN`, so with the code named no line failed and no "
        "push was sent).",
        "the live side is this run's own decode at its best, its `checked` with no mismatch, no "
        "train missed and no call at a stop id its schedule lacks (ruling N), and the candidate "
        "is this run's decode as it is.",
        "the strongest live side the worker could hold is one in step that misses none and "
        "leaves no call at an absent stop id. So this run missing three or more running trains "
        "that are not ADDED, or leaving any call at a stop id its schedule lacks, does not "
        "vouch, and the clause gives this run's own counts alone, whatever production's counts "
        "read: ruling B's rule for the MISS witness is the stop witness's too.",
        "and then with the two contents, the first 16 hex digits of this run's download's "
        "content digest and of production's `generation.content`",
        "The fourth outside review's first case (production 4 checked, this run 5 of 8 with 3 "
        "missed) is a `FAIL` that does not vouch, and so are the two that were costs while the "
        "arm withheld its `FAIL`: the same four trains missing from both schedules and running "
        "in both bodies (4 beside 4), and a production that checks none (86 of 90 missed) "
        "beside this run's 3. Nothing is withheld from them now, so they are costs no longer.",
        "The rows that turn a `FAIL` into a `WARN` are asked in one order, the first that "
        "applies naming itself: the app's gate refuses the download, production's counts are "
        "of another generation, one publication on both sides.",
    ):
        assert sentence in monitor, sentence
    for gone in (
        "in place of the licence",
        "That has two costs",
        "each cost is a licence withheld",
        "(the second arm only) the interlock would hold the download back",
        "The first arm asks the same question before its licence",
        "gives both sides' `missed`",
        "the cost is a Redeploy waited for",
        "production's last decode as the live side",
        "So, production in step,",
        "The first arm need not ask it",
        # Ruling M's comparison of verdicts, which ruling N replaces in the rule.
        "its own stop witness is not past its threshold (ruling M)",
        "no train missed and its stop witness not past",
        "ruling M",
        # The second arm's strongest live side read by misses alone, before ruling N.
        "and the clause gives this run's `missed` alone",
        "Otherwise the clause gives this run's own counts: its misses,",
    ):
        assert gone not in monitor, gone


def test_another_archives_redeploy_answers_the_sixth_condition_for_that_archive():
    """Item 74 ("Open at the build"), and ruling 2 (item 10) after it. The cure is wanted where a
    process will not take a good publication, and there the sixth condition always fails, so for
    that archive it is weighed and not applied; for every other it applies. What decides is what
    a cold start would make of the refused bytes, which last_refresh_error says. And it is
    recorded where NJ Transit's decision is (item 1 (f) pins that record). Pinned whole, and to
    the runbook's end, so "under the same read before a deploy" is not left to stand alone."""
    runbook = _runbook()
    assert runbook.rstrip().endswith(_ANOTHER), runbook[-200:]
    assert runbook.count("under the same read before a deploy") == 1
    # The words it tells an operator to look for are the refusal's own.
    said = Path(public_archives.__file__).read_text(encoding="utf-8")
    assert "the build has none of these, and the schedule serving has:" in said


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


DESIGN = Path(__file__).resolve().parents[2] / "docs" / "design" / "static-refresh.md"

# Where the design still states the licence as a rule, each sentence and the mark that
# follows it (the sixth review round's F10: four sentences, and the fourth ruling's point 4,
# read as current where the design's convention marks an amended sentence at the sentence).
_SUPERSEDED = (
    " **Superseded 2026-12-12 by ruling L (Ben's decision, Claude's fifth pass on PR #165): "
)
_LICENCE_SENTENCES = (
    "that FAIL, in either words, is what licenses the runbook's Redeploy for NJ Transit's "
    "refresh, and nothing else does (4.10).",
    "licensed by a FAIL on `production:njt-schedule`, below, and not by `last_check` or by the "
    "operator's judgment alone (Amended 2026-11-28, fourth ruling, Q21).",
    "On a FAIL on `production:njt-schedule` the Redeploy goes ahead instead, whether or not a "
    "hold is in force, below (Amended 2026-11-28, fourth ruling, Q21).",
    "that FAIL, in either words, licenses the runbook's Redeploy for NJ Transit's refresh, and "
    "nothing else does (Amended 2026-11-28, fourth ruling, Q21).",
    "4. **The runbook's Redeploy for NJ Transit is licensed by the monitor's line.**",
)


def test_the_design_marks_each_sentence_that_stated_the_licence_superseded():
    """Ruling L in the design: every sentence that stated the licence as the rule carries the
    mark, at the sentence, so a session reading 4.6, 4.10, item 28 or the fourth ruling
    instead of the README reads it as withdrawn."""
    design = DESIGN.read_text(encoding="utf-8")
    for sentence in _LICENCE_SENTENCES:
        assert design.count(sentence) == 1, sentence
        assert sentence + _SUPERSEDED in design, sentence
