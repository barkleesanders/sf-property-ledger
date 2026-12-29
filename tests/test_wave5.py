#!/usr/bin/env python3
"""Wave 5 tests — run against the REAL ledger indexes (no mocks).

Usage:  python3 repo/tests/test_wave5.py
Exit 0 = all pass. Exit 3 = SKIPPED-DATA-MISSING: the data-independent
checks passed but no data or indexes exist, so the rest did not run.
The store loads once (~17s); keep additions cheap.
"""

import hashlib
import json
import os
import subprocess
import sys
import time

# Repo root derived from this file's location (repo/tests/test_wave5.py),
# not a hardcoded VM path — the suite must run identically from the VM
# working tree and the Mini canonical clone. On the VM this resolves to
# exactly the path that was previously hardcoded.
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

from sfledger import queries  # noqa: E402
from sfledger.models import RC_DISCLAIMER  # noqa: E402
import data_gate  # noqa: E402  (tests/data_gate.py)

MISSING_DATA = data_gate.missing_data(REPO)

FAILURES = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, detail)
    if not cond:
        FAILURES.append(name)


def prov_ok(d):
    p = d.get("provenance", {})
    ds = p.get("datasets", [])
    return (len(ds) == 4 and all("snapshot_sha256_16" in x for x in ds)
            and bool(p.get("generated_at")))


# ------------------------------------------- store path portability (2026-10-27)
# store.py must derive its index location from its own file location, not a
# hardcoded VM path — otherwise the CLI/MCP throw IndexNotBuilt on any clone
# not mounted at ~/workspace/goals/sf-property-verification-ledger (proven on
# the Mini clone 2026-10-17).
from sfledger import store as store_mod  # noqa: E402

check("store REPO_DIR derived from file location",
      os.path.realpath(store_mod.REPO_DIR) == os.path.realpath(REPO),
      store_mod.REPO_DIR)
check("store DATA5 inside this repo",
      os.path.realpath(store_mod.DATA5)
      == os.path.realpath(os.path.join(REPO, "sfledger", "indexes")),
      store_mod.DATA5)
with open(os.path.join(REPO, "sfledger", "store.py"), encoding="utf-8") as _f:
    _store_src = _f.read()
check("store.py has no hardcoded VM goal path",
      "workspace/goals/sf-property-verification-ledger" not in _store_src)

# --------------------------------- data-dir resolution (2026-10-31)
# queries.py / build_indexes.py must resolve the out-of-repo data directory
# through sfledger.data_dir (env -> sibling data/ -> VM default), never a
# hardcoded VM path, and surface the choice in provenance — on a clone
# without data, coverage/wave-status used to silently degrade to empty.
from sfledger import build_indexes as build_mod  # noqa: E402
from sfledger import data_dir as data_dir_mod  # noqa: E402

for _mod_name in ("queries.py", "build_indexes.py"):
    with open(os.path.join(REPO, "sfledger", _mod_name), encoding="utf-8") as _f:
        check(f"{_mod_name} has no hardcoded VM goal path",
              "workspace/goals/sf-property-verification-ledger" not in _f.read())
_dd = data_dir_mod.data_dir_info()
if not MISSING_DATA:
    check("data_dir resolves to an existing directory on this layout",
          _dd["exists"] and os.path.isdir(_dd["data_dir"]), str(_dd))
check("build_indexes data paths derive from resolved data_dir",
      build_mod.DATA_DIR == _dd["data_dir"]
      and build_mod.PARCELS == os.path.join(_dd["data_dir"], "wave2",
                                            "8jwb-2stv.snapshot.jsonl")
      and os.path.realpath(build_mod.REPO_DIR) == os.path.realpath(REPO),
      build_mod.DATA_DIR)
_env_info = data_dir_mod.data_dir_info(
    environ={"SFLEDGER_DATA_DIR": "/tmp/sfledger-no-such-data"})
check("data_dir env override wins and surfaces missing dir",
      _env_info["source"] == "env:SFLEDGER_DATA_DIR"
      and _env_info["data_dir"] == "/tmp/sfledger-no-such-data"
      and _env_info["exists"] is False, str(_env_info))
try:
    data_dir_mod.require_data_dir(
        environ={"SFLEDGER_DATA_DIR": "/tmp/sfledger-no-such-data"})
    _raised = False
except data_dir_mod.DataDirNotFound:
    _raised = True
check("require_data_dir fails loudly on missing dir", _raised)

