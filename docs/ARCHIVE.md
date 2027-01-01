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

## Evidence replay against c858e58

[Review 3,207 checks](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=coverage&proof=1)
or [inspect the 66 monthly tax records](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=coverage&proof=tax).
The two lists overlap. SQLite tables `evidence_review` and `fiscal_monthly`
retain the same results and sources as the CSV downloads.

The previous independent warning queue is frozen in `data/archive/evidence-c858e58.csv`.
For national database checks that originally omitted field names, the stored
index or rate is checked in its own period. For industrial production, the
audit previously checked the same observation twice. Retain both requested
scopes, using the respective monthly and cumulative indicator IDs.

| Decision | Checks | Interpretation |
| --- | ---: | --- |
| Exact | 3,081 | Same period, field and numeric value |
| Published precision | 4 | October 2013 cumulative retail amounts agree to whole CNY 100 million |
| Scope corrected | 110 | 55 tax amounts and 55 growth rates are monthly |
| No standalone release | 12 | NBS publishes January and February industrial data together |

The 11 monthly totals sum five verified taxes per month. Cumulative values
remain blank for those tax rows. The land-transfer section reports its own
period. The first caliber in the catalog drives headlines, so historical monthly
entries cannot replace the latest cumulative release. Earlier rows and source
tags are preserved in `data/archive/scope-history.json`.

The 2026 food index includes dining out in the category name. Before 2026
the archived index was labelled food, tobacco and liquor. The year-specific
identifiers verify the observations without projecting the current label back.
The May 2013 rural database value of 2502.6 was independently recovered. The
release still says 2502. Neither document establishes why they differ.

The loan reader verifies balances and signed rates for 23 quarters. Eight
missing rows now contain 15 fields. The March 2022 development-loan report
describes a change in percentage points, so that YoY rate stays blank.
The year-end 2021 release links to a PDF. Its three balances and rates
were transcribed from section VI on page 4 and bound to the attachment hash.

### RSI replay

Run the exhaustive commands below and `python -m pytest -q`. The frozen
cohort is also checked during the publication build. Challenges change
geography, units, reporting dates, release IDs, period scope, table sections,
signed rates, evidence hashes and individual tax amounts. The initial run
exposed stale fiscal headlines after restoring historical monthly coverage.
The revised build resolves headlines from the preferred scope. Browser
tests verify that selecting a filter preserves the evidence panel and that
CSV exports include every matching page. A clean audit covers the examined
observations only. It cannot establish that every past release was preserved.

## Historical review against d1e8ee4

[Read the 103 checks](https://www.techdrafts.com/china-consumer-data-dashboard/#archive?tab=coverage&review=1)
or query the SQLite table `retail_review`. The original 88 flags comprise
84 exact matches and 4 amounts consistent with the whole units published.
The latter leave the decimal digits unconfirmed. All 88 values were retained.
January–February releases cover both months. The importer skips April 2018
because the English cumulative column ends in March.

Extending the check beyond the queue identified 13 automobile growth rates
and 1 amount requiring correction. November 2022 automobile sales growth
changed from +0.3% to −4.2%. The May 2013 rural series had 2502.6 in the
earlier import and 2502 in the release, in units of CNY 100 million.
The chart uses the release figure. The reason remains unknown. The edits
retain the earlier values and source tags. These are database changes,
not evidence of a revision by the publisher.

The SQLite table `backfill` lists the release URL and archive file for
each of 5,114 retail and 139 fiscal fields added, including additions to
existing rows whose earlier source tags remain in place. The 73 calculated
fields (22 monthly differences, 36 online shares and 15 five-tax sums) are
separate. Five 2019 land-transfer reports supply only cumulative growth.
The July 2019 [English](https://www.stats.gov.cn/english/PressRelease/201908/t20190816_1691653.html)
and [Chinese](https://www.stats.gov.cn/sj/zxfb/202302/t20230203_1900417.html)
tables agree on all four daily-goods fields. Their above-quota and
excluding-automobiles captions are reversed. The dashboard uses the Chinese
table. The English comparison is preserved separately from importer inputs.
A missing amount is never reconstructed from a published growth rate.
At that edition, 11 months were withheld across six series. The later
review above resolves their scope. Missing evidence for a value does not imply a missing observation.

### RSI checks

Freeze the queue before improving the matcher. Cross-check period, scope,
measure, units and duplicates with an independent reader. Run altered cases
for wrong dates, neighboring rows, swapped measures, signs and source tampering.
The wrong-year citation challenge caught a false pass. A dated citation
must now match both the release date and reporting period.

Run the following on a clean checkout. The retail command defaults to a dry
run. The fiscal command can fill missing rows. Both should find zero additions
on the accepted edition. Compare the independent check across all strata,
including gaps newly exposed by requiring the correct source document.

```sh
python -m pipeline.retail_history
python -m pipeline.fiscal_history
python -m pytest -q pipeline/tests/test_{retail_challenge,retail_history,fiscal_history}.py
python -m pipeline.build --out site-data
python -m pipeline.audit --site-data site-data --offline --samples-per-section 100000
```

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
