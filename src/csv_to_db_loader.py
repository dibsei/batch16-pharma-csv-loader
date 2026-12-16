"""Validate, cleanse, and load pharmaceutical order CSV files into PostgreSQL.

Runtime settings come from ``config/settings.ini``. Each incoming CSV is
validated before it is read in full. Valid records are normalized and loaded
transactionally; invalid files are audited and moved to the rejected folder.
"""

import configparser
import logging
import shutil
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.engine import Engine, URL


PROJECT_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_COLUMNS = {
    "order_id", "hcp_name", "territory", "drug_code", "vials_qty",
    "unit_price", "rebate_pct", "order_date", "status",
}
STRING_COLUMNS = ["order_id", "hcp_name", "territory", "drug_code", "status"]
TARGET_COLUMNS = [
    "order_id", "hcp_name", "territory", "drug_code", "vials_qty",
    "unit_price", "rebate_pct", "net_amount", "order_date", "order_status",
]

SUCCESS_REMARKS = "Loaded successfully after cleansing and deduplication"
SIZE_REJECTION_REMARKS = "File size below minimum KB threshold"


def load_config() -> configparser.ConfigParser:
    """Load the local runtime configuration file."""
    config_path = PROJECT_ROOT / "config" / "settings.ini"
    if not config_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    config = configparser.ConfigParser(interpolation=None)
    config.read(config_path, encoding="utf-8")
    return config


def resolve_path(path_value: str) -> Path:
    """Resolve a configured project-relative path to an absolute path."""
    return PROJECT_ROOT / Path(path_value)


def setup_logging(log_file: str) -> None:
    """Send pipeline logs to both the terminal and the configured log file."""
    log_path = resolve_path(log_file)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_path, encoding="utf-8"),
        ],
    )


def create_db_engine(config: configparser.ConfigParser) -> Engine:
    """Create and verify a PostgreSQL SQLAlchemy engine."""
    database = config["database"]
    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=database["user"],
        password=database["password"],
        host=database["host"],
        port=int(database["port"]),
        database=database["dbname"],
    )

    logging.info("Initializing PostgreSQL connection.")
    engine = create_engine(database_url, pool_pre_ping=True)

    # Fail before processing files if the configured database is unavailable.
    with engine.connect() as connection:
        connection.execute(text("select 1"))

    logging.info("Database connection established successfully.")
    return engine


def initialize_database(engine: Engine, sql_init_file: str) -> None:
    """Create the order and audit tables from the configured SQL script."""
    sql_path = resolve_path(sql_init_file)
    if not sql_path.exists():
        raise FileNotFoundError(f"SQL initialization file not found: {sql_path}")

    with engine.begin() as connection:
        connection.exec_driver_sql(sql_path.read_text(encoding="utf-8"))
    logging.info("Database tables initialized using %s.", sql_path.name)


def create_directories(config: configparser.ConfigParser) -> None:
    """Create every runtime directory required by the pipeline."""
    paths = config["paths"]
    directories = [
        resolve_path(paths["incoming_dir"]),
        resolve_path(paths["archive_dir"]),
        resolve_path(paths["rejected_dir"]),
        resolve_path(paths["log_file"]).parent,
    ]
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)


