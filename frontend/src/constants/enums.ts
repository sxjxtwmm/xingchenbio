/**
 * Single source of truth for all ERP business enums, status tag mappings, and audit labels.
 * Aligned 1:1 with backend app/core/constants.py and service audit actions.
 */

import type { LogisticsTransitState } from "@/types/api";

export type TagType = "info" | "warning" | "primary" | "success" | "danger";

export interface TagMeta {
  label: string;
  type: TagType;
}

export const ORDER_STATUS_MAP: Record<string, TagMeta> = {
  PAID: { label: "已付款", type: "primary" },
  PARTIAL_DELIVERED: { label: "部分发货", type: "warning" },
  DELIVERED: { label: "已发货", type: "primary" },
  FINISHED: { label: "已完结", type: "success" },
  CANCELLED: { label: "已取消", type: "info" },
};

export const ORDER_LINE_TYPE_MAP: Record<string, TagMeta> = {
  NORMAL: { label: "正价销售", type: "primary" },
  GIFT: { label: "随单赠品", type: "success" },
  SAMPLE: { label: "随单样品", type: "warning" },
  COMP: { label: "售后补发", type: "danger" },
};

export const COST_SOURCE_LABEL: Record<string, string> = {
  BATCH: "库存批次",
  QUOTE: "供应商报价",
  PURCHASE: "采购单价",
  MANUAL: "手工核定",
  NONE: "暂无参考",
};

export const PURCHASE_STATUS_MAP: Record<number, TagMeta> = {
  1: { label: "待入库", type: "warning" },
  2: { label: "部分入库", type: "primary" },
  3: { label: "全部入库", type: "success" },
  4: { label: "已取消", type: "info" },
};

export const PURCHASE_RETURN_STATUS_MAP: Record<string, TagMeta> = {
  PENDING_APPROVAL: { label: "待审批", type: "warning" },
  APPROVED: { label: "已批准待发", type: "primary" },
  REJECTED: { label: "已驳回", type: "danger" },
  SHIPPED: { label: "退货在途", type: "primary" },
  RECEIVED: { label: "供应商已收", type: "success" },
  CLOSED: { label: "已结案", type: "info" },
  CANCELLED: { label: "已取消", type: "info" },
};

export const SUPPLIER_CLAIM_STATUS_MAP: Record<string, TagMeta> = {
  OPEN: { label: "待核销", type: "warning" },
  PARTIAL: { label: "部分核销", type: "primary" },
  SETTLED: { label: "已核销", type: "success" },
  CANCELLED: { label: "已作废", type: "info" },
};

export const SUPPLIER_CLAIM_TYPE_MAP: Record<string, string> = {
  DEDUCT: "采购货款抵扣",
  CASH: "现金赔付",
  OTHER: "其他赔付",
};

export const CLAIM_SETTLE_METHOD_MAP: Record<string, string> = {
  PURCHASE_DEDUCT: "采购货款抵扣",
  CASH_RECEIVED: "银行/现金收款",
  CREDIT_OFFSET: "应付账款冲抵",
};

export const STATEMENT_STATUS_MAP: Record<string, TagMeta> = {
  DRAFT: { label: "待确认", type: "info" },
  CONFIRMED: { label: "已确认待收", type: "warning" },
  PARTIAL: { label: "部分收款", type: "primary" },
  SETTLED: { label: "已结清", type: "success" },
};

export const LOGISTICS_COMPANY_OPTIONS = [
  "顺丰速运",
  "京东快递",
  "德邦快递",
  "安能物流",
  "中通速运",
  "中通快运",
] as const;

export type LogisticsCompany = (typeof LOGISTICS_COMPANY_OPTIONS)[number];

export const DEFAULT_LOGISTICS_COMPANY: LogisticsCompany = "中通速运";

export const DELIVERY_STATUS_MAP: Record<string, TagMeta> = {
  PENDING: { label: "待发货", type: "warning" },
  SHIPPED: { label: "已发货", type: "primary" },
  SIGNED: { label: "已签收", type: "success" },
};

export const LOGISTICS_TRANSIT_STATE_MAP: Record<LogisticsTransitState, TagMeta> = {
  UNKNOWN: { label: "待查路由", type: "info" },
  PENDING_PICKUP: { label: "已揽收", type: "info" },
  IN_TRANSIT: { label: "运输中", type: "primary" },
  OUT_FOR_DELIVERY: { label: "派送中", type: "warning" },
  SIGNED: { label: "已签收", type: "success" },
  EXCEPTION: { label: "物流异常", type: "danger" },
  RETURNED: { label: "已退回", type: "danger" },
};

