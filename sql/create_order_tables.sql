create table if not exists pharma_clean_orders (
    order_id varchar(20) primary key,
    hcp_name varchar(120) not null,
    territory varchar(30) not null,
    drug_code varchar(20) not null,
    vials_qty int not null,
    unit_price numeric(10, 2) not null,
    rebate_pct numeric(5, 2) not null,
    net_amount numeric(12, 2) not null,
    order_date date not null,
    order_status varchar(20) not null,
    loaded_at timestamp not null default current_timestamp
);

create table if not exists csv_load_audit (
    audit_id serial primary key,
    file_name varchar(120) not null,
    file_size_kb numeric(10, 2) not null,
    status varchar(20) not null,
    rows_read int not null,
    rows_loaded int not null,
    remarks text,
    processed_at timestamp not null default current_timestamp
);