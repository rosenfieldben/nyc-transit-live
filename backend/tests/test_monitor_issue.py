"""Tests for the alarm's second route, and for what the push now says when it is refused.

backend/scripts/monitor_issue.py opens a GitHub issue when the push step failed;
backend/scripts/monitor_push.py names a refusal's limits and follows Retry-After; and
.github/workflows/contract-monitor.yml wires the two together. The push's new tests are
here rather than in test_monitor_push.py so that the branch that built this route touched
the existing test files only where an existing expectation changed.

Every expectation is a literal. Nothing here reaches ntfy or GitHub: the transports are
fakes, except in the tests of the real ones, which talk to a server on the loopback
interface. The topic, the token and the owner are invented, except in the replay of run
495, which uses the repository's own name, as GitHub sets it in a run's environment.

The scripts live under scripts/ (not an importable package), so they are loaded from
their file paths, as test_monitor_push.py loads the push. monitor_issue is loaded by a
fixture, so that before the script exists each of its tests fails alone.
"""

import ast
import http.server
import importlib.util
import json
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest
import yaml

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
_MI_PATH = _SCRIPTS / "monitor_issue.py"
_WORKFLOW_PATH = Path(__file__).resolve().parents[2] / ".github/workflows/contract-monitor.yml"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, _SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mp = _load("monitor_push")


@pytest.fixture(scope="module")
def mi():
    return _load("monitor_issue")


# Invented for these tests, each shaped like the real thing so the scripts accept it.
TOPIC = "invented-Topic_0042"
TOKEN = "ghs_inventedTokenForTheseTests0000000000"
OWNER = "invented-owner"

ENV = {
    "GITHUB_SERVER_URL": "https://github.com",
    "GITHUB_API_URL": "https://api.github.com",
    "GITHUB_REPOSITORY": "invented-owner/nyc-transit-live",
    "GITHUB_REPOSITORY_OWNER": "invented-owner",
    "GITHUB_RUN_ID": "47624370420",
    "GITHUB_TOKEN": TOKEN,
}
RUN_URL = "https://github.com/invented-owner/nyc-transit-live/actions/runs/47624370420"
ISSUES = "https://api.github.com/repos/invented-owner/nyc-transit-live/issues"
LIST_URL = (
    "https://api.github.com/repos/invented-owner/nyc-transit-live/issues?state=open"
    "&creator=github-actions%5Bbot%5D&sort=created&direction=desc&per_page=100"
)

# Run 495 (id 47624370420, scheduled, attempt 1, on 63efc47, 2026-12-06 07:44:55 UTC): its
# one FAIL line, verbatim from its log, `FAIL  production:healthz: degraded:
# feed-content-stale`, name and detail split where the monitor joins them, and the push
# file the monitor writes for its 1 FAIL, 2 WARN and 23 checks.
RUN_495_FAILS = [("production:healthz", "degraded: feed-content-stale")]
PUSH_FILE = "/runner-temp/monitor-push.json"
RUN_495_FILE = json.dumps(
    {
        "fails": [{"name": n, "detail": d} for n, d in RUN_495_FAILS],
        "counts": {"fail": 1, "warn": 2, "checks": 23},
    }
)
RUN_495_ENV = {
    "GITHUB_SERVER_URL": "https://github.com",
    "GITHUB_API_URL": "https://api.github.com",
    "GITHUB_REPOSITORY": "rosenfieldben/nyc-transit-live",
    "GITHUB_REPOSITORY_OWNER": "rosenfieldben",
    "GITHUB_RUN_ID": "47624370420",
    "GITHUB_TOKEN": TOKEN,
    "NTFY_TOPIC": TOPIC,
    "MONITOR_PUSH_FILE": PUSH_FILE,
    "MONITOR_PUSH_TEST": "",
    "MONITOR_ISSUE_TEST": "",
}

# The headers ntfy.sh sent with a publish that went, verbatim, read by Claude at 15:20 UTC
# on 2026-12-06: two RateLimit lines and two RateLimit-Policy lines, one per allowance.
DELIVERED_HEADERS = [
    ("ratelimit", '"requests";r=59;t=5'),
    ("ratelimit", '"messages";r=218;t=81666'),
    ("ratelimit-policy", '"requests";q=60;w=300'),
    ("ratelimit-policy", '"messages";q=250;w=86400'),
]
# A refusal of the kind Claude read at 13:51 UTC the same day: HTTP 429, Retry-After 32646,
# the messages allowance at 0 of 250. Its RateLimit lines were not copied verbatim, so they
# are written here in the form of the 15:20 lines with that refusal's numbers.
REFUSED_HEADERS = [
    ("retry-after", "32646"),
    ("ratelimit", '"requests";r=59;t=5'),
    ("ratelimit", '"messages";r=0;t=32646'),
    ("ratelimit-policy", '"requests";q=60;w=300'),
    ("ratelimit-policy", '"messages";q=250;w=86400'),
]
REFUSED_NOTE = (
    'HTTP 429 [Retry-After: 32646] [RateLimit: "requests";r=59;t=5, "messages";r=0;t=32646] '
    '[RateLimit-Policy: "requests";q=60;w=300, "messages";q=250;w=86400] '
    "(not retried: Retry-After is past 30 s)"
)


