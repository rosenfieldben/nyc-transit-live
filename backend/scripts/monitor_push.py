"""Push a failed contract monitor run to the operator's phone through ntfy.

THE DESIGN'S Q5 (a), BUILT (docs/design/static-refresh.md: section 3.6 and the
Decisions' Q5 row). A red scheduled run reached a person only through GitHub's own
failure notifications, and in the NJ Transit republications of 2026-11-27, 2026-12-02
and 2026-12-04 those did not once reach Ben in time (docs/reviews/audit-2026-10-12.md).
So the workflow's last step, which runs only when the job has failed, runs this script,
and it posts one message to ntfy.sh: the run's FAIL lines, or that the run did not get
as far as writing them, or a test.

STANDARD LIBRARY ONLY. The step runs on whatever python3 the runner has, whether or not
setup-python ran or the lock installed, because a run that failed at `pip install` is a
run that must still be pushed. A test reads this file's imports against a literal
allowlist.

THE TOPIC IS THE ONLY LOCK. Every topic on ntfy.sh is public, and "the topic is
essentially a password" (docs.ntfy.sh/publish). So it lives in the repository secret
NTFY_TOPIC, and it travels only inside the JSON body posted to ntfy's root URL, never
in a URL that an exception, a proxy log or this script's own output could print. Nothing
this script prints is built from it, and every note is scrubbed of it besides.

NEVER THE RUN'S RESULT. The workflow runs this step only after a failure and with
continue-on-error, so the run is already red and stays exactly as red whatever happens
here. It does hold the run open while it runs, as any step does: two attempts and the
step's two-minute timeout bound that, and a push that goes takes a second or two.
This script's exit code only marks the step: 1 when a push that should have gone did not.
"""

from __future__ import annotations

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence

# Publish as JSON: "you must PUT/POST to the ntfy root URL, not to the topic URL", with
# the topic a field of the body (docs.ntfy.sh/publish, read 2026-12-06). The root URL is
# the point: it is the same for every topic, so no URL this script makes can leak one.
NTFY_URL = "https://ntfy.sh/"

TOPIC_VAR = "NTFY_TOPIC"
PUSH_FILE_VAR = "MONITOR_PUSH_FILE"
PUSH_TEST_VAR = "MONITOR_PUSH_TEST"

MODE_FAIL = "fail"
MODE_UNFINISHED = "unfinished"
MODE_TEST = "test"

TITLE_PREFIX = "nyc-transit-live monitor: "

# One FAIL's detail is cut here. The longest the monitor has printed, run 481's
# production:healthz, runs to 1,356 characters, and two of those would crowd every
# other FAIL out of the budget below; 600 keeps the verdict and the first reasons.
DETAIL_CHARS = 600

# ntfy.sh sends a message over 4,096 bytes as an attachment, which a phone shows as a
# file to open rather than as text (docs.ntfy.sh/publish, Limitations). 3,000 leaves room
# under that for whatever ntfy counts that this script does not.
MESSAGE_BYTES = 3000

# 4 is "high" in ntfy's table: "Long vibration burst, default notification sound with a
# pop-over notification." A failed run asks for a look today, which is what FAIL means.
PRIORITY_HIGH = 4

TIMEOUT_S = 10.0
RETRY_AFTER_S = 5.0

# ntfy's own rule for a topic name: "letters, numbers, underscores and dashes
# ([-_A-Za-z0-9]), and may be up to 64 characters long" (docs.ntfy.sh/publish).
_TOPIC_RE = re.compile(r"[-_A-Za-z0-9]{1,64}")

TOPIC_NOT_SET = "NTFY_TOPIC is not set"
TOPIC_NOT_BARE = "NTFY_TOPIC is not a bare topic name"

UNFINISHED_LINE = (
    "The run failed and left no FAIL lines for this push to read: a step before the "
    "checks failed, or the monitor stopped, or it could not write them. Read the run."
)
TEST_LINE = (
    "A test push, from a dispatch with push_test ticked. No check ran, and the run "
    "ends red on purpose."
)

# The transport: (url, body, headers, timeout) to the HTTP status of the response it
# got, raising when it got none. Injected so the tests never reach ntfy.
Post = Callable[[str, bytes, Mapping[str, str], float], int]


def run_url(env: Mapping[str, str]) -> str | None:
    """This run's page, from the three default variables GitHub sets in every step, or
    None when any is missing: a push with no link is still a push, and a guessed link
    would be worse than none."""
    server = env.get("GITHUB_SERVER_URL")
    repository = env.get("GITHUB_REPOSITORY")
    run_id = env.get("GITHUB_RUN_ID")
    if not (server and repository and run_id):
        return None
    return f"{server.rstrip('/')}/{repository}/actions/runs/{run_id}"


