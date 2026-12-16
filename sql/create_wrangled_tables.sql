create table if not exists wrangled_specialty_sales (
    order_id varchar(20) primary key,
    hcp_id varchar(20) not null,
    hcp_name varchar(120) not null,
    territory varchar(30) not null,
    drug_code varchar(20) not null,
    brand_name varchar(100) not null,
    therapeutic_area varchar(50) not null,
    requires_cold_chain boolean not null,
    vials_qty int not null,
    wac_unit_price numeric(10, 2) not null,
    applied_rebate_pct numeric(5, 2) not null,
    gross_amount numeric(12, 2) not null,
    rebate_amount numeric(12, 2) not null,
    cold_chain_fee numeric(10, 2) not null,
    final_net_revenue numeric(12, 2) not null,
    order_date date not null,
    order_status varchar(20) not null,
    revenue_tier varchar(20) not null,
    processed_at timestamp not null default current_timestamp
);

create table if not exists quarantine_rejected_orders (
    quarantine_id serial primary key,
    raw_order_id varchar(30),
    raw_hcp_id varchar(30),
    raw_drug_code varchar(30),
    raw_vials_qty varchar(30),
    rejection_reason varchar(200) not null,
    quarantined_at timestamp not null default current_timestamp
);

create table if not exists territory_performance_summary (
    territory varchar(30) primary key,
    total_valid_orders int not null,
    delivered_orders int not null,
    total_vials_sold int not null,
    cold_chain_vials int not null,
    total_net_revenue numeric(14, 2) not null,
    avg_order_revenue numeric(12, 2) not null,
    updated_at timestamp not null default current_timestamp
);