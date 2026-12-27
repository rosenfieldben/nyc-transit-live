"""contract-api: the envelope truths, under upstream manipulation, no browser.

Each scenario drives a REAL backend process against the simulator and asserts on
what /api/* actually serves. Where a hermetic test pins the same behavior one layer
down, the scenario names it, so a failure localizes fast: if the hermetic test is
also red the defect is in that unit, and if it is green the defect is in the
composite, which is the whole reason this tier exists. A few scenarios have no
hermetic counterpart and say so -- they are about a poll loop over time, which is
the thing a stub cannot be.

The waits are poll-until-predicate on observables, never sleeps. See
tests/contract/README.md for the four determinism rules this suite holds itself to.
"""

from __future__ import annotations

import hashlib
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from conftest import CONTRACT_TIMING
from upstream_sim import NJT_QUOTA_CANARY, SUBWAY_GROUPS, renamed_station


def _system(body: dict, name: str) -> dict:
    return body["systems"][name]


# ---------------------------------------------------------------------------
# C2: one railroad system freezes while its sibling keeps advancing
# ---------------------------------------------------------------------------


def test_mnr_outage_while_lirr_advances(contract_app):
    """A partial outage the aggregate envelope alone cannot express.

    Hermetic counterparts: backend/tests/test_api.py's per-system retention tests
    and tests/e2e/smoke.spec.js "C2a", which pin the same divergence against a
    stubbed cache and a stubbed API respectively. What only this tier can show is
    that a real poll loop, fed by a real socket that stopped updating, produces it.
    """
    app = contract_app
    app.sim.await_polls("MNR", 1)
    app.sim.await_polls("LIRR", 1)
    app.await_status(
        lambda s: s["feeds"].get("railroads", {}).get("fetched_at") is not None,
        "the first railroad poll to land",
    )
    trains_before = [t for t in app.get("/api/railroads")["data"] if t["system"] == "MNR"]
    assert trains_before, "MNR should be serving trains before its upstream goes down"

    # MNR's upstream stops answering while LIRR keeps publishing. Note which mode
    # this is: the sim can also serve a FROZEN feed (byte-identical 200s forever),
    # and that is deliberately NOT this scenario. A frozen feed still decodes, so
    # its per-system fetched_at keeps advancing and the block does not diverge at
    # all. What C2 is about is a system whose data is being CARRIED FORWARD, and
    # only a failure produces that.
    app.sim.set_mode("MNR", "error")
    app.sim.await_polls("MNR", 2)

    body = app.await_railroads(lambda r: r["systems"]["MNR"]["ok"] is False, "MNR to report failed")
    mnr, lirr = _system(body, "MNR"), _system(body, "LIRR")

    # THE PER-SYSTEM RULE: the envelope's fetched_at says "this poll ran", the
    # per-system block says "this system's data is this old", and they diverge
    # exactly when something is wrong. A partial failure is still a SUCCESSFUL
    # poll, so the envelope alone would report everything as current.
    assert lirr["ok"] is True
    assert lirr["fetched_at"] > mnr["fetched_at"], (
        f"LIRR should have advanced past failed MNR; "
        f"lirr={lirr['fetched_at']} mnr={mnr['fetched_at']}"
    )
    assert body["fetched_at"] >= lirr["fetched_at"]
    # Retained, not dropped: the data is still served, marked as carried forward,
    # which is the honest middle state between fresh and gone.
    assert mnr["retained_since"] is not None
    assert [t for t in body["data"] if t["system"] == "MNR"], (
        "MNR's last-known trains should still be served while retention holds"
    )


def test_a_failed_feed_keeps_reporting_after_the_retention_cap_empties_it(contract_app):
    """The retention cap drops the DATA and the block keeps reporting the outage.

    The distinction C2 is built on: a long-failed system reports ok=False with
    retained_since=None and no data at all, which is not the same as a system that
    is merely stale. Hermetic counterpart: backend/tests/test_api.py's retention
    cap tests. FEED_RETENTION_MAX_S is compressed to 20s by the harness, so this
    scenario costs seconds rather than the production ten minutes.
    """
    app = contract_app
    app.sim.await_polls("MNR", 1)
    app.await_status(
        lambda s: s["feeds"].get("railroads", {}).get("fetched_at") is not None,
        "the first railroad poll to land",
    )

    # An outright failure, not a freeze: retention is about data whose source
    # STOPPED ANSWERING.
    app.sim.set_mode("MNR", "error")
    app.sim.await_polls("MNR", 2)

    # THE MIDDLE STATE MUST BE OBSERVED, not assumed. Without this the closing
    # assertions are satisfied by a system that never entered retention at all:
    # retained_since is None both before retention starts and after the cap expires,
    # so the `emptied` predicate below would be true on its first evaluation and a
    # regression that dropped a failed system's data immediately would read as a
    # working retention cap.
    body = app.await_railroads(
        lambda r: r["systems"]["MNR"]["retained_since"] is not None,
        "MNR to enter retention: failed, but still carrying its last-known trains",
    )
    assert _system(body, "MNR")["ok"] is False
    assert _system(body, "LIRR")["ok"] is True, "one system's outage must not touch the other"
    retained_at = _system(body, "MNR")["retained_since"]
    assert [t for t in body["data"] if t["system"] == "MNR"], (
        "retention means the trains are STILL SERVED while the window holds"
    )

    # Past the cap, MNR's carried-forward trains are gone while its block remains.
    def emptied(_status: dict) -> bool:
        rail = app.get("/api/railroads")
        mnr = rail["systems"]["MNR"]
        return mnr["ok"] is False and mnr["retained_since"] is None

    app.await_status(
        emptied,
        "MNR's retention window to expire, dropping its data while its block keeps reporting",
        deadline_s=90,
    )
    # The window really elapsed rather than collapsing to nothing. Compared against
    # the compressed cap the harness configured, so this stays honest if that changes.
    held_for = time.time() - retained_at
    assert held_for >= float(CONTRACT_TIMING["FEED_RETENTION_MAX_S"]) * 0.5, (
        f"the retention window collapsed: data was carried for only {held_for:.1f}s "
        f"against a {CONTRACT_TIMING['FEED_RETENTION_MAX_S']}s cap"
    )
    rail = app.get("/api/railroads")
    assert not [t for t in rail["data"] if t["system"] == "MNR"], (
        "MNR trains should be gone once the retention cap expired"
    )
    assert [t for t in rail["data"] if t["system"] == "LIRR"], "LIRR must still be serving"


def test_recovery_clears_the_per_system_failure(contract_app):
    app = contract_app
    app.sim.await_polls("MNR", 1)
    app.sim.set_mode("MNR", "error")
    app.sim.await_polls("MNR", 2)
    down = app.await_railroads(
        lambda r: r["systems"]["MNR"]["ok"] is False,
        "MNR to report failed",
    )
    stalled_at = down["systems"]["MNR"]["fetched_at"]

    app.sim.set_mode("MNR", "live")
    app.await_railroads(
        lambda r: r["systems"]["MNR"]["ok"] is True,
        "MNR to recover once its upstream answers again",
    )
    mnr = app.get("/api/railroads")["systems"]["MNR"]
    assert mnr["retained_since"] is None
    # ADVANCED past where the outage stalled it, not merely non-None. Per-system
    # fetched_at is never written back to None once set, so "is not None" was true
    # before the outage, during it, and after -- it could not have caught a recovery
    # that flipped ok back to True while leaving the timestamp frozen.
    assert mnr["fetched_at"] > stalled_at, (
        f"recovery must move the system's own clock forward; "
        f"stalled at {stalled_at}, now {mnr['fetched_at']}"
    )
    assert [t for t in app.get("/api/railroads")["data"] if t["system"] == "MNR"], (
        "and it must be serving real trains again, not just reporting healthy"
    )


# ---------------------------------------------------------------------------
# The frozen upstream: what the composite deliberately does NOT notice
# ---------------------------------------------------------------------------


def test_a_frozen_upstream_leaves_every_liveness_signal_green(contract_app):
    """A stuck upstream is invisible to everything except feed_timestamp.

    This scenario pins a DECISION rather than a guarantee, and it is here because
    the decision is easy to reverse by accident. feeds/path.py's docstring states
    it outright: the bridge re-serves identical generations as a matter of course,
    so content sameness across polls is never treated as staleness, "here or
    anywhere downstream". The consequence is what this test measures. A frozen
    upstream keeps answering 200, so the fetch succeeds, so path_feeds reports
    ok=1, so fetched_at keeps advancing, so the page (which keys staleness on poll
    age) keeps every PATH marker bright while the trains sit at months-old
    positions. The map quietly lies and nothing in the stack objects.

    The sim's freeze is STRICTER than anything the real bridge produces: it holds
    the header timestamp still too, which the bridge would not. That is what makes
    the one surviving signal assertable.

    THE CONTENT-STALENESS HEURISTIC THIS ONCE PREDICTED HAS SHIPPED, and it keys on
    exactly the evidence named above. F1 added `feed-content-stale` to the
    `degraded` list /healthz publishes: routes/status.py names any cached ENDPOINT
    whose feed_age has reached FEED_STALE_AFTER_S, feed_age being fetched_at minus
    feed_timestamp, the gap this scenario grows. It reports per endpoint and never
    per subway line group, because feeds/subway.py folds the eight group headers
    with min() before the cache sees them.

    IT DOES NOT MOVE THE STATUS CODE. feed-content-stale is outside
    HEALTH_GATING_CODES, so `status` stays "pass" and the probe still answers 200.
    The status code decides whether a build may be promoted, and Railway stops
    reading it once the deployment is live (models.HEALTH_GATING_CODES carries the
    citation; a live container restarts on a process exit, never on this probe). A
    lagging upstream is a property of the world rather than of the build, so it has
    to reach a human without refusing the deploy. The contract monitor is the
    stricter reader, and the only one that sees a live deployment at all: it fails
    its run on any degraded code but two, subway-route-unmapped and njt-schedule-behind,
    which it WARNs on, and a third in one case: static-refresh-failing, a WARN in a run whose
    own njt-static line refused its download (Release 2, Step 2).

    THIS SCENARIO IS STILL GREEN THROUGHOUT, and that is not an oversight.
    FEED_STALE_AFTER_S is deliberately not overridable (cache.py), so a freeze
    started here would need 90 seconds of waiting to cross it, which this tier's
    budget cannot afford. What the assertions below measure is therefore unchanged:
    for the first 90 seconds a stuck upstream still moves no signal but
    feed_timestamp. The classification's own witness is
    test_stale_upstream_content_reaches_healthz_without_taking_the_app_down, which
    uses the simulator's `stale` mode to reach the same end state immediately.

    No hermetic counterpart, deliberately: the claim is about a whole poll loop
    against a socket that keeps answering, which is exactly what a stub cannot be.
    """
    app = contract_app
    app.sim.await_polls("PATH", 1)
    app.await_status(lambda s: (s.get("path_feeds") or {}).get("ok") == 1, "the first PATH poll")
    assert app.get("/api/path")["trains"], "PATH should be placing trains before the freeze"
    # The healthy baseline for the divergence assertion at the end. Sampling it here
    # rather than reasoning about it is the point: on a live feed feed_age_s is
    # already a few hundred milliseconds ABOVE age_s (the body is stamped before it
    # is fetched), so "feed_age_s > age_s" on its own is true of a healthy feed and
    # pins nothing at all.
    healthy_lag = app.status()["feeds"]["path"]["feed_age_s"]

    app.sim.set_mode("PATH", "frozen")
    # TWO polls, not one, before snapshotting. await_polls returns when the
    # SIMULATOR begins answering a request, which says nothing about the app having
    # ingested it; a single poll followed by a bare read can capture the last LIVE
    # generation, and every equality below would then compare two different bodies
    # and fail intermittently. The poller is sequential per source, so the sim
    # seeing a SECOND frozen fetch proves the first one was fully committed.
    app.sim.await_polls("PATH", 2)
    frozen_at = app.get("/api/path")

    # Three more polls of byte-identical bodies. Poll count, not elapsed time: the
    # claim is about what repeated FETCHES do, whatever the interval.
    app.sim.await_polls("PATH", 3)
    after = app.get("/api/path")

    assert after["fetched_at"] > frozen_at["fetched_at"], (
        "the poll loop must still be running; a frozen upstream is not a dead one"
    )
    assert after["feed_timestamp"] == frozen_at["feed_timestamp"], (
        "the frozen body's own timestamp is the one thing that does not move"
    )
    assert after["trains"] == frozen_at["trains"], "identical bodies must serve identical trains"

    # Every health signal the operator and the page have to work with: green.
    status = app.status()
    assert (status.get("path_feeds") or {}).get("ok") == 1
    assert (status.get("path_feeds") or {}).get("failed") == []
    assert status["feeds"]["path"]["last_error"] is None
    # /api/status carries both halves of the evidence side by side: age_s is the
    # poll age (near zero, the loop is healthy) and feed_age_s is the body's own age.
    # The assertion is on the MAGNITUDE of the gap, not its sign. The sign is true of
    # a healthy feed too; what only a frozen upstream produces is a gap that has
    # grown by roughly the elapsed polls, so this compares against the healthy
    # baseline plus the three polls waited above.
    lag = status["feeds"]["path"]["feed_age_s"]
    grown_by = lag - healthy_lag
    assert grown_by >= 3 * float(CONTRACT_TIMING["POLL_INTERVAL_S"]) * 0.5, (
        f"the frozen body's age should have outrun the poll age by roughly the three "
        f"polls waited; it grew by {grown_by:.1f}s (healthy lag {healthy_lag}s, now {lag}s)"
    )
    assert status["feeds"]["path"]["age_s"] < float(CONTRACT_TIMING["POLL_INTERVAL_S"]) * 2, (
        "the poll age must stay small: that is what makes this invisible to the page"
    )


# ---------------------------------------------------------------------------
# C3 + C2: one subway group serves an empty 200
# ---------------------------------------------------------------------------


def test_one_subway_group_served_empty_fails_while_survivors_advance(contract_app):
    """THE C3 PREMISE, end to end: ParseFromString(b"") SUCCEEDS.

    An empty 200 is not a transport error and not a decode exception; a lenient
    decoder reports it as a healthy feed with zero vehicles, which is how a whole
    line group can vanish from the map while every health signal stays green. C3
    made the parser strict about it. Hermetic counterparts: the negative-fixture
    tests in backend/tests/test_feeds*.py (via backend/tests/negatives.py) and
    tests/e2e/smoke.spec.js "C2c".
    """
    app = contract_app
    app.sim.await_polls("subway:BDFM", 1)
    app.await_status(
        lambda s: s["feeds"].get("subways", {}).get("fetched_at") is not None,
        "the first subway poll to land",
    )

    app.sim.set_mode("subway:BDFM", "empty")
    app.sim.await_polls("subway:BDFM", 2)

    body = app.get("/api/subways")
    assert _system(body, "BDFM")["ok"] is False, "an empty 200 must fail its group, not pass it"
    healthy = sorted(name for name, block in body["systems"].items() if block["ok"])
    # Exactly seven: one group was poisoned and there are eight. A >= bound would
    # leave room for a second group to fail as collateral, which is precisely the
    # one-group-failure-bleeding-into-another shape this scenario exists to catch.
    assert len(healthy) == 7, f"exactly the seven survivors should be ok, got {healthy}"
    assert _system(body, "ACE")["fetched_at"] > _system(body, "BDFM")["fetched_at"]

    # The error is recorded for the operator and does NOT clear on a later
    # successful poll of a sibling group, which is the false-green C4 fixed.
    status = app.status()
    assert status["subway_feeds"]["failed"] == ["BDFM"]


def test_the_poisoned_subway_group_recovers(contract_app):
    app = contract_app
    app.sim.await_polls("subway:BDFM", 1)
    app.sim.set_mode("subway:BDFM", "empty")
    app.await_status(
        lambda s: (s.get("subway_feeds") or {}).get("failed") == ["BDFM"],
        "the BDFM group to be reported failed",
    )

    app.sim.set_mode("subway:BDFM", "live")
    app.await_status(
        lambda s: (s.get("subway_feeds") or {}).get("failed") == [],
        "the BDFM group to recover once its upstream publishes again",
    )
    assert app.get("/api/subways")["systems"]["BDFM"]["ok"] is True


# ---------------------------------------------------------------------------
# C1: alert outages, partial and total
# ---------------------------------------------------------------------------


def test_one_alert_feed_down_is_visible_per_system(contract_app):
    """A partial alerts outage that the poll-level fields cannot show.

    Four of five feeds decoding is a SUCCESSFUL poll, so the envelope's fetched_at
    advances and a rider-facing marker keyed on it would stay green for hours.
    Hermetic counterparts: backend/tests/test_feeds_alerts.py's per-system health
    tests and tests/e2e/smoke.spec.js "C2d".
    """
    app = contract_app
    app.sim.await_polls("alerts:MNR", 1)
    # fetched_at, not `s["alerts"] is not None`: the alerts BLOCK exists from the
    # instant the app answers, because lifespan creates the cache entry, so the
    # obvious-looking predicate returns on its first evaluation and synchronises
    # nothing. fetched_at is what a completed poll actually sets.
    healthy = app.await_status(
        lambda s: (s.get("alerts") or {}).get("fetched_at") is not None,
        "the first alerts poll to land",
    )
    fetched_before = healthy["alerts"]["fetched_at"]

    app.sim.set_mode("alerts:MNR", "error")
    app.sim.await_polls("alerts:MNR", 2)

    status = app.await_status(
        lambda s: s["alerts"]["degraded_systems"] == ["MNR"],
        "MNR alone to be reported degraded",
    )
    # ADVANCED, not merely non-None. fetched_at is never written back to None once
    # set, so "is not None" was a precondition that held before the outage began and
    # could not have caught the regression its message names. What the claim needs is
    # that the envelope keeps calling this a successful poll WHILE one feed is down,
    # which only a moving fetched_at shows.
    assert status["alerts"]["fetched_at"] > fetched_before, (
        "a partial outage is still a successful poll: the envelope's fetched_at must "
        "keep advancing, which is exactly why the per-system block has to exist"
    )
    systems = app.get("/api/alerts")["systems"]
    assert systems["MNR"]["ok"] is False
    assert systems["subway"]["ok"] is True


