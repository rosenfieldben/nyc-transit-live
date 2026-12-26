"""The five archives' publishers, for tests of what the app asks them and what it makes of the
answer (Release 2, Step 4b).

THE ONE SEAM IS httpx's TRANSPORT, as in the pin (test_static_answers_pin.py): the client, its
redirects and its headers are the real ones, and no socket opens. A url no publisher here
answers is an AssertionError, so a test can never reach a real one.

  publish(patch)                  the five at their own urls, answering nothing yet
  world.serve(archive, body, ...) what that archive's url answers from now on
  world.asked                     every request, in order, with the conditional headers it carried
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

import httpx

import ferry_static
import path_static
import railroad_static
import static_data

URLS: dict[str, Callable[[], str]] = {
    "subway": lambda: static_data.SUBWAY_GTFS_URL,
    "railroad_LIRR": lambda: railroad_static.RAILROAD_STATIC_URLS["LIRR"],
    "railroad_MNR": lambda: railroad_static.RAILROAD_STATIC_URLS["MNR"],
    "path": lambda: path_static.PATH_STATIC_URL,
    "ferry": lambda: ferry_static.FERRY_STATIC_URL,
}


@dataclass
class Asked:
    """One GET as it left the client: which archive, and the validators it carried."""

    archive: str
    if_none_match: str | None
    if_modified_since: str | None


@dataclass
class Publication:
    body: bytes = b""
    etag: str | None = None
    last_modified: str | None = None
    status: int = 200
    # Whether a request carrying this publication's own validator is answered 304. A
    # publisher that ignores conditional requests answers the whole body.
    conditional: bool = True
    fault: Exception | None = None
    before: Callable | None = None  # awaited before the answer, to hold a transfer


@dataclass
class World:
    serving: dict[str, Publication] = field(default_factory=dict)
    asked: list[Asked] = field(default_factory=list)
    bodies_read: int = 0

    def serve(self, archive: str, body: bytes = b"", **known) -> None:
        self.serving[archive] = Publication(body, **known)

    async def answer(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        archive = next((name for name, at in URLS.items() if at() == url), None)
        if archive is None or archive not in self.serving:
            raise AssertionError(f"no publisher here answers {url}")
        found = self.serving[archive]
        asked = Asked(
            archive,
            request.headers.get("if-none-match"),
            request.headers.get("if-modified-since"),
        )
        self.asked.append(asked)
        if found.before is not None:
            await found.before()
        if found.fault is not None:
            raise found.fault
        validators = {"etag": found.etag, "last-modified": found.last_modified}
        headers = {name: value for name, value in validators.items() if value is not None}
        if found.conditional and found.status == 200 and _matches(asked, found):
            return httpx.Response(304, headers=headers, request=request)
        return httpx.Response(
            found.status, headers=headers, stream=_Body(self, found.body), request=request
        )


class _Body(httpx.AsyncByteStream):
    """A body that says when it is read, so a test can see that one was not."""

    def __init__(self, world: World, body: bytes) -> None:
        self._world, self._body = world, body

    async def __aiter__(self):
        self._world.bodies_read += 1
        yield self._body


def _matches(asked: Asked, found: Publication) -> bool:
    """RFC 9110's rule as these publishers keep it (the design's 2.2): the tag, compared
    weakly, where one is carried, and otherwise the date."""

    def opaque(tag: str) -> str:
        return tag.removeprefix("W/")

    if asked.if_none_match is not None:
        return found.etag is not None and opaque(asked.if_none_match) == opaque(found.etag)
    return asked.if_modified_since is not None and asked.if_modified_since == found.last_modified


def publish(patch) -> World:
    world = World()

    async def handle_async_request(_transport, request: httpx.Request) -> httpx.Response:
        return await world.answer(request)

    patch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", handle_async_request)
    return world
