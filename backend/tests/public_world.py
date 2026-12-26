"""One process holding the five public archives, for tests of their refresh (Release 2, Step 4b).

The archives and what is known of them are test_static_builders' (edition "one" is held and
"two" is what a publisher puts in its place); the publishers are publishers.py's, under the real
transfer; the app is a bare state, and the clock and the jitter are the test's.
"""

from __future__ import annotations

import asyncio
import io
import types
import zipfile
from dataclasses import replace

from publishers import World, publish
from test_static_builders import ARCHIVES, CACHES, TABLES, _build, _write, _zip

import public_archives
import static_generations
import static_refresh
import static_shared

NOW = 1_797_958_800.0  # 2026-12-22 17:00:00 UTC, noon in New York
WEDNESDAY = "Wed, 23 Dec 2026 12:20:29 GMT"
THURSDAY = "Thu, 24 Dec 2026 09:00:00 GMT"
REAL_CONDITIONAL_GET = static_shared.conditional_get
GROUPS = (
    "subway_static_status",
    "railroad_static_status",
    "path_static_status",
    "ferry_static_status",
)


class Clock:
    def __init__(self, now: float = NOW) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def body(archive: str, edition: str = "one", **replaced: str | None) -> bytes:
    """An edition's bytes, with any member replaced, or dropped by None."""
    tables = {**TABLES[archive](edition), **replaced}
    return _zip({name: text for name, text in tables.items() if text is not None})


def repacked(raw: bytes) -> bytes:
    """The same members in other bytes: one `content`, another `sha256`."""
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(raw)) as source, zipfile.ZipFile(out, "w") as target:
        for info in reversed(source.infolist()):
            target.writestr(zipfile.ZipInfo(info.filename), source.read(info), zipfile.ZIP_STORED)
    assert out.getvalue() != raw
    return out.getvalue()


class Process:
    """A bare app holding edition one of each archive, its worker, and its publishers."""

    def __init__(self, patch, tmp_path, *, jitter: float = 0.5, held=ARCHIVES) -> None:
        self.patch = patch
        patch.setattr(static_shared, "conditional_get", REAL_CONDITIONAL_GET)
        patch.setattr(static_shared, "_LAST_RESPONSE", {})
        self.publishers: World = publish(patch)
        self.clock = Clock()
        self.jitter = jitter
        self.memory = iter(range(1, 10_000))
        self.io = static_refresh.RefreshIO(
            clock=self.clock, rand=lambda: self.jitter, memory=self._read_memory, sleep=self._sleep
        )
        self.app = types.SimpleNamespace(
            state=types.SimpleNamespace(
                static={},
                rows_generations={},
                poll_wake=asyncio.Event(),
                njt_static_status="not-configured",
                **dict.fromkeys(GROUPS, "loading"),
            )
        )
        self.worker = static_refresh.RefreshWorker(self.app, self.io)
        self.app.state.static_refresh = self.worker
        self.built: list[str] = []
        self.slept: list[float] = []
        for archive in ARCHIVES:
            self._count_builds(archive)
        for archive in held:
            path = _write(CACHES[archive](), archive)
            generation = static_shared.with_validators(
                _build(archive, path, clock=self.clock),
                static_shared.Validators(f'"{archive}-one"', WEDNESDAY),
            )
            self.assign_cold(generation)
            self.publishers.serve(
                archive, path.read_bytes(), etag=f'"{archive}-one"', last_modified=WEDNESDAY
            )
        for group in GROUPS:
            setattr(self.app.state, group, "ready")
        self.app.state.poll_wake.clear()

    def _read_memory(self) -> dict:
        kb = next(self.memory)
        return {"vm_rss_kb": kb, "vm_hwm_kb": kb}

    async def _sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        await asyncio.sleep(0)

    def _count_builds(self, archive: str) -> None:
        entry = public_archives.PUBLIC[archive]

        def build(path, **more):
            self.built.append(archive)
            return entry.build(path, **more)

        self.patch.setitem(public_archives.PUBLIC, archive, replace(entry, build=build))

    def assign_cold(self, generation) -> None:
        promoted = static_generations.assign(self.app, generation, now=self.clock.now)
        self.worker.cold_start_assigned(*promoted, memory=None)

    def held(self, archive: str):
        return self.app.state.static.get(archive)

    def record(self, archive: str) -> static_refresh.ArchiveRefresh:
        return self.worker.public[archive]

    async def check(self, archive: str, trigger: str = "timer") -> str | None:
        return await asyncio.wait_for(self.worker.check_public(archive, trigger), 30)

    def carried(self, archive: str) -> list[tuple[str | None, str | None]]:
        """(If-None-Match, If-Modified-Since) of every request made for `archive`."""
        return [
            (asked.if_none_match, asked.if_modified_since)
            for asked in self.publishers.asked
            if asked.archive == archive
        ]
