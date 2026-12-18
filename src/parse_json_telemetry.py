######################################################################
#                                                                    #
#  Project Name  : Batch 16 Python Task 4                            #
#  File Name     : parse_json_telemetry.py                           #
#  Author        : Dibya Dyuti Bhalla                                #
#  Created Date  : 18-12-2026                                       #
#  Modified By   : Dibya Dyuti Bhalla                                #
#  Modified Date : 18-12-2026                                       #
#  Version       : 1.0                                               #
#  Language      : Python 3.10+                                      #
#  Database      : PostgreSQL                                        #
#                                                                    #
#  Description   : Parses nested cold-chain JSON telemetry,          #
#                  evaluates temperature compliance and loads        #
#                  flattened records into PostgreSQL.                #
#                                                                    #
######################################################################
# Pseudocode:
# 1. Start logging and load configuration.
# 2. Connect to PostgreSQL and initialize staging tables.
# 3. Read and validate the JSON telemetry file.
# 4. Flatten readings and determine temperature compliance.
# 5. Load the transformed records into PostgreSQL.
# 6. Verify persisted row and excursion counts.
# 7. Release resources and end logging.

import configparser
import json
import logging
import sys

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
    """Convert a configured relative path into a complete path."""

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

    # Test the connection before processing data.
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

def parse_json_file(
    input_file,
    minimum_temperature,
    maximum_temperature,
):
    """Read, flatten and validate the JSON telemetry feed."""

    json_path = resolve_path(input_file)

    if not json_path.exists():
        raise FileNotFoundError(
            f"JSON input file not found: {json_path}"
        )

    try:
        with json_path.open(
            mode="r",
            encoding="utf-8"
        ) as json_file:
            payload = json.load(json_file)

    except json.JSONDecodeError as error:
        raise ValueError(
            "JSON parsing failed."
        ) from error

    if not isinstance(payload, list):
        raise ValueError(
            "The JSON root must contain a list of shipments."
        )

    flattened_records = []

    for shipment in payload:
        # Safely access nested dictionaries.
        carrier = shipment.get("carrier") or {}
        route = shipment.get("route") or {}
        readings = shipment.get("readings") or []

        shipment_id = (
            shipment.get("shipment_id")
            or "UNKNOWN"
        )

        carrier_name = (
            carrier.get("name")
            or "UNKNOWN"
        )

        origin_hub = (
            route.get("origin_hub")
            or "UNKNOWN"
        )

        destination_site = (
            route.get("destination_site")
            or "UNKNOWN"
        )

        for reading in readings:
            timestamp_value = reading.get(
                "timestamp"
            )

            temperature_value = reading.get(
                "temp_celsius"
            )

            if timestamp_value is None:
                raise ValueError(
                    f"Missing timestamp for {shipment_id}."
                )

            if temperature_value is None:
                raise ValueError(
                    f"Missing temperature for {shipment_id}."
                )

            temperature = float(
                temperature_value
            )

            if (
                temperature < minimum_temperature
                or temperature > maximum_temperature
            ):
                compliance_status = (
                    "EXCURSION_BREACH"
                )
            else:
                compliance_status = "SAFE"

            flattened_records.append(
                {
                    "shipment_id": shipment_id,
                    "carrier_name": carrier_name,
                    "origin_hub": origin_hub,
                    "destination_site": (
                        destination_site
                    ),
                    "sensor_timestamp": (
                        pd.to_datetime(
                            timestamp_value,
                            errors="raise"
                        )
                    ),
                    "temp_celsius": round(
                        temperature,
                        2
                    ),
                    "compliance_status": (
                        compliance_status
                    ),
                }
            )

    if not flattened_records:
        raise ValueError(
            "No telemetry readings were found."
        )

    telemetry_df = pd.DataFrame(
        flattened_records
    )

    return telemetry_df


def load_json_records(engine, telemetry_df):
    """Replace staging data in one atomic transaction."""

    with engine.begin() as connection:
        # Truncation makes reruns idempotent.
        connection.execute(
            text(
                "truncate table "
                "stg_json_cold_chain "
                "restart identity"
            )
        )

        telemetry_df.to_sql(
            name="stg_json_cold_chain",
            con=connection,
            if_exists="append",
            index=False,
            method="multi",
        )

def verify_json_results(engine):
    """Verify the loaded record and excursion counts."""

    verification_query = text("""
        select
            count(*) as total_rows,
            count(*) filter (
                where compliance_status =
                'EXCURSION_BREACH'
            ) as excursion_count
        from stg_json_cold_chain
    """)

    with engine.connect() as connection:
        result = connection.execute(
            verification_query
        ).mappings().one()

    total_rows = result["total_rows"]
    excursion_count = result["excursion_count"]

    if total_rows != 4:
        raise RuntimeError(
            f"Expected 4 JSON rows, found {total_rows}."
        )

    if excursion_count != 2:
        raise RuntimeError(
            "Expected 2 temperature excursions, "
            f"found {excursion_count}."
        )


def main():
    """Control the complete JSON processing pipeline."""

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

        minimum_temperature = (
            config["compliance"].getfloat(
                "min_safe_temp_c"
            )
        )

        maximum_temperature = (
            config["compliance"].getfloat(
                "max_safe_temp_c"
            )
        )

        step_number += 1
        telemetry_df = run_step(
            step_number,
            "Parse and validate JSON telemetry",
            parse_json_file,
            config["paths"]["json_input_file"],
            minimum_temperature,
            maximum_temperature,
        )

        step_number += 1
        run_step(
            step_number,
            "Load JSON telemetry into PostgreSQL",
            load_json_records,
            engine,
            telemetry_df,
        )

        step_number += 1
        run_step(
            step_number,
            "Verify persisted JSON telemetry",
            verify_json_results,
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
