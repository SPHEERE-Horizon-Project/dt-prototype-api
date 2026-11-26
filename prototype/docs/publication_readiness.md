# Publication readiness

The local software package can be tested independently, but existing project
metadata does not establish clearance for all included material. These are
specific records already identified in LICENSE and THIRD_PARTY_NOTICES.md:

| Material | Existing record to complete |
|---|---|
| DT-Prototype contributions | Replace `[LEGAL COPYRIGHT HOLDER]` with the actual holder |
| Semi-stationary reference snapshot | Record complete licence text and authoritative upstream provenance |
| Preserved Monthly_SS_simplified | Obtain and record an upstream licence or written redistribution permission |
| Example Venice EPW | Record authorised source and redistribution terms, or replace/exclude it |

All are retained in this local candidate to preserve the current algorithms,
examples and tests. Excluding the weather file requires corresponding dataset
instructions and test inputs. Excluding Monthly_SS_simplified would remove the simplified
engine and needs explicit source/CLI/test changes; deleting a folder alone is
not a working alternative. No permissions or copyright-holder identity were
invented during cleanup.

The original EUReCA attribution and licence text remain included. OpenDSM is
installed separately rather than bundled as a runtime. This package has not
been uploaded or published.