export function getLogisticsTransitStateMeta(state?: LogisticsTransitState | string | null): TagMeta {
  if (state && state in LOGISTICS_TRANSIT_STATE_MAP) {
    return LOGISTICS_TRANSIT_STATE_MAP[state as LogisticsTransitState];
  }
  return LOGISTICS_TRANSIT_STATE_MAP.UNKNOWN;
}

export const RETURN_STATUS_MAP: Record<string, TagMeta> = {
  APPLY: { label: "申请中", type: "warning" },
  RECEIVED: { label: "已签收", type: "primary" },
  STORED: { label: "已入库", type: "primary" },
  REFUNDED: { label: "已退款", type: "success" },
  REJECTED: { label: "已拒绝", type: "danger" },
};

export const RETURN_TYPE_MAP: Record<number, { label: string; type: TagType }> = {
  1: { label: "退货退款", type: "primary" },
  2: { label: "仅退款不退货", type: "warning" },
};

export const INBOUND_TYPE_MAP: Record<string, TagMeta> = {
  CG: { label: "CG 采购入库", type: "primary" },
  XT: { label: "XT 调拨入库", type: "info" },
  TH: { label: "TH 退货入库", type: "warning" },
  SC: { label: "SC 生产投料回库", type: "success" },
};

export const SAMPLE_STATUS_MAP: Record<string, TagMeta> = {
  INIT: { label: "待处理", type: "warning" },
  PROCESSING: { label: "制作中", type: "primary" },
  SHIPPED: { label: "已寄出", type: "primary" },
  FINISHED: { label: "已完成", type: "success" },
  CANCELLED: { label: "已取消", type: "info" },
};

export const PAY_METHOD_OPTIONS = [
  { value: "BANK", label: "对公转账 / 银行汇款" },
  { value: "1688", label: "1688 平台收款" },
  { value: "ALIPAY", label: "支付宝" },
  { value: "WECHAT", label: "微信支付" },
  { value: "CASH", label: "现金" },
  { value: "OTHER", label: "其他" },
] as const;

export const REFUND_STATUS_MAP: Record<string, TagMeta> = {
  PROCESSING: { label: "处理中", type: "warning" },
  PENDING: { label: "待审批", type: "warning" },
  SUCCESS: { label: "已退款", type: "success" },
  FAIL: { label: "退款失败", type: "danger" },
  REJECTED: { label: "已驳回", type: "danger" },
};

export const REFUND_KIND_MAP: Record<string, TagMeta> = {
  RETURN_GOODS: { label: "退货退款", type: "success" },
  REFUND_ONLY_QTY: { label: "仅退款", type: "warning" },
  PRICE_DIFF: { label: "差价折让", type: "info" },
  COMPENSATION: { label: "赔偿补偿", type: "danger" },
  BAD_DEBT: { label: "坏账核销", type: "danger" },
  OTHER: { label: "其他", type: "info" },
};

// 登记现金退款时可手工选择的性质（坏账/应收减免请走“应收调整”，不在现金退款内）
export const REFUND_KIND_FORM_OPTIONS = [
  { value: "RETURN_GOODS", label: "退货退款（实物退回）" },
  { value: "REFUND_ONLY_QTY", label: "仅退款（不退货）" },
  { value: "PRICE_DIFF", label: "差价/折让" },
  { value: "COMPENSATION", label: "赔偿/补偿" },
  { value: "OTHER", label: "其他" },
] as const;

// 应收贷项调整（不退现金，只冲未收赊销）可选性质
export const RECEIVABLE_ADJUST_KIND_OPTIONS = [
  { value: "PRICE_DIFF", label: "差价/折让" },
  { value: "COMPENSATION", label: "赔偿/补偿" },
  { value: "BAD_DEBT", label: "坏账核销" },
  { value: "OTHER", label: "其他应收调整" },
] as const;

export const CUSTOMER_LEVEL_MAP: Record<string, TagMeta> = {
  NORMAL: { label: "普通客户", type: "info" },
  VIP: { label: "VIP 客户", type: "warning" },
  SVIP: { label: "SVIP 大客户", type: "danger" },
};

export const FOLLOW_STAGE_MAP: Record<string, TagMeta> = {
  LEAD: { label: "新线索", type: "info" },
  CONTACTING: { label: "需求沟通", type: "primary" },
  QUOTED: { label: "已报价", type: "warning" },
  SAMPLING: { label: "打样跟进", type: "primary" },
  NEGOTIATING: { label: "商务洽谈", type: "warning" },
  WON: { label: "已成交", type: "success" },
  LOST: { label: "暂缓/流失", type: "danger" },
};

