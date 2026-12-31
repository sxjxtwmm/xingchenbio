<template>
  <article
    class="contract-a4-sheet"
    :class="{ 'is-print-mode': forPrint }"
    aria-label="合同正式 A4 文本预览"
  >
    <div
      v-if="statusBanner"
      class="sheet-status-banner"
      :class="`is-${statusBanner.tone}`"
    >
      <span class="sheet-status-dot" aria-hidden="true" />
      <span>{{ statusBanner.text }}</span>
    </div>

    <header class="sheet-header">
      <div class="sheet-company-eyebrow">
        {{ headerCompanyLine }}
      </div>
      <h2 class="sheet-title">
        {{ sheet.title || defaultTitle }}
      </h2>
      <div class="sheet-meta-bar">
        <div class="sheet-meta-cell">
          <span class="sheet-meta-label">合同编号：</span>
          <span class="sheet-meta-val mono">{{ sheet.contract_no || "保存后自动生成" }}</span>
        </div>
        <div class="sheet-meta-cell">
          <span class="sheet-meta-label">签约日期：</span>
          <span class="sheet-meta-val tabular">{{ sheet.sign_date || "待签定" }}</span>
        </div>
        <div class="sheet-meta-cell">
          <span class="sheet-meta-label">签约地点：</span>
          <span class="sheet-meta-val">{{ sheet.sign_place || "—" }}</span>
        </div>
        <div class="sheet-meta-cell">
          <span class="sheet-meta-label">有效期至：</span>
          <span class="sheet-meta-val tabular">{{ sheet.valid_until || "长期有效 / 至履约完毕" }}</span>
        </div>
      </div>
    </header>

    <section class="sheet-parties">
      <div class="party-box">
        <div class="party-box-head">
          <span class="party-role">甲方（买方）</span>
          <span class="party-side-hint">
            {{ sheet.direction === "SALES" ? "客户方" : "我司主体" }}
          </span>
        </div>
        <dl class="party-dl">
          <div class="party-row">
            <dt>单位名称</dt>
            <dd class="party-name">{{ sheet.party_a.name || "（待填写买方名称）" }}</dd>
          </div>
          <div class="party-row">
            <dt>信用代码/税号</dt>
            <dd class="mono">{{ sheet.party_a.credit_code || "—" }}</dd>
          </div>
          <div v-if="sheet.party_a.legal_person" class="party-row">
            <dt>法定代表人</dt>
            <dd>{{ sheet.party_a.legal_person }}</dd>
          </div>
          <div class="party-row">
            <dt>联系人/电话</dt>
            <dd>{{ formatContact(sheet.party_a.contact_person, sheet.party_a.phone) }}</dd>
          </div>
          <div class="party-row">
            <dt>联系地址</dt>
            <dd>{{ sheet.party_a.address || "—" }}</dd>
          </div>
        </dl>
      </div>

      <div class="party-box">
        <div class="party-box-head">
          <span class="party-role">乙方（卖方）</span>
          <span class="party-side-hint">
            {{ sheet.direction === "SALES" ? "我司主体" : "供应商" }}
          </span>
        </div>
        <dl class="party-dl">
          <div class="party-row">
            <dt>单位名称</dt>
            <dd class="party-name">{{ sheet.party_b.name || "（待填写卖方名称）" }}</dd>
          </div>
          <div class="party-row">
            <dt>信用代码/税号</dt>
            <dd class="mono">{{ sheet.party_b.credit_code || "—" }}</dd>
          </div>
          <div v-if="sheet.party_b.legal_person" class="party-row">
            <dt>法定代表人</dt>
            <dd>{{ sheet.party_b.legal_person }}</dd>
          </div>
          <div class="party-row">
            <dt>联系人/电话</dt>
            <dd>{{ formatContact(sheet.party_b.contact_person, sheet.party_b.phone) }}</dd>
          </div>
          <div class="party-row">
            <dt>联系地址</dt>
            <dd>{{ sheet.party_b.address || "—" }}</dd>
          </div>
        </dl>
      </div>
    </section>

    <p class="sheet-preamble">
      依据《中华人民共和国民法典》及相关法律法规，甲乙双方本着平等互利、诚实信用的原则，就植物提取物及生物原料购销事宜协商一致，特订立本合同，以兹共同恪守。
    </p>

    <section class="sheet-section">
      <h3 class="sheet-section-title">产品标的与价款明细</h3>
      <table class="sheet-items-table">
        <thead>
          <tr>
            <th class="col-idx">序号</th>
            <th class="col-name">品名</th>
            <th class="col-spec">规格参数</th>
            <th class="col-pkg">包装规格</th>
            <th class="col-num">数量</th>
            <th class="col-unit">单位</th>
            <th class="col-num">单价 (元)</th>
            <th class="col-num">金额 (元)</th>
            <th class="col-std">质量标准 / 备注</th>
          </tr>
        </thead>
        <tbody>
          <tr v-if="!sheet.items.length">
            <td colspan="9" class="sheet-empty-row">
              {{
                sheet.contract_type === "FRAMEWORK"
                  ? "本协议为年度框架协议，具体品名、规格及数量以双方确认的各笔订单为准。"
                  : "暂未添加商品标的明细"
              }}
            </td>
          </tr>
          <tr v-for="(item, idx) in sheet.items" :key="idx">
            <td class="col-idx tabular">{{ idx + 1 }}</td>
            <td class="col-name">
              <div class="item-prod-name">{{ item.product_name || "—" }}</div>
              <div v-if="item.sku_code" class="item-sku-code mono">{{ item.sku_code }}</div>
            </td>
            <td class="col-spec">{{ item.spec_text || "—" }}</td>
            <td class="col-pkg">{{ item.package_size || "—" }}</td>
            <td class="col-num tabular">{{ formatQty(item.quantity) }}</td>
            <td class="col-unit">{{ item.unit || "kg" }}</td>
            <td class="col-num tabular">{{ formatUnitPrice(item.unit_price) }}</td>
            <td class="col-num tabular item-amount">{{ formatAmount(item.line_amount) }}</td>
            <td class="col-std">
              <div>{{ item.quality_standard || "—" }}</div>
              <div v-if="item.item_remark" class="item-remark-text">{{ item.item_remark }}</div>
            </td>
          </tr>
        </tbody>
        <tfoot v-if="sheet.items.length">
          <tr class="sheet-total-row">
            <td colspan="4" class="total-label">合计</td>
            <td class="col-num tabular">{{ formatQty(sheet.total_qty) }}</td>
            <td class="col-unit">—</td>
            <td class="col-num">—</td>
            <td class="col-num tabular total-amount">¥{{ formatAmount(sheet.total_amount) }}</td>
            <td class="col-std tax-inline">{{ taxModeShortLabel }}</td>
          </tr>
        </tfoot>
      </table>

      <div class="sheet-amount-summary">
        <div class="amount-cn-row">
          <span class="amount-cn-label">合同总金额（人民币大写）：</span>
          <strong class="amount-cn-value">{{ sheet.total_amount_cn || "零元整" }}</strong>
        </div>
        <div class="amount-num-row tabular">
          <span>小写：</span>
          <strong>¥{{ formatAmount(sheet.total_amount) }}</strong>
        </div>
      </div>
    </section>

    <section class="sheet-section">
      <h3 class="sheet-section-title">交付、税费与结算约定</h3>
      <table class="sheet-terms-table">
        <tbody>
          <tr>
            <th>含税与开票</th>
            <td>
              {{ taxModeLabel }}
              <template v-if="sheet.tax_mode !== 'TAX_EXCLUDED' && Number(sheet.tax_rate || 0) > 0">
                （税率 {{ Number(sheet.tax_rate) }}%）
              </template>
            </td>
            <th>结算方式</th>
            <td>{{ settlementSummary }}</td>
          </tr>
          <tr>
            <th>运费承担</th>
            <td>{{ freightPayerLabel }}</td>
            <th>交货期限</th>
            <td>
              {{
                sheet.delivery_days !== null && sheet.delivery_days !== undefined
                  ? `合同生效 / 款项确认后 ${sheet.delivery_days} 日内安排发运`
                  : "按双方订单确认交期执行"
              }}
            </td>
          </tr>
          <tr>
            <th>收货人及电话</th>
            <td>{{ formatContact(sheet.delivery_contact, sheet.delivery_phone) }}</td>
            <th>交付/收货地址</th>
            <td>{{ sheet.delivery_address || "按双方订单确认地址交付" }}</td>
          </tr>
        </tbody>
      </table>
    </section>

    <section v-if="sheet.clauses.length" class="sheet-section sheet-clauses">
      <h3 class="sheet-section-title">合同主要条款</h3>
      <div
        v-for="(clause, idx) in sheet.clauses"
        :key="idx"
        class="clause-item"
      >
        <div class="clause-title">{{ clause.title || `第 ${idx + 1} 条` }}</div>
        <p class="clause-body">{{ clause.body }}</p>
      </div>
    </section>

    <section v-if="sheet.remark && sheet.remark.trim()" class="sheet-section sheet-remark-block">
      <h3 class="sheet-section-title">补充约定</h3>
      <p class="clause-body">{{ sheet.remark }}</p>
    </section>

    <section class="sheet-signatures">
      <div class="sig-box">
        <div class="sig-head">甲方（买方）签章</div>
        <div class="sig-field">
          <span class="sig-label">单位名称：</span>
          <span class="sig-val">{{ sheet.party_a.name || "—" }}</span>
        </div>
        <div class="sig-field">
          <span class="sig-label">税号：</span>
          <span class="sig-val mono">{{ sheet.party_a.credit_code || "—" }}</span>
        </div>
        <div class="sig-field">
          <span class="sig-label">开户银行：</span>
          <span class="sig-val">{{ sheet.party_a.bank_name || "—" }}</span>
        </div>
        <div class="sig-field">
          <span class="sig-label">银行账号：</span>
          <span class="sig-val mono">{{ sheet.party_a.bank_account || "—" }}</span>
        </div>
        <div v-if="sheet.party_a.bank_cnaps" class="sig-field">
          <span class="sig-label">行号：</span>
          <span class="sig-val mono">{{ sheet.party_a.bank_cnaps }}</span>
        </div>
        <div class="sig-sign-line">
          <span>授权代表签字：</span>
          <span class="sig-underline" />
        </div>
        <div class="sig-sign-line">
          <span>盖章及日期：</span>
          <span class="sig-underline">{{ sheet.sign_date || "" }}</span>
        </div>
      </div>

      <div class="sig-box">
        <div class="sig-head">乙方（卖方）签章</div>
        <div class="sig-field">
          <span class="sig-label">单位名称：</span>
          <span class="sig-val">{{ sheet.party_b.name || "—" }}</span>
        </div>
        <div class="sig-field">
          <span class="sig-label">税号：</span>
          <span class="sig-val mono">{{ sheet.party_b.credit_code || "—" }}</span>
        </div>
        <div class="sig-field">
          <span class="sig-label">开户银行：</span>
          <span class="sig-val">{{ sheet.party_b.bank_name || "—" }}</span>
        </div>
        <div class="sig-field">
          <span class="sig-label">银行账号：</span>
          <span class="sig-val mono">{{ sheet.party_b.bank_account || "—" }}</span>
        </div>
        <div v-if="sheet.party_b.bank_cnaps" class="sig-field">
          <span class="sig-label">行号：</span>
          <span class="sig-val mono">{{ sheet.party_b.bank_cnaps }}</span>
        </div>
        <div class="sig-sign-line">
          <span>授权代表签字：</span>
          <span class="sig-underline" />
        </div>
        <div class="sig-sign-line">
          <span>盖章及日期：</span>
          <span class="sig-underline">{{ sheet.sign_date || "" }}</span>
        </div>
      </div>
    </section>
  </article>
