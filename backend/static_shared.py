"""One staged-download pipeline for every GTFS static archive (C5).

THE BUG THIS EXISTS FOR: every static downloader renamed its finished download
over the cached archive BEFORE anything parsed it. So one bad upstream
publication (a truncated zip, an HTML error page saved as .zip, a stops.txt with
headers and no rows) destroyed the last-known-good file, and the
invalidate-on-empty recovery then re-downloaded the same bad publication in a
loop with nothing good left to fall back on. The archive could destroy its own
fallback.

The order is now stage, validate, promote: download to a stage file beside the
cache, validate the STAGED bytes with that loader's own gates, and only then
rename over the cache. A failed validation deletes the stage and leaves the cache
byte-untouched and still serving.

WHAT THIS MODULE DOES NOT DECIDE. It never guesses what a loader needs from an
archive; the loader passes a validator and that validator says. Counts inside
expected ranges are the contract monitor's job (it watches the upstream from the
other side); the question here is only "can I serve from this at all".

THE THREE TRANSFER LAYERS, all preserved, none flattened:
  1. R2's whole-ATTEMPT deadline (warmups.STATIC_ATTEMPT_DEADLINE_S) still wraps
     the entire load, download and parses together, outside this module.
  2. 13a's whole-TRANSFER deadline is `deadline_s` below, bounding the download
     alone, because httpx's own timeout is per socket read and does not bound a
     response that trickles.
  3. 14a's https-with-redirects handling lives in the default transfer, where the
     ferry's 302 makes following load-bearing rather than tidy.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import logging
import os
import tempfile
import time
import zipfile
import zlib
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping, Set
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import IO, TYPE_CHECKING, NamedTuple, TypeVar

import httpx

if TYPE_CHECKING:
    from _typeshed import DataclassInstance

logger = logging.getLogger(__name__)

# Parser return type, so parse_member below stays transparent to a type checker
# (the PATH stops parser returns a tuple its validator indexes into).
_Parsed = TypeVar("_Parsed")


class StaticValidationError(Exception):
    """A staged or cached archive cannot be served from.

    Carries a SHAPE-NAMING message ("stops.txt yielded no usable stops", "missing
    required member(s): trips.txt"), not a stack of parser detail: the message is
    published on /api/status, and it is written here rather than derived from an
    upstream string, so it is safe to serve as-is.

    `member` names the one archive member the failure is about, where it is about one
    (require_members and require_parsed set it), so staged_fetch can publish a
    degraded member under its own name rather than parse it back out of the message.
    """

    def __init__(self, message: str, *, member: str | None = None) -> None:
        super().__init__(message)
        self.member = member


def require_decoration(zf: zipfile.ZipFile, member: str) -> None:
    """The decorative member must be present: its absence is a failure of the member's
    gate like an unreadable one, named by member, which the two-mode rule degrades on a
    cold start and refuses over a cache that draws.

    THE SUBWAY'S BEHAVIOUR, FOR EVERY LOADER (the operator's ruling on
    claude/static-rule-siblings, 2026-10-16). D3 had made absence degraded in both modes
    for the railroad's stop_times.txt and NJ Transit's shapes.txt, on the ground that
    both loaders serve a publication without the member; the rule is now that a
    publication is promotable when nothing is lost, and one without the member over a
    cache whose member draws loses the layer as surely as a damaged one. Over a cache
    that is itself without it, nothing is lost, and it is promoted."""
    if member not in set(zf.namelist()):
        raise StaticValidationError(f"{member} is absent from the publication", member=member)


# ---------------------------------------------------------------------------
# Validator helpers. Loaders compose these; the pipeline never calls them itself.
# ---------------------------------------------------------------------------


def require_members(zf: zipfile.ZipFile, required: Iterable[str]) -> None:
    """Every named member must be present, or the archive cannot be served from.

    Presence only, and so the FIRST gate, never the whole one. An absent member is a
    broken publication, and rejecting it keeps the last-known-good archive serving
    instead of promoting a quietly diminished map. Whether a present member can be
    READ is require_parsed's question, asked with the loader's own parser, and a
    member that passes here and is parsed by nothing can still fail the load: that is
    how an undecodable trips.txt was promoted over a working subway cache while this
    said it was there (audit 2026-10-12, A02). The subway's validator now parses every
    member it names here; which members another loader parses, and why, is stated at
    its own validator.

    Call this BEFORE any require_parsed, so an archive missing a member reports
    the missing member rather than whatever the parser makes of nothing.
    """
    present = set(zf.namelist())
    missing = [name for name in required if name not in present]
    if missing:
        raise StaticValidationError(
            f"missing required member(s): {', '.join(sorted(missing))}",
            member=missing[0] if len(missing) == 1 else None,
        )


def parse_member(
    zf: zipfile.ZipFile, member: str, parse: Callable[[IO[bytes]], _Parsed]
) -> _Parsed:
    """Open `member` and run a stream-taking parser over it, closing the member.

    Most of the loaders' parsers take the open binary stream ZipFile.open yields
    (so tests can feed them io.BytesIO fixtures) and leave closing to the caller.
    Validators call them on archives they do not otherwise open, so the close has
    to happen somewhere; here it happens once.
    """
    with zf.open(member) as raw:
        return parse(raw)


_OTHER_READ_ERRORS: tuple[type[BaseException], ...] = (OSError, NotImplementedError, RuntimeError)
try:
    import lzma

    _OTHER_READ_ERRORS += (lzma.LZMAError,)
except ImportError:  # a build without liblzma, where zipfile cannot read such a member
    pass


# THE RESIDUAL ARM'S CLASSES, ONE TUPLE FOR ALL FIVE LOADERS (claude/static-rule-siblings,
# D1). Each loader wraps its reads of the CACHED archive in an arm that discards the cache
# on one of these and fails the attempt, so the next attempt downloads instead of failing
# on the same bytes. Reaching the arm means the cached check and the
# load disagree about what is readable. Discarding is right in exactly that case: the file
# IS the cache, nothing better sits behind it, and keeping it wedges every retry.
#
# THE ARCHIVE'S ERRORS ONLY, as the operator ruled on claude/a02-publication-validation:
# the bytes do not decode, are not CSV, do not inflate (zlib.error, which the ferry's, the
# PATH's and the railroad's own tuples lacked, so a damaged DEFLATE stream wedged them for
# a month and, in the railroad, escaped _load_one and took both systems down through its
# gather), are truncated (EOFError), fail a CRC (BadZipFile) or lack a member (KeyError).
# OSError is not one: running out of file descriptors or a failing disk says nothing about
# the archive, so such an error fails the attempt with the cache kept, and the warmup's
# next rung reads it again. Five loaders kept five copies of this list and they drifted
# apart (four of them in three different shapes); one tuple is what keeps them equal.
#
# NOT QUITE EVERY ARCHIVE ERROR, and why that no longer wedges anything: a member
# compressed with bzip2 whose stream is damaged raises a plain OSError, one with lzma
# raises LZMAError, and a bit-rotted central-directory offset raises OSError(EINVAL) on
# every member read, errno and all, so no test on the class or the errno tells them from
# the environment. They are caught one step earlier instead. Every loader's cached check
# runs its PUBLICATION gate (D2 on the same branch), which reads every member the load
# requires through read_or_refuse and under validate_archive's broad catch, so such a
# cache is refused at the check, named by member, treated as absent and re-downloaded;
# it never reaches a load. What reaches this arm is a cache that changed after its check.
UNREADABLE_AT_LOAD: tuple[type[BaseException], ...] = (
    UnicodeDecodeError,
    csv.Error,
    zipfile.BadZipFile,
    zlib.error,
    KeyError,
    EOFError,
)

# WHAT READING ONE MEMBER IS KNOWN TO RAISE, the classes read_or_refuse names with the
# reader's words: the archive's own (above) and the rest (_OTHER_READ_ERRORS: bzip2's
# plain OSError, LZMAError, a method this build lacks, an encrypted member, EINVAL, and
# the environment's OSError). NOT EVERYTHING: a zip64 header offset past 2**63 makes the
# member's seek raise ValueError (OverflowError on BytesIO), found by the review of
# claude/static-rule-siblings. read_or_refuse names whatever else a read raises by
# type, and the DECORATIVE members' reads at load (the railroad's stop_times.txt, NJ
# Transit's shapes.txt) degrade on any Exception, because the gate that promoted the
# member with it degraded (validate_archive) catches any Exception too.
UNREADABLE_MEMBER: tuple[type[BaseException], ...] = UNREADABLE_AT_LOAD + _OTHER_READ_ERRORS


def read_or_refuse(parse: Callable[[], _Parsed], member: str) -> _Parsed:
    """Run `parse`, a read of `member`, and return what it yields; whatever reading the
    member raises becomes a StaticValidationError that NAMES it.

    require_parsed is this plus a floor, and a gate that needs the parsed value rather
    than a floor (NJ Transit's service calendar) calls this directly, so every member a
    gate reads is refused under its own name with the same classes, never as "archive".

    THE MESSAGE CARRIES THE READER'S OWN WORDS (A02, D7), because it is what an operator
    reads on /api/status as last_download_error. The decode and CSV errors say what
    ("'utf-8' codec can't decode byte 0xff"), and a damaged deflate stream or a CRC
    mismatch inside the member says which member, which the archive-level catch in
    validate_archive cannot. Not where: a decode error's "position" counts from the start
    of the chunk the text reader was decoding, not from the start of the member, so in a
    large member it does not locate the byte, and a csv.Error carries no line at all. All
    of it is library text about the archive's bytes, never about our filesystem, so it is
    safe to publish (describe_failure's rule).
    """
    try:
        return parse()
    except KeyError as exc:
        raise StaticValidationError(f"missing required member(s): {member}", member=member) from exc
    except (UnicodeDecodeError, csv.Error) as exc:
        raise StaticValidationError(
            f"{member} is not readable as CSV ({exc})", member=member
        ) from exc
    except (zlib.error, zipfile.BadZipFile, EOFError) as exc:
        raise StaticValidationError(
            f"{member} is not readable ({type(exc).__name__}: {exc})", member=member
        ) from exc
    except _OTHER_READ_ERRORS as exc:
        # THE REST OF WHAT READING A MEMBER CAN RAISE, named by member so a degraded
        # member is keyed by its name and not as "archive" (the A02 branch's review, F4):
        # a bz2 stream the decompressor refuses (a plain OSError with no errno), an
        # lzma one (LZMAError), a compression method this build lacks, an encrypted
        # member, a bit-rotted central-directory offset (OSError(EINVAL) on every member
        # read), and the environment (an OSError with an errno). The TYPE only, as
        # validate_archive's broad catch does, because an OSError's text can carry a
        # path of ours and this message is published.
        raise StaticValidationError(
            f"{member} is not readable ({type(exc).__name__})", member=member
        ) from exc
    except Exception as exc:
        # ANYTHING ELSE, by type and under the member's name, so the refusal or the
        # degraded member says which member rather than "archive": validate_archive would
        # refuse it anyway (its catch is broad on purpose), only without the name. A zip64
        # header offset past 2**63 is one such class (ValueError on the seek).
        raise StaticValidationError(
            f"{member} is not readable ({type(exc).__name__})", member=member
        ) from exc


def read_as_loaded(parse: Callable[[], _Parsed], member: str) -> _Parsed:
    """read_or_refuse's twin for the LOAD: the same call shape, and the parser's own
    errors let through, so the residual arm sees the classes it names.

    A loader whose gate runs its whole parse (_parse_open) takes one of the two as its
    `read`: the load passes this one, the gate passes read_or_refuse. So the gate and
    the load run ONE sequence of reads through the loader's own parsers, and a failure
    at the gate is refused under the member's own name rather than as "unreadable
    archive (UnicodeDecodeError)", which named no member and was what the ferry's, the
    PATH's and the railroad's gates said before claude/static-rule-siblings (D2)."""
    del member  # the load's errors name nothing; the arm logs the exception itself
    return parse()


def require_parsed(parse: Callable[[], object], member: str, what: str) -> None:
    """The member must parse, THROUGH THE LOADER'S OWN PARSER, to something usable.

    THIS IS THE GATE FOR THIRD-AUDIT FINDING 4 when a loader points it at stops.
    A stops.txt with headers and no rows parses cleanly to an empty table, and the
    subway loader promoted that to "ready" forever: every station vanished from
    the map and nothing retried, because structurally the archive was fine. PATH,
    ferry and the railroad each grew their own nonempty check over 13a, 14a and
    R3; the oldest loader never inherited it, and this is where all four now get
    it.

    Running the LOADER'S parser rather than a generic has-a-data-row check is what
    makes the gate exact. The predicate becomes identical to the one the load
    itself applies, so "the validator passed" implies "the load will produce
    something", and the R3-era recovery arms (parse, notice the emptiness,
    invalidate, re-download) have nothing left to catch: an archive that would
    parse to nothing never gets promoted, and a cached one that does is rejected
    by cached_archive_is_valid before it is parsed. A generic row check would
    leave a gap exactly the width of "has rows, none of them usable", and a
    fresh-by-mtime archive sitting in that gap is the wedge R3 was written for.

    The double parse is cheap for the small tables. It is not cheap for stop_times.txt,
    which four loaders' gates parse now that the gate is also the cached check
    (claude/static-rule-siblings, D2): the subway's since A02, PATH's, the ferry's and NJ
    Transit's since D2. The railroad's publication gate leaves it out: since D3 the member
    is decorative there, parsed by validate_railroad_stop_times at a download and at the
    cached check of a usable cache (cached_archive_draws). What each costs is measured
    per loader in the 2026-10-12 ledger.

    A read that fails is refused through read_or_refuse, by member and in the reader's
    own words.
    """
    if not read_or_refuse(parse, member):
        raise StaticValidationError(f"{member} yielded no usable {what}", member=member)


def validate_archive(path: Path | IO[bytes], validate: Callable[[zipfile.ZipFile], None]) -> None:
    """Open `path` as a zip and run the loader's validator over it. A stream of bytes in
    memory is taken too (njt_static.decorative_failure), under the same one failure type.

    THE ONE FAILURE TYPE AT THIS BOUNDARY. Anything that goes wrong while reading
    an archive means the archive is unreadable, so everything below
    StaticValidationError is converted into one.

    The broad `except Exception` is deliberate, and it is the fix for a real wedge
    rather than defensive habit. An enumerated catch list looked complete twice and
    was wrong twice: it started with BadZipFile alone, gained NotImplementedError
    (a member compressed with a method this build cannot decompress), and still let
    zlib.error through, which is what a zip with an intact central directory and a
    damaged deflate stream raises on read. That mattered far more than a missing
    error message, because cached_archive_is_valid catches only StaticValidationError
    and OSError, and the loaders call it BEFORE they decide to download: an escaping
    exception meant no download was ever attempted, so the corrupt cache blocked its
    own repair forever. The set of ways a zip library can fail to read bytes is not
    something to enumerate, so it is not enumerated.

    The cost of being broad is that a genuine bug inside a validator (a TypeError,
    say) reads as a bad archive rather than crashing. The type name goes into the
    message and the original is chained, which is what makes that case diagnosable
    from /api/status alone.
    """
    try:
        with zipfile.ZipFile(path) as zf:
            validate(zf)
    except StaticValidationError:
        raise  # already the shape-naming failure the validators raise
    except zipfile.BadZipFile as exc:
        # Named separately only because its message is the most useful one here
        # ("File is not a zip file", "Bad CRC-32 for file 'stops.txt'") and is
        # library text about the archive, never about our filesystem.
        raise StaticValidationError(f"not a readable zip archive ({exc})") from exc
    except Exception as exc:
        raise StaticValidationError(f"unreadable archive ({type(exc).__name__})") from exc


def archive_content_digest(raw: bytes) -> str | None:
    """The archive's `content` digest: the SHA-256, in hex, of every member's name, CRC-32
    and uncompressed size as its central directory records them; None when zipfile cannot
    open the bytes.

    WHY IT STANDS BESIDE sha256. Two zips of the same members differ byte for byte when
    they are written in another order, at another compression level or at another time,
    so a sha256 that moved does not say the publication did. This is equal across all of
    those, and moves when any member's bytes do, through its CRC-32 or its size. Whether
    NJ Transit's two downloads of one publication are byte-identical is what the first
    runs of this line measure (Q17); until then a refresh compares by this (3.1).

    THE RECIPE, recorded in the design's 3.1, and written to move into static_shared
    unchanged at Step 1:
      - every entry of the central directory, directories and repeated names included;
      - for each, its name, its CRC-32 as 8 lowercase hex digits and its uncompressed size
        as an integer. Uncompressed, because the compressed size moves with the compression
        level;
      - the triples sorted as tuples;
      - the sorted list written as JSON, each triple a list of the name and the CRC-32 as
        strings and the size as a number, ASCII only and with no spaces, and that text
        hashed whole: [["a.txt","3610a686",5],["b.txt","8cdc1683",1]].
    JSON BECAUSE A NAME IS THE PUBLISHER'S TEXT and can hold any character. A listing of
    name, tab, CRC, tab, size, newline (the recipe until Claude's pass at 2339e1e, the
    adversarial round's F11) let one member named "stops.txt<TAB>00000000<TAB>0<LF>trips.txt"
    write the same text as two members, "stops.txt" and "trips.txt"; JSON quotes every name
    and escapes every character in it that could end one, so two different lists never
    write the same text. ASCII only, so the bytes hashed are one encoding's whatever the
    names hold.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            entries = zf.infolist()
    except Exception:  # noqa: BLE001 - whatever opening raises, zipfile cannot open these bytes
        # BROAD ON PURPOSE, and safe to be: the bytes are in memory, so no descriptor or disk
        # is involved, and every error opening them is about the bytes.
        return None
    triples = sorted((info.filename, f"{info.CRC:08x}", info.file_size) for info in entries)
    text = json.dumps([list(t) for t in triples], ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


# How many hexadecimal digits of a digest name a generation to the page (Release 2, Step 3;
# the design's "Open at the build", item 17).
STAMP_DIGITS = 16
_HEX_DIGITS = frozenset("0123456789abcdef")


def stamp(digest: str) -> str:
    """The page's stamp for a digest: its first 16 hexadecimal digits, lowercase (Release 2,
    Step 3; the design's 3.7 and 4.4, "Open at the build" item 17).

    THE ONE PLACE A DIGEST IS SLICED. A generation's stamp is stamp(identity.content);
    AirTrain's is the stamp of the sha256 of data/airtrain_jfk.json's bytes as the process
    read them at startup; an ETag's body half is the stamp of the sha256 of the body bytes as
    sent before compression. Nothing else takes a prefix of a digest, so the stamp a static
    endpoint's header names, the `g` its stamped URL carries and the `static_generations` an
    envelope names are one length and one case of one digest.

    Raises ValueError for anything that does not begin with 16 hexadecimal digits, None
    included: a generation whose `content` could not be read has no stamp, and the caller's
    fault path (item 30) answers as today's failed arm would rather than inventing one."""
    if not isinstance(digest, str) or len(digest) < STAMP_DIGITS:
        raise ValueError("a stamp needs a digest of at least 16 hexadecimal digits")
    head = digest[:STAMP_DIGITS].lower()
    if not _HEX_DIGITS.issuperset(head):
        raise ValueError("a stamp is made of hexadecimal digits only")
    return head


# The zip format's end-of-central-directory record: a four-byte signature, 22 bytes in
# all, followed by the archive comment it declares. How far back from the last byte
# zipfile searches for it is the running interpreter's, and is no constant here
# (archive_trailing_bytes).
_EOCD_SIGNATURE = b"PK\x05\x06"
_EOCD_SIZE = 22


def archive_trailing_bytes(raw: bytes) -> int | None:
    """How many bytes follow the archive's end, 0 for none; None exactly when zipfile, on
    the interpreter running this, cannot open the bytes.

    THE END IS WHERE zipfile FINDS IT, asked of zipfile itself. Its end record is the last
    end-record signature in the bytes: zipfile takes either the last 22 bytes, when they
    are a record that declares no comment, or the last signature in a window that reaches
    the final byte. The archive ends after that record and the comment zipfile read with
    it (ZipFile.comment), which a comment declared longer than what follows cuts short.
    Clamped at 0 for a signature inside a record zipfile took from the last 22 bytes.

    NO WINDOW OF OUR OWN. How far back zipfile searches differs between patch releases of
    one minor version: on 3.12.3 the final (1 << 16) + 22 = 65,558 bytes, so an archive
    followed by 65,536 bytes opens there, and on 3.12.13 and 3.14.3 the final 65,557, so
    it does not (Claude's pass at 2339e1e; the design's "Open at the build", item 12). A
    window written here would disagree with the zipfile beside it on one of them, and the
    line would print a content beside trailing=unreadable. Opening the bytes keeps the
    two in step: both are None or neither is.

    WHY IT IS PRINTED. A complete archive with bytes after it opens, and the app promotes
    it today: 2.7's case T4 is the archive followed by NJ Transit's 33-byte invalid-token
    JSON. The design's Q13 has a refresh refuse one, and nobody has measured whether the
    real API archive ever carries any."""
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            comment = len(zf.comment)
    except Exception:  # noqa: BLE001 - as archive_content_digest: the bytes are in memory
        return None
    # zipfile found an end record, so a signature is there to find.
    at = raw.rfind(_EOCD_SIGNATURE)
    return max(len(raw) - (at + _EOCD_SIZE + comment), 0)


def archive_leading_bytes(raw: bytes) -> int | None:
    """Where the archive's first member starts in the bytes as received, 0 when nothing is
    in front of it; None exactly when zipfile, on the interpreter running this, cannot open
    the bytes.

    HOW IT IS READ (the design's "Open at the build", item 13). zipfile reads each member's
    local-header offset from the central directory and adds to it the count of bytes it
    finds in front of the archive: the end record's position less the directory's size and
    its recorded offset (its `concat`). So the smallest ZipInfo.header_offset is where the
    first member starts in these bytes, whether the bytes in front were prepended to an
    archive written alone or the directory's offsets were written to count them. An archive
    with no member has no first member, and reads 0.
    """
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            offsets = [info.header_offset for info in zf.infolist()]
    except Exception:  # noqa: BLE001 - as archive_content_digest: the bytes are in memory
        return None
    return min(offsets, default=0)


def archive_repeated_names(raw: bytes) -> list[str] | None:
    """The member names the central directory gives more than once, sorted, [] for none;
    None exactly when zipfile cannot open the bytes.

    FROM infolist(), NOT namelist()'s lookup. zipfile keeps every entry of the central
    directory in infolist(), and its lookup by name (getinfo, open) keeps the LAST entry of
    a name, so two archives that list the same name twice in another order read different
    bytes under that name while the content digest, which takes every entry, is equal (Step
    0's second review, F3; the design's "Open at the build", item 14).
    """
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = [info.filename for info in zf.infolist()]
    except Exception:  # noqa: BLE001 - as archive_content_digest: the bytes are in memory
        return None
    seen: set[str] = set()
    repeated: set[str] = set()
    for name in names:
        (repeated if name in seen else seen).add(name)
    return sorted(repeated)


# The three refusals a refresh makes on the bytes and a cold start does not (the design's
# Q13, and "Open at the build" items 13 and 14), as /api/status words them. A cold start
# promotes all three as today: refusing there would serve no schedule at all, where a
# refresh keeps the generation it holds.
TRAILING_BYTES_REFUSAL = "bytes after the archive's end"
LEADING_BYTES_REFUSAL = "bytes before the archive's start"
REPEATED_NAME_REFUSAL = "a member name appears twice"


def refuse_in_a_refresh(raw: bytes) -> None:
    """Raise StaticValidationError when a refresh must refuse these bytes on their framing
    alone: bytes after the archive's end (Q13), bytes before its start (item 13), or a
    member named twice (item 14).

    CALLED ONLY WHERE zipfile OPENS THE BYTES, after `unchanged` is ruled out and beside the
    cold start's gates. Bytes it cannot open have no `content` and are refused by the
    always-gate as "not a readable zip archive" (validate_archive), which is the one refusal
    that leaves a hold in force (the design's item 5); every refusal here knows its content.
    Each reader below answers None only for bytes zipfile cannot open, so a None here is
    one of those and is left to the gate.
    """
    trailing = archive_trailing_bytes(raw)
    if trailing:
        raise StaticValidationError(TRAILING_BYTES_REFUSAL)
    leading = archive_leading_bytes(raw)
    if leading:
        raise StaticValidationError(LEADING_BYTES_REFUSAL)
    if archive_repeated_names(raw):
        raise StaticValidationError(REPEATED_NAME_REFUSAL)


@dataclass(frozen=True)
class ArchiveIdentity:
    """Which publication a generation was built from (the design's 3.1): what /api/status
    publishes as static_archives.<archive>.generation, and what a refresh compares by.

    `content` IS THE COMPARISON, not `sha256` (archive_content_digest says why). `etag` and
    `last_modified` are the validators of the RESPONSE THESE BYTES CAME IN, as the publisher
    sent them (`arrived`, `with_validators`), None where it sent none and where the bytes came
    from a cache file, which keeps none: NJ Transit's getGTFS sent neither on Step 0's run
    496, and its download path keeps no headers.
    `service_from` and `service_through` are read for identity, not as gates; for NJ
    Transit `service_through` is the gate's own service_span, so the valid-through date the
    operator reads and the one the gate judged cannot differ. `trailing_bytes` is what a
    cold start promoted after the archive's end (a refresh refuses any, Q13).
    `promoted_at` is None until the generation is assigned, and then the wall-clock instant
    of that assignment (dataclasses.replace at the one statement that assigns it).
    """

    archive: str
    sha256: str
    content: str | None
    size: int
    etag: str | None
    last_modified: str | None
    feed_version: str | None
    service_from: str | None
    service_through: str | None
    degraded_members: dict[str, str]
    trailing_bytes: int
    built_at: float
    promoted_at: float | None = None
    # The bus index's per-borough identities (Step 4d); None for every archive until then.
    boroughs: dict[str, ArchiveIdentity | None] | None = None
    # NOT PUBLISHED, and about the start rather than the publication: whether these bytes are
    # those of a cache file no download of this process wrote, so that the archive's first
    # check is due at once (Q10; "Open at the build", item 65). False where nothing says so.
    from_cache: bool = False

    def published(self) -> dict:
        """The identity as /api/status serves it (models.ArchiveIdentityStatus)."""
        return {
            "archive": self.archive,
            "sha256": self.sha256,
            "content": self.content,
            "size": self.size,
            "etag": self.etag,
            "last_modified": self.last_modified,
            "feed_version": self.feed_version,
            "service_from": self.service_from,
            "service_through": self.service_through,
            "degraded_members": dict(self.degraded_members),
            "trailing_bytes": self.trailing_bytes,
            "built_at": self.built_at,
            "promoted_at": self.promoted_at,
            "boroughs": None,
        }


def archive_identity(
    archive: str,
    raw: bytes,
    *,
    built_at: float,
    degraded_members: dict[str, str] | None = None,
    feed_version: str | None = None,
    service_from: str | None = None,
    service_through: str | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
) -> ArchiveIdentity:
    """The identity of `raw`, the bytes as received. Pure: hashes and reads in memory."""
    trailing = archive_trailing_bytes(raw)
    return ArchiveIdentity(
        archive=archive,
        sha256=hashlib.sha256(raw).hexdigest(),
        content=archive_content_digest(raw),
        size=len(raw),
        etag=etag,
        last_modified=last_modified,
        feed_version=feed_version,
        service_from=service_from,
        service_through=service_through,
        degraded_members=dict(degraded_members or {}),
        trailing_bytes=trailing or 0,
        built_at=built_at,
    )


# ---------------------------------------------------------------------------
# A response's validators (Release 2, Step 4b; the design's 3.2, "Open at the build" item 61)
# ---------------------------------------------------------------------------


class Validators(NamedTuple):
    """One response's `ETag` and `Last-Modified`, the text the publisher sent, None for each
    it sent none of. A weak tag stays weak.

    TO BE SENT BACK, AND NOTHING ELSE. No code compares one validator's text with another's,
    and none reads one as the archive's identity or as proof of a change: the ferry's host has
    printed two texts for one archive's bytes (6.3's "Owed to Step 4"). A 304 is the
    publisher's own word that nothing changed; for a 200 only `content` and `sha256` say."""

    etag: str | None = None
    last_modified: str | None = None

    def headers(self) -> dict[str, str]:
        """The conditional headers of a request that carries these, each only where held.

        A validator outside ASCII is not sent: httpx refuses to encode one, so carrying it
        would end every later check as a failure, where a request without it costs a body."""
        carried = {"If-None-Match": self.etag, "If-Modified-Since": self.last_modified}
        return {name: held for name, held in carried.items() if held and held.isascii()}


NO_VALIDATORS = Validators()


def validators_of(headers: Mapping[str, str]) -> Validators:
    """The validators a response carries; an empty header is one it did not send."""
    return Validators(headers.get("etag") or None, headers.get("last-modified") or None)


# ---------------------------------------------------------------------------
# Building a generation (Release 2, Step 4a; the design's 3.1)
# ---------------------------------------------------------------------------

_Generation = TypeVar("_Generation", bound="DataclassInstance")


# archive -> (sha256, validators) of the last response staged_fetch promoted in this process.
# Beside _ARCHIVE_STATUS and not in it: what is there is served, and this is for `arrived`.
_LAST_RESPONSE: dict[str, tuple[str, Validators]] = {}


def with_validators(generation: _Generation, validators: Validators) -> _Generation:
    """`generation`, its identity naming the validators of the response its bytes came in."""
    identity: ArchiveIdentity = generation.identity  # type: ignore[attr-defined]
    named = replace(identity, etag=validators.etag, last_modified=validators.last_modified)
    return replace(generation, identity=named)  # type: ignore[call-arg]


def arrived(generation: _Generation) -> _Generation:
    """A cold start's generation, its identity saying which response its bytes came in ("Open
    at the build", items 61 and 65): the one this process downloaded, whose validators it
    names, or none, the bytes a cache file's from before this process (from_cache).

    MATCHED BY THE BYTES' sha256, never by the order things happened in. The build reads a
    path, and what is on it can be this attempt's download, an earlier attempt's whose build
    failed, or a file the process found there; only the bytes say which."""
    identity: ArchiveIdentity = generation.identity  # type: ignore[attr-defined]
    sha256, validators = _LAST_RESPONSE.get(identity.archive, (None, NO_VALIDATORS))
    if sha256 == identity.sha256:
        return with_validators(generation, validators)
    return replace(generation, identity=replace(identity, from_cache=True))  # type: ignore[call-arg]


class GenerationBuildError(Exception):
    """A table could not be DERIVED from an archive that read well.

    Raised in place of whatever the derivation raised. A KeyError is one of the classes
    every loader reads as "the archive is unreadable" (UNREADABLE_AT_LOAD): it discards the
    cached file, and the railroads' then serves the other system and never retries this one.
    A derivation that fails says neither. The attempt fails whole, nothing is assigned, the
    file is kept, and the warmup's rungs retry it. And the railroads' joint load tells a
    derivation's fault from the process's by this class (load_railroad_static).

    NOT A RuntimeError: contextlib lets a StopIteration escape a guard that raises one from
    it, and a StopIteration never resolves the future of the thread it ends."""


@contextmanager
def deriving(what: str) -> Iterator[None]:
    """Run a derivation over tables already read; see GenerationBuildError. Whatever it
    raises is named so: a KeyError, a geometry builder's ValueError on a nonfinite
    coordinate (F09), anything else. No guard is inside another."""
    try:
        yield
    except Exception as exc:
        raise GenerationBuildError(f"{what}: {type(exc).__name__}: {exc}") from exc


class PublicationFacts(NamedTuple):
    """What an archive says about itself, for its identity and for nothing else."""

    feed_version: str | None = None
    service_from: str | None = None
    service_through: str | None = None


def publication_facts(archive: str, raw: bytes) -> PublicationFacts:
    """The archive's own version and service span, READ FOR IDENTITY AND NEVER A GATE (the
    design's 3.1, and "Open at the build" item 46): what is absent or cannot be read is
    None, and the build goes on. A member that is there and cannot be read is logged with
    the reason, since a null alone would read as an archive that ships none.

    feed_version is feed_info.txt's, whose column is optional: without it no version is
    named, and nothing is logged. service_from is the first day some service runs, which
    for a weekly pattern is the first of its range on one of its weekdays and not among its
    removals. NJ Transit's build reads its own so (njt_static.ServiceCalendar.first_day), of
    the services some trip uses; here every service counts. service_through is the later of
    the last end_date among the patterns that run and the last day calendar_dates.txt adds.
    NJ Transit's is its gate's (njt_static.service_span), which takes the last end_date of
    any row, running or not.

    The span is None at both ends when either calendar member is there and cannot be read,
    since half a span would be a wrong one stated as fact, and when neither names a day."""
    version: str | None = None
    firsts: list[date] = []
    lasts: list[date] = []
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            present = set(zf.namelist())
            try:
                if "feed_info.txt" in present:
                    version = parse_member(zf, "feed_info.txt", _parse_feed_version)
            except Exception as exc:  # noqa: BLE001 - identity only: it names no version
                _log_unread(archive, "version", exc)
            patterns: list[_WeeklyPattern] = []
            if "calendar.txt" in present:
                patterns = parse_member(zf, "calendar.txt", _parse_weekly_patterns)
            added: set[date] = set()
            removed: dict[str, set[date]] = {}
            if "calendar_dates.txt" in present:
                added, removed = parse_member(zf, "calendar_dates.txt", _parse_exceptions)
            firsts.extend(added)
            lasts.extend(added)
            for pattern in patterns:
                first = pattern.first_day(removed.get(pattern.service_id, set()))
                if first is not None:
                    firsts.append(first)
                    lasts.append(pattern.end)
    except Exception as exc:  # noqa: BLE001 - identity only: the span is unknown
        _log_unread(archive, "service span", exc)
        firsts, lasts = [], []
    if not firsts:
        return PublicationFacts(version)
    return PublicationFacts(version, _written(min(firsts)), _written(max(lasts)))


def _log_unread(archive: str, fact: str, exc: Exception) -> None:
    logger.warning(
        "%s static GTFS: its %s cannot be read (%s: %s); published as null",
        archive,
        fact,
        type(exc).__name__,
        exc,
    )


def _parse_feed_version(raw: IO[bytes]) -> str | None:
    """feed_info.txt's first row's feed_version, or None where it is blank."""
    for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig")):
        return (row.get("feed_version") or "").strip() or None
    return None


_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


class _WeeklyPattern(NamedTuple):
    """One calendar.txt row that runs on some weekday."""

    service_id: str
    start: date
    end: date
    weekdays: tuple[bool, ...]  # Monday first, as date.weekday() counts

    def first_day(self, removed: Set[date]) -> date | None:
        """The first day of the range it runs on, or None where it runs on none of them. By
        ordinal, which ends at the range's last day and never steps past the calendar's; with
        a weekday flagged, the walk ends within a week of each removed day."""
        for ordinal in range(self.start.toordinal(), self.end.toordinal() + 1):
            day = date.fromordinal(ordinal)
            if self.weekdays[day.weekday()] and day not in removed:
                return day
        return None


def _calendar_rows(raw: IO[bytes], *columns: str) -> csv.DictReader:
    """A calendar member's rows. A HEADER WITHOUT ONE OF `columns` IS A MEMBER THAT CANNOT BE
    READ: every row would read as blank there, and a table saying nothing looks like a table
    naming no day, which leaves the other member to state the whole span."""
    rows = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig"))
    if missing := [name for name in columns if name not in (rows.fieldnames or ())]:
        raise ValueError(f"a calendar member has no column {', '.join(missing)}")
    return rows


def _parse_weekly_patterns(raw: IO[bytes]) -> list[_WeeklyPattern]:
    """calendar.txt -> its rows that run on some weekday. ONE THAT NAMES NO SERVICE, OR NOT TWO
    REAL DATES, SAYS NOTHING, as NJ Transit's parser has it (_parse_calendar_weeks): the one
    readable date of a row, taken alone, would be both ends of a one-day schedule. Where every
    row that runs is such a row, the member cannot be read."""
    patterns: list[_WeeklyPattern] = []
    unread = 0
    for row in _calendar_rows(raw, "service_id", *_WEEKDAYS, "start_date", "end_date"):
        weekdays = tuple((row[day] or "").strip() == "1" for day in _WEEKDAYS)
        if not any(weekdays):
            continue
        service_id = (row["service_id"] or "").strip()
        start, end = _service_day(row["start_date"]), _service_day(row["end_date"])
        if not service_id or start is None or end is None:
            unread += 1
            continue
        patterns.append(_WeeklyPattern(service_id, start, end, weekdays))
    if unread and not patterns:
        raise ValueError("no row of calendar.txt that runs names a service and two dates")
    return patterns


def _parse_exceptions(raw: IO[bytes]) -> tuple[set[date], dict[str, set[date]]]:
    """calendar_dates.txt -> (every day some service is ADDED on, each service's REMOVED days):
    exception_type 1 and 2. A row that names no service, or no real date, says nothing, and
    where every row OF ONE KIND is such a row the member cannot be read: a removal names no
    day of service, so a readable one does not stand in for the additions, nor an addition
    for the days taken out."""
    added: set[date] = set()
    removed: dict[str, set[date]] = {}
    unread: set[str] = set()
    for row in _calendar_rows(raw, "service_id", "date", "exception_type"):
        kind = (row["exception_type"] or "").strip()
        if kind not in ("1", "2"):
            continue
        service_id, day = (row["service_id"] or "").strip(), _service_day(row["date"])
        if not service_id or day is None:
            unread.add(kind)
        elif kind == "1":
            added.add(day)
        else:
            removed.setdefault(service_id, set()).add(day)
    for kind, what, read in (("1", "added", added), ("2", "removed", removed)):
        if kind in unread and not read:
            raise ValueError(f"no {what} row of calendar_dates.txt names a service and a date")
    return added, removed


def _service_day(text: str | None) -> date | None:
    """The day written YYYYMMDD in `text`, or None where it is not one."""
    text = (text or "").strip()
    if len(text) != 8 or not (text.isascii() and text.isdigit()):
        return None
    try:
        return date(int(text[:4]), int(text[4:6]), int(text[6:]))
    except ValueError:
        return None


def _written(day: date) -> str:
    """`day` as the feed writes it, YYYYMMDD: isoformat, which pads a year below 1000 where
    strftime does not."""
    return day.isoformat().replace("-", "")


def degraded_members_of(
    archive: IO[bytes], gate: Callable[[zipfile.ZipFile], None] | None
) -> dict[str, str]:
    """The decorative members `archive` lacks, by the loader's own decorative gate, with the
    gate's words: for the same file, the entry staged_fetch or cached_archive_draws records.
    Empty where the loader has no such gate (PATH, the ferry).

    THE OPEN FILE, NOT ITS BYTES IN MEMORY: the gate names some faults by the type of the
    error, and past a damaged header offset a file and a BytesIO raise different ones (a
    ValueError or an OSError against an OverflowError or a BadZipFile), so asked of the bytes
    it would publish words the download's record never carries."""
    if gate is None:
        return {}
    try:
        validate_archive(archive, gate)
    except StaticValidationError as exc:
        return {exc.member or "archive": str(exc)}
    return {}


async def build_off_the_loop(
    build: Callable[..., _Generation], *args: object, **kwargs: object
) -> _Generation:
    """Run `build` in a worker thread and AWAIT IT TO ITS END. A thread cannot be stopped, so
    when a deadline (or a shutdown) cancels this await, the cancellation is delivered only
    once the thread has returned: a caller that retries never starts a second build beside
    the one it gave up on (the design's 3.1; "Open at the build", item 45)."""
    task = asyncio.ensure_future(asyncio.to_thread(build, *args, **kwargs))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await asyncio.wait({task})
        if not task.cancelled():
            task.exception()  # read, so a build given up on is not logged as unretrieved
        raise


def build_generation(
    archive: str,
    path: Path,
    *,
    read: Callable[[bytes], dict],
    derive: Callable[[dict, ArchiveIdentity], _Generation],
    decorative_gate: Callable[[zipfile.ZipFile], None] | None = None,
    decorated: Callable[[_Generation], bool] = lambda generation: False,
    clock: Callable[[], float] = time.time,
) -> _Generation:
    """THE PURE BUILD every archive but NJ Transit shares (the design's 3.1, `build(archive,
    path, *, now)`): one generation from the archive at `path`.

    The file is opened ONCE and read whole. The identity and every table come from those
    bytes, and the decorative gate, where it is asked, reads the same open file, so a file
    replaced meanwhile (staged_fetch renames over the path) can never pair one publication's
    identity with another's tables. It writes no app.state, opens no socket, reads no
    module-path constant and unlinks nothing; `clock` stamps built_at when the tables are
    done. It runs in a worker thread (build_off_the_loop).

    `read` turns the bytes into the loader's parsed tables, and raises what the parse raises
    (UNREADABLE_AT_LOAD for bytes that changed after their gate). `derive` builds the
    generation from them; an error there never reads as the archive's (`deriving`).

    `decorative_gate` reads its member whole, which the parse has just done, so it is asked
    only where `decorated` does not find the member's layer in the generation: the gate and
    the parse share one reader, so a layer that is there is one the gate passes. (Asked
    always, the subway's second read of shapes.txt held the serving loop longer at every
    start: A09's 1d arm measures the stall.)"""
    with path.open("rb") as opened:
        raw = opened.read()
        data = read(raw)
        facts = publication_facts(archive, raw)
        unstamped = archive_identity(
            archive,
            raw,
            built_at=0.0,
            feed_version=facts.feed_version,
            service_from=facts.service_from,
            service_through=facts.service_through,
        )
        with deriving(f"{archive} generation"):
            generation = derive(data, unstamped)
        degraded = {} if decorated(generation) else degraded_members_of(opened, decorative_gate)
    return replace(
        generation, identity=replace(unstamped, degraded_members=degraded, built_at=clock())
    )


def cached_archive_is_valid(path: Path, validate: Callable[[zipfile.ZipFile], None]) -> bool:
    """Is the CACHED archive still something we can serve from?

    Run at load time, and since Release 2's Step 4b the whole of what decides whether the
    load serves the cache or downloads (Q10: its age decides nothing). A cache can be
    bad without any download having happened: bytes written by a pre-C5 build (the
    era when a bad publication could land), disk corruption, or a hand-placed
    file. Such a cache is treated as ABSENT, which forces a fresh staged download
    rather than parsing garbage or serving nothing.

    Treated as absent, NOT deleted. Deleting buys nothing here: if the forced
    download succeeds it overwrites the file anyway, and if it fails the file is
    rejected again on the next attempt by this same call, so unlinking would only
    destroy the evidence an operator needs to see what upstream published.

    THIS ABSORBS R3'S RAILROAD INVALIDATE-ON-EMPTY-PARSE. That site raised on a
    clean parse yielding zero stops and unlinked the cache so the retry would
    actually re-fetch, because a just-downloaded bad zip was fresh by mtime and
    would otherwise be re-parsed forever. The same protection comes from two
    directions at once now: a bad publication can no longer be promoted in the first
    place, and a bad cache is rejected here before it is parsed.
    """
    try:
        validate_archive(path, validate)
    except (StaticValidationError, OSError) as exc:
        logger.warning("Cached archive %s is unusable (%s); treating as absent", path.name, exc)
        return False
    return True


async def cached_archive_draws(
    path: Path, gate: Callable[[zipfile.ZipFile], None], *, key: str
) -> bool:
    """Does the cache at `path`, which the loader has already called usable, pass the
    DECORATIVE gate (`gate`, the one the loader hands staged_fetch as
    validate_when_replacing)? Decided off the serving loop, and recorded.

    THE MODE OF THE TWO-MODE RULE IS THE CACHE'S OWN VERDICT AGAINST THE GATE THAT
    DECIDES IT (the operator's ruling on claude/static-rule-siblings, 2026-10-16). It had
    been the always-gate's, which does not open the decorative member, so a cache promoted
    without its lines or index still "served": an equally broken publication was refused
    over it, and a stale one was downloaded again at every start. SINCE RELEASE 2, STEP 4b A
    LOADER ASKS THIS OF A CACHE IT IS ABOUT TO SERVE, for the record below, and downloads only
    where no cache is usable (Q10), so a publication meets a layer to keep in the refresh: the
    live generation's (static_refresh.check_public and check_njt).

    RECORDED: a failure is written under `key`'s degraded_members, so /api/status says what
    the cache serves without, a start over a volume that persisted included, until a
    promotion replaces the entry. A cache that draws clears an existing entry's members and
    creates no entry of its own. An environment fault while the gate reads the cache reads
    as "does not draw", as the always-gate's reads as "no cache"."""
    try:
        await asyncio.to_thread(validate_archive, path, gate)
    except StaticValidationError as exc:
        _record_degraded(key, {exc.member or "archive": str(exc)})
        return False
    if key in _ARCHIVE_STATUS:
        _ARCHIVE_STATUS[key]["degraded_members"] = {}
    return True


async def cached_archive_is_usable(path: Path, validate: Callable[[zipfile.ZipFile], None]) -> bool:
    """Is there a cached archive at `path` we can serve from? Decided OFF the serving loop.

    What every loader asks before it serves the cache, as an await: the existence check
    here, and cached_archive_is_valid (the validation) in a worker thread through
    asyncio.to_thread. The reason is staged_fetch's below, and the subway is where it
    bites: its validator parses every member its load reads (A02), and on the live
    publication that is 1.1 to 1.5 s of CPU, every one of which a coroutine on the
    serving loop (a poller, /healthz) would otherwise wait out at every process start.
    Behind an await the loop keeps running while the thread parses.
    """
    if not path.exists():
        return False
    return await asyncio.to_thread(cached_archive_is_valid, path, validate)


def cache_is_fresh(path: Path, *, usable: bool, max_age_days: float) -> bool:
    """Is the cache at `path` fresh: usable, and written no more than `max_age_days` ago
    and not in the future? THE BUS ROUTE INDEX'S FRESHNESS TEST, and no archive's: the static
    loaders ran it too (claude/static-rule-siblings, D4) until Release 2's Step 4b, whose
    refresh checks each of theirs on a timer whatever the file's age (Q10). The index keeps it
    until its own refresh (Step 4d).

    THE FLOOR AT ZERO AGE. Age is now minus the file's mtime. An mtime ahead of the
    clock (the host clock stepped back after a promotion, a file restored with its
    times) gives a negative age, which `age < max_age_days` alone called fresh, so such
    a cache was never re-fetched until real time caught up with it. Here it is stale,
    and the download that replaces it is stamped with the clock as it now reads.

    THE CLOCK IS READ HERE, AT THE CALL, through time.time: never captured in a default
    or passed in, so whatever moves time.time (a test, an audit script's virtual clock)
    moves this.

    `usable` comes first and short-circuits, so a cache the check refused, or one that
    is not there, is never stat'ed."""
    if not usable:
        return False
    age = time.time() - path.stat().st_mtime
    return 0 <= age < max_age_days * 86400


# ---------------------------------------------------------------------------
# Per-archive status, for the operator surface
# ---------------------------------------------------------------------------

# key -> {last_promoted_at, last_download_error, failed_downloads, degraded_members}
# Module-level because the loaders have no app handle (the warmups call them as
# plain module functions, and two of them run off the event loop); routes/status.py
# reads it through archive_status(). The contract monitor needs none of these fields:
# it watches the same publications from the upstream side, so these two vantage
# points are independent on purpose. This one says "what did MY last download do",
# the monitor says "what is upstream serving right now". (What it does read of
# static_archives is the refresh worker's: whose refresh is failing.)
_ARCHIVE_STATUS: dict[str, dict] = {}


def archive_status() -> dict[str, dict]:
    """A copy of the per-archive record, for /api/status."""
    return {
        key: {**value, "degraded_members": dict(value["degraded_members"])}
        for key, value in _ARCHIVE_STATUS.items()
    }


def reset_archive_status() -> None:
    """Clear the record. For tests: this is module state, so it outlives an app."""
    _ARCHIVE_STATUS.clear()
    _LAST_RESPONSE.clear()


def _entry(key: str) -> dict:
    return _ARCHIVE_STATUS.setdefault(
        key,
        {
            "last_promoted_at": None,
            "last_download_error": None,
            "failed_downloads": 0,
            "degraded_members": {},
        },
    )


def _record_degraded(key: str, degraded: dict[str, str]) -> None:
    """What the cache being served lacks, found by its own decorative gate at the cached
    check (cached_archive_draws); the download fields are left as they are."""
    _entry(key)["degraded_members"] = dict(degraded)


def _record(
    key: str,
    *,
    promoted: bool,
    error: str | None = None,
    degraded: dict[str, str] | None = None,
) -> None:
    entry = _entry(key)
    if promoted:
        entry["last_promoted_at"] = time.time()
        # A promotion clears the error: the operator question these fields answer
        # is "is what I am serving current, and if not why", and a superseded
        # failure answers neither.
        entry["last_download_error"] = None
        entry["failed_downloads"] = 0
        # And replaces the degraded members wholesale: they describe the archive now
        # being served, which is this one. A refused download leaves them alone,
        # since the archive they describe is still the one serving.
        entry["degraded_members"] = dict(degraded or {})
    else:
        entry["last_download_error"] = error
        entry["failed_downloads"] += 1


def describe_failure(exc: BaseException) -> str:
    """A publishable one-line description of a failed download.

    TYPE PLUS SHAPE, NEVER RAW UPSTREAM TEXT, the same rule C4 settled on for the
    poll loop: this string is served by /api/status, and an httpx error's str()
    embeds the request URL (which for some feeds carries a key). A
    StaticValidationError is the exception, and deliberately so: its message is
    written by us in require_members / require_parsed, names a file shape, and is
    the single most useful thing an operator can read here.
    """
    if isinstance(exc, StaticValidationError):
        return f"invalid archive: {exc}"
    return type(exc).__name__


# ---------------------------------------------------------------------------
# The pipeline
# ---------------------------------------------------------------------------

# Whole-transfer deadline shared by every static download (layer 2 of the three in
# the module docstring). Each loader used to hold its own copy of this constant
# with the same value and nearly the same comment ("Duplicated in railroad_static
# rather than shared: the two modules are kept intentionally separate"), which C5
# unifies. It stays a per-call parameter, not a hardcoded constant, so a loader
# with a genuinely different transfer profile can still say so.
DOWNLOAD_DEADLINE_S = 120


async def _stream_to_file(url: str, dest: Path, deadline_s: float) -> Validators:
    """The default transfer: stream `url` into `dest` under a whole-transfer deadline, and
    return the response's validators (Release 2, Step 4b). It carries none: a start that
    downloads has nothing for a publisher to match.

    follow_redirects=True IS LOAD-BEARING, not tidiness (14a). The ferry utility
    URL 302s to the resource zip, and httpx returns the 302 unfollowed by default,
    which raise_for_status treats as success and yields an EMPTY body: the exact
    silent-failure shape this module exists to catch, arriving before validation
    could see it. The other three loaders already passed the same flag, so
    unifying here keeps every caller's behavior and loses none of the ferry's.
    """
    async with asyncio.timeout(deadline_s):
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
            async with client.stream("GET", url) as resp:
                resp.raise_for_status()
                with dest.open("wb") as handle:
                    async for chunk in resp.aiter_bytes():
                        handle.write(chunk)
                return validators_of(resp.headers)


@dataclass(frozen=True)
class Answer:
    """What a conditional GET got: the whole body and its response's validators at a 200, and
    at a 304 no body (`raw` None) and no validators, since a 304 changes nothing held."""

    raw: bytes | None
    validators: Validators = NO_VALIDATORS


async def conditional_get(
    url: str, held: Validators, *, deadline_s: float = DOWNLOAD_DEADLINE_S
) -> Answer:
    """THE REFRESH'S TRANSFER for an archive with a public URL (the design's 3.2): one GET
    carrying the validators `held`, under the whole-transfer deadline.

    THE STATUS IS READ BEFORE ANYTHING RAISES FOR IT: httpx's raise_for_status raises at a 304,
    which is the answer an unchanged archive is meant to give. Any status but 200 and 304 is
    raised as httpx's own error, a success with another status included (a 206 is part of a
    body), so describe_failure words each as it words the cold start's.

    Redirects are followed for the reason _stream_to_file gives; httpx carries both
    conditional headers through them (measured for the ferry's 302, the design's 2.2). The
    body is returned, not written: the check hashes it, and writes a stage only for a body
    that is not the publication already serving."""
    async with asyncio.timeout(deadline_s):
        async with httpx.AsyncClient(timeout=120, follow_redirects=True) as client:
            async with client.stream("GET", url, headers=held.headers()) as resp:
                if resp.status_code == httpx.codes.NOT_MODIFIED:
                    return Answer(None)
                resp.raise_for_status()
                if resp.status_code != httpx.codes.OK:
                    raise httpx.HTTPStatusError(
                        f"unexpected status {resp.status_code}",
                        request=resp.request,
                        response=resp,
                    )
                return Answer(await resp.aread(), validators_of(resp.headers))


async def staged_fetch(
    url: str,
    dest: Path,
    validate: Callable[[zipfile.ZipFile], None],
    *,
    key: str,
    label: str,
    deadline_s: float = DOWNLOAD_DEADLINE_S,
    download: Callable[[str, Path, float], Awaitable[Validators | None]] | None = None,
    validate_when_replacing: Callable[[zipfile.ZipFile], None] | None = None,
    cache_serves: bool | None = None,
) -> None:
    """Download to a stage file, validate it, and only then promote it over `dest`.

    The contract, in order:

    1. Sweep stage files this stem orphaned by an earlier hard kill. SCOPED TO THE
       STEM, because all four archives share one directory: the subway loader used
       to sweep a bare "*.part" glob, which could delete another loader's in-flight
       transfer and fail that download for no reason. Unifying here fixes that.
    2. Stream into a unique stage file in the SAME directory, so the promotion below
       is a rename within one filesystem and therefore atomic, and so concurrent
       workers (uvicorn --workers N all run lifespan) cannot interleave writes into
       one file.
    3. Validate the staged bytes with the loader's own validator, in a worker thread.
    4. PASS: rename over the cache. This is the one rename that always existed;
       C5 only moved it after the validation.
       FAIL: delete the stage, leave the cache untouched, and raise. The caller's
       warmup treats that like any other failed attempt, so re-attempts follow the
       R3 rung schedule instead of a tight loop.

    THE CRASH WINDOW between step 3 and step 4 is safe by construction: the cache
    still holds the previous archive (nothing has written to it), and the stage
    file left behind is swept by step 1 of the next attempt. There is no state in
    which a half-validated archive is visible at `dest`, because a rename either
    happens or does not.

    `download` is injectable so tests can publish bytes without a socket; it
    defaults to the streaming transfer above. The validators it returns are kept beside the
    promoted bytes' sha256 (_LAST_RESPONSE), for the generation built from them to name; a
    transfer that returns none (NJ Transit's, a test's) promotes bytes with none.

    THE TWO-MODE RULE, for what `validate_when_replacing` checks (the operator's ruling
    on the A02 branch's review). `validate` is the always-gate: what the layer cannot
    do without, so a failure refuses the publication whatever the cache holds (the
    subway's stations, its routes join and its transfers floor, which the H2 ruling made
    a rejection). `validate_when_replacing` is for what is DECORATIVE (the subway's
    route lines): it runs on every publication, and what its failure does depends on
    what the publication would replace.
      - A cache that DRAWS is there (it passes `validate` and `validate_when_replacing`
        both): the publication is refused and the cache keeps serving, exactly as an
        always-gate failure would be. Bad geometry never replaces geometry the
        cache's own check found drawing (2026-09-05's F08); a fault on that check
        reads as "does not draw" (cached_archive_draws), so a fault costs the
        layer, never the stations.
      - No such cache: none at all (a cold start, which on this deployment is every
        deploy: the data directory does not persist, confirmed against production's
        promotion stamps of 2026-10-13), or one that is itself without the layer. The
        publication is promoted, since nothing is lost, and the failure is recorded on
        the archive's status as a degraded member with the parser's reason, published on
        /api/status. Refusing it would trade every station for the lines, or keep a
        cache no better than the publication, and the loader of the decorative layer
        degrades to nothing as it always has.
    THE SIBLINGS' DECORATIVE MEMBERS take the same rule since claude/static-rule-siblings
    (D3): the railroad's stop_times.txt (the routes-per-station index) and NJ Transit's
    shapes.txt (its route lines, where 15c had promoted any publication without usable
    geometry). An absent member is a gate failure like an unreadable one, as the
    subway's always was (require_decoration).

    WHOSE VERDICT DECIDES THE MODE: the caller's, when it has one. `cache_serves` is
    what the loader concluded about `dest` at the start of this attempt with BOTH gates
    (cached_archive_is_usable, then cached_archive_draws: the operator's ruling of
    2026-10-16), so the mode and the loader cannot disagree about the same cache in the
    same attempt. The A02 branch's review found what a second, independent read here
    did: a fault while re-reading a cache that serves promoted geometry that draws
    nothing over lines that draw, and an attempt to tell the environment's faults from
    the bytes' by errno called "keep" a cache the loader had already called unusable,
    so the publication was refused, the loader raised and no station served (a
    bit-rotted end-of-central-directory offset raises OSError(EINVAL), with an errno,
    from the bytes). Without a verdict (None) the cache is read here with both gates,
    as every loader reads it.

    EVERY LOADER'S VERDICT IS False SINCE RELEASE 2, STEP 4b: a load downloads only where no
    cache is usable (Q10), so no load reaches the first mode, and a publication meets a layer
    to keep in the refresh, which keeps the live generation's (public_archives.refuse_the_stage,
    njt_static.refresh_gates).
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    for orphan in dest.parent.glob(f"{dest.stem}.*.part"):
        orphan.unlink(missing_ok=True)
    fd, stage_name = tempfile.mkstemp(dir=dest.parent, prefix=f"{dest.stem}.", suffix=".part")
    os.close(fd)
    stage = Path(stage_name)
    logger.info("Downloading %s from %s", label, url)
    transfer = download or _stream_to_file
    try:
        received = await transfer(url, stage, deadline_s)
        # OFF THE SERVING LOOP (A02's measurement, A09's arm 1). Validation is
        # synchronous CPU, and the subway's parses every member its load reads: 1.1 to
        # 1.5 s on the live publication, during which every other coroutine sharing
        # the loop (the pollers, /healthz) used to wait. In a worker thread the loop
        # keeps running, and a caller's expired asyncio.timeout is delivered HERE, at
        # this await, before the promotion below rather than after it (A09 recorded
        # an 80 ms validator running through a 10 ms deadline and promoting). The
        # thread cannot be stopped and finishes on its own; the stage it reads is
        # unlinked below, which on Linux leaves its open handle readable, and a late
        # result has nowhere to go.
        await asyncio.to_thread(validate_archive, stage, validate)
        degraded: dict[str, str] = {}
        if validate_when_replacing is not None:
            try:
                await asyncio.to_thread(validate_archive, stage, validate_when_replacing)
            except StaticValidationError as exc:
                if cache_serves is None:
                    cache_serves = await cached_archive_is_usable(
                        dest, validate
                    ) and await cached_archive_is_usable(dest, validate_when_replacing)
                if cache_serves:
                    raise  # a cache that draws is there: refuse, as above
                degraded[exc.member or "archive"] = str(exc)
                logger.warning(
                    "Promoting %s publication with a degraded member (%s): there is no "
                    "cached archive at %s whose member draws to keep",
                    label,
                    exc,
                    dest,
                )
        sha256 = await asyncio.to_thread(_file_sha256, stage)
    except BaseException as exc:
        stage.unlink(missing_ok=True)
        # A cancellation is not a publication failure and must not be recorded as
        # one: shutdown would otherwise show up on /api/status as a bad upstream.
        if not isinstance(exc, asyncio.CancelledError):
            _record(key, promoted=False, error=describe_failure(exc))
            if isinstance(exc, StaticValidationError):
                # Says which of the two it is, because a cold start has no cache to keep
                # and an operator sent looking for one at `dest` finds nothing there.
                logger.warning(
                    "Rejected %s publication (%s); %s %s",
                    label,
                    exc,
                    "keeping the cached archive at" if dest.exists() else "no cached archive at",
                    dest,
                )
        raise
    try:
        stage.replace(dest)
    except OSError as exc:
        # A promotion that cannot complete is still a failed publication, and item
        # 5's "the failure is not silent" has to hold for it too. Deliberately
        # OUTSIDE the cleanup above: the stage file is left on disk exactly as a
        # process death here would leave it, for step 1 of the next attempt to
        # sweep, and the cache is untouched either way because a rename that raises
        # did not happen.
        _record(key, promoted=False, error=describe_failure(exc))
        raise
    _LAST_RESPONSE[key] = (sha256, received or NO_VALIDATORS)
    _record(key, promoted=True, degraded=degraded)
    logger.info("Promoted %s to %s", label, dest)


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
