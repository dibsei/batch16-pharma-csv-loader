######################################################################
#                                                                    #
#  Project Name  : Batch 16 Python Task 3                            #
#  File Name     : wrangle_pharma_sales.py                           #
#  Author        : Dibya Dyuti Bhalla                                #
#  Created Date  : 16-12-2026                                       #
#  Modified By   : Dibya Dyuti Bhalla                                #
#  Modified Date : 16-12-2026                                       #
#  Version       : 1.0                                               #
#  Language      : Python 3.10+                                      #
#  Database      : PostgreSQL                                        #
#                                                                    #
#  Description   : Cleans, validates, enriches and aggregates        #
#                  multi-source pharmaceutical sales data.           #
#                                                                    #
######################################################################

# Step 1: Load configuration and initialize logging and PostgreSQL.
# Step 2: Create destination tables and read source CSV files.
# Step 3: Normalize and deduplicate source data.
# Step 4: Validate orders and quarantine invalid records.
# Step 5: Enrich valid orders, apply overrides and exclude cancellations.
# Step 6: Calculate revenue, fees and tiers.
# Step 7: Summarize territories and load destination tables.
# Step 8: Verify results and release database resources.

import configparser
import logging
import sys

from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL


# Part A: Configuration, logging and schema setup

# Anchor configured relative paths to the project root.
base_dir = Path(__file__).resolve().parent.parent
script_name = Path(__file__).name


def resolve_path(path_value):
    return base_dir / Path(path_value)


def load_config():
    # Keep credentials and business thresholds outside source code.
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


def setup_logging(log_file):
    # Send the same concise records to the terminal and run log.
    log_path = resolve_path(log_file)

    log_path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        force=True,
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(
                log_path,
                mode="w",
                encoding="utf-8"
            ),
        ],
    )


def log_script_event(event):
    timestamp = datetime.now().strftime(
        "%d/%m/%Y %H:%M:%S"
    )

    logging.info(
        "%s_%s_%s",
        script_name,
        event,
        timestamp,
    )


def log_step_started(step_number, description):
    logging.info(
        "step_%s: %s started.",
        step_number,
        description,
    )


def log_step_completed(step_number):
    logging.info(
        "step_%s completed successfully.",
        step_number,
    )


def create_db_engine(config):
    # Build the URL without exposing database credentials in logs.
    db = config["database"]

    database_url = URL.create(
        drivername="postgresql+psycopg2",
        username=db["user"],
        password=db["password"],
        host=db["host"],
        port=int(db["port"]),
        database=db["dbname"],
    )

    logging.info(
        "Initializing PostgreSQL connection."
    )

    engine = create_engine(
        database_url,
        pool_pre_ping=True
    )

    # Fail early when PostgreSQL is unavailable.
    with engine.connect() as conn:
        conn.execute(text("select 1"))

    logging.info(
        "PostgreSQL connection established."
    )

    return engine


def initialize_database(engine, sql_file):
    # Apply the DDL before transformed records are loaded.
    sql_path = resolve_path(sql_file)

    if not sql_path.exists():
        raise FileNotFoundError(
            f"SQL file not found: {sql_path}"
        )

    sql_script = sql_path.read_text(
        encoding="utf-8"
    )

    with engine.begin() as conn:
        conn.exec_driver_sql(sql_script)

    logging.info(
        "Database tables initialized."
    )


# Part B: Standardization, deduplication and quarantine

def clean_string_column(series, uppercase=True):
    # Treat whitespace-only values as missing after trimming.
    cleaned = (
        series
        .astype("string")
        .str.strip()
        .replace(r"^\s*$", pd.NA, regex=True)
    )

    if uppercase:
        cleaned = cleaned.str.upper()

    return cleaned


