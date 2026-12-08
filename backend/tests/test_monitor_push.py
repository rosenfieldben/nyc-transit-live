"""Tests for backend/scripts/monitor_push.py, the push a failed monitor run sends.

Every expectation is a literal. The topic in every test is invented here and is not the
real one, which lives only in the repository secret NTFY_TOPIC and appears nowhere in
this repository. Nothing here reaches ntfy: the transport is a fake, except in the one
test of the real transport, which talks to a server on the loopback interface.

The script lives under scripts/ (not an importable package), so it is loaded from its
file path, as test_contract_monitor.py loads the monitor.
"""

import ast
import http.client
import http.server
import importlib.util
import json
import subprocess
import sys
import threading
from pathlib import Path

import pytest

_SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
_MP_PATH = _SCRIPTS / "monitor_push.py"
_spec = importlib.util.spec_from_file_location("monitor_push", _MP_PATH)
mp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mp)

_cm_spec = importlib.util.spec_from_file_location(
    "contract_monitor", _SCRIPTS / "contract_monitor.py"
)
cm = importlib.util.module_from_spec(_cm_spec)
_cm_spec.loader.exec_module(cm)

# Invented for these tests. Shaped like a real topic so read_topic accepts it.
TOPIC = "invented-Topic_0042"

RUN_492_ENV = {
    "GITHUB_SERVER_URL": "https://github.com",
    "GITHUB_REPOSITORY": "rosenfieldben/nyc-transit-live",
    "GITHUB_RUN_ID": "47566626847",
}
RUN_492_URL = "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847"

# Run 492's two FAIL lines, verbatim from its log (2026-12-05 20:39:24 UTC), name and
# detail split where the monitor's format_lines joins them.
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

RUN_492_MESSAGE = (
    "production:njt-schedule: production's schedule is behind NJ Transit's publication: "
    "redeploy (16 of 38 checked trips contradict the schedule's train number (38 joined, 0 "
    "with no identity, 0 repeated); 0 of 46 against the schedule this run downloaded)\n"
    "production:healthz: degraded: feed-content-stale, njt-schedule-behind; for ten minutes "
    "of the NJ Transit decodes that could judge, and through any outage or quiet night "
    "since, production's trains have contradicted the train numbers its schedule gives "
    "their trip ids; riders are shown the trains' own numbers and last stops; "
    "production:njt-schedule says whether a redeploy fixes it, when it has a decode of each "
    "side\n"
    "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847"
)