</template>

<script setup lang="ts">
import { computed } from "vue";
import {
  CONTRACT_FREIGHT_PAYER_MAP,
  CONTRACT_SETTLEMENT_TYPE_MAP,
  CONTRACT_TAX_MODE_MAP,
} from "@/constants/enums";
import type {
  ContractClause,
  ContractDirection,
  ContractFreightPayer,
  ContractItem,
  ContractPartySnapshot,
  ContractSettlementType,
  ContractStatus,
  ContractTaxMode,
  ContractType,
} from "@/types/api";

export interface ContractSheetData {
  contract_no?: string;
  direction: ContractDirection;
  contract_type: ContractType;
  title: string;
  status: ContractStatus;
  sign_date?: string | null;
  valid_until?: string | null;
  sign_place?: string;
  tax_mode: ContractTaxMode;
  tax_rate: string | number;
  settlement_type: ContractSettlementType;
  deposit_ratio?: string | number | null;
  monthly_due_day?: number | null;
  freight_payer: ContractFreightPayer;
  delivery_days?: number | null;
  delivery_address?: string;
  delivery_contact?: string;
  delivery_phone?: string;
  total_qty: string | number;
  total_amount: string | number;
  total_amount_cn: string;
  party_a: ContractPartySnapshot;
  party_b: ContractPartySnapshot;
  clauses: ContractClause[];
  items: Array<
    Pick<
      ContractItem,
      | "product_name"
      | "sku_code"
      | "spec_text"
      | "package_size"
      | "unit"
      | "quantity"
      | "unit_price"
      | "line_amount"
      | "quality_standard"
      | "item_remark"
    >
  >;
  remark?: string;
}

