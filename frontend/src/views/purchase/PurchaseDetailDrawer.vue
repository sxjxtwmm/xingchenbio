<template>
  <el-drawer
    :model-value="modelValue"
    :title="`采购单详情 - ${po?.purchase_no || ''}`"
    size="860px"
    @update:model-value="emit('update:modelValue', $event)"
  >
    <div v-loading="loading">
      <template v-if="po">
        <el-descriptions :column="2" border size="small" style="margin-bottom: 16px">
          <el-descriptions-item label="采购单号">{{ po.purchase_no }}</el-descriptions-item>
          <el-descriptions-item label="采购时间">{{ formatDateTime(po.created_at) }}</el-descriptions-item>
          <el-descriptions-item label="货款总金额">{{ formatMoney(po.total_amount) }}</el-descriptions-item>
          <el-descriptions-item label="采购运费">{{ formatMoney(po.shipping_fee) }}</el-descriptions-item>
          <el-descriptions-item label="预计到货日">{{ po.expect_arrive_date || "-" }}</el-descriptions-item>
          <el-descriptions-item label="采购人">
            {{ po.purchaser_name || appStore.employeeName(po.employee_id, undefined, "-") }}
          </el-descriptions-item>
          <el-descriptions-item label="供应商">{{ appStore.supplierName(po.supplier_id, po.supplier_name) }}</el-descriptions-item>
          <el-descriptions-item label="目标仓库">{{ appStore.warehouseName(po.warehouse_id, po.warehouse_name) }}</el-descriptions-item>
          <el-descriptions-item label="关联采购合同" :span="2">
            <div style="display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap">
              <template v-if="po.contract_id">
                <el-button link type="primary" size="small" class="mono" @click="goLinkedContract(po.contract_id)">
                  {{ po.contract_no || `合同 #${po.contract_id}` }}
                </el-button>
              </template>
              <span v-else style="color: var(--xc-text-muted)">暂未关联采购合同</span>
              <el-button
                v-if="authStore.canWritePurchaseContracts && !po.contract_id && po.status !== 4"
                type="primary"
                plain
                size="small"
                icon="Document"
                @click="goCreateContractFromPurchase(po)"
              >
                生成采购合同
              </el-button>
            </div>
          </el-descriptions-item>
          <el-descriptions-item label="采购备注" :span="2">{{ po.remark || "-" }}</el-descriptions-item>
        </el-descriptions>

        <h4>采购明细</h4>
        <el-table :data="po.items || []" size="small" border stripe style="margin-bottom: 16px">
          <el-table-column prop="id" label="明细ID" width="75" />
          <el-table-column label="货物名称" min-width="140" show-overflow-tooltip>
            <template #default="{ row }">{{ row.product_name || `SKU #${row.sku_id}` }}</template>
          </el-table-column>
          <el-table-column label="规格" width="100">
            <template #default="{ row }">{{ row.package_size || "-" }}</template>
          </el-table-column>
          <el-table-column label="关联报价" width="145" class-name="mono">
            <template #default="{ row }">
              <el-tag v-if="row.quote_no || row.quote_id" type="success" size="small">
                {{ row.quote_no || `#${row.quote_id}` }}
              </el-tag>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column label="采购量" width="95" align="right" class-name="tabular">
            <template #default="{ row }">{{ row.quantity }} {{ row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="已入库" width="95" align="right" class-name="tabular">
            <template #default="{ row }">{{ row.inbound_qty }} {{ row.base_unit || "" }}</template>
          </el-table-column>
          <el-table-column label="采购总价" width="95" align="right" class-name="tabular">
            <template #default="{ row }">{{ formatMoney(row.total_price) }}</template>
          </el-table-column>
          <el-table-column prop="unit_price" label="单价" width="95" align="right" class-name="tabular" />
        </el-table>

        <h4>入库批次记录 ({{ po.batches?.length || 0 }})</h4>
        <el-table :data="po.batches || []" size="small" border stripe empty-text="暂无入库记录">
          <el-table-column prop="inbound_no" label="入库单号" min-width="165" class-name="mono">
            <template #default="{ row }">{{ row.inbound_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="batch_no" label="批次号" min-width="120" class-name="mono" />
          <el-table-column prop="tracking_no" label="物流单号" min-width="130" class-name="mono">
            <template #default="{ row }">{{ row.tracking_no || "-" }}</template>
          </el-table-column>
          <el-table-column prop="goods_name" label="货物名称" min-width="120" show-overflow-tooltip>
            <template #default="{ row }">{{ row.goods_name || "-" }}</template>
          </el-table-column>
          <el-table-column prop="spec" label="规格" width="95">
            <template #default="{ row }">{{ row.spec || "-" }}</template>
          </el-table-column>
          <el-table-column label="重量" width="95" align="right">
            <template #default="{ row }">{{ formatWeight(row.weight) }}</template>
          </el-table-column>
          <el-table-column prop="stock_qty" label="当前库存余量" width="105" align="right" />
          <el-table-column prop="production_date" label="生产日期" width="105">
            <template #default="{ row }">{{ row.production_date || "-" }}</template>
          </el-table-column>
          <el-table-column prop="expire_date" label="保质期至" width="105">
            <template #default="{ row }">{{ row.expire_date || "-" }}</template>
          </el-table-column>
        </el-table>
      </template>
    </div>
  </el-drawer>
</template>

<script setup lang="ts">
import { useRouter } from "vue-router";
import { useAppStore } from "@/stores/app";
import { useAuthStore } from "@/stores/auth";
import type { PurchaseOrder } from "@/types/api";
import { formatDateTime, formatMoney } from "@/utils/format";

defineProps<{
  modelValue: boolean;
  po: PurchaseOrder | null;
  loading?: boolean;
}>();

const emit = defineEmits<{ (e: "update:modelValue", value: boolean): void }>();
const router = useRouter();
const appStore = useAppStore();
const authStore = useAuthStore();

function goLinkedContract(contractId: number) {
  emit("update:modelValue", false);
  router.push({ path: "/contracts", query: { contract_id: String(contractId), direction: "PURCHASE" } });
}

function goCreateContractFromPurchase(po: PurchaseOrder) {
  emit("update:modelValue", false);
  router.push({
    path: "/contracts/editor",
    query: { direction: "PURCHASE", source_purchase_id: String(po.id) },
  });
}

function formatWeight(weight: string | number | null | undefined): string {
  if (weight === null || weight === undefined || weight === "") return "-";
  const kg = Number(weight);
  if (Number.isNaN(kg)) return String(weight);
  if (kg > 0 && kg < 1) {
    return `${Math.round(kg * 1000 * 10) / 10}g`;
  }
  return `${Math.round(kg * 10000) / 10000}kg`;
}
</script>
