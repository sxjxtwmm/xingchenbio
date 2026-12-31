/**
 * TypeScript domain models aligned 1:1 with xing_chen_bio MySQL schema & /api/v1 responses.
 */

export interface ApiResponse<T = unknown> {
  code: number;
  message: string;
  data: T;
  trace_id?: string | null;
  details?: unknown;
}

export interface PaginationMeta {
  total: number;
  page: number;
  page_size: number;
  total_pages: number;
}

export interface PaginatedData<T> {
  items: T[];
  pagination: PaginationMeta;
}

// --- Auth & RBAC ---

export interface CurrentUser {
  id?: number;
  user_id?: number;
  username: string;
  employee_id: number | null;
  roles: string[];
  permissions: string[];
  data_scope: "SELF" | "SHOP" | "COMPANY";
  shop_ids: number[];
  is_super_admin: boolean;
}

export interface LoginResponse {
  access_token: string;
  refresh_token: string;
  user: CurrentUser;
}

export interface UserAccount {
  id: number;
  username: string;
  employee_id: number | null;
  is_super_admin: number;
  data_scope: string;
  status: number;
  failed_login_count?: number;
  locked_until?: string | null;
  is_locked?: boolean;
  last_login_at: string | null;
  created_at: string | null;
  role_ids?: number[];
}

export interface Role {
  id: number;
  role_code: string;
  role_name: string;
  data_scope: string;
  remark: string;
  permission_ids?: number[];
}

export interface Permission {
  id: number;
  perm_code: string;
  perm_name: string;
  resource: string;
  action: string;
}

export interface AuditLog {
  id: number;
  operator_id: number | null;
  operator_name?: string;
  operator_username?: string;
  module: string;
  action: string;
  biz_id: string;
  trace_id: string;
  detail_json: string | null;
  created_at: string | null;
}

// --- Organization ---

export interface LegalEntity {
  id: number;
  entity_code: string;
  entity_name: string;
  short_name: string;
  taxpayer_type: TaxpayerType;
  tax_no: string;
  legal_person: string;
  bank_name: string;
  bank_account: string;
  bank_cnaps: string;
  contact_person: string;
  contact_phone: string;
  address: string;
  remark: string;
  status: number;
  shop_count?: number;
}

export interface Shop {
  id: number;
  entity_id?: number | null;
  entity_name?: string;
  entity_short_name?: string;
  taxpayer_type?: TaxpayerType | string;
  tax_no?: string;
  shop_name: string;
  platform: "1688" | "TMALL" | "DOUYIN" | "OFFLINE";
  shop_url: string;
  status: number;
}

export interface Warehouse {
  id: number;
  warehouse_code: string;
  warehouse_name: string;
  address: string;
  contact: string;
  phone: string;
  is_enable: number;
  remark: string;
}

export interface Employee {
  id: number;
  name: string;
  gender?: "男" | "女" | "";
  id_card?: string;
  phone: string;
  address?: string;
  status: number;
}

export interface EmployeeShopCharge {
  id: number;
  employee_id: number;
  shop_id: number;
  start_date: string;
  end_date: string | null;
  is_valid: number;
}

export interface SysDict {
  id: number;
  dict_type: string;
  dict_code: string;
  dict_label: string;
  dict_value: string;
  sort: number;
  status: number;
  remark: string;
}

// --- Partners ---

export interface CompanyContact {
  id: number;
  rel_type: "CUSTOMER" | "SUPPLIER";
  rel_id: number;
  contact_name: string;
  contact_phone: string;
  position: string;
  is_default: number;
  remark: string;
}

export interface Customer {
  id: number;
  customer_type: number; // 1工厂 2个人 3公海客户
  customer_name: string;
  license_name: string;
  credit_code: string;
  contact_person: string;
  phone: string;
  level: "NORMAL" | "VIP" | "SVIP";
  owner_shop_id?: number | null;
  owner_shop_name?: string;
  owner_employee_id?: number | null;
  owner_employee_name?: string;
  is_public_pool?: number;
  interested_products?: string[];
  follow_stage?: CustomerFollowStage;
  expected_amount?: string | null;
  lost_reason?: string;
  last_follow_at?: string | null;
  next_follow_at?: string | null;
  is_follow_overdue?: boolean;
  follow_overdue_days?: number;
  stale_days?: number;
  is_stale?: boolean;
  is_pool_risk?: boolean;
  urgency?: "OVERDUE" | "DUE_TODAY" | "POOL_RISK" | "STALE" | "NO_FOLLOW";
  latest_next_plan?: string;
  latest_follow_content?: string;
  settlement_type?: "PREPAID" | "MONTHLY";
  monthly_due_day?: number;
  credit_limit?: string;
  unpaid_amount?: string;
  available_credit?: string | null;
  overdue_amount?: string;
  overdue_count?: number;
  has_overdue?: boolean;
  is_over_limit?: boolean;
  order_count: number;
  status: number;
  created_at?: string;
  contacts?: CompanyContact[];
  shops?: Array<{ shop_id: number; shop_name: string; platform: string }>;
}

