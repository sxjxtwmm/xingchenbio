-- =============================================================================
-- 星辰生物 B2B 增量扩展表脚本（MySQL 8.0 / 9.x）
-- 在 00_schema_xing_chen_bio.sql 基础 28 张表之上，补充 RBAC 认证权限与审计表
-- 严格遵循主库约定：deleted_at NOT NULL DEFAULT '1970-01-01 00:00:00'
-- =============================================================================

USE `xing_chen_bio`;

CREATE TABLE IF NOT EXISTS `auth_user_account` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '账号ID',
  `company_id` bigint unsigned NOT NULL COMMENT '归属租户ID',
  `username` varchar(64) NOT NULL COMMENT '登录用户名',
  `password_hash` varchar(255) NOT NULL COMMENT '密码哈希',
  `employee_id` bigint unsigned DEFAULT NULL COMMENT '关联员工ID',
  `is_super_admin` tinyint unsigned NOT NULL DEFAULT '0' COMMENT '是否租户超级管理员 0否 1是',
  `data_scope` varchar(20) NOT NULL DEFAULT 'SELF' COMMENT '数据权限 SELF本人/SHOP本店铺/COMPANY全公司',
  `status` tinyint unsigned NOT NULL DEFAULT '1' COMMENT '1正常 0停用',
  `last_login_at` datetime DEFAULT NULL COMMENT '最近登录时间',
  `deleted_at` datetime NOT NULL DEFAULT '1970-01-01 00:00:00' COMMENT '删除时间',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  `updated_at` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_user_company_name` (`company_id`,`username`,`deleted_at`),
  KEY `idx_auth_user_emp` (`company_id`,`employee_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='系统登录账号表';

CREATE TABLE IF NOT EXISTS `auth_role` (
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

CREATE TABLE IF NOT EXISTS `auth_permission` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT COMMENT '权限ID',
  `perm_code` varchar(128) NOT NULL COMMENT '权限编码如 order:write',
  `perm_name` varchar(128) NOT NULL COMMENT '权限名称',
  `resource` varchar(64) NOT NULL COMMENT '资源模块',
  `action` varchar(32) NOT NULL COMMENT '操作类型',
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_perm_code` (`perm_code`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='权限字典表';

CREATE TABLE IF NOT EXISTS `auth_user_role` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL,
  `user_id` bigint unsigned NOT NULL,
  `role_id` bigint unsigned NOT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_user_role` (`company_id`,`user_id`,`role_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='用户角色关联表';

CREATE TABLE IF NOT EXISTS `auth_role_permission` (
  `id` bigint unsigned NOT NULL AUTO_INCREMENT,
  `company_id` bigint unsigned NOT NULL,
  `role_id` bigint unsigned NOT NULL,
  `permission_id` bigint unsigned NOT NULL,
  `created_at` datetime DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_auth_role_perm` (`company_id`,`role_id`,`permission_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci COMMENT='角色权限关联表';

CREATE TABLE IF NOT EXISTS `auth_audit_log` (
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

-- -----------------------------------------------------------------------------
-- 销售看底价自主加价模式：仅在订单明细保留下单瞬间的成本价快照，不维护独立销售价表
-- -----------------------------------------------------------------------------
ALTER TABLE `order_item`
  ADD COLUMN `cost_price_snapshot` decimal(14,4) NOT NULL DEFAULT '0.0000' COMMENT '下单时成本价快照（固化留存，不随后续采购/报价变动）' AFTER `unit_price`,
  ADD COLUMN `cost_source` varchar(20) NOT NULL DEFAULT '' COMMENT '成本快照来源：BATCH库存批次 / QUOTE供应商报价 / PURCHASE历史采购 / MANUAL手工' AFTER `cost_price_snapshot`;

-- 丢弃发票表（开票流程交由外部财税系统管理）
DROP TABLE IF EXISTS `invoice`;

-- 供应商增加纳税人资质（一般纳税人 / 小规模纳税人）
ALTER TABLE `supplier`
  ADD COLUMN `taxpayer_type` varchar(20) DEFAULT 'GENERAL' COMMENT '纳税人资质：GENERAL一般纳税人 / SMALL_SCALE小规模纳税人' AFTER `credit_code`;

-- 采购订单增加采购人姓名（自动取自当前登录用户）
ALTER TABLE `purchase_order`
  ADD COLUMN `purchaser_name` varchar(64) DEFAULT '' COMMENT '采购人姓名（当前登录用户）' AFTER `employee_id`;

-- 员工档案增加性别、身份证号、住址
ALTER TABLE `employee`
  ADD COLUMN `gender` varchar(10) DEFAULT '' COMMENT '性别：男/女' AFTER `name`,
  ADD COLUMN `id_card` varchar(32) DEFAULT '' COMMENT '身份证号' AFTER `gender`,
  ADD COLUMN `address` varchar(255) DEFAULT '' COMMENT '住址' AFTER `phone`;

-- 采购入库批次增加物流单号、货物名称、规格、重量
ALTER TABLE `inventory_batch`
  ADD COLUMN `tracking_no` varchar(64) DEFAULT '' COMMENT '入库物流单号' AFTER `purchase_item_id`,
  ADD COLUMN `goods_name` varchar(255) DEFAULT '' COMMENT '入库货物名称' AFTER `tracking_no`,
  ADD COLUMN `spec` varchar(100) DEFAULT '' COMMENT '入库货物规格' AFTER `goods_name`,
  ADD COLUMN `weight` decimal(14,4) DEFAULT NULL COMMENT '入库货物重量' AFTER `spec`;

-- 发货明细增加分批货物说明/备注
ALTER TABLE `delivery_item`
  ADD COLUMN `remark` varchar(255) DEFAULT '' COMMENT '本批明细货物说明/备注' AFTER `quantity`;