const props = withDefaults(
  defineProps<{
    sheet: ContractSheetData;
    forPrint?: boolean;
  }>(),
  {
    forPrint: false,
  },
);

const defaultTitle = computed(() =>
  props.sheet.direction === "PURCHASE"
    ? "原料采购合同"
    : "植物提取物及生物原料购销合同",
);

const headerCompanyLine = computed(() => {
  const ourParty =
    props.sheet.direction === "SALES" ? props.sheet.party_b : props.sheet.party_a;
  return ourParty.name || "山西星尘生物科技有限公司";
});

const statusBanner = computed<{ text: string; tone: "draft" | "void" | "expired" } | null>(() => {
  const st = props.sheet.status;
  if (st === "DRAFT" || st === "PENDING_REVIEW") {
    return {
      text: st === "PENDING_REVIEW" ? "待审核 · 仅供内部复核" : "草稿 · 仅供核对",
      tone: "draft",
    };
  }
  if (st === "VOIDED") {
    return { text: "已作废 · 本合同已失效", tone: "void" };
  }
  if (st === "EXPIRED") {
    return { text: "已过期", tone: "expired" };
  }
  return null;
});

const taxModeLabel = computed(
  () => CONTRACT_TAX_MODE_MAP[props.sheet.tax_mode] || props.sheet.tax_mode,
);

