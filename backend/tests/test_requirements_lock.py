"""The production lock is closed: it pins every package the roots in backend/requirements.txt
reach, and no other.

Railway installs backend/requirements-lock.txt and nothing else (the root requirements.txt
names only the lock), so a package the roots need that the lock does not pin is still
installed, unpinned, and every build takes whatever release of it is newest that day. An
install of a short lock succeeds, so nothing else in CI notices. PR #156 left the lock that
way: Dependabot raised fastapi to 0.165.0, which requires opentelemetry-api, and Dependabot
moves the pins a lock already has but never adds one that a bumped package newly requires.

The check walks the installed distributions' own metadata from the five roots, with each
marker evaluated for this interpreter and the extras in force, and compares the set it
reaches with the set the lock pins, and each pin's version with the one installed here. It
does not hold a pin against requirements.txt's floors or against PyPI's newest release: in CI
the environment is installed from the lock itself, so an old pin reads as the installed one.
Every expectation is a literal.
"""

import importlib.metadata
import re
from collections.abc import Callable, Mapping
from pathlib import Path

# packaging is the reference parser for requirement strings and environment markers (pip
# vendors it). It is importable here as pytest's own dependency: dev set, not the lock.
import pytest
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

_BACKEND = Path(__file__).resolve().parent.parent
_ROOTS_FILE = _BACKEND / "requirements.txt"
_LOCK_FILE = _BACKEND / "requirements-lock.txt"

# requirements-dev.txt adds these on top of the lock. They, and whatever only they require,
# are outside the lock by design: the lock is what production runs, and production runs no
# test tool. The walk never counts them because it starts from requirements.txt's roots,
# not from whatever happens to be installed in this environment.
_DEV_TOOLS = ("pytest", "ruff", "mypy")

_PIN = re.compile(r"([A-Za-z0-9][A-Za-z0-9._-]*)==(\S+)")


def read_roots(text: str) -> dict[str, frozenset[str]]:
    """requirements.txt's roots: each canonical name, with the extras it asks for.

    An -r or -c line is not a requirement and raises here, which is wanted: the walk would
    not follow it, so a root hidden behind one would go unchecked.
    """
    roots: dict[str, frozenset[str]] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        req = Requirement(line)
        roots[canonicalize_name(req.name)] = frozenset(canonicalize_name(e) for e in req.extras)
    return roots


def read_pins(text: str) -> dict[str, str]:
    """The lock's pins: each canonical name, with its version.

    Any line that is not a comment, a blank or `name==version` fails, as does a name pinned
    twice, so a pin cannot hide in a form this reader skips.
    """
    pins: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = _PIN.fullmatch(line)
        assert match, f"not a name==version pin: {line!r}"
        name = canonicalize_name(match[1])
        assert name not in pins, f"pinned twice: {name}"
        pins[name] = match[2]
    return pins


def closure(roots: Mapping[str, frozenset[str]], requires: Callable[[str], list[str]]) -> set[str]:
    """Every distribution reached from the roots, by canonical name.

    requires(name) gives a distribution's requirement strings (its Requires-Dist). One
    counts when it has no marker, or when its marker holds for this interpreter with no
    extra or with one of the extras in force for the distribution that names it. A
    distribution reached again with an extra it was not walked with is walked again, so an
    extra asked for on a second path still brings in what it adds.
    """
    walked: dict[str, frozenset[str]] = {}
    todo = list(roots.items())
    while todo:
        name, extras = todo.pop()
        before = walked.get(name)
        if before is not None and extras <= before:
            continue
        active = extras | (before or frozenset())
        walked[name] = active
        for line in requires(name):
            req = Requirement(line)
            if req.marker is None or any(
                req.marker.evaluate({"extra": extra}) for extra in ("", *sorted(active))
            ):
                wanted = frozenset(canonicalize_name(e) for e in req.extras)
                todo.append((canonicalize_name(req.name), wanted))
    return set(walked)


def installed_requires(name: str) -> list[str]:
    # A name the walk reaches that is not installed raises PackageNotFoundError, which names
    # it. Either the environment was not built from the lock, or the lock is short of a
    # package reached only through an extra in force: the lock names uvicorn without
    # [standard], so that extra's packages are installed by their own pins and by nothing else.
    return importlib.metadata.distribution(name).requires or []


