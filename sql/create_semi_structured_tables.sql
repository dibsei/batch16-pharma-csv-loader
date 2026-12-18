create table if not exists stg_json_cold_chain (
    record_id serial primary key,
    shipment_id varchar(20) not null,
    carrier_name varchar(80) not null,
    origin_hub varchar(80) not null,
    destination_site varchar(80) not null,
    sensor_timestamp timestamp not null,
    temp_celsius numeric(5, 2) not null,
    compliance_status varchar(20) not null,
    loaded_at timestamp not null default current_timestamp
);

create table if not exists stg_xml_supplier_asn (
    asn_line_id serial primary key,
    asn_id varchar(30) not null,
    supplier_name varchar(100) not null,
    dispatch_date date not null,
    drug_code varchar(20) not null,
    batch_no varchar(30) not null,
    shipped_vials int not null,
    unit_cost_usd numeric(10, 2) not null,
    line_total_usd numeric(12, 2) not null,
    loaded_at timestamp not null default current_timestamp
);