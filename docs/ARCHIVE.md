# Release archive

[Open the archive](https://www.techdrafts.com/china-consumer-data-dashboard/#archive)
or open the edition's index.html and choose 发布档案. The original tracker
remains available in the other navigation tabs.

## Reading evidence

- [September 2025](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?ref=2025-09&release=2026-03-16)
  shows seasonally adjusted retail growth. The January 2026 estimate was
  −0.27%. The March release revised it to +0.19%, a change of 0.46 percentage
  points. Points are equally spaced by release. The first captured value
  may already be a revision. A dash breaks comparisons. Headline January
  and February amounts often cover the two months together.
- [Release records](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=events)
  separate publisher statements from editorial notes. Key events are curated.
  Choose all records for the automatically extracted retail releases.
  A documented pause, a change of definition, a repaired omission and a
  missing release under review have different labels. A missing page alone
  cannot establish suspension. Fingerprints of selected statement paragraphs
  remove layout whitespace. The two quoted statements are checked against
  the original HTML in `data/archive/statements`, the cited paragraph and
  its exact excerpt. Text changes still require human assessment. A backfill
  preserves the dated gap event and adds an annotation to the current view.
- [Auto comparisons](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=auto)
  cover January–February 2025. Nine documents represent seven origins.
  Compare scope, geography, unit and period before interpreting direction.
  Survey approval applies to the specified project. A filing on two exchanges
  counts as one issuer claim.
- [Quarterly filings](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=filings)
  cover 2024–25. The first issuer reports cumulative sales, the second
  single-quarter deliveries. Each pair must agree or receive review.
  A discrepancy blocks publication unless both records carry the explicit
  status `unresolved` and review notes. In that case both amounts are shown.
  Source locators are in the CSV. Amounts are provisional operational figures.
  Filing and survey originals remain with their publishers. External links
  need a network connection. Digests where available allow later comparison
  but do not make the linked files part of the offline edition.
- [Coverage](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=coverage)
  counts displayed rows, topic-level period links and withheld periods.
  Links do not certify individual cells. Legacy change records include
  corrections and migrations with unknown dates. A missing year can mean
  that the archive has no observations.

## Preserve and reproduce

The shared fetcher and supplemental release importer preserve successful HTTP
response bodies before parsing. Requests may decompress transport encodings.
Capture URLs omit credentials, queries and fragments. Failed network attempts,
listing pages and historical files have no universal capture log. Do not add
private, licensed-only or authenticated content to the public workflow.
The update workflow preserves verified captures independently of data commits.
A failed source rolls its own data back. A failed capture push leaves a
seven-day recovery artifact when upload succeeds.

```sh
python -m pipeline.captures verify data/archive
python -m pipeline.captures restore data/archive records/RECORD_HASH.json recovered.html
```

These commands require at least one capture run. Verify the release host,
document identity, exact period, completeness and usage rights before accepting
a new source. Review conflicts and template failures manually. Preserve both
versions. Resolve a failed extraction in a new commit.

```sh
python -m pipeline.dashboard
python -m pipeline.edition verify _site
python -m pipeline.edition restore _site restored-edition
python -m pipeline.edition publisher-as-of restored-edition 2026-01-19
python -m pipeline.edition replay restored-edition
python tools/check_archive.py
```

The as-of command returns retail evidence published by the cutoff, including
all earlier releases in this edition. The reader also filters dated events by
record date and auto documents by publication date. Filings and coverage
show the current edition. To reconstruct what the archive held, replay the
edition saved at that time. Never backdate an interpretation or infer an
earlier capture from a publication date.

An edition contains the standalone HTML, SQLite database, vintage CSV and
checksum manifest. SQLite stores the full rendered dataset, including the city
panel, plus tables for series, observations, vintages, events, auto comparisons,
filings, edits and coverage. For example, inspect the printed values with

```sql
SELECT release_date, json_extract(record_json, '$.retail_mom_sa_pct') AS rate
FROM vintages WHERE reference_month = '2025-09' ORDER BY release_date;
```

Use a clean checkout when publishing. The manifest identifies Git HEAD and
hashes each artifact. Verify against an independently saved manifest. SQLite
files can vary across library versions. The deployment workflow retains a
build artifact for 90 days. Store published editions separately for long-term
recovery. Restore into a new empty directory, check the files, then test the
restored page offline. Roll back by publishing a reviewed revert or a verified
earlier edition and retain the superseded one.

## Recursive self-improvement log

1. Baseline `9d0042d` rejected an older insertion. A reviewed Finance Ministry
   release for September 2023 restored six year-to-date amounts and rates,
   plus a five-tax sum of 13,862 in units of 100 million yuan. Land transfer
   revenue is excluded. The source manifest, reviewed URL index and immutable
   release are separate inputs. Run `python -m pipeline.fiscal_replay` in a
   clean working copy to reconcile reviewed omissions.
2. An independent evaluator removed June 2025 from a copy. The new importer
   restored the six amounts, rates and derived 9,753, preserved combined months
   and accepted the subsequent normal refresh. The tests check repeat replay.
3. The retail baseline through 2026-12-15 contains 365 cells, 28 releases,
   42 reference months and 15 changes of sign across nine months. Conflicting
   copies and malformed tables stop the build. Earlier unsupported templates
   are outside this reconstruction.
4. Run `python -m pipeline.tests.test_archive_benchmark` for per-class results.
   Fixture SHA-256 is `cd2dc9f6eac7e57e2bf1e3d484d8bcc792c3011adf102cbde18837037e692316`.
   The 13 archive controls and 47 synthetic cases scored 36/36 development
   and 24/24 challenge with ten expected abstentions. There was no positive
   suspension in the challenge split. These are disclosed regression cases.
   Rotate the challenge with unseen releases and a positive suspension before
   claiming another improvement.

Longer history remains a series-by-series migration. Reconcile batches of at
most ten, observe two real publication cycles, restore the preceding edition
and run the five-reader comprehension study before replacing any legacy view.
Browser tests measure behavior only. Automated monitoring of all publisher
statements and a complete schedule of expected releases remain future work.