# --------------------------------- wave3/wave4 data-dir resolution (2026-11-03)
# link/link_wave3.py and audit/audit_wave4.py must resolve their snapshot
# inputs/outputs through the same sfledger.data_dir resolver instead of a
# hardcoded VM goal root — the follow-up logged 2026-10-31.
import importlib.util as _ilu  # noqa: E402


def _load_wave_script(rel_path, mod_name):
    _spec = _ilu.spec_from_file_location(mod_name, os.path.join(REPO, rel_path))
    _mod = _ilu.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    return _mod


for _wave_rel in ("link/link_wave3.py", "audit/audit_wave4.py"):
    with open(os.path.join(REPO, _wave_rel), encoding="utf-8") as _f:
        check(f"{_wave_rel} has no hardcoded VM goal path",
              "workspace/goals/sf-property-verification-ledger" not in _f.read())
_link_mod = _load_wave_script("link/link_wave3.py", "link_wave3_under_test")
check("link_wave3 data paths derive from resolved data_dir",
      _link_mod.DATA_DIR == _dd["data_dir"]
      and _link_mod.PARCELS == os.path.join(_dd["data_dir"], "wave2",
                                            "8jwb-2stv.snapshot.jsonl")
      and _link_mod.RENTB == os.path.join(_dd["data_dir"], "wave1",
                                          "gdc7-dmcn.snapshot.jsonl")
      and _link_mod.OUT == os.path.join(_dd["data_dir"], "wave3")
      and os.path.realpath(_link_mod.REPO_DIR) == os.path.realpath(REPO),
      _link_mod.DATA_DIR)
_audit_mod = _load_wave_script("audit/audit_wave4.py", "audit_wave4_under_test")
check("audit_wave4 data paths derive from resolved data_dir",
      _audit_mod.DATA_DIR == _dd["data_dir"]
      and _audit_mod.PARCELS == os.path.join(_dd["data_dir"], "wave2",
                                             "8jwb-2stv.snapshot.jsonl")
      and _audit_mod.LINK == os.path.join(_dd["data_dir"], "wave3",
                                          "linkage.jsonl")
      and _audit_mod.OUT == os.path.join(_dd["data_dir"], "wave4")
      and os.path.realpath(_audit_mod.REPO_DIR) == os.path.realpath(REPO),
      _audit_mod.DATA_DIR)

# ------------------------------------------------- data-missing boundary
# Everything above needs no data. Everything below needs snapshots/indexes.
if MISSING_DATA:
    print()
    if FAILURES:
        print("FAILURES:", FAILURES)
        sys.exit(1)
    print(data_gate.skip_report("wave5", MISSING_DATA, REPO))
    sys.exit(data_gate.SKIP_EXIT)

# ------------------------------------------------------------- known fixtures

t0 = time.time()
r = queries.lookup_address("329 FULTON ST")
check("address t-block found", r["found"])
check("address tiers wave3", r["tiers_present"] == ["verified_parcel_key"],
      str(r["tiers_present"]))
blklots = {m["parcel"]["blklot"] for m in r["matches"] if m["parcel"]}
check("address t-block parcels", all(b.startswith("0792T") for b in blklots),
      f"{len(blklots)} blklots")
check("address provenance", prov_ok(r))
check("provenance surfaces resolved data_dir",
      r["provenance"].get("data_dir") == _dd["data_dir"]
      and r["provenance"].get("data_dir_exists") is True
      and bool(r["provenance"].get("data_dir_source")),
      str(r["provenance"].get("data_dir")))

r = queries.lookup_parcel("0189001A")
p = r["parcel"]
check("parcel found", r["found"] and p["blklot"] == "0189001A")
check("parcel active", p["active"] is True)
check("parcel neighborhood", p["analysis_neighborhood"] == "Nob Hill")
check("parcel address", r["addresses"]["base_addresses_sample"] == ["1355 TAYLOR ST"],
      str(r["addresses"]["base_addresses_sample"]))
check("parcel block filings labeled", r["block_filings"]["scope"] == "block-level only"
      and r["block_filings"]["filing_count"] == 452)
check("parcel provenance", prov_ok(r))

# slash-form normalization resolves the same parcel
r2 = queries.lookup_parcel("0189/001A")
check("parcel slash form", r2["found"] and r2["parcel"]["blklot"] == "0189001A")

# ------------------------------------------------------- hard semantic rules