def test_an_alert_expires_during_a_total_outage(contract_app):
    """C1's core claim: expiry is judged by the WINDOW, not by the last poll.

    With every alert feed down, the backend keeps serving its retained index. An
    alert whose active_period has closed must still drop out of that index, because
    a served_at stamped at response-build time is fresh BY CONSTRUCTION and would
    otherwise present an expired alert as current. Hermetic counterpart:
    backend/tests/test_feeds_alerts.py's merge_alert_generations tests.
    """
    app = contract_app
    # Publish alerts that expire a few seconds out, then let the app ingest them, EVERY SYSTEM'S.
    # A cycle asks the six at once, and this window can be set while one is under way: the feeds
    # it had already asked hold alerts that end in an hour, which no outage outlives. So the wait
    # is for a fetch of each since the window was set, not for the subway's alone. (Until Release
    # 2's Step 4c it was the subway's, and the scenario could time out on any commit; since then
    # an assignment starts a cycle at once, so a cold start holds more of them.)
    app.sim.alerts_end_in_s = 8.0
    every_feed = [key for key in app.sim.feeds if key.startswith("alerts:")] + ["njt:alerts"]
    served = {key: app.sim.fetches(key) for key in every_feed}
    app.await_status(
        lambda _s: (
            all(app.sim.fetches(key) > served[key] for key in every_feed)
            and len(app.get("/api/alerts")["alerts"]) > 0
        ),
        "every alert feed to be fetched with the short window, and an active alert ingested",
    )

    # Now take EVERY alert feed down. Nothing new can arrive; the only thing that
    # may change the index is the passage of the alerts' own window.
    #
    # SIX SYSTEMS SINCE 15b, and NJ Transit's is not keyed like the other five: it
    # is POSTed behind a token, so it lives at "njt:alerts" beside its sibling
    # realtime route rather than under the alerts: prefix. The contract app runs
    # WITH NJT credentials, so njt is in the active feed set and a total outage
    # that left it up would not be total. This list is hand-written against
    # feeds.active_alert_feeds on purpose, the same coupling the poll registry's
    # fixture guard uses: a seventh alert feed must fail here rather than quietly
    # make this scenario about a partial outage.
    every_system = ["LIRR", "MNR", "bus", "ferry", "njt", "subway"]
    for system in every_system:
        app.sim.set_mode("njt:alerts" if system == "njt" else f"alerts:{system}", "error")
    app.await_status(
        lambda s: sorted(s["alerts"]["degraded_systems"]) == every_system,
        "every alert system to report degraded",
    )

    app.await_status(
        lambda _s: app.get("/api/alerts")["alerts"] == [],
        "the retained alerts to drop out as their active window closes, with every feed down",
        deadline_s=90,
    )


# ---------------------------------------------------------------------------
# C5: static publications
# ---------------------------------------------------------------------------


def _sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _held(status: dict, archive: str) -> dict:
    """The generation readers hold for `archive`, as /api/status names it; {} while none is.

    A SCENARIO THAT SAYS A DOWNLOAD WAS PROMOTED, OR REFUSED, READS IT HERE, by the sha256 of
    the bytes the simulator served, and not from last_promoted_at. That field was the instant
    of a download's rename; since Release 2 (Step 1 for NJ Transit, Step 4a for the rest) it is
    the instant the held generation was assigned (the design's 3.5), and since Step 4b a start
    assigns a usable cache before it has asked upstream anything ("Open at the build", item
    65). So it is set, and a wait on it passes, before any download is decided."""
    return (status["static_archives"].get(archive) or {}).get("generation") or {}


def _checked(entry: dict) -> tuple[str | None, str | None]:
    """What an archive's last check did, and what started it."""
    return entry["last_check"], entry["last_check_trigger"]


def _renamed(table: str, old: str, new: str) -> str:
    """A stops table with every row named `old` named `new`, and nothing else changed: the
    smallest republication a rider can see."""
    assert f",{old}," in table, f"no stop is named {old!r}"
    return table.replace(f",{old},", f",{new},")


def test_a_rejected_publication_keeps_the_cached_archive_serving(harness):
    """C5's promise against a real download over a real socket.

    Two app lifetimes over one data directory: a start over a cache whose publisher has
    since put up garbage. The first boot writes a real archive, and the file is then
    backdated past any age a start ever cared about. The second boot serves it, whatever
    its age (Release 2, Step 4b; "Open at the build", item 65), and the refresh worker's
    first check, due at once, downloads the garbage upstream is now publishing and
    refuses it.

    Hermetic counterpart:
    backend/tests/test_static_shared.py::test_loader_serves_the_cache_when_a_publication_is_rejected,
    which injects a transfer. This one makes the app fetch the bad bytes itself.
    """
    with harness.launch() as app:
        app.await_status(
            lambda s: s["subway_static"] == "ready",
            "a good publication to warm the subway",
        )
        stops_before = app.get("/api/subway-stops")
    archive = harness.data_dir / "gtfs_static" / "gtfs_subway.zip"
    good_bytes = archive.read_bytes()
    assert good_bytes, "the first boot should have written a real archive"

    harness.age_archives()
    harness.sim.set_publication("subway", "headers-only-stops")

    with harness.launch() as app:
        # WAIT FOR THE WARMUP TO FINISH, NOT ONLY FOR THE REJECTION. The rejection is the
        # refresh worker's, which gates nothing until every warmup has ended its first
        # attempt, so the group has left "loading" by then and the second clause holds with
        # the first. It is kept from when the download was the warmup's own, counted failed
        # before the group was set ready: read the moment the count ticked, the status was
        # "loading" on CI on 2026-11-01 (run 41320189758, an npm-only branch) and twice on
        # 2026-11-07 (run 42332034546). A group that went "failed" instead still fails the
        # assertion below.
        app.await_status(
            lambda s: (
                s["static_archives"].get("subway", {}).get("failed_downloads", 0) >= 1
                and s["subway_static"] != "loading"
            ),
            "the bad publication to be rejected and the subway warmup to settle",
        )
        status = app.status()
        entry = status["static_archives"]["subway"]
        # NO DOWNLOAD REPLACED THE CACHE: the generation held was built from the bytes the last
        # lifetime left. Until Release 2, Step 4a last_promoted_at was the instant of a
        # download's rename and read null here; it is the instant the held generation was
        # assigned now (the design's 3.5), so the claim is read from the generation itself.
        assert entry["generation"]["sha256"] == hashlib.sha256(good_bytes).hexdigest(), (
            "the garbage must never have been promoted"
        )
        assert entry["last_promoted_at"] == entry["generation"]["promoted_at"]
        assert "stops.txt" in entry["last_download_error"], entry["last_download_error"]
        # The worker's check asked for it and refused it, and the start itself asked for
        # nothing: one download in the first lifetime, one in this one.
        assert _checked(entry) == ("refused", "timer")
        assert harness.sim.fetches("subway") == 2

        # THE PROMISE: the group keeps serving, from the archive it already had.
        assert status["subway_static"] == "ready"
        assert app.get("/api/subway-stops") == stops_before

    # BYTE-IDENTICAL on disk, which is the claim a "still serving" assertion alone
    # would not make: a rewritten-but-valid archive would pass that and fail this.
    assert archive.read_bytes() == good_bytes


def _stations_and_index(app) -> dict[str, list[str]]:
    """Every served station id with the routes the routes-per-station index gives it:
    the station count and the index together, the two things an unreadable trips.txt
    used to take down (the index is built from trips.txt and stop_times.txt)."""
    return {stop["id"]: stop["routes"] for stop in app.get("/api/subway-stops")}


def test_an_unreadable_trips_publication_never_costs_a_station_and_the_next_one_lands(harness):
    """A02 against a real download over a real socket, in three app lifetimes over one
    data directory (each start serves the cache and its first check meets what upstream
    publishes then, as above).

    1. A good publication warms the subway: the stations and their routes index.
    2. The cache ages and upstream now publishes a trips.txt holding one byte that is
       not UTF-8. The staged download is refused at validation, by member, and the
       group serves the cache it had: the same stations, the same index, the same
       bytes on disk. Before claude/a02-publication-validation the validator never
       opened trips.txt, so this publication was promoted and every warmup attempt
       after it failed reading trips.txt: no subway at all, for the cache's life.
    3. Upstream publishes a healthy archive again, one station renamed, and the next
       start's first check promotes it: the new name, and still the same stations and
       index. RENAMED, because the first publication served again is the cache's own bytes,
       which a check reads as unchanged and promotes nothing of.

    Hermetic counterpart: backend/tests/test_static_data.py::
    test_a_bad_publication_between_good_ones_never_interrupts_the_subway.
    """
    with harness.launch() as app:
        app.await_status(
            lambda s: s["subway_static"] == "ready", "a good publication to warm the subway"
        )
        served = _stations_and_index(app)
    assert served and any(served.values()), "the good publication should give stations an index"
    archive = harness.data_dir / "gtfs_static" / "gtfs_subway.zip"
    good_bytes = archive.read_bytes()

    harness.age_archives()
    harness.sim.set_publication("subway", "unreadable-trips")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["static_archives"].get("subway", {}).get("failed_downloads", 0) >= 1,
            "the staged download of the unreadable publication to be refused",
        )
        app.await_status(
            lambda s: s["subway_static"] == "ready", "the cached archive to keep serving"
        )
        entry = app.status()["static_archives"]["subway"]
        # The generation held, not last_promoted_at, as in the test above (3.5).
        assert entry["generation"]["sha256"] == hashlib.sha256(good_bytes).hexdigest(), (
            "an unreadable publication must never be promoted"
        )
        assert entry["last_promoted_at"] == entry["generation"]["promoted_at"]
        assert _checked(entry) == ("refused", "timer")
        error = entry["last_download_error"]
        assert error.startswith("invalid archive: trips.txt is not readable"), error
        assert _stations_and_index(app) == served, "no station and no index entry may drop"
    assert archive.read_bytes() == good_bytes

    stops = harness.sim.archives["subway"].members["stops.txt"]
    harness.sim.republish("subway", {"stops.txt": _renamed(stops, "238 St", "238 St North")})
    harness.sim.set_publication("subway", "good")
    healthy = harness.sim.archive_body("subway")
    with harness.launch() as app:
        app.await_status(
            lambda s: _held(s, "subway").get("sha256") == _sha256(healthy),
            "the healthy publication to be promoted by the next start's first check",
        )
        app.await_status(lambda s: s["subway_static"] == "ready", "the subway to be ready on it")
        entry = app.status()["static_archives"]["subway"]
        assert entry["last_download_error"] is None
        assert _checked(entry) == ("promoted", "timer")
        assert _stations_and_index(app) == served
        assert {s["id"]: s["name"] for s in app.get("/api/subway-stops")}["103"] == "238 St North"
    # And on disk, where the next start finds it.
    assert archive.read_bytes() == healthy


def test_damaged_subway_geometry_degrades_on_a_cold_start_and_is_refused_over_lines(harness):
    """THE TWO-MODE RULE end to end, the operator's ruling on the A02 branch's review:
    geometry stays decorative. Three app lifetimes over one data directory.

    1. A cold start (every deploy is one) on a publication whose shapes.txt will not
       inflate: promoted, ready, every station and its routes served, no route lines,
       /api/status names shapes.txt as a degraded member with the parser's reason, and
       /healthz carries subway-lines-degraded on a 200. Refusing it would have left no
       subway at all.
    2. A healthy publication at the next start replaces it, by that start's first check: the
       lines are back and nothing is degraded, on either surface.
    3. A later publication, its shapes.txt damaged the same way, now over a cache that draws
       (2026-09-05's F08): refused, the cached lines keep serving. A LATER ONE, since a
       damaged copy of the publication already serving lists its healthy names, CRC-32s and
       sizes, which are what a check compares (`content`, the design's 3.1): it reads as
       unchanged, and there is nothing to refuse.

    Hermetic counterparts: backend/tests/test_static_data.py's two-mode tests.
    """
    harness.sim.set_publication("subway", "damaged-shapes")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["subway_static"] == "ready", "a cold start on damaged geometry to serve"
        )
        served = _stations_and_index(app)
        assert served and any(served.values()), "every station and its routes serve"
        assert app.get("/api/subway-routes") == [], "and no route line is drawn"
        entry = app.status()["static_archives"]["subway"]
        damaged = harness.sim.archive_body("subway")
        assert entry["generation"]["sha256"] == _sha256(damaged), "the download was promoted"
        assert entry["last_download_error"] is None
        assert _checked(entry) == ("promoted", "cold-start")
        assert list(entry["degraded_members"]) == ["shapes.txt"]
        assert entry["degraded_members"]["shapes.txt"].startswith("shapes.txt is not readable")
        health = app.healthz()
        assert health["status"] == "pass", health
        assert "subway-lines-degraded" in health["degraded"], health

    harness.age_archives()
    harness.sim.set_publication("subway", "good")
    healthy = harness.sim.archive_body("subway")
    with harness.launch() as app:
        app.await_status(
            lambda s: _held(s, "subway").get("sha256") == _sha256(healthy),
            "the healthy publication to be promoted by the next start's first check",
        )
        app.await_status(lambda s: s["subway_static"] == "ready", "the subway to be ready on it")
        lines = app.get("/api/subway-routes")
        assert lines, "the healthy publication draws its lines"
        entry = app.status()["static_archives"]["subway"]
        assert entry["degraded_members"] == {}
        assert _checked(entry) == ("promoted", "timer")
        assert "subway-lines-degraded" not in app.healthz()["degraded"]
        assert _stations_and_index(app) == served

    cached = (harness.data_dir / "gtfs_static" / "gtfs_subway.zip").read_bytes()
    harness.age_archives()
    stops = harness.sim.archives["subway"].members["stops.txt"]
    harness.sim.republish("subway", {"stops.txt": _renamed(stops, "238 St", "238 St North")})
    harness.sim.set_publication("subway", "damaged-shapes")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["static_archives"].get("subway", {}).get("failed_downloads", 0) >= 1,
            "the damaged geometry to be refused over the cache that draws",
        )
        app.await_status(lambda s: s["subway_static"] == "ready", "the cache to keep serving")
        entry = app.status()["static_archives"]["subway"]
        # The generation held is the cache's, read there and not from last_promoted_at, which
        # since Release 2, Step 4a is the instant it was assigned (3.5).
        assert entry["generation"]["sha256"] == hashlib.sha256(cached).hexdigest()
        assert entry["last_promoted_at"] == entry["generation"]["promoted_at"]
        error = entry["last_download_error"]
        assert error.startswith("invalid archive: shapes.txt is not readable"), error
        assert _checked(entry) == ("refused", "timer")
        assert entry["degraded_members"] == {}
        assert app.get("/api/subway-routes") == lines, "the cached lines keep drawing"


def test_the_station_complexes_ride_the_real_warmup_to_the_stops_endpoint(contract_app):
    """claude/subway-hub-definition, end to end over a real socket: the simulator
    publishes an archive whose transfers.txt is the MTA's own table cut to the 1/7/S
    capture's stations, the real warmup reads it, and /api/subway-stops serves
    complex_id on every station.

    What only this tier can say is that the new required member reaches the endpoint
    through the real env wiring and the real warmup, rather than through a state the
    hermetic tests assign by hand. Times Square's three stops in this capture (127 on
    the 1/2/3, 725 on the 7, 902 on the shuttle) come back as one complex, and a stop
    the table joins to nothing comes back alone, by its own id.

    Hermetic counterparts: backend/tests/test_static_data.py's complex table on the
    full committed archive, and test_api.py's endpoint tests."""
    app = contract_app
    app.await_status(
        lambda s: s["subway_static"] == "ready",
        "the subway static group to reach ready from a simulator archive",
    )
    stops = {stop["id"]: stop for stop in app.get("/api/subway-stops")}
    assert stops, "a ready subway group must place stations"
    assert all(stop["complex_id"] for stop in stops.values()), "a loaded index names every station"
    assert {stops[sid]["complex_id"] for sid in ("127", "725", "902")} == {"127"}
    # 103 is 238 St on the 1, which the MTA's table joins to nothing.
    assert stops["103"]["complex_id"] == "103"


def test_finding_4_cold_start_stays_failed_then_heals(harness):
    """Third-audit finding 4, against the real warmup and its real retry schedule.

    A headers-only stops.txt is structurally perfect and parses to nothing. Before
    C5 the subway warmup promoted exactly that to "ready" forever: no station on the
    map, nothing retrying. With DATA_DIR empty there is no cache to fall back on, so
    this is the cold start, and the assertion that matters is the NEGATIVE one.

    Hermetic counterpart:
    backend/tests/test_static_shared.py::test_finding_4_headers_only_stops_never_reaches_ready.
    """
    harness.sim.set_publication("subway", "headers-only-stops")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["subway_static"] == "failed",
            "the subway static group to report failed on a headers-only publication",
        )
        # It is failed-and-RETRYING, not failed-and-stopped: the compressed rungs
        # (1s, 2s, 3s) mean several attempts happen inside this wait, and none of
        # them may promote. await_polls IS the retry assertion -- it raises naming
        # the upstream if the warmup ever stops asking -- so there is no follow-up
        # `fetches > first` check here; one would be true by construction on every
        # path that reaches it and would read as an independent check that is not.
        harness.sim.await_polls("subway", 2)
        assert app.status()["subway_static"] == "failed", (
            "a retry must not promote an archive that parses to nothing"
        )
        # NOTHING WAS PROMOTED, read where a promotion lands: the cache file. The third fetch
        # has begun by here, so at least two downloads have been refused. last_promoted_at is
        # null whenever nothing is held, which the status above already says.
        assert not (harness.data_dir / "gtfs_static" / "gtfs_subway.zip").exists(), (
            "a refused download must leave no cache behind"
        )

        # A corrected upstream heals it without a redeploy.
        harness.sim.set_publication("subway", "good")
        app.await_status(
            lambda s: s["subway_static"] == "ready",
            "the group to heal once upstream publishes a real archive",
        )
        assert app.get("/api/subway-stops"), "healing must actually place stations"


def test_a_rotted_railroad_cache_is_refused_at_the_check_and_both_systems_serve(harness):
    """THE CACHED CHECK IS THE PUBLICATION GATE (claude/static-rule-siblings, D2), with a
    cache placed on disk before the process starts, which is what rot looks like to the
    next boot: LIRR's cache is the unreadable-trips publication's bytes (a byte that is
    not UTF-8 in trips.txt), with a fresh mtime. The check runs the gate, refuses it by
    member, treats it as absent, and the warmup downloads the good publication: one
    LIRR download, and LIRR and Metro-North both serve.

    Before D2 the check was the light validator, which never opened trips.txt, so the
    cache was "usable" with no download, the load raised reading it, and LIRR went down
    for the cache's life: through the gather with Metro-North beside it before D1, alone
    after D1 (its residual arm discards the cache, and a partial ready is never retried,
    F06/A05).

    Hermetic counterpart: backend/tests/test_static_shared.py::
    test_a_cache_unreadable_deep_in_a_required_member_is_refused_at_the_check.
    """
    static = harness.data_dir / "gtfs_static"
    static.mkdir(parents=True, exist_ok=True)
    cache = static / "gtfs_lirr.zip"
    cache.write_bytes(harness.sim.archives["lirr"].bodies["unreadable-trips"])
    good = harness.sim.archive_body("lirr")
    with harness.launch() as app:
        app.await_status(
            lambda s: _held(s, "railroad_LIRR").get("sha256") == _sha256(good),
            "the good LIRR publication to replace the refused cache",
        )
        app.await_status(lambda s: s["railroad_static"] == "ready", "the railroad group")
        assert harness.sim.fetches("lirr") == 1, "refused at the check: exactly one download"
        assert {stop["system"] for stop in app.get("/api/railroad-stops")} == {"LIRR", "MNR"}
        assert app.status()["static_archives"]["railroad_LIRR"]["last_download_error"] is None
        assert "gtfs_lirr.zip is unusable (trips.txt is not readable as CSV" in app.log(
            limit=200_000
        )
    assert cache.read_bytes() == good


