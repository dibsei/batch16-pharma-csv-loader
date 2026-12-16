######################################################################
#                                                                    #
#  Project Name  : Batch 16 Python Task 2                            #
#  File Name     : csv_to_db_loader.py                               #
#  Author        : Dibya Dyuti Bhalla                                #
#  Created Date  : 16-12-2026                                       #
#  Modified By   : Dibya Dyuti Bhalla                                #
#  Modified Date : 16-12-2026                                       #
#  Version       : 1.0                                               #
#  Language      : Python 3.10+                                      #
#  Database      : PostgreSQL                                        #
#                                                                    #
#  Description   : Validates, cleans and loads pharmaceutical CSV    #
#                  order feeds into PostgreSQL.                      #
#                                                                    #
######################################################################

# Step 1: Read configuration values.
# Step 2: Configure terminal and file logging.
# Step 3: Connect to PostgreSQL.
# Step 4: Create the database tables.
# Step 5: Scan incoming CSV files.
# Step 6: Validate file size and required columns.
# Step 7: Reject invalid files and write audit records.
# Step 8: Clean valid CSV files using pandas.
# Step 9: Remove invalid records and duplicate order IDs.
# Step 10: Calculate net order amounts.
# Step 11: Delete matching database records for idempotency.
# Step 12: Insert the cleaned records and audit information.
# Step 13: Archive successfully processed files.
# Step 14: Dispose database resources.

import configparser
import logging
import shutil
import sys

from datetime import datetime
from pathlib import Path

import pandas as pd
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import URL


base_dir = Path(__file__).resolve().parent.parent

required_columns = {
    "order_id",
    "hcp_name",
    "territory",
    "drug_code",
    "vials_qty",
    "unit_price",
    "rebate_pct",
    "order_date",
    "status",
}

string_columns = [
    "order_id",
    "hcp_name",
    "territory",
    "drug_code",
    "status",
]


# Part A: Read runtime settings from config/settings.ini.
def load_config():
    config_path = base_dir / "config" / "settings.ini"

    if not config_path.exists():
        raise FileNotFoundError(
            f"Configuration file not found: {config_path}"
        )

    config = configparser.ConfigParser(interpolation=None)
    config.read(config_path, encoding="utf-8")

    return config


def resolve_path(path_value):
    return base_dir / Path(path_value)


# Part A: Log every operation to stdout and the configured log file.
def setup_logging(log_file):
    log_path = resolve_path(log_file)

    log_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(
                log_path,
                encoding="utf-8"
            ),
        ],
    )


# Part A: Create and verify the PostgreSQL connection.
def create_db_engine(config):
    db = config["database"]

    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=db["user"],
        password=db["password"],
        host=db["host"],
        port=int(db["port"]),
        database=db["dbname"],
    )

    logging.info("step_3: Connecting to PostgreSQL started.")

    engine = create_engine(
        database_url,
        pool_pre_ping=True
    )

    with engine.connect() as conn:
        conn.execute(text("select 1"))

    logging.info("step_3: PostgreSQL connection completed successfully.")

    return engine


# Part A: Execute the table DDL in a transaction.
def initialize_database(engine, sql_init_file):
    sql_path = resolve_path(sql_init_file)

    if not sql_path.exists():
        raise FileNotFoundError(
            f"SQL initialization file not found: {sql_path}"
        )

    logging.info("step_4: Database table initialization started.")

    sql_script = sql_path.read_text(encoding="utf-8")

    with engine.begin() as conn:
        conn.exec_driver_sql(sql_script)

    logging.info(
        "step_4: Database tables initialized successfully using %s.",
        sql_path.name
    )


# Part A: Create the required runtime directories when absent.
def create_directories(config):
    paths = config["paths"]

    directories = [
        resolve_path(paths["incoming_dir"]),
        resolve_path(paths["archive_dir"]),
        resolve_path(paths["rejected_dir"]),
        resolve_path(paths["log_file"]).parent,
    ]

    for directory in directories:
        directory.mkdir(
            parents=True,
            exist_ok=True
        )


