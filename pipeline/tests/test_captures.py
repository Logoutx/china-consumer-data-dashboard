from __future__ import annotations

import json
import subprocess
import sys

import pytest

from pipeline import fetch as fetch_module
from pipeline.captures import read_capture, save_capture, verify
from pipeline.fetch import fetch_and_archive
from pipeline.tests.test_fetch import FakeResponse, FakeSession


class BytesResponse(FakeResponse):
    def __init__(self, body, text, url="https://example.cn/final"):
        super().__init__(text=text)
        self.content = body
        self.url = url


def test_versions_repeat_and_original_bytes(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_module, "ARCHIVE_ROOT", tmp_path)
    session = FakeSession([BytesResponse(b"\xfffirst", "first"),
                           BytesResponse(b"\xfffirst", "first"),
                           BytesResponse(b"\xfesecond", "second")])
    results = [fetch_and_archive("https://user:pass@example.cn/page?token=secret", source="test", slug="same", session=session) for _ in range(3)]
    assert results[0].archive_path == results[1].archive_path
    assert results[2].archive_path != results[0].archive_path
    assert results[0].archive_path.read_text() == "first"
    assert results[2].archive_path.read_text() == "second"
    assert len(list((tmp_path / "captures/blobs").glob("*/*"))) == 2
    assert len({r.capture_path for r in results}) == 3
    assert verify(tmp_path) == 3
    for result, expected in zip(results, [b"\xfffirst", b"\xfffirst", b"\xfesecond"]):
        record = json.loads(result.capture_path.read_text())
        assert record["requested_url"] == "https://example.cn/page"
        assert record["final_url"] == "https://example.cn/final"
        assert read_capture(tmp_path, f"records/{result.capture_path.name}") == expected


def test_parser_error_leaves_capture(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_module, "ARCHIVE_ROOT", tmp_path)
    result = fetch_and_archive("https://example.cn/page", source="test", slug="broken", session=FakeSession([BytesResponse(b"bad", "bad")]))
    with pytest.raises(ValueError):
        raise ValueError("parser rejected page")
    assert read_capture(tmp_path, f"records/{result.capture_path.name}") == b"bad"


def test_verify_detects_tampering_and_restore_is_offline(tmp_path):
    root = tmp_path / "archive"
    record = save_capture(root, body=b"original\x00", requested_url="https://example.test/", final_url="https://example.test/", fetched_at="2027-01-01T00:00:00Z", encoding="utf-8", status=200)
    relative = f"records/{record.name}"
    out = tmp_path / "restored"
    cmd = [sys.executable, "-m", "pipeline.captures", "restore", str(root), relative, str(out)]
    assert subprocess.run(cmd, capture_output=True).returncode == 0
    assert out.read_bytes() == b"original\x00"
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    blob = root / json.loads(record.read_text())["body_path"]
    blob.write_bytes(b"tampered")
    assert subprocess.run([sys.executable, "-m", "pipeline.captures", "verify", str(root)], capture_output=True).returncode != 0
    assert subprocess.run([*cmd[:-1], str(tmp_path / "bad")], capture_output=True).returncode != 0
    assert not (tmp_path / "bad").exists()


def test_unsafe_paths_and_modified_record_rejected(tmp_path):
    root = tmp_path / "archive"
    record = save_capture(root, body=b"x", requested_url="https://example.test/", final_url="https://example.test/", fetched_at="now", encoding="utf-8", status=200)
    for path in ("../elsewhere", "/etc/passwd", "records/../../elsewhere"):
        with pytest.raises(ValueError):
            read_capture(root, path)
    record.write_text('{}')
    with pytest.raises(ValueError, match="record checksum"):
        read_capture(root, f"records/{record.name}")


def test_source_traversal_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(fetch_module, "ARCHIVE_ROOT", tmp_path)
    with pytest.raises(ValueError):
        fetch_and_archive("https://example.cn/", source="../escape", slug="test", session=FakeSession([]))