# ---------------------------------------------------------------------------
# Release 2, Step 4b: the five public archives refresh in the running process
# ---------------------------------------------------------------------------
#
# The scenarios above restart the app to have it meet another publication. These do not: one
# process, its refresh period compressed from an hour to seconds (PUBLIC_REFRESH_PERIOD_S), and
# upstream moving under it. What only this tier can show is the whole exchange over a socket:
# the validators a publisher sent coming back to it, a 304 costing no body, and a table served
# from another publication with no restart.
#
# NOTHING HERE ASSERTS static-refresh-failing IS ABSENT. Its age arm is three periods, six
# seconds at these, so a machine that stalls the worker for that long raises it rightly.

# /api/status's key for each public archive, beside this simulator's.
_PUBLIC = {
    "subway": "subway",
    "railroad_LIRR": "lirr",
    "railroad_MNR": "mnr",
    "path": "path",
    "ferry": "ferry",
}

# The gate's reason for each "headers-only-stops" publication used below, as /api/status words it.
_NO_DOCKS = "invalid archive: stops.txt yielded no usable docks"
_NO_STOPS = "invalid archive: stops.txt yielded no usable stops"
# And the refresh's own, of an archive every gate passes (public_archives.refuse_a_loss).
_NO_PATH_LINES = (
    "invalid archive: the build has none of these, and the schedule serving has: "
    "routes, lines drawn"
)


def _await_all_held(app) -> dict[str, dict]:
    """Every public archive's generation once all five hold one, by /api/status's keys."""
    status = app.await_status(
        lambda s: all(_held(s, archive) for archive in _PUBLIC),
        "the five public archives to hold a generation after a cold start",
    )
    return {archive: _held(status, archive) for archive in _PUBLIC}


def test_an_unchanged_archives_check_is_a_304_and_costs_no_body(harness):
    """WHAT AN HOUR COSTS WHEN NOTHING CHANGED, the ordinary case (Q2; the design's 3.2): each of
    the five publishers is asked again on the timer, with the validators it sent, answers 304,
    and nothing the process holds moves. Counted at both ends of the socket: /api/status says
    the check received 0 body bytes, and the simulator says the only body it ever sent for the
    archive is the cold start's.

    TWO OF THE PUBLISHERS SEND LESS THAN THE OTHERS HERE, so that each conditional header is, for
    one archive, all that stands between a check and a body: PATH sends its date and no tag, and
    the ferry a weak tag and no date.

    Hermetic counterpart: backend/tests/test_public_refresh.py::
    test_a_304_is_unchanged_with_no_body_read_and_nothing_built.
    """
    path_date = harness.sim.archive_validators("path").last_modified
    harness.sim.set_validators("path", etag=None, last_modified=path_date)
    harness.sim.set_validators("ferry", etag='W/"ferry-1"', last_modified=None)
    with harness.launch(PUBLIC_REFRESH_PERIOD_S="2") as app:
        held = _await_all_held(app)
        for archive, key in _PUBLIC.items():
            sent = harness.sim.archive_validators(key)
            assert (held[archive]["etag"], held[archive]["last_modified"]) == sent, archive

        # TWO CHECKS EACH, so that what a 304 leaves behind is enough for the next one.
        def twice_unchanged(status: dict) -> bool:
            return all(
                harness.sim.archive_counts(key)["not_modified"] >= 2
                and _checked(status["static_archives"][archive]) == ("unchanged", "timer")
                for archive, key in _PUBLIC.items()
            )

        status = app.await_status(twice_unchanged, "two unchanged timer checks of all five")
        for archive, key in _PUBLIC.items():
            entry = status["static_archives"][archive]
            assert entry["last_check_body_bytes"] == 0, archive
            assert entry["last_refresh_error"] is None and entry["failed_downloads"] == 0, archive
            assert entry["consecutive_failures"] == 0, archive
            assert entry["next_check_at"] > entry["last_checked_at"], archive
            # The same generation, its assignment's instant included: nothing was built again.
            assert entry["generation"] == held[archive], archive
            counts = harness.sim.archive_counts(key)
            assert counts["requests"] == counts["not_modified"] + 1, (archive, counts)
            assert counts["body_bytes"] == len(harness.sim.archive_body(key)), (archive, counts)


def test_a_republished_archive_is_served_with_no_restart(harness):
    """THE STEP'S PROMISE TO A RIDER: the LIRR republishes, one station renamed, and the next
    GET of the stations names it, in the process that was serving the old name. Until Step 4b
    that took a deploy.

    ONE ARCHIVE MOVES AND NO OTHER, its sibling included: Metro-North's generation was assigned
    in one statement with the LIRR's at the cold start, and shares its warmup group and its
    endpoint.

    Hermetic counterpart: backend/tests/test_public_refresh.py::
    test_a_200_of_other_content_is_promoted_whole.
    """

    def jamaica(app) -> str:
        stops = app.get("/api/railroad-stops")
        return next(s["name"] for s in stops if (s["system"], s["id"]) == ("LIRR", "102"))

    with harness.launch(PUBLIC_REFRESH_PERIOD_S="2") as app:
        before = _await_all_held(app)
        first = harness.sim.archive_body("lirr")
        assert jamaica(app) == "Jamaica"
        # An unchanged check first, so that what follows is a running timer meeting a change.
        app.await_status(
            lambda s: _checked(s["static_archives"]["railroad_LIRR"]) == ("unchanged", "timer"),
            "a check of the LIRR's archive before it changes",
        )

        stops = harness.sim.archives["lirr"].members["stops.txt"]
        harness.sim.republish("lirr", {"stops.txt": _renamed(stops, "Jamaica", "Jamaica Station")})
        second = harness.sim.archive_body("lirr")
        status = app.await_status(
            lambda s: _held(s, "railroad_LIRR")["sha256"] == _sha256(second),
            "the republished LIRR archive to be promoted",
        )
        # THE NEXT GET.
        assert jamaica(app) == "Jamaica Station"

        entry = status["static_archives"]["railroad_LIRR"]
        now_held = entry["generation"]
        assert (now_held["etag"], now_held["last_modified"]) == (
            harness.sim.archive_validators("lirr")
        ), "the identity names the response its bytes came in"
        assert now_held["content"] != before["railroad_LIRR"]["content"]
        assert now_held["promoted_at"] > before["railroad_LIRR"]["promoted_at"]
        assert entry["last_download_error"] is None and entry["degraded_members"] == {}
        cache = harness.data_dir / "gtfs_static" / "gtfs_lirr.zip"
        assert cache.read_bytes() == second, "a later start finds the new publication"

        # THE NEW VALIDATORS ARE THE ONES SENT NEXT: the check after it is a 304 again, and the
        # simulator has sent the LIRR's two bodies once each.
        matched = harness.sim.archive_counts("lirr")["not_modified"]
        app.await_status(
            lambda s: (
                harness.sim.archive_counts("lirr")["not_modified"] > matched
                and _checked(s["static_archives"]["railroad_LIRR"]) == ("unchanged", "timer")
            ),
            "the check after the promotion to be unchanged",
        )
        assert harness.sim.archive_counts("lirr")["body_bytes"] == len(first) + len(second)

        # NO RESTART, AND NOTHING ELSE MOVED: the process this scenario launched is the one
        # answering, and the other four are the generations it assigned at its start.
        assert app.process.poll() is None
        after = app.status()
        for archive in _PUBLIC:
            if archive != "railroad_LIRR":
                assert _held(after, archive) == before[archive], archive


def test_a_refused_republication_leaves_the_old_table_serving_and_reaches_healthz(harness):
    """THE FERRY REPUBLISHES SOMETHING THAT DRAWS NO DOCK, and goes on publishing it. Every check
    refuses it by the gate's own words, the docks riders have stay as they were in the process
    and on disk, and the third refusal in a row tells an operator, on a /healthz that still
    answers 200: a publisher's bad archive is no reason to refuse a build that is serving.

    THEN THE FERRY TAKES IT BACK, and the count ends at the first good check, which is a 304:
    no refusal moved the validators the app sends, so they are still the serving archive's.

    Hermetic counterparts: backend/tests/test_public_refresh.py::
    test_a_gates_failure_is_refused_with_its_reason and backend/tests/test_refresh_worker.py::
    test_healthz_names_the_code_when_any_one_archive_has_an_arm.
    """

    def ferry(status: dict) -> dict:
        return status["static_archives"]["ferry"]

    with harness.launch(PUBLIC_REFRESH_PERIOD_S="2") as app:
        held = _await_all_held(app)
        docks = app.get("/api/ferry-stops")
        assert docks, "the ferry should be serving docks before its archive goes bad"
        good = harness.sim.archive_body("ferry")

        harness.sim.set_publication("ferry", "headers-only-stops")
        first = app.await_status(
            lambda s: ferry(s)["last_check"] == "refused", "the ferry's bad archive to be refused"
        )
        entry = ferry(first)
        assert _checked(entry) == ("refused", "timer")
        assert entry["last_refresh_error"] == entry["last_download_error"] == _NO_DOCKS
        assert entry["last_check_body_bytes"] == len(harness.sim.archive_body("ferry"))
        assert entry["failed_downloads"] == entry["consecutive_failures"] >= 1

        third = app.await_status(
            lambda s: ferry(s)["consecutive_failures"] >= 3, "three refusals in a row"
        )
        entry = ferry(third)
        assert entry["failed_downloads"] == entry["consecutive_failures"]
        # Read by ARM: at this period the age arm raises the same code about as soon.
        assert "failures" in entry["refresh_failing"], entry
        health = app.await_healthz(
            lambda h: "static-refresh-failing" in h.get("degraded", []),
            "the ferry's refusals to reach the readiness probe",
        )
        assert health["status"] == "pass" and "reasons" not in health, health
        assert _answer(app, "/healthz")[0] == 200, "told to an operator, and gating nothing"

        # THE OLD TABLE, STILL SERVING: the generation, the answer and the file.
        assert entry["generation"] == held["ferry"]
        assert app.get("/api/ferry-stops") == docks
        assert (harness.data_dir / "gtfs_static" / "gtfs_ferry.zip").read_bytes() == good
        # The other four were asked on the same timer throughout, and none of them moved.
        for archive in _PUBLIC:
            assert _held(third, archive) == held[archive], archive
            if archive != "ferry":
                assert third["static_archives"][archive]["failed_downloads"] == 0, archive

        harness.sim.set_publication("ferry", "good")
        back = app.await_status(
            lambda s: ferry(s)["last_check"] == "unchanged", "the ferry's good archive again"
        )
        entry = ferry(back)
        assert entry["last_check_body_bytes"] == 0, "the validators sent are the serving archive's"
        assert entry["consecutive_failures"] == 0 and "failures" not in entry["refresh_failing"]
        assert entry["generation"] == held["ferry"]


def test_a_republication_that_draws_no_line_is_refused_and_paths_lines_stay(harness):
    """PATH REPUBLISHES A shapes.txt CUT TO ITS HEADER, every other table whole ("Open at the
    build", item 75). Each member is there and reads, so no gate of a cold start's refuses it,
    and until item 75 the next check took it: within the hour a map that drew PATH's lines had
    none, /healthz passing with nothing named. Now the check is `refused`, says what would have
    gone, and the lines are answered as they were: status, headers and bytes.

    A START ON THE SAME BYTES STILL LOADS THEM, which is why the refusal is a refresh's alone:
    with nothing to keep, stations without lines are better than neither.

    Hermetic counterpart: backend/tests/test_public_refresh.py::
    test_a_publication_that_would_take_a_layer_from_riders_is_refused.
    """

    def lines(app) -> tuple[int, dict[str, str], bytes]:
        status, headers, body = _answer(app, "/api/path-routes")
        return status, {k: v for k, v in headers.items() if k != "date"}, body

    def path(status: dict) -> dict:
        return status["static_archives"]["path"]

    with harness.launch(PUBLIC_REFRESH_PERIOD_S="2") as app:
        held = _await_all_held(app)
        before = lines(app)
        # The bare URL, revalidated by what it was built from (Step 4c, item 78).
        assert before[0] == 200 and before[1]["cache-control"] == "no-cache"
        assert before[1]["x-static-generations"] == f"path={held['path']['content'][:16]}"
        assert all(route["shape"] for route in json.loads(before[2])) and len(before[2]) > 1000

        shapes = harness.sim.archives["path"].members["shapes.txt"]
        harness.sim.republish("path", {"shapes.txt": shapes.splitlines(keepends=True)[0]})
        entry = path(
            app.await_status(
                lambda s: path(s)["last_check"] == "refused", "PATH's lineless archive refused"
            )
        )
        assert _checked(entry) == ("refused", "timer")
        assert entry["last_refresh_error"] == entry["last_download_error"] == _NO_PATH_LINES
        assert entry["last_check_body_bytes"] == len(harness.sim.archive_body("path"))
        assert entry["generation"] == held["path"]
        assert lines(app) == before

    # The start with nothing held, on those bytes.
    (harness.data_dir / "gtfs_static" / "gtfs_path.zip").unlink()
    with harness.launch() as app:
        app.await_status(lambda s: s["path_static"] == "ready", "PATH to load the same bytes")
        assert app.get("/api/path-stops") and app.get("/api/path-routes") == []


# Step 4c: each public archive's two tables, its envelope and a board's path, by /api/status's key.
_ANSWERS = {
    "subway": ("subway", "/api/subways", "/api/subway-arrivals/"),
    "railroad_LIRR": ("railroad", "/api/railroads", "/api/railroad-arrivals/LIRR/"),
    "railroad_MNR": ("railroad", "/api/railroads", "/api/railroad-arrivals/MNR/"),
    "path": ("path", "/api/path", "/api/path-arrivals/"),
    "ferry": ("ferry", "/api/ferry", "/api/ferry-arrivals/"),
}
_RAILROADS = ("railroad_LIRR", "railroad_MNR")


def _named(headers: dict[str, str]) -> dict[str, str]:
    """X-Static-Generations as {archive: stamp}, in the header's order."""
    return dict(part.split("=") for part in headers["x-static-generations"].split(", "))


def test_each_public_archives_answers_follow_its_swap_by_its_stamp(harness):
    """STEP 4c'S PROMISE TO AN OPEN PAGE, at the tier where the swap is a publisher's: each of the
    five public archives renames a station in turn, the worker promotes it, and every answer built
    from it names the new schedule, refuses or revalidates the old one's `g`, and leaves the other
    four's answers where they were ("Open at the build", items 78 to 82, 84 and 94).

    Before the swap and after it: the bare URL revalidated, the live `g` kept for the hour, any
    other revalidated; the envelope, the board and AlertFeed naming the schedule; and a board asked
    under another's stamp 409. A railroad board is also asked with the pair the page on main asks
    by: taken on its own half, whatever the other system's half says, before a swap of either.

    Hermetic counterparts: backend/tests/test_static_stamp.py and test_static_live_state.py; the
    page's half is tests/contract/reload.contract.spec.js."""
    with harness.launch(PUBLIC_REFRESH_PERIOD_S="2") as app:
        held = _await_all_held(app)
        now = {archive: held[archive]["content"][:16] for archive in _PUBLIC}
        boards: dict[str, str] = {}
        for archive, (family, _, board) in _ANSWERS.items():
            stop = next(
                s
                for s in app.get(f"/api/{family}-stops")
                if family != "railroad" or archive == f"railroad_{s['system']}"
            )
            boards[archive] = f"{board}{urllib.parse.quote(stop['id'])}"

        def rows_follow() -> None:
            """Every envelope, and AlertFeed for each system that has alerts, names `now`."""
            for archive, (_, envelope, _) in _ANSWERS.items():
                app.await_status(
                    lambda _s, a=archive, e=envelope: (
                        app.get(e).get("static_generations", {}).get(a) == now[a]
                    ),
                    f"{envelope} to name {archive}'s schedule as {now[archive]}",
                )
                if archive != "path":
                    app.await_status(
                        lambda _s, a=archive: (
                            app.get("/api/alerts").get("static_generations", {}).get(a) == now[a]
                        ),
                        f"/api/alerts to name {archive}'s schedule as {now[archive]}",
                    )

        def every_answer_names_now() -> None:
            for archive, (family, _, _) in _ANSWERS.items():
                of = _RAILROADS if family == "railroad" else (archive,)
                g, names = "-".join(now[a] for a in of), {a: now[a] for a in of}
                for table in ("stops", "routes"):
                    path = f"/api/{family}-{table}"
                    code, bare, body = _answer(app, path)
                    assert (code, bare["cache-control"]) == (200, "no-cache"), path
                    assert list(_named(bare).items()) == list(names.items()), path
                    code, live, same = _answer(app, f"{path}?g={g}")
                    assert (code, live["cache-control"]) == (200, "public, max-age=3600"), path
                    assert (live["etag"], same) == (bare["etag"], body), path
                    code, other, _ = _answer(app, f"{path}?g={'0' * 16}")
                    assert (code, other["cache-control"]) == (200, "no-cache"), path
                    assert _named(other) == names, path
                own = {"static_generations": {archive: now[archive]}}.items()
                for asked in ("", f"?g={now[archive]}"):
                    assert own <= app.get(f"{boards[archive]}{asked}").items(), archive

        def the_pair(archive: str, *halves: dict[str, str]) -> list[int]:
            """What the archive's board answers a pair whose halves are read from each of these."""
            return [
                _answer(app, f"{boards[archive]}?g={'-'.join(h[a] for a in _RAILROADS)}")[0]
                for h in halves
            ]

        rows_follow()
        every_answer_names_now()
        for archive, key in _PUBLIC.items():
            was = dict(now)
            _, before, _ = _answer(app, f"/api/{_ANSWERS[archive][0]}-stops")
            harness.sim.set_publication(key, "renamed")
            status = app.await_status(
                lambda s, a=archive: _held(s, a)["content"][:16] != was[a],
                f"{archive}'s renamed archive to be promoted",
            )
            now[archive] = _held(status, archive)["content"][:16]
            rows_follow()
            every_answer_names_now()

            stops = app.get(f"/api/{_ANSWERS[archive][0]}-stops")
            _, new_name = renamed_station(harness.sim.archives[key].members)
            assert new_name in {stop["name"] for stop in stops}, "the live table is the new one"
            request = urllib.request.Request(
                f"{app.base_url}/api/{_ANSWERS[archive][0]}-stops",
                headers={"if-none-match": before["etag"], "accept-encoding": "identity"},
            )
            with urllib.request.urlopen(request, timeout=10) as resp:
                assert resp.status == 200, "the replaced schedule's validator matches nothing"
            code, headers, body = _answer(app, f"{boards[archive]}?g={was[archive]}")
            assert (code, headers["cache-control"]) == (409, "no-store"), archive
            assert _named(headers) == {archive: now[archive]}, archive
            assert set(json.loads(body)) == {"detail"}, archive
            if archive in _RAILROADS:
                # main's page, before it follows the swap and after: its own system's half decides.
                other = next(a for a in _RAILROADS if a != archive)
                assert the_pair(archive, was, now) == [409, 200], archive
                assert the_pair(other, was, now) == [200, 200], archive
        assert app.process.poll() is None, "with no restart"


