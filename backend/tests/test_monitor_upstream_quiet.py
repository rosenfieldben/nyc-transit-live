"""Tests for the upstream-only alarm: production:healthz naming the feeds whose content is
past the app's cutoff, the one pure function that calls a run upstream-only, and what the
push file, the push and the issue do with that verdict.

THE CASE (claude/monitor-upstream-quiet). Since about 05:54 UTC on 2026-12-06 the LIRR's
public feed has published in snapshots about ten minutes apart, with no vehicle records.
Production polls it correctly and reports feed-content-stale, so every scheduled run was
red on production:healthz and pushed at high priority for something nobody here can fix,
and the line named no feed. Run 496 (id 47699033744, scheduled, on 23aaff0, created
2026-12-06 20:39:56 UTC) printed `railroad-realtime ... LIRR header 208s old` beside
`production:healthz: degraded: feed-content-stale`, and its push went at high priority.
Ben chose quiet for that shape: the run stays red and its lines are unchanged, the push
goes at ntfy's low priority with a title that says upstream only and names the feeds, and
no issue is opened. Every other failure is exactly as loud as before.

Every expectation is a literal. Nothing here reaches the network, ntfy or GitHub. The
scripts live under scripts/ (not an importable package), so they are loaded from their
file paths, as the other monitor tests load them. Production's numbers for the LIRR are
Claude's read at 01:53 UTC on 2026-12-07 (feeds.railroads age_s 11.1, feed_age_s 171.9);
every other feed's numbers here are invented, and inside the cutoff unless a test says so.
"""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest
from google.transit import gtfs_realtime_pb2 as pb

import cache
import feeds

# pollers imports main, so main is imported first to break the cycle, as
# test_pollers_registry.py does.
import main as _app_module  # noqa: F401
import pollers

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


cm = _load("contract_monitor")
mp = _load("monitor_push")
mi = _load("monitor_issue")


def NO_SLEEP(_seconds):
    pass


# The run's one clock, and production's served_at, which these tests set equal.
NOW = 1000.0

BASE = "https://app.example"
STATUS = f"{BASE}/api/status"
HEALTH = f"{BASE}/healthz"
RAILROADS = f"{BASE}/api/railroads"
NJT_ROUTES = f"{BASE}/api/njt-routes"
BOARD = f"{BASE}/api/subway-arrivals/G08"