export type FollowUpType = "PHONE" | "WECHAT" | "QUOTE" | "SAMPLE" | "VISIT" | "PAYMENT" | "OTHER";
export type CustomerFollowStage =
  | "LEAD"
  | "CONTACTING"
  | "QUOTED"
  | "SAMPLING"
  | "NEGOTIATING"
  | "WON"
  | "LOST";

export type FollowUpLostReason =
  | "PRICE"
  | "SPEC_MISMATCH"
  | "SAMPLE_FAIL"
  | "COMPETITOR"
  | "BUDGET_DELAY"
  | "NO_RESPONSE"
  | "OTHER";

export interface CustomerFollowUp {
  id: number;
  customer_id: number;
  customer_name?: string;
  customer_is_public_pool?: number;
  shop_id?: number | null;
  shop_name?: string;
  employee_id?: number | null;
  employee_name?: string;
  contact_id?: number | null;
  contact_name?: string;
  contact_position?: string;
  follow_type: FollowUpType;
  stage: CustomerFollowStage;
  expected_amount?: string | null;
  lost_reason?: string;
  content: string;
  next_follow_at?: string | null;
  next_plan?: string;
  manager_comment?: string;
  commented_by?: number | null;
  commented_by_name?: string;
  commented_at?: string | null;
  is_next_overdue?: boolean;
  created_at?: string;
}

export interface CustomerTimelineEvent {
  event_type:
    | "FOLLOW_UP"
    | "SAMPLE"
    | "ORDER"
    | "CONTRACT"
    | "DELIVERY"
    | "RETURN"
    | "PAYMENT"
    | "REFUND"
    | "POOL";
  id: string;
  follow_up_id?: number;
  employee_id?: number | null;
  order_id?: number;
  contract_id?: number;
  contract_no?: string;
  total_amount?: string;
  sample_id?: number;
  delivery_id?: number;
  return_id?: number;
  ref_no?: string;
  timestamp: string;
  operator_name?: string;
  follow_type?: FollowUpType;
  stage?: CustomerFollowStage;
  contact_id?: number | null;
  contact_name?: string;
  contact_position?: string;
  expected_amount?: string | null;
  lost_reason?: string;
  title?: string;
  status?: string;
  content: string;
  next_follow_at?: string | null;
  next_plan?: string;
  manager_comment?: string;
  commented_by_name?: string;
  commented_at?: string | null;
}

export interface CustomerTimelineResponse {
  customer: Customer;
  events: CustomerTimelineEvent[];
}

export interface FollowUpTaskListResponse {
  items: Customer[];
  pagination: {
    page: number;
    page_size: number;
    total: number;
  };
  counts: {
    all: number;
    overdue: number;
    due_today: number;
    stale: number;
    pool_risk: number;
    no_follow: number;
  };
  thresholds: {
    stale_warning_days: number;
    pool_risk_days: number;
  };
}

export interface FollowUpFunnelStageItem {
  stage: CustomerFollowStage;
  customer_count: number;
  reached_count: number;
  expected_amount_total: string;
  share_pct: number;
  conversion_rate_pct: number;
}

export interface FollowUpFunnelResponse {
  summary: {
    total_private_customers: number;
    active_pipeline_count: number;
    active_pipeline_amount: string;
    won_count: number;
    lost_count: number;
    win_rate_pct: number;
    sampling_to_won_rate_pct: number;
  };
  stages: FollowUpFunnelStageItem[];
  lost_reasons: Array<{
    reason: string;
    count: number;
    expected_amount_total: string;
  }>;
}

export interface FollowUpEmployeeStat {
  employee_id: number;
  employee_name: string;
  follow_up_count: number;
  touched_customer_count: number;
  new_customer_count: number;
  quoted_or_sampling_count: number;
  won_count: number;
  release_count: number;
  claim_count: number;
  overdue_customer_count: number;
  last_follow_at?: string | null;
}

export interface FollowUpSummaryResponse {
  can_view_all: boolean;
  start_date: string;
  end_date: string;
  overview: {
    total_follow_ups: number;
    touched_customers: number;
    due_today_count: number;
    overdue_count: number;
    stale_7d_count: number;
    new_customers_count: number;
  };
  employees: FollowUpEmployeeStat[];
}

