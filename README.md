# U.S. Credit Union Financials

A small data pipeline and lookup app for federally insured U.S. credit unions.
Search any credit union by name and see its total assets, income, return on
average assets (ROAA) and return on net worth. Selecting a credit union also
shows a line chart of its total assets by quarter over the last two years.

**Live app: <https://natewnook.github.io/cu-financials/>**

All figures come from the NCUA 5300 Call Report quarterly data, which is public.

## What is in this repository

| Path | Purpose |
|---|---|
| `pipeline/build_dataset.py` | Reads two NCUA quarterly zip files and writes the dataset |
| `docs/index.html` | The lookup app: a single static page, no build step |
| `docs/data/` | Generated dataset (`credit_unions.json` and `.csv`) |
| `tests/test_pipeline.py` | Unit tests on small synthetic files in NCUA's layout |
| `.github/workflows/refresh-data.yml` | Manual workflow that rebuilds the dataset |

## Metric definitions

| Metric | Definition | NCUA accounts |
|---|---|---|
| Total assets | Balance at the reporting quarter | 010 |
| Net income (YTD) | Year-to-date net income or loss | 661A |
| Total income (YTD) | Interest income plus non-interest income | 115 + 117 |
| ROAA | Annualised net income / average assets | 661A, 010 |
| Return on net worth | Annualised net income / average net worth | 661A, 997 |
| Asset history | Total assets for the reporting quarter and the eight quarters before it | 010 |

Averages use the reporting quarter and the prior year-end. Year-to-date income
is annualised by multiplying by 12 / (month of the reporting quarter). Where a
credit union has no prior year-end filing, the current balance is used and the
record is flagged.

## Build the dataset

Requires Python 3.9 or later. No third-party packages.

```bash
# Option 1: let the script download the files from ncua.gov. It also fetches
# the eight earlier quarters used for the asset history chart.
python pipeline/build_dataset.py --download --current 2026-09 --prior-ye 2025-12

# Option 2: use files you downloaded yourself
python pipeline/build_dataset.py \
  --current raw/call-report-data-2026-09.zip \
  --prior-ye raw/call-report-data-2025-12.zip \
  --history raw/call-report-data-2025-12.zip raw/call-report-data-2026-06.zip
```

The quarterly files are listed at
<https://ncua.gov/analysis/credit-union-corporate-call-report-data/quarterly-data>.

## Run the app locally

```bash
python -m http.server --directory docs 8000
```

Then open <http://localhost:8000>.

## Run the tests

```bash
python -m unittest discover tests
```

## Design notes

- NCUA has moved accounts between its `FS220` tables over time, so the pipeline
  scans every `FS220*` table for the account columns it needs and fails loudly
  if one is missing, instead of assuming a fixed table.
- The app is a static page that loads one JSON file, so it can be hosted on
  GitHub Pages with nothing to run on a server.
- The test fixtures are fictional institutions. No private or client data is
  used anywhere in this project.

## Data source and disclaimer

Source: National Credit Union Administration, 5300 Call Report quarterly data.
Ratios here are computed by this project and may differ slightly from NCUA's
published Financial Performance Reports. Provided for information only.