const taxModeShortLabel = computed(() => {
  if (props.sheet.tax_mode === "TAX_EXCLUDED") return "未税价";
  const rate = Number(props.sheet.tax_rate || 0);
  return rate > 0 ? `含 ${rate}% 税` : "含税";
});

const freightPayerLabel = computed(
  () => CONTRACT_FREIGHT_PAYER_MAP[props.sheet.freight_payer] || props.sheet.freight_payer,
);

const settlementSummary = computed(() => {
  const base =
    CONTRACT_SETTLEMENT_TYPE_MAP[props.sheet.settlement_type] ||
    props.sheet.settlement_type;
  if (props.sheet.settlement_type === "MONTHLY") {
    const day = props.sheet.monthly_due_day || 15;
    return `${base}（次月 ${day === 31 ? "月底" : `${day} 日`} 前结清）`;
  }
  if (props.sheet.settlement_type === "DEPOSIT_BALANCE") {
    const ratio = Number(props.sheet.deposit_ratio || 0);
    if (ratio > 0) {
      return `${base}（预付定金 ${ratio}%，余款 ${Math.max(0, 100 - ratio)}% 发货前付清）`;
    }
  }
  return base;
});

function formatContact(person?: string, phone?: string): string {
  const p = (person || "").trim();
  const tel = (phone || "").trim();
  if (p && tel) return `${p} / ${tel}`;
  return p || tel || "—";
}

function formatQty(val: string | number | undefined): string {
  const num = Number(val ?? 0);
  if (!Number.isFinite(num)) return "0";
  return Number(num.toFixed(4)).toString();
}

function formatUnitPrice(val: string | number | undefined): string {
  const num = Number(val ?? 0);
  if (!Number.isFinite(num)) return "0.00";
  const fixed4 = num.toFixed(4);
  if (fixed4.endsWith("00")) return num.toFixed(2);
  return fixed4.replace(/0+$/, "");
}