export interface CustomerCreditSummary {
  customer_id: number;
  customer_name: string;
  settlement_type: "PREPAID" | "MONTHLY";
  monthly_due_day: number;
  credit_limit: string;
  unpaid_amount: string;
  available_credit: string | null;
  overdue_amount: string;
  overdue_count: number;
  has_overdue: boolean;
  is_over_limit: boolean;
}

export interface MonthlyStatementOrderRow {
  order_id: number;
  order_no: string;
  order_date: string;
  order_status: string;
  pay_status: number;
  pay_amount: string;
  refund_amount: string;
  credit_memo_amount?: string;
  receivable_amount: string;
  paid_amount: string;
  unpaid_amount: string;
  remark: string;
}

export interface MonthlyStatement {
  id: number;
  statement_no: string;
  customer_id: number;
  customer_name?: string;
  monthly_due_day?: number;
  credit_limit?: string;
  period: string;
  order_count: number;
  total_amount: string;
  refund_amount: string;
  receivable_amount: string;
  paid_amount: string;
  unpaid_amount: string;
  live_unpaid_amount?: string;
  due_date: string;
  status: "DRAFT" | "CONFIRMED" | "PARTIAL" | "SETTLED";
  is_overdue?: boolean;
  overdue_days?: number;
  remark: string;
  confirmed_at?: string | null;
  settled_at?: string | null;
  created_at?: string;
  orders?: MonthlyStatementOrderRow[];
}

export interface MonthlyStatementListResponse {
  items: MonthlyStatement[];
  summary: {
    total_unpaid: string;
    total_overdue: string;
    open_count: number;
    overdue_count: number;
  };
  pagination: {
    page: number;
    page_size: number;
    total: number;
    total_pages?: number;
  };
}

export interface CrossShopStat {
  customer_id: number;
  customer_name: string;
  shop_count: number;
  shops: Array<{
    shop_id: number;
    shop_name: string;
    platform: string;
    order_count: number;
    gross_amount: string;
    refund_amount: string;
    net_amount: string;
  }>;
}

export type TaxpayerType = "GENERAL" | "SMALL_SCALE";

export interface Supplier {
  id: number;
  supplier_code: string;
  supplier_name: string;
  contact_person: string;
  contact_phone: string;
  address: string;
  bank_name: string;
  bank_account: string;
  bank_cnaps: string;
  credit_code: string;
  taxpayer_type: TaxpayerType | string | null;
  registered_capital: string;
  status: number;
}

export interface SupplierQuote {
  id: number;
  quote_no: string;
  supplier_id: number;
  supplier_name?: string;
  sku_id: number;
  quote_price: string;
  is_tax_included: number;
  min_order_qty: string;
  quote_date: string;
  valid_start_date: string;
  valid_end_date: string | null;
  status: number;
  remark: string;
}

// --- Products ---

export interface Product {
  id: number;
  product_name: string;
  product_alias: string;
  source: string;
  mesh_size: string;
  cas_no: string;
  category: string;
  subcategory: string;
  grade: string;
  test_method: string;
  status: number;
  sku_count?: number;
  sku_preview?: Array<{
    id: number;
    sku_code: string;
    package_size: string;
    cas_no: string;
    grade: string;
    extraction_method: string;
    test_method: string;
    mesh_size: string;
    product_color: string;
  }>;
  skus?: ProductSku[];
}

export interface ProductSku {
  id: number;
  product_id: number;
  package_size: string;
  sku_code: string;
  cas_no: string;
  mesh_size: string;
  base_unit: string;
  aux_unit: string;
  unit_conversion: string;
  product_color: string;
  extraction_method: string;
  grade: string;
  test_method: string;
  purity: string | null;
  status: number;
}

export interface ProductCatalogSummary {
  spu_count: number;
  active_sku_count: number;
  in_stock_sku_count: number;
  missing_cost_sku_count: number;
}

export interface ProductSkuCatalogItem extends Omit<ProductSku, "id" | "status" | "unit_conversion"> {
  id: number | null;
  status: number | null;
  unit_conversion: string | number | null;
  is_placeholder?: boolean;
  product_name: string;
  product_alias: string;
  source?: string;
  category: string;
  product_status: number;
  cost_price?: string;
  cost_source?: "BATCH" | "QUOTE" | "PURCHASE" | "NONE";
  is_tax_included?: boolean;
  available_qty?: string;
}

export interface SkuCostItem {
  sku_id: number;
  sku_code: string;
  product_id: number;
  product_name: string;
  product_alias: string;
  category?: string;
  grade?: string;
  test_method?: string;
  cas_no: string;
  mesh_size?: string;
  product_color?: string;
  extraction_method?: string;
  package_size: string;
  base_unit: string;
  aux_unit?: string;
  unit_conversion?: string;
  purity: string | null;
  cost_price: string;
  cost_source: "BATCH" | "QUOTE" | "PURCHASE" | "NONE";
  is_tax_included?: boolean;
  available_qty: string;
}