class FakePost:
    """A transport that answers from a script: an int is a status with no headers, an
    exception is raised as a request that got no response. Every call is recorded."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def __call__(self, url, body, headers, timeout):
        self.calls.append((url, body, dict(headers), timeout))
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer, []


def _no_file(path):
    raise FileNotFoundError(path)


# ---------------------------------------------------------------------------
# The message
# ---------------------------------------------------------------------------


def test_run_492_two_fail_lines_make_this_exact_push():
    payload = mp.push_payload(RUN_492_FAILS, RUN_492_URL, "fail")
    assert payload["message"] == RUN_492_MESSAGE
    assert payload == {
        "title": "nyc-transit-live monitor: 2 FAIL",
        "message": RUN_492_MESSAGE,
        "priority": 4,
        "tags": ["warning"],
        "click": "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
    }


def test_run_url_is_built_from_githubs_three_default_variables():
    assert mp.run_url(RUN_492_ENV) == RUN_492_URL
    assert mp.run_url({**RUN_492_ENV, "GITHUB_SERVER_URL": "https://github.com/"}) == RUN_492_URL


@pytest.mark.parametrize("missing", ["GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"])
def test_without_any_one_of_the_three_there_is_no_click_and_no_url_line(missing):
    env = {k: v for k, v in RUN_492_ENV.items() if k != missing}
    assert mp.run_url(env) is None
    assert mp.run_url({**RUN_492_ENV, missing: ""}) is None
    payload = mp.push_payload(RUN_492_FAILS[:1], mp.run_url(env), "fail")
    assert payload == {
        "title": "nyc-transit-live monitor: 1 FAIL",
        "message": "production:njt-schedule: production's schedule is behind NJ Transit's "
        "publication: redeploy (16 of 38 checked trips contradict the schedule's train number "
        "(38 joined, 0 with no identity, 0 repeated); 0 of 46 against the schedule this run "
        "downloaded)",
        "priority": 4,
        "tags": ["warning"],
    }


def test_a_detail_is_cut_at_600_characters_and_marked():
    exactly = mp.push_payload([("a", "x" * 600)], None, "fail")["message"]
    over = mp.push_payload([("a", "x" * 601)], None, "fail")["message"]
    assert exactly == "a: " + "x" * 600
    assert over == "a: " + "x" * 600 + "..."
    assert len(over) == 606


def test_a_line_break_inside_a_fail_never_starts_a_second_line():
    payload = mp.push_payload([("na\nme", "first\nsecond\r\nthird")], None, "fail")
    assert payload["message"] == "na me: first second third"


def test_the_budget_drops_whole_lines_from_the_end_and_says_how_many():
    """Ten FAILs of 612 bytes each: four fit beside the "more" line and the URL in 3,000
    bytes (2,569), five would not. Past ntfy's 4,096-byte line, where a message becomes an
    attachment, the count would be 4 or fewer, so the literal 6 is what holds the budget
    under it."""
    fails = [(f"check-{i}", "x" * 700) for i in range(10)]
    message = mp.push_payload(fails, RUN_492_URL, "fail")["message"]
    lines = message.split("\n")
    assert len(message.encode("utf-8")) == 2569
    assert [line[:9] for line in lines[:4]] == ["check-0: ", "check-1: ", "check-2: ", "check-3: "]
    assert lines[4:] == [
        "6 more FAIL lines not shown: read the run.",
        "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
    ]
    assert mp.MESSAGE_BYTES == 3000


def test_the_budget_counts_bytes_of_utf8_not_characters():
    """590 two-byte characters a line: two lines fit in 3,000 bytes (2,489), though
    1,309 characters would leave room for four if characters were counted."""
    fails = [(f"c-{i}", "é" * 590) for i in range(5)]
    message = mp.push_payload(fails, RUN_492_URL, "fail")["message"]
    assert len(message.encode("utf-8")) == 2489
    assert len(message) == 1309
    assert message.split("\n")[2:] == [
        "3 more FAIL lines not shown: read the run.",
        "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
    ]


def test_the_budget_edge_is_3000_bytes_with_the_url_counted():
    """Four 600-byte lines, a fifth of 521, and the 74-byte URL come to exactly 3,000
    bytes and all stay; one byte more drops the fifth. A budget measured without the URL,
    or with < for <=, keeps or drops the wrong one here."""
    four = [("a", "x" * 597)] * 4
    exactly = mp.push_payload(four + [("b", "y" * 518)], RUN_492_URL, "fail")["message"]
    over = mp.push_payload(four + [("b", "y" * 519)], RUN_492_URL, "fail")["message"]
    assert len(exactly.encode("utf-8")) == 3000
    assert exactly.split("\n")[4] == "b: " + "y" * 518
    assert len(over.encode("utf-8")) == 2520
    assert over.split("\n")[4:] == [
        "1 more FAIL line not shown: read the run.",
        "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
    ]


def test_one_dropped_line_is_singular():
    fails = [("a", "x" * 600)] * 5 + [("b", "y")]
    message = mp.push_payload(fails, None, "fail")["message"]
    assert message.split("\n")[-1] == "2 more FAIL lines not shown: read the run."
    fails = [("a", "x" * 597)] * 5
    message = mp.push_payload(fails, None, "fail")["message"]
    assert message.split("\n")[-1] == "1 more FAIL line not shown: read the run."


def test_the_unfinished_and_test_pushes_say_what_they_are():
    assert mp.push_payload([], RUN_492_URL, "unfinished") == {
        "title": "nyc-transit-live monitor: did not finish",
        "message": "The run failed and left no FAIL lines for this push to read: a step "
        "before the checks failed, or the monitor stopped, or it could not write them. Read "
        "the run.\nhttps://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
        "priority": 4,
        "tags": ["warning"],
        "click": "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
    }
    assert mp.push_payload([], None, "test") == {
        "title": "nyc-transit-live monitor: TEST push",
        "message": "A test push, from a dispatch with push_test ticked. No check ran, and the "
        "run ends red on purpose.",
        "priority": 4,
        "tags": ["warning"],
    }


def test_every_title_is_ascii():
    for mode in ("fail", "unfinished", "test"):
        assert mp.push_payload([("a", "é")], None, mode)["title"].isascii()


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError, match="unknown push mode 'warn'"):
        mp.push_payload([], None, "warn")


# ---------------------------------------------------------------------------
# The topic
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("env", "expected"),
    [
        ({}, (None, "NTFY_TOPIC is not set")),
        ({"NTFY_TOPIC": ""}, (None, "NTFY_TOPIC is not set")),
        ({"NTFY_TOPIC": " \t \n"}, (None, "NTFY_TOPIC is not set")),
        ({"NTFY_TOPIC": "invented-Topic_0042\n"}, ("invented-Topic_0042", None)),
        ({"NTFY_TOPIC": "  invented-Topic_0042  "}, ("invented-Topic_0042", None)),
        ({"NTFY_TOPIC": "https://ntfy.sh/invented"}, (None, "NTFY_TOPIC is not a bare topic name")),
        ({"NTFY_TOPIC": "a" * 64}, ("a" * 64, None)),
        ({"NTFY_TOPIC": "a" * 65}, (None, "NTFY_TOPIC is not a bare topic name")),
        ({"NTFY_TOPIC": "two words"}, (None, "NTFY_TOPIC is not a bare topic name")),
        ({"NTFY_TOPIC": "café"}, (None, "NTFY_TOPIC is not a bare topic name")),
    ],
    ids=[
        "unset",
        "empty",
        "whitespace-only",
        "trailing-newline-stripped",
        "surrounding-spaces-stripped",
        "full-url",
        "64-characters",
        "65-characters",
        "inner-space",
        "non-ascii",
    ],
)
def test_read_topic(env, expected):
    assert mp.read_topic(env) == expected
    value = env.get("NTFY_TOPIC")
    if expected[0] is None and value and value.strip():
        assert value.strip() not in expected[1]


# ---------------------------------------------------------------------------
# The send
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("answers", "expected", "requests", "sleeps"),
    [
        ((200,), (True, "HTTP 200"), 1, []),
        ((500, 200), (True, "HTTP 500, then HTTP 200"), 2, [5.0]),
        ((429, 429), (False, "HTTP 429, then HTTP 429"), 2, [5.0]),
        ((400,), (False, "HTTP 400"), 1, []),
        (
            (ConnectionResetError("reset"), 200),
            (True, "ConnectionResetError, then HTTP 200"),
            2,
            [5.0],
        ),
        ((503, 502), (False, "HTTP 503, then HTTP 502"), 2, [5.0]),
        ((201,), (False, "HTTP 201"), 1, []),
        ((302,), (False, "HTTP 302"), 1, []),
        ((TimeoutError(), TimeoutError()), (False, "TimeoutError, then TimeoutError"), 2, [5.0]),
        ((413,), (False, "HTTP 413"), 1, []),
        ((431,), (False, "HTTP 431"), 1, []),
        ((404,), (False, "HTTP 404"), 1, []),
        (
            (http.client.BadStatusLine("not http"), 200),
            (True, "BadStatusLine, then HTTP 200"),
            2,
            [5.0],
        ),
    ],
    ids=[
        "200",
        "500-then-200",
        "429-twice",
        "400",
        "exception-then-200",
        "5xx-twice",
        "201-is-not-200",
        "302-is-not-followed",
        "no-response-twice",
        "413-is-not-retried",
        "431-above-429-is-not-retried",
        "404-is-not-retried",
        "a-non-oserror-is-no-response",
    ],
)
def test_send(answers, expected, requests, sleeps):
    post = FakePost(*answers)
    slept = []
    assert mp.send({"title": "t", "message": "m"}, TOPIC, post, slept.append) == expected
    assert len(post.calls) == requests
    assert slept == sleeps
    assert {call[3] for call in post.calls} == {10.0}


def test_the_topic_rides_only_in_the_body_posted_to_ntfys_root():
    post = FakePost(200)
    mp.send(mp.push_payload(RUN_492_FAILS, RUN_492_URL, "fail"), TOPIC, post, lambda _s: None)
    ((url, body, headers, _timeout),) = post.calls
    assert url == "https://ntfy.sh/"
    assert headers == {"Content-Type": "application/json"}
    assert body.count(TOPIC.encode()) == 1
    assert json.loads(body) == {
        "topic": "invented-Topic_0042",
        "title": "nyc-transit-live monitor: 2 FAIL",
        "message": RUN_492_MESSAGE,
        "priority": 4,
        "tags": ["warning"],
        "click": "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847",
    }


def test_accented_text_goes_on_the_wire_as_utf8_not_as_escapes():
    """Eleven FAILs of 120 accented letters: 2,825 bytes of message, 3,052 of body. As
    \\u escapes the body would be 8,332 bytes, past the 8,192 ntfy reads of a JSON body
    at its default 4,096-byte message limit, and a 413 is not retried."""
    fails = [(f"check-{i}", "\u00e9" * 120) for i in range(11)]
    payload = mp.push_payload(fails, RUN_492_URL, "fail")
    post = FakePost(200)
    mp.send(payload, TOPIC, post, lambda _s: None)
    body = post.calls[0][1]
    assert len(payload["message"].encode("utf-8")) == 2825
    assert len(body) == 3052
    assert "\u00e9".encode("utf-8") in body and b"\\u00e9" not in body


def test_a_lone_surrogate_becomes_a_question_mark_not_a_lost_push():
    payload = mp.push_payload([("a", "bad \ud800 text")], None, "fail")
    assert payload["message"] == "a: bad ? text"
    post = FakePost(200)
    assert mp.send(payload, TOPIC, post, lambda _s: None) == (True, "HTTP 200")


def test_nothing_printed_carries_the_topic_when_the_transport_prints_it(capsys):
    """A library's exception text is where a URL, a header or a body would show up. The
    push names only the exception's class, so the topic in that text goes nowhere."""
    post = FakePost(
        OSError(f"POST https://ntfy.sh/{TOPIC} failed for topic {TOPIC}"),
        OSError(f"again {TOPIC}"),
    )
    printed = []
    env = {**RUN_492_ENV, "NTFY_TOPIC": TOPIC, "MONITOR_PUSH_TEST": "true"}
    assert mp.main(env, _no_file, post, lambda _s: None, printed.append) == 1
    assert printed == ["::warning::monitor push: nothing sent: OSError, then OSError"]
    captured = capsys.readouterr()
    assert TOPIC not in "".join(printed) + captured.out + captured.err


