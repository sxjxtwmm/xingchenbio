-- 0011 复合索引补齐（MySQL 增量库；全新库请直接使用 00_schema_xing_chen_bio.sql）
-- 如索引已存在请跳过对应行（MySQL 8 不支持 CREATE INDEX IF NOT EXISTS）。
CREATE INDEX idx_oi_line_type_deleted ON order_item (line_type, deleted_at);
CREATE INDEX idx_refund_order_status ON refund (order_id, status);
CREATE INDEX idx_refund_status_time ON refund (status, refund_time);
CREATE INDEX idx_op_order_status ON order_payment (order_id, status);
CREATE INDEX idx_order_settle_stmt_created ON order_info (settlement_type, statement_id, created_at);
CREATE INDEX idx_srd_oi_quality ON sales_return_disposition (order_item_id, quality_status);