# Parts B and D: Persist rejected or successful file metrics.
def write_audit(
    engine,
    file_name,
    file_size_kb,
    status,
    rows_read,
    rows_loaded,
    remarks,
):
    audit_query = text("""
        insert into csv_load_audit (
            file_name,
            file_size_kb,
            status,
            rows_read,
            rows_loaded,
            remarks
        )
        values (
            :file_name,
            :file_size_kb,
            :status,
            :rows_read,
            :rows_loaded,
            :remarks
        )
    """)

    with engine.begin() as conn:
        conn.execute(
            audit_query,
            {
                "file_name": file_name,
                "file_size_kb": file_size_kb,
                "status": status,
                "rows_read": rows_read,
                "rows_loaded": rows_loaded,
                "remarks": remarks,
            },
        )


# Parts B and D: Move processed files to their final directory.
def move_file(file_path, destination_directory):
    destination = destination_directory / file_path.name

    if destination.exists():
        destination.unlink()

    shutil.move(
        str(file_path),
        str(destination)
    )

    return destination


# Part B: Audit and divert a file that fails validation.
def reject_file(
    engine,
    file_path,
    file_size_kb,
    rejected_directory,
    remarks,
):
    write_audit(
        engine=engine,
        file_name=file_path.name,
        file_size_kb=file_size_kb,
        status="REJECTED",
        rows_read=0,
        rows_loaded=0,
        remarks=remarks,
    )

    destination = move_file(
        file_path,
        rejected_directory
    )

    logging.warning(
        "step_7: Rejected %s: %s. Moved to %s.",
        file_path.name,
        remarks,
        destination
    )


# Part B: Check the header for all nine required columns.
def validate_schema(file_path):
    header_df = pd.read_csv(
        file_path,
        nrows=0
    )

    normalized_headers = {
        str(column).strip()
        for column in header_df.columns
    }

    missing_columns = (
        required_columns - normalized_headers
    )

    return missing_columns


# Part C: Clean, transform, and deduplicate validated CSV data.
def clean_dataframe(file_path):
    logging.info("step_8: Reading %s started.", file_path.name)

    df = pd.read_csv(file_path)

    rows_read = len(df)

    logging.info(
        "step_8 completed successfully for %s (%s raw rows).",
        file_path.name,
        rows_read
    )

    df.columns = [
        str(column).strip()
        for column in df.columns
    ]

    # Part C: Trim and uppercase string fields; blanks become nulls.
    for column in string_columns:
        df[column] = (
            df[column]
            .astype("string")
            .str.strip()
            .str.upper()
            .replace("", pd.NA)
        )

    rows_before_mandatory_check = len(df)

    # Part C: Remove rows missing mandatory order or drug identifiers.
    df = df.dropna(
        subset=["order_id", "drug_code"]
    ).copy()

    invalid_rows_removed = (
        rows_before_mandatory_check - len(df)
    )

    logging.info(
        "step_9: %s invalid rows removed due to missing "
        "order_id or drug_code.",
        invalid_rows_removed
    )

    # Part C: Cast numeric fields and default missing rebates to zero.
    df["rebate_pct"] = (
        pd.to_numeric(
            df["rebate_pct"],
            errors="coerce"
        )
        .fillna(0.00)
        .astype(float)
    )

    df["vials_qty"] = pd.to_numeric(
        df["vials_qty"],
        errors="raise"
    ).astype(int)

    df["unit_price"] = pd.to_numeric(
        df["unit_price"],
        errors="raise"
    ).astype(float)

    # Part C: Normalize mixed input dates for the SQL DATE column.
    df["order_date"] = pd.to_datetime(
        df["order_date"],
        format="mixed",
        dayfirst=True,
        errors="raise"
    ).dt.date

    rows_before_deduplication = len(df)

    # Part C: Keep the last occurrence of each order ID.
    df = df.drop_duplicates(
        subset=["order_id"],
        keep="last"
    ).copy()

    duplicates_removed = (
        rows_before_deduplication - len(df)
    )

    logging.info(
        "step_9: %s duplicate order rows removed.",
        duplicates_removed
    )

    # Part C: Calculate the rebate-adjusted amount for each order.
    df["net_amount"] = (
        df["vials_qty"]
        * df["unit_price"]
        * (1 - df["rebate_pct"] / 100.0)
    ).round(2)

    logging.info("step_10: Net amount calculation completed successfully.")

    # Part C: Map the source status field to the target schema.
    df = df.rename(
        columns={"status": "order_status"}
    )

    target_columns = [
        "order_id",
        "hcp_name",
        "territory",
        "drug_code",
        "vials_qty",
        "unit_price",
        "rebate_pct",
        "net_amount",
        "order_date",
        "order_status",
    ]

    return df[target_columns], rows_read