class Fetch:
    """url -> bytes (HTTP 200), an int (that status, empty body), or a list of those
    consumed one per call. Every requested URL is recorded, in order."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def __call__(self, url, headers=None, params=None, files=None):
        self.calls.append(url)
        if url not in self.mapping:
            return cm.FetchResult(500, b"")
        value = self.mapping[url]
        if isinstance(value, list):
            value = value.pop(0)
        if isinstance(value, int):
            return cm.FetchResult(value, b"")
        return cm.FetchResult(200, value)


def _feed(age_s, feed_age_s, **extra):
    """One /api/status feeds entry: polled age_s ago, its content feed_age_s old at that
    poll, no error."""
    fetched_at = None if age_s is None else NOW - age_s
    entry = {"fetched_at": fetched_at, "age_s": age_s, "feed_age_s": feed_age_s}
    entry["last_error"] = None
    entry.update(extra)
    return entry


RUN_496_FEEDS = {
    "buses": _feed(8.0, 21.0),
    "subways": _feed(3.2, 9.6),
    "railroads": _feed(11.1, 171.9),
    "path": _feed(3.0, 4.0),
    "ferry": _feed(10.0, 30.0),
    "njt": _feed(5.0, 22.0),
}

FAMILIES_CLEAN = {
    "subway_feeds": {"total": 8, "ok": 8, "failed": []},
    "railroad_feeds": {"total": 2, "ok": 2, "failed": []},
    "path_feeds": {"total": 1, "ok": 1, "failed": []},
    "ferry_feeds": {"total": 1, "ok": 1, "failed": []},
    "njt_feeds": {"total": 1, "ok": 1, "failed": []},
}


def _status(feeds_over=None, **top):
    """An /api/status payload as check_production hands it over: run 496's feeds with
    `feeds_over` laid on top, every family block clean, and `top` laid over the rest."""
    payload = {"served_at": NOW, "feeds": {**RUN_496_FEEDS, **(feeds_over or {})}}
    payload.update(FAMILIES_CLEAN)
    payload.update(top)
    return payload


def _railroads(systems=None):
    """An /api/railroads body. The default is run 496's: the LIRR decoded 11.1 s ago with
    a header 171.9 s older than that decode, Metro-North decoded with no content clock,
    which is what production publishes for it by policy."""
    if systems is None:
        systems = {"LIRR": (988.9, 817.0), "MNR": (988.9, None)}
    blocks = {
        name: {
            "fetched_at": decoded,
            "feed_timestamp": clock,
            "ok": True,
            "retained_since": None,
            "routes": None,
        }
        for name, (decoded, clock) in systems.items()
    }
    return json.dumps(
        {
            "fetched_at": 988.9,
            "feed_timestamp": 817.0,
            "served_at": NOW,
            "data": [],
            "systems": blocks,
        }
    ).encode()


def _healthz(codes=("feed-content-stale",)):
    return json.dumps({"status": "pass", "degraded": list(codes)}).encode()


def _health(codes=("feed-content-stale",), status=None, railroads=None):
    """production:healthz's line and reading for one /healthz, with the /api/status
    payload and the /api/railroads answer given, and the URLs it requested."""
    mapping = {HEALTH: _healthz(codes)}
    if railroads is not None:
        mapping[RAILROADS] = railroads
    fetch = Fetch(mapping)
    line, reading = cm._production_health(
        fetch,
        NO_SLEEP,
        HEALTH,
        None,
        status=_status() if status is None else status,
        railroads_url=RAILROADS,
    )
    return line, reading, fetch.calls


RUN_496_LINE = (
    "degraded: feed-content-stale; content past the app's 90s cutoff: railroads (LIRR) "
    "polled 11.1s ago with content 171.9s old"
)


def lirr_stale():
    return cm.StaleFeed(
        name="railroads",
        label="railroads (LIRR)",
        poll_age_s=11.1,
        content_age_s=171.9,
        poll_error="",
        systems=("LIRR",),
        unnamed_systems=0,
        # fetched_at 988.9 less feed_age_s 171.9: the header production holds.
        content_clock=817.0,
    )


def subways_stale():
    return cm.StaleFeed(
        name="subways",
        label="subways",
        poll_age_s=3.2,
        content_age_s=120.8,
        poll_error="",
        systems=(),
        unnamed_systems=0,
        content_clock=876.0,
    )


def reading_496():
    return cm.HealthReading(
        failing=("feed-content-stale",), unknown=0, stale=(lirr_stale(),), unnamed=0
    )


# The LIRR header run 496's railroad-realtime line printed, 208 s before the run's clock,
# and every subway group current. Run 496 and Claude's read of production are two moments,
# so this read (792) is older than the header production holds (817), which the verdict
# allows: production holds content no older than this run read.
LIRR_HEADER_496 = NOW - 208.0
SUBWAY_CURRENT = {group: NOW - 5.0 for group in feeds.SUBWAY_FEED_URLS}
UPSTREAM_496 = {"subways": SUBWAY_CURRENT, "railroads": {"LIRR": LIRR_HEADER_496}}

# Run 496's 23 lines in its order, by name and status (its log, read on this branch).
RUN_496_STATUSES = [
    ("subway-static", "PASS"),
    ("railroad-static", "PASS"),
    ("path-static", "WARN"),
    ("ferry-static", "PASS"),
    ("njt-static", "PASS"),
    ("subway-realtime", "PASS"),
    ("railroad-realtime", "PASS"),
    ("path-realtime", "PASS"),
    ("ferry-realtime", "PASS"),
    ("alerts-realtime", "PASS"),
    ("njt-realtime", "PASS"),
    ("bus-realtime", "WARN"),
    ("production:status", "PASS"),
    ("production:statics", "PASS"),
    ("production:feeds", "PASS"),
    ("production:alerts", "PASS"),
    ("production:railroad-positions", "PASS"),
    ("production:njt-schedule", "PASS"),
    ("production:served_at", "PASS"),
    ("production:healthz", "FAIL"),
    ("production:njt-routes", "PASS"),
    ("production:board-clock", "PASS"),
    ("production:board-contributors", "PASS"),
]


def _run_496(**statuses):
    """Run 496's results, any line's status changed by name, production:healthz carrying
    the line this branch prints for it."""
    return [
        cm.Result(
            name,
            statuses.get(name, status),
            RUN_496_LINE if name == "production:healthz" else "",
        )
        for name, status in RUN_496_STATUSES
    ]


QUIET_496_REASON = (
    "railroads (LIRR): production's poll is fresh and carries no error, and this run's "
    "own read of LIRR's header is 208s old, no newer than production's"
)


def verdict_496():
    return cm.UpstreamVerdict(quiet=True, reasons=(QUIET_496_REASON,), feeds=(lirr_stale(),))


# ---------------------------------------------------------------------------
# a. The line names the feed
# ---------------------------------------------------------------------------


def test_run_496_names_the_lirr_with_both_ages():
    line, reading, calls = _health(railroads=_railroads())
    assert line == cm.Result("production:healthz", cm.FAIL, RUN_496_LINE)
    assert reading == reading_496()
    # /api/railroads is read once, after /healthz, and only because railroads is past
    # the cutoff: it is where production says which railroad.
    assert calls == [HEALTH, RAILROADS]


def test_the_cutoff_is_the_apps_own_constant():
    """Imported, not mirrored: the line names exactly the feeds the probe counted."""
    assert cm.FEED_STALE_AFTER_S == cache.FEED_STALE_AFTER_S == 90


@pytest.mark.parametrize(
    ("content", "lirr", "detail", "calls"),
    [
        pytest.param(89.9, None, "degraded: feed-content-stale", [HEALTH], id="89.9s-inside"),
        pytest.param(
            90.0,
            (990.0, 900.0),
            "degraded: feed-content-stale; content past the app's 90s cutoff: railroads (LIRR) "
            "polled 11.1s ago with content 90.0s old",
            [HEALTH, RAILROADS],
            id="90.0s-past",
        ),
    ],
)
def test_the_cutoff_edge_is_the_apps_own(content, lirr, detail, calls):
    """production's rule (routes/status.py): content is fresh while feed_age is under
    FEED_STALE_AFTER_S, so 90.0 s exactly is past it."""
    status = _status({"railroads": _feed(11.1, content)})
    railroads = _railroads({"LIRR": lirr, "MNR": (990.0, None)}) if lirr else None
    line, _reading, got = _health(status=status, railroads=railroads)
    assert line.detail == detail
    assert got == calls


def test_no_railroads_read_when_only_another_feed_is_past_the_cutoff():
    status = _status({"subways": _feed(3.2, 120.8), "railroads": _feed(11.1, 40.0)})
    line, reading, calls = _health(status=status)
    assert line.detail == (
        "degraded: feed-content-stale; content past the app's 90s cutoff: subways polled 3.2s "
        "ago with content 120.8s old"
    )
    assert reading.stale == (subways_stale(),)
    assert calls == [HEALTH]


def test_two_feeds_past_the_cutoff_are_both_named_in_the_apps_order():
    status = _status({"subways": _feed(3.2, 120.8)})
    line, reading, _calls = _health(status=status, railroads=_railroads())
    assert line.detail == (
        "degraded: feed-content-stale; content past the app's 90s cutoff: subways polled 3.2s "
        "ago with content 120.8s old, railroads (LIRR) polled 11.1s ago with content 171.9s old"
    )
    assert reading.stale == (subways_stale(), lirr_stale())


def test_a_feed_key_outside_the_closed_set_is_counted_never_quoted():
    """Names and numbers only: a served key is printed only when it is one of the app's
    six, and then as this file's own literal."""
    status = _status(
        {"railroads": _feed(11.1, 4.0), "Railroads](https://e.example)": _feed(1.0, 500.0)}
    )
    line, reading, calls = _health(status=status)
    assert line.detail == (
        "degraded: feed-content-stale; content past the app's 90s cutoff: 1 feed with an "
        "unrecognized name"
    )
    assert reading == cm.HealthReading(
        failing=("feed-content-stale",), unknown=0, stale=(), unnamed=1
    )
    assert calls == [HEALTH]


def test_a_railroad_system_outside_the_closed_set_is_counted_never_quoted():
    railroads = _railroads(
        {"LIRR": (988.9, 817.0), "MNR": (988.9, None), "LIRR<img src=x>": (988.9, 700.0)}
    )
    line, reading, _calls = _health(railroads=railroads)
    assert line.detail == (
        "degraded: feed-content-stale; content past the app's 90s cutoff: railroads (LIRR, 1 "
        "with an unrecognized name) polled 11.1s ago with content 171.9s old"
    )
    assert reading.stale[0].systems == ("LIRR",)
    assert reading.stale[0].unnamed_systems == 1


