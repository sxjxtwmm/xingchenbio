-- =============================================================================
-- 星尘生物 B2B 增量扩展表脚本（MySQL 8.0 / 9.x）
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

-- 供应商增加供应商编码（必填）
ALTER TABLE `supplier`
  ADD COLUMN `supplier_code` varchar(64) NOT NULL DEFAULT '' COMMENT '供应商编码' AFTER `company_id`,
  ADD KEY `idx_supplier_company_code` (`company_id`,`supplier_code`);

-- 入库单号规则：{入库类型码}{日期8位}-{仓库编码}-{流水号4位}（按日按仓按类型重置）
ALTER TABLE `inventory_batch`
  ADD COLUMN `inbound_no` varchar(64) DEFAULT '' COMMENT '入库单号，如 CG20261202-WK-0001' AFTER `sku_id`,
  ADD COLUMN `inbound_type` varchar(16) DEFAULT 'CG' COMMENT '入库类型码: CG采购/XT调拨/TH退货/SC生产投料回库' AFTER `inbound_no`;

ALTER TABLE `inventory_log`
  ADD COLUMN `inbound_no` varchar(64) DEFAULT '' COMMENT '关联入库单号' AFTER `type`;

CREATE TABLE IF NOT EXISTS `inbound_no_seq` (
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

-- 集团多经营主体/公司档案（1家一般纳税人 + 多家小规模公司）及店铺绑定
CREATE TABLE IF NOT EXISTS `legal_entity` (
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

ALTER TABLE `shop`
  ADD COLUMN `entity_id` bigint unsigned DEFAULT NULL COMMENT '归属经营主体/公司ID' AFTER `company_id`,
  ADD KEY `idx_shop_company_entity` (`company_id`,`entity_id`);

-- 销售订单区分线上/线下渠道（线上订单号直接作为 order_no，线下自动生成）
ALTER TABLE `order_info`
  ADD COLUMN `order_channel` varchar(20) DEFAULT 'OFFLINE' COMMENT '订单渠道：ONLINE线上 / OFFLINE线下' AFTER `shop_id`,
  MODIFY COLUMN `order_no` varchar(64) NOT NULL COMMENT '订单号（线上=平台单号，线下=系统自动生成）';

-- 客户归属店铺、公海池与客户关注商品
ALTER TABLE `customer`
  ADD COLUMN `owner_shop_id` bigint unsigned DEFAULT NULL COMMENT '归属店铺ID（默认建档人归属店铺，公海客户为NULL）' AFTER `level`,
  ADD COLUMN `owner_employee_id` bigint unsigned DEFAULT NULL COMMENT '归属业务员ID（公海客户为NULL）' AFTER `owner_shop_id`,
  ADD COLUMN `is_public_pool` tinyint unsigned NOT NULL DEFAULT 0 COMMENT '是否公海客户：0私有/店铺客户，1公海客户' AFTER `owner_employee_id`,
  ADD COLUMN `interested_products` varchar(1000) DEFAULT '' COMMENT '客户关注的商品列表（JSON数组）' AFTER `is_public_pool`,
  ADD COLUMN `follow_stage` varchar(20) DEFAULT 'LEAD' COMMENT '当前跟进阶段' AFTER `interested_products`,
  ADD COLUMN `last_follow_at` datetime DEFAULT NULL COMMENT '最近跟进时间' AFTER `follow_stage`,
  ADD COLUMN `next_follow_at` datetime DEFAULT NULL COMMENT '下次计划跟进时间' AFTER `last_follow_at`,
  ADD KEY `idx_customer_company_pool_shop` (`company_id`,`is_public_pool`,`owner_shop_id`);

CREATE TABLE IF NOT EXISTS `customer_follow_up` (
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

-- 销售订单明细与打样单明细增加自由填写数量单位（如 g / ml / kg / L）
ALTER TABLE `order_item`
  ADD COLUMN `unit` varchar(20) DEFAULT '' COMMENT '数量单位（如 g/kg/ml/L，可自由填写）' AFTER `quantity`;

ALTER TABLE `sample_item`
  ADD COLUMN `unit` varchar(20) DEFAULT '' COMMENT '样品单位（如 g/ml/kg/L，可自由填写）' AFTER `quantity`;

-- 发货明细支持仓库自由指定实发SKU/规格/单位及多对1关联订单品
ALTER TABLE `delivery_item`
  ADD COLUMN `sku_id` bigint unsigned DEFAULT NULL COMMENT '仓库实发SKU ID（空则默认同订单明细SKU）' AFTER `order_item_id`,
  ADD COLUMN `unit` varchar(20) DEFAULT '' COMMENT '仓库实发单位（如 g/kg/ml/L/袋/瓶）' AFTER `quantity`,
  ADD COLUMN `order_fulfill_qty` decimal(14,4) DEFAULT NULL COMMENT '折算抵扣订单明细数量（空则默认等于quantity）' AFTER `unit`;



