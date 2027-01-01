"""Reproduce the c858e58 evidence queue without folding missing values into passes."""

import csv
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path

from pipeline.audit.household_evidence import load_households
from pipeline.audit.loan_history import load_loans
from pipeline.audit.models import Finding
from pipeline.audit.national import load_national
from pipeline.fiscal_scope import replay, TOTAL

SCOPE = {"ytd": "m", "ytd_yoy": "m_yoy"}
FLAGGED = "evidence-c858e58.csv"
PRECISION = {("nbs-retail-" + key, "2013-10", "ytd") for key in ("urban", "rural", "total", "catering")}


def cross_check_retail(archive, records):
    """Require the four extra press tables to agree at their reported precision."""
    from types import SimpleNamespace
    from pipeline.audit.labels import load_labels, label_candidates
    from pipeline.audit.retail import parse_table, exact_cell, compare as check_cell

    folder = archive / "retail-recovery"
    labels = load_labels()
    for period, entry in json.loads((folder / "manifest.json").read_text()).items():
        path = folder / (period + ".html")
        if sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"{period}: retail supplement checksum")
        actual, cells, _ = parse_table(path)
        if actual != period or not entry["url"].startswith("https://www.stats.gov.cn/"):
            raise ValueError(f"{period}: retail supplement identity")
        page = SimpleNamespace(retail_cells=cells)
        count = 0
        for (sid, p, field), item in records.items():
            if p != period or not sid.startswith("nbs-retail-"):
                continue
            hit = exact_cell([page], sid, label_candidates(labels[sid]), field)
            if not hit or check_cell(hit[1], item["value"], field) == "different":
                raise ValueError(f"{period} {sid} {field}: release and database differ")
            count += 1
        if count != 16:
            raise ValueError(f"{period}: incomplete retail supplement")


def load_evidence(archive):
    """Exact keyed evidence outside the original release-table matcher."""
    if not (archive / FLAGGED).exists():
        return {}
    result = load_national(archive)
    # This competing figure is preserved with the original release, never
    # substituted for the May 2013 value selected by the previous review.
    outside = result.pop(("nbs-retail-rural", "2013-05", "m"))
    if outside["value"] != 2502.6:
        raise ValueError("unexpected May 2013 database vintage")
    cross_check_retail(archive, result)
    result.update(load_households(archive))
    result.update(load_loans(archive))
    for (sid, period), row in replay(archive.parent.parent).items():
        if row["scope"] not in ("month", "ytd") or row["amount"] is None:
            raise ValueError(f"{sid} {period}: fiscal evidence unavailable")
        field = "m" if row["scope"] == "month" else "ytd"
        for k, value in [(field, row["amount"]), (field + "_yoy", row["rate"])]:
            if value is not None:
                result[sid, period, k] = dict(
                    value=value,
                    url=row["url"],
                    path=Path(row["path"]),
                    sha256=row["sha256"],
                    locator=(
                        f"{row['scope_marker']} · {row['clause']}"
                        if row.get("clause")
                        else "同月 5 项税收之和"
                    ),
                    scope=row["scope"],
                )
    return result


def compare(key, obs, ev):
    sid, period, field = key
    value = obs.get(field)
    source = obs.get("src") or ""
    if not ev:
        return "gap"
    if (
        source.startswith("rel:")
        and ev.get("published")
        and source[4:] != ev["published"].replace("-", "")
    ):
        return "conflict"
    if (
        source.startswith("dg:")
        and ev.get("indicator")
        and sid != "nbs-industrial-va"
        and source[3:] != ev["indicator"]
    ):
        return "conflict"
    if sid.startswith("nbs-retail-") and obs.get("span", 1) != 1:
        return "conflict"
    if value is None:
        return "absent"
    if value == ev["value"]:
        return "exact"
    if (
        key in PRECISION
        and Decimal(str(value)) == Decimal(str(value)).to_integral_value()
        and abs(Decimal(str(value)) - Decimal(str(ev["value"]))) < Decimal("0.5")
    ):
        return "precision"
    return "conflict"