def test_metro_north_refused_at_boot_recovers_with_no_restart(harness):
    """ONE RAILROAD DOWN AT THE START IS NO LONGER DOWN UNTIL THE NEXT DEPLOY (F06, A05; "Open at
    the build", item 64). Metro-North publishes a stops.txt that parses to nothing while the app
    starts. The LIRR serves, which makes the railroad group ready and ends its warmup, and the
    refresh worker goes on trying Metro-North alone, on the warmups' rungs, until upstream
    publishes a real archive. Then its stations are on the map, in the same process.

    Before Step 4b nothing asked again: a partial ready was never retried.

    Hermetic counterpart: backend/tests/test_refresh_worker.py::
    test_a_system_that_failed_at_boot_is_tried_on_the_rungs_until_it_loads.
    """

    def systems(app) -> set[str]:
        return {stop["system"] for stop in app.get("/api/railroad-stops")}

    harness.sim.set_publication("mnr", "headers-only-stops")
    with harness.launch() as app:
        app.await_status(lambda s: s["railroad_static"] == "ready", "the LIRR alone to be ready")
        assert systems(app) == {"LIRR"}
        # And its two answers name the one schedule they are built from (Step 4c, item 79), so the
        # page that takes them has Metro-North still to ask for.
        alone = _held(app.status(), "railroad_LIRR")["content"][:16]
        for table in ("stops", "routes"):
            assert _named(_answer(app, f"/api/railroad-{table}")[1]) == {"railroad_LIRR": alone}
        # THREE ASKED: the warmup's one, and the worker's, which is what a process that has given
        # up on Metro-North never makes.
        harness.sim.await_fetched("mnr", 3)
        status = app.status()
        lirr = _held(status, "railroad_LIRR")
        assert lirr and _held(status, "railroad_MNR") == {}
        entry = status["static_archives"]["railroad_MNR"]
        assert entry["failed_downloads"] >= 2 and entry["last_download_error"] == _NO_STOPS
        assert entry["last_check"] is None, "a refresh check is of a generation, and it holds none"
        assert systems(app) == {"LIRR"}

        harness.sim.set_publication("mnr", "good")
        good = harness.sim.archive_body("mnr")
        status = app.await_status(
            lambda s: _held(s, "railroad_MNR").get("sha256") == _sha256(good),
            "Metro-North's real archive to be loaded",
        )
        assert systems(app) == {"LIRR", "MNR"}, "the next GET has Metro-North's stations"
        both = {
            "railroad_LIRR": alone,
            "railroad_MNR": _held(status, "railroad_MNR")["content"][:16],
        }
        for table in ("stops", "routes"):
            assert _named(_answer(app, f"/api/railroad-{table}")[1]) == both
        app.await_status(
            lambda _s: app.get("/api/railroads").get("static_generations") == both,
            "the railroads' envelope to name Metro-North's schedule, which an open page asks for",
        )
        assert app.process.poll() is None, "with no restart"
        entry = status["static_archives"]["railroad_MNR"]
        assert _checked(entry) == ("promoted", "cold-start"), "its first check is its assignment"
        assert entry["last_download_error"] is None and entry["failed_downloads"] == 0
        # The LIRR was neither asked again nor assigned again for it.
        assert harness.sim.fetches("lirr") == 1
        assert _held(status, "railroad_LIRR") == lirr


# ---------------------------------------------------------------------------
# 15a: NJ Transit, the first credentialed upstream
# ---------------------------------------------------------------------------
#
# Four scenarios, and the last two are a MATCHED PAIR that has to be read
# together. NJ Transit answers a dead token with HTTP 500 and
# {"errorMessage":"Invalid token."} rather than 401 or 403, so "re-mint on an
# invalid token" and "re-mint on any 500" look identical from one direction. The
# expiry scenario proves the app heals from the first; the control proves it does
# NOT treat the second the same way. Either one alone is satisfied by the wrong
# implementation.


def test_njt_cold_start_serves_stops_and_reports_ready(contract_app):
    """The ordinary path, end to end over a real socket: mint, POST, validate, serve.

    Worth a scenario of its own even though it asserts nothing exotic, because
    every part of it is new in 15a and none of it is exercised anywhere else at
    this tier: a POST upstream, a credential exchange, a token riding as a form
    field, and a validator built for a feed with no calendar.txt and no
    feed_info.txt. A hermetic test can pin each piece; only this can pin that the
    real app, with real env wiring, reaches ready.

    Hermetic counterparts: backend/tests/test_njt_auth.py (the token dance) and
    backend/tests/test_njt_static.py (the validators and indexes).
    """
    app = contract_app
    app.await_status(
        lambda s: s["njt_static"] == "ready",
        "the NJ Transit static group to reach ready from a simulator archive",
    )
    stops = app.get("/api/njt-stops")
    assert stops, "a ready NJT group must place stations"
    by_id = {stop["id"]: stop for stop in stops}
    # The two identity stops the probe named, carried end to end.
    assert "New York" in by_id["109"]["name"]
    assert "Newark" in by_id["112"]["name"]
    # NO wheelchair KEY, unlike /api/ferry-stops. NJ Transit publishes no
    # accessibility data, and the marker must not invent a False that a client
    # would read as an affirmative "not accessible".
    assert "wheelchair" not in by_id["109"]

    # ONE MINT for a healthy cold start. Not two: the single-flight cache means the
    # loader's one attempt takes one token, and nothing re-mints when nothing is
    # rejected. Asserted on getToken POSTS RECEIVED, not on tokens issued: a refused
    # mint costs the same against a rate limit as a successful one, and the issued
    # count cannot see one.
    assert app.sim.mint_requests() == 1, (
        f"a healthy cold start should POST getToken once, got {app.sim.mint_requests()}"
    )
    assert app.sim.gtfs_requests() == 1, "and should fetch the archive exactly once"

    status = app.status()
    assert status["njt_static"] == "ready"
    # The C5 archive block comes free with staged_fetch, and its presence here is
    # the proof the NJT download went through the SAME staged pipeline as every
    # other archive rather than a private path beside it.
    assert status["static_archives"]["njt"]["last_promoted_at"] is not None
    assert status["static_archives"]["njt"]["last_download_error"] is None


def test_njt_not_configured_makes_no_request_and_leaves_the_app_healthy(harness):
    """No credentials: a distinct state, zero network, nothing else disturbed.

    THE NEGATIVE IS THE ASSERTION. An unconfigured deployment must not mint, must
    not fetch, and must not enter a retry loop that would do either on a schedule.
    The mint counter staying at zero is what says so, and it is checked AFTER
    another system has demonstrably finished warming, so it is a statement about a
    running app rather than about an app that had not got round to it yet.

    Hermetic counterpart:
    backend/tests/test_njt_auth.py::test_absent_credentials_never_reach_the_transport.
    """
    # Emptied rather than removed: the launch env is a merge over os.environ, so a
    # developer running this suite with real NJT credentials in their own shell
    # would otherwise leak them into the scenario and make it configured.
    with harness.launch(NJT_USERNAME="", NJT_PASSWORD="") as app:
        app.await_status(
            lambda s: s["njt_static"] == "not-configured",
            "the NJ Transit group to report not-configured with no credentials",
        )
        # A DIFFERENT WAIT, on a different system, is what makes the zero below
        # mean something: the app has been up long enough to warm an unrelated
        # static group, so "NJT never asked for anything" is not just "NJT has not
        # asked yet".
        app.await_status(
            lambda s: s["subway_static"] == "ready",
            "the subway group to warm, proving the app ran while NJT stayed silent",
        )
        assert app.sim.mints() == 0, "an unconfigured deployment must never mint a token"
        assert app.sim.fetches("njt") == 0, (
            "an unconfigured deployment must never fetch the archive"
        )

        # The endpoint answers, empty, uncacheable. NOT a 503: nothing is coming, so
        # promising data would lie.
        assert app.get("/api/njt-stops") == []
        # And the rest of the app is entirely unaffected, which is the other half
        # of the claim.
        assert app.get("/api/subway-stops"), "the subway layer must be untouched by NJT's absence"


def test_njt_bad_publication_stays_failed_then_heals(harness):
    """Finding 4, NJT edition: a headers-only stops.txt must never reach ready.

    Structurally perfect, parses to nothing. The app must reject it, keep retrying
    on the rung schedule, report failed honestly, stay healthy overall, and heal
    without a redeploy once upstream publishes something real.

    Hermetic counterpart:
    backend/tests/test_njt_static.py::test_headers_only_stops_fails_validation.
    """
    harness.sim.set_publication("njt", "headers-only-stops")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["njt_static"] == "failed",
            "the NJT group to report failed on a headers-only publication",
        )
        # Failed-and-RETRYING, not failed-and-stopped. await_fetched IS the retry
        # assertion: it names the upstream and fails if the warmup ever stops asking.
        harness.sim.await_fetched("njt", 2)
        assert app.status()["njt_static"] == "failed", (
            "a retry must not promote an archive that parses to nothing"
        )
        assert app.status()["static_archives"]["njt"]["last_promoted_at"] is None
        assert "stops.txt" in app.status()["static_archives"]["njt"]["last_download_error"]

        # RETRIES DO NOT RE-MINT. The token is still good, so the cache hands the
        # same one to every attempt; a loader that minted per attempt would burn
        # through the account's ten mints a day during any upstream outage.
        assert app.sim.mint_requests() == 1, (
            f"repeated failed attempts must reuse one token, got "
            f"{app.sim.mint_requests()} getToken POSTs"
        )

        # The app is not sick. NJT failing is one layer degraded, not an outage.
        assert app.get("/api/subway-stops")

        harness.sim.set_publication("njt", "good")
        app.await_status(
            lambda s: s["njt_static"] == "ready",
            "the group to heal once upstream publishes a real archive",
        )
        assert app.get("/api/njt-stops"), "healing must actually place stations"


# ---------------------------------------------------------------------------
# 15c: the route lines, and the publication that carries none
# ---------------------------------------------------------------------------

# The isotropic degree basis the geometry is judged in, WRITTEN OUT HERE rather than
# imported from backend/route_geometry.py. Importing it would make this scenario
# agree with the code it is testing by construction: a sign error in the module's
# own distance would cancel out and the assertion would still pass. Twelve lines of
# independent arithmetic is the cheaper half of that trade.
#
# cos(40.7 degrees), New York's latitude: a degree of longitude is that much shorter
# than a degree of latitude here, so comparing raw degree deltas without it makes
# east-west error read as smaller than it is.
_COS_LAT = 0.7581

# The station-to-line tolerance, stated as the same 0.0025 the hermetic golden uses
# (route_geometry.COVER_DIST, about 275 m in the latitude direction). The simulator's
# shapes trace the stops vertex for vertex, so the real distance here is zero and
# this is a ceiling rather than a fitted value; it is written as the golden's number
# so the two tiers are asking one question.
_ON_THE_LINE = 0.0025


def _iso_distance_to_segment(point, start, end) -> float:
    """Distance from `point` to the segment start..end, in isotropic degrees."""
    px, py = (point[1] - start[1]) * _COS_LAT, point[0] - start[0]
    qx, qy = (end[1] - start[1]) * _COS_LAT, end[0] - start[0]
    span = qx * qx + qy * qy
    if span == 0:
        return (px * px + py * py) ** 0.5
    t = max(0.0, min(1.0, (px * qx + py * qy) / span))
    dx, dy = px - t * qx, py - t * qy
    return (dx * dx + dy * dy) ** 0.5


def _distance_to_polylines(point, polylines) -> float:
    """The closest approach of `point` to any segment of any of `polylines`."""
    best = float("inf")
    for line in polylines:
        for start, end in zip(line, line[1:]):
            best = min(best, _iso_distance_to_segment(point, start, end))
    return best


def test_njt_route_lines_pass_through_the_stations_their_trips_call_at(contract_app):
    """THE GEOMETRY AND THE STATIONS DESCRIBE ONE RAILROAD, end to end.

    /api/njt-routes is built from shapes.txt by a chain nothing short of this tier
    runs whole: a credentialed POST for the archive, the bounded shapes parse, the
    simplifier, the distance dedup, and the endpoint's warming gate. The claim that
    survives all of it is the one a rider would notice failing: every station a
    route's trips call at lies ON the line drawn for that route.

    WHAT THIS SCENARIO CANNOT CATCH, and the first draft of this docstring claimed it
    could. A route/shape join that CROSSED two routes is undetectable here, because
    the simulator publishes s1 and s13 along the same corridor and both routes call at
    the same three stops: measured, a build that hands route 1 route 13's polylines
    and vice versa passes this scenario and fails four hermetic tests, worst pair
    1.11908 against the 0.0025 tolerance. A dedup that discarded the wrong variant is
    likewise unmeasurable, since each route here keeps exactly one. Both belong to
    backend/tests/test_njt_static.py, over a fixture with eleven real routes and four
    branching ones, and the credit is theirs.

    What IS this tier's own is that the whole chain runs and its output still lines
    up with the stations: a shapes parse that silently dropped rows would shorten the
    polyline and move a station off it, and only a real archive over a real socket
    exercises the parse at all.

    Hermetic counterparts: backend/tests/test_njt_static.py's
    _check_stations_sit_on_their_routes over the committed fixture, and
    backend/tests/test_route_geometry.py for the dedup itself.
    """
    app = contract_app
    app.await_status(
        lambda s: s["njt_static"] == "ready",
        "the NJ Transit static group to reach ready from a simulator archive",
    )
    routes = app.get("/api/njt-routes")
    assert routes, "a ready NJT group whose publication carries shapes must serve lines"
    by_route = {route["route"]: route for route in routes}
    # Both routes the simulator publishes trips for, and only those: shapes.txt also
    # carries s99, referenced by no trip, and decision (b) of this phase is that the
    # parse never reads it. A route that appeared here from an unreferenced shape
    # would be a route the map draws and no train ever runs on.
    assert sorted(by_route) == ["1", "13"], routes

    # The feed's own colours, carried verbatim, and text_color null on both because
    # NJ Transit publishes it empty on every route. A client that printed text on
    # `color` has to compute its own ink; the endpoint documents that and this is
    # what makes the documentation checkable.
    assert by_route["1"]["color"] == "EF3E42"
    assert by_route["1"]["text_color"] is None
    assert by_route["1"]["name"] == "Northeast Corridor"

    served_stops = app.get("/api/njt-stops")
    stops = {stop["id"]: stop for stop in served_stops}
    # WHICH STATIONS EACH ROUTE SERVES IS READ OFF THE ENDPOINT, not restated here.
    # /api/njt-stops merges the routes-per-station index (H5) onto every marker, and
    # that index is derived from the same trips table the geometry is joined through,
    # so a simulator whose trips drift takes this assertion with it instead of leaving
    # it agreeing with a list nobody updated. The first draft did restate the ids
    # inline under a comment claiming otherwise.
    calls: dict[str, list[str]] = {}
    for stop in served_stops:
        for route_id in stop["routes"]:
            calls.setdefault(route_id, []).append(stop["id"])
    assert sorted(calls) == ["1", "13"], calls
    assert all(len(ids) == 3 for ids in calls.values()), calls
    for route_id, stop_ids in calls.items():
        polylines = by_route[route_id]["polylines"]
        assert polylines, f"route {route_id} reached the endpoint with nothing to draw"
        assert all(len(line) >= 2 for line in polylines), "a one-point line draws nothing"
        # EVERY PUBLISHED ROW SURVIVED. The simulator publishes three points per
        # shape and the simplifier keeps all three (the middle one is 0.0124 off the
        # chord, fifty times the epsilon), so a parse that dropped a row would show
        # up as a shorter polyline here before it showed up as a station off its line.
        assert [len(line) for line in polylines] == [3], polylines
        for stop_id in stop_ids:
            stop = stops[stop_id]
            distance = _distance_to_polylines((stop["lat"], stop["lon"]), polylines)
            assert distance <= _ON_THE_LINE, (
                f"{stop['name']} is {distance:.5f} from every polyline of route "
                f"{route_id}, past the {_ON_THE_LINE} tolerance: the line served and "
                f"the stations served do not describe the same railroad"
            )