// --- Inventory ---

export type InboundType = "CG" | "XT" | "TH" | "SC";

export interface InboundNoPreview {
  inbound_no: string;
  inbound_type: InboundType;
  biz_date: string;
  warehouse_code: string;
  next_seq: number;
}

export interface InventoryBatch {
  id: number;
  warehouse_id: number;
  warehouse_name?: string;
  sku_id: number;
  inbound_no?: string;
  inbound_type?: InboundType | string;
  batch_no: string;
  supplier_id: number | null;
  supplier_name?: string;
  purchase_order_id: number | null;
  purchase_item_id?: number | null;
  tracking_no?: string;
  goods_name?: string;
  spec?: string;
  weight?: string | null;
  production_date: string | null;
  expire_date: string | null;
  purchase_price: string;
  stock_qty: string;
  available_qty: string;
  locked_qty: string;
  days_remaining?: number | null;
  is_expired?: boolean;
  is_quarantined?: boolean;
}

export interface InventoryLog {
  id: number;
  warehouse_id: number;
  batch_id: number | null;
  sku_id: number;
  before_qty: string;
  change_qty: string;
  after_qty: string;
  type: "IN" | "OUT" | "LOCK" | "UNLOCK" | "RETURN";
  inbound_no?: string;
  ref_type: string;
  ref_id: number | null;
  operator_id: number | null;
  remark: string;
  created_at: string;
}

export interface StockSummaryRow {
  sku_id: number;
  stock_qty: string;
  available_qty: string;
  locked_qty: string;
}

// --- Purchase ---

export interface PurchaseOrderItem {
  id: number;
  purchase_id: number;
  sku_id: number;
  sku_code?: string;
  product_name?: string;
  package_size?: string;
  base_unit?: string;
  quote_id: number | null;
  quote_no?: string;
  quantity: string;
  unit_price: string;
  total_price: string;
  inbound_qty: string;
  remark: string;
}

export interface PurchaseOrder {
  id: number;
  purchase_no: string;
  supplier_id: number;
  supplier_name?: string;
  warehouse_id: number;
  warehouse_name?: string;
  employee_id: number | null;
  purchaser_name?: string;
  contract_id?: number | null;
  contract_no?: string | null;
  total_amount: string;
  shipping_fee: string;
  status: number; // 1待入库 2部分入库 3全部入库 4已取消
  expect_arrive_date: string | null;
  remark: string;
  created_at: string;
  item_count?: number;
  received_item_count?: number;
  is_overdue?: boolean;
  overdue_days?: number;
  items?: PurchaseOrderItem[];
  batches?: InventoryBatch[];
}

export interface PurchaseSummary {
  pending_count: number;
  partial_count: number;
  overdue_count: number;
  total_amount: string;
}

export interface PurchaseListResponse extends PaginatedData<PurchaseOrder> {
  summary?: PurchaseSummary;
}

// --- Orders, Fulfillment & Finance ---

export interface OrderItem {
  id: number;
  order_id: number;
  sku_id: number;
  sku_code?: string;
  product_name?: string;
  package_size?: string;
  base_unit?: string;
  aux_unit?: string;
  unit_conversion?: string;
  quantity: string;
  unit?: string;
  shipped_qty?: string;
  refund_only_qty?: string;
  remaining_qty?: string;
  unit_price: string;
  cost_price_snapshot: string;
  cost_source: string;
  total_price: string;
  unit_markup?: string;
  snapshot_line_profit?: string;
  line_type?: "NORMAL" | "GIFT" | "SAMPLE" | "COMP" | string;
  line_reason?: string | null;
  is_gift_line?: boolean;
}

export type LogisticsTransitState =
  | "UNKNOWN"
  | "PENDING_PICKUP"
  | "IN_TRANSIT"
  | "OUT_FOR_DELIVERY"
  | "SIGNED"
  | "EXCEPTION"
  | "RETURNED";

export interface LogisticsTraceNode {
  time: string;
  context: string;
  location: string;
  status: string;
}

