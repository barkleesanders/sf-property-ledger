"""Tell "the data was never supplied" apart from "the data is broken".

The Wave 1-4 snapshots live outside the repo and the Wave 5 indexes are
built from them; neither is committed, so a bare clone has none of it.
missing_data() reports that one case. Anything present, even partly or
wrongly (an empty data/ dir, a half-built indexes dir, a dangling symlink,
an explicit SFLEDGER_DATA_DIR override), returns None so the data-dependent
suite runs and fails loudly on its own.
"""

import os

from sfledger import data_dir

INDEX_FILES = ("parcels.idx.json", "eas.idx.json", "blocks.idx.json",
               "filings.idx.json", "manifest.json")

DATA_FILES = (
    "wave1/gdc7-dmcn.snapshot.jsonl",
    "wave1/gdc7-dmcn.manifest.json",
    "wave2/8jwb-2stv.snapshot.jsonl",
    "wave2/8jwb-2stv.manifest.json",
    "wave2/ramy-di5m.snapshot.jsonl",
    "wave2/ramy-di5m.manifest.json",
    "wave2/5mjj-njit.manifest.json",
    "wave3/linkage.jsonl",
    "wave3/stats.json",
    "wave4/audit.json",
)

SKIP_EXIT = 3  # "could not measure": neither pass (0) nor fail (1)


def missing_data(repo_dir, environ=None):
    """Exact missing paths if no data and no indexes exist at all, else None."""
    env = os.environ if environ is None else environ
    if env.get("SFLEDGER_DATA_DIR"):
        return None
    sibling = os.path.join(os.path.dirname(repo_dir), "data")
    indexes = os.path.join(repo_dir, "sfledger", "indexes")
    roots = (sibling, data_dir.VM_DEFAULT_DATA_DIR, indexes)
    if any(os.path.lexists(p) for p in roots):
        return None
    return ([os.path.join(sibling, f) for f in DATA_FILES]
            + [data_dir.VM_DEFAULT_DATA_DIR]
            + [os.path.join(indexes, f) for f in INDEX_FILES])


def skip_report(suite, paths, repo_dir):
    build = os.path.join(repo_dir, "sfledger", "build_indexes.py")
    return "\n".join(
        [f"SKIPPED-DATA-MISSING {suite}: the data-dependent checks were NOT "
         "run and are NOT passed."]
        + [f"  missing: {p}" for p in paths]
        + ["Remediation: place the Wave 1-4 data/ directory next to the repo "
           "clone (or set SFLEDGER_DATA_DIR to it), then run: "
           f"python3 {build} and rerun the tests."])