def test_a_topic_that_is_an_exception_class_name_is_scrubbed_from_the_note():
    post = FakePost(TimeoutError(), TimeoutError())
    assert mp.send({}, "TimeoutError", post, lambda _s: None) == (False, "***, then ***")


# ---------------------------------------------------------------------------
# The modes and main()
# ---------------------------------------------------------------------------


def _files(contents):
    def read_text(path):
        if path not in contents:
            raise FileNotFoundError(path)
        return contents[path]

    return read_text


_PUSH_FILE = "/runner-temp/monitor-push.json"
_RUN_492_FILE = json.dumps(
    {
        "fails": [{"name": n, "detail": d} for n, d in RUN_492_FAILS],
        "counts": {"fail": 2, "warn": 2, "checks": 23},
    }
)


def test_the_three_modes():
    files = _files({_PUSH_FILE: _RUN_492_FILE})
    with_file = {"MONITOR_PUSH_FILE": _PUSH_FILE}
    assert mp.choose_mode({**with_file, "MONITOR_PUSH_TEST": "true"}, files) == ("test", [])
    assert mp.choose_mode({**with_file, "MONITOR_PUSH_TEST": "false"}, files) == (
        "fail",
        RUN_492_FAILS,
    )
    assert mp.choose_mode({**with_file, "MONITOR_PUSH_TEST": ""}, files) == ("fail", RUN_492_FAILS)
    assert mp.choose_mode({"MONITOR_PUSH_FILE": "/elsewhere.json"}, files) == ("unfinished", [])
    assert mp.choose_mode({}, files) == ("unfinished", [])


