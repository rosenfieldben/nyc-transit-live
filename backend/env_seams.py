"""Environment overrides for upstream endpoints, timing constants, and the data root (C6).

WHY THESE EXIST. The hermetic suites are deliberately blind to one thing: they
never run the real backend process against a controlled upstream. pytest injects
clients, Playwright serves mock.js stubs, and each layer can be locally correct
while the rider-facing composite lies, which is the third audit's closing
diagnosis. The C6 contract tier closes that gap by launching the real app against
a simulator, and to do that it has to be able to point every outbound fetch at
the simulator, compress every cadence so a scenario finishes in seconds instead
of minutes, and point the on-disk cache at a tmp directory so a cold start is
reachable at all. These are the seams that make that possible.

EVERY DEFAULT IS THE PRIOR LITERAL, byte for byte. Setting nothing changes
nothing, and tests/test_env_seams.py pins each default BY VALUE against a
hardcoded table, so editing a default in passing fails a named test rather than
quietly shifting production.

Not only a test seam: pointing an upstream at a mirror is an ordinary operational
lever, which is why PATH_RT_URL (13b) and FERRY_RT_BASE (R3) already existed in
this shape. Those two keep their bare os.getenv calls and are deliberately not
routed through here; converting them would be a behavior-neutral churn in code
two audits have already reviewed.

WHY A HELPER RATHER THAN BARE os.getenv AT EACH SITE. load_dotenv runs inside
feeds/shared.py, so a module-level os.getenv only sees .env values if something
pulled feeds.shared in first. Measured: importing static_data, railroad_static,
path_static, ferry_static or bus_static on its own does NOT load it. A bare
os.getenv in those modules would therefore honor a real environment variable but
silently ignore the same name in .env, which is exactly the kind of
works-depending-on-import-order behavior this project keeps having to remove.
Reading through here guarantees dotenv has loaded first, wherever the seam sits.
"""

from __future__ import annotations

import math
import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent

# The same .env feeds/shared.py loads. load_dotenv does not override variables
# already in the real environment and is safe to call twice, so whichever module
# imports first wins the race harmlessly and the other call is a no-op.
load_dotenv(PROJECT_ROOT / ".env")

# EVERY seam name, written out. Deliberately a static list rather than something
# derived at runtime, for two reasons an adversarial review found the hard way:
#
#   1. DEFAULTS below fills as modules IMPORT, so any consumer that has not
#      imported the whole app sees a partial set. Measured against the contract
#      monitor's own import graph, a registry-driven check saw 11 of 16.
#   2. PATH_RT_URL (13b) and FERRY_RT_BASE (R3) predate this module and read their
#      environment with a bare os.getenv, so they never register at all. They are
#      the two upstreams that were redirectable BEFORE C6, which made them exactly
#      the ones a "have any upstreams been redirected" check must not miss.
#
# _record enforces membership, so declaring a seam without listing it here fails
# at import rather than quietly widening the set behind the guard's back.
SEAM_NAMES = (
    # Realtime upstreams.
    "SUBWAY_RT_BASE",
    "RAILROAD_RT_BASE",
    "BUS_RT_URL",
    "ALERTS_RT_BASE",
    "FERRY_ALERTS_URL",
    # NJ Transit realtime (15b), beside the static and token seams below. Two
    # more whole URLs rather than a shared base, for the reason the 15a pair
    # gives: each is consumed by the module that owns it, and a contract scenario
    # has to be able to fail the TRIP UPDATES feed while alerts keep flowing.
    "NJT_TU_URL",
    "NJT_ALERTS_URL",
    # Static archives.
    "SUBWAY_GTFS_URL",
    "RAILROAD_STATIC_BASE",
    "PATH_STATIC_URL",
    "FERRY_STATIC_URL",
    "BUS_STATIC_BASE",
    # NJ Transit (15a). TWO seams rather than one base, because the two endpoints
    # are consumed by different modules for different reasons: njt_auth owns the
    # mint and njt_static owns the archive, and each declares the URL it uses whole,
    # the way PATH_STATIC_URL and FERRY_STATIC_URL do. Both must be redirectable
    # together or the contract tier could point the download at a simulator while
    # the mint still went to NJ Transit, which is a scenario that would silently
    # spend real mints on every CI run.
    "NJT_TOKEN_URL",
    "NJT_STATIC_URL",
    # NJ Transit's mint budget (Audit 6, A01): how many getToken POSTs one process
    # may send per Eastern day, and the base its cooldown ladder starts from. They
    # gate spending against an account the contract monitor shares, so they sit
    # beside the token seam rather than among the timings, and both are read strictly.
    "NJT_DAILY_MINT_ALLOWANCE",
    "NJT_MINT_COOLDOWN_BASE_S",
    # NJ Transit's static refresh timer (Release 2, Step 1): six hours from a check's end,
    # which the contract tier compresses to see a refresh beside both pollers.
    "NJT_REFRESH_PERIOD_S",
    # The other five archives' (Release 2, Step 4b): one hour from a check's end, jittered.
    "PUBLIC_REFRESH_PERIOD_S",
    # Timing.
    "POLL_INTERVAL_S",
    "ALERT_POLL_INTERVAL_S",
    "FEED_RETENTION_MAX_S",
    "STATIC_RETRY_S",
    "STATIC_RETRY_SCHEDULE_S",
    # Filesystem.
    "DATA_DIR",
    # The two predecessors, which are not declared through this module.
    "PATH_RT_URL",
    "FERRY_RT_BASE",
)

