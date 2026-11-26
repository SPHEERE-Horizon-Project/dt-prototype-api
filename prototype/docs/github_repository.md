# Minimal repository design

This source candidate keeps the complete current modelling functionality and
its existing regression suite. A smaller runtime-only copy could omit tests
and development tools, but would be harder to maintain and would save little.
Cutting model families is a separate product decision and was not performed.

Required runtime source is `src/`, `pyproject.toml`, licensing/attribution and
the root `comparison_report.md`, which the energy-reporting workflow uses as
a historical reconciliation input. The embedded Monthly_SS_simplified golden CSVs are retained.

The recommended maintainable repository additionally keeps examples, runners,
tests, current methodology/usage documents, versioned dependency files,
schema/evidence tooling and CI. The standalone calculators are small and are
included because their tests are part of the configured suite. Their benchmark
workbooks are verification fixtures. The monthly workbook companions are also
included, with compact evidence, as model documentation.

Do not add local environments, caches, generated studies, extracted releases,
workbook construction dumps, large historical validation trees or old `.git`
objects. Preserve those separately as curated evidence. This candidate has no
Git history and is derived directly from the cleaned prototype; it does not
reuse the outdated sibling `GitHub_upload` folder.

Original source, tests, configurations and scientific inputs are copied byte for
byte. The README and distribution guidance are specific to this package.
Markdown references to intentionally omitted evidence are explicitly labelled
and linked to the evidence index. The package record of 11 November 2026
(`PUBLICATION_MANIFEST.json` and `PACKAGE_VALIDATION.json`) is kept unchanged in
[reports/package_20261111](../reports/package_20261111/README.md); it describes that
package, not the present files. The per-file hashes of a release are written by
`scripts/build_source_release.py` (`SOURCE_RELEASE_MANIFEST.json`, see
[release/CI](release_and_ci.md)).

Publish the extracted folder's contents as the repository root, with hidden
configuration files included. The accompanying ZIP is a convenient transfer
artifact, not an already-created Git repository. Before publishing, resolve
[existing redistribution gaps](publication_readiness.md).

The compact tree also retains reports/shared_energy/manifest.json and
energy_monthly.csv as monthly regression fixtures. These two original files
are required by inverse examples/tests; the large hourly case tree is excluded.

`spreadsheets/` holds 18 workbooks: three editions (v0.7.0, the current one, and the
historical v0.6.0 and v0.5.1), each with the three monthly companions (Monthly_SS,
Monthly_SS_simplified, Monthly_SS_VBDD), unshaded and shaded. v0.7.0 is in
`spreadsheets/v0.7.0/`, v0.6.0 in `spreadsheets/v0.6.0/`, v0.5.1 in the folder root
(unshaded) and `spreadsheets/shading_20261105/` (shaded); see the
[workbook index](../spreadsheets/README.md). `spreadsheets/WORKBOOK_MANIFEST.json`
records their hashes without changing the frozen files. Full hourly evidence and the
large historical native-Excel comparison CSV remain outside the source package.
