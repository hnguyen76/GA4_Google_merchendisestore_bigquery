# Google Merchandise Store GA4 KPI Dashboard

https://hnguyen76.github.io/GA4_Google_merchendisestore_bigquery/

Created by Hieu Nguyen

This repository contains a professional KPI report and static GitHub Pages dashboard generated from the local GA4 BigQuery export for the Google Merchandise Store.

## View The Dashboard

Open [`docs/index.html`](docs/index.html) after generating the report, or enable GitHub Pages from the `docs/` folder in the repository settings.

## Regenerate The Report

Place the raw export at the repository root as `GA4_Google_merchendisestore_bigquery.csv`, then run:

```bash
python scripts/build_kpi_report.py
```

The script creates:

- `docs/index.html`: interactive static KPI dashboard
- `docs/data/kpi_summary.json`: compact KPI aggregate data
- `reports/kpi-report.md`: stakeholder-ready Markdown KPI report

The raw CSV is intentionally ignored because it is too large for normal GitHub storage.