def verify_fields(evidence, entry, obs, caliber, check_id):
    """Return None for unrelated series, so their dedicated checks still run."""
    sid, period = entry["id"], obs["period"]
    fields = ("m", "m_yoy") if caliber == "single" else ("ytd", "ytd_yoy")
    if not any((sid, period, f) in evidence for f in fields):
        return None
    results = []
    for f in fields:
        if obs.get(f) is None:
            continue
        key = sid, period, f
        ev = evidence.get(key, {})
        status = compare(key, obs, ev)
        verdict = {"exact": "pass", "precision": "pass", "conflict": "block"}.get(status, "warn")
        results.append(
            Finding(
                check=check_id,
                series=sid,
                period=period,
                tier=entry.get("tier"),
                field=f,
                status=verdict,
                source=str(ev["path"]) if ev else None,
                evidence=ev.get("locator"),
                rule="source_" + status,
                expected=ev.get("value"),
                observed=obs[f] if ev else None,
                note="coverage gap: no matching source field" if not ev else None,
            )
        )
    return results


def compile_proof(archive, series):
    records = load_evidence(archive)
    rows = {s: {r["period"]: r for r in d["observations"]} for s, d in series.items()}
    hashes = {}

    def citation(ev):
        if not ev:
            return dict(url=None, path=None, sha256=None, locator=None)
        path = ev["path"].resolve()
        if path not in hashes:
            hashes[path] = sha256(path.read_bytes()).hexdigest()
        return dict(
            url=ev["url"],
            path="data/archive/" + str(path.relative_to(archive.resolve())),
            sha256=hashes[path],
            locator=ev["locator"],
            indicator=ev.get("indicator"),
        )

    monthly, proof, seen = [], [], set()
    previous = json.loads((archive / "scope-history.json").read_text())
    for prior in previous:
        sid, old = prior["series"], prior["prior"]
        period = old["period"]
        obs = rows[sid][period]
        ev = records[sid, period, "m"]
        if sid.startswith("mof-"):
            if (
                ev.get("scope") != "month"
                or "ytd" in obs
                or "ytd_yoy" in obs
                or obs["m"] != old["ytd"]
                or obs.get("m_yoy") != old.get("ytd_yoy")
                or obs["m"] != ev["value"]
            ):
                raise ValueError(f"{sid} {period} incorrect fiscal migration")
            monthly.append(
                dict(
                    series=sid,
                    period=period,
                    m=obs["m"],
                    m_yoy=obs.get("m_yoy"),
                    derived=sid == TOTAL,
                    **citation(ev),
                )
            )
        elif dict(old, src=obs.get("src")) != obs or compare((sid, period, "m"), obs, ev) != "exact":
            raise ValueError(f"{sid} {period} unexpected provenance edit")
    months = {(x["series"], x["period"]) for x in monthly}
    if len(months) != 66 or len(monthly) != 66:
        raise ValueError("incomplete monthly tax history")
    with (archive / FLAGGED).open(encoding="utf-8") as stream:
        for sid, period, field, raw in list(csv.reader(stream))[1:]:
            observed = float(raw) if raw else None
            original = sid, period, field
            if original in seen:
                raise ValueError(f"duplicate row {original}")
            seen.add(original)
            moved = (sid, period) in months
            key = sid, period, SCOPE[field] if moved else field
            obs = rows[sid][period]
            ev = records.get(key)
            status = compare(key, obs, ev)
            if observed is None and (
                not ev
                or ev["value"] is not None
                or sid != "nbs-industrial-va"
                or field != "m"
                or not period.endswith("-02")
            ):
                raise ValueError(f"{original}: unsupported absence")
            if (
                obs.get(key[2]) != observed
                or status in ("conflict", "gap")
                or (moved and status != "exact")
            ):
                raise ValueError(f"review required: {original}, {observed}, {ev}")
            proof.append(
                dict(
                    series=sid,
                    period=period,
                    field=field,
                    observed=observed,
                    value=ev["value"] if ev else None,
                    status="monthly" if moved else status,
                    **citation(ev),
                )
            )
    if len(proof) != 3207:
        raise ValueError("incomplete frozen queue")
    return proof, monthly
