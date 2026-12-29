"""Shared helpers for the backend test modules.

pytest's rootless collection puts this directory on sys.path, so test modules
import from here directly (`from conftest import golden_fixture_guard`).
"""

import asyncio
import atexit
import ipaddress
import os
import sys

import pytest

# ---------------------------------------------------------------------------
# No proxy (Release 2, Step 4b), before anything below or any test makes a client
# ---------------------------------------------------------------------------
# A CLIENT THAT IS GIVEN A PROXY CONNECTS TO THE PROXY, and where that listens on this machine
# the wall below lets it through: the outside host's name is only ever in what is sent. (A
# workspace whose HTTPS_PROXY is on loopback ran this suite whole, wall and all, and reached
# five real hosts.) So a client here connects for itself and meets the wall. SET EMPTY, for a
# variable that is absent is one load_dotenv fills; and NO_PROXY=* because with none set
# urllib.request.getproxies, which httpx asks, reads the machine's own proxy settings on macOS.
for _name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
    os.environ[_name] = os.environ[_name.lower()] = ""
os.environ["NO_PROXY"] = os.environ["no_proxy"] = "*"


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
    config.addinivalue_line(
        "markers",
        "tries_outside_hosts: a test of the wall, which tries an outside host on purpose",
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

# Every host refused since the last test was asked about it, in order (_tried).
_REFUSED: list[str] = []


def _outside_host(event: str, args: tuple) -> str | None:
    """The outside host an audit event names, or None: a connection or a datagram to one, or a
    lookup of its name or its address. A name is this machine's when it is localhost, and an
    address when it is loopback's or none in particular, however either is spelled."""
    if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
        at = args[1]
    elif event in ("socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"):
        at = args[:1]
    elif event == "socket.getnameinfo":
        at = args[0]
    else:
        return None
    if not isinstance(at, tuple):
        return None  # a path is a local socket's, and a connected socket's datagram names none
    host = at[0].decode("ascii", "replace") if isinstance(at[0], bytes) else str(at[0] or "")
    try:
        ip = ipaddress.ip_address(host.partition("%")[0])
    except ValueError:
        return None if host.lower().rstrip(".") in ("", "localhost") else host
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return None if ip.is_loopback or ip.is_unspecified else host


def _refuse_real_hosts(event, args):
    """THE WALL UNDER EVERY STUB, on the socket itself: a name or an address that is not this
    machine's is refused, as a publisher that is down refuses.

    WHY A WALL AND NOT ONLY STUBS. From Release 2's Step 4b a running app asks five publishers
    for their archives by itself, one of them at once after a start over a cache, and downloads
    again a railroad system that failed. A test that boots the app and does not know that asks
    the real ones, and passes. (One did already: the lifespan smoke test's alerts poll asked
    five real alert feeds at every run.)

    AND A REFUSAL IS HEARD. It is raised inside app code that takes it for an upstream that is
    down, records it and goes on, so by itself it changes no test's result: the smoke test went
    on trying its five behind this wall, and passed. So each is kept, and the test that made it
    fails (pytest_runtest_call); one made once no test is running fails the run
    (_exit_if_refused). A thread that outlives its test can be heard in a later one.

    THIS PROCESS'S ALONE. A process a test starts has the blank proxy variables above and not
    the wall."""
    if host := _outside_host(event, args):
        _REFUSED.append(host)
        raise ConnectionRefusedError(f"no test reaches {host}")


sys.addaudithook(_refuse_real_hosts)


def _tried(item: pytest.Item | None) -> str | None:
    """What to fail with for the hosts the wall has refused since this was last asked, or None
    for none and for a test marked tries_outside_hosts, the one exception."""
    hosts, _REFUSED[:] = list(_REFUSED), []
    if not hosts or (item is not None and item.get_closest_marker("tries_outside_hosts")):
        return None
    counts = ", ".join(f"{host} ({hosts.count(host)})" for host in dict.fromkeys(hosts))
    return f"tried an outside host, and the wall refused it: {counts}. Stub what asked."


def pytest_collection_finish(session):
    """An attempt made while the test modules were imported is no one test's."""
    if said := _tried(None):
        raise pytest.UsageError(f"importing the tests {said}")


def _exit_if_refused():
    """What the wall refused after the last test ended, to a thread that outlived it: too late
    for any test, so the process says it and exits 1."""
    if said := _tried(None):
        sys.stdout.flush()
        print(f"after the last test, something {said}", file=sys.stderr, flush=True)
        os._exit(1)


atexit.register(_exit_if_refused)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """A refusal during a test, or during its setup, fails it. A test that fails by itself keeps
    its own failure, and the refusal is told at its teardown."""
    result = yield
    if said := _tried(item):
        pytest.fail(f"this test {said}", pytrace=False)
    return result


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item):
    result = yield
    if said := _tried(item):
        pytest.fail(f"this test {said}", pytrace=False)
    return result


@pytest.fixture(autouse=True)
def the_loops_wakes_are_this_tests():
    """main.app's two wakes, unset and bound to no event loop, for every test (item 121).

    A test that starts the app leaves them on app.state bound to a loop that ended with it, and one
    that then drives a poll loop on main.app had it fetch again and again without a sleep, since
    waiting on such a wake raises at once. The app has one event loop and cannot meet it."""
    fresh_wakes(getattr(getattr(sys.modules.get("main"), "app", None), "state", None))


def fresh_wakes(state) -> None:
    for name in ("poll_wake", "alerts_wake"):
        if hasattr(state, name):
            setattr(state, name, asyncio.Event())


@pytest.fixture(autouse=True)
def no_check_reaches_a_publisher():
    """The refresh's conditional GET refuses, in every test that does not put its own in.

    A process that starts over a cache checks each archive at once (Q10), so a test that boots
    the app over archives on disk would otherwise ask the five real publishers for theirs.
    A test of the transfer itself takes the real one by its import (test_static_validators).
    THIS STANDS IN FRONT OF THE WALL, and its refusal is taken by the check for a failed
    transfer, so it is kept with the wall's: the test that asked fails, and is to answer it.

    A patch of its own and not the monkeypatch fixture's, which would then be set up before
    static_state_ends_with_its_test and undone after it."""
    import static_shared

    async def refused(url, held, **kwargs):
        _REFUSED.append(url)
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
