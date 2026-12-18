# Batch 16 Python Task 4

This project parses JSON cold-chain telemetry and XML supplier
ASN feeds into normalized PostgreSQL staging tables.

## Features

- Nested JSON parsing
- XML attribute and element extraction
- Parent-child data flattening
- Cold-chain compliance classification
- Transactional PostgreSQL loading
- Idempotent table refresh
- Console and file logging
- JSON and XML exception handling

## Run

```powershell
python src\parse_json_telemetry.py
python src\parse_xml_asn.py