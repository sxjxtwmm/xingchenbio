<template>
  <el-table :data="items" border size="small" style="width: 100%" empty-text="暂无发货明细">
    <el-table-column label="实发商品" min-width="220">
      <template #default="{ row }">
        <div style="display: flex; align-items: center; gap: 6px; flex-wrap: wrap">
          <strong>{{ row.product_name || row.sku_code || `SKU #${row.sku_id}` }}</strong>
          <el-tag v-if="row.package_size" size="small" effect="plain">{{ row.package_size }}</el-tag>
          <el-tag v-if="row.is_substituted" size="small" type="warning">代发换规</el-tag>
          <el-tag
            v-if="row.is_gift_line || (row.line_type && row.line_type !== 'NORMAL')"
            size="small"
            :type="ORDER_LINE_TYPE_MAP[row.line_type || 'GIFT']?.type || 'success'"
          >
            {{ ORDER_LINE_TYPE_MAP[row.line_type || "GIFT"]?.label || row.line_type }}
          </el-tag>
        </div>
        <div
          v-if="row.is_substituted && (row.order_product_name || row.order_sku_code)"
          style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px"
        >
          原订：{{ row.order_product_name || row.order_sku_code }}
          <template v-if="row.order_package_size">({{ row.order_package_size }})</template>
        </div>
        <div v-if="row.line_reason" style="font-size: 11px; color: var(--xc-text-muted); margin-top: 2px">
          事由：{{ row.line_reason }}
        </div>
      </template>
    </el-table-column>

    <el-table-column label="实发数量" width="120" align="right">
      <template #default="{ row }">
        {{ formatQtyNumber(row.quantity) }} {{ row.unit || row.base_unit || "" }}
      </template>
    </el-table-column>

    <el-table-column label="冲减订单量" width="120" align="right">
      <template #default="{ row }">
        <template v-if="row.order_fulfill_qty != null">
          {{ formatQtyNumber(row.order_fulfill_qty) }} {{ row.order_item_unit || row.unit || "" }}
        </template>
        <span v-else style="color: var(--xc-text-muted)">-</span>
      </template>
    </el-table-column>

    <el-table-column label="批次 / 成本来源" min-width="210">
      <template #default="{ row }">
        <template v-if="row.batches?.length">
          <div
            v-for="(b, idx) in row.batches"
            :key="`${row.id}-${idx}`"
            style="font-size: 12px; line-height: 1.5"
          >
            <span class="mono">{{ b.batch_no || (b.batch_id ? `批次 #${b.batch_id}` : "供应商代发") }}</span>
            <span> · {{ formatQtyNumber(b.quantity) }}</span>
            <span v-if="b.expire_date" style="color: var(--xc-text-muted)"> · 效期 {{ b.expire_date }}</span>
            <span v-if="showCost && b.cost_price != null" style="color: var(--xc-text-muted)">
              · 成本 {{ formatMoney(b.cost_price) }}
            </span>
          </div>
        </template>
        <template v-else-if="row.batch_nos">
          <span class="mono">{{ row.batch_nos }}</span>
        </template>
        <template v-else-if="showCost && row.drop_ship_cost_price != null">
          <span>代发成本 {{ formatMoney(row.drop_ship_cost_price) }}</span>
        </template>
        <span v-else style="color: var(--xc-text-muted)">-</span>
      </template>
    </el-table-column>

    <el-table-column v-if="showRemark" prop="remark" label="备注" min-width="120" show-overflow-tooltip>
      <template #default="{ row }">{{ row.remark || "-" }}</template>
    </el-table-column>
  </el-table>
</template>

<script setup lang="ts">
import type { DeliveryItemDetail } from "@/types/api";
import { formatMoney, ORDER_LINE_TYPE_MAP } from "@/utils/format";
import { formatQtyNumber } from "@/utils/unit";

withDefaults(
  defineProps<{
    items: DeliveryItemDetail[];
    showCost?: boolean;
    showRemark?: boolean;
  }>(),
  {
    showCost: true,
    showRemark: false,
  },
);
</script>
