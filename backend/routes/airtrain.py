"""AirTrain JFK endpoint: static geometry, stations, and scheduled headways."""

from __future__ import annotations

from fastapi import APIRouter, Request, Response

from cache import serve_stamped_static
from models import AirTrainData

# The archive name AirTrain's stamp is filed under ("Open at the build" item 18).
AIRTRAIN = "airtrain"

router = APIRouter()


@router.get("/api/airtrain", response_model=AirTrainData)
async def get_airtrain(request: Request, response: Response) -> Response | dict:
    """AirTrain JFK static geometry, stations, and SCHEDULED headways.

    Static-only: AirTrain JFK has no realtime feed, so this endpoint never carries
    live positions or countdowns; the headways are scheduled reference bands (see
    the _provenance block in data/airtrain_jfk.json). Loaded once at startup from a
    committed fixture, so it is always ready while the server is up (no warming
    503).

    STAMPED (Release 2, Step 3; the design's 4.4): its stamp is the first 16 hexadecimal
    digits of the sha256 of the file's bytes as the process read them at startup, which
    change only with a deploy, since the file is in the repository. The bare URL is served
    no-cache with an ETag, so a reload after a deploy that changed the file revalidates; the
    stamped URL (?g=) keeps public, max-age=3600. No live envelope names AirTrain, which has
    no realtime feed, so nothing tells an open page about a new stamp: its part is the header,
    the validator and the `g` answer, and no more.
    """
    payload = request.app.state.airtrain
    read = getattr(request.app.state, "airtrain_read", None)
    # The digest of the bytes THIS payload was parsed from, and none for a payload that was not
    # read from the file (a test's), which is then served unstamped (cache.py's fault path).
    digest = read[1] if read is not None and read[0] is payload else None
    return serve_stamped_static(
        request,
        response,
        endpoint="/api/airtrain",
        source=payload,
        digests=((AIRTRAIN, digest),),
        content=lambda: payload,
    )