export interface DeliveryLogisticsTrace {
  delivery_id: number;
  delivery_no: string;
  order_id: number;
  order_no: string;
  delivery_status: "PENDING" | "SHIPPED" | "SIGNED" | string;
  logistics_company: string;
  carrier_code: string;
  carrier_name: string;
  tracking_no: string;
  has_tracking: boolean;
  needs_phone_tail: boolean;
  provider: string;
  transit_state: LogisticsTransitState;
  latest_route_context: string;
  latest_route_location: string;
  latest_route_time: string | null;
  signed_at: string | null;
  is_terminal: boolean;
  needs_sign_confirm: boolean;
  subscribe_status: string;
  last_queried_at: string | null;
  last_error: string;
  official_query_url: string;
  cooldown_active: boolean;
  cooldown_remaining_seconds: number;
  traces: LogisticsTraceNode[];
}

export interface OrderTrackingItem {
  delivery_id: number;
  delivery_no: string;
  logistics_company: string;
  tracking_no: string;
  status: string;
  transit_state?: LogisticsTransitState;
  latest_route_context?: string;
  latest_route_time?: string | null;
  is_terminal?: boolean;
  needs_sign_confirm?: boolean;
}

export interface OrderInfo {
  id: number;
  shop_id: number;
  shop_name?: string;
  entity_id?: number | null;
  entity_name?: string;
  taxpayer_type?: TaxpayerType | string;
  order_channel?: "ONLINE" | "OFFLINE";
  platform_order_no: string;
  order_no: string;
  order_type: "NORMAL" | "BRUSH";
  customer_id: number | null;
  customer_name?: string;
  employee_id: number | null;
  employee_name?: string;
  consignee: string;
  consignee_phone: string;
  consignee_address: string;
  pay_amount: string;
  shipping_cost: string;
  order_status: "PAID" | "PARTIAL_DELIVERED" | "DELIVERED" | "FINISHED" | "CANCELLED";
  pay_status: number;
  settlement_type?: "PREPAID" | "MONTHLY";
  due_date?: string | null;
  statement_id?: number | null;
  is_exclude_stat: number;
  remark: string;
  created_at: string;
  delivery_count?: number;
  signed_delivery_count?: number;
  tracking_nos?: string[];
  tracking_items?: OrderTrackingItem[];
  sign_progress?: "UNSIGNED" | "PARTIAL_SIGNED" | "ALL_SIGNED";
  ship_progress?: "UNSHIPPED" | "PARTIAL" | "FULL";
  warehouse_stock_map?: Record<string, Record<string, string>>;
  warehouse_stock_sku_ids?: number[];
  cash_paid_amount?: string;
  cash_refunded_amount?: string;
  credit_memo_amount?: string;
  receivable_amount?: string;
  net_paid_amount?: string;
  unpaid_amount?: string;
  cash_refundable_amount?: string;
  ship_payment_risk_mode?: "off" | "audit" | "block" | string;
  snapshot_cost_total?: string;
  snapshot_profit_est?: string;
  source_order_id?: number | null;
  source_return_id?: number | null;
  contract_id?: number | null;
  contract_no?: string | null;
  pay_time?: string | null;
  delivery_time?: string | null;
  finish_time?: string | null;
  cancel_time?: string | null;
  brush_cost?: BrushOrderCost | null;
  batch_allocations?: Array<Record<string, unknown>>;
  items?: OrderItem[];
  deliveries?: DeliveryNote[];
  payments?: OrderPayment[];
  refunds?: Refund[];
}

export interface DeliveryBatchSlice {
  batch_id: number | null;
  batch_no: string;
  expire_date: string | null;
  quantity: string;
  cost_price: string;
}

export interface DeliveryItemDetail {
  id: number;
  warehouse_id: number;
  shop_id: number;
  delivery_id: number;
  order_item_id: number;
  sku_id?: number;
  sku_code?: string;
  product_name?: string;
  package_size?: string;
  base_unit?: string;
  quantity: string;
  unit?: string;
  order_fulfill_qty?: string | null;
  order_sku_id?: number | null;
  order_sku_code?: string;
  order_product_name?: string;
  order_package_size?: string;
  order_item_quantity?: string | null;
  order_item_unit?: string;
  is_substituted?: boolean;
  line_type?: string;
  line_reason?: string;
  is_gift_line?: boolean;
  remark?: string;
  batches?: DeliveryBatchSlice[];
  batch_nos?: string;
  drop_ship_cost_price?: string | null;
}

export interface ShipPaymentWarning {
  mode: "off" | "audit" | "block" | string;
  settlement_type: "PREPAID" | "MONTHLY" | string;
  unpaid_amount: string;
  can_override: boolean;
  action: "warn" | "override" | "blocked" | string;
}

