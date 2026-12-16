# Batch 16 Pharmaceutical Data Wrangling

Multi-source pandas and PostgreSQL pipeline for pharmaceutical specialty-sales
reconciliation.

## Features

- Multi-source CSV ingestion and normalization
- ERP order deduplication and invalid-record quarantine
- Drug-pricing enrichment and field-sales overrides
- Rebate caps, cold-chain fees and revenue-tier calculations
- Territory-level aggregation and transactional PostgreSQL loading
- Step-based file and terminal logging

## Run

1. Copy `config/settings.example.ini` to `config/settings.ini` and enter the
   local PostgreSQL credentials.
2. Install the dependencies with `pip install -r requirements.txt`.
3. Run `python src/wrangle_pharma_sales.py`.

Runtime logs are written to `logs/wrangling_run.log` and are excluded from
version control.

## Verification summary

The pipeline was verified against the assignment's Section 3 outputs on
16 December 2026:

- 9 ERP rows read; 1 duplicate removed.
- 4 valid sales rows loaded: ORD-3001, ORD-3002, ORD-3003 and ORD-3005.
- 3 orders quarantined: ORD-3004 (unknown drug), ORD-3006 (invalid quantity)
  and ORD-3008 (missing HCP ID).
- 3 territory summaries loaded for NORTH, SOUTH and WEST.
- WEST total net revenue: 11205.00; average order revenue: 5602.50.
- All database row-count and value checks passed.