def read_input_files(config):
    # Resolve and validate all required source files together.
    incoming_dir = resolve_path(
        config["paths"]["incoming_dir"]
    )

    erp_path = (
        incoming_dir
        / "erp_pharmacy_orders.csv"
    )

    adjustments_path = (
        incoming_dir
        / "field_sales_adjustments.csv"
    )

    pricing_path = (
        incoming_dir
        / "drug_pricing_master.csv"
    )

    required_files = [
        erp_path,
        adjustments_path,
        pricing_path,
    ]

    for file_path in required_files:
        if not file_path.exists():
            raise FileNotFoundError(
                f"Input file not found: {file_path}"
            )

    erp_df = pd.read_csv(erp_path)
    adjustments_df = pd.read_csv(
        adjustments_path
    )
    pricing_df = pd.read_csv(pricing_path)

    logging.info(
        "Read %s ERP rows, %s adjustment rows "
        "and %s pricing rows.",
        len(erp_df),
        len(adjustments_df),
        len(pricing_df),
    )

    return erp_df, adjustments_df, pricing_df


def standardize_erp_data(erp_df):
    df = erp_df.copy()

    # Normalize identifiers used by joins, filters and grouping.
    identifier_columns = [
        "order_id",
        "hcp_id",
        "territory",
        "drug_code",
        "erp_status",
    ]

    for column in identifier_columns:
        df[column] = clean_string_column(
            df[column],
            uppercase=True
        )

    df["hcp_name"] = clean_string_column(
        df["hcp_name"],
        uppercase=True
    )

    df["vials_qty"] = pd.to_numeric(
        df["vials_qty"],
        errors="coerce"
    )

    df["erp_rebate_pct"] = pd.to_numeric(
        df["erp_rebate_pct"],
        errors="coerce"
    )

    original_count = len(df)

    # The latest ERP occurrence is authoritative for each order.
    df = df.drop_duplicates(
        subset=["order_id"],
        keep="last"
    ).copy()

    duplicates_removed = (
        original_count - len(df)
    )

    logging.info(
        "Removed %s duplicate ERP rows.",
        duplicates_removed
    )

    return df


def standardize_adjustments(adjustments_df):
    df = adjustments_df.copy()

    df["order_id"] = clean_string_column(
        df["order_id"],
        uppercase=True
    )

    df["override_status"] = clean_string_column(
        df["override_status"],
        uppercase=True
    )

    df["sales_rep_notes"] = clean_string_column(
        df["sales_rep_notes"],
        uppercase=False
    )

    df["override_rebate_pct"] = pd.to_numeric(
        df["override_rebate_pct"],
        errors="coerce"
    )

    # Retain the latest manual adjustment for each order.
    df = df.drop_duplicates(
        subset=["order_id"],
        keep="last"
    ).copy()

    return df


def standardize_pricing(pricing_df):
    df = pricing_df.copy()

    df["drug_code"] = clean_string_column(
        df["drug_code"],
        uppercase=True
    )

    df["brand_name"] = clean_string_column(
        df["brand_name"],
        uppercase=False
    )

    df["therapeutic_area"] = clean_string_column(
        df["therapeutic_area"],
        uppercase=False
    )

    df["wac_unit_price"] = pd.to_numeric(
        df["wac_unit_price"],
        errors="raise"
    ).astype(float)

    # Convert CSV boolean text into strict True/False values.
    df["requires_cold_chain"] = (
        df["requires_cold_chain"]
        .astype("string")
        .str.strip()
        .str.upper()
        .map({
            "TRUE": True,
            "FALSE": False,
        })
    )

    if df["requires_cold_chain"].isna().any():
        raise ValueError(
            "Invalid requires_cold_chain value "
            "found in pricing master."
        )

    df = df.drop_duplicates(
        subset=["drug_code"],
        keep="last"
    ).copy()

    return df


