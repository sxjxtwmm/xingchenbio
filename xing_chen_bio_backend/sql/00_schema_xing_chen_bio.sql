-- =============================================================================
-- 星尘生物（XingChen Bio）完整数据库建表脚本（MySQL 8.0 / 8.4 / 9.x）
-- 单租户结构（无 company_id 层），共 48 张表。
--
-- 本文件由 scripts/dump_mysql_schema.py 依据 app/models 当前 ORM 自动生成，
-- 请勿手工修改；表/字段含义以模型定义与 docstring 为准。
-- 生成时间：2026-12-31 18:55:37
--
-- 软删除约定：deleted_at NOT NULL DEFAULT '1970-01-01 00:00:00'
-- （deleted_at = 哨兵时间表示未删除）。
-- 全新部署：MySQL 数据卷为空时，本文件由容器自动执行；或手工导入。
-- =============================================================================

CREATE DATABASE IF NOT EXISTS `xing_chen_bio`
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE `xing_chen_bio`;

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

DROP TABLE IF EXISTS `auth_audit_log`;
CREATE TABLE auth_audit_log (
	operator_id BIGINT UNSIGNED, 
	module VARCHAR(64) NOT NULL, 
	action VARCHAR(64) NOT NULL, 
	biz_id VARCHAR(64), 
	trace_id VARCHAR(64), 
	detail_json TEXT, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX ix_auth_audit_log_module ON auth_audit_log (module);

DROP TABLE IF EXISTS `auth_permission`;
CREATE TABLE auth_permission (
	perm_code VARCHAR(128) NOT NULL, 
	perm_name VARCHAR(128) NOT NULL, 
	resource VARCHAR(64) NOT NULL, 
	action VARCHAR(32) NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	UNIQUE (perm_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DROP TABLE IF EXISTS `auth_role`;
CREATE TABLE auth_role (
	role_code VARCHAR(64) NOT NULL, 
	role_name VARCHAR(64) NOT NULL, 
	data_scope VARCHAR(20) NOT NULL, 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_auth_role_code UNIQUE (role_code, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DROP TABLE IF EXISTS `auth_role_permission`;
CREATE TABLE auth_role_permission (
	role_id BIGINT UNSIGNED NOT NULL, 
	permission_id BIGINT UNSIGNED NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_auth_role_perm UNIQUE (role_id, permission_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX ix_auth_role_permission_permission_id ON auth_role_permission (permission_id);
CREATE INDEX ix_auth_role_permission_role_id ON auth_role_permission (role_id);

DROP TABLE IF EXISTS `auth_user_account`;
CREATE TABLE auth_user_account (
	username VARCHAR(64) NOT NULL, 
	password_hash VARCHAR(255) NOT NULL, 
	employee_id BIGINT UNSIGNED, 
	is_super_admin TINYINT UNSIGNED NOT NULL, 
	data_scope VARCHAR(20) NOT NULL, 
	status TINYINT UNSIGNED NOT NULL, 
	token_version INTEGER NOT NULL, 
	failed_login_count INTEGER NOT NULL, 
	locked_until DATETIME, 
	last_login_at DATETIME, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_auth_user_company_name UNIQUE (username, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX ix_auth_user_account_employee_id ON auth_user_account (employee_id);

DROP TABLE IF EXISTS `auth_user_role`;
CREATE TABLE auth_user_role (
	user_id BIGINT UNSIGNED NOT NULL, 
	role_id BIGINT UNSIGNED NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_auth_user_role UNIQUE (user_id, role_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX ix_auth_user_role_role_id ON auth_user_role (role_id);
CREATE INDEX ix_auth_user_role_user_id ON auth_user_role (user_id);

DROP TABLE IF EXISTS `brush_order_cost`;
CREATE TABLE brush_order_cost (
	shop_id BIGINT UNSIGNED NOT NULL, 
	order_id BIGINT UNSIGNED NOT NULL, 
	principal_amount NUMERIC(14, 2) NOT NULL, 
	commission_amount NUMERIC(14, 2) NOT NULL, 
	shipping_cost NUMERIC(14, 2) NOT NULL, 
	total_cost NUMERIC(14, 2) NOT NULL, 
	pay_status TINYINT UNSIGNED NOT NULL, 
	settled_time DATETIME, 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_boc_company_order UNIQUE (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_boc_company_shop_pay ON brush_order_cost (shop_id, pay_status);

DROP TABLE IF EXISTS `company_contact`;
CREATE TABLE company_contact (
	rel_type VARCHAR(20) NOT NULL, 
	rel_id BIGINT UNSIGNED NOT NULL, 
	contact_name VARCHAR(50) NOT NULL, 
	contact_phone VARCHAR(20), 
	position VARCHAR(50), 
	is_default TINYINT UNSIGNED, 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_cc_company_rel ON company_contact (rel_type, rel_id);

DROP TABLE IF EXISTS `contract`;
CREATE TABLE contract (
	contract_no VARCHAR(64) NOT NULL, 
	direction VARCHAR(20) NOT NULL, 
	contract_type VARCHAR(20) NOT NULL, 
	title VARCHAR(255) NOT NULL, 
	template_id BIGINT UNSIGNED, 
	status VARCHAR(24) NOT NULL, 
	customer_id BIGINT UNSIGNED, 
	supplier_id BIGINT UNSIGNED, 
	contact_id BIGINT UNSIGNED, 
	shop_id BIGINT UNSIGNED, 
	entity_id BIGINT UNSIGNED, 
	employee_id BIGINT UNSIGNED, 
	source_order_id BIGINT UNSIGNED, 
	source_purchase_id BIGINT UNSIGNED, 
	sign_date DATE, 
	valid_until DATE, 
	sign_place VARCHAR(128), 
	tax_mode VARCHAR(32) NOT NULL, 
	tax_rate NUMERIC(5, 2) NOT NULL, 
	settlement_type VARCHAR(24) NOT NULL, 
	deposit_ratio NUMERIC(5, 2), 
	monthly_due_day TINYINT UNSIGNED, 
	freight_payer VARCHAR(20) NOT NULL, 
	delivery_days INTEGER, 
	delivery_address VARCHAR(255), 
	delivery_contact VARCHAR(50), 
	delivery_phone VARCHAR(32), 
	total_qty NUMERIC(14, 4) NOT NULL, 
	total_amount NUMERIC(14, 2) NOT NULL, 
	total_amount_cn VARCHAR(255), 
	party_a_snapshot_json TEXT, 
	party_b_snapshot_json TEXT, 
	clauses_json TEXT, 
	clauses_modified TINYINT UNSIGNED NOT NULL, 
	approval_required_reasons VARCHAR(500), 
	submitted_by BIGINT UNSIGNED, 
	submitted_user_id BIGINT UNSIGNED, 
	submitted_at DATETIME, 
	reviewed_by BIGINT UNSIGNED, 
	reviewed_at DATETIME, 
	review_remark VARCHAR(500), 
	sent_at DATETIME, 
	signed_at DATETIME, 
	signed_file_name VARCHAR(255), 
	signed_file_path VARCHAR(255), 
	signed_file_mime VARCHAR(64), 
	signed_file_size INTEGER, 
	void_reason VARCHAR(500), 
	voided_at DATETIME, 
	completed_at DATETIME, 
	remark VARCHAR(500), 
	created_by BIGINT UNSIGNED, 
	created_user_id BIGINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_ct_contract_no UNIQUE (contract_no, deleted_at), 
	CONSTRAINT chk_ct_direction CHECK (direction IN ('SALES', 'PURCHASE')), 
	CONSTRAINT chk_ct_type CHECK (contract_type IN ('SPOT', 'MONTHLY', 'FRAMEWORK')), 
	CONSTRAINT chk_ct_party_dir CHECK ((direction = 'SALES' AND customer_id IS NOT NULL AND supplier_id IS NULL) OR (direction = 'PURCHASE' AND supplier_id IS NOT NULL AND customer_id IS NULL)), 
	CONSTRAINT chk_ct_amounts_nonneg CHECK (total_qty >= 0 AND total_amount >= 0 AND tax_rate >= 0 AND tax_rate <= 100)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_ct_customer ON contract (customer_id);
CREATE INDEX idx_ct_dir_status_ctime ON contract (direction, status, created_at);
CREATE INDEX idx_ct_employee ON contract (employee_id);
CREATE INDEX idx_ct_shop ON contract (shop_id);
CREATE INDEX idx_ct_source_order ON contract (source_order_id);
CREATE INDEX idx_ct_source_purchase ON contract (source_purchase_id);
CREATE INDEX idx_ct_supplier ON contract (supplier_id);

DROP TABLE IF EXISTS `contract_item`;
CREATE TABLE contract_item (
	contract_id BIGINT UNSIGNED NOT NULL, 
	sort_order INTEGER NOT NULL, 
	sku_id BIGINT UNSIGNED, 
	product_name VARCHAR(255) NOT NULL, 
	spec_text VARCHAR(255), 
	package_size VARCHAR(100), 
	unit VARCHAR(20) NOT NULL, 
	quantity NUMERIC(14, 4) NOT NULL, 
	unit_price NUMERIC(14, 4) NOT NULL, 
	line_amount NUMERIC(14, 2) NOT NULL, 
	quality_standard VARCHAR(255), 
	item_remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT chk_cti_qty_pos CHECK (quantity > 0), 
	CONSTRAINT chk_cti_price_nonneg CHECK (unit_price >= 0 AND line_amount >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_cti_contract ON contract_item (contract_id);
CREATE INDEX idx_cti_sku ON contract_item (sku_id);

DROP TABLE IF EXISTS `contract_template`;
CREATE TABLE contract_template (
	template_code VARCHAR(64) NOT NULL, 
	template_name VARCHAR(128) NOT NULL, 
	direction VARCHAR(20) NOT NULL, 
	contract_type VARCHAR(20) NOT NULL, 
	title_text VARCHAR(255) NOT NULL, 
	default_tax_mode VARCHAR(32) NOT NULL, 
	clauses_json TEXT NOT NULL, 
	is_default TINYINT UNSIGNED NOT NULL, 
	status TINYINT UNSIGNED NOT NULL, 
	created_by BIGINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_ct_tpl_code UNIQUE (template_code, deleted_at), 
	CONSTRAINT chk_ct_tpl_direction CHECK (direction IN ('SALES', 'PURCHASE')), 
	CONSTRAINT chk_ct_tpl_type CHECK (contract_type IN ('SPOT', 'MONTHLY', 'FRAMEWORK'))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_ct_tpl_dir_type ON contract_template (direction, contract_type, status);

DROP TABLE IF EXISTS `customer`;
CREATE TABLE customer (
	customer_type TINYINT UNSIGNED, 
	customer_name VARCHAR(255) NOT NULL, 
	license_name VARCHAR(255), 
	credit_code VARCHAR(50), 
	contact_person VARCHAR(50), 
	phone VARCHAR(20), 
	level VARCHAR(20), 
	owner_shop_id BIGINT UNSIGNED, 
	owner_employee_id BIGINT UNSIGNED, 
	is_public_pool TINYINT UNSIGNED NOT NULL, 
	interested_products VARCHAR(1000), 
	follow_stage VARCHAR(20), 
	expected_amount NUMERIC(14, 2), 
	lost_reason VARCHAR(50), 
	last_follow_at DATETIME, 
	next_follow_at DATETIME, 
	order_count INTEGER, 
	settlement_type VARCHAR(20) NOT NULL, 
	monthly_due_day TINYINT UNSIGNED NOT NULL, 
	credit_limit NUMERIC(14, 2) NOT NULL, 
	status TINYINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_customer_company_phone ON customer (phone);
CREATE INDEX idx_customer_company_pool_shop ON customer (is_public_pool, owner_shop_id);
CREATE INDEX idx_customer_company_taxno ON customer (credit_code);

DROP TABLE IF EXISTS `customer_follow_up`;
CREATE TABLE customer_follow_up (
	customer_id BIGINT UNSIGNED NOT NULL, 
	shop_id BIGINT UNSIGNED, 
	employee_id BIGINT UNSIGNED, 
	contact_id BIGINT UNSIGNED, 
	follow_type VARCHAR(20) NOT NULL, 
	stage VARCHAR(20) NOT NULL, 
	expected_amount NUMERIC(14, 2), 
	lost_reason VARCHAR(50), 
	content VARCHAR(2000) NOT NULL, 
	next_follow_at DATETIME, 
	next_plan VARCHAR(500), 
	manager_comment VARCHAR(500), 
	commented_by BIGINT UNSIGNED, 
	commented_at DATETIME, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_cfu_company_customer_time ON customer_follow_up (customer_id, created_at);
CREATE INDEX idx_cfu_company_emp_time ON customer_follow_up (employee_id, created_at);
CREATE INDEX idx_cfu_company_next ON customer_follow_up (next_follow_at);
CREATE INDEX idx_cfu_company_shop_time ON customer_follow_up (shop_id, created_at);

DROP TABLE IF EXISTS `customer_shop_rel`;
CREATE TABLE customer_shop_rel (
	customer_id BIGINT UNSIGNED NOT NULL, 
	shop_id BIGINT UNSIGNED NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_customer_shop UNIQUE (customer_id, shop_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_csr_company_shop ON customer_shop_rel (shop_id);

DROP TABLE IF EXISTS `delivery_item`;
CREATE TABLE delivery_item (
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	shop_id BIGINT UNSIGNED NOT NULL, 
	delivery_id BIGINT UNSIGNED NOT NULL, 
	order_item_id BIGINT UNSIGNED NOT NULL, 
	sku_id BIGINT UNSIGNED, 
	quantity NUMERIC(14, 4) NOT NULL, 
	unit VARCHAR(20), 
	order_fulfill_qty NUMERIC(14, 4), 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_di_company_delivery ON delivery_item (delivery_id);
CREATE INDEX idx_di_company_item ON delivery_item (order_item_id);
CREATE INDEX idx_di_company_warehouse_delivery ON delivery_item (warehouse_id, delivery_id);

DROP TABLE IF EXISTS `delivery_note`;
CREATE TABLE delivery_note (
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	shop_id BIGINT UNSIGNED NOT NULL, 
	delivery_no VARCHAR(32) NOT NULL, 
	order_id BIGINT UNSIGNED NOT NULL, 
	logistics_company VARCHAR(50), 
	tracking_no VARCHAR(64), 
	shipping_cost NUMERIC(14, 2) NOT NULL, 
	status VARCHAR(20), 
	delivery_type VARCHAR(20) NOT NULL, 
	supplier_id BIGINT UNSIGNED, 
	remark VARCHAR(255), 
	ship_time DATETIME, 
	sign_time DATETIME, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_dn_company_no UNIQUE (delivery_no, deleted_at), 
	CONSTRAINT chk_dn_type_wh CHECK (delivery_type IN ('SELF', 'DROP_SHIP') AND (delivery_type != 'DROP_SHIP' OR warehouse_id = 0) AND (delivery_type != 'SELF' OR warehouse_id > 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_dn_company_order ON delivery_note (order_id);
CREATE INDEX idx_dn_company_supplier_status ON delivery_note (supplier_id, status);
CREATE INDEX idx_dn_company_tracking ON delivery_note (tracking_no);
CREATE INDEX idx_dn_company_warehouse_status ON delivery_note (warehouse_id, status);

DROP TABLE IF EXISTS `employee`;
CREATE TABLE employee (
	name VARCHAR(50) NOT NULL, 
	gender VARCHAR(10), 
	id_card VARCHAR(32), 
	phone VARCHAR(20), 
	address VARCHAR(255), 
	status TINYINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_emp_company_phone ON employee (phone);
CREATE INDEX idx_emp_company_status ON employee (status);

DROP TABLE IF EXISTS `employee_shop_charge`;
CREATE TABLE employee_shop_charge (
	employee_id BIGINT UNSIGNED NOT NULL, 
	shop_id BIGINT UNSIGNED NOT NULL, 
	start_date DATE NOT NULL, 
	end_date DATE, 
	is_valid TINYINT UNSIGNED, 
	active_uk TINYINT UNSIGNED GENERATED ALWAYS AS (CASE WHEN is_valid = 1 AND deleted_at = '1970-01-01 00:00:00' THEN 1 ELSE NULL END) VIRTUAL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_esc_company_emp_shop_active UNIQUE (employee_id, shop_id, active_uk)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_company_emp ON employee_shop_charge (employee_id, is_valid);
CREATE INDEX idx_company_shop ON employee_shop_charge (shop_id, is_valid);

DROP TABLE IF EXISTS `idempotency_record`;
CREATE TABLE idempotency_record (
	biz_type VARCHAR(32) NOT NULL, 
	idempotency_key VARCHAR(64) NOT NULL, 
	biz_id VARCHAR(64), 
	response_json TEXT, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_idem_company_biz_key UNIQUE (biz_type, idempotency_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DROP TABLE IF EXISTS `inbound_no_seq`;
CREATE TABLE inbound_no_seq (
	inbound_type VARCHAR(16) NOT NULL, 
	biz_date VARCHAR(8) NOT NULL, 
	warehouse_code VARCHAR(32) NOT NULL, 
	current_seq INTEGER NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_inbound_no_seq UNIQUE (inbound_type, biz_date, warehouse_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

DROP TABLE IF EXISTS `inventory_batch`;
CREATE TABLE inventory_batch (
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	sku_id BIGINT UNSIGNED NOT NULL, 
	inbound_no VARCHAR(64), 
	inbound_type VARCHAR(16), 
	batch_no VARCHAR(64) NOT NULL, 
	supplier_id BIGINT UNSIGNED NOT NULL, 
	purchase_order_id BIGINT UNSIGNED, 
	purchase_item_id BIGINT UNSIGNED, 
	tracking_no VARCHAR(64), 
	goods_name VARCHAR(255), 
	spec VARCHAR(100), 
	weight NUMERIC(14, 4), 
	production_date DATE, 
	expire_date DATE, 
	purchase_price NUMERIC(14, 4), 
	stock_qty NUMERIC(14, 4) NOT NULL, 
	available_qty NUMERIC(14, 4) NOT NULL, 
	locked_qty NUMERIC(14, 4) NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_batch_unique UNIQUE (warehouse_id, sku_id, batch_no, deleted_at), 
	CONSTRAINT chk_batch_qty CHECK (stock_qty >= 0 AND available_qty >= 0 AND locked_qty >= 0 AND stock_qty = available_qty + locked_qty)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_batch_company_expire ON inventory_batch (expire_date);
CREATE INDEX idx_batch_company_po ON inventory_batch (purchase_order_id);
CREATE INDEX idx_batch_company_sku ON inventory_batch (sku_id);
CREATE INDEX idx_batch_company_supplier ON inventory_batch (supplier_id);
CREATE INDEX idx_batch_fefo ON inventory_batch (warehouse_id, sku_id, expire_date);

DROP TABLE IF EXISTS `inventory_log`;
CREATE TABLE inventory_log (
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	batch_id BIGINT UNSIGNED, 
	sku_id BIGINT UNSIGNED NOT NULL, 
	before_qty NUMERIC(14, 4) NOT NULL, 
	change_qty NUMERIC(14, 4) NOT NULL, 
	after_qty NUMERIC(14, 4) NOT NULL, 
	type VARCHAR(20) NOT NULL, 
	inbound_no VARCHAR(64), 
	ref_type VARCHAR(20), 
	ref_id BIGINT UNSIGNED, 
	operator_id BIGINT UNSIGNED, 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT chk_inv_log_qty CHECK (before_qty >= 0 AND after_qty >= 0 AND ABS(after_qty - (before_qty + change_qty)) < 0.00005)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_log_company_batch ON inventory_log (batch_id);
CREATE INDEX idx_log_company_ref ON inventory_log (ref_type, ref_id);
CREATE INDEX idx_log_company_sku ON inventory_log (sku_id);
CREATE INDEX idx_log_company_wh_sku_time ON inventory_log (warehouse_id, sku_id, created_at);

DROP TABLE IF EXISTS `legal_entity`;
CREATE TABLE legal_entity (
	entity_code VARCHAR(64), 
	entity_name VARCHAR(255) NOT NULL, 
	short_name VARCHAR(100), 
	taxpayer_type VARCHAR(20) NOT NULL, 
	tax_no VARCHAR(50), 
	legal_person VARCHAR(50), 
	bank_name VARCHAR(100), 
	bank_account VARCHAR(50), 
	bank_cnaps VARCHAR(20), 
	contact_person VARCHAR(50), 
	contact_phone VARCHAR(20), 
	address VARCHAR(255), 
	remark VARCHAR(255), 
	status TINYINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_entity_company_status ON legal_entity (status);
CREATE INDEX idx_entity_company_taxno ON legal_entity (tax_no);
CREATE INDEX idx_entity_company_taxpayer ON legal_entity (taxpayer_type);

DROP TABLE IF EXISTS `logistics_trace`;
CREATE TABLE logistics_trace (
	carrier_code VARCHAR(32) NOT NULL, 
	carrier_name VARCHAR(50) NOT NULL, 
	tracking_no VARCHAR(64) NOT NULL, 
	phone_tail VARCHAR(16), 
	provider VARCHAR(32) NOT NULL, 
	transit_state VARCHAR(24) NOT NULL, 
	latest_context VARCHAR(500), 
	latest_location VARCHAR(100), 
	latest_node_time DATETIME, 
	signed_at DATETIME, 
	traces_json TEXT, 
	is_terminal TINYINT UNSIGNED NOT NULL, 
	subscribe_status VARCHAR(20) NOT NULL, 
	last_queried_at DATETIME, 
	next_poll_at DATETIME, 
	poll_fail_count INTEGER NOT NULL, 
	last_error VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_lt_carrier_tracking UNIQUE (carrier_code, tracking_no), 
	CONSTRAINT chk_lt_state CHECK (transit_state IN ('UNKNOWN', 'PENDING_PICKUP', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'SIGNED', 'EXCEPTION', 'RETURNED')), 
	CONSTRAINT chk_lt_terminal CHECK (is_terminal IN (0, 1))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_lt_poll_queue ON logistics_trace (is_terminal, next_poll_at);
CREATE INDEX idx_lt_tracking_no ON logistics_trace (tracking_no);

DROP TABLE IF EXISTS `monthly_statement`;
CREATE TABLE monthly_statement (
	statement_no VARCHAR(32) NOT NULL, 
	customer_id BIGINT UNSIGNED NOT NULL, 
	period VARCHAR(7) NOT NULL, 
	order_count INTEGER NOT NULL, 
	total_amount NUMERIC(14, 2) NOT NULL, 
	refund_amount NUMERIC(14, 2) NOT NULL, 
	receivable_amount NUMERIC(14, 2) NOT NULL, 
	paid_amount NUMERIC(14, 2) NOT NULL, 
	unpaid_amount NUMERIC(14, 2) NOT NULL, 
	due_date DATE NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	remark VARCHAR(500), 
	confirmed_at DATETIME, 
	settled_at DATETIME, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_ms_company_no UNIQUE (statement_no, deleted_at), 
	CONSTRAINT chk_ms_amounts_nonneg CHECK (total_amount >= 0 AND refund_amount >= 0 AND receivable_amount >= 0 AND paid_amount >= 0 AND unpaid_amount >= 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_ms_company_customer_period ON monthly_statement (customer_id, period);
CREATE INDEX idx_ms_company_status_due ON monthly_statement (status, due_date);
CREATE INDEX ix_monthly_statement_customer_id ON monthly_statement (customer_id);

DROP TABLE IF EXISTS `order_info`;
CREATE TABLE order_info (
	shop_id BIGINT UNSIGNED NOT NULL, 
	order_channel VARCHAR(20), 
	platform_order_no VARCHAR(64), 
	order_no VARCHAR(64) NOT NULL, 
	order_type VARCHAR(20), 
	customer_id BIGINT UNSIGNED, 
	employee_id BIGINT UNSIGNED, 
	consignee VARCHAR(50), 
	consignee_phone VARCHAR(20), 
	consignee_address VARCHAR(255), 
	pay_amount NUMERIC(14, 2) NOT NULL, 
	order_status VARCHAR(20), 
	pay_status TINYINT UNSIGNED, 
	settlement_type VARCHAR(20) NOT NULL, 
	due_date DATE, 
	statement_id BIGINT UNSIGNED, 
	is_exclude_stat TINYINT UNSIGNED, 
	remark VARCHAR(500), 
	pay_time DATETIME, 
	delivery_time DATETIME, 
	finish_time DATETIME, 
	cancel_time DATETIME, 
	shipping_cost NUMERIC(14, 2) NOT NULL, 
	source_order_id BIGINT UNSIGNED, 
	source_return_id BIGINT UNSIGNED, 
	contract_id BIGINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_order_company_no UNIQUE (order_no, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_order_company_ctime ON order_info (created_at);
CREATE INDEX idx_order_company_customer ON order_info (customer_id);
CREATE INDEX idx_order_company_employee ON order_info (employee_id);
CREATE INDEX idx_order_company_platformno ON order_info (platform_order_no);
CREATE INDEX idx_order_company_shop_status ON order_info (shop_id, order_status);
CREATE INDEX idx_order_contract ON order_info (contract_id);
CREATE INDEX idx_order_settle_stmt_created ON order_info (settlement_type, statement_id, created_at);
CREATE INDEX idx_order_source_order ON order_info (source_order_id);
CREATE INDEX idx_order_source_return ON order_info (source_return_id);
CREATE INDEX ix_order_info_statement_id ON order_info (statement_id);

DROP TABLE IF EXISTS `order_item`;
CREATE TABLE order_item (
	order_id BIGINT UNSIGNED NOT NULL, 
	sku_id BIGINT UNSIGNED NOT NULL, 
	quantity NUMERIC(14, 4) NOT NULL, 
	unit VARCHAR(20), 
	unit_price NUMERIC(14, 4) NOT NULL, 
	cost_price_snapshot NUMERIC(14, 4) NOT NULL, 
	cost_source VARCHAR(20) NOT NULL, 
	total_price NUMERIC(14, 2) NOT NULL, 
	line_type VARCHAR(20) NOT NULL COMMENT '明细类型：NORMAL正常销售/GIFT随货赠品/SAMPLE随单样品/COMP赔偿补发' DEFAULT 'NORMAL', 
	line_reason VARCHAR(255) COMMENT '赠品/样品/赔偿原因（非普通行必填，用于审计与费用归集）', 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT chk_oi_line_type CHECK (line_type IN ('NORMAL', 'GIFT', 'SAMPLE', 'COMP')), 
	CONSTRAINT chk_oi_qty_pos CHECK (quantity > 0), 
	CONSTRAINT chk_oi_cost_nonneg CHECK (cost_price_snapshot >= 0), 
	CONSTRAINT chk_oi_free_line_zero_price CHECK (line_type = 'NORMAL' OR (unit_price = 0 AND total_price = 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_oi_company_order ON order_item (order_id);
CREATE INDEX idx_oi_company_sku ON order_item (sku_id);
CREATE INDEX idx_oi_line_type_deleted ON order_item (line_type, deleted_at);

DROP TABLE IF EXISTS `order_item_batch`;
CREATE TABLE order_item_batch (
	shop_id BIGINT UNSIGNED NOT NULL, 
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	order_item_id BIGINT UNSIGNED NOT NULL, 
	delivery_item_id BIGINT UNSIGNED, 
	batch_id BIGINT UNSIGNED, 
	quantity NUMERIC(14, 4) NOT NULL, 
	cost_price NUMERIC(14, 4), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_oib_company_batch ON order_item_batch (batch_id);
CREATE INDEX idx_oib_company_delivery_item ON order_item_batch (delivery_item_id);
CREATE INDEX idx_oib_company_item ON order_item_batch (order_item_id);

DROP TABLE IF EXISTS `order_payment`;
CREATE TABLE order_payment (
	pay_no VARCHAR(32) NOT NULL, 
	order_id BIGINT UNSIGNED NOT NULL, 
	pay_amount NUMERIC(14, 2) NOT NULL, 
	pay_method VARCHAR(20), 
	pay_time DATETIME, 
	status TINYINT UNSIGNED, 
	third_party_no VARCHAR(64), 
	settle_batch_no VARCHAR(64) COMMENT '核销批次号/原始收款流水号；一次月结核销分摊多行时共享，子流水号存 third_party_no', 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_pay_company_no UNIQUE (pay_no), 
	CONSTRAINT uk_pay_company_third UNIQUE (third_party_no), 
	CONSTRAINT chk_pay_amount_pos CHECK (pay_amount > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_op_order_status ON order_payment (order_id, status);
CREATE INDEX idx_pay_company_order ON order_payment (order_id);
CREATE INDEX idx_pay_company_time ON order_payment (pay_time);
CREATE INDEX idx_pay_settle_batch ON order_payment (settle_batch_no);

DROP TABLE IF EXISTS `product`;
CREATE TABLE product (
	product_name VARCHAR(255) NOT NULL, 
	product_alias VARCHAR(255), 
	source VARCHAR(255), 
	mesh_size VARCHAR(32) NOT NULL, 
	cas_no VARCHAR(64), 
	category VARCHAR(100), 
	subcategory VARCHAR(64), 
	grade VARCHAR(32), 
	test_method VARCHAR(32), 
	status TINYINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_product_company_cas ON product (cas_no);
CREATE INDEX idx_product_company_cat ON product (category, subcategory);
CREATE INDEX idx_product_company_status ON product (status);

DROP TABLE IF EXISTS `product_sku`;
CREATE TABLE product_sku (
	product_id BIGINT UNSIGNED NOT NULL, 
	package_size VARCHAR(50) NOT NULL, 
	sku_code VARCHAR(100) NOT NULL, 
	cas_no VARCHAR(64), 
	mesh_size VARCHAR(32), 
	base_unit VARCHAR(20) NOT NULL, 
	aux_unit VARCHAR(20), 
	unit_conversion NUMERIC(14, 4) NOT NULL, 
	product_color VARCHAR(60), 
	extraction_method VARCHAR(64), 
	grade VARCHAR(32), 
	test_method VARCHAR(32), 
	purity NUMERIC(5, 2), 
	status TINYINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_sku_company_code UNIQUE (sku_code, deleted_at), 
	CONSTRAINT chk_sku_purity CHECK (purity IS NULL OR (purity >= 0 AND purity <= 100))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_sku_company_cas ON product_sku (cas_no);
CREATE INDEX idx_sku_company_product ON product_sku (product_id);

DROP TABLE IF EXISTS `purchase_order`;
CREATE TABLE purchase_order (
	purchase_no VARCHAR(32) NOT NULL, 
	supplier_id BIGINT UNSIGNED NOT NULL, 
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	employee_id BIGINT UNSIGNED, 
	purchaser_name VARCHAR(64), 
	total_amount NUMERIC(14, 2) NOT NULL, 
	shipping_fee NUMERIC(14, 2) NOT NULL, 
	status TINYINT UNSIGNED, 
	expect_arrive_date DATE, 
	remark VARCHAR(500), 
	contract_id BIGINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_po_company_purchaseno UNIQUE (purchase_no, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_po_company_employee ON purchase_order (employee_id);
CREATE INDEX idx_po_company_status_ctime ON purchase_order (status, created_at);
CREATE INDEX idx_po_company_supplier ON purchase_order (supplier_id);
CREATE INDEX idx_po_contract ON purchase_order (contract_id);

DROP TABLE IF EXISTS `purchase_order_item`;
CREATE TABLE purchase_order_item (
	purchase_id BIGINT UNSIGNED NOT NULL, 
	sku_id BIGINT UNSIGNED NOT NULL, 
	quote_id BIGINT UNSIGNED, 
	quantity NUMERIC(14, 4) NOT NULL, 
	unit_price NUMERIC(14, 4) NOT NULL, 
	total_price NUMERIC(14, 2) NOT NULL, 
	inbound_qty NUMERIC(14, 4), 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_poi_company_po ON purchase_order_item (purchase_id);
CREATE INDEX idx_poi_company_sku ON purchase_order_item (sku_id);

DROP TABLE IF EXISTS `purchase_return_item`;
CREATE TABLE purchase_return_item (
	return_id BIGINT UNSIGNED NOT NULL, 
	purchase_item_id BIGINT UNSIGNED, 
	sku_id BIGINT UNSIGNED NOT NULL, 
	batch_id BIGINT UNSIGNED NOT NULL, 
	quantity NUMERIC(14, 4) NOT NULL, 
	stock_qty NUMERIC(14, 4) NOT NULL, 
	unit VARCHAR(20), 
	unit_cost NUMERIC(14, 4) NOT NULL, 
	cost_amount NUMERIC(14, 2) NOT NULL, 
	reason VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_pri_batch ON purchase_return_item (batch_id);
CREATE INDEX idx_pri_return ON purchase_return_item (return_id);
CREATE INDEX idx_pri_sku ON purchase_return_item (sku_id);

DROP TABLE IF EXISTS `purchase_return_order`;
CREATE TABLE purchase_return_order (
	return_no VARCHAR(32) NOT NULL, 
	supplier_id BIGINT UNSIGNED NOT NULL, 
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	purchase_order_id BIGINT UNSIGNED, 
	status VARCHAR(20) NOT NULL, 
	return_reason VARCHAR(500), 
	logistics_company VARCHAR(64), 
	tracking_no VARCHAR(64), 
	receive_remark VARCHAR(255), 
	status_remark VARCHAR(255), 
	total_qty NUMERIC(14, 4) NOT NULL, 
	total_cost_amount NUMERIC(14, 2) NOT NULL, 
	approver_id BIGINT UNSIGNED, 
	approved_at DATETIME, 
	shipper_id BIGINT UNSIGNED, 
	shipped_at DATETIME, 
	receiver_id BIGINT UNSIGNED, 
	received_at DATETIME, 
	closed_at DATETIME, 
	cancelled_at DATETIME, 
	remark VARCHAR(500), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_pro_return_no UNIQUE (return_no, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_pro_po ON purchase_return_order (purchase_order_id);
CREATE INDEX idx_pro_status_ctime ON purchase_return_order (status, created_at);
CREATE INDEX idx_pro_supplier ON purchase_return_order (supplier_id);

DROP TABLE IF EXISTS `refund`;
CREATE TABLE refund (
	refund_no VARCHAR(32) NOT NULL, 
	order_id BIGINT UNSIGNED NOT NULL, 
	return_id BIGINT UNSIGNED, 
	refund_amount NUMERIC(14, 2) NOT NULL, 
	refund_method VARCHAR(20), 
	refund_time DATETIME, 
	status VARCHAR(20), 
	refund_kind VARCHAR(32) NOT NULL COMMENT '退款性质：RETURN_GOODS/REFUND_ONLY_QTY/PRICE_DIFF/COMPENSATION/OTHER' DEFAULT 'OTHER', 
	third_party_no VARCHAR(64), 
	remark VARCHAR(255), 
	created_by BIGINT UNSIGNED, 
	created_user_id BIGINT UNSIGNED, 
	reviewed_by BIGINT UNSIGNED, 
	reviewed_at DATETIME, 
	review_remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT uk_refund_company_no UNIQUE (refund_no), 
	CONSTRAINT uk_refund_company_third UNIQUE (third_party_no), 
	CONSTRAINT chk_refund_amount_pos CHECK (refund_amount > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_refund_company_order ON refund (order_id);
CREATE INDEX idx_refund_company_return ON refund (return_id);
CREATE INDEX idx_refund_company_time ON refund (refund_time);
CREATE INDEX idx_refund_kind ON refund (refund_kind);
CREATE INDEX idx_refund_order_status ON refund (order_id, status);
CREATE INDEX idx_refund_status_time ON refund (status, refund_time);

DROP TABLE IF EXISTS `sales_return_disposition`;
CREATE TABLE sales_return_disposition (
	return_id BIGINT UNSIGNED NOT NULL, 
	return_item_id BIGINT UNSIGNED NOT NULL, 
	order_item_id BIGINT UNSIGNED NOT NULL, 
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	batch_id BIGINT UNSIGNED, 
	quality_status TINYINT UNSIGNED NOT NULL, 
	order_qty NUMERIC(14, 4) NOT NULL, 
	stock_qty NUMERIC(14, 4) NOT NULL, 
	target_batch_id BIGINT UNSIGNED, 
	remark VARCHAR(255), 
	operator_id BIGINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT chk_srd_invariants CHECK (order_qty > 0 AND stock_qty >= 0 AND quality_status IN (1, 2, 3, 4))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_srd_batch ON sales_return_disposition (batch_id);
CREATE INDEX idx_srd_oi_quality ON sales_return_disposition (order_item_id, quality_status);
CREATE INDEX idx_srd_return ON sales_return_disposition (return_id);
CREATE INDEX idx_srd_return_item ON sales_return_disposition (return_item_id);

DROP TABLE IF EXISTS `sales_return_item`;
CREATE TABLE sales_return_item (
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	return_id BIGINT UNSIGNED NOT NULL, 
	order_item_id BIGINT UNSIGNED NOT NULL, 
	batch_id BIGINT UNSIGNED, 
	return_qty NUMERIC(14, 4) NOT NULL, 
	actual_qty NUMERIC(14, 4), 
	return_type TINYINT UNSIGNED, 
	quality_status TINYINT UNSIGNED NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id), 
	CONSTRAINT chk_sri_invariants CHECK (return_qty > 0 AND (actual_qty IS NULL OR actual_qty >= 0) AND return_type IN (1, 2) AND quality_status IN (1, 2, 3, 4) AND (return_type != 2 OR actual_qty IS NULL OR actual_qty = 0))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_sri_company_batch ON sales_return_item (batch_id);
CREATE INDEX idx_sri_company_item ON sales_return_item (order_item_id);
CREATE INDEX idx_sri_company_return ON sales_return_item (return_id);
CREATE INDEX idx_sri_company_warehouse_return ON sales_return_item (warehouse_id, return_id);

DROP TABLE IF EXISTS `sales_return_note`;
CREATE TABLE sales_return_note (
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	shop_id BIGINT UNSIGNED NOT NULL, 
	return_no VARCHAR(32) NOT NULL, 
	order_id BIGINT UNSIGNED NOT NULL, 
	customer_id BIGINT UNSIGNED NOT NULL, 
	status VARCHAR(20), 
	logistics_company VARCHAR(50) NOT NULL, 
	tracking_no VARCHAR(64) NOT NULL, 
	return_reason VARCHAR(255), 
	remark VARCHAR(500), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_srn_company_no UNIQUE (return_no, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_return_company_customer ON sales_return_note (customer_id);
CREATE INDEX idx_return_company_order ON sales_return_note (order_id);
CREATE INDEX idx_return_company_shop_status ON sales_return_note (shop_id, status);
CREATE INDEX idx_return_company_warehouse_status ON sales_return_note (warehouse_id, status);

DROP TABLE IF EXISTS `sample_item`;
CREATE TABLE sample_item (
	shop_id BIGINT UNSIGNED NOT NULL, 
	sample_order_id BIGINT UNSIGNED NOT NULL, 
	sku_id BIGINT UNSIGNED NOT NULL, 
	batch_id BIGINT UNSIGNED, 
	quantity NUMERIC(14, 4) NOT NULL, 
	unit VARCHAR(20), 
	sample_fee NUMERIC(14, 2) NOT NULL, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_si_company_order ON sample_item (sample_order_id);
CREATE INDEX idx_si_company_sku ON sample_item (sku_id);

DROP TABLE IF EXISTS `sample_order`;
CREATE TABLE sample_order (
	warehouse_id BIGINT UNSIGNED NOT NULL, 
	shop_id BIGINT UNSIGNED NOT NULL, 
	sample_no VARCHAR(32) NOT NULL, 
	customer_id BIGINT UNSIGNED NOT NULL, 
	employee_id BIGINT UNSIGNED, 
	consignee VARCHAR(50) NOT NULL, 
	consignee_phone VARCHAR(32) NOT NULL, 
	consignee_address VARCHAR(255) NOT NULL, 
	status VARCHAR(20), 
	sample_fee NUMERIC(14, 2), 
	shipping_fee NUMERIC(14, 2), 
	logistics_company VARCHAR(50) NOT NULL, 
	tracking_no VARCHAR(64), 
	remark VARCHAR(500), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_so_company_no UNIQUE (sample_no, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_sample_company_customer ON sample_order (customer_id);
CREATE INDEX idx_sample_company_employee ON sample_order (employee_id);
CREATE INDEX idx_sample_company_shop_status ON sample_order (shop_id, status);
CREATE INDEX idx_sample_company_tracking ON sample_order (tracking_no);
CREATE INDEX idx_sample_company_warehouse ON sample_order (warehouse_id);

DROP TABLE IF EXISTS `shop`;
CREATE TABLE shop (
	entity_id BIGINT UNSIGNED, 
	shop_name VARCHAR(100) NOT NULL, 
	platform VARCHAR(50) NOT NULL, 
	shop_url VARCHAR(255), 
	status TINYINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_shop_company_entity ON shop (entity_id);

DROP TABLE IF EXISTS `supplier`;
CREATE TABLE supplier (
	supplier_code VARCHAR(64) NOT NULL, 
	supplier_name VARCHAR(255) NOT NULL, 
	contact_person VARCHAR(50), 
	contact_phone VARCHAR(20), 
	address VARCHAR(255), 
	bank_name VARCHAR(100), 
	bank_account VARCHAR(50), 
	bank_cnaps VARCHAR(20), 
	credit_code VARCHAR(50), 
	taxpayer_type VARCHAR(20), 
	registered_capital VARCHAR(100), 
	status TINYINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_supplier_company_code ON supplier (supplier_code);
CREATE INDEX idx_supplier_company_status ON supplier (status);
CREATE INDEX idx_supplier_company_taxno ON supplier (credit_code);

DROP TABLE IF EXISTS `supplier_claim`;
CREATE TABLE supplier_claim (
	claim_no VARCHAR(32) NOT NULL, 
	supplier_id BIGINT UNSIGNED NOT NULL, 
	purchase_return_id BIGINT UNSIGNED, 
	purchase_order_id BIGINT UNSIGNED, 
	claim_type VARCHAR(16) NOT NULL, 
	amount NUMERIC(14, 2) NOT NULL, 
	settled_amount NUMERIC(14, 2) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	reason VARCHAR(500), 
	remark VARCHAR(500), 
	operator_id BIGINT UNSIGNED, 
	settled_at DATETIME, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_sc_claim_no UNIQUE (claim_no, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_sc_po ON supplier_claim (purchase_order_id);
CREATE INDEX idx_sc_return ON supplier_claim (purchase_return_id);
CREATE INDEX idx_sc_supplier_status ON supplier_claim (supplier_id, status);

DROP TABLE IF EXISTS `supplier_claim_settlement`;
CREATE TABLE supplier_claim_settlement (
	claim_id BIGINT UNSIGNED NOT NULL, 
	amount NUMERIC(14, 2) NOT NULL, 
	method VARCHAR(20) NOT NULL, 
	ref_no VARCHAR(64), 
	remark VARCHAR(255), 
	operator_id BIGINT UNSIGNED, 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_scs_claim ON supplier_claim_settlement (claim_id);

DROP TABLE IF EXISTS `supplier_quote`;
CREATE TABLE supplier_quote (
	quote_no VARCHAR(32) NOT NULL, 
	supplier_id BIGINT UNSIGNED NOT NULL, 
	sku_id BIGINT UNSIGNED NOT NULL, 
	quote_price NUMERIC(14, 4) NOT NULL, 
	is_tax_included TINYINT UNSIGNED, 
	min_order_qty NUMERIC(14, 4), 
	quote_date DATE NOT NULL, 
	valid_start_date DATE NOT NULL, 
	valid_end_date DATE, 
	status TINYINT UNSIGNED, 
	remark VARCHAR(500), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_quote_company_no UNIQUE (quote_no, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_quote_company_sku_valid ON supplier_quote (sku_id, status, valid_start_date, valid_end_date);
CREATE INDEX idx_quote_company_supplier_sku ON supplier_quote (supplier_id, sku_id);

DROP TABLE IF EXISTS `sys_dict`;
CREATE TABLE sys_dict (
	dict_type VARCHAR(50) NOT NULL, 
	dict_code VARCHAR(50) NOT NULL, 
	dict_label VARCHAR(100) NOT NULL, 
	dict_value VARCHAR(255), 
	sort INTEGER, 
	status TINYINT UNSIGNED, 
	remark VARCHAR(255), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_dict_company_type_code UNIQUE (dict_type, dict_code, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_dict_company_type_sort ON sys_dict (dict_type, status, sort);

DROP TABLE IF EXISTS `warehouse`;
CREATE TABLE warehouse (
	warehouse_code VARCHAR(64) NOT NULL, 
	warehouse_name VARCHAR(128) NOT NULL, 
	address VARCHAR(255), 
	contact VARCHAR(64), 
	phone VARCHAR(32), 
	is_enable SMALLINT NOT NULL, 
	remark VARCHAR(500), 
	id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT, 
	created_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	updated_at DATETIME DEFAULT CURRENT_TIMESTAMP, 
	deleted_at DATETIME NOT NULL DEFAULT '1970-01-01 00:00:00', 
	PRIMARY KEY (id), 
	CONSTRAINT uk_company_code UNIQUE (warehouse_code, deleted_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;
CREATE INDEX idx_company ON warehouse (deleted_at);

SET FOREIGN_KEY_CHECKS = 1;
