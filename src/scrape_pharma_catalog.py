######################################################################
#                                                                    #
#  Project Name  : Batch 16 Python Task 5                            #
#  File Name     : scrape_pharma_catalog.py                          #
#  Author        : Dibya Dyuti Bhalla                                #
#  Created Date  : 20-12-2026                                       #
#  Modified By   : Dibya Dyuti Bhalla                                #
#  Modified Date : 20-12-2026                                       #
#  Version       : 1.0                                               #
#  Language      : Python 3.10+                                      #
#  Database      : PostgreSQL                                        #
#                                                                    #
#  Description   : Extracts pharmaceutical catalog information       #
#                  from multiple HTML pages, cleans the records,      #
#                  exports a CSV and loads PostgreSQL.                #
#                                                                    #
######################################################################

# Pseudocode:
# 1. Configure logging and read settings.
# 2. Connect to PostgreSQL and initialize the table.
# 3. Read and parse the configured HTML pages.
# 4. Clean, validate and deduplicate product records.
# 5. Export the cleaned catalog to CSV.
# 6. Load and verify the PostgreSQL records.
# 7. Release database resources.

import configparser
import logging
import re
import sys
from datetime import datetime

from pathlib import Path

import pandas as pd
import requests
from bs4 import BeautifulSoup
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL


# Determine the project root.
base_dir = Path(__file__).resolve().parent.parent
script_name = Path(__file__).name
default_log_file = "logs/web_scraper.log"


# =====================================================================
# Part A: Configuration, logging, and database schema setup
# Functions: resolve_path, load_config, setup_logging,
# create_database_engine, and initialize_database.
# =====================================================================


def resolve_path(path_value):
    """Convert a relative setting into a complete project path."""

    path = Path(path_value)

    if path.is_absolute():
        return path

    return base_dir / path


def load_config():
    """Read configuration values from settings.ini."""

    config_path = (
        base_dir
        / "config"
        / "settings.ini"
    )

    if not config_path.exists():
        raise FileNotFoundError(
            f"Configuration file not found: {config_path}"
        )

    config = configparser.ConfigParser(
        interpolation=None
    )

    loaded_files = config.read(
        config_path,
        encoding="utf-8"
    )

    if not loaded_files:
        raise RuntimeError(
            "Unable to read settings.ini."
        )

    required_sections = [
        "database",
        "scraping",
        "paths",
    ]

    for section in required_sections:
        if section not in config:
            raise KeyError(
                f"Missing configuration section: {section}"
            )

    return config


def setup_logging(log_file=default_log_file):
    """Write identical logs to the terminal and a fresh log file."""

    log_path = resolve_path(log_file)

    log_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(
                log_path,
                mode="a",
                encoding="utf-8",
            ),
        ],
        force=True,
    )


def create_database_engine(config):
    """Create and test the PostgreSQL engine."""

    database = config["database"]

    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=database["user"],
        password=database["password"],
        host=database["host"],
        port=database.getint("port"),
        database=database["dbname"],
    )

    engine = create_engine(
        database_url,
        pool_pre_ping=True,
    )

    # Test the connection before scraping.
    with engine.connect() as connection:
        connection.execute(text("select 1"))

    logging.info(
        "PostgreSQL connection established."
    )

    return engine


def initialize_database(engine, sql_file):
    """Create the catalog staging table if it does not exist."""

    sql_path = resolve_path(sql_file)

    if not sql_path.exists():
        raise FileNotFoundError(
            f"SQL file not found: {sql_path}"
        )

    sql_script = sql_path.read_text(
        encoding="utf-8"
    )

    with engine.begin() as connection:
        connection.exec_driver_sql(
            sql_script
        )

    logging.info(
        "Catalog staging table initialized."
    )


# =====================================================================
# Part B: Multi-page HTML source discovery and retrieval
# Functions: get_page_names, read_local_page, and fetch_http_page.
# =====================================================================


def get_page_names(config):
    """Convert the comma-separated page setting into a list."""

    raw_page_names = config["scraping"].get(
        "page_files",
        ""
    )

    page_names = [
        page_name.strip()
        for page_name in raw_page_names.split(",")
        if page_name.strip()
    ]

    if not page_names:
        raise ValueError(
            "No HTML page files were configured."
        )

    return page_names


def read_local_page(local_directory, page_name):
    """Read one HTML page directly from the local filesystem."""

    directory_path = resolve_path(
        local_directory
    )

    page_path = directory_path / page_name

    if not page_path.exists():
        raise FileNotFoundError(
            f"HTML page not found: {page_path}"
        )

    html_content = page_path.read_text(
        encoding="utf-8"
    )

    logging.info(
        "Read local HTML page: %s",
        page_name,
    )

    return html_content


