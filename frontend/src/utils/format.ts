/**
 * Formatting helpers and business status badge mappers.
 */

export function formatMoney(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "¥0.00";
  return `¥${num.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

export function formatPercent(val: string | number | null | undefined): string {
  const num = Number(val ?? 0);
  if (Number.isNaN(num)) return "0.00%";
  return `${(num * 100).toFixed(2)}%`;
}

export function formatDateTime(val: string | null | undefined): string {
  if (!val) return "-";
  return val.replace("T", " ").slice(0, 19);
}

export const ORDER_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" | "danger" }> = {
  PAID: { label: "已付款", type: "primary" },
  PARTIAL_DELIVERED: { label: "部分发货", type: "warning" },
  DELIVERED: { label: "已发货", type: "primary" },
  FINISHED: { label: "已完结", type: "success" },
  CANCELLED: { label: "已取消", type: "info" },
};

export const PURCHASE_STATUS_MAP: Record<number, { label: string; type: "info" | "warning" | "primary" | "success" | "danger" }> = {
  1: { label: "待入库", type: "warning" },
  2: { label: "部分入库", type: "primary" },
  3: { label: "全部入库", type: "success" },
  4: { label: "已取消", type: "info" },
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

export const DELIVERY_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" }> = {
  PENDING: { label: "待发货", type: "warning" },
  SHIPPED: { label: "已发货", type: "primary" },
  SIGNED: { label: "已签收", type: "success" },
};

export const RETURN_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" | "danger" }> = {
  APPLY: { label: "申请中", type: "warning" },
  RECEIVED: { label: "已签收", type: "primary" },
  STORED: { label: "已入库", type: "primary" },
  REFUNDED: { label: "已退款", type: "success" },
  REJECTED: { label: "已拒绝", type: "danger" },
};

export const INBOUND_TYPE_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" }> = {
  CG: { label: "CG 采购入库", type: "primary" },
  XT: { label: "XT 调拨入库", type: "info" },
  TH: { label: "TH 退货入库", type: "warning" },
  SC: { label: "SC 生产投料回库", type: "success" },
};

export const SAMPLE_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "primary" | "success" }> = {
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

export function formatPayMethod(val?: string | null): string {
  if (!val) return "-";
  const upper = val.trim().toUpperCase();
  const map: Record<string, string> = {
    BANK: "对公转账",
    BANK_TRANSFER: "对公转账",
    "1688": "1688 平台收款",
    ALIPAY: "支付宝",
    WECHAT: "微信支付",
    CASH: "现金",
    ORDER_AUTO: "下单自动收款",
    CREDIT_MEMO: "月结应收冲减",
    OTHER: "其他",
  };
  return map[upper] || val;
}

export const REFUND_STATUS_MAP: Record<string, { label: string; type: "info" | "warning" | "success" | "danger" }> = {
  PROCESSING: { label: "处理中", type: "warning" },
  SUCCESS: { label: "已退款", type: "success" },
  FAIL: { label: "退款失败", type: "danger" },
};

export const CUSTOMER_LEVEL_MAP: Record<string, { label: string; type: "info" | "warning" | "danger" }> = {
  NORMAL: { label: "普通客户", type: "info" },
  VIP: { label: "VIP 客户", type: "warning" },
  SVIP: { label: "SVIP 大客户", type: "danger" },
};

export const FOLLOW_STAGE_MAP: Record<
  string,
  { label: string; type: "info" | "primary" | "warning" | "success" | "danger" }
> = {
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

export const DATA_SCOPE_MAP: Record<string, string> = {
  SELF: "仅本人",
  SHOP: "负责店铺",
  COMPANY: "全公司",
};

export const QUALITY_STATUS_MAP: Record<number, { label: string; type: "success" | "warning" | "danger" }> = {
  1: { label: "良品回原批次库", type: "success" },
  2: { label: "次品锁定隔离库", type: "warning" },
  3: { label: "报损销毁", type: "danger" },
  4: { label: "过期锁定隔离库", type: "warning" },
};

export const AUDIT_MODULE_MAP: Record<string, string> = {
  auth: "认证与权限",
  org: "组织与主体",
  partner: "客商与报价",
  order: "销售订单",
  fulfillment: "发货与退货",
  purchase: "采购管理",
  inventory: "批次库存",
  finance: "财务结算",
};

export const AUDIT_ACTION_MAP: Record<string, string> = {
  login: "登录系统",
  create: "新建单据",
  update: "编辑修改",
  delete: "删除单据",
  cancel: "取消单据",
  finish: "完结订单",
  ship: "单包裹发货",
  ship_batch: "混合拆包发货",
  sales_return: "登记销售退货",
  receive: "采购入库",
  inbound: "手动入库",
  lock: "锁定库存",
  unlock: "解锁库存",
  record_payment: "登记收款",
  record_refund: "登记退款",
  record_brush_cost: "录入刷单费用",
  settle_brush_cost: "结算刷单费用",
  create_legal_entity: "新建经营主体",
  delete_legal_entity: "删除经营主体",
  update_employee_status: "变更员工在离职状态",
  assign_shop_charge: "指派店铺负责人",
  create_supplier_quotes: "批量登记供应商报价",
  change_password: "自助修改密码",
  create_user: "新建登录账号",
  update_user: "编辑/重置账号",
  delete_user: "删除登录账号",
  assign_user_roles: "分配账号角色",
  assign_role_permissions: "配置角色权限",
};

export interface InterestedProductGroup {
  name: string;
  specs: string[];
  shortSpec: string;
  count: number;
}

export function parseInterestedProduct(raw: string): { name: string; spec: string } {
  const text = (raw || "").trim();
  const m = text.match(/^(.+?)\s*[（(]([^）)]+)[）)]$/);
  if (!m) {
    return { name: text, spec: "" };
  }
  const name = m[1].trim();
  const parts = m[2]
    .split(/\s*·\s*/)
    .map((s) => s.trim())
    .filter((s) => s && s.toLowerCase() !== name.toLowerCase());
  return { name, spec: parts.join(" · ") };
}

export function cleanInterestedProductLabel(raw: string): string {
  const { name, spec } = parseInterestedProduct(raw);
  return spec ? `${name}（${spec}）` : name;
}

export function groupInterestedProducts(items?: string[] | null): InterestedProductGroup[] {
  if (!items || !items.length) return [];
  const map = new Map<string, { name: string; specs: string[]; count: number }>();
  for (const raw of items) {
    const { name, spec } = parseInterestedProduct(raw);
    if (!name) continue;
    const existing = map.get(name);
    if (existing) {
      existing.count += 1;
      if (spec && !existing.specs.includes(spec)) {
        existing.specs.push(spec);
      }
    } else {
      map.set(name, { name, specs: spec ? [spec] : [], count: 1 });
    }
  }
  return Array.from(map.values()).map((g) => {
    const firstSpec = g.specs[0] || "";
    const shortSpec = g.specs.length === 1 ? firstSpec.split(/\s*·\s*/)[0] || "" : "";
    return {
      name: g.name,
      specs: g.specs,
      shortSpec,
      count: g.count,
    };
  });
}


