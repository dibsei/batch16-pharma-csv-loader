create table if not exists stg_scraped_drug_catalog (
    sku_code varchar(20) primary key,
    drug_name varchar(120) not null,
    therapeutic_area varchar(50) not null,
    dosage_form varchar(50) not null,
    unit_price_usd numeric(10, 2) not null,
    requires_cold_chain boolean not null,
    stock_status varchar(30) not null,
    manufacturer varchar(80) not null,
    source_page varchar(40) not null,
    scraped_at timestamp not null default current_timestamp
);