export const FOLLOW_TYPE_MAP: Record<string, string> = {
  PHONE: "电话沟通",
  WECHAT: "微信沟通",
  QUOTE: "报价跟进",
  SAMPLE: "寄样/打样",
  VISIT: "上门拜访",
  PAYMENT: "催款/对账",
  OTHER: "其他",
};

export const FOLLOW_LOST_REASON_MAP: Record<string, string> = {
  PRICE: "价格偏高",
  SPEC_MISMATCH: "规格/指标不匹配",
  SAMPLE_FAIL: "试样未通过",
  COMPETITOR: "选用竞品",
  BUDGET_DELAY: "项目暂缓/无预算",
  NO_RESPONSE: "长期失联",
  OTHER: "其他原因",
};

export const FOLLOW_URGENCY_MAP: Record<string, TagMeta> = {
  OVERDUE: { label: "已逾期", type: "danger" },
  DUE_TODAY: { label: "今日待跟进", type: "primary" },
  POOL_RISK: { label: "掉保预警", type: "danger" },
  STALE: { label: "超7天未跟", type: "warning" },
  NO_FOLLOW: { label: "从未跟进", type: "info" },
};

export const DATA_SCOPE_MAP: Record<string, string> = {
  SELF: "仅本人",
  SHOP: "负责店铺",
  COMPANY: "全公司",
};

export const TAXPAYER_TYPE_MAP: Record<string, string> = {
  GENERAL: "一般纳税人",
  SMALL_SCALE: "小规模纳税人",
};

export const QUALITY_STATUS_MAP: Record<number, TagMeta> = {
  1: { label: "良品回原批次库", type: "success" },
  2: { label: "次品锁定隔离库", type: "warning" },
  3: { label: "报损销毁", type: "danger" },
  4: { label: "过期锁定隔离库", type: "warning" },
};

export const INVENTORY_LOG_TYPE_MAP: Record<string, TagMeta> = {
  IN: { label: "入库", type: "success" },
  OUT: { label: "出库", type: "danger" },
  LOCK: { label: "锁定", type: "warning" },
  UNLOCK: { label: "解锁", type: "info" },
  RETURN: { label: "退货回库", type: "primary" },
};

export const INVENTORY_REF_TYPE_MAP: Record<string, string> = {
  ORDER: "销售订单",
  PURCHASE: "采购单",
  RETURN: "销售退货",
  SAMPLE: "客户打样",
  SCRAP: "报废出库",
  PURCHASE_RETURN: "退供应商",
  TRANSFER: "调拨入库",
  PRODUCTION: "生产回库",
};

export const AUDIT_MODULE_MAP: Record<string, string> = {
  auth: "认证与权限",
  org: "组织与主体",
  partner: "客商与报价",
  product: "原料商品库",
  order: "销售订单",
  contract: "合同管理",
  fulfillment: "发货与退货",
  purchase: "采购管理",
  inventory: "批次库存",
  finance: "财务结算",
};

export const CONTRACT_DIRECTION_MAP: Record<string, TagMeta> = {
  SALES: { label: "销售合同", type: "primary" },
  PURCHASE: { label: "采购合同", type: "warning" },
};

export const CONTRACT_TYPE_MAP: Record<string, TagMeta> = {
  SPOT: { label: "现货合同", type: "primary" },
  MONTHLY: { label: "月结合同", type: "warning" },
  FRAMEWORK: { label: "框架协议", type: "info" },
};

export const CONTRACT_STATUS_MAP: Record<string, TagMeta> = {
  DRAFT: { label: "草稿", type: "info" },
  PENDING_REVIEW: { label: "待审核", type: "warning" },
  APPROVED: { label: "已定稿", type: "primary" },
  SENT: { label: "已发送对方", type: "primary" },
  SIGNED: { label: "已双签", type: "success" },
  EXECUTING: { label: "履约中", type: "success" },
  COMPLETED: { label: "履约完成", type: "success" },
  VOIDED: { label: "已作废", type: "danger" },
  EXPIRED: { label: "已过期", type: "info" },
};

export const CONTRACT_TAX_MODE_MAP: Record<string, string> = {
  TAX_INCLUDED_13: "含 13% 增值税（专票/普票）",
  TAX_INCLUDED_3: "含 3% 增值税（小规模）",
  TAX_INCLUDED_1: "含 1% 增值税（小规模优惠）",
  TAX_EXCLUDED: "未税（不含税）",
};

export const CONTRACT_SETTLEMENT_TYPE_MAP: Record<string, string> = {
  PREPAID: "款到发货（现结）",
  MONTHLY: "月结账期",
  DEPOSIT_BALANCE: "定金 + 尾款",
};

export const CONTRACT_FREIGHT_PAYER_MAP: Record<string, string> = {
  SELLER: "卖方承担（包邮）",
  BUYER: "买方承担",
  COLLECT: "物流到付",
};

