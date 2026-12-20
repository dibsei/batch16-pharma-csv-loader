# Batch 16 Python Task 5

This project extracts pharmaceutical catalog information from
multiple HTML pages using BeautifulSoup.

## Features

- Local and HTTP HTML ingestion
- Multi-page catalog scraping
- Defensive HTML element extraction
- Currency-value normalization
- Missing-value fallback handling
- Duplicate SKU removal
- CSV backup generation
- Transactional PostgreSQL loading
- Idempotent staging-table refresh
- Result verification and logging

## Run

```powershell
python src\scrape_pharma_catalog.py
```

## Expected results

- HTML files processed: 2
- Products extracted: 5
- Cold-chain products: 4
- Ambient products: 1
- SKU-NEU-104 manufacturer: UNKNOWN