def _roots() -> dict[str, frozenset[str]]:
    return read_roots(_ROOTS_FILE.read_text(encoding="utf-8"))


def _pins() -> dict[str, str]:
    return read_pins(_LOCK_FILE.read_text(encoding="utf-8"))


# The gate.


def test_requirements_txt_names_the_five_roots_with_uvicorns_standard_extra():
    assert _roots() == {
        "fastapi": frozenset(),
        "uvicorn": frozenset({"standard"}),
        "httpx": frozenset(),
        "python-dotenv": frozenset(),
        "gtfs-realtime-bindings": frozenset(),
    }


def test_the_lock_pins_25_packages():
    assert len(_pins()) == 25


def test_the_lock_pins_exactly_what_the_roots_install():
    reached = closure(_roots(), installed_requires)
    pinned = set(_pins())
    assert {
        "reached but not pinned": sorted(reached - pinned),
        "pinned but not reached": sorted(pinned - reached),
    } == {"reached but not pinned": [], "pinned but not reached": []}


def test_every_pin_is_the_version_installed_here():
    wrong = {
        name: {"pinned": version, "installed": importlib.metadata.version(name)}
        for name, version in _pins().items()
        if importlib.metadata.version(name) != version
    }
    assert wrong == {}


def test_the_dev_tools_and_what_only_they_require_stay_out_of_the_lock():
    reached = closure(_roots(), installed_requires)
    only_dev = closure({name: frozenset() for name in _DEV_TOOLS}, installed_requires) - reached
    # The three are installed here, so the walk above met none of them by its own rule,
    # not because they were absent.
    assert sorted(set(_DEV_TOOLS) - only_dev) == []
    assert sorted(only_dev & set(_pins())) == []


# The walk itself, on invented metadata.

_FAKE = {
    "app": ["web[speed]", "client"],
    "web": [
        "core",
        'fastloop; extra == "speed"',
        'reload; extra == "dev"',
        'winonly; sys_platform == "no-such-platform"',
        'oldonly; python_version < "3"',
    ],
    "client": ["Core_Lib"],
    "core": [],
    "core-lib": [],
    "fastloop": [],
}


def test_the_walk_follows_an_extra_in_force_and_no_other():
    assert sorted(closure({"app": frozenset()}, _FAKE.__getitem__)) == [
        "app",
        "client",
        "core",
        "core-lib",
        "fastloop",
        "web",
    ]


def test_the_walk_takes_a_roots_own_extra():
    assert sorted(closure({"web": frozenset({"speed"})}, _FAKE.__getitem__)) == [
        "core",
        "fastloop",
        "web",
    ]


def test_the_walk_takes_an_extra_asked_for_after_the_distribution_was_walked_without_it():
    # The roots are popped from the end, so web is walked first with no extra, and app's
    # web[speed] reaches it second.
    roots = {"app": frozenset(), "web": frozenset()}
    assert sorted(closure(roots, _FAKE.__getitem__)) == [
        "app",
        "client",
        "core",
        "core-lib",
        "fastloop",
        "web",
    ]


def test_a_marker_false_for_this_interpreter_is_not_followed():
    assert sorted(closure({"web": frozenset()}, _FAKE.__getitem__)) == ["core", "web"]


def test_the_readers_canonicalise_names():
    assert read_pins("# header\n\nTyping_Extensions==4.16.0\nPyYAML==6.0.4\n") == {
        "typing-extensions": "4.16.0",
        "pyyaml": "6.0.4",
    }
    assert read_roots("# floor\nUvicorn[Standard]>=0.55.0\n") == {
        "uvicorn": frozenset({"standard"})
    }


def test_read_pins_refuses_a_line_that_is_not_a_pin_and_a_name_pinned_twice():
    with pytest.raises(AssertionError, match="not a name==version pin: 'h11>=0.16.0'"):
        read_pins("h11>=0.16.0\n")
    with pytest.raises(AssertionError, match="pinned twice: h11"):
        read_pins("h11==0.16.0\nH11==0.16.0\n")


def test_read_roots_refuses_an_include_it_would_not_follow():
    with pytest.raises(InvalidRequirement):
        read_roots("-r requirements-lock.txt\n")