@pytest.mark.parametrize(
    "contents",
    [
        "",
        "{",
        "[]",
        '{"fails": []}',
        '{"fails": {"name": "a", "detail": "b"}}',
        '{"fails": [{"name": "a"}]}',
        '{"fails": [{"name": "a", "detail": 3}]}',
        '{"fails": ["a: b"]}',
    ],
    ids=[
        "empty",
        "truncated",
        "not-an-object",
        "no-fails",
        "fails-not-a-list",
        "no-detail",
        "detail-not-text",
        "fail-not-an-object",
    ],
)
def test_a_file_the_monitor_did_not_write_reads_as_unfinished(contents):
    files = _files({_PUSH_FILE: contents})
    assert mp.choose_mode({"MONITOR_PUSH_FILE": _PUSH_FILE}, files) == ("unfinished", [])


def test_a_file_that_will_not_decode_reads_as_unfinished():
    def read_text(_path):
        return b"\xff".decode("utf-8")

    assert mp.choose_mode({"MONITOR_PUSH_FILE": _PUSH_FILE}, read_text) == ("unfinished", [])


_MESSAGES = {
    "nyc-transit-live monitor: 2 FAIL": RUN_492_MESSAGE,
    "nyc-transit-live monitor: did not finish": (
        "The run failed and left no FAIL lines for this push to read: a step before the checks "
        "failed, or the monitor stopped, or it could not write them. Read the run.\n"
        "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847"
    ),
    "nyc-transit-live monitor: TEST push": (
        "A test push, from a dispatch with push_test ticked. No check ran, and the run ends "
        "red on purpose.\n"
        "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847"
    ),
}


