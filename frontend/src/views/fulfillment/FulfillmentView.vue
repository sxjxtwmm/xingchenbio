<template>
  <div class="page-card">
    <el-tabs v-model="activeTab">
      <!-- Deliveries -->
      <el-tab-pane label="发货单管理" name="deliveries">
        <el-table :data="deliveries" stripe size="small">
          <el-table-column prop="delivery_no" label="发货单号" min-width="155" class-name="mono" />
          <el-table-column prop="order_id" label="订单ID" width="80" />
          <el-table-column label="发货方式" width="110">
            <template #default="{ row }">
              <el-tag :type="row.delivery_type === 'DROP_SHIP' ? 'warning' : 'primary'" size="small">
                {{ row.delivery_type === "DROP_SHIP" ? "供应商代发" : "自仓发货" }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="logistics_company" label="物流公司" width="110" />
          <el-table-column prop="tracking_no" label="快递单号" min-width="140" class-name="mono" />
          <el-table-column label="物流成本" width="100" align="right">
            <template #default="{ row }">{{ formatMoney(row.shipping_cost) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90">
            <template #default="{ row }">
              <el-tag :type="DELIVERY_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ DELIVERY_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="90">
            <template #default="{ row }">
              <el-button v-if="row.status !== 'SIGNED'" link type="success" size="small" @click="signDelivery(row.id)">
                确认签收
              </el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Sales Returns -->
      <el-tab-pane label="销售退货单" name="returns">
        <div class="page-toolbar">
          <el-button type="primary" @click="returnDialog = true">登记退货入库</el-button>
        </div>
        <el-table :data="returns" stripe size="small">
          <el-table-column prop="return_no" label="退货单号" min-width="155" class-name="mono" />
          <el-table-column prop="order_id" label="原订单ID" width="90" />
          <el-table-column prop="customer_id" label="客户ID" width="85" />
          <el-table-column prop="return_reason" label="退货原因" min-width="160" />
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="RETURN_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ RETURN_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="申请时间" width="160">
            <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
          </el-table-column>
        </el-table>
      </el-tab-pane>

      <!-- Samples -->
      <el-tab-pane label="客户打样管理" name="samples">
        <div class="page-toolbar">
          <el-button type="primary" @click="sampleDialog = true">新建打样申请</el-button>
        </div>
        <el-table :data="samples" stripe size="small">
          <el-table-column prop="sample_no" label="打样单号" min-width="155" class-name="mono" />
          <el-table-column prop="customer_id" label="客户ID" width="85" />
          <el-table-column prop="shop_id" label="店铺ID" width="85" />
          <el-table-column prop="tracking_no" label="快递单号" width="140" class-name="mono" />
          <el-table-column label="样品费" width="95" align="right">
            <template #default="{ row }">{{ formatMoney(row.sample_fee) }}</template>
          </el-table-column>
          <el-table-column label="状态" width="95">
            <template #default="{ row }">
              <el-tag :type="SAMPLE_STATUS_MAP[row.status]?.type || 'info'" size="small">
                {{ SAMPLE_STATUS_MAP[row.status]?.label || row.status }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="状态流转" width="170">
            <template #default="{ row }">
              <el-button v-if="row.status === 'INIT'" link type="primary" size="small" @click="setSampleStatus(row.id, 'SHIPPED')">寄出</el-button>
              <el-button v-if="row.status === 'SHIPPED'" link type="success" size="small" @click="setSampleStatus(row.id, 'FINISHED')">完成</el-button>
            </template>
          </el-table-column>
        </el-table>
      </el-tab-pane>
    </el-tabs>

    <!-- Return Dialog -->
    <el-dialog v-model="returnDialog" title="登记销售退货与质检分流" width="500px">
      <el-form :model="returnForm" label-width="105px">
        <el-form-item label="原订单ID" required><el-input-number v-model="returnForm.order_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="原订单明细ID" required><el-input-number v-model="returnForm.order_item_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="入库仓库">
          <el-select
            v-model="returnForm.warehouse_id"
            clearable
            placeholder="留空按原发货批次"
            style="width: 100%"
          >
            <el-option v-for="w in appStore.warehouses" :key="w.id" :label="w.warehouse_name" :value="w.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货数量" required><el-input-number v-model="returnForm.return_qty" :min="0.01" style="width: 100%" /></el-form-item>
        <el-form-item label="质检处理结果">
          <el-select v-model="returnForm.quality_status" style="width: 100%">
            <el-option label="1 - 良品回原批次库" :value="1" />
            <el-option label="2 - 次品锁定隔离库" :value="2" />
            <el-option label="3 - 报损销毁" :value="3" />
          </el-select>
        </el-form-item>
        <el-form-item label="退货原因"><el-input v-model="returnForm.return_reason" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="returnDialog = false">取消</el-button>
        <el-button type="primary" @click="submitReturn">提交退货</el-button>
      </template>
    </el-dialog>

    <!-- Sample Dialog -->
    <el-dialog v-model="sampleDialog" title="新建客户打样申请" width="480px">
      <el-form :model="sampleForm" label-width="95px">
        <el-form-item label="来源店铺" required>
          <el-select v-model="sampleForm.shop_id" style="width: 100%">
            <el-option v-for="s in appStore.shops" :key="s.id" :label="s.shop_name" :value="s.id" />
          </el-select>
        </el-form-item>
        <el-form-item label="客户ID" required><el-input-number v-model="sampleForm.customer_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="样品SKU ID" required><el-input-number v-model="sampleForm.sku_id" :min="1" style="width: 100%" /></el-form-item>
        <el-form-item label="样品数量" required><el-input-number v-model="sampleForm.quantity" :min="0.01" style="width: 100%" /></el-form-item>
        <el-form-item label="样品费"><el-input-number v-model="sampleForm.sample_fee" :min="0" :precision="2" style="width: 100%" /></el-form-item>
        <el-form-item label="快递单号"><el-input v-model="sampleForm.tracking_no" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="sampleDialog = false">取消</el-button>
        <el-button type="primary" @click="submitSample">创建打样单</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup lang="ts">
import { onMounted, reactive, ref } from "vue";
import { ElMessage } from "element-plus";
import { fulfillmentApi } from "@/api/fulfillment";
import { useAppStore } from "@/stores/app";
import type { DeliveryNote, SalesReturnNote, SampleOrder } from "@/types/api";
import {
  DELIVERY_STATUS_MAP,
  formatDateTime,
  formatMoney,
  RETURN_STATUS_MAP,
  SAMPLE_STATUS_MAP,
} from "@/utils/format";

const appStore = useAppStore();
const activeTab = ref("deliveries");

const deliveries = ref<DeliveryNote[]>([]);
const returns = ref<SalesReturnNote[]>([]);
const samples = ref<SampleOrder[]>([]);

const returnDialog = ref(false);
const returnForm = reactive({
  order_id: 1,
  order_item_id: 1,
  warehouse_id: undefined as number | undefined,
  return_qty: 1,
  quality_status: 1,
  return_reason: "",
});

const sampleDialog = ref(false);
const sampleForm = reactive({
  shop_id: undefined as number | undefined,
  customer_id: 1,
  sku_id: 1,
  quantity: 0.1,
  sample_fee: 0,
  tracking_no: "",
});

async function loadAll() {
  const [d, r, s] = await Promise.all([
    fulfillmentApi.listDeliveries({ page_size: 100 }),
    fulfillmentApi.listReturns({ page_size: 100 }),
    fulfillmentApi.listSamples({ page_size: 100 }),
  ]);
  deliveries.value = d.items;
  returns.value = r.items;
  samples.value = s.items;
}

async function signDelivery(id: number) {
  await fulfillmentApi.signDelivery(id);
  ElMessage.success("发货单已签收");
  await loadAll();
}

async function submitReturn() {
  await fulfillmentApi.createReturn({
    order_id: returnForm.order_id,
    warehouse_id: returnForm.warehouse_id || 0,
    return_reason: returnForm.return_reason,
    items: [
      {
        order_item_id: returnForm.order_item_id,
        return_qty: returnForm.return_qty,
        return_type: 1,
        quality_status: returnForm.quality_status,
      },
    ],
  });
  returnDialog.value = false;
  ElMessage.success("退货入库已登记");
  await loadAll();
}

async function submitSample() {
  await fulfillmentApi.createSample({
    shop_id: sampleForm.shop_id,
    customer_id: sampleForm.customer_id,
    sample_fee: sampleForm.sample_fee,
    tracking_no: sampleForm.tracking_no,
    items: [{ sku_id: sampleForm.sku_id, quantity: sampleForm.quantity }],
  });
  sampleDialog.value = false;
  ElMessage.success("打样单已创建");
  await loadAll();
}

async function setSampleStatus(id: number, status: string) {
  await fulfillmentApi.updateSampleStatus(id, { status });
  ElMessage.success("打样状态已更新");
  await loadAll();
}

onMounted(loadAll);
</script>
