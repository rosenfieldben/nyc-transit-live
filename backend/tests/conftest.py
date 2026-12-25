"""Shared helpers for the backend test modules.

pytest's rootless collection puts this directory on sys.path, so test modules
import from here directly (`from conftest import golden_fixture_guard`).
"""

import os
import sys

import pytest


def golden_fixture_guard(sentinel, gen_script):
    """Gate a module's golden tests on the presence of their fixture.

    Locally, a missing fixture skips loudly, because generating one needs
    egress the developer may not have. In CI (GitHub Actions sets CI=true)
    a missing fixture FAILS instead: 13a and 13b both merged green while
    all ten goldens were dormant, because a skip is invisible in a passing
    summary line. The failure message names the generation script so the
    fix is one command away.
    """
    if sentinel.exists():
        # Inert marker so callers can decorate unconditionally.
        return pytest.mark.skipif(False, reason=f"golden fixture {sentinel.name} present")
    reason = f"golden fixture missing ({sentinel}); run {gen_script} to generate it"
    if os.environ.get("CI"):
        return pytest.mark.missing_golden(reason)
    return pytest.mark.skip(reason=reason)


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "missing_golden(reason): golden fixture absent in CI; fails the test at setup",
    )


def pytest_runtest_setup(item):
    marker = item.get_closest_marker("missing_golden")
    if marker is not None:
        pytest.fail(marker.args[0], pytrace=False)


# ---------------------------------------------------------------------------
# The shared app's static state: what one test holds, no later test finds
# ---------------------------------------------------------------------------

# What main.app holds of the static archives (Release 2, Step 4a): the generations, the
# generations its live rows were decoded under, and the four warmups' own records; and the
# refresh worker, whose records /api/status serves beside the generations (Step 4b).
STATIC_STATE = (
    "static",
    "static_refresh",
    "rows_generations",
    "subway_static_status",
    "railroad_static_status",
    "path_static_status",
    "ferry_static_status",
)


@pytest.fixture(autouse=True)
def static_state_ends_with_its_test():
    """Put main.app's static state back as each test found it.

    A test that boots the real lifespan (the pin of Step 4a, test_api's cold start) leaves
    whatever it loaded on the one app every module shares. Until Step 4a that was eighteen
    separate fields, and a test that set the few it read never met the rest. Now each group's
    status is derived from what is held, so a leftover generation is a loaded archive, and a
    leftover "ready" with none is one still loading, which NJ Transit's first check waits on
    (Q25): a later test would pass or hang by the order the files ran in."""

    def found() -> dict:
        main = sys.modules.get("main")
        state = getattr(getattr(main, "app", None), "state", None)
        return {name: getattr(state, name) for name in STATIC_STATE if hasattr(state, name)}

    before = found()
    yield
    for name in found():
        state = sys.modules["main"].app.state
        if name in before:
            setattr(state, name, before[name])
        else:
            delattr(state, name)


# ---------------------------------------------------------------------------
# No test reaches a real host (Release 2, Step 4b)
# ---------------------------------------------------------------------------

_LOOPBACK = ("", "localhost", "::", "::1", "0.0.0.0")


def _refuse_real_hosts(event, args):
    """THE WALL UNDER EVERY STUB, on the socket itself: a name or an address that is not this
    machine's is refused, as a publisher that is down refuses.

    WHY A WALL AND NOT ONLY STUBS. From Release 2's Step 4b a running app asks five publishers
    for their archives by itself, one of them at once after a start over a cache, and downloads
    again a railroad system that failed. A test that boots the app and does not know that asks
    the real ones, and passes. (One did already: the lifespan smoke test's alerts poll asked
    five real alert feeds at every run, until this.)"""
    if event == "socket.connect":
        host = args[1][0] if isinstance(args[1], tuple) else ""  # a path is a local socket
    elif event in ("socket.getaddrinfo", "socket.gethostbyname"):
        host = args[0]
    else:
        return
    host = host.decode("ascii", "replace") if isinstance(host, bytes) else str(host or "")
    if host not in _LOOPBACK and not host.startswith("127."):
        raise ConnectionRefusedError(f"no test reaches {host}")


