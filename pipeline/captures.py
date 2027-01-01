"""Immutable response captures and offline integrity checking.

Usage: python -m pipeline.captures verify ARCHIVE_ROOT
       python -m pipeline.captures restore ARCHIVE_ROOT RECORD OUTPUT
RECORD is a relative path beneath ARCHIVE_ROOT/captures/records; OUTPUT must
not already exist. No network access is needed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_url(url: str) -> str:
    """Discard credentials, query and fragment, which can contain secrets."""
    parts = urlsplit(url)
    host = parts.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    if parts.port is not None:
        host += f":{parts.port}"
    return urlunsplit((parts.scheme, host, parts.path, "", ""))


def _write_immutable(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("xb") as file:
            file.write(data)
    except FileExistsError:
        if path.read_bytes() != data:
            raise ValueError(f"immutable archive collision or corruption: {path}")


def save_capture(root: Path, *, body: bytes, requested_url: str, final_url: str,
                 fetched_at: str, encoding: str, status: int) -> Path:
    digest = _sha(body)
    blob = Path("captures") / "blobs" / digest[:2] / digest
    _write_immutable(root / blob, body)
    record = {
        "version": 1, "capture_id": uuid.uuid4().hex, "requested_url": _safe_url(requested_url),
        "final_url": _safe_url(final_url), "fetched_at": fetched_at,
        "encoding": encoding, "status": status, "sha256": digest,
        "body_path": blob.as_posix(),
    }
    data = (json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()
    path = root / "captures" / "records" / f"{_sha(data)}.json"
    _write_immutable(path, data)
    return path


def _under(root: Path, relative: str, prefix: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or ".." in path.parts or not path.parts or path.parts[0] != prefix:
        raise ValueError("unsafe archive path")
    resolved_root = root.resolve()
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(resolved_root):
        raise ValueError("archive path escapes root")
    return resolved


def read_capture(root: Path, record_path: str) -> bytes:
    capture_root = (root / "captures").resolve()
    if not capture_root.is_relative_to(root.resolve()):
        raise ValueError("capture directory escapes archive root")
    record_file = _under(capture_root, record_path, "records")
    raw = record_file.read_bytes()
    if record_file.name != f"{_sha(raw)}.json":
        raise ValueError("capture record checksum mismatch")
    record = json.loads(raw)
    digest = record["sha256"]
    if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
        raise ValueError("invalid body checksum")
    expected = f"captures/blobs/{digest[:2]}/{digest}"
    if record["body_path"] != expected:
        raise ValueError("invalid body path")
    body = _under(root, expected, "captures").read_bytes()
    if _sha(body) != digest:
        raise ValueError("capture body checksum mismatch")
    return body


def verify(root: Path) -> int:
    records = root / "captures" / "records"
    if not records.is_dir():
        raise ValueError("capture records directory does not exist")
    count = 0
    for path in sorted(records.glob("*.json")):
        read_capture(root, f"records/{path.name}")
        count += 1
    return count


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    check = sub.add_parser("verify")
    check.add_argument("archive_root", type=Path)
    restore = sub.add_parser("restore")
    restore.add_argument("archive_root", type=Path)
    restore.add_argument("record")
    restore.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "verify":
            print(f"verified {verify(args.archive_root)} capture records")
        else:
            body = read_capture(args.archive_root, args.record)
            with args.output.open("xb") as file:
                file.write(body)
            print(f"restored {len(body)} bytes")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"capture error: {error}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