# Part D: Load cleaned rows and the success audit transactionally.
def load_dataframe(
    engine,
    df,
    file_name,
    file_size_kb,
):
    order_ids = df["order_id"].tolist()

    # Part D: Delete matching keys first to make reruns idempotent.
    delete_query = text("""
        delete from pharma_clean_orders
        where order_id in :order_ids
    """).bindparams(
        bindparam(
            "order_ids",
            expanding=True
        )
    )

    audit_query = text("""
        insert into csv_load_audit (
            file_name,
            file_size_kb,
            status,
            rows_read,
            rows_loaded,
            remarks
        )
        values (
            :file_name,
            :file_size_kb,
            'SUCCESS',
            :rows_read,
            :rows_loaded,
            'Loaded successfully after cleansing and deduplication'
        )
    """)

    with engine.begin() as conn:
        logging.info(
            "step_11: Idempotent delete started for %s order IDs.",
            len(order_ids)
        )

        if order_ids:
            conn.execute(
                delete_query,
                {"order_ids": order_ids}
            )

        logging.info("step_11 completed successfully.")

        # Part D: Append the cleaned batch to pharma_clean_orders.
        logging.info("step_12: Loading cleaned rows and audit record started.")
        df.to_sql(
            name="pharma_clean_orders",
            con=conn,
            if_exists="append",
            index=False,
            method="multi"
        )

        # Part D: Record rows read and loaded for traceability.
        conn.execute(
            audit_query,
            {
                "file_name": file_name,
                "file_size_kb": file_size_kb,
                "rows_read": int(df.attrs["rows_read"]),
                "rows_loaded": len(df),
            },
        )

    logging.info("step_12 completed successfully.")


# Parts B-D: Apply validation, cleansing, loading, and file routing.
def process_file(
    engine,
    file_path,
    archive_directory,
    rejected_directory,
    min_file_size_kb,
):
    file_size_kb = round(
        file_path.stat().st_size / 1024.0,
        2
    )

    logging.info(
        "step_6: Validating %s (%.2f KB).",
        file_path.name,
        file_size_kb
    )

    # Part B: Reject files below the configured size threshold.
    if file_size_kb < min_file_size_kb:
        reject_file(
            engine=engine,
            file_path=file_path,
            file_size_kb=file_size_kb,
            rejected_directory=rejected_directory,
            remarks="File size below minimum KB threshold",
        )
        return

    try:
        # Part B: Reject files whose header is incomplete.
        missing_columns = validate_schema(file_path)

        if missing_columns:
            remarks = (
                "Missing required columns: "
                + ", ".join(sorted(missing_columns))
            )

            reject_file(
                engine=engine,
                file_path=file_path,
                file_size_kb=file_size_kb,
                rejected_directory=rejected_directory,
                remarks=remarks,
            )
            return

        logging.info(
            "step_6 completed successfully for %s.",
            file_path.name
        )

        cleaned_df, rows_read = clean_dataframe(
            file_path
        )

        cleaned_df.attrs["rows_read"] = rows_read

        load_dataframe(
            engine=engine,
            df=cleaned_df,
            file_name=file_path.name,
            file_size_kb=file_size_kb,
        )

        # Part D: Archive only after a successful database transaction.
        destination = move_file(
            file_path,
            archive_directory
        )

        logging.info(
            "step_12: Successfully loaded %s rows from %s.",
            len(cleaned_df),
            file_path.name
        )

        logging.info(
            "step_13: File archived successfully at %s.",
            destination
        )

    except Exception as error:
        logging.exception(
            "Failed to process %s.",
            file_path.name
        )

        write_audit(
            engine=engine,
            file_name=file_path.name,
            file_size_kb=file_size_kb,
            status="REJECTED",
            rows_read=0,
            rows_loaded=0,
            remarks=f"Processing error: {error}",
        )

        move_file(
            file_path,
            rejected_directory
        )


