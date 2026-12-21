-- =============================================================================
-- 星尘生物（XingChen Bio）完整数据库建表脚本（MySQL 8.0 / 9.x）
-- 已合并基础业务表、RBAC 权限与审计表、B2B 扩展字段及月结对账单表（共 39 张表）
-- 软删除约定：deleted_at NOT NULL DEFAULT '1970-01-01 00:00:00'
-- =============================================================================

CREATE DATABASE IF NOT EXISTS `xing_chen_bio`
  DEFAULT CHARACTER SET utf8mb4
  DEFAULT COLLATE utf8mb4_0900_ai_ci;

USE `xing_chen_bio`;

SET NAMES utf8mb4;
SET FOREIGN_KEY_CHECKS = 0;

DROP TABLE IF EXISTS `auth_audit_log`;
CREATE TABLE `auth_audit_log` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL,
  `operator_id` bigint unsigned DEFAULT NULL,
  `module` varchar(64) NOT NULL,
  `action` varchar(64) NOT NULL,
  `biz_id` varchar(64) DEFAULT '',
  `trace_id` varchar(64) DEFAULT '',
  `detail_json` text,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_audit_company_mod` (`company_id`,`module`,`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='关键业务审计日志表';
DROP TABLE IF EXISTS `auth_permission`;
CREATE TABLE `auth_permission` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '权限ID',
  `perm_code` varchar(128) NOT NULL COMMENT '权限编码如 order:write',
  `perm_name` varchar(128) NOT NULL COMMENT '权限名称',
  `resource` varchar(64) NOT NULL COMMENT '资源模块',
  `action` varchar(32) NOT NULL COMMENT '操作类型',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_perm_code` (`perm_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='权限字典表';
DROP TABLE IF EXISTS `auth_role`;
CREATE TABLE `auth_role` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '角色ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `role_code` varchar(64) NOT NULL COMMENT '角色编码',
  `role_name` varchar(64) NOT NULL COMMENT '角色名称',
  `data_scope` varchar(20) NOT NULL DEFAULT 'SELF' COMMENT '数据权限 SELF/SHOP/COMPANY',
  `remark` varchar(255) DEFAULT '' COMMENT '备注',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_role_code` (`company_id`,`role_code`,`deleted_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色表';
DROP TABLE IF EXISTS `auth_role_permission`;
CREATE TABLE `auth_role_permission` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL,
  `role_id` bigint unsigned NOT NULL,
  `permission_id` bigint unsigned NOT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_role_perm` (`company_id`,`role_id`,`permission_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色权限关联表';
DROP TABLE IF EXISTS `auth_user_account`;
CREATE TABLE `auth_user_account` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '账号ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `username` varchar(64) NOT NULL COMMENT '登录用户名',
  `password_hash` varchar(255) NOT NULL COMMENT '密码哈希',
  `employee_id` bigint unsigned DEFAULT NULL COMMENT '关联员工ID',
  `is_super_admin` tinyint unsigned NOT NULL DEFAULT '0' COMMENT '是否租户超级管理员 0否 1是',
  `data_scope` varchar(20) NOT NULL DEFAULT 'SELF' COMMENT '数据权限 SELF本人/SHOP本店铺/COMPANY全公司',
  `status` tinyint unsigned NOT NULL DEFAULT '1' COMMENT '1正常 0停用',
  `token_version` int unsigned NOT NULL DEFAULT '1' COMMENT '令牌版本号(改密/停用/改权时自增以立即吊销旧Token)',
  `failed_login_count` int unsigned NOT NULL DEFAULT '0' COMMENT '连续登录失败次数',
  `locked_until` datetime DEFAULT NULL COMMENT '账号临时锁定截止时间',
  `last_login_at` datetime DEFAULT NULL COMMENT '最近登录时间',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_user_company_name` (`company_id`,`username`,`deleted_at`),
  KEY `idx_auth_user_emp` (`company_id`,`employee_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='系统登录账号表';
DROP TABLE IF EXISTS `auth_user_role`;
CREATE TABLE `auth_user_role` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL,
  `user_id` bigint unsigned NOT NULL,
  `role_id` bigint unsigned NOT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_user_role` (`company_id`,`user_id`,`role_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='用户角色关联表';
DROP TABLE IF EXISTS `brush_order_cost`;
CREATE TABLE `brush_order_cost` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '记录ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '店铺ID',
  `order_id` bigint unsigned NOT NULL COMMENT '关联刷单订单ID',
  `principal_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '垫付本金',
  `commission_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '佣金',
  `shipping_cost` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '空包快递费',
  `total_cost` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '总费用',
  `pay_status` tinyint unsigned NOT NULL DEFAULT '0' COMMENT '0未结算 1已结算',
  `settled_time` datetime DEFAULT NULL COMMENT '结算时间',
  `remark` varchar(255) DEFAULT '' COMMENT '备注',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_boc_company_order` (`company_id`,`order_id`),
  KEY `idx_boc_company_shop_pay` (`company_id`,`shop_id`,`pay_status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='刷单运营费用表';