def fetch_http_page(
    base_url,
    page_name,
    request_timeout,
):
    """Download one HTML page over HTTP."""

    page_url = (
        f"{base_url.rstrip('/')}/{page_name}"
    )

    try:
        response = requests.get(
            page_url,
            timeout=request_timeout,
        )

        response.raise_for_status()

    except requests.RequestException as error:
        logging.error(
            "Unable to fetch %s: %s",
            page_url,
            error,
        )

        raise RuntimeError(
            f"HTTP retrieval failed for {page_url}"
        ) from error

    # Use the encoding declared by the server when available.
    response.encoding = (
        response.encoding or "utf-8"
    )

    logging.info(
        "Fetched HTTP page: %s",
        page_url,
    )

    return response.text


# =====================================================================
# Part C: DOM parsing, data cleansing, and normalization
# Functions: safe_text, clean_price, and parse_drug_page.
# =====================================================================


def safe_text(
    parent_element,
    css_selector,
    default_value="UNKNOWN",
):
    """Extract text safely without raising an error for missing tags."""

    element = parent_element.select_one(
        css_selector
    )

    if element is None:
        return default_value

    value = element.get_text(
        strip=True
    )

    return value if value else default_value


def clean_price(raw_price):
    """Remove currency symbols and formatting from a price."""

    cleaned_price = re.sub(
        r"[^0-9.]",
        "",
        raw_price,
    )

    if not cleaned_price:
        raise ValueError(
            f"Invalid price value: {raw_price}"
        )

    try:
        numeric_price = float(
            cleaned_price
        )

    except ValueError as error:
        raise ValueError(
            f"Unable to convert price: {raw_price}"
        ) from error

    if numeric_price < 0:
        raise ValueError(
            "A product price cannot be negative."
        )

    return round(
        numeric_price,
        2
    )


def parse_drug_page(
    html_content,
    source_page,
):
    """Extract normalized drug records from one HTML page."""

    soup = BeautifulSoup(
        html_content,
        "html.parser",
    )

    drug_cards = soup.select(
        "div.drug-card"
    )

    logging.info(
        "Found %s drug cards in %s.",
        len(drug_cards),
        source_page,
    )

    page_records = []

    for card in drug_cards:
        sku_code = (
            card.get("data-sku", "")
            .strip()
            .upper()
        )

        if not sku_code:
            logging.warning(
                "Skipped a product without an SKU "
                "on %s.",
                source_page,
            )

            continue

        drug_name = safe_text(
            card,
            "h2.drug-name",
        )

        therapeutic_area = safe_text(
            card,
            "span.therapeutic-area",
        )

        dosage_form = safe_text(
            card,
            "span.dosage-form",
        )

        raw_price = safe_text(
            card,
            "span.unit-price",
            default_value="",
        )

        if not raw_price:
            raise ValueError(
                f"Missing price for SKU {sku_code}."
            )

        unit_price = clean_price(
            raw_price
        )

        storage_text = safe_text(
            card,
            "span.storage-tag",
            default_value="",
        )

        requires_cold_chain = (
            "cold-chain"
            in storage_text.lower()
        )

        stock_status = safe_text(
            card,
            "span.stock-status",
        ).upper()

        # SKU-NEU-104 has no manufacturer tag.
        manufacturer = safe_text(
            card,
            "span.manufacturer",
            default_value="UNKNOWN",
        )

        # Store one database-ready record for the current drug card.
        page_records.append(
            {
                "sku_code": sku_code,
                "drug_name": drug_name,
                "therapeutic_area": (
                    therapeutic_area
                ),
                "dosage_form": dosage_form,
                "unit_price_usd": unit_price,
                "requires_cold_chain": (
                    requires_cold_chain
                ),
                "stock_status": stock_status,
                "manufacturer": manufacturer,
                "source_page": source_page,
            }
        )

    return page_records


# =====================================================================
# Part D: DataFrame assembly, CSV backup, database load, and checks
# Functions: scrape_all_pages, export_csv, load_database, and
# verify_results.
# =====================================================================


def scrape_all_pages(config):
    """Read and parse all configured catalog pages."""

    scraping = config["scraping"]

    page_names = get_page_names(
        config
    )

    use_local_files = scraping.getboolean(
        "use_local_files"
    )

    local_directory = scraping.get(
        "local_html_dir"
    )

    base_url = scraping.get(
        "base_url"
    )

    request_timeout = scraping.getint(
        "request_timeout_sec"
    )

    all_records = []

    for page_name in page_names:
        if use_local_files:
            html_content = read_local_page(
                local_directory,
                page_name,
            )

        else:
            html_content = fetch_http_page(
                base_url,
                page_name,
                request_timeout,
            )

        page_records = parse_drug_page(
            html_content,
            page_name,
        )

        all_records.extend(
            page_records
        )

    if not all_records:
        raise ValueError(
            "No drug catalog records were extracted."
        )

    catalog_df = pd.DataFrame(
        all_records
    )

    # Keep the first occurrence of each SKU across all source pages.
    original_count = len(catalog_df)

    catalog_df = catalog_df.drop_duplicates(
        subset=["sku_code"],
        keep="first",
    ).reset_index(drop=True)

    duplicate_count = (
        original_count - len(catalog_df)
    )

    logging.info(
        "Removed %s duplicate SKU records.",
        duplicate_count,
    )

    catalog_df = catalog_df.sort_values(
        by="sku_code"
    ).reset_index(drop=True)

    return catalog_df, len(page_names)