function formatAmount(val: string | number | undefined): string {
  const num = Number(val ?? 0);
  if (!Number.isFinite(num)) return "0.00";
  return num.toLocaleString("zh-CN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
}
</script>

<style scoped>
.contract-a4-sheet {
  position: relative;
  width: 794px;
  min-height: 1123px;
  padding: 44px 48px 48px;
  background: #ffffff;
  color: #111827;
  font-family: "Songti SC", "STSong", "Noto Serif SC", "PingFang SC", "Microsoft YaHei", serif;
  font-size: 12.5px;
  line-height: 1.65;
  box-shadow: 0 2px 14px rgb(0 0 0 / 10%);
  border: 1px solid #e5e7eb;
  border-radius: 4px;
  box-sizing: border-box;
  text-align: left;
}

.contract-a4-sheet.is-print-mode {
  border-radius: 0;
}

.sheet-status-banner {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 14px;
  padding: 4px 12px;
  border-radius: 4px;
  font-family: var(--xc-font);
  font-size: 12px;
  font-weight: 600;
  letter-spacing: 0.04em;
}

.sheet-status-dot {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: currentColor;
}

.sheet-status-banner.is-draft {
  background: #fef3c7;
  color: #92400e;
  border: 1px solid #fcd34d;
}

.sheet-status-banner.is-void {
  background: #fee2e2;
  color: #991b1b;
  border: 1px solid #fca5a5;
}

.sheet-status-banner.is-expired {
  background: #f3f4f6;
  color: #4b5563;
  border: 1px solid #d1d5db;
}

.sheet-header {
  text-align: center;
  padding-bottom: 14px;
  border-bottom: 2px solid #111827;
  margin-bottom: 16px;
}

.sheet-company-eyebrow {
  font-family: var(--xc-font);
  font-size: 12px;
  letter-spacing: 0.14em;
  color: #4b5563;
  margin-bottom: 4px;
}

.sheet-title {
  margin: 0 0 12px;
  font-size: 22px;
  font-weight: 700;
  letter-spacing: 0.08em;
  color: #111827;
  line-height: 1.3;
}

.sheet-meta-bar {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 4px 20px;
  text-align: left;
  font-family: var(--xc-font);
  font-size: 12px;
  color: #374151;
}

.sheet-meta-cell {
  display: flex;
  align-items: baseline;
  gap: 2px;
}

.sheet-meta-label {
  color: #6b7280;
  flex: none;
}

.sheet-meta-val {
  color: #111827;
  font-weight: 500;
}

.sheet-parties {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
  margin-bottom: 14px;
}

.party-box {
  border: 1px solid #d1d5db;
  border-radius: 4px;
  padding: 10px 12px;
  background: #fafafa;
}

.party-box-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding-bottom: 6px;
  margin-bottom: 6px;
  border-bottom: 1px solid #e5e7eb;
  font-family: var(--xc-font);
}

.party-role {
  font-size: 13px;
  font-weight: 700;
  color: #111827;
}

.party-side-hint {
  font-size: 11px;
  color: #6b7280;
}

.party-dl {
  margin: 0;
  display: flex;
  flex-direction: column;
  gap: 3px;
  font-family: var(--xc-font);
  font-size: 11.5px;
}

.party-row {
  display: grid;
  grid-template-columns: 78px minmax(0, 1fr);
  gap: 6px;
}

.party-row dt {
  color: #6b7280;
}

.party-row dd {
  margin: 0;
  color: #111827;
  word-break: break-word;
}

.party-name {
  font-weight: 600;
}

.sheet-preamble {
  margin: 0 0 14px;
  text-indent: 2em;
  color: #1f2937;
  font-size: 12.5px;
}

.sheet-section {
  margin-bottom: 16px;
}

.sheet-section-title {
  margin: 0 0 8px;
  padding-left: 8px;
  border-left: 3px solid #1b5e4b;
  font-family: var(--xc-font);
  font-size: 13px;
  font-weight: 700;
  color: #111827;
  line-height: 1.3;
}

.sheet-items-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--xc-font);
  font-size: 11.5px;
}

.sheet-items-table thead {
  display: table-header-group;
}

.sheet-items-table th,
.sheet-items-table td {
  border: 1px solid #9ca3af;
  padding: 5px 6px;
  vertical-align: middle;
  word-break: break-word;
}

