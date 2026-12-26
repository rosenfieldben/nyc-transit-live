"""The walls between this repository's runs and a real host (Release 2, Step 4b): the suite's
(conftest.py) and the audit scripts' (docs/reviews/audit-2026-09-05/_hermetic.py).

Two things of each. A REFUSAL IS HEARD: the wall raises inside app code that takes it for an
upstream that is down, so the test or the script went on and passed, and the smoke test tried
five alert feeds at every run with nobody told. And A PROXY DOES NOT OPEN IT: a client that is
given a proxy on this machine connects to that, which the wall lets through.

Each is a process of its own, since what is tested is what a run's exit says and what a process
does before its first client. Every outside name is under .example, which resolves nowhere.
"""

import importlib.util
import os
import re
import shutil
import socket
import subprocess
import sys
import types
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
BACKEND = TESTS.parent
HERMETIC = BACKEND.parent / "docs" / "reviews" / "audit-2026-09-05"
PROXY_VARS = [
    spelling
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
    for spelling in (name, name.lower())
]


SHELLS_OWN = ("FORCE_COLOR", "PY_COLORS", "PYTEST_ADDOPTS", "PYTEST_PLUGINS")


def run(*args: str, cwd: Path, **env: str) -> subprocess.CompletedProcess:
    path = os.pathsep.join([str(BACKEND), str(HERMETIC), os.environ.get("PYTHONPATH", "")])
    # What a developer's shell asks of pytest is not asked of the one read here.
    shell = {name: v for name, v in os.environ.items() if name not in SHELLS_OWN}
    return subprocess.run(
        [sys.executable, *args],
        cwd=cwd,
        # A wide terminal: pytest cuts its summary's lines to it.
        env={**shell, "PYTHONPATH": path, "COLUMNS": "400", **env},
        capture_output=True,
        text=True,
        timeout=60,
    )


def suite(tmp_path: Path, tests: str, **env: str) -> tuple[int, dict[str, str], str]:
    """These tests under this suite's own conftest, in a process of their own: its exit, what
    each test that did not pass is reported as, and everything it printed, errors last."""
    shutil.copy(TESTS / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "test_inner.py").write_text(tests)
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    done = run("-m", "pytest", "-q", "-rfE", "-p", "no:cacheprovider", cwd=tmp_path, **env)
    lines = re.findall(r"^(FAILED|ERROR) test_inner\.py::(\w+) - (.*)$", done.stdout, re.M)
    said = {name: f"{how}: {why}" for how, name, why in lines}
    return done.returncode, said, done.stdout + done.stderr


SWALLOWS = '''
import socket
import threading

import pytest


def ask(host):
    """What the app does with a refusal: an upstream that is down."""
    try:
        socket.getaddrinfo(host, 443)
    except OSError:
        pass


'''


def test_a_test_that_tries_an_outside_host_fails_and_names_it(tmp_path):
    code, failed, printed = suite(
        tmp_path,
        SWALLOWS
        + """
def test_by_name():
    ask("one.example")
    ask("one.example")
    ask("two.example")


def test_by_address():
    with socket.socket() as s:
        with pytest.raises(ConnectionRefusedError):
            s.connect(("203.0.113.7", 443))


def test_in_a_thread():
    asking = threading.Thread(target=ask, args=("thread.example",))
    asking.start()
    asking.join()


@pytest.fixture
def asks_in_its_setup():
    ask("setup.example")


def test_in_its_setup(asks_in_its_setup):
    pass


@pytest.fixture
def asks_at_its_end():
    yield
    ask("teardown.example")


def test_at_its_end(asks_at_its_end):
    pass


def test_that_fails_by_itself():
    ask("beside.example")
    assert "its own" == "failure"


@pytest.mark.tries_outside_hosts
def test_on_purpose():
    ask("purpose.example")


def test_of_this_machine():
    assert socket.getaddrinfo("localhost", 80) and socket.getaddrinfo("127.0.0.1", 80)
""",
    )
    assert code == 1
    said = "this test tried an outside host, and the wall refused it: "
    assert {name: why.partition(". Stub")[0] for name, why in failed.items()} == {
        "test_by_name": f"FAILED: Failed: {said}one.example (2), two.example (1)",
        "test_by_address": f"FAILED: Failed: {said}203.0.113.7 (1)",
        "test_in_a_thread": f"FAILED: Failed: {said}thread.example (1)",
        "test_in_its_setup": f"FAILED: Failed: {said}setup.example (1)",
        # What a test leaves for its end is an error of the end's, as pytest has it.
        "test_at_its_end": f"ERROR: Failed: {said}teardown.example (1)",
        # Its own failure, and at its teardown what it tried (the later of the two lines).
        "test_that_fails_by_itself": f"ERROR: Failed: {said}beside.example (1)",
    }
    assert "assert 'its own' == 'failure'" in printed
    assert re.search(r"^5 failed, 3 passed, 2 errors in", printed, re.M), printed[-400:]
    assert "purpose.example" not in printed


