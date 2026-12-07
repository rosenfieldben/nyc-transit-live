"""Push a failed contract monitor run to the operator's phone through ntfy.

THE DESIGN'S Q5 (a), BUILT (docs/design/static-refresh.md: section 3.6 and the
Decisions' Q5 row). A red scheduled run reached a person only through GitHub's own
failure notifications, and in the NJ Transit republications of 2026-11-27, 2026-12-02
and 2026-12-04 those did not once reach Ben in time (docs/reviews/audit-2026-10-12.md).
So the workflow's push step, which runs only when the job has failed, runs this script,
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

NEVER THE RUN'S RESULT. The workflow runs this step only after a failure, so the run is
already red and stays exactly as red whatever happens here. It does hold the run open
while it runs, as any step does: two attempts and the step's two-minute timeout bound
that, and a push that goes takes a second or two. This script's exit code marks the
step: 0 when the push went, 1 whenever nothing was sent. A red step here is what runs the
workflow's fallback, backend/scripts/monitor_issue.py, which opens a GitHub issue.

A REFUSAL CAN LAST HOURS. Run 495 (2026-12-06) got HTTP 429 twice and sent nothing.
ntfy.sh counts an anonymous sender's messages by IP address, 250 a day, and GitHub's
hosted runners send from addresses other projects share, so whether a push goes depends
on which address the runner drew. So a refusal's line names the limits ntfy sent with it
(Retry-After, RateLimit and RateLimit-Policy), and the one retry follows the server: it
waits out a Retry-After of 30 s or less, and is skipped when the wait is longer, which is
the fallback's to answer and not a second request's.

AN UPSTREAM-ONLY FAILURE IS QUIET (claude/monitor-upstream-quiet). When the monitor's
file carries its verdict that the run failed upstream only (contract_monitor.upstream_only:
production:healthz its only FAIL, on feed-content-stale alone, for feeds production polls
without error and whose content the monitor's own read of the upstream also finds old),
the push goes at ntfy's low priority, titled to say so and naming the feeds. Ben chose
quiet for it on 2026-12-06: no deploy fixes it and nobody here can. A verdict not exactly
as the monitor writes it is no verdict, and the push goes as loud as any other FAIL.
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
from typing import NamedTuple

# Publish as JSON: "you must PUT/POST to the ntfy root URL, not to the topic URL", with
# the topic a field of the body (docs.ntfy.sh/publish, read 2026-12-06). The root URL is
# the point: it is the same for every topic, so no URL this script makes can leak one.
NTFY_URL = "https://ntfy.sh/"

TOPIC_VAR = "NTFY_TOPIC"
PUSH_FILE_VAR = "MONITOR_PUSH_FILE"
PUSH_TEST_VAR = "MONITOR_PUSH_TEST"
# The dispatch's issue_test input. Ticked, this step sends nothing and ends red, so the
# fallback after it runs exactly as it does after a push ntfy refused.
ISSUE_TEST_VAR = "MONITOR_ISSUE_TEST"

MODE_FAIL = "fail"
MODE_UNFINISHED = "unfinished"
MODE_TEST = "test"
MODE_QUIET = "upstream-only"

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

# 2 is "low": "No vibration or sound. Notification will not visibly show up until
# notification drawer is pulled down." (docs.ntfy.sh/publish, Message priority, read
# 2026-12-06; in a JSON publish priority is "int (one of: 1, 2, 3, 4, or 5)"). For an
# upstream-only failure alone: it is there to be read when Ben looks, not to interrupt him
# for something no deploy can fix. Not 1, "min", which files it under "Other
# notifications", out of sight even when he does look.
PRIORITY_LOW = 2

# The names a quiet push may put in its title, MIRRORED from the monitor
# (contract_monitor.PRODUCTION_FEED_NAMES and RAILROAD_SYSTEMS), since this script imports
# only the standard library; a test holds the copies equal. The title is this script's
# own text, so a name outside these makes the verdict unreadable and the push loud.
FEED_NAMES = ("buses", "subways", "railroads", "path", "ferry", "njt")
RAILROAD_SYSTEMS = ("LIRR", "MNR")

# What starts each of the verdict's reasons in a quiet push's message, after the FAIL lines.
QUIET_PREFIX = "upstream only: "

TIMEOUT_S = 10.0
# The wait before the one retry when the server names none.
RETRY_AFTER_S = 5.0
# The longest Retry-After the retry waits out. Run 495's kind of refusal names hours
# (Retry-After 32646 on 2026-12-06, the messages allowance at 0 of 250), and no wait that
# fits the step's two-minute timeout reaches the end of one; a second request inside it
# would only be refused again. 30 s keeps two attempts and the wait well inside two minutes.
RETRY_AFTER_MAX_S = 30

# The response headers that say which allowance ran out and for how long, in the order a
# refusal's line prints them. ntfy.sh sends both RateLimit headers twice, one per
# allowance, for example `"requests";r=59;t=5` and `"messages";r=218;t=81666`.
LIMIT_HEADERS = ("Retry-After", "RateLimit", "RateLimit-Policy")
# Server text in a log line that is also an Actions workflow command (::warning::), so a
# strict allowlist: the characters these headers' own grammars use (letters, digits,
# space, the double quote, ; = , . _ - and the colon of an HTTP-date). Any other
# character, a line break or the % of a command's escapes above all, prints as "?".
_LIMIT_CHAR_RE = re.compile(r'[^A-Za-z0-9 ";=,:._-]')
LIMIT_CHARS = 100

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

ISSUE_TEST_SKIP = "issue_test is ticked, so this run skips the push and the issue fallback runs"

# A response's headers as (name, value) pairs in the order received, a repeated header
# kept as each of its lines: ntfy's two RateLimit lines are two allowances, not one.
Headers = Sequence[tuple[str, str]]

# The transport: (url, body, headers, timeout) to the HTTP status and headers of the
# response it got, raising when it got none. Injected so the tests never reach ntfy.
Post = Callable[[str, bytes, Mapping[str, str], float], tuple[int, Headers]]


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


class UpstreamOnly(NamedTuple):
    """The monitor's upstream-only verdict as its file carries it (read_upstream_only):
    each feed it names with that feed's railroad systems, and its reasons."""

    feeds: tuple[tuple[str, tuple[str, ...]], ...]
    reasons: tuple[str, ...]

    def labels(self) -> list[str]:
        """Each feed as the monitor's line names it: `railroads (LIRR)`, `subways`."""
        return [
            f"{name} ({', '.join(systems)})" if systems else name for name, systems in self.feeds
        ]


