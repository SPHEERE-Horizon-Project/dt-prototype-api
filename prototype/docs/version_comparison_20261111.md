# October distribution versus current prototype — 11 November 2026

> Comparison snapshot: the source/size claims below describe the state before the subsequent LCC/LCA/MCI spreadsheet input feature on 11 November 2026. The current package also includes two characterisation workbooks, their reader/runner and 27 additional tests. See [the input guide](asset_characterisation.md) and [current validation](validation_status.md).

## What was compared

The folder `2026_10_26_DT-Prototype/` contains two ZIP files, not an extracted
source checkout: `GitHub_upload.zip` and `DT_Prototype_validation_archive.zip`.
The root `2026_10_26_DT-Prototype.zip` wraps those same two files.

The older executable source is inside `GitHub_upload.zip`, under `GitHub_upload/`.
It was compared directly with the current source derived from the cleaned
`2026_09_23_DT-Prototype` working tree. Folder dates are not version identifiers:
the September-named folder contains the November features. Both package metadata
files still say 0.5.1, so source manifests/dates distinguish these revisions.
The October publication manifest identifies source commit `adda077`.

## Why the size is different

| Item | Compressed / on-disk size | Expanded content | Meaning |
|---|---:|---:|---|
| October `GitHub_upload.zip` | 4.90 MiB | 14.29 MiB, 415 files | Older source, three unshaded workbooks and selected reports |
| October validation ZIP | 37.67 MiB | 74.66 MiB, 526 files | Historical numerical, hourly and native Excel verification evidence |
| October folder, containing both ZIPs | 42.57 MiB | These two archives | Most bytes are validation evidence, not solver code |
| Outer October ZIP | 42.33 MiB | Both ZIP files | Another packaging layer, not additional functionality |
| Current source before adding monthly workbooks | 1.66 MiB ZIP | 9.47 MiB, 370 files | Complete current runtime/tests/guides with limited reference fixtures |
| Six current monthly workbooks | 4.93 MiB combined | Six XLSX files | Three unchanged unshaded baselines plus three shaded editions |
| Current publication with workbooks | See final artifact record | Approximately 14.5 MiB | Current source plus all six workbook companions and compact evidence |

The older upload's three monthly workbooks occupy only 2.35 MiB expanded.
They are not the main reason the October folder is about 42.6 MiB: its separate
validation archive accounts for 37.7 MiB. The old upload also retains 3.19 MiB
of selected reports, compared with the smaller runtime fixture set in the
initial current source candidate.

The entire `src/` tree increased from approximately 0.945 MiB to 1.053 MiB.
Most disk usage is inputs, workbooks, reports, environments or generated runs.
The 2.24 GiB working prototype includes local runtimes, Git history and retained
studies, and should not be compared directly with a compressed upload ZIP.

## Functional differences

| Area | October software | Current software | Nature of change |
|---|---|---|---|
| Main thermal methods | Dynamic 5R1C/7R2C, Monthly_SS, Monthly_SS_simplified and Monthly_SS_VBDD already present | Same four families; same RC network families | Evolution of existing methods, not replacement with new solvers |
| Basic input routes | GeoJSON and normalized CSV inputs, examples and cadastral tools | Adds compact setup recipes, automated preparation and rectangle/L/H/T/U/courtyard generation | Mainly input preparation and geometry generation; older GeoJSON could already describe polygonal footprints |
| Zoning | Existing single-zone and legacy upper/lower conventions; independent sums/collapsed alternatives | Explicit 1/2/3 floor groups, middle-zone support, group elevations and retained interface mass | Geometry/assignment changes with physical effects on surfaces and capacity; zones remain uncoupled |
| Execution | Individual runners and the existing forward/reuse/inverse/assessment pipeline | Adds ordered CSV studies, private input snapshots, per-job status, verified resume and pair-comparison assertions | Workflow and reproducibility; not a new parallel solver |
| Solar/shading | Fixed glazing-shading coefficients; no migrated mutual urban shading | Shared direct-beam visibility for obstacles/self-shading, seasonal window factors and consistent thermal/PV/solar-thermal inputs | New physical preprocessing and changes to solar-gain calculation paths |
| Moisture | Basic dynamic latent/AHU calculations already existed; monthly latent balance was an extension point | Shared optional monthly moisture, explicit schedules/services, revised dynamic humidity/AHU treatment and water/energy residuals | Actual calculation functionality and corrections, not only additional input fields |
| Cooling edge cases | Positive-loss flooring and older simplified utilisation evaluation | Inward heat gains retained when cooling heat transfer is negative; stable small-ratio/zero handling | Genuine changes to monthly cooling calculations in affected conditions |
| Energy conversion | Shared efficiencies/COPs, carrier allocation, PV/solar heat and impacts already present | Adds explicit humidification/dehumidification service routing and associated coil/plant accounting | Existing conversion methods extended to new demands |
| Inverse analysis | Monthly 5P and isolated OpenDSM billing/hourly backends already present | Adds optional humidity-sensitive signature features; original five-parameter fitter remains unchanged | Additional fitting features and data/validation handling |
| Assessments | Quantity preparation, imported LCC/LCA/MCI aggregation and standalone calculators already present | Same core Assessment source; optional tools renamed to standalone/ | Primarily organization/documentation in this area |
| Documentation and verification | Older guides, original workbook editions and recorded 503 tests plus 3 subtests | Setup/study/shape/moisture/shading guides and 721 tests plus 3 subtests | More explicit workflow, feature and regression evidence; test counts are not accuracy rankings |