@pytest.mark.parametrize(
    ("answer", "label"),
    [
        pytest.param(
            [503, 503],
            "railroads (no system named: /api/railroads unreachable (HTTP 503))",
            id="unreachable",
        ),
        pytest.param(
            b"<html>", "railroads (no system named: /api/railroads non-JSON)", id="non-json"
        ),
        pytest.param(
            b'{"data": []}',
            "railroads (no system named: /api/railroads serves no systems)",
            id="no-systems",
        ),
        pytest.param(
            _railroads({"LIRR": (988.9, 948.9), "MNR": (988.9, None)}),
            "railroads (no system past the cutoff on /api/railroads)",
            id="none-past",
        ),
    ],
)
def test_when_production_does_not_say_which_railroad_the_line_says_why(answer, label):
    line, reading, _calls = _health(railroads=answer)
    assert line.detail == (
        f"degraded: feed-content-stale; content past the app's 90s cutoff: {label} polled "
        "11.1s ago with content 171.9s old"
    )
    assert reading.stale[0].label == label
    assert reading.stale[0].systems == ()


def test_an_unreadable_poll_age_is_said_and_not_invented():
    status = _status({"railroads": _feed(None, 171.9)})
    line, reading, _calls = _health(status=status, railroads=_railroads())
    assert line.detail == (
        "degraded: feed-content-stale; content past the app's 90s cutoff: railroads (LIRR) "
        "with content 171.9s old, its poll age unreadable"
    )
    assert reading.stale[0].poll_age_s is None


@pytest.mark.parametrize(
    ("status", "poll_error"),
    [
        pytest.param(
            _status({"railroads": _feed(11.1, 171.9, last_error={"status": 502, "detail": "x"})}),
            "its last_error is set",
            id="last-error",
        ),
        pytest.param(
            _status(
                {
                    "railroads": {
                        key: value
                        for key, value in _feed(11.1, 171.9).items()
                        if key != "last_error"
                    }
                }
            ),
            "it shows no last_error",
            id="no-last-error-key",
        ),
        pytest.param(
            _status(railroad_feeds={"total": 2, "ok": 1, "failed": ["MNR"]}),
            "railroad_feeds names 1 failing",
            id="family-failing",
        ),
        pytest.param(
            _status(railroad_feeds=None), "railroad_feeds unreadable", id="family-unreadable"
        ),
    ],
)
def test_the_reading_carries_any_error_on_the_stale_feeds_poll(status, poll_error):
    line, reading, _calls = _health(status=status, railroads=_railroads())
    assert line.detail == RUN_496_LINE
    assert reading.stale[0].poll_error == poll_error


def test_the_codes_besides_and_the_unrecognized_are_in_the_reading():
    line, reading, _calls = _health(
        codes=("feed-content-stale", "subway-groups-down", "njt-schedule-behind", "brand-new"),
        railroads=_railroads(),
    )
    assert line.status == cm.FAIL
    assert reading == cm.HealthReading(
        failing=("feed-content-stale", "subway-groups-down"),
        unknown=1,
        stale=(lirr_stale(),),
        unnamed=0,
    )


def test_a_line_without_feed_content_stale_reads_no_feed():
    """The naming is for feed-content-stale only: any other code leaves the line as it was
    and asks nothing more of the deployment."""
    line, reading, calls = _health(codes=("subway-groups-down",), railroads=_railroads())
    assert line.detail == "degraded: subway-groups-down"
    assert reading == cm.HealthReading(
        failing=("subway-groups-down",), unknown=0, stale=(), unnamed=0
    )
    assert calls == [HEALTH]


def test_a_healthz_with_nothing_to_classify_has_no_reading():
    # 500, not 503: a 503 is /healthz answering (_HEALTH_ANSWERED).
    fetch = Fetch({HEALTH: [500, 500]})
    line, reading = cm._production_health(
        fetch, NO_SLEEP, HEALTH, None, status=_status(), railroads_url=RAILROADS
    )
    assert line == cm.Result("production:healthz", cm.FAIL, "/healthz unreachable (HTTP 500)")
    assert reading is None


def _production_fetch(status_payload, railroads=None):
    first = {**status_payload, "served_at": NOW}
    second = {**status_payload, "served_at": NOW + cm.PRODUCTION_REPLAY_PROBE_GAP_S}
    mapping = {
        STATUS: [json.dumps(first).encode(), json.dumps(second).encode()],
        HEALTH: _healthz(),
        NJT_ROUTES: b"[]",
        BOARD: b"{}",
    }
    if railroads is not None:
        mapping[RAILROADS] = railroads
    return Fetch(mapping)


@pytest.mark.parametrize(
    "configured",
    [
        "https://app.example",
        "https://app.example/",
        "https://app.example/api/status",
        "https://app.example/api/status/",
    ],
    ids=["base", "base-slash", "full-status", "full-status-slash"],
)
def test_check_production_reads_railroads_off_the_one_variable(configured):
    """/api/railroads resolves from MONITOR_STATUS_URL in either form, as every other path
    does, and is read after /healthz and before /api/njt-routes, once."""
    fetch = _production_fetch(_status(), _railroads())
    results, reading = cm._production(fetch, NO_SLEEP, NOW, configured)
    assert fetch.calls == [STATUS, STATUS, HEALTH, RAILROADS, NJT_ROUTES, BOARD]
    healthz = next(r for r in results if r.name == "production:healthz")
    assert healthz.detail == RUN_496_LINE
    assert reading == reading_496()
    assert (
        cm.check_production(_production_fetch(_status(), _railroads()), NO_SLEEP, NOW, configured)
        == results
    )


@pytest.mark.parametrize(
    ("skip", "configured"), [(True, BASE), (False, None)], ids=["skipped", "unset"]
)
def test_production_unread_has_no_reading(skip, configured):
    results, reading = cm._production(Fetch({}), NO_SLEEP, NOW, configured, skip=skip)
    assert len(results) == 1
    assert reading is None


# ---------------------------------------------------------------------------
# The direct read the verdict compares with: railroad-realtime's LIRR header, carried
# ---------------------------------------------------------------------------


def _rt(header_ts):
    feed = pb.FeedMessage()
    feed.header.gtfs_realtime_version = "2.0"
    if header_ts is not None:
        feed.header.timestamp = int(header_ts)
    return feed.SerializeToString()