@pytest.mark.parametrize(
    ("extra", "title"),
    [
        ({"MONITOR_PUSH_FILE": _PUSH_FILE}, "nyc-transit-live monitor: 2 FAIL"),
        ({}, "nyc-transit-live monitor: did not finish"),
        ({"MONITOR_PUSH_TEST": "true"}, "nyc-transit-live monitor: TEST push"),
    ],
    ids=["fail", "unfinished", "test"],
)
def test_main_sends_each_mode_and_prints_one_line(extra, title):
    post = FakePost(200)
    printed = []
    env = {**RUN_492_ENV, "NTFY_TOPIC": TOPIC, **extra}
    files = _files({_PUSH_FILE: _RUN_492_FILE})
    assert mp.main(env, files, post, lambda _s: None, printed.append) == 0
    assert printed == [f"monitor push: sent '{title}' (HTTP 200)"]
    body = json.loads(post.calls[0][1])
    assert body["title"] == title
    assert body["message"] == _MESSAGES[title]
    assert (
        body["click"]
        == "https://github.com/rosenfieldben/nyc-transit-live/actions/runs/47566626847"
    )


def test_main_with_no_topic_sends_nothing_and_returns_1():
    """1, not 0, since claude/monitor-alarm-fallback: the fallback runs only after this
    step fails, so a 0 here would silence both routes when the secret is gone."""
    post = FakePost()
    printed = []
    assert mp.main(RUN_492_ENV, _no_file, post, lambda _s: None, printed.append) == 1
    assert printed == ["::warning::monitor push: nothing sent: NTFY_TOPIC is not set"]
    assert post.calls == []


def test_a_push_test_with_no_topic_returns_1():
    """A push test is the operator asking for a push, so no topic to send it to is a
    push that should have gone and did not, unlike a fork's real failure."""
    post = FakePost()
    printed = []
    env = {**RUN_492_ENV, "MONITOR_PUSH_TEST": "true", "NTFY_TOPIC": " "}
    assert mp.main(env, _no_file, post, lambda _s: None, printed.append) == 1
    assert printed == ["::warning::monitor push: nothing sent: NTFY_TOPIC is not set"]
    assert post.calls == []


def test_main_with_a_topic_set_but_unusable_sends_nothing_and_returns_1():
    post = FakePost()
    printed = []
    env = {**RUN_492_ENV, "NTFY_TOPIC": "https://ntfy.sh/invented"}
    assert mp.main(env, _no_file, post, lambda _s: None, printed.append) == 1
    assert printed == ["::warning::monitor push: nothing sent: NTFY_TOPIC is not a bare topic name"]
    assert post.calls == []


def test_main_returns_1_when_the_send_fails():
    post = FakePost(400)
    printed = []
    env = {**RUN_492_ENV, "NTFY_TOPIC": TOPIC}
    assert mp.main(env, _no_file, post, lambda _s: None, printed.append) == 1
    assert printed == ["::warning::monitor push: nothing sent: HTTP 400"]