def push_payload(
    fails: Sequence[tuple[str, str]],
    run_url: str | None,
    mode: str,
    quiet: UpstreamOnly | None = None,
) -> dict[str, object]:
    """The JSON fields of one push, every one but the topic, which only send() adds.

    `fails` is the monitor's FAILs as (name, detail), in the monitor's order. Only a
    FAIL is pushed, never a WARN: a WARN is "notable but expected in some conditions"
    (the README), and a push that fires on what is expected teaches its reader to
    ignore it. The title is ASCII by construction, so no header or client can mangle it.

    An upstream-only run (`quiet`, the monitor's verdict) is the one push at PRIORITY_LOW:
    titled to say so and naming the feeds, its message the FAIL lines and then the
    verdict's reasons. Every other push is PRIORITY_HIGH, as before.
    """
    priority = PRIORITY_HIGH
    if mode == MODE_FAIL:
        title = f"{TITLE_PREFIX}{len(fails)} FAIL"
        lines = [f"{_one_line(name)}: {_cut(detail)}" for name, detail in fails]
    elif mode == MODE_QUIET:
        if quiet is None:
            raise ValueError("an upstream-only push needs the monitor's verdict")
        title = f"{TITLE_PREFIX}upstream only: {', '.join(quiet.labels())}"
        lines = [f"{_one_line(name)}: {_cut(detail)}" for name, detail in fails]
        lines += [f"{QUIET_PREFIX}{_cut(reason)}" for reason in quiet.reasons]
        priority = PRIORITY_LOW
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
        "priority": priority,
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


def _header_values(headers: Headers, name: str) -> list[str]:
    """Every value of one header, in order. Names compare without case: ntfy sends
    `ratelimit`, and the specification writes `RateLimit`."""
    return [str(value) for key, value in headers if str(key).lower() == name.lower()]


def server_text(text: str, secret: str = "") -> str:
    """A server's text made fit for a log line: through the allowlist, then `secret` (the
    topic, or the fallback's token) replaced by "***", then cut at LIMIT_CHARS, marked
    "...". Scrubbed before the cut, because a cut through the secret would leave a piece
    of it that no exact match finds afterwards."""
    text = _LIMIT_CHAR_RE.sub("?", text)
    if secret:
        text = text.replace(secret, "***")
    if len(text) > LIMIT_CHARS:
        text = text[:LIMIT_CHARS] + "..."
    return text


def limits_text(headers: Headers, secret: str = "") -> str:
    """The refused response's limit headers, as ` [Name: value]` each in LIMIT_HEADERS'
    order, or "" when it sent none of them. A header sent more than once is joined with
    ", ", as a comma-separated list means the same thing in HTTP. Each value is
    server_text's, with the topic as its secret. The brackets and the parenthesis after
    them are outside the allowlist, so no value can fake either."""
    parts = []
    for name in LIMIT_HEADERS:
        values = _header_values(headers, name)
        if values:
            text = server_text(", ".join(value.strip() for value in values), secret)
            parts.append(f" [{name}: {text}]")
    return "".join(parts)