DROP TABLE IF EXISTS `company`;
CREATE TABLE `company` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '租户公司ID',
  `company_code` varchar(50) DEFAULT NULL COMMENT '公司唯一编码',
  `company_name` varchar(255) NOT NULL COMMENT '营业执照全称',
  `short_name` varchar(100) DEFAULT NULL COMMENT '企业简称',
  `contact_person` varchar(50) DEFAULT '' COMMENT '对接联系人',
  `contact_phone` varchar(20) DEFAULT '' COMMENT '联系电话',
  `legal_person` varchar(50) DEFAULT '' COMMENT '法定代表人',
  `address` varchar(255) DEFAULT '' COMMENT '公司注册地址',
  `tax_no` varchar(50) DEFAULT '' COMMENT '统一社会信用代码',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1正常 0停用',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_company_code` (`company_code`,`deleted_at`),
  KEY `idx_company_taxno` (`tax_no`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='租户总公司表';
DROP TABLE IF EXISTS `company_contact`;
CREATE TABLE `company_contact` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '联系人ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `rel_type` varchar(20) NOT NULL COMMENT '关联类型：CUSTOMER客户 / SUPPLIER供应商',
  `rel_id` bigint unsigned NOT NULL COMMENT '关联的客户ID/供应商ID',
  `contact_name` varchar(50) NOT NULL COMMENT '联系人姓名',
  `contact_phone` varchar(20) DEFAULT '' COMMENT '联系电话',
  `position` varchar(50) DEFAULT '' COMMENT '职位（采购经理/仓管/财务等）',
  `is_default` tinyint unsigned DEFAULT '0' COMMENT '是否默认联系人 0否 1是',
  `remark` varchar(255) DEFAULT '' COMMENT '备注',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_cc_company_rel` (`company_id`,`rel_type`,`rel_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户/供应商联系人表';
DROP TABLE IF EXISTS `customer`;
CREATE TABLE `customer` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '客户ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `customer_type` tinyint unsigned DEFAULT '1' COMMENT '1工厂客户 2个人客户',
  `customer_name` varchar(255) NOT NULL COMMENT '客户名称',
  `license_name` varchar(255) DEFAULT '' COMMENT '营业执照全称（工厂客户填写）',
  `credit_code` varchar(50) DEFAULT '' COMMENT '统一社会信用代码（工厂客户填写）',
  `contact_person` varchar(50) DEFAULT '' COMMENT '对接联系人',
  `phone` varchar(20) DEFAULT '' COMMENT '联系电话',
  `level` varchar(20) DEFAULT 'NORMAL' COMMENT '客户等级 NORMAL/VIP/SVIP',
  `owner_shop_id` bigint unsigned DEFAULT NULL COMMENT '归属店铺ID（默认建档人归属店铺，公海客户为NULL）',
  `owner_employee_id` bigint unsigned DEFAULT NULL COMMENT '归属业务员ID（公海客户为NULL）',
  `is_public_pool` tinyint unsigned NOT NULL DEFAULT '0' COMMENT '是否公海客户：0私有/店铺客户，1公海客户',
  `interested_products` varchar(1000) DEFAULT '' COMMENT '客户关注的商品列表（JSON数组）',
  `follow_stage` varchar(20) DEFAULT 'LEAD' COMMENT '当前跟进阶段',
  `last_follow_at` datetime DEFAULT NULL COMMENT '最近跟进时间',
  `next_follow_at` datetime DEFAULT NULL COMMENT '下次计划跟进时间',
  `order_count` int unsigned DEFAULT '0' COMMENT '累计成交订单数',
  `settlement_type` varchar(20) NOT NULL DEFAULT 'PREPAID' COMMENT '结算方式：PREPAID现结/MONTHLY月结',
  `monthly_due_day` tinyint unsigned NOT NULL DEFAULT '15' COMMENT '月结次月还款日(1-28)',
  `credit_limit` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '信用额度',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1正常 0停用',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_customer_company_phone` (`company_id`,`phone`),
  KEY `idx_customer_company_taxno` (`company_id`,`credit_code`),
  KEY `idx_customer_company_pool_shop` (`company_id`,`is_public_pool`,`owner_shop_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户信息表';
DROP TABLE IF EXISTS `customer_follow_up`;
CREATE TABLE `customer_follow_up` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL,
  `customer_id` bigint unsigned NOT NULL COMMENT '客户ID',
  `shop_id` bigint unsigned DEFAULT NULL COMMENT '跟进时客户归属店铺ID',
  `employee_id` bigint unsigned DEFAULT NULL COMMENT '跟进业务员ID',
  `follow_type` varchar(20) NOT NULL DEFAULT 'WECHAT' COMMENT '跟进方式：PHONE/WECHAT/QUOTE/SAMPLE/VISIT/PAYMENT/OTHER',
  `stage` varchar(20) NOT NULL DEFAULT 'CONTACTING' COMMENT '跟进阶段：LEAD/CONTACTING/QUOTED/SAMPLING/NEGOTIATING/WON/LOST',
  `content` varchar(2000) NOT NULL COMMENT '本次沟通纪要',
  `next_follow_at` datetime DEFAULT NULL COMMENT '下次计划跟进时间',
  `next_plan` varchar(500) DEFAULT '' COMMENT '下一步行动计划',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_cfu_company_customer_time` (`company_id`,`customer_id`,`created_at`),
  KEY `idx_cfu_company_emp_time` (`company_id`,`employee_id`,`created_at`),
  KEY `idx_cfu_company_shop_time` (`company_id`,`shop_id`,`created_at`),
  KEY `idx_cfu_company_next` (`company_id`,`next_follow_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户跟进记录表';
DROP TABLE IF EXISTS `customer_shop_rel`;
CREATE TABLE `customer_shop_rel` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '主键',
  `company_id` bigint unsigned NOT NULL COMMENT '租户ID',
  `customer_id` bigint unsigned NOT NULL COMMENT '客户ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '绑定店铺ID',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_customer_shop` (`company_id`,`customer_id`,`shop_id`),
  KEY `idx_csr_company_shop` (`company_id`,`shop_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户店铺关联表';
DROP TABLE IF EXISTS `delivery_item`;
CREATE TABLE `delivery_item` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '发货明细ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '出库仓库ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '归属店铺ID',
  `delivery_id` bigint unsigned NOT NULL COMMENT '发货单ID',
  `order_item_id` bigint unsigned NOT NULL COMMENT '订单明细ID',
  `sku_id` bigint unsigned DEFAULT NULL COMMENT '仓库实发SKU ID（空则默认同订单明细SKU）',
  `quantity` decimal(14,4) NOT NULL COMMENT '本次发货数量',
  `unit` varchar(20) DEFAULT '' COMMENT '仓库实发单位（如 g/kg/ml/L/袋/瓶）',
  `order_fulfill_qty` decimal(14,4) DEFAULT NULL COMMENT '折算抵扣订单明细数量（空则默认等于quantity）',
  `remark` varchar(255) DEFAULT '' COMMENT '本批明细货物说明/备注',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`id`),
  KEY `idx_di_company_warehouse_delivery` (`company_id`,`warehouse_id`,`delivery_id`),
  KEY `idx_di_company_item` (`company_id`,`order_item_id`),
  KEY `idx_di_company_delivery` (`company_id`,`delivery_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='发货单明细表';
DROP TABLE IF EXISTS `delivery_note`;
CREATE TABLE `delivery_note` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '发货单ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '出库仓库ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '归属店铺ID',
  `delivery_no` varchar(32) NOT NULL COMMENT '发货单号',
  `order_id` bigint unsigned NOT NULL COMMENT '关联订单ID',
  `logistics_company` varchar(50) DEFAULT '' COMMENT '物流公司',
  `tracking_no` varchar(64) DEFAULT '' COMMENT '快递单号',
  `shipping_cost` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '本发货单物流成本',
  `status` varchar(20) DEFAULT 'PENDING' COMMENT '状态 PENDING待发货/SHIPPED已发货/SIGNED已签收',
  `delivery_type` varchar(20) NOT NULL DEFAULT 'SELF' COMMENT '发货类型：SELF自仓发货 / DROP_SHIP供应商代发',
  `supplier_id` bigint unsigned DEFAULT NULL COMMENT '代发供应商ID（delivery_type=DROP_SHIP时必填，自仓发货为NULL）',
  `remark` varchar(255) DEFAULT '' COMMENT '发货备注',
  `ship_time` datetime DEFAULT NULL COMMENT '发货时间',
  `sign_time` datetime DEFAULT NULL COMMENT '签收时间',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_dn_company_no` (`company_id`,`delivery_no`,`deleted_at`),
  KEY `idx_dn_company_order` (`company_id`,`order_id`),
  KEY `idx_dn_company_tracking` (`company_id`,`tracking_no`),
  KEY `idx_dn_company_warehouse_status` (`company_id`,`warehouse_id`,`status`),
  KEY `idx_dn_company_supplier_status` (`company_id`,`supplier_id`,`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='发货单主表';
DROP TABLE IF EXISTS `employee`;
CREATE TABLE `employee` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '员工ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `name` varchar(50) NOT NULL COMMENT '员工姓名',
  `gender` varchar(10) DEFAULT '' COMMENT '性别：男/女',
  `id_card` varchar(32) DEFAULT '' COMMENT '身份证号',
  `phone` varchar(20) DEFAULT '' COMMENT '手机号',
  `address` varchar(255) DEFAULT '' COMMENT '住址',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1在职 0离职',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_emp_company_status` (`company_id`,`status`),
  KEY `idx_emp_company_phone` (`company_id`,`phone`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='员工信息表';
DROP TABLE IF EXISTS `employee_shop_charge`;
CREATE TABLE `employee_shop_charge` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '主键ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `employee_id` bigint unsigned NOT NULL COMMENT '员工ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '负责店铺ID',
  `start_date` date NOT NULL COMMENT '接管开始日期',
  `end_date` date DEFAULT NULL COMMENT '接管结束日期',
  `is_valid` tinyint unsigned DEFAULT '1' COMMENT '1有效 0失效',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  `active_uk` tinyint unsigned GENERATED ALWAYS AS (if(((`is_valid` = 1) and (`deleted_at` = _utf8mb4'1970-01-01 00:00:00')),1,NULL)) VIRTUAL,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_esc_company_emp_shop_active` (`company_id`,`employee_id`,`shop_id`,`active_uk`),
  KEY `idx_company_emp` (`company_id`,`employee_id`,`is_valid`),
  KEY `idx_company_shop` (`company_id`,`shop_id`,`is_valid`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='员工店铺负责关联表';
DROP TABLE IF EXISTS `inbound_no_seq`;
CREATE TABLE `inbound_no_seq` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL,
  `inbound_type` varchar(16) NOT NULL COMMENT '入库类型码: CG/XT/TH/SC',
  `biz_date` varchar(8) NOT NULL COMMENT '入库日期 YYYYMMDD',
  `warehouse_code` varchar(32) NOT NULL COMMENT '仓库编码',
  `current_seq` int unsigned NOT NULL DEFAULT '0' COMMENT '当日流水号',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_inbound_no_seq` (`company_id`,`inbound_type`,`biz_date`,`warehouse_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='入库单号每日分仓分类型流水计数器';
DROP TABLE IF EXISTS `inventory_batch`;
CREATE TABLE `inventory_batch` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '批次ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '仓库ID',
  `sku_id` bigint unsigned NOT NULL COMMENT 'SKU ID',
  `inbound_no` varchar(64) DEFAULT '' COMMENT '入库单号，如 CG20261202-WK-0001',
  `inbound_type` varchar(16) DEFAULT 'CG' COMMENT '入库类型码: CG采购/XT调拨/TH退货/SC生产投料回库',
  `batch_no` varchar(64) NOT NULL COMMENT '批次编号',
  `supplier_id` bigint unsigned NOT NULL COMMENT '供货供应商ID',
  `purchase_order_id` bigint unsigned DEFAULT NULL COMMENT '来源采购单ID',
  `purchase_item_id` bigint unsigned DEFAULT NULL COMMENT '来源采购明细ID',
  `tracking_no` varchar(64) DEFAULT '' COMMENT '入库物流单号',
  `goods_name` varchar(255) DEFAULT '' COMMENT '入库货物名称',
  `spec` varchar(100) DEFAULT '' COMMENT '入库货物规格',
  `weight` decimal(14,4) DEFAULT NULL COMMENT '入库货物重量',
  `production_date` date DEFAULT NULL COMMENT '生产日期',
  `expire_date` date DEFAULT NULL COMMENT '保质期到期日',
  `purchase_price` decimal(14,4) DEFAULT '0.0000' COMMENT '入库采购单价',
  `stock_qty` decimal(14,4) NOT NULL DEFAULT '0.0000' COMMENT '总库存数量',
  `available_qty` decimal(14,4) NOT NULL DEFAULT '0.0000' COMMENT '可用库存数量',
  `locked_qty` decimal(14,4) NOT NULL DEFAULT '0.0000' COMMENT '锁定库存数量',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '入库时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_batch_unique` (`company_id`,`warehouse_id`,`sku_id`,`batch_no`,`deleted_at`),
  KEY `idx_batch_company_sku` (`company_id`,`sku_id`),
  KEY `idx_batch_company_expire` (`company_id`,`expire_date`),
  KEY `idx_batch_fefo` (`company_id`,`warehouse_id`,`sku_id`,`expire_date`),
  KEY `idx_batch_company_supplier` (`company_id`,`supplier_id`),
  KEY `idx_batch_company_po` (`company_id`,`purchase_order_id`),
  CONSTRAINT `chk_batch_qty` CHECK (((`stock_qty` >= 0) and (`available_qty` >= 0) and (`locked_qty` >= 0) and (`stock_qty` = (`available_qty` + `locked_qty`))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存批次明细表';
DROP TABLE IF EXISTS `inventory_log`;
CREATE TABLE `inventory_log` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '流水ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '仓库ID',
  `batch_id` bigint unsigned DEFAULT NULL COMMENT '关联批次ID',
  `sku_id` bigint unsigned NOT NULL COMMENT 'SKU ID',
  `before_qty` decimal(14,4) NOT NULL DEFAULT '0.0000' COMMENT '变动前库存',
  `change_qty` decimal(14,4) NOT NULL COMMENT '变动数量，正增负减',
  `after_qty` decimal(14,4) NOT NULL DEFAULT '0.0000' COMMENT '变动后库存',
  `type` varchar(20) NOT NULL COMMENT '类型：IN入库/OUT出库/LOCK锁定/UNLOCK解锁/RETURN退货回库',
  `inbound_no` varchar(64) DEFAULT '' COMMENT '关联入库单号',
  `ref_type` varchar(20) DEFAULT '' COMMENT '关联单据类型：ORDER/PURCHASE/RETURN',
  `ref_id` bigint unsigned DEFAULT NULL COMMENT '关联单据ID',
  `operator_id` bigint unsigned DEFAULT NULL COMMENT '操作人ID',
  `remark` varchar(255) DEFAULT '' COMMENT '变动备注',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '变动时间',
  PRIMARY KEY (`id`),
  KEY `idx_log_company_sku` (`company_id`,`sku_id`),
  KEY `idx_log_company_ref` (`company_id`,`ref_type`,`ref_id`),
  KEY `idx_log_company_batch` (`company_id`,`batch_id`),
  KEY `idx_log_company_wh_sku_time` (`company_id`,`warehouse_id`,`sku_id`,`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='库存变动流水表（永久留存）';
DROP TABLE IF EXISTS `legal_entity`;
CREATE TABLE `legal_entity` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '经营主体ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属集团租户ID',
  `entity_code` varchar(64) DEFAULT '' COMMENT '主体编码',
  `entity_name` varchar(255) NOT NULL COMMENT '公司全称/营业执照名称',
  `short_name` varchar(100) DEFAULT '' COMMENT '公司简称',
  `taxpayer_type` varchar(20) NOT NULL DEFAULT 'SMALL_SCALE' COMMENT '纳税人资质：GENERAL一般纳税人 / SMALL_SCALE小规模',
  `tax_no` varchar(50) DEFAULT '' COMMENT '统一社会信用代码/税号',
  `legal_person` varchar(50) DEFAULT '' COMMENT '法定代表人',
  `bank_name` varchar(100) DEFAULT '' COMMENT '开户银行',
  `bank_account` varchar(50) DEFAULT '' COMMENT '对公账号',
  `bank_cnaps` varchar(20) DEFAULT '' COMMENT '联行号',
  `contact_person` varchar(50) DEFAULT '' COMMENT '联系人',
  `contact_phone` varchar(20) DEFAULT '' COMMENT '联系电话',
  `address` varchar(255) DEFAULT '' COMMENT '注册/办公地址',
  `remark` varchar(255) DEFAULT '' COMMENT '备注',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1正常 0停用',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  KEY `idx_entity_company_taxpayer` (`company_id`,`taxpayer_type`),
  KEY `idx_entity_company_taxno` (`company_id`,`tax_no`),
  KEY `idx_entity_company_status` (`company_id`,`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='集团下属经营主体/公司档案表';
DROP TABLE IF EXISTS `monthly_statement`;
CREATE TABLE `monthly_statement` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '对账单ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `statement_no` varchar(32) NOT NULL COMMENT '对账单号',
  `customer_id` bigint unsigned NOT NULL COMMENT '客户ID',
  `period` varchar(7) NOT NULL COMMENT '账期 YYYY-MM',
  `order_count` int NOT NULL DEFAULT '0' COMMENT '订单数量',
  `total_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '账期订单总额',
  `refund_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '账期退款总额',
  `receivable_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '应收金额',
  `paid_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '已收金额',
  `unpaid_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '未收金额',
  `due_date` date NOT NULL COMMENT '到期还款日',
  `status` varchar(20) NOT NULL DEFAULT 'DRAFT' COMMENT '状态：DRAFT/CONFIRMED/PARTIAL/SETTLED',
  `remark` varchar(500) DEFAULT '' COMMENT '备注',
  `confirmed_at` datetime DEFAULT NULL COMMENT '确认时间',
  `settled_at` datetime DEFAULT NULL COMMENT '结清时间',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_ms_company_no` (`company_id`,`statement_no`,`deleted_at`),
  KEY `idx_ms_customer_id` (`customer_id`),
  KEY `idx_ms_company_customer_period` (`company_id`,`customer_id`,`period`),
  KEY `idx_ms_company_status_due` (`company_id`,`status`,`due_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='月结对账单主表';
DROP TABLE IF EXISTS `order_info`;
CREATE TABLE `order_info` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '订单ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '来源店铺ID',
  `order_channel` varchar(20) DEFAULT 'OFFLINE' COMMENT '订单渠道：ONLINE线上 / OFFLINE线下',
  `platform_order_no` varchar(64) DEFAULT '' COMMENT '第三方平台订单号',
  `order_no` varchar(64) NOT NULL COMMENT '订单号（线上=平台单号，线下=系统自动生成）',
  `order_type` varchar(20) DEFAULT 'NORMAL' COMMENT '订单类型 NORMAL正常/BRUSH刷单',
  `customer_id` bigint unsigned DEFAULT NULL COMMENT '客户ID',
  `employee_id` bigint unsigned DEFAULT NULL COMMENT '销售员/业务员ID',
  `consignee` varchar(50) DEFAULT '' COMMENT '收货人',
  `consignee_phone` varchar(20) DEFAULT '' COMMENT '收货电话',
  `consignee_address` varchar(255) DEFAULT '' COMMENT '收货地址',
  `pay_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '实付金额',
  `order_status` varchar(20) DEFAULT 'PAID' COMMENT '订单状态 PAID已付款/PARTIAL_DELIVERED部分发货/DELIVERED已发货/FINISHED已完结/CANCELLED已取消',
  `pay_status` tinyint unsigned DEFAULT '1' COMMENT '支付状态 0未付 1已付',
  `settlement_type` varchar(20) NOT NULL DEFAULT 'PREPAID' COMMENT '结算方式：PREPAID现结/MONTHLY月结',
  `due_date` date DEFAULT NULL COMMENT '月结应收截止日',
  `statement_id` bigint unsigned DEFAULT NULL COMMENT '归属月结对账单ID',
  `is_exclude_stat` tinyint unsigned DEFAULT '0' COMMENT '是否排除统计 0否 1是（刷单）',
  `remark` varchar(500) DEFAULT '' COMMENT '订单备注',
  `pay_time` datetime DEFAULT NULL COMMENT '付款时间',
  `delivery_time` datetime DEFAULT NULL COMMENT '发货时间',
  `finish_time` datetime DEFAULT NULL COMMENT '完结时间',
  `cancel_time` datetime DEFAULT NULL COMMENT '取消时间',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '下单时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  `shipping_cost` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '发货物流总成本（汇总自delivery_note）',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_order_company_no` (`company_id`,`order_no`,`deleted_at`),
  KEY `idx_order_company_shop_status` (`company_id`,`shop_id`,`order_status`),
  KEY `idx_order_company_platformno` (`company_id`,`platform_order_no`),
  KEY `idx_order_company_customer` (`company_id`,`customer_id`),
  KEY `idx_order_company_ctime` (`company_id`,`created_at`),
  KEY `idx_order_company_employee` (`company_id`,`employee_id`),
  KEY `idx_order_statement_id` (`statement_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='销售订单主表';
DROP TABLE IF EXISTS `order_item`;
CREATE TABLE `order_item` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '明细ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `order_id` bigint unsigned NOT NULL COMMENT '订单ID',
  `sku_id` bigint unsigned NOT NULL COMMENT 'SKU ID',
  `quantity` decimal(14,4) NOT NULL COMMENT '购买数量',
  `unit` varchar(20) DEFAULT '' COMMENT '数量单位（如 g/kg/ml/L，可自由填写）',
  `unit_price` decimal(14,4) NOT NULL COMMENT '成交单价',
  `cost_price_snapshot` decimal(14,4) NOT NULL DEFAULT '0.0000' COMMENT '下单时成本价快照（固化留存，不随后续采购/报价变动）',
  `cost_source` varchar(20) NOT NULL DEFAULT '' COMMENT '成本快照来源：BATCH库存批次 / QUOTE供应商报价 / PURCHASE历史采购 / MANUAL手工',
  `total_price` decimal(14,2) NOT NULL COMMENT '明细总价',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_oi_company_order` (`company_id`,`order_id`),
  KEY `idx_oi_company_sku` (`company_id`,`sku_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='销售订单明细表';
DROP TABLE IF EXISTS `order_item_batch`;
CREATE TABLE `order_item_batch` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '出库关联ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '归属店铺ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '出库仓库ID（代发为0）',
  `order_item_id` bigint unsigned NOT NULL COMMENT '订单明细ID',
  `delivery_item_id` bigint unsigned DEFAULT NULL COMMENT '关联发货单明细ID',
  `batch_id` bigint unsigned DEFAULT NULL COMMENT '出库批次ID（自仓发货必填，供应商代发为NULL）',
  `quantity` decimal(14,4) NOT NULL COMMENT '该批次出库数量',
  `cost_price` decimal(14,4) DEFAULT '0.0000' COMMENT '出库成本单价',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '出库时间',
  PRIMARY KEY (`id`),
  KEY `idx_oib_company_item` (`company_id`,`order_item_id`),
  KEY `idx_oib_company_batch` (`company_id`,`batch_id`),
  KEY `idx_oib_company_delivery_item` (`company_id`,`delivery_item_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='订单出库批次关联表';
DROP TABLE IF EXISTS `order_payment`;
CREATE TABLE `order_payment` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '支付记录ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `pay_no` varchar(32) NOT NULL COMMENT '支付流水号',
  `order_id` bigint unsigned NOT NULL COMMENT '关联订单ID',
  `pay_amount` decimal(14,2) NOT NULL COMMENT '支付金额',
  `pay_method` varchar(20) DEFAULT '' COMMENT '支付方式',
  `pay_time` datetime DEFAULT NULL COMMENT '支付时间',
  `status` tinyint unsigned DEFAULT '0' COMMENT '0待支付 1支付成功 2支付失败',
  `third_party_no` varchar(64) DEFAULT '' COMMENT '第三方支付流水号',
  `remark` varchar(255) DEFAULT '' COMMENT '备注',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_pay_company_no` (`company_id`,`pay_no`),
  KEY `idx_pay_company_order` (`company_id`,`order_id`),
  KEY `idx_pay_company_third` (`company_id`,`third_party_no`),
  KEY `idx_pay_company_time` (`company_id`,`pay_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='订单支付流水表（永久留存）';
DROP TABLE IF EXISTS `product`;
CREATE TABLE `product` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '商品SPU ID',
  `company_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '归属租户ID，0=全局共享商品',
  `product_name` varchar(255) NOT NULL COMMENT '商品名称',
  `product_alias` varchar(255) DEFAULT '' COMMENT '产品别名',
  `source` varchar(255) DEFAULT '' COMMENT '原料来源',
  `mesh_size` varchar(32) NOT NULL DEFAULT '' COMMENT '目数（非粉体可留空）',
  `cas_no` varchar(64) DEFAULT '' COMMENT 'CAS号',
  `category` varchar(100) DEFAULT '' COMMENT '一级商品分类',
  `subcategory` varchar(64) DEFAULT '' COMMENT '二级商品分类',
  `grade` varchar(32) DEFAULT '' COMMENT '等级/级别',
  `test_method` varchar(32) DEFAULT '' COMMENT '检测方法',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1上架 0下架',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_product_company_status` (`company_id`,`status`),
  KEY `idx_product_company_cas` (`company_id`,`cas_no`),
  KEY `idx_product_company_cat` (`company_id`,`category`,`subcategory`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='商品SPU主表';
DROP TABLE IF EXISTS `product_sku`;
CREATE TABLE `product_sku` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT 'SKU ID',
  `company_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '归属租户ID，0=全局共享SKU',
  `product_id` bigint unsigned NOT NULL COMMENT '关联SPU ID',
  `package_size` varchar(50) NOT NULL COMMENT '包装规格',
  `sku_code` varchar(100) NOT NULL COMMENT 'SKU编码',
  `cas_no` varchar(64) DEFAULT '' COMMENT 'CAS号',
  `mesh_size` varchar(32) DEFAULT '' COMMENT '目数',
  `base_unit` varchar(20) NOT NULL DEFAULT 'kg' COMMENT '基础计量单位 kg/g/L/mL',
  `aux_unit` varchar(20) DEFAULT '' COMMENT '包装辅助单位 桶/瓶/袋',
  `unit_conversion` decimal(14,4) NOT NULL DEFAULT '1.0000' COMMENT '辅助单位换算为基础单位的系数',
  `product_color` varchar(60) DEFAULT '' COMMENT '产品颜色',
  `extraction_method` varchar(64) DEFAULT '' COMMENT '提取工艺',
  `grade` varchar(32) DEFAULT '' COMMENT '等级/级别',
  `test_method` varchar(32) DEFAULT '' COMMENT '检测方法',
  `purity` decimal(5,2) DEFAULT NULL COMMENT '产品纯度百分比',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1启用 0停用',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_sku_company_code` (`company_id`,`sku_code`,`deleted_at`),
  KEY `idx_sku_company_product` (`company_id`,`product_id`),
  KEY `idx_sku_company_cas` (`company_id`,`cas_no`),
  CONSTRAINT `chk_sku_purity` CHECK (((`purity` is null) or ((`purity` >= 0) and (`purity` <= 100))))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='商品SKU规格表';
DROP TABLE IF EXISTS `purchase_order`;
CREATE TABLE `purchase_order` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '采购单ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `purchase_no` varchar(32) NOT NULL COMMENT '采购单号',
  `supplier_id` bigint unsigned NOT NULL COMMENT '供应商ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '目标入库仓库ID',
  `employee_id` bigint unsigned DEFAULT NULL COMMENT '采购经办人ID',
  `purchaser_name` varchar(64) DEFAULT '' COMMENT '采购人姓名（当前登录用户）',
  `total_amount` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '采购总金额',
  `shipping_fee` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '供应商垫付运费',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1待入库 2部分入库 3全部入库 4已取消',
  `expect_arrive_date` date DEFAULT NULL COMMENT '预计到货日期',
  `remark` varchar(500) DEFAULT '' COMMENT '采购备注',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_po_company_purchaseno` (`company_id`,`purchase_no`,`deleted_at`),
  KEY `idx_po_company_supplier` (`company_id`,`supplier_id`),
  KEY `idx_po_company_employee` (`company_id`,`employee_id`),
  KEY `idx_po_company_status_ctime` (`company_id`,`status`,`created_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='采购订单主表';
DROP TABLE IF EXISTS `purchase_order_item`;
CREATE TABLE `purchase_order_item` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '采购明细ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `purchase_id` bigint unsigned NOT NULL COMMENT '采购单ID',
  `sku_id` bigint unsigned NOT NULL COMMENT '采购SKU ID',
  `quote_id` bigint unsigned DEFAULT NULL COMMENT '关联供应商报价ID',
  `quantity` decimal(14,4) NOT NULL COMMENT '采购数量',
  `unit_price` decimal(14,4) NOT NULL COMMENT '采购单价',
  `total_price` decimal(14,2) NOT NULL COMMENT '明细总价',
  `inbound_qty` decimal(14,4) DEFAULT '0.0000' COMMENT '已入库数量',
  `remark` varchar(255) DEFAULT '' COMMENT '明细备注',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_poi_company_po` (`company_id`,`purchase_id`),
  KEY `idx_poi_company_sku` (`company_id`,`sku_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='采购订单明细表';
DROP TABLE IF EXISTS `refund`;
CREATE TABLE `refund` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '退款ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `refund_no` varchar(32) NOT NULL COMMENT '退款单号',
  `order_id` bigint unsigned NOT NULL COMMENT '关联订单ID',
  `return_id` bigint unsigned DEFAULT NULL COMMENT '关联退货单ID',
  `refund_amount` decimal(14,2) NOT NULL COMMENT '退款金额',
  `refund_method` varchar(20) DEFAULT '' COMMENT '退款方式',
  `refund_time` datetime DEFAULT NULL COMMENT '退款完成时间',
  `status` varchar(20) DEFAULT 'PROCESSING' COMMENT '状态 PROCESSING处理中/SUCCESS成功/FAIL失败',
  `third_party_no` varchar(64) NOT NULL DEFAULT '' COMMENT '第三方退款流水号',
  `remark` varchar(255) DEFAULT '' COMMENT '备注',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_refund_company_no` (`company_id`,`refund_no`),
  KEY `idx_refund_company_order` (`company_id`,`order_id`),
  KEY `idx_refund_company_return` (`company_id`,`return_id`),
  KEY `idx_refund_company_time` (`company_id`,`refund_time`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='退款流水表（永久留存）';
DROP TABLE IF EXISTS `sales_return_item`;
CREATE TABLE `sales_return_item` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '退货明细ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '入库仓库ID',
  `return_id` bigint unsigned NOT NULL COMMENT '退货单ID',
  `order_item_id` bigint unsigned NOT NULL COMMENT '原订单明细ID',
  `batch_id` bigint unsigned DEFAULT NULL COMMENT '原出库批次ID（退货退款场景必填，仅退款场景为NULL）',
  `return_qty` decimal(14,4) NOT NULL COMMENT '退货数量',
  `actual_qty` decimal(14,4) DEFAULT '0.0000' COMMENT '实际入库数量',
  `return_type` tinyint unsigned DEFAULT '1' COMMENT '1退货退款 2仅退款',
  `quality_status` tinyint unsigned NOT NULL DEFAULT '1' COMMENT '质检结果 1良品回库 2次品隔离 3报损销毁',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_sri_company_warehouse_return` (`company_id`,`warehouse_id`,`return_id`),
  KEY `idx_sri_company_item` (`company_id`,`order_item_id`),
  KEY `idx_sri_company_return` (`company_id`,`return_id`),
  KEY `idx_sri_company_batch` (`company_id`,`batch_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='退货商品明细表';
DROP TABLE IF EXISTS `sales_return_note`;
CREATE TABLE `sales_return_note` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '退货单ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '退货入库仓库ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '归属店铺ID',
  `return_no` varchar(32) NOT NULL COMMENT '退货单号',
  `order_id` bigint unsigned NOT NULL COMMENT '原订单ID',
  `customer_id` bigint unsigned NOT NULL COMMENT '客户ID',
  `status` varchar(20) DEFAULT 'APPLY' COMMENT '状态 APPLY申请中/RECEIVED已签收/STORED已入库/REFUNDED已退款/REJECTED已拒绝',
  `logistics_company` varchar(50) NOT NULL DEFAULT '' COMMENT '退货物流公司',
  `tracking_no` varchar(64) NOT NULL DEFAULT '' COMMENT '退货快递单号',
  `return_reason` varchar(255) DEFAULT '' COMMENT '退货原因',
  `remark` varchar(500) DEFAULT '' COMMENT '备注',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '申请时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_srn_company_no` (`company_id`,`return_no`,`deleted_at`),
  KEY `idx_return_company_order` (`company_id`,`order_id`),
  KEY `idx_return_company_warehouse_status` (`company_id`,`warehouse_id`,`status`),
  KEY `idx_return_company_customer` (`company_id`,`customer_id`),
  KEY `idx_return_company_shop_status` (`company_id`,`shop_id`,`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='销售退货入库单';
DROP TABLE IF EXISTS `sample_item`;
CREATE TABLE `sample_item` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '打样明细ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '归属店铺ID',
  `sample_order_id` bigint unsigned NOT NULL COMMENT '打样单ID',
  `sku_id` bigint unsigned NOT NULL COMMENT '样品SKU ID',
  `batch_id` bigint unsigned DEFAULT NULL COMMENT '样品出库批次ID',
  `quantity` decimal(14,4) NOT NULL COMMENT '样品数量',
  `unit` varchar(20) DEFAULT '' COMMENT '样品单位（如 g/ml/kg/L，可自由填写）',
  `sample_fee` decimal(14,2) NOT NULL DEFAULT '0.00' COMMENT '单品样品费(元，最小为0)',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  PRIMARY KEY (`id`),
  KEY `idx_si_company_order` (`company_id`,`sample_order_id`),
  KEY `idx_si_company_sku` (`company_id`,`sku_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='打样单明细表';
DROP TABLE IF EXISTS `sample_order`;
CREATE TABLE `sample_order` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '打样单ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `warehouse_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '出库仓库ID',
  `shop_id` bigint unsigned NOT NULL COMMENT '来源店铺ID',
  `sample_no` varchar(32) NOT NULL COMMENT '打样单号',
  `customer_id` bigint unsigned NOT NULL COMMENT '客户ID',
  `employee_id` bigint unsigned DEFAULT NULL COMMENT '跟进业务员ID',
  `consignee` varchar(50) NOT NULL DEFAULT '' COMMENT '收货人',
  `consignee_phone` varchar(32) NOT NULL DEFAULT '' COMMENT '收货电话',
  `consignee_address` varchar(255) NOT NULL DEFAULT '' COMMENT '收货地址',
  `status` varchar(20) DEFAULT 'INIT' COMMENT '状态 INIT待处理/PROCESSING制作中/SHIPPED已寄出/FINISHED已完成/CANCELLED已取消',
  `sample_fee` decimal(14,2) DEFAULT '0.00' COMMENT '样品费',
  `shipping_fee` decimal(14,2) DEFAULT '0.00' COMMENT '运费',
  `logistics_company` varchar(50) NOT NULL DEFAULT '' COMMENT '物流公司',
  `tracking_no` varchar(64) DEFAULT '' COMMENT '快递单号',
  `remark` varchar(500) DEFAULT '' COMMENT '备注',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '申请时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_so_company_no` (`company_id`,`sample_no`,`deleted_at`),
  KEY `idx_sample_company_customer` (`company_id`,`customer_id`),
  KEY `idx_sample_company_warehouse` (`company_id`,`warehouse_id`),
  KEY `idx_sample_company_shop_status` (`company_id`,`shop_id`,`status`),
  KEY `idx_sample_company_tracking` (`company_id`,`tracking_no`),
  KEY `idx_sample_company_employee` (`company_id`,`employee_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='客户打样申请表';
DROP TABLE IF EXISTS `shop`;
CREATE TABLE `shop` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '店铺ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `entity_id` bigint unsigned DEFAULT NULL COMMENT '归属经营主体/公司ID',
  `shop_name` varchar(100) NOT NULL COMMENT '店铺名称',
  `platform` varchar(50) NOT NULL COMMENT '平台：1688/TMALL/DOUYIN/OFFLINE',
  `shop_url` varchar(255) DEFAULT '' COMMENT '店铺主页链接',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1营业 0关闭',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_shop_company` (`company_id`),
  KEY `idx_shop_company_entity` (`company_id`,`entity_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='销售店铺渠道表';
DROP TABLE IF EXISTS `supplier`;
CREATE TABLE `supplier` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '供应商ID',
  `company_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '归属租户ID，0=全局共享供应商',
  `supplier_code` varchar(64) NOT NULL DEFAULT '' COMMENT '供应商编码',
  `supplier_name` varchar(255) NOT NULL COMMENT '供应商全称',
  `contact_person` varchar(50) DEFAULT '' COMMENT '对接联系人',
  `contact_phone` varchar(20) DEFAULT '' COMMENT '联系电话',
  `address` varchar(255) DEFAULT '' COMMENT '供应商地址',
  `bank_name` varchar(100) DEFAULT '' COMMENT '开户银行',
  `bank_account` varchar(50) DEFAULT '' COMMENT '银行对公账号',
  `bank_cnaps` varchar(20) DEFAULT '' COMMENT '联行号(CNAPS)',
  `credit_code` varchar(50) DEFAULT '' COMMENT '统一社会信用代码',
  `taxpayer_type` varchar(20) DEFAULT 'GENERAL' COMMENT '纳税人资质：GENERAL一般纳税人 / SMALL_SCALE小规模纳税人',
  `registered_capital` varchar(100) DEFAULT '' COMMENT '注册资本',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1正常 0停用',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  KEY `idx_supplier_company_code` (`company_id`,`supplier_code`),
  KEY `idx_supplier_company_taxno` (`company_id`,`credit_code`),
  KEY `idx_supplier_company_status` (`company_id`,`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='供应商信息表';
DROP TABLE IF EXISTS `supplier_quote`;
CREATE TABLE `supplier_quote` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '报价ID',
  `company_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '归属租户ID，0=全局通用报价',
  `quote_no` varchar(32) NOT NULL COMMENT '报价单号',
  `supplier_id` bigint unsigned NOT NULL COMMENT '供应商ID',
  `sku_id` bigint unsigned NOT NULL COMMENT '报价SKU ID',
  `quote_price` decimal(14,4) NOT NULL COMMENT '报价单价（对应SKU基础单位）',
  `is_tax_included` tinyint unsigned DEFAULT '1' COMMENT '1含税价 0不含税价',
  `min_order_qty` decimal(14,4) DEFAULT '1.0000' COMMENT '最小起订量',
  `quote_date` date NOT NULL COMMENT '报价日期',
  `valid_start_date` date NOT NULL COMMENT '有效期开始日期',
  `valid_end_date` date DEFAULT NULL COMMENT '有效期结束日期，NULL=长期有效',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1有效 0人工作废',
  `remark` varchar(500) DEFAULT '' COMMENT '报价备注（账期/运费/包装等）',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_quote_company_no` (`company_id`,`quote_no`,`deleted_at`),
  KEY `idx_quote_company_supplier_sku` (`company_id`,`supplier_id`,`sku_id`),
  KEY `idx_quote_company_sku_valid` (`company_id`,`sku_id`,`status`,`valid_start_date`,`valid_end_date`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='供应商SKU报价台账';
DROP TABLE IF EXISTS `sys_dict`;
CREATE TABLE `sys_dict` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '字典ID',
  `company_id` bigint unsigned NOT NULL DEFAULT '0' COMMENT '归属租户ID，0=全局通用字典',
  `dict_type` varchar(50) NOT NULL COMMENT '字典类型',
  `dict_code` varchar(50) NOT NULL COMMENT '字典编码',
  `dict_label` varchar(100) NOT NULL COMMENT '字典显示名称',
  `dict_value` varchar(255) DEFAULT '' COMMENT '字典扩展值',
  `sort` int DEFAULT '0' COMMENT '排序号',
  `status` tinyint unsigned DEFAULT '1' COMMENT '1启用 0停用',
  `remark` varchar(255) DEFAULT '' COMMENT '备注',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '创建时间',
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_dict_company_type_code` (`company_id`,`dict_type`,`dict_code`,`deleted_at`),
  KEY `idx_dict_company_type_sort` (`company_id`,`dict_type`,`status`,`sort`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='系统字典表';
DROP TABLE IF EXISTS `warehouse`;
CREATE TABLE `warehouse` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '仓库ID',
  `company_id` bigint unsigned NOT NULL COMMENT '租户/公司ID',
  `warehouse_code` varchar(64) NOT NULL COMMENT '仓库编码，唯一，如 WH01',
  `warehouse_name` varchar(128) NOT NULL COMMENT '仓库名称',
  `address` varchar(255) DEFAULT '' COMMENT '仓库地址',
  `contact` varchar(64) DEFAULT '' COMMENT '联系人',
  `phone` varchar(32) DEFAULT '' COMMENT '联系电话',
  `is_enable` tinyint NOT NULL DEFAULT '1' COMMENT '是否启用 1启用 0停用',
  `remark` varchar(500) DEFAULT '' COMMENT '备注',
  `created_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_company_code` (`company_id`,`warehouse_code`,`deleted_at`),
  KEY `idx_company` (`company_id`,`deleted_at`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='仓库表';

DROP TABLE IF EXISTS `idempotency_record`;
CREATE TABLE `idempotency_record` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL COMMENT '租户/公司ID',
  `biz_type` varchar(32) NOT NULL COMMENT '业务类型 purchase_receive/payment/refund/order',
  `idempotency_key` varchar(64) NOT NULL COMMENT '幂等键',
  `biz_id` varchar(64) DEFAULT '' COMMENT '关联业务主键',
  `response_json` text COMMENT '响应快照',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_idem_company_biz_key` (`company_id`,`biz_type`,`idempotency_key`),
  KEY `ix_idempotency_record_company_id` (`company_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='写接口幂等防重表';

SET FOREIGN_KEY_CHECKS = 1;
