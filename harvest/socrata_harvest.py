#!/usr/bin/env python3
"""Generic DataSF Socrata harvester -> JSONL snapshot + manifest.

Resumable, per-page SHA-256, stdlib only. Canonical host: data.sf.gov
(data.sfgov.org 403s from this VM as of 2026-09-29).

Usage:
    socrata_harvest.py <dataset_id> --out DIR [--order col] [--page 5000] [--probe]

Resume safety: each page is appended to the snapshot (and fsynced) before
the manifest that records it is saved, so a process that dies between the
two leaves bytes the manifest does not know about. On every start the
snapshot is first checked against the manifest's recorded pages (row
counts and per-page SHA-256, in file order) and cut back to exactly those
pages, which covers a missing manifest (cut to empty) and a torn last
write. If the kept part does not match, nothing is fetched or truncated
and the run exits 4. At the end the real line count of the snapshot is
checked against the manifest's row total, also exit 4 on mismatch.

Exit codes: 0 ok, 2 rows written != expected rows, 4 snapshot/manifest
integrity error (see the ERROR line on stderr).
"""
import argparse
import hashlib
import http.client
import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

HOST = "https://data.sf.gov"
USER_AGENT = "SFPropertyLedger/1.0 (socrata-harvest)"
MAX_RETRIES = 40
MAX_BACKOFF_S = 300  # VM egress flaps for minutes at a time; be patient (2026-09-29)
EXIT_INTEGRITY = 4


class IntegrityError(Exception):
    """Snapshot and manifest disagree in a way a resume must not paper over."""


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    for attempt in range(MAX_RETRIES):
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                return json.loads(resp.read().decode("utf-8"))
        # NB: catch HTTPException too — IncompleteRead escapes urlopen unwrapped
        # (like RemoteDisconnected did before the OSError widening, 2026-09-29).
        except (urllib.error.URLError, OSError, http.client.HTTPException,
                json.JSONDecodeError) as e:
            wait = min(2 ** attempt, MAX_BACKOFF_S)
            print(f"  retry {attempt + 1}/{MAX_RETRIES} after {wait}s: {e}", flush=True)
            time.sleep(wait)
    raise RuntimeError(f"fetch failed after {MAX_RETRIES} retries: {url}")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def save_manifest(mpath, manifest):
    """Write the manifest atomically (tmp file, fsync, rename)."""
    with open(mpath + ".tmp", "w") as mf:
        json.dump(manifest, mf, indent=2)
        mf.flush()
        os.fsync(mf.fileno())
    os.replace(mpath + ".tmp", mpath)


def trim_to_manifest(snap, pages):
    """Cut the snapshot back to exactly the pages the manifest records.

    Walks the file in manifest order, reading each page's recorded number
    of rows and checking their SHA-256 against the recorded hash. Only if
    every recorded page matches is anything after them truncated. Raises
    IntegrityError (leaving the file untouched) otherwise.

    Returns (kept_rows, discarded_rows, discarded_bytes, partial_tail).
    """
    prev = -1
    for p in pages:
        if p["offset"] <= prev:
            raise IntegrityError(
                f"manifest pages are not in ascending offset order "
                f"(offset={p['offset']} after offset={prev})")
        prev = p["offset"]

    if not os.path.exists(snap):
        if pages:
            raise IntegrityError(
                f"manifest records {len(pages)} pages but {snap} does not exist")
        return 0, 0, 0, False

    kept_rows = 0
    with open(snap, "rb") as f:
        for p in pages:
            h = hashlib.sha256()
            for i in range(p["rows"]):
                line = f.readline()
                if not line.endswith(b"\n"):
                    raise IntegrityError(
                        f"offset={p['offset']}: snapshot ends after {i} of "
                        f"{p['rows']} recorded rows (snapshot is shorter than "
                        f"the manifest)")
                h.update(line)
            got = h.hexdigest()
            if got != p["sha256"]:
                raise IntegrityError(
                    f"offset={p['offset']}: sha256 of the kept rows is {got}, "
                    f"manifest records {p['sha256']}")
            kept_rows += p["rows"]
        keep = f.tell()
        # Stream the tail: with no manifest it can be a whole old snapshot.
        tail_rows, last = 0, b"\n"
        for chunk in iter(lambda: f.read(1 << 20), b""):
            tail_rows += chunk.count(b"\n")
            last = chunk[-1:]
        tail_bytes = f.tell() - keep

    if tail_bytes:
        with open(snap, "r+b") as f:
            f.truncate(keep)
            f.flush()
            os.fsync(f.fileno())
    return kept_rows, tail_rows, tail_bytes, last != b"\n"


