# Release evidence

The dated HTML files and source-specific manifests support the existing
parsers and audits. A second, different page captured on the same day gets
a content-hash suffix. Some older pages are decoded copies. Do not infer
their original response bytes or original fetch time from the filenames.

New release captures from the shared fetcher and supplemental importer use
`captures/records/<record-sha256>.json` and
`captures/blobs/<first-two-digits>/<body-sha256>`. Identical bodies share a
blob. Check mode for supplemental discovery does not create captures.

- `reader.json` holds reviewed events, original-document locators and auto comparisons.
- `issuer-*.json` holds filing references and extracted figures. Documents stay with the publishers.
- `fiscal/historical-index.json` lists reviewed additions for historical replay.

See [the archive guide](../../docs/ARCHIVE.md) for scope, checks and recovery.
