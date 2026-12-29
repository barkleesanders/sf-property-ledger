#!/usr/bin/env python3
"""Regression checks for the DATA-MISSING path of the canonical runner.

Works on throwaway copies of the repo with HOME redirected, so the result
is the same whether or not the real data is present on this machine.

Usage:  python3 tests/test_data_gate.py
Exit 0 = all pass.
"""

import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
sys.path.insert(0, os.path.join(REPO, "tests"))

import data_gate  # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILURES.append(name)


def make_clone(root):
    clone = os.path.join(root, "repo")
    shutil.copytree(REPO, clone, ignore=shutil.ignore_patterns(
        ".git", "node_modules", "indexes", "__pycache__"))
    return clone


def run(clone, *args, **extra_env):
    env = {k: v for k, v in os.environ.items() if k != "SFLEDGER_DATA_DIR"}
    env["HOME"] = os.path.join(os.path.dirname(clone), "home")
    env.update(extra_env)
    p = subprocess.run([sys.executable] + list(args), cwd=clone, env=env,
                       capture_output=True, text=True, timeout=240)
    return p.returncode, p.stdout + p.stderr


def scenario(label, setup, expect_rc, expect_skip, extra_env=None):
    with tempfile.TemporaryDirectory() as root:
        clone = make_clone(root)
        setup(root, clone)
        rc, out = run(clone, "tests/run_tests.py", "wave5",
                      **(extra_env or {}))
        check(label,
              rc == expect_rc
              and ("SKIPPED-DATA-MISSING" in out) == expect_skip
              and "ALL SUITES PASS" not in out,
              f"rc={rc}\n{out[-1500:]}")
        return out


def nothing(root, clone):
    pass


def empty_data_dir(root, clone):
    os.mkdir(os.path.join(root, "data"))


def dangling_data_link(root, clone):
    os.symlink(os.path.join(root, "gone"), os.path.join(root, "data"))


def corrupt_index(root, clone):
    os.makedirs(os.path.join(clone, "sfledger", "indexes"))
    with open(os.path.join(clone, "sfledger", "indexes", "parcels.idx.json"),
              "w", encoding="utf-8") as f:
        f.write("{not json")


def static_regression(root, clone):
    with open(os.path.join(clone, "sfledger", "store.py"), "a",
              encoding="utf-8") as f:
        f.write("# workspace/goals/sf-property-verification-ledger\n")


out = scenario("no data, no indexes: skipped, exit 3", nothing, 3, True)
check("skip names exact missing paths and remediation",
      os.path.join("data", "wave4", "audit.json") in out
      and os.path.join("indexes", "parcels.idx.json") in out
      and "Remediation:" in out, out[-1500:])
check("data-independent checks still run",
      "PASS store.py has no hardcoded VM goal path" in out, out[-1500:])
scenario("empty data dir: fails, not skipped", empty_data_dir, 1, False)
scenario("dangling data symlink: fails, not skipped",
         dangling_data_link, 1, False)
scenario("corrupt index: fails, not skipped", corrupt_index, 1, False)
scenario("SFLEDGER_DATA_DIR override to nowhere: fails, not skipped",
         nothing, 1, False, {"SFLEDGER_DATA_DIR": "/tmp/sfledger-no-such-data"})
scenario("static failure with data missing still fails",
         static_regression, 1, False)

with tempfile.TemporaryDirectory() as root:
    repo = os.path.join(root, "repo")
    os.makedirs(os.path.join(repo, "sfledger"))
    os.mkdir(os.path.join(root, "data"))
    check("data present: gate stays out of the way",
          data_gate.missing_data(repo, environ={}) is None)

print()
if FAILURES:
    print("FAILURES:", FAILURES)
    sys.exit(1)
print("ALL DATA GATE TESTS PASS")