def test_njt_publication_without_shapes_is_promoted_cold_and_refused_over_lines(harness):
    """DECISION (a) OF THIS PHASE, at the tier where it can be a whole publication.

    shapes.txt is deliberately OUT of njt_static._REQUIRED_MEMBERS: route lines are
    additive, so a publication that drops it must still place stations, still serve
    trains, and still report READY, with an empty routes list rather than a failure.
    That is a real divergence from the PATH and ferry loaders, which both list their
    own shapes.txt among the members they read and cannot degrade around, and the
    simulator's "no-shapes" publication exists to make the divergence expressible.

    THE EMPTY LIST IS NOT THE INTERESTING HALF. /api/njt-routes serves [] for a
    failed load and for an unconfigured deployment too, so an empty list on its own
    says nothing. What this asserts is empty ROUTES beside a ready STATUS and served
    STATIONS, which is the combination no other state produces.

    NAMED, and REFUSED OVER LINES THAT DRAW (the operator's ruling on
    claude/static-rule-siblings, 2026-10-16, the subway's behaviour): an absent
    shapes.txt is a failure of the member's gate like an unreadable one, promotable when
    nothing is lost. So, in three app lifetimes over one data directory:

    1. A cold start (every deploy) on it: ready, stations and trains served, no route
       line, promoted, and /api/status names shapes.txt degraded with the gate's words.
    2. A good publication at the next start draws the lines and clears it.
    3. The publication without shapes.txt again, over that cache: refused, the lines
       keep drawing, the refusal named. D3 had promoted it here too.

    Hermetic counterparts: backend/tests/test_njt_static.py's two-mode tests, case
    "absent".
    """
    absent = "shapes.txt is absent from the publication"
    harness.sim.set_publication("njt", "no-shapes")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["njt_static"] == "ready",
            "a publication with no shapes.txt to still reach ready",
        )
        stations = sorted(stop["id"] for stop in app.get("/api/njt-stops"))
        assert stations, "a publication with no geometry still places stations"
        assert app.get("/api/njt-routes") == [], (
            "a publication with no shapes.txt has no lines to draw, and that is a "
            "served answer rather than a failure"
        )
        # AND NOT AS A QUIET DEGRADATION EITHER: the archive was promoted, so nothing
        # downstream is waiting for a retry that will fix it.
        entry = app.status()["static_archives"]["njt"]
        assert entry["last_promoted_at"] is not None and entry["last_download_error"] is None
        assert entry["degraded_members"] == {"shapes.txt": absent}

        # AND THE REST OF NJ TRANSIT IS UNTOUCHED, which is what "additive" has to
        # mean if it means anything: the realtime side keeps polling and serving
        # while the static side has no geometry to offer. Waited for rather than
        # read on the spot, because the static group reaches ready before the first
        # realtime poll lands and /api/njt-trains answers 503 until it does.
        app.await_status(
            lambda s: s["feeds"].get("njt", {}).get("fetched_at") is not None,
            "the first NJ Transit realtime poll to land alongside a geometry-less static load",
        )
        assert "trains" in app.get("/api/njt-trains")
        assert app.status()["njt_static"] == "ready"

    # THE HEAL IS A LATER START HERE, because each lifetime of this tier lasts seconds: a
    # running process re-checks NJ Transit since Release 2, Step 1, but its refresh worker's
    # first check comes one timer period, six hours, after the cold start's assignment. So
    # the good publication is picked up by the next lifetime, which serves the cache whatever
    # its age and has the worker check it at the trains poll's first decode ("Open at the
    # build", item 65).
    #
    # THE PERIOD IS COMPRESSED FOR THE INTERLOCK (Q21). The simulator runs four trains a decode
    # can check, one short of the five it judges by, so the worker cannot tell whether the
    # trains are on the good publication and holds it for one timer period before promoting it.
    harness.age_archives()
    harness.sim.set_publication("njt", "good")
    with harness.launch(NJT_REFRESH_PERIOD_S="4") as app:
        # THE GENERATION HELD, NOT last_promoted_at: since Release 2, Step 1 that is the
        # instant the held generation was assigned (the design's 3.5), set as soon as the
        # cached archive is, so it no longer says a download was promoted. A generation
        # whose lines draw does.
        app.await_status(
            lambda s: (
                (s["static_archives"].get("njt", {}).get("generation") or {}).get(
                    "degraded_members"
                )
                == {}
            ),
            "the good publication to be promoted over the archive without lines",
        )
        app.await_status(lambda s: s["njt_static"] == "ready", "NJ Transit on it")
        assert app.status()["static_archives"]["njt"]["degraded_members"] == {}
        good = app.status()["static_archives"]["njt"]["generation"]["sha256"]
        lines = app.get("/api/njt-routes")
        assert lines, "a good publication draws its lines"

    harness.age_archives()
    harness.sim.set_publication("njt", "no-shapes")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["static_archives"].get("njt", {}).get("failed_downloads", 0) >= 1,
            "the publication without shapes.txt to be refused over lines that draw",
        )
        app.await_status(lambda s: s["njt_static"] == "ready", "the cache to keep serving")
        entry = app.status()["static_archives"]["njt"]
        # NO DOWNLOAD REPLACED THE CACHE: the generation held is the good publication the
        # last lifetime promoted, built from the cache at this start. Until Release 2, Step 1
        # last_promoted_at was the instant of a download's rename and read null here; it is
        # the instant the held generation was assigned now (the design's 3.5), so the claim
        # is read from the generation itself. The equality below is 3.5's definition of the
        # field and catches its override lost: the download record reads null here.
        assert entry["generation"]["sha256"] == good
        assert entry["last_promoted_at"] == entry["generation"]["promoted_at"]
        assert entry["last_download_error"] == f"invalid archive: {absent}"
        assert _checked(entry) == ("refused", "timer")
        assert entry["degraded_members"] == {}
        assert app.get("/api/njt-routes") == lines, "the lines riders had keep drawing"
        assert sorted(stop["id"] for stop in app.get("/api/njt-stops")) == stations


def test_damaged_njt_geometry_degrades_on_a_cold_start_and_is_refused_over_lines(harness):
    """THE TWO-MODE RULE FOR NJ TRANSIT'S shapes.txt (claude/static-rule-siblings, D3),
    end to end, in three app lifetimes over one data directory, the subway scenario's
    shape. The publication's shapes.txt is PRESENT and unreadable: its DEFLATE stream is
    damaged, so reading it raises zlib.error (A02b's shape).

    1. A cold start (every deploy) on it: promoted, every station served, no route
       line, and /api/status names shapes.txt degraded with the gate's words. Never
       dark over decoration; this is what 15c did, now named.
    2. A good publication at the next start brings the lines back and clears it.
    3. A later publication, its shapes.txt damaged the same way, over that cache: refused, the
       lines keep drawing, the refusal named. Never worse than what riders have; under 15c
       such a publication was promoted here too, and the lines were gone for the cache's
       life. A LATER ONE for the reason the subway's scenario gives: a damaged copy of the
       publication already serving reads as unchanged.

    Hermetic counterparts: backend/tests/test_njt_static.py::
    test_a_shapes_txt_that_draws_nothing_is_promoted_and_named_on_a_cold_start and
    test_a_shapes_txt_that_draws_nothing_is_refused_over_lines_that_draw.
    """
    harness.sim.set_publication("njt", "damaged-shapes")
    with harness.launch() as app:
        app.await_status(lambda s: s["njt_static"] == "ready", "NJ Transit on a cold start")
        entry = app.status()["static_archives"]["njt"]
        assert entry["last_promoted_at"] is not None and entry["last_download_error"] is None
        assert list(entry["degraded_members"]) == ["shapes.txt"]
        assert entry["degraded_members"]["shapes.txt"].startswith("shapes.txt is not readable")
        stations = sorted(stop["id"] for stop in app.get("/api/njt-stops"))
        assert stations, "damaged geometry costs no station"
        assert app.get("/api/njt-routes") == []

    harness.age_archives()
    harness.sim.set_publication("njt", "good")
    # The period compressed for the interlock's hold, as in the test above.
    with harness.launch(NJT_REFRESH_PERIOD_S="4") as app:
        # The generation held, not last_promoted_at, as in the test above (3.5).
        app.await_status(
            lambda s: (
                (s["static_archives"].get("njt", {}).get("generation") or {}).get(
                    "degraded_members"
                )
                == {}
            ),
            "the good publication to be promoted at the next start",
        )
        app.await_status(lambda s: s["njt_static"] == "ready", "NJ Transit on it")
        assert app.status()["static_archives"]["njt"]["degraded_members"] == {}
        good = app.status()["static_archives"]["njt"]["generation"]["sha256"]
        lines = app.get("/api/njt-routes")
        assert lines, "a good publication draws its lines"
        assert sorted(stop["id"] for stop in app.get("/api/njt-stops")) == stations

    harness.age_archives()
    stops = harness.sim.archives["njt"].members["stops.txt"]
    harness.sim.republish("njt", {"stops.txt": _renamed(stops, "Hoboken", "Hoboken Terminal")})
    harness.sim.set_publication("njt", "damaged-shapes")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["static_archives"].get("njt", {}).get("failed_downloads", 0) >= 1,
            "the damaged publication to be refused over lines that draw",
        )
        app.await_status(lambda s: s["njt_static"] == "ready", "the cache to keep serving")
        entry = app.status()["static_archives"]["njt"]
        # No download replaced the cache: the held generation is the good one, read from
        # the generation as in the test above (last_promoted_at redefined, 3.5).
        assert entry["generation"]["sha256"] == good
        assert entry["last_promoted_at"] == entry["generation"]["promoted_at"]
        assert entry["last_download_error"].startswith(
            "invalid archive: shapes.txt is not readable"
        )
        assert _checked(entry) == ("refused", "timer")
        assert entry["degraded_members"] == {}
        assert app.get("/api/njt-routes") == lines, "the lines riders had keep drawing"
        assert sorted(stop["id"] for stop in app.get("/api/njt-stops")) == stations


def _railroad_index(app, system: str) -> dict[str, list[str]]:
    return {
        stop["id"]: stop["routes"]
        for stop in app.get("/api/railroad-stops")
        if stop["system"] == system
    }


def test_a_damaged_railroad_index_degrades_on_a_cold_start_and_is_refused_over_one(harness):
    """THE TWO-MODE RULE FOR THE RAILROADS' stop_times.txt (claude/static-rule-siblings,
    D3), which feeds only the routes-per-station index, in the same three lifetimes. LIRR
    publishes a stop_times.txt whose DEFLATE stream is damaged.

    1. Cold: LIRR is promoted and serves every stop with an empty index, and /api/status
       names stop_times.txt degraded. Before D3 the publication gate parsed the member
       strictly, so this publication was refused and LIRR was off the map on a cold start.
    2. A good publication at the next start builds the index and clears it, by that start's
       first check.
    3. A later publication, its stop_times.txt damaged the same way, over that cache: refused,
       and the index keeps serving. A LATER ONE for the reason the subway's scenario gives: a
       damaged copy of the publication already serving reads as unchanged.

    Hermetic counterparts: backend/tests/test_railroad_static.py::
    test_a_stop_times_that_cannot_index_is_promoted_and_named_on_a_cold_start and
    test_a_stop_times_that_cannot_index_is_refused_over_a_cache_that_serves.
    """
    harness.sim.set_publication("lirr", "damaged-stop-times")
    with harness.launch() as app:
        app.await_status(lambda s: s["railroad_static"] == "ready", "the railroads, cold")
        entry = app.status()["static_archives"]["railroad_LIRR"]
        damaged = harness.sim.archive_body("lirr")
        assert entry["generation"]["sha256"] == _sha256(damaged), "the download was promoted"
        assert entry["last_download_error"] is None
        assert _checked(entry) == ("promoted", "cold-start")
        assert list(entry["degraded_members"]) == ["stop_times.txt"]
        assert entry["degraded_members"]["stop_times.txt"].startswith(
            "stop_times.txt is not readable"
        )
        stops = _railroad_index(app, "LIRR")
        assert stops, "a damaged index costs no stop"
        assert not any(stops.values()), "and the index is what it costs"
        assert any(_railroad_index(app, "MNR").values()), "Metro-North is untouched"

    harness.age_archives()
    harness.sim.set_publication("lirr", "good")
    healthy = harness.sim.archive_body("lirr")
    with harness.launch() as app:
        app.await_status(
            lambda s: _held(s, "railroad_LIRR").get("sha256") == _sha256(healthy),
            "the good LIRR publication to be promoted by the next start's first check",
        )
        app.await_status(lambda s: s["railroad_static"] == "ready", "the railroads on it")
        entry = app.status()["static_archives"]["railroad_LIRR"]
        assert entry["degraded_members"] == {}
        assert _checked(entry) == ("promoted", "timer")
        index = _railroad_index(app, "LIRR")
        assert any(index.values()), "a good publication builds the index"

    cached = (harness.data_dir / "gtfs_static" / "gtfs_lirr.zip").read_bytes()
    harness.age_archives()
    stops = harness.sim.archives["lirr"].members["stops.txt"]
    harness.sim.republish("lirr", {"stops.txt": _renamed(stops, "Jamaica", "Jamaica Station")})
    harness.sim.set_publication("lirr", "damaged-stop-times")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["static_archives"].get("railroad_LIRR", {}).get("failed_downloads", 0) >= 1,
            "the damaged publication to be refused over an index that serves",
        )
        app.await_status(lambda s: s["railroad_static"] == "ready", "the cache to keep serving")
        entry = app.status()["static_archives"]["railroad_LIRR"]
        # The generation held is the cache's, read there and not from last_promoted_at, which
        # since Release 2, Step 4a is the instant it was assigned (3.5).
        assert entry["generation"]["sha256"] == hashlib.sha256(cached).hexdigest()
        assert entry["last_promoted_at"] == entry["generation"]["promoted_at"]
        assert entry["last_download_error"].startswith(
            "invalid archive: stop_times.txt is not readable"
        )
        assert _checked(entry) == ("refused", "timer")
        assert entry["degraded_members"] == {}
        assert _railroad_index(app, "LIRR") == index, "the index riders had keeps serving"


def test_njt_refresh_beside_both_pollers_spends_no_mint(harness):
    """A REFRESH IN A RUNNING PROCESS, BESIDE BOTH NJ TRANSIT POLLERS (Release 2, Step 1; the
    design's 4.8), the simulator's mint count asserted.

    The refresh worker's timer is compressed to 4 s (NJT_REFRESH_PERIOD_S, C6), so the real
    backend process runs refresh checks against the simulator's getGTFS while the trains
    poller and the alerts poller post on the same token every 2 s. A refresh BORROWS the
    token the pollers are served and never mints (3.4): across the checks the simulator
    still counts the one getToken POST the cold start sent, and each check reads the
    publication it already holds as unchanged, by content, whatever the zip's bytes.

    Hermetic counterparts: backend/tests/test_static_generation.py's token cases, and the
    budget witness docs/reviews/audit-2026-10-12/a06_njt_refresh_budget.py.
    """
    harness.sim.set_publication("njt", "good")
    with harness.launch(NJT_REFRESH_PERIOD_S="4") as app:
        app.await_status(lambda s: s["njt_static"] == "ready", "NJ Transit on a cold start")
        app.await_status(
            lambda s: s["feeds"].get("njt", {}).get("fetched_at") is not None,
            "the trains poller's first decode",
        )
        fetched = harness.sim.await_fetched("njt", 1)
        assert harness.sim.mint_requests() == 1, "the cold start's one mint"
        status = app.await_status(
            lambda s: (
                s["static_archives"]["njt"]["last_check_trigger"] == "timer"
                and s["static_archives"]["njt"]["last_check"] == "unchanged"
            ),
            "a refresh check at the compressed timer",
        )
        first = status["static_archives"]["njt"]["last_checked_at"]
        app.await_status(
            lambda s: (
                (s["static_archives"]["njt"]["last_checked_at"] or 0) > first
                and s["static_archives"]["njt"]["last_check"] == "unchanged"
            ),
            "a second refresh check",
        )
        assert harness.sim.await_fetched("njt", fetched + 2) >= fetched + 2, (
            "each check downloads the publication: it is NJ Transit's only comparison"
        )
        entry = app.status()["static_archives"]["njt"]
        assert harness.sim.mint_requests() == 1, (
            "a refresh borrows the pollers' token and never mints, got "
            f"{harness.sim.mint_requests()} getToken POSTs"
        )
        assert entry["consecutive_failures"] == 0
        assert entry["generation"]["content"] is not None
        assert entry["next_check_at"] > entry["last_checked_at"]


def _answer(app, path: str) -> tuple[int, dict[str, str], bytes]:
    """One request's status, headers (lower-cased) and body, for a scenario that reads the
    headers app.get does not return."""
    request = urllib.request.Request(
        f"{app.base_url}{path}", headers={"accept-encoding": "identity"}
    )
    try:
        with urllib.request.urlopen(request, timeout=10) as resp:
            return resp.status, {k.lower(): v for k, v in resp.headers.items()}, resp.read()
    except urllib.error.HTTPError as err:  # a refusal is an answer too, its headers read as any
        return err.code, {k.lower(): v for k, v in err.headers.items()}, err.read()


def test_njt_rows_generation_is_answered_for_its_own_g_while_the_rows_trail(harness):
    """RELEASE 2, STEP 3'S CORRECTION ROUND, ITEM 32 (the review round's F1, ruled), at the tier
    where the promotion is real: the trains feed failing, NJ Transit republished renumbered (Newark
    Penn 112 -> 9112), and the refresh worker promoting it after the interlock's one timer period
    (Q21's bound, its timer compressed to 4 s here), while the rows stay decoded under the
    publication before it. Then both static endpoints and a board asked with the rows' `g` are
    that generation's, under no-cache, and the bare URL is the live one's. The simulator's mint
    count does not move.

    THE INTERLOCK IS LEFT WITH NOTHING TO JUDGE BY first, as a long outage leaves it in
    production: there the kept body ages past OBS_MAX_S (600 s); here one poll decodes the
    13-byte header-only feed (the overnight shape, mode `empty`), which no decode can judge
    by, before the feed fails. Hermetic counterpart: backend/tests/test_static_stamp.py's
    test_the_rows_g_is_the_rows_generation_while_the_rows_trail; the page's half is
    tests/e2e/reload.spec.js R2r."""
    harness.sim.set_publication("njt", "good")
    with harness.launch(NJT_REFRESH_PERIOD_S="4") as app:
        app.await_status(lambda s: s["njt_static"] == "ready", "NJ Transit on a cold start")
        app.await_status(
            lambda s: s["feeds"].get("njt", {}).get("fetched_at") is not None,
            "the trains poller's first decode",
        )
        held = app.status()["static_archives"]["njt"]["generation"]["content"]
        rows = app.get("/api/njt-trains")["static_generations"]["njt"]
        assert rows == held[:16], "the rows decoded under the publication held"
        mints = harness.sim.mint_requests()

        # The trains decode nothing usable, then fail.
        decoded = app.status()["feeds"]["njt"]["fetched_at"]
        harness.sim.set_mode("njt:tripupdate", "empty")
        app.await_status(
            lambda s: (s["feeds"]["njt"]["fetched_at"] or 0) > decoded,
            "a decode of the header-only feed",
        )
        harness.sim.set_mode("njt:tripupdate", "error")
        harness.sim.await_polls("njt:tripupdate", 1)
        failing = app.status()["feeds"]["njt"]["fetched_at"]

        # NJ Transit republishes renumbered; the worker holds it unjudged, then promotes it.
        harness.sim.set_publication("njt", "renumbered")
        status = app.await_status(
            lambda s: s["static_archives"]["njt"]["generation"]["content"] != held,
            "the worker promoting the renumbered publication after one timer period",
        )
        live = status["static_archives"]["njt"]["generation"]["content"][:16]
        assert live != rows
        assert status["feeds"]["njt"]["fetched_at"] == failing, "no decode since the feed failed"
        assert app.get("/api/njt-trains")["static_generations"] == {"njt": rows}, (
            "the rows trail the live generation"
        )

        for path in ("/api/njt-stops", "/api/njt-routes"):
            code, headers, body = _answer(app, f"{path}?g={rows}")
            assert code == 200, path
            assert headers["cache-control"] == "no-cache", path
            assert headers["x-static-generations"] == f"njt={rows}", path
            assert headers["etag"].startswith(f'"{rows}.'), path
            bare_code, bare_headers, bare_body = _answer(app, path)
            assert bare_code == 200, path
            assert bare_headers["cache-control"] == "no-cache", path
            assert bare_headers["x-static-generations"] == f"njt={live}", path
            if path == "/api/njt-stops":
                ids = {stop["id"]: stop["name"] for stop in json.loads(body)}
                live_ids = {stop["id"]: stop["name"] for stop in json.loads(bare_body)}
                assert ids.get("112") == "Newark Penn Station" and "9112" not in ids
                assert live_ids.get("9112") == "Newark Penn Station" and "112" not in live_ids

        board = app.get(f"/api/njt-arrivals/112?g={rows}")
        assert board["stop_name"] == "Newark Penn Station"
        assert board["static_generations"] == {"njt": rows}
        # THE ID ONLY THE LIVE SCHEDULE NAMES (Step 4c, item 83), where the page that draws the
        # live table opens it: its name, no departure of the older rows, and its own stamp. It was
        # a 404 for as long as the rows trailed.
        for asked in ("", f"?g={live}"):
            board = app.get(f"/api/njt-arrivals/9112{asked}")
            assert (board["stop_name"], board["arrivals"]) == ("Newark Penn Station", []), asked
            assert board["static_generations"] == {"njt": live}, asked
        code, headers, _ = _answer(app, f"/api/njt-arrivals/9112?g={rows}")
        assert (code, headers["x-static-generations"]) == (409, f"njt={live}")
        assert _answer(app, "/api/njt-arrivals/nowhere")[0] == 404, "an id neither names"
        assert harness.sim.mint_requests() == mints, (
            f"the promotion spent no mint, got {harness.sim.mint_requests() - mints} more"
        )