export interface DeliveryNote {
  id: number;
  warehouse_id: number;
  warehouse_name?: string;
  shop_id: number;
  shop_name?: string;
  delivery_no: string;
  order_id: number;
  order_no?: string;
  customer_id?: number | null;
  customer_name?: string;
  logistics_company: string;
  tracking_no: string;
  shipping_cost: string;
  status: "PENDING" | "SHIPPED" | "SIGNED";
  delivery_type: "SELF" | "DROP_SHIP";
  supplier_id: number | null;
  supplier_name?: string;
  remark: string;
  ship_time: string | null;
  sign_time: string | null;
  batch_seq?: number;
  item_count?: number;
  items_summary?: string;
  items?: DeliveryItemDetail[];
  all_shipped?: boolean;
  payment_warning?: ShipPaymentWarning | string | null;
  order_status?: string;
  ship_progress?: string;
  transit_state?: LogisticsTransitState;
  latest_route_context?: string;
  latest_route_time?: string | null;
  is_terminal?: boolean;
  needs_sign_confirm?: boolean;
  last_queried_at?: string | null;
  trace_error?: string;
}

export interface SalesReturnItem {
  id: number;
  warehouse_id: number;
  return_id: number;
  order_item_id: number;
  batch_id: number | null;
  return_qty: string;
  actual_qty: string;
  return_type: number;
  quality_status: number;
  sku_id?: number | null;
  sku_code?: string;
  product_name?: string;
  package_size?: string;
  unit?: string;
  batch_no?: string;
}

export interface SalesReturnNote {
  id: number;
  warehouse_id: number;
  shop_id: number;
  shop_name?: string;
  return_no: string;
  order_id: number;
  order_no?: string;
  customer_id: number;
  customer_name?: string;
  status: "APPLY" | "RECEIVED" | "STORED" | "REFUNDED" | "REJECTED";
  logistics_company: string;
  tracking_no: string;
  return_reason: string;
  remark: string;
  created_at: string;
  items?: SalesReturnItem[];
  dispositions?: SalesReturnDisposition[];
  /** 列表接口附带：明细全部为“仅退款不退货(REFUND_ONLY)”时为 true */
  is_refund_only?: boolean;
}

export interface SalesReturnDisposition {
  id?: number;
  return_id: number;
  return_item_id: number;
  order_item_id?: number;
  warehouse_id?: number;
  batch_id?: number | null;
  quality_status: 1 | 2 | 3 | 4; // 1良品回库 2次品隔离 3报废 4过期隔离
  order_qty?: string;
  stock_qty?: string;
  target_batch_id?: number | null;
  remark?: string;
  created_at?: string;
}

// --- 采购退供应商 & 供应商索赔 ---

export type PurchaseReturnStatus =
  | "PENDING_APPROVAL"
  | "APPROVED"
  | "REJECTED"
  | "SHIPPED"
  | "RECEIVED"
  | "CLOSED"
  | "CANCELLED";

export interface PurchaseReturnItem {
  id?: number;
  return_id?: number;
  purchase_item_id?: number | null;
  sku_id: number;
  batch_id: number;
  quantity: string;
  stock_qty?: string;
  unit?: string;
  unit_cost?: string;
  cost_amount?: string;
  reason?: string;
  sku_code?: string;
  product_name?: string;
  batch_no?: string;
}

export interface PurchaseReturnOrder {
  id: number;
  return_no: string;
  supplier_id: number;
  supplier_name?: string;
  warehouse_id: number;
  warehouse_name?: string;
  purchase_order_id?: number | null;
  purchase_no?: string;
  status: PurchaseReturnStatus;
  return_reason?: string;
  logistics_company?: string;
  tracking_no?: string;
  receive_remark?: string;
  status_remark?: string;
  total_qty?: string;
  total_cost_amount?: string;
  approver_id?: number | null;
  approved_at?: string | null;
  shipper_id?: number | null;
  shipped_at?: string | null;
  receiver_id?: number | null;
  received_at?: string | null;
  closed_at?: string | null;
  cancelled_at?: string | null;
  remark?: string;
  created_at?: string;
  item_count?: number;
  items?: PurchaseReturnItem[];
  claims?: SupplierClaim[];
}

export type SupplierClaimType = "DEDUCT" | "CASH" | "OTHER";
export type SupplierClaimStatus = "OPEN" | "PARTIAL" | "SETTLED" | "CANCELLED";
export type ClaimSettleMethod = "PURCHASE_DEDUCT" | "CASH_RECEIVED" | "CREDIT_OFFSET";

export interface SupplierClaimSettlement {
  id?: number;
  claim_id?: number;
  amount: string;
  method: ClaimSettleMethod | string;
  ref_no?: string;
  remark?: string;
  operator_id?: number | null;
  created_at?: string;
}