r = queries.rent_control_evidence("329 FULTON ST")
check("rc disclaimer verbatim", r.get("disclaimer") == RC_DISCLAIMER)
check("rc tier reported", r.get("tier") == "reported")
check("rc block scope", r["block"]["scope"] == "block-level filing evidence only")
blk = r["block"]
check("rc block payload has no parcel/address keys",
      not any(k in blk for k in ("blklot", "parcel_number", "eas_fullid", "address")))
check("rc provenance", prov_ok(r))

r = queries.rent_control_evidence("0189001A")
check("rc parcel query", r["found"] and r["resolved"]["blklot"] == "0189001A"
      and r["disclaimer"] == RC_DISCLAIMER)

g = queries.filing_gap(limit=5)
check("gaps total sane", g["zero_filing_blocks_total"] > 1000,
      str(g["zero_filing_blocks_total"]))
check("gaps tier gap", all(x["tier"] == "gap" for x in g["gaps"]))
check("gaps ranked desc", all(g["gaps"][i]["gap_score"] >= g["gaps"][i + 1]["gap_score"]
                              for i in range(len(g["gaps"]) - 1)))
check("gaps limitation honest", "pre-1979" in g["limitation"] and "cannot be verified"
      in g["limitation"])
check("gaps disclaimer", g["disclaimer"] == RC_DISCLAIMER)

gn = queries.filing_gap(neighborhood="Nob Hill", limit=3)
check("gaps neighborhood filter",
      all(any("nob hill" in n.lower() for n in x["neighborhoods"]) for x in gn["gaps"]),
      str([x["block_num"] for x in gn["gaps"]]))

c = queries.coverage_report()
check("coverage crosscheck agrees", c["denominator_crosscheck"]["agree"] is True)
check("coverage pct sane",
      abs(c["parcels"]["pct_active_with_verified_address"] - 91.6) < 0.05)
check("coverage tiers present",
      c["unmatched_queues"]["no_parcel_key"] == 120242
      and c["unmatched_queues"]["orphan_parcel_numbers"] == 1029)
check("0253T gap derived from audit (not hardcoded)",
      c["unmatched_queues"]["tblock_0253T_gap_addresses"] == 1004)

# ---- edge cases: retired parcels, orphan identifiers, T-blocks ----
rt = queries.lookup_parcel("3537059")
check("retired parcel found+inactive",
      rt["found"] is True and rt["parcel"]["active"] is False
      and rt["parcel"]["blklot"] == "3537059")
re_ = queries.explain("3537059")
check("retired parcel explain caveat",
      any("Retired parcels" in x for x in re_["caveats"]),
      str(re_["caveats"]))

oa = queries.lookup_address("1501 GREAT HWY")
check("orphan parcel_number tier",
      oa["found"] is True and "unmatched_orphan" in oa["tiers_present"],
      str(oa["tiers_present"]))

tb = queries.lookup_parcel("0452T044H")
check("t-block parcel found",
      tb["found"] is True and tb["parcel"]["block_num"] == "0452T")
tbrc = queries.rent_control_evidence("0452T044H")
check("t-block rc resolves block-level",
      tbrc["found"] is True
      and tbrc["resolved"]["block_num"] == "0452T"
      and tbrc["block"]["scope"] == "block-level filing evidence only")

w = queries.wave_status()
w1 = w["waves"][0]["datasets"][0]
# 2026-09-29 REPAIR 1 reconciled the +114 drift through the harvester
# (expected_rows 551244 -> 551358); the honest post-repair state is zero
# drift, matched. Pin it so any future drift regression is caught.
check("wave1 drift reconciled honestly",
      w1["rows_match_expected"] is True and w1["row_drift"] == 0
      and w1["rows"] == 551358 and w1["expected_rows"] == 551358,
      f"rows={w1['rows']} expected={w1['expected_rows']}")
check("wave1 note reflects reconciled state",
      "expected_rows is stale" not in w["waves"][0]["note"]
      and "reconciled" in w["waves"][0]["note"]
      and "CURRENT DRIFT" not in w["waves"][0]["note"],
      w["waves"][0]["note"][:90])
check("wave2 reconciled",
      all(d["rows_match_expected"] for d in w["waves"][1]["datasets"]))
check("wave5 complete", w["waves"][4]["status"] == "complete"
      and bool(w["waves"][4]["build_finished_at"]))

e = explain_ = queries.explain("1000 PINE ST #3052 O")
check("explain orphan caveat",
      any("0253T" in x for x in explain_["caveats"]),
      str(explain_["caveats"]))