def write_audit(
    engine: Engine,
    *,
    file_name: str,
    file_size_kb: float,
    status: str,
    rows_read: int,
    rows_loaded: int,
    remarks: str,
) -> None:
    """Persist one file-processing result in the audit table."""
    audit_query = text("""
        insert into csv_load_audit (
            file_name, file_size_kb, status, rows_read, rows_loaded, remarks
        )
        values (
            :file_name, :file_size_kb, :status, :rows_read, :rows_loaded, :remarks
        )
    """)
    with engine.begin() as connection:
        connection.execute(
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


def move_file(file_path: Path, destination_directory: Path) -> Path:
    """Move a processed file, replacing an earlier copy from a previous run."""
    destination = destination_directory / file_path.name
    if destination.exists():
        destination.unlink()
    shutil.move(str(file_path), str(destination))
    return destination


def reject_file(
    engine: Engine,
    file_path: Path,
    file_size_kb: float,
    rejected_directory: Path,
    remarks: str,
) -> None:
    """Audit and divert a file that did not pass a validation gate."""
    write_audit(
        engine,
        file_name=file_path.name,
        file_size_kb=file_size_kb,
        status="REJECTED",
        rows_read=0,
        rows_loaded=0,
        remarks=remarks,
    )
    destination = move_file(file_path, rejected_directory)
    logging.warning(
        "Rejected file %s: %s. Moved to %s.",
        file_path.name,
        remarks,
        destination,
    )


def validate_schema(file_path: Path) -> set[str]:
    """Read only the CSV header and return any missing required columns."""
    header = pd.read_csv(file_path, nrows=0)
    normalized_headers = {str(column).strip() for column in header.columns}
    return REQUIRED_COLUMNS - normalized_headers


def clean_dataframe(file_path: Path) -> tuple[pd.DataFrame, int]:
    """Normalize, validate, deduplicate, and enrich one valid CSV file."""
    dataframe = pd.read_csv(file_path)
    rows_read = len(dataframe)
    logging.info("%s contains %s raw rows.", file_path.name, rows_read)
    dataframe.columns = [str(column).strip() for column in dataframe.columns]

    # Normalize business identifiers and labels before null and duplicate checks.
    for column in STRING_COLUMNS:
        dataframe[column] = (
            dataframe[column]
            .astype("string")
            .str.strip()
            .str.upper()
            .replace("", pd.NA)
        )

    rows_before_validation = len(dataframe)
    dataframe = dataframe.dropna(subset=["order_id", "drug_code"]).copy()
    invalid_rows_removed = rows_before_validation - len(dataframe)
    logging.info(
        "%s invalid rows removed due to missing order_id or drug_code.",
        invalid_rows_removed,
    )

    dataframe["rebate_pct"] = (
        pd.to_numeric(dataframe["rebate_pct"], errors="coerce")
        .fillna(0.00)
        .astype(float)
    )
    dataframe["vials_qty"] = pd.to_numeric(
        dataframe["vials_qty"], errors="raise"
    ).astype(int)
    dataframe["unit_price"] = pd.to_numeric(
        dataframe["unit_price"], errors="raise"
    ).astype(float)
    dataframe["order_date"] = pd.to_datetime(
        dataframe["order_date"],
        format="mixed",
        dayfirst=True,
        errors="raise",
    ).dt.date

    # A later record in the same batch is treated as the latest order version.
    rows_before_deduplication = len(dataframe)
    dataframe = dataframe.drop_duplicates(subset=["order_id"], keep="last").copy()
    duplicates_removed = rows_before_deduplication - len(dataframe)
    logging.info("%s duplicate order rows removed.", duplicates_removed)

    dataframe["net_amount"] = (
        dataframe["vials_qty"]
        * dataframe["unit_price"]
        * (1 - dataframe["rebate_pct"] / 100.0)
    ).round(2)
    dataframe = dataframe.rename(columns={"status": "order_status"})
    return dataframe[TARGET_COLUMNS], rows_read


def load_dataframe(
    engine: Engine,
    dataframe: pd.DataFrame,
    rows_read: int,
    file_name: str,
    file_size_kb: float,
) -> None:
    """Replace matching orders and audit the successful load atomically."""
    order_ids = dataframe["order_id"].tolist()
    delete_query = text("""
        delete from pharma_clean_orders
        where order_id in :order_ids
    """).bindparams(bindparam("order_ids", expanding=True))
    audit_query = text("""
        insert into csv_load_audit (
            file_name, file_size_kb, status, rows_read, rows_loaded, remarks
        )
        values (
            :file_name, :file_size_kb, 'SUCCESS',
            :rows_read, :rows_loaded, :remarks
        )
    """)

    # These operations share one transaction, so a failure rolls back the
    # complete database change for this file.
    with engine.begin() as connection:
        if order_ids:
            connection.execute(delete_query, {"order_ids": order_ids})
        dataframe.to_sql(
            name="pharma_clean_orders",
            con=connection,
            if_exists="append",
            index=False,
            method="multi",
        )
        connection.execute(
            audit_query,
            {
                "file_name": file_name,
                "file_size_kb": file_size_kb,
                "rows_read": rows_read,
                "rows_loaded": len(dataframe),
                "remarks": SUCCESS_REMARKS,
            },
        )


def process_file(
    engine: Engine,
    file_path: Path,
    archive_directory: Path,
    rejected_directory: Path,
    min_file_size_kb: float,
) -> None:
    """Validate and process one CSV without stopping the remaining batch."""
    file_size_kb = round(file_path.stat().st_size / 1024.0, 2)
    logging.info("Processing %s (%.2f KB).", file_path.name, file_size_kb)

    # Reject undersized feeds before pandas allocates memory to read them.
    if file_size_kb < min_file_size_kb:
        reject_file(
            engine,
            file_path,
            file_size_kb,
            rejected_directory,
            SIZE_REJECTION_REMARKS,
        )
        return

    try:
        missing_columns = validate_schema(file_path)
        if missing_columns:
            reject_file(
                engine,
                file_path,
                file_size_kb,
                rejected_directory,
                "Missing required columns: " + ", ".join(sorted(missing_columns)),
            )
            return

        cleaned_dataframe, rows_read = clean_dataframe(file_path)
        load_dataframe(
            engine,
            cleaned_dataframe,
            rows_read,
            file_path.name,
            file_size_kb,
        )
        destination = move_file(file_path, archive_directory)
        logging.info(
            "Successfully loaded %s rows from %s.",
            len(cleaned_dataframe),
            file_path.name,
        )
        logging.info("Archived file at %s.", destination)

    except Exception as error:
        # Isolate a malformed file so later files in the batch can continue.
        logging.exception("Failed to process %s.", file_path.name)
        write_audit(
            engine,
            file_name=file_path.name,
            file_size_kb=file_size_kb,
            status="REJECTED",
            rows_read=0,
            rows_loaded=0,
            remarks=f"Processing error: {error}",
        )
        move_file(file_path, rejected_directory)


def verify_database(engine: Engine) -> None:
    """Log a concise summary of the order and audit tables after processing."""
    logging.info("Starting database verification.")
    with engine.connect() as connection:
        orders = connection.execute(
            text("""
                select order_id, hcp_name, territory, drug_code, vials_qty,
                       unit_price, rebate_pct, net_amount, order_date, order_status
                from pharma_clean_orders
                order by order_id
            """)
        ).mappings().all()
        audits = connection.execute(
            text("""
                select audit_id, file_name, file_size_kb, status,
                       rows_read, rows_loaded, remarks
                from csv_load_audit
                order by audit_id
            """)
        ).mappings().all()

    logging.info("pharma_clean_orders contains %s rows.", len(orders))
    for order in orders:
        logging.info(
            "%s | %s | %s | Net amount: %s",
            order["order_id"],
            order["hcp_name"],
            order["order_status"],
            order["net_amount"],
        )

    logging.info("csv_load_audit contains %s rows.", len(audits))
    for audit in audits:
        logging.info(
            "%s | %s | Read: %s | Loaded: %s",
            audit["file_name"],
            audit["status"],
            audit["rows_read"],
            audit["rows_loaded"],
        )


def main() -> int:
    """Run the complete CSV ingestion pipeline and return a process exit code."""
    engine = None
    try:
        config = load_config()
        setup_logging(config["paths"]["log_file"])
        logging.info("CSV ingestion pipeline started.")

        create_directories(config)
        engine = create_db_engine(config)
        initialize_database(engine, config["paths"]["sql_init_file"])

        incoming_directory = resolve_path(config["paths"]["incoming_dir"])
        archive_directory = resolve_path(config["paths"]["archive_dir"])
        rejected_directory = resolve_path(config["paths"]["rejected_dir"])
        min_file_size_kb = config.getfloat("validation", "min_file_size_kb")

        csv_files = sorted(incoming_directory.glob("*.csv"))
        if not csv_files:
            logging.warning("No CSV files found in %s.", incoming_directory)

        for file_path in csv_files:
            process_file(
                engine,
                file_path,
                archive_directory,
                rejected_directory,
                min_file_size_kb,
            )

        verify_database(engine)
        logging.info("CSV ingestion pipeline completed successfully.")
        return 0

    except Exception as error:
        logging.exception("CSV ingestion pipeline failed: %s", error)
        return 1
    finally:
        if engine is not None:
            engine.dispose()
            logging.info("Database engine disposed.")


if __name__ == "__main__":
    sys.exit(main())