def test_njt_token_expiry_costs_exactly_one_extra_mint(harness):
    """THE MOST DANGEROUS PROBE FACT, pinned: a dead token is an HTTP 500.

    The app holds a token NJ Transit has accepted, and then the simulator kills it:
    the first token it ever issued is refused with the real upstream's exact body,
    {"errorMessage":"Invalid token."} under a 500, and the one that replaces it is
    accepted. A loader that reads that 500 as a server error re-posts the dead token
    on every attempt while the fix is a single re-mint; one that reads it correctly
    re-mints once and carries on.

    AN ACCEPTED TOKEN, NOT A COLD ONE (Audit 6, A01). A fresh token (never accepted,
    minted moments ago) buys no re-mint when it is refused, since the next would be
    refused the same way, so the expiry has to fall on a token NJ Transit has already
    answered with a 200. The static loader holds one: the publication is headers-only, which
    still comes back 200, so the group fails and retries on the rung schedule with
    the token it minted first. And the NJ Transit alert feed
    errors before its token is read, so the loader is the one consumer that meets
    the expiry; the trains poller waits on a ready group.

    THE ASSERTION IS ARITHMETIC, not a log line: exactly two mints across the whole
    scenario. One for the cold cache, one to replace the token that died, and no
    more, because "re-mint once" must be structural rather than a convention that
    drifts into a loop against a cap of ten mints a day.

    Hermetic counterparts: backend/tests/test_njt_auth.py's
    test_an_expired_token_is_replaced_once_and_the_request_succeeds and
    test_one_remint_then_the_attempt_fails.
    """
    harness.sim.set_publication("njt", "headers-only-stops")
    harness.sim.set_mode("njt:alerts", "error")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["njt_static"] == "failed",
            "the NJT group to fail on a headers-only publication, and keep retrying",
        )
        fetched = harness.sim.await_fetched("njt", 2)
        assert harness.sim.mint_requests() == 1, (
            "the loader retries on the one token it holds, got "
            f"{harness.sim.mint_requests()} getToken POSTs"
        )

        harness.sim.set_token_mode("reject-first")
        # THE FALSIFIABLE HALF. Four more getGTFS POSTs, so "exactly one extra mint"
        # is a claim about a loader that kept asking. A loader that read the 500 as an
        # outage would re-post the dead token on every one of them, and this count
        # would stay at 1.
        #
        # WHAT THIS DOES NOT PIN: that the replacement was minted INSIDE the attempt
        # that met the refusal rather than on the next one. Nothing on the wire marks
        # an attempt boundary, and the getGTFS count that used to show it belonged to
        # the cold-start version of this scenario, which ruling 2 retired (a fresh
        # token buys no re-mint). test_njt_auth.py's
        # test_an_expired_token_is_replaced_once_and_the_request_succeeds pins it.
        harness.sim.await_fetched("njt", fetched + 4)
        assert harness.sim.mint_requests() == 2, (
            "an expired token costs exactly one extra mint: one cold, one to replace "
            f"the dead one, got {harness.sim.mint_requests()}"
        )

        # And the replacement is the token the group heals on.
        harness.sim.set_publication("njt", "good")
        app.await_status(
            lambda s: s["njt_static"] == "ready",
            "the NJT group to heal on the replacement token",
        )
        assert harness.sim.mint_requests() == 2, (
            f"healing cost no further mint, got {harness.sim.mint_requests()}"
        )
        archive = app.status()["static_archives"]["njt"]
        assert archive["last_promoted_at"] is not None, archive
        assert app.get("/api/njt-stops"), "recovery must actually place stations"


def test_a_real_njt_500_neither_mints_nor_heals(harness):
    """THE CONTROL for the scenario above, and it is not optional.

    Same status code, different body: a genuine NJ Transit fault. The app must NOT
    re-mint (mints are rate-limited below the data cap, at ten per account per
    Eastern day, and spending them on someone else's outage is how an integration
    takes its own layer dark) and it MUST classify the attempt as a failure.

    Loosening njt_auth.is_auth_error to "any HTTP 500" passes the expiry scenario
    above and fails HERE, which is what makes that mutation detectable; the 15a
    handoff records the mutation run that proves it.
    """
    harness.sim.set_token_mode("server-error")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["njt_static"] == "failed",
            "the NJT group to report failed on a genuine upstream 500",
        )
        # Let several attempts happen, so "no extra mint" is a claim about a
        # RETRYING app rather than about one that has only tried once. The rungs are
        # compressed to 1s/2s/3s in this tier, so this is a couple of seconds.
        harness.sim.await_fetched("njt", 3)
        assert harness.sim.mint_requests() == 1, (
            "a real 500 must never provoke a re-mint, however many attempts fail; "
            f"got {harness.sim.mint_requests()} getToken POSTs"
        )
        assert app.status()["njt_static"] == "failed"
        assert app.status()["static_archives"]["njt"]["failed_downloads"] >= 1
        assert app.get("/api/subway-stops"), "one failing system must not take the app down"


def test_njt_a_spent_mint_budget_is_reported_as_a_budget_not_an_outage(harness):
    """THE DAILY CAP, END TO END, and it is the third thing an HTTP 500 can mean.

    NJ Transit issues ten tokens per account per Eastern day (observed 2026-09-02)
    and refuses the eleventh with an HTTP 500 whose errorMessage begins "Daily usage
    limit". That is the same status a dead token carries and the same status a
    genuine fault carries, so this scenario runs beside those two rather than
    replacing either: three answers, one status code, told apart by the body alone.

    WHAT THE APP MUST DO, and each half is asserted here:

      1. NOTHING NEW. The NJT group fails and retries on its rung schedule, the rest
         of the app is untouched, and no attempt re-mints. A refusal that says "you
         have spent your budget" is the single worst response to retry harder at,
         because every retry is charged to the budget it is waiting on.
      2. SAY WHICH 500 IT WAS. /healthz publishes njt-mint-quota, and the log carries
         njt_auth's fixed string. Without this the operator's only signal is
         njt_static "failed", which is what a real NJ Transit outage looks like.

    THE PROBE MUST STILL ANSWER 200. A spent budget is not a reason to refuse a
    build, and gating on it would cost: a refused promotion is retried, each fresh
    process mints on its first NJ Transit request, and that spends another of the
    ten that already ran out. The probe would consume the budget it is reporting.

    Hermetic counterparts:
    backend/tests/test_njt_auth.py::test_a_refused_mint_raises_the_fixed_string_and_nothing_from_the_body,
    backend/tests/test_api.py::test_healthz_publishes_a_spent_njt_mint_budget_without_gating_on_it.
    """
    harness.sim.set_token_mode("quota")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["njt_static"] == "failed",
            "the NJT group to fail once its mints for the day are gone",
        )
        # THE CODE, off the live probe. This is the only surface that distinguishes
        # this run from test_a_real_njt_500_neither_mints_nor_heals, whose /api/status
        # looks identical.
        health = app.await_healthz(
            lambda body: "njt-mint-quota" in body.get("degraded", []),
            "/healthz to publish the spent NJ Transit budget",
        )
        assert health["status"] == "pass", health
        assert "reasons" not in health, "a spent budget must never gate the probe"

        # ONE ATTEMPT, AND THE APP KEEPS RUNNING AROUND IT (Audit 5, F05). This used
        # to read await_mints(3) and assert the app kept trying on its rung schedule.
        # That was the finding: a refusal that says "you have spent your budget" was
        # retried at every rung and every alert poll, four times in the first minute
        # of the real cadences, each one charged to the budget it was waiting on.
        # The wait is on ANOTHER upstream's polls, which is the only honest way to
        # let time pass here: it proves the app is alive and working through its
        # cadences while NJ Transit is asked nothing at all.
        harness.sim.await_polls("subway:BDFM", 4)
        assert harness.sim.mint_requests() == 1, (
            f"a known-spent budget must cost exactly one getToken; got "
            f"{harness.sim.mint_requests()} across four poll cycles of a live app"
        )
        # And that one attempt cost exactly one getToken, with no archive fetch
        # behind a token that was never issued. That is what "no retry loop" means on
        # the wire: the app is not doubling up inside an attempt either.
        assert harness.sim.gtfs_requests() == 0, (
            "a mint that was refused must never be followed by an archive fetch"
        )

        # THE COOLDOWN, IN WORDS, ON THE LIVE SURFACE. This is what an operator gets
        # instead of the retrying the app used to do, and it is the only thing that
        # distinguishes "deliberately not asking" from "NJ Transit is down".
        cooldown = app.status()["njt_mint_cooldown"]
        assert cooldown is not None, "a held-off mint must be visible in /api/status"
        assert cooldown["seconds_remaining"] > 0
        assert "cooldown" in cooldown["detail"], cooldown
        assert "NJ Transit daily mint limit reached" in cooldown["detail"], cooldown
        assert NJT_QUOTA_CANARY not in cooldown["detail"], "the getToken body reached /api/status"
        # THE WHOLE SNAPSHOT, not only that one field, and the reason it is the whole
        # snapshot is that the surface WIDENED: the alerts health block now carries
        # each failed feed's own reason, so a spent budget reaches it as njt_auth's
        # message where it used to reach it as a fixed marker. The F3 rule is that
        # NOTHING njt_auth composes may quote the getToken body, and this is the
        # cheapest way to keep asserting that against every field at once rather
        # than against the fields somebody remembered to name.
        assert NJT_QUOTA_CANARY not in json.dumps(app.status()), (
            "the getToken body reached /api/status through some field of the snapshot"
        )

        # THE F3 CANARY, at the socket. The app now READS this body, so "reads it"
        # and "quotes it" have to be visibly different: the fixed string is present,
        # the refusal's tail is not.
        log = app.log(limit=200_000)
        assert "NJ Transit daily mint limit reached" in log, log[-2000:]
        assert NJT_QUOTA_CANARY not in log, "the getToken body reached the log"

        # ONE LAYER, and the rest of the app is entirely well.
        assert app.get("/api/subway-stops"), "a spent NJT budget must not dim anything else"

        # WHAT THIS TIER CANNOT WITNESS, stated rather than quietly dropped. Healing
        # a quota hold means reaching Eastern midnight, and healing a backoff one
        # means outliving njt_auth.MINT_COOLDOWN_BASE_S (600s), which is longer than
        # this whole suite's budget and is deliberately NOT one of the cadences
        # CONTRACT_TIMING compresses: a cooldown shorter than a poll interval would
        # not be a cooldown. So the heal, the doubling and the midnight release are
        # pinned hermetically with an injected clock, in
        # backend/tests/test_njt_auth.py section 8. What this scenario carries is the
        # half that needs a real app and a real socket: three consumers, four poll
        # cycles, one getToken POST.
        harness.sim.set_token_mode("ok")
        harness.sim.await_polls("subway:BDFM", 2)
        assert harness.sim.mint_requests() == 1, (
            "and flipping the upstream healthy does not itself provoke an attempt: "
            "the app is waiting on its own clock, not watching NJ Transit"
        )


def test_njt_a_redirected_mint_never_delivers_the_credentials(harness):
    """Audit 4, F2, at the socket: a credentialed POST never follows a redirect.

    The simulator's getToken answers every mint with a 307 whose Location is a
    route on the simulator that counts credentialed arrivals and hands out a
    WORKING token. httpx re-sends a POST body on a 307, so the app this finding
    describes would deliver the username and password to that Location, mint
    through it, and reach ready looking perfectly healthy. The fixed app never
    follows: the arrival counter stays at zero, the mint fails on the status alone,
    and the NJT group reports failed honestly while the rest of the app is fine.

    WHAT THE COUNTER PROVES AND WHAT IT DOES NOT. Zero arrivals at a same-origin
    Location proves the client does not follow a redirect with its body, which is
    the mechanism; it says nothing about a different origin, because a second
    listener would be needed to observe an arrival there and one was deliberately
    not built. The cross-origin half is carried by the hermetic transport tests,
    which record the URL of every request a real httpx client makes.

    Hermetic counterparts:
    backend/tests/test_njt_auth.py::test_a_credentialed_post_never_follows_a_redirect,
    backend/tests/test_contract_monitor.py::test_the_post_arm_never_follows_a_redirect.
    """
    harness.sim.set_token_mode("redirect")
    with harness.launch() as app:
        app.await_status(
            lambda s: s["njt_static"] == "failed",
            "the NJT group to fail an attempt whose mint was answered with a 307",
        )
        # The app did reach getToken, so "zero arrivals" is a claim about a mint
        # that was really made and really redirected, not about an app that never
        # tried. Several attempts have happened by now (the rungs are 1s/2s/3s in
        # this tier), and every one was answered with the redirect.
        assert harness.sim.mint_requests() >= 1
        assert harness.sim.redirect_arrivals() == 0, (
            "the credentials arrived at the redirect's Location: a POST carrying the "
            f"username and password followed a 307 {harness.sim.redirect_arrivals()} times"
        )
        # The attempt failed ON THE STATUS, which is the whole of what the message
        # may say about a getToken response. The backend log is the same line
        # Railway would show, so this is also the F3 claim at the socket: nothing
        # from the response body, and no credential, rides in it.
        log = app.log(limit=200_000)
        assert "getToken returned HTTP 307" in log, log[-2000:]
        assert "not-a-real-password" not in log and "TooManyRedirects" not in log, log[-2000:]
        assert app.status()["static_archives"]["njt"]["last_promoted_at"] is None
        # Waited for, not assumed: the NJ Transit attempt fails within a second, and on
        # a loaded machine the subway's own cold start can still be under way then, so
        # the stops endpoint answered 503 "still loading" and failed this scenario for
        # a reason that is not its claim (seen once in a full run of this tier).
        app.await_status(lambda s: s["subway_static"] == "ready", "the subway to warm")
        assert app.get("/api/subway-stops"), "one refused mint must not take the app down"


# ---------------------------------------------------------------------------
# 15b: NJ Transit realtime
# ---------------------------------------------------------------------------
#
# THE TRAP MATRIX IS THE CENTREPIECE. upstream_sim._njt_trip_updates serves six
# trips at once, five of which are shapes the 2026-08-05 rush probe watched NJ
# Transit publish and one (ADDED) that it never did. The claims below are made BY
# NAME against served endpoints rather than against a decoder return value,
# because "no phantom arrival at stop 109" is a statement about what a rider's
# departure board shows, and only a served surface can carry it.
#
# WHY /api/njt-arrivals AND NOT ONLY /api/njt-trains: a canceled trip fails BOTH
# products, and the two fail differently. Placement drops it because it has no
# live segment; arrivals drop it because the decoder filters CANCELED above the
# split. Asserting only on trains would leave the board untested, and the board is
# where the phantom would actually be read.

# The trap matrix's train numbers, by role. Named so a failure says which trap
# broke rather than which integer is missing.
_HEALTHY = "3800"  # T1, the control
_PHANTOM = "3802"  # T3, trip-level CANCELED with full times on every skipped stop
_PARTIAL = "3804"  # T4, running, with Penn dropped and Newark surviving
_BARE_SKIP = "1602"  # T5, the times-less SKIPPED variant
_HEADSIGN_VICTIM = "3806"  # T7, skipping Penn while headsigned for New York
_ADDED = "9001"  # A9, a trip no static knows; its trip_id is EMPTY on the wire
_ADDED_2 = "9002"  # A9b, the second extra, sharing that same empty trip_id


def _trains_by_num(body: dict) -> dict:
    return {train["train_num"]: train for train in body["trains"]}


def _await_njt_trains(app):
    """Wait for the first NJT realtime poll to land, and return the envelope.

    Waits on the SERVED envelope rather than on the simulator's fetch counter,
    because a fetch that the app then failed to decode would satisfy the counter
    and leave every assertion below reading an empty list.
    """
    app.await_status(
        lambda s: s["njt_static"] == "ready",
        "the NJ Transit static group to reach ready (realtime cannot poll before it)",
    )
    return app._await(
        lambda: app.get("/api/njt-trains"),
        lambda body: bool(body.get("trains")),
        "the first NJ Transit realtime poll to place trains",
        60.0,
        lambda last: f"last /api/njt-trains: {json.dumps(last, indent=2)[:3000]}",
    )