def apply_quarantine_rules(erp_df, pricing_df):
    df = erp_df.copy()

    df["rejection_reason"] = pd.NA

    # Apply rules in priority order so each row has one reason.
    missing_hcp = df["hcp_id"].isna()

    df.loc[
        missing_hcp,
        "rejection_reason"
    ] = "Missing mandatory HCP ID"

    invalid_quantity = (
        df["rejection_reason"].isna()
        & (
            df["vials_qty"].isna()
            | (df["vials_qty"] <= 0)
        )
    )

    df.loc[
        invalid_quantity,
        "rejection_reason"
    ] = "Invalid non-positive vial quantity"

    valid_drug_codes = set(
        pricing_df["drug_code"].dropna()
    )

    unknown_drug = (
        df["rejection_reason"].isna()
        & (
            df["drug_code"].isna()
            | ~df["drug_code"].isin(
                valid_drug_codes
            )
        )
    )

    df.loc[
        unknown_drug,
        "rejection_reason"
    ] = "Unknown or missing drug code"

    # Partition invalid rows before downstream enrichment.
    quarantine_source = df[
        df["rejection_reason"].notna()
    ].copy()

    valid_df = df[
        df["rejection_reason"].isna()
    ].copy()

    quarantine_df = quarantine_source[
        [
            "order_id",
            "hcp_id",
            "drug_code",
            "vials_qty",
            "rejection_reason",
        ]
    ].rename(
        columns={
            "order_id": "raw_order_id",
            "hcp_id": "raw_hcp_id",
            "drug_code": "raw_drug_code",
            "vials_qty": "raw_vials_qty",
        }
    )

    quarantine_df["raw_vials_qty"] = (
        quarantine_df["raw_vials_qty"]
        .astype("Int64")
        .astype("string")
    )

    valid_df = valid_df.drop(
        columns=["rejection_reason"]
    )

    logging.info(
        "Quarantined %s invalid orders.",
        len(quarantine_df)
    )

    logging.info(
        "%s orders passed quarantine validation.",
        len(valid_df)
    )

    return valid_df, quarantine_df


# Part C: Multi-source enrichment and business rules

def enrich_and_calculate(
    valid_df,
    pricing_df,
    adjustments_df,
    config,
):
    rules = config["business_rules"]

    max_rebate = rules.getfloat(
        "max_allowed_rebate_pct"
    )

    cold_chain_rate = rules.getfloat(
        "cold_chain_surcharge_per_vial"
    )

    platinum_threshold = rules.getfloat(
        "platinum_order_threshold"
    )

    gold_threshold = rules.getfloat(
        "gold_order_threshold"
    )

    # Attach pricing first, then optional field adjustments.
    df = valid_df.merge(
        pricing_df,
        on="drug_code",
        how="left",
        validate="many_to_one"
    )

    if df["wac_unit_price"].isna().any():
        raise ValueError(
            "Valid orders contain unmapped pricing data."
        )

    df = df.merge(
        adjustments_df,
        on="order_id",
        how="left",
        validate="one_to_one"
    )

    # Manual status overrides take precedence over ERP status.
    df["order_status"] = (
        df["override_status"]
        .combine_first(df["erp_status"])
        .fillna("UNKNOWN")
    )

    cancelled_count = (
        df["order_status"] == "CANCELLED"
    ).sum()

    # Cancelled orders are valid but not billable.
    df = df[
        df["order_status"] != "CANCELLED"
    ].copy()

    logging.info(
        "Excluded %s cancelled orders.",
        cancelled_count
    )

    # Harmonize mixed source dates to database-ready values.
    df["order_date"] = pd.to_datetime(
        df["order_date"],
        format="mixed",
        dayfirst=True,
        errors="raise"
    ).dt.date

    # Prefer manual rebates and enforce the configured cap.
    base_rebate = (
        df["override_rebate_pct"]
        .combine_first(df["erp_rebate_pct"])
        .fillna(0.0)
        .astype(float)
    )

    df["applied_rebate_pct"] = np.minimum(
        base_rebate,
        max_rebate
    ).round(2)

    df["vials_qty"] = (
        df["vials_qty"]
        .astype(int)
    )

    # Compute monetary fields vectorially and round to cents.
    df["gross_amount"] = (
        df["vials_qty"]
        * df["wac_unit_price"]
    ).round(2)

    df["rebate_amount"] = (
        df["gross_amount"]
        * df["applied_rebate_pct"]
        / 100.0
    ).round(2)

    df["cold_chain_fee"] = np.where(
        df["requires_cold_chain"],
        df["vials_qty"] * cold_chain_rate,
        0.00
    ).round(2)

    df["final_net_revenue"] = (
        df["gross_amount"]
        - df["rebate_amount"]
        + df["cold_chain_fee"]
    ).round(2)

    # Test the highest tier first because thresholds overlap.
    tier_conditions = [
        (
            df["final_net_revenue"]
            >= platinum_threshold
        ),
        (
            df["final_net_revenue"]
            >= gold_threshold
        ),
    ]

    tier_choices = [
        "PLATINUM",
        "GOLD",
    ]

    df["revenue_tier"] = np.select(
        tier_conditions,
        tier_choices,
        default="STANDARD"
    )

    target_columns = [
        "order_id",
        "hcp_id",
        "hcp_name",
        "territory",
        "drug_code",
        "brand_name",
        "therapeutic_area",
        "requires_cold_chain",
        "vials_qty",
        "wac_unit_price",
        "applied_rebate_pct",
        "gross_amount",
        "rebate_amount",
        "cold_chain_fee",
        "final_net_revenue",
        "order_date",
        "order_status",
        "revenue_tier",
    ]

    final_df = (
        df[target_columns]
        .sort_values("order_id")
        .reset_index(drop=True)
    )

    logging.info(
        "%s billable orders remain after "
        "status resolution.",
        len(final_df)
    )

    return final_df