export interface SupplierClaim {
  id: number;
  claim_no: string;
  supplier_id: number;
  supplier_name?: string;
  purchase_return_id?: number | null;
  purchase_order_id?: number | null;
  return_no?: string;
  purchase_no?: string;
  claim_type: SupplierClaimType;
  amount: string;
  settled_amount: string;
  outstanding_amount?: string;
  status: SupplierClaimStatus;
  reason?: string;
  remark?: string;
  operator_id?: number | null;
  settled_at?: string | null;
  created_at?: string;
  settlements?: SupplierClaimSettlement[];
}

export interface SampleItem {
  id: number;
  shop_id: number;
  sample_order_id: number;
  sku_id: number;
  sku_code?: string;
  product_name?: string;
  package_size?: string;
  base_unit?: string;
  batch_id: number | null;
  quantity: string;
  unit?: string;
  sample_fee?: string;
}

export interface SampleOrder {
  id: number;
  warehouse_id: number;
  warehouse_name?: string;
  shop_id: number;
  shop_name?: string;
  sample_no: string;
  customer_id: number;
  customer_name?: string;
  employee_id: number | null;
  employee_name?: string;
  consignee: string;
  consignee_phone: string;
  consignee_address: string;
  status: "INIT" | "PROCESSING" | "SHIPPED" | "FINISHED" | "CANCELLED";
  sample_fee: string;
  shipping_fee: string;
  logistics_company: string;
  tracking_no: string;
  remark: string;
  created_at: string;
  item_count?: number;
  items?: SampleItem[];
}

export interface OrderPayment {
  id: number;
  pay_no: string;
  order_id: number;
  order_no?: string;
  customer_id?: number | null;
  customer_name?: string;
  pay_amount: string;
  pay_method: string;
  pay_time: string | null;
  status: number;
  third_party_no: string | null;
  settle_batch_no?: string | null;
  remark: string;
  created_at?: string | null;
}

export type RefundStatus =
  | "PROCESSING"
  | "PENDING"
  | "SUCCESS"
  | "FAIL"
  | "REJECTED";

export type RefundKind =
  | "RETURN_GOODS"
  | "REFUND_ONLY_QTY"
  | "PRICE_DIFF"
  | "COMPENSATION"
  | "BAD_DEBT"
  | "OTHER";

export interface Refund {
  id: number;
  refund_no: string;
  order_id: number;
  order_no?: string;
  customer_id?: number | null;
  customer_name?: string;
  return_id: number | null;
  return_no?: string;
  refund_amount: string;
  refund_method: string;
  refund_time: string | null;
  status: RefundStatus;
  refund_kind?: RefundKind | string;
  third_party_no: string | null;
  remark: string;
  created_at?: string | null;
  reviewed_by?: number | null;
  reviewed_at?: string | null;
  review_remark?: string | null;
}

export interface BrushOrderCost {
  id: number;
  shop_id: number;
  order_id: number;
  order_no?: string;
  customer_id?: number | null;
  customer_name?: string;
  principal_amount: string;
  commission_amount: string;
  shipping_cost: string;
  total_cost: string;
  pay_status: number;
  settled_time: string | null;
  remark: string;
  created_at?: string | null;
}

// --- Reports ---

export interface EntityBreakdownRow {
  entity_id: number | null;
  entity_name: string;
  taxpayer_type: TaxpayerType | string;
  shop_count: number;
  order_count: number;
  gmv: string;
  refund_amount: string;
  net_sales: string;
  cogs: string;
  shipping_cost: string;
  gross_profit: string;
}

export interface DashboardSummary {
  order_count: number;
  gmv: string;
  refund_amount: string;
  net_sales: string;
  cogs: string;
  shipping_cost: string;
  gross_profit: string;
  gross_margin: string;
  brush_cost: string;
  net_profit_est: string;
  active_customers: number;
  repurchase_customers: number;
  repurchase_rate: number;
  total_samples: number;
  converted_samples: number;
  sample_conversion_rate: number;
  sample_fee_income?: string;
  sample_shipping_cost?: string;
  scrap_loss_cost?: string;
  entity_breakdown?: EntityBreakdownRow[];
}

export interface SkuVelocityRow {
  sku_id: number;
  sku_code: string;
  package_size: string;
  base_unit?: string;
  product_name: string;
  order_count: number;
  total_qty: string;
  sales_amount: string;
  cost_amount: string;
  gross_profit: string;
}

export interface SalesPerformanceRow {
  employee_id: number | null;
  employee_name: string | null;
  order_count: number;
  gross_amount: string;
  refund_amount: string;
  net_sales_amount: string;
  cost_amount: string;
  shipping_cost: string;
  gross_profit: string;
}

// --- Contracts (Unified Sales & Purchase) ---

export type ContractDirection = "SALES" | "PURCHASE";

export type ContractType = "SPOT" | "MONTHLY" | "FRAMEWORK";