check("explain disclaimer", explain_["disclaimer"] == RC_DISCLAIMER)

r = queries.lookup_address("ZZZQQQ NOT A STREET 999")
check("not-found shape",
      r["found"] is False and isinstance(r["suggestions"], list))

print(f"query tests took {time.time() - t0:.1f}s (incl. store load)")

# ------------------------------------------------------------- CLI: all seven

CLI = os.path.join(REPO, "cli", "sfledger")
CMDS = [
    ["address", "329 FULTON ST"],
    ["parcel", "0189001A"],
    ["rc", "329 FULTON ST"],
    ["gaps", "--limit", "3"],
    ["coverage"],
    ["waves"],
    ["explain", "0189001A"],
]
for cmd in CMDS:
    t0 = time.time()
    pr = subprocess.run([CLI] + cmd, capture_output=True, text=True, timeout=180)
    try:
        d = json.loads(pr.stdout)
        ok = pr.returncode == 0 and isinstance(d, dict)
    except json.JSONDecodeError:
        ok = False
    check("cli " + " ".join(cmd[:2]), ok, f"{time.time() - t0:.0f}s rc={pr.returncode}")

# ------------------------------------------------------------- MCP: list+call

t0 = time.time()
# A real filing unique_id from the built indexes, for the filing_by_id call.
with open(os.path.join(REPO, "sfledger", "indexes", "blocks.idx.json"),
          encoding="utf-8") as _bf:
    _blocks_idx = json.load(_bf)
_SOME_UID = str(next(bd["sample_filings"][0]["unique_id"]
                     for bd in _blocks_idx.values() if bd["sample_filings"]))
del _blocks_idx
frames = [
    {"jsonrpc": "2.0", "id": 1, "method": "initialize",
     "params": {"protocolVersion": "2024-11-05", "capabilities": {},
                "clientInfo": {"name": "t", "version": "0"}}},
    {"jsonrpc": "2.0", "method": "notifications/initialized"},
    {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
     "params": {"name": "rent_control_evidence",
                "arguments": {"query": "0189001A"}}},
    {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
     "params": {"name": "filing_by_id",
                "arguments": {"unique_id": _SOME_UID}}},
]
inp = "".join(json.dumps(f) + "\n" for f in frames)
pr = subprocess.run([sys.executable, os.path.join(REPO, "mcp", "server.py")],
                    input=inp, capture_output=True, text=True, timeout=240)
outs = {}
for line in pr.stdout.splitlines():
    try:
        m = json.loads(line)
    except json.JSONDecodeError:
        continue
    if "id" in m and "result" in m:
        outs[m["id"]] = m["result"]
tools = [t["name"] for t in outs.get(2, {}).get("tools", [])]
check("mcp tools/list 8 tools", len(tools) == 8 and "filing_by_id" in tools,
      str(tools))
d = json.loads(outs[3]["content"][0]["text"])
check("mcp rc call", d["found"] and d["disclaimer"] == RC_DISCLAIMER
      and d["block"]["scope"] == "block-level filing evidence only")
d = json.loads(outs[4]["content"][0]["text"])
check("mcp filing_by_id call", d["found"] and d["disclaimer"] == RC_DISCLAIMER
      and d["filing"]["unique_id"] == _SOME_UID
      and d["scope"] == "block-level filing evidence only")
print(f"mcp test took {time.time() - t0:.0f}s")

# ------------------------------------------------------------- read-only data

# Wave 5 must never rewrite the Waves 1-4 snapshots it reads: the snapshot
# bytes hashed at index-build time must be unchanged. Content-hash, not
# mtime — the 2026-09-29 REPAIR 1 (wave1 manifest refresh) and REPAIR 2
# (wave4 audit rerun) legitimately touched manifests/logs after the index
# build without changing any snapshot row the indexes were built from; an
# mtime guard cannot tell a legitimate repair from a silent rewrite.
bm = queries.get_store().build_manifest
for name, spec in sorted(bm.get("inputs", {}).items()):
    h = hashlib.sha256()
    with open(spec["path"], "rb") as f:
        for chunk in iter(lambda: f.read(8 << 20), b""):
            h.update(chunk)
    check(f"input snapshot unchanged: {name}", h.hexdigest() == spec["sha256"],
          f"{spec['path']} pinned={spec['sha256'][:16]}...")

print()
if FAILURES:
    print("FAILURES:", FAILURES)
    sys.exit(1)
print("ALL WAVE5 TESTS PASS")