# Part D: Territory rollup aggregation

def create_territory_summary(final_df):
    working_df = final_df.copy()

    # Derive conditional measures before grouping by territory.
    working_df["delivered_indicator"] = (
        working_df["order_status"]
        .eq("DELIVERED")
        .astype(int)
    )

    working_df["cold_chain_vial_qty"] = (
        np.where(
            working_df[
                "requires_cold_chain"
            ],
            working_df["vials_qty"],
            0
        )
    )

    # Produce one reporting row per territory.
    summary_df = (
        working_df
        .groupby(
            "territory",
            as_index=False
        )
        .agg(
            total_valid_orders=(
                "order_id",
                "count"
            ),
            delivered_orders=(
                "delivered_indicator",
                "sum"
            ),
            total_vials_sold=(
                "vials_qty",
                "sum"
            ),
            cold_chain_vials=(
                "cold_chain_vial_qty",
                "sum"
            ),
            total_net_revenue=(
                "final_net_revenue",
                "sum"
            ),
            avg_order_revenue=(
                "final_net_revenue",
                "mean"
            ),
        )
    )

    summary_df[
        "total_net_revenue"
    ] = summary_df[
        "total_net_revenue"
    ].round(2)

    summary_df[
        "avg_order_revenue"
    ] = summary_df[
        "avg_order_revenue"
    ].round(2)

    integer_columns = [
        "total_valid_orders",
        "delivered_orders",
        "total_vials_sold",
        "cold_chain_vials",
    ]

    summary_df[integer_columns] = (
        summary_df[integer_columns]
        .astype(int)
    )

    summary_df = (
        summary_df
        .sort_values("territory")
        .reset_index(drop=True)
    )

    logging.info(
        "Created %s territory summaries.",
        len(summary_df)
    )

    return summary_df


# Part E: Idempotent persistence and verification

def persist_outputs(
    engine,
    final_df,
    quarantine_df,
    summary_df,
):
    logging.info(
        "Beginning transactional database load."
    )

    # Refresh all tables atomically to keep reruns idempotent.
    with engine.begin() as conn:
        conn.exec_driver_sql(
            "truncate table "
            "wrangled_specialty_sales;"
        )

        conn.exec_driver_sql(
            "truncate table "
            "quarantine_rejected_orders "
            "restart identity;"
        )

        conn.exec_driver_sql(
            "truncate table "
            "territory_performance_summary;"
        )

        final_df.to_sql(
            name="wrangled_specialty_sales",
            con=conn,
            if_exists="append",
            index=False,
            method="multi",
        )

        quarantine_df.to_sql(
            name="quarantine_rejected_orders",
            con=conn,
            if_exists="append",
            index=False,
            method="multi",
        )

        summary_df.to_sql(
            name="territory_performance_summary",
            con=conn,
            if_exists="append",
            index=False,
            method="multi",
        )

    logging.info(
        "Loaded %s sales rows, %s quarantine "
        "rows and %s territory summary rows.",
        len(final_df),
        len(quarantine_df),
        len(summary_df),
    )