class FakePost:
    """The push's transport, answering from a script: (status, headers), a bare status
    with no headers, or an exception raised as a request that got no response."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append((url, body, dict(headers), timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer if isinstance(answer, tuple) else (answer, [])


class FakeGitHub:
    """The fallback's transport, answering from a script: (status, a JSON-able body),
    (status, raw bytes), or an exception raised as a request that got no response. Each
    call is recorded as (method, url, parsed body or None, headers, timeout)."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, method, url, body, headers, timeout):
        parsed = json.loads(body) if body is not None else None
        self.calls.append((method, url, parsed, dict(headers), timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        status, data = answer
        if not isinstance(data, bytes):
            data = json.dumps(data).encode("utf-8")
        return status, data

    def requests(self):
        return [(method, url) for method, url, *_ in self.calls]

    def bodies(self):
        return [call[2] for call in self.calls]


def _files(contents):
    def read_text(path):
        if path not in contents:
            raise FileNotFoundError(path)
        return contents[path]

    return read_text


def _no_file(path):
    raise FileNotFoundError(path)


def _alarm_issue(n, marker="<!-- nyc-transit-live monitor alarm -->", **over):
    item = {
        "number": n,
        "title": "nyc-transit-live monitor: 1 FAIL, and the push did not reach the phone",
        "user": {"login": "github-actions[bot]", "type": "Bot"},
        "body": f"{marker}\n@invented-owner The contract monitor's run failed.",
    }
    item.update(over)
    return item


def _created(number, assignees=("invented-owner",)):
    return (201, {"number": number, "assignees": [{"login": a} for a in assignees]})


# ---------------------------------------------------------------------------
# The workflow, as parsed
# ---------------------------------------------------------------------------


def _workflow():
    return yaml.safe_load(_WORKFLOW_PATH.read_text())


def _steps():
    return _workflow()["jobs"]["monitor"]["steps"]


def _step(name):
    (step,) = [s for s in _steps() if s.get("name") == name]
    return step


PUSH_STEP = "Push the failure to ntfy"
FALLBACK_STEP = "Open an issue when the push was not delivered"


def _fallback_runs_after(push_exit_code):
    """The workflow's own fallback condition, read from the file and applied to the push
    step's exit code: the push step runs on any failed job, and the fallback after it
    when that step's outcome is failure, which is any non-zero exit. Only the one
    expression the file holds today is understood here, so any other fails this."""
    push, fallback = _step(PUSH_STEP), _step(FALLBACK_STEP)
    assert push["if"] == "${{ failure() }}"
    match = re.fullmatch(
        r"\$\{\{ failure\(\) && steps\.([A-Za-z_-]+)\.outcome == 'failure' \}\}", fallback["if"]
    )
    assert match, fallback["if"]
    assert match.group(1) == push["id"]
    return push_exit_code != 0


def test_the_three_dispatch_inputs():
    """issue_test beside push_test and njt_mint, unticked by default, as the file has it."""
    assert _workflow()[True]["workflow_dispatch"]["inputs"] == {
        "njt_mint": {
            "description": "Mint an NJ Transit token for this run: one of the account's ten a "
            "day, shared with production. Unticked, both NJ Transit checks skip.",
            "type": "boolean",
            "default": False,
        },
        "push_test": {
            "description": "Send a TEST push through ntfy and run NO checks: no upstream "
            "fetch and no mint. The run ends red on purpose, so that the push step runs.",
            "type": "boolean",
            "default": False,
        },
        "issue_test": {
            "description": "Open a TEST issue through the fallback and run NO checks: no "
            "upstream fetch, no mint and no ntfy push. The run ends red on purpose, so that "
            "the fallback runs.",
            "type": "boolean",
            "default": False,
        },
    }


def test_the_job_may_write_issues_and_nothing_else():
    """issues: write beside contents: read, on the monitor job, and read-only for any
    other job the file gains. Without issues: write the fallback's every request is
    refused; with more, the job could do more than an alarm needs."""
    workflow = _workflow()
    assert workflow["permissions"] == {"contents": "read"}
    assert workflow["jobs"]["monitor"]["permissions"] == {"contents": "read", "issues": "write"}


def test_the_checkout_leaves_no_copy_of_the_token_on_disk():
    """With issues: write on the job's token, a copy in .git/config would let any code the
    job runs after checkout open issues; nothing after checkout needs git credentials."""
    checkout = _steps()[0]
    assert checkout == {"uses": "actions/checkout@v7", "with": {"persist-credentials": False}}


def test_the_alarm_steps_close_the_job_in_order_and_neither_hides_a_failure():
    steps = _steps()
    assert [s.get("name") for s in steps[-2:]] == [PUSH_STEP, FALLBACK_STEP]
    push, fallback = steps[-2], steps[-1]
    assert push["id"] == "push"
    assert fallback["if"] == "${{ failure() && steps.push.outcome == 'failure' }}"
    assert fallback["run"] == "python3 backend/scripts/monitor_issue.py"
    assert fallback["timeout-minutes"] == 2
    assert "working-directory" not in fallback
    assert "continue-on-error" not in push
    assert "continue-on-error" not in fallback


@pytest.mark.parametrize(("push_exit", "runs"), [(1, True), (0, False)], ids=["red", "green"])
def test_the_fallback_runs_exactly_when_the_push_step_failed(push_exit, runs):
    assert _fallback_runs_after(push_exit) is runs


def test_the_fallback_gets_the_jobs_token_and_no_other_secret():
    """GITHUB_TOKEN and the three names the script reads, and nothing else: not the ntfy
    topic, since this step posts only to GitHub, and not the NJ Transit or bus secrets.
    The step's own text names one secret, and the file names each alarm secret once."""
    assert _step(FALLBACK_STEP)["env"] == {
        "GITHUB_TOKEN": "${{ secrets.GITHUB_TOKEN }}",
        "MONITOR_PUSH_FILE": "${{ runner.temp }}/monitor-push.json",
        "MONITOR_PUSH_TEST": "${{ inputs.push_test }}",
        "MONITOR_ISSUE_TEST": "${{ inputs.issue_test }}",
    }
    text = _WORKFLOW_PATH.read_text()
    block = text[text.index(f"      - name: {FALLBACK_STEP}") :]
    assert block.count("secrets.") == 1
    assert "NTFY_TOPIC" not in block and "NJT_" not in block and "MTA_BUS" not in block
    assert text.count("secrets.GITHUB_TOKEN") == 1
    assert text.count("secrets.NTFY_TOPIC") == 1


def test_the_monitor_and_both_alarm_steps_share_one_push_file():
    paths = {
        s["env"]["MONITOR_PUSH_FILE"]
        for s in _steps()
        if s.get("name") in ("Run contract monitor", PUSH_STEP, FALLBACK_STEP)
    }
    assert paths == {"${{ runner.temp }}/monitor-push.json"}


def _evaluate(expression, inputs):
    """The step conditions above, evaluated for one dispatch. Only `inputs.NAME`, `!`,
    `&&`, `||` and spaces are understood; an input a scheduled run lacks is null, which
    is false, as in GitHub's expressions."""
    inner = re.fullmatch(r"\$\{\{ (.*) \}\}", expression).group(1)
    assert re.fullmatch(r"(!?inputs\.[a-z_]+| && | \|\| )+", inner), inner
    python = re.sub(
        r"!?inputs\.([a-z_]+)",
        lambda m: f"{'not ' if m.group(0)[0] == '!' else ''}{bool(inputs.get(m.group(1)))}",
        inner,
    )
    return eval(python.replace("&&", "and").replace("||", "or"))  # noqa: S307


@pytest.mark.parametrize(
    ("inputs", "fails_on_purpose", "checks_run"),
    [
        ({}, False, True),
        ({"push_test": False, "issue_test": False, "njt_mint": True}, False, True),
        ({"push_test": True, "issue_test": False}, True, False),
        ({"push_test": False, "issue_test": True}, True, False),
        ({"push_test": True, "issue_test": True}, True, False),
        ({"issue_test": True, "njt_mint": True}, True, False),
    ],
    ids=["schedule", "dispatch", "push-test", "issue-test", "both-tests", "issue-test-and-mint"],
)
def test_no_check_runs_on_either_test(inputs, fails_on_purpose, checks_run):
    """No fetch and no mint on a push test or an issue test, whatever njt_mint says: the
    step after checkout fails on purpose, and setup-python, the lock install and the
    monitor are each skipped by their own condition."""
    steps = _steps()
    assert steps[1]["name"] == "Fail on purpose for a push or issue test"
    assert _evaluate(steps[1]["if"], inputs) is fails_on_purpose
    assert [s.get("name") or s.get("uses") or s.get("run") for s in steps[2:5]] == [
        "actions/setup-python@v7",
        "pip install -r backend/requirements-lock.txt",
        "Run contract monitor",
    ]
    assert [_evaluate(s["if"], inputs) for s in steps[2:5]] == [checks_run] * 3


def test_neither_script_nor_the_workflow_names_the_owner():
    """The owner is GITHUB_REPOSITORY_OWNER, read at run time: a login written into the
    repository would go on assigning the wrong person after a transfer or in a fork."""
    for path in (_MI_PATH, _SCRIPTS / "monitor_push.py", _WORKFLOW_PATH):
        assert "rosenfieldben" not in path.read_text().lower(), path


# ---------------------------------------------------------------------------
# The push: a refusal's limits, and Retry-After
# ---------------------------------------------------------------------------


def test_a_refusal_like_the_one_read_on_2026_12_06_names_its_limits_and_is_not_retried():
    """A wait of 32,646 s is nine hours: no second attempt inside the step's two minutes
    could be answered otherwise, so there is none, and the step goes red at once."""
    post = FakePost((429, REFUSED_HEADERS))
    slept = []
    assert mp.send({"title": "t"}, TOPIC, post, slept.append) == (False, REFUSED_NOTE)
    assert len(post.calls) == 1
    assert slept == []


@pytest.mark.parametrize(
    ("answers", "note", "sleeps"),
    [
        (
            [(429, [("Retry-After", "5")]), 200],
            "HTTP 429 [Retry-After: 5], then HTTP 200",
            [5.0],
        ),
        (
            [(429, [("Retry-After", "12")]), 200],
            "HTTP 429 [Retry-After: 12], then HTTP 200",
            [12.0],
        ),
        (
            [(429, [("retry-after", "30")]), (429, [("retry-after", "30")])],
            "HTTP 429 [Retry-After: 30], then HTTP 429 [Retry-After: 30]",
            [30.0],
        ),
        (
            [(429, [("Retry-After", "31")])],
            "HTTP 429 [Retry-After: 31] (not retried: Retry-After is past 30 s)",
            [],
        ),
        ([(429, [("Retry-After", "0")]), 200], "HTTP 429 [Retry-After: 0], then HTTP 200", [0.0]),
        ([429, 429], "HTTP 429, then HTTP 429", [5.0]),
        (
            [(503, [("Retry-After", "10")]), 200],
            "HTTP 503 [Retry-After: 10], then HTTP 200",
            [10.0],
        ),
        ([(400, [("Retry-After", "5")])], "HTTP 400 [Retry-After: 5]", []),
        (
            [(429, [("Retry-After", "soon")]), 200],
            "HTTP 429 [Retry-After: soon], then HTTP 200",
            [5.0],
        ),
        (
            [(429, [("Retry-After", "Sun, 06 Dec 2026 23:59:59 GMT")]), 200],
            "HTTP 429 [Retry-After: Sun, 06 Dec 2026 23:59:59 GMT], then HTTP 200",
            [5.0],
        ),
        (
            [(429, [("Retry-After", " 0007 ")]), 200],
            "HTTP 429 [Retry-After: 0007], then HTTP 200",
            [7.0],
        ),
        (
            [(429, [("Retry-After", "9" * 5000)])],
            "HTTP 429 [Retry-After: " + "9" * 100 + "...] (not retried: Retry-After is past 30 s)",
            [],
        ),
        (
            [(429, [("Retry-After", "5"), ("Retry-After", "600")]), 200],
            "HTTP 429 [Retry-After: 5, 600], then HTTP 200",
            [5.0],
        ),
        (
            [(429, [("Retry-After", "3")]), (429, [("Retry-After", "600")])],
            "HTTP 429 [Retry-After: 3], then HTTP 429 [Retry-After: 600]",
            [3.0],
        ),
    ],
    ids=[
        "5-retried-after-5",
        "12-retried-after-12",
        "30-is-the-longest-waited",
        "31-not-retried",
        "0-retried-at-once",
        "none-keeps-the-5s-retry",
        "5xx-follows-it-too",
        "a-400-is-never-retried",
        "not-a-number-keeps-the-5s-retry",
        "an-http-date-keeps-the-5s-retry",
        "spaces-and-leading-zeros",
        "5000-digits-not-retried",
        "the-first-one-counts",
        "a-second-attempt-is-never-said-to-be-not-retried",
    ],
)
def test_the_retry_follows_retry_after(answers, note, sleeps):
    post = FakePost(*answers)
    slept = []
    sent, said = mp.send({"title": "t"}, TOPIC, post, slept.append)
    assert (sent, said) == (answers[-1] == 200, note)
    assert slept == sleeps
    assert len(post.calls) == len(answers)


def test_a_delivered_push_after_a_refusal_prints_only_the_refusals_limits():
    post = FakePost((429, [("Retry-After", "3")]), (200, DELIVERED_HEADERS))
    assert mp.send({}, TOPIC, post, lambda _s: None) == (
        True,
        "HTTP 429 [Retry-After: 3], then HTTP 200",
    )


@pytest.mark.parametrize(
    ("headers", "text"),
    [
        ([], ""),
        ([("Server", "nginx"), ("Content-Type", "application/json")], ""),
        (
            DELIVERED_HEADERS,
            ' [RateLimit: "requests";r=59;t=5, "messages";r=218;t=81666] '
            '[RateLimit-Policy: "requests";q=60;w=300, "messages";q=250;w=86400]',
        ),
        (
            [("RATELIMIT-POLICY", "q=1"), ("Retry-After", "1")],
            " [Retry-After: 1] [RateLimit-Policy: q=1]",
        ),
        ([("Retry-After", "1\r\n::error::forged")], " [Retry-After: 1??::error::forged]"),
        (
            [("RateLimit", "r=0%0A::error::x`[](http://a)")],
            " [RateLimit: r=0?0A::error::x????http:??a?]",
        ),
        ([("RateLimit", "x" * 101)], " [RateLimit: " + "x" * 100 + "...]"),
        ([("RateLimit", "x" * 100)], " [RateLimit: " + "x" * 100 + "]"),
    ],
    ids=[
        "none",
        "none-of-the-three",
        "ntfys-two-allowances",
        "any-case-in-a-fixed-order",
        "a-line-break-cannot-start-a-command",
        "percent-backtick-brackets-slash",
        "cut-past-100",
        "100-kept",
    ],
)
def test_the_limit_headers_pass_an_allowlist_and_a_cap(headers, text):
    assert mp.limits_text(headers) == text


@pytest.mark.parametrize("at", [81, 85, 95, 99, 100])
def test_a_topic_the_cut_would_split_is_scrubbed_before_the_cut(at):
    """The topic is 19 characters. Starting at 81 it ends exactly at the cut; from 82 to
    99 the cut would fall inside it, and an exact match after the cut would find nothing
    of it to scrub. Scrubbed first, no piece of it is left."""
    value = "x" * at + TOPIC + "y" * 50
    text = mp.limits_text([("RateLimit", value)], TOPIC)
    assert text == " [RateLimit: " + ("x" * at + "***" + "y" * 50)[:100] + "...]"
    for size in range(4, len(TOPIC) + 1):
        assert not any(TOPIC[i : i + size] in text for i in range(len(TOPIC) - size + 1))


def test_server_text_is_the_allowlist_then_the_scrub_then_the_cut():
    assert mp.server_text("can't `do` that\n%0A") == "can?t ?do? that??0A"
    assert mp.server_text("secret here", "secret") == "*** here"
    assert mp.server_text("a" * 101) == "a" * 100 + "..."
    assert mp.server_text("", "x") == ""


def test_the_refusal_line_carries_the_limits_and_never_the_topic(capsys):
    """run 495's push, replayed with the refusal's headers it would have carried: the
    warning names the allowance and the wait, and a header that echoed the topic prints
    it as ***."""
    post = FakePost((429, REFUSED_HEADERS + [("RateLimit", f'"{TOPIC}";r=0')]))
    printed = []
    files = _files({PUSH_FILE: RUN_495_FILE})
    assert mp.main(RUN_495_ENV, files, post, lambda _s: None, printed.append) == 1
    assert printed == [
        "::warning::monitor push: nothing sent: HTTP 429 [Retry-After: 32646] [RateLimit: "
        '"requests";r=59;t=5, "messages";r=0;t=32646, "***";r=0] [RateLimit-Policy: '
        '"requests";q=60;w=300, "messages";q=250;w=86400] (not retried: Retry-After is past '
        "30 s)"
    ]
    captured = capsys.readouterr()
    assert TOPIC not in "".join(printed) + captured.out + captured.err


@pytest.mark.parametrize(
    "topic", [TOPIC, "", "https://ntfy.sh/invented"], ids=["set", "unset", "bad"]
)
def test_an_issue_test_sends_no_push_and_fails_the_push_step(topic):
    """Whatever the topic: the dispatch asked to see the fallback, which runs only after
    this step fails, so it fails without a request."""
    post = FakePost()
    printed = []
    env = {**ENV, "NTFY_TOPIC": topic, "MONITOR_ISSUE_TEST": "true", "MONITOR_PUSH_TEST": "false"}
    assert mp.main(env, _no_file, post, lambda _s: None, printed.append) == 1
    assert printed == [
        "::warning::monitor push: nothing sent: issue_test is ticked, so this run skips the "
        "push and the issue fallback runs"
    ]
    assert post.calls == []


@pytest.mark.parametrize("value", ["false", "", "True", "1"])
def test_only_the_workflows_true_is_an_issue_test(value):
    post = FakePost(200)
    env = {**ENV, "NTFY_TOPIC": TOPIC, "MONITOR_ISSUE_TEST": value}
    assert mp.main(env, _no_file, post, lambda _s: None, lambda _line: None) == 0
    assert len(post.calls) == 1


def test_the_push_script_on_an_issue_test_as_the_workflow_runs_it():
    env = {"PATH": "/usr/bin:/bin", **ENV, "MONITOR_ISSUE_TEST": "true"}
    proc = subprocess.run(
        [sys.executable, str(_SCRIPTS / "monitor_push.py")],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (
        1,
        "::warning::monitor push: nothing sent: issue_test is ticked, so this run skips the "
        "push and the issue fallback runs\n",
        "",
    )


# ---------------------------------------------------------------------------
# The fallback: run 495 replayed, and a push that went
# ---------------------------------------------------------------------------

RUN_495_TITLE = "nyc-transit-live monitor: 1 FAIL, and the push did not reach the phone"
RUN_495_BODY = (
    "<!-- nyc-transit-live monitor alarm -->\n"
    "@rosenfieldben The contract monitor's run failed, and its push to your phone was not "
    "delivered.\n\n"
    "Run: https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47624370420\n\n"
    "The run's FAIL lines, shown as plain text because they quote upstream services:\n\n"
    "```\n"
    "production:healthz: degraded: feed-content-stale\n"
    "```\n\n"
    "Close this issue when the failure is dealt with. Until it is closed, a later run whose "
    "push is not delivered comments here instead of opening another issue."
)


def test_run_495_refused_twice_leaves_the_push_step_red_and_the_fallback_opens_an_issue(mi):
    """Run 495 as it went (two 429s carrying no headers, as its log shows nothing of
    them), then the workflow's condition, then the fallback: one look for an open alarm
    issue, none, and one issue holding the FAIL line, assigned to the owner."""
    printed = []
    files = _files({PUSH_FILE: RUN_495_FILE})
    push_exit = mp.main(RUN_495_ENV, files, FakePost(429, 429), lambda _s: None, printed.append)
    assert push_exit == 1
    assert printed == ["::warning::monitor push: nothing sent: HTTP 429, then HTTP 429"]
    assert _fallback_runs_after(push_exit) is True

    github = FakeGitHub((200, []), _created(496, ["rosenfieldben"]))
    assert mi.main(RUN_495_ENV, files, github, printed.append) == 0
    assert github.requests() == [
        (
            "GET",
            "https://api.github.com/repos/rosenfieldben/nyc-transit-live/issues?state=open"
            "&creator=github-actions%5Bbot%5D&sort=created&direction=desc&per_page=100",
        ),
        ("POST", "https://api.github.com/repos/rosenfieldben/nyc-transit-live/issues"),
    ]
    assert github.bodies()[1] == {
        "title": RUN_495_TITLE,
        "body": RUN_495_BODY,
        "assignees": ["rosenfieldben"],
    }
    assert printed[1:] == [
        "monitor issue: opened #496 'nyc-transit-live monitor: 1 FAIL, and the push did not "
        "reach the phone', assigned to rosenfieldben"
    ]


@pytest.mark.parametrize(
    "topic", ["", " \n", "https://ntfy.sh/invented"], ids=["unset", "blank", "bad"]
)
def test_a_fail_with_no_usable_topic_leaves_the_push_step_red_so_the_fallback_runs(mi, topic):
    """A deleted or blanked secret sends nothing, so the push step must fail and the issue
    route must still fire (Ben's ruling on 2026-12-06; the push used to return 0 here)."""
    printed = []
    files = _files({PUSH_FILE: RUN_495_FILE})
    env = {**RUN_495_ENV, "NTFY_TOPIC": topic}
    push_exit = mp.main(env, files, FakePost(), lambda _s: None, printed.append)
    assert push_exit == 1
    assert _fallback_runs_after(push_exit) is True
    github = FakeGitHub((200, []), _created(497, ["rosenfieldben"]))
    assert mi.main(env, files, github, printed.append) == 0
    assert github.bodies()[1]["body"] == RUN_495_BODY


def test_a_delivered_push_leaves_the_push_step_green_and_makes_no_issue():
    printed = []
    files = _files({PUSH_FILE: RUN_495_FILE})
    push_exit = mp.main(
        RUN_495_ENV, files, FakePost((200, DELIVERED_HEADERS)), lambda _s: None, printed.append
    )
    assert push_exit == 0
    assert printed == [
        "monitor push: sent 'nyc-transit-live monitor: 1 FAIL' (HTTP 200)",
    ]
    assert _fallback_runs_after(push_exit) is False


# ---------------------------------------------------------------------------
# The fallback: one open alarm issue at a time, and never a test issue
# ---------------------------------------------------------------------------

COMMENT_BODY = (
    "@invented-owner The contract monitor failed again, and its push to your phone was not "
    "delivered.\n\n"
    "Run: https://github.com/invented-owner/nyc-transit-live/actions/runs/47624370420\n\n"
    "The run's FAIL lines, shown as plain text because they quote upstream services:\n\n"
    "```\n"
    "production:healthz: degraded: feed-content-stale\n"
    "```"
)


def _fail_env(**over):
    return {**ENV, "MONITOR_PUSH_FILE": PUSH_FILE, **over}


_RUN_495_FILES = _files({PUSH_FILE: RUN_495_FILE})


def test_an_open_alarm_issue_gets_a_comment_and_no_second_issue(mi):
    github = FakeGitHub((200, [_alarm_issue(12)]), (201, {"id": 1}))
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 0
    assert github.requests() == [("GET", LIST_URL), ("POST", f"{ISSUES}/12/comments")]
    assert github.bodies()[1] == {"body": COMMENT_BODY}
    assert printed == ["monitor issue: commented on #12"]


def test_the_newest_open_alarm_issue_gets_the_comment(mi):
    """The list is asked newest first, so the first alarm issue in it is the newest."""
    github = FakeGitHub((200, [_alarm_issue(30), _alarm_issue(12)]), (201, {}))
    assert mi.main(_fail_env(), _RUN_495_FILES, github, lambda _line: None) == 0
    assert github.requests()[1] == ("POST", f"{ISSUES}/30/comments")


@pytest.mark.parametrize(
    "item",
    [
        _alarm_issue(
            20,
            marker="<!-- nyc-transit-live monitor alarm: TEST -->",
            title="TEST nyc-transit-live monitor: a test run, nothing failed",
        ),
        _alarm_issue(21, user={"login": "invented-owner", "type": "User"}),
        _alarm_issue(22, pull_request={"url": "https://api.github.com/pulls/22"}),
        _alarm_issue(23, body="Quoting it: <!-- nyc-transit-live monitor alarm -->"),
        _alarm_issue(24, body=None),
        _alarm_issue(25, number="25"),
        _alarm_issue(26, number=True),
        "not an issue",
    ],
    ids=[
        "a-test-issue",
        "an-issue-a-person-wrote",
        "a-pull-request",
        "the-marker-not-first",
        "no-body",
        "a-number-that-is-text",
        "a-number-that-is-a-boolean",
        "not-an-object",
    ],
)
def test_nothing_but_an_alarm_issue_this_script_opened_is_commented_on(mi, item):
    github = FakeGitHub((200, [item]), _created(31))
    assert mi.main(_fail_env(), _RUN_495_FILES, github, lambda _line: None) == 0
    assert github.requests() == [("GET", LIST_URL), ("POST", ISSUES)]


def test_the_alarm_marker_survives_githubs_line_endings(mi):
    """A body edited in the browser comes back with CRLF line endings."""
    item = _alarm_issue(12, body="<!-- nyc-transit-live monitor alarm -->\r\n@x text")
    github = FakeGitHub((200, [item]), (201, {}))
    assert mi.main(_fail_env(), _RUN_495_FILES, github, lambda _line: None) == 0
    assert github.requests()[1] == ("POST", f"{ISSUES}/12/comments")


@pytest.mark.parametrize(
    ("env", "said"),
    [
        (
            {"MONITOR_ISSUE_TEST": "true", "MONITOR_PUSH_TEST": "false"},
            "A test of the monitor's issue route, from a dispatch with issue_test ticked: no "
            "check ran, the push was skipped, and the run ends red on purpose.",
        ),
        (
            {"MONITOR_ISSUE_TEST": "false", "MONITOR_PUSH_TEST": "true"},
            "A test, from a dispatch with push_test ticked whose TEST push was not delivered: "
            "no check ran, and the run ends red on purpose.",
        ),
    ],
    ids=["issue-test", "push-test-not-delivered"],
)
def test_a_test_opens_its_own_test_issue_and_never_touches_the_alarm_issue(mi, env, said):
    """No look for the open alarm issue at all: a test opens a TEST issue of its own,
    assigned and mentioning as a real one would, and comments nowhere."""
    github = FakeGitHub(_created(40))
    printed = []
    assert mi.main({**ENV, **env}, _RUN_495_FILES, github, printed.append) == 0
    assert github.requests() == [("POST", ISSUES)]
    assert github.bodies() == [
        {
            "title": "TEST nyc-transit-live monitor: a test run, nothing failed",
            "body": "<!-- nyc-transit-live monitor alarm: TEST -->\n"
            f"@invented-owner {said}\n\n"
            "Run: https://github.com/invented-owner/nyc-transit-live/actions/runs/47624370420"
            "\n\nNothing failed. Close this issue: a test issue is never the one a later alarm "
            "comments on.",
            "assignees": ["invented-owner"],
        }
    ]
    assert printed == [
        "monitor issue: opened #40 'TEST nyc-transit-live monitor: a test run, nothing "
        "failed', assigned to invented-owner"
    ]


def test_a_test_issue_is_never_the_alarm_issue_a_later_failure_finds(mi):
    """The TEST issue the test above opens, read back from GitHub's list: a real failure
    after it opens an alarm issue of its own."""
    github = FakeGitHub(_created(40))
    mi.main({**ENV, "MONITOR_ISSUE_TEST": "true"}, _no_file, github, lambda _line: None)
    test_issue = {
        "number": 40,
        "title": github.bodies()[0]["title"],
        "body": github.bodies()[0]["body"],
        "user": {"login": "github-actions[bot]", "type": "Bot"},
    }
    later = FakeGitHub((200, [test_issue]), _created(41))
    assert mi.main(_fail_env(), _RUN_495_FILES, later, lambda _line: None) == 0
    assert later.requests() == [("GET", LIST_URL), ("POST", ISSUES)]
    assert later.bodies()[1]["body"].startswith("<!-- nyc-transit-live monitor alarm -->\n")


def test_an_alarm_issue_this_script_opened_is_the_one_a_later_failure_finds(mi):
    github = FakeGitHub((200, []), _created(50))
    mi.main(_fail_env(), _RUN_495_FILES, github, lambda _line: None)
    opened = {
        "number": 50,
        "title": github.bodies()[1]["title"],
        "body": github.bodies()[1]["body"],
        "user": {"login": "github-actions[bot]", "type": "Bot"},
    }
    later = FakeGitHub((200, [opened]), (201, {}))
    assert mi.main(_fail_env(), _RUN_495_FILES, later, lambda _line: None) == 0
    assert later.requests()[1] == ("POST", f"{ISSUES}/50/comments")


# ---------------------------------------------------------------------------
# The fallback: what GitHub can refuse
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "note"),
    [
        ((500, {"message": "Server Error"}), "open issues not read: HTTP 500 (Server Error)"),
        (TimeoutError(), "open issues not read: TimeoutError"),
        ((200, {"message": "not a list"}), "open issues not read: HTTP 200"),
        ((200, b"<html>"), "open issues not read: HTTP 200"),
    ],
    ids=["500", "no-response", "not-a-list", "not-json"],
)
def test_an_unread_issue_list_still_opens_an_issue(mi, answer, note):
    """A second alarm issue is a smaller harm than no alarm."""
    github = FakeGitHub(answer, _created(60))
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 0
    assert github.requests() == [("GET", LIST_URL), ("POST", ISSUES)]
    assert printed == [
        "monitor issue: opened #60 'nyc-transit-live monitor: 1 FAIL, and the push did not "
        f"reach the phone', assigned to invented-owner; {note}"
    ]


def test_a_refused_comment_opens_an_issue_instead(mi):
    github = FakeGitHub((200, [_alarm_issue(12)]), (403, {"message": "locked"}), _created(61))
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 0
    assert github.requests() == [
        ("GET", LIST_URL),
        ("POST", f"{ISSUES}/12/comments"),
        ("POST", ISSUES),
    ]
    assert printed == [
        "monitor issue: opened #61 'nyc-transit-live monitor: 1 FAIL, and the push did not "
        "reach the phone', assigned to invented-owner; comment on #12 refused: HTTP 403 (locked)"
    ]


def test_a_refused_assignee_still_opens_the_issue_and_the_mention_still_notifies(mi):
    github = FakeGitHub((200, []), (422, {"message": "Validation Failed"}), _created(62, []))
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 0
    assert github.requests() == [("GET", LIST_URL), ("POST", ISSUES), ("POST", ISSUES)]
    first, second = github.bodies()[1:]
    assert first["assignees"] == ["invented-owner"]
    assert second == {"title": first["title"], "body": first["body"]}
    assert second["body"].split("\n")[1].startswith("@invented-owner ")
    assert printed == [
        "monitor issue: opened #62 'nyc-transit-live monitor: 1 FAIL, and the push did not "
        "reach the phone', not assigned; assignee refused: HTTP 422 (Validation Failed)"
    ]


def test_an_assignee_github_dropped_without_a_word_is_said(mi):
    """GitHub's docs: assignees "are silently dropped" for a creator without push access."""
    github = FakeGitHub((200, []), _created(63, []))
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 0
    assert len(github.calls) == 2
    assert printed == [
        "monitor issue: opened #63 'nyc-transit-live monitor: 1 FAIL, and the push did not "
        "reach the phone', not assigned; assignee dropped by GitHub"
    ]


def test_an_assignee_whose_case_differs_is_assigned(mi):
    github = FakeGitHub((200, []), _created(64, ["Invented-Owner"]))
    printed = []
    mi.main(_fail_env(), _RUN_495_FILES, github, printed.append)
    assert printed[0].endswith("', assigned to invented-owner")


def test_an_unreadable_created_response_is_still_an_issue_opened(mi):
    github = FakeGitHub((200, []), (201, b""))
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 0
    assert printed == [
        "monitor issue: opened an issue 'nyc-transit-live monitor: 1 FAIL, and the push did "
        "not reach the phone', its response unreadable"
    ]


@pytest.mark.parametrize(
    ("answers", "line"),
    [
        (
            [(200, []), (403, {"message": "Resource not accessible by integration"})],
            "::warning::monitor issue: nothing opened: issue refused: HTTP 403 (Resource not "
            "accessible by integration)",
        ),
        (
            [(200, []), ConnectionResetError("reset")],
            "::warning::monitor issue: nothing opened: issue refused: ConnectionResetError",
        ),
        (
            [(500, {}), (422, {}), (422, {})],
            "::warning::monitor issue: nothing opened: open issues not read: HTTP 500; "
            "assignee refused: HTTP 422; issue refused: HTTP 422",
        ),
        (
            [(200, [_alarm_issue(12)]), (404, {}), (410, {})],
            "::warning::monitor issue: nothing opened: comment on #12 refused: HTTP 404; "
            "issue refused: HTTP 410",
        ),
    ],
    ids=["403", "no-response", "everything-refused", "comment-and-issue-refused"],
)
def test_nothing_made_is_a_warning_and_exit_1(mi, answers, line):
    github = FakeGitHub(*answers)
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 1
    assert printed == [line]
    assert len(github.calls) == len(answers)


@pytest.mark.parametrize(
    ("over", "refusal"),
    [
        ({"GITHUB_TOKEN": ""}, "GITHUB_TOKEN is not set"),
        ({"GITHUB_TOKEN": "two words"}, "GITHUB_TOKEN is not usable as a token"),
        ({"GITHUB_TOKEN": "line\nbreak"}, "GITHUB_TOKEN is not usable as a token"),
        ({"GITHUB_REPOSITORY_OWNER": ""}, "GITHUB_REPOSITORY_OWNER is not set"),
        ({"GITHUB_REPOSITORY_OWNER": "@someone"}, "GITHUB_REPOSITORY_OWNER is not a GitHub login"),
        ({"GITHUB_REPOSITORY_OWNER": "a" * 40}, "GITHUB_REPOSITORY_OWNER is not a GitHub login"),
        ({"GITHUB_REPOSITORY_OWNER": "-lead"}, "GITHUB_REPOSITORY_OWNER is not a GitHub login"),
        ({"GITHUB_REPOSITORY": ""}, "GITHUB_REPOSITORY is not set"),
        ({"GITHUB_REPOSITORY": "no-slash"}, "GITHUB_REPOSITORY is not owner/name"),
        ({"GITHUB_REPOSITORY": "a/b/c"}, "GITHUB_REPOSITORY is not owner/name"),
    ],
    ids=[
        "no-token",
        "token-with-a-space",
        "token-with-a-line-break",
        "no-owner",
        "owner-with-an-at",
        "owner-of-40",
        "owner-with-a-leading-hyphen",
        "no-repository",
        "repository-without-a-slash",
        "repository-with-two",
    ],
)
def test_a_context_it_cannot_use_makes_no_request(mi, over, refusal):
    github = FakeGitHub()
    printed = []
    assert mi.main({**_fail_env(), **over}, _RUN_495_FILES, github, printed.append) == 1
    assert printed == [f"::warning::monitor issue: nothing opened: {refusal}"]
    assert github.calls == []


def test_the_api_url_defaults_and_loses_a_trailing_slash(mi):
    for api, expected in (
        ("", "https://api.github.com"),
        ("https://ghe.example/api/v3/", "https://ghe.example/api/v3"),
    ):
        context, refusal = mi.read_context({**ENV, "GITHUB_API_URL": api})
        assert (context.api, refusal) == (expected, None)


# ---------------------------------------------------------------------------
# The fallback: the owner, the token, and the text
# ---------------------------------------------------------------------------


def test_the_owner_is_the_environments_in_the_mention_and_the_assignee(mi):
    env = {
        **_fail_env(),
        "GITHUB_REPOSITORY": "someone-else/fork",
        "GITHUB_REPOSITORY_OWNER": "someone-else",
    }
    github = FakeGitHub((200, []), _created(70, ["someone-else"]))
    printed = []
    assert mi.main(env, _RUN_495_FILES, github, printed.append) == 0
    created = github.bodies()[1]
    assert created["assignees"] == ["someone-else"]
    assert created["body"].split("\n")[1].startswith("@someone-else The contract monitor")
    assert github.requests()[1] == ("POST", "https://api.github.com/repos/someone-else/fork/issues")
    assert printed[0].endswith("', assigned to someone-else")


def test_the_token_rides_only_in_the_authorization_header_and_is_never_printed(mi, capsys):
    github = FakeGitHub(
        OSError(f"GET with {TOKEN} failed"), (422, {"message": TOKEN}), ValueError(TOKEN)
    )
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 1
    for method, url, body, headers, timeout in github.calls:
        assert TOKEN not in url
        assert TOKEN not in json.dumps(body)
        assert headers["Authorization"] == f"Bearer {TOKEN}"
        assert [v for v in headers.values() if TOKEN in v] == [f"Bearer {TOKEN}"]
        assert timeout == 10.0
    assert github.calls[0][3] == {
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "nyc-transit-live-monitor-issue",
    }
    assert github.calls[1][3]["Content-Type"] == "application/json"
    assert printed == [
        "::warning::monitor issue: nothing opened: open issues not read: OSError; assignee "
        "refused: HTTP 422 (***); issue refused: ValueError"
    ]
    captured = capsys.readouterr()
    assert TOKEN not in "".join(printed) + captured.out + captured.err


def test_a_success_line_is_scrubbed_of_the_token_too(mi):
    """A token that happens to equal the owner's login is the one way a success line could
    hold it: the line names the owner."""
    env = {**_fail_env(), "GITHUB_TOKEN": "invented-owner"}
    github = FakeGitHub((200, []), _created(90))
    printed = []
    assert mi.main(env, _RUN_495_FILES, github, printed.append) == 0
    assert printed == [
        "monitor issue: opened #90 'nyc-transit-live monitor: 1 FAIL, and the push did not "
        "reach the phone', assigned to ***"
    ]


@pytest.mark.parametrize("at", [60, 70, 80, 99])
def test_a_token_githubs_message_would_split_at_the_cut_is_scrubbed_first(mi, at):
    """GitHub's message is cut at 100 characters. The token is 40, so from 61 to 99 the
    cut would fall inside it, and the line's own exact-match scrub afterwards would find
    no whole token to replace. Scrubbed before the cut, no piece of it is printed."""
    github = FakeGitHub((200, []), (403, {"message": "x" * at + TOKEN + "y" * 40}))
    printed = []
    assert mi.main(_fail_env(), _RUN_495_FILES, github, printed.append) == 1
    (line,) = printed
    assert line.startswith("::warning::monitor issue: nothing opened: issue refused: HTTP 403 (")
    assert not any(TOKEN[i : i + 8] in line for i in range(len(TOKEN) - 7))


def test_a_token_equal_to_an_exception_name_is_scrubbed(mi):
    printed = []
    github = FakeGitHub(TimeoutError(), TimeoutError())
    env = {**_fail_env(), "GITHUB_TOKEN": "TimeoutError"}
    assert mi.main(env, _RUN_495_FILES, github, printed.append) == 1
    assert printed == [
        "::warning::monitor issue: nothing opened: open issues not read: ***; issue refused: ***"
    ]


@pytest.mark.parametrize(
    ("env", "files", "expected"),
    [
        ({"MONITOR_ISSUE_TEST": "true"}, _RUN_495_FILES, ("test", [])),
        ({"MONITOR_PUSH_TEST": "true"}, _RUN_495_FILES, ("test", [])),
        ({"MONITOR_ISSUE_TEST": "false"}, _RUN_495_FILES, ("fail", RUN_495_FAILS)),
        ({"MONITOR_PUSH_FILE": "/elsewhere.json"}, _RUN_495_FILES, ("unfinished", [])),
        ({}, _files({PUSH_FILE: '{"fails": []}'}), ("unfinished", [])),
    ],
    ids=["issue-test", "push-test", "fail", "no-file", "a-file-the-monitor-did-not-write"],
)
def test_the_mode_is_the_pushs_with_the_issue_test_added(mi, env, files, expected):
    assert mi.choose_mode({**_fail_env(), **env}, files) == expected


def test_an_unfinished_run_says_so_in_the_issue_and_in_a_comment(mi):
    env = _fail_env(MONITOR_PUSH_FILE="/elsewhere.json")
    github = FakeGitHub((200, []), _created(80))
    mi.main(env, _RUN_495_FILES, github, lambda _line: None)
    assert github.bodies()[1] == {
        "title": "nyc-transit-live monitor: did not finish, and the push did not reach the phone",
        "body": "<!-- nyc-transit-live monitor alarm -->\n"
        "@invented-owner The contract monitor's run failed, and its push to your phone was not "
        "delivered.\n\n"
        "Run: https://github.com/invented-owner/nyc-transit-live/actions/runs/47624370420\n\n"
        "The run left no FAIL lines to show: a step before the checks failed, or the monitor "
        "stopped, or it could not write them. Read the run.\n\n"
        "Close this issue when the failure is dealt with. Until it is closed, a later run "
        "whose push is not delivered comments here instead of opening another issue.",
        "assignees": ["invented-owner"],
    }
    github = FakeGitHub((200, [_alarm_issue(12)]), (201, {}))
    mi.main(env, _RUN_495_FILES, github, lambda _line: None)
    assert github.bodies()[1] == {
        "body": "@invented-owner The contract monitor failed again, and its push to your phone "
        "was not delivered.\n\n"
        "Run: https://github.com/invented-owner/nyc-transit-live/actions/runs/47624370420\n\n"
        "The run left no FAIL lines to show: a step before the checks failed, or the monitor "
        "stopped, or it could not write them. Read the run."
    }


def test_a_run_with_no_link_says_so(mi):
    env = {k: v for k, v in _fail_env().items() if k != "GITHUB_RUN_ID"}
    github = FakeGitHub((200, []), _created(81))
    mi.main(env, _RUN_495_FILES, github, lambda _line: None)
    assert "\n\nRun: not known\n\n" in github.bodies()[1]["body"]


def test_every_title_is_ascii_and_the_scripts_own(mi):
    hostile = [("@x `y` [z](http://e)", "é")]
    assert mi.issue_title("fail", hostile) == (
        "nyc-transit-live monitor: 1 FAIL, and the push did not reach the phone"
    )
    for mode in ("fail", "unfinished", "test"):
        assert mi.issue_title(mode, hostile).isascii()
    assert mi.issue_title("test", []).startswith("TEST ")
    with pytest.raises(ValueError, match="unknown issue mode 'warn'"):
        mi.issue_title("warn", [])
    with pytest.raises(ValueError, match="unknown issue mode 'warn'"):
        mi.issue_body("warn", [], None, "o", False)


# ---------------------------------------------------------------------------
# The fallback: hostile FAIL text stays inert
# ---------------------------------------------------------------------------

HOSTILE_DETAIL = (
    "```\n@everyone see [the fix](https://evil.example/x) ![img](https://evil.example/i.png) "
    "<img src=x onerror=alert(1)> #1 `````` \x00\x1b[31m\x7f\x9b"
)


def _fenced_region(body):
    """The lines a CommonMark reader holds as code, found as it finds them: an opening
    fence of n >= 3 backticks alone on its line, and the first later line of at least n
    backticks and nothing else, up to three spaces of indent allowed."""
    lines = body.split("\n")
    opening = next(i for i, line in enumerate(lines) if re.fullmatch(r"`{3,}", line))
    n = len(lines[opening])
    closing = next(
        i for i in range(opening + 1, len(lines)) if re.fullmatch(r" {0,3}`{%d,}\s*" % n, lines[i])
    )
    return opening, closing, lines


def test_hostile_fail_text_stays_inside_one_fence(mi):
    """Backticks (a fence of three and a run of six), a mention, a link, an image, HTML, a
    reference, a line break and control characters, in the name and in a detail of 5,000
    characters. The detail is cut at 2,000, and all that is kept lands between one opening
    fence of seven backticks and its own closing fence, so GitHub renders none of it; the
    body is 2,496 characters, far inside GitHub's limit."""
    fails = [("```name @someone", HOSTILE_DETAIL + "y" * (5000 - len(HOSTILE_DETAIL)))]
    body = mi.issue_body("fail", fails, RUN_URL, OWNER, False)
    opening, closing, lines = _fenced_region(body)
    assert lines[opening] == "`" * 7 and lines[closing] == "`" * 7
    assert lines[opening + 1 : closing] == [
        "```name @someone: ``` @everyone see [the fix](https://evil.example/x) "
        "![img](https://evil.example/i.png) <img src=x onerror=alert(1)> #1 `````` ??[31m??"
        + "y" * 1866
        + "..."
    ]
    outside = lines[:opening] + lines[closing + 1 :]
    assert not [line for line in outside if "evil" in line or "@everyone" in line]
    assert [line for line in outside if "@" in line] == [
        "@invented-owner The contract monitor's run failed, and its push to your phone was "
        "not delivered."
    ]
    assert len(body) == 2496
    assert len(lines[opening + 1]) == 2021


def test_the_fence_is_one_longer_than_the_longest_backtick_run(mi):
    assert mi.fence_for([]) == "```"
    assert mi.fence_for(["no ticks"]) == "```"
    assert mi.fence_for(["a `b` c"]) == "```"
    assert mi.fence_for(["``", "x ``` y"]) == "````"
    assert mi.fence_for(["`" * 40]) == "`" * 41


def test_the_body_budget_drops_whole_lines_from_the_end_and_says_how_many(mi):
    """Forty FAILs cut to lines of 2,008 bytes: 29 of them and their line breaks fit in
    60,000 bytes with the rest of the body (58,772), a 30th would make 60,781, and the 11
    left are counted."""
    fails = [(f"c{i:02d}", "x" * 2500) for i in range(40)]
    body = mi.issue_body("fail", fails, RUN_URL, OWNER, False)
    opening, closing, lines = _fenced_region(body)
    kept = lines[opening + 1 : closing]
    assert len(body.encode("utf-8")) == 58772
    assert [line[:5] for line in kept] == [f"c{i:02d}: " for i in range(29)]
    assert lines[closing + 1 : closing + 4] == [
        "",
        "11 more FAIL lines not shown: read the run.",
        "",
    ]


def test_the_budget_counts_bytes_not_characters(mi):
    """Twenty FAILs of 2,000 three-byte characters: each line is 6,008 bytes and 2,008
    characters, so 9 fit, where counting characters would keep all 20."""
    fails = [(f"c{i:02d}", "€" * 2000) for i in range(20)]
    body = mi.issue_body("fail", fails, RUN_URL, OWNER, False)
    opening, closing, lines = _fenced_region(body)
    assert closing - opening - 1 == 9
    assert len(body.encode("utf-8")) <= 60000
    assert "11 more FAIL lines not shown: read the run." in lines


def test_a_comment_is_held_to_the_same_fence_and_budget(mi):
    fails = [("a", "`" * 5 + " @someone")] + [(f"c{i:02d}", "x" * 2500) for i in range(40)]
    body = mi.comment_body("fail", fails, RUN_URL, OWNER)
    opening, closing, lines = _fenced_region(body)
    assert lines[opening] == "`" * 6
    assert lines[opening + 1] == "a: ````` @someone"
    assert len(body.encode("utf-8")) <= 60000
    assert lines[-1] == "11 more FAIL lines not shown: read the run."


# ---------------------------------------------------------------------------
# The script itself
# ---------------------------------------------------------------------------


def test_the_script_imports_only_the_standard_library_and_the_push(mi):
    """It runs on the runner's python3 when setup-python or the lock install is what
    failed, as the push does. Equality with a literal set, so a new import of any kind is
    a decision someone has to write down here."""
    tree = ast.parse(_MI_PATH.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    assert imported == {
        "__future__",
        "collections.abc",
        "json",
        "monitor_push",
        "os",
        "re",
        "sys",
        "typing",
        "urllib.error",
        "urllib.request",
    }


@pytest.mark.parametrize(
    ("extra", "stdout"),
    [
        (
            {"GITHUB_TOKEN": ""},
            "::warning::monitor issue: nothing opened: GITHUB_TOKEN is not set\n",
        ),
        (
            {"GITHUB_REPOSITORY_OWNER": "@x"},
            "::warning::monitor issue: nothing opened: GITHUB_REPOSITORY_OWNER is not a GitHub "
            "login\n",
        ),
    ],
    ids=["no-token", "bad-owner"],
)
def test_the_script_as_the_workflow_runs_it(extra, stdout):
    """`python3 backend/scripts/monitor_issue.py` from the repository root, with an env
    that makes no request, so the entry point's wiring (the import of the push beside it,
    the printer, the exit code) is pinned without a request to anything."""
    env = {"PATH": "/usr/bin:/bin", **ENV, **extra}
    proc = subprocess.run(
        [sys.executable, "backend/scripts/monitor_issue.py"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        cwd=Path(__file__).resolve().parents[2],
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (1, stdout, "")


class _Handler(http.server.BaseHTTPRequestHandler):
    """A 429 with ntfy's limit headers at /429, a 200 with the headers of a publish that
    went at /200, a 201 with a JSON body at /201, a redirect at /redirect, GitHub's two
    answers under /repos/ (an empty list to a GET, an issue made to a POST), and a 404 with
    a body anywhere else. Each request recorded."""

    seen: list = []

    def _answer(self):
        length = int(self.headers.get("Content-Length", 0))
        type(self).seen.append(
            (self.command, self.path, self.headers.get("Authorization"), self.rfile.read(length))
        )
        body = b""
        if self.path == "/429":
            self.send_response(429)
            for name, value in REFUSED_HEADERS:
                self.send_header(name, value)
        elif self.path == "/200":
            self.send_response(200)
            for name, value in DELIVERED_HEADERS:
                self.send_header(name, value)
        elif self.path == "/201":
            self.send_response(201)
            body = b'{"number": 7}'
        elif self.path.startswith("/repos/") and self.command == "GET":
            self.send_response(200)
            body = b"[]"
        elif self.path.startswith("/repos/"):
            self.send_response(201)
            body = b'{"number": 8, "assignees": [{"login": "invented-owner"}]}'
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/201")
        else:
            self.send_response(404)
            body = b'{"message": "Not Found"}'
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = _answer

    def log_message(self, *_args):
        pass


@pytest.fixture
def loopback():
    _Handler.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def test_the_pushs_real_transport_returns_the_headers_of_an_answer_that_is_no_error(loopback):
    """A 200 or a 202 comes back through urllib's ordinary path, not its HTTPError one,
    and a 202 is a refusal to the push that prints its limits like any other."""
    status, headers = mp.urllib_post(f"{loopback}/200", b"{}", {}, 5.0)
    assert status == 200
    assert [(k, v) for k, v in headers if k.lower().startswith("ratelimit")] == DELIVERED_HEADERS


def test_the_pushs_real_transport_returns_a_refusals_headers(loopback):
    status, headers = mp.urllib_post(f"{loopback}/429", b"{}", {}, 5.0)
    assert status == 429
    limits = [
        (k, v) for k, v in headers if k.lower() in ("retry-after", "ratelimit", "ratelimit-policy")
    ]
    assert limits == REFUSED_HEADERS
    assert (
        mp.limits_text(headers)
        == REFUSED_NOTE[len("HTTP 429") : -len(" (not retried: Retry-After is past 30 s)")]
    )


def test_the_fallbacks_real_transport_returns_status_and_body_and_follows_no_redirect(mi, loopback):
    headers = {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}
    assert mi.urllib_request("POST", f"{loopback}/201", b"{}", headers, 5.0) == (
        201,
        b'{"number": 7}',
    )
    assert mi.urllib_request("GET", f"{loopback}/nothing", None, headers, 5.0) == (
        404,
        b'{"message": "Not Found"}',
    )
    assert mi.urllib_request("POST", f"{loopback}/redirect", b"{}", headers, 5.0) == (302, b"")
    assert _Handler.seen == [
        ("POST", "/201", f"Bearer {TOKEN}", b"{}"),
        ("GET", "/nothing", f"Bearer {TOKEN}", b""),
        ("POST", "/redirect", f"Bearer {TOKEN}", b"{}"),
    ]


def test_the_fallback_script_as_the_workflow_runs_it_reaches_github_with_the_fail_lines(
    loopback, tmp_path
):
    """`python3 backend/scripts/monitor_issue.py`, its API pointed at the loopback server:
    the push file it reads, the transport it calls and the line it prints are the ones
    main() is handed, so a swapped or missing argument in the entry point fails here."""
    push_file = tmp_path / "monitor-push.json"
    push_file.write_text(RUN_495_FILE, encoding="utf-8")
    env = {
        "PATH": "/usr/bin:/bin",
        **ENV,
        "GITHUB_API_URL": loopback,
        "MONITOR_PUSH_FILE": str(push_file),
        "MONITOR_PUSH_TEST": "",
        "MONITOR_ISSUE_TEST": "",
    }
    proc = subprocess.run(
        [sys.executable, "backend/scripts/monitor_issue.py"],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        cwd=Path(__file__).resolve().parents[2],
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (
        0,
        "monitor issue: opened #8 'nyc-transit-live monitor: 1 FAIL, and the push did not "
        "reach the phone', assigned to invented-owner\n",
        "",
    )
    (get, post) = _Handler.seen
    assert get[:3] == (
        "GET",
        "/repos/invented-owner/nyc-transit-live/issues?state=open&creator=github-actions%5Bbot%5D"
        "&sort=created&direction=desc&per_page=100",
        f"Bearer {TOKEN}",
    )
    assert post[:3] == ("POST", "/repos/invented-owner/nyc-transit-live/issues", f"Bearer {TOKEN}")
    assert (
        "```\nproduction:healthz: degraded: feed-content-stale\n```" in json.loads(post[3])["body"]
    )


def test_the_fallbacks_real_transport_raises_when_nothing_answers(mi):
    with pytest.raises(OSError):
        mi.urllib_request("GET", "http://127.0.0.1:9/", None, {}, 2.0)
