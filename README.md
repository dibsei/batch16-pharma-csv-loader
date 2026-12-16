# Batch 16 Pharma CSV Loader

Python-based CSV-to-PostgreSQL ingestion pipeline for pharmaceutical
commercial order data.

## Features

- External configuration management
- CSV file-size and schema validation
- Pandas data cleansing
- Mixed-date parsing
- Primary-key deduplication
- Idempotent PostgreSQL loading
- Audit logging
- File archiving and rejection
- Structured application logging

## Requirements

- Python 3.10+
- PostgreSQL
- pandas
- SQLAlchemy
- psycopg2

## Setup

1. Create `config/settings.ini` from the example file.
2. Update the PostgreSQL credentials.
3. Install dependencies:

   ```bash
   pip install -r requirements.txt