"""Open a GitHub issue when a failed monitor run's push did not reach the phone.

THE SECOND ROUTE TO THE PHONE. Run 495 (2026-12-06), the first real FAIL after the push
was built, failed on `production:healthz: degraded: feed-content-stale`, and its push
got HTTP 429 twice and sent nothing: ntfy.sh allows each anonymous sending address 250
messages a day, and GitHub's hosted runners share their addresses with other projects.
Ben chose this fallback over a paid ntfy plan on 2026-12-06 (docs/design/static-refresh.md
3.6 and the Decisions' Q5 row). The workflow runs this script only when its push step
failed, and it opens an issue assigned to the repository's owner whose body mentions
them. GitHub Mobile can push both: its settings list "Direct mentions" and "Assignments
to issues or pull requests" (docs.github.com, Configuring notifications, read 2026-12-06).

ONE OPEN ALARM AT A TIME. While an alarm issue this script opened is still open, a later
failure comments there, mentioning the owner again, instead of opening a second. It is
found without a label, which might not exist: an open issue opened by github-actions[bot]
whose body's first line is ALARM_MARKER. A test issue's first line is TEST_MARKER, so it
is never that issue, and a test opens its own issue and never comments on the alarm's.
The owner closes the alarm issue when the failure is dealt with.

UPSTREAM TEXT IN A PUBLIC ISSUE. The FAIL lines quote upstream services, and markdown in
them could mention a person, draw a link or load an image in a public issue. So they go
inside a code fence longer than any backtick run they hold, where GitHub renders none of
that, and a control character becomes "?". The title is this script's own text, never
theirs.

THE JOB'S TOKEN. GITHUB_TOKEN, with the job's `issues: write`, is the one secret this
step is given. It rides only in the Authorization header, never in a URL, and nothing
printed is built from it. Its allowance is "1,000 requests per hour per repository"
(docs.github.com, Rate limits for the REST API, read 2026-12-06), so unlike the push it
shares nothing with other projects on the runner's address, and each request is made
once: a second POST after an answer that never came could open a duplicate.

STANDARD LIBRARY ONLY, and monitor_push, which is standard library only itself and whose
reading of the hand-off file and of the run's mode this reuses rather than copies. A test
reads this file's imports against a literal allowlist.

NO ISSUE FOR AN UPSTREAM-ONLY FAILURE (claude/monitor-upstream-quiet). When the monitor's
file carries its verdict that the run failed upstream only (contract_monitor.upstream_only),
this step runs only because that run's low-priority push was not delivered, and it makes no
request at all: no issue, no comment, not even the list of open issues. Ben chose quiet for
that failure, and an issue would page him through GitHub's app for what the push was sent
quietly so as not to. So an upstream-only run whose push was not delivered reaches neither
route, a deleted or blank NTFY_TOPIC included; the push step's red and its warning are what
show it in the run. This step says so in one line, true of the only case it runs in (the
adversarial round's F2: the first wording said the push had gone), and exits 0.

Exit 0 when the issue or the comment was made, or for an upstream-only run; 1, with a
::warning::, when not.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping, Sequence
from typing import NamedTuple

# The push's module sits beside this one. Run as a script, this directory is already
# sys.path[0]; loaded by path, as the tests load it, it is not, so it is added.
_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import monitor_push as mp  # noqa: E402

TOKEN_VAR = "GITHUB_TOKEN"
OWNER_VAR = "GITHUB_REPOSITORY_OWNER"
REPOSITORY_VAR = "GITHUB_REPOSITORY"
API_URL_VAR = "GITHUB_API_URL"
DEFAULT_API_URL = "https://api.github.com"

# Who opens the issue: the job's token acts as this app user, so an issue it opened
# names it as the author. The list asks for its issues alone, and each is checked again.
BOT_LOGIN = "github-actions[bot]"
_BOT_CREATOR = "github-actions%5Bbot%5D"

# The first line of each issue body this script writes. An HTML comment, so a reader of
# the issue sees nothing of it.
ALARM_MARKER = "<!-- nyc-transit-live monitor alarm -->"
TEST_MARKER = "<!-- nyc-transit-live monitor alarm: TEST -->"

# A login: letters, digits and hyphens, up to 39, never a leading hyphen. Anything else
# would be a mention or a path this script did not mean to write.
_OWNER_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}")
_REPOSITORY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}")
# Printable ASCII with no space: a header value that cannot carry a line break.
_TOKEN_RE = re.compile(r"[!-~]+")

# One FAIL's detail is cut here, past the longest the monitor has printed (1,356
# characters, run 481's production:healthz), so the issue shows what the push's 600 cut.
DETAIL_CHARS = 2000

# GitHub's docs give no limit for an issue body (read 2026-12-06); its own refusal is
# widely reported as "body is too long (maximum is 65536 characters)". 60,000 bytes of
# UTF-8 is under that however the characters are counted, since no character is fewer
# bytes than code points or UTF-16 units. Whole lines drop from the end past it.
BODY_BYTES = 60_000

TIMEOUT_S = 10.0

_CONTROL_RE = re.compile(r"[\x00-\x08\x0a-\x1f\x7f-\x9f]")
_BACKTICKS_RE = re.compile(r"`+")

NOT_DELIVERED = "and its push to your phone was not delivered."
CLOSE_LINE = (
    "Close this issue when the failure is dealt with. Until it is closed, a later run "
    "whose push is not delivered comments here instead of opening another issue."
)
FAILS_LINE = "The run's FAIL lines, shown as plain text because they quote upstream services:"
UNFINISHED_LINE = (
    "The run left no FAIL lines to show: a step before the checks failed, or the monitor "
    "stopped, or it could not write them. Read the run."
)
TEST_ISSUE_LINE = (
    "A test of the monitor's issue route, from a dispatch with issue_test ticked: no check "
    "ran, the push was skipped, and the run ends red on purpose."
)
TEST_PUSH_LINE = (
    "A test, from a dispatch with push_test ticked whose TEST push was not delivered: no "
    "check ran, and the run ends red on purpose."
)
TEST_CLOSE_LINE = (
    "Nothing failed. Close this issue: a test issue is never the one a later alarm comments on."
)
QUIET_LINE = (
    "monitor issue: nothing opened: the run failed upstream only ({feeds}), which opens no "
    "issue, so its low-priority push, not delivered, reaches no one"
)

# The transport: (method, url, body or None, headers, timeout) to the HTTP status and
# body of the response it got, raising when it got none. Injected so the tests never
# reach GitHub.
Request = Callable[[str, str, bytes | None, Mapping[str, str], float], tuple[int, bytes]]


class Context(NamedTuple):
    token: str
    owner: str
    repository: str
    api: str


def read_context(env: Mapping[str, str]) -> tuple[Context | None, str | None]:
    """The token, the owner, the repository and the API's base URL, or None and why not.
    Like the push's read_topic, a refusal names the variable and never its value."""
    token = (env.get(TOKEN_VAR) or "").strip()
    if not token:
        return None, f"{TOKEN_VAR} is not set"
    if not _TOKEN_RE.fullmatch(token):
        return None, f"{TOKEN_VAR} is not usable as a token"
    owner = (env.get(OWNER_VAR) or "").strip()
    if not owner:
        return None, f"{OWNER_VAR} is not set"
    if not _OWNER_RE.fullmatch(owner):
        return None, f"{OWNER_VAR} is not a GitHub login"
    repository = (env.get(REPOSITORY_VAR) or "").strip()
    if not repository:
        return None, f"{REPOSITORY_VAR} is not set"
    if not _REPOSITORY_RE.fullmatch(repository):
        return None, f"{REPOSITORY_VAR} is not owner/name"
    api = (env.get(API_URL_VAR) or "").strip().rstrip("/") or DEFAULT_API_URL
    return Context(token, owner, repository, api), None