_DELTA_SECONDS_RE = re.compile(r"[0-9]+")


def retry_after_s(headers: Headers) -> int | None:
    """The first Retry-After as whole seconds, or None when there is none or it is not
    a number of seconds. An HTTP-date reads as none, and so keeps the 5 s retry: ntfy
    sends seconds, and a date would need a clock this script does not keep. More than
    nine digits, which is over 31 years, reads as 999,999,999: past any wait either way,
    and int() refuses a string of more than 4,300 digits."""
    values = _header_values(headers, "Retry-After")
    if not values:
        return None
    value = values[0].strip()
    if not _DELTA_SECONDS_RE.fullmatch(value):
        return None
    digits = value.lstrip("0") or "0"
    return int(digits) if len(digits) <= 9 else 999_999_999


def _retry_wait(status: int, headers: Headers) -> tuple[float | None, str]:
    """How long to wait before the one retry, or None for no retry, with what the note
    adds when the server's own wait is why. Only a 429 or a 5xx is retried: a 4xx says the
    request is wrong and would be wrong again, whatever Retry-After it carries."""
    if not (status == 429 or 500 <= status <= 599):
        return None, ""
    after = retry_after_s(headers)
    if after is None:
        return RETRY_AFTER_S, ""
    if after <= RETRY_AFTER_MAX_S:
        return float(after), ""
    return None, f" (not retried: Retry-After is past {RETRY_AFTER_MAX_S} s)"


