-- 0005 退货质检拆分处置台账 sales_return_disposition
-- 对应 Alembic revision: 0005_return_disposition (down_revision 0004_revoke_sales_ship)
--
-- 背景：质量退货在收货质检时按数量拆分 良品/次品隔离/报废。
-- 说明：开发账号 xingchen_app 无 CREATE 权限，无法由 `flask db upgrade` 自动建表；
--      请用高权限账号执行本脚本，然后回到应用账号执行：
--          /tmp/xc_venv/bin/flask db stamp 0005_return_disposition
--      （本脚本使用 IF NOT EXISTS + 索引内联，可重复执行。）

CREATE TABLE IF NOT EXISTS sales_return_disposition (
    id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    return_id       BIGINT UNSIGNED NOT NULL,
    return_item_id  BIGINT UNSIGNED NOT NULL,
    order_item_id   BIGINT UNSIGNED NOT NULL,
    warehouse_id    BIGINT UNSIGNED NOT NULL DEFAULT 0,
    batch_id        BIGINT UNSIGNED NULL,
    quality_status  TINYINT UNSIGNED NOT NULL COMMENT '1良品 2次品隔离 3报废 4过期隔离(系统回写)',
    order_qty       DECIMAL(14, 4) NOT NULL COMMENT '退货单单位数量',
    stock_qty       DECIMAL(14, 4) NOT NULL COMMENT '换算后库存基准单位数量',
    target_batch_id BIGINT UNSIGNED NULL COMMENT '良品原批次/隔离批次/报废原批次',
    remark          VARCHAR(255) NULL DEFAULT '',
    operator_id     BIGINT UNSIGNED NULL,
    created_at      DATETIME DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (id),
    KEY idx_srd_return (return_id),
    KEY idx_srd_return_item (return_item_id),
    KEY idx_srd_batch (batch_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci
  COMMENT='退货质检拆分处置台账';