## Was most work done at input level?

Much of the visible extension is preparation, geometry and orchestration. The
new `preparation.py` and `study.py` alone add 768 lines, and the main sensible
solver families were not rewritten. Of 116 existing production Python files,
78 remain byte-identical; 38 differ and five new Python modules were added.
No existing production Python module was removed.

However, classifying all shared/preprocessing changes as input handling would
miss new physics. Two new shared modules implement moisture (277 lines) and
geometric shading (273 lines). Other changes modify AHU water/enthalpy treatment,
cooling demand, solar gains, latent-energy conversion and optional inverse features.
Textual additions total 1,922 lines, with 116 removed, after normalizing line endings.
About 78% of additions are in common/shared and preparation/study modules, but
that category includes those new physical calculations. Line counts are a code
organization measure, not a measure of scientific importance or authoring effort.

The distinction is:

1. New ways to create, assign and run inputs.
2. New physical quantities prepared for existing solvers, especially shading and moisture.
3. Targeted changes inside existing calculation/control paths.

For example, in the corrected Monthly_SS hot-weather branch, a negative cooling
heat-transfer term represents heat entering the building. It must contribute to
cooling demand rather than disappear behind a tiny positive-loss floor.
Illustratively, 100 kWh of gains plus 30 kWh of inward transfer requires 130 kWh
of cooling on that branch. This is a calculation correction, not a new input form.
The corresponding VBDD/simplified cooling paths also received edge-case handling.

My earlier statement that algorithms were preserved referred to the cleanup and
naming operations. It did not mean that no calculations changed between October
and November. Likewise, unchanged results on legacy examples do not prove that
all new/edge scenarios must have unchanged results.

## What demonstrably stayed the same

Examples of byte-identical files include the shared weather preprocessing,
Dynamic_RC systems implementation, the existing pipeline orchestrator and the
original monthly five-parameter fitter. The entire eight-file Assessment package
is byte-identical. The principal sensible RC solver families and monthly-method
boundaries remain recognizable, while the added/changed loads and optional
physics extend their application.

The three unshaded workbooks inside the older upload are byte-identical to the
current retained baselines. On 11 November, all six current workbook editions
were recalculated read-only in Excel, and 83,640 stored reference values were
compared with fresh current-source Python results with zero mismatches. That
supports preservation of the original five-building sensible/energy cases.
It does not qualify the workbooks for every newer shape, three-zone or moisture
scenario, or establish better measured-building accuracy.

## Workbook-inclusive GitHub publication

All six verified workbook binaries are now included without byte changes:

```text
spreadsheets/
  DT_Prototype_Monthly_SS_Energy.xlsx
  DT_Prototype_Monthly_SS_simplified_Energy.xlsx
  DT_Prototype_Monthly_SS_VBDD_Energy.xlsx
  shading_20261105/
    DT_Prototype_Monthly_SS_Energy.xlsx
    DT_Prototype_Monthly_SS_simplified_Energy.xlsx
    DT_Prototype_Monthly_SS_VBDD_Energy.xlsx
  WORKBOOK_MANIFEST.json
  README.md
```

Compact native Excel, preservation and current verification records accompany
them. Full hourly result trees, environments, temporary authoring dumps and the
large historical cell-by-cell comparison CSV remain outside the source package.
The workbooks' frozen source-hash labels and feature-scope limits remain disclosed.
The old October archives were left unchanged; the current publication ZIP was
updated. Existing licence/provenance requirements still apply before publication.

## Verification method and limits

The comparison reads the October ZIP directly and compares actual source bytes,
Python ASTs (excluding docstrings), normalized-line textual differences and
individual functions/classes. AST differences also include labels and aliases;
they are not automatically equation changes. Representative calculation diffs
were inspected directly before making the distinctions above.

No fresh execution or performance benchmark of the October software was conducted
for this comparison. Its test count is the recorded distribution claim. The
current 724-record regression run and workbook checks are the fresh evidence
from the preceding naming/workbook verification. This task adds binary/document
assets without changing runtime source or workbook formulas, so those checks
were reused and all delivered file hashes/local links rechecked.

Detailed source inventories and diffs are retained in
`outputs/version_comparison_20261111/` in the parent workspace.