@pytest.mark.parametrize(
    ("lirr", "headers", "detail"),
    [
        pytest.param(
            _rt(LIRR_HEADER_496),
            {"LIRR": 792.0},
            "2 feeds decoded, direction inference ran; LIRR header 208s old, newest entity "
            "clock none",
            id="dated",
        ),
        pytest.param(
            _rt(None),
            {"LIRR": None},
            "LIRR omitted its header timestamp; LIRR header none, newest entity clock none",
            id="headerless",
        ),
        pytest.param(503, {}, "LIRR down (HTTP 503)", id="down"),
    ],
)
def test_railroad_realtime_hands_on_the_header_it_judged(lirr, headers, detail):
    """ONE READ SERVES BOTH, as the subway's does: the LIRR header the line judges and
    prints is the one the verdict compares production with, and Metro-North, whose header
    the app does not read for freshness, is never in it."""

    def fetch():
        return Fetch({"lirr": [lirr, lirr] if isinstance(lirr, int) else lirr, "mnr": _rt(1.0)})

    urls = {"LIRR": "lirr", "MNR": "mnr"}
    result, got = cm._railroad_realtime(fetch(), NO_SLEEP, NOW, {}, feed_urls=urls)
    assert got == headers
    assert result.detail == detail
    assert cm.check_railroad_realtime(fetch(), NO_SLEEP, NOW, {}, feed_urls=urls) == result


def test_run_all_hands_the_reading_and_both_direct_reads_to_the_verdict(monkeypatch):
    """THE PLUMBING. run_all is the one place the verdict's inputs meet: the healthz
    reading from the production section, the subway headers and the LIRR header from the
    upstream checks, and the run's clock. Every other upstream answers 500 here, which
    fails its line and is no part of this test."""
    seen = []
    loud = cm.UpstreamVerdict(quiet=False, reasons=("recorded",), feeds=())

    def record(results, reading, upstream, now):
        seen.append((results, reading, upstream, now))
        return loud

    monkeypatch.setattr(cm, "upstream_only", record)
    upstream = {url: _rt(NOW - 5.0) for url in feeds.SUBWAY_FEED_URLS.values()}
    upstream[feeds.RAILROAD_FEED_URLS["LIRR"]] = _rt(LIRR_HEADER_496)
    upstream[feeds.RAILROAD_FEED_URLS["MNR"]] = _rt(1.0)
    production = _production_fetch(_status(), _railroads())
    fetch = Fetch({**upstream, **production.mapping})
    results, verdict = cm._run_all(fetch, NO_SLEEP, NOW, {"MONITOR_STATUS_URL": BASE})
    assert verdict is loud
    [(handed, reading, direct, now)] = seen
    assert handed == results
    assert reading == reading_496()
    assert direct == {"subways": SUBWAY_CURRENT, "railroads": {"LIRR": LIRR_HEADER_496}}
    assert now == NOW


# ---------------------------------------------------------------------------
# b. The one pure function
# ---------------------------------------------------------------------------


def test_run_496_is_upstream_only():
    verdict = cm.upstream_only(_run_496(), reading_496(), UPSTREAM_496, NOW)
    assert verdict == verdict_496()


def test_two_stale_feeds_both_read_old_here_are_quiet_and_both_named():
    reading = reading_496()._replace(stale=(subways_stale(), lirr_stale()))
    upstream = {
        "subways": {**SUBWAY_CURRENT, "L": NOW - 130.0},
        "railroads": {"LIRR": LIRR_HEADER_496},
    }
    verdict = cm.upstream_only(_run_496(), reading, upstream, NOW)
    assert verdict == cm.UpstreamVerdict(
        quiet=True,
        reasons=(
            "subways: production's poll is fresh and carries no error, and this run's own "
            "read of its oldest header is 130s old, no newer than production's",
            QUIET_496_REASON,
        ),
        feeds=(subways_stale(), lirr_stale()),
    )


@pytest.mark.parametrize("warn_code", ["njt-schedule-behind", "subway-route-unmapped"])
def test_a_warn_code_beside_feed_content_stale_stays_quiet(warn_code):
    """The rule is on the line's FAILING codes: njt-schedule-behind and
    subway-route-unmapped are WARNs on that line, and a run with only WARNs pushes
    nothing at all today. Each goes through the line itself, so the reading is the one
    production:healthz builds (the adversarial round's F11: the first version of this
    test set the reading by hand and sent no WARN code through)."""
    line, reading, _calls = _health(codes=("feed-content-stale", warn_code), railroads=_railroads())
    assert line.status == cm.FAIL
    assert reading == reading_496()
    assert cm.upstream_only(_run_496(), reading, UPSTREAM_496, NOW) == verdict_496()


def _stale(**changed):
    return lirr_stale()._replace(**changed)