export type ContractStatus =
  | "DRAFT"
  | "PENDING_REVIEW"
  | "APPROVED"
  | "SENT"
  | "SIGNED"
  | "EXECUTING"
  | "COMPLETED"
  | "VOIDED"
  | "EXPIRED";

export type ContractTaxMode =
  | "TAX_INCLUDED_13"
  | "TAX_INCLUDED_3"
  | "TAX_INCLUDED_1"
  | "TAX_EXCLUDED";

export type ContractSettlementType = "PREPAID" | "MONTHLY" | "DEPOSIT_BALANCE";

export type ContractFreightPayer = "SELLER" | "BUYER" | "COLLECT";

export interface ContractClause {
  title: string;
  body: string;
}

export interface ContractPartySnapshot {
  name: string;
  credit_code: string;
  legal_person: string;
  contact_person: string;
  phone: string;
  address: string;
  bank_name: string;
  bank_account: string;
  bank_cnaps: string;
  taxpayer_type: string;
}

export interface ContractTemplate {
  id: number;
  template_code: string;
  template_name: string;
  direction: ContractDirection;
  contract_type: ContractType;
  title_text: string;
  default_tax_mode: ContractTaxMode;
  clauses: ContractClause[];
  is_default: number;
  status: number;
  created_by: number | null;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface ContractItem {
  id?: number;
  contract_id?: number;
  sort_order: number;
  sku_id: number | null;
  sku_code?: string;
  product_name: string;
  spec_text: string;
  package_size: string;
  unit: string;
  quantity: string;
  unit_price: string;
  line_amount: string;
  quality_standard: string;
  item_remark: string;
}

export interface ContractLinkedOrder {
  id: number;
  order_no: string;
  order_status: OrderInfo["order_status"];
  pay_amount: string;
  pay_status: number;
  settlement_type?: "PREPAID" | "MONTHLY";
  created_at: string;
}

export interface ContractLinkedPurchaseOrder {
  id: number;
  purchase_no: string;
  status: number;
  total_amount: string;
  shipping_fee: string;
  warehouse_id: number;
  expect_arrive_date: string | null;
  created_at: string;
}

export interface ContractSummary {
  id: number;
  contract_no: string;
  direction: ContractDirection;
  contract_type: ContractType;
  title: string;
  template_id: number | null;
  template_name?: string;
  status: ContractStatus;
  customer_id: number | null;
  customer_name?: string;
  supplier_id: number | null;
  supplier_name?: string;
  counterparty_name?: string;
  contact_id: number | null;
  shop_id: number | null;
  shop_name?: string;
  entity_id: number | null;
  entity_name?: string;
  employee_id: number | null;
  employee_name?: string;
  source_order_id: number | null;
  source_purchase_id: number | null;
  sign_date: string | null;
  valid_until: string | null;
  sign_place: string;
  tax_mode: ContractTaxMode;
  tax_rate: string;
  settlement_type: ContractSettlementType;
  deposit_ratio: string | null;
  monthly_due_day: number | null;
  freight_payer: ContractFreightPayer;
  delivery_days: number | null;
  delivery_address: string;
  delivery_contact: string;
  delivery_phone: string;
  total_qty: string;
  total_amount: string;
  total_amount_cn: string;
  clauses_modified: number;
  approval_required_reasons: string;
  submitted_by: number | null;
  submitted_by_name?: string;
  submitted_at: string | null;
  reviewed_by: number | null;
  reviewed_by_name?: string;
  reviewed_at: string | null;
  review_remark: string;
  sent_at: string | null;
  signed_at: string | null;
  signed_file_name: string;
  signed_file_mime: string;
  signed_file_size: number | null;
  has_signed_file: boolean;
  void_reason: string;
  voided_at: string | null;
  completed_at: string | null;
  remark: string;
  created_by: number | null;
  created_by_name?: string;
  created_at: string;
  updated_at?: string;
  executed_amount: string;
  linked_order_count: number;
  execution_rate: string;
}

export interface ContractDetail extends ContractSummary {
  party_a: ContractPartySnapshot;
  party_b: ContractPartySnapshot;
  clauses: ContractClause[];
  items: ContractItem[];
  source_order_no: string;
  source_purchase_no: string;
  orders: ContractLinkedOrder[];
  purchase_orders: ContractLinkedPurchaseOrder[];
  can_edit: boolean;
  can_approve: boolean;
}

export interface ContractListSummary {
  total: number;
  draft: number;
  pending_review: number;
  awaiting_sign: number;
  signed: number;
  executing: number;
  completed: number;
  total_amount: string;
}

export interface ContractListResponse extends PaginatedData<ContractSummary> {
  summary: ContractListSummary;
}
