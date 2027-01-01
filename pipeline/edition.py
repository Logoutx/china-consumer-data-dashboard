"""Build and inspect an offline snapshot of a dashboard edition.

python -m pipeline.edition verify EDITION_DIR
python -m pipeline.edition restore EDITION_DIR NEW_EMPTY_DIR
python -m pipeline.edition publisher-as-of EDITION_DIR YYYY-MM-DD
python -m pipeline.edition replay EDITION_DIR

Publisher-as-of filters the dated release evidence present in this edition; it
is not a claim that the archive possessed those releases on that date. Replay
reads the interpretations frozen in the specified edition, without consulting
later datasets or the network. Legacy dashboard observations have no known
publication or acceptance dates and are not included in publisher-as-of.
"""
from __future__ import annotations

import argparse
import csv
from datetime import date
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile

FILES = ("index.html", "edition.sqlite", "vintages.csv")
MANIFEST = "edition-manifest.json"


def _json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _revision(root):
    try:
        return subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        return None


def write_edition(root: Path, out: Path, dataset: dict) -> dict:
    """Write a deterministic edition alongside an already-built index.html."""
    root, out = Path(root), Path(out)
    if not (out / "index.html").is_file():
        raise ValueError("index.html must be built before the edition")
    archive = dataset.get("archive", {})
    vintages = archive.get("vintages", [])
    # Build off to the side so invalid inputs cannot leave a partial database.
    with tempfile.TemporaryDirectory(dir=out) as temporary:
        tmp = Path(temporary)
        db = sqlite3.connect(tmp / "edition.sqlite")
        try:
            db.executescript('''
                PRAGMA page_size=4096;
                CREATE TABLE dataset (json TEXT NOT NULL);
                CREATE TABLE series (id TEXT PRIMARY KEY, metadata_json TEXT NOT NULL);
                CREATE TABLE observations (series_id TEXT NOT NULL, period TEXT NOT NULL, row_json TEXT NOT NULL, PRIMARY KEY(series_id, period));
                CREATE TABLE vintages (release_date TEXT NOT NULL, reference_month TEXT NOT NULL, record_json TEXT NOT NULL);
                CREATE INDEX vintage_dates ON vintages(release_date, reference_month);
                CREATE TABLE events (id TEXT NOT NULL, date TEXT NOT NULL, record_json TEXT NOT NULL);
                CREATE TABLE auto (id TEXT NOT NULL, date TEXT NOT NULL, record_json TEXT NOT NULL);
                CREATE TABLE filings (issuer TEXT, quarter TEXT, venue TEXT, basis TEXT,
                    amount INTEGER, record_json TEXT NOT NULL, PRIMARY KEY(issuer,quarter,venue));
                CREATE TABLE evidence_review (
                    series_id TEXT, period TEXT, original_field TEXT, observed REAL, verified REAL,
                    status TEXT, source_url TEXT, locator TEXT, archive_path TEXT, sha256 TEXT, indicator TEXT,
                    PRIMARY KEY(series_id, period, original_field));
                CREATE TABLE fiscal_monthly (
                    series_id TEXT, period TEXT, amount REAL, rate REAL, derived INTEGER,
                    source_url TEXT, locator TEXT, archive_path TEXT, sha256 TEXT,
                    PRIMARY KEY(series_id, period));
                CREATE TABLE backfill (
                    series_id TEXT, period TEXT, field TEXT, archive_path TEXT, url TEXT,
                    PRIMARY KEY(series_id, period, field));
                CREATE TABLE retail_review (
                    series_id TEXT, period TEXT, field TEXT, observed REAL, printed TEXT,
                    status TEXT, url TEXT, table_no INTEGER, row_no INTEGER, column_no INTEGER, sha256 TEXT,
                    PRIMARY KEY(series_id, period, field));
                CREATE TABLE edits (series_id TEXT, period TEXT, record_json TEXT NOT NULL);
                CREATE TABLE coverage (series_id TEXT, year TEXT, rows INTEGER, linked INTEGER,
                    held INTEGER, PRIMARY KEY(series_id,year));
            ''')
            db.execute("INSERT INTO dataset VALUES (?)", (_json(dataset),))
            for metric in sorted(dataset["metrics"], key=lambda m: m["id"]):
                db.execute("INSERT INTO series VALUES (?, ?)", (metric["id"], _json({k:v for k,v in metric.items() if k != "rows"})))
                for row in sorted(metric["rows"], key=lambda r:r["p"]):
                    db.execute("INSERT INTO observations VALUES (?, ?, ?)", (metric["id"], row["p"], _json(row)))
            for vintage in sorted(vintages, key=lambda v:(v["release_date"], v["reference_month"], _json(v))):
                date.fromisoformat(vintage["release_date"])
                db.execute("INSERT INTO vintages VALUES (?, ?, ?)", (vintage["release_date"], vintage["reference_month"], _json(vintage)))
            for kind in ("events", "auto"):
                for record in sorted(archive.get(kind, []), key=lambda r:(r["date"], r["id"], _json(r))):
                    db.execute(f"INSERT INTO {kind} VALUES (?, ?, ?)", (record["id"], record["date"], _json(record)))
            for r in archive.get("filings", []):
                db.execute("INSERT INTO filings VALUES (?, ?, ?, ?, ?, ?)",
                           (r["issuer"], r["quarter"], r["venue"], r["basis"], r["amount"], _json(r)))
            db.executemany("INSERT INTO evidence_review VALUES "
                           "(:series,:period,:field,:observed,:value,:status,:url,:locator,:path,:sha256,:indicator)",
                           archive.get("proof", []))
            db.executemany("INSERT INTO fiscal_monthly VALUES "
                           "(:series,:period,:m,:m_yoy,:derived,:url,:locator,:path,:sha256)",
                           archive.get("monthly", []))
            for path, additions in archive.get("backfill", {}).items():
                period = Path(path).stem
                for sid, fields in additions.items():
                    url = dataset["links"]["fiscal" if sid.startswith("mof-") else "retail"][period]
                    db.executemany("INSERT INTO backfill VALUES (?, ?, ?, ?, ?)",
                                   [(sid, period, field, path, url) for field in fields])
            for r in archive.get("review", []):
                db.execute("INSERT INTO retail_review VALUES (:series, :period, :field, :observed, :printed, "
                           ":status, :url, :table, :row, :column, :sha256)", r)
            for r in archive.get("edits", []):
                db.execute("INSERT INTO edits VALUES (?, ?, ?)", (r["series"], r["period"], _json(r)))
            for r in archive.get("coverage", []):
                db.execute("INSERT INTO coverage VALUES (?, ?, ?, ?, ?)",
                           (r["series"], r["year"], r["rows"], r["linked"], r["held"]))
            db.commit()
        finally:
            db.close()
        keys = sorted({key for row in vintages for key in row})
        with (tmp / "vintages.csv").open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=keys, lineterminator="\n")
            writer.writeheader()
            for row in sorted(vintages, key=lambda v:(v["release_date"], v["reference_month"], _json(v))):
                writer.writerow({k: _json(v) if isinstance(v, (dict, list)) else v for k,v in row.items()})
        for name in ("edition.sqlite", "vintages.csv"):
            (tmp / name).replace(out / name)
    body = {"schema_version": 1, "source_revision": _revision(root),
            "files": {name:_hash(out / name) for name in FILES}}
    body["edition_id"] = hashlib.sha256(_json(body).encode("utf-8")).hexdigest()
    (out / MANIFEST).write_text(_json(body) + "\n", encoding="utf-8")
    return body


