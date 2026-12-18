######################################################################
#                                                                    #
#  Project Name  : Batch 16 Python Task 4                            #
#  File Name     : parse_xml_asn.py                                  #
#  Author        : Dibya Dyuti Bhalla                                #
#  Created Date  : 18-12-2026                                       #
#  Modified By   : Dibya Dyuti Bhalla                                #
#  Modified Date : 18-12-2026                                       #
#  Version       : 1.0                                               #
#  Language      : Python 3.10+                                      #
#  Database      : PostgreSQL                                        #
#                                                                    #
#  Description   : Parses an XML supplier ASN, flattens line items,  #
#                  calculates shipment values and loads PostgreSQL.  #
#                                                                    #
######################################################################

# Pseudocode:
# 1. Start logging and load configuration.
# 2. Connect to PostgreSQL and initialize staging tables.
# 3. Read and validate the XML ASN file.
# 4. Flatten items and calculate shipment values.
# 5. Load the transformed records into PostgreSQL.
# 6. Verify persisted rows and total shipment value.
# 7. Release resources and end logging.

import configparser
import logging
import sys
import xml.etree.ElementTree as ET

from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

# Locate the root project directory.
base_dir = Path(__file__).resolve().parent.parent
script_name = Path(__file__).name
timestamp_format = "%d/%m/%Y %H:%M:%S"


def configured_log_file(project_dir):
    """Return the configured log path, with a safe startup fallback."""

    default_log_file = project_dir / "logs" / "json_xml_parser.log"
    config_path = project_dir / "config" / "settings.ini"

    try:
        config = configparser.ConfigParser(interpolation=None)

        if not config.read(config_path, encoding="utf-8"):
            return default_log_file

        configured_path = config.get(
            "paths",
            "log_file",
            fallback=str(default_log_file),
        )

        log_path = Path(configured_path)

        if not log_path.is_absolute():
            log_path = project_dir / log_path

        return log_path

    except (configparser.Error, OSError):
        return default_log_file


def setup_logging(log_path):
    """Write identical messages to the terminal and appended log file."""

    log_path.parent.mkdir(parents=True, exist_ok=True)

    formatter = logging.Formatter("%(message)s")
    console_handler = logging.StreamHandler(sys.stdout)
    file_handler = logging.FileHandler(
        log_path,
        mode="a",
        encoding="utf-8",
    )

    console_handler.setFormatter(formatter)
    file_handler.setFormatter(formatter)

    logging.basicConfig(
        level=logging.INFO,
        handlers=[console_handler, file_handler],
        force=True,
    )


def log_script_boundary(current_script_name, boundary):
    """Log a script start or end entry with the required timestamp."""

    timestamp = datetime.now().strftime(timestamp_format)
    logging.info("%s_%s_%s", current_script_name, boundary, timestamp)


def run_step(step_number, description, operation, *args, **kwargs):
    """Run one operation and log its start and successful completion."""

    logging.info(
        "step_%s: %s started.",
        step_number,
        description,
    )

    result = operation(*args, **kwargs)

    logging.info(
        "step_%s completed successfully.",
        step_number,
    )

    return result


def resolve_path(relative_path):
    """Convert a relative configured path into a complete path."""

    return base_dir / Path(relative_path)


def load_config():
    """Read application settings from settings.ini."""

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

    config.read(
        config_path,
        encoding="utf-8"
    )

    return config


def create_database_engine(config):
    """Create and test the PostgreSQL connection."""

    database = config["database"]

    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=database["user"],
        password=database["password"],
        host=database["host"],
        port=int(database["port"]),
        database=database["dbname"],
    )

    engine = create_engine(
        database_url,
        pool_pre_ping=True
    )

    with engine.connect() as connection:
        connection.execute(text("select 1"))

    return engine


def initialize_database(engine, sql_file):
    """Create the required staging tables."""

    sql_path = resolve_path(sql_file)

    if not sql_path.exists():
        raise FileNotFoundError(
            f"SQL initialization file not found: {sql_path}"
        )

    sql_script = sql_path.read_text(
        encoding="utf-8"
    )

    with engine.begin() as connection:
        connection.exec_driver_sql(sql_script)

def required_text(item, tag_name):
    """Extract and validate required child-element text."""

    value = item.findtext(
        tag_name,
        default=""
    ).strip()

    if not value:
        raise ValueError(
            f"Missing XML element: {tag_name}"
        )

    return value