def test_an_attempt_made_by_importing_the_tests_fails_the_run(tmp_path):
    """No test is running yet, and the first to run did not make it."""
    code, failed, printed = suite(
        tmp_path, SWALLOWS + 'ask("import.example")\n\n\ndef test_nothing():\n    pass\n'
    )
    assert code == pytest.ExitCode.USAGE_ERROR and failed == {}
    assert "importing the tests tried an outside host" in printed and "import.example" in printed
    assert "passed" not in printed


def test_an_attempt_made_after_the_last_test_fails_the_run(tmp_path):
    """By a thread nobody waited for: the test passed, and the process does not."""
    code, failed, printed = suite(
        tmp_path,
        SWALLOWS
        + """
import time


def test_leaves_a_thread():
    threading.Thread(target=lambda: (time.sleep(0.5), ask("late.example"))).start()
""",
    )
    assert code == 1 and failed == {} and "1 passed" in printed
    assert "after the last test, something tried an outside host" in printed
    assert "late.example (1)" in printed


def test_a_refresh_check_nobody_answers_fails_its_test(tmp_path):
    """The suite's stand-in for the refresh's GET is in front of the wall, and the check that
    meets it records a failed transfer and goes on."""
    code, failed, _ = suite(
        tmp_path,
        """
import asyncio

import static_shared


def test_a_check():
    try:
        asyncio.run(static_shared.conditional_get("https://archive.example/a.zip", None))
    except Exception:
        pass  # what check_public does
""",
    )
    assert code == 1 and "https://archive.example/a.zip (1)" in failed["test_a_check"]


def _walls() -> dict[str, types.ModuleType]:
    """The suite's own wall as pytest loaded it, and the scripts', which contain() is not called
    on here and so installs nothing."""
    spec = importlib.util.spec_from_file_location("hermetic_read_only", HERMETIC / "_hermetic.py")
    scripts = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(scripts)
    suites = next(m for m in list(sys.modules.values()) if hasattr(m, "_tried"))
    return {"the suite's": suites, "the scripts'": scripts}


@pytest.mark.parametrize("wall", ["the suite's", "the scripts'"])
@pytest.mark.parametrize(
    "event,args,outside",
    [
        ("socket.getaddrinfo", ("publisher.example", 443, 0, 0, 0), "publisher.example"),
        ("socket.getaddrinfo", (b"publisher.example", 443, 0, 0, 0), "publisher.example"),
        ("socket.getaddrinfo", ("127.publisher.example", 443, 0, 0, 0), "127.publisher.example"),
        ("socket.gethostbyname", ("publisher.example",), "publisher.example"),
        ("socket.gethostbyaddr", ("203.0.113.7",), "203.0.113.7"),
        ("socket.getnameinfo", (("203.0.113.7", 443),), "203.0.113.7"),
        ("socket.connect", (None, ("203.0.113.7", 443)), "203.0.113.7"),
        ("socket.connect", (None, ("2001:db8::7", 443, 0, 0)), "2001:db8::7"),
        ("socket.connect", (None, ("::ffff:203.0.113.7", 443, 0, 0)), "::ffff:203.0.113.7"),
        ("socket.sendto", (None, ("203.0.113.7", 53)), "203.0.113.7"),
        ("socket.sendmsg", (None, ("203.0.113.7", 53)), "203.0.113.7"),
        ("socket.sendmsg", (None, None), None),
        ("socket.connect", (None, "/tmp/a.sock"), None),
        ("socket.connect", (None, ("127.0.0.1", 1)), None),
        ("socket.connect", (None, ("127.8.8.8", 1)), None),
        ("socket.connect", (None, ("::1", 1, 0, 0)), None),
        ("socket.connect", (None, ("::ffff:127.0.0.1", 1, 0, 0)), None),
        ("socket.getaddrinfo", ("LOCALHOST.", 1, 0, 0, 0), None),
        ("socket.getaddrinfo", (None, 1, 0, 0, 0), None),
        ("socket.getaddrinfo", ("0.0.0.0", 1, 0, 0, 0), None),
        ("socket.bind", (None, ("203.0.113.7", 1)), None),
    ],
)
def test_what_is_an_outside_host(event, args, outside, wall):
    """The two walls are two copies, since a script does not import the suite's: one table."""
    assert _walls()[wall]._outside_host(event, args) == outside


SCRIPT = """
import contextlib
import socket
import sys
import threading

import _hermetic

_hermetic.contain()


def ask(host):
    try:
        if host[0].isdigit():
            with socket.socket() as s:
                s.settimeout(1)
                s.connect((host, 9))
        else:
            socket.getaddrinfo(host, 443)
    except OSError:
        pass  # an upstream that is down


how, *hosts = sys.argv[1:]
with _hermetic.on_purpose() if how.startswith("on purpose") else contextlib.nullcontext():
    for host in hosts:
        if how == "in a thread":
            asking = threading.Thread(target=ask, args=(host,))
            asking.start()
            asking.join()
        else:
            ask(host)
if how == "on purpose, and then not":
    ask("after.example")
print("DISPOSITION: FIXED  every recorded expectation held")
sys.exit(0)
"""