def test_the_monitors_file_round_trips_into_run_492s_push(tmp_path):
    """The two scripts' halves of the hand-off, together: what the monitor writes for
    run 492's results is what the push reads, and the message is the literal above."""
    results = [cm.Result(f"pass-{i}", cm.PASS, "p") for i in range(19)]
    results[4:4] = [cm.Result("path-static", cm.WARN, "w"), cm.Result("bus-realtime", cm.WARN, "w")]
    results += [cm.Result(name, cm.FAIL, detail) for name, detail in RUN_492_FAILS]
    body = cm.push_file_body(results)
    assert json.loads(body) == json.loads(_RUN_492_FILE)
    path = tmp_path / "monitor-push.json"
    path.write_text(body, encoding="utf-8")
    mode, fails = mp.choose_mode({"MONITOR_PUSH_FILE": str(path)}, mp._read_text)
    assert (mode, fails) == ("fail", RUN_492_FAILS)
    assert mp.push_payload(fails, RUN_492_URL, mode)["message"] == RUN_492_MESSAGE


def test_the_two_scripts_name_the_same_file_variable():
    assert mp.PUSH_FILE_VAR == cm.PUSH_FILE_VAR == "MONITOR_PUSH_FILE"


# ---------------------------------------------------------------------------
# The script itself
# ---------------------------------------------------------------------------


def test_the_script_imports_only_the_standard_library():
    """The push must run on the runner's python3 when setup-python or the lock install
    is what failed. Equality with a literal set, so a new import of any kind is a
    decision someone has to write down here."""
    tree = ast.parse(_MP_PATH.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module)
    # typing since claude/monitor-upstream-quiet, for the NamedTuple the upstream-only
    # verdict is read into (monitor_push.UpstreamOnly); standard library, as
    # monitor_issue's own typing import is.
    assert imported == {
        "__future__",
        "collections.abc",
        "json",
        "os",
        "re",
        "sys",
        "time",
        "typing",
        "urllib.error",
        "urllib.request",
    }


@pytest.mark.parametrize(
    ("extra", "exit_code", "stdout"),
    [
        ({}, 1, "::warning::monitor push: nothing sent: NTFY_TOPIC is not set\n"),
        (
            {"MONITOR_PUSH_TEST": "true"},
            1,
            "::warning::monitor push: nothing sent: NTFY_TOPIC is not set\n",
        ),
        (
            {"NTFY_TOPIC": "https://ntfy.sh/invented"},
            1,
            "::warning::monitor push: nothing sent: NTFY_TOPIC is not a bare topic name\n",
        ),
    ],
    ids=["no-topic", "push-test-no-topic", "refused-topic"],
)
def test_the_script_as_the_workflow_runs_it(extra, exit_code, stdout):
    """`python3 backend/scripts/monitor_push.py`, with an env that sends nothing, so
    the entry point's wiring (which callable is the printer, and that the exit code
    reaches the process) is pinned without a request to anything."""
    env = {"PATH": "/usr/bin:/bin", **RUN_492_ENV, **extra}
    proc = subprocess.run(
        [sys.executable, str(_MP_PATH)], env=env, capture_output=True, text=True, timeout=30
    )
    assert (proc.returncode, proc.stdout, proc.stderr) == (exit_code, stdout, "")


class _Handler(http.server.BaseHTTPRequestHandler):
    """Answers each POST with the status its path names, and a redirect from /redirect."""

    seen: list = []

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        type(self).seen.append((self.command, self.path, self.rfile.read(length)))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/200")
        else:
            self.send_response(int(self.path.strip("/")))
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_GET = do_POST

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


def test_the_real_transport_returns_statuses_and_never_follows_a_redirect(loopback):
    headers = {"Content-Type": "application/json"}
    assert mp.urllib_post(f"{loopback}/200", b"{}", headers, 5.0)[0] == 200
    assert mp.urllib_post(f"{loopback}/500", b"{}", headers, 5.0)[0] == 500
    assert mp.urllib_post(f"{loopback}/429", b"{}", headers, 5.0)[0] == 429
    assert mp.urllib_post(f"{loopback}/redirect", b'{"a":1}', headers, 5.0)[0] == 302
    assert _Handler.seen == [
        ("POST", "/200", b"{}"),
        ("POST", "/500", b"{}"),
        ("POST", "/429", b"{}"),
        ("POST", "/redirect", b'{"a":1}'),
    ]


def test_the_real_transport_raises_when_nothing_answers():
    with pytest.raises(OSError):
        mp.urllib_post("http://127.0.0.1:9/", b"{}", {}, 2.0)