def export_csv(catalog_df, output_file):
    """Export a local backup of the normalized catalog."""

    output_path = resolve_path(
        output_file
    )

    output_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    catalog_df.to_csv(
        output_path,
        index=False,
        encoding="utf-8",
    )

    logging.info(
        "CSV backup exported to %s.",
        output_path,
    )


def load_database(engine, catalog_df):
    """Replace catalog staging data in one transaction."""

    with engine.begin() as connection:
        # Truncation prevents duplicates across reruns.
        connection.execute(
            text(
                "truncate table "
                "stg_scraped_drug_catalog"
            )
        )

        catalog_df.to_sql(
            name="stg_scraped_drug_catalog",
            con=connection,
            if_exists="append",
            index=False,
            method="multi",
        )

    logging.info(
        "PostgreSQL catalog load completed."
    )


def verify_results(engine):
    """Verify all expected database outcomes."""

    summary_query = text("""
        select
            count(*) as total_records,
            count(*) filter (
                where requires_cold_chain = true
            ) as cold_chain_records,
            count(*) filter (
                where requires_cold_chain = false
            ) as ambient_records
        from stg_scraped_drug_catalog
    """)

    manufacturer_query = text("""
        select manufacturer
        from stg_scraped_drug_catalog
        where sku_code = 'SKU-NEU-104'
    """)

    with engine.connect() as connection:
        summary = connection.execute(
            summary_query
        ).mappings().one()

        manufacturer = connection.execute(
            manufacturer_query
        ).scalar_one_or_none()

    total_records = summary[
        "total_records"
    ]

    cold_chain_records = summary[
        "cold_chain_records"
    ]

    ambient_records = summary[
        "ambient_records"
    ]

    if total_records != 5:
        raise RuntimeError(
            f"Expected 5 products, found "
            f"{total_records}."
        )

    if cold_chain_records != 4:
        raise RuntimeError(
            f"Expected 4 cold-chain products, "
            f"found {cold_chain_records}."
        )

    if ambient_records != 1:
        raise RuntimeError(
            f"Expected 1 ambient product, "
            f"found {ambient_records}."
        )

    if manufacturer != "UNKNOWN":
        raise RuntimeError(
            "SKU-NEU-104 should have manufacturer "
            f"UNKNOWN, found {manufacturer}."
        )

    logging.info(
        "Database verification passed."
    )


# =====================================================================
# Pipeline controller
# Function: main coordinates Parts A-D and guarantees final logging and
# resource cleanup for both successful and failed executions.
# =====================================================================


def main():
    """Control the complete web-scraping pipeline."""

    engine = None
    exit_code = 1

    # Configure logging before any work so startup failures are captured.
    setup_logging()

    logging.info(
        "%s_started_%s",
        script_name,
        datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
    )

    try:
        logging.info(
            "step_1: Load configuration started."
        )

        config = load_config()

        logging.info(
            "step_1 completed successfully."
        )

        logging.info(
            "step_2: Connect to PostgreSQL started."
        )

        engine = create_database_engine(
            config
        )

        logging.info(
            "step_2 completed successfully."
        )

        logging.info(
            "step_3: Initialize the destination table started."
        )

        initialize_database(
            engine,
            config["paths"]["sql_init_file"],
        )

        logging.info(
            "step_3 completed successfully."
        )

        logging.info(
            "step_4: Scrape and clean catalog pages started."
        )

        catalog_df, page_count = (
            scrape_all_pages(config)
        )

        logging.info(
            "step_4 completed successfully."
        )

        logging.info(
            "step_5: Export the catalog CSV started."
        )

        export_csv(
            catalog_df,
            config["paths"]["output_csv"],
        )

        logging.info(
            "step_5 completed successfully."
        )

        logging.info(
            "step_6: Load the PostgreSQL staging table started."
        )

        load_database(
            engine,
            catalog_df,
        )

        logging.info(
            "step_6 completed successfully."
        )

        logging.info(
            "step_7: Verify loaded catalog results started."
        )

        verify_results(engine)

        logging.info(
            "step_7 completed successfully."
        )

        cold_chain_count = int(
            catalog_df[
                "requires_cold_chain"
            ].sum()
        )

        logging.info(
            "Processing summary | "
            "HTML files parsed: %s | "
            "Drug records loaded: %s | "
            "Cold-chain products: %s",
            page_count,
            len(catalog_df),
            cold_chain_count,
        )

        exit_code = 0

    except Exception as error:
        logging.exception(
            "error: %s",
            error,
        )

    finally:
        try:
            if engine is not None:
                engine.dispose()

                logging.info(
                    "Database resources released."
                )

        except Exception as error:
            exit_code = 1

            logging.exception(
                "error while releasing database resources: %s",
                error,
            )

        finally:
            logging.info(
                "%s_ended_%s",
                script_name,
                datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
            )

            logging.shutdown()

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