def choose(
    env: Mapping[str, str], read_text: Callable[[str], str]
) -> tuple[str, list[tuple[str, str]], mp.UpstreamOnly | None]:
    """The push's own mode (monitor_push.choose: test, else the FAILs the monitor left,
    upstream-only when it left its verdict that they are, else unfinished), with one more
    way to be a test: the dispatch's issue_test, which the push step skips its send for.
    The third item is the verdict, for an upstream-only mode alone."""
    if env.get(mp.ISSUE_TEST_VAR) == "true":
        return mp.MODE_TEST, [], None
    return mp.choose(env, read_text)


def choose_mode(
    env: Mapping[str, str], read_text: Callable[[str], str]
) -> tuple[str, list[tuple[str, str]]]:
    """choose's mode and FAILs, without the verdict."""
    mode, fails, _quiet = choose(env, read_text)
    return mode, fails


def _inert(text: str) -> str:
    return _CONTROL_RE.sub("?", text)


def fail_lines(fails: Sequence[tuple[str, str]]) -> list[str]:
    """One line per FAIL as `name: detail`, as the push writes them, the detail cut at
    DETAIL_CHARS and marked, and no control character left."""
    lines = []
    for name, detail in fails:
        detail = mp._one_line(detail)
        if len(detail) > DETAIL_CHARS:
            detail = detail[:DETAIL_CHARS] + "..."
        lines.append(_inert(f"{mp._one_line(name)}: {detail}"))
    return lines