def parse_xml_file(input_file):
    """Read and flatten the XML supplier ASN document."""

    xml_path = resolve_path(input_file)

    if not xml_path.exists():
        raise FileNotFoundError(
            f"XML input file not found: {xml_path}"
        )

    try:
        document = ET.parse(xml_path)

    except ET.ParseError as error:
        raise ValueError(
            "XML parsing failed."
        ) from error

    root = document.getroot()

    # Read root-level XML attributes.
    asn_id = root.get("asn_id")
    supplier_name = root.get("supplier")

    if not asn_id:
        raise ValueError(
            "Missing asn_id root attribute."
        )

    if not supplier_name:
        raise ValueError(
            "Missing supplier root attribute."
        )

    shipment_header = root.find(
        "ShipmentHeader"
    )

    if shipment_header is None:
        raise ValueError(
            "ShipmentHeader element not found."
        )

    dispatch_date = shipment_header.get(
        "dispatch_date"
    )

    if not dispatch_date:
        raise ValueError(
            "Missing dispatch_date attribute."
        )

    dispatch_date = pd.to_datetime(
        dispatch_date,
        errors="raise"
    ).date()

    flattened_records = []

    # Each Item element becomes one database record.
    for item in root.findall("./Items/Item"):
        drug_code = required_text(
            item,
            "drug_code"
        )

        batch_number = required_text(
            item,
            "batch_no"
        )

        shipped_vials = int(
            required_text(
                item,
                "shipped_vials"
            )
        )

        unit_cost = float(
            required_text(
                item,
                "unit_cost_usd"
            )
        )

        if shipped_vials <= 0:
            raise ValueError(
                f"Invalid vial quantity for {drug_code}."
            )

        if unit_cost < 0:
            raise ValueError(
                f"Invalid unit cost for {drug_code}."
            )

        line_total = round(
            shipped_vials * unit_cost,
            2
        )

        flattened_records.append(
            {
                "asn_id": asn_id,
                "supplier_name": supplier_name,
                "dispatch_date": dispatch_date,
                "drug_code": drug_code,
                "batch_no": batch_number,
                "shipped_vials": shipped_vials,
                "unit_cost_usd": round(
                    unit_cost,
                    2
                ),
                "line_total_usd": line_total,
            }
        )

    if not flattened_records:
        raise ValueError(
            "No XML item records were found."
        )

    asn_df = pd.DataFrame(
        flattened_records
    )

    return asn_df


def load_xml_records(engine, asn_df):
    """Replace the XML staging data transactionally."""

    with engine.begin() as connection:
        connection.execute(
            text(
                "truncate table "
                "stg_xml_supplier_asn "
                "restart identity"
            )
        )

        asn_df.to_sql(
            name="stg_xml_supplier_asn",
            con=connection,
            if_exists="append",
            index=False,
            method="multi",
        )

def verify_xml_results(engine):
    """Verify the XML row count and shipment value."""

    verification_query = text("""
        select
            count(*) as total_rows,
            coalesce(
                sum(line_total_usd),
                0
            ) as total_asn_value
        from stg_xml_supplier_asn
    """)

    with engine.connect() as connection:
        result = connection.execute(
            verification_query
        ).mappings().one()

    total_rows = result["total_rows"]
    total_asn_value = float(
        result["total_asn_value"]
    )

    if total_rows != 3:
        raise RuntimeError(
            f"Expected 3 XML rows, found {total_rows}."
        )

    if round(total_asn_value, 2) != 162600.00:
        raise RuntimeError(
            "Expected ASN value 162600.00, "
            f"found {total_asn_value:.2f}."
        )


def main():
    """Control the complete XML processing pipeline."""

    engine = None
    exit_code = 0
    step_number = 0

    setup_logging(
        configured_log_file(base_dir)
    )

    log_script_boundary(
        script_name,
        "started",
    )

    try:
        step_number += 1
        config = run_step(
            step_number,
            "Load application configuration",
            load_config,
        )

        step_number += 1
        engine = run_step(
            step_number,
            "Connect to the PostgreSQL database",
            create_database_engine,
            config,
        )

        step_number += 1
        run_step(
            step_number,
            "Initialize database staging tables",
            initialize_database,
            engine,
            config["paths"]["sql_init_file"],
        )

        step_number += 1
        asn_df = run_step(
            step_number,
            "Parse and validate XML ASN data",
            parse_xml_file,
            config["paths"]["xml_input_file"],
        )

        step_number += 1
        run_step(
            step_number,
            "Load XML ASN data into PostgreSQL",
            load_xml_records,
            engine,
            asn_df,
        )

        step_number += 1
        run_step(
            step_number,
            "Verify persisted XML ASN data",
            verify_xml_results,
            engine,
        )

    except Exception as error:
        logging.exception(
            "Error while executing step_%s: %s",
            step_number,
            error,
        )

        exit_code = 1

    finally:
        if engine is not None:
            step_number += 1

            try:
                run_step(
                    step_number,
                    "Release database resources",
                    engine.dispose,
                )

            except Exception as error:
                logging.exception(
                    "Error while executing step_%s: %s",
                    step_number,
                    error,
                )

                exit_code = 1

        log_script_boundary(
            script_name,
            "ended",
        )

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