export const AUDIT_ACTION_MAP: Record<string, string> = {
  // Auth & RBAC
  login: "登录系统",
  logout: "退出登录",
  login_locked: "账号登录锁定",
  login_ip_locked: "IP 登录锁定",
  login_ip_blocked: "IP 登录被拦截",
  change_password: "自助修改密码",
  create_user: "新建登录账号",
  update_user: "编辑/重置账号",
  unlock_user: "解除账号锁定",
  delete_user: "删除登录账号",
  delete_role: "删除角色",
  assign_user_roles: "分配账号角色",
  assign_role_permissions: "配置角色权限",
  cli_create_user: "脚本新建账号",
  cli_reset_password: "脚本重置密码",
  cli_admin_auth_failed: "脚本管理员认证失败",
  cli_admin_auth_locked: "脚本管理员认证锁定",
  cli_admin_auth_denied: "脚本越权尝试拦截",

  // Common CRUD & Order
  create: "新建单据",
  update: "编辑修改",
  delete: "删除单据",
  cancel: "取消单据",
  finish: "完结订单",
  assign_sales: "改派归属销售",

  // Fulfillment & Samples
  ship: "单包裹发货",
  ship_batch: "混合拆包发货",
  sign_delivery: "确认物流签收",
  update_delivery_tracking: "上传/更新快递单号",
  sales_return: "登记销售退货",
  update_return_status: "变更退货状态",
  create_sample: "新建客户打样",
  update_sample_status: "变更打样状态",

  // Purchase, Inventory, Returns & Claims
  receive: "采购入库",
  inbound: "手动入库",
  inbound_batch_bulk: "批量手动入库",
  fefo_deduct: "FEFO 批次扣减",
  deduct_specific_batch: "指定批次出库",
  reverse_sample_outbound: "样品取消回库",
  restock_from_return: "退货质检回库",
  lock: "锁定库存",
  unlock: "解锁库存",
  scrap: "库存报废",
  return_create: "新建采购退货",
  return_approve: "审批采购退货",
  return_reject: "驳回采购退货",
  return_ship: "采购退货出库",
  return_receive: "供应商签收退货",
  return_close: "采购退货结案",
  return_cancel: "取消采购退货",
  claim_create: "登记供应商索赔",
  claim_settle: "核销供应商索赔",
  claim_cancel: "作废供应商索赔",

  // Finance & Statements
  record_payment: "登记收款",
  record_refund: "登记退款",
  apply_refund_pending: "大额退款待审",
  approve_refund: "审批通过退款",
  reject_refund: "驳回退款申请",
  receivable_adjustment: "应收贷项调整",
  apply_adjustment_pending: "大额应收调整待审",
  credit_memo_auto: "退货自动冲减应收",
  post_statement_refund: "出账后退款重算",
  recalculate_monthly_statement: "月结账单重算",
  generate_monthly_statement: "生成月结对账单",
  confirm_monthly_statement: "确认月结账单",
  settle_monthly_statement: "月结账单核销",
  record_brush_cost: "录入刷单费用",
  settle_brush_cost: "结算刷单费用",

  // Product
  delete_spu: "删除商品 SPU",
  create_sku: "新建商品 SKU",
  update_sku: "编辑商品 SKU",
  delete_sku: "删除商品 SKU",

  // Partner
  create_customer: "新建客户档案",
  claim_customer_from_pool: "公海认领客户",
  release_customer_to_pool: "客户释放至公海",
  create_customer_follow_up: "新增客户跟进",
  update_customer_follow_up: "编辑客户跟进",
  comment_customer_follow_up: "主管点评客户跟进",
  delete_customer_follow_up: "删除客户跟进",
  batch_release_customers_to_pool: "批量释放客户至公海",
  delete_supplier: "删除供应商",
  create_supplier_quotes: "批量登记供应商报价",

  // Org
  create_legal_entity: "新建经营主体",
  delete_legal_entity: "删除经营主体",
  update_shop: "编辑销售店铺",
  delete_shop: "删除销售店铺",
  delete_warehouse: "删除仓库",
  update_employee_status: "变更员工在离职状态",
  assign_shop_charge: "指派店铺负责人",

  // Contract
  create_template: "新建合同模板",
  update_template: "编辑合同模板",
  duplicate: "复制合同草稿",
  submit: "提交合同",
  approve: "审批通过合同",
  reject: "驳回合同草稿",
  mark_sent: "标记合同已发送",
  mark_signed: "标记合同已双签",
  complete: "标记合同履约完成",
  void: "作废合同",
  upload_signed_file: "上传合同签章扫描件",
};
