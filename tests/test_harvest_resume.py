#!/usr/bin/env python3
"""Resume-safety checks for harvest/socrata_harvest.py (stdlib only).

The harvester appends a page to the snapshot and only then saves the
manifest. A process that dies between the two used to leave a page in
the snapshot that the manifest does not record, and the next run
appended it again. These checks run the harvester in-process against a
mocked 7-row dataset with page size 3, kill it at chosen points, resume
it, and compare the result with an uninterrupted harvest.

No network: fetch_json is replaced by a fake and urllib's urlopen is
made to raise, so a stray real request fails the run.

Usage:  python3 tests/test_harvest_resume.py
Exit 0 = all pass.
"""

import contextlib
import importlib.util
import io
import json
import os
import shutil
import sys
import tempfile
import urllib.parse
import urllib.request

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARVESTER = os.path.join(REPO, "harvest", "socrata_harvest.py")
DATASET = "test-ds01"
ROWS = [{":id": f"row-{i}", "n": i, "name": f"parcel {i}"} for i in range(7)]
PAGE = 3

FAILURES = []


def check(name, cond, detail=""):
    print(("PASS" if cond else "FAIL"), name, "" if cond else detail)
    if not cond:
        FAILURES.append(name)


def load_harvester():
    spec = importlib.util.spec_from_file_location("socrata_harvest", HARVESTER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


H = load_harvester()


def no_network(*a, **k):
    raise AssertionError("test tried to reach the network")


urllib.request.urlopen = no_network


def fake_fetch_json(url):
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
    if q.get("$select") == ["count(*)"]:
        return [{"count": str(len(ROWS))}]
    limit, offset = int(q["$limit"][0]), int(q["$offset"][0])
    return [dict(r) for r in ROWS[offset:offset + limit]]


H.fetch_json = fake_fetch_json


class Killed(BaseException):
    """Stands in for the process dying (not caught by `except Exception`)."""


@contextlib.contextmanager
def kill_when_saving(mpath, pages, before_kill=None):
    """Die just before the manifest that records `pages` pages is saved.

    At that moment the page has already been written to the snapshot,
    so this is exactly the window between the two writes.
    """
    real_replace = os.replace

    def replace(src, dst, *a, **k):
        if os.path.abspath(dst) == os.path.abspath(mpath):
            with open(src) as f:
                n = len(json.load(f)["pages"])
            if n == pages:
                if before_kill:
                    before_kill()
                raise Killed(f"killed before saving manifest with {n} pages")
        return real_replace(src, dst, *a, **k)

    os.replace = replace
    try:
        yield
    finally:
        os.replace = real_replace


@contextlib.contextmanager
def hook_manifest_save(mpath, pages, action):
    """Run `action` just before the manifest recording `pages` pages lands."""
    real_replace = os.replace

    def replace(src, dst, *a, **k):
        if os.path.abspath(dst) == os.path.abspath(mpath):
            with open(src) as f:
                if len(json.load(f)["pages"]) == pages:
                    action()
        return real_replace(src, dst, *a, **k)

    os.replace = replace
    try:
        yield
    finally:
        os.replace = real_replace


def run(out_dir):
    """Run main(); return (exit code, stdout+stderr). Killed propagates."""
    buf = io.StringIO()
    old_argv = sys.argv
    sys.argv = ["socrata_harvest.py", DATASET, "--out", out_dir,
                "--page", str(PAGE)]
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = H.main()
    finally:
        sys.argv = old_argv
    return rc, buf.getvalue()


def run_killed(out_dir, pages, before_kill=None):
    mpath = paths(out_dir)[1]
    try:
        with kill_when_saving(mpath, pages, before_kill):
            with contextlib.redirect_stdout(io.StringIO()):
                run(out_dir)
    except Killed:
        return True
    return False


def paths(out_dir):
    return (os.path.join(out_dir, f"{DATASET}.snapshot.jsonl"),
            os.path.join(out_dir, f"{DATASET}.manifest.json"))


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_manifest(out_dir):
    with open(paths(out_dir)[1]) as f:
        return json.load(f)


def stable(manifest):
    """Manifest fields that must match between runs (timestamps excluded)."""
    return {k: v for k, v in manifest.items()
            if k not in ("retrieved_at", "completed_at")}


root = tempfile.mkdtemp(prefix="harvest-resume-")
try:
    # Reference: an uninterrupted harvest.
    ref_dir = os.path.join(root, "reference")
    rc, out = run(ref_dir)
    ref_snap = read_bytes(paths(ref_dir)[0])
    ref_manifest = read_manifest(ref_dir)
    check("uninterrupted harvest exits 0", rc == 0, out)
    check("uninterrupted harvest writes 7 lines",
          ref_snap.count(b"\n") == 7, ref_snap)
    check("uninterrupted manifest records 3 pages of 3+3+1 rows",
          [p["rows"] for p in ref_manifest["pages"]] == [3, 3, 1],
          ref_manifest)

    # 1. The reported bug: killed after page 2 is written, before its
    #    manifest save. Manifest records page 1, snapshot holds pages 1-2.
    d = os.path.join(root, "killed-after-page-2")
    check("kill after page 2 happens", run_killed(d, pages=2))
    snap, mpath = paths(d)
    check("interrupted state: snapshot 6 lines, manifest 1 page",
          read_bytes(snap).count(b"\n") == 6
          and len(read_manifest(d)["pages"]) == 1)
    rc, out = run(d)
    got = read_bytes(snap)
    check("resume after page-2 kill exits 0", rc == 0, out)
    check("resume after page-2 kill: 7 lines, no duplicates",
          got.count(b"\n") == 7
          and len(set(got.splitlines())) == 7, got)
    check("resume after page-2 kill: file identical to uninterrupted",
          got == ref_snap, got)
    check("resume after page-2 kill: manifest matches uninterrupted",
          stable(read_manifest(d)) == stable(ref_manifest), read_manifest(d))
    check("resume says how much it cut", "discarded 3 rows" in out, out)

    # 2. Killed before the first manifest was ever saved: snapshot holds
    #    page 1, no manifest exists.
    d = os.path.join(root, "killed-before-first-manifest")
    check("kill before first manifest happens", run_killed(d, pages=1))
    snap, mpath = paths(d)
    check("interrupted state: snapshot 3 lines, no manifest",
          read_bytes(snap).count(b"\n") == 3 and not os.path.exists(mpath))
    rc, out = run(d)
    check("resume with no manifest exits 0", rc == 0, out)
    check("resume with no manifest: file identical to uninterrupted",
          read_bytes(snap) == ref_snap, read_bytes(snap))

    # 3. Torn write: half of page 3 reached the disk before the kill.
    d = os.path.join(root, "torn-write")
    snap = paths(d)[0]

    def tear():
        # The real page 3 was already appended; leave half a line after it
        # as if a second, larger write had been cut off mid-way.
        with open(snap, "ab") as f:
            f.write(b'{":id": "row-9", "na')

    check("kill with torn tail happens", run_killed(d, pages=3,
                                                    before_kill=tear))
    rc, out = run(d)
    check("resume after torn write exits 0", rc == 0, out)
    check("resume after torn write: file identical to uninterrupted",
          read_bytes(snap) == ref_snap, read_bytes(snap))

    # 4. Resuming a finished harvest changes nothing.
    d = os.path.join(root, "finished")
    shutil.copytree(ref_dir, d)
    rc, out = run(d)
    check("re-running a finished harvest exits 0", rc == 0, out)
    check("re-running a finished harvest leaves the file identical",
          read_bytes(paths(d)[0]) == ref_snap)

    # 5. The kept part does not match the recorded hashes: stop non-zero
    #    and leave the snapshot untouched for inspection.
    d = os.path.join(root, "tampered")
    check("kill after page 2 happens (tamper case)", run_killed(d, pages=2))
    snap = paths(d)[0]
    data = read_bytes(snap).replace(b'"n": 1', b'"n": 9', 1)
    with open(snap, "wb") as f:
        f.write(data)
    rc, out = run(d)
    check("tampered kept page: non-zero exit", rc == 4, out)
    check("tampered kept page: error names the page and the hash mismatch",
          "offset=0" in out and "sha256" in out and "ERROR" in out, out)
    check("tampered kept page: snapshot left untouched",
          read_bytes(snap) == data)

    # 6. Snapshot shorter than the manifest says (e.g. lost on power loss
    #    or deleted): stop non-zero, nothing fetched over it.
    d = os.path.join(root, "short")
    shutil.copytree(ref_dir, d)
    snap = paths(d)[0]
    short = b"".join(ref_snap.splitlines(keepends=True)[:4])
    with open(snap, "wb") as f:
        f.write(short)
    rc, out = run(d)
    check("snapshot shorter than manifest: non-zero exit",
          rc == 4, out)
    check("snapshot shorter than manifest: snapshot left untouched",
          read_bytes(snap) == short)

    d = os.path.join(root, "missing")
    shutil.copytree(ref_dir, d)
    os.remove(paths(d)[0])
    rc, out = run(d)
    check("snapshot missing but manifest has pages: non-zero exit",
          rc == 4, out)

    # 7. Resuming with a different page size would misalign pages.
    d = os.path.join(root, "page-size-changed")
    check("kill after page 2 happens (page-size case)", run_killed(d, pages=2))
    before = read_bytes(paths(d)[0])
    old_page = PAGE
    PAGE = 2
    try:
        rc, out = run(d)
    finally:
        PAGE = old_page
    check("resume with a different page size: exit 4 and file untouched",
          rc == 4 and "page_size=3" in out and read_bytes(paths(d)[0]) == before,
          out)

    # 8. End-of-run check: something else appends a line during the run,
    #    so the manifest total no longer matches the file. Must not pass.
    d = os.path.join(root, "extra-line")
    snap, mpath = paths(d)

    def append_line():
        with open(snap, "ab") as f:
            f.write(b'{"stray": true}\n')

    with hook_manifest_save(mpath, 3, append_line):
        rc, out = run(d)
    check("final line count differs from manifest: non-zero exit",
          rc == 4, out)
    check("final line count check names both counts",
          "has 8 lines" in out and "records 7 rows" in out
          and "ERROR" in out, out)
    check("final line count mismatch: harvest not marked complete",
          "completed_at" not in read_manifest(d), read_manifest(d))
finally:
    shutil.rmtree(root, ignore_errors=True)

print()
if FAILURES:
    print("FAILURES:", FAILURES)
    sys.exit(1)
print("ALL HARVEST RESUME TESTS PASS")