def fence_for(lines: Sequence[str]) -> str:
    """Backticks, one more than the longest run of them in the lines and never fewer than
    three. A fence closes only at a line of at least as many backticks as opened it, so no
    line inside can close this one, and inside it GitHub renders no mention, link, image,
    HTML or reference."""
    longest = max((len(run) for line in lines for run in _BACKTICKS_RE.findall(line)), default=0)
    return "`" * max(3, longest + 1)


def _fit(compose: Callable[[list[str], int], str], lines: Sequence[str]) -> str:
    """compose(kept, dropped) with as many whole lines from the front as fit BODY_BYTES,
    as the push's own budget drops them, and what is left when none fits."""
    body = ""
    for keep in range(len(lines), -1, -1):
        body = compose(list(lines[:keep]), len(lines) - keep)
        if len(body.encode("utf-8")) <= BODY_BYTES:
            break
    return body


def _fails_part(lines: list[str], dropped: int) -> list[str]:
    if not lines and not dropped:
        return [UNFINISHED_LINE]
    fence = fence_for(lines)
    part = [FAILS_LINE, "\n".join([fence, *lines, fence])]
    if dropped:
        part.append(mp._more_line(dropped))
    return part


def _run_line(url: str | None) -> str:
    return f"Run: {url}" if url else "Run: not known"


def issue_title(mode: str, fails: Sequence[tuple[str, str]]) -> str:
    """ASCII and this script's own words: the FAIL text never reaches a title."""
    if mode == mp.MODE_FAIL:
        return f"nyc-transit-live monitor: {len(fails)} FAIL, and the push did not reach the phone"
    if mode == mp.MODE_UNFINISHED:
        return "nyc-transit-live monitor: did not finish, and the push did not reach the phone"
    if mode == mp.MODE_TEST:
        return "TEST nyc-transit-live monitor: a test run, nothing failed"
    raise ValueError(f"unknown issue mode {mode!r}")


