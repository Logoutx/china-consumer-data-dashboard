"""pipeline/fetch.py — one hardened HTTP layer used by every other stage.

- Browser-like User-Agent (bare-python UAs get treated worse by some .gov.cn WAFs).
- 30s timeout, 3 attempts total, exponential backoff + jitter between retries.
- Retries transient failures (timeouts, connection errors, 5xx) but fails fast on
  4xx -- retrying a 404 three times just triples the wait for the same answer.
- Forces `response.encoding = "utf-8"` for every `.cn` host. This project has
  already been bitten once by NBS mojibake: several stats.gov.cn templates omit a
  charset in their Content-Type header, so `requests`' encoding guess falls back to
  a Latin-1-family guess and every CJK byte comes out garbled. utf-8 is the correct
  encoding for all known sources here (NBS, PBoC), so we force it unconditionally
  rather than trust the sniffed guess.
- Preserves original response bytes and capture metadata before parsing, and
  writes decoded UTF-8 HTML for existing parsers and audit tooling.
"""
from __future__ import annotations

import random
import hashlib
import re
import time
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse, urljoin

import requests

from pipeline.captures import save_capture

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 3
BACKOFF_BASE_SECONDS = 1.0
BACKOFF_JITTER_SECONDS = 0.5

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE_ROOT = ROOT / "data" / "archive"


class FetchError(Exception):
    """Raised when a URL could not be fetched after all retries (or fails fast on
    a 4xx). Callers that treat "not published yet" as normal (discover.py) should
    catch this and return an empty result, not propagate it."""


@dataclass
class FetchResult:
    url: str
    status_code: int
    text: str
    encoding: str
    fetched_at: str
    archive_path: Optional[Path] = None
    body: bytes | None = None
    final_url: str | None = None
    capture_path: Optional[Path] = None


def _is_cn_host(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host.endswith(".cn")


def _slugify(value: str, *, max_len: int = 80) -> str:
    """Turn a title/URL into a filesystem-safe slug. Keeps CJK characters (they are
    valid in modern filesystems and make archive directories human-scannable)."""
    value = unicodedata.normalize("NFKC", value)
    value = re.sub(r"[^0-9A-Za-z一-鿿]+", "-", value).strip("-")
    return value[:max_len] or "page"


def _sleep_backoff(attempt: int) -> None:
    delay = BACKOFF_BASE_SECONDS * (2 ** (attempt - 1)) + random.uniform(0, BACKOFF_JITTER_SECONDS)
    time.sleep(delay)


def fetch(url: str, *, session: requests.Session | None = None, extra_headers: dict | None = None,
          approved_host: str | None = None) -> FetchResult:
    """GET url with retry/backoff. Forces utf-8 decoding for .cn hosts.

    Raises FetchError if every attempt fails, or immediately on a 4xx response
    (no point retrying a request the server actively rejected).
    """
    client = session if session is not None else requests
    headers = {**DEFAULT_HEADERS, **(extra_headers or {})}
    last_error: Exception | None = None

    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            current = url
            if approved_host:
                for _ in range(6):
                    parts = urlparse(current)
                    if (parts.scheme not in {"http", "https"} or parts.netloc != approved_host
                            or parts.username is not None or parts.password is not None
                            or parts.query or parts.fragment):
                        raise FetchError("unapproved release URL or redirect")
                    response = client.get(current, headers=headers, timeout=TIMEOUT_SECONDS, allow_redirects=False)
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("Location")
                        if not location:
                            raise FetchError("redirect missing Location")
                        current = urljoin(current, location)
                        continue
                    break
                else:
                    raise FetchError("too many redirects")
            else:
                response = client.get(url, headers=headers, timeout=TIMEOUT_SECONDS)
            status = response.status_code
            if 400 <= status < 500:
                raise FetchError(f"failed to fetch {url}: HTTP {status} (not retrying a client error)")
            response.raise_for_status()
            if _is_cn_host(url):
                response.encoding = "utf-8"
            return FetchResult(
                url=url,
                status_code=status,
                text=response.text,
                encoding=response.encoding or "utf-8",
                fetched_at=datetime.now(timezone.utc).isoformat(),
                body=getattr(response, "content", None),
                final_url=current if approved_host else (getattr(response, "url", None) or url),
            )
        except FetchError:
            raise
        except requests.RequestException as error:
            last_error = error
            if attempt == MAX_ATTEMPTS:
                break
            _sleep_backoff(attempt)

    raise FetchError(f"failed to fetch {url} after {MAX_ATTEMPTS} attempts: {last_error}") from last_error


def archive_path_for(source: str, slug: str, *, when: datetime | None = None) -> Path:
    when = when or datetime.now(timezone.utc)
    date_str = when.strftime("%Y-%m-%d")
    return ARCHIVE_ROOT / source / f"{date_str}_{_slugify(slug)}.html"


def fetch_and_archive(
    url: str,
    *,
    source: str,
    slug: str,
    session: requests.Session | None = None,
) -> FetchResult:
    """Preserve original response bytes before returning decoded HTML to parsers.

    The legacy HTML path contains UTF-8 text. Changed content gets a stable
    hash suffix rather than overwriting the first same-day page.
    """
    if not source or source in {".", ".."} or Path(source).name != source or "\\" in source:
        raise ValueError("unsafe archive source")
    hosts = {"nbs-retail": "www.stats.gov.cn", "nbs-cpi": "www.stats.gov.cn",
             "spb-express": "www.mot.gov.cn", "pbc-money": "www.pbc.gov.cn"}
    parsed = urlparse(url)
    if parsed.username is not None or parsed.password is not None:
        raise FetchError("credentials are not allowed in release URLs")
    result = fetch(url, session=session, approved_host=hosts.get(source))
    # Real requests responses always supply bytes; the fallback keeps lightweight
    # existing test doubles and callers compatible.
    body = result.body if result.body is not None else result.text.encode("utf-8")
    result.capture_path = save_capture(
        ARCHIVE_ROOT, body=body, requested_url=result.url,
        final_url=result.final_url or result.url, fetched_at=result.fetched_at,
        encoding=result.encoding, status=result.status_code,
    )
    path = archive_path_for(source, slug)
    content = result.text.encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as file:
            file.write(content)
    except FileExistsError:
        if path.read_bytes() != content:
            path = path.with_name(f"{path.stem}_{hashlib.sha256(content).hexdigest()}{path.suffix}")
            try:
                with path.open("xb") as file:
                    file.write(content)
            except FileExistsError:
                if path.read_bytes() != content:
                    raise ValueError("legacy archive collision or corruption")
    result.archive_path = path
    return result