# name -> the default this process would use with nothing set, for the seams
# declared THROUGH this module (so the two predecessors above are absent). Recorded
# as the seams are declared, so the inertness test can assert the WHOLE set against
# its own hardcoded table: a default that drifts fails, and so does a seam added
# without being pinned. The registry is deliberately not the test's source of truth
# (a test that asks the code what it should be cannot notice the code changing); it
# is only the thing the hardcoded table is compared against.
DEFAULTS: dict[str, object] = {}


def _record(name: str, default: object) -> None:
    if name not in SEAM_NAMES:
        raise RuntimeError(
            f"env seam {name} is not in SEAM_NAMES; add it there so assert_unset and the "
            "inertness table both see it"
        )
    if name in DEFAULTS and DEFAULTS[name] != default:
        raise RuntimeError(f"env seam {name} declared twice with different defaults")
    DEFAULTS[name] = default


def url(name: str, default: str) -> str:
    """An upstream endpoint override. Trailing slashes are stripped so a base is
    safe to concatenate with a suffix, matching FERRY_RT_BASE's .rstrip("/")."""
    _record(name, default)
    return os.getenv(name, default).rstrip("/")


def seconds(name: str, default: float) -> float:
    """A cadence, retention window, or deadline in seconds.

    A malformed value is a configuration error worth failing loudly on: these are
    set by an operator or a test harness, never by a user, and silently falling
    back to the default would leave a contract scenario timing out with no clue
    why.
    """
    _record(name, default)
    raw = os.getenv(name)
    if raw is None:
        return default
    return float(raw)


def count(name: str, default: int) -> int:
    """A positive whole number, refused at import unless it is one.

    STRICTER THAN seconds() ON PURPOSE. A count here gates spending (the NJ Transit
    mint allowance is the first), and every degenerate value means something worse
    than its default: zero would hold every mint forever, a negative or a fraction
    has no meaning at all, and a malformed string silently replaced by the default
    would hide that an operator's override never took. So anything but a positive
    integer written in decimal raises ValueError while the module imports, which is
    when a deployment can still refuse to come up.
    """
    _record(name, default)
    raw = os.getenv(name)
    if raw is None:
        return default
    text = raw.strip()
    if not (text.isascii() and text.isdecimal()) or int(text) <= 0:
        raise ValueError(f"{name} must be a positive whole number, got {raw!r}")
    return int(text)