def issue_body(
    mode: str,
    fails: Sequence[tuple[str, str]],
    url: str | None,
    owner: str,
    issue_test: bool,
) -> str:
    """The body of a new issue: the marker, the mention, the run, then the FAIL lines
    fenced (or why there are none) and how the issue ends. A test's body says which
    dispatch it came from and that nothing failed."""
    if mode == mp.MODE_TEST:
        said = TEST_ISSUE_LINE if issue_test else TEST_PUSH_LINE
        return "\n\n".join([f"{TEST_MARKER}\n@{owner} {said}", _run_line(url), TEST_CLOSE_LINE])
    if mode not in (mp.MODE_FAIL, mp.MODE_UNFINISHED):
        raise ValueError(f"unknown issue mode {mode!r}")
    head = f"{ALARM_MARKER}\n@{owner} The contract monitor's run failed, {NOT_DELIVERED}"

    def compose(kept: list[str], dropped: int) -> str:
        return "\n\n".join([head, _run_line(url), *_fails_part(kept, dropped), CLOSE_LINE])

    return _fit(compose, fail_lines(fails))


def comment_body(mode: str, fails: Sequence[tuple[str, str]], url: str | None, owner: str) -> str:
    """A comment on the open alarm issue: the mention again, the run, its FAIL lines."""
    head = f"@{owner} The contract monitor failed again, {NOT_DELIVERED}"

    def compose(kept: list[str], dropped: int) -> str:
        return "\n\n".join([head, _run_line(url), *_fails_part(kept, dropped)])

    return _fit(compose, fail_lines(fails) if mode == mp.MODE_FAIL else [])


def _headers(token: str, with_body: bool) -> dict[str, str]:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "nyc-transit-live-monitor-issue",
    }
    if with_body:
        headers["Content-Type"] = "application/json"
    return headers


def _call(
    request: Request, method: str, url: str, payload: object, token: str
) -> tuple[int | None, object, str]:
    """One request: (status, the body as JSON or None, a note naming what came back).
    The note is a status or an exception's class, never the exception's text. On a status
    that is not 2xx it adds GitHub's own `message` in parentheses, through the push's
    allowlist, scrub and cut (monitor_push.server_text), because "Resource not accessible
    by integration" and a rate limit are different fixes and the status alone is the same
    403 for both."""
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    try:
        status, data = request(method, url, body, _headers(token, body is not None), TIMEOUT_S)
    except Exception as exc:  # no HTTP response: DNS, connect, TLS, timeout
        return None, None, type(exc).__name__
    try:
        parsed = json.loads(data.decode("utf-8")) if data else None
    except ValueError:
        parsed = None
    note = f"HTTP {status}"
    message = parsed.get("message") if isinstance(parsed, dict) else None
    if not 200 <= status <= 299 and isinstance(message, str) and message.strip():
        note += f" ({mp.server_text(message.strip(), token)})"
    return status, parsed, note


def is_alarm_issue(item: object) -> bool:
    """An open alarm issue this script opened: not a pull request (the issues list
    carries those too), authored by the token's app user, its body's first line the
    alarm marker. A test issue's marker differs, and so does an issue a person wrote."""
    if not isinstance(item, dict) or "pull_request" in item:
        return False
    user = item.get("user")
    body = item.get("body")
    number = item.get("number")
    return (
        isinstance(user, dict)
        and user.get("login") == BOT_LOGIN
        and isinstance(body, str)
        and body.split("\n", 1)[0].strip() == ALARM_MARKER
        and isinstance(number, int)
        and not isinstance(number, bool)
    )


def find_open_alarm(repo_url: str, token: str, request: Request) -> tuple[int | None, str]:
    """The newest open alarm issue's number, or None, with a note when the list could not
    be read. An unread list costs only the comment: the caller opens an issue instead, as
    a second alarm issue is a smaller harm than no alarm."""
    url = (
        f"{repo_url}/issues?state=open&creator={_BOT_CREATOR}"
        "&sort=created&direction=desc&per_page=100"
    )
    status, data, note = _call(request, "GET", url, None, token)
    if status != 200 or not isinstance(data, list):
        return None, f"open issues not read: {note}"
    for item in data:
        if is_alarm_issue(item):
            return item["number"], ""
    return None, ""