@pytest.mark.parametrize(
    ("results", "reading", "upstream", "reasons"),
    [
        pytest.param(
            _run_496(**{"production:njt-schedule": "FAIL"}),
            lambda: reading_496(),
            UPSTREAM_496,
            ("a FAIL besides production:healthz: production:njt-schedule",),
            id="njt-schedule-also-fails",
        ),
        pytest.param(
            _run_496(**{"railroad-static": "FAIL", "production:njt-schedule": "FAIL"}),
            lambda: reading_496(),
            UPSTREAM_496,
            ("a FAIL besides production:healthz: railroad-static, production:njt-schedule",),
            id="two-others-fail",
        ),
        pytest.param(
            _run_496(**{"production:healthz": "PASS"}),
            lambda: reading_496(),
            UPSTREAM_496,
            ("production:healthz is not a FAIL",),
            id="healthz-not-a-fail",
        ),
        pytest.param(
            _run_496(),
            lambda: None,
            UPSTREAM_496,
            ("production:healthz has no classification to read",),
            id="no-reading",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(unknown=1),
            UPSTREAM_496,
            ("production:healthz reports 1 unrecognized code",),
            id="unrecognized-code",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(failing=("feed-content-stale", "subway-groups-down")),
            UPSTREAM_496,
            ("production:healthz also fails on subway-groups-down",),
            id="another-failing-code",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(failing=("subway-groups-down",), stale=()),
            UPSTREAM_496,
            (
                "production:healthz also fails on subway-groups-down",
                "production:healthz does not report feed-content-stale",
                "/api/status names no feed past the app's 90s cutoff",
            ),
            id="no-feed-content-stale",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=()),
            UPSTREAM_496,
            ("/api/status names no feed past the app's 90s cutoff",),
            id="no-feed-named",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(unnamed=2),
            UPSTREAM_496,
            ("2 feeds past the cutoff with an unrecognized name",),
            id="unnamed-feed",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=(_stale(poll_age_s=95.0),)),
            UPSTREAM_496,
            ("railroads (LIRR): production's poll is 95.0s old, past the app's 90s",),
            id="poll-not-fresh",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=(_stale(poll_age_s=None),)),
            UPSTREAM_496,
            ("railroads (LIRR): production's poll age is unreadable",),
            id="poll-age-unreadable",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=(_stale(poll_error="its last_error is set"),)),
            UPSTREAM_496,
            ("railroads (LIRR): production's poll carries an error (its last_error is set)",),
            id="poll-error",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496(),
            {**UPSTREAM_496, "railroads": {"LIRR": NOW - 40.0}},
            (
                "railroads (LIRR): this run's own read of LIRR's header is 40s old, inside "
                "the app's 90s",
            ),
            id="fresh-in-the-direct-read",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496(),
            {**UPSTREAM_496, "railroads": {"LIRR": None}},
            ("railroads (LIRR): this run has no dated read of LIRR's header",),
            id="headerless-in-the-direct-read",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496(),
            {"subways": SUBWAY_CURRENT},
            ("railroads (LIRR): this run has no direct read of it",),
            id="railroads-not-read",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(
                stale=(cm.StaleFeed("path", "path", 3.0, 120.0, "", (), 0, 877.0),)
            ),
            UPSTREAM_496,
            ("path: this run has no direct read of it",),
            id="no-direct-read-of-path",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(
                stale=(
                    _stale(
                        label="railroads (no system named: /api/railroads non-JSON)",
                        systems=(),
                    ),
                )
            ),
            UPSTREAM_496,
            (
                "railroads (no system named: /api/railroads non-JSON): production names no "
                "system to compare with this run's read",
            ),
            id="no-system-named",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(
                stale=(
                    _stale(
                        label="railroads (LIRR, 1 with an unrecognized name)", unnamed_systems=1
                    ),
                )
            ),
            UPSTREAM_496,
            (
                "railroads (LIRR, 1 with an unrecognized name): production names 1 system "
                "this run has no read of",
            ),
            id="unnamed-system",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=(subways_stale(), lirr_stale())),
            UPSTREAM_496,
            ("subways: this run's own read of its oldest header is 5s old, inside the app's 90s",),
            id="one-of-two-fresh-in-the-direct-read",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(
                stale=(_stale(content_age_s=3600.0, content_clock=-2611.0),)
            ),
            UPSTREAM_496,
            ("railroads (LIRR): production's content is 3403s older than this run's own read",),
            id="production-behind-the-lirr",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=(subways_stale()._replace(content_clock=500.0),)),
            {**UPSTREAM_496, "subways": {**SUBWAY_CURRENT, "L": NOW - 130.0}},
            ("subways: production's content is 370s older than this run's own read",),
            id="production-behind-the-subway",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=(_stale(content_clock=None),)),
            UPSTREAM_496,
            ("railroads (LIRR): production's content clock is unreadable",),
            id="content-clock-unreadable",
        ),
        pytest.param(
            _run_496(),
            lambda: reading_496()._replace(stale=(_stale(poll_age_s=90.0),)),
            UPSTREAM_496,
            ("railroads (LIRR): production's poll is 90.0s old, past the app's 90s",),
            id="poll-at-the-edge",
        ),
    ],
)
def test_every_other_failure_stays_loud_and_says_why(results, reading, upstream, reasons):
    """Each case changes one thing about run 496 and names the reason it is loud. The
    reading is built inside the test (a lambda in the case), so that before the verdict's
    types existed each case failed alone rather than the module failing to collect."""
    verdict = cm.upstream_only(results, reading(), upstream, NOW)
    assert verdict == cm.UpstreamVerdict(quiet=False, reasons=reasons, feeds=())


def test_the_direct_read_edge_is_the_apps_cutoff_too():
    """Production holds the header this run read (910), so only the read's age decides."""
    reading = reading_496()._replace(stale=(_stale(content_clock=NOW - 90.0),))
    at = cm.upstream_only(_run_496(), reading, {"railroads": {"LIRR": NOW - 90.0}}, NOW)
    inside = cm.upstream_only(_run_496(), reading, {"railroads": {"LIRR": NOW - 89.0}}, NOW)
    assert at.quiet is True
    assert at.reasons == (
        "railroads (LIRR): production's poll is fresh and carries no error, and this run's "
        "own read of LIRR's header is 90s old, no newer than production's",
    )
    assert inside.quiet is False


def test_a_poll_just_inside_the_edge_is_fresh():
    reading = reading_496()._replace(stale=(_stale(poll_age_s=89.9),))
    assert cm.upstream_only(_run_496(), reading, UPSTREAM_496, NOW).quiet is True


def test_a_production_an_hour_behind_a_stale_lirr_is_loud_end_to_end():
    """The adversarial round's F1, through the line: production polls fine and holds the
    LIRR's content from an hour back while the LIRR itself publishes content 208 s old.
    Both are past the cutoff, and it is production that is behind, so it is loud."""
    status = _status({"railroads": _feed(11.1, 3600.0)})
    line, reading, _calls = _health(status=status, railroads=_railroads())
    assert reading.stale[0].content_clock == -2611.0
    verdict = cm.upstream_only(_run_496(), reading, UPSTREAM_496, NOW)
    assert verdict == cm.UpstreamVerdict(
        quiet=False,
        reasons=("railroads (LIRR): production's content is 3403s older than this run's own read",),
        feeds=(),
    )


@pytest.mark.parametrize(
    "age_s",
    [None, float("nan"), float("inf"), -5.0, "11.1", True, 10**400],
    ids=["null", "nan", "infinity", "negative", "text", "bool", "too-large-for-a-float"],
)
def test_a_poll_age_that_is_no_finite_number_is_unreadable_and_loud(age_s):
    """NaN and Infinity are what Python's json reads for those words, and 10**400 is an
    integer float() refuses (the adversarial round's F4 and F9): each reads as no poll age,
    never as a fresh one, and never stops the run."""
    status = _status({"railroads": {**_feed(11.1, 171.9), "age_s": age_s}})
    line, reading, _calls = _health(status=status, railroads=_railroads())
    assert line.detail == (
        "degraded: feed-content-stale; content past the app's 90s cutoff: railroads (LIRR) "
        "with content 171.9s old, its poll age unreadable"
    )
    assert reading.stale[0].poll_age_s is None
    verdict = cm.upstream_only(_run_496(), reading, UPSTREAM_496, NOW)
    assert verdict.reasons == ("railroads (LIRR): production's poll age is unreadable",)


@pytest.mark.parametrize(
    "feed_age_s",
    [float("nan"), float("inf"), 10**400, "500", True, None],
    ids=["nan", "infinity", "too-large-for-a-float", "text", "bool", "null"],
)
def test_a_content_age_that_is_no_finite_number_names_no_feed(feed_age_s):
    status = _status({"railroads": {**_feed(11.1, 171.9), "feed_age_s": feed_age_s}})
    line, reading, calls = _health(status=status, railroads=_railroads())
    assert line.detail == "degraded: feed-content-stale"
    assert reading.stale == ()
    assert calls == [HEALTH]


@pytest.mark.parametrize("fetched_at", [None, "988.9", float("nan")], ids=["null", "text", "nan"])
def test_an_unreadable_fetched_at_leaves_the_content_clock_unread(fetched_at):
    status = _status({"railroads": {**_feed(11.1, 171.9), "fetched_at": fetched_at}})
    _line, reading, _calls = _health(status=status, railroads=_railroads())
    assert reading.stale[0].content_clock is None