# Section 4: Log the target and audit table verification outputs.
def verify_database(engine):
    logging.info("Verification: Database validation started.")

    with engine.connect() as conn:
        orders = conn.execute(
            text("""
                select
                    order_id,
                    hcp_name,
                    territory,
                    drug_code,
                    vials_qty,
                    unit_price,
                    rebate_pct,
                    net_amount,
                    order_date,
                    order_status
                from pharma_clean_orders
                order by order_id
            """)
        ).mappings().all()

        audits = conn.execute(
            text("""
                select
                    audit_id,
                    file_name,
                    file_size_kb,
                    status,
                    rows_read,
                    rows_loaded,
                    remarks
                from csv_load_audit
                order by audit_id
            """)
        ).mappings().all()

    logging.info(
        "Verification: pharma_clean_orders contains %s rows.",
        len(orders)
    )

    for order in orders:
        logging.info(
            "%s | %s | %s | Net amount: %s",
            order["order_id"],
            order["hcp_name"],
            order["order_status"],
            order["net_amount"]
        )

    logging.info(
        "Verification: csv_load_audit contains %s rows.",
        len(audits)
    )

    for audit in audits:
        logging.info(
            "%s | %s | Read: %s | Loaded: %s",
            audit["file_name"],
            audit["status"],
            audit["rows_read"],
            audit["rows_loaded"]
        )


# Parts A-D: Orchestrate initialization and sorted CSV processing.
def main():
    engine = None
    completed_successfully = False

    try:
        config = load_config()
        setup_logging(
            config["paths"]["log_file"]
        )

        script_name = Path(__file__).name
        started_at = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
        logging.info("%s started at %s.", script_name, started_at)
        logging.info("step_1: Reading configuration file started.")
        logging.info("step_1 completed successfully.")
        logging.info("step_2: Configuring logging and directories started.")

        create_directories(config)

        logging.info("step_2 completed successfully.")

        engine = create_db_engine(config)

        initialize_database(
            engine,
            config["paths"]["sql_init_file"]
        )

        incoming_directory = resolve_path(
            config["paths"]["incoming_dir"]
        )

        archive_directory = resolve_path(
            config["paths"]["archive_dir"]
        )

        rejected_directory = resolve_path(
            config["paths"]["rejected_dir"]
        )

        min_file_size_kb = config.getfloat(
            "validation",
            "min_file_size_kb"
        )

        logging.info("step_5: Scanning incoming CSV files started.")

        csv_files = sorted(
            incoming_directory.glob("*.csv")
        )

        logging.info(
            "step_5 completed successfully; %s CSV files found.",
            len(csv_files)
        )

        if not csv_files:
            logging.warning(
                "No CSV files found in %s.",
                incoming_directory
            )

        for file_path in csv_files:
            process_file(
                engine=engine,
                file_path=file_path,
                archive_directory=archive_directory,
                rejected_directory=rejected_directory,
                min_file_size_kb=min_file_size_kb,
            )

        verify_database(engine)

        completed_successfully = True

        return 0

    except Exception as error:
        logging.exception(
            "CSV ingestion pipeline failed: %s",
            error
        )

        return 1

    finally:
        if engine is not None:
            engine.dispose()

            logging.info("step_14: Database engine disposed successfully.")

        if completed_successfully:
            completed_at = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
            logging.info("%s completed at %s.", script_name, completed_at)


if __name__ == "__main__":
    sys.exit(main())