def _assigned(data: object, owner: str) -> bool:
    if not isinstance(data, dict) or not isinstance(data.get("assignees"), list):
        return False
    return any(
        isinstance(a, dict) and str(a.get("login", "")).lower() == owner.lower()
        for a in data["assignees"]
    )


def main(
    env: Mapping[str, str],
    read_text: Callable[[str], str],
    request: Request,
    out: Callable[[str], None],
) -> int:
    """Comment on the open alarm issue, or open one, and print one line saying which, or
    a ::warning:: saying why neither was made. For an upstream-only run, neither, with no
    request and before the token is read: one line, and 0."""
    mode, fails, quiet = choose(env, read_text)
    if mode == mp.MODE_QUIET and quiet is not None:
        out(QUIET_LINE.format(feeds=", ".join(quiet.labels())))
        return 0
    context, refusal = read_context(env)
    if context is None:
        out(f"::warning::monitor issue: nothing opened: {refusal}")
        return 1
    token, owner = context.token, context.owner
    url = mp.run_url(env)
    repo_url = f"{context.api}/repos/{context.repository}"
    notes: list[str] = []

    def say(line: str) -> None:
        out(mp._scrub("; ".join([line, *notes]), token))

    if mode != mp.MODE_TEST:
        number, note = find_open_alarm(repo_url, token, request)
        if note:
            notes.append(note)
        if number is not None:
            status, _data, note = _call(
                request,
                "POST",
                f"{repo_url}/issues/{number}/comments",
                {"body": comment_body(mode, fails, url, owner)},
                token,
            )
            if status == 201:
                say(f"monitor issue: commented on #{number}")
                return 0
            notes.append(f"comment on #{number} refused: {note}")

    title = issue_title(mode, fails)
    body = issue_body(mode, fails, url, owner, env.get(mp.ISSUE_TEST_VAR) == "true")
    issue = {"title": title, "body": body}
    status, data, note = _call(
        request, "POST", f"{repo_url}/issues", {**issue, "assignees": [owner]}, token
    )
    if status == 422:
        # GitHub refused the assignee, or something else it could not validate. Without
        # the assignee the mention still notifies, so the issue is worth a second POST:
        # no issue was made by a 422, so this cannot be a duplicate.
        notes.append(f"assignee refused: {note}")
        status, data, note = _call(request, "POST", f"{repo_url}/issues", issue, token)
    if status != 201:
        notes.append(f"issue refused: {note}")
        out(mp._scrub("::warning::monitor issue: nothing opened: " + "; ".join(notes), token))
        return 1
    if not isinstance(data, dict):
        say(f"monitor issue: opened an issue {title!r}, its response unreadable")
        return 0
    number = data.get("number")
    opened = f"#{number}" if isinstance(number, int) else "an issue"
    if _assigned(data, owner):
        say(f"monitor issue: opened {opened} {title!r}, assigned to {owner}")
    else:
        if not any(n.startswith("assignee refused") for n in notes):
            # GitHub's docs: assignees "are silently dropped" for a creator without push
            # access. The mention in the body still notifies.
            notes.append("assignee dropped by GitHub")
        say(f"monitor issue: opened {opened} {title!r}, not assigned")
    return 0


def urllib_request(
    method: str, url: str, body: bytes | None, headers: Mapping[str, str], timeout: float
) -> tuple[int, bytes]:
    """The real transport, on the push's opener, which follows no redirect: a redirect
    followed would carry the Authorization header to wherever it pointed. An HTTPError
    carries a response, so its status and body are returned like any other's."""
    req = urllib.request.Request(url, data=body, headers=dict(headers), method=method)
    try:
        with mp.NO_REDIRECT_OPENER.open(req, timeout=timeout) as response:
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        try:
            data = exc.read()
        except OSError:
            data = b""
        finally:
            exc.close()
        return int(exc.code), data


if __name__ == "__main__":
    sys.exit(main(os.environ, mp._read_text, urllib_request, print))