def verify_outputs(engine):
    expected_counts = {
        "wrangled_specialty_sales": 4,
        "quarantine_rejected_orders": 3,
        "territory_performance_summary": 3,
    }

    with engine.connect() as conn:
        # Stop the run when persisted counts differ from expectations.
        for table_name, expected_count in (
            expected_counts.items()
        ):
            actual_count = conn.execute(
                text(
                    f"select count(*) "
                    f"from {table_name}"
                )
            ).scalar_one()

            logging.info(
                "%s row count: %s "
                "(Expected: %s)",
                table_name,
                actual_count,
                expected_count,
            )

            if actual_count != expected_count:
                raise RuntimeError(
                    f"{table_name} expected "
                    f"{expected_count} rows but "
                    f"contains {actual_count}."
                )

        sales_rows = conn.execute(
            text("""
                select
                    order_id,
                    final_net_revenue,
                    revenue_tier
                from wrangled_specialty_sales
                order by order_id
            """)
        ).mappings().all()

        quarantine_rows = conn.execute(
            text("""
                select
                    raw_order_id,
                    rejection_reason
                from quarantine_rejected_orders
                order by quarantine_id
            """)
        ).mappings().all()

        summary_rows = conn.execute(
            text("""
                select
                    territory,
                    total_valid_orders,
                    total_net_revenue,
                    avg_order_revenue
                from territory_performance_summary
                order by territory
            """)
        ).mappings().all()

    for row in sales_rows:
        logging.info(
            "Sales order %s | Revenue: %s | "
            "Tier: %s",
            row["order_id"],
            row["final_net_revenue"],
            row["revenue_tier"],
        )

    for row in quarantine_rows:
        logging.info(
            "Quarantined %s | Reason: %s",
            row["raw_order_id"],
            row["rejection_reason"],
        )

    for row in summary_rows:
        logging.info(
            "Territory %s | Orders: %s | "
            "Revenue: %s | Average: %s",
            row["territory"],
            row["total_valid_orders"],
            row["total_net_revenue"],
            row["avg_order_revenue"],
        )

    logging.info(
        "All output verification checks passed."
    )


def main():
    engine = None
    logging_configured = False

    try:
        config = load_config()

        setup_logging(
            config["paths"]["log_file"]
        )
        logging_configured = True

        log_script_event("started")

        log_step_started(
            1,
            "Reading configuration file"
        )
        log_step_completed(1)

        log_step_started(
            2,
            "Configuring logging"
        )
        log_step_completed(2)

        log_step_started(
            3,
            "Connecting to PostgreSQL"
        )

        engine = create_db_engine(config)
        log_step_completed(3)

        log_step_started(
            4,
            "Creating destination tables"
        )

        initialize_database(
            engine,
            config["paths"]["sql_init_file"]
        )
        log_step_completed(4)

        log_step_started(
            5,
            "Reading source CSV files"
        )

        (
            erp_df,
            adjustments_df,
            pricing_df,
        ) = read_input_files(config)
        log_step_completed(5)

        log_step_started(
            6,
            "Normalizing and deduplicating source data"
        )

        erp_df = standardize_erp_data(
            erp_df
        )

        adjustments_df = (
            standardize_adjustments(
                adjustments_df
            )
        )

        pricing_df = standardize_pricing(
            pricing_df
        )
        log_step_completed(6)

        log_step_started(
            7,
            "Applying quarantine rules"
        )

        (
            valid_df,
            quarantine_df,
        ) = apply_quarantine_rules(
            erp_df,
            pricing_df
        )
        log_step_completed(7)

        log_step_started(
            8,
            "Enriching orders and calculating revenue"
        )

        final_df = enrich_and_calculate(
            valid_df,
            pricing_df,
            adjustments_df,
            config,
        )
        log_step_completed(8)

        log_step_started(
            9,
            "Creating territory summaries"
        )

        summary_df = create_territory_summary(
            final_df
        )
        log_step_completed(9)

        log_step_started(
            10,
            "Loading destination tables"
        )

        persist_outputs(
            engine,
            final_df,
            quarantine_df,
            summary_df,
        )
        log_step_completed(10)

        log_step_started(
            11,
            "Validating destination tables"
        )

        verify_outputs(engine)
        log_step_completed(11)

        return 0

    except Exception as error:
        logging.exception(
            "Pipeline failed: %s",
            error
        )

        return 1

    finally:
        try:
            if engine is not None:
                log_step_started(
                    12,
                    "Disposing database resources"
                )
                engine.dispose()
                log_step_completed(12)
        finally:
            if logging_configured:
                log_script_event("ended")


if __name__ == "__main__":
    sys.exit(main())
