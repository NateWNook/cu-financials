#!/usr/bin/env python3
"""Build the credit union dataset used by the lookup app.

Source: NCUA quarterly 5300 Call Report data (public domain), published at
https://ncua.gov/analysis/credit-union-corporate-call-report-data/quarterly-data

Inputs
  --current     zip for the reporting quarter, e.g. call-report-data-2026-09.zip
  --prior-ye    zip for the prior year-end, e.g. call-report-data-2025-12.zip
  --history     zips (or cycles with --download) for earlier quarters, used for
                the asset history chart; with --download and no --history the
                eight quarters before the reporting quarter are fetched
  --download    fetch the zips from ncua.gov instead of reading local files

Output
  docs/data/credit_unions.json   one record per credit union
  docs/data/credit_unions.csv    same data, flat

Metric definitions (all dollar amounts in whole USD as reported)
  total_assets     Account 010, as of the reporting quarter
  net_income_ytd   Account 661A, year to date
  total_income_ytd Account 115 (interest income) + Account 117 (non-interest income)
  roaa             annualised net income / average assets
  roe              annualised net income / average net worth (Account 997)
  assets_history   Account 010 for each quarter listed in history_periods
  Averages use the reporting quarter and the prior year-end. Annualisation
  multiplies year-to-date income by 12 / (month of the reporting quarter).

Only the Python standard library is used.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

NCUA_URL = "https://ncua.gov/files/publications/analysis/call-report-data-{cycle}.zip"

# Account codes we need, with the label NCUA gives them.
ACCOUNTS = {
    "ACCT_010": "Total assets",
    "ACCT_661A": "Net income (loss), year to date",
    "ACCT_115": "Total interest income, year to date",
    "ACCT_117": "Total non-interest income, year to date",
    "ACCT_997": "Total net worth",
}


def _read_table(zf: zipfile.ZipFile, member: str):
    """Yield rows of one comma-delimited NCUA table as dicts with upper-case keys."""
    with zf.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding="latin-1", newline="")
        reader = csv.reader(text)
        header = [h.strip().upper() for h in next(reader)]
        for row in reader:
            if row:
                yield dict(zip(header, row))


def _to_number(value):
    if value is None:
        return None
    value = value.strip()
    if value == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def load_cycle(zip_path: Path) -> dict:
    """Return {cu_number: {...profile fields..., ACCT_xxx: value}} for one quarter.

    NCUA has moved accounts between the FS220 tables over the years, so every
    FS220* table is scanned and any wanted account found is picked up.
    """
    data: dict[str, dict] = {}
    found_accounts: set[str] = set()
    with zipfile.ZipFile(zip_path) as zf:
        names = {Path(n).name.upper(): n for n in zf.namelist()}

        if "FOICU.TXT" not in names:
            raise SystemExit(f"{zip_path}: FOICU.txt not found; is this an NCUA call report zip?")
        for row in _read_table(zf, names["FOICU.TXT"]):
            cu = row.get("CU_NUMBER", "").strip()
            if not cu:
                continue
            data[cu] = {
                "charter": cu,
                "name": row.get("CU_NAME", "").strip(),
                "city": row.get("CITY", "").strip(),
                "state": row.get("STATE", "").strip(),
            }

        for upper_name, member in sorted(names.items()):
            if not (upper_name.startswith("FS220") and upper_name.endswith(".TXT")):
                continue
            for row in _read_table(zf, member):
                cu = row.get("CU_NUMBER", "").strip()
                if cu not in data:
                    continue
                for acct in ACCOUNTS:
                    if acct in row:
                        found_accounts.add(acct)
                        number = _to_number(row[acct])
                        if number is not None:
                            data[cu][acct] = number

    missing = set(ACCOUNTS) - found_accounts
    if missing:
        raise SystemExit(f"{zip_path}: account columns not found: {sorted(missing)}")
    return data


def load_assets(zip_path: Path) -> dict:
    """Return {cu_number: total assets (Account 010)} for one quarter."""
    assets: dict[str, float] = {}
    found = False
    with zipfile.ZipFile(zip_path) as zf:
        for member in sorted(zf.namelist()):
            upper = Path(member).name.upper()
            if not (upper.startswith("FS220") and upper.endswith(".TXT")):
                continue
            for row in _read_table(zf, member):
                if "ACCT_010" not in row:
                    break
                found = True
                number = _to_number(row["ACCT_010"])
                cu = row.get("CU_NUMBER", "").strip()
                if cu and number is not None:
                    assets[cu] = number
    if not found:
        raise SystemExit(f"{zip_path}: ACCT_010 not found in any FS220 table")
    return assets


def previous_quarters(year: int, month: int, count: int) -> list[str]:
    """Return the `count` quarter-end cycles before (year, month), oldest first."""
    cycles = []
    for _ in range(count):
        month -= 3
        if month <= 0:
            month += 12
            year -= 1
        cycles.append(f"{year}-{month:02d}")
    return cycles[::-1]


def cycle_from_name(zip_path: Path) -> tuple[int, int]:
    """Parse (year, month) from a file name ending in YYYY-MM.zip."""
    stem = zip_path.stem
    year, month = stem[-7:].split("-")
    return int(year), int(month)


def _ratio(numerator, denominator):
    if numerator is None or not denominator:
        return None
    return round(numerator / denominator * 100, 2)


def build(current_zip: Path, prior_zip: Path, history_zips=()) -> dict:
    year, month = cycle_from_name(current_zip)
    if month not in (3, 6, 9, 12):
        raise SystemExit(f"Unexpected reporting month {month} in {current_zip.name}")
    annualise = 12 / month

    current = load_cycle(current_zip)
    prior = load_cycle(prior_zip)

    # Asset history: earlier quarters oldest first, then the reporting quarter.
    history = sorted((cycle_from_name(Path(z)), load_assets(Path(z))) for z in history_zips)
    history = [(c, a) for c, a in history if c < (year, month)]
    history_periods = ["%d-%02d" % c for c, _ in history] + [f"{year}-{month:02d}"]

    records = []
    for cu, row in current.items():
        assets = row.get("ACCT_010")
        if not row["name"] or assets is None:
            continue
        net_income = row.get("ACCT_661A")
        interest = row.get("ACCT_115")
        non_interest = row.get("ACCT_117")
        net_worth = row.get("ACCT_997")
        before = prior.get(cu, {})
        prior_assets = before.get("ACCT_010")
        prior_net_worth = before.get("ACCT_997")

        avg_assets = (assets + prior_assets) / 2 if prior_assets else assets
        avg_net_worth = None
        if net_worth is not None:
            avg_net_worth = (net_worth + prior_net_worth) / 2 if prior_net_worth else net_worth
        annual_income = net_income * annualise if net_income is not None else None

        total_income = None
        if interest is not None or non_interest is not None:
            total_income = (interest or 0) + (non_interest or 0)

        records.append({
            "charter": row["charter"],
            "name": row["name"],
            "city": row["city"],
            "state": row["state"],
            "total_assets": round(assets),
            "net_income_ytd": round(net_income) if net_income is not None else None,
            "total_income_ytd": round(total_income) if total_income is not None else None,
            "net_worth": round(net_worth) if net_worth is not None else None,
            "roaa": _ratio(annual_income, avg_assets),
            "roe": _ratio(annual_income, avg_net_worth) if avg_net_worth and avg_net_worth > 0 else None,
            "prior_year_end_available": bool(prior_assets),
            "assets_history": [round(a[cu]) if cu in a else None for _, a in history] + [round(assets)],
        })

    records.sort(key=lambda r: r["total_assets"], reverse=True)
    return {
        "source": "NCUA 5300 Call Report quarterly data",
        "source_url": "https://ncua.gov/analysis/credit-union-corporate-call-report-data/quarterly-data",
        "as_of": f"{year}-{month:02d}",
        "prior_year_end": "%d-%02d" % cycle_from_name(prior_zip),
        "annualisation_factor": annualise,
        "history_periods": history_periods,
        "count": len(records),
        "credit_unions": records,
    }


def download(cycle: str, dest_dir: Path) -> Path:
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"call-report-data-{cycle}.zip"
    if not dest.exists():
        url = NCUA_URL.format(cycle=cycle)
        print(f"Downloading {url}")
        request = urllib.request.Request(url, headers={"User-Agent": "cu-financials-pipeline"})
        with urllib.request.urlopen(request) as response, open(dest, "wb") as out:
            out.write(response.read())
    return dest


def write_outputs(dataset: dict, out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    with open(out_dir / "credit_unions.json", "w", encoding="utf-8") as fh:
        json.dump(dataset, fh, separators=(",", ":"))
    fields = list(dataset["credit_unions"][0].keys()) if dataset["credit_unions"] else []
    with open(out_dir / "credit_unions.csv", "w", encoding="utf-8", newline="") as fh:
        fields = [f for f in fields if f != "assets_history"]
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(dataset["credit_unions"])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--current", help="zip for the reporting quarter, or a cycle such as 2026-09 with --download")
    parser.add_argument("--prior-ye", help="zip for the prior year-end, or a cycle such as 2025-12 with --download")
    parser.add_argument("--history", nargs="*", default=None,
                        help="earlier quarters for the asset history: zip paths, or cycles with --download")
    parser.add_argument("--download", action="store_true", help="fetch the zips from ncua.gov into ./raw")
    parser.add_argument("--out", default=str(Path(__file__).resolve().parent.parent / "docs" / "data"))
    args = parser.parse_args(argv)

    if not args.current or not args.prior_ye:
        parser.error("--current and --prior-ye are required")
    if args.download:
        raw = Path(__file__).resolve().parent.parent / "raw"
        current_zip = download(args.current, raw)
        prior_zip = download(args.prior_ye, raw)
        cycles = args.history
        if cycles is None:
            cycles = previous_quarters(*cycle_from_name(current_zip), 8)
        history_zips = [download(cycle, raw) for cycle in cycles]
    else:
        current_zip, prior_zip = Path(args.current), Path(args.prior_ye)
        history_zips = [Path(z) for z in (args.history or [])]

    dataset = build(current_zip, prior_zip, history_zips)
    write_outputs(dataset, Path(args.out))
    print(f"Wrote {dataset['count']} credit unions as of {dataset['as_of']} to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