def _one_line(text: str) -> str:
    """One line per FAIL means a FAIL's own line break cannot start a second one.

    And text that is valid UTF-8, because the budget counts UTF-8 bytes and the body is
    sent as UTF-8: a lone surrogate, which a JSON escape in the hand-off file can carry,
    would make either encode raise and lose the push. It becomes a "?" instead."""
    text = text.encode("utf-8", "replace").decode("utf-8")
    return " ".join(text.splitlines())


def _cut(detail: str) -> str:
    detail = _one_line(detail)
    if len(detail) <= DETAIL_CHARS:
        return detail
    return detail[:DETAIL_CHARS] + "..."


def _more_line(dropped: int) -> str:
    return f"{dropped} more FAIL line{'' if dropped == 1 else 's'} not shown: read the run."


def _fit(lines: Sequence[str], url: str | None) -> str:
    """The lines, then the URL last, within MESSAGE_BYTES of UTF-8.

    Whole lines drop from the end, never from the middle of one, because the monitor
    prints its FAILs in a fixed order and the first ones are the upstream checks a
    production FAIL is read against. When even no line fits beside the URL, which needs
    a URL or a "more" line near the budget by itself, what is left goes as it is: ntfy
    then delivers it as an attachment, which is still a push."""
    tail = [url] if url else []
    message = ""
    for keep in range(len(lines), -1, -1):
        dropped = len(lines) - keep
        parts = list(lines[:keep]) + ([_more_line(dropped)] if dropped else []) + tail
        message = "\n".join(parts)
        if len(message.encode("utf-8")) <= MESSAGE_BYTES:
            break
    return message


def push_payload(
    fails: Sequence[tuple[str, str]], run_url: str | None, mode: str
) -> dict[str, object]:
    """The JSON fields of one push, every one but the topic, which only send() adds.

    `fails` is the monitor's FAILs as (name, detail), in the monitor's order. Only a
    FAIL is pushed, never a WARN: a WARN is "notable but expected in some conditions"
    (the README), and a push that fires on what is expected teaches its reader to
    ignore it. The title is ASCII by construction, so no header or client can mangle it.
    """
    if mode == MODE_FAIL:
        title = f"{TITLE_PREFIX}{len(fails)} FAIL"
        lines = [f"{_one_line(name)}: {_cut(detail)}" for name, detail in fails]
    elif mode == MODE_UNFINISHED:
        title = f"{TITLE_PREFIX}did not finish"
        lines = [UNFINISHED_LINE]
    elif mode == MODE_TEST:
        title = f"{TITLE_PREFIX}TEST push"
        lines = [TEST_LINE]
    else:
        raise ValueError(f"unknown push mode {mode!r}")
    payload: dict[str, object] = {
        "title": title,
        "message": _fit(lines, run_url),
        "priority": PRIORITY_HIGH,
        "tags": ["warning"],
    }
    if run_url:
        payload["click"] = run_url
    return payload


def read_topic(env: Mapping[str, str]) -> tuple[str | None, str | None]:
    """The topic, or None and why not. Pure, and like njt_mint_permitted in the
    monitor it echoes nothing from the env: a refusal names the variable, never the
    value, since a value that is almost the topic is almost the password.

    Surrounding whitespace is stripped first, because a secret pasted into GitHub's
    form picks up a trailing newline easily and that is still plainly the topic. After
    that only ntfy's own topic alphabet is accepted, which refuses a whole URL pasted
    where the name belongs (it would carry the topic into a field ntfy would not read
    as one).
    """
    value = (env.get(TOPIC_VAR) or "").strip()
    if not value:
        return None, TOPIC_NOT_SET
    if not _TOPIC_RE.fullmatch(value):
        return None, TOPIC_NOT_BARE
    return value, None


def _scrub(note: str, topic: str) -> str:
    return note.replace(topic, "***")