sys.addaudithook(_refuse_real_hosts)


@pytest.fixture(autouse=True)
def no_check_reaches_a_publisher():
    """The refresh's conditional GET refuses, in every test that does not put its own in.

    A process that starts over a cache checks each archive at once (Q10), so a test that boots
    the app over archives on disk would otherwise ask the five real publishers for theirs.
    A test of the transfer itself takes the real one by its import (test_static_validators).

    A patch of its own and not the monkeypatch fixture's, which would then be set up before
    static_state_ends_with_its_test and undone after it."""
    import static_shared

    async def refused(url, held, **kwargs):
        raise AssertionError(f"a refresh check in this test asked {url}")

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(static_shared, "conditional_get", refused)
        yield


# ---------------------------------------------------------------------------
# The .env scrub: a developer's real credentials must not reach this suite
# ---------------------------------------------------------------------------

# The credential variables .env carries. NOT env_seams.SEAM_NAMES, and the
# distinction is the point: a seam redirects an upstream and every seam defaults
# to the production literal, so leaving one unset changes nothing. These three are
# the opposite shape. They have no default, the app branches on their PRESENCE,
# and seven tests in this suite assert the behavior of the branch taken when
# they are absent.
#
# NJT_USERNAME and NJT_PASSWORD are the pair those seven tests are about
# (feeds.active_alert_feeds reads them on every call, so a configured NJ Transit
# joins ALERT_FEED_URLS and the alert-health map). BUS_TIME_API_KEY is listed
# beside them because it is the third credential .env holds and the leak this
# fixture closes is not specific to NJ Transit; measured on 2026-09-05, no test in
# this suite depends on it in either direction, so scrubbing it is inert today and
# is here so the next unconfigured-bus test does not have to rediscover this.
CREDENTIAL_VARS = ("NJT_USERNAME", "NJT_PASSWORD", "BUS_TIME_API_KEY")


@pytest.fixture(scope="session", autouse=True)
def scrub_developer_credentials():
    """Run the hermetic suite as an UNCONFIGURED deployment, whatever .env says.

    THE FAILURE THIS REMOVES. backend/env_seams.py calls load_dotenv at import, and
    so does feeds/shared.py, so importing anything in this app copies the
    project-root .env into os.environ. A developer who has actually registered for
    NJ Transit RailData (which the README tells them to do) therefore runs this
    suite with NJT_USERNAME and NJT_PASSWORD set, and seven tests written for an
    unconfigured NJ Transit fail on their machine and only on their machine: three
    in test_api.py, three in test_feeds_alerts.py, plus
    test_alert_health_seeds_a_system_that_gained_credentials in
    test_pollers_concurrency.py, which says the quiet part in its own assertion
    message ("the test environment has no NJT credentials"). CI passes because the
    runner has no .env at all. That is a hermetic suite whose result depends on the
    machine, which is the one property it exists to not have.

    SESSION SCOPED, and once is enough. Both load_dotenv calls are module level, so
    every one of them has already run by the time a session fixture first executes;
    nothing in this suite reloads a module that carries one. Restoring on teardown
    keeps the pytest process honest for anything that runs after it.

    THE OPT-IN IS configure_njt() below. A test that needs a CONFIGURED deployment
    sets the pair through monkeypatch, which overrides this scrub for that test and
    is undone by monkeypatch's own teardown back to the scrubbed state.
    """
    saved = {name: os.environ[name] for name in CREDENTIAL_VARS if name in os.environ}
    for name in saved:
        del os.environ[name]
    try:
        yield
    finally:
        os.environ.update(saved)


def configure_njt(monkeypatch, username="rider", password="secret"):
    """Opt one test back in to a CONFIGURED NJ Transit.

    The counterpart to scrub_developer_credentials, and a named function rather
    than a fixture because both call sites are inside helpers that already hold a
    monkeypatch, not test bodies. The values are deliberately fake: a test that
    wanted the developer's REAL credentials would be a test that reaches NJ
    Transit, which this tier never does.
    """
    monkeypatch.setenv("NJT_USERNAME", username)
    monkeypatch.setenv("NJT_PASSWORD", password)