def test_a_failing_subway_group_is_an_error_on_the_subways_poll():
    """The adversarial round's F8: the subways entry of the family table, the other feed
    that can be called upstream-only."""
    status = _status(
        {"subways": _feed(3.2, 120.8), "railroads": _feed(11.1, 40.0)},
        subway_feeds={"total": 8, "ok": 7, "failed": ["L"]},
    )
    _line, reading, _calls = _health(status=status)
    assert reading.stale[0].poll_error == "subway_feeds names 1 failing"
    upstream = {**UPSTREAM_496, "subways": {**SUBWAY_CURRENT, "L": NOW - 130.0}}
    verdict = cm.upstream_only(_run_496(), reading, upstream, NOW)
    assert verdict.reasons == (
        "subways: production's poll carries an error (subway_feeds names 1 failing)",
    )


def test_the_family_blocks_are_the_ones_api_status_serves():
    import models

    assert set(cm._FEED_FAMILY_HEALTH.values()) <= set(models.StatusResponse.model_fields)
    assert set(cm._FEED_FAMILY_HEALTH) == set(cm.PRODUCTION_FEED_NAMES) - {"buses"}


# ---------------------------------------------------------------------------
# c. What quiet means: the push file, the push, the issue
# ---------------------------------------------------------------------------

QUIET_496_FILE = (
    '{"fails": [{"name": "production:healthz", "detail": "degraded: feed-content-stale; '
    "content past the app's 90s cutoff: railroads (LIRR) polled 11.1s ago with content "
    '171.9s old"}], "counts": {"fail": 1, "warn": 2, "checks": 23}, "upstream_only": '
    '{"feeds": [{"name": "railroads", "systems": ["LIRR"]}], "reasons": ["railroads (LIRR): '
    "production's poll is fresh and carries no error, and this run's own read of LIRR's "
    "header is 208s old, no newer than production's\"]}}"
)

# Run 492's two FAIL lines, verbatim from its log (2026-12-05 20:39:24 UTC), as
# test_monitor_push.py carries them, and the push file the monitor wrote for them before
# this branch, byte for byte.
RUN_492_FAILS = [
    (
        "production:njt-schedule",
        "production's schedule is behind NJ Transit's publication: redeploy (16 of 38 checked "
        "trips contradict the schedule's train number (38 joined, 0 with no identity, 0 "
        "repeated); 0 of 46 against the schedule this run downloaded)",
    ),
    (
        "production:healthz",
        "degraded: feed-content-stale, njt-schedule-behind; for ten minutes of the NJ Transit "
        "decodes that could judge, and through any outage or quiet night since, production's "
        "trains have contradicted the train numbers its schedule gives their trip ids; riders "
        "are shown the trains' own numbers and last stops; production:njt-schedule says "
        "whether a redeploy fixes it, when it has a decode of each side",
    ),
]
RUN_492_RESULTS = (
    [cm.Result(f"pass-{i}", cm.PASS, "p") for i in range(4)]
    + [cm.Result("path-static", cm.WARN, "w"), cm.Result("bus-realtime", cm.WARN, "w")]
    + [cm.Result(f"pass-{i}", cm.PASS, "p") for i in range(4, 19)]
    + [cm.Result(name, cm.FAIL, detail) for name, detail in RUN_492_FAILS]
)
RUN_492_FILE = (
    '{"fails": [{"name": "production:njt-schedule", "detail": "production\'s schedule is '
    "behind NJ Transit's publication: redeploy (16 of 38 checked trips contradict the "
    "schedule's train number (38 joined, 0 with no identity, 0 repeated); 0 of 46 against "
    'the schedule this run downloaded)"}, {"name": "production:healthz", "detail": '
    '"degraded: feed-content-stale, njt-schedule-behind; for ten minutes of the NJ Transit '
    "decodes that could judge, and through any outage or quiet night since, production's "
    "trains have contradicted the train numbers its schedule gives their trip ids; riders "
    "are shown the trains' own numbers and last stops; production:njt-schedule says whether "
    'a redeploy fixes it, when it has a decode of each side"}], "counts": {"fail": 2, '
    '"warn": 2, "checks": 23}}'
)


def loud_492():
    return cm.UpstreamVerdict(
        quiet=False,
        reasons=("a FAIL besides production:healthz: production:njt-schedule",),
        feeds=(),
    )


def test_the_quiet_push_file_gains_the_verdict_and_the_feeds_it_names():
    assert cm.push_file_body(_run_496(), verdict_496()) == QUIET_496_FILE


def test_a_loud_runs_push_file_is_byte_identical_to_before():
    assert cm.push_file_body(RUN_492_RESULTS, loud_492()) == RUN_492_FILE
    assert cm.push_file_body(RUN_492_RESULTS) == RUN_492_FILE


def test_main_writes_the_verdict_and_prints_not_one_line_more(monkeypatch, tmp_path, capsys):
    """The run stays red and its lines are unchanged: main prints the same lines and the
    same counts as it would for a loud run, and exits 1."""
    monkeypatch.setattr(cm, "make_httpx_fetcher", lambda: None)
    monkeypatch.setattr(cm, "_run_all", lambda *a, **k: (_run_496(), verdict_496()))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    path = tmp_path / "monitor-push.json"
    monkeypatch.setenv(cm.PUSH_FILE_VAR, str(path))
    assert cm.main() == 1
    printed = capsys.readouterr().out
    assert printed == cm.format_lines(_run_496()) + "\n1 FAIL, 2 WARN, 23 checks total\n"
    assert path.read_text(encoding="utf-8") == QUIET_496_FILE


RUN_496_URL = "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47699033744"
RUN_496_ENV = {
    "GITHUB_SERVER_URL": "https://github.com",
    "GITHUB_REPOSITORY": "rosenfieldben/nyc-transit-live",
    "GITHUB_RUN_ID": "47699033744",
}
PUSH_FILE = "/runner-temp/monitor-push.json"
# Invented for these tests, shaped like a real topic so read_topic accepts it.
TOPIC = "invented-Topic_0042"

QUIET_496_PAYLOAD = {
    "title": "nyc-transit-live monitor: upstream only: railroads (LIRR)",
    "message": (
        "production:healthz: degraded: feed-content-stale; content past the app's 90s "
        "cutoff: railroads (LIRR) polled 11.1s ago with content 171.9s old\n"
        "upstream only: railroads (LIRR): production's poll is fresh and carries no error, "
        "and this run's own read of LIRR's header is 208s old, no newer than production's\n"
        "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47699033744"
    ),
    "priority": 2,
    "tags": ["warning"],
    "click": "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47699033744",
}