def test_njt_realtime_healthy_places_trains_and_serves_a_board(contract_app):
    """The ordinary path, end to end: mint, POST getTripUpdates, decode, place, serve.

    Worth its own scenario for the same reason the 15a cold start was: everything
    here is new. A POST realtime feed behind a token, a schedule-derived placement
    with no GPS anywhere in it, and a per-system freshness block on an envelope
    this tier has never seen before.

    THE PLACEMENT CLAIM IS THE SHARP ONE. NJ Transit's vehicle positions feed is
    never fetched (89% frozen coordinates at peak, worst age 3h18m), so every
    coordinate here was computed from the TripUpdates feed's own times against
    15a's stop table. Asserting a train sits BETWEEN its two stops is asserting
    that arithmetic ran, which no amount of feed liveness would give for free.

    Hermetic counterpart: backend/tests/test_njt_rt.py (the decode and _place).
    """
    app = contract_app
    body = _await_njt_trains(app)
    trains = _trains_by_num(body)

    assert _HEALTHY in trains, f"the healthy control train must be placed: {sorted(trains)}"
    control = trains[_HEALTHY]
    assert control["headsign"] == "New York", "the static join must supply the real headsign"
    assert control["route_id"] == "1"
    # BETWEEN Newark Penn (-74.1646) and New York Penn (-73.9935), which is only
    # true if the interpolation ran. A decoder that snapped every train to its next
    # stop, or dropped the placement entirely, fails here.
    assert -74.1646 < control["longitude"] < -73.9935, control
    assert 40.734 < control["latitude"] < 40.751, control
    assert control["status"] in ("in-transit", "at-station"), control

    # THE C2 BLOCK, keyed "njt": a single-entry map on purpose, so a client reads
    # the same shape here as on the subway and railroad envelopes.
    assert set(body["systems"]) == {"njt"}, body["systems"]
    assert body["systems"]["njt"]["ok"] is True
    assert body["feed_timestamp"] is not None, "the feed header must survive to the envelope"

    # And the board at Penn, which the trap assertions below are all about.
    board = app.get("/api/njt-arrivals/109")
    assert board["stop_name"] == "New York Penn Station"
    assert _HEALTHY in {row["train_num"] for row in board["arrivals"]}


def test_njt_the_trap_matrix_never_reaches_a_riders_board(contract_app):
    """THE SCENARIO THIS PHASE EXISTS FOR. Every probed trap, in one feed, at once.

    Each assertion below is a claim about a specific train at a specific station,
    and each names the shape that would produce it if the decoder were wrong.

    THE POSITIVE CONTROLS ARE NOT DECORATION. Every "not on the board" claim here
    would pass on an app that served an empty board, so each is paired with a
    train that MUST be there. A decoder that dropped everything would fail this
    test on the positives before it could pass on the negatives.

    Hermetic counterpart: backend/tests/test_njt_rt.py, which pins each rule
    against a synthetic protobuf; what only this tier shows is the whole matrix
    surviving one real decode, one real poll, and two real endpoints.
    """
    app = contract_app
    body = _await_njt_trains(app)
    trains = _trains_by_num(body)
    penn = {row["train_num"]: row for row in app.get("/api/njt-arrivals/109")["arrivals"]}
    newark = {row["train_num"]: row for row in app.get("/api/njt-arrivals/112")["arrivals"]}
    hoboken = {row["train_num"]: row for row in app.get("/api/njt-arrivals/38")["arrivals"]}

    # -- 1. THE PHANTOM (decoder law 1) ------------------------------------
    # T3 is CANCELED at the trip level and still carries a full, plausible,
    # nearly-arriving time at Penn on a stop it marks SKIPPED. 8% of peak Penn
    # stop_time_updates were this shape. It must appear NOWHERE.
    assert _PHANTOM not in penn, (
        "a trip-level CANCELED train is on the Penn departure board. It keeps full "
        "arrival and departure times on every SKIPPED stop, so only the trip-level "
        "relationship distinguishes it from a running train."
    )
    assert _PHANTOM not in trains, "and it must not be on the map either"
    assert _HEALTHY in penn, "positive control: the board is not simply empty"

    # -- 2. THE PARTIAL CANCELLATION ---------------------------------------
    # T4 is running normally and loses ONLY the stops it drops. The probe watched
    # exactly this: normal through Newark, then Penn dropped with a plausible
    # delay still attached to the dropped row.
    assert _PARTIAL in newark, (
        "a partially canceled train's SURVIVING stops must still serve. Filtering "
        "the whole trip on any SKIPPED stop would erase a train that is running."
    )
    assert _PARTIAL not in penn, "but its DROPPED stop must not appear"
    assert _PARTIAL in trains, "and the train itself is still on the map, because it is running"

    # -- 3. BOTH SKIPPED VARIANTS (decoder law 2) --------------------------
    # T5 marks Newark SKIPPED with NO times at all, the second observed variant
    # (35 seen against 238 of the with-times shape). Both drop the stop.
    assert _BARE_SKIP not in newark, (
        "a stop marked SKIPPED with no arrival or departure time still has to drop. "
        "A decoder that reads times before relationships cannot see this variant."
    )
    assert _BARE_SKIP in hoboken, "positive control: its surviving future stop still serves"
    assert _BARE_SKIP in trains, "and a bare SKIPPED stop must not unplace the train"

    # -- 4. THE NAMED VICTIM (decoder law 2's rider-facing case) -----------
    # T7 is headsigned "New York" in the static and its only remaining call is
    # New York, SKIPPED. The row a rider would actually act on.
    assert _HEADSIGN_VICTIM not in penn, (
        "a train headsigned FOR New York, skipping New York, is on the New York board"
    )
    # It is also absent from the map, and that is placement being honest rather
    # than a second filter: with its only future call dropped there is no segment
    # left to interpolate along, so there is no position that would not be invented.
    assert _HEADSIGN_VICTIM not in trains, (
        "a train whose only remaining stop is skipped has no segment to be placed on; "
        "drawing it anyway would be a guess"
    )

    # -- 5. ADDED (decoder law 3) ------------------------------------------
    # Never observed in either probe, accepted anyway, joins no static.
    assert _ADDED in trains, "an ADDED trip must be accepted, not dropped and not crashed on"
    added = trains[_ADDED]
    assert (added["headsign"], added["identity"]) == ("New York Penn Station", "unjoined"), (
        "an ADDED trip joins no static, so its destination is the stop its own update ends "
        f"at; got {added['headsign']!r}, {added.get('identity')!r}"
    )
    assert "identity" not in trains[_HEALTHY], "a clean join carries no mark at all"
    assert _ADDED in penn, "and it reaches a rider's board like any other train"

    # BOTH EXTRAS, AND THAT IS THE POINT OF THERE BEING TWO. NJ Transit publishes
    # ADDED trips with an EMPTY trip_id (36 of 164 on a live capture), so a decoder
    # keying on trip_id merges every extra into one train. One ADDED trip in the
    # matrix could never show that; two sharing the empty id can.
    assert _ADDED_2 in trains, "the second extra must survive as its own train"
    assert trains[_ADDED]["trip_id"] != trains[_ADDED_2]["trip_id"], (
        "two extras sharing an empty trip_id must not share a key: at the scale the "
        "real feed runs extras that is 35 trains vanishing from the map"
    )
    assert {_ADDED, _ADDED_2} <= set(penn), "and both reach the board"


def test_njt_realtime_outage_degrades_only_njt(harness):
    """A partial outage across systems, with NJ Transit as the failing one.

    THE POINT IS THE NEGATIVE SPACE. NJ Transit is the first system in this app
    behind a credentialed POST, so it has failure modes none of its siblings do,
    and a failure that leaked out of them would be invisible in an aggregate. The
    subway must keep advancing, /api/status must stay serveable, and the NJT
    envelope must report its own outage on its own block.

    THE LAST-KNOWN TRAINS ARE KEPT, unlike an EMPTY SUCCESS (the scenario below),
    and the pair is the whole distinction: a poll that failed knows nothing new, so
    the previous answer is still the best available; a poll that SUCCEEDED with no
    entities knows there are no trains.
    """
    with harness.launch() as app:
        _await_njt_trains(app)
        before = app.get("/api/njt-trains")
        assert before["trains"], "the outage has to start from a healthy state"

        harness.sim.set_mode("njt:tripupdate", "error")
        app.await_status(
            lambda s: s["feeds"].get("njt", {}).get("last_error") is not None,
            "the NJ Transit realtime poll to record its upstream failure",
        )
        # The subway is untouched and must prove it by advancing, not merely by
        # being non-null: a frozen-but-present subway cache would satisfy a
        # weaker assertion while the poll loop was actually wedged.
        harness.sim.await_polls("subway:1-7+S", 2)

        during = app.get("/api/njt-trains")
        assert during["trains"], (
            "a FAILED poll must keep the last-known trains: it learned nothing new, "
            "and the C2 block below is what tells the client to draw them as stale"
        )
        assert during["systems"]["njt"]["ok"] is False, during["systems"]
        assert app.status()["feeds"]["njt"]["last_error"], "the failure is named on /api/status"
        # `data`, not `trains`: the subway envelope predates the per-system naming
        # the NJT one uses.
        assert app.get("/api/subways")["data"], "one credentialed system down is not an outage"

        # And it heals on its own, which is what makes the degradation a state
        # rather than a terminal condition.
        harness.sim.set_mode("njt:tripupdate", "live")
        app._await(
            lambda: app.get("/api/njt-trains"),
            lambda body: body["systems"]["njt"]["ok"] is True,
            "the NJ Transit realtime poll to recover once its upstream returns",
            60.0,
            lambda last: f"last systems block: {json.dumps(last.get('systems'))}",
        )


def test_njt_overnight_empty_feed_is_a_served_state_not_a_failure(harness):
    """The 13-byte valid feed the overnight probe recorded (decoder law 6).

    ZERO TRAINS AT 03:00 IS THE CORRECT ANSWER. Retaining the evening's trains
    through the night would leave a map full of ghosts, so an EMPTY SUCCESS
    replaces the cache where a FAILURE keeps it. That divergence from the other
    systems is deliberate and is the only thing this scenario is about.

    It also pins that empty is not an error: /api/njt-trains serves 200 with an
    empty list, the system block stays ok, and nothing lands in degraded_systems.
    A C3 parse failure on a truly empty body would fail all three, which is why
    the simulator's NJT "empty" mode serves a valid entity-less feed rather than
    zero bytes.
    """
    with harness.launch() as app:
        _await_njt_trains(app)

        harness.sim.set_mode("njt:tripupdate", "empty")
        body = app._await(
            lambda: app.get("/api/njt-trains"),
            lambda last: last["trains"] == [],
            "the empty overnight feed to REPLACE the trains rather than be retained",
            60.0,
            lambda last: f"last /api/njt-trains: {json.dumps(last)[:2000]}",
        )
        assert body["systems"]["njt"]["ok"] is True, (
            "an empty feed decoded successfully, so the system is healthy; marking it "
            "degraded would put a permanent warning on every overnight deployment"
        )
        assert app.status()["feeds"]["njt"]["last_error"] is None
        # The board empties with it, from the same generation.
        assert app.get("/api/njt-arrivals/109")["arrivals"] == []


def test_njt_a_served_empty_alerts_body_is_no_alerts_not_no_feed(harness):
    """NJ Transit's ALERTS endpoint answers HTTP 200 with a ZERO-BYTE body when it
    has no active rail alerts. Observed 2026-09-07: production never decoded this
    feed from 00:30 Eastern, decoded once around 16:33 and was empty again after,
    the contract monitor's own fetch at 17:35 saw the same body, and njtransit.com's
    Travel Alerts page at that hour listed every rail line as "No current alerts or
    advisories".

    IT IS A SERVED STATE, and it is the ONLY body in this app that is. The pair of
    modes driven here is the point: `zero-bytes` is what NJ Transit actually sends
    and must decode as zero alerts, while `one-byte` differs from it by a single
    byte and must still fail the feed. Either half alone is satisfied by a rule that
    is too broad, which is why they run against one app in one lifetime rather than
    as two scenarios.

    NOT THE SAME SHAPE AS `empty`, which is the scenario above: that is the
    13-byte header-only TripUpdates feed (decoder law 6), a valid message with no
    entities. This feed's empty form has no header at all, so before this rule it
    reached /api/status as "undecodable protobuf (empty body served as 200 (no
    protobuf header))" and NJ Transit was reported degraded for most of every quiet
    day.

    Hermetic counterparts: backend/tests/test_feeds_alerts.py's served-empty section
    (the decode and both controls), test_api.py's health-block tests (the wording),
    and test_contract_monitor.py's njt-realtime pair (the monitor's own reading of
    the same two bodies). What only this tier can show is a REAL app, polling a real
    socket, moving between the two states and back.
    """
    with harness.launch() as app:
        _await_njt_trains(app)
        healthy = app.await_status(
            lambda s: (s.get("alerts") or {}).get("fetched_at") is not None,
            "the first alerts poll to land",
        )
        assert "njt" in healthy["alerts"]["systems"], (
            "the contract app runs WITH credentials, so NJ Transit must be in the "
            "active alert feed set or this scenario proves nothing"
        )
        # THE RELEASE CLAIM NEEDS SOMETHING TO RELEASE. The simulator serves the
        # Metro-North alerts capture as this feed's body, so the app is holding NJT
        # alerts before the feed goes quiet; without this the disappearance below
        # would be indistinguishable from never having had any.
        before = app._await(
            lambda: app.get("/api/alerts"),
            lambda body: any(a["system"] == "njt" for a in body["alerts"]),
            "the app to be serving NJ Transit alerts before the feed goes quiet",
            60.0,
            lambda last: f"last /api/alerts systems: {json.dumps(last.get('systems'))}",
        )
        assert before["systems"]["njt"]["ok"] is True

        # -- the served-empty body ------------------------------------------
        harness.sim.set_mode("njt:alerts", "zero-bytes")
        harness.sim.await_polls("njt:alerts", 2)
        status = app.await_status(
            lambda s: s["alerts"]["systems"]["njt"]["served_empty"] is not None,
            "the zero-byte alerts body to be reported as a served state",
        )
        njt = status["alerts"]["systems"]["njt"]
        assert njt["served_empty"] == "served empty body: no active NJ Transit alerts"
        assert njt["last_error"] is None, "a served-empty body decoded; it is not an outage"
        assert status["alerts"]["degraded_systems"] == [], (
            "a quiet night must not put NJ Transit in the degraded list, or the banner "
            "is on every night and nobody reads it"
        )
        assert njt["retained_since"] is None, "and nothing is being carried forward"
        # THE ALERTS ARE RELEASED, which is what makes this a decode rather than a
        # cosmetic label. While the body was being called undecodable, NJ Transit's
        # last-known alerts were retained for the whole window and then dropped by
        # the cap; upstream saying it has none must end them on this poll.
        alerts_body = app.get("/api/alerts")
        assert [a for a in alerts_body["alerts"] if a["system"] == "njt"] == [], (
            "a served-empty body is upstream saying its alerts are over, so a "
            "finished suspension must not stay on riders' screens for another window"
        )
        assert alerts_body["systems"]["njt"]["ok"] is True

        # fresh_at ADVANCES across the served-empty polls, which is what keeps the
        # monitor's production:alerts rule green: every escalation it makes keys on a
        # frozen fresh_at, a retention clock, or membership of degraded_systems.
        first_fresh = njt["fresh_at"]
        harness.sim.await_polls("njt:alerts", 2)
        later = app.await_status(
            lambda s: s["alerts"]["systems"]["njt"]["fresh_at"] > first_fresh,
            "the served-empty state to keep decoding rather than aging out",
        )
        assert later["alerts"]["systems"]["njt"]["served_empty"] is not None

        # -- the control: one byte is still an outage -----------------------
        harness.sim.set_mode("njt:alerts", "one-byte")
        degraded = app.await_status(
            lambda s: s["alerts"]["degraded_systems"] == ["njt"],
            "one byte of garbage to fail the NJ Transit alerts feed",
        )
        njt = degraded["alerts"]["systems"]["njt"]
        assert njt["served_empty"] is None, "the sentence must not outlive the state"
        assert njt["last_error"] is not None
        # AND IT SAYS WHY. Every alerts failure used to reach this surface as one
        # fixed marker; the fetch's own reason is what makes the next diagnosis a
        # read of /api/status rather than a log search.
        assert "undecodable protobuf" in njt["last_error"]["detail"], njt["last_error"]
        assert njt["last_error"]["status"] == 502

        # -- and it heals, so the degradation is a state rather than terminal
        harness.sim.set_mode("njt:alerts", "zero-bytes")
        app.await_status(
            lambda s: (
                s["alerts"]["systems"]["njt"]["served_empty"] is not None
                and s["alerts"]["degraded_systems"] == []
            ),
            "the served-empty state to return once the garbage stops",
        )


def test_njt_token_expiry_mid_poll_costs_exactly_one_mint_across_three_consumers(
    harness,
):
    """THE CONSERVATION CLAIM, made where it is hardest: three consumers at once.

    By 15b the static loader, the trains poller and the alerts poller all POST
    behind the SAME token, on three different cadences, from three different tasks.
    When that token dies they can meet the rejection concurrently. njt_auth's
    single-flight cache is what turns that into ONE re-mint instead of one each, and
    the failure it prevents is spending mints against a rate limit NJ Transit does
    not publish, at the exact moment the integration is already in trouble.

    MID-POLL, ON A HELD TOKEN. The app runs healthy first: the static loader mints
    the token and loads on it, and the trains and alerts pollers are both polling on
    it when it dies. A fresh token (never accepted, minted moments ago) buys no
    re-mint since Audit 6, so dying from boot would be a different scenario; this
    one is ordinary expiry, which keeps its one re-mint.

    THE ASSERTION IS ARITHMETIC ON THE WIRE. The simulator then rejects the first
    token it ever issued, on EVERY route, and accepts its replacement. Two getToken
    POSTs total is the whole claim: one cold, one to replace the dead token. A third
    would mean two consumers each minted their own.

    The realtime counter is what makes it non-vacuous: it proves the realtime
    routes were actually being polled across the expiry rather than idle.

    Hermetic counterpart: backend/tests/test_njt_auth.py's single-flight tests,
    which pin the same lock against concurrent callers with no sockets involved.
    """
    with harness.launch() as app:
        _await_njt_trains(app)
        assert harness.sim.mint_requests() == 1, "one cold mint, held by all three"
        rt_before = harness.sim.rt_requests()
        fetched_before = app.status()["feeds"]["njt"]["fetched_at"]
        harness.sim.set_token_mode("reject-first")
        # Let realtime poll several times past the recovery, so "no further mints"
        # is a claim about a RUNNING app rather than one that has polled once.
        harness.sim.await_polls("njt:tripupdate", 3)
        harness.sim.await_polls("njt:alerts", 2)

        assert harness.sim.mint_requests() == 2, (
            "one dead token shared by three consumers must cost exactly one re-mint: "
            f"one cold, one replacement. Got {harness.sim.mint_requests()} getToken POSTs, "
            "which means a consumer minted its own instead of waiting on the shared lock."
        )
        assert harness.sim.rt_requests() >= rt_before + 3, (
            "the claim is only meaningful if realtime was actually being polled across "
            f"the expiry; got {harness.sim.rt_requests() - rt_before} realtime POSTs after it"
        )
        njt_feed = app.status()["feeds"]["njt"]
        assert njt_feed["fetched_at"] > fetched_before and njt_feed["last_error"] is None, (
            f"the trains feed polled successfully again after the expiry: {njt_feed}"
        )
        assert app.status()["njt_static"] == "ready", (
            "the static loader recovered on the same token"
        )