def count_lines(path):
    """Return (newline count, whether the file ends without a newline)."""
    n, last = 0, b"\n"
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            n += chunk.count(b"\n")
            last = chunk[-1:]
    return n, last != b"\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dataset")
    ap.add_argument("--out", required=True)
    ap.add_argument("--order", default=":id")
    ap.add_argument("--page", type=int, default=5000)
    ap.add_argument("--probe", action="store_true")
    args = ap.parse_args()
    os.makedirs(args.out, exist_ok=True)

    snap = os.path.join(args.out, f"{args.dataset}.snapshot.jsonl")
    mpath = os.path.join(args.out, f"{args.dataset}.manifest.json")
    if args.probe:
        snap = os.path.join(args.out, f"{args.dataset}.sample.jsonl")
        mpath = os.path.join(args.out, f"{args.dataset}.sample.manifest.json")

    expected = int(fetch_json(
        f"{HOST}/resource/{args.dataset}.json?$select=count(*)")[0]["count"])
    print(f"dataset={args.dataset} expected_rows={expected}", flush=True)

    manifest = {
        "dataset_id": args.dataset, "source_host": HOST,
        "source_url": f"{HOST}/resource/{args.dataset}.json",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
        "expected_rows": expected, "page_size": args.page, "order": args.order,
        "pages": [],
    }
    if os.path.exists(mpath) and not args.probe:
        with open(mpath) as f:
            manifest = json.load(f)
        print(f"resuming: {len(manifest['pages'])} pages done", flush=True)

    if not args.probe:
        try:
            # Older manifests may lack "order"; only compare what was recorded.
            if (manifest.get("page_size", args.page) != args.page
                    or manifest.get("order", args.order) != args.order):
                raise IntegrityError(
                    f"manifest was harvested with "
                    f"page_size={manifest.get('page_size')} "
                    f"order={manifest.get('order')}, this run asks for "
                    f"page_size={args.page} order={args.order}; resuming would "
                    f"misalign pages")
            kept, dropped, dropped_bytes, partial = trim_to_manifest(
                snap, manifest["pages"])
        except IntegrityError as e:
            print(f"ERROR: cannot resume {args.dataset}: {e}. Snapshot left "
                  f"untouched at {snap}; inspect it, or delete it and the "
                  f"manifest to harvest from scratch.", file=sys.stderr)
            return EXIT_INTEGRITY
        if dropped_bytes:
            print(f"resume: kept {len(manifest['pages'])} pages ({kept} rows), "
                  f"discarded {dropped} rows ({dropped_bytes} bytes"
                  f"{', incl. a partial row' if partial else ''}) "
                  f"the manifest does not record", flush=True)

    done = {p["offset"] for p in manifest["pages"]}
    limit = 100 if args.probe else args.page
    offsets = [0] if args.probe else list(range(0, expected, args.page))

    with open(snap, "wb" if args.probe else "ab") as out:
        for offset in offsets:
            if offset in done:
                continue
            url = (f"{HOST}/resource/{args.dataset}.json?$limit={limit}"
                   f"&$offset={offset}&$order={args.order}")
            rows = fetch_json(url)
            if not rows:
                print(f"offset={offset}: empty page, stopping", flush=True)
                break
            blob = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows).encode()
            # Page bytes reach the disk before the manifest that records
            # them; a crash in between is cut back by trim_to_manifest().
            out.write(blob)
            out.flush()
            os.fsync(out.fileno())
            ph = hashlib.sha256(blob).hexdigest()
            manifest["pages"].append({"offset": offset, "rows": len(rows), "sha256": ph})
            print(f"offset={offset} rows={len(rows)} sha256={ph[:12]}…", flush=True)
            save_manifest(mpath, manifest)
            if args.probe:
                break

    manifest["completed_at"] = datetime.now(timezone.utc).isoformat()
    manifest["total_pages"] = len(manifest["pages"])
    manifest["total_rows_written"] = sum(p["rows"] for p in manifest["pages"])
    lines, torn = count_lines(snap)
    if lines != manifest["total_rows_written"] or torn:
        print(f"ERROR: {snap} has {lines} lines"
              f"{' plus a partial row' if torn else ''}, manifest records "
              f"{manifest['total_rows_written']} rows; not marking the harvest "
              f"complete", file=sys.stderr)
        return EXIT_INTEGRITY
    manifest["file_sha256"] = sha256_file(snap)
    save_manifest(mpath, manifest)
    print(f"DONE rows_written={manifest['total_rows_written']} "
          f"expected={expected} sha256={manifest['file_sha256'][:16]}…")
    if manifest["total_rows_written"] != expected and not args.probe:
        print("WARNING: row count mismatch — investigate before linkage", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