def _files(contents):
    def read_text(path):
        if path not in contents:
            raise FileNotFoundError(path)
        return contents[path]

    return read_text


class FakePost:
    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append((url, body, dict(headers), timeout))
        return self.answers.pop(0), []


def test_ntfys_low_priority_is_2_and_high_stays_4():
    """docs.ntfy.sh/publish, Message priority (read 2026-12-06): 2 is "low", "No vibration
    or sound. Notification will not visibly show up until notification drawer is pulled
    down."; 4 is "high". In a JSON publish, priority is "int (one of: 1, 2, 3, 4, or 5)"."""
    assert mp.PRIORITY_LOW == 2
    assert mp.PRIORITY_HIGH == 4


def test_the_quiet_push_is_low_priority_titled_upstream_only_naming_the_feeds():
    read_text = _files({PUSH_FILE: QUIET_496_FILE})
    mode, fails, quiet = mp.choose({"MONITOR_PUSH_FILE": PUSH_FILE}, read_text)
    assert mode == "upstream-only"
    assert fails == [("production:healthz", RUN_496_LINE)]
    assert quiet == mp.UpstreamOnly(feeds=(("railroads", ("LIRR",)),), reasons=(QUIET_496_REASON,))
    assert mp.choose_mode({"MONITOR_PUSH_FILE": PUSH_FILE}, read_text) == (mode, fails)
    assert mp.push_payload(fails, RUN_496_URL, mode, quiet) == QUIET_496_PAYLOAD


def test_main_sends_the_quiet_push_and_says_so_in_one_line():
    post = FakePost(200)
    printed = []
    env = {**RUN_496_ENV, "NTFY_TOPIC": TOPIC, "MONITOR_PUSH_FILE": PUSH_FILE}
    read_text = _files({PUSH_FILE: QUIET_496_FILE})
    assert mp.main(env, read_text, post, NO_SLEEP, printed.append) == 0
    assert printed == [
        "monitor push: sent 'nyc-transit-live monitor: upstream only: railroads (LIRR)' (HTTP 200)"
    ]
    assert json.loads(post.calls[0][1]) == {"topic": TOPIC, **QUIET_496_PAYLOAD}


def test_two_quiet_feeds_are_both_in_the_title():
    quiet = cm.UpstreamVerdict(
        quiet=True, reasons=("one", "two"), feeds=(subways_stale(), lirr_stale())
    )
    read_text = _files({PUSH_FILE: cm.push_file_body(_run_496(), quiet)})
    mode, fails, upstream = mp.choose({"MONITOR_PUSH_FILE": PUSH_FILE}, read_text)
    payload = mp.push_payload(fails, None, mode, upstream)
    assert payload["title"] == "nyc-transit-live monitor: upstream only: subways, railroads (LIRR)"
    assert payload["message"] == (
        f"production:healthz: {RUN_496_LINE}\nupstream only: one\nupstream only: two"
    )
    assert payload["priority"] == 2


RUN_492_PAYLOAD = {
    "title": "nyc-transit-live monitor: 2 FAIL",
    "message": (
        "production:njt-schedule: production's schedule is behind NJ Transit's publication: "
        "redeploy (16 of 38 checked trips contradict the schedule's train number (38 joined, 0 "
        "with no identity, 0 repeated); 0 of 46 against the schedule this run downloaded)\n"
        "production:healthz: degraded: feed-content-stale, njt-schedule-behind; for ten "
        "minutes of the NJ Transit decodes that could judge, and through any outage or quiet "
        "night since, production's trains have contradicted the train numbers its schedule "
        "gives their trip ids; riders are shown the trains' own numbers and last stops; "
        "production:njt-schedule says whether a redeploy fixes it, when it has a decode of "
        "each side\n"
        "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847"
    ),
    "priority": 4,
    "tags": ["warning"],
    "click": "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
}
RUN_492_URL = "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847"


def test_a_loud_runs_payload_is_byte_identical_to_before():
    """Run 492's push as it went before this branch, through the file this branch's monitor
    writes for it: title, message, priority 4, tags and link, the body's bytes too."""
    read_text = _files({PUSH_FILE: cm.push_file_body(RUN_492_RESULTS, loud_492())})
    mode, fails, quiet = mp.choose({"MONITOR_PUSH_FILE": PUSH_FILE}, read_text)
    assert (mode, quiet) == ("fail", None)
    assert mp.push_payload(fails, RUN_492_URL, mode) == RUN_492_PAYLOAD
    post = FakePost(200)
    env = {
        "GITHUB_SERVER_URL": "https://github.com",
        "GITHUB_REPOSITORY": "rosenfieldben/nyc-transit-live",
        "GITHUB_RUN_ID": "47566626847",
        "NTFY_TOPIC": TOPIC,
        "MONITOR_PUSH_FILE": PUSH_FILE,
    }
    assert mp.main(env, read_text, post, NO_SLEEP, lambda _line: None) == 0
    assert post.calls[0][1] == json.dumps(
        {"topic": TOPIC, **RUN_492_PAYLOAD}, ensure_ascii=False
    ).encode("utf-8")


def test_run_496_made_loud_by_a_second_fail_pushes_at_high_priority():
    results = _run_496(**{"production:njt-schedule": "FAIL"})
    verdict = cm.upstream_only(results, reading_496(), UPSTREAM_496, NOW)
    read_text = _files({PUSH_FILE: cm.push_file_body(results, verdict)})
    mode, fails, quiet = mp.choose({"MONITOR_PUSH_FILE": PUSH_FILE}, read_text)
    payload = mp.push_payload(fails, None, mode, quiet)
    assert (mode, quiet, payload["title"], payload["priority"]) == (
        "fail",
        None,
        "nyc-transit-live monitor: 2 FAIL",
        4,
    )


_QUIET_BLOCK = {
    "feeds": [{"name": "railroads", "systems": ["LIRR"]}],
    "reasons": [QUIET_496_REASON],
}