def test_njt_a_token_refused_on_every_mint_costs_two_getTokens_then_holds(harness):
    """AUDIT 6, A01, END TO END: a mint that works and buys a refused token.

    NJ Transit answers every getToken with a token and refuses every token it is
    shown, with the exact invalid-token body (`reject-all`). Before A01 the mint
    succeeding ended the cooldown, so every poll re-posted, re-minted and was refused
    again: one getToken POST per feed poll and per alert poll, the account's ten gone
    in two minutes at the production cadences.

    ACROSS THREE CONSUMERS. The app first runs healthy on one token, so the static
    warmup has loaded on it and returned, and the trains and alerts pollers are both
    polling; then every token starts being refused. The two pollers meet it, one of
    them buys the second mint, that token is refused too, and the cache holds: TWO
    getToken POSTs in the whole scenario, however many cycles follow. That the second
    is njt_post's one re-mint inside the attempt, rather than a cold mint on the next,
    is not visible on the wire; backend/tests/test_njt_auth.py pins it. The hold is
    the ladder's base, not the midnight latch, because NJ Transit has said nothing
    about the day.

    Hermetic counterparts: backend/tests/test_njt_auth.py section 9, and arm 2 of
    docs/reviews/audit-2026-10-12/a01_njt_fresh_token_rejected.py.
    """
    with harness.launch() as app:
        _await_njt_trains(app)
        assert harness.sim.mint_requests() == 1, "one cold mint before the refusals"
        harness.sim.set_token_mode("reject-all")
        app.await_status(
            lambda s: (
                "rejected a freshly minted token"
                in ((s.get("njt_mint_cooldown") or {}).get("detail") or "")
            ),
            "the refused fresh token to open a cooldown on /api/status",
        )
        # Several cycles of the whole app, waited on another upstream's polls: the
        # app is alive and polling, and NJ Transit is asked nothing at all.
        harness.sim.await_polls("subway:BDFM", 3)
        njt_requests = harness.sim.gtfs_requests() + harness.sim.rt_requests()
        harness.sim.await_polls("subway:BDFM", 3)
        assert harness.sim.mint_requests() == 2, (
            "a token refused on every mint costs the cold mint and ONE re-mint, then "
            f"holds; got {harness.sim.mint_requests()} getToken POSTs"
        )
        assert harness.sim.gtfs_requests() + harness.sim.rt_requests() == njt_requests, (
            "during the hold no request of any kind reaches NJ Transit: nothing is "
            "re-posting a refused token"
        )

        status = app.status()
        cooldown = status["njt_mint_cooldown"]
        assert cooldown is not None, status
        assert "rejected a freshly minted token" in cooldown["detail"], cooldown
        # From the ladder's base, not doubled: the token NJ Transit refused first
        # had been accepted, so no streak was running when the refusals began.
        assert 0 < cooldown["seconds_remaining"] <= 600, cooldown
        assert status["njt_mint_allowance"]["spent"] == 2, status["njt_mint_allowance"]
        assert status["njt_mint_allowance"]["spent_out"] is False

        # NOT A REASON TO 503, and not NJ Transit's quota either.
        health = app.healthz()
        assert health["status"] == "pass", health
        assert "reasons" not in health, health
        assert "njt-mint-quota" not in health["degraded"], health
        assert app.get("/api/subway-stops"), "one refusing system must not dim the others"


def test_njt_the_daily_allowance_stops_the_app_before_nj_transit_has_to(harness):
    """AUDIT 6, A01: the allowance, end to end, from a cold start.

    The allowance is lowered to two and the cooldown base to a second through their
    seams, because this tier runs in real time and the production hold is ten
    minutes; the day boundary is the unit tests' and the A01 record's to cross, with
    an injected clock. Under `reject-all` from boot, the static warmup and the alert
    poller meet the refusal together: the cold mint, refused within the attempt that
    minted it so no re-mint, a hold of a second, a second cold mint refused the same
    way and a hold of two, and then the next attempt finds the day's allowance spent
    and sends NOTHING, holding to the next Eastern midnight.

    The static warmup's mints are counted with the pollers': it is one of the paths
    to getToken the allowance has to cover, and here it is the one that minted first.

    Hermetic counterparts: backend/tests/test_njt_auth.py section 10, and arms 2 and
    5 of docs/reviews/audit-2026-10-12/a01_njt_fresh_token_rejected.py.
    """
    harness.sim.set_token_mode("reject-all")
    with harness.launch(
        NJT_DAILY_MINT_ALLOWANCE="2",
        NJT_MINT_COOLDOWN_BASE_S="1",
    ) as app:
        status = app.await_status(
            lambda s: (s.get("njt_mint_allowance") or {}).get("spent_out") is True,
            "the app to spend its daily mint allowance and hold",
        )
        allowance = status["njt_mint_allowance"]
        assert allowance["spent"] == 2 and allowance["limit"] == 2, allowance
        cooldown = status["njt_mint_cooldown"]
        assert cooldown is not None, status
        assert "daily NJ Transit mint allowance is spent" in cooldown["detail"], cooldown
        # To the next Eastern midnight, not to a backoff rung of a second.
        assert cooldown["seconds_remaining"] > 60, cooldown

        harness.sim.await_polls("subway:BDFM", 3)
        njt_requests = harness.sim.gtfs_requests() + harness.sim.rt_requests()
        harness.sim.await_polls("subway:BDFM", 3)
        assert harness.sim.mint_requests() == 2, (
            "the allowance is a ceiling on getToken POSTs SENT: two, then nothing; "
            f"got {harness.sim.mint_requests()}"
        )
        # THE SEQUENCE, AS A LOWER BOUND. The second getToken POST waited out the
        # first refusal's one-second hold, so it was a cold mint on a later attempt,
        # not a re-mint inside the first: a futile re-mint lands milliseconds after
        # the mint it follows. A slow machine can only widen the gap.
        gaps = harness.sim.mint_gaps()
        assert len(gaps) == 1 and gaps[0] >= 1.0, (
            f"the second mint did not wait out the first refusal's hold: gaps {gaps}"
        )
        assert harness.sim.gtfs_requests() + harness.sim.rt_requests() == njt_requests, (
            "and with no token left to serve, nothing reaches NJ Transit at all"
        )

        # OURS, AND NOT A REASON TO 503.
        health = app.healthz()
        assert "njt-mint-allowance" in health["degraded"], health
        assert "njt-mint-quota" not in health["degraded"], health
        assert health["status"] == "pass", health
        assert "reasons" not in health, health
        assert app.get("/api/subway-stops"), "a spent NJT allowance must not dim anything else"


# ---------------------------------------------------------------------------
# F1: the degraded states a monitor probing only /api/status could not see
# ---------------------------------------------------------------------------
#
# The audit's HIGH finding: the 6-hourly contract monitor probed /api/status and
# exited 0 through every one of these, so it could tell that production was dead
# but never that it was sick. The classification now lives in /healthz beside the
# state it judges, and these scenarios drive a REAL app into each state and read
# what the probe says about it. The monitor's side of the same wire is pinned
# hermetically in backend/tests/test_contract_monitor.py; what cannot be faked is
# whether the app actually enters the state, which is what this tier is for.


def test_healthz_publishes_nothing_degraded_when_the_app_is_healthy(contract_app):
    """THE GREEN PATH, and it is load-bearing rather than a formality: every
    scenario below asserts a code is PRESENT, and a probe that reported every code
    always would satisfy all of them. A monitor that fails on a healthy deployment
    gets muted within two weeks, which costs more than the blindness it replaced.
    """
    app = contract_app
    app.await_status(lambda s: (s.get("subway_feeds") or {}).get("ok", 0) > 0, "the first poll")
    body = app.await_healthz(lambda h: h.get("status") == "pass", "a healthy readiness probe")
    assert body["degraded"] == [], f"a healthy app must report nothing degraded, got {body}"
    assert "reasons" not in body


def test_a_failed_bus_route_index_reaches_healthz(harness):
    """Every borough zip corrupt, so the index build fails outright.

    Visible at /api/status all along as bus_route_index.status, and the monitor
    never read that key. It is asserted here through /healthz instead of adding a
    second opinion to the monitor, so there is exactly one place that decides what
    "the index is broken" means.
    """
    for borough in ("manhattan", "brooklyn", "bronx", "queens", "staten_island", "mta_bus_co"):
        harness.sim.set_publication(f"bus:{borough}", "corrupt-zip")
    with harness.launch() as app:
        body = app.await_healthz(
            lambda h: "bus-route-index-failed" in h.get("degraded", []),
            "the failed bus route index to reach the readiness probe",
        )
        # A GATING code, so the probe answers 503 and says why in prose too. The
        # index is a build this deployment owns, unlike a lagging upstream.
        assert body["status"] == "fail"
        assert any("index" in reason for reason in body["reasons"])
        assert app.status()["bus_route_index"]["status"] == "failed"


def test_stale_upstream_content_reaches_healthz_without_taking_the_app_down(harness):
    """The frozen-upstream blind spot, now visible.

    test_a_frozen_upstream_leaves_every_liveness_signal_green pins the decision
    that content sameness is never read as staleness. This is the other half: the
    content CLOCK falling behind is read, and it is reported without touching the
    status code. That code answers whether this build may go live, and Railway
    stops reading it once the deployment is live (see models.HEALTH_GATING_CODES),
    so a lagging upstream must reach a human through `degraded` rather than by
    refusing a deploy it has nothing to do with.

    PATH alone goes stale, so the app keeps a fresh feed and stays ready; that is
    what makes this a test of the new code rather than of "no feed is fresh".
    """
    harness.sim.set_mode("PATH", "stale")
    with harness.launch() as app:
        body = app.await_healthz(
            lambda h: "feed-content-stale" in h.get("degraded", []),
            "stale upstream content to reach the readiness probe",
        )
        assert body["status"] == "pass", "a lagging upstream is not a reason to refuse a build"
        assert "reasons" not in body
        status = app.status()
        # THE POINT, stated as the two numbers that disagree: the poll is young and
        # the content is old. Everything the pre-F1 monitor read is the first one.
        assert status["feeds"]["path"]["age_s"] < 90
        assert status["feeds"]["path"]["feed_age_s"] > 90
        assert (status.get("path_feeds") or {}).get("ok") == 1, "the fetch itself still succeeds"


def test_most_subway_groups_down_reaches_healthz(harness):
    """Five of the eight line groups erroring: a mostly dark map behind a 200.

    subway_feeds has published {total, ok, failed} on /api/status all along and
    the monitor never read it. The majority threshold lives in the probe, with its
    reasoning, rather than here or in the monitor.
    """
    down = ("ACE", "BDFM", "G", "JZ", "NQRW")
    for group in down:
        harness.sim.set_mode(f"subway:{group}", "error")
    with harness.launch() as app:
        body = app.await_healthz(
            lambda h: "subway-groups-down" in h.get("degraded", []),
            "a mostly dark subway to reach the readiness probe",
        )
        # Not gating, for the same reason as stale content: the groups are upstream,
        # so refusing this build would not bring them back and the probe is not read
        # again once the build is live. The rider still gets three lines.
        assert body["status"] == "pass"
        health = app.status()["subway_feeds"]
        assert health["ok"] == len(SUBWAY_GROUPS) - len(down)
        assert sorted(health["failed"]) == sorted(down)


def test_exactly_half_the_subway_groups_down_is_not_a_majority(harness):
    """The other side of the line, placed ON the boundary rather than near it.

    FOUR of eight, not three. Three is comfortably a minority and would pass under
    a `>=` rule just as happily as under `>`, so a scenario built on it cannot see
    the difference between the two and pins nothing about where the line is; the
    mutation run caught exactly that and this is the corrected version. Four is
    where `(total - ok) * 2 > total` and `>= total` disagree, so this is the case
    that holds the rule in place. The rider still has half the map.
    """
    down = ("ACE", "BDFM", "G", "JZ")
    for group in down:
        harness.sim.set_mode(f"subway:{group}", "error")
    with harness.launch() as app:
        app.await_status(
            lambda s: len((s.get("subway_feeds") or {}).get("failed", [])) == len(down),
            "the four down groups to be recorded",
        )
        body = app.healthz()
        assert body["status"] == "pass"
        assert "subway-groups-down" not in body["degraded"]


def test_one_subway_group_down_reaches_healthz_as_qualified_observations(contract_app):
    """ONE line group erroring, which no other code has anything to say about.

    One of eight is far below subway-groups-down's majority, and the subway endpoint's
    content header is a min() over the groups that DECODED, so feed-content-stale stays
    quiet too. Before contract 6.2 this state reached no code at all: the failed group's
    rows were carried forward as retained and then dropped past the cap while /healthz
    reported nothing. The rule and its measured threshold are at
    models.HEALTH_OBSERVATIONS_QUALIFIED. Hermetic counterparts:
    backend/tests/test_health_observations.py (every clause) and test_api.py's
    test_healthz_qualified_observations_are_not_stale_content (a carried-forward group
    aging past the band through the real refresh path).

    THE OPERATOR BAND FROM BELOW, THEN THE DROPPED HALF, in the order a real outage walks
    them. While the group's rows are carried forward (every one stamped `retained`, and
    every one seconds old) its riders read "showing last known" and the probe says
    NOTHING: the code tells an operator at the header band's 600 s, never on a failed
    poll. Then the rows are dropped once the harness's compressed FEED_RETENTION_MAX_S
    has passed, the fallback ladder's last rung, and the code fires. In production the
    cap is 600 s too, so both roads reach the operator at about ten minutes; the harness
    compresses the cap and never the band, which is why this scenario can show only the
    second road. The quiet body is read between two /api/subways reads showing one and
    the same retention window, so it cannot be one computed before ACE failed; the
    dropped phase is observed on /api/subways in the same predicate that judges the
    probe body, so neither can be satisfied by the other.

    THE DROPPED HALF IS READ AGAIN at least one whole ACE poll after the cap poll. By
    then the merge has opened a new retention window for ACE with nothing left to carry,
    and the code must still be there, because the rule ages the outage from ACE's last
    decode rather than reading its retention clock (routes/status.py's _was_dropped). A
    first version published the code on the cap poll alone, once per window.

    WHAT THIS TIER CANNOT SHOW is a rider's board changing. Every simulated group serves
    the same capture and combine_group_arrivals dedups trips across groups, so the
    survivors carry the failed group's trips (UpstreamSim._build_state says so). The
    rule reads the PER-GROUP index, which still attributes each row to its group, and
    that index is what this scenario witnesses.
    """
    qualified = "observations-qualified"
    app = contract_app
    app.await_status(
        lambda s: (s.get("subway_feeds") or {}).get("ok") == len(SUBWAY_GROUPS),
        "every subway group to decode once",
    )
    # The healthy baseline, and it is what gives the rest meaning: a probe that always
    # reported this code would satisfy every assertion below.
    baseline = app.await_healthz(lambda h: h.get("status") == "pass", "a healthy readiness probe")
    assert baseline["degraded"] == [], baseline

    app.sim.set_mode("subway:ACE", "error")

    def ace() -> dict:
        return app.get("/api/subways")["systems"]["ACE"]

    def carried_forward(h: dict) -> bool:
        block = ace()
        return block["ok"] is False and block["retained_since"] is not None

    app.await_healthz(carried_forward, "ACE's rows to be carried forward")
    # Read again at once: the window is FEED_RETENTION_MAX_S long, so the group is
    # still inside it, and its start is what the closing check measures from.
    retained_at = ace()["retained_since"]
    assert retained_at is not None
    # THE PROBE, READ INSIDE THAT WINDOW. The await's own body is read BEFORE its
    # predicate looks at ACE, so it can predate the failure, and a body from then says
    # nothing whatever the rule does with carried-forward rows. This one is read after
    # the failure was seen, between two reads of one and the same retention window.
    retained = app.healthz()
    after = ace()
    assert after["ok"] is False and after["retained_since"] == retained_at, after
    assert after["routes"], f"ACE's trains must really be carried forward: {after}"
    assert retained["status"] == "pass"
    assert "reasons" not in retained
    # THE OPERATOR IS NOT TOLD YET. ACE's riders are shown carried-forward rows seconds
    # old, which their boards say in words; nothing about that is past the operator
    # band, and no other code has anything to say about one group of eight.
    assert retained["degraded"] == [], (
        f"a group carried forward for seconds must reach no code (not this one, not "
        f"feed-content-stale, not subway-groups-down), got {retained}"
    )

    def dropped_and_reported(h: dict) -> bool:
        block = ace()
        return (
            qualified in h.get("degraded", [])
            and block["ok"] is False
            and block["retained_since"] is None
        )

    dropped = app.await_healthz(
        dropped_and_reported,
        "ACE's retention cap to fire, dropping its rows while the probe keeps reporting them",
        deadline_s=90,
    )
    held_for = time.time() - retained_at
    assert held_for >= float(CONTRACT_TIMING["FEED_RETENTION_MAX_S"]) * 0.5, (
        f"the retention window collapsed: rows were carried for only {held_for:.1f}s "
        f"against a {CONTRACT_TIMING['FEED_RETENTION_MAX_S']}s cap"
    )
    assert dropped["status"] == "pass"
    assert "reasons" not in dropped
    assert dropped["degraded"] == [qualified], dropped
    assert ace()["routes"] == [], "the cap emptied the group, so it covers no markers now"

    # PAST THE CAP POLL, NOT ONLY ON IT. Two more ACE fetches mean at least one whole poll
    # has landed since the one the predicate caught, and on that poll the merge opened a
    # new window for ACE with nothing to carry, the state a first version read as quiet.
    app.sim.await_polls("subway:ACE", 2)
    later = app.healthz()
    block = ace()
    assert block["ok"] is False and block["routes"] == [], block
    assert later["status"] == "pass" and later["degraded"] == [qualified], (
        f"the code must hold on every poll of the outage, not only the cap poll: got "
        f"{later} with ACE's block {block}"
    )