@pytest.mark.parametrize(
    "how,hosts,named",
    [
        ("", ["one.example", "two.example", "one.example"], "one.example (2), two.example (1)."),
        ("", ["203.0.113.7"], "203.0.113.7 (1)."),
        ("in a thread", ["thread.example"], "thread.example (1)."),
        ("on purpose, and then not", ["purpose.example"], "refused: after.example (1)."),
        ("on purpose", ["purpose.example"], None),
        ("", ["localhost", "127.0.0.1"], None),
        ("", [], None),
    ],
    ids=["names", "address", "thread", "after on purpose", "on purpose", "this machine", "none"],
)
def test_an_audit_script_that_tries_an_outside_host_fails_and_names_it(how, hosts, named, tmp_path):
    """Whatever it decided about itself: run_all.sh reads the exit, so the tally shows it."""
    done = run("-c", SCRIPT, how, *hosts, cwd=tmp_path)
    assert done.returncode == (1 if named else 0), done.stderr
    assert done.stdout.startswith("DISPOSITION: FIXED"), "its own output is not lost"
    assert named in done.stderr if named else done.stderr == ""


# `machine` is the proxy of the machine's own settings, which on macOS getproxies reads where the
# environment names none: put here in its place, so that every platform has one to ignore. Only
# the names a client reads count as naming one (READ). getproxies takes any other, YARN_HTTPS_PROXY
# say, for a proxy of the scheme "yarn_https" and asks the machine for none, so with one standing
# the port heard nobody, wall or no wall. And only the names the walls set are printed (OWN).
GET = """
    import os
    import urllib.request

    import httpx

    READ = ("http", "https", "all", "no")
    OWN = [f"{name}_proxy" for name in READ] + [f"{name}_PROXY".upper() for name in READ]
    machine = os.environ.get("THE_MACHINES_OWN")
    if machine:
        named = urllib.request.getproxies_environment
        httpx._utils.getproxies = lambda: (
            {name: at for name, at in named().items() if name in READ}
            or {"http": machine, "https": machine}
        )
    print("PROXIES", {name: os.environ[name] for name in OWN if os.environ.get(name)})
    for scheme in ("https", "http"):
        try:
            httpx.get(f"{scheme}://publisher.example/archive.zip", timeout=5)
        except httpx.HTTPError as exc:
            print("REFUSED BY", type(exc.__cause__.__cause__ or exc.__cause__).__name__, exc)
"""


# Five that a workspace had standing, each named like a proxy variable and read by no client here.
OTHERS = {
    "GLOBAL_AGENT_NO_PROXY": "localhost",
    "GLOBAL_AGENT_HTTPS_PROXY": "http://127.0.0.1:9",
    "YARN_HTTPS_PROXY": "http://127.0.0.1:9",
    "DOCKER_HTTPS_PROXY": "http://127.0.0.1:9",
    "npm_config_https_proxy": "http://127.0.0.1:9",
}


@pytest.mark.parametrize("standing", [{}, OTHERS], ids=["", "others standing"])
@pytest.mark.parametrize("named_by", ["the environment", "the machine's settings"])
@pytest.mark.parametrize("wall", ["the suite's", "the scripts'", None])
def test_a_proxy_on_this_machine_does_not_open_the_wall(wall, named_by, standing, tmp_path):
    """A proxy at a port this test listens on. Behind either wall a GET of an outside name is
    refused by it and nothing connects to that port; and with no wall one does, so the port
    would have heard. All of it whatever else the machine's environment names like a proxy."""
    with socket.create_server(("127.0.0.1", 0)) as proxy:
        proxy.settimeout(5)
        at = f"http://127.0.0.1:{proxy.getsockname()[1]}"
        by_environment = named_by == "the environment"
        env = {**dict.fromkeys(PROXY_VARS, at if by_environment else ""), "NO_PROXY": ""}
        env |= {"no_proxy": "", "THE_MACHINES_OWN": "" if by_environment else at, **standing}
        if wall is None:
            asking = subprocess.Popen(
                [sys.executable, "-c", "def ask():" + GET + "\n\nask()"],
                env={**os.environ, **env},
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                heard, _ = proxy.accept()
                with heard:
                    assert heard.recv(100).startswith(b"CONNECT publisher.example:443")
            finally:
                asking.kill()
                asking.wait()
            return
        if wall == "the suite's":
            mark = "import pytest\n\n\n@pytest.mark.tries_outside_hosts\n"
            code, failed, printed = suite(
                tmp_path, f"{mark}def test_get():{GET}    assert 0\n", **env
            )
            assert (code, list(failed)) == (1, ["test_get"])  # failed for its output's sake
            why = "no test reaches publisher.example"
        else:
            done = run(
                "-c",
                f"import _hermetic\n_hermetic.contain()\ndef ask():{GET}\n\nask()",
                cwd=tmp_path,
                **env,
            )
            printed, why = done.stdout, "contained: this script reaches no real host, publisher"
            assert done.returncode == 1 and "publisher.example (2)" in done.stderr
        assert printed.count(why) >= 2, printed
        assert "PROXIES {'no_proxy': '*', 'NO_PROXY': '*'}" in printed
        proxy.setblocking(False)
        with pytest.raises(BlockingIOError):
            proxy.accept()