.sheet-items-table th {
  background: #f3f4f6;
  color: #111827;
  font-weight: 600;
  text-align: center;
  white-space: nowrap;
}

.col-idx {
  width: 36px;
  text-align: center;
}

.col-name {
  min-width: 102px;
}

.col-spec {
  min-width: 108px;
}

.col-pkg {
  width: 68px;
  text-align: center;
}

.col-num {
  width: 66px;
  text-align: right;
  white-space: nowrap;
}

.col-unit {
  width: 42px;
  text-align: center;
}

.col-std {
  min-width: 104px;
}

.item-prod-name {
  font-weight: 600;
  color: #111827;
}

.item-sku-code {
  font-size: 10.5px;
  color: #6b7280;
}

.item-amount {
  font-weight: 600;
}

.item-remark-text {
  margin-top: 2px;
  font-size: 10.5px;
  color: #4b5563;
}

.sheet-empty-row {
  text-align: center;
  padding: 16px 8px !important;
  color: #6b7280;
}

.sheet-total-row td {
  background: #f9fafb;
  font-weight: 600;
}

.total-label {
  text-align: center;
  letter-spacing: 0.2em;
}

.total-amount {
  color: #111827;
  font-weight: 700;
}

.tax-inline {
  font-size: 11px;
  color: #374151;
}

.sheet-amount-summary {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
  padding: 8px 10px;
  border: 1px solid #9ca3af;
  border-top: none;
  background: #f9fafb;
  font-family: var(--xc-font);
  font-size: 12px;
}

.amount-cn-label {
  color: #4b5563;
}

.amount-cn-value {
  font-size: 13px;
  color: #111827;
  letter-spacing: 0.04em;
}

.amount-num-row {
  font-size: 12.5px;
  color: #111827;
}

.sheet-terms-table {
  width: 100%;
  border-collapse: collapse;
  font-family: var(--xc-font);
  font-size: 11.5px;
}

.sheet-terms-table th,
.sheet-terms-table td {
  border: 1px solid #d1d5db;
  padding: 6px 8px;
  text-align: left;
  vertical-align: top;
}

.sheet-terms-table th {
  width: 96px;
  background: #f9fafb;
  color: #4b5563;
  font-weight: 600;
  white-space: nowrap;
}

.sheet-terms-table td {
  color: #111827;
}

.clause-item {
  margin-bottom: 10px;
  page-break-inside: avoid;
  break-inside: avoid;
}

.clause-title {
  font-family: var(--xc-font);
  font-size: 12.5px;
  font-weight: 700;
  color: #111827;
  margin-bottom: 2px;
}

.clause-body {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  color: #1f2937;
  text-align: justify;
}

.sheet-remark-block {
  padding: 10px 12px;
  border: 1px dashed #d1d5db;
  border-radius: 4px;
  background: #fafafa;
}

.sheet-signatures {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  margin-top: 24px;
  padding-top: 14px;
  border-top: 1px solid #9ca3af;
  page-break-inside: avoid;
  break-inside: avoid;
}

.sig-box {
  border: 1px solid #d1d5db;
  border-radius: 4px;
  padding: 12px 14px 16px;
  font-family: var(--xc-font);
  font-size: 11.5px;
}

.sig-head {
  font-size: 13px;
  font-weight: 700;
  color: #111827;
  margin-bottom: 8px;
  padding-bottom: 6px;
  border-bottom: 1px solid #e5e7eb;
}

.sig-field {
  display: flex;
  gap: 4px;
  margin-bottom: 4px;
  line-height: 1.5;
}

.sig-label {
  color: #6b7280;
  flex: none;
  width: 64px;
}

.sig-val {
  color: #111827;
  word-break: break-all;
}

.sig-sign-line {
  display: flex;
  align-items: flex-end;
  gap: 6px;
  margin-top: 18px;
  color: #374151;
}

.sig-underline {
  flex: 1;
  min-height: 18px;
  border-bottom: 1px solid #6b7280;
  text-align: center;
  color: #111827;
}

@media print {
  .contract-a4-sheet {
    width: auto !important;
    min-height: auto !important;
    padding: 0 !important;
    border: none !important;
    box-shadow: none !important;
    border-radius: 0 !important;
    margin: 0 !important;
  }
}
</style>