@pytest.mark.parametrize(
    "block",
    [
        pytest.param([], id="not-an-object"),
        pytest.param({**_QUIET_BLOCK, "feeds": []}, id="no-feeds"),
        pytest.param({**_QUIET_BLOCK, "feeds": "railroads"}, id="feeds-not-a-list"),
        pytest.param({**_QUIET_BLOCK, "feeds": ["railroads"]}, id="feed-not-an-object"),
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "Railroads", "systems": ["LIRR"]}]},
            id="name-outside-the-set",
        ),
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "railroads", "systems": ["lirr"]}]},
            id="system-outside-the-set",
        ),
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "railroads", "systems": "LIRR"}]},
            id="systems-not-a-list",
        ),
        pytest.param({**_QUIET_BLOCK, "feeds": [{"name": "railroads"}]}, id="no-systems"),
        pytest.param({**_QUIET_BLOCK, "reasons": "fine"}, id="reasons-not-a-list"),
        pytest.param({**_QUIET_BLOCK, "reasons": [3]}, id="reason-not-text"),
        pytest.param({"feeds": _QUIET_BLOCK["feeds"]}, id="no-reasons"),
        pytest.param({**_QUIET_BLOCK, "reasons": []}, id="empty-reasons"),
        pytest.param(
            {**_QUIET_BLOCK, "reasons": [QUIET_496_REASON, QUIET_496_REASON]},
            id="more-reasons-than-feeds",
        ),
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "railroads", "systems": ["LIRR", "LIRR"]}]},
            id="duplicate-systems",
        ),
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "railroads", "systems": [["LIRR"]]}]},
            id="system-not-text",
        ),
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "railroads", "systems": []}]},
            id="railroads-with-no-system",
        ),
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "subways", "systems": ["LIRR"]}]},
            id="a-system-on-another-feed",
        ),
        pytest.param(
            {
                "feeds": [
                    {"name": "railroads", "systems": ["LIRR"]},
                    {"name": "railroads", "systems": ["LIRR"]},
                ],
                "reasons": [QUIET_496_REASON, QUIET_496_REASON],
            },
            id="a-feed-named-twice",
        ),
        # The mutation round's survivors at 55be606: each case below breaks one rule alone,
        # where the cases above broke two and so hid the first.
        pytest.param(
            {**_QUIET_BLOCK, "feeds": [{"name": "trams", "systems": []}]},
            id="name-outside-the-set-with-no-system",
        ),
        pytest.param({"feeds": [], "reasons": []}, id="no-feeds-and-no-reasons"),
    ],
)
def test_a_verdict_not_as_the_monitor_writes_it_is_loud(block):
    """A quiet push must be the monitor's word for it. A block any other shape loses the
    quiet and never the push: it goes as a FAIL, at high priority."""
    body = json.loads(QUIET_496_FILE)
    body["upstream_only"] = block
    read_text = _files({PUSH_FILE: json.dumps(body)})
    mode, fails, quiet = mp.choose({"MONITOR_PUSH_FILE": PUSH_FILE}, read_text)
    assert (mode, quiet) == ("fail", None)
    payload = mp.push_payload(fails, None, mode, quiet)
    assert (payload["title"], payload["priority"]) == ("nyc-transit-live monitor: 1 FAIL", 4)


@pytest.mark.parametrize(
    "fails",
    [
        pytest.param(
            [
                {"name": "production:njt-schedule", "detail": "x"},
                {"name": "production:healthz", "detail": RUN_496_LINE},
            ],
            id="two-fails",
        ),
        pytest.param([{"name": "production:feeds", "detail": "x"}], id="another-fail"),
        pytest.param(
            [
                {"name": "production:healthz", "detail": RUN_496_LINE},
                {"name": "production:njt-schedule", "detail": "x"},
            ],
            id="healthz-then-another",
        ),
    ],
)
def test_a_verdict_beside_other_fails_is_loud(fails):
    """The verdict is the monitor's word only beside the FAILs it was given for:
    production:healthz alone (the adversarial round's F6)."""
    body = json.loads(QUIET_496_FILE)
    body["fails"] = fails
    read_text = _files({PUSH_FILE: json.dumps(body)})
    mode, _fails, quiet = mp.choose({"MONITOR_PUSH_FILE": PUSH_FILE}, read_text)
    assert (mode, quiet) == ("fail", None)


def test_the_push_and_the_monitor_share_the_closed_sets():
    """MIRRORED: the push imports only the standard library, so it holds its own copy of
    the names it may put in a title, and the monitor's are the app's own."""
    assert mp.FEED_NAMES == cm.PRODUCTION_FEED_NAMES
    assert cm.PRODUCTION_FEED_NAMES == tuple(name for name, _ in pollers.FEED_REFRESHERS)
    assert mp.RAILROAD_SYSTEMS == cm.RAILROAD_SYSTEMS == tuple(feeds.RAILROAD_FEED_URLS)


class NoGitHub:
    """A GitHub transport that must not be called."""

    def __init__(self):
        self.calls = []

    def __call__(self, method, url, body, headers, timeout):
        self.calls.append((method, url))
        raise AssertionError(f"a request was made: {method} {url}")


QUIET_ISSUE_LINE = (
    "monitor issue: nothing opened: the run failed upstream only (railroads (LIRR)), which "
    "opens no issue, so its low-priority push, not delivered, reaches no one"
)


@pytest.mark.parametrize(
    "token", ["ghs_inventedTokenForTheseTests0000000000", ""], ids=["token", "no-token"]
)
def test_no_issue_and_no_comment_for_a_quiet_run(token):
    """When the quiet push was not delivered, the issue step runs, and makes no request at
    all: not the open-issue list, not a comment, not an issue. It exits 0."""
    github = NoGitHub()
    printed = []
    env = {
        **RUN_496_ENV,
        "GITHUB_API_URL": "https://api.github.com",
        "GITHUB_REPOSITORY_OWNER": "rosenfieldben",
        "GITHUB_TOKEN": token,
        "MONITOR_PUSH_FILE": PUSH_FILE,
    }
    read_text = _files({PUSH_FILE: QUIET_496_FILE})
    assert mi.main(env, read_text, github, printed.append) == 0
    assert printed == [QUIET_ISSUE_LINE]
    assert github.calls == []


def test_an_issue_test_still_opens_its_test_issue_beside_a_quiet_file():
    """issue_test is the dispatch asking to see the fallback, so it is a test whatever file
    is on the runner."""
    assert mi.choose_mode(
        {"MONITOR_ISSUE_TEST": "true", "MONITOR_PUSH_FILE": PUSH_FILE},
        _files({PUSH_FILE: QUIET_496_FILE}),
    ) == ("test", [])


def test_the_issue_script_as_the_workflow_runs_it_for_a_quiet_run(tmp_path):
    """`python3 backend/scripts/monitor_issue.py` over a quiet push file, with no token:
    the entry point prints the one line and exits 0, and no request is possible."""
    path = tmp_path / "monitor-push.json"
    path.write_text(QUIET_496_FILE, encoding="utf-8")
    env = {"PATH": "/usr/bin:/bin", **RUN_496_ENV, "MONITOR_PUSH_FILE": str(path)}
    proc = subprocess.run(
        [sys.executable, str(_SCRIPTS / "monitor_issue.py")],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (0, QUIET_ISSUE_LINE + "\n", "")