def send(
    payload: Mapping[str, object],
    topic: str,
    post: Post,
    sleep: Callable[[float], None],
) -> tuple[bool, str]:
    """Post the push, at most twice. Returns whether ntfy took it, and a note naming
    what each attempt got: a status, or the class of the exception that stood in for
    one. Never the exception's text, which is where a library would put a URL or a
    body, and the note is scrubbed of the topic besides.

    Success is HTTP 200, what ntfy answers a publish with. A second attempt, 5 s
    later, only when the first got no response at all or a 429 or a 5xx, the answers
    that can change by themselves; a 4xx says the request is wrong and would be wrong
    again. The 10 s is urllib's, per socket operation (connect, TLS, each read), and the
    name lookup before them has none, so two attempts and the wait usually end within
    about 25 s and the workflow's two-minute step timeout is the hard bound.
    """
    # UTF-8 as it is, not \u escapes: the budget is counted in UTF-8 bytes, and with the
    # escapes a message of accented text inside it grows threefold on the wire, past the
    # 8,192 bytes ntfy reads of a JSON body at its default 4,096-byte message limit.
    body = json.dumps({"topic": topic, **payload}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    notes: list[str] = []
    for attempt in (1, 2):
        try:
            status = post(NTFY_URL, body, headers, TIMEOUT_S)
        except Exception as exc:  # no HTTP response: DNS, connect, TLS, timeout
            notes.append(type(exc).__name__)
            retry = True
        else:
            notes.append(f"HTTP {status}")
            if status == 200:
                return True, _scrub(", then ".join(notes), topic)
            retry = status == 429 or 500 <= status <= 599
        if not (retry and attempt == 1):
            break
        sleep(RETRY_AFTER_S)
    return False, _scrub(", then ".join(notes), topic)


def read_push_file(path: str, read_text: Callable[[str], str]) -> list[tuple[str, str]] | None:
    """The FAILs the monitor wrote (contract_monitor.push_file_body), or None when the
    file is missing, unreadable or not what the monitor writes. None means the push
    says the run did not finish: a run that is red with no FAIL lines to show is still
    a run that needs a look, so a bad file loses the detail and never the push."""
    try:
        data = json.loads(read_text(path))
    except (OSError, ValueError):
        return None
    fails = data.get("fails") if isinstance(data, dict) else None
    if not isinstance(fails, list) or not fails:
        return None
    pairs: list[tuple[str, str]] = []
    for fail in fails:
        if not isinstance(fail, dict):
            return None
        name, detail = fail.get("name"), fail.get("detail")
        if not (isinstance(name, str) and isinstance(detail, str)):
            return None
        pairs.append((name, detail))
    return pairs


def choose_mode(
    env: Mapping[str, str], read_text: Callable[[str], str]
) -> tuple[str, list[tuple[str, str]]]:
    """test when the dispatch asked for one; else fail when the monitor left its
    FAILs; else unfinished. A test wins over a file because a push-test run never runs
    the monitor, so any file it found would be something else's."""
    if env.get(PUSH_TEST_VAR) == "true":
        return MODE_TEST, []
    path = env.get(PUSH_FILE_VAR)
    fails = read_push_file(path, read_text) if path else None
    if fails:
        return MODE_FAIL, fails
    return MODE_UNFINISHED, []


def main(
    env: Mapping[str, str],
    read_text: Callable[[str], str],
    post: Post,
    sleep: Callable[[float], None],
    out: Callable[[str], None],
) -> int:
    """Send the push and print one line saying what went, or a ::warning:: saying why
    nothing did. 0 when it went, or when no topic is set on a real failure (a fork, or
    before the secret exists: nothing was asked for); 1 when one should have gone and did
    not, which is a send that failed, a topic set but not usable as one, or a push test
    with no topic, since a push test is the operator asking for one."""
    mode, fails = choose_mode(env, read_text)
    payload = push_payload(fails, run_url(env), mode)
    topic, refusal = read_topic(env)
    if topic is None:
        out(f"::warning::monitor push: nothing sent: {refusal}")
        return 0 if refusal == TOPIC_NOT_SET and mode != MODE_TEST else 1
    sent, note = send(payload, topic, post, sleep)
    if sent:
        out(f"monitor push: sent {payload['title']!r} ({note})")
        return 0
    out(f"::warning::monitor push: nothing sent: {note}")
    return 1


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is an answer, not a route. urllib would follow a 301, 302 or 303 as a
    GET without the body, and a 200 from wherever it led would read as a push that went
    when none did. Returning None makes urllib raise the 3xx as an HTTPError instead."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_post(url: str, body: bytes, headers: Mapping[str, str], timeout: float) -> int:
    """The real transport. An HTTPError carries a response, so its status is returned
    like any other; anything else raised means there was no response to read."""
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        exc.close()
        return int(exc.code)


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


if __name__ == "__main__":
    sys.exit(main(os.environ, _read_text, urllib_post, time.sleep, print))