def verify_edition(directory: Path) -> dict:
    directory = Path(directory)
    manifest_path = directory / MANIFEST
    if manifest_path.is_symlink():
        raise ValueError("symlinked manifest")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    body = {k:v for k,v in manifest.items() if k != "edition_id"}
    if set(body) != {"schema_version", "source_revision", "files"} or body["schema_version"] != 1 or set(body["files"]) != set(FILES):
        raise ValueError("invalid edition manifest")
    if manifest.get("edition_id") != hashlib.sha256(_json(body).encode("utf-8")).hexdigest():
        raise ValueError("edition identifier mismatch")
    for name, expected in body["files"].items():
        path = directory / name
        if path.is_symlink() or _hash(path) != expected:
            raise ValueError(f"artifact checksum mismatch: {name}")
    return manifest


def restore_edition(directory: Path, destination: Path) -> None:
    directory, destination = Path(directory), Path(destination)
    verify_edition(directory)
    if destination.is_symlink() or (destination.exists() and (not destination.is_dir() or any(destination.iterdir()))):
        raise ValueError("destination must be a new empty directory")
    destination.mkdir(parents=True, exist_ok=True)
    for name in (*FILES, MANIFEST):
        with (directory / name).open("rb") as src, (destination / name).open("xb") as dst:
            shutil.copyfileobj(src, dst)
    verify_edition(destination)


def _query(directory: Path, sql: str, args=()):
    verify_edition(directory)
    uri = (Path(directory) / "edition.sqlite").resolve().as_uri() + "?mode=ro&immutable=1"
    with sqlite3.connect(uri, uri=True) as db:
        return [json.loads(row[0]) for row in db.execute(sql, args)]


def publisher_as_of(directory: Path, as_of: str) -> list[dict]:
    if date.fromisoformat(as_of).isoformat() != as_of:
        raise ValueError("expected YYYY-MM-DD")
    return _query(directory, "SELECT record_json FROM vintages WHERE release_date <= ? ORDER BY release_date, reference_month, record_json", (as_of,))


def replay_edition(directory: Path) -> dict:
    return _query(directory, "SELECT json FROM dataset")[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("verify", "restore", "publisher-as-of", "replay"):
        p = sub.add_parser(name)
        p.add_argument("edition", type=Path)
        if name == "restore": p.add_argument("destination", type=Path)
        if name == "publisher-as-of": p.add_argument("date")
    args = parser.parse_args()
    try:
        if args.command == "verify": result = verify_edition(args.edition)
        elif args.command == "restore":
            restore_edition(args.edition, args.destination)
            result = verify_edition(args.destination)
        elif args.command == "publisher-as-of": result = publisher_as_of(args.edition, args.date)
        else: result = replay_edition(args.edition)
        print(_json(result))
    except (ValueError, OSError, KeyError, TypeError, sqlite3.Error) as error:
        parser.exit(1, f"edition error: {error}\n")


if __name__ == "__main__":
    main()