def send(
    payload: Mapping[str, object],
    topic: str,
    post: Post,
    sleep: Callable[[float], None],
) -> tuple[bool, str]:
    """Post the push, at most twice. Returns whether ntfy took it, and a note naming
    what each attempt got: a status with the limit headers a refusal carried, or the
    class of the exception that stood in for a response. Never the exception's text,
    which is where a library would put a URL or a body, and the note is scrubbed of the
    topic besides.

    Success is HTTP 200, what ntfy answers a publish with. A second attempt only when
    the first got no response at all or a 429 or a 5xx, the answers that can change by
    themselves: after the response's Retry-After when it is 30 s or less, never when it
    is longer, and after 5 s when there is none. The 10 s is urllib's, per socket
    operation (connect, TLS, each read), and the name lookup before them has none, so two
    attempts and a wait usually end within about 50 s and the workflow's two-minute step
    timeout is the hard bound.
    """
    # UTF-8 as it is, not \u escapes: the budget is counted in UTF-8 bytes, and with the
    # escapes a message of accented text inside it grows threefold on the wire, past the
    # 8,192 bytes ntfy reads of a JSON body at its default 4,096-byte message limit.
    body = json.dumps({"topic": topic, **payload}, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    notes: list[str] = []
    for attempt in (1, 2):
        try:
            status, got = post(NTFY_URL, body, headers, TIMEOUT_S)
        except Exception as exc:  # no HTTP response: DNS, connect, TLS, timeout
            notes.append(type(exc).__name__)
            wait: float | None = RETRY_AFTER_S
        else:
            if status == 200:
                notes.append("HTTP 200")
                return True, _scrub(", then ".join(notes), topic)
            wait, why = _retry_wait(status, got)
            notes.append(f"HTTP {status}{limits_text(got, topic)}{why if attempt == 1 else ''}")
        if wait is None or attempt == 2:
            break
        sleep(wait)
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


def _quiet_feed(item: object) -> tuple[str, tuple[str, ...]] | None:
    """One feed of the verdict, or None unless it is as the monitor writes it: a name from
    FEED_NAMES, and a list of systems, which for railroads is one or more distinct names
    from RAILROAD_SYSTEMS (the monitor calls railroads upstream-only only for systems
    production names) and for every other feed is empty."""
    if not isinstance(item, dict):
        return None
    name, systems = item.get("name"), item.get("systems")
    if not (isinstance(name, str) and name in FEED_NAMES and isinstance(systems, list)):
        return None
    if name != "railroads":
        return (name, ()) if not systems else None
    if not systems or len(set(map(str, systems))) != len(systems):
        return None
    if not all(isinstance(s, str) and s in RAILROAD_SYSTEMS for s in systems):
        return None
    return name, tuple(systems)


def read_upstream_only(path: str, read_text: Callable[[str], str]) -> UpstreamOnly | None:
    """The monitor's upstream-only verdict, the file's "upstream_only"
    (contract_monitor.push_file_body), or None when the file carries none or carries one
    not exactly as the monitor writes it: beside FAILs that are production:healthz alone,
    at least one feed, each read by _quiet_feed and none named twice, and one reason per
    feed, each text. None is loud: a verdict this script cannot read whole, or one that
    disagrees with the FAILs it came with, never makes a push quiet (the adversarial
    round's F6)."""
    try:
        data = json.loads(read_text(path))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    fails, block = data.get("fails"), data.get("upstream_only")
    if not (isinstance(fails, list) and len(fails) == 1 and isinstance(fails[0], dict)):
        return None
    if fails[0].get("name") != "production:healthz" or not isinstance(block, dict):
        return None
    feeds, reasons = block.get("feeds"), block.get("reasons")
    if not (isinstance(feeds, list) and feeds and isinstance(reasons, list)):
        return None
    if len(reasons) != len(feeds) or not all(isinstance(reason, str) for reason in reasons):
        return None
    named = [_quiet_feed(item) for item in feeds]
    read = [feed for feed in named if feed is not None]
    if len(read) != len(feeds) or len({name for name, _systems in read}) != len(read):
        return None
    return UpstreamOnly(tuple(read), tuple(reasons))


def choose(
    env: Mapping[str, str], read_text: Callable[[str], str]
) -> tuple[str, list[tuple[str, str]], UpstreamOnly | None]:
    """test when the dispatch asked for one; else, when the monitor left its FAILs,
    upstream-only when it left its verdict that they are, and fail when not; else
    unfinished. A test wins over a file because a push-test run never runs the monitor,
    so any file it found would be something else's. The third item is the verdict, for
    an upstream-only mode alone."""
    if env.get(PUSH_TEST_VAR) == "true":
        return MODE_TEST, [], None
    path = env.get(PUSH_FILE_VAR)
    fails = read_push_file(path, read_text) if path else None
    if fails and path:
        quiet = read_upstream_only(path, read_text)
        if quiet is not None:
            return MODE_QUIET, fails, quiet
        return MODE_FAIL, fails, None
    return MODE_UNFINISHED, [], None


def choose_mode(
    env: Mapping[str, str], read_text: Callable[[str], str]
) -> tuple[str, list[tuple[str, str]]]:
    """choose's mode and FAILs, without the verdict."""
    mode, fails, _quiet = choose(env, read_text)
    return mode, fails


def main(
    env: Mapping[str, str],
    read_text: Callable[[str], str],
    post: Post,
    sleep: Callable[[float], None],
    out: Callable[[str], None],
) -> int:
    """Send the push and print one line saying what went, or a ::warning:: saying why
    nothing did. 0 when it went; 1 whenever nothing was sent: a send that failed, a topic
    set but not usable as one, and no topic at all. That last was 0 while this step was the
    only route ("a fork, or before the secret exists: nothing was asked for"). Since the
    fallback runs only after this step fails, a 0 there would turn off both routes for a
    secret deleted or saved blank, so it is 1 like the rest (Ben's ruling, 2026-12-06).

    An issue test is 1 before anything else, with no request: the dispatch asked to see
    the fallback, which runs only after this step fails, so this step fails without
    sending, whatever the topic."""
    if env.get(ISSUE_TEST_VAR) == "true":
        out(f"::warning::monitor push: nothing sent: {ISSUE_TEST_SKIP}")
        return 1
    mode, fails, quiet = choose(env, read_text)
    payload = push_payload(fails, run_url(env), mode, quiet)
    topic, refusal = read_topic(env)
    if topic is None:
        out(f"::warning::monitor push: nothing sent: {refusal}")
        return 1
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


# Shared with monitor_issue.py, whose GitHub requests carry the job's token: a redirect
# not followed is also an Authorization header not carried to wherever it pointed.
NO_REDIRECT_OPENER = urllib.request.build_opener(_NoRedirect)


def urllib_post(
    url: str, body: bytes, headers: Mapping[str, str], timeout: float
) -> tuple[int, Headers]:
    """The real transport. An HTTPError carries a response, so its status and headers
    are returned like any other's; anything else raised means there was no response to
    read. The headers are every line the response sent, repeats kept (items(), not a
    dict). This used to return the status alone, so run 495's log says HTTP 429 twice and
    cannot say which allowance ran out or for how long."""
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with NO_REDIRECT_OPENER.open(request, timeout=timeout) as response:
            return int(response.status), list(response.headers.items())
    except urllib.error.HTTPError as exc:
        got = list(exc.headers.items()) if exc.headers is not None else []
        exc.close()
        return int(exc.code), got


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


if __name__ == "__main__":
    sys.exit(main(os.environ, _read_text, urllib_post, time.sleep, print))