def positive_seconds(name: str, default: float) -> float:
    """A duration that gates spending, refused at import unless positive and finite.

    STRICTER THAN seconds() FOR THE REASON count() IS. The NJ Transit mint cooldown
    base is the first: zero or a negative turns the ladder off (a hold that has
    lapsed the instant it starts), nan does the same through a comparison that is
    never true, and inf is clamped to the cap without a word. Each would let an
    override do something other than what it says on the path that spends a budget
    of ten a day, so anything but a positive finite number raises ValueError while
    the module imports. (A finite value below a second or above that cap is refused
    too, beside the cap in njt_auth, since this module has no cap to compare against.)
    """
    _record(name, default)
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except ValueError:
        value = math.nan  # malformed: refused below, with the variable named
    if not (math.isfinite(value) and value > 0):
        raise ValueError(f"{name} must be a positive, finite number of seconds, got {raw!r}")
    return value


def seconds_tuple(name: str, default: tuple[float, ...]) -> tuple[float, ...]:
    """A schedule of seconds, comma separated (the static retry rungs).

    An empty string yields an empty tuple, which the warmup reads as "no schedule"
    and falls back to the steady-state interval; that is an existing documented
    branch (warmups._rung), not a new one.
    """
    _record(name, default)
    raw = os.getenv(name)
    if raw is None:
        return default
    return tuple(float(part) for part in raw.split(",") if part.strip())


def directory(name: str, default_relative: str) -> Path:
    """A filesystem root the process reads and writes under.

    NEEDED BY THE CONTRACT TIER FOR A REASON THE URL SEAMS DO NOT COVER. Redirecting
    an archive's URL is not enough to test a cold start: every static loader caches
    under the repo's data/ directory, so a run in a checkout that already holds a
    valid archive would start by serving the cache, whatever its age, and the
    finding-4 cold-start scenario (no cache, a headers-only publish, never ready)
    could not be expressed. It would also write the simulator's archives over a
    developer's real ones. Pointing the whole data root at a tmp directory solves
    both at once.

    The default is RELATIVE and resolved against PROJECT_ROOT, so the recorded
    default stays a fixed literal rather than an absolute path that differs per
    checkout, which is what lets the inertness table pin it by value. An absolute
    value is used as given, which is how a harness hands over a tmp directory.
    """
    _record(name, default_relative)
    candidate = Path(os.getenv(name, default_relative))
    return candidate if candidate.is_absolute() else PROJECT_ROOT / candidate


def assert_unset(context: str) -> None:
    """Refuse to run `context` with any seam set.

    FOR THE CONTRACT MONITOR, and it matters more than its size suggests. The
    monitor imports feeds.SUBWAY_FEED_URLS, feeds.ALERT_FEED_URLS,
    static_data.SUBWAY_GTFS_URL and friends to watch the REAL upstreams from the
    outside; that independent vantage point is its entire value. Every one of
    those symbols is now redirectable, so a monitor process that happened to
    inherit these variables (a shared CI env block, a compose file, a developer
    shell that ran the contract tier earlier) would quietly check the simulator
    against itself and pass forever while the real upstream drifted. That is the
    exact "locally correct, composite lies" shape this arc exists to remove, so it
    fails loudly instead.

    Not a general policy: the app is SUPPOSED to honor these. Only a caller whose
    job is to observe the real world calls this.

    Checks SEAM_NAMES, not DEFAULTS: the registry is only as complete as the
    caller's import graph, and it never contains the two predecessor overrides at
    all. See the comment on SEAM_NAMES.
    """
    set_here = sorted(name for name in SEAM_NAMES if os.getenv(name) is not None)
    if set_here:
        raise RuntimeError(
            f"{context} must observe the real upstreams, but these overrides are set: "
            f"{', '.join(set_here)}. Unset them, or run this outside the contract tier's "
            "environment."
        )
