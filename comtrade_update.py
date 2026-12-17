#!/usr/bin/env python3
"""
comtrade_update.py
==================
Incremental, rate-limit-aware update of the India panel from the UN Comtrade API.

Why this exists next to comtrade_panel_builder.py
-------------------------------------------------
The builder calls `comtradeapicall.getFinalData()` once per (flow, year, batch)
of <=20 codes and rebuilds everything, every time. Two problems:

  * `comtradeapicall` is only in the project venv, and that venv is broken on
    this mount (Fatal Python error: init_fs_encoding), so nothing runs;
  * every run re-downloads years that have not changed, and the record cap of
    100 000 rows per response is not guarded against.

This script talks to the REST API directly with a pooled `requests.Session`
(keep-alive + gzip), batches codes, backs off on 429, skips (flow, year) pairs
already recorded in a manifest, and writes compressed CSVs.

Measured on this machine (India, SITC Rev.4, 2025-10):
    single 25-code batch, all partners     ~5 s   ~170 KB
    one AG5 request, all partners          77 s  87 MB   (hits the 100k cap)

Usage
-----
    python3 comtrade_update.py --start 2019 --end 2025
    python3 comtrade_update.py --start 2019 --end 2025 --flows X
    python3 comtrade_update.py --check            # availability only

Outputs (default):
    comtrade_panel_output/raw/update/{reporter}_{flow}_{year}.csv.gz
    comtrade_panel_output/raw/update/manifest.json
    comtrade_panel_output/update_log.txt
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

BASE_DIR = Path(__file__).resolve().parent
KEY_PATH = BASE_DIR / "secrets" / "comtrade_primary_key.txt"
DEFAULT_OUT = BASE_DIR / "comtrade_panel_output" / "raw" / "update"
LOG_PATH = BASE_DIR / "comtrade_panel_output" / "update_log.txt"
EXISTING_PANEL = (BASE_DIR / "comtrade_panel_output" / "processed"
                  / "699_uniform_long_panel.csv")

API_ROOT = "https://comtradeapi.un.org/data/v1/get/{kind}/{freq}/{cl}"
RECORD_CAP = 100_000          # observed server-side maximum per response
FLOW_CODES = {"X": "export", "M": "import"}

# Fields worth keeping; the API returns ~25, most of them constant per query.
KEEP = ["refYear", "period", "reporterCode", "reporterISO", "reporterDesc",
        "flowCode", "flowDesc", "partnerCode", "partnerISO", "partnerDesc",
        "cmdCode", "cmdDesc", "primaryValue", "netWgt", "qty", "qtyUnitAbbr"]


def log(message: str, stream=None) -> None:
    line = f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M:%SZ}  {message}"
    print(line, flush=True)
    if stream is not None:
        stream.write(line + "\n")
        stream.flush()


def load_key() -> str:
    if not KEY_PATH.exists():
        raise SystemExit(f"missing subscription key: {KEY_PATH}")
    key = KEY_PATH.read_text().strip()
    if not key:
        raise SystemExit(f"empty subscription key: {KEY_PATH}")
    return key


def make_session(key: str) -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "Ocp-Apim-Subscription-Key": key,
        "Accept-Encoding": "gzip, deflate",
        "User-Agent": "comtrade-update/1.0",
    })
    return session


class RateLimited(Exception):
    pass


def fetch(session: requests.Session, *, cl: str, period: int, flow: str,
          codes: list[str], reporter: str, kind: str = "C", freq: str = "A",
          retries: int = 5, timeout: int = 180) -> tuple[pd.DataFrame, int]:
    """One API call. Returns (frame, reported_count)."""
    params = {
        "reporterCode": reporter,
        "period": str(period),
        "flowCode": flow,
        "cmdCode": ",".join(codes),
        "partner2Code": "0",
        "customsCode": "C00",
        "motCode": "0",
        "includeDesc": "true",
        "maxRecords": RECORD_CAP,
    }
    url = API_ROOT.format(kind=kind, freq=freq, cl=cl)
    delay = 2.0

    for attempt in range(1, retries + 1):
        response = session.get(url, params=params, timeout=timeout)
        if response.status_code == 200:
            payload = response.json()
            rows = payload.get("data") or []
            count = payload.get("count") or len(rows)
            frame = pd.DataFrame(rows)
            if not frame.empty:
                keep = [c for c in KEEP if c in frame.columns]
                frame = frame[keep]
            return frame, int(count)
        if response.status_code in (429, 500, 502, 503, 504):
            wait = float(response.headers.get("Retry-After", delay))
            log(f"    HTTP {response.status_code}; retry {attempt}/{retries} in {wait:.0f}s")
            time.sleep(wait)
            delay = min(delay * 2, 30)
            continue
        raise SystemExit(f"HTTP {response.status_code} for {flow} {period}: "
                         f"{response.text[:300]}")
    raise RateLimited(f"gave up after {retries} retries ({flow} {period})")


def chunked(items: list[str], size: int):
    for i in range(0, len(items), size):
        yield items[i:i + size]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def load_manifest(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text())
    return {"created": datetime.now(timezone.utc).isoformat(), "runs": {}}


def save_manifest(path: Path, manifest: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(manifest, indent=2) + "\n")


def panel_codes(path: Path) -> list[str]:
    if not path.exists():
        raise SystemExit(f"no code universe at {path}; pass --codes")
    frame = pd.read_csv(path, usecols=["cmdCode"], dtype={"cmdCode": str})
    return sorted(frame["cmdCode"].dropna().unique())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reporter", default="699")
    parser.add_argument("--start", type=int, default=2019)
    parser.add_argument("--end", type=int, default=None,
                        help="default: current year - 1")
    parser.add_argument("--flows", default="X,M")
    parser.add_argument("--cl", default="S4", help="classification: S4, HS, ...")
    parser.add_argument("--codes", nargs="*", help="explicit commodity codes")
    parser.add_argument("--codes-from", type=Path, default=EXISTING_PANEL,
                        help="panel whose cmdCode column defines the universe")
    parser.add_argument("--batch", type=int, default=25)
    parser.add_argument("--pause", type=float, default=1.05,
                        help="seconds between requests (API allows ~1/s)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--force", action="store_true",
                        help="re-download pairs already in the manifest")
    parser.add_argument("--check", action="store_true",
                        help="report availability only, download nothing")
    args = parser.parse_args(argv)

    this_year = datetime.now().year
    end = args.end or (this_year - 1)
    flows = [f.strip().upper() for f in args.flows.split(",") if f.strip()]
    codes = args.codes or panel_codes(args.codes_from)
    if not codes:
        raise SystemExit("empty code universe")

    session = make_session(load_key())
    args.out.mkdir(parents=True, exist_ok=True)
    manifest_path = args.out / "manifest.json"
    manifest = load_manifest(manifest_path)

    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    logfile = open(LOG_PATH, "a", encoding="utf-8")
    started = time.time()
    batches = list(chunked(codes, args.batch))
    log(f"reporters={args.reporter} cl={args.cl} codes={len(codes)} "
        f"batches={len(batches)} years={args.start}-{end} flows={flows}", logfile)

    downloaded = skipped = failed = 0
    total_rows = 0

    for year in range(args.start, end + 1):
        for flow in flows:
            key = f"{args.reporter}_{flow}_{year}"
            target = args.out / f"{key}.csv.gz"

            if not args.force and not args.check:
                entry = manifest["runs"].get(key)
                if entry and target.exists() and entry.get("sha256") == sha256(target):
                    log(f"  {key}: up to date ({entry['rows']} rows), skipped", logfile)
                    skipped += 1
                    continue

            frames, reported = [], 0
            for batch_no, batch in enumerate(batches, 1):
                try:
                    frame, count = fetch(session, cl=args.cl, period=year,
                                         flow=flow, codes=batch,
                                         reporter=args.reporter)
                except RateLimited as exc:
                    log(f"  {key}: {exc}", logfile)
                    failed += 1
                    break
                if count >= RECORD_CAP:
                    log(f"  {key} batch {batch_no}: hit the {RECORD_CAP} record cap "
                        f"-- reduce --batch", logfile)
                reported += count
                if not frame.empty:
                    frames.append(frame)
                if args.check:
                    break
                time.sleep(args.pause)

            if args.check:
                probe = frames[0] if frames else pd.DataFrame()
                value = (pd.to_numeric(probe.get("primaryValue"), errors="coerce").sum()
                         if not probe.empty else 0)
                log(f"  {key}: {len(probe)} rows in first batch, "
                    f"primaryValue sum {value:,.0f}", logfile)
                continue

            if not frames:
                log(f"  {key}: no data returned", logfile)
                continue

            frame = pd.concat(frames, ignore_index=True)
            frame = frame.drop_duplicates(subset=["cmdCode", "partnerCode", "flowCode"])
            frame.to_csv(target, index=False, compression="gzip")

            manifest["runs"][key] = {
                "rows": int(len(frame)),
                "reported": reported,
                "bytes": target.stat().st_size,
                "sha256": sha256(target),
                "downloaded": datetime.now(timezone.utc).isoformat(),
                "classification": args.cl,
                "batches": len(batches),
            }
            save_manifest(manifest_path, manifest)

            downloaded += 1
            total_rows += len(frame)
            log(f"  {key}: {len(frame)} rows, {target.stat().st_size/1024:.0f} KB",
                logfile)

    elapsed = time.time() - started
    summary = (f"done in {elapsed:.1f}s: downloaded={downloaded} "
               f"skipped={skipped} failed={failed} rows={total_rows:,}")
    log(summary, logfile)
    logfile.close()
    return 0 if not failed else 1


if __name__ == "__main__":
    sys.exit(main())